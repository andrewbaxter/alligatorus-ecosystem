"""http_protocol.atz: the HTTP/1.1 message framing (RFC 9112) that is structured text, as an inarybay.atz schema over a
themodel.atz model, generated for the llvm target (inarybay_llvm.atz): the constant function `setup(())` builds the
model, the schema, the graph (themodel_llvm) and the codec (inarybay_llvm) in its body and yields them as constants,
`{graph, codec, types, handles, lists}` (`types` the llvm type of each model type by name, `handles` each model
type's handle by name, `lists` the vector information `headers` of `list(Header)`). Bodies are not here: a message body
is bytes framed by what the head says (http.atz streams it); the chunk framing's size line is.

Scopes (each reads and writes; strings are byte vecs, as themodel_llvm has them):
- `request`: `Request{method, target, version, headers: list(Header)}`: the request line (three fields separated
  by one space, ended by CRLF) and the header lines up to and including the empty line that ends them, presented as
  the headers alone;
- `response`: `Response{version, status, reason, headers}`: the status line (the version, one space, the status's
  three digits as a u16 (100..999), then the reason after one space, or nothing: a status line without the space
  before an empty reason is read too; written with the space whatever the reason), then the header lines;
- `trailers`: `Trailers{headers}`: header lines alone (what follows a chunked body's last chunk);
- `chunk`: `ChunkHead{size: u64}`: a chunk's size line, hexadecimal digits (an extension after `;`, whitespace allowed
  before the `;`, is dropped when read, never written) ended by CRLF.
On the wire a header line is `HeaderLine`, a union on its first byte: `End` (CR, then the LF: the empty line, its
payload the empty `EndOfHeaders`) or `Field` (`Header{name, value}`: the first byte put back onto the name, which runs
to the `:`, then the value to the CRLF with its surrounding spaces and tabs dropped, written after one space); the
lines end with the one `End`. The heads hold the headers alone (inarybay_network.header_lines' presented form: the
node functions `http_headers_read`, moving each line's header out of the lines, which are its own, and dropping the
end line, and `http_headers_write`, the lines of the headers lent to it, copied, then the end line), so a head never
holds the terminator and an application never writes one. Those two functions make the model's values (the header
and line vecs, `Header` records, `HeaderLine` union values) through the constructors their argument record holds
(inarybay_llvm's `types`, `constructors`, `lists`): the model and its graph live in the setup body, which a node
function's staged body cannot lower from.

Reading and writing refuse what RFC 9112 does not allow (the node functions' failures are the codec's `custom`
error): a method or a header name that is not a token (RFC 9110 5.6.2: no whitespace, `:`, CR, LF or other
delimiters, not empty), a request target holding anything but visible ASCII (or empty), a version other than
`HTTP/1.<digit>` (case-sensitive), a status not three digits or below 100 (100..999 both ways), a reason not after
a space, a reason or a header value holding a
control byte other than a tab (CR, LF and NUL among them: header injection; obs-text, bytes from 0x80, is allowed as
RFC 9112 allows it), a chunk size with no digits, more than 16, or anything but whitespace and an extension after
them. The functions making text make it with the codec's byte vec constructor (inarybay_llvm's argument record).
"""

from ..core import values
from ..source_builder import entry
from ..llvm.kit import equal_any
from ..model import inarybay, inarybay_llvm, themodel, themodel_llvm
from ..model.inarybay_formats import unsigned_integer
from ..model.inarybay_network import header_lines
from ..model.gen import constant_function_implementation
from ..model.inarybay_llvm_check import error_lets
from ..model.inarybay_llvm_functions import DERIVE, READ, WRITE, LlvmFunctions
from ..model.inarybay_mirror import Mirror
from ..target_builder import body, const_eval_in, loc, ok_code_value, return_method, unwrap_code_value_method, xx

FILE = "http_protocol.atz"
QUALIFIER = "http_proto"
NAME = "http"

