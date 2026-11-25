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
from . import pg_db_spec as database_spec
from .pg_test import Case

VERSION_0 = [("table", "t"), ("field", "t", "k", ("i32",)), ("field", "t", "u", ("u32",))]
VERSION_1 = VERSION_0 + [("field", "t", "s", ("str", ("fill", ("str", ""))))]
KEY_EQUALS = database_spec.equals(database_spec.field_reference("t", "k"), database_spec.parameter("k", "i32"))


def _echo(*types):
    """`select $1 as "x"` (`$2 as "y"`, ...) of parameters of the types (`(prim, mods...)`)."""
    outputs = [database_spec.named(name, ("param", "p_" + name, type_)) for name, type_ in zip(["x", "y"], types)]
    return ("select", ("empty",), {"returns": outputs}, "one")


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
    *[(name, _echo(type_), ["p_x"]) for name, type_ in ECHO],
    ("e_rec", _echo(("i32",), ("str",)), ["p_x", "p_y"]),
    # a fixed offset time (no parameter type: good_ormning_pg.atz's `types` has none), a literal: text to postgres
    (
        "e_fixed",
        ("select", ("empty",), {"returns": [database_spec.named("x", ("fixed", 1700000000123, 120))]}, "one"),
        [],
    ),
    (
        "ins",
        database_spec.insert(
            "t",
            [
                ("k", database_spec.parameter("k", "i32")),
                ("u", database_spec.parameter("u", "u32")),
                ("s", database_spec.parameter("s", "str")),
            ],
        ),
        ["k", "u", "s"],
    ),
    ("get_one", database_spec.get("one", "t", "k", where=KEY_EQUALS), ["k"]),
    ("get_opt", database_spec.get("maybe_one", "t", "s", where=KEY_EQUALS), ["k"]),
    ("get_many", database_spec.get("many", "t", "k", where=KEY_EQUALS), ["k"]),
    ("get_u", database_spec.get("one", "t", "u", where=KEY_EQUALS), ["k"]),
    ("cb_ins", database_spec.insert("t", [("k", ("i32", 100)), ("u", ("u32", 1)), ("s", ("str", "cb"))]), []),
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
TIME_MILLISECONDS = 1700000000123


class _Checks:
    """The staged checks, numbered in order (`fail N` names the failed one)."""

    def __init__(self, builder, kit, io):
        self.builder = builder
        self.kit = kit
        self.harness = client_uv_test.Awaiting(builder, kit, io)

    def check(self, condition):
        return self.harness.check(condition)

    def guarded(self, error_type, *statements):
        """`stmts`, a check failing when they throw `err` (a (binding, member) pair: the error type)."""
        builder = self.builder
        return builder.module_builder.try_catch_finally(
            builder.sequence(*statements, builder.sequence()),
            (
                "__e",
                builder.lower(builder.field(builder.use(error_type[0]), error_type[1])),
                builder.sequence(self.check(builder.boolean(False)), builder.sequence()),
            ),
            None,
        )

    def throws(self, *statements):
        """`stmts` must throw the runtime's error."""
        builder = self.builder
        fail = self.check(builder.boolean(False))
        return builder.module_builder.try_catch_finally(
            builder.sequence(*statements, fail, builder.sequence()),
            ("__e", builder.lower(builder.field(builder.use("rt"), "error")), builder.sequence()),
            None,
        )

    def query(self, name, *arguments):
        """The query coroutine `name` awaited on the connection."""
        builder = self.builder
        return builder.call(
            builder.lower(builder.field(builder.use("qs"), name, "call")),
            builder.tuple(builder.use("connection"), *arguments) if arguments else builder.use("connection"),
        )

    def same(self, value, data):
        return bytes_same(self.builder, self.kit.lower_use, value, data)

    def some_is(self, option, condition):
        """Whether the option `x` holds a value `__p` with `cond(__p)`."""
        builder = self.builder
        false_value = builder.module_builder.as_(builder.boolean(False), self.kit.lower_use("type_i1"))
        return builder.match_of(option, "__p", None, ("some", condition(builder.use("__p"))), ("none", false_value))

    def is_none(self, option):
        builder = self.builder

        def i1(value):
            return builder.module_builder.as_(builder.boolean(value), self.kit.lower_use("type_i1"))

        return builder.match_of(option, "__p", None, ("some", i1(False)), ("none", i1(True)))


