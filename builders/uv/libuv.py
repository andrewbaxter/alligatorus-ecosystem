"""libuv_1_52.atz: libuv externs, the C structs its API passes by layout and its constants.

Handles and requests are opaque here: their sizes come from `uv_handle_size`/`uv_req_size` at runtime and their user
data goes through `uv_handle_set_data`/`uv_req_set_data` (and the `get` twins), so only the structs libuv documents as
public layout are declared: `uv_buf` (`uv_buf_t`: base, len), `timeval64` (`uv_timeval64_t`), `timespec`
(`uv_timespec_t`), `stat` (`uv_stat_t`), `sockaddr_in` (`struct sockaddr_in`, filled by `uv_ip4_addr`), `addrinfo`
(`struct addrinfo` as glibc lays it out on 64-bit Linux: what `uv_getaddrinfo` yields and takes as hints). Callbacks are
`ptr(void)` parameters (a function through `llvm.function_to_pointer`). Constants are ints: the handle and request
kinds, the run modes, the pipe flags, the errors the executor and its users compare against, the `uv_fs_open` flags, the
`uv_tcp_bind` flags, the signal numbers (Linux) and the sizes of the opaque thread structs (`uv_thread_t`, `uv_mutex_t`:
Linux x86_64 glibc), which a caller allocates as blocks of that many bytes. Linked as `uv`: the sys layer, raw pointers
and C callbacks; executor_uv.atz is the typed layer over it.
"""

from collections import namedtuple

from ..llvm.extern import Extern, bind_types, llvm_field_accessor

LIBRARY = "uv"

