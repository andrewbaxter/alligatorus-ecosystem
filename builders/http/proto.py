"""http-proto.atz: the HTTP/1.1 message framing (RFC 9112) that is structured text, as an inarybay.atz schema over a
themodel.atz model, generated for the llvm target (inarybay-llvm.atz): the constant function `setup(())` builds the
model, the schema, the graph (themodel-llvm) and the codec (inarybay-llvm) in its body and yields them as constants,
`{graph, codec, types, handles, lists}` (`types` the llvm type of each model type by name, `handles` each model
type's handle by name, `lists` the vecinfo `headers` of `list(Header)`). Bodies are not here: a message body is bytes
framed by what the head says (http.atz streams it); the chunk framing's size line is.

Scopes (each reads and writes; strings are byte vecs, as themodel-llvm has them):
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
(inarybay-llvm's `types`, `ctors`, `lists`): the model and its graph live in the setup body, which a node function's
staged body cannot lower from.

Reading and writing refuse what RFC 9112 does not allow (the node functions' failures are the codec's `custom`
error): a method or a header name that is not a token (RFC 9110 5.6.2: no whitespace, `:`, CR, LF or other
delimiters, not empty), a request target holding anything but visible ASCII (or empty), a version other than
`HTTP/1.<digit>` (case-sensitive), a status not three digits or below 100 (100..999 both ways), a reason not after
a space, a reason or a header value holding a
control byte other than a tab (CR, LF and NUL among them: header injection; obs-text, bytes from 0x80, is allowed as
RFC 9112 allows it), a chunk size with no digits, more than 16, or anything but whitespace and an extension after
them. The functions making text make it with the codec's byte vec constructor (inarybay-llvm's argument record).
"""

from ..core import values
from ..eco_mb import entry
from ..model import inarybay, inarybay_llvm, themodel, themodel_llvm
from ..model.inarybay_formats import uint
from ..model.inarybay_network import header_lines
from ..model.gen import cf_impl
from ..model.iby_llvm_check import error_lets
from ..model.iby_llvm_fns import DERIVE, READ, WRITE, LlvmFns
from ..model.iby_mirror import Mirror
from ..target_mb import body, const_eval_in, loc, ok_code_value, return_method, unwrap_code_value_method, xx

FILE = "http-proto.atz"
QUAL = "http_proto"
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


def _checked_string(m, scope, id_, delimiter, fn):
    """The bytes up to `delimiter` as a string the node functions `<fn>_read`/`<fn>_write` check."""
    b = scope.serial().delimited_bytes(f"{id_}_bytes", delimiter)
    node = scope.custom(id_, "String", fn + "_read", fn + "_write")
    m.connect(b.output(), node.input("raw"))
    return node.output()


def _struct(m, scope, id_, type_name, fields):
    obj = scope.object(id_, type_name)
    scope.rust_root(obj.output())
    for name, port in fields:
        m.connect(port, obj.field(name))


def _status(m, scope):
    """The status: its three digits (each a byte) as one u16 the node functions `status_read`/`status_write`
    check."""
    node = scope.custom("status", "u16", "status_read", "status_write")
    for i in range(STATUS_DIGITS):
        m.connect(uint(m, scope, f"status_digit_{i}", 1), node.input(f"digit_{i}"))
    return node.output()


def schema(m):
    s = m.scope("request", "request")
    _struct(
        m,
        s,
        "request_obj",
        "Request",
        [
            ("method", _checked_string(m, s, "method", SP, "method")),
            ("target", _checked_string(m, s, "target", SP, "target")),
            ("version", _checked_string(m, s, "request_version", CRLF, "version")),
            ("headers", header_lines(m, s, "request_headers")),
        ],
    )
    s = m.scope("response", "response")
    _struct(
        m,
        s,
        "response_obj",
        "Response",
        [
            ("version", _checked_string(m, s, "response_version", SP, "version")),
            ("status", _status(m, s)),
            ("reason", _checked_string(m, s, "reason", CRLF, "reason")),
            ("headers", header_lines(m, s, "response_headers")),
        ],
    )
    s = m.scope("trailers", "trailers")
    _struct(m, s, "trailers_obj", "Trailers", [("headers", header_lines(m, s, "trailer_headers"))])
    s = m.scope("chunk", "chunk")
    line = s.serial().delimited_bytes("chunk_size_line", CRLF)
    size = s.custom("chunk_size", "u64", "chunk_size_read", "chunk_size_write")
    m.connect(line.output(), size.input("line"))
    _struct(m, s, "chunk_obj", "ChunkHead", [("size", size.output())])


