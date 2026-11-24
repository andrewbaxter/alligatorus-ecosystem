"""socket_test.atz: an llvm app checking socket.atz: a connected pair of Unix domain sockets (`pair`) carries bytes
written by `write_all` to `read` (fewer than were sent) and `read_exact` (the rest); after `shutdown_write` the reader
sees the end of the stream (`read` yields 0, `read_exact` throws 0); and the failures a caller catches as the thrown
code: a Unix socket path that does not exist (ENOENT), a path too long for `sockaddr_un` (ENAMETOOLONG), a TCP port
nothing listens on (ECONNREFUSED, port 1 on the loopback address) and a host holding a NUL byte (EAI_NONAME). The exit
status is the number of failed checks, or 100 plus the code of an exception no check expected.
"""

from ..llvm.app import fails_check, llvm_setup, main_function
from ..root_mode import APP, root_mode_finish
from . import socket

TEXTS = [
    ("hello_text", "hello"),
    ("missing_path_text", "/nonexistent-socket-test-dir/s"),
    ("long_path_text", "/" + "x" * 120),
    ("loopback_text", "127.0.0.1"),
    ("nul_host_text", "local\0host"),
]


def module(builder, mode=APP):
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("sockets", builder.import_local("socket", socket.FILE)))
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(builder.let("type_usize", builder.field(builder.use("llvm"), "usize")))
    # the read buffer: an owned byte vec (its `data` is what `read` fills, for the call), dropped with the checks
    top.append(
        builder.let(
            "bytes_new",
            builder.field(
                builder.call(builder.field(builder.use("vec"), "type"), builder.field(builder.use("llvm"), "u8")), "new"
            ),
        )
    )
    top.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    for name, text in TEXTS:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "c_string_dependency"),
                    builder.record(
                        builder.entry("name", builder.string(name)), builder.entry("text", builder.string(text))
                    ),
                ),
            )
        )

    def lowered(name):
        return builder.lower(builder.use(name))

    def socket_member(name):
        return builder.lower(builder.field(builder.use("sockets"), name))

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lowered("type_i32"))

    def usize(number):
        return builder.module_builder.as_(builder.number(number), lowered("type_usize"))

    def text(name):
        return builder.module_builder.as_(builder.call(lowered(name), builder.tuple()), socket_member("bytes_of"))

    def call(name, *arguments):
        return builder.call(socket_member(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def caught(name, body):
        """`name` bound to the code `body` throws, or -1 when it throws none."""
        return builder.let(
            name,
            builder.module_builder.try_catch_finally(
                builder.sequence(body, builder.return_(i32(-1))),
                ("error", lowered("type_i32"), builder.use("error")),
                None,
            ),
        )

    def byte(i):
        return builder.call(builder.field(builder.use("buffer"), "at"), usize(i))

    check = fails_check(builder)
    socket_a = builder.field(builder.use("socket_pair"), "a")
    socket_b = builder.field(builder.use("socket_pair"), "b")
    buffer = builder.use("buffer")
    checks = builder.sequence(
        builder.let("socket_pair", call("pair", builder.tuple())),
        builder.let("buffer", builder.call(lowered("bytes_new"), builder.tuple())),
        builder.call(builder.field(builder.use("buffer"), "zeroed"), usize(16)),
        call("write_all", socket_a, text("hello_text")),
        check(builder.equal(call("read", socket_b, buffer, usize(0), usize(3)), builder.number(3))),
        check(builder.equal(byte(0), builder.number(104))),
        check(builder.equal(byte(2), builder.number(108))),
        call("read_exact", socket_b, buffer, usize(0), usize(2)),
        check(builder.equal(byte(0), builder.number(108))),
        check(builder.equal(byte(1), builder.number(111))),
        call("shutdown_write", socket_a),
        check(builder.equal(call("read", socket_b, buffer, usize(0), usize(4)), builder.number(0))),
        caught("end_of_stream", call("read_exact", socket_b, buffer, usize(0), usize(1))),
        check(builder.equal(builder.use("end_of_stream"), builder.number(0))),
        caught("missing", builder.let("missing_socket", call("unix_connect", text("missing_path_text")))),
        check(builder.equal(builder.use("missing"), builder.number(2))),
        caught("long", builder.let("long_socket", call("unix_connect", text("long_path_text")))),
        check(builder.equal(builder.use("long"), socket_member("enametoolong"))),
        caught("refused", builder.let("refused_socket", call("tcp_connect", text("loopback_text"), i32(1)))),
        check(builder.equal(builder.use("refused"), builder.number(111))),
        caught("nul_host", builder.let("nul_socket", call("tcp_connect", text("nul_host_text"), i32(5432)))),
        check(builder.equal(builder.use("nul_host"), builder.number(-2))),
    )
    body = builder.sequence(
        builder.let("fails", i32(0)),
        builder.module_builder.try_catch_finally(
            checks,
            (
                "error",
                lowered("type_i32"),
                builder.module_builder.set(
                    builder.use("fails"), builder.module_builder.operator_add(builder.use("error"), builder.number(100))
                ),
            ),
            None,
        ),
        builder.return_(builder.use("fails")),
    )
    top.append(main_function(builder, "llvm_module", "main_function_type", body))
    top.append(root_mode_finish(mode, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
