"""Handbook acceptance tests T-01 through T-16 plus filesystem boundaries."""

import errno
import hashlib
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from smartfiles import execution, filesystem, planning
from smartfiles.cli import main


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "sample"
    path.mkdir()
    return path.resolve()


def add(root, name, data=b"sample"):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def manifest(root):
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if not path.is_symlink() and path.is_file()
    }


def preview(root, name="plan.json"):
    path = root.parent / name
    assert main(["scan", str(root), "--plan", str(path)]) == 0
    return path, json.loads(path.read_bytes())


def apply(path, plan, report=None):
    args = ["apply", str(path), "--confirm", plan["plan_id"]]
    if report:
        args.extend(("--report", str(report)))
    return main(args)


def test_t01_invalid_roots(root):
    file = add(root, "ordinary.txt")
    for path in (root / "absent", file, Path.home(), Path("/"), Path.home().parent):
        assert main(["scan", str(path)]) == 2
    assert file.read_bytes() == b"sample"


def test_t02_sorted_and_excluded(root):
    add(root, "z.txt")
    add(root, "a/nested/a.txt")
    add(root, "a/.smartfiles/hidden.txt")
    add(root, "_Organized/Other/already")
    _, plan = preview(root)
    assert [item["source_rel"] for item in plan["operations"]] == [
        "a/nested/a.txt",
        "z.txt",
    ]


def test_t03_links_and_denied_directory(root, monkeypatch):
    outside = add(root.parent, "outside.txt")
    (root / "link").symlink_to(outside)
    (root / "outside").symlink_to(root.parent, target_is_directory=True)
    (root / "loop").symlink_to(root, target_is_directory=True)
    denied = add(root, "denied/hidden.txt").parent
    real_open = filesystem.os.open

    def guarded(name, *args, **kwargs):
        if name == "denied":
            raise PermissionError(errno.EACCES, "simulated access denied")
        return real_open(name, *args, **kwargs)

    monkeypatch.setattr(filesystem.os, "open", guarded)
    _, plan = preview(root)
    assert not plan["operations"]
    assert {item["path"] for item in plan["scan_errors"]} == {
        "link",
        "outside",
        "loop",
        "denied",
    }
    assert outside.read_bytes() == (denied / "hidden.txt").read_bytes() == b"sample"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (".env", "Other"),
        ("Photo.JPG", "Images"),
        ("a.tar.gz", "Archives"),
        ("README", "Other"),
        ("song.FLAC", "Audio"),
        ("movie.mov", "Video"),
        ("résumé.txt", "Documents"),
        ("unknown.blob", "Other"),
    ],
)
def test_t04_classification(name, expected):
    assert planning.category(name) == expected


def test_t05_duplicate_bytes_and_shared_inode(root):
    original = add(root, "record.txt", b"same")
    os.link(original, root / "alias.md")
    add(root, "record-copy.pdf", b"same")
    add(root, "a/repeat.txt", b"one")
    add(root, "b/repeat.txt", b"two")
    add(root, "x/empty", b"")
    add(root, "y/empty", b"")
    report_path = root.parent / "duplicates.json"
    assert main(["duplicates", str(root), "--report", str(report_path)]) == 0
    groups = json.loads(report_path.read_bytes())["duplicate_groups"]
    assert [group["paths"] for group in groups] == [
        ["alias.md", "record-copy.pdf", "record.txt"],
        ["x/empty", "y/empty"],
    ]
    assert groups[0]["hard_linked_paths"] == ["alias.md", "record.txt"]
    assert groups[0]["potentially_redundant_bytes"] == 8


def test_t06_hash_failure_and_size_screen(root, monkeypatch):
    for name, data in (("one", b"bytes"), ("two", b"bytes"), ("short", b"0")):
        add(root, name, data)
    called = []
    original = planning.fingerprint

    def fingerprint(parent, name, expected):
        called.append(name)
        if name == "one":
            raise PermissionError(errno.EACCES, "simulated unreadable file")
        return original(parent, name, expected)

    monkeypatch.setattr(planning, "fingerprint", fingerprint)
    path = root.parent / "dupes.json"
    assert main(["duplicates", str(root), "--report", str(path)]) == 0
    report = json.loads(path.read_bytes())
    assert called == ["one", "two"]
    assert not report["duplicate_groups"]
    assert report["errors"][0]["code"] == "hash_error"


def test_t07_stable_canonical_export(root):
    add(root, "plain.txt")
    a, plan = preview(root, "one.json")
    b, _ = preview(root, "two.json")
    assert a.read_bytes() == b.read_bytes() == planning.canonical(plan) + b"\n"
    assert plan["plan_id"] == planning.plan_id(plan)


