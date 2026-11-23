"""js-es2020.atz: JavaScript target, typed: every value has one js type, and everything the generated code uses from
its runtime (globals, functions, constructors, object members) is declared with a type. No runtime checks.

Types: `number` and `bigint` (js's two numeric primitives, with js's operators: `/` divides as floats, the bitwise
operators work as js defines them, `>>>` is number-only), `bool`, `string` (`+`, comparisons, `length`), `null` and
`undefined` (their value is `() as js.null`), `void` (a function's absent result), `any` (a value of any js type,
what a handle table holds: every js value converts into it with `as`; out of it only the named conversion
`any_cast{value, to}`, unchecked; `===` compares identities); the const functions `fn{params:
(T, ...), ret}`, `ctor{params, ret}` (a call is `new`), `array{elem}` (`length`, `a[i]`, `push`, `iter`; a tuple
converts to an array literal), `object{name}` (a nominal object type, identified by its name; `members{object,
fields, methods}` declares its members, so declarations can refer to each other; `index{object, elem}`, after them,
makes its values indexed by a number, `o.at(i)` the place `o[i]` as an array's (a typed array); a record with
exactly its fields converts to an object literal; a method value keeps its receiver as `this`), `union{k: T, ...}` (an
untagged union whose members have distinct runtime tags; `match` tests `typeof`/`=== null`/...), `tagged{k: T, ...}` (a
tagged union, the object `{tag, value}`; `tagged_declare{name}` then `tagged_impl{ty, variants}` for a named one that
may contain itself: `variant{ty, name}` is a variant's constructor, `match` compares the tag; an
option is the tagged union of `some` and `none`), `method_ref{object, name}` (an object type's method called with
the receiver first, `S.m((x, a))` is `x.m(a)`: an interface is an object type with methods) and `impl{name, object,
inner, methods}` (an implementation of an object type's methods over an inner value, each a staged body compiled to
a function dependency; `impl_new{ty}` its constructor, the value an object literal converting to `object`).
`global_fn{name, ty}`, `var_fn{mod, name, ty}` and `func_fn{mod, name, params, ty, body}` define and declare values;
`func_declare{name, params, ty}` declares a module-free function dependency whose body `func_impl{dep, body}` gives
later (so bodies can call each other and themselves), defined in a module where it is first used; `data_dep{name, ty,
values}` is constant data as a module-free dependency, the typed array `ty` (`uint8array.type`, `int32array.type`, or
another declared typed array object) of the integers `values`, a module-level `const` defined once in a module where
it is first used, every use that same array. `as` converts
losslessly (constants, members into unions, anything into `any`); `b.wrap(bigint)`, `x.to_float(number)` and
`n.trunc(bigint)` convert between the numbers. `gen_fn{mod, name, params, ty, loc, gen}` defines a function whose
body `gen` (a callable: its function aspect) makes from the parameters, handed to it as one tuple code value: the
shape of such a body is the generator's to decide (a library building glue over a spec builds its calls from lists).

Every call and `new` lands in a fresh `var`; a binding of such a value is that variable itself (no copy), while a
binding of any other expression copies it into a fresh `var`; operators, fields and literals are pure expressions.
A binding reads as its variable, a place (`set` assigns it). Names: functions, variables and temporaries are minted
per module (`hint$n`).

A `return` to a block exits with `break`: the block's landing is a marker statement, and when a region's statements
(a function body, an `if`/`match` arm or condition, a loop body) are laid out, everything from the region's start to
the marker is wrapped in a labeled block, `$Ln: { ... }` (a wasm-style `block`). The wrap can take in
variables the code after the block uses, so they are `var`s (function scoped) rather than block scoped `const`s.
A block's runtime result is carried to its landing in a variable named after the landing's label (`$Lnv`): each
exit assigns it, the landing reads it. Exceptions: a guarded region is a js `try` whose `catch` transfers the exception
to its landing's labeled block (`_exc_hooks`, `_try_hook`); panics are `Panic$`, rethrown by every catch.

The module's text is a `jtext`: the lines and, parallel, the source location each maps to (an option: none for
text with no source location), two primitive lists (a unit of any size exports as a few artifacts); the render
resolves the locations' frames, joins the lines and writes the source map (one segment per framed line) as JSON.
"""

from .. import target_mb as tm

from .. import target_mb
from ..core import errs, srcmap, values
from ..target_mb import (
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
    "global_fn",
    "func_fn",
    "gen_fn",
    "var_fn",
    "h_fn",
    "h_ctor",
    "fn",
    "ctor",
    "array",
    "record",
    "record_declare",
    "record_impl",
    "object",
    "members",
    "index",
    "union",
    "tagged",
    "tagged_declare",
    "tagged_impl",
    "variant",
    "method_ref",
    "impl",
    "impl_new",
]
# The const functions over constants: the kinds making types, and the callables `variant` (a tagged union's
# constructor), `method_ref` (an object type's method, called with the receiver) and `impl_new` (an implementation's
# constructor); the others are declarations (host functions).
TYPE_KINDS = [
    "fn",
    "ctor",
    "array",
    "record",
    "record_declare",
    "record_impl",
    "object",
    "members",
    "index",
    "union",
    "tagged",
    "tagged_declare",
    "tagged_impl",
    "variant",
    "method_ref",
    "impl",
    "impl_new",
]
# Host functions making types from host values (types computed at runtime, lists): what a library building glue over
# a spec uses where the const factories want constants (`h_fn` beside them, declared with the declarations).
HOST_TYPE_FUNCTIONS = [
    "h_object",
    "h_array",
    "h_union",
    "h_members",
    "h_tagged",
    "h_tagged_declare",
    "h_tagged_impl",
    "h_record_declare",
    "h_record_impl",
    "h_variant",
]
# The dependencies' host functions: a function dependency's (`_fdep_type`), declared first, given its body later, and
# constant data's (`_ddep_type`).
DEPENDENCY_FUNCTIONS = ["func_declare", "func_impl", "data_dep"]


def _function_definition(builder, out, name, argument_type, return_type):
    return target_mb.function_definition(builder, out, TARGET, name, argument_type, return_type)


def function_type(builder, js, parameters, return_type, throws=None):
    """For builders over the js target: `js.fn{params, ret[, throws]}` over the constant types `params` (a Python
    list) and `ret`, `js` the expression of the target's module value where the call sits (`e.v("js")` at the
    module level, lowered inside a body)."""
    fields = [builder.entry("params", builder.tuple(*parameters)), builder.entry("ret", return_type)]
    if throws is not None:
        fields.append(builder.entry("throws", throws))
    return builder.call(builder.field(js, "fn"), builder.record(*fields))


def _js_module_type(builder):
    return object_type(builder, "jmod")


def _render_type(builder):
    return builder.record(
        builder.entry("js", string_type(builder)),
        builder.entry("map", string_type(builder)),
        builder.entry("frames", string_type(builder)),
    )


def _instructions_type(builder):
    return builder.list_type(object_type(builder, "jinst"))


def _instructions_new(builder):
    return builder.list_new(lowered_object_type(builder, "jinst"))


def _instruction(builder, text, loc_):
    return construct(
        builder,
        "jinst",
        builder.entry("text", text),
        builder.entry("loc", loc_),
        builder.entry("label", builder.option_none(string_type(builder))),
    )


def _label_instruction(builder, name, loc_):
    """The landing of the labeled block `name`: its closing `}`, whose opening is placed when its region is laid out
    (`h_resolve`)."""
    return construct(
        builder,
        "jinst",
        builder.entry("text", builder.string_constant("}")),
        builder.entry("loc", loc_),
        builder.entry("label", builder.option_some(string_type(builder), name)),
    )


def _cell(builder, name, value):
    return builder.let(name, builder.record(builder.entry("v", value)))


def _cell_value(builder, name):
    return builder.field(builder.use(name), "v")


def _unit_type(builder, object_name):
    return construct_with(builder, object_name, builder.tuple())


def _bool_type(builder):
    return _unit_type(builder, "jt_bool")


def _string_type(builder):
    return _unit_type(builder, "jt_string")


def _js_value(builder, type_, expr, temporary=False, place=False):
    """A js value: its type and the expression reading it. `temp`: the expression is a fresh `var` of its own (a
    binding reuses it); `place`: the expression can be assigned to (a variable, field or element).
    """
    temporary_expression = builder.boolean(temporary) if isinstance(temporary, bool) else temporary
    place_expression = builder.boolean(place) if isinstance(place, bool) else place
    return construct(
        builder,
        "jval",
        builder.entry("ty", type_),
        builder.entry("expr", expr),
        builder.entry("temp", temporary_expression),
        builder.entry("place", place_expression),
    )


def _bind_implementation(builder, out, object_name):
    """`let` of an `obj` value: a value already in a fresh `var` of its own is the binding; anything else is copied
    into one."""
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
        lambda name: construct(builder, "jbinding", builder.entry("name", name), builder.entry("ty", outer(builder))),
    )


def _js_value_of(builder, code_value):
    return reinterpret(builder, code_value_value(builder, code_value), "jval")


def _js_value_expr(builder, code_value):
    return builder.call_method(_js_value_of(builder, code_value), "expr", builder.tuple())


def _append_code(builder, out, code):
    return host_call_record(builder, "h_append", builder.entry("out", out), builder.entry("code", code))


def _code_of(builder, instructions):
    return host_call(builder, "h_code", instructions)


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
                    loc(builder), builder.field(xx(builder), "target"), lowered_object_type(builder, "jtarget")
                ),
            ),
            return_inner,
        ),
        "mod",
        builder.tuple(),
    )


def _convert_to(builder, type_, code_value):
    """`cv` converted to the js type `ty_` (the type's own casts: literals, lossless widenings, loads); in a body
    returning `eresult(cve)`, a failed conversion returns its errors."""
    return unwrap_code_value_method(builder, cast_value(builder, xx(builder), loc(builder), type_, code_value))


def _receiver_result(builder):
    """A field's receiver (`value`) converted to its type (`outer`), the result bound as `v__r`: the field's other
    checks run besides it (`_ret_v`, `_key_miss`)."""
    return builder.let(
        "v__r", cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value"))
    )


def _return_value(builder, value):
    """Returns `value` from a field (a method body), `v` bound to the converted receiver (`_recv_res`), whose errors
    return instead."""
    return builder.sequence(
        builder.let("v", unwrap_code_value_method(builder, builder.use("v__r"))), return_method(builder, value)
    )


def _key_miss(builder, message):
    """Returns the error `msg` (the field's key names no member) from a field, together with the errors of its
    receiver's conversion (`_recv_res`)."""
    gather = tm.fail_collect(builder, "__kc", builder.sequence())
    return builder.sequence(
        tm.gather_let(builder, "__kc"),
        builder.match_eresult(builder.use("v__r"), "__kr", builder.sequence(), gather.errs(builder.use("__kr"))),
        gather(message),
        return_method(builder, builder.eresult_errors(code_value_type(builder), builder.use("__kc"))),
    )


def _is_js(builder, xx_, code_value):
    return host_call_record(builder, "h_is_js", builder.entry("xx", xx_), builder.entry("cv", code_value))


def _tag(builder, xx_, type_):
    """The js runtime tag of a js type (`typeof`'s answer, or `null`/`undefined`): what a union tells members by."""
    return aspect_call(builder, xx_, type_, "jtype_m", "tag")


def _value_type(builder, xx_, type_):
    """The js type holding the values of `typ` as js values: a declaration's type (`jglobal`, `jfdep`, `jddep`: its
    values are empties) is the type it names; any other type is itself."""
    return builder.if_else(
        has_aspect(builder, xx_, type_, "jglobal_m"),
        aspect_call(builder, xx_, type_, "jglobal_m", "ty"),
        builder.if_else(
            has_aspect(builder, xx_, type_, "jfdep_m"),
            aspect_call(builder, xx_, type_, "jfdep_m", "ty"),
            builder.if_else(
                has_aspect(builder, xx_, type_, "jddep_m"), aspect_call(builder, xx_, type_, "jddep_m", "ty"), type_
            ),
        ),
    )


