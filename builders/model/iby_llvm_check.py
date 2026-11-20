"""Test cases over mirror schemas (iby_mirror.py) for the ported crate tests on the llvm target, the counterpart of
iby_check.py: each case (one of the crate's test functions) is its own llvm app (apps.AppTest) printing nothing
when every check holds, `fail N` (N the check's index in the case, from 0) per failed check or `error` when the
case throws, and exiting with the number of failures; the modules are the setup module (`setup_module`: a constant
function making the models, schemas, graphs, codecs and the test's node functions: iby_llvm_fns.LlvmFns) and one
app per case (`Suite`, binding what the setup yields and running the case: `finish_case`).

Values on llvm move: inarybay-llvm.atz's `write` takes the value it writes, a `let` of a binding moves it. So a
case's value variables are recipes (how the value is made: read from bytes, built from a Python mirror value, or a
copy of another variable modified), materialized into a fresh binding when first used and again whenever a
consuming use (a write) has taken the live binding; a round trip's write-back is deferred to the end of the case so
the checks on the value read come first. Byte variables (written output, input data) are owned byte vecs, only ever
borrowed (reads, comparisons), never consumed; a payload taken out of a value (`part`) is a copy.

`Case(suite, mirror, label)` mirrors iby_check.Case: `read`, `round_trip`, `check(var, path, expected)` (paths as
iby_check: field names, list indexes, `("var", name)` a union's variant payload, `"some"` an option's value, `"len"`
a list's length; a check is one `pass` line), `write`, `modify`, `write_var`, `read_var`, `check_bytes`,
`bytes_equal`, `write_err`, `write_var_err`, `read_err` (the error's kind, node id and offset are checked: a write
error's offset is `none`), `check_variant`, `modify_path`; and the network tests' checks: `bytes_of`, `layer`,
`part`, `wrap_bytes`, `update` (leaves `to`, `append`), `same`, `same_after_read`, `list_`, `find`, `contains`,
`ints`, `plaintext_handshake`; `Checks` presents them as inarybay_network_test.Checks does (the case first), so the
dynamic tests' case scripts run over llvm cases. `stmt()` is the case's statement (an unexpected error is one
`error` failure); the suite's C strings and data constants are bound per case (`late`), so a case's app holds only
its own."""

import itertools

from ..apps import AppTest, lowered
from ..core import values
from ..eco_mb import p
from ..target_mb import bind_value_aspects, body, const_eval_in, loc, ok_cve, ret_m, unwrap_cve_m, xx
from . import iby_mirror, inarybay, inarybay_llvm, themodel, themodel_llvm
from .gen import cf_impl
from .iby_mirror import Rec, Var, data_of

PRIMS = ["i1", "i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64", "usize", "f32", "f64"]
# a byte literal up to this long is pushed byte by byte; longer ones are constant data copied in
SMALL_LITERAL = 32


def tname(t_):
    """A mirror type as an identifier part."""
    t_ = data_of(t_)
    if t_[0] in ("list", "option"):
        return f"{t_[0]}_{tname(t_[1])}"
    return "_".join(str(x) for x in t_)


def prim_of(t_):
    """The llvm primitive (`t_<prim>`) of a plain mirror type."""
    t_ = data_of(t_)
    if t_[0] == "usize":
        return "usize"
    if t_[0] == "int":
        return ("i" if t_[1] else "u") + str(t_[2])
    if t_[0] == "bool":
        return "i1"
    if t_[0] == "float":
        return "f" + str(t_[1])
    raise ValueError(t_)


def collect_types(m):
    """The list and option types in the mirror's records and unions (each once, inner ones first)."""
    lists, options = [], []

    def walk(t_):
        if t_ is None:
            return
        t_ = data_of(t_)
        if t_[0] in ("list", "option"):
            walk(t_[1])
            out = lists if t_[0] == "list" else options
            if t_[1] not in out:
                out.append(t_[1])

    for fields in m.records.values():
        for _, ft in fields:
            walk(ft)
    for variants in m.unions.values():
        for _, vt in variants:
            walk(vt)
    return lists, options


def boxed_types(m):
    """The mirror's named types themodel-llvm boxes (docs/themodel.md, llvm: recursion), by its rule: types
    implemented in declaration order (records, then unions, as iby_mirror.Mirror declares them), each after the named
    types its fields or payloads reach (through lists and options); a type reached while it is being implemented is
    boxed, and every field, payload or element of that type is its box (an owned pointer to the value)."""
    boxed, done, busy = set(), set(), set()

    def named(t_):
        t_ = data_of(t_)
        while t_[0] in ("list", "option"):
            t_ = data_of(t_[1])
        return t_[1] if t_[0] == "named" else None

    def implement(name):
        if name in done:
            return
        if name in busy:
            boxed.add(name)
            return
        busy.add(name)
        held = [ft for _, ft in m.records[name]] if name in m.records else [vt for _, vt in m.unions[name]]
        for t_ in held:
            if t_ is not None and named(t_) is not None:
                implement(named(t_))
        done.add(name)

    for name in [*m.records, *m.unions]:
        implement(name)
    return boxed


def list_info(case, et):
    return f"{case}_list_{tname(et)}"


def option_info(case, et):
    return f"{case}_opt_{tname(et)}"


def _prims(e, out):
    for prim in PRIMS:
        out.append(e.let("t_" + prim, e.fld(e.v("llvm"), prim)))


def error_lets(e, out):
    """`err_t`, `ek_custom` and `ekp_custom` from the `ibl` binding."""
    out.append(e.let("err_t", e.fld(e.v("ibl"), "error", "type")))
    out.append(e.let("ek_custom", e.fld(e.v("ibl"), "error", "make", "custom")))
    out.append(e.let("ekp_custom", e.fld(e.v("ibl"), "error", "payloads", "custom")))


