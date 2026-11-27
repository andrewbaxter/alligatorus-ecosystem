"""webidl_js.atz: the JS side of WebIDL bindings, built on the js target (js_es2020.atz): the dynamic (a handle table
with a free list, string and byte views over the wasm memory, the variables `instance` and `table` the loader
assigns: the wasm instance and its function table, whose export name is the target's) and, per webidl import of a wasm
module, the function implementing it. `dynamic({module})` declares the dynamic in the js module and yields its values
and types (`dynamic_type`); `define({module, name, dynamic})` yields the function (a declared value,
`js.generated_function`'s) for the import `name`: `release` (frees a handle), an intrinsic (webidl.atz's `INTRINSICS`),
or a spec member by its signature (`webidl.signature_name`).

A member hook's body depends on the signature (how many parameters, what each converts to), so it is not a staged
expression but a generator (`member_hook`, a callable type): called by `js.generated_function` with the parameters as
one tuple code value, it composes the body from fixed-shape staged pieces with the dynamic parts grafted in (the
argument list is a tuple code value the target builds from a host list, converted to an `any` array). The receiver and
the member are reached through `Reflect` (`get`, `set`, `apply`, `construct`) on `any` values: the spec is the type
information, the glue only converts at the boundary (a handle to its table entry, pointer and length to a string or a
byte view, a flag and a value to a nullable or optional argument, a result to a handle, a number or a bigint). A
callback hook (`callback_hook`) takes the owned callback's `(call, object, destroy)` triple, resolves the wasm function
in the table and binds a typed trampoline (`callback_trampoline`, another generated function) to it and to a cell
holding the object pointer with `Function.prototype.bind.call`, so the JS side holds a plain function without the glue
needing closures; the handle's slot keeps the destroy and the cell, and releasing the handle marks the cell released and
calls the destroy (the handle owns the closure). The JS function may outlive its handle (a listener never removed):
called after the release, the trampoline reads the released cell and throws a JS Error (`js.panic`'s `Panic$`) instead
of reaching the destroyed closure. A handle argument the signature types as an interface (a typed listener's event) is
checked first (`callback_argument`: the interface's prototype on its chain): any other value, e.g. a synthetic
`dispatchEvent` of a plain `Event` under `pointerdown`, throws a TypeError and the call never reaches wasm.
"""

from .. import target_builder

from ..core import errs, values
from ..source_builder import entry
from ..target_builder import (
    const_eval_in,
    argument,
    and_bool,
    body,
    callable_type,
    code_none,
    code_type,
    composite_parts,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_value,
    define_empty_binding,
    graft,
    loc,
    ok_code_value,
    or_bool,
    push,
    return_method,
    staged_in,
    eval_type,
    unwrap_code_value_method,
    unwrap_method,
    variant_is,
    xx,
)
from ..javascript.js import function_type
from .webidl import INTRINSICS

# The dynamic's values (`js.internal_function`/`variable_function`/`global_function` results: declared values) and types
# a hook refers to.
DYNAMIC_VALUES = [
    "handle_new",
    "handle_new_callback",
    "callback_object",
    "callback_argument",
    "handle_get",
    "handle_free",
    "string",
    "bytes",
    "handles",
    "free_handles",
    "encoder",
    "instance",
    "table",
    "reflect_get",
    "reflect_set",
    "reflect_apply",
    "reflect_construct",
    "global_this",
]
DYNAMIC_TYPES = ["instance_type", "exports_type", "any_array_type", "number_array_type", "type_error_type"]


def js_constant_call(builder, kind, *fields):
    """A call of the js definition const function `kind` (from a staged body; `js` the js target bound)."""
    return builder.call(builder.lower(builder.field(builder.use("js"), kind)), builder.record(*fields))


def _js_field(builder, name):
    """A js type or value (`js.<name>`) in a staged body."""
    return builder.lower(builder.field(builder.use("js"), name))


def _function_type(builder, parameters, return_type, throws=None):
    return function_type(builder, builder.lower(builder.use("js")), parameters, return_type, throws)


def _host_function_type(builder, parameters, return_type, throws):
    """A function type from a host list of parameter types; `throws`: an option of a type."""
    return js_constant_call(
        builder,
        "host_function",
        builder.entry("parameters", parameters),
        builder.entry("return_type", return_type),
        builder.entry("throws", throws),
    )


def _object_type(builder, name):
    """A nominal object type named `name` (a constant); object types are identified by their name."""
    return js_constant_call(builder, "object", builder.entry("name", builder.string(name)))


def member_type(builder):
    return builder.record(
        builder.entry("name", builder.module_builder.types_string()), builder.entry("type", eval_type(builder))
    )


def members_of(builder, pairs):
    """A host list of `{name, type}` from `(name, type)` pairs (names are host strings); its list type the module
    constant `member_list_type`."""
    return builder.call_method(
        builder.module_builder.constant("member_list_type", lambda: builder.list_type(member_type(builder))),
        "new",
        builder.module_builder.tuple_of(
            *[
                builder.record(builder.entry("name", builder.string(name)), builder.entry("type", type_))
                for name, type_ in pairs
            ]
        ),
    )


def host_members(builder, object_type, fields, methods):
    """The members `fields`/`methods` (pairs) declared on the object type `object_type` (`js.host_members`: the types
    may be computed)."""
    return js_constant_call(
        builder,
        "host_members",
        builder.entry("object", object_type),
        builder.entry("fields", members_of(builder, fields)),
        builder.entry("methods", members_of(builder, methods)),
    )


def _members(builder, object_type, fields, methods):
    return host_members(builder, object_type, fields, methods)


def _global(builder, name, type_):
    return js_constant_call(
        builder, "global_function", builder.entry("name", builder.string(name)), builder.entry("type", type_)
    )


def _variable(builder, name, type_):
    return js_constant_call(
        builder,
        "variable_function",
        builder.entry("module", builder.use("js_module")),
        builder.entry("name", builder.string(name)),
        builder.entry("type", type_),
    )


def _function(builder, name, parameters, type_, body_):
    """A function compiled into the module `js_module` from the staged body `body_` (a js expression over the
    parameters)."""
    return js_constant_call(
        builder,
        "internal_function",
        *target_builder.function_definition_fields(builder, builder.use("js_module"), name, parameters, type_, body_),
    )


def _dynamic_type(builder):
    """What `dynamic` yields: the dynamic's declared values (lowering wrappers) and the nominal types other modules
    extend (`exports_type`: platform_browser.atz declares `_start` on it) or use. A module constant."""
    return builder.module_builder.constant(
        "dynamic_type",
        lambda: builder.record(
            *[builder.entry(name, builder.module_builder.eval_value()) for name in DYNAMIC_VALUES],
            *[builder.entry(name, eval_type(builder)) for name in DYNAMIC_TYPES],
        ),
    )


def _dynamic_field(builder, field):
    return builder.field(builder.field(builder.use("arg"), "dynamic"), field)


def _signature(builder, field):
    return builder.call_method(builder.use("signature"), field, builder.tuple())


def _some_loc(builder):
    """A location for a generated function: this module's (the glue has no source of its own)."""
    return builder.call(builder.eval_builtin("expr_loc"), builder.stage(builder.sequence()))


def _member_name(builder, signature):
    """The member a member hook names (`base`, the overload index split off); the other kinds never read one."""
    return builder.match_of(
        builder.call_method(signature, "base", builder.tuple()),
        "__base",
        None,
        builder.entry("some", builder.use("__base")),
        builder.entry(
            "none", builder.module_builder.panic(builder.string("webidl_js: a member hook without a member"))
        ),
    )


# ---- the dynamic --------------------------------------------------------------------------------------------------


