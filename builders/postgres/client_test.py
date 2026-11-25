"""postgres_test.atz: an llvm app checking postgres.atz against a server (tests/postgres/postgres_test.sh makes one:
the socket file `sock/.s.PGSQL.5432` under the working directory, the superuser `at` trusted, `pwuser` with the
password `secret`), exiting with the number of failed checks: a trusted connection; a query with three columns (a
number, a NULL, text) read back as fields, rows and column values, and its tag; a multi-statement query (its last tag,
no rows); the rows of a query over the table it made; a syntax error thrown as `server` with SQLSTATE 42601, the
connection usable after it; a multi-statement query of two selects, whose result is the last statement's alone (its
two fields, its one row of two columns, its tag); parameterized queries (`query_parameters`): binary parameters of int4,
int8, text, bytea, bool and float8 and a NULL read back in binary (their bytes, the fields' type oids and binary
format), one without parameters, an insert without rows whose parameter types the server infers (oid 0), a parameter
the server refuses at Bind (SQLSTATE 22P03) and a division by zero at Execute (22012), both thrown as `server`, the
connection usable after them (another parameterized query, the table holding the inserted row); closing; a cleartext
password connection; a wrong password thrown as `server` with SQLSTATE 28P01. The checks are built by `checks` over
a harness (`Blocking` here; postgres_uv_test.atz awaits the same calls as coroutines)."""

import struct

from ..llvm.app import AppTest, bytes_same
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
    ("string_parameters_query_1", "select $1::int4, $2::int8, $3::text, $4::bytea, $5::bool, $6::float8, $7::int4"),
    ("string_parameters_query_2", "select 2::int4"),
    ("string_parameters_query_3", "select 1 / $1::int4"),
    ("string_parameters_query_4", "select $1::int4"),
    ("string_parameters_query_5", "insert into t values ($1, $2)"),
]
SYNTAX_ERROR = "42601"
INVALID_PASSWORD = "28P01"
INVALID_BINARY = "22P03"
DIVISION_BY_ZERO = "22012"
# type oids (pg_type)
INT4, INT8, TEXT, BYTEA, BOOL, FLOAT8 = 23, 20, 25, 17, 16, 701
# the binary parameters of `string_parameters_query_1` ((oid, bytes; None a NULL)), which the server sends back as they
# are
PARAMETERS = [
    (INT4, struct.pack(">i", 42)),
    (INT8, struct.pack(">q", -2)),
    (TEXT, "hé".encode()),
    (BYTEA, b"\0\xff\x01"),
    (BOOL, b"\x01"),
    (FLOAT8, struct.pack(">d", 1.5)),
    (INT4, None),
]
# the binary format code (RowDescription's `format`)
BINARY = 1


class Text:
    """A text argument of a library call: the text dependency `name`."""

    def __init__(self, name):
        self.name = name


