"""libuv-1.52.atz: libuv externs, the C structs its API passes by layout and its constants.

Handles and requests are opaque here: their sizes come from `uv_handle_size`/`uv_req_size` at runtime and their user
data goes through `uv_handle_set_data`/`uv_req_set_data` (and the `get` twins), so only the structs libuv documents
as public layout are declared: `uv_buf` (`uv_buf_t`: base, len), `timeval64` (`uv_timeval64_t`), `timespec`
(`uv_timespec_t`), `stat` (`uv_stat_t`), `sockaddr_in` (`struct sockaddr_in`, filled by `uv_ip4_addr`), `addrinfo`
(`struct addrinfo` as glibc lays it out on 64-bit Linux: what `uv_getaddrinfo` yields and takes as hints). Callbacks are
`ptr(void)` parameters (a function through `llvm.fn_to_ptr`). Constants are ints: the handle and request kinds, the
run modes, the errors the executor and its users compare against, the `uv_fs_open` flags, the `uv_tcp_bind` flags, the
signal numbers (Linux) and the sizes of the opaque thread structs (`uv_thread_t`, `uv_mutex_t`, `uv_cond_t`,
`uv_key_t`: Linux x86_64 glibc), which a caller allocates as blocks of that many bytes. Linked as `uv`: the sys layer, raw pointers and C callbacks; executor-uv.atz is the typed layer over it.
"""

from collections import namedtuple

from ..llvm.extern import Extern, bind_types, llvm_top

LIB = "uv"

EXTERNS = [
    Extern("uv_default_loop", [], "pv", False),
    Extern("uv_run", ["pv", "i32"], "i32", False),
    Extern("uv_loop_close", ["pv"], "i32", False),
    Extern("uv_library_shutdown", [], "void", False),
    Extern("uv_now", ["pv"], "u64", False),
    Extern("uv_hrtime", [], "u64", False),
    Extern("uv_gettimeofday", ["p_timeval64"], "i32", False),
    Extern("uv_strerror", ["i32"], "pu8", False),
    Extern("uv_err_name", ["i32"], "pu8", False),
    Extern("uv_handle_size", ["i32"], "usize", False),
    Extern("uv_req_size", ["i32"], "usize", False),
    Extern("uv_handle_set_data", ["pv", "pv"], "void", False),
    Extern("uv_handle_get_data", ["pv"], "pv", False),
    Extern("uv_req_set_data", ["pv", "pv"], "void", False),
    Extern("uv_req_get_data", ["pv"], "pv", False),
    Extern("uv_close", ["pv", "pv"], "void", False),
    Extern("uv_guess_handle", ["i32"], "i32", False),
    Extern("uv_timer_init", ["pv", "pv"], "i32", False),
    Extern("uv_timer_start", ["pv", "pv", "u64", "u64"], "i32", False),
    Extern("uv_timer_stop", ["pv"], "i32", False),
    Extern("uv_tcp_init", ["pv", "pv"], "i32", False),
    Extern("uv_tcp_bind", ["pv", "p_sockaddr_in", "u32"], "i32", False),
    Extern("uv_tcp_nodelay", ["pv", "i32"], "i32", False),
    Extern("uv_tcp_connect", ["pv", "pv", "pv", "pv"], "i32", False),
    Extern("uv_tcp_getsockname", ["pv", "pv", "pv"], "i32", False),
    Extern("uv_getaddrinfo", ["pv", "pv", "pv", "pu8", "pu8", "pv"], "i32", False),
    Extern("uv_freeaddrinfo", ["pv"], "void", False),
    Extern("uv_ip4_addr", ["pu8", "i32", "p_sockaddr_in"], "i32", False),
    Extern("uv_pipe_init", ["pv", "pv", "i32"], "i32", False),
    Extern("uv_pipe_open", ["pv", "i32"], "i32", False),
    Extern("uv_listen", ["pv", "i32", "pv"], "i32", False),
    Extern("uv_accept", ["pv", "pv"], "i32", False),
    Extern("uv_read_start", ["pv", "pv", "pv"], "i32", False),
    Extern("uv_read_stop", ["pv"], "i32", False),
    Extern("uv_write", ["pv", "pv", "p_uv_buf", "u32", "pv"], "i32", False),
    Extern("uv_try_write", ["pv", "p_uv_buf", "u32"], "i32", False),
    Extern("uv_shutdown", ["pv", "pv", "pv"], "i32", False),
    Extern("uv_cancel", ["pv"], "i32", False),
    Extern("uv_fs_open", ["pv", "pv", "pu8", "i32", "i32", "pv"], "i32", False),
    Extern("uv_fs_close", ["pv", "pv", "i32", "pv"], "i32", False),
    Extern("uv_fs_read", ["pv", "pv", "i32", "p_uv_buf", "u32", "i64", "pv"], "i32", False),
    Extern("uv_fs_write", ["pv", "pv", "i32", "p_uv_buf", "u32", "i64", "pv"], "i32", False),
    Extern("uv_fs_fstat", ["pv", "pv", "i32", "pv"], "i32", False),
    Extern("uv_fs_get_result", ["pv"], "isize", False),
    Extern("uv_fs_get_statbuf", ["pv"], "p_stat", False),
    Extern("uv_fs_realpath", ["pv", "pv", "pu8", "pv"], "i32", False),
    Extern("uv_fs_get_ptr", ["pv"], "pv", False),
    Extern("uv_fs_req_cleanup", ["pv"], "void", False),
    Extern("uv_signal_init", ["pv", "pv"], "i32", False),
    Extern("uv_signal_start", ["pv", "pv", "i32"], "i32", False),
    Extern("uv_signal_start_oneshot", ["pv", "pv", "i32"], "i32", False),
    Extern("uv_signal_stop", ["pv"], "i32", False),
    Extern("uv_ref", ["pv"], "void", False),
    Extern("uv_unref", ["pv"], "void", False),
    # loops of a thread's own, async wakeups, threads, mutexes, condition variables and thread-local keys (the
    # executor's threaded form); their structs are opaque: `thread_size`, `mutex_size`, `cond_size`, `key_size` below
    Extern("uv_loop_init", ["pv"], "i32", False),
    Extern("uv_loop_size", [], "usize", False),
    Extern("uv_loop_alive", ["pv"], "i32", False),
    Extern("uv_async_init", ["pv", "pv", "pv"], "i32", False),
    Extern("uv_async_send", ["pv"], "i32", False),
    Extern("uv_thread_create", ["pv", "pv", "pv"], "i32", False),
    Extern("uv_thread_join", ["pv"], "i32", False),
    Extern("uv_thread_self", [], "usize", False),
    Extern("uv_mutex_init", ["pv"], "i32", False),
    Extern("uv_mutex_destroy", ["pv"], "void", False),
    Extern("uv_mutex_lock", ["pv"], "void", False),
    Extern("uv_mutex_unlock", ["pv"], "void", False),
    Extern("uv_cond_init", ["pv"], "i32", False),
    Extern("uv_cond_destroy", ["pv"], "void", False),
    Extern("uv_cond_wait", ["pv", "pv"], "void", False),
    Extern("uv_cond_signal", ["pv"], "void", False),
    Extern("uv_cond_broadcast", ["pv"], "void", False),
    Extern("uv_key_create", ["pv"], "i32", False),
    Extern("uv_key_delete", ["pv"], "void", False),
    Extern("uv_key_get", ["pv"], "pv", False),
    Extern("uv_key_set", ["pv", "pv"], "void", False),
    Extern("uv_queue_work", ["pv", "pv", "pv", "pv"], "i32", False),
]

