"""Command-line entry point."""

import argparse
import os
import sys
from contextlib import ExitStack

from .execution import execute, read_journal, reconcile
from .filesystem import directory, issue, validate_root
from .planning import inspect, read_json, validate_plan
from .reporting import (
    export_data,
    finish,
    make_report,
    output_path,
    readable,
    recorded_root,
    reserve,
    write_export,
)


def parser():
    cli = argparse.ArgumentParser(
        prog="smartfiles",
        description="Preview file organization and find content duplicates.",
    )
    cli.add_argument("--version", action="version", version="%(prog)s 1.0.0rc2")
    commands = cli.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("scan", "preview moves and find matching content"),
        ("duplicates", "find matching content without planning moves"),
        ("apply", "execute an approved move plan"),
        ("recover", "inspect unresolved journal entries without changing files"),
    ):
        command = commands.add_parser(name, help=help_text, description=help_text)
        command.add_argument(
            "input", metavar={"apply": "PLAN", "recover": "JOURNAL"}.get(name, "ROOT")
        )
        command.add_argument("--report", metavar="JSON")
        command.add_argument("--text", metavar="TXT")
        command.add_argument(
            "--allow-broad-root",
            action="store_true",
            help="allow selecting home or a parent of home",
        )
        if name == "scan":
            command.add_argument("--plan", dest="plan_output", metavar="JSON")
        if name == "apply":
            command.add_argument("--confirm", required=True, metavar="PLAN_ID")
    web = commands.add_parser("web", help="open a local browser workspace")
    web.add_argument(
        "--port", type=int, default=8765, help="loopback port (default 8765)"
    )
    web.add_argument("--root", help="initial folder to preview")
    return cli


def show_progress(count):
    if sys.stderr.isatty() and (count == 1 or count % 100 == 0):
        print(f"Scanned {count} files", file=sys.stderr)


def run(args):
    command = args.command
    plan = None
    if command == "apply":
        plan = read_json(args.input)
        validate_plan(plan, args.confirm)
        root = recorded_root(plan["root"], args.allow_broad_root)
    elif command == "recover":
        header, entries = read_journal(args.input)
        root = recorded_root(header["root"], args.allow_broad_root)
    else:
        root = validate_root(args.input, args.allow_broad_root)

    report = make_report(command, root)
    status = 0
    with directory(root.parts[1:]) as root_fd, ExitStack() as stack:
        paths = {}
        for key in ("plan_output", "report", "text"):
            raw = getattr(args, key, None)
            if raw:
                paths[key] = output_path(raw, root)
        if len(set(paths.values())) != len(paths):
            raise ValueError("Each export requires a different path")
        if command in ("scan", "duplicates"):
            count, groups, errors, plan = inspect(
                root, root_fd, command == "scan", show_progress
            )
            report["counts"]["scanned_files"] = count
            report["duplicate_groups"] = groups
            report["errors"] = errors
        exports = {
            key: stack.enter_context(reserve(path, root, root_fd))
            for key, path in paths.items()
        }
        if plan:
            report["plan_id"] = plan["plan_id"]
        try:
            if command == "scan":
                report["results"] = [
                    {
                        "source_rel": op["source_rel"],
                        "target_rel": op["target_rel"],
                        "status": op["status_at_plan"],
                        "reason": op["reason"],
                    }
                    for op in plan["operations"]
                ]
                report["counts"]["proposed_moves"] = len(plan["operations"])
                report["counts"]["conflicts"] = sum(
                    row["status"] == "conflict" for row in report["results"]
                )
            elif command == "apply":
                report["errors"] = plan["scan_errors"]
                report["duplicate_groups"] = plan["duplicates"]
                execute(root, root_fd, plan, report)
            elif command == "recover":
                report["plan_id"] = header.get("plan_id")
                report["results"] = reconcile(root_fd, entries)
        except KeyboardInterrupt:
            report["interrupted"] = True
            status = 130
        except OSError as exc:
            report["errors"].append(issue("", "fatal_io", exc))
            status = 4
        finish(report)
        if (
            status == 0
            and command in ("apply", "recover")
            and any(report["counts"][key] for key in ("skipped", "failed", "ambiguous"))
        ):
            status = 3
        print(readable(report), end="")
        for key, stream in exports.items():
            write_export(stream, export_data(key, report, plan))
            print(
                f"{key.replace('_output', '').capitalize()} saved to {str(paths[key])!r}"
            )
    return status


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
            raise ValueError(
                "This build needs POSIX directory descriptors and O_NOFOLLOW"
            )
        if args.command == "web":
            from .web import serve

            if not 0 <= args.port <= 65535:
                raise ValueError("Port must be between 0 and 65535.")
            serve(args.port, args.root)
            return 0
        return run(args)
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except (ValueError, RecursionError) as exc:
        print(f"Invalid request: {str(exc)!r}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"I/O error: {str(exc)!r}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
