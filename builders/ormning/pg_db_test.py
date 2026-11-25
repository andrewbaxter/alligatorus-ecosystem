"""good_ormning_pg_db_<case>.atz: one of the crate's postgres integration tests (pg_db_spec.py, `case_name`) on a real
database, an llvm app over executor_uv.atz, postgres_uv.atz and good_ormning_pg_uv.atz
(tests/ormning/good_ormning_pg_db_<case>.att runs it over tests/postgres/postgres_test.sh's temporary cluster).

One stage up (`mk`) good_ormning_pg.atz builds the case's versions in order and, after each, the queries of that
version (the steps' and the migration callbacks') and the migration: constants at the top level.
good_ormning_pg_uv.atz's `queries` makes the coroutines over them, each query with the macro's parameter order as its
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
milliseconds since the epoch) the jiff `timestamp` of jiff_llvm.atz's `timestamp_from_millisecond`, its result union
matched around the statements using it, the `err` arm (milliseconds outside jiff's range) failing the case and skipping
them; `opt` an option, `arr` a vec); results are compared by the expected value's kind and the spec's output type
(integers and floats as untyped literals, booleans as `i1`, text and bytes byte by byte, a time by
`timestamp_as_millisecond` against the milliseconds; `("after", ms)` a greater time); a `maybe_one` row's checks are one
statement matching the option once (a match consumes it), its `none` arm the failed check of the row. A failed check
prints `fail <case>: <what>` and counts; a step expected to fail runs in its own catch (`fail <case>: step N
succeeded`); any other runtime error ends the case with `fail <case>: threw <kind>` (the runtime error's kind,
pg_uv.ERROR_KINDS; sqlite_db_test.py's `threw`), a failed connection `fail <case>: connect`. The exit status is the
number of failures."""

from .. import target_builder as tm
from ..source_builder import entry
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
# the spec's prim names that differ from good_ormning_pg.atz's `type_prim` variants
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


def jiff_call(builder, name, arg):
    """The jiff_llvm.atz function `name` (the app's `jiff` import) called on `arg`."""
    return builder.call(builder.lower(builder.field(builder.use("jiff"), name)), arg)


def with_timestamp(builder, k, ms, bind, body, failed):
    """Statement: `body` (a staged statement) with `bind` bound to the jiff `timestamp` of the milliseconds since the
    epoch `ms` (`timestamp_from_millisecond`, its result union matched: `body` is the `ok` arm); the `err` arm (`ms`
    outside jiff's range) runs the statement `failed` instead. (A valueless `return` is no control end in a valued
    match, so the conversion encloses its use rather than yielding the timestamp.)"""
    made = jiff_call(builder, "timestamp_from_millisecond", k.number(ms, "type_i64"))
    return builder.match_of(
        made,
        bind,
        None,
        ("ok", builder.sequence(body, builder.sequence())),
        ("err", builder.sequence(failed, builder.sequence())),
    )


def ms_of(builder, x):
    """The milliseconds since the epoch of the jiff `timestamp` `x`."""
    return jiff_call(builder, "timestamp_as_millisecond", x)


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


def mk_block(builder, c, versions, queries):
    """The block (one stage up) making `{q_<query>: query_res, ..., mig: migration_res}` (the build results) with the
    case renderer `c`: the `versions` (number, ops pairs) built in order and, after each, the `queries` (name, version
    number, query triples) of that version; `mig` the migration of all the versions."""
    v = builder.use
    blk = [builder.let("S", builder.import_local("S", pg.FILE))]
    blk.append(
        builder.let(
            "vs", builder.list_new(builder.tuple(builder.module_builder.types_long(), c.library("version", "type")))
        )
    )
    for number, ops in versions:
        blk += c.version(ops, "v")
        blk.append(
            builder.push(
                v("vs"),
                builder.tuple(
                    builder.module_builder.as_(builder.number(number), builder.module_builder.types_long()), v("v")
                ),
            )
        )
        for name, qv, query in queries:
            if qv == number:
                blk.append(
                    builder.let(
                        "q_" + name, builder.call(c.library("build_query"), builder.tuple(v("v"), c.query(query)))
                    )
                )
    blk.append(builder.let("mig", builder.call(c.library("migrate"), v("vs"))))
    blk.append(
        builder.return_(builder.record(*[entry("q_" + n, v("q_" + n)) for n, _, _ in queries], entry("mig", v("mig"))))
    )
    return builder.sequence(*blk)


