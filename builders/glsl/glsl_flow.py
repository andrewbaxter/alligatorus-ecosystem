"""The glsl target's statements and their control flow: labeled exits, loops and the function body layout.

A function body is a flat list of `glsl_instruction`s, by `kind`:

- `s`: a statement (`text`); `writes` names the variables it assigns.
- `decl`: a variable declaration (`text`), of the variable `label` with the type `value`.
- `if` (`if (c) {`), `else` (`} else {`), `loop` (`while (true) {`) and `close` (`}`): the block structure.
- `exit`: leaves the labeled block `label`, storing `value` (an expression) into its result variable first.
- `land`: where the labeled block `label` ends; `value` is its result's type, declared as the variable `label`.

GLSL has no labels, only `break`, `continue` and `return`, so a function body's exits are laid out (`host_resolve`) by
where their block lands. A valued return site's stub (the compiler lands each site on its own, converting its value
to the block's type there, then exits the block) is folded into the site first (`host_flow_fold`): the site's exit
becomes the stub's statements and exit. An exit landing where control falls through anyway is its store; one to the
innermost enclosing loop's label is `break`, to the label at the end of that loop's body `continue`, and to a label
landing at the end of the function the function's return. Any other block gets its body outlined into a synthetic
function:
the locals the body reads are its `in` parameters, those it writes `inout` (GLSL has no pointers or aliasing, so
copy-in/copy-out is exact), and its exits are `return` with the block's value, the call storing it. When the body
also exits blocks outside it, the function returns which label it left by (0: its own), those exits store their
values first, and the caller branches on it, each branch an exit of its own laid out the same way.
"""

from .. import target_builder

from ..target_builder import (
    argument,
    and_bool,
    body,
    count_let,
    count_loop,
    host_call,
    host_call_record,
    int_type,
    lowered_object_type,
    construct,
    number,
    or_bool,
    push,
    return_method,
    string_type,
    object_type,
    to_string,
)

TARGET = "glsl"


def _option_string_type(builder):
    return builder.call(builder.module_builder.types_option(), string_type(builder))


def instructions_type(builder):
    return builder.list_type(object_type(builder, "glsl_instruction"))


def instructions_lowered_type(builder):
    """The statement list type in staged code."""
    return builder.list_type(lowered_object_type(builder, "glsl_instruction"))


def instructions_new(builder):
    return builder.list_new(lowered_object_type(builder, "glsl_instruction"))


def _string_list(builder):
    return builder.list_new(string_type(builder))


def _instruction_new(builder, kind, text, label, value, writes):
    return construct(
        builder,
        "glsl_instruction",
        builder.entry("kind", builder.string_constant(kind)),
        builder.entry("text", text),
        builder.entry("label", label),
        builder.entry("value", value),
        builder.entry("writes", writes),
    )


def _none(builder):
    return builder.option_none(string_type(builder))


def _some(builder, value):
    return builder.option_some(string_type(builder), value)


def statement_instruction(builder, text):
    """A statement assigning no variable."""
    return _instruction_new(builder, "s", text, _none(builder), _none(builder), _string_list(builder))


def statement_instruction_writes(builder, text, writes):
    """A statement assigning the variables `writes` (a list of names)."""
    return _instruction_new(builder, "s", text, _none(builder), _none(builder), writes)


def declaration_instruction(builder, type_text, name, initial=None):
    """The declaration of the variable `name` of the type `type_text` (its glsl spelling), initialized to `initial`."""
    text = (
        builder.concatenate(type_text, builder.string(" "), name, builder.string(";"))
        if initial is None
        else builder.concatenate(
            type_text, builder.string(" "), name, builder.string(" = "), initial, builder.string(";")
        )
    )
    return _instruction_new(
        builder, "decl", text, _some(builder, name), _some(builder, type_text), _string_list(builder)
    )


def control_instruction(builder, kind, text):
    """A block structure statement: `if`, `else`, `loop` or `close`."""
    assert kind in ("if", "else", "loop", "close"), kind
    return _instruction_new(
        builder,
        kind,
        builder.string_constant(text) if isinstance(text, str) else text,
        _none(builder),
        _none(builder),
        _string_list(builder),
    )


def exit_instruction(builder, label, value):
    """An exit of the block `label` storing `value` (an option of the expression)."""
    return _instruction_new(
        builder, "exit", builder.string_constant(""), _some(builder, label), value, _string_list(builder)
    )


def land_instruction(builder, label, type_text):
    """The landing of the block `label`, its result of the type `type_text` (an option of its glsl spelling)."""
    return _instruction_new(
        builder, "land", builder.string_constant(""), _some(builder, label), type_text, _string_list(builder)
    )


def _call_method_no_argument(builder, receiver, name):
    return builder.call_method(receiver, name, builder.tuple())


def _kind_is(builder, instruction, *kinds):
    out = builder.equal(_call_method_no_argument(builder, instruction, "kind"), builder.string(kinds[0]))
    for kind in kinds[1:]:
        out = or_bool(
            builder, out, builder.equal(_call_method_no_argument(builder, instruction, "kind"), builder.string(kind))
        )
    return out


def _label(builder, instruction):
    return builder.field(_call_method_no_argument(builder, instruction, "label"), "value")


def _get(builder, list_, index):
    return builder.call_method(list_, "get", index)


def _list_set(builder, list_, index, value):
    return builder.call_method(list_, "set", builder.tuple(index, value))


def _cell(builder, name, initial):
    return builder.let(name, builder.record(builder.entry("value", initial)))


def _cell_value(builder, name):
    return builder.field(builder.use(name), "value")


def _cell_set(builder, name, value):
    return builder.module_builder.set(_cell_value(builder, name), value)


def _int(builder, value):
    return builder.int_of(value)


def _add(builder, operand, amount):
    return builder.module_builder.operator_add(operand, _int(builder, amount))


def _structure_type(builder):
    integer_list = builder.list_type(int_type(builder))
    return builder.record(
        builder.entry("close", integer_list),
        builder.entry("open", integer_list),
        builder.entry("loop", integer_list),
        builder.entry("region", integer_list),
    )


def _walk_type(builder):
    return builder.record(
        builder.entry("stop", int_type(builder)), builder.entry("lands", builder.list_type(string_type(builder)))
    )


def _structure(builder, instructions):
    return host_call(builder, "host_flow_structure", instructions)


def _walk(builder, instructions, structure, from_):
    return host_call_record(
        builder,
        "host_flow_walk",
        builder.entry("instructions", instructions),
        builder.entry("structure", structure),
        builder.entry("from", from_),
    )


def _has(builder, list_, string):
    return host_call_record(builder, "host_flow_has", builder.entry("list", list_), builder.entry("string", string))


def _exit_kind(builder, instructions, structure, at):
    return host_call_record(
        builder,
        "host_flow_exit_kind",
        builder.entry("instructions", instructions),
        builder.entry("structure", structure),
        builder.entry("at", at),
    )