def setup_module(e, qual, cases, fns):
    """The setup module: the constant function `setup(())` making the cases' models, schemas, graphs and codecs in
    its body with the node functions `fns` (an iby_llvm_fns.LlvmFns, filled) and yielding the graphs, codecs, type
    handles and variant handles (constants), as inarybay_llvm_test.setup_module."""
    top = [
        e.let("tm", e.import_local("tm", themodel.FILE)),
        e.let("ib", e.import_local("ib", inarybay.FILE)),
        e.let("tml", e.import_local("tml", themodel_llvm.FILE)),
        e.let("ibl", e.import_local("ibl", inarybay_llvm.FILE)),
        e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")),
        e.let("lt", e.import_local("lifetimes", "lifetimes.atz")),
        e.let("values", e.import_local("values", values.FILE)),
    ]
    _prims(e, top)
    error_lets(e, top)
    bind_value_aspects(e, top)
    top += [
        e.let("d", e.define()),
        e.option_type_let(),
        e.let("setup_b", e.call_m(e.v("d"), "const_func", e.s(qual + ".setup"))),
        *fns.decls,
    ]
    blk = [e.let("tm", e.lower(e.v("tm"))), e.let("ib", e.lower(e.v("ib")))]
    xl = [p("xx", xx(e)), p("loc", loc(e))]
    exports = []
    for name, build in cases.items():
        m = iby_mirror.Mirror(e, name, fns.names)
        blk += m.run(build)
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
        # one borrow type per union (types compare by identity: a match through a borrow made per use would not
        # convert between uses), as inarybay-llvm lends a value (inarybay_llvm_gen.lend_of): lifetimes.atz's shared
        # (`_r_`) and mutable (`_m_`) borrow of a union that drops, the union itself (a copy) otherwise
        for u in m.unions:
            ty = e.call_m(e.v("g_" + name), "type", m.h(u))
            drops = e.fld(e.call(e.mb.eval_aspect_lookup(), e.tup(ty, e.lower(e.v("drop_i")), xx(e))), "is_some")
            for part, fn in [("r", "ref"), ("m", "mut")]:
                blk.append(
                    e.let(
                        f"{name}_{part}_{u}",
                        e.if_else(drops, e.call(e.lower(e.fld(e.v("lt"), fn)), e.rec(*xl, p("type", ty))), ty),
                    )
                )
                exports.append(p(f"{name}_{part}_{u}", e.v(f"{name}_{part}_{u}")))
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


