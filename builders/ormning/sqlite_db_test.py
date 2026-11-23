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
from ..eco_mb import entry
from .sqlite_test import Case


class CaseDb(Case):
    """sqlite_test.py's case renderer, plus the query macro's forms the spec cases need: `("null", "any_null")` (the
    macro's `null`, of type AnyNull) and `("agg", call, cond or None, [(x, order)...])` (the function call `call`
    with the aggregate clauses `filter (where cond)` and the in-argument `order by`)."""

    def expr(self, x):
        if x == ("null", "any_null"):
            builder, module_builder = self.builder, self.module_builder
            simple = builder.record(
                entry("custom", builder.option_none(module_builder.types_string())),
                entry("type", builder.call(self.lib("prims", "any_null"), builder.tuple())),
            )
            no = module_builder.as_(builder.boolean(False), module_builder.types_bool())
            any_null = module_builder.as_(
                builder.record(entry("arr", no), entry("opt", no), entry("type", simple)), self.lib("types", "type")
            )
            return builder.call(self.lib("expr", "lit_null"), any_null)
        if x[0] == "agg":
            builder, module_builder = self.builder, self.module_builder
            _, call, filter_, order = x

            def c(k):
                return builder.field(builder.use("call"), k)

            et = self.lib("expr", "type")
            order_by = builder.list_new(
                self.lib("expr", "order_by_type"),
                *[
                    module_builder.as_(
                        builder.record(
                            entry("expr", self.expr(o)),
                            entry("order", builder.call(self.lib("order", od), builder.tuple())),
                        ),
                        self.lib("expr", "order_by_type"),
                    )
                    for o, od in order
                ],
            )
            changed = module_builder.as_(
                builder.record(
                    *[entry(k, c(k)) for k in ["func", "args", "compute_type", "distinct"]],
                    entry(
                        "filter",
                        builder.option_none(et) if filter_ is None else builder.option_some(et, self.expr(filter_)),
                    ),
                    entry("order_by", order_by),
                ),
                self.lib("expr", "call_type"),
            )
            return builder.match_of(
                builder.call_method_no_argument(self.expr(call), "view"),
                "call",
                builder.module_builder.panic(builder.string_constant("aggregate clauses on a non-call")),
                ("call", builder.call(self.lib("expr", "call"), changed)),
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


def _host(builder, c, case, texts):
    """Top-level statements building the case's versions and queries and filling `qs_<case>`; returns the per-step
    text indices: {("query", step index): (sql index, {param: index})} and the migration indices."""
    name = case["name"]
    qs = "qs_" + name
    vs = "vs_" + name
    out = [
        builder.let(qs, builder.list_new(builder.module_builder.types_string())),
        builder.let(vs, builder.list_new(builder.tuple(builder.module_builder.types_long(), c.lib("version", "type")))),
    ]
    queries = {}
    for number, ops in case["versions"]:
        block = c.version(ops, "v")
        block.append(
            builder.push(
                builder.use(vs),
                builder.tuple(
                    builder.module_builder.as_(builder.number(number), builder.module_builder.types_long()),
                    builder.use("v"),
                ),
            )
        )
        for si, step in enumerate(case["steps"]):
            if step[0] != "query" or step[1] != number:
                continue
            names = []
            _params(step[2], names)
            sql_i = texts.add()
            param_is = {pn: texts.add() for pn in names}
            queries[si] = (sql_i, param_is)
            block.append(
                builder.let("qr", builder.call(c.lib("build_query"), builder.tuple(builder.use("v"), c.query(step[2]))))
            )
            ok = [builder.push(builder.use(qs), builder.field(builder.use("r"), "sql"))]
            for pn in names:
                ok.append(
                    builder.push(
                        builder.use(qs),
                        builder.module_builder.labeled(
                            "pi",
                            builder.sequence(
                                builder.let("pic", builder.record(builder.entry("v", builder.int_of(1)))),
                                builder.foreach(
                                    builder.field(builder.use("r"), "args"),
                                    "a",
                                    builder.sequence(
                                        builder.if_only(
                                            builder.equal(
                                                builder.field(builder.use("a"), "name"), builder.string_constant(pn)
                                            ),
                                            builder.module_builder.return_to(
                                                "pi",
                                                builder.concatenate(
                                                    builder.string_constant("?"),
                                                    builder.to_string(builder.field(builder.use("pic"), "v")),
                                                ),
                                            ),
                                        ),
                                        builder.increment(builder.field(builder.use("pic"), "v")),
                                    ),
                                ),
                                builder.module_builder.panic(builder.string_constant(name + ": no parameter " + pn)),
                            ),
                        ),
                    )
                )
            block.append(
                builder.match_of(
                    builder.use("qr"),
                    "r",
                    None,
                    ("ok", builder.sequence(*ok)),
                    (
                        "err",
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string_constant(name + ": "), builder.join(builder.use("r"), "\n")
                            )
                        ),
                    ),
                )
            )
        out.append(builder.sequence(*block))
    mig = {"init": texts.add(), "set": texts.add(), "get": texts.add()}
    for number, _ in case["versions"]:
        mig[number] = texts.add()

    def script(stmts):
        return builder.join(stmts, ";\n")

    ok = [
        builder.push(builder.use(qs), script(builder.field(builder.use("m"), "init"))),
        builder.push(builder.use(qs), builder.field(builder.use("m"), "set_version")),
        builder.push(builder.use(qs), builder.field(builder.use("m"), "get_version")),
        builder.foreach(
            builder.field(builder.use("m"), "versions"),
            "mv",
            builder.push(builder.use(qs), script(builder.field(builder.use("mv"), "statements"))),
        ),
    ]
    out.append(
        builder.match_of(
            builder.call(c.lib("migrate"), builder.use(vs)),
            "m",
            None,
            ("ok", builder.sequence(*ok)),
            (
                "err",
                builder.module_builder.panic(
                    builder.concatenate(builder.string_constant(name + ": "), builder.join(builder.use("m"), "\n"))
                ),
            ),
        )
    )
    for i in range(texts.n):
        out.append(
            builder.let(
                texts.binding(i),
                builder.call(
                    builder.field(builder.use("llvm"), "cstr_dep"),
                    builder.record(
                        builder.entry("name", builder.string(texts.binding(i))),
                        builder.entry("text", builder.call_method(builder.use(qs), "get", builder.int_of(i))),
                    ),
                ),
            )
        )
    return out, queries, mig


