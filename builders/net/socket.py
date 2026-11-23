"""socket.atz: blocking stream sockets for the llvm target (Linux), over socket-raw.atz.

- `socket` is a destructor.atz type over the descriptor (`i32`) whose destroy closes it: a binding holding one
  closes it when dropped; `socket_ref` the borrow the functions take (an owned socket passes as one). Sockets are
  made by the constructors below only (the adopting type stays here: no descriptor becomes a socket elsewhere).
- `socket_pair` is the owned record (record-llvm.atz) `{a, b}` of two sockets, `socket_pair_ref` its borrow.
- `bytes` is the byte slice type (slice.atz) data is written from; reads fill a caller's buffer (`ptr(u8)`, length).
- Failures throw an `i32`: errno (positive) for a failed call, `getaddrinfo`'s code (negative) when a host name does
  not resolve, 0 when the peer ended the stream before a `read_exact` was satisfied. Calls interrupted by a signal
  (EINTR) are retried.

Functions:
- `pair(())`: a connected pair of Unix domain stream sockets (`socketpair`), as a `socket_pair`.
- `tcp_connect((host, port))`: a connected TCP socket to `host` (bytes: a name or a numeric address) and `port`
  (`i32`): the resolved addresses are tried in order, the last one's errno thrown when none connects; a host
  holding a NUL byte throws `EAI_NONAME` (-2), as a name that does not resolve.
- `unix_connect(path)`: a connected Unix domain stream socket to the socket file `path` (bytes); a path that does not
  fit `sockaddr_un` (107 bytes) or holds a NUL byte throws `ENAMETOOLONG`.
- `read((s, b, at, len))` -> `usize`: up to `len` (`usize`) bytes into the byte vec `b` (a `ref`) from `at`, the
  count read (0 at the end of the stream); a range past the vec's length traps.
- `read_exact((s, b, at, len))`: exactly `len` (`usize`) bytes into `b` from `at` (throws 0 when the stream ends
  first); a range past the vec's length traps.
- `write_all((s, data))`: all of `data`.
- `shutdown_write(s)`: the end of what is sent (the peer reads the end of the stream; reading continues).
- Constants: socket-raw's `eintr`, `enametoolong`.

The NUL-terminated copy of a host name and the address blocks are heap blocks owned by the call; an allocation that
fails traps.
"""

from ..eco_mb import p
from ..llvm import scratch
from ..target_mb import TargetLlvm, conv, lib_func_dep
from . import socket_raw

FILE = "socket.atz"

_TG = TargetLlvm()
# the out-parameter blocks' bytes: getaddrinfo's hints and result, a Unix socket address
BLOCK_BYTES = [48, 8, 110]
_D = 1


def _lo(e, name):
    return e.lower(e.v(name))


def _k(e, name, ty="t_i32"):
    """The raw layer's constant `name` as the type binding `ty` (an `i32` unless given), in a body."""
    return e.mb.as_(e.lower(e.fld(e.v("raw"), name)), _lo(e, ty))


def _x(e, name, *args):
    """A call of the raw layer's extern `name`."""
    arg = e.tup(*args) if len(args) != 1 else args[0]
    return e.call(e.lower(e.fld(e.v("raw"), name)), arg)


def _throw(e, value):
    return e.call(e.lower(e.fld(e.v("lib"), "throw")), value)


def _i32(e, n):
    return e.mb.as_(e.n(n), _lo(e, "t_i32"))


def _cast(e, value, ty):
    return conv(e, _lo(e, "ptr_cast"), value, _lo(e, ty))


def _at(e, base, offset, ty):
    """The place of type `ty` (a pointer type binding) at byte `offset` of the block `base` (a `ptr(void)`)."""
    return e.call(
        e.fld(_cast(e, e.mb.operator_add(_cast(e, base, "t_pu8"), e.n(offset)), ty), "at"),
        e.n(0),
    )


def _errno(e):
    return e.call(e.fld(_cast(e, _x(e, "__errno_location"), "t_pi32"), "at"), e.n(0))


def _usize(e, n):
    return e.mb.as_(e.n(n), _lo(e, "t_usize"))


def _count(e, n):
    """The byte count `n` a successful `read`/`write` returned (an `isize`, ssize_t: non-negative once the -1 failure
    is excluded) as a `usize`: the one conversion from C's signed count, lossless there."""
    return _wrap(e, n, "t_usize")


def _wrap(e, value, ty):
    return e.call(e.fld(value, "wrap"), _lo(e, ty))


def _loop(e, label, *stmts):
    """An endless loop `return_label(label)` leaves."""
    return e.mb.labeled(label, e.foreach(_TG.loop(e, _D), "_", e.seq(*stmts)))


