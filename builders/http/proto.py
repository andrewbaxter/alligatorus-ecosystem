"""http-proto.atz: the HTTP/1.1 message framing (RFC 9112) that is structured text, as an inarybay.atz schema over a
themodel.atz model, generated for the llvm target (inarybay-llvm.atz): the constant function `setup(())` builds the
model, the schema, the graph (themodel-llvm) and the codec (inarybay-llvm) in its body and yields them as constants,
`{graph, codec, types, variants, handles, lists}` (`types` the llvm type of each model type by name, `variants` the
variant handles `HeaderLine_End` and `HeaderLine_Field`, `handles` each model type's handle by name, `lists` the
vecinfo `lines` of `list(HeaderLine)`). Bodies are not
here: a message body is bytes framed by what the head says (http.atz streams it); the chunk framing's size line is.

Scopes (each reads and writes; strings are byte vecs, as themodel-llvm has them):
- `request`: `Request{method, target, version, headers: list(HeaderLine)}`: the request line (three tokens separated
  by one space, ended by CRLF) and the header lines up to and including the empty line that ends them;
- `response`: `Response{version, status: u16, reason, headers}`: the status line (the status three digits), then the
  header lines;
- `trailers`: `Trailers{headers}`: header lines alone (what follows a chunked body's last chunk);
- `chunk`: `ChunkHead{size: u64}`: a chunk's size line, hexadecimal digits (an extension after `;` is dropped when
  read, never written) ended by CRLF.
A header line is `HeaderLine`, a union on its first byte: `End` (CR, then the LF: the empty line, its payload the
empty `EndOfHeaders`) or `Field` (`Header{name, value}`: the first byte put back onto the name, which runs to the
`:`, then the value to the CRLF with its surrounding spaces and tabs dropped, written after one space); a list of them ends with the one `End`
(inarybay_network.header_lines, the dynamic test's schema, unpresented). Reading and writing refuse a name holding
whitespace, `:`, CR or LF (writing an empty one too) and a value holding CR or LF (header injection), a status outside 100..999 and a
chunk size with no digits read; the node functions' failures are the codec's `custom` error. The functions making
text make it with the codec's byte vec constructor (inarybay-llvm's argument record).
"""

from ..eco_mb import p
from ..model import inarybay, inarybay_llvm, themodel, themodel_llvm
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
# the bytes a header name never holds
NAME_FORBIDDEN = b":\r\n \t"
MAX_HEX_DIGITS = 16

# model type name -> the fields http.atz reaches (for the docs: what `types` holds)
MODEL_TYPES = ["Request", "Response", "Trailers", "ChunkHead", "Header", "HeaderLine", "EndOfHeaders"]
VARIANTS = [("HeaderLine", "End"), ("HeaderLine", "Field")]


def _delimited_string(m, scope, id_, delimiter):
    b = scope.serial().delimited_bytes(f"{id_}_bytes", delimiter)
    return scope.string_utf8(id_, b.output()).output()


def _struct(m, scope, id_, type_name, fields):
    obj = scope.object(id_, type_name)
    scope.rust_root(obj.output())
    for name, port in fields:
        m.connect(port, obj.field(name))


def schema(m):
    s = m.scope("request", "request")
    _struct(
        m,
        s,
        "request_obj",
        "Request",
        [
            ("method", _delimited_string(m, s, "method", SP)),
            ("target", _delimited_string(m, s, "target", SP)),
            ("version", _delimited_string(m, s, "request_version", CRLF)),
            ("headers", header_lines(m, s, "request_headers", False)),
        ],
    )
    s = m.scope("response", "response")
    version = _delimited_string(m, s, "response_version", SP)
    status_raw = s.serial().delimited_bytes("status_raw", SP)
    status = s.custom("status", "u16", "status_read", "status_write")
    m.connect(status_raw.output(), status.input("raw"))
    _struct(
        m,
        s,
        "response_obj",
        "Response",
        [
            ("version", version),
            ("status", status.output()),
            ("reason", _delimited_string(m, s, "reason", CRLF)),
            ("headers", header_lines(m, s, "response_headers", False)),
        ],
    )
    s = m.scope("trailers", "trailers")
    _struct(m, s, "trailers_obj", "Trailers", [("headers", header_lines(m, s, "trailer_headers", False))])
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

    def hex_value(self, x, var):
        """Statements: `var` bound to the value of the hex digit `x`, or -1."""
        e = self.e

        def between(lo_, hi_, base):
            return e.if_only(
                self.and_(e.mb.operator_ge(x, self.u8(ord(lo_))), e.mb.operator_le(x, self.u8(ord(hi_)))),
                e.mb.set(e.v(var), e.mb.operator_sub(self.wrap(x, "i32"), self.i32(ord(lo_) - base))),
            )

        return [e.let(var, self.i32(-1)), between("0", "9", 0), between("a", "f", 10), between("A", "F", 10)]


