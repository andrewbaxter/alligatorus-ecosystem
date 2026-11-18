"""sqlite-rarray-3.51.atz: rusqlite's `rarray` virtual-table module (`rusqlite::vtab::array`, itself a port of
SQLite's carray extension) for the llvm target, over sqlite-raw-3.51.atz and sqlite-3.51.atz: a query reads the
values of an array bound as a statement parameter as rows, `select value from rarray(?1)` or
`x in rarray(?1)`.

The array (rusqlite's `Rc<Vec<Value>>`) is a reference-counted heap block of typed elements, each NULL, an integer
(`i64`), a real (`f64`), a text or a blob (the text and blob bytes copied into the array). `array` is a destructor.atz
type over `ptr(void)`: a binding holding one drops its reference when dropped, and the array is freed (its copies
with it) when its last reference is dropped. `own_array`, `array_ref` and `array_mut` are its adopting and borrow
types. A bound array is one more reference, which SQLite drops when the statement is finalized, rebound or its
bindings cleared, so an array and the statements it is bound to drop in any order.

The module record (no target module argument: these are dependencies, `func_dep`):
- `new(())`: an empty array, as an owned `array`.
- `push_null(a)`, `push_int64(a, v)` (`i64`), `push_double(a, v)` (`f64`), `push_text(a, b)` and `push_blob(a, b)`
  (sqlite-3.51.atz's `bytes`, copied) append an element to the array `a` (an `array_mut`); an empty text or blob is
  the empty text or blob, never NULL.
- `len(a)` (`i64`): the number of elements; `refs(a)` (`i64`): the number of references to the array (the owned
  binding's and one per statement parameter it is bound to; rusqlite's `Rc::strong_count`).
- `module(ll)` (`ll` the llvm module of the app) defines the virtual table's methods (C functions SQLite calls) and
  its `sqlite3_module` (a constant struct) in `ll`, and yields `{register, bind_array}`, functions of `ll`:
  `register(db)` (`db` sqlite-3.51.atz's `db_ref`) registers the eponymous-only module `rarray` on the connection
  (`sqlite3_create_module_v2`), and `bind_array(s, i, a)` (`s` a `stmt_mut`, `i` an `i32`, `a` an `array_ref`)
  binds the array to parameter `i` (`sqlite3_bind_pointer` under the pointer type `rarray`, its destructor dropping
  the reference); both throw the SQLite result code (an `i32`), `bind_array` `result_range` for an index out of
  range.

The table is rusqlite's: `create table x(value, pointer hidden)`, eponymous only (`xCreate` NULL, `xConnect`
declaring the table). The query planner's `xBestIndex` takes a usable `pointer = ?` constraint as the filter's one
argument (cost 1, 100 rows, index 1), else plans a full scan of nothing (cost and rows 2147483647, index 0);
`xFilter` reads the array with `sqlite3_value_pointer` under the pointer type `rarray` (a parameter holding anything
else is no array: no rows), and the cursor yields one row per element, `rowid` from 1, `value` the element (a text or
blob copied by SQLite, the empty blob as a zero-length blob) and `pointer` NULL. The table and cursor blocks come
from `sqlite3_malloc64` (a failed allocation is `result_nomem` to SQLite); the array's from libc, where a failed
allocation traps.
"""

from ..apps import func as func_fn
from ..eco_mb import p
from ..llvm.extern import bind_types, llvm_top
from ..memory import destructor
from ..target_mb import TargetLlvm, alloc_or_trap, conv, errs_t, lib_func_dep, ptr_at, sys_raw, up
from . import sqlite, sqlite_raw

FILE = "sqlite-rarray-3.51.atz"

_TG = TargetLlvm()

# The module's name and the pointer type of a bound array.
NAME = "rarray"

SCHEMA = "CREATE TABLE x(value,pointer hidden)"

# Column numbers: the value, the hidden pointer argument
_COLUMN_POINTER = 1