def _retrying(e, label, call_, result, *on_ok):
    """A loop running `call_` (an `isize` count, -1 on failure) until a signal does not interrupt it: `result` bound to
    the count, a failure throws errno, `on_ok` the statements after a successful call (`return_label(label)` ends the
    loop)."""
    return _loop(
        e,
        label,
        e.let(result, call_),
        e.if_else(
            e.mb.operator_lt(e.v(result), e.n(0)),
            e.seq(
                e.let("err", _errno(e)),
                e.if_only(e.not_(e.eq(e.v("err"), _k(e, "eintr"))), _throw(e, e.v("err"))),
            ),
            e.seq(*on_ok),
        ),
    )


def _checked(e, call_):
    """`call_` (0, or -1 setting errno); errno thrown on failure."""
    return e.seq(
        e.let("rc", call_),
        e.if_only(e.not_(e.eq(e.v("rc"), _i32(e, 0))), _throw(e, _errno(e))),
    )


def _fns(e):
    """(name, parameter names, parameter type bindings, result type binding, body)."""
    fns = []

    def fn(name, params, types, ret, *stmts):
        fns.append((name, params, types, ret, e.seq(*stmts)))

    def at(base, offset, ty):
        return _at(e, e.v(base), offset, ty)

    fn(
        "tcp_connect",
        ["host", "port"],
        ["bytes", "t_i32"],
        "socket",
        e.let("hb", e.v("host")),
        *scratch.cstr_copy(e, "chost", "hb"),
        e.if_only(e.not_(e.v("chost_whole")), _throw(e, _k(e, "eai_noname"))),
        *scratch.block(e, "hints", 48),
        e.mb.set(at("hints_p", 8, "t_pi32"), _k(e, "sock_stream")),
        *scratch.block(e, "res", 8),
        e.let(
            "rc",
            _x(
                e,
                "getaddrinfo",
                e.v("chost"),
                _lo(e, "null_pu8"),
                e.v("hints_p"),
                e.v("res_p"),
            ),
        ),
        e.if_only(e.not_(e.eq(e.v("rc"), _i32(e, 0))), _throw(e, e.v("rc"))),
        e.let("list", at("res_p", 0, "t_ppv")),
        e.let("ai", e.v("list")),
        e.let("last", _i32(e, 0)),
        e.let("found", _i32(e, -1)),
        _loop(
            e,
            "addrs",
            e.if_only(e.eq(e.v("ai"), _lo(e, "null_pv")), e.mb.return_label("addrs")),
            e.let("addr", at("ai", 24, "t_ppv")),
            # the port, big-endian at byte 2 of both sockaddr_in and sockaddr_in6
            e.mb.set(
                _at(e, e.v("addr"), 2, "t_pu8"),
                _wrap(e, e.mb.operator_shr(e.v("port"), _i32(e, 8)), "t_u8"),
            ),
            e.mb.set(
                _at(e, e.v("addr"), 3, "t_pu8"),
                _wrap(e, e.mb.operator_and(e.v("port"), _i32(e, 255)), "t_u8"),
            ),
            e.let(
                "fd",
                _x(
                    e,
                    "socket",
                    at("ai", 4, "t_pi32"),
                    e.mb.operator_or(at("ai", 8, "t_pi32"), _k(e, "sock_cloexec")),
                    at("ai", 12, "t_pi32"),
                ),
            ),
            e.if_else(
                e.mb.operator_lt(e.v("fd"), _i32(e, 0)),
                e.mb.set(e.v("last"), _errno(e)),
                e.seq(
                    e.let(
                        "crc",
                        _x(e, "connect", e.v("fd"), e.v("addr"), at("ai", 16, "t_pu32")),
                    ),
                    e.if_only(
                        e.eq(e.v("crc"), _i32(e, 0)),
                        e.seq(
                            e.mb.set(e.v("found"), e.v("fd")),
                            e.mb.return_label("addrs"),
                        ),
                    ),
                    e.mb.set(e.v("last"), _errno(e)),
                    e.let("closed", _x(e, "close", e.v("fd"))),
                ),
            ),
            e.mb.set(e.v("ai"), at("ai", 40, "t_ppv")),
        ),
        _x(e, "freeaddrinfo", e.v("list")),
        e.if_only(e.mb.operator_lt(e.v("found"), _i32(e, 0)), _throw(e, e.v("last"))),
        e.let("s", e.mb.as_(e.v("found"), _lo(e, "own_socket"))),
        e.ret(e.call(e.fld(e.v("s"), "move"), e.tup())),
    )
    fn(
        "unix_connect",
        ["path"],
        ["bytes"],
        "socket",
        e.let("pb", e.v("path")),
        e.if_only(
            e.mb.operator_ge(e.fld(e.v("pb"), "len"), _k(e, "unix_path_max", "t_usize")),
            _throw(e, _k(e, "enametoolong")),
        ),
        *scratch.cstr_copy(e, "cpath", "pb"),
        e.if_only(e.not_(e.v("cpath_whole")), _throw(e, _k(e, "enametoolong"))),
        *scratch.block(e, "sa", 110),
        e.mb.set(at("sa_p", 0, "t_pu16"), _wrap(e, _k(e, "af_unix"), "t_u16")),
        e.let(
            "copied",
            e.call(
                _lo(e, "memcpy"),
                e.tup(
                    _cast(
                        e,
                        e.mb.operator_add(_cast(e, e.v("sa_p"), "t_pu8"), e.n(2)),
                        "t_pv",
                    ),
                    _cast(e, e.v("cpath"), "t_pv"),
                    _TG.size(e, e.mb.operator_add(e.fld(e.v("pb"), "len"), e.n(1)), _D),
                ),
            ),
        ),
        e.let(
            "fd",
            _x(
                e,
                "socket",
                _k(e, "af_unix"),
                e.mb.operator_or(_k(e, "sock_stream"), _k(e, "sock_cloexec")),
                _i32(e, 0),
            ),
        ),
        e.if_only(e.mb.operator_lt(e.v("fd"), _i32(e, 0)), _throw(e, _errno(e))),
        e.let("s", e.mb.as_(e.v("fd"), _lo(e, "own_socket"))),
        _checked(
            e,
            _x(
                e,
                "connect",
                e.v("s"),
                e.v("sa_p"),
                # socklen_t: the path is shorter than unix_path_max (checked above), so the length fits
                _wrap(e, e.mb.operator_add(e.fld(e.v("pb"), "len"), e.n(3)), "t_u32"),
            ),
        ),
        e.ret(e.call(e.fld(e.v("s"), "move"), e.tup())),
    )
    # buf_span(b, at, len): the `len` bytes of the byte vec `b` from `at`, a `ptr(u8)`; a range past its end traps
    fn(
        "buf_span",
        ["b", "at", "len"],
        ["buf_ref", "t_usize", "t_usize"],
        "t_pu8",
        e.let("n", e.mb.as_(e.fld(e.v("b"), "len"), _lo(e, "t_usize"))),
        e.if_only(e.mb.operator_gt(e.v("at"), e.v("n")), _TG.trap(e, _D)),
        e.if_only(e.mb.operator_gt(e.v("len"), e.mb.operator_sub(e.v("n"), e.v("at"))), _TG.trap(e, _D)),
        e.ret(e.mb.operator_add(_cast(e, e.mb.field(e.v("b"), _lo(e, "vec_data_key")), "t_pu8"), e.v("at"))),
    )

    def span(b, at, len_):
        return e.call(_lo(e, "buf_span"), e.tup(e.v(b), e.v(at), e.v(len_)))

    fn(
        "read",
        ["s", "b", "at", "len"],
        ["socket_ref", "buf_ref", "t_usize", "t_usize"],
        "t_usize",
        e.let("buf", span("b", "at", "len")),
        e.let("got", _usize(e, 0)),
        _retrying(
            e,
            "reading",
            _x(
                e,
                "read",
                e.v("s"),
                _cast(e, e.v("buf"), "t_pv"),
                e.v("len"),
            ),
            "n",
            e.mb.set(e.v("got"), _count(e, e.v("n"))),
            e.mb.return_label("reading"),
        ),
        e.ret(e.v("got")),
    )
    fn(
        "read_exact",
        ["s", "b", "at", "len"],
        ["socket_ref", "buf_ref", "t_usize", "t_usize"],
        "t_void",
        e.let("buf", span("b", "at", "len")),
        e.let("done", _usize(e, 0)),
        _loop(
            e,
            "all",
            e.if_only(e.mb.operator_ge(e.v("done"), e.v("len")), e.mb.return_label("all")),
            _retrying(
                e,
                "reading",
                _x(
                    e,
                    "read",
                    e.v("s"),
                    _cast(e, e.mb.operator_add(e.v("buf"), e.v("done")), "t_pv"),
                    e.mb.operator_sub(e.v("len"), e.v("done")),
                ),
                "n",
                e.if_only(e.eq(e.v("n"), e.n(0)), _throw(e, _i32(e, 0))),
                e.mb.set(e.v("done"), e.mb.operator_add(e.v("done"), _count(e, e.v("n")))),
                e.mb.return_label("reading"),
            ),
        ),
    )
    fn(
        "write_all",
        ["s", "data"],
        ["socket_ref", "bytes"],
        "t_void",
        e.let("d", e.v("data")),
        e.let("done", _usize(e, 0)),
        _loop(
            e,
            "all",
            e.if_only(
                e.mb.operator_ge(e.v("done"), e.fld(e.v("d"), "len")),
                e.mb.return_label("all"),
            ),
            _retrying(
                e,
                "writing",
                _x(
                    e,
                    "write",
                    e.v("s"),
                    _cast(
                        e,
                        e.mb.operator_add(e.fld(e.v("d"), "data"), e.v("done")),
                        "t_pv",
                    ),
                    e.mb.operator_sub(e.fld(e.v("d"), "len"), e.v("done")),
                ),
                "n",
                e.mb.set(e.v("done"), e.mb.operator_add(e.v("done"), _count(e, e.v("n")))),
                e.mb.return_label("writing"),
            ),
        ),
    )
    fn(
        "shutdown_write",
        ["s"],
        ["socket_ref"],
        "t_void",
        _checked(e, _x(e, "shutdown", e.v("s"), _k(e, "shut_wr"))),
    )
    fn(
        "pair",
        [],
        [],
        "socket_pair",
        *scratch.block(e, "fds", 8),
        _checked(
            e,
            _x(
                e,
                "socketpair",
                _k(e, "af_unix"),
                e.mb.operator_or(_k(e, "sock_stream"), _k(e, "sock_cloexec")),
                _i32(e, 0),
                e.v("fds_p"),
            ),
        ),
        e.let("sa", e.mb.as_(at("fds_p", 0, "t_pi32"), _lo(e, "own_socket"))),
        e.let("sb", e.mb.as_(at("fds_p", 4, "t_pi32"), _lo(e, "own_socket"))),
        e.ret(
            e.call(
                _lo(e, "socket_pair_make"),
                e.rec(
                    p("a", e.call(e.fld(e.v("sa"), "move"), e.tup())), p("b", e.call(e.fld(e.v("sb"), "move"), e.tup()))
                ),
            )
        ),
    )
    return fns


