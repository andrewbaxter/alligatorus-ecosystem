"""good-ormning-pg-db-<case>.atz: one of the crate's postgres integration tests (pg_db_spec.py, `case_name`) on a real
database, an llvm app over executor-uv.atz, postgres-uv.atz and good-ormning-pg-uv.atz
(tests/ormning/good-ormning-pg-db-<case>.att runs it over tests/postgres/postgres-test.sh's temporary cluster).

One stage up (`mk`) good-ormning-pg.atz builds the case's versions in order and, after each, the queries of that
version (the steps' and the migration callbacks') and the migration: constants at the top level.
good-ormning-pg-uv.atz's `queries` makes the coroutines over them, each query with the macro's parameter order as its
argument order (as the crate's macro passes it). Per checked query (an expectation reading outputs: `eq`, `unordered`,
`partial`) the top level asserts, as the app compiles, that the built query types every compared output as the spec's
`types` entry says (the Rust test's asserted type, pg_db_spec.py): host code matches the constant `mk.q_<query>` and
compares each compared output's built `type` record with the spec's: the codec base of its prim (pg_uv.PRIM_BASES, so
`auto` and `i64`, or `any_time` and `utctime_s`, are one), its custom type (a `ct:<id>` expects the custom's rust
name `integration_tests::<id>`, a prim expects none), its `opt` and its `arr`; a mismatch is the app's compile error
`<case>: step <N> output <name>: built type <prim>[ custom <name>][ opt][ arr], expected <the same of the spec's>`
(`module_fail`), so a build typing an output otherwise than the test asserts (an `i32` count, a plain `sum`) fails to
compile instead of passing on the value alone. The spec's type is also what the checks are generated from (an optional
output is matched as the option, a time one compared by its milliseconds): the build is checked against the spec, never
consulted for the checks' shape. A case
with migration callbacks has the app's callback coroutine `cb(v, conn)` (`(version, pg.conn_mut) -> void throws
rt.error`, `version` the migration's enumeration from `versions`): a `match` on the version with an arm per version of
the case, awaiting that version's callback queries on `conn` in order (the spec's callback steps are parameterless
queries expected to succeed, so a failing one throws out of the migration), given to `migration` as
`callback_t.some(cb)`; a case without has `callback_t.none(())`.

The steps run in the coroutine `steps(conn)`, whose body is the staged block of the steps' statements (the builder
composes them; a `let` stays visible to the later ones). Parameters are made from the spec's values by their types
(text and bytes as owned byte vecs, borrowed by the call; a time (utctime_s, utctime_ms, any_time: the spec's
milliseconds since the epoch) the jiff `timestamp` of jiff-llvm.atz's `timestamp_from_millisecond`, its result union
matched around the statements using it, the `err` arm (milliseconds outside jiff's range) failing the case and skipping
them; `opt` an option, `arr` a vec); results are compared by the expected value's kind and the spec's output type
(integers and floats as untyped literals, booleans as `i1`, text and bytes byte by byte, a time by
`timestamp_as_millisecond` against the milliseconds; `("after", ms)` a greater time); a `maybe_one` row's checks are one
statement matching the option once (a match consumes it), its `none` arm the failed check of the row. A failed check
prints `fail <case>: <what>` and counts; a step expected to fail runs in its own catch (`fail <case>: step N
succeeded`); any other runtime error ends the case with `fail <case>: threw <kind>` (the runtime error's kind,
pg_uv.ERROR_KINDS; sqlite_db_test.py's `threw`), a failed connection `fail <case>: connect`. The exit status is the
number of failures."""

from .. import target_mb as tm
from ..eco_mb import p
from ..llvm.app import bytes_same
from ..llvm.kit import Kit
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
}
TEXT_PRIMS = ("str", "bytes")
# the time prims: jiff timestamps, the spec's values milliseconds since the epoch
TIME_PRIMS = ("utctime_s", "utctime_ms", "any_time")
# the spec's prim names that differ from good-ormning-pg.atz's `type_prim` variants
GOP_PRIMS = {"str": "string"}
# the expectations reading the result's outputs (their compared outputs' types are asserted)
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
    if prim in TIME_PRIMS:
        raise ValueError("no case has an optional or array time parameter")
    return "buf" if prim in TEXT_PRIMS else PRIM_TYPES[prim][2:]


