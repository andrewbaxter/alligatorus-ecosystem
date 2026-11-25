"""good-ormning-pg-uv-test.atz: good-ormning-pg-uv.atz against a server (tests/ormning/good-ormning-pg-uv-test.att,
over tests/postgres/postgres-test.sh's temporary cluster). The versions, the migration and the queries are built with
good-ormning-pg.atz one stage up (`mk`, their results constants at the top level: `queries` takes them with each
query's parameter names as its argument order, `versions` and `migration` the migration); the checks run as a
coroutine on the executor: the migration (fresh, with the app's callback coroutine inserting a row at version 1, then
again on the migrated database), `get_schema_version`
before and after, a round trip of every codec base with a parameter type (plain, opt with and without a value, arr; the
time one a jiff `timestamp` of jiff-llvm.atz's `timestamp_from_millisecond` (pg_db_test.with_timestamp), compared
by `timestamp_as_millisecond`), a record row, every res count (`one` with no row and with two rows failing) and decode
errors (a u32 column holding -1: `range`; a fixed offset time literal, text to postgres: `oid`). The app exits with its
number of failed checks."""

from ..eco_mb import p
from ..llvm.app import bytes_same
from ..llvm.kit import Kit
from ..postgres import client_test, client_uv, client_uv_test
from ..root_mode import APP, platform_let, root_mode_finish
from ..uv import tasks
from . import pg_db_test, pg_uv
from . import pg_db_spec as ds
from .pg_test import Case

V0 = [("table", "t"), ("field", "t", "k", ("i32",)), ("field", "t", "u", ("u32",))]
V1 = V0 + [("field", "t", "s", ("str", ("fill", ("str", ""))))]
K_IS = ds.eq(ds.f("t", "k"), ds.p("k", "i32"))


def _echo(*types):
    """`select $1 as "x"` (`$2 as "y"`, ...) of parameters of the types (`(prim, mods...)`)."""
    outs = [ds.nm(n, ("param", "p_" + n, t_)) for n, t_ in zip(["x", "y"], types)]
    return ("select", ("empty",), {"returns": outs}, "one")


# echo queries: (name, param type); the checks below pass and compare their values (the parameter is `p_x`)
ECHO = [
    ("e_i16", ("i16",)),
    ("e_i32", ("i32",)),
    ("e_i64", ("i64",)),
    ("e_u32", ("u32",)),
    ("e_f32", ("f32",)),
    ("e_f64", ("f64",)),
    ("e_bool", ("bool",)),
    ("e_str", ("str",)),
    ("e_bytes", ("bytes",)),
    ("e_time", ("utctime_ms",)),
    ("e_opt_i32", ("i32", "opt")),
    ("e_opt_str", ("str", "opt")),
    ("e_arr_i32", ("i32", "arr")),
    ("e_arr_str", ("str", "arr")),
]
# the queries: (name, spec, the parameter names in the order the checks pass them)
QUERIES = [
    *[(n, _echo(t_), ["p_x"]) for n, t_ in ECHO],
    ("e_rec", _echo(("i32",), ("str",)), ["p_x", "p_y"]),
    # a fixed offset time (no parameter type: good-ormning-pg.atz's `types` has none), a literal: text to postgres
    ("e_fixed", ("select", ("empty",), {"returns": [ds.nm("x", ("fixed", 1700000000123, 120))]}, "one"), []),
    (
        "ins",
        ds.insert("t", [("k", ds.p("k", "i32")), ("u", ds.p("u", "u32")), ("s", ds.p("s", "str"))]),
        ["k", "u", "s"],
    ),
    ("get_one", ds.get("one", "t", "k", where=K_IS), ["k"]),
    ("get_opt", ds.get("maybe_one", "t", "s", where=K_IS), ["k"]),
    ("get_many", ds.get("many", "t", "k", where=K_IS), ["k"]),
    ("get_u", ds.get("one", "t", "u", where=K_IS), ["k"]),
    ("cb_ins", ds.insert("t", [("k", ("i32", 100)), ("u", ("u32", 1)), ("s", ("str", "cb"))]), []),
]
TEXTS = [
    ("s_hello", "hello"),
    ("s_bytes", "\x01\x02\x7f"),
    ("s_a", "a"),
    ("s_bc", "bc"),
    ("s_bee", "bee"),
    ("s_one", "one"),
    ("s_two", "two"),
    ("s_upd", "update t set u = -1 where k = 9"),
]
TIME_MS = 1700000000123


