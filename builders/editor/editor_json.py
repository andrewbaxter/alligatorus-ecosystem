"""editor-json.atz: the editor's JSON over json-llvm.atz (llvm target): a writer owning the `bytes` it appends to and a
parser borrowing the `bytes` it reads (editor-types.atz), the number conversions (text-llvm.atz) and the value-level
helpers the components share.

Writing: `jw_new(b)` is a writer (owned, json-llvm's `vec_writer`; `jw_mut` its borrow, which the `jw_*` take)
appending compact JSON to the `bytes` `b`, moved into it; the writer keeps them until it drops: `written(e, w)` in the
builders is the buffer in place (a borrow, while the writer lives), and `jw_into(w)` consumes the writer and yields
the `bytes` (moved out: no copy). The pieces are
json-llvm's, each with the comma it needs: `jw_object_begin(w)`, `jw_key(w, s)`, `jw_string(w, s)` (`s` a `str`),
`jw_int(w, n)`, `jw_bool(w, b)`, `jw_null(w)`, `jw_array_begin(w)`, `jw_array_end(w)`, `jw_object_end(w)`; `jw_num(w,
x)` writes an f64 (the shortest text reading back as `x`); `jw_key_int(w, n)` writes an integer as a key; `jw_text(w,
t)` writes the JSON value in the `bytes` `t` (parsed and re-emitted: a stored entry into a document).

Reading: `jp_new(t)` is a parser (owned, json-llvm's `bytes_parser`; `jp_mut` its borrow) over the `bytes` `t`,
which it holds a shared loan on while it lives; its events (json-llvm's `event`, read with `match`: `key`, `string`
and `number` carry a `str` of the content) come from `jp_next(p)` (`next_event` in the builders). `jr_num(s)` reads a
number's text (text-llvm.atz) and `jr_int(s)` an integer's (`s` a `str`), `jr_bool(t)` the boolean document in the
`bytes` `t`; `jp_skip(p)` skips the value after a key (one event, or a container to its end); `jp_value(p)` is the
value after a key as new `bytes`, and `jp_value_or_null(p)` the same but empty for `null` (a JSON value's text is
never empty). A malformed document traps where read: the editor's documents are its own.
"""

from ..eco_mb import entry
from .component import imports, trap, import_names
from . import component, editor_types
from ..numeric import text_llvm
from ..llvm.kit import Kit, library

FILE = "editor-json.atz"

# json-llvm's writer pieces the components write with (each `jw_<piece>`).
PIECES = ["null", "bool", "int", "string", "key", "object_begin", "object_end", "array_begin", "array_end"]

TYPE_EXPORTS = []
EXPORTS = [
    "jw_new",
    *["jw_" + piece for piece in PIECES],
    "jw_num",
    "jw_key_int",
    "jw_text",
    "jw_into",
    "jp_new",
    "jp_next",
    "jr_num",
    "jr_int",
    "jr_bool",
    "jp_skip",
    "jp_value",
    "jp_value_or_null",
]


def next_event(kit, builder, parser):
    """Builders: the next event of the parser `parser` (a `jp_t` value or borrow), for a `match`."""
    return kit.lib("json", "jp_next", parser)


def written(builder, writer):
    """Builders: the bytes the writer `w` (a writer or its borrow) wrote into, in place (its buffer's mutable borrow,
    live while the writer is)."""
    return builder.field(writer, "ctx")


def expect(kit, builder, parser, kind, *then):
    """Builders: the parser's next event must be `kind` (anything else: a malformed text, a trap); the statements
    `then` follow, seeing the event's payload as `ev`."""

    return builder.match_of(
        next_event(kit, builder, parser), "ev", component.trap(builder), entry(kind, builder.sequence(*then))
    )