def module(e):
    x = []
    llvm = scratch.prelude(e, x, "raw", socket_raw.FILE, BLOCK_BYTES)
    # the reads' destination: a borrowed byte vec, its storage reached through the sys-only key the prelude binds
    x.append(e.let("buf_ref", e.fld(e.v("scratch_vec"), "ref")))
    x.append(e.let("t_u16", llvm("u16")))
    for name, of in [
        ("t_ppv", "t_pv"),
        ("t_pi32", "t_i32"),
        ("t_pu32", "t_u32"),
        ("t_pu16", "t_u16"),
    ]:
        x.append(e.let(name, e.call(llvm("ptr"), e.v(of))))
    for name, ty in [("null_pv", "t_pv"), ("null_pu8", "t_pu8")]:
        x.append(
            e.let(
                name,
                e.call(llvm("ref_fn"), e.rec(p("ref", e.s("null")), p("ty", e.v(ty)))),
            )
        )
    scratch.owned(e, x, "socket", "t_i32", lambda: _x(e, "close", e.v("self")))
    x.append(e.let("record", e.import_local("record", "record-llvm.atz")))
    x.append(
        e.let(
            "socket_pair_r",
            e.call(
                e.fld(e.v("record"), "type"),
                e.rec(p("fields", e.rec(p("a", e.v("socket")), p("b", e.v("socket"))))),
            ),
        )
    )
    for name, part in [("socket_pair", "type"), ("socket_pair_ref", "ref"), ("socket_pair_make", "new")]:
        x.append(e.let(name, e.fld(e.v("socket_pair_r"), part)))
    for name, params, types, ret, fbody in _fns(e):
        fn_t = e.call(
            llvm("fn_throws"),
            e.rec(
                p("params", e.tup(*[e.v(t) for t in types])),
                p("ret", e.v(ret)),
                p("throws", e.v("t_i32")),
            ),
        )
        x.append(e.let(name + "_fn_t", fn_t))
        lib_func_dep(e, x, "lib", name, params, e.v(name + "_fn_t"), fbody)
    members = ["socket", "socket_ref", "socket_pair", "socket_pair_ref", "bytes", "bytes_of"]
    members += [
        "pair",
        "tcp_connect",
        "unix_connect",
        "read",
        "read_exact",
        "write_all",
        "shutdown_write",
    ]
    fields = [p(m, e.v(m)) for m in members] + [p(c, e.fld(e.v("raw"), c)) for c in ["eintr", "enametoolong"]]
    x.append(e.ret(e.rec(*fields)))
    return x
