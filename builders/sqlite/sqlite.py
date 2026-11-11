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
  parameter names and what is read back; `bytes_of` makes one (`(ptr, len) as bytes_of`).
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
  first failure's code (the statements before it have run).
- `step(s)`: runs the statement to its next row: true when a row is ready (read it with the `column_*` functions),
  false when the statement is done (`reset` runs it again); throws the code of a failure.
- `reset(s)` rewinds the statement, keeping its bindings; `clear_bindings(s)` sets every parameter to NULL.
- `bind_null(s, i)`, `bind_int64(s, i, v)` (`i64`), `bind_double(s, i, v)` (`f64`), `bind_text(s, i, b)` and
  `bind_blob(s, i, b)` (`bytes`: SQLite copies them, `SQLITE_TRANSIENT`; an empty one binds the empty text or blob,
  never NULL) set parameter `i`; each throws `result_range` for an index out of range. `bind_parameter_count(s)` is
  the number of parameters; `bind_parameter_index(s, name)` the index of the parameter `name` (with its prefix,
  `:a`), 0 when there is none.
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

from ..eco_mb import p
from ..llvm.extern import bind_types, llvm_top
from ..memory import destructor
from ..target_mb import LLVM, TargetKind, conv, lib_func_dep
from . import sqlite_raw

FILE = "sqlite-3.51.atz"

# The raw layer's constants this module re-exports.
CONSTS = [name for name, _ in sqlite_raw.CONSTS if name.split("_")[0] in ("result", "type", "open")]

_TG = TargetKind(LLVM)

# Function bodies are staged one level below the module: module bindings arrive lowered once.
_D = 1


def _lo(e, name):
    return e.lower(e.v(name))


def _k(e, name):
    """The raw layer's constant `name`, in a body."""
    return e.lower(e.fld(e.v("raw"), name))


def _x(e, name, *args):
    """A call of the raw layer's extern `name` (no argument as `()`, one bare, several as a tuple)."""
    arg = e.tup(*args) if len(args) != 1 else args[0]
    return e.call(e.lower(e.fld(e.v("raw"), name)), arg)


# (binding, destroy body over `self`): the connection, the statement and a heap block
_OWNED = [
    ("db", lambda e: _x(e, "sqlite3_close_v2", e.v("self"))),
    ("stmt", lambda e: _x(e, "sqlite3_finalize", e.v("self"))),
    ("mem", lambda e: _TG.free(e, e.v("self"), _D)),
]


def _throw(e, value):
    return e.call(e.lower(e.fld(e.v("lib"), "throw")), value)


def _throw_unless(e, rc, code):
    """Throws `rc` (a bound result code) when it is not the result code `code`."""
    return e.if_only(e.not_(e.eq(e.v(rc), _k(e, code))), _throw(e, e.v(rc)))


def _checked(e, call_):
    """`call_` (a result code), thrown unless it is `result_ok`; a statement."""
    return e.seq(e.let("rc", call_), _throw_unless(e, "rc", "result_ok"))


def _slot_ptr(e, ptr_type, index):
    """The address of slot `index` of the out-parameter block `blk`, as `ptr_type`."""
    return e.mb.operator_add(
        conv(e, _lo(e, "ptr_cast"), e.call(e.fld(e.v("blk"), "raw"), e.tup()), _lo(e, ptr_type)),
        e.n(index),
    )


def _raw_at(e, ptr_type, index):
    """Slot `index` of the out-parameter block `blk` viewed as `ptr_type`: a place."""
    return e.call(e.fld(_slot_ptr(e, ptr_type, index), "at"), e.n(0))


def _blk(e):
    """The out-parameter block (two pointer slots), owned by the call."""
    return e.let("blk", e.mb.as_(_TG.malloc(e, e.n(16), _D), _lo(e, "own_mem")))


def _bytes(e, ptr, length):
    return e.mb.as_(e.tup(ptr, length), _lo(e, "bytes_of"))


def _cstr_len(e, ptr):
    """The length of the NUL-terminated text at `ptr` (a bound `ptr(u8)`) as `i32`."""
    return e.call(e.fld(e.call(_lo(e, "strlen"), e.v(ptr)), "wrap"), _lo(e, "t_i32"))


