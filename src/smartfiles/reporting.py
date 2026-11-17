"""Exclusive UTF-8 exports and console summaries."""

import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

from .filesystem import STATE, directory, validate_root
from .planning import canonical


def now():
    return datetime.now(UTC).isoformat()


def make_report(command, root):
    return {
        "schema_version": 1,
        "command": command,
        "root": str(root),
        "run_id": uuid.uuid4().hex,
        "started_at": now(),
        "finished_at": None,
        "plan_id": None,
        "counts": {},
        "results": [],
        "errors": [],
        "duplicate_groups": [],
        "interrupted": False,
        "journal": None,
    }


def finish(report):
    counts = report["counts"]
    counts["duplicate_groups"] = len(report["duplicate_groups"])
    counts["errors"] = len(report["errors"])
    for status in ("moved", "skipped", "failed", "ambiguous"):
        counts[status] = sum(row["status"] == status for row in report["results"])
    report["finished_at"] = now()


def readable(report):
    lines = [
        f"Smart File Organizer & Duplicate Finder | {report['command']}",
        f"Root: {report['root']!r}",
    ]
    if report["plan_id"]:
        lines.append(f"Plan ID: {report['plan_id']}")
    if report["journal"]:
        lines.append(f"Journal: {report['journal']!r}")
    lines.extend(
        f"{key.replace('_', ' ').capitalize()}: {value}"
        for key, value in report["counts"].items()
    )
    if report["interrupted"]:
        lines.append(
            "Interrupted. Run recover with the journal path to inspect pending moves."
        )
    for row in report["results"]:
        status = row["status"]
        lines.append(
            f"{status.upper()} {row['source_rel']!r} -> {row['target_rel']!r}"
            f" | {row['reason']!r}"
        )
        if row.get("detail"):
            lines.append(f"  {row['detail']!r}")
        if status == "ambiguous":
            lines.append("  Inspect both paths manually before changing either.")
    for group in report["duplicate_groups"]:
        size = group["size"]
        estimate = group["potentially_redundant_bytes"]
        lines.append(
            f"Matching SHA-256 {group['sha256']} | {size} bytes per file"
            f" | redundant-byte estimate {estimate}"
        )
        links = set(group["hard_linked_paths"])
        for path in group["paths"]:
            suffix = " (shared inode)" if path in links else ""
            lines.append(f"  {path!r}{suffix}")
    for error in report["errors"]:
        lines.append(
            f"ISSUE {error['path']!r} | {error['code']!r} | {error['detail']!r}"
        )
    lines.append("Plans, reports and journals can contain private paths.")
    return "\n".join(lines) + "\n"


def output_path(raw, root):
    path = Path(os.path.abspath(raw))
    if path.parent.name == STATE and path.parent.parent.resolve() == root:
        return root / STATE / path.name
    parent = path.parent.resolve()
    if root in path.parents or parent == root or root in parent.parents:
        raise ValueError(
            "Inside the selected root, exports must be directly under .smartfiles"
        )
    return parent / path.name


def reserve(candidate, root, root_fd):
    if candidate.parent == root / STATE:
        with directory((STATE,), root_fd, create=True) as parent:
            fd = os.open(
                candidate.name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=parent,
            )
    else:
        with directory(candidate.parent.parts[1:]) as parent:
            # A differently cased path can name the same directory on macOS.
            root_info = os.fstat(root_fd)
            for ancestor in (candidate.parent, *candidate.parent.parents):
                info = ancestor.stat()
                if (info.st_dev, info.st_ino) == (root_info.st_dev, root_info.st_ino):
                    raise ValueError(
                        "Use the canonical .smartfiles path for exports inside root"
                    )
            fd = os.open(
                candidate.name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=parent,
            )
    return os.fdopen(fd, "wb")


def write_export(stream, data):
    stream.write(data)
    stream.flush()
    os.fsync(stream.fileno())


def export_data(key, report, plan):
    if key == "text":
        return readable(report).encode()
    return canonical(plan if key == "plan_output" else report) + b"\n"


def recorded_root(raw, broad):
    root = validate_root(raw, broad)
    if str(root) != raw:
        raise ValueError("Recorded root is no longer canonical")
    return root
