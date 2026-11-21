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


def module(e, mode=APP):
    top = []
    llvm_setup(e, top)
    top.append(e.let("sq", e.import_local("sqlite", FILE)))
    top.append(e.let("rarray", e.import_local("sqlite", RARRAY_FILE)))
    top.append(e.let("ra", e.call(e.fld(e.v("rarray"), "module"), e.v("ll"))))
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

    def ra(name, *args):
        return e.call(e.lower(e.fld(e.v("rarray"), name)), args[0] if len(args) == 1 else e.tup(*args))

    def rm(name, *args):
        return e.call(e.lower(e.fld(e.v("ra"), name)), args[0] if len(args) == 1 else e.tup(*args))

    check = fails_check(e)

    def typed(st, type_name):
        """Checks `typeof` of the row's value is `type_name`: column 1 of `s_typed` is its datatype code."""
        return check(e.eq(call("column_int64", e.v(st), i32(1)), sq("type_" + type_name)))

    def bytes_are(got, value):
        """Checks, one per byte and the length, that the bytes `got` (bound) are the text `value`."""
        raw = value.encode()
        lens = [check(e.eq(e.fld(e.v(got), "len"), e.n(len(raw))))]
        return lens + [check(e.eq(e.call(e.fld(e.v(got), "at"), e.n(i)), e.n(b))) for i, b in enumerate(raw)]

    db = e.v("db")
    checks = [
        e.let("db", call("open", text("s_mem"), sq("open_readwrite"))),
        rm("register", db),
        # rusqlite's test_array_module
        e.let("ints_v", ra("values_new", e.tup())),
        *[ra("push_int64", e.v("ints_v"), i64(n)) for n in [1, 2, 3, 4]],
        e.let("ints", ra("new", e.call(e.fld(e.v("ints_v"), "move"), e.tup()))),
        check(e.eq(ra("len", e.v("ints")), e.n(4))),
        check(e.eq(ra("refs", e.v("ints")), e.n(1))),
        e.let("st", call("prepare", db, text("s_value"))),
        rm("bind_array", e.v("st"), i32(1), e.v("ints")),
        check(e.eq(ra("refs", e.v("ints")), e.n(2))),
    ]
    for n in [1, 2, 3, 4]:
        checks += [check(call("step", e.v("st"))), check(e.eq(call("column_int64", e.v("st"), i32(0)), e.n(n)))]
    checks += [
        check(e.not_(call("step", e.v("st")))),
        # a rerun reads the same rows
        call("reset", e.v("st")),
        check(call("step", e.v("st"))),
        check(e.eq(call("column_int64", e.v("st"), i32(0)), e.n(1))),
        call("reset", e.v("st")),
        call("clear_bindings", e.v("st")),
        check(e.eq(ra("refs", e.v("ints")), e.n(1))),
        # with no array bound (NULL), and with a parameter holding an integer: no rows
        check(e.not_(call("step", e.v("st")))),
        call("reset", e.v("st")),
        call("bind_int64", e.v("st"), i32(1), i64(7)),
        check(e.not_(call("step", e.v("st")))),
        # no array argument: no rows
        e.let("bare", call("prepare", db, text("s_bare"))),
        check(e.not_(call("step", e.v("bare")))),
        # reals
        e.let("reals_v", ra("values_new", e.tup())),
        ra("push_double", e.v("reals_v"), e.mb.as_(e.n(1.5), e.fld(e.lower(e.v("llvm")), "f64"))),
        ra("push_double", e.v("reals_v"), e.mb.as_(e.n(-2.25), e.fld(e.lower(e.v("llvm")), "f64"))),
        e.let("reals", ra("new", e.call(e.fld(e.v("reals_v"), "move"), e.tup()))),
        e.let("sr", call("prepare", db, text("s_typed"))),
        rm("bind_array", e.v("sr"), i32(1), e.v("reals")),
        check(call("step", e.v("sr"))),
        check(e.eq(call("column_type", e.v("sr"), i32(0)), sq("type_float"))),
        check(e.eq(call("column_double", e.v("sr"), i32(0)), e.n(1.5))),
        typed("sr", "float"),
        check(call("step", e.v("sr"))),
        check(e.eq(call("column_double", e.v("sr"), i32(0)), e.n(-2.25))),
        check(e.not_(call("step", e.v("sr")))),
        # texts, the empty one included
        e.let("texts_v", ra("values_new", e.tup())),
        ra("push_text", e.v("texts_v"), text("s_ab")),
        ra("push_text", e.v("texts_v"), text("s_empty")),
        e.let("texts", ra("new", e.call(e.fld(e.v("texts_v"), "move"), e.tup()))),
        e.let("stx", call("prepare", db, text("s_typed"))),
        rm("bind_array", e.v("stx"), i32(1), e.v("texts")),
        check(call("step", e.v("stx"))),
        e.let("t0", call("column_text", e.v("stx"), i32(0))),
        *bytes_are("t0", "ab"),
        typed("stx", "text"),
        check(call("step", e.v("stx"))),
        check(e.eq(call("column_type", e.v("stx"), i32(0)), sq("type_text"))),
        check(e.eq(e.fld(call("column_text", e.v("stx"), i32(0)), "len"), e.n(0))),
        check(e.not_(call("step", e.v("stx")))),
        # NULLs
        e.let("nulls_v", ra("values_new", e.tup())),
        ra("push_null", e.v("nulls_v")),
        ra("push_null", e.v("nulls_v")),
        e.let("nulls", ra("new", e.call(e.fld(e.v("nulls_v"), "move"), e.tup()))),
        e.let("sn", call("prepare", db, text("s_typed"))),
        rm("bind_array", e.v("sn"), i32(1), e.v("nulls")),
        check(call("step", e.v("sn"))),
        check(e.eq(call("column_type", e.v("sn"), i32(0)), sq("type_null"))),
        typed("sn", "null"),
        check(call("step", e.v("sn"))),
        check(e.eq(call("column_type", e.v("sn"), i32(0)), sq("type_null"))),
        check(e.not_(call("step", e.v("sn")))),
        # blobs, the empty one included
        e.let("blobs_v", ra("values_new", e.tup())),
        ra("push_blob", e.v("blobs_v"), text("s_xyz")),
        ra("push_blob", e.v("blobs_v"), text("s_empty")),
        e.let("blobs", ra("new", e.call(e.fld(e.v("blobs_v"), "move"), e.tup()))),
        e.let("sb", call("prepare", db, text("s_typed"))),
        rm("bind_array", e.v("sb"), i32(1), e.v("blobs")),
        check(call("step", e.v("sb"))),
        check(e.eq(call("column_type", e.v("sb"), i32(0)), sq("type_blob"))),
        e.let("b0", call("column_blob", e.v("sb"), i32(0))),
        *bytes_are("b0", "xyz"),
        typed("sb", "blob"),
        check(call("step", e.v("sb"))),
        check(e.eq(call("column_type", e.v("sb"), i32(0)), sq("type_blob"))),
        check(e.eq(e.fld(call("column_blob", e.v("sb"), i32(0)), "len"), e.n(0))),
        check(e.not_(call("step", e.v("sb")))),
        # mixed elements, in order
        e.let("mixed_v", ra("values_new", e.tup())),
        ra("push_int64", e.v("mixed_v"), i64(-9)),
        ra("push_text", e.v("mixed_v"), text("s_xyz")),
        ra("push_null", e.v("mixed_v")),
        ra("push_double", e.v("mixed_v"), e.mb.as_(e.n(0.5), e.fld(e.lower(e.v("llvm")), "f64"))),
        ra("push_blob", e.v("mixed_v"), text("s_ab")),
        e.let("mixed", ra("new", e.call(e.fld(e.v("mixed_v"), "move"), e.tup()))),
        check(e.eq(ra("len", e.v("mixed")), e.n(5))),
        e.let("sm", call("prepare", db, text("s_typed"))),
        rm("bind_array", e.v("sm"), i32(1), e.v("mixed")),
        check(call("step", e.v("sm"))),
        check(e.eq(call("column_int64", e.v("sm"), i32(0)), e.n(-9))),
        typed("sm", "integer"),
        check(call("step", e.v("sm"))),
        typed("sm", "text"),
        check(call("step", e.v("sm"))),
        typed("sm", "null"),
        check(call("step", e.v("sm"))),
        typed("sm", "float"),
        check(call("step", e.v("sm"))),
        typed("sm", "blob"),
        check(e.not_(call("step", e.v("sm")))),
        # the empty array
        e.let("none_v", ra("values_new", e.tup())),
        e.let("none", ra("new", e.call(e.fld(e.v("none_v"), "move"), e.tup()))),
        check(e.eq(ra("len", e.v("none")), e.n(0))),
        e.let("se", call("prepare", db, text("s_value"))),
        rm("bind_array", e.v("se"), i32(1), e.v("none")),
        check(e.not_(call("step", e.v("se")))),
        # rowid counts from 1
        e.let("sid", call("prepare", db, text("s_rowid"))),
        rm("bind_array", e.v("sid"), i32(1), e.v("reals")),
        check(call("step", e.v("sid"))),
        check(e.eq(call("column_int64", e.v("sid"), i32(0)), e.n(1))),
        check(call("step", e.v("sid"))),
        check(e.eq(call("column_int64", e.v("sid"), i32(0)), e.n(2))),
        check(e.eq(call("column_double", e.v("sid"), i32(1)), e.n(-2.25))),
        check(e.not_(call("step", e.v("sid")))),
        # one array bound to two statements: two more references
        check(e.eq(ra("refs", e.v("reals")), e.n(3))),
        # in a where clause
        call("exec", db, text("s_schema")),
        e.let("keys_v", ra("values_new", e.tup())),
        ra("push_int64", e.v("keys_v"), i64(4)),
        ra("push_int64", e.v("keys_v"), i64(2)),
        ra("push_int64", e.v("keys_v"), i64(9)),
        e.let("keys", ra("new", e.call(e.fld(e.v("keys_v"), "move"), e.tup()))),
        e.let("sin", call("prepare", db, text("s_in"))),
        rm("bind_array", e.v("sin"), i32(1), e.v("keys")),
        check(call("step", e.v("sin"))),
        e.let("n0", call("column_text", e.v("sin"), i32(0))),
        check(e.eq(e.call(e.fld(e.v("n0"), "at"), e.n(0)), e.n(98))),
        check(call("step", e.v("sin"))),
        e.let("n1", call("column_text", e.v("sin"), i32(0))),
        check(e.eq(e.call(e.fld(e.v("n1"), "at"), e.n(0)), e.n(100))),
        check(e.not_(call("step", e.v("sin")))),
    ]
    body = e.seq(
        e.let("fails", i32(0)),
        e.mb.try_catch_finally(
            e.seq(*checks),
            ("err", lo("t_i32"), e.mb.set(e.v("fails"), e.mb.operator_add(e.v("err"), e.n(100)))),
            None,
        ),
        e.ret(e.v("fails")),
    )
    top.append(main_func(e, "ll", "main_fn_t", body))
    top.append(root_mode_finish(mode, e, e.v("platform"), e.v("ll")))
    return top
