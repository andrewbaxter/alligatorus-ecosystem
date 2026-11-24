"""Builds the code/<project>/*.atz modules (zstd-compressed compact SourceModule JSON).

    python3 -m builders [--check | --dups] [FILE.atz ...]   (run from the ecosystem root)

Writes each module whose JSON changed (unchanged files are left untouched). With `--check`, writes nothing and
exits non-zero if any file's JSON differs from what the builders produce, if the sys gate admits a builder outside
the sys layers to a sys-only module (`source_builder.sys_gate_check`), or if the builders hold duplicate functions
(`duplicate_check`); `--dups` prints the duplicate report alone. FILE arguments restrict the run. A module
whose builder package is not present (a project kept outside the repository) is skipped.
"""

import argparse
import importlib
import pathlib
import subprocess
import sys

from . import duplicate_check, fails
from .source_builder import SourceBuilder, sys_gate_check
from .module_builder import module_json
from .registry import modules

ZSTD_LEVEL = 19


def _decompress(path):
    return subprocess.run(["zstd", "-d", "-q", "-c", str(path)], check=True, capture_output=True).stdout.decode()


def _compress(text):
    return subprocess.run(
        ["zstd", f"-{ZSTD_LEVEL}", "-q", "-c"],
        input=text.encode(),
        check=True,
        capture_output=True,
    ).stdout


def build_text(file):
    """The compact module JSON the builders produce for `file`, or None when its builder is absent."""
    for project, known_file, module_name, builder_args, build, registered in modules():
        if known_file == file:
            name = __package__ + "." + project + "." + module_name
            try:
                builder_module = importlib.import_module(name)
            except ModuleNotFoundError as error:
                if error.name not in (name, __package__ + "." + project):
                    raise
                return None
            builder = SourceBuilder(project, build, module_name, registered)
            exprs = builder_module.module(builder, *builder_args)
            return module_json(fails.resolve(builder, exprs))
    raise KeyError(file)


def main():
    parser = argparse.ArgumentParser(prog="builders")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--dups", action="store_true")
    parser.add_argument("files", nargs="*")
    arguments = parser.parse_args()
    if arguments.dups:
        duplicate_check.main()
        return
    known = {file for _, file, _, _, _, _ in modules()}
    unknown = [file_name for file_name in arguments.files if file_name not in known]
    if unknown:
        parser.error("unknown module file(s): " + ", ".join(unknown))
    code = pathlib.Path(__file__).resolve().parent.parent / "code"
    mismatched = []
    for project, file, _, _, _, _ in modules():
        if arguments.files and file not in arguments.files:
            continue
        text = build_text(file)
        path = code / project / file
        if text is None:
            print(f"skipped (no builder): {file}", file=sys.stderr)
            continue
        if path.exists() and _decompress(path) == text:
            continue
        if arguments.check:
            mismatched.append(file)
            print(f"differs: {file}", file=sys.stderr)
        else:
            path.write_bytes(_compress(text))
            print(f"wrote: {file}")
    if mismatched:
        sys.exit(1)
    if arguments.check:
        sys_gate_check()
        duplicate_check.main()
