"""js_es2020.atz: JavaScript target, typed: every value has one js type, and everything the generated code uses from
its dynamic (globals, functions, constructors, object members) is declared with a type. No dynamic checks.

Types: `number` and `bigint` (js's two numeric primitives, with js's operators: `/` divides as floats, the bitwise
operators work as js defines them, `>>>` is number-only), `bool`, `string` (`+`, comparisons, `length`), `null` and
`undefined` (their value is `() as js.null`), `void` (a function's absent result), `any` (a value of any js type,
what a handle table holds: every js value converts into it with `as`; out of it only the named conversion
`any_cast{value, to}`, unchecked; `===` compares identities); the const functions `fn{parameters:
(T, ...), return_type}`, `constructor{parameters, return_type}` (a call is `new`), `array{element}` (`length`, `a[i]`,
`push`, `iter`; a tuple converts to an array literal), `object{name}` (a nominal object type, identified by its name;
`members{object, fields, methods}` declares its members, so declarations can refer to each other; `index{object,
element}`, after them, makes its values indexed by a number, `o.at(i)` the place `o[i]` as an array's (a typed array); a
record with exactly its fields converts to an object literal; a method value keeps its receiver as `this`), `union{k: T,
...}` (an untagged union whose members have distinct dynamic tags; `match` tests `typeof`/`=== null`/...), `tagged{k: T,
...}` (a tagged union, the object `{tag, value}`; `tagged_declare{name}` then `tagged_implementation{type, variants}`
for a named one that may contain itself: `variant{type, name}` is a variant's constructor, `match` compares the tag; an
option is the tagged union of `some` and `none`), `method_reference{object, name}` (an object type's method called with
the receiver first, `S.m((x, a))` is `x.m(a)`: an interface is an object type with methods) and `impl{name, object,
inner, methods}` (an implementation of an object type's methods over an inner value, each a staged body compiled to a
function dependency; `implementation_new{type}` its constructor, the value an object literal converting to `object`).
`global_function{name, type}`, `variable_function{module, name, type}` and `internal_function{module, name, parameters,
type, body}` define and declare values; `function_declare{name, parameters, type}` declares a module-free function
dependency whose body `function_implementation{dep, body}` gives later (so bodies can call each other and themselves),
defined in a module where it is first used; `data_dependency{name, type, values}` is constant data as a module-free
dependency, the typed array `type` (`uint8array.type`, `int32array.type`, or another declared typed array object) of the
integers `values`, a module-level `const` defined once in a module where it is first used, every use that same array.
`as` converts losslessly (constants, members into unions, anything into `any`); `b.wrap(bigint)`, `x.to_float(number)`
and `n.trunc(bigint)` convert between the numbers. `generated_function{module, name, parameters, type, loc, gen}`
defines a function whose body `gen` (a callable: its function aspect) makes from the parameters, handed to it as one
tuple code value: the shape of such a body is the generator's to decide (a library building glue over a spec builds its
calls from lists).

Every call and `new` lands in a fresh `var`; a binding of such a value is that variable itself (no copy), while a
binding of any other expression copies it into a fresh `var`; operators, fields and literals are pure expressions.
A binding reads as its variable, a place (`set` assigns it). Names: functions, variables and temporaries are minted
per module (`hint$n`).

A `return` to a block exits with `break`: the block's landing is a marker statement, and when a region's statements
(a function body, an `if`/`match` arm or condition, a loop body) are laid out, everything from the region's start to
the marker is wrapped in a labeled block, `$Ln: { ... }` (a wasm-style `block`). The wrap can take in
variables the code after the block uses, so they are `var`s (function scoped) rather than block scoped `const`s.
A block's dynamic result is carried to its landing in a variable named after the landing's label (`$Lnv`): each
exit assigns it, the landing reads it. Exceptions: a guarded region is a js `try` whose `catch` transfers the exception
to its landing's labeled block (`_exception_hooks`, `_try_hook`); panics are `Panic$`, rethrown by every catch.

The module's text is a `js_text`: the lines and, parallel, the source location each maps to (an option: none for
text with no source location), two primitive lists (a unit of any size exports as a few artifacts); the render
resolves the locations' frames, joins the lines and writes the source map (one segment per framed line) as JSON.
"""

from .. import target_builder
from ..core import errs, source_map, values
from ..target_builder import (
    bind_value_aspects,
    eresult_code_value_type,
    eresult_string_type,
    module_must,
    indent_of,
    bind_fresh_implementation,
    argument,
    aspect_call,
    accessor,
    and_bool,
    as_object,
    aspect_id,
    aspect_interface,
    interface_call,
    interface_call_no_argument,
    binding_drop_body,
    body,
    bool_type,
    can_cast_from_self,
    cast_from_self,
    cast_to_panic,
    cast_value,
    code_none,
    code_type,
    const_eval_in,
    count_let,
    count_loop,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_ended,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_interface,
    define_object,
    bool_false,
    error_code_value,
    function_implementation,
    graft,
    has_aspect,
    has_aspect_type,
    host_call,
    host_call_record,
    inner_field,
    int_type,
    is_const,
    is_equal,
    is_target_code,
    loc,
    loc_type,
    aspect_lookup,
    aspect_of_type,
    lowered_object_type,
    lower_use,
    marker_type,
    method,
    construct,
    construct_with,
    no_cast_to,
    number,
    ok_code_value,
    operator_id,
    operator_interface,
    or_bool,
    outer,
    push,
    reinterpret,
    return_method,
    self_type,
    source_type,
    string_type,
    structural_exits,
    object_type,
    target_drop_body,
    to_string,
    eval_type,
    type_description,
    type_aspect,
    type_can_cast_from,
    unwrap_code_value_method,
    unwrap_method,
    xx,
    xx_type,
    deferred_method,
)

TARGET = "js"

DEFINITION_KINDS = [
    "global_function",
    "internal_function",
    "generated_function",
    "variable_function",
    "host_function",
    "host_constructor",
    "function",
    "constructor",
    "array",
    "record",
    "record_declare",
    "record_implementation",
    "object",
    "members",
    "index",
    "union",
    "tagged",
    "tagged_declare",
    "tagged_implementation",
    "variant",
    "method_reference",
    "implementation",
    "implementation_new",
]
# The const functions over constants: the kinds making types, and the callables `variant` (a tagged union's
# constructor), `method_reference` (an object type's method, called with the receiver) and `implementation_new` (an
# implementation's constructor); the others are declarations (host functions).
TYPE_KINDS = [
    "function",
    "constructor",
    "array",
    "record",
    "record_declare",
    "record_implementation",
    "object",
    "members",
    "index",
    "union",
    "tagged",
    "tagged_declare",
    "tagged_implementation",
    "variant",
    "method_reference",
    "implementation",
    "implementation_new",
]
# Host functions making types from host values (types computed dynamically, lists): what a library building glue over
# a spec uses where the const factories want constants (`host_function` beside them, declared with the declarations).
HOST_TYPE_FUNCTIONS = [
    "host_object",
    "host_array",
    "host_union",
    "host_members",
    "host_tagged",
    "host_tagged_declare",
    "host_tagged_implementation",
    "host_record_declare",
    "host_record_implementation",
    "host_variant",
]
# The dependencies' host functions: a function dependency's (`_function_dependency_type`), declared first, given its
# body later, and constant data's (`_data_dependency_type`).
DEPENDENCY_FUNCTIONS = ["function_declare", "function_implementation", "data_dependency"]


def _function_definition(builder, out, name, argument_type, return_type):
    return target_builder.function_definition(builder, out, TARGET, name, argument_type, return_type)


def function_type(builder, js, parameters, return_type, throws=None):
    """For builders over the js target: `js.fn{parameters, return_type[, throws]}` over the constant types `parameters`
    (a Python list) and `return_type`, `js` the expression of the target's module value where the call sits
    (`builder.use("js")` at the module level, lowered inside a body)."""
    fields = [builder.entry("parameters", builder.tuple(*parameters)), builder.entry("return_type", return_type)]
    if throws is not None:
        fields.append(builder.entry("throws", throws))
    return builder.call(builder.field(js, "function"), builder.record(*fields))


def _js_module_type(builder):
    return object_type(builder, "js_module")


def _render_type(builder):
    return builder.record(
        builder.entry("js", string_type(builder)),
        builder.entry("map", string_type(builder)),
        builder.entry("frames", string_type(builder)),
    )


def _instructions_type(builder):
    return builder.list_type(object_type(builder, "js_instruction"))


def _instructions_new(builder):
    return builder.list_new(lowered_object_type(builder, "js_instruction"))


def _instruction(builder, text, loc_):
    return construct(
        builder,
        "js_instruction",
        builder.entry("text", text),
        builder.entry("loc", loc_),
        builder.entry("label", builder.option_none(string_type(builder))),
    )


def _label_instruction(builder, name, loc_):
    """The landing of the labeled block `name`: its closing `}`, whose opening is placed when its region is laid out
    (`host_resolve`)."""
    return construct(
        builder,
        "js_instruction",
        builder.entry("text", builder.string_constant("}")),
        builder.entry("loc", loc_),
        builder.entry("label", builder.option_some(string_type(builder), name)),
    )


def _cell(builder, name, value):
    return builder.let(name, builder.record(builder.entry("value", value)))


def _cell_value(builder, name):
    return builder.field(builder.use(name), "value")


def _unit_type(builder, object_name):
    return construct_with(builder, object_name, builder.tuple())


def _bool_type(builder):
    return _unit_type(builder, "type_bool")


def _string_type(builder):
    return _unit_type(builder, "type_string")


def _js_value(builder, type_, expr, temporary=False, place=False):
    """A js value: its type and the expression reading it. `temporary`: the expression is a fresh `var` of its own (a
    binding reuses it); `place`: the expression can be assigned to (a variable, field or element).
    """
    temporary_expression = builder.boolean(temporary) if isinstance(temporary, bool) else temporary
    place_expression = builder.boolean(place) if isinstance(place, bool) else place
    return construct(
        builder,
        "js_value",
        builder.entry("type", type_),
        builder.entry("expr", expr),
        builder.entry("temp", temporary_expression),
        builder.entry("place", place_expression),
    )


def _bind_implementation(builder, out, object_name):
    """`let` of an `object_name` value: a value already in a fresh `var` of its own is the binding; anything else is
    copied into one."""
    bind_fresh_implementation(
        builder,
        out,
        object_name,
        lambda bind_result_type: unwrap_method(
            builder,
            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "cv")),
            bind_result_type,
        ),
        _instructions_new,
        _append_code,
        _code_of,
        lambda code_value: _js_value_of(builder, code_value),
        lambda bind_result_type: _fresh(builder, _current_module_in(builder, bind_result_type)),
        lambda name, code_value, value_object: _instruction(
            builder,
            _concatenate(builder, "var ", name, " = ", builder.call_method(value_object, "expr", builder.tuple()), ";"),
            loc(builder),
        ),
        lambda name: construct(
            builder, "js_binding", builder.entry("name", name), builder.entry("type", outer(builder))
        ),
    )


def _js_value_of(builder, code_value):
    return reinterpret(builder, code_value_value(builder, code_value), "js_value")


def _js_value_expr(builder, code_value):
    return builder.call_method(_js_value_of(builder, code_value), "expr", builder.tuple())


def _append_code(builder, out, code):
    return host_call_record(builder, "host_append", builder.entry("out", out), builder.entry("code", code))


def _code_of(builder, instructions):
    return host_call(builder, "host_code", instructions)


def _fresh(builder, module_):
    return builder.call_method(module_, "fresh", builder.tuple())


def _current_module(builder):
    return _current_module_in(builder, builder.module_builder.types_code_value())


def _current_module_in(builder, return_inner):
    return builder.call_method(
        unwrap_method(
            builder,
            builder.call(
                builder.module_builder.reinterpret(),
                builder.tuple(
                    loc(builder), builder.field(xx(builder), "target"), lowered_object_type(builder, "js_target")
                ),
            ),
            return_inner,
        ),
        "module",
        builder.tuple(),
    )


def _convert_to(builder, type_, code_value):
    """`code_value` converted to the js type `type_` (the type's own casts: literals, lossless widenings, loads); in a
    body returning `eresult(code_value)`, a failed conversion returns its errors."""
    return unwrap_code_value_method(builder, cast_value(builder, xx(builder), loc(builder), type_, code_value))


def _receiver_result(builder):
    """A field's receiver (`value`) converted to its type (`outer`), the result bound as `value__result`: the field's
    other checks run besides it (`_return_value`, `_key_miss`)."""
    return builder.let(
        "value__result", cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value"))
    )


def _return_value(builder, value):
    """Returns `value` from a field (a method body), `receiver` bound to the converted receiver (`_receiver_result`),
    whose errors return instead."""
    return builder.sequence(
        builder.let("receiver", unwrap_code_value_method(builder, builder.use("value__result"))),
        return_method(builder, value),
    )


def _key_miss(builder, message):
    """Returns the error `message` (the field's key names no member) from a field, together with the errors of its
    receiver's conversion (`_receiver_result`)."""
    gather = target_builder.fail_collect(builder, "__key_collector", builder.sequence())
    return builder.sequence(
        target_builder.gather_let(builder, "__key_collector"),
        builder.match_eresult(
            builder.use("value__result"),
            "__receiver_errors",
            builder.sequence(),
            gather.errors(builder.use("__receiver_errors")),
        ),
        gather(message),
        return_method(builder, builder.eresult_errors(code_value_type(builder), builder.use("__key_collector"))),
    )


def _is_js(builder, xx_, code_value):
    return host_call_record(builder, "host_is_js", builder.entry("xx", xx_), builder.entry("cv", code_value))


def _tag(builder, xx_, type_):
    """The js dynamic tag of a js type (`typeof`'s answer, or `null`/`undefined`): what a union tells members by."""
    return aspect_call(builder, xx_, type_, "aspect_js_type", "tag")


def _value_type(builder, xx_, type_):
    """The js type holding the values of `type_` as js values: a declaration's type (`js_global`, `function_dependency`,
    `data_dependency`: its values are empties) is the type it names; any other type is itself."""
    return builder.if_else(
        has_aspect(builder, xx_, type_, "aspect_global"),
        aspect_call(builder, xx_, type_, "aspect_global", "type"),
        builder.if_else(
            has_aspect(builder, xx_, type_, "function_dependency_interface"),
            aspect_call(builder, xx_, type_, "function_dependency_interface", "type"),
            builder.if_else(
                has_aspect(builder, xx_, type_, "aspect_data_dependency"),
                aspect_call(builder, xx_, type_, "aspect_data_dependency", "type"),
                type_,
            ),
        ),
    )


def _arm_statements(builder, code_value_variable, fail):
    """Appends an arm's statements to `arm_out`, assigning its value (if any) to the result variable, converted to the
    arms' type (the first valued arm's, `target_builder.arms_first_valued`; the compiler converted every arm to the
    landing's join already; the type it names for a declaration: `_value_type`), and tracks in `st` whether arms have
    values and whether any falls through; the arm's errors leave by `fail` (a `Fail`: the arm's part).
    """
    valued = code_value_has_value(builder, builder.use(code_value_variable))
    return builder.sequence(
        builder.if_only(
            builder.not_(valued),
            _append_code(builder, builder.use("arm_out"), code_value_code(builder, builder.use(code_value_variable))),
        ),
        builder.if_only(
            valued,
            builder.sequence(
                target_builder.arms_first_valued(
                    builder,
                    _value_type(builder, xx(builder), code_value_value_type(builder, builder.use(code_value_variable))),
                    builder.if_only(
                        builder.not_(_is_js(builder, xx(builder), builder.use(code_value_variable))),
                        fail("the first valued branch must yield a js value"),
                    ),
                ),
                builder.let(
                    "arm_value",
                    target_builder.unwrap_or(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.field(builder.use("arms_state"), "type", "value"),
                            builder.use(code_value_variable),
                        ),
                        fail,
                    ),
                ),
                _append_code(builder, builder.use("arm_out"), code_value_code(builder, builder.use("arm_value"))),
                push(
                    builder,
                    builder.use("arm_out"),
                    _instruction(
                        builder,
                        builder.concatenate(
                            builder.field(builder.use("arms_state"), "result"),
                            builder.string(" = "),
                            _js_value_expr(builder, builder.use("arm_value")),
                            builder.string(";"),
                        ),
                        loc(builder),
                    ),
                ),
            ),
        ),
        builder.if_only(
            and_bool(
                builder, builder.not_(valued), builder.not_(code_value_ended(builder, builder.use(code_value_variable)))
            ),
            builder.module_builder.set(
                builder.field(builder.use("arms_state"), "no_value"), target_builder.bool_true(builder)
            ),
        ),
        builder.if_only(
            builder.not_(code_value_ended(builder, builder.use(code_value_variable))),
            builder.module_builder.set(
                builder.field(builder.use("arms_state"), "ended"), target_builder.bool_false(builder)
            ),
        ),
    )


def _resolved(builder, instructions, out, make):
    """Lays out the statements `instructions` (`host_resolve`) and appends `make(text, loc)` of each to `out`."""
    return builder.foreach(
        host_call(builder, "host_resolve", instructions),
        "instruction",
        push(
            builder,
            out,
            make(
                builder.call_method(builder.use("instruction"), "text", builder.tuple()),
                builder.call_method(builder.use("instruction"), "loc", builder.tuple()),
            ),
        ),
    )


def _push_indented(builder, instructions, indentation, extra_indentation):
    """Lays out a region's statements and appends them to `out` indented."""
    return _resolved(
        builder,
        instructions,
        builder.use("out"),
        lambda text, loc_: _instruction(
            builder, builder.concatenate(indentation, builder.string(extra_indentation), text), loc_
        ),
    )


def _arms_layout(builder, *preceding, cast_conditions):
    """A structured `if`/`match` over `arms` (a list of `{condition, body}`) and `else_arm` (the optional else body),
    after the statements `preceding` (which also append to `out`, e.g. a match's base code); `cast_conditions`: whether
    each condition is converted to `bool` here (a match's tests) or arrived as one (an if's, by the `condition` hook):
    each later condition nests in the previous `else` (its statements run only there); a valued result is a variable
    assigned in every arm, typed by the first valued arm (`target_builder.arms_first_valued`; the compiler converted
    every arm to the landing's join). Every condition and every arm runs before any failure leaves: their errors leave
    together (an arm whose first value fails types no result, so a later arm is the first valued one)."""
    return body(
        builder,
        builder.let("module", _current_module(builder)),
        builder.let("out", _instructions_new(builder)),
        *preceding,
        target_builder.arms_state(builder, builder.entry("result", _fresh(builder, builder.use("module")))),
        count_let(builder, "arm_count"),
        count_loop(builder, "arm_count", builder.use("arms")),
        builder.let("arm_index", builder.record(builder.entry("value", builder.int_of(0)))),
        target_builder.gather_let(builder, "__arm_collector"),
        builder.foreach(
            builder.use("arms"),
            "arm",
            builder.sequence(
                builder.let(
                    "indentation",
                    indent_of(builder, builder.use("arms"), builder.field(builder.use("arm_index"), "value")),
                ),
                builder.module_builder.labeled(
                    "__arm_condition",
                    builder.sequence(
                        (
                            builder.let(
                                "condition",
                                target_builder.unwrap_or(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        _bool_type(builder),
                                        builder.field(builder.use("arm"), "condition"),
                                    ),
                                    target_builder.fail_collect(
                                        builder,
                                        "__arm_collector",
                                        builder.module_builder.return_label("__arm_condition"),
                                    ),
                                ),
                            )
                            if cast_conditions
                            else builder.let("condition", builder.field(builder.use("arm"), "condition"))
                        ),
                        builder.let("condition_out", _instructions_new(builder)),
                        _append_code(
                            builder, builder.use("condition_out"), code_value_code(builder, builder.use("condition"))
                        ),
                        _push_indented(builder, builder.use("condition_out"), builder.use("indentation"), ""),
                        push(
                            builder,
                            builder.use("out"),
                            _instruction(
                                builder,
                                builder.concatenate(
                                    builder.use("indentation"),
                                    builder.string("if ("),
                                    _js_value_expr(builder, builder.use("condition")),
                                    builder.string(") {"),
                                ),
                                loc(builder),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.labeled(
                    "__arm_body",
                    builder.sequence(
                        builder.let("arm_out", _instructions_new(builder)),
                        builder.let("arm_body", builder.field(builder.use("arm"), "body")),
                        _arm_statements(
                            builder,
                            "arm_body",
                            target_builder.fail_collect(
                                builder, "__arm_collector", builder.module_builder.return_label("__arm_body")
                            ),
                        ),
                        _push_indented(builder, builder.use("arm_out"), builder.use("indentation"), "  "),
                    ),
                ),
                builder.increment(builder.field(builder.use("arm_index"), "value")),
                builder.if_else(
                    or_bool(
                        builder,
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("arm_index"), "value"),
                            builder.field(builder.use("arm_count"), "value"),
                        ),
                        builder.field(builder.use("else_arm"), "is_some"),
                    ),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            builder.concatenate(builder.use("indentation"), builder.string("} else {")),
                            loc(builder),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder, builder.concatenate(builder.use("indentation"), builder.string("}")), loc(builder)
                        ),
                    ),
                ),
            ),
        ),
        builder.if_only(
            builder.field(builder.use("else_arm"), "is_some"),
            builder.sequence(
                builder.let(
                    "indentation",
                    indent_of(builder, builder.use("arms"), builder.field(builder.use("arm_count"), "value")),
                ),
                builder.module_builder.labeled(
                    "__arm_else",
                    builder.sequence(
                        builder.let("arm_out", _instructions_new(builder)),
                        builder.let("arm_body", builder.field(builder.use("else_arm"), "value")),
                        _arm_statements(
                            builder,
                            "arm_body",
                            target_builder.fail_collect(
                                builder, "__arm_collector", builder.module_builder.return_label("__arm_else")
                            ),
                        ),
                        _push_indented(builder, builder.use("arm_out"), builder.use("indentation"), ""),
                    ),
                ),
                # With no arms (a one-case match), the else body stands alone.
                builder.if_only(
                    builder.module_builder.operator_gt(
                        builder.field(builder.use("arm_count"), "value"), number(builder, 0)
                    ),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            builder.concatenate(
                                indent_of(
                                    builder,
                                    builder.use("arms"),
                                    builder.module_builder.operator_sub(
                                        builder.field(builder.use("arm_count"), "value"), number(builder, 1)
                                    ),
                                ),
                                builder.string("}"),
                            ),
                            loc(builder),
                        ),
                    ),
                ),
            ),
        ),
        target_builder.fail_gathered(builder, "__arm_collector", target_builder.fail_return(builder)),
        builder.if_only(
            builder.not_(builder.field(builder.use("else_arm"), "is_some")), target_builder.arms_no_else(builder)
        ),
        builder.let(
            "depth",
            builder.record(
                builder.entry(
                    "value",
                    builder.module_builder.operator_sub(
                        builder.field(builder.use("arm_count"), "value"), number(builder, 2)
                    ),
                )
            ),
        ),
        builder.foreach(
            builder.use("arms"),
            "_",
            builder.if_only(
                builder.module_builder.operator_ge(builder.field(builder.use("depth"), "value"), number(builder, 0)),
                builder.sequence(
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            builder.concatenate(
                                indent_of(builder, builder.use("arms"), builder.field(builder.use("depth"), "value")),
                                builder.string("}"),
                            ),
                            loc(builder),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("depth"), "value"),
                        builder.module_builder.operator_sub(
                            builder.field(builder.use("depth"), "value"), number(builder, 1)
                        ),
                    ),
                ),
            ),
        ),
        *target_builder.arms_finish(builder, _code_of(builder, builder.use("out")), "if"),
        builder.let("all", _instructions_new(builder)),
        push(
            builder,
            builder.use("all"),
            _instruction(
                builder,
                builder.concatenate(
                    builder.string("var "), builder.field(builder.use("arms_state"), "result"), builder.string(";")
                ),
                loc(builder),
            ),
        ),
        builder.foreach(
            builder.use("out"), "instruction", push(builder, builder.use("all"), builder.use("instruction"))
        ),
        builder.return_(
            ok_code_value(
                builder,
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("all")),
                    _js_value(
                        builder,
                        builder.field(builder.use("arms_state"), "type", "value"),
                        builder.field(builder.use("arms_state"), "result"),
                    ),
                ),
            )
        ),
    )


def _if_hook(builder):
    """A structured `if` (`_arms_layout`) over the target's conditions."""
    return _arms_layout(
        builder,
        builder.let(
            "arms",
            builder.list_new(
                builder.record(
                    builder.entry("condition", code_value_type(builder)),
                    builder.entry("body", code_value_type(builder)),
                )
            ),
        ),
        builder.foreach(
            argument(builder, "conditions"),
            "branch",
            push(
                builder,
                builder.use("arms"),
                builder.record(
                    builder.entry("condition", builder.field(builder.use("branch"), "condition")),
                    builder.entry("body", builder.field(builder.use("branch"), "body")),
                ),
            ),
        ),
        builder.let("else_arm", argument(builder, "else")),
        cast_conditions=False,
    )


def _constant_string(builder, code_value):
    return host_call_record(
        builder, "host_constant_string", builder.entry("xx", xx(builder)), builder.entry("cv", code_value)
    )


def _parameter_type(builder):
    return builder.record(builder.entry("name", string_type(builder)), builder.entry("type", eval_type(builder)))


def _parameters_type(builder):
    return builder.list_type(_parameter_type(builder))


def _definition_staged(builder, staged, fail=None):
    """The value of `staged` evaluated as a constant; its errors leave by `fail` (the error result by default)."""
    return target_builder.unwrap_or(
        builder,
        const_eval_in(builder, xx(builder), loc(builder), builder.stage(staged)),
        fail or target_builder.fail_return(builder),
    )


def _definition_field(builder, key, fail=None):
    """The definition argument's field `key` (a name, or an expression); its errors leave by `fail` (the error
    result by default)."""
    key_expression = builder.string(key) if isinstance(key, str) else key
    return target_builder.unwrap_or(
        builder,
        builder.call_method(builder.use("fields"), "get", key_expression),
        fail or target_builder.fail_return(builder),
    )


def _part_bound(builder, collector, label, binds, statements):
    """A definition's independent part: the statement binding `label + "_option"` to an option of the record of the
    values `statements(fail)` (statements leaving by `fail`) bind to the names of `binds` (`(name, type)` pairs), none
    when the part failed, its errors added to the expr_err list `collector` (`fail_gathered`, then `_part_read`)."""
    record_type = builder.record(*[builder.entry(name, type_) for name, type_ in binds])
    fail = target_builder.fail_collect(
        builder, collector, builder.module_builder.return_to(label, builder.option_none(record_type))
    )
    return builder.let(
        label + "_option",
        builder.module_builder.labeled(
            label,
            builder.sequence(
                *statements(fail),
                builder.module_builder.return_to(
                    label,
                    builder.option_some(
                        record_type, builder.record(*[builder.entry(name, builder.use(name)) for name, _ in binds])
                    ),
                ),
            ),
        ),
    )


def _part_read(builder, label, binds):
    """Statements binding the names of `binds` to the values of the part `label` (`_part_bound`), once every part's
    errors have left."""
    return [builder.let(name, builder.field(builder.use(label + "_option"), "value", name)) for name, _ in binds]


def _part_plain(builder, collector, label, statements):
    """A definition's independent part binding nothing: the statements `statements(fail)`, leaving by `fail`, their
    errors added to the expr_err list `collector`."""
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            *statements(target_builder.fail_collect(builder, collector, builder.module_builder.return_label(label)))
        ),
    )


def _push_utf8(builder, out, text):
    return builder.foreach(
        builder.call(builder.module_builder.eval_str_utf8(), text), "__byte", push(builder, out, builder.use("__byte"))
    )


def _lines(builder, instructions, out, indent):
    """Lays out a function's or the module's statements (`host_resolve`), adding each as a line (its text and location)
    to `out` (a `js_text`)."""
    return builder.foreach(
        host_call(builder, "host_resolve", instructions),
        "instruction",
        _add(
            builder,
            out,
            builder.concatenate(
                builder.string(indent), builder.call_method(builder.use("instruction"), "text", builder.tuple())
            ),
            builder.option_some(
                loc_type(builder), builder.call_method(builder.use("instruction"), "loc", builder.tuple())
            ),
        ),
    )


def _text_new(builder):
    """An empty `js_text`."""
    return construct(
        builder,
        "js_text",
        builder.entry("lines", builder.list_new(string_type(builder))),
        builder.entry("locations", builder.list_new(_loc_option_type(builder))),
    )


def _loc_option_type(builder):
    return builder.call(builder.module_builder.types_option(), loc_type(builder))


def _add(builder, text_object, text, loc_):
    """The line `text` onto the `js_text` `text_object`, mapping to the source location `loc_` (an option; none for text
    with no source location); the frame is resolved when the application renders."""
    return builder.call_method(
        text_object, "add", builder.record(builder.entry("text", text), builder.entry("loc", loc_))
    )


def _add_plain(builder, text_object, text):
    return _add(builder, text_object, text, builder.option_none(loc_type(builder)))


def _symbol_of(builder, hint, identity):
    """The js symbol of the identity `identity`: `target_builder.symbol_of` with `$` separators (a valid js
    identifier)."""
    return target_builder.symbol_of(builder, hint, identity, "$")


def _module_new_statements(builder, identity_expression):
    """Statements binding `m` to a fresh builder of identity `identity_expression` with its own context (a scope and an
    eval context of its own; module code and function bodies compile against it)."""
    return [
        builder.let(
            "m",
            construct(
                builder,
                "js_module",
                builder.entry("id", identity_expression),
                builder.entry("counter", number(builder, 0)),
                builder.entry("xx", builder.option_none(builder.types_expr_context())),
                builder.entry("funcs", builder.list_new(lowered_object_type(builder, "js_function"))),
                builder.entry("statements", _text_new(builder)),
                builder.entry("exports", builder.list_new(string_type(builder))),
                builder.entry(
                    "frames", builder.call(builder.lower(builder.field(builder.use("srcmap"), "new")), builder.tuple())
                ),
                builder.entry("labels", builder.list_new(lowered_object_type(builder, "js_label"))),
                builder.entry("uses", builder.list_new(lowered_object_type(builder, "js_dependency_use"))),
            ),
        ),
        builder.let("target", construct(builder, "js_target", builder.entry("module", builder.use("m")))),
        builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
        builder.let(
            "scope",
            builder.call(
                builder.eval_builtin("scope"),
                builder.record(
                    builder.entry("vx", builder.use("vx")),
                    builder.entry(
                        "entries",
                        builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_binding()),
                    ),
                ),
            ),
        ),
        builder.let(
            "context",
            builder.call(
                builder.eval_builtin("expr_context"),
                builder.record(
                    builder.entry("scope", builder.use("scope")),
                    builder.entry(
                        "target",
                        builder.module_builder.as_(builder.use("target"), builder.module_builder.eval_target()),
                    ),
                    builder.entry("vx", builder.use("vx")),
                    builder.entry("exception_type", builder.module_builder.option_none_type()),
                ),
            ),
        ),
        builder.call_method(builder.use("m"), "set_xx", builder.use("context")),
    ]


# how js compiles a function dependency (`target_builder.dependency_compile`): a unit is a `js_function`, the symbol a
# js identifier
_DEPENDENCY_COMPILE = target_builder.DependencyCompile(
    "js_function", "$", lambda builder, field: _module_new_statements(builder, field("id")), lambda builder, field: ()
)


# Each js type's own identity marker: a type that stands in for another (a global) answers every aspect of
# the type it holds except these, so it never passes for that type.
TYPE_IDENTITY_MARKERS = [
    "aspect_number",
    "aspect_bigint",
    "aspect_bool",
    "aspect_string",
    "aspect_null",
    "aspect_undefined",
    "aspect_void",
    "aspect_any",
    "aspect_function",
    "aspect_constructor",
    "aspect_global",
    "function_dependency_interface",
    "aspect_data_dependency",
    "aspect_array",
    "aspect_cursor",
    "aspect_record",
    "aspect_method",
    "aspect_object",
    "aspect_union",
    "aspect_tagged",
    "aspect_implementation",
]

COMPARE_OPERATORS = {"eq": "===", "ne": "!==", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}
NUMBER_BINARY_OPERATORS = {
    "add": "+",
    "sub": "-",
    "mul": "*",
    "div": "/",
    "mod": "%",
    "and": "&",
    "or": "|",
    "xor": "^",
    "shl": "<<",
    "shr": ">>",
    "ushr": ">>>",
}


def _concatenate(builder, *parts):
    return builder.concatenate(*[builder.string(part) if isinstance(part, str) else part for part in parts])


def _operator_implementation(builder, out, object_name, operator_name, result_type, expr_of, unary=False):
    """`operator_name` on `object_name` values: both operands converted to this type (`outer`), the result a pure
    expression of type `result_type`; `expr_of(a, b)` gives the expression (an expr) from the operands' expressions.
    """
    items = [
        ("first_operand", cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "base")))
    ]
    if not unary:
        items.append(
            (
                "second_operand",
                cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "reference")),
            )
        )
    statements = deferred_method(builder, code_value_type(builder), *items)
    statements.append(builder.let("out", _instructions_new(builder)))
    statements.append(_append_code(builder, builder.use("out"), code_value_code(builder, builder.use("first_operand"))))
    if not unary:
        statements.append(
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("second_operand")))
        )
    first_expr = _js_value_expr(builder, builder.use("first_operand"))
    second_expr = None if unary else _js_value_expr(builder, builder.use("second_operand"))
    statements.append(
        builder.return_(
            ok_code_value(
                builder,
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("out")),
                    _js_value(builder, result_type, expr_of(first_expr, second_expr)),
                ),
            )
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            operator_interface(builder, operator_name),
            builder.entry(operator_name, body(builder, *statements)),
        )
    )


def _short_circuit_implementation(builder, out, operator_name, test):
    """Short-circuiting `operator_name` (`and`/`or`) on bools: the left operand lands in a fresh `var`, and the right
    operand's statements run, assigning it, only when `test` (`result` or `!result`) holds."""
    out.append(
        builder.implement_interface(
            builder.use("type_bool"),
            operator_interface(builder, operator_name),
            builder.entry(
                operator_name,
                body(
                    builder,
                    *deferred_method(
                        builder,
                        code_value_type(builder),
                        (
                            "first_operand",
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "base")),
                        ),
                        (
                            "second_operand",
                            cast_value(
                                builder, xx(builder), loc(builder), outer(builder), argument(builder, "reference")
                            ),
                        ),
                    ),
                    builder.let("result", _fresh(builder, _current_module(builder))),
                    builder.let("out", _instructions_new(builder)),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("first_operand"))),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            _concatenate(
                                builder,
                                "var ",
                                builder.use("result"),
                                " = ",
                                _js_value_expr(builder, builder.use("first_operand")),
                                ";",
                            ),
                            loc(builder),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder, _concatenate(builder, "if (", test(builder.use("result")), ") {"), loc(builder)
                        ),
                    ),
                    builder.let("second_operand_out", _instructions_new(builder)),
                    _append_code(
                        builder,
                        builder.use("second_operand_out"),
                        code_value_code(builder, builder.use("second_operand")),
                    ),
                    push(
                        builder,
                        builder.use("second_operand_out"),
                        _instruction(
                            builder,
                            _concatenate(
                                builder,
                                builder.use("result"),
                                " = ",
                                _js_value_expr(builder, builder.use("second_operand")),
                                ";",
                            ),
                            loc(builder),
                        ),
                    ),
                    _push_indented(builder, builder.use("second_operand_out"), builder.string_constant(""), "  "),
                    push(
                        builder, builder.use("out"), _instruction(builder, builder.string_constant("}"), loc(builder))
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("out")),
                                _js_value(builder, outer(builder), builder.use("result"), True),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