class Suite:
    """The test apps' common part: `setup_file`'s `setup` run at compile time (`k`), each case's graph, codec, types,
    variants and collection infos bound; `finish_case(label)` is the app of one case, its statement run by `main`
    (`current` is the case whose C strings and data constants are being made)."""

    def __init__(self, e, cases, fn_names, setup_file):
        self.e = e
        self.app = AppTest(e, "llvm")
        for prim in PRIMS:
            self.app.prim(prim)
        lowered(e, self.app.top, self.app.setup)
        self.top = self.app.top
        self.ids = itertools.count()
        self.cases = []
        self.current = None
        self.cstrs = {}
        self.datas = {}
        self.late = {}
        top = self.top
        top.append(e.let("s_fail", e.call_m(e.v("ll"), "cstr", e.s("fail %d\n"))))
        top.append(e.let("s_error", e.call_m(e.v("ll"), "cstr", e.s("error"))))
        top.append(e.let("tm", e.import_local("tm", themodel.FILE)))
        top.append(e.let("tml", e.import_local("tml", themodel_llvm.FILE)))
        top.append(e.let("ibl", e.import_local("ibl", inarybay_llvm.FILE)))
        top.append(e.let("slice", e.import_local("slice", "slice-llvm.atz")))
        top.append(e.let("values", e.import_local("values", values.FILE)))
        top.append(e.let("ts", e.import_local("ts", setup_file)))
        top.append(e.let("k", e.call(e.fld(e.v("ts"), "setup"), e.tup())))
        error_lets(e, top)
        top.append(e.let("sl_u8", e.call(e.fld(e.v("slice"), "type"), e.v("t_u8"))))
        top.append(e.let("sl_u8_of", e.fld(e.v("sl_u8"), "of")))
        dummies = {name: e.tup() for name in fn_names}
        self.mirrors = {}
        self.boxed = {}
        k = e.v("k")
        for name, build in cases.items():
            m = iby_mirror.Mirror(e, name, dummies)
            m.run(build)
            self.mirrors[name] = m
            top.append(e.let("g_" + name, e.fld(k, "g_" + name)))
            top.append(e.let("c_" + name, e.fld(k, "c_" + name)))
            for r in [*m.records, *m.unions]:
                top.append(e.let(f"{name}_h_{r}", e.fld(k, f"{name}_h_{r}")))
                top.append(e.let(f"{name}_t_{r}", e.call_m(e.v("g_" + name), "type", e.v(f"{name}_h_{r}"))))
            for u, vs in m.unions.items():
                for vn, _ in vs:
                    top.append(e.let(f"{name}_v_{u}_{vn}", e.fld(k, f"{name}_v_{u}_{vn}")))
                for part in ["r", "m"]:
                    top.append(e.let(f"{name}_{part}_{u}", e.fld(k, f"{name}_{part}_{u}")))
            self.boxed[name] = boxed_types(m)
            top.append(e.let("bytes_" + name, e.call_m0(e.v("g_" + name), "bytes")))
            for part in ["new", "ref"]:
                top.append(e.let(f"bytes_{name}_{part}", e.call_m0(e.v("bytes_" + name), part)))
            lists, options = collect_types(m)
            for et in lists:
                info = list_info(name, et)
                top.append(e.let(info, e.call_m(e.v("g_" + name), "list", m.ref(("list", et)))))
                top.append(e.let(info + "_new", e.call_m0(e.v(info), "new")))
            for et in options:
                info = option_info(name, et)
                top.append(e.let(info, e.call_m(e.v("g_" + name), "option", m.ref(("option", et)))))
                for part in ["some", "none", "ref", "mut"]:
                    top.append(e.let(info + "_" + part, e.call_m0(e.v(info), part)))

    def lo(self, name):
        return self.e.lower(self.e.v(name))

    def fresh(self, base):
        return f"__{base}_{next(self.ids)}"

    def loop(self):
        return self.e.lower(self.e.fld(self.e.v("llvm"), "loop"))

    def late_let(self, name, value):
        """A binding of the current case's app, after the common part."""
        self.late.setdefault(self.current, []).append(self.e.let(name, value))

    def cstr(self, text):
        """The C string `text` (bound once per case), lowered."""
        if (self.current, text) not in self.cstrs:
            name = f"s_{len(self.cstrs)}_{''.join(c if c.isalnum() else '_' for c in text)}"
            self.cstrs[self.current, text] = name
            self.late_let(name, self.e.call_m(self.e.v("ll"), "cstr", self.e.s(text)))
        return self.lo(self.cstrs[self.current, text])

    def check(self, cond, index):
        """The check `index` of the current case: a failure prints `fail N` and counts (`fails`); `index` None is
        the case's unexpected error (`error`)."""
        e = self.e
        printf, puts = e.lower(e.fld(e.v("c"), "printf")), e.lower(e.fld(e.v("c"), "puts"))
        report = (
            e.call(puts, self.lo("s_error"))
            if index is None
            else e.call(printf, e.tup(self.lo("s_fail"), e.mb.as_(e.n(index), self.lo("t_i32"))))
        )
        count = e.mb.set(e.v("fails"), e.mb.operator_add(e.v("fails"), e.mb.as_(e.n(1), self.lo("t_i32"))))
        return e.if_only(e.not_(cond), e.seq(e.let(self.fresh("fr"), report), count))

    def data_ptr(self, data):
        """The pointer to the constant bytes `data` (a data dependency, bound once per case), in a body. The values
        are decoded at the module from one hex string literal by a short loop: a literal of thousands of bytes (a
        tuple, or a push per byte) is host code the JVM method splitter cannot cut."""
        e = self.e
        if (self.current, data) not in self.datas:
            name = f"d_{len(self.datas)}"
            self.datas[self.current, data] = name
            lv, hv = name + "_v", name + "_h"
            nib = e.if_else(
                e.mb.operator_lt(e.v("__hb"), e.int_of(58)),
                e.mb.operator_sub(e.v("__hb"), e.int_of(48)),
                e.mb.operator_sub(e.v("__hb"), e.int_of(87)),
            )
            self.late_let(lv, e.list_new(e.mb.types_int()))
            self.late_let(hv, e.int_of(-1))
            self.late.setdefault(self.current, []).append(
                e.foreach(
                    e.call(e.mb.eval_str_utf8(), e.s(data.hex())),
                    "__hb",
                    e.seq(
                        e.let("__hn", nib),
                        e.if_else(
                            e.mb.operator_lt(e.v(hv), e.int_of(0)),
                            e.mb.set(e.v(hv), e.v("__hn")),
                            e.seq(
                                e.push(
                                    e.v(lv), e.mb.operator_add(e.mb.operator_mul(e.v(hv), e.int_of(16)), e.v("__hn"))
                                ),
                                e.mb.set(e.v(hv), e.int_of(-1)),
                            ),
                        ),
                    ),
                )
            )
            self.late_let(
                name,
                e.call(
                    e.fld(e.v("llvm"), "data_dep"),
                    e.rec(p("name", e.s(name)), p("elem", e.v("t_u8")), p("values", e.v(name + "_v"))),
                ),
            )
        return e.call(self.lo(self.datas[self.current, data]), e.tup())

    def case(self, schema, label):
        if any(c.label == label for c in self.cases):
            raise ValueError(f"two cases labelled {label}")
        c = Case(self, self.mirrors[schema], label)
        self.cases.append(c)
        self.current = label
        return c

    def finish_case(self, label):
        """The module's statements for the case `label`: its app, `main` running its statement and returning the
        number of failed checks."""
        e = self.e
        c = next(c for c in self.cases if c.label == label)
        self.current = label
        stmt = c.stmt()
        self.top.extend(self.late.get(label, []))
        return self.app.entry(e.seq(e.let("fails", e.mb.as_(e.n(0), self.lo("t_i32"))), stmt, e.ret(e.v("fails"))))


