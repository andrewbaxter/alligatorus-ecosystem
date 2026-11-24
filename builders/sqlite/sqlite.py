"""sqlite-3.51.atz: checked SQLite bindings for the llvm target, over sqlite-raw-3.51.atz (the C API as it is).

The module is a record (no target module argument: its functions are dependencies, `function_dependency`, which a module
gets when its code first uses them, once):
- `db` and `stmt` are destructor.atz types over `ptr(void)` whose destroy functions are `sqlite3_close_v2` and
  `sqlite3_finalize`: a binding holding one closes or finalizes it when dropped. `own_db`/`own_stmt` are their
  adopting types, `db_ref`/`stmt_ref`/`stmt_mut` the borrow types the functions take (an owned binding passes as
  one). A connection with statements still unfinalized closes when the last of them is finalized
  (`sqlite3_close_v2`), so statements and their connection drop in any order. An owned connection or statement
  passes to sqlite-raw's externs as it is, for what this module does not cover.
- `bytes` is the byte slice type (slice.atz) every text and blob is passed as, in and out: SQL, bound values, paths,
  parameter names and what is read back; `bytes_of` makes one (`(ptr, len) as bytes_of`, `len` a `usize`).
- The functions that can fail throw the SQLite result code (an `i32`, the primary codes: extended result codes stay
  off) as an llvm exception (`llvm.function_throws`); the message of a connection's last failure is `errmsg(db)`.
- Misuse SQLite leaves undefined traps (`llvm.trap`): reading a column when no row is ready (before the first
  `step`, after `step` yields false, after `reset`) or past the row's last column, and naming a column past the
  statement's last.

Functions (`db` a `db_ref`, `statement` a statement borrow, `index` an `i32`; statement parameters count from 1, columns
from 0):
- `open(path, flags)`: the connection to the database at `path` (`:memory:` for a private in-memory database)
  opened with `flags` (the `open_*` constants added up; `open_readwrite + open_create` creates the file when
  missing), as an owned `db`; throws the code when it cannot be opened, `result_cantopen` for a path holding a NUL
  byte.
- `prepare(db, sql)`: the first statement of the SQL text `sql`, as an owned `stmt` (the rest of the text is not
  read); text with no statement in it yields a statement whose `step` throws `result_misuse`.
- `exec(db, sql)`: runs every statement of `sql` in order to completion, the rows of a query discarded; throws the
  first failure's code (the statements before it have run). SQL text (what is left of it, for `exec`) longer than
  C's `int` (2147483647 bytes, `sqlite3_prepare_v2`'s length) traps.
- `step(statement)`: runs the statement to its next row: true when a row is ready (read it with the `column_*`
  functions), false when the statement is done (`reset` runs it again); throws the code of a failure.
- `reset(statement)` rewinds the statement, keeping its bindings; `clear_bindings(statement)` sets every parameter to
  NULL.
- `bind_null(statement, index)`, `bind_int64(statement, index, value)` (`i64`), `bind_double(statement, index, value)`
  (`f64`), `bind_text(statement, index, text)` and `bind_blob(statement, index, blob)` (`bytes`: SQLite copies them,
  `SQLITE_TRANSIENT`, through the 64-bit length binds; an empty one binds the empty text or blob, never NULL) set
  parameter `index`; each throws `result_range` for an index out of range. `bind_parameter_count(statement)` is the
  number of parameters; `bind_parameter_index(statement, name)` the index of the parameter `name` (with its prefix,
  `:a`), 0 when there is none.
- `column_count(statement)`, and for the ready row: `column_type(statement, index)` (a `type_*` constant),
  `column_int64(statement, index)` (`i64`), `column_double(statement, index)` (`f64`), `column_text(statement, index)`
  and `column_blob(statement, index)` (`bytes`: the value converted as SQLite converts it; valid until the next `step`,
  `reset` or the statement's drop, or another conversion of the same column; NULL reads as empty);
  `column_name(statement, index)` (`bytes`, valid while the statement is).
- `changes(db)` (`i64`): the rows the last insert, update or delete changed; `last_insert_rowid(db)` (`i64`);
  `errmsg(db)` (`bytes`, valid until the next call on the connection); `errstr(code)` (`bytes`, static text) the
  English text of a result code; `busy_timeout(db, milliseconds)` makes a locked database wait up to `milliseconds`
  milliseconds (0 turns waiting off); it throws only for a misused connection.
- Constants, sqlite-raw's: `result_<name>`, `type_<name>`, `open_<name>`.

The text slices this module yields are not tracked by lifetimes.atz: nothing stops one being read after what it
points into is gone (the next `step`, the statement's drop). Out-parameters (the connection and statement
`sqlite3_open_v2` and `sqlite3_prepare_v2` write back) and the NUL-terminated copies of paths and parameter names go
through heap blocks (libc) owned for the call; an allocation that fails traps, as does a column name SQLite fails to
make.
"""