def _dynamic_statements(builder):
    """The host statements of `dynamic({module})`."""
    statements = []
    statements.append(builder.let("js_module", builder.field(builder.use("arg"), "module")))
    for name in [
        "any",
        "number",
        "bigint",
        "bool",
        "string",
        "void",
        "null",
        "undefined",
    ]:
        statements.append(builder.let(name + "_type", _js_field(builder, name)))
    statements.append(builder.let("throw_function", _js_field(builder, "throw")))
    statements.append(builder.let("panic_function", _js_field(builder, "panic")))
    for name, js_name in [
        ("uint8_array_type", "Uint8Array"),
        ("buffer_type", "ArrayBuffer"),
        ("memory_type", "WebAssembly.Memory"),
        ("exports_type", "WebAssembly.Exports"),
        ("instance_type", "WebAssembly.Instance"),
        ("decoder_type", "TextDecoder"),
        ("encoder_type", "TextEncoder"),
        ("marker_type", "Object"),
        ("type_error_type", "TypeError"),
    ]:
        statements.append(builder.let(name, _object_type(builder, js_name)))
    statements.append(
        builder.let(
            "any_array_type", js_constant_call(builder, "array", builder.entry("element", builder.use("any_type")))
        )
    )
    statements.append(
        builder.let(
            "number_array_type",
            js_constant_call(builder, "array", builder.entry("element", builder.use("number_type"))),
        )
    )
    # a callback's cell: one number, the object pointer its trampoline is called with, -1 once the handle is released
    statements.append(
        builder.let(
            "cell_array_type",
            js_constant_call(builder, "array", builder.entry("element", builder.use("number_array_type"))),
        )
    )
    number, string, void = builder.use("number_type"), builder.use("string_type"), builder.use("void_type")
    for object_name, fields, methods in [
        ("uint8_array_type", [("length", number)], []),
        ("memory_type", [("buffer", builder.use("buffer_type"))], []),
        ("exports_type", [("memory", builder.use("memory_type"))], []),
        ("instance_type", [("exports", builder.use("exports_type"))], []),
        ("decoder_type", [], [("decode", _function_type(builder, [builder.use("uint8_array_type")], string))]),
        (
            "encoder_type",
            [],
            [
                ("encode", _function_type(builder, [string], builder.use("uint8_array_type"))),
                (
                    "encodeInto",
                    _function_type(builder, [string, builder.use("uint8_array_type")], builder.use("any_type")),
                ),
            ],
        ),
    ]:
        statements.append(_members(builder, builder.use(object_name), fields, methods))
    # The function table viewed with `get` typed by a callback's destroy (`fn(object)`).
    statements.append(builder.let("destroy_table_type", _object_type(builder, "WebAssembly.Table/destroy")))
    statements.append(
        _members(
            builder,
            builder.use("destroy_table_type"),
            [],
            [("get", _function_type(builder, [number], _function_type(builder, [number], void)))],
        ),
    )
    # The module variables: the table of objects (handles index it), its free slots, per slot the table index of the
    # destroy its release calls (-1: none) and the callback's cell holding the object it is called on (a callback's
    # handle owns its closure: webidl_llvm.atz), the freed-slot marker, the wasm instance and its function table
    # (assigned by the loader once instantiated: the table's export name is the target's), the string coders.
    for binding_name, type_ in [
        ("handles", "any_array_type"),
        ("free_handles", "number_array_type"),
        ("drop_functions", "number_array_type"),
        ("drop_cells", "cell_array_type"),
        ("freed", "any_type"),
        ("instance", "instance_type"),
        ("table", "any_type"),
        ("decoder", "decoder_type"),
        ("encoder", "encoder_type"),
    ]:
        statements.append(builder.let(binding_name, _variable(builder, binding_name, builder.use(type_))))
    for binding_name, js_name, parameters, return_type in [
        ("any_array_new", "Array", [], "any_array_type"),
        ("number_array_new", "Array", [], "number_array_type"),
        ("cell_array_new", "Array", [], "cell_array_type"),
        ("marker_new", "Object", [], "marker_type"),
        ("TextDecoder", "TextDecoder", [], "decoder_type"),
        ("TextEncoder", "TextEncoder", [], "encoder_type"),
        ("Uint8Array", "Uint8Array", ["buffer_type", "number_type", "number_type"], "uint8_array_type"),
        ("TypeError", "TypeError", ["string_type"], "type_error_type"),
    ]:
        statements.append(
            builder.let(
                binding_name,
                _global(
                    builder,
                    js_name,
                    js_constant_call(
                        builder,
                        "constructor",
                        builder.entry(
                            "parameters", builder.tuple(*[builder.use(parameter_type) for parameter_type in parameters])
                        ),
                        builder.entry("return_type", builder.use(return_type)),
                    ),
                ),
            )
        )
    any_ = builder.use("any_type")
    for binding_name, js_name, type_ in [
        ("String", "String", _function_type(builder, [number], string)),
        ("reflect_get", "Reflect.get", _function_type(builder, [any_, string], any_)),
        ("reflect_set", "Reflect.set", _function_type(builder, [any_, string, any_], builder.use("bool_type"))),
        ("reflect_apply", "Reflect.apply", _function_type(builder, [any_, any_, builder.use("any_array_type")], any_)),
        (
            "reflect_construct",
            "Reflect.construct",
            _function_type(builder, [any_, builder.use("any_array_type")], any_),
        ),
        ("global_this", "globalThis", any_),
        # a trampoline bound to its wasm function and its cell (`handle_new_callback`)
        (
            "bind_callback",
            "Function.prototype.bind.call",
            _function_type(builder, [any_, builder.use("null_type"), any_, builder.use("number_array_type")], any_),
        ),
    ]:
        statements.append(builder.let(binding_name, _global(builder, js_name, type_)))

    def lowered(name):
        return builder.lower(builder.use(name))

    statements.append(
        target_builder.module_must(
            builder,
            builder.call_method(
                builder.use("js_module"),
                "run",
                builder.stage(
                    builder.sequence(
                        builder.module_builder.set(
                            lowered("handles"), builder.call(lowered("any_array_new"), builder.tuple())
                        ),
                        builder.module_builder.set(
                            lowered("free_handles"), builder.call(lowered("number_array_new"), builder.tuple())
                        ),
                        builder.module_builder.set(
                            lowered("drop_functions"), builder.call(lowered("number_array_new"), builder.tuple())
                        ),
                        builder.module_builder.set(
                            lowered("drop_cells"), builder.call(lowered("cell_array_new"), builder.tuple())
                        ),
                        # The marker a freed slot holds (distinct from every value a handle can hold, `undefined`
                        # included), so a use or a second free of a freed handle throws instead of reading a stale slot.
                        builder.module_builder.set(
                            lowered("freed"),
                            builder.module_builder.as_(
                                builder.call(lowered("marker_new"), builder.tuple()), lowered("any_type")
                            ),
                        ),
                        builder.module_builder.set(
                            lowered("decoder"), builder.call(lowered("TextDecoder"), builder.tuple())
                        ),
                        builder.module_builder.set(
                            lowered("encoder"), builder.call(lowered("TextEncoder"), builder.tuple())
                        ),
                    )
                ),
            ),
        )
    )

    def string_literal(text):
        return builder.module_builder.as_(builder.string(text), lowered("string_type"))

    def not_live(what):
        """`handle` is out of the table or freed: throw."""
        return builder.if_only(
            or_bool(
                builder,
                builder.module_builder.operator_ge(builder.use("handle"), builder.field(lowered("handles"), "length")),
                builder.module_builder.operator_eq(
                    builder.call(builder.field(lowered("handles"), "at"), builder.use("handle")), lowered("freed")
                ),
            ),
            builder.call(
                lowered("throw_function"),
                builder.module_builder.operator_add(
                    builder.module_builder.operator_add(
                        string_literal("webidl: handle "), builder.call(lowered("String"), builder.use("handle"))
                    ),
                    string_literal(what),
                ),
            ),
        )

    throws = string
    statements.append(
        builder.let(
            "handle_new",
            _function(
                builder,
                "handle_new",
                ["object"],
                _function_type(builder, [any_], number),
                builder.module_builder.labeled(
                    "function_body",
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_gt(
                                builder.field(lowered("free_handles"), "length"), builder.number(0)
                            ),
                            builder.sequence(
                                builder.let(
                                    "free_index",
                                    builder.call(builder.field(lowered("free_handles"), "pop"), builder.tuple()),
                                ),
                                builder.module_builder.set(
                                    builder.call(builder.field(lowered("handles"), "at"), builder.use("free_index")),
                                    builder.use("object"),
                                ),
                                builder.module_builder.set(
                                    builder.call(
                                        builder.field(lowered("drop_functions"), "at"), builder.use("free_index")
                                    ),
                                    builder.number(-1),
                                ),
                                builder.module_builder.return_to("function_body", builder.use("free_index")),
                            ),
                        ),
                        builder.let("new_index", builder.field(lowered("handles"), "length")),
                        builder.sequence(
                            builder.call(builder.field(lowered("handles"), "push"), builder.use("object")),
                            builder.sequence(),
                        ),
                        builder.sequence(
                            builder.call(builder.field(lowered("drop_functions"), "push"), builder.number(-1)),
                            builder.sequence(),
                        ),
                        builder.sequence(
                            builder.call(
                                builder.field(lowered("drop_cells"), "push"),
                                builder.call(lowered("number_array_new"), builder.tuple()),
                            ),
                            builder.sequence(),
                        ),
                        builder.module_builder.return_to("function_body", builder.use("new_index")),
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "handle_get",
            _function(
                builder,
                "handle_get",
                ["handle"],
                _function_type(builder, [number], any_, throws),
                builder.module_builder.labeled(
                    "function_body",
                    builder.sequence(
                        not_live(" is not live"),
                        builder.module_builder.return_to(
                            "function_body",
                            builder.call(builder.field(lowered("handles"), "at"), builder.use("handle")),
                        ),
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "handle_free",
            _function(
                builder,
                "handle_free",
                ["handle"],
                _function_type(builder, [number], void, throws),
                builder.sequence(
                    not_live(" freed twice"),
                    builder.let(
                        "destroy", builder.call(builder.field(lowered("drop_functions"), "at"), builder.use("handle"))
                    ),
                    builder.module_builder.set(
                        builder.call(builder.field(lowered("handles"), "at"), builder.use("handle")), lowered("freed")
                    ),
                    builder.module_builder.set(
                        builder.call(builder.field(lowered("drop_functions"), "at"), builder.use("handle")),
                        builder.number(-1),
                    ),
                    builder.sequence(
                        builder.call(builder.field(lowered("free_handles"), "push"), builder.use("handle")),
                        builder.sequence(),
                    ),
                    # a callback's handle: its cell is marked released (the JS function, wherever it is still held,
                    # panics when called from then on), then its closure is destroyed, after the slot is free
                    builder.if_only(
                        builder.module_builder.operator_ge(builder.use("destroy"), builder.number(0)),
                        builder.sequence(
                            builder.let(
                                "cell", builder.call(builder.field(lowered("drop_cells"), "at"), builder.use("handle"))
                            ),
                            builder.let(
                                "object", builder.call(builder.field(builder.use("cell"), "at"), builder.number(0))
                            ),
                            builder.module_builder.set(
                                builder.call(builder.field(builder.use("cell"), "at"), builder.number(0)),
                                builder.number(-1),
                            ),
                            builder.call(
                                builder.call(
                                    builder.field(
                                        _any_cast(
                                            builder,
                                            builder.module_builder.as_(lowered("table"), lowered("any_type")),
                                            lowered("destroy_table_type"),
                                        ),
                                        "get",
                                    ),
                                    builder.use("destroy"),
                                ),
                                builder.use("object"),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "handle_new_callback",
            _function(
                builder,
                "handle_new_callback",
                ["trampoline", "wasm_function", "destroy", "object"],
                _function_type(builder, [any_, any_, number, number], number),
                builder.module_builder.labeled(
                    "function_body",
                    builder.sequence(
                        builder.let("cell", builder.call(lowered("number_array_new"), builder.tuple())),
                        builder.sequence(
                            builder.call(builder.field(builder.use("cell"), "push"), builder.use("object")),
                            builder.sequence(),
                        ),
                        builder.let(
                            "handle",
                            builder.call(
                                lowered("handle_new"),
                                builder.call(
                                    lowered("bind_callback"),
                                    builder.tuple(
                                        builder.use("trampoline"),
                                        builder.module_builder.as_(builder.tuple(), lowered("null_type")),
                                        builder.use("wasm_function"),
                                        builder.use("cell"),
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.call(builder.field(lowered("drop_functions"), "at"), builder.use("handle")),
                            builder.use("destroy"),
                        ),
                        builder.module_builder.set(
                            builder.call(builder.field(lowered("drop_cells"), "at"), builder.use("handle")),
                            builder.use("cell"),
                        ),
                        builder.module_builder.return_to("function_body", builder.use("handle")),
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "callback_object",
            _function(
                builder,
                "callback_object",
                ["cell"],
                _function_type(builder, [builder.use("number_array_type")], number),
                builder.module_builder.labeled(
                    "function_body",
                    builder.sequence(
                        builder.let(
                            "object", builder.call(builder.field(builder.use("cell"), "at"), builder.number(0))
                        ),
                        # released: the closure is gone, the call never reaches wasm (a JS Error, `Panic$`)
                        builder.if_only(
                            builder.module_builder.operator_lt(builder.use("object"), builder.number(0)),
                            builder.call(
                                lowered("panic_function"),
                                string_literal("webidl: a callback called after its handle was released"),
                            ),
                        ),
                        builder.module_builder.return_to("function_body", builder.use("object")),
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "bytes",
            _function(
                builder,
                "bytes",
                ["pointer", "length"],
                _function_type(builder, [number, number], builder.use("uint8_array_type")),
                builder.call(
                    lowered("Uint8Array"),
                    builder.tuple(
                        builder.field(lowered("instance"), "exports", "memory", "buffer"),
                        builder.use("pointer"),
                        builder.use("length"),
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "string",
            _function(
                builder,
                "string",
                ["pointer", "length"],
                _function_type(builder, [number, number], string),
                builder.call(
                    builder.field(lowered("decoder"), "decode"),
                    builder.call(lowered("bytes"), builder.tuple(builder.use("pointer"), builder.use("length"))),
                ),
            ),
        )
    )

    # A callback's handle argument typed as an interface (a listener's event: webidl.atz types it by the event's
    # static interface), `callback_argument(value, interface_name)`: the JS value `value` when it is one (the
    # interface's prototype on its prototype chain, what `instanceof` tests), else a TypeError thrown before the call
    # reaches wasm (a synthetic event dispatched under a type whose spec interface it does not implement).
    def prototype_of(base, name):
        return builder.call(
            lowered("reflect_get"),
            builder.tuple(builder.call(lowered("reflect_get"), builder.tuple(base, name)), string_literal("prototype")),
        )

    statements.append(
        builder.let(
            "callback_argument",
            _function(
                builder,
                "callback_argument",
                ["value", "interface_name"],
                _function_type(builder, [any_, string], any_, builder.use("type_error_type")),
                builder.module_builder.labeled(
                    "function_body",
                    builder.sequence(
                        builder.let("call_arguments", builder.call(lowered("any_array_new"), builder.tuple())),
                        builder.sequence(
                            builder.call(builder.field(builder.use("call_arguments"), "push"), builder.use("value")),
                            builder.sequence(),
                        ),
                        builder.if_only(
                            builder.not_(
                                _any_cast(
                                    builder,
                                    builder.call(
                                        lowered("reflect_apply"),
                                        builder.tuple(
                                            builder.call(
                                                lowered("reflect_get"),
                                                builder.tuple(
                                                    prototype_of(lowered("global_this"), string_literal("Object")),
                                                    string_literal("isPrototypeOf"),
                                                ),
                                            ),
                                            prototype_of(lowered("global_this"), builder.use("interface_name")),
                                            builder.use("call_arguments"),
                                        ),
                                    ),
                                    lowered("bool_type"),
                                )
                            ),
                            builder.call(
                                lowered("throw_function"),
                                builder.call(
                                    lowered("TypeError"),
                                    builder.module_builder.operator_add(
                                        string_literal("webidl: a callback's argument is not a "),
                                        builder.use("interface_name"),
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.return_to("function_body", builder.use("value")),
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.return_(
            builder.record(*[builder.entry(name, builder.use(name)) for name in DYNAMIC_VALUES + DYNAMIC_TYPES])
        )
    )
    return statements


# ---- `define`: release and the intrinsics (fixed shapes) ----------------------------------------------------------


def _any_cast(builder, value, to):
    """In a js body: `value` (an `any`) viewed as the js type `to` (a host value, lowered)."""
    return builder.call(
        builder.lower(builder.lower(builder.field(builder.use("js"), "any_cast"))),
        builder.record(builder.entry("value", value), builder.entry("to", to)),
    )


def _intrinsic_definitions(builder):
    """The intrinsics as fixed-shape functions: `(name, parameters, param types, return_type, body)` over the dynamic
    `dynamic` (lowered into the body as `dynamic_value`) and the js types (`js_type`)."""

    def dynamic_value(name):
        return builder.lower(_dynamic_field(builder, name))

    def js_type(name):
        return builder.lower(builder.use(name + "_type"))

    def handle_get(handle):
        return builder.call(dynamic_value("handle_get"), handle)

    def handle_new(value):
        return builder.call(dynamic_value("handle_new"), value)

    def string_of(handle):
        return _any_cast(builder, handle_get(handle), js_type("string"))

    def sequence_of(handle):
        return _any_cast(builder, handle_get(handle), builder.lower(_dynamic_field(builder, "any_array_type")))

    number = builder.use("number_type")
    void = builder.use("void_type")
    handle, index, pointer, length, x, y = (
        builder.use(name) for name in ["handle", "index", "pointer", "length", "x", "y"]
    )
    definitions = [
        ("handle_duplicate", ["handle"], [number], number, handle_new(handle_get(handle))),
        (
            "handle_count",
            [],
            [],
            number,
            builder.module_builder.operator_sub(
                builder.field(dynamic_value("handles"), "length"),
                builder.field(dynamic_value("free_handles"), "length"),
            ),
        ),
        (
            "string_length",
            ["handle"],
            [number],
            number,
            builder.field(builder.call(builder.field(dynamic_value("encoder"), "encode"), string_of(handle)), "length"),
        ),
        (
            "string_copy",
            ["handle", "pointer", "length"],
            [number, number, number],
            void,
            builder.sequence(
                builder.call(
                    builder.field(dynamic_value("encoder"), "encodeInto"),
                    builder.tuple(
                        string_of(handle), builder.call(dynamic_value("bytes"), builder.tuple(pointer, length))
                    ),
                ),
                builder.sequence(),
            ),
        ),
        ("sequence_length", ["handle"], [number], number, builder.field(sequence_of(handle), "length")),
        (
            "sequence_get",
            ["handle", "index"],
            [number, number],
            number,
            handle_new(builder.call(builder.field(sequence_of(handle), "at"), index)),
        ),
    ]
    for name, js_name, parameters in [
        ("sin", "Math.sin", ["x"]),
        ("cos", "Math.cos", ["x"]),
        ("atan2", "Math.atan2", ["y", "x"]),
        ("exp", "Math.exp", ["x"]),
        ("log", "Math.log", ["x"]),
        ("pow", "Math.pow", ["x", "y"]),
    ]:
        arguments = [builder.use(parameter_name) for parameter_name in parameters]
        definitions.append(
            (
                name,
                parameters,
                [number] * len(parameters),
                number,
                builder.call(
                    builder.lower(
                        _global(builder, js_name, _function_type(builder, [number] * len(parameters), number))
                    ),
                    arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
                ),
            )
        )
    assert [definition[0] for definition in definitions] == list(
        INTRINSICS
    ), "webidl_js intrinsics differ from INTRINSICS"
    for name, parameters, _, _, _ in definitions:
        assert len(parameters) == sum(2 if kind == "str" else 1 for kind in INTRINSICS[name][0]), name
    return definitions


# ---- the generators: a hook's body from its parameters ------------------------------------------------------------


_BLOCKS = [0]


def _block(builder, statements, value):
    """A valued block: `statements` then `value` returned from it (a sequence yields no value by itself)."""
    _BLOCKS[0] += 1
    label = "block" + str(_BLOCKS[0])
    return builder.module_builder.labeled(
        label, builder.sequence(*statements, builder.module_builder.return_to(label, value))
    )


def _take(builder, name, fail):
    """Host statements binding `name` to the next parameter code value (`parameter_values`, at `parameter_index`); its
    errors leave by `fail`."""
    return [
        builder.let(
            name,
            target_builder.unwrap_or(
                builder,
                builder.call_method(
                    builder.use("parameter_values"),
                    "get",
                    target_builder.index_key(builder, builder.field(builder.use("parameter_index"), "value")),
                ),
                fail,
            ),
        ),
        builder.increment(builder.field(builder.use("parameter_index"), "value")),
    ]


def _value_without_code(builder, code_value):
    """The value of `code_value` without its code (a variable reference: spliced as many times as needed; the code is
    emitted once by whoever took the code value)."""
    return code_value_of(builder, code_none(builder, loc(builder)), code_value_value(builder, code_value))


def _emit(builder, code_value):
    """Host statement: the code of `code_value` into the body's codes (`codes`)."""
    return push(builder, builder.use("codes"), code_value_code(builder, code_value))


def _codes(builder):
    """The body's codes as one code."""
    return unwrap_method(
        builder,
        target_builder.interface_call(
            builder,
            builder.module_builder.eval_target(),
            "seq",
            builder.field(xx(builder), "target"),
            builder.record(entry("loc", loc(builder)), entry("entries", builder.use("codes"))),
        ),
        builder.module_builder.types_code_value(),
    )


def _tuple_code_value(builder, items):
    """The tuple code value of the list `items` (eresult(code_value)s), the target's: its record keyed 0..n-1."""
    return builder.module_builder.labeled(
        "__tuple_code_value",
        builder.sequence(
            builder.let("__tuple_parts", target_builder.parts_new(builder)),
            builder.let("__tuple_index", builder.record(entry("value", builder.int_of(0)))),
            builder.foreach(
                items,
                "__tuple_element",
                builder.sequence(
                    builder.call_method(
                        builder.use("__tuple_parts"),
                        "put",
                        builder.tuple(
                            target_builder.index_key(builder, builder.field(builder.use("__tuple_index"), "value")),
                            builder.use("__tuple_element"),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("__tuple_index"), "value")),
                ),
            ),
            builder.module_builder.return_to(
                "__tuple_code_value",
                target_builder.interface_call(
                    builder,
                    builder.module_builder.eval_target(),
                    "record",
                    builder.field(xx(builder), "target"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("code", code_none(builder, loc(builder))),
                        entry("fields", builder.use("__tuple_parts")),
                    ),
                ),
            ),
        ),
    )


def _generator_lets(builder):
    """Host statements opening a generator's body: the parameter code values (`parameter_values`, `parameter_index`),
    the codes, the js types (`<name>_type`, host values lowered into the staged pieces)."""
    out = [
        builder.let("parameter_values", composite_parts(builder, argument(builder, "argument"), "record")),
        builder.let("parameter_index", builder.record(entry("value", builder.int_of(0)))),
        builder.let("codes", builder.list_new(code_type(builder))),
    ]
    for name in ["any", "number", "bigint", "bool", "string", "null", "undefined"]:
        out.append(builder.let(name + "_type", builder.lower(builder.field(builder.use("js"), name))))
    return out


def _staged_dynamic(builder, name):
    """In a generator's staged piece: the dynamic value `name`."""
    return builder.lower(builder.field(in_dynamic(builder), name))


def in_dynamic(builder):
    return target_builder.inner_field(builder, "dynamic")


def _staged_type(builder, name):
    """In a generator's staged piece: the js type `name` (a `_generator_lets` let)."""
    return builder.lower(builder.use(name + "_type"))


def _as_any(builder, value):
    return builder.module_builder.as_(value, _staged_type(builder, "any"))


def _string_literal(builder, host_string):
    """In a generator's staged piece: the host string `host_string` as a js string literal."""
    return builder.module_builder.as_(builder.lower(host_string), _staged_type(builder, "string"))


def _nullish(builder, name):
    """In a staged piece: `null`/`undefined` as an `any`."""
    return _as_any(builder, builder.module_builder.as_(builder.tuple(), _staged_type(builder, name)))


def _argument_conversions(builder, argument_list, items):
    """Host statements converting the hook's argument parameters (the signature's `argument_list`) to the JS argument
    values, each pushed to `items` (eresult(code_value)s of `any`): a handle to its object, a string or buffer from its
    pointer and length, a bool from its flag, a bigint to a number; an optional or nullable one from its presence
    flag and the value, `undefined`/`null` when absent. Every argument is converted before any failure leaves, so
    the errors of all of them are the hook's: a failed one skips the rest of its parameters (`parameter_index` past all
    of them)."""

    def flag(condition):
        return builder.if_else(condition, builder.int_of(1), builder.int_of(0))

    # the failed argument's parameters are skipped: the presence flags, then two for a string or buffer, else one
    fail = target_builder.fail_collect(
        builder,
        "__argument_collector",
        builder.sequence(
            builder.module_builder.set(
                builder.field(builder.use("parameter_index"), "value"),
                builder.module_builder.operator_add(
                    builder.use("parameter_index_start"), builder.use("argument_count")
                ),
            ),
            builder.module_builder.return_label("__argument_label"),
        ),
    )

    def staged(expr):
        return target_builder.unwrap_or(
            builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(expr)), fail
        )

    return [
        target_builder.gather_let(builder, "__argument_collector"),
        builder.foreach(
            argument_list,
            "signature_argument",
            builder.sequence(
                builder.let(
                    "argument_kind", builder.call_method(builder.use("signature_argument"), "kind", builder.tuple())
                ),
                builder.let(
                    "optional", builder.call_method(builder.use("signature_argument"), "optional", builder.tuple())
                ),
                builder.let(
                    "nullable", builder.call_method(builder.use("signature_argument"), "nullable", builder.tuple())
                ),
                builder.let("parameter_index_start", builder.field(builder.use("parameter_index"), "value")),
                # its parameters: the presence flags, then two for a string or buffer, else one
                builder.let(
                    "value_at",
                    builder.module_builder.operator_add(flag(builder.use("optional")), flag(builder.use("nullable"))),
                ),
                builder.let(
                    "argument_count",
                    builder.module_builder.operator_add(
                        builder.use("value_at"),
                        builder.if_else(
                            variant_is(builder, builder.use("argument_kind"), "str", "buf"),
                            builder.int_of(2),
                            builder.int_of(1),
                        ),
                    ),
                ),
                builder.module_builder.labeled(
                    "__argument_label",
                    builder.sequence(
                        builder.let("taken", builder.list_new(builder.module_builder.types_code_value())),
                        builder.module_builder.labeled(
                            "__take_label",
                            builder.module_builder.loop(
                                builder.sequence(
                                    builder.if_only(
                                        builder.equal(
                                            builder.field(builder.use("taken"), "len"), builder.use("argument_count")
                                        ),
                                        builder.module_builder.return_label("__take_label"),
                                    ),
                                    *_take(builder, "taken_parameter", fail),
                                    builder.push(builder.use("taken"), builder.use("taken_parameter")),
                                )
                            ),
                        ),
                        builder.let(
                            "optional_cell",
                            builder.record(
                                entry("value", builder.option_none(builder.module_builder.types_code_value()))
                            ),
                        ),
                        builder.let(
                            "nullable_cell",
                            builder.record(
                                entry("value", builder.option_none(builder.module_builder.types_code_value()))
                            ),
                        ),
                        builder.if_only(
                            builder.use("optional"),
                            builder.sequence(
                                builder.module_builder.set(
                                    builder.field(builder.use("optional_cell"), "value"),
                                    builder.option_some(
                                        builder.module_builder.types_code_value(),
                                        builder.call_method(builder.use("taken"), "get", builder.int_of(0)),
                                    ),
                                ),
                            ),
                        ),
                        builder.if_only(
                            builder.use("nullable"),
                            builder.sequence(
                                builder.module_builder.set(
                                    builder.field(builder.use("nullable_cell"), "value"),
                                    builder.option_some(
                                        builder.module_builder.types_code_value(),
                                        builder.call_method(builder.use("taken"), "get", flag(builder.use("optional"))),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "converted",
                            builder.if_else(
                                variant_is(builder, builder.use("argument_kind"), "str", "buf"),
                                _block(
                                    builder,
                                    [
                                        builder.let(
                                            "argument_pointer",
                                            builder.call_method(builder.use("taken"), "get", builder.use("value_at")),
                                        ),
                                        builder.let(
                                            "argument_length",
                                            builder.call_method(
                                                builder.use("taken"),
                                                "get",
                                                builder.module_builder.operator_add(
                                                    builder.use("value_at"), builder.int_of(1)
                                                ),
                                            ),
                                        ),
                                    ],
                                    builder.if_else(
                                        variant_is(builder, builder.use("argument_kind"), "str"),
                                        staged(
                                            _as_any(
                                                builder,
                                                builder.call(
                                                    _staged_dynamic(builder, "string"),
                                                    builder.tuple(
                                                        graft(builder, builder.use("argument_pointer")),
                                                        graft(builder, builder.use("argument_length")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        staged(
                                            _as_any(
                                                builder,
                                                builder.call(
                                                    _staged_dynamic(builder, "bytes"),
                                                    builder.tuple(
                                                        graft(builder, builder.use("argument_pointer")),
                                                        graft(builder, builder.use("argument_length")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                _block(
                                    builder,
                                    [
                                        builder.let(
                                            "argument_value",
                                            builder.call_method(builder.use("taken"), "get", builder.use("value_at")),
                                        )
                                    ],
                                    builder.if_else(
                                        variant_is(builder, builder.use("argument_kind"), "handle"),
                                        staged(
                                            builder.call(
                                                _staged_dynamic(builder, "handle_get"),
                                                graft(builder, builder.use("argument_value")),
                                            )
                                        ),
                                        builder.if_else(
                                            variant_is(builder, builder.use("argument_kind"), "bool"),
                                            staged(
                                                _as_any(
                                                    builder,
                                                    builder.module_builder.operator_ne(
                                                        graft(builder, builder.use("argument_value")),
                                                        builder.number(0),
                                                    ),
                                                ),
                                            ),
                                            builder.if_else(
                                                variant_is(builder, builder.use("argument_kind"), "i64", "u64"),
                                                staged(
                                                    _as_any(
                                                        builder,
                                                        builder.call(
                                                            builder.field(
                                                                graft(builder, builder.use("argument_value")),
                                                                "to_float",
                                                            ),
                                                            _staged_type(builder, "number"),
                                                        ),
                                                    ),
                                                ),
                                                staged(_as_any(builder, graft(builder, builder.use("argument_value")))),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "converted_nullable",
                            builder.match_of(
                                builder.field(builder.use("nullable_cell"), "value"),
                                "nullable_flag",
                                None,
                                entry("none", builder.use("converted")),
                                entry(
                                    "some",
                                    staged(
                                        builder.if_else(
                                            builder.module_builder.operator_ne(
                                                graft(builder, builder.use("nullable_flag")), builder.number(0)
                                            ),
                                            graft(builder, builder.use("converted")),
                                            _nullish(builder, "null"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "converted_optional",
                            builder.match_of(
                                builder.field(builder.use("optional_cell"), "value"),
                                "optional_flag",
                                None,
                                entry("none", builder.use("converted_nullable")),
                                entry(
                                    "some",
                                    staged(
                                        builder.if_else(
                                            builder.module_builder.operator_ne(
                                                graft(builder, builder.use("optional_flag")), builder.number(0)
                                            ),
                                            graft(builder, builder.use("converted_nullable")),
                                            _nullish(builder, "undefined"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        push(builder, items, ok_code_value(builder, builder.use("converted_optional"))),
                    ),
                ),
            ),
        ),
        target_builder.fail_gathered(builder, "__argument_collector", target_builder.fail_return(builder)),
    ]


def _argument_items(builder, argument_list):
    """Host statements binding `items` to the converted argument values (eresult(code_value)s of `any`, in order) and
    `tuple_arguments` to their tuple code value."""
    return [
        builder.let(
            "items",
            builder.list_new(
                builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value())
            ),
        ),
        *_argument_conversions(builder, argument_list, builder.use("items")),
        builder.let("tuple_arguments", _tuple_code_value(builder, builder.use("items"))),
    ]


def _result(builder, result_kind, result):
    """Host statements binding `converted_result` to the option of the converted result (`result`, an `any`): none for
    void; a handle or string as a new handle; a bool as 0/1; a bigint from the number; else the number.
    """

    def convert(expr):
        return builder.option_some(builder.module_builder.types_code_value(), staged_in(builder, expr))

    return [
        builder.let(
            "converted_result",
            builder.if_else(
                variant_is(builder, result_kind, "void"),
                builder.option_none(builder.module_builder.types_code_value()),
                builder.if_else(
                    variant_is(builder, result_kind, "handle", "str"),
                    convert(builder.call(_staged_dynamic(builder, "handle_new"), graft(builder, result))),
                    builder.if_else(
                        variant_is(builder, result_kind, "bool"),
                        convert(
                            builder.if_else(
                                _any_cast(builder, graft(builder, result), _staged_type(builder, "bool")),
                                builder.module_builder.as_(builder.number(1), _staged_type(builder, "number")),
                                builder.module_builder.as_(builder.number(0), _staged_type(builder, "number")),
                            )
                        ),
                        builder.if_else(
                            variant_is(builder, result_kind, "i64", "u64"),
                            convert(
                                builder.call(
                                    builder.field(
                                        _any_cast(builder, graft(builder, result), _staged_type(builder, "number")),
                                        "trunc",
                                    ),
                                    _staged_type(builder, "bigint"),
                                )
                            ),
                            convert(_any_cast(builder, graft(builder, result), _staged_type(builder, "number"))),
                        ),
                    ),
                ),
            ),
        )
    ]


def _finish(builder, result_kind, return_out, result):
    """Host statements ending a hook body over the result `result` (an `any` code value, already emitted; none for a
    setter): the body's code value, valued with the converted result, or for a nullable result (`return_out`) with
    the pair `[0, zero]`/`[1, value]` of the option's representation (a multi-value return).
    """
    big = variant_is(builder, result_kind, "i64", "u64")
    return [
        *_result(builder, result_kind, result),
        builder.let("return_array_type", target_builder.inner_field(builder, "return_type")),
        return_method(
            builder,
            ok_code_value(
                builder,
                builder.if_else(
                    return_out,
                    builder.match_of(
                        builder.use("converted_result"),
                        "converted_value",
                        None,
                        entry("none", builder.module_builder.panic(builder.string("webidl_js: nullable void result"))),
                        entry(
                            "some",
                            _block(
                                builder,
                                [
                                    builder.let(
                                        "pair",
                                        staged_in(
                                            builder,
                                            builder.if_else(
                                                or_bool(
                                                    builder,
                                                    builder.module_builder.operator_eq(
                                                        graft(builder, result), _nullish(builder, "null")
                                                    ),
                                                    builder.module_builder.operator_eq(
                                                        graft(builder, result),
                                                        _nullish(builder, "undefined"),
                                                    ),
                                                ),
                                                builder.module_builder.as_(
                                                    builder.tuple(
                                                        builder.module_builder.as_(
                                                            builder.number(0), _staged_type(builder, "number")
                                                        ),
                                                        builder.if_else(
                                                            builder.lower(big),
                                                            builder.module_builder.as_(
                                                                builder.number(0), _staged_type(builder, "bigint")
                                                            ),
                                                            builder.module_builder.as_(
                                                                builder.number(0), _staged_type(builder, "number")
                                                            ),
                                                        ),
                                                    ),
                                                    builder.lower(builder.use("return_array_type")),
                                                ),
                                                builder.module_builder.as_(
                                                    builder.tuple(
                                                        builder.module_builder.as_(
                                                            builder.number(1), _staged_type(builder, "number")
                                                        ),
                                                        graft(builder, builder.use("converted_value")),
                                                    ),
                                                    builder.lower(builder.use("return_array_type")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    _emit(builder, builder.use("pair")),
                                ],
                                code_value_of(builder, _codes(builder), code_value_value(builder, builder.use("pair"))),
                            ),
                        ),
                    ),
                    builder.match_of(
                        builder.use("converted_result"),
                        "converted_value",
                        None,
                        entry("none", code_value_no_value(builder, _codes(builder))),
                        entry(
                            "some",
                            _block(
                                builder,
                                [_emit(builder, builder.use("converted_value"))],
                                code_value_of(
                                    builder, _codes(builder), code_value_value(builder, builder.use("converted_value"))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ]


def _hook_generator(builder, out):
    """`member_hook`: the body of a member hook (an operation, a getter, a setter, a constructor, the global, a cast)
    from its parameters: the receiver (the handle's object, or the interface's constructor on `globalThis`), the
    arguments converted into an `any` array, the member reached and called, set or constructed through `Reflect` (a cast
    or a borrow cast tests the interface's prototype against its argument's), the result converted."""
    signature = target_builder.inner_field(builder, "signature")

    def signature_call(field):
        return builder.call_method(signature, field, builder.tuple())

    def reflect(name, *arguments):
        return builder.call(_staged_dynamic(builder, name), builder.tuple(*arguments))

    def is_prototype():
        """In the js body (a cast's: the receiver is `globalThis`): whether the interface's prototype is on the
        argument's prototype chain (`Object.prototype.isPrototypeOf`, what `instanceof` tests), an `any`."""
        return reflect(
            "reflect_apply",
            reflect(
                "reflect_get",
                reflect(
                    "reflect_get",
                    reflect(
                        "reflect_get",
                        graft(builder, builder.use("receiver_value")),
                        _string_literal(builder, builder.string("Object")),
                    ),
                    _string_literal(builder, builder.string("prototype")),
                ),
                _string_literal(builder, builder.string("isPrototypeOf")),
            ),
            reflect(
                "reflect_get",
                reflect(
                    "reflect_get",
                    graft(builder, builder.use("receiver_value")),
                    _string_literal(builder, signature_call("interface")),
                ),
                _string_literal(builder, builder.string("prototype")),
            ),
            graft(builder, builder.use("arguments_value")),
        )

    callable_type(
        builder,
        out,
        "member_hook",
        builder.concatenate(builder.string("webidl_js hook "), target_builder.inner_field(builder, "name")),
        [
            entry("signature", builder.field(builder.use("webidl"), "idl_signature_type")),
            entry("dynamic", _dynamic_type(builder)),
            entry("return_type", eval_type(builder)),
            entry("name", target_builder.string_type(builder)),
        ],
        lambda other: builder.equal(
            target_builder.inner_field(builder, "name"),
            target_builder.aspect_call(builder, xx(builder), other, "member_hook_interface", "name"),
        ),
        "generator_binding",
        [
            *_generator_lets(builder),
            builder.let("kind", signature_call("kind")),
            # the receiver: the handle's object, or the interface's constructor
            builder.let(
                "receiver",
                builder.if_else(
                    signature_call("self"),
                    _block(
                        builder,
                        _take(builder, "self_handle", target_builder.fail_return(builder)),
                        staged_in(
                            builder,
                            builder.call(
                                _staged_dynamic(builder, "handle_get"), graft(builder, builder.use("self_handle"))
                            ),
                        ),
                    ),
                    builder.if_else(
                        variant_is(builder, builder.use("kind"), "ctor"),
                        staged_in(
                            builder,
                            reflect(
                                "reflect_get",
                                _staged_dynamic(builder, "global_this"),
                                _string_literal(builder, signature_call("interface")),
                            ),
                        ),
                        staged_in(builder, _staged_dynamic(builder, "global_this")),
                    ),
                ),
            ),
            _emit(builder, builder.use("receiver")),
            builder.let("receiver_value", _value_without_code(builder, builder.use("receiver"))),
            *_argument_items(builder, signature_call("args")),
            # the arguments: a setter's one value; else the `any` array a `Reflect` call takes
            builder.let(
                "arguments",
                builder.if_else(
                    variant_is(builder, builder.use("kind"), "set"),
                    unwrap_code_value_method(
                        builder, builder.call_method(builder.use("items"), "get", builder.int_of(0))
                    ),
                    staged_in(
                        builder,
                        builder.module_builder.as_(
                            graft(builder, builder.use("tuple_arguments")),
                            builder.lower(builder.field(in_dynamic(builder), "any_array_type")),
                        ),
                    ),
                ),
            ),
            _emit(builder, builder.use("arguments")),
            builder.let("arguments_value", _value_without_code(builder, builder.use("arguments"))),
            builder.let(
                "result_option",
                builder.record(entry("value", builder.option_none(builder.module_builder.types_code_value()))),
            ),
            builder.if_only(
                variant_is(builder, builder.use("kind"), "op"),
                builder.module_builder.set(
                    builder.field(builder.use("result_option"), "value"),
                    builder.option_some(
                        builder.module_builder.types_code_value(),
                        staged_in(
                            builder,
                            reflect(
                                "reflect_apply",
                                reflect(
                                    "reflect_get",
                                    graft(builder, builder.use("receiver_value")),
                                    _string_literal(builder, _member_name(builder, signature)),
                                ),
                                graft(builder, builder.use("receiver_value")),
                                graft(builder, builder.use("arguments_value")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                variant_is(builder, builder.use("kind"), "get"),
                builder.module_builder.set(
                    builder.field(builder.use("result_option"), "value"),
                    builder.option_some(
                        builder.module_builder.types_code_value(),
                        staged_in(
                            builder,
                            reflect(
                                "reflect_get",
                                graft(builder, builder.use("receiver_value")),
                                _string_literal(builder, _member_name(builder, signature)),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                variant_is(builder, builder.use("kind"), "set"),
                builder.sequence(
                    builder.let(
                        "set_result",
                        staged_in(
                            builder,
                            builder.sequence(
                                reflect(
                                    "reflect_set",
                                    graft(builder, builder.use("receiver_value")),
                                    _string_literal(builder, _member_name(builder, signature)),
                                    graft(builder, builder.use("arguments_value")),
                                ),
                                builder.sequence(),
                            ),
                        ),
                    ),
                    _emit(builder, builder.use("set_result")),
                ),
            ),
            builder.if_only(
                variant_is(builder, builder.use("kind"), "ctor"),
                builder.module_builder.set(
                    builder.field(builder.use("result_option"), "value"),
                    builder.option_some(
                        builder.module_builder.types_code_value(),
                        staged_in(
                            builder,
                            reflect(
                                "reflect_construct",
                                graft(builder, builder.use("receiver_value")),
                                graft(builder, builder.use("arguments_value")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                variant_is(builder, builder.use("kind"), "global"),
                builder.module_builder.set(
                    builder.field(builder.use("result_option"), "value"),
                    builder.option_some(builder.module_builder.types_code_value(), builder.use("receiver_value")),
                ),
            ),
            # a cast (the receiver is `globalThis`): the argument when the interface's prototype is on its prototype
            # chain (`Object.prototype.isPrototypeOf`, what `instanceof` tests), else null; a borrow cast: that test
            builder.if_only(
                variant_is(builder, builder.use("kind"), "cast"),
                builder.module_builder.set(
                    builder.field(builder.use("result_option"), "value"),
                    builder.option_some(
                        builder.module_builder.types_code_value(),
                        staged_in(
                            builder,
                            builder.if_else(
                                _any_cast(builder, is_prototype(), _staged_type(builder, "bool")),
                                builder.call(
                                    builder.field(graft(builder, builder.use("arguments_value")), "at"),
                                    builder.module_builder.as_(builder.number(0), _staged_type(builder, "number")),
                                ),
                                _nullish(builder, "null"),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                variant_is(builder, builder.use("kind"), "cast_ref"),
                builder.module_builder.set(
                    builder.field(builder.use("result_option"), "value"),
                    builder.option_some(builder.module_builder.types_code_value(), staged_in(builder, is_prototype())),
                ),
            ),
            builder.match_of(
                builder.field(builder.use("result_option"), "value"),
                "result",
                None,
                entry(
                    "none",
                    return_method(builder, ok_code_value(builder, code_value_no_value(builder, _codes(builder)))),
                ),
                entry(
                    "some",
                    builder.sequence(
                        _emit(builder, builder.use("result")),
                        builder.let("result_value", _value_without_code(builder, builder.use("result"))),
                        *_finish(
                            builder,
                            signature_call("return_kind"),
                            signature_call("return_out"),
                            builder.use("result_value"),
                        ),
                    ),
                ),
            ),
        ],
    )


def _callback_hook_generator(builder, out):
    """`callback_hook`: the body of a callback hook from its three parameters, the owned callback's `(call, object,
    destroy)` triple: the trampoline (`trampoline`, a generated function) and the wasm function at the call's table
    index to `handle_new_callback`, which binds the trampoline to the function and a cell holding the object pointer and
    makes the bound function a new handle owning the closure (its release marks the cell released, then calls the
    destroy on the object)."""
    callable_type(
        builder,
        out,
        "callback_hook",
        builder.concatenate(builder.string("webidl_js callback hook "), target_builder.inner_field(builder, "name")),
        [
            entry("dynamic", _dynamic_type(builder)),
            entry("trampoline", builder.module_builder.eval_value()),
            entry("table_type", eval_type(builder)),
            entry("name", target_builder.string_type(builder)),
        ],
        lambda other: builder.equal(
            target_builder.inner_field(builder, "name"),
            target_builder.aspect_call(builder, xx(builder), other, "callback_hook_interface", "name"),
        ),
        "generator_binding",
        [
            *_generator_lets(builder),
            # the parameters are all taken before any failure leaves: the errors of all of them are the hook's
            builder.let(
                "call_parameter",
                builder.call_method(
                    builder.use("parameter_values"),
                    "get",
                    target_builder.index_key(builder, builder.field(builder.use("parameter_index"), "value")),
                ),
            ),
            builder.increment(builder.field(builder.use("parameter_index"), "value")),
            builder.let(
                "object_parameter",
                builder.call_method(
                    builder.use("parameter_values"),
                    "get",
                    target_builder.index_key(builder, builder.field(builder.use("parameter_index"), "value")),
                ),
            ),
            builder.increment(builder.field(builder.use("parameter_index"), "value")),
            builder.let(
                "destroy_parameter",
                builder.call_method(
                    builder.use("parameter_values"),
                    "get",
                    target_builder.index_key(builder, builder.field(builder.use("parameter_index"), "value")),
                ),
            ),
            builder.increment(builder.field(builder.use("parameter_index"), "value")),
            *target_builder.deferred_method(
                builder,
                target_builder.code_value_type(builder),
                ("call", builder.use("call_parameter")),
                ("object", builder.use("object_parameter")),
                ("destroy", builder.use("destroy_parameter")),
                collector="__callback_hook_collector",
            ),
            builder.let(
                "callback",
                staged_in(
                    builder,
                    builder.call(
                        _staged_dynamic(builder, "handle_new_callback"),
                        builder.tuple(
                            _as_any(builder, builder.lower(target_builder.inner_field(builder, "trampoline"))),
                            _as_any(
                                builder,
                                builder.call(
                                    builder.field(
                                        _any_cast(
                                            builder,
                                            _as_any(builder, _staged_dynamic(builder, "table")),
                                            builder.lower(target_builder.inner_field(builder, "table_type")),
                                        ),
                                        "get",
                                    ),
                                    graft(builder, builder.use("call")),
                                ),
                            ),
                            graft(builder, builder.use("destroy")),
                            graft(builder, builder.use("object")),
                        ),
                    ),
                ),
            ),
            _emit(builder, builder.use("callback")),
            return_method(
                builder,
                ok_code_value(
                    builder, code_value_of(builder, _codes(builder), code_value_value(builder, builder.use("callback")))
                ),
            ),
        ],
    )


def _trampoline_generator(builder, out):
    """`callback_trampoline`: the body of a callback trampoline from its parameters, the wasm function `wasm_function`,
    the callback's cell (`cell`: its object pointer, read by `callback_object`, which throws a JS Error once the handle
    is released) and the callback's JS arguments: each argument converted to what the wasm function takes (a handle or a
    string as a new handle, a bool as 0/1, a number as a bigint; an optional or nullable one as its presence flag then
    the value or its zero), the function applied (`Reflect.apply`, its result an `any`), the result converted back
    (`callback_return`: nothing, a bool, a number from the bigint, the number)."""
    signature = target_builder.inner_field(builder, "signature")

    def signature_call(field):
        return builder.call_method(signature, field, builder.tuple())

    def zero(kind):
        return builder.if_else(
            builder.lower(variant_is(builder, kind, "i64", "u64")),
            _as_any(builder, builder.module_builder.as_(builder.number(0), _staged_type(builder, "bigint"))),
            _as_any(builder, builder.module_builder.as_(builder.number(0), _staged_type(builder, "number"))),
        )

    def convert(kind, value):
        """The JS value `value` (its own type) as what the wasm function takes, an `any` (a handle the signature types
        as an interface checked to be one first: `callback_argument`, `interface_name` the argument's interface or "").
        """
        return builder.if_else(
            builder.lower(variant_is(builder, kind, "handle", "str")),
            _as_any(
                builder,
                builder.call(
                    _staged_dynamic(builder, "handle_new"),
                    builder.if_else(
                        builder.lower(builder.not_(builder.equal(builder.use("interface_name"), builder.string("")))),
                        builder.call(
                            _staged_dynamic(builder, "callback_argument"),
                            builder.tuple(
                                _as_any(builder, value), _string_literal(builder, builder.use("interface_name"))
                            ),
                        ),
                        _as_any(builder, value),
                    ),
                ),
            ),
            builder.if_else(
                builder.lower(variant_is(builder, kind, "bool")),
                _as_any(
                    builder,
                    builder.if_else(
                        value,
                        builder.module_builder.as_(builder.number(1), _staged_type(builder, "number")),
                        builder.module_builder.as_(builder.number(0), _staged_type(builder, "number")),
                    ),
                ),
                builder.if_else(
                    builder.lower(variant_is(builder, kind, "i64", "u64")),
                    _as_any(builder, builder.call(builder.field(value, "trunc"), _staged_type(builder, "bigint"))),
                    _as_any(builder, value),
                ),
            ),
        )

    callable_type(
        builder,
        out,
        "callback_trampoline",
        builder.concatenate(
            builder.string("webidl_js callback trampoline "), target_builder.inner_field(builder, "name")
        ),
        [
            entry("signature", builder.field(builder.use("webidl"), "idl_signature_type")),
            entry("dynamic", _dynamic_type(builder)),
            entry("name", target_builder.string_type(builder)),
        ],
        lambda other: builder.equal(
            target_builder.inner_field(builder, "name"),
            target_builder.aspect_call(builder, xx(builder), other, "callback_trampoline_interface", "name"),
        ),
        "generator_binding",
        [
            *_generator_lets(builder),
            *_take(builder, "wasm_function", target_builder.fail_return(builder)),
            *_take(builder, "cell", target_builder.fail_return(builder)),
            builder.let(
                "items",
                builder.list_new(
                    builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value())
                ),
            ),
            # the object pointer out of the callback's cell (`callback_object` panics once the handle is released)
            push(
                builder,
                builder.use("items"),
                ok_code_value(
                    builder,
                    staged_in(
                        builder,
                        _as_any(
                            builder,
                            builder.call(
                                _staged_dynamic(builder, "callback_object"), graft(builder, builder.use("cell"))
                            ),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                signature_call("callback_arguments"),
                "callback_parameter",
                builder.sequence(
                    builder.let(
                        "callback_kind", builder.call_method(builder.use("callback_parameter"), "kind", builder.tuple())
                    ),
                    builder.let(
                        "optional", builder.call_method(builder.use("callback_parameter"), "optional", builder.tuple())
                    ),
                    builder.let(
                        "nullable", builder.call_method(builder.use("callback_parameter"), "nullable", builder.tuple())
                    ),
                    builder.let("absent_able", or_bool(builder, builder.use("optional"), builder.use("nullable"))),
                    builder.let(
                        "interface_name",
                        builder.match_of(
                            builder.call_method(builder.use("callback_parameter"), "interface", builder.tuple()),
                            "__interface_name",
                            None,
                            entry("some", builder.use("__interface_name")),
                            entry("none", builder.string_constant("")),
                        ),
                    ),
                    *_take(builder, "argument_value", target_builder.fail_return(builder)),
                    # the presence flags: by the nullish member the value holds
                    builder.if_only(
                        builder.use("optional"),
                        push(
                            builder,
                            builder.use("items"),
                            ok_code_value(
                                builder,
                                staged_in(
                                    builder,
                                    builder.match_of(
                                        graft(builder, builder.use("argument_value")),
                                        "value",
                                        _as_any(
                                            builder,
                                            builder.module_builder.as_(
                                                builder.number(1), _staged_type(builder, "number")
                                            ),
                                        ),
                                        entry(
                                            "undefined",
                                            _as_any(
                                                builder,
                                                builder.module_builder.as_(
                                                    builder.number(0), _staged_type(builder, "number")
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.use("nullable"),
                        push(
                            builder,
                            builder.use("items"),
                            ok_code_value(
                                builder,
                                staged_in(
                                    builder,
                                    builder.match_of(
                                        graft(builder, builder.use("argument_value")),
                                        "value",
                                        _as_any(
                                            builder,
                                            builder.module_builder.as_(
                                                builder.number(1), _staged_type(builder, "number")
                                            ),
                                        ),
                                        entry(
                                            "null",
                                            _as_any(
                                                builder,
                                                builder.module_builder.as_(
                                                    builder.number(0), _staged_type(builder, "number")
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    push(
                        builder,
                        builder.use("items"),
                        ok_code_value(
                            builder,
                            builder.if_else(
                                builder.use("absent_able"),
                                staged_in(
                                    builder,
                                    builder.match_of(
                                        graft(builder, builder.use("argument_value")),
                                        "value",
                                        zero(builder.use("callback_kind")),
                                        entry("value", convert(builder.use("callback_kind"), builder.use("value"))),
                                    ),
                                ),
                                staged_in(
                                    builder,
                                    convert(
                                        builder.use("callback_kind"), graft(builder, builder.use("argument_value"))
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("tuple_arguments", _tuple_code_value(builder, builder.use("items"))),
            builder.let(
                "result",
                staged_in(
                    builder,
                    builder.call(
                        _staged_dynamic(builder, "reflect_apply"),
                        builder.tuple(
                            _as_any(builder, graft(builder, builder.use("wasm_function"))),
                            _nullish(builder, "undefined"),
                            builder.module_builder.as_(
                                graft(builder, builder.use("tuple_arguments")),
                                builder.lower(builder.field(in_dynamic(builder), "any_array_type")),
                            ),
                        ),
                    ),
                ),
            ),
            _emit(builder, builder.use("result")),
            builder.let("result_value", _value_without_code(builder, builder.use("result"))),
            builder.let("callback_result_kind", signature_call("callback_return")),
            builder.let(
                "converted_result",
                builder.if_else(
                    variant_is(builder, builder.use("callback_result_kind"), "void"),
                    builder.option_none(builder.module_builder.types_code_value()),
                    builder.option_some(
                        builder.module_builder.types_code_value(),
                        builder.if_else(
                            variant_is(builder, builder.use("callback_result_kind"), "bool"),
                            staged_in(
                                builder,
                                builder.module_builder.operator_ne(
                                    _any_cast(
                                        builder,
                                        graft(builder, builder.use("result_value")),
                                        _staged_type(builder, "number"),
                                    ),
                                    builder.number(0),
                                ),
                            ),
                            builder.if_else(
                                variant_is(builder, builder.use("callback_result_kind"), "i64", "u64"),
                                staged_in(
                                    builder,
                                    builder.call(
                                        builder.field(
                                            _any_cast(
                                                builder,
                                                graft(builder, builder.use("result_value")),
                                                _staged_type(builder, "bigint"),
                                            ),
                                            "to_float",
                                        ),
                                        _staged_type(builder, "number"),
                                    ),
                                ),
                                staged_in(
                                    builder,
                                    _any_cast(
                                        builder,
                                        graft(builder, builder.use("result_value")),
                                        _staged_type(builder, "number"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    builder.match_of(
                        builder.use("converted_result"),
                        "converted_value",
                        None,
                        entry("none", code_value_no_value(builder, _codes(builder))),
                        entry(
                            "some",
                            _block(
                                builder,
                                [_emit(builder, builder.use("converted_value"))],
                                code_value_of(
                                    builder, _codes(builder), code_value_value(builder, builder.use("converted_value"))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ],
    )


# ---- `define` -----------------------------------------------------------------------------------------------------


def _js_types(builder, kind, side):
    """The js type an abi kind is at the wasm boundary (`side` "wasm": a wasm parameter or result as the js engine
    passes it: numbers, bigints for 64-bit integers) or in JS (`side` "js": what a callback receives or returns: a
    handle or string as `any`, a bool, a bigint, a number). A host expression over the kind value `kind`.
    """
    big = variant_is(builder, kind, "i64", "u64")

    def js_type(name):
        return builder.module_builder.as_(builder.use(name + "_type"), eval_type(builder))

    if side == "wasm":
        return builder.if_else(
            variant_is(builder, kind, "void"),
            js_type("void"),
            builder.if_else(big, js_type("bigint"), js_type("number")),
        )
    return builder.if_else(
        variant_is(builder, kind, "void"),
        js_type("void"),
        builder.if_else(
            variant_is(builder, kind, "handle", "str"),
            js_type("any"),
            builder.if_else(
                variant_is(builder, kind, "bool"),
                js_type("bool"),
                builder.if_else(big, js_type("bigint"), js_type("number")),
            ),
        ),
    )


def _absent_able_type(builder, base, optional, nullable):
    """The JS type of a callback argument that may be absent: a union of its type with `undefined` (optional) and
    `null` (nullable); the members are named `value`, `undefined`, `null` (the trampoline matches on them).
    """

    def union(*pairs):
        return js_constant_call(
            builder,
            "host_union",
            builder.entry(
                "variants",
                builder.list_new(
                    builder.record(
                        builder.entry("key", builder.module_builder.types_constkey()),
                        builder.entry("type", eval_type(builder)),
                    ),
                    *[
                        builder.record(
                            builder.entry(
                                "key",
                                builder.module_builder.as_(
                                    builder.string(key), builder.module_builder.types_constkey()
                                ),
                            ),
                            builder.entry("type", type_),
                        )
                        for key, type_ in pairs
                    ],
                ),
            ),
        )

    undefined_variant, null_variant = ("undefined", builder.use("undefined_type")), ("null", builder.use("null_type"))
    return builder.if_else(
        and_bool(builder, optional, nullable),
        union(("value", base), undefined_variant, null_variant),
        builder.if_else(
            optional,
            union(("value", base), undefined_variant),
            builder.if_else(
                nullable, union(("value", base), null_variant), builder.module_builder.as_(base, eval_type(builder))
            ),
        ),
    )


def _hook_params(builder):
    """Host statements binding `parameter_names` (names) and `parameter_types` (wasm-side js types) of a member hook's
    parameters: the receiver's handle, then per argument its presence flags and the value (a string or buffer: pointer
    and length)."""
    return [
        builder.let("parameter_names", builder.list_new(builder.module_builder.types_string())),
        builder.let("parameter_types", builder.list_new(eval_type(builder))),
        builder.if_only(
            _signature(builder, "self"),
            builder.sequence(
                builder.push(builder.use("parameter_names"), builder.string_constant("self")),
                builder.push(builder.use("parameter_types"), builder.use("number_type")),
            ),
        ),
        builder.let("index", builder.record(builder.entry("value", builder.int_of(0)))),
        builder.foreach(
            _signature(builder, "args"),
            "signature_argument",
            builder.sequence(
                builder.let(
                    "index_text", target_builder.to_string(builder, builder.field(builder.use("index"), "value"))
                ),
                builder.increment(builder.field(builder.use("index"), "value")),
                builder.let(
                    "argument_kind", builder.call_method(builder.use("signature_argument"), "kind", builder.tuple())
                ),
                *[
                    builder.if_only(
                        builder.call_method(builder.use("signature_argument"), flag, builder.tuple()),
                        builder.sequence(
                            builder.push(
                                builder.use("parameter_names"),
                                builder.concatenate(builder.string(prefix), builder.use("index_text")),
                            ),
                            builder.push(builder.use("parameter_types"), builder.use("number_type")),
                        ),
                    )
                    for flag, prefix in [("optional", "optional_"), ("nullable", "nullable_")]
                ],
                builder.if_else(
                    variant_is(builder, builder.use("argument_kind"), "str", "buf"),
                    builder.sequence(
                        builder.push(
                            builder.use("parameter_names"),
                            builder.concatenate(
                                builder.string("argument_"), builder.use("index_text"), builder.string("_pointer")
                            ),
                        ),
                        builder.push(builder.use("parameter_types"), builder.use("number_type")),
                        builder.push(
                            builder.use("parameter_names"),
                            builder.concatenate(
                                builder.string("argument_"), builder.use("index_text"), builder.string("_length")
                            ),
                        ),
                        builder.push(builder.use("parameter_types"), builder.use("number_type")),
                    ),
                    builder.sequence(
                        builder.push(
                            builder.use("parameter_names"),
                            builder.concatenate(builder.string("argument_"), builder.use("index_text")),
                        ),
                        builder.push(
                            builder.use("parameter_types"), _js_types(builder, builder.use("argument_kind"), "wasm")
                        ),
                    ),
                ),
            ),
        ),
    ]


def _hook_return_type(builder):
    """Host statements binding `return_type`, the hook's return type: the wasm-side type of the result kind, in a pair
    array (the tag, then the value) for a nullable result."""
    result_kind = _signature(builder, "return_kind")
    return [
        builder.let("result_base_type", _js_types(builder, result_kind, "wasm")),
        builder.let(
            "return_type",
            builder.if_else(
                _signature(builder, "return_out"),
                builder.if_else(
                    variant_is(builder, result_kind, "i64", "u64"),
                    builder.module_builder.as_(
                        js_constant_call(
                            builder,
                            "array",
                            builder.entry(
                                "element",
                                js_constant_call(
                                    builder,
                                    "union",
                                    builder.entry("number", builder.use("number_type")),
                                    builder.entry("bigint", builder.use("bigint_type")),
                                ),
                            ),
                        ),
                        eval_type(builder),
                    ),
                    builder.module_builder.as_(
                        js_constant_call(builder, "array", builder.entry("element", builder.use("number_type"))),
                        eval_type(builder),
                    ),
                ),
                builder.if_else(
                    variant_is(builder, result_kind, "handle", "str", "bool"),
                    builder.module_builder.as_(builder.use("number_type"), eval_type(builder)),
                    builder.use("result_base_type"),
                ),
            ),
        ),
    ]


def _generated_function(builder, name, parameters, type_, generator_object):
    """A generated function in the module `js_module`: `generator_object` (a generator type object) called with the
    parameters."""
    return js_constant_call(
        builder,
        "generated_function",
        builder.entry("module", builder.use("js_module")),
        builder.entry("name", name),
        builder.entry("parameters", parameters),
        builder.entry("type", type_),
        builder.entry("loc", _some_loc(builder)),
        builder.entry(
            "gen",
            builder.call(
                builder.eval_builtin("value_empty"), builder.module_builder.as_(generator_object, eval_type(builder))
            ),
        ),
    )


def _define_statements(builder):
    """The host statements of `define({module, name, dynamic})`."""
    statements = []
    statements.append(builder.let("js_module", builder.field(builder.use("arg"), "module")))
    for name in [
        "any",
        "number",
        "bigint",
        "bool",
        "string",
        "void",
        "null",
        "undefined",
    ]:
        statements.append(builder.let(name + "_type", _js_field(builder, name)))
    number, string = builder.use("number_type"), builder.use("string_type")
    throws = string
    throws_option = builder.option_some(eval_type(builder), string)
    # `release` is not a spec member: it frees the handle table slot.
    statements.append(
        builder.if_only(
            builder.equal(builder.field(builder.use("arg"), "name"), builder.string("release")),
            return_method(
                builder,
                _function(
                    builder,
                    "import_release",
                    ["handle"],
                    _function_type(builder, [number], builder.use("void_type"), throws),
                    builder.call(builder.lower(_dynamic_field(builder, "handle_free")), builder.use("handle")),
                ),
            ),
        )
    )
    for name, parameters, parameter_types, return_type, body_ in _intrinsic_definitions(builder):
        statements.append(
            builder.if_only(
                builder.equal(builder.field(builder.use("arg"), "name"), builder.string(name)),
                return_method(
                    builder,
                    _function(
                        builder,
                        "import_" + name,
                        parameters,
                        _function_type(builder, parameter_types, return_type, throws),
                        body_,
                    ),
                ),
            )
        )
    statements.append(
        builder.let(
            "signature",
            builder.call(
                builder.lower(builder.field(builder.use("webidl"), "signature_name")),
                builder.record(
                    builder.entry("table", builder.lower(builder.field(builder.use("webidl"), "spec"))),
                    builder.entry("name", builder.field(builder.use("arg"), "name")),
                ),
            ),
        )
    )
    statements.append(
        builder.if_only(
            builder.not_(_signature(builder, "ok")),
            builder.module_builder.panic(
                builder.concatenate(builder.string("webidl_js: "), _signature(builder, "error"))
            ),
        )
    )
    statements.append(builder.let("kind", _signature(builder, "kind")))
    statements.append(
        builder.let(
            "function_name", builder.concatenate(builder.string("import_"), builder.field(builder.use("arg"), "name"))
        )
    )
    # A callback hook: the trampoline over the callback's signature (the wasm function and the callback's cell
    # first), the table's `get` typed with the wasm function's type, then the hook over the triple.
    callback_statements = []
    callback_statements.append(
        builder.let(
            "callback_parameters",
            builder.list_new(
                builder.module_builder.types_string(), builder.string("wasm_function"), builder.string("cell")
            ),
        )
    )
    callback_statements.append(builder.let("callback_types", builder.list_new(eval_type(builder))))
    callback_statements.append(builder.let("wasm_types", builder.list_new(eval_type(builder), number)))
    callback_statements.append(builder.let("js_types", builder.list_new(eval_type(builder))))
    callback_statements.append(builder.let("callback_index", builder.record(builder.entry("value", builder.int_of(0)))))
    callback_statements.append(
        builder.foreach(
            _signature(builder, "callback_arguments"),
            "callback_parameter",
            builder.sequence(
                builder.let(
                    "callback_kind", builder.call_method(builder.use("callback_parameter"), "kind", builder.tuple())
                ),
                builder.let(
                    "optional", builder.call_method(builder.use("callback_parameter"), "optional", builder.tuple())
                ),
                builder.let(
                    "nullable", builder.call_method(builder.use("callback_parameter"), "nullable", builder.tuple())
                ),
                builder.if_only(
                    variant_is(builder, builder.use("callback_kind"), "buf"),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("webidl_js: buffer callback arguments are not supported: "),
                            builder.field(builder.use("arg"), "name"),
                        )
                    ),
                ),
                builder.push(
                    builder.use("callback_parameters"),
                    builder.concatenate(
                        builder.string("argument_"),
                        target_builder.to_string(builder, builder.field(builder.use("callback_index"), "value")),
                    ),
                ),
                builder.increment(builder.field(builder.use("callback_index"), "value")),
                *[
                    builder.if_only(builder.use(flag), builder.push(builder.use("wasm_types"), number))
                    for flag in ["optional", "nullable"]
                ],
                builder.push(builder.use("wasm_types"), _js_types(builder, builder.use("callback_kind"), "wasm")),
                builder.let("js_type", _js_types(builder, builder.use("callback_kind"), "js")),
                builder.push(
                    builder.use("js_types"),
                    _absent_able_type(
                        builder, builder.use("js_type"), builder.use("optional"), builder.use("nullable")
                    ),
                ),
            ),
        )
    )
    callback_statements.append(builder.let("callback_result_kind", _signature(builder, "callback_return")))
    callback_statements.append(
        builder.if_only(
            variant_is(builder, builder.use("callback_result_kind"), "handle", "str", "buf"),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("webidl_js: callback result kind is not supported: "),
                    builder.field(builder.use("arg"), "name"),
                )
            ),
        )
    )
    callback_statements.append(
        builder.let(
            "callback_function_type",
            _host_function_type(
                builder,
                builder.use("wasm_types"),
                _js_types(builder, builder.use("callback_result_kind"), "wasm"),
                builder.option_none(eval_type(builder)),
            ),
        )
    )
    callback_statements.append(
        builder.let(
            "callback_return_type",
            builder.if_else(
                variant_is(builder, builder.use("callback_result_kind"), "i64", "u64"),
                builder.module_builder.as_(number, eval_type(builder)),
                _js_types(builder, builder.use("callback_result_kind"), "js"),
            ),
        )
    )
    callback_statements.append(
        builder.let(
            "callback_type",
            _host_function_type(
                builder,
                builder.use("js_types"),
                builder.use("callback_return_type"),
                builder.option_none(eval_type(builder)),
            ),
        )
    )
    callback_statements.append(
        builder.let(
            "trampoline_types",
            builder.list_new(
                eval_type(builder),
                builder.use("callback_function_type"),
                builder.field(builder.field(builder.use("arg"), "dynamic"), "number_array_type"),
            ),
        )
    )
    callback_statements.append(
        builder.foreach(
            builder.use("js_types"), "js_type", builder.push(builder.use("trampoline_types"), builder.use("js_type"))
        )
    )
    # the trampoline throws a TypeError for an argument that is not its interface (`callback_argument`)
    callback_statements.append(
        builder.let(
            "trampoline_type",
            _host_function_type(
                builder,
                builder.use("trampoline_types"),
                builder.use("callback_return_type"),
                builder.option_some(
                    eval_type(builder), builder.field(builder.field(builder.use("arg"), "dynamic"), "type_error_type")
                ),
            ),
        )
    )
    callback_statements.append(
        builder.let(
            "trampoline",
            _generated_function(
                builder,
                builder.concatenate(builder.string("callback_"), builder.field(builder.use("arg"), "name")),
                builder.use("callback_parameters"),
                builder.use("trampoline_type"),
                target_builder.construct(
                    builder,
                    "callback_trampoline",
                    builder.entry("signature", builder.use("signature")),
                    builder.entry("dynamic", builder.field(builder.use("arg"), "dynamic")),
                    builder.entry("name", builder.field(builder.use("arg"), "name")),
                ),
            ),
        )
    )
    # the table viewed with `get` typed by this hook's function type: an object type of its own (object types are
    # identified by their name: one per hook)
    callback_statements.append(
        builder.let(
            "table_type",
            js_constant_call(
                builder,
                "host_object",
                builder.entry(
                    "name",
                    builder.concatenate(
                        builder.string("WebAssembly.Table/"), builder.field(builder.use("arg"), "name")
                    ),
                ),
            ),
        )
    )
    callback_statements.append(
        _members(
            builder,
            builder.use("table_type"),
            [],
            [
                (
                    "get",
                    _host_function_type(
                        builder,
                        builder.list_new(eval_type(builder), number),
                        builder.use("callback_function_type"),
                        builder.option_none(eval_type(builder)),
                    ),
                )
            ],
        )
    )
    callback_statements.append(
        return_method(
            builder,
            _generated_function(
                builder,
                builder.use("function_name"),
                builder.list_new(
                    builder.module_builder.types_string(),
                    builder.string("call"),
                    builder.string("object"),
                    builder.string("destroy"),
                ),
                _function_type(builder, [number, number, number], number, throws),
                target_builder.construct(
                    builder,
                    "callback_hook",
                    builder.entry("dynamic", builder.field(builder.use("arg"), "dynamic")),
                    builder.entry("trampoline", builder.use("trampoline")),
                    builder.entry("table_type", builder.use("table_type")),
                    builder.entry("name", builder.field(builder.use("arg"), "name")),
                ),
            ),
        )
    )
    statements.append(
        builder.if_only(variant_is(builder, builder.use("kind"), "callback"), builder.sequence(*callback_statements))
    )
    # A member hook.
    statements += _hook_params(builder)
    statements += _hook_return_type(builder)
    statements.append(
        builder.return_(
            _generated_function(
                builder,
                builder.use("function_name"),
                builder.use("parameter_names"),
                _host_function_type(builder, builder.use("parameter_types"), builder.use("return_type"), throws_option),
                target_builder.construct(
                    builder,
                    "member_hook",
                    builder.entry("signature", builder.use("signature")),
                    builder.entry("dynamic", builder.field(builder.use("arg"), "dynamic")),
                    builder.entry("return_type", builder.use("return_type")),
                    builder.entry("name", builder.field(builder.use("arg"), "name")),
                ),
            )
        )
    )
    return statements


def module(builder):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js_es2020.atz")))
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl.atz")))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    define_empty_binding(builder, top, "generator_binding", "webidl_js generator binding")
    _hook_generator(builder, top)
    _callback_hook_generator(builder, top)
    _trampoline_generator(builder, top)

    top.append(builder.let("dynamic_definition", builder.define_function(builder.use("definer"), "dynamic")))
    top.append(
        builder.function_implementation(
            builder.use("dynamic_definition"),
            builder.record(builder.entry("module", builder.field(builder.use("js"), "module_type"))),
            builder.option_type_some(_dynamic_type(builder)),
            # a definition function: its statements' compile errors are thrown to the module's top level
            builder.module_builder.option_some_type(target_builder.errors_type(builder)),
            builder.stage(builder.module_builder.sequence(_dynamic_statements(builder))),
        )
    )
    top.append(builder.let("define_definition", builder.define_function(builder.use("definer"), "define")))
    top.append(
        builder.function_implementation(
            builder.use("define_definition"),
            builder.record(
                builder.entry("module", builder.field(builder.use("js"), "module_type")),
                builder.entry("name", builder.module_builder.types_string()),
                builder.entry("dynamic", _dynamic_type(builder)),
            ),
            builder.option_type_some(builder.module_builder.eval_value()),
            # a definition function: the member functions it compiles throw their compile errors to module code
            builder.module_builder.option_some_type(target_builder.errors_type(builder)),
            builder.stage(body(builder, *_define_statements(builder))),
        )
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                builder.entry("dynamic", builder.field(builder.use("dynamic_definition"), "func")),
                builder.entry("define", builder.field(builder.use("define_definition"), "func")),
                builder.entry("dynamic_type", _dynamic_type(builder)),
            )
        )
    )
    return top
