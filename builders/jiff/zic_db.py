"""jiff-dynamic-test-zic_compiler-db.atz: the whole IANA time zone database (tz 2026e, read at compile time from
eggert/tz at `TZ_COMMIT`) compiled by `zic_compile` as the module compiles, every output file (name, link target,
TZif bytes) compared with what IANA's zic made of the same files (`zic -b fat`, in `TZ_FILES` order: the order of
tz's Makefile TDATA), recorded in zic_db_expected.json by the oracle (zic_compiler.oracle_python). A difference
panics naming the file."""

import json
import pathlib

from ..eco_mb import entry
from . import kit_dynamic

TZ_REPO = "https://github.com/eggert/tz"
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
    mb = builder.module_builder
    hi = out + "_hi"
    digit = lambda: builder.call_method(builder.use("__ch"), "wrap", mb.types_int())  # noqa: E731
    value = builder.if_else(
        mb.operator_lt(digit(), builder.int_of(58)),
        mb.operator_sub(digit(), builder.int_of(48)),
        mb.operator_sub(digit(), builder.int_of(87)),
    )
    pair = mb.operator_add(mb.operator_mul(builder.use(hi), builder.int_of(16)), builder.use("__d"))
    step = builder.sequence(
        builder.let("__d", value),
        builder.if_else(
            mb.operator_lt(builder.use(hi), builder.int_of(0)),
            mb.set(builder.use(hi), builder.use("__d")),
            builder.sequence(
                builder.push(builder.use(out), builder.call_method(pair, "wrap", mb.types_byte())),
                mb.set(builder.use(hi), builder.int_of(-1)),
            ),
        ),
    )
    return [
        builder.let(out, builder.list_new(mb.types_byte())),
        builder.let(hi, builder.int_of(-1)),
        builder.foreach(builder.call(mb.eval_str_utf8(), hex_), "__ch", step),
    ]


def module(builder):
    mb = builder.module_builder
    want = json.loads(EXPECTED.read_text())
    jiff = lambda name: builder.field(builder.use("jiff"), name)  # noqa: E731
    # a name zic_compile wrote is UTF-8 (its input's bytes): `text_to_string` fails only on a bug
    not_utf8 = lambda: mb.panic(builder.string("zic_db: a file name is not UTF-8"))  # noqa: E731
    string = lambda t: builder.match_of(  # noqa: E731
        builder.call(jiff("text_to_string"), t),
        "__s",
        None,
        builder.entry("ok", builder.use("__s")),
        builder.entry("err", not_utf8()),
    )
    fail = lambda what: mb.panic(builder.concatenate(builder.string("zic_db: "), what))  # noqa: E731
    x = [
        builder.let("jiff", builder.import_local("jiff", kit_dynamic.FILE)),
        builder.let("tz", builder.import_git("tz", TZ_REPO, TZ_COMMIT)),
        builder.let("files", builder.list_new(kit_dynamic.text_t(builder))),
    ]
    for name in TZ_FILES:
        f = lambda name=name: builder.field(builder.use("tz"), name)  # noqa: E731
        read = builder.call_method(
            f(), "read", builder.record(entry("offset", builder.int_of(0)), entry("len", builder.field(f(), "len")))
        )
        x.append(builder.push(builder.use("files"), read))
    x.append(
        builder.let(
            "out",
            builder.match_of(
                builder.call(jiff("zic_compile"), builder.use("files")),
                "__r",
                None,
                builder.entry("ok", builder.use("__r")),
                builder.entry("err", mb.panic(builder.string("zic_db: zic_compile failed"))),
            ),
        )
    )
    x.append(
        builder.if_only(
            mb.operator_ne(
                builder.call_method(builder.field(builder.use("out"), "len"), "wrap", mb.types_int()),
                builder.int_of(len(want)),
            ),
            fail(builder.string("the number of files differs")),
        )
    )
    # the expected files in order (zic_compile's: by name), a link's target or "" (none)
    x.append(builder.let("names", builder.string_list(*[builder.string(n) for n, _, _ in want])))
    x.append(
        builder.let("links", builder.string_list(*[builder.string("" if lk is None else lk) for _, lk, _ in want]))
    )
    x.append(builder.let("tzifs", builder.string_list(*[builder.string(h) for _, _, h in want])))
    x.append(builder.let("i", builder.int_of(0)))
    o = lambda: builder.call_method(builder.use("out"), "get", builder.use("i"))  # noqa: E731
    link_differs = builder.match_of(
        builder.field(o(), "link"),
        "__l",
        None,
        builder.entry(
            "some",
            builder.not_(
                builder.call(
                    jiff("text_eq"),
                    builder.tuple(
                        string(builder.use("__l")), builder.call_method(builder.use("links"), "get", builder.use("i"))
                    ),
                )
            ),
        ),
        builder.entry(
            "none",
            builder.not_(
                builder.call(
                    jiff("text_eq"),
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
                builder.call(jiff("text_eq"), builder.tuple(string(builder.field(o(), "name")), builder.use("name")))
            ),
            fail(builder.concatenate(builder.string("the file names differ at "), builder.use("name"))),
        ),
        builder.if_only(
            link_differs, fail(builder.concatenate(builder.string("the link targets differ: "), builder.use("name")))
        ),
        *_hex_bytes(builder, builder.call_method(builder.use("tzifs"), "get", builder.use("i")), "__want"),
        builder.if_only(
            builder.not_(
                builder.call(jiff("bytes_eq"), builder.tuple(builder.field(o(), "tzif"), builder.use("__want")))
            ),
            fail(builder.concatenate(builder.string("the TZif data differs: "), builder.use("name"))),
        ),
        builder.increment(builder.use("i")),
    )
    x.append(builder.foreach(builder.use("names"), "name", check))
    return x
