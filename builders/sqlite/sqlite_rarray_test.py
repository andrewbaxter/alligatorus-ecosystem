"""sqlite-rarray-test.atz: an llvm app checking sqlite-rarray-3.51.atz against an in-memory database: rusqlite's
`test_array_module` (the integers 1 to 4 read back in order through `select value from rarray(?1)`, the array's
reference count 2 while bound and 1 once the binding is cleared), then arrays of reals, texts (with the empty text),
NULLs, blobs (with the empty blob) and mixed elements read back with their types, the empty array, the `rowid`
column, `x in rarray(?1)` in a where clause, a parameter holding no array and a table with no array argument (no
rows), and one array bound to two statements. The exit status is the number of failed checks, or 100 plus the code
of an exception no check expected.
"""

from ..llvm.app import fails_check, llvm_setup, main_func
from ..root_mode import APP, root_mode_finish
from .sqlite import FILE
from .sqlite_rarray import FILE as RARRAY_FILE

TEXTS = [
    ("s_mem", ":memory:"),
    ("s_value", "select value from rarray(?1)"),
    (
        "s_typed",
        "select value, case typeof(value) when 'integer' then 1 when 'real' then 2 when 'text' then 3"
        " when 'blob' then 4 else 5 end from rarray(?1)",
    ),
    ("s_rowid", "select rowid, value from rarray(?1)"),
    ("s_bare", "select value from rarray"),
    (
        "s_schema",
        "create table t (id integer primary key, name text not null);"
        "insert into t (name) values ('a'), ('b'), ('c'), ('d'), ('e');",
    ),
    ("s_in", "select name from t where id in rarray(?1) order by id"),
    ("s_ab", "ab"),
    ("s_xyz", "xyz"),
    ("s_empty", ""),
]