def _returns(query):
    """The spec query's outputs (the clauses' `returns`)."""
    return query[-2].get("returns", [])


def _out_names(outs):
    """The names of the spec outputs `outs` (`named`, or the aliased field of an `expr`)."""
    return [o[1] if o[0] == "named" else o[1][2] for o in outs]


def _types(query, expect):
    """The spec types of the compared outputs of the checked expectation `expect`, {output index: type}: its `types`
    is a bare type when the query has one output, else `{output name: type}` naming exactly the compared outputs; None
    when nothing is compared (a maybe_one expected without row)."""
    outs = _returns(query)
    kind, value, types = expect
    if types is None:
        if kind == "eq" and value is None and query[-1] == "maybe_one":
            return None
        raise ValueError(expect)
    if len(outs) == 1:
        if not isinstance(types, tuple):
            raise ValueError(expect)
        return {0: types}
    rows = value if isinstance(value, list) else [value]
    if set(types) != {n for row in rows for n in row}:
        raise ValueError(expect)
    names = _out_names(outs)
    return {names.index(n): t for n, t in types.items()}


def _spec_prim(t):
    """The good-ormning prim (pg_uv.PRIM_BASES' key) of the spec type `t`, and the custom type's rust name (None for
    a prim)."""
    if t[0].startswith("ct:"):
        cid = t[0][3:]
        base = dict(spec.CUSTOMS)[cid]
        return GOP_PRIMS.get(base, base), "integration_tests::" + cid
    return GOP_PRIMS.get(t[0], t[0]), None


def _type_desc(t):
    """The spec type `t` as the type check's message states one: `<prim>[ custom <rust name>][ opt][ arr]`."""
    prim, custom = _spec_prim(t)
    return prim + ("" if custom is None else " custom " + custom) + "".join(" " + m for m in t[1:])


def jiff_call(e, name, arg):
    """The jiff-llvm.atz function `name` (the app's `jiff` import) called on `arg`."""
    return e.call(e.lower(e.fld(e.v("jiff"), name)), arg)


def with_timestamp(e, k, ms, bind, body, failed):
    """Statement: `body` (a staged statement) with `bind` bound to the jiff `timestamp` of the milliseconds since the
    epoch `ms` (`timestamp_from_millisecond`, its result union matched: `body` is the `ok` arm); the `err` arm (`ms`
    outside jiff's range) runs the statement `failed` instead. (A valueless `return` is no control end in a valued
    match, so the conversion encloses its use rather than yielding the timestamp.)"""
    made = jiff_call(e, "timestamp_from_millisecond", k.num(ms, "t_i64"))
    return e.match_of(made, bind, None, ("ok", e.seq(body, e.seq())), ("err", e.seq(failed, e.seq())))


def ms_of(e, x):
    """The milliseconds since the epoch of the jiff `timestamp` `x`."""
    return jiff_call(e, "timestamp_as_millisecond", x)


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


def mk_block(e, c, versions, queries):
    """The block (one stage up) making `{q_<query>: query_res, ..., mig: migration_res}` (the build results) with the
    case renderer `c`: the `versions` (number, ops pairs) built in order and, after each, the `queries` (name, version
    number, query triples) of that version; `mig` the migration of all the versions."""
    v = e.v
    blk = [e.let("S", e.import_local("S", pg.FILE))]
    blk.append(e.let("vs", e.list_new(e.tup(e.mb.types_long(), c.lib("version", "type")))))
    for number, ops in versions:
        blk += c.version(ops, "v")
        blk.append(e.push(v("vs"), e.tup(e.mb.as_(e.n(number), e.mb.types_long()), v("v"))))
        for name, qv, query in queries:
            if qv == number:
                blk.append(e.let("q_" + name, e.call(c.lib("build_query"), e.tup(v("v"), c.query(query)))))
    blk.append(e.let("mig", e.call(c.lib("migrate"), v("vs"))))
    blk.append(e.ret(e.rec(*[p("q_" + n, v("q_" + n)) for n, _, _ in queries], p("mig", v("mig")))))
    return e.seq(*blk)