_Field = namedtuple("_Field", ["name", "ty"])

_TIMESPEC = [_Field("sec", "i64"), _Field("nsec", "i64")]

# (name, fields): every struct a pointer type `p_<name>` too.
STRUCTS = [
    ("uv_buf", [_Field("base", "pu8"), _Field("len", "usize")]),
    ("timeval64", [_Field("sec", "i64"), _Field("usec", "i32")]),
    ("timespec", _TIMESPEC),
    (
        "stat",
        [
            _Field(n, "u64")
            for n in ["dev", "mode", "nlink", "uid", "gid", "rdev", "ino", "size", "blksize", "blocks", "flags", "gen"]
        ]
        + [_Field(n, "timespec") for n in ["atim", "mtim", "ctim", "birthtim"]],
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
            _Field("addr", "pv"),
            _Field("canonname", "pu8"),
            _Field("next", "pv"),
        ],
    ),
]
# The size of `struct sockaddr_storage`: a block any socket address fits.
SOCKADDR_STORAGE = 128
# The size of `uv_mutex_t` (pthread_mutex_t on Linux x86_64 glibc): the header of a mutex block (memory/box.py).
MUTEX_SIZE = 40

KONSTS = [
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
    ("req_work", 7),
    ("req_getaddrinfo", 8),
    # the sizes of the opaque thread structs (Linux x86_64 glibc: pthread_t, pthread_mutex_t, pthread_cond_t,
    # pthread_key_t), for the blocks holding them
    ("thread_size", 8),
    ("mutex_size", MUTEX_SIZE),
    ("cond_size", 48),
    ("key_size", 4),
    # uv_tcp_bind flags
    ("tcp_reuseport", 2),
    # address families and socket types (`addrinfo` hints)
    ("af_unspec", 0),
    ("sock_stream", 1),
    ("sockaddr_storage", SOCKADDR_STORAGE),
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


def module(e):
    top = []
    top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    llvm = llvm_top(e)
    bind_types(e, top, llvm)
    for name, fields in STRUCTS:
        fs = [e.call(llvm("field"), e.rec(e.p("key", e.s(f.name)), e.p("ty", e.v("t_" + f.ty)))) for f in fields]
        top.append(
            e.let(
                "t_" + name,
                e.call(llvm("struct"), e.rec(e.p("name", e.s("uv." + name)), e.p("fields", e.tup(*fs)))),
            )
        )
        top.append(e.let("t_p_" + name, e.call(llvm("ptr"), e.v("t_" + name))))
    for ex in EXTERNS:
        top.append(e.let(ex.name + "_fn_t", ex.fn_type(e, llvm)))
    fields = []
    for ex in EXTERNS:
        fields.append(e.p(ex.name, ex.declare(e, llvm("extern_fn"), e.v(ex.name + "_fn_t"), LIB)))
    for name, _ in STRUCTS:
        fields.append(e.p(name, e.v("t_" + name)))
        fields.append(e.p("p_" + name, e.v("t_p_" + name)))
    for name, value in KONSTS:
        fields.append(e.p(name, e.n(value)))
    top.append(e.ret(e.rec(*fields)))
    return top