def _type_checks(builder, case, si, name, outs, types):
    """Top-level statements asserting, as the app compiles, that the built query `mk.q_<name>` (step `si`) types the
    compared outputs `types` ({output index: spec type}) as the spec says (the docstring's check: codec base, custom
    type, `opt`, `arr`); `outs` the output names. The constant is matched as the host value it is; a failed build has
    no outputs (`queries` reports it)."""
    v = builder.use
    loc = builder.call(builder.eval_builtin("expr_loc"), builder.stage(builder.sequence()))
    checks = []
    for j, t in sorted(types.items()):
        prim, custom = _spec_prim(t)
        ct = builder.field(builder.call_method(builder.field(v("r"), "returns"), "get", builder.int_of(j)), "type")
        built_prim = builder.field(ct, "type", "type")
        built_custom = builder.field(ct, "type", "custom")
        has_custom = builder.field(built_custom, "is_some")
        base = builder.match_of(
            built_prim, "__pp", None, *[(tag, builder.string_constant(b)) for tag, b in pg_uv.PRIM_BASES.items()]
        )
        if custom is None:
            custom_fits = builder.not_(has_custom)
        else:
            custom_fits = tm.and_bool(
                builder,
                has_custom,
                builder.equal(builder.field(built_custom, "value"), builder.string_constant(custom)),
            )

        def flag(key):
            return builder.field(ct, key) if key in t[1:] else builder.not_(builder.field(ct, key))

        fits = tm.and_bool(
            builder,
            builder.equal(base, builder.string_constant(pg_uv.PRIM_BASES[prim])),
            tm.and_bool(builder, custom_fits, tm.and_bool(builder, flag("opt"), flag("arr"))),
        )
        built = builder.concatenate(
            builder.match_of(
                built_prim, "__pp", None, *[(tag, builder.string_constant(tag)) for tag in pg_uv.PRIM_BASES]
            ),
            builder.if_else(
                has_custom,
                builder.concatenate(builder.string_constant(" custom "), builder.field(built_custom, "value")),
                builder.string_constant(""),
            ),
            builder.if_else(builder.field(ct, "opt"), builder.string_constant(" opt"), builder.string_constant("")),
            builder.if_else(builder.field(ct, "arr"), builder.string_constant(" arr"), builder.string_constant("")),
        )
        what = case + ": step " + str(si) + " output " + outs[j] + ": built type "
        msg = builder.concatenate(builder.string(what), built, builder.string(", expected " + _type_desc(t)))
        checks.append(builder.if_only(builder.not_(fits), tm.module_fail(builder, loc, msg)))
    return [
        builder.match_of(
            builder.field(v("mk"), "q_" + name),
            "r",
            None,
            ("ok", builder.sequence(*checks)),
            ("err", builder.sequence()),
        )
    ]


class _Steps:
    """The staged statements of the steps' body (`stmts`, in order) and the constant texts they use."""

    def __init__(self, builder, k, io, top, case):
        self.builder = builder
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
        block = self.builder.sequence(*self.into)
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
        fails = k.at(k.global_pointer("fails"))
        return self.builder.sequence(
            k.library_call("c", "puts", k.c_string(msg)), k.set(fails, k.add(fails, self.builder.number(1)))
        )

    def check(self, cond, what):
        return self.k.if_(self.builder.not_(cond), self.failed(what))

    def threw(self, err):
        """Prints `fail <case>: threw <kind>` for the runtime error `err` (`rt.error`) and counts it."""
        arms = [
            (kind, self.builder.sequence(self.failed("threw " + kind), self.builder.sequence()))
            for kind in pg_uv.ERROR_KINDS
        ]
        return self.builder.match_of(err, "__k", None, *arms)

    def i1(self, b):
        return self.builder.module_builder.as_(self.builder.boolean(b), self.k.lower_use("type_i1"))

    def is_some(self, x, cond=None):
        """Whether the option `x` holds a value (`__p`, with `cond(__p)` when given)."""
        builder = self.builder
        some = self.i1(True) if cond is None else cond(builder.use("__p"))
        return builder.match_of(x, "__p", None, ("some", some), ("none", self.i1(False)))

    def is_none(self, x):
        return self.builder.match_of(x, "__p", None, ("some", self.i1(False)), ("none", self.i1(True)))

    def same(self, x, want, t):
        """Whether the output value `x` of the spec type `t` is the spec value `want` (not None), or for `("after",
        ms)` a later time (a time is compared by its milliseconds)."""
        builder = self.builder
        if _prim(t) in TIME_PRIMS:
            if isinstance(want, tuple) and want[0] == "after":
                return self.k.greater(ms_of(builder, x), builder.number(want[1]))
            return builder.equal(ms_of(builder, x), builder.number(want))
        if isinstance(want, bool):
            return builder.equal(x, self.i1(want))
        if isinstance(want, (int, float)):
            return builder.equal(x, builder.number(want))
        if isinstance(want, (str, bytes)):
            return bytes_same(builder, self.k.lower_use, x, want)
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


