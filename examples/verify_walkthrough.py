"""Rehearse the owner walkthrough with an installed CLI and retain evidence."""

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from make_sample import make_sample


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest(root):
    return {
        path.relative_to(root).as_posix(): f"symlink:{path.readlink()}"
        if path.is_symlink()
        else sha(path)
        for path in sorted(root.rglob("*"))
        if (path.is_symlink() or path.is_file())
        and ".smartfiles" not in path.relative_to(root).parts
    }


def verify(cli, evidence):
    evidence.mkdir()

    def command(label, *args, expected=0):
        result = subprocess.run(
            [cli, *map(str, args)], capture_output=True, text=True, check=False
        )
        (evidence / f"{label}-transcript.txt").write_text(
            f"$ smartfiles {subprocess.list2cmdline(list(map(str, args)))}\n"
            f"Exit {result.returncode}\n\n{result.stdout}{result.stderr}",
            encoding="utf-8",
        )
        assert result.returncode == expected, (label, result.stdout, result.stderr)

    def dump(name, data):
        (evidence / name).write_text(
            json.dumps(data, indent=2) + "\n", encoding="utf-8"
        )

    command("version", "--version")
    command("help", "--help")
    sample = evidence / "sample"
    make_sample(sample)
    before = manifest(sample)
    dump("before.json", before)
    plan_path = evidence / "plan.json"
    repeat_path = evidence / "repeat-plan.json"
    command("preview", "scan", sample, "--plan", plan_path)
    command("repeat-preview", "scan", sample, "--plan", repeat_path)
    dump("after-preview.json", manifest(sample))
    assert manifest(sample) == before
    assert plan_path.read_bytes() == repeat_path.read_bytes()
    dupes = evidence / "duplicates.json"
    command("duplicates", "duplicates", sample, "--report", dupes)
    groups = json.loads(dupes.read_bytes())["duplicate_groups"]
    assert [group["paths"] for group in groups] == [["receipt-copy.md", "receipt.txt"]]
    plan = json.loads(plan_path.read_bytes())
    apply_report = evidence / "apply.json"
    command(
        "apply",
        "apply",
        plan_path,
        "--confirm",
        plan["plan_id"],
        "--report",
        apply_report,
        "--text",
        evidence / "apply.txt",
        expected=3,
    )
    after = manifest(sample)
    dump("after-apply.json", after)
    report = json.loads(apply_report.read_bytes())
    assert report["counts"]["moved"] == 6 and report["counts"]["skipped"] == 3
    for row in report["results"]:
        source, target = row["source_rel"], row["target_rel"]
        if row["status"] == "moved":
            assert source not in after and after[target] == before[source]
        else:
            assert before[source] == after[source]
    assert (
        after["_Organized/Documents/existing.pdf"]
        == before["_Organized/Documents/existing.pdf"]
    )
    command("recover-finished", "recover", report["journal"])

    failure = evidence / "late-changes"
    failure.mkdir()
    (failure / "stale.txt").write_text("original", encoding="utf-8")
    (failure / "conflict.txt").write_text("source", encoding="utf-8")
    failure_plan = evidence / "late-plan.json"
    command("late-preview", "scan", failure, "--plan", failure_plan)
    (failure / "stale.txt").write_text("user edit", encoding="utf-8")
    target = failure / "_Organized/Documents/conflict.txt"
    target.parent.mkdir(parents=True)
    target.write_text("existing", encoding="utf-8")
    identifier = json.loads(failure_plan.read_bytes())["plan_id"]
    late_report = evidence / "late-apply.json"
    late_before = manifest(failure)
    command(
        "late-apply",
        "apply",
        failure_plan,
        "--confirm",
        identifier,
        "--report",
        late_report,
        expected=3,
    )
    assert manifest(failure) == late_before
    dump("after-late-apply.json", manifest(failure))
    rows = json.loads(late_report.read_bytes())["results"]
    assert {row["reason"] for row in rows} == {"stale_source", "destination_exists"}
    command("rescan", "scan", failure, "--plan", evidence / "late-new-plan.json")
    assert (
        json.loads((evidence / "late-new-plan.json").read_bytes())["plan_id"]
        != identifier
    )
    print("Walkthrough verified. Evidence:", evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--cli", default=shutil.which("smartfiles"))
    args = parser.parse_args()
    if args.cli is None:
        parser.error("Supply --cli or install smartfiles on PATH")
    verify(args.cli, args.evidence.resolve())
