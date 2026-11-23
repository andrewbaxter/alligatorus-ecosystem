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
    def checks(k):
        v = builder.use

        def J(f, *args):
            return k.lib("json", f, *args)

        def text(t):
            """A constant text as a `str`."""
            return k.str_const(t)

        def byte(s, q):
            return builder.module_builder.as_(k.m(s, "at", q), k.lo("t_i32"))

        def same(buf, t):
            return check_utf8(k, builder, buf, t)

        def W(piece, *args):
            return J("jw_" + piece, v("w"), *args)

        def text_bytes(name, t):
            """Statements binding `name` to new `bytes` holding the constant text `t`."""
            return [builder.let(name, k.call("bytes_new", builder.tuple())), k.m(v(name), "extend", text(t))]

        def ev_is(kind, inner=None):
            """1 when the parser's next event is `kind` (and `inner(payload)` holds, when given)."""
            return builder.match_of(
                next_event(k, builder, v("p")),
                "ev",
                k.i32(0),
                entry(
                    kind,
                    k.if_else(inner(v("ev")), k.i32(1), k.i32(0)) if inner else k.i32(1),
                ),
            )

        return [
            builder.let("w", J("jw_new", k.call("bytes_new", builder.tuple()))),
            W("object_begin"),
            J("jw_key_int", v("w"), k.i32(7)),
            W("array_begin"),
            W("int", k.i32(1)),
            W("int", k.i32(-20)),
            W("string", text('a"b\\c\n')),
            W("array_end"),
            W("key", text("k")),
            W("object_begin"),
            W("key", text("x")),
            W("null"),
            W("key", text("y")),
            *text_bytes("tt", "true"),
            J("jw_text", v("w"), v("tt")),
            W("object_end"),
            W("object_end"),
            builder.let("buf", J("jw_into", v("w"))),
            *same(v("buf"), WRITTEN),
            # read back: the events in order
            builder.let("p", J("jp_new", v("buf"))),
            k.check(k.ne(ev_is("object_begin"), builder.number(0))),
            k.check(k.ne(ev_is("key", lambda s: k.eq(J("jr_int", s), builder.number(7))), builder.number(0))),
            k.check(k.ne(ev_is("array_begin"), builder.number(0))),
            k.check(k.ne(ev_is("number", lambda s: k.eq(J("jr_int", s), builder.number(1))), builder.number(0))),
            k.check(k.ne(ev_is("number", lambda s: k.eq(J("jr_int", s), builder.number(-20))), builder.number(0))),
            k.check(
                k.ne(ev_is("string", lambda s: k.eq(builder.field(s, "len"), builder.number(6))), builder.number(0))
            ),
            k.check(k.ne(ev_is("array_end"), builder.number(0))),
            k.check(k.ne(ev_is("key", lambda s: k.eq(builder.field(s, "len"), builder.number(1))), builder.number(0))),
            # the inner object copied out as text, then the document ends
            builder.let("inner", J("jp_value", v("p"))),
            *same(v("inner"), INNER),
            k.check(k.ne(ev_is("object_end"), builder.number(0))),
            k.check(k.ne(ev_is("end"), builder.number(0))),
            # a value skipped: the array of the second parse, then the key after it
            builder.let("p", J("jp_new", v("buf"))),
            k.check(k.ne(ev_is("object_begin"), builder.number(0))),
            k.check(k.ne(ev_is("key"), builder.number(0))),
            J("jp_skip", v("p")),
            k.check(
                k.ne(
                    ev_is("key", lambda s: k.eq(byte(s, builder.number(0)), builder.number(ord("k")))),
                    builder.number(0),
                )
            ),
            # null (nothing) or a value
            *text_bytes("ti", INNER),
            builder.let("p", J("jp_new", v("ti"))),
            k.check(k.ne(ev_is("object_begin"), builder.number(0))),
            k.check(k.ne(ev_is("key"), builder.number(0))),
            builder.let("none_v", J("jp_value_or_null", v("p"))),
            k.check(k.eq(builder.field(v("none_v"), "len"), builder.number(0))),
            k.check(k.ne(ev_is("key"), builder.number(0))),
            builder.let("some_v", J("jp_value_or_null", v("p"))),
            *same(v("some_v"), "true"),
            k.check(J("jr_bool", v("some_v"))),
            # a text copied back in through a writer
            builder.let("w2", J("jw_new", k.call("bytes_new", builder.tuple()))),
            J("jw_text", v("w2"), v("buf")),
            *same(editor_json.written(builder, v("w2")), WRITTEN),
        ]

    return wasi_test.module(builder, [("json", editor_json.FILE)], checks)
