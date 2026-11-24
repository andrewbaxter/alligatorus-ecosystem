"""Writes tests/jiff's test files for the test roots (table.py: a root per kit, area and part, the database's root
and the now area's check apps), one per build of each root (registry.py: the llvm kit's a file per triple), removing
stale ones: `python3 -m builders.jiff [--check]` (att_files). A dynamic root's checks run as it builds; an llvm or js
root runs printing nothing; a now app is run by tests/jiff/jiff_now.py under its target (the triple, or js)."""

import json
import pathlib

from ..att_files import main
from ..registry import builds_of, file_of
from . import table

DIRECTORY = pathlib.Path(__file__).resolve().parent.parent.parent / "tests" / "jiff"


def _test(name, build):
    file = file_of(name, build)
    test = {"module": "../../code/jiff/" + file, "mode": "build"}
    if name in table.NOW_ROOTS.values():
        test["files"] = {"app": []}
        test["check"] = ["python3", "jiff_now.py", build or "js"]
        test["timeout"] = 600000
    elif not name.startswith("jiff_dynamic_"):
        test["mode"] = "run"
        test["stdout"] = ""
    return file.removesuffix(".atz") + ".att", json.dumps(test, indent=2) + "\n"


def test_files():
    """tests/jiff's generated files: name -> text."""
    names = [name for name, _, _ in table.entries(table.KITS)] + list(table.NOW_ROOTS.values())
    return dict(_test(name, build) for name in names for build in builds_of(name) or (None,))


main("builders.jiff", DIRECTORY, test_files(), ["jiff_*_test_*.att"])