CRLF = b"\r\n"
SP = b" "
COLON = b":"
# the token bytes besides letters and digits (RFC 9110 5.6.2 tchar)
TCHAR_MARKS = b"!#$%&'*+-.^_`|~"
VERSION_PREFIX = b"HTTP/1."
MAX_HEX_DIGITS = 16
STATUS_DIGITS = 3
# the statuses there are (RFC 9110 15: three digits, the first 1 to 5 defined, the rest allowed)
STATUS_MIN, STATUS_MAX = 100, 999

# the model types http.atz reaches (`types` holds every one, the wire's `HeaderLine` and `EndOfHeaders` too)
MODEL_TYPES = ["Request", "Response", "Trailers", "ChunkHead", "Header"]


def _checked_string(mirror, scope, identifier, delimiter, function):
    """The bytes up to `delimiter` as a string the node functions `<fn>_read`/`<fn>_write` check."""
    bytes_ = scope.serial().delimited_bytes(f"{identifier}_bytes", delimiter)
    node = scope.custom(identifier, "String", function + "_read", function + "_write")
    mirror.connect(bytes_.output(), node.input("raw"))
    return node.output()


def _struct_object(mirror, scope, identifier, type_name, fields):
    object_ = scope.object(identifier, type_name)
    scope.rust_root(object_.output())
    for name, port in fields:
        mirror.connect(port, object_.field(name))


def _status(mirror, scope):
    """The status: its three digits (each a byte) as one u16 the node functions `status_read`/`status_write`
    check."""
    node = scope.custom("status", "u16", "status_read", "status_write")
    for i in range(STATUS_DIGITS):
        mirror.connect(unsigned_integer(mirror, scope, f"status_digit_{i}", 1), node.input(f"digit_{i}"))
    return node.output()


def schema(mirror):
    scope = mirror.scope("request", "request")
    _struct_object(
        mirror,
        scope,
        "request_object",
        "Request",
        [
            ("method", _checked_string(mirror, scope, "method", SP, "method")),
            ("target", _checked_string(mirror, scope, "target", SP, "target")),
            ("version", _checked_string(mirror, scope, "request_version", CRLF, "version")),
            ("headers", header_lines(mirror, scope, "request_headers")),
        ],
    )
    scope = mirror.scope("response", "response")
    _struct_object(
        mirror,
        scope,
        "response_object",
        "Response",
        [
            ("version", _checked_string(mirror, scope, "response_version", SP, "version")),
            ("status", _status(mirror, scope)),
            ("reason", _checked_string(mirror, scope, "reason", CRLF, "reason")),
            ("headers", header_lines(mirror, scope, "response_headers")),
        ],
    )
    scope = mirror.scope("trailers", "trailers")
    _struct_object(
        mirror, scope, "trailers_object", "Trailers", [("headers", header_lines(mirror, scope, "trailer_headers"))]
    )
    scope = mirror.scope("chunk", "chunk")
    line = scope.serial().delimited_bytes("chunk_size_line", CRLF)
    size = scope.custom("chunk_size", "u64", "chunk_size_read", "chunk_size_write")
    mirror.connect(line.output(), size.input("line"))
    _struct_object(mirror, scope, "chunk_object", "ChunkHead", [("size", size.output())])


