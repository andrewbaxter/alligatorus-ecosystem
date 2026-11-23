"""good-ormning-pg-db-<case>.atz: one of the crate's postgres integration tests (pg_db_spec.py, `case_name`) on a real
database, an llvm app over executor-uv.atz, postgres-uv.atz and good-ormning-pg-uv.atz
(tests/ormning/good-ormning-pg-db-<case>.att runs it over tests/postgres/postgres-test.sh's temporary cluster).

One stage up (`mk`) good-ormning-pg.atz builds the case's versions in order and, after each, the queries of that
version (the steps' and the migration callbacks'), turned into constants with good-ormning-pg-uv.atz's
`query_spec_ordered` (the function's arguments in the macro's parameter order, as the crate's macro passes them) and
`migration_spec`; `mk` also yields, per checked query, whether each output is optional (its built type's `opt`),
which the checks need and the spec doesn't say. `queries` makes the coroutines; each version's migration callback is
good-ormning-pg-uv.atz's `callback` over the version's callback queries (the spec's callback steps are parameterless
queries expected to succeed, so a failing one throws out of the migration).

The steps run in the coroutine `steps(conn)`, whose body is composed at the app's compile time (host code): a list of
staged statements joined by `eval.expr_seq`, where a check of an output is one of two statements (the output's value, or
the option holding it) chosen by `mk`'s flag. Parameters are made from the spec's values by their types (text and bytes
as owned byte vecs, borrowed by the call; `opt` an option, `arr` a vec); results are compared by the expected value's
kind (integers and floats as untyped literals, booleans as `i1`, text and bytes byte by byte, a time as its
milliseconds; `("after", ms)` a greater time); a `maybe_one` row's checks are one statement matching the option once (a
match consumes it), its `none` arm the failed check of the row. A failed check prints `fail <case>: <what>` and counts;
a step expected to fail runs in its own catch (`fail <case>: step N succeeded`); any other runtime error ends the case
with `fail <case>: threw` (as sqlite_db_test.py's), a failed connection `fail <case>: connect`. The exit status is the
number of failures."""

from ..eco_mb import p
from ..llvm.kit import Kit, bytes_same
from ..postgres import client_test, client_uv
from ..root_mode import APP, platform_let, root_mode_finish
from ..uv import tasks
from . import pg, pg_uv, test_common
from . import pg_db_spec as spec
from .pg_test import Case

# the parameter prims -> their llvm value type binding (text and bytes: the client's owned byte vec `buf`)
PRIM_TYPES = {
    "i16": "t_i16",
    "i32": "t_i32",
    "i64": "t_i64",
    "auto": "t_i64",
    "u32": "t_u32",
    "f32": "t_f32",
    "f64": "t_f64",
    "bool": "t_i1",
    "utctime_s": "t_i64",
    "utctime_ms": "t_i64",
}
TEXT_PRIMS = ("str", "bytes")
# the expectations reading the result's outputs (their queries get `mk`'s optional flags)
CHECKED = ("eq", "unordered", "partial")


class CaseDb(Case):
    """pg_test.py's case renderer, plus the query macro's forms the spec cases need (test_common.macro_expr)."""

    def expr(self, x):
        return test_common.macro_expr(self, x, Case.expr)


def _prim(t):
    """The base prim of the spec type `t` (a custom type's base)."""
    return dict(spec.CUSTOMS)[t[0][3:]] if t[0].startswith("ct:") else t[0]


def _elem_key(prim):
    """The option/vec element binding suffix of a prim's values (`o_<key>`, `v_<key>`)."""
    return "buf" if prim in TEXT_PRIMS else PRIM_TYPES[prim][2:]


def _returns(query):
    """The spec query's outputs (the clauses' `returns`)."""
    return query[-2].get("returns", [])


def _queries(case):
    """The case's queries: [(name, version, query, step index or None)]: the query steps' `s<i>`, the migration
    callbacks' `c<version>_<j>`."""
    out = []
    for si, step in enumerate(case["steps"]):
        if step[0] == "query":
            out.append(("s" + str(si), step[1], step[2], si))
        elif step[0] == "migrate":
            for number, steps in sorted(step[1].items()):
                for j, cstep in enumerate(steps):
                    if cstep[0] != "query" or cstep[1] != number or cstep[3] or cstep[4] != ("ok",):
                        raise ValueError("a callback step that is not a parameterless query expected to succeed")
                    out.append(("c" + str(number) + "_" + str(j), number, cstep[2], None))
    return out


