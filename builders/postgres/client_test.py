"""postgres-test.atz: an llvm app checking postgres.atz against a server (tests/postgres/postgres-test.sh makes one:
the socket file `sock/.s.PGSQL.5432` under the working directory, the superuser `at` trusted, `pwuser` with the
password `secret`), exiting with the number of failed checks: a trusted connection; a query with three columns (a
number, a NULL, text) read back as fields, rows and column values, and its tag; a multi-statement query (its last tag,
no rows); the rows of a query over the table it made; a syntax error thrown as `server` with SQLSTATE 42601, the
connection usable after it; a multi-statement query of two selects, whose result is the last statement's alone (its
two fields, its one row of two columns, its tag); closing; a cleartext password connection; a wrong password thrown as
`server` with SQLSTATE 28P01."""

from ..llvm.app import AppTest
from ..source_builder import entry
from . import client

TEXTS = [
    ("string_path", "sock/.s.PGSQL.5432"),
    ("string_user", "at"),
    ("string_database", "postgres"),
    ("string_empty", ""),
    ("string_password_user", "pwuser"),
    ("string_secret", "secret"),
    ("string_wrong", "wrong"),
    ("string_query_1", "select 1 as one, null as two, 'hé' as three"),
    ("string_query_2", "create temp table t (a int, b text); insert into t values (1, 'x'), (2, 'y')"),
    ("string_query_3", "select a, b from t order by a"),
    ("string_query_4", "selec bogus"),
    ("string_query_5", "select 2"),
    ("string_query_6", "select 1; select 2 as b, 3 as c"),
]
SYNTAX_ERROR = "42601"
INVALID_PASSWORD = "28P01"


