"""good_ormning_pg_uv_test.atz: good_ormning_pg_uv.atz against a server (tests/ormning/good_ormning_pg_uv_test.att,
over tests/postgres/postgres_test.sh's temporary cluster). The versions, the migration and the queries are built with
good_ormning_pg.atz one stage up (`built`, their results constants at the top level: `queries` takes them with each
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

VERSION_0 = [("table", "item"), ("field", "item", "key", ("i32",)), ("field", "item", "unsigned_value", ("u32",))]
VERSION_1 = VERSION_0 + [("field", "item", "text_value", ("str", ("fill", ("str", ""))))]
KEY_EQUALS = database_spec.equals(database_spec.field_reference("item", "key"), database_spec.parameter("key", "i32"))


def _echo(*types):
    """`select $1 as "first"` (`$2 as "second"`) of parameters of the types (`(primitive, modifiers...)`)."""
    outputs = [
        database_spec.named(name, ("param", "parameter_" + name, type_))
        for name, type_ in zip(["first", "second"], types)
    ]
    return ("select", ("empty",), {"returns": outputs}, "one")


# echo queries: (name, parameter type); the checks below pass and compare their values (the parameter is
# `parameter_first`)
ECHO = [
    ("echo_i16", ("i16",)),
    ("echo_i32", ("i32",)),
    ("echo_i64", ("i64",)),
    ("echo_u32", ("u32",)),
    ("echo_f32", ("f32",)),
    ("echo_f64", ("f64",)),
    ("echo_bool", ("bool",)),
    ("echo_str", ("str",)),
    ("echo_bytes", ("bytes",)),
    ("echo_time", ("utctime_ms",)),
    ("echo_opt_i32", ("i32", "opt")),
    ("echo_opt_str", ("str", "opt")),
    ("echo_arr_i32", ("i32", "arr")),
    ("echo_arr_str", ("str", "arr")),
]
# the queries: (name, spec, the parameter names in the order the checks pass them)
QUERIES = [
    *[(name, _echo(type_), ["parameter_first"]) for name, type_ in ECHO],
    ("echo_row", _echo(("i32",), ("str",)), ["parameter_first", "parameter_second"]),
    # a fixed offset time (no parameter type: good_ormning_pg.atz's `types` has none), a literal: text to postgres
    (
        "echo_fixed",
        ("select", ("empty",), {"returns": [database_spec.named("value", ("fixed", 1700000000123, 120))]}, "one"),
        [],
    ),
    (
        "insert",
        database_spec.insert(
            "item",
            [
                ("key", database_spec.parameter("key", "i32")),
                ("unsigned_value", database_spec.parameter("unsigned_value", "u32")),
                ("text_value", database_spec.parameter("text_value", "str")),
            ],
        ),
        ["key", "unsigned_value", "text_value"],
    ),
    ("get_one", database_spec.get("one", "item", "key", where=KEY_EQUALS), ["key"]),
    ("get_optional", database_spec.get("maybe_one", "item", "text_value", where=KEY_EQUALS), ["key"]),
    ("get_many", database_spec.get("many", "item", "key", where=KEY_EQUALS), ["key"]),
    ("get_unsigned", database_spec.get("one", "item", "unsigned_value", where=KEY_EQUALS), ["key"]),
    (
        "callback_insert",
        database_spec.insert(
            "item", [("key", ("i32", 100)), ("unsigned_value", ("u32", 1)), ("text_value", ("str", "cb"))]
        ),
        [],
    ),
]
TEXTS = [
    ("string_hello", "hello"),
    ("string_bytes", "\x01\x02\x7f"),
    ("string_a", "a"),
    ("string_bc", "bc"),
    ("string_bee", "bee"),
    ("string_one", "one"),
    ("string_two", "two"),
    ("string_update", "update item set unsigned_value = -1 where key = 9"),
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
        """`statements`, a check failing when they throw `error_type` (a (binding, member) pair: the error type)."""
        builder = self.builder
        return builder.module_builder.try_catch_finally(
            builder.sequence(*statements, builder.sequence()),
            (
                "__error",
                builder.lower(builder.field(builder.use(error_type[0]), error_type[1])),
                builder.sequence(self.check(builder.boolean(False)), builder.sequence()),
            ),
            None,
        )

    def throws(self, *statements):
        """`statements` must throw the dynamic error."""
        builder = self.builder
        fail = self.check(builder.boolean(False))
        return builder.module_builder.try_catch_finally(
            builder.sequence(*statements, fail, builder.sequence()),
            ("__error", builder.lower(builder.field(builder.use("dynamic"), "error")), builder.sequence()),
            None,
        )

    def query(self, name, *arguments):
        """The query coroutine `name` awaited on the connection."""
        builder = self.builder
        return builder.call(
            builder.lower(builder.field(builder.use("queries"), name, "call")),
            builder.tuple(builder.use("connection"), *arguments) if arguments else builder.use("connection"),
        )

    def same(self, value, data):
        return bytes_same(self.builder, self.kit.lower_use, value, data)

    def some_is(self, option, condition):
        """Whether the option `option` holds a value `__present` with `condition(__present)`."""
        builder = self.builder
        false_value = builder.module_builder.as_(builder.boolean(False), self.kit.lower_use("type_i1"))
        return builder.match_of(
            option, "__present", None, ("some", condition(builder.use("__present"))), ("none", false_value)
        )

    def is_none(self, option):
        builder = self.builder

        def i1(value):
            return builder.module_builder.as_(builder.boolean(value), self.kit.lower_use("type_i1"))

        return builder.match_of(option, "__present", None, ("some", i1(False)), ("none", i1(True)))


def _inner(builder, kit, io, checker):
    """The checks on the connection `connection` (the dynamic errors caught outside)."""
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
            builder.call(
                builder.lower(builder.field(use("migration"), "get_schema_version", "call")), use("connection")
            ),
        )

    def migrate():
        return builder.call(builder.lower(builder.field(use("migration"), "migrate", "call")), use("connection"))

    def count_key(binding, key):
        """The rows with `key` = `key` (`get_many`) as `binding`, checked to be exactly one."""
        one = equal(builder.field(use(binding), "len"), kit.number(1, "type_usize"))
        return [builder.let(binding, checker.query("get_many", kit.number(key, "type_i32"))), checker.check(one)]

    def round_trip(name, argument, condition):
        return [
            builder.let("result_" + name, checker.query(name, argument)),
            checker.check(condition(use("result_" + name))),
        ]

    true_value = builder.module_builder.as_(builder.boolean(True), lower_use("type_i1"))
    raw_arguments = builder.tuple(use("connection"), use("text_update"))

    def vec_at(value, index):
        return builder.call(builder.field(value, "at"), kit.number(index, "type_usize"))

    return builder.sequence(
        # the migration: fresh (version 1's callback inserts key = 100), then on the migrated database
        schema_version("schema_version_0"),
        checker.check(checker.is_none(use("schema_version_0"))),
        migrate(),
        schema_version("schema_version_1"),
        checker.check(checker.some_is(use("schema_version_1"), lambda value: equal(value, kit.number(1, "type_i64")))),
        *count_key("callback_rows_0", 100),
        migrate(),
        *count_key("callback_rows_1", 100),
        # a round trip of every codec base
        *round_trip(
            "echo_i16", kit.number(-12345, "type_i16"), lambda result: equal(result, kit.number(-12345, "type_i16"))
        ),
        *round_trip(
            "echo_i32",
            kit.number(-2000000000, "type_i32"),
            lambda result: equal(result, kit.number(-2000000000, "type_i32")),
        ),
        *round_trip(
            "echo_i64",
            kit.number(-9000000000000, "type_i64"),
            lambda result: equal(result, kit.number(-9000000000000, "type_i64")),
        ),
        *round_trip(
            "echo_u32",
            kit.number(4000000000, "type_u32"),
            lambda result: equal(result, kit.number(4000000000, "type_u32")),
        ),
        *round_trip("echo_f32", kit.number(1.5, "type_f32"), lambda result: equal(result, kit.number(1.5, "type_f32"))),
        *round_trip(
            "echo_f64", kit.number(-2.25, "type_f64"), lambda result: equal(result, kit.number(-2.25, "type_f64"))
        ),
        *round_trip("echo_bool", true_value, lambda result: equal(result, true_value)),
        text("string_hello", "text_hello"),
        *round_trip("echo_str", use("text_hello"), lambda result: checker.same(result, "hello")),
        text("string_bytes", "text_bytes"),
        *round_trip("echo_bytes", use("text_bytes"), lambda result: checker.same(result, "\x01\x02\x7f")),
        pg_db_test.with_timestamp(
            builder,
            kit,
            TIME_MILLISECONDS,
            "timestamp",
            builder.sequence(
                *round_trip(
                    "echo_time",
                    use("timestamp"),
                    lambda result: equal(
                        pg_db_test.milliseconds_of(builder, result), kit.number(TIME_MILLISECONDS, "type_i64")
                    ),
                )
            ),
            checker.check(builder.boolean(False)),
        ),
        *round_trip(
            "echo_opt_i32",
            builder.call(library_member("option_i32", "some"), kit.number(7, "type_i32")),
            lambda result: checker.some_is(result, lambda value: equal(value, kit.number(7, "type_i32"))),
        ),
        builder.let(
            "result_option_i32_none",
            checker.query("echo_opt_i32", builder.call(library_member("option_i32", "none"), builder.tuple())),
        ),
        checker.check(checker.is_none(use("result_option_i32_none"))),
        builder.let(
            "option_hello", builder.call(library_member("option_buffer", "some"), io.text_buffer("string_hello"))
        ),
        *round_trip(
            "echo_opt_str",
            use("option_hello"),
            lambda result: checker.some_is(result, lambda value: checker.same(value, "hello")),
        ),
        builder.let("option_nothing", builder.call(library_member("option_buffer", "none"), builder.tuple())),
        builder.let("result_option_string_none", checker.query("echo_opt_str", use("option_nothing"))),
        checker.check(checker.is_none(use("result_option_string_none"))),
        builder.let("array_i32", builder.call(library_member("vec_i32", "new"), builder.tuple())),
        *[builder.call(builder.field(use("array_i32"), "push"), kit.number(value, "type_i32")) for value in [3, -4, 5]],
        builder.let("result_array_i32", checker.query("echo_arr_i32", use("array_i32"))),
        checker.check(equal(builder.field(use("result_array_i32"), "len"), kit.number(3, "type_usize"))),
        *[
            checker.check(equal(vec_at(use("result_array_i32"), index), kit.number(value, "type_i32")))
            for index, value in enumerate([3, -4, 5])
        ],
        builder.let("array_string", builder.call(library_member("vec_buffer", "new"), builder.tuple())),
        *[
            builder.call(builder.field(use("array_string"), "push"), io.text_buffer(text_name))
            for text_name in ["string_a", "string_bc"]
        ],
        builder.let("result_array_string", checker.query("echo_arr_str", use("array_string"))),
        checker.check(equal(builder.field(use("result_array_string"), "len"), kit.number(2, "type_usize"))),
        checker.check(checker.same(vec_at(use("result_array_string"), 0), "a")),
        checker.check(checker.same(vec_at(use("result_array_string"), 1), "bc")),
        # a record row
        text("string_bee", "text_bee"),
        builder.let("result_row", checker.query("echo_row", kit.number(5, "type_i32"), use("text_bee"))),
        checker.check(equal(builder.field(use("result_row"), "first"), kit.number(5, "type_i32"))),
        checker.check(checker.same(builder.field(use("result_row"), "second"), "bee")),
        # the res counts over the table
        text("string_one", "text_one"),
        text("string_two", "text_two"),
        checker.query("insert", kit.number(1, "type_i32"), kit.number(10, "type_u32"), use("text_one")),
        checker.query("insert", kit.number(2, "type_i32"), kit.number(20, "type_u32"), use("text_two")),
        checker.query("insert", kit.number(2, "type_i32"), kit.number(21, "type_u32"), use("text_two")),
        checker.check(equal(checker.query("get_one", kit.number(1, "type_i32")), kit.number(1, "type_i32"))),
        checker.throws(builder.let("result_one_of_none", checker.query("get_one", kit.number(3, "type_i32")))),
        checker.throws(builder.let("result_one_of_two", checker.query("get_one", kit.number(2, "type_i32")))),
        builder.let("result_optional_1", checker.query("get_optional", kit.number(1, "type_i32"))),
        checker.check(checker.some_is(use("result_optional_1"), lambda value: checker.same(value, "one"))),
        builder.let("result_optional_3", checker.query("get_optional", kit.number(3, "type_i32"))),
        checker.check(checker.is_none(use("result_optional_3"))),
        builder.let("result_many_2", checker.query("get_many", kit.number(2, "type_i32"))),
        checker.check(equal(builder.field(use("result_many_2"), "len"), kit.number(2, "type_usize"))),
        builder.let("result_many_3", checker.query("get_many", kit.number(3, "type_i32"))),
        checker.check(equal(builder.field(use("result_many_3"), "len"), kit.number(0, "type_usize"))),
        checker.check(equal(checker.query("get_unsigned", kit.number(1, "type_i32")), kit.number(10, "type_u32"))),
        # a decode error: a u32 column holding -1
        checker.query("insert", kit.number(9, "type_i32"), kit.number(5, "type_u32"), use("text_one")),
        text("string_update", "text_update"),
        checker.guarded(
            ("postgres", "error"),
            builder.let(
                "result_update",
                builder.call(builder.lower(builder.field(use("postgres"), "query", "call")), raw_arguments),
            ),
        ),
        checker.throws(builder.let("result_unsigned_9", checker.query("get_unsigned", kit.number(9, "type_i32")))),
        # a decode error: a fixed offset time literal, which postgres types as text (oid 25)
        checker.throws(builder.let("result_fixed", checker.query("echo_fixed"))),
    )


def module(builder):
    kit = Kit(builder)
    use = builder.use
    top = []
    kit.bind(top)
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    tasks.bind_libraries(builder, kit, top)
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    top.append(builder.let("jiff", builder.import_local("jiff", "jiff_llvm.atz")))
    for name, text in [
        ("string_path", "sock/.s.PGSQL.5432"),
        ("string_user", "at"),
        ("string_database", "postgres"),
        ("string_empty", ""),
    ]:
        kit.text(top, name, text)
    for name, text in TEXTS:
        kit.text(top, name, text)
    kit.text(top, "string_fail", "fail %d\n")
    kit.global_zeroed(top, "fails", "type_i32")
    client_test.postgres_let(builder, top, client_uv.FILE)
    # the versions, then every query built against the last one, and the migration
    queries = [(name, 1, spec) for name, spec, _ in QUERIES]
    top.append(
        builder.let(
            "built",
            builder.lower(pg_db_test.build_block(builder, Case(builder), [(0, VERSION_0), (1, VERSION_1)], queries)),
        )
    )
    top.append(builder.let("good_ormning_pg_uv", builder.import_local("good_ormning_pg_uv", pg_uv.FILE)))
    top.append(
        builder.let("dynamic", builder.call(builder.field(use("good_ormning_pg_uv"), "dynamic"), use("postgres")))
    )
    query_entries = [
        entry(
            name,
            builder.record(
                entry("query", builder.field(use("built"), "query_" + name)),
                entry("order", builder.tuple(*[builder.string(argument_name) for argument_name in order])),
            ),
        )
        for name, _, order in QUERIES
    ]
    top.append(
        builder.let(
            "queries",
            builder.call(
                builder.field(use("good_ormning_pg_uv"), "queries"),
                builder.record(entry("dynamic", use("dynamic")), entry("queries", builder.record(*query_entries))),
            ),
        )
    )
    top.append(
        builder.let(
            "version_type",
            builder.call(
                builder.field(use("good_ormning_pg_uv"), "versions"), builder.field(use("built"), "migration")
            ),
        )
    )
    # the types the checks make values of
    for name, element in [("i32", use("type_i32")), ("buffer", builder.field(use("postgres"), "buffer"))]:
        top.append(builder.let("option_" + name, builder.call(builder.field(use("option"), "type"), element)))
        top.append(builder.let("vec_" + name, builder.call(builder.field(use("vec"), "type"), element)))
    io = tasks.Io(builder, kit, loop="loop")
    checker = _Checks(builder, kit, io)
    # the migration callback: the app's coroutine over the version and the transaction's connection; version 1 runs
    # `callback_insert` on it
    top.append(
        builder.let(
            "callback_function_type",
            builder.call(
                kit.llvm("function_throws"),
                builder.record(
                    entry(
                        "parameters",
                        builder.tuple(use("version_type"), builder.field(use("postgres"), "connection_mut")),
                    ),
                    entry("return_type", use("type_void")),
                    entry("throws", builder.field(use("dynamic"), "error")),
                ),
            ),
        )
    )
    callback_insert = builder.call(
        builder.lower(builder.field(use("queries"), "callback_insert", "call")), use("connection")
    )
    tasks.coroutine(
        builder,
        kit,
        top,
        "callback",
        ["version", "connection"],
        "callback_function_type",
        builder.match_of(
            use("version"), "__unused", None, ("version_0", builder.sequence()), ("version_1", callback_insert)
        ),
        spawned=False,
    )
    callback = builder.call_method(builder.field(use("good_ormning_pg_uv"), "callback_type"), "some", use("callback"))
    top.append(
        builder.let(
            "migration",
            builder.call(
                builder.field(use("good_ormning_pg_uv"), "migration"),
                builder.record(
                    entry("dynamic", use("dynamic")),
                    entry("migration", builder.field(use("built"), "migration")),
                    entry("version", use("version_type")),
                    entry("callback", callback),
                ),
            ),
        )
    )
    top.append(builder.let("type_loop", builder.field(builder.use("executor"), "loop")))
    top.append(builder.let("checks_function_type", kit.function_type(["type_loop"], "type_void")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    checks = checker.guarded(
        ("postgres", "error"),
        builder.let("text_path", io.text_buffer("string_path")),
        builder.let("text_user", io.text_buffer("string_user")),
        builder.let("text_database", io.text_buffer("string_database")),
        builder.let("text_password", io.text_buffer("string_empty")),
        builder.let(
            "connection",
            builder.call(
                builder.lower(builder.field(use("postgres"), "connect", "call")),
                builder.tuple(
                    use("loop"), use("text_path"), use("text_user"), use("text_database"), use("text_password")
                ),
            ),
        ),
        checker.guarded(("dynamic", "error"), _inner(builder, kit, io, checker)),
        builder.call(builder.lower(builder.field(use("postgres"), "close", "call")), use("connection")),
    )
    tasks.coroutine(builder, kit, top, "checks", ["loop"], "checks_function_type", checks)
    body = tasks.main_body(
        builder,
        kit,
        kit.set(kit.at(kit.global_pointer("fails")), kit.number(0, "type_i32")),
        builder.let("group", io.executor_call("group", kit.number(1, "type_i32"))),
        builder.let("loop_0", io.executor_call("loop_at", use("group"), kit.number(0, "type_i32"))),
        tasks.spawn(builder, kit, "checks", use("loop_0"), io.executor_call("loop_clone", use("loop_0"))),
        builder.let("left", io.executor_call("run", use("group"))),
        builder.module_builder.return_to("main", kit.add(builder.use("left"), kit.at(kit.global_pointer("fails")))),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("module", builder.use("llvm_module")),
                    entry("parameters", builder.tuple()),
                    entry("type", builder.use("main_function_type")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
