"""sqlite-test.atz: an llvm app checking sqlite-3.51.atz against an in-memory database: a schema made by `exec` (several
statements in one text), rows inserted through one prepared statement with text, real, blob, NULL, empty text and
empty blob parameters, read back through a query with a numbered parameter (values, types, the column name, a rerun
after `reset`), a named parameter, `changes` and `last_insert_rowid`, and the failures a caller catches as the thrown
result code: SQL that does not parse (with `errmsg`), a unique constraint, a parameter index out of range, a
database that cannot be opened (a missing directory, a path holding a NUL byte), a failing statement in the middle
of an `exec` (the ones before it ran). The exit status is the number of failed checks, or 100 plus the code of an
exception no check expected.

sqlite-trap-<case>.atz: apps reading a column SQLite leaves undefined, which must trap (status 132): `before` reads
before the first `step`, `done` after `step` yields false, `index` past the row's last column, `name` names a column
past the statement's last.
"""

from ..apps import fails_check, func, llvm_setup
from ..root_mode import APP, root_mode_finish
from .sqlite import FILE

TRAPS = ["before", "done", "index", "name"]

TEXTS = [
    ("s_mem", ":memory:"),
    ("s_missing", "/nonexistent-sqlite-test-dir/db.sqlite"),
    (
        "s_schema",
        "create table t (id integer primary key, name text not null unique, score real, data blob);\n"
        "-- a comment between statements\n"
        "insert into t (name) values ('seed');  ",
    ),
    ("s_insert", "insert into t (name, score, data) values (?, ?, ?)"),
    ("s_select", "select id, name, score, data from t where id >= ?1 order by id"),
    ("s_named", "select :v + 1"),
    ("s_named_v", ":v"),
    ("s_named_nul", ":v\0"),
    ("s_mem_nul", ":memory:\0x"),
    ("s_one", "select 1"),
    ("s_update", "update t set score = 2.0 where id > 1"),
    ("s_bad", "selec 1"),
    ("s_half", "insert into t (name) values ('later'); insert into t (name) values ('seed'); delete from t"),
    ("s_count", "select count(*) from t where name = 'later'"),
    ("s_alpha", "alpha"),
    ("s_empty", ""),
    ("s_blob", "abc"),
]


