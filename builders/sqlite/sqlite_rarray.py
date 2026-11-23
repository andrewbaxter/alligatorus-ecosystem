"""sqlite-rarray-3.51.atz: rusqlite's `rarray` virtual-table module (`rusqlite::vtab::array`, itself a port of
SQLite's carray extension) for the llvm target, over sqlite-raw-3.51.atz and sqlite-3.51.atz: a query reads the
values of an array bound as a statement parameter as rows, `select value from rarray(?1)` or
`x in rarray(?1)`.

The array is rusqlite's `Rc<Vec<Value>>`, built in two phases: `values` (vec-llvm.atz's vec of elements, each a
record `{kind, int, real, bytes}`: NULL, an integer (`i64`), a real (`f64`), a text or a blob (the bytes an owned
byte vec, copied in)) is filled, then moved into `new`, which shares it (shared-llvm.atz): `array` is the shared
owner, read-only from then on; it is freed (its elements with it) when its last owner drops. `array_ref`,
`values_ref` and `values_mut` are the borrows. A bound array is one more owner, which SQLite drops when the
statement is finalized, rebound or its bindings cleared, so an array and the statements it is bound to drop in any
order; a cursor reading one holds an owner of its own while it scans.

The module record (no target module argument: these are dependencies, `func_dep`):
- `values_new(())`: no elements, as an owned `values`.
- `push_null(vs)`, `push_int64(vs, v)` (`i64`), `push_double(vs, v)` (`f64`), `push_text(vs, b)` and
  `push_blob(vs, b)` (sqlite-3.51.atz's `bytes`, copied) append an element to `vs` (a `values_mut`); an empty text or
  blob is the empty text or blob, never NULL.
- `new(vs)`: the elements `vs` (moved) as an owned `array`.
- `len(a)` (`usize`): the number of elements; `refs(a)` (`i64`): the number of owners of the array (the bindings', one
  per statement parameter it is bound to, one per cursor reading it; rusqlite's `Rc::strong_count`, shared's
  `count`).
- `module(ll)` (`ll` the llvm module of the app) defines the virtual table's methods (C functions SQLite calls) and
  its `sqlite3_module` (a constant struct) in `ll`, and yields `{register, bind_array}`, functions of `ll`:
  `register(db)` (`db` sqlite-3.51.atz's `db_ref`) registers the eponymous-only module `rarray` on the connection
  (`sqlite3_create_module_v2`), and `bind_array(s, i, a)` (`s` a `stmt_mut`, `i` an `i32`, `a` an `array_ref`)
  binds the array to parameter `i` (`sqlite3_bind_pointer` under the pointer type `rarray`: a clone given up to
  SQLite with destructor-sys.atz's `forget`, its destructor adopting it back and dropping it); both throw the
  SQLite result code (an `i32`), `bind_array` `result_range` for an index out of range.

The table is rusqlite's: `create table x(value, pointer hidden)`, eponymous only (`xCreate` NULL, `xConnect`
declaring the table). The query planner's `xBestIndex` takes a usable `pointer = ?` constraint as the filter's one
argument (cost 1, 100 rows, index 1), else plans a full scan of nothing (cost and rows 2147483647, index 0);
`xFilter` reads the array with `sqlite3_value_pointer` under the pointer type `rarray` (a parameter holding anything
else is no array: no rows) and keeps a clone of it (released by the next `xFilter` and by `xClose`), and the cursor
yields one row per element, `rowid` from 1, `value` the element (a text or blob copied by SQLite, the empty blob as
a zero-length blob) and `pointer` NULL. The table and cursor blocks come
from `sqlite3_malloc64` (a failed allocation is `result_nomem` to SQLite); the array's from libc (its vecs and
shared block), where a failed allocation traps.
"""

from ..llvm.app import func as func_fn
from ..collections import vec
from ..eco_mb import p
from ..llvm.extern import bind_types, llvm_top
from ..memory import box, destructor
from ..target_mb import TargetLlvm, conv, errs_t, lib_func_dep, ptr_at, sys_forget, up
from . import sqlite, sqlite_raw

FILE = "sqlite-rarray-3.51.atz"

_TG = TargetLlvm()

# The module's name and the pointer type of a bound array.
NAME = "rarray"

