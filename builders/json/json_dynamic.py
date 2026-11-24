"""json_dynamic.atz: json.atz over the dynamic target, the one `builtins.define` builds for, so json is parsed
and written on the host at compile time.

- `event`: the union of parse events and its constructors: `end`, `error` (an int code), `null`, `bool` (a bool),
  `number`, `string`, `key` (a `list(ubyte)`), `object_begin`, `object_end`, `array_begin`, `array_end`.
- `reader`: an object reading a `list(ubyte)`: `reader.new({bytes, position})`.
- `parser`: `parser.new(reader)` is a parser over the reader `reader`; `parser.next()` consumes one value or structural
  token and yields its event (`end` at the end of the document and after; `error` once the document is malformed and
  after).
- `writer`: `writer.new(())` collects compact json; `writer.null()`, `writer.bool(value)`, `writer.int(value)`,
  `writer.number(text)`, `writer.string(text)`, `writer.key(text)` (text a `list(ubyte)`), `writer.object_begin()`,
  `writer.object_end()`, `writer.array_begin()`, `writer.array_end()` write one piece each, `writer.clear()` starts over
  and `writer.text()` is what was written, as a string.
- `byte_buffer`: the byte buffer object json.atz's logic works through (`push`, `clear`, `pop`, `length`, `at`,
  `slice`), over a `list(ubyte)` and a length. Bytes are unsigned throughout (`ubyte`); `text` converts to the
  signed bytes `str_from_utf8` takes.

Mutable state across calls lives in an object's fields (a value lowered into a function body is a constant
snapshot). The parser's `next` and the writer's pieces stage json.atz's logic once each, in the methods here.
"""

from ..target_builder import set_function, object_type
from . import json

FILE = "json_dynamic.atz"

EVENTS = json.EVENTS
LIST_EVENTS = ["number", "string", "key"]
INT_EVENTS = ["error"]

WRITER_PIECES = {
    "null": None,
    "bool": "bool",
    "int": "int",
    "number": "bytes",
    "string": "bytes",
    "key": "bytes",
    "object_begin": None,
    "object_end": None,
    "array_begin": None,
    "array_end": None,
}


def _inner_field(builder, field):
    return builder.field(builder.use("inner"), field)


def _argument(builder):
    return builder.use("arg")


def _ubyte(builder):
    return builder.module_builder.builtin("types", "ubyte")


def _bytes_type(builder):
    return builder.list_type(_ubyte(builder))


def _method(builder, out, object_, name, argument_type, return_type, body):
    """A method of `object_`; `return_type` is None for one yielding nothing."""
    return_option_type = (
        builder.option_type_some(return_type) if return_type is not None else builder.option_type_none()
    )
    out.append(
        builder.method_implementation(
            builder.use(object_),
            name,
            argument_type,
            return_option_type,
            builder.module_builder.option_none_type(),
            builder.stage(body),
        )
    )


def _function(builder, out, name, argument_type, return_type, body_):
    """A function of the set, bound as `name` (its value) from `name_definition`; `return_type` is None for one yielding
    nothing."""
    set_function(builder, out, "json_dynamic", name, argument_type, return_type, body_)


