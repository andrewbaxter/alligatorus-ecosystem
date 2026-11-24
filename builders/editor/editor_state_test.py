"""editor-state-test.atz: a WASI app checking editor-state.atz: commits, the serialized document and undo levels,
applying a level back, loading a document with a section no component registered, and the changed lists; its exit
status is the index of the first failed check."""

from ..source_builder import entry
from . import wasi_test, editor_json, editor_state
from .component import check_utf8


def module(builder):
    def checks(kit):
        use = builder.use

        def state_call(function, *arguments):
            return kit.library_call("state", function, *arguments)

        def json_call(function, *arguments):
            return kit.library_call("json", function, *arguments)

        def text(content):
            return kit.str_const(content)

        def buffer_of(content):
            """A new owned buffer of the UTF-8 of `content` (an expression: a block yielding the owned buffer, moved
            out)."""
            return builder.module_builder.labeled(
                "buffer",
                builder.sequence(
                    builder.let("__bytes", kit.call("bytes_new", builder.tuple())),
                    kit.call_method(use("__bytes"), "extend", text(content)),
                    builder.module_builder.return_to(
                        "buffer", kit.call_method(use("__bytes"), "move", builder.tuple())
                    ),
                ),
            )

        def same(value, expected):
            return check_utf8(kit, builder, value, expected)

        def document_is(expected):
            return [
                builder.sequence(
                    builder.let("__document", state_call("store_document", use("store"))),
                    *same(use("__document"), expected)
                )
            ]

        def level_is(expected):
            return [
                builder.sequence(
                    builder.let("__level", state_call("store_level_text", use("store"))),
                    *same(use("__level"), expected)
                )
            ]

        def has(option):
            return builder.match_of(option, "value", None, entry("some", kit.i32(1)), entry("none", kit.i32(0)))

        def put(section, id_, content):
            return builder.sequence(
                builder.let("__text", buffer_of(content)),
                state_call("store_put", use("store"), use(section), builder.number(id_), use("__text")),
            )

        return [
            builder.let("store", state_call("store_new")),
            builder.let("section_a", state_call("store_section", use("store"), text("a"))),
            builder.let("section_b", state_call("store_section", use("store"), text("bb"))),
            put("section_a", 3, "[2]"),
            put("section_a", 1, '{"x":1}'),
            put("section_b", 2, '"s"'),
            kit.check(state_call("store_commit", use("store"))),
            *document_is('{"a":{"1":{"x":1},"3":[2]},"bb":{"2":"s"}}'),
            *level_is('[["a",3,null,[2]],["a",1,null,{"x":1}],["bb",2,null,"s"]]'),
            kit.check(kit.equal(state_call("store_changed_count", use("store"), use("section_a")), builder.number(2))),
            # changed ids are sorted
            kit.check(
                kit.equal(
                    state_call("store_changed_at", use("store"), use("section_a"), builder.number(0)), builder.number(1)
                )
            ),
            state_call("store_changed_clear", use("store"), use("section_a")),
            kit.check(kit.equal(state_call("store_changed_count", use("store"), use("section_a")), builder.number(0))),
            kit.check(kit.equal(state_call("store_count", use("store"), use("section_a")), builder.number(2))),
            kit.check(
                kit.equal(
                    state_call("store_id_at", use("store"), use("section_a"), builder.number(1)), builder.number(3)
                )
            ),
            kit.check(kit.equal(state_call("store_next_id", use("store"), use("section_a")), builder.number(4))),
            # Two changes of one entry are one change; a delete records its text before.
            put("section_a", 1, '{"x":5}'),
            put("section_a", 1, '{"x":2}'),
            state_call("store_delete", use("store"), use("section_a"), builder.number(3)),
            kit.check(state_call("store_commit", use("store"))),
            *document_is('{"a":{"1":{"x":2}},"bb":{"2":"s"}}'),
            *level_is('[["a",1,{"x":1},{"x":2}],["a",3,[2],null]]'),
            builder.let("second_level", state_call("store_level_text", use("store"))),
            state_call("store_changed_clear", use("store"), use("section_a")),
            state_call("store_level", use("store"), use("second_level"), kit.boolean(False)),
            *document_is('{"a":{"1":{"x":1},"3":[2]},"bb":{"2":"s"}}'),
            kit.check(kit.equal(state_call("store_changed_count", use("store"), use("section_a")), builder.number(2))),
            state_call("store_level", use("store"), use("second_level"), kit.boolean(True)),
            *document_is('{"a":{"1":{"x":2}},"bb":{"2":"s"}}'),
            kit.check(kit.not_(state_call("store_commit", use("store")))),
            # a level discards the edits pending since the last commit
            put("section_a", 1, '{"x":9}'),
            state_call("store_level", use("store"), use("second_level"), kit.boolean(False)),
            *document_is('{"a":{"1":{"x":1},"3":[2]},"bb":{"2":"s"}}'),
            kit.check(kit.not_(state_call("store_commit", use("store")))),
            state_call("store_level", use("store"), use("second_level"), kit.boolean(True)),
            # A loaded document replaces everything (its values re-emitted compactly); a section nobody registered
            # stays as it is.
            builder.sequence(
                builder.let("__loaded", buffer_of(' {"zz": {"9" : true}, "a": {"5": 5, "2": [ 1 ]}} ')),
                state_call("store_load", use("store"), use("__loaded")),
            ),
            *document_is('{"a":{"2":[1],"5":5},"bb":{},"zz":{"9":true}}'),
            kit.check(
                kit.equal(
                    has(state_call("store_get", use("store"), use("section_b"), builder.number(2))), builder.number(0)
                )
            ),
            kit.check(
                kit.equal(
                    has(state_call("store_get", use("store"), use("section_a"), builder.number(5))), builder.number(1)
                )
            ),
            kit.check(kit.equal(state_call("store_changed_count", use("store"), use("section_b")), builder.number(1))),
            builder.sequence(
                builder.let("__loaded", buffer_of("")), state_call("store_load", use("store"), use("__loaded"))
            ),
            *document_is('{"a":{},"bb":{}}'),
        ]

    return wasi_test.module(builder, [("json", editor_json.FILE), ("state", editor_state.FILE)], checks)
