"""postgres-test.atz: an llvm app checking postgres.atz against a server (tests/postgres/postgres-test.sh makes one:
the socket file `sock/.s.PGSQL.5432` under the working directory, the superuser `at` trusted, `pwuser` with the
password `secret`), exiting with the number of failed checks: a trusted connection; a query with three columns (a
number, a NULL, text) read back as fields, rows and column values, and its tag; a multi-statement query (its last tag,
no rows); the rows of a query over the table it made; a syntax error thrown as `server` with SQLSTATE 42601, the
connection usable after it; a multi-statement query of two selects, whose result is the last statement's alone (its
two fields, its one row of two columns, its tag); closing; a cleartext password connection; a wrong password thrown as
`server` with SQLSTATE 28P01."""

from ..llvm.app import AppTest
from ..eco_mb import entry
from . import client

TEXTS = [
    ("s_path", "sock/.s.PGSQL.5432"),
    ("s_user", "at"),
    ("s_db", "postgres"),
    ("s_empty", ""),
    ("s_pwuser", "pwuser"),
    ("s_secret", "secret"),
    ("s_wrong", "wrong"),
    ("s_q1", "select 1 as one, null as two, 'hé' as three"),
    ("s_q2", "create temp table t (a int, b text); insert into t values (1, 'x'), (2, 'y')"),
    ("s_q3", "select a, b from t order by a"),
    ("s_q4", "selec bogus"),
    ("s_q5", "select 2"),
    ("s_q6", "select 1; select 2 as b, 3 as c"),
]
SYNTAX_ERROR = "42601"
INVALID_PASSWORD = "28P01"