class Case:
    def __init__(self, suite, m, label):
        self.s = suite
        self.e = suite.e
        self.m = m
        self.label = label
        self.checks = itertools.count()
        self.stmts = []
        self.uncaught = []
        self.recipes = {}
        self.types = {}
        self.live = {}
        self.data = {}
        self.pybytes = {}
        self.deferred = []

    # --- expressions ---

    def lo(self, name):
        return self.s.lo(name)

    def fresh(self, base):
        return self.s.fresh(self.label + "_" + base)

    def lit(self, t_, v):
        e = self.e
        t_ = data_of(t_)
        if t_[0] == "bool":
            return e.mb.as_(e.b(v), self.lo("t_i1"))
        return e.mb.as_(e.n(v), self.lo("t_" + prim_of(t_)))

    def usize(self, x):
        """The usize constant `x` (an index, a length)."""
        return self.e.mb.as_(self.e.n(x), self.lo("t_usize"))

    def true(self):
        return self.e.mb.as_(self.e.b(True), self.lo("t_i1"))

    def false(self):
        return self.e.mb.as_(self.e.b(False), self.lo("t_i1"))

    def and_(self, x, y):
        return self.e.if_else(x, y, self.false())

    def at(self, x, i):
        return self.e.call(self.e.fld(x, "at"), i)

    def length(self, x):
        return self.e.fld(x, "len")

    def bytes_new(self):
        e = self.e
        return e.call(self.lo(f"bytes_{self.m.name}_new"), e.tup())

    def move(self, name):
        return self.e.call(self.e.fld(self.e.v(name), "move"), self.e.tup())

    def loop(self, label, i, limit, *stmts):
        """`stmts` for `i` (a binding made here) from 0 below `limit`."""
        e = self.e
        return e.seq(
            e.let(i, self.usize(0)),
            e.mb.labeled(
                label,
                e.foreach(
                    self.s.loop(),
                    "_",
                    e.seq(
                        e.if_only(e.not_(e.mb.operator_lt(e.v(i), limit)), e.mb.return_label(label)),
                        *stmts,
                        e.mb.set(e.v(i), e.mb.operator_add(e.v(i), self.usize(1))),
                    ),
                ),
            ),
        )

    def bytes_lit(self, data):
        """Statements binding a fresh owned byte vec holding `data`; yields (statements, name)."""
        e = self.e
        data = bytes(data)
        name = self.fresh("lit")
        out = [e.let(name, self.bytes_new())]
        if len(data) <= SMALL_LITERAL:
            out += [e.call(e.fld(e.v(name), "push"), self.lit(("int", False, 8), b)) for b in data]
        else:
            sl = e.mb.as_(e.tup(self.s.data_ptr(data), self.usize(len(data))), self.lo("sl_u8_of"))
            out.append(e.call(e.fld(e.v(name), "extend"), sl))
        return out, name

    def bytes_copy(self, src):
        """Statements binding a fresh owned byte vec holding the bytes of `src` (an expression); (statements, name)."""
        e = self.e
        name = self.fresh("copy")
        return [
            e.let(name, self.bytes_new()),
            e.call(e.fld(e.v(name), "extend"), e.call(e.fld(src, "slice"), e.tup())),
        ], name

    def bytes_same(self, x, y):
        """Whether the byte vecs `x` and `y` (expressions, evaluated more than once) hold the same bytes."""
        e = self.e
        lbl, i = self.fresh("bs"), self.fresh("bi")
        return e.mb.labeled(
            lbl,
            e.seq(
                e.if_only(e.not_(e.eq(self.length(x), self.length(y))), e.mb.return_to(lbl, self.false())),
                self.loop(
                    lbl + "_l",
                    i,
                    self.length(x),
                    e.if_only(e.not_(e.eq(self.at(x, e.v(i)), self.at(y, e.v(i)))), e.mb.return_to(lbl, self.false())),
                ),
                e.mb.return_to(lbl, self.true()),
            ),
        )

    # --- values ---

    def boxed(self, t_):
        """Whether a value of the mirror type `t_` held by another (a field, a payload, an element) is a box."""
        t_ = data_of(t_)
        return t_[0] == "named" and t_[1] in self.s.boxed[self.m.name]

    def deref(self, expr, t_):
        """The place of the value `expr` of the mirror type `t_` holds: the pointee of a box, else `expr` itself."""
        return self.e.call(self.e.fld(expr, "get"), self.e.tup()) if self.boxed(t_) else expr

    def union_ref(self, expr, t_, mut):
        """The union value `expr` (of the mirror type `t_`) as the one borrow type a match reads it through (the
        setup's `_r_`/`_m_` types; a union that drops is matched through a borrow, a copied one as itself)."""
        return self.e.mb.as_(expr, self.lo(f"{self.m.name}_{'m' if mut else 'r'}_{data_of(t_)[1]}"))

    def value(self, t_, v, held=False):
        """Statements and the expression of the mirror value `v` of the mirror type `t_`; (statements, expression).
        `held`: the value is a field, payload or element of another: of a boxed type, it is boxed (`tml.box`)."""
        e, m = self.e, self.m
        t_ = data_of(t_)
        if t_[0] == "named":
            stmts, x = self._named(t_[1], v)
            if held and self.boxed(t_):
                x = e.call(
                    e.lower(e.fld(e.v("tml"), "box")), e.tup(self.lo("g_" + m.name), self.lo(f"{m.name}_h_{t_[1]}"), x)
                )
            return stmts, x
        if t_[0] in ("int", "bool", "float"):
            return [], self.lit(t_, v)
        if t_[0] in ("vec", "string"):
            stmts, name = self.bytes_lit(v.encode() if isinstance(v, str) else v)
            return stmts, self.move(name)
        if t_[0] == "list":
            info = list_info(m.name, t_[1])
            name = self.fresh("list")
            stmts = [e.let(name, e.call(self.lo(info + "_new"), e.tup()))]
            for x in v:
                xs, xv = self.value(t_[1], x, True)
                stmts += xs
                stmts.append(e.call(e.fld(e.v(name), "push"), xv))
            return stmts, self.move(name)
        if t_[0] == "option":
            info = option_info(m.name, t_[1])
            if v is None:
                return [], e.call(self.lo(info + "_none"), e.tup())
            stmts, x = self.value(t_[1], v.value, True)
            return stmts, e.call(self.lo(info + "_some"), x)
        raise ValueError(t_)

    def _named(self, name, v):
        """`value` of the named type `name` (unboxed)."""
        e, m = self.e, self.m
        if name in m.records:
            if not isinstance(v, Rec) or v.name != name:
                raise ValueError(f"{name} value expected, got {v}")
            fields = dict(m.records[name])
            if set(fields) != set(v.fields):
                raise ValueError(f"{name}: fields {sorted(fields)} vs {sorted(v.fields)}")
            stmts, parts = [], []
            for f, ft in m.records[name]:
                fs, fx = self.value(ft, v.fields[f], True)
                stmts += fs
                parts.append(p(f, fx))
            if not parts:
                return stmts, e.call(e.lower(e.fld(e.v("values"), "zero")), self.lo(f"{m.name}_t_{name}"))
            return stmts, e.mb.as_(e.rec(*parts), self.lo(f"{m.name}_t_{name}"))
        variants = dict(m.unions[name])
        if not isinstance(v, Var) or v.union != name:
            raise ValueError(f"{name} variant expected, got {v}")
        pt = variants[v.variant]
        stmts, payload = ([], e.tup()) if pt is None else self.value(pt, v.payload, True)
        return stmts, e.call(
            e.lower(e.fld(e.v("tml"), "make")),
            e.tup(self.lo("g_" + m.name), self.lo(f"{m.name}_v_{name}_{v.variant}"), payload),
        )

    # --- variables ---

    def _call(self, fn, prefix, arg):
        """`fn` (`read`: over the byte vec `arg`'s slice; `write`) of the message `prefix`."""
        e = self.e
        if fn == "read":
            arg = e.call(e.fld(arg, "slice"), e.tup())
        return e.call(e.lower(e.fld(e.v("ibl"), fn)), e.tup(self.lo("c_" + self.m.name), e.s(prefix), arg))

    def _run(self, fn, prefix, arg):
        """`_call` outside an expected-error `try`: its error reaches the case's catch (`uncaught` records it)."""
        self.uncaught.append((fn, prefix))
        return self._call(fn, prefix, arg)

    def _define(self, var, t_, recipe):
        """`var` is made by `recipe(name)` (statements binding `name`); materialized now."""
        self.recipes[var] = recipe
        self.types[var] = t_
        self.live[var] = None
        self._materialize(var)

    def _materialize(self, var):
        name = self.fresh(var)
        self.stmts += self.recipes[var](name)
        self.live[var] = name
        return name

    def use(self, var):
        """The live binding of `var` (made again when a write took it)."""
        if self.live[var] is None:
            self._materialize(var)
        return self.e.v(self.live[var])

    def take(self, var):
        """`use`, the binding consumed."""
        x = self.use(var)
        self.live[var] = None
        return x

    def _def_read(self, var, data_name, prefix):
        e = self.e

        def recipe(name):
            r = self.fresh("r")
            return [e.let(r, self._run("read", prefix, e.v(data_name))), e.let(name, e.fld(e.v(r), "value"))]

        self._define(var, iby_mirror.root_type(self.m, prefix), recipe)

    def _derive(self, new, var, mutate):
        """`new` is `var`'s value changed by `mutate(name)` (statements over the binding `name`): the live binding
        taken over when there is one, else `var` made again."""
        base = self.recipes[var]

        def recipe(name):
            return base(name) + mutate(name)

        self.recipes[new] = recipe
        self.types[new] = self.types[var]
        if self.live[var] is not None:
            name = self.live[var]
            self.live[var] = None
            self.stmts += mutate(name)
            self.live[new] = name
        else:
            self.live[new] = None
            self._materialize(new)

    def _check(self, cond):
        self.stmts.append(self.s.check(cond, next(self.checks)))

    # --- paths ---

    def start(self, var):
        """The expression and mirror type of the variable `var`: a value (its live binding) or bytes (a `vec`)."""
        if var in self.recipes:
            return self.use(var), self.types[var]
        return self.e.v(self.data[var]), ("vec",)

    def path(self, expr, t_, path, default, mut=False):
        """The expression and type at `path` from `expr` of the mirror type `t_`, and the wrappers (functions over an
        inner expression) of the matches on the way (a variant's payload, an option's value), each yielding
        `default` on the other arms. A union or option is matched through its borrow type (`mut`: the mutable one,
        for a path a change goes through), a boxed value reached through its box (`deref`)."""
        e, m = self.e, self.m
        wraps = []
        for step in path:
            t_ = data_of(t_)
            if step == "len":
                expr, t_ = self.length(expr), ("usize",)
            elif step == "some":
                info, pv = option_info(m.name, t_[1]), self.fresh("so")
                ref = self.lo(info + ("_mut" if mut else "_ref"))
                wraps.append(
                    lambda inner, x=expr, pv=pv, ref=ref: e.match_of(
                        e.mb.as_(x, ref), pv, None, p("some", inner), p("none", default)
                    )
                )
                expr, t_ = e.v(pv), t_[1]
            elif isinstance(step, int):
                expr, t_ = self.at(expr, self.usize(step)), ("int", False, 8) if t_[0] == "vec" else t_[1]
            elif isinstance(step, tuple) and step[0] == "var":
                pv, base = self.fresh("vp"), self.union_ref(expr, t_, mut)
                wraps.append(lambda inner, x=base, pv=pv, vn=step[1]: e.match_of(x, pv, default, p(vn, inner)))
                expr, t_ = e.v(pv), dict(m.unions[t_[1]])[step[1]]
            else:
                expr, t_ = e.fld(expr, step), dict(m.records[t_[1]])[step]
            if t_ is not None:
                expr = self.deref(expr, t_)
        return expr, None if t_ is None else data_of(t_), wraps

    def wrap(self, wraps, inner):
        for w in reversed(wraps):
            inner = w(inner)
        return inner

    def cond(self, expr, t_, expected):
        """Whether `expr` of the mirror type `t_` is `expected` (a Python value as iby_check.Case.check takes);
        statements a comparison needs first go to the case."""
        e = self.e
        if t_[0] == "option":
            if expected is not None:
                raise ValueError("an option's value is checked through the `some` step")
            info, pv = option_info(self.m.name, t_[1]), self.fresh("on")
            return e.match_of(
                e.mb.as_(expr, self.lo(info + "_ref")), pv, None, p("some", self.false()), p("none", self.true())
            )
        if t_[0] in ("vec", "string"):
            stmts, lit = self.bytes_lit(expected.encode() if isinstance(expected, str) else expected)
            self.stmts += stmts
            return self.bytes_same(expr, e.v(lit))
        if t_[0] == "int" and expected >= 1 << 63:
            hi, lo_ = expected >> 32, expected & 0xFFFFFFFF
            return self.and_(
                e.eq(e.mb.operator_ushr(expr, self.lit(t_, 32)), self.lit(t_, hi)),
                e.eq(e.mb.operator_and(expr, self.lit(t_, 0xFFFFFFFF)), self.lit(t_, lo_)),
            )
        return e.eq(expr, self.lit(t_, expected))

    # --- the crate's assertions ---

    def read(self, var, data, prefix=""):
        stmts, src = self.bytes_lit(data)
        self.stmts += stmts
        self.data[var + "__src"] = src
        self._def_read(var, src, prefix)

    def round_trip(self, var, data, prefix=""):
        """`read`, then (at the case's end) the value written again is `data`."""
        self.read(var, data, prefix)
        self.deferred.append((var, self.data[var + "__src"], prefix))

    def check(self, var, path, expected):
        expr, t_, wraps = self.path(*self.start(var), path, self.false())
        self._check(self.wrap(wraps, self.cond(expr, t_, expected)))

    def check_variant(self, var, path, expected):
        """The value at `path` is a union value of the variant `expected`."""
        e = self.e
        expr, t_, wraps = self.path(*self.start(var), path, self.false())
        pv = self.fresh("vn")
        base = self.union_ref(expr, t_, False)
        self._check(self.wrap(wraps, e.match_of(base, pv, self.false(), p(expected, self.true()))))

    def write(self, var, value, prefix=""):
        """`var` is the bytes the mirror value `value` writes."""
        stmts, x = self.value(iby_mirror.root_type(self.m, prefix), value)
        self.stmts += stmts
        self._bind_written(var, prefix, x)

    def _bind_written(self, var, prefix, x):
        name = self.fresh(var)
        self.stmts.append(self.e.let(name, self._run("write", prefix, x)))
        self.data[var] = name

    def write_var(self, out, var, prefix=""):
        self._bind_written(out, prefix, self.take(var))

    def read_var(self, var, data_var, prefix=""):
        self._def_read(var, self.data[data_var], prefix)

    def modify(self, new, var, field, value):
        self.modify_path(new, var, [field], value)

    def modify_path(self, new, var, path, value):
        """`new` is `var` with the record field at `path` set to the mirror value `value`."""
        self.update(new, var, path, self.to(value))

    def check_bytes(self, var, index, expected):
        e = self.e
        self._check(e.eq(self.at(e.v(self.data[var]), self.usize(index)), self.lit(("int", False, 8), expected)))

    def bytes_equal(self, var, data):
        stmts, lit = self.bytes_lit(data)
        self.stmts += stmts
        self._check(self.bytes_same(self.e.v(self.data[var]), self.e.v(lit)))

    def _fails(self, fn, prefix, arg_stmts, arg, kind, node, offset):
        """Running `fn` over `arg` (made by `arg_stmts`, inside the try: a value the call takes must not be a binding
        from outside it, moved in the body alone) throws the error of `kind` at the node `node`, read at `offset`
        (None: a write error, its offset `none`). The body and the catch are sequences (neither yields a value)."""
        e = self.e
        err, ek, eo = self.fresh("err"), self.fresh("ek"), self.fresh("eo")
        if offset is None:
            at = e.match_of(e.fld(e.v(err), "offset"), eo, None, p("some", self.false()), p("none", self.true()))
        else:
            at = e.match_of(
                e.fld(e.v(err), "offset"),
                eo,
                None,
                p("some", e.eq(e.v(eo), self.usize(offset))),
                p("none", self.false()),
            )
        ok = self.and_(
            e.match_of(e.fld(e.v(err), "kind"), ek, self.false(), p(kind, self.true())),
            self.and_(
                e.eq(
                    e.call(e.lower(e.fld(e.v("c"), "strcmp")), e.tup(e.fld(e.v(err), "node"), self.s.cstr(node))),
                    e.mb.as_(e.n(0), self.lo("t_i32")),
                ),
                at,
            ),
        )
        index = next(self.checks)
        self.stmts.append(
            e.mb.try_catch_finally(
                e.seq(
                    *arg_stmts, e.let(self.fresh("x"), self._call(fn, prefix, arg)), self.s.check(self.false(), index)
                ),
                (err, self.lo("err_t"), e.seq(self.s.check(ok, index))),
                None,
            )
        )

    def write_err(self, value, kind, node, prefix=""):
        stmts, x = self.value(iby_mirror.root_type(self.m, prefix), value)
        self._fails("write", prefix, stmts, x, kind, node, None)

    def write_var_err(self, var, kind, node, prefix=""):
        """`var` made again inside the try (its live binding, if any, is left to drop unused)."""
        name = self.fresh(var)
        self.live[var] = None
        self._fails("write", prefix, self.recipes[var](name), self.e.v(name), kind, node, None)

    def read_err(self, data, kind, node, offset, prefix=""):
        stmts, lit = self.bytes_lit(data)
        self._fails("read", prefix, stmts, self.e.v(lit), kind, node, offset)

    # --- the network tests' checks ---

    def bytes_of(self, var, data):
        """`var` is the bytes `data`."""
        stmts, lit = self.bytes_lit(data)
        self.stmts += stmts
        self.data[var] = lit
        self.pybytes[var] = bytes(data)

    def layer(self, var, data_var, prefix):
        """`var` read by the layer `prefix` from the bytes `data_var`, which it writes again (at the case's end)."""
        self.read_var(var, data_var, prefix)
        self.deferred.append((var, self.data[data_var], prefix))

    def part(self, new, var, path):
        """`new` is a copy of the bytes at `path` of `var`."""
        expr, t_, wraps = self.path(*self.start(var), path, self.e.seq())
        if wraps or t_[0] not in ("vec", "string"):
            raise ValueError("part: a byte field reached without matches")
        stmts, name = self.bytes_copy(expr)
        self.stmts += stmts
        self.data[new] = name

    def wrap_bytes(self, new, var, path, inner):
        """`new` is `var` with the bytes at `path` replaced by a copy of the bytes `inner`."""
        e = self.e

        def leaf(place, t_):
            stmts, name = self.bytes_copy(e.v(self.data[inner]))
            return stmts + [e.mb.set(place, self.move(name))]

        self.update(new, var, path, leaf)

    def update(self, new, var, path, leaf):
        """`new` is `var` with the value at `path` changed by `leaf(place, type)` (statements over the place)."""
        e = self.e

        def mutate(name):
            place, t_, wraps = self.path(e.v(name), self.types[var], path, e.seq(), True)
            return [self.wrap(wraps, e.seq(*leaf(place, t_)))]

        self._derive(new, var, mutate)

    def to(self, value):
        """An `update` leaf: the place set to the mirror value."""

        def leaf(place, t_):
            stmts, x = self.value(t_, value)
            return stmts + [self.e.mb.set(place, x)]

        return leaf

    def append(self, values):
        """An `update` leaf: the mirror values pushed onto the list."""

        def leaf(place, t_):
            et = ("int", False, 8) if t_[0] == "vec" else t_[1]
            out = []
            for v in values:
                stmts, x = self.value(et, v, True)
                out += stmts
                out.append(self.e.call(self.e.fld(place, "push"), x))
            return out

        return leaf

    def same(self, a, b):
        """The byte variables `a` and `b` hold the same bytes."""
        self._check(self.bytes_same(self.e.v(self.data[a]), self.e.v(self.data[b])))

    def same_after_read(self, out, var, prefix=""):
        """The value read back from the bytes `out` (written from `var`) writes `out` again."""
        back = var + "_back"
        self.read_var(back, out, prefix)
        self.write_var(back + "_out", back, prefix)
        self.same(back + "_out", out)

    def list_(self, var, path, values):
        self.check(var, path + ["len"], len(values))
        for i, x in enumerate(values):
            self.check(var, path + [i], x)

    def ints(self, var, path, field, expected):
        self.check(var, path + ["len"], len(expected))
        for i, x in enumerate(expected):
            self.check(var, path + [i, field], x)

    def _search(self, var, path, found, missing):
        """A block over the list at `path`: `found(element, type)` yields the statements for each element (returning
        to the block's label ends the search), `missing` the block's value after them."""
        e = self.e
        lst, lt, wraps = self.path(*self.start(var), path, self.false())
        lbl, i = self.fresh("fl"), self.fresh("fi")
        et = data_of(lt[1])
        block = e.mb.labeled(
            lbl,
            e.seq(
                self.loop(lbl + "_l", i, self.length(lst), *found(self.at(lst, e.v(i)), et, lbl)),
                e.mb.return_to(lbl, missing),
            ),
        )
        return self.wrap(wraps, block)

    def find(self, var, path, variant, sub, expected):
        """The value at `sub` in the payload of the first element of the list at `path` that is the variant
        `variant` is `expected` (None: no element is)."""
        e = self.e

        def found(el, et, lbl):
            pv, base = self.fresh("fp"), self.union_ref(el, et, False)
            if expected is None:
                return [e.match_of(base, pv, e.seq(), p(variant, e.mb.return_to(lbl, self.false())))]
            pt = dict(self.m.unions[et[1]])[variant]
            expr, t_, wraps = self.path(self.deref(e.v(pv), pt), pt, sub, self.false())
            inner = self.wrap(wraps, self.cond(expr, t_, expected))
            return [e.match_of(base, pv, e.seq(), p(variant, e.mb.return_to(lbl, inner)))]

        self._check(self._search(var, path, found, self.true() if expected is None else self.false()))

    def contains(self, var, path, variant, value, expected):
        """Whether the list payload of the first `variant` element of the list at `path` contains the int `value`:
        `expected` True, False, or None when no element is that variant."""
        e = self.e

        def found(el, et, lbl):
            pv, j = self.fresh("cp"), self.fresh("cj")
            pt = data_of(dict(self.m.unions[et[1]])[variant])
            inner = e.seq(
                self.loop(
                    lbl + "_i",
                    j,
                    self.length(e.v(pv)),
                    e.if_only(
                        e.eq(self.at(e.v(pv), e.v(j)), self.lit(pt[1], value)),
                        e.mb.return_to(lbl, self.lit(("bool",), expected is True)),
                    ),
                ),
                e.mb.return_to(lbl, self.lit(("bool",), expected is False)),
            )
            return [e.match_of(self.union_ref(el, et, False), pv, e.seq(), p(variant, inner))]

        self._check(self._search(var, path, found, self.lit(("bool",), expected is None)))

    def plaintext_handshake(self, out, var):
        """`out` is the plaintext handshake layer of the record stream `var` (the crate's
        `captures::plaintext_handshake`): handshake fragments up to the first ChangeCipherSpec."""
        e = self.e
        recs = e.fld(self.use(var), "records")
        name, lbl, i = self.fresh(out), self.fresh("ph"), self.fresh("pi")
        u8 = ("int", False, 8)
        r = self.at(recs, e.v(i))
        self.stmts += [
            e.let(name, self.bytes_new()),
            self.loop(
                lbl,
                i,
                self.length(recs),
                e.if_only(e.eq(e.fld(r, "content_type"), self.lit(u8, 20)), e.mb.return_label(lbl)),
                e.if_only(
                    e.eq(e.fld(r, "content_type"), self.lit(u8, 22)),
                    e.call(e.fld(e.v(name), "extend"), e.call(e.fld(e.fld(r, "fragment"), "slice"), e.tup())),
                ),
            ),
        ]
        self.data[out] = name

    # --- the case's statement ---

    def stmt(self):
        """The case's statement: a `try` failing the case on an error, unless every codec call is inside an
        expected-error `try` (then the catch could never run)."""
        e = self.e
        for var, src, prefix in self.deferred:
            out = self.fresh("rt")
            self.stmts.append(e.let(out, self._run("write", prefix, self.take(var))))
            self._check(self.bytes_same(e.v(out), e.v(src)))
        self.deferred = []
        if not self.uncaught:
            return e.seq(*self.stmts)
        return e.mb.try_catch_finally(
            e.seq(*self.stmts), (self.fresh("err"), self.lo("err_t"), e.seq(self.s.check(self.false(), None))), None
        )


