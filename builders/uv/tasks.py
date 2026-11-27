"""What an llvm app on executor_uv.atz builds the same way: the imports, coroutines with their checked spawns (onto an
explicit loop handle, which every coroutine takes as its first parameter `loop` by convention), the awaits, buffers of
constant text and stdout writes (`Io`); and what a server over http.atz builds the same way
(`Http`): texts as byte vecs built by vec operations (no formatting into scratch memory), the responses, the
refusals of a head the library refuses and their statuses, the environment's numbers and the SIGPIPE disposition."""

from ..source_builder import entry
from ..target_builder import convert

# the handler address that ignores a signal (SIG_IGN)
SIG_IGN = 1
# the statuses a server answers a head the library refuses with (`Http.error_arm`), and their reasons
REFUSALS = {
    400: "Bad Request",
    431: "Request Header Fields Too Large",
    501: "Not Implemented",
    505: "HTTP Version Not Supported",
}


def bind_libraries(builder, kit, top):
    """libc as `libc` and glibc's own part as `libc_linux` (signals, pipes), libuv as `uv`, the executor as `executor`,
    the byte slice's constructing type as `byte_slice_of` (after `Kit.bind` and the module `llvm_module`)."""
    top.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("libc_linux", builder.import_local("libc_linux", "libc_linux.atz")))
    top.append(builder.let("uv", builder.import_local("uv", "libuv_1_52.atz")))
    top.append(builder.let("executor", builder.import_local("executor", "executor_uv.atz")))
    bind_text(builder, top)


def bind_text(builder, top):
    """The byte slice's constructing type as `byte_slice_of`, which `Io.text_buffer` reads (after `Kit.bind`)."""
    top.append(builder.let("slice_module", builder.import_local("slice", "slice_llvm.atz")))
    top.append(
        builder.let(
            "byte_slice_of",
            builder.field(
                builder.call(builder.field(builder.use("slice_module"), "type"), builder.use("type_u8")), "of"
            ),
        )
    )