def module(builder):
    module_builder = builder.module_builder
    app = AppTest(builder)
    for prim in ["u8", "i1"]:
        app.prim(prim)
    for name, text in TEXTS:
        app.let(
            name,
            builder.call(
                builder.field(builder.use("llvm"), "cstr_dep"),
                builder.record(entry("name", builder.string(name)), entry("text", builder.string(text))),
            ),
        )
    check = app.lower()
    top = app.top
    lowered = app.lo
    top.append(builder.let("pg_lib", builder.import_local("postgres", client.FILE)))
    top.append(
        builder.let(
            "pg",
            builder.call(
                builder.field(builder.use("pg_lib"), "client"),
                builder.call(builder.field(builder.use("pg_lib"), "setup"), builder.tuple()),
            ),
        )
    )

    def postgres_field(name):
        return builder.lower(builder.field(builder.use("pg"), name))

    def text(name):
        return module_builder.as_(builder.call(lowered(name), builder.tuple()), postgres_field("bytes_of"))

    def call(name, *arguments):
        return builder.call(postgres_field(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def true():
        return module_builder.as_(builder.boolean(True), lowered("t_i1"))

    def false():
        return module_builder.as_(builder.boolean(False), lowered("t_i1"))

    def u8(value):
        return module_builder.as_(builder.number(value), lowered("t_u8"))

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
            column(result, row, i), "__p", None, ("null", false()), ("value", same(builder.use("__p"), data))
        )

    def column_null(result, row, i):
        return builder.match_of(column(result, row, i), "__p", None, ("null", true()), ("value", false()))

    def length_is(value, length):
        return builder.equal(builder.field(value, "len"), builder.number(length))

    def server_error(ok, body, sqlstate):
        """Statements: `body` must throw `server` whose field 'C' is `sqlstate`; `ok` (an i1 binding) says so. The
        fields are moved out of the error and read by popping them (an element holding a struct cannot be bound in
        place)."""
        fields = builder.use("__f")
        return [
            builder.let(ok, false()),
            module_builder.try_catch_finally(
                body,
                (
                    "__err",
                    postgres_field("error"),
                    builder.match_of(
                        builder.call(builder.field(builder.use("__err"), "move"), builder.tuple()),
                        "__p",
                        builder.sequence(),
                        (
                            "server",
                            builder.sequence(
                                builder.let(
                                    "__f",
                                    builder.call(
                                        builder.field(builder.field(builder.use("__p"), "fields"), "move"),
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
                                            "__o",
                                            None,
                                            ("none", module_builder.return_label("__pop")),
                                            (
                                                "some",
                                                builder.match_of(
                                                    builder.use("__o"),
                                                    "__fv",
                                                    None,
                                                    ("end", builder.sequence()),
                                                    (
                                                        "field",
                                                        builder.if_only(
                                                            builder.equal(
                                                                builder.field(builder.use("__fv"), "code"), u8(ord("C"))
                                                            ),
                                                            module_builder.set(
                                                                builder.use(ok),
                                                                same(
                                                                    builder.field(builder.use("__fv"), "value"),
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
            ("__e", postgres_field("error"), builder.sequence(check(false()), builder.sequence())),
            None,
        )

    trusted = builder.sequence(
        builder.let("c", call("connect", text("s_path"), text("s_user"), text("s_db"), text("s_empty"))),
        builder.let("r1", call("query", builder.use("c"), text("s_q1"))),
        check(length_is(builder.field(builder.use("r1"), "fields"), 3)),
        check(
            same(
                builder.field(
                    builder.call(builder.field(builder.field(builder.use("r1"), "fields"), "at"), builder.number(1)),
                    "name",
                ),
                "two",
            )
        ),
        check(length_is(builder.field(builder.use("r1"), "rows"), 1)),
        check(
            length_is(
                builder.field(
                    builder.call(builder.field(builder.field(builder.use("r1"), "rows"), "at"), builder.number(0)),
                    "columns",
                ),
                3,
            )
        ),
        check(column_is("r1", 0, 0, "1")),
        check(column_null("r1", 0, 1)),
        check(column_is("r1", 0, 2, "hé")),
        check(same(builder.field(builder.use("r1"), "tag"), "SELECT 1")),
        builder.let("r2", call("query", builder.use("c"), text("s_q2"))),
        check(same(builder.field(builder.use("r2"), "tag"), "INSERT 0 2")),
        check(length_is(builder.field(builder.use("r2"), "fields"), 0)),
        check(length_is(builder.field(builder.use("r2"), "rows"), 0)),
        builder.let("r3", call("query", builder.use("c"), text("s_q3"))),
        check(length_is(builder.field(builder.use("r3"), "rows"), 2)),
        check(column_is("r3", 1, 0, "2")),
        check(column_is("r3", 1, 1, "y")),
        *server_error(
            "syntax", builder.sequence(builder.let("__r4", call("query", builder.use("c"), text("s_q4")))), SYNTAX_ERROR
        ),
        check(builder.use("syntax")),
        builder.let("r5", call("query", builder.use("c"), text("s_q5"))),
        check(column_is("r5", 0, 0, "2")),
        builder.let("r7", call("query", builder.use("c"), text("s_q6"))),
        check(length_is(builder.field(builder.use("r7"), "fields"), 2)),
        check(
            same(
                builder.field(
                    builder.call(builder.field(builder.field(builder.use("r7"), "fields"), "at"), builder.number(1)),
                    "name",
                ),
                "c",
            )
        ),
        check(length_is(builder.field(builder.use("r7"), "rows"), 1)),
        check(
            length_is(
                builder.field(
                    builder.call(builder.field(builder.field(builder.use("r7"), "rows"), "at"), builder.number(0)),
                    "columns",
                ),
                2,
            )
        ),
        check(column_is("r7", 0, 0, "2")),
        check(column_is("r7", 0, 1, "3")),
        check(same(builder.field(builder.use("r7"), "tag"), "SELECT 1")),
        call("close", builder.use("c")),
    )
    password = builder.sequence(
        builder.let("c2", call("connect", text("s_path"), text("s_pwuser"), text("s_db"), text("s_secret"))),
        builder.let("r6", call("query", builder.use("c2"), text("s_q5"))),
        check(length_is(builder.field(builder.use("r6"), "rows"), 1)),
        call("close", builder.use("c2")),
    )
    wrong = builder.sequence(
        *server_error(
            "password",
            builder.sequence(
                builder.let("__c3", call("connect", text("s_path"), text("s_pwuser"), text("s_db"), text("s_wrong")))
            ),
            INVALID_PASSWORD,
        ),
        check(builder.use("password")),
    )
    # `wrong` is one expected-error try and a check: nothing in it throws past a catch, so it is not guarded
    return app.finish([guarded(trusted), guarded(password), wrong])
