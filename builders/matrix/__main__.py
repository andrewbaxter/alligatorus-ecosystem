"""Writes tests/cases/matrix's list files from the kits (table.py): `python3 -m builders.matrix [--check]`."""

import argparse
import pathlib
import sys

from .table import test_lists

DIR = pathlib.Path(__file__).resolve().parent.parent.parent / "tests" / "cases" / "matrix"


def main():
    parser = argparse.ArgumentParser(prog="builders.matrix")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    DIR.mkdir(exist_ok=True)
    differs = []
    for name, lines in test_lists().items():
        path = DIR / name
        text = "".join(line + "\n" for line in lines)
        if path.exists() and path.read_text() == text:
            continue
        if args.check:
            differs.append(name)
            print(f"differs: {path}", file=sys.stderr)
        elif lines or path.exists():
            path.write_text(text)
            print(f"wrote: {path}")
    if differs:
        sys.exit(1)


main()
