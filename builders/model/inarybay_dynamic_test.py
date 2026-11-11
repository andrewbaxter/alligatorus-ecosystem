"""inarybay-dynamic-test.atz: the crate's basic test cases (crate_tests/src/lib.rs over inarybay_cases.py)
round-tripped on the dynamic target: each case's value written (its bytes logged as hex; the crate's expected bytes,
where it states them, are in the expected log), read back and written again; and the crate's error cases (an
overflowing length or int, a read ending early, an unknown tag) logged with the failing node and offset.
tests/model/inarybay-dynamic-test.att compares the log."""

from ..eco_mb import p
from . import iby_mirror, inarybay, inarybay_cases, inarybay_dynamic, themodel, themodel_dynamic
from .iby_mirror import Rec, Var

# (case, value, the bytes the crate states) per round trip
ROUND_TRIPS = [
    ("fixed_bytes", Rec("T1", f=bytes([1, 12, 0, 3])), None),
    ("int_singlebyte", Rec("T1", f=29), None),
    ("int_signed", Rec("T1", f=-122), None),
    ("int_multibyte_le", Rec("T1", f=-3), None),
    ("int_multibyte_be", Rec("T1", f=-3), None),
    ("int_multibyte_npo2_le", Rec("T1", f=-3), None),
    ("int_multibyte_npo2_be", Rec("T1", f=-3), None),
    ("int_multibyte_npo2_unsigned", Rec("T1", f=0x800001), [0x80, 0, 1]),
    ("bitfield_single", Rec("T1", f=5), None),
    ("bitfield_multiple", Rec("T1", f=5, g=2), None),
    ("const_int", Rec("T1"), None),
    ("align", Rec("T1", f=1, g=1), [1, 0, 0, 0, 1]),
    ("align_shift", Rec("T1", f=1, g=1), [1, 0, 0, 1]),
    ("bool_", Rec("T1", f=True), None),
    ("float_", Rec("T1", f=-32.132), None),
    ("delimited_bytes", Rec("T1", f=b"helo", g=b"1234567890"), None),
    ("dynamic_bytes", Rec("T1", f=b"hello"), None),
    ("dynamic_bytes_shared_len", Rec("T1", len=5, f=b"hello"), [5, *b"hello"]),
    ("remaining_bytes", Rec("T1", f=b"helo", g=b"1234567890"), None),
    ("dynamic_array", Rec("T1", thrusters=[Rec("Thrusters", f=7)]), None),
    ("enum", Rec("T1", august=Var("August", "December", Rec("December", f=107))), None),
    ("enum_default", Rec("T1", august=Var("August", "December", Rec("December", what=3))), None),
    ("enum_external_deps", Rec("T1", august=Var("August", "December", Rec("December", f=107))), None),
    ("string", Rec("T1", g="the last test"), None),
    ("dynamic_bytes", Rec("T1", f=b""), [0]),
]

# (label, case, value) writes the crate expects to fail (`is_err`) or succeed
WRITES = [
    ("length_overflow", "dynamic_bytes", Rec("T1", f=bytes(300))),
    ("npo2_max_plus_one", "int_multibyte_npo2_le", Rec("T1", f=1 << 23)),
    ("npo2_max", "int_multibyte_npo2_le", Rec("T1", f=(1 << 23) - 1)),
    ("npo2_min", "int_multibyte_npo2_le", Rec("T1", f=-(1 << 23))),
    ("npo2_min_minus_one", "int_multibyte_npo2_le", Rec("T1", f=-(1 << 23) - 1)),
    ("bitfield_8", "bitfield_single", Rec("T1", f=8)),
    ("bitfield_7", "bitfield_single", Rec("T1", f=7)),
]

# (label, case, bytes) reads the crate expects to fail
READS = [("short", "int_multibyte_le", [1, 2]), ("unknown_tag", "enum", [9, 0])]


def setup(e, cases, fns=None):
    """The staged setup statements: the test's target functions (`fns`, an `inarybay_formats_test.Fns`: their own
    definition set), each case's model and schema, graph and codec; the record of what the tests use (`c_<case>`,
    `g_<case>`, the types and variant handles) is returned. Yields (statements, mirrors)."""
    blk = [
        e.let("tm", e.import_local("tm", themodel.FILE)),
        e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)),
        e.let("ib", e.import_local("ib", inarybay.FILE)),
        e.let("ibd", e.import_local("ibd", inarybay_dynamic.FILE)),
    ]
    if fns is not None:
        blk += [e.let("d", e.define()), e.option_type_let(), *fns.stmts, e.finish(e.v("d"))]
    mirrors = {}
    exports = []
    for name, build in cases.items():
        m = iby_mirror.Mirror(e, name, None if fns is None else fns.names)
        blk += m.run(build)
        blk.append(e.let("g_" + name, e.call(e.fld(e.v("tmd"), "build"), e.v(name + "_m"))))
        blk.append(
            e.let(
                "c_" + name,
                e.call(e.fld(e.v("ibd"), "build"), e.rec(p("schema", e.v(name + "_s")), p("graph", e.v("g_" + name)))),
            )
        )
        exports += [p("c_" + name, e.v("c_" + name)), p("g_" + name, e.v("g_" + name))] + iby_mirror.exports(m)
        mirrors[name] = m
    blk.append(e.ret(e.rec(*exports)))
    return blk, mirrors


