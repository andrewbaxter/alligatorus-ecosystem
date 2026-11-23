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

from ..llvm.app import fails_check, llvm_setup, main_func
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


def module(builder, mode=APP):
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("sq", builder.import_local("sqlite", FILE)))
    top.append(builder.let("t_i64", builder.field(builder.use("llvm"), "i64")))
    top.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    for name, text in TEXTS:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "cstr_dep"),
                    builder.record(
                        builder.entry("name", builder.string(name)), builder.entry("text", builder.string(text))
                    ),
                ),
            )
        )

    def lowered(name):
        return builder.lower(builder.use(name))

    def sqlite_field(name):
        return builder.lower(builder.field(builder.use("sq"), name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lowered("t_i32"))

    def i64(value):
        return builder.module_builder.as_(builder.number(value), lowered("t_i64"))

    def text(name):
        return builder.module_builder.as_(builder.call(lowered(name), builder.tuple()), sqlite_field("bytes_of"))

    def call(name, *arguments):
        return builder.call(sqlite_field(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def caught(name, body_):
        """`name` bound to the code `body_` throws, or -1 when it throws none."""
        return builder.let(
            name,
            builder.module_builder.try_catch_finally(
                builder.sequence(body_, builder.return_(i32(-1))), ("err", lowered("t_i32"), builder.use("err")), None
            ),
        )

    check = fails_check(builder)
    if mode in TRAPS:
        one = builder.use("one")
        reads = {
            "before": [call("column_int64", one, i32(0))],
            "done": [
                check(call("step", one)),
                check(builder.not_(call("step", one))),
                call("column_int64", one, i32(0)),
            ],
            "index": [check(call("step", one)), call("column_int64", one, i32(1))],
            "name": [call("column_name", one, i32(1))],
        }[mode]
        checks = builder.sequence(
            builder.let("db", call("open", text("s_mem"), sqlite_field("open_readwrite"))),
            builder.let("one", call("prepare", builder.use("db"), text("s_one"))),
            *reads[:-1],
            builder.let("read", reads[-1]),
        )
        mode = APP
    else:
        checks = _checks(builder, call, caught, check, text, sqlite_field, i32, i64)
    body = builder.sequence(
        builder.let("fails", i32(0)),
        builder.module_builder.try_catch_finally(
            checks,
            (
                "err",
                lowered("t_i32"),
                builder.module_builder.set(
                    builder.use("fails"), builder.module_builder.operator_add(builder.use("err"), builder.number(100))
                ),
            ),
            None,
        ),
        builder.return_(builder.use("fails")),
    )
    top.append(main_func(builder, "ll", "main_fn_t", body))
    top.append(root_mode_finish(mode, builder, builder.use("platform"), builder.use("ll")))
    return top


def _checks(builder, call, caught, check, text, sqlite_field, i32, i64):
    """The checks of the main app (statements over `fails`)."""
    database = builder.use("db")
    insert = builder.use("ins")
    select = builder.use("sel")
    return builder.sequence(
        builder.let(
            "db",
            call(
                "open",
                text("s_mem"),
                builder.module_builder.operator_add(sqlite_field("open_readwrite"), sqlite_field("open_create")),
            ),
        ),
        call("busy_timeout", database, i32(100)),
        call("exec", database, text("s_schema")),
        check(builder.equal(call("last_insert_rowid", database), builder.number(1))),
        # inserts: text, real and blob parameters; then NULL, the empty text and the empty blob
        builder.let("ins", call("prepare", database, text("s_insert"))),
        check(builder.equal(call("bind_parameter_count", insert), builder.number(3))),
        call("bind_text", insert, i32(1), text("s_alpha")),
        call(
            "bind_double",
            insert,
            i32(2),
            builder.module_builder.as_(builder.number(1.5), builder.field(builder.lower(builder.use("llvm")), "f64")),
        ),
        call("bind_blob", insert, i32(3), text("s_blob")),
        check(builder.not_(call("step", insert))),
        check(builder.equal(call("last_insert_rowid", database), builder.number(2))),
        check(builder.equal(call("changes", database), builder.number(1))),
        call("reset", insert),
        call("clear_bindings", insert),
        call("bind_text", insert, i32(1), text("s_empty")),
        call("bind_null", insert, i32(2)),
        call("bind_blob", insert, i32(3), text("s_empty")),
        check(builder.not_(call("step", insert))),
        check(builder.equal(call("last_insert_rowid", database), builder.number(3))),
        call("reset", insert),
        # the unique name: the insert throws the constraint code, and the statement runs again after a reset
        call("bind_text", insert, i32(1), text("s_alpha")),
        caught("dup", call("step", insert)),
        check(builder.equal(builder.use("dup"), sqlite_field("result_constraint"))),
        call("reset", insert),
        # the query: rows from id 2 on
        builder.let("sel", call("prepare", database, text("s_select"))),
        call("bind_int64", select, i32(1), i64(2)),
        check(builder.equal(call("column_count", select), builder.number(4))),
        builder.let("cname", call("column_name", select, i32(1))),
        check(builder.equal(builder.field(builder.use("cname"), "len"), builder.number(4))),
        check(
            builder.equal(
                builder.call(builder.field(builder.use("cname"), "at"), builder.number(0)), builder.number(110)
            )
        ),
        check(call("step", select)),
        check(builder.equal(call("column_int64", select, i32(0)), builder.number(2))),
        check(builder.equal(call("column_type", select, i32(1)), sqlite_field("type_text"))),
        builder.let("name", call("column_text", select, i32(1))),
        check(builder.equal(builder.field(builder.use("name"), "len"), builder.number(5))),
        check(
            builder.equal(builder.call(builder.field(builder.use("name"), "at"), builder.number(0)), builder.number(97))
        ),
        check(
            builder.equal(builder.call(builder.field(builder.use("name"), "at"), builder.number(4)), builder.number(97))
        ),
        check(builder.equal(call("column_type", select, i32(2)), sqlite_field("type_float"))),
        check(builder.equal(call("column_double", select, i32(2)), builder.number(1.5))),
        check(builder.equal(call("column_type", select, i32(3)), sqlite_field("type_blob"))),
        builder.let("blob", call("column_blob", select, i32(3))),
        check(builder.equal(builder.field(builder.use("blob"), "len"), builder.number(3))),
        check(
            builder.equal(builder.call(builder.field(builder.use("blob"), "at"), builder.number(2)), builder.number(99))
        ),
        check(call("step", select)),
        check(builder.equal(call("column_int64", select, i32(0)), builder.number(3))),
        check(builder.equal(call("column_type", select, i32(1)), sqlite_field("type_text"))),
        check(builder.equal(builder.field(call("column_text", select, i32(1)), "len"), builder.number(0))),
        check(builder.equal(call("column_type", select, i32(2)), sqlite_field("type_null"))),
        check(builder.equal(call("column_type", select, i32(3)), sqlite_field("type_blob"))),
        check(builder.equal(builder.field(call("column_blob", select, i32(3)), "len"), builder.number(0))),
        check(builder.not_(call("step", select))),
        # a rerun after reset keeps the binding
        call("reset", select),
        check(call("step", select)),
        check(builder.equal(call("column_int64", select, i32(0)), builder.number(2))),
        call("reset", select),
        caught("range", call("bind_int64", select, i32(9), i64(1))),
        check(builder.equal(builder.use("range"), sqlite_field("result_range"))),
        # a named parameter
        builder.let("named", call("prepare", database, text("s_named"))),
        builder.let("vi", call("bind_parameter_index", builder.use("named"), text("s_named_v"))),
        check(builder.equal(call("bind_parameter_index", builder.use("named"), text("s_alpha")), builder.number(0))),
        check(
            builder.equal(call("bind_parameter_index", builder.use("named"), text("s_named_nul")), builder.number(0))
        ),
        check(builder.equal(builder.use("vi"), builder.number(1))),
        call("bind_int64", builder.use("named"), builder.use("vi"), i64(41)),
        check(call("step", builder.use("named"))),
        check(builder.equal(call("column_int64", builder.use("named"), i32(0)), builder.number(42))),
        # changes counts the rows the update changed
        call("exec", database, text("s_update")),
        check(builder.equal(call("changes", database), builder.number(2))),
        # failures: SQL that does not parse, a database that cannot be opened, an exec failing midway
        caught("bad", builder.let("st", call("prepare", database, text("s_bad")))),
        check(builder.equal(builder.use("bad"), sqlite_field("result_error"))),
        check(builder.not_(builder.equal(builder.field(call("errmsg", database), "len"), builder.number(0)))),
        check(
            builder.not_(
                builder.equal(builder.field(call("errstr", sqlite_field("result_busy")), "len"), builder.number(0))
            )
        ),
        caught("missing", builder.let("db2", call("open", text("s_missing"), sqlite_field("open_readwrite")))),
        check(builder.equal(builder.use("missing"), sqlite_field("result_cantopen"))),
        caught("nul", builder.let("db3", call("open", text("s_mem_nul"), sqlite_field("open_readwrite")))),
        check(builder.equal(builder.use("nul"), sqlite_field("result_cantopen"))),
        caught("half", call("exec", database, text("s_half"))),
        check(builder.equal(builder.use("half"), sqlite_field("result_constraint"))),
        builder.let("count", call("prepare", database, text("s_count"))),
        check(call("step", builder.use("count"))),
        check(builder.equal(call("column_int64", builder.use("count"), i32(0)), builder.number(1))),
    )