def _arm_statements(builder, code_value_variable, fail):
    """Appends an arm's statements to `bo`, assigning its value (if any) to the result variable, converted to the
    arms' type (the first valued arm's, `tm.arms_first_valued`; the compiler converted every arm to the landing's
    join already; the type it names for a declaration: `_value_ty`), and tracks in `st` whether arms have values and
    whether any falls through; the arm's errors leave by `fail` (a `Fail`: the arm's part).
    """
    valued = code_value_has_value(builder, builder.use(code_value_variable))
    return builder.sequence(
        builder.if_only(
            builder.not_(valued),
            _append_code(builder, builder.use("bo"), code_value_code(builder, builder.use(code_value_variable))),
        ),
        builder.if_only(
            valued,
            builder.sequence(
                tm.arms_first_valued(
                    builder,
                    _value_type(builder, xx(builder), code_value_value_type(builder, builder.use(code_value_variable))),
                    builder.if_only(
                        builder.not_(_is_js(builder, xx(builder), builder.use(code_value_variable))),
                        fail("the first valued branch must yield a js value"),
                    ),
                ),
                builder.let(
                    "bv",
                    tm.unwrap_or(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.field(builder.use("st"), "ty", "value"),
                            builder.use(code_value_variable),
                        ),
                        fail,
                    ),
                ),
                _append_code(builder, builder.use("bo"), code_value_code(builder, builder.use("bv"))),
                push(
                    builder,
                    builder.use("bo"),
                    _instruction(
                        builder,
                        builder.concatenate(
                            builder.field(builder.use("st"), "res"),
                            builder.string(" = "),
                            _js_value_expr(builder, builder.use("bv")),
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
            builder.module_builder.set(builder.field(builder.use("st"), "novalue"), tm.bool_true(builder)),
        ),
        builder.if_only(
            builder.not_(code_value_ended(builder, builder.use(code_value_variable))),
            builder.module_builder.set(builder.field(builder.use("st"), "ended"), tm.bool_false(builder)),
        ),
    )


def _resolved(builder, instructions, out, make):
    """Lays out the statements `insts` (`h_resolve`) and appends `make(text, loc)` of each to `out`."""
    return builder.foreach(
        host_call(builder, "h_resolve", instructions),
        "i0",
        push(
            builder,
            out,
            make(
                builder.call_method(builder.use("i0"), "text", builder.tuple()),
                builder.call_method(builder.use("i0"), "loc", builder.tuple()),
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
    """A structured `if`/`match` over `arms` (a list of `{condition, body}`) and `els` (the optional else body), after
    the statements `pre` (which also append to `out`, e.g. a match's base code); `cast_conditions`: whether each
    condition is converted to `bool` here (a match's tests) or arrived as one (an if's, by the `condition` hook): each
    later condition nests in the previous `else` (its statements run only there); a valued result is a variable assigned
    in every arm, typed by the first valued arm (`tm.arms_first_valued`; the compiler converted every arm to the
    landing's join). Every condition and every arm runs before any failure leaves: their errors leave together (an arm
    whose first value fails types no result, so a later arm is the first valued one)."""
    return body(
        builder,
        builder.let("mod", _current_module(builder)),
        builder.let("out", _instructions_new(builder)),
        *preceding,
        tm.arms_state(builder, builder.entry("res", _fresh(builder, builder.use("mod")))),
        count_let(builder, "nc"),
        count_loop(builder, "nc", builder.use("arms")),
        builder.let("ci", builder.record(builder.entry("v", builder.int_of(0)))),
        tm.gather_let(builder, "__arc"),
        builder.foreach(
            builder.use("arms"),
            "br",
            builder.sequence(
                builder.let("pre", indent_of(builder, builder.use("arms"), builder.field(builder.use("ci"), "v"))),
                builder.module_builder.labeled(
                    "__acl",
                    builder.sequence(
                        (
                            builder.let(
                                "c",
                                tm.unwrap_or(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        _bool_type(builder),
                                        builder.field(builder.use("br"), "condition"),
                                    ),
                                    tm.fail_collect(builder, "__arc", builder.module_builder.return_label("__acl")),
                                ),
                            )
                            if cast_conditions
                            else builder.let("c", builder.field(builder.use("br"), "condition"))
                        ),
                        builder.let("cl", _instructions_new(builder)),
                        _append_code(builder, builder.use("cl"), code_value_code(builder, builder.use("c"))),
                        _push_indented(builder, builder.use("cl"), builder.use("pre"), ""),
                        push(
                            builder,
                            builder.use("out"),
                            _instruction(
                                builder,
                                builder.concatenate(
                                    builder.use("pre"),
                                    builder.string("if ("),
                                    _js_value_expr(builder, builder.use("c")),
                                    builder.string(") {"),
                                ),
                                loc(builder),
                            ),
                        ),
                    ),
                ),
                builder.module_builder.labeled(
                    "__abl",
                    builder.sequence(
                        builder.let("bo", _instructions_new(builder)),
                        builder.let("b", builder.field(builder.use("br"), "body")),
                        _arm_statements(
                            builder,
                            "b",
                            tm.fail_collect(builder, "__arc", builder.module_builder.return_label("__abl")),
                        ),
                        _push_indented(builder, builder.use("bo"), builder.use("pre"), "  "),
                    ),
                ),
                builder.increment(builder.field(builder.use("ci"), "v")),
                builder.if_else(
                    or_bool(
                        builder,
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("ci"), "v"), builder.field(builder.use("nc"), "v")
                        ),
                        builder.field(builder.use("els"), "is_some"),
                    ),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder, builder.concatenate(builder.use("pre"), builder.string("} else {")), loc(builder)
                        ),
                    ),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder, builder.concatenate(builder.use("pre"), builder.string("}")), loc(builder)
                        ),
                    ),
                ),
            ),
        ),
        builder.if_only(
            builder.field(builder.use("els"), "is_some"),
            builder.sequence(
                builder.let("pre", indent_of(builder, builder.use("arms"), builder.field(builder.use("nc"), "v"))),
                builder.module_builder.labeled(
                    "__ael",
                    builder.sequence(
                        builder.let("bo", _instructions_new(builder)),
                        builder.let("b", builder.field(builder.use("els"), "value")),
                        _arm_statements(
                            builder,
                            "b",
                            tm.fail_collect(builder, "__arc", builder.module_builder.return_label("__ael")),
                        ),
                        _push_indented(builder, builder.use("bo"), builder.use("pre"), ""),
                    ),
                ),
                # With no arms (a one-case match), the else body stands alone.
                builder.if_only(
                    builder.module_builder.operator_gt(builder.field(builder.use("nc"), "v"), number(builder, 0)),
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
                                        builder.field(builder.use("nc"), "v"), number(builder, 1)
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
        tm.fail_gathered(builder, "__arc", tm.fail_return(builder)),
        builder.if_only(builder.not_(builder.field(builder.use("els"), "is_some")), tm.arms_no_else(builder)),
        builder.let(
            "depth",
            builder.record(
                builder.entry(
                    "v", builder.module_builder.operator_sub(builder.field(builder.use("nc"), "v"), number(builder, 2))
                )
            ),
        ),
        builder.foreach(
            builder.use("arms"),
            "_",
            builder.if_only(
                builder.module_builder.operator_ge(builder.field(builder.use("depth"), "v"), number(builder, 0)),
                builder.sequence(
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            builder.concatenate(
                                indent_of(builder, builder.use("arms"), builder.field(builder.use("depth"), "v")),
                                builder.string("}"),
                            ),
                            loc(builder),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("depth"), "v"),
                        builder.module_builder.operator_sub(
                            builder.field(builder.use("depth"), "v"), number(builder, 1)
                        ),
                    ),
                ),
            ),
        ),
        *tm.arms_finish(builder, _code_of(builder, builder.use("out")), "if"),
        builder.let("all", _instructions_new(builder)),
        push(
            builder,
            builder.use("all"),
            _instruction(
                builder,
                builder.concatenate(
                    builder.string("var "), builder.field(builder.use("st"), "res"), builder.string(";")
                ),
                loc(builder),
            ),
        ),
        builder.foreach(builder.use("out"), "i0", push(builder, builder.use("all"), builder.use("i0"))),
        builder.return_(
            ok_code_value(
                builder,
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("all")),
                    _js_value(
                        builder,
                        builder.field(builder.use("st"), "ty", "value"),
                        builder.field(builder.use("st"), "res"),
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
            "cb",
            push(
                builder,
                builder.use("arms"),
                builder.record(
                    builder.entry("condition", builder.field(builder.use("cb"), "condition")),
                    builder.entry("body", builder.field(builder.use("cb"), "body")),
                ),
            ),
        ),
        builder.let("els", argument(builder, "else")),
        cast_conditions=False,
    )


def _constant_string(builder, code_value):
    return host_call_record(builder, "h_const_str", builder.entry("xx", xx(builder)), builder.entry("cv", code_value))


def _parameter_type(builder):
    return builder.record(builder.entry("name", string_type(builder)), builder.entry("ty", eval_type(builder)))


def _parameters_type(builder):
    return builder.list_type(_parameter_type(builder))


def _definition_staged(builder, staged, fail=None):
    """The value of `staged` evaluated as a constant; its errors leave by `fail` (the error result by default)."""
    return tm.unwrap_or(
        builder,
        const_eval_in(builder, xx(builder), loc(builder), builder.stage(staged)),
        fail or tm.fail_return(builder),
    )


def _definition_field(builder, key, fail=None):
    """The definition argument's field `key` (a name, or an expression); its errors leave by `fail` (the error
    result by default)."""
    key_expression = builder.string(key) if isinstance(key, str) else key
    return tm.unwrap_or(
        builder, builder.call_method(builder.use("fields"), "get", key_expression), fail or tm.fail_return(builder)
    )


def _part_bound(builder, collector, label, binds, statements):
    """A definition's independent part: the statement binding `label + "_o"` to an option of the record of the
    values `stmts(fail)` (statements leaving by `fail`) bind to the names of `binds` (`(name, type)` pairs), none
    when the part failed, its errors added to the expr_err list `c` (`fail_gathered`, then `_part_read`)."""
    record_type = builder.record(*[builder.entry(name, type_) for name, type_ in binds])
    fail = tm.fail_collect(
        builder, collector, builder.module_builder.return_to(label, builder.option_none(record_type))
    )
    return builder.let(
        label + "_o",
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
    return [builder.let(name, builder.field(builder.use(label + "_o"), "value", name)) for name, _ in binds]


def _part_plain(builder, collector, label, statements):
    """A definition's independent part binding nothing: the statements `stmts(fail)`, leaving by `fail`, their
    errors added to the expr_err list `c`."""
    return builder.module_builder.labeled(
        label,
        builder.sequence(*statements(tm.fail_collect(builder, collector, builder.module_builder.return_label(label)))),
    )


def _push_utf8(builder, out, text):
    return builder.foreach(
        builder.call(builder.module_builder.eval_str_utf8(), text), "__b", push(builder, out, builder.use("__b"))
    )


def _lines(builder, instructions, out, indent):
    """Lays out a function's or the module's statements (`h_resolve`), adding each as a line (its text and location)
    to `out` (a `jtext`)."""
    return builder.foreach(
        host_call(builder, "h_resolve", instructions),
        "i0",
        _add(
            builder,
            out,
            builder.concatenate(
                builder.string(indent), builder.call_method(builder.use("i0"), "text", builder.tuple())
            ),
            builder.option_some(loc_type(builder), builder.call_method(builder.use("i0"), "loc", builder.tuple())),
        ),
    )


def _text_new(builder):
    """An empty `jtext`."""
    return construct(
        builder,
        "jtext",
        builder.entry("lines", builder.list_new(string_type(builder))),
        builder.entry("locs", builder.list_new(_loc_option_type(builder))),
    )


def _loc_option_type(builder):
    return builder.call(builder.module_builder.types_option(), loc_type(builder))


def _add(builder, text_object, text, loc_):
    """The line `text` onto the `jtext` `text_obj`, mapping to the source location `loc_` (an option; none for text
    with no source location); the frame is resolved when the application renders."""
    return builder.call_method(
        text_object, "add", builder.record(builder.entry("text", text), builder.entry("loc", loc_))
    )


def _add_plain(builder, text_object, text):
    return _add(builder, text_object, text, builder.option_none(loc_type(builder)))


def _symbol_of(builder, hint, identity):
    """The js symbol of the identity `id_`: `tm.sym_of` with `$` separators (a valid js identifier)."""
    return tm.symbol_of(builder, hint, identity, "$")


def _module_new_statements(builder, identity_expression):
    """Statements binding `m` to a fresh builder of identity `id_expr` with its own context (a scope and an eval
    context of its own; module code and function bodies compile against it)."""
    return [
        builder.let(
            "m",
            construct(
                builder,
                "jmod",
                builder.entry("id", identity_expression),
                builder.entry("n", number(builder, 0)),
                builder.entry("xx", builder.option_none(builder.types_expr_context())),
                builder.entry("funcs", builder.list_new(lowered_object_type(builder, "jfunc"))),
                builder.entry("stmts", _text_new(builder)),
                builder.entry("exports", builder.list_new(string_type(builder))),
                builder.entry(
                    "frames", builder.call(builder.lower(builder.field(builder.use("srcmap"), "new")), builder.tuple())
                ),
                builder.entry("labels", builder.list_new(lowered_object_type(builder, "jlabel"))),
                builder.entry("uses", builder.list_new(lowered_object_type(builder, "jdepuse"))),
            ),
        ),
        builder.let("tgt", construct(builder, "jtarget", builder.entry("mod", builder.use("m")))),
        builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
        builder.let(
            "sc",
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
            "ctx",
            builder.call(
                builder.eval_builtin("expr_context"),
                builder.record(
                    builder.entry("scope", builder.use("sc")),
                    builder.entry(
                        "target", builder.module_builder.as_(builder.use("tgt"), builder.module_builder.eval_target())
                    ),
                    builder.entry("vx", builder.use("vx")),
                    builder.entry("exception_type", builder.module_builder.option_none_type()),
                ),
            ),
        ),
        builder.call_method(builder.use("m"), "set_xx", builder.use("ctx")),
    ]


# how js compiles a function dependency (`tm.dep_compile`): a unit is a `jfunc`, the symbol a js identifier
_DEPENDENCY_COMPILE = tm.DependencyCompile(
    "jfunc", "$", lambda builder, field: _module_new_statements(builder, field("id")), lambda builder, field: ()
)


# Each js type's own identity marker: a type that stands in for another (a global) answers every aspect of
# the type it holds except these, so it never passes for that type.
TYPE_IDENTITY_MARKERS = [
    "jnumber_m",
    "jbigint_m",
    "jbool_m",
    "jstring_m",
    "jnull_m",
    "jundef_m",
    "jvoid_m",
    "jany_m",
    "jfn_m",
    "jctor_m",
    "jglobal_m",
    "jfdep_m",
    "jddep_m",
    "jarray_m",
    "jcursor_m",
    "jrec_m",
    "jmethod_m",
    "jobj_m",
    "junion_m",
    "jtagged_m",
    "jimpl_m",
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
    """`op_` on `obj` values: both operands converted to this type (`outer`), the result a pure expression of type
    `rty`; `expr_of(a, b)` gives the expression (an expr) from the operands' expressions.
    """
    items = [("o1", cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "base")))]
    if not unary:
        items.append(
            ("o2", cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "reference")))
        )
    statements = deferred_method(builder, code_value_type(builder), *items)
    statements.append(builder.let("out", _instructions_new(builder)))
    statements.append(_append_code(builder, builder.use("out"), code_value_code(builder, builder.use("o1"))))
    if not unary:
        statements.append(_append_code(builder, builder.use("out"), code_value_code(builder, builder.use("o2"))))
    first_expr = _js_value_expr(builder, builder.use("o1"))
    second_expr = None if unary else _js_value_expr(builder, builder.use("o2"))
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
    """Short-circuiting `op_` (`and`/`or`) on bools: the left operand lands in a fresh `var`, and the right
    operand's statements run, assigning it, only when `test` (`r` or `!r`) holds."""
    out.append(
        builder.implement_interface(
            builder.use("jt_bool"),
            operator_interface(builder, operator_name),
            builder.entry(
                operator_name,
                body(
                    builder,
                    *deferred_method(
                        builder,
                        code_value_type(builder),
                        (
                            "o1",
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "base")),
                        ),
                        (
                            "o2",
                            cast_value(
                                builder, xx(builder), loc(builder), outer(builder), argument(builder, "reference")
                            ),
                        ),
                    ),
                    builder.let("r", _fresh(builder, _current_module(builder))),
                    builder.let("out", _instructions_new(builder)),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("o1"))),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            _concatenate(
                                builder,
                                "var ",
                                builder.use("r"),
                                " = ",
                                _js_value_expr(builder, builder.use("o1")),
                                ";",
                            ),
                            loc(builder),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder, _concatenate(builder, "if (", test(builder.use("r")), ") {"), loc(builder)
                        ),
                    ),
                    builder.let("ro", _instructions_new(builder)),
                    _append_code(builder, builder.use("ro"), code_value_code(builder, builder.use("o2"))),
                    push(
                        builder,
                        builder.use("ro"),
                        _instruction(
                            builder,
                            _concatenate(
                                builder, builder.use("r"), " = ", _js_value_expr(builder, builder.use("o2")), ";"
                            ),
                            loc(builder),
                        ),
                    ),
                    _push_indented(builder, builder.use("ro"), builder.string_constant(""), "  "),
                    push(
                        builder, builder.use("out"), _instruction(builder, builder.string_constant("}"), loc(builder))
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                _code_of(builder, builder.use("out")),
                                _js_value(builder, outer(builder), builder.use("r"), True),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


# The js types whose values sit in their slot (a variable, a field, an element) by value: a reference to such a place
# is the value itself, so a mutable reference to it cannot be kept (`_reference_impl`). Every other js type's values
# are object references (an array, an object, a method, a union or tagged value): a reference to the place is the
# object. `any` may hold a primitive, so it is a slot type.
_SLOT_TYPES = frozenset(["jt_number", "jt_bigint", "jt_bool", "jt_string", "jt_any"])


def _reference_implementation(builder, out, object_name, slot):
    """The compiler's reference aspect for the type `obj` (target_mb.reference_value_impl, js's value model): a place
    is a `jval` that can be assigned to (a variable, field or element); a kept reference is the same expression no
    longer marked a place. `slot`: a mutable reference to an `obj` place cannot be kept (`_SLOT_TYPES`)."""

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

    tm.reference_value_implementation(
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
    """Assignment to an `obj` place (a variable, field or element): `target = value;`, the value converted to the
    place's type."""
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
                            "t",
                            tm.as_eresult(
                                builder,
                                builder.module_builder.labeled(
                                    "__tpl",
                                    builder.sequence(
                                        builder.let(
                                            "__t0",
                                            tm.must_ok(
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
                                                    _js_value_of(builder, builder.use("__t0")), "place", builder.tuple()
                                                )
                                            ),
                                            tm.fail_error(
                                                builder,
                                                loc(builder),
                                                "js: this value is not a variable, field or element",
                                            ),
                                        ),
                                        builder.module_builder.return_to("__tpl", builder.use("__t0")),
                                    ),
                                ),
                                code_value_type(builder),
                            ),
                        ),
                        (
                            "v",
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                        ),
                    ),
                    builder.let("out", _instructions_new(builder)),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("t"))),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            _concatenate(
                                builder,
                                _js_value_expr(builder, builder.use("t")),
                                " = ",
                                _js_value_expr(builder, builder.use("v")),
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
    """A js value type: `desc`, its own identity `marker` (implemented with `marker_fields`, pairs of a marker method
    and its value), `jtype_m` (its runtime tag), `bind`, `initial_bind` (a parameter's slot, a `jbinding`, is its
    binding), `set` and the reference aspect (its storage class from `_SLOT_TYPES`), plus `aspect_ids` (implemented by
    the caller);
    `cast_to`: its (`can_cast_to`, `cast_to`) bodies, when its values convert to other types.
    """
    self_type(
        builder,
        out,
        object_name,
        description,
        builder.aspect_dispatch(
            lower_use(builder, "jtype_m_id"),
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
            object_type(builder, "jtype_m"),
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
                    builder.module_builder.eval_binding(), reinterpret(builder, argument(builder, "slot"), "jbinding")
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
        builder.equal(builder.call_method(builder.use("l"), "to_float", builder.types_double()), builder.use("d")),
        to_string(builder, builder.use("l")),
        to_string(builder, builder.use("d")),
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
                            builder.call_method(builder.use("l"), "to_float", builder.types_double()), builder.use("d")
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
                "__x",
                None,
                builder.entry("some", to_string(builder, builder.use("__x"))),
                builder.entry("none", to_string(builder, builder.use("l"))),
            ),
            "n",
        )
    return builder.sequence(
        builder.let("d", _constant_double(builder, argument(builder, "cv"))),
        builder.let("l", builder.call_method(builder.use("d"), "trunc", builder.module_builder.types_long())),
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
    (`_conv_methods`): `b.wrap(bigint)`, `x.to_float(number)`, `n.trunc(bigint)`."""
    _conversion_methods(builder, out)
    for object_name, description, marker, conversions, bigint in [
        ("jt_number", "number", "jnumber_m", ["to_float", "trunc"], False),
        ("jt_bigint", "bigint", "jbigint_m", ["wrap", "to_float"], True),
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
        tm.method_fields(
            builder, out, object_name, [(method_name, "jconv_" + method_name) for method_name in conversions]
        )


def _conversion_methods(builder, out):
    """The lossy conversions as methods on number and bigint values (`as` only converts losslessly), each taking the
    js type it converts to: `wrap(bigint)` on a bigint (every bigint fits: the value itself), `to_float(number)` on
    either (`Number(b)`; a number is itself) and `trunc(bigint)` on a number (`BigInt(Math.trunc(n))`). One bound
    method type each (`jconv_wrap`, `jconv_to_float`, `jconv_trunc`)."""
    receiver = builder.use("rc")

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
        object_name = "jconv_" + operator_name
        tm.method_type(builder, out, object_name, "js conversion " + operator_name)
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                aspect_interface(builder, "function"),
                builder.entry(
                    "call",
                    body(
                        builder,
                        *tm.const_type_argument(builder, "js conversion", argument(builder, "argument"), "to"),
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
                            "rc",
                            code_value_of(
                                builder,
                                code_value_code(builder, argument(builder, "function")),
                                code_value_value(builder, tm.receiver_of(builder)),
                            ),
                        ),
                        *statements,
                    ),
                ),
                builder.entry("exception_type", builder.option_type_lowered_none()),
            )
        )

    conversion("wrap", "jbigint_m", "bigint", builder.return_(ok_code_value(builder, receiver)))
    conversion(
        "to_float",
        "jnumber_m",
        "number",
        builder.if_only(
            has_aspect(builder, xx(builder), code_value_value_type(builder, receiver), "jnumber_m"),
            return_method(builder, ok_code_value(builder, receiver)),
        ),
        builder.return_(converted("Number(", ")")),
    )
    conversion("trunc", "jbigint_m", "bigint", builder.return_(converted("BigInt(Math.trunc(", "))")))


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
        "jt_bool",
        builder.string("bool"),
        "jbool_m",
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
            builder.let("st", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("st")),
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
                                        builder.use("st"),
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
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "jbool_m"))),
        builder.string_constant("boolean"),
    )
    _short_circuit_implementation(builder, out, "and", lambda result: result)
    _short_circuit_implementation(builder, out, "or", lambda result: _concatenate(builder, "!", result))
    _operator_implementation(
        builder,
        out,
        "jt_bool",
        "xor",
        outer(builder),
        lambda left, right: _concatenate(builder, "(", left, " !== ", right, ")"),
    )
    _equality_implementations(builder, out, "jt_bool")
    _operator_implementation(
        builder,
        out,
        "jt_bool",
        "bit_not",
        outer(builder),
        lambda left, right: _concatenate(builder, "(!", left, ")"),
        unary=True,
    )

    _js_type(
        builder,
        out,
        "jt_string",
        builder.string("string"),
        "jstring_m",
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
            builder.let("st", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("st")),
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
                            host_call(builder, "h_str_lit", _constant_string(builder, argument(builder, "cv"))),
                        ),
                    ),
                )
            ),
        ),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "jstring_m"))),
        builder.string_constant("string"),
    )
    _operator_implementation(
        builder,
        out,
        "jt_string",
        "add",
        outer(builder),
        lambda left, right: _concatenate(builder, "(", left, " + ", right, ")"),
    )
    for o, js_operator in COMPARE_OPERATORS.items():
        _operator_implementation(
            builder,
            out,
            "jt_string",
            o,
            _bool_type(builder),
            lambda left, right, js_operator=js_operator: _concatenate(
                builder, "(", left, " " + js_operator + " ", right, ")"
            ),
        )
    out.append(
        builder.implement_interface(
            builder.use("jt_string"),
            aspect_interface(builder, "field"),
            builder.entry(
                "field",
                body(
                    builder,
                    _receiver_result(builder),
                    builder.if_only(
                        builder.not_(tm.key_equals(builder, argument(builder, "key"), "length")),
                        _key_miss(builder, "js: a string's only field is length"),
                    ),
                    builder.let("v", unwrap_code_value_method(builder, builder.use("v__r"))),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, builder.use("v")),
                                _js_value(
                                    builder,
                                    _unit_type(builder, "jt_number"),
                                    _concatenate(builder, _js_value_expr(builder, builder.use("v")), ".length"),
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
        ("jt_null", "jnull_m", "null"),
        ("jt_undefined", "jundef_m", "undefined"),
    ]:
        empty = body(
            builder,
            builder.if_only(
                builder.not_(builder.field(tm.tuple_types(builder, xx(builder), source_type(builder)), "is_some")),
                return_method(builder, bool_false(builder)),
            ),
            count_let(builder, "ne"),
            count_loop(
                builder,
                "ne",
                builder.field(tm.tuple_types(builder, xx(builder), source_type(builder)), "value"),
            ),
            builder.return_(builder.equal(builder.field(builder.use("ne"), "v"), number(builder, 0))),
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
        "jt_void",
        builder.string("void"),
        builder.aspect_dispatch(lower_use(builder, "jvoid_m_id")),
        builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
        cast_to_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "jvoid_m"))),
    )
    out.append(builder.implement_interface(builder.use("jt_void"), object_type(builder, "jvoid_m")))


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
        "jt_any",
        builder.string("any"),
        "jany_m",
        [operator_id(builder, "eq"), operator_id(builder, "ne")],
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                    has_aspect(builder, xx(builder), source_type(builder), "jtype_m"),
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
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "jany_m"))),
        builder.string_constant("any"),
    )
    _equality_implementations(builder, out, "jt_any")
    tm.named_conversion(
        builder,
        out,
        "any_cast_b",
        "js.any_cast",
        lambda value_type: has_aspect(builder, xx(builder), value_type, "jany_m"),
        lambda to: has_aspect(builder, xx(builder), to, "jtype_m"),
        retag,
    )


def _host_callable(builder, out, host_name, object_name):
    """`h_fn`/`h_ctor{params, ret, throws}`: a function (constructor) type over host values."""
    tm.function_definition(
        builder,
        out,
        "js",
        host_name,
        builder.record(
            builder.entry("params", builder.list_type(eval_type(builder))),
            builder.entry("ret", eval_type(builder)),
            builder.entry("throws", builder.call(builder.module_builder.types_option(), eval_type(builder))),
        ),
        eval_type(builder),
    )
    tm.function_implementation(
        builder,
        out,
        host_name,
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    builder.call(
                        builder.field(builder.lower_use("k"), object_name + "_new"),
                        builder.record(
                            builder.entry("params", argument(builder, "params")),
                            builder.entry("ret", argument(builder, "ret")),
                            builder.entry("throws", argument(builder, "throws")),
                        ),
                    ),
                    eval_type(builder),
                )
            ),
        ),
    )


def _canonical(builder, entries, *, as_variants=False):
    """Host statements binding `keys` (canonical order) and `elems` (their types) over the host list `entries` of
    `{key, ty}`; `kv`: bind `vs`, the `{key, ty}` list in that order, instead of `elems`."""
    out = [
        builder.let("__ks", builder.list_new(builder.module_builder.types_constkey())),
        builder.let("__by", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
        builder.foreach(
            entries,
            "__en",
            builder.sequence(
                push(builder, builder.use("__ks"), builder.field(builder.use("__en"), "key")),
                builder.call_method(
                    builder.use("__by"),
                    "put",
                    builder.tuple(builder.field(builder.use("__en"), "key"), builder.field(builder.use("__en"), "ty")),
                ),
            ),
        ),
        builder.let("keys", builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("__ks"))),
    ]
    if as_variants:
        out += [
            builder.let("vs", builder.list_new(_variant_entry_type(builder))),
            builder.foreach(
                builder.use("keys"),
                "__k",
                push(
                    builder,
                    builder.use("vs"),
                    builder.record(
                        builder.entry("key", builder.use("__k")),
                        builder.entry("ty", builder.call_method(builder.use("__by"), "get", builder.use("__k"))),
                    ),
                ),
            ),
        ]
    else:
        out += [
            builder.let("elems", builder.list_new(eval_type(builder))),
            builder.foreach(
                builder.use("keys"),
                "__k",
                push(
                    builder, builder.use("elems"), builder.call_method(builder.use("__by"), "get", builder.use("__k"))
                ),
            ),
        ]
    return out


def _host_type_functions(builder, out):
    """`h_object{name}`, `h_array{elem}`, `h_union{variants: [{key, ty}, ...]}` and `h_members{object, fields,
    methods}` (lists of `{name, ty}`): the type factories `object`, `array`, `union` and `members` over host values
    (a computed name, dynamic types, lists), for host code building types from a spec; `object` must be a js.object
    type (a library's misuse otherwise). Likewise `h_tagged{variants}`, `h_tagged_declare{name}`, `h_tagged_impl{ty,
    variants}`, `h_record_declare{name}` and `h_record_impl{rec, fields}` (`variants`/`fields` lists of `{key, ty}`,
    in any order: the types order them canonically, as the const factories do), and `h_variant{ty, key}`, the
    constructor's type (a callable type: its empty value is the constructor) of the variant `key` of a tagged union,
    which must have it."""
    _function_definition(
        builder, out, "h_tagged", builder.record(builder.entry("variants", _variants_type(builder))), eval_type(builder)
    )
    function_implementation(
        builder,
        out,
        "h_tagged",
        body(
            builder,
            *_canonical(builder, argument(builder, "variants"), as_variants=True),
            builder.return_(
                builder.module_builder.as_(
                    _tagged_new(
                        builder,
                        builder.option_none(string_type(builder)),
                        builder.not_(bool_false(builder)),
                        builder.use("vs"),
                    ),
                    eval_type(builder),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        out,
        "h_tagged_declare",
        builder.record(builder.entry("name", string_type(builder))),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "h_tagged_declare",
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
        "h_tagged_impl",
        builder.record(builder.entry("ty", eval_type(builder)), builder.entry("variants", _variants_type(builder))),
        tm.empty_tuple_type(builder),
    )
    function_implementation(
        builder,
        out,
        "h_tagged_impl",
        body(
            builder,
            *_canonical(builder, argument(builder, "variants"), as_variants=True),
            builder.call_method(
                reinterpret(builder, argument(builder, "ty"), "jt_tagged"), "set_variants", builder.use("vs")
            ),
            builder.return_(builder.tuple()),
        ),
    )
    _function_definition(
        builder,
        out,
        "h_record_declare",
        builder.record(builder.entry("name", string_type(builder))),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "h_record_declare",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(
                        builder,
                        "jt_rec",
                        builder.entry("id", tm.fresh_unique(builder)),
                        builder.entry("named", builder.option_some(string_type(builder), argument(builder, "name"))),
                        builder.entry("impl", bool_false(builder)),
                        builder.entry("keys", builder.list_new(builder.module_builder.types_constkey())),
                        builder.entry("elems", builder.list_new(eval_type(builder))),
                    ),
                    eval_type(builder),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        out,
        "h_record_impl",
        builder.record(builder.entry("rec", eval_type(builder)), builder.entry("fields", _variants_type(builder))),
        tm.empty_tuple_type(builder),
    )
    function_implementation(
        builder,
        out,
        "h_record_impl",
        body(
            builder,
            *_canonical(builder, argument(builder, "fields")),
            builder.call_method(
                reinterpret(builder, argument(builder, "rec"), "jt_rec"),
                "set_fields",
                builder.record(
                    builder.entry("keys", builder.use("keys")), builder.entry("elems", builder.use("elems"))
                ),
            ),
            builder.return_(builder.tuple()),
        ),
    )
    _function_definition(
        builder,
        out,
        "h_variant",
        builder.record(
            builder.entry("ty", eval_type(builder)), builder.entry("key", builder.module_builder.types_constkey())
        ),
        eval_type(builder),
    )
    function_implementation(
        builder,
        out,
        "h_variant",
        body(
            builder,
            builder.let("i", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.let("found", builder.list_new(eval_type(builder))),
            builder.foreach(
                builder.call_method(
                    reinterpret(builder, argument(builder, "ty"), "jt_tagged"), "variants", builder.tuple()
                ),
                "vr",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.field(builder.use("vr"), "key"), argument(builder, "key")),
                        push(
                            builder,
                            builder.use("found"),
                            builder.module_builder.as_(
                                construct(
                                    builder,
                                    "jt_variant",
                                    builder.entry("ty", argument(builder, "ty")),
                                    builder.entry("key", argument(builder, "key")),
                                    builder.entry("index", builder.field(builder.use("i"), "v")),
                                    builder.entry("payload", builder.field(builder.use("vr"), "ty")),
                                ),
                                eval_type(builder),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("i"), "v")),
                ),
            ),
            builder.if_only(
                builder.equal(_count(builder, builder.use("found")), builder.int_of(0)),
                builder.module_builder.panic(
                    builder.concatenate(
                        builder.string("js h_variant: the tagged union has no variant "),
                        tm.key_string(builder, argument(builder, "key")),
                    )
                ),
            ),
            builder.return_(builder.call_method(builder.use("found"), "get", builder.int_of(0))),
        ),
    )
    _function_definition(
        builder, out, "h_object", builder.record(builder.entry("name", string_type(builder))), eval_type(builder)
    )
    function_implementation(
        builder,
        out,
        "h_object",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(
                        builder,
                        "jt_obj",
                        builder.entry("id", tm.fresh_unique(builder)),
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
        builder, out, "h_array", builder.record(builder.entry("elem", eval_type(builder))), eval_type(builder)
    )
    function_implementation(
        builder,
        out,
        "h_array",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(builder, "jt_array", builder.entry("elem", argument(builder, "elem"))), eval_type(builder)
                )
            ),
        ),
    )
    _function_definition(
        builder, out, "h_union", builder.record(builder.entry("variants", _variants_type(builder))), eval_type(builder)
    )
    function_implementation(
        builder,
        out,
        "h_union",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(builder, "jt_union", builder.entry("variants", argument(builder, "variants"))),
                    eval_type(builder),
                )
            ),
        ),
    )
    _function_definition(
        builder,
        out,
        "h_members",
        builder.record(
            builder.entry("object", eval_type(builder)),
            builder.entry("fields", builder.list_type(_declared_type(builder))),
            builder.entry("methods", builder.list_type(_declared_type(builder))),
        ),
        tm.empty_tuple_type(builder),
    )
    function_implementation(
        builder,
        out,
        "h_members",
        body(
            builder,
            builder.let("oo", reinterpret(builder, argument(builder, "object"), "jt_obj")),
            *[
                builder.foreach(
                    argument(builder, kind),
                    "en",
                    builder.call_method(
                        builder.use("oo"),
                        "add_" + kind,
                        _member_declared(
                            builder, builder.field(builder.use("en"), "name"), builder.field(builder.use("en"), "ty")
                        ),
                    ),
                )
                for kind in ["fields", "methods"]
            ],
            builder.return_(builder.tuple()),
        ),
    )


def _same_types(builder, left_types, right_types):
    """Whether the type lists `xs` and `ys` are pairwise equal."""
    return body(
        builder,
        count_let(builder, "__n1"),
        count_loop(builder, "__n1", left_types),
        count_let(builder, "__n2"),
        count_loop(builder, "__n2", right_types),
        builder.if_only(
            builder.not_(
                builder.equal(builder.field(builder.use("__n1"), "v"), builder.field(builder.use("__n2"), "v"))
            ),
            return_method(builder, bool_false(builder)),
        ),
        builder.let("__i", builder.record(builder.entry("v", builder.int_of(0)))),
        builder.foreach(
            left_types,
            "__x",
            builder.sequence(
                builder.if_only(
                    builder.not_(
                        is_equal(
                            builder,
                            xx(builder),
                            builder.use("__x"),
                            builder.call_method(right_types, "get", builder.field(builder.use("__i"), "v")),
                        )
                    ),
                    return_method(builder, bool_false(builder)),
                ),
                builder.increment(builder.field(builder.use("__i"), "v")),
            ),
        ),
        builder.return_(builder.not_(bool_false(builder))),
    )


def _same_option_type(builder, left, right):
    """Whether the optional types `a_` and `b_` are both absent or both the same type."""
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
    """A js function (`jt_fn{params, ret}`, `ret` possibly `void`) or constructor (`jt_ctor{params, ret}`): a call
    converts each argument to its parameter's type; a constructor's call is `new`."""
    _js_type(
        builder,
        out,
        object_name,
        builder.sequence(
            builder.let("__ds", builder.list_new(string_type(builder))),
            builder.foreach(
                inner_field(builder, "params"),
                "__p",
                push(builder, builder.use("__ds"), type_description(builder, builder.use("__p"))),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string(description + "("),
                    builder.join(builder.use("__ds"), ", "),
                    builder.string(") -> "),
                    type_description(builder, inner_field(builder, "ret")),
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
                        inner_field(builder, "ret"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), marker, "ret"),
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
                    inner_field(builder, "params"),
                    aspect_call(builder, xx(builder), argument(builder, "other"), marker, "params"),
                )
            ),
        ),
        builder.string_constant("function"),
        [
            ("params", inner_field(builder, "params")),
            ("ret", inner_field(builder, "ret")),
            ("throws", inner_field(builder, "throws")),
        ],
    )
    _equality_implementations(builder, out, object_name)
    _function_call_implementation(
        builder,
        out,
        object_name,
        inner_field(builder, "params"),
        inner_field(builder, "ret"),
        _concatenate(
            builder,
            "new " if is_new else "",
            _js_value_expr(builder, builder.use("f")),
            "(",
            builder.join(builder.use("args"), ", "),
            ")",
        ),
        *_callee_cast(builder, outer(builder)),
        exception_type=inner_field(builder, "throws"),
    )


def _global_type(builder, out):
    """`jglobal{name, ty}`: the type of a declaration naming the js variable or global `name` of type `ty` (its
    values are empties: the declaration is the lowering wrapper over the type). It stands in for `ty`
    (`_stand_in_dispatch`): used, it is that variable, a place.
    """
    self_type(
        builder,
        out,
        "jglobal",
        builder.concatenate(
            builder.string("js global "),
            inner_field(builder, "name"),
            builder.string(": "),
            type_description(builder, inner_field(builder, "ty")),
        ),
        _stand_in_dispatch(builder, "jglobal_m", inner_field(builder, "ty")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                    type_can_cast_from(
                        builder, xx(builder), loc(builder), argument(builder, "dest_type"), inner_field(builder, "ty")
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
                        _js_value(builder, inner_field(builder, "ty"), inner_field(builder, "name"), False, True),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "jglobal_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "ty"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "jglobal_m", "ty"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("jglobal"),
            object_type(builder, "jglobal_m"),
            builder.entry("name", inner_field(builder, "name")),
            builder.entry("ty", inner_field(builder, "ty")),
        )
    )


def _function_dependency_fields(builder):
    return [
        ("id", tm.unique_type(builder)),
        ("name", string_type(builder)),
        ("params", builder.list_type(string_type(builder))),
        ("ty", eval_type(builder)),
        ("cell", object_type(builder, "jcell")),
    ]


def _function_dependency_type(builder, out):
    """`jfdep{id, name, params, ty, cell}`: a function dependency (`func_declare{name, params, ty}`, given its
    body once by `func_impl{dep, body}`, compiled then into its cell's unit, in a builder of its own), module-free:
    its values are empties (the dependency is the lowering wrapper over the type), standing in for `ty`
    (`_stand_in_dispatch`); used in a body, the builder records the cell (the assembler takes the unit from it) and it
    is the function symbol by identity (a dependency never implemented is found at assembly); its body's compile
    errors are the first use's.
    """
    fields = _function_dependency_fields(builder)
    define_object(
        builder,
        out,
        "jfdep",
        "js function dependency",
        builder.record(*[builder.entry(field_name, field_type) for field_name, field_type in fields]),
    )
    out.append(
        builder.implement_interface(
            builder.use("jfdep"),
            object_type(builder, "jfdep_m"),
            *[builder.entry(field_name, inner_field(builder, field_name)) for field_name, _ in fields],
        )
    )
    self_type(
        builder,
        out,
        "jfdep",
        builder.concatenate(
            builder.string("js function dependency "),
            inner_field(builder, "name"),
            builder.string(": "),
            type_description(builder, inner_field(builder, "ty")),
        ),
        _stand_in_dispatch(builder, "jfdep_m", inner_field(builder, "ty")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                    type_can_cast_from(
                        builder, xx(builder), loc(builder), argument(builder, "dest_type"), inner_field(builder, "ty")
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
            # (a dependency used before it is implemented is found at assembly: `jneeds.gather`)
            builder.let("mod", _current_module(builder)),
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
                builder.use("mod"),
                "use_cell",
                builder.record(builder.entry("cell", inner_field(builder, "cell")), builder.entry("loc", loc(builder))),
            ),
            builder.let("sym", _symbol_of(builder, inner_field(builder, "name"), inner_field(builder, "id"))),
            builder.return_(
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    argument(builder, "dest_type"),
                    code_value_of(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        _js_value(builder, inner_field(builder, "ty"), builder.use("sym")),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "jfdep_m"),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "jfdep_m", "id"),
                    ),
                )
            ),
        ),
    )
    tm.dependency_declare_implementation(
        builder,
        out,
        "jfdep",
        "js",
        declare_fields=(
            builder.entry("cell", tm.cell_new(builder, "jcell", builder.use("__fid"), argument(builder, "name"))),
        ),
        compile_body=lambda builder, field: tm.dependency_compile(
            builder,
            _DEPENDENCY_COMPILE,
            field,
            lambda errors: builder.sequence(builder.call_method(field("cell"), "set_errs", errors), builder.sequence()),
        ),
    )


# The typed arrays a data dependency may be (`_ddep_type`), by constructor name: their elements' range. A value is a
# host `int`, so the element types holding wider values (Uint32Array, the 64-bit ones) are absent.
TYPED_ARRAYS = [
    ("Int8Array", -128, 127),
    ("Uint8Array", 0, 255),
    ("Int16Array", -32768, 32767),
    ("Uint16Array", 0, 65535),
    ("Int32Array", -2147483648, 2147483647),
]


def _data_dependency_fields(builder):
    return [
        ("id", tm.unique_type(builder)),
        ("name", string_type(builder)),
        ("ty", eval_type(builder)),
        ("values", builder.list_type(int_type(builder))),
        ("cell", object_type(builder, "jcell")),
    ]


def _data_dependency_type(builder, out):
    """`jddep{id, name, ty, values, cell}`: constant data as a dependency (`data_dep{name, ty, values}`), module-free:
    the typed array `ty` (an object type named after one of TYPED_ARRAYS' constructors, `uint8array`/`int32array`'s
    types) holding the integers `values`. Its values are empties (the dependency is the lowering wrapper over the
    type) standing in for `ty` (`_stand_in_dispatch`): used in a body, the dependency is a unit of its own (its cell,
    like a function dependency's: one line, `const <symbol> = new <ty>([values]);`, the symbol by identity), the body
    records the cell (the assembler renders each unit once, among the functions) and the use is the symbol, the same
    array every time (never a copy). A value out of the element type's range is the use's error (`h_ddep_init`, kept
    in the cell: every use fails with it)."""
    fields = _data_dependency_fields(builder)
    _function_definition(
        builder,
        out,
        "h_ddep_init",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("values", builder.list_type(int_type(builder))),
        ),
        string_type(builder),
    )
    tm.function_fails(builder, "h_ddep_init")
    known = ", ".join(name for name, _, _ in TYPED_ARRAYS)
    checks = [
        builder.if_only(
            builder.equal(builder.use("tname"), builder.string(name)),
            builder.sequence(
                builder.module_builder.set(_cell_value(builder, "lo"), builder.int_of(low)),
                builder.module_builder.set(_cell_value(builder, "hi"), builder.int_of(high)),
                builder.module_builder.set(_cell_value(builder, "known"), tm.bool_true(builder)),
            ),
        )
        for name, low, high in TYPED_ARRAYS
    ]
    function_implementation(
        builder,
        out,
        "h_ddep_init",
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "ty"), "jobj_m")),
                tm.fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("js data_dep ty must be a typed array type, not "),
                        type_description(builder, argument(builder, "ty")),
                    ),
                ),
            ),
            builder.let("tname", aspect_call(builder, xx(builder), argument(builder, "ty"), "jobj_m", "name")),
            _cell(builder, "lo", builder.int_of(0)),
            _cell(builder, "hi", builder.int_of(0)),
            _cell(builder, "known", tm.bool_false(builder)),
            *checks,
            builder.if_only(
                builder.not_(_cell_value(builder, "known")),
                tm.fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("js data_dep ty must be a typed array type (" + known + "), not "),
                        builder.use("tname"),
                    ),
                ),
            ),
            # every value is checked before any failure leaves: the errors of all of them are the use's
            tm.gather_let(builder, "__ddc"),
            builder.let("texts", builder.list_new(string_type(builder))),
            builder.foreach(
                argument(builder, "values"),
                "v",
                builder.sequence(
                    builder.if_only(
                        or_bool(
                            builder,
                            builder.module_builder.operator_lt(builder.use("v"), _cell_value(builder, "lo")),
                            builder.module_builder.operator_gt(builder.use("v"), _cell_value(builder, "hi")),
                        ),
                        builder.sequence(
                            *tm.error_push(
                                builder,
                                "__ddc",
                                builder.concatenate(
                                    builder.string("js data_dep value "),
                                    to_string(builder, builder.use("v")),
                                    builder.string(" is out of range for "),
                                    builder.use("tname"),
                                ),
                            )
                        ),
                    ),
                    push(builder, builder.use("texts"), to_string(builder, builder.use("v"))),
                ),
            ),
            tm.fail_if_any(builder, builder.use("__ddc")),
            builder.return_(
                builder.concatenate(
                    builder.string("new "),
                    builder.use("tname"),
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
        "jddep",
        "js data dependency",
        builder.record(*[builder.entry(field_name, field_type) for field_name, field_type in fields]),
    )
    out.append(
        builder.implement_interface(
            builder.use("jddep"),
            object_type(builder, "jddep_m"),
            *[builder.entry(field_name, inner_field(builder, field_name)) for field_name, _ in fields],
        )
    )
    self_type(
        builder,
        out,
        "jddep",
        builder.concatenate(
            builder.string("js data dependency "),
            inner_field(builder, "name"),
            builder.string(": "),
            type_description(builder, inner_field(builder, "ty")),
        ),
        _stand_in_dispatch(builder, "jddep_m", inner_field(builder, "ty")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                    type_can_cast_from(
                        builder, xx(builder), loc(builder), argument(builder, "dest_type"), inner_field(builder, "ty")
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
            builder.let("mod", _current_module(builder)),
            builder.let("cell", inner_field(builder, "cell")),
            builder.let("sym", tm.symbol_of(builder, inner_field(builder, "name"), inner_field(builder, "id"), "$")),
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
                        "init",
                        builder.match_eresult(
                            host_call_record(
                                builder,
                                "h_ddep_init",
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("ty", inner_field(builder, "ty")),
                                builder.entry("values", inner_field(builder, "values")),
                            ),
                            "__i",
                            builder.use("__i"),
                            builder.sequence(
                                builder.call_method(builder.use("cell"), "set_errs", builder.use("__i")),
                                return_method(
                                    builder, builder.eresult_errors(code_value_type(builder), builder.use("__i"))
                                ),
                            ),
                        ),
                    ),
                    # the unit's needs: its own (the assembler takes a unit from the needs listing it)
                    builder.let(
                        "__dn",
                        construct(
                            builder,
                            "jneeds",
                            builder.entry("id", tm.fresh_unique(builder)),
                            builder.entry("funcs", builder.list_new(lowered_object_type(builder, "jfunc"))),
                            builder.entry("stmts", _text_new(builder)),
                            builder.entry("uses", builder.list_new(lowered_object_type(builder, "jdepuse"))),
                        ),
                    ),
                    builder.let("__dt", _text_new(builder)),
                    _add_plain(
                        builder,
                        builder.use("__dt"),
                        builder.concatenate(
                            builder.string("const "),
                            builder.use("sym"),
                            builder.string(" = "),
                            builder.use("init"),
                            builder.string(";"),
                        ),
                    ),
                    builder.let(
                        "__du",
                        construct(
                            builder,
                            "jfunc",
                            builder.entry("sym", builder.use("sym")),
                            builder.entry("name", inner_field(builder, "name")),
                            builder.entry("text", builder.use("__dt")),
                            builder.entry("needs", tm.object_value(builder, "jneeds", builder.use("__dn"))),
                        ),
                    ),
                    push(
                        builder, builder.call_method(builder.use("__dn"), "funcs", builder.tuple()), builder.use("__du")
                    ),
                    builder.call_method(
                        builder.use("cell"), "set_unit", tm.object_value(builder, "jfunc", builder.use("__du"))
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
                builder.use("mod"),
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
                        _js_value(builder, inner_field(builder, "ty"), builder.use("sym")),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "jddep_m"),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "jddep_m", "id"),
                    ),
                )
            ),
        ),
    )
    # `data_dep{name, ty, values}`: the dependency, as its lowering wrapper (a host value; lowered into a body, the
    # array)
    _function_definition(
        builder,
        out,
        "c_data_dep",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("values", builder.list_type(int_type(builder))),
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        out,
        "c_data_dep",
        body(
            builder,
            builder.return_(
                tm.lower_wrapper(
                    builder,
                    builder.module_builder.labeled(
                        "__dd",
                        builder.sequence(
                            builder.let("__did", tm.fresh_unique(builder)),
                            builder.module_builder.return_to(
                                "__dd",
                                construct(
                                    builder,
                                    "jddep",
                                    builder.entry("id", builder.use("__did")),
                                    builder.entry("name", argument(builder, "name")),
                                    builder.entry("ty", argument(builder, "ty")),
                                    builder.entry("values", argument(builder, "values")),
                                    builder.entry(
                                        "cell",
                                        tm.cell_new(builder, "jcell", builder.use("__did"), argument(builder, "name")),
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
    """The artifact exporter of declared object types (`jobj_exporter`). An object type may refer to itself through its
    members, so it exports independently, the way the compiler's own recursive types do: the first export reserves
    the type's artifact id (kept on the type) and stores its body, any later one (a cycle back to it) is a reference
    to that id. The body's data is `{name, fields, methods}`, each member `{name, ty}` with `ty` the member type's
    artifact; its exporter is this exporter object. Import creates the type, registers it under its id before
    importing the member types (so a cycle back resolves to it), then attaches the members.
    """
    artifact_type = builder.module_builder.builtin("types", "artifact")
    object_type = builder.module_builder.builtin("types", "object")
    json_type = builder.module_builder.builtin("types", "json_value")
    artifact_context = builder.field(xx(builder), "vx", "ix")
    exporter_interface = builder.eval_builtin("artifact_exporter")

    def json_string(value):
        return builder.call(builder.eval_builtin("json_string"), value)

    def member_json(kind):
        """The members `kind` of `o` as a json array, an eresult: every member is exported before any failure
        leaves, the errors of all of them together."""
        collector = "__mjc_" + kind
        whole = "__mjw_" + kind
        part = "__mjp_" + kind
        fail = tm.fail_collect(builder, collector, builder.module_builder.return_label(part))
        return builder.module_builder.labeled(
            whole,
            builder.sequence(
                tm.gather_let(builder, collector),
                builder.let("__arr", builder.list_new(json_type)),
                builder.foreach(
                    builder.call_method(builder.use("o"), kind, builder.tuple()),
                    "mb",
                    builder.module_builder.labeled(
                        part,
                        builder.sequence(
                            builder.let(
                                "ex",
                                interface_call(
                                    builder,
                                    builder.module_builder.eval_type(),
                                    "artifact_exporter",
                                    builder.field(builder.use("mb"), "ty"),
                                    xx(builder),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("ex"), "is_some")),
                                fail(
                                    builder.concatenate(
                                        builder.string("js: member type of "),
                                        builder.field(builder.use("mb"), "name"),
                                        builder.string(" cannot be exported"),
                                    )
                                ),
                            ),
                            builder.let(
                                "ma",
                                tm.unwrap_or(
                                    builder,
                                    interface_call(
                                        builder,
                                        exporter_interface,
                                        "export",
                                        builder.field(builder.use("ex"), "value"),
                                        builder.record(
                                            builder.entry("xx", xx(builder)),
                                            builder.entry("loc", loc(builder)),
                                            builder.entry(
                                                "value", as_object(builder, builder.field(builder.use("mb"), "ty"))
                                            ),
                                        ),
                                    ),
                                    fail,
                                ),
                            ),
                            push(
                                builder,
                                builder.use("__arr"),
                                builder.call(
                                    builder.eval_builtin("json_object"),
                                    builder.map_new(
                                        string_type(builder),
                                        json_type,
                                        builder.entry("name", json_string(builder.field(builder.use("mb"), "name"))),
                                        builder.entry(
                                            "ty",
                                            builder.call(
                                                builder.eval_builtin("artifact_json_encode"), builder.use("ma")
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
                        json_type, builder.call(builder.eval_builtin("json_array"), builder.use("__arr"))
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
            builder.use("jobj_exporter"),
            exporter_interface,
            builder.entry(
                "export",
                body(
                    builder,
                    builder.let("o", reinterpret(builder, argument(builder, "value"), "jt_obj")),
                    builder.let("known", builder.call_method(builder.use("o"), "artifact_id", builder.tuple())),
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
                    builder.call_method(builder.use("o"), "set_artifact_id", builder.use("id")),
                    # the identity, exported as the unique's own artifact: the exporter of the unique value (its
                    # constant form's artifact aspect), not of the unique type
                    builder.let(
                        "uex",
                        tm.interface_call_no_argument(
                            builder,
                            tm.aspect_interface(builder, "artifact"),
                            "exporter",
                            builder.field(
                                tm.aspect_lookup(
                                    builder,
                                    xx(builder),
                                    tm.interface_call(
                                        builder,
                                        tm.aspect_interface(builder, "dynamic_const"),
                                        "const_form",
                                        builder.field(
                                            tm.aspect_lookup(
                                                builder,
                                                xx(builder),
                                                tm.unique_type(builder),
                                                tm.aspect_interface(builder, "dynamic_const"),
                                            ),
                                            "value",
                                        ),
                                        xx(builder),
                                    ),
                                    tm.aspect_interface(builder, "artifact"),
                                ),
                                "value",
                            ),
                        ),
                    ),
                    # The body names this exporter object: its own artifact, inline or by reference.
                    # An instance's data exports through its type's `artifact` aspect (as `artifact_exporter_impl`).
                    builder.let(
                        "sdc",
                        builder.field(
                            aspect_lookup(
                                builder,
                                xx(builder),
                                lowered_object_type(builder, "jobj_exporter"),
                                aspect_interface(builder, "dynamic_const"),
                            ),
                            "value",
                        ),
                    ),
                    builder.let(
                        "scf",
                        interface_call(
                            builder,
                            aspect_interface(builder, "dynamic_const"),
                            "const_form",
                            builder.use("sdc"),
                            xx(builder),
                        ),
                    ),
                    builder.let(
                        "sx",
                        builder.option_some(
                            exporter_interface,
                            interface_call_no_argument(
                                builder,
                                aspect_interface(builder, "artifact"),
                                "exporter",
                                builder.field(
                                    aspect_lookup(
                                        builder, xx(builder), builder.use("scf"), aspect_interface(builder, "artifact")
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
                        ("fj", member_json("fields")),
                        ("mj", member_json("methods")),
                        ("xj", member_json("index")),
                        (
                            "ida",
                            interface_call(
                                builder,
                                exporter_interface,
                                "export",
                                builder.use("uex"),
                                builder.record(
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry(
                                        "value",
                                        as_object(
                                            builder, builder.call_method(builder.use("o"), "id", builder.tuple())
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        (
                            "sa",
                            interface_call(
                                builder,
                                exporter_interface,
                                "export",
                                builder.field(builder.use("sx"), "value"),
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
                                        builder.use("ida"),
                                    ),
                                ),
                                builder.entry(
                                    "name",
                                    json_string(builder.call_method(builder.use("o"), "name", builder.tuple())),
                                ),
                                builder.entry("fields", builder.use("fj")),
                                builder.entry("methods", builder.use("mj")),
                                builder.entry("index", builder.use("xj")),
                            ),
                        ),
                    ),
                    builder.let(
                        "bex",
                        builder.match_eresult(
                            builder.call(
                                builder.module_builder.reinterpret(),
                                builder.tuple(
                                    loc(builder),
                                    builder.use("sa"),
                                    builder.module_builder.builtin("types", "artifact_inline"),
                                ),
                            ),
                            "__i",
                            builder.call(
                                builder.eval_builtin("artifact_body_exporter_body"),
                                builder.field(builder.use("__i"), "body"),
                            ),
                            builder.call(
                                builder.eval_builtin("artifact_body_exporter_source_ref"),
                                builder.field(
                                    builder.call(
                                        builder.module_builder.must_reinterpret(),
                                        builder.tuple(
                                            builder.use("sa"),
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
                                        builder.entry("exporter", builder.use("bex")),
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
                        "o",
                        construct(
                            builder,
                            "jt_obj",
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
                                        tm.unique_type(builder),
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
                                builder.entry("value", as_object(builder, builder.use("o"))),
                            ),
                        ),
                    ),
                    # every member is imported before any failure leaves: the errors of all of them together
                    tm.gather_let(builder, "__imc"),
                    *[
                        builder.foreach(
                            builder.call_method(
                                json_get(builder.use("entries"), kind, "json_array"),
                                "elements",
                                builder.tuple(),
                            ),
                            "el",
                            builder.module_builder.labeled(
                                "__iml_" + kind,
                                builder.sequence(
                                    builder.let(
                                        "me",
                                        builder.call(
                                            builder.module_builder.must_reinterpret(),
                                            builder.tuple(
                                                builder.use("el"),
                                                builder.module_builder.builtin("types", "json_object"),
                                            ),
                                        ),
                                    ),
                                    builder.let(
                                        "mt",
                                        tm.unwrap_or(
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
                                                                    builder.use("me"),
                                                                    "get",
                                                                    builder.string("ty"),
                                                                ),
                                                                "value",
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            tm.fail_collect(
                                                builder, "__imc", builder.module_builder.return_label("__iml_" + kind)
                                            ),
                                        ),
                                    ),
                                    builder.call_method(
                                        builder.use("o"),
                                        "add_" + kind,
                                        _member_declared(
                                            builder,
                                            builder.field(json_get(builder.use("me"), "name", "json_string"), "value"),
                                            builder.call(
                                                builder.module_builder.must_reinterpret(),
                                                builder.tuple(builder.use("mt"), eval_type(builder)),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        )
                        for kind in ["fields", "methods", "index"]
                    ],
                    builder.if_only(
                        builder.not_(builder.equal(builder.field(builder.use("__imc"), "len"), builder.int_of(0))),
                        return_method(builder, builder.eresult_errors(object_type, builder.use("__imc"))),
                    ),
                    builder.return_(builder.eresult_ok(object_type, as_object(builder, builder.use("o")))),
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
        builder.entry("ty", eval_type(builder)),
    )


def _member_key(builder, member):
    return builder.field(member, "key")


def _member_declared(builder, name, type_):
    """A declared member: `name` (its js name) is its key too (a declaration names the member outside)."""
    return builder.sequence(
        builder.let("__md", name),
        builder.return_(
            builder.record(
                builder.entry(
                    "key", builder.module_builder.as_(builder.use("__md"), builder.module_builder.types_constkey())
                ),
                builder.entry("name", builder.use("__md")),
                builder.entry("ty", type_),
            )
        ),
    )


def _declared_type(builder):
    """A declared member as host code hands it (`h_members`): its js name and its type; the name is its key."""
    return builder.record(builder.entry("name", string_type(builder)), builder.entry("ty", eval_type(builder)))


def _member_in(builder, members, key):
    """The member `key` of `members`, known to be there (a checked implementation's)."""
    return builder.field(
        tm.member_find(builder, members, _member_type(builder), lambda member: _member_key(builder, member), key),
        "value",
        "m",
    )


def _members_type(builder):
    return builder.list_type(_member_type(builder))


def _variant_entry_type(builder):
    """A union's variant: its key (any constkey) and its type."""
    return builder.record(
        builder.entry("key", builder.module_builder.types_constkey()), builder.entry("ty", eval_type(builder))
    )


def _variants_type(builder):
    return builder.list_type(_variant_entry_type(builder))


def _method_value(builder, receiver_code_value, form, signature):
    """A method value over the receiver `recv_cv`: typed `jt_method{form, sig}`, its expression the receiver's."""
    return code_value_of(
        builder,
        code_value_code(builder, receiver_code_value),
        _js_value(
            builder,
            construct(builder, "jt_method", builder.entry("form", form), builder.entry("sig", signature)),
            _js_value_expr(builder, receiver_code_value),
        ),
    )


def _form_dot(builder, name):
    return builder.call(builder.lower_use("jmf_dot"), builder.record(builder.entry("name", name)))


def _form_wrap(builder, js):
    return builder.call(builder.lower_use("jmf_wrap"), builder.record(builder.entry("js", js)))


def _form_equal(builder, form_a, form_b):
    """Whether two method forms are the same member or the same wrapping function."""
    no = builder.module_builder.as_(builder.boolean(False), bool_type(builder))
    return builder.match_of(
        form_a,
        "fa",
        None,
        builder.entry(
            "dot",
            builder.match_of(
                form_b,
                "fb",
                no,
                builder.entry(
                    "dot",
                    builder.equal(builder.field(builder.use("fa"), "name"), builder.field(builder.use("fb"), "name")),
                ),
            ),
        ),
        builder.entry(
            "wrap",
            builder.match_of(
                form_b,
                "fb",
                no,
                builder.entry(
                    "wrap",
                    builder.equal(builder.field(builder.use("fa"), "js"), builder.field(builder.use("fb"), "js")),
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
    """Binds `elems` to the elements of the tuple value `cv`, else returns an error (the errors of every element
    together)."""
    return tm.tuple_elements_any(builder, "js: " + what + " must be a tuple", code_value, "elems")


def _record_fields(builder, label, key, fail):
    """In a definition's body: binds `keys` (constkeys, in canonical order) and `elems` (their js types)
    to the record of types of its field `key` (fields keyed by any constkeys), else leaves by `fail` (every
    field's errors together)."""
    return [
        builder.let("fcv", _definition_field(builder, key, fail)),
        builder.let(
            "frk",
            aspect_lookup(
                builder,
                xx(builder),
                code_value_value_type(builder, builder.use("fcv")),
                aspect_interface(builder, "record"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("frk"), "is_some")),
            fail(label + " fields must be a record of types"),
        ),
        builder.let("names", builder.list_new(builder.module_builder.types_constkey())),
        builder.let("byname", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
        # every field is checked before any failure leaves: the errors of all of them together
        *tm.parts_each(
            builder,
            fail,
            "frf",
            lambda part: builder.foreach(
                interface_call(
                    builder,
                    aspect_interface(builder, "record"),
                    "take_fields",
                    builder.field(builder.use("frk"), "value"),
                    builder.record(
                        builder.entry("xx", xx(builder)),
                        builder.entry("loc", loc(builder)),
                        builder.entry("value", code_value_value(builder, builder.use("fcv"))),
                    ),
                ),
                "fen",
                part.block(
                    builder.let("fkn", builder.field(builder.use("fen"), "key")),
                    builder.let("ftc", tm.unwrap_or(builder, builder.field(builder.use("fen"), "value"), part.fail)),
                    *tm.const_type_argument(builder, label, builder.use("ftc"), "ft", part.fail),
                    builder.if_only(
                        builder.not_(has_aspect(builder, xx(builder), builder.use("ft"), "jtype_m")),
                        part.fail(
                            builder.concatenate(
                                builder.string(label + " fields must be js types, not "),
                                type_description(builder, builder.use("ft")),
                            )
                        ),
                    ),
                    push(builder, builder.use("names"), builder.use("fkn")),
                    builder.call_method(
                        builder.use("byname"), "put", builder.tuple(builder.use("fkn"), builder.use("ft"))
                    ),
                ),
            ),
        ),
        builder.let("keys", builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("names"))),
        builder.let("elems", builder.list_new(eval_type(builder))),
        builder.foreach(
            builder.use("keys"),
            "k",
            push(builder, builder.use("elems"), builder.call_method(builder.use("byname"), "get", builder.use("k"))),
        ),
    ]


def _record_type(builder, out):
    """`js.record{fields}`: a record defined here (not a host object: `js.object` declares those), its fields keyed
    by any constkeys. A value is a js Array of the fields in canonical key order, so no field has a name in the
    emitted code; `r.k` reads a field (a place); a record with exactly its keys converts to it field by field."""
    keys = inner_field(builder, "keys")
    elems = inner_field(builder, "elems")
    _js_type(
        builder,
        out,
        "jt_rec",
        builder.module_builder.labeled(
            "__rd",
            builder.sequence(
                builder.if_only(
                    builder.field(inner_field(builder, "named"), "is_some"),
                    builder.module_builder.return_to("__rd", builder.field(inner_field(builder, "named"), "value")),
                ),
                builder.let("ds", builder.list_new(string_type(builder))),
                tm.zip_lists(
                    builder,
                    keys,
                    elems,
                    "dk",
                    "dt",
                    eval_type(builder),
                    push(
                        builder,
                        builder.use("ds"),
                        builder.concatenate(
                            tm.key_string(builder, builder.use("dk")),
                            builder.string(": "),
                            type_description(builder, builder.use("dt")),
                        ),
                    ),
                ),
                builder.module_builder.return_to(
                    "__rd",
                    builder.concatenate(
                        builder.string("js.record{"), builder.join(builder.use("ds"), ", "), builder.string("}")
                    ),
                ),
            ),
        ),
        "jrec_m",
        [aspect_id(builder, "field"), aspect_id(builder, "record")],
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let(
                "rk", aspect_lookup(builder, xx(builder), source_type(builder), aspect_interface(builder, "record"))
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("rk"), "is_some")), return_method(builder, bool_false(builder))
            ),
            count_let(builder, "rn"),
            builder.foreach(
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("rk"), "value"),
                ),
                "en",
                builder.sequence(
                    builder.increment(builder.field(builder.use("rn"), "v")),
                    builder.let("pt", tm.member_type(builder, keys, elems, builder.field(builder.use("en"), "key"))),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("pt"), "is_some")),
                        return_method(builder, bool_false(builder)),
                    ),
                    builder.if_only(
                        builder.not_(
                            type_can_cast_from(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.field(builder.use("pt"), "value"),
                                builder.field(builder.use("en"), "value"),
                            )
                        ),
                        return_method(builder, bool_false(builder)),
                    ),
                ),
            ),
            count_let(builder, "kn"),
            count_loop(builder, "kn", keys),
            builder.return_(
                builder.equal(builder.field(builder.use("rn"), "v"), builder.field(builder.use("kn"), "v"))
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let("rf", tm.composite_parts(builder, argument(builder, "cv"), "record")),
            builder.let("out", _instructions_new(builder)),
            _append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("parts", builder.list_new(string_type(builder))),
            # every field is converted before any failure leaves: the errors of all of them together
            *tm.parts_each(
                builder,
                tm.fail_return(builder),
                "rcf",
                lambda part: tm.zip_lists(
                    builder,
                    keys,
                    elems,
                    "fk",
                    "fty",
                    eval_type(builder),
                    part.block(
                        builder.let(
                            "fv",
                            tm.unwrap_or(
                                builder,
                                cast_value(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    builder.use("fty"),
                                    tm.unwrap_or(
                                        builder,
                                        builder.call_method(builder.use("rf"), "get", builder.use("fk")),
                                        part.fail,
                                    ),
                                ),
                                part.fail,
                            ),
                        ),
                        _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("fv"))),
                        push(builder, builder.use("parts"), _js_value_expr(builder, builder.use("fv"))),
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
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "jrec_m")),
                return_method(builder, bool_false(builder)),
            ),
            builder.if_only(
                or_bool(
                    builder,
                    builder.field(inner_field(builder, "named"), "is_some"),
                    aspect_call(builder, xx(builder), argument(builder, "other"), "jrec_m", "nominal"),
                ),
                return_method(
                    builder,
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "jrec_m", "id"),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    tm.keys_equal(
                        builder, keys, aspect_call(builder, xx(builder), argument(builder, "other"), "jrec_m", "keys")
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            tm.zip_lists(
                builder,
                elems,
                aspect_call(builder, xx(builder), argument(builder, "other"), "jrec_m", "elems"),
                "ea",
                "eb",
                eval_type(builder),
                builder.if_only(
                    builder.not_(is_equal(builder, xx(builder), builder.use("ea"), builder.use("eb"))),
                    return_method(builder, bool_false(builder)),
                ),
            ),
            builder.return_(builder.not_(bool_false(builder))),
        ),
        builder.string_constant("object"),
        [
            ("keys", keys),
            ("elems", elems),
            ("id", inner_field(builder, "id")),
            ("nominal", builder.field(inner_field(builder, "named"), "is_some")),
        ],
    )
    # A record is its fields by key (a value is a js Array in canonical key order; a field reads its element).
    out.append(
        builder.implement_interface(
            builder.use("jt_rec"),
            aspect_interface(builder, "record"),
            builder.entry(
                "field_types",
                builder.sequence(
                    builder.let("ft", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
                    tm.zip_lists(
                        builder,
                        keys,
                        elems,
                        "fk",
                        "fty",
                        eval_type(builder),
                        builder.call_method(
                            builder.use("ft"), "put", builder.tuple(builder.use("fk"), builder.use("fty"))
                        ),
                    ),
                    builder.return_(builder.use("ft")),
                ),
            ),
            builder.entry(
                "take_fields",
                builder.sequence(
                    builder.let(
                        "fs", builder.map_new(builder.module_builder.types_constkey(), eresult_code_value_type(builder))
                    ),
                    builder.let("rv", reinterpret(builder, argument(builder, "value"), "jval")),
                    count_let(builder, "ri"),
                    tm.zip_lists(
                        builder,
                        keys,
                        elems,
                        "pk",
                        "pt",
                        eval_type(builder),
                        builder.call_method(
                            builder.use("fs"),
                            "put",
                            builder.tuple(
                                builder.use("pk"),
                                builder.eresult_ok(
                                    code_value_type(builder),
                                    code_value_of(
                                        builder,
                                        code_none(builder, loc(builder)),
                                        _js_value(
                                            builder,
                                            builder.use("pt"),
                                            _concatenate(
                                                builder,
                                                builder.call_method(builder.use("rv"), "expr", builder.tuple()),
                                                "[",
                                                to_string(builder, builder.field(builder.use("ri"), "v")),
                                                "]",
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.increment(builder.field(builder.use("ri"), "v")),
                    ),
                    builder.return_(builder.use("fs")),
                ),
            ),
        )
    )
    out.append(
        builder.method_implementation(
            builder.use("jt_rec"),
            "set_fields",
            builder.record(
                builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
                builder.entry("elems", builder.list_type(eval_type(builder))),
            ),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        inner_field(builder, "impl"),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("js: record "),
                                builder.field(inner_field(builder, "named"), "value"),
                                builder.string(" is implemented twice"),
                            )
                        ),
                    ),
                    builder.module_builder.set(inner_field(builder, "keys"), argument(builder, "keys")),
                    builder.module_builder.set(inner_field(builder, "elems"), argument(builder, "elems")),
                    builder.module_builder.set(
                        inner_field(builder, "impl"),
                        builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                    ),
                ),
            ),
        )
    )
    _field_implementation(
        builder,
        out,
        "jt_rec",
        body(
            builder,
            _receiver_result(builder),
            builder.let("key", argument(builder, "key")),
            builder.let("ix", tm.member_index(builder, keys, builder.use("key"))),
            builder.let("pt", tm.member_type(builder, keys, elems, builder.use("key"))),
            builder.if_only(
                builder.not_(builder.field(builder.use("pt"), "is_some")),
                _key_miss(
                    builder,
                    builder.concatenate(
                        builder.string("js: the record has no field "), tm.key_string(builder, builder.use("key"))
                    ),
                ),
            ),
            builder.let("v", unwrap_code_value_method(builder, builder.use("v__r"))),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_value_code(builder, builder.use("v")),
                        _js_value(
                            builder,
                            builder.field(builder.use("pt"), "value"),
                            _concatenate(
                                builder,
                                _js_value_expr(builder, builder.use("v")),
                                "[",
                                to_string(builder, builder.use("ix")),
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
    tm.method_type(builder, out, "jt_array_at", "js array at", fields=(builder.entry("elem", eval_type(builder)),))
    out.append(
        builder.implement_interface(
            builder.use("jt_array_at"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let(
                        "v",
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "function")),
                            code_value_value(builder, tm.receiver_of(builder)),
                        ),
                    ),
                    builder.let(
                        "i", _convert_to(builder, _unit_type(builder, "jt_number"), argument(builder, "argument"))
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                _code_of(builder, _sequence_instructions(builder, builder.use("v"), builder.use("i"))),
                                _js_value(
                                    builder,
                                    inner_field(builder, "elem"),
                                    _concatenate(
                                        builder,
                                        _js_value_expr(builder, builder.use("v")),
                                        "[",
                                        _js_value_expr(builder, builder.use("i")),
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
    """`js.array{elem}`: a js Array of `elem`. `a.length` (a number), `a[i]` (an element, a place), `a.push(v)`,
    `a.pop()` (the last element, which an empty array has not: the caller's to know), and `a.iter()`, a `js.cursor` over
    it (so `foreach` works); a tuple of elements converts to an array literal."""
    element = inner_field(builder, "elem")
    _js_type(
        builder,
        out,
        "jt_array",
        builder.concatenate(builder.string("array("), type_description(builder, element), builder.string(")")),
        "jarray_m",
        [aspect_id(builder, "field"), operator_id(builder, "eq"), operator_id(builder, "ne")],
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let("tk", tm.tuple_types(builder, xx(builder), source_type(builder))),
            builder.if_only(
                builder.not_(builder.field(builder.use("tk"), "is_some")), return_method(builder, bool_false(builder))
            ),
            builder.foreach(
                builder.field(builder.use("tk"), "value"),
                "et",
                builder.if_only(
                    builder.not_(type_can_cast_from(builder, xx(builder), loc(builder), element, builder.use("et"))),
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
            *tm.parts_each(
                builder,
                tm.fail_return(builder),
                "acf",
                lambda part: builder.foreach(
                    builder.use("elems"),
                    "ec",
                    part.block(
                        builder.let(
                            "ev",
                            tm.unwrap_or(
                                builder,
                                cast_value(builder, xx(builder), loc(builder), element, builder.use("ec")),
                                part.fail,
                            ),
                        ),
                        _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("ev"))),
                        push(builder, builder.use("parts"), _js_value_expr(builder, builder.use("ev"))),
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "jarray_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        element,
                        aspect_call(builder, xx(builder), argument(builder, "other"), "jarray_m", "elem"),
                    ),
                )
            ),
        ),
        builder.string_constant("object"),
        [("elem", element)],
    )
    _equality_implementations(builder, out, "jt_array")
    _field_implementation(
        builder,
        out,
        "jt_array",
        body(
            builder,
            _receiver_result(builder),
            # `a.at(i)`: element `i` (a place); `i` a number, run-time or constant
            builder.if_only(
                tm.key_equals(builder, argument(builder, "key"), "at"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, builder.use("v")),
                            builder.call(
                                builder.eval_builtin("value_empty"),
                                construct(
                                    builder,
                                    "jt_array_at",
                                    builder.entry("elem", element),
                                    builder.entry(
                                        "recv",
                                        code_value_of(
                                            builder,
                                            code_none(builder, loc(builder)),
                                            code_value_value(builder, builder.use("v")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                tm.key_equals(builder, argument(builder, "key"), "length"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, builder.use("v")),
                            _js_value(
                                builder,
                                _unit_type(builder, "jt_number"),
                                _concatenate(builder, _js_value_expr(builder, builder.use("v")), ".length"),
                                False,
                                True,
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                tm.key_equals(builder, argument(builder, "key"), "push"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        _method_value(
                            builder,
                            builder.use("v"),
                            _form_dot(builder, builder.string("push")),
                            construct(
                                builder,
                                "jt_fn",
                                builder.entry("params", builder.list_new(eval_type(builder), element)),
                                builder.entry("ret", _unit_type(builder, "jt_number")),
                                builder.entry("throws", builder.option_none(eval_type(builder))),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                tm.key_equals(builder, argument(builder, "key"), "pop"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        _method_value(
                            builder,
                            builder.use("v"),
                            _form_dot(builder, builder.string("pop")),
                            construct(
                                builder,
                                "jt_fn",
                                builder.entry("params", builder.list_new(eval_type(builder))),
                                builder.entry("ret", element),
                                builder.entry("throws", builder.option_none(eval_type(builder))),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                tm.key_equals(builder, argument(builder, "key"), "iter"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        _method_value(
                            builder,
                            builder.use("v"),
                            _form_wrap(builder, builder.string("(a => ({a: a, i: 0}))")),
                            _function_signature(
                                builder, [], construct(builder, "jt_cursor", builder.entry("elem", element))
                            ),
                        ),
                    ),
                ),
            ),
            _key_miss(
                builder,
                builder.concatenate(
                    builder.string("js: an array has no field "), tm.key_string(builder, argument(builder, "key"))
                ),
            ),
        ),
    )


def _function_signature(builder, parameters, return_type):
    """A `jt_fn` signature with the parameter types `params`, returning `ret`, throwing nothing."""
    return construct(
        builder,
        "jt_fn",
        builder.entry("params", builder.list_new(eval_type(builder), *parameters)),
        builder.entry("ret", return_type),
        builder.entry("throws", builder.option_none(eval_type(builder))),
    )


def _cursor_type(builder, out):
    """`js.cursor{elem}`: a cursor over a js array, `{a, i}` (the array and the count of elements stepped past),
    the iterator protocol's `step()` (advances; whether an element was reached) and `get()` (the element reached)."""
    element = inner_field(builder, "elem")
    _js_type(
        builder,
        out,
        "jt_cursor",
        builder.concatenate(builder.string("cursor("), type_description(builder, element), builder.string(")")),
        "jcursor_m",
        [aspect_id(builder, "field")],
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv")))),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "jcursor_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        element,
                        aspect_call(builder, xx(builder), argument(builder, "other"), "jcursor_m", "elem"),
                    ),
                )
            ),
        ),
        builder.string_constant("object"),
        [("elem", element)],
    )
    _field_implementation(
        builder,
        out,
        "jt_cursor",
        body(
            builder,
            _receiver_result(builder),
            builder.if_only(
                tm.key_equals(builder, argument(builder, "key"), "step"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        _method_value(
                            builder,
                            builder.use("v"),
                            _form_wrap(builder, builder.string("(c => c.i < c.a.length ? (c.i++, true) : false)")),
                            _function_signature(builder, [], _bool_type(builder)),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                tm.key_equals(builder, argument(builder, "key"), "get"),
                _return_value(
                    builder,
                    ok_code_value(
                        builder,
                        _method_value(
                            builder,
                            builder.use("v"),
                            _form_wrap(builder, builder.string("(c => c.a[c.i - 1])")),
                            _function_signature(builder, [], element),
                        ),
                    ),
                ),
            ),
            _key_miss(
                builder,
                builder.concatenate(
                    builder.string("js: a cursor has no field "), tm.key_string(builder, argument(builder, "key"))
                ),
            ),
        ),
    )


def _sequence_instructions(builder, *code_values):
    """The statements of the code values `cvs`, in order."""
    return builder.sequence(
        builder.let("__o", _instructions_new(builder)),
        *[
            _append_code(builder, builder.use("__o"), code_value_code(builder, code_value))
            for code_value in code_values
        ],
        builder.return_(builder.use("__o")),
    )


def _method_type(builder, out):
    """`jt_method{name, sig}`: the method `name` of a receiver, a value whose expression is the receiver's; calling it
    is `recv.name(args)` (so `this` is the receiver), and binding it binds the receiver.
    """
    _js_type(
        builder,
        out,
        "jt_method",
        builder.match_of(
            inner_field(builder, "form"),
            "fm",
            None,
            builder.entry(
                "dot", builder.concatenate(builder.string("method "), builder.field(builder.use("fm"), "name"))
            ),
            builder.entry(
                "wrap", builder.concatenate(builder.string("conversion "), builder.field(builder.use("fm"), "js"))
            ),
        ),
        "jmethod_m",
        [aspect_id(builder, "function")],
        body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder)))),
        body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv")))),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "jmethod_m"),
                    and_bool(
                        builder,
                        _form_equal(
                            builder,
                            inner_field(builder, "form"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "jmethod_m", "form"),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "sig"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "jmethod_m", "sig"),
                        ),
                    ),
                )
            ),
        ),
        builder.string_constant("method"),
        [("form", inner_field(builder, "form")), ("sig", inner_field(builder, "sig"))],
    )
    signature = inner_field(builder, "sig")
    _function_call_implementation(
        builder,
        out,
        "jt_method",
        aspect_call(builder, xx(builder), signature, "jfn_m", "params"),
        aspect_call(builder, xx(builder), signature, "jfn_m", "ret"),
        builder.match_of(
            inner_field(builder, "form"),
            "fm",
            None,
            builder.entry(
                "dot",
                _concatenate(
                    builder,
                    _js_value_expr(builder, builder.use("f")),
                    ".",
                    builder.field(builder.use("fm"), "name"),
                    "(",
                    builder.join(builder.use("args"), ", "),
                    ")",
                ),
            ),
            builder.entry(
                "wrap",
                _concatenate(
                    builder, builder.field(builder.use("fm"), "js"), "(", _js_value_expr(builder, builder.use("f")), ")"
                ),
            ),
        ),
        *_callee_cast(builder, outer(builder)),
        exception_type=aspect_call(builder, xx(builder), signature, "jfn_m", "throws"),
    )


def _count(builder, list_):
    return builder.sequence(
        count_let(builder, "__c"),
        count_loop(builder, "__c", list_),
        builder.return_(builder.field(builder.use("__c"), "v")),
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
        "jt_obj",
        inner_field(builder, "name"),
        "jobj_m",
        [aspect_id(builder, "field"), operator_id(builder, "eq"), operator_id(builder, "ne")],
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let(
                "rk", aspect_lookup(builder, xx(builder), source_type(builder), aspect_interface(builder, "record"))
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("rk"), "is_some")), return_method(builder, bool_false(builder))
            ),
            builder.let("rn", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.foreach(
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("rk"), "value"),
                ),
                "en",
                builder.sequence(
                    builder.increment(builder.field(builder.use("rn"), "v")),
                    builder.if_only(
                        builder.not_(
                            builder.field(
                                tm.member_find(
                                    builder,
                                    fields,
                                    _member_type(builder),
                                    lambda member: _member_key(builder, member),
                                    builder.field(builder.use("en"), "key"),
                                ),
                                "is_some",
                            )
                        ),
                        return_method(builder, bool_false(builder)),
                    ),
                ),
            ),
            builder.return_(builder.equal(builder.field(builder.use("rn"), "v"), _count(builder, fields))),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let(
                "rk",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, argument(builder, "cv")),
                    aspect_interface(builder, "record"),
                ),
            ),
            builder.let(
                "rf",
                interface_call(
                    builder,
                    aspect_interface(builder, "record"),
                    "take_fields",
                    builder.field(builder.use("rk"), "value"),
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
            *tm.parts_each(
                builder,
                tm.fail_return(builder),
                "ocf",
                lambda part: builder.foreach(
                    fields,
                    "fd",
                    part.block(
                        builder.let(
                            "fv",
                            tm.unwrap_or(
                                builder,
                                cast_value(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    builder.field(builder.use("fd"), "ty"),
                                    tm.unwrap_or(
                                        builder,
                                        builder.call_method(
                                            builder.use("rf"), "get", _member_key(builder, builder.use("fd"))
                                        ),
                                        part.fail,
                                    ),
                                ),
                                part.fail,
                            ),
                        ),
                        _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("fv"))),
                        push(
                            builder,
                            builder.use("parts"),
                            _concatenate(
                                builder,
                                builder.field(builder.use("fd"), "name"),
                                ": ",
                                _js_value_expr(builder, builder.use("fv")),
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "jobj_m"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "jobj_m", "id"),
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
                construct_with(builder, "jobj_exporter", builder.tuple()), builder.eval_builtin("artifact_exporter")
            ),
        ),
    )
    _equality_implementations(builder, out, "jt_obj")
    _field_implementation(
        builder,
        out,
        "jt_obj",
        body(
            builder,
            _receiver_result(builder),
            # an indexed object's `o.at(i)`: element `i` (a place), as an array's
            builder.foreach(
                inner_field(builder, "index"),
                "xm",
                builder.if_only(
                    tm.key_equals(builder, argument(builder, "key"), "at"),
                    _return_value(
                        builder,
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, builder.use("v")),
                                builder.call(
                                    builder.eval_builtin("value_empty"),
                                    construct(
                                        builder,
                                        "jt_array_at",
                                        builder.entry("elem", builder.field(builder.use("xm"), "ty")),
                                        builder.entry(
                                            "recv",
                                            code_value_of(
                                                builder,
                                                code_none(builder, loc(builder)),
                                                code_value_value(builder, builder.use("v")),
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
                "fm",
                builder.if_only(
                    builder.equal(_member_key(builder, builder.use("fm")), argument(builder, "key")),
                    _return_value(
                        builder,
                        ok_code_value(
                            builder,
                            code_value_of(
                                builder,
                                code_value_code(builder, builder.use("v")),
                                _js_value(
                                    builder,
                                    builder.field(builder.use("fm"), "ty"),
                                    _concatenate(
                                        builder,
                                        _js_value_expr(builder, builder.use("v")),
                                        ".",
                                        builder.field(builder.use("fm"), "name"),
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
                "mm",
                builder.if_only(
                    builder.equal(_member_key(builder, builder.use("mm")), argument(builder, "key")),
                    _return_value(
                        builder,
                        ok_code_value(
                            builder,
                            _method_value(
                                builder,
                                builder.use("v"),
                                _form_dot(builder, builder.field(builder.use("mm"), "name")),
                                builder.field(builder.use("mm"), "ty"),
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
                    tm.key_string(builder, argument(builder, "key")),
                ),
            ),
        ),
    )
    accessor(builder, out, "jt_obj", "id", tm.unique_type(builder))
    accessor(builder, out, "jt_obj", "name", string_type(builder))
    accessor(builder, out, "jt_obj", "fields", _members_type(builder))
    accessor(builder, out, "jt_obj", "methods", _members_type(builder))
    accessor(builder, out, "jt_obj", "index", _members_type(builder))
    accessor(builder, out, "jt_obj", "artifact_id", _artifact_id_option_type(builder))
    out.append(
        builder.method_implementation(
            builder.use("jt_obj"),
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
                builder.use("jt_obj"),
                "add_" + kind,
                _member_type(builder),
                builder.option_type_none(),
                builder.module_builder.option_none_type(),
                builder.stage(push(builder, inner_field(builder, kind), builder.use("arg"))),
            )
        )


# The js runtime tags a union tells its members by, and each one's test (`%` is the value's expression).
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
    """The js test that a union value (the expression `x_`) holds the member of runtime tag `tag`."""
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
    and types) in the same order; `pre`: statements deciding first (a declared union's identity)."""
    return body(
        builder,
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), marker)),
            return_method(builder, bool_false(builder)),
        ),
        *deciding_first,
        builder.let("ov", aspect_call(builder, xx(builder), argument(builder, "other"), marker, "variants")),
        builder.if_only(
            builder.not_(builder.equal(_count(builder, variants), _count(builder, builder.use("ov")))),
            return_method(builder, bool_false(builder)),
        ),
        builder.let("i", builder.record(builder.entry("v", builder.int_of(0)))),
        builder.foreach(
            variants,
            "vr",
            builder.sequence(
                builder.let("o0", builder.call_method(builder.use("ov"), "get", builder.field(builder.use("i"), "v"))),
                builder.if_only(
                    or_bool(
                        builder,
                        builder.not_(
                            builder.equal(
                                builder.field(builder.use("vr"), "key"), builder.field(builder.use("o0"), "key")
                            )
                        ),
                        builder.not_(
                            is_equal(
                                builder,
                                xx(builder),
                                builder.field(builder.use("vr"), "ty"),
                                builder.field(builder.use("o0"), "ty"),
                            )
                        ),
                    ),
                    return_method(builder, bool_false(builder)),
                ),
                builder.increment(builder.field(builder.use("i"), "v")),
            ),
        ),
        builder.return_(builder.not_(bool_false(builder))),
    )


def _union_aspect(builder, out, object_name, variants, test, extract):
    """`eval.aspect_union` of the union type `obj` over its `variants` (`{key, ty}`): `test(vr, i, b)` is the js
    test that the value (the expression `b`) holds the variant `vr` (at index `i`), `extract(vr, b)` the expression
    reading its value.
    """
    picked = [
        builder.let("b", _convert_to(builder, outer(builder), argument(builder, "base"))),
        builder.let("vr", builder.call_method(variants, "get", argument(builder, "variant_index"))),
    ]
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.eval_builtin("aspect_union"),
            builder.entry(
                "variants",
                builder.sequence(
                    builder.let(
                        "__vs",
                        builder.list_new(builder.module_builder.builtin("types", "aspect_union_variant")),
                    ),
                    builder.foreach(
                        variants,
                        "__v",
                        push(
                            builder,
                            builder.use("__vs"),
                            builder.call(
                                builder.eval_builtin("aspect_union_variant"),
                                builder.record(
                                    builder.entry("key", builder.field(builder.use("__v"), "key")),
                                    builder.entry("type", builder.field(builder.use("__v"), "ty")),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(builder.use("__vs")),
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
                                code_value_code(builder, builder.use("b")),
                                _js_value(
                                    builder,
                                    _bool_type(builder),
                                    test(
                                        builder.use("vr"),
                                        argument(builder, "variant_index"),
                                        _js_value_expr(builder, builder.use("b")),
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
                                code_value_code(builder, builder.use("b")),
                                _js_value(
                                    builder,
                                    builder.field(builder.use("vr"), "ty"),
                                    extract(builder.use("vr"), _js_value_expr(builder, builder.use("b"))),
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
    (`js.variant{ty, key}`); it converts only from itself; `match` compares the tag and reads `value`.
    `js.tagged_declare{name}` declares a named tagged union without variants (nominal: its identity is the
    declaration), `js.tagged_impl{ty, variants: {k: T, ...}}` gives it its variants once, so a union may contain
    itself (through an array, an option, a record or another union); its constructors are made after.
    """
    variants = inner_field(builder, "variants")
    named = inner_field(builder, "named")
    _js_type(
        builder,
        out,
        "jt_tagged",
        builder.sequence(
            builder.if_only(builder.field(named, "is_some"), builder.return_(builder.field(named, "value"))),
            builder.let("__ds", builder.list_new(string_type(builder))),
            builder.foreach(
                variants,
                "__v",
                push(
                    builder,
                    builder.use("__ds"),
                    builder.concatenate(
                        tm.key_string(builder, builder.field(builder.use("__v"), "key")),
                        builder.string(": "),
                        type_description(builder, builder.field(builder.use("__v"), "ty")),
                    ),
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string("tagged{"), builder.join(builder.use("__ds"), ", "), builder.string("}")
                )
            ),
        ),
        "jtagged_m",
        [builder.eval_builtin("aspect_union_id")],
        can_cast_from_self(builder),
        cast_from_self(builder),
        _variants_equal(
            builder,
            "jtagged_m",
            variants,
            [
                builder.if_only(
                    or_bool(
                        builder,
                        builder.field(named, "is_some"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "jtagged_m", "nominal"),
                    ),
                    return_method(
                        builder,
                        builder.equal(
                            inner_field(builder, "id"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), "jtagged_m", "id"),
                        ),
                    ),
                )
            ],
        ),
        builder.string_constant("object"),
        [("variants", variants), ("id", inner_field(builder, "id")), ("nominal", builder.field(named, "is_some"))],
    )
    accessor(builder, out, "jt_tagged", "variants", _variants_type(builder))
    out.append(
        builder.method_implementation(
            builder.use("jt_tagged"),
            "set_variants",
            _variants_type(builder),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.if_only(
                        inner_field(builder, "impl"),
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
                        inner_field(builder, "impl"),
                        builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                    ),
                ),
            ),
        )
    )
    _union_aspect(
        builder,
        out,
        "jt_tagged",
        variants,
        lambda variant, index, base: _concatenate(builder, "(", base, ".tag === ", to_string(builder, index), ")"),
        lambda variant, base: _concatenate(builder, base, ".value"),
    )


def _tagged_new(builder, named, implemented, variants):
    """A tagged union type object (`jt_tagged`): `named` its declared name (none: a structural union), `impl` whether
    it has its variants."""
    return construct(
        builder,
        "jt_tagged",
        builder.entry("id", tm.fresh_unique(builder)),
        builder.entry("named", named),
        builder.entry("impl", implemented),
        builder.entry("variants", variants),
    )


def _variant_type(builder, out):
    """`jt_variant{ty, key, index, payload}`: the constructor of the variant `key` (at `index` in the union's
    variants; its payload type `payload`) of the tagged union `ty`, a callable type whose value is empty
    (`js.variant` yields its lowering wrapper): a call converts its argument to the payload and is the object literal
    `({tag: index, value: v})` (parenthesized: it may start a statement).
    """
    marker = "jvariant_m"
    _empty_callable(
        builder,
        out,
        "jt_variant",
        marker,
        builder.concatenate(
            builder.string("js variant "),
            tm.key_string(builder, inner_field(builder, "key")),
            builder.string(" of "),
            type_description(builder, inner_field(builder, "ty")),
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
                            inner_field(builder, "ty"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "ty"),
                        ),
                    ),
                )
            ),
        ),
        [("ty", inner_field(builder, "ty")), ("key", inner_field(builder, "key"))],
        body(
            builder,
            builder.let("v", _convert_to(builder, inner_field(builder, "payload"), argument(builder, "argument"))),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_value_code(builder, builder.use("v")),
                        _js_value(
                            builder,
                            inner_field(builder, "ty"),
                            _concatenate(
                                builder,
                                "({tag: ",
                                to_string(builder, inner_field(builder, "index")),
                                ", value: ",
                                _js_value_expr(builder, builder.use("v")),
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
    """A callable type `obj` whose value is empty (a const function yields its lowering wrapper): identified by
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
        tm.no_cast_from(builder),
        tm.cast_from_panic(builder),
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
            builder.entry("bind", tm.bind_empty(builder, "jebinding")),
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
    """The `function` aspect of a callable js type `obj` (`target_mb.fn_call_impl`: the arguments converted to
    `params`, a borrow passed held for the call and released, the arguments' loans ended): `call_text` is the call
    expression over the converted argument expressions `args` (a list of str), a statement when `ret` is `void`,
    else into a fresh `var`, the value of type `ret`. `callee` are the statements binding what `call_text` reads
    (their errors gathered with the arguments'), `callee_bind` those run once every error was gathered; `receiver`:
    a method reference, whose argument is always the tuple of the receiver and the arguments."""

    def call_valued():
        return [
            builder.let("r", _fresh(builder, _current_module(builder))),
            push(
                builder,
                builder.use("out"),
                _instruction(
                    builder, _concatenate(builder, "var ", builder.use("r"), " = ", call_text, ";"), loc(builder)
                ),
            ),
        ], _js_value(builder, return_type, builder.use("r"), True)

    tm.function_call_implementation(
        builder,
        out,
        object_name,
        parameters,
        return_type,
        callee,
        False,
        insts_new=lambda: _instructions_new(builder),
        append_code=lambda out, code: _append_code(builder, out, code),
        code_of=lambda instructions: _code_of(builder, instructions),
        xmod=lambda: _current_module(builder),
        val_t=string_type(builder),
        val_of=lambda code_value: _js_value_expr(builder, code_value),
        operand=lambda xx_, loc_, module_, type_, code_value: tm.must_ok(
            builder, cast_value(builder, xx_, loc_, type_, code_value)
        ),
        varargs=None,
        is_void=lambda type_: has_aspect(builder, xx(builder), type_, "jvoid_m"),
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
    """`_fn_call_impl`'s `callee` and `callee_bind`: the called value converted to `ty_` and bound to `f` (its code
    appended), its errors gathered with the arguments'."""
    return (
        [
            tm.part_option(
                builder,
                "__aec",
                "f",
                code_value_type(builder),
                lambda fail: [
                    builder.let(
                        "f",
                        tm.unwrap_or(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), type_, argument(builder, "function")),
                            fail,
                        ),
                    ),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("f"))),
                ],
            )
        ],
        [tm.part_value(builder, "f")],
    )


def _mref_type(builder, out):
    """`jt_mref{object, name, sig}`: a reference to the method `name` (its function type `sig`) of the js object
    type `object` (`js.method_ref{object, name}`; an interface's method, `S.m`), called with the receiver first
    (`S.m((x, a, ...))`, the flat method-reference shape): the receiver converts to `object` (an implementation of
    it converts), the rest to the method's parameters, and the call is `x.m(a, ...)`."""
    signature = inner_field(builder, "sig")
    marker = "jmref_m"
    _empty_callable_type(
        builder,
        out,
        "jt_mref",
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
        "jt_mref",
        builder.use("__ps"),
        aspect_call(builder, xx(builder), signature, "jfn_m", "ret"),
        _concatenate(
            builder,
            builder.call_method(builder.use("args"), "get", builder.int_of(0)),
            ".",
            inner_field(builder, "name"),
            "(",
            builder.sequence(
                builder.let("__rest", builder.list_new(string_type(builder))),
                _cell(builder, "__ri", builder.int_of(0)),
                builder.foreach(
                    builder.use("args"),
                    "__a",
                    builder.sequence(
                        builder.if_only(
                            builder.not_(builder.equal(_cell_value(builder, "__ri"), builder.int_of(0))),
                            push(builder, builder.use("__rest"), builder.use("__a")),
                        ),
                        builder.increment(_cell_value(builder, "__ri")),
                    ),
                ),
                builder.return_(builder.join(builder.use("__rest"), ", ")),
            ),
            ")",
        ),
        [
            builder.let("__ps", builder.list_new(eval_type(builder), inner_field(builder, "object"))),
            builder.foreach(
                aspect_call(builder, xx(builder), signature, "jfn_m", "params"),
                "__p",
                push(builder, builder.use("__ps"), builder.use("__p")),
            ),
        ],
        receiver=True,
    )


def _implementation_signature(builder, inner, method_signature):
    """The function type implementing the method of type `msig` for an implementation over `inner`: the inner value,
    then the method's parameters, to the method's result (and exception)."""
    return builder.sequence(
        builder.let("__ps", builder.list_new(eval_type(builder), inner)),
        builder.foreach(
            aspect_call(builder, xx(builder), method_signature, "jfn_m", "params"),
            "__p",
            push(builder, builder.use("__ps"), builder.use("__p")),
        ),
        builder.return_(
            builder.module_builder.as_(
                construct(
                    builder,
                    "jt_fn",
                    builder.entry("params", builder.use("__ps")),
                    builder.entry("ret", aspect_call(builder, xx(builder), method_signature, "jfn_m", "ret")),
                    builder.entry("throws", aspect_call(builder, xx(builder), method_signature, "jfn_m", "throws")),
                ),
                eval_type(builder),
            )
        ),
    )


def _implementation_type(builder, out):
    """`js.impl{name, object, inner, methods}`: an implementation of the js object type `object` (an interface:
    its declared methods) over a value of type `inner`, `methods` a `{params, body}` per method of `object`: the
    names of its arguments and its staged body, where `inner` and the arguments are bound. Each method is a function
    dependency over the inner value then the arguments (`<name>_<method>`, defined in a module on first use). A
    value is the object literal `({inner$: v, m(a0, ...) { return f(this.inner$, a0, ...); }, ...})` (so `x.m(...)`
    dispatches through the object), made by its constructor (`js.impl_new{ty}`, `A.new(v)`); it converts to
    `object` as is. Nominal: identified by its own id."""
    _js_type(
        builder,
        out,
        "jt_impl",
        inner_field(builder, "name"),
        "jimpl_m",
        [],
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "jimpl_m"),
                    builder.equal(
                        aspect_call(builder, xx(builder), argument(builder, "other"), "jimpl_m", "id"),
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
                builder.let("v", _convert_to(builder, outer(builder), argument(builder, "cv"))),
                builder.return_(
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, builder.use("v")),
                            _js_value(
                                builder, inner_field(builder, "object"), _js_value_expr(builder, builder.use("v"))
                            ),
                        ),
                    )
                ),
            ),
        ),
    )


def _implementation_new_type(builder, out):
    """`jt_inew{ty}`: the constructor of the implementation `ty` (`js.impl_new{ty}`), a callable type whose value is
    empty: a call converts its argument to the inner type and is the implementation's object literal, each method
    delegating to its function (defined in the module on first use)."""
    implementation = inner_field(builder, "ty")

    def implementation_accessor(name):
        return aspect_call(builder, xx(builder), implementation, "jimpl_m", name)

    _empty_callable(
        builder,
        out,
        "jt_inew",
        "jinew_m",
        builder.concatenate(builder.string("js constructor of "), type_description(builder, implementation)),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "jinew_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        implementation,
                        aspect_call(builder, xx(builder), argument(builder, "other"), "jinew_m", "ty"),
                    ),
                )
            ),
        ),
        [("ty", implementation)],
        body(
            builder,
            builder.let("v", _convert_to(builder, implementation_accessor("inner"), argument(builder, "argument"))),
            builder.let("out", _instructions_new(builder)),
            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
            builder.let(
                "parts",
                builder.list_new(
                    string_type(builder), _concatenate(builder, "inner$: ", _js_value_expr(builder, builder.use("v")))
                ),
            ),
            builder.let(
                "om",
                builder.call_method(
                    reinterpret(builder, implementation_accessor("object"), "jt_obj"), "methods", builder.tuple()
                ),
            ),
            builder.foreach(
                implementation_accessor("methods"),
                "im",
                builder.sequence(
                    builder.let(
                        "msig",
                        builder.field(
                            _member_in(builder, builder.use("om"), _member_key(builder, builder.use("im"))), "ty"
                        ),
                    ),
                    builder.let(
                        "f",
                        _convert_to(
                            builder,
                            _implementation_signature(builder, implementation_accessor("inner"), builder.use("msig")),
                            code_value_of(
                                builder,
                                code_none(builder, loc(builder)),
                                builder.call(
                                    builder.eval_builtin("value_empty"),
                                    builder.field(builder.use("im"), "ty"),
                                ),
                            ),
                        ),
                    ),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("f"))),
                    builder.let("pn", builder.list_new(string_type(builder))),
                    builder.foreach(
                        aspect_call(builder, xx(builder), builder.use("msig"), "jfn_m", "params"),
                        "__p",
                        push(
                            builder,
                            builder.use("pn"),
                            _concatenate(builder, "a", to_string(builder, _count(builder, builder.use("pn")))),
                        ),
                    ),
                    builder.let("fargs", builder.list_new(string_type(builder), builder.string("this.inner$"))),
                    builder.foreach(builder.use("pn"), "__n", push(builder, builder.use("fargs"), builder.use("__n"))),
                    builder.let(
                        "fcall",
                        _concatenate(
                            builder,
                            _js_value_expr(builder, builder.use("f")),
                            "(",
                            builder.join(builder.use("fargs"), ", "),
                            ")",
                        ),
                    ),
                    push(
                        builder,
                        builder.use("parts"),
                        _concatenate(
                            builder,
                            builder.field(builder.use("im"), "name"),
                            "(",
                            builder.join(builder.use("pn"), ", "),
                            ") { ",
                            builder.if_else(
                                has_aspect(
                                    builder,
                                    xx(builder),
                                    aspect_call(builder, xx(builder), builder.use("msig"), "jfn_m", "ret"),
                                    "jvoid_m",
                                ),
                                builder.string_constant(""),
                                builder.string_constant("return "),
                            ),
                            builder.use("fcall"),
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
    """`js.union{k: T, ...}`: an untagged js union, its members told apart by their runtime tags (one member per
    tag). A member's value converts to it as is (a value converts when exactly one member takes it); `match` tests
    the tag (`typeof`, `=== null`, ...) and reads the member."""
    variants = inner_field(builder, "variants")
    _js_type(
        builder,
        out,
        "jt_union",
        builder.sequence(
            builder.let("__ds", builder.list_new(string_type(builder))),
            builder.foreach(
                variants,
                "__v",
                push(builder, builder.use("__ds"), type_description(builder, builder.field(builder.use("__v"), "ty"))),
            ),
            builder.return_(builder.join(builder.use("__ds"), " | ")),
        ),
        "junion_m",
        [builder.eval_builtin("aspect_union_id"), operator_id(builder, "eq"), operator_id(builder, "ne")],
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let("n", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.foreach(
                variants,
                "vr",
                builder.if_only(
                    type_can_cast_from(
                        builder, xx(builder), loc(builder), builder.field(builder.use("vr"), "ty"), source_type(builder)
                    ),
                    builder.increment(builder.field(builder.use("n"), "v")),
                ),
            ),
            builder.return_(builder.equal(builder.field(builder.use("n"), "v"), builder.int_of(1))),
        ),
        body(
            builder,
            builder.let("st", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("st")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.foreach(
                variants,
                "vr",
                builder.if_only(
                    type_can_cast_from(
                        builder, xx(builder), loc(builder), builder.field(builder.use("vr"), "ty"), builder.use("st")
                    ),
                    builder.sequence(
                        builder.let(
                            "mv", _convert_to(builder, builder.field(builder.use("vr"), "ty"), argument(builder, "cv"))
                        ),
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                code_value_of(
                                    builder,
                                    code_value_code(builder, builder.use("mv")),
                                    _js_value(builder, outer(builder), _js_value_expr(builder, builder.use("mv"))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(error_code_value(builder, loc(builder), "js: no member of the union takes this value")),
        ),
        _variants_equal(builder, "junion_m", variants),
        builder.string_constant("union"),
        [("variants", variants)],
    )
    _equality_implementations(builder, out, "jt_union")

    _union_aspect(
        builder,
        out,
        "jt_union",
        variants,
        lambda variant, index, base: _union_test(
            builder, _tag(builder, xx(builder), builder.field(variant, "ty")), base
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
        count_let(builder, "ncase"),
        count_loop(builder, "ncase", argument(builder, "cases")),
        builder.let("elsm", builder.map_new(string_type(builder), code_value_type(builder))),
        builder.let("ci0", builder.record(builder.entry("v", builder.int_of(0)))),
        builder.foreach(
            argument(builder, "cases"),
            "cs",
            builder.sequence(
                builder.increment(builder.field(builder.use("ci0"), "v")),
                builder.if_else(
                    and_bool(
                        builder,
                        builder.not_(builder.field(fallback, "is_some")),
                        builder.equal(builder.field(builder.use("ci0"), "v"), builder.field(builder.use("ncase"), "v")),
                    ),
                    builder.call_method(
                        builder.use("elsm"),
                        "put",
                        builder.tuple(builder.string("else"), builder.field(builder.use("cs"), "body")),
                    ),
                    push(
                        builder,
                        builder.use("arms"),
                        builder.record(
                            builder.entry("condition", builder.field(builder.use("cs"), "test")),
                            builder.entry("body", builder.field(builder.use("cs"), "body")),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "els",
            builder.if_else(
                builder.field(fallback, "is_some"),
                fallback,
                builder.option_some(
                    code_value_type(builder), builder.call_method(builder.use("elsm"), "get", builder.string("else"))
                ),
            ),
        ),
        cast_conditions=True,
    )


def _exit_var(builder, key):
    """The variable carrying a block's result into its landing `key`: named after the landing's label."""
    return builder.concatenate(_label(builder, key), builder.string("v"))


def _label(builder, key, module_=None):
    """The label of a block's jump key (minted on first use) in `mod` (by default the target's module)."""
    return builder.call_method(inner_field(builder, "mod") if module_ is None else module_, "label_of", key)


def _exception_transfer(builder, out, next_landing, value, module_=None):
    """Appends to `out` the transfer of the exception `val` (an expression): to the landing `next_opt` (its exception
    variable `<label>x`, then `break`), or, with none, out of the function (`throw`)."""
    return builder.if_else(
        builder.field(next_landing, "is_some"),
        builder.sequence(
            builder.let("__nl", _label(builder, builder.field(next_landing, "value"), module_)),
            push(
                builder,
                out,
                _instruction(
                    builder, _concatenate(builder, "var ", builder.use("__nl"), "x = ", value, ";"), loc(builder)
                ),
            ),
            push(
                builder,
                out,
                _instruction(builder, _concatenate(builder, "break ", builder.use("__nl"), ";"), loc(builder)),
            ),
        ),
        push(builder, out, _instruction(builder, _concatenate(builder, "throw ", value, ";"), loc(builder))),
    )


def _exception_hooks(builder):
    """The target's exception hooks. Every transfer the core makes is forward, to a landing later in the same or an
    enclosing region, so each is a `break` to the landing's labeled block (`h_resolve`), carrying the exception in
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
                        lowered_object_type(builder, "jinst"),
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
                builder.let("ins", host_call(builder, "h_insts", argument(builder, "inner"))),
                count_let(builder, "ni"),
                count_loop(builder, "ni", builder.use("ins")),
                builder.if_only(
                    builder.equal(builder.field(builder.use("ni"), "v"), number(builder, 0)),
                    return_method(builder, builder.eresult_ok(code_type(builder), argument(builder, "inner"))),
                ),
                builder.let("d", _label(builder, argument(builder, "dest"))),
                builder.let("ce", _fresh(builder, inner_field(builder, "mod"))),
                builder.let("out", _instructions_new(builder)),
                push(builder, builder.use("out"), _instruction(builder, builder.string("try {"), loc(builder))),
                _push_indented(builder, builder.use("ins"), builder.string_constant(""), "  "),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(builder, _concatenate(builder, "} catch (", builder.use("ce"), ") {"), loc(builder)),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(
                        builder,
                        _concatenate(
                            builder,
                            "  if (",
                            builder.use("ce"),
                            " instanceof Panic$) throw ",
                            builder.use("ce"),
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
                        _concatenate(builder, "  var ", builder.use("d"), "x = ", builder.use("ce"), ";"),
                        loc(builder),
                    ),
                ),
                push(
                    builder,
                    builder.use("out"),
                    _instruction(builder, _concatenate(builder, "  break ", builder.use("d"), ";"), loc(builder)),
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
                builder.let("k", _label(builder, argument(builder, "key"))),
                builder.let("out", _instructions_new(builder)),
                push(builder, builder.use("out"), _label_instruction(builder, builder.use("k"), loc(builder))),
                builder.let(
                    "v",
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
                                    _concatenate(builder, builder.use("k"), "x"),
                                ),
                            ),
                        ),
                        "__r",
                        builder.use("__r"),
                        return_method(builder, builder.eresult_errors(option_code_type, builder.use("__r"))),
                    ),
                ),
                # A conversion without code only changes the static type (the js value is the same): no block, so
                # the core guards the call straight to `next`, or not at all when there is no `next`.
                builder.if_only(
                    builder.not_(is_target_code(builder, code_value_code(builder, builder.use("v")))),
                    return_method(
                        builder, builder.eresult_ok(option_code_type, builder.option_none(code_type(builder)))
                    ),
                ),
                _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                _exception_transfer(
                    builder, builder.use("out"), argument(builder, "next"), _js_value_expr(builder, builder.use("v"))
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
                builder.let("k", _label(builder, argument(builder, "key"))),
                builder.let("out", _instructions_new(builder)),
                push(builder, builder.use("out"), _label_instruction(builder, builder.use("k"), loc(builder))),
                _append_code(builder, builder.use("out"), argument(builder, "cleanup")),
                _exception_transfer(
                    builder,
                    builder.use("out"),
                    argument(builder, "parent"),
                    _concatenate(builder, builder.use("k"), "x"),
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
                    "jb",
                    construct(
                        builder,
                        "jbinding",
                        builder.entry("name", _fresh(builder, inner_field(builder, "mod"))),
                        builder.entry("ty", argument(builder, "type")),
                    ),
                ),
                builder.return_(
                    builder.eresult_ok(
                        builder.module_builder.types_initial_bind_result(),
                        builder.call(
                            builder.module_builder.eval_initial_bind_result(),
                            builder.record(
                                builder.entry("binding", builder.use("jb")), builder.entry("slot", builder.use("jb"))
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
    variable assigned in each arm, typed by the first valued one (`_arm_stmts`)."""
    catch_ = argument(builder, "catch")
    return body(
        builder,
        builder.let("mod", inner_field(builder, "mod")),
        builder.let("join", builder.call_method(builder.use("mod"), "label_fresh", builder.tuple())),
        tm.arms_state(builder, builder.entry("res", _fresh(builder, builder.use("mod")))),
        builder.let("bo", _instructions_new(builder)),
        builder.let("b", argument(builder, "body")),
        # the body and the catch run before any failure leaves: their errors leave together
        tm.gather_let(builder, "__trc"),
        builder.module_builder.labeled(
            "__tbl",
            _arm_statements(
                builder, "b", tm.fail_collect(builder, "__trc", builder.module_builder.return_label("__tbl"))
            ),
        ),
        builder.if_only(
            builder.not_(code_value_ended(builder, argument(builder, "body"))),
            push(
                builder,
                builder.use("bo"),
                _instruction(builder, _concatenate(builder, "break ", builder.use("join"), ";"), loc(builder)),
            ),
        ),
        builder.if_only(
            builder.field(catch_, "is_some"),
            builder.module_builder.labeled(
                "__tcl",
                builder.sequence(
                    builder.let("cc", builder.field(catch_, "value")),
                    builder.let("h", _label(builder, builder.field(argument(builder, "catch_handler"), "value"))),
                    push(builder, builder.use("bo"), _label_instruction(builder, builder.use("h"), loc(builder))),
                    push(
                        builder,
                        builder.use("bo"),
                        _instruction(
                            builder,
                            _concatenate(
                                builder,
                                "var ",
                                builder.call_method(
                                    reinterpret(builder, builder.field(builder.use("cc"), "slot"), "jbinding"),
                                    "name",
                                    builder.tuple(),
                                ),
                                " = ",
                                builder.use("h"),
                                "x;",
                            ),
                            loc(builder),
                        ),
                    ),
                    builder.let("cb", builder.field(builder.use("cc"), "body")),
                    _arm_statements(
                        builder, "cb", tm.fail_collect(builder, "__trc", builder.module_builder.return_label("__tcl"))
                    ),
                    builder.if_only(
                        builder.not_(code_value_ended(builder, builder.use("cb"))),
                        push(
                            builder,
                            builder.use("bo"),
                            _instruction(
                                builder, _concatenate(builder, "break ", builder.use("join"), ";"), loc(builder)
                            ),
                        ),
                    ),
                ),
            ),
        ),
        tm.fail_gathered(builder, "__trc", tm.fail_return(builder)),
        push(builder, builder.use("bo"), _label_instruction(builder, builder.use("join"), loc(builder))),
        builder.if_only(
            builder.field(argument(builder, "finally_normal"), "is_some"),
            _append_code(builder, builder.use("bo"), builder.field(argument(builder, "finally_normal"), "value")),
        ),
        *tm.arms_finish(builder, _code_of(builder, builder.use("bo")), "try"),
        builder.let("all", _instructions_new(builder)),
        push(
            builder,
            builder.use("all"),
            _instruction(
                builder, _concatenate(builder, "var ", builder.field(builder.use("st"), "res"), ";"), loc(builder)
            ),
        ),
        builder.foreach(builder.use("bo"), "i0", push(builder, builder.use("all"), builder.use("i0"))),
        builder.return_(
            ok_code_value(
                builder,
                code_value_of(
                    builder,
                    _code_of(builder, builder.use("all")),
                    _js_value(
                        builder,
                        builder.field(builder.use("st"), "ty", "value"),
                        builder.field(builder.use("st"), "res"),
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
        ("jthrow", "jthrow_m", "js throw"),
        ("jpanic", "jpanic_m", "js panic"),
    ]:
        self_type(
            builder,
            out,
            object_name,
            builder.string(description),
            builder.aspect_dispatch(
                lower_use(builder, marker + "_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
            ),
            tm.no_cast_from(builder),
            tm.cast_from_panic(builder),
            no_cast_to(builder),
            cast_to_panic(builder),
            body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), marker))),
        )
        out.append(builder.implement_interface(builder.use(object_name), object_type(builder, marker)))
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                builder.module_builder.eval_aspect_bind(),
                builder.entry("bind", tm.bind_empty(builder, "jebinding")),
            )
        )
    exception_type = builder.field(xx(builder), "current_exception_type")
    out.append(
        builder.implement_interface(
            builder.use("jthrow"),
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
                            "v",
                            tm.as_eresult(
                                builder,
                                builder.module_builder.labeled(
                                    "__thv",
                                    builder.sequence(
                                        builder.if_only(
                                            builder.not_(builder.field(exception_type, "is_some")),
                                            tm.fail_error(
                                                builder,
                                                loc(builder),
                                                "js throw: the enclosing function declares no exception type",
                                            ),
                                        ),
                                        builder.module_builder.return_to(
                                            "__thv",
                                            tm.must_ok(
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
                            "dest",
                            builder.call(
                                builder.eval_builtin("exc_dest"),
                                builder.record(builder.entry("xx", xx(builder)), builder.entry("loc", loc(builder))),
                            ),
                        ),
                    ),
                    builder.let("out", _instructions_new(builder)),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                    _exception_transfer(
                        builder,
                        builder.use("out"),
                        builder.use("dest"),
                        _js_value_expr(builder, builder.use("v")),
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
            builder.use("jpanic"),
            aspect_interface(builder, "function"),
            builder.entry(
                "call",
                body(
                    builder,
                    builder.let("v", _convert_to(builder, _string_type(builder), argument(builder, "argument"))),
                    builder.let("out", _instructions_new(builder)),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                    push(
                        builder,
                        builder.use("out"),
                        _instruction(
                            builder,
                            _concatenate(builder, "throw new Panic$(", _js_value_expr(builder, builder.use("v")), ");"),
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
            builder.tuple(builder.field(xx_, "target"), lowered_object_type(builder, "jtarget")),
        ),
        "mod",
        builder.tuple(),
    )


def _definition_name(builder, fail=None):
    """In a definition's body: binds `name` to its constant string field `name`, else leaves by `fail` (the error
    result by default)."""
    fail = fail or tm.fail_return(builder)
    return [
        builder.let(
            "namecv", _definition_staged(builder, graft(builder, _definition_field(builder, "name", fail)), fail)
        ),
        builder.if_only(
            builder.not_(
                has_aspect_type(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("namecv")),
                    builder.module_builder.eval_aspect_string_const(),
                )
            ),
            fail("js definition name must be constant"),
        ),
        builder.let("name", _constant_string(builder, builder.use("namecv"))),
    ]


def _definition_object(builder, label, fail):
    """In a definition's body: binds `ot` to its constant type field `object`, a js.object type, else leaves by
    `fail`."""
    return [
        builder.let("ocv", _definition_field(builder, "object", fail)),
        *tm.const_type_argument(builder, label, builder.use("ocv"), "ot", fail),
        builder.if_only(
            builder.not_(has_aspect(builder, xx(builder), builder.use("ot"), "jobj_m")),
            fail(
                builder.concatenate(
                    builder.string(label + " object must be a js.object type, not "),
                    type_description(builder, builder.use("ot")),
                )
            ),
        ),
    ]


def _definition_declared_object(builder):
    """Binds `oo` to the definition's object type `ot` (`_definition_object`) as its object."""
    return builder.let("oo", reinterpret(builder, builder.use("ot"), "jt_obj"))


def _definition_wrapper(builder, callable_):
    """A definition's result: the lowering wrapper over the callable type object `callable_`."""
    return return_method(
        builder,
        ok_code_value(builder, _definition_staged(builder, builder.lower(tm.lower_wrapper(builder, callable_)))),
    )


def _definition_function(builder, out, kind):
    """`js.<kind>` for the kinds of TYPE_KINDS: a const function over its record of constants (`fn`/`ctor` take an
    optional `throws`), yielding the type (`members`: no value; `variant`, `method_ref`, `impl_new`: the callable, a
    lowering wrapper).
    """

    def is_(other_kind):
        return builder.module_builder.as_(builder.boolean(kind == other_kind), bool_type(builder))

    want = {
        "fn": ["params", "ret"],
        "ctor": ["params", "ret"],
        "array": ["elem"],
        "record": ["fields"],
        "record_declare": ["name"],
        "record_impl": ["rec", "fields"],
        "tagged_declare": ["name"],
        "tagged_impl": ["ty", "variants"],
        "object": ["name"],
        "members": ["object", "fields", "methods"],
        "index": ["object", "elem"],
        "variant": ["ty", "key"],
        "method_ref": ["object", "name"],
        "impl": ["name", "object", "inner", "methods"],
        "impl_new": ["ty"],
    }
    record_binds = [
        ("keys", builder.list_type(builder.module_builder.types_constkey())),
        ("elems", builder.list_type(eval_type(builder))),
    ]
    statements = [
        builder.let("argv", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(builder, error_code_value(builder, loc(builder), "js definition argument has no value")),
        ),
        builder.let(
            "rk",
            aspect_lookup(
                builder,
                xx(builder),
                code_value_value_type(builder, builder.use("argv")),
                aspect_interface(builder, "record"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("rk"), "is_some")),
            return_method(builder, error_code_value(builder, loc(builder), "js definition argument must be a record")),
        ),
        builder.let(
            "fields",
            interface_call(
                builder,
                aspect_interface(builder, "record"),
                "take_fields",
                builder.field(builder.use("rk"), "value"),
                builder.record(
                    builder.entry("xx", xx(builder)),
                    builder.entry("loc", loc(builder)),
                    builder.entry("value", code_value_value(builder, builder.use("argv"))),
                ),
            ),
        ),
    ]
    if kind in ("union", "tagged"):
        statements += [
            builder.let("vs", builder.list_new(_variant_entry_type(builder))),
            builder.let("tags", builder.list_new(string_type(builder))),
            # the variants in canonical key order (a tagged union's tags are their indices)
            builder.let("vks", builder.list_new(builder.module_builder.types_constkey())),
            builder.foreach(
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("rk"), "value"),
                ),
                "en",
                push(builder, builder.use("vks"), builder.field(builder.use("en"), "key")),
            ),
            # every variant is checked before any failure leaves: the errors of all of them together
            *tm.parts_each(
                builder,
                tm.fail_return(builder),
                "uvp",
                lambda part: builder.foreach(
                    builder.call(builder.eval_builtin("constkeys_canonical"), builder.use("vks")),
                    "vk",
                    part.block(
                        builder.let("vcv", _definition_field(builder, builder.use("vk"), part.fail)),
                        *tm.const_type_argument(builder, "js " + kind, builder.use("vcv"), "vt", part.fail),
                        builder.if_only(
                            or_bool(
                                builder,
                                builder.not_(has_aspect(builder, xx(builder), builder.use("vt"), "jtype_m")),
                                (
                                    or_bool(
                                        builder,
                                        has_aspect(builder, xx(builder), builder.use("vt"), "junion_m"),
                                        has_aspect(builder, xx(builder), builder.use("vt"), "jmethod_m"),
                                    )
                                    if kind == "union"
                                    else has_aspect(builder, xx(builder), builder.use("vt"), "jmethod_m")
                                ),
                            ),
                            part.fail(
                                builder.concatenate(
                                    builder.string("js " + kind + " members must be plain js types, not "),
                                    type_description(builder, builder.use("vt")),
                                )
                            ),
                        ),
                        *(
                            [
                                builder.let("vtag", _tag(builder, xx(builder), builder.use("vt"))),
                                builder.foreach(
                                    builder.use("tags"),
                                    "t0",
                                    builder.if_only(
                                        builder.equal(builder.use("t0"), builder.use("vtag")),
                                        part.fail(
                                            builder.concatenate(
                                                builder.string(
                                                    "js union members cannot be told apart: two have the runtime tag "
                                                ),
                                                builder.use("vtag"),
                                            )
                                        ),
                                    ),
                                ),
                                push(builder, builder.use("tags"), builder.use("vtag")),
                            ]
                            if kind == "union"
                            else []
                        ),
                        push(
                            builder,
                            builder.use("vs"),
                            builder.record(
                                builder.entry("key", builder.use("vk")), builder.entry("ty", builder.use("vt"))
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "ut",
                (
                    construct(builder, "jt_union", builder.entry("variants", builder.use("vs")))
                    if kind == "union"
                    else _tagged_new(
                        builder,
                        builder.option_none(string_type(builder)),
                        builder.not_(bool_false(builder)),
                        builder.use("vs"),
                    )
                ),
            ),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    _definition_staged(
                        builder, builder.lower(builder.module_builder.as_(builder.use("ut"), eval_type(builder)))
                    ),
                ),
            ),
        ]
    else:
        statements += [
            # `fn` and `ctor` take an optional `throws`.
            builder.let("hast", builder.record(builder.entry("v", bool_false(builder)))),
            builder.foreach(
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("rk"), "value"),
                ),
                "en0",
                builder.if_only(
                    tm.key_equals(builder, builder.field(builder.use("en0"), "key"), "throws"),
                    builder.module_builder.set(builder.field(builder.use("hast"), "v"), builder.boolean(True)),
                ),
            ),
            builder.let(
                "want",
                builder.if_else(
                    builder.field(builder.use("hast"), "v"),
                    builder.list_new(
                        string_type(builder), *[builder.string(wanted) for wanted in want[kind] + ["throws"]]
                    ),
                    builder.list_new(string_type(builder), *[builder.string(wanted) for wanted in want[kind]]),
                ),
            ),
            builder.let(
                "kc",
                builder.record(
                    builder.entry("n", builder.int_of(0)),
                    builder.entry("bad", builder.option_none(string_type(builder))),
                ),
            ),
            # every field name is checked, and the field set, before any failure leaves: their errors together
            tm.gather_let(builder, "__kfc"),
            builder.foreach(
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("rk"), "value"),
                ),
                "en",
                builder.sequence(
                    builder.increment(builder.field(builder.use("kc"), "n")),
                    builder.module_builder.labeled(
                        "__kfl",
                        builder.sequence(
                            builder.let(
                                "ks",
                                tm.key_name(
                                    builder,
                                    builder.field(builder.use("en"), "key"),
                                    tm.fail_collect(builder, "__kfc", builder.module_builder.return_label("__kfl")),
                                    "js " + kind + ": field names must be strings",
                                ),
                            ),
                            builder.let("hit", builder.record(builder.entry("v", bool_false(builder)))),
                            builder.foreach(
                                builder.use("want"),
                                "w",
                                builder.if_only(
                                    builder.equal(builder.use("w"), builder.use("ks")),
                                    builder.module_builder.set(
                                        builder.field(builder.use("hit"), "v"), builder.boolean(True)
                                    ),
                                ),
                            ),
                            builder.if_only(
                                builder.not_(builder.field(builder.use("hit"), "v")),
                                builder.module_builder.set(
                                    builder.field(builder.use("kc"), "bad"),
                                    builder.option_some(string_type(builder), builder.use("ks")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            count_let(builder, "wn"),
            count_loop(builder, "wn", builder.use("want")),
            builder.if_only(
                or_bool(
                    builder,
                    builder.field(builder.field(builder.use("kc"), "bad"), "is_some"),
                    builder.not_(
                        builder.equal(builder.field(builder.use("kc"), "n"), builder.field(builder.use("wn"), "v"))
                    ),
                ),
                tm.fail_collect(builder, "__kfc", builder.sequence())(
                    builder.concatenate(
                        builder.string("js definition takes exactly the fields "),
                        builder.join(builder.use("want"), ", "),
                    )
                ),
            ),
            tm.fail_gathered(builder, "__kfc", tm.fail_return(builder)),
        ]
        if kind in ("fn", "ctor"):
            statements += [
                # the parameters (each of them), the result and the exception are checked before any failure
                # leaves: their errors together
                builder.let("ptys", builder.list_new(eval_type(builder))),
                builder.let("thrs", builder.list_new(eval_type(builder))),
                tm.gather_let(builder, "__fnc"),
                _part_plain(
                    builder,
                    "__fnc",
                    "__fnp",
                    lambda fail: [
                        builder.let("pcv", _definition_field(builder, "params", fail)),
                        builder.let(
                            "ptk",
                            tm.tuple_parts(builder, xx(builder), loc(builder), builder.use("pcv")),
                        ),
                        builder.if_only(
                            builder.not_(builder.field(builder.use("ptk"), "is_some")),
                            fail("js fn/ctor params must be a tuple of types"),
                        ),
                        *tm.parts_each(
                            builder,
                            fail,
                            "fpp",
                            lambda part: builder.foreach(
                                builder.field(builder.use("ptk"), "value"),
                                "er",
                                part.block(
                                    builder.let("ecv", tm.unwrap_or(builder, builder.use("er"), part.fail)),
                                    *tm.const_type_argument(builder, "js fn/ctor", builder.use("ecv"), "pt", part.fail),
                                    builder.if_only(
                                        builder.not_(has_aspect(builder, xx(builder), builder.use("pt"), "jtype_m")),
                                        part.fail(
                                            builder.concatenate(
                                                builder.string("js fn/ctor parameters must be js types, not "),
                                                type_description(builder, builder.use("pt")),
                                            )
                                        ),
                                    ),
                                    push(builder, builder.use("ptys"), builder.use("pt")),
                                ),
                            ),
                        ),
                    ],
                ),
                _part_bound(
                    builder,
                    "__fnc",
                    "__fnr",
                    [("rt", eval_type(builder))],
                    lambda fail: [
                        builder.let("rcv", _definition_field(builder, "ret", fail)),
                        *tm.const_type_argument(builder, "js fn/ctor", builder.use("rcv"), "rt", fail),
                        builder.if_only(
                            builder.not_(
                                or_bool(
                                    builder,
                                    has_aspect(builder, xx(builder), builder.use("rt"), "jtype_m"),
                                    and_bool(
                                        builder,
                                        is_("fn"),
                                        has_aspect(builder, xx(builder), builder.use("rt"), "jvoid_m"),
                                    ),
                                )
                            ),
                            fail(
                                builder.concatenate(
                                    builder.string("js fn/ctor ret must be a js type (or void for fn), not "),
                                    type_description(builder, builder.use("rt")),
                                )
                            ),
                        ),
                    ],
                ),
                builder.if_only(
                    builder.field(builder.use("hast"), "v"),
                    _part_plain(
                        builder,
                        "__fnc",
                        "__fnt",
                        lambda fail: [
                            builder.let("tcv", _definition_field(builder, "throws", fail)),
                            *tm.const_type_argument(builder, "js fn/ctor", builder.use("tcv"), "tt", fail),
                            builder.if_only(
                                builder.not_(has_aspect(builder, xx(builder), builder.use("tt"), "jtype_m")),
                                fail(
                                    builder.concatenate(
                                        builder.string("js fn/ctor throws must be a js type, not "),
                                        type_description(builder, builder.use("tt")),
                                    )
                                ),
                            ),
                            push(builder, builder.use("thrs"), builder.use("tt")),
                        ],
                    ),
                ),
                tm.fail_gathered(builder, "__fnc", tm.fail_return(builder)),
                *_part_read(builder, "__fnr", [("rt", eval_type(builder))]),
                builder.let(
                    "thr",
                    builder.if_else(
                        builder.field(builder.use("hast"), "v"),
                        builder.option_some(
                            eval_type(builder), builder.call_method(builder.use("thrs"), "get", builder.int_of(0))
                        ),
                        builder.option_none(eval_type(builder)),
                    ),
                ),
                builder.let(
                    "sig",
                    builder.if_else(
                        is_("fn"),
                        builder.module_builder.as_(
                            construct(
                                builder,
                                "jt_fn",
                                builder.entry("params", builder.use("ptys")),
                                builder.entry("ret", builder.use("rt")),
                                builder.entry("throws", builder.use("thr")),
                            ),
                            eval_type(builder),
                        ),
                        builder.module_builder.as_(
                            construct(
                                builder,
                                "jt_ctor",
                                builder.entry("params", builder.use("ptys")),
                                builder.entry("ret", builder.use("rt")),
                                builder.entry("throws", builder.use("thr")),
                            ),
                            eval_type(builder),
                        ),
                    ),
                ),
                return_method(
                    builder, ok_code_value(builder, _definition_staged(builder, builder.lower(builder.use("sig"))))
                ),
            ]
        elif kind == "array":
            statements += [
                builder.let("ecv", _definition_field(builder, "elem")),
                *tm.const_type_argument(builder, "js array", builder.use("ecv"), "el"),
                builder.if_only(
                    builder.not_(has_aspect(builder, xx(builder), builder.use("el"), "jtype_m")),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("js array elem must be a js type, not "),
                                type_description(builder, builder.use("el")),
                            ),
                        ),
                    ),
                ),
                builder.let("at", construct(builder, "jt_array", builder.entry("elem", builder.use("el")))),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        _definition_staged(
                            builder, builder.lower(builder.module_builder.as_(builder.use("at"), eval_type(builder)))
                        ),
                    ),
                ),
            ]
        elif kind == "record":
            statements += [
                *_record_fields(builder, "js record", "fields", tm.fail_return(builder)),
                builder.let(
                    "rt",
                    construct(
                        builder,
                        "jt_rec",
                        builder.entry("id", tm.fresh_unique(builder)),
                        builder.entry("named", builder.option_none(string_type(builder))),
                        builder.entry("impl", builder.not_(bool_false(builder))),
                        builder.entry("keys", builder.use("keys")),
                        builder.entry("elems", builder.use("elems")),
                    ),
                ),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        _definition_staged(
                            builder, builder.lower(builder.module_builder.as_(builder.use("rt"), eval_type(builder)))
                        ),
                    ),
                ),
            ]
        elif kind == "record_declare":
            statements += [
                *_definition_name(builder),
                builder.let(
                    "rt",
                    construct(
                        builder,
                        "jt_rec",
                        builder.entry("id", tm.fresh_unique(builder)),
                        builder.entry("named", builder.option_some(string_type(builder), builder.use("name"))),
                        builder.entry("impl", bool_false(builder)),
                        builder.entry("keys", builder.list_new(builder.module_builder.types_constkey())),
                        builder.entry("elems", builder.list_new(eval_type(builder))),
                    ),
                ),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        _definition_staged(
                            builder, builder.lower(builder.module_builder.as_(builder.use("rt"), eval_type(builder)))
                        ),
                    ),
                ),
            ]
        elif kind == "tagged_declare":
            statements += [
                *_definition_name(builder),
                builder.let(
                    "tt",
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
                            builder, builder.lower(builder.module_builder.as_(builder.use("tt"), eval_type(builder)))
                        ),
                    ),
                ),
            ]
        elif kind == "tagged_impl":
            statements += [
                builder.let("tcv", _definition_field(builder, "ty")),
                *tm.const_type_argument(builder, "js tagged_impl", builder.use("tcv"), "tty"),
                builder.if_only(
                    or_bool(
                        builder,
                        builder.not_(has_aspect(builder, xx(builder), builder.use("tty"), "jtagged_m")),
                        builder.not_(aspect_call(builder, xx(builder), builder.use("tty"), "jtagged_m", "nominal")),
                    ),
                    return_method(
                        builder,
                        error_code_value(builder, loc(builder), "js tagged_impl ty must be a js.tagged_declare type"),
                    ),
                ),
                *_record_fields(builder, "js tagged_impl", "variants", tm.fail_return(builder)),
                builder.let("vs", builder.list_new(_variant_entry_type(builder))),
                tm.zip_lists(
                    builder,
                    builder.use("keys"),
                    builder.use("elems"),
                    "vk",
                    "vt",
                    eval_type(builder),
                    builder.sequence(
                        builder.if_only(
                            has_aspect(builder, xx(builder), builder.use("vt"), "jmethod_m"),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("js tagged_impl members must be plain js types, not "),
                                        type_description(builder, builder.use("vt")),
                                    ),
                                ),
                            ),
                        ),
                        push(
                            builder,
                            builder.use("vs"),
                            builder.record(
                                builder.entry("key", builder.use("vk")), builder.entry("ty", builder.use("vt"))
                            ),
                        ),
                    ),
                ),
                builder.call_method(
                    reinterpret(builder, builder.use("tty"), "jt_tagged"), "set_variants", builder.use("vs")
                ),
                return_method(
                    builder, ok_code_value(builder, code_value_no_value(builder, code_none(builder, loc(builder))))
                ),
            ]
        elif kind == "record_impl":
            statements += [
                # the record and its fields are checked before any failure leaves: their errors together
                tm.gather_let(builder, "__ric"),
                _part_bound(
                    builder,
                    "__ric",
                    "__rir",
                    [("rty", eval_type(builder))],
                    lambda fail: [
                        builder.let("rcv", _definition_field(builder, "rec", fail)),
                        *tm.const_type_argument(builder, "js record_impl", builder.use("rcv"), "rty", fail),
                        builder.if_only(
                            builder.not_(has_aspect(builder, xx(builder), builder.use("rty"), "jrec_m")),
                            fail("js record_impl rec must be a js.record_declare type"),
                        ),
                    ],
                ),
                _part_bound(
                    builder,
                    "__ric",
                    "__rif",
                    record_binds,
                    lambda fail: _record_fields(builder, "js record_impl", "fields", fail),
                ),
                tm.fail_gathered(builder, "__ric", tm.fail_return(builder)),
                *_part_read(builder, "__rir", [("rty", eval_type(builder))]),
                *_part_read(builder, "__rif", record_binds),
                builder.call_method(
                    reinterpret(builder, builder.use("rty"), "jt_rec"),
                    "set_fields",
                    builder.record(
                        builder.entry("keys", builder.use("keys")), builder.entry("elems", builder.use("elems"))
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
                    builder.let(kind + "_cv", _definition_field(builder, kind, fail)),
                    builder.let(
                        kind + "_rk",
                        aspect_lookup(
                            builder,
                            xx(builder),
                            code_value_value_type(builder, builder.use(kind + "_cv")),
                            aspect_interface(builder, "record"),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use(kind + "_rk"), "is_some")),
                        fail("js members " + kind + " must be a record of types"),
                    ),
                    builder.let(
                        kind + "_f",
                        interface_call(
                            builder,
                            aspect_interface(builder, "record"),
                            "take_fields",
                            builder.field(builder.use(kind + "_rk"), "value"),
                            builder.record(
                                builder.entry("xx", xx(builder)),
                                builder.entry("loc", loc(builder)),
                                builder.entry("value", code_value_value(builder, builder.use(kind + "_cv"))),
                            ),
                        ),
                    ),
                    *tm.parts_each(
                        builder,
                        fail,
                        kind + "_mp",
                        lambda part: builder.foreach(
                            interface_call_no_argument(
                                builder,
                                aspect_interface(builder, "record"),
                                "field_types",
                                builder.field(builder.use(kind + "_rk"), "value"),
                            ),
                            "en",
                            part.block(
                                builder.let(
                                    "mk",
                                    tm.key_name(
                                        builder,
                                        builder.field(builder.use("en"), "key"),
                                        part.fail,
                                        "js members: member names must be strings",
                                    ),
                                ),
                                builder.let(
                                    "mcv",
                                    tm.unwrap_or(
                                        builder,
                                        builder.call_method(builder.use(kind + "_f"), "get", builder.use("mk")),
                                        part.fail,
                                    ),
                                ),
                                *tm.const_type_argument(builder, "js members", builder.use("mcv"), "mt", part.fail),
                                builder.if_only(
                                    builder.not_(
                                        has_aspect(
                                            builder,
                                            xx(builder),
                                            builder.use("mt"),
                                            ("jfn_m" if kind == "methods" else "jtype_m"),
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
                                            type_description(builder, builder.use("mt")),
                                        )
                                    ),
                                ),
                                push(
                                    builder,
                                    builder.use(kind + "_ms"),
                                    builder.record(
                                        builder.entry("key", builder.field(builder.use("en"), "key")),
                                        builder.entry("name", builder.use("mk")),
                                        builder.entry("ty", builder.use("mt")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ]

            statements += [
                tm.gather_let(builder, "__mbc"),
                _part_bound(
                    builder,
                    "__mbc",
                    "__mbo",
                    [("ot", eval_type(builder))],
                    lambda fail: _definition_object(builder, "js members", fail),
                ),
                *[builder.let(kind + "_ms", builder.list_new(_member_type(builder))) for kind in ["fields", "methods"]],
                *[
                    _part_plain(builder, "__mbc", "__mbg_" + kind, lambda fail, kind=kind: group(kind, fail))
                    for kind in ["fields", "methods"]
                ],
                tm.fail_gathered(builder, "__mbc", tm.fail_return(builder)),
                *_part_read(builder, "__mbo", [("ot", eval_type(builder))]),
                _definition_declared_object(builder),
                *[
                    builder.foreach(
                        builder.use(kind + "_ms"),
                        "mm0",
                        builder.call_method(builder.use("oo"), "add_" + kind, builder.use("mm0")),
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
                tm.gather_let(builder, "__ixc"),
                _part_bound(
                    builder,
                    "__ixc",
                    "__ixo",
                    [("ot", eval_type(builder))],
                    lambda fail: _definition_object(builder, "js index", fail),
                ),
                _part_bound(
                    builder,
                    "__ixc",
                    "__ixe",
                    [("et", eval_type(builder))],
                    lambda fail: [
                        builder.let("ecv", _definition_field(builder, "elem", fail)),
                        *tm.const_type_argument(builder, "js index", builder.use("ecv"), "et", fail),
                        builder.if_only(
                            builder.not_(has_aspect(builder, xx(builder), builder.use("et"), "jtype_m")),
                            fail(
                                builder.concatenate(
                                    builder.string("js index elem must be a js type, not "),
                                    type_description(builder, builder.use("et")),
                                )
                            ),
                        ),
                    ],
                ),
                tm.fail_gathered(builder, "__ixc", tm.fail_return(builder)),
                *_part_read(builder, "__ixo", [("ot", eval_type(builder))]),
                *_part_read(builder, "__ixe", [("et", eval_type(builder))]),
                _definition_declared_object(builder),
                *[
                    builder.foreach(
                        builder.call_method(builder.use("oo"), kind, builder.tuple()),
                        "xm",
                        builder.if_only(
                            tm.key_equals(builder, _member_key(builder, builder.use("xm")), "at"),
                            *tm.error_push(
                                builder,
                                "__ixc",
                                builder.concatenate(
                                    builder.string("js index: "),
                                    type_description(builder, builder.use("ot")),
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
                tm.fail_gathered(builder, "__ixc", tm.fail_return(builder)),
                builder.call_method(
                    builder.use("oo"),
                    "add_index",
                    builder.record(
                        builder.entry(
                            "key",
                            builder.module_builder.as_(builder.string("at"), builder.module_builder.types_constkey()),
                        ),
                        builder.entry("name", builder.string("at")),
                        builder.entry("ty", builder.use("et")),
                    ),
                ),
                return_method(
                    builder, ok_code_value(builder, code_value_no_value(builder, code_none(builder, loc(builder))))
                ),
            ]
        elif kind == "method_ref":
            statements += [
                # the name and the object are checked before any failure leaves: their errors together
                tm.gather_let(builder, "__mrc"),
                _part_bound(
                    builder,
                    "__mrc",
                    "__mrn",
                    [("name", string_type(builder))],
                    lambda fail: _definition_name(builder, fail),
                ),
                _part_bound(
                    builder,
                    "__mrc",
                    "__mro",
                    [("ot", eval_type(builder))],
                    lambda fail: _definition_object(builder, "js method_ref", fail),
                ),
                tm.fail_gathered(builder, "__mrc", tm.fail_return(builder)),
                *_part_read(builder, "__mrn", [("name", string_type(builder))]),
                *_part_read(builder, "__mro", [("ot", eval_type(builder))]),
                _definition_declared_object(builder),
                builder.let(
                    "ms",
                    tm.member_find(
                        builder,
                        builder.call_method(builder.use("oo"), "methods", builder.tuple()),
                        _member_type(builder),
                        lambda member: _member_key(builder, member),
                        builder.module_builder.as_(builder.use("name"), builder.module_builder.types_constkey()),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.field(builder.use("ms"), "is_some")),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                type_description(builder, builder.use("ot")),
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
                        "jt_mref",
                        builder.entry("object", builder.use("ot")),
                        builder.entry("name", builder.use("name")),
                        builder.entry("sig", builder.field(builder.use("ms"), "value", "m", "ty")),
                    ),
                ),
            ]
        elif kind == "impl":
            method_fail = tm.fail_collect(builder, "__imc", builder.module_builder.return_label("__iml"))
            methods_spec = (
                "keyed",
                (
                    "rec",
                    [("params", ("tuple", "str", string_type(builder))), ("body", "expr")],
                ),
            )
            implementation_parts = [
                ("__imn", [("name", string_type(builder))], lambda fail: _definition_name(builder, fail)),
                ("__imo", [("ot", eval_type(builder))], lambda fail: _definition_object(builder, "js impl", fail)),
                (
                    "__imi",
                    [("it", eval_type(builder))],
                    lambda fail: [
                        builder.let("icv", _definition_field(builder, "inner", fail)),
                        *tm.const_type_argument(builder, "js impl", builder.use("icv"), "it", fail),
                        builder.if_only(
                            builder.not_(has_aspect(builder, xx(builder), builder.use("it"), "jtype_m")),
                            fail(
                                builder.concatenate(
                                    builder.string("js impl inner must be a js type, not "),
                                    type_description(builder, builder.use("it")),
                                )
                            ),
                        ),
                    ],
                ),
                (
                    "__imm",
                    [("mm", tm.spec_type(builder, methods_spec))],
                    lambda fail: tm.const_argument(
                        builder, "js impl", _definition_field(builder, "methods", fail), methods_spec, "mm", fail=fail
                    ),
                ),
            ]
            statements += [
                # the name, object, inner type and methods are checked before any failure leaves, then the methods
                # against the object's: each group's errors together
                tm.gather_let(builder, "__imc"),
                *[
                    _part_bound(builder, "__imc", label, binds, statements_)
                    for label, binds, statements_ in implementation_parts
                ],
                tm.fail_gathered(builder, "__imc", tm.fail_return(builder)),
                *[
                    statement
                    for label, binds, _ in implementation_parts
                    for statement in _part_read(builder, label, binds)
                ],
                _definition_declared_object(builder),
                builder.let("om", builder.call_method(builder.use("oo"), "methods", builder.tuple())),
                builder.if_only(
                    builder.not_(builder.equal(_count(builder, builder.use("mm")), _count(builder, builder.use("om")))),
                    tm.fail_collect(builder, "__imc", builder.sequence())(
                        builder.concatenate(
                            builder.string("js impl methods must be exactly the methods of "),
                            type_description(builder, builder.use("ot")),
                        )
                    ),
                ),
                builder.let("ims", builder.list_new(_member_type(builder))),
                builder.foreach(
                    builder.use("om"),
                    "sm",
                    builder.module_builder.labeled(
                        "__iml",
                        builder.sequence(
                            builder.if_only(
                                builder.not_(
                                    builder.call_method(
                                        builder.use("mm"), "has", _member_key(builder, builder.use("sm"))
                                    )
                                ),
                                method_fail(
                                    builder.concatenate(
                                        builder.string("js impl misses the method "),
                                        builder.field(builder.use("sm"), "name"),
                                    )
                                ),
                            ),
                            builder.let(
                                "me",
                                builder.call_method(builder.use("mm"), "get", _member_key(builder, builder.use("sm"))),
                            ),
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        _count(builder, builder.field(builder.use("me"), "params")),
                                        _count(
                                            builder,
                                            aspect_call(
                                                builder,
                                                xx(builder),
                                                builder.field(builder.use("sm"), "ty"),
                                                "jfn_m",
                                                "params",
                                            ),
                                        ),
                                    )
                                ),
                                method_fail(
                                    builder.concatenate(
                                        builder.string("js impl method "),
                                        builder.field(builder.use("sm"), "name"),
                                        builder.string(" names a parameter per argument of "),
                                        type_description(builder, builder.field(builder.use("sm"), "ty")),
                                    )
                                ),
                            ),
                            builder.let("mps", builder.list_new(string_type(builder), builder.string("inner"))),
                            builder.foreach(
                                builder.field(builder.use("me"), "params"),
                                "__pn",
                                push(builder, builder.use("mps"), builder.use("__pn")),
                            ),
                            builder.let("mid", tm.fresh_unique(builder)),
                            builder.let(
                                "mname",
                                builder.concatenate(
                                    builder.use("name"), builder.string("_"), builder.field(builder.use("sm"), "name")
                                ),
                            ),
                            builder.let(
                                "mcell", tm.cell_new(builder, "jcell", builder.use("mid"), builder.use("mname"))
                            ),
                            builder.let(
                                "mty",
                                _implementation_signature(
                                    builder, builder.use("it"), builder.field(builder.use("sm"), "ty")
                                ),
                            ),
                            builder.let(
                                "md",
                                construct(
                                    builder,
                                    "jfdep",
                                    builder.entry("id", builder.use("mid")),
                                    builder.entry("name", builder.use("mname")),
                                    builder.entry("params", builder.use("mps")),
                                    builder.entry("ty", builder.use("mty")),
                                    builder.entry("cell", builder.use("mcell")),
                                ),
                            ),
                            # the method compiled now, into its cell (its errors are its first use's)
                            *tm.dependency_compile(
                                builder,
                                _DEPENDENCY_COMPILE,
                                lambda field_name: {
                                    "id": builder.use("mid"),
                                    "name": builder.use("mname"),
                                    "params": builder.use("mps"),
                                    "ty": builder.use("mty"),
                                    "body": builder.field(builder.use("me"), "body"),
                                    "cell": builder.use("mcell"),
                                }[field_name],
                                lambda errors: builder.sequence(
                                    builder.call_method(builder.use("mcell"), "set_errs", errors), builder.sequence()
                                ),
                            ),
                            push(
                                builder,
                                builder.use("ims"),
                                builder.record(
                                    builder.entry("key", _member_key(builder, builder.use("sm"))),
                                    builder.entry("name", builder.field(builder.use("sm"), "name")),
                                    builder.entry(
                                        "ty", builder.module_builder.as_(builder.use("md"), eval_type(builder))
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                tm.fail_gathered(builder, "__imc", tm.fail_return(builder)),
                builder.let(
                    "imt",
                    construct(
                        builder,
                        "jt_impl",
                        builder.entry("id", tm.fresh_unique(builder)),
                        builder.entry("name", builder.use("name")),
                        builder.entry("object", builder.use("ot")),
                        builder.entry("inner", builder.use("it")),
                        builder.entry("methods", builder.use("ims")),
                    ),
                ),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        _definition_staged(
                            builder, builder.lower(builder.module_builder.as_(builder.use("imt"), eval_type(builder)))
                        ),
                    ),
                ),
            ]
        elif kind == "impl_new":
            statements += [
                builder.let("tcv", _definition_field(builder, "ty")),
                *tm.const_type_argument(builder, "js impl_new", builder.use("tcv"), "tt"),
                builder.if_only(
                    builder.not_(has_aspect(builder, xx(builder), builder.use("tt"), "jimpl_m")),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("js impl_new ty must be a js.impl type, not "),
                                type_description(builder, builder.use("tt")),
                            ),
                        ),
                    ),
                ),
                _definition_wrapper(builder, construct(builder, "jt_inew", builder.entry("ty", builder.use("tt")))),
            ]
        elif kind == "variant":
            statements += [
                # the key and the type are checked before any failure leaves: their errors together
                tm.gather_let(builder, "__vrc"),
                _part_bound(
                    builder,
                    "__vrc",
                    "__vrk",
                    [("vkey", builder.module_builder.types_constkey())],
                    lambda fail: tm.const_argument(
                        builder, "js variant", _definition_field(builder, "key", fail), "key", "vkey", fail=fail
                    ),
                ),
                _part_bound(
                    builder,
                    "__vrc",
                    "__vrt",
                    [("tt", eval_type(builder))],
                    lambda fail: [
                        builder.let("tcv", _definition_field(builder, "ty", fail)),
                        *tm.const_type_argument(builder, "js variant", builder.use("tcv"), "tt", fail),
                        builder.if_only(
                            builder.not_(has_aspect(builder, xx(builder), builder.use("tt"), "jtagged_m")),
                            fail(
                                builder.concatenate(
                                    builder.string("js variant ty must be a js.tagged type, not "),
                                    type_description(builder, builder.use("tt")),
                                )
                            ),
                        ),
                    ],
                ),
                tm.fail_gathered(builder, "__vrc", tm.fail_return(builder)),
                *_part_read(builder, "__vrk", [("vkey", builder.module_builder.types_constkey())]),
                *_part_read(builder, "__vrt", [("tt", eval_type(builder))]),
                builder.let(
                    "vfind",
                    builder.record(builder.entry("i", builder.int_of(0)), builder.entry("at", builder.int_of(0))),
                ),
                builder.let("pl", builder.list_new(eval_type(builder))),
                builder.foreach(
                    aspect_call(builder, xx(builder), builder.use("tt"), "jtagged_m", "variants"),
                    "vr0",
                    builder.sequence(
                        builder.if_only(
                            builder.equal(builder.field(builder.use("vr0"), "key"), builder.use("vkey")),
                            builder.sequence(
                                builder.module_builder.set(
                                    builder.field(builder.use("vfind"), "at"), builder.field(builder.use("vfind"), "i")
                                ),
                                push(builder, builder.use("pl"), builder.field(builder.use("vr0"), "ty")),
                            ),
                        ),
                        builder.increment(builder.field(builder.use("vfind"), "i")),
                    ),
                ),
                builder.if_only(
                    builder.equal(_count(builder, builder.use("pl")), builder.int_of(0)),
                    return_method(
                        builder,
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                type_description(builder, builder.use("tt")),
                                builder.string(" has no variant "),
                                tm.key_string(builder, builder.use("vkey")),
                            ),
                        ),
                    ),
                ),
                _definition_wrapper(
                    builder,
                    construct(
                        builder,
                        "jt_variant",
                        builder.entry("ty", builder.use("tt")),
                        builder.entry("key", builder.use("vkey")),
                        builder.entry("index", builder.field(builder.use("vfind"), "at")),
                        builder.entry("payload", builder.call_method(builder.use("pl"), "get", builder.int_of(0))),
                    ),
                ),
            ]
        else:
            statements += [
                *_definition_name(builder),
                builder.let(
                    "obt",
                    construct(
                        builder,
                        "jt_obj",
                        builder.entry("id", tm.fresh_unique(builder)),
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
                            builder, builder.lower(builder.module_builder.as_(builder.use("obt"), eval_type(builder)))
                        ),
                    ),
                ),
            ]
    target_mb.const_function(builder, out, kind + "_b", "js." + kind, body(builder, *statements))


def _declaration_functions(builder, out):
    """The declarations as host functions: `global_fn{name, ty}` (a js global of type `ty`), `var_fn{mod, name, ty}`
    (a module variable, declared) and `func_fn{mod, name, params, ty, body}` (a function compiled into the module);
    each yields the lowering wrapper over `jglobal` naming the symbol, so a declaration is a host value, and an empty
    of that type (the place it names) inside a js body."""
    module_type = builder.field(builder.use("mod_o"), "type")

    def wrap(name, type_):
        return tm.lower_wrapper(
            builder,
            builder.call(
                builder.field(builder.lower_use("k"), "jglobal_new"),
                builder.record(builder.entry("name", name), builder.entry("ty", type_)),
            ),
        )

    tm.function_definition(
        builder,
        out,
        "js",
        "global_fn",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("ty", eval_type(builder))),
        builder.module_builder.eval_value(),
    )
    tm.function_implementation(
        builder,
        out,
        "global_fn",
        body(builder, builder.return_(wrap(argument(builder, "name"), argument(builder, "ty")))),
    )
    tm.function_definition(
        builder,
        out,
        "js",
        "var_fn",
        builder.record(
            builder.entry("mod", module_type),
            builder.entry("name", string_type(builder)),
            builder.entry("ty", eval_type(builder)),
        ),
        builder.module_builder.eval_value(),
    )
    tm.function_implementation(
        builder,
        out,
        "var_fn",
        body(
            builder,
            builder.let(
                "n",
                builder.call_method(
                    builder.call_method(argument(builder, "mod"), "m", builder.tuple()),
                    "variable",
                    argument(builder, "name"),
                ),
            ),
            builder.return_(wrap(builder.use("n"), argument(builder, "ty"))),
        ),
    )
    tm.function_definition(
        builder,
        out,
        "js",
        "func_fn",
        builder.record(
            builder.entry("mod", module_type),
            builder.entry("name", string_type(builder)),
            builder.entry("params", builder.list_type(string_type(builder))),
            builder.entry("ty", eval_type(builder)),
            builder.entry("body", builder.module_builder.types_expr()),
        ),
        builder.module_builder.eval_value(),
    )
    tm.function_module_throws(builder, "func_fn")
    tm.function_implementation(
        builder,
        out,
        "func_fn",
        body(
            builder,
            builder.let(
                "sym",
                module_must(
                    builder,
                    builder.call_method(
                        builder.call_method(argument(builder, "mod"), "m", builder.tuple()),
                        "func",
                        builder.record(
                            builder.entry("name", argument(builder, "name")),
                            builder.entry("params", argument(builder, "params")),
                            builder.entry("ty", argument(builder, "ty")),
                            builder.entry("body", argument(builder, "body")),
                        ),
                    ),
                ),
            ),
            builder.return_(wrap(builder.use("sym"), argument(builder, "ty"))),
        ),
    )
    # `h_fn{params, ret, throws}`: a function type from a host list of parameter types (`fn` takes a tuple: this is
    # for host code building signatures from lists, as a library building glue over a spec does); `h_ctor` the same
    # for a constructor's type.
    for host_name, object_name in [("h_fn", "jt_fn"), ("h_ctor", "jt_ctor")]:
        _host_callable(builder, out, host_name, object_name)
    tm.function_definition(
        builder,
        out,
        "js",
        "gen_fn",
        builder.record(
            builder.entry("mod", module_type),
            builder.entry("name", string_type(builder)),
            builder.entry("params", builder.list_type(string_type(builder))),
            builder.entry("ty", eval_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("gen", builder.module_builder.eval_value()),
        ),
        builder.module_builder.eval_value(),
    )
    tm.function_module_throws(builder, "gen_fn")
    tm.function_implementation(
        builder,
        out,
        "gen_fn",
        body(
            builder,
            builder.let(
                "sym",
                module_must(
                    builder,
                    builder.call_method(
                        builder.call_method(argument(builder, "mod"), "m", builder.tuple()),
                        "func_gen",
                        builder.record(
                            builder.entry("name", argument(builder, "name")),
                            builder.entry("params", argument(builder, "params")),
                            builder.entry("ty", argument(builder, "ty")),
                            builder.entry("loc", argument(builder, "loc")),
                            builder.entry("gen", argument(builder, "gen")),
                        ),
                    ),
                ),
            ),
            builder.return_(wrap(builder.use("sym"), argument(builder, "ty"))),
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
    type_stage.append(builder.let("srcmap", builder.import_local("srcmap", srcmap.FILE)))
    type_stage.append(builder.let("d", builder.define()))
    type_stage.append(builder.option_type_let())
    define_interface(
        builder,
        type_stage,
        "jtype_m",
        builder.entry("tag", string_type(builder)),
        builder.entry("base", eval_type(builder)),
    )
    for interface_name in [
        "jnumber_m",
        "jbigint_m",
        "jbool_m",
        "jstring_m",
        "jnull_m",
        "jundef_m",
        "jvoid_m",
        "jany_m",
    ]:
        define_interface(builder, type_stage, interface_name)
    for interface_name in ["jfn_m", "jctor_m"]:
        define_interface(
            builder,
            type_stage,
            interface_name,
            builder.entry("params", builder.list_type(eval_type(builder))),
            builder.entry("ret", eval_type(builder)),
            builder.entry("throws", builder.call(builder.module_builder.types_option(), eval_type(builder))),
        )
    define_interface(
        builder,
        type_stage,
        "jglobal_m",
        builder.entry("name", string_type(builder)),
        builder.entry("ty", eval_type(builder)),
    )
    # A function dependency's cell: made when the dependency is declared, holding its unit (a `jfunc`, as an
    # `eval.value`) once its body is compiled, or the body's compile errors; a body using the dependency records the
    # cell, so a dependency declared before it is implemented (mutual recursion) is found by the assembler.
    tm.dependency_cell(builder, type_stage, "jcell", "js dependency cell")
    tm.define_record(
        builder,
        type_stage,
        "jdepuse",
        "js dependency use",
        [("cell", tm.object_type(builder, "jcell")), ("loc", tm.loc_type(builder))],
    )
    define_interface(
        builder,
        type_stage,
        "jfdep_m",
        *[builder.entry(field_name, field_type) for field_name, field_type in _function_dependency_fields(builder)],
    )
    define_interface(
        builder,
        type_stage,
        "jddep_m",
        *[builder.entry(field_name, field_type) for field_name, field_type in _data_dependency_fields(builder)],
    )
    define_interface(builder, type_stage, "jarray_m", builder.entry("elem", eval_type(builder)))
    define_interface(builder, type_stage, "jcursor_m", builder.entry("elem", eval_type(builder)))
    define_interface(
        builder,
        type_stage,
        "jrec_m",
        builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
        builder.entry("elems", builder.list_type(eval_type(builder))),
        builder.entry("id", tm.unique_type(builder)),
        builder.entry("nominal", bool_type(builder)),
    )
    # A method value's form: a member call `recv.name(args)` or a wrapping function `js(recv)` (the numeric
    # conversions); the receiver is the value's expression either way.
    type_stage.append(builder.let("jmform_u", builder.call_method_no_argument(builder.use("d"), "union")))
    for name, tag, fields in [
        ("jmf_dot", "dot", [("name", string_type(builder))]),
        ("jmf_wrap", "wrap", [("js", string_type(builder))]),
    ]:
        type_stage.append(
            builder.let(
                name,
                builder.call_method(
                    builder.use("jmform_u"),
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
        "jmethod_m",
        builder.entry("form", object_type(builder, "jmform_u")),
        builder.entry("sig", eval_type(builder)),
    )
    define_interface(
        builder,
        type_stage,
        "jobj_m",
        builder.entry("id", tm.unique_type(builder)),
        builder.entry("name", string_type(builder)),
    )
    define_interface(builder, type_stage, "junion_m", builder.entry("variants", _variants_type(builder)))
    define_interface(
        builder,
        type_stage,
        "jtagged_m",
        builder.entry("variants", _variants_type(builder)),
        builder.entry("id", tm.unique_type(builder)),
        builder.entry("nominal", bool_type(builder)),
    )
    define_interface(
        builder,
        type_stage,
        "jvariant_m",
        builder.entry("ty", eval_type(builder)),
        builder.entry("key", builder.module_builder.types_constkey()),
    )
    define_interface(
        builder,
        type_stage,
        "jmref_m",
        builder.entry("object", eval_type(builder)),
        builder.entry("name", string_type(builder)),
    )
    define_interface(
        builder,
        type_stage,
        "jimpl_m",
        builder.entry("id", tm.unique_type(builder)),
        builder.entry("object", eval_type(builder)),
        builder.entry("inner", eval_type(builder)),
        builder.entry("methods", _members_type(builder)),
    )
    define_interface(builder, type_stage, "jinew_m", builder.entry("ty", eval_type(builder)))
    define_interface(builder, type_stage, "jinst_m")
    define_interface(builder, type_stage, "jlabel_m")
    define_interface(builder, type_stage, "jmod_m")
    define_interface(builder, type_stage, "jbinding_m")
    define_interface(builder, type_stage, "jthrow_m")
    define_interface(builder, type_stage, "jpanic_m")
    define_object(
        builder,
        type_stage,
        "jinst",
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
        "jlabel",
        "js block label",
        builder.record(builder.entry("key", builder.types_jump_key()), builder.entry("name", string_type(builder))),
    )
    define_object(
        builder, type_stage, "jcode", "js code", builder.record(builder.entry("insts", _instructions_type(builder)))
    )
    type_stage.append(
        builder.implement_interface(builder.use("jcode"), builder.module_builder.builtin("eval", "code_dyn"))
    )
    method(
        builder,
        type_stage,
        "jcode",
        "insts",
        builder.tuple(),
        _instructions_type(builder),
        inner_field(builder, "insts"),
    )
    define_object(
        builder,
        type_stage,
        "jval",
        "js value",
        builder.record(
            builder.entry("ty", eval_type(builder)),
            builder.entry("expr", string_type(builder)),
            builder.entry("temp", bool_type(builder)),
            builder.entry("place", bool_type(builder)),
        ),
    )
    type_stage.append(
        builder.implement_interface(
            builder.use("jval"),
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
    tm.define_record(
        builder,
        type_stage,
        "jtext",
        "js module text",
        [("lines", builder.list_type(string_type(builder))), ("locs", builder.list_type(_loc_option_type(builder)))],
    )
    # (statements: a call is a value-free line, usable as a conditional's body)
    type_stage.append(
        builder.method_implementation(
            builder.use("jtext"),
            "add",
            builder.record(
                builder.entry("text", string_type(builder)), builder.entry("loc", _loc_option_type(builder))
            ),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    push(builder, inner_field(builder, "lines"), argument(builder, "text")),
                    push(builder, inner_field(builder, "locs"), argument(builder, "loc")),
                )
            ),
        )
    )
    type_stage.append(
        builder.method_implementation(
            builder.use("jtext"),
            "add_all",
            object_type(builder, "jtext"),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    builder.foreach(
                        builder.call_method(builder.use("arg"), "lines", builder.tuple()),
                        "l0",
                        push(builder, inner_field(builder, "lines"), builder.use("l0")),
                    ),
                    builder.foreach(
                        builder.call_method(builder.use("arg"), "locs", builder.tuple()),
                        "l1",
                        push(builder, inner_field(builder, "locs"), builder.use("l1")),
                    ),
                )
            ),
        )
    )
    # A compiled function (a unit): its text (lines and locations), with `needs` (a `jneeds`, as an `eval.value`)
    # from the builder it was compiled in.
    tm.define_record(
        builder,
        type_stage,
        "jfunc",
        "js function",
        [
            ("sym", string_type(builder)),
            ("name", string_type(builder)),
            ("text", object_type(builder, "jtext")),
            ("needs", builder.module_builder.eval_value()),
        ],
    )
    # What a unit needs, shared with its builder's lists: the builder's units, its module statements (declared
    # variables) and the dependency cells it uses. Plain data: a dependency exports it with its unit.
    define_object(
        builder,
        type_stage,
        "jneeds",
        "js needs",
        builder.record(
            builder.entry("id", tm.unique_type(builder)),
            builder.entry("funcs", builder.list_type(object_type(builder, "jfunc"))),
            builder.entry("stmts", object_type(builder, "jtext")),
            builder.entry("uses", builder.list_type(object_type(builder, "jdepuse"))),
        ),
    )
    for field, field_type in [
        ("id", tm.unique_type(builder)),
        ("funcs", builder.list_type(object_type(builder, "jfunc"))),
        ("stmts", object_type(builder, "jtext")),
        ("uses", builder.list_type(object_type(builder, "jdepuse"))),
    ]:
        accessor(builder, type_stage, "jneeds", field, field_type)
    # `jneeds.gather`: the needs closure (tm.needs_gather); a dependency used but never implemented fails it.
    tm.needs_gather(builder, type_stage, "jneeds", "jfunc", "js")
    # A `jmod` is a function builder (what a function body compiles into: its counters, labels, and the items it
    # needs) and, for the one made by `js()`, the assembler of the application: `render` collects the units reachable
    # from its `funcs` through their needs and renders them with the module's statements and exports.
    define_object(
        builder,
        type_stage,
        "jmod",
        "js module",
        builder.record(
            builder.entry("id", tm.unique_type(builder)),
            builder.entry("n", int_type(builder)),
            builder.entry("xx", builder.call(builder.module_builder.types_option(), builder.types_expr_context())),
            builder.entry("funcs", builder.list_type(object_type(builder, "jfunc"))),
            builder.entry("stmts", object_type(builder, "jtext")),
            builder.entry("exports", builder.list_type(string_type(builder))),
            builder.entry("frames", builder.field(builder.use("srcmap"), "table_t")),
            builder.entry("labels", builder.list_type(object_type(builder, "jlabel"))),
            builder.entry("uses", builder.list_type(object_type(builder, "jdepuse"))),
        ),
    )
    # `id`: the function compile this context stands for (its builder's identity).
    define_object(
        builder, type_stage, "jtarget", "js target", builder.record(builder.entry("mod", _js_module_type(builder)))
    )
    define_object(
        builder,
        type_stage,
        "jbinding",
        "js binding",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("ty", eval_type(builder))),
    )
    # the same variable as a parameter slot of another type (values.atz's `retag_slot`: a borrow parameter's slot
    # viewed as its reference type's)
    type_stage.append(
        builder.implement_interface(
            builder.use("jbinding"),
            builder.field(builder.use("values"), "retag_slot"),
            builder.entry(
                "retag_slot",
                construct(
                    builder,
                    "jbinding",
                    builder.entry("name", inner_field(builder, "name")),
                    builder.entry("ty", builder.use("arg")),
                ),
            ),
        )
    )
    for object_name, description in [
        ("jt_number", "js number type"),
        ("jt_bigint", "js bigint type"),
        ("jt_bool", "js bool type"),
        ("jt_string", "js string type"),
        ("jt_null", "js null type"),
        ("jt_undefined", "js undefined type"),
        ("jt_void", "js void type"),
        ("jt_any", "js any type"),
    ]:
        define_object(builder, type_stage, object_name, description, builder.tuple())
    for object_name, description in [
        ("jt_fn", "js function type"),
        ("jt_ctor", "js constructor type"),
    ]:
        define_object(
            builder,
            type_stage,
            object_name,
            description,
            builder.record(
                builder.entry("params", builder.list_type(eval_type(builder))),
                builder.entry("ret", eval_type(builder)),
                builder.entry("throws", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            ),
        )
    define_object(
        builder,
        type_stage,
        "jglobal",
        "js global",
        builder.record(builder.entry("name", string_type(builder)), builder.entry("ty", eval_type(builder))),
    )
    define_object(
        builder, type_stage, "jt_array", "js array type", builder.record(builder.entry("elem", eval_type(builder)))
    )
    define_object(
        builder,
        type_stage,
        "jt_cursor",
        "js array cursor type",
        builder.record(builder.entry("elem", eval_type(builder))),
    )
    define_object(
        builder,
        type_stage,
        "jt_rec",
        "js record type",
        builder.record(
            builder.entry("id", tm.unique_type(builder)),
            builder.entry("named", builder.call(builder.module_builder.types_option(), string_type(builder))),
            builder.entry("impl", bool_type(builder)),
            builder.entry("keys", builder.list_type(builder.module_builder.types_constkey())),
            builder.entry("elems", builder.list_type(eval_type(builder))),
        ),
    )
    define_object(
        builder,
        type_stage,
        "jt_method",
        "js method type",
        builder.record(
            builder.entry("form", object_type(builder, "jmform_u")), builder.entry("sig", eval_type(builder))
        ),
    )
    define_object(
        builder,
        type_stage,
        "jt_obj",
        "js object type",
        builder.record(
            builder.entry("id", tm.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("fields", _members_type(builder)),
            builder.entry("methods", _members_type(builder)),
            builder.entry("index", _members_type(builder)),
            builder.entry("artifact_id", _artifact_id_option_type(builder)),
        ),
    )
    define_object(builder, type_stage, "jobj_exporter", "js object type exporter", builder.tuple())
    define_object(
        builder,
        type_stage,
        "jt_union",
        "js union type",
        builder.record(builder.entry("variants", _variants_type(builder))),
    )
    define_object(
        builder,
        type_stage,
        "jt_tagged",
        "js tagged union type",
        builder.record(
            builder.entry("id", tm.unique_type(builder)),
            builder.entry("named", builder.call(builder.module_builder.types_option(), string_type(builder))),
            builder.entry("impl", bool_type(builder)),
            builder.entry("variants", _variants_type(builder)),
        ),
    )
    define_object(
        builder,
        type_stage,
        "jt_variant",
        "js variant constructor",
        builder.record(
            builder.entry("ty", eval_type(builder)),
            builder.entry("key", builder.module_builder.types_constkey()),
            builder.entry("index", int_type(builder)),
            builder.entry("payload", eval_type(builder)),
        ),
    )
    define_object(
        builder,
        type_stage,
        "jt_mref",
        "js method reference",
        builder.record(
            builder.entry("object", eval_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("sig", eval_type(builder)),
        ),
    )
    define_object(
        builder,
        type_stage,
        "jt_impl",
        "js implementation type",
        builder.record(
            builder.entry("id", tm.unique_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("object", eval_type(builder)),
            builder.entry("inner", eval_type(builder)),
            builder.entry("methods", _members_type(builder)),
        ),
    )
    define_object(
        builder,
        type_stage,
        "jt_inew",
        "js implementation constructor",
        builder.record(builder.entry("ty", eval_type(builder))),
    )
    define_object(builder, type_stage, "jthrow", "js throw", builder.tuple())
    define_object(builder, type_stage, "jpanic", "js panic", builder.tuple())
    tm.define_empty_binding(builder, type_stage, "jebinding", "js empty value binding")

    _function_definition(builder, type_stage, "h_insts", code_type(builder), _instructions_type(builder))
    _function_definition(builder, type_stage, "h_code", _instructions_type(builder), code_type(builder))
    _function_definition(builder, type_stage, "h_resolve", _instructions_type(builder), _instructions_type(builder))
    type_stage.append(builder.let("h_append_b", builder.define_function(builder.use("d"), "js.h_append")))
    type_stage.append(builder.let("h_append", builder.field(builder.use("h_append_b"), "func")))
    builder.function_signatures["h_append"] = [
        builder.record(builder.entry("out", _instructions_type(builder)), builder.entry("code", code_type(builder))),
        builder.option_type_none(),
        builder.option_type_none(),
    ]
    _function_definition(
        builder,
        type_stage,
        "h_is_js",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        builder.module_builder.types_bool(),
    )
    _function_definition(
        builder,
        type_stage,
        "h_const_str",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("cv", code_value_type(builder))),
        string_type(builder),
    )
    _function_definition(builder, type_stage, "h_str_lit", string_type(builder), string_type(builder))

    function_implementation(
        builder,
        type_stage,
        "h_insts",
        body(
            builder,
            builder.return_(
                builder.match_of(
                    builder.use("arg"),
                    "c",
                    None,
                    builder.entry("none", _instructions_new(builder)),
                    builder.entry(
                        "target",
                        builder.match_eresult(
                            builder.call_method(builder.use("c"), "cast", lowered_object_type(builder, "jcode")),
                            "r",
                            builder.call_method(builder.use("r"), "insts", builder.tuple()),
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
        "h_code",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct_with(builder, "jcode", builder.record(builder.entry("insts", builder.use("arg")))),
                    code_type(builder),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        type_stage,
        "h_append",
        body(
            builder,
            builder.foreach(
                host_call(builder, "h_insts", argument(builder, "code")),
                "i",
                push(builder, argument(builder, "out"), builder.use("i")),
            ),
        ),
    )
    # A region's statements laid out: each landing wraps everything before it in the region in its labeled block. The
    # block's returns all come after the region's start, so a block opening there encloses them; blocks landing later
    # enclose the earlier ones.
    function_implementation(
        builder,
        type_stage,
        "h_resolve",
        body(
            builder,
            _cell(builder, "out", _instructions_new(builder)),
            builder.foreach(
                builder.use("arg"),
                "i0",
                builder.match_of(
                    builder.call_method(builder.use("i0"), "label", builder.tuple()),
                    "l",
                    None,
                    builder.entry(
                        "some",
                        builder.sequence(
                            builder.let("w", _instructions_new(builder)),
                            push(
                                builder,
                                builder.use("w"),
                                _instruction(
                                    builder,
                                    builder.concatenate(builder.use("l"), builder.string(": {")),
                                    builder.call_method(builder.use("i0"), "loc", builder.tuple()),
                                ),
                            ),
                            builder.foreach(
                                _cell_value(builder, "out"),
                                "o",
                                push(
                                    builder,
                                    builder.use("w"),
                                    _instruction(
                                        builder,
                                        builder.concatenate(
                                            builder.string("  "),
                                            builder.call_method(builder.use("o"), "text", builder.tuple()),
                                        ),
                                        builder.call_method(builder.use("o"), "loc", builder.tuple()),
                                    ),
                                ),
                            ),
                            push(
                                builder,
                                builder.use("w"),
                                _instruction(
                                    builder,
                                    builder.call_method(builder.use("i0"), "text", builder.tuple()),
                                    builder.call_method(builder.use("i0"), "loc", builder.tuple()),
                                ),
                            ),
                            builder.module_builder.set(_cell_value(builder, "out"), builder.use("w")),
                        ),
                    ),
                    builder.entry("none", push(builder, _cell_value(builder, "out"), builder.use("i0"))),
                ),
            ),
            builder.return_(_cell_value(builder, "out")),
        ),
    )
    function_implementation(
        builder,
        type_stage,
        "h_is_js",
        body(
            builder,
            builder.return_(
                builder.if_else(
                    code_value_has_value(builder, argument(builder, "cv")),
                    has_aspect(
                        builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")), "jtype_m"
                    ),
                    builder.boolean(False),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        type_stage,
        "h_const_str",
        body(
            builder,
            builder.let(
                "sk",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, argument(builder, "cv")),
                    builder.module_builder.eval_aspect_string_const(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("sk"), "is_some")),
                builder.module_builder.panic(builder.string("js: expected a constant string")),
            ),
            builder.return_(
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_string_const(),
                    "get",
                    builder.field(builder.use("sk"), "value"),
                    code_value_value(builder, argument(builder, "cv")),
                )
            ),
        ),
    )
    function_implementation(
        builder,
        type_stage,
        "h_str_lit",
        body(
            builder,
            builder.let("table", escape_table),
            builder.let("out", builder.list_new(builder.module_builder.types_byte())),
            _push_utf8(builder, builder.use("out"), builder.string('"')),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), builder.use("arg")),
                "b",
                builder.sequence(
                    builder.let(
                        "esc",
                        builder.call_method(
                            builder.use("table"),
                            "get",
                            to_string(builder, builder.module_builder.as_(builder.use("b"), int_type(builder))),
                        ),
                    ),
                    builder.if_else(
                        builder.equal(builder.use("esc"), builder.string("")),
                        push(builder, builder.use("out"), builder.use("b")),
                        _push_utf8(builder, builder.use("out"), builder.use("esc")),
                    ),
                ),
            ),
            _push_utf8(builder, builder.use("out"), builder.string('"')),
            builder.return_(
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("out")),
                    "__s",
                    None,
                    builder.entry("some", builder.use("__s")),
                    builder.entry(
                        "none", builder.module_builder.panic(builder.string("js: string literal is not valid UTF-8"))
                    ),
                )
            ),
        ),
    )

    accessor(builder, type_stage, "jinst", "text", string_type(builder))
    accessor(builder, type_stage, "jinst", "loc", loc_type(builder))
    accessor(
        builder, type_stage, "jinst", "label", builder.call(builder.module_builder.types_option(), string_type(builder))
    )
    accessor(builder, type_stage, "jlabel", "key", builder.types_jump_key())
    accessor(builder, type_stage, "jlabel", "name", string_type(builder))
    accessor(builder, type_stage, "jval", "expr", string_type(builder))
    accessor(builder, type_stage, "jval", "ty", eval_type(builder))
    accessor(builder, type_stage, "jval", "temp", bool_type(builder))
    accessor(builder, type_stage, "jval", "place", bool_type(builder))
    type_stage.append(
        builder.implement_interface(
            builder.use("jval"),
            builder.module_builder.eval_value(),
            builder.entry("type", inner_field(builder, "ty")),
            builder.entry("artifact_exporter", tm.artifact_exporter_implementation(builder, "jval")),
        )
    )
    accessor(builder, type_stage, "jtarget", "mod", _js_module_type(builder))
    accessor(builder, type_stage, "jmod", "id", tm.unique_type(builder))
    accessor(builder, type_stage, "jmod", "funcs", builder.list_type(object_type(builder, "jfunc")))
    accessor(builder, type_stage, "jmod", "stmts", object_type(builder, "jtext"))
    accessor(builder, type_stage, "jmod", "uses", builder.list_type(object_type(builder, "jdepuse")))
    tm.builder_child(builder, type_stage, "jmod", lambda identity: _module_new_statements(builder, identity))
    # `needs()`: this builder's items as a unit's needs (the same lists).
    method(
        builder,
        type_stage,
        "jmod",
        "needs",
        builder.tuple(),
        object_type(builder, "jneeds"),
        construct(
            builder,
            "jneeds",
            builder.entry("id", inner_field(builder, "id")),
            builder.entry("funcs", inner_field(builder, "funcs")),
            builder.entry("stmts", inner_field(builder, "stmts")),
            builder.entry("uses", inner_field(builder, "uses")),
        ),
    )
    tm.use_cell_method(builder, type_stage, "jmod", "jcell", "jdepuse")
    accessor(builder, type_stage, "jbinding", "name", string_type(builder))
    type_stage.append(builder.implement_interface(builder.use("jbinding"), builder.module_builder.eval_binding_slot()))
    for marked_object in ["jinst", "jlabel", "jmod"]:
        marker_type(
            builder,
            type_stage,
            marked_object,
            marked_object,
            marked_object + "_m",
            builder.aspect_dispatch(lower_use(builder, marked_object + "_m_id")),
        )
        type_stage.append(
            builder.implement_interface(builder.use(marked_object), object_type(builder, marked_object + "_m"))
        )
    type_stage.append(
        builder.implement_interface(
            builder.use("jbinding"),
            builder.module_builder.eval_binding(),
            builder.entry(
                "use",
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        argument(builder, "code"),
                        _js_value(builder, inner_field(builder, "ty"), inner_field(builder, "name"), place=True),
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
        "jmod",
        "xx",
        builder.tuple(),
        builder.types_expr_context(),
        inner_field(builder, "xx", "value"),
    )
    type_stage.append(
        builder.method_implementation(
            builder.use("jmod"),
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
        "jmod",
        "fresh",
        builder.tuple(),
        string_type(builder),
        builder.sequence(
            builder.let("n", inner_field(builder, "n")),
            builder.increment(inner_field(builder, "n")),
            builder.return_(builder.concatenate(builder.string("$"), to_string(builder, builder.use("n")))),
        ),
    )
    # The label of a block's jump key: minted on the first exit or landing that names it.
    method(
        builder,
        type_stage,
        "jmod",
        "label_of",
        builder.types_jump_key(),
        string_type(builder),
        body(
            builder,
            builder.foreach(
                inner_field(builder, "labels"),
                "l",
                builder.if_only(
                    builder.equal(builder.call_method(builder.use("l"), "key", builder.tuple()), builder.use("arg")),
                    return_method(builder, builder.call_method(builder.use("l"), "name", builder.tuple())),
                ),
            ),
            builder.let("n", inner_field(builder, "n")),
            builder.increment(inner_field(builder, "n")),
            builder.let("name", builder.concatenate(builder.string("$L"), to_string(builder, builder.use("n")))),
            push(
                builder,
                inner_field(builder, "labels"),
                construct(
                    builder,
                    "jlabel",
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
        "jmod",
        "label_fresh",
        builder.tuple(),
        string_type(builder),
        builder.sequence(
            builder.let("n", inner_field(builder, "n")),
            builder.increment(inner_field(builder, "n")),
            builder.return_(builder.concatenate(builder.string("$L"), to_string(builder, builder.use("n")))),
        ),
    )
    # A name unique in this builder and across every compile, from a hint: `<hint>$<this builder's identity>$<n>`
    # (the hint only makes the output readable); the module's whole text runs in a function scope, so no name
    # reaches the page.
    method(
        builder,
        type_stage,
        "jmod",
        "mint",
        string_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let("n", inner_field(builder, "n")),
            builder.increment(inner_field(builder, "n")),
            builder.return_(
                builder.concatenate(
                    _symbol_of(builder, builder.use("arg"), inner_field(builder, "id")),
                    builder.string("$"),
                    to_string(builder, builder.use("n")),
                )
            ),
        ),
    )
    # `context({params, exc, loc})`: the expression context a function body is compiled in: a scope binding each
    # parameter through its type's `initial_bind` over the parameter's variable (a `jbinding` slot: a borrow
    # parameter is the memory library's tracked binding, a js type's its variable), this module as the target, the
    # function's exception type. Every parameter is bound before any failure leaves: the errors of all of them.
    method(
        builder,
        type_stage,
        "jmod",
        "context",
        builder.record(
            builder.entry("params", _parameters_type(builder)),
            builder.entry("exc", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            builder.entry("loc", loc_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), builder.types_expr_context()),
        body(
            builder,
            builder.let("vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
            builder.let(
                "tgt",
                builder.module_builder.as_(
                    construct(builder, "jtarget", builder.entry("mod", outer(builder))),
                    builder.module_builder.eval_target(),
                ),
            ),
            builder.let(
                "pctx",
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
                        builder.entry("target", builder.use("tgt")),
                        builder.entry("vx", builder.use("vx")),
                        builder.entry("exception_type", argument(builder, "exc")),
                    ),
                ),
            ),
            builder.let(
                "entries",
                builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.eval_binding()),
            ),
            tm.gather_let(builder, "__pac"),
            builder.foreach(
                argument(builder, "params"),
                "pn",
                builder.module_builder.labeled(
                    "__pab",
                    builder.sequence(
                        builder.let(
                            "pib",
                            aspect_lookup(
                                builder,
                                builder.use("pctx"),
                                builder.field(builder.use("pn"), "ty"),
                                builder.module_builder.eval_aspect_initial_bind(),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(builder.field(builder.use("pib"), "is_some")),
                            tm.fail_collect(builder, "__pac", builder.module_builder.return_label("__pab"))(
                                builder.concatenate(
                                    builder.string("js: "),
                                    type_description(builder, builder.field(builder.use("pn"), "ty")),
                                    builder.string(" cannot be a parameter"),
                                )
                            ),
                        ),
                        builder.call_method(
                            builder.use("entries"),
                            "put",
                            builder.tuple(
                                builder.field(builder.use("pn"), "name"),
                                tm.unwrap_or(
                                    builder,
                                    interface_call(
                                        builder,
                                        builder.module_builder.eval_aspect_initial_bind(),
                                        "initial_bind",
                                        builder.field(builder.use("pib"), "value"),
                                        builder.record(
                                            builder.entry("xx", builder.use("pctx")),
                                            builder.entry("loc", argument(builder, "loc")),
                                            builder.entry(
                                                "slot",
                                                construct(
                                                    builder,
                                                    "jbinding",
                                                    builder.entry("name", builder.field(builder.use("pn"), "name")),
                                                    builder.entry("ty", builder.field(builder.use("pn"), "ty")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    tm.fail_collect(builder, "__pac", builder.module_builder.return_label("__pab")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            tm.fail_gathered(
                builder, "__pac", tm.fail_eresult(builder, builder.types_expr_context(), argument(builder, "loc"))
            ),
            builder.let(
                "sc",
                builder.call(
                    builder.eval_builtin("scope_nested"),
                    builder.record(
                        builder.entry("xx", builder.use("pctx")), builder.entry("entries", builder.use("entries"))
                    ),
                ),
            ),
            builder.return_(
                builder.eresult_ok(
                    builder.types_expr_context(),
                    builder.call(
                        builder.eval_builtin("expr_context"),
                        builder.record(
                            builder.entry("scope", builder.use("sc")),
                            builder.entry("target", builder.use("tgt")),
                            builder.entry("vx", builder.use("vx")),
                            builder.entry("exception_type", argument(builder, "exc")),
                        ),
                    ),
                )
            ),
        ),
    )
    method(
        builder,
        type_stage,
        "jmod",
        "lower",
        builder.record(
            builder.entry("params", _parameters_type(builder)),
            builder.entry("exc", builder.call(builder.module_builder.types_option(), eval_type(builder))),
            builder.entry("body", builder.module_builder.types_expr()),
        ),
        eresult_code_value_type(builder),
        body(
            builder,
            builder.let(
                "ctx",
                unwrap_method(
                    builder,
                    builder.call_method(
                        outer(builder),
                        "context",
                        builder.record(
                            builder.entry("params", argument(builder, "params")),
                            builder.entry("exc", argument(builder, "exc")),
                            builder.entry(
                                "loc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))
                            ),
                        ),
                    ),
                    code_value_type(builder),
                ),
            ),
            builder.let(
                "r",
                unwrap_code_value_method(
                    builder,
                    builder.call(
                        builder.module_builder.eval_const_eval_function(),
                        builder.record(
                            builder.entry("xx", builder.use("ctx")), builder.entry("staged", argument(builder, "body"))
                        ),
                    ),
                ),
            ),
            tm.function_result_check(
                builder,
                builder.use("ctx"),
                builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body")),
                builder.use("r"),
                lambda errors: return_method(builder, builder.eresult_errors(code_value_type(builder), errors)),
            ),
            builder.return_(ok_code_value(builder, builder.use("r"))),
        ),
    )
    # `func({name, params, ty, body})`: a function minted from `name`, compiled from its staged body (`func_at`) in a
    # builder of its own (its needs are the unit's), its unit taken into this builder's.
    method(
        builder,
        type_stage,
        "jmod",
        "func",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("params", builder.list_type(string_type(builder))),
            builder.entry("ty", eval_type(builder)),
            builder.entry("body", builder.module_builder.types_expr()),
        ),
        eresult_string_type(builder),
        body(
            builder,
            builder.let("c", builder.call_method(outer(builder), "child", tm.fresh_unique(builder))),
            builder.let(
                "r",
                builder.call_method(
                    builder.use("c"),
                    "func_at",
                    builder.record(
                        builder.entry("sym", builder.call_method(outer(builder), "mint", argument(builder, "name"))),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("params", argument(builder, "params")),
                        builder.entry("ty", argument(builder, "ty")),
                        builder.entry("body", argument(builder, "body")),
                    ),
                ),
            ),
            builder.foreach(
                builder.call_method(builder.use("c"), "funcs", builder.tuple()),
                "u0",
                push(builder, inner_field(builder, "funcs"), builder.use("u0")),
            ),
            builder.return_(builder.use("r")),
        ),
    )
    # `func_at({sym, name, params, ty, body})`: the function `sym` (minted from `name`) compiled from its staged body.
    method(
        builder,
        type_stage,
        "jmod",
        "func_at",
        builder.record(
            builder.entry("sym", string_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("params", builder.list_type(string_type(builder))),
            builder.entry("ty", eval_type(builder)),
            builder.entry("body", builder.module_builder.types_expr()),
        ),
        eresult_string_type(builder),
        body(
            builder,
            builder.let("floc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
            builder.let("mxx", inner_field(builder, "xx", "value")),
            builder.let(
                "ps",
                builder.call_method(
                    outer(builder),
                    "typed_params",
                    builder.record(
                        builder.entry("params", argument(builder, "params")),
                        builder.entry("ty", argument(builder, "ty")),
                    ),
                ),
            ),
            builder.let(
                "r",
                unwrap_method(
                    builder,
                    builder.call_method(
                        outer(builder),
                        "lower",
                        builder.record(
                            builder.entry("params", builder.use("ps")),
                            builder.entry(
                                "exc",
                                aspect_call(builder, builder.use("mxx"), argument(builder, "ty"), "jfn_m", "throws"),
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
                    "func_of",
                    builder.record(
                        builder.entry("sym", argument(builder, "sym")),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("params", argument(builder, "params")),
                        builder.entry("ty", argument(builder, "ty")),
                        builder.entry("loc", builder.use("floc")),
                        builder.entry("r", builder.use("r")),
                    ),
                )
            ),
        ),
    )
    # `typed_params({params, ty})`: the parameter names paired with the function type's parameter types.
    method(
        builder,
        type_stage,
        "jmod",
        "typed_params",
        builder.record(
            builder.entry("params", builder.list_type(string_type(builder))), builder.entry("ty", eval_type(builder))
        ),
        _parameters_type(builder),
        builder.sequence(
            builder.let("mxx", inner_field(builder, "xx", "value")),
            builder.let("ptys", aspect_call(builder, builder.use("mxx"), argument(builder, "ty"), "jfn_m", "params")),
            builder.let("ps", builder.list_new(_parameter_type(builder))),
            builder.let("pi", builder.record(builder.entry("v", builder.int_of(0)))),
            builder.foreach(
                argument(builder, "params"),
                "pn",
                builder.sequence(
                    push(
                        builder,
                        builder.use("ps"),
                        builder.record(
                            builder.entry("name", builder.use("pn")),
                            builder.entry(
                                "ty",
                                builder.call_method(builder.use("ptys"), "get", builder.field(builder.use("pi"), "v")),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("pi"), "v")),
                ),
            ),
            builder.return_(builder.use("ps")),
        ),
    )
    # `func_gen({name, params, ty, loc, gen})`: a function whose body the callable `gen` makes from its parameters:
    # `gen` is called (its function aspect, in the function's context) with the parameters as one tuple code value
    # (each the value a reference to the parameter yields in that context: its binding's use) and yields the body's
    # code value, which the function returns as `func` returns a body's.
    method(
        builder,
        type_stage,
        "jmod",
        "func_gen",
        builder.record(
            builder.entry("name", string_type(builder)),
            builder.entry("params", builder.list_type(string_type(builder))),
            builder.entry("ty", eval_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("gen", builder.module_builder.eval_value()),
        ),
        eresult_string_type(builder),
        body(
            builder,
            builder.let("c", builder.call_method(outer(builder), "child", tm.fresh_unique(builder))),
            builder.let("mxx", inner_field(builder, "xx", "value")),
            builder.let(
                "ps",
                builder.call_method(
                    builder.use("c"),
                    "typed_params",
                    builder.record(
                        builder.entry("params", argument(builder, "params")),
                        builder.entry("ty", argument(builder, "ty")),
                    ),
                ),
            ),
            builder.let(
                "ctx",
                unwrap_method(
                    builder,
                    builder.call_method(
                        builder.use("c"),
                        "context",
                        builder.record(
                            builder.entry("params", builder.use("ps")),
                            builder.entry(
                                "exc",
                                aspect_call(builder, builder.use("mxx"), argument(builder, "ty"), "jfn_m", "throws"),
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
            builder.let("pparts", tm.parts_new(builder)),
            count_let(builder, "ppi"),
            builder.foreach(
                builder.use("ps"),
                "pn",
                builder.sequence(
                    builder.call_method(
                        builder.use("pparts"),
                        "put",
                        builder.tuple(
                            tm.index_key(builder, builder.field(builder.use("ppi"), "v")),
                            const_eval_in(
                                builder,
                                builder.use("ctx"),
                                argument(builder, "loc"),
                                builder.stage(
                                    builder.module_builder.scope_use_key(
                                        builder.lower(builder.field(builder.use("pn"), "name"))
                                    )
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("ppi"), "v")),
                ),
            ),
            builder.let(
                "ptuple",
                interface_call(
                    builder,
                    builder.module_builder.eval_target(),
                    "record",
                    builder.module_builder.as_(
                        construct(builder, "jtarget", builder.entry("mod", builder.use("c"))),
                        builder.module_builder.eval_target(),
                    ),
                    builder.record(
                        builder.entry("xx", builder.use("ctx")),
                        builder.entry("loc", argument(builder, "loc")),
                        builder.entry("code", code_none(builder, argument(builder, "loc"))),
                        builder.entry("fields", builder.use("pparts")),
                    ),
                ),
            ),
            builder.let(
                "r",
                unwrap_method(
                    builder,
                    interface_call(
                        builder,
                        aspect_interface(builder, "function"),
                        "call",
                        aspect_of_type(
                            builder,
                            builder.use("ctx"),
                            tm.value_type(builder, argument(builder, "gen")),
                            aspect_interface(builder, "function"),
                        ),
                        builder.record(
                            builder.entry("xx", builder.use("ctx")),
                            builder.entry("loc", argument(builder, "loc")),
                            builder.entry(
                                "function",
                                code_value_of(
                                    builder, code_none(builder, argument(builder, "loc")), argument(builder, "gen")
                                ),
                            ),
                            builder.entry("argument", builder.use("ptuple")),
                        ),
                    ),
                    string_type(builder),
                ),
            ),
            tm.function_result_check(
                builder,
                builder.use("ctx"),
                argument(builder, "loc"),
                builder.use("r"),
                lambda errors: return_method(builder, builder.eresult_errors(string_type(builder), errors)),
            ),
            builder.let(
                "__fr",
                builder.call_method(
                    builder.use("c"),
                    "func_of",
                    builder.record(
                        builder.entry("sym", builder.call_method(outer(builder), "mint", argument(builder, "name"))),
                        builder.entry("name", argument(builder, "name")),
                        builder.entry("params", argument(builder, "params")),
                        builder.entry("ty", argument(builder, "ty")),
                        builder.entry("loc", argument(builder, "loc")),
                        builder.entry("r", builder.use("r")),
                    ),
                ),
            ),
            builder.foreach(
                builder.call_method(builder.use("c"), "funcs", builder.tuple()),
                "u0",
                push(builder, inner_field(builder, "funcs"), builder.use("u0")),
            ),
            builder.return_(builder.use("__fr")),
        ),
    )
    # `func_of({sym, name, params, ty, loc, r})`: the function `sym` (minted from `name`) over `params` from its
    # body's code value `r`: a result converted to the return type carries the body's code; otherwise the body's code
    # is all.
    method(
        builder,
        type_stage,
        "jmod",
        "func_of",
        builder.record(
            builder.entry("sym", string_type(builder)),
            builder.entry("name", string_type(builder)),
            builder.entry("params", builder.list_type(string_type(builder))),
            builder.entry("ty", eval_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("r", code_value_type(builder)),
        ),
        eresult_string_type(builder),
        body(
            builder,
            builder.let("fname", argument(builder, "sym")),
            builder.let("floc", argument(builder, "loc")),
            builder.let("mxx", inner_field(builder, "xx", "value")),
            builder.let("ret", aspect_call(builder, builder.use("mxx"), argument(builder, "ty"), "jfn_m", "ret")),
            builder.let("r", argument(builder, "r")),
            builder.let("out", _instructions_new(builder)),
            builder.let(
                "returns",
                and_bool(
                    builder,
                    builder.not_(code_value_ended(builder, builder.use("r"))),
                    builder.not_(has_aspect(builder, builder.use("mxx"), builder.use("ret"), "jvoid_m")),
                ),
            ),
            builder.if_only(
                builder.not_(builder.use("returns")),
                _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("r"))),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    builder.not_(code_value_ended(builder, builder.use("r"))),
                    has_aspect(builder, builder.use("mxx"), builder.use("ret"), "jvoid_m"),
                ),
                builder.if_only(
                    code_value_has_value(builder, builder.use("r")),
                    return_method(
                        builder,
                        builder.eresult_error(
                            string_type(builder),
                            builder.use("floc"),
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
                    builder, builder.use("returns"), builder.not_(code_value_has_value(builder, builder.use("r")))
                ),
                return_method(
                    builder,
                    builder.eresult_error(
                        string_type(builder),
                        builder.use("floc"),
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
                    cast_value(builder, builder.use("mxx"), builder.use("floc"), builder.use("ret"), builder.use("r")),
                    "__r",
                    builder.sequence(
                        _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("__r"))),
                        push(
                            builder,
                            builder.use("out"),
                            _instruction(
                                builder,
                                builder.concatenate(
                                    builder.string("return "),
                                    _js_value_expr(builder, builder.use("__r")),
                                    builder.string(";"),
                                ),
                                builder.use("floc"),
                            ),
                        ),
                    ),
                    return_method(builder, builder.eresult_errors(string_type(builder), builder.use("__r"))),
                ),
            ),
            builder.let("ff", builder.option_some(loc_type(builder), builder.use("floc"))),
            builder.let("ls", _text_new(builder)),
            _add(
                builder,
                builder.use("ls"),
                builder.concatenate(
                    builder.string("function "),
                    builder.use("fname"),
                    builder.string("("),
                    builder.join(argument(builder, "params"), ", "),
                    builder.string(") {"),
                ),
                builder.use("ff"),
            ),
            _lines(builder, builder.use("out"), builder.use("ls"), "  "),
            _add(builder, builder.use("ls"), builder.string("}"), builder.use("ff")),
            push(
                builder,
                inner_field(builder, "funcs"),
                construct(
                    builder,
                    "jfunc",
                    builder.entry("sym", builder.use("fname")),
                    builder.entry("name", argument(builder, "name")),
                    builder.entry("text", builder.use("ls")),
                    builder.entry(
                        "needs",
                        tm.object_value(
                            builder, "jneeds", builder.call_method(outer(builder), "needs", builder.tuple())
                        ),
                    ),
                ),
            ),
            builder.return_(builder.eresult_ok(string_type(builder), builder.use("fname"))),
        ),
    )
    # `export({name, as})`: the module's value `name` (a minted function name, or a declared variable) is exported
    # as `as`; a module with exports renders as an ES module.
    type_stage.append(
        builder.method_implementation(
            builder.use("jmod"),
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
        "jmod",
        "variable",
        string_type(builder),
        string_type(builder),
        builder.sequence(
            builder.let("vname", builder.call_method(outer(builder), "mint", builder.use("arg"))),
            _add_plain(
                builder,
                inner_field(builder, "stmts"),
                builder.concatenate(builder.string("let "), builder.use("vname"), builder.string(";")),
            ),
            builder.return_(builder.use("vname")),
        ),
    )
    type_stage.append(
        builder.method_implementation(
            builder.use("jmod"),
            "run",
            builder.module_builder.types_expr(),
            builder.option_type_some(eresult_code_value_type(builder)),
            builder.module_builder.option_none_type(),
            # The body's lowering, its statements appended to the module's; its errors are the result's.
            builder.stage(
                body(
                    builder,
                    builder.let(
                        "r",
                        unwrap_code_value_method(
                            builder,
                            builder.call_method(
                                outer(builder),
                                "lower",
                                builder.record(
                                    builder.entry("params", builder.list_new(_parameter_type(builder))),
                                    builder.entry("exc", builder.option_none(eval_type(builder))),
                                    builder.entry("body", builder.use("arg")),
                                ),
                            ),
                        ),
                    ),
                    builder.let("out", _instructions_new(builder)),
                    _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("r"))),
                    _lines(builder, builder.use("out"), inner_field(builder, "stmts"), ""),
                    builder.return_(ok_code_value(builder, builder.use("r"))),
                )
            ),
        )
    )
    method(
        builder,
        type_stage,
        "jmod",
        "render",
        builder.record(builder.entry("frames", string_type(builder))),
        builder.call(builder.module_builder.types_eresult(), _render_type(builder)),
        body(
            builder,
            # the units reachable from this module's, with the needs they came with (the other builders' module
            # statements come first: a dependency's declared variables precede the module's own); the gather's
            # errors (a dependency never implemented) are the render's
            *tm.render_gather(builder, "jneeds", "jfunc", _render_type(builder)),
            builder.let("all", _text_new(builder)),
            # A module with exports is an ES module (its scope is private already); otherwise the text is wrapped in
            # a function so its names stay out of the page's global scope.
            builder.let(
                "es",
                builder.module_builder.operator_gt(
                    builder.field(inner_field(builder, "exports"), "len"), builder.int_of(0)
                ),
            ),
            _add_plain(builder, builder.use("all"), builder.string('"use strict";')),
            builder.if_only(
                builder.not_(builder.use("es")), _add_plain(builder, builder.use("all"), builder.string("(() => {"))
            ),
            # A panic's error: guarded regions rethrow it, so no catch takes it.
            _add_plain(builder, builder.use("all"), builder.string("class Panic$ extends Error {}")),
            builder.foreach(
                builder.use("units"),
                "u",
                builder.call_method(
                    builder.use("all"), "add_all", builder.call_method(builder.use("u"), "text", builder.tuple())
                ),
            ),
            builder.foreach(
                builder.use("bs"),
                "b0",
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.call_method(builder.use("b0"), "id", builder.tuple()), inner_field(builder, "id")
                        )
                    ),
                    builder.call_method(
                        builder.use("all"), "add_all", builder.call_method(builder.use("b0"), "stmts", builder.tuple())
                    ),
                ),
            ),
            builder.call_method(builder.use("all"), "add_all", inner_field(builder, "stmts")),
            builder.if_only(
                builder.not_(builder.use("es")), _add_plain(builder, builder.use("all"), builder.string("})();"))
            ),
            builder.foreach(
                inner_field(builder, "exports"), "x", _add_plain(builder, builder.use("all"), builder.use("x"))
            ),
            # The source map: srcmap.atz's over each line's frame (its location's, resolved here).
            builder.let(
                "lfs", builder.list_new(builder.call(builder.module_builder.types_option(), int_type(builder)))
            ),
            builder.foreach(
                builder.call_method(builder.use("all"), "locs", builder.tuple()),
                "ln",
                push(
                    builder,
                    builder.use("lfs"),
                    builder.match_of(
                        builder.use("ln"),
                        "l0",
                        None,
                        builder.entry("none", builder.option_none(int_type(builder))),
                        builder.entry(
                            "some",
                            builder.option_some(
                                int_type(builder),
                                builder.call_method(inner_field(builder, "frames"), "index", builder.use("l0")),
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
                                    builder.entry("lines", builder.use("lfs")),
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
            builder.use("jtarget"),
            builder.module_builder.eval_target(),
            *_exception_hooks(builder),
            builder.entry(
                "seq",
                body(
                    builder,
                    builder.let("out", _instructions_new(builder)),
                    builder.let("st", builder.record(builder.entry("any", builder.int_of(0)))),
                    builder.foreach(
                        argument(builder, "entries"),
                        "en",
                        builder.sequence(
                            _append_code(builder, builder.use("out"), builder.use("en")),
                            builder.if_only(
                                is_target_code(builder, builder.use("en")),
                                builder.module_builder.set(builder.field(builder.use("st"), "any"), number(builder, 1)),
                            ),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_type(builder),
                            builder.if_else(
                                builder.equal(builder.field(builder.use("st"), "any"), number(builder, 1)),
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
            # A runtime value leaving a block is carried to its landing (assigned to the landing's variable); a
            # stand-in (a global) as the value it stands for.
            tm.exit_value_hook(
                builder,
                lambda code_value: _is_js(builder, xx(builder), code_value),
                lambda code_value: unwrap_method(
                    builder,
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        aspect_call(
                            builder, xx(builder), code_value_value_type(builder, code_value), "jtype_m", "base"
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
                                "v",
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
                            _append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                            push(
                                builder,
                                builder.use("out"),
                                _instruction(
                                    builder,
                                    builder.concatenate(
                                        builder.string("var "),
                                        _exit_var(builder, argument(builder, "dest")),
                                        builder.string(" = "),
                                        _js_value_expr(builder, builder.use("v")),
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
                                builder.call_method(inner_field(builder, "mod"), "label_of", argument(builder, "dest")),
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
                        "__l",
                        builder.if_only(
                            or_bool(
                                builder,
                                is_target_code(builder, code_value_code(builder, builder.use("__l"))),
                                builder.not_(code_value_has_value(builder, builder.use("__l"))),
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
                        "__g",
                        return_method(
                            builder,
                            error_code_value(builder, loc(builder), "js target: a nested stage may not graft"),
                        ),
                    ),
                    builder.let("__ls", builder.list_new(builder.module_builder.eval_value())),
                    builder.foreach(
                        argument(builder, "lower_values"),
                        "__l",
                        builder.push(builder.use("__ls"), code_value_value(builder, builder.use("__l"))),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            builder.call(
                                builder.eval_builtin("stage_const"),
                                builder.record(
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("tree", argument(builder, "tree")),
                                    builder.entry("lowers", builder.use("__ls")),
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
                        host_call(builder, "h_insts", code_value_code(builder, argument(builder, "body"))),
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
    _callable_type(builder, type_stage, "jt_fn", "js function", "jfn_m", False)
    _callable_type(builder, type_stage, "jt_ctor", "js constructor", "jctor_m", True)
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
    type_stage.append(builder.let("js_b", builder.define_function(builder.use("d"), "js")))
    type_stage.append(
        builder.function_implementation(
            builder.use("js_b"),
            builder.tuple(),
            builder.option_type_some(object_type(builder, "jmod")),
            builder.module_builder.option_none_type(),
            builder.stage(
                builder.sequence(
                    *_module_new_statements(builder, tm.fresh_unique(builder)),
                    builder.return_(builder.use("m")),
                )
            ),
        )
    )
    type_stage.append(builder.finish(builder.use("d")))
    definitions = []
    definitions.append(builder.entry("new", builder.field(builder.use("js_b"), "func")))
    definitions.append(builder.entry("mod_t", object_type(builder, "jmod")))
    for object_name in [
        "jthrow",
        "jpanic",
        "jt_number",
        "jt_bigint",
        "jt_bool",
        "jt_string",
        "jt_null",
        "jt_undefined",
        "jt_void",
        "jt_any",
        "jglobal",
        "jt_fn",
        "jt_ctor",
    ]:
        definitions.append(builder.entry(object_name + "_new", builder.field(builder.use(object_name), "new")))
    for name in DEPENDENCY_FUNCTIONS:
        definitions.append(builder.entry("c_" + name, builder.use("c_" + name)))
    for kind in TYPE_KINDS:
        definitions.append(builder.entry(kind, builder.field(builder.use(kind + "_b"), "func")))
    definitions.append(builder.entry("any_cast", builder.field(builder.use("any_cast_b"), "func")))
    for name in HOST_TYPE_FUNCTIONS:
        definitions.append(builder.entry(name, builder.use(name)))
    type_stage.append(builder.return_(builder.record(*definitions)))

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    host_stage = []
    host_stage.append(builder.let("k", builder.lower(builder.module_builder.sequence(type_stage))))
    exported = []
    for name, object_name in [
        ("number", "jt_number"),
        ("bigint", "jt_bigint"),
        ("bool", "jt_bool"),
        ("string", "jt_string"),
        ("null", "jt_null"),
        ("undefined", "jt_undefined"),
        ("void", "jt_void"),
        ("any", "jt_any"),
    ]:
        exported.append(name)
        host_stage.append(
            builder.let(
                name,
                builder.module_builder.as_(
                    builder.call(builder.field(builder.use("k"), object_name + "_new"), builder.tuple()),
                    eval_type(builder),
                ),
            )
        )
    # `throw`/`panic`: callable types, as their lowering wrappers (function values once lowered into a body).
    for name, object_name in [("throw", "jthrow"), ("panic", "jpanic")]:
        exported.append(name)
        host_stage.append(
            builder.let(
                name,
                tm.lower_wrapper(
                    builder, builder.call(builder.field(builder.use("k"), object_name + "_new"), builder.tuple())
                ),
            )
        )
    exported.extend(DEFINITION_KINDS)
    for kind in TYPE_KINDS:
        host_stage.append(builder.let(kind, builder.field(builder.use("k"), kind)))
    exported.append("any_cast")
    host_stage.append(builder.let("any_cast", builder.field(builder.use("k"), "any_cast")))
    for name in HOST_TYPE_FUNCTIONS:
        exported.append(name)
        host_stage.append(builder.let(name, builder.field(builder.use("k"), name)))
    for name in DEPENDENCY_FUNCTIONS:
        exported.append(name)
        host_stage.append(builder.let(name, builder.field(builder.use("k"), "c_" + name)))
    host_stage.append(builder.let("d", builder.define()))
    host_stage.append(builder.option_type_let())
    host_stage.append(builder.let("mod_o", builder.define_object(builder.use("d"), "js module")))
    host_stage.append(
        builder.object_implementation(
            builder.use("mod_o"), builder.record(builder.entry("m", builder.field(builder.use("k"), "mod_t")))
        )
    )
    host_stage.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "render",
            builder.record(builder.entry("frames", string_type(builder))),
            # the assembly's eresult as the builder's; module-level code, which may throw, unwraps it
            # (`target_mb.module_must`)
            builder.option_type_some(builder.call(builder.module_builder.types_eresult(), _render_type(builder))),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "m"), "render", builder.use("arg"))),
        )
    )
    host_stage.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "m",
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("k"), "mod_t")),
            builder.module_builder.option_none_type(),
            builder.stage(inner_field(builder, "m")),
        )
    )
    host_stage.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "run",
            builder.module_builder.types_expr(),
            builder.option_type_some(eresult_code_value_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "m"), "run", builder.use("arg"))),
        )
    )
    host_stage.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "export",
            builder.record(builder.entry("name", string_type(builder)), builder.entry("as", string_type(builder))),
            builder.option_type_none(),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "m"), "export", builder.use("arg"))),
        )
    )
    host_stage.append(
        builder.method_implementation(
            builder.use("mod_o"),
            "fresh",
            builder.tuple(),
            builder.option_type_some(string_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(builder.call_method(inner_field(builder, "m"), "fresh", builder.tuple())),
        )
    )
    _declaration_functions(builder, host_stage)
    host_stage.append(builder.let("js_b", builder.define_function(builder.use("d"), "js")))
    host_stage.append(
        builder.function_implementation(
            builder.use("js_b"),
            builder.tuple(),
            builder.option_type_some(builder.field(builder.use("mod_o"), "type")),
            builder.module_builder.option_none_type(),
            builder.stage(
                construct_with(
                    builder,
                    "mod_o",
                    builder.record(
                        builder.entry("m", builder.call(builder.field(builder.lower_use("k"), "new"), builder.tuple()))
                    ),
                )
            ),
        )
    )
    host_stage.append(builder.finish(builder.use("d")))
    host_definitions = []
    host_definitions.append(builder.entry("new", builder.field(builder.use("js_b"), "func")))
    host_definitions.append(builder.entry("mod_t", builder.field(builder.use("mod_o"), "type")))
    for name in exported:
        host_definitions.append(builder.entry(name, builder.use(name)))
    host_stage.append(builder.return_(builder.record(*host_definitions)))

    top = []
    top.append(builder.let("k", builder.lower(builder.module_builder.sequence(host_stage))))
    for prefix, js_name in TYPED_ARRAY_EXPORTS.values():
        _typed_array(builder, top, prefix, js_name)
    exports = []
    for name in ["new", "mod_t"]:
        exports.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for name in exported:
        exports.append(builder.entry(name, builder.field(builder.use("k"), name)))
    for export, (prefix, _) in TYPED_ARRAY_EXPORTS.items():
        exports.append(
            builder.entry(
                export,
                builder.record(
                    builder.entry("type", builder.use(prefix + "_t")),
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
    `<prefix>_t`, `<prefix>_new`): an indexed object (`b.at(i)` the place `b[i]`, an element's assignment wrapping to
    the element type's range as js's does) with `length`, `subarray((start, end))` (a view of the same elements) and
    `set((src, offset))` (copies `src` in at `offset`); `new(n)` makes one of `n` zero elements. Declared with this
    module's own factories, as a module using it would."""
    number = builder.field(builder.use("k"), "number")

    def factory_call(kind, *fields):
        return builder.call(builder.field(builder.use("k"), kind), builder.record(*fields))

    def function_type(parameters, return_type):
        return factory_call(
            "fn", builder.entry("params", builder.tuple(*parameters)), builder.entry("ret", return_type)
        )

    top.append(builder.let(prefix + "_t", factory_call("object", builder.entry("name", builder.string(js_name)))))
    top.append(
        factory_call(
            "members",
            builder.entry("object", builder.use(prefix + "_t")),
            builder.entry("fields", builder.record(builder.entry("length", number))),
            builder.entry(
                "methods",
                builder.record(
                    builder.entry("subarray", function_type([number, number], builder.use(prefix + "_t"))),
                    builder.entry(
                        "set",
                        function_type([builder.use(prefix + "_t"), number], builder.field(builder.use("k"), "void")),
                    ),
                ),
            ),
        )
    )
    top.append(
        factory_call("index", builder.entry("object", builder.use(prefix + "_t")), builder.entry("elem", number))
    )
    top.append(
        builder.let(
            prefix + "_new",
            builder.call(
                builder.field(builder.use("k"), "global_fn"),
                builder.record(
                    builder.entry("name", builder.string(js_name)),
                    builder.entry(
                        "ty",
                        factory_call(
                            "ctor",
                            builder.entry("params", builder.tuple(number)),
                            builder.entry("ret", builder.use(prefix + "_t")),
                        ),
                    ),
                ),
            ),
        )
    )
