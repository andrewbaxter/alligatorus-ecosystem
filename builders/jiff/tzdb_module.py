"""jiff_tzdb.atz (registry): the bundled time zone database (tzdb.py), built as the module compiles, once (its
importers get the values): tz 2026e's sources read at compile time (`source_files`) through `tzdb_bundle_compile`
(tzdb_compile.py) of the database builder's kit (kit_dynamic.FILE_BUILD: jiff_dynamic.atz's functions building it,
since jiff_dynamic.atz itself imports this module for its `tzdb_bundled`), flattened into the three primitive lists
every kit reads (`flat_lets`: a constant list of primitives converts and embeds as one block of data, where a list
of lists converts per element)."""

from .. import target_builder
from ..source_builder import entry
from . import kit_dynamic, zic_db

FILE = "jiff_tzdb.atz"


def module(builder):
    """jiff_tzdb.atz: the bundled database, built as the module compiles (once: importers get the value): tz 2026e's
    sources (each opened with `open_git` at zic_db.TZ_COMMIT) through FILE_BUILD's `tzdb_bundle_compile`, flattened
    (`flat_lets`); exports the record of the three flat lists, FLAT (the sources are the pinned database: their failing
    to compile is a panic)."""
    statements = [builder.let("jiff", builder.import_local("jiff", kit_dynamic.FILE_BUILD)), *build(builder)]
    statements += flat_lets(builder, lambda: builder.use("tzdb_bundled"))
    statements.append(builder.return_(builder.record(*[entry(name, builder.use(name)) for name in FLAT])))
    return statements


# The flat lists jiff_tzdb.atz exports (`flat_lets`), each bound under its name by `lists`.
FLAT = ["tzdb_name_bytes", "tzdb_data_bytes", "tzdb_index"]


def lists(builder):
    """Module-level statements binding FLAT's lists, the database (jiff_tzdb.atz's export, `flat_lets`'s constant
    lists), each under its name."""
    statements = [builder.let("tzdb_lists", builder.import_local("tzdb", FILE))]
    return statements + [builder.let(name, builder.field(builder.use("tzdb_lists"), name)) for name in FLAT]


def flat_lets(builder, bundle):
    """Module-level statements (dynamic code) flattening the `tzdb_bundle` `bundle()` (a thunk) into FLAT's three
    `list(int)`: `tzdb_name_bytes` (the names' bytes, one after another), `tzdb_data_bytes` (each stored TZif data's
    bytes, one after another) and `tzdb_index` (four per name, in order: its name's start and end in the names'
    bytes, its data's start and end in the data's bytes)."""
    module_builder = builder.module_builder

    def index():
        return builder.call_method(builder.use("tzdb_name_index"), "wrap", module_builder.types_int())

    def byte(list_, byte_name):
        return builder.push(
            builder.use(list_),
            module_builder.operator_and(
                builder.call_method(builder.use(byte_name), "wrap", module_builder.types_int()), builder.int_of(255)
            ),
        )

    def at(list_, index):
        return builder.call_method(builder.use(list_), "get", index)

    def size(list_):
        return builder.call_method(builder.field(builder.use(list_), "len"), "wrap", module_builder.types_int())

    starts = [
        builder.push(builder.use("tzdb_starts"), size("tzdb_data_bytes")),
        builder.foreach(builder.use("tzdb_tzif"), "tzdb_byte", byte("tzdb_data_bytes", "tzdb_byte")),
    ]

    def data():
        return builder.call_method(at("tzdb_data_index", index()), "wrap", module_builder.types_int())

    names = [
        builder.push(builder.use("tzdb_index"), size("tzdb_name_bytes")),
        builder.foreach(builder.use("tzdb_name"), "tzdb_byte", byte("tzdb_name_bytes", "tzdb_byte")),
        builder.push(builder.use("tzdb_index"), size("tzdb_name_bytes")),
        builder.push(builder.use("tzdb_index"), at("tzdb_starts", data())),
        builder.push(
            builder.use("tzdb_index"), at("tzdb_starts", module_builder.operator_add(data(), builder.int_of(1)))
        ),
        module_builder.set(
            builder.use("tzdb_name_index"),
            module_builder.operator_add(builder.use("tzdb_name_index"), builder.int_of(1)),
        ),
    ]
    return [
        builder.let("tzdb_data_index", builder.field(bundle(), "index")),
        *[builder.let(name, builder.list_new(module_builder.types_int())) for name in FLAT],
        builder.let("tzdb_starts", builder.list_new(module_builder.types_int())),
        builder.foreach(builder.field(bundle(), "tzifs"), "tzdb_tzif", builder.sequence(*starts)),
        builder.push(builder.use("tzdb_starts"), size("tzdb_data_bytes")),
        builder.let("tzdb_name_index", builder.int_of(0)),
        builder.foreach(builder.field(bundle(), "names"), "tzdb_name", builder.sequence(*names)),
    ]


def build(builder):
    """jiff_tzdb.atz's statements binding `tzdb_bundled`, the `tzdb_bundle` of the database, over the database
    builder's kit (kit_dynamic.FILE_BUILD) bound as `jiff`."""
    statements = []
    statements += source_files(builder)
    built = builder.match_of(
        builder.call(builder.field(builder.use("jiff"), "tzdb_bundle_compile"), builder.use("tzdb_files")),
        "tzdb_compiled",
        None,
        builder.entry("ok", builder.use("tzdb_compiled")),
        builder.entry(
            "err",
            builder.module_builder.panic(builder.string("jiff: the bundled time zone database failed to compile")),
        ),
    )
    statements.append(builder.let("tzdb_bundled", built))
    return statements


def source_files(builder):
    """Module-level statements binding `tzdb_files`, a `list(byte)` per source file (`text`s of the dynamic kit) of
    the tz repository at zic_db.TZ_COMMIT (each opened with `open_git`), in zic_db.TZ_FILES's order: each read whole
    by the const function `tzdb_file_bytes` (a file handle is evaluation-local: the read is staged where it is
    opened)."""
    module_builder = builder.module_builder
    read = builder.call_method(
        builder.use("__file"),
        "read",
        builder.record(entry("offset", builder.int_of(0)), entry("len", builder.field(builder.use("__file"), "len"))),
    )
    staged = builder.sequence(
        builder.let("__file", target_builder.graft(builder, target_builder.argument(builder, "argument"))),
        builder.return_(read),
    )
    definition = [builder.let("definer", builder.define())]
    target_builder.const_function(
        builder,
        definition,
        "tzdb_file_bytes_definition",
        "jiff_tzdb.file_bytes",
        target_builder.body(
            builder,
            target_builder.return_method(
                builder,
                target_builder.const_eval_in(
                    builder, target_builder.xx(builder), target_builder.loc(builder), builder.stage(staged)
                ),
            ),
        ),
    )
    definition.append(builder.finish(builder.use("definer")))
    definition.append(builder.return_(builder.field(builder.use("tzdb_file_bytes_definition"), "func")))
    out = [
        builder.let("tzdb_file_bytes", builder.lower(builder.sequence(*definition))),
        builder.let(
            "tzdb_source",
            module_builder.source_git(
                module_builder.string(zic_db.TZ_REPOSITORY), module_builder.string(zic_db.TZ_COMMIT)
            ),
        ),
        builder.let("tzdb_files", builder.list_new(kit_dynamic.text_type(builder))),
    ]
    for name in zic_db.TZ_FILES:
        file = module_builder.open_(module_builder.source_entry(builder.use("tzdb_source"), builder.string(name)))
        out.append(builder.push(builder.use("tzdb_files"), builder.call(builder.use("tzdb_file_bytes"), file)))
    return out
