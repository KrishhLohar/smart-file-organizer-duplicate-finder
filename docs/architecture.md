# Architecture

- `cli.py` parses arguments, checks consent, reserves exports and maps result states to exit codes.
- `filesystem.py` validates roots, walks descriptor-relative directories without following links and streams file digests in 1 MiB chunks.
- `planning.py` classifies extensions, screens duplicate candidates by size and creates a canonical plan. For apply provenance, a full preview also fingerprints unique-size files. Collision checks use conservative Unicode normalization and case folding at preview. The filesystem enforces exclusive creation at apply.
- `execution.py` verifies source state, claims and verifies the destination, then removes the source name. It synchronizes journal records and directory changes and provides read-only recovery.
- `reporting.py` writes exclusive UTF-8 exports and renders summaries. The application uses plain records and a versioned JSON boundary.

Rules version `extensions-v1` maps jpg/jpeg/png/gif/webp to Images, pdf/doc/docx/txt/md to Documents, mp3/wav/flac to Audio, mp4/mov/mkv to Video, zip/tar/gz/7z to Archives, and everything else to Other.

Sorting costs O(N log N) for N entries. Digest work scales with bytes read. The planner keeps metadata and result records in memory and hashes with one bounded read buffer per file. Validation caps serialized plans at 20 MiB and operation count at 100,000. Recovery caps its journal input at 80 MiB.
