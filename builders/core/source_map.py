"""source_map.atz: the frame table a target writes beside its code, the compile-time traceback of every emitted line.

A location (`types.qexpr_id`) is a chain: the expression itself, then the site of each expansion that produced it,
outermost last. The table interns every link of every chain it is given as a frame `{source, expr, parent}` (the
expression's source and id, and the frame of the expansion site that produced it, or none at the root) and hands
back the index of the innermost one. A target's standard, single-level debug map (a JS source map, DWARF lines,
binaryen annotations) then names a frame index as its "line", and the table's `render` is the sidecar that turns
those indices back into locations.

    new(())                 an empty table
    vlq(int) -> str         the base64 VLQ of an integer (a source map segment field)
    table.index(loc) -> int the frame of `loc`, interned with its whole chain
    table.count(()) -> int  the number of frames so far
    table.render(()) -> str the sidecar json: {"sources": [ids], "frames": [{"source", "expr", "parent"}]},
                            `expr` and `parent` null when absent
    table.map({frames, lines}) -> str
                            the target's source map v3 over its text lines (`lines`: each line's frame, none for
                            a line no expression produced), naming the sidecar file `frames` its one source: each
                            framed line is one segment at column 0 whose original line is the frame

Frame indices are stable once handed out, so a target may intern as it emits and render at the end.
"""

from ..source_builder import entry
from ..target_builder import argument, define_object, inner_field, method, construct, push

FILE = "source_map.atz"

VLQ_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"


def _int_list(builder):
    return builder.list_type(builder.module_builder.types_int())


def _option_int(builder):
    return builder.call(builder.module_builder.types_option(), builder.module_builder.types_int())


def _int_map(builder):
    return builder.map_type(builder.module_builder.types_string(), builder.module_builder.types_int_box())


def _table_type(builder):
    return builder.field(builder.use("table"), "type")


def _cell(builder, name, value):
    return builder.let(name, builder.record(entry("value", value)))


def _cell_value(builder, name):
    return builder.field(builder.use(name), "value")


def _get_int(builder, map_, key):
    return builder.module_builder.as_(builder.call_method(map_, "get", key), builder.module_builder.types_int())


def _put(builder, map_, key, value):
    return builder.call_method(map_, "put", builder.tuple(key, value))


def _or_null(builder, value):
    """An optional integer as JSON: its value, or `null`."""
    return builder.if_else(
        builder.field(value, "is_some"),
        builder.to_string(builder.field(value, "value")),
        builder.string_constant("null"),
    )


def _or_dash(builder, value):
    """An optional integer in an interning key: its value, or `-`."""
    return builder.if_else(
        builder.field(value, "is_some"), builder.to_string(builder.field(value, "value")), builder.string_constant("-")
    )