def _type_checks(e, case, si, name, outs, types):
    """Top-level statements asserting, as the app compiles, that the built query `mk.q_<name>` (step `si`) types the
    compared outputs `types` ({output index: spec type}) as the spec says (the docstring's check: codec base, custom
    type, `opt`, `arr`); `outs` the output names. The constant is matched as the host value it is; a failed build has
    no outputs (`queries` reports it)."""
    v = e.v
    loc = e.call(e.eval_builtin("expr_loc"), e.stage(e.seq()))
    checks = []
    for j, t in sorted(types.items()):
        prim, custom = _spec_prim(t)
        ct = e.fld(e.call_m(e.fld(v("r"), "returns"), "get", e.int_of(j)), "type")
        built_prim = e.fld(ct, "type", "type")
        built_custom = e.fld(ct, "type", "custom")
        has_custom = e.fld(built_custom, "is_some")
        base = e.match_of(built_prim, "__pp", None, *[(tag, e.dstr(b)) for tag, b in pg_uv.PRIM_BASES.items()])
        if custom is None:
            custom_fits = e.not_(has_custom)
        else:
            custom_fits = tm.and_b(e, has_custom, e.eq(e.fld(built_custom, "value"), e.dstr(custom)))

        def flag(key):
            return e.fld(ct, key) if key in t[1:] else e.not_(e.fld(ct, key))

        fits = tm.and_b(
            e,
            e.eq(base, e.dstr(pg_uv.PRIM_BASES[prim])),
            tm.and_b(e, custom_fits, tm.and_b(e, flag("opt"), flag("arr"))),
        )
        built = e.cat(
            e.match_of(built_prim, "__pp", None, *[(tag, e.dstr(tag)) for tag in pg_uv.PRIM_BASES]),
            e.if_else(has_custom, e.cat(e.dstr(" custom "), e.fld(built_custom, "value")), e.dstr("")),
            e.if_else(e.fld(ct, "opt"), e.dstr(" opt"), e.dstr("")),
            e.if_else(e.fld(ct, "arr"), e.dstr(" arr"), e.dstr("")),
        )
        what = case + ": step " + str(si) + " output " + outs[j] + ": built type "
        msg = e.cat(e.s(what), built, e.s(", expected " + _type_desc(t)))
        checks.append(e.if_only(e.not_(fits), tm.module_fail(e, loc, msg)))
    return [e.match_of(e.fld(v("mk"), "q_" + name), "r", None, ("ok", e.seq(*checks)), ("err", e.seq()))]