def _arg(builder, k, steps, out, times, bind, what, t, value):
    """The argument `value` (a spec value) of the spec type `t`: the staged expression, its lets onto `out`; a time's
    `(bind, ms, what)` onto `times` (bound by `_with_times` around the statements using it, `what` naming it in a
    failure)."""
    prim = _prim(t)
    mods = t[1:]
    v = builder.use

    def scalar(x):
        if prim in TEXT_PRIMS:
            return steps.io.text_buffer(steps.text(x))
        if prim in TIME_PRIMS:
            times.append((bind, x, what))
            return v(bind)
        if prim == "bool":
            return steps.i1(x)
        return k.number(x, PRIM_TYPES[prim])

    def mk_type(kind, elem):
        return builder.lower(builder.field(v(kind + "_" + _elem_key(prim)), elem))

    if mods == ():
        if prim not in TEXT_PRIMS:
            return scalar(value)
        out.append(builder.let(bind, scalar(value)))
    elif mods == ("opt",):
        made = (
            builder.call(mk_type("o", "none"), builder.tuple())
            if value is None
            else builder.call(mk_type("o", "some"), scalar(value))
        )
        out.append(builder.let(bind, made))
    elif mods == ("arr",):
        out.append(builder.let(bind, builder.call(mk_type("v", "new"), builder.tuple())))
        out += [builder.call(builder.field(v(bind), "push"), scalar(x)) for x in value]
    else:
        raise ValueError(t)
    return v(bind)


def _row_checks(steps, si, query, types, row, x, guard):
    """The checks of the row value `x` against the spec row `row` (`{output: value}`, or the value of a one-output
    query; for `partial` `{output: ("eq", value) | ("after", ms)}`), `types` the compared outputs' spec types by
    index."""
    builder = steps.builder
    outs = _returns(query)
    where = "step " + str(si)
    if len(outs) == 1:
        steps.output(types[0], x, row, where, guard)
        return
    names = _out_names(outs)
    for name, want in row.items():
        steps.output(types[names.index(name)], builder.field(x, name), want, where + " " + name, guard)


def _with_times(builder, k, steps, times, body):
    """The statements `body()` pushes, each time parameter of `times` (`_arg`'s `(bind, ms, what)`) bound around them
    (`with_timestamp`, nested in order; a failed conversion fails the case and skips them)."""
    if not times:
        body()
        return
    bind, ms, what = times[0]
    inner = steps.nested(lambda: _with_times(builder, k, steps, times[1:], body))
    failed = steps.failed(what + " outside jiff's timestamp range")
    steps.st(with_timestamp(builder, k, ms, bind, inner, failed))


def _query_step(builder, k, steps, si, step):
    """The statements of the query step `si`."""
    _, _, query, params, expect = step
    pre = []
    times = []
    args = [
        _arg(builder, k, steps, pre, times, "a_%d_%d" % (si, j), "step %d parameter %d" % (si, j), t, value)
        for j, (_, t, value) in enumerate(params)
    ]
    steps.st(*pre)
    _with_times(builder, k, steps, times, lambda: _query_run(builder, k, steps, si, query, args, expect))


