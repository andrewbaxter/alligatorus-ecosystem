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
from ..eco_mb import entry
from ..llvm.extern import bind_types, llvm_top
from ..memory import box, destructor
from ..target_mb import (
    TargetLlvm,
    convert,
    errors_type,
    library_function_dependency,
    pointer_at,
    sys_forget,
    lower_times,
)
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


def _lo(builder, name, d):
    return lower_times(builder, builder.use(name), d)


def _k(builder, name, d):
    """The raw layer's constant `name`, `d` stages below the module."""
    return lower_times(builder, builder.field(builder.use("raw"), name), d)


def _x(builder, d, name, *args):
    """A call of the raw layer's extern `name`, `d` stages below the module."""
    arg = builder.tuple(*args) if len(args) != 1 else args[0]
    return builder.call(lower_times(builder, builder.field(builder.use("raw"), name), d), arg)


def _cast(builder, d, value, ty):
    return convert(builder, _lo(builder, "ptr_cast", d), value, _lo(builder, ty, d))


def _at(builder, ptr, field):
    """The field `field` of the struct `ptr` points at: a place."""
    return builder.field(pointer_at(builder, ptr, builder.number(0)), field)


def _elem(builder, ptr, index):
    """The address of element `index` of the array at the typed pointer `ptr`."""
    return builder.module_builder.operator_add(ptr, index)


def _i32(builder, d, n):
    return builder.module_builder.as_(builder.number(n), _lo(builder, "t_i32", d))


def _i64(builder, d, n):
    return builder.module_builder.as_(builder.number(n), _lo(builder, "t_i64", d))


def _text(builder, d, name):
    """The data pointer of the constant text dependency `name`."""
    return builder.module_builder.field(builder.call(_lo(builder, name, d), builder.tuple()), builder.number(0))


def _adopt(builder, ptr, d):
    """The block pointer `ptr` (`ptr(void)`) of an array owner given up with `forget`, adopted back as an owner (its
    drop releases that owner's count)."""
    return builder.module_builder.as_(
        builder.module_builder.as_(ptr, _lo(builder, "array_raw", d)), _lo(builder, "array_own", d)
    )


def _forget(builder, owner, d):
    """The owner binding `owner` given up (destructor-sys's `forget`): its block pointer, its count with it."""
    return sys_forget(builder, owner, lower_times(builder, builder.field(builder.use("destructor"), "forget_key"), d))


def _values(builder, h):
    """The elements (the shared vec, borrowed shared) of the array `h` (a borrow, an owner or the raw handle)."""
    return builder.call(builder.field(h, "get"), builder.tuple())


def _value(builder, kind, d, int_=None, real=None, bytes_=None):
    """An element of the kind `kind`: its integer, real and bytes (an owned byte vec), each zero or empty when not
    given."""
    return builder.module_builder.as_(
        builder.record(
            entry("kind", _i32(builder, d, _KINDS[kind])),
            entry("int", _i64(builder, d, 0) if int_ is None else int_),
            entry(
                "real",
                builder.module_builder.as_(builder.number(0.0), _lo(builder, "t_f64", d)) if real is None else real,
            ),
            entry(
                "bytes", builder.call(_lo(builder, "bytes_vec_new", d), builder.tuple()) if bytes_ is None else bytes_
            ),
        ),
        _lo(builder, "t_value", d),
    )


def _push(builder, value, *pre):
    """The body of a push onto `vs`: `pre` statements, then `value` appended."""
    return builder.sequence(*pre, builder.call(builder.field(builder.use("vs"), "push"), value))


def _copied(builder, kind):
    """The body of a push of the bytes `b` (bound) as an element of the kind `kind`: a byte vec copy of them."""
    return _push(
        builder,
        _value(builder, kind, 1, bytes_=builder.call(builder.field(builder.use("copy"), "move"), builder.tuple())),
        builder.let("copy", builder.call(_lo(builder, "bytes_vec_new", 1), builder.tuple())),
        builder.call(builder.field(builder.use("copy"), "extend"), builder.use("b")),
    )