def check_labels(suite, spec):
    """The cases the scripts made are exactly the registered apps' (iby_llvm_cases.Suite `spec`)."""
    made = sorted(c.label for c in suite.cases)
    if made != sorted(spec.labels):
        raise ValueError(f"the cases made {made} differ from the labels registered {sorted(spec.labels)}")


def shared(c, m, label):
    """A case over the mirror `m` sharing `c`'s statements, bindings and checks."""
    o = Case(c.s, m, label)
    o.stmts, o.recipes, o.types, o.live, o.data, o.deferred = c.stmts, c.recipes, c.types, c.live, c.data, c.deferred
    o.pybytes, o.checks, o.uncaught = c.pybytes, c.checks, c.uncaught
    return o


def dns_name_offset(msg, path):
    """The offset in the DNS message `msg` (dns_full) of the name at `path`: a question's `name`, or a record's
    `name` or its `data` payload (a name: Cname, Ns)."""
    off = 12
    counts = [int.from_bytes(msg[4 + 2 * i : 6 + 2 * i], "big") for i in range(4)]

    def skip_name(at):
        while True:
            b = msg[at]
            if b & 0xC0 == 0xC0:
                return at + 2
            at += 1
            if b == 0:
                return at
            at += b

    for section, count in zip(["questions", "answers", "authority", "additional"], counts):
        for i in range(count):
            name_at = off
            off = skip_name(off)
            if section == "questions":
                data_at, off = None, off + 4
            else:
                rdlen = int.from_bytes(msg[off + 8 : off + 10], "big")
                data_at, off = off + 10, off + 10 + rdlen
            if path[:2] == [section, i]:
                if path[2:] == ["name"]:
                    return name_at
                if len(path) == 4 and path[2] == "data" and path[3][0] == "var":
                    return data_at
    raise ValueError(path)


