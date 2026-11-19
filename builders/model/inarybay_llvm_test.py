"""inarybay-llvm-test.atz: the crate's basic test cases (inarybay_cases.py, as inarybay-dynamic-test.atz runs them)
on the llvm target, an llvm app exiting with the number of failed checks: each round trip's value written (its bytes
compared with the bytes the dynamic target writes), read back and written again (the same bytes); the writes the
crate expects to fail failing with a `range` error, the others writing their bytes; the reads it expects to fail
failing with their error's kind at their offset. The `const_int` case's `T1` has no fields (a zero-field struct:
themodel-llvm)."""

from ..apps import AppTest
from ..core import values
from ..eco_mb import p
from . import iby_mirror, inarybay_cases, inarybay_llvm, themodel, themodel_llvm
from .iby_llvm_check import setup_module
from .iby_llvm_fns import LlvmFns
from .iby_mirror import Rec, Var, data_of

CASES = inarybay_cases.CASES

# (case, value, the bytes written: inarybay-dynamic-test.expected)
ROUND_TRIPS = [
    ("fixed_bytes", Rec("T1", f=bytes([1, 12, 0, 3])), "010c0003"),
    ("int_singlebyte", Rec("T1", f=29), "1d"),
    ("int_signed", Rec("T1", f=-122), "86"),
    ("int_multibyte_le", Rec("T1", f=-3), "fdffffff"),
    ("int_multibyte_be", Rec("T1", f=-3), "fffffffd"),
    ("int_multibyte_npo2_le", Rec("T1", f=-3), "fdffff"),
    ("int_multibyte_npo2_be", Rec("T1", f=-3), "fffffd"),
    ("int_multibyte_npo2_unsigned", Rec("T1", f=0x800001), "800001"),
    ("bitfield_single", Rec("T1", f=5), "05"),
    ("bitfield_multiple", Rec("T1", f=5, g=2), "15"),
    ("const_int", Rec("T1"), "21000000"),
    ("align", Rec("T1", f=1, g=1), "0100000001"),
    ("align_shift", Rec("T1", f=1, g=1), "01000001"),
    ("bool_", Rec("T1", f=True), "01"),
    ("float_", Rec("T1", f=-32.132), "37894160e51040c0"),
    ("delimited_bytes", Rec("T1", f=b"helo", g=b"1234567890"), "313233343536373839300a0a68656c6f"),
    ("dynamic_bytes", Rec("T1", f=b"hello"), "0568656c6c6f"),
    ("dynamic_bytes_shared_len", Rec("T1", len=5, f=b"hello"), "0568656c6c6f"),
    ("remaining_bytes", Rec("T1", f=b"helo", g=b"1234567890"), "68656c6f31323334353637383930"),
    ("dynamic_array", Rec("T1", thrusters=[Rec("Thrusters", f=7)]), "0107"),
    ("enum", Rec("T1", august=Var("August", "December", Rec("December", f=107))), "016b"),
    ("enum_default", Rec("T1", august=Var("August", "December", Rec("December", what=3))), "03"),
    ("enum_external_deps", Rec("T1", august=Var("August", "December", Rec("December", f=107))), "016b"),
    ("string", Rec("T1", g="the last test"), "746865206c6173742074657374"),
    ("dynamic_bytes", Rec("T1", f=b""), "00"),
]

# (case, value, the bytes written or None: a range error)
WRITES = [
    ("dynamic_bytes", Rec("T1", f=bytes(300)), None),
    ("int_multibyte_npo2_le", Rec("T1", f=1 << 23), None),
    ("int_multibyte_npo2_le", Rec("T1", f=(1 << 23) - 1), "ffff7f"),
    ("int_multibyte_npo2_le", Rec("T1", f=-(1 << 23)), "000080"),
    ("int_multibyte_npo2_le", Rec("T1", f=-(1 << 23) - 1), None),
    ("bitfield_single", Rec("T1", f=8), None),
    ("bitfield_single", Rec("T1", f=7), "07"),
]

# (case, bytes, the error's kind, its offset)
READS = [("int_multibyte_le", [1, 2], "eof", 0), ("enum", [9, 0], "tag", 1)]

