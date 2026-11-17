"""Apply an approved plan and inspect interrupted attempts."""

import errno
import json
import os
import stat
import uuid

from .filesystem import (
    METADATA,
    STATE,
    StaleSource,
    directory,
    fingerprint,
    metadata,
    read_local_file,
)
from .planning import HEX, MAX_PLAN, canonical, target, valid_relative


def result(op, status, reason, detail=""):
    return {
        "source_rel": op["source_rel"],
        "target_rel": op["target_rel"],
        "status": status,
        "reason": reason,
        "detail": detail,
    }


def record(journal, event, **fields):
    journal.write(canonical({"event": event, **fields}) + b"\n")
    journal.flush()
    os.fsync(journal.fileno())


def file_stat(parent, name):
    return os.stat(name, dir_fd=parent, follow_symlinks=False)


def verify_stat(parent, name, expected):
    info = file_stat(parent, name)
    if not stat.S_ISREG(info.st_mode) or metadata(info) != expected:
        raise StaleSource("File identity or metadata no longer matches")


def apply_one(root_fd, op, journal):
    if op["status_at_plan"] == "conflict":
        return result(op, "skipped", op["reason"])
    source_parts = op["source_rel"].split("/")
    target_parts = op["target_rel"].split("/")
    source, destination = source_parts[-1], target_parts[-1]
    expected = tuple(op[key] for key in METADATA)
    linked = False
    try:
        with directory(source_parts[:-1], root_fd) as src:
            if fingerprint(src, source, expected) != op["sha256"]:
                raise StaleSource("Source digest no longer matches")
            with directory(target_parts[:-1], root_fd, create=True) as dst:
                if os.fstat(dst).st_dev != expected[2]:
                    return result(op, "failed", "different_volume")
                verify_stat(src, source, expected)
                record(journal, "intent", operation=op)
                try:
                    os.link(
                        source,
                        destination,
                        src_dir_fd=src,
                        dst_dir_fd=dst,
                        follow_symlinks=False,
                    )
                except FileExistsError:
                    return result(op, "skipped", "destination_exists")
                linked = True
                os.fsync(dst)
                if fingerprint(dst, destination, expected) != op["sha256"]:
                    raise StaleSource("Destination digest could not be verified")
                record(journal, "linked", source_rel=op["source_rel"])
                verify_stat(src, source, expected)
                verify_stat(dst, destination, expected)
                os.unlink(source, dir_fd=src)
                os.fsync(src)
                verify_stat(dst, destination, expected)
                return result(op, "moved", "verified")
    except OSError as exc:
        if linked:
            return result(op, "ambiguous", "inspect_both_paths", str(exc))
        if isinstance(exc, (StaleSource, FileNotFoundError)):
            return result(op, "skipped", "stale_source", str(exc))
        reason = (
            "unsupported_move"
            if exc.errno in (errno.EXDEV, errno.ENOTSUP)
            else "io_error"
        )
        return result(op, "failed", reason, str(exc))


def execute(root, root_fd, plan, report):
    if not plan["operations"]:
        return
    name = f"apply-{uuid.uuid4().hex}.jsonl"
    with directory((STATE,), root_fd, create=True) as state_fd:
        fd = os.open(
            name,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=state_fd,
        )
        with os.fdopen(fd, "wb") as journal:
            report["journal"] = str(root / STATE / name)
            os.fsync(state_fd)
            record(
                journal,
                "start",
                root=str(root),
                plan_id=plan["plan_id"],
                schema_version=1,
            )
            for op in plan["operations"]:
                outcome = apply_one(root_fd, op, journal)
                report["results"].append(outcome)
                record(journal, "result", outcome=outcome)
            record(journal, "finished")


def read_journal(path):
    data = read_local_file(path, 4 * MAX_PLAN)
    lines = data.split(b"\n")[:-1]
    entries = [json.loads(line) for line in lines]
    if not entries or not isinstance(entries[0], dict):
        raise ValueError("Missing journal header")
    header = entries[0]
    if header.get("event") != "start" or header.get("schema_version") != 1:
        raise ValueError("Invalid journal header")
    if not isinstance(header.get("root"), str) or not isinstance(
        header.get("plan_id"), str
    ):
        raise ValueError("Invalid journal root")
    return header, entries[1:]


def current_match(root_fd, path, expected, digest):
    parts = path.split("/")
    try:
        with directory(parts[:-1], root_fd) as parent:
            return (
                "verified"
                if fingerprint(parent, parts[-1], expected) == digest
                else "changed"
            )
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unverified"


def reconcile(root_fd, entries):
    pending = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Invalid journal entry")
        if entry.get("event") == "intent":
            op = entry.get("operation")
            if not isinstance(op, dict):
                raise ValueError("Invalid journal operation")
            source = op.get("source_rel")
            digest = op.get("sha256")
            if (
                not valid_relative(source)
                or op.get("target_rel") != target(source)
                or not isinstance(digest, str)
                or not HEX.fullmatch(digest)
                or any(type(op.get(key)) is not int for key in METADATA)
            ):
                raise ValueError("Invalid journal operation")
            pending[source] = op
        elif entry.get("event") == "result":
            outcome = entry.get("outcome")
            if not isinstance(outcome, dict) or not valid_relative(
                outcome.get("source_rel")
            ):
                raise ValueError("Invalid journal result")
            if outcome.get("status") != "ambiguous":
                pending.pop(outcome["source_rel"], None)
    results = []
    for op in pending.values():
        expected = tuple(op[key] for key in METADATA)
        source = current_match(root_fd, op["source_rel"], expected, op["sha256"])
        destination = current_match(root_fd, op["target_rel"], expected, op["sha256"])
        detail = f"source={source}, target={destination}"
        if (source, destination) == ("missing", "verified"):
            results.append(result(op, "moved", "verified_during_recovery", detail))
        elif (source, destination) == ("verified", "missing"):
            results.append(result(op, "skipped", "source_retained", detail))
        else:
            results.append(result(op, "ambiguous", "inspect_both_paths", detail))
    return results
