"""json-js.atz: json.atz over the js target (js-es2020.atz): a pull parser and a writer as js code, every function a
js function dependency (defined in a module where it is first used).

- `event`: `{type, end, error, null, bool, number, string, key, object_begin, object_end, array_begin, array_end}`,
  the tagged union of parse events (`error` an int code as a number, `bool` a js bool, `number` the number's text,
  `string` and `key` the decoded text, all as js strings; the others carry nothing) and its constructors.
- `parser`: `{type, new}`; `new(text)` is a parser over the js string `text` (read as its UTF-8 bytes, so the text a
  string or key event yields is always well formed); on a parser `p`, `p.next()` consumes one value or structural
  token and yields its event (`end` at the end of the document and after; `error` once the document is malformed
  and after; the codes are json.atz's).
- `writer`: `{type, new}`; `new()` is a writer collecting compact json; on a writer `w`: `w.null()`, `w.bool(v)`,
  `w.number(s)` (a number's text, a string, written as it is), `w.int(n)` and `w.bigint(n)` (a number or bigint, by js's
  own number text), `w.string(s)`, `w.key(s)` (a key ends with its colon), `w.object_begin()`, `w.object_end()`,
  `w.array_begin()`, `w.array_end()` write one piece each with the comma a value needs; `w.clear()` starts over
  and `w.text()` is what was written, a string.

The parser's and writer's state are declared js objects; their byte buffers are `Uint8Array`s that double when full
(`buf`, json.atz's byte buffer as a js implementation of the object type `JsonBuf`), decoded to strings by a
`TextDecoder` and encoded from strings by a `TextEncoder` (the web platform's, in browsers and node). The parser
and writer are implementations (`js.impl`) of the object types `JsonParser` and `JsonWriter`, so their methods are
called on them.
"""

from . import json

FILE = "json-js.atz"
JS_FILE = "js-es2020.atz"

EVENTS = json.EVENTS
TEXT_EVENTS = ["number", "string", "key"]

# The writer's pieces: the method name, its parameter types (by js type name) and the json.atz piece it stages.
WRITER_PIECES = [
    ("null", [], "null"),
    ("bool", ["bool"], "bool"),
    ("number", ["string"], "number"),
    ("string", ["string"], "string"),
    ("key", ["string"], "key"),
    ("object_begin", [], "object_begin"),
    ("object_end", [], "object_end"),
    ("array_begin", [], "array_begin"),
    ("array_end", [], "array_end"),
]

# The byte buffer's methods: name, parameter types, result type (None: void).
BUF_METHODS = [
    ("push", ["number"], None),
    ("clear", [], None),
    ("pop", [], None),
    ("len", [], "number"),
    ("at", ["number"], "number"),
    ("slice", [], "string"),
]

BUF_CAPACITY = 16


class _Js:
    """Module-level expressions over the js import."""

    def __init__(self, e):
        self.e = e

    def f(self, name):
        return self.e.fld(self.e.v("js"), name)

    def call(self, kind, *fields):
        return self.e.call(self.f(kind), self.e.rec(*fields))

    def ty(self, name):
        """A js type by name: a js.atz type, or a binding of this module."""
        if name in ("number", "string", "bool", "void", "undefined", "bigint"):
            return self.f(name)
        return self.e.v(name)

    def fn(self, params, ret):
        e = self.e
        return self.call("fn", e.p("params", e.tup(*[self.ty(x) for x in params])), e.p("ret", self.ty(ret)))

    def ctor(self, params, ret):
        e = self.e
        return self.call("ctor", e.p("params", e.tup(*[self.ty(x) for x in params])), e.p("ret", self.ty(ret)))


def _object(e, js, top, name, bind, fields, methods):
    """A declared js object type `bind` named `name`: `fields` and `methods` (name, params, result) by js type name."""
    DECLARED.append(bind)
    top.append(e.let(bind, js.call("object", e.p("name", e.s(name)))))
    top.append(
        js.call(
            "members",
            e.p("object", e.v(bind)),
            e.p("fields", e.rec(*[e.p(f, js.ty(t_)) for f, t_ in fields])),
            e.p("methods", e.rec(*[e.p(m, js.fn(ps, r or "void")) for m, ps, r in methods])),
        )
    )


def _global(e, js, top, bind, name, ty_):
    DECLARED.append(bind)
    top.append(e.let(bind, js.call("global_fn", e.p("name", e.s(name)), e.p("ty", ty_))))


