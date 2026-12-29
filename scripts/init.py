"""Create private working copies without overwriting local edits."""
from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[1]


def initialize(root=ROOT):
    for source, target in [('config/settings.example.json', 'config/settings.json'),
                           ('personality.example.md', 'personality.md')]:
        data = (root / source).read_bytes()
        try:
            fd = os.open(root / target, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                         getattr(os, 'O_BINARY', 0), 0o600)
        except FileExistsError:
            print('Kept', target)
            continue
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        print('Created', target)


if __name__ == '__main__':
    initialize()