EXTERNS = [
    Extern("uv_default_loop", [], "pointer_void", False),
    Extern("uv_run", ["pointer_void", "i32"], "i32", False),
    Extern("uv_loop_close", ["pointer_void"], "i32", False),
    Extern("uv_library_shutdown", [], "void", False),
    Extern("uv_now", ["pointer_void"], "u64", False),
    Extern("uv_hrtime", [], "u64", False),
    Extern("uv_gettimeofday", ["pointer_timeval64"], "i32", False),
    Extern("uv_strerror", ["i32"], "pointer_u8", False),
    Extern("uv_err_name", ["i32"], "pointer_u8", False),
    Extern("uv_handle_size", ["i32"], "usize", False),
    Extern("uv_req_size", ["i32"], "usize", False),
    Extern("uv_handle_set_data", ["pointer_void", "pointer_void"], "void", False),
    Extern("uv_handle_get_data", ["pointer_void"], "pointer_void", False),
    Extern("uv_req_set_data", ["pointer_void", "pointer_void"], "void", False),
    Extern("uv_req_get_data", ["pointer_void"], "pointer_void", False),
    Extern("uv_close", ["pointer_void", "pointer_void"], "void", False),
    Extern("uv_guess_handle", ["i32"], "i32", False),
    Extern("uv_timer_init", ["pointer_void", "pointer_void"], "i32", False),
    Extern("uv_timer_start", ["pointer_void", "pointer_void", "u64", "u64"], "i32", False),
    Extern("uv_timer_stop", ["pointer_void"], "i32", False),
    Extern("uv_tcp_init", ["pointer_void", "pointer_void"], "i32", False),
    Extern("uv_tcp_bind", ["pointer_void", "pointer_sockaddr_in", "u32"], "i32", False),
    Extern("uv_tcp_nodelay", ["pointer_void", "i32"], "i32", False),
    Extern("uv_tcp_connect", ["pointer_void", "pointer_void", "pointer_void", "pointer_void"], "i32", False),
    Extern("uv_tcp_getsockname", ["pointer_void", "pointer_void", "pointer_void"], "i32", False),
    Extern(
        "uv_getaddrinfo",
        ["pointer_void", "pointer_void", "pointer_void", "pointer_u8", "pointer_u8", "pointer_void"],
        "i32",
        False,
    ),
    Extern("uv_freeaddrinfo", ["pointer_void"], "void", False),
    Extern("uv_ip4_addr", ["pointer_u8", "i32", "pointer_sockaddr_in"], "i32", False),
    Extern("uv_pipe_init", ["pointer_void", "pointer_void", "i32"], "i32", False),
    Extern("uv_pipe_open", ["pointer_void", "i32"], "i32", False),
    Extern(
        "uv_pipe_connect2", ["pointer_void", "pointer_void", "pointer_u8", "usize", "u32", "pointer_void"], "i32", False
    ),
    Extern("uv_listen", ["pointer_void", "i32", "pointer_void"], "i32", False),
    Extern("uv_accept", ["pointer_void", "pointer_void"], "i32", False),
    Extern("uv_read_start", ["pointer_void", "pointer_void", "pointer_void"], "i32", False),
    Extern("uv_read_stop", ["pointer_void"], "i32", False),
    Extern("uv_write", ["pointer_void", "pointer_void", "pointer_uv_buf", "u32", "pointer_void"], "i32", False),
    Extern("uv_try_write", ["pointer_void", "pointer_uv_buf", "u32"], "i32", False),
    Extern("uv_shutdown", ["pointer_void", "pointer_void", "pointer_void"], "i32", False),
    Extern("uv_cancel", ["pointer_void"], "i32", False),
    Extern("uv_fs_open", ["pointer_void", "pointer_void", "pointer_u8", "i32", "i32", "pointer_void"], "i32", False),
    Extern("uv_fs_close", ["pointer_void", "pointer_void", "i32", "pointer_void"], "i32", False),
    Extern(
        "uv_fs_read",
        ["pointer_void", "pointer_void", "i32", "pointer_uv_buf", "u32", "i64", "pointer_void"],
        "i32",
        False,
    ),
    Extern(
        "uv_fs_write",
        ["pointer_void", "pointer_void", "i32", "pointer_uv_buf", "u32", "i64", "pointer_void"],
        "i32",
        False,
    ),
    Extern("uv_fs_fstat", ["pointer_void", "pointer_void", "i32", "pointer_void"], "i32", False),
    Extern("uv_fs_get_result", ["pointer_void"], "isize", False),
    Extern("uv_fs_get_statbuf", ["pointer_void"], "pointer_stat", False),
    Extern("uv_fs_realpath", ["pointer_void", "pointer_void", "pointer_u8", "pointer_void"], "i32", False),
    Extern("uv_fs_get_ptr", ["pointer_void"], "pointer_void", False),
    Extern("uv_fs_req_cleanup", ["pointer_void"], "void", False),
    Extern("uv_signal_init", ["pointer_void", "pointer_void"], "i32", False),
    Extern("uv_signal_start", ["pointer_void", "pointer_void", "i32"], "i32", False),
    Extern("uv_signal_start_oneshot", ["pointer_void", "pointer_void", "i32"], "i32", False),
    Extern("uv_signal_stop", ["pointer_void"], "i32", False),
    Extern("uv_ref", ["pointer_void"], "void", False),
    Extern("uv_unref", ["pointer_void"], "void", False),
    # loops of a thread's own, async wakeups, threads and mutexes (the executor's threaded form); their structs are
    # opaque: `thread_size`, `mutex_size` below
    Extern("uv_loop_init", ["pointer_void"], "i32", False),
    Extern("uv_loop_size", [], "usize", False),
    Extern("uv_async_init", ["pointer_void", "pointer_void", "pointer_void"], "i32", False),
    Extern("uv_async_send", ["pointer_void"], "i32", False),
    Extern("uv_thread_create", ["pointer_void", "pointer_void", "pointer_void"], "i32", False),
    Extern("uv_thread_join", ["pointer_void"], "i32", False),
    Extern("uv_thread_self", [], "usize", False),
    Extern("uv_mutex_init", ["pointer_void"], "i32", False),
    Extern("uv_mutex_destroy", ["pointer_void"], "void", False),
    Extern("uv_mutex_lock", ["pointer_void"], "void", False),
    Extern("uv_mutex_unlock", ["pointer_void"], "void", False),
]

_Field = namedtuple("_Field", ["name", "type_name"])

_TIMESPEC = [_Field("sec", "i64"), _Field("nsec", "i64")]

# (name, fields): every struct a pointer type `p_<name>` too.
STRUCTS = [
    ("uv_buf", [_Field("base", "pointer_u8"), _Field("len", "usize")]),
    ("timeval64", [_Field("sec", "i64"), _Field("usec", "i32")]),
    ("timespec", _TIMESPEC),
    (
        "stat",
        [
            _Field(name, "u64")
            for name in [
                "dev",
                "mode",
                "nlink",
                "uid",
                "gid",
                "rdev",
                "ino",
                "size",
                "blksize",
                "blocks",
                "flags",
                "gen",
            ]
        ]
        + [_Field(name, "timespec") for name in ["atim", "mtim", "ctim", "birthtim"]],
    ),
    (
        "sockaddr_in",
        [_Field("family", "u16"), _Field("port", "u16"), _Field("addr", "u32"), _Field("zero", "u64")],
    ),
    (
        "addrinfo",
        [
            _Field("flags", "i32"),
            _Field("family", "i32"),
            _Field("socktype", "i32"),
            _Field("protocol", "i32"),
            _Field("addrlen", "u32"),
            _Field("addr", "pointer_void"),
            _Field("canonname", "pointer_u8"),
            _Field("next", "pointer_void"),
        ],
    ),
]
# The size of `struct sockaddr_storage`: a block any socket address fits.
SOCKADDR_STORAGE = 128
# The size of `uv_mutex_t` (pthread_mutex_t on Linux x86_64 glibc): the header of a mutex block (memory/box.py).
MUTEX_SIZE = 40

