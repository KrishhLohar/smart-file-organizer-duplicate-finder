"""Generate 1,000 deterministic files totaling exactly 1 GiB."""

import argparse
import random
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("root", type=Path)
root = parser.parse_args().root
root.mkdir()
generator = random.Random(1749)
for index in range(1000):
    size = 1_073_742 if index < 824 else 1_073_741
    with (root / f"sample-{index:04d}.bin").open("xb") as stream:
        stream.write(generator.randbytes(size))
