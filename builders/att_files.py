"""Writing a directory's generated .att test files (builders.matrix, builders.model): `main(prog, directory, files,
owned)` writes `files` (name -> text) that differ, removing the stale ones among those the writer owns (`owned`:
glob patterns in the directory); `--check` only reports what differs, failing when anything does."""

import argparse
import sys


def main(program, directory, files, owned):
    parser = argparse.ArgumentParser(prog=program)
    parser.add_argument("--check", action="store_true")
    arguments = parser.parse_args()
    directory.mkdir(exist_ok=True)
    differs = []
    for name, text in files.items():
        path = directory / name
        if path.exists() and path.read_text() == text:
            continue
        differs.append(name)
        if arguments.check:
            print(f"differs: {path}", file=sys.stderr)
        else:
            path.write_text(text)
            print(f"wrote: {path}")
    for pattern in owned:
        for path in sorted(directory.glob(pattern)):
            if path.name in files:
                continue
            differs.append(path.name)
            if arguments.check:
                print(f"stale: {path}", file=sys.stderr)
            else:
                path.unlink()
                print(f"removed: {path}")
    if arguments.check and differs:
        sys.exit(1)