def functions(e):
    f = Fns(e, QUAL)
    s, v, cx = f.arg("inputs"), f.arg("value"), f.arg("context")
    bad_name = "header names must be non-empty tokens (no whitespace, ':', CR or LF)"
    # a header name: its first byte (the line's tag) put back before the rest
    f.func(
        "header_name_read",
        READ,
        f.valued(
            "__m",
            e.let("__out", f.new_bytes()),
            f.push(e.v("__out"), e.mb.field(s, e.n(0))),
            e.let("__rest", e.mb.field(s, e.n(1))),
            f.copy_range("__out", e.v("__rest"), "__nr", f.usize(0), f.len_(e.v("__rest"))),
            # a name is a token: whitespace before the colon is refused (RFC 9112 5.1), as are CR and LF
            f.for_range(
                "__nv",
                "__i",
                f.usize(0),
                f.len_(e.v("__out")),
                e.if_only(f.any_of(f.at(e.v("__out"), e.v("__i")), NAME_FORBIDDEN), f.throw(bad_name)),
            ),
            e.call_m0(e.v("__out"), "move"),
        ),
    )
    f.func(
        "header_name_write",
        WRITE,
        f.valued(
            "__m",
            e.if_only(e.eq(f.len_(v), f.usize(0)), f.throw(bad_name)),
            f.for_range(
                "__nc",
                "__i",
                f.usize(0),
                f.len_(v),
                e.if_only(f.any_of(f.at(v, e.v("__i")), NAME_FORBIDDEN), f.throw(bad_name)),
            ),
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
            f.for_range(
                "__vc",
                "__i",
                f.usize(0),
                f.len_(v),
                e.if_only(f.any_of(f.at(v, e.v("__i")), CRLF), f.throw("header values must not hold CR or LF")),
            ),
            # one space after the colon, as messages are conventionally written (reading drops it)
            e.let("__out", f.new_bytes()),
            f.push(e.v("__out"), f.u8(ord(" "))),
            f.copy_range("__out", v, "__vw", f.usize(0), f.len_(v)),
            e.call_m0(e.v("__out"), "move"),
        ),
    )
    # the empty line ends the header lines
    f.func(f"{NAME}_line_is_end", DERIVE, e.match_of(cx, "__o", f.false(), p("End", f.true())))
    # a status: three digits
    f.func(
        "status_read",
        READ,
        f.valued(
            "__m",
            e.if_only(e.not_(e.eq(f.len_(s), f.usize(3))), f.throw("a status is three digits")),
            e.let("__n", f.n(0, "u16")),
            f.for_range(
                "__sd",
                "__i",
                f.usize(0),
                f.usize(3),
                e.let("__d", f.at(s, e.v("__i"))),
                e.if_only(e.not_(f.is_digit(e.v("__d"))), f.throw("a status is three digits")),
                e.mb.set(
                    e.v("__n"),
                    e.mb.operator_add(
                        e.mb.operator_mul(e.v("__n"), f.n(10, "u16")),
                        e.mb.operator_sub(f.wrap(e.v("__d"), "u16"), f.n(ord("0"), "u16")),
                    ),
                ),
            ),
            e.v("__n"),
        ),
    )
    f.func(
        "status_write",
        WRITE,
        f.valued(
            "__m",
            e.if_only(
                f.or_(e.mb.operator_lt(v, f.n(100, "u16")), e.mb.operator_gt(v, f.n(999, "u16"))),
                f.throw("a status is 100 to 999"),
            ),
            e.let("__out", f.new_bytes()),
            f.push(
                e.v("__out"),
                f.wrap(e.mb.operator_add(e.mb.operator_div(v, f.n(100, "u16")), f.n(ord("0"), "u16")), "u8"),
            ),
            f.push(
                e.v("__out"),
                f.wrap(
                    e.mb.operator_add(
                        e.mb.operator_mod(e.mb.operator_div(v, f.n(10, "u16")), f.n(10, "u16")), f.n(ord("0"), "u16")
                    ),
                    "u8",
                ),
            ),
            f.push(
                e.v("__out"),
                f.wrap(e.mb.operator_add(e.mb.operator_mod(v, f.n(10, "u16")), f.n(ord("0"), "u16")), "u8"),
            ),
            e.call_m0(e.v("__out"), "move"),
        ),
    )
    # a chunk size line: hex digits up to an extension (`;`) or the end; too many digits do not fit a u64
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
                f.and_(e.mb.operator_lt(e.v("__i"), f.len_(s)), e.not_(e.eq(f.at(s, e.v("__i")), f.u8(ord(";"))))),
                *f.hex_value(f.at(s, e.v("__i")), "__d"),
                e.if_only(e.mb.operator_lt(e.v("__d"), f.i32(0)), f.throw("a chunk size is hexadecimal digits")),
                e.if_only(e.eq(e.v("__digits"), f.i32(MAX_HEX_DIGITS)), f.throw("a chunk size does not fit 64 bits")),
                e.mb.set(
                    e.v("__n"),
                    e.mb.operator_add(e.mb.operator_mul(e.v("__n"), f.n(16, "u64")), f.wrap(e.v("__d"), "u64")),
                ),
                f.incr("__digits"),
                f.incr("__i"),
            ),
            e.if_only(e.eq(e.v("__digits"), f.i32(0)), f.throw("a chunk size is hexadecimal digits")),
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

    lines_ref = e.call(e.fld(e.v("tm"), "ref", "list"), e.call(e.fld(e.v("tm"), "ref", "named"), m.h("HeaderLine")))
    blk = [
        e.let("tm", e.lower(e.v("tm"))),
        e.let("ib", e.lower(e.v("ib"))),
        *stmts,
        e.let("g_http", host("tml", "build_h", p("model", e.v(f"{NAME}_m")))),
        e.let("c_http", host("ibl", "build_h", p("schema", e.v(f"{NAME}_s")), p("graph", e.v("g_http")))),
        e.let("lines_r", e.call_m(e.v("g_http"), "list", lines_ref)),
    ]
    exports = [
        p("graph", e.v("g_http")),
        p("codec", e.v("c_http")),
        p("lists", e.rec(p("lines", e.v("lines_r")))),
        p("types", e.rec(*[p(n, e.call_m(e.v("g_http"), "type", m.h(n))) for n in [*m.records, *m.unions]])),
        p(
            "variants",
            e.rec(*[p(f"{u}_{vn}", e.v(f"{NAME}_v_{u}_{vn}")) for u, vs in m.unions.items() for vn, _ in vs]),
        ),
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
