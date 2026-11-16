"""Writes tests/matrix's test files from the kits (table.py), removing stale ones: `python3 -m builders.matrix
[--check]` (att_files)."""

import pathlib

from ..att_files import main
from .table import test_files

DIR = pathlib.Path(__file__).resolve().parent.parent.parent / "tests" / "matrix"

main("builders.matrix", DIR, test_files(), ["*.att"])