def _mk(e, case, queries):
    """The block (one stage up) making `{q_<query>: qspec, ..., o_<query>: [opt, ...] (the checked ones), mig}`."""
    v = e.v
    c = CaseDb(e)
    checked = {n for n, _, _, si in queries if si is not None and case["steps"][si][4][0] in CHECKED}
    # the macro's parameter order (the order of the query function's arguments)
    params = {n: [] if si is None else case["steps"][si][3] for n, _, _, si in queries}
    blk = [e.let("S", e.import_local("S", pg.FILE)), e.let("G", e.import_local("G", pg_uv.FILE))]
    blk.append(e.let("vs", e.list_new(e.tup(e.mb.types_long(), c.lib("version", "type")))))
    out = []
    for number, ops in case["versions"]:
        blk += c.version(ops, "v")
        blk.append(e.push(v("vs"), e.tup(e.mb.as_(e.n(number), e.mb.types_long()), v("v"))))
        for name, qv, query, _ in queries:
            if qv != number:
                continue
            blk.append(e.let("b_" + name, e.call(c.lib("build_query"), e.tup(v("v"), c.query(query)))))
            order = e.list_new(e.mb.types_string(), *[e.dstr(pn) for pn, _, _ in params[name]])
            ordered = e.rec(p("query", v("b_" + name)), p("order", order))
            blk.append(e.let("q_" + name, e.call(e.fld(v("G"), "query_spec_ordered"), ordered)))
            out.append("q_" + name)
            if name not in checked:
                continue
            opts = "o_" + name
            blk.append(e.let(opts, e.list_new(e.mb.types_bool())))
            blk.append(
                e.match_of(
                    v("b_" + name),
                    "r",
                    None,
                    ("ok", e.foreach(e.fld(v("r"), "returns"), "col", e.push(v(opts), e.fld(v("col"), "type", "opt")))),
                    ("err", e.seq()),
                )
            )
            out.append(opts)
    blk.append(e.let("mig", e.call(e.fld(v("G"), "migration_spec"), e.call(c.lib("migrate"), v("vs")))))
    blk.append(e.ret(e.rec(*[p(n, v(n)) for n in out], p("mig", v("mig")))))
    return e.seq(*blk)


class _Steps:
    """The host statements composing the steps' body (`els`, a host list of staged statements) and the constant texts
    they use."""

    def __init__(self, e, k, io, top, case):
        self.e = e
        self.k = k
        self.io = io
        self.top = top
        self.case = case
        self.out = [e.let("els", e.list_new(e.mb.types_expr()))]
        self.texts = {}
        # the host list of staged elements `st` and `pick` push onto
        self.into = "els"

    def nested(self, name, make):
        """The staged expressions `make()` pushes (onto the host list `name`), joined into one block expression (host
        code, spliced with `e.lower`)."""
        e = self.e
        self.out.append(e.let(name, e.list_new(e.mb.types_expr())))
        outer, self.into = self.into, name
        make()
        self.into = outer
        return seq_of(e, name)

    def text(self, value):
        """The text dependency of `value` (str or bytes, ASCII)."""
        value = value.decode("ascii") if isinstance(value, bytes) else value
        value.encode("ascii")
        if value not in self.texts:
            self.texts[value] = "l_" + str(len(self.texts))
            self.k.text(self.top, self.texts[value], value)
        return self.texts[value]

    def st(self, *stmts):
        """Staged statements, each its own element (a `let` stays visible to the later ones)."""
        for s in stmts:
            self.out.append(self.e.push(self.e.v(self.into), self.e.stage(s)))

    def pick(self, flag, when_opt, when_plain):
        """The element `when_opt` if the host bool `flag` holds, else `when_plain` (staged statements)."""
        e = self.e
        # (each branch pushes its own stage: the two stages' results are of distinct types)
        lst = e.v(self.into)
        self.out.append(e.if_else(flag, e.push(lst, e.stage(when_opt)), e.push(lst, e.stage(when_plain))))

    def failed(self, what):
        """Prints `fail <case>: <what>` and counts it."""
        k = self.k
        msg = self.text("fail " + self.case + ": " + what)
        fails = k.at(k.gptr("fails"))
        return self.e.seq(k.lib("c", "puts", k.cstr(msg)), k.set(fails, k.add(fails, self.e.n(1))))

    def check(self, cond, what):
        return self.k.if_(self.e.not_(cond), self.failed(what))

    def i1(self, b):
        return self.e.mb.as_(self.e.b(b), self.k.lo("t_i1"))

    def is_some(self, x, cond=None):
        """Whether the option `x` holds a value (`__p`, with `cond(__p)` when given)."""
        e = self.e
        some = self.i1(True) if cond is None else cond(e.v("__p"))
        return e.match_of(x, "__p", None, ("some", some), ("none", self.i1(False)))

    def is_none(self, x):
        return self.e.match_of(x, "__p", None, ("some", self.i1(False)), ("none", self.i1(True)))

    def same(self, x, want):
        """Whether the output value `x` is the spec value `want` (not None), or for `("after", ms)` a later time."""
        e = self.e
        if isinstance(want, tuple) and want[0] == "after":
            return self.k.gt(x, e.n(want[1]))
        if isinstance(want, bool):
            return e.eq(x, self.i1(want))
        if isinstance(want, (int, float)):
            return e.eq(x, e.n(want))
        if isinstance(want, (str, bytes)):
            return bytes_same(e, self.k.lo, x, want)
        raise ValueError(want)

    def output(self, flag, x, want, what, guard):
        """The check of the output value `x` against `want` (None: NULL), as the output is optional (`flag`) or not;
        `guard(stmt)` the statement in its context (reaching the row)."""
        if want is None:
            plain = self.failed(what + " is not null")
            opt = self.check(self.is_none(x), what + " null")
        else:
            plain = self.check(self.same(x, want), what)
            opt = self.check(self.is_some(x, lambda v_: self.same(v_, want)), what)
        self.pick(flag, guard(opt), guard(plain))