def _cstr_bytes(e, ptr):
    """Statements returning the NUL-terminated text at `ptr` (a bound name) as bytes; a null pointer traps."""
    return [
        e.if_only(e.eq(e.v(ptr), _lo(e, "null_pu8")), _TG.trap(e, _D)),
        e.ret(_bytes(e, e.v(ptr), _cstr_len(e, ptr))),
    ]


def _cstr_copy(e, name, b):
    """Statements binding `name` to a NUL-terminated copy (a `ptr(u8)` into a heap block owned by the call) of the
    bound bytes `b`, and `<name>_whole` to whether the copy reads as all of them (no NUL byte among them)."""
    n = e.fld(e.v(b), "len")
    return [
        e.let(name + "_m", e.mb.as_(_TG.malloc(e, e.mb.operator_add(n, e.n(1)), _D), _lo(e, "own_mem"))),
        e.let(name, conv(e, _lo(e, "ptr_cast"), e.call(e.fld(e.v(name + "_m"), "raw"), e.tup()), _lo(e, "t_pu8"))),
        # an empty slice may have no data pointer, which memcpy must not be given
        e.if_only(
            e.not_(e.eq(n, e.n(0))),
            e.seq(
                e.let(
                    name + "_c",
                    e.call(
                        _lo(e, "memcpy"),
                        e.tup(
                            conv(e, _lo(e, "ptr_cast"), e.v(name), _lo(e, "t_pv")),
                            conv(e, _lo(e, "ptr_cast"), e.fld(e.v(b), "data"), _lo(e, "t_pv")),
                            _TG.size(e, n, _D),
                        ),
                    ),
                )
            ),
        ),
        e.mb.set(e.call(e.fld(e.v(name), "at"), n), e.mb.as_(e.n(0), _lo(e, "t_u8"))),
        e.let(name + "_whole", e.eq(_cstr_len(e, name), n)),
    ]


def _column_check(e, count_extern):
    """Traps unless the column index `i` is under `count_extern(s)` (and not negative)."""
    return [
        e.let("ncols", _x(e, count_extern, e.v("s"))),
        e.if_only(e.mb.operator_lt(e.v("i"), e.n(0)), _TG.trap(e, _D)),
        e.if_only(e.mb.operator_ge(e.v("i"), e.v("ncols")), _TG.trap(e, _D)),
    ]


def _row_check(e):
    """Traps unless a row is ready and the column index `i` is one of its columns (`sqlite3_data_count` is 0 when
    no row is ready)."""
    return _column_check(e, "sqlite3_data_count")


