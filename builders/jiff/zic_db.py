"""jiff-dynamic-test-zic_compiler-db.atz: the whole IANA time zone database (tz 2026e, read at compile time from
eggert/tz at `TZ_COMMIT`) compiled by `zic_compile` as the module compiles, every output file (name, link target,
TZif bytes) compared with what IANA's zic made of the same files (`zic -b fat`, in `TZ_FILES` order: the order of
tz's Makefile TDATA), recorded in zic_db_expected.json by the oracle (zic_compiler.oracle_python). A difference
panics naming the file."""

import json
import pathlib

from ..source_builder import entry
from . import kit_dynamic

TZ_REPOSITORY = "https://github.com/eggert/tz"
TZ_COMMIT = "039ef27cc5f062a2055cb67435d6d71adbefd27d"
TZ_FILES = [
    "africa",
    "antarctica",
    "asia",
    "australasia",
    "europe",
    "northamerica",
    "southamerica",
    "etcetera",
    "factory",
    "backward",
]
EXPECTED = pathlib.Path(__file__).resolve().parent / "zic_db_expected.json"


def _hex_bytes(builder, hex_, out):
    """Statements binding `out` to the `list(byte)` of the lowercase hex digits of the string `hex_`."""
    module_builder = builder.module_builder
    high_name = out + "_high"
    digit = lambda: builder.call_method(builder.use("__character"), "wrap", module_builder.types_int())  # noqa: E731
    value = builder.if_else(
        module_builder.operator_lt(digit(), builder.int_of(58)),
        module_builder.operator_sub(digit(), builder.int_of(48)),
        module_builder.operator_sub(digit(), builder.int_of(87)),
    )
    pair = module_builder.operator_add(
        module_builder.operator_mul(builder.use(high_name), builder.int_of(16)), builder.use("__digit")
    )
    step = builder.sequence(
        builder.let("__digit", value),
        builder.if_else(
            module_builder.operator_lt(builder.use(high_name), builder.int_of(0)),
            module_builder.set(builder.use(high_name), builder.use("__digit")),
            builder.sequence(
                builder.push(builder.use(out), builder.call_method(pair, "wrap", module_builder.types_byte())),
                module_builder.set(builder.use(high_name), builder.int_of(-1)),
            ),
        ),
    )
    return [
        builder.let(out, builder.list_new(module_builder.types_byte())),
        builder.let(high_name, builder.int_of(-1)),
        builder.foreach(builder.call(module_builder.eval_str_utf8(), hex_), "__character", step),
    ]


def module(builder):
    module_builder = builder.module_builder
    want = json.loads(EXPECTED.read_text())
    jiff = lambda name: builder.field(builder.use("jiff"), name)  # noqa: E731
    # a name zic_compile wrote is UTF-8 (its input's bytes): `text_to_string` fails only on a bug
    not_utf8 = lambda: module_builder.panic(builder.string("zic_db: a file name is not UTF-8"))  # noqa: E731
    string = lambda text: builder.match_of(  # noqa: E731
        builder.call(jiff("text_to_string"), text),
        "__string",
        None,
        builder.entry("ok", builder.use("__string")),
        builder.entry("err", not_utf8()),
    )
    fail = lambda what: module_builder.panic(builder.concatenate(builder.string("zic_db: "), what))  # noqa: E731
    statements = [
        builder.let("jiff", builder.import_local("jiff", kit_dynamic.FILE)),
        builder.let("tz", builder.import_git("tz", TZ_REPOSITORY, TZ_COMMIT)),
        builder.let("files", builder.list_new(kit_dynamic.text_type(builder))),
    ]
    for name in TZ_FILES:
        source_file = lambda name=name: builder.field(builder.use("tz"), name)  # noqa: E731
        read = builder.call_method(
            source_file(),
            "read",
            builder.record(entry("offset", builder.int_of(0)), entry("len", builder.field(source_file(), "len"))),
        )
        statements.append(builder.push(builder.use("files"), read))
    statements.append(
        builder.let(
            "outputs",
            builder.match_of(
                builder.call(jiff("zic_compile"), builder.use("files")),
                "__result",
                None,
                builder.entry("ok", builder.use("__result")),
                builder.entry("err", module_builder.panic(builder.string("zic_db: zic_compile failed"))),
            ),
        )
    )
    statements.append(
        builder.if_only(
            module_builder.operator_ne(
                builder.call_method(builder.field(builder.use("outputs"), "len"), "wrap", module_builder.types_int()),
                builder.int_of(len(want)),
            ),
            fail(builder.string("the number of files differs")),
        )
    )
    # the expected files in order (zic_compile's: by name), a link's target or "" (none)
    statements.append(builder.let("names", builder.string_list(*[builder.string(name) for name, _, _ in want])))
    statements.append(
        builder.let(
            "links", builder.string_list(*[builder.string("" if link is None else link) for _, link, _ in want])
        )
    )
    statements.append(builder.let("tzifs", builder.string_list(*[builder.string(tzif_hex) for _, _, tzif_hex in want])))
    statements.append(builder.let("i", builder.int_of(0)))
    output = lambda: builder.call_method(builder.use("outputs"), "get", builder.use("i"))  # noqa: E731
    link_differs = builder.match_of(
        builder.field(output(), "link"),
        "__link",
        None,
        builder.entry(
            "some",
            builder.not_(
                builder.call(
                    jiff("text_equal"),
                    builder.tuple(
                        string(builder.use("__link")),
                        builder.call_method(builder.use("links"), "get", builder.use("i")),
                    ),
                )
            ),
        ),
        builder.entry(
            "none",
            builder.not_(
                builder.call(
                    jiff("text_equal"),
                    builder.tuple(
                        builder.call_method(builder.use("links"), "get", builder.use("i")), builder.string("")
                    ),
                )
            ),
        ),
    )
    check = builder.sequence(
        builder.if_only(
            builder.not_(
                builder.call(
                    jiff("text_equal"), builder.tuple(string(builder.field(output(), "name")), builder.use("name"))
                )
            ),
            fail(builder.concatenate(builder.string("the file names differ at "), builder.use("name"))),
        ),
        builder.if_only(
            link_differs, fail(builder.concatenate(builder.string("the link targets differ: "), builder.use("name")))
        ),
        *_hex_bytes(builder, builder.call_method(builder.use("tzifs"), "get", builder.use("i")), "__want"),
        builder.if_only(
            builder.not_(
                builder.call(jiff("bytes_equal"), builder.tuple(builder.field(output(), "tzif"), builder.use("__want")))
            ),
            fail(builder.concatenate(builder.string("the TZif data differs: "), builder.use("name"))),
        ),
        builder.increment(builder.use("i")),
    )
    statements.append(builder.foreach(builder.use("names"), "name", check))
    return statements