# The js types whose values sit in their slot (a variable, a field, an element) by value: a reference to such a place
# is the value itself, so a mutable reference to it cannot be kept (`_reference_implementation`). Every other js type's
# values are object references (an array, an object, a method, a union or tagged value): a reference to the place is the
# object. `any` may hold a primitive, so it is a slot type.
_SLOT_TYPES = frozenset(["type_number", "type_bigint", "type_bool", "type_string", "type_any"])


def _reference_implementation(builder, out, object_name, slot):
    """The compiler's reference aspect for the type `object_name` (target_builder.reference_value_implementation, js's
    value model): a place is a `js_value` that can be assigned to (a variable, field or element); a kept reference is
    the same expression no longer marked a place. `slot`: a mutable reference to an `object_name` place cannot be kept
    (`_SLOT_TYPES`)."""

    def kept():
        return ok_code_value(
            builder,
            code_value_of(
                builder,
                code_value_code(builder, argument(builder, "cv")),
                _js_value(
                    builder,
                    outer(builder),
                    _js_value_expr(builder, argument(builder, "cv")),
                    builder.call_method(_js_value_of(builder, argument(builder, "cv")), "temp", builder.tuple()),
                    False,
                ),
            ),
        )

    target_builder.reference_value_implementation(
        builder,
        out,
        object_name,
        slot,
        "js",
        lambda code_value: builder.call_method(_js_value_of(builder, code_value), "place", builder.tuple()),
        kept,
        "variable, field or element",
    )


def _set_implementation(builder, out, object_name):
    """Assignment to an `object_name` place (a variable, field or element): `target = value;`, the value converted to
    the place's type."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_set(),
            builder.entry(
                "set",
                body(
                    builder,
                    # the place (converted, then checked assignable) and the value are independent: both run first
                    *deferred_method(
                        builder,
                        code_value_type(builder),
                        (
                            "place",
                            target_builder.as_eresult(
                                builder,
                                builder.module_builder.labeled(
                                    "__target_place",
                                    builder.sequence(
                                        builder.let(
                                            "__target",
                                            target_builder.must_ok(
                                                builder,
                                                cast_value(
                                                    builder,
                                                    xx(builder),
                                                    loc(builder),
                                                    outer(builder),
                                                    argument(builder, "target"),
                                                ),
                                            ),
                                        ),
                                        builder.if_only(
                                            builder.not_(
                                                builder.call_method(
                                                    _js_value_of(builder, builder.use("__target")),
                                                    "place",
                                                    builder.tuple(),
                                                )
                                            ),
                                            target_builder.fail_error(
                                                builder,
                                                loc(builder),
                                                "js: this value is not a variable, field or element",
                                            ),
                                        ),
                                        builder.module_builder.return_to("__target_place", builder.use("__target")),
                                    ),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                        (
                            "value",
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                        ),
                    ),
                    builder.let("out", _instructions_new(builder)),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("place"))),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("value"))),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            _concatenate(
                                builder,
                                _js_value_expr(builder, builder.use("place")),
                                " = ",
                                _js_value_expr(builder, builder.use("value")),
                                ";",
                            ),
                            loc(builder),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(builder, code_value_no_value(builder, _code_of(builder, builder.use("out"))))
                    ),
                ),
            ),
        )
    )


def _js_type(
    builder,
    out,
    object_name,
    description,
    marker,
    aspect_ids,
    can_cast_from,
    cast_from,
    is_equal_,
    tag,
    marker_fields=(),
    exporter=None,
    cast_to=None,
):
    """A js value type: `description`, its own identity `marker` (implemented with `marker_fields`, pairs of a marker
    method and its value), `aspect_js_type` (its dynamic tag), `bind`, `initial_bind` (a parameter's slot, a
    `js_binding`, is its binding), `set` and the reference aspect (its storage class from `_SLOT_TYPES`), plus
    `aspect_ids` (implemented by the caller);
    `cast_to`: its (`can_cast_to`, `cast_to`) bodies, when its values convert to other types.
    """
    self_type(
        builder,
        out,
        object_name,
        description,
        builder.aspect_dispatch(
            lower_use(builder, "aspect_js_type_id"),
            lower_use(builder, marker + "_id"),
            aspect_id(builder, "bind"),
            aspect_id(builder, "initial_bind"),
            aspect_id(builder, "set"),
            aspect_id(builder, "reference"),
            *aspect_ids,
        ),
        can_cast_from,
        cast_from,
        *(cast_to or (no_cast_to(builder), cast_to_panic(builder))),
        is_equal_,
        exporter,
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, marker),
            *[builder.entry(key, value) for key, value in marker_fields],
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, "aspect_js_type"),
            builder.entry("tag", tag),
            builder.entry("base", outer(builder)),
        )
    )
    _bind_implementation(builder, out, object_name)
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_initial_bind(),
            builder.entry(
                "initial_bind",
                builder.eresult_ok(
                    builder.module_builder.eval_binding(), reinterpret(builder, argument(builder, "slot"), "js_binding")
                ),
            ),
        )
    )
    _set_implementation(builder, out, object_name)
    _reference_implementation(builder, out, object_name, object_name in _SLOT_TYPES)


def _stand_in_dispatch(builder, own_marker, held):
    """The aspects of a type standing in for the type `held` (a global): its own marker, none of the js
    types' identity markers, and every other aspect of `held`."""
    identity_key = builder.equal(argument(builder, "key"), lower_use(builder, TYPE_IDENTITY_MARKERS[0] + "_id"))
    for marker in TYPE_IDENTITY_MARKERS[1:]:
        identity_key = or_bool(
            builder, identity_key, builder.equal(argument(builder, "key"), lower_use(builder, marker + "_id"))
        )
    return builder.module_builder.if_of(
        [
            (
                builder.equal(argument(builder, "key"), lower_use(builder, own_marker + "_id")),
                builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
            ),
            (identity_key, builder.option_none(builder.module_builder.types_aspect())),
        ],
        type_aspect(builder, xx(builder), held, argument(builder, "key")),
    )


def _constant_double(builder, code_value):
    return builder.call(
        builder.eval_builtin("const_numeric_to_double"),
        builder.record(builder.entry("xx", xx(builder)), builder.entry("value", code_value_value(builder, code_value))),
    )


def _number_literal(builder, bigint):
    """A constant number cast to `number` (its value as a literal) or `bigint` (an integral value, `5n`)."""
    literal = builder.if_else(
        builder.equal(
            builder.call_method(builder.use("long_value"), "to_float", builder.types_double()),
            builder.use("double_value"),
        ),
        to_string(builder, builder.use("long_value")),
        to_string(builder, builder.use("double_value")),
    )
    checks = []
    if bigint:
        # an integer constant's own text (exact: a double holds integers only to 2^53); any other an integral double
        checks.append(
            builder.let(
                "exact",
                builder.module_builder.as_(
                    builder.call(
                        builder.eval_builtin("str_to_long"),
                        builder.call(
                            builder.eval_builtin("const_numeric_to_str"),
                            builder.record(
                                builder.entry("xx", xx(builder)),
                                builder.entry("value", code_value_value(builder, argument(builder, "cv"))),
                            ),
                        ),
                    ),
                    builder.call(builder.module_builder.types_option(), builder.module_builder.types_long()),
                ),
            )
        )
        checks.append(
            builder.if_only(
                and_bool(
                    builder,
                    builder.not_(builder.field(builder.use("exact"), "is_some")),
                    builder.not_(
                        builder.equal(
                            builder.call_method(builder.use("long_value"), "to_float", builder.types_double()),
                            builder.use("double_value"),
                        )
                    ),
                ),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        "js: a bigint literal must be an integer in the 64-bit range",
                    ),
                ),
            )
        )
        literal = _concatenate(
            builder,
            builder.match_of(
                builder.use("exact"),
                "__exact_value",
                None,
                builder.entry("some", to_string(builder, builder.use("__exact_value"))),
                builder.entry("none", to_string(builder, builder.use("long_value"))),
            ),
            "n",
        )
    return builder.sequence(
        builder.let("double_value", _constant_double(builder, argument(builder, "cv"))),
        builder.let(
            "long_value", builder.call_method(builder.use("double_value"), "trunc", builder.module_builder.types_long())
        ),
        *checks,
        return_method(
            builder,
            ok_code_value(
                builder,
                code_value_of(
                    builder,
                    code_value_code(builder, argument(builder, "cv")),
                    _js_value(builder, outer(builder), literal),
                ),
            ),
        ),
    )


def _number_types(builder, out):
    """`number` (a js number) and `bigint` (a js BigInt), with js's operators on each (`>>>` is number-only, as in
    js). A constant converts to either (`bigint` takes integers); the lossy conversions are methods
    (`_conversion_methods`): `b.wrap(bigint)`, `x.to_float(number)`, `n.trunc(bigint)`."""
    _conversion_methods(builder, out)
    for object_name, description, marker, conversions, bigint in [
        ("type_number", "number", "aspect_number", ["to_float", "trunc"], False),
        ("type_bigint", "bigint", "aspect_bigint", ["wrap", "to_float"], True),
    ]:
        binary_operators = [
            operator_name for operator_name in NUMBER_BINARY_OPERATORS if not (bigint and operator_name == "ushr")
        ]
        _js_type(
            builder,
            out,
            object_name,
            builder.string(description),
            marker,
            [aspect_id(builder, "field")]
            + [
                operator_id(builder, operator_name)
                for operator_name in binary_operators + list(COMPARE_OPERATORS) + ["neg", "bit_not"]
            ],
            body(
                builder,
                builder.return_(
                    or_bool(
                        builder,
                        is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                        is_const(builder, xx(builder), source_type(builder)),
                    )
                ),
            ),
            body(
                builder,
                builder.if_only(
                    is_equal(
                        builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))
                    ),
                    return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
                ),
                _number_literal(builder, bigint),
            ),
            body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), marker))),
            builder.string_constant(description),
        )
        for operator_name in binary_operators:
            _operator_implementation(
                builder,
                out,
                object_name,
                operator_name,
                outer(builder),
                lambda left, right, operator_name=operator_name: _concatenate(
                    builder, "(", left, " " + NUMBER_BINARY_OPERATORS[operator_name] + " ", right, ")"
                ),
            )
        _operator_implementation(
            builder,
            out,
            object_name,
            "neg",
            outer(builder),
            lambda left, right: _concatenate(builder, "(- ", left, ")"),
            unary=True,
        )
        _operator_implementation(
            builder,
            out,
            object_name,
            "bit_not",
            outer(builder),
            lambda left, right: _concatenate(builder, "(~", left, ")"),
            unary=True,
        )
        for operator_name, js_operator in COMPARE_OPERATORS.items():
            _operator_implementation(
                builder,
                out,
                object_name,
                operator_name,
                _bool_type(builder),
                lambda left, right, js_operator=js_operator: _concatenate(
                    builder, "(", left, " " + js_operator + " ", right, ")"
                ),
            )
        target_builder.method_fields(
            builder, out, object_name, [(method_name, "type_conversion_" + method_name) for method_name in conversions]
        )


def _conversion_methods(builder, out):
    """The lossy conversions as methods on number and bigint values (`as` only converts losslessly), each taking the
    js type it converts to: `wrap(bigint)` on a bigint (every bigint fits: the value itself), `to_float(number)` on
    either (`Number(b)`; a number is itself) and `trunc(bigint)` on a number (`BigInt(Math.trunc(n))`). One bound
    method type each (`type_conversion_wrap`, `type_conversion_to_float`, `type_conversion_trunc`)."""
    receiver = builder.use("receiver")

    def converted(prefix, suffix):
        return ok_code_value(
            builder,
            code_value_of(
                builder,
                code_value_code(builder, receiver),
                _js_value(
                    builder, builder.use("to"), _concatenate(builder, prefix, _js_value_expr(builder, receiver), suffix)
                ),
            ),
        )

    def conversion(operator_name, to_marker, to_description, *statements):
        object_name = "type_conversion_" + operator_name
        target_builder.method_type(builder, out, object_name, "js conversion " + operator_name)
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                aspect_interface(builder, "function"),
                builder.entry(
                    "call",
                    body(
                        builder,
                        *target_builder.const_type_argument(
                            builder, "js conversion", argument(builder, "argument"), "to"
                        ),
                        builder.if_only(
                            builder.not_(has_aspect(builder, xx(builder), builder.use("to"), to_marker)),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string(
                                            "js: " + operator_name + " converts to " + to_description + ", not "
                                        ),
                                        type_description(builder, builder.use("to")),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "receiver",
                            code_value_of(
                                builder,
                                code_value_code(builder, argument(builder, "function")),
                                code_value_value(builder, target_builder.receiver_of(builder)),
                            ),
                        ),
                        *statements,
                    ),
                ),
                builder.entry("exception_type", builder.option_type_lowered_none()),
            )
        )

    conversion("wrap", "aspect_bigint", "bigint", builder.return_(ok_code_value(builder, receiver)))
    conversion(
        "to_float",
        "aspect_number",
        "number",
        builder.if_only(
            has_aspect(builder, xx(builder), code_value_value_type(builder, receiver), "aspect_number"),
            return_method(builder, ok_code_value(builder, receiver)),
        ),
        builder.return_(converted("Number(", ")")),
    )
    conversion("trunc", "aspect_bigint", "bigint", builder.return_(converted("BigInt(Math.trunc(", "))")))


def _equality_implementations(builder, out, object_name):
    for operator_name in ["eq", "ne"]:
        _operator_implementation(
            builder,
            out,
            object_name,
            operator_name,
            _bool_type(builder),
            lambda left, right, operator_name=operator_name: _concatenate(
                builder, "(", left, " " + COMPARE_OPERATORS[operator_name] + " ", right, ")"
            ),
        )


def _scalar_types(builder, out):
    """`bool` (`and`/`or` short-circuit), `string`, `null`, `undefined` and `void` (a function's absent result: no
    values)."""
    bool_operator_ids = [
        operator_id(builder, operator_name) for operator_name in ["and", "or", "xor", "eq", "ne", "bit_not"]
    ]
    _js_type(
        builder,
        out,
        "type_bool",
        builder.string("bool"),
        "aspect_bool",
        bool_operator_ids,
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                    has_aspect_type(
                        builder, xx(builder), source_type(builder), builder.eval_builtin("aspect_bool_const")
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.let("value_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("value_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        _js_value(
                            builder,
                            outer(builder),
                            builder.if_else(
                                interface_call(
                                    builder,
                                    builder.eval_builtin("aspect_bool_const"),
                                    "get",
                                    aspect_of_type(
                                        builder,
                                        xx(builder),
                                        builder.use("value_type"),
                                        builder.eval_builtin("aspect_bool_const"),
                                    ),
                                    code_value_value(builder, argument(builder, "cv")),
                                ),
                                builder.string_constant("true"),
                                builder.string_constant("false"),
                            ),
                        ),
                    ),
                )
            ),
        ),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_bool"))),
        builder.string_constant("boolean"),
    )
    _short_circuit_implementation(builder, out, "and", lambda result: result)
    _short_circuit_implementation(builder, out, "or", lambda result: _concatenate(builder, "!", result))
    _operator_implementation(
        builder,
        out,
        "type_bool",
        "xor",
        outer(builder),
        lambda left, right: _concatenate(builder, "(", left, " !== ", right, ")"),
    )
    _equality_implementations(builder, out, "type_bool")
    _operator_implementation(
        builder,
        out,
        "type_bool",
        "bit_not",
        outer(builder),
        lambda left, right: _concatenate(builder, "(!", left, ")"),
        unary=True,
    )

    _js_type(
        builder,
        out,
        "type_string",
        builder.string("string"),
        "aspect_string",
        [operator_id(builder, "add"), aspect_id(builder, "field")]
        + [operator_id(builder, operator_name) for operator_name in COMPARE_OPERATORS],
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                    has_aspect_type(
                        builder, xx(builder), source_type(builder), builder.module_builder.eval_aspect_string_const()
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.let("value_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("value_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        _js_value(
                            builder,
                            outer(builder),
                            host_call(
                                builder, "host_string_literal", _constant_string(builder, argument(builder, "cv"))
                            ),
                        ),
                    ),
                )
            ),
        ),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_string"))),
        builder.string_constant("string"),
    )
    _operator_implementation(
        builder,
        out,
        "type_string",
        "add",
        outer(builder),
        lambda left, right: _concatenate(builder, "(", left, " + ", right, ")"),
    )
    for operator_name, js_operator in COMPARE_OPERATORS.items():
        _operator_implementation(
            builder,
            out,
            "type_string",
            operator_name,
            _bool_type(builder),
            lambda left, right, js_operator=js_operator: _concatenate(
                builder, "(", left, " " + js_operator + " ", right, ")"
            ),
        )
    out.append(
        builder.implement_interface(
            builder.use("type_string"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    _receiver_result(builder),
                    builder.if_only(
                        builder.not_(target_builder.key_equals(builder, argument(builder, "key"), "length")),
                        _key_miss(builder, "js: a string's only field is length"),
                    ),
                    builder.let("receiver", unwrap_code_value_method(builder, builder.use("value__result"))),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, builder.use("receiver")),
                                _js_value(
                                    builder,
                                    _unit_type(builder, "type_number"),
                                    _concatenate(builder, _js_value_expr(builder, builder.use("receiver")), ".length"),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )

    # `null` and `undefined`: their one value is the literal, written `() as js.null`.
    for object_name, marker, literal in [
        ("type_null", "aspect_null", "null"),
        ("type_undefined", "aspect_undefined", "undefined"),
    ]:
        empty = body(
            builder,
            builder.if_only(
                builder.not_(
                    builder.field(target_builder.tuple_types(builder, xx(builder), source_type(builder)), "is_some")
                ),
                return_method(builder, bool_false(builder)),
            ),
            count_let(builder, "element_count"),
            count_loop(
                builder,
                "element_count",
                builder.field(target_builder.tuple_types(builder, xx(builder), source_type(builder)), "value"),
            ),
            builder.return_(builder.equal(builder.field(builder.use("element_count"), "value"), number(builder, 0))),
        )
        _js_type(
            builder,
            out,
            object_name,
            builder.string(literal),
            marker,
            [operator_id(builder, "eq"), operator_id(builder, "ne")],
            body(
                builder,
                builder.return_(
                    or_bool(builder, is_equal(builder, xx(builder), outer(builder), source_type(builder)), empty)
                ),
            ),
            body(
                builder,
                builder.if_only(
                    is_equal(
                        builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))
                    ),
                    return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
                ),
                builder.return_(
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            _js_value(builder, outer(builder), builder.string_constant(literal)),
                        ),
                    )
                ),
            ),
            body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), marker))),
            builder.string_constant(literal),
        )
        _equality_implementations(builder, out, object_name)

    self_type(
        builder,
        out,
        "type_void",
        builder.string("void"),
        builder.aspect_dispatch(lower_use(builder, "aspect_void_id")),
        builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
        cast_to_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_void"))),
    )
    out.append(builder.implement_interface(builder.use("type_void"), object_type(builder, "aspect_void")))


def _any_type(builder, out):
    """`any`: a value of any js type (the handle table's element): every js value converts into it (`as`, a retag
    of the value's expression), `===`/`!==` compare identities, and `any_cast{value, to}` (a named conversion, as
    the wasm pointer casts: `as` never does it) views it as any js type, unchecked."""

    def retag(code_value, to):
        return ok_code_value(
            builder,
            code_value_of(
                builder,
                code_value_code(builder, code_value),
                _js_value(builder, to, _js_value_expr(builder, code_value)),
            ),
        )

    _js_type(
        builder,
        out,
        "type_any",
        builder.string("any"),
        "aspect_any",
        [operator_id(builder, "eq"), operator_id(builder, "ne")],
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                    has_aspect(builder, xx(builder), source_type(builder), "aspect_js_type"),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(retag(argument(builder, "cv"), outer(builder))),
        ),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_any"))),
        builder.string_constant("any"),
    )
    _equality_implementations(builder, out, "type_any")
    target_builder.named_conversion(
        builder,
        out,
        "any_cast_definition",
        "js.any_cast",
        lambda value_type: has_aspect(builder, xx(builder), value_type, "aspect_any"),
        lambda to: has_aspect(builder, xx(builder), to, "aspect_js_type"),
        retag,
    )


def _host_callable(builder, out, host_name, object_name):
    """`host_function`/`host_constructor{parameters, return_type, throws}`: a function (constructor) type over host
    values."""
    target_builder.function_definition(
        builder,
        out,
        "js",
        host_name,
        builder.record(
            builder.entry("parameters", builder.list_type(eval_type(builder))),
            builder.entry("return_type", eval_type(builder)),
            builder.entry("throws", builder.call(builder.module_builder.types_option(), eval_type(builder))),
        ),
        eval_type(builder),
    )
    target_builder.function_implementation(
        builder,
        out,
        host_name,
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    builder.call(
                        builder.field(builder.lower_use("type_stage"), object_name + "_new"),
                        builder.record(
                            builder.entry("parameters", argument(builder, "parameters")),
                            builder.entry("return_type", argument(builder, "return_type")),
                            builder.entry("throws", argument(builder, "throws")),
                        ),
                    ),
                    eval_type(builder),
                )
            ),
        ),
    )


def _canonical(builder, entries, *, as_variants=False):
    """Host statements binding `keys` (canonical order) and `elements` (their types) over the host list `entries` of
    `{key, type}`; `as_variants`: bind `variants`, the `{key, type}` list in that order, instead of `elements`."""
    out = [
        builder.let("__keys", builder.list_new(builder.module_builder.types_constkey())),
        builder.let("__type_by_key", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
        builder.foreach(
            entries,
            "__entry",
            builder.sequence(
                push(builder, builder.use("__keys"), builder.field(builder.use("__entry"), "key")),
                builder.call_method(
                    builder.use("__type_by_key"),
                    "put",
                    builder.tuple(
                        builder.field(builder.use("__entry"), "key"), builder.field(builder.use("__entry"), "type")
                    ),
                ),
            ),
        ),
        builder.let("keys", builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("__keys"))),
    ]
    if as_variants:
        out += [
            builder.let("variants", builder.list_new(_variant_entry_type(builder))),
            builder.foreach(
                builder.use("keys"),
                "__key",
                push(
                    builder,
                    builder.use("variants"),
                    builder.record(
                        builder.entry("key", builder.use("__key")),
                        builder.entry(
                            "type", builder.call_method(builder.use("__type_by_key"), "get", builder.use("__key"))
                        ),
                    ),
                ),
            ),
        ]
    else:
        out += [
            builder.let("elements", builder.list_new(eval_type(builder))),
            builder.foreach(
                builder.use("keys"),
                "__key",
                push(
                    builder,
                    builder.use("elements"),
                    builder.call_method(builder.use("__type_by_key"), "get", builder.use("__key")),
                ),
            ),
        ]
    return out


def _host_type_functions(builder, out):
    """`host_object{name}`, `host_array{element}`, `host_union{variants: [{key, type}, ...]}` and `host_members{object,
    fields, methods}` (lists of `{name, type}`): the type factories `object`, `array`, `union` and `members` over host
    values (a computed name, dynamic types, lists), for host code building types from a spec; `object` must be a
    js.object type (a library's misuse otherwise). Likewise `host_tagged{variants}`, `host_tagged_declare{name}`,
    `host_tagged_implementation{type, variants}`, `host_record_declare{name}` and `host_record_implementation{record,
    fields}` (`variants`/`fields` lists of `{key, type}`, in any order: the types order them canonically, as the const
    factories do), and `host_variant{type, key}`, the constructor's type (a callable type: its empty value is the
    constructor) of the variant `key` of a tagged union, which must have it."""
    _function_definition(
        builder,
        out,
        "host_tagged",
        builder.record(builder.entry("variants", _variants_type(builder))),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_tagged",
        body(
            builder,
            *_canonical(builder, argument(builder, "variants"), as_variants=True),
            builder.return_(
                builder.module_builder.as_(
                    _tagged_new(
                        builder,
                        builder.option_none(string_type(builder)),
                        builder.not_(bool_false(builder)),
                        builder.use("variants"),
                    ),
                    eval_type(builder),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        out,
        "host_tagged_declare",
        builder.record(builder.entry("name", string_type(builder))),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_tagged_declare",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    _tagged_new(
                        builder,
                        builder.option_some(string_type(builder), argument(builder, "name")),
                        bool_false(builder),
                        builder.list_new(_variant_entry_type(builder)),
                    ),
                    eval_type(builder),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        out,
        "host_tagged_implementation",
        builder.record(builder.entry("type", eval_type(builder)), builder.entry("variants", _variants_type(builder))),
        target_builder.empty_tuple_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_tagged_implementation",
        body(
            builder,
            *_canonical(builder, argument(builder, "variants"), as_variants=True),
            builder.call_method(
                reinterpret(builder, argument(builder, "type"), "type_tagged"), "set_variants", builder.use("variants")
            ),
            builder.return_(builder.tuple()),
        ),
    )
    _function_definition(
        builder,
        out,
        "host_record_declare",
        builder.record(builder.entry("name", string_type(builder))),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_record_declare",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(
                        builder,
                        "type_record",
                        builder.entry("id", target_builder.fresh_unique(builder)),
                        builder.entry("named", builder.option_some(string_type(builder), argument(builder, "name"))),
                        builder.entry("implemented", bool_false(builder)),
                        builder.entry("keys", builder.list_new(builder.module_builder.types_constkey())),
                        builder.entry("elements", builder.list_new(eval_type(builder))),
                    ),
                    eval_type(builder),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        out,
        "host_record_implementation",
        builder.record(builder.entry("record", eval_type(builder)), builder.entry("fields", _variants_type(builder))),
        target_builder.empty_tuple_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_record_implementation",
        body(
            builder,
            *_canonical(builder, argument(builder, "fields")),
            builder.call_method(
                reinterpret(builder, argument(builder, "record"), "type_record"),
                "set_fields",
                builder.record(
                    builder.entry("keys", builder.use("keys")), builder.entry("elements", builder.use("elements"))
                ),
            ),
            builder.return_(builder.tuple()),
        ),
    )
    _function_definition(
        builder,
        out,
        "host_variant",
        builder.record(
            builder.entry("type", eval_type(builder)), builder.entry("key", builder.module_builder.types_constkey())
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_variant",
        body(
            builder,
            builder.let("i", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.let("found", builder.list_new(eval_type(builder))),
            builder.foreach(
                builder.call_method(
                    reinterpret(builder, argument(builder, "type"), "type_tagged"), "variants", builder.tuple()
                ),
                "variant_entry",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.field(builder.use("variant_entry"), "key"), argument(builder, "key")),
                        push(
                            builder,
                            builder.use("found"),
                            builder.module_builder.as_(
                                construct(
                                    builder,
                                    "type_variant",
                                    builder.entry("type", argument(builder, "type")),
                                    builder.entry("key", argument(builder, "key")),
                                    builder.entry("index", builder.field(builder.use("i"), "value")),
                                    builder.entry("payload", builder.field(builder.use("variant_entry"), "type")),
                                ),
                                eval_type(builder),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("i"), "value")),
                ),
            ),
            builder.if_only(
                builder.equal(_count(builder, builder.use("found")), builder.int_of(0)),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("js host_variant: the tagged union has no variant "),
                        target_builder.key_string(builder, argument(builder, "key")),
                    )
                ),
            ),
            builder.return_(builder.call_method(builder.use("found"), "get", builder.int_of(0))),
        ),
    )
    _function_definition(
        builder, out, "host_object", builder.record(builder.entry("name", string_type(builder))), eval_type(builder)
    )
    function_implementation(
        builder,
        out,
        "host_object",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(
                        builder,
                        "type_object",
                        builder.entry("id", target_builder.fresh_unique(builder)),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("fields", builder.list_new(_member_type(builder))),
                        builder.entry("methods", builder.list_new(_member_type(builder))),
                        builder.entry("index", builder.list_new(_member_type(builder))),
                        builder.entry(
                            "artifact_id",
                            builder.option_none(builder.module_builder.builtin("types", "artifact_id_source")),
                        ),
                    ),
                    eval_type(builder),
                )
            ),
        ),
    )
    _function_definition(
        builder, out, "host_array", builder.record(builder.entry("element", eval_type(builder))), eval_type(builder)
    )
    function_implementation(
        builder,
        out,
        "host_array",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(builder, "type_array", builder.entry("element", argument(builder, "element"))),
                    eval_type(builder),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        out,
        "host_union",
        builder.record(builder.entry("variants", _variants_type(builder))),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_union",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(builder, "type_union", builder.entry("variants", argument(builder, "variants"))),
                    eval_type(builder),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        out,
        "host_members",
        builder.record(
            builder.entry("object", eval_type(builder)),
            builder.entry("fields", builder.list_type(_declared_type(builder))),
            builder.entry("methods", builder.list_type(_declared_type(builder))),
        ),
        target_builder.empty_tuple_type(builder),
    )
    function_implementation(
        builder,
        out,
        "host_members",
        body(
            builder,
            builder.let("object_type", reinterpret(builder, argument(builder, "object"), "type_object")),
            *[
                builder.foreach(
                    argument(builder, kind),
                    "entry",
                    builder.call_method(
                        builder.use("object_type"),
                        "add_" + kind,
                        _member_declared(
                            builder,
                            builder.field(builder.use("entry"), "name"),
                            builder.field(builder.use("entry"), "type"),
                        ),
                    ),
                )
                for kind in ["fields", "methods"]
            ],
            builder.return_(builder.tuple()),
        ),
    )


def _same_types(builder, left_types, right_types):
    """Whether the type lists `left_types` and `right_types` are pairwise equal."""
    return body(
        builder,
        count_let(builder, "__left_count"),
        count_loop(builder, "__left_count", left_types),
        count_let(builder, "__right_count"),
        count_loop(builder, "__right_count", right_types),
        builder.if_only(
            builder.not_(
                builder.equal(
                    builder.field(builder.use("__left_count"), "value"),
                    builder.field(builder.use("__right_count"), "value"),
                )
            ),
            return_method(builder, bool_false(builder)),
        ),
        builder.let("__index", builder.record(builder.entry("value", builder.int_of(0)))),
        builder.foreach(
            left_types,
            "__left_type",
            builder.sequence(
                builder.if_only(
                    builder.not_(
                        is_equal(
                            builder,
                            xx(builder),
                            builder.use("__left_type"),
                            builder.call_method(right_types, "get", builder.field(builder.use("__index"), "value")),
                        )
                    ),
                    return_method(builder, bool_false(builder)),
                ),
                builder.increment(builder.field(builder.use("__index"), "value")),
            ),
        ),
        builder.return_(builder.not_(bool_false(builder))),
    )


def _same_option_type(builder, left, right):
    """Whether the optional types `left` and `right` are both absent or both the same type."""
    return builder.if_else(
        builder.field(left, "is_some"),
        and_bool(
            builder,
            builder.field(right, "is_some"),
            is_equal(builder, xx(builder), builder.field(left, "value"), builder.field(right, "value")),
        ),
        builder.not_(builder.field(right, "is_some")),
    )


def _callable_type(builder, out, object_name, description, marker, is_new):
    """A js function (`type_function{parameters, return_type}`, `return_type` possibly `void`) or constructor
    (`type_constructor{parameters, return_type}`): a call converts each argument to its parameter's type; a
    constructor's call is `new`."""
    _js_type(
        builder,
        out,
        object_name,
        builder.sequence(
            builder.let("__descriptions", builder.list_new(string_type(builder))),
            builder.foreach(
                inner_field(builder, "parameters"),
                "__parameter",
                push(builder, builder.use("__descriptions"), type_description(builder, builder.use("__parameter"))),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string(description + "("),
                    builder.join(builder.use("__descriptions"), ", "),
                    builder.string(") -> "),
                    type_description(builder, inner_field(builder, "return_type")),
                )
            ),
        ),
        marker,
        [aspect_id(builder, "function"), operator_id(builder, "eq"), operator_id(builder, "ne")],
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv")))),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), marker)),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                builder.not_(
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "return_type"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), marker, "return_type"),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                builder.not_(
                    _same_option_type(
                        builder,
                        inner_field(builder, "throws"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), marker, "throws"),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.return_(
                _same_types(
                    builder,
                    inner_field(builder, "parameters"),
                    aspect_call(builder, xx(builder), argument(builder, "other"), marker, "parameters"),
                )
            ),
        ),
        builder.string_constant("function"),
        [
            ("parameters", inner_field(builder, "parameters")),
            ("return_type", inner_field(builder, "return_type")),
            ("throws", inner_field(builder, "throws")),
        ],
    )
    _equality_implementations(builder, out, object_name)
    _function_call_implementation(
        builder,
        out,
        object_name,
        inner_field(builder, "parameters"),
        inner_field(builder, "return_type"),
        _concatenate(
            builder,
            "new " if is_new else "",
            _js_value_expr(builder, builder.use("callee")),
            "(",
            builder.join(builder.use("args"), ", "),
            ")",
        ),
        *_callee_cast(builder, outer(builder)),
        exception_type=inner_field(builder, "throws"),
    )


def _global_type(builder, out):
    """`js_global{name, type}`: the type of a declaration naming the js variable or global `name` of type `type` (its
    values are empties: the declaration is the lowering wrapper over the type). It stands in for `type`
    (`_stand_in_dispatch`): used, it is that variable, a place.
    """
    self_type(
        builder,
        out,
        "js_global",
        builder.concatenate(
            builder.string("js global "),
            inner_field(builder, "name"),
            builder.string(": "),
            type_description(builder, inner_field(builder, "type")),
        ),
        _stand_in_dispatch(builder, "aspect_global", inner_field(builder, "type")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                    type_can_cast_from(
                        builder, xx(builder), loc(builder), argument(builder, "dest_type"), inner_field(builder, "type")
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    argument(builder, "dest_type"),
                    code_value_of(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        _js_value(builder, inner_field(builder, "type"), inner_field(builder, "name"), False, True),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_global"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "type"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_global", "type"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("js_global"),
            object_type(builder, "aspect_global"),
            builder.entry("name", inner_field(builder, "name")),
            builder.entry("type", inner_field(builder, "type")),
        )
    )


def _function_dependency_fields(builder):
    return [
        ("id", target_builder.unique_type(builder)),
        ("name", string_type(builder)),
        ("parameters", builder.list_type(string_type(builder))),
        ("type", eval_type(builder)),
        ("cell", object_type(builder, "js_dependency_cell")),
    ]


def _function_dependency_type(builder, out):
    """`function_dependency{id, name, parameters, type, cell}`: a function dependency (`function_declare{name,
    parameters, type}`, given its body once by `function_implementation{dep, body}`, compiled then into its cell's unit,
    in a builder of its own), module-free: its values are empties (the dependency is the lowering wrapper over the
    type), standing in for `type` (`_stand_in_dispatch`); used in a body, the builder records the cell (the assembler
    takes the unit from it) and it is the function symbol by identity (a dependency never implemented is found at
    assembly); its body's compile errors are the first use's.
    """
    fields = _function_dependency_fields(builder)
    define_object(
        builder,
        out,
        "function_dependency",
        "js function dependency",
        builder.record(*[builder.entry(field_name, field_type) for field_name, field_type in fields]),
    )
    out.append(
        builder.implement_interface(
            builder.use("function_dependency"),
            object_type(builder, "function_dependency_interface"),
            *[builder.entry(field_name, inner_field(builder, field_name)) for field_name, _ in fields],
        )
    )
    self_type(
        builder,
        out,
        "function_dependency",
        builder.concatenate(
            builder.string("js function dependency "),
            inner_field(builder, "name"),
            builder.string(": "),
            type_description(builder, inner_field(builder, "type")),
        ),
        _stand_in_dispatch(builder, "function_dependency_interface", inner_field(builder, "type")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                    type_can_cast_from(
                        builder, xx(builder), loc(builder), argument(builder, "dest_type"), inner_field(builder, "type")
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            # (a dependency used before it is implemented is found at assembly: `js_needs.gather`)
            builder.let("module", _current_module(builder)),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(
                            builder.call_method(inner_field(builder, "cell"), "errs", builder.tuple()), "len"
                        ),
                        builder.int_of(0),
                    )
                ),
                return_method(
                    builder,
                    builder.eresult_errors(
                        code_value_type(builder),
                        builder.call_method(inner_field(builder, "cell"), "errs", builder.tuple()),
                    ),
                ),
            ),
            builder.call_method(
                builder.use("module"),
                "use_cell",
                builder.record(builder.entry("cell", inner_field(builder, "cell")), builder.entry("loc", loc(builder))),
            ),
            builder.let("symbol", _symbol_of(builder, inner_field(builder, "name"), inner_field(builder, "id"))),
            builder.return_(
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    argument(builder, "dest_type"),
                    code_value_of(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        _js_value(builder, inner_field(builder, "type"), builder.use("symbol")),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "function_dependency_interface"),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(
                            builder, xx(builder), argument(builder, "other"), "function_dependency_interface", "id"
                        ),
                    ),
                )
            ),
        ),
    )
    target_builder.dependency_declare_implementation(
        builder,
        out,
        "function_dependency",
        "js",
        declare_fields=(
            builder.entry(
                "cell",
                target_builder.cell_new(
                    builder, "js_dependency_cell", builder.use("__function_id"), argument(builder, "name")
                ),
            ),
        ),
        compile_body=lambda builder, field: target_builder.dependency_compile(
            builder,
            _DEPENDENCY_COMPILE,
            field,
            lambda errors: builder.sequence(builder.call_method(field("cell"), "set_errs", errors), builder.sequence()),
        ),
    )