class _Checks:
    """The staged checks, numbered in order (`fail N` names the failed one)."""

    def __init__(self, e, k, io):
        self.e = e
        self.k = k
        self.h = client_uv_test.Awaiting(e, k, io)

    def check(self, cond):
        return self.h.check(cond)

    def guarded(self, err, *stmts):
        """`stmts`, a check failing when they throw `err` (a (binding, member) pair: the error type)."""
        e = self.e
        return e.mb.try_catch_finally(
            e.seq(*stmts, e.seq()),
            ("__e", e.lower(e.fld(e.v(err[0]), err[1])), e.seq(self.check(e.b(False)), e.seq())),
            None,
        )

    def throws(self, *stmts):
        """`stmts` must throw the runtime's error."""
        e = self.e
        fail = self.check(e.b(False))
        return e.mb.try_catch_finally(
            e.seq(*stmts, fail, e.seq()), ("__e", e.lower(e.fld(e.v("rt"), "error")), e.seq()), None
        )

    def q(self, name, *args):
        """The query coroutine `name` awaited on the connection."""
        e = self.e
        return e.call(e.lower(e.fld(e.v("qs"), name, "call")), e.tup(e.v("conn"), *args) if args else e.v("conn"))

    def same(self, x, data):
        return bytes_same(self.e, self.k.lo, x, data)

    def some_is(self, x, cond):
        """Whether the option `x` holds a value `__p` with `cond(__p)`."""
        e = self.e
        no = e.mb.as_(e.b(False), self.k.lo("t_i1"))
        return e.match_of(x, "__p", None, ("some", cond(e.v("__p"))), ("none", no))

    def is_none(self, x):
        e = self.e
        i1 = lambda b: e.mb.as_(e.b(b), self.k.lo("t_i1"))  # noqa: E731
        return e.match_of(x, "__p", None, ("some", i1(False)), ("none", i1(True)))