from ..eco_mb import entry
from ..llvm import scratch
from ..target_mb import TargetLlvm, convert, library_function_dependency
from . import sqlite_raw

FILE = "sqlite-3.51.atz"

# The raw layer's constants this module re-exports.
CONSTANTS = [name for name, _ in sqlite_raw.CONSTANTS if name.split("_")[0] in ("result", "type", "open")]

_TARGET = TargetLlvm()
# the out-parameter block's bytes: two pointer slots
BLOCK_BYTES = 16

# Function bodies are staged one level below the module: module bindings arrive lowered once.
_DEPTH = 1


def _lowered_use(builder, name):
    return builder.lower(builder.use(name))


def _raw_constant(builder, name):
    """The raw layer's constant `name`, in a body."""
    return builder.lower(builder.field(builder.use("raw"), name))


def _raw_call(builder, name, *arguments):
    """A call of the raw layer's extern `name` (no argument as `()`, one bare, several as a tuple)."""
    argument = builder.tuple(*arguments) if len(arguments) != 1 else arguments[0]
    return builder.call(builder.lower(builder.field(builder.use("raw"), name)), argument)


# (binding, destroy body over `self`): the connection and the statement
_OWNED = [
    ("db", lambda builder: _raw_call(builder, "sqlite3_close_v2", builder.use("self"))),
    ("stmt", lambda builder: _raw_call(builder, "sqlite3_finalize", builder.use("self"))),
]


def _throw(builder, value):
    return builder.call(builder.lower(builder.field(builder.use("lib"), "throw")), value)


def _throw_unless(builder, result_code, code):
    """Throws `result_code` (a bound result code) when it is not the result code `code`."""
    return builder.if_only(
        builder.not_(builder.equal(builder.use(result_code), _raw_constant(builder, code))),
        _throw(builder, builder.use(result_code)),
    )


def _checked(builder, call_):
    """`call_` (a result code), thrown unless it is `result_ok`; a statement."""
    return builder.sequence(builder.let("result_code", call_), _throw_unless(builder, "result_code", "result_ok"))


def _slot_pointer(builder, pointer_type, index):
    """The address of slot `index` of the out-parameter block `block`, as `pointer_type`."""
    return builder.module_builder.operator_add(
        convert(
            builder, _lowered_use(builder, "pointer_cast"), builder.use("block_p"), _lowered_use(builder, pointer_type)
        ),
        builder.number(index),
    )


def _raw_at(builder, pointer_type, index):
    """Slot `index` of the out-parameter block `block` viewed as `pointer_type`: a place."""
    return builder.call(builder.field(_slot_pointer(builder, pointer_type, index), "at"), builder.number(0))


def _block(builder):
    """Statements binding the out-parameter block (two pointer slots) `block`, a stack local of the call, and its
    address `block_p`."""
    return scratch.block(builder, "block", BLOCK_BYTES)


def _bytes(builder, pointer, length):
    return builder.module_builder.as_(builder.tuple(pointer, length), _lowered_use(builder, "bytes_of"))


def _as_c_int(builder, name, count):
    """Statements binding `name` to the byte count `count` (a `usize`) as the C `int` of `sqlite3_prepare_v2`'s `nByte`:
    the one conversion to C's int, trapping past its range (2147483647)."""
    return [
        builder.if_only(
            builder.module_builder.operator_gt(count, builder.number(2147483647)), _TARGET.trap(builder, _DEPTH)
        ),
        builder.let(name, builder.call(builder.field(count, "wrap"), _lowered_use(builder, "type_i32"))),
    ]


def _from_c_length(builder, count):
    """The byte count `count` SQLite returned as a C `int` (`sqlite3_column_bytes`: never negative) as a `usize`: the
    one conversion from C's int, lossless there."""
    return builder.call(builder.field(count, "wrap"), _lowered_use(builder, "type_usize"))


