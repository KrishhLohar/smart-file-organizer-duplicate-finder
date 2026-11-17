"""Classify, fingerprint, plan and validate organization operations."""

import hashlib
import json
import os
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

from .filesystem import (
    METADATA,
    OUTPUT,
    STATE,
    directory,
    fingerprint,
    issue,
    read_local_file,
    scan,
)

EXTENSIONS = {
    "Images": "jpg jpeg png gif webp",
    "Documents": "pdf doc docx txt md",
    "Audio": "mp3 wav flac",
    "Video": "mp4 mov mkv",
    "Archives": "zip tar gz 7z",
}
CATEGORIES = {
    extension: category
    for category, extensions in EXTENSIONS.items()
    for extension in extensions.split()
}
RULES = "extensions-v1"
MAX_PLAN = 20 * 1024 * 1024
MAX_OPERATIONS = 100_000
HEX = re.compile(r"[0-9a-f]{64}")


def canonical(data):
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode()


def plan_id(data):
    return hashlib.sha256(
        canonical({k: v for k, v in data.items() if k != "plan_id"})
    ).hexdigest()


def category(path):
    return CATEGORIES.get(PurePosixPath(path).suffix[1:].casefold(), "Other")


def target(path):
    return f"{OUTPUT}/{category(path)}/{PurePosixPath(path).name}"


def collision_key(path):
    return unicodedata.normalize("NFD", path.casefold())


def inspect(root, root_fd, planning, progress=None):
    files, errors = scan(root_fd, progress)
    sizes = Counter(values[0] for values in files.values())
    hashed = {}
    matches = defaultdict(list)
    for path, values in files.items():
        if not planning and sizes[values[0]] == 1:
            continue
        parts = path.split("/")
        try:
            with directory(parts[:-1], root_fd) as parent:
                digest = fingerprint(parent, parts[-1], values)
        except OSError as exc:
            errors.append(issue(path, "hash_error", exc))
            continue
        hashed[path] = digest
        if sizes[values[0]] > 1:
            matches[(values[0], digest)].append(path)
    duplicates = []
    for (size, digest), paths in matches.items():
        if len(paths) < 2:
            continue
        inodes = Counter(files[path][2:] for path in paths)
        duplicates.append(
            {
                "size": size,
                "sha256": digest,
                "paths": paths,
                "potentially_redundant_bytes": (len(paths) - 1) * size,
                "hard_linked_paths": [
                    path for path in paths if inodes[files[path][2:]] > 1
                ],
            }
        )
    duplicates.sort(key=lambda group: group["paths"])
    errors.sort(key=lambda item: (item["path"], item["code"]))
    if not planning:
        return len(files), duplicates, errors, None

    targets = Counter(collision_key(target(path)) for path in hashed)
    existing = {}
    operations = []
    for path, digest in hashed.items():
        destination = target(path)
        reason = destination_conflict(root_fd, destination, targets, existing)
        operations.append(
            {
                "source_rel": path,
                "target_rel": destination,
                "category": category(path),
                **dict(zip(METADATA, files[path], strict=True)),
                "sha256": digest,
                "status_at_plan": "conflict" if reason else "ready",
                "reason": reason or "classified by final suffix",
            }
        )
    plan = {
        "schema_version": 1,
        "root": str(root),
        "rules_version": RULES,
        "operations": operations,
        "duplicates": duplicates,
        "scan_errors": errors,
    }
    plan["plan_id"] = plan_id(plan)
    if len(operations) > MAX_OPERATIONS or len(canonical(plan)) > MAX_PLAN:
        raise ValueError("Plan exceeds supported size")
    return len(files), duplicates, errors, plan


def destination_conflict(root_fd, destination, targets, existing):
    if targets[collision_key(destination)] > 1:
        return "planned_target_collision"
    *parents, basename = destination.split("/")
    folder = tuple(parents)
    if folder not in existing:
        try:
            with directory(folder, root_fd) as parent:
                existing[folder] = {collision_key(name) for name in os.listdir(parent)}
        except FileNotFoundError:
            existing[folder] = set()
        except OSError:
            existing[folder] = None
    names = existing[folder]
    if names is None:
        return "unsafe_destination_directory"
    return "destination_exists" if collision_key(basename) in names else ""


def unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key!r}")
        result[key] = value
    return result


def read_json(path):
    data = read_local_file(path, MAX_PLAN + 1)
    if len(data.rstrip(b"\n")) > MAX_PLAN:
        raise ValueError("Plan exceeds supported size")
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object)


def valid_relative(path):
    if not isinstance(path, str) or "\x00" in path:
        return False
    return all(part not in {"", ".", ".."} for part in path.split("/"))


def object_fields(value, keys):
    return isinstance(value, dict) and value.keys() == set(keys)


def digest_string(value):
    return isinstance(value, str) and HEX.fullmatch(value) is not None


def validate_plan(plan, confirmation):
    fields = (
        "schema_version",
        "root",
        "rules_version",
        "operations",
        "duplicates",
        "scan_errors",
        "plan_id",
    )
    if not object_fields(plan, fields) or type(plan["schema_version"]) is not int:
        raise ValueError("Invalid plan schema")
    if plan["schema_version"] != 1 or plan["rules_version"] != RULES:
        raise ValueError("Unsupported plan schema or rules")
    if not digest_string(confirmation) or confirmation != plan["plan_id"]:
        raise ValueError("Confirmation does not match plan ID")
    if plan_id(plan) != confirmation:
        raise ValueError("Plan integrity check failed")
    root = plan["root"]
    if not isinstance(root, str) or "\x00" in root or not Path(root).is_absolute():
        raise ValueError("Invalid plan root")
    operations = plan["operations"]
    if not isinstance(operations, list) or len(operations) > MAX_OPERATIONS:
        raise ValueError("Invalid operation list")
    previous = ""
    targets = Counter()
    ready = set()
    for op in operations:
        keys = (
            "source_rel",
            "target_rel",
            "category",
            *METADATA,
            "sha256",
            "status_at_plan",
            "reason",
        )
        if not object_fields(op, keys):
            raise ValueError("Invalid operation fields")
        source = op["source_rel"]
        if not valid_relative(source) or source <= previous:
            raise ValueError("Invalid, unsorted or duplicate source path")
        parts = source.casefold().split("/")
        if STATE in parts or parts[0] == OUTPUT.casefold():
            raise ValueError("Source overlaps a reserved directory")
        if op["target_rel"] != target(source) or op["category"] != category(source):
            raise ValueError("Invalid operation destination")
        if any(type(op[key]) is not int for key in METADATA) or op["size"] < 0:
            raise ValueError("Invalid source metadata")
        if not digest_string(op["sha256"]) or not isinstance(op["reason"], str):
            raise ValueError("Invalid source digest or reason")
        if op["status_at_plan"] not in ("ready", "conflict"):
            raise ValueError("Invalid operation status")
        destination = collision_key(op["target_rel"])
        targets[destination] += 1
        if op["status_at_plan"] == "ready":
            ready.add(destination)
        previous = source
    if any(targets[path] > 1 for path in ready):
        raise ValueError("Duplicate ready destination")
    validate_scan_details(plan)


def validate_scan_details(plan):
    groups = plan["duplicates"]
    errors = plan["scan_errors"]
    if not isinstance(groups, list) or not isinstance(errors, list):
        raise ValueError("Invalid scan details")
    for group in groups:
        keys = (
            "size",
            "sha256",
            "paths",
            "potentially_redundant_bytes",
            "hard_linked_paths",
        )
        if not object_fields(group, keys) or not digest_string(group["sha256"]):
            raise ValueError("Invalid duplicate group")
        paths = group["paths"]
        links = group["hard_linked_paths"]
        size = group["size"]
        redundant = group["potentially_redundant_bytes"]
        if (
            not isinstance(paths, list)
            or len(paths) < 2
            or not all(map(valid_relative, paths))
            or paths != sorted(set(paths))
            or not isinstance(links, list)
            or not all(map(valid_relative, links))
            or not set(links).issubset(paths)
            or type(size) is not int
            or size < 0
            or type(redundant) is not int
            or redundant != (len(paths) - 1) * size
        ):
            raise ValueError("Invalid duplicate paths or size")
    for error in errors:
        if not object_fields(error, ("path", "code", "detail")) or not all(
            isinstance(value, str) for value in error.values()
        ):
            raise ValueError("Invalid scan error")