SCHEMA = "CREATE TABLE x(value,pointer hidden)"

# Column numbers: the value, the hidden pointer argument
_COLUMN_POINTER = 1

# The element: SQLite's datatype code, the integer, the real, the text or blob bytes (an owned byte vec, empty for the
# other kinds).
_VALUE = [("kind", "t_i32"), ("int", "t_i64"), ("real", "t_f64"), ("bytes", "bytes_vec")]

# (struct, [(field, type binding)]): SQLite's table and cursor bases (the cursor with the scan's state after it: the
# row's index into the elements and the cursor's own owner of the array, a block pointer, null for none), the
# planner's structures
_STRUCTS = [
    ("sqlite3_vtab", [("pModule", "t_pv"), ("nRef", "t_i32"), ("zErrMsg", "t_pu8")]),
    ("rarray_cursor", [("pVtab", "t_pv"), ("row", "t_usize"), ("arr", "t_pv")]),
    ("sqlite3_index_constraint", [("iColumn", "t_i32"), ("op", "t_u8"), ("usable", "t_u8"), ("iTermOffset", "t_i32")]),
    ("sqlite3_index_constraint_usage", [("argvIndex", "t_i32"), ("omit", "t_u8")]),
    (
        "sqlite3_index_info",
        [
            ("nConstraint", "t_i32"),
            ("aConstraint", "t_pconstraint"),
            ("nOrderBy", "t_i32"),
            ("aOrderBy", "t_pv"),
            ("aConstraintUsage", "t_pusage"),
            ("idxNum", "t_i32"),
            ("idxStr", "t_pu8"),
            ("needToFreeIdxStr", "t_i32"),
            ("orderByConsumed", "t_i32"),
            ("estimatedCost", "t_f64"),
            ("estimatedRows", "t_i64"),
            ("idxFlags", "t_i32"),
            ("colUsed", "t_u64"),
        ],
    ),
]

# Each struct's pointer type is bound as `t_p<suffix>`, right after the struct (before the structs that refer to it).
_PTRS = {
    "sqlite3_vtab": "vtab",
    "rarray_cursor": "cursor",
    "sqlite3_index_constraint": "constraint",
    "sqlite3_index_constraint_usage": "usage",
    "sqlite3_index_info": "info",
}

# `sqlite3_module`'s methods in order (all of version 4's; the module is version 1, rusqlite's): the ones defined,
# by their function's binding, the rest NULL.
_METHODS = [
    ("xCreate", None),
    ("xConnect", "x_connect"),
    ("xBestIndex", "x_best_index"),
    ("xDisconnect", "x_disconnect"),
    ("xDestroy", None),
    ("xOpen", "x_open"),
    ("xClose", "x_close"),
    ("xFilter", "x_filter"),
    ("xNext", "x_next"),
    ("xEof", "x_eof"),
    ("xColumn", "x_column"),
    ("xRowid", "x_rowid"),
    ("xUpdate", None),
    ("xBegin", None),
    ("xSync", None),
    ("xCommit", None),
    ("xRollback", None),
    ("xFindFunction", None),
    ("xRename", None),
    ("xSavepoint", None),
    ("xRelease", None),
    ("xRollbackTo", None),
    ("xShadowName", None),
    ("xIntegrity", None),
]

# Value kinds: SQLite's fundamental datatype codes
_KINDS = {name: code for name, code in sqlite_raw.TYPES}

# The size of the table and cursor blocks, in bytes (64-bit layouts).
_VTAB_SIZE = 24
_CURSOR_SIZE = 24


def _lo(e, name, d):
    return up(e, e.v(name), d)


def _k(e, name, d):
    """The raw layer's constant `name`, `d` stages below the module."""
    return up(e, e.fld(e.v("raw"), name), d)


def _x(e, d, name, *args):
    """A call of the raw layer's extern `name`, `d` stages below the module."""
    arg = e.tup(*args) if len(args) != 1 else args[0]
    return e.call(up(e, e.fld(e.v("raw"), name), d), arg)


def _cast(e, d, value, ty):
    return conv(e, _lo(e, "ptr_cast", d), value, _lo(e, ty, d))


def _at(e, ptr, field):
    """The field `field` of the struct `ptr` points at: a place."""
    return e.fld(ptr_at(e, ptr, e.n(0)), field)


