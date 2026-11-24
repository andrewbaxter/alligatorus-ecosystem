"""sqlite-raw-3.51.atz: the SQLite C API for the llvm target as it is, linked against the system's `libsqlite3`: a
record of extern declarations under their C names (`sqlite3_open_v2`, ...) and the API's integer constants.

Nothing here is checked or managed: functions return their result codes, out-parameters are pointers the caller
provides, text is NUL-terminated `ptr(u8)`, connections, statements, blob handles and backups are `ptr(void)` the
caller closes, and callbacks, destructor arguments (`SQLITE_STATIC`, `SQLITE_TRANSIENT`), virtual-table modules
(`sqlite3_module`), `sqlite3_value`s and function contexts (`sqlite3_context`) are `ptr(void)`.
sqlite-3.51.atz is the checked layer over it; its owned connections and statements pass to these externs directly
(an extern's argument takes a borrow of an owned value as its plain pointer), for what the checked layer does not
cover.

Constants (`int`s that take the integer type they meet): `result_<name>` for the primary result codes,
`type_<name>` for the fundamental datatypes (`integer`, `float`, `text`, `blob`, `null`), `open_<name>` for the
`sqlite3_open_v2` flags, `prepare_<name>` for the `sqlite3_prepare_v3` flags, `limit_<name>` for the
`sqlite3_limit` categories, `blob_<name>` for the `sqlite3_blob_open` flags (`readonly`, `readwrite`), `encoding_<name>`
for the text encodings (`utf8`, `utf16le`, `utf16be`, `utf16`: the last argument of `sqlite3_bind_text64` and
`sqlite3_result_text64`) and `index_constraint_<name>` for the operators of a virtual table's `sqlite3_index_info`
constraints (`eq`, `gt`, ..., `function`).
"""

from ..llvm.extern import Extern, bind_types, llvm_top

FILE = "sqlite-raw-3.51.atz"

LIBRARY = "sqlite3"

