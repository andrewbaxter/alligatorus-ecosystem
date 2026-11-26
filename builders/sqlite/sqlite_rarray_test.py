"""sqlite_rarray_test.atz: an llvm app checking sqlite_rarray_3_51.atz against an in-memory database: rusqlite's
`test_array_module` (the integers 1 to 4 read back in order through `select value from rarray(?1)`, the array's
reference count 2 while bound and 1 once the binding is cleared), then arrays of reals, texts (with the empty text),
NULLs, blobs (with the empty blob) and mixed elements read back with their types, the empty array, the `rowid`
column, `x in rarray(?1)` in a where clause, a parameter holding no array and a table with no array argument (no
rows), and one array bound to two statements. The exit status is the number of failed checks, or 100 plus the code
of an exception no check expected.
"""

from ..llvm.app import fails_check, llvm_setup, main_function
from ..root_mode import APP, root_mode_finish
from .sqlite import FILE
from .sqlite_rarray import FILE as RARRAY_FILE

TEXTS = [
    ("string_memory", ":memory:"),
    ("string_value", "select value from rarray(?1)"),
    (
        "string_typed",
        "select value, case typeof(value) when 'integer' then 1 when 'real' then 2 when 'text' then 3"
        " when 'blob' then 4 else 5 end from rarray(?1)",
    ),
    ("string_rowid", "select rowid, value from rarray(?1)"),
    ("string_bare", "select value from rarray"),
    (
        "string_schema",
        "create table t (id integer primary key, name text not null);"
        "insert into t (name) values ('a'), ('b'), ('c'), ('d'), ('e');",
    ),
    ("string_in", "select name from t where id in rarray(?1) order by id"),
    ("string_ab", "ab"),
    ("string_xyz", "xyz"),
    ("string_empty", ""),
]


