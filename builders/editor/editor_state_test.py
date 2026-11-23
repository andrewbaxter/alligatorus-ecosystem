"""editor-state-test.atz: a WASI app checking editor-state.atz: commits, the serialized document and undo levels,
applying a level back, loading a document with a section no component registered, and the changed lists; its exit
status is the index of the first failed check."""

from ..eco_mb import entry
from . import wasi_test, editor_json, editor_state
from .component import check_utf8


def module(builder):
    def checks(kit):
        use = builder.use

        def state_call(function, *arguments):
            return kit.lib("state", function, *arguments)

        def json_call(function, *arguments):
            return kit.lib("json", function, *arguments)

        def text(content):
            return kit.str_const(content)

        def buffer_of(content):
            """A new owned buffer of the UTF-8 of `t` (an expression: a block yielding the owned buffer, moved out)."""
            return builder.module_builder.labeled(
                "b",
                builder.sequence(
                    builder.let("__a", kit.call("bytes_new", builder.tuple())),
                    kit.m(use("__a"), "extend", text(content)),
                    builder.module_builder.return_to("b", kit.m(use("__a"), "move", builder.tuple())),
                ),
            )

        def same(value, expected):
            return check_utf8(kit, builder, value, expected)

        def document_is(expected):
            return [builder.sequence(builder.let("__d", state_call("st_doc", use("st"))), *same(use("__d"), expected))]

        def level_is(expected):
            return [
                builder.sequence(
                    builder.let("__l", state_call("st_level_text", use("st"))), *same(use("__l"), expected)
                )
            ]

        def has(option):
            return builder.match_of(option, "o", None, entry("some", kit.i32(1)), entry("none", kit.i32(0)))

        def put(section, id_, content):
            return builder.sequence(
                builder.let("__t", buffer_of(content)),
                state_call("st_put", use("st"), use(section), builder.number(id_), use("__t")),
            )

        return [
            builder.let("st", state_call("st_new")),
            builder.let("a", state_call("st_section", use("st"), text("a"))),
            builder.let("b", state_call("st_section", use("st"), text("bb"))),
            put("a", 3, "[2]"),
            put("a", 1, '{"x":1}'),
            put("b", 2, '"s"'),
            kit.check(state_call("st_commit", use("st"))),
            *document_is('{"a":{"1":{"x":1},"3":[2]},"bb":{"2":"s"}}'),
            *level_is('[["a",3,null,[2]],["a",1,null,{"x":1}],["bb",2,null,"s"]]'),
            kit.check(kit.eq(state_call("st_changed_count", use("st"), use("a")), builder.number(2))),
            # changed ids are sorted
            kit.check(kit.eq(state_call("st_changed_at", use("st"), use("a"), builder.number(0)), builder.number(1))),
            state_call("st_changed_clear", use("st"), use("a")),
            kit.check(kit.eq(state_call("st_changed_count", use("st"), use("a")), builder.number(0))),
            kit.check(kit.eq(state_call("st_count", use("st"), use("a")), builder.number(2))),
            kit.check(kit.eq(state_call("st_id_at", use("st"), use("a"), builder.number(1)), builder.number(3))),
            kit.check(kit.eq(state_call("st_next_id", use("st"), use("a")), builder.number(4))),
            # Two changes of one entry are one change; a delete records its text before.
            put("a", 1, '{"x":5}'),
            put("a", 1, '{"x":2}'),
            state_call("st_del", use("st"), use("a"), builder.number(3)),
            kit.check(state_call("st_commit", use("st"))),
            *document_is('{"a":{"1":{"x":2}},"bb":{"2":"s"}}'),
            *level_is('[["a",1,{"x":1},{"x":2}],["a",3,[2],null]]'),
            builder.let("l2", state_call("st_level_text", use("st"))),
            state_call("st_changed_clear", use("st"), use("a")),
            state_call("st_level", use("st"), use("l2"), kit.b(False)),
            *document_is('{"a":{"1":{"x":1},"3":[2]},"bb":{"2":"s"}}'),
            kit.check(kit.eq(state_call("st_changed_count", use("st"), use("a")), builder.number(2))),
            state_call("st_level", use("st"), use("l2"), kit.b(True)),
            *document_is('{"a":{"1":{"x":2}},"bb":{"2":"s"}}'),
            kit.check(kit.not_(state_call("st_commit", use("st")))),
            # a level discards the edits pending since the last commit
            put("a", 1, '{"x":9}'),
            state_call("st_level", use("st"), use("l2"), kit.b(False)),
            *document_is('{"a":{"1":{"x":1},"3":[2]},"bb":{"2":"s"}}'),
            kit.check(kit.not_(state_call("st_commit", use("st")))),
            state_call("st_level", use("st"), use("l2"), kit.b(True)),
            # A loaded document replaces everything (its values re-emitted compactly); a section nobody registered
            # stays as it is.
            builder.sequence(
                builder.let("__l", buffer_of(' {"zz": {"9" : true}, "a": {"5": 5, "2": [ 1 ]}} ')),
                state_call("st_load", use("st"), use("__l")),
            ),
            *document_is('{"a":{"2":[1],"5":5},"bb":{},"zz":{"9":true}}'),
            kit.check(kit.eq(has(state_call("st_get", use("st"), use("b"), builder.number(2))), builder.number(0))),
            kit.check(kit.eq(has(state_call("st_get", use("st"), use("a"), builder.number(5))), builder.number(1))),
            kit.check(kit.eq(state_call("st_changed_count", use("st"), use("b")), builder.number(1))),
            builder.sequence(builder.let("__l", buffer_of("")), state_call("st_load", use("st"), use("__l"))),
            *document_is('{"a":{},"bb":{}}'),
        ]

    return wasi_test.module(builder, [("json", editor_json.FILE), ("state", editor_state.FILE)], checks)
