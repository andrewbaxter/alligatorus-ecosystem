"""Writes tests/ormning's test files of the crate's postgres integration tests (pg_db_spec.py: a
good_ormning_pg_db_<case>.att per case, building the case's app and running it over tests/postgres/postgres_test.sh's
temporary cluster), removing stale ones: `python3 -m builders.ormning [--check]` (att_files)."""

import json
import pathlib

from ..att_files import main
from . import pg_db_spec

DIRECTORY = pathlib.Path(__file__).resolve().parent.parent.parent / "tests" / "ormning"


def _test(case):
    name = pg_db_spec.file_of(case["name"]).removesuffix(".atz")
    test = {
        "module": "../../code/ormning/" + name + ".atz",
        "mode": "build",
        "files": {"app": []},
        "check": ["sh", "../postgres/postgres_test.sh", name],
    }
    return name + ".att", json.dumps(test, indent=2) + "\n"


main("builders.ormning", DIRECTORY, dict(_test(case) for case in pg_db_spec.CASES), ["good_ormning_pg_db_*.att"])
