# Persistent records | schema version 1

Plan JSON includes `schema_version`, canonical absolute `root`, `rules_version`, ordered `operations`, `duplicates`, `scan_errors` and `plan_id`. The ID is SHA-256 over compact UTF-8 JSON with sorted keys, ASCII escapes and no ID field. Export adds one final newline.

Each operation includes `source_rel`, `target_rel`, `category`, `size`, `mtime_ns`, `dev`, `ino`, `sha256`, `status_at_plan` and `reason`. Paths use slash-separated components relative to the root. The validator recomputes every destination from its source. Status is `ready` or `conflict`.

Report JSON includes `schema_version`, `command`, `root`, `run_id`, `plan_id`, UTC `started_at` and `finished_at`, `counts`, `results`, `errors`, `duplicate_groups`, `interrupted` and `journal`. Absent plan IDs and journal paths are null. Counts depend on command. Result records contain source, target, status, reason and optional detail. Scan statuses are ready/conflict. Apply and recovery statuses are moved/skipped/failed/ambiguous. Errors contain path, code and detail.

Duplicate groups contain size per file, sha256, sorted paths, potentially redundant bytes and paths sharing an inode within the group. Potential bytes are `(number of paths - 1) * size`.

The apply journal uses JSON Lines with a start header, intent records before link attempts, linked markers before unlink, per-operation results and a finished marker. An ambiguous result directs inspection of both paths. Journals are internal recovery evidence, and the reports are the supported export contract.
