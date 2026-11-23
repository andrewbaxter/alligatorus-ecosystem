"""socket-test.atz: an llvm app checking socket.atz: a connected pair of Unix domain sockets (`pair`) carries bytes
written by `write_all` to `read` (fewer than were sent) and `read_exact` (the rest); after `shutdown_write` the reader
sees the end of the stream (`read` yields 0, `read_exact` throws 0); and the failures a caller catches as the thrown
code: a Unix socket path that does not exist (ENOENT), a path too long for `sockaddr_un` (ENAMETOOLONG), a TCP port
nothing listens on (ECONNREFUSED, port 1 on the loopback address) and a host holding a NUL byte (EAI_NONAME). The exit
status is the number of failed checks, or 100 plus the code of an exception no check expected.
"""

from ..llvm.app import fails_check, llvm_setup, main_func
from ..root_mode import APP, root_mode_finish
from . import socket

TEXTS = [
    ("s_hello", "hello"),
    ("s_missing", "/nonexistent-socket-test-dir/s"),
    ("s_long", "/" + "x" * 120),
    ("s_loopback", "127.0.0.1"),
    ("s_nul_host", "local\0host"),
]


def module(builder, mode=APP):
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("sk", builder.import_local("socket", socket.FILE)))
    top.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    top.append(builder.let("t_usize", builder.field(builder.use("llvm"), "usize")))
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
            "main_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    for name, text in TEXTS:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "cstr_dep"),
                    builder.record(
                        builder.entry("name", builder.string(name)), builder.entry("text", builder.string(text))
                    ),
                ),
            )
        )

    def lowered(name):
        return builder.lower(builder.use(name))

    def socket_member(name):
        return builder.lower(builder.field(builder.use("sk"), name))

    def i32(number):
        return builder.module_builder.as_(builder.number(number), lowered("t_i32"))

    def usize(number):
        return builder.module_builder.as_(builder.number(number), lowered("t_usize"))

    def text(name):
        return builder.module_builder.as_(builder.call(lowered(name), builder.tuple()), socket_member("bytes_of"))

    def call(name, *arguments):
        return builder.call(socket_member(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def caught(name, body):
        """`name` bound to the code `body_` throws, or -1 when it throws none."""
        return builder.let(
            name,
            builder.module_builder.try_catch_finally(
                builder.sequence(body, builder.return_(i32(-1))), ("err", lowered("t_i32"), builder.use("err")), None
            ),
        )

    def byte(i):
        return builder.call(builder.field(builder.use("buf"), "at"), usize(i))

    check = fails_check(builder)
    socket_a = builder.field(builder.use("pr"), "a")
    socket_b = builder.field(builder.use("pr"), "b")
    buffer = builder.use("buf")
    checks = builder.sequence(
        builder.let("pr", call("pair", builder.tuple())),
        builder.let("buf", builder.call(lowered("bytes_new"), builder.tuple())),
        builder.call(builder.field(builder.use("buf"), "zeroed"), usize(16)),
        call("write_all", socket_a, text("s_hello")),
        check(builder.equal(call("read", socket_b, buffer, usize(0), usize(3)), builder.number(3))),
        check(builder.equal(byte(0), builder.number(104))),
        check(builder.equal(byte(2), builder.number(108))),
        call("read_exact", socket_b, buffer, usize(0), usize(2)),
        check(builder.equal(byte(0), builder.number(108))),
        check(builder.equal(byte(1), builder.number(111))),
        call("shutdown_write", socket_a),
        check(builder.equal(call("read", socket_b, buffer, usize(0), usize(4)), builder.number(0))),
        caught("eof", call("read_exact", socket_b, buffer, usize(0), usize(1))),
        check(builder.equal(builder.use("eof"), builder.number(0))),
        caught("missing", builder.let("m", call("unix_connect", text("s_missing")))),
        check(builder.equal(builder.use("missing"), builder.number(2))),
        caught("long", builder.let("l", call("unix_connect", text("s_long")))),
        check(builder.equal(builder.use("long"), socket_member("enametoolong"))),
        caught("refused", builder.let("r", call("tcp_connect", text("s_loopback"), i32(1)))),
        check(builder.equal(builder.use("refused"), builder.number(111))),
        caught("nul", builder.let("n", call("tcp_connect", text("s_nul_host"), i32(5432)))),
        check(builder.equal(builder.use("nul"), builder.number(-2))),
    )
    body = builder.sequence(
        builder.let("fails", i32(0)),
        builder.module_builder.try_catch_finally(
            checks,
            (
                "err",
                lowered("t_i32"),
                builder.module_builder.set(
                    builder.use("fails"), builder.module_builder.operator_add(builder.use("err"), builder.number(100))
                ),
            ),
            None,
        ),
        builder.return_(builder.use("fails")),
    )
    top.append(main_func(builder, "ll", "main_fn_t", body))
    top.append(root_mode_finish(mode, builder, builder.use("platform"), builder.use("ll")))
    return top