def _byte_buffer(builder, top):
    top.append(builder.let("byte_buffer", builder.define_object(builder.use("definer"), "json byte buffer")))
    top.append(
        builder.object_implementation(
            builder.use("byte_buffer"),
            builder.record(
                builder.entry("items", _bytes_type(builder)), builder.entry("count", builder.module_builder.types_int())
            ),
        )
    )
    byte = builder.call_method(_argument(builder), "wrap", _ubyte(builder))
    _method(
        builder,
        top,
        "byte_buffer",
        "push",
        builder.module_builder.types_int(),
        None,
        builder.sequence(
            builder.if_else(
                builder.module_builder.operator_lt(
                    _inner_field(builder, "count"), builder.field(_inner_field(builder, "items"), "len")
                ),
                builder.call_method(
                    _inner_field(builder, "items"), "set", builder.tuple(_inner_field(builder, "count"), byte)
                ),
                builder.push(_inner_field(builder, "items"), byte),
            ),
            builder.module_builder.set(
                _inner_field(builder, "count"),
                builder.module_builder.operator_add(_inner_field(builder, "count"), builder.int_of(1)),
            ),
        ),
    )
    _method(
        builder,
        top,
        "byte_buffer",
        "clear",
        builder.tuple(),
        None,
        builder.module_builder.set(_inner_field(builder, "count"), builder.int_of(0)),
    )
    _method(
        builder,
        top,
        "byte_buffer",
        "pop",
        builder.tuple(),
        None,
        builder.module_builder.set(
            _inner_field(builder, "count"),
            builder.module_builder.operator_sub(_inner_field(builder, "count"), builder.int_of(1)),
        ),
    )
    _method(
        builder,
        top,
        "byte_buffer",
        "length",
        builder.tuple(),
        builder.module_builder.types_int(),
        builder.sequence(builder.return_(_inner_field(builder, "count"))),
    )
    _method(
        builder,
        top,
        "byte_buffer",
        "at",
        builder.module_builder.types_int(),
        builder.module_builder.types_int(),
        builder.sequence(
            builder.return_(
                builder.module_builder.as_(
                    builder.call_method(_inner_field(builder, "items"), "get", _argument(builder)),
                    builder.module_builder.types_int(),
                )
            )
        ),
    )
    _method(
        builder,
        top,
        "byte_buffer",
        "slice",
        builder.tuple(),
        _bytes_type(builder),
        builder.sequence(
            builder.let("out", builder.list_new(_ubyte(builder))),
            builder.let("i", builder.int_of(0)),
            builder.foreach(
                _inner_field(builder, "items"),
                "byte",
                builder.sequence(
                    builder.if_only(
                        builder.module_builder.operator_lt(builder.use("i"), _inner_field(builder, "count")),
                        builder.push(builder.use("out"), builder.use("byte")),
                    ),
                    builder.module_builder.set(
                        builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.int_of(1))
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )


def _byte_buffer_new(builder, items, count):
    return builder.call(
        builder.lower(builder.field(builder.use("byte_buffer"), "new")),
        builder.record(builder.entry("items", items), builder.entry("count", count)),
    )


def _reader(builder, top):
    top.append(builder.let("reader", builder.define_object(builder.use("definer"), "json byte reader")))
    top.append(
        builder.object_implementation(
            builder.use("reader"),
            builder.record(
                builder.entry("bytes", _bytes_type(builder)),
                builder.entry("position", builder.module_builder.types_int()),
            ),
        )
    )
    # read(): the next byte, or -1 at the end.
    _method(
        builder,
        top,
        "reader",
        "read",
        builder.tuple(),
        builder.module_builder.types_int(),
        builder.sequence(
            builder.let("byte", builder.int_of(-1)),
            builder.if_only(
                builder.module_builder.operator_lt(
                    _inner_field(builder, "position"), builder.field(_inner_field(builder, "bytes"), "len")
                ),
                builder.sequence(
                    builder.module_builder.set(
                        builder.use("byte"),
                        builder.module_builder.as_(
                            builder.call_method(
                                _inner_field(builder, "bytes"), "get", _inner_field(builder, "position")
                            ),
                            builder.module_builder.types_int(),
                        ),
                    ),
                    builder.module_builder.set(
                        _inner_field(builder, "position"),
                        builder.module_builder.operator_add(_inner_field(builder, "position"), builder.int_of(1)),
                    ),
                ),
            ),
            builder.return_(builder.use("byte")),
        ),
    )
    # The parser's read op: a function of the reader (json.atz calls `read(parser.context)`).
    _function(
        builder,
        top,
        "read",
        object_type(builder, "reader"),
        builder.module_builder.types_int(),
        builder.sequence(builder.return_(builder.call_method(_argument(builder), "read", builder.tuple()))),
    )


def _events(builder, top):
    top.append(builder.let("event_union", builder.call_method_no_argument(builder.use("definer"), "union")))
    for kind in EVENTS:
        if kind in LIST_EVENTS:
            type_ref = _bytes_type(builder)
        elif kind in INT_EVENTS:
            type_ref = builder.module_builder.types_int()
        elif kind == "bool":
            type_ref = builder.module_builder.types_bool()
        else:
            type_ref = builder.tuple()
        top.append(
            builder.let(
                "event_" + kind,
                builder.call_method(
                    builder.use("event_union"),
                    "variant",
                    builder.record(builder.entry("tag", builder.string(kind)), builder.entry("type_ref", type_ref)),
                ),
            )
        )


def _parser(builder, top):
    fields = [builder.entry("context", object_type(builder, "reader"))]
    for name in json.REGISTERS:
        fields.append(builder.entry(name, builder.module_builder.types_int()))
    fields.append(builder.entry("data", object_type(builder, "byte_buffer")))
    fields.append(builder.entry("stack", object_type(builder, "byte_buffer")))
    top.append(builder.let("parser", builder.define_object(builder.use("definer"), "json parser")))
    top.append(builder.object_implementation(builder.use("parser"), builder.record(*fields)))
    _method(
        builder,
        top,
        "parser",
        "next",
        builder.tuple(),
        object_type(builder, "event_union"),
        builder.sequence(
            builder.return_(
                builder.call(
                    builder.field(builder.lower(builder.use("json")), "next"),
                    builder.record(
                        builder.entry("int", builder.module_builder.types_int()),
                        builder.entry("size", builder.module_builder.types_int()),
                        builder.entry("read", builder.lower(builder.use("read"))),
                        builder.entry(
                            "event",
                            builder.record(
                                *[builder.entry(kind, builder.lower(builder.use("event_" + kind))) for kind in EVENTS]
                            ),
                        ),
                        builder.entry("parser", builder.use("inner")),
                    ),
                )
            )
        ),
    )
    initial = [builder.entry("context", _argument(builder))]
    for name in json.REGISTERS:
        initial.append(builder.entry(name, builder.int_of(json.UNREAD if name == "lookahead" else 0)))
    for name in ["data", "stack"]:
        initial.append(
            builder.entry(name, _byte_buffer_new(builder, builder.list_new(_ubyte(builder)), builder.int_of(0)))
        )
    _function(
        builder,
        top,
        "parser_new",
        object_type(builder, "reader"),
        object_type(builder, "parser"),
        builder.sequence(
            builder.return_(
                builder.call(builder.lower(builder.field(builder.use("parser"), "new")), builder.record(*initial))
            )
        ),
    )


def _writer(builder, top):
    top.append(builder.let("writer", builder.define_object(builder.use("definer"), "json writer")))
    # The fields are what json.atz touches: `context`, passed to the sink (the out buffer), and `pending`.
    top.append(
        builder.object_implementation(
            builder.use("writer"),
            builder.record(
                builder.entry("context", object_type(builder, "byte_buffer")),
                builder.entry("pending", builder.module_builder.types_int()),
            ),
        )
    )
    _function(
        builder,
        top,
        "write",
        builder.tuple(object_type(builder, "byte_buffer"), builder.module_builder.types_int()),
        None,
        builder.call_method(
            builder.module_builder.field(_argument(builder), builder.number(0)),
            "push",
            builder.module_builder.field(_argument(builder), builder.number(1)),
        ),
    )

    def piece(kind, extra):
        return builder.call(
            builder.field(builder.lower(builder.use("json")), "write_" + kind),
            builder.record(
                builder.entry("write", builder.lower(builder.use("write"))),
                builder.entry("writer", builder.use("inner")),
                *extra,
            ),
        )

    for kind, argument in WRITER_PIECES.items():
        if argument is None:
            _method(builder, top, "writer", kind, builder.tuple(), None, piece(kind, []))
        elif argument == "bool":
            _method(
                builder,
                top,
                "writer",
                kind,
                builder.module_builder.types_bool(),
                None,
                piece(kind, [builder.entry("value", _argument(builder))]),
            )
        elif argument == "int":
            extra = [
                builder.entry("value", _argument(builder)),
                builder.entry("int", builder.module_builder.types_int()),
            ]
            _method(builder, top, "writer", kind, builder.module_builder.types_int(), None, piece(kind, extra))
        else:
            # The bytes as a buffer value, bound first: json.atz splices `bytes` wherever it touches them.
            _method(
                builder,
                top,
                "writer",
                kind,
                _bytes_type(builder),
                None,
                builder.sequence(
                    builder.let(
                        "argument_buffer",
                        _byte_buffer_new(builder, _argument(builder), builder.field(_argument(builder), "len")),
                    ),
                    piece(
                        kind,
                        [
                            builder.entry("int", builder.module_builder.types_int()),
                            builder.entry("size", builder.module_builder.types_int()),
                            builder.entry("bytes", builder.use("argument_buffer")),
                        ],
                    ),
                ),
            )
    _method(
        builder,
        top,
        "writer",
        "clear",
        builder.tuple(),
        None,
        builder.sequence(
            builder.call_method(_inner_field(builder, "context"), "clear", builder.tuple()),
            builder.module_builder.set(_inner_field(builder, "pending"), builder.int_of(0)),
        ),
    )
    _method(
        builder,
        top,
        "writer",
        "text",
        builder.tuple(),
        builder.module_builder.types_string(),
        builder.sequence(
            builder.let("signed", builder.list_new(builder.module_builder.types_byte())),
            builder.foreach(
                builder.call_method(_inner_field(builder, "context"), "slice", builder.tuple()),
                "byte",
                builder.push(
                    builder.use("signed"),
                    builder.call_method(builder.use("byte"), "wrap", builder.module_builder.types_byte()),
                ),
            ),
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("signed")),
                    "__string",
                    None,
                    builder.entry("some", builder.use("__string")),
                    builder.entry(
                        "none", builder.module_builder.panic(builder.string("json: the output is not valid UTF-8"))
                    ),
                )
            ),
        ),
    )
    _function(
        builder,
        top,
        "writer_new",
        builder.tuple(),
        object_type(builder, "writer"),
        builder.sequence(
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("writer"), "new")),
                    builder.record(
                        builder.entry(
                            "context", _byte_buffer_new(builder, builder.list_new(_ubyte(builder)), builder.int_of(0))
                        ),
                        builder.entry("pending", builder.int_of(0)),
                    ),
                )
            )
        ),
    )


