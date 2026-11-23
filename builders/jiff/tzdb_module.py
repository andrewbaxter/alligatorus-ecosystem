"""jiff-tzdb.atz (registry): the bundled time zone database (tzdb.py), built as the module compiles, once (its
importers get the values): tz 2026e's sources read at compile time (`source_files`) through `tzdb_bundle_compile`
(tzdb_compile.py) of the database builder's kit (kit_dynamic.FILE_BUILD: jiff-dynamic.atz's functions building it,
since jiff-dynamic.atz itself imports this module for its `tzdb_bundled`), flattened into the three primitive lists
every kit reads (`flat_lets`: a constant list of primitives converts and embeds as one block of data, where a list
of lists converts per element)."""

from ..eco_mb import entry
from . import kit_dynamic, zic_db

FILE = "jiff-tzdb.atz"


def module(builder):
    """jiff-tzdb.atz: the bundled database, built as the module compiles (once: importers get the value): tz 2026e's
    sources (an import_git at zic_db.TZ_COMMIT) through FILE_BUILD's `tzdb_bundle_compile`, flattened (`flat_lets`);
    exports the record of the three flat lists, FLAT (the sources are the pinned database: their failing to compile
    is a panic)."""
    x = [builder.let("jiff", builder.import_local("jiff", kit_dynamic.FILE_BUILD)), *build(builder)]
    x += flat_lets(builder, lambda: builder.use("tzdb_bundled"))
    x.append(builder.return_(builder.record(*[entry(n, builder.use(n)) for n in FLAT])))
    return x


# The flat lists jiff-tzdb.atz exports (`flat_lets`), each bound under its name by `lists`.
FLAT = ["tzdb_name_bytes", "tzdb_data_bytes", "tzdb_index"]


def lists(builder):
    """Module-level statements binding FLAT's lists, the database (jiff-tzdb.atz's export, `flat_lets`'s constant
    lists), each under its name."""
    x = [builder.let("tzdb_lists", builder.import_local("tzdb", FILE))]
    return x + [builder.let(n, builder.field(builder.use("tzdb_lists"), n)) for n in FLAT]


def flat_lets(builder, bundle):
    """Module-level statements (dynamic code) flattening the `tzdb_bundle` `bundle()` (a thunk) into FLAT's three
    `list(int)`: `tzdb_name_bytes` (the names' bytes, one after another), `tzdb_data_bytes` (each stored TZif data's
    bytes, one after another) and `tzdb_index` (four per name, in order: its name's start and end in the names'
    bytes, its data's start and end in the data's bytes)."""
    mb = builder.module_builder
    i = lambda: builder.call_method(builder.use("tzdb_i"), "wrap", mb.types_int())  # noqa: E731

    def byte(list_, b):
        return builder.push(
            builder.use(list_),
            mb.operator_and(builder.call_method(builder.use(b), "wrap", mb.types_int()), builder.int_of(255)),
        )

    def at(list_, index):
        return builder.call_method(builder.use(list_), "get", index)

    def size(list_):
        return builder.call_method(builder.field(builder.use(list_), "len"), "wrap", mb.types_int())

    starts = [
        builder.push(builder.use("tzdb_starts"), size("tzdb_data_bytes")),
        builder.foreach(builder.use("tzdb_t"), "tzdb_b", byte("tzdb_data_bytes", "tzdb_b")),
    ]
    data = lambda: builder.call_method(at("tzdb_which", i()), "wrap", mb.types_int())  # noqa: E731
    names = [
        builder.push(builder.use("tzdb_index"), size("tzdb_name_bytes")),
        builder.foreach(builder.use("tzdb_n"), "tzdb_b", byte("tzdb_name_bytes", "tzdb_b")),
        builder.push(builder.use("tzdb_index"), size("tzdb_name_bytes")),
        builder.push(builder.use("tzdb_index"), at("tzdb_starts", data())),
        builder.push(builder.use("tzdb_index"), at("tzdb_starts", mb.operator_add(data(), builder.int_of(1)))),
        mb.set(builder.use("tzdb_i"), mb.operator_add(builder.use("tzdb_i"), builder.int_of(1))),
    ]
    return [
        builder.let("tzdb_which", builder.field(bundle(), "index")),
        *[builder.let(n, builder.list_new(mb.types_int())) for n in FLAT],
        builder.let("tzdb_starts", builder.list_new(mb.types_int())),
        builder.foreach(builder.field(bundle(), "tzifs"), "tzdb_t", builder.sequence(*starts)),
        builder.push(builder.use("tzdb_starts"), size("tzdb_data_bytes")),
        builder.let("tzdb_i", builder.int_of(0)),
        builder.foreach(builder.field(bundle(), "names"), "tzdb_n", builder.sequence(*names)),
    ]


def build(builder):
    """jiff-tzdb.atz's statements binding `tzdb_bundled`, the `tzdb_bundle` of the database, over the database
    builder's kit (kit_dynamic.FILE_BUILD) bound as `jiff`."""
    x = []
    x.append(builder.let("tzdb_git", builder.import_git("tz", zic_db.TZ_REPO, zic_db.TZ_COMMIT)))
    x += source_files(builder, lambda: builder.use("tzdb_git"))
    built = builder.match_of(
        builder.call(builder.field(builder.use("jiff"), "tzdb_bundle_compile"), builder.use("tzdb_files")),
        "tzdb_r",
        None,
        builder.entry("ok", builder.use("tzdb_r")),
        builder.entry(
            "err",
            builder.module_builder.panic(builder.string("jiff: the bundled time zone database failed to compile")),
        ),
    )
    x.append(builder.let("tzdb_bundled", built))
    return x


def source_files(builder, tz):
    """Module-level statements binding `tzdb_files`, a `list(byte)` per source file (`text`s of the dynamic kit) of
    the git import `tz()` (a thunk), in zic_db.TZ_FILES's order."""
    out = [builder.let("tzdb_files", builder.list_new(kit_dynamic.text_t(builder)))]
    for name in zic_db.TZ_FILES:
        f = lambda name=name: builder.field(tz(), name)  # noqa: E731
        out.append(
            builder.push(
                builder.use("tzdb_files"),
                builder.call_method(
                    f(),
                    "read",
                    builder.record(entry("offset", builder.int_of(0)), entry("len", builder.field(f(), "len"))),
                ),
            )
        )
    return out