def _elem(e, ptr, index):
    """The address of element `index` of the array at the typed pointer `ptr`."""
    return e.mb.operator_add(ptr, index)


def _i32(e, d, n):
    return e.mb.as_(e.n(n), _lo(e, "t_i32", d))


def _i64(e, d, n):
    return e.mb.as_(e.n(n), _lo(e, "t_i64", d))


def _text(e, d, name):
    """The data pointer of the constant text dependency `name`."""
    return e.mb.field(e.call(_lo(e, name, d), e.tup()), e.n(0))


def _adopt(e, ptr, d):
    """The block pointer `ptr` (`ptr(void)`) of an array owner given up with `forget`, adopted back as an owner (its
    drop releases that owner's count)."""
    return e.mb.as_(e.mb.as_(ptr, _lo(e, "array_raw", d)), _lo(e, "array_own", d))


def _forget(e, owner, d):
    """The owner binding `owner` given up (destructor-sys's `forget`): its block pointer, its count with it."""
    return sys_forget(e, owner, up(e, e.fld(e.v("destructor"), "forget_key"), d))


def _values(e, h):
    """The elements (the shared vec, borrowed shared) of the array `h` (a borrow, an owner or the raw handle)."""
    return e.call(e.fld(h, "get"), e.tup())


def _value(e, kind, d, int_=None, real=None, bytes_=None):
    """An element of the kind `kind`: its integer, real and bytes (an owned byte vec), each zero or empty when not
    given."""
    return e.mb.as_(
        e.rec(
            p("kind", _i32(e, d, _KINDS[kind])),
            p("int", _i64(e, d, 0) if int_ is None else int_),
            p("real", e.mb.as_(e.n(0.0), _lo(e, "t_f64", d)) if real is None else real),
            p("bytes", e.call(_lo(e, "bytes_vec_new", d), e.tup()) if bytes_ is None else bytes_),
        ),
        _lo(e, "t_value", d),
    )


def _push(e, value, *pre):
    """The body of a push onto `vs`: `pre` statements, then `value` appended."""
    return e.seq(*pre, e.call(e.fld(e.v("vs"), "push"), value))


def _copied(e, kind):
    """The body of a push of the bytes `b` (bound) as an element of the kind `kind`: a byte vec copy of them."""
    return _push(
        e,
        _value(e, kind, 1, bytes_=e.call(e.fld(e.v("copy"), "move"), e.tup())),
        e.let("copy", e.call(_lo(e, "bytes_vec_new", 1), e.tup())),
        e.call(e.fld(e.v("copy"), "extend"), e.v("b")),
    )


def _wide(e, n, d):
    """The i32 `n` as an i64."""
    return e.call(e.fld(e.mb.as_(n, _lo(e, "t_i32", d)), "wrap"), _lo(e, "t_i64", d))


def _rowid(e, row, d):
    """The rowid (an `i64`, from 1) of the row at the element index `row` (a `usize`, under the array's length): the
    one conversion of an index to SQLite's integer, lossless (a vec's length fits an `i64`)."""
    return e.call(e.fld(e.mb.operator_add(row, e.n(1)), "wrap"), _lo(e, "t_i64", d))


def _fns(e):
    """(name, parameter names, parameter type bindings, result type binding, body): the module's dependencies."""
    fns = [
        ("push_null", ["vs"], ["values_mut"], "t_void", _push(e, _value(e, "null", 1))),
        (
            "push_int64",
            ["vs", "v"],
            ["values_mut", "t_i64"],
            "t_void",
            _push(e, _value(e, "integer", 1, int_=e.v("v"))),
        ),
        ("push_double", ["vs", "v"], ["values_mut", "t_f64"], "t_void", _push(e, _value(e, "float", 1, real=e.v("v")))),
        ("push_text", ["vs", "b"], ["values_mut", "bytes"], "t_void", _copied(e, "text")),
        ("push_blob", ["vs", "b"], ["values_mut", "bytes"], "t_void", _copied(e, "blob")),
        (
            "new",
            ["vs"],
            ["values"],
            "array",
            e.seq(e.ret(e.call(_lo(e, "array_new", 1), e.call(e.fld(e.v("vs"), "move"), e.tup())))),
        ),
        ("len", ["a"], ["array_ref"], "t_usize", e.seq(e.ret(e.fld(_values(e, e.v("a")), "len")))),
        ("refs", ["a"], ["array_ref"], "t_i64", e.seq(e.ret(_wide(e, e.call(_lo(e, "array_count", 1), e.v("a")), 1)))),
    ]
    return fns


