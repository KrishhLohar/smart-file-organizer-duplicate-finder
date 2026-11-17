# Scan benchmark

Measured on Apple M2, macOS 26.5.1, local APFS, Python 3.12.13. The seeded generator created 1,000 regular files and 1,073,741,824 total bytes. All files fell into two size buckets, so every file was read and hashed. Trials were consecutive and the OS cache was left in its natural state.

```sh
fixture=$(mktemp -d)
.venv/bin/python examples/benchmark.py "$fixture/sample"
for trial in 1 2 3; do
  /usr/bin/time -l .venv/bin/smartfiles scan "$fixture/sample" \
    > "$fixture/scan-$trial.txt" 2> "$fixture/time-$trial.txt"
done
```

| Trial | Wall time | Peak RSS |
| --- | ---: | ---: |
| 1 | 2.44 s | 22,036,480 bytes |
| 2 | 1.64 s | 23,183,360 bytes |
| 3 | 1.81 s | 24,379,392 bytes |

Peak RSS was 23.25 MiB, below the 256 MiB target. Times reflect this machine and cache state.