def _wide(builder, n, d):
    """The i32 `n` as an i64."""
    return builder.call(
        builder.field(builder.module_builder.as_(n, _lo(builder, "t_i32", d)), "wrap"), _lo(builder, "t_i64", d)
    )


def _rowid(builder, row, d):
    """The rowid (an `i64`, from 1) of the row at the element index `row` (a `usize`, under the array's length): the
    one conversion of an index to SQLite's integer, lossless (a vec's length fits an `i64`)."""
    return builder.call(
        builder.field(builder.module_builder.operator_add(row, builder.number(1)), "wrap"), _lo(builder, "t_i64", d)
    )


def _fns(builder):
    """(name, parameter names, parameter type bindings, result type binding, body): the module's dependencies."""
    fns = [
        ("push_null", ["vs"], ["values_mut"], "t_void", _push(builder, _value(builder, "null", 1))),
        (
            "push_int64",
            ["vs", "v"],
            ["values_mut", "t_i64"],
            "t_void",
            _push(builder, _value(builder, "integer", 1, int_=builder.use("v"))),
        ),
        (
            "push_double",
            ["vs", "v"],
            ["values_mut", "t_f64"],
            "t_void",
            _push(builder, _value(builder, "float", 1, real=builder.use("v"))),
        ),
        ("push_text", ["vs", "b"], ["values_mut", "bytes"], "t_void", _copied(builder, "text")),
        ("push_blob", ["vs", "b"], ["values_mut", "bytes"], "t_void", _copied(builder, "blob")),
        (
            "new",
            ["vs"],
            ["values"],
            "array",
            builder.sequence(
                builder.return_(
                    builder.call(
                        _lo(builder, "array_new", 1),
                        builder.call(builder.field(builder.use("vs"), "move"), builder.tuple()),
                    )
                )
            ),
        ),
        (
            "len",
            ["a"],
            ["array_ref"],
            "t_usize",
            builder.sequence(builder.return_(builder.field(_values(builder, builder.use("a")), "len"))),
        ),
        (
            "refs",
            ["a"],
            ["array_ref"],
            "t_i64",
            builder.sequence(
                builder.return_(_wide(builder, builder.call(_lo(builder, "array_count", 1), builder.use("a")), 1))
            ),
        ),
    ]
    return fns


# The methods SQLite calls, as C functions of the app's module (`module(ll)`): (binding, parameter names, parameter
# type bindings, result type binding, body), the bodies two stages below the module.
_D = 2


def _code(builder, name):
    """The raw layer's result code `name` as an `i32`, in a method."""
    return builder.module_builder.as_(_k(builder, name, _D), _lo(builder, "t_i32", _D))


def _ok(builder):
    return builder.return_(_code(builder, "result_ok"))