def _platform(e, js, top):
    """`Uint8Array` (js.atz's), `TextEncoder`, `TextDecoder` and `String` over numbers and bigints."""
    DECLARED.extend(["u8", "u8_new"])
    top.append(e.let("u8", e.fld(e.v("js"), "uint8array", "type")))
    top.append(e.let("u8_new", e.fld(e.v("js"), "uint8array", "new")))
    _object(e, js, top, "TextEncoder", "enc_t", [], [("encode", ["string"], "u8")])
    _object(e, js, top, "TextDecoder", "dec_t", [], [("decode", ["u8"], "string")])
    _global(e, js, top, "enc_new", "TextEncoder", js.ctor([], "enc_t"))
    _global(e, js, top, "dec_new", "TextDecoder", js.ctor([], "dec_t"))
    _global(e, js, top, "num_text", "String", js.fn(["number"], "string"))
    _global(e, js, top, "big_text", "String", js.fn(["bigint"], "string"))


def _impl(e, js, top, bind, name, iface, inner, methods):
    """A js implementation `bind` of the object type `iface` over `inner`, `methods` (name, params, staged body); its
    constructor is `<bind>_make`."""
    top.append(
        e.let(
            bind,
            js.call(
                "impl",
                e.p("name", e.s(name)),
                e.p("object", e.v(iface)),
                e.p("inner", e.v(inner)),
                e.p(
                    "methods",
                    e.rec(
                        *[
                            e.p(m, e.rec(e.p("params", e.tup(*[e.s(x) for x in params])), e.p("body", e.stage(b))))
                            for m, params, b in methods
                        ]
                    ),
                ),
            ),
        )
    )
    top.append(e.let(bind + "_make", js.call("impl_new", e.p("ty", e.v(bind)))))


def _lo(e, name):
    return e.lower(e.v(name))


def _num(e, js, value):
    return e.mb.as_(e.n(value), e.lower(js.f("number")))


def _buf(e, js, decl, top):
    """The byte buffer: `JsonBuf` (json.atz's buffer methods) implemented over `JsonBytes` (the bytes, the length and
    the decoder its `slice` uses)."""
    _object(e, js, decl, "JsonBytes", "bytes_t", [("items", "u8"), ("n", "number"), ("dec", "dec_t")], [])
    _object(e, js, decl, "JsonBuf", "buf_t", [], BUF_METHODS)
    mb = e.mb
    items = e.fld(e.v("inner"), "items")
    n = e.fld(e.v("inner"), "n")
    bodies = {
        "push": e.seq(
            e.if_only(
                e.eq(n, e.fld(items, "length")),
                e.seq(
                    e.let("grown", e.call(_lo(e, "u8_new"), mb.operator_mul(e.fld(items, "length"), _num(e, js, 2)))),
                    e.call(e.fld(e.v("grown"), "set"), e.tup(items, _num(e, js, 0))),
                    mb.set(items, e.v("grown")),
                ),
            ),
            mb.set(e.call(e.fld(items, "at"), n), e.v("b")),
            mb.set(n, mb.operator_add(n, _num(e, js, 1))),
        ),
        "clear": mb.set(n, _num(e, js, 0)),
        "pop": mb.set(n, mb.operator_sub(n, _num(e, js, 1))),
        "len": e.seq(e.ret(n)),
        "at": e.seq(e.ret(e.call(e.fld(items, "at"), e.v("i")))),
        "slice": e.seq(
            e.ret(
                e.call(
                    e.fld(e.v("inner"), "dec", "decode"),
                    e.call(e.fld(items, "subarray"), e.tup(_num(e, js, 0), n)),
                )
            )
        ),
    }
    params = {"push": ["b"], "at": ["i"]}
    _impl(
        e,
        js,
        top,
        "buf",
        "JsonBufImpl",
        "buf_t",
        "bytes_t",
        [(m, params.get(m, []), bodies[m]) for m, _, _ in BUF_METHODS],
    )


def _buf_of(e, items, n, dec):
    """A byte buffer value over the bytes `items` (a Uint8Array) of which `n` are used, in a body."""
    return e.mb.as_(
        e.call(
            _lo(e, "buf_make"),
            e.mb.as_(e.rec(e.p("items", items), e.p("n", n), e.p("dec", dec)), _lo(e, "bytes_t")),
        ),
        _lo(e, "buf_t"),
    )


def _events(e, js, top):
    payload = {"error": "number", "bool": "bool"}
    payload.update({k: "string" for k in TEXT_EVENTS})
    DECLARED.append("event_t")
    DECLARED.extend("ev_" + k for k in EVENTS)
    top.append(
        e.let(
            "event_t",
            js.call("tagged", *[e.p(k, js.ty(payload.get(k, "undefined"))) for k in EVENTS]),
        )
    )
    for k in EVENTS:
        top.append(e.let("ev_" + k, js.call("variant", e.p("ty", e.v("event_t")), e.p("key", e.s(k)))))