def module(builder):
    top = []
    top.append(builder.let("json", builder.import_local("json", json.FILE)))
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    _byte_buffer(builder, top)
    _reader(builder, top)
    _events(builder, top)
    _parser(builder, top)
    _writer(builder, top)
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                builder.entry(
                    "event",
                    builder.record(
                        builder.entry("type", object_type(builder, "event_union")),
                        *[builder.entry(kind, builder.use("event_" + kind)) for kind in EVENTS],
                    ),
                ),
                builder.entry(
                    "reader",
                    builder.record(
                        builder.entry("type", object_type(builder, "reader")),
                        builder.entry("new", builder.field(builder.use("reader"), "new")),
                    ),
                ),
                builder.entry(
                    "parser",
                    builder.record(
                        builder.entry("type", object_type(builder, "parser")),
                        builder.entry("new", builder.use("parser_new")),
                    ),
                ),
                builder.entry(
                    "writer",
                    builder.record(
                        builder.entry("type", object_type(builder, "writer")),
                        builder.entry("new", builder.use("writer_new")),
                    ),
                ),
                builder.entry(
                    "byte_buffer",
                    builder.record(
                        builder.entry("type", object_type(builder, "byte_buffer")),
                        builder.entry("new", builder.field(builder.use("byte_buffer"), "new")),
                    ),
                ),
            )
        )
    )
    return top
