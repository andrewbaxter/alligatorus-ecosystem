"""sqlite-3.51.atz: checked SQLite bindings for the llvm target, over sqlite-raw-3.51.atz (the C API as it is).

The module is a record (no target module argument: its functions are dependencies, `func_dep`, which a module gets
when its code first uses them, once):
- `db` and `stmt` are destructor.atz types over `ptr(void)` whose destroy functions are `sqlite3_close_v2` and
  `sqlite3_finalize`: a binding holding one closes or finalizes it when dropped. `own_db`/`own_stmt` are their
  adopting types, `db_ref`/`stmt_ref`/`stmt_mut` the borrow types the functions take (an owned binding passes as
  one). A connection with statements still unfinalized closes when the last of them is finalized
  (`sqlite3_close_v2`), so statements and their connection drop in any order. An owned connection or statement
  passes to sqlite-raw's externs as it is, for what this module does not cover.
- `bytes` is the byte slice type (slice.atz) every text and blob is passed as, in and out: SQL, bound values, paths,
  parameter names and what is read back; `bytes_of` makes one (`(ptr, len) as bytes_of`, `len` a `usize`).
- The functions that can fail throw the SQLite result code (an `i32`, the primary codes: extended result codes stay
  off) as an llvm exception (`llvm.fn_throws`); the message of a connection's last failure is `errmsg(db)`.
- Misuse SQLite leaves undefined traps (`llvm.trap`): reading a column when no row is ready (before the first
  `step`, after `step` yields false, after `reset`) or past the row's last column, and naming a column past the
  statement's last.

Functions (`db` a `db_ref`, `s` a statement borrow, `i` an `i32`; statement parameters count from 1, columns from 0):
- `open(path, flags)`: the connection to the database at `path` (`:memory:` for a private in-memory database)
  opened with `flags` (the `open_*` constants added up; `open_readwrite + open_create` creates the file when
  missing), as an owned `db`; throws the code when it cannot be opened, `result_cantopen` for a path holding a NUL
  byte.
- `prepare(db, sql)`: the first statement of the SQL text `sql`, as an owned `stmt` (the rest of the text is not
  read); text with no statement in it yields a statement whose `step` throws `result_misuse`.
- `exec(db, sql)`: runs every statement of `sql` in order to completion, the rows of a query discarded; throws the
  first failure's code (the statements before it have run). SQL text (what is left of it, for `exec`) longer than
  C's `int` (2147483647 bytes, `sqlite3_prepare_v2`'s length) traps.
- `step(s)`: runs the statement to its next row: true when a row is ready (read it with the `column_*` functions),
  false when the statement is done (`reset` runs it again); throws the code of a failure.
- `reset(s)` rewinds the statement, keeping its bindings; `clear_bindings(s)` sets every parameter to NULL.
- `bind_null(s, i)`, `bind_int64(s, i, v)` (`i64`), `bind_double(s, i, v)` (`f64`), `bind_text(s, i, b)` and
  `bind_blob(s, i, b)` (`bytes`: SQLite copies them, `SQLITE_TRANSIENT`, through the 64-bit length binds; an empty
  one binds the empty text or blob, never NULL) set parameter `i`; each throws `result_range` for an index out of
  range. `bind_parameter_count(s)` is the number of parameters; `bind_parameter_index(s, name)` the index of the
  parameter `name` (with its prefix, `:a`), 0 when there is none.
- `column_count(s)`, and for the ready row: `column_type(s, i)` (a `type_*` constant), `column_int64(s, i)` (`i64`),
  `column_double(s, i)` (`f64`), `column_text(s, i)` and `column_blob(s, i)` (`bytes`: the value converted as
  SQLite converts it; valid until the next `step`, `reset` or the statement's drop, or another conversion of the
  same column; NULL reads as empty); `column_name(s, i)` (`bytes`, valid while the statement is).
- `changes(db)` (`i64`): the rows the last insert, update or delete changed; `last_insert_rowid(db)` (`i64`);
  `errmsg(db)` (`bytes`, valid until the next call on the connection); `errstr(code)` (`bytes`, static text) the
  English text of a result code; `busy_timeout(db, ms)` makes a locked database wait up to `ms` milliseconds
  (0 turns waiting off); it throws only for a misused connection.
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
CONSTS = [name for name, _ in sqlite_raw.CONSTS if name.split("_")[0] in ("result", "type", "open")]

_TG = TargetLlvm()
# the out-parameter block's bytes: two pointer slots
BLK_BYTES = 16

# Function bodies are staged one level below the module: module bindings arrive lowered once.
_D = 1


def _lo(builder, name):
    return builder.lower(builder.use(name))


def _k(builder, name):
    """The raw layer's constant `name`, in a body."""
    return builder.lower(builder.field(builder.use("raw"), name))


