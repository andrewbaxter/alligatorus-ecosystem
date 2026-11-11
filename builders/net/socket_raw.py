"""socket-raw.atz: the POSIX socket calls for the llvm target as glibc has them (Linux): a record of extern
declarations under their C names and the constants of the address families, socket types and errors the checked
layer (socket.atz) uses. Nothing here is checked: calls return -1 and set errno (`__errno_location`), descriptors are
`i32`s the caller closes, addresses are byte blocks the caller lays out (`sockaddr_un`: a `u16` family then the path;
`addrinfo` on 64-bit Linux: `ai_flags` at 0, `ai_family` 4, `ai_socktype` 8, `ai_protocol` 12, `ai_addrlen` 16,
`ai_addr` 24, `ai_canonname` 32, `ai_next` 40, 48 bytes)."""

from ..llvm.extern import Extern, bind_types, llvm_top

FILE = "socket-raw.atz"

EXTERNS = [
    Extern("socket", ["i32", "i32", "i32"], "i32", False),
    Extern("socketpair", ["i32", "i32", "i32", "pv"], "i32", False),
    Extern("connect", ["i32", "pv", "u32"], "i32", False),
    Extern("read", ["i32", "pv", "u64"], "i64", False),
    Extern("write", ["i32", "pv", "u64"], "i64", False),
    Extern("shutdown", ["i32", "i32"], "i32", False),
    Extern("close", ["i32"], "i32", False),
    Extern("getaddrinfo", ["pu8", "pu8", "pv", "pv"], "i32", False),
    Extern("freeaddrinfo", ["pv"], "void", False),
    Extern("__errno_location", [], "pv", False),
]

CONSTS = [
    ("af_unspec", 0),
    ("af_unix", 1),
    ("af_inet", 2),
    ("af_inet6", 10),
    ("sock_stream", 1),
    ("sock_cloexec", 0x80000),
    ("shut_rd", 0),
    ("shut_wr", 1),
    ("shut_rdwr", 2),
    ("eintr", 4),
    ("enametoolong", 36),
    ("eai_noname", -2),
    # sockaddr_un's path field
    ("unix_path_max", 108),
]


def module(e):
    x = []
    x.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    llvm = llvm_top(e)
    bind_types(e, x, llvm)
    fields = []
    for ex in EXTERNS:
        x.append(e.let(ex.name + "_fn_t", ex.fn_type(e, llvm)))
        fields.append(
            e.p(ex.name, ex.declare(e, llvm("extern_fn"), e.v(ex.name + "_fn_t")))
        )
    for name, value in CONSTS:
        fields.append(e.p(name, e.mb.as_(e.n(value), e.mb.types_int())))
    x.append(e.ret(e.rec(*fields)))
    return x