class _Steps:
    """The staged statements of the steps' body (`stmts`, in order) and the constant texts they use."""

    def __init__(self, e, k, io, top, case):
        self.e = e
        self.k = k
        self.io = io
        self.top = top
        self.case = case
        self.stmts = []
        self.texts = {}
        # the list `st` appends to
        self.into = self.stmts

    def nested(self, make):
        """The statements `make()` pushes, as one block."""
        outer, self.into = self.into, []
        make()
        block = self.e.seq(*self.into)
        self.into = outer
        return block

    def text(self, value):
        """The text dependency of `value` (str or bytes, ASCII)."""
        value = value.decode("ascii") if isinstance(value, bytes) else value
        value.encode("ascii")
        if value not in self.texts:
            self.texts[value] = "l_" + str(len(self.texts))
            self.k.text(self.top, self.texts[value], value)
        return self.texts[value]

    def st(self, *stmts):
        """Statements of the body (a `let` stays visible to the later ones)."""
        self.into.extend(stmts)

    def failed(self, what):
        """Prints `fail <case>: <what>` and counts it."""
        k = self.k
        msg = self.text("fail " + self.case + ": " + what)
        fails = k.at(k.gptr("fails"))
        return self.e.seq(k.lib("c", "puts", k.cstr(msg)), k.set(fails, k.add(fails, self.e.n(1))))

    def check(self, cond, what):
        return self.k.if_(self.e.not_(cond), self.failed(what))

    def threw(self, err):
        """Prints `fail <case>: threw <kind>` for the runtime error `err` (`rt.error`) and counts it."""
        arms = [(kind, self.e.seq(self.failed("threw " + kind), self.e.seq())) for kind in pg_uv.ERROR_KINDS]
        return self.e.match_of(err, "__k", None, *arms)

    def i1(self, b):
        return self.e.mb.as_(self.e.b(b), self.k.lo("t_i1"))

    def is_some(self, x, cond=None):
        """Whether the option `x` holds a value (`__p`, with `cond(__p)` when given)."""
        e = self.e
        some = self.i1(True) if cond is None else cond(e.v("__p"))
        return e.match_of(x, "__p", None, ("some", some), ("none", self.i1(False)))

    def is_none(self, x):
        return self.e.match_of(x, "__p", None, ("some", self.i1(False)), ("none", self.i1(True)))

    def same(self, x, want, t):
        """Whether the output value `x` of the spec type `t` is the spec value `want` (not None), or for `("after",
        ms)` a later time (a time is compared by its milliseconds)."""
        e = self.e
        if _prim(t) in TIME_PRIMS:
            if isinstance(want, tuple) and want[0] == "after":
                return self.k.gt(ms_of(e, x), e.n(want[1]))
            return e.eq(ms_of(e, x), e.n(want))
        if isinstance(want, bool):
            return e.eq(x, self.i1(want))
        if isinstance(want, (int, float)):
            return e.eq(x, e.n(want))
        if isinstance(want, (str, bytes)):
            return bytes_same(e, self.k.lo, x, want)
        raise ValueError(want)

    def output(self, t, x, want, what, guard):
        """The check of the output value `x` of the spec type `t` against `want` (None: NULL), as the type is
        optional or not; `guard(stmt)` the statement in its context (reaching the row)."""
        if "arr" in t[1:]:
            raise ValueError(t)
        opt = "opt" in t[1:]
        if want is None:
            stmt = self.check(self.is_none(x), what + " null") if opt else self.failed(what + " is not null")
        elif opt:
            stmt = self.check(self.is_some(x, lambda v_: self.same(v_, want, t)), what)
        else:
            stmt = self.check(self.same(x, want, t), what)
        self.st(guard(stmt))


def _arg(e, k, steps, out, times, bind, what, t, value):
    """The argument `value` (a spec value) of the spec type `t`: the staged expression, its lets onto `out`; a time's
    `(bind, ms, what)` onto `times` (bound by `_with_times` around the statements using it, `what` naming it in a
    failure)."""
    prim = _prim(t)
    mods = t[1:]
    v = e.v

    def scalar(x):
        if prim in TEXT_PRIMS:
            return steps.io.text_buf(steps.text(x))
        if prim in TIME_PRIMS:
            times.append((bind, x, what))
            return v(bind)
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


def _row_checks(steps, si, query, types, row, x, guard):
    """The checks of the row value `x` against the spec row `row` (`{output: value}`, or the value of a one-output
    query; for `partial` `{output: ("eq", value) | ("after", ms)}`), `types` the compared outputs' spec types by
    index."""
    e = steps.e
    outs = _returns(query)
    where = "step " + str(si)
    if len(outs) == 1:
        steps.output(types[0], x, row, where, guard)
        return
    names = _out_names(outs)
    for name, want in row.items():
        steps.output(types[names.index(name)], e.fld(x, name), want, where + " " + name, guard)


def _with_times(e, k, steps, times, body):
    """The statements `body()` pushes, each time parameter of `times` (`_arg`'s `(bind, ms, what)`) bound around them
    (`with_timestamp`, nested in order; a failed conversion fails the case and skips them)."""
    if not times:
        body()
        return
    bind, ms, what = times[0]
    inner = steps.nested(lambda: _with_times(e, k, steps, times[1:], body))
    failed = steps.failed(what + " outside jiff's timestamp range")
    steps.st(with_timestamp(e, k, ms, bind, inner, failed))