def test_t08_existing_and_case_collision(root):
    add(root, "first/Record.TXT", b"one")
    add(root, "second/record.txt", b"two")
    add(root, "keep.pdf")
    add(root, "_Organized/Documents/KEEP.PDF", b"existing")
    path, plan = preview(root)
    assert [item["reason"] for item in plan["operations"]] == [
        "planned_target_collision",
        "destination_exists",
        "planned_target_collision",
    ]
    before = manifest(root)
    assert apply(path, plan) == 3
    assert {
        k: v for k, v in manifest(root).items() if not k.startswith(".smartfiles/")
    } == before


def test_t09_preview_no_input_changes_and_exclusive_exports(root):
    add(root, "nested/é.md")
    before = manifest(root)
    path, _ = preview(root)
    original = path.read_bytes()
    assert manifest(root) == before
    assert main(["scan", str(root), "--plan", str(path)]) == 4
    assert path.read_bytes() == original
    assert main(["scan", str(root), "--plan", str(root / "in-root.json")]) == 2
    assert not (root / "in-root.json").exists()
    state = root / ".smartfiles" / "plan.json"
    assert main(["scan", str(root), "--plan", str(state)]) == 0
    assert state.read_bytes() == original


def test_t10_missing_wrong_tampered_and_recomputed_invalid_id(root):
    add(root, "ready.txt")
    before = manifest(root)
    path, plan = preview(root)
    with pytest.raises(SystemExit, match="2"):
        main(["apply", str(path)])
    assert main(["apply", str(path), "--confirm", "0" * 64]) == 2
    plan["operations"][0]["target_rel"] = "../outside.txt"
    path.write_bytes(planning.canonical(plan))
    assert apply(path, plan) == 2
    plan["plan_id"] = planning.plan_id(plan)
    path.write_bytes(planning.canonical(plan))
    assert apply(path, plan) == 2
    assert manifest(root) == before


def test_t11_changed_source_with_restored_metadata(root):
    source = add(root, "note.txt", b"before")
    path, plan = preview(root)
    info = source.stat()
    source.write_bytes(b"change")
    os.utime(source, ns=(info.st_atime_ns, info.st_mtime_ns))
    report = root.parent / "stale.json"
    assert apply(path, plan, report) == 3
    assert json.loads(report.read_bytes())["results"][0]["reason"] == "stale_source"
    assert source.read_bytes() == b"change"


def test_t12_move_identity_and_digest(root):
    source = add(root, "x" * 230 + ".txt", b"verified payload")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    inode = source.stat().st_ino
    path, plan = preview(root)
    assert apply(path, plan) == 0
    destination = root / plan["operations"][0]["target_rel"]
    assert not source.exists()
    assert destination.stat().st_ino == inode
    assert hashlib.sha256(destination.read_bytes()).hexdigest() == digest


def test_t13_target_added_after_preview(root):
    source = add(root, "existing.txt", b"source")
    path, plan = preview(root)
    destination = add(root, plan["operations"][0]["target_rel"], b"do not overwrite")
    assert apply(path, plan) == 3
    assert source.read_bytes() == b"source"
    assert destination.read_bytes() == b"do not overwrite"


@pytest.mark.parametrize("method", ["link", "unlink"])
def test_t14_unsupported_link_or_unlink_failure(root, monkeypatch, method):
    source = add(root, "existing.txt", b"source")
    path, plan = preview(root)
    report = root.parent / "failed.json"

    def fail(*args, **kwargs):
        raise OSError(errno.ENOTSUP, "simulated unsupported operation")

    with monkeypatch.context() as patch:
        patch.setattr(execution.os, method, fail)
        assert apply(path, plan, report) == 3
    data = json.loads(report.read_bytes())
    destination = root / plan["operations"][0]["target_rel"]
    assert source.read_bytes() == b"source"
    if method == "link":
        assert data["counts"]["failed"] == 1
        assert not destination.exists()
    else:
        assert data["counts"]["ambiguous"] == 1
        assert destination.samefile(source)
        assert main(["recover", data["journal"]]) == 3
        assert destination.samefile(source)


def test_t15_report_unicode_and_counts(root):
    add(root, "résumé.txt")
    add(root, "écho.txt", b"unique")
    path, plan = preview(root)
    text_path = root.parent / "unicode.txt"
    json_path = root.parent / "unicode.json"
    assert (
        main(
            [
                "apply",
                str(path),
                "--confirm",
                plan["plan_id"],
                "--text",
                str(text_path),
                "--report",
                str(json_path),
            ]
        )
        == 0
    )
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["counts"]["moved"] == len(data["results"]) == 2
    assert "résumé.txt" in text_path.read_text(encoding="utf-8")
    assert data["schema_version"] == 1


