"""good-ormning-sqlite-db-<case>.atz: one of the crate's sqlite integration tests (sqlite_db_spec.py, `case_name`) on a
real database, an llvm app over sqlite-3.51.atz (tests/ormning/good-ormning-sqlite-db-<case>.att runs it). At compile
time good-ormning-sqlite.atz builds each case's versions and queries; the migration statements (one text per version,
run with `exec`) and the query texts become constant texts of the app, and each parameter is bound by its placeholder
name (`?N`, from the built query's parameters). At run time every case runs on a fresh in-memory database; a failed
check prints `fail <case>: <check>` and counts, an SQLite failure prints `fail <case>: threw` and counts (a query
expected to fail is run in its own catch). The exit status is the number of failures.
Each case's connection has sqlite-rarray-3.51.atz's `rarray` module registered, and an array parameter value is an
array of its elements (built as a `values`, then shared with `new`) bound with `bind_array`, as the crate binds its
`Rc<Vec<Value>>` arrays.
"""

from ..llvm.app import func, llvm_setup, main_func
from ..root_mode import APP, root_mode_finish
from ..sqlite.sqlite import FILE as SQLITE_FILE
from ..sqlite.sqlite_rarray import FILE as RARRAY_FILE
from . import sqlite
from . import sqlite_db_spec as spec
from ..eco_mb import p
from .sqlite_test import Case


class CaseDb(Case):
    """sqlite_test.py's case renderer, plus the query macro's forms the spec cases need: `("null", "any_null")` (the
    macro's `null`, of type AnyNull) and `("agg", call, cond or None, [(x, order)...])` (the function call `call`
    with the aggregate clauses `filter (where cond)` and the in-argument `order by`)."""

    def expr(self, x):
        if x == ("null", "any_null"):
            e, mb = self.e, self.mb
            simple = e.rec(
                p("custom", e.opt_none(mb.types_string())), p("type", e.call(self.lib("prims", "any_null"), e.tup()))
            )
            no = mb.as_(e.b(False), mb.types_bool())
            any_null = mb.as_(e.rec(p("arr", no), p("opt", no), p("type", simple)), self.lib("types", "type"))
            return e.call(self.lib("expr", "lit_null"), any_null)
        if x[0] == "agg":
            e, mb = self.e, self.mb
            _, call, filter_, order = x

            def c(k):
                return e.fld(e.v("call"), k)

            et = self.lib("expr", "type")
            order_by = e.list_new(
                self.lib("expr", "order_by_type"),
                *[
                    mb.as_(
                        e.rec(p("expr", self.expr(o)), p("order", e.call(self.lib("order", od), e.tup()))),
                        self.lib("expr", "order_by_type"),
                    )
                    for o, od in order
                ],
            )
            changed = mb.as_(
                e.rec(
                    *[p(k, c(k)) for k in ["func", "args", "compute_type", "distinct"]],
                    p("filter", e.opt_none(et) if filter_ is None else e.opt_some(et, self.expr(filter_))),
                    p("order_by", order_by),
                ),
                self.lib("expr", "call_type"),
            )
            return e.match_of(
                e.call_m0(self.expr(call), "view"),
                "call",
                e.mb.panic(e.dstr("aggregate clauses on a non-call")),
                ("call", e.call(self.lib("expr", "call"), changed)),
            )
        return Case.expr(self, x)


def _params(x, out):
    """The parameter names of the spec expression/query `x`, in first-appearance order, into `out`."""
    if isinstance(x, tuple):
        # a parameter, or the array parameter of an `rarray` source
        if len(x) == 3 and x[0] in ("param", "rarray", "grarray") and isinstance(x[1], str):
            if x[1] not in out:
                out.append(x[1])
            return
        for y in x:
            _params(y, out)
    elif isinstance(x, list):
        for y in x:
            _params(y, out)
    elif isinstance(x, dict):
        for y in x.values():
            _params(y, out)


class Texts:
    """The case's host texts: each gets an index in the host list `qs_<case>` and a constant text binding."""

    def __init__(self, case):
        self.case = case
        self.n = 0

    def add(self):
        i = self.n
        self.n += 1
        return i

    def binding(self, i):
        return "c_" + self.case + "_" + str(i)