def _lay_out_exits(builder, instructions, end):
    return host_call_record(
        builder, "host_flow_lay_out_exits", builder.entry("instructions", instructions), builder.entry("end", end)
    )


def _end_type(builder):
    return builder.call(builder.module_builder.types_option(), instructions_type(builder))


def _for_index(builder, list_, element, index, *statements):
    """`foreach element in list_` with the cell `index` counting from 0 (bound before)."""
    return builder.sequence(
        _cell(builder, index, _int(builder, 0)),
        builder.foreach(list_, element, builder.sequence(*statements, builder.increment(_cell_value(builder, index)))),
    )


def _alphabetic(builder, character):
    def between(low, high):
        return and_bool(
            builder,
            builder.module_builder.operator_ge(character, number(builder, ord(low))),
            builder.module_builder.operator_le(character, number(builder, ord(high))),
        )

    return or_bool(
        builder,
        or_bool(builder, between("a", "z"), between("A", "Z")),
        builder.equal(character, number(builder, ord("_"))),
    )


def _digit(builder, character):
    return and_bool(
        builder,
        builder.module_builder.operator_ge(character, number(builder, ord("0"))),
        builder.module_builder.operator_le(character, number(builder, ord("9"))),
    )


def define_flow(builder, out, function_definition):
    """The control flow host functions (`function_definition` defines one of the target's host functions)."""
    integer_list_type = builder.list_type(int_type(builder))
    function_definition(
        builder, out, "host_flow_identifiers", string_type(builder), builder.list_type(string_type(builder))
    )
    function_definition(
        builder,
        out,
        "host_flow_has",
        builder.record(
            builder.entry("list", builder.list_type(string_type(builder))),
            builder.entry("string", string_type(builder)),
        ),
        builder.module_builder.types_bool(),
    )
    function_definition(builder, out, "host_flow_structure", instructions_type(builder), _structure_type(builder))
    function_definition(
        builder,
        out,
        "host_flow_walk",
        builder.record(
            builder.entry("instructions", instructions_type(builder)),
            builder.entry("structure", _structure_type(builder)),
            builder.entry("from", int_type(builder)),
        ),
        _walk_type(builder),
    )
    function_definition(
        builder,
        out,
        "host_flow_land_at",
        builder.record(
            builder.entry("instructions", instructions_type(builder)), builder.entry("label", string_type(builder))
        ),
        int_type(builder),
    )
    function_definition(
        builder,
        out,
        "host_flow_exit_kind",
        builder.record(
            builder.entry("instructions", instructions_type(builder)),
            builder.entry("structure", _structure_type(builder)),
            builder.entry("at", int_type(builder)),
        ),
        string_type(builder),
    )
    function_definition(
        builder,
        out,
        "host_flow_lay_out_exits",
        builder.record(
            builder.entry("instructions", instructions_type(builder)), builder.entry("end", _end_type(builder))
        ),
        instructions_type(builder),
    )
    function_definition(builder, out, "host_flow_indent", int_type(builder), string_type(builder))
    function_definition(
        builder, out, "host_flow_render", instructions_type(builder), builder.list_type(string_type(builder))
    )
    function_definition(builder, out, "host_flow_fold", instructions_type(builder), instructions_type(builder))
    function_definition(builder, out, "host_flow_slots", instructions_type(builder), instructions_type(builder))
    function_definition(builder, out, "host_flow_needs_outline", instructions_type(builder), int_type(builder))
    module_type = object_type(builder, "glsl_module")
    function_definition(
        builder,
        out,
        "host_flow_outline",
        builder.record(
            builder.entry("module", module_type),
            builder.entry("instructions", instructions_type(builder)),
            builder.entry("parameters", instructions_type(builder)),
            builder.entry("at", int_type(builder)),
        ),
        instructions_type(builder),
    )
    function_definition(
        builder,
        out,
        "host_resolve",
        builder.record(
            builder.entry("module", module_type),
            builder.entry("instructions", instructions_type(builder)),
            builder.entry("parameters", instructions_type(builder)),
            builder.entry("end", _end_type(builder)),
        ),
        instructions_type(builder),
    )

    # The identifiers of a statement's text, but member names (after `.`): the variables it reads or writes.
    character = builder.module_builder.as_(builder.use("byte"), int_type(builder))
    finish = builder.if_only(
        builder.not_(builder.field(builder.use("state"), "member")),
        push(
            builder,
            builder.use("out"),
            host_call(builder, "host_string_from_utf8", builder.field(builder.use("state"), "current")),
        ),
    )
    target_builder.function_implementation(
        builder,
        out,
        "host_flow_identifiers",
        body(
            builder,
            builder.let("out", _string_list(builder)),
            builder.let(
                "state",
                builder.record(
                    builder.entry("current", builder.list_new(builder.module_builder.types_byte())),
                    builder.entry("mode", _int(builder, 0)),
                    builder.entry("member", target_builder.bool_false(builder)),
                    builder.entry("dot", target_builder.bool_false(builder)),
                ),
            ),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                builder.sequence(
                    builder.let("alphabetic", _alphabetic(builder, character)),
                    builder.let("digit", _digit(builder, character)),
                    # an identifier: continues over letters and digits
                    builder.if_only(
                        builder.equal(builder.field(builder.use("state"), "mode"), number(builder, 1)),
                        builder.if_else(
                            or_bool(builder, builder.use("alphabetic"), builder.use("digit")),
                            push(builder, builder.field(builder.use("state"), "current"), builder.use("byte")),
                            builder.sequence(
                                finish,
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "mode"), _int(builder, 0)
                                ),
                            ),
                        ),
                    ),
                    # a number: continues over letters, digits and `.` (`1.5e3`, `2u`)
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("state"), "mode"), number(builder, 2)),
                            builder.not_(
                                or_bool(
                                    builder,
                                    or_bool(builder, builder.use("alphabetic"), builder.use("digit")),
                                    builder.equal(character, number(builder, ord("."))),
                                )
                            ),
                        ),
                        builder.module_builder.set(builder.field(builder.use("state"), "mode"), _int(builder, 0)),
                    ),
                    builder.if_only(
                        builder.equal(builder.field(builder.use("state"), "mode"), number(builder, 0)),
                        builder.if_else(
                            builder.use("alphabetic"),
                            builder.sequence(
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "mode"), _int(builder, 1)
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "current"),
                                    builder.list_new(builder.module_builder.types_byte(), builder.use("byte")),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "member"),
                                    builder.field(builder.use("state"), "dot"),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "dot"), target_builder.bool_false(builder)
                                ),
                            ),
                            builder.if_else(
                                builder.use("digit"),
                                builder.sequence(
                                    builder.module_builder.set(
                                        builder.field(builder.use("state"), "mode"), _int(builder, 2)
                                    ),
                                    builder.module_builder.set(
                                        builder.field(builder.use("state"), "dot"), target_builder.bool_false(builder)
                                    ),
                                ),
                                builder.if_else(
                                    builder.equal(character, number(builder, ord("."))),
                                    builder.module_builder.set(
                                        builder.field(builder.use("state"), "dot"), target_builder.bool_true(builder)
                                    ),
                                    builder.if_only(
                                        builder.not_(builder.equal(character, number(builder, ord(" ")))),
                                        builder.module_builder.set(
                                            builder.field(builder.use("state"), "dot"),
                                            target_builder.bool_false(builder),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(builder.equal(builder.field(builder.use("state"), "mode"), number(builder, 1)), finish),
            builder.return_(builder.use("out")),
        ),
    )
    target_builder.function_implementation(
        builder,
        out,
        "host_flow_has",
        body(
            builder,
            builder.foreach(
                argument(builder, "list"),
                "element",
                builder.if_only(
                    builder.equal(builder.use("element"), argument(builder, "string")),
                    return_method(builder, target_builder.bool_true(builder)),
                ),
            ),
            builder.return_(target_builder.bool_false(builder)),
        ),
    )

    # Per statement: `close` (of an `if`, `loop` or `else`: its block's `close`), `open` (of a `close`: its block's
    # `if` or `loop`), `loop` (the innermost loop enclosing it, -1 for none) and `region` (the first statement of
    # the innermost block enclosing it).
    def stack_put(list_name, value):
        return builder.if_else(
            builder.module_builder.operator_lt(_cell_value(builder, "depth"), _cell_value(builder, "stack_length")),
            _list_set(builder, builder.use(list_name), _cell_value(builder, "depth"), value),
            push(builder, builder.use(list_name), value),
        )

    target_builder.function_implementation(
        builder,
        out,
        "host_flow_structure",
        body(
            builder,
            *[
                builder.let(name, builder.list_new(int_type(builder)))
                for name in [
                    "close",
                    "open",
                    "loops",
                    "regions",
                    "stack_open",
                    "stack_else",
                    "stack_loop",
                    "stack_region",
                ]
            ],
            builder.foreach(
                builder.use("arg"),
                "_",
                builder.sequence(
                    push(builder, builder.use("close"), _int(builder, -1)),
                    push(builder, builder.use("open"), _int(builder, -1)),
                ),
            ),
            _cell(builder, "depth", _int(builder, 0)),
            _cell(builder, "stack_length", _int(builder, 0)),
            _cell(builder, "current_loop", _int(builder, -1)),
            _cell(builder, "current_region", _int(builder, 0)),
            _for_index(
                builder,
                builder.use("arg"),
                "instruction",
                "i",
                builder.if_only(
                    _kind_is(builder, builder.use("instruction"), "else"),
                    builder.sequence(
                        _list_set(
                            builder,
                            builder.use("stack_else"),
                            builder.module_builder.operator_sub(_cell_value(builder, "depth"), _int(builder, 1)),
                            _cell_value(builder, "i"),
                        ),
                        _cell_set(builder, "current_region", _add(builder, _cell_value(builder, "i"), 1)),
                    ),
                ),
                builder.if_only(
                    _kind_is(builder, builder.use("instruction"), "close"),
                    builder.sequence(
                        _cell_set(
                            builder,
                            "depth",
                            builder.module_builder.operator_sub(_cell_value(builder, "depth"), _int(builder, 1)),
                        ),
                        builder.let(
                            "open_index", _get(builder, builder.use("stack_open"), _cell_value(builder, "depth"))
                        ),
                        _list_set(builder, builder.use("close"), builder.use("open_index"), _cell_value(builder, "i")),
                        _list_set(builder, builder.use("open"), _cell_value(builder, "i"), builder.use("open_index")),
                        builder.let(
                            "else_index", _get(builder, builder.use("stack_else"), _cell_value(builder, "depth"))
                        ),
                        builder.if_only(
                            builder.module_builder.operator_ge(builder.use("else_index"), number(builder, 0)),
                            _list_set(
                                builder, builder.use("close"), builder.use("else_index"), _cell_value(builder, "i")
                            ),
                        ),
                        _cell_set(
                            builder,
                            "current_loop",
                            _get(builder, builder.use("stack_loop"), _cell_value(builder, "depth")),
                        ),
                        _cell_set(
                            builder,
                            "current_region",
                            _get(builder, builder.use("stack_region"), _cell_value(builder, "depth")),
                        ),
                    ),
                ),
                push(builder, builder.use("loops"), _cell_value(builder, "current_loop")),
                push(builder, builder.use("regions"), _cell_value(builder, "current_region")),
                builder.if_only(
                    _kind_is(builder, builder.use("instruction"), "if", "loop"),
                    builder.sequence(
                        stack_put("stack_open", _cell_value(builder, "i")),
                        stack_put("stack_else", _int(builder, -1)),
                        stack_put("stack_loop", _cell_value(builder, "current_loop")),
                        stack_put("stack_region", _cell_value(builder, "current_region")),
                        builder.if_only(
                            builder.equal(_cell_value(builder, "depth"), _cell_value(builder, "stack_length")),
                            builder.increment(_cell_value(builder, "stack_length")),
                        ),
                        builder.increment(_cell_value(builder, "depth")),
                        _cell_set(builder, "current_region", _add(builder, _cell_value(builder, "i"), 1)),
                        builder.if_only(
                            _kind_is(builder, builder.use("instruction"), "loop"),
                            _cell_set(builder, "current_loop", _cell_value(builder, "i")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.record(
                    builder.entry("close", builder.use("close")),
                    builder.entry("open", builder.use("open")),
                    builder.entry("loop", builder.use("loops")),
                    builder.entry("region", builder.use("regions")),
                )
            ),
        ),
    )

    # From the statement `from` on, the landings control passes without running anything (it falls out of `if`
    # branches, not loop bodies) and the statement it stops at (the count at the body's end).
    target_builder.function_implementation(
        builder,
        out,
        "host_flow_walk",
        body(
            builder,
            count_let(builder, "length"),
            count_loop(builder, "length", argument(builder, "instructions")),
            builder.let("lands", _string_list(builder)),
            _cell(builder, "i", argument(builder, "from")),
            builder.module_builder.labeled(
                "walk",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ge(
                                _cell_value(builder, "i"), _cell_value(builder, "length")
                            ),
                            builder.module_builder.return_label("walk"),
                        ),
                        builder.let(
                            "instruction", _get(builder, argument(builder, "instructions"), _cell_value(builder, "i"))
                        ),
                        builder.if_else(
                            _kind_is(builder, builder.use("instruction"), "land"),
                            builder.sequence(
                                push(builder, builder.use("lands"), _label(builder, builder.use("instruction"))),
                                builder.increment(_cell_value(builder, "i")),
                            ),
                            builder.if_else(
                                _kind_is(builder, builder.use("instruction"), "close"),
                                builder.if_else(
                                    _kind_is(
                                        builder,
                                        _get(
                                            builder,
                                            argument(builder, "instructions"),
                                            _get(
                                                builder,
                                                argument(builder, "structure", "open"),
                                                _cell_value(builder, "i"),
                                            ),
                                        ),
                                        "loop",
                                    ),
                                    builder.module_builder.return_label("walk"),
                                    builder.increment(_cell_value(builder, "i")),
                                ),
                                builder.if_else(
                                    _kind_is(builder, builder.use("instruction"), "else"),
                                    _cell_set(
                                        builder,
                                        "i",
                                        _add(
                                            builder,
                                            _get(
                                                builder,
                                                argument(builder, "structure", "close"),
                                                _cell_value(builder, "i"),
                                            ),
                                            1,
                                        ),
                                    ),
                                    builder.module_builder.return_label("walk"),
                                ),
                            ),
                        ),
                    )
                ),
            ),
            builder.return_(
                builder.record(
                    builder.entry("stop", _cell_value(builder, "i")), builder.entry("lands", builder.use("lands"))
                )
            ),
        ),
    )
    target_builder.function_implementation(
        builder,
        out,
        "host_flow_land_at",
        body(
            builder,
            _for_index(
                builder,
                argument(builder, "instructions"),
                "instruction",
                "i",
                builder.if_only(
                    and_bool(
                        builder,
                        _kind_is(builder, builder.use("instruction"), "land"),
                        builder.equal(_label(builder, builder.use("instruction")), argument(builder, "label")),
                    ),
                    return_method(builder, _cell_value(builder, "i")),
                ),
            ),
            builder.return_(_int(builder, -1)),
        ),
    )

    # How the exit at `at` is laid out: `tail` (control reaches its landing anyway), `break`, `continue`, `end` (its
    # block lands at the end of the body), `foreign` (it lands outside the body) or `outline`.
    instructions = argument(builder, "instructions")
    structure = argument(builder, "structure")
    target_builder.function_implementation(
        builder,
        out,
        "host_flow_exit_kind",
        body(
            builder,
            count_let(builder, "length"),
            count_loop(builder, "length", instructions),
            builder.let("label", _label(builder, _get(builder, instructions, argument(builder, "at")))),
            builder.if_only(
                _has(
                    builder,
                    builder.field(
                        _walk(builder, instructions, structure, _add(builder, argument(builder, "at"), 1)), "lands"
                    ),
                    builder.use("label"),
                ),
                return_method(builder, builder.string_constant("tail")),
            ),
            builder.let(
                "land_index",
                host_call_record(
                    builder,
                    "host_flow_land_at",
                    builder.entry("instructions", instructions),
                    builder.entry("label", builder.use("label")),
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_lt(builder.use("land_index"), number(builder, 0)),
                return_method(builder, builder.string_constant("foreign")),
            ),
            builder.let("loop_index", _get(builder, builder.field(structure, "loop"), argument(builder, "at"))),
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("loop_index"), number(builder, 0)),
                builder.sequence(
                    builder.let(
                        "loop_close", _get(builder, builder.field(structure, "close"), builder.use("loop_index"))
                    ),
                    builder.if_only(
                        _has(
                            builder,
                            builder.field(
                                _walk(builder, instructions, structure, _add(builder, builder.use("loop_close"), 1)),
                                "lands",
                            ),
                            builder.use("label"),
                        ),
                        return_method(builder, builder.string_constant("break")),
                    ),
                    builder.if_only(
                        builder.equal(
                            builder.field(
                                _walk(builder, instructions, structure, _add(builder, builder.use("land_index"), 1)),
                                "stop",
                            ),
                            builder.use("loop_close"),
                        ),
                        return_method(builder, builder.string_constant("continue")),
                    ),
                ),
            ),
            builder.if_only(
                builder.equal(
                    builder.field(
                        _walk(builder, instructions, structure, _add(builder, builder.use("land_index"), 1)), "stop"
                    ),
                    _cell_value(builder, "length"),
                ),
                return_method(builder, builder.string_constant("end")),
            ),
            builder.return_(builder.string_constant("outline")),
        ),
    )

    # The body with its exits laid out (each `tail`, `break`, `continue` or `end`: `end` runs the body's ending
    # `end`) and its landings dropped.
    target_builder.function_implementation(
        builder,
        out,
        "host_flow_lay_out_exits",
        body(
            builder,
            builder.let("structure", _structure(builder, instructions)),
            builder.let("out", instructions_new(builder)),
            _for_index(
                builder,
                instructions,
                "instruction",
                "i",
                builder.if_else(
                    _kind_is(builder, builder.use("instruction"), "exit"),
                    builder.sequence(
                        builder.let("label", _label(builder, builder.use("instruction"))),
                        builder.if_only(
                            builder.field(
                                _call_method_no_argument(builder, builder.use("instruction"), "value"), "is_some"
                            ),
                            push(
                                builder,
                                builder.use("out"),
                                statement_instruction_writes(
                                    builder,
                                    builder.concatenate(
                                        builder.use("label"),
                                        builder.string(" = "),
                                        builder.field(
                                            _call_method_no_argument(builder, builder.use("instruction"), "value"),
                                            "value",
                                        ),
                                        builder.string(";"),
                                    ),
                                    builder.list_new(string_type(builder), builder.use("label")),
                                ),
                            ),
                        ),
                        builder.let(
                            "exit_kind",
                            _exit_kind(builder, instructions, builder.use("structure"), _cell_value(builder, "i")),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("exit_kind"), builder.string("break")),
                            push(
                                builder,
                                builder.use("out"),
                                statement_instruction(builder, builder.string_constant("break;")),
                            ),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("exit_kind"), builder.string("continue")),
                            push(
                                builder,
                                builder.use("out"),
                                statement_instruction(builder, builder.string_constant("continue;")),
                            ),
                        ),
                        builder.if_only(
                            builder.equal(builder.use("exit_kind"), builder.string("end")),
                            builder.match_of(
                                argument(builder, "end"),
                                "end_instructions",
                                None,
                                builder.entry(
                                    "some",
                                    builder.foreach(
                                        builder.use("end_instructions"),
                                        "end_instruction",
                                        push(builder, builder.use("out"), builder.use("end_instruction")),
                                    ),
                                ),
                                builder.entry(
                                    "none",
                                    builder.module_builder.panic(
                                        builder.string("glsl: a block's end is reached without the block's value")
                                    ),
                                ),
                            ),
                        ),
                        builder.if_only(
                            or_bool(
                                builder,
                                builder.equal(builder.use("exit_kind"), builder.string("outline")),
                                builder.equal(builder.use("exit_kind"), builder.string("foreign")),
                            ),
                            builder.module_builder.panic(builder.string("glsl: a labeled exit is left unresolved")),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(_kind_is(builder, builder.use("instruction"), "land")),
                        push(builder, builder.use("out"), builder.use("instruction")),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    target_builder.function_implementation(
        builder,
        out,
        "host_flow_indent",
        body(
            builder,
            _cell(builder, "indent", builder.string_constant("")),
            _cell(builder, "level", _int(builder, 0)),
            builder.module_builder.labeled(
                "repeat",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_ge(_cell_value(builder, "level"), builder.use("arg")),
                            builder.module_builder.return_label("repeat"),
                        ),
                        _cell_set(
                            builder, "indent", builder.concatenate(_cell_value(builder, "indent"), builder.string("  "))
                        ),
                        builder.increment(_cell_value(builder, "level")),
                    )
                ),
            ),
            builder.return_(_cell_value(builder, "indent")),
        ),
    )
    # The lines of a laid out body, indented one level deeper than the function.
    target_builder.function_implementation(
        builder,
        out,
        "host_flow_render",
        body(
            builder,
            builder.let("out", _string_list(builder)),
            _cell(builder, "depth", _int(builder, 1)),
            builder.foreach(
                builder.use("arg"),
                "instruction",
                builder.sequence(
                    builder.if_only(
                        _kind_is(builder, builder.use("instruction"), "close", "else"),
                        _cell_set(
                            builder,
                            "depth",
                            builder.module_builder.operator_sub(_cell_value(builder, "depth"), _int(builder, 1)),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("out"),
                        builder.concatenate(
                            host_call(builder, "host_flow_indent", _cell_value(builder, "depth")),
                            _call_method_no_argument(builder, builder.use("instruction"), "text"),
                        ),
                    ),
                    builder.if_only(
                        _kind_is(builder, builder.use("instruction"), "if", "loop", "else"),
                        builder.increment(_cell_value(builder, "depth")),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # The stubs folded into their sites. A valued return site exits to a stub of its own (the compiler's per-site
    # landing: `land` of the stub, the site's value converted to the block's type, `exit` of the block), emitted
    # after the body with the block's landing last; nothing else reaches it. Here a stub is a landing with one exit
    # to it whose region, up to an exit of another label, is statements (`s`, `decl`): the site's exit becomes the
    # stub's statements and its exit, the value it stored the declaration of the stub's variable (its landing's
    # type). The body's exits then all leave to block landings, which the layout below reaches by structure.
    target_builder.function_implementation(
        builder,
        out,
        "host_flow_fold",
        body(
            builder,
            _cell(builder, "current", builder.use("arg")),
            builder.module_builder.labeled(
                "search",
                builder.module_builder.loop(
                    builder.sequence(
                        count_let(builder, "length"),
                        count_loop(builder, "length", _cell_value(builder, "current")),
                        builder.let(
                            "fold",
                            builder.record(
                                builder.entry("land", _int(builder, -1)),
                                builder.entry("site", _int(builder, -1)),
                                builder.entry("end", _int(builder, -1)),
                            ),
                        ),
                        _for_index(
                            builder,
                            _cell_value(builder, "current"),
                            "instruction",
                            "j",
                            builder.if_only(
                                and_bool(
                                    builder,
                                    builder.module_builder.operator_lt(
                                        builder.field(builder.use("fold"), "land"), _int(builder, 0)
                                    ),
                                    _kind_is(builder, builder.use("instruction"), "land"),
                                ),
                                builder.sequence(
                                    # the region: statements up to the first other instruction
                                    _cell(builder, "region_end", _add(builder, _cell_value(builder, "j"), 1)),
                                    builder.module_builder.labeled(
                                        "region",
                                        builder.module_builder.loop(
                                            builder.sequence(
                                                builder.if_only(
                                                    builder.module_builder.operator_ge(
                                                        _cell_value(builder, "region_end"),
                                                        _cell_value(builder, "length"),
                                                    ),
                                                    builder.module_builder.return_label("region"),
                                                ),
                                                builder.if_only(
                                                    builder.not_(
                                                        _kind_is(
                                                            builder,
                                                            _get(
                                                                builder,
                                                                _cell_value(builder, "current"),
                                                                _cell_value(builder, "region_end"),
                                                            ),
                                                            "s",
                                                            "decl",
                                                        )
                                                    ),
                                                    builder.module_builder.return_label("region"),
                                                ),
                                                builder.increment(_cell_value(builder, "region_end")),
                                            )
                                        ),
                                    ),
                                    builder.if_only(
                                        and_bool(
                                            builder,
                                            builder.module_builder.operator_lt(
                                                _cell_value(builder, "region_end"), _cell_value(builder, "length")
                                            ),
                                            and_bool(
                                                builder,
                                                _kind_is(
                                                    builder,
                                                    _get(
                                                        builder,
                                                        _cell_value(builder, "current"),
                                                        _cell_value(builder, "region_end"),
                                                    ),
                                                    "exit",
                                                ),
                                                builder.not_(
                                                    builder.equal(
                                                        _label(
                                                            builder,
                                                            _get(
                                                                builder,
                                                                _cell_value(builder, "current"),
                                                                _cell_value(builder, "region_end"),
                                                            ),
                                                        ),
                                                        _label(builder, builder.use("instruction")),
                                                    )
                                                ),
                                            ),
                                        ),
                                        builder.sequence(
                                            # the exits to the landing: one
                                            _cell(builder, "exit_count", _int(builder, 0)),
                                            _cell(builder, "site", _int(builder, -1)),
                                            _for_index(
                                                builder,
                                                _cell_value(builder, "current"),
                                                "other_instruction",
                                                "i",
                                                builder.if_only(
                                                    and_bool(
                                                        builder,
                                                        _kind_is(builder, builder.use("other_instruction"), "exit"),
                                                        builder.equal(
                                                            _label(builder, builder.use("other_instruction")),
                                                            _label(builder, builder.use("instruction")),
                                                        ),
                                                    ),
                                                    builder.sequence(
                                                        builder.increment(_cell_value(builder, "exit_count")),
                                                        _cell_set(builder, "site", _cell_value(builder, "i")),
                                                    ),
                                                ),
                                            ),
                                            builder.if_only(
                                                builder.equal(_cell_value(builder, "exit_count"), _int(builder, 1)),
                                                builder.sequence(
                                                    builder.module_builder.set(
                                                        builder.field(builder.use("fold"), "land"),
                                                        _cell_value(builder, "j"),
                                                    ),
                                                    builder.module_builder.set(
                                                        builder.field(builder.use("fold"), "site"),
                                                        _cell_value(builder, "site"),
                                                    ),
                                                    builder.module_builder.set(
                                                        builder.field(builder.use("fold"), "end"),
                                                        _cell_value(builder, "region_end"),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.if_only(
                            builder.module_builder.operator_lt(
                                builder.field(builder.use("fold"), "land"), _int(builder, 0)
                            ),
                            builder.module_builder.return_label("search"),
                        ),
                        builder.let(
                            "land_instruction",
                            _get(builder, _cell_value(builder, "current"), builder.field(builder.use("fold"), "land")),
                        ),
                        builder.let(
                            "site_instruction",
                            _get(builder, _cell_value(builder, "current"), builder.field(builder.use("fold"), "site")),
                        ),
                        builder.let("out", instructions_new(builder)),
                        _for_index(
                            builder,
                            _cell_value(builder, "current"),
                            "instruction",
                            "position",
                            builder.if_else(
                                builder.equal(
                                    _cell_value(builder, "position"), builder.field(builder.use("fold"), "site")
                                ),
                                builder.sequence(
                                    builder.if_only(
                                        builder.field(
                                            _call_method_no_argument(builder, builder.use("land_instruction"), "value"),
                                            "is_some",
                                        ),
                                        push(
                                            builder,
                                            builder.use("out"),
                                            declaration_instruction(
                                                builder,
                                                builder.field(
                                                    _call_method_no_argument(
                                                        builder, builder.use("land_instruction"), "value"
                                                    ),
                                                    "value",
                                                ),
                                                _label(builder, builder.use("land_instruction")),
                                                builder.field(
                                                    _call_method_no_argument(
                                                        builder, builder.use("site_instruction"), "value"
                                                    ),
                                                    "value",
                                                ),
                                            ),
                                        ),
                                    ),
                                    _cell(
                                        builder,
                                        "copy_index",
                                        _add(builder, builder.field(builder.use("fold"), "land"), 1),
                                    ),
                                    builder.module_builder.labeled(
                                        "copy",
                                        builder.module_builder.loop(
                                            builder.sequence(
                                                builder.if_only(
                                                    builder.module_builder.operator_gt(
                                                        _cell_value(builder, "copy_index"),
                                                        builder.field(builder.use("fold"), "end"),
                                                    ),
                                                    builder.module_builder.return_label("copy"),
                                                ),
                                                push(
                                                    builder,
                                                    builder.use("out"),
                                                    _get(
                                                        builder,
                                                        _cell_value(builder, "current"),
                                                        _cell_value(builder, "copy_index"),
                                                    ),
                                                ),
                                                builder.increment(_cell_value(builder, "copy_index")),
                                            )
                                        ),
                                    ),
                                ),
                                builder.if_only(
                                    or_bool(
                                        builder,
                                        builder.module_builder.operator_lt(
                                            _cell_value(builder, "position"), builder.field(builder.use("fold"), "land")
                                        ),
                                        builder.module_builder.operator_gt(
                                            _cell_value(builder, "position"), builder.field(builder.use("fold"), "end")
                                        ),
                                    ),
                                    push(builder, builder.use("out"), builder.use("instruction")),
                                ),
                            ),
                        ),
                        _cell_set(builder, "current", builder.use("out")),
                    )
                ),
            ),
            builder.return_(_cell_value(builder, "current")),
        ),
    )
    # A valued block's result variable, declared where the innermost block enclosing its landing begins.
    target_builder.function_implementation(
        builder,
        out,
        "host_flow_slots",
        body(
            builder,
            builder.let("structure", _structure(builder, builder.use("arg"))),
            builder.let("out", instructions_new(builder)),
            _for_index(
                builder,
                builder.use("arg"),
                "instruction",
                "i",
                _for_index(
                    builder,
                    builder.use("arg"),
                    "landing",
                    "j",
                    builder.if_only(
                        and_bool(
                            builder,
                            _kind_is(builder, builder.use("landing"), "land"),
                            and_bool(
                                builder,
                                builder.field(
                                    _call_method_no_argument(builder, builder.use("landing"), "value"), "is_some"
                                ),
                                builder.equal(
                                    _get(
                                        builder,
                                        builder.field(builder.use("structure"), "region"),
                                        _cell_value(builder, "j"),
                                    ),
                                    _cell_value(builder, "i"),
                                ),
                            ),
                        ),
                        push(
                            builder,
                            builder.use("out"),
                            declaration_instruction(
                                builder,
                                builder.field(
                                    _call_method_no_argument(builder, builder.use("landing"), "value"), "value"
                                ),
                                _label(builder, builder.use("landing")),
                            ),
                        ),
                    ),
                ),
                push(builder, builder.use("out"), builder.use("instruction")),
            ),
            builder.return_(builder.use("out")),
        ),
    )
    # The landing of the first block (the innermost: an enclosed block lands first) with an exit to be outlined, -1
    # for none.
    target_builder.function_implementation(
        builder,
        out,
        "host_flow_needs_outline",
        body(
            builder,
            builder.let("structure", _structure(builder, builder.use("arg"))),
            _for_index(
                builder,
                builder.use("arg"),
                "landing",
                "j",
                builder.if_only(
                    _kind_is(builder, builder.use("landing"), "land"),
                    _for_index(
                        builder,
                        builder.use("arg"),
                        "instruction",
                        "i",
                        builder.if_only(
                            and_bool(
                                builder,
                                _kind_is(builder, builder.use("instruction"), "exit"),
                                and_bool(
                                    builder,
                                    builder.equal(
                                        _label(builder, builder.use("instruction")),
                                        _label(builder, builder.use("landing")),
                                    ),
                                    builder.equal(
                                        _exit_kind(
                                            builder,
                                            builder.use("arg"),
                                            builder.use("structure"),
                                            _cell_value(builder, "i"),
                                        ),
                                        builder.string("outline"),
                                    ),
                                ),
                            ),
                            return_method(builder, _cell_value(builder, "j")),
                        ),
                    ),
                ),
            ),
            builder.return_(_int(builder, -1)),
        ),
    )
    _define_outline(builder, out)
    target_builder.function_implementation(
        builder,
        out,
        "host_resolve",
        body(
            builder,
            _cell(
                builder,
                "current",
                host_call(
                    builder, "host_flow_slots", host_call(builder, "host_flow_fold", argument(builder, "instructions"))
                ),
            ),
            builder.module_builder.labeled(
                "outline",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.let(
                            "land_index", host_call(builder, "host_flow_needs_outline", _cell_value(builder, "current"))
                        ),
                        builder.if_only(
                            builder.module_builder.operator_lt(builder.use("land_index"), number(builder, 0)),
                            builder.module_builder.return_label("outline"),
                        ),
                        _cell_set(
                            builder,
                            "current",
                            host_call_record(
                                builder,
                                "host_flow_outline",
                                builder.entry("module", argument(builder, "module")),
                                builder.entry("instructions", _cell_value(builder, "current")),
                                builder.entry("parameters", argument(builder, "parameters")),
                                builder.entry("at", builder.use("land_index")),
                            ),
                        ),
                    )
                ),
            ),
            builder.return_(_lay_out_exits(builder, _cell_value(builder, "current"), argument(builder, "end"))),
        ),
    )
    return integer_list_type


def _define_outline(builder, out):
    instructions = argument(builder, "instructions")
    at = argument(builder, "at")
    label = builder.use("label")

    def in_range(index):
        return and_bool(
            builder,
            builder.module_builder.operator_ge(index, _cell_value(builder, "start")),
            builder.module_builder.operator_lt(index, at),
        )

    def return_statement(value):
        return statement_instruction(
            builder, builder.concatenate(builder.string("return "), value, builder.string(";"))
        )

    def store(exit_statement, name):
        """The store of the exit `exit_statement`'s value into the variable `name`, when it has one."""
        return builder.if_only(
            builder.field(_call_method_no_argument(builder, exit_statement, "value"), "is_some"),
            push(
                builder,
                builder.use("body_instructions"),
                statement_instruction_writes(
                    builder,
                    builder.concatenate(
                        name,
                        builder.string(" = "),
                        builder.field(_call_method_no_argument(builder, exit_statement, "value"), "value"),
                        builder.string(";"),
                    ),
                    builder.list_new(string_type(builder), name),
                ),
            ),
        )

    target_builder.function_implementation(
        builder,
        out,
        "host_flow_outline",
        body(
            builder,
            builder.let("structure", _structure(builder, instructions)),
            builder.let("land", _get(builder, instructions, at)),
            builder.let("label", _label(builder, builder.use("land"))),
            # The body starts at the first statement of the landing's block holding an exit to it.
            _cell(builder, "start", _int(builder, -1)),
            _cell(builder, "i", _get(builder, builder.field(builder.use("structure"), "region"), at)),
            builder.module_builder.labeled(
                "search",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.let(
                            "last",
                            builder.if_else(
                                _kind_is(builder, _get(builder, instructions, _cell_value(builder, "i")), "if", "loop"),
                                _get(
                                    builder, builder.field(builder.use("structure"), "close"), _cell_value(builder, "i")
                                ),
                                _cell_value(builder, "i"),
                            ),
                        ),
                        _for_index(
                            builder,
                            instructions,
                            "instruction",
                            "j",
                            builder.if_only(
                                and_bool(
                                    builder,
                                    and_bool(
                                        builder,
                                        builder.module_builder.operator_ge(
                                            _cell_value(builder, "j"), _cell_value(builder, "i")
                                        ),
                                        builder.module_builder.operator_le(
                                            _cell_value(builder, "j"), builder.use("last")
                                        ),
                                    ),
                                    and_bool(
                                        builder,
                                        _kind_is(builder, builder.use("instruction"), "exit"),
                                        builder.equal(_label(builder, builder.use("instruction")), label),
                                    ),
                                ),
                                _cell_set(builder, "start", _cell_value(builder, "i")),
                            ),
                        ),
                        builder.if_only(
                            builder.module_builder.operator_ge(_cell_value(builder, "start"), number(builder, 0)),
                            builder.module_builder.return_label("search"),
                        ),
                        _cell_set(builder, "i", _add(builder, builder.use("last"), 1)),
                    )
                ),
            ),
            # The blocks landing inside the body, and the ones its exits leave to outside it.
            builder.let("inner", _string_list(builder)),
            builder.let("foreign", _string_list(builder)),
            _for_index(
                builder,
                instructions,
                "instruction",
                "j",
                builder.if_only(
                    and_bool(
                        builder,
                        in_range(_cell_value(builder, "j")),
                        _kind_is(builder, builder.use("instruction"), "land"),
                    ),
                    push(builder, builder.use("inner"), _label(builder, builder.use("instruction"))),
                ),
            ),
            _for_index(
                builder,
                instructions,
                "instruction",
                "j",
                builder.if_only(
                    and_bool(
                        builder,
                        and_bool(
                            builder,
                            in_range(_cell_value(builder, "j")),
                            _kind_is(builder, builder.use("instruction"), "exit"),
                        ),
                        and_bool(
                            builder,
                            builder.not_(builder.equal(_label(builder, builder.use("instruction")), label)),
                            and_bool(
                                builder,
                                builder.not_(
                                    _has(builder, builder.use("inner"), _label(builder, builder.use("instruction")))
                                ),
                                builder.not_(
                                    _has(builder, builder.use("foreign"), _label(builder, builder.use("instruction")))
                                ),
                            ),
                        ),
                    ),
                    push(builder, builder.use("foreign"), _label(builder, builder.use("instruction"))),
                ),
            ),
            count_let(builder, "foreign_count"),
            count_loop(builder, "foreign_count", builder.use("foreign")),
            builder.let(
                "multiple",
                builder.module_builder.operator_gt(_cell_value(builder, "foreign_count"), number(builder, 0)),
            ),
            builder.let(
                "valued", builder.field(_call_method_no_argument(builder, builder.use("land"), "value"), "is_some")
            ),
            builder.let(
                "return_type",
                builder.if_else(
                    builder.use("multiple"),
                    builder.string_constant("int"),
                    builder.if_else(
                        builder.use("valued"),
                        builder.field(_call_method_no_argument(builder, builder.use("land"), "value"), "value"),
                        builder.string_constant("void"),
                    ),
                ),
            ),
            builder.let(
                "function_name", builder.call_method(argument(builder, "module"), "mint", builder.string("block"))
            ),
            # The function's body: its own exits return its value (or 0, the caller branching on the label it
            # left by), the others store theirs and return their label's index.
            builder.let("body_instructions", instructions_new(builder)),
            _for_index(
                builder,
                instructions,
                "instruction",
                "j",
                builder.if_only(
                    in_range(_cell_value(builder, "j")),
                    builder.if_else(
                        and_bool(
                            builder,
                            _kind_is(builder, builder.use("instruction"), "exit"),
                            builder.equal(_label(builder, builder.use("instruction")), label),
                        ),
                        builder.if_else(
                            builder.use("multiple"),
                            builder.sequence(
                                store(builder.use("instruction"), label),
                                push(
                                    builder,
                                    builder.use("body_instructions"),
                                    return_statement(builder.string_constant("0")),
                                ),
                            ),
                            builder.if_else(
                                builder.use("valued"),
                                push(
                                    builder,
                                    builder.use("body_instructions"),
                                    return_statement(
                                        builder.field(
                                            _call_method_no_argument(builder, builder.use("instruction"), "value"),
                                            "value",
                                        )
                                    ),
                                ),
                                push(
                                    builder,
                                    builder.use("body_instructions"),
                                    statement_instruction(builder, builder.string_constant("return;")),
                                ),
                            ),
                        ),
                        builder.if_else(
                            and_bool(
                                builder,
                                _kind_is(builder, builder.use("instruction"), "exit"),
                                _has(builder, builder.use("foreign"), _label(builder, builder.use("instruction"))),
                            ),
                            builder.sequence(
                                store(builder.use("instruction"), _label(builder, builder.use("instruction"))),
                                _for_index(
                                    builder,
                                    builder.use("foreign"),
                                    "foreign_label",
                                    "foreign_index",
                                    builder.if_only(
                                        builder.equal(
                                            builder.use("foreign_label"), _label(builder, builder.use("instruction"))
                                        ),
                                        push(
                                            builder,
                                            builder.use("body_instructions"),
                                            return_statement(
                                                to_string(
                                                    builder, _add(builder, _cell_value(builder, "foreign_index"), 1)
                                                )
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            push(builder, builder.use("body_instructions"), builder.use("instruction")),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.use("multiple"),
                push(builder, builder.use("body_instructions"), return_statement(builder.string_constant("0"))),
            ),
            builder.let(
                "function_body",
                _lay_out_exits(
                    builder,
                    builder.use("body_instructions"),
                    builder.if_else(
                        builder.use("multiple"),
                        builder.option_some(
                            instructions_lowered_type(builder),
                            builder.list_new(
                                lowered_object_type(builder, "glsl_instruction"),
                                return_statement(builder.string_constant("0")),
                            ),
                        ),
                        builder.if_else(
                            builder.use("valued"),
                            builder.option_none(instructions_lowered_type(builder)),
                            builder.option_some(
                                instructions_lowered_type(builder),
                                builder.list_new(
                                    lowered_object_type(builder, "glsl_instruction"),
                                    statement_instruction(builder, builder.string_constant("return;")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            # Its parameters: the enclosing function's parameters and the locals declared outside the body, which
            # the body reads (`in`) or writes (`inout`).
            builder.let("reads", _string_list(builder)),
            builder.let("writes", _string_list(builder)),
            builder.foreach(
                builder.use("function_body"),
                "body_instruction",
                builder.sequence(
                    builder.foreach(
                        host_call(
                            builder,
                            "host_flow_identifiers",
                            _call_method_no_argument(builder, builder.use("body_instruction"), "text"),
                        ),
                        "id",
                        push(builder, builder.use("reads"), builder.use("id")),
                    ),
                    builder.foreach(
                        _call_method_no_argument(builder, builder.use("body_instruction"), "writes"),
                        "id",
                        push(builder, builder.use("writes"), builder.use("id")),
                    ),
                ),
            ),
            builder.let("candidates", instructions_new(builder)),
            builder.foreach(
                argument(builder, "parameters"),
                "parameter",
                push(builder, builder.use("candidates"), builder.use("parameter")),
            ),
            _for_index(
                builder,
                instructions,
                "instruction",
                "j",
                builder.if_only(
                    and_bool(
                        builder,
                        builder.not_(in_range(_cell_value(builder, "j"))),
                        _kind_is(builder, builder.use("instruction"), "decl"),
                    ),
                    push(builder, builder.use("candidates"), builder.use("instruction")),
                ),
            ),
            builder.let("signature", _string_list(builder)),
            builder.let("call_arguments", _string_list(builder)),
            builder.let("inout_variables", _string_list(builder)),
            builder.foreach(
                builder.use("candidates"),
                "candidate",
                builder.sequence(
                    builder.let("candidate_name", _label(builder, builder.use("candidate"))),
                    builder.let(
                        "candidate_type",
                        builder.field(_call_method_no_argument(builder, builder.use("candidate"), "value"), "value"),
                    ),
                    builder.if_else(
                        _has(builder, builder.use("writes"), builder.use("candidate_name")),
                        builder.sequence(
                            push(
                                builder,
                                builder.use("signature"),
                                builder.concatenate(
                                    builder.string("inout "),
                                    builder.use("candidate_type"),
                                    builder.string(" "),
                                    builder.use("candidate_name"),
                                ),
                            ),
                            push(builder, builder.use("call_arguments"), builder.use("candidate_name")),
                            push(builder, builder.use("inout_variables"), builder.use("candidate_name")),
                        ),
                        builder.if_only(
                            _has(builder, builder.use("reads"), builder.use("candidate_name")),
                            builder.sequence(
                                push(
                                    builder,
                                    builder.use("signature"),
                                    builder.concatenate(
                                        builder.string("in "),
                                        builder.use("candidate_type"),
                                        builder.string(" "),
                                        builder.use("candidate_name"),
                                    ),
                                ),
                                push(builder, builder.use("call_arguments"), builder.use("candidate_name")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("lines", _string_list(builder)),
            push(
                builder,
                builder.use("lines"),
                builder.concatenate(
                    builder.use("return_type"),
                    builder.string(" "),
                    builder.use("function_name"),
                    builder.string("("),
                    builder.join(builder.use("signature"), ", "),
                    builder.string(") {"),
                ),
            ),
            builder.foreach(
                host_call(builder, "host_flow_render", builder.use("function_body")),
                "line",
                push(builder, builder.use("lines"), builder.use("line")),
            ),
            push(builder, builder.use("lines"), builder.string("}")),
            builder.call_method(argument(builder, "module"), "function_text", builder.join(builder.use("lines"), "\n")),
            # The call replacing the body.
            builder.let(
                "call",
                builder.concatenate(
                    builder.use("function_name"),
                    builder.string("("),
                    builder.join(builder.use("call_arguments"), ", "),
                    builder.string(")"),
                ),
            ),
            builder.let("replacement", instructions_new(builder)),
            builder.if_else(
                builder.use("multiple"),
                builder.sequence(
                    builder.let(
                        "left_variable", builder.call_method(argument(builder, "module"), "fresh", builder.tuple())
                    ),
                    push(
                        builder,
                        builder.use("replacement"),
                        _declaration_writes(
                            builder, builder.use("left_variable"), builder.use("call"), builder.use("inout_variables")
                        ),
                    ),
                    _for_index(
                        builder,
                        builder.use("foreign"),
                        "foreign_label",
                        "foreign_index",
                        push(
                            builder,
                            builder.use("replacement"),
                            control_instruction(
                                builder,
                                "if",
                                builder.concatenate(
                                    builder.string("if ("),
                                    builder.use("left_variable"),
                                    builder.string(" == "),
                                    to_string(builder, _add(builder, _cell_value(builder, "foreign_index"), 1)),
                                    builder.string(") {"),
                                ),
                            ),
                        ),
                        push(
                            builder,
                            builder.use("replacement"),
                            exit_instruction(builder, builder.use("foreign_label"), _none(builder)),
                        ),
                        push(builder, builder.use("replacement"), control_instruction(builder, "close", "}")),
                    ),
                ),
                builder.if_else(
                    builder.use("valued"),
                    builder.sequence(
                        push(builder, builder.use("inout_variables"), label),
                        push(
                            builder,
                            builder.use("replacement"),
                            statement_instruction_writes(
                                builder,
                                builder.concatenate(
                                    label, builder.string(" = "), builder.use("call"), builder.string(";")
                                ),
                                builder.use("inout_variables"),
                            ),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("replacement"),
                        statement_instruction_writes(
                            builder,
                            builder.concatenate(builder.use("call"), builder.string(";")),
                            builder.use("inout_variables"),
                        ),
                    ),
                ),
            ),
            builder.let("out", instructions_new(builder)),
            _for_index(
                builder,
                instructions,
                "instruction",
                "j",
                builder.if_only(
                    builder.equal(_cell_value(builder, "j"), _cell_value(builder, "start")),
                    builder.foreach(
                        builder.use("replacement"),
                        "replacement_instruction",
                        push(builder, builder.use("out"), builder.use("replacement_instruction")),
                    ),
                ),
                builder.if_only(
                    builder.not_(in_range(_cell_value(builder, "j"))),
                    push(builder, builder.use("out"), builder.use("instruction")),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )


def _declaration_writes(builder, name, call, writes):
    """`int name = call;`, the call assigning `writes` (its `inout` arguments)."""
    return _instruction_new(
        builder,
        "decl",
        builder.concatenate(builder.string("int "), name, builder.string(" = "), call, builder.string(";")),
        _some(builder, name),
        _some(builder, builder.string_constant("int")),
        writes,
    )
