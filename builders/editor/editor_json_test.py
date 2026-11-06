"""editor-json-test.atz: a WASI app checking editor-json.atz's writer (an object of an integer key, a string with
escapes, a nested array and a text copied in) and its reader over the text written: the events in order, the numbers
read back, a
value skipped, a value copied out and one copied back in (the number text conversions need the browser's intrinsics
and are checked by the editor verify scripts); it prints the index of the first failed check (exit status 1).
"""

from ..eco_mb import p
from . import editor_json, wasi_test
from .component import check_utf8
from .editor_json import next_event

# The document written: {"7":[1,-20,"a\"b\\c\n"],"k":{"x":null,"y":true}}
WRITTEN = '{"7":[1,-20,"a\\"b\\\\c\\n"],"k":{"x":null,"y":true}}'
INNER = '{"x":null,"y":true}'


def module(e):
    def checks(k):
        v = e.v

        def J(f, *args):
            return k.lib("json", f, *args)

        def text(t):
            """A constant text as a `str`."""
            return k.str_of(
                k.ptr_of(k.addr(e.lower(e.call_m(e.v("m"), "cstr", e.s(t)))), "t_pu8"),
                k.i32(len(t.encode())),
            )

        def byte(s, q):
            return e.mb.as_(k.m(s, "at", q), k.lo("t_i32"))

        def same(buf, t):
            return check_utf8(k, e, buf, t)

        def W(piece, *args):
            return k.m(v("w"), piece, args[0] if len(args) == 1 else e.tup(*args))

        def ev_is(kind, inner=None):
            """1 when the parser's next event is `kind` (and `inner(payload)` holds, when given)."""
            return e.match_of(
                next_event(k, e, v("p")),
                "ev",
                k.i32(0),
                p(
                    kind,
                    k.ifelse(inner(v("ev")), k.i32(1), k.i32(0)) if inner else k.i32(1),
                ),
            )

        return [
            e.let("buf", k.call("bytes_new", e.tup())),
            e.seq(
                e.let("w", J("jw_new", v("buf"))),
                W("object_begin", e.tup()),
                J("jw_key_int", v("w"), k.i32(7)),
                W("array_begin", e.tup()),
                W("int", k.i32(1)),
                W("int", k.i32(-20)),
                W("string", text('a"b\\c\n')),
                W("array_end", e.tup()),
                W("key", text("k")),
                W("object_begin", e.tup()),
                W("key", text("x")),
                W("null", e.tup()),
                W("key", text("y")),
                J("jw_text", v("w"), text("true")),
                W("object_end", e.tup()),
                W("object_end", e.tup()),
            ),
            *same(v("buf"), WRITTEN),
            # read back: the events in order
            e.let("p", J("jp_new", k.bytes_str(v("buf")))),
            k.check(k.ne(ev_is("object_begin"), e.n(0))),
            k.check(k.ne(ev_is("key", lambda s: k.eq(J("jr_int", s), e.n(7))), e.n(0))),
            k.check(k.ne(ev_is("array_begin"), e.n(0))),
            k.check(
                k.ne(ev_is("number", lambda s: k.eq(J("jr_int", s), e.n(1))), e.n(0))
            ),
            k.check(
                k.ne(ev_is("number", lambda s: k.eq(J("jr_int", s), e.n(-20))), e.n(0))
            ),
            k.check(
                k.ne(ev_is("string", lambda s: k.eq(e.fld(s, "len"), e.n(6))), e.n(0))
            ),
            k.check(k.ne(ev_is("array_end"), e.n(0))),
            k.check(
                k.ne(ev_is("key", lambda s: k.eq(e.fld(s, "len"), e.n(1))), e.n(0))
            ),
            # the inner object copied out as text, then the document ends
            e.let("inner", k.call("bytes_new", e.tup())),
            J("jp_value", v("p"), v("inner")),
            *same(v("inner"), INNER),
            k.check(k.ne(ev_is("object_end"), e.n(0))),
            k.check(k.ne(ev_is("end"), e.n(0))),
            # a value skipped: the array of the second parse, then the key after it
            e.let("p", J("jp_new", k.bytes_str(v("buf")))),
            k.check(k.ne(ev_is("object_begin"), e.n(0))),
            k.check(k.ne(ev_is("key"), e.n(0))),
            J("jp_skip", v("p")),
            k.check(
                k.ne(
                    ev_is("key", lambda s: k.eq(byte(s, e.n(0)), e.n(ord("k")))), e.n(0)
                )
            ),
            # null or a value
            e.let("p", J("jp_new", text(INNER))),
            k.check(k.ne(ev_is("object_begin"), e.n(0))),
            k.check(k.ne(ev_is("key"), e.n(0))),
            k.check(k.not_(J("jp_value_or_null", v("p"), v("inner")))),
            k.check(k.eq(e.fld(v("inner"), "len"), e.n(0))),
            k.check(k.ne(ev_is("key"), e.n(0))),
            k.check(J("jp_value_or_null", v("p"), v("inner"))),
            *same(v("inner"), "true"),
            # a text copied back in through a writer
            e.let("out", k.call("bytes_new", e.tup())),
            e.seq(
                e.let("w", J("jw_new", v("out"))),
                J("jw_text", v("w"), k.bytes_str(v("buf"))),
            ),
            *same(v("out"), WRITTEN),
        ]

    return wasi_test.module(e, [("json", editor_json.FILE)], checks)