def _query_step(e, k, steps, si, step):
    """The statements of the query step `si`."""
    _, _, query, params, expect = step
    pre = []
    times = []
    args = [
        _arg(e, k, steps, pre, times, "a_%d_%d" % (si, j), "step %d parameter %d" % (si, j), t, value)
        for j, (_, t, value) in enumerate(params)
    ]
    steps.st(*pre)
    _with_times(e, k, steps, times, lambda: _query_run(e, k, steps, si, query, args, expect))


def _query_run(e, k, steps, si, query, args, expect):
    """The statements running the query step `si` on the arguments `args` and checking its result by `expect`."""
    v = e.v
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
    # the compared outputs' spec types (nothing is compared by `ok`, `len`, `some` and a maybe_one without row)
    types = _types(query, expect) if kind in CHECKED else None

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
        t = types[0]
        opt = "opt" in t[1:]
        for want in sorted(set(expect[1]), key=repr):
            count = sum(1 for w in expect[1] if w == want)
            c = "n_" + str(si)
            what = where + " " + str(count) + " of " + repr(want)

            def matches(y, want=want):
                if want is None:
                    return steps.is_none(y) if opt else steps.i1(False)
                return steps.is_some(y, lambda v_: steps.same(v_, want, t)) if opt else steps.same(y, want, t)

            incr = e.mb.set(v(c), k.add(v(c), e.n(1)))
            steps.st(
                e.let(c, k.num(0, "t_i32")),
                guard(e.seq(*[k.if_(matches(at(i)), incr) for i in range(len(expect[1]))])),
                steps.check(e.eq(v(c), e.n(count)), what),
            )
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
        _row_checks(steps, si, query, types, rows[0] if kind == "partial" else rows, x, plain)
    elif res == "maybe_one":
        if kind != "eq":
            raise ValueError(expect)
        if rows is None:
            steps.st(steps.check(steps.is_none(x), where + " no row"))
            return
        # one match reading the row (the option is matched once: a match consumes it)
        checks = steps.nested(lambda: _row_checks(steps, si, query, types, rows, v("__row"), plain))
        arms = [("some", e.seq(checks, e.seq())), ("none", e.seq(steps.failed(where + " a row"), e.seq()))]
        steps.st(e.match_of(x, "__row", None, *arms))
    elif res == "many":
        guard = rows_of(len(rows))
        for i, row in enumerate(rows):
            _row_checks(steps, si, query, types, row, at(i), guard)
    else:
        raise ValueError(res)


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
    top.append(e.let("jiff", e.import_local("jiff", "jiff-llvm.atz")))
    for n, text in [("s_path", "sock/.s.PGSQL.5432"), ("s_user", "at"), ("s_db", "postgres"), ("s_empty", "")]:
        k.text(top, n, text)
    k.global_(top, "fails", "t_i32")
    client_test.pg_let(e, top, client_uv.FILE)
    queries = _queries(case)
    top.append(e.let("mk", e.lower(mk_block(e, CaseDb(e), case["versions"], [q[:3] for q in queries]))))
    top.append(e.let("gopu", e.import_local("gopu", pg_uv.FILE)))
    top.append(e.let("rt", e.call(e.fld(v("gopu"), "runtime"), v("pg"))))
    # the macro's parameter order (the order of the query function's arguments)
    params = {n: [] if si is None else case["steps"][si][3] for n, _, _, si in queries}
    qs = e.rec(
        *[
            p(n, e.rec(p("query", e.fld(v("mk"), "q_" + n)), p("order", e.tup(*[e.s(pn) for pn, _, _ in params[n]]))))
            for n, _, _, _ in queries
        ]
    )
    top.append(e.let("qs", e.call(e.fld(v("gopu"), "queries"), e.rec(p("rt", v("rt")), p("queries", qs)))))
    # the compared outputs' types asserted against the build
    for n, _, query, si in queries:
        expect = None if si is None else case["steps"][si][4]
        types = _types(query, expect) if expect is not None and expect[0] in CHECKED else None
        if types is not None:
            top += _type_checks(e, name, si, n, _out_names(_returns(query)), types)
    top.append(e.let("version", e.call(e.fld(v("gopu"), "versions"), e.fld(v("mk"), "mig"))))
    # the types the parameters are made of
    for key, elem in [("i32", v("t_i32")), ("i64", v("t_i64")), ("buf", e.fld(v("pg"), "buf"))]:
        top.append(e.let("o_" + key, e.call(e.fld(v("option"), "type"), elem)))
        top.append(e.let("v_" + key, e.call(e.fld(v("vec"), "type"), elem)))
    # the migration callback: the app's coroutine over the version and the transaction's connection, an arm per
    # version awaiting its callback queries
    callbacks = {}
    for n, qv, _, si in queries:
        if si is None:
            callbacks.setdefault(qv, []).append(n)
    callback_t = e.fld(v("gopu"), "callback_t")
    if callbacks:
        top.append(
            e.let(
                "cb_fn_t",
                e.call(
                    k.llvm("fn_throws"),
                    e.rec(
                        p("params", e.tup(v("version"), e.fld(v("pg"), "conn_mut"))),
                        p("ret", v("t_void")),
                        p("throws", e.fld(v("rt"), "error")),
                    ),
                ),
            )
        )
        arms = [
            (
                "v" + str(number),
                e.seq(*[e.call(e.lower(e.fld(v("qs"), n, "call")), v("conn")) for n in callbacks.get(number, [])]),
            )
            for number, _ in case["versions"]
        ]
        tasks.coro(e, k, top, "cb", ["v", "conn"], "cb_fn_t", e.match_of(v("v"), "__u", None, *arms), spawned=False)
        callback = e.call_m(callback_t, "some", v("cb"))
    else:
        callback = e.call_m(callback_t, "none", e.tup())
    top.append(
        e.let(
            "mig",
            e.call(
                e.fld(v("gopu"), "migration"),
                e.rec(
                    p("rt", v("rt")),
                    p("migration", e.fld(v("mk"), "mig")),
                    p("version", v("version")),
                    p("callback", callback),
                ),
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
    tasks.coro(e, k, top, "steps", ["conn"], "steps_fn_t", e.seq(*steps.stmts), spawned=False)
    top.append(e.let("t_loop", e.fld(e.v("ex"), "loop")))
    top.append(e.let("checks_fn_t", k.fn_t(["t_loop"], "t_void")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    connect = e.call(
        e.lower(e.fld(v("pg"), "connect", "call")), e.tup(v("l"), v("t_path"), v("t_user"), v("t_db"), v("t_pw"))
    )
    checks = e.mb.try_catch_finally(
        e.seq(
            e.let("t_path", io.text_buf("s_path")),
            e.let("t_user", io.text_buf("s_user")),
            e.let("t_db", io.text_buf("s_db")),
            e.let("t_pw", io.text_buf("s_empty")),
            e.let("conn", connect),
            e.mb.try_catch_finally(
                e.seq(e.call(e.lower(e.fld(v("steps"), "call")), v("conn")), e.seq()),
                ("__e", e.lower(e.fld(v("rt"), "error")), steps.threw(v("__e"))),
                None,
            ),
            e.call(e.lower(e.fld(v("pg"), "close", "call")), v("conn")),
            e.seq(),
        ),
        ("__e", e.lower(e.fld(v("pg"), "error")), steps.failed("connect")),
        None,
    )
    tasks.coro(e, k, top, "checks", ["l"], "checks_fn_t", checks)
    body = tasks.main_body(
        e,
        k,
        k.set(k.at(k.gptr("fails")), k.num(0, "t_i32")),
        e.let("g", io.ex("group", k.num(1, "t_i32"))),
        e.let("l0", io.ex("loop_at", v("g"), k.num(0, "t_i32"))),
        tasks.spawn(e, k, "checks", v("l0"), io.ex("loop_clone", v("l0"))),
        e.let("left", io.ex("run", v("g"))),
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