# The methods SQLite calls, as C functions of the app's module (`module(ll)`): (binding, parameter names, parameter
# type bindings, result type binding, body), the bodies two stages below the module.
_D = 2


def _code(e, name):
    """The raw layer's result code `name` as an `i32`, in a method."""
    return e.mb.as_(_k(e, name, _D), _lo(e, "t_i32", _D))


def _ok(e):
    return e.ret(_code(e, "result_ok"))


def _methods(e):
    d = _D

    def lo(name):
        return _lo(e, name, d)

    cur = e.v("cur")

    def cursor():
        return e.let("cur", _cast(e, d, e.v("cursor"), "t_pcursor"))

    def alloc(size, out):
        """A zeroed block of `size` bytes from `sqlite3_malloc64` written to the out-parameter `out`, or
        `result_nomem` returned; binds `blk`."""
        return [
            e.let("blk", _x(e, d, "sqlite3_malloc64", e.mb.as_(e.n(size), lo("t_u64")))),
            e.if_only(e.eq(e.v("blk"), lo("null_pv")), e.ret(_code(e, "result_nomem"))),
            e.let(
                "zeroed",
                e.call(
                    up(e, e.fld(e.v("heap"), "memset"), d),
                    e.tup(e.v("blk"), _i32(e, d, 0), e.mb.as_(e.n(size), lo("t_u64"))),
                ),
            ),
            e.mb.set(ptr_at(e, e.v(out), e.n(0)), e.v("blk")),
        ]

    info = e.v("ix")
    best_index = e.seq(
        e.let("ix", _cast(e, d, e.v("info"), "t_pinfo")),
        e.let("ptr_idx", e.mb.as_(e.b(False), lo("t_i1"))),
        e.let("i", _i32(e, d, 0)),
        e.mb.labeled(
            "constraints",
            e.foreach(
                _TG.loop(e, d),
                "_",
                e.seq(
                    e.if_only(e.eq(e.v("i"), _at(e, info, "nConstraint")), e.mb.return_label("constraints")),
                    e.let("c", _elem(e, _at(e, info, "aConstraint"), e.v("i"))),
                    e.if_only(
                        e.not_(e.eq(_at(e, e.v("c"), "usable"), e.n(0))),
                        e.if_only(
                            e.eq(_at(e, e.v("c"), "op"), _k(e, "index_constraint_eq", d)),
                            e.if_only(
                                e.eq(_at(e, e.v("c"), "iColumn"), e.n(_COLUMN_POINTER)),
                                e.seq(
                                    e.mb.set(e.v("ptr_idx"), e.mb.as_(e.b(True), lo("t_i1"))),
                                    e.let("u", _elem(e, _at(e, info, "aConstraintUsage"), e.v("i"))),
                                    e.mb.set(_at(e, e.v("u"), "argvIndex"), _i32(e, d, 1)),
                                    e.mb.set(_at(e, e.v("u"), "omit"), e.mb.as_(e.n(1), lo("t_u8"))),
                                ),
                            ),
                        ),
                    ),
                    e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                ),
            ),
        ),
        e.if_else(
            e.v("ptr_idx"),
            e.seq(
                e.mb.set(_at(e, info, "estimatedCost"), e.mb.as_(e.n(1.0), lo("t_f64"))),
                e.mb.set(_at(e, info, "estimatedRows"), _i64(e, d, 100)),
                e.mb.set(_at(e, info, "idxNum"), _i32(e, d, 1)),
            ),
            e.seq(
                e.mb.set(_at(e, info, "estimatedCost"), e.mb.as_(e.n(2147483647.0), lo("t_f64"))),
                e.mb.set(_at(e, info, "estimatedRows"), _i64(e, d, 2147483647)),
                e.mb.set(_at(e, info, "idxNum"), _i32(e, d, 0)),
            ),
        ),
        _ok(e),
    )

    def held():
        """The cursor's array (its owner's raw handle), bound as `h`."""
        return e.let("h", e.mb.as_(_at(e, cur, "arr"), lo("array_raw")))

    def has_array():
        return e.not_(e.eq(_at(e, cur, "arr"), lo("null_pv")))

    def release():
        """The cursor's owner of its array (if any) dropped."""
        return e.if_only(
            has_array(),
            e.seq(e.let("__held", _adopt(e, _at(e, cur, "arr"), d)), e.mb.set(_at(e, cur, "arr"), lo("null_pv"))),
        )

    def row_len():
        """The cursor's array's length (0 for none), bound as `n`."""
        return [
            e.let("n", e.mb.as_(e.n(0), lo("t_usize"))),
            e.if_only(has_array(), e.seq(held(), e.mb.set(e.v("n"), e.fld(_values(e, e.v("h")), "len")))),
        ]

    def item(field, *more):
        """The field `field` (then each of `more`) of the cursor's row's element (`h` and `row` bound)."""
        place = e.fld(e.call(e.fld(_values(e, e.v("h")), "at"), e.v("row")), field)
        for f in more:
            place = e.fld(place, f)
        return place

    transient = conv(e, lo("int_to_ptr"), _i64(e, d, -1), lo("t_pv"))
    column = e.seq(
        cursor(),
        e.if_only(e.eq(e.v("i"), e.n(_COLUMN_POINTER)), _ok(e)),
        e.if_only(e.not_(has_array()), _ok(e)),
        held(),
        e.let("row", _at(e, cur, "row")),
        e.let("kind", item("kind")),
        e.let("blen", item("bytes", "len")),
        e.let("bdata", _cast(e, d, e.mb.field(item("bytes"), _lo(e, "vec_data_key", d)), "t_pu8")),
        e.if_only(e.eq(e.v("kind"), e.n(_KINDS["null"])), _x(e, d, "sqlite3_result_null", e.v("ctx"))),
        e.if_only(
            e.eq(e.v("kind"), e.n(_KINDS["integer"])),
            _x(e, d, "sqlite3_result_int64", e.v("ctx"), item("int")),
        ),
        e.if_only(
            e.eq(e.v("kind"), e.n(_KINDS["float"])),
            _x(e, d, "sqlite3_result_double", e.v("ctx"), item("real")),
        ),
        e.if_only(
            e.eq(e.v("kind"), e.n(_KINDS["text"])),
            e.seq(
                e.let("tdata", e.v("bdata")),
                # the empty text may have no data, which SQLite would read as NULL: it is a constant
                e.if_only(e.eq(e.v("blen"), e.n(0)), e.mb.set(e.v("tdata"), _text(e, d, "s_empty"))),
                _x(
                    e,
                    d,
                    "sqlite3_result_text64",
                    e.v("ctx"),
                    e.v("tdata"),
                    e.mb.as_(e.v("blen"), lo("t_u64")),
                    transient,
                    _k(e, "enc_utf8", d),
                ),
            ),
        ),
        e.if_only(
            e.eq(e.v("kind"), e.n(_KINDS["blob"])),
            e.if_else(
                e.eq(e.v("blen"), e.n(0)),
                _x(e, d, "sqlite3_result_zeroblob", e.v("ctx"), _i32(e, d, 0)),
                _x(
                    e,
                    d,
                    "sqlite3_result_blob64",
                    e.v("ctx"),
                    _cast(e, d, e.v("bdata"), "t_pv"),
                    e.mb.as_(e.v("blen"), lo("t_u64")),
                    transient,
                ),
            ),
        ),
        _ok(e),
    )
    return [
        (
            "x_connect",
            ["db", "aux", "argc", "argv", "pp_vtab", "err"],
            ["t_pv", "t_pv", "t_i32", "t_pv", "t_ppv", "t_pv"],
            "t_i32",
            e.seq(
                e.let("rc", _x(e, d, "sqlite3_declare_vtab", e.v("db"), _text(e, d, "s_schema"))),
                e.if_only(e.not_(e.eq(e.v("rc"), _k(e, "result_ok", d))), e.ret(e.v("rc"))),
                *alloc(_VTAB_SIZE, "pp_vtab"),
                _ok(e),
            ),
        ),
        ("x_best_index", ["vtab", "info"], ["t_pv", "t_pv"], "t_i32", best_index),
        (
            "x_disconnect",
            ["vtab"],
            ["t_pv"],
            "t_i32",
            e.seq(_x(e, d, "sqlite3_free", e.v("vtab")), _ok(e)),
        ),
        (
            "x_open",
            ["vtab", "pp_cursor"],
            ["t_pv", "t_ppv"],
            "t_i32",
            e.seq(*alloc(_CURSOR_SIZE, "pp_cursor"), _ok(e)),
        ),
        (
            "x_close",
            ["cursor"],
            ["t_pv"],
            "t_i32",
            e.seq(cursor(), release(), _x(e, d, "sqlite3_free", e.v("cursor")), _ok(e)),
        ),
        (
            "x_filter",
            ["cursor", "idx_num", "idx_str", "argc", "argv"],
            ["t_pv", "t_i32", "t_pu8", "t_i32", "t_ppv"],
            "t_i32",
            e.seq(
                cursor(),
                release(),
                # the statement's owner, borrowed for a clone of the cursor's own (rusqlite's `Rc` clone)
                e.if_only(
                    e.mb.operator_gt(e.v("idx_num"), e.n(0)),
                    e.seq(
                        e.let(
                            "bound",
                            _x(e, d, "sqlite3_value_pointer", ptr_at(e, e.v("argv"), e.n(0)), _text(e, d, "s_name")),
                        ),
                        e.if_only(
                            e.not_(e.eq(e.v("bound"), lo("null_pv"))),
                            e.seq(
                                e.let("stmt_owner", _adopt(e, e.v("bound"), d)),
                                e.let("mine", e.call(lo("array_clone"), e.v("stmt_owner"))),
                                e.mb.set(_at(e, cur, "arr"), _forget(e, e.v("mine"), d)),
                                _forget(e, e.v("stmt_owner"), d),
                            ),
                        ),
                    ),
                ),
                e.mb.set(_at(e, cur, "row"), e.mb.as_(e.n(0), lo("t_usize"))),
                _ok(e),
            ),
        ),
        (
            "x_next",
            ["cursor"],
            ["t_pv"],
            "t_i32",
            e.seq(
                cursor(),
                e.mb.set(_at(e, cur, "row"), e.mb.operator_add(_at(e, cur, "row"), e.n(1))),
                _ok(e),
            ),
        ),
        (
            "x_eof",
            ["cursor"],
            ["t_pv"],
            "t_i32",
            e.seq(
                cursor(),
                *row_len(),
                e.if_only(e.mb.operator_ge(_at(e, cur, "row"), e.v("n")), e.ret(_i32(e, d, 1))),
                e.ret(_i32(e, d, 0)),
            ),
        ),
        ("x_column", ["cursor", "ctx", "i"], ["t_pv", "t_pv", "t_i32"], "t_i32", column),
        (
            "x_rowid",
            ["cursor", "p_rowid"],
            ["t_pv", "t_pi64"],
            "t_i32",
            e.seq(cursor(), e.mb.set(ptr_at(e, e.v("p_rowid"), e.n(0)), _rowid(e, _at(e, cur, "row"), d)), _ok(e)),
        ),
        # the bound array's destructor: drops the statement's owner
        ("x_free_array", ["p"], ["t_pv"], "t_void", e.seq(e.let("__owner", _adopt(e, e.v("p"), d)))),
    ]