def _arg(e, k, steps, out, bind, t, value):
    """The argument `value` (a spec value) of the spec type `t`: the staged expression, its lets onto `out`."""
    prim = _prim(t)
    mods = t[1:]
    v = e.v

    def scalar(x):
        if prim in TEXT_PRIMS:
            return steps.io.text_buf(steps.text(x))
        if prim == "bool":
            return steps.i1(x)
        return k.num(x, PRIM_TYPES[prim])

    def mk_type(kind, elem):
        return e.lower(e.fld(v(kind + "_" + _elem_key(prim)), elem))

    if mods == ():
        if prim not in TEXT_PRIMS:
            return scalar(value)
        out.append(e.let(bind, scalar(value)))
    elif mods == ("opt",):
        made = e.call(mk_type("o", "none"), e.tup()) if value is None else e.call(mk_type("o", "some"), scalar(value))
        out.append(e.let(bind, made))
    elif mods == ("arr",):
        out.append(e.let(bind, e.call(mk_type("v", "new"), e.tup())))
        out += [e.call(e.fld(v(bind), "push"), scalar(x)) for x in value]
    else:
        raise ValueError(t)
    return v(bind)


def _row_checks(steps, si, query, flags, row, x, guard):
    """The checks of the row value `x` against the spec row `row` (`{output: value}`, or the value of a one-output
    query; for `partial` `{output: ("eq", value) | ("after", ms)}`)."""
    e = steps.e
    outs = _returns(query)
    where = "step " + str(si)
    if len(outs) == 1:
        steps.output(flags(0), x, row, where, guard)
        return
    names = [o[1] if o[0] == "named" else o[1][2] for o in outs]
    for name, want in row.items():
        steps.output(flags(names.index(name)), e.fld(x, name), want, where + " " + name, guard)