def _fns(e):
    """(name, parameter names, parameter type bindings, result type binding, throws, body)."""
    fns = []

    def fn(name, params, types, ret, throws, *stmts):
        fns.append((name, params, types, ret, throws, e.seq(*stmts)))

    fn(
        "open",
        ["path", "flags"],
        ["bytes", "t_i32"],
        "db",
        True,
        e.let("pb", e.v("path")),
        *_cstr_copy(e, "cpath", "pb"),
        e.if_only(e.not_(e.v("cpath_whole")), _throw(e, e.mb.as_(_k(e, "result_cantopen"), _lo(e, "t_i32")))),
        _blk(e),
        e.let("rc", _x(e, "sqlite3_open_v2", e.v("cpath"), _slot_ptr(e, "t_ppv", 0), e.v("flags"), _lo(e, "null_pu8"))),
        e.let("h", e.mb.as_(_raw_at(e, "t_ppv", 0), _lo(e, "own_db"))),
        _throw_unless(e, "rc", "result_ok"),
        e.ret(e.call(e.fld(e.v("h"), "move"), e.tup())),
    )
    fn(
        "prepare",
        ["db", "sql"],
        ["db_ref", "bytes"],
        "stmt",
        True,
        _blk(e),
        e.let("q", e.v("sql")),
        e.let(
            "rc",
            _x(
                e,
                "sqlite3_prepare_v2",
                e.v("db"),
                e.fld(e.v("q"), "data"),
                e.fld(e.v("q"), "len"),
                _slot_ptr(e, "t_ppv", 0),
                _lo(e, "null_ppu8"),
            ),
        ),
        e.let("h", e.mb.as_(_raw_at(e, "t_ppv", 0), _lo(e, "own_stmt"))),
        _throw_unless(e, "rc", "result_ok"),
        e.ret(e.call(e.fld(e.v("h"), "move"), e.tup())),
    )

    def addr(ptr):
        return conv(e, _lo(e, "ptr_to_int"), ptr, _lo(e, "t_i64"))

    fn(
        "exec",
        ["db", "sql"],
        ["db_ref", "bytes"],
        "t_void",
        True,
        _blk(e),
        e.let("q", e.v("sql")),
        e.let("at", e.fld(e.v("q"), "data")),
        e.let("end", e.mb.operator_add(addr(e.v("at")), e.mb.as_(e.fld(e.v("q"), "len"), _lo(e, "t_i64")))),
        e.mb.labeled(
            "stmts",
            e.foreach(
                _TG.loop(e, _D),
                "_",
                e.seq(
                    e.let("n", e.call(e.fld(e.mb.operator_sub(e.v("end"), addr(e.v("at"))), "wrap"), _lo(e, "t_i32"))),
                    e.if_only(e.eq(e.v("n"), e.n(0)), e.mb.return_label("stmts")),
                    e.let(
                        "rc",
                        _x(
                            e,
                            "sqlite3_prepare_v2",
                            e.v("db"),
                            e.v("at"),
                            e.v("n"),
                            _slot_ptr(e, "t_ppv", 0),
                            _slot_ptr(e, "t_ppu8", 1),
                        ),
                    ),
                    e.let("h", e.mb.as_(_raw_at(e, "t_ppv", 0), _lo(e, "own_stmt"))),
                    _throw_unless(e, "rc", "result_ok"),
                    e.mb.set(e.v("at"), _raw_at(e, "t_ppu8", 1)),
                    # text holding only whitespace or comments prepares no statement
                    e.if_only(
                        e.not_(e.eq(_raw_at(e, "t_ppv", 0), _lo(e, "null_pv"))),
                        e.mb.labeled(
                            "rows",
                            e.foreach(
                                _TG.loop(e, _D),
                                "_",
                                e.seq(
                                    e.let("src", _x(e, "sqlite3_step", e.v("h"))),
                                    e.if_only(e.eq(e.v("src"), _k(e, "result_done")), e.mb.return_label("rows")),
                                    _throw_unless(e, "src", "result_row"),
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
        e.let("rc", _x(e, "sqlite3_step", e.v("s"))),
        e.if_only(e.not_(e.eq(e.v("rc"), _k(e, "result_row"))), _throw_unless(e, "rc", "result_done")),
        e.ret(e.eq(e.v("rc"), _k(e, "result_row"))),
    )
    for name in ["reset", "clear_bindings"]:
        fn(name, ["s"], ["stmt_mut"], "t_void", False, e.let("rc", _x(e, "sqlite3_" + name, e.v("s"))))
    fn(
        "bind_null",
        ["s", "i"],
        ["stmt_mut", "t_i32"],
        "t_void",
        True,
        _checked(e, _x(e, "sqlite3_bind_null", e.v("s"), e.v("i"))),
    )
    for name, ty in [("bind_int64", "t_i64"), ("bind_double", "t_f64")]:
        fn(
            name,
            ["s", "i", "v"],
            ["stmt_mut", "t_i32", ty],
            "t_void",
            True,
            _checked(e, _x(e, "sqlite3_" + name, e.v("s"), e.v("i"), e.v("v"))),
        )
    transient = conv(e, _lo(e, "int_to_ptr"), e.mb.as_(e.n(-1), _lo(e, "t_i64")), _lo(e, "t_pv"))
    fn(
        "bind_text",
        ["s", "i", "b"],
        ["stmt_mut", "t_i32", "bytes"],
        "t_void",
        True,
        e.let("v", e.v("b")),
        e.let("data", e.fld(e.v("v"), "data")),
        # an empty slice may have no data pointer, which SQLite reads as NULL: the empty text is a constant
        e.if_only(
            e.eq(e.fld(e.v("v"), "len"), e.n(0)),
            e.mb.set(e.v("data"), e.mb.field(e.call(_lo(e, "empty_text"), e.tup()), e.n(0))),
        ),
        _checked(e, _x(e, "sqlite3_bind_text", e.v("s"), e.v("i"), e.v("data"), e.fld(e.v("v"), "len"), transient)),
    )
    fn(
        "bind_blob",
        ["s", "i", "b"],
        ["stmt_mut", "t_i32", "bytes"],
        "t_void",
        True,
        e.let("v", e.v("b")),
        # an empty slice may have no data pointer, which SQLite reads as NULL: the empty blob is a zero blob
        e.if_else(
            e.eq(e.fld(e.v("v"), "len"), e.n(0)),
            _checked(e, _x(e, "sqlite3_bind_zeroblob", e.v("s"), e.v("i"), e.mb.as_(e.n(0), _lo(e, "t_i32")))),
            _checked(
                e,
                _x(
                    e,
                    "sqlite3_bind_blob",
                    e.v("s"),
                    e.v("i"),
                    conv(e, _lo(e, "ptr_cast"), e.fld(e.v("v"), "data"), _lo(e, "t_pv")),
                    e.fld(e.v("v"), "len"),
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
        e.ret(_x(e, "sqlite3_bind_parameter_count", e.v("s"))),
    )
    fn(
        "bind_parameter_index",
        ["s", "name"],
        ["stmt_ref", "bytes"],
        "t_i32",
        False,
        e.let("nb", e.v("name")),
        *_cstr_copy(e, "cname", "nb"),
        # a name holding a NUL byte names no parameter
        e.if_only(e.not_(e.v("cname_whole")), e.ret(e.mb.as_(e.n(0), _lo(e, "t_i32")))),
        e.ret(_x(e, "sqlite3_bind_parameter_index", e.v("s"), e.v("cname"))),
    )
    fn("column_count", ["s"], ["stmt_ref"], "t_i32", False, e.ret(_x(e, "sqlite3_column_count", e.v("s"))))
    for name, ty in [("column_type", "t_i32"), ("column_int64", "t_i64"), ("column_double", "t_f64")]:
        fn(
            name,
            ["s", "i"],
            ["stmt_ref", "t_i32"],
            ty,
            False,
            *_row_check(e),
            e.ret(_x(e, "sqlite3_" + name, e.v("s"), e.v("i"))),
        )
    # The data pointer first, then its byte count (the count is of the conversion the pointer read made).
    fn(
        "column_text",
        ["s", "i"],
        ["stmt_ref", "t_i32"],
        "bytes",
        False,
        *_row_check(e),
        e.let("data", _x(e, "sqlite3_column_text", e.v("s"), e.v("i"))),
        e.ret(_bytes(e, e.v("data"), _x(e, "sqlite3_column_bytes", e.v("s"), e.v("i")))),
    )
    fn(
        "column_blob",
        ["s", "i"],
        ["stmt_ref", "t_i32"],
        "bytes",
        False,
        *_row_check(e),
        e.let("data", conv(e, _lo(e, "ptr_cast"), _x(e, "sqlite3_column_blob", e.v("s"), e.v("i")), _lo(e, "t_pu8"))),
        e.ret(_bytes(e, e.v("data"), _x(e, "sqlite3_column_bytes", e.v("s"), e.v("i")))),
    )
    fn(
        "column_name",
        ["s", "i"],
        ["stmt_ref", "t_i32"],
        "bytes",
        False,
        *_column_check(e, "sqlite3_column_count"),
        e.let("name", _x(e, "sqlite3_column_name", e.v("s"), e.v("i"))),
        *_cstr_bytes(e, "name"),
    )
    fn("changes", ["db"], ["db_ref"], "t_i64", False, e.ret(_x(e, "sqlite3_changes64", e.v("db"))))
    fn("last_insert_rowid", ["db"], ["db_ref"], "t_i64", False, e.ret(_x(e, "sqlite3_last_insert_rowid", e.v("db"))))
    fn(
        "errmsg",
        ["db"],
        ["db_ref"],
        "bytes",
        False,
        e.let("m", _x(e, "sqlite3_errmsg", e.v("db"))),
        *_cstr_bytes(e, "m"),
    )
    fn(
        "errstr",
        ["code"],
        ["t_i32"],
        "bytes",
        False,
        e.let("m", _x(e, "sqlite3_errstr", e.v("code"))),
        *_cstr_bytes(e, "m"),
    )
    fn(
        "busy_timeout",
        ["db", "ms"],
        ["db_ref", "t_i32"],
        "t_void",
        True,
        _checked(e, _x(e, "sqlite3_busy_timeout", e.v("db"), e.v("ms"))),
    )
    return fns


def module(e):
    x = []
    _TG.imports(e, x, heap=True, libs=("slice",))
    x.append(e.let("raw", e.import_local("sqlite", sqlite_raw.FILE)))
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    llvm = llvm_top(e)
    x.append(e.let("llvm", e.v("lib")))
    bind_types(e, x, llvm)
    # TargetKind's helpers read these names
    x.append(e.let("i64", e.v("t_i64")))
    x.append(e.let("pv", e.v("t_pv")))
    for name in ["ptr_cast", "ptr_to_int", "int_to_ptr"]:
        x.append(e.let(name, llvm(name)))
    for name in ["strlen", "memcpy"]:
        x.append(e.let(name, e.fld(e.v("heap"), name)))
    x.append(e.let("t_ppv", e.call(llvm("ptr"), e.v("t_pv"))))
    x.append(e.let("t_ppu8", e.call(llvm("ptr"), e.v("t_pu8"))))
    for name, ty in [("null_pv", "t_pv"), ("null_pu8", "t_pu8"), ("null_ppu8", "t_ppu8")]:
        x.append(e.let(name, e.call(llvm("ref_fn"), e.rec(p("ref", e.s("null")), p("ty", e.v(ty))))))
    x.append(e.let("empty_text", e.call(llvm("cstr_dep"), e.rec(p("name", e.s("sqlite_empty")), p("text", e.s(""))))))
    x.append(e.let("bytes_r", e.call(e.fld(e.v("slice"), "type"), e.v("t_u8"))))
    x.append(e.let("bytes", e.fld(e.v("bytes_r"), "type")))
    x.append(e.let("bytes_of", e.fld(e.v("bytes_r"), "of")))
    for name, destroy in _OWNED:
        x.append(
            e.let(
                name + "_r",
                e.call(
                    e.fld(e.v("destructor"), "type"),
                    e.rec(p("under", e.v("t_pv")), p("destroy", e.stage(e.seq(destroy(e))))),
                ),
            )
        )
        x.append(e.let(name, e.fld(e.v(name + "_r"), "type")))
        for part in ["own", "ref", "mut"]:
            x.append(e.let(part + "_" + name if part == "own" else name + "_" + part, e.fld(e.v(name + "_r"), part)))
    fns = _fns(e)
    for name, params, types, ret, throws, fbody in fns:
        fn_t = e.call(
            llvm("fn_throws" if throws else "fn"),
            e.rec(
                p("params", e.tup(*[e.v(t) for t in types])),
                p("ret", e.v(ret)),
                *([p("throws", e.v("t_i32"))] if throws else []),
            ),
        )
        x.append(e.let(name + "_fn_t", fn_t))
        lib_func_dep(e, x, "lib", name, params, e.v(name + "_fn_t"), fbody)
    members = ["db", "own_db", "db_ref", "stmt", "own_stmt", "stmt_ref", "stmt_mut", "bytes", "bytes_of"]
    members += [name for name, *_ in fns]
    fields = [p(m, e.v(m)) for m in members] + [p(c, e.fld(e.v("raw"), c)) for c in CONSTS]
    x.append(e.ret(e.rec(*fields)))
    return x
