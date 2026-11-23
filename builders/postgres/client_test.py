"""postgres-test.atz: an llvm app checking postgres.atz against a server (tests/postgres/postgres-test.sh makes one:
the socket file `sock/.s.PGSQL.5432` under the working directory, the superuser `at` trusted, `pwuser` with the
password `secret`), exiting with the number of failed checks: a trusted connection; a query with three columns (a
number, a NULL, text) read back as fields, rows and column values, and its tag; a multi-statement query (its last tag,
no rows); the rows of a query over the table it made; a syntax error thrown as `server` with SQLSTATE 42601, the
connection usable after it; a multi-statement query of two selects, whose result is the last statement's alone (its
two fields, its one row of two columns, its tag); parameterized queries (`query_params`): binary parameters of int4,
int8, text, bytea, bool and float8 and a NULL read back in binary (their bytes, the fields' type oids and binary
format), one without parameters, an insert without rows whose parameter types the server infers (oid 0), a parameter
the server refuses at Bind (SQLSTATE 22P03) and a division by zero at Execute (22012), both thrown as `server`, the
connection usable after them (another parameterized query, the table holding the inserted row); closing; a cleartext
password connection; a wrong password thrown as `server` with SQLSTATE 28P01. The checks are built by `checks` over
a harness (`Blocking` here; postgres-uv-test.atz awaits the same calls as coroutines)."""

import struct

