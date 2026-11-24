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
- `read((stream, buffer, at, length))` -> `usize`: up to `length` (`usize`) bytes into the byte vec `buffer` (a `ref`)
  from `at`, the count read (0 at the end of the stream); a range past the vec's length traps.
- `read_exact((stream, buffer, at, length))`: exactly `length` (`usize`) bytes into `buffer` from `at` (throws 0 when
  the stream ends first); a range past the vec's length traps.
- `write_all((stream, data))`: all of `data`.
- `shutdown_write(stream)`: the end of what is sent (the peer reads the end of the stream; reading continues).
- Constants: socket-raw's `eintr`, `enametoolong`.

The NUL-terminated copy of a host name and the address blocks are heap blocks owned by the call; an allocation that
fails traps.
"""

from ..eco_mb import entry
from ..llvm import scratch
from ..target_mb import TargetLlvm, convert, library_function_dependency
from . import socket_raw

FILE = "socket.atz"

_TARGET = TargetLlvm()
# the out-parameter blocks' bytes: getaddrinfo's hints and result, a Unix socket address
BLOCK_BYTES = [48, 8, 110]
_DEPTH = 1


def _lowered_use(builder, name):
    return builder.lower(builder.use(name))


def _raw_constant(builder, name, type_="type_i32"):
    """The raw layer's constant `name` as the type binding `type_` (an `i32` unless given), in a body."""
    return builder.module_builder.as_(
        builder.lower(builder.field(builder.use("raw"), name)), _lowered_use(builder, type_)
    )


def _raw_call(builder, name, *arguments):
    """A call of the raw layer's extern `name`."""
    argument = builder.tuple(*arguments) if len(arguments) != 1 else arguments[0]
    return builder.call(builder.lower(builder.field(builder.use("raw"), name)), argument)


def _throw(builder, value):
    return builder.call(builder.lower(builder.field(builder.use("lib"), "throw")), value)


def _i32(builder, number):
    return builder.module_builder.as_(builder.number(number), _lowered_use(builder, "type_i32"))


def _cast(builder, value, type_):
    return convert(builder, _lowered_use(builder, "pointer_cast"), value, _lowered_use(builder, type_))


def _at(builder, base, offset, type_):
    """The place of type `type_` (a pointer type binding) at byte `offset` of the block `base` (a `ptr(void)`)."""
    return builder.call(
        builder.field(
            _cast(
                builder,
                builder.module_builder.operator_add(_cast(builder, base, "type_pointer_u8"), builder.number(offset)),
                type_,
            ),
            "at",
        ),
        builder.number(0),
    )


def _errno(builder):
    return builder.call(
        builder.field(_cast(builder, _raw_call(builder, "__errno_location"), "type_pointer_i32"), "at"),
        builder.number(0),
    )


def _usize(builder, number):
    return builder.module_builder.as_(builder.number(number), _lowered_use(builder, "type_usize"))


def _count(builder, returned):
    """The byte count `returned` a successful `read`/`write` returned (an `isize`, ssize_t: non-negative once the -1
    failure is excluded) as a `usize`: the one conversion from C's signed count, lossless there."""
    return _wrap(builder, returned, "type_usize")


def _wrap(builder, value, type_):
    return builder.call(builder.field(value, "wrap"), _lowered_use(builder, type_))


def _loop(builder, label, *statements):
    """An endless loop `return_label(label)` leaves."""
    return builder.module_builder.labeled(
        label, builder.foreach(_TARGET.loop(builder, _DEPTH), "_", builder.sequence(*statements))
    )


def _retrying(builder, label, call_, result, *on_ok):
    """A loop running `call_` (an `isize` count, -1 on failure) until a signal does not interrupt it: `result` bound to
    the count, a failure throws errno, `on_ok` the statements after a successful call (`return_label(label)` ends the
    loop)."""
    return _loop(
        builder,
        label,
        builder.let(result, call_),
        builder.if_else(
            builder.module_builder.operator_lt(builder.use(result), builder.number(0)),
            builder.sequence(
                builder.let("error", _errno(builder)),
                builder.if_only(
                    builder.not_(builder.equal(builder.use("error"), _raw_constant(builder, "eintr"))),
                    _throw(builder, builder.use("error")),
                ),
            ),
            builder.sequence(*on_ok),
        ),
    )