def _dep(e, js, top, bind, name, params, ty_, body_, block=True):
    """A function dependency `bind` (declared, then given its body); `block`: made in the declaration block."""
    if block:
        DECLARED.append(bind)
    top.append(
        e.let(
            bind,
            js.call(
                "func_declare", e.p("name", e.s(name)), e.p("params", e.tup(*[e.s(x) for x in params])), e.p("ty", ty_)
            ),
        )
    )
    top.append(e.let(bind, js.call("func_impl", e.p("dep", e.v(bind)), e.p("body", e.stage(body_)))))


def _parser(e, js, decl, top):
    _object(e, js, decl, "JsonReader", "reader_t", [("bytes", "u8"), ("pos", "number")], [])
    mb = e.mb
    r = e.v("r")
    _dep(
        e,
        js,
        decl,
        "read",
        "json_read",
        ["r"],
        js.fn(["reader_t"], "number"),
        e.seq(
            e.let("b", _num(e, js, -1)),
            e.if_only(
                mb.operator_lt(e.fld(r, "pos"), e.fld(r, "bytes", "length")),
                e.seq(
                    mb.set(e.v("b"), e.call(e.fld(r, "bytes", "at"), e.fld(r, "pos"))),
                    mb.set(e.fld(r, "pos"), mb.operator_add(e.fld(r, "pos"), _num(e, js, 1))),
                ),
            ),
            e.ret(e.v("b")),
        ),
    )
    _object(
        e,
        js,
        decl,
        "JsonParserState",
        "pstate_t",
        [("ctx", "reader_t"), *[(name, "number") for name in json.REGISTERS], ("data", "buf_t"), ("stack", "buf_t")],
        [],
    )
    _object(e, js, decl, "JsonParser", "parser_t", [], [("next", [], "event_t")])
    next_body = e.seq(
        e.ret(
            e.call(
                e.fld(e.lower(e.v("json")), "next"),
                e.rec(
                    e.p("int", e.lower(js.f("number"))),
                    e.p("size", e.lower(js.f("number"))),
                    e.p("read", _lo(e, "read")),
                    e.p("event", e.rec(*[e.p(k, _lo(e, "ev_" + k)) for k in EVENTS])),
                    e.p("p", e.v("inner")),
                ),
            )
        )
    )
    _impl(e, js, top, "parser", "JsonParserImpl", "parser_t", "pstate_t", [("next", [], next_body)])
    init = [e.p("ctx", e.v("rd"))]
    for name in json.REGISTERS:
        init.append(e.p(name, _num(e, js, json.UNREAD if name == "c" else 0)))
    for name in ["data", "stack"]:
        init.append(
            e.p(name, _buf_of(e, e.call(_lo(e, "u8_new"), _num(e, js, BUF_CAPACITY)), _num(e, js, 0), e.v("dec")))
        )
    _dep(
        e,
        js,
        top,
        "parser_new",
        "json_parser_new",
        ["text"],
        js.fn(["string"], "parser_t"),
        e.seq(
            e.let("enc", e.call(_lo(e, "enc_new"), e.tup())),
            e.let("dec", e.call(_lo(e, "dec_new"), e.tup())),
            e.let(
                "rd",
                mb.as_(
                    e.rec(e.p("bytes", e.call(e.fld(e.v("enc"), "encode"), e.v("text"))), e.p("pos", _num(e, js, 0))),
                    _lo(e, "reader_t"),
                ),
            ),
            e.ret(mb.as_(e.call(_lo(e, "parser_make"), mb.as_(e.rec(*init), _lo(e, "pstate_t"))), _lo(e, "parser_t"))),
        ),
        block=False,
    )