class Blocking:
    """The checks' harness over postgres.atz (an AppTest app): library calls are plain calls, a text argument the
    byte slice of its constant."""

    def __init__(self, builder, app, check):
        self.builder = builder
        self.app = app
        self.check = check
        self.lower_use = app.lower_use

    def postgres_field(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("postgres"), name))

    def loop(self):
        return self.app.loop()

    def call(self, name, *arguments):
        builder = self.builder
        arguments = [
            (
                builder.module_builder.as_(
                    builder.call(self.lower_use(argument.name), builder.tuple()), self.postgres_field("bytes_of")
                )
                if isinstance(argument, Text)
                else argument
            )
            for argument in arguments
        ]
        return builder.call(
            self.postgres_field(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )


def module(builder):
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
    postgres_let(builder, app.top, client.FILE)
    return app.finish(checks(builder, Blocking(builder, app, check)))


def postgres_let(builder, top, file):
    """The client of the library module `file` (`postgres`)."""
    top.append(builder.let("postgres_library", builder.import_local("postgres", file)))
    top.append(
        builder.let(
            "postgres",
            builder.call(
                builder.field(builder.use("postgres_library"), "client"),
                builder.call(builder.field(builder.use("postgres_library"), "setup"), builder.tuple()),
            ),
        )
    )


def checks(builder, harness):
    """The checks (statements) over the harness `harness` (`Blocking`, or postgres_uv_test's): `call(name,
    *arguments)` a library call, `check(condition)`, `postgres_field(name)` a library member, `lower_use(name)` a module
    binding, `loop()`."""
    module_builder = builder.module_builder
    lowered = harness.lower_use
    postgres_field = harness.postgres_field
    call = harness.call
    check = harness.check

    def true():
        return module_builder.as_(builder.boolean(True), lowered("type_i1"))

    def false():
        return module_builder.as_(builder.boolean(False), lowered("type_i1"))

    def u8(value):
        return module_builder.as_(builder.number(value), lowered("type_u8"))

    def same(value, data):
        return bytes_same(builder, lowered, value, data)

    def field(result, i):
        """Field `i` of the result binding `result` (in place)."""
        return builder.call(builder.field(builder.field(builder.use(result), "fields"), "at"), builder.number(i))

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
                                        harness.loop(),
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

    def connect(user, password):
        return call("connect", Text("string_path"), Text(user), Text("string_database"), Text(password))

    def close(connection):
        return call("close", builder.use(connection))

    def parameters(name, values):
        """Statements binding `<name>_types` to the vec of the parameter type oids and `<name>_values` to the vec of the
        parameters of `values` ((oid, bytes; None a NULL))."""
        out = [
            builder.let(name + "_types", builder.call(postgres_field("oids_new"), builder.tuple())),
            builder.let(name + "_values", builder.call(postgres_field("columns_new"), builder.tuple())),
        ]
        for i, (oid, data) in enumerate(values):
            out.append(
                builder.call(
                    builder.field(builder.use(name + "_types"), "push"),
                    module_builder.as_(builder.number(oid), lowered("type_i32")),
                )
            )
            if data is None:
                out.append(
                    builder.call(
                        builder.field(builder.use(name + "_values"), "push"),
                        builder.call(postgres_field("column_null"), builder.tuple()),
                    )
                )
                continue
            buffer_name = f"{name}_bytes_{i}"
            out.append(builder.let(buffer_name, builder.call(postgres_field("buffer_new"), builder.tuple())))
            out += [builder.call(builder.field(builder.use(buffer_name), "push"), u8(byte)) for byte in data]
            out.append(
                builder.call(
                    builder.field(builder.use(name + "_values"), "push"),
                    builder.call(
                        postgres_field("column_value"),
                        builder.call_method_no_argument(builder.use(buffer_name), "move"),
                    ),
                )
            )
        return out

    def query_parameters(name, sql):
        """The parameterized query `sql` (a text name) over the vecs `parameters(name, ...)` bound."""
        return call(
            "query_parameters",
            builder.use("connection"),
            Text(sql),
            builder.use(name + "_types"),
            builder.use(name + "_values"),
        )

    trusted = builder.sequence(
        builder.let("connection", connect("string_user", "string_empty")),
        builder.let("result_1", call("query", builder.use("connection"), Text("string_query_1"))),
        check(length_is(builder.field(builder.use("result_1"), "fields"), 3)),
        check(same(builder.field(field("result_1", 1), "name"), "two")),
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
        builder.let("result_2", call("query", builder.use("connection"), Text("string_query_2"))),
        check(same(builder.field(builder.use("result_2"), "tag"), "INSERT 0 2")),
        check(length_is(builder.field(builder.use("result_2"), "fields"), 0)),
        check(length_is(builder.field(builder.use("result_2"), "rows"), 0)),
        builder.let("result_3", call("query", builder.use("connection"), Text("string_query_3"))),
        check(length_is(builder.field(builder.use("result_3"), "rows"), 2)),
        check(column_is("result_3", 1, 0, "2")),
        check(column_is("result_3", 1, 1, "y")),
        *server_error(
            "syntax",
            builder.sequence(
                builder.let("__result_4", call("query", builder.use("connection"), Text("string_query_4")))
            ),
            SYNTAX_ERROR,
        ),
        check(builder.use("syntax")),
        builder.let("result_5", call("query", builder.use("connection"), Text("string_query_5"))),
        check(column_is("result_5", 0, 0, "2")),
        builder.let("result_7", call("query", builder.use("connection"), Text("string_query_6"))),
        check(length_is(builder.field(builder.use("result_7"), "fields"), 2)),
        check(same(builder.field(field("result_7", 1), "name"), "c")),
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
        # the extended query protocol: binary parameters of each type and a NULL, sent back in binary
        *parameters("parameters_1", PARAMETERS),
        builder.let("parameters_result_1", query_parameters("parameters_1", "string_parameters_query_1")),
        check(length_is(builder.field(builder.use("parameters_result_1"), "fields"), len(PARAMETERS))),
        check(builder.equal(builder.field(field("parameters_result_1", 0), "type_oid"), builder.number(INT4))),
        check(builder.equal(builder.field(field("parameters_result_1", 5), "type_oid"), builder.number(FLOAT8))),
        check(builder.equal(builder.field(field("parameters_result_1", 0), "format"), builder.number(BINARY))),
        check(length_is(builder.field(builder.use("parameters_result_1"), "rows"), 1)),
        *[
            check(column_is("parameters_result_1", 0, i, data))
            for i, (_, data) in enumerate(PARAMETERS)
            if data is not None
        ],
        *[check(column_null("parameters_result_1", 0, i)) for i, (_, data) in enumerate(PARAMETERS) if data is None],
        check(same(builder.field(builder.use("parameters_result_1"), "tag"), "SELECT 1")),
        # no parameters
        *parameters("parameters_2", []),
        builder.let("parameters_result_2", query_parameters("parameters_2", "string_parameters_query_2")),
        check(length_is(builder.field(builder.use("parameters_result_2"), "rows"), 1)),
        check(column_is("parameters_result_2", 0, 0, struct.pack(">i", 2))),
        # a statement without rows (NoData): its tag; the parameter types left to the server (oid 0)
        *parameters("parameters_5", [(0, struct.pack(">i", 3)), (0, b"z")]),
        builder.let("parameters_result_5", query_parameters("parameters_5", "string_parameters_query_5")),
        check(same(builder.field(builder.use("parameters_result_5"), "tag"), "INSERT 0 1")),
        check(length_is(builder.field(builder.use("parameters_result_5"), "fields"), 0)),
        check(length_is(builder.field(builder.use("parameters_result_5"), "rows"), 0)),
        # a parameter the server refuses at Bind (an int4 of 5 bytes), a failure at Execute: the connection usable
        *parameters("parameters_4", [(INT4, b"\0\0\0\0\0")]),
        *server_error(
            "bind",
            builder.sequence(
                builder.let("__parameters_result_4", query_parameters("parameters_4", "string_parameters_query_4"))
            ),
            INVALID_BINARY,
        ),
        check(builder.use("bind")),
        *parameters("parameters_3", [(INT4, struct.pack(">i", 0))]),
        *server_error(
            "execute",
            builder.sequence(
                builder.let("__parameters_result_3", query_parameters("parameters_3", "string_parameters_query_3"))
            ),
            DIVISION_BY_ZERO,
        ),
        check(builder.use("execute")),
        builder.let("parameters_result_6", query_parameters("parameters_2", "string_parameters_query_2")),
        check(column_is("parameters_result_6", 0, 0, struct.pack(">i", 2))),
        builder.let("result_8", call("query", builder.use("connection"), Text("string_query_3"))),
        check(length_is(builder.field(builder.use("result_8"), "rows"), 3)),
        close("connection"),
    )
    password = builder.sequence(
        builder.let("connection_password", connect("string_password_user", "string_secret")),
        builder.let("result_6", call("query", builder.use("connection_password"), Text("string_query_5"))),
        check(length_is(builder.field(builder.use("result_6"), "rows"), 1)),
        close("connection_password"),
    )
    wrong = builder.sequence(
        *server_error(
            "password",
            builder.sequence(builder.let("__connection_wrong", connect("string_password_user", "string_wrong"))),
            INVALID_PASSWORD,
        ),
        check(builder.use("password")),
    )
    # `wrong` is one expected-error try and a check: nothing in it throws past a catch, so it is not guarded
    return [guarded(trusted), guarded(password), wrong]
