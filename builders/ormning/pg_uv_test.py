"""good_ormning_pg_uv_test.atz: good_ormning_pg_uv.atz against a server (tests/ormning/good_ormning_pg_uv_test.att,
over tests/postgres/postgres_test.sh's temporary cluster). The versions, the migration and the queries are built with
good_ormning_pg.atz one stage up (`mk`, their results constants at the top level: `queries` takes them with each
query's parameter names as its argument order, `versions` and `migration` the migration); the checks run as a
coroutine on the executor: the migration (fresh, with the app's callback coroutine inserting a row at version 1, then
again on the migrated database), `get_schema_version`
before and after, a round trip of every codec base with a parameter type (plain, opt with and without a value, arr; the
time one a jiff `timestamp` of jiff_llvm.atz's `timestamp_from_millisecond` (pg_db_test.with_timestamp), compared
by `timestamp_as_millisecond`), a record row, every res count (`one` with no row and with two rows failing) and decode
errors (a u32 column holding -1: `range`; a fixed offset time literal, text to postgres: `oid`). The app exits with its
number of failed checks."""

from ..source_builder import entry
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
    # a fixed offset time (no parameter type: good_ormning_pg.atz's `types` has none), a literal: text to postgres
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

    def __init__(self, builder, k, io):
        self.builder = builder
        self.k = k
        self.h = client_uv_test.Awaiting(builder, k, io)

    def check(self, cond):
        return self.h.check(cond)

    def guarded(self, err, *stmts):
        """`stmts`, a check failing when they throw `err` (a (binding, member) pair: the error type)."""
        builder = self.builder
        return builder.module_builder.try_catch_finally(
            builder.sequence(*stmts, builder.sequence()),
            (
                "__e",
                builder.lower(builder.field(builder.use(err[0]), err[1])),
                builder.sequence(self.check(builder.boolean(False)), builder.sequence()),
            ),
            None,
        )

    def throws(self, *stmts):
        """`stmts` must throw the runtime's error."""
        builder = self.builder
        fail = self.check(builder.boolean(False))
        return builder.module_builder.try_catch_finally(
            builder.sequence(*stmts, fail, builder.sequence()),
            ("__e", builder.lower(builder.field(builder.use("rt"), "error")), builder.sequence()),
            None,
        )

    def q(self, name, *args):
        """The query coroutine `name` awaited on the connection."""
        builder = self.builder
        return builder.call(
            builder.lower(builder.field(builder.use("qs"), name, "call")),
            builder.tuple(builder.use("connection"), *args) if args else builder.use("connection"),
        )

    def same(self, x, data):
        return bytes_same(self.builder, self.k.lower_use, x, data)

    def some_is(self, x, cond):
        """Whether the option `x` holds a value `__p` with `cond(__p)`."""
        builder = self.builder
        no = builder.module_builder.as_(builder.boolean(False), self.k.lower_use("type_i1"))
        return builder.match_of(x, "__p", None, ("some", cond(builder.use("__p"))), ("none", no))

    def is_none(self, x):
        builder = self.builder
        i1 = lambda b: builder.module_builder.as_(builder.boolean(b), self.k.lower_use("type_i1"))  # noqa: E731
        return builder.match_of(x, "__p", None, ("some", i1(False)), ("none", i1(True)))