def _query_step(e, k, steps, si, step):
    """The statements of the query step `si`."""
    _, _, query, params, expect = step
    v = e.v
    pre = []
    args = [_arg(e, k, steps, pre, "a_" + str(si) + "_" + str(j), t, value) for j, (_, t, value) in enumerate(params)]
    steps.st(*pre)
    call = e.call(e.lower(e.fld(v("qs"), "s" + str(si), "call")), e.tup(v("conn"), *args) if args else v("conn"))
    res = query[-1]
    where = "step " + str(si)
    r = "r_" + str(si)
    kind = expect[0]
    if kind == "fail":
        stmt = call if res == "none" else e.let(r, call)
        steps.st(
            e.mb.try_catch_finally(
                e.seq(stmt, steps.failed(where + " succeeded"), e.seq()),
                ("__e", e.lower(e.fld(v("rt"), "error")), e.seq()),
                None,
            )
        )
        return
    if res == "none":
        if expect != ("ok",):
            raise ValueError(expect)
        steps.st(call)
        return
    steps.st(e.let(r, call))
    x = v(r)

    def flags(j):
        return e.call_m(e.fld(v("mk"), "o_s" + str(si)), "get", e.int_of(j))

    def plain(s):
        return s

    def at(i):
        return e.call(e.fld(x, "at"), k.num(i, "t_usize"))

    def rows_of(n):
        """The many result's row count checked to be `n`: the guard of the row checks."""
        ok = "ok_" + str(si)
        steps.st(e.let(ok, e.eq(e.fld(x, "len"), e.n(n))), steps.check(v(ok), where + " " + str(n) + " rows"))
        return lambda s: k.if_(v(ok), s)

    if kind == "ok":
        return
    if kind == "len":
        steps.st(steps.check(e.eq(e.fld(x, "len"), e.n(expect[1])), where + " " + str(expect[1]) + " rows"))
        return
    if kind == "some":
        steps.st(steps.check(steps.is_some(x), where + " a row"))
        return
    if kind == "unordered":
        guard = rows_of(len(expect[1]))
        for want in sorted(set(expect[1]), key=repr):
            count = sum(1 for w in expect[1] if w == want)
            c = "n_" + str(si)
            what = where + " " + str(count) + " of " + repr(want)

            def counted(flag_opt, want=want, c=c, count=count, what=what):
                def matches(y):
                    if want is None:
                        return steps.is_none(y) if flag_opt else steps.i1(False)
                    return steps.is_some(y, lambda v_: steps.same(v_, want)) if flag_opt else steps.same(y, want)

                incr = e.mb.set(v(c), k.add(v(c), e.n(1)))
                return e.seq(
                    e.let(c, k.num(0, "t_i32")),
                    guard(e.seq(*[k.if_(matches(at(i)), incr) for i in range(len(expect[1]))])),
                    steps.check(e.eq(v(c), e.n(count)), what),
                )

            steps.pick(flags(0), counted(True), counted(False))
        return
    if kind == "partial":
        rows = [{name: chk[1] if chk[0] == "eq" else chk for name, chk in row.items()} for row in expect[1]]
    elif kind == "eq":
        rows = expect[1]
    else:
        raise ValueError(expect)
    if res == "one":
        if kind == "partial" and len(rows) != 1:
            raise ValueError(expect)
        _row_checks(steps, si, query, flags, rows[0] if kind == "partial" else rows, x, plain)
    elif res == "maybe_one":
        if kind != "eq":
            raise ValueError(expect)
        if rows is None:
            steps.st(steps.check(steps.is_none(x), where + " no row"))
            return
        # one match reading the row (the option is matched once: a match consumes it)
        checks = steps.nested("row_" + str(si), lambda: _row_checks(steps, si, query, flags, rows, v("__row"), plain))
        arms = [("some", e.seq(e.lower(checks), e.seq())), ("none", e.seq(steps.failed(where + " a row"), e.seq()))]
        steps.st(e.match_of(x, "__row", None, *arms))
    elif res == "many":
        guard = rows_of(len(rows))
        for i, row in enumerate(rows):
            _row_checks(steps, si, query, flags, row, at(i), guard)
    else:
        raise ValueError(res)


def seq_of(e, name):
    """The block expression (host code) of the staged elements of the host list `name`."""
    loc = e.call(e.eval_builtin("expr_loc"), e.stage(e.seq()))
    return e.call(e.eval_builtin("expr_seq"), e.rec(p("loc", loc), p("exprs", e.v(name)), p("return_stop", e.b(True))))