def read_object(kit, builder, json_call, parser, cases):
    """Builders: statements reading the object the parser `parser` is at (its `object_begin` next): for each
    `(key, statements)` of `cases` (`key` a `str` expression), the statements read that key's value (`expect`);
    other keys' values are skipped. `J` calls editor-json's functions."""

    def dispatch(remaining):
        if not remaining:
            return json_call("jp_skip", parser)
        key, statements = remaining[0]
        return kit.if_else(
            kit.lib("types", "str_eq", builder.use("ev"), key),
            builder.sequence(*statements),
            dispatch(remaining[1:]),
        )

    return [
        expect(kit, builder, parser, "object_begin"),
        kit.loop(
            "fields",
            builder.match_of(
                next_event(kit, builder, parser),
                "ev",
                component.trap(builder),
                entry("object_end", kit.brk("fields")),
                entry("key", dispatch(list(cases))),
            ),
        ),
    ]


def read_array(kit, builder, parser, label, kind, *per_element):
    """Builders: statements reading the array the parser is at (its `array_begin` next) whose elements all start
    with the event `kind` (`number`, `string`, `array_begin` or `object_begin`): `per_element` run for each element
    after that event, seeing its payload as `ev` (a number's or string's text; a container's is the unit, and they
    read the rest of the element). Another kind of element traps."""

    return [
        expect(kit, builder, parser, "array_begin"),
        kit.loop(
            label,
            builder.match_of(
                next_event(kit, builder, parser),
                "ev",
                component.trap(builder),
                entry("array_end", kit.brk(label)),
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
    import_names(builder, statements, "types", ["str_t", "str_of", "bytes_t", "bytes_ref", "bytes_mut", "bytes_new"])
    # the parser holding a shared loan on the bytes it reads, the writer owning the bytes it appends to
    for part in ["type", "mut", "new", "next"]:
        statements.append(
            builder.let("jp_" + part, builder.field(builder.field(builder.use("json"), "bytes_parser"), part))
        )
    for part in ["type", "ref", "mut", "new", "into", *PIECES, "number"]:
        statements.append(
            builder.let("jw_" + part, builder.field(builder.field(builder.use("json"), "vec_writer"), part))
        )
    use = builder.use

    def parser_next():
        return kit.call("jp_next", use("p"))

    def write_piece(piece, *arguments):
        return kit.call("jw_" + piece, use("w"), *arguments)

    kit.dep(
        statements,
        "jw_num",
        ["w", "x"],
        ["jw_mut", "t_f64"],
        "t_void",
        builder.sequence(
            builder.let("b", kit.call("bytes_new", builder.tuple())),
            write_piece("number", kit.lib("text", "f64_text", kit.mut(use("b"), "bytes"), use("x"))),
        ),
    )

    # An integer as a key: text-llvm.atz's digits.
    kit.dep(
        statements,
        "jw_key_int",
        ["w", "n"],
        ["jw_mut", "t_i32"],
        "t_void",
        builder.sequence(
            builder.let("b", kit.call("bytes_new", builder.tuple())),
            write_piece("key", kit.lib("text", "int_text", kit.mut(use("b"), "bytes"), use("n"))),
        ),
    )

    def replay(label):
        """Statements copying the events of the parser `p` into the writer `w` up to the end of the value the next
        event starts (a container to its matching end); `end` or `error` trap (a malformed text).
        """
        return [builder.let("depth", kit.i32(0)), *replay_rest(label)]

    def replay_rest(label):
        """Statements copying events into `w` until `depth` (an i32 binding, the containers open) returns to 0."""
        return [
            kit.loop(
                label,
                builder.match_of(
                    parser_next(),
                    "ev",
                    None,
                    entry("end", trap(builder)),
                    entry("error", trap(builder)),
                    entry("null", write_piece("null")),
                    entry("bool", write_piece("bool", use("ev"))),
                    entry("number", write_piece("number", use("ev"))),
                    entry("string", write_piece("string", use("ev"))),
                    entry("key", write_piece("key", use("ev"))),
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
                            builder.module_builder.set(use("depth"), kit.sub(use("depth"), builder.number(1))),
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
                            builder.module_builder.set(use("depth"), kit.sub(use("depth"), builder.number(1))),
                        ),
                    ),
                ),
                kit.if_(kit.le(use("depth"), builder.number(0)), kit.brk(label)),
            ),
        ]

    kit.dep(
        statements,
        "jw_text",
        ["w", "t"],
        ["jw_mut", "bytes_ref"],
        "t_void",
        builder.sequence(builder.let("p", kit.call("jp_new", use("t"))), *replay("value")),
    )
    kit.dep(
        statements,
        "jr_num",
        ["s"],
        ["str_t"],
        "t_f64",
        builder.sequence(
            builder.let("r", kit.f64(0.0)),
            builder.match_of(
                kit.lib("text", "f64_parse", use("s")),
                "pv",
                None,
                entry("some", builder.module_builder.set(use("r"), use("pv"))),
                entry("none", trap(builder)),
            ),
            builder.return_(use("r")),
        ),
    )
    # An integer's text (a sign and decimal digits) read here (text-llvm.atz): the editor's ids and counts need no
    # browser; other text is malformed input and traps.
    kit.dep(
        statements,
        "jr_int",
        ["s"],
        ["str_t"],
        "t_i32",
        builder.sequence(
            builder.let("r", kit.i32(0)),
            builder.match_of(
                kit.lib("text", "int_parse", use("s")),
                "pv",
                None,
                entry("some", builder.module_builder.set(use("r"), use("pv"))),
                entry("none", trap(builder)),
            ),
            builder.return_(use("r")),
        ),
    )
    kit.dep(
        statements,
        "jr_bool",
        ["t"],
        ["bytes_ref"],
        "t_bool",
        builder.sequence(
            builder.let("p", kit.call("jp_new", use("t"))),
            builder.let("r", kit.b(False)),
            builder.match_of(parser_next(), "ev", trap(builder), entry("bool", kit.set(use("r"), use("ev")))),
            builder.return_(use("r")),
        ),
    )
    kit.dep(
        statements,
        "jp_skip",
        ["p"],
        ["jp_mut"],
        "t_void",
        builder.sequence(
            builder.let("depth", kit.i32(0)),
            kit.loop(
                "skip",
                builder.match_of(
                    parser_next(),
                    "ev",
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
                        "object_end", builder.module_builder.set(use("depth"), kit.sub(use("depth"), builder.number(1)))
                    ),
                    entry(
                        "array_begin",
                        builder.module_builder.set(use("depth"), kit.add(use("depth"), builder.number(1))),
                    ),
                    entry(
                        "array_end", builder.module_builder.set(use("depth"), kit.sub(use("depth"), builder.number(1)))
                    ),
                ),
                kit.if_(kit.le(use("depth"), builder.number(0)), kit.brk("skip")),
            ),
        ),
    )
    kit.dep(
        statements,
        "jp_value",
        ["p"],
        ["jp_mut"],
        "bytes_t",
        builder.sequence(
            builder.let("w", kit.call("jw_new", kit.call("bytes_new", builder.tuple()))),
            *replay("value"),
            builder.return_(kit.call("jw_into", use("w"))),
        ),
    )
    # The value's first event decides: `null` is absent (nothing written); anything else is written after its first
    # piece.
    kit.dep(
        statements,
        "jp_value_or_null",
        ["p"],
        ["jp_mut"],
        "bytes_t",
        builder.sequence(
            builder.let("w", kit.call("jw_new", kit.call("bytes_new", builder.tuple()))),
            builder.let("depth", kit.i32(0)),
            builder.match_of(
                parser_next(),
                "ev",
                None,
                entry("end", trap(builder)),
                entry("error", trap(builder)),
                entry("null", builder.sequence()),
                entry("bool", write_piece("bool", use("ev"))),
                entry("number", write_piece("number", use("ev"))),
                entry("string", write_piece("string", use("ev"))),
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
            kit.if_(kit.gt(use("depth"), builder.number(0)), *replay_rest("rest")),
            builder.return_(kit.call("jw_into", use("w"))),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
