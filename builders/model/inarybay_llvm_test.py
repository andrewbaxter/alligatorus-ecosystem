"""inarybay-llvm-test.atz: the crate's basic test cases (inarybay_cases.py, as inarybay-dynamic-test.atz runs them)
on the llvm target, an llvm app printing `pass` or `fail` per check: each round trip's value written (its bytes
compared with the bytes the dynamic target writes), read back and written again (the same bytes); the writes the
crate expects to fail failing with a `range` error, the others writing their bytes; the reads it expects to fail
failing with their error's kind at their offset."""

from ..apps import AppTest
from ..eco_mb import p
from ..target_mb import body, const_eval_in, loc, ok_cve, ret_m, unwrap_cve_m, xx
from .gen import cf_impl
from . import iby_mirror, inarybay, inarybay_cases, inarybay_llvm, themodel, themodel_llvm
from .iby_mirror import Rec, Var, data_of
from .inarybay_cases import LITTLE


def const_int_field(m):
    """The crate's `const_int` with a field after the constant (a struct without fields has no llvm value)."""
    scope = m.scope("root")
    serial = scope.serial()
    magic = scope.int("range0_int", LITTLE, True)
    m.connect(serial.fixed_range("range0", 4).port(), magic.input())
    scope.const_("range0_magic", magic.output(), 33)
    obj = scope.object("obj", "T1")
    scope.rust_root(obj.output())
    f = scope.int("f_val", LITTLE, False)
    m.connect(serial.fixed_range("range1", 1).port(), f.input())
    m.connect(f.output(), obj.field("f"))


CASES = {**{k: v for k, v in inarybay_cases.CASES.items() if k != "const_int"}, "const_int_field": const_int_field}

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
    ("const_int_field", Rec("T1", f=7), "2100000007"),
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

PRIMS = ["i1", "i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64", "f32", "f64"]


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
        self.stmts.append(e.let(v, e.mb.as_(e.call(lo(info + "_new"), e.tup()), lo(info + "_own"))))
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


SETUP_FILE = "inarybay-llvm-test-setup.atz"


def _cases():
    return {name for name, _, _ in ROUND_TRIPS} | {name for name, _, _ in WRITES} | {name for name, *_ in READS}


def _mirrors(e, cases):
    """The cases' mirrors, run (their statements made: `run` yields them)."""
    out = {}
    for name, build in CASES.items():
        if name in cases:
            m = iby_mirror.Mirror(e, name, None)
            out[name] = (m, m.run(build))
    return out


def setup_module(e):
    """inarybay-llvm-test-setup.atz: the constant function `setup(())` making the cases' models, schemas, graphs
    and codecs in its body (a schema is records: a host value there, never a constant) and yielding the graphs,
    codecs, type handles and variant handles (constants)."""
    top = [
        e.let("tm", e.import_local("tm", themodel.FILE)),
        e.let("ib", e.import_local("ib", inarybay.FILE)),
        e.let("tml", e.import_local("tml", themodel_llvm.FILE)),
        e.let("ibl", e.import_local("ibl", inarybay_llvm.FILE)),
        e.let("d", e.define()),
        e.option_type_let(),
        e.let("setup_b", e.call_m(e.v("d"), "const_func", e.s("inarybay_llvm_test.setup"))),
    ]
    blk = [e.let("tm", e.lower(e.v("tm"))), e.let("ib", e.lower(e.v("ib")))]
    xl = [p("xx", xx(e)), p("loc", loc(e))]
    exports = []
    for name, (m, stmts) in _mirrors(e, _cases()).items():
        blk += stmts
        for var, fn, fields in [
            ("g_", "tml", [p("model", e.v(name + "_m"))]),
            ("c_", "ibl", [p("schema", e.v(name + "_s")), p("graph", e.v("g_" + name))]),
        ]:
            blk.append(
                e.let(var + name, unwrap_cve_m(e, e.call(e.lower(e.fld(e.v(fn), "build_h")), e.rec(*xl, *fields))))
            )
        exports += [p("g_" + name, e.v("g_" + name)), p("c_" + name, e.v("c_" + name))]
        exports += [p(f"{name}_h_{r}", m.h(r)) for r in [*m.records, *m.unions]]
        exports += [p(f"{name}_v_{u}_{vn}", e.v(f"{name}_v_{u}_{vn}")) for u, vs in m.unions.items() for vn, _ in vs]
    cf_impl(
        e,
        top,
        "setup",
        body(
            e,
            *blk,
            ret_m(e, ok_cve(e, unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(e.lower(e.rec(*exports))))))),
        ),
    )
    top.append(e.finish(e.v("d")))
    top.append(e.ret(e.rec(p("setup", e.fld(e.v("setup_b"), "func")))))
    return top


def module(e, part="test"):
    if part == "setup":
        return setup_module(e)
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
            for part in ["own", "new"]:
                top.append(e.let(info + "_" + part, e.call_m0(e.v(info), part)))
        for part in ["own", "new"]:
            top.append(e.let(f"bytes_{name}_{part}", e.call_m0(e.v("bytes_" + name), part)))

    ibl = lambda n: e.lower(e.fld(e.v("ibl"), n))  # noqa: E731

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
        return e.call(ibl("read"), e.tup(lo("c_" + case), e.s(""), b))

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
                    e.let(rb, mb.as_(e.call(lo(f"bytes_{case}_new"), e.tup()), lo(f"bytes_{case}_own"))),
                    *[e.call(e.fld(e.v(rb), "push"), mb.as_(e.n(b), lo("t_u8"))) for b in data],
                    e.let(rr, read(case, e.v(rb))),
                    check(mb.as_(e.b(False), lo("t_i1"))),
                ),
                e.seq(
                    check(
                        e.if_else(
                            e.eq(e.fld(e.v("__err"), "offset"), e.n(offset)),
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


N_CHECKS = 3 * len(ROUND_TRIPS) + len(WRITES) + len(READS)