def _inner(e, k, io, ch):
    """The checks on the connection `conn` (the runtime's errors caught outside)."""
    v = e.v
    lo = k.lo
    eq = k.eq

    def text(name, bind):
        return e.let(bind, io.text_buf(name))

    def mk_type(lib, elem):
        return e.lower(e.fld(v(lib), elem))

    def schema_version(bind):
        return e.let(bind, e.call(e.lower(e.fld(v("mig"), "get_schema_version", "call")), v("conn")))

    def migrate():
        return e.call(e.lower(e.fld(v("mig"), "migrate", "call")), v("conn"))

    def count_k(bind, n):
        """The rows with `k` = n (`get_many`) as `bind`, checked to be exactly one."""
        one = eq(e.fld(v(bind), "len"), k.num(1, "t_usize"))
        return [e.let(bind, ch.q("get_many", k.num(n, "t_i32"))), ch.check(one)]

    def round_trip(name, arg, cond):
        return [e.let("r_" + name, ch.q(name, arg)), ch.check(cond(v("r_" + name)))]

    true = e.mb.as_(e.b(True), lo("t_i1"))
    raw = e.tup(v("conn"), v("t_upd"))
    vec_at = lambda x, i: e.call(e.fld(x, "at"), k.num(i, "t_usize"))  # noqa: E731
    return e.seq(
        # the migration: fresh (version 1's callback inserts k = 100), then on the migrated database
        schema_version("sv0"),
        ch.check(ch.is_none(v("sv0"))),
        migrate(),
        schema_version("sv1"),
        ch.check(ch.some_is(v("sv1"), lambda x: eq(x, k.num(1, "t_i64")))),
        *count_k("cb0", 100),
        migrate(),
        *count_k("cb1", 100),
        # a round trip of every codec base
        *round_trip("e_i16", k.num(-12345, "t_i16"), lambda r: eq(r, k.num(-12345, "t_i16"))),
        *round_trip("e_i32", k.num(-2000000000, "t_i32"), lambda r: eq(r, k.num(-2000000000, "t_i32"))),
        *round_trip("e_i64", k.num(-9000000000000, "t_i64"), lambda r: eq(r, k.num(-9000000000000, "t_i64"))),
        *round_trip("e_u32", k.num(4000000000, "t_u32"), lambda r: eq(r, k.num(4000000000, "t_u32"))),
        *round_trip("e_f32", k.num(1.5, "t_f32"), lambda r: eq(r, k.num(1.5, "t_f32"))),
        *round_trip("e_f64", k.num(-2.25, "t_f64"), lambda r: eq(r, k.num(-2.25, "t_f64"))),
        *round_trip("e_bool", true, lambda r: eq(r, true)),
        text("s_hello", "t_hello"),
        *round_trip("e_str", v("t_hello"), lambda r: ch.same(r, "hello")),
        text("s_bytes", "t_bytes"),
        *round_trip("e_bytes", v("t_bytes"), lambda r: ch.same(r, "\x01\x02\x7f")),
        pg_db_test.with_timestamp(
            e,
            k,
            TIME_MS,
            "t_time",
            e.seq(*round_trip("e_time", v("t_time"), lambda r: eq(pg_db_test.ms_of(e, r), k.num(TIME_MS, "t_i64")))),
            ch.check(e.b(False)),
        ),
        *round_trip(
            "e_opt_i32",
            e.call(mk_type("o_i32", "some"), k.num(7, "t_i32")),
            lambda r: ch.some_is(r, lambda x: eq(x, k.num(7, "t_i32"))),
        ),
        e.let("r_opt_i32_none", ch.q("e_opt_i32", e.call(mk_type("o_i32", "none"), e.tup()))),
        ch.check(ch.is_none(v("r_opt_i32_none"))),
        e.let("o_hello", e.call(mk_type("o_buf", "some"), io.text_buf("s_hello"))),
        *round_trip("e_opt_str", v("o_hello"), lambda r: ch.some_is(r, lambda x: ch.same(x, "hello"))),
        e.let("o_nothing", e.call(mk_type("o_buf", "none"), e.tup())),
        e.let("r_opt_str_none", ch.q("e_opt_str", v("o_nothing"))),
        ch.check(ch.is_none(v("r_opt_str_none"))),
        e.let("a_i32", e.call(mk_type("v_i32", "new"), e.tup())),
        *[e.call(e.fld(v("a_i32"), "push"), k.num(x_, "t_i32")) for x_ in [3, -4, 5]],
        e.let("r_arr_i32", ch.q("e_arr_i32", v("a_i32"))),
        ch.check(eq(e.fld(v("r_arr_i32"), "len"), k.num(3, "t_usize"))),
        *[ch.check(eq(vec_at(v("r_arr_i32"), i), k.num(x_, "t_i32"))) for i, x_ in enumerate([3, -4, 5])],
        e.let("a_str", e.call(mk_type("v_buf", "new"), e.tup())),
        *[e.call(e.fld(v("a_str"), "push"), io.text_buf(t_)) for t_ in ["s_a", "s_bc"]],
        e.let("r_arr_str", ch.q("e_arr_str", v("a_str"))),
        ch.check(eq(e.fld(v("r_arr_str"), "len"), k.num(2, "t_usize"))),
        ch.check(ch.same(vec_at(v("r_arr_str"), 0), "a")),
        ch.check(ch.same(vec_at(v("r_arr_str"), 1), "bc")),
        # a record row
        text("s_bee", "t_bee"),
        e.let("r_rec", ch.q("e_rec", k.num(5, "t_i32"), v("t_bee"))),
        ch.check(eq(e.fld(v("r_rec"), "x"), k.num(5, "t_i32"))),
        ch.check(ch.same(e.fld(v("r_rec"), "y"), "bee")),
        # the res counts over the table
        text("s_one", "t_one"),
        text("s_two", "t_two"),
        ch.q("ins", k.num(1, "t_i32"), k.num(10, "t_u32"), v("t_one")),
        ch.q("ins", k.num(2, "t_i32"), k.num(20, "t_u32"), v("t_two")),
        ch.q("ins", k.num(2, "t_i32"), k.num(21, "t_u32"), v("t_two")),
        ch.check(eq(ch.q("get_one", k.num(1, "t_i32")), k.num(1, "t_i32"))),
        ch.throws(e.let("r_one0", ch.q("get_one", k.num(3, "t_i32")))),
        ch.throws(e.let("r_one2", ch.q("get_one", k.num(2, "t_i32")))),
        e.let("r_opt1", ch.q("get_opt", k.num(1, "t_i32"))),
        ch.check(ch.some_is(v("r_opt1"), lambda x: ch.same(x, "one"))),
        e.let("r_opt3", ch.q("get_opt", k.num(3, "t_i32"))),
        ch.check(ch.is_none(v("r_opt3"))),
        e.let("r_many2", ch.q("get_many", k.num(2, "t_i32"))),
        ch.check(eq(e.fld(v("r_many2"), "len"), k.num(2, "t_usize"))),
        e.let("r_many3", ch.q("get_many", k.num(3, "t_i32"))),
        ch.check(eq(e.fld(v("r_many3"), "len"), k.num(0, "t_usize"))),
        ch.check(eq(ch.q("get_u", k.num(1, "t_i32")), k.num(10, "t_u32"))),
        # a decode error: a u32 column holding -1
        ch.q("ins", k.num(9, "t_i32"), k.num(5, "t_u32"), v("t_one")),
        text("s_upd", "t_upd"),
        ch.guarded(("pg", "error"), e.let("r_upd", e.call(e.lower(e.fld(v("pg"), "query", "call")), raw))),
        ch.throws(e.let("r_u9", ch.q("get_u", k.num(9, "t_i32")))),
        # a decode error: a fixed offset time literal, which postgres types as text (oid 25)
        ch.throws(e.let("r_fixed", ch.q("e_fixed"))),
    )