EXTERNS = [
    # connections
    Extern("sqlite3_open", ["pu8", "ppv"], "i32", False),
    Extern("sqlite3_open_v2", ["pu8", "ppv", "i32", "pu8"], "i32", False),
    Extern("sqlite3_close", ["pv"], "i32", False),
    Extern("sqlite3_close_v2", ["pv"], "i32", False),
    Extern("sqlite3_exec", ["pv", "pu8", "pv", "pv", "ppu8"], "i32", False),
    Extern("sqlite3_errcode", ["pv"], "i32", False),
    Extern("sqlite3_extended_errcode", ["pv"], "i32", False),
    Extern("sqlite3_extended_result_codes", ["pv", "i32"], "i32", False),
    Extern("sqlite3_errmsg", ["pv"], "pu8", False),
    Extern("sqlite3_errstr", ["i32"], "pu8", False),
    Extern("sqlite3_error_offset", ["pv"], "i32", False),
    Extern("sqlite3_changes", ["pv"], "i32", False),
    Extern("sqlite3_changes64", ["pv"], "i64", False),
    Extern("sqlite3_total_changes64", ["pv"], "i64", False),
    Extern("sqlite3_last_insert_rowid", ["pv"], "i64", False),
    Extern("sqlite3_set_last_insert_rowid", ["pv", "i64"], "void", False),
    Extern("sqlite3_busy_timeout", ["pv", "i32"], "i32", False),
    Extern("sqlite3_interrupt", ["pv"], "void", False),
    Extern("sqlite3_is_interrupted", ["pv"], "i32", False),
    Extern("sqlite3_get_autocommit", ["pv"], "i32", False),
    Extern("sqlite3_db_readonly", ["pv", "pu8"], "i32", False),
    Extern("sqlite3_db_filename", ["pv", "pu8"], "pu8", False),
    Extern("sqlite3_limit", ["pv", "i32", "i32"], "i32", False),
    Extern("sqlite3_next_stmt", ["pv", "pv"], "pv", False),
    # statements
    Extern("sqlite3_prepare_v2", ["pv", "pu8", "i32", "ppv", "ppu8"], "i32", False),
    Extern("sqlite3_prepare_v3", ["pv", "pu8", "i32", "u32", "ppv", "ppu8"], "i32", False),
    Extern("sqlite3_finalize", ["pv"], "i32", False),
    Extern("sqlite3_step", ["pv"], "i32", False),
    Extern("sqlite3_reset", ["pv"], "i32", False),
    Extern("sqlite3_clear_bindings", ["pv"], "i32", False),
    Extern("sqlite3_data_count", ["pv"], "i32", False),
    Extern("sqlite3_column_count", ["pv"], "i32", False),
    Extern("sqlite3_stmt_readonly", ["pv"], "i32", False),
    Extern("sqlite3_stmt_busy", ["pv"], "i32", False),
    Extern("sqlite3_stmt_isexplain", ["pv"], "i32", False),
    Extern("sqlite3_sql", ["pv"], "pu8", False),
    Extern("sqlite3_expanded_sql", ["pv"], "pu8", False),
    Extern("sqlite3_db_handle", ["pv"], "pv", False),
    # parameters
    Extern("sqlite3_bind_null", ["pv", "i32"], "i32", False),
    Extern("sqlite3_bind_int", ["pv", "i32", "i32"], "i32", False),
    Extern("sqlite3_bind_int64", ["pv", "i32", "i64"], "i32", False),
    Extern("sqlite3_bind_double", ["pv", "i32", "f64"], "i32", False),
    Extern("sqlite3_bind_text", ["pv", "i32", "pu8", "i32", "pv"], "i32", False),
    Extern("sqlite3_bind_text64", ["pv", "i32", "pu8", "u64", "pv", "u8"], "i32", False),
    Extern("sqlite3_bind_blob", ["pv", "i32", "pv", "i32", "pv"], "i32", False),
    Extern("sqlite3_bind_blob64", ["pv", "i32", "pv", "u64", "pv"], "i32", False),
    Extern("sqlite3_bind_zeroblob", ["pv", "i32", "i32"], "i32", False),
    Extern("sqlite3_bind_zeroblob64", ["pv", "i32", "u64"], "i32", False),
    Extern("sqlite3_bind_parameter_count", ["pv"], "i32", False),
    Extern("sqlite3_bind_parameter_index", ["pv", "pu8"], "i32", False),
    Extern("sqlite3_bind_parameter_name", ["pv", "i32"], "pu8", False),
    Extern("sqlite3_bind_pointer", ["pv", "i32", "pv", "pu8", "pv"], "i32", False),
    # columns
    Extern("sqlite3_column_type", ["pv", "i32"], "i32", False),
    Extern("sqlite3_column_int", ["pv", "i32"], "i32", False),
    Extern("sqlite3_column_int64", ["pv", "i32"], "i64", False),
    Extern("sqlite3_column_double", ["pv", "i32"], "f64", False),
    Extern("sqlite3_column_text", ["pv", "i32"], "pu8", False),
    Extern("sqlite3_column_blob", ["pv", "i32"], "pv", False),
    Extern("sqlite3_column_bytes", ["pv", "i32"], "i32", False),
    Extern("sqlite3_column_name", ["pv", "i32"], "pu8", False),
    Extern("sqlite3_column_decltype", ["pv", "i32"], "pu8", False),
    # virtual tables: a module's methods and an application-defined function's results
    Extern("sqlite3_create_module_v2", ["pv", "pu8", "pv", "pv", "pv"], "i32", False),
    Extern("sqlite3_declare_vtab", ["pv", "pu8"], "i32", False),
    Extern("sqlite3_value_pointer", ["pv", "pu8"], "pv", False),
    Extern("sqlite3_result_null", ["pv"], "void", False),
    Extern("sqlite3_result_int64", ["pv", "i64"], "void", False),
    Extern("sqlite3_result_double", ["pv", "f64"], "void", False),
    Extern("sqlite3_result_text64", ["pv", "pu8", "u64", "pv", "u8"], "void", False),
    Extern("sqlite3_result_blob64", ["pv", "pv", "u64", "pv"], "void", False),
    Extern("sqlite3_result_zeroblob", ["pv", "i32"], "void", False),
    # incremental blob I/O
    Extern("sqlite3_blob_open", ["pv", "pu8", "pu8", "pu8", "i64", "i32", "ppv"], "i32", False),
    Extern("sqlite3_blob_reopen", ["pv", "i64"], "i32", False),
    Extern("sqlite3_blob_close", ["pv"], "i32", False),
    Extern("sqlite3_blob_bytes", ["pv"], "i32", False),
    Extern("sqlite3_blob_read", ["pv", "pv", "i32", "i32"], "i32", False),
    Extern("sqlite3_blob_write", ["pv", "pv", "i32", "i32"], "i32", False),
    # online backup
    Extern("sqlite3_backup_init", ["pv", "pu8", "pv", "pu8"], "pv", False),
    Extern("sqlite3_backup_step", ["pv", "i32"], "i32", False),
    Extern("sqlite3_backup_finish", ["pv"], "i32", False),
    Extern("sqlite3_backup_remaining", ["pv"], "i32", False),
    Extern("sqlite3_backup_pagecount", ["pv"], "i32", False),
    # the library
    Extern("sqlite3_libversion", [], "pu8", False),
    Extern("sqlite3_libversion_number", [], "i32", False),
    Extern("sqlite3_sourceid", [], "pu8", False),
    Extern("sqlite3_threadsafe", [], "i32", False),
    Extern("sqlite3_complete", ["pu8"], "i32", False),
    Extern("sqlite3_sleep", ["i32"], "i32", False),
    Extern("sqlite3_malloc64", ["u64"], "pv", False),
    Extern("sqlite3_free", ["pv"], "void", False),
]