def module(builder, mode=APP):
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("sqlite", builder.import_local("sqlite", FILE)))
    top.append(builder.let("rarray", builder.import_local("sqlite", RARRAY_FILE)))
    top.append(
        builder.let(
            "rarray_module", builder.call(builder.field(builder.use("rarray"), "module"), builder.use("llvm_module"))
        )
    )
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

    def array_table_call(name, *arguments):
        return builder.call(
            builder.lower(builder.field(builder.use("rarray"), name)),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    def array_module_call(name, *arguments):
        return builder.call(
            builder.lower(builder.field(builder.use("rarray_module"), name)),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    check = fails_check(builder)

    def typed(statement, type_name):
        """Checks `typeof` of the row's value is `type_name`: column 1 of `string_typed` is its datatype code."""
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

    database = builder.use("database")
    checks = [
        builder.let("database", call("open", text("string_memory"), sqlite_field("open_readwrite"))),
        array_module_call("register", database),
        # rusqlite's test_array_module
        builder.let("integers_values", array_table_call("values_new", builder.tuple())),
        *[array_table_call("push_int64", builder.use("integers_values"), i64(value)) for value in [1, 2, 3, 4]],
        builder.let(
            "integers",
            array_table_call(
                "new", builder.call(builder.field(builder.use("integers_values"), "move"), builder.tuple())
            ),
        ),
        check(builder.equal(array_table_call("len", builder.use("integers")), builder.number(4))),
        check(builder.equal(array_table_call("reference_count", builder.use("integers")), builder.number(1))),
        builder.let("statement", call("prepare", database, text("string_value"))),
        array_module_call("bind_array", builder.use("statement"), i32(1), builder.use("integers")),
        check(builder.equal(array_table_call("reference_count", builder.use("integers")), builder.number(2))),
    ]
    for value in [1, 2, 3, 4]:
        checks += [
            check(call("step", builder.use("statement"))),
            check(builder.equal(call("column_int64", builder.use("statement"), i32(0)), builder.number(value))),
        ]
    checks += [
        check(builder.not_(call("step", builder.use("statement")))),
        # a rerun reads the same rows
        call("reset", builder.use("statement")),
        check(call("step", builder.use("statement"))),
        check(builder.equal(call("column_int64", builder.use("statement"), i32(0)), builder.number(1))),
        call("reset", builder.use("statement")),
        call("clear_bindings", builder.use("statement")),
        check(builder.equal(array_table_call("reference_count", builder.use("integers")), builder.number(1))),
        # with no array bound (NULL), and with a parameter holding an integer: no rows
        check(builder.not_(call("step", builder.use("statement")))),
        call("reset", builder.use("statement")),
        call("bind_int64", builder.use("statement"), i32(1), i64(7)),
        check(builder.not_(call("step", builder.use("statement")))),
        # no array argument: no rows
        builder.let("bare", call("prepare", database, text("string_bare"))),
        check(builder.not_(call("step", builder.use("bare")))),
        # reals
        builder.let("reals_values", array_table_call("values_new", builder.tuple())),
        array_table_call(
            "push_double",
            builder.use("reals_values"),
            builder.module_builder.as_(builder.number(1.5), builder.field(builder.lower(builder.use("llvm")), "f64")),
        ),
        array_table_call(
            "push_double",
            builder.use("reals_values"),
            builder.module_builder.as_(builder.number(-2.25), builder.field(builder.lower(builder.use("llvm")), "f64")),
        ),
        builder.let(
            "reals",
            array_table_call("new", builder.call(builder.field(builder.use("reals_values"), "move"), builder.tuple())),
        ),
        builder.let("statement_reals", call("prepare", database, text("string_typed"))),
        array_module_call("bind_array", builder.use("statement_reals"), i32(1), builder.use("reals")),
        check(call("step", builder.use("statement_reals"))),
        check(builder.equal(call("column_type", builder.use("statement_reals"), i32(0)), sqlite_field("type_float"))),
        check(builder.equal(call("column_double", builder.use("statement_reals"), i32(0)), builder.number(1.5))),
        typed("statement_reals", "float"),
        check(call("step", builder.use("statement_reals"))),
        check(builder.equal(call("column_double", builder.use("statement_reals"), i32(0)), builder.number(-2.25))),
        check(builder.not_(call("step", builder.use("statement_reals")))),
        # texts, the empty one included
        builder.let("texts_values", array_table_call("values_new", builder.tuple())),
        array_table_call("push_text", builder.use("texts_values"), text("string_ab")),
        array_table_call("push_text", builder.use("texts_values"), text("string_empty")),
        builder.let(
            "texts",
            array_table_call("new", builder.call(builder.field(builder.use("texts_values"), "move"), builder.tuple())),
        ),
        builder.let("statement_texts", call("prepare", database, text("string_typed"))),
        array_module_call("bind_array", builder.use("statement_texts"), i32(1), builder.use("texts")),
        check(call("step", builder.use("statement_texts"))),
        builder.let("text_first", call("column_text", builder.use("statement_texts"), i32(0))),
        *bytes_are("text_first", "ab"),
        typed("statement_texts", "text"),
        check(call("step", builder.use("statement_texts"))),
        check(builder.equal(call("column_type", builder.use("statement_texts"), i32(0)), sqlite_field("type_text"))),
        check(
            builder.equal(
                builder.field(call("column_text", builder.use("statement_texts"), i32(0)), "len"), builder.number(0)
            )
        ),
        check(builder.not_(call("step", builder.use("statement_texts")))),
        # NULLs
        builder.let("nulls_values", array_table_call("values_new", builder.tuple())),
        array_table_call("push_null", builder.use("nulls_values")),
        array_table_call("push_null", builder.use("nulls_values")),
        builder.let(
            "nulls",
            array_table_call("new", builder.call(builder.field(builder.use("nulls_values"), "move"), builder.tuple())),
        ),
        builder.let("statement_nulls", call("prepare", database, text("string_typed"))),
        array_module_call("bind_array", builder.use("statement_nulls"), i32(1), builder.use("nulls")),
        check(call("step", builder.use("statement_nulls"))),
        check(builder.equal(call("column_type", builder.use("statement_nulls"), i32(0)), sqlite_field("type_null"))),
        typed("statement_nulls", "null"),
        check(call("step", builder.use("statement_nulls"))),
        check(builder.equal(call("column_type", builder.use("statement_nulls"), i32(0)), sqlite_field("type_null"))),
        check(builder.not_(call("step", builder.use("statement_nulls")))),
        # blobs, the empty one included
        builder.let("blobs_values", array_table_call("values_new", builder.tuple())),
        array_table_call("push_blob", builder.use("blobs_values"), text("string_xyz")),
        array_table_call("push_blob", builder.use("blobs_values"), text("string_empty")),
        builder.let(
            "blobs",
            array_table_call("new", builder.call(builder.field(builder.use("blobs_values"), "move"), builder.tuple())),
        ),
        builder.let("statement_blobs", call("prepare", database, text("string_typed"))),
        array_module_call("bind_array", builder.use("statement_blobs"), i32(1), builder.use("blobs")),
        check(call("step", builder.use("statement_blobs"))),
        check(builder.equal(call("column_type", builder.use("statement_blobs"), i32(0)), sqlite_field("type_blob"))),
        builder.let("blob_first", call("column_blob", builder.use("statement_blobs"), i32(0))),
        *bytes_are("blob_first", "xyz"),
        typed("statement_blobs", "blob"),
        check(call("step", builder.use("statement_blobs"))),
        check(builder.equal(call("column_type", builder.use("statement_blobs"), i32(0)), sqlite_field("type_blob"))),
        check(
            builder.equal(
                builder.field(call("column_blob", builder.use("statement_blobs"), i32(0)), "len"), builder.number(0)
            )
        ),
        check(builder.not_(call("step", builder.use("statement_blobs")))),
        # mixed elements, in order
        builder.let("mixed_values", array_table_call("values_new", builder.tuple())),
        array_table_call("push_int64", builder.use("mixed_values"), i64(-9)),
        array_table_call("push_text", builder.use("mixed_values"), text("string_xyz")),
        array_table_call("push_null", builder.use("mixed_values")),
        array_table_call(
            "push_double",
            builder.use("mixed_values"),
            builder.module_builder.as_(builder.number(0.5), builder.field(builder.lower(builder.use("llvm")), "f64")),
        ),
        array_table_call("push_blob", builder.use("mixed_values"), text("string_ab")),
        builder.let(
            "mixed",
            array_table_call("new", builder.call(builder.field(builder.use("mixed_values"), "move"), builder.tuple())),
        ),
        check(builder.equal(array_table_call("len", builder.use("mixed")), builder.number(5))),
        builder.let("statement_mixed", call("prepare", database, text("string_typed"))),
        array_module_call("bind_array", builder.use("statement_mixed"), i32(1), builder.use("mixed")),
        check(call("step", builder.use("statement_mixed"))),
        check(builder.equal(call("column_int64", builder.use("statement_mixed"), i32(0)), builder.number(-9))),
        typed("statement_mixed", "integer"),
        check(call("step", builder.use("statement_mixed"))),
        typed("statement_mixed", "text"),
        check(call("step", builder.use("statement_mixed"))),
        typed("statement_mixed", "null"),
        check(call("step", builder.use("statement_mixed"))),
        typed("statement_mixed", "float"),
        check(call("step", builder.use("statement_mixed"))),
        typed("statement_mixed", "blob"),
        check(builder.not_(call("step", builder.use("statement_mixed")))),
        # the empty array
        builder.let("none_values", array_table_call("values_new", builder.tuple())),
        builder.let(
            "none",
            array_table_call("new", builder.call(builder.field(builder.use("none_values"), "move"), builder.tuple())),
        ),
        check(builder.equal(array_table_call("len", builder.use("none")), builder.number(0))),
        builder.let("statement_empty", call("prepare", database, text("string_value"))),
        array_module_call("bind_array", builder.use("statement_empty"), i32(1), builder.use("none")),
        check(builder.not_(call("step", builder.use("statement_empty")))),
        # rowid counts from 1
        builder.let("statement_rowid", call("prepare", database, text("string_rowid"))),
        array_module_call("bind_array", builder.use("statement_rowid"), i32(1), builder.use("reals")),
        check(call("step", builder.use("statement_rowid"))),
        check(builder.equal(call("column_int64", builder.use("statement_rowid"), i32(0)), builder.number(1))),
        check(call("step", builder.use("statement_rowid"))),
        check(builder.equal(call("column_int64", builder.use("statement_rowid"), i32(0)), builder.number(2))),
        check(builder.equal(call("column_double", builder.use("statement_rowid"), i32(1)), builder.number(-2.25))),
        check(builder.not_(call("step", builder.use("statement_rowid")))),
        # one array bound to two statements: two more references
        check(builder.equal(array_table_call("reference_count", builder.use("reals")), builder.number(3))),
        # in a where clause
        call("exec", database, text("string_schema")),
        builder.let("keys_values", array_table_call("values_new", builder.tuple())),
        array_table_call("push_int64", builder.use("keys_values"), i64(4)),
        array_table_call("push_int64", builder.use("keys_values"), i64(2)),
        array_table_call("push_int64", builder.use("keys_values"), i64(9)),
        builder.let(
            "keys",
            array_table_call("new", builder.call(builder.field(builder.use("keys_values"), "move"), builder.tuple())),
        ),
        builder.let("statement_in", call("prepare", database, text("string_in"))),
        array_module_call("bind_array", builder.use("statement_in"), i32(1), builder.use("keys")),
        check(call("step", builder.use("statement_in"))),
        builder.let("name_first", call("column_text", builder.use("statement_in"), i32(0))),
        check(
            builder.equal(
                builder.call(builder.field(builder.use("name_first"), "at"), builder.number(0)), builder.number(98)
            )
        ),
        check(call("step", builder.use("statement_in"))),
        builder.let("name_second", call("column_text", builder.use("statement_in"), i32(0))),
        check(
            builder.equal(
                builder.call(builder.field(builder.use("name_second"), "at"), builder.number(0)), builder.number(100)
            )
        ),
        check(builder.not_(call("step", builder.use("statement_in")))),
    ]
    body = builder.sequence(
        builder.let("fails", i32(0)),
        builder.module_builder.try_catch_finally(
            builder.sequence(*checks),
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
