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

The module record (no target module argument: these are dependencies, `function_dependency`):
- `values_new(())`: no elements, as an owned `values`.
- `push_null(elements)`, `push_int64(elements, value)` (`i64`), `push_double(elements, value)` (`f64`),
  `push_text(elements, data)` and `push_blob(elements, data)` (sqlite-3.51.atz's `bytes`, copied) append an element to
  `elements` (a `values_mut`); an empty text or blob is the empty text or blob, never NULL.
- `new(elements)`: the elements `elements` (moved) as an owned `array`.
- `len(array_view)` (`usize`): the number of elements; `reference_count(array_view)` (`i64`): the number of owners of
  the array (the bindings', one per statement parameter it is bound to, one per cursor reading it; rusqlite's
  `Rc::strong_count`, shared's `count`).
- `module(llvm_module)` (`llvm_module` the llvm module of the app) defines the virtual table's methods (C functions
  SQLite calls) and its `sqlite3_module` (a constant struct) in `llvm_module`, and yields `{register, bind_array}`,
  functions of `llvm_module`: `register(db)` (`db` sqlite-3.51.atz's `db_ref`) registers the eponymous-only module
  `rarray` on the connection (`sqlite3_create_module_v2`), and `bind_array(statement, index, array_view)` (`statement` a
  `stmt_mut`, `index` an `i32`, `array_view` an `array_ref`) binds the array to parameter `index`
  (`sqlite3_bind_pointer` under the pointer type `rarray`: a clone given up to SQLite with destructor-sys.atz's
  `forget`, its destructor adopting it back and dropping it); both throw the SQLite result code (an `i32`), `bind_array`
  `result_range` for an index out of range.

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

from ..llvm.app import module_function as func_fn
from ..collections import vec
from ..eco_mb import entry
from ..llvm.extern import bind_types, llvm_field_accessor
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

_TARGET = TargetLlvm()

# The module's name and the pointer type of a bound array.
NAME = "rarray"

SCHEMA = "CREATE TABLE x(value,pointer hidden)"

# Column numbers: the value, the hidden pointer argument
_COLUMN_POINTER = 1

# The element: SQLite's datatype code, the integer, the real, the text or blob bytes (an owned byte vec, empty for the
# other kinds).
_VALUE = [("kind", "type_i32"), ("int", "type_i64"), ("real", "type_f64"), ("bytes", "bytes_vec")]

# (struct, [(field, type binding)]): SQLite's table and cursor bases (the cursor with the scan's state after it: the
# row's index into the elements and the cursor's own owner of the array, a block pointer, null for none), the
# planner's structures
_STRUCTS = [
    ("sqlite3_vtab", [("pModule", "type_pointer_void"), ("nRef", "type_i32"), ("zErrMsg", "type_pointer_u8")]),
    ("rarray_cursor", [("pVtab", "type_pointer_void"), ("row", "type_usize"), ("arr", "type_pointer_void")]),
    (
        "sqlite3_index_constraint",
        [("iColumn", "type_i32"), ("op", "type_u8"), ("usable", "type_u8"), ("iTermOffset", "type_i32")],
    ),
    ("sqlite3_index_constraint_usage", [("argvIndex", "type_i32"), ("omit", "type_u8")]),
    (
        "sqlite3_index_info",
        [
            ("nConstraint", "type_i32"),
            ("aConstraint", "type_pointer_constraint"),
            ("nOrderBy", "type_i32"),
            ("aOrderBy", "type_pointer_void"),
            ("aConstraintUsage", "type_pointer_usage"),
            ("idxNum", "type_i32"),
            ("idxStr", "type_pointer_u8"),
            ("needToFreeIdxStr", "type_i32"),
            ("orderByConsumed", "type_i32"),
            ("estimatedCost", "type_f64"),
            ("estimatedRows", "type_i64"),
            ("idxFlags", "type_i32"),
            ("colUsed", "type_u64"),
        ],
    ),
]

# Each struct's pointer type is bound as `t_p<suffix>`, right after the struct (before the structs that refer to it).
_POINTER_SUFFIXES = {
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


def _lowered_use(builder, name, depth):
    return lower_times(builder, builder.use(name), depth)


def _raw_constant(builder, name, depth):
    """The raw layer's constant `name`, `depth` stages below the module."""
    return lower_times(builder, builder.field(builder.use("raw"), name), depth)


def _raw_call(builder, depth, name, *arguments):
    """A call of the raw layer's extern `name`, `depth` stages below the module."""
    argument = builder.tuple(*arguments) if len(arguments) != 1 else arguments[0]
    return builder.call(lower_times(builder, builder.field(builder.use("raw"), name), depth), argument)


def _cast(builder, depth, value, type_name):
    return convert(
        builder, _lowered_use(builder, "pointer_cast", depth), value, _lowered_use(builder, type_name, depth)
    )


def _field_at(builder, pointer, field):
    """The field `field` of the struct `pointer` points at: a place."""
    return builder.field(pointer_at(builder, pointer, builder.number(0)), field)


def _elem(builder, pointer, index):
    """The address of element `index` of the array at the typed pointer `pointer`."""
    return builder.module_builder.operator_add(pointer, index)


def _i32_constant(builder, depth, value):
    return builder.module_builder.as_(builder.number(value), _lowered_use(builder, "type_i32", depth))


def _i64_constant(builder, depth, value):
    return builder.module_builder.as_(builder.number(value), _lowered_use(builder, "type_i64", depth))


def _text(builder, depth, name):
    """The data pointer of the constant text dependency `name`."""
    return builder.module_builder.field(
        builder.call(_lowered_use(builder, name, depth), builder.tuple()), builder.number(0)
    )


def _adopt(builder, pointer, depth):
    """The block pointer `pointer` (`ptr(void)`) of an array owner given up with `forget`, adopted back as an owner (its
    drop releases that owner's count)."""
    return builder.module_builder.as_(
        builder.module_builder.as_(pointer, _lowered_use(builder, "array_raw", depth)),
        _lowered_use(builder, "array_own", depth),
    )


def _forget(builder, owner, depth):
    """The owner binding `owner` given up (destructor-sys's `forget`): its block pointer, its count with it."""
    return sys_forget(
        builder, owner, lower_times(builder, builder.field(builder.use("destructor"), "forget_key"), depth)
    )


def _values(builder, array):
    """The elements (the shared vec, borrowed shared) of the array `array` (a borrow, an owner or the raw handle)."""
    return builder.call(builder.field(array, "get"), builder.tuple())


def _value(builder, kind, depth, int_=None, real=None, bytes_=None):
    """An element of the kind `kind`: its integer, real and bytes (an owned byte vec), each zero or empty when not
    given."""
    return builder.module_builder.as_(
        builder.record(
            entry("kind", _i32_constant(builder, depth, _KINDS[kind])),
            entry("int", _i64_constant(builder, depth, 0) if int_ is None else int_),
            entry(
                "real",
                (
                    builder.module_builder.as_(builder.number(0.0), _lowered_use(builder, "type_f64", depth))
                    if real is None
                    else real
                ),
            ),
            entry(
                "bytes",
                (
                    builder.call(_lowered_use(builder, "bytes_vec_new", depth), builder.tuple())
                    if bytes_ is None
                    else bytes_
                ),
            ),
        ),
        _lowered_use(builder, "type_value", depth),
    )


def _push(builder, value, *before):
    """The body of a push onto `elements`: `before` statements, then `value` appended."""
    return builder.sequence(*before, builder.call(builder.field(builder.use("elements"), "push"), value))


def _copied(builder, kind):
    """The body of a push of the bytes `data` (bound) as an element of the kind `kind`: a byte vec copy of them."""
    return _push(
        builder,
        _value(builder, kind, 1, bytes_=builder.call(builder.field(builder.use("copy"), "move"), builder.tuple())),
        builder.let("copy", builder.call(_lowered_use(builder, "bytes_vec_new", 1), builder.tuple())),
        builder.call(builder.field(builder.use("copy"), "extend"), builder.use("data")),
    )


def _wide(builder, value, depth):
    """The i32 `value` as an i64."""
    return builder.call(
        builder.field(builder.module_builder.as_(value, _lowered_use(builder, "type_i32", depth)), "wrap"),
        _lowered_use(builder, "type_i64", depth),
    )


def _rowid(builder, row, depth):
    """The rowid (an `i64`, from 1) of the row at the element index `row` (a `usize`, under the array's length): the
    one conversion of an index to SQLite's integer, lossless (a vec's length fits an `i64`)."""
    return builder.call(
        builder.field(builder.module_builder.operator_add(row, builder.number(1)), "wrap"),
        _lowered_use(builder, "type_i64", depth),
    )


def _functions(builder):
    """(name, parameter names, parameter type bindings, result type binding, body): the module's dependencies."""
    functions = [
        ("push_null", ["elements"], ["values_mut"], "type_void", _push(builder, _value(builder, "null", 1))),
        (
            "push_int64",
            ["elements", "value"],
            ["values_mut", "type_i64"],
            "type_void",
            _push(builder, _value(builder, "integer", 1, int_=builder.use("value"))),
        ),
        (
            "push_double",
            ["elements", "value"],
            ["values_mut", "type_f64"],
            "type_void",
            _push(builder, _value(builder, "float", 1, real=builder.use("value"))),
        ),
        ("push_text", ["elements", "data"], ["values_mut", "bytes"], "type_void", _copied(builder, "text")),
        ("push_blob", ["elements", "data"], ["values_mut", "bytes"], "type_void", _copied(builder, "blob")),
        (
            "new",
            ["elements"],
            ["values"],
            "array",
            builder.sequence(
                builder.return_(
                    builder.call(
                        _lowered_use(builder, "array_new", 1),
                        builder.call(builder.field(builder.use("elements"), "move"), builder.tuple()),
                    )
                )
            ),
        ),
        (
            "len",
            ["array_view"],
            ["array_ref"],
            "type_usize",
            builder.sequence(builder.return_(builder.field(_values(builder, builder.use("array_view")), "len"))),
        ),
        (
            "reference_count",
            ["array_view"],
            ["array_ref"],
            "type_i64",
            builder.sequence(
                builder.return_(
                    _wide(builder, builder.call(_lowered_use(builder, "array_count", 1), builder.use("array_view")), 1)
                )
            ),
        ),
    ]
    return functions


# The methods SQLite calls, as C functions of the app's module (`module(llvm_module)`): (binding, parameter names,
# parameter type bindings, result type binding, body), the bodies two stages below the module.
_DEPTH = 2


def _code(builder, name):
    """The raw layer's result code `name` as an `i32`, in a method."""
    return builder.module_builder.as_(_raw_constant(builder, name, _DEPTH), _lowered_use(builder, "type_i32", _DEPTH))


def _result_ok(builder):
    return builder.return_(_code(builder, "result_ok"))


def _methods(builder):
    depth = _DEPTH

    def lowered(name):
        return _lowered_use(builder, name, depth)

    cursor_use = builder.use("cursor_struct")

    def cursor():
        return builder.let("cursor_struct", _cast(builder, depth, builder.use("cursor"), "type_pointer_cursor"))

    def allocate(size, out):
        """A zeroed block of `size` bytes from `sqlite3_malloc64` written to the out-parameter `out`, or
        `result_nomem` returned; binds `block`."""
        return [
            builder.let(
                "block",
                _raw_call(
                    builder,
                    depth,
                    "sqlite3_malloc64",
                    builder.module_builder.as_(builder.number(size), lowered("type_u64")),
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("block"), lowered("null_pointer_void")),
                builder.return_(_code(builder, "result_nomem")),
            ),
            builder.let(
                "zeroed",
                builder.call(
                    lower_times(builder, builder.field(builder.use("heap"), "memset"), depth),
                    builder.tuple(
                        builder.use("block"),
                        _i32_constant(builder, depth, 0),
                        builder.module_builder.as_(builder.number(size), lowered("type_u64")),
                    ),
                ),
            ),
            builder.module_builder.set(pointer_at(builder, builder.use(out), builder.number(0)), builder.use("block")),
        ]

    info = builder.use("info_struct")
    best_index = builder.sequence(
        builder.let("info_struct", _cast(builder, depth, builder.use("info"), "type_pointer_info")),
        builder.let("pointer_index", builder.module_builder.as_(builder.boolean(False), lowered("type_i1"))),
        builder.let("i", _i32_constant(builder, depth, 0)),
        builder.module_builder.labeled(
            "constraints",
            builder.foreach(
                _TARGET.loop(builder, depth),
                "_",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("i"), _field_at(builder, info, "nConstraint")),
                        builder.module_builder.return_label("constraints"),
                    ),
                    builder.let(
                        "constraint", _elem(builder, _field_at(builder, info, "aConstraint"), builder.use("i"))
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.equal(_field_at(builder, builder.use("constraint"), "usable"), builder.number(0))
                        ),
                        builder.if_only(
                            builder.equal(
                                _field_at(builder, builder.use("constraint"), "op"),
                                _raw_constant(builder, "index_constraint_eq", depth),
                            ),
                            builder.if_only(
                                builder.equal(
                                    _field_at(builder, builder.use("constraint"), "iColumn"),
                                    builder.number(_COLUMN_POINTER),
                                ),
                                builder.sequence(
                                    builder.module_builder.set(
                                        builder.use("pointer_index"),
                                        builder.module_builder.as_(builder.boolean(True), lowered("type_i1")),
                                    ),
                                    builder.let(
                                        "usage",
                                        _elem(builder, _field_at(builder, info, "aConstraintUsage"), builder.use("i")),
                                    ),
                                    builder.module_builder.set(
                                        _field_at(builder, builder.use("usage"), "argvIndex"),
                                        _i32_constant(builder, depth, 1),
                                    ),
                                    builder.module_builder.set(
                                        _field_at(builder, builder.use("usage"), "omit"),
                                        builder.module_builder.as_(builder.number(1), lowered("type_u8")),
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
            builder.use("pointer_index"),
            builder.sequence(
                builder.module_builder.set(
                    _field_at(builder, info, "estimatedCost"),
                    builder.module_builder.as_(builder.number(1.0), lowered("type_f64")),
                ),
                builder.module_builder.set(
                    _field_at(builder, info, "estimatedRows"), _i64_constant(builder, depth, 100)
                ),
                builder.module_builder.set(_field_at(builder, info, "idxNum"), _i32_constant(builder, depth, 1)),
            ),
            builder.sequence(
                builder.module_builder.set(
                    _field_at(builder, info, "estimatedCost"),
                    builder.module_builder.as_(builder.number(2147483647.0), lowered("type_f64")),
                ),
                builder.module_builder.set(
                    _field_at(builder, info, "estimatedRows"), _i64_constant(builder, depth, 2147483647)
                ),
                builder.module_builder.set(_field_at(builder, info, "idxNum"), _i32_constant(builder, depth, 0)),
            ),
        ),
        _result_ok(builder),
    )

    def held():
        """The cursor's array (its owner's raw handle), bound as `held_array`."""
        return builder.let(
            "held_array", builder.module_builder.as_(_field_at(builder, cursor_use, "arr"), lowered("array_raw"))
        )

    def has_array():
        return builder.not_(builder.equal(_field_at(builder, cursor_use, "arr"), lowered("null_pointer_void")))

    def release():
        """The cursor's owner of its array (if any) dropped."""
        return builder.if_only(
            has_array(),
            builder.sequence(
                builder.let("__held", _adopt(builder, _field_at(builder, cursor_use, "arr"), depth)),
                builder.module_builder.set(_field_at(builder, cursor_use, "arr"), lowered("null_pointer_void")),
            ),
        )

    def row_length():
        """The cursor's array's length (0 for none), bound as `length`."""
        return [
            builder.let("length", builder.module_builder.as_(builder.number(0), lowered("type_usize"))),
            builder.if_only(
                has_array(),
                builder.sequence(
                    held(),
                    builder.module_builder.set(
                        builder.use("length"), builder.field(_values(builder, builder.use("held_array")), "len")
                    ),
                ),
            ),
        ]

    def item(field, *more):
        """The field `field` (then each of `more`) of the cursor's row's element (`held_array` and `row` bound)."""
        place = builder.field(
            builder.call(builder.field(_values(builder, builder.use("held_array")), "at"), builder.use("row")), field
        )
        for member in more:
            place = builder.field(place, member)
        return place

    transient = convert(
        builder, lowered("integer_to_pointer"), _i64_constant(builder, depth, -1), lowered("type_pointer_void")
    )
    column = builder.sequence(
        cursor(),
        builder.if_only(builder.equal(builder.use("column"), builder.number(_COLUMN_POINTER)), _result_ok(builder)),
        builder.if_only(builder.not_(has_array()), _result_ok(builder)),
        held(),
        builder.let("row", _field_at(builder, cursor_use, "row")),
        builder.let("kind", item("kind")),
        builder.let("bytes_length", item("bytes", "len")),
        builder.let(
            "bytes_data",
            _cast(
                builder,
                depth,
                builder.module_builder.field(item("bytes"), _lowered_use(builder, "vec_data_key", depth)),
                "type_pointer_u8",
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("kind"), builder.number(_KINDS["null"])),
            _raw_call(builder, depth, "sqlite3_result_null", builder.use("context")),
        ),
        builder.if_only(
            builder.equal(builder.use("kind"), builder.number(_KINDS["integer"])),
            _raw_call(builder, depth, "sqlite3_result_int64", builder.use("context"), item("int")),
        ),
        builder.if_only(
            builder.equal(builder.use("kind"), builder.number(_KINDS["float"])),
            _raw_call(builder, depth, "sqlite3_result_double", builder.use("context"), item("real")),
        ),
        builder.if_only(
            builder.equal(builder.use("kind"), builder.number(_KINDS["text"])),
            builder.sequence(
                builder.let("text_data", builder.use("bytes_data")),
                # the empty text may have no data, which SQLite would read as NULL: it is a constant
                builder.if_only(
                    builder.equal(builder.use("bytes_length"), builder.number(0)),
                    builder.module_builder.set(builder.use("text_data"), _text(builder, depth, "string_empty")),
                ),
                _raw_call(
                    builder,
                    depth,
                    "sqlite3_result_text64",
                    builder.use("context"),
                    builder.use("text_data"),
                    builder.module_builder.as_(builder.use("bytes_length"), lowered("type_u64")),
                    transient,
                    _raw_constant(builder, "encoding_utf8", depth),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("kind"), builder.number(_KINDS["blob"])),
            builder.if_else(
                builder.equal(builder.use("bytes_length"), builder.number(0)),
                _raw_call(
                    builder, depth, "sqlite3_result_zeroblob", builder.use("context"), _i32_constant(builder, depth, 0)
                ),
                _raw_call(
                    builder,
                    depth,
                    "sqlite3_result_blob64",
                    builder.use("context"),
                    _cast(builder, depth, builder.use("bytes_data"), "type_pointer_void"),
                    builder.module_builder.as_(builder.use("bytes_length"), lowered("type_u64")),
                    transient,
                ),
            ),
        ),
        _result_ok(builder),
    )
    return [
        (
            "x_connect",
            ["db", "aux", "argc", "argv", "pp_vtab", "err"],
            [
                "type_pointer_void",
                "type_pointer_void",
                "type_i32",
                "type_pointer_void",
                "type_pointer_pointer_void",
                "type_pointer_void",
            ],
            "type_i32",
            builder.sequence(
                builder.let(
                    "result_code",
                    _raw_call(
                        builder,
                        depth,
                        "sqlite3_declare_vtab",
                        builder.use("db"),
                        _text(builder, depth, "string_schema"),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.equal(builder.use("result_code"), _raw_constant(builder, "result_ok", depth))),
                    builder.return_(builder.use("result_code")),
                ),
                *allocate(_VTAB_SIZE, "pp_vtab"),
                _result_ok(builder),
            ),
        ),
        ("x_best_index", ["vtab", "info"], ["type_pointer_void", "type_pointer_void"], "type_i32", best_index),
        (
            "x_disconnect",
            ["vtab"],
            ["type_pointer_void"],
            "type_i32",
            builder.sequence(_raw_call(builder, depth, "sqlite3_free", builder.use("vtab")), _result_ok(builder)),
        ),
        (
            "x_open",
            ["vtab", "pp_cursor"],
            ["type_pointer_void", "type_pointer_pointer_void"],
            "type_i32",
            builder.sequence(*allocate(_CURSOR_SIZE, "pp_cursor"), _result_ok(builder)),
        ),
        (
            "x_close",
            ["cursor"],
            ["type_pointer_void"],
            "type_i32",
            builder.sequence(
                cursor(),
                release(),
                _raw_call(builder, depth, "sqlite3_free", builder.use("cursor")),
                _result_ok(builder),
            ),
        ),
        (
            "x_filter",
            ["cursor", "idx_num", "idx_str", "argc", "argv"],
            ["type_pointer_void", "type_i32", "type_pointer_u8", "type_i32", "type_pointer_pointer_void"],
            "type_i32",
            builder.sequence(
                cursor(),
                release(),
                # the statement's owner, borrowed for a clone of the cursor's own (rusqlite's `Rc` clone)
                builder.if_only(
                    builder.module_builder.operator_gt(builder.use("idx_num"), builder.number(0)),
                    builder.sequence(
                        builder.let(
                            "bound",
                            _raw_call(
                                builder,
                                depth,
                                "sqlite3_value_pointer",
                                pointer_at(builder, builder.use("argv"), builder.number(0)),
                                _text(builder, depth, "string_name"),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(builder.equal(builder.use("bound"), lowered("null_pointer_void"))),
                            builder.sequence(
                                builder.let("statement_owner", _adopt(builder, builder.use("bound"), depth)),
                                builder.let(
                                    "mine", builder.call(lowered("array_clone"), builder.use("statement_owner"))
                                ),
                                builder.module_builder.set(
                                    _field_at(builder, cursor_use, "arr"), _forget(builder, builder.use("mine"), depth)
                                ),
                                _forget(builder, builder.use("statement_owner"), depth),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.set(
                    _field_at(builder, cursor_use, "row"),
                    builder.module_builder.as_(builder.number(0), lowered("type_usize")),
                ),
                _result_ok(builder),
            ),
        ),
        (
            "x_next",
            ["cursor"],
            ["type_pointer_void"],
            "type_i32",
            builder.sequence(
                cursor(),
                builder.module_builder.set(
                    _field_at(builder, cursor_use, "row"),
                    builder.module_builder.operator_add(_field_at(builder, cursor_use, "row"), builder.number(1)),
                ),
                _result_ok(builder),
            ),
        ),
        (
            "x_eof",
            ["cursor"],
            ["type_pointer_void"],
            "type_i32",
            builder.sequence(
                cursor(),
                *row_length(),
                builder.if_only(
                    builder.module_builder.operator_ge(_field_at(builder, cursor_use, "row"), builder.use("length")),
                    builder.return_(_i32_constant(builder, depth, 1)),
                ),
                builder.return_(_i32_constant(builder, depth, 0)),
            ),
        ),
        (
            "x_column",
            ["cursor", "context", "column"],
            ["type_pointer_void", "type_pointer_void", "type_i32"],
            "type_i32",
            column,
        ),
        (
            "x_rowid",
            ["cursor", "p_rowid"],
            ["type_pointer_void", "type_pointer_i64"],
            "type_i32",
            builder.sequence(
                cursor(),
                builder.module_builder.set(
                    pointer_at(builder, builder.use("p_rowid"), builder.number(0)),
                    _rowid(builder, _field_at(builder, cursor_use, "row"), depth),
                ),
                _result_ok(builder),
            ),
        ),
        # the bound array's destructor: drops the statement's owner
        (
            "x_free_array",
            ["pointer"],
            ["type_pointer_void"],
            "type_void",
            builder.sequence(builder.let("__owner", _adopt(builder, builder.use("pointer"), depth))),
        ),
    ]


def _module_function(builder, statements, llvm):
    """`module(llvm_module)`: the methods and the `sqlite3_module` defined in `llvm_module`, then `{register,
    bind_array}`."""

    def lowered_once(name):
        return _lowered_use(builder, name, 1)

    def function_type(parameters, return_type, throws):
        return builder.call(
            builder.lower(llvm("function_throws" if throws else "function")),
            builder.record(
                entry("parameters", builder.tuple(*[lowered_once(type_name) for type_name in parameters])),
                entry("return_type", lowered_once(return_type)),
                *([entry("throws", lowered_once("type_i32"))] if throws else []),
            ),
        )

    def function(name, parameters, types, return_type, throws, function_body):
        """Statements defining the function `name` in `llvm_module` (`arg`) under its type `<name>_fn_t`."""
        return [
            builder.let(name + "_function_type", function_type(types, return_type, throws)),
            func_fn(builder, "llvm_library", "arg", name, parameters, name + "_function_type", function_body),
        ]

    depth = _DEPTH

    def lowered(name):
        return _lowered_use(builder, name, depth)

    def throw_unless_ok():
        return builder.if_only(
            builder.not_(builder.equal(builder.use("result_code"), _raw_constant(builder, "result_ok", depth))),
            builder.call(
                lower_times(builder, builder.field(builder.use("lib"), "throw"), depth), builder.use("result_code")
            ),
        )

    body = [builder.let("llvm_library", builder.lower(builder.use("lib")))]
    for name, parameters, types, return_type, function_body in _methods(builder):
        body += function(name, parameters, types, return_type, False, function_body)

    def initializer(form, *arguments):
        return builder.call(builder.lower(llvm("initializer_" + form)), arguments[0] if arguments else builder.tuple())

    fields = [initializer("integer", builder.number(1))] + [
        initializer("null") if function_name is None else initializer("pointer", builder.use(function_name))
        for _, function_name in _METHODS
    ]
    body.append(
        builder.let(
            "module_def",
            builder.call(
                builder.lower(llvm("constant_definition")),
                builder.record(
                    entry("module", builder.use("arg")),
                    entry("name", builder.string("rarray_module")),
                    entry("type", lowered_once("type_module")),
                    entry(
                        "init",
                        initializer("aggregate", builder.list_new(builder.lower(llvm("initializer_type")), *fields)),
                    ),
                ),
            ),
        )
    )
    body.extend(
        function(
            "register",
            ["db"],
            ["db_ref"],
            "type_void",
            True,
            builder.sequence(
                builder.let(
                    "result_code",
                    _raw_call(
                        builder,
                        depth,
                        "sqlite3_create_module_v2",
                        builder.use("db"),
                        _text(builder, depth, "string_name"),
                        _cast(builder, depth, _lowered_use(builder, "module_def", 1), "type_pointer_void"),
                        lowered("null_pointer_void"),
                        lowered("null_pointer_void"),
                    ),
                ),
                throw_unless_ok(),
            ),
        )
    )
    body.extend(
        function(
            "bind_array",
            ["statement", "index", "array_view"],
            ["stmt_mut", "type_i32", "array_ref"],
            "type_void",
            True,
            builder.sequence(
                # the statement's owner, given up to SQLite, which drops it through the destructor (also when
                # binding fails)
                builder.let("statement_owner", builder.call(lowered("array_clone"), builder.use("array_view"))),
                builder.let("raw_array", _forget(builder, builder.use("statement_owner"), depth)),
                builder.let(
                    "result_code",
                    _raw_call(
                        builder,
                        depth,
                        "sqlite3_bind_pointer",
                        builder.use("statement"),
                        builder.use("index"),
                        builder.use("raw_array"),
                        _text(builder, depth, "string_name"),
                        convert(
                            builder,
                            lowered("function_to_pointer"),
                            _lowered_use(builder, "x_free_array", 1),
                            lowered("type_pointer_void"),
                        ),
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
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    statements.append(
        builder.let("module_definition", builder.define_function(builder.use("definer"), "sqlite_rarray.module"))
    )
    statements.append(
        builder.function_implementation(
            builder.use("module_definition"),
            llvm("module_type"),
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
    statements.append(builder.finish(builder.use("definer")))


def module(builder):
    statements = []
    _TARGET.imports(builder, statements, heap=True, libraries=("vec",))
    # a text or blob item's bytes go to SQLite from the vec's storage: the sys-only key (registry.py SYS_IMPORTERS)
    statements.append(builder.let("vec_sys", builder.import_local("vec_sys", vec.FILE_SYS)))
    statements.append(builder.let("vec_data_key", builder.field(builder.use("vec_sys"), "data_key")))
    statements.append(builder.let("shared", builder.import_local("shared", box.FILES[box.SHARED])))
    statements.append(builder.let("raw", builder.import_local("sqlite", sqlite_raw.FILE)))
    statements.append(builder.let("sqlite", builder.import_local("sqlite", sqlite.FILE)))
    statements.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    llvm = llvm_field_accessor(builder)
    statements.append(builder.let("llvm", builder.use("lib")))
    bind_types(builder, statements, llvm)
    # TargetLlvm's helpers read these names
    statements.append(builder.let("i64", builder.use("type_i64")))
    statements.append(builder.let("pointer_void", builder.use("type_pointer_void")))
    for name in ["pointer_cast", "pointer_to_integer", "integer_to_pointer", "function_to_pointer"]:
        statements.append(builder.let(name, llvm(name)))
    for name in ["bytes", "db_ref", "stmt_mut"]:
        statements.append(builder.let(name, builder.field(builder.use("sqlite"), name)))
    statements.append(
        builder.let("type_pointer_pointer_void", builder.call(llvm("pointer"), builder.use("type_pointer_void")))
    )
    statements.append(builder.let("type_pointer_i64", builder.call(llvm("pointer"), builder.use("type_i64"))))
    for struct_name, fields in _STRUCTS:
        struct_fields = [
            builder.call(
                llvm("field"),
                builder.record(entry("key", builder.string(field)), entry("type", builder.use(field_type))),
            )
            for field, field_type in fields
        ]
        statements.append(
            builder.let(
                "type_" + struct_name,
                builder.call(
                    llvm("struct"),
                    builder.record(
                        entry("name", builder.string(struct_name)), entry("fields", builder.tuple(*struct_fields))
                    ),
                ),
            )
        )
        suffix = _POINTER_SUFFIXES[struct_name]
        statements.append(
            builder.let("type_pointer_" + suffix, builder.call(llvm("pointer"), builder.use("type_" + struct_name)))
        )
    module_fields = [
        builder.call(
            llvm("field"),
            builder.record(entry("key", builder.string("iVersion")), entry("type", builder.use("type_i32"))),
        )
    ]
    module_fields += [
        builder.call(
            llvm("field"),
            builder.record(entry("key", builder.string(method)), entry("type", builder.use("type_pointer_void"))),
        )
        for method, _ in _METHODS
    ]
    statements.append(
        builder.let(
            "type_module",
            builder.call(
                llvm("struct"),
                builder.record(
                    entry("name", builder.string("sqlite3_module")), entry("fields", builder.tuple(*module_fields))
                ),
            ),
        )
    )
    for name, type_name in [("null_pointer_void", "type_pointer_void")]:
        statements.append(
            builder.let(
                name,
                builder.call(
                    llvm("reference_function"),
                    builder.record(entry("ref", builder.string("null")), entry("type", builder.use(type_name))),
                ),
            )
        )
    for name, text in [("empty", ""), ("name", NAME), ("schema", SCHEMA)]:
        statements.append(
            builder.let(
                "string_" + name,
                builder.call(
                    llvm("c_string_dependency"),
                    builder.record(
                        entry("name", builder.string("rarray_" + name)), entry("text", builder.string(text))
                    ),
                ),
            )
        )
    # the elements: a byte vec per text or blob, a vec of the elements built up, then shared as the array
    statements.append(
        builder.let("bytes_vec_info", builder.call(builder.field(builder.use("vec"), "type"), builder.use("type_u8")))
    )
    statements.append(builder.let("bytes_vec", builder.field(builder.use("bytes_vec_info"), "type")))
    statements.append(builder.let("bytes_vec_new", builder.field(builder.use("bytes_vec_info"), "new")))
    statements.append(
        builder.let(
            "type_value",
            builder.call(
                llvm("record"), builder.record(*[entry(field, builder.use(type_name)) for field, type_name in _VALUE])
            ),
        )
    )
    statements.append(
        builder.let("values_info", builder.call(builder.field(builder.use("vec"), "type"), builder.use("type_value")))
    )
    for name, part in [("values", "type"), ("values_ref", "ref"), ("values_mut", "mut"), ("values_new", "new")]:
        statements.append(builder.let(name, builder.field(builder.use("values_info"), part)))
    statements.append(
        builder.let("array_info", builder.call(builder.field(builder.use("shared"), "type"), builder.use("values")))
    )
    for name, part in [
        ("array", "type"),
        ("array_ref", "ref"),
        ("array_new", "new"),
        ("array_clone", "clone"),
        ("array_count", "count"),
    ]:
        statements.append(builder.let(name, builder.field(builder.use("array_info"), part)))
    statements.append(
        builder.let(
            "array_parts", builder.call(builder.field(builder.use("destructor"), "owner_parts"), builder.use("array"))
        )
    )
    statements.append(builder.let("array_raw", builder.field(builder.use("array_parts"), "raw")))
    statements.append(builder.let("array_own", builder.field(builder.use("array_parts"), "own")))
    functions = _functions(builder)
    for name, parameters, types, return_type, function_body in functions:
        function_type = builder.call(
            llvm("function"),
            builder.record(
                entry("parameters", builder.tuple(*[builder.use(type_name) for type_name in types])),
                entry("return_type", builder.use(return_type)),
            ),
        )
        statements.append(builder.let(name + "_function_type", function_type))
        library_function_dependency(
            builder, statements, "lib", name, parameters, builder.use(name + "_function_type"), function_body
        )
    _module_function(builder, statements, llvm)
    members = ["array", "array_ref", "values", "values_ref", "values_mut", "values_new"] + [
        name for name, *_ in functions
    ]
    fields = [entry(method, builder.use(method)) for method in members] + [
        entry("module", builder.field(builder.use("module_definition"), "func"))
    ]
    statements.append(builder.return_(builder.record(*fields)))
    return statements