def module(builder, case_name):
    c = CaseDb(builder)
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("sq", builder.import_local("sqlite", SQLITE_FILE)))
    top.append(builder.let("S", builder.import_local("S", sqlite.FILE)))
    top.append(builder.let("rarray", builder.import_local("sqlite", RARRAY_FILE)))
    top.append(builder.let("ra", builder.call(builder.field(builder.use("rarray"), "module"), builder.use("ll"))))
    top.append(builder.let("t_i64", builder.field(builder.use("llvm"), "i64")))
    top.append(
        builder.let(
            "case_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    literals = {}

    def literal(text):
        """A constant text of the spec (labels, bound text values)."""
        if text not in literals:
            b = "l_" + str(len(literals))
            literals[text] = b
            top.append(
                builder.let(
                    b,
                    builder.call(
                        builder.field(builder.use("llvm"), "cstr_dep"),
                        builder.record(
                            builder.entry("name", builder.string(b)), builder.entry("text", builder.string(text))
                        ),
                    ),
                )
            )
        return literals[text]

    def lo(name):
        return builder.lower(builder.use(name))

    def sq(name):
        return builder.lower(builder.field(builder.use("sq"), name))

    def i32(n):
        return builder.module_builder.as_(builder.number(n), lo("t_i32"))

    def i64(n):
        return builder.module_builder.as_(builder.number(n), lo("t_i64"))

    def text(name):
        return builder.module_builder.as_(builder.call(lo(name), builder.tuple()), sq("bytes_of"))

    def call(name, *args):
        return builder.call(sq(name), args[0] if len(args) == 1 else builder.tuple(*args))

    def ra(name, *args):
        return builder.call(
            builder.lower(builder.field(builder.use("rarray"), name)),
            args[0] if len(args) == 1 else builder.tuple(*args),
        )

    def rm(name, *args):
        return builder.call(
            builder.lower(builder.field(builder.use("ra"), name)), args[0] if len(args) == 1 else builder.tuple(*args)
        )

    puts = builder.lower(builder.field(builder.use("c"), "puts"))

    case_names = []
    for case in [c_ for c_ in spec.CASES if c_["name"] == case_name]:
        name = case["name"]
        texts = Texts(name)
        host, queries, mig = _host(builder, c, case, texts)
        top += host

        def failed(what, name=name):
            """Prints `fail <case>: <what>` and counts it."""
            return builder.sequence(
                builder.call(
                    puts,
                    builder.module_builder.field(
                        builder.call(lo(literal("fail " + name + ": " + what)), builder.tuple()), builder.number(0)
                    ),
                ),
                builder.module_builder.set(
                    builder.use("fails"), builder.module_builder.operator_add(builder.use("fails"), builder.number(1))
                ),
            )

        def check(cond, what):
            return builder.if_only(builder.not_(cond), failed(what))

        def column(stmt, k, value, where):
            if value is None:
                return [check(builder.equal(call("column_type", stmt, i32(k)), sq("type_null")), where + " null")]
            if isinstance(value, bool) or isinstance(value, int):
                return [
                    check(
                        builder.equal(call("column_int64", stmt, i32(k)), builder.number(int(value))),
                        where + " = " + str(value),
                    )
                ]
            if isinstance(value, float):
                return [
                    check(
                        builder.equal(call("column_double", stmt, i32(k)), builder.number(value)),
                        where + " = " + repr(value),
                    )
                ]
            is_blob = isinstance(value, tuple)
            raw = (value[1] if is_blob else value).encode()
            got = "col_" + str(k)
            out = [builder.let(got, call("column_blob" if is_blob else "column_text", stmt, i32(k)))]
            out.append(
                check(
                    builder.equal(builder.field(builder.use(got), "len"), builder.number(len(raw))),
                    where + " length " + str(len(raw)),
                )
            )
            for bi, b in enumerate(raw):
                out.append(
                    check(
                        builder.equal(
                            builder.call(builder.field(builder.use(got), "at"), builder.number(bi)), builder.number(b)
                        ),
                        where + " byte " + str(bi),
                    )
                )
            return out

        def push(arr, value):
            """Appends `value` (a spec value) to the array elements `arr`."""
            if value is None:
                return ra("push_null", arr)
            if isinstance(value, bool) or isinstance(value, int):
                return ra("push_int64", arr, i64(int(value)))
            if isinstance(value, float):
                return ra(
                    "push_double",
                    arr,
                    builder.module_builder.as_(
                        builder.number(value), builder.field(builder.lower(builder.use("llvm")), "f64")
                    ),
                )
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
                return [
                    call(
                        "bind_double",
                        stmt,
                        idx,
                        builder.module_builder.as_(
                            builder.number(value), builder.field(builder.lower(builder.use("llvm")), "f64")
                        ),
                    )
                ]
            if isinstance(value, tuple) and value[0] == "array":
                return [
                    builder.let(arr + "_v", ra("values_new", builder.tuple())),
                    *[push(builder.use(arr + "_v"), x) for x in value[1]],
                    builder.let(
                        arr, ra("new", builder.call(builder.field(builder.use(arr + "_v"), "move"), builder.tuple()))
                    ),
                    rm("bind_array", stmt, idx, builder.use(arr)),
                ]
            if isinstance(value, tuple):
                return [call("bind_blob", stmt, idx, text(literal(value[1])))]
            return [call("bind_text", stmt, idx, text(literal(value)))]

        stmts = [
            builder.let("db", call("open", text(literal(":memory:")), sq("open_readwrite"))),
            rm("register", builder.use("db")),
        ]
        applied = []
        for si, step in enumerate(case["steps"]):
            kind = step[0]
            if kind == "migrate":
                if not applied:
                    stmts.append(call("exec", builder.use("db"), text(texts.binding(mig["init"]))))
                for number, _ in case["versions"]:
                    if number in applied:
                        continue
                    stmts.append(call("exec", builder.use("db"), text(texts.binding(mig[number]))))
                    sv = "sv_" + str(si) + "_" + str(number)
                    stmts.append(builder.let(sv, call("prepare", builder.use("db"), text(texts.binding(mig["set"])))))
                    stmts.append(call("bind_int64", builder.use(sv), i32(1), i64(number)))
                    stmts.append(check(builder.not_(call("step", builder.use(sv))), "store version " + str(number)))
                    applied.append(number)
                    if number == step[1]:
                        break
            elif kind == "version":
                gv = "gv_" + str(si)
                stored = -1 if step[1] is None else step[1]
                stmts.append(call("exec", builder.use("db"), text(texts.binding(mig["init"]))))
                stmts.append(builder.let(gv, call("prepare", builder.use("db"), text(texts.binding(mig["get"])))))
                stmts.append(check(call("step", builder.use(gv)), "version row"))
                stmts.append(
                    check(
                        builder.equal(call("column_int64", builder.use(gv), i32(0)), builder.number(stored)),
                        "version " + str(stored),
                    )
                )
            elif kind == "query":
                _, number, _, params, expect = step
                sql_i, param_is = queries[si]
                st = "st_" + str(si)
                where = "step " + str(si)
                stmts.append(builder.let(st, call("prepare", builder.use("db"), text(texts.binding(sql_i)))))
                for pn, pi in param_is.items():
                    ix = "ix_" + str(si) + "_" + pn
                    stmts.append(
                        builder.let(ix, call("bind_parameter_index", builder.use(st), text(texts.binding(pi))))
                    )
                    stmts.append(
                        check(builder.not_(builder.equal(builder.use(ix), builder.number(0))), where + " param " + pn)
                    )
                    stmts += bind(builder.use(st), builder.use(ix), params[pn], "arr_" + str(si) + "_" + pn)
                if expect == "fail":
                    stmts.append(
                        builder.module_builder.try_catch_finally(
                            builder.sequence(call("step", builder.use(st)), failed(where + " succeeded")),
                            ("err", lo("t_i32"), builder.sequence()),
                            None,
                        )
                    )
                    continue
                rows = [None] * expect if isinstance(expect, int) else expect or []
                for ri, row in enumerate(rows):
                    stmts.append(check(call("step", builder.use(st)), where + " row " + str(ri)))
                    for k, value in enumerate(row or []):
                        stmts += column(builder.use(st), k, value, where + " row " + str(ri) + " col " + str(k))
                stmts.append(check(builder.not_(call("step", builder.use(st))), where + " no more rows"))
            else:
                raise ValueError(step)
        body = builder.sequence(
            builder.let("fails", i32(0)),
            builder.module_builder.try_catch_finally(
                builder.sequence(*stmts),
                (
                    "err",
                    lo("t_i32"),
                    failed("threw"),
                ),
                None,
            ),
            builder.return_(builder.use("fails")),
        )
        fn = "case_" + name
        top.append(func(builder, "llvm", "ll", fn, [], "case_fn_t", body))
        case_names.append(fn)
    main_body = builder.sequence(
        builder.let("fails", i32(0)),
        *[
            builder.module_builder.set(
                builder.use("fails"),
                builder.module_builder.operator_add(builder.use("fails"), builder.call(lo(fn), builder.tuple())),
            )
            for fn in case_names
        ],
        builder.return_(builder.use("fails")),
    )
    top.append(main_func(builder, "ll", "case_fn_t", main_body))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
