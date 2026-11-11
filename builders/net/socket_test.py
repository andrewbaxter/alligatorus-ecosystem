"""socket-test.atz: an llvm app checking socket.atz: a connected pair of Unix domain sockets (`socketpair` from the
raw layer, adopted as owned sockets) carries bytes written by `write_all` to `read` (fewer than were sent) and
`read_exact` (the rest); after `shutdown_write` the reader sees the end of the stream (`read` yields 0, `read_exact`
throws 0); and the failures a caller catches as the thrown code: a Unix socket path that does not exist (ENOENT), a
path too long for `sockaddr_un` (ENAMETOOLONG), a TCP port nothing listens on (ECONNREFUSED, port 1 on the loopback
address) and a host holding a NUL byte (EAI_NONAME). The exit status is the number of failed checks, or 100 plus the
code of an exception no check expected.
"""

from ..apps import fails_check, func, llvm_setup
from ..root_mode import APP, root_mode_finish
from . import socket, socket_raw

TEXTS = [
    ("s_hello", "hello"),
    ("s_missing", "/nonexistent-socket-test-dir/s"),
    ("s_long", "/" + "x" * 120),
    ("s_loopback", "127.0.0.1"),
    ("s_nul_host", "local\0host"),
]


def module(e, mode=APP):
    top = []
    llvm_setup(e, top)
    top.append(e.let("sk", e.import_local("socket", socket.FILE)))
    top.append(e.let("raw", e.import_local("raw", socket_raw.FILE)))
    top.append(
        e.let("t_pu8", e.call(e.fld(e.v("llvm"), "ptr"), e.fld(e.v("llvm"), "u8")))
    )
    top.append(
        e.let("t_pv", e.call(e.fld(e.v("llvm"), "ptr"), e.fld(e.v("llvm"), "void")))
    )
    top.append(e.let("t_u64", e.fld(e.v("llvm"), "u64")))
    top.append(e.let("t_pi32", e.call(e.fld(e.v("llvm"), "ptr"), e.v("t_i32"))))
    top.append(
        e.let(
            "main_fn_t",
            e.call(
                e.fld(e.v("llvm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32"))),
            ),
        )
    )
    for name, text in TEXTS:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("llvm"), "cstr_dep"),
                    e.rec(e.p("name", e.s(name)), e.p("text", e.s(text))),
                ),
            )
        )

    def lo(name):
        return e.lower(e.v(name))

    def sk(name):
        return e.lower(e.fld(e.v("sk"), name))

    def rw(name):
        return e.lower(e.fld(e.v("raw"), name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def text(name):
        return e.mb.as_(e.call(lo(name), e.tup()), sk("bytes_of"))

    def call(name, *args):
        return e.call(sk(name), args[0] if len(args) == 1 else e.tup(*args))

    def caught(name, body_):
        """`name` bound to the code `body_` throws, or -1 when it throws none."""
        return e.let(
            name,
            e.mb.try_catch_finally(
                e.seq(body_, e.ret(i32(-1))), ("err", lo("t_i32"), e.v("err")), None
            ),
        )

    def conv(value, ty):
        return e.call(
            e.lower(e.fld(e.v("llvm"), "ptr_cast")),
            e.rec(e.p("value", value), e.p("to", ty)),
        )

    def byte(i):
        return e.call(e.fld(e.v("buf"), "at"), e.n(i))

    check = fails_check(e)
    a = e.v("a")
    b = e.v("b")
    buf = e.v("buf")
    checks = e.seq(
        e.let(
            "pair",
            conv(
                e.call(
                    e.lower(e.fld(e.v("c"), "malloc")), e.mb.as_(e.n(8), lo("t_u64"))
                ),
                lo("t_pi32"),
            ),
        ),
        e.let(
            "rc",
            e.call(
                rw("socketpair"),
                e.tup(
                    e.mb.as_(rw("af_unix"), lo("t_i32")),
                    e.mb.as_(rw("sock_stream"), lo("t_i32")),
                    i32(0),
                    conv(e.v("pair"), lo("t_pv")),
                ),
            ),
        ),
        check(e.eq(e.v("rc"), e.n(0))),
        e.let(
            "a", e.mb.as_(e.call(e.fld(e.v("pair"), "at"), e.n(0)), sk("own_socket"))
        ),
        e.let(
            "b", e.mb.as_(e.call(e.fld(e.v("pair"), "at"), e.n(1)), sk("own_socket"))
        ),
        e.let(
            "buf",
            conv(
                e.call(
                    e.lower(e.fld(e.v("c"), "malloc")), e.mb.as_(e.n(16), lo("t_u64"))
                ),
                lo("t_pu8"),
            ),
        ),
        call("write_all", a, text("s_hello")),
        check(e.eq(call("read", b, buf, i32(3)), e.n(3))),
        check(e.eq(byte(0), e.n(104))),
        check(e.eq(byte(2), e.n(108))),
        call("read_exact", b, buf, i32(2)),
        check(e.eq(byte(0), e.n(108))),
        check(e.eq(byte(1), e.n(111))),
        call("shutdown_write", a),
        check(e.eq(call("read", b, buf, i32(4)), e.n(0))),
        caught("eof", call("read_exact", b, buf, i32(1))),
        check(e.eq(e.v("eof"), e.n(0))),
        caught("missing", e.let("m", call("unix_connect", text("s_missing")))),
        check(e.eq(e.v("missing"), e.n(2))),
        caught("long", e.let("l", call("unix_connect", text("s_long")))),
        check(e.eq(e.v("long"), sk("enametoolong"))),
        caught("refused", e.let("r", call("tcp_connect", text("s_loopback"), i32(1)))),
        check(e.eq(e.v("refused"), e.n(111))),
        caught("nul", e.let("n", call("tcp_connect", text("s_nul_host"), i32(5432)))),
        check(e.eq(e.v("nul"), e.n(-2))),
        e.call(e.lower(e.fld(e.v("c"), "free")), conv(e.v("buf"), lo("t_pv"))),
        e.call(e.lower(e.fld(e.v("c"), "free")), conv(e.v("pair"), lo("t_pv"))),
    )
    body = e.seq(
        e.let("fails", i32(0)),
        e.mb.try_catch_finally(
            checks,
            (
                "err",
                lo("t_i32"),
                e.mb.set(e.v("fails"), e.mb.operator_add(e.v("err"), e.n(100))),
            ),
            None,
        ),
        e.ret(e.v("fails")),
    )
    top.append(func(e, "llvm", "ll", "main", [], "main_fn_t", body, "export_fn"))
    top.append(root_mode_finish(mode, e, e.v("llvm"), e.v("ll")))
    return top