def _methods(builder):
    d = _D

    def lo(name):
        return _lo(builder, name, d)

    cur = builder.use("cur")

    def cursor():
        return builder.let("cur", _cast(builder, d, builder.use("cursor"), "t_pcursor"))

    def alloc(size, out):
        """A zeroed block of `size` bytes from `sqlite3_malloc64` written to the out-parameter `out`, or
        `result_nomem` returned; binds `blk`."""
        return [
            builder.let(
                "blk", _x(builder, d, "sqlite3_malloc64", builder.module_builder.as_(builder.number(size), lo("t_u64")))
            ),
            builder.if_only(
                builder.equal(builder.use("blk"), lo("null_pv")), builder.return_(_code(builder, "result_nomem"))
            ),
            builder.let(
                "zeroed",
                builder.call(
                    lower_times(builder, builder.field(builder.use("heap"), "memset"), d),
                    builder.tuple(
                        builder.use("blk"),
                        _i32(builder, d, 0),
                        builder.module_builder.as_(builder.number(size), lo("t_u64")),
                    ),
                ),
            ),
            builder.module_builder.set(pointer_at(builder, builder.use(out), builder.number(0)), builder.use("blk")),
        ]

    info = builder.use("ix")
    best_index = builder.sequence(
        builder.let("ix", _cast(builder, d, builder.use("info"), "t_pinfo")),
        builder.let("ptr_idx", builder.module_builder.as_(builder.boolean(False), lo("t_i1"))),
        builder.let("i", _i32(builder, d, 0)),
        builder.module_builder.labeled(
            "constraints",
            builder.foreach(
                _TG.loop(builder, d),
                "_",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("i"), _at(builder, info, "nConstraint")),
                        builder.module_builder.return_label("constraints"),
                    ),
                    builder.let("c", _elem(builder, _at(builder, info, "aConstraint"), builder.use("i"))),
                    builder.if_only(
                        builder.not_(builder.equal(_at(builder, builder.use("c"), "usable"), builder.number(0))),
                        builder.if_only(
                            builder.equal(_at(builder, builder.use("c"), "op"), _k(builder, "index_constraint_eq", d)),
                            builder.if_only(
                                builder.equal(
                                    _at(builder, builder.use("c"), "iColumn"), builder.number(_COLUMN_POINTER)
                                ),
                                builder.sequence(
                                    builder.module_builder.set(
                                        builder.use("ptr_idx"),
                                        builder.module_builder.as_(builder.boolean(True), lo("t_i1")),
                                    ),
                                    builder.let(
                                        "u", _elem(builder, _at(builder, info, "aConstraintUsage"), builder.use("i"))
                                    ),
                                    builder.module_builder.set(
                                        _at(builder, builder.use("u"), "argvIndex"), _i32(builder, d, 1)
                                    ),
                                    builder.module_builder.set(
                                        _at(builder, builder.use("u"), "omit"),
                                        builder.module_builder.as_(builder.number(1), lo("t_u8")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                    ),
                ),
            ),
        ),
        builder.if_else(
            builder.use("ptr_idx"),
            builder.sequence(
                builder.module_builder.set(
                    _at(builder, info, "estimatedCost"), builder.module_builder.as_(builder.number(1.0), lo("t_f64"))
                ),
                builder.module_builder.set(_at(builder, info, "estimatedRows"), _i64(builder, d, 100)),
                builder.module_builder.set(_at(builder, info, "idxNum"), _i32(builder, d, 1)),
            ),
            builder.sequence(
                builder.module_builder.set(
                    _at(builder, info, "estimatedCost"),
                    builder.module_builder.as_(builder.number(2147483647.0), lo("t_f64")),
                ),
                builder.module_builder.set(_at(builder, info, "estimatedRows"), _i64(builder, d, 2147483647)),
                builder.module_builder.set(_at(builder, info, "idxNum"), _i32(builder, d, 0)),
            ),
        ),
        _ok(builder),
    )

    def held():
        """The cursor's array (its owner's raw handle), bound as `h`."""
        return builder.let("h", builder.module_builder.as_(_at(builder, cur, "arr"), lo("array_raw")))

    def has_array():
        return builder.not_(builder.equal(_at(builder, cur, "arr"), lo("null_pv")))

    def release():
        """The cursor's owner of its array (if any) dropped."""
        return builder.if_only(
            has_array(),
            builder.sequence(
                builder.let("__held", _adopt(builder, _at(builder, cur, "arr"), d)),
                builder.module_builder.set(_at(builder, cur, "arr"), lo("null_pv")),
            ),
        )

    def row_len():
        """The cursor's array's length (0 for none), bound as `n`."""
        return [
            builder.let("n", builder.module_builder.as_(builder.number(0), lo("t_usize"))),
            builder.if_only(
                has_array(),
                builder.sequence(
                    held(),
                    builder.module_builder.set(
                        builder.use("n"), builder.field(_values(builder, builder.use("h")), "len")
                    ),
                ),
            ),
        ]

    def item(field, *more):
        """The field `field` (then each of `more`) of the cursor's row's element (`h` and `row` bound)."""
        place = builder.field(
            builder.call(builder.field(_values(builder, builder.use("h")), "at"), builder.use("row")), field
        )
        for f in more:
            place = builder.field(place, f)
        return place

    transient = convert(builder, lo("int_to_ptr"), _i64(builder, d, -1), lo("t_pv"))
    column = builder.sequence(
        cursor(),
        builder.if_only(builder.equal(builder.use("i"), builder.number(_COLUMN_POINTER)), _ok(builder)),
        builder.if_only(builder.not_(has_array()), _ok(builder)),
        held(),
        builder.let("row", _at(builder, cur, "row")),
        builder.let("kind", item("kind")),
        builder.let("blen", item("bytes", "len")),
        builder.let(
            "bdata",
            _cast(builder, d, builder.module_builder.field(item("bytes"), _lo(builder, "vec_data_key", d)), "t_pu8"),
        ),
        builder.if_only(
            builder.equal(builder.use("kind"), builder.number(_KINDS["null"])),
            _x(builder, d, "sqlite3_result_null", builder.use("ctx")),
        ),
        builder.if_only(
            builder.equal(builder.use("kind"), builder.number(_KINDS["integer"])),
            _x(builder, d, "sqlite3_result_int64", builder.use("ctx"), item("int")),
        ),
        builder.if_only(
            builder.equal(builder.use("kind"), builder.number(_KINDS["float"])),
            _x(builder, d, "sqlite3_result_double", builder.use("ctx"), item("real")),
        ),
        builder.if_only(
            builder.equal(builder.use("kind"), builder.number(_KINDS["text"])),
            builder.sequence(
                builder.let("tdata", builder.use("bdata")),
                # the empty text may have no data, which SQLite would read as NULL: it is a constant
                builder.if_only(
                    builder.equal(builder.use("blen"), builder.number(0)),
                    builder.module_builder.set(builder.use("tdata"), _text(builder, d, "s_empty")),
                ),
                _x(
                    builder,
                    d,
                    "sqlite3_result_text64",
                    builder.use("ctx"),
                    builder.use("tdata"),
                    builder.module_builder.as_(builder.use("blen"), lo("t_u64")),
                    transient,
                    _k(builder, "enc_utf8", d),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("kind"), builder.number(_KINDS["blob"])),
            builder.if_else(
                builder.equal(builder.use("blen"), builder.number(0)),
                _x(builder, d, "sqlite3_result_zeroblob", builder.use("ctx"), _i32(builder, d, 0)),
                _x(
                    builder,
                    d,
                    "sqlite3_result_blob64",
                    builder.use("ctx"),
                    _cast(builder, d, builder.use("bdata"), "t_pv"),
                    builder.module_builder.as_(builder.use("blen"), lo("t_u64")),
                    transient,
                ),
            ),
        ),
        _ok(builder),
    )
    return [
        (
            "x_connect",
            ["db", "aux", "argc", "argv", "pp_vtab", "err"],
            ["t_pv", "t_pv", "t_i32", "t_pv", "t_ppv", "t_pv"],
            "t_i32",
            builder.sequence(
                builder.let(
                    "rc", _x(builder, d, "sqlite3_declare_vtab", builder.use("db"), _text(builder, d, "s_schema"))
                ),
                builder.if_only(
                    builder.not_(builder.equal(builder.use("rc"), _k(builder, "result_ok", d))),
                    builder.return_(builder.use("rc")),
                ),
                *alloc(_VTAB_SIZE, "pp_vtab"),
                _ok(builder),
            ),
        ),
        ("x_best_index", ["vtab", "info"], ["t_pv", "t_pv"], "t_i32", best_index),
        (
            "x_disconnect",
            ["vtab"],
            ["t_pv"],
            "t_i32",
            builder.sequence(_x(builder, d, "sqlite3_free", builder.use("vtab")), _ok(builder)),
        ),
        (
            "x_open",
            ["vtab", "pp_cursor"],
            ["t_pv", "t_ppv"],
            "t_i32",
            builder.sequence(*alloc(_CURSOR_SIZE, "pp_cursor"), _ok(builder)),
        ),
        (
            "x_close",
            ["cursor"],
            ["t_pv"],
            "t_i32",
            builder.sequence(cursor(), release(), _x(builder, d, "sqlite3_free", builder.use("cursor")), _ok(builder)),
        ),
        (
            "x_filter",
            ["cursor", "idx_num", "idx_str", "argc", "argv"],
            ["t_pv", "t_i32", "t_pu8", "t_i32", "t_ppv"],
            "t_i32",
            builder.sequence(
                cursor(),
                release(),
                # the statement's owner, borrowed for a clone of the cursor's own (rusqlite's `Rc` clone)
                builder.if_only(
                    builder.module_builder.operator_gt(builder.use("idx_num"), builder.number(0)),
                    builder.sequence(
                        builder.let(
                            "bound",
                            _x(
                                builder,
                                d,
                                "sqlite3_value_pointer",
                                pointer_at(builder, builder.use("argv"), builder.number(0)),
                                _text(builder, d, "s_name"),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(builder.equal(builder.use("bound"), lo("null_pv"))),
                            builder.sequence(
                                builder.let("stmt_owner", _adopt(builder, builder.use("bound"), d)),
                                builder.let("mine", builder.call(lo("array_clone"), builder.use("stmt_owner"))),
                                builder.module_builder.set(
                                    _at(builder, cur, "arr"), _forget(builder, builder.use("mine"), d)
                                ),
                                _forget(builder, builder.use("stmt_owner"), d),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.set(
                    _at(builder, cur, "row"), builder.module_builder.as_(builder.number(0), lo("t_usize"))
                ),
                _ok(builder),
            ),
        ),
        (
            "x_next",
            ["cursor"],
            ["t_pv"],
            "t_i32",
            builder.sequence(
                cursor(),
                builder.module_builder.set(
                    _at(builder, cur, "row"),
                    builder.module_builder.operator_add(_at(builder, cur, "row"), builder.number(1)),
                ),
                _ok(builder),
            ),
        ),
        (
            "x_eof",
            ["cursor"],
            ["t_pv"],
            "t_i32",
            builder.sequence(
                cursor(),
                *row_len(),
                builder.if_only(
                    builder.module_builder.operator_ge(_at(builder, cur, "row"), builder.use("n")),
                    builder.return_(_i32(builder, d, 1)),
                ),
                builder.return_(_i32(builder, d, 0)),
            ),
        ),
        ("x_column", ["cursor", "ctx", "i"], ["t_pv", "t_pv", "t_i32"], "t_i32", column),
        (
            "x_rowid",
            ["cursor", "p_rowid"],
            ["t_pv", "t_pi64"],
            "t_i32",
            builder.sequence(
                cursor(),
                builder.module_builder.set(
                    pointer_at(builder, builder.use("p_rowid"), builder.number(0)),
                    _rowid(builder, _at(builder, cur, "row"), d),
                ),
                _ok(builder),
            ),
        ),
        # the bound array's destructor: drops the statement's owner
        (
            "x_free_array",
            ["p"],
            ["t_pv"],
            "t_void",
            builder.sequence(builder.let("__owner", _adopt(builder, builder.use("p"), d))),
        ),
    ]


def _module_fn(builder, x, llvm):
    """`module(ll)`: the methods and the `sqlite3_module` defined in `ll`, then `{register, bind_array}`."""

    def lo1(name):
        return _lo(builder, name, 1)

    def fn_t(params, ret, throws):
        return builder.call(
            builder.lower(llvm("fn_throws" if throws else "fn")),
            builder.record(
                entry("params", builder.tuple(*[lo1(t) for t in params])),
                entry("ret", lo1(ret)),
                *([entry("throws", lo1("t_i32"))] if throws else []),
            ),
        )

    def func(name, params, types, ret, throws, fbody):
        """Statements defining the function `name` in `ll` (`arg`) under its type `<name>_fn_t`."""
        return [
            builder.let(name + "_fn_t", fn_t(types, ret, throws)),
            func_fn(builder, "ll_lib", "arg", name, params, name + "_fn_t", fbody),
        ]

    d = _D

    def lo(name):
        return _lo(builder, name, d)

    def throw_unless_ok():
        return builder.if_only(
            builder.not_(builder.equal(builder.use("rc"), _k(builder, "result_ok", d))),
            builder.call(lower_times(builder, builder.field(builder.use("lib"), "throw"), d), builder.use("rc")),
        )

    body = [builder.let("ll_lib", builder.lower(builder.use("lib")))]
    for name, params, types, ret, fbody in _methods(builder):
        body += func(name, params, types, ret, False, fbody)

    def init(form, *args):
        return builder.call(builder.lower(llvm("init_" + form)), args[0] if args else builder.tuple())

    fields = [init("int", builder.number(1))] + [
        init("null") if fn is None else init("ptr", builder.use(fn)) for _, fn in _METHODS
    ]
    body.append(
        builder.let(
            "module_def",
            builder.call(
                builder.lower(llvm("const_def")),
                builder.record(
                    entry("mod", builder.use("arg")),
                    entry("name", builder.string("rarray_module")),
                    entry("ty", lo1("t_module")),
                    entry("init", init("agg", builder.list_new(builder.lower(llvm("init_t")), *fields))),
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
            builder.sequence(
                builder.let(
                    "rc",
                    _x(
                        builder,
                        d,
                        "sqlite3_create_module_v2",
                        builder.use("db"),
                        _text(builder, d, "s_name"),
                        _cast(builder, d, _lo(builder, "module_def", 1), "t_pv"),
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
            builder.sequence(
                # the statement's owner, given up to SQLite, which drops it through the destructor (also when
                # binding fails)
                builder.let("stmt_owner", builder.call(lo("array_clone"), builder.use("a"))),
                builder.let("raw_a", _forget(builder, builder.use("stmt_owner"), d)),
                builder.let(
                    "rc",
                    _x(
                        builder,
                        d,
                        "sqlite3_bind_pointer",
                        builder.use("s"),
                        builder.use("i"),
                        builder.use("raw_a"),
                        _text(builder, d, "s_name"),
                        convert(builder, lo("fn_to_ptr"), _lo(builder, "x_free_array", 1), lo("t_pv")),
                    ),
                ),
                throw_unless_ok(),
            ),
        )
    )
    body.append(
        builder.return_(
            builder.record(entry("register", builder.use("register")), entry("bind_array", builder.use("bind_array")))
        )
    )
    x.append(builder.let("d", builder.define()))
    x.append(builder.option_type_let())
    x.append(builder.let("module_b", builder.define_function(builder.use("d"), "sqlite_rarray.module")))
    x.append(
        builder.function_implementation(
            builder.use("module_b"),
            llvm("mod_t"),
            builder.option_type_some(
                builder.record(
                    entry("register", builder.module_builder.eval_value()),
                    entry("bind_array", builder.module_builder.eval_value()),
                )
            ),
            # a definition function: module code calls it, and the functions it defines throw their errors there
            builder.module_builder.option_some_type(errors_type(builder)),
            builder.stage(builder.module_builder.sequence(body)),
        )
    )
    x.append(builder.finish(builder.use("d")))


def module(builder):
    x = []
    _TG.imports(builder, x, heap=True, libs=("vec",))
    # a text or blob item's bytes go to SQLite from the vec's storage: the sys-only key (registry.py SYS_IMPORTERS)
    x.append(builder.let("vec_sys", builder.import_local("vec_sys", vec.FILE_SYS)))
    x.append(builder.let("vec_data_key", builder.field(builder.use("vec_sys"), "data_key")))
    x.append(builder.let("shared", builder.import_local("shared", box.FILES[box.SHARED])))
    x.append(builder.let("raw", builder.import_local("sqlite", sqlite_raw.FILE)))
    x.append(builder.let("sq", builder.import_local("sqlite", sqlite.FILE)))
    x.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    llvm = llvm_top(builder)
    x.append(builder.let("llvm", builder.use("lib")))
    bind_types(builder, x, llvm)
    # TargetLlvm's helpers read these names
    x.append(builder.let("i64", builder.use("t_i64")))
    x.append(builder.let("pv", builder.use("t_pv")))
    for name in ["ptr_cast", "ptr_to_int", "int_to_ptr", "fn_to_ptr"]:
        x.append(builder.let(name, llvm(name)))
    for name in ["bytes", "db_ref", "stmt_mut"]:
        x.append(builder.let(name, builder.field(builder.use("sq"), name)))
    x.append(builder.let("t_ppv", builder.call(llvm("ptr"), builder.use("t_pv"))))
    x.append(builder.let("t_pi64", builder.call(llvm("ptr"), builder.use("t_i64"))))
    for sname, fields in _STRUCTS:
        fs = [
            builder.call(llvm("field"), builder.record(entry("key", builder.string(f)), entry("ty", builder.use(ft))))
            for f, ft in fields
        ]
        x.append(
            builder.let(
                "t_" + sname,
                builder.call(
                    llvm("struct"),
                    builder.record(entry("name", builder.string(sname)), entry("fields", builder.tuple(*fs))),
                ),
            )
        )
        suffix = _PTRS[sname]
        x.append(builder.let("t_p" + suffix, builder.call(llvm("ptr"), builder.use("t_" + sname))))
    module_fields = [
        builder.call(
            llvm("field"), builder.record(entry("key", builder.string("iVersion")), entry("ty", builder.use("t_i32")))
        )
    ]
    module_fields += [
        builder.call(llvm("field"), builder.record(entry("key", builder.string(m)), entry("ty", builder.use("t_pv"))))
        for m, _ in _METHODS
    ]
    x.append(
        builder.let(
            "t_module",
            builder.call(
                llvm("struct"),
                builder.record(
                    entry("name", builder.string("sqlite3_module")), entry("fields", builder.tuple(*module_fields))
                ),
            ),
        )
    )
    for name, ty in [("null_pv", "t_pv")]:
        x.append(
            builder.let(
                name,
                builder.call(
                    llvm("ref_fn"), builder.record(entry("ref", builder.string("null")), entry("ty", builder.use(ty)))
                ),
            )
        )
    for name, text in [("empty", ""), ("name", NAME), ("schema", SCHEMA)]:
        x.append(
            builder.let(
                "s_" + name,
                builder.call(
                    llvm("cstr_dep"),
                    builder.record(
                        entry("name", builder.string("rarray_" + name)), entry("text", builder.string(text))
                    ),
                ),
            )
        )
    # the elements: a byte vec per text or blob, a vec of the elements built up, then shared as the array
    x.append(builder.let("bytes_vec_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use("t_u8"))))
    x.append(builder.let("bytes_vec", builder.field(builder.use("bytes_vec_r"), "type")))
    x.append(builder.let("bytes_vec_new", builder.field(builder.use("bytes_vec_r"), "new")))
    x.append(
        builder.let(
            "t_value", builder.call(llvm("record"), builder.record(*[entry(f, builder.use(t)) for f, t in _VALUE]))
        )
    )
    x.append(builder.let("values_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use("t_value"))))
    for name, part in [("values", "type"), ("values_ref", "ref"), ("values_mut", "mut"), ("values_new", "new")]:
        x.append(builder.let(name, builder.field(builder.use("values_r"), part)))
    x.append(builder.let("array_r", builder.call(builder.field(builder.use("shared"), "type"), builder.use("values"))))
    for name, part in [
        ("array", "type"),
        ("array_ref", "ref"),
        ("array_new", "new"),
        ("array_clone", "clone"),
        ("array_count", "count"),
    ]:
        x.append(builder.let(name, builder.field(builder.use("array_r"), part)))
    x.append(
        builder.let(
            "array_parts", builder.call(builder.field(builder.use("destructor"), "owner_parts"), builder.use("array"))
        )
    )
    x.append(builder.let("array_raw", builder.field(builder.use("array_parts"), "raw")))
    x.append(builder.let("array_own", builder.field(builder.use("array_parts"), "own")))
    fns = _fns(builder)
    for name, params, types, ret, fbody in fns:
        fn_t = builder.call(
            llvm("fn"),
            builder.record(
                entry("params", builder.tuple(*[builder.use(t) for t in types])), entry("ret", builder.use(ret))
            ),
        )
        x.append(builder.let(name + "_fn_t", fn_t))
        library_function_dependency(builder, x, "lib", name, params, builder.use(name + "_fn_t"), fbody)
    _module_fn(builder, x, llvm)
    members = ["array", "array_ref", "values", "values_ref", "values_mut", "values_new"] + [name for name, *_ in fns]
    fields = [entry(m, builder.use(m)) for m in members] + [
        entry("module", builder.field(builder.use("module_b"), "func"))
    ]
    x.append(builder.return_(builder.record(*fields)))
    return x