class NodeFunctions(LlvmFunctions):
    """The node functions' snippet helpers."""

    def i32(self, value):
        return self.number(value, "i32")

    def u8(self, value):
        return self.number(value, "u8")

    def usize(self, value):
        return self.number(value, "usize")

    def length(self, vec):
        """A vec's length, a plain usize (the place is read-only)."""
        return self.builder.module_builder.as_(self.builder.field(vec, "len"), self.primitive_type("usize"))

    def at(self, vec, i):
        return self.builder.call(self.builder.field(vec, "at"), i)

    def push(self, vec, value):
        return self.builder.call(self.builder.field(vec, "push"), value)

    def increment(self, name):
        builder = self.builder
        return builder.module_builder.set(
            builder.use(name), builder.module_builder.operator_add(builder.use(name), builder.number(1))
        )

    def for_range(self, label, variable, start, stop, *statements):
        """`variable` from `start` while below `stop`, `statements` each round."""
        builder = self.builder
        return builder.sequence(
            builder.let(variable, start),
            self.while_(
                label,
                builder.module_builder.operator_lt(builder.use(variable), stop),
                *statements,
                self.increment(variable),
            ),
        )

    def copy_range(self, output, source, label, start, stop):
        """The bytes `start` up to `stop` of the byte vec `source` pushed onto `output`."""
        builder = self.builder
        return self.for_range(
            label, "__" + label, start, stop, self.push(builder.use(output), self.at(source, builder.use("__" + label)))
        )

    def any_of(self, byte, characters):
        """Whether the byte `byte` is one of `characters`."""
        return equal_any(self.builder, byte, [self.u8(character) for character in characters], self.or_)

    def is_blank(self, byte):
        return self.any_of(byte, b" \t")

    def is_digit(self, byte):
        builder = self.builder
        return self.and_(
            builder.module_builder.operator_ge(byte, self.u8(ord("0"))),
            builder.module_builder.operator_le(byte, self.u8(ord("9"))),
        )

    def between(self, byte, low, high):
        """Whether the byte `byte` is from `low` to `high` (byte values)."""
        builder = self.builder
        return self.and_(
            builder.module_builder.operator_ge(byte, self.u8(low)),
            builder.module_builder.operator_le(byte, self.u8(high)),
        )

    def is_tchar(self, byte):
        """Whether the byte `byte` is a token byte (RFC 9110 5.6.2)."""
        return self.or_(
            self.or_(self.between(byte, ord("a"), ord("z")), self.between(byte, ord("A"), ord("Z"))),
            self.or_(self.is_digit(byte), self.any_of(byte, TCHAR_MARKS)),
        )

    def is_field_byte(self, byte):
        """Whether the byte `byte` may be in a header value or a reason (RFC 9112: a tab, a space, visible ASCII or
        obs-text): not a control byte (CR, LF and NUL among them) other than a tab."""
        builder = self.builder
        return self.or_(
            builder.equal(byte, self.u8(ord("\t"))),
            self.and_(
                builder.module_builder.operator_ge(byte, self.u8(0x20)),
                builder.not_(builder.equal(byte, self.u8(0x7F))),
            ),
        )

    def is_visible(self, byte):
        """Whether the byte `byte` is visible ASCII (what a request target holds)."""
        return self.between(byte, 0x21, 0x7E)

    def all_bytes(self, label, vec, start, test, detail):
        """Statement: each byte of `vec` from `start` passes `test(byte)`, else the codec's failure `detail`."""
        builder = self.builder
        i = "__" + label
        return self.for_range(
            label,
            i,
            start,
            self.length(vec),
            builder.if_only(builder.not_(test(self.at(vec, builder.use(i)))), self.throw(detail)),
        )

    def copied(self, label, source, start):
        """Statements, then the expression: a new byte vec of the bytes of `source` from `start`."""
        builder = self.builder
        output = "__output_" + label
        return [
            builder.let(output, self.new_bytes()),
            self.copy_range(output, source, label, start, self.length(source)),
            builder.call_method_no_argument(builder.use(output), "move"),
        ]

    def hex_value(self, byte, variable):
        """Statements: `variable` bound to the value of the hex digit `byte`, or -1."""
        builder = self.builder

        def between(low, high, base):
            return builder.if_only(
                self.and_(
                    builder.module_builder.operator_ge(byte, self.u8(ord(low))),
                    builder.module_builder.operator_le(byte, self.u8(ord(high))),
                ),
                builder.module_builder.set(
                    builder.use(variable),
                    builder.module_builder.operator_sub(self.wrap(byte, "i32"), self.i32(ord(low) - base)),
                ),
            )

        return [builder.let(variable, self.i32(-1)), between("0", "9", 0), between("a", "f", 10), between("A", "F", 10)]


def _checked_functions(node_functions, name, test, detail):
    """The node functions `<name>_read`/`<name>_write` of a string: its bytes each passing `test`, not empty; the
    string itself the field (reading, the raw bytes are the function's own: moved; writing, the value is lent:
    copied)."""
    builder = node_functions.builder
    inputs, value = node_functions.argument("inputs"), node_functions.argument("value")
    for suffix, kind, source, output in [
        ("_read", READ, inputs, lambda: [builder.call_method_no_argument(inputs, "move")]),
        ("_write", WRITE, value, lambda: node_functions.copied("__copy_" + name, value, node_functions.usize(0))),
    ]:
        node_functions.function(
            name + suffix,
            kind,
            node_functions.valued(
                "__result",
                builder.if_only(
                    builder.equal(node_functions.length(source), node_functions.usize(0)), node_functions.throw(detail)
                ),
                node_functions.all_bytes("__check_" + name, source, node_functions.usize(0), test, detail),
                *output(),
            ),
        )