def module(builder, mode=APP):
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("sq", builder.import_local("sqlite", FILE)))
    top.append(builder.let("rarray", builder.import_local("sqlite", RARRAY_FILE)))
    top.append(builder.let("ra", builder.call(builder.field(builder.use("rarray"), "module"), builder.use("ll"))))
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

    def array_table_call(name, *arguments):
        return builder.call(
            builder.lower(builder.field(builder.use("rarray"), name)),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    def array_module_call(name, *arguments):
        return builder.call(
            builder.lower(builder.field(builder.use("ra"), name)),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    check = fails_check(builder)

    def typed(statement, type_name):
        """Checks `typeof` of the row's value is `type_name`: column 1 of `s_typed` is its datatype code."""
        return check(
            builder.equal(call("column_int64", builder.use(statement), i32(1)), sqlite_field("type_" + type_name))
        )

    def bytes_are(received, value):
        """Checks, one per byte and the length, that the bytes `received` (bound) are the text `value`."""
        raw = value.encode()
        lens = [check(builder.equal(builder.field(builder.use(received), "len"), builder.number(len(raw))))]
        return lens + [
            check(
                builder.equal(
                    builder.call(builder.field(builder.use(received), "at"), builder.number(i)), builder.number(byte)
                )
            )
            for i, byte in enumerate(raw)
        ]

    database = builder.use("db")
    checks = [
        builder.let("db", call("open", text("s_mem"), sqlite_field("open_readwrite"))),
        array_module_call("register", database),
        # rusqlite's test_array_module
        builder.let("ints_v", array_table_call("values_new", builder.tuple())),
        *[array_table_call("push_int64", builder.use("ints_v"), i64(value)) for value in [1, 2, 3, 4]],
        builder.let(
            "ints", array_table_call("new", builder.call(builder.field(builder.use("ints_v"), "move"), builder.tuple()))
        ),
        check(builder.equal(array_table_call("len", builder.use("ints")), builder.number(4))),
        check(builder.equal(array_table_call("refs", builder.use("ints")), builder.number(1))),
        builder.let("st", call("prepare", database, text("s_value"))),
        array_module_call("bind_array", builder.use("st"), i32(1), builder.use("ints")),
        check(builder.equal(array_table_call("refs", builder.use("ints")), builder.number(2))),
    ]
    for value in [1, 2, 3, 4]:
        checks += [
            check(call("step", builder.use("st"))),
            check(builder.equal(call("column_int64", builder.use("st"), i32(0)), builder.number(value))),
        ]
    checks += [
        check(builder.not_(call("step", builder.use("st")))),
        # a rerun reads the same rows
        call("reset", builder.use("st")),
        check(call("step", builder.use("st"))),
        check(builder.equal(call("column_int64", builder.use("st"), i32(0)), builder.number(1))),
        call("reset", builder.use("st")),
        call("clear_bindings", builder.use("st")),
        check(builder.equal(array_table_call("refs", builder.use("ints")), builder.number(1))),
        # with no array bound (NULL), and with a parameter holding an integer: no rows
        check(builder.not_(call("step", builder.use("st")))),
        call("reset", builder.use("st")),
        call("bind_int64", builder.use("st"), i32(1), i64(7)),
        check(builder.not_(call("step", builder.use("st")))),
        # no array argument: no rows
        builder.let("bare", call("prepare", database, text("s_bare"))),
        check(builder.not_(call("step", builder.use("bare")))),
        # reals
        builder.let("reals_v", array_table_call("values_new", builder.tuple())),
        array_table_call(
            "push_double",
            builder.use("reals_v"),
            builder.module_builder.as_(builder.number(1.5), builder.field(builder.lower(builder.use("llvm")), "f64")),
        ),
        array_table_call(
            "push_double",
            builder.use("reals_v"),
            builder.module_builder.as_(builder.number(-2.25), builder.field(builder.lower(builder.use("llvm")), "f64")),
        ),
        builder.let(
            "reals",
            array_table_call("new", builder.call(builder.field(builder.use("reals_v"), "move"), builder.tuple())),
        ),
        builder.let("sr", call("prepare", database, text("s_typed"))),
        array_module_call("bind_array", builder.use("sr"), i32(1), builder.use("reals")),
        check(call("step", builder.use("sr"))),
        check(builder.equal(call("column_type", builder.use("sr"), i32(0)), sqlite_field("type_float"))),
        check(builder.equal(call("column_double", builder.use("sr"), i32(0)), builder.number(1.5))),
        typed("sr", "float"),
        check(call("step", builder.use("sr"))),
        check(builder.equal(call("column_double", builder.use("sr"), i32(0)), builder.number(-2.25))),
        check(builder.not_(call("step", builder.use("sr")))),
        # texts, the empty one included
        builder.let("texts_v", array_table_call("values_new", builder.tuple())),
        array_table_call("push_text", builder.use("texts_v"), text("s_ab")),
        array_table_call("push_text", builder.use("texts_v"), text("s_empty")),
        builder.let(
            "texts",
            array_table_call("new", builder.call(builder.field(builder.use("texts_v"), "move"), builder.tuple())),
        ),
        builder.let("stx", call("prepare", database, text("s_typed"))),
        array_module_call("bind_array", builder.use("stx"), i32(1), builder.use("texts")),
        check(call("step", builder.use("stx"))),
        builder.let("t0", call("column_text", builder.use("stx"), i32(0))),
        *bytes_are("t0", "ab"),
        typed("stx", "text"),
        check(call("step", builder.use("stx"))),
        check(builder.equal(call("column_type", builder.use("stx"), i32(0)), sqlite_field("type_text"))),
        check(builder.equal(builder.field(call("column_text", builder.use("stx"), i32(0)), "len"), builder.number(0))),
        check(builder.not_(call("step", builder.use("stx")))),
        # NULLs
        builder.let("nulls_v", array_table_call("values_new", builder.tuple())),
        array_table_call("push_null", builder.use("nulls_v")),
        array_table_call("push_null", builder.use("nulls_v")),
        builder.let(
            "nulls",
            array_table_call("new", builder.call(builder.field(builder.use("nulls_v"), "move"), builder.tuple())),
        ),
        builder.let("sn", call("prepare", database, text("s_typed"))),
        array_module_call("bind_array", builder.use("sn"), i32(1), builder.use("nulls")),
        check(call("step", builder.use("sn"))),
        check(builder.equal(call("column_type", builder.use("sn"), i32(0)), sqlite_field("type_null"))),
        typed("sn", "null"),
        check(call("step", builder.use("sn"))),
        check(builder.equal(call("column_type", builder.use("sn"), i32(0)), sqlite_field("type_null"))),
        check(builder.not_(call("step", builder.use("sn")))),
        # blobs, the empty one included
        builder.let("blobs_v", array_table_call("values_new", builder.tuple())),
        array_table_call("push_blob", builder.use("blobs_v"), text("s_xyz")),
        array_table_call("push_blob", builder.use("blobs_v"), text("s_empty")),
        builder.let(
            "blobs",
            array_table_call("new", builder.call(builder.field(builder.use("blobs_v"), "move"), builder.tuple())),
        ),
        builder.let("sb", call("prepare", database, text("s_typed"))),
        array_module_call("bind_array", builder.use("sb"), i32(1), builder.use("blobs")),
        check(call("step", builder.use("sb"))),
        check(builder.equal(call("column_type", builder.use("sb"), i32(0)), sqlite_field("type_blob"))),
        builder.let("b0", call("column_blob", builder.use("sb"), i32(0))),
        *bytes_are("b0", "xyz"),
        typed("sb", "blob"),
        check(call("step", builder.use("sb"))),
        check(builder.equal(call("column_type", builder.use("sb"), i32(0)), sqlite_field("type_blob"))),
        check(builder.equal(builder.field(call("column_blob", builder.use("sb"), i32(0)), "len"), builder.number(0))),
        check(builder.not_(call("step", builder.use("sb")))),
        # mixed elements, in order
        builder.let("mixed_v", array_table_call("values_new", builder.tuple())),
        array_table_call("push_int64", builder.use("mixed_v"), i64(-9)),
        array_table_call("push_text", builder.use("mixed_v"), text("s_xyz")),
        array_table_call("push_null", builder.use("mixed_v")),
        array_table_call(
            "push_double",
            builder.use("mixed_v"),
            builder.module_builder.as_(builder.number(0.5), builder.field(builder.lower(builder.use("llvm")), "f64")),
        ),
        array_table_call("push_blob", builder.use("mixed_v"), text("s_ab")),
        builder.let(
            "mixed",
            array_table_call("new", builder.call(builder.field(builder.use("mixed_v"), "move"), builder.tuple())),
        ),
        check(builder.equal(array_table_call("len", builder.use("mixed")), builder.number(5))),
        builder.let("sm", call("prepare", database, text("s_typed"))),
        array_module_call("bind_array", builder.use("sm"), i32(1), builder.use("mixed")),
        check(call("step", builder.use("sm"))),
        check(builder.equal(call("column_int64", builder.use("sm"), i32(0)), builder.number(-9))),
        typed("sm", "integer"),
        check(call("step", builder.use("sm"))),
        typed("sm", "text"),
        check(call("step", builder.use("sm"))),
        typed("sm", "null"),
        check(call("step", builder.use("sm"))),
        typed("sm", "float"),
        check(call("step", builder.use("sm"))),
        typed("sm", "blob"),
        check(builder.not_(call("step", builder.use("sm")))),
        # the empty array
        builder.let("none_v", array_table_call("values_new", builder.tuple())),
        builder.let(
            "none", array_table_call("new", builder.call(builder.field(builder.use("none_v"), "move"), builder.tuple()))
        ),
        check(builder.equal(array_table_call("len", builder.use("none")), builder.number(0))),
        builder.let("se", call("prepare", database, text("s_value"))),
        array_module_call("bind_array", builder.use("se"), i32(1), builder.use("none")),
        check(builder.not_(call("step", builder.use("se")))),
        # rowid counts from 1
        builder.let("sid", call("prepare", database, text("s_rowid"))),
        array_module_call("bind_array", builder.use("sid"), i32(1), builder.use("reals")),
        check(call("step", builder.use("sid"))),
        check(builder.equal(call("column_int64", builder.use("sid"), i32(0)), builder.number(1))),
        check(call("step", builder.use("sid"))),
        check(builder.equal(call("column_int64", builder.use("sid"), i32(0)), builder.number(2))),
        check(builder.equal(call("column_double", builder.use("sid"), i32(1)), builder.number(-2.25))),
        check(builder.not_(call("step", builder.use("sid")))),
        # one array bound to two statements: two more references
        check(builder.equal(array_table_call("refs", builder.use("reals")), builder.number(3))),
        # in a where clause
        call("exec", database, text("s_schema")),
        builder.let("keys_v", array_table_call("values_new", builder.tuple())),
        array_table_call("push_int64", builder.use("keys_v"), i64(4)),
        array_table_call("push_int64", builder.use("keys_v"), i64(2)),
        array_table_call("push_int64", builder.use("keys_v"), i64(9)),
        builder.let(
            "keys", array_table_call("new", builder.call(builder.field(builder.use("keys_v"), "move"), builder.tuple()))
        ),
        builder.let("sin", call("prepare", database, text("s_in"))),
        array_module_call("bind_array", builder.use("sin"), i32(1), builder.use("keys")),
        check(call("step", builder.use("sin"))),
        builder.let("n0", call("column_text", builder.use("sin"), i32(0))),
        check(
            builder.equal(builder.call(builder.field(builder.use("n0"), "at"), builder.number(0)), builder.number(98))
        ),
        check(call("step", builder.use("sin"))),
        builder.let("n1", call("column_text", builder.use("sin"), i32(0))),
        check(
            builder.equal(builder.call(builder.field(builder.use("n1"), "at"), builder.number(0)), builder.number(100))
        ),
        check(builder.not_(call("step", builder.use("sin")))),
    ]
    body = builder.sequence(
        builder.let("fails", i32(0)),
        builder.module_builder.try_catch_finally(
            builder.sequence(*checks),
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