def _checked(builder, call_):
    """`call_` (0, or -1 setting errno); errno thrown on failure."""
    return builder.sequence(
        builder.let("result_code", call_),
        builder.if_only(
            builder.not_(builder.equal(builder.use("result_code"), _i32(builder, 0))), _throw(builder, _errno(builder))
        ),
    )


def _functions(builder):
    """(name, parameter names, parameter type bindings, result type binding, body)."""
    functions = []

    def function(name, params, types, result_type, *statements):
        functions.append((name, params, types, result_type, builder.sequence(*statements)))

    def at(base, offset, type_):
        return _at(builder, builder.use(base), offset, type_)

    function(
        "tcp_connect",
        ["host", "port"],
        ["bytes", "type_i32"],
        "socket",
        builder.let("host_bytes", builder.use("host")),
        *scratch.c_string_copy(builder, "c_host", "host_bytes"),
        builder.if_only(
            builder.not_(builder.use("c_host_whole")), _throw(builder, _raw_constant(builder, "eai_noname"))
        ),
        *scratch.block(builder, "hints", 48),
        builder.module_builder.set(at("hints_p", 8, "type_pointer_i32"), _raw_constant(builder, "sock_stream")),
        *scratch.block(builder, "result", 8),
        builder.let(
            "result_code",
            _raw_call(
                builder,
                "getaddrinfo",
                builder.use("c_host"),
                _lowered_use(builder, "null_pointer_u8"),
                builder.use("hints_p"),
                builder.use("result_p"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.equal(builder.use("result_code"), _i32(builder, 0))),
            _throw(builder, builder.use("result_code")),
        ),
        builder.let("list", at("result_p", 0, "type_pointer_pointer_void")),
        builder.let("address_info", builder.use("list")),
        builder.let("last", _i32(builder, 0)),
        builder.let("found", _i32(builder, -1)),
        _loop(
            builder,
            "addresses",
            builder.if_only(
                builder.equal(builder.use("address_info"), _lowered_use(builder, "null_pointer_void")),
                builder.module_builder.return_label("addresses"),
            ),
            builder.let("address", at("address_info", 24, "type_pointer_pointer_void")),
            # the port, big-endian at byte 2 of both sockaddr_in and sockaddr_in6
            builder.module_builder.set(
                _at(builder, builder.use("address"), 2, "type_pointer_u8"),
                _wrap(builder, builder.module_builder.operator_shr(builder.use("port"), _i32(builder, 8)), "type_u8"),
            ),
            builder.module_builder.set(
                _at(builder, builder.use("address"), 3, "type_pointer_u8"),
                _wrap(builder, builder.module_builder.operator_and(builder.use("port"), _i32(builder, 255)), "type_u8"),
            ),
            builder.let(
                "descriptor",
                _raw_call(
                    builder,
                    "socket",
                    at("address_info", 4, "type_pointer_i32"),
                    builder.module_builder.operator_or(
                        at("address_info", 8, "type_pointer_i32"), _raw_constant(builder, "sock_cloexec")
                    ),
                    at("address_info", 12, "type_pointer_i32"),
                ),
            ),
            builder.if_else(
                builder.module_builder.operator_lt(builder.use("descriptor"), _i32(builder, 0)),
                builder.module_builder.set(builder.use("last"), _errno(builder)),
                builder.sequence(
                    builder.let(
                        "connect_result",
                        _raw_call(
                            builder,
                            "connect",
                            builder.use("descriptor"),
                            builder.use("address"),
                            at("address_info", 16, "type_pointer_u32"),
                        ),
                    ),
                    builder.if_only(
                        builder.equal(builder.use("connect_result"), _i32(builder, 0)),
                        builder.sequence(
                            builder.module_builder.set(builder.use("found"), builder.use("descriptor")),
                            builder.module_builder.return_label("addresses"),
                        ),
                    ),
                    builder.module_builder.set(builder.use("last"), _errno(builder)),
                    builder.let("closed", _raw_call(builder, "close", builder.use("descriptor"))),
                ),
            ),
            builder.module_builder.set(
                builder.use("address_info"), at("address_info", 40, "type_pointer_pointer_void")
            ),
        ),
        _raw_call(builder, "freeaddrinfo", builder.use("list")),
        builder.if_only(
            builder.module_builder.operator_lt(builder.use("found"), _i32(builder, 0)),
            _throw(builder, builder.use("last")),
        ),
        builder.let("stream", builder.module_builder.as_(builder.use("found"), _lowered_use(builder, "own_socket"))),
        builder.return_(builder.call(builder.field(builder.use("stream"), "move"), builder.tuple())),
    )
    function(
        "unix_connect",
        ["path"],
        ["bytes"],
        "socket",
        builder.let("path_bytes", builder.use("path")),
        builder.if_only(
            builder.module_builder.operator_ge(
                builder.field(builder.use("path_bytes"), "len"), _raw_constant(builder, "unix_path_max", "type_usize")
            ),
            _throw(builder, _raw_constant(builder, "enametoolong")),
        ),
        *scratch.c_string_copy(builder, "c_path", "path_bytes"),
        builder.if_only(
            builder.not_(builder.use("c_path_whole")), _throw(builder, _raw_constant(builder, "enametoolong"))
        ),
        *scratch.block(builder, "socket_address", 110),
        builder.module_builder.set(
            at("socket_address_p", 0, "type_pointer_u16"), _wrap(builder, _raw_constant(builder, "af_unix"), "type_u16")
        ),
        builder.let(
            "copied",
            builder.call(
                _lowered_use(builder, "memcpy"),
                builder.tuple(
                    _cast(
                        builder,
                        builder.module_builder.operator_add(
                            _cast(builder, builder.use("socket_address_p"), "type_pointer_u8"), builder.number(2)
                        ),
                        "type_pointer_void",
                    ),
                    _cast(builder, builder.use("c_path"), "type_pointer_void"),
                    _TARGET.size(
                        builder,
                        builder.module_builder.operator_add(
                            builder.field(builder.use("path_bytes"), "len"), builder.number(1)
                        ),
                        _DEPTH,
                    ),
                ),
            ),
        ),
        builder.let(
            "descriptor",
            _raw_call(
                builder,
                "socket",
                _raw_constant(builder, "af_unix"),
                builder.module_builder.operator_or(
                    _raw_constant(builder, "sock_stream"), _raw_constant(builder, "sock_cloexec")
                ),
                _i32(builder, 0),
            ),
        ),
        builder.if_only(
            builder.module_builder.operator_lt(builder.use("descriptor"), _i32(builder, 0)),
            _throw(builder, _errno(builder)),
        ),
        builder.let(
            "stream", builder.module_builder.as_(builder.use("descriptor"), _lowered_use(builder, "own_socket"))
        ),
        _checked(
            builder,
            _raw_call(
                builder,
                "connect",
                builder.use("stream"),
                builder.use("socket_address_p"),
                # socklen_t: the path is shorter than unix_path_max (checked above), so the length fits
                _wrap(
                    builder,
                    builder.module_builder.operator_add(
                        builder.field(builder.use("path_bytes"), "len"), builder.number(3)
                    ),
                    "type_u32",
                ),
            ),
        ),
        builder.return_(builder.call(builder.field(builder.use("stream"), "move"), builder.tuple())),
    )
    # buffer_span(buffer, at, length): the `length` bytes of the byte vec `buffer` from `at`, a `ptr(u8)`; a range past
    # its end traps
    function(
        "buffer_span",
        ["buffer", "at", "length"],
        ["buffer_ref", "type_usize", "type_usize"],
        "type_pointer_u8",
        builder.let(
            "count",
            builder.module_builder.as_(
                builder.field(builder.use("buffer"), "len"), _lowered_use(builder, "type_usize")
            ),
        ),
        builder.if_only(
            builder.module_builder.operator_gt(builder.use("at"), builder.use("count")), _TARGET.trap(builder, _DEPTH)
        ),
        builder.if_only(
            builder.module_builder.operator_gt(
                builder.use("length"), builder.module_builder.operator_sub(builder.use("count"), builder.use("at"))
            ),
            _TARGET.trap(builder, _DEPTH),
        ),
        builder.return_(
            builder.module_builder.operator_add(
                _cast(
                    builder,
                    builder.module_builder.field(builder.use("buffer"), _lowered_use(builder, "vec_data_key")),
                    "type_pointer_u8",
                ),
                builder.use("at"),
            )
        ),
    )

    def span(buffer, at, length):
        return builder.call(
            _lowered_use(builder, "buffer_span"),
            builder.tuple(builder.use(buffer), builder.use(at), builder.use(length)),
        )

    function(
        "read",
        ["stream", "buffer", "at", "length"],
        ["socket_ref", "buffer_ref", "type_usize", "type_usize"],
        "type_usize",
        builder.let("destination", span("buffer", "at", "length")),
        builder.let("received", _usize(builder, 0)),
        _retrying(
            builder,
            "reading",
            _raw_call(
                builder,
                "read",
                builder.use("stream"),
                _cast(builder, builder.use("destination"), "type_pointer_void"),
                builder.use("length"),
            ),
            "count",
            builder.module_builder.set(builder.use("received"), _count(builder, builder.use("count"))),
            builder.module_builder.return_label("reading"),
        ),
        builder.return_(builder.use("received")),
    )
    function(
        "read_exact",
        ["stream", "buffer", "at", "length"],
        ["socket_ref", "buffer_ref", "type_usize", "type_usize"],
        "type_void",
        builder.let("destination", span("buffer", "at", "length")),
        builder.let("done", _usize(builder, 0)),
        _loop(
            builder,
            "all",
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("done"), builder.use("length")),
                builder.module_builder.return_label("all"),
            ),
            _retrying(
                builder,
                "reading",
                _raw_call(
                    builder,
                    "read",
                    builder.use("stream"),
                    _cast(
                        builder,
                        builder.module_builder.operator_add(builder.use("destination"), builder.use("done")),
                        "type_pointer_void",
                    ),
                    builder.module_builder.operator_sub(builder.use("length"), builder.use("done")),
                ),
                "count",
                builder.if_only(
                    builder.equal(builder.use("count"), builder.number(0)), _throw(builder, _i32(builder, 0))
                ),
                builder.module_builder.set(
                    builder.use("done"),
                    builder.module_builder.operator_add(builder.use("done"), _count(builder, builder.use("count"))),
                ),
                builder.module_builder.return_label("reading"),
            ),
        ),
    )
    function(
        "write_all",
        ["stream", "data"],
        ["socket_ref", "bytes"],
        "type_void",
        builder.let("data_bytes", builder.use("data")),
        builder.let("done", _usize(builder, 0)),
        _loop(
            builder,
            "all",
            builder.if_only(
                builder.module_builder.operator_ge(
                    builder.use("done"), builder.field(builder.use("data_bytes"), "len")
                ),
                builder.module_builder.return_label("all"),
            ),
            _retrying(
                builder,
                "writing",
                _raw_call(
                    builder,
                    "write",
                    builder.use("stream"),
                    _cast(
                        builder,
                        builder.module_builder.operator_add(
                            builder.field(builder.use("data_bytes"), "data"), builder.use("done")
                        ),
                        "type_pointer_void",
                    ),
                    builder.module_builder.operator_sub(
                        builder.field(builder.use("data_bytes"), "len"), builder.use("done")
                    ),
                ),
                "count",
                builder.module_builder.set(
                    builder.use("done"),
                    builder.module_builder.operator_add(builder.use("done"), _count(builder, builder.use("count"))),
                ),
                builder.module_builder.return_label("writing"),
            ),
        ),
    )
    function(
        "shutdown_write",
        ["stream"],
        ["socket_ref"],
        "type_void",
        _checked(builder, _raw_call(builder, "shutdown", builder.use("stream"), _raw_constant(builder, "shut_wr"))),
    )
    function(
        "pair",
        [],
        [],
        "socket_pair",
        *scratch.block(builder, "descriptors", 8),
        _checked(
            builder,
            _raw_call(
                builder,
                "socketpair",
                _raw_constant(builder, "af_unix"),
                builder.module_builder.operator_or(
                    _raw_constant(builder, "sock_stream"), _raw_constant(builder, "sock_cloexec")
                ),
                _i32(builder, 0),
                builder.use("descriptors_p"),
            ),
        ),
        builder.let(
            "socket_a",
            builder.module_builder.as_(at("descriptors_p", 0, "type_pointer_i32"), _lowered_use(builder, "own_socket")),
        ),
        builder.let(
            "socket_b",
            builder.module_builder.as_(at("descriptors_p", 4, "type_pointer_i32"), _lowered_use(builder, "own_socket")),
        ),
        builder.return_(
            builder.call(
                _lowered_use(builder, "socket_pair_make"),
                builder.record(
                    entry("a", builder.call(builder.field(builder.use("socket_a"), "move"), builder.tuple())),
                    entry("b", builder.call(builder.field(builder.use("socket_b"), "move"), builder.tuple())),
                ),
            )
        ),
    )
    return functions