def _module_fn(e, x, llvm):
    """`module(ll)`: the methods and the `sqlite3_module` defined in `ll`, then `{register, bind_array}`."""

    def lo1(name):
        return _lo(e, name, 1)

    def fn_t(params, ret, throws):
        return e.call(
            e.lower(llvm("fn_throws" if throws else "fn")),
            e.rec(
                p("params", e.tup(*[lo1(t) for t in params])),
                p("ret", lo1(ret)),
                *([p("throws", lo1("t_i32"))] if throws else []),
            ),
        )

    def func(name, params, types, ret, throws, fbody):
        """Statements defining the function `name` in `ll` (`arg`) under its type `<name>_fn_t`."""
        return [
            e.let(name + "_fn_t", fn_t(types, ret, throws)),
            func_fn(e, "ll_lib", "arg", name, params, name + "_fn_t", fbody),
        ]

    d = _D

    def lo(name):
        return _lo(e, name, d)

    def throw_unless_ok():
        return e.if_only(
            e.not_(e.eq(e.v("rc"), _k(e, "result_ok", d))),
            e.call(up(e, e.fld(e.v("lib"), "throw"), d), e.v("rc")),
        )

    body = [e.let("ll_lib", e.lower(e.v("lib")))]
    for name, params, types, ret, fbody in _methods(e):
        body += func(name, params, types, ret, False, fbody)

    def init(form, *args):
        return e.call(e.lower(llvm("init_" + form)), args[0] if args else e.tup())

    fields = [init("int", e.n(1))] + [init("null") if fn is None else init("ptr", e.v(fn)) for _, fn in _METHODS]
    body.append(
        e.let(
            "module_def",
            e.call(
                e.lower(llvm("const_def")),
                e.rec(
                    p("mod", e.v("arg")),
                    p("name", e.s("rarray_module")),
                    p("ty", lo1("t_module")),
                    p("init", init("agg", e.list_new(e.lower(llvm("init_t")), *fields))),
                ),
            ),
        )
    )
    body.extend(
        func(
            "register",
            ["db"],
            ["db_ref"],
            "t_void",
            True,
            e.seq(
                e.let(
                    "rc",
                    _x(
                        e,
                        d,
                        "sqlite3_create_module_v2",
                        e.v("db"),
                        _text(e, d, "s_name"),
                        _cast(e, d, _lo(e, "module_def", 1), "t_pv"),
                        lo("null_pv"),
                        lo("null_pv"),
                    ),
                ),
                throw_unless_ok(),
            ),
        )
    )
    body.extend(
        func(
            "bind_array",
            ["s", "i", "a"],
            ["stmt_mut", "t_i32", "array_ref"],
            "t_void",
            True,
            e.seq(
                # the statement's owner, given up to SQLite, which drops it through the destructor (also when
                # binding fails)
                e.let("stmt_owner", e.call(lo("array_clone"), e.v("a"))),
                e.let("raw_a", _forget(e, e.v("stmt_owner"), d)),
                e.let(
                    "rc",
                    _x(
                        e,
                        d,
                        "sqlite3_bind_pointer",
                        e.v("s"),
                        e.v("i"),
                        e.v("raw_a"),
                        _text(e, d, "s_name"),
                        conv(e, lo("fn_to_ptr"), _lo(e, "x_free_array", 1), lo("t_pv")),
                    ),
                ),
                throw_unless_ok(),
            ),
        )
    )
    body.append(e.ret(e.rec(p("register", e.v("register")), p("bind_array", e.v("bind_array")))))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("module_b", e.def_func(e.v("d"), "sqlite_rarray.module")))
    x.append(
        e.func_impl(
            e.v("module_b"),
            llvm("mod_t"),
            e.option_type_some(e.rec(p("register", e.mb.eval_value()), p("bind_array", e.mb.eval_value()))),
            # a definition function: module code calls it, and the functions it defines throw their errors there
            e.mb.opt_some_type(errs_t(e)),
            e.stage(e.mb.seq(body)),
        )
    )
    x.append(e.finish(e.v("d")))