class Checks:
    """The network tests' checks (inarybay_network_test.Checks) over llvm cases: each forwards to the Case's
    method; `find`'s and `contains`'s log labels are only the dynamic target's; `dns_name` walks the name in the
    message's bytes at build time, checking each label in place and, at a compression pointer, the pointer's offset
    and then the name the `dns_name` case `cn` reads from the message there (the crate's `dns_name_string`)."""

    def bytes_of(self, c, var, data):
        c.bytes_of(var, data)

    def layer(self, c, var, data_var, prefix):
        c.layer(var, data_var, prefix)

    def part(self, c, new, var, path):
        c.part(new, var, path)

    def wrap(self, c, new, var, path, inner):
        c.wrap_bytes(new, var, path, inner)

    def update(self, c, new, var, path, leaf):
        c.update(new, var, path, leaf)

    def to(self, c, value):
        return c.to(value)

    def append(self, c, values):
        return c.append(values)

    def same(self, c, a, b):
        c.same(a, b)

    def same_after_read(self, c, out, var, prefix=""):
        c.same_after_read(out, var, prefix)

    def variant(self, c, var, path, expected):
        c.check_variant(var, path, expected)

    def list_(self, c, var, path, values):
        c.list_(var, path, values)

    def ints(self, c, var, path, field, expected):
        c.ints(var, path, field, expected)

    def rt(self, c, var, data):
        c.round_trip(var, data)

    def read_err(self, c, data, kind, node, offset):
        c.read_err(data, kind, node, offset)

    def find(self, c, var, path, variant, sub, label, expected):
        c.find(var, path, variant, sub, expected)

    def contains(self, c, var, path, variant, value, label, expected):
        c.contains(var, path, variant, value, expected)

    def selected(self, c, var, path, value):
        c.find(var, path, "SelectedVersion", [], value)

    def plaintext_handshake(self, c, out, var):
        c.plaintext_handshake(out, var)

    def shared(self, c, m, label):
        return shared(c, m, label)

    def dns_name(self, c, cn, msg, var, path, expected):
        data = c.pybytes[msg]
        off = dns_name_offset(data, path)
        labels = []
        while True:
            b = data[off]
            if b & 0xC0 == 0xC0:
                ptr = ((b & 0x3F) << 8) | data[off + 1]
                c.check(var, path + [("var", "Pointer")], ptr)
                c, var, path, off = cn, cn.fresh("dn"), [], ptr
                c.read(var, data[ptr:])
            elif b == 0:
                c.check_variant(var, path + [("var", "Labels")], "End")
                break
            else:
                text = data[off + 1 : off + 1 + b].decode()
                labels.append(text)
                part = path + [("var", "Labels"), ("var", "Part")]
                c.check(var, part + ["text"], text)
                path, off = part + ["next"], off + 1 + b
        if ".".join(labels) != expected:
            raise ValueError(f"{path}: {'.'.join(labels)} is not {expected}")
