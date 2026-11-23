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

    def lo(name):
        return builder.lower(builder.use(name))

    def sq(name):
        return builder.lower(builder.field(builder.use("sq"), name))

    def i32(n):
        return builder.module_builder.as_(builder.number(n), lo("t_i32"))

    def i64(n):
        return builder.module_builder.as_(builder.number(n), lo("t_i64"))

    def text(name):
        return builder.module_builder.as_(builder.call(lo(name), builder.tuple()), sq("bytes_of"))

    def call(name, *args):
        return builder.call(sq(name), args[0] if len(args) == 1 else builder.tuple(*args))

    def ra(name, *args):
        return builder.call(
            builder.lower(builder.field(builder.use("rarray"), name)),
            args[0] if len(args) == 1 else builder.tuple(*args),
        )

    def rm(name, *args):
        return builder.call(
            builder.lower(builder.field(builder.use("ra"), name)), args[0] if len(args) == 1 else builder.tuple(*args)
        )

    check = fails_check(builder)

    def typed(st, type_name):
        """Checks `typeof` of the row's value is `type_name`: column 1 of `s_typed` is its datatype code."""
        return check(builder.equal(call("column_int64", builder.use(st), i32(1)), sq("type_" + type_name)))

    def bytes_are(got, value):
        """Checks, one per byte and the length, that the bytes `got` (bound) are the text `value`."""
        raw = value.encode()
        lens = [check(builder.equal(builder.field(builder.use(got), "len"), builder.number(len(raw))))]
        return lens + [
            check(
                builder.equal(builder.call(builder.field(builder.use(got), "at"), builder.number(i)), builder.number(b))
            )
            for i, b in enumerate(raw)
        ]

    db = builder.use("db")
    checks = [
        builder.let("db", call("open", text("s_mem"), sq("open_readwrite"))),
        rm("register", db),
        # rusqlite's test_array_module
        builder.let("ints_v", ra("values_new", builder.tuple())),
        *[ra("push_int64", builder.use("ints_v"), i64(n)) for n in [1, 2, 3, 4]],
        builder.let("ints", ra("new", builder.call(builder.field(builder.use("ints_v"), "move"), builder.tuple()))),
        check(builder.equal(ra("len", builder.use("ints")), builder.number(4))),
        check(builder.equal(ra("refs", builder.use("ints")), builder.number(1))),
        builder.let("st", call("prepare", db, text("s_value"))),
        rm("bind_array", builder.use("st"), i32(1), builder.use("ints")),
        check(builder.equal(ra("refs", builder.use("ints")), builder.number(2))),
    ]
    for n in [1, 2, 3, 4]:
        checks += [
            check(call("step", builder.use("st"))),
            check(builder.equal(call("column_int64", builder.use("st"), i32(0)), builder.number(n))),
        ]
    checks += [
        check(builder.not_(call("step", builder.use("st")))),
        # a rerun reads the same rows
        call("reset", builder.use("st")),
        check(call("step", builder.use("st"))),
        check(builder.equal(call("column_int64", builder.use("st"), i32(0)), builder.number(1))),
        call("reset", builder.use("st")),
        call("clear_bindings", builder.use("st")),
        check(builder.equal(ra("refs", builder.use("ints")), builder.number(1))),
        # with no array bound (NULL), and with a parameter holding an integer: no rows
        check(builder.not_(call("step", builder.use("st")))),
        call("reset", builder.use("st")),
        call("bind_int64", builder.use("st"), i32(1), i64(7)),
        check(builder.not_(call("step", builder.use("st")))),
        # no array argument: no rows
        builder.let("bare", call("prepare", db, text("s_bare"))),
        check(builder.not_(call("step", builder.use("bare")))),
        # reals
        builder.let("reals_v", ra("values_new", builder.tuple())),
        ra(
            "push_double",
            builder.use("reals_v"),
            builder.module_builder.as_(builder.number(1.5), builder.field(builder.lower(builder.use("llvm")), "f64")),
        ),
        ra(
            "push_double",
            builder.use("reals_v"),
            builder.module_builder.as_(builder.number(-2.25), builder.field(builder.lower(builder.use("llvm")), "f64")),
        ),
        builder.let("reals", ra("new", builder.call(builder.field(builder.use("reals_v"), "move"), builder.tuple()))),
        builder.let("sr", call("prepare", db, text("s_typed"))),
        rm("bind_array", builder.use("sr"), i32(1), builder.use("reals")),
        check(call("step", builder.use("sr"))),
        check(builder.equal(call("column_type", builder.use("sr"), i32(0)), sq("type_float"))),
        check(builder.equal(call("column_double", builder.use("sr"), i32(0)), builder.number(1.5))),
        typed("sr", "float"),
        check(call("step", builder.use("sr"))),
        check(builder.equal(call("column_double", builder.use("sr"), i32(0)), builder.number(-2.25))),
        check(builder.not_(call("step", builder.use("sr")))),
        # texts, the empty one included
        builder.let("texts_v", ra("values_new", builder.tuple())),
        ra("push_text", builder.use("texts_v"), text("s_ab")),
        ra("push_text", builder.use("texts_v"), text("s_empty")),
        builder.let("texts", ra("new", builder.call(builder.field(builder.use("texts_v"), "move"), builder.tuple()))),
        builder.let("stx", call("prepare", db, text("s_typed"))),
        rm("bind_array", builder.use("stx"), i32(1), builder.use("texts")),
        check(call("step", builder.use("stx"))),
        builder.let("t0", call("column_text", builder.use("stx"), i32(0))),
        *bytes_are("t0", "ab"),
        typed("stx", "text"),
        check(call("step", builder.use("stx"))),
        check(builder.equal(call("column_type", builder.use("stx"), i32(0)), sq("type_text"))),
        check(builder.equal(builder.field(call("column_text", builder.use("stx"), i32(0)), "len"), builder.number(0))),
        check(builder.not_(call("step", builder.use("stx")))),
        # NULLs
        builder.let("nulls_v", ra("values_new", builder.tuple())),
        ra("push_null", builder.use("nulls_v")),
        ra("push_null", builder.use("nulls_v")),
        builder.let("nulls", ra("new", builder.call(builder.field(builder.use("nulls_v"), "move"), builder.tuple()))),
        builder.let("sn", call("prepare", db, text("s_typed"))),
        rm("bind_array", builder.use("sn"), i32(1), builder.use("nulls")),
        check(call("step", builder.use("sn"))),
        check(builder.equal(call("column_type", builder.use("sn"), i32(0)), sq("type_null"))),
        typed("sn", "null"),
        check(call("step", builder.use("sn"))),
        check(builder.equal(call("column_type", builder.use("sn"), i32(0)), sq("type_null"))),
        check(builder.not_(call("step", builder.use("sn")))),
        # blobs, the empty one included
        builder.let("blobs_v", ra("values_new", builder.tuple())),
        ra("push_blob", builder.use("blobs_v"), text("s_xyz")),
        ra("push_blob", builder.use("blobs_v"), text("s_empty")),
        builder.let("blobs", ra("new", builder.call(builder.field(builder.use("blobs_v"), "move"), builder.tuple()))),
        builder.let("sb", call("prepare", db, text("s_typed"))),
        rm("bind_array", builder.use("sb"), i32(1), builder.use("blobs")),
        check(call("step", builder.use("sb"))),
        check(builder.equal(call("column_type", builder.use("sb"), i32(0)), sq("type_blob"))),
        builder.let("b0", call("column_blob", builder.use("sb"), i32(0))),
        *bytes_are("b0", "xyz"),
        typed("sb", "blob"),
        check(call("step", builder.use("sb"))),
        check(builder.equal(call("column_type", builder.use("sb"), i32(0)), sq("type_blob"))),
        check(builder.equal(builder.field(call("column_blob", builder.use("sb"), i32(0)), "len"), builder.number(0))),
        check(builder.not_(call("step", builder.use("sb")))),
        # mixed elements, in order
        builder.let("mixed_v", ra("values_new", builder.tuple())),
        ra("push_int64", builder.use("mixed_v"), i64(-9)),
        ra("push_text", builder.use("mixed_v"), text("s_xyz")),
        ra("push_null", builder.use("mixed_v")),
        ra(
            "push_double",
            builder.use("mixed_v"),
            builder.module_builder.as_(builder.number(0.5), builder.field(builder.lower(builder.use("llvm")), "f64")),
        ),
        ra("push_blob", builder.use("mixed_v"), text("s_ab")),
        builder.let("mixed", ra("new", builder.call(builder.field(builder.use("mixed_v"), "move"), builder.tuple()))),
        check(builder.equal(ra("len", builder.use("mixed")), builder.number(5))),
        builder.let("sm", call("prepare", db, text("s_typed"))),
        rm("bind_array", builder.use("sm"), i32(1), builder.use("mixed")),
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
        builder.let("none_v", ra("values_new", builder.tuple())),
        builder.let("none", ra("new", builder.call(builder.field(builder.use("none_v"), "move"), builder.tuple()))),
        check(builder.equal(ra("len", builder.use("none")), builder.number(0))),
        builder.let("se", call("prepare", db, text("s_value"))),
        rm("bind_array", builder.use("se"), i32(1), builder.use("none")),
        check(builder.not_(call("step", builder.use("se")))),
        # rowid counts from 1
        builder.let("sid", call("prepare", db, text("s_rowid"))),
        rm("bind_array", builder.use("sid"), i32(1), builder.use("reals")),
        check(call("step", builder.use("sid"))),
        check(builder.equal(call("column_int64", builder.use("sid"), i32(0)), builder.number(1))),
        check(call("step", builder.use("sid"))),
        check(builder.equal(call("column_int64", builder.use("sid"), i32(0)), builder.number(2))),
        check(builder.equal(call("column_double", builder.use("sid"), i32(1)), builder.number(-2.25))),
        check(builder.not_(call("step", builder.use("sid")))),
        # one array bound to two statements: two more references
        check(builder.equal(ra("refs", builder.use("reals")), builder.number(3))),
        # in a where clause
        call("exec", db, text("s_schema")),
        builder.let("keys_v", ra("values_new", builder.tuple())),
        ra("push_int64", builder.use("keys_v"), i64(4)),
        ra("push_int64", builder.use("keys_v"), i64(2)),
        ra("push_int64", builder.use("keys_v"), i64(9)),
        builder.let("keys", ra("new", builder.call(builder.field(builder.use("keys_v"), "move"), builder.tuple()))),
        builder.let("sin", call("prepare", db, text("s_in"))),
        rm("bind_array", builder.use("sin"), i32(1), builder.use("keys")),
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
                lo("t_i32"),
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
