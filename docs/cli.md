# Command reference

```text
smartfiles scan ROOT [--plan PLAN.json] [--report REPORT.json] [--text REPORT.txt]
smartfiles duplicates ROOT [--report REPORT.json] [--text REPORT.txt]
smartfiles apply PLAN.json --confirm PLAN_ID [--report REPORT.json] [--text REPORT.txt]
smartfiles recover JOURNAL.jsonl [--report REPORT.json] [--text REPORT.txt]
smartfiles web [--root ROOT] [--port PORT]
smartfiles --help
smartfiles --version
```

`scan` validates an existing directory, prints sorted moves and conflicts, and displays the plan ID. Rerun an unchanged scan to reproduce the plan and ID. `duplicates` hashes only equal-size candidates. `apply` requires the exact plan ID and revalidates every ready file. Rescan and approve a new ID after changing files or resolving a conflict.

`recover` reads a journal after apply has stopped. It rechecks unresolved source and destination paths against the recorded identity and digest and identifies verified moves, retained sources and ambiguous states. Read each reported path before taking manual action. A truncated final journal line is ignored.

The browser workspace always applies the broad-root guard. Its server runs on loopback and reports its URL at startup.

The filesystem root, home directory and its ancestors require `--allow-broad-root` on each relevant command. Reports use UTF-8. Supply an existing parent directory outside the scan root or use a direct file under `ROOT/.smartfiles`, which the tool creates as needed. Output paths are exclusive. If a later export reservation fails, earlier reservations in that same invocation may remain empty. Terminal scan progress goes to stderr.

| Exit | Meaning |
| --- | --- |
| 0 | Completed command. Scans can include per-entry issues. |
| 2 | Invalid request, confirmation, plan or journal |
| 3 | Apply or recovery has skipped, failed or ambiguous operations |
| 4 | Fatal I/O, including export conflicts |
| 130 | Interrupted by Ctrl-C |