# Reads over a view into a larger buffer (the message's bytes between other bytes: the reader is given the
# `sub` slice of them, read in place): (case, the bytes before, the message's bytes (the round trip's), the bytes
# after). Each checks the position (where the message ends in the view), then overwrites the whole buffer and
# writes the value read: the same bytes (what the value holds was copied out; the buffer is free to change).
SLICE_READS = [
    ("delimited_bytes", [0xEE, 0x0A], "313233343536373839300a0a68656c6f", [0x0A, 0x0A, 0xFF]),
    ("string", [0x00], "746865206c6173742074657374", [0x41, 0x42]),
    ("dynamic_bytes", [0x05, 0x05], "0568656c6c6f", [0x01]),
]
# An error over a view: the offset is the view's (case, before, bytes, after, kind, offset).
SLICE_ERRS = [("delimited_bytes", [0x0A, 0x0A], "3132", [0x0A, 0x0A], "unterminated", 0)]

PRIMS = ["i1", "i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64", "f32", "f64", "usize"]


class Values:
    """Llvm values of mirror types in the app's entry: statements made along the way (the owned vecs filled) go to
    `stmts`."""

    def __init__(self, e, lo, case, m):
        self.e, self.lo, self.case, self.m = e, lo, case, m
        self.stmts = []
        self.n = 0

    def fresh(self):
        self.n += 1
        return f"__{self.case}_{self.n}"

    def vec(self, info, elems):
        e, lo = self.e, self.lo
        v = self.fresh()
        self.stmts.append(e.let(v, e.call(lo(info + "_new"), e.tup())))
        for x in elems:
            self.stmts.append(e.call(e.fld(e.v(v), "push"), x))
        return e.v(v)

    def of(self, t_, v):
        e, lo, m = self.e, self.lo, self.m
        t_ = data_of(t_)
        if t_[0] == "named":
            name = t_[1]
            if name in m.records:
                fields = [(f, self.of(ft, v.fields[f])) for f, ft in m.records[name]]
                if not fields:
                    return e.call(e.lower(e.fld(e.v("values"), "zero")), lo(f"{self.case}_t_{name}"))
                return e.mb.as_(e.rec(*[p(f, x) for f, x in fields]), lo(f"{self.case}_t_{name}"))
            pt = dict(m.unions[name])[v.variant]
            payload = e.tup() if pt is None else self.of(pt, v.payload)
            return e.call(
                e.lower(e.fld(e.v("tml"), "make")),
                e.tup(lo("g_" + self.case), lo(f"{self.case}_v_{name}_{v.variant}"), payload),
            )
        if t_[0] == "int":
            return e.mb.as_(e.n(v), lo("t_" + ("i" if t_[1] else "u") + str(t_[2])))
        if t_[0] == "bool":
            return e.mb.as_(e.b(v), lo("t_i1"))
        if t_[0] == "float":
            return e.mb.as_(e.n(v), lo("t_f" + str(t_[1])))
        if t_[0] in ("vec", "string"):
            data = v.encode() if isinstance(v, str) else v
            return self.vec("bytes_" + self.case, [e.mb.as_(e.n(b), lo("t_u8")) for b in data])
        if t_[0] == "list":
            return self.vec(list_info(self.case, t_[1]), [self.of(t_[1], x) for x in v])
        raise ValueError(t_)


def list_info(case, elem_t):
    return f"{case}_list_{'_'.join(str(x) for x in data_of(elem_t))}"


def list_types(m):
    """The element types of the lists in the mirror's records."""
    out = []

    def walk(t_):
        t_ = data_of(t_)
        if t_[0] == "list":
            if t_[1] not in out:
                out.append(t_[1])
            walk(t_[1])
        if t_[0] == "option":
            walk(t_[1])

    for fields in m.records.values():
        for _, ft in fields:
            walk(ft)
    return out


QUAL = "inarybay_llvm_test"
SETUP_FILE = "inarybay-llvm-test-setup.atz"


def _cases():
    return (
        {name for name, _, _ in ROUND_TRIPS}
        | {name for name, _, _ in WRITES}
        | {name for name, *_ in READS + SLICE_READS + SLICE_ERRS}
    )


def _mirrors(e, cases):
    """The cases' mirrors, run (their statements made: `run` yields them)."""
    out = {}
    for name, build in CASES.items():
        if name in cases:
            m = iby_mirror.Mirror(e, name, None)
            out[name] = (m, m.run(build))
    return out


