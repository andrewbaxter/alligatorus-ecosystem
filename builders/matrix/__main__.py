"""Writes tests/matrix's test files from the kits (table.py) and the registry's builds of their modules, removing
stale ones: `python3 -m builders.matrix [--check]` (att_files)."""

import pathlib

from ..att_files import main
from ..registry import builds_of, file_of
from .table import test_files

DIR = pathlib.Path(__file__).resolve().parent.parent.parent / "tests" / "matrix"


def _files_of(name):
    return [file_of(name, build) for build in builds_of(name) or (None,)]


main("builders.matrix", DIR, test_files(_files_of), ["*.att"])
