"""good_ormning_pg.atz: a port of the Rust crate good-ormning (core 0.8.1, andrewbaxter/good-ormning) for
PostgreSQL, pure metadata on the dynamic target. See docs/good-ormning.md."""

from . import pg_migrate, pg_query, pg_schema
from .common import module as library_module

FILE = "good_ormning_pg.atz"


def module(builder):
    return library_module(
        builder,
        "good_ormning_pg",
        '"',
        False,
        [pg_schema.declare, pg_query.declare, pg_migrate.declare],
        pg_query.exports,
    )