def _query_run(builder, k, steps, si, query, args, expect):
    """The statements running the query step `si` on the arguments `args` and checking its result by `expect`."""
    v = builder.use
    call = builder.call(
        builder.lower(builder.field(v("qs"), "s" + str(si), "call")),
        builder.tuple(v("connection"), *args) if args else v("connection"),
    )
    res = query[-1]
    where = "step " + str(si)
    r = "r_" + str(si)
    kind = expect[0]
    if kind == "fail":
        stmt = call if res == "none" else builder.let(r, call)
        steps.st(
            builder.module_builder.try_catch_finally(
                builder.sequence(stmt, steps.failed(where + " succeeded"), builder.sequence()),
                ("__e", builder.lower(builder.field(v("rt"), "error")), builder.sequence()),
                None,
            )
        )
        return
    if res == "none":
        if expect != ("ok",):
            raise ValueError(expect)
        steps.st(call)
        return
    steps.st(builder.let(r, call))
    x = v(r)
    # the compared outputs' spec types (nothing is compared by `ok`, `len`, `some` and a maybe_one without row)
    types = _types(query, expect) if kind in CHECKED else None

    def plain(s):
        return s

    def at(i):
        return builder.call(builder.field(x, "at"), k.number(i, "type_usize"))

    def rows_of(n):
        """The many result's row count checked to be `n`: the guard of the row checks."""
        ok = "ok_" + str(si)
        steps.st(
            builder.let(ok, builder.equal(builder.field(x, "len"), builder.number(n))),
            steps.check(v(ok), where + " " + str(n) + " rows"),
        )
        return lambda s: k.if_(v(ok), s)

    if kind == "ok":
        return
    if kind == "len":
        steps.st(
            steps.check(
                builder.equal(builder.field(x, "len"), builder.number(expect[1])),
                where + " " + str(expect[1]) + " rows",
            )
        )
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

            incr = builder.module_builder.set(v(c), k.add(v(c), builder.number(1)))
            steps.st(
                builder.let(c, k.number(0, "type_i32")),
                guard(builder.sequence(*[k.if_(matches(at(i)), incr) for i in range(len(expect[1]))])),
                steps.check(builder.equal(v(c), builder.number(count)), what),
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
        arms = [
            ("some", builder.sequence(checks, builder.sequence())),
            ("none", builder.sequence(steps.failed(where + " a row"), builder.sequence())),
        ]
        steps.st(builder.match_of(x, "__row", None, *arms))
    elif res == "many":
        guard = rows_of(len(rows))
        for i, row in enumerate(rows):
            _row_checks(steps, si, query, types, row, at(i), guard)
    else:
        raise ValueError(res)


def module(builder, case_name):
    (case,) = [c_ for c_ in spec.CASES if c_["name"] == case_name]
    name = case["name"]
    k = Kit(builder)
    v = builder.use
    top = []
    k.bind(top)
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, k, top)
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    top.append(builder.let("jiff", builder.import_local("jiff", "jiff_llvm.atz")))
    for n, text in [("s_path", "sock/.s.PGSQL.5432"), ("s_user", "at"), ("s_db", "postgres"), ("s_empty", "")]:
        k.text(top, n, text)
    k.global_zeroed(top, "fails", "type_i32")
    client_test.postgres_let(builder, top, client_uv.FILE)
    queries = _queries(case)
    top.append(
        builder.let("mk", builder.lower(mk_block(builder, CaseDb(builder), case["versions"], [q[:3] for q in queries])))
    )
    top.append(builder.let("gopu", builder.import_local("gopu", pg_uv.FILE)))
    top.append(builder.let("rt", builder.call(builder.field(v("gopu"), "dynamic"), v("pg"))))
    # the macro's parameter order (the order of the query function's arguments)
    params = {n: [] if si is None else case["steps"][si][3] for n, _, _, si in queries}
    qs = builder.record(
        *[
            entry(
                n,
                builder.record(
                    entry("query", builder.field(v("mk"), "q_" + n)),
                    entry("order", builder.tuple(*[builder.string(pn) for pn, _, _ in params[n]])),
                ),
            )
            for n, _, _, _ in queries
        ]
    )
    top.append(
        builder.let(
            "qs",
            builder.call(
                builder.field(v("gopu"), "queries"), builder.record(entry("rt", v("rt")), entry("queries", qs))
            ),
        )
    )
    # the compared outputs' types asserted against the build
    for n, _, query, si in queries:
        expect = None if si is None else case["steps"][si][4]
        types = _types(query, expect) if expect is not None and expect[0] in CHECKED else None
        if types is not None:
            top += _type_checks(builder, name, si, n, _out_names(_returns(query)), types)
    top.append(
        builder.let("version", builder.call(builder.field(v("gopu"), "versions"), builder.field(v("mk"), "mig")))
    )
    # the types the parameters are made of
    for key, elem in [("i32", v("type_i32")), ("i64", v("type_i64")), ("buf", builder.field(v("pg"), "buf"))]:
        top.append(builder.let("o_" + key, builder.call(builder.field(v("option"), "type"), elem)))
        top.append(builder.let("v_" + key, builder.call(builder.field(v("vec"), "type"), elem)))
    # the migration callback: the app's coroutine over the version and the transaction's connection, an arm per
    # version awaiting its callback queries
    callbacks = {}
    for n, qv, _, si in queries:
        if si is None:
            callbacks.setdefault(qv, []).append(n)
    callback_t = builder.field(v("gopu"), "callback_t")
    if callbacks:
        top.append(
            builder.let(
                "cb_fn_t",
                builder.call(
                    k.llvm("fn_throws"),
                    builder.record(
                        entry("parameters", builder.tuple(v("version"), builder.field(v("pg"), "conn_mut"))),
                        entry("ret", v("type_void")),
                        entry("throws", builder.field(v("rt"), "error")),
                    ),
                ),
            )
        )
        arms = [
            (
                "v" + str(number),
                builder.sequence(
                    *[
                        builder.call(builder.lower(builder.field(v("qs"), n, "call")), v("connection"))
                        for n in callbacks.get(number, [])
                    ]
                ),
            )
            for number, _ in case["versions"]
        ]
        tasks.coroutine(
            builder, k, top, "cb", ["v", "conn"], "cb_fn_t", builder.match_of(v("v"), "__u", None, *arms), spawned=False
        )
        callback = builder.call_method(callback_t, "some", v("cb"))
    else:
        callback = builder.call_method(callback_t, "none", builder.tuple())
    top.append(
        builder.let(
            "mig",
            builder.call(
                builder.field(v("gopu"), "migration"),
                builder.record(
                    entry("rt", v("rt")),
                    entry("migration", builder.field(v("mk"), "mig")),
                    entry("version", v("version")),
                    entry("callback", callback),
                ),
            ),
        )
    )
    io = tasks.Io(builder, k)
    steps = _Steps(builder, k, io, top, name)
    for si, step in enumerate(case["steps"]):
        if step[0] == "migrate":
            steps.st(builder.call(builder.lower(builder.field(v("mig"), "migrate", "call")), v("connection")))
        elif step[0] == "sql":
            t = "t_" + str(si)
            steps.st(
                builder.let(t, io.text_buffer(steps.text(step[1]))),
                builder.module_builder.try_catch_finally(
                    builder.sequence(
                        builder.let(
                            "__q",
                            builder.call(
                                builder.lower(builder.field(v("pg"), "query", "call")),
                                builder.tuple(v("connection"), v(t)),
                            ),
                        ),
                        builder.sequence(),
                    ),
                    ("__e", builder.lower(builder.field(v("pg"), "error")), steps.failed("step " + str(si) + " threw")),
                    None,
                ),
            )
        else:
            _query_step(builder, k, steps, si, step)
    top.append(
        builder.let(
            "steps_fn_t",
            builder.call(
                k.llvm("fn_throws"),
                builder.record(
                    entry("parameters", builder.tuple(builder.field(v("pg"), "conn_mut"))),
                    entry("ret", v("type_void")),
                    entry("throws", builder.field(v("rt"), "error")),
                ),
            ),
        )
    )
    tasks.coroutine(builder, k, top, "steps", ["conn"], "steps_fn_t", builder.sequence(*steps.stmts), spawned=False)
    top.append(builder.let("t_loop", builder.field(builder.use("ex"), "loop")))
    top.append(builder.let("checks_fn_t", k.function_type(["t_loop"], "type_void")))
    top.append(builder.let("main_fn_t", k.function_type([], "type_i32")))
    connect = builder.call(
        builder.lower(builder.field(v("pg"), "connect", "call")),
        builder.tuple(v("l"), v("t_path"), v("t_user"), v("t_db"), v("t_pw")),
    )
    checks = builder.module_builder.try_catch_finally(
        builder.sequence(
            builder.let("t_path", io.text_buffer("string_path")),
            builder.let("t_user", io.text_buffer("s_user")),
            builder.let("t_db", io.text_buffer("s_db")),
            builder.let("t_pw", io.text_buffer("s_empty")),
            builder.let("connection", connect),
            builder.module_builder.try_catch_finally(
                builder.sequence(
                    builder.call(builder.lower(builder.field(v("steps"), "call")), v("connection")), builder.sequence()
                ),
                ("__e", builder.lower(builder.field(v("rt"), "error")), steps.threw(v("__e"))),
                None,
            ),
            builder.call(builder.lower(builder.field(v("pg"), "close", "call")), v("connection")),
            builder.sequence(),
        ),
        ("__e", builder.lower(builder.field(v("pg"), "error")), steps.failed("connect")),
        None,
    )
    tasks.coroutine(builder, k, top, "checks", ["l"], "checks_fn_t", checks)
    body = tasks.main_body(
        builder,
        k,
        k.set(k.at(k.global_pointer("fails")), k.number(0, "type_i32")),
        builder.let("g", io.executor_call("group", k.number(1, "type_i32"))),
        builder.let("l0", io.executor_call("loop_at", v("g"), k.number(0, "type_i32"))),
        tasks.spawn(builder, k, "checks", v("l0"), io.executor_call("loop_clone", v("l0"))),
        builder.let("left", io.executor_call("run", v("g"))),
        builder.module_builder.return_to("main", k.add(builder.use("left"), k.at(k.global_pointer("fails")))),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("mod", builder.use("ll")),
                    entry("parameters", builder.tuple()),
                    entry("ty", builder.use("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