def module(e, case_name):
    (case,) = [c_ for c_ in spec.CASES if c_["name"] == case_name]
    name = case["name"]
    k = Kit(e)
    v = e.v
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    tasks.bind_libs(e, k, top)
    top.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    top.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    for n, text in [("s_path", "sock/.s.PGSQL.5432"), ("s_user", "at"), ("s_db", "postgres"), ("s_empty", "")]:
        k.text(top, n, text)
    k.global_(top, "fails", "t_i32")
    client_test.pg_let(e, top, client_uv.FILE)
    queries = _queries(case)
    top.append(e.let("mk", e.lower(_mk(e, case, queries))))
    top.append(e.let("gopu", e.import_local("gopu", pg_uv.FILE)))
    top.append(e.let("rt", e.call(e.fld(v("gopu"), "runtime"), v("pg"))))
    qs = e.rec(*[p(n, e.fld(v("mk"), "q_" + n)) for n, _, _, _ in queries])
    top.append(e.let("qs", e.call(e.fld(v("gopu"), "queries"), e.rec(p("rt", v("rt")), p("queries", qs)))))
    # the types the parameters are made of
    for key, elem in [("i32", v("t_i32")), ("i64", v("t_i64")), ("buf", e.fld(v("pg"), "buf"))]:
        top.append(e.let("o_" + key, e.call(e.fld(v("option"), "type"), elem)))
        top.append(e.let("v_" + key, e.call(e.fld(v("vec"), "type"), elem)))
    # the migration callbacks: per version, a constant coroutine over the callback queries
    callbacks = {}
    for n, qv, _, si in queries:
        if si is None:
            callbacks.setdefault(qv, []).append(n)
    for number, names in sorted(callbacks.items()):
        calls = e.tup(*[e.fld(v("qs"), n, "call") for n in names])
        made = e.call(
            e.fld(v("gopu"), "callback"), e.rec(p("rt", v("rt")), p("name", e.s(str(number))), p("calls", calls))
        )
        top.append(e.let("cb_" + str(number), made))
    cbs = e.mb.record([(e.n(number), e.fld(v("cb_" + str(number)), "call")) for number in sorted(callbacks)])
    top.append(
        e.let(
            "mig",
            e.call(
                e.fld(v("gopu"), "migration"),
                e.rec(p("rt", v("rt")), p("migration", e.fld(v("mk"), "mig")), p("callbacks", cbs)),
            ),
        )
    )
    io = tasks.Io(e, k)
    steps = _Steps(e, k, io, top, name)
    for si, step in enumerate(case["steps"]):
        if step[0] == "migrate":
            steps.st(e.call(e.lower(e.fld(v("mig"), "migrate", "call")), v("conn")))
        elif step[0] == "sql":
            t = "t_" + str(si)
            steps.st(
                e.let(t, io.text_buf(steps.text(step[1]))),
                e.mb.try_catch_finally(
                    e.seq(
                        e.let("__q", e.call(e.lower(e.fld(v("pg"), "query", "call")), e.tup(v("conn"), v(t)))), e.seq()
                    ),
                    ("__e", e.lower(e.fld(v("pg"), "error")), steps.failed("step " + str(si) + " threw")),
                    None,
                ),
            )
        else:
            _query_step(e, k, steps, si, step)
    top += steps.out
    steps_body = seq_of(e, "els")
    top.append(
        e.let(
            "steps_fn_t",
            e.call(
                k.llvm("fn_throws"),
                e.rec(
                    p("params", e.tup(e.fld(v("pg"), "conn_mut"))),
                    p("ret", v("t_void")),
                    p("throws", e.fld(v("rt"), "error")),
                ),
            ),
        )
    )
    tasks.coro_expr(e, k, top, "steps", ["conn"], "steps_fn_t", steps_body, spawned=False)
    top.append(e.let("checks_fn_t", k.fn_t([], "t_void")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    connect = e.call(e.lower(e.fld(v("pg"), "connect", "call")), e.tup(v("t_path"), v("t_user"), v("t_db"), v("t_pw")))
    checks = e.mb.try_catch_finally(
        e.seq(
            e.let("t_path", io.text_buf("s_path")),
            e.let("t_user", io.text_buf("s_user")),
            e.let("t_db", io.text_buf("s_db")),
            e.let("t_pw", io.text_buf("s_empty")),
            e.let("conn", connect),
            e.mb.try_catch_finally(
                e.seq(e.call(e.lower(e.fld(v("steps"), "call")), v("conn")), e.seq()),
                ("__e", e.lower(e.fld(v("rt"), "error")), steps.failed("threw")),
                None,
            ),
            e.call(e.lower(e.fld(v("pg"), "close", "call")), v("conn")),
            e.seq(),
        ),
        ("__e", e.lower(e.fld(v("pg"), "error")), steps.failed("connect")),
        None,
    )
    tasks.coro(e, k, top, "checks", [], "checks_fn_t", checks)
    body = tasks.main_body(
        e,
        k,
        k.set(k.at(k.gptr("fails")), k.num(0, "t_i32")),
        tasks.spawn(e, k, "checks"),
        e.let("left", io.ex("run", e.tup())),
        e.mb.return_to("main", k.add(e.v("left"), k.at(k.gptr("fails")))),
    )
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(p("mod", e.v("ll")), p("params", e.tup()), p("ty", e.v("main_fn_t")), p("body", e.stage(body))),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