def _as_u64(builder, count):
    """The byte count `count` (a `usize`) as the `sqlite3_uint64` of SQLite's 64-bit length parameters: lossless."""
    return builder.module_builder.as_(count, _lowered_use(builder, "type_u64"))


def _c_string_bytes(builder, pointer):
    """Statements returning the NUL-terminated text at `pointer` (a bound name) as bytes; a null pointer traps."""
    return [
        builder.if_only(
            builder.equal(builder.use(pointer), _lowered_use(builder, "null_pointer_u8")), _TARGET.trap(builder, _DEPTH)
        ),
        builder.return_(
            _bytes(builder, builder.use(pointer), builder.call(_lowered_use(builder, "strlen"), builder.use(pointer)))
        ),
    ]


def _column_check(builder, count_extern):
    """Traps unless the column index `index` is under `count_extern(statement)` (and not negative)."""
    return [
        builder.let("columns", _raw_call(builder, count_extern, builder.use("statement"))),
        builder.if_only(
            builder.module_builder.operator_lt(builder.use("index"), builder.number(0)), _TARGET.trap(builder, _DEPTH)
        ),
        builder.if_only(
            builder.module_builder.operator_ge(builder.use("index"), builder.use("columns")),
            _TARGET.trap(builder, _DEPTH),
        ),
    ]


def _row_check(builder):
    """Traps unless a row is ready and the column index `index` is one of its columns (`sqlite3_data_count` is 0 when
    no row is ready)."""
    return _column_check(builder, "sqlite3_data_count")