def module(e):
    x = []
    _TG.imports(e, x, heap=True, libs=("vec",))
    # a text or blob item's bytes go to SQLite from the vec's storage: the sys-only key (registry.py SYS_IMPORTERS)
    x.append(e.let("vec_sys", e.import_local("vec_sys", vec.FILE_SYS)))
    x.append(e.let("vec_data_key", e.fld(e.v("vec_sys"), "data_key")))
    x.append(e.let("shared", e.import_local("shared", box.FILES[box.SHARED])))
    x.append(e.let("raw", e.import_local("sqlite", sqlite_raw.FILE)))
    x.append(e.let("sq", e.import_local("sqlite", sqlite.FILE)))
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    llvm = llvm_top(e)
    x.append(e.let("llvm", e.v("lib")))
    bind_types(e, x, llvm)
    # TargetLlvm's helpers read these names
    x.append(e.let("i64", e.v("t_i64")))
    x.append(e.let("pv", e.v("t_pv")))
    for name in ["ptr_cast", "ptr_to_int", "int_to_ptr", "fn_to_ptr"]:
        x.append(e.let(name, llvm(name)))
    for name in ["bytes", "db_ref", "stmt_mut"]:
        x.append(e.let(name, e.fld(e.v("sq"), name)))
    x.append(e.let("t_ppv", e.call(llvm("ptr"), e.v("t_pv"))))
    x.append(e.let("t_pi64", e.call(llvm("ptr"), e.v("t_i64"))))
    for sname, fields in _STRUCTS:
        fs = [e.call(llvm("field"), e.rec(p("key", e.s(f)), p("ty", e.v(ft)))) for f, ft in fields]
        x.append(e.let("t_" + sname, e.call(llvm("struct"), e.rec(p("name", e.s(sname)), p("fields", e.tup(*fs))))))
        suffix = _PTRS[sname]
        x.append(e.let("t_p" + suffix, e.call(llvm("ptr"), e.v("t_" + sname))))
    module_fields = [e.call(llvm("field"), e.rec(p("key", e.s("iVersion")), p("ty", e.v("t_i32"))))]
    module_fields += [e.call(llvm("field"), e.rec(p("key", e.s(m)), p("ty", e.v("t_pv")))) for m, _ in _METHODS]
    x.append(
        e.let(
            "t_module",
            e.call(llvm("struct"), e.rec(p("name", e.s("sqlite3_module")), p("fields", e.tup(*module_fields)))),
        )
    )
    for name, ty in [("null_pv", "t_pv")]:
        x.append(e.let(name, e.call(llvm("ref_fn"), e.rec(p("ref", e.s("null")), p("ty", e.v(ty))))))
    for name, text in [("empty", ""), ("name", NAME), ("schema", SCHEMA)]:
        x.append(
            e.let("s_" + name, e.call(llvm("cstr_dep"), e.rec(p("name", e.s("rarray_" + name)), p("text", e.s(text)))))
        )
    # the elements: a byte vec per text or blob, a vec of the elements built up, then shared as the array
    x.append(e.let("bytes_vec_r", e.call(e.fld(e.v("vec"), "type"), e.v("t_u8"))))
    x.append(e.let("bytes_vec", e.fld(e.v("bytes_vec_r"), "type")))
    x.append(e.let("bytes_vec_new", e.fld(e.v("bytes_vec_r"), "new")))
    x.append(e.let("t_value", e.call(llvm("record"), e.rec(*[p(f, e.v(t)) for f, t in _VALUE]))))
    x.append(e.let("values_r", e.call(e.fld(e.v("vec"), "type"), e.v("t_value"))))
    for name, part in [("values", "type"), ("values_ref", "ref"), ("values_mut", "mut"), ("values_new", "new")]:
        x.append(e.let(name, e.fld(e.v("values_r"), part)))
    x.append(e.let("array_r", e.call(e.fld(e.v("shared"), "type"), e.v("values"))))
    for name, part in [
        ("array", "type"),
        ("array_ref", "ref"),
        ("array_new", "new"),
        ("array_clone", "clone"),
        ("array_count", "count"),
    ]:
        x.append(e.let(name, e.fld(e.v("array_r"), part)))
    x.append(e.let("array_parts", e.call(e.fld(e.v("destructor"), "owner_parts"), e.v("array"))))
    x.append(e.let("array_raw", e.fld(e.v("array_parts"), "raw")))
    x.append(e.let("array_own", e.fld(e.v("array_parts"), "own")))
    fns = _fns(e)
    for name, params, types, ret, fbody in fns:
        fn_t = e.call(llvm("fn"), e.rec(p("params", e.tup(*[e.v(t) for t in types])), p("ret", e.v(ret))))
        x.append(e.let(name + "_fn_t", fn_t))
        lib_func_dep(e, x, "lib", name, params, e.v(name + "_fn_t"), fbody)
    _module_fn(e, x, llvm)
    members = ["array", "array_ref", "values", "values_ref", "values_mut", "values_new"] + [name for name, *_ in fns]
    fields = [p(m, e.v(m)) for m in members] + [p("module", e.fld(e.v("module_b"), "func"))]
    x.append(e.ret(e.rec(*fields)))
    return x