RESULTS = [
    ("ok", 0),
    ("error", 1),
    ("internal", 2),
    ("perm", 3),
    ("abort", 4),
    ("busy", 5),
    ("locked", 6),
    ("nomem", 7),
    ("readonly", 8),
    ("interrupt", 9),
    ("ioerr", 10),
    ("corrupt", 11),
    ("notfound", 12),
    ("full", 13),
    ("cantopen", 14),
    ("protocol", 15),
    ("empty", 16),
    ("schema", 17),
    ("toobig", 18),
    ("constraint", 19),
    ("mismatch", 20),
    ("misuse", 21),
    ("nolfs", 22),
    ("auth", 23),
    ("format", 24),
    ("range", 25),
    ("notadb", 26),
    ("notice", 27),
    ("warning", 28),
    ("row", 100),
    ("done", 101),
]

TYPES = [("integer", 1), ("float", 2), ("text", 3), ("blob", 4), ("null", 5)]

OPENS = [
    ("readonly", 0x1),
    ("readwrite", 0x2),
    ("create", 0x4),
    ("uri", 0x40),
    ("memory", 0x80),
    ("nomutex", 0x8000),
    ("fullmutex", 0x10000),
    ("sharedcache", 0x20000),
    ("privatecache", 0x40000),
    ("exrescode", 0x2000000),
    ("nofollow", 0x1000000),
]

PREPARES = [("persistent", 0x1), ("normalize", 0x2), ("no_vtab", 0x4)]

LIMITS = [
    ("length", 0),
    ("sql_length", 1),
    ("column", 2),
    ("expr_depth", 3),
    ("compound_select", 4),
    ("vdbe_op", 5),
    ("function_arg", 6),
    ("attached", 7),
    ("like_pattern_length", 8),
    ("variable_number", 9),
    ("trigger_depth", 10),
    ("worker_threads", 11),
]

BLOBS = [("readonly", 0), ("readwrite", 1)]

ENCODINGS = [("utf8", 1), ("utf16le", 2), ("utf16be", 3), ("utf16", 4)]

INDEX_CONSTRAINTS = [
    ("eq", 2),
    ("gt", 4),
    ("le", 8),
    ("lt", 16),
    ("ge", 32),
    ("match", 64),
    ("like", 65),
    ("glob", 66),
    ("regexp", 67),
    ("ne", 68),
    ("isnot", 69),
    ("isnotnull", 70),
    ("isnull", 71),
    ("is", 72),
    ("limit", 73),
    ("offset", 74),
    ("function", 150),
]

CONSTANTS = (
    [("result_" + name, value) for name, value in RESULTS]
    + [("type_" + name, value) for name, value in TYPES]
    + [("open_" + name, value) for name, value in OPENS]
    + [("prepare_" + name, value) for name, value in PREPARES]
    + [("limit_" + name, value) for name, value in LIMITS]
    + [("blob_" + name, value) for name, value in BLOBS]
    + [("encoding_" + name, value) for name, value in ENCODINGS]
    + [("index_constraint_" + name, value) for name, value in INDEX_CONSTRAINTS]
)


def module(builder):
    statements = []
    statements.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    llvm = llvm_top(builder)
    bind_types(builder, statements, llvm)
    statements.append(builder.let("t_ppv", builder.call(llvm("ptr"), builder.use("t_pv"))))
    statements.append(builder.let("t_ppu8", builder.call(llvm("ptr"), builder.use("t_pu8"))))
    fields = []
    for extern in EXTERNS:
        statements.append(builder.let(extern.name + "_function_type", extern.fn_type(builder, llvm)))
        fields.append(
            builder.entry(
                extern.name,
                extern.declare(builder, llvm("extern_fn"), builder.use(extern.name + "_function_type"), LIBRARY),
            )
        )
    for name, value in CONSTANTS:
        fields.append(
            builder.entry(name, builder.module_builder.as_(builder.number(value), builder.module_builder.types_int()))
        )
    statements.append(builder.return_(builder.record(*fields)))
    return statements