# The typed arrays a data dependency may be (`_data_dependency_type`), by constructor name: their elements' range. A
# value is a host `int`, so the element types holding wider values (Uint32Array, the 64-bit ones) are absent.
TYPED_ARRAYS = [
    ("Int8Array", -128, 127),
    ("Uint8Array", 0, 255),
    ("Int16Array", -32768, 32767),
    ("Uint16Array", 0, 65535),
    ("Int32Array", -2147483648, 2147483647),
]


def _data_dependency_fields(builder):
    return [
        ("id", target_builder.unique_type(builder)),
        ("name", string_type(builder)),
        ("type", eval_type(builder)),
        ("values", builder.list_type(int_type(builder))),
        ("cell", object_type(builder, "js_dependency_cell")),
    ]


def _data_dependency_type(builder, out):
    """`data_dependency{id, name, type, values, cell}`: constant data as a dependency (`data_dependency{name, type,
    values}`), module-free: the typed array `type` (an object type named after one of TYPED_ARRAYS' constructors,
    `uint8array`/`int32array`'s types) holding the integers `values`. Its values are empties (the dependency is the
    lowering wrapper over the type) standing in for `type` (`_stand_in_dispatch`): used in a body, the dependency is a
    unit of its own (its cell, like a function dependency's: one line, `const <symbol> = new <type>([values]);`, the
    symbol by identity), the body records the cell (the assembler renders each unit once, among the functions) and the
    use is the symbol, the same array every time (never a copy). A value out of the element type's range is the use's
    error (`host_data_dependency_initializer`, kept in the cell: every use fails with it)."""
    fields = _data_dependency_fields(builder)
    _function_definition(
        builder,
        out,
        "host_data_dependency_initializer",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("values", builder.list_type(int_type(builder))),
        ),
        string_type(builder),
    )
    target_builder.function_fails(builder, "host_data_dependency_initializer")
    known = ", ".join(name for name, _, _ in TYPED_ARRAYS)
    checks = [
        builder.if_only(
            builder.equal(builder.use("type_name"), builder.string(name)),
            builder.sequence(
                builder.module_builder.set(_cell_value(builder, "low"), builder.int_of(low)),
                builder.module_builder.set(_cell_value(builder, "high"), builder.int_of(high)),
                builder.module_builder.set(_cell_value(builder, "known"), target_builder.bool_true(builder)),
            ),
        )
        for name, low, high in TYPED_ARRAYS
    ]
    function_implementation(
        builder,
        out,
        "host_data_dependency_initializer",
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "type"), "aspect_object")),
                target_builder.fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("js data_dependency type must be a typed array type, not "),
                        type_description(builder, argument(builder, "type")),
                    ),
                ),
            ),
            builder.let(
                "type_name", aspect_call(builder, xx(builder), argument(builder, "type"), "aspect_object", "name")
            ),
            _cell(builder, "low", builder.int_of(0)),
            _cell(builder, "high", builder.int_of(0)),
            _cell(builder, "known", target_builder.bool_false(builder)),
            *checks,
            builder.if_only(
                builder.not_(_cell_value(builder, "known")),
                target_builder.fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("js data_dependency type must be a typed array type (" + known + "), not "),
                        builder.use("type_name"),
                    ),
                ),
            ),
            # every value is checked before any failure leaves: the errors of all of them are the use's
            target_builder.gather_let(builder, "__value_collector"),
            builder.let("texts", builder.list_new(string_type(builder))),
            builder.foreach(
                argument(builder, "values"),
                "value",
                builder.sequence(
                    builder.if_only(
                        or_bool(
                            builder,
                            builder.module_builder.operator_lt(builder.use("value"), _cell_value(builder, "low")),
                            builder.module_builder.operator_gt(builder.use("value"), _cell_value(builder, "high")),
                        ),
                        builder.sequence(
                            *target_builder.error_push(
                                builder,
                                "__value_collector",
                                builder.concatenate(
                                    builder.string("js data_dependency value "),
                                    to_string(builder, builder.use("value")),
                                    builder.string(" is out of range for "),
                                    builder.use("type_name"),
                                ),
                            )
                        ),
                    ),
                    push(builder, builder.use("texts"), to_string(builder, builder.use("value"))),
                ),
            ),
            target_builder.fail_if_any(builder, builder.use("__value_collector")),
            builder.return_(
                builder.concatenate(
                    builder.string("new "),
                    builder.use("type_name"),
                    builder.string("(["),
                    builder.join(builder.use("texts"), ","),
                    builder.string("])"),
                )
            ),
        ),
    )
    define_object(
        builder,
        out,
        "data_dependency",
        "js data dependency",
        builder.record(*[builder.entry(field_name, field_type) for field_name, field_type in fields]),
    )
    out.append(
        builder.implement_interface(
            builder.use("data_dependency"),
            object_type(builder, "aspect_data_dependency"),
            *[builder.entry(field_name, inner_field(builder, field_name)) for field_name, _ in fields],
        )
    )
    self_type(
        builder,
        out,
        "data_dependency",
        builder.concatenate(
            builder.string("js data dependency "),
            inner_field(builder, "name"),
            builder.string(": "),
            type_description(builder, inner_field(builder, "type")),
        ),
        _stand_in_dispatch(builder, "aspect_data_dependency", inner_field(builder, "type")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                    type_can_cast_from(
                        builder, xx(builder), loc(builder), argument(builder, "dest_type"), inner_field(builder, "type")
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let("module", _current_module(builder)),
            builder.let("cell", inner_field(builder, "cell")),
            builder.let(
                "symbol",
                target_builder.symbol_of(builder, inner_field(builder, "name"), inner_field(builder, "id"), "$"),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.not_(
                        builder.field(builder.call_method(builder.use("cell"), "unit", builder.tuple()), "is_some")
                    ),
                    builder.equal(
                        builder.field(builder.call_method(builder.use("cell"), "errs", builder.tuple()), "len"),
                        builder.int_of(0),
                    ),
                ),
                builder.sequence(
                    builder.let(
                        "initializer",
                        builder.match_eresult(
                            host_call_record(
                                builder,
                                "host_data_dependency_initializer",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("type", inner_field(builder, "type")),
                                builder.entry("values", inner_field(builder, "values")),
                            ),
                            "__errors",
                            builder.use("__errors"),
                            builder.sequence(
                                builder.call_method(builder.use("cell"), "set_errs", builder.use("__errors")),
                                return_method(
                                    builder, builder.eresult_errors(code_value_type(builder), builder.use("__errors"))
                                ),
                            ),
                        ),
                    ),
                    # the unit's needs: its own (the assembler takes a unit from the needs listing it)
                    builder.let(
                        "__unit_needs",
                        construct(
                            builder,
                            "js_needs",
                            builder.entry("id", target_builder.fresh_unique(builder)),
                            builder.entry("funcs", builder.list_new(lowered_object_type(builder, "js_function"))),
                            builder.entry("statements", _text_new(builder)),
                            builder.entry("uses", builder.list_new(lowered_object_type(builder, "js_dependency_use"))),
                        ),
                    ),
                    builder.let("__unit_text", _text_new(builder)),
                    _add_plain(
                        builder,
                        builder.use("__unit_text"),
                        builder.concatenate(
                            builder.string("const "),
                            builder.use("symbol"),
                            builder.string(" = "),
                            builder.use("initializer"),
                            builder.string(";"),
                        ),
                    ),
                    builder.let(
                        "__unit",
                        construct(
                            builder,
                            "js_function",
                            builder.entry("symbol", builder.use("symbol")),
                            builder.entry("name", inner_field(builder, "name")),
                            builder.entry("text", builder.use("__unit_text")),
                            builder.entry(
                                "needs", target_builder.object_value(builder, "js_needs", builder.use("__unit_needs"))
                            ),
                        ),
                    ),
                    push(
                        builder,
                        builder.call_method(builder.use("__unit_needs"), "funcs", builder.tuple()),
                        builder.use("__unit"),
                    ),
                    builder.call_method(
                        builder.use("cell"),
                        "set_unit",
                        target_builder.object_value(builder, "js_function", builder.use("__unit")),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(builder.call_method(builder.use("cell"), "errs", builder.tuple()), "len"),
                        builder.int_of(0),
                    )
                ),
                return_method(
                    builder,
                    builder.eresult_errors(
                        code_value_type(builder), builder.call_method(builder.use("cell"), "errs", builder.tuple())
                    ),
                ),
            ),
            builder.call_method(
                builder.use("module"),
                "use_cell",
                builder.record(builder.entry("cell", builder.use("cell")), builder.entry("loc", loc(builder))),
            ),
            builder.return_(
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    argument(builder, "dest_type"),
                    code_value_of(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        _js_value(builder, inner_field(builder, "type"), builder.use("symbol")),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_data_dependency"),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_data_dependency", "id"),
                    ),
                )
            ),
        ),
    )
    # `data_dependency{name, type, values}`: the dependency, as its lowering wrapper (a host value; lowered into a body,
    # the array)
    _function_definition(
        builder,
        out,
        "c_data_dependency",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("values", builder.list_type(int_type(builder))),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        out,
        "c_data_dependency",
        body(
            builder,
            builder.return_(
                target_builder.lower_wrapper(
                    builder,
                    builder.module_builder.labeled(
                        "__data_dependency",
                        builder.sequence(
                            builder.let("__identity", target_builder.fresh_unique(builder)),
                            builder.module_builder.return_to(
                                "__data_dependency",
                                construct(
                                    builder,
                                    "data_dependency",
                                    builder.entry("id", builder.use("__identity")),
                                    builder.entry("name", argument(builder, "name")),
                                    builder.entry("type", argument(builder, "type")),
                                    builder.entry("values", argument(builder, "values")),
                                    builder.entry(
                                        "cell",
                                        target_builder.cell_new(
                                            builder,
                                            "js_dependency_cell",
                                            builder.use("__identity"),
                                            argument(builder, "name"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )


def _artifact_id_option_type(builder):
    return builder.call(
        builder.module_builder.types_option(), builder.module_builder.builtin("types", "artifact_id_source")
    )


def _object_exporter(builder, out):
    """The artifact exporter of declared object types (`type_object_exporter`). An object type may refer to itself
    through its members, so it exports independently, the way the compiler's own recursive types do: the first export
    reserves the type's artifact id (kept on the type) and stores its body, any later one (a cycle back to it) is a
    reference to that id. The body's data is `{name, fields, methods}`, each member `{name, type}` with `type` the
    member type's artifact; its exporter is this exporter object. Import creates the type, registers it under its id
    before importing the member types (so a cycle back resolves to it), then attaches the members.
    """
    artifact_type = builder.module_builder.builtin("types", "artifact")
    object_type = builder.module_builder.builtin("types", "object")
    json_type = builder.module_builder.builtin("types", "json_value")
    artifact_context = builder.field(xx(builder), "vx", "ix")
    exporter_interface = builder.eval_builtin("artifact_exporter")

    def json_string(value):
        return builder.call(builder.eval_builtin("json_string"), value)

    def member_json(kind):
        """The members `kind` of `object_type` as a json array, an eresult: every member is exported before any failure
        leaves, the errors of all of them together."""
        collector = "__member_json_collector_" + kind
        whole = "__member_json_whole_" + kind
        part = "__member_json_part_" + kind
        fail = target_builder.fail_collect(builder, collector, builder.module_builder.return_label(part))
        return builder.module_builder.labeled(
            whole,
            builder.sequence(
                target_builder.gather_let(builder, collector),
                builder.let("__array", builder.list_new(json_type)),
                builder.foreach(
                    builder.call_method(builder.use("object_type"), kind, builder.tuple()),
                    "member",
                    builder.module_builder.labeled(
                        part,
                        builder.sequence(
                            builder.let(
                                "exporter",
                                interface_call(
                                    builder,
                                    builder.module_builder.eval_type(),
                                    "artifact_exporter",
                                    builder.field(builder.use("member"), "type"),
                                    xx(builder),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("exporter"), "is_some")),
                                fail(
                                    builder.concatenate(
                                        builder.string("js: member type of "),
                                        builder.field(builder.use("member"), "name"),
                                        builder.string(" cannot be exported"),
                                    )
                                ),
                            ),
                            builder.let(
                                "member_artifact",
                                target_builder.unwrap_or(
                                    builder,
                                    interface_call(
                                        builder,
                                        exporter_interface,
                                        "export",
                                        builder.field(builder.use("exporter"), "value"),
                                        builder.record(
                                            builder.entry("xx", xx(builder)),
                                            builder.entry("loc", loc(builder)),
                                            builder.entry(
                                                "value",
                                                as_object(builder, builder.field(builder.use("member"), "type")),
                                            ),
                                        ),
                                    ),
                                    fail,
                                ),
                            ),
                            push(
                                builder,
                                builder.use("__array"),
                                builder.call(
                                    builder.eval_builtin("json_object"),
                                    builder.map_new(
                                        string_type(builder),
                                        json_type,
                                        builder.entry(
                                            "name", json_string(builder.field(builder.use("member"), "name"))
                                        ),
                                        builder.entry(
                                            "type",
                                            builder.call(
                                                builder.eval_builtin("artifact_json_encode"),
                                                builder.use("member_artifact"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.equal(builder.field(builder.use(collector), "len"), builder.int_of(0))),
                    builder.module_builder.return_to(whole, builder.eresult_errors(json_type, builder.use(collector))),
                ),
                builder.module_builder.return_to(
                    whole,
                    builder.eresult_ok(
                        json_type, builder.call(builder.eval_builtin("json_array"), builder.use("__array"))
                    ),
                ),
            ),
        )

    def json_get(json_object, key, kind):
        return builder.call(
            builder.module_builder.must_reinterpret(),
            builder.tuple(
                builder.field(builder.call_method(json_object, "get", builder.string(key)), "value"),
                builder.module_builder.builtin("types", kind),
            ),
        )

    out.append(
        builder.implement_interface(
            builder.use("type_object_exporter"),
            exporter_interface,
            builder.entry(
                "export",
                body(
                    builder,
                    builder.let("object_type", reinterpret(builder, argument(builder, "value"), "type_object")),
                    builder.let(
                        "known", builder.call_method(builder.use("object_type"), "artifact_id", builder.tuple())
                    ),
                    builder.if_only(
                        builder.field(builder.use("known"), "is_some"),
                        return_method(
                            builder,
                            builder.eresult_ok(
                                artifact_type,
                                builder.call(
                                    builder.eval_builtin("artifact_ref"),
                                    builder.field(builder.use("known"), "value"),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "id",
                        interface_call(
                            builder,
                            builder.eval_builtin("artifacts"),
                            "reserve_id",
                            builder.field(artifact_context, "artifacts"),
                            builder.call_method(artifact_context, "compile_id", builder.tuple()),
                        ),
                    ),
                    builder.call_method(builder.use("object_type"), "set_artifact_id", builder.use("id")),
                    # the identity, exported as the unique's own artifact: the exporter of the unique value (its
                    # constant form's artifact aspect), not of the unique type
                    builder.let(
                        "unique_exporter",
                        target_builder.interface_call_no_argument(
                            builder,
                            target_builder.aspect_interface(builder, "artifact"),
                            "exporter",
                            builder.field(
                                target_builder.aspect_lookup(
                                    builder,
                                    xx(builder),
                                    target_builder.interface_call(
                                        builder,
                                        target_builder.aspect_interface(builder, "dynamic_const"),
                                        "const_form",
                                        builder.field(
                                            target_builder.aspect_lookup(
                                                builder,
                                                xx(builder),
                                                target_builder.unique_type(builder),
                                                target_builder.aspect_interface(builder, "dynamic_const"),
                                            ),
                                            "value",
                                        ),
                                        xx(builder),
                                    ),
                                    target_builder.aspect_interface(builder, "artifact"),
                                ),
                                "value",
                            ),
                        ),
                    ),
                    # The body names this exporter object: its own artifact, inline or by reference.
                    # An instance's data exports through its type's `artifact` aspect (as `artifact_exporter_impl`).
                    builder.let(
                        "self_dynamic_const",
                        builder.field(
                            aspect_lookup(
                                builder,
                                xx(builder),
                                lowered_object_type(builder, "type_object_exporter"),
                                aspect_interface(builder, "dynamic_const"),
                            ),
                            "value",
                        ),
                    ),
                    builder.let(
                        "self_const_form",
                        interface_call(
                            builder,
                            aspect_interface(builder, "dynamic_const"),
                            "const_form",
                            builder.use("self_dynamic_const"),
                            xx(builder),
                        ),
                    ),
                    builder.let(
                        "self_exporter",
                        builder.option_some(
                            exporter_interface,
                            interface_call_no_argument(
                                builder,
                                aspect_interface(builder, "artifact"),
                                "exporter",
                                builder.field(
                                    aspect_lookup(
                                        builder,
                                        xx(builder),
                                        builder.use("self_const_form"),
                                        aspect_interface(builder, "artifact"),
                                    ),
                                    "value",
                                ),
                            ),
                        ),
                    ),
                    # the members and the identity and exporter artifacts export before any failure leaves: their
                    # errors together
                    *deferred_method(
                        builder,
                        artifact_type,
                        ("fields_json", member_json("fields")),
                        ("methods_json", member_json("methods")),
                        ("index_json", member_json("index")),
                        (
                            "identity_artifact",
                            interface_call(
                                builder,
                                exporter_interface,
                                "export",
                                builder.use("unique_exporter"),
                                builder.record(
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry(
                                        "value",
                                        as_object(
                                            builder,
                                            builder.call_method(builder.use("object_type"), "id", builder.tuple()),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "self_artifact",
                            interface_call(
                                builder,
                                exporter_interface,
                                "export",
                                builder.field(builder.use("self_exporter"), "value"),
                                builder.record(
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("value", as_object(builder, outer(builder))),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "data",
                        builder.call(
                            builder.eval_builtin("json_object"),
                            builder.map_new(
                                string_type(builder),
                                json_type,
                                builder.entry(
                                    "id",
                                    builder.call(
                                        builder.eval_builtin("artifact_json_encode"),
                                        builder.use("identity_artifact"),
                                    ),
                                ),
                                builder.entry(
                                    "name",
                                    json_string(
                                        builder.call_method(builder.use("object_type"), "name", builder.tuple())
                                    ),
                                ),
                                builder.entry("fields", builder.use("fields_json")),
                                builder.entry("methods", builder.use("methods_json")),
                                builder.entry("index", builder.use("index_json")),
                            ),
                        ),
                    ),
                    builder.let(
                        "body_exporter",
                        builder.match_eresult(
                            builder.call(
                                builder.module_builder.reinterpret(),
                                builder.tuple(
                                    loc(builder),
                                    builder.use("self_artifact"),
                                    builder.module_builder.builtin("types", "artifact_inline"),
                                ),
                            ),
                            "__inline",
                            builder.call(
                                builder.eval_builtin("artifact_body_exporter_body"),
                                builder.field(builder.use("__inline"), "body"),
                            ),
                            builder.call(
                                builder.eval_builtin("artifact_body_exporter_source_ref"),
                                builder.field(
                                    builder.call(
                                        builder.module_builder.must_reinterpret(),
                                        builder.tuple(
                                            builder.use("self_artifact"),
                                            builder.module_builder.builtin("types", "artifact_ref"),
                                        ),
                                    ),
                                    "id",
                                ),
                            ),
                        ),
                    ),
                    interface_call(
                        builder,
                        builder.eval_builtin("artifacts"),
                        "set",
                        builder.field(artifact_context, "artifacts"),
                        builder.record(
                            builder.entry("id", builder.use("id")),
                            builder.entry(
                                "body",
                                builder.call(
                                    builder.eval_builtin("artifact_body"),
                                    builder.record(
                                        builder.entry("data", builder.use("data")),
                                        builder.entry("exporter", builder.use("body_exporter")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            artifact_type, builder.call(builder.eval_builtin("artifact_ref"), builder.use("id"))
                        )
                    ),
                ),
            ),
            builder.entry(
                "import_from_data",
                body(
                    builder,
                    builder.let(
                        "entries",
                        builder.call(
                            builder.module_builder.must_reinterpret(),
                            builder.tuple(
                                argument(builder, "data"), builder.module_builder.builtin("types", "json_object")
                            ),
                        ),
                    ),
                    builder.let(
                        "object_type",
                        construct(
                            builder,
                            "type_object",
                            builder.entry(
                                "id",
                                builder.call(
                                    builder.module_builder.must_reinterpret(),
                                    builder.tuple(
                                        unwrap_method(
                                            builder,
                                            builder.call(
                                                builder.eval_builtin("artifact_import"),
                                                builder.record(
                                                    builder.entry("xx", xx(builder)),
                                                    builder.entry("loc", loc(builder)),
                                                    builder.entry(
                                                        "artifact",
                                                        builder.call(
                                                            builder.eval_builtin("artifact_json_decode"),
                                                            builder.field(
                                                                builder.call_method(
                                                                    builder.use("entries"),
                                                                    "get",
                                                                    builder.string("id"),
                                                                ),
                                                                "value",
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            object_type,
                                        ),
                                        target_builder.unique_type(builder),
                                    ),
                                ),
                            ),
                            builder.entry(
                                "name",
                                builder.field(
                                    json_get(builder.use("entries"), "name", "json_string"),
                                    "value",
                                ),
                            ),
                            builder.entry("fields", builder.list_new(_member_type(builder))),
                            builder.entry("methods", builder.list_new(_member_type(builder))),
                            builder.entry("index", builder.list_new(_member_type(builder))),
                            builder.entry("artifact_id", argument(builder, "id")),
                        ),
                    ),
                    # A declaration's members may refer back to it: it is registered with the running import before
                    # they are imported (the compiler's early entry for cyclic artifacts).
                    builder.if_only(
                        builder.field(argument(builder, "id"), "is_some"),
                        builder.call(
                            builder.eval_builtin("artifact_import_early"),
                            builder.record(
                                builder.entry("xx", xx(builder)),
                                builder.entry("id", builder.field(argument(builder, "id"), "value")),
                                builder.entry("value", as_object(builder, builder.use("object_type"))),
                            ),
                        ),
                    ),
                    # every member is imported before any failure leaves: the errors of all of them together
                    target_builder.gather_let(builder, "__import_member_collector"),
                    *[
                        builder.foreach(
                            builder.call_method(
                                json_get(builder.use("entries"), kind, "json_array"),
                                "elements",
                                builder.tuple(),
                            ),
                            "element",
                            builder.module_builder.labeled(
                                "__import_member_" + kind,
                                builder.sequence(
                                    builder.let(
                                        "member_object",
                                        builder.call(
                                            builder.module_builder.must_reinterpret(),
                                            builder.tuple(
                                                builder.use("element"),
                                                builder.module_builder.builtin("types", "json_object"),
                                            ),
                                        ),
                                    ),
                                    builder.let(
                                        "member_type",
                                        target_builder.unwrap_or(
                                            builder,
                                            builder.call(
                                                builder.eval_builtin("artifact_import"),
                                                builder.record(
                                                    builder.entry("xx", xx(builder)),
                                                    builder.entry("loc", loc(builder)),
                                                    builder.entry(
                                                        "artifact",
                                                        builder.call(
                                                            builder.eval_builtin("artifact_json_decode"),
                                                            builder.field(
                                                                builder.call_method(
                                                                    builder.use("member_object"),
                                                                    "get",
                                                                    builder.string("type"),
                                                                ),
                                                                "value",
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            target_builder.fail_collect(
                                                builder,
                                                "__import_member_collector",
                                                builder.module_builder.return_label("__import_member_" + kind),
                                            ),
                                        ),
                                    ),
                                    builder.call_method(
                                        builder.use("object_type"),
                                        "add_" + kind,
                                        _member_declared(
                                            builder,
                                            builder.field(
                                                json_get(builder.use("member_object"), "name", "json_string"), "value"
                                            ),
                                            builder.call(
                                                builder.module_builder.must_reinterpret(),
                                                builder.tuple(builder.use("member_type"), eval_type(builder)),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        )
                        for kind in ["fields", "methods", "index"]
                    ],
                    builder.if_only(
                        builder.not_(
                            builder.equal(
                                builder.field(builder.use("__import_member_collector"), "len"), builder.int_of(0)
                            )
                        ),
                        return_method(
                            builder, builder.eresult_errors(object_type, builder.use("__import_member_collector"))
                        ),
                    ),
                    builder.return_(builder.eresult_ok(object_type, as_object(builder, builder.use("object_type")))),
                ),
            ),
        )
    )


def _member_type(builder):
    """A host object's member: its key (a constkey: how a field is looked up), its js name (the host property: how
    the code reads it) and its type."""
    return builder.record(
        builder.entry("key", builder.module_builder.types_constkey()),
        builder.entry("name", string_type(builder)),
        builder.entry("type", eval_type(builder)),
    )


def _member_key(builder, member):
    return builder.field(member, "key")


def _member_declared(builder, name, type_):
    """A declared member: `name` (its js name) is its key too (a declaration names the member outside)."""
    return builder.sequence(
        builder.let("__member_name", name),
        builder.return_(
            builder.record(
                builder.entry(
                    "key",
                    builder.module_builder.as_(builder.use("__member_name"), builder.module_builder.types_constkey()),
                ),
                builder.entry("name", builder.use("__member_name")),
                builder.entry("type", type_),
            )
        ),
    )


def _declared_type(builder):
    """A declared member as host code hands it (`host_members`): its js name and its type; the name is its key."""
    return builder.record(builder.entry("name", string_type(builder)), builder.entry("type", eval_type(builder)))


def _member_in(builder, members, key):
    """The member `key` of `members`, known to be there (a checked implementation's)."""
    return builder.field(
        target_builder.member_find(
            builder, members, _member_type(builder), lambda member: _member_key(builder, member), key
        ),
        "value",
        "member",
    )


def _members_type(builder):
    return builder.list_type(_member_type(builder))


def _variant_entry_type(builder):
    """A union's variant: its key (any constkey) and its type."""
    return builder.record(
        builder.entry("key", builder.module_builder.types_constkey()), builder.entry("type", eval_type(builder))
    )


def _variants_type(builder):
    return builder.list_type(_variant_entry_type(builder))


def _method_value(builder, receiver_code_value, form, signature):
    """A method value over the receiver `receiver_code_value`: typed `type_method{form, signature}`, its expression the
    receiver's."""
    return code_value_of(
        builder,
        code_value_code(builder, receiver_code_value),
        _js_value(
            builder,
            construct(builder, "type_method", builder.entry("form", form), builder.entry("signature", signature)),
            _js_value_expr(builder, receiver_code_value),
        ),
    )


def _form_dot(builder, name):
    return builder.call(builder.lower_use("js_method_form_dot"), builder.record(builder.entry("name", name)))


def _form_wrap(builder, js):
    return builder.call(builder.lower_use("js_method_form_wrap"), builder.record(builder.entry("js", js)))


def _form_equal(builder, form_a, form_b):
    """Whether two method forms are the same member or the same wrapping function."""
    no = builder.module_builder.as_(builder.boolean(False), bool_type(builder))
    return builder.match_of(
        form_a,
        "form_a",
        None,
        builder.entry(
            "dot",
            builder.match_of(
                form_b,
                "form_b",
                no,
                builder.entry(
                    "dot",
                    builder.equal(
                        builder.field(builder.use("form_a"), "name"), builder.field(builder.use("form_b"), "name")
                    ),
                ),
            ),
        ),
        builder.entry(
            "wrap",
            builder.match_of(
                form_b,
                "form_b",
                no,
                builder.entry(
                    "wrap",
                    builder.equal(
                        builder.field(builder.use("form_a"), "js"), builder.field(builder.use("form_b"), "js")
                    ),
                ),
            ),
        ),
    )


def _field_implementation(builder, out, object_name, body_):
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "field"),
            builder.entry("field", body_),
        )
    )


def _tuple_elements(builder, code_value, what):
    """Binds `elements` to the elements of the tuple value `code_value`, else returns an error (the errors of every
    element together)."""
    return target_builder.tuple_elements_any(builder, "js: " + what + " must be a tuple", code_value, "elements")


def _record_fields(builder, label, key, fail):
    """In a definition's body: binds `keys` (constkeys, in canonical order) and `elements` (their js types)
    to the record of types of its field `key` (fields keyed by any constkeys), else leaves by `fail` (every
    field's errors together)."""
    return [
        builder.let("field_code_value", _definition_field(builder, key, fail)),
        builder.let(
            "fields_record",
            aspect_lookup(
                builder,
                xx(builder),
                code_value_value_type(builder, builder.use("field_code_value")),
                aspect_interface(builder, "record"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("fields_record"), "is_some")),
            fail(label + " fields must be a record of types"),
        ),
        builder.let("names", builder.list_new(builder.module_builder.types_constkey())),
        builder.let("by_name", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
        # every field is checked before any failure leaves: the errors of all of them together
        *target_builder.parts_each(
            builder,
            fail,
            "fields_part",
            lambda part: builder.foreach(
                interface_call(
                    builder,
                    aspect_interface(builder, "record"),
                    "take_fields",
                    builder.field(builder.use("fields_record"), "value"),
                    builder.record(
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("value", code_value_value(builder, builder.use("field_code_value"))),
                    ),
                ),
                "field_entry",
                part.block(
                    builder.let("field_key", builder.field(builder.use("field_entry"), "key")),
                    builder.let(
                        "field_type_code_value",
                        target_builder.unwrap_or(
                            builder, builder.field(builder.use("field_entry"), "value"), part.fail
                        ),
                    ),
                    *target_builder.const_type_argument(
                        builder, label, builder.use("field_type_code_value"), "field_type", part.fail
                    ),
                    builder.if_only(
                        builder.not_(has_aspect(builder, xx(builder), builder.use("field_type"), "aspect_js_type")),
                        part.fail(
                            builder.concatenate(
                                builder.string(label + " fields must be js types, not "),
                                type_description(builder, builder.use("field_type")),
                            )
                        ),
                    ),
                    push(builder, builder.use("names"), builder.use("field_key")),
                    builder.call_method(
                        builder.use("by_name"),
                        "put",
                        builder.tuple(builder.use("field_key"), builder.use("field_type")),
                    ),
                ),
            ),
        ),
        builder.let("keys", builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("names"))),
        builder.let("elements", builder.list_new(eval_type(builder))),
        builder.foreach(
            builder.use("keys"),
            "canonical_key",
            push(
                builder,
                builder.use("elements"),
                builder.call_method(builder.use("by_name"), "get", builder.use("canonical_key")),
            ),
        ),
    ]


def _record_type(builder, out):
    """`js.record{fields}`: a record defined here (not a host object: `js.object` declares those), its fields keyed
    by any constkeys. A value is a js Array of the fields in canonical key order, so no field has a name in the
    emitted code; `r.k` reads a field (a place); a record with exactly its keys converts to it field by field."""
    keys = inner_field(builder, "keys")
    elements = inner_field(builder, "elements")
    _js_type(
        builder,
        out,
        "type_record",
        builder.module_builder.labeled(
            "__record_description",
            builder.sequence(
                builder.if_only(
                    builder.field(inner_field(builder, "named"), "is_some"),
                    builder.module_builder.return_to(
                        "__record_description", builder.field(inner_field(builder, "named"), "value")
                    ),
                ),
                builder.let("descriptions", builder.list_new(string_type(builder))),
                target_builder.zip_lists(
                    builder,
                    keys,
                    elements,
                    "description_key",
                    "description_type",
                    eval_type(builder),
                    push(
                        builder,
                        builder.use("descriptions"),
                        builder.concatenate(
                            target_builder.key_string(builder, builder.use("description_key")),
                            builder.string(": "),
                            type_description(builder, builder.use("description_type")),
                        ),
                    ),
                ),
                builder.module_builder.return_to(
                    "__record_description",
                    builder.concatenate(
                        builder.string("js.record{"),
                        builder.join(builder.use("descriptions"), ", "),
                        builder.string("}"),
                    ),
                ),
            ),
        ),
        "aspect_record",
        [aspect_id(builder, "field"), aspect_id(builder, "record")],
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let(
                "record_aspect",
                aspect_lookup(builder, xx(builder), source_type(builder), aspect_interface(builder, "record")),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("record_aspect"), "is_some")),
                return_method(builder, bool_false(builder)),
            ),
            count_let(builder, "source_count"),
            builder.foreach(
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("record_aspect"), "value"),
                ),
                "entry",
                builder.sequence(
                    builder.increment(builder.field(builder.use("source_count"), "value")),
                    builder.let(
                        "field_type",
                        target_builder.member_type(builder, keys, elements, builder.field(builder.use("entry"), "key")),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("field_type"), "is_some")),
                        return_method(builder, bool_false(builder)),
                    ),
                    builder.if_only(
                        builder.not_(
                            type_can_cast_from(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.field(builder.use("field_type"), "value"),
                                builder.field(builder.use("entry"), "value"),
                            )
                        ),
                        return_method(builder, bool_false(builder)),
                    ),
                ),
            ),
            count_let(builder, "key_count"),
            count_loop(builder, "key_count", keys),
            builder.return_(
                builder.equal(
                    builder.field(builder.use("source_count"), "value"),
                    builder.field(builder.use("key_count"), "value"),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let("record_parts", target_builder.composite_parts(builder, argument(builder, "cv"), "record")),
            builder.let("out", _instructions_new(builder)),
            _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("parts", builder.list_new(string_type(builder))),
            # every field is converted before any failure leaves: the errors of all of them together
            *target_builder.parts_each(
                builder,
                target_builder.fail_return(builder),
                "record_convert_field",
                lambda part: target_builder.zip_lists(
                    builder,
                    keys,
                    elements,
                    "field_key",
                    "field_type",
                    eval_type(builder),
                    part.block(
                        builder.let(
                            "field_value",
                            target_builder.unwrap_or(
                                builder,
                                cast_value(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    builder.use("field_type"),
                                    target_builder.unwrap_or(
                                        builder,
                                        builder.call_method(
                                            builder.use("record_parts"), "get", builder.use("field_key")
                                        ),
                                        part.fail,
                                    ),
                                ),
                                part.fail,
                            ),
                        ),
                        _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("field_value"))),
                        push(builder, builder.use("parts"), _js_value_expr(builder, builder.use("field_value"))),
                    ),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        _code_of(builder, builder.use("out")),
                        _js_value(
                            builder,
                            outer(builder),
                            _concatenate(builder, "[", builder.join(builder.use("parts"), ", "), "]"),
                        ),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_record")),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                or_bool(
                    builder,
                    builder.field(inner_field(builder, "named"), "is_some"),
                    aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_record", "nominal"),
                ),
                return_method(
                    builder,
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_record", "id"),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    target_builder.keys_equal(
                        builder,
                        keys,
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_record", "keys"),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            target_builder.zip_lists(
                builder,
                elements,
                aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_record", "elements"),
                "element_a",
                "element_b",
                eval_type(builder),
                builder.if_only(
                    builder.not_(is_equal(builder, xx(builder), builder.use("element_a"), builder.use("element_b"))),
                    return_method(builder, bool_false(builder)),
                ),
            ),
            builder.return_(builder.not_(bool_false(builder))),
        ),
        builder.string_constant("object"),
        [
            ("keys", keys),
            ("elements", elements),
            ("id", inner_field(builder, "id")),
            ("nominal", builder.field(inner_field(builder, "named"), "is_some")),
        ],
    )
    # A record is its fields by key (a value is a js Array in canonical key order; a field reads its element).
    out.append(
        builder.implement_interface(
            builder.use("type_record"),
            aspect_interface(builder, "record"),
            builder.entry(
                "field_types",
                builder.sequence(
                    builder.let(
                        "field_types", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))
                    ),
                    target_builder.zip_lists(
                        builder,
                        keys,
                        elements,
                        "field_key",
                        "field_type",
                        eval_type(builder),
                        builder.call_method(
                            builder.use("field_types"),
                            "put",
                            builder.tuple(builder.use("field_key"), builder.use("field_type")),
                        ),
                    ),
                    builder.return_(builder.use("field_types")),
                ),
            ),
            builder.entry(
                "take_fields",
                builder.sequence(
                    builder.let(
                        "field_results",
                        builder.map_new(builder.module_builder.types_constkey(), eresult_code_value_type(builder)),
                    ),
                    builder.let("record_value", reinterpret(builder, argument(builder, "value"), "js_value")),
                    count_let(builder, "record_index"),
                    target_builder.zip_lists(
                        builder,
                        keys,
                        elements,
                        "part_key",
                        "part_type",
                        eval_type(builder),
                        builder.call_method(
                            builder.use("field_results"),
                            "put",
                            builder.tuple(
                                builder.use("part_key"),
                                builder.eresult_ok(
                                    code_value_type(builder),
                                    code_value_of(
                                        builder,
                                        code_none(builder, loc(builder)),
                                        _js_value(
                                            builder,
                                            builder.use("part_type"),
                                            _concatenate(
                                                builder,
                                                builder.call_method(
                                                    builder.use("record_value"), "expr", builder.tuple()
                                                ),
                                                "[",
                                                to_string(builder, builder.field(builder.use("record_index"), "value")),
                                                "]",
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.increment(builder.field(builder.use("record_index"), "value")),
                    ),
                    builder.return_(builder.use("field_results")),
                ),
            ),
        )
    )
    out.append(
        builder.method_implementation(
            builder.use("type_record"),
            "set_fields",
            builder.record(
                builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
                builder.entry("elements", builder.list_type(eval_type(builder))),
            ),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        inner_field(builder, "implemented"),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("js: record "),
                                builder.field(inner_field(builder, "named"), "value"),
                                builder.string(" is implemented twice"),
                            )
                        ),
                    ),
                    builder.module_builder.set(inner_field(builder, "keys"), argument(builder, "keys")),
                    builder.module_builder.set(inner_field(builder, "elements"), argument(builder, "elements")),
                    builder.module_builder.set(
                        inner_field(builder, "implemented"),
                        builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                    ),
                ),
            ),
        )
    )
    _field_implementation(
        builder,
        out,
        "type_record",
        body(
            builder,
            _receiver_result(builder),
            builder.let("key", argument(builder, "key")),
            builder.let("index", target_builder.member_index(builder, keys, builder.use("key"))),
            builder.let("field_type", target_builder.member_type(builder, keys, elements, builder.use("key"))),
            builder.if_only(
                builder.not_(builder.field(builder.use("field_type"), "is_some")),
                _key_miss(
                    builder,
                    builder.concatenate(
                        builder.string("js: the record has no field "),
                        target_builder.key_string(builder, builder.use("key")),
                    ),
                ),
            ),
            builder.let("value", unwrap_code_value_method(builder, builder.use("value__result"))),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_value_code(builder, builder.use("value")),
                        _js_value(
                            builder,
                            builder.field(builder.use("field_type"), "value"),
                            _concatenate(
                                builder,
                                _js_value_expr(builder, builder.use("value")),
                                "[",
                                to_string(builder, builder.use("index")),
                                "]",
                            ),
                            False,
                            True,
                        ),
                    ),
                )
            ),
        ),
    )


def _array_at_type(builder, out):
    """`a.at(i)` on a js array: the bound method, its call the element `a[i]` (a place)."""
    target_builder.method_type(
        builder, out, "type_array_at", "js array at", fields=(builder.entry("element", eval_type(builder)),)
    )
    out.append(
        builder.implement_interface(
            builder.use("type_array_at"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let(
                        "receiver",
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "function")),
                            code_value_value(builder, target_builder.receiver_of(builder)),
                        ),
                    ),
                    builder.let(
                        "index", _convert_to(builder, _unit_type(builder, "type_number"), argument(builder, "argument"))
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                _code_of(
                                    builder,
                                    _sequence_instructions(builder, builder.use("receiver"), builder.use("index")),
                                ),
                                _js_value(
                                    builder,
                                    inner_field(builder, "element"),
                                    _concatenate(
                                        builder,
                                        _js_value_expr(builder, builder.use("receiver")),
                                        "[",
                                        _js_value_expr(builder, builder.use("index")),
                                        "]",
                                    ),
                                    False,
                                    True,
                                ),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _array_type(builder, out):
    """`js.array{element}`: a js Array of `element`. `a.length` (a number), `a[i]` (an element, a place), `a.push(v)`,
    `a.pop()` (the last element, which an empty array has not: the caller's to know), and `a.iter()`, a `js.cursor` over
    it (so `foreach` works); a tuple of elements converts to an array literal."""
    element = inner_field(builder, "element")
    _js_type(
        builder,
        out,
        "type_array",
        builder.concatenate(builder.string("array("), type_description(builder, element), builder.string(")")),
        "aspect_array",
        [aspect_id(builder, "field"), operator_id(builder, "eq"), operator_id(builder, "ne")],
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let("tuple_types", target_builder.tuple_types(builder, xx(builder), source_type(builder))),
            builder.if_only(
                builder.not_(builder.field(builder.use("tuple_types"), "is_some")),
                return_method(builder, bool_false(builder)),
            ),
            builder.foreach(
                builder.field(builder.use("tuple_types"), "value"),
                "element_type",
                builder.if_only(
                    builder.not_(
                        type_can_cast_from(builder, xx(builder), loc(builder), element, builder.use("element_type"))
                    ),
                    return_method(builder, bool_false(builder)),
                ),
            ),
            builder.return_(builder.not_(bool_false(builder))),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            *_tuple_elements(builder, argument(builder, "cv"), "an array literal"),
            builder.let("out", _instructions_new(builder)),
            _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("parts", builder.list_new(string_type(builder))),
            # every element is converted before any failure leaves: the errors of all of them together
            *target_builder.parts_each(
                builder,
                target_builder.fail_return(builder),
                "array_convert_element",
                lambda part: builder.foreach(
                    builder.use("elements"),
                    "element_code_value",
                    part.block(
                        builder.let(
                            "element_value",
                            target_builder.unwrap_or(
                                builder,
                                cast_value(
                                    builder, xx(builder), loc(builder), element, builder.use("element_code_value")
                                ),
                                part.fail,
                            ),
                        ),
                        _append_code(
                            builder, builder.use("out"), code_value_code(builder, builder.use("element_value"))
                        ),
                        push(builder, builder.use("parts"), _js_value_expr(builder, builder.use("element_value"))),
                    ),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        _code_of(builder, builder.use("out")),
                        _js_value(
                            builder,
                            outer(builder),
                            _concatenate(builder, "[", builder.join(builder.use("parts"), ", "), "]"),
                        ),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_array"),
                    is_equal(
                        builder,
                        xx(builder),
                        element,
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_array", "element"),
                    ),
                )
            ),
        ),
        builder.string_constant("object"),
        [("element", element)],
    )
    _equality_implementations(builder, out, "type_array")
    _field_implementation(
        builder,
        out,
        "type_array",
        body(
            builder,
            _receiver_result(builder),
            # `a.at(i)`: element `i` (a place); `i` a number, dynamic or constant
            builder.if_only(
                target_builder.key_equals(builder, argument(builder, "key"), "at"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, builder.use("receiver")),
                            builder.call(
                                builder.eval_builtin("value_empty"),
                                construct(
                                    builder,
                                    "type_array_at",
                                    builder.entry("element", element),
                                    builder.entry(
                                        "receiver",
                                        code_value_of(
                                            builder,
                                            code_none(builder, loc(builder)),
                                            code_value_value(builder, builder.use("receiver")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                target_builder.key_equals(builder, argument(builder, "key"), "length"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, builder.use("receiver")),
                            _js_value(
                                builder,
                                _unit_type(builder, "type_number"),
                                _concatenate(builder, _js_value_expr(builder, builder.use("receiver")), ".length"),
                                False,
                                True,
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                target_builder.key_equals(builder, argument(builder, "key"), "push"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        _method_value(
                            builder,
                            builder.use("receiver"),
                            _form_dot(builder, builder.string("push")),
                            construct(
                                builder,
                                "type_function",
                                builder.entry("parameters", builder.list_new(eval_type(builder), element)),
                                builder.entry("return_type", _unit_type(builder, "type_number")),
                                builder.entry("throws", builder.option_none(eval_type(builder))),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                target_builder.key_equals(builder, argument(builder, "key"), "pop"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        _method_value(
                            builder,
                            builder.use("receiver"),
                            _form_dot(builder, builder.string("pop")),
                            construct(
                                builder,
                                "type_function",
                                builder.entry("parameters", builder.list_new(eval_type(builder))),
                                builder.entry("return_type", element),
                                builder.entry("throws", builder.option_none(eval_type(builder))),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                target_builder.key_equals(builder, argument(builder, "key"), "iter"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        _method_value(
                            builder,
                            builder.use("receiver"),
                            _form_wrap(builder, builder.string("(a => ({a: a, i: 0}))")),
                            _function_signature(
                                builder, [], construct(builder, "type_cursor", builder.entry("element", element))
                            ),
                        ),
                    ),
                ),
            ),
            _key_miss(
                builder,
                builder.concatenate(
                    builder.string("js: an array has no field "),
                    target_builder.key_string(builder, argument(builder, "key")),
                ),
            ),
        ),
    )


def _function_signature(builder, parameters, return_type):
    """A `type_function` signature with the parameter types `parameters`, returning `return_type`, throwing nothing."""
    return construct(
        builder,
        "type_function",
        builder.entry("parameters", builder.list_new(eval_type(builder), *parameters)),
        builder.entry("return_type", return_type),
        builder.entry("throws", builder.option_none(eval_type(builder))),
    )


def _cursor_type(builder, out):
    """`js.cursor{element}`: a cursor over a js array, `{a, i}` (the array and the count of elements stepped past),
    the iterator protocol's `step()` (advances; whether an element was reached) and `get()` (the element reached)."""
    element = inner_field(builder, "element")
    _js_type(
        builder,
        out,
        "type_cursor",
        builder.concatenate(builder.string("cursor("), type_description(builder, element), builder.string(")")),
        "aspect_cursor",
        [aspect_id(builder, "field")],
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv")))),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_cursor"),
                    is_equal(
                        builder,
                        xx(builder),
                        element,
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_cursor", "element"),
                    ),
                )
            ),
        ),
        builder.string_constant("object"),
        [("element", element)],
    )
    _field_implementation(
        builder,
        out,
        "type_cursor",
        body(
            builder,
            _receiver_result(builder),
            builder.if_only(
                target_builder.key_equals(builder, argument(builder, "key"), "step"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        _method_value(
                            builder,
                            builder.use("receiver"),
                            _form_wrap(builder, builder.string("(c => c.i < c.a.length ? (c.i++, true) : false)")),
                            _function_signature(builder, [], _bool_type(builder)),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                target_builder.key_equals(builder, argument(builder, "key"), "get"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        _method_value(
                            builder,
                            builder.use("receiver"),
                            _form_wrap(builder, builder.string("(c => c.a[c.i - 1])")),
                            _function_signature(builder, [], element),
                        ),
                    ),
                ),
            ),
            _key_miss(
                builder,
                builder.concatenate(
                    builder.string("js: a cursor has no field "),
                    target_builder.key_string(builder, argument(builder, "key")),
                ),
            ),
        ),
    )


def _sequence_instructions(builder, *code_values):
    """The statements of the code values `code_values`, in order."""
    return builder.sequence(
        builder.let("__instructions", _instructions_new(builder)),
        *[
            _append_code(builder, builder.use("__instructions"), code_value_code(builder, code_value))
            for code_value in code_values
        ],
        builder.return_(builder.use("__instructions")),
    )


def _method_type(builder, out):
    """`type_method{name, signature}`: the method `name` of a receiver, a value whose expression is the receiver's;
    calling it is `recv.name(args)` (so `this` is the receiver), and binding it binds the receiver.
    """
    _js_type(
        builder,
        out,
        "type_method",
        builder.match_of(
            inner_field(builder, "form"),
            "form",
            None,
            builder.entry(
                "dot", builder.concatenate(builder.string("method "), builder.field(builder.use("form"), "name"))
            ),
            builder.entry(
                "wrap", builder.concatenate(builder.string("conversion "), builder.field(builder.use("form"), "js"))
            ),
        ),
        "aspect_method",
        [aspect_id(builder, "function")],
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv")))),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_method"),
                    and_bool(
                        builder,
                        _form_equal(
                            builder,
                            inner_field(builder, "form"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_method", "form"),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "signature"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_method", "signature"),
                        ),
                    ),
                )
            ),
        ),
        builder.string_constant("method"),
        [("form", inner_field(builder, "form")), ("signature", inner_field(builder, "signature"))],
    )
    signature = inner_field(builder, "signature")
    _function_call_implementation(
        builder,
        out,
        "type_method",
        aspect_call(builder, xx(builder), signature, "aspect_function", "parameters"),
        aspect_call(builder, xx(builder), signature, "aspect_function", "return_type"),
        builder.match_of(
            inner_field(builder, "form"),
            "form",
            None,
            builder.entry(
                "dot",
                _concatenate(
                    builder,
                    _js_value_expr(builder, builder.use("callee")),
                    ".",
                    builder.field(builder.use("form"), "name"),
                    "(",
                    builder.join(builder.use("args"), ", "),
                    ")",
                ),
            ),
            builder.entry(
                "wrap",
                _concatenate(
                    builder,
                    builder.field(builder.use("form"), "js"),
                    "(",
                    _js_value_expr(builder, builder.use("callee")),
                    ")",
                ),
            ),
        ),
        *_callee_cast(builder, outer(builder)),
        exception_type=aspect_call(builder, xx(builder), signature, "aspect_function", "throws"),
    )


def _count(builder, list_):
    return builder.sequence(
        count_let(builder, "__count"),
        count_loop(builder, "__count", list_),
        builder.return_(builder.field(builder.use("__count"), "value")),
    )


def _object_type(builder, out):
    """`js.object{name}`: a declared js object type (nominal: its identity is its name), its members attached by
    `js.members{object, fields, methods}` (so declarations can refer to each other). `o.f` reads a field (a place),
    `o.m(args)` calls a method with `o` as `this`; a record with exactly the declared fields converts to an object
    literal."""
    fields = inner_field(builder, "fields")
    _js_type(
        builder,
        out,
        "type_object",
        inner_field(builder, "name"),
        "aspect_object",
        [aspect_id(builder, "field"), operator_id(builder, "eq"), operator_id(builder, "ne")],
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let(
                "record_aspect",
                aspect_lookup(builder, xx(builder), source_type(builder), aspect_interface(builder, "record")),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("record_aspect"), "is_some")),
                return_method(builder, bool_false(builder)),
            ),
            builder.let("source_count", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.foreach(
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("record_aspect"), "value"),
                ),
                "entry",
                builder.sequence(
                    builder.increment(builder.field(builder.use("source_count"), "value")),
                    builder.if_only(
                        builder.not_(
                            builder.field(
                                target_builder.member_find(
                                    builder,
                                    fields,
                                    _member_type(builder),
                                    lambda member: _member_key(builder, member),
                                    builder.field(builder.use("entry"), "key"),
                                ),
                                "is_some",
                            )
                        ),
                        return_method(builder, bool_false(builder)),
                    ),
                ),
            ),
            builder.return_(
                builder.equal(builder.field(builder.use("source_count"), "value"), _count(builder, fields))
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let(
                "record_aspect",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, argument(builder, "cv")),
                    aspect_interface(builder, "record"),
                ),
            ),
            builder.let(
                "record_parts",
                interface_call(
                    builder,
                    aspect_interface(builder, "record"),
                    "take_fields",
                    builder.field(builder.use("record_aspect"), "value"),
                    builder.record(
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("value", code_value_value(builder, argument(builder, "cv"))),
                    ),
                ),
            ),
            builder.let("out", _instructions_new(builder)),
            _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("parts", builder.list_new(string_type(builder))),
            # every field is converted before any failure leaves: the errors of all of them together
            *target_builder.parts_each(
                builder,
                target_builder.fail_return(builder),
                "object_convert_field",
                lambda part: builder.foreach(
                    fields,
                    "field",
                    part.block(
                        builder.let(
                            "field_value",
                            target_builder.unwrap_or(
                                builder,
                                cast_value(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    builder.field(builder.use("field"), "type"),
                                    target_builder.unwrap_or(
                                        builder,
                                        builder.call_method(
                                            builder.use("record_parts"),
                                            "get",
                                            _member_key(builder, builder.use("field")),
                                        ),
                                        part.fail,
                                    ),
                                ),
                                part.fail,
                            ),
                        ),
                        _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("field_value"))),
                        push(
                            builder,
                            builder.use("parts"),
                            _concatenate(
                                builder,
                                builder.field(builder.use("field"), "name"),
                                ": ",
                                _js_value_expr(builder, builder.use("field_value")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        _code_of(builder, builder.use("out")),
                        _js_value(
                            builder,
                            outer(builder),
                            _concatenate(builder, "{", builder.join(builder.use("parts"), ", "), "}"),
                        ),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_object"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_object", "id"),
                        inner_field(builder, "id"),
                    ),
                )
            ),
        ),
        builder.string_constant("object"),
        [("id", inner_field(builder, "id")), ("name", inner_field(builder, "name"))],
        builder.option_some(
            builder.eval_builtin("artifact_exporter"),
            builder.module_builder.as_(
                construct_with(builder, "type_object_exporter", builder.tuple()),
                builder.eval_builtin("artifact_exporter"),
            ),
        ),
    )
    _equality_implementations(builder, out, "type_object")
    _field_implementation(
        builder,
        out,
        "type_object",
        body(
            builder,
            _receiver_result(builder),
            # an indexed object's `o.at(i)`: element `i` (a place), as an array's
            builder.foreach(
                inner_field(builder, "index"),
                "index_member",
                builder.if_only(
                    target_builder.key_equals(builder, argument(builder, "key"), "at"),
                    _return_value(
                        builder,
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, builder.use("receiver")),
                                builder.call(
                                    builder.eval_builtin("value_empty"),
                                    construct(
                                        builder,
                                        "type_array_at",
                                        builder.entry("element", builder.field(builder.use("index_member"), "type")),
                                        builder.entry(
                                            "receiver",
                                            code_value_of(
                                                builder,
                                                code_none(builder, loc(builder)),
                                                code_value_value(builder, builder.use("receiver")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                fields,
                "field_member",
                builder.if_only(
                    builder.equal(_member_key(builder, builder.use("field_member")), argument(builder, "key")),
                    _return_value(
                        builder,
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, builder.use("receiver")),
                                _js_value(
                                    builder,
                                    builder.field(builder.use("field_member"), "type"),
                                    _concatenate(
                                        builder,
                                        _js_value_expr(builder, builder.use("receiver")),
                                        ".",
                                        builder.field(builder.use("field_member"), "name"),
                                    ),
                                    False,
                                    True,
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                inner_field(builder, "methods"),
                "method_member",
                builder.if_only(
                    builder.equal(_member_key(builder, builder.use("method_member")), argument(builder, "key")),
                    _return_value(
                        builder,
                        ok_code_value(
                            builder,
                            _method_value(
                                builder,
                                builder.use("receiver"),
                                _form_dot(builder, builder.field(builder.use("method_member"), "name")),
                                builder.field(builder.use("method_member"), "type"),
                            ),
                        ),
                    ),
                ),
            ),
            _key_miss(
                builder,
                builder.concatenate(
                    builder.string("js: "),
                    inner_field(builder, "name"),
                    builder.string(" has no member "),
                    target_builder.key_string(builder, argument(builder, "key")),
                ),
            ),
        ),
    )
    accessor(builder, out, "type_object", "id", target_builder.unique_type(builder))
    accessor(builder, out, "type_object", "name", string_type(builder))
    accessor(builder, out, "type_object", "fields", _members_type(builder))
    accessor(builder, out, "type_object", "methods", _members_type(builder))
    accessor(builder, out, "type_object", "index", _members_type(builder))
    accessor(builder, out, "type_object", "artifact_id", _artifact_id_option_type(builder))
    out.append(
        builder.method_implementation(
            builder.use("type_object"),
            "set_artifact_id",
            builder.module_builder.builtin("types", "artifact_id_source"),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.module_builder.set(
                    inner_field(builder, "artifact_id"),
                    builder.option_some(
                        builder.module_builder.builtin("types", "artifact_id_source"), builder.use("arg")
                    ),
                )
            ),
        )
    )
    _object_exporter(builder, out)
    for kind in ["fields", "methods", "index"]:
        out.append(
            builder.method_implementation(
                builder.use("type_object"),
                "add_" + kind,
                _member_type(builder),
                builder.option_type_none(),
                builder.module_builder.option_none_type(),
                builder.stage(push(builder, inner_field(builder, kind), builder.use("arg"))),
            )
        )


# The js dynamic tags a union tells its members by, and each one's test (`%` is the value's expression).
UNION_TESTS = {
    "number": 'typeof % === "number"',
    "bigint": 'typeof % === "bigint"',
    "boolean": 'typeof % === "boolean"',
    "string": 'typeof % === "string"',
    "function": 'typeof % === "function"',
    "null": "% === null",
    "undefined": "% === undefined",
    "object": 'typeof % === "object" && % !== null',
}


def _union_test(builder, tag, value_expression):
    """The js test that a union value (the expression `value_expression`) holds the member of dynamic tag `tag`."""
    out = None
    for tag_name, text in reversed(list(UNION_TESTS.items())):
        parts = text.split("%")
        expr = [parts[0]]
        for rest in parts[1:]:
            expr.append(value_expression)
            expr.append(rest)
        piece = _concatenate(builder, "(", *expr, ")")
        out = piece if out is None else builder.if_else(builder.equal(tag, builder.string(tag_name)), piece, out)
    return out


def _variants_equal(builder, marker, variants, deciding_first=()):
    """`is_equal` of a union type (`marker` its kind's marker): the other is of the kind, with the same variants (names
    and types) in the same order; `deciding_first`: statements deciding first (a declared union's identity)."""
    return body(
        builder,
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), marker)),
            return_method(builder, bool_false(builder)),
        ),
        *deciding_first,
        builder.let(
            "other_variants", aspect_call(builder, xx(builder), argument(builder, "other"), marker, "variants")
        ),
        builder.if_only(
            builder.not_(builder.equal(_count(builder, variants), _count(builder, builder.use("other_variants")))),
            return_method(builder, bool_false(builder)),
        ),
        builder.let("index", builder.record(builder.entry("value", builder.int_of(0)))),
        builder.foreach(
            variants,
            "variant",
            builder.sequence(
                builder.let(
                    "other_variant",
                    builder.call_method(
                        builder.use("other_variants"), "get", builder.field(builder.use("index"), "value")
                    ),
                ),
                builder.if_only(
                    or_bool(
                        builder,
                        builder.not_(
                            builder.equal(
                                builder.field(builder.use("variant"), "key"),
                                builder.field(builder.use("other_variant"), "key"),
                            )
                        ),
                        builder.not_(
                            is_equal(
                                builder,
                                xx(builder),
                                builder.field(builder.use("variant"), "type"),
                                builder.field(builder.use("other_variant"), "type"),
                            )
                        ),
                    ),
                    return_method(builder, bool_false(builder)),
                ),
                builder.increment(builder.field(builder.use("index"), "value")),
            ),
        ),
        builder.return_(builder.not_(bool_false(builder))),
    )


def _union_aspect(builder, out, object_name, variants, test, extract):
    """`eval.aspect_union` of the union type `object_name` over its `variants` (`{key, type}`): `test(variant, index,
    base)` is the js test that the value (the expression `base`) holds the variant `variant` (at index `index`),
    `extract(variant, base)` the expression reading its value.
    """
    picked = [
        builder.let("base", _convert_to(builder, outer(builder), argument(builder, "base"))),
        builder.let("variant", builder.call_method(variants, "get", argument(builder, "variant_index"))),
    ]
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.eval_builtin("aspect_union"),
            builder.entry(
                "variants",
                builder.sequence(
                    builder.let(
                        "__variants",
                        builder.list_new(builder.module_builder.builtin("types", "aspect_union_variant")),
                    ),
                    builder.foreach(
                        variants,
                        "__variant",
                        push(
                            builder,
                            builder.use("__variants"),
                            builder.call(
                                builder.eval_builtin("aspect_union_variant"),
                                builder.record(
                                    builder.entry("key", builder.field(builder.use("__variant"), "key")),
                                    builder.entry("type", builder.field(builder.use("__variant"), "type")),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(builder.use("__variants")),
                ),
            ),
            builder.entry(
                "test",
                body(
                    builder,
                    *picked,
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, builder.use("base")),
                                _js_value(
                                    builder,
                                    _bool_type(builder),
                                    test(
                                        builder.use("variant"),
                                        argument(builder, "variant_index"),
                                        _js_value_expr(builder, builder.use("base")),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry(
                "extract",
                body(
                    builder,
                    *picked,
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, builder.use("base")),
                                _js_value(
                                    builder,
                                    builder.field(builder.use("variant"), "type"),
                                    extract(builder.use("variant"), _js_value_expr(builder, builder.use("base"))),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _tagged_type(builder, out):
    """`js.tagged{k: T, ...}`: a tagged union, a js object `{tag, value}`: `tag` the variant's index in canonical
    key order (a number: synthesized, like a field's name), `value` its payload (a variant without one takes
    `undefined`). Its variants are keyed by any constkeys. Its values are made by its constructors
    (`js.variant{type, key}`); it converts only from itself; `match` compares the tag and reads `value`.
    `js.tagged_declare{name}` declares a named tagged union without variants (nominal: its identity is the
    declaration), `js.tagged_implementation{type, variants: {k: T, ...}}` gives it its variants once, so a union may
    contain itself (through an array, an option, a record or another union); its constructors are made after.
    """
    variants = inner_field(builder, "variants")
    named = inner_field(builder, "named")
    _js_type(
        builder,
        out,
        "type_tagged",
        builder.sequence(
            builder.if_only(builder.field(named, "is_some"), builder.return_(builder.field(named, "value"))),
            builder.let("__descriptions", builder.list_new(string_type(builder))),
            builder.foreach(
                variants,
                "__variant",
                push(
                    builder,
                    builder.use("__descriptions"),
                    builder.concatenate(
                        target_builder.key_string(builder, builder.field(builder.use("__variant"), "key")),
                        builder.string(": "),
                        type_description(builder, builder.field(builder.use("__variant"), "type")),
                    ),
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string("tagged{"), builder.join(builder.use("__descriptions"), ", "), builder.string("}")
                )
            ),
        ),
        "aspect_tagged",
        [builder.eval_builtin("aspect_union_id")],
        can_cast_from_self(builder),
        cast_from_self(builder),
        _variants_equal(
            builder,
            "aspect_tagged",
            variants,
            [
                builder.if_only(
                    or_bool(
                        builder,
                        builder.field(named, "is_some"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_tagged", "nominal"),
                    ),
                    return_method(
                        builder,
                        builder.equal(
                            inner_field(builder, "id"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_tagged", "id"),
                        ),
                    ),
                )
            ],
        ),
        builder.string_constant("object"),
        [("variants", variants), ("id", inner_field(builder, "id")), ("nominal", builder.field(named, "is_some"))],
    )
    accessor(builder, out, "type_tagged", "variants", _variants_type(builder))
    out.append(
        builder.method_implementation(
            builder.use("type_tagged"),
            "set_variants",
            _variants_type(builder),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        inner_field(builder, "implemented"),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("js: tagged union "),
                                builder.field(named, "value"),
                                builder.string(" is implemented twice"),
                            )
                        ),
                    ),
                    builder.module_builder.set(inner_field(builder, "variants"), builder.use("arg")),
                    builder.module_builder.set(
                        inner_field(builder, "implemented"),
                        builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                    ),
                ),
            ),
        )
    )
    _union_aspect(
        builder,
        out,
        "type_tagged",
        variants,
        lambda variant, index, base: _concatenate(builder, "(", base, ".tag === ", to_string(builder, index), ")"),
        lambda variant, base: _concatenate(builder, base, ".value"),
    )


def _tagged_new(builder, named, implemented, variants):
    """A tagged union type object (`type_tagged`): `named` its declared name (none: a structural union), `implemented`
    whether it has its variants."""
    return construct(
        builder,
        "type_tagged",
        builder.entry("id", target_builder.fresh_unique(builder)),
        builder.entry("named", named),
        builder.entry("implemented", implemented),
        builder.entry("variants", variants),
    )


def _variant_type(builder, out):
    """`type_variant{type, key, index, payload}`: the constructor of the variant `key` (at `index` in the union's
    variants; its payload type `payload`) of the tagged union `type`, a callable type whose value is empty
    (`js.variant` yields its lowering wrapper): a call converts its argument to the payload and is the object literal
    `({tag: index, value: v})` (parenthesized: it may start a statement).
    """
    marker = "aspect_variant"
    _empty_callable(
        builder,
        out,
        "type_variant",
        marker,
        builder.concatenate(
            builder.string("js variant "),
            target_builder.key_string(builder, inner_field(builder, "key")),
            builder.string(" of "),
            type_description(builder, inner_field(builder, "type")),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), marker),
                    and_bool(
                        builder,
                        builder.equal(
                            inner_field(builder, "key"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "key"),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "type"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "type"),
                        ),
                    ),
                )
            ),
        ),
        [("type", inner_field(builder, "type")), ("key", inner_field(builder, "key"))],
        body(
            builder,
            builder.let(
                "payload", _convert_to(builder, inner_field(builder, "payload"), argument(builder, "argument"))
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_value_code(builder, builder.use("payload")),
                        _js_value(
                            builder,
                            inner_field(builder, "type"),
                            _concatenate(
                                builder,
                                "({tag: ",
                                to_string(builder, inner_field(builder, "index")),
                                ", value: ",
                                _js_value_expr(builder, builder.use("payload")),
                                "})",
                            ),
                        ),
                    ),
                )
            ),
        ),
    )


def _empty_callable(builder, out, object_name, marker, description, is_equal_, fields, call):
    """`_empty_callable_type` with `call` as its `function` aspect's call body."""
    _empty_callable_type(builder, out, object_name, marker, description, is_equal_, fields)
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "function"),
            builder.entry("call", call),
            builder.entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _empty_callable_type(builder, out, object_name, marker, description, is_equal_, fields):
    """A callable type `object_name` whose value is empty (a const function yields its lowering wrapper): identified by
    `marker` (implemented with `fields`, pairs of a marker method and its value); its `function` aspect is the
    caller's."""
    self_type(
        builder,
        out,
        object_name,
        description,
        builder.aspect_dispatch(
            lower_use(builder, marker + "_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
        ),
        target_builder.no_cast_from(builder),
        target_builder.cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        is_equal_,
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, marker),
            *[builder.entry(method, value) for method, value in fields],
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_bind(),
            builder.entry("bind", target_builder.bind_empty(builder, "js_empty_binding")),
        )
    )


def _function_call_implementation(
    builder,
    out,
    object_name,
    parameters,
    return_type,
    call_text,
    callee,
    callee_bind=(),
    exception_type=None,
    receiver=False,
):
    """The `function` aspect of a callable js type `object_name` (`target_builder.fn_call_impl`: the arguments converted
    to `parameters`, a borrow passed held for the call and released, the arguments' loans ended): `call_text` is the
    call expression over the converted argument expressions `args` (a list of str), a statement when `return_type` is
    `void`, else into a fresh `var`, the value of type `return_type`. `callee` are the statements binding what
    `call_text` reads (their errors gathered with the arguments'), `callee_bind` those run once every error was
    gathered; `receiver`: a method reference, whose argument is always the tuple of the receiver and the arguments."""

    def call_valued():
        return [
            builder.let("call_result", _fresh(builder, _current_module(builder))),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder,
                    _concatenate(builder, "var ", builder.use("call_result"), " = ", call_text, ";"),
                    loc(builder),
                ),
            ),
        ], _js_value(builder, return_type, builder.use("call_result"), True)

    target_builder.function_call_implementation(
        builder,
        out,
        object_name,
        parameters,
        return_type,
        callee,
        False,
        instructions_new=lambda: _instructions_new(builder),
        append_code=lambda out, code: _append_code(builder, out, code),
        code_of=lambda instructions: _code_of(builder, instructions),
        current_module=lambda: _current_module(builder),
        operand_value_type=string_type(builder),
        operand_value_of=lambda code_value: _js_value_expr(builder, code_value),
        operand=lambda xx_, loc_, module_, type_, code_value: target_builder.must_ok(
            builder, cast_value(builder, xx_, loc_, type_, code_value)
        ),
        variadic=None,
        is_void=lambda type_: has_aspect(builder, xx(builder), type_, "aspect_void"),
        call_void=lambda: [
            push(
                builder, builder.use("out"), _instruction(builder, _concatenate(builder, call_text, ";"), loc(builder))
            )
        ],
        call_valued=call_valued,
        exception_type=exception_type,
        callee_bind=callee_bind,
        receiver=receiver,
    )


def _callee_cast(builder, type_):
    """`_function_call_implementation`'s `callee` and `callee_bind`: the called value converted to `type_` and bound to
    `callee` (its code appended), its errors gathered with the arguments'."""
    return (
        [
            target_builder.part_option(
                builder,
                "__argument_errors",
                "callee",
                code_value_type(builder),
                lambda fail: [
                    builder.let(
                        "callee",
                        target_builder.unwrap_or(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), type_, argument(builder, "function")),
                            fail,
                        ),
                    ),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("callee"))),
                ],
            )
        ],
        [target_builder.part_value(builder, "callee")],
    )


def _mref_type(builder, out):
    """`type_method_reference{object, name, signature}`: a reference to the method `name` (its function type
    `signature`) of the js object type `object` (`js.method_reference{object, name}`; an interface's method, `S.m`),
    called with the receiver first (`S.m((x, a, ...))`, the flat method-reference shape): the receiver converts to
    `object` (an implementation of it converts), the rest to the method's parameters, and the call is `x.m(a, ...)`."""
    signature = inner_field(builder, "signature")
    marker = "aspect_method_reference"
    _empty_callable_type(
        builder,
        out,
        "type_method_reference",
        marker,
        builder.concatenate(
            builder.string("js method reference "),
            type_description(builder, inner_field(builder, "object")),
            builder.string("."),
            inner_field(builder, "name"),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), marker),
                    and_bool(
                        builder,
                        builder.equal(
                            inner_field(builder, "name"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "name"),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "object"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "object"),
                        ),
                    ),
                )
            ),
        ),
        [("object", inner_field(builder, "object")), ("name", inner_field(builder, "name"))],
    )
    # the receiver converts to `object`, the rest to the method's parameters: one parameter list, the receiver first
    _function_call_implementation(
        builder,
        out,
        "type_method_reference",
        builder.use("__parameters"),
        aspect_call(builder, xx(builder), signature, "aspect_function", "return_type"),
        _concatenate(
            builder,
            builder.call_method(builder.use("args"), "get", builder.int_of(0)),
            ".",
            inner_field(builder, "name"),
            "(",
            builder.sequence(
                builder.let("__rest", builder.list_new(string_type(builder))),
                _cell(builder, "__rest_index", builder.int_of(0)),
                builder.foreach(
                    builder.use("args"),
                    "__argument",
                    builder.sequence(
                        builder.if_only(
                            builder.not_(builder.equal(_cell_value(builder, "__rest_index"), builder.int_of(0))),
                            push(builder, builder.use("__rest"), builder.use("__argument")),
                        ),
                        builder.increment(_cell_value(builder, "__rest_index")),
                    ),
                ),
                builder.return_(builder.join(builder.use("__rest"), ", ")),
            ),
            ")",
        ),
        [
            builder.let("__parameters", builder.list_new(eval_type(builder), inner_field(builder, "object"))),
            builder.foreach(
                aspect_call(builder, xx(builder), signature, "aspect_function", "parameters"),
                "__parameter",
                push(builder, builder.use("__parameters"), builder.use("__parameter")),
            ),
        ],
        receiver=True,
    )


def _implementation_signature(builder, inner, method_signature):
    """The function type implementing the method of type `method_signature` for an implementation over `inner`: the
    inner value, then the method's parameters, to the method's result (and exception)."""
    return builder.sequence(
        builder.let("__parameters", builder.list_new(eval_type(builder), inner)),
        builder.foreach(
            aspect_call(builder, xx(builder), method_signature, "aspect_function", "parameters"),
            "__parameter",
            push(builder, builder.use("__parameters"), builder.use("__parameter")),
        ),
        builder.return_(
            builder.module_builder.as_(
                construct(
                    builder,
                    "type_function",
                    builder.entry("parameters", builder.use("__parameters")),
                    builder.entry(
                        "return_type",
                        aspect_call(builder, xx(builder), method_signature, "aspect_function", "return_type"),
                    ),
                    builder.entry(
                        "throws", aspect_call(builder, xx(builder), method_signature, "aspect_function", "throws")
                    ),
                ),
                eval_type(builder),
            )
        ),
    )


def _implementation_type(builder, out):
    """`js.implementation{name, object, inner, methods}`: an implementation of the js object type `object` (an
    interface: its declared methods) over a value of type `inner`, `methods` a `{parameters, body}` per method of
    `object`: the names of its arguments and its staged body, where `inner` and the arguments are bound. Each method is
    a function dependency over the inner value then the arguments (`<name>_<method>`, defined in a module on first use).
    A value is the object literal `({inner$: v, m(a0, ...) { return f(this.inner$, a0, ...); }, ...})` (so `x.m(...)`
    dispatches through the object), made by its constructor (`js.implementation_new{type}`, `A.new(v)`); it converts to
    `object` as is. Nominal: identified by its own id."""
    _js_type(
        builder,
        out,
        "type_implementation",
        inner_field(builder, "name"),
        "aspect_implementation",
        [],
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_implementation"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_implementation", "id"),
                        inner_field(builder, "id"),
                    ),
                )
            ),
        ),
        builder.string_constant("object"),
        [
            ("id", inner_field(builder, "id")),
            ("object", inner_field(builder, "object")),
            ("inner", inner_field(builder, "inner")),
            ("methods", inner_field(builder, "methods")),
        ],
        cast_to=(
            body(
                builder,
                builder.return_(
                    is_equal(builder, xx(builder), inner_field(builder, "object"), argument(builder, "dest_type"))
                ),
            ),
            body(
                builder,
                builder.let("value", _convert_to(builder, outer(builder), argument(builder, "cv"))),
                builder.return_(
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, builder.use("value")),
                            _js_value(
                                builder, inner_field(builder, "object"), _js_value_expr(builder, builder.use("value"))
                            ),
                        ),
                    )
                ),
            ),
        ),
    )


def _implementation_new_type(builder, out):
    """`type_implementation_new{type}`: the constructor of the implementation `type` (`js.implementation_new{type}`), a
    callable type whose value is empty: a call converts its argument to the inner type and is the implementation's
    object literal, each method delegating to its function (defined in the module on first use)."""
    implementation = inner_field(builder, "type")

    def implementation_accessor(name):
        return aspect_call(builder, xx(builder), implementation, "aspect_implementation", name)

    _empty_callable(
        builder,
        out,
        "type_implementation_new",
        "aspect_implementation_new",
        builder.concatenate(builder.string("js constructor of "), type_description(builder, implementation)),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_implementation_new"),
                    is_equal(
                        builder,
                        xx(builder),
                        implementation,
                        aspect_call(
                            builder, xx(builder), argument(builder, "other"), "aspect_implementation_new", "type"
                        ),
                    ),
                )
            ),
        ),
        [("type", implementation)],
        body(
            builder,
            builder.let(
                "inner_value", _convert_to(builder, implementation_accessor("inner"), argument(builder, "argument"))
            ),
            builder.let("out", _instructions_new(builder)),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("inner_value"))),
            builder.let(
                "parts",
                builder.list_new(
                    string_type(builder),
                    _concatenate(builder, "inner$: ", _js_value_expr(builder, builder.use("inner_value"))),
                ),
            ),
            builder.let(
                "object_methods",
                builder.call_method(
                    reinterpret(builder, implementation_accessor("object"), "type_object"), "methods", builder.tuple()
                ),
            ),
            builder.foreach(
                implementation_accessor("methods"),
                "implementation_method",
                builder.sequence(
                    builder.let(
                        "method_signature",
                        builder.field(
                            _member_in(
                                builder,
                                builder.use("object_methods"),
                                _member_key(builder, builder.use("implementation_method")),
                            ),
                            "type",
                        ),
                    ),
                    builder.let(
                        "method_function",
                        _convert_to(
                            builder,
                            _implementation_signature(
                                builder, implementation_accessor("inner"), builder.use("method_signature")
                            ),
                            code_value_of(
                                builder,
                                code_none(builder, loc(builder)),
                                builder.call(
                                    builder.eval_builtin("value_empty"),
                                    builder.field(builder.use("implementation_method"), "type"),
                                ),
                            ),
                        ),
                    ),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("method_function"))),
                    builder.let("parameter_names", builder.list_new(string_type(builder))),
                    builder.foreach(
                        aspect_call(
                            builder, xx(builder), builder.use("method_signature"), "aspect_function", "parameters"
                        ),
                        "__parameter",
                        push(
                            builder,
                            builder.use("parameter_names"),
                            _concatenate(
                                builder, "a", to_string(builder, _count(builder, builder.use("parameter_names")))
                            ),
                        ),
                    ),
                    builder.let(
                        "function_arguments", builder.list_new(string_type(builder), builder.string("this.inner$"))
                    ),
                    builder.foreach(
                        builder.use("parameter_names"),
                        "__name",
                        push(builder, builder.use("function_arguments"), builder.use("__name")),
                    ),
                    builder.let(
                        "function_call",
                        _concatenate(
                            builder,
                            _js_value_expr(builder, builder.use("method_function")),
                            "(",
                            builder.join(builder.use("function_arguments"), ", "),
                            ")",
                        ),
                    ),
                    push(
                        builder,
                        builder.use("parts"),
                        _concatenate(
                            builder,
                            builder.field(builder.use("implementation_method"), "name"),
                            "(",
                            builder.join(builder.use("parameter_names"), ", "),
                            ") { ",
                            builder.if_else(
                                has_aspect(
                                    builder,
                                    xx(builder),
                                    aspect_call(
                                        builder,
                                        xx(builder),
                                        builder.use("method_signature"),
                                        "aspect_function",
                                        "return_type",
                                    ),
                                    "aspect_void",
                                ),
                                builder.string_constant(""),
                                builder.string_constant("return "),
                            ),
                            builder.use("function_call"),
                            "; }",
                        ),
                    ),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        _code_of(builder, builder.use("out")),
                        _js_value(
                            builder,
                            implementation,
                            _concatenate(builder, "({", builder.join(builder.use("parts"), ", "), "})"),
                        ),
                    ),
                )
            ),
        ),
    )


def _union_type(builder, out):
    """`js.union{k: T, ...}`: an untagged js union, its members told apart by their dynamic tags (one member per
    tag). A member's value converts to it as is (a value converts when exactly one member takes it); `match` tests
    the tag (`typeof`, `=== null`, ...) and reads the member."""
    variants = inner_field(builder, "variants")
    _js_type(
        builder,
        out,
        "type_union",
        builder.sequence(
            builder.let("__descriptions", builder.list_new(string_type(builder))),
            builder.foreach(
                variants,
                "__variant",
                push(
                    builder,
                    builder.use("__descriptions"),
                    type_description(builder, builder.field(builder.use("__variant"), "type")),
                ),
            ),
            builder.return_(builder.join(builder.use("__descriptions"), " | ")),
        ),
        "aspect_union",
        [builder.eval_builtin("aspect_union_id"), operator_id(builder, "eq"), operator_id(builder, "ne")],
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let("count", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.foreach(
                variants,
                "variant",
                builder.if_only(
                    type_can_cast_from(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.field(builder.use("variant"), "type"),
                        source_type(builder),
                    ),
                    builder.increment(builder.field(builder.use("count"), "value")),
                ),
            ),
            builder.return_(builder.equal(builder.field(builder.use("count"), "value"), builder.int_of(1))),
        ),
        body(
            builder,
            builder.let("value_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("value_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.foreach(
                variants,
                "variant",
                builder.if_only(
                    type_can_cast_from(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.field(builder.use("variant"), "type"),
                        builder.use("value_type"),
                    ),
                    builder.sequence(
                        builder.let(
                            "member_value",
                            _convert_to(
                                builder, builder.field(builder.use("variant"), "type"), argument(builder, "cv")
                            ),
                        ),
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                code_value_of(
                                    builder,
                                    code_value_code(builder, builder.use("member_value")),
                                    _js_value(
                                        builder, outer(builder), _js_value_expr(builder, builder.use("member_value"))
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(error_code_value(builder, loc(builder), "js: no member of the union takes this value")),
        ),
        _variants_equal(builder, "aspect_union", variants),
        builder.string_constant("union"),
        [("variants", variants)],
    )
    _equality_implementations(builder, out, "type_union")

    _union_aspect(
        builder,
        out,
        "type_union",
        variants,
        lambda variant, index, base: _union_test(
            builder, _tag(builder, xx(builder), builder.field(variant, "type")), base
        ),
        lambda variant, base: base,
    )


def _match_hook(builder):
    """`match`: the base's code once, then `_arms_layout` over the cases' tags (each test a `bool`); the else arm is
    the fallback or, without one, the last case (the match is exhaustive, so it needs no test).
    """
    fallback = argument(builder, "fallback")
    return _arms_layout(
        builder,
        builder.if_only(
            builder.not_(code_value_has_value(builder, argument(builder, "base"))),
            return_method(builder, error_code_value(builder, loc(builder), "js: match: the value has no value")),
        ),
        _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "base"))),
        builder.let(
            "arms",
            builder.list_new(
                builder.record(
                    builder.entry("condition", code_value_type(builder)),
                    builder.entry("body", code_value_type(builder)),
                )
            ),
        ),
        count_let(builder, "case_count"),
        count_loop(builder, "case_count", argument(builder, "cases")),
        builder.let("else_bodies", builder.map_new(string_type(builder), code_value_type(builder))),
        builder.let("case_index", builder.record(builder.entry("value", builder.int_of(0)))),
        builder.foreach(
            argument(builder, "cases"),
            "match_case",
            builder.sequence(
                builder.increment(builder.field(builder.use("case_index"), "value")),
                builder.if_else(
                    and_bool(
                        builder,
                        builder.not_(builder.field(fallback, "is_some")),
                        builder.equal(
                            builder.field(builder.use("case_index"), "value"),
                            builder.field(builder.use("case_count"), "value"),
                        ),
                    ),
                    builder.call_method(
                        builder.use("else_bodies"),
                        "put",
                        builder.tuple(builder.string("else"), builder.field(builder.use("match_case"), "body")),
                    ),
                    push(
                        builder,
                        builder.use("arms"),
                        builder.record(
                            builder.entry("condition", builder.field(builder.use("match_case"), "test")),
                            builder.entry("body", builder.field(builder.use("match_case"), "body")),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "else_arm",
            builder.if_else(
                builder.field(fallback, "is_some"),
                fallback,
                builder.option_some(
                    code_value_type(builder),
                    builder.call_method(builder.use("else_bodies"), "get", builder.string("else")),
                ),
            ),
        ),
        cast_conditions=True,
    )


def _exit_var(builder, key):
    """The variable carrying a block's result into its landing `key`: named after the landing's label."""
    return builder.concatenate(_label(builder, key), builder.string("v"))


def _label(builder, key, module_=None):
    """The label of a block's jump key (minted on first use) in `module_` (by default the target's module)."""
    return builder.call_method(inner_field(builder, "module") if module_ is None else module_, "label_of", key)


def _exception_transfer(builder, out, next_landing, value, module_=None):
    """Appends to `out` the transfer of the exception `value` (an expression): to the landing `next_landing` (its
    exception variable `<label>x`, then `break`), or, with none, out of the function (`throw`)."""
    return builder.if_else(
        builder.field(next_landing, "is_some"),
        builder.sequence(
            builder.let("__next_label", _label(builder, builder.field(next_landing, "value"), module_)),
            push(
                builder,
                out,
                _instruction(
                    builder,
                    _concatenate(builder, "var ", builder.use("__next_label"), "x = ", value, ";"),
                    loc(builder),
                ),
            ),
            push(
                builder,
                out,
                _instruction(builder, _concatenate(builder, "break ", builder.use("__next_label"), ";"), loc(builder)),
            ),
        ),
        push(builder, out, _instruction(builder, _concatenate(builder, "throw ", value, ";"), loc(builder))),
    )


def _exception_hooks(builder):
    """The target's exception hooks. Every transfer the core makes is forward, to a landing later in the same or an
    enclosing region, so each is a `break` to the landing's labeled block (`host_resolve`), carrying the exception in
    the landing's variable `<label>x`. A guarded region is a js `try` whose `catch` makes that transfer (rethrowing a
    panic, `Panic$`: panics are not exceptions)."""
    option_code_type = builder.call(builder.module_builder.types_option(), code_type(builder))
    return [
        builder.entry(
            "jump",
            builder.eresult_ok(
                code_type(builder),
                _code_of(
                    builder,
                    builder.list_new(
                        lowered_object_type(builder, "js_instruction"),
                        _instruction(
                            builder,
                            _concatenate(builder, "break ", _label(builder, argument(builder, "dest")), ";"),
                            loc(builder),
                        ),
                    ),
                ),
            ),
        ),
        builder.entry(
            "guarded",
            body(
                builder,
                builder.let("inner_instructions", host_call(builder, "host_instructions", argument(builder, "inner"))),
                count_let(builder, "instruction_count"),
                count_loop(builder, "instruction_count", builder.use("inner_instructions")),
                builder.if_only(
                    builder.equal(builder.field(builder.use("instruction_count"), "value"), number(builder, 0)),
                    return_method(builder, builder.eresult_ok(code_type(builder), argument(builder, "inner"))),
                ),
                builder.let("destination_label", _label(builder, argument(builder, "dest"))),
                builder.let("caught_exception", _fresh(builder, inner_field(builder, "module"))),
                builder.let("out", _instructions_new(builder)),
                push(builder, builder.use("out"), _instruction(builder, builder.string("try {"), loc(builder))),
                _push_indented(builder, builder.use("inner_instructions"), builder.string_constant(""), "  "),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(
                        builder,
                        _concatenate(builder, "} catch (", builder.use("caught_exception"), ") {"),
                        loc(builder),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(
                        builder,
                        _concatenate(
                            builder,
                            "  if (",
                            builder.use("caught_exception"),
                            " instanceof Panic$) throw ",
                            builder.use("caught_exception"),
                            ";",
                        ),
                        loc(builder),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(
                        builder,
                        _concatenate(
                            builder,
                            "  var ",
                            builder.use("destination_label"),
                            "x = ",
                            builder.use("caught_exception"),
                            ";",
                        ),
                        loc(builder),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(
                        builder, _concatenate(builder, "  break ", builder.use("destination_label"), ";"), loc(builder)
                    ),
                ),
                push(builder, builder.use("out"), _instruction(builder, builder.string("}"), loc(builder))),
                builder.return_(builder.eresult_ok(code_type(builder), _code_of(builder, builder.use("out")))),
            ),
        ),
        # The landing of a call's exception: the callee's exception, converted to the caller's, moves on.
        builder.entry(
            "cast_exception",
            body(
                builder,
                builder.let("landing_label", _label(builder, argument(builder, "key"))),
                builder.let("out", _instructions_new(builder)),
                push(
                    builder, builder.use("out"), _label_instruction(builder, builder.use("landing_label"), loc(builder))
                ),
                builder.let(
                    "exception_value",
                    builder.match_eresult(
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            argument(builder, "caller_exc"),
                            code_value_of(
                                builder,
                                code_none(builder, loc(builder)),
                                _js_value(
                                    builder,
                                    argument(builder, "callee_exc"),
                                    _concatenate(builder, builder.use("landing_label"), "x"),
                                ),
                            ),
                        ),
                        "__result",
                        builder.use("__result"),
                        return_method(builder, builder.eresult_errors(option_code_type, builder.use("__result"))),
                    ),
                ),
                # A conversion without code only changes the static type (the js value is the same): no block, so
                # the core guards the call straight to `next`, or not at all when there is no `next`.
                builder.if_only(
                    builder.not_(is_target_code(builder, code_value_code(builder, builder.use("exception_value")))),
                    return_method(
                        builder, builder.eresult_ok(option_code_type, builder.option_none(code_type(builder)))
                    ),
                ),
                _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("exception_value"))),
                _exception_transfer(
                    builder,
                    builder.use("out"),
                    argument(builder, "next"),
                    _js_value_expr(builder, builder.use("exception_value")),
                ),
                builder.return_(
                    builder.eresult_ok(
                        option_code_type, builder.option_some(code_type(builder), _code_of(builder, builder.use("out")))
                    )
                ),
            ),
        ),
        # An unwinding cleanup: its landing, the drops, then on to the parent landing (or out of the function).
        builder.entry(
            "exc_cleanup",
            body(
                builder,
                builder.let("landing_label", _label(builder, argument(builder, "key"))),
                builder.let("out", _instructions_new(builder)),
                push(
                    builder, builder.use("out"), _label_instruction(builder, builder.use("landing_label"), loc(builder))
                ),
                _append_code(builder, builder.use("out"), argument(builder, "cleanup")),
                _exception_transfer(
                    builder,
                    builder.use("out"),
                    argument(builder, "parent"),
                    _concatenate(builder, builder.use("landing_label"), "x"),
                ),
                builder.return_(builder.eresult_ok(code_type(builder), _code_of(builder, builder.use("out")))),
            ),
        ),
        # A cleanup on a block exit's way out (a `finally`): a carried value moves on to the next landing's variable.
        builder.entry(
            "exit_trampoline",
            body(
                builder,
                builder.let("out", _instructions_new(builder)),
                push(
                    builder,
                    builder.use("out"),
                    _label_instruction(builder, _label(builder, argument(builder, "key")), loc(builder)),
                ),
                _append_code(builder, builder.use("out"), argument(builder, "cleanup")),
                builder.if_only(
                    builder.field(argument(builder, "argument"), "is_some"),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            builder.concatenate(
                                builder.string("var "),
                                _exit_var(builder, argument(builder, "next")),
                                builder.string(" = "),
                                _exit_var(builder, argument(builder, "key")),
                                builder.string(";"),
                            ),
                            loc(builder),
                        ),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(
                        builder,
                        _concatenate(builder, "break ", _label(builder, argument(builder, "next")), ";"),
                        loc(builder),
                    ),
                ),
                builder.return_(builder.eresult_ok(code_type(builder), _code_of(builder, builder.use("out")))),
            ),
        ),
        # a fresh variable: the binding is its own slot (the catch's `try_catch_finally` assigns the exception to it)
        builder.entry(
            "initial_bind",
            body(
                builder,
                builder.let(
                    "fresh_binding",
                    construct(
                        builder,
                        "js_binding",
                        builder.entry("name", _fresh(builder, inner_field(builder, "module"))),
                        builder.entry("type", argument(builder, "type")),
                    ),
                ),
                builder.return_(
                    builder.eresult_ok(
                        builder.module_builder.types_initial_bind_result(),
                        builder.call(
                            builder.module_builder.eval_initial_bind_result(),
                            builder.record(
                                builder.entry("binding", builder.use("fresh_binding")),
                                builder.entry("slot", builder.use("fresh_binding")),
                            ),
                        ),
                    )
                ),
            ),
        ),
        builder.entry("try_catch_finally", _try_hook(builder)),
    ]


def _try_hook(builder):
    """`try`: the body, then the catch (the landing of the try's exceptions: its payload binding takes the landing's
    exception) and the join both arms fall to, then the finally code of the normal path. A valued try's result is a
    variable assigned in each arm, typed by the first valued one (`_arm_statements`)."""
    catch_ = argument(builder, "catch")
    return body(
        builder,
        builder.let("module", inner_field(builder, "module")),
        builder.let("join", builder.call_method(builder.use("module"), "label_fresh", builder.tuple())),
        target_builder.arms_state(builder, builder.entry("result", _fresh(builder, builder.use("module")))),
        builder.let("arm_out", _instructions_new(builder)),
        builder.let("try_body", argument(builder, "body")),
        # the body and the catch run before any failure leaves: their errors leave together
        target_builder.gather_let(builder, "__try_collector"),
        builder.module_builder.labeled(
            "__try_body_label",
            _arm_statements(
                builder,
                "try_body",
                target_builder.fail_collect(
                    builder, "__try_collector", builder.module_builder.return_label("__try_body_label")
                ),
            ),
        ),
        builder.if_only(
            builder.not_(code_value_ended(builder, argument(builder, "body"))),
            push(
                builder,
                builder.use("arm_out"),
                _instruction(builder, _concatenate(builder, "break ", builder.use("join"), ";"), loc(builder)),
            ),
        ),
        builder.if_only(
            builder.field(catch_, "is_some"),
            builder.module_builder.labeled(
                "__try_catch_label",
                builder.sequence(
                    builder.let("catch_value", builder.field(catch_, "value")),
                    builder.let(
                        "handler_label", _label(builder, builder.field(argument(builder, "catch_handler"), "value"))
                    ),
                    push(
                        builder,
                        builder.use("arm_out"),
                        _label_instruction(builder, builder.use("handler_label"), loc(builder)),
                    ),
                    push(
                        builder,
                        builder.use("arm_out"),
                        _instruction(
                            builder,
                            _concatenate(
                                builder,
                                "var ",
                                builder.call_method(
                                    reinterpret(
                                        builder, builder.field(builder.use("catch_value"), "slot"), "js_binding"
                                    ),
                                    "name",
                                    builder.tuple(),
                                ),
                                " = ",
                                builder.use("handler_label"),
                                "x;",
                            ),
                            loc(builder),
                        ),
                    ),
                    builder.let("catch_body", builder.field(builder.use("catch_value"), "body")),
                    _arm_statements(
                        builder,
                        "catch_body",
                        target_builder.fail_collect(
                            builder, "__try_collector", builder.module_builder.return_label("__try_catch_label")
                        ),
                    ),
                    builder.if_only(
                        builder.not_(code_value_ended(builder, builder.use("catch_body"))),
                        push(
                            builder,
                            builder.use("arm_out"),
                            _instruction(
                                builder, _concatenate(builder, "break ", builder.use("join"), ";"), loc(builder)
                            ),
                        ),
                    ),
                ),
            ),
        ),
        target_builder.fail_gathered(builder, "__try_collector", target_builder.fail_return(builder)),
        push(builder, builder.use("arm_out"), _label_instruction(builder, builder.use("join"), loc(builder))),
        builder.if_only(
            builder.field(argument(builder, "finally_normal"), "is_some"),
            _append_code(builder, builder.use("arm_out"), builder.field(argument(builder, "finally_normal"), "value")),
        ),
        *target_builder.arms_finish(builder, _code_of(builder, builder.use("arm_out")), "try"),
        builder.let("all", _instructions_new(builder)),
        push(
            builder,
            builder.use("all"),
            _instruction(
                builder,
                _concatenate(builder, "var ", builder.field(builder.use("arms_state"), "result"), ";"),
                loc(builder),
            ),
        ),
        builder.foreach(
            builder.use("arm_out"), "instruction", push(builder, builder.use("all"), builder.use("instruction"))
        ),
        builder.return_(
            ok_code_value(
                builder,
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("all")),
                    _js_value(
                        builder,
                        builder.field(builder.use("arms_state"), "type", "value"),
                        builder.field(builder.use("arms_state"), "result"),
                    ),
                ),
            )
        ),
    )


def _raise_types(builder, out):
    """`throw` and `panic`: callable types whose value is `()` cast to them. `throw(v)` raises `v`, converted to the
    enclosing function's exception type, along the core's exception destination (`eval.exc_dest`: the unwinding
    cleanups, then the catch or out of the function), as the dynamic target's `throw` does. `panic(message)` throws a
    `Panic$` error that no catch takes."""
    for object_name, marker, description in [
        ("js_throw", "aspect_throw", "js throw"),
        ("js_panic", "aspect_panic", "js panic"),
    ]:
        self_type(
            builder,
            out,
            object_name,
            builder.string(description),
            builder.aspect_dispatch(
                lower_use(builder, marker + "_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
            ),
            target_builder.no_cast_from(builder),
            target_builder.cast_from_panic(builder),
            no_cast_to(builder),
            cast_to_panic(builder),
            body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), marker))),
        )
        out.append(builder.implement_interface(builder.use(object_name), object_type(builder, marker)))
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                builder.module_builder.eval_aspect_bind(),
                builder.entry("bind", target_builder.bind_empty(builder, "js_empty_binding")),
            )
        )
    exception_type = builder.field(xx(builder), "current_exception_type")
    out.append(
        builder.implement_interface(
            builder.use("js_throw"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    # the thrown value (converted to the declared exception type) and the exception's destination
                    # are independent: both run first
                    *deferred_method(
                        builder,
                        code_value_type(builder),
                        (
                            "thrown",
                            target_builder.as_eresult(
                                builder,
                                builder.module_builder.labeled(
                                    "__thrown_value",
                                    builder.sequence(
                                        builder.if_only(
                                            builder.not_(builder.field(exception_type, "is_some")),
                                            target_builder.fail_error(
                                                builder,
                                                loc(builder),
                                                "js throw: the enclosing function declares no exception type",
                                            ),
                                        ),
                                        builder.module_builder.return_to(
                                            "__thrown_value",
                                            target_builder.must_ok(
                                                builder,
                                                cast_value(
                                                    builder,
                                                    xx(builder),
                                                    loc(builder),
                                                    builder.field(exception_type, "value"),
                                                    argument(builder, "argument"),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                        (
                            "destination",
                            builder.call(
                                builder.eval_builtin("exc_dest"),
                                builder.record(builder.entry("xx", xx(builder)), builder.entry("loc", loc(builder))),
                            ),
                        ),
                    ),
                    builder.let("out", _instructions_new(builder)),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("thrown"))),
                    _exception_transfer(
                        builder,
                        builder.use("out"),
                        builder.use("destination"),
                        _js_value_expr(builder, builder.use("thrown")),
                        _current_module(builder),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("code_value_control_ended"),
                                _code_of(builder, builder.use("out")),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("js_panic"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let("message", _convert_to(builder, _string_type(builder), argument(builder, "argument"))),
                    builder.let("out", _instructions_new(builder)),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("message"))),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            _concatenate(
                                builder, "throw new Panic$(", _js_value_expr(builder, builder.use("message")), ");"
                            ),
                            loc(builder),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("code_value_control_ended"),
                                _code_of(builder, builder.use("out")),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _current_module_must(builder, xx_):
    """The module of the target in the context `xx_` (always the js target in a js type's aspect)."""
    return builder.call_method(
        builder.call(
            builder.module_builder.must_reinterpret(),
            builder.tuple(builder.field(xx_, "target"), lowered_object_type(builder, "js_target")),
        ),
        "module",
        builder.tuple(),
    )


def _definition_name(builder, fail=None):
    """In a definition's body: binds `name` to its constant string field `name`, else leaves by `fail` (the error
    result by default)."""
    fail = fail or target_builder.fail_return(builder)
    return [
        builder.let(
            "name_code_value",
            _definition_staged(builder, graft(builder, _definition_field(builder, "name", fail)), fail),
        ),
        builder.if_only(
            builder.not_(
                has_aspect_type(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("name_code_value")),
                    builder.module_builder.eval_aspect_string_const(),
                )
            ),
            fail("js definition name must be constant"),
        ),
        builder.let("name", _constant_string(builder, builder.use("name_code_value"))),
    ]


def _definition_object(builder, label, fail):
    """In a definition's body: binds `object_type` to its constant type field `object`, a js.object type, else leaves by
    `fail`."""
    return [
        builder.let("object_code_value", _definition_field(builder, "object", fail)),
        *target_builder.const_type_argument(builder, label, builder.use("object_code_value"), "object_type", fail),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), builder.use("object_type"), "aspect_object")),
            fail(
                builder.concatenate(
                    builder.string(label + " object must be a js.object type, not "),
                    type_description(builder, builder.use("object_type")),
                )
            ),
        ),
    ]


def _definition_declared_object(builder):
    """Binds `declared_object` to the definition's object type `object_type` (`_definition_object`) as its object."""
    return builder.let("declared_object", reinterpret(builder, builder.use("object_type"), "type_object"))


def _definition_wrapper(builder, callable_):
    """A definition's result: the lowering wrapper over the callable type object `callable_`."""
    return return_method(
        builder,
        ok_code_value(
            builder, _definition_staged(builder, builder.lower(target_builder.lower_wrapper(builder, callable_)))
        ),
    )


def _definition_function(builder, out, kind):
    """`js.<kind>` for the kinds of TYPE_KINDS: a const function over its record of constants (`function`/`constructor`
    take an optional `throws`), yielding the type (`members`: no value; `variant`, `method_reference`,
    `implementation_new`: the callable, a lowering wrapper).
    """

    def is_(other_kind):
        return builder.module_builder.as_(builder.boolean(kind == other_kind), bool_type(builder))

    want = {
        "function": ["parameters", "return_type"],
        "constructor": ["parameters", "return_type"],
        "array": ["element"],
        "record": ["fields"],
        "record_declare": ["name"],
        "record_implementation": ["record", "fields"],
        "tagged_declare": ["name"],
        "tagged_implementation": ["type", "variants"],
        "object": ["name"],
        "members": ["object", "fields", "methods"],
        "index": ["object", "element"],
        "variant": ["type", "key"],
        "method_reference": ["object", "name"],
        "implementation": ["name", "object", "inner", "methods"],
        "implementation_new": ["type"],
    }
    record_binds = [
        ("keys", builder.list_type(builder.module_builder.types_constkey())),
        ("elements", builder.list_type(eval_type(builder))),
    ]
    statements = [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(builder, error_code_value(builder, loc(builder), "js definition argument has no value")),
        ),
        builder.let(
            "argument_record_aspect",
            aspect_lookup(
                builder,
                xx(builder),
                code_value_value_type(builder, builder.use("argument_value")),
                aspect_interface(builder, "record"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("argument_record_aspect"), "is_some")),
            return_method(builder, error_code_value(builder, loc(builder), "js definition argument must be a record")),
        ),
        builder.let(
            "fields",
            interface_call(
                builder,
                aspect_interface(builder, "record"),
                "take_fields",
                builder.field(builder.use("argument_record_aspect"), "value"),
                builder.record(
                    builder.entry("xx", xx(builder)),
                    builder.entry("loc", loc(builder)),
                    builder.entry("value", code_value_value(builder, builder.use("argument_value"))),
                ),
            ),
        ),
    ]
    if kind in ("union", "tagged"):
        statements += [
            builder.let("variants", builder.list_new(_variant_entry_type(builder))),
            builder.let("tags", builder.list_new(string_type(builder))),
            # the variants in canonical key order (a tagged union's tags are their indices)
            builder.let("variant_keys", builder.list_new(builder.module_builder.types_constkey())),
            builder.foreach(
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("argument_record_aspect"), "value"),
                ),
                "field_entry",
                push(builder, builder.use("variant_keys"), builder.field(builder.use("field_entry"), "key")),
            ),
            # every variant is checked before any failure leaves: the errors of all of them together
            *target_builder.parts_each(
                builder,
                target_builder.fail_return(builder),
                "variant_parts",
                lambda part: builder.foreach(
                    builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("variant_keys")),
                    "variant_key",
                    part.block(
                        builder.let(
                            "variant_code_value", _definition_field(builder, builder.use("variant_key"), part.fail)
                        ),
                        *target_builder.const_type_argument(
                            builder, "js " + kind, builder.use("variant_code_value"), "variant_type", part.fail
                        ),
                        builder.if_only(
                            or_bool(
                                builder,
                                builder.not_(
                                    has_aspect(builder, xx(builder), builder.use("variant_type"), "aspect_js_type")
                                ),
                                (
                                    or_bool(
                                        builder,
                                        has_aspect(builder, xx(builder), builder.use("variant_type"), "aspect_union"),
                                        has_aspect(builder, xx(builder), builder.use("variant_type"), "aspect_method"),
                                    )
                                    if kind == "union"
                                    else has_aspect(builder, xx(builder), builder.use("variant_type"), "aspect_method")
                                ),
                            ),
                            part.fail(
                                builder.concatenate(
                                    builder.string("js " + kind + " members must be plain js types, not "),
                                    type_description(builder, builder.use("variant_type")),
                                )
                            ),
                        ),
                        *(
                            [
                                builder.let("variant_tag", _tag(builder, xx(builder), builder.use("variant_type"))),
                                builder.foreach(
                                    builder.use("tags"),
                                    "seen_tag",
                                    builder.if_only(
                                        builder.equal(builder.use("seen_tag"), builder.use("variant_tag")),
                                        part.fail(
                                            builder.concatenate(
                                                builder.string(
                                                    "js union members cannot be told apart: two have the runtime tag "
                                                ),
                                                builder.use("variant_tag"),
                                            )
                                        ),
                                    ),
                                ),
                                push(builder, builder.use("tags"), builder.use("variant_tag")),
                            ]
                            if kind == "union"
                            else []
                        ),
                        push(
                            builder,
                            builder.use("variants"),
                            builder.record(
                                builder.entry("key", builder.use("variant_key")),
                                builder.entry("type", builder.use("variant_type")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "union_type",
                (
                    construct(builder, "type_union", builder.entry("variants", builder.use("variants")))
                    if kind == "union"
                    else _tagged_new(
                        builder,
                        builder.option_none(string_type(builder)),
                        builder.not_(bool_false(builder)),
                        builder.use("variants"),
                    )
                ),
            ),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    _definition_staged(
                        builder,
                        builder.lower(builder.module_builder.as_(builder.use("union_type"), eval_type(builder))),
                    ),
                ),
            ),
        ]
    else:
        statements += [
            # `function` and `constructor` take an optional `throws`.
            builder.let("has_throws", builder.record(builder.entry("value", bool_false(builder)))),
            builder.foreach(
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("argument_record_aspect"), "value"),
                ),
                "candidate_entry",
                builder.if_only(
                    target_builder.key_equals(builder, builder.field(builder.use("candidate_entry"), "key"), "throws"),
                    builder.module_builder.set(
                        builder.field(builder.use("has_throws"), "value"), builder.boolean(True)
                    ),
                ),
            ),
            builder.let(
                "wanted_fields",
                builder.if_else(
                    builder.field(builder.use("has_throws"), "value"),
                    builder.list_new(
                        string_type(builder), *[builder.string(wanted) for wanted in want[kind] + ["throws"]]
                    ),
                    builder.list_new(string_type(builder), *[builder.string(wanted) for wanted in want[kind]]),
                ),
            ),
            builder.let(
                "field_check",
                builder.record(
                    builder.entry("count", builder.int_of(0)),
                    builder.entry("unknown_field", builder.option_none(string_type(builder))),
                ),
            ),
            # every field name is checked, and the field set, before any failure leaves: their errors together
            target_builder.gather_let(builder, "__field_collector"),
            builder.foreach(
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("argument_record_aspect"), "value"),
                ),
                "field_entry",
                builder.sequence(
                    builder.increment(builder.field(builder.use("field_check"), "count")),
                    builder.module_builder.labeled(
                        "__field_label",
                        builder.sequence(
                            builder.let(
                                "field_name",
                                target_builder.key_name(
                                    builder,
                                    builder.field(builder.use("field_entry"), "key"),
                                    target_builder.fail_collect(
                                        builder,
                                        "__field_collector",
                                        builder.module_builder.return_label("__field_label"),
                                    ),
                                    "js " + kind + ": field names must be strings",
                                ),
                            ),
                            builder.let("hit", builder.record(builder.entry("value", bool_false(builder)))),
                            builder.foreach(
                                builder.use("wanted_fields"),
                                "wanted_field",
                                builder.if_only(
                                    builder.equal(builder.use("wanted_field"), builder.use("field_name")),
                                    builder.module_builder.set(
                                        builder.field(builder.use("hit"), "value"), builder.boolean(True)
                                    ),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("hit"), "value")),
                                builder.module_builder.set(
                                    builder.field(builder.use("field_check"), "unknown_field"),
                                    builder.option_some(string_type(builder), builder.use("field_name")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            count_let(builder, "wanted_count"),
            count_loop(builder, "wanted_count", builder.use("wanted_fields")),
            builder.if_only(
                or_bool(
                    builder,
                    builder.field(builder.field(builder.use("field_check"), "unknown_field"), "is_some"),
                    builder.not_(
                        builder.equal(
                            builder.field(builder.use("field_check"), "count"),
                            builder.field(builder.use("wanted_count"), "value"),
                        )
                    ),
                ),
                target_builder.fail_collect(builder, "__field_collector", builder.sequence())(
                    builder.concatenate(
                        builder.string("js definition takes exactly the fields "),
                        builder.join(builder.use("wanted_fields"), ", "),
                    )
                ),
            ),
            target_builder.fail_gathered(builder, "__field_collector", target_builder.fail_return(builder)),
        ]
        if kind in ("function", "constructor"):
            statements += [
                # the parameters (each of them), the result and the exception are checked before any failure
                # leaves: their errors together
                builder.let("parameter_types", builder.list_new(eval_type(builder))),
                builder.let("thrown_types", builder.list_new(eval_type(builder))),
                target_builder.gather_let(builder, "__function_collector"),
                _part_plain(
                    builder,
                    "__function_collector",
                    "__function_parameters",
                    lambda fail: [
                        builder.let("parameters_code_value", _definition_field(builder, "parameters", fail)),
                        builder.let(
                            "parameter_parts",
                            target_builder.tuple_parts(
                                builder, xx(builder), loc(builder), builder.use("parameters_code_value")
                            ),
                        ),
                        builder.if_only(
                            builder.not_(builder.field(builder.use("parameter_parts"), "is_some")),
                            fail("js function/constructor parameters must be a tuple of types"),
                        ),
                        *target_builder.parts_each(
                            builder,
                            fail,
                            "parameter_checks",
                            lambda part: builder.foreach(
                                builder.field(builder.use("parameter_parts"), "value"),
                                "parameter_result",
                                part.block(
                                    builder.let(
                                        "parameter_code_value",
                                        target_builder.unwrap_or(builder, builder.use("parameter_result"), part.fail),
                                    ),
                                    *target_builder.const_type_argument(
                                        builder,
                                        "js function/constructor",
                                        builder.use("parameter_code_value"),
                                        "parameter_type",
                                        part.fail,
                                    ),
                                    builder.if_only(
                                        builder.not_(
                                            has_aspect(
                                                builder, xx(builder), builder.use("parameter_type"), "aspect_js_type"
                                            )
                                        ),
                                        part.fail(
                                            builder.concatenate(
                                                builder.string(
                                                    "js function/constructor parameters must be js types, not "
                                                ),
                                                type_description(builder, builder.use("parameter_type")),
                                            )
                                        ),
                                    ),
                                    push(builder, builder.use("parameter_types"), builder.use("parameter_type")),
                                ),
                            ),
                        ),
                    ],
                ),
                _part_bound(
                    builder,
                    "__function_collector",
                    "__function_return",
                    [("return_type", eval_type(builder))],
                    lambda fail: [
                        builder.let("return_code_value", _definition_field(builder, "return_type", fail)),
                        *target_builder.const_type_argument(
                            builder, "js function/constructor", builder.use("return_code_value"), "return_type", fail
                        ),
                        builder.if_only(
                            builder.not_(
                                or_bool(
                                    builder,
                                    has_aspect(builder, xx(builder), builder.use("return_type"), "aspect_js_type"),
                                    and_bool(
                                        builder,
                                        is_("function"),
                                        has_aspect(builder, xx(builder), builder.use("return_type"), "aspect_void"),
                                    ),
                                )
                            ),
                            fail(
                                builder.concatenate(
                                    builder.string(
                                        "js function/constructor return_type must be a js type"
                                        " (or void for function), not "
                                    ),
                                    type_description(builder, builder.use("return_type")),
                                )
                            ),
                        ),
                    ],
                ),
                builder.if_only(
                    builder.field(builder.use("has_throws"), "value"),
                    _part_plain(
                        builder,
                        "__function_collector",
                        "__function_throws",
                        lambda fail: [
                            builder.let("throws_code_value", _definition_field(builder, "throws", fail)),
                            *target_builder.const_type_argument(
                                builder,
                                "js function/constructor",
                                builder.use("throws_code_value"),
                                "throws_type",
                                fail,
                            ),
                            builder.if_only(
                                builder.not_(
                                    has_aspect(builder, xx(builder), builder.use("throws_type"), "aspect_js_type")
                                ),
                                fail(
                                    builder.concatenate(
                                        builder.string("js function/constructor throws must be a js type, not "),
                                        type_description(builder, builder.use("throws_type")),
                                    )
                                ),
                            ),
                            push(builder, builder.use("thrown_types"), builder.use("throws_type")),
                        ],
                    ),
                ),
                target_builder.fail_gathered(builder, "__function_collector", target_builder.fail_return(builder)),
                *_part_read(builder, "__function_return", [("return_type", eval_type(builder))]),
                builder.let(
                    "thrown_type",
                    builder.if_else(
                        builder.field(builder.use("has_throws"), "value"),
                        builder.option_some(
                            eval_type(builder),
                            builder.call_method(builder.use("thrown_types"), "get", builder.int_of(0)),
                        ),
                        builder.option_none(eval_type(builder)),
                    ),
                ),
                builder.let(
                    "signature",
                    builder.if_else(
                        is_("function"),
                        builder.module_builder.as_(
                            construct(
                                builder,
                                "type_function",
                                builder.entry("parameters", builder.use("parameter_types")),
                                builder.entry("return_type", builder.use("return_type")),
                                builder.entry("throws", builder.use("thrown_type")),
                            ),
                            eval_type(builder),
                        ),
                        builder.module_builder.as_(
                            construct(
                                builder,
                                "type_constructor",
                                builder.entry("parameters", builder.use("parameter_types")),
                                builder.entry("return_type", builder.use("return_type")),
                                builder.entry("throws", builder.use("thrown_type")),
                            ),
                            eval_type(builder),
                        ),
                    ),
                ),
                return_method(
                    builder,
                    ok_code_value(builder, _definition_staged(builder, builder.lower(builder.use("signature")))),
                ),
            ]
        elif kind == "array":
            statements += [
                builder.let("element_code_value", _definition_field(builder, "element")),
                *target_builder.const_type_argument(
                    builder, "js array", builder.use("element_code_value"), "element_type"
                ),
                builder.if_only(
                    builder.not_(has_aspect(builder, xx(builder), builder.use("element_type"), "aspect_js_type")),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("js array element must be a js type, not "),
                                type_description(builder, builder.use("element_type")),
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "array_type",
                    construct(builder, "type_array", builder.entry("element", builder.use("element_type"))),
                ),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        _definition_staged(
                            builder,
                            builder.lower(builder.module_builder.as_(builder.use("array_type"), eval_type(builder))),
                        ),
                    ),
                ),
            ]
        elif kind == "record":
            statements += [
                *_record_fields(builder, "js record", "fields", target_builder.fail_return(builder)),
                builder.let(
                    "record_type",
                    construct(
                        builder,
                        "type_record",
                        builder.entry("id", target_builder.fresh_unique(builder)),
                        builder.entry("named", builder.option_none(string_type(builder))),
                        builder.entry("implemented", builder.not_(bool_false(builder))),
                        builder.entry("keys", builder.use("keys")),
                        builder.entry("elements", builder.use("elements")),
                    ),
                ),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        _definition_staged(
                            builder,
                            builder.lower(builder.module_builder.as_(builder.use("record_type"), eval_type(builder))),
                        ),
                    ),
                ),
            ]
        elif kind == "record_declare":
            statements += [
                *_definition_name(builder),
                builder.let(
                    "record_type",
                    construct(
                        builder,
                        "type_record",
                        builder.entry("id", target_builder.fresh_unique(builder)),
                        builder.entry("named", builder.option_some(string_type(builder), builder.use("name"))),
                        builder.entry("implemented", bool_false(builder)),
                        builder.entry("keys", builder.list_new(builder.module_builder.types_constkey())),
                        builder.entry("elements", builder.list_new(eval_type(builder))),
                    ),
                ),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        _definition_staged(
                            builder,
                            builder.lower(builder.module_builder.as_(builder.use("record_type"), eval_type(builder))),
                        ),
                    ),
                ),
            ]
        elif kind == "tagged_declare":
            statements += [
                *_definition_name(builder),
                builder.let(
                    "tagged_type",
                    _tagged_new(
                        builder,
                        builder.option_some(string_type(builder), builder.use("name")),
                        bool_false(builder),
                        builder.list_new(_variant_entry_type(builder)),
                    ),
                ),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        _definition_staged(
                            builder,
                            builder.lower(builder.module_builder.as_(builder.use("tagged_type"), eval_type(builder))),
                        ),
                    ),
                ),
            ]
        elif kind == "tagged_implementation":
            statements += [
                builder.let("tagged_code_value", _definition_field(builder, "type")),
                *target_builder.const_type_argument(
                    builder, "js tagged_implementation", builder.use("tagged_code_value"), "tagged_type"
                ),
                builder.if_only(
                    or_bool(
                        builder,
                        builder.not_(has_aspect(builder, xx(builder), builder.use("tagged_type"), "aspect_tagged")),
                        builder.not_(
                            aspect_call(builder, xx(builder), builder.use("tagged_type"), "aspect_tagged", "nominal")
                        ),
                    ),
                    return_method(
                        builder,
                        error_code_value(
                            builder, loc(builder), "js tagged_implementation type must be a js.tagged_declare type"
                        ),
                    ),
                ),
                *_record_fields(builder, "js tagged_implementation", "variants", target_builder.fail_return(builder)),
                builder.let("variants", builder.list_new(_variant_entry_type(builder))),
                target_builder.zip_lists(
                    builder,
                    builder.use("keys"),
                    builder.use("elements"),
                    "variant_key",
                    "variant_type",
                    eval_type(builder),
                    builder.sequence(
                        builder.if_only(
                            has_aspect(builder, xx(builder), builder.use("variant_type"), "aspect_method"),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("js tagged_implementation members must be plain js types, not "),
                                        type_description(builder, builder.use("variant_type")),
                                    ),
                                ),
                            ),
                        ),
                        push(
                            builder,
                            builder.use("variants"),
                            builder.record(
                                builder.entry("key", builder.use("variant_key")),
                                builder.entry("type", builder.use("variant_type")),
                            ),
                        ),
                    ),
                ),
                builder.call_method(
                    reinterpret(builder, builder.use("tagged_type"), "type_tagged"),
                    "set_variants",
                    builder.use("variants"),
                ),
                return_method(
                    builder, ok_code_value(builder, code_value_no_value(builder, code_none(builder, loc(builder))))
                ),
            ]
        elif kind == "record_implementation":
            statements += [
                # the record and its fields are checked before any failure leaves: their errors together
                target_builder.gather_let(builder, "__record_implementation_collector"),
                _part_bound(
                    builder,
                    "__record_implementation_collector",
                    "__record_implementation_record",
                    [("record_type", eval_type(builder))],
                    lambda fail: [
                        builder.let("record_code_value", _definition_field(builder, "record", fail)),
                        *target_builder.const_type_argument(
                            builder, "js record_implementation", builder.use("record_code_value"), "record_type", fail
                        ),
                        builder.if_only(
                            builder.not_(has_aspect(builder, xx(builder), builder.use("record_type"), "aspect_record")),
                            fail("js record_implementation record must be a js.record_declare type"),
                        ),
                    ],
                ),
                _part_bound(
                    builder,
                    "__record_implementation_collector",
                    "__record_implementation_fields",
                    record_binds,
                    lambda fail: _record_fields(builder, "js record_implementation", "fields", fail),
                ),
                target_builder.fail_gathered(
                    builder, "__record_implementation_collector", target_builder.fail_return(builder)
                ),
                *_part_read(builder, "__record_implementation_record", [("record_type", eval_type(builder))]),
                *_part_read(builder, "__record_implementation_fields", record_binds),
                builder.call_method(
                    reinterpret(builder, builder.use("record_type"), "type_record"),
                    "set_fields",
                    builder.record(
                        builder.entry("keys", builder.use("keys")), builder.entry("elements", builder.use("elements"))
                    ),
                ),
                return_method(
                    builder, ok_code_value(builder, code_value_no_value(builder, code_none(builder, loc(builder))))
                ),
            ]
        elif kind == "members":
            # the object and every member of both groups are checked before any failure leaves: their errors
            # together; the members are attached once all of them are
            def group(kind, fail):
                return [
                    builder.let(kind + "_code_value", _definition_field(builder, kind, fail)),
                    builder.let(
                        kind + "_record_aspect",
                        aspect_lookup(
                            builder,
                            xx(builder),
                            code_value_value_type(builder, builder.use(kind + "_code_value")),
                            aspect_interface(builder, "record"),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use(kind + "_record_aspect"), "is_some")),
                        fail("js members " + kind + " must be a record of types"),
                    ),
                    builder.let(
                        kind + "_field_values",
                        interface_call(
                            builder,
                            aspect_interface(builder, "record"),
                            "take_fields",
                            builder.field(builder.use(kind + "_record_aspect"), "value"),
                            builder.record(
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("value", code_value_value(builder, builder.use(kind + "_code_value"))),
                            ),
                        ),
                    ),
                    *target_builder.parts_each(
                        builder,
                        fail,
                        kind + "_member_parts",
                        lambda part: builder.foreach(
                            interface_call_no_argument(
                                builder,
                                aspect_interface(builder, "record"),
                                "field_types",
                                builder.field(builder.use(kind + "_record_aspect"), "value"),
                            ),
                            "member_entry",
                            part.block(
                                builder.let(
                                    "member_name",
                                    target_builder.key_name(
                                        builder,
                                        builder.field(builder.use("member_entry"), "key"),
                                        part.fail,
                                        "js members: member names must be strings",
                                    ),
                                ),
                                builder.let(
                                    "member_code_value",
                                    target_builder.unwrap_or(
                                        builder,
                                        builder.call_method(
                                            builder.use(kind + "_field_values"), "get", builder.use("member_name")
                                        ),
                                        part.fail,
                                    ),
                                ),
                                *target_builder.const_type_argument(
                                    builder, "js members", builder.use("member_code_value"), "member_type", part.fail
                                ),
                                builder.if_only(
                                    builder.not_(
                                        has_aspect(
                                            builder,
                                            xx(builder),
                                            builder.use("member_type"),
                                            ("aspect_function" if kind == "methods" else "aspect_js_type"),
                                        )
                                    ),
                                    part.fail(
                                        builder.concatenate(
                                            builder.string(
                                                "js members "
                                                + kind
                                                + " must be "
                                                + ("function types" if kind == "methods" else "js types")
                                                + ", not "
                                            ),
                                            type_description(builder, builder.use("member_type")),
                                        )
                                    ),
                                ),
                                push(
                                    builder,
                                    builder.use(kind + "_members"),
                                    builder.record(
                                        builder.entry("key", builder.field(builder.use("member_entry"), "key")),
                                        builder.entry("name", builder.use("member_name")),
                                        builder.entry("type", builder.use("member_type")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ]

            statements += [
                target_builder.gather_let(builder, "__members_collector"),
                _part_bound(
                    builder,
                    "__members_collector",
                    "__members_object",
                    [("object_type", eval_type(builder))],
                    lambda fail: _definition_object(builder, "js members", fail),
                ),
                *[
                    builder.let(kind + "_members", builder.list_new(_member_type(builder)))
                    for kind in ["fields", "methods"]
                ],
                *[
                    _part_plain(
                        builder,
                        "__members_collector",
                        "__members_group_" + kind,
                        lambda fail, kind=kind: group(kind, fail),
                    )
                    for kind in ["fields", "methods"]
                ],
                target_builder.fail_gathered(builder, "__members_collector", target_builder.fail_return(builder)),
                *_part_read(builder, "__members_object", [("object_type", eval_type(builder))]),
                _definition_declared_object(builder),
                *[
                    builder.foreach(
                        builder.use(kind + "_members"),
                        "member",
                        builder.call_method(builder.use("declared_object"), "add_" + kind, builder.use("member")),
                    )
                    for kind in ["fields", "methods"]
                ],
                return_method(
                    builder, ok_code_value(builder, code_value_no_value(builder, code_none(builder, loc(builder))))
                ),
            ]
        elif kind == "index":
            statements += [
                # the object and the element type are checked before any failure leaves, then every conflict with
                # the object's members: their errors together
                target_builder.gather_let(builder, "__index_collector"),
                _part_bound(
                    builder,
                    "__index_collector",
                    "__index_object",
                    [("object_type", eval_type(builder))],
                    lambda fail: _definition_object(builder, "js index", fail),
                ),
                _part_bound(
                    builder,
                    "__index_collector",
                    "__index_element",
                    [("element_type", eval_type(builder))],
                    lambda fail: [
                        builder.let("element_code_value", _definition_field(builder, "element", fail)),
                        *target_builder.const_type_argument(
                            builder, "js index", builder.use("element_code_value"), "element_type", fail
                        ),
                        builder.if_only(
                            builder.not_(
                                has_aspect(builder, xx(builder), builder.use("element_type"), "aspect_js_type")
                            ),
                            fail(
                                builder.concatenate(
                                    builder.string("js index element must be a js type, not "),
                                    type_description(builder, builder.use("element_type")),
                                )
                            ),
                        ),
                    ],
                ),
                target_builder.fail_gathered(builder, "__index_collector", target_builder.fail_return(builder)),
                *_part_read(builder, "__index_object", [("object_type", eval_type(builder))]),
                *_part_read(builder, "__index_element", [("element_type", eval_type(builder))]),
                _definition_declared_object(builder),
                *[
                    builder.foreach(
                        builder.call_method(builder.use("declared_object"), kind, builder.tuple()),
                        "existing_member",
                        builder.if_only(
                            target_builder.key_equals(
                                builder, _member_key(builder, builder.use("existing_member")), "at"
                            ),
                            *target_builder.error_push(
                                builder,
                                "__index_collector",
                                builder.concatenate(
                                    builder.string("js index: "),
                                    type_description(builder, builder.use("object_type")),
                                    builder.string(" " + what),
                                ),
                            ),
                        ),
                    )
                    for kind, what in [
                        ("index", "is indexed already"),
                        ("methods", "has a method named at"),
                        ("fields", "has a field named at"),
                    ]
                ],
                target_builder.fail_gathered(builder, "__index_collector", target_builder.fail_return(builder)),
                builder.call_method(
                    builder.use("declared_object"),
                    "add_index",
                    builder.record(
                        builder.entry(
                            "key",
                            builder.module_builder.as_(builder.string("at"), builder.module_builder.types_constkey()),
                        ),
                        builder.entry("name", builder.string("at")),
                        builder.entry("type", builder.use("element_type")),
                    ),
                ),
                return_method(
                    builder, ok_code_value(builder, code_value_no_value(builder, code_none(builder, loc(builder))))
                ),
            ]
        elif kind == "method_reference":
            statements += [
                # the name and the object are checked before any failure leaves: their errors together
                target_builder.gather_let(builder, "__method_reference_collector"),
                _part_bound(
                    builder,
                    "__method_reference_collector",
                    "__method_reference_name",
                    [("name", string_type(builder))],
                    lambda fail: _definition_name(builder, fail),
                ),
                _part_bound(
                    builder,
                    "__method_reference_collector",
                    "__method_reference_object",
                    [("object_type", eval_type(builder))],
                    lambda fail: _definition_object(builder, "js method_reference", fail),
                ),
                target_builder.fail_gathered(
                    builder, "__method_reference_collector", target_builder.fail_return(builder)
                ),
                *_part_read(builder, "__method_reference_name", [("name", string_type(builder))]),
                *_part_read(builder, "__method_reference_object", [("object_type", eval_type(builder))]),
                _definition_declared_object(builder),
                builder.let(
                    "method_found",
                    target_builder.member_find(
                        builder,
                        builder.call_method(builder.use("declared_object"), "methods", builder.tuple()),
                        _member_type(builder),
                        lambda member: _member_key(builder, member),
                        builder.module_builder.as_(builder.use("name"), builder.module_builder.types_constkey()),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.field(builder.use("method_found"), "is_some")),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                type_description(builder, builder.use("object_type")),
                                builder.string(" has no method "),
                                builder.use("name"),
                            ),
                        ),
                    ),
                ),
                _definition_wrapper(
                    builder,
                    construct(
                        builder,
                        "type_method_reference",
                        builder.entry("object", builder.use("object_type")),
                        builder.entry("name", builder.use("name")),
                        builder.entry(
                            "signature", builder.field(builder.use("method_found"), "value", "member", "type")
                        ),
                    ),
                ),
            ]
        elif kind == "implementation":
            method_fail = target_builder.fail_collect(
                builder, "__implementation_collector", builder.module_builder.return_label("__implementation_label")
            )
            methods_spec = (
                "keyed",
                (
                    "record",
                    [("parameters", ("tuple", "string", string_type(builder))), ("body", "expr")],
                ),
            )
            implementation_parts = [
                (
                    "__implementation_name",
                    [("name", string_type(builder))],
                    lambda fail: _definition_name(builder, fail),
                ),
                (
                    "__implementation_object",
                    [("object_type", eval_type(builder))],
                    lambda fail: _definition_object(builder, "js impl", fail),
                ),
                (
                    "__implementation_inner",
                    [("inner_type", eval_type(builder))],
                    lambda fail: [
                        builder.let("inner_code_value", _definition_field(builder, "inner", fail)),
                        *target_builder.const_type_argument(
                            builder, "js impl", builder.use("inner_code_value"), "inner_type", fail
                        ),
                        builder.if_only(
                            builder.not_(has_aspect(builder, xx(builder), builder.use("inner_type"), "aspect_js_type")),
                            fail(
                                builder.concatenate(
                                    builder.string("js impl inner must be a js type, not "),
                                    type_description(builder, builder.use("inner_type")),
                                )
                            ),
                        ),
                    ],
                ),
                (
                    "__implementation_methods",
                    [("method_specs", target_builder.spec_type(builder, methods_spec))],
                    lambda fail: target_builder.const_argument(
                        builder,
                        "js impl",
                        _definition_field(builder, "methods", fail),
                        methods_spec,
                        "method_specs",
                        fail=fail,
                    ),
                ),
            ]
            statements += [
                # the name, object, inner type and methods are checked before any failure leaves, then the methods
                # against the object's: each group's errors together
                target_builder.gather_let(builder, "__implementation_collector"),
                *[
                    _part_bound(builder, "__implementation_collector", label, binds, statements_)
                    for label, binds, statements_ in implementation_parts
                ],
                target_builder.fail_gathered(
                    builder, "__implementation_collector", target_builder.fail_return(builder)
                ),
                *[
                    statement
                    for label, binds, _ in implementation_parts
                    for statement in _part_read(builder, label, binds)
                ],
                _definition_declared_object(builder),
                builder.let(
                    "object_methods", builder.call_method(builder.use("declared_object"), "methods", builder.tuple())
                ),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            _count(builder, builder.use("method_specs")), _count(builder, builder.use("object_methods"))
                        )
                    ),
                    target_builder.fail_collect(builder, "__implementation_collector", builder.sequence())(
                        builder.concatenate(
                            builder.string("js impl methods must be exactly the methods of "),
                            type_description(builder, builder.use("object_type")),
                        )
                    ),
                ),
                builder.let("implementation_methods", builder.list_new(_member_type(builder))),
                builder.foreach(
                    builder.use("object_methods"),
                    "object_method",
                    builder.module_builder.labeled(
                        "__implementation_label",
                        builder.sequence(
                            builder.if_only(
                                builder.not_(
                                    builder.call_method(
                                        builder.use("method_specs"),
                                        "has",
                                        _member_key(builder, builder.use("object_method")),
                                    )
                                ),
                                method_fail(
                                    builder.concatenate(
                                        builder.string("js impl misses the method "),
                                        builder.field(builder.use("object_method"), "name"),
                                    )
                                ),
                            ),
                            builder.let(
                                "method_spec",
                                builder.call_method(
                                    builder.use("method_specs"),
                                    "get",
                                    _member_key(builder, builder.use("object_method")),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        _count(builder, builder.field(builder.use("method_spec"), "parameters")),
                                        _count(
                                            builder,
                                            aspect_call(
                                                builder,
                                                xx(builder),
                                                builder.field(builder.use("object_method"), "type"),
                                                "aspect_function",
                                                "parameters",
                                            ),
                                        ),
                                    )
                                ),
                                method_fail(
                                    builder.concatenate(
                                        builder.string("js impl method "),
                                        builder.field(builder.use("object_method"), "name"),
                                        builder.string(" names a parameter per argument of "),
                                        type_description(builder, builder.field(builder.use("object_method"), "type")),
                                    )
                                ),
                            ),
                            builder.let(
                                "method_parameters", builder.list_new(string_type(builder), builder.string("inner"))
                            ),
                            builder.foreach(
                                builder.field(builder.use("method_spec"), "parameters"),
                                "__parameter_name",
                                push(builder, builder.use("method_parameters"), builder.use("__parameter_name")),
                            ),
                            builder.let("method_identity", target_builder.fresh_unique(builder)),
                            builder.let(
                                "method_name",
                                builder.concatenate(
                                    builder.use("name"),
                                    builder.string("_"),
                                    builder.field(builder.use("object_method"), "name"),
                                ),
                            ),
                            builder.let(
                                "method_cell",
                                target_builder.cell_new(
                                    builder,
                                    "js_dependency_cell",
                                    builder.use("method_identity"),
                                    builder.use("method_name"),
                                ),
                            ),
                            builder.let(
                                "method_type",
                                _implementation_signature(
                                    builder,
                                    builder.use("inner_type"),
                                    builder.field(builder.use("object_method"), "type"),
                                ),
                            ),
                            builder.let(
                                "method_dependency",
                                construct(
                                    builder,
                                    "function_dependency",
                                    builder.entry("id", builder.use("method_identity")),
                                    builder.entry("name", builder.use("method_name")),
                                    builder.entry("parameters", builder.use("method_parameters")),
                                    builder.entry("type", builder.use("method_type")),
                                    builder.entry("cell", builder.use("method_cell")),
                                ),
                            ),
                            # the method compiled now, into its cell (its errors are its first use's)
                            *target_builder.dependency_compile(
                                builder,
                                _DEPENDENCY_COMPILE,
                                lambda field_name: {
                                    "id": builder.use("method_identity"),
                                    "name": builder.use("method_name"),
                                    "parameters": builder.use("method_parameters"),
                                    "type": builder.use("method_type"),
                                    "body": builder.field(builder.use("method_spec"), "body"),
                                    "cell": builder.use("method_cell"),
                                }[field_name],
                                lambda errors: builder.sequence(
                                    builder.call_method(builder.use("method_cell"), "set_errs", errors),
                                    builder.sequence(),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("implementation_methods"),
                                builder.record(
                                    builder.entry("key", _member_key(builder, builder.use("object_method"))),
                                    builder.entry("name", builder.field(builder.use("object_method"), "name")),
                                    builder.entry(
                                        "type",
                                        builder.module_builder.as_(
                                            builder.use("method_dependency"), eval_type(builder)
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                target_builder.fail_gathered(
                    builder, "__implementation_collector", target_builder.fail_return(builder)
                ),
                builder.let(
                    "implementation_type",
                    construct(
                        builder,
                        "type_implementation",
                        builder.entry("id", target_builder.fresh_unique(builder)),
                        builder.entry("name", builder.use("name")),
                        builder.entry("object", builder.use("object_type")),
                        builder.entry("inner", builder.use("inner_type")),
                        builder.entry("methods", builder.use("implementation_methods")),
                    ),
                ),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        _definition_staged(
                            builder,
                            builder.lower(
                                builder.module_builder.as_(builder.use("implementation_type"), eval_type(builder))
                            ),
                        ),
                    ),
                ),
            ]
        elif kind == "implementation_new":
            statements += [
                builder.let("type_code_value", _definition_field(builder, "type")),
                *target_builder.const_type_argument(
                    builder, "js implementation_new", builder.use("type_code_value"), "implementation_type"
                ),
                builder.if_only(
                    builder.not_(
                        has_aspect(builder, xx(builder), builder.use("implementation_type"), "aspect_implementation")
                    ),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("js implementation_new type must be a js.implementation type, not "),
                                type_description(builder, builder.use("implementation_type")),
                            ),
                        ),
                    ),
                ),
                _definition_wrapper(
                    builder,
                    construct(
                        builder, "type_implementation_new", builder.entry("type", builder.use("implementation_type"))
                    ),
                ),
            ]
        elif kind == "variant":
            statements += [
                # the key and the type are checked before any failure leaves: their errors together
                target_builder.gather_let(builder, "__variant_collector"),
                _part_bound(
                    builder,
                    "__variant_collector",
                    "__variant_key",
                    [("variant_key", builder.module_builder.types_constkey())],
                    lambda fail: target_builder.const_argument(
                        builder, "js variant", _definition_field(builder, "key", fail), "key", "variant_key", fail=fail
                    ),
                ),
                _part_bound(
                    builder,
                    "__variant_collector",
                    "__variant_type",
                    [("tagged_type", eval_type(builder))],
                    lambda fail: [
                        builder.let("type_code_value", _definition_field(builder, "type", fail)),
                        *target_builder.const_type_argument(
                            builder, "js variant", builder.use("type_code_value"), "tagged_type", fail
                        ),
                        builder.if_only(
                            builder.not_(has_aspect(builder, xx(builder), builder.use("tagged_type"), "aspect_tagged")),
                            fail(
                                builder.concatenate(
                                    builder.string("js variant type must be a js.tagged type, not "),
                                    type_description(builder, builder.use("tagged_type")),
                                )
                            ),
                        ),
                    ],
                ),
                target_builder.fail_gathered(builder, "__variant_collector", target_builder.fail_return(builder)),
                *_part_read(builder, "__variant_key", [("variant_key", builder.module_builder.types_constkey())]),
                *_part_read(builder, "__variant_type", [("tagged_type", eval_type(builder))]),
                builder.let(
                    "variant_search",
                    builder.record(
                        builder.entry("position", builder.int_of(0)), builder.entry("found_position", builder.int_of(0))
                    ),
                ),
                builder.let("payloads", builder.list_new(eval_type(builder))),
                builder.foreach(
                    aspect_call(builder, xx(builder), builder.use("tagged_type"), "aspect_tagged", "variants"),
                    "variant",
                    builder.sequence(
                        builder.if_only(
                            builder.equal(builder.field(builder.use("variant"), "key"), builder.use("variant_key")),
                            builder.sequence(
                                builder.module_builder.set(
                                    builder.field(builder.use("variant_search"), "found_position"),
                                    builder.field(builder.use("variant_search"), "position"),
                                ),
                                push(builder, builder.use("payloads"), builder.field(builder.use("variant"), "type")),
                            ),
                        ),
                        builder.increment(builder.field(builder.use("variant_search"), "position")),
                    ),
                ),
                builder.if_only(
                    builder.equal(_count(builder, builder.use("payloads")), builder.int_of(0)),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                type_description(builder, builder.use("tagged_type")),
                                builder.string(" has no variant "),
                                target_builder.key_string(builder, builder.use("variant_key")),
                            ),
                        ),
                    ),
                ),
                _definition_wrapper(
                    builder,
                    construct(
                        builder,
                        "type_variant",
                        builder.entry("type", builder.use("tagged_type")),
                        builder.entry("key", builder.use("variant_key")),
                        builder.entry("index", builder.field(builder.use("variant_search"), "found_position")),
                        builder.entry(
                            "payload", builder.call_method(builder.use("payloads"), "get", builder.int_of(0))
                        ),
                    ),
                ),
            ]
        else:
            statements += [
                *_definition_name(builder),
                builder.let(
                    "object_type",
                    construct(
                        builder,
                        "type_object",
                        builder.entry("id", target_builder.fresh_unique(builder)),
                        builder.entry("name", builder.use("name")),
                        builder.entry("fields", builder.list_new(_member_type(builder))),
                        builder.entry("methods", builder.list_new(_member_type(builder))),
                        builder.entry("index", builder.list_new(_member_type(builder))),
                        builder.entry(
                            "artifact_id",
                            builder.option_none(builder.module_builder.builtin("types", "artifact_id_source")),
                        ),
                    ),
                ),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        _definition_staged(
                            builder,
                            builder.lower(builder.module_builder.as_(builder.use("object_type"), eval_type(builder))),
                        ),
                    ),
                ),
            ]
    target_builder.const_function(builder, out, kind + "_definition", "js." + kind, body(builder, *statements))