def _host(e, c, case, texts):
    """Top-level statements building the case's versions and queries and filling `qs_<case>`; returns the per-step
    text indices: {("query", step index): (sql index, {param: index})} and the migration indices."""
    name = case["name"]
    qs = "qs_" + name
    vs = "vs_" + name
    out = [
        e.let(qs, e.list_new(e.mb.types_string())),
        e.let(vs, e.list_new(e.tup(e.mb.types_long(), c.lib("version", "type")))),
    ]
    queries = {}
    for number, ops in case["versions"]:
        block = c.version(ops, "v")
        block.append(e.push(e.v(vs), e.tup(e.mb.as_(e.n(number), e.mb.types_long()), e.v("v"))))
        for si, step in enumerate(case["steps"]):
            if step[0] != "query" or step[1] != number:
                continue
            names = []
            _params(step[2], names)
            sql_i = texts.add()
            param_is = {pn: texts.add() for pn in names}
            queries[si] = (sql_i, param_is)
            block.append(e.let("qr", e.call(c.lib("build_query"), e.tup(e.v("v"), c.query(step[2])))))
            ok = [e.push(e.v(qs), e.fld(e.v("r"), "sql"))]
            for pn in names:
                ok.append(
                    e.push(
                        e.v(qs),
                        e.mb.labeled(
                            "pi",
                            e.seq(
                                e.let("pic", e.rec(e.p("v", e.int_of(1)))),
                                e.foreach(
                                    e.fld(e.v("r"), "args"),
                                    "a",
                                    e.seq(
                                        e.if_only(
                                            e.eq(e.fld(e.v("a"), "name"), e.dstr(pn)),
                                            e.mb.return_to("pi", e.cat(e.dstr("?"), e.to_str(e.fld(e.v("pic"), "v")))),
                                        ),
                                        e.incr(e.fld(e.v("pic"), "v")),
                                    ),
                                ),
                                e.mb.panic(e.dstr(name + ": no parameter " + pn)),
                            ),
                        ),
                    )
                )
            block.append(
                e.match_of(
                    e.v("qr"),
                    "r",
                    None,
                    ("ok", e.seq(*ok)),
                    ("err", e.mb.panic(e.cat(e.dstr(name + ": "), e.join(e.v("r"), "\n")))),
                )
            )
        out.append(e.seq(*block))
    mig = {"init": texts.add(), "set": texts.add(), "get": texts.add()}
    for number, _ in case["versions"]:
        mig[number] = texts.add()

    def script(stmts):
        return e.join(stmts, ";\n")

    ok = [
        e.push(e.v(qs), script(e.fld(e.v("m"), "init"))),
        e.push(e.v(qs), e.fld(e.v("m"), "set_version")),
        e.push(e.v(qs), e.fld(e.v("m"), "get_version")),
        e.foreach(e.fld(e.v("m"), "versions"), "mv", e.push(e.v(qs), script(e.fld(e.v("mv"), "statements")))),
    ]
    out.append(
        e.match_of(
            e.call(c.lib("migrate"), e.v(vs)),
            "m",
            None,
            ("ok", e.seq(*ok)),
            ("err", e.mb.panic(e.cat(e.dstr(name + ": "), e.join(e.v("m"), "\n")))),
        )
    )
    for i in range(texts.n):
        out.append(
            e.let(
                texts.binding(i),
                e.call(
                    e.fld(e.v("llvm"), "cstr_dep"),
                    e.rec(e.p("name", e.s(texts.binding(i))), e.p("text", e.call_m(e.v(qs), "get", e.int_of(i)))),
                ),
            )
        )
    return out, queries, mig