def _functions(builder):
    """(name, parameter names, parameter type bindings, result type binding, throws, body)."""
    functions = []

    def function(name, parameters, types, return_type, throws, *statements):
        functions.append((name, parameters, types, return_type, throws, builder.sequence(*statements)))

    function(
        "open",
        ["path", "flags"],
        ["bytes", "type_i32"],
        "db",
        True,
        builder.let("path_bytes", builder.use("path")),
        *scratch.c_string_copy(builder, "c_path", "path_bytes"),
        builder.if_only(
            builder.not_(builder.use("c_path_whole")),
            _throw(
                builder,
                builder.module_builder.as_(
                    _raw_constant(builder, "result_cantopen"), _lowered_use(builder, "type_i32")
                ),
            ),
        ),
        *_block(builder),
        builder.let(
            "result_code",
            _raw_call(
                builder,
                "sqlite3_open_v2",
                builder.use("c_path"),
                _slot_pointer(builder, "type_pointer_pointer_void", 0),
                builder.use("flags"),
                _lowered_use(builder, "null_pointer_u8"),
            ),
        ),
        builder.let(
            "handle",
            builder.module_builder.as_(
                _raw_at(builder, "type_pointer_pointer_void", 0), _lowered_use(builder, "own_db")
            ),
        ),
        _throw_unless(builder, "result_code", "result_ok"),
        builder.return_(builder.call(builder.field(builder.use("handle"), "move"), builder.tuple())),
    )
    function(
        "prepare",
        ["db", "sql"],
        ["db_ref", "bytes"],
        "stmt",
        True,
        *_block(builder),
        builder.let("sql_text", builder.use("sql")),
        *_as_c_int(builder, "sql_length", builder.field(builder.use("sql_text"), "len")),
        builder.let(
            "result_code",
            _raw_call(
                builder,
                "sqlite3_prepare_v2",
                builder.use("db"),
                builder.field(builder.use("sql_text"), "data"),
                builder.use("sql_length"),
                _slot_pointer(builder, "type_pointer_pointer_void", 0),
                _lowered_use(builder, "null_pointer_pointer_u8"),
            ),
        ),
        builder.let(
            "handle",
            builder.module_builder.as_(
                _raw_at(builder, "type_pointer_pointer_void", 0), _lowered_use(builder, "own_stmt")
            ),
        ),
        _throw_unless(builder, "result_code", "result_ok"),
        builder.return_(builder.call(builder.field(builder.use("handle"), "move"), builder.tuple())),
    )

    def address(pointer):
        return convert(
            builder, _lowered_use(builder, "pointer_to_integer"), pointer, _lowered_use(builder, "type_usize")
        )

    function(
        "exec",
        ["db", "sql"],
        ["db_ref", "bytes"],
        "type_void",
        True,
        *_block(builder),
        builder.let("sql_text", builder.use("sql")),
        builder.let("at", builder.field(builder.use("sql_text"), "data")),
        builder.let(
            "end",
            builder.module_builder.operator_add(
                address(builder.use("at")), builder.field(builder.use("sql_text"), "len")
            ),
        ),
        builder.module_builder.labeled(
            "statements",
            builder.foreach(
                _TARGET.loop(builder, _DEPTH),
                "_",
                builder.sequence(
                    builder.let(
                        "rest", builder.module_builder.operator_sub(builder.use("end"), address(builder.use("at")))
                    ),
                    builder.if_only(
                        builder.equal(builder.use("rest"), builder.number(0)),
                        builder.module_builder.return_label("statements"),
                    ),
                    *_as_c_int(builder, "length", builder.use("rest")),
                    builder.let(
                        "result_code",
                        _raw_call(
                            builder,
                            "sqlite3_prepare_v2",
                            builder.use("db"),
                            builder.use("at"),
                            builder.use("length"),
                            _slot_pointer(builder, "type_pointer_pointer_void", 0),
                            _slot_pointer(builder, "type_pointer_pointer_u8", 1),
                        ),
                    ),
                    builder.let(
                        "handle",
                        builder.module_builder.as_(
                            _raw_at(builder, "type_pointer_pointer_void", 0), _lowered_use(builder, "own_stmt")
                        ),
                    ),
                    _throw_unless(builder, "result_code", "result_ok"),
                    builder.module_builder.set(builder.use("at"), _raw_at(builder, "type_pointer_pointer_u8", 1)),
                    # text holding only whitespace or comments prepares no statement
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                _raw_at(builder, "type_pointer_pointer_void", 0),
                                _lowered_use(builder, "null_pointer_void"),
                            )
                        ),
                        builder.module_builder.labeled(
                            "rows",
                            builder.foreach(
                                _TARGET.loop(builder, _DEPTH),
                                "_",
                                builder.sequence(
                                    builder.let("step_code", _raw_call(builder, "sqlite3_step", builder.use("handle"))),
                                    builder.if_only(
                                        builder.equal(builder.use("step_code"), _raw_constant(builder, "result_done")),
                                        builder.module_builder.return_label("rows"),
                                    ),
                                    _throw_unless(builder, "step_code", "result_row"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    function(
        "step",
        ["statement"],
        ["stmt_mut"],
        "type_i1",
        True,
        builder.let("result_code", _raw_call(builder, "sqlite3_step", builder.use("statement"))),
        builder.if_only(
            builder.not_(builder.equal(builder.use("result_code"), _raw_constant(builder, "result_row"))),
            _throw_unless(builder, "result_code", "result_done"),
        ),
        builder.return_(builder.equal(builder.use("result_code"), _raw_constant(builder, "result_row"))),
    )
    for name in ["reset", "clear_bindings"]:
        function(
            name,
            ["statement"],
            ["stmt_mut"],
            "type_void",
            False,
            builder.let("result_code", _raw_call(builder, "sqlite3_" + name, builder.use("statement"))),
        )
    function(
        "bind_null",
        ["statement", "index"],
        ["stmt_mut", "type_i32"],
        "type_void",
        True,
        _checked(builder, _raw_call(builder, "sqlite3_bind_null", builder.use("statement"), builder.use("index"))),
    )
    for name, type_name in [("bind_int64", "type_i64"), ("bind_double", "type_f64")]:
        function(
            name,
            ["statement", "index", "value"],
            ["stmt_mut", "type_i32", type_name],
            "type_void",
            True,
            _checked(
                builder,
                _raw_call(
                    builder, "sqlite3_" + name, builder.use("statement"), builder.use("index"), builder.use("value")
                ),
            ),
        )
    transient = convert(
        builder,
        _lowered_use(builder, "integer_to_pointer"),
        builder.module_builder.as_(builder.number(-1), _lowered_use(builder, "type_i64")),
        _lowered_use(builder, "type_pointer_void"),
    )
    function(
        "bind_text",
        ["statement", "index", "text"],
        ["stmt_mut", "type_i32", "bytes"],
        "type_void",
        True,
        builder.let("value", builder.use("text")),
        builder.let("data", builder.field(builder.use("value"), "data")),
        # an empty slice may have no data pointer, which SQLite reads as NULL: the empty text is a constant
        builder.if_only(
            builder.equal(builder.field(builder.use("value"), "len"), builder.number(0)),
            builder.module_builder.set(
                builder.use("data"),
                builder.module_builder.field(
                    builder.call(_lowered_use(builder, "empty_text"), builder.tuple()), builder.number(0)
                ),
            ),
        ),
        _checked(
            builder,
            _raw_call(
                builder,
                "sqlite3_bind_text64",
                builder.use("statement"),
                builder.use("index"),
                builder.use("data"),
                _as_u64(builder, builder.field(builder.use("value"), "len")),
                transient,
                builder.module_builder.as_(_raw_constant(builder, "encoding_utf8"), _lowered_use(builder, "type_u8")),
            ),
        ),
    )
    function(
        "bind_blob",
        ["statement", "index", "blob"],
        ["stmt_mut", "type_i32", "bytes"],
        "type_void",
        True,
        builder.let("value", builder.use("blob")),
        # an empty slice may have no data pointer, which SQLite reads as NULL: the empty blob is a zero blob
        builder.if_else(
            builder.equal(builder.field(builder.use("value"), "len"), builder.number(0)),
            _checked(
                builder,
                _raw_call(
                    builder,
                    "sqlite3_bind_zeroblob",
                    builder.use("statement"),
                    builder.use("index"),
                    builder.module_builder.as_(builder.number(0), _lowered_use(builder, "type_i32")),
                ),
            ),
            _checked(
                builder,
                _raw_call(
                    builder,
                    "sqlite3_bind_blob64",
                    builder.use("statement"),
                    builder.use("index"),
                    convert(
                        builder,
                        _lowered_use(builder, "pointer_cast"),
                        builder.field(builder.use("value"), "data"),
                        _lowered_use(builder, "type_pointer_void"),
                    ),
                    _as_u64(builder, builder.field(builder.use("value"), "len")),
                    transient,
                ),
            ),
        ),
    )
    function(
        "bind_parameter_count",
        ["statement"],
        ["stmt_ref"],
        "type_i32",
        False,
        builder.return_(_raw_call(builder, "sqlite3_bind_parameter_count", builder.use("statement"))),
    )
    function(
        "bind_parameter_index",
        ["statement", "name"],
        ["stmt_ref", "bytes"],
        "type_i32",
        False,
        builder.let("name_bytes", builder.use("name")),
        *scratch.c_string_copy(builder, "c_name", "name_bytes"),
        # a name holding a NUL byte names no parameter
        builder.if_only(
            builder.not_(builder.use("c_name_whole")),
            builder.return_(builder.module_builder.as_(builder.number(0), _lowered_use(builder, "type_i32"))),
        ),
        builder.return_(
            _raw_call(builder, "sqlite3_bind_parameter_index", builder.use("statement"), builder.use("c_name"))
        ),
    )
    function(
        "column_count",
        ["statement"],
        ["stmt_ref"],
        "type_i32",
        False,
        builder.return_(_raw_call(builder, "sqlite3_column_count", builder.use("statement"))),
    )
    for name, type_name in [("column_type", "type_i32"), ("column_int64", "type_i64"), ("column_double", "type_f64")]:
        function(
            name,
            ["statement", "index"],
            ["stmt_ref", "type_i32"],
            type_name,
            False,
            *_row_check(builder),
            builder.return_(_raw_call(builder, "sqlite3_" + name, builder.use("statement"), builder.use("index"))),
        )
    # The data pointer first, then its byte count (the count is of the conversion the pointer read made).
    function(
        "column_text",
        ["statement", "index"],
        ["stmt_ref", "type_i32"],
        "bytes",
        False,
        *_row_check(builder),
        builder.let("data", _raw_call(builder, "sqlite3_column_text", builder.use("statement"), builder.use("index"))),
        builder.return_(
            _bytes(
                builder,
                builder.use("data"),
                _from_c_length(
                    builder, _raw_call(builder, "sqlite3_column_bytes", builder.use("statement"), builder.use("index"))
                ),
            )
        ),
    )
    function(
        "column_blob",
        ["statement", "index"],
        ["stmt_ref", "type_i32"],
        "bytes",
        False,
        *_row_check(builder),
        builder.let(
            "data",
            convert(
                builder,
                _lowered_use(builder, "pointer_cast"),
                _raw_call(builder, "sqlite3_column_blob", builder.use("statement"), builder.use("index")),
                _lowered_use(builder, "type_pointer_u8"),
            ),
        ),
        builder.return_(
            _bytes(
                builder,
                builder.use("data"),
                _from_c_length(
                    builder, _raw_call(builder, "sqlite3_column_bytes", builder.use("statement"), builder.use("index"))
                ),
            )
        ),
    )
    function(
        "column_name",
        ["statement", "index"],
        ["stmt_ref", "type_i32"],
        "bytes",
        False,
        *_column_check(builder, "sqlite3_column_count"),
        builder.let("name", _raw_call(builder, "sqlite3_column_name", builder.use("statement"), builder.use("index"))),
        *_c_string_bytes(builder, "name"),
    )
    function(
        "changes",
        ["db"],
        ["db_ref"],
        "type_i64",
        False,
        builder.return_(_raw_call(builder, "sqlite3_changes64", builder.use("db"))),
    )
    function(
        "last_insert_rowid",
        ["db"],
        ["db_ref"],
        "type_i64",
        False,
        builder.return_(_raw_call(builder, "sqlite3_last_insert_rowid", builder.use("db"))),
    )
    function(
        "errmsg",
        ["db"],
        ["db_ref"],
        "bytes",
        False,
        builder.let("message", _raw_call(builder, "sqlite3_errmsg", builder.use("db"))),
        *_c_string_bytes(builder, "message"),
    )
    function(
        "errstr",
        ["code"],
        ["type_i32"],
        "bytes",
        False,
        builder.let("message", _raw_call(builder, "sqlite3_errstr", builder.use("code"))),
        *_c_string_bytes(builder, "message"),
    )
    function(
        "busy_timeout",
        ["db", "milliseconds"],
        ["db_ref", "type_i32"],
        "type_void",
        True,
        _checked(builder, _raw_call(builder, "sqlite3_busy_timeout", builder.use("db"), builder.use("milliseconds"))),
    )
    return functions


def module(builder):
    statements = []
    llvm = scratch.prelude(builder, statements, "sqlite", sqlite_raw.FILE, [BLOCK_BYTES])
    statements.append(
        builder.let("type_pointer_pointer_void", builder.call(llvm("pointer"), builder.use("type_pointer_void")))
    )
    statements.append(
        builder.let("type_pointer_pointer_u8", builder.call(llvm("pointer"), builder.use("type_pointer_u8")))
    )
    for name, type_name in [
        ("null_pointer_void", "type_pointer_void"),
        ("null_pointer_u8", "type_pointer_u8"),
        ("null_pointer_pointer_u8", "type_pointer_pointer_u8"),
    ]:
        statements.append(
            builder.let(
                name,
                builder.call(
                    llvm("reference_function"),
                    builder.record(entry("ref", builder.string("null")), entry("type", builder.use(type_name))),
                ),
            )
        )
    statements.append(
        builder.let(
            "empty_text",
            builder.call(
                llvm("c_string_dependency"),
                builder.record(entry("name", builder.string("sqlite_empty")), entry("text", builder.string(""))),
            ),
        )
    )
    for name, destroy in _OWNED:
        scratch.owned(builder, statements, name, "type_pointer_void", lambda destroy=destroy: destroy(builder))
    functions = _functions(builder)
    for name, parameters, types, return_type, throws, function_body in functions:
        function_type = builder.call(
            llvm("function_throws" if throws else "function"),
            builder.record(
                entry("parameters", builder.tuple(*[builder.use(type_name) for type_name in types])),
                entry("return_type", builder.use(return_type)),
                *([entry("throws", builder.use("type_i32"))] if throws else []),
            ),
        )
        statements.append(builder.let(name + "_function_type", function_type))
        library_function_dependency(
            builder, statements, "lib", name, parameters, builder.use(name + "_function_type"), function_body
        )
    members = ["db", "own_db", "db_ref", "stmt", "own_stmt", "stmt_ref", "stmt_mut", "bytes", "bytes_of"]
    members += [name for name, *_ in functions]
    fields = [entry(member, builder.use(member)) for member in members] + [
        entry(constant, builder.field(builder.use("raw"), constant)) for constant in CONSTANTS
    ]
    statements.append(builder.return_(builder.record(*fields)))
    return statements
