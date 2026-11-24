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
BUFFER_METHODS = [
    ("push", ["number"], None),
    ("clear", [], None),
    ("pop", [], None),
    ("len", [], "number"),
    ("at", ["number"], "number"),
    ("slice", [], "string"),
]

BUFFER_CAPACITY = 16


class _JsExpressions:
    """Module-level expressions over the js import."""

    def __init__(self, builder):
        self.builder = builder

    def field(self, name):
        return self.builder.field(self.builder.use("js"), name)

    def call(self, kind, *fields):
        return self.builder.call(self.field(kind), self.builder.record(*fields))

    def type_(self, name):
        """A js type by name: a js.atz type, or a binding of this module."""
        if name in ("number", "string", "bool", "void", "undefined", "bigint"):
            return self.field(name)
        return self.builder.use(name)

    def function_type(self, parameters, return_type):
        builder = self.builder
        return self.call(
            "fn",
            builder.entry("params", builder.tuple(*[self.type_(parameter) for parameter in parameters])),
            builder.entry("ret", self.type_(return_type)),
        )

    def constructor_type(self, parameters, return_type):
        builder = self.builder
        return self.call(
            "ctor",
            builder.entry("params", builder.tuple(*[self.type_(parameter) for parameter in parameters])),
            builder.entry("ret", self.type_(return_type)),
        )


def _object(builder, js, top, name, bind, fields, methods):
    """A declared js object type `bind` named `name`: `fields` and `methods` (name, params, result) by js type name."""
    DECLARED.append(bind)
    top.append(builder.let(bind, js.call("object", builder.entry("name", builder.string(name)))))
    top.append(
        js.call(
            "members",
            builder.entry("object", builder.use(bind)),
            builder.entry(
                "fields", builder.record(*[builder.entry(field, js.type_(type_name)) for field, type_name in fields])
            ),
            builder.entry(
                "methods",
                builder.record(
                    *[
                        builder.entry(method, js.function_type(parameters, return_type or "void"))
                        for method, parameters, return_type in methods
                    ]
                ),
            ),
        )
    )


def _global(builder, js, top, bind, name, type_):
    DECLARED.append(bind)
    top.append(
        builder.let(bind, js.call("global_fn", builder.entry("name", builder.string(name)), builder.entry("ty", type_)))
    )


def _platform(builder, js, top):
    """`Uint8Array` (js.atz's), `TextEncoder`, `TextDecoder` and `String` over numbers and bigints."""
    DECLARED.extend(["u8", "u8_new"])
    top.append(builder.let("u8", builder.field(builder.use("js"), "uint8array", "type")))
    top.append(builder.let("u8_new", builder.field(builder.use("js"), "uint8array", "new")))
    _object(builder, js, top, "TextEncoder", "enc_t", [], [("encode", ["string"], "u8")])
    _object(builder, js, top, "TextDecoder", "dec_t", [], [("decode", ["u8"], "string")])
    _global(builder, js, top, "enc_new", "TextEncoder", js.constructor_type([], "enc_t"))
    _global(builder, js, top, "dec_new", "TextDecoder", js.constructor_type([], "dec_t"))
    _global(builder, js, top, "num_text", "String", js.function_type(["number"], "string"))
    _global(builder, js, top, "big_text", "String", js.function_type(["bigint"], "string"))


def _implementation(builder, js, top, bind, name, interface, inner, methods):
    """A js implementation `bind` of the object type `interface` over `inner`, `methods` (name, params, staged body);
    its constructor is `<bind>_make`."""
    top.append(
        builder.let(
            bind,
            js.call(
                "impl",
                builder.entry("name", builder.string(name)),
                builder.entry("object", builder.use(interface)),
                builder.entry("inner", builder.use(inner)),
                builder.entry(
                    "methods",
                    builder.record(
                        *[
                            builder.entry(
                                method,
                                builder.record(
                                    builder.entry(
                                        "params",
                                        builder.tuple(*[builder.string(parameter) for parameter in parameters]),
                                    ),
                                    builder.entry("body", builder.stage(body)),
                                ),
                            )
                            for method, parameters, body in methods
                        ]
                    ),
                ),
            ),
        )
    )
    top.append(builder.let(bind + "_make", js.call("impl_new", builder.entry("ty", builder.use(bind)))))


def _lowered(builder, name):
    return builder.lower(builder.use(name))


def _number(builder, js, value):
    return builder.module_builder.as_(builder.number(value), builder.lower(js.field("number")))