def _inner(builder, k, io, ch):
    """The checks on the connection `conn` (the runtime's errors caught outside)."""
    v = builder.use
    lo = k.lower_use
    eq = k.equal

    def text(name, bind):
        return builder.let(bind, io.text_buffer(name))

    def mk_type(lib, elem):
        return builder.lower(builder.field(v(lib), elem))

    def schema_version(bind):
        return builder.let(
            bind, builder.call(builder.lower(builder.field(v("mig"), "get_schema_version", "call")), v("connection"))
        )

    def migrate():
        return builder.call(builder.lower(builder.field(v("mig"), "migrate", "call")), v("connection"))

    def count_k(bind, n):
        """The rows with `k` = n (`get_many`) as `bind`, checked to be exactly one."""
        one = eq(builder.field(v(bind), "len"), k.number(1, "type_usize"))
        return [builder.let(bind, ch.q("get_many", k.number(n, "type_i32"))), ch.check(one)]

    def round_trip(name, arg, cond):
        return [builder.let("r_" + name, ch.q(name, arg)), ch.check(cond(v("r_" + name)))]

    true = builder.module_builder.as_(builder.boolean(True), lo("type_i1"))
    raw = builder.tuple(v("connection"), v("t_upd"))
    vec_at = lambda x, i: builder.call(builder.field(x, "at"), k.number(i, "type_usize"))  # noqa: E731
    return builder.sequence(
        # the migration: fresh (version 1's callback inserts k = 100), then on the migrated database
        schema_version("sv0"),
        ch.check(ch.is_none(v("sv0"))),
        migrate(),
        schema_version("sv1"),
        ch.check(ch.some_is(v("sv1"), lambda x: eq(x, k.number(1, "type_i64")))),
        *count_k("cb0", 100),
        migrate(),
        *count_k("cb1", 100),
        # a round trip of every codec base
        *round_trip("e_i16", k.number(-12345, "t_i16"), lambda r: eq(r, k.number(-12345, "t_i16"))),
        *round_trip("e_i32", k.number(-2000000000, "type_i32"), lambda r: eq(r, k.number(-2000000000, "type_i32"))),
        *round_trip(
            "e_i64", k.number(-9000000000000, "type_i64"), lambda r: eq(r, k.number(-9000000000000, "type_i64"))
        ),
        *round_trip("e_u32", k.number(4000000000, "type_u32"), lambda r: eq(r, k.number(4000000000, "type_u32"))),
        *round_trip("e_f32", k.number(1.5, "type_f32"), lambda r: eq(r, k.number(1.5, "type_f32"))),
        *round_trip("e_f64", k.number(-2.25, "type_f64"), lambda r: eq(r, k.number(-2.25, "type_f64"))),
        *round_trip("e_bool", true, lambda r: eq(r, true)),
        text("s_hello", "t_hello"),
        *round_trip("e_str", v("t_hello"), lambda r: ch.same(r, "hello")),
        text("s_bytes", "t_bytes"),
        *round_trip("e_bytes", v("t_bytes"), lambda r: ch.same(r, "\x01\x02\x7f")),
        pg_db_test.with_timestamp(
            builder,
            k,
            TIME_MS,
            "t_time",
            builder.sequence(
                *round_trip(
                    "e_time", v("t_time"), lambda r: eq(pg_db_test.ms_of(builder, r), k.number(TIME_MS, "type_i64"))
                )
            ),
            ch.check(builder.boolean(False)),
        ),
        *round_trip(
            "e_opt_i32",
            builder.call(mk_type("o_i32", "some"), k.number(7, "type_i32")),
            lambda r: ch.some_is(r, lambda x: eq(x, k.number(7, "type_i32"))),
        ),
        builder.let("r_opt_i32_none", ch.q("e_opt_i32", builder.call(mk_type("o_i32", "none"), builder.tuple()))),
        ch.check(ch.is_none(v("r_opt_i32_none"))),
        builder.let("o_hello", builder.call(mk_type("o_buf", "some"), io.text_buffer("s_hello"))),
        *round_trip("e_opt_str", v("o_hello"), lambda r: ch.some_is(r, lambda x: ch.same(x, "hello"))),
        builder.let("o_nothing", builder.call(mk_type("o_buf", "none"), builder.tuple())),
        builder.let("r_opt_str_none", ch.q("e_opt_str", v("o_nothing"))),
        ch.check(ch.is_none(v("r_opt_str_none"))),
        builder.let("a_i32", builder.call(mk_type("v_i32", "new"), builder.tuple())),
        *[builder.call(builder.field(v("a_i32"), "push"), k.number(x_, "type_i32")) for x_ in [3, -4, 5]],
        builder.let("r_arr_i32", ch.q("e_arr_i32", v("a_i32"))),
        ch.check(eq(builder.field(v("r_arr_i32"), "len"), k.number(3, "type_usize"))),
        *[ch.check(eq(vec_at(v("r_arr_i32"), i), k.number(x_, "type_i32"))) for i, x_ in enumerate([3, -4, 5])],
        builder.let("a_str", builder.call(mk_type("v_buf", "new"), builder.tuple())),
        *[builder.call(builder.field(v("a_str"), "push"), io.text_buffer(t_)) for t_ in ["s_a", "s_bc"]],
        builder.let("r_arr_str", ch.q("e_arr_str", v("a_str"))),
        ch.check(eq(builder.field(v("r_arr_str"), "len"), k.number(2, "type_usize"))),
        ch.check(ch.same(vec_at(v("r_arr_str"), 0), "a")),
        ch.check(ch.same(vec_at(v("r_arr_str"), 1), "bc")),
        # a record row
        text("s_bee", "t_bee"),
        builder.let("r_rec", ch.q("e_rec", k.number(5, "type_i32"), v("t_bee"))),
        ch.check(eq(builder.field(v("r_rec"), "x"), k.number(5, "type_i32"))),
        ch.check(ch.same(builder.field(v("r_rec"), "y"), "bee")),
        # the res counts over the table
        text("s_one", "t_one"),
        text("s_two", "t_two"),
        ch.q("ins", k.number(1, "type_i32"), k.number(10, "type_u32"), v("t_one")),
        ch.q("ins", k.number(2, "type_i32"), k.number(20, "type_u32"), v("t_two")),
        ch.q("ins", k.number(2, "type_i32"), k.number(21, "type_u32"), v("t_two")),
        ch.check(eq(ch.q("get_one", k.number(1, "type_i32")), k.number(1, "type_i32"))),
        ch.throws(builder.let("r_one0", ch.q("get_one", k.number(3, "type_i32")))),
        ch.throws(builder.let("r_one2", ch.q("get_one", k.number(2, "type_i32")))),
        builder.let("r_opt1", ch.q("get_opt", k.number(1, "type_i32"))),
        ch.check(ch.some_is(v("r_opt1"), lambda x: ch.same(x, "one"))),
        builder.let("r_opt3", ch.q("get_opt", k.number(3, "type_i32"))),
        ch.check(ch.is_none(v("r_opt3"))),
        builder.let("r_many2", ch.q("get_many", k.number(2, "type_i32"))),
        ch.check(eq(builder.field(v("r_many2"), "len"), k.number(2, "type_usize"))),
        builder.let("r_many3", ch.q("get_many", k.number(3, "type_i32"))),
        ch.check(eq(builder.field(v("r_many3"), "len"), k.number(0, "type_usize"))),
        ch.check(eq(ch.q("get_u", k.number(1, "type_i32")), k.number(10, "type_u32"))),
        # a decode error: a u32 column holding -1
        ch.q("ins", k.number(9, "type_i32"), k.number(5, "type_u32"), v("t_one")),
        text("s_upd", "t_upd"),
        ch.guarded(
            ("pg", "error"),
            builder.let("r_upd", builder.call(builder.lower(builder.field(v("pg"), "query", "call")), raw)),
        ),
        ch.throws(builder.let("r_u9", ch.q("get_u", k.number(9, "type_i32")))),
        # a decode error: a fixed offset time literal, which postgres types as text (oid 25)
        ch.throws(builder.let("r_fixed", ch.q("e_fixed"))),
    )