def module(e, part="test"):
    if part == "setup":
        return setup_module(e, QUAL, {k: v for k, v in CASES.items() if k in _cases()}, LlvmFns(e, QUAL))
    mb = e.mb
    app = AppTest(e, "llvm")
    for prim in PRIMS:
        app.prim(prim)
    check = app.lower()
    top = app.top
    lo = app.lo
    cases = _cases()
    top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
    top.append(e.let("tml", e.import_local("tml", themodel_llvm.FILE)))
    top.append(e.let("ibl", e.import_local("ibl", inarybay_llvm.FILE)))
    top.append(e.let("values", e.import_local("values", values.FILE)))
    top.append(e.let("ts", e.import_local("ts", SETUP_FILE)))
    top.append(e.let("k", e.call(e.fld(e.v("ts"), "setup"), e.tup())))
    mirrors = {name: m for name, (m, _) in _mirrors(e, cases).items()}
    k = e.v("k")
    for name, m in mirrors.items():
        top.append(e.let("g_" + name, e.fld(k, "g_" + name)))
        top.append(e.let("c_" + name, e.fld(k, "c_" + name)))
        for r in [*m.records, *m.unions]:
            top.append(e.let(f"{name}_h_{r}", e.fld(k, f"{name}_h_{r}")))
            top.append(e.let(f"{name}_t_{r}", e.call_m(e.v("g_" + name), "type", e.v(f"{name}_h_{r}"))))
        for u, vs in m.unions.items():
            for vn, _ in vs:
                top.append(e.let(f"{name}_v_{u}_{vn}", e.fld(k, f"{name}_v_{u}_{vn}")))
        top.append(e.let("bytes_" + name, e.call_m0(e.v("g_" + name), "bytes")))
        for et in list_types(m):
            info = list_info(name, et)
            top.append(e.let(info, e.call_m(e.v("g_" + name), "list", m.ref(("list", et)))))
            top.append(e.let(info + "_new", e.call_m0(e.v(info), "new")))
        top.append(e.let(f"bytes_{name}_new", e.call_m0(e.v("bytes_" + name), "new")))

    def ibl(n):
        return e.lower(e.fld(e.v("ibl"), n))

    def same(var, hex_):
        """Whether the byte vec `var` holds the bytes of `hex_`."""
        data = bytes.fromhex(hex_)
        cond = e.eq(e.fld(e.v(var), "len"), e.n(len(data)))
        for i, b in enumerate(data):
            cond = e.if_else(cond, e.eq(e.call(e.fld(e.v(var), "at"), e.n(i)), e.n(b)), mb.as_(e.b(False), lo("t_i1")))
        return cond

    def write(case, v):
        return e.call(ibl("write"), e.tup(lo("c_" + case), e.s(""), v))

    def read(case, b):
        """The byte vec `b` read through its slice."""
        return e.call(ibl("read"), e.tup(lo("c_" + case), e.s(""), e.call(e.fld(b, "slice"), e.tup())))

    def caught(body_, on_err):
        return mb.try_catch_finally(body_, ("__err", lo("err_t"), on_err), None)

    top.append(e.let("err_t", e.fld(e.v("ibl"), "error", "type")))
    checks = []
    for i, (case, value, hex_) in enumerate(ROUND_TRIPS):
        vals = Values(e, lo, case, mirrors[case])
        v = vals.of(iby_mirror.root_type(mirrors[case]), value)
        b1, r, b2 = f"__b1_{i}", f"__r_{i}", f"__b2_{i}"
        checks.append(
            caught(
                e.seq(
                    *vals.stmts,
                    e.let(f"__v_{i}", v),
                    e.let(b1, write(case, e.v(f"__v_{i}"))),
                    check(same(b1, hex_)),
                    e.let(r, read(case, e.v(b1))),
                    check(e.eq(e.fld(e.v(r), "pos"), e.n(len(bytes.fromhex(hex_))))),
                    e.let(f"__v2_{i}", e.fld(e.v(r), "value")),
                    e.let(b2, write(case, e.v(f"__v2_{i}"))),
                    check(same(b2, hex_)),
                ),
                e.seq(
                    check(mb.as_(e.b(False), lo("t_i1"))),
                    check(mb.as_(e.b(False), lo("t_i1"))),
                    check(mb.as_(e.b(False), lo("t_i1"))),
                ),
            )
        )
    for i, (case, value, hex_) in enumerate(WRITES):
        vals = Values(e, lo, f"{case}", mirrors[case])
        vals.n = 1000 + 10 * i
        v = vals.of(iby_mirror.root_type(mirrors[case]), value)
        wv, wb = f"__wv_{i}", f"__wb_{i}"
        if hex_ is None:
            ok = check(mb.as_(e.b(False), lo("t_i1")))
            err = check(
                e.match_of(
                    e.fld(e.v("__err"), "kind"),
                    "__ek",
                    mb.as_(e.b(False), lo("t_i1")),
                    p("range", mb.as_(e.b(True), lo("t_i1"))),
                )
            )
        else:
            ok = check(same(wb, hex_))
            err = check(mb.as_(e.b(False), lo("t_i1")))
        checks.append(caught(e.seq(*vals.stmts, e.let(wv, v), e.let(wb, write(case, e.v(wv))), ok), e.seq(err)))
    for i, (case, data, kind, offset) in enumerate(READS):
        rb, rr = f"__rb_{i}", f"__rr_{i}"
        checks.append(
            caught(
                e.seq(
                    e.let(rb, e.call(lo(f"bytes_{case}_new"), e.tup())),
                    *[e.call(e.fld(e.v(rb), "push"), mb.as_(e.n(b), lo("t_u8"))) for b in data],
                    e.let(rr, read(case, e.v(rb))),
                    check(mb.as_(e.b(False), lo("t_i1"))),
                ),
                e.seq(
                    check(
                        e.if_else(
                            e.match_of(
                                e.fld(e.v("__err"), "offset"),
                                "__eo",
                                None,
                                p("some", e.eq(e.v("__eo"), e.n(offset))),
                                p("none", mb.as_(e.b(False), lo("t_i1"))),
                            ),
                            e.match_of(
                                e.fld(e.v("__err"), "kind"),
                                "__ek",
                                mb.as_(e.b(False), lo("t_i1")),
                                p(kind, mb.as_(e.b(True), lo("t_i1"))),
                            ),
                            mb.as_(e.b(False), lo("t_i1")),
                        )
                    )
                ),
            )
        )

    def buffer(name, case, data):
        """Statements binding `name` to a new byte vec of `data`."""
        return [
            e.let(name, e.call(lo(f"bytes_{case}_new"), e.tup())),
            *[e.call(e.fld(e.v(name), "push"), mb.as_(e.n(b), lo("t_u8"))) for b in data],
        ]

    def view(name, before, n):
        """The `n` bytes of the byte vec `name` after the first `before`: a sub-slice."""
        return e.call(
            e.fld(e.call(e.fld(e.v(name), "slice"), e.tup()), "sub"),
            e.tup(mb.as_(e.n(before), lo("t_usize")), mb.as_(e.n(before + n), lo("t_usize"))),
        )

    def read_view(case, name, before, n):
        return e.call(ibl("read"), e.tup(lo("c_" + case), e.s(""), view(name, before, n)))

    for i, (case, before, hex_, after) in enumerate(SLICE_READS):
        msg = bytes.fromhex(hex_)
        data = before + list(msg) + after
        sb, sr, sv, sw = f"__sb_{i}", f"__sr_{i}", f"__sv_{i}", f"__sw_{i}"
        checks.append(
            caught(
                e.seq(
                    *buffer(sb, case, data),
                    e.let(sr, read_view(case, sb, len(before), len(msg))),
                    check(e.eq(e.fld(e.v(sr), "pos"), e.n(len(msg)))),
                    e.let(sv, e.fld(e.v(sr), "value")),
                    # the buffer overwritten: nothing the value holds is a view of it
                    e.call(e.fld(e.v(sb), "clear"), e.tup()),
                    *[e.call(e.fld(e.v(sb), "push"), mb.as_(e.n(0xA5), lo("t_u8"))) for _ in data],
                    e.let(sw, write(case, e.v(sv))),
                    check(same(sw, hex_)),
                ),
                e.seq(check(mb.as_(e.b(False), lo("t_i1"))), check(mb.as_(e.b(False), lo("t_i1")))),
            )
        )
    for i, (case, before, hex_, after, kind, offset) in enumerate(SLICE_ERRS):
        msg = bytes.fromhex(hex_)
        eb, er = f"__eb_{i}", f"__er_{i}"
        checks.append(
            caught(
                e.seq(
                    *buffer(eb, case, before + list(msg) + after),
                    e.let(er, read_view(case, eb, len(before), len(msg))),
                    check(mb.as_(e.b(False), lo("t_i1"))),
                ),
                e.seq(
                    check(
                        e.if_else(
                            e.match_of(
                                e.fld(e.v("__err"), "offset"),
                                "__eo",
                                None,
                                p("some", e.eq(e.v("__eo"), e.n(offset))),
                                p("none", mb.as_(e.b(False), lo("t_i1"))),
                            ),
                            e.match_of(
                                e.fld(e.v("__err"), "kind"),
                                "__ek",
                                mb.as_(e.b(False), lo("t_i1")),
                                p(kind, mb.as_(e.b(True), lo("t_i1"))),
                            ),
                            mb.as_(e.b(False), lo("t_i1")),
                        )
                    )
                ),
            )
        )
    return app.finish([e.seq(*checks)])


N_CHECKS = 3 * len(ROUND_TRIPS) + len(WRITES) + len(READS) + 2 * len(SLICE_READS) + len(SLICE_ERRS)
