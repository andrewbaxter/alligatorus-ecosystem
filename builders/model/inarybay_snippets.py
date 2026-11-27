"""Snippet helpers shared by the inarybay generators (inarybay_dynamic.atz, inarybay_llvm.atz): their constant
functions' host bodies make code as snippets (stages const-evaluated in the caller's context: `snippet`), reach
module bindings two stages up (`up`, `constant_call`, `inarybay_call` one up) and host locals one up (`lower_use`),
and pass graph values by their uid keys (`lower_key`)."""

import functools

from ..source_builder import entry
from ..target_builder import (
    argument,
    body,
    const_argument,
    const_eval_in,
    code_value_no_value,
    code_value_code,
    graft,
    loc,
    loc_type,
    module_function,
    module_function_call,
    object_type,
    ok_code_value,
    return_method,
    staged_in,
    unwrap_code_value_method,
    unwrap_method,
    xx,
    xx_type,
)

from . import gen
from .gen import object_lets

SNIPPET = 2


def up(builder, expr):
    for _ in range(SNIPPET):
        expr = builder.lower(expr)
    return expr


def lower_use(builder, name):
    return builder.lower(builder.use(name))


def key(builder, expr):
    module_builder = builder.module_builder
    return module_builder.as_(expr, module_builder.constant("type_constkey", module_builder.types_constkey))


def lower_key(builder, var):
    """A graph value (a host binding) lowered into a snippet as its uid key."""
    return builder.lower(key(builder, builder.field(builder.use(var), "uid")))


def key_let(builder, binding):
    """Host let: the uid key of the graph value bound as `binding` as `binding_key` (`lower_bound_key`)."""
    return builder.let(binding + "_key", key(builder, builder.field(builder.use(binding), "uid")))


def keyed_let(builder, binding, expr):
    """Host lets: the graph value `expr` as `binding` and its uid key as `binding_key` (`key_let`)."""
    return [builder.let(binding, expr), key_let(builder, binding)]


def lower_bound_key(builder, name):
    """A graph value bound with its key (by `arguments` or `keyed_let`) lowered into a snippet as its key: the
    `<name>_key` binding."""
    return lower_use(builder, name + "_key")


def constant_call(builder, name, *args):
    """In a snippet: a call of the constant function `name` (bound by its name; its code spliced in)."""
    return builder.call(up(builder, builder.use(name)), builder.tuple(*args))


def return_code(builder, code_value):
    return return_method(builder, ok_code_value(builder, code_value))


def code_snippet(builder, expr):
    """Returns the code of the snippet `expr` (const-evaluated in the caller's context) as the method's result: the
    module function `snippet_result{xx, loc, staged}`, the const_eval result's value when it has no errors, else its
    errors alone."""

    def function_body():
        return body(
            builder,
            return_method(
                builder,
                ok_code_value(
                    builder,
                    unwrap_code_value_method(
                        builder, const_eval_in(builder, xx(builder), loc(builder), argument(builder, "staged"))
                    ),
                ),
            ),
        )

    def code_value_result_type():
        return builder.module_builder.call(
            builder.module_builder.types_eresult(), builder.module_builder.types_code_value()
        )

    function = module_function(
        builder,
        "snippet_result",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("staged", builder.module_builder.types_expr),
        ],
        code_value_result_type,
        function_body,
    )
    return return_method(
        builder,
        module_function_call(
            builder,
            function,
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("staged", builder.stage(expr)),
        ),
    )


def snippet(builder, expr):
    return staged_in(builder, expr)


def sequence_codes(builder, list_expr):
    return code_value_no_value(
        builder,
        unwrap_method(
            builder,
            builder.pipe(
                builder.field(xx(builder), "target"),
                builder.field(builder.module_builder.eval_target(), "seq"),
                builder.record(entry("loc", loc(builder)), entry("entries", list_expr)),
            ),
            builder.module_builder.types_code_value(),
        ),
    )


def push_code(builder, list_name, code_value):
    return builder.push(builder.use(list_name), code_value_code(builder, code_value))


def inarybay_field(builder, *path):
    return builder.field(builder.use("inarybay"), *path)


def inarybay_call(builder, name, *args):
    """A call of an inarybay.atz function from a host body (lowered once)."""
    function = builder.lower(inarybay_field(builder, name))
    if len(args) == 1:
        return builder.call(function, args[0])
    return builder.call(function, builder.tuple(*args))


def arguments(builder, label, specs):
    """Host statements binding the constant function's tuple argument (`gen.arguments_of`): `specs` (name, spec)
    pairs; spec None takes the code value as it is, "scope"/"node"/"port"/"net" a graph value by its key (the codec
    bound first), "string", "key" or "codec" (the module's codec object) the value of a module function
    (`gen.argument_let`), else a `const_argument` spec."""
    out = [gen.arguments_of(builder, label + ": the argument has another shape", len(specs))]
    for i, (name, spec) in enumerate(specs):
        code_value = builder.call_method(builder.use("__tuple"), "get", builder.int_of(i))
        if spec is None:
            out.append(builder.let(name, code_value))
        elif spec in ("scope", "node", "port", "net"):
            out.append(gen.argument_let(builder, label, name + "_key", name, "key", code_value))
            out.append(
                builder.let(name, builder.call_method(builder.use("codec"), spec + "_by", builder.use(name + "_key")))
            )
        elif spec in ("string", "key"):
            out.append(gen.argument_let(builder, label, name, name, spec, code_value))
        elif spec == "codec":
            out.append(
                gen.argument_let(
                    builder, label, name, name, "object", code_value, lambda: object_type(builder, "codec")
                )
            )
        else:
            out += const_argument(builder, label, code_value, spec, name, name)
    return out


def with_length(builder, base_statements, length_statements):
    """Host: the code of `base_statements`, plus `length_statements` when the length port's assignment does anything
    (`length_assign_mode` bound; the crate drops the check with the assignment)."""
    return builder.if_else(
        builder.equal(builder.use("length_assign_mode"), builder.int_of(0)),
        return_code(builder, snippet(builder, builder.sequence(*base_statements))),
        return_code(builder, snippet(builder, builder.sequence(*base_statements, *length_statements))),
    )


def object_read(builder, graph, type_handle, field_value, assign, empty):
    """Host: an object node's reading code (`node` bound): its struct from its fields' values (`field_value()` the code
    value of the field port bound as `field_port`; `empty()` the code value of a struct without fields, None for the
    cast of the empty record: gen.object_lets), `assign(value)` storing it as the output's value (the port bound as
    `port_output`)."""
    return builder.sequence(
        builder.let("port_output", inarybay_call(builder, "port_named", builder.use("node"), builder.string("output"))),
        *object_lets(builder, graph, type_handle, field_value, empty),
        return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let("__struct_value", graft(builder, builder.use("struct_code_value"))),
                    assign(builder.use("__struct_value")),
                ),
            ),
        ),
    )
