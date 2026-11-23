"""editor-state-test.atz: a WASI app checking editor-state.atz: commits, the serialized document and undo levels,
applying a level back, loading a document with a section no component registered, and the changed lists; its exit
status is the index of the first failed check."""

from ..eco_mb import entry
from . import wasi_test, editor_json, editor_state
from .component import check_utf8


def module(builder):
    def checks(k):
        v = builder.use

        def S(f, *args):
            return k.lib("state", f, *args)

        def J(f, *args):
            return k.lib("json", f, *args)

        def text(t):
            return k.str_const(t)

        def buf(t):
            """A new owned buffer of the UTF-8 of `t` (an expression: a block yielding the owned buffer, moved out)."""
            return builder.module_builder.labeled(
                "b",
                builder.sequence(
                    builder.let("__a", k.call("bytes_new", builder.tuple())),
                    k.m(v("__a"), "extend", text(t)),
                    builder.module_builder.return_to("b", k.m(v("__a"), "move", builder.tuple())),
                ),
            )

        def same(s, t):
            return check_utf8(k, builder, s, t)

        def doc_is(t):
            return [builder.sequence(builder.let("__d", S("st_doc", v("st"))), *same(v("__d"), t))]

        def level_is(t):
            return [builder.sequence(builder.let("__l", S("st_level_text", v("st"))), *same(v("__l"), t))]

        def has(opt):
            return builder.match_of(opt, "o", None, entry("some", k.i32(1)), entry("none", k.i32(0)))

        def put(sec, id_, t):
            return builder.sequence(
                builder.let("__t", buf(t)), S("st_put", v("st"), v(sec), builder.number(id_), v("__t"))
            )

        return [
            builder.let("st", S("st_new")),
            builder.let("a", S("st_section", v("st"), text("a"))),
            builder.let("b", S("st_section", v("st"), text("bb"))),
            put("a", 3, "[2]"),
            put("a", 1, '{"x":1}'),
            put("b", 2, '"s"'),
            k.check(S("st_commit", v("st"))),
            *doc_is('{"a":{"1":{"x":1},"3":[2]},"bb":{"2":"s"}}'),
            *level_is('[["a",3,null,[2]],["a",1,null,{"x":1}],["bb",2,null,"s"]]'),
            k.check(k.eq(S("st_changed_count", v("st"), v("a")), builder.number(2))),
            # changed ids are sorted
            k.check(k.eq(S("st_changed_at", v("st"), v("a"), builder.number(0)), builder.number(1))),
            S("st_changed_clear", v("st"), v("a")),
            k.check(k.eq(S("st_changed_count", v("st"), v("a")), builder.number(0))),
            k.check(k.eq(S("st_count", v("st"), v("a")), builder.number(2))),
            k.check(k.eq(S("st_id_at", v("st"), v("a"), builder.number(1)), builder.number(3))),
            k.check(k.eq(S("st_next_id", v("st"), v("a")), builder.number(4))),
            # Two changes of one entry are one change; a delete records its text before.
            put("a", 1, '{"x":5}'),
            put("a", 1, '{"x":2}'),
            S("st_del", v("st"), v("a"), builder.number(3)),
            k.check(S("st_commit", v("st"))),
            *doc_is('{"a":{"1":{"x":2}},"bb":{"2":"s"}}'),
            *level_is('[["a",1,{"x":1},{"x":2}],["a",3,[2],null]]'),
            builder.let("l2", S("st_level_text", v("st"))),
            S("st_changed_clear", v("st"), v("a")),
            S("st_level", v("st"), v("l2"), k.b(False)),
            *doc_is('{"a":{"1":{"x":1},"3":[2]},"bb":{"2":"s"}}'),
            k.check(k.eq(S("st_changed_count", v("st"), v("a")), builder.number(2))),
            S("st_level", v("st"), v("l2"), k.b(True)),
            *doc_is('{"a":{"1":{"x":2}},"bb":{"2":"s"}}'),
            k.check(k.not_(S("st_commit", v("st")))),
            # a level discards the edits pending since the last commit
            put("a", 1, '{"x":9}'),
            S("st_level", v("st"), v("l2"), k.b(False)),
            *doc_is('{"a":{"1":{"x":1},"3":[2]},"bb":{"2":"s"}}'),
            k.check(k.not_(S("st_commit", v("st")))),
            S("st_level", v("st"), v("l2"), k.b(True)),
            # A loaded document replaces everything (its values re-emitted compactly); a section nobody registered
            # stays as it is.
            builder.sequence(
                builder.let("__l", buf(' {"zz": {"9" : true}, "a": {"5": 5, "2": [ 1 ]}} ')),
                S("st_load", v("st"), v("__l")),
            ),
            *doc_is('{"a":{"2":[1],"5":5},"bb":{},"zz":{"9":true}}'),
            k.check(k.eq(has(S("st_get", v("st"), v("b"), builder.number(2))), builder.number(0))),
            k.check(k.eq(has(S("st_get", v("st"), v("a"), builder.number(5))), builder.number(1))),
            k.check(k.eq(S("st_changed_count", v("st"), v("b")), builder.number(1))),
            builder.sequence(builder.let("__l", buf("")), S("st_load", v("st"), v("__l"))),
            *doc_is('{"a":{},"bb":{}}'),
        ]

    return wasi_test.module(builder, [("json", editor_json.FILE), ("state", editor_state.FILE)], checks)
