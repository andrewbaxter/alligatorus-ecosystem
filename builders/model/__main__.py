"""Writes tests/model's test files for the per-case llvm suites (inarybay_llvm_cases.SUITES: one app per case, exiting 0
and printing nothing when it passes), one per build of each app (registry.py: a file per triple), removing stale
ones of theirs: `python3 -m builders.model [--check]` (att_files)."""

import json
import pathlib

from ..att_files import main
from ..registry import builds_of, file_of
from .inarybay_llvm_cases import SUITES

TESTS_DIRECTORY = pathlib.Path(__file__).resolve().parent.parent.parent / "tests" / "model"


def test_files():
    """tests/model's generated files: name -> text."""
    out = {}
    for suite in SUITES:
        for label in suite.labels:
            name = suite.case_file(label)
            for build in builds_of(name) or (None,):
                file = file_of(name, build)
                text = json.dumps({"module": "../../code/model/" + file, "mode": "run", "stdout": ""}, indent=2)
                out[file.removesuffix(".atz") + ".att"] = text + "\n"
    return out


main("builders.model", TESTS_DIRECTORY, test_files(), [suite.prefix + "*.att" for suite in SUITES])