def _declaration_functions(builder, out):
    """The declarations as host functions: `global_function{name, type}` (a js global of type `type`),
    `variable_function{module, name, type}` (a module variable, declared) and `internal_function{module, name,
    parameters, type, body}` (a function compiled into the module); each yields the lowering wrapper over `js_global`
    naming the symbol, so a declaration is a host value, and an empty of that type (the place it names) inside a js
    body."""
    module_type = builder.field(builder.use("module_object"), "type")

    def wrap(name, type_):
        return target_builder.lower_wrapper(
            builder,
            builder.call(
                builder.field(builder.lower_use("type_stage"), "js_global_new"),
                builder.record(builder.entry("name", name), builder.entry("type", type_)),
            ),
        )

    target_builder.function_definition(
        builder,
        out,
        "js",
        "global_function",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("type", eval_type(builder))),
        builder.module_builder.eval_value(),
    )
    target_builder.function_implementation(
        builder,
        out,
        "global_function",
        body(builder, builder.return_(wrap(argument(builder, "name"), argument(builder, "type")))),
    )
    target_builder.function_definition(
        builder,
        out,
        "js",
        "variable_function",
        builder.record(
            builder.entry("module", module_type),
            builder.entry("name", string_type(builder)),
            builder.entry("type", eval_type(builder)),
        ),
        builder.module_builder.eval_value(),
    )
    target_builder.function_implementation(
        builder,
        out,
        "variable_function",
        body(
            builder,
            builder.let(
                "variable_name",
                builder.call_method(
                    builder.call_method(argument(builder, "module"), "module", builder.tuple()),
                    "variable",
                    argument(builder, "name"),
                ),
            ),
            builder.return_(wrap(builder.use("variable_name"), argument(builder, "type"))),
        ),
    )
    target_builder.function_definition(
        builder,
        out,
        "js",
        "internal_function",
        builder.record(
            builder.entry("module", module_type),
            builder.entry("name", string_type(builder)),
            builder.entry("parameters", builder.list_type(string_type(builder))),
            builder.entry("type", eval_type(builder)),
            builder.entry("body", builder.module_builder.types_expr()),
        ),
        builder.module_builder.eval_value(),
    )
    target_builder.function_module_throws(builder, "internal_function")
    target_builder.function_implementation(
        builder,
        out,
        "internal_function",
        body(
            builder,
            builder.let(
                "symbol",
                module_must(
                    builder,
                    builder.call_method(
                        builder.call_method(argument(builder, "module"), "module", builder.tuple()),
                        "function",
                        builder.record(
                            builder.entry("name", argument(builder, "name")),
                            builder.entry("parameters", argument(builder, "parameters")),
                            builder.entry("type", argument(builder, "type")),
                            builder.entry("body", argument(builder, "body")),
                        ),
                    ),
                ),
            ),
            builder.return_(wrap(builder.use("symbol"), argument(builder, "type"))),
        ),
    )
    # `host_function{parameters, return_type, throws}`: a function type from a host list of parameter types (`fn` takes
    # a tuple: this is for host code building signatures from lists, as a library building glue over a spec does);
    # `host_constructor` the same for a constructor's type.
    for host_name, object_name in [("host_function", "type_function"), ("host_constructor", "type_constructor")]:
        _host_callable(builder, out, host_name, object_name)
    target_builder.function_definition(
        builder,
        out,
        "js",
        "generated_function",
        builder.record(
            builder.entry("module", module_type),
            builder.entry("name", string_type(builder)),
            builder.entry("parameters", builder.list_type(string_type(builder))),
            builder.entry("type", eval_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("gen", builder.module_builder.eval_value()),
        ),
        builder.module_builder.eval_value(),
    )
    target_builder.function_module_throws(builder, "generated_function")
    target_builder.function_implementation(
        builder,
        out,
        "generated_function",
        body(
            builder,
            builder.let(
                "symbol",
                module_must(
                    builder,
                    builder.call_method(
                        builder.call_method(argument(builder, "module"), "module", builder.tuple()),
                        "function_generated",
                        builder.record(
                            builder.entry("name", argument(builder, "name")),
                            builder.entry("parameters", argument(builder, "parameters")),
                            builder.entry("type", argument(builder, "type")),
                            builder.entry("loc", argument(builder, "loc")),
                            builder.entry("gen", argument(builder, "gen")),
                        ),
                    ),
                ),
            ),
            builder.return_(wrap(builder.use("symbol"), argument(builder, "type"))),
        ),
    )


def module(builder):
    type_stage = []
    entries = []
    for byte in range(256):
        if byte == ord('"'):
            text = '\\"'
        elif byte == ord("\\"):
            text = "\\\\"
        elif byte == ord("\n"):
            text = "\\n"
        elif byte == ord("\r"):
            text = "\\r"
        elif byte == ord("\t"):
            text = "\\t"
        elif byte < 32 or byte == 127:
            text = "\\u%04x" % byte
        else:
            text = ""
        # keyed by the byte as `eval.str_utf8` yields it: signed, so the bytes of non-ASCII text are negative
        entries.append(builder.entry(str(byte if byte < 128 else byte - 256), builder.string(text)))
    escape_table = builder.map_new(string_type(builder), string_type(builder), *entries)
    type_stage.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, type_stage)
    type_stage.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    type_stage.append(builder.let("srcmap", builder.import_local("srcmap", source_map.FILE)))
    type_stage.append(builder.let("definer", builder.define()))
    type_stage.append(builder.option_type_let())
    define_interface(
        builder,
        type_stage,
        "aspect_js_type",
        builder.entry("tag", string_type(builder)),
        builder.entry("base", eval_type(builder)),
    )
    for interface_name in [
        "aspect_number",
        "aspect_bigint",
        "aspect_bool",
        "aspect_string",
        "aspect_null",
        "aspect_undefined",
        "aspect_void",
        "aspect_any",
    ]:
        define_interface(builder, type_stage, interface_name)
    for interface_name in ["aspect_function", "aspect_constructor"]:
        define_interface(
            builder,
            type_stage,
            interface_name,
            builder.entry("parameters", builder.list_type(eval_type(builder))),
            builder.entry("return_type", eval_type(builder)),
            builder.entry("throws", builder.call(builder.module_builder.types_option(), eval_type(builder))),
        )
    define_interface(
        builder,
        type_stage,
        "aspect_global",
        builder.entry("name", string_type(builder)),
        builder.entry("type", eval_type(builder)),
    )
    # A function dependency's cell: made when the dependency is declared, holding its unit (a `js_function`, as an
    # `eval.value`) once its body is compiled, or the body's compile errors; a body using the dependency records the
    # cell, so a dependency declared before it is implemented (mutual recursion) is found by the assembler.
    target_builder.dependency_cell(builder, type_stage, "js_dependency_cell", "js dependency cell")
    target_builder.define_record(
        builder,
        type_stage,
        "js_dependency_use",
        "js dependency use",
        [
            ("cell", target_builder.object_type(builder, "js_dependency_cell")),
            ("loc", target_builder.loc_type(builder)),
        ],
    )
    define_interface(
        builder,
        type_stage,
        "function_dependency_interface",
        *[builder.entry(field_name, field_type) for field_name, field_type in _function_dependency_fields(builder)],
    )
    define_interface(
        builder,
        type_stage,
        "aspect_data_dependency",
        *[builder.entry(field_name, field_type) for field_name, field_type in _data_dependency_fields(builder)],
    )
    define_interface(builder, type_stage, "aspect_array", builder.entry("element", eval_type(builder)))
    define_interface(builder, type_stage, "aspect_cursor", builder.entry("element", eval_type(builder)))
    define_interface(
        builder,
        type_stage,
        "aspect_record",
        builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
        builder.entry("elements", builder.list_type(eval_type(builder))),
        builder.entry("id", target_builder.unique_type(builder)),
        builder.entry("nominal", bool_type(builder)),
    )
    # A method value's form: a member call `recv.name(args)` or a wrapping function `js(recv)` (the numeric
    # conversions); the receiver is the value's expression either way.
    type_stage.append(builder.let("js_method_form", builder.call_method_no_argument(builder.use("definer"), "union")))
    for name, tag, fields in [
        ("js_method_form_dot", "dot", [("name", string_type(builder))]),
        ("js_method_form_wrap", "wrap", [("js", string_type(builder))]),
    ]:
        type_stage.append(
            builder.let(
                name,
                builder.call_method(
                    builder.use("js_method_form"),
                    "variant",
                    builder.record(
                        builder.entry("tag", builder.string(tag)),
                        builder.entry(
                            "type_ref",
                            builder.record(
                                *[builder.entry(field_name, field_type) for field_name, field_type in fields]
                            ),
                        ),
                    ),
                ),
            )
        )
    define_interface(
        builder,
        type_stage,
        "aspect_method",
        builder.entry("form", object_type(builder, "js_method_form")),
        builder.entry("signature", eval_type(builder)),
    )
    define_interface(
        builder,
        type_stage,
        "aspect_object",
        builder.entry("id", target_builder.unique_type(builder)),
        builder.entry("name", string_type(builder)),
    )
    define_interface(builder, type_stage, "aspect_union", builder.entry("variants", _variants_type(builder)))
    define_interface(
        builder,
        type_stage,
        "aspect_tagged",
        builder.entry("variants", _variants_type(builder)),
        builder.entry("id", target_builder.unique_type(builder)),
        builder.entry("nominal", bool_type(builder)),
    )
    define_interface(
        builder,
        type_stage,
        "aspect_variant",
        builder.entry("type", eval_type(builder)),
        builder.entry("key", builder.module_builder.types_constkey()),
    )
    define_interface(
        builder,
        type_stage,
        "aspect_method_reference",
        builder.entry("object", eval_type(builder)),
        builder.entry("name", string_type(builder)),
    )
    define_interface(
        builder,
        type_stage,
        "aspect_implementation",
        builder.entry("id", target_builder.unique_type(builder)),
        builder.entry("object", eval_type(builder)),
        builder.entry("inner", eval_type(builder)),
        builder.entry("methods", _members_type(builder)),
    )
    define_interface(builder, type_stage, "aspect_implementation_new", builder.entry("type", eval_type(builder)))
    define_interface(builder, type_stage, "js_instruction_interface")
    define_interface(builder, type_stage, "js_label_interface")
    define_interface(builder, type_stage, "js_module_interface")
    define_interface(builder, type_stage, "aspect_binding")
    define_interface(builder, type_stage, "aspect_throw")
    define_interface(builder, type_stage, "aspect_panic")
    define_object(
        builder,
        type_stage,
        "js_instruction",
        "js statement",
        builder.record(
            builder.entry("text", string_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("label", builder.call(builder.module_builder.types_option(), string_type(builder))),
        ),
    )
    define_object(
        builder,
        type_stage,
        "js_label",
        "js block label",
        builder.record(builder.entry("key", builder.types_jump_key()), builder.entry("name", string_type(builder))),
    )
    define_object(
        builder,
        type_stage,
        "js_code",
        "js code",
        builder.record(builder.entry("instructions", _instructions_type(builder))),
    )
    type_stage.append(
        builder.implement_interface(builder.use("js_code"), builder.module_builder.builtin("eval", "code_dyn"))
    )
    method(
        builder,
        type_stage,
        "js_code",
        "instructions",
        builder.tuple(),
        _instructions_type(builder),
        inner_field(builder, "instructions"),
    )
    define_object(
        builder,
        type_stage,
        "js_value",
        "js value",
        builder.record(
            builder.entry("type", eval_type(builder)),
            builder.entry("expr", string_type(builder)),
            builder.entry("temp", bool_type(builder)),
            builder.entry("place", bool_type(builder)),
        ),
    )
    type_stage.append(
        builder.implement_interface(
            builder.use("js_value"),
            builder.field(builder.use("values"), "retag"),
            builder.entry(
                "retag",
                _js_value(
                    builder,
                    builder.use("arg"),
                    inner_field(builder, "expr"),
                    inner_field(builder, "temp"),
                    inner_field(builder, "place"),
                ),
            ),
        )
    )
    # Module text: the lines and, parallel, the source location each maps to (none for text with no source
    # location; the frame is resolved when the application renders). Two primitive lists: text of any size exports
    # as a few artifacts.
    target_builder.define_record(
        builder,
        type_stage,
        "js_text",
        "js module text",
        [
            ("lines", builder.list_type(string_type(builder))),
            ("locations", builder.list_type(_loc_option_type(builder))),
        ],
    )
    # (statements: a call is a value-free line, usable as a conditional's body)
    type_stage.append(
        builder.method_implementation(
            builder.use("js_text"),
            "add",
            builder.record(
                builder.entry("text", string_type(builder)), builder.entry("loc", _loc_option_type(builder))
            ),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    push(builder, inner_field(builder, "lines"), argument(builder, "text")),
                    push(builder, inner_field(builder, "locations"), argument(builder, "loc")),
                )
            ),
        )
    )
    type_stage.append(
        builder.method_implementation(
            builder.use("js_text"),
            "add_all",
            object_type(builder, "js_text"),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.foreach(
                        builder.call_method(builder.use("arg"), "lines", builder.tuple()),
                        "line",
                        push(builder, inner_field(builder, "lines"), builder.use("line")),
                    ),
                    builder.foreach(
                        builder.call_method(builder.use("arg"), "locations", builder.tuple()),
                        "location",
                        push(builder, inner_field(builder, "locations"), builder.use("location")),
                    ),
                )
            ),
        )
    )
    # A compiled function (a unit): its text (lines and locations), with `needs` (a `js_needs`, as an `eval.value`)
    # from the builder it was compiled in.
    target_builder.define_record(
        builder,
        type_stage,
        "js_function",
        "js function",
        [
            ("symbol", string_type(builder)),
            ("name", string_type(builder)),
            ("text", object_type(builder, "js_text")),
            ("needs", builder.module_builder.eval_value()),
        ],
    )
    # What a unit needs, shared with its builder's lists: the builder's units, its module statements (declared
    # variables) and the dependency cells it uses. Plain data: a dependency exports it with its unit.
    define_object(
        builder,
        type_stage,
        "js_needs",
        "js needs",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("funcs", builder.list_type(object_type(builder, "js_function"))),
            builder.entry("statements", object_type(builder, "js_text")),
            builder.entry("uses", builder.list_type(object_type(builder, "js_dependency_use"))),
        ),
    )
    for field, field_type in [
        ("id", target_builder.unique_type(builder)),
        ("funcs", builder.list_type(object_type(builder, "js_function"))),
        ("statements", object_type(builder, "js_text")),
        ("uses", builder.list_type(object_type(builder, "js_dependency_use"))),
    ]:
        accessor(builder, type_stage, "js_needs", field, field_type)
    # `js_needs.gather`: the needs closure (target_builder.needs_gather); a dependency used but never implemented fails
    # it.
    target_builder.needs_gather(builder, type_stage, "js_needs", "js_function", "js")
    # A `js_module` is a function builder (what a function body compiles into: its counters, labels, and the items it
    # needs) and, for the one made by `js()`, the assembler of the application: `render` collects the units reachable
    # from its `funcs` through their needs and renders them with the module's statements and exports.
    define_object(
        builder,
        type_stage,
        "js_module",
        "js module",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("counter", int_type(builder)),
            builder.entry("xx", builder.call(builder.module_builder.types_option(), builder.types_expr_context())),
            builder.entry("funcs", builder.list_type(object_type(builder, "js_function"))),
            builder.entry("statements", object_type(builder, "js_text")),
            builder.entry("exports", builder.list_type(string_type(builder))),
            builder.entry("frames", builder.field(builder.use("srcmap"), "table_type")),
            builder.entry("labels", builder.list_type(object_type(builder, "js_label"))),
            builder.entry("uses", builder.list_type(object_type(builder, "js_dependency_use"))),
        ),
    )
    # `id`: the function compile this context stands for (its builder's identity).
    define_object(
        builder, type_stage, "js_target", "js target", builder.record(builder.entry("module", _js_module_type(builder)))
    )
    define_object(
        builder,
        type_stage,
        "js_binding",
        "js binding",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("type", eval_type(builder))),
    )
    # the same variable as a parameter slot of another type (values.atz's `retag_slot`: a borrow parameter's slot
    # viewed as its reference type's)
    type_stage.append(
        builder.implement_interface(
            builder.use("js_binding"),
            builder.field(builder.use("values"), "retag_slot"),
            builder.entry(
                "retag_slot",
                construct(
                    builder,
                    "js_binding",
                    builder.entry("name", inner_field(builder, "name")),
                    builder.entry("type", builder.use("arg")),
                ),
            ),
        )
    )
    for object_name, description in [
        ("type_number", "js number type"),
        ("type_bigint", "js bigint type"),
        ("type_bool", "js bool type"),
        ("type_string", "js string type"),
        ("type_null", "js null type"),
        ("type_undefined", "js undefined type"),
        ("type_void", "js void type"),
        ("type_any", "js any type"),
    ]:
        define_object(builder, type_stage, object_name, description, builder.tuple())
    for object_name, description in [
        ("type_function", "js function type"),
        ("type_constructor", "js constructor type"),
    ]:
        define_object(
            builder,
            type_stage,
            object_name,
            description,
            builder.record(
                builder.entry("parameters", builder.list_type(eval_type(builder))),
                builder.entry("return_type", eval_type(builder)),
                builder.entry("throws", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            ),
        )
    define_object(
        builder,
        type_stage,
        "js_global",
        "js global",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("type", eval_type(builder))),
    )
    define_object(
        builder, type_stage, "type_array", "js array type", builder.record(builder.entry("element", eval_type(builder)))
    )
    define_object(
        builder,
        type_stage,
        "type_cursor",
        "js array cursor type",
        builder.record(builder.entry("element", eval_type(builder))),
    )
    define_object(
        builder,
        type_stage,
        "type_record",
        "js record type",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("named", builder.call(builder.module_builder.types_option(), string_type(builder))),
            builder.entry("implemented", bool_type(builder)),
            builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
            builder.entry("elements", builder.list_type(eval_type(builder))),
        ),
    )
    define_object(
        builder,
        type_stage,
        "type_method",
        "js method type",
        builder.record(
            builder.entry("form", object_type(builder, "js_method_form")),
            builder.entry("signature", eval_type(builder)),
        ),
    )
    define_object(
        builder,
        type_stage,
        "type_object",
        "js object type",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("fields", _members_type(builder)),
            builder.entry("methods", _members_type(builder)),
            builder.entry("index", _members_type(builder)),
            builder.entry("artifact_id", _artifact_id_option_type(builder)),
        ),
    )
    define_object(builder, type_stage, "type_object_exporter", "js object type exporter", builder.tuple())
    define_object(
        builder,
        type_stage,
        "type_union",
        "js union type",
        builder.record(builder.entry("variants", _variants_type(builder))),
    )
    define_object(
        builder,
        type_stage,
        "type_tagged",
        "js tagged union type",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("named", builder.call(builder.module_builder.types_option(), string_type(builder))),
            builder.entry("implemented", bool_type(builder)),
            builder.entry("variants", _variants_type(builder)),
        ),
    )
    define_object(
        builder,
        type_stage,
        "type_variant",
        "js variant constructor",
        builder.record(
            builder.entry("type", eval_type(builder)),
            builder.entry("key", builder.module_builder.types_constkey()),
            builder.entry("index", int_type(builder)),
            builder.entry("payload", eval_type(builder)),
        ),
    )
    define_object(
        builder,
        type_stage,
        "type_method_reference",
        "js method reference",
        builder.record(
            builder.entry("object", eval_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("signature", eval_type(builder)),
        ),
    )
    define_object(
        builder,
        type_stage,
        "type_implementation",
        "js implementation type",
        builder.record(
            builder.entry("id", target_builder.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("object", eval_type(builder)),
            builder.entry("inner", eval_type(builder)),
            builder.entry("methods", _members_type(builder)),
        ),
    )
    define_object(
        builder,
        type_stage,
        "type_implementation_new",
        "js implementation constructor",
        builder.record(builder.entry("type", eval_type(builder))),
    )
    define_object(builder, type_stage, "js_throw", "js throw", builder.tuple())
    define_object(builder, type_stage, "js_panic", "js panic", builder.tuple())
    target_builder.define_empty_binding(builder, type_stage, "js_empty_binding", "js empty value binding")

    _function_definition(builder, type_stage, "host_instructions", code_type(builder), _instructions_type(builder))
    _function_definition(builder, type_stage, "host_code", _instructions_type(builder), code_type(builder))
    _function_definition(builder, type_stage, "host_resolve", _instructions_type(builder), _instructions_type(builder))
    type_stage.append(
        builder.let("host_append_definition", builder.define_function(builder.use("definer"), "js.host_append"))
    )
    type_stage.append(builder.let("host_append", builder.field(builder.use("host_append_definition"), "func")))
    builder.function_signatures["host_append"] = [
        builder.record(builder.entry("out", _instructions_type(builder)), builder.entry("code", code_type(builder))),
        builder.option_type_none(),
        builder.option_type_none(),
    ]
    _function_definition(
        builder,
        type_stage,
        "host_is_js",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        builder.module_builder.types_bool(),
    )
    _function_definition(
        builder,
        type_stage,
        "host_constant_string",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        string_type(builder),
    )
    _function_definition(builder, type_stage, "host_string_literal", string_type(builder), string_type(builder))

    function_implementation(
        builder,
        type_stage,
        "host_instructions",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "code",
                    None,
                    builder.entry("none", _instructions_new(builder)),
                    builder.entry(
                        "target",
                        builder.match_eresult(
                            builder.call_method(builder.use("code"), "cast", lowered_object_type(builder, "js_code")),
                            "code_object",
                            builder.call_method(builder.use("code_object"), "instructions", builder.tuple()),
                            builder.module_builder.panic(builder.string("js: code belongs to another target")),
                        ),
                    ),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        type_stage,
        "host_code",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct_with(
                        builder, "js_code", builder.record(builder.entry("instructions", builder.use("arg")))
                    ),
                    code_type(builder),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        type_stage,
        "host_append",
        body(
            builder,
            builder.foreach(
                host_call(builder, "host_instructions", argument(builder, "code")),
                "instruction",
                push(builder, argument(builder, "out"), builder.use("instruction")),
            ),
        ),
    )
    # A region's statements laid out: each landing wraps everything before it in the region in its labeled block. The
    # block's returns all come after the region's start, so a block opening there encloses them; blocks landing later
    # enclose the earlier ones.
    function_implementation(
        builder,
        type_stage,
        "host_resolve",
        body(
            builder,
            _cell(builder, "out", _instructions_new(builder)),
            builder.foreach(
                builder.use("arg"),
                "instruction",
                builder.match_of(
                    builder.call_method(builder.use("instruction"), "label", builder.tuple()),
                    "label",
                    None,
                    builder.entry(
                        "some",
                        builder.sequence(
                            builder.let("wrapped", _instructions_new(builder)),
                            push(
                                builder,
                                builder.use("wrapped"),
                                _instruction(
                                    builder,
                                    builder.concatenate(builder.use("label"), builder.string(": {")),
                                    builder.call_method(builder.use("instruction"), "loc", builder.tuple()),
                                ),
                            ),
                            builder.foreach(
                                _cell_value(builder, "out"),
                                "inner",
                                push(
                                    builder,
                                    builder.use("wrapped"),
                                    _instruction(
                                        builder,
                                        builder.concatenate(
                                            builder.string("  "),
                                            builder.call_method(builder.use("inner"), "text", builder.tuple()),
                                        ),
                                        builder.call_method(builder.use("inner"), "loc", builder.tuple()),
                                    ),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("wrapped"),
                                _instruction(
                                    builder,
                                    builder.call_method(builder.use("instruction"), "text", builder.tuple()),
                                    builder.call_method(builder.use("instruction"), "loc", builder.tuple()),
                                ),
                            ),
                            builder.module_builder.set(_cell_value(builder, "out"), builder.use("wrapped")),
                        ),
                    ),
                    builder.entry("none", push(builder, _cell_value(builder, "out"), builder.use("instruction"))),
                ),
            ),
            builder.return_(_cell_value(builder, "out")),
        ),
    )
    function_implementation(
        builder,
        type_stage,
        "host_is_js",
        body(
            builder,
            builder.return_(
                builder.if_else(
                    code_value_has_value(builder, argument(builder, "cv")),
                    has_aspect(
                        builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")), "aspect_js_type"
                    ),
                    builder.boolean(False),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        type_stage,
        "host_constant_string",
        body(
            builder,
            builder.let(
                "string_aspect",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, argument(builder, "cv")),
                    builder.module_builder.eval_aspect_string_const(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("string_aspect"), "is_some")),
                builder.module_builder.panic(builder.string("js: expected a constant string")),
            ),
            builder.return_(
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_string_const(),
                    "get",
                    builder.field(builder.use("string_aspect"), "value"),
                    code_value_value(builder, argument(builder, "cv")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        type_stage,
        "host_string_literal",
        body(
            builder,
            builder.let("table", escape_table),
            builder.let("out", builder.list_new(builder.module_builder.types_byte())),
            _push_utf8(builder, builder.use("out"), builder.string('"')),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "byte",
                builder.sequence(
                    builder.let(
                        "escape",
                        builder.call_method(
                            builder.use("table"),
                            "get",
                            to_string(builder, builder.module_builder.as_(builder.use("byte"), int_type(builder))),
                        ),
                    ),
                    builder.if_else(
                        builder.equal(builder.use("escape"), builder.string("")),
                        push(builder, builder.use("out"), builder.use("byte")),
                        _push_utf8(builder, builder.use("out"), builder.use("escape")),
                    ),
                ),
            ),
            _push_utf8(builder, builder.use("out"), builder.string('"')),
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("out")),
                    "__string",
                    None,
                    builder.entry("some", builder.use("__string")),
                    builder.entry(
                        "none", builder.module_builder.panic(builder.string("js: string literal is not valid UTF-8"))
                    ),
                )
            ),
        ),
    )

    accessor(builder, type_stage, "js_instruction", "text", string_type(builder))
    accessor(builder, type_stage, "js_instruction", "loc", loc_type(builder))
    accessor(
        builder,
        type_stage,
        "js_instruction",
        "label",
        builder.call(builder.module_builder.types_option(), string_type(builder)),
    )
    accessor(builder, type_stage, "js_label", "key", builder.types_jump_key())
    accessor(builder, type_stage, "js_label", "name", string_type(builder))
    accessor(builder, type_stage, "js_value", "expr", string_type(builder))
    accessor(builder, type_stage, "js_value", "type", eval_type(builder))
    accessor(builder, type_stage, "js_value", "temp", bool_type(builder))
    accessor(builder, type_stage, "js_value", "place", bool_type(builder))
    type_stage.append(
        builder.implement_interface(
            builder.use("js_value"),
            builder.module_builder.eval_value(),
            builder.entry("type", inner_field(builder, "type")),
            builder.entry("artifact_exporter", target_builder.artifact_exporter_implementation(builder, "js_value")),
        )
    )
    accessor(builder, type_stage, "js_target", "module", _js_module_type(builder))
    accessor(builder, type_stage, "js_module", "id", target_builder.unique_type(builder))
    accessor(builder, type_stage, "js_module", "funcs", builder.list_type(object_type(builder, "js_function")))
    accessor(builder, type_stage, "js_module", "statements", object_type(builder, "js_text"))
    accessor(builder, type_stage, "js_module", "uses", builder.list_type(object_type(builder, "js_dependency_use")))
    target_builder.builder_child(
        builder, type_stage, "js_module", lambda identity: _module_new_statements(builder, identity)
    )
    # `needs()`: this builder's items as a unit's needs (the same lists).
    method(
        builder,
        type_stage,
        "js_module",
        "needs",
        builder.tuple(),
        object_type(builder, "js_needs"),
        construct(
            builder,
            "js_needs",
            builder.entry("id", inner_field(builder, "id")),
            builder.entry("funcs", inner_field(builder, "funcs")),
            builder.entry("statements", inner_field(builder, "statements")),
            builder.entry("uses", inner_field(builder, "uses")),
        ),
    )
    target_builder.use_cell_method(builder, type_stage, "js_module", "js_dependency_cell", "js_dependency_use")
    accessor(builder, type_stage, "js_binding", "name", string_type(builder))
    type_stage.append(
        builder.implement_interface(builder.use("js_binding"), builder.module_builder.eval_binding_slot())
    )
    for marked_object in ["js_instruction", "js_label", "js_module"]:
        marker_type(
            builder,
            type_stage,
            marked_object,
            marked_object,
            marked_object + "_interface",
            builder.aspect_dispatch(lower_use(builder, marked_object + "_interface_id")),
        )
        type_stage.append(
            builder.implement_interface(builder.use(marked_object), object_type(builder, marked_object + "_interface"))
        )
    type_stage.append(
        builder.implement_interface(
            builder.use("js_binding"),
            builder.module_builder.eval_binding(),
            builder.entry(
                "use",
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        argument(builder, "code"),
                        _js_value(builder, inner_field(builder, "type"), inner_field(builder, "name"), place=True),
                    ),
                ),
            ),
            builder.entry("drop", binding_drop_body(builder)),
            builder.entry("fork", outer(builder)),
            builder.entry("merge", builder.eresult_ok(builder.module_builder.eval_binding(), outer(builder))),
        )
    )

    method(
        builder,
        type_stage,
        "js_module",
        "xx",
        builder.tuple(),
        builder.types_expr_context(),
        inner_field(builder, "xx", "value"),
    )
    type_stage.append(
        builder.method_implementation(
            builder.use("js_module"),
            "set_xx",
            builder.types_expr_context(),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.module_builder.set(
                    inner_field(builder, "xx"), builder.option_some(builder.types_expr_context(), builder.use("arg"))
                )
            ),
        )
    )
    method(
        builder,
        type_stage,
        "js_module",
        "fresh",
        builder.tuple(),
        string_type(builder),
        builder.sequence(
            builder.let("counter", inner_field(builder, "counter")),
            builder.increment(inner_field(builder, "counter")),
            builder.return_(builder.concatenate(builder.string("$"), to_string(builder, builder.use("counter")))),
        ),
    )
    # The label of a block's jump key: minted on the first exit or landing that names it.
    method(
        builder,
        type_stage,
        "js_module",
        "label_of",
        builder.types_jump_key(),
        string_type(builder),
        body(
            builder,
            builder.foreach(
                inner_field(builder, "labels"),
                "label",
                builder.if_only(
                    builder.equal(
                        builder.call_method(builder.use("label"), "key", builder.tuple()), builder.use("arg")
                    ),
                    return_method(builder, builder.call_method(builder.use("label"), "name", builder.tuple())),
                ),
            ),
            builder.let("counter", inner_field(builder, "counter")),
            builder.increment(inner_field(builder, "counter")),
            builder.let("name", builder.concatenate(builder.string("$L"), to_string(builder, builder.use("counter")))),
            push(
                builder,
                inner_field(builder, "labels"),
                construct(
                    builder,
                    "js_label",
                    builder.entry("key", builder.use("arg")),
                    builder.entry("name", builder.use("name")),
                ),
            ),
            builder.return_(builder.use("name")),
        ),
    )
    # A label no jump key names: a block the target places itself (a try's join).
    method(
        builder,
        type_stage,
        "js_module",
        "label_fresh",
        builder.tuple(),
        string_type(builder),
        builder.sequence(
            builder.let("counter", inner_field(builder, "counter")),
            builder.increment(inner_field(builder, "counter")),
            builder.return_(builder.concatenate(builder.string("$L"), to_string(builder, builder.use("counter")))),
        ),
    )
    # A name unique in this builder and across every compile, from a hint: `<hint>$<this builder's identity>$<counter>`
    # (the hint only makes the output readable); the module's whole text runs in a function scope, so no name
    # reaches the page.
    method(
        builder,
        type_stage,
        "js_module",
        "mint",
        string_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let("counter", inner_field(builder, "counter")),
            builder.increment(inner_field(builder, "counter")),
            builder.return_(
                builder.concatenate(
                    _symbol_of(builder, builder.use("arg"), inner_field(builder, "id")),
                    builder.string("$"),
                    to_string(builder, builder.use("counter")),
                )
            ),
        ),
    )
    # `context({parameters, exception_type, loc})`: the expression context a function body is compiled in: a scope
    # binding each parameter through its type's `initial_bind` over the parameter's variable (a `js_binding` slot: a
    # borrow parameter is the memory library's tracked binding, a js type's its variable), this module as the target,
    # the function's exception type. Every parameter is bound before any failure leaves: the errors of all of them.
    method(
        builder,
        type_stage,
        "js_module",
        "context",
        builder.record(
            builder.entry("parameters", _parameters_type(builder)),
            builder.entry("exception_type", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            builder.entry("loc", loc_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), builder.types_expr_context()),
        body(
            builder,
            builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
            builder.let(
                "target",
                builder.module_builder.as_(
                    construct(builder, "js_target", builder.entry("module", outer(builder))),
                    builder.module_builder.eval_target(),
                ),
            ),
            builder.let(
                "parameter_context",
                builder.call(
                    builder.eval_builtin("expr_context"),
                    builder.record(
                        builder.entry(
                            "scope",
                            builder.call(
                                builder.eval_builtin("scope"),
                                builder.record(
                                    builder.entry("vx", builder.use("vx")),
                                    builder.entry(
                                        "entries",
                                        builder.map_new(
                                            builder.module_builder.types_constkey(),
                                            builder.module_builder.eval_binding(),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.entry("target", builder.use("target")),
                        builder.entry("vx", builder.use("vx")),
                        builder.entry("exception_type", argument(builder, "exception_type")),
                    ),
                ),
            ),
            builder.let(
                "entries",
                builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_binding()),
            ),
            target_builder.gather_let(builder, "__parameter_collector"),
            builder.foreach(
                argument(builder, "parameters"),
                "parameter",
                builder.module_builder.labeled(
                    "__parameter_label",
                    builder.sequence(
                        builder.let(
                            "parameter_initial_bind",
                            aspect_lookup(
                                builder,
                                builder.use("parameter_context"),
                                builder.field(builder.use("parameter"), "type"),
                                builder.module_builder.eval_aspect_initial_bind(),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(builder.field(builder.use("parameter_initial_bind"), "is_some")),
                            target_builder.fail_collect(
                                builder,
                                "__parameter_collector",
                                builder.module_builder.return_label("__parameter_label"),
                            )(
                                builder.concatenate(
                                    builder.string("js: "),
                                    type_description(builder, builder.field(builder.use("parameter"), "type")),
                                    builder.string(" cannot be a parameter"),
                                )
                            ),
                        ),
                        builder.call_method(
                            builder.use("entries"),
                            "put",
                            builder.tuple(
                                builder.field(builder.use("parameter"), "name"),
                                target_builder.unwrap_or(
                                    builder,
                                    interface_call(
                                        builder,
                                        builder.module_builder.eval_aspect_initial_bind(),
                                        "initial_bind",
                                        builder.field(builder.use("parameter_initial_bind"), "value"),
                                        builder.record(
                                            builder.entry("xx", builder.use("parameter_context")),
                                            builder.entry("loc", argument(builder, "loc")),
                                            builder.entry(
                                                "slot",
                                                construct(
                                                    builder,
                                                    "js_binding",
                                                    builder.entry(
                                                        "name", builder.field(builder.use("parameter"), "name")
                                                    ),
                                                    builder.entry(
                                                        "type", builder.field(builder.use("parameter"), "type")
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    target_builder.fail_collect(
                                        builder,
                                        "__parameter_collector",
                                        builder.module_builder.return_label("__parameter_label"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            target_builder.fail_gathered(
                builder,
                "__parameter_collector",
                target_builder.fail_eresult(builder, builder.types_expr_context(), argument(builder, "loc")),
            ),
            builder.let(
                "scope",
                builder.call(
                    builder.eval_builtin("scope_nested"),
                    builder.record(
                        builder.entry("xx", builder.use("parameter_context")),
                        builder.entry("entries", builder.use("entries")),
                    ),
                ),
            ),
            builder.return_(
                builder.eresult_ok(
                    builder.types_expr_context(),
                    builder.call(
                        builder.eval_builtin("expr_context"),
                        builder.record(
                            builder.entry("scope", builder.use("scope")),
                            builder.entry("target", builder.use("target")),
                            builder.entry("vx", builder.use("vx")),
                            builder.entry("exception_type", argument(builder, "exception_type")),
                        ),
                    ),
                )
            ),
        ),
    )
    method(
        builder,
        type_stage,
        "js_module",
        "compile_body",
        builder.record(
            builder.entry("parameters", _parameters_type(builder)),
            builder.entry("exception_type", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            builder.entry("body", builder.module_builder.types_expr()),
        ),
        eresult_code_value_type(builder),
        body(
            builder,
            builder.let(
                "context",
                unwrap_method(
                    builder,
                    builder.call_method(
                        outer(builder),
                        "context",
                        builder.record(
                            builder.entry("parameters", argument(builder, "parameters")),
                            builder.entry("exception_type", argument(builder, "exception_type")),
                            builder.entry(
                                "loc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))
                            ),
                        ),
                    ),
                    code_value_type(builder),
                ),
            ),
            builder.let(
                "result",
                unwrap_code_value_method(
                    builder,
                    builder.call(
                        builder.module_builder.eval_const_eval_function(),
                        builder.record(
                            builder.entry("xx", builder.use("context")),
                            builder.entry("staged", argument(builder, "body")),
                        ),
                    ),
                ),
            ),
            target_builder.function_result_check(
                builder,
                builder.use("context"),
                builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body")),
                builder.use("result"),
                lambda errors: return_method(builder, builder.eresult_errors(code_value_type(builder), errors)),
            ),
            builder.return_(ok_code_value(builder, builder.use("result"))),
        ),
    )
    # `function({name, parameters, type, body})`: a function minted from `name`, compiled from its staged body
    # (`func_at`) in a builder of its own (its needs are the unit's), its unit taken into this builder's.
    method(
        builder,
        type_stage,
        "js_module",
        "function",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("parameters", builder.list_type(string_type(builder))),
            builder.entry("type", eval_type(builder)),
            builder.entry("body", builder.module_builder.types_expr()),
        ),
        eresult_string_type(builder),
        body(
            builder,
            builder.let("child", builder.call_method(outer(builder), "child", target_builder.fresh_unique(builder))),
            builder.let(
                "result",
                builder.call_method(
                    builder.use("child"),
                    "func_at",
                    builder.record(
                        builder.entry("sym", builder.call_method(outer(builder), "mint", argument(builder, "name"))),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("parameters", argument(builder, "parameters")),
                        builder.entry("type", argument(builder, "type")),
                        builder.entry("body", argument(builder, "body")),
                    ),
                ),
            ),
            builder.foreach(
                builder.call_method(builder.use("child"), "funcs", builder.tuple()),
                "unit",
                push(builder, inner_field(builder, "funcs"), builder.use("unit")),
            ),
            builder.return_(builder.use("result")),
        ),
    )
    # `func_at({sym, name, parameters, type, body})`: the function `sym` (minted from `name`) compiled from its staged
    # body.
    method(
        builder,
        type_stage,
        "js_module",
        "func_at",
        builder.record(
            builder.entry("sym", string_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("parameters", builder.list_type(string_type(builder))),
            builder.entry("type", eval_type(builder)),
            builder.entry("body", builder.module_builder.types_expr()),
        ),
        eresult_string_type(builder),
        body(
            builder,
            builder.let("function_location", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
            builder.let("module_context", inner_field(builder, "xx", "value")),
            builder.let(
                "parameters",
                builder.call_method(
                    outer(builder),
                    "typed_parameters",
                    builder.record(
                        builder.entry("parameters", argument(builder, "parameters")),
                        builder.entry("type", argument(builder, "type")),
                    ),
                ),
            ),
            builder.let(
                "result",
                unwrap_method(
                    builder,
                    builder.call_method(
                        outer(builder),
                        "compile_body",
                        builder.record(
                            builder.entry("parameters", builder.use("parameters")),
                            builder.entry(
                                "exception_type",
                                aspect_call(
                                    builder,
                                    builder.use("module_context"),
                                    argument(builder, "type"),
                                    "aspect_function",
                                    "throws",
                                ),
                            ),
                            builder.entry("body", argument(builder, "body")),
                        ),
                    ),
                    string_type(builder),
                ),
            ),
            builder.return_(
                builder.call_method(
                    outer(builder),
                    "function_of",
                    builder.record(
                        builder.entry("symbol", argument(builder, "sym")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("parameters", argument(builder, "parameters")),
                        builder.entry("type", argument(builder, "type")),
                        builder.entry("loc", builder.use("function_location")),
                        builder.entry("result", builder.use("result")),
                    ),
                )
            ),
        ),
    )
    # `typed_parameters({parameters, type})`: the parameter names paired with the function type's parameter types.
    method(
        builder,
        type_stage,
        "js_module",
        "typed_parameters",
        builder.record(
            builder.entry("parameters", builder.list_type(string_type(builder))),
            builder.entry("type", eval_type(builder)),
        ),
        _parameters_type(builder),
        builder.sequence(
            builder.let("module_context", inner_field(builder, "xx", "value")),
            builder.let(
                "parameter_types",
                aspect_call(
                    builder, builder.use("module_context"), argument(builder, "type"), "aspect_function", "parameters"
                ),
            ),
            builder.let("parameters", builder.list_new(_parameter_type(builder))),
            builder.let("parameter_index", builder.record(builder.entry("value", builder.int_of(0)))),
            builder.foreach(
                argument(builder, "parameters"),
                "parameter_name",
                builder.sequence(
                    push(
                        builder,
                        builder.use("parameters"),
                        builder.record(
                            builder.entry("name", builder.use("parameter_name")),
                            builder.entry(
                                "type",
                                builder.call_method(
                                    builder.use("parameter_types"),
                                    "get",
                                    builder.field(builder.use("parameter_index"), "value"),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("parameter_index"), "value")),
                ),
            ),
            builder.return_(builder.use("parameters")),
        ),
    )
    # `function_generated({name, parameters, type, loc, gen})`: a function whose body the callable `gen` makes from its
    # parameters: `gen` is called (its function aspect, in the function's context) with the parameters as one tuple code
    # value (each the value a reference to the parameter yields in that context: its binding's use) and yields the
    # body's code value, which the function returns as `function` returns a body's.
    method(
        builder,
        type_stage,
        "js_module",
        "function_generated",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("parameters", builder.list_type(string_type(builder))),
            builder.entry("type", eval_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("gen", builder.module_builder.eval_value()),
        ),
        eresult_string_type(builder),
        body(
            builder,
            builder.let("child", builder.call_method(outer(builder), "child", target_builder.fresh_unique(builder))),
            builder.let("module_context", inner_field(builder, "xx", "value")),
            builder.let(
                "parameters",
                builder.call_method(
                    builder.use("child"),
                    "typed_parameters",
                    builder.record(
                        builder.entry("parameters", argument(builder, "parameters")),
                        builder.entry("type", argument(builder, "type")),
                    ),
                ),
            ),
            builder.let(
                "context",
                unwrap_method(
                    builder,
                    builder.call_method(
                        builder.use("child"),
                        "context",
                        builder.record(
                            builder.entry("parameters", builder.use("parameters")),
                            builder.entry(
                                "exception_type",
                                aspect_call(
                                    builder,
                                    builder.use("module_context"),
                                    argument(builder, "type"),
                                    "aspect_function",
                                    "throws",
                                ),
                            ),
                            builder.entry("loc", argument(builder, "loc")),
                        ),
                    ),
                    string_type(builder),
                ),
            ),
            # each parameter as a reference to it in the function's context yields it (`eval.const_eval` of a staged
            # `scope_use` of its name: the scope entry's binding used through the entry's setter, the path a
            # variable reference in a compiled body takes), so a borrow parameter reaches `gen` tracked
            builder.let("parameter_parts", target_builder.parts_new(builder)),
            count_let(builder, "parameter_index"),
            builder.foreach(
                builder.use("parameters"),
                "parameter",
                builder.sequence(
                    builder.call_method(
                        builder.use("parameter_parts"),
                        "put",
                        builder.tuple(
                            target_builder.index_key(builder, builder.field(builder.use("parameter_index"), "value")),
                            const_eval_in(
                                builder,
                                builder.use("context"),
                                argument(builder, "loc"),
                                builder.stage(
                                    builder.module_builder.scope_use_key(
                                        builder.lower(builder.field(builder.use("parameter"), "name"))
                                    )
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("parameter_index"), "value")),
                ),
            ),
            builder.let(
                "parameter_tuple",
                interface_call(
                    builder,
                    builder.module_builder.eval_target(),
                    "record",
                    builder.module_builder.as_(
                        construct(builder, "js_target", builder.entry("module", builder.use("child"))),
                        builder.module_builder.eval_target(),
                    ),
                    builder.record(
                        builder.entry("xx", builder.use("context")),
                        builder.entry("loc", argument(builder, "loc")),
                        builder.entry("code", code_none(builder, argument(builder, "loc"))),
                        builder.entry("fields", builder.use("parameter_parts")),
                    ),
                ),
            ),
            builder.let(
                "result",
                unwrap_method(
                    builder,
                    interface_call(
                        builder,
                        aspect_interface(builder, "function"),
                        "call",
                        aspect_of_type(
                            builder,
                            builder.use("context"),
                            target_builder.value_type(builder, argument(builder, "gen")),
                            aspect_interface(builder, "function"),
                        ),
                        builder.record(
                            builder.entry("xx", builder.use("context")),
                            builder.entry("loc", argument(builder, "loc")),
                            builder.entry(
                                "function",
                                code_value_of(
                                    builder, code_none(builder, argument(builder, "loc")), argument(builder, "gen")
                                ),
                            ),
                            builder.entry("argument", builder.use("parameter_tuple")),
                        ),
                    ),
                    string_type(builder),
                ),
            ),
            target_builder.function_result_check(
                builder,
                builder.use("context"),
                argument(builder, "loc"),
                builder.use("result"),
                lambda errors: return_method(builder, builder.eresult_errors(string_type(builder), errors)),
            ),
            builder.let(
                "__function_result",
                builder.call_method(
                    builder.use("child"),
                    "function_of",
                    builder.record(
                        builder.entry("symbol", builder.call_method(outer(builder), "mint", argument(builder, "name"))),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("parameters", argument(builder, "parameters")),
                        builder.entry("type", argument(builder, "type")),
                        builder.entry("loc", argument(builder, "loc")),
                        builder.entry("result", builder.use("result")),
                    ),
                ),
            ),
            builder.foreach(
                builder.call_method(builder.use("child"), "funcs", builder.tuple()),
                "unit",
                push(builder, inner_field(builder, "funcs"), builder.use("unit")),
            ),
            builder.return_(builder.use("__function_result")),
        ),
    )
    # `function_of({symbol, name, parameters, type, loc, result})`: the function `symbol` (minted from `name`) over
    # `parameters` from its body's code value `result`: a result converted to the return type carries the body's code;
    # otherwise the body's code is all.
    method(
        builder,
        type_stage,
        "js_module",
        "function_of",
        builder.record(
            builder.entry("symbol", string_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("parameters", builder.list_type(string_type(builder))),
            builder.entry("type", eval_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("result", code_value_type(builder)),
        ),
        eresult_string_type(builder),
        body(
            builder,
            builder.let("function_name", argument(builder, "symbol")),
            builder.let("function_location", argument(builder, "loc")),
            builder.let("module_context", inner_field(builder, "xx", "value")),
            builder.let(
                "return_type",
                aspect_call(
                    builder, builder.use("module_context"), argument(builder, "type"), "aspect_function", "return_type"
                ),
            ),
            builder.let("result", argument(builder, "result")),
            builder.let("out", _instructions_new(builder)),
            builder.let(
                "returns",
                and_bool(
                    builder,
                    builder.not_(code_value_ended(builder, builder.use("result"))),
                    builder.not_(
                        has_aspect(builder, builder.use("module_context"), builder.use("return_type"), "aspect_void")
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.use("returns")),
                _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("result"))),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.not_(code_value_ended(builder, builder.use("result"))),
                    has_aspect(builder, builder.use("module_context"), builder.use("return_type"), "aspect_void"),
                ),
                builder.if_only(
                    code_value_has_value(builder, builder.use("result")),
                    return_method(
                        builder,
                        builder.eresult_error(
                            string_type(builder),
                            builder.use("function_location"),
                            builder.concatenate(
                                builder.string("function "),
                                argument(builder, "name"),
                                builder.string(" returns void but its body yields a value"),
                            ),
                        ),
                    ),
                ),
            ),
            # A sequence falls through without a value: a function with a result returns it (`return`).
            builder.if_only(
                and_bool(
                    builder, builder.use("returns"), builder.not_(code_value_has_value(builder, builder.use("result")))
                ),
                return_method(
                    builder,
                    builder.eresult_error(
                        string_type(builder),
                        builder.use("function_location"),
                        builder.concatenate(
                            builder.string("function "),
                            argument(builder, "name"),
                            builder.string(" returns a value but its body yields none"),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.use("returns"),
                builder.match_eresult(
                    cast_value(
                        builder,
                        builder.use("module_context"),
                        builder.use("function_location"),
                        builder.use("return_type"),
                        builder.use("result"),
                    ),
                    "__cast_result",
                    builder.sequence(
                        _append_code(
                            builder, builder.use("out"), code_value_code(builder, builder.use("__cast_result"))
                        ),
                        push(
                            builder,
                            builder.use("out"),
                            _instruction(
                                builder,
                                builder.concatenate(
                                    builder.string("return "),
                                    _js_value_expr(builder, builder.use("__cast_result")),
                                    builder.string(";"),
                                ),
                                builder.use("function_location"),
                            ),
                        ),
                    ),
                    return_method(builder, builder.eresult_errors(string_type(builder), builder.use("__cast_result"))),
                ),
            ),
            builder.let("location_option", builder.option_some(loc_type(builder), builder.use("function_location"))),
            builder.let("function_text", _text_new(builder)),
            _add(
                builder,
                builder.use("function_text"),
                builder.concatenate(
                    builder.string("function "),
                    builder.use("function_name"),
                    builder.string("("),
                    builder.join(argument(builder, "parameters"), ", "),
                    builder.string(") {"),
                ),
                builder.use("location_option"),
            ),
            _lines(builder, builder.use("out"), builder.use("function_text"), "  "),
            _add(builder, builder.use("function_text"), builder.string("}"), builder.use("location_option")),
            push(
                builder,
                inner_field(builder, "funcs"),
                construct(
                    builder,
                    "js_function",
                    builder.entry("symbol", builder.use("function_name")),
                    builder.entry("name", argument(builder, "name")),
                    builder.entry("text", builder.use("function_text")),
                    builder.entry(
                        "needs",
                        target_builder.object_value(
                            builder, "js_needs", builder.call_method(outer(builder), "needs", builder.tuple())
                        ),
                    ),
                ),
            ),
            builder.return_(builder.eresult_ok(string_type(builder), builder.use("function_name"))),
        ),
    )
    # `export({name, as})`: the module's value `name` (a minted function name, or a declared variable) is exported
    # as `as`; a module with exports renders as an ES module.
    type_stage.append(
        builder.method_implementation(
            builder.use("js_module"),
            "export",
            builder.record(builder.entry("name", string_type(builder)), builder.entry("as", string_type(builder))),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                push(
                    builder,
                    inner_field(builder, "exports"),
                    builder.concatenate(
                        builder.string("export { "),
                        argument(builder, "name"),
                        builder.string(" as "),
                        argument(builder, "as"),
                        builder.string(" };"),
                    ),
                )
            ),
        )
    )
    # `variable(hint)`: a module variable, declared (`let`), its minted name.
    method(
        builder,
        type_stage,
        "js_module",
        "variable",
        string_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let("variable_name", builder.call_method(outer(builder), "mint", builder.use("arg"))),
            _add_plain(
                builder,
                inner_field(builder, "statements"),
                builder.concatenate(builder.string("let "), builder.use("variable_name"), builder.string(";")),
            ),
            builder.return_(builder.use("variable_name")),
        ),
    )
    type_stage.append(
        builder.method_implementation(
            builder.use("js_module"),
            "run",
            builder.module_builder.types_expr(),
            builder.option_type_some(eresult_code_value_type(builder)),
            builder.module_builder.option_none_type(),
            # The body's compilation, its statements appended to the module's; its errors are the result's.
            builder.stage(
                body(
                    builder,
                    builder.let(
                        "result",
                        unwrap_code_value_method(
                            builder,
                            builder.call_method(
                                outer(builder),
                                "compile_body",
                                builder.record(
                                    builder.entry("parameters", builder.list_new(_parameter_type(builder))),
                                    builder.entry("exception_type", builder.option_none(eval_type(builder))),
                                    builder.entry("body", builder.use("arg")),
                                ),
                            ),
                        ),
                    ),
                    builder.let("out", _instructions_new(builder)),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("result"))),
                    _lines(builder, builder.use("out"), inner_field(builder, "statements"), ""),
                    builder.return_(ok_code_value(builder, builder.use("result"))),
                )
            ),
        )
    )
    method(
        builder,
        type_stage,
        "js_module",
        "render",
        builder.record(builder.entry("frames", string_type(builder))),
        builder.call(builder.module_builder.types_eresult(), _render_type(builder)),
        body(
            builder,
            # the units reachable from this module's, with the needs they came with (the other builders' module
            # statements come first: a dependency's declared variables precede the module's own); the gather's
            # errors (a dependency never implemented) are the render's
            *target_builder.render_gather(builder, "js_needs", "js_function", _render_type(builder)),
            builder.let("all", _text_new(builder)),
            # A module with exports is an ES module (its scope is private already); otherwise the text is wrapped in
            # a function so its names stay out of the page's global scope.
            builder.let(
                "es_module",
                builder.module_builder.operator_gt(
                    builder.field(inner_field(builder, "exports"), "len"), builder.int_of(0)
                ),
            ),
            _add_plain(builder, builder.use("all"), builder.string('"use strict";')),
            builder.if_only(
                builder.not_(builder.use("es_module")),
                _add_plain(builder, builder.use("all"), builder.string("(() => {")),
            ),
            # A panic's error: guarded regions rethrow it, so no catch takes it.
            _add_plain(builder, builder.use("all"), builder.string("class Panic$ extends Error {}")),
            builder.foreach(
                builder.use("units"),
                "unit",
                builder.call_method(
                    builder.use("all"), "add_all", builder.call_method(builder.use("unit"), "text", builder.tuple())
                ),
            ),
            builder.foreach(
                builder.use("needs_met"),
                "gathered_needs",
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.call_method(builder.use("gathered_needs"), "id", builder.tuple()),
                            inner_field(builder, "id"),
                        )
                    ),
                    builder.call_method(
                        builder.use("all"),
                        "add_all",
                        builder.call_method(builder.use("gathered_needs"), "statements", builder.tuple()),
                    ),
                ),
            ),
            builder.call_method(builder.use("all"), "add_all", inner_field(builder, "statements")),
            builder.if_only(
                builder.not_(builder.use("es_module")), _add_plain(builder, builder.use("all"), builder.string("})();"))
            ),
            builder.foreach(
                inner_field(builder, "exports"),
                "export_line",
                _add_plain(builder, builder.use("all"), builder.use("export_line")),
            ),
            # The source map: source_map.atz's over each line's frame (its location's, resolved here).
            builder.let(
                "line_frames", builder.list_new(builder.call(builder.module_builder.types_option(), int_type(builder)))
            ),
            builder.foreach(
                builder.call_method(builder.use("all"), "locations", builder.tuple()),
                "line_location",
                push(
                    builder,
                    builder.use("line_frames"),
                    builder.match_of(
                        builder.use("line_location"),
                        "location",
                        None,
                        builder.entry("none", builder.option_none(int_type(builder))),
                        builder.entry(
                            "some",
                            builder.option_some(
                                int_type(builder),
                                builder.call_method(inner_field(builder, "frames"), "index", builder.use("location")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.eresult_ok(
                    _render_type(builder),
                    builder.record(
                        builder.entry(
                            "js",
                            builder.concatenate(
                                builder.join(builder.call_method(builder.use("all"), "lines", builder.tuple()), "\n"),
                                builder.string("\n"),
                            ),
                        ),
                        builder.entry(
                            "map",
                            builder.call_method(
                                inner_field(builder, "frames"),
                                "map",
                                builder.record(
                                    builder.entry("frames", argument(builder, "frames")),
                                    builder.entry("lines", builder.use("line_frames")),
                                ),
                            ),
                        ),
                        builder.entry(
                            "frames", builder.call_method(inner_field(builder, "frames"), "render", builder.tuple())
                        ),
                    ),
                )
            ),
        ),
    )

    type_stage.append(
        builder.implement_interface(
            builder.use("js_target"),
            builder.module_builder.eval_target(),
            *_exception_hooks(builder),
            builder.entry(
                "seq",
                body(
                    builder,
                    builder.let("out", _instructions_new(builder)),
                    builder.let("state", builder.record(builder.entry("any", builder.int_of(0)))),
                    builder.foreach(
                        argument(builder, "entries"),
                        "entry",
                        builder.sequence(
                            _append_code(builder, builder.use("out"), builder.use("entry")),
                            builder.if_only(
                                is_target_code(builder, builder.use("entry")),
                                builder.module_builder.set(
                                    builder.field(builder.use("state"), "any"), number(builder, 1)
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_type(builder),
                            builder.if_else(
                                builder.equal(builder.field(builder.use("state"), "any"), number(builder, 1)),
                                _code_of(builder, builder.use("out")),
                                code_none(builder, loc(builder)),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry(
                "land",
                body(
                    builder,
                    builder.let("out", _instructions_new(builder)),
                    push(
                        builder,
                        builder.use("out"),
                        _label_instruction(builder, _label(builder, argument(builder, "dest")), loc(builder)),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(argument(builder, "argument"), "is_some")),
                        return_method(
                            builder,
                            builder.eresult_ok(
                                code_value_type(builder),
                                code_value_no_value(builder, _code_of(builder, builder.use("out"))),
                            ),
                        ),
                    ),
                    # the carried value: the landing's variable, read as the block's result type
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("out")),
                                _js_value(
                                    builder,
                                    builder.field(argument(builder, "argument"), "value"),
                                    _exit_var(builder, argument(builder, "dest")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            structural_exits(builder)[0],
            structural_exits(builder)[1],
            # A dynamic value leaving a block is carried to its landing (assigned to the landing's variable); a
            # stand-in (a global) as the value it stands for.
            target_builder.exit_value_hook(
                builder,
                lambda code_value: _is_js(builder, xx(builder), code_value),
                lambda code_value: unwrap_method(
                    builder,
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        aspect_call(
                            builder, xx(builder), code_value_value_type(builder, code_value), "aspect_js_type", "base"
                        ),
                        code_value,
                    ),
                    builder.module_builder.types_exit_value(),
                ),
            ),
            structural_exits(builder)[2],
            builder.entry(
                "exit",
                body(
                    builder,
                    builder.let("out", _instructions_new(builder)),
                    builder.if_else(
                        builder.field(argument(builder, "argument"), "is_some"),
                        builder.sequence(
                            builder.let(
                                "carried",
                                unwrap_method(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        builder.field(argument(builder, "argument"), "value"),
                                        argument(builder, "value"),
                                    ),
                                    code_type(builder),
                                ),
                            ),
                            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("carried"))),
                            push(
                                builder,
                                builder.use("out"),
                                _instruction(
                                    builder,
                                    builder.concatenate(
                                        builder.string("var "),
                                        _exit_var(builder, argument(builder, "dest")),
                                        builder.string(" = "),
                                        _js_value_expr(builder, builder.use("carried")),
                                        builder.string(";"),
                                    ),
                                    loc(builder),
                                ),
                            ),
                        ),
                        _append_code(builder, builder.use("out"), argument(builder, "value", "code")),
                    ),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            builder.concatenate(
                                builder.string("break "),
                                builder.call_method(
                                    inner_field(builder, "module"), "label_of", argument(builder, "dest")
                                ),
                                builder.string(";"),
                            ),
                            loc(builder),
                        ),
                    ),
                    builder.return_(builder.eresult_ok(code_type(builder), _code_of(builder, builder.use("out")))),
                ),
            ),
            builder.entry("drop", target_drop_body(builder)),
            # a function-level return passes through: the block exit carries the value to its landing
            builder.entry(
                "return_function", body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv"))))
            ),
            builder.entry(
                "stage",
                body(
                    builder,
                    builder.foreach(
                        argument(builder, "lower_values"),
                        "__lower_value",
                        builder.if_only(
                            or_bool(
                                builder,
                                is_target_code(builder, code_value_code(builder, builder.use("__lower_value"))),
                                builder.not_(code_value_has_value(builder, builder.use("__lower_value"))),
                            ),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    "js target: a nested stage may lower constants only",
                                ),
                            ),
                        ),
                    ),
                    builder.foreach(
                        argument(builder, "graft_values"),
                        "__graft_value",
                        return_method(
                            builder,
                            error_code_value(builder, loc(builder), "js target: a nested stage may not graft"),
                        ),
                    ),
                    builder.let("__lower_values", builder.list_new(builder.module_builder.eval_value())),
                    builder.foreach(
                        argument(builder, "lower_values"),
                        "__lower_value",
                        builder.push(
                            builder.use("__lower_values"), code_value_value(builder, builder.use("__lower_value"))
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("stage_const"),
                                builder.record(
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("tree", argument(builder, "tree")),
                                    builder.entry("lowers", builder.use("__lower_values")),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry(
                "condition",
                body(
                    builder,
                    builder.return_(
                        cast_value(builder, xx(builder), loc(builder), _bool_type(builder), argument(builder, "cv"))
                    ),
                ),
            ),
            builder.entry("if", _if_hook(builder)),
            builder.entry(
                "loop",
                body(
                    builder,
                    builder.let("out", _instructions_new(builder)),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(builder, builder.string("while (true) {"), loc(builder)),
                    ),
                    _push_indented(
                        builder,
                        host_call(builder, "host_instructions", code_value_code(builder, argument(builder, "body"))),
                        builder.string_constant(""),
                        "  ",
                    ),
                    push(builder, builder.use("out"), _instruction(builder, builder.string("}"), loc(builder))),
                    builder.return_(
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("code_value_control_ended"),
                                _code_of(builder, builder.use("out")),
                            ),
                        )
                    ),
                ),
            ),
            builder.entry("match", _match_hook(builder)),
        )
    )

    _number_types(builder, type_stage)
    _scalar_types(builder, type_stage)
    _any_type(builder, type_stage)
    _host_type_functions(builder, type_stage)
    _callable_type(builder, type_stage, "type_function", "js function", "aspect_function", False)
    _callable_type(builder, type_stage, "type_constructor", "js constructor", "aspect_constructor", True)
    _global_type(builder, type_stage)
    _function_dependency_type(builder, type_stage)
    _data_dependency_type(builder, type_stage)
    _array_at_type(builder, type_stage)
    _cursor_type(builder, type_stage)
    _array_type(builder, type_stage)
    _record_type(builder, type_stage)
    _method_type(builder, type_stage)
    _object_type(builder, type_stage)
    _union_type(builder, type_stage)
    _tagged_type(builder, type_stage)
    _variant_type(builder, type_stage)
    _mref_type(builder, type_stage)
    _implementation_type(builder, type_stage)
    _implementation_new_type(builder, type_stage)
    _raise_types(builder, type_stage)

    for kind in TYPE_KINDS:
        _definition_function(builder, type_stage, kind)
    type_stage.append(builder.let("js_definition", builder.define_function(builder.use("definer"), "js")))
    type_stage.append(
        builder.function_implementation(
            builder.use("js_definition"),
            builder.tuple(),
            builder.option_type_some(object_type(builder, "js_module")),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    *_module_new_statements(builder, target_builder.fresh_unique(builder)),
                    builder.return_(builder.use("m")),
                )
            ),
        )
    )
    type_stage.append(builder.finish(builder.use("definer")))
    definitions = []
    definitions.append(builder.entry("new", builder.field(builder.use("js_definition"), "func")))
    definitions.append(builder.entry("module_type", object_type(builder, "js_module")))
    for object_name in [
        "js_throw",
        "js_panic",
        "type_number",
        "type_bigint",
        "type_bool",
        "type_string",
        "type_null",
        "type_undefined",
        "type_void",
        "type_any",
        "js_global",
        "type_function",
        "type_constructor",
    ]:
        definitions.append(builder.entry(object_name + "_new", builder.field(builder.use(object_name), "new")))
    for name in DEPENDENCY_FUNCTIONS:
        definitions.append(builder.entry("c_" + name, builder.use("c_" + name)))
    for kind in TYPE_KINDS:
        definitions.append(builder.entry(kind, builder.field(builder.use(kind + "_definition"), "func")))
    definitions.append(builder.entry("any_cast", builder.field(builder.use("any_cast_definition"), "func")))
    for name in HOST_TYPE_FUNCTIONS:
        definitions.append(builder.entry(name, builder.use(name)))
    type_stage.append(builder.return_(builder.record(*definitions)))

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    host_stage = []
    host_stage.append(builder.let("type_stage", builder.lower(builder.module_builder.sequence(type_stage))))
    exported = []
    for name, object_name in [
        ("number", "type_number"),
        ("bigint", "type_bigint"),
        ("bool", "type_bool"),
        ("string", "type_string"),
        ("null", "type_null"),
        ("undefined", "type_undefined"),
        ("void", "type_void"),
        ("any", "type_any"),
    ]:
        exported.append(name)
        host_stage.append(
            builder.let(
                name,
                builder.module_builder.as_(
                    builder.call(builder.field(builder.use("type_stage"), object_name + "_new"), builder.tuple()),
                    eval_type(builder),
                ),
            )
        )
    # `throw`/`panic`: callable types, as their lowering wrappers (function values once lowered into a body).
    for name, object_name in [("throw", "js_throw"), ("panic", "js_panic")]:
        exported.append(name)
        host_stage.append(
            builder.let(
                name,
                target_builder.lower_wrapper(
                    builder,
                    builder.call(builder.field(builder.use("type_stage"), object_name + "_new"), builder.tuple()),
                ),
            )
        )
    exported.extend(DEFINITION_KINDS)
    for kind in TYPE_KINDS:
        host_stage.append(builder.let(kind, builder.field(builder.use("type_stage"), kind)))
    exported.append("any_cast")
    host_stage.append(builder.let("any_cast", builder.field(builder.use("type_stage"), "any_cast")))
    for name in HOST_TYPE_FUNCTIONS:
        exported.append(name)
        host_stage.append(builder.let(name, builder.field(builder.use("type_stage"), name)))
    for name in DEPENDENCY_FUNCTIONS:
        exported.append(name)
        host_stage.append(builder.let(name, builder.field(builder.use("type_stage"), "c_" + name)))
    host_stage.append(builder.let("definer", builder.define()))
    host_stage.append(builder.option_type_let())
    host_stage.append(builder.let("module_object", builder.define_object(builder.use("definer"), "js module")))
    host_stage.append(
        builder.object_implementation(
            builder.use("module_object"),
            builder.record(builder.entry("module", builder.field(builder.use("type_stage"), "module_type"))),
        )
    )
    host_stage.append(
        builder.method_implementation(
            builder.use("module_object"),
            "render",
            builder.record(builder.entry("frames", string_type(builder))),
            # the assembly's eresult as the builder's; module-level code, which may throw, unwraps it
            # (`target_builder.module_must`)
            builder.option_type_some(builder.call(builder.module_builder.types_eresult(), _render_type(builder))),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "module"), "render", builder.use("arg"))),
        )
    )
    host_stage.append(
        builder.method_implementation(
            builder.use("module_object"),
            "module",
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("type_stage"), "module_type")),
            builder.module_builder.option_none_type(),
            builder.stage(inner_field(builder, "module")),
        )
    )
    host_stage.append(
        builder.method_implementation(
            builder.use("module_object"),
            "run",
            builder.module_builder.types_expr(),
            builder.option_type_some(eresult_code_value_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "module"), "run", builder.use("arg"))),
        )
    )
    host_stage.append(
        builder.method_implementation(
            builder.use("module_object"),
            "export",
            builder.record(builder.entry("name", string_type(builder)), builder.entry("as", string_type(builder))),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "module"), "export", builder.use("arg"))),
        )
    )
    host_stage.append(
        builder.method_implementation(
            builder.use("module_object"),
            "fresh",
            builder.tuple(),
            builder.option_type_some(string_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "module"), "fresh", builder.tuple())),
        )
    )
    _declaration_functions(builder, host_stage)
    host_stage.append(builder.let("js_definition", builder.define_function(builder.use("definer"), "js")))
    host_stage.append(
        builder.function_implementation(
            builder.use("js_definition"),
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("module_object"), "type")),
            builder.module_builder.option_none_type(),
            builder.stage(
                construct_with(
                    builder,
                    "module_object",
                    builder.record(
                        builder.entry(
                            "module",
                            builder.call(builder.field(builder.lower_use("type_stage"), "new"), builder.tuple()),
                        )
                    ),
                )
            ),
        )
    )
    host_stage.append(builder.finish(builder.use("definer")))
    host_definitions = []
    host_definitions.append(builder.entry("new", builder.field(builder.use("js_definition"), "func")))
    host_definitions.append(builder.entry("module_type", builder.field(builder.use("module_object"), "type")))
    for name in exported:
        host_definitions.append(builder.entry(name, builder.use(name)))
    host_stage.append(builder.return_(builder.record(*host_definitions)))

    top = []
    top.append(builder.let("type_stage", builder.lower(builder.module_builder.sequence(host_stage))))
    for prefix, js_name in TYPED_ARRAY_EXPORTS.values():
        _typed_array(builder, top, prefix, js_name)
    exports = []
    for name in ["new", "module_type"]:
        exports.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for name in exported:
        exports.append(builder.entry(name, builder.field(builder.use("type_stage"), name)))
    for export, (prefix, _) in TYPED_ARRAY_EXPORTS.items():
        exports.append(
            builder.entry(
                export,
                builder.record(
                    builder.entry("type", builder.use(prefix + "_type")),
                    builder.entry("new", builder.use(prefix + "_new")),
                ),
            )
        )
    top.append(builder.return_(builder.record(*exports)))
    return top


# The typed arrays the module exports (`_typed_array`): export name -> (binding prefix, ES constructor).
TYPED_ARRAY_EXPORTS = {"uint8array": ("u8", "Uint8Array"), "int32array": ("i32", "Int32Array")}


def _typed_array(builder, top, prefix, js_name):
    """`uint8array`/`int32array`: ES's `Uint8Array`/`Int32Array` (`js_name`), `{type, new}` (bound as
    `<prefix>_type`, `<prefix>_new`): an indexed object (`b.at(i)` the place `b[i]`, an element's assignment wrapping to
    the element type's range as js's does) with `length`, `subarray((start, end))` (a view of the same elements) and
    `set((src, offset))` (copies `src` in at `offset`); `new(n)` makes one of `n` zero elements. Declared with this
    module's own factories, as a module using it would."""
    number = builder.field(builder.use("type_stage"), "number")

    def factory_call(kind, *fields):
        return builder.call(builder.field(builder.use("type_stage"), kind), builder.record(*fields))

    def function_type(parameters, return_type):
        return factory_call(
            "function",
            builder.entry("parameters", builder.tuple(*parameters)),
            builder.entry("return_type", return_type),
        )

    top.append(builder.let(prefix + "_type", factory_call("object", builder.entry("name", builder.string(js_name)))))
    top.append(
        factory_call(
            "members",
            builder.entry("object", builder.use(prefix + "_type")),
            builder.entry("fields", builder.record(builder.entry("length", number))),
            builder.entry(
                "methods",
                builder.record(
                    builder.entry("subarray", function_type([number, number], builder.use(prefix + "_type"))),
                    builder.entry(
                        "set",
                        function_type(
                            [builder.use(prefix + "_type"), number], builder.field(builder.use("type_stage"), "void")
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        factory_call("index", builder.entry("object", builder.use(prefix + "_type")), builder.entry("element", number))
    )
    top.append(
        builder.let(
            prefix + "_new",
            builder.call(
                builder.field(builder.use("type_stage"), "global_function"),
                builder.record(
                    builder.entry("name", builder.string(js_name)),
                    builder.entry(
                        "type",
                        factory_call(
                            "constructor",
                            builder.entry("parameters", builder.tuple(number)),
                            builder.entry("return_type", builder.use(prefix + "_type")),
                        ),
                    ),
                ),
            ),
        )
    )
