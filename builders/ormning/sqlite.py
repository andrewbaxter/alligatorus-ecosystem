"""good_ormning_sqlite.atz: a port of the Rust crate good-ormning (core 0.8.1, andrewbaxter/good-ormning) for
SQLite, pure metadata on the dynamic target. See docs/good-ormning.md."""

from . import sqlite_migrate, sqlite_query, sqlite_schema
from .common import module as library_module

FILE = "good_ormning_sqlite.atz"


def module(builder):
    return library_module(
        builder,
        "good_ormning_sqlite",
        '"',
        False,
        [sqlite_schema.declare, sqlite_query.declare, sqlite_migrate.declare],
        sqlite_query.exports,
    )
