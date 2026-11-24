"""editor-json.atz: the editor's JSON over json-llvm.atz (llvm target): a writer owning the `bytes` it appends to and a
parser borrowing the `bytes` it reads (editor-types.atz), the number conversions (text-llvm.atz) and the value-level
helpers the components share.

Writing: `json_writer_new(buffer)` is a writer (owned, json-llvm's `vec_writer`; `json_writer_mut` its borrow, which the
`json_writer_*` take) appending compact JSON to the `bytes` `buffer`, moved into it; the writer keeps them until it
drops: `written(builder, writer)` in the builders is the buffer in place (a borrow, while the writer lives), and
`json_writer_into(writer)` consumes the writer and yields the `bytes` (moved out: no copy). The pieces are
json-llvm's, each with the comma it needs: `json_writer_object_begin(writer)`, `json_writer_key(writer, text)`,
`json_writer_string(writer, text)` (`text` a `str`), `json_writer_int(writer, integer)`, `json_writer_bool(writer,
boolean)`, `json_writer_null(writer)`, `json_writer_array_begin(writer)`, `json_writer_array_end(writer)`,
`json_writer_object_end(writer)`; `json_writer_f64(writer, number_value)` writes an f64 (the shortest text reading back
as `number_value`); `json_writer_key_int(writer, integer)` writes an integer as a key; `json_writer_text(writer,
json_text)` writes the JSON value in the `bytes` `json_text` (parsed and re-emitted: a stored entry into a document).

Reading: `json_parser_new(json_text)` is a parser (owned, json-llvm's `bytes_parser`; `json_parser_mut` its borrow) over
the `bytes` `json_text`, which it holds a shared loan on while it lives; its events (json-llvm's `event`, read with
`match`: `key`, `string` and `number` carry a `str` of the content) come from `json_parser_next(parser)` (`next_event`
in the builders). `json_read_f64(text)` reads a number's text (text-llvm.atz) and `json_read_int(text)` an integer's
(`text` a `str`), `json_read_bool(json_text)` the boolean document in the `bytes` `json_text`;
`json_parser_skip(parser)` skips the value after a key (one event, or a container to its end);
`json_parser_value(parser)` is the value after a key as new `bytes`, and `json_parser_value_or_null(parser)` the same
but empty for `null` (a JSON value's text is never empty). A malformed document traps where read: the editor's documents
are its own.
"""

from ..source_builder import entry
from .component import imports, trap, import_names
from . import component, editor_types
from ..numeric import text_llvm
from ..llvm.kit import Kit, library

FILE = "editor-json.atz"

# json-llvm's writer pieces the components write with (each `json_writer_<piece>`).
PIECES = ["null", "bool", "int", "string", "key", "object_begin", "object_end", "array_begin", "array_end"]

TYPE_EXPORTS = []
EXPORTS = [
    "json_writer_new",
    *["json_writer_" + piece for piece in PIECES],
    "json_writer_f64",
    "json_writer_key_int",
    "json_writer_text",
    "json_writer_into",
    "json_parser_new",
    "json_parser_next",
    "json_read_f64",
    "json_read_int",
    "json_read_bool",
    "json_parser_skip",
    "json_parser_value",
    "json_parser_value_or_null",
]


def next_event(kit, builder, parser):
    """Builders: the next event of the parser `parser` (a `json_parser_type` value or borrow), for a `match`."""
    return kit.library_call("json", "json_parser_next", parser)


def written(builder, writer):
    """Builders: the bytes the writer `writer` (a writer or its borrow) wrote into, in place (its buffer's mutable
    borrow, live while the writer is)."""
    return builder.field(writer, "context")


def expect(kit, builder, parser, kind, *then):
    """Builders: the parser's next event must be `kind` (anything else: a malformed text, a trap); the statements
    `then` follow, seeing the event's payload as `event`."""

    return builder.match_of(
        next_event(kit, builder, parser), "event", component.trap(builder), entry(kind, builder.sequence(*then))
    )


def read_object(kit, builder, json_call, parser, cases):
    """Builders: statements reading the object the parser `parser` is at (its `object_begin` next): for each
    `(key, statements)` of `cases` (`key` a `str` expression), the statements read that key's value (`expect`);
    other keys' values are skipped. `json_call` calls editor-json's functions."""

    def dispatch(remaining):
        if not remaining:
            return json_call("json_parser_skip", parser)
        key, statements = remaining[0]
        return kit.if_else(
            kit.library_call("types", "string_equal", builder.use("event"), key),
            builder.sequence(*statements),
            dispatch(remaining[1:]),
        )

    return [
        expect(kit, builder, parser, "object_begin"),
        kit.loop(
            "fields",
            builder.match_of(
                next_event(kit, builder, parser),
                "event",
                component.trap(builder),
                entry("object_end", kit.break_("fields")),
                entry("key", dispatch(list(cases))),
            ),
        ),
    ]


