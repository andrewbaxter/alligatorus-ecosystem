"""jiff-tzdb.atz (registry): the bundled time zone database (tzdb.py), built as the module compiles, once (its
importers get the values): tz 2026e's sources read at compile time (`source_files`) through `tzdb_bundle_compile`
(tzdb_compile.py) of the database builder's kit (kit_dynamic.FILE_BUILD: jiff-dynamic.atz's functions building it,
since jiff-dynamic.atz itself imports this module for its `tzdb_bundled`)."""

from ..eco_mb import p
from . import kit_dynamic, zic_db

FILE = "jiff-tzdb.atz"


def module(e):
    """jiff-tzdb.atz: the bundled database, built as the module compiles (once: importers get the value): tz 2026e's
    sources (an import_git at zic_db.TZ_COMMIT) through FILE_BUILD's `tzdb_bundle_compile`; exports the
    bundle's fields, `names`, `tzifs` and `index` (the sources are the pinned database: their failing to compile is
    a panic)."""
    x = [e.let("jiff", e.import_local("jiff", kit_dynamic.FILE_BUILD)), *build(e)]
    # the bundle's lists (a declared record doesn't lift, so the record isn't the export): `tzdb_bundle` of them is
    # the database
    x.append(e.ret(e.rec(*[p(n, e.fld(e.v("tzdb_bundled"), n)) for n in ["names", "tzifs", "index"]])))
    return x


def lists(e):
    """Module-level statements binding `tzdb_lists`, the database (jiff-tzdb.atz's export, its three constant
    lists)."""
    return [e.let("tzdb_lists", e.import_local("tzdb", FILE))]


def build(e):
    """jiff-tzdb.atz's statements binding `tzdb_bundled`, the `tzdb_bundle` of the database, over the database
    builder's kit (kit_dynamic.FILE_BUILD) bound as `jiff`."""
    x = []
    x.append(e.let("tzdb_git", e.import_git("tz", zic_db.TZ_REPO, zic_db.TZ_COMMIT)))
    x += source_files(e, lambda: e.v("tzdb_git"))
    built = e.match_of(
        e.call(e.fld(e.v("jiff"), "tzdb_bundle_compile"), e.v("tzdb_files")),
        "tzdb_r",
        None,
        e.p("ok", e.v("tzdb_r")),
        e.p("err", e.mb.panic(e.s("jiff: the bundled time zone database failed to compile"))),
    )
    x.append(e.let("tzdb_bundled", built))
    return x


def source_files(e, tz):
    """Module-level statements binding `tzdb_files`, a `list(byte)` per source file (`text`s of the dynamic kit) of
    the git import `tz()` (a thunk), in zic_db.TZ_FILES's order."""
    out = [e.let("tzdb_files", e.list_new(kit_dynamic._text_t(e)))]
    for name in zic_db.TZ_FILES:
        f = lambda name=name: e.fld(tz(), name)  # noqa: E731
        out.append(
            e.push(
                e.v("tzdb_files"), e.call_m(f(), "read", e.rec(p("offset", e.int_of(0)), p("len", e.fld(f(), "len"))))
            )
        )
    return out