def _inner(builder, kit, io, checker):
    """The checks on the connection `conn` (the runtime's errors caught outside)."""
    use = builder.use
    lower_use = kit.lower_use
    equal = kit.equal

    def text(name, binding):
        return builder.let(binding, io.text_buffer(name))

    def library_member(library, element):
        return builder.lower(builder.field(use(library), element))

    def schema_version(binding):
        return builder.let(
            binding,
            builder.call(builder.lower(builder.field(use("mig"), "get_schema_version", "call")), use("connection")),
        )

    def migrate():
        return builder.call(builder.lower(builder.field(use("mig"), "migrate", "call")), use("connection"))

    def count_key(binding, key):
        """The rows with `k` = n (`get_many`) as `bind`, checked to be exactly one."""
        one = equal(builder.field(use(binding), "len"), kit.number(1, "type_usize"))
        return [builder.let(binding, checker.query("get_many", kit.number(key, "type_i32"))), checker.check(one)]

    def round_trip(name, argument, condition):
        return [builder.let("r_" + name, checker.query(name, argument)), checker.check(condition(use("r_" + name)))]

    true_value = builder.module_builder.as_(builder.boolean(True), lower_use("type_i1"))
    raw_arguments = builder.tuple(use("connection"), use("t_upd"))

    def vec_at(value, index):
        return builder.call(builder.field(value, "at"), kit.number(index, "type_usize"))

    return builder.sequence(
        # the migration: fresh (version 1's callback inserts k = 100), then on the migrated database
        schema_version("sv0"),
        checker.check(checker.is_none(use("sv0"))),
        migrate(),
        schema_version("sv1"),
        checker.check(checker.some_is(use("sv1"), lambda value: equal(value, kit.number(1, "type_i64")))),
        *count_key("cb0", 100),
        migrate(),
        *count_key("cb1", 100),
        # a round trip of every codec base
        *round_trip("e_i16", kit.number(-12345, "t_i16"), lambda result: equal(result, kit.number(-12345, "t_i16"))),
        *round_trip(
            "e_i32",
            kit.number(-2000000000, "type_i32"),
            lambda result: equal(result, kit.number(-2000000000, "type_i32")),
        ),
        *round_trip(
            "e_i64",
            kit.number(-9000000000000, "type_i64"),
            lambda result: equal(result, kit.number(-9000000000000, "type_i64")),
        ),
        *round_trip(
            "e_u32",
            kit.number(4000000000, "type_u32"),
            lambda result: equal(result, kit.number(4000000000, "type_u32")),
        ),
        *round_trip("e_f32", kit.number(1.5, "type_f32"), lambda result: equal(result, kit.number(1.5, "type_f32"))),
        *round_trip(
            "e_f64", kit.number(-2.25, "type_f64"), lambda result: equal(result, kit.number(-2.25, "type_f64"))
        ),
        *round_trip("e_bool", true_value, lambda result: equal(result, true_value)),
        text("s_hello", "t_hello"),
        *round_trip("e_str", use("t_hello"), lambda result: checker.same(result, "hello")),
        text("s_bytes", "t_bytes"),
        *round_trip("e_bytes", use("t_bytes"), lambda result: checker.same(result, "\x01\x02\x7f")),
        pg_db_test.with_timestamp(
            builder,
            kit,
            TIME_MILLISECONDS,
            "t_time",
            builder.sequence(
                *round_trip(
                    "e_time",
                    use("t_time"),
                    lambda result: equal(
                        pg_db_test.milliseconds_of(builder, result), kit.number(TIME_MILLISECONDS, "type_i64")
                    ),
                )
            ),
            checker.check(builder.boolean(False)),
        ),
        *round_trip(
            "e_opt_i32",
            builder.call(library_member("o_i32", "some"), kit.number(7, "type_i32")),
            lambda result: checker.some_is(result, lambda value: equal(value, kit.number(7, "type_i32"))),
        ),
        builder.let(
            "r_opt_i32_none", checker.query("e_opt_i32", builder.call(library_member("o_i32", "none"), builder.tuple()))
        ),
        checker.check(checker.is_none(use("r_opt_i32_none"))),
        builder.let("o_hello", builder.call(library_member("o_buf", "some"), io.text_buffer("s_hello"))),
        *round_trip(
            "e_opt_str",
            use("o_hello"),
            lambda result: checker.some_is(result, lambda value: checker.same(value, "hello")),
        ),
        builder.let("o_nothing", builder.call(library_member("o_buf", "none"), builder.tuple())),
        builder.let("r_opt_str_none", checker.query("e_opt_str", use("o_nothing"))),
        checker.check(checker.is_none(use("r_opt_str_none"))),
        builder.let("a_i32", builder.call(library_member("v_i32", "new"), builder.tuple())),
        *[builder.call(builder.field(use("a_i32"), "push"), kit.number(value, "type_i32")) for value in [3, -4, 5]],
        builder.let("r_arr_i32", checker.query("e_arr_i32", use("a_i32"))),
        checker.check(equal(builder.field(use("r_arr_i32"), "len"), kit.number(3, "type_usize"))),
        *[
            checker.check(equal(vec_at(use("r_arr_i32"), index), kit.number(value, "type_i32")))
            for index, value in enumerate([3, -4, 5])
        ],
        builder.let("a_str", builder.call(library_member("v_buf", "new"), builder.tuple())),
        *[
            builder.call(builder.field(use("a_str"), "push"), io.text_buffer(text_name))
            for text_name in ["s_a", "s_bc"]
        ],
        builder.let("r_arr_str", checker.query("e_arr_str", use("a_str"))),
        checker.check(equal(builder.field(use("r_arr_str"), "len"), kit.number(2, "type_usize"))),
        checker.check(checker.same(vec_at(use("r_arr_str"), 0), "a")),
        checker.check(checker.same(vec_at(use("r_arr_str"), 1), "bc")),
        # a record row
        text("s_bee", "t_bee"),
        builder.let("r_rec", checker.query("e_rec", kit.number(5, "type_i32"), use("t_bee"))),
        checker.check(equal(builder.field(use("r_rec"), "x"), kit.number(5, "type_i32"))),
        checker.check(checker.same(builder.field(use("r_rec"), "y"), "bee")),
        # the res counts over the table
        text("s_one", "t_one"),
        text("s_two", "t_two"),
        checker.query("ins", kit.number(1, "type_i32"), kit.number(10, "type_u32"), use("t_one")),
        checker.query("ins", kit.number(2, "type_i32"), kit.number(20, "type_u32"), use("t_two")),
        checker.query("ins", kit.number(2, "type_i32"), kit.number(21, "type_u32"), use("t_two")),
        checker.check(equal(checker.query("get_one", kit.number(1, "type_i32")), kit.number(1, "type_i32"))),
        checker.throws(builder.let("r_one0", checker.query("get_one", kit.number(3, "type_i32")))),
        checker.throws(builder.let("r_one2", checker.query("get_one", kit.number(2, "type_i32")))),
        builder.let("r_opt1", checker.query("get_opt", kit.number(1, "type_i32"))),
        checker.check(checker.some_is(use("r_opt1"), lambda value: checker.same(value, "one"))),
        builder.let("r_opt3", checker.query("get_opt", kit.number(3, "type_i32"))),
        checker.check(checker.is_none(use("r_opt3"))),
        builder.let("r_many2", checker.query("get_many", kit.number(2, "type_i32"))),
        checker.check(equal(builder.field(use("r_many2"), "len"), kit.number(2, "type_usize"))),
        builder.let("r_many3", checker.query("get_many", kit.number(3, "type_i32"))),
        checker.check(equal(builder.field(use("r_many3"), "len"), kit.number(0, "type_usize"))),
        checker.check(equal(checker.query("get_u", kit.number(1, "type_i32")), kit.number(10, "type_u32"))),
        # a decode error: a u32 column holding -1
        checker.query("ins", kit.number(9, "type_i32"), kit.number(5, "type_u32"), use("t_one")),
        text("s_upd", "t_upd"),
        checker.guarded(
            ("pg", "error"),
            builder.let("r_upd", builder.call(builder.lower(builder.field(use("pg"), "query", "call")), raw_arguments)),
        ),
        checker.throws(builder.let("r_u9", checker.query("get_u", kit.number(9, "type_i32")))),
        # a decode error: a fixed offset time literal, which postgres types as text (oid 25)
        checker.throws(builder.let("r_fixed", checker.query("e_fixed"))),
    )