def module(e):
    k = Kit(e)
    v = e.v
    top = []
    k.bind(top)
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    tasks.bind_libs(e, k, top)
    top.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    top.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    top.append(e.let("jiff", e.import_local("jiff", "jiff-llvm.atz")))
    for name, text in [("s_path", "sock/.s.PGSQL.5432"), ("s_user", "at"), ("s_db", "postgres"), ("s_empty", "")]:
        k.text(top, name, text)
    for name, text in TEXTS:
        k.text(top, name, text)
    k.text(top, "s_fail", "fail %d\n")
    k.global_(top, "fails", "t_i32")
    client_test.pg_let(e, top, client_uv.FILE)
    # the versions, then every query built against the last one, and the migration
    queries = [(n, 1, spec) for n, spec, _ in QUERIES]
    top.append(e.let("mk", e.lower(pg_db_test.mk_block(e, Case(e), [(0, V0), (1, V1)], queries))))
    top.append(e.let("gopu", e.import_local("gopu", pg_uv.FILE)))
    top.append(e.let("rt", e.call(e.fld(v("gopu"), "runtime"), v("pg"))))
    qs = [
        p(n, e.rec(p("query", e.fld(v("mk"), "q_" + n)), p("order", e.tup(*[e.s(a) for a in args]))))
        for n, _, args in QUERIES
    ]
    top.append(e.let("qs", e.call(e.fld(v("gopu"), "queries"), e.rec(p("rt", v("rt")), p("queries", e.rec(*qs))))))
    top.append(e.let("version", e.call(e.fld(v("gopu"), "versions"), e.fld(v("mk"), "mig"))))
    # the types the checks make values of
    for name, elem in [("i32", v("t_i32")), ("buf", e.fld(v("pg"), "buf"))]:
        top.append(e.let("o_" + name, e.call(e.fld(v("option"), "type"), elem)))
        top.append(e.let("v_" + name, e.call(e.fld(v("vec"), "type"), elem)))
    io = tasks.Io(e, k)
    ch = _Checks(e, k, io)
    # the migration callback: the app's coroutine over the version and the transaction's connection; version 1 runs
    # `cb_ins` on it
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
    cb_ins = e.call(e.lower(e.fld(v("qs"), "cb_ins", "call")), v("c"))
    tasks.coro(
        e,
        k,
        top,
        "cb",
        ["v", "c"],
        "cb_fn_t",
        e.match_of(v("v"), "__u", None, ("v0", e.seq()), ("v1", cb_ins)),
        spawned=False,
    )
    callback = e.call_m(e.fld(v("gopu"), "callback_t"), "some", v("cb"))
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
    top.append(e.let("t_loop", e.fld(e.v("ex"), "loop")))
    top.append(e.let("checks_fn_t", k.fn_t(["t_loop"], "t_void")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    checks = ch.guarded(
        ("pg", "error"),
        e.let("t_path", io.text_buf("s_path")),
        e.let("t_user", io.text_buf("s_user")),
        e.let("t_db", io.text_buf("s_db")),
        e.let("t_pw", io.text_buf("s_empty")),
        e.let(
            "conn",
            e.call(
                e.lower(e.fld(v("pg"), "connect", "call")),
                e.tup(v("l"), v("t_path"), v("t_user"), v("t_db"), v("t_pw")),
            ),
        ),
        ch.guarded(("rt", "error"), _inner(e, k, io, ch)),
        e.call(e.lower(e.fld(v("pg"), "close", "call")), v("conn")),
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