def module(e, case_name):
    c = CaseDb(e)
    top = []
    llvm_setup(e, top)
    top.append(e.let("sq", e.import_local("sqlite", SQLITE_FILE)))
    top.append(e.let("S", e.import_local("S", sqlite.FILE)))
    top.append(e.let("rarray", e.import_local("sqlite", RARRAY_FILE)))
    top.append(e.let("ra", e.call(e.fld(e.v("rarray"), "module"), e.v("ll"))))
    top.append(e.let("t_i64", e.fld(e.v("llvm"), "i64")))
    top.append(
        e.let("case_fn_t", e.call(e.fld(e.v("llvm"), "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32")))))
    )
    literals = {}

    def literal(text):
        """A constant text of the spec (labels, bound text values)."""
        if text not in literals:
            b = "l_" + str(len(literals))
            literals[text] = b
            top.append(
                e.let(b, e.call(e.fld(e.v("llvm"), "cstr_dep"), e.rec(e.p("name", e.s(b)), e.p("text", e.s(text)))))
            )
        return literals[text]

    def lo(name):
        return e.lower(e.v(name))

    def sq(name):
        return e.lower(e.fld(e.v("sq"), name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def i64(n):
        return e.mb.as_(e.n(n), lo("t_i64"))

    def text(name):
        return e.mb.as_(e.call(lo(name), e.tup()), sq("bytes_of"))

    def call(name, *args):
        return e.call(sq(name), args[0] if len(args) == 1 else e.tup(*args))

    def ra(name, *args):
        return e.call(e.lower(e.fld(e.v("rarray"), name)), args[0] if len(args) == 1 else e.tup(*args))

    def rm(name, *args):
        return e.call(e.lower(e.fld(e.v("ra"), name)), args[0] if len(args) == 1 else e.tup(*args))

    puts = e.lower(e.fld(e.v("c"), "puts"))

    case_names = []
    for case in [c_ for c_ in spec.CASES if c_["name"] == case_name]:
        name = case["name"]
        texts = Texts(name)
        host, queries, mig = _host(e, c, case, texts)
        top += host

        def failed(what, name=name):
            """Prints `fail <case>: <what>` and counts it."""
            return e.seq(
                e.call(puts, e.mb.field(e.call(lo(literal("fail " + name + ": " + what)), e.tup()), e.n(0))),
                e.mb.set(e.v("fails"), e.mb.operator_add(e.v("fails"), e.n(1))),
            )

        def check(cond, what):
            return e.if_only(e.not_(cond), failed(what))

        def column(stmt, k, value, where):
            if value is None:
                return [check(e.eq(call("column_type", stmt, i32(k)), sq("type_null")), where + " null")]
            if isinstance(value, bool) or isinstance(value, int):
                return [check(e.eq(call("column_int64", stmt, i32(k)), e.n(int(value))), where + " = " + str(value))]
            if isinstance(value, float):
                return [check(e.eq(call("column_double", stmt, i32(k)), e.n(value)), where + " = " + repr(value))]
            is_blob = isinstance(value, tuple)
            raw = (value[1] if is_blob else value).encode()
            got = "col_" + str(k)
            out = [e.let(got, call("column_blob" if is_blob else "column_text", stmt, i32(k)))]
            out.append(check(e.eq(e.fld(e.v(got), "len"), e.n(len(raw))), where + " length " + str(len(raw))))
            for bi, b in enumerate(raw):
                out.append(check(e.eq(e.call(e.fld(e.v(got), "at"), e.n(bi)), e.n(b)), where + " byte " + str(bi)))
            return out

        def push(arr, value):
            """Appends `value` (a spec value) to the array elements `arr`."""
            if value is None:
                return ra("push_null", arr)
            if isinstance(value, bool) or isinstance(value, int):
                return ra("push_int64", arr, i64(int(value)))
            if isinstance(value, float):
                return ra("push_double", arr, e.mb.as_(e.n(value), e.fld(e.lower(e.v("llvm")), "f64")))
            if isinstance(value, tuple):
                return ra("push_blob", arr, text(literal(value[1])))
            return ra("push_text", arr, text(literal(value)))

        def bind(stmt, idx, value, arr):
            """Statements binding `value` (a spec value; an array made as `arr`) to the parameter `idx`."""
            if value is None:
                return [call("bind_null", stmt, idx)]
            if isinstance(value, bool) or isinstance(value, int):
                return [call("bind_int64", stmt, idx, i64(int(value)))]
            if isinstance(value, float):
                return [call("bind_double", stmt, idx, e.mb.as_(e.n(value), e.fld(e.lower(e.v("llvm")), "f64")))]
            if isinstance(value, tuple) and value[0] == "array":
                return [
                    e.let(arr + "_v", ra("values_new", e.tup())),
                    *[push(e.v(arr + "_v"), x) for x in value[1]],
                    e.let(arr, ra("new", e.call(e.fld(e.v(arr + "_v"), "move"), e.tup()))),
                    rm("bind_array", stmt, idx, e.v(arr)),
                ]
            if isinstance(value, tuple):
                return [call("bind_blob", stmt, idx, text(literal(value[1])))]
            return [call("bind_text", stmt, idx, text(literal(value)))]

        stmts = [e.let("db", call("open", text(literal(":memory:")), sq("open_readwrite"))), rm("register", e.v("db"))]
        applied = []
        for si, step in enumerate(case["steps"]):
            kind = step[0]
            if kind == "migrate":
                if not applied:
                    stmts.append(call("exec", e.v("db"), text(texts.binding(mig["init"]))))
                for number, _ in case["versions"]:
                    if number in applied:
                        continue
                    stmts.append(call("exec", e.v("db"), text(texts.binding(mig[number]))))
                    sv = "sv_" + str(si) + "_" + str(number)
                    stmts.append(e.let(sv, call("prepare", e.v("db"), text(texts.binding(mig["set"])))))
                    stmts.append(call("bind_int64", e.v(sv), i32(1), i64(number)))
                    stmts.append(check(e.not_(call("step", e.v(sv))), "store version " + str(number)))
                    applied.append(number)
                    if number == step[1]:
                        break
            elif kind == "version":
                gv = "gv_" + str(si)
                stored = -1 if step[1] is None else step[1]
                stmts.append(call("exec", e.v("db"), text(texts.binding(mig["init"]))))
                stmts.append(e.let(gv, call("prepare", e.v("db"), text(texts.binding(mig["get"])))))
                stmts.append(check(call("step", e.v(gv)), "version row"))
                stmts.append(check(e.eq(call("column_int64", e.v(gv), i32(0)), e.n(stored)), "version " + str(stored)))
            elif kind == "query":
                _, number, _, params, expect = step
                sql_i, param_is = queries[si]
                st = "st_" + str(si)
                where = "step " + str(si)
                stmts.append(e.let(st, call("prepare", e.v("db"), text(texts.binding(sql_i)))))
                for pn, pi in param_is.items():
                    ix = "ix_" + str(si) + "_" + pn
                    stmts.append(e.let(ix, call("bind_parameter_index", e.v(st), text(texts.binding(pi)))))
                    stmts.append(check(e.not_(e.eq(e.v(ix), e.n(0))), where + " param " + pn))
                    stmts += bind(e.v(st), e.v(ix), params[pn], "arr_" + str(si) + "_" + pn)
                if expect == "fail":
                    stmts.append(
                        e.mb.try_catch_finally(
                            e.seq(call("step", e.v(st)), failed(where + " succeeded")),
                            ("err", lo("t_i32"), e.seq()),
                            None,
                        )
                    )
                    continue
                rows = [None] * expect if isinstance(expect, int) else expect or []
                for ri, row in enumerate(rows):
                    stmts.append(check(call("step", e.v(st)), where + " row " + str(ri)))
                    for k, value in enumerate(row or []):
                        stmts += column(e.v(st), k, value, where + " row " + str(ri) + " col " + str(k))
                stmts.append(check(e.not_(call("step", e.v(st))), where + " no more rows"))
            else:
                raise ValueError(step)
        body = e.seq(
            e.let("fails", i32(0)),
            e.mb.try_catch_finally(
                e.seq(*stmts),
                (
                    "err",
                    lo("t_i32"),
                    failed("threw"),
                ),
                None,
            ),
            e.ret(e.v("fails")),
        )
        fn = "case_" + name
        top.append(func(e, "llvm", "ll", fn, [], "case_fn_t", body))
        case_names.append(fn)
    main_body = e.seq(
        e.let("fails", i32(0)),
        *[e.mb.set(e.v("fails"), e.mb.operator_add(e.v("fails"), e.call(lo(fn), e.tup()))) for fn in case_names],
        e.ret(e.v("fails")),
    )
    top.append(main_func(e, "ll", "case_fn_t", main_body))
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
