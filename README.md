# Smart File Organizer & Duplicate Finder

`smartfiles` previews a type-based organization plan for a local folder and finds files with matching SHA-256 digests. Applying a plan requires its explicit ID. Existing destinations are preserved, and duplicate groups are informational.

## Install

The project is verified with Python 3.12 on Apple Silicon macOS 26.5.1, using a local APFS volume. It has no third-party runtime dependencies.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip==26.3
.venv/bin/python -m pip install .
.venv/bin/smartfiles --help
```

## Open the browser workspace

```sh
.venv/bin/smartfiles web
```

Open [Smartfiles on this device](http://127.0.0.1:8765/) and enter a local folder path. Scan the folder, filter the proposed moves, inspect duplicate groups, and use **Review & apply** to approve a plan. Export the plan or download an apply report as JSON. Run history shows the last ten apply and recovery runs in this session. Apply journals remain in the selected folder's `.smartfiles` directory and can also be inspected using the CLI.

To start with a synthetic folder, use the setup commands below and run `.venv/bin/smartfiles web --root "$demo/sample"`. The server uses loopback and stops with Ctrl-C in its terminal.

## Try a synthetic folder

From the repository root:

```sh
demo=$(mktemp -d)
.venv/bin/python examples/make_sample.py "$demo/sample"
.venv/bin/smartfiles scan "$demo/sample" --plan "$demo/plan.json" --text "$demo/scan.txt"
.venv/bin/smartfiles duplicates "$demo/sample"
```

Copy the displayed plan ID into `PLAN_ID` after reading the proposed moves:

```sh
.venv/bin/smartfiles apply "$demo/plan.json" --confirm PLAN_ID --report "$demo/apply.json"
```

The sample shows `receipt.txt` and `receipt-copy.md` in one matching group. The two `notes.txt` files have different bytes and collide only as proposed destinations. Applying this fixture returns exit 3 with six moved and three skipped operations.

## Safety and limitations

- Scan recursively selects regular files and excludes symlinks, `.smartfiles` directories and the top-level `_Organized` tree.
- Destinations have the form `_Organized/CATEGORY/BASENAME`. Name collisions are skipped. Extension rules classify the final suffix.
- Keep the folder idle during apply. The tool rechecks source identity and digest, claims the destination with an exclusive same-volume hard link, verifies it, then unlinks the source name. Cross-volume moves and filesystems without the required operations fail closed.
- If an interruption can have left two names for one inode, `smartfiles recover JOURNAL` shows the observed state and preserves both names for manual inspection.
- Plans, journals and reports may contain private paths. Export paths must be new. Exports inside the selected root go directly under its excluded `.smartfiles` directory.
- Serialized move plans are limited to 20 MiB and 100,000 operations. If a large folder exceeds the limit, scan and organize its subfolders separately.
- Matching SHA-256 digests are strong evidence of equal contents. The redundant-byte estimate counts paths, and groups flag shared inodes. The tool does not delete duplicates or implement undo.

See the [command reference](docs/cli.md), [report schema](docs/report_schema.md), [architecture](docs/architecture.md), [security policy](SECURITY.md), and [benchmark](docs/benchmark.md). Synthetic example filenames and content were created for this project. A project license has not been selected.
