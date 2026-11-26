"""sqlite_test.atz: an llvm app checking sqlite_3_51.atz against an in-memory database: a schema made by `exec` (several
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

from ..llvm.app import fails_check, llvm_setup, main_function
from ..root_mode import APP, root_mode_finish
from .sqlite import FILE

TRAPS = ["before", "done", "index", "name"]

TEXTS = [
    ("string_memory", ":memory:"),
    ("string_missing", "/nonexistent-sqlite-test-dir/db.sqlite"),
    (
        "string_schema",
        "create table t (id integer primary key, name text not null unique, score real, data blob);\n"
        "-- a comment between statements\n"
        "insert into t (name) values ('seed');  ",
    ),
    ("string_insert", "insert into t (name, score, data) values (?, ?, ?)"),
    ("string_select", "select id, name, score, data from t where id >= ?1 order by id"),
    ("string_named", "select :v + 1"),
    ("string_named_parameter", ":v"),
    ("string_named_parameter_nul_byte", ":v\0"),
    ("string_memory_nul_byte", ":memory:\0x"),
    ("string_one", "select 1"),
    ("string_update", "update t set score = 2.0 where id > 1"),
    ("string_bad", "selec 1"),
    ("string_half", "insert into t (name) values ('later'); insert into t (name) values ('seed'); delete from t"),
    ("string_count", "select count(*) from t where name = 'later'"),
    ("string_alpha", "alpha"),
    ("string_empty", ""),
    ("string_blob", "abc"),
]


def module(builder, mode=APP):
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("sqlite", builder.import_local("sqlite", FILE)))
    top.append(builder.let("type_i64", builder.field(builder.use("llvm"), "i64")))
    top.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    for name, text in TEXTS:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "c_string_dependency"),
                    builder.record(
                        builder.entry("name", builder.string(name)), builder.entry("text", builder.string(text))
                    ),
                ),
            )
        )

    def lowered(name):
        return builder.lower(builder.use(name))

    def sqlite_field(name):
        return builder.lower(builder.field(builder.use("sqlite"), name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lowered("type_i32"))

    def i64(value):
        return builder.module_builder.as_(builder.number(value), lowered("type_i64"))

    def text(name):
        return builder.module_builder.as_(builder.call(lowered(name), builder.tuple()), sqlite_field("bytes_of"))

    def call(name, *arguments):
        return builder.call(sqlite_field(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def caught(name, body_):
        """`name` bound to the code `body_` throws, or -1 when it throws none."""
        return builder.let(
            name,
            builder.module_builder.try_catch_finally(
                builder.sequence(body_, builder.return_(i32(-1))),
                ("error", lowered("type_i32"), builder.use("error")),
                None,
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
            builder.let("database", call("open", text("string_memory"), sqlite_field("open_readwrite"))),
            builder.let("one", call("prepare", builder.use("database"), text("string_one"))),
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
                "error",
                lowered("type_i32"),
                builder.module_builder.set(
                    builder.use("fails"), builder.module_builder.operator_add(builder.use("error"), builder.number(100))
                ),
            ),
            None,
        ),
        builder.return_(builder.use("fails")),
    )
    top.append(main_function(builder, "llvm_module", "main_function_type", body))
    top.append(root_mode_finish(mode, builder, builder.use("platform"), builder.use("llvm_module")))
    return top


def _checks(builder, call, caught, check, text, sqlite_field, i32, i64):
    """The checks of the main app (statements over `fails`)."""
    database = builder.use("database")
    insert = builder.use("insert")
    select = builder.use("select")
    return builder.sequence(
        builder.let(
            "database",
            call(
                "open",
                text("string_memory"),
                builder.module_builder.operator_add(sqlite_field("open_readwrite"), sqlite_field("open_create")),
            ),
        ),
        call("busy_timeout", database, i32(100)),
        call("exec", database, text("string_schema")),
        check(builder.equal(call("last_insert_rowid", database), builder.number(1))),
        # inserts: text, real and blob parameters; then NULL, the empty text and the empty blob
        builder.let("insert", call("prepare", database, text("string_insert"))),
        check(builder.equal(call("bind_parameter_count", insert), builder.number(3))),
        call("bind_text", insert, i32(1), text("string_alpha")),
        call(
            "bind_double",
            insert,
            i32(2),
            builder.module_builder.as_(builder.number(1.5), builder.field(builder.lower(builder.use("llvm")), "f64")),
        ),
        call("bind_blob", insert, i32(3), text("string_blob")),
        check(builder.not_(call("step", insert))),
        check(builder.equal(call("last_insert_rowid", database), builder.number(2))),
        check(builder.equal(call("changes", database), builder.number(1))),
        call("reset", insert),
        call("clear_bindings", insert),
        call("bind_text", insert, i32(1), text("string_empty")),
        call("bind_null", insert, i32(2)),
        call("bind_blob", insert, i32(3), text("string_empty")),
        check(builder.not_(call("step", insert))),
        check(builder.equal(call("last_insert_rowid", database), builder.number(3))),
        call("reset", insert),
        # the unique name: the insert throws the constraint code, and the statement runs again after a reset
        call("bind_text", insert, i32(1), text("string_alpha")),
        caught("duplicate", call("step", insert)),
        check(builder.equal(builder.use("duplicate"), sqlite_field("result_constraint"))),
        call("reset", insert),
        # the query: rows from id 2 on
        builder.let("select", call("prepare", database, text("string_select"))),
        call("bind_int64", select, i32(1), i64(2)),
        check(builder.equal(call("column_count", select), builder.number(4))),
        builder.let("column_one_name", call("column_name", select, i32(1))),
        check(builder.equal(builder.field(builder.use("column_one_name"), "len"), builder.number(4))),
        check(
            builder.equal(
                builder.call(builder.field(builder.use("column_one_name"), "at"), builder.number(0)),
                builder.number(110),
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
        builder.let("named", call("prepare", database, text("string_named"))),
        builder.let(
            "parameter_index", call("bind_parameter_index", builder.use("named"), text("string_named_parameter"))
        ),
        check(
            builder.equal(call("bind_parameter_index", builder.use("named"), text("string_alpha")), builder.number(0))
        ),
        check(
            builder.equal(
                call("bind_parameter_index", builder.use("named"), text("string_named_parameter_nul_byte")),
                builder.number(0),
            )
        ),
        check(builder.equal(builder.use("parameter_index"), builder.number(1))),
        call("bind_int64", builder.use("named"), builder.use("parameter_index"), i64(41)),
        check(call("step", builder.use("named"))),
        check(builder.equal(call("column_int64", builder.use("named"), i32(0)), builder.number(42))),
        # changes counts the rows the update changed
        call("exec", database, text("string_update")),
        check(builder.equal(call("changes", database), builder.number(2))),
        # failures: SQL that does not parse, a database that cannot be opened, an exec failing midway
        caught("bad", builder.let("statement", call("prepare", database, text("string_bad")))),
        check(builder.equal(builder.use("bad"), sqlite_field("result_error"))),
        check(builder.not_(builder.equal(builder.field(call("errmsg", database), "len"), builder.number(0)))),
        check(
            builder.not_(
                builder.equal(builder.field(call("errstr", sqlite_field("result_busy")), "len"), builder.number(0))
            )
        ),
        caught(
            "missing",
            builder.let("database_missing", call("open", text("string_missing"), sqlite_field("open_readwrite"))),
        ),
        check(builder.equal(builder.use("missing"), sqlite_field("result_cantopen"))),
        caught(
            "nul_byte",
            builder.let(
                "database_nul_byte", call("open", text("string_memory_nul_byte"), sqlite_field("open_readwrite"))
            ),
        ),
        check(builder.equal(builder.use("nul_byte"), sqlite_field("result_cantopen"))),
        caught("half", call("exec", database, text("string_half"))),
        check(builder.equal(builder.use("half"), sqlite_field("result_constraint"))),
        builder.let("count", call("prepare", database, text("string_count"))),
        check(call("step", builder.use("count"))),
        check(builder.equal(call("column_int64", builder.use("count"), i32(0)), builder.number(1))),
    )