def module(builder):
    statements = []
    llvm = scratch.prelude(builder, statements, "raw", socket_raw.FILE, BLOCK_BYTES)
    # the reads' destination: a borrowed byte vec, its storage reached through the sys-only key the prelude binds
    statements.append(builder.let("buffer_ref", builder.field(builder.use("scratch_vec"), "ref")))
    statements.append(builder.let("type_u16", llvm("u16")))
    for name, pointee in [
        ("type_pointer_pointer_void", "type_pointer_void"),
        ("type_pointer_i32", "type_i32"),
        ("type_pointer_u32", "type_u32"),
        ("type_pointer_u16", "type_u16"),
    ]:
        statements.append(builder.let(name, builder.call(llvm("pointer"), builder.use(pointee))))
    for name, type_ in [("null_pointer_void", "type_pointer_void"), ("null_pointer_u8", "type_pointer_u8")]:
        statements.append(
            builder.let(
                name,
                builder.call(
                    llvm("reference_function"),
                    builder.record(entry("ref", builder.string("null")), entry("type", builder.use(type_))),
                ),
            )
        )
    scratch.owned(builder, statements, "socket", "type_i32", lambda: _raw_call(builder, "close", builder.use("self")))
    statements.append(builder.let("record", builder.import_local("record", "record-llvm.atz")))
    statements.append(
        builder.let(
            "socket_pair_record",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    entry(
                        "fields", builder.record(entry("a", builder.use("socket")), entry("b", builder.use("socket")))
                    )
                ),
            ),
        )
    )
    for name, part in [("socket_pair", "type"), ("socket_pair_ref", "ref"), ("socket_pair_make", "new")]:
        statements.append(builder.let(name, builder.field(builder.use("socket_pair_record"), part)))
    for name, params, types, result_type, function_body in _functions(builder):
        function_type = builder.call(
            llvm("function_throws"),
            builder.record(
                entry("parameters", builder.tuple(*[builder.use(type_name) for type_name in types])),
                entry("return_type", builder.use(result_type)),
                entry("throws", builder.use("type_i32")),
            ),
        )
        statements.append(builder.let(name + "_function_type", function_type))
        library_function_dependency(
            builder, statements, "lib", name, params, builder.use(name + "_function_type"), function_body
        )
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
    fields = [entry(member, builder.use(member)) for member in members] + [
        entry(constant, builder.field(builder.use("raw"), constant)) for constant in ["eintr", "enametoolong"]
    ]
    statements.append(builder.return_(builder.record(*fields)))
    return statements
