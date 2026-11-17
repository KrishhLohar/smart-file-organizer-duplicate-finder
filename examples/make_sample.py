"""Create a fresh synthetic review fixture."""

import argparse
from pathlib import Path

FILES = {
    "receipt.txt": "Synthetic receipt.\n",
    "receipt-copy.md": "Synthetic receipt.\n",
    "inbox/notes.txt": "First note.\n",
    "archive/notes.txt": "A different note.\n",
    "inbox/Photo.JPG": "Synthetic filename for classification.\n",
    ".env": "sample=yes\n",
    "empty": "",
    "extras/sample.unknown": "Unknown suffix.\n",
    "existing.pdf": "Synthetic source.\n",
    "_Organized/Documents/existing.pdf": "Existing target.\n",
}


def make_sample(root):
    root.mkdir()
    for name, content in FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    (root / "linked-inbox").symlink_to("inbox", target_is_directory=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    make_sample(parser.parse_args().root)
