"""good_ormning_mariadb.atz: a port of the Rust crate good-ormning (core 0.8.1, andrewbaxter/good-ormning) for
MariaDB, pure metadata on the dynamic target. See docs/good-ormning.md."""

from . import mariadb_expr, mariadb_migrate, mariadb_query, mariadb_schema
from .common import module as library_module

FILE = "good_ormning_mariadb.atz"


def module(builder):
    return library_module(
        builder,
        "good_ormning_mariadb",
        "`",
        True,
        [mariadb_schema.declare, mariadb_expr.declare, mariadb_query.declare, mariadb_migrate.declare],
        mariadb_query.exports,
    )
