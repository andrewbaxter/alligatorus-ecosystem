"""Writes tests/ormning's test files of the crate's postgres integration tests (pg_db_spec.py: a
good-ormning-pg-db-<case>.att per case, building the case's app and running it over tests/postgres/postgres-test.sh's
temporary cluster), removing stale ones: `python3 -m builders.ormning [--check]` (att_files)."""

import json
import pathlib

from ..att_files import main
from . import pg_db_spec

DIR = pathlib.Path(__file__).resolve().parent.parent.parent / "tests" / "ormning"


def _test(case):
    name = pg_db_spec.file_of(case["name"]).removesuffix(".atz")
    test = {
        "module": "../../code/ormning/" + name + ".atz",
        "mode": "build",
        "files": {"app": []},
        "check": ["sh", "../postgres/postgres-test.sh", name],
    }
    return name + ".att", json.dumps(test, indent=2) + "\n"


main("builders.ormning", DIR, dict(_test(c) for c in pg_db_spec.CASES), ["good-ormning-pg-db-*.att"])
