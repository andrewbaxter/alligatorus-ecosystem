"""jiff-tzdb.atz (registry): the bundled time zone database (tzdb.py), built as the module compiles, once (its
importers get the values): tz 2026e's sources read at compile time (`source_files`) through `tzdb_bundle_compile`
(tzdb_compile.py) of the database builder's kit (kit_dynamic.FILE_BUILD: jiff-dynamic.atz's functions building it,
since jiff-dynamic.atz itself imports this module for its `tzdb_bundled`), flattened into the three primitive lists
every kit reads (`flat_lets`: a constant list of primitives converts and embeds as one block of data, where a list
of lists converts per element)."""

from ..eco_mb import p
from . import kit_dynamic, zic_db

FILE = "jiff-tzdb.atz"


def module(e):
    """jiff-tzdb.atz: the bundled database, built as the module compiles (once: importers get the value): tz 2026e's
    sources (an import_git at zic_db.TZ_COMMIT) through FILE_BUILD's `tzdb_bundle_compile`, flattened (`flat_lets`);
    exports the record of the three flat lists, FLAT (the sources are the pinned database: their failing to compile
    is a panic)."""
    x = [e.let("jiff", e.import_local("jiff", kit_dynamic.FILE_BUILD)), *build(e)]
    x += flat_lets(e, lambda: e.v("tzdb_bundled"))
    x.append(e.ret(e.rec(*[p(n, e.v(n)) for n in FLAT])))
    return x


# The flat lists jiff-tzdb.atz exports (`flat_lets`), each bound under its name by `lists`.
FLAT = ["tzdb_name_bytes", "tzdb_data_bytes", "tzdb_index"]


def lists(e):
    """Module-level statements binding FLAT's lists, the database (jiff-tzdb.atz's export, `flat_lets`'s constant
    lists), each under its name."""
    x = [e.let("tzdb_lists", e.import_local("tzdb", FILE))]
    return x + [e.let(n, e.fld(e.v("tzdb_lists"), n)) for n in FLAT]


def flat_lets(e, bundle):
    """Module-level statements (dynamic code) flattening the `tzdb_bundle` `bundle()` (a thunk) into FLAT's three
    `list(int)`: `tzdb_name_bytes` (the names' bytes, one after another), `tzdb_data_bytes` (each stored TZif data's
    bytes, one after another) and `tzdb_index` (four per name, in order: its name's start and end in the names'
    bytes, its data's start and end in the data's bytes)."""
    mb = e.mb
    i = lambda: e.call_m(e.v("tzdb_i"), "wrap", mb.types_int())  # noqa: E731

    def byte(list_, b):
        return e.push(e.v(list_), mb.operator_and(e.call_m(e.v(b), "wrap", mb.types_int()), e.int_of(255)))

    def at(list_, index):
        return e.call_m(e.v(list_), "get", index)

    def size(list_):
        return e.call_m(e.fld(e.v(list_), "len"), "wrap", mb.types_int())

    starts = [
        e.push(e.v("tzdb_starts"), size("tzdb_data_bytes")),
        e.foreach(e.v("tzdb_t"), "tzdb_b", byte("tzdb_data_bytes", "tzdb_b")),
    ]
    data = lambda: e.call_m(at("tzdb_which", i()), "wrap", mb.types_int())  # noqa: E731
    names = [
        e.push(e.v("tzdb_index"), size("tzdb_name_bytes")),
        e.foreach(e.v("tzdb_n"), "tzdb_b", byte("tzdb_name_bytes", "tzdb_b")),
        e.push(e.v("tzdb_index"), size("tzdb_name_bytes")),
        e.push(e.v("tzdb_index"), at("tzdb_starts", data())),
        e.push(e.v("tzdb_index"), at("tzdb_starts", mb.operator_add(data(), e.int_of(1)))),
        mb.set(e.v("tzdb_i"), mb.operator_add(e.v("tzdb_i"), e.int_of(1))),
    ]
    return [
        e.let("tzdb_which", e.fld(bundle(), "index")),
        *[e.let(n, e.list_new(mb.types_int())) for n in FLAT],
        e.let("tzdb_starts", e.list_new(mb.types_int())),
        e.foreach(e.fld(bundle(), "tzifs"), "tzdb_t", e.seq(*starts)),
        e.push(e.v("tzdb_starts"), size("tzdb_data_bytes")),
        e.let("tzdb_i", e.int_of(0)),
        e.foreach(e.fld(bundle(), "names"), "tzdb_n", e.seq(*names)),
    ]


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