def _buffer(builder, js, declaration, top):
    """The byte buffer: `JsonBuf` (json.atz's buffer methods) implemented over `JsonBytes` (the bytes, the length and
    the decoder its `slice` uses)."""
    _object(builder, js, declaration, "JsonBytes", "bytes_t", [("items", "u8"), ("n", "number"), ("dec", "dec_t")], [])
    _object(builder, js, declaration, "JsonBuf", "buf_t", [], BUFFER_METHODS)
    module_builder = builder.module_builder
    items = builder.field(builder.use("inner"), "items")
    count = builder.field(builder.use("inner"), "n")
    bodies = {
        "push": builder.sequence(
            builder.if_only(
                builder.equal(count, builder.field(items, "length")),
                builder.sequence(
                    builder.let(
                        "grown",
                        builder.call(
                            _lowered(builder, "u8_new"),
                            module_builder.operator_mul(builder.field(items, "length"), _number(builder, js, 2)),
                        ),
                    ),
                    builder.call(
                        builder.field(builder.use("grown"), "set"), builder.tuple(items, _number(builder, js, 0))
                    ),
                    module_builder.set(items, builder.use("grown")),
                ),
            ),
            module_builder.set(builder.call(builder.field(items, "at"), count), builder.use("b")),
            module_builder.set(count, module_builder.operator_add(count, _number(builder, js, 1))),
        ),
        "clear": module_builder.set(count, _number(builder, js, 0)),
        "pop": module_builder.set(count, module_builder.operator_sub(count, _number(builder, js, 1))),
        "len": builder.sequence(builder.return_(count)),
        "at": builder.sequence(builder.return_(builder.call(builder.field(items, "at"), builder.use("i")))),
        "slice": builder.sequence(
            builder.return_(
                builder.call(
                    builder.field(builder.use("inner"), "dec", "decode"),
                    builder.call(builder.field(items, "subarray"), builder.tuple(_number(builder, js, 0), count)),
                )
            )
        ),
    }
    parameters = {"push": ["b"], "at": ["i"]}
    _implementation(
        builder,
        js,
        top,
        "buf",
        "JsonBufImpl",
        "buf_t",
        "bytes_t",
        [(method, parameters.get(method, []), bodies[method]) for method, _, _ in BUFFER_METHODS],
    )


def _buffer_of(builder, items, count, decoded):
    """A byte buffer value over the bytes `items` (a Uint8Array) of which `count` are used, in a body."""
    return builder.module_builder.as_(
        builder.call(
            _lowered(builder, "buf_make"),
            builder.module_builder.as_(
                builder.record(builder.entry("items", items), builder.entry("n", count), builder.entry("dec", decoded)),
                _lowered(builder, "bytes_t"),
            ),
        ),
        _lowered(builder, "buf_t"),
    )


def _events(builder, js, top):
    payload = {"error": "number", "bool": "bool"}
    payload.update({kind: "string" for kind in TEXT_EVENTS})
    DECLARED.append("event_t")
    DECLARED.extend("ev_" + kind for kind in EVENTS)
    top.append(
        builder.let(
            "event_t",
            js.call("tagged", *[builder.entry(kind, js.type_(payload.get(kind, "undefined"))) for kind in EVENTS]),
        )
    )
    for kind in EVENTS:
        top.append(
            builder.let(
                "ev_" + kind,
                js.call(
                    "variant", builder.entry("ty", builder.use("event_t")), builder.entry("key", builder.string(kind))
                ),
            )
        )


def _dependency(builder, js, top, bind, name, parameters, type_, body_, block=True):
    """A function dependency `bind` (declared, then given its body); `block`: made in the declaration block."""
    if block:
        DECLARED.append(bind)
    top.append(
        builder.let(
            bind,
            js.call(
                "func_declare",
                builder.entry("name", builder.string(name)),
                builder.entry("params", builder.tuple(*[builder.string(parameter) for parameter in parameters])),
                builder.entry("ty", type_),
            ),
        )
    )
    top.append(
        builder.let(
            bind,
            js.call("func_impl", builder.entry("dep", builder.use(bind)), builder.entry("body", builder.stage(body_))),
        )
    )