def read_array(kit, builder, parser, label, kind, *per_element):
    """Builders: statements reading the array the parser is at (its `array_begin` next) whose elements all start
    with the event `kind` (`number`, `string`, `array_begin` or `object_begin`): `per_element` run for each element
    after that event, seeing its payload as `event` (a number's or string's text; a container's is the unit, and they
    read the rest of the element). Another kind of element traps."""

    return [
        expect(kit, builder, parser, "array_begin"),
        kit.loop(
            label,
            builder.match_of(
                next_event(kit, builder, parser),
                "event",
                component.trap(builder),
                entry("array_end", kit.break_(label)),
                entry(kind, builder.sequence(*per_element)),
            ),
        ),
    ]


def module(builder):
    kit = Kit(builder)
    statements = []
    kit.bind(statements)
    imports(
        builder,
        statements,
        ("json", "json-llvm.atz"),
        ("types", editor_types.FILE),
        ("text", text_llvm.FILE),
    )
    import_names(
        builder, statements, "types", ["string_type", "string_of", "bytes_type", "bytes_ref", "bytes_mut", "bytes_new"]
    )
    # the parser holding a shared loan on the bytes it reads, the writer owning the bytes it appends to
    for part in ["type", "mut", "new", "next"]:
        statements.append(
            builder.let("json_parser_" + part, builder.field(builder.field(builder.use("json"), "bytes_parser"), part))
        )
    for part in ["type", "ref", "mut", "new", "into", *PIECES, "number"]:
        statements.append(
            builder.let("json_writer_" + part, builder.field(builder.field(builder.use("json"), "vec_writer"), part))
        )
    use = builder.use

    def parser_next():
        return kit.call("json_parser_next", use("parser"))

    def write_piece(piece, *arguments):
        return kit.call("json_writer_" + piece, use("writer"), *arguments)

    kit.dependency(
        statements,
        "json_writer_f64",
        ["writer", "number_value"],
        ["json_writer_mut", "type_f64"],
        "type_void",
        builder.sequence(
            builder.let("buffer", kit.call("bytes_new", builder.tuple())),
            write_piece(
                "number", kit.library_call("text", "f64_text", kit.mut(use("buffer"), "bytes"), use("number_value"))
            ),
        ),
    )

    # An integer as a key: text-llvm.atz's digits.
    kit.dependency(
        statements,
        "json_writer_key_int",
        ["writer", "integer"],
        ["json_writer_mut", "type_i32"],
        "type_void",
        builder.sequence(
            builder.let("buffer", kit.call("bytes_new", builder.tuple())),
            write_piece("key", kit.library_call("text", "int_text", kit.mut(use("buffer"), "bytes"), use("integer"))),
        ),
    )

    def replay(label):
        """Statements copying the events of the parser `parser` into the writer `writer` up to the end of the value the
        next event starts (a container to its matching end); `end` or `error` trap (a malformed text).
        """
        return [builder.let("depth", kit.i32(0)), *replay_rest(label)]

    def replay_rest(label):
        """Statements copying events into `writer` until `depth` (an i32 binding, the containers open) returns to 0."""
        return [
            kit.loop(
                label,
                builder.match_of(
                    parser_next(),
                    "event",
                    None,
                    entry("end", trap(builder)),
                    entry("error", trap(builder)),
                    entry("null", write_piece("null")),
                    entry("bool", write_piece("bool", use("event"))),
                    entry("number", write_piece("number", use("event"))),
                    entry("string", write_piece("string", use("event"))),
                    entry("key", write_piece("key", use("event"))),
                    entry(
                        "object_begin",
                        builder.sequence(
                            write_piece("object_begin"),
                            builder.module_builder.set(use("depth"), kit.add(use("depth"), builder.number(1))),
                        ),
                    ),
                    entry(
                        "object_end",
                        builder.sequence(
                            write_piece("object_end"),
                            builder.module_builder.set(use("depth"), kit.subtract(use("depth"), builder.number(1))),
                        ),
                    ),
                    entry(
                        "array_begin",
                        builder.sequence(
                            write_piece("array_begin"),
                            builder.module_builder.set(use("depth"), kit.add(use("depth"), builder.number(1))),
                        ),
                    ),
                    entry(
                        "array_end",
                        builder.sequence(
                            write_piece("array_end"),
                            builder.module_builder.set(use("depth"), kit.subtract(use("depth"), builder.number(1))),
                        ),
                    ),
                ),
                kit.if_(kit.less_equal(use("depth"), builder.number(0)), kit.break_(label)),
            ),
        ]

    kit.dependency(
        statements,
        "json_writer_text",
        ["writer", "json_text"],
        ["json_writer_mut", "bytes_ref"],
        "type_void",
        builder.sequence(builder.let("parser", kit.call("json_parser_new", use("json_text"))), *replay("value")),
    )
    kit.dependency(
        statements,
        "json_read_f64",
        ["number_text"],
        ["string_type"],
        "type_f64",
        builder.sequence(
            builder.let("result", kit.f64(0.0)),
            builder.match_of(
                kit.library_call("text", "f64_parse", use("number_text")),
                "parsed",
                None,
                entry("some", builder.module_builder.set(use("result"), use("parsed"))),
                entry("none", trap(builder)),
            ),
            builder.return_(use("result")),
        ),
    )
    # An integer's text (a sign and decimal digits) read here (text-llvm.atz): the editor's ids and counts need no
    # browser; other text is malformed input and traps.
    kit.dependency(
        statements,
        "json_read_int",
        ["number_text"],
        ["string_type"],
        "type_i32",
        builder.sequence(
            builder.let("result", kit.i32(0)),
            builder.match_of(
                kit.library_call("text", "int_parse", use("number_text")),
                "parsed",
                None,
                entry("some", builder.module_builder.set(use("result"), use("parsed"))),
                entry("none", trap(builder)),
            ),
            builder.return_(use("result")),
        ),
    )
    kit.dependency(
        statements,
        "json_read_bool",
        ["json_text"],
        ["bytes_ref"],
        "type_bool",
        builder.sequence(
            builder.let("parser", kit.call("json_parser_new", use("json_text"))),
            builder.let("result", kit.boolean(False)),
            builder.match_of(
                parser_next(), "event", trap(builder), entry("bool", kit.set(use("result"), use("event")))
            ),
            builder.return_(use("result")),
        ),
    )
    kit.dependency(
        statements,
        "json_parser_skip",
        ["parser"],
        ["json_parser_mut"],
        "type_void",
        builder.sequence(
            builder.let("depth", kit.i32(0)),
            kit.loop(
                "skip",
                builder.match_of(
                    parser_next(),
                    "event",
                    None,
                    entry("end", trap(builder)),
                    entry("error", trap(builder)),
                    entry("null", builder.sequence()),
                    entry("bool", builder.sequence()),
                    entry("number", builder.sequence()),
                    entry("string", builder.sequence()),
                    entry("key", builder.sequence()),
                    entry(
                        "object_begin",
                        builder.module_builder.set(use("depth"), kit.add(use("depth"), builder.number(1))),
                    ),
                    entry(
                        "object_end",
                        builder.module_builder.set(use("depth"), kit.subtract(use("depth"), builder.number(1))),
                    ),
                    entry(
                        "array_begin",
                        builder.module_builder.set(use("depth"), kit.add(use("depth"), builder.number(1))),
                    ),
                    entry(
                        "array_end",
                        builder.module_builder.set(use("depth"), kit.subtract(use("depth"), builder.number(1))),
                    ),
                ),
                kit.if_(kit.less_equal(use("depth"), builder.number(0)), kit.break_("skip")),
            ),
        ),
    )
    kit.dependency(
        statements,
        "json_parser_value",
        ["parser"],
        ["json_parser_mut"],
        "bytes_type",
        builder.sequence(
            builder.let("writer", kit.call("json_writer_new", kit.call("bytes_new", builder.tuple()))),
            *replay("value"),
            builder.return_(kit.call("json_writer_into", use("writer"))),
        ),
    )
    # The value's first event decides: `null` is absent (nothing written); anything else is written after its first
    # piece.
    kit.dependency(
        statements,
        "json_parser_value_or_null",
        ["parser"],
        ["json_parser_mut"],
        "bytes_type",
        builder.sequence(
            builder.let("writer", kit.call("json_writer_new", kit.call("bytes_new", builder.tuple()))),
            builder.let("depth", kit.i32(0)),
            builder.match_of(
                parser_next(),
                "event",
                None,
                entry("end", trap(builder)),
                entry("error", trap(builder)),
                entry("null", builder.sequence()),
                entry("bool", write_piece("bool", use("event"))),
                entry("number", write_piece("number", use("event"))),
                entry("string", write_piece("string", use("event"))),
                entry("key", trap(builder)),
                entry(
                    "object_begin",
                    builder.sequence(
                        write_piece("object_begin"), builder.module_builder.set(use("depth"), builder.number(1))
                    ),
                ),
                entry("object_end", trap(builder)),
                entry(
                    "array_begin",
                    builder.sequence(
                        write_piece("array_begin"), builder.module_builder.set(use("depth"), builder.number(1))
                    ),
                ),
                entry("array_end", trap(builder)),
            ),
            kit.if_(kit.greater(use("depth"), builder.number(0)), *replay_rest("rest")),
            builder.return_(kit.call("json_writer_into", use("writer"))),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