def test_t16_partial_status_and_recovery_after_interrupt(root, monkeypatch):
    for name in ("a.txt", "b.txt", "c.txt"):
        add(root, name)
    path, plan = preview(root)
    original = execution.os.unlink

    def interrupt(name, **kwargs):
        if name == "b.txt":
            raise KeyboardInterrupt
        return original(name, **kwargs)

    report = root.parent / "interrupt.json"
    with monkeypatch.context() as patch:
        patch.setattr(execution.os, "unlink", interrupt)
        assert apply(path, plan, report) == 130
    data = json.loads(report.read_bytes())
    assert data["interrupted"] and data["counts"]["moved"] == 1
    assert main(["recover", data["journal"]]) == 3
    assert (root / "b.txt").samefile(root / "_Organized/Documents/b.txt")
    assert (root / "c.txt").exists()


def test_t16_mixed_success_skip_failure(root, monkeypatch):
    for name in ("a.txt", "b.txt", "c.txt"):
        add(root, name)
    path, plan = preview(root)
    add(root, "b.txt", b"changed")
    original = execution.os.link

    def fail_last(name, destination, **kwargs):
        if name == "c.txt":
            raise OSError(errno.ENOTSUP, "simulated unsupported link")
        return original(name, destination, **kwargs)

    monkeypatch.setattr(execution.os, "link", fail_last)
    report = root.parent / "partial.json"
    assert apply(path, plan, report) == 3
    counts = json.loads(report.read_bytes())["counts"]
    assert counts["moved"] == counts["skipped"] == counts["failed"] == 1


@pytest.mark.parametrize("name", [".smartfiles", "_Organized"])
def test_apply_rejects_link_in_destination_tree(root, name):
    source = add(root, "note.txt")
    path, plan = preview(root)
    outside = root.parent / "outside"
    outside.mkdir()
    (root / name).symlink_to(outside, target_is_directory=True)
    assert apply(path, plan) == (4 if name == ".smartfiles" else 3)
    assert source.exists()
    assert not list(outside.iterdir())


def test_apply_rejects_swapped_source_parent(root):
    source = add(root, "nested/note.txt")
    path, plan = preview(root)
    outside = root.parent / "moved"
    source.parent.rename(outside)
    (root / "nested").symlink_to(outside, target_is_directory=True)
    assert apply(path, plan) == 3
    assert (outside / "note.txt").read_bytes() == b"sample"
    assert not (root / "_Organized").exists()


def test_empty_and_non_regular_input(root):
    path, plan = preview(root)
    assert plan["operations"] == []
    assert apply(path, plan) == 0
    assert not list(root.iterdir())
    pipe = root.parent / "pipe"
    os.mkfifo(pipe)
    assert main(["apply", str(pipe), "--confirm", plan["plan_id"]]) == 2


def test_real_unreadable_entries(root):
    source = add(root, "private.txt")
    folder = add(root, "private/sub.txt").parent
    source.chmod(0)
    folder.chmod(0)
    try:
        if os.access(source, os.R_OK) or os.access(folder, os.R_OK):
            pytest.skip("Current user can read mode-000 entries")
        _, plan = preview(root)
        assert {(item["path"], item["code"]) for item in plan["scan_errors"]} == {
            ("private.txt", "hash_error"),
            ("private", "directory_error"),
        }
    finally:
        source.chmod(0o600)
        folder.chmod(0o700)


def test_state_export_cannot_follow_directory_link(root):
    outside = root.parent / "outside"
    outside.mkdir()
    alias = root.parent / "alias"
    alias.symlink_to(root, target_is_directory=True)
    (root / ".smartfiles").symlink_to(outside, target_is_directory=True)
    assert (
        main(["scan", str(alias), "--plan", str(alias / ".smartfiles" / "plan.json")])
        == 4
    )
    assert not list(outside.iterdir())


def test_recover_after_subprocess_dies_between_link_and_unlink(root):
    source = add(root, "pending.txt")
    path, plan = preview(root)
    child = """
import os
import signal
import sys
from smartfiles import execution
from smartfiles.cli import main

def stop(*args, **kwargs):
    os.kill(os.getpid(), signal.SIGKILL)

execution.os.unlink = stop
sys.exit(main(sys.argv[1:]))
"""
    run = subprocess.run(
        [sys.executable, "-c", child, "apply", str(path), "--confirm", plan["plan_id"]],
        check=False,
    )
    assert run.returncode == -signal.SIGKILL
    (journal,) = (root / ".smartfiles").glob("*.jsonl")
    report = root.parent / "recovery.json"
    assert main(["recover", str(journal), "--report", str(report)]) == 3
    (row,) = json.loads(report.read_bytes())["results"]
    assert row["detail"] == "source=verified, target=verified"
    assert source.samefile(root / row["target_rel"])