def module(e, mode=APP):
    top = []
    llvm_setup(e, top)
    top.append(e.let("sq", e.import_local("sqlite", FILE)))
    top.append(e.let("t_i64", e.fld(e.v("llvm"), "i64")))
    top.append(
        e.let(
            "main_fn_t",
            e.call(e.fld(e.v("llvm"), "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32")))),
        )
    )
    for name, text in TEXTS:
        top.append(
            e.let(name, e.call(e.fld(e.v("llvm"), "cstr_dep"), e.rec(e.p("name", e.s(name)), e.p("text", e.s(text)))))
        )

    def lo(name):
        return e.lower(e.v(name))

    def sq(name):
        return e.lower(e.fld(e.v("sq"), name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def i64(n):
        return e.mb.as_(e.n(n), lo("t_i64"))

    def text(name):
        return e.mb.as_(e.call(lo(name), e.tup()), sq("bytes_of"))

    def call(name, *args):
        return e.call(sq(name), args[0] if len(args) == 1 else e.tup(*args))

    def caught(name, body_):
        """`name` bound to the code `body_` throws, or -1 when it throws none."""
        return e.let(
            name,
            e.mb.try_catch_finally(e.seq(body_, e.ret(i32(-1))), ("err", lo("t_i32"), e.v("err")), None),
        )

    check = fails_check(e)
    if mode in TRAPS:
        one = e.v("one")
        reads = {
            "before": [call("column_int64", one, i32(0))],
            "done": [check(call("step", one)), check(e.not_(call("step", one))), call("column_int64", one, i32(0))],
            "index": [check(call("step", one)), call("column_int64", one, i32(1))],
            "name": [call("column_name", one, i32(1))],
        }[mode]
        checks = e.seq(
            e.let("db", call("open", text("s_mem"), sq("open_readwrite"))),
            e.let("one", call("prepare", e.v("db"), text("s_one"))),
            *reads[:-1],
            e.let("read", reads[-1]),
        )
        mode = APP
    else:
        checks = _checks(e, call, caught, check, text, sq, i32, i64)
    body = e.seq(
        e.let("fails", i32(0)),
        e.mb.try_catch_finally(
            checks,
            ("err", lo("t_i32"), e.mb.set(e.v("fails"), e.mb.operator_add(e.v("err"), e.n(100)))),
            None,
        ),
        e.ret(e.v("fails")),
    )
    top.append(func(e, "llvm", "ll", "main", [], "main_fn_t", body, "export_fn"))
    top.append(root_mode_finish(mode, e, e.v("llvm"), e.v("ll")))
    return top


def _checks(e, call, caught, check, text, sq, i32, i64):
    """The checks of the main app (statements over `fails`)."""
    db = e.v("db")
    ins = e.v("ins")
    sel = e.v("sel")
    return e.seq(
        e.let("db", call("open", text("s_mem"), e.mb.operator_add(sq("open_readwrite"), sq("open_create")))),
        call("busy_timeout", db, i32(100)),
        call("exec", db, text("s_schema")),
        check(e.eq(call("last_insert_rowid", db), e.n(1))),
        # inserts: text, real and blob parameters; then NULL, the empty text and the empty blob
        e.let("ins", call("prepare", db, text("s_insert"))),
        check(e.eq(call("bind_parameter_count", ins), e.n(3))),
        call("bind_text", ins, i32(1), text("s_alpha")),
        call("bind_double", ins, i32(2), e.mb.as_(e.n(1.5), e.fld(e.lower(e.v("llvm")), "f64"))),
        call("bind_blob", ins, i32(3), text("s_blob")),
        check(e.not_(call("step", ins))),
        check(e.eq(call("last_insert_rowid", db), e.n(2))),
        check(e.eq(call("changes", db), e.n(1))),
        call("reset", ins),
        call("clear_bindings", ins),
        call("bind_text", ins, i32(1), text("s_empty")),
        call("bind_null", ins, i32(2)),
        call("bind_blob", ins, i32(3), text("s_empty")),
        check(e.not_(call("step", ins))),
        check(e.eq(call("last_insert_rowid", db), e.n(3))),
        call("reset", ins),
        # the unique name: the insert throws the constraint code, and the statement runs again after a reset
        call("bind_text", ins, i32(1), text("s_alpha")),
        caught("dup", call("step", ins)),
        check(e.eq(e.v("dup"), sq("result_constraint"))),
        call("reset", ins),
        # the query: rows from id 2 on
        e.let("sel", call("prepare", db, text("s_select"))),
        call("bind_int64", sel, i32(1), i64(2)),
        check(e.eq(call("column_count", sel), e.n(4))),
        e.let("cname", call("column_name", sel, i32(1))),
        check(e.eq(e.fld(e.v("cname"), "len"), e.n(4))),
        check(e.eq(e.call(e.fld(e.v("cname"), "at"), e.n(0)), e.n(110))),
        check(call("step", sel)),
        check(e.eq(call("column_int64", sel, i32(0)), e.n(2))),
        check(e.eq(call("column_type", sel, i32(1)), sq("type_text"))),
        e.let("name", call("column_text", sel, i32(1))),
        check(e.eq(e.fld(e.v("name"), "len"), e.n(5))),
        check(e.eq(e.call(e.fld(e.v("name"), "at"), e.n(0)), e.n(97))),
        check(e.eq(e.call(e.fld(e.v("name"), "at"), e.n(4)), e.n(97))),
        check(e.eq(call("column_type", sel, i32(2)), sq("type_float"))),
        check(e.eq(call("column_double", sel, i32(2)), e.n(1.5))),
        check(e.eq(call("column_type", sel, i32(3)), sq("type_blob"))),
        e.let("blob", call("column_blob", sel, i32(3))),
        check(e.eq(e.fld(e.v("blob"), "len"), e.n(3))),
        check(e.eq(e.call(e.fld(e.v("blob"), "at"), e.n(2)), e.n(99))),
        check(call("step", sel)),
        check(e.eq(call("column_int64", sel, i32(0)), e.n(3))),
        check(e.eq(call("column_type", sel, i32(1)), sq("type_text"))),
        check(e.eq(e.fld(call("column_text", sel, i32(1)), "len"), e.n(0))),
        check(e.eq(call("column_type", sel, i32(2)), sq("type_null"))),
        check(e.eq(call("column_type", sel, i32(3)), sq("type_blob"))),
        check(e.eq(e.fld(call("column_blob", sel, i32(3)), "len"), e.n(0))),
        check(e.not_(call("step", sel))),
        # a rerun after reset keeps the binding
        call("reset", sel),
        check(call("step", sel)),
        check(e.eq(call("column_int64", sel, i32(0)), e.n(2))),
        call("reset", sel),
        caught("range", call("bind_int64", sel, i32(9), i64(1))),
        check(e.eq(e.v("range"), sq("result_range"))),
        # a named parameter
        e.let("named", call("prepare", db, text("s_named"))),
        e.let("vi", call("bind_parameter_index", e.v("named"), text("s_named_v"))),
        check(e.eq(call("bind_parameter_index", e.v("named"), text("s_alpha")), e.n(0))),
        check(e.eq(call("bind_parameter_index", e.v("named"), text("s_named_nul")), e.n(0))),
        check(e.eq(e.v("vi"), e.n(1))),
        call("bind_int64", e.v("named"), e.v("vi"), i64(41)),
        check(call("step", e.v("named"))),
        check(e.eq(call("column_int64", e.v("named"), i32(0)), e.n(42))),
        # changes counts the rows the update changed
        call("exec", db, text("s_update")),
        check(e.eq(call("changes", db), e.n(2))),
        # failures: SQL that does not parse, a database that cannot be opened, an exec failing midway
        caught("bad", e.let("st", call("prepare", db, text("s_bad")))),
        check(e.eq(e.v("bad"), sq("result_error"))),
        check(e.not_(e.eq(e.fld(call("errmsg", db), "len"), e.n(0)))),
        check(e.not_(e.eq(e.fld(call("errstr", sq("result_busy")), "len"), e.n(0)))),
        caught("missing", e.let("db2", call("open", text("s_missing"), sq("open_readwrite")))),
        check(e.eq(e.v("missing"), sq("result_cantopen"))),
        caught("nul", e.let("db3", call("open", text("s_mem_nul"), sq("open_readwrite")))),
        check(e.eq(e.v("nul"), sq("result_cantopen"))),
        caught("half", call("exec", db, text("s_half"))),
        check(e.eq(e.v("half"), sq("result_constraint"))),
        e.let("count", call("prepare", db, text("s_count"))),
        check(call("step", e.v("count"))),
        check(e.eq(call("column_int64", e.v("count"), i32(0)), e.n(1))),
    )