def _x(builder, name, *args):
    """A call of the raw layer's extern `name` (no argument as `()`, one bare, several as a tuple)."""
    arg = builder.tuple(*args) if len(args) != 1 else args[0]
    return builder.call(builder.lower(builder.field(builder.use("raw"), name)), arg)


# (binding, destroy body over `self`): the connection and the statement
_OWNED = [
    ("db", lambda builder: _x(builder, "sqlite3_close_v2", builder.use("self"))),
    ("stmt", lambda builder: _x(builder, "sqlite3_finalize", builder.use("self"))),
]


def _throw(builder, value):
    return builder.call(builder.lower(builder.field(builder.use("lib"), "throw")), value)


def _throw_unless(builder, rc, code):
    """Throws `rc` (a bound result code) when it is not the result code `code`."""
    return builder.if_only(
        builder.not_(builder.equal(builder.use(rc), _k(builder, code))), _throw(builder, builder.use(rc))
    )


def _checked(builder, call_):
    """`call_` (a result code), thrown unless it is `result_ok`; a statement."""
    return builder.sequence(builder.let("rc", call_), _throw_unless(builder, "rc", "result_ok"))


def _slot_ptr(builder, ptr_type, index):
    """The address of slot `index` of the out-parameter block `blk`, as `ptr_type`."""
    return builder.module_builder.operator_add(
        convert(builder, _lo(builder, "ptr_cast"), builder.use("blk_p"), _lo(builder, ptr_type)),
        builder.number(index),
    )


def _raw_at(builder, ptr_type, index):
    """Slot `index` of the out-parameter block `blk` viewed as `ptr_type`: a place."""
    return builder.call(builder.field(_slot_ptr(builder, ptr_type, index), "at"), builder.number(0))


def _blk(builder):
    """Statements binding the out-parameter block (two pointer slots) `blk`, a stack local of the call, and its
    address `blk_p`."""
    return scratch.block(builder, "blk", BLK_BYTES)


def _bytes(builder, ptr, length):
    return builder.module_builder.as_(builder.tuple(ptr, length), _lo(builder, "bytes_of"))


def _c_int(builder, name, n):
    """Statements binding `name` to the byte count `n` (a `usize`) as the C `int` of `sqlite3_prepare_v2`'s `nByte`:
    the one conversion to C's int, trapping past its range (2147483647)."""
    return [
        builder.if_only(builder.module_builder.operator_gt(n, builder.number(2147483647)), _TG.trap(builder, _D)),
        builder.let(name, builder.call(builder.field(n, "wrap"), _lo(builder, "t_i32"))),
    ]


def _c_len(builder, n):
    """The byte count `n` SQLite returned as a C `int` (`sqlite3_column_bytes`: never negative) as a `usize`: the one
    conversion from C's int, lossless there."""
    return builder.call(builder.field(n, "wrap"), _lo(builder, "t_usize"))


def _u64(builder, n):
    """The byte count `n` (a `usize`) as the `sqlite3_uint64` of SQLite's 64-bit length parameters: lossless."""
    return builder.module_builder.as_(n, _lo(builder, "t_u64"))