def module(builder):
    module_builder = builder.module_builder
    app = AppTest(builder)
    for prim in ["u8", "i1"]:
        app.primitive(prim)
    for name, text in TEXTS:
        app.let(
            name,
            builder.call(
                builder.field(builder.use("llvm"), "c_string_dependency"),
                builder.record(entry("name", builder.string(name)), entry("text", builder.string(text))),
            ),
        )
    check = app.top_start()
    top = app.top
    lowered = app.lower_use
    top.append(builder.let("postgres_library", builder.import_local("postgres", client.FILE)))
    top.append(
        builder.let(
            "postgres",
            builder.call(
                builder.field(builder.use("postgres_library"), "client"),
                builder.call(builder.field(builder.use("postgres_library"), "setup"), builder.tuple()),
            ),
        )
    )

    def postgres_field(name):
        return builder.lower(builder.field(builder.use("postgres"), name))

    def text(name):
        return module_builder.as_(builder.call(lowered(name), builder.tuple()), postgres_field("bytes_of"))

    def call(name, *arguments):
        return builder.call(postgres_field(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def true():
        return module_builder.as_(builder.boolean(True), lowered("type_i1"))

    def false():
        return module_builder.as_(builder.boolean(False), lowered("type_i1"))

    def u8(value):
        return module_builder.as_(builder.number(value), lowered("type_u8"))

    def same(value, data):
        """Whether the byte vec expression `value` holds `data` (bytes or text)."""
        data = data.encode() if isinstance(data, str) else data
        condition = builder.equal(builder.field(value, "len"), builder.number(len(data)))
        for i, byte in enumerate(data):
            condition = builder.if_else(
                condition,
                builder.equal(builder.call(builder.field(value, "at"), builder.number(i)), builder.number(byte)),
                false(),
            )
        return condition

    def column(result, row, i):
        """Column `i` of row `row` of the result binding `result` (a `Column`, in place)."""
        return builder.call(
            builder.field(
                builder.field(
                    builder.call(builder.field(builder.field(builder.use(result), "rows"), "at"), builder.number(row)),
                    "columns",
                ),
                "at",
            ),
            builder.number(i),
        )

    def column_is(result, row, i, data):
        return builder.match_of(
            column(result, row, i),
            "__payload",
            None,
            ("null", false()),
            ("value", same(builder.use("__payload"), data)),
        )

    def column_null(result, row, i):
        return builder.match_of(column(result, row, i), "__payload", None, ("null", true()), ("value", false()))

    def length_is(value, length):
        return builder.equal(builder.field(value, "len"), builder.number(length))

    def server_error(ok, body, sqlstate):
        """Statements: `body` must throw `server` whose field 'C' is `sqlstate`; `ok` (an i1 binding) says so. The
        fields are moved out of the error and read by popping them (an element holding a struct cannot be bound in
        place)."""
        fields = builder.use("__fields")
        return [
            builder.let(ok, false()),
            module_builder.try_catch_finally(
                body,
                (
                    "__error",
                    postgres_field("error"),
                    builder.match_of(
                        builder.call(builder.field(builder.use("__error"), "move"), builder.tuple()),
                        "__payload",
                        builder.sequence(),
                        (
                            "server",
                            builder.sequence(
                                builder.let(
                                    "__fields",
                                    builder.call(
                                        builder.field(builder.field(builder.use("__payload"), "fields"), "move"),
                                        builder.tuple(),
                                    ),
                                ),
                                module_builder.labeled(
                                    "__pop",
                                    builder.foreach(
                                        app.loop(),
                                        "_",
                                        builder.match_of(
                                            builder.call(builder.field(fields, "pop"), builder.tuple()),
                                            "__option",
                                            None,
                                            ("none", module_builder.return_label("__pop")),
                                            (
                                                "some",
                                                builder.match_of(
                                                    builder.use("__option"),
                                                    "__field_value",
                                                    None,
                                                    ("end", builder.sequence()),
                                                    (
                                                        "field",
                                                        builder.if_only(
                                                            builder.equal(
                                                                builder.field(builder.use("__field_value"), "code"),
                                                                u8(ord("C")),
                                                            ),
                                                            module_builder.set(
                                                                builder.use(ok),
                                                                same(
                                                                    builder.field(
                                                                        builder.use("__field_value"), "value"
                                                                    ),
                                                                    sqlstate,
                                                                ),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                None,
            ),
        ]

    def guarded(body_):
        """`body_` (statements binding what they use: a connection moved by `close` must not outlive the try), an
        `error` thrown out of it a failed check."""
        return module_builder.try_catch_finally(
            builder.sequence(body_, builder.sequence()),
            ("__guarded_error", postgres_field("error"), builder.sequence(check(false()), builder.sequence())),
            None,
        )

    trusted = builder.sequence(
        builder.let(
            "connection",
            call("connect", text("string_path"), text("string_user"), text("string_database"), text("string_empty")),
        ),
        builder.let("result_1", call("query", builder.use("connection"), text("string_query_1"))),
        check(length_is(builder.field(builder.use("result_1"), "fields"), 3)),
        check(
            same(
                builder.field(
                    builder.call(
                        builder.field(builder.field(builder.use("result_1"), "fields"), "at"), builder.number(1)
                    ),
                    "name",
                ),
                "two",
            )
        ),
        check(length_is(builder.field(builder.use("result_1"), "rows"), 1)),
        check(
            length_is(
                builder.field(
                    builder.call(
                        builder.field(builder.field(builder.use("result_1"), "rows"), "at"), builder.number(0)
                    ),
                    "columns",
                ),
                3,
            )
        ),
        check(column_is("result_1", 0, 0, "1")),
        check(column_null("result_1", 0, 1)),
        check(column_is("result_1", 0, 2, "hé")),
        check(same(builder.field(builder.use("result_1"), "tag"), "SELECT 1")),
        builder.let("result_2", call("query", builder.use("connection"), text("string_query_2"))),
        check(same(builder.field(builder.use("result_2"), "tag"), "INSERT 0 2")),
        check(length_is(builder.field(builder.use("result_2"), "fields"), 0)),
        check(length_is(builder.field(builder.use("result_2"), "rows"), 0)),
        builder.let("result_3", call("query", builder.use("connection"), text("string_query_3"))),
        check(length_is(builder.field(builder.use("result_3"), "rows"), 2)),
        check(column_is("result_3", 1, 0, "2")),
        check(column_is("result_3", 1, 1, "y")),
        *server_error(
            "syntax",
            builder.sequence(
                builder.let("__result_4", call("query", builder.use("connection"), text("string_query_4")))
            ),
            SYNTAX_ERROR,
        ),
        check(builder.use("syntax")),
        builder.let("result_5", call("query", builder.use("connection"), text("string_query_5"))),
        check(column_is("result_5", 0, 0, "2")),
        builder.let("result_7", call("query", builder.use("connection"), text("string_query_6"))),
        check(length_is(builder.field(builder.use("result_7"), "fields"), 2)),
        check(
            same(
                builder.field(
                    builder.call(
                        builder.field(builder.field(builder.use("result_7"), "fields"), "at"), builder.number(1)
                    ),
                    "name",
                ),
                "c",
            )
        ),
        check(length_is(builder.field(builder.use("result_7"), "rows"), 1)),
        check(
            length_is(
                builder.field(
                    builder.call(
                        builder.field(builder.field(builder.use("result_7"), "rows"), "at"), builder.number(0)
                    ),
                    "columns",
                ),
                2,
            )
        ),
        check(column_is("result_7", 0, 0, "2")),
        check(column_is("result_7", 0, 1, "3")),
        check(same(builder.field(builder.use("result_7"), "tag"), "SELECT 1")),
        call("close", builder.use("connection")),
    )
    password = builder.sequence(
        builder.let(
            "connection_password",
            call(
                "connect",
                text("string_path"),
                text("string_password_user"),
                text("string_database"),
                text("string_secret"),
            ),
        ),
        builder.let("result_6", call("query", builder.use("connection_password"), text("string_query_5"))),
        check(length_is(builder.field(builder.use("result_6"), "rows"), 1)),
        call("close", builder.use("connection_password")),
    )
    wrong = builder.sequence(
        *server_error(
            "password",
            builder.sequence(
                builder.let(
                    "__connection_wrong",
                    call(
                        "connect",
                        text("string_path"),
                        text("string_password_user"),
                        text("string_database"),
                        text("string_wrong"),
                    ),
                )
            ),
            INVALID_PASSWORD,
        ),
        check(builder.use("password")),
    )
    # `wrong` is one expected-error try and a check: nothing in it throws past a catch, so it is not guarded
    return app.finish([guarded(trusted), guarded(password), wrong])