CONSTANTS = [
    # uv_handle_type
    ("handle_unknown", 0),
    ("handle_async", 1),
    ("handle_named_pipe", 7),
    ("handle_tcp", 12),
    ("handle_timer", 13),
    ("handle_tty", 14),
    ("handle_signal", 16),
    ("handle_file", 17),
    # uv_req_type
    ("req_connect", 2),
    ("req_write", 3),
    ("req_shutdown", 4),
    ("req_fs", 6),
    ("req_getaddrinfo", 8),
    # the sizes of the opaque thread structs (Linux x86_64 glibc: pthread_t, pthread_mutex_t), for the blocks holding
    # them
    ("thread_size", 8),
    ("mutex_size", MUTEX_SIZE),
    # uv_tcp_bind flags
    ("tcp_reuseport", 2),
    # address families and socket types (`addrinfo` hints)
    ("af_unspec", 0),
    ("sock_stream", 1),
    ("sockaddr_storage", SOCKADDR_STORAGE),
    # uv_pipe_flags: a socket path too long for `sockaddr_un` refused (`uv.e_inval`) rather than cut
    ("pipe_no_truncate", 1),
    # uv_run_mode
    ("run_default", 0),
    ("run_once", 1),
    ("run_nowait", 2),
    # errors (negated errno on Linux)
    ("e_eof", -4095),
    ("e_noent", -2),
    ("e_isdir", -21),
    ("e_again", -11),
    ("e_canceled", -125),
    ("e_inval", -22),
    ("e_busy", -16),
    ("e_badf", -9),
    ("e_mfile", -24),
    ("e_nametoolong", -36),
    ("e_timedout", -110),
    ("e_connrefused", -111),
    ("e_ai_noname", -3008),
    # uv_fs_open flags (Linux) and the file kind bits of `stat.mode`
    ("o_rdonly", 0),
    ("o_wronly", 1),
    ("o_creat", 64),
    ("o_trunc", 512),
    ("s_ifmt", 0o170000),
    ("s_ifreg", 0o100000),
    # signal numbers (Linux)
    ("sig_int", 2),
    ("sig_usr1", 10),
    ("sig_pipe", 13),
    ("sig_term", 15),
]


def module(builder):
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")))
    llvm = llvm_field_accessor(builder)
    bind_types(builder, top, llvm)
    for name, fields in STRUCTS:
        struct_fields = [
            builder.call(
                llvm("field"),
                builder.record(
                    builder.entry("key", builder.string(field.name)),
                    builder.entry("type", builder.use("type_" + field.type_name)),
                ),
            )
            for field in fields
        ]
        top.append(
            builder.let(
                "type_" + name,
                builder.call(
                    llvm("struct"),
                    builder.record(
                        builder.entry("name", builder.string("uv." + name)),
                        builder.entry("fields", builder.tuple(*struct_fields)),
                    ),
                ),
            )
        )
        top.append(builder.let("type_pointer_" + name, builder.call(llvm("pointer"), builder.use("type_" + name))))
    for extern in EXTERNS:
        top.append(builder.let(extern.name + "_function_type", extern.function_type(builder, llvm)))
    fields = []
    for extern in EXTERNS:
        fields.append(
            builder.entry(
                extern.name,
                extern.declare(builder, llvm("extern_function"), builder.use(extern.name + "_function_type"), LIBRARY),
            )
        )
    for name, _ in STRUCTS:
        fields.append(builder.entry(name, builder.use("type_" + name)))
        fields.append(builder.entry("pointer_" + name, builder.use("type_pointer_" + name)))
    for name, value in CONSTANTS:
        fields.append(builder.entry(name, builder.number(value)))
    top.append(builder.return_(builder.record(*fields)))
    return top
