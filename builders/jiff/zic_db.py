"""jiff-dynamic-test-zic_compiler-db.atz: the whole IANA time zone database (tz 2026e, read at compile time from
eggert/tz at `TZ_COMMIT`) compiled by `zic_compile` as the module compiles, every output file (name, link target,
TZif bytes) compared with what IANA's zic made of the same files (`zic -b fat`, in `TZ_FILES` order: the order of
tz's Makefile TDATA), recorded in zic_db_expected.json by the oracle (zic_compiler.oracle_python). A difference
panics naming the file."""

import json
import pathlib

from ..eco_mb import p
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


def _hex_bytes(e, hex_, out):
    """Statements binding `out` to the `list(byte)` of the lowercase hex digits of the string `hex_`."""
    mb = e.mb
    hi = out + "_hi"
    digit = lambda: e.call_m(e.v("__ch"), "wrap", mb.types_int())  # noqa: E731
    value = e.if_else(
        mb.operator_lt(digit(), e.int_of(58)),
        mb.operator_sub(digit(), e.int_of(48)),
        mb.operator_sub(digit(), e.int_of(87)),
    )
    pair = mb.operator_add(mb.operator_mul(e.v(hi), e.int_of(16)), e.v("__d"))
    step = e.seq(
        e.let("__d", value),
        e.if_else(
            mb.operator_lt(e.v(hi), e.int_of(0)),
            mb.set(e.v(hi), e.v("__d")),
            e.seq(e.push(e.v(out), e.call_m(pair, "wrap", mb.types_byte())), mb.set(e.v(hi), e.int_of(-1))),
        ),
    )
    return [
        e.let(out, e.list_new(mb.types_byte())),
        e.let(hi, e.int_of(-1)),
        e.foreach(e.call(mb.eval_str_utf8(), hex_), "__ch", step),
    ]


def module(e):
    mb = e.mb
    want = json.loads(EXPECTED.read_text())
    jiff = lambda name: e.fld(e.v("jiff"), name)  # noqa: E731
    # a name zic_compile wrote is UTF-8 (its input's bytes): `text_to_string` fails only on a bug
    not_utf8 = lambda: mb.panic(e.s("zic_db: a file name is not UTF-8"))  # noqa: E731
    string = lambda t: e.match_of(  # noqa: E731
        e.call(jiff("text_to_string"), t), "__s", None, e.p("ok", e.v("__s")), e.p("err", not_utf8())
    )
    fail = lambda what: mb.panic(e.cat(e.s("zic_db: "), what))  # noqa: E731
    x = [
        e.let("jiff", e.import_local("jiff", kit_dynamic.FILE)),
        e.let("tz", e.import_git("tz", TZ_REPO, TZ_COMMIT)),
        e.let("files", e.list_new(kit_dynamic.text_t(e))),
    ]
    for name in TZ_FILES:
        f = lambda name=name: e.fld(e.v("tz"), name)  # noqa: E731
        read = e.call_m(f(), "read", e.rec(p("offset", e.int_of(0)), p("len", e.fld(f(), "len"))))
        x.append(e.push(e.v("files"), read))
    x.append(
        e.let(
            "out",
            e.match_of(
                e.call(jiff("zic_compile"), e.v("files")),
                "__r",
                None,
                e.p("ok", e.v("__r")),
                e.p("err", mb.panic(e.s("zic_db: zic_compile failed"))),
            ),
        )
    )
    x.append(
        e.if_only(
            mb.operator_ne(e.call_m(e.fld(e.v("out"), "len"), "wrap", mb.types_int()), e.int_of(len(want))),
            fail(e.s("the number of files differs")),
        )
    )
    # the expected files in order (zic_compile's: by name), a link's target or "" (none)
    x.append(e.let("names", e.str_list(*[e.s(n) for n, _, _ in want])))
    x.append(e.let("links", e.str_list(*[e.s("" if lk is None else lk) for _, lk, _ in want])))
    x.append(e.let("tzifs", e.str_list(*[e.s(h) for _, _, h in want])))
    x.append(e.let("i", e.int_of(0)))
    o = lambda: e.call_m(e.v("out"), "get", e.v("i"))  # noqa: E731
    link_differs = e.match_of(
        e.fld(o(), "link"),
        "__l",
        None,
        e.p(
            "some",
            e.not_(e.call(jiff("text_eq"), e.tup(string(e.v("__l")), e.call_m(e.v("links"), "get", e.v("i"))))),
        ),
        e.p("none", e.not_(e.call(jiff("text_eq"), e.tup(e.call_m(e.v("links"), "get", e.v("i")), e.s(""))))),
    )
    check = e.seq(
        e.if_only(
            e.not_(e.call(jiff("text_eq"), e.tup(string(e.fld(o(), "name")), e.v("name")))),
            fail(e.cat(e.s("the file names differ at "), e.v("name"))),
        ),
        e.if_only(link_differs, fail(e.cat(e.s("the link targets differ: "), e.v("name")))),
        *_hex_bytes(e, e.call_m(e.v("tzifs"), "get", e.v("i")), "__want"),
        e.if_only(
            e.not_(e.call(jiff("bytes_eq"), e.tup(e.fld(o(), "tzif"), e.v("__want")))),
            fail(e.cat(e.s("the TZif data differs: "), e.v("name"))),
        ),
        e.incr(e.v("i")),
    )
    x.append(e.foreach(e.v("names"), "name", check))
    return x