class Fns(LlvmFns):
    """The node functions' snippet helpers."""

    def i32(self, x):
        return self.n(x, "i32")

    def u8(self, x):
        return self.n(x, "u8")

    def usize(self, x):
        return self.n(x, "usize")

    def len_(self, v):
        """A vec's length, a plain usize (the place is read-only)."""
        return self.builder.module_builder.as_(self.builder.field(v, "len"), self.T("usize"))

    def at(self, v, i):
        return self.builder.call(self.builder.field(v, "at"), i)

    def push(self, v, x):
        return self.builder.call(self.builder.field(v, "push"), x)

    def incr(self, name):
        builder = self.builder
        return builder.module_builder.set(
            builder.use(name), builder.module_builder.operator_add(builder.use(name), builder.number(1))
        )

    def for_range(self, label, var, start, stop, *stmts):
        """`var` from `start` while below `stop`, `stmts` each round."""
        builder = self.builder
        return builder.sequence(
            builder.let(var, start),
            self.while_(label, builder.module_builder.operator_lt(builder.use(var), stop), *stmts, self.incr(var)),
        )

    def copy_range(self, out, src, label, start, stop):
        """The bytes `start` up to `stop` of the byte vec `src` pushed onto `out`."""
        builder = self.builder
        return self.for_range(
            label, "__" + label, start, stop, self.push(builder.use(out), self.at(src, builder.use("__" + label)))
        )

    def any_of(self, x, cs):
        """Whether the byte `x` is one of `cs`."""
        builder = self.builder
        test = builder.equal(x, self.u8(cs[0]))
        for c in cs[1:]:
            test = self.or_(test, builder.equal(x, self.u8(c)))
        return test

    def is_blank(self, x):
        return self.any_of(x, b" \t")

    def is_digit(self, x):
        builder = self.builder
        return self.and_(
            builder.module_builder.operator_ge(x, self.u8(ord("0"))),
            builder.module_builder.operator_le(x, self.u8(ord("9"))),
        )

    def between(self, x, lo_, hi_):
        """Whether the byte `x` is from `lo_` to `hi_` (byte values)."""
        builder = self.builder
        return self.and_(
            builder.module_builder.operator_ge(x, self.u8(lo_)), builder.module_builder.operator_le(x, self.u8(hi_))
        )

    def is_tchar(self, x):
        """Whether the byte `x` is a token byte (RFC 9110 5.6.2)."""
        return self.or_(
            self.or_(self.between(x, ord("a"), ord("z")), self.between(x, ord("A"), ord("Z"))),
            self.or_(self.is_digit(x), self.any_of(x, TCHAR_MARKS)),
        )

    def is_field_byte(self, x):
        """Whether the byte `x` may be in a header value or a reason (RFC 9112: a tab, a space, visible ASCII or
        obs-text): not a control byte (CR, LF and NUL among them) other than a tab."""
        builder = self.builder
        return self.or_(
            builder.equal(x, self.u8(ord("\t"))),
            self.and_(
                builder.module_builder.operator_ge(x, self.u8(0x20)), builder.not_(builder.equal(x, self.u8(0x7F)))
            ),
        )

    def is_visible(self, x):
        """Whether the byte `x` is visible ASCII (what a request target holds)."""
        return self.between(x, 0x21, 0x7E)

    def all_bytes(self, label, vec, start, test, detail):
        """Statement: each byte of `vec` from `start` passes `test(byte)`, else the codec's failure `detail`."""
        builder = self.builder
        i = "__" + label
        return self.for_range(
            label,
            i,
            start,
            self.len_(vec),
            builder.if_only(builder.not_(test(self.at(vec, builder.use(i)))), self.throw(detail)),
        )

    def copied(self, label, src, start):
        """Statements, then the expression: a new byte vec of the bytes of `src` from `start`."""
        builder = self.builder
        out = "__o" + label
        return [
            builder.let(out, self.new_bytes()),
            self.copy_range(out, src, label, start, self.len_(src)),
            builder.call_method_no_argument(builder.use(out), "move"),
        ]

    def hex_value(self, x, var):
        """Statements: `var` bound to the value of the hex digit `x`, or -1."""
        builder = self.builder

        def between(lo_, hi_, base):
            return builder.if_only(
                self.and_(
                    builder.module_builder.operator_ge(x, self.u8(ord(lo_))),
                    builder.module_builder.operator_le(x, self.u8(ord(hi_))),
                ),
                builder.module_builder.set(
                    builder.use(var),
                    builder.module_builder.operator_sub(self.wrap(x, "i32"), self.i32(ord(lo_) - base)),
                ),
            )

        return [builder.let(var, self.i32(-1)), between("0", "9", 0), between("a", "f", 10), between("A", "F", 10)]


