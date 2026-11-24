"""editor-json-test.atz: a WASI app checking editor-json.atz's writer (an object of an integer key, a string with
escapes, a nested array and a text copied in) and its reader over the bytes written: the events in order, the
numbers read back, a value skipped, a value copied out, null or a value, a boolean document read and a document
copied back in (the number text conversions need the browser's intrinsics
and are checked by the editor verify scripts); it prints the index of the first failed check (exit status 1).
"""

from ..source_builder import entry
from . import editor_json, wasi_test
from .component import check_utf8
from .editor_json import next_event

# The document written: {"7":[1,-20,"a\"b\\c\n"],"k":{"x":null,"y":true}}
WRITTEN = '{"7":[1,-20,"a\\"b\\\\c\\n"],"k":{"x":null,"y":true}}'
INNER = '{"x":null,"y":true}'


def module(builder):
    def checks(kit):
        use = builder.use

        def json_call(function, *arguments):
            return kit.library_call("json", function, *arguments)

        def text(content):
            """A constant text as a `str`."""
            return kit.str_const(content)

        def byte(text_value, index):
            return builder.module_builder.as_(kit.call_method(text_value, "at", index), kit.lower_use("type_i32"))

        def same(buffer, expected):
            return check_utf8(kit, builder, buffer, expected)

        def write_piece(piece, *arguments):
            return json_call("json_writer_" + piece, use("writer"), *arguments)

        def text_bytes(name, content):
            """Statements binding `name` to new `bytes` holding the constant text `content`."""
            return [
                builder.let(name, kit.call("bytes_new", builder.tuple())),
                kit.call_method(use(name), "extend", text(content)),
            ]

        def event_is(kind, inner=None):
            """1 when the parser's next event is `kind` (and `inner(payload)` holds, when given)."""
            return builder.match_of(
                next_event(kit, builder, use("parser")),
                "event",
                kit.i32(0),
                entry(
                    kind,
                    kit.if_else(inner(use("event")), kit.i32(1), kit.i32(0)) if inner else kit.i32(1),
                ),
            )

        return [
            builder.let("writer", json_call("json_writer_new", kit.call("bytes_new", builder.tuple()))),
            write_piece("object_begin"),
            json_call("json_writer_key_int", use("writer"), kit.i32(7)),
            write_piece("array_begin"),
            write_piece("int", kit.i32(1)),
            write_piece("int", kit.i32(-20)),
            write_piece("string", text('a"b\\c\n')),
            write_piece("array_end"),
            write_piece("key", text("k")),
            write_piece("object_begin"),
            write_piece("key", text("x")),
            write_piece("null"),
            write_piece("key", text("y")),
            *text_bytes("true_text", "true"),
            json_call("json_writer_text", use("writer"), use("true_text")),
            write_piece("object_end"),
            write_piece("object_end"),
            builder.let("buffer", json_call("json_writer_into", use("writer"))),
            *same(use("buffer"), WRITTEN),
            # read back: the events in order
            builder.let("parser", json_call("json_parser_new", use("buffer"))),
            kit.check(kit.not_equal(event_is("object_begin"), builder.number(0))),
            kit.check(
                kit.not_equal(
                    event_is("key", lambda payload: kit.equal(json_call("json_read_int", payload), builder.number(7))),
                    builder.number(0),
                )
            ),
            kit.check(kit.not_equal(event_is("array_begin"), builder.number(0))),
            kit.check(
                kit.not_equal(
                    event_is(
                        "number", lambda payload: kit.equal(json_call("json_read_int", payload), builder.number(1))
                    ),
                    builder.number(0),
                )
            ),
            kit.check(
                kit.not_equal(
                    event_is(
                        "number", lambda payload: kit.equal(json_call("json_read_int", payload), builder.number(-20))
                    ),
                    builder.number(0),
                )
            ),
            kit.check(
                kit.not_equal(
                    event_is("string", lambda payload: kit.equal(builder.field(payload, "len"), builder.number(6))),
                    builder.number(0),
                )
            ),
            kit.check(kit.not_equal(event_is("array_end"), builder.number(0))),
            kit.check(
                kit.not_equal(
                    event_is("key", lambda payload: kit.equal(builder.field(payload, "len"), builder.number(1))),
                    builder.number(0),
                )
            ),
            # the inner object copied out as text, then the document ends
            builder.let("inner", json_call("json_parser_value", use("parser"))),
            *same(use("inner"), INNER),
            kit.check(kit.not_equal(event_is("object_end"), builder.number(0))),
            kit.check(kit.not_equal(event_is("end"), builder.number(0))),
            # a value skipped: the array of the second parse, then the key after it
            builder.let("parser", json_call("json_parser_new", use("buffer"))),
            kit.check(kit.not_equal(event_is("object_begin"), builder.number(0))),
            kit.check(kit.not_equal(event_is("key"), builder.number(0))),
            json_call("json_parser_skip", use("parser")),
            kit.check(
                kit.not_equal(
                    event_is(
                        "key", lambda payload: kit.equal(byte(payload, builder.number(0)), builder.number(ord("k")))
                    ),
                    builder.number(0),
                )
            ),
            # null (nothing) or a value
            *text_bytes("inner_text", INNER),
            builder.let("parser", json_call("json_parser_new", use("inner_text"))),
            kit.check(kit.not_equal(event_is("object_begin"), builder.number(0))),
            kit.check(kit.not_equal(event_is("key"), builder.number(0))),
            builder.let("none_value", json_call("json_parser_value_or_null", use("parser"))),
            kit.check(kit.equal(builder.field(use("none_value"), "len"), builder.number(0))),
            kit.check(kit.not_equal(event_is("key"), builder.number(0))),
            builder.let("some_value", json_call("json_parser_value_or_null", use("parser"))),
            *same(use("some_value"), "true"),
            kit.check(json_call("json_read_bool", use("some_value"))),
            # a text copied back in through a writer
            builder.let("second_writer", json_call("json_writer_new", kit.call("bytes_new", builder.tuple()))),
            json_call("json_writer_text", use("second_writer"), use("buffer")),
            *same(editor_json.written(builder, use("second_writer")), WRITTEN),
        ]

    return wasi_test.module(builder, [("json", editor_json.FILE)], checks)