def functions(builder):
    node_functions = NodeFunctions(builder, QUALIFIER)
    inputs, value, context = (
        node_functions.argument("inputs"),
        node_functions.argument("value"),
        node_functions.argument("context"),
    )
    bad_name = "header names are tokens"
    bad_value = "header values hold no control bytes but tabs"
    _checked_functions(node_functions, "method", node_functions.is_tchar, "a method is a token")
    _checked_functions(node_functions, "target", node_functions.is_visible, "a request target is visible ASCII")

    # a version: HTTP/1.<digit>, case-sensitive
    def version_ok(source):
        test = builder.equal(node_functions.length(source), node_functions.usize(len(VERSION_PREFIX) + 1))
        for i, character in enumerate(VERSION_PREFIX):
            test = node_functions.and_(
                test, builder.equal(node_functions.at(source, node_functions.usize(i)), node_functions.u8(character))
            )
        return node_functions.and_(
            test, node_functions.is_digit(node_functions.at(source, node_functions.usize(len(VERSION_PREFIX))))
        )

    for suffix, kind, source, output in [
        ("_read", READ, inputs, lambda: [builder.call_method_no_argument(inputs, "move")]),
        ("_write", WRITE, value, lambda: node_functions.copied("__copy_version", value, node_functions.usize(0))),
    ]:
        node_functions.function(
            "version" + suffix,
            kind,
            node_functions.valued(
                "__result",
                builder.if_only(builder.not_(version_ok(source)), node_functions.throw("a version is HTTP/1.<digit>")),
                *output(),
            ),
        )
    # a status: three digits, 100..999
    bad_status = "a status is three digits, 100 to 999"
    node_functions.function(
        "status_read",
        READ,
        node_functions.valued(
            "__result",
            builder.let("__status", node_functions.number(0, "u16")),
            *[
                builder.sequence(
                    builder.let(f"__sd{i}", builder.module_builder.field(inputs, builder.number(i))),
                    builder.if_only(
                        builder.not_(node_functions.is_digit(builder.use(f"__sd{i}"))), node_functions.throw(bad_status)
                    ),
                    builder.module_builder.set(
                        builder.use("__status"),
                        builder.module_builder.operator_add(
                            builder.module_builder.operator_mul(
                                builder.use("__status"), node_functions.number(10, "u16")
                            ),
                            node_functions.wrap(
                                builder.module_builder.operator_sub(
                                    builder.use(f"__sd{i}"), node_functions.u8(ord("0"))
                                ),
                                "u16",
                            ),
                        ),
                    ),
                )
                for i in range(STATUS_DIGITS)
            ],
            builder.if_only(
                builder.module_builder.operator_lt(builder.use("__status"), node_functions.number(STATUS_MIN, "u16")),
                node_functions.throw(bad_status),
            ),
            builder.use("__status"),
        ),
    )
    node_functions.function(
        "status_write",
        WRITE,
        node_functions.valued(
            "__result",
            builder.if_only(
                node_functions.or_(
                    builder.module_builder.operator_lt(value, node_functions.number(STATUS_MIN, "u16")),
                    builder.module_builder.operator_gt(value, node_functions.number(STATUS_MAX, "u16")),
                ),
                node_functions.throw(bad_status),
            ),
            builder.tuple(
                *[
                    node_functions.wrap(
                        builder.module_builder.operator_add(
                            builder.module_builder.operator_mod(
                                builder.module_builder.operator_div(value, node_functions.number(div, "u16")),
                                node_functions.number(10, "u16"),
                            ),
                            node_functions.number(ord("0"), "u16"),
                        ),
                        "u8",
                    )
                    for div in [100, 10, 1]
                ]
            ),
        ),
    )
    # a reason: nothing, or one space and the reason (written with the space whatever the reason: RFC 9112 4)
    bad_reason = "a reason follows a space and holds no control bytes"
    node_functions.function(
        "reason_read",
        READ,
        node_functions.valued(
            "__result",
            builder.let("__output", node_functions.new_bytes()),
            builder.if_only(
                builder.module_builder.operator_gt(node_functions.length(inputs), node_functions.usize(0)),
                builder.sequence(
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                node_functions.at(inputs, node_functions.usize(0)), node_functions.u8(ord(" "))
                            )
                        ),
                        node_functions.throw(bad_reason),
                    ),
                    node_functions.all_bytes(
                        "__reason_bytes", inputs, node_functions.usize(1), node_functions.is_field_byte, bad_reason
                    ),
                    node_functions.copy_range(
                        "__output", inputs, "__reason_read", node_functions.usize(1), node_functions.length(inputs)
                    ),
                ),
            ),
            builder.call_method_no_argument(builder.use("__output"), "move"),
        ),
    )
    node_functions.function(
        "reason_write",
        WRITE,
        node_functions.valued(
            "__result",
            node_functions.all_bytes(
                "__reason_check", value, node_functions.usize(0), node_functions.is_field_byte, bad_reason
            ),
            builder.let("__output", node_functions.new_bytes()),
            node_functions.push(builder.use("__output"), node_functions.u8(ord(" "))),
            node_functions.copy_range(
                "__output", value, "__reason_write", node_functions.usize(0), node_functions.length(value)
            ),
            builder.call_method_no_argument(builder.use("__output"), "move"),
        ),
    )
    # a header name: its first byte (the line's tag) put back before the rest; a token (RFC 9112 5.1: whitespace
    # before the colon is refused)
    node_functions.function(
        "header_name_read",
        READ,
        node_functions.valued(
            "__result",
            builder.let("__output", node_functions.new_bytes()),
            node_functions.push(builder.use("__output"), builder.module_builder.field(inputs, builder.number(0))),
            node_functions.copy_range(
                "__output",
                builder.module_builder.field(inputs, builder.number(1)),
                "__name_read",
                node_functions.usize(0),
                node_functions.length(builder.module_builder.field(inputs, builder.number(1))),
            ),
            node_functions.all_bytes(
                "__name_valid", builder.use("__output"), node_functions.usize(0), node_functions.is_tchar, bad_name
            ),
            builder.call_method_no_argument(builder.use("__output"), "move"),
        ),
    )
    node_functions.function(
        "header_name_write",
        WRITE,
        node_functions.valued(
            "__result",
            builder.if_only(
                builder.equal(node_functions.length(value), node_functions.usize(0)), node_functions.throw(bad_name)
            ),
            node_functions.all_bytes("__name_check", value, node_functions.usize(0), node_functions.is_tchar, bad_name),
            builder.let("__rest", node_functions.new_bytes()),
            node_functions.copy_range(
                "__rest", value, "__name_write", node_functions.usize(1), node_functions.length(value)
            ),
            builder.tuple(
                node_functions.at(value, node_functions.usize(0)),
                builder.call_method_no_argument(builder.use("__rest"), "move"),
            ),
        ),
    )
    # a header value: the raw line after the colon with its surrounding whitespace dropped
    node_functions.function(
        "header_value_read",
        READ,
        node_functions.valued(
            "__result",
            node_functions.all_bytes(
                "__value_bytes", inputs, node_functions.usize(0), node_functions.is_field_byte, bad_value
            ),
            builder.let("__start", node_functions.usize(0)),
            builder.let("__end", node_functions.length(inputs)),
            node_functions.while_(
                "__leading_blanks",
                node_functions.and_(
                    builder.module_builder.operator_lt(builder.use("__start"), builder.use("__end")),
                    node_functions.is_blank(node_functions.at(inputs, builder.use("__start"))),
                ),
                node_functions.increment("__start"),
            ),
            node_functions.while_(
                "__trailing_blanks",
                node_functions.and_(
                    builder.module_builder.operator_lt(builder.use("__start"), builder.use("__end")),
                    node_functions.is_blank(
                        node_functions.at(
                            inputs, builder.module_builder.operator_sub(builder.use("__end"), node_functions.usize(1))
                        )
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__end"),
                    builder.module_builder.operator_sub(builder.use("__end"), node_functions.usize(1)),
                ),
            ),
            builder.let("__output", node_functions.new_bytes()),
            node_functions.copy_range("__output", inputs, "__value_read", builder.use("__start"), builder.use("__end")),
            builder.call_method_no_argument(builder.use("__output"), "move"),
        ),
    )
    node_functions.function(
        "header_value_write",
        WRITE,
        node_functions.valued(
            "__result",
            node_functions.all_bytes(
                "__value_check", value, node_functions.usize(0), node_functions.is_field_byte, bad_value
            ),
            # one space after the colon, as messages are conventionally written (reading drops it)
            builder.let("__output", node_functions.new_bytes()),
            node_functions.push(builder.use("__output"), node_functions.u8(ord(" "))),
            node_functions.copy_range(
                "__output", value, "__value_write", node_functions.usize(0), node_functions.length(value)
            ),
            builder.call_method_no_argument(builder.use("__output"), "move"),
        ),
    )
    # the empty line ends the header lines
    node_functions.function(
        f"{NAME}_line_is_end",
        DERIVE,
        builder.match_of(context, "__context_variant", node_functions.false(), entry("End", node_functions.true())),
    )
    # the lines presented as the headers: reading, the lines are the function's own: each taken off the front, a
    # header moved into the headers, the end line dropped; writing, the headers (lent) copied into new lines, the end
    # line last
    node_functions.function(
        f"{NAME}_headers_read",
        READ,
        node_functions.valued(
            "__result",
            builder.let("__headers", node_functions.list_new("output")),
            node_functions.while_(
                "__header_lines",
                builder.module_builder.operator_gt(node_functions.length(inputs), node_functions.usize(0)),
                builder.match_of(
                    builder.call(builder.field(inputs, "remove"), node_functions.usize(0)),
                    "__line",
                    None,
                    entry("Field", node_functions.push(builder.use("__headers"), builder.use("__line"))),
                    entry("End", builder.sequence()),
                ),
            ),
            builder.call_method_no_argument(builder.use("__headers"), "move"),
        ),
    )

    def line_of(variant, payload):
        return node_functions.make("HeaderLine", variant, payload)

    def header_at(i):
        return node_functions.at(value, builder.use(i))

    node_functions.function(
        f"{NAME}_headers_write",
        WRITE,
        node_functions.valued(
            "__result",
            builder.let("__lines", node_functions.list_new("lines")),
            node_functions.for_range(
                "__headers_write",
                "__header_index",
                node_functions.usize(0),
                node_functions.length(value),
                builder.let("__header_name", node_functions.new_bytes()),
                node_functions.copy_range(
                    "__header_name",
                    builder.field(header_at("__header_index"), "name"),
                    "__header_name_write",
                    node_functions.usize(0),
                    node_functions.length(builder.field(header_at("__header_index"), "name")),
                ),
                builder.let("__header_value", node_functions.new_bytes()),
                node_functions.copy_range(
                    "__header_value",
                    builder.field(header_at("__header_index"), "value"),
                    "__header_value_write",
                    node_functions.usize(0),
                    node_functions.length(builder.field(header_at("__header_index"), "value")),
                ),
                node_functions.push(
                    builder.use("__lines"),
                    line_of(
                        "Field",
                        builder.module_builder.as_(
                            builder.record(
                                entry("name", builder.call_method_no_argument(builder.use("__header_name"), "move")),
                                entry("value", builder.call_method_no_argument(builder.use("__header_value"), "move")),
                            ),
                            node_functions.model_type("Header"),
                        ),
                    ),
                ),
            ),
            node_functions.push(
                builder.use("__lines"),
                line_of(
                    "End",
                    builder.call(
                        builder.field(node_functions.module_use("values"), "zero"),
                        node_functions.model_type("EndOfHeaders"),
                    ),
                ),
            ),
            builder.call_method_no_argument(builder.use("__lines"), "move"),
        ),
    )
    # a chunk size line: hex digits, then optional whitespace before an extension (`;`, RFC 9112 7.1.1's BWS) or the
    # end; too many digits do not fit a u64
    bad_chunk = "a chunk size is hexadecimal digits, then nothing or an extension"
    node_functions.function(
        "chunk_size_read",
        READ,
        node_functions.valued(
            "__result",
            builder.let("__number", node_functions.number(0, "u64")),
            builder.let("__digits", node_functions.i32(0)),
            builder.let("__index", node_functions.usize(0)),
            node_functions.while_(
                "__chunk_size",
                builder.module_builder.operator_lt(builder.use("__index"), node_functions.length(inputs)),
                *node_functions.hex_value(node_functions.at(inputs, builder.use("__index")), "__digit"),
                builder.if_only(
                    builder.module_builder.operator_lt(builder.use("__digit"), node_functions.i32(0)),
                    builder.module_builder.return_label("__chunk_size"),
                ),
                builder.if_only(
                    builder.equal(builder.use("__digits"), node_functions.i32(MAX_HEX_DIGITS)),
                    node_functions.throw("a chunk size does not fit 64 bits"),
                ),
                builder.module_builder.set(
                    builder.use("__number"),
                    builder.module_builder.operator_add(
                        builder.module_builder.operator_mul(builder.use("__number"), node_functions.number(16, "u64")),
                        node_functions.wrap(builder.use("__digit"), "u64"),
                    ),
                ),
                node_functions.increment("__digits"),
                node_functions.increment("__index"),
            ),
            builder.if_only(
                builder.equal(builder.use("__digits"), node_functions.i32(0)), node_functions.throw(bad_chunk)
            ),
            builder.let("__whitespace", node_functions.i32(0)),
            node_functions.while_(
                "__chunk_blanks",
                node_functions.and_(
                    builder.module_builder.operator_lt(builder.use("__index"), node_functions.length(inputs)),
                    node_functions.is_blank(node_functions.at(inputs, builder.use("__index"))),
                ),
                node_functions.increment("__index"),
                node_functions.increment("__whitespace"),
            ),
            # past the digits: the end (no whitespace before it) or an extension
            builder.if_else(
                builder.equal(builder.use("__index"), node_functions.length(inputs)),
                builder.if_only(
                    builder.module_builder.operator_gt(builder.use("__whitespace"), node_functions.i32(0)),
                    node_functions.throw(bad_chunk),
                ),
                builder.if_only(
                    builder.not_(
                        builder.equal(node_functions.at(inputs, builder.use("__index")), node_functions.u8(ord(";")))
                    ),
                    node_functions.throw(bad_chunk),
                ),
            ),
            builder.use("__number"),
        ),
    )
    node_functions.function(
        "chunk_size_write",
        WRITE,
        node_functions.valued(
            "__result",
            # the digits, most significant first: found by the largest power of 16 not above the value
            builder.let("__output", node_functions.new_bytes()),
            builder.let("__divisor", node_functions.number(1, "u64")),
            node_functions.while_(
                "__divisor_grow",
                node_functions.and_(
                    builder.module_builder.operator_ge(
                        builder.module_builder.operator_div(value, builder.use("__divisor")),
                        node_functions.number(16, "u64"),
                    ),
                    builder.module_builder.operator_lt(builder.use("__divisor"), node_functions.number(1 << 60, "u64")),
                ),
                builder.module_builder.set(
                    builder.use("__divisor"),
                    builder.module_builder.operator_mul(builder.use("__divisor"), node_functions.number(16, "u64")),
                ),
            ),
            node_functions.while_(
                "__chunk_write",
                builder.module_builder.operator_gt(builder.use("__divisor"), node_functions.number(0, "u64")),
                builder.let(
                    "__digit",
                    node_functions.wrap(
                        builder.module_builder.operator_mod(
                            builder.module_builder.operator_div(value, builder.use("__divisor")),
                            node_functions.number(16, "u64"),
                        ),
                        "u8",
                    ),
                ),
                node_functions.push(
                    builder.use("__output"),
                    builder.if_else(
                        builder.module_builder.operator_lt(builder.use("__digit"), node_functions.u8(10)),
                        builder.module_builder.operator_add(builder.use("__digit"), node_functions.u8(ord("0"))),
                        builder.module_builder.operator_add(builder.use("__digit"), node_functions.u8(ord("a") - 10)),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__divisor"),
                    builder.module_builder.operator_div(builder.use("__divisor"), node_functions.number(16, "u64")),
                ),
            ),
            builder.call_method_no_argument(builder.use("__output"), "move"),
        ),
    )
    return node_functions


def module(builder):
    top = [
        builder.let("themodel", builder.import_local("themodel", themodel.FILE)),
        builder.let("inarybay", builder.import_local("inarybay", inarybay.FILE)),
        builder.let("themodel_llvm", builder.import_local("themodel_llvm", themodel_llvm.FILE)),
        builder.let("inarybay_llvm", builder.import_local("inarybay_llvm", inarybay_llvm.FILE)),
        builder.let("llvm", builder.import_local("llvm", themodel_llvm.LLVM_FILE)),
        builder.let("values", builder.import_local("values", values.FILE)),
    ]
    for prim in ["i32", "u8", "u16", "u64", "usize", "i1"]:
        top.append(builder.let("type_" + prim, builder.field(builder.use("llvm"), prim)))
    error_lets(builder, top)
    node_functions = functions(builder)
    top += [
        builder.let("definer", builder.define()),
        builder.option_type_let(),
        builder.let(
            "setup_definition",
            builder.call_method(builder.use("definer"), "const_func", builder.string(QUALIFIER + ".setup")),
        ),
        *node_functions.declarations,
    ]
    # each node function's staged body bound once in the setup, the schema's uses naming it
    function_lets = [builder.let("node_" + name, staged) for name, staged in node_functions.names.items()]
    mirror = Mirror(builder, NAME, {name: builder.use("node_" + name) for name in node_functions.names})
    statements = mirror.run(schema)
    context_entries = [entry("xx", xx(builder)), entry("loc", loc(builder))]

    def host(library, name, *fields):
        return unwrap_code_value_method(
            builder,
            builder.call(
                builder.lower(builder.field(builder.use(library), name)), builder.record(*context_entries, *fields)
            ),
        )

    headers_ref = builder.call(
        builder.field(builder.use("themodel"), "ref", "list"),
        builder.call(builder.field(builder.use("themodel"), "ref", "named"), mirror.handle("Header")),
    )
    lowered_statements = [
        builder.let("themodel", builder.lower(builder.use("themodel"))),
        builder.let("inarybay", builder.lower(builder.use("inarybay"))),
        *function_lets,
        *statements,
        builder.let("g_http", host("themodel_llvm", "build_host", entry("model", builder.use(f"{NAME}_model")))),
        builder.let(
            "c_http",
            host(
                "inarybay_llvm",
                "build_host",
                entry("schema", builder.use(f"{NAME}_schema")),
                entry("graph", builder.use("g_http")),
            ),
        ),
        builder.let("headers_r", builder.call_method(builder.use("g_http"), "list", headers_ref)),
    ]
    exports = [
        entry("graph", builder.use("g_http")),
        entry("codec", builder.use("c_http")),
        entry("lists", builder.record(entry("headers", builder.use("headers_r")))),
        entry(
            "types",
            builder.record(
                *[
                    entry(name, builder.call_method(builder.use("g_http"), "type", mirror.handle(name)))
                    for name in [*mirror.records, *mirror.unions]
                ]
            ),
        ),
        entry(
            "handles", builder.record(*[entry(name, mirror.handle(name)) for name in [*mirror.records, *mirror.unions]])
        ),
    ]
    constant_function_implementation(
        builder,
        top,
        "setup",
        body(
            builder,
            *lowered_statements,
            return_method(
                builder,
                ok_code_value(
                    builder,
                    unwrap_code_value_method(
                        builder,
                        const_eval_in(
                            builder, xx(builder), loc(builder), builder.stage(builder.lower(builder.record(*exports)))
                        ),
                    ),
                ),
            ),
        ),
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(builder.return_(builder.record(entry("setup", builder.field(builder.use("setup_definition"), "func")))))
    return top