def _checked_fns(f, name, test, detail):
    """The node functions `<name>_read`/`<name>_write` of a string: its bytes each passing `test`, not empty; the
    string itself the field (reading, the raw bytes are the function's own: moved; writing, the value is lent:
    copied)."""
    builder = f.builder
    s, v = f.arg("inputs"), f.arg("value")
    for suffix, kind, src, out in [
        ("_read", READ, s, lambda: [builder.call_method_no_argument(s, "move")]),
        ("_write", WRITE, v, lambda: f.copied("__k" + name, v, f.usize(0))),
    ]:
        f.func(
            name + suffix,
            kind,
            f.valued(
                "__m",
                builder.if_only(builder.equal(f.len_(src), f.usize(0)), f.throw(detail)),
                f.all_bytes("__c" + name, src, f.usize(0), test, detail),
                *out(),
            ),
        )


def functions(builder):
    f = Fns(builder, QUAL)
    s, v, cx = f.arg("inputs"), f.arg("value"), f.arg("context")
    bad_name = "header names are tokens"
    bad_value = "header values hold no control bytes but tabs"
    _checked_fns(f, "method", f.is_tchar, "a method is a token")
    _checked_fns(f, "target", f.is_visible, "a request target is visible ASCII")

    # a version: HTTP/1.<digit>, case-sensitive
    def version_ok(src):
        test = builder.equal(f.len_(src), f.usize(len(VERSION_PREFIX) + 1))
        for i, c in enumerate(VERSION_PREFIX):
            test = f.and_(test, builder.equal(f.at(src, f.usize(i)), f.u8(c)))
        return f.and_(test, f.is_digit(f.at(src, f.usize(len(VERSION_PREFIX)))))

    for suffix, kind, src, out in [
        ("_read", READ, s, lambda: [builder.call_method_no_argument(s, "move")]),
        ("_write", WRITE, v, lambda: f.copied("__kv", v, f.usize(0))),
    ]:
        f.func(
            "version" + suffix,
            kind,
            f.valued(
                "__m",
                builder.if_only(builder.not_(version_ok(src)), f.throw("a version is HTTP/1.<digit>")),
                *out(),
            ),
        )
    # a status: three digits, 100..999
    bad_status = "a status is three digits, 100 to 999"
    f.func(
        "status_read",
        READ,
        f.valued(
            "__m",
            builder.let("__st", f.n(0, "u16")),
            *[
                builder.sequence(
                    builder.let(f"__sd{i}", builder.module_builder.field(s, builder.number(i))),
                    builder.if_only(builder.not_(f.is_digit(builder.use(f"__sd{i}"))), f.throw(bad_status)),
                    builder.module_builder.set(
                        builder.use("__st"),
                        builder.module_builder.operator_add(
                            builder.module_builder.operator_mul(builder.use("__st"), f.n(10, "u16")),
                            f.wrap(builder.module_builder.operator_sub(builder.use(f"__sd{i}"), f.u8(ord("0"))), "u16"),
                        ),
                    ),
                )
                for i in range(STATUS_DIGITS)
            ],
            builder.if_only(
                builder.module_builder.operator_lt(builder.use("__st"), f.n(STATUS_MIN, "u16")), f.throw(bad_status)
            ),
            builder.use("__st"),
        ),
    )
    f.func(
        "status_write",
        WRITE,
        f.valued(
            "__m",
            builder.if_only(
                f.or_(
                    builder.module_builder.operator_lt(v, f.n(STATUS_MIN, "u16")),
                    builder.module_builder.operator_gt(v, f.n(STATUS_MAX, "u16")),
                ),
                f.throw(bad_status),
            ),
            builder.tuple(
                *[
                    f.wrap(
                        builder.module_builder.operator_add(
                            builder.module_builder.operator_mod(
                                builder.module_builder.operator_div(v, f.n(div, "u16")), f.n(10, "u16")
                            ),
                            f.n(ord("0"), "u16"),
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
    f.func(
        "reason_read",
        READ,
        f.valued(
            "__m",
            builder.let("__out", f.new_bytes()),
            builder.if_only(
                builder.module_builder.operator_gt(f.len_(s), f.usize(0)),
                builder.sequence(
                    builder.if_only(
                        builder.not_(builder.equal(f.at(s, f.usize(0)), f.u8(ord(" ")))), f.throw(bad_reason)
                    ),
                    f.all_bytes("__rb", s, f.usize(1), f.is_field_byte, bad_reason),
                    f.copy_range("__out", s, "__rr", f.usize(1), f.len_(s)),
                ),
            ),
            builder.call_method_no_argument(builder.use("__out"), "move"),
        ),
    )
    f.func(
        "reason_write",
        WRITE,
        f.valued(
            "__m",
            f.all_bytes("__rc", v, f.usize(0), f.is_field_byte, bad_reason),
            builder.let("__out", f.new_bytes()),
            f.push(builder.use("__out"), f.u8(ord(" "))),
            f.copy_range("__out", v, "__rw", f.usize(0), f.len_(v)),
            builder.call_method_no_argument(builder.use("__out"), "move"),
        ),
    )
    # a header name: its first byte (the line's tag) put back before the rest; a token (RFC 9112 5.1: whitespace
    # before the colon is refused)
    f.func(
        "header_name_read",
        READ,
        f.valued(
            "__m",
            builder.let("__out", f.new_bytes()),
            f.push(builder.use("__out"), builder.module_builder.field(s, builder.number(0))),
            f.copy_range(
                "__out",
                builder.module_builder.field(s, builder.number(1)),
                "__nr",
                f.usize(0),
                f.len_(builder.module_builder.field(s, builder.number(1))),
            ),
            f.all_bytes("__nv", builder.use("__out"), f.usize(0), f.is_tchar, bad_name),
            builder.call_method_no_argument(builder.use("__out"), "move"),
        ),
    )
    f.func(
        "header_name_write",
        WRITE,
        f.valued(
            "__m",
            builder.if_only(builder.equal(f.len_(v), f.usize(0)), f.throw(bad_name)),
            f.all_bytes("__nc", v, f.usize(0), f.is_tchar, bad_name),
            builder.let("__rest", f.new_bytes()),
            f.copy_range("__rest", v, "__nw", f.usize(1), f.len_(v)),
            builder.tuple(f.at(v, f.usize(0)), builder.call_method_no_argument(builder.use("__rest"), "move")),
        ),
    )
    # a header value: the raw line after the colon with its surrounding whitespace dropped
    f.func(
        "header_value_read",
        READ,
        f.valued(
            "__m",
            f.all_bytes("__vb", s, f.usize(0), f.is_field_byte, bad_value),
            builder.let("__start", f.usize(0)),
            builder.let("__end", f.len_(s)),
            f.while_(
                "__lt",
                f.and_(
                    builder.module_builder.operator_lt(builder.use("__start"), builder.use("__end")),
                    f.is_blank(f.at(s, builder.use("__start"))),
                ),
                f.incr("__start"),
            ),
            f.while_(
                "__rt",
                f.and_(
                    builder.module_builder.operator_lt(builder.use("__start"), builder.use("__end")),
                    f.is_blank(f.at(s, builder.module_builder.operator_sub(builder.use("__end"), f.usize(1)))),
                ),
                builder.module_builder.set(
                    builder.use("__end"), builder.module_builder.operator_sub(builder.use("__end"), f.usize(1))
                ),
            ),
            builder.let("__out", f.new_bytes()),
            f.copy_range("__out", s, "__vr", builder.use("__start"), builder.use("__end")),
            builder.call_method_no_argument(builder.use("__out"), "move"),
        ),
    )
    f.func(
        "header_value_write",
        WRITE,
        f.valued(
            "__m",
            f.all_bytes("__vc", v, f.usize(0), f.is_field_byte, bad_value),
            # one space after the colon, as messages are conventionally written (reading drops it)
            builder.let("__out", f.new_bytes()),
            f.push(builder.use("__out"), f.u8(ord(" "))),
            f.copy_range("__out", v, "__vw", f.usize(0), f.len_(v)),
            builder.call_method_no_argument(builder.use("__out"), "move"),
        ),
    )
    # the empty line ends the header lines
    f.func(f"{NAME}_line_is_end", DERIVE, builder.match_of(cx, "__o", f.false(), entry("End", f.true())))
    # the lines presented as the headers: reading, the lines are the function's own: each taken off the front, a
    # header moved into the headers, the end line dropped; writing, the headers (lent) copied into new lines, the end
    # line last
    f.func(
        f"{NAME}_headers_read",
        READ,
        f.valued(
            "__m",
            builder.let("__hs", f.list_new("output")),
            f.while_(
                "__hl",
                builder.module_builder.operator_gt(f.len_(s), f.usize(0)),
                builder.match_of(
                    builder.call(builder.field(s, "remove"), f.usize(0)),
                    "__ln",
                    None,
                    entry("Field", f.push(builder.use("__hs"), builder.use("__ln"))),
                    entry("End", builder.sequence()),
                ),
            ),
            builder.call_method_no_argument(builder.use("__hs"), "move"),
        ),
    )

    def line_of(variant, payload):
        return f.make("HeaderLine", variant, payload)

    def header_at(i):
        return f.at(v, builder.use(i))

    f.func(
        f"{NAME}_headers_write",
        WRITE,
        f.valued(
            "__m",
            builder.let("__ls", f.list_new("lines")),
            f.for_range(
                "__hw",
                "__hi",
                f.usize(0),
                f.len_(v),
                builder.let("__hn", f.new_bytes()),
                f.copy_range(
                    "__hn",
                    builder.field(header_at("__hi"), "name"),
                    "__hwn",
                    f.usize(0),
                    f.len_(builder.field(header_at("__hi"), "name")),
                ),
                builder.let("__hv", f.new_bytes()),
                f.copy_range(
                    "__hv",
                    builder.field(header_at("__hi"), "value"),
                    "__hwv",
                    f.usize(0),
                    f.len_(builder.field(header_at("__hi"), "value")),
                ),
                f.push(
                    builder.use("__ls"),
                    line_of(
                        "Field",
                        builder.module_builder.as_(
                            builder.record(
                                entry("name", builder.call_method_no_argument(builder.use("__hn"), "move")),
                                entry("value", builder.call_method_no_argument(builder.use("__hv"), "move")),
                            ),
                            f.model_type("Header"),
                        ),
                    ),
                ),
            ),
            f.push(
                builder.use("__ls"),
                line_of("End", builder.call(builder.field(f.U("values"), "zero"), f.model_type("EndOfHeaders"))),
            ),
            builder.call_method_no_argument(builder.use("__ls"), "move"),
        ),
    )
    # a chunk size line: hex digits, then optional whitespace before an extension (`;`, RFC 9112 7.1.1's BWS) or the
    # end; too many digits do not fit a u64
    bad_chunk = "a chunk size is hexadecimal digits, then nothing or an extension"
    f.func(
        "chunk_size_read",
        READ,
        f.valued(
            "__m",
            builder.let("__n", f.n(0, "u64")),
            builder.let("__digits", f.i32(0)),
            builder.let("__i", f.usize(0)),
            f.while_(
                "__cs",
                builder.module_builder.operator_lt(builder.use("__i"), f.len_(s)),
                *f.hex_value(f.at(s, builder.use("__i")), "__d"),
                builder.if_only(
                    builder.module_builder.operator_lt(builder.use("__d"), f.i32(0)),
                    builder.module_builder.return_label("__cs"),
                ),
                builder.if_only(
                    builder.equal(builder.use("__digits"), f.i32(MAX_HEX_DIGITS)),
                    f.throw("a chunk size does not fit 64 bits"),
                ),
                builder.module_builder.set(
                    builder.use("__n"),
                    builder.module_builder.operator_add(
                        builder.module_builder.operator_mul(builder.use("__n"), f.n(16, "u64")),
                        f.wrap(builder.use("__d"), "u64"),
                    ),
                ),
                f.incr("__digits"),
                f.incr("__i"),
            ),
            builder.if_only(builder.equal(builder.use("__digits"), f.i32(0)), f.throw(bad_chunk)),
            builder.let("__ws", f.i32(0)),
            f.while_(
                "__cb",
                f.and_(
                    builder.module_builder.operator_lt(builder.use("__i"), f.len_(s)),
                    f.is_blank(f.at(s, builder.use("__i"))),
                ),
                f.incr("__i"),
                f.incr("__ws"),
            ),
            # past the digits: the end (no whitespace before it) or an extension
            builder.if_else(
                builder.equal(builder.use("__i"), f.len_(s)),
                builder.if_only(builder.module_builder.operator_gt(builder.use("__ws"), f.i32(0)), f.throw(bad_chunk)),
                builder.if_only(
                    builder.not_(builder.equal(f.at(s, builder.use("__i")), f.u8(ord(";")))), f.throw(bad_chunk)
                ),
            ),
            builder.use("__n"),
        ),
    )
    f.func(
        "chunk_size_write",
        WRITE,
        f.valued(
            "__m",
            # the digits, most significant first: found by the largest power of 16 not above the value
            builder.let("__out", f.new_bytes()),
            builder.let("__div", f.n(1, "u64")),
            f.while_(
                "__cp",
                f.and_(
                    builder.module_builder.operator_ge(
                        builder.module_builder.operator_div(v, builder.use("__div")), f.n(16, "u64")
                    ),
                    builder.module_builder.operator_lt(builder.use("__div"), f.n(1 << 60, "u64")),
                ),
                builder.module_builder.set(
                    builder.use("__div"), builder.module_builder.operator_mul(builder.use("__div"), f.n(16, "u64"))
                ),
            ),
            f.while_(
                "__cw",
                builder.module_builder.operator_gt(builder.use("__div"), f.n(0, "u64")),
                builder.let(
                    "__d",
                    f.wrap(
                        builder.module_builder.operator_mod(
                            builder.module_builder.operator_div(v, builder.use("__div")), f.n(16, "u64")
                        ),
                        "u8",
                    ),
                ),
                f.push(
                    builder.use("__out"),
                    builder.if_else(
                        builder.module_builder.operator_lt(builder.use("__d"), f.u8(10)),
                        builder.module_builder.operator_add(builder.use("__d"), f.u8(ord("0"))),
                        builder.module_builder.operator_add(builder.use("__d"), f.u8(ord("a") - 10)),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__div"), builder.module_builder.operator_div(builder.use("__div"), f.n(16, "u64"))
                ),
            ),
            builder.call_method_no_argument(builder.use("__out"), "move"),
        ),
    )
    return f


def module(builder):
    top = [
        builder.let("tm", builder.import_local("tm", themodel.FILE)),
        builder.let("ib", builder.import_local("ib", inarybay.FILE)),
        builder.let("tml", builder.import_local("tml", themodel_llvm.FILE)),
        builder.let("ibl", builder.import_local("ibl", inarybay_llvm.FILE)),
        builder.let("llvm", builder.import_local("llvm", themodel_llvm.LLVM_FILE)),
        builder.let("values", builder.import_local("values", values.FILE)),
    ]
    for prim in ["i32", "u8", "u16", "u64", "usize", "i1"]:
        top.append(builder.let("t_" + prim, builder.field(builder.use("llvm"), prim)))
    error_lets(builder, top)
    fns = functions(builder)
    top += [
        builder.let("d", builder.define()),
        builder.option_type_let(),
        builder.let("setup_b", builder.call_method(builder.use("d"), "const_func", builder.string(QUAL + ".setup"))),
        *fns.decls,
    ]
    m = Mirror(builder, NAME, fns.names)
    stmts = m.run(schema)
    xl = [entry("xx", xx(builder)), entry("loc", loc(builder))]

    def host(lib, name, *fields):
        return unwrap_code_value_method(
            builder, builder.call(builder.lower(builder.field(builder.use(lib), name)), builder.record(*xl, *fields))
        )

    headers_ref = builder.call(
        builder.field(builder.use("tm"), "ref", "list"),
        builder.call(builder.field(builder.use("tm"), "ref", "named"), m.h("Header")),
    )
    blk = [
        builder.let("tm", builder.lower(builder.use("tm"))),
        builder.let("ib", builder.lower(builder.use("ib"))),
        *stmts,
        builder.let("g_http", host("tml", "build_h", entry("model", builder.use(f"{NAME}_m")))),
        builder.let(
            "c_http",
            host("ibl", "build_h", entry("schema", builder.use(f"{NAME}_s")), entry("graph", builder.use("g_http"))),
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
                *[entry(n, builder.call_method(builder.use("g_http"), "type", m.h(n))) for n in [*m.records, *m.unions]]
            ),
        ),
        entry("handles", builder.record(*[entry(n, m.h(n)) for n in [*m.records, *m.unions]])),
    ]
    cf_impl(
        builder,
        top,
        "setup",
        body(
            builder,
            *blk,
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
    top.append(builder.finish(builder.use("d")))
    top.append(builder.return_(builder.record(entry("setup", builder.field(builder.use("setup_b"), "func")))))
    return top
