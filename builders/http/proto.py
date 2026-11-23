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
from ..eco_mb import p
from ..model import inarybay, inarybay_llvm, themodel, themodel_llvm
from ..model.inarybay_formats import uint
from ..model.inarybay_network import header_lines
from ..model.gen import cf_impl
from ..model.iby_llvm_check import error_lets
from ..model.iby_llvm_fns import DERIVE, READ, WRITE, LlvmFns
from ..model.iby_mirror import Mirror
from ..target_mb import body, const_eval_in, loc, ok_cve, ret_m, unwrap_cve_m, xx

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
        return self.e.mb.as_(self.e.fld(v, "len"), self.T("usize"))

    def at(self, v, i):
        return self.e.call(self.e.fld(v, "at"), i)

    def push(self, v, x):
        return self.e.call(self.e.fld(v, "push"), x)

    def incr(self, name):
        e = self.e
        return e.mb.set(e.v(name), e.mb.operator_add(e.v(name), e.n(1)))

    def for_range(self, label, var, start, stop, *stmts):
        """`var` from `start` while below `stop`, `stmts` each round."""
        e = self.e
        return e.seq(
            e.let(var, start),
            self.while_(label, e.mb.operator_lt(e.v(var), stop), *stmts, self.incr(var)),
        )

    def copy_range(self, out, src, label, start, stop):
        """The bytes `start` up to `stop` of the byte vec `src` pushed onto `out`."""
        e = self.e
        return self.for_range(label, "__" + label, start, stop, self.push(e.v(out), self.at(src, e.v("__" + label))))

    def any_of(self, x, cs):
        """Whether the byte `x` is one of `cs`."""
        e = self.e
        test = e.eq(x, self.u8(cs[0]))
        for c in cs[1:]:
            test = self.or_(test, e.eq(x, self.u8(c)))
        return test

    def is_blank(self, x):
        return self.any_of(x, b" \t")

    def is_digit(self, x):
        e = self.e
        return self.and_(e.mb.operator_ge(x, self.u8(ord("0"))), e.mb.operator_le(x, self.u8(ord("9"))))

    def between(self, x, lo_, hi_):
        """Whether the byte `x` is from `lo_` to `hi_` (byte values)."""
        e = self.e
        return self.and_(e.mb.operator_ge(x, self.u8(lo_)), e.mb.operator_le(x, self.u8(hi_)))

    def is_tchar(self, x):
        """Whether the byte `x` is a token byte (RFC 9110 5.6.2)."""
        return self.or_(
            self.or_(self.between(x, ord("a"), ord("z")), self.between(x, ord("A"), ord("Z"))),
            self.or_(self.is_digit(x), self.any_of(x, TCHAR_MARKS)),
        )

    def is_field_byte(self, x):
        """Whether the byte `x` may be in a header value or a reason (RFC 9112: a tab, a space, visible ASCII or
        obs-text): not a control byte (CR, LF and NUL among them) other than a tab."""
        e = self.e
        return self.or_(
            e.eq(x, self.u8(ord("\t"))),
            self.and_(e.mb.operator_ge(x, self.u8(0x20)), e.not_(e.eq(x, self.u8(0x7F)))),
        )

    def is_visible(self, x):
        """Whether the byte `x` is visible ASCII (what a request target holds)."""
        return self.between(x, 0x21, 0x7E)

    def all_bytes(self, label, vec, start, test, detail):
        """Statement: each byte of `vec` from `start` passes `test(byte)`, else the codec's failure `detail`."""
        e = self.e
        i = "__" + label
        return self.for_range(
            label, i, start, self.len_(vec), e.if_only(e.not_(test(self.at(vec, e.v(i)))), self.throw(detail))
        )

    def copied(self, label, src, start):
        """Statements, then the expression: a new byte vec of the bytes of `src` from `start`."""
        e = self.e
        out = "__o" + label
        return [
            e.let(out, self.new_bytes()),
            self.copy_range(out, src, label, start, self.len_(src)),
            e.call_m0(e.v(out), "move"),
        ]

    def hex_value(self, x, var):
        """Statements: `var` bound to the value of the hex digit `x`, or -1."""
        e = self.e

        def between(lo_, hi_, base):
            return e.if_only(
                self.and_(e.mb.operator_ge(x, self.u8(ord(lo_))), e.mb.operator_le(x, self.u8(ord(hi_)))),
                e.mb.set(e.v(var), e.mb.operator_sub(self.wrap(x, "i32"), self.i32(ord(lo_) - base))),
            )

        return [e.let(var, self.i32(-1)), between("0", "9", 0), between("a", "f", 10), between("A", "F", 10)]