def _parser(builder, js, declaration, top):
    _object(builder, js, declaration, "JsonReader", "reader_t", [("bytes", "u8"), ("pos", "number")], [])
    module_builder = builder.module_builder
    reader = builder.use("r")
    _dependency(
        builder,
        js,
        declaration,
        "read",
        "json_read",
        ["r"],
        js.function_type(["reader_t"], "number"),
        builder.sequence(
            builder.let("b", _number(builder, js, -1)),
            builder.if_only(
                module_builder.operator_lt(builder.field(reader, "pos"), builder.field(reader, "bytes", "length")),
                builder.sequence(
                    module_builder.set(
                        builder.use("b"),
                        builder.call(builder.field(reader, "bytes", "at"), builder.field(reader, "pos")),
                    ),
                    module_builder.set(
                        builder.field(reader, "pos"),
                        module_builder.operator_add(builder.field(reader, "pos"), _number(builder, js, 1)),
                    ),
                ),
            ),
            builder.return_(builder.use("b")),
        ),
    )
    _object(
        builder,
        js,
        declaration,
        "JsonParserState",
        "pstate_t",
        [("ctx", "reader_t"), *[(name, "number") for name in json.REGISTERS], ("data", "buf_t"), ("stack", "buf_t")],
        [],
    )
    _object(builder, js, declaration, "JsonParser", "parser_t", [], [("next", [], "event_t")])
    next_body = builder.sequence(
        builder.return_(
            builder.call(
                builder.field(builder.lower(builder.use("json")), "next"),
                builder.record(
                    builder.entry("int", builder.lower(js.field("number"))),
                    builder.entry("size", builder.lower(js.field("number"))),
                    builder.entry("read", _lowered(builder, "read")),
                    builder.entry(
                        "event",
                        builder.record(*[builder.entry(kind, _lowered(builder, "ev_" + kind)) for kind in EVENTS]),
                    ),
                    builder.entry("p", builder.use("inner")),
                ),
            )
        )
    )
    _implementation(builder, js, top, "parser", "JsonParserImpl", "parser_t", "pstate_t", [("next", [], next_body)])
    initial = [builder.entry("ctx", builder.use("rd"))]
    for name in json.REGISTERS:
        initial.append(builder.entry(name, _number(builder, js, json.UNREAD if name == "c" else 0)))
    for name in ["data", "stack"]:
        initial.append(
            builder.entry(
                name,
                _buffer_of(
                    builder,
                    builder.call(_lowered(builder, "u8_new"), _number(builder, js, BUFFER_CAPACITY)),
                    _number(builder, js, 0),
                    builder.use("dec"),
                ),
            )
        )
    _dependency(
        builder,
        js,
        top,
        "parser_new",
        "json_parser_new",
        ["text"],
        js.function_type(["string"], "parser_t"),
        builder.sequence(
            builder.let("enc", builder.call(_lowered(builder, "enc_new"), builder.tuple())),
            builder.let("dec", builder.call(_lowered(builder, "dec_new"), builder.tuple())),
            builder.let(
                "rd",
                module_builder.as_(
                    builder.record(
                        builder.entry(
                            "bytes", builder.call(builder.field(builder.use("enc"), "encode"), builder.use("text"))
                        ),
                        builder.entry("pos", _number(builder, js, 0)),
                    ),
                    _lowered(builder, "reader_t"),
                ),
            ),
            builder.return_(
                module_builder.as_(
                    builder.call(
                        _lowered(builder, "parser_make"),
                        module_builder.as_(builder.record(*initial), _lowered(builder, "pstate_t")),
                    ),
                    _lowered(builder, "parser_t"),
                )
            ),
        ),
        block=False,
    )