def module(builder):
    kit = Kit(builder)
    use = builder.use
    top = []
    kit.bind(top)
    top.append(builder.let("ll", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    top.append(builder.let("jiff", builder.import_local("jiff", "jiff_llvm.atz")))
    for name, text in [("s_path", "sock/.s.PGSQL.5432"), ("s_user", "at"), ("s_db", "postgres"), ("s_empty", "")]:
        kit.text(top, name, text)
    for name, text in TEXTS:
        kit.text(top, name, text)
    kit.text(top, "s_fail", "fail %d\n")
    kit.global_zeroed(top, "fails", "type_i32")
    client_test.postgres_let(builder, top, client_uv.FILE)
    # the versions, then every query built against the last one, and the migration
    queries = [(name, 1, spec) for name, spec, _ in QUERIES]
    top.append(
        builder.let(
            "mk",
            builder.lower(pg_db_test.build_block(builder, Case(builder), [(0, VERSION_0), (1, VERSION_1)], queries)),
        )
    )
    top.append(builder.let("gopu", builder.import_local("gopu", pg_uv.FILE)))
    top.append(builder.let("rt", builder.call(builder.field(use("gopu"), "dynamic"), use("pg"))))
    query_entries = [
        entry(
            name,
            builder.record(
                entry("query", builder.field(use("mk"), "q_" + name)),
                entry("order", builder.tuple(*[builder.string(argument_name) for argument_name in order])),
            ),
        )
        for name, _, order in QUERIES
    ]
    top.append(
        builder.let(
            "qs",
            builder.call(
                builder.field(use("gopu"), "queries"),
                builder.record(entry("rt", use("rt")), entry("queries", builder.record(*query_entries))),
            ),
        )
    )
    top.append(
        builder.let("version", builder.call(builder.field(use("gopu"), "versions"), builder.field(use("mk"), "mig")))
    )
    # the types the checks make values of
    for name, element in [("i32", use("type_i32")), ("buf", builder.field(use("pg"), "buf"))]:
        top.append(builder.let("o_" + name, builder.call(builder.field(use("option"), "type"), element)))
        top.append(builder.let("v_" + name, builder.call(builder.field(use("vec"), "type"), element)))
    io = tasks.Io(builder, kit)
    checker = _Checks(builder, kit, io)
    # the migration callback: the app's coroutine over the version and the transaction's connection; version 1 runs
    # `cb_ins` on it
    top.append(
        builder.let(
            "cb_fn_t",
            builder.call(
                kit.llvm("fn_throws"),
                builder.record(
                    entry("parameters", builder.tuple(use("version"), builder.field(use("pg"), "conn_mut"))),
                    entry("ret", use("type_void")),
                    entry("throws", builder.field(use("rt"), "error")),
                ),
            ),
        )
    )
    callback_insert = builder.call(builder.lower(builder.field(use("qs"), "cb_ins", "call")), use("c"))
    tasks.coroutine(
        builder,
        kit,
        top,
        "cb",
        ["v", "c"],
        "cb_fn_t",
        builder.match_of(use("v"), "__u", None, ("v0", builder.sequence()), ("v1", callback_insert)),
        spawned=False,
    )
    callback = builder.call_method(builder.field(use("gopu"), "callback_t"), "some", use("cb"))
    top.append(
        builder.let(
            "mig",
            builder.call(
                builder.field(use("gopu"), "migration"),
                builder.record(
                    entry("rt", use("rt")),
                    entry("migration", builder.field(use("mk"), "mig")),
                    entry("version", use("version")),
                    entry("callback", callback),
                ),
            ),
        )
    )
    top.append(builder.let("t_loop", builder.field(builder.use("ex"), "loop")))
    top.append(builder.let("checks_fn_t", kit.function_type(["t_loop"], "type_void")))
    top.append(builder.let("main_fn_t", kit.function_type([], "type_i32")))
    checks = checker.guarded(
        ("pg", "error"),
        builder.let("t_path", io.text_buffer("string_path")),
        builder.let("t_user", io.text_buffer("s_user")),
        builder.let("t_db", io.text_buffer("s_db")),
        builder.let("t_pw", io.text_buffer("s_empty")),
        builder.let(
            "connection",
            builder.call(
                builder.lower(builder.field(use("pg"), "connect", "call")),
                builder.tuple(use("l"), use("t_path"), use("t_user"), use("t_db"), use("t_pw")),
            ),
        ),
        checker.guarded(("rt", "error"), _inner(builder, kit, io, checker)),
        builder.call(builder.lower(builder.field(use("pg"), "close", "call")), use("connection")),
    )
    tasks.coroutine(builder, kit, top, "checks", ["l"], "checks_fn_t", checks)
    body = tasks.main_body(
        builder,
        kit,
        kit.set(kit.at(kit.global_pointer("fails")), kit.number(0, "type_i32")),
        builder.let("g", io.executor_call("group", kit.number(1, "type_i32"))),
        builder.let("l0", io.executor_call("loop_at", use("g"), kit.number(0, "type_i32"))),
        tasks.spawn(builder, kit, "checks", use("l0"), io.executor_call("loop_clone", use("l0"))),
        builder.let("left", io.executor_call("run", use("g"))),
        builder.module_builder.return_to("main", kit.add(builder.use("left"), kit.at(kit.global_pointer("fails")))),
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