def _writer(e, js, decl, top):
    mb = e.mb
    _object(
        e,
        js,
        decl,
        "JsonWriterState",
        "wstate_t",
        [("ctx", "buf_t"), ("pending", "number"), ("enc", "enc_t"), ("dec", "dec_t")],
        [],
    )
    methods = [(m, ps, None) for m, ps, _ in WRITER_PIECES]
    methods += [("int", ["number"], None), ("bigint", ["bigint"], None), ("clear", [], None), ("text", [], "string")]
    _object(e, js, decl, "JsonWriter", "writer_t", [], methods)
    _dep(
        e,
        js,
        decl,
        "write",
        "json_write",
        ["buf", "b"],
        js.fn(["buf_t", "number"], "void"),
        e.call(e.fld(e.v("buf"), "push"), e.v("b")),
    )
    w = e.v("inner")

    def piece(kind, extra):
        return e.call(
            e.fld(e.lower(e.v("json")), "write_" + kind),
            e.rec(e.p("write", _lo(e, "write")), e.p("w", w), *extra),
        )

    def text_piece(kind, text):
        """A piece over a string's UTF-8 bytes, as a byte buffer (json.atz reads its `len()` and `at(i)`)."""
        return e.seq(
            e.let("sb", e.call(e.fld(w, "enc", "encode"), text)),
            e.let("sv", _buf_of(e, e.v("sb"), e.fld(e.v("sb"), "length"), e.fld(w, "dec"))),
            piece(
                kind,
                [e.p("int", e.lower(js.f("number"))), e.p("size", e.lower(js.f("number"))), e.p("s", e.v("sv"))],
            ),
        )

    bodies = []
    for m, ps, kind in WRITER_PIECES:
        if not ps:
            bodies.append((m, [], piece(kind, [])))
        elif ps == ["bool"]:
            bodies.append((m, ["v"], piece(kind, [e.p("value", e.v("v"))])))
        else:
            bodies.append((m, ["s"], text_piece(kind, e.v("s"))))
    bodies.append(("int", ["v"], text_piece("number", e.call(_lo(e, "num_text"), e.v("v")))))
    bodies.append(("bigint", ["v"], text_piece("number", e.call(_lo(e, "big_text"), e.v("v")))))
    bodies.append(
        (
            "clear",
            [],
            e.seq(e.call(e.fld(w, "ctx", "clear"), e.tup()), mb.set(e.fld(w, "pending"), _num(e, js, 0))),
        )
    )
    bodies.append(("text", [], e.seq(e.ret(e.call(e.fld(w, "ctx", "slice"), e.tup())))))
    _impl(e, js, top, "writer", "JsonWriterImpl", "writer_t", "wstate_t", bodies)
    _dep(
        e,
        js,
        top,
        "writer_new",
        "json_writer_new",
        [],
        js.fn([], "writer_t"),
        e.seq(
            e.let("dec", e.call(_lo(e, "dec_new"), e.tup())),
            e.ret(
                mb.as_(
                    e.call(
                        _lo(e, "writer_make"),
                        mb.as_(
                            e.rec(
                                e.p(
                                    "ctx",
                                    _buf_of(
                                        e,
                                        e.call(_lo(e, "u8_new"), _num(e, js, BUF_CAPACITY)),
                                        _num(e, js, 0),
                                        e.v("dec"),
                                    ),
                                ),
                                e.p("pending", _num(e, js, 0)),
                                e.p("enc", e.call(_lo(e, "enc_new"), e.tup())),
                                e.p("dec", e.v("dec")),
                            ),
                            _lo(e, "wstate_t"),
                        ),
                    ),
                    _lo(e, "writer_t"),
                )
            ),
        ),
        block=False,
    )


# The names the declaration block binds (see `module`).
DECLARED = []


def module(e):
    """The declarations (types, platform functions and the reader's and sink's dependencies) are made in a block one
    stage up, so that at the module's top they are constants: the implementations' bodies, staged bodies a const
    factory takes, lower them in."""
    js = _Js(e)
    DECLARED.clear()
    decl = [e.let("js", e.import_local("js", JS_FILE))]
    top = []
    _platform(e, js, decl)
    _buf(e, js, decl, top)
    _events(e, js, decl)
    _parser(e, js, decl, top)
    _writer(e, js, decl, top)
    decl.append(e.ret(e.rec(*[e.p(name, e.v(name)) for name in DECLARED])))
    head = [
        e.let("json", e.import_local("json", json.FILE)),
        e.let("js", e.import_local("js", JS_FILE)),
        e.let("k", e.lower(e.seq(*decl))),
        *[e.let(name, e.fld(e.v("k"), name)) for name in DECLARED],
    ]
    top = head + top
    top.append(
        e.ret(
            e.rec(
                e.p("event", e.rec(e.p("type", e.v("event_t")), *[e.p(k, e.v("ev_" + k)) for k in EVENTS])),
                e.p("parser", e.rec(e.p("type", e.v("parser_t")), e.p("new", e.v("parser_new")))),
                e.p("writer", e.rec(e.p("type", e.v("writer_t")), e.p("new", e.v("writer_new")))),
            )
        )
    )
    return top