def _writer(builder, js, declaration, top):
    module_builder = builder.module_builder
    _object(
        builder,
        js,
        declaration,
        "JsonWriterState",
        "wstate_t",
        [("ctx", "buf_t"), ("pending", "number"), ("enc", "enc_t"), ("dec", "dec_t")],
        [],
    )
    methods = [(method, parameters, None) for method, parameters, _ in WRITER_PIECES]
    methods += [("int", ["number"], None), ("bigint", ["bigint"], None), ("clear", [], None), ("text", [], "string")]
    _object(builder, js, declaration, "JsonWriter", "writer_t", [], methods)
    _dependency(
        builder,
        js,
        declaration,
        "write",
        "json_write",
        ["buf", "b"],
        js.function_type(["buf_t", "number"], "void"),
        builder.call(builder.field(builder.use("buf"), "push"), builder.use("b")),
    )
    inner = builder.use("inner")

    def piece(kind, extra):
        return builder.call(
            builder.field(builder.lower(builder.use("json")), "write_" + kind),
            builder.record(builder.entry("write", _lowered(builder, "write")), builder.entry("w", inner), *extra),
        )

    def text_piece(kind, text):
        """A piece over a string's UTF-8 bytes, as a byte buffer (json.atz reads its `len()` and `at(i)`)."""
        return builder.sequence(
            builder.let("sb", builder.call(builder.field(inner, "enc", "encode"), text)),
            builder.let(
                "sv",
                _buffer_of(
                    builder, builder.use("sb"), builder.field(builder.use("sb"), "length"), builder.field(inner, "dec")
                ),
            ),
            piece(
                kind,
                [
                    builder.entry("int", builder.lower(js.field("number"))),
                    builder.entry("size", builder.lower(js.field("number"))),
                    builder.entry("s", builder.use("sv")),
                ],
            ),
        )

    bodies = []
    for method, parameters, kind in WRITER_PIECES:
        if not parameters:
            bodies.append((method, [], piece(kind, [])))
        elif parameters == ["bool"]:
            bodies.append((method, ["v"], piece(kind, [builder.entry("value", builder.use("v"))])))
        else:
            bodies.append((method, ["s"], text_piece(kind, builder.use("s"))))
    bodies.append(("int", ["v"], text_piece("number", builder.call(_lowered(builder, "num_text"), builder.use("v")))))
    bodies.append(
        ("bigint", ["v"], text_piece("number", builder.call(_lowered(builder, "big_text"), builder.use("v"))))
    )
    bodies.append(
        (
            "clear",
            [],
            builder.sequence(
                builder.call(builder.field(inner, "ctx", "clear"), builder.tuple()),
                module_builder.set(builder.field(inner, "pending"), _number(builder, js, 0)),
            ),
        )
    )
    bodies.append(
        (
            "text",
            [],
            builder.sequence(builder.return_(builder.call(builder.field(inner, "ctx", "slice"), builder.tuple()))),
        )
    )
    _implementation(builder, js, top, "writer", "JsonWriterImpl", "writer_t", "wstate_t", bodies)
    _dependency(
        builder,
        js,
        top,
        "writer_new",
        "json_writer_new",
        [],
        js.function_type([], "writer_t"),
        builder.sequence(
            builder.let("dec", builder.call(_lowered(builder, "dec_new"), builder.tuple())),
            builder.return_(
                module_builder.as_(
                    builder.call(
                        _lowered(builder, "writer_make"),
                        module_builder.as_(
                            builder.record(
                                builder.entry(
                                    "ctx",
                                    _buffer_of(
                                        builder,
                                        builder.call(
                                            _lowered(builder, "u8_new"), _number(builder, js, BUFFER_CAPACITY)
                                        ),
                                        _number(builder, js, 0),
                                        builder.use("dec"),
                                    ),
                                ),
                                builder.entry("pending", _number(builder, js, 0)),
                                builder.entry("enc", builder.call(_lowered(builder, "enc_new"), builder.tuple())),
                                builder.entry("dec", builder.use("dec")),
                            ),
                            _lowered(builder, "wstate_t"),
                        ),
                    ),
                    _lowered(builder, "writer_t"),
                )
            ),
        ),
        block=False,
    )


# The names the declaration block binds (see `module`).
DECLARED = []


def module(builder):
    """The declarations (types, platform functions and the reader's and sink's dependencies) are made in a block one
    stage up, so that at the module's top they are constants: the implementations' bodies, staged bodies a const
    factory takes, lower them in."""
    js = _JsExpressions(builder)
    DECLARED.clear()
    declaration = [builder.let("js", builder.import_local("js", JS_FILE))]
    top = []
    _platform(builder, js, declaration)
    _buffer(builder, js, declaration, top)
    _events(builder, js, declaration)
    _parser(builder, js, declaration, top)
    _writer(builder, js, declaration, top)
    declaration.append(builder.return_(builder.record(*[builder.entry(name, builder.use(name)) for name in DECLARED])))
    head = [
        builder.let("json", builder.import_local("json", json.FILE)),
        builder.let("js", builder.import_local("js", JS_FILE)),
        builder.let("k", builder.lower(builder.sequence(*declaration))),
        *[builder.let(name, builder.field(builder.use("k"), name)) for name in DECLARED],
    ]
    top = head + top
    top.append(
        builder.return_(
            builder.record(
                builder.entry(
                    "event",
                    builder.record(
                        builder.entry("type", builder.use("event_t")),
                        *[builder.entry(kind, builder.use("ev_" + kind)) for kind in EVENTS]
                    ),
                ),
                builder.entry(
                    "parser",
                    builder.record(
                        builder.entry("type", builder.use("parser_t")), builder.entry("new", builder.use("parser_new"))
                    ),
                ),
                builder.entry(
                    "writer",
                    builder.record(
                        builder.entry("type", builder.use("writer_t")), builder.entry("new", builder.use("writer_new"))
                    ),
                ),
            )
        )
    )
    return top