# (struct, [(field, type binding)]): the element, the array's header block, SQLite's table and cursor bases (the
# cursor with the scan's state after it), the planner's structures
_STRUCTS = [
    ("rarray_value", [("kind", "t_i32"), ("len", "t_i32"), ("int", "t_i64"), ("real", "t_f64"), ("data", "t_pu8")]),
    ("rarray_array", [("refs", "t_i64"), ("len", "t_i64"), ("cap", "t_i64"), ("items", "t_pvalue")]),
    ("sqlite3_vtab", [("pModule", "t_pv"), ("nRef", "t_i32"), ("zErrMsg", "t_pu8")]),
    ("rarray_cursor", [("pVtab", "t_pv"), ("row_id", "t_i64"), ("arr", "t_parray")]),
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
    "rarray_value": "value",
    "rarray_array": "array",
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

# The size of an element and of the header, table and cursor blocks, in bytes (64-bit layouts).
_VALUE_SIZE = 32
_ARRAY_SIZE = 32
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


def _raw_arr(e, a):
    """The header of the array `a` (an owned array's borrow), as a pointer."""
    return _cast(e, 1, sys_raw(e, a, up(e, e.fld(e.v("destructor"), "raw_key"), 1)), "t_parray")


def _release(e, d):
    """The body of `release(p)`: drops one reference to the array at `p` (`ptr(void)`), freeing it and its copies
    with the last."""
    arr = e.v("arr")
    item = e.v("item")
    return e.seq(
        e.let("arr", _cast(e, d, e.v("p"), "t_parray")),
        e.mb.set(_at(e, arr, "refs"), e.mb.operator_sub(_at(e, arr, "refs"), e.n(1))),
        e.if_only(
            e.eq(_at(e, arr, "refs"), e.n(0)),
            e.seq(
                e.let("i", _i64(e, d, 0)),
                e.mb.labeled(
                    "items",
                    e.foreach(
                        _TG.loop(e, d),
                        "_",
                        e.seq(
                            e.if_only(e.eq(e.v("i"), _at(e, arr, "len")), e.mb.return_label("items")),
                            e.let("item", _elem(e, _at(e, arr, "items"), e.v("i"))),
                            e.if_only(
                                e.not_(e.eq(_at(e, item, "data"), _lo(e, "null_pu8", d))),
                                _TG.free(e, _cast(e, d, _at(e, item, "data"), "t_pv"), d),
                            ),
                            e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                        ),
                    ),
                ),
                e.if_only(
                    e.not_(e.eq(_at(e, arr, "items"), _lo(e, "null_pvalue", d))),
                    _TG.free(e, _cast(e, d, _at(e, arr, "items"), "t_pv"), d),
                ),
                _TG.free(e, e.v("p"), d),
            ),
        ),
    )


def _push(e, kind, *sets):
    """The body of a push of an element of the kind `kind` onto `a`: room made (the capacity doubled, from 4), the
    element's `kind` set, then each of `sets(item)`."""
    arr = e.v("arr")
    return e.seq(
        e.let("arr", _raw_arr(e, e.v("a"))),
        e.if_only(
            e.eq(_at(e, arr, "len"), _at(e, arr, "cap")),
            e.seq(
                e.let("cap", _i64(e, 1, 4)),
                e.if_only(
                    e.not_(e.eq(_at(e, arr, "cap"), e.n(0))),
                    e.mb.set(e.v("cap"), e.mb.operator_mul(_at(e, arr, "cap"), e.n(2))),
                ),
                e.let(
                    "grown",
                    _realloc(
                        e,
                        _cast(e, 1, _at(e, arr, "items"), "t_pv"),
                        e.call(e.fld(e.mb.operator_mul(e.v("cap"), e.n(_VALUE_SIZE)), "wrap"), _lo(e, "t_u64", 1)),
                    ),
                ),
                e.mb.set(_at(e, arr, "items"), _cast(e, 1, e.v("grown"), "t_pvalue")),
                e.mb.set(_at(e, arr, "cap"), e.v("cap")),
            ),
        ),
        e.let("item", _elem(e, _at(e, arr, "items"), _at(e, arr, "len"))),
        e.mb.set(_at(e, e.v("item"), "kind"), _i32(e, 1, _KINDS[kind])),
        e.mb.set(_at(e, e.v("item"), "len"), _i32(e, 1, 0)),
        e.mb.set(_at(e, e.v("item"), "int"), _i64(e, 1, 0)),
        e.mb.set(_at(e, e.v("item"), "real"), e.mb.as_(e.n(0.0), _lo(e, "t_f64", 1))),
        e.mb.set(_at(e, e.v("item"), "data"), _lo(e, "null_pu8", 1)),
        *[s(_at(e, e.v("item"), f)) for f, s in sets],
        e.mb.set(_at(e, arr, "len"), e.mb.operator_add(_at(e, arr, "len"), e.n(1))),
    )


def _realloc(e, ptr, size):
    """`realloc(ptr, size)` (`size` a `u64`), or a trap when it fails."""
    return alloc_or_trap(
        e,
        e.call(e.lower(e.fld(e.v("heap"), "realloc")), e.tup(ptr, size)),
        _lo(e, "ptr_to_int", 1),
        _lo(e, "t_i64", 1),
        _TG.trap(e, 1),
    )


def _copy(e, b):
    """The set of an element's bytes to a copy of the bytes `b` (bound): `len` and `data` (null for none)."""
    n = e.fld(e.v(b), "len")

    def data(place):
        return e.if_only(
            e.not_(e.eq(n, e.n(0))),
            e.seq(
                e.let("copy", _TG.malloc(e, n, 1)),
                e.let(
                    "copied",
                    e.call(
                        e.lower(e.fld(e.v("heap"), "memcpy")),
                        e.tup(e.v("copy"), _cast(e, 1, e.fld(e.v(b), "data"), "t_pv"), _TG.size(e, n, 1)),
                    ),
                ),
                e.mb.set(place, _cast(e, 1, e.v("copy"), "t_pu8")),
            ),
        )

    return [("len", lambda place: e.mb.set(place, n)), ("data", data)]


def _fns(e):
    """(name, parameter names, parameter type bindings, result type binding, body): the module's dependencies."""
    pushes = [
        ("push_null", [], [], "null", []),
        ("push_int64", ["v"], ["t_i64"], "integer", [("int", lambda place: e.mb.set(place, e.v("v")))]),
        ("push_double", ["v"], ["t_f64"], "float", [("real", lambda place: e.mb.set(place, e.v("v")))]),
        ("push_text", ["b"], ["bytes"], "text", _copy(e, "b")),
        ("push_blob", ["b"], ["bytes"], "blob", _copy(e, "b")),
    ]
    fns = []
    fns.append(
        (
            "new",
            [],
            [],
            "array",
            e.seq(
                e.let("blk", _TG.malloc(e, e.n(_ARRAY_SIZE), 1)),
                e.let("arr", _cast(e, 1, e.v("blk"), "t_parray")),
                e.mb.set(_at(e, e.v("arr"), "refs"), _i64(e, 1, 1)),
                e.mb.set(_at(e, e.v("arr"), "len"), _i64(e, 1, 0)),
                e.mb.set(_at(e, e.v("arr"), "cap"), _i64(e, 1, 0)),
                e.mb.set(_at(e, e.v("arr"), "items"), _lo(e, "null_pvalue", 1)),
                e.let("h", e.mb.as_(e.v("blk"), _lo(e, "own_array", 1))),
                e.ret(e.call(e.fld(e.v("h"), "move"), e.tup())),
            ),
        )
    )
    for name, params, types, kind, sets in pushes:
        fns.append((name, ["a"] + params, ["array_mut"] + types, "t_void", _push(e, kind, *sets)))
    for name in ["len", "refs"]:
        fns.append((name, ["a"], ["array_ref"], "t_i64", e.seq(e.ret(_at(e, _raw_arr(e, e.v("a")), name)))))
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
    lo = lambda name: _lo(e, name, d)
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

    def row_len():
        """The cursor's array's length (0 for none), bound as `n`."""
        return [
            e.let("n", _i64(e, d, 0)),
            e.if_only(
                e.not_(e.eq(_at(e, cur, "arr"), lo("null_parray"))),
                e.mb.set(e.v("n"), _at(e, _at(e, cur, "arr"), "len")),
            ),
        ]

    item = e.v("item")
    transient = conv(e, lo("int_to_ptr"), _i64(e, d, -1), lo("t_pv"))
    column = e.seq(
        cursor(),
        e.if_only(e.eq(e.v("i"), e.n(_COLUMN_POINTER)), _ok(e)),
        e.if_only(e.eq(_at(e, cur, "arr"), lo("null_parray")), _ok(e)),
        e.let(
            "item",
            _elem(e, _at(e, _at(e, cur, "arr"), "items"), e.mb.operator_sub(_at(e, cur, "row_id"), e.n(1))),
        ),
        e.let("kind", _at(e, item, "kind")),
        e.if_only(e.eq(e.v("kind"), e.n(_KINDS["null"])), _x(e, d, "sqlite3_result_null", e.v("ctx"))),
        e.if_only(
            e.eq(e.v("kind"), e.n(_KINDS["integer"])),
            _x(e, d, "sqlite3_result_int64", e.v("ctx"), _at(e, item, "int")),
        ),
        e.if_only(
            e.eq(e.v("kind"), e.n(_KINDS["float"])),
            _x(e, d, "sqlite3_result_double", e.v("ctx"), _at(e, item, "real")),
        ),
        e.if_only(
            e.eq(e.v("kind"), e.n(_KINDS["text"])),
            e.seq(
                e.let("tdata", _at(e, item, "data")),
                # the empty text has no copy, which SQLite would read as NULL: it is a constant
                e.if_only(e.eq(_at(e, item, "len"), e.n(0)), e.mb.set(e.v("tdata"), _text(e, d, "s_empty"))),
                _x(
                    e,
                    d,
                    "sqlite3_result_text64",
                    e.v("ctx"),
                    e.v("tdata"),
                    e.call(e.fld(_at(e, item, "len"), "wrap"), lo("t_u64")),
                    transient,
                    _k(e, "enc_utf8", d),
                ),
            ),
        ),
        e.if_only(
            e.eq(e.v("kind"), e.n(_KINDS["blob"])),
            e.if_else(
                e.eq(_at(e, item, "len"), e.n(0)),
                _x(e, d, "sqlite3_result_zeroblob", e.v("ctx"), _i32(e, d, 0)),
                _x(
                    e,
                    d,
                    "sqlite3_result_blob64",
                    e.v("ctx"),
                    _cast(e, d, _at(e, item, "data"), "t_pv"),
                    e.call(e.fld(_at(e, item, "len"), "wrap"), lo("t_u64")),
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
        ("x_close", ["cursor"], ["t_pv"], "t_i32", e.seq(_x(e, d, "sqlite3_free", e.v("cursor")), _ok(e))),
        (
            "x_filter",
            ["cursor", "idx_num", "idx_str", "argc", "argv"],
            ["t_pv", "t_i32", "t_pu8", "t_i32", "t_ppv"],
            "t_i32",
            e.seq(
                cursor(),
                e.mb.set(_at(e, cur, "arr"), lo("null_parray")),
                e.if_only(
                    e.mb.operator_gt(e.v("idx_num"), e.n(0)),
                    e.mb.set(
                        _at(e, cur, "arr"),
                        _cast(
                            e,
                            d,
                            _x(e, d, "sqlite3_value_pointer", ptr_at(e, e.v("argv"), e.n(0)), _text(e, d, "s_name")),
                            "t_parray",
                        ),
                    ),
                ),
                e.mb.set(_at(e, cur, "row_id"), _i64(e, d, 1)),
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
                e.mb.set(_at(e, cur, "row_id"), e.mb.operator_add(_at(e, cur, "row_id"), e.n(1))),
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
                e.if_only(e.mb.operator_gt(_at(e, cur, "row_id"), e.v("n")), e.ret(_i32(e, d, 1))),
                e.ret(_i32(e, d, 0)),
            ),
        ),
        ("x_column", ["cursor", "ctx", "i"], ["t_pv", "t_pv", "t_i32"], "t_i32", column),
        (
            "x_rowid",
            ["cursor", "p_rowid"],
            ["t_pv", "t_pi64"],
            "t_i32",
            e.seq(cursor(), e.mb.set(ptr_at(e, e.v("p_rowid"), e.n(0)), _at(e, cur, "row_id")), _ok(e)),
        ),
        # the bound array's destructor: drops the statement's reference
        ("x_free_array", ["p"], ["t_pv"], "t_void", e.seq(e.call(_lo(e, "release", d), e.v("p")))),
    ]


def _module_fn(e, x, llvm):
    """`module(ll)`: the methods and the `sqlite3_module` defined in `ll`, then `{register, bind_array}`."""
    lo1 = lambda name: _lo(e, name, 1)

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
    lo = lambda name: _lo(e, name, d)

    def throw_unless_ok():
        return e.if_only(
            e.not_(e.eq(e.v("rc"), _k(e, "result_ok", d))),
            e.call(up(e, e.fld(e.v("lib"), "throw"), d), e.v("rc")),
        )

    body = [e.let("ll_lib", e.lower(e.v("lib")))]
    for name, params, types, ret, fbody in _methods(e):
        body += func(name, params, types, ret, False, fbody)
    init = lambda form, *args: e.call(e.lower(llvm("init_" + form)), args[0] if args else e.tup())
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
                e.let("raw_a", sys_raw(e, e.v("a"), up(e, e.fld(e.v("destructor"), "raw_key"), d))),
                e.let("arr", _cast(e, d, e.v("raw_a"), "t_parray")),
                # the statement's reference, which SQLite drops through the destructor (also when binding fails)
                e.mb.set(_at(e, e.v("arr"), "refs"), e.mb.operator_add(_at(e, e.v("arr"), "refs"), e.n(1))),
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
    _TG.imports(e, x, heap=True)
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
    for name, ty in [
        ("null_pv", "t_pv"),
        ("null_pu8", "t_pu8"),
        ("null_pvalue", "t_pvalue"),
        ("null_parray", "t_parray"),
    ]:
        x.append(e.let(name, e.call(llvm("ref_fn"), e.rec(p("ref", e.s("null")), p("ty", e.v(ty))))))
    for name, text in [("empty", ""), ("name", NAME), ("schema", SCHEMA)]:
        x.append(
            e.let("s_" + name, e.call(llvm("cstr_dep"), e.rec(p("name", e.s("rarray_" + name)), p("text", e.s(text)))))
        )
    lib_func_dep(
        e,
        x,
        "lib",
        "release",
        ["p"],
        e.call(llvm("fn"), e.rec(p("params", e.tup(e.v("t_pv"))), p("ret", e.v("t_void")))),
        _release(e, 1),
    )
    x.append(
        e.let(
            "array_r",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(p("under", e.v("t_pv")), p("destroy", e.stage(e.call(e.lower(e.v("release")), e.v("self"))))),
            ),
        )
    )
    x.append(e.let("array", e.fld(e.v("array_r"), "type")))
    x.append(e.let("own_array", e.fld(e.v("array_r"), "own")))
    x.append(e.let("array_ref", e.fld(e.v("array_r"), "ref")))
    x.append(e.let("array_mut", e.fld(e.v("array_r"), "mut")))
    fns = _fns(e)
    for name, params, types, ret, fbody in fns:
        fn_t = e.call(llvm("fn"), e.rec(p("params", e.tup(*[e.v(t) for t in types])), p("ret", e.v(ret))))
        x.append(e.let(name + "_fn_t", fn_t))
        lib_func_dep(e, x, "lib", name, params, e.v(name + "_fn_t"), fbody)
    _module_fn(e, x, llvm)
    members = ["array", "own_array", "array_ref", "array_mut"] + [name for name, *_ in fns]
    fields = [p(m, e.v(m)) for m in members] + [p("module", e.fld(e.v("module_b"), "func"))]
    x.append(e.ret(e.rec(*fields)))
    return x