def module(builder):
    k = Kit(builder)
    v = builder.use
    top = []
    k.bind(top)
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, k, top)
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    top.append(builder.let("jiff", builder.import_local("jiff", "jiff_llvm.atz")))
    for name, text in [("s_path", "sock/.s.PGSQL.5432"), ("s_user", "at"), ("s_db", "postgres"), ("s_empty", "")]:
        k.text(top, name, text)
    for name, text in TEXTS:
        k.text(top, name, text)
    k.text(top, "s_fail", "fail %d\n")
    k.global_zeroed(top, "fails", "type_i32")
    client_test.postgres_let(builder, top, client_uv.FILE)
    # the versions, then every query built against the last one, and the migration
    queries = [(n, 1, spec) for n, spec, _ in QUERIES]
    top.append(
        builder.let("mk", builder.lower(pg_db_test.mk_block(builder, Case(builder), [(0, V0), (1, V1)], queries)))
    )
    top.append(builder.let("gopu", builder.import_local("gopu", pg_uv.FILE)))
    top.append(builder.let("rt", builder.call(builder.field(v("gopu"), "dynamic"), v("pg"))))
    qs = [
        entry(
            n,
            builder.record(
                entry("query", builder.field(v("mk"), "q_" + n)),
                entry("order", builder.tuple(*[builder.string(a) for a in args])),
            ),
        )
        for n, _, args in QUERIES
    ]
    top.append(
        builder.let(
            "qs",
            builder.call(
                builder.field(v("gopu"), "queries"),
                builder.record(entry("rt", v("rt")), entry("queries", builder.record(*qs))),
            ),
        )
    )
    top.append(
        builder.let("version", builder.call(builder.field(v("gopu"), "versions"), builder.field(v("mk"), "mig")))
    )
    # the types the checks make values of
    for name, elem in [("i32", v("type_i32")), ("buf", builder.field(v("pg"), "buf"))]:
        top.append(builder.let("o_" + name, builder.call(builder.field(v("option"), "type"), elem)))
        top.append(builder.let("v_" + name, builder.call(builder.field(v("vec"), "type"), elem)))
    io = tasks.Io(builder, k)
    ch = _Checks(builder, k, io)
    # the migration callback: the app's coroutine over the version and the transaction's connection; version 1 runs
    # `cb_ins` on it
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
    cb_ins = builder.call(builder.lower(builder.field(v("qs"), "cb_ins", "call")), v("c"))
    tasks.coroutine(
        builder,
        k,
        top,
        "cb",
        ["v", "c"],
        "cb_fn_t",
        builder.match_of(v("v"), "__u", None, ("v0", builder.sequence()), ("v1", cb_ins)),
        spawned=False,
    )
    callback = builder.call_method(builder.field(v("gopu"), "callback_t"), "some", v("cb"))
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
    top.append(builder.let("t_loop", builder.field(builder.use("ex"), "loop")))
    top.append(builder.let("checks_fn_t", k.function_type(["t_loop"], "type_void")))
    top.append(builder.let("main_fn_t", k.function_type([], "type_i32")))
    checks = ch.guarded(
        ("pg", "error"),
        builder.let("t_path", io.text_buffer("string_path")),
        builder.let("t_user", io.text_buffer("s_user")),
        builder.let("t_db", io.text_buffer("s_db")),
        builder.let("t_pw", io.text_buffer("s_empty")),
        builder.let(
            "connection",
            builder.call(
                builder.lower(builder.field(v("pg"), "connect", "call")),
                builder.tuple(v("l"), v("t_path"), v("t_user"), v("t_db"), v("t_pw")),
            ),
        ),
        ch.guarded(("rt", "error"), _inner(builder, k, io, ch)),
        builder.call(builder.lower(builder.field(v("pg"), "close", "call")), v("connection")),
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
