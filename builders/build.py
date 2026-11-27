"""Builds the code/<project>/*.atz modules (zstd-compressed compact SourceModule JSON).

    python3 -m builders [--check | --dups] [FILE.atz ...]   (run from the ecosystem root)

Writes each module whose JSON changed (unchanged files are left untouched) and its provenance table `FILE.prov`
(bind id -> the builder lines that made it; gitignored, read by `merman-tool errors`). With `--check`, writes
nothing and exits non-zero if any file's JSON differs from what the builders produce, if the sys gate admits a
builder outside the sys layers to a sys-only module (`source_builder.sys_gate_check`), if the builders hold
duplicate functions (`duplicate_check`), or if an emitted module has duplicate or unassigned ids or is over the
copied-subtree budget (`merman-tool check` / `dups --budget`, see `_emitted_check`); `--dups` prints the duplicate
report alone. FILE arguments restrict the run. A module whose builder package is not present (a project kept
outside the repository) is skipped.
"""

import argparse
import importlib
import json
import pathlib
import subprocess
import sys

from . import constants, duplicate_check, fails, shared_bodies
from .source_builder import SourceBuilder, sys_gate_check
from .module_builder import module_json, renumber_reused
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
    """The compact module JSON the builders produce for `file` and its provenance table (bind id -> builder lines,
    written next to the module as `FILE.prov`), or None when its builder is absent."""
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
            resolved = constants.resolve(builder, shared_bodies.resolve(builder, fails.resolve(builder, exprs)))
            text = module_json(renumber_reused(builder.module_builder, resolved))
            provenance = builder.module_builder.provenance
            return text, json.dumps({str(k): provenance[k] for k in sorted(provenance)}, separators=(",", ":"))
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
        built = build_text(file)
        path = code / project / file
        if built is None:
            print(f"skipped (no builder): {file}", file=sys.stderr)
            continue
        text, provenance = built
        if not arguments.check:
            provenance_path = path.with_name(path.name + ".prov")
            if not provenance_path.exists() or provenance_path.read_text() != provenance:
                provenance_path.write_text(provenance)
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
        _emitted_check(
            code,
            [
                code / project / file
                for project, file, _, _, _, _ in modules()
                if not arguments.files or file in arguments.files
            ],
        )


def _emitted_check(code, paths):
    """The emitted modules themselves: every id unique and assigned (`merman-tool check`), and the copied-subtree
    budget (`merman-tool dups --budget`): a helper the builders expand at every use instead of emitting one function
    and calls shows up here, not in the Python."""
    tool = code.parent.parent / "tools" / "merman-tool"
    paths = [str(p) for p in paths if p.exists()]
    failed = False
    for command in (["check"], ["dups", "--budget"]):
        result = subprocess.run([str(tool), *command, *paths], capture_output=True, text=True)
        for line in result.stdout.splitlines():
            if command == ["check"] and '"ok":true' in line:
                continue
            print(line, file=sys.stderr)
        if result.returncode != 0:
            print(result.stderr, file=sys.stderr, end="")
            failed = True
    if failed:
        sys.exit(1)