def coroutine(builder, kit, top, name, parameters, function_type, body, spawned=True, local=False):
    """The coroutine `name` (module `llvm_module`) over its parameter names, its type binding `function_type` and its
    body; when `spawned`, its checked spawn as `<name>_spawn` (`executor.task`, any loop of the group: the parameters
    must be `send`; with `local`, `executor.task_local`: the calling thread's own loop, the parameters `detach` alone)
    and its frame pointer type as `<name>_frame_pointer_type`."""
    top.append(
        builder.let(
            name,
            builder.call(
                kit.llvm("coroutine_function"),
                builder.record(
                    entry("module", builder.use("llvm_module")),
                    entry("name", builder.string(name)),
                    entry(
                        "parameters", builder.tuple(*[builder.string(parameter_name) for parameter_name in parameters])
                    ),
                    entry("type", builder.use(function_type)),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    if spawned:
        top.append(
            builder.let(
                name + "_spawn",
                builder.call(
                    builder.field(builder.use("executor"), "task_local" if local else "task"), builder.use(name)
                ),
            )
        )
        top.append(
            builder.let(
                name + "_frame_pointer_type",
                builder.call(kit.llvm("pointer"), builder.field(builder.use(name), "frame_type")),
            )
        )


def failure_count(builder, kit, top):
    """Binds the zeroed i32 global `fails` and the function `count(passed)` (an i1) adding one to `fails` when `passed`
    is false; returns the function emitting the address-read `fails` (an i32)."""
    kit.global_zeroed(top, "fails", "type_i32")

    def fails():
        return kit.at(kit.global_pointer("fails"))

    kit.dependency(
        top,
        "count",
        ["passed"],
        ["type_bool"],
        "type_void",
        kit.if_(builder.not_(builder.use("passed")), kit.set(fails(), kit.add(fails(), builder.number(1)))),
        kit.return_(),
    )
    return fails


def failure_check(builder, kit, top, io, text):
    """Binds the coroutine `check(loop, passed)` (`awaited_coroutine`, after `failure_count`): when `passed` (an i1) is
    false, `count` it and print the text dependency `text`; returns the function emitting a check of a condition."""
    return awaited_coroutine(
        builder,
        kit,
        top,
        io,
        "check",
        ["passed"],
        ["type_bool"],
        kit.if_(builder.not_(builder.use("passed")), kit.call("count", kit.boolean(False)), io.print_(text)),
    )


def awaited_coroutine(builder, kit, top, io, name, parameters, parameter_types, body, result="type_void", throws=None):
    """Binds the coroutine `name(loop, *parameters)` (`<name>_function_type` over the loop type `type_loop` and the
    type bindings `parameter_types`, yielding the type binding `result`, throwing the type binding `throws` when
    given) with `body`; returns the function emitting its `call` (awaited in place, the frame the caller's; its
    result) in a coroutine body over `io`'s loop handle, on a clone of the handle and the arguments."""
    if throws is None:
        function_type = kit.function_type(["type_loop", *parameter_types], result)
    else:
        function_type = builder.call(
            kit.llvm("function_throws"),
            builder.record(
                entry(
                    "parameters",
                    builder.tuple(*[builder.use(type_name) for type_name in ["type_loop", *parameter_types]]),
                ),
                entry("return_type", builder.use(result)),
                entry("throws", builder.use(throws)),
            ),
        )
    top.append(builder.let(name + "_function_type", function_type))
    coroutine(builder, kit, top, name, ["loop", *parameters], name + "_function_type", body, spawned=False)

    def awaited(*arguments):
        return builder.call(
            kit.lower_field(name, "call"),
            builder.tuple(io.executor_call("loop_clone", io.loop_handle()), *arguments),
        )

    return awaited


def spawn(builder, kit, name, loop, *arguments):
    """Spawns the coroutine `name` onto the loop handle `loop` (an expression: a binding of an `executor.loop`,
    borrowed) with `arguments`: its frame made in the caller's function (`new`, a place), its address
    (`<name>_frame_pointer_type`) given to the task, which copies the bytes into its heap block."""
    frame = builder.call(
        kit.lower_field(name, "new"), builder.tuple(*arguments) if len(arguments) != 1 else arguments[0]
    )
    return kit.call(
        name + "_spawn",
        loop,
        convert(builder, kit.lower_field("llvm", "address_of"), frame, kit.lower_use(name + "_frame_pointer_type")),
    )


def main_body(builder, kit, *statements):
    """The body of an app's `main` on the executor: `statements` in a block labeled `main` (left by `return_to("main",
    status)`, an i32), whose values are dropped when it ends (the group among them: dropping it tears the executor
    down, what libuv holds released, which the heap check counts); then the status returned."""
    return builder.sequence(
        builder.let("main_status", builder.module_builder.labeled("main", builder.sequence(*statements))),
        builder.return_(builder.use("main_status")),
    )


class Io:
    """Executor calls and awaits in coroutine bodies, whose loop handle is the binding `loop` (a coroutine's first
    parameter by convention: the operations that take the loop get it)."""

    def __init__(self, builder, kit, loop="loop"):
        self.builder = builder
        self.kit = kit
        self.loop = loop

    def executor_call(self, name, *arguments):
        return self.kit.library_call("executor", name, *arguments)

    def loop_handle(self):
        """The body's loop handle."""
        return self.builder.use(self.loop)

    def _await(self, ready, take, pending):
        builder = self.builder
        kit = self.kit
        return builder.call(
            builder.call(
                kit.lower_field("llvm", "await_function"), builder.record(entry("resume", ready), entry("result", take))
            ),
            pending,
        )

    def await_operation(self, operation):
        """Awaits an owned operation (an `executor.operation`: `sleep`, `write`, ...; a temporary, or a binding's
        `.move()`): its i64 result."""
        kit = self.kit
        return self._await(
            kit.lower_field("executor", "operation_ready"), kit.lower_field("executor", "operation_take"), operation
        )

    def await_pending(self, name, pending):
        """Awaits the pending value an executor constructor `name` made (`read`, `read_within`, `accept`,
        `event_wait`, `fs_read`, `fs_realpath`, `tcp_connect`, `pipe_connect`; a temporary, or a binding's
        `.move()`): its i64 result."""
        kit = self.kit
        return self._await(
            kit.lower_field("executor", name + "_ready"), kit.lower_field("executor", name + "_take"), pending
        )

    def span(self, pointer, length):
        """The `length` (usize) bytes at `pointer` (a `pointer(u8)`) as a byte slice (`executor.span`; the module binds
        `byte_slice_of`, `bind_text`)."""
        builder = self.builder
        return builder.module_builder.as_(builder.tuple(pointer, length), self.kit.lower_use("byte_slice_of"))

    def append(self, buffer, pointer, length):
        """Statement: the `length` bytes at `pointer` pushed onto the byte vec `buffer`."""
        return self.kit.call_method(buffer, "extend", self.span(pointer, length))

    def bytes_of(self, pointer, length):
        """A new owned byte vec (an `executor.buffer`: the byte vec text is) of the `length` (usize) bytes at `pointer`
        (a `pointer(u8)`)."""
        builder = self.builder
        kit = self.kit
        return builder.module_builder.labeled(
            "__text_buffer",
            builder.sequence(
                builder.let("__text_buffer_bytes", self.executor_call("buffer_new", kit.number(0, "type_usize"))),
                self.append(builder.use("__text_buffer_bytes"), pointer, length),
                builder.module_builder.return_to(
                    "__text_buffer",
                    builder.call(builder.field(builder.use("__text_buffer_bytes"), "move"), builder.tuple()),
                ),
            ),
        )

    def text_buffer(self, text):
        """A new owned byte vec holding the bytes of the text dependency `text` (no NUL)."""
        kit = self.kit
        return self.bytes_of(kit.c_string(text), kit.c_string_length(text))

    def count(self, outcome):
        """The outcome (an i64) of a read or write that completed as a byte count, as a `usize` length
        (`executor.count`: a negative outcome traps, so check for errors first)."""
        return self.executor_call("count", outcome)

    def event_wait(self, event):
        """Waits for `event` (an `executor.event`) to be set: 0, or `uv.e_busy` while another wait on it is pending."""
        return self.await_pending("event_wait", self.executor_call("event_wait", self.loop_handle(), event))

    def open(self, path, flags, mode):
        """Opens `path` (a text: a byte vec, borrowed; one holding a NUL byte is `error` `uv.e_inval`): an
        `executor.opened` union, `file` the owned file or `error` the status."""
        kit = self.kit
        return self._await(
            kit.lower_field("executor", "fs_open_ready"),
            kit.lower_field("executor", "fs_open_take"),
            self.executor_call("fs_open", self.loop_handle(), path, flags, mode),
        )

    def resolve(self, host, port, milliseconds):
        """Resolves `host` (a text: a byte vec, borrowed, a name or address; one holding a NUL byte is `error`
        `uv.e_inval`) and `port` (a u16) within `milliseconds` milliseconds: an `executor.resolved` union, `addresses`
        the owned address list or `error` the status (`uv.e_timedout` past the deadline)."""
        kit = self.kit
        return self._await(
            kit.lower_field("executor", "resolve_ready"),
            kit.lower_field("executor", "resolve_take"),
            self.executor_call("resolve", self.loop_handle(), host, port, milliseconds),
        )

    def tcp_connect(self, stream, addresses, i, milliseconds):
        """Connects the fresh TCP `stream` to address `i` of `addresses` (an `executor.addresses`) within `milliseconds`
        milliseconds: 0, `uv.e_timedout` or an error."""
        return self.await_pending("tcp_connect", self.executor_call("tcp_connect", stream, addresses, i, milliseconds))

    def pipe_connect(self, stream, path):
        """Connects the fresh pipe `stream` to the Unix domain socket file at `path` (a text: a byte vec, borrowed; a
        NUL byte in it `uv.e_inval`): 0 or an error."""
        return self.await_pending("pipe_connect", self.executor_call("pipe_connect", stream, path))

    def read(self, stream, buffer, at, length):
        """Reads up to `length` bytes from `stream` into `buffer` (an `executor.buffer`) at `at` (both usize): the byte
        count, `uv.e_eof` or an error."""
        return self.await_pending("read", self.executor_call("read", stream, buffer, at, length))

    def read_within(self, stream, buffer, at, length, milliseconds):
        """`read`, or `uv.e_timedout` after `milliseconds` milliseconds."""
        return self.await_pending(
            "read_within", self.executor_call("read_within", stream, buffer, at, length, milliseconds)
        )

    def accept(self, listener, client):
        """Accepts a connection of `listener` into `client` (a fresh stream): 0 or an error."""
        return self.await_pending("accept", self.executor_call("accept", listener, client))

    def file_status(self, file):
        return self.await_operation(self.executor_call("fs_fstat", file))

    def file_write(self, file, buffer, at, length, offset):
        """Writes `length` bytes of `buffer` (an `executor.buffer`) from `at` to `file` at `offset` (awaited)."""
        return self.await_operation(self.executor_call("fs_write", file, buffer, at, length, offset))

    def file_read(self, file, buffer, at, length, offset):
        return self.await_pending("fs_read", self.executor_call("fs_read", file, buffer, at, length, offset))

    def real_path(self, path, buffer):
        """The canonical form of `path` (a text: a byte vec, borrowed; a NUL byte in it `uv.e_inval`) into `buffer`
        (which must hold it with its NUL): its length or an error."""
        return self.await_pending("fs_realpath", self.executor_call("fs_realpath", self.loop_handle(), path, buffer))

    def stdout_write(self, buffer, at, length):
        """Writes `length` bytes of `buffer` (an `executor.buffer`) from `at` to stdout (awaited)."""
        return self.await_operation(self.executor_call("stdout_write", self.loop_handle(), buffer, at, length))

    def print_(self, text):
        """Writes the text dependency `text` to stdout (awaited)."""
        builder = self.builder
        kit = self.kit
        return builder.sequence(
            builder.let("__printed", self.text_buffer(text)),
            self.stdout_write(
                builder.use("__printed"),
                kit.number(0, "type_usize"),
                kit.number(kit.c_string_length(text), "type_usize"),
            ),
        )


class Http:
    """What a server app over http.atz builds the same way, in its coroutine bodies: the library's record is bound as
    `http_library` and its members under their own names (`LIB_NAMES` among them), the connection served is the local
    `connection` and the deadline of the current wait the local `deadline` (a u64), the loop over a connection's
    requests is labeled `requests`; `texts` registers the texts the responses need, `deps` the dependencies."""

    # the members of the library an app binds under the same names for this glue
    LIB_NAMES = [
        "connection",
        "error",
        "type_Response",
        "bytes",
        "bytes_ref",
        "bytes_mut",
        "bytes_new",
        "headers",
        "headers_new",
        "header",
        "text_u64",
        "too_large_what_head",
        "response_write",
        "body_write",
        "body_end",
    ]

    def __init__(self, builder, kit, io):
        self.builder = builder
        self.kit = kit
        self.io = io
        self.top = None
        self.header_lists = set()

    def texts(self, top, reasons):
        """Registers the response texts: `string_http11` and `string_reason_<status>` for each status of `reasons`
        (status to reason phrase; `REFUSALS` among them)."""
        self.kit.text(top, "string_http11", "HTTP/1.1")
        for status, reason in reasons.items():
            self.kit.text(top, "string_reason_%d" % status, reason)

    def dependencies(self, top):
        """The dependencies: `push_u64(destination, number)`, the decimal digits of `n` (a u64) pushed onto the byte vec
        `destination`; `bytes_of_text(data, length)`, a new owned byte vec of the `length` (usize) bytes at `data` (a
        `pointer(u8)`)."""
        builder = self.builder
        kit = self.kit
        use = builder.use
        self.top = top
        kit.dependency(
            top,
            "push_u64",
            ["destination", "number"],
            ["bytes_mut", "type_u64"],
            "type_void",
            builder.let("divisor", kit.number(1, "type_u64")),
            kit.loop(
                "widen",
                kit.if_(kit.less(kit.divide(use("number"), use("divisor")), builder.number(10)), kit.break_("widen")),
                kit.set(use("divisor"), kit.multiply(use("divisor"), builder.number(10))),
            ),
            kit.loop(
                "digits",
                self.push(
                    use("destination"),
                    kit.add(
                        kit.wrap(
                            kit.remainder(kit.divide(use("number"), use("divisor")), builder.number(10)), "type_u8"
                        ),
                        kit.number(ord("0"), "type_u8"),
                    ),
                ),
                kit.if_(kit.equal(use("divisor"), builder.number(1)), kit.break_("digits")),
                kit.set(use("divisor"), kit.divide(use("divisor"), builder.number(10))),
            ),
            kit.return_(),
        )
        kit.dependency(
            top,
            "bytes_of_text",
            ["data", "length"],
            ["type_pointer_u8", "type_usize"],
            "bytes",
            kit.return_(self.io.bytes_of(use("data"), use("length"))),
        )

    # --- the library's calls ---

    def library_call(self, name, *arguments):
        """A call of the library dependency `name`."""
        builder = self.builder
        return builder.call(
            self.kit.lower_use(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def awaited(self, name, *arguments):
        """The library coroutine `name` awaited in place: its `call` (a borrow passed is lent for the await)."""
        builder = self.builder
        return builder.call(
            self.kit.lower_field(name, "call"), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    # --- byte vecs ---

    def byte_length(self, bytes_):
        """The length (usize) of the byte vec `bytes_`."""
        return self.kit.number(self.builder.field(bytes_, "len"), "type_usize")

    def byte_at(self, bytes_, i):
        """Byte `i` of the byte vec `bytes_`, in place (bounds-checked)."""
        return self.builder.call(self.builder.field(bytes_, "at"), i)

    def push(self, bytes_, byte):
        return self.kit.call_method(bytes_, "push", byte)

    def push_text(self, bytes_, name):
        """Statement: the text dependency `name`'s bytes (no NUL) pushed onto the byte vec `bytes_`."""
        kit = self.kit
        return self.io.append(bytes_, kit.c_string(name), kit.number(kit.c_string_length(name), "type_usize"))

    def push_u64(self, bytes_, number):
        """Statement: the decimal digits of `number` (a u64) pushed onto the byte vec `bytes_`."""
        return self.kit.call("push_u64", bytes_, number)

    def text(self, name):
        """A new owned byte vec of the text dependency `name` (no NUL): a `bytes_of_text` call."""
        kit = self.kit
        return kit.call("bytes_of_text", kit.c_string(name), kit.c_string_length(name))

    def decimal(self, number):
        """A new owned byte vec of the decimal digits of `number` (a u64)."""
        builder = self.builder
        return builder.module_builder.labeled(
            "__decimal",
            builder.sequence(
                builder.let("__decimal_bytes", self.library_call("bytes_new", builder.tuple())),
                self.push_u64(builder.use("__decimal_bytes"), number),
                builder.module_builder.return_to(
                    "__decimal", builder.call_method_no_argument(builder.use("__decimal_bytes"), "move")
                ),
            ),
        )

    def copy(self, bytes_):
        """A new owned byte vec holding the bytes of `bytes_`."""
        builder = self.builder
        return builder.module_builder.labeled(
            "__copy",
            builder.sequence(
                builder.let("__copy_bytes", self.library_call("bytes_new", builder.tuple())),
                self.kit.call_method(builder.use("__copy_bytes"), "extend", self.kit.call_method(bytes_, "slice")),
                builder.module_builder.return_to(
                    "__copy", builder.call_method_no_argument(builder.use("__copy_bytes"), "move")
                ),
            ),
        )

    def texts_let(self, *names):
        """Statements: each text dependency `string_<name>` of `names` as an owned byte vec `bytes_<name>` (what the
        library's calls borrow)."""
        return [self.builder.let("bytes_" + name, self.text("string_" + name)) for name in names]

    def text_bytes(self, name):
        return self.builder.use("bytes_" + name)

    def print_(self, bytes_name):
        """Statement: the byte vec `bytes_name` (a binding's name) written whole to stdout (awaited)."""
        builder = self.builder
        return self.io.stdout_write(
            builder.use(bytes_name), self.kit.number(0, "type_usize"), self.byte_length(builder.use(bytes_name))
        )

    # --- responses ---

    def push_header(self, header_list, name, value):
        """Statement: the header `name` (a text dependency) saying `value` (an owned byte vec expression) pushed onto
        the header list `header_list`."""
        return self.kit.call_method(header_list, "push", self.library_call("header", self.text(name), value))

    def headers(self, *pairs):
        """A new owned header list of the (name text, value text) `pairs`: none is `headers_new`, else a call of the
        dependency `headers_<name>_<value>...` (the texts' names without `string_`) building it, defined (into the
        `dependencies` list) at its first use."""
        builder = self.builder
        if not pairs:
            return self.library_call("headers_new", builder.tuple())
        name = "headers_" + "_".join(text.removeprefix("string_") for pair in pairs for text in pair)
        if name not in self.header_lists:
            self.header_lists.add(name)
            self.kit.dependency(
                self.top,
                name,
                [],
                [],
                "headers",
                builder.let("header_list", self.library_call("headers_new", builder.tuple())),
                *[self.push_header(builder.use("header_list"), key, self.text(value)) for key, value in pairs],
                self.kit.return_(builder.call_method_no_argument(builder.use("header_list"), "move")),
            )
        return self.kit.call(name, builder.tuple())

    def response(self, status, header_list):
        """The response `status` (its reason the text `string_reason_<status>`, `texts`) with the owned header list
        expression `header_list`."""
        builder = self.builder
        return builder.module_builder.as_(
            builder.record(
                entry("version", self.text("string_http11")),
                entry("status", self.kit.number(status, "type_u16")),
                entry("reason", self.text("string_reason_%d" % status)),
                entry("headers", header_list),
            ),
            self.kit.lower_use("type_Response"),
        )

    def send(self, status, header_list, head_only):
        """Statements: the response `status` with the owned header list expression `header_list` written to
        `connection`."""
        builder = self.builder
        return [
            builder.let("__response", self.response(status, header_list)),
            self.awaited(
                "response_write",
                builder.use("connection"),
                builder.use("__response"),
                head_only,
                builder.use("deadline"),
            ),
        ]

    def refused(self, *statements):
        """Statements: a head the library refused answered by `statements` (the response and its body, with `Connection:
        close`), the body ended, and the connection done (left `requests`); the answer's own failure (the write's)
        ends the connection anyway."""
        builder = self.builder
        kit = self.kit
        return [
            builder.module_builder.try_catch_finally(
                builder.sequence(
                    *statements, self.awaited("body_end", builder.use("connection"), builder.use("deadline"))
                ),
                ("__refusal_error", kit.lower_use("error"), builder.sequence()),
                None,
            ),
            kit.break_("requests"),
        ]

    def error_arm(self, answer):
        """The handler of a request's error `request_error` (the library's `error`): a head the peer sent that the
        library refuses is answered (`answer(status)`, a statement over `refused`) 505 for a well-formed version other
        than 1.x (`malformed {version}`), 400 for anything else malformed, 501 for a transfer coding it does not decode
        (`unsupported`), 431 for a head over the buffer (`too_large {head}`) and 400 for a chunk line or trailers
        over it; any other error (the peer gone, the deadline) ends the connection unanswered."""
        builder = self.builder
        kit = self.kit
        use = builder.use
        return builder.match_of(
            use("request_error"),
            "__payload",
            kit.break_("requests"),
            entry(
                "malformed",
                builder.match_of(
                    builder.field(use("__payload"), "reason"), "__reason", answer(400), entry("version", answer(505))
                ),
            ),
            entry("unsupported", answer(501)),
            entry(
                "too_large",
                builder.if_else(
                    kit.equal(
                        builder.field(use("__payload"), "what"),
                        builder.call(kit.lower_use("too_large_what_head"), builder.tuple()),
                    ),
                    answer(431),
                    answer(400),
                ),
            ),
        )

    # --- main ---

    def sigpipe_ignored(self):
        """Statement: SIGPIPE ignored (glibc's `signal`, the handler address `SIG_IGN`): a write to a peer gone is a
        failed write, not the end of the process."""
        kit = self.kit
        return kit.library_call(
            "libc_linux",
            "signal",
            kit.lower_field("uv", "sig_pipe"),
            convert(
                self.builder,
                kit.lower_field("llvm", "integer_to_pointer"),
                kit.number(SIG_IGN, "type_i64"),
                kit.lower_use("type_pointer_void"),
            ),
        )

    def environment_u64(self, name, default, low, high, message):
        """Statements (in `main`, labeled `main`): `name` bound (a u64) to the number the environment variable named
        by the text `string_<name>_environment` holds, `default` without it; a value that is not a decimal number from
        `low` to `high` prints the text `message` and leaves `main` with 1."""
        builder = self.builder
        kit = self.kit
        use = builder.use
        string_name = name + "_string"
        return [
            builder.let(
                string_name, kit.library_call("libc", "getenv", kit.c_string("string_" + name + "_environment"))
            ),
            builder.let(name, kit.number(default, "type_u64")),
            kit.if_(
                builder.not_(kit.is_null(use(string_name))),
                builder.let(
                    name + "_bytes",
                    self.io.bytes_of(use(string_name), kit.library_call("libc", "strlen", use(string_name))),
                ),
                builder.let(
                    name + "_valid",
                    builder.match_of(
                        self.library_call("text_u64", use(name + "_bytes")),
                        "__number",
                        None,
                        # (a block yields through `return_to`: a sequence alone yields nothing)
                        entry(
                            "some",
                            builder.module_builder.labeled(
                                "__within_range",
                                builder.sequence(
                                    kit.set(use(name), use("__number")),
                                    builder.module_builder.return_to(
                                        "__within_range",
                                        kit.and_(
                                            kit.greater_equal(use("__number"), builder.number(low)),
                                            kit.less_equal(use("__number"), builder.number(high)),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        entry("none", kit.boolean(False)),
                    ),
                ),
                kit.if_(
                    builder.not_(use(name + "_valid")),
                    # (printf is variadic: its arguments are always a tuple)
                    builder.call(kit.lower_field("libc", "printf"), builder.tuple(kit.c_string(message))),
                    builder.module_builder.return_to("main", kit.number(1, "type_i32")),
                ),
            ),
        ]