def hex_fn(e, top):
    """Binds `hex`, the hex digits of a byte list, as a host lambda over a digit table."""
    top.append(e.let("digits", e.list_new(e.mb.types_string(), *[e.s(c) for c in "0123456789abcdef"])))


def hex_(e, bytes_expr):
    return e.mb.labeled(
        "__hx",
        e.seq(
            e.let("__parts", e.list_new(e.mb.types_string())),
            e.foreach(
                bytes_expr,
                "__b",
                e.seq(
                    e.let("__n", e.mb.as_(e.v("__b"), e.mb.types_int())),
                    e.push(e.v("__parts"), e.call_m(e.v("digits"), "get", e.mb.operator_div(e.v("__n"), e.int_of(16)))),
                    e.push(e.v("__parts"), e.call_m(e.v("digits"), "get", e.mb.operator_mod(e.v("__n"), e.int_of(16)))),
                ),
            ),
            e.mb.return_to("__hx", e.join(e.v("__parts"), "")),
        ),
    )


def err_text(e, err):
    """The error's kind, node and offset (`-` for a write error)."""
    return e.cat(
        e.call(e.fld(e.v("ibd"), "error", "kind_name"), e.fld(err, "kind")),
        e.s(" at "),
        e.fld(err, "node"),
        e.s(" "),
        e.match_of(e.fld(err, "offset"), "__eo", None, p("some", e.to_str(e.v("__eo"))), p("none", e.dstr("-"))),
    )


def round_trip(e, k, label, case, value, prefix=""):
    """Writes `value`, reads it back, writes again; logs the hex of both writes (or the error)."""
    c = e.fld(k, "c_" + case)
    write = lambda v: e.call(e.fld(e.v("ibd"), "write"), e.tup(c, e.s(prefix), v))  # noqa: E731
    read = lambda b: e.call(e.fld(e.v("ibd"), "read"), e.tup(c, e.s(prefix), b))  # noqa: E731
    return e.mb.try_catch_finally(
        e.seq(
            e.let("__b1", write(value)),
            e.let("__b2", write(read(e.v("__b1")))),
            e.call(e.mb.log(), e.cat(e.s(label + ": "), hex_(e, e.v("__b1")), e.s(" "), hex_(e, e.v("__b2")))),
        ),
        (
            "__err",
            e.fld(e.v("ibd"), "error", "type"),
            e.call(e.mb.log(), e.cat(e.s(label + ": error "), err_text(e, e.v("__err")))),
        ),
        None,
    )


def write_only(e, k, label, case, value, prefix=""):
    c = e.fld(k, "c_" + case)
    return e.mb.try_catch_finally(
        e.seq(
            e.let("__b1", e.call(e.fld(e.v("ibd"), "write"), e.tup(c, e.s(prefix), value))),
            e.call(e.mb.log(), e.cat(e.s(label + ": ok "), hex_(e, e.v("__b1")))),
        ),
        (
            "__err",
            e.fld(e.v("ibd"), "error", "type"),
            e.call(e.mb.log(), e.cat(e.s(label + ": error "), err_text(e, e.v("__err")))),
        ),
        None,
    )


def read_only(e, k, label, case, bytes_, prefix=""):
    c = e.fld(k, "c_" + case)
    ub = e.mb.builtin("types", "ubyte")
    data = e.list_new(ub, *[e.mb.as_(e.n(b), ub) for b in bytes_])
    return e.mb.try_catch_finally(
        e.seq(
            e.let("__v", e.call(e.fld(e.v("ibd"), "read"), e.tup(c, e.s(prefix), data))),
            e.call(e.mb.log(), e.s(label + ": read")),
        ),
        (
            "__err",
            e.fld(e.v("ibd"), "error", "type"),
            e.seq(
                e.call(e.mb.log(), e.cat(e.s(label + ": error "), err_text(e, e.v("__err")))),
                e.call(e.mb.log(), e.cat(e.s(label + ": "), e.call(e.fld(e.v("ibd"), "error", "text"), e.v("__err")))),
            ),
        ),
        None,
    )


def module(e):
    blk, mirrors = setup(e, inarybay_cases.CASES)
    top = [
        e.let("tmd", e.import_local("tmd", themodel_dynamic.FILE)),
        e.let("ibd", e.import_local("ibd", inarybay_dynamic.FILE)),
        e.let("k", e.lower(e.seq(*blk))),
    ]
    hex_fn(e, top)
    k = e.v("k")
    for case, value, _ in ROUND_TRIPS:
        m = mirrors[case]
        top.append(round_trip(e, k, case, case, iby_mirror.value(m, k, iby_mirror.root_type(m), value)))
    for label, case, value in WRITES:
        m = mirrors[case]
        top.append(write_only(e, k, label, case, iby_mirror.value(m, k, iby_mirror.root_type(m), value)))
    for label, case, bytes_ in READS:
        top.append(read_only(e, k, label, case, bytes_))
    return top
