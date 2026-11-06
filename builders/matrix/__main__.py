"""Writes tests/matrix's test files from the kits (table.py), removing stale ones: `python3 -m builders.matrix
[--check]` (`--check` only reports what differs, failing when anything does)."""

import argparse
import pathlib
import sys

from .table import test_files

DIR = pathlib.Path(__file__).resolve().parent.parent.parent / "tests" / "matrix"


def main():
    parser = argparse.ArgumentParser(prog="builders.matrix")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    DIR.mkdir(exist_ok=True)
    files = test_files()
    differs = []
    for name, text in files.items():
        path = DIR / name
        if path.exists() and path.read_text() == text:
            continue
        differs.append(name)
        if args.check:
            print(f"differs: {path}", file=sys.stderr)
        else:
            path.write_text(text)
            print(f"wrote: {path}")
    for path in sorted(DIR.glob("*.att")):
        if path.name in files:
            continue
        differs.append(path.name)
        if args.check:
            print(f"stale: {path}", file=sys.stderr)
        else:
            path.unlink()
            print(f"removed: {path}")
    if args.check and differs:
        sys.exit(1)


main()
