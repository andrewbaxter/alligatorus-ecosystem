"""postgres-test.atz: an llvm app checking postgres.atz against a server (tests/postgres/postgres-test.sh makes one:
the socket file `sock/.s.PGSQL.5432` under the working directory, the superuser `at` trusted, `pwuser` with the
password `secret`), exiting with the number of failed checks: a trusted connection; a query with three columns (a
number, a NULL, text) read back as fields, rows and column values, and its tag; a multi-statement query (its last tag,
no rows); the rows of a query over the table it made; a syntax error thrown as `server` with SQLSTATE 42601, the
connection usable after it; a multi-statement query of two selects, whose result is the last statement's alone (its
two fields, its one row of two columns, its tag); closing; a cleartext password connection; a wrong password thrown as
`server` with SQLSTATE 28P01."""

from ..apps import AppTest
from ..eco_mb import p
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


def module(e):
    mb = e.mb
    app = AppTest(e, "llvm")
    for prim in ["u8", "i1"]:
        app.prim(prim)
    for name, text in TEXTS:
        app.let(name, e.call(e.fld(e.v("llvm"), "cstr_dep"), e.rec(p("name", e.s(name)), p("text", e.s(text)))))
    check = app.lower()
    top = app.top
    lo = app.lo
    top.append(e.let("pg_lib", e.import_local("postgres", client.FILE)))
    top.append(
        e.let(
            "pg",
            e.call(e.fld(e.v("pg_lib"), "client"), e.call(e.fld(e.v("pg_lib"), "setup"), e.tup())),
        )
    )

    def pg(name):
        return e.lower(e.fld(e.v("pg"), name))

    def text(name):
        return mb.as_(e.call(lo(name), e.tup()), pg("bytes_of"))

    def call(name, *args):
        return e.call(pg(name), args[0] if len(args) == 1 else e.tup(*args))

    def true():
        return mb.as_(e.b(True), lo("t_i1"))

    def false():
        return mb.as_(e.b(False), lo("t_i1"))

    def u8(n):
        return mb.as_(e.n(n), lo("t_u8"))

    def same(v, data):
        """Whether the byte vec expression `v` holds `data` (bytes or text)."""
        data = data.encode() if isinstance(data, str) else data
        cond = e.eq(e.fld(v, "len"), e.n(len(data)))
        for i, b in enumerate(data):
            cond = e.if_else(cond, e.eq(e.call(e.fld(v, "at"), e.n(i)), e.n(b)), false())
        return cond

    def col(r, row, i):
        """Column `i` of row `row` of the result binding `r` (a `Column`, in place)."""
        return e.call(e.fld(e.fld(e.call(e.fld(e.fld(e.v(r), "rows"), "at"), e.n(row)), "columns"), "at"), e.n(i))

    def col_is(r, row, i, data):
        return e.match_of(col(r, row, i), "__p", None, ("null", false()), ("value", same(e.v("__p"), data)))

    def col_null(r, row, i):
        return e.match_of(col(r, row, i), "__p", None, ("null", true()), ("value", false()))

    def len_is(v, n):
        return e.eq(e.fld(v, "len"), e.n(n))

    def server_error(ok, body, sqlstate):
        """Statements: `body` must throw `server` whose field 'C' is `sqlstate`; `ok` (an i1 binding) says so. The
        fields are moved out of the error and read by popping them (an element holding a struct cannot be bound in
        place)."""
        fields = e.v("__f")
        return [
            e.let(ok, false()),
            mb.try_catch_finally(
                body,
                (
                    "__err",
                    pg("error"),
                    e.match_of(
                        e.call(e.fld(e.v("__err"), "move"), e.tup()),
                        "__p",
                        e.seq(),
                        (
                            "server",
                            e.seq(
                                e.let("__f", e.call(e.fld(e.fld(e.v("__p"), "fields"), "move"), e.tup())),
                                mb.labeled(
                                    "__pop",
                                    e.foreach(
                                        app.loop(),
                                        "_",
                                        e.match_of(
                                            e.call(e.fld(fields, "pop"), e.tup()),
                                            "__o",
                                            None,
                                            ("none", mb.return_label("__pop")),
                                            (
                                                "some",
                                                e.match_of(
                                                    e.v("__o"),
                                                    "__fv",
                                                    None,
                                                    ("end", e.seq()),
                                                    (
                                                        "field",
                                                        e.if_only(
                                                            e.eq(e.fld(e.v("__fv"), "code"), u8(ord("C"))),
                                                            mb.set(
                                                                e.v(ok), same(e.fld(e.v("__fv"), "value"), sqlstate)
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
        return mb.try_catch_finally(e.seq(body_, e.seq()), ("__e", pg("error"), e.seq(check(false()), e.seq())), None)

    trusted = e.seq(
        e.let("c", call("connect", text("s_path"), text("s_user"), text("s_db"), text("s_empty"))),
        e.let("r1", call("query", e.v("c"), text("s_q1"))),
        check(len_is(e.fld(e.v("r1"), "fields"), 3)),
        check(same(e.fld(e.call(e.fld(e.fld(e.v("r1"), "fields"), "at"), e.n(1)), "name"), "two")),
        check(len_is(e.fld(e.v("r1"), "rows"), 1)),
        check(len_is(e.fld(e.call(e.fld(e.fld(e.v("r1"), "rows"), "at"), e.n(0)), "columns"), 3)),
        check(col_is("r1", 0, 0, "1")),
        check(col_null("r1", 0, 1)),
        check(col_is("r1", 0, 2, "hé")),
        check(same(e.fld(e.v("r1"), "tag"), "SELECT 1")),
        e.let("r2", call("query", e.v("c"), text("s_q2"))),
        check(same(e.fld(e.v("r2"), "tag"), "INSERT 0 2")),
        check(len_is(e.fld(e.v("r2"), "fields"), 0)),
        check(len_is(e.fld(e.v("r2"), "rows"), 0)),
        e.let("r3", call("query", e.v("c"), text("s_q3"))),
        check(len_is(e.fld(e.v("r3"), "rows"), 2)),
        check(col_is("r3", 1, 0, "2")),
        check(col_is("r3", 1, 1, "y")),
        *server_error("syntax", e.seq(e.let("__r4", call("query", e.v("c"), text("s_q4")))), SYNTAX_ERROR),
        check(e.v("syntax")),
        e.let("r5", call("query", e.v("c"), text("s_q5"))),
        check(col_is("r5", 0, 0, "2")),
        e.let("r7", call("query", e.v("c"), text("s_q6"))),
        check(len_is(e.fld(e.v("r7"), "fields"), 2)),
        check(same(e.fld(e.call(e.fld(e.fld(e.v("r7"), "fields"), "at"), e.n(1)), "name"), "c")),
        check(len_is(e.fld(e.v("r7"), "rows"), 1)),
        check(len_is(e.fld(e.call(e.fld(e.fld(e.v("r7"), "rows"), "at"), e.n(0)), "columns"), 2)),
        check(col_is("r7", 0, 0, "2")),
        check(col_is("r7", 0, 1, "3")),
        check(same(e.fld(e.v("r7"), "tag"), "SELECT 1")),
        call("close", e.v("c")),
    )
    password = e.seq(
        e.let("c2", call("connect", text("s_path"), text("s_pwuser"), text("s_db"), text("s_secret"))),
        e.let("r6", call("query", e.v("c2"), text("s_q5"))),
        check(len_is(e.fld(e.v("r6"), "rows"), 1)),
        call("close", e.v("c2")),
    )
    wrong = e.seq(
        *server_error(
            "password",
            e.seq(e.let("__c3", call("connect", text("s_path"), text("s_pwuser"), text("s_db"), text("s_wrong")))),
            INVALID_PASSWORD,
        ),
        check(e.v("password")),
    )
    # `wrong` is one expected-error try and a check: nothing in it throws past a catch, so it is not guarded
    return app.finish([guarded(trusted), guarded(password), wrong])
