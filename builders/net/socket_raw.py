"""socket-raw.atz: the POSIX socket calls for the llvm target as glibc has them (Linux): a record of extern
declarations under their C names and the constants of the address families, socket types and errors the checked
layer (socket.atz) uses. Nothing here is checked: calls return -1 and set errno (`__errno_location`), descriptors are
`i32`s the caller closes, addresses are byte blocks the caller lays out (`sockaddr_un`: a `u16` family then the path;
`addrinfo` on 64-bit Linux: `ai_flags` at 0, `ai_family` 4, `ai_socktype` 8, `ai_protocol` 12, `ai_addrlen` 16,
`ai_addr` 24, `ai_canonname` 32, `ai_next` 40, 48 bytes)."""

from ..llvm.extern import Extern, bind_types, llvm_field_accessor

FILE = "socket-raw.atz"

EXTERNS = [
    Extern("socket", ["i32", "i32", "i32"], "i32", False),
    Extern("socketpair", ["i32", "i32", "i32", "pointer_void"], "i32", False),
    Extern("connect", ["i32", "pointer_void", "u32"], "i32", False),
    Extern("read", ["i32", "pointer_void", "usize"], "isize", False),
    Extern("write", ["i32", "pointer_void", "usize"], "isize", False),
    Extern("shutdown", ["i32", "i32"], "i32", False),
    Extern("close", ["i32"], "i32", False),
    Extern("getaddrinfo", ["pointer_u8", "pointer_u8", "pointer_void", "pointer_void"], "i32", False),
    Extern("freeaddrinfo", ["pointer_void"], "void", False),
    Extern("__errno_location", [], "pointer_void", False),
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


def module(builder):
    statements = []
    statements.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    llvm = llvm_field_accessor(builder)
    bind_types(builder, statements, llvm)
    fields = []
    for extern in EXTERNS:
        statements.append(builder.let(extern.name + "_function_type", extern.function_type(builder, llvm)))
        fields.append(
            builder.entry(
                extern.name,
                extern.declare(builder, llvm("extern_function"), builder.use(extern.name + "_function_type")),
            )
        )
    for name, value in CONSTS:
        fields.append(
            builder.entry(name, builder.module_builder.as_(builder.number(value), builder.module_builder.types_int()))
        )
    statements.append(builder.return_(builder.record(*fields)))
    return statements