from ..llvm.app import AppTest
from ..llvm.kit import bytes_same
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
    ("s_qp1", "select $1::int4, $2::int8, $3::text, $4::bytea, $5::bool, $6::float8, $7::int4"),
    ("s_qp2", "select 2::int4"),
    ("s_qp3", "select 1 / $1::int4"),
    ("s_qp4", "select $1::int4"),
    ("s_qp5", "insert into t values ($1, $2)"),
]
SYNTAX_ERROR = "42601"
INVALID_PASSWORD = "28P01"
INVALID_BINARY = "22P03"
DIVISION_BY_ZERO = "22012"
# type oids (pg_type)
INT4, INT8, TEXT, BYTEA, BOOL, FLOAT8 = 23, 20, 25, 17, 16, 701
# the binary parameters of `s_qp1` ((oid, bytes; None a NULL)), which the server sends back as they are
PARAMS = [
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

    def __init__(self, e, app, check):
        self.e = e
        self.app = app
        self.check = check
        self.lo = app.lo

    def pg(self, name):
        return self.e.lower(self.e.fld(self.e.v("pg"), name))

    def loop(self):
        return self.app.loop()

    def call(self, name, *args):
        e = self.e
        args = [
            e.mb.as_(e.call(self.lo(a.name), e.tup()), self.pg("bytes_of")) if isinstance(a, Text) else a for a in args
        ]
        return e.call(self.pg(name), args[0] if len(args) == 1 else e.tup(*args))


def module(e):
    app = AppTest(e)
    for prim in ["u8", "i1"]:
        app.prim(prim)
    for name, text in TEXTS:
        app.let(name, e.call(e.fld(e.v("llvm"), "cstr_dep"), e.rec(p("name", e.s(name)), p("text", e.s(text)))))
    check = app.lower()
    pg_let(e, app.top, client.FILE)
    return app.finish(checks(e, Blocking(e, app, check)))


def pg_let(e, top, file):
    """The client of the library module `file` (`pg`)."""
    top.append(e.let("pg_lib", e.import_local("postgres", file)))
    top.append(e.let("pg", e.call(e.fld(e.v("pg_lib"), "client"), e.call(e.fld(e.v("pg_lib"), "setup"), e.tup()))))


def checks(e, h):
    """The checks (statements) over the harness `h` (`Blocking`, or postgres-uv-test's): `call(name, *args)` a library
    call, `check(cond)`, `pg(name)` a library member, `lo(name)` a module binding, `loop()`."""
    mb = e.mb
    lo = h.lo
    pg = h.pg
    call = h.call
    check = h.check

    def true():
        return mb.as_(e.b(True), lo("t_i1"))

    def false():
        return mb.as_(e.b(False), lo("t_i1"))

    def u8(n):
        return mb.as_(e.n(n), lo("t_u8"))

    def same(v, data):
        return bytes_same(e, lo, v, data)

    def field(r, i):
        """Field `i` of the result binding `r` (in place)."""
        return e.call(e.fld(e.fld(e.v(r), "fields"), "at"), e.n(i))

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
                                        h.loop(),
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

    def connect(user, password):
        return call("connect", Text("s_path"), Text(user), Text("s_db"), Text(password))

    def close(c):
        return call("close", e.v(c))

    def params(name, values):
        """Statements binding `<name>_t` to the vec of the parameter type oids and `<name>_p` to the vec of the
        parameters of `values` ((oid, bytes; None a NULL))."""
        out = [
            e.let(name + "_t", e.call(pg("oids_new"), e.tup())),
            e.let(name + "_p", e.call(pg("columns_new"), e.tup())),
        ]
        for i, (oid, data) in enumerate(values):
            out.append(e.call(e.fld(e.v(name + "_t"), "push"), mb.as_(e.n(oid), lo("t_i32"))))
            if data is None:
                out.append(e.call(e.fld(e.v(name + "_p"), "push"), e.call(pg("column_null"), e.tup())))
                continue
            b = f"{name}_b{i}"
            out.append(e.let(b, e.call(pg("buf_new"), e.tup())))
            out += [e.call(e.fld(e.v(b), "push"), u8(x)) for x in data]
            out.append(e.call(e.fld(e.v(name + "_p"), "push"), e.call(pg("column_value"), e.call_m0(e.v(b), "move"))))
        return out

    def query_params(name, sql):
        """The parameterized query `sql` (a text name) over the vecs `params(name, ...)` bound."""
        return call("query_params", e.v("c"), Text(sql), e.v(name + "_t"), e.v(name + "_p"))

    trusted = e.seq(
        e.let("c", connect("s_user", "s_empty")),
        e.let("r1", call("query", e.v("c"), Text("s_q1"))),
        check(len_is(e.fld(e.v("r1"), "fields"), 3)),
        check(same(e.fld(field("r1", 1), "name"), "two")),
        check(len_is(e.fld(e.v("r1"), "rows"), 1)),
        check(len_is(e.fld(e.call(e.fld(e.fld(e.v("r1"), "rows"), "at"), e.n(0)), "columns"), 3)),
        check(col_is("r1", 0, 0, "1")),
        check(col_null("r1", 0, 1)),
        check(col_is("r1", 0, 2, "hé")),
        check(same(e.fld(e.v("r1"), "tag"), "SELECT 1")),
        e.let("r2", call("query", e.v("c"), Text("s_q2"))),
        check(same(e.fld(e.v("r2"), "tag"), "INSERT 0 2")),
        check(len_is(e.fld(e.v("r2"), "fields"), 0)),
        check(len_is(e.fld(e.v("r2"), "rows"), 0)),
        e.let("r3", call("query", e.v("c"), Text("s_q3"))),
        check(len_is(e.fld(e.v("r3"), "rows"), 2)),
        check(col_is("r3", 1, 0, "2")),
        check(col_is("r3", 1, 1, "y")),
        *server_error("syntax", e.seq(e.let("__r4", call("query", e.v("c"), Text("s_q4")))), SYNTAX_ERROR),
        check(e.v("syntax")),
        e.let("r5", call("query", e.v("c"), Text("s_q5"))),
        check(col_is("r5", 0, 0, "2")),
        e.let("r7", call("query", e.v("c"), Text("s_q6"))),
        check(len_is(e.fld(e.v("r7"), "fields"), 2)),
        check(same(e.fld(field("r7", 1), "name"), "c")),
        check(len_is(e.fld(e.v("r7"), "rows"), 1)),
        check(len_is(e.fld(e.call(e.fld(e.fld(e.v("r7"), "rows"), "at"), e.n(0)), "columns"), 2)),
        check(col_is("r7", 0, 0, "2")),
        check(col_is("r7", 0, 1, "3")),
        check(same(e.fld(e.v("r7"), "tag"), "SELECT 1")),
        # the extended query protocol: binary parameters of each type and a NULL, sent back in binary
        *params("x1", PARAMS),
        e.let("rp1", query_params("x1", "s_qp1")),
        check(len_is(e.fld(e.v("rp1"), "fields"), len(PARAMS))),
        check(e.eq(e.fld(field("rp1", 0), "type_oid"), e.n(INT4))),
        check(e.eq(e.fld(field("rp1", 5), "type_oid"), e.n(FLOAT8))),
        check(e.eq(e.fld(field("rp1", 0), "format"), e.n(BINARY))),
        check(len_is(e.fld(e.v("rp1"), "rows"), 1)),
        *[check(col_is("rp1", 0, i, data)) for i, (_, data) in enumerate(PARAMS) if data is not None],
        *[check(col_null("rp1", 0, i)) for i, (_, data) in enumerate(PARAMS) if data is None],
        check(same(e.fld(e.v("rp1"), "tag"), "SELECT 1")),
        # no parameters
        *params("x2", []),
        e.let("rp2", query_params("x2", "s_qp2")),
        check(len_is(e.fld(e.v("rp2"), "rows"), 1)),
        check(col_is("rp2", 0, 0, struct.pack(">i", 2))),
        # a statement without rows (NoData): its tag; the parameter types left to the server (oid 0)
        *params("x5", [(0, struct.pack(">i", 3)), (0, b"z")]),
        e.let("rp5", query_params("x5", "s_qp5")),
        check(same(e.fld(e.v("rp5"), "tag"), "INSERT 0 1")),
        check(len_is(e.fld(e.v("rp5"), "fields"), 0)),
        check(len_is(e.fld(e.v("rp5"), "rows"), 0)),
        # a parameter the server refuses at Bind (an int4 of 5 bytes), a failure at Execute: the connection usable
        *params("x4", [(INT4, b"\0\0\0\0\0")]),
        *server_error("bind", e.seq(e.let("__rp4", query_params("x4", "s_qp4"))), INVALID_BINARY),
        check(e.v("bind")),
        *params("x3", [(INT4, struct.pack(">i", 0))]),
        *server_error("execute", e.seq(e.let("__rp3", query_params("x3", "s_qp3"))), DIVISION_BY_ZERO),
        check(e.v("execute")),
        e.let("rp6", query_params("x2", "s_qp2")),
        check(col_is("rp6", 0, 0, struct.pack(">i", 2))),
        e.let("r8", call("query", e.v("c"), Text("s_q3"))),
        check(len_is(e.fld(e.v("r8"), "rows"), 3)),
        close("c"),
    )
    password = e.seq(
        e.let("c2", connect("s_pwuser", "s_secret")),
        e.let("r6", call("query", e.v("c2"), Text("s_q5"))),
        check(len_is(e.fld(e.v("r6"), "rows"), 1)),
        close("c2"),
    )
    wrong = e.seq(
        *server_error("password", e.seq(e.let("__c3", connect("s_pwuser", "s_wrong"))), INVALID_PASSWORD),
        check(e.v("password")),
    )
    # `wrong` is one expected-error try and a check: nothing in it throws past a catch, so it is not guarded
    return [guarded(trusted), guarded(password), wrong]
