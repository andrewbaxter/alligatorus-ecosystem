"""editor-json-test.atz: a WASI app checking editor-json.atz's writer (an object of an integer key, a string with
escapes, a nested array and a text copied in) and its reader over the bytes written: the events in order, the
numbers read back, a value skipped, a value copied out, null or a value, a boolean document read and a document
copied back in (the number text conversions need the browser's intrinsics
and are checked by the editor verify scripts); it prints the index of the first failed check (exit status 1).
"""

from ..eco_mb import entry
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
            return kit.lib("json", function, *arguments)

        def text(content):
            """A constant text as a `str`."""
            return kit.str_const(content)

        def byte(text_value, index):
            return builder.module_builder.as_(kit.m(text_value, "at", index), kit.lo("t_i32"))

        def same(buffer, expected):
            return check_utf8(kit, builder, buffer, expected)

        def write_piece(piece, *arguments):
            return json_call("jw_" + piece, use("w"), *arguments)

        def text_bytes(name, content):
            """Statements binding `name` to new `bytes` holding the constant text `t`."""
            return [
                builder.let(name, kit.call("bytes_new", builder.tuple())),
                kit.m(use(name), "extend", text(content)),
            ]

        def event_is(kind, inner=None):
            """1 when the parser's next event is `kind` (and `inner(payload)` holds, when given)."""
            return builder.match_of(
                next_event(kit, builder, use("p")),
                "ev",
                kit.i32(0),
                entry(
                    kind,
                    kit.if_else(inner(use("ev")), kit.i32(1), kit.i32(0)) if inner else kit.i32(1),
                ),
            )

        return [
            builder.let("w", json_call("jw_new", kit.call("bytes_new", builder.tuple()))),
            write_piece("object_begin"),
            json_call("jw_key_int", use("w"), kit.i32(7)),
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
            *text_bytes("tt", "true"),
            json_call("jw_text", use("w"), use("tt")),
            write_piece("object_end"),
            write_piece("object_end"),
            builder.let("buf", json_call("jw_into", use("w"))),
            *same(use("buf"), WRITTEN),
            # read back: the events in order
            builder.let("p", json_call("jp_new", use("buf"))),
            kit.check(kit.ne(event_is("object_begin"), builder.number(0))),
            kit.check(
                kit.ne(
                    event_is("key", lambda payload: kit.eq(json_call("jr_int", payload), builder.number(7))),
                    builder.number(0),
                )
            ),
            kit.check(kit.ne(event_is("array_begin"), builder.number(0))),
            kit.check(
                kit.ne(
                    event_is("number", lambda payload: kit.eq(json_call("jr_int", payload), builder.number(1))),
                    builder.number(0),
                )
            ),
            kit.check(
                kit.ne(
                    event_is("number", lambda payload: kit.eq(json_call("jr_int", payload), builder.number(-20))),
                    builder.number(0),
                )
            ),
            kit.check(
                kit.ne(
                    event_is("string", lambda payload: kit.eq(builder.field(payload, "len"), builder.number(6))),
                    builder.number(0),
                )
            ),
            kit.check(kit.ne(event_is("array_end"), builder.number(0))),
            kit.check(
                kit.ne(
                    event_is("key", lambda payload: kit.eq(builder.field(payload, "len"), builder.number(1))),
                    builder.number(0),
                )
            ),
            # the inner object copied out as text, then the document ends
            builder.let("inner", json_call("jp_value", use("p"))),
            *same(use("inner"), INNER),
            kit.check(kit.ne(event_is("object_end"), builder.number(0))),
            kit.check(kit.ne(event_is("end"), builder.number(0))),
            # a value skipped: the array of the second parse, then the key after it
            builder.let("p", json_call("jp_new", use("buf"))),
            kit.check(kit.ne(event_is("object_begin"), builder.number(0))),
            kit.check(kit.ne(event_is("key"), builder.number(0))),
            json_call("jp_skip", use("p")),
            kit.check(
                kit.ne(
                    event_is("key", lambda payload: kit.eq(byte(payload, builder.number(0)), builder.number(ord("k")))),
                    builder.number(0),
                )
            ),
            # null (nothing) or a value
            *text_bytes("ti", INNER),
            builder.let("p", json_call("jp_new", use("ti"))),
            kit.check(kit.ne(event_is("object_begin"), builder.number(0))),
            kit.check(kit.ne(event_is("key"), builder.number(0))),
            builder.let("none_v", json_call("jp_value_or_null", use("p"))),
            kit.check(kit.eq(builder.field(use("none_v"), "len"), builder.number(0))),
            kit.check(kit.ne(event_is("key"), builder.number(0))),
            builder.let("some_v", json_call("jp_value_or_null", use("p"))),
            *same(use("some_v"), "true"),
            kit.check(json_call("jr_bool", use("some_v"))),
            # a text copied back in through a writer
            builder.let("w2", json_call("jw_new", kit.call("bytes_new", builder.tuple()))),
            json_call("jw_text", use("w2"), use("buf")),
            *same(editor_json.written(builder, use("w2")), WRITTEN),
        ]

    return wasi_test.module(builder, [("json", editor_json.FILE)], checks)