def _cstr_bytes(builder, ptr):
    """Statements returning the NUL-terminated text at `ptr` (a bound name) as bytes; a null pointer traps."""
    return [
        builder.if_only(builder.equal(builder.use(ptr), _lo(builder, "null_pu8")), _TG.trap(builder, _D)),
        builder.return_(_bytes(builder, builder.use(ptr), builder.call(_lo(builder, "strlen"), builder.use(ptr)))),
    ]


def _column_check(builder, count_extern):
    """Traps unless the column index `i` is under `count_extern(s)` (and not negative)."""
    return [
        builder.let("ncols", _x(builder, count_extern, builder.use("s"))),
        builder.if_only(builder.module_builder.operator_lt(builder.use("i"), builder.number(0)), _TG.trap(builder, _D)),
        builder.if_only(
            builder.module_builder.operator_ge(builder.use("i"), builder.use("ncols")), _TG.trap(builder, _D)
        ),
    ]


def _row_check(builder):
    """Traps unless a row is ready and the column index `i` is one of its columns (`sqlite3_data_count` is 0 when
    no row is ready)."""
    return _column_check(builder, "sqlite3_data_count")


def _fns(builder):
    """(name, parameter names, parameter type bindings, result type binding, throws, body)."""
    fns = []

    def fn(name, params, types, ret, throws, *stmts):
        fns.append((name, params, types, ret, throws, builder.sequence(*stmts)))

    fn(
        "open",
        ["path", "flags"],
        ["bytes", "t_i32"],
        "db",
        True,
        builder.let("pb", builder.use("path")),
        *scratch.cstr_copy(builder, "cpath", "pb"),
        builder.if_only(
            builder.not_(builder.use("cpath_whole")),
            _throw(builder, builder.module_builder.as_(_k(builder, "result_cantopen"), _lo(builder, "t_i32"))),
        ),
        *_blk(builder),
        builder.let(
            "rc",
            _x(
                builder,
                "sqlite3_open_v2",
                builder.use("cpath"),
                _slot_ptr(builder, "t_ppv", 0),
                builder.use("flags"),
                _lo(builder, "null_pu8"),
            ),
        ),
        builder.let("h", builder.module_builder.as_(_raw_at(builder, "t_ppv", 0), _lo(builder, "own_db"))),
        _throw_unless(builder, "rc", "result_ok"),
        builder.return_(builder.call(builder.field(builder.use("h"), "move"), builder.tuple())),
    )
    fn(
        "prepare",
        ["db", "sql"],
        ["db_ref", "bytes"],
        "stmt",
        True,
        *_blk(builder),
        builder.let("q", builder.use("sql")),
        *_c_int(builder, "qn", builder.field(builder.use("q"), "len")),
        builder.let(
            "rc",
            _x(
                builder,
                "sqlite3_prepare_v2",
                builder.use("db"),
                builder.field(builder.use("q"), "data"),
                builder.use("qn"),
                _slot_ptr(builder, "t_ppv", 0),
                _lo(builder, "null_ppu8"),
            ),
        ),
        builder.let("h", builder.module_builder.as_(_raw_at(builder, "t_ppv", 0), _lo(builder, "own_stmt"))),
        _throw_unless(builder, "rc", "result_ok"),
        builder.return_(builder.call(builder.field(builder.use("h"), "move"), builder.tuple())),
    )

    def addr(ptr):
        return convert(builder, _lo(builder, "ptr_to_int"), ptr, _lo(builder, "t_usize"))

    fn(
        "exec",
        ["db", "sql"],
        ["db_ref", "bytes"],
        "t_void",
        True,
        *_blk(builder),
        builder.let("q", builder.use("sql")),
        builder.let("at", builder.field(builder.use("q"), "data")),
        builder.let(
            "end", builder.module_builder.operator_add(addr(builder.use("at")), builder.field(builder.use("q"), "len"))
        ),
        builder.module_builder.labeled(
            "stmts",
            builder.foreach(
                _TG.loop(builder, _D),
                "_",
                builder.sequence(
                    builder.let(
                        "rest", builder.module_builder.operator_sub(builder.use("end"), addr(builder.use("at")))
                    ),
                    builder.if_only(
                        builder.equal(builder.use("rest"), builder.number(0)),
                        builder.module_builder.return_label("stmts"),
                    ),
                    *_c_int(builder, "n", builder.use("rest")),
                    builder.let(
                        "rc",
                        _x(
                            builder,
                            "sqlite3_prepare_v2",
                            builder.use("db"),
                            builder.use("at"),
                            builder.use("n"),
                            _slot_ptr(builder, "t_ppv", 0),
                            _slot_ptr(builder, "t_ppu8", 1),
                        ),
                    ),
                    builder.let(
                        "h", builder.module_builder.as_(_raw_at(builder, "t_ppv", 0), _lo(builder, "own_stmt"))
                    ),
                    _throw_unless(builder, "rc", "result_ok"),
                    builder.module_builder.set(builder.use("at"), _raw_at(builder, "t_ppu8", 1)),
                    # text holding only whitespace or comments prepares no statement
                    builder.if_only(
                        builder.not_(builder.equal(_raw_at(builder, "t_ppv", 0), _lo(builder, "null_pv"))),
                        builder.module_builder.labeled(
                            "rows",
                            builder.foreach(
                                _TG.loop(builder, _D),
                                "_",
                                builder.sequence(
                                    builder.let("src", _x(builder, "sqlite3_step", builder.use("h"))),
                                    builder.if_only(
                                        builder.equal(builder.use("src"), _k(builder, "result_done")),
                                        builder.module_builder.return_label("rows"),
                                    ),
                                    _throw_unless(builder, "src", "result_row"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    fn(
        "step",
        ["s"],
        ["stmt_mut"],
        "t_i1",
        True,
        builder.let("rc", _x(builder, "sqlite3_step", builder.use("s"))),
        builder.if_only(
            builder.not_(builder.equal(builder.use("rc"), _k(builder, "result_row"))),
            _throw_unless(builder, "rc", "result_done"),
        ),
        builder.return_(builder.equal(builder.use("rc"), _k(builder, "result_row"))),
    )
    for name in ["reset", "clear_bindings"]:
        fn(
            name,
            ["s"],
            ["stmt_mut"],
            "t_void",
            False,
            builder.let("rc", _x(builder, "sqlite3_" + name, builder.use("s"))),
        )
    fn(
        "bind_null",
        ["s", "i"],
        ["stmt_mut", "t_i32"],
        "t_void",
        True,
        _checked(builder, _x(builder, "sqlite3_bind_null", builder.use("s"), builder.use("i"))),
    )
    for name, ty in [("bind_int64", "t_i64"), ("bind_double", "t_f64")]:
        fn(
            name,
            ["s", "i", "v"],
            ["stmt_mut", "t_i32", ty],
            "t_void",
            True,
            _checked(builder, _x(builder, "sqlite3_" + name, builder.use("s"), builder.use("i"), builder.use("v"))),
        )
    transient = convert(
        builder,
        _lo(builder, "int_to_ptr"),
        builder.module_builder.as_(builder.number(-1), _lo(builder, "t_i64")),
        _lo(builder, "t_pv"),
    )
    fn(
        "bind_text",
        ["s", "i", "b"],
        ["stmt_mut", "t_i32", "bytes"],
        "t_void",
        True,
        builder.let("v", builder.use("b")),
        builder.let("data", builder.field(builder.use("v"), "data")),
        # an empty slice may have no data pointer, which SQLite reads as NULL: the empty text is a constant
        builder.if_only(
            builder.equal(builder.field(builder.use("v"), "len"), builder.number(0)),
            builder.module_builder.set(
                builder.use("data"),
                builder.module_builder.field(
                    builder.call(_lo(builder, "empty_text"), builder.tuple()), builder.number(0)
                ),
            ),
        ),
        _checked(
            builder,
            _x(
                builder,
                "sqlite3_bind_text64",
                builder.use("s"),
                builder.use("i"),
                builder.use("data"),
                _u64(builder, builder.field(builder.use("v"), "len")),
                transient,
                builder.module_builder.as_(_k(builder, "enc_utf8"), _lo(builder, "t_u8")),
            ),
        ),
    )
    fn(
        "bind_blob",
        ["s", "i", "b"],
        ["stmt_mut", "t_i32", "bytes"],
        "t_void",
        True,
        builder.let("v", builder.use("b")),
        # an empty slice may have no data pointer, which SQLite reads as NULL: the empty blob is a zero blob
        builder.if_else(
            builder.equal(builder.field(builder.use("v"), "len"), builder.number(0)),
            _checked(
                builder,
                _x(
                    builder,
                    "sqlite3_bind_zeroblob",
                    builder.use("s"),
                    builder.use("i"),
                    builder.module_builder.as_(builder.number(0), _lo(builder, "t_i32")),
                ),
            ),
            _checked(
                builder,
                _x(
                    builder,
                    "sqlite3_bind_blob64",
                    builder.use("s"),
                    builder.use("i"),
                    convert(
                        builder, _lo(builder, "ptr_cast"), builder.field(builder.use("v"), "data"), _lo(builder, "t_pv")
                    ),
                    _u64(builder, builder.field(builder.use("v"), "len")),
                    transient,
                ),
            ),
        ),
    )
    fn(
        "bind_parameter_count",
        ["s"],
        ["stmt_ref"],
        "t_i32",
        False,
        builder.return_(_x(builder, "sqlite3_bind_parameter_count", builder.use("s"))),
    )
    fn(
        "bind_parameter_index",
        ["s", "name"],
        ["stmt_ref", "bytes"],
        "t_i32",
        False,
        builder.let("nb", builder.use("name")),
        *scratch.cstr_copy(builder, "cname", "nb"),
        # a name holding a NUL byte names no parameter
        builder.if_only(
            builder.not_(builder.use("cname_whole")),
            builder.return_(builder.module_builder.as_(builder.number(0), _lo(builder, "t_i32"))),
        ),
        builder.return_(_x(builder, "sqlite3_bind_parameter_index", builder.use("s"), builder.use("cname"))),
    )
    fn(
        "column_count",
        ["s"],
        ["stmt_ref"],
        "t_i32",
        False,
        builder.return_(_x(builder, "sqlite3_column_count", builder.use("s"))),
    )
    for name, ty in [("column_type", "t_i32"), ("column_int64", "t_i64"), ("column_double", "t_f64")]:
        fn(
            name,
            ["s", "i"],
            ["stmt_ref", "t_i32"],
            ty,
            False,
            *_row_check(builder),
            builder.return_(_x(builder, "sqlite3_" + name, builder.use("s"), builder.use("i"))),
        )
    # The data pointer first, then its byte count (the count is of the conversion the pointer read made).
    fn(
        "column_text",
        ["s", "i"],
        ["stmt_ref", "t_i32"],
        "bytes",
        False,
        *_row_check(builder),
        builder.let("data", _x(builder, "sqlite3_column_text", builder.use("s"), builder.use("i"))),
        builder.return_(
            _bytes(
                builder,
                builder.use("data"),
                _c_len(builder, _x(builder, "sqlite3_column_bytes", builder.use("s"), builder.use("i"))),
            )
        ),
    )
    fn(
        "column_blob",
        ["s", "i"],
        ["stmt_ref", "t_i32"],
        "bytes",
        False,
        *_row_check(builder),
        builder.let(
            "data",
            convert(
                builder,
                _lo(builder, "ptr_cast"),
                _x(builder, "sqlite3_column_blob", builder.use("s"), builder.use("i")),
                _lo(builder, "t_pu8"),
            ),
        ),
        builder.return_(
            _bytes(
                builder,
                builder.use("data"),
                _c_len(builder, _x(builder, "sqlite3_column_bytes", builder.use("s"), builder.use("i"))),
            )
        ),
    )
    fn(
        "column_name",
        ["s", "i"],
        ["stmt_ref", "t_i32"],
        "bytes",
        False,
        *_column_check(builder, "sqlite3_column_count"),
        builder.let("name", _x(builder, "sqlite3_column_name", builder.use("s"), builder.use("i"))),
        *_cstr_bytes(builder, "name"),
    )
    fn(
        "changes",
        ["db"],
        ["db_ref"],
        "t_i64",
        False,
        builder.return_(_x(builder, "sqlite3_changes64", builder.use("db"))),
    )
    fn(
        "last_insert_rowid",
        ["db"],
        ["db_ref"],
        "t_i64",
        False,
        builder.return_(_x(builder, "sqlite3_last_insert_rowid", builder.use("db"))),
    )
    fn(
        "errmsg",
        ["db"],
        ["db_ref"],
        "bytes",
        False,
        builder.let("m", _x(builder, "sqlite3_errmsg", builder.use("db"))),
        *_cstr_bytes(builder, "m"),
    )
    fn(
        "errstr",
        ["code"],
        ["t_i32"],
        "bytes",
        False,
        builder.let("m", _x(builder, "sqlite3_errstr", builder.use("code"))),
        *_cstr_bytes(builder, "m"),
    )
    fn(
        "busy_timeout",
        ["db", "ms"],
        ["db_ref", "t_i32"],
        "t_void",
        True,
        _checked(builder, _x(builder, "sqlite3_busy_timeout", builder.use("db"), builder.use("ms"))),
    )
    return fns


def module(builder):
    x = []
    llvm = scratch.prelude(builder, x, "sqlite", sqlite_raw.FILE, [BLK_BYTES])
    x.append(builder.let("t_ppv", builder.call(llvm("ptr"), builder.use("t_pv"))))
    x.append(builder.let("t_ppu8", builder.call(llvm("ptr"), builder.use("t_pu8"))))
    for name, ty in [("null_pv", "t_pv"), ("null_pu8", "t_pu8"), ("null_ppu8", "t_ppu8")]:
        x.append(
            builder.let(
                name,
                builder.call(
                    llvm("ref_fn"), builder.record(entry("ref", builder.string("null")), entry("ty", builder.use(ty)))
                ),
            )
        )
    x.append(
        builder.let(
            "empty_text",
            builder.call(
                llvm("cstr_dep"),
                builder.record(entry("name", builder.string("sqlite_empty")), entry("text", builder.string(""))),
            ),
        )
    )
    for name, destroy in _OWNED:
        scratch.owned(builder, x, name, "t_pv", lambda destroy=destroy: destroy(builder))
    fns = _fns(builder)
    for name, params, types, ret, throws, fbody in fns:
        fn_t = builder.call(
            llvm("fn_throws" if throws else "fn"),
            builder.record(
                entry("params", builder.tuple(*[builder.use(t) for t in types])),
                entry("ret", builder.use(ret)),
                *([entry("throws", builder.use("t_i32"))] if throws else []),
            ),
        )
        x.append(builder.let(name + "_fn_t", fn_t))
        library_function_dependency(builder, x, "lib", name, params, builder.use(name + "_fn_t"), fbody)
    members = ["db", "own_db", "db_ref", "stmt", "own_stmt", "stmt_ref", "stmt_mut", "bytes", "bytes_of"]
    members += [name for name, *_ in fns]
    fields = [entry(m, builder.use(m)) for m in members] + [
        entry(c, builder.field(builder.use("raw"), c)) for c in CONSTS
    ]
    x.append(builder.return_(builder.record(*fields)))
    return x