def _checked_fns(f, name, test, detail):
    """The node functions `<name>_read`/`<name>_write` of a string: its bytes each passing `test`, not empty; the
    string itself the field (reading, the raw bytes are the function's own: moved; writing, the value is lent:
    copied)."""
    e = f.e
    s, v = f.arg("inputs"), f.arg("value")
    for suffix, kind, src, out in [
        ("_read", READ, s, lambda: [e.call_m0(s, "move")]),
        ("_write", WRITE, v, lambda: f.copied("__k" + name, v, f.usize(0))),
    ]:
        f.func(
            name + suffix,
            kind,
            f.valued(
                "__m",
                e.if_only(e.eq(f.len_(src), f.usize(0)), f.throw(detail)),
                f.all_bytes("__c" + name, src, f.usize(0), test, detail),
                *out(),
            ),
        )


def functions(e):
    f = Fns(e, QUAL)
    s, v, cx = f.arg("inputs"), f.arg("value"), f.arg("context")
    bad_name = "header names are tokens"
    bad_value = "header values hold no control bytes but tabs"
    _checked_fns(f, "method", f.is_tchar, "a method is a token")
    _checked_fns(f, "target", f.is_visible, "a request target is visible ASCII")

    # a version: HTTP/1.<digit>, case-sensitive
    def version_ok(src):
        test = e.eq(f.len_(src), f.usize(len(VERSION_PREFIX) + 1))
        for i, c in enumerate(VERSION_PREFIX):
            test = f.and_(test, e.eq(f.at(src, f.usize(i)), f.u8(c)))
        return f.and_(test, f.is_digit(f.at(src, f.usize(len(VERSION_PREFIX)))))

    for suffix, kind, src, out in [
        ("_read", READ, s, lambda: [e.call_m0(s, "move")]),
        ("_write", WRITE, v, lambda: f.copied("__kv", v, f.usize(0))),
    ]:
        f.func(
            "version" + suffix,
            kind,
            f.valued(
                "__m",
                e.if_only(e.not_(version_ok(src)), f.throw("a version is HTTP/1.<digit>")),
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
            e.let("__st", f.n(0, "u16")),
            *[
                e.seq(
                    e.let(f"__sd{i}", e.mb.field(s, e.n(i))),
                    e.if_only(e.not_(f.is_digit(e.v(f"__sd{i}"))), f.throw(bad_status)),
                    e.mb.set(
                        e.v("__st"),
                        e.mb.operator_add(
                            e.mb.operator_mul(e.v("__st"), f.n(10, "u16")),
                            f.wrap(e.mb.operator_sub(e.v(f"__sd{i}"), f.u8(ord("0"))), "u16"),
                        ),
                    ),
                )
                for i in range(STATUS_DIGITS)
            ],
            e.if_only(e.mb.operator_lt(e.v("__st"), f.n(STATUS_MIN, "u16")), f.throw(bad_status)),
            e.v("__st"),
        ),
    )
    f.func(
        "status_write",
        WRITE,
        f.valued(
            "__m",
            e.if_only(
                f.or_(e.mb.operator_lt(v, f.n(STATUS_MIN, "u16")), e.mb.operator_gt(v, f.n(STATUS_MAX, "u16"))),
                f.throw(bad_status),
            ),
            e.tup(
                *[
                    f.wrap(
                        e.mb.operator_add(
                            e.mb.operator_mod(e.mb.operator_div(v, f.n(div, "u16")), f.n(10, "u16")),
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
            e.let("__out", f.new_bytes()),
            e.if_only(
                e.mb.operator_gt(f.len_(s), f.usize(0)),
                e.seq(
                    e.if_only(e.not_(e.eq(f.at(s, f.usize(0)), f.u8(ord(" ")))), f.throw(bad_reason)),
                    f.all_bytes("__rb", s, f.usize(1), f.is_field_byte, bad_reason),
                    f.copy_range("__out", s, "__rr", f.usize(1), f.len_(s)),
                ),
            ),
            e.call_m0(e.v("__out"), "move"),
        ),
    )
    f.func(
        "reason_write",
        WRITE,
        f.valued(
            "__m",
            f.all_bytes("__rc", v, f.usize(0), f.is_field_byte, bad_reason),
            e.let("__out", f.new_bytes()),
            f.push(e.v("__out"), f.u8(ord(" "))),
            f.copy_range("__out", v, "__rw", f.usize(0), f.len_(v)),
            e.call_m0(e.v("__out"), "move"),
        ),
    )
    # a header name: its first byte (the line's tag) put back before the rest; a token (RFC 9112 5.1: whitespace
    # before the colon is refused)
    f.func(
        "header_name_read",
        READ,
        f.valued(
            "__m",
            e.let("__out", f.new_bytes()),
            f.push(e.v("__out"), e.mb.field(s, e.n(0))),
            f.copy_range("__out", e.mb.field(s, e.n(1)), "__nr", f.usize(0), f.len_(e.mb.field(s, e.n(1)))),
            f.all_bytes("__nv", e.v("__out"), f.usize(0), f.is_tchar, bad_name),
            e.call_m0(e.v("__out"), "move"),
        ),
    )
    f.func(
        "header_name_write",
        WRITE,
        f.valued(
            "__m",
            e.if_only(e.eq(f.len_(v), f.usize(0)), f.throw(bad_name)),
            f.all_bytes("__nc", v, f.usize(0), f.is_tchar, bad_name),
            e.let("__rest", f.new_bytes()),
            f.copy_range("__rest", v, "__nw", f.usize(1), f.len_(v)),
            e.tup(f.at(v, f.usize(0)), e.call_m0(e.v("__rest"), "move")),
        ),
    )
    # a header value: the raw line after the colon with its surrounding whitespace dropped
    f.func(
        "header_value_read",
        READ,
        f.valued(
            "__m",
            f.all_bytes("__vb", s, f.usize(0), f.is_field_byte, bad_value),
            e.let("__start", f.usize(0)),
            e.let("__end", f.len_(s)),
            f.while_(
                "__lt",
                f.and_(e.mb.operator_lt(e.v("__start"), e.v("__end")), f.is_blank(f.at(s, e.v("__start")))),
                f.incr("__start"),
            ),
            f.while_(
                "__rt",
                f.and_(
                    e.mb.operator_lt(e.v("__start"), e.v("__end")),
                    f.is_blank(f.at(s, e.mb.operator_sub(e.v("__end"), f.usize(1)))),
                ),
                e.mb.set(e.v("__end"), e.mb.operator_sub(e.v("__end"), f.usize(1))),
            ),
            e.let("__out", f.new_bytes()),
            f.copy_range("__out", s, "__vr", e.v("__start"), e.v("__end")),
            e.call_m0(e.v("__out"), "move"),
        ),
    )
    f.func(
        "header_value_write",
        WRITE,
        f.valued(
            "__m",
            f.all_bytes("__vc", v, f.usize(0), f.is_field_byte, bad_value),
            # one space after the colon, as messages are conventionally written (reading drops it)
            e.let("__out", f.new_bytes()),
            f.push(e.v("__out"), f.u8(ord(" "))),
            f.copy_range("__out", v, "__vw", f.usize(0), f.len_(v)),
            e.call_m0(e.v("__out"), "move"),
        ),
    )
    # the empty line ends the header lines
    f.func(f"{NAME}_line_is_end", DERIVE, e.match_of(cx, "__o", f.false(), p("End", f.true())))
    # the lines presented as the headers: reading, the lines are the function's own: each taken off the front, a
    # header moved into the headers, the end line dropped; writing, the headers (lent) copied into new lines, the end
    # line last
    f.func(
        f"{NAME}_headers_read",
        READ,
        f.valued(
            "__m",
            e.let("__hs", f.list_new("output")),
            f.while_(
                "__hl",
                e.mb.operator_gt(f.len_(s), f.usize(0)),
                e.match_of(
                    e.call(e.fld(s, "remove"), f.usize(0)),
                    "__ln",
                    None,
                    p("Field", f.push(e.v("__hs"), e.v("__ln"))),
                    p("End", e.seq()),
                ),
            ),
            e.call_m0(e.v("__hs"), "move"),
        ),
    )

    def line_of(variant, payload):
        return f.make("HeaderLine", variant, payload)

    def header_at(i):
        return f.at(v, e.v(i))

    f.func(
        f"{NAME}_headers_write",
        WRITE,
        f.valued(
            "__m",
            e.let("__ls", f.list_new("lines")),
            f.for_range(
                "__hw",
                "__hi",
                f.usize(0),
                f.len_(v),
                e.let("__hn", f.new_bytes()),
                f.copy_range(
                    "__hn",
                    e.fld(header_at("__hi"), "name"),
                    "__hwn",
                    f.usize(0),
                    f.len_(e.fld(header_at("__hi"), "name")),
                ),
                e.let("__hv", f.new_bytes()),
                f.copy_range(
                    "__hv",
                    e.fld(header_at("__hi"), "value"),
                    "__hwv",
                    f.usize(0),
                    f.len_(e.fld(header_at("__hi"), "value")),
                ),
                f.push(
                    e.v("__ls"),
                    line_of(
                        "Field",
                        e.mb.as_(
                            e.rec(
                                p("name", e.call_m0(e.v("__hn"), "move")), p("value", e.call_m0(e.v("__hv"), "move"))
                            ),
                            f.model_type("Header"),
                        ),
                    ),
                ),
            ),
            f.push(e.v("__ls"), line_of("End", e.call(e.fld(f.U("values"), "zero"), f.model_type("EndOfHeaders")))),
            e.call_m0(e.v("__ls"), "move"),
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
            e.let("__n", f.n(0, "u64")),
            e.let("__digits", f.i32(0)),
            e.let("__i", f.usize(0)),
            f.while_(
                "__cs",
                e.mb.operator_lt(e.v("__i"), f.len_(s)),
                *f.hex_value(f.at(s, e.v("__i")), "__d"),
                e.if_only(e.mb.operator_lt(e.v("__d"), f.i32(0)), e.mb.return_label("__cs")),
                e.if_only(e.eq(e.v("__digits"), f.i32(MAX_HEX_DIGITS)), f.throw("a chunk size does not fit 64 bits")),
                e.mb.set(
                    e.v("__n"),
                    e.mb.operator_add(e.mb.operator_mul(e.v("__n"), f.n(16, "u64")), f.wrap(e.v("__d"), "u64")),
                ),
                f.incr("__digits"),
                f.incr("__i"),
            ),
            e.if_only(e.eq(e.v("__digits"), f.i32(0)), f.throw(bad_chunk)),
            e.let("__ws", f.i32(0)),
            f.while_(
                "__cb",
                f.and_(e.mb.operator_lt(e.v("__i"), f.len_(s)), f.is_blank(f.at(s, e.v("__i")))),
                f.incr("__i"),
                f.incr("__ws"),
            ),
            # past the digits: the end (no whitespace before it) or an extension
            e.if_else(
                e.eq(e.v("__i"), f.len_(s)),
                e.if_only(e.mb.operator_gt(e.v("__ws"), f.i32(0)), f.throw(bad_chunk)),
                e.if_only(e.not_(e.eq(f.at(s, e.v("__i")), f.u8(ord(";")))), f.throw(bad_chunk)),
            ),
            e.v("__n"),
        ),
    )
    f.func(
        "chunk_size_write",
        WRITE,
        f.valued(
            "__m",
            # the digits, most significant first: found by the largest power of 16 not above the value
            e.let("__out", f.new_bytes()),
            e.let("__div", f.n(1, "u64")),
            f.while_(
                "__cp",
                f.and_(
                    e.mb.operator_ge(e.mb.operator_div(v, e.v("__div")), f.n(16, "u64")),
                    e.mb.operator_lt(e.v("__div"), f.n(1 << 60, "u64")),
                ),
                e.mb.set(e.v("__div"), e.mb.operator_mul(e.v("__div"), f.n(16, "u64"))),
            ),
            f.while_(
                "__cw",
                e.mb.operator_gt(e.v("__div"), f.n(0, "u64")),
                e.let("__d", f.wrap(e.mb.operator_mod(e.mb.operator_div(v, e.v("__div")), f.n(16, "u64")), "u8")),
                f.push(
                    e.v("__out"),
                    e.if_else(
                        e.mb.operator_lt(e.v("__d"), f.u8(10)),
                        e.mb.operator_add(e.v("__d"), f.u8(ord("0"))),
                        e.mb.operator_add(e.v("__d"), f.u8(ord("a") - 10)),
                    ),
                ),
                e.mb.set(e.v("__div"), e.mb.operator_div(e.v("__div"), f.n(16, "u64"))),
            ),
            e.call_m0(e.v("__out"), "move"),
        ),
    )
    return f


def module(e):
    top = [
        e.let("tm", e.import_local("tm", themodel.FILE)),
        e.let("ib", e.import_local("ib", inarybay.FILE)),
        e.let("tml", e.import_local("tml", themodel_llvm.FILE)),
        e.let("ibl", e.import_local("ibl", inarybay_llvm.FILE)),
        e.let("llvm", e.import_local("llvm", themodel_llvm.LLVM_FILE)),
        e.let("values", e.import_local("values", values.FILE)),
    ]
    for prim in ["i32", "u8", "u16", "u64", "usize", "i1"]:
        top.append(e.let("t_" + prim, e.fld(e.v("llvm"), prim)))
    error_lets(e, top)
    fns = functions(e)
    top += [
        e.let("d", e.define()),
        e.option_type_let(),
        e.let("setup_b", e.call_m(e.v("d"), "const_func", e.s(QUAL + ".setup"))),
        *fns.decls,
    ]
    m = Mirror(e, NAME, fns.names)
    stmts = m.run(schema)
    xl = [p("xx", xx(e)), p("loc", loc(e))]

    def host(lib, name, *fields):
        return unwrap_cve_m(e, e.call(e.lower(e.fld(e.v(lib), name)), e.rec(*xl, *fields)))

    headers_ref = e.call(e.fld(e.v("tm"), "ref", "list"), e.call(e.fld(e.v("tm"), "ref", "named"), m.h("Header")))
    blk = [
        e.let("tm", e.lower(e.v("tm"))),
        e.let("ib", e.lower(e.v("ib"))),
        *stmts,
        e.let("g_http", host("tml", "build_h", p("model", e.v(f"{NAME}_m")))),
        e.let("c_http", host("ibl", "build_h", p("schema", e.v(f"{NAME}_s")), p("graph", e.v("g_http")))),
        e.let("headers_r", e.call_m(e.v("g_http"), "list", headers_ref)),
    ]
    exports = [
        p("graph", e.v("g_http")),
        p("codec", e.v("c_http")),
        p("lists", e.rec(p("headers", e.v("headers_r")))),
        p("types", e.rec(*[p(n, e.call_m(e.v("g_http"), "type", m.h(n))) for n in [*m.records, *m.unions]])),
        p("handles", e.rec(*[p(n, m.h(n)) for n in [*m.records, *m.unions]])),
    ]
    cf_impl(
        e,
        top,
        "setup",
        body(
            e,
            *blk,
            ret_m(e, ok_cve(e, unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(e.lower(e.rec(*exports))))))),
        ),
    )
    top.append(e.finish(e.v("d")))
    top.append(e.ret(e.rec(p("setup", e.fld(e.v("setup_b"), "func")))))
    return top