def _index_body(builder):
    location_type = builder.types_loc()
    return builder.sequence(
        # The chain innermost first, then folded from its root so each frame's parent is interned before it.
        builder.let("chain", builder.list_new(location_type)),
        _cell(builder, "current", builder.option_some(location_type, builder.use("arg"))),
        builder.module_builder.labeled(
            "walk",
            builder.module_builder.loop(
                builder.sequence(
                    builder.if_only(
                        builder.not_(builder.field(_cell_value(builder, "current"), "is_some")),
                        builder.module_builder.return_label("walk"),
                    ),
                    push(builder, builder.use("chain"), builder.field(_cell_value(builder, "current"), "value")),
                    builder.module_builder.set(
                        _cell_value(builder, "current"), builder.field(_cell_value(builder, "current"), "value", "site")
                    ),
                )
            ),
        ),
        _cell(builder, "parent", builder.option_none(builder.module_builder.types_int())),
        _cell(
            builder,
            "j",
            builder.module_builder.operator_sub(builder.field(builder.use("chain"), "len"), builder.int_of(1)),
        ),
        builder.module_builder.labeled(
            "fold",
            builder.module_builder.loop(
                builder.sequence(
                    builder.if_only(
                        builder.module_builder.operator_lt(_cell_value(builder, "j"), builder.int_of(0)),
                        builder.module_builder.return_label("fold"),
                    ),
                    builder.let("link", builder.call_method(builder.use("chain"), "get", _cell_value(builder, "j"))),
                    builder.let(
                        "source",
                        builder.call_method(
                            builder.field(builder.use("link"), "source", "value"),
                            "wrap",
                            builder.module_builder.types_int(),
                        ),
                    ),
                    builder.let(
                        "expression",
                        builder.if_else(
                            builder.field(builder.use("link"), "expr", "is_some"),
                            builder.option_some(
                                builder.module_builder.types_int(),
                                builder.call_method(
                                    builder.field(builder.use("link"), "expr", "value"),
                                    "wrap",
                                    builder.module_builder.types_int(),
                                ),
                            ),
                            builder.option_none(builder.module_builder.types_int()),
                        ),
                    ),
                    builder.let(
                        "key",
                        builder.concatenate(
                            builder.to_string(builder.use("source")),
                            builder.string(":"),
                            _or_dash(builder, builder.use("expression")),
                            builder.string(":"),
                            _or_dash(builder, _cell_value(builder, "parent")),
                        ),
                    ),
                    builder.if_else(
                        builder.call_method(inner_field(builder, "keys"), "has", builder.use("key")),
                        builder.module_builder.set(
                            _cell_value(builder, "parent"),
                            builder.option_some(
                                builder.module_builder.types_int(),
                                _get_int(builder, inner_field(builder, "keys"), builder.use("key")),
                            ),
                        ),
                        builder.sequence(
                            builder.let("index", builder.field(inner_field(builder, "frame_source"), "len")),
                            push(builder, inner_field(builder, "frame_source"), builder.use("source")),
                            push(builder, inner_field(builder, "frame_expr"), builder.use("expression")),
                            push(builder, inner_field(builder, "frame_parent"), _cell_value(builder, "parent")),
                            _put(builder, inner_field(builder, "keys"), builder.use("key"), builder.use("index")),
                            builder.module_builder.set(
                                _cell_value(builder, "parent"),
                                builder.option_some(builder.module_builder.types_int(), builder.use("index")),
                            ),
                            builder.let("source_key", builder.to_string(builder.use("source"))),
                            builder.if_only(
                                builder.not_(
                                    builder.call_method(inner_field(builder, "seen"), "has", builder.use("source_key"))
                                ),
                                builder.sequence(
                                    push(builder, inner_field(builder, "sources"), builder.use("source")),
                                    _put(
                                        builder,
                                        inner_field(builder, "seen"),
                                        builder.use("source_key"),
                                        builder.int_of(0),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.module_builder.set(
                        _cell_value(builder, "j"),
                        builder.module_builder.operator_sub(_cell_value(builder, "j"), builder.int_of(1)),
                    ),
                )
            ),
        ),
        # a chain has at least one link: its innermost frame was interned
        builder.return_(builder.field(_cell_value(builder, "parent"), "value")),
    )


def _render_body(builder):
    return builder.sequence(
        builder.let("parts", builder.list_new(builder.module_builder.types_string())),
        _cell(builder, "i", builder.int_of(0)),
        builder.foreach(
            inner_field(builder, "frame_source"),
            "source",
            builder.sequence(
                builder.let(
                    "expression",
                    builder.call_method(inner_field(builder, "frame_expr"), "get", _cell_value(builder, "i")),
                ),
                builder.let(
                    "parent",
                    builder.call_method(inner_field(builder, "frame_parent"), "get", _cell_value(builder, "i")),
                ),
                push(
                    builder,
                    builder.use("parts"),
                    builder.concatenate(
                        builder.string('{"source":'),
                        builder.to_string(builder.use("source")),
                        builder.string(',"expr":'),
                        _or_null(builder, builder.use("expression")),
                        builder.string(',"parent":'),
                        _or_null(builder, builder.use("parent")),
                        builder.string("}"),
                    ),
                ),
                builder.increment(_cell_value(builder, "i")),
            ),
        ),
        builder.let("source_texts", builder.list_new(builder.module_builder.types_string())),
        builder.foreach(
            inner_field(builder, "sources"),
            "source",
            push(builder, builder.use("source_texts"), builder.to_string(builder.use("source"))),
        ),
        builder.return_(
            builder.concatenate(
                builder.string('{"sources":['),
                builder.join(builder.use("source_texts"), ","),
                builder.string('],"frames":['),
                builder.join(builder.use("parts"), ","),
                builder.string("]}\n"),
            )
        ),
    )


def _vlq_body(builder):
    """The base64 VLQ of the integer `arg` (a source map segment field)."""
    return builder.sequence(
        builder.let(
            "base64_digits",
            builder.list_new(
                builder.module_builder.types_string(), *[builder.string(character) for character in VLQ_ALPHABET]
            ),
        ),
        _cell(
            builder,
            "remaining",
            builder.if_else(
                builder.module_builder.operator_lt(builder.use("arg"), builder.int_of(0)),
                builder.module_builder.operator_or(
                    builder.module_builder.operator_shl(
                        builder.module_builder.operator_neg(builder.use("arg")), builder.int_of(1)
                    ),
                    builder.int_of(1),
                ),
                builder.module_builder.operator_shl(builder.use("arg"), builder.int_of(1)),
            ),
        ),
        _cell(builder, "out", builder.string_constant("")),
        builder.module_builder.labeled(
            "digits",
            builder.module_builder.loop(
                builder.sequence(
                    builder.let(
                        "digit",
                        builder.module_builder.operator_and(_cell_value(builder, "remaining"), builder.int_of(31)),
                    ),
                    builder.module_builder.set(
                        _cell_value(builder, "remaining"),
                        builder.module_builder.operator_ushr(_cell_value(builder, "remaining"), builder.int_of(5)),
                    ),
                    builder.let(
                        "encoded_digit",
                        builder.if_else(
                            builder.module_builder.operator_gt(_cell_value(builder, "remaining"), builder.int_of(0)),
                            builder.module_builder.operator_or(builder.use("digit"), builder.int_of(32)),
                            builder.use("digit"),
                        ),
                    ),
                    builder.module_builder.set(
                        _cell_value(builder, "out"),
                        builder.concatenate(
                            _cell_value(builder, "out"),
                            builder.call_method(builder.use("base64_digits"), "get", builder.use("encoded_digit")),
                        ),
                    ),
                    builder.if_only(
                        builder.equal(_cell_value(builder, "remaining"), builder.int_of(0)),
                        builder.module_builder.return_label("digits"),
                    ),
                )
            ),
        ),
        builder.return_(_cell_value(builder, "out")),
    )


def _map_body(builder):
    """Source map v3 over one source, the sidecar: the fields of a segment are deltas from the previous segment's, and
    only the original line (the frame) moves."""
    return builder.sequence(
        builder.let("segments", builder.list_new(builder.module_builder.types_string())),
        _cell(builder, "previous", builder.int_of(0)),
        builder.foreach(
            argument(builder, "lines"),
            "frame",
            builder.if_else(
                builder.field(builder.use("frame"), "is_some"),
                builder.sequence(
                    push(
                        builder,
                        builder.use("segments"),
                        builder.concatenate(
                            builder.string("AA"),
                            builder.call(
                                builder.lower_use("vlq"),
                                builder.module_builder.operator_sub(
                                    builder.field(builder.use("frame"), "value"), _cell_value(builder, "previous")
                                ),
                            ),
                            builder.string("A"),
                        ),
                    ),
                    builder.module_builder.set(
                        _cell_value(builder, "previous"), builder.field(builder.use("frame"), "value")
                    ),
                ),
                push(builder, builder.use("segments"), builder.string_constant("")),
            ),
        ),
        builder.return_(
            builder.concatenate(
                builder.string('{"version":3,"sources":['),
                builder.call(builder.eval_builtin("str_to_json"), argument(builder, "frames")),
                builder.string('],"names":[],"mappings":"'),
                builder.join(builder.use("segments"), ";"),
                builder.string('"}\n'),
            )
        ),
    )


def module(builder):
    top = []
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    define_object(
        builder,
        top,
        "table",
        "source map frame table",
        builder.record(
            entry("sources", _int_list(builder)),
            entry("seen", _int_map(builder)),
            entry("frame_source", _int_list(builder)),
            entry("frame_expr", builder.list_type(_option_int(builder))),
            entry("frame_parent", builder.list_type(_option_int(builder))),
            entry("keys", _int_map(builder)),
        ),
    )
    method(
        builder, top, "table", "index", builder.types_loc(), builder.module_builder.types_int(), _index_body(builder)
    )
    method(
        builder,
        top,
        "table",
        "count",
        builder.tuple(),
        builder.module_builder.types_int(),
        builder.field(inner_field(builder, "frame_source"), "len"),
    )
    method(
        builder, top, "table", "render", builder.tuple(), builder.module_builder.types_string(), _render_body(builder)
    )
    top.append(builder.let("vlq_definition", builder.define_function(builder.use("definer"), "srcmap.vlq")))
    top.append(builder.let("vlq", builder.field(builder.use("vlq_definition"), "func")))
    top.append(
        builder.function_implementation(
            builder.use("vlq_definition"),
            builder.module_builder.types_int(),
            builder.option_type_some(builder.module_builder.types_string()),
            builder.module_builder.option_none_type(),
            builder.stage(_vlq_body(builder)),
        )
    )
    method(
        builder,
        top,
        "table",
        "map",
        builder.record(
            entry("frames", builder.module_builder.types_string()),
            entry("lines", builder.list_type(_option_int(builder))),
        ),
        builder.module_builder.types_string(),
        _map_body(builder),
    )
    top.append(builder.let("new_definition", builder.define_function(builder.use("definer"), "srcmap.new")))
    top.append(
        builder.function_implementation(
            builder.use("new_definition"),
            builder.tuple(),
            builder.option_type_some(_table_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(
                construct(
                    builder,
                    "table",
                    entry("sources", builder.list_new(builder.module_builder.types_int())),
                    entry(
                        "seen",
                        builder.map_new(builder.module_builder.types_string(), builder.module_builder.types_int_box()),
                    ),
                    entry("frame_source", builder.list_new(builder.module_builder.types_int())),
                    entry("frame_expr", builder.list_new(_option_int(builder))),
                    entry("frame_parent", builder.list_new(_option_int(builder))),
                    entry(
                        "keys",
                        builder.map_new(builder.module_builder.types_string(), builder.module_builder.types_int_box()),
                    ),
                )
            ),
        )
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry("table_type", _table_type(builder)),
                entry("new", builder.field(builder.use("new_definition"), "func")),
                entry("vlq", builder.use("vlq")),
            )
        )
    )
    return top
