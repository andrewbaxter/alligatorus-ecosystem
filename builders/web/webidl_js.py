"""webidl-js.atz: the JS side of WebIDL bindings, built on the js target (js-es2020.atz): the runtime (a handle table
with a free list, string and byte views over the wasm memory, the variables `instance` and `table` the loader
assigns: the wasm instance and its function table, whose export name is the target's) and, per webidl import of a wasm
module, the function implementing it. `runtime({mod})` declares the runtime in the js module and yields its values and
types (`rt_t`); `define({mod, name, rt})` yields the function (a declared value, `js.gen_fn`'s) for the import `name`:
`release` (frees a handle), an intrinsic (webidl.atz's `INTRINSICS`), or a spec member by its signature
(`webidl.sig_name`).

A member hook's body depends on the signature (how many parameters, what each converts to), so it is not a staged
expression but a generator (`wjhook`, a callable type): called by `js.gen_fn` with the parameters as one tuple code
value, it composes the body from fixed-shape staged pieces with the dynamic parts grafted in (the argument list is a
tuple code value the target builds from a host list, converted to an `any` array). The receiver and the member are
reached through `Reflect` (`get`, `set`, `apply`, `construct`) on `any` values: the spec is the type information, the
glue only converts at the boundary (a handle to its table entry, pointer and length to a string or a byte view, a
flag and a value to a nullable or optional argument, a result to a handle, a number or a bigint). A callback hook
(`wjcbhook`) takes the owned callback's `(call, object, destroy)` triple, resolves the wasm function in the table and
binds a typed trampoline (`wjtramp`, another generated function) to it and to a cell holding the object pointer with
`Function.prototype.bind.call`, so the JS side holds a plain function without the glue needing closures; the handle's
slot keeps the destroy and the cell, and releasing the handle marks the cell released and calls the destroy (the
handle owns the closure). The JS function may outlive its handle (a listener never removed): called after the
release, the trampoline reads the released cell and throws a JS Error (`js.panic`'s `Panic$`) instead of reaching
the destroyed closure. A handle argument the signature types as an interface (a typed listener's event) is checked
first (`cb_arg`: the interface's prototype on its chain): any other value, e.g. a synthetic `dispatchEvent` of a plain
`Event` under `pointerdown`, throws a TypeError and the call never reaches wasm.
"""

from .. import target_mb as tm

from ..core import errs, values
from ..eco_mb import entry
from ..target_mb import (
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

# The runtime's values (`js.func_fn`/`var_fn`/`global_fn` results: declared values) and types a hook refers to.
DYNAMIC_VALUES = [
    "h_new",
    "h_new_cb",
    "cb_obj",
    "cb_arg",
    "h_get",
    "h_free",
    "str",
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
DYNAMIC_TYPES = ["instance_t", "exports_t", "anys_t", "numbers_t", "typeerror_t"]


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
        "h_fn",
        builder.entry("params", parameters),
        builder.entry("ret", return_type),
        builder.entry("throws", throws),
    )


def _object_type(builder, name):
    """A nominal object type named `name` (a constant); object types are identified by their name."""
    return js_constant_call(builder, "object", builder.entry("name", builder.string(name)))


def member_type(builder):
    return builder.record(
        builder.entry("name", builder.module_builder.types_string()), builder.entry("ty", eval_type(builder))
    )


def members_of(builder, pairs):
    """A host list of `{name, ty}` from `(name, type)` pairs (names are host strings)."""
    return builder.list_new(
        member_type(builder),
        *[
            builder.record(builder.entry("name", builder.string(name)), builder.entry("ty", type_))
            for name, type_ in pairs
        ],
    )


def host_members(builder, object_type, fields, methods):
    """The members `fields`/`methods` (pairs) declared on the object type `obj` (`js.h_members`: the types may be
    computed)."""
    return js_constant_call(
        builder,
        "h_members",
        builder.entry("object", object_type),
        builder.entry("fields", members_of(builder, fields)),
        builder.entry("methods", members_of(builder, methods)),
    )


def _members(builder, object_type, fields, methods):
    return host_members(builder, object_type, fields, methods)


def _global(builder, name, type_):
    return js_constant_call(
        builder, "global_fn", builder.entry("name", builder.string(name)), builder.entry("ty", type_)
    )


def _variable(builder, name, type_):
    return js_constant_call(
        builder,
        "var_fn",
        builder.entry("mod", builder.use("m")),
        builder.entry("name", builder.string(name)),
        builder.entry("ty", type_),
    )


def _function(builder, name, parameters, type_, body_):
    """A function compiled into the module `m` from the staged body `body_` (a js expression over the parameters)."""
    return js_constant_call(
        builder, "func_fn", *tm.function_definition_fields(builder, builder.use("m"), name, parameters, type_, body_)
    )


def _dynamic_type(builder):
    """What `runtime` yields: the runtime's declared values (lowering wrappers) and the nominal types other modules
    extend (`exports_t`: platform-browser.atz declares `_start` on it) or use."""
    return builder.record(
        *[builder.entry(name, builder.module_builder.eval_value()) for name in DYNAMIC_VALUES],
        *[builder.entry(name, eval_type(builder)) for name in DYNAMIC_TYPES],
    )


def _dynamic_field(builder, field):
    return builder.field(builder.field(builder.use("arg"), "rt"), field)


def _signature(builder, field):
    return builder.call_method(builder.use("sig"), field, builder.tuple())


def _some_loc(builder):
    """A location for a generated function: this module's (the glue has no source of its own)."""
    return builder.call(builder.eval_builtin("expr_loc"), builder.stage(builder.sequence()))


def _member_name(builder, signature):
    """The member a member hook names (`base`, the overload index split off); the other kinds never read one."""
    return builder.match_of(
        builder.call_method(signature, "base", builder.tuple()),
        "__b",
        None,
        builder.entry("some", builder.use("__b")),
        builder.entry(
            "none", builder.module_builder.panic(builder.string("webidl-js: a member hook without a member"))
        ),
    )


# ---- the runtime --------------------------------------------------------------------------------------------------


def _dynamic_statements(builder):
    """The host statements of `runtime({mod})`."""
    statements = []
    statements.append(builder.let("m", builder.field(builder.use("arg"), "mod")))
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
        statements.append(builder.let(name + "_t", _js_field(builder, name)))
    statements.append(builder.let("throw_v", _js_field(builder, "throw")))
    statements.append(builder.let("panic_v", _js_field(builder, "panic")))
    for name, js_name in [
        ("u8array_t", "Uint8Array"),
        ("buffer_t", "ArrayBuffer"),
        ("memory_t", "WebAssembly.Memory"),
        ("exports_t", "WebAssembly.Exports"),
        ("instance_t", "WebAssembly.Instance"),
        ("decoder_t", "TextDecoder"),
        ("encoder_t", "TextEncoder"),
        ("marker_t", "Object"),
        ("typeerror_t", "TypeError"),
    ]:
        statements.append(builder.let(name, _object_type(builder, js_name)))
    statements.append(
        builder.let("anys_t", js_constant_call(builder, "array", builder.entry("elem", builder.use("any_t"))))
    )
    statements.append(
        builder.let("numbers_t", js_constant_call(builder, "array", builder.entry("elem", builder.use("number_t"))))
    )
    # a callback's cell: one number, the object pointer its trampoline is called with, -1 once the handle is released
    statements.append(
        builder.let("cells_t", js_constant_call(builder, "array", builder.entry("elem", builder.use("numbers_t"))))
    )
    number, string, void = builder.use("number_t"), builder.use("string_t"), builder.use("void_t")
    for object_name, fields, methods in [
        ("u8array_t", [("length", number)], []),
        ("memory_t", [("buffer", builder.use("buffer_t"))], []),
        ("exports_t", [("memory", builder.use("memory_t"))], []),
        ("instance_t", [("exports", builder.use("exports_t"))], []),
        ("decoder_t", [], [("decode", _function_type(builder, [builder.use("u8array_t")], string))]),
        (
            "encoder_t",
            [],
            [
                ("encode", _function_type(builder, [string], builder.use("u8array_t"))),
                ("encodeInto", _function_type(builder, [string, builder.use("u8array_t")], builder.use("any_t"))),
            ],
        ),
    ]:
        statements.append(_members(builder, builder.use(object_name), fields, methods))
    # The function table viewed with `get` typed by a callback's destroy (`fn(object)`).
    statements.append(builder.let("dtable_t", _object_type(builder, "WebAssembly.Table/destroy")))
    statements.append(
        _members(
            builder,
            builder.use("dtable_t"),
            [],
            [("get", _function_type(builder, [number], _function_type(builder, [number], void)))],
        ),
    )
    # The module variables: the table of objects (handles index it), its free slots, per slot the table index of the
    # destroy its release calls (-1: none) and the callback's cell holding the object it is called on (a callback's
    # handle owns its closure: webidl-llvm.atz), the freed-slot marker, the wasm instance and its function table
    # (assigned by the loader once instantiated: the table's export name is the target's), the string coders.
    for binding_name, type_ in [
        ("handles", "anys_t"),
        ("free_handles", "numbers_t"),
        ("drop_fns", "numbers_t"),
        ("drop_cells", "cells_t"),
        ("freed", "any_t"),
        ("instance", "instance_t"),
        ("table", "any_t"),
        ("decoder", "decoder_t"),
        ("encoder", "encoder_t"),
    ]:
        statements.append(builder.let(binding_name, _variable(builder, binding_name, builder.use(type_))))
    for binding_name, js_name, parameters, return_type in [
        ("Anys", "Array", [], "anys_t"),
        ("Numbers", "Array", [], "numbers_t"),
        ("Cells", "Array", [], "cells_t"),
        ("Marker", "Object", [], "marker_t"),
        ("TextDecoder", "TextDecoder", [], "decoder_t"),
        ("TextEncoder", "TextEncoder", [], "encoder_t"),
        ("Uint8Array", "Uint8Array", ["buffer_t", "number_t", "number_t"], "u8array_t"),
        ("TypeError", "TypeError", ["string_t"], "typeerror_t"),
    ]:
        statements.append(
            builder.let(
                binding_name,
                _global(
                    builder,
                    js_name,
                    js_constant_call(
                        builder,
                        "ctor",
                        builder.entry(
                            "params", builder.tuple(*[builder.use(parameter_type) for parameter_type in parameters])
                        ),
                        builder.entry("ret", builder.use(return_type)),
                    ),
                ),
            )
        )
    any_ = builder.use("any_t")
    for binding_name, js_name, type_ in [
        ("String", "String", _function_type(builder, [number], string)),
        ("reflect_get", "Reflect.get", _function_type(builder, [any_, string], any_)),
        ("reflect_set", "Reflect.set", _function_type(builder, [any_, string, any_], builder.use("bool_t"))),
        ("reflect_apply", "Reflect.apply", _function_type(builder, [any_, any_, builder.use("anys_t")], any_)),
        (
            "reflect_construct",
            "Reflect.construct",
            _function_type(builder, [any_, builder.use("anys_t")], any_),
        ),
        ("global_this", "globalThis", any_),
        # a trampoline bound to its wasm function and its cell (`h_new_cb`)
        (
            "bind_cb",
            "Function.prototype.bind.call",
            _function_type(builder, [any_, builder.use("null_t"), any_, builder.use("numbers_t")], any_),
        ),
    ]:
        statements.append(builder.let(binding_name, _global(builder, js_name, type_)))

    def lowered(name):
        return builder.lower(builder.use(name))

    statements.append(
        tm.module_must(
            builder,
            builder.call_method(
                builder.use("m"),
                "run",
                builder.stage(
                    builder.sequence(
                        builder.module_builder.set(lowered("handles"), builder.call(lowered("Anys"), builder.tuple())),
                        builder.module_builder.set(
                            lowered("free_handles"), builder.call(lowered("Numbers"), builder.tuple())
                        ),
                        builder.module_builder.set(
                            lowered("drop_fns"), builder.call(lowered("Numbers"), builder.tuple())
                        ),
                        builder.module_builder.set(
                            lowered("drop_cells"), builder.call(lowered("Cells"), builder.tuple())
                        ),
                        # The marker a freed slot holds (distinct from every value a handle can hold, `undefined`
                        # included), so a use or a second free of a freed handle throws instead of reading a stale slot.
                        builder.module_builder.set(
                            lowered("freed"),
                            builder.module_builder.as_(
                                builder.call(lowered("Marker"), builder.tuple()), lowered("any_t")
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
        return builder.module_builder.as_(builder.string(text), lowered("string_t"))

    def not_live(what):
        """`h` is out of the table or freed: throw."""
        return builder.if_only(
            or_bool(
                builder,
                builder.module_builder.operator_ge(builder.use("h"), builder.field(lowered("handles"), "length")),
                builder.module_builder.operator_eq(
                    builder.call(builder.field(lowered("handles"), "at"), builder.use("h")), lowered("freed")
                ),
            ),
            builder.call(
                lowered("throw_v"),
                builder.module_builder.operator_add(
                    builder.module_builder.operator_add(
                        string_literal("webidl: handle "), builder.call(lowered("String"), builder.use("h"))
                    ),
                    string_literal(what),
                ),
            ),
        )

    throws = string
    statements.append(
        builder.let(
            "h_new",
            _function(
                builder,
                "h_new",
                ["o"],
                _function_type(builder, [any_], number),
                builder.module_builder.labeled(
                    "f",
                    builder.sequence(
                        builder.if_only(
                            builder.module_builder.operator_gt(
                                builder.field(lowered("free_handles"), "length"), builder.number(0)
                            ),
                            builder.sequence(
                                builder.let(
                                    "i",
                                    builder.call(builder.field(lowered("free_handles"), "pop"), builder.tuple()),
                                ),
                                builder.module_builder.set(
                                    builder.call(builder.field(lowered("handles"), "at"), builder.use("i")),
                                    builder.use("o"),
                                ),
                                builder.module_builder.set(
                                    builder.call(builder.field(lowered("drop_fns"), "at"), builder.use("i")),
                                    builder.number(-1),
                                ),
                                builder.module_builder.return_to("f", builder.use("i")),
                            ),
                        ),
                        builder.let("n", builder.field(lowered("handles"), "length")),
                        builder.sequence(
                            builder.call(builder.field(lowered("handles"), "push"), builder.use("o")),
                            builder.sequence(),
                        ),
                        builder.sequence(
                            builder.call(builder.field(lowered("drop_fns"), "push"), builder.number(-1)),
                            builder.sequence(),
                        ),
                        builder.sequence(
                            builder.call(
                                builder.field(lowered("drop_cells"), "push"),
                                builder.call(lowered("Numbers"), builder.tuple()),
                            ),
                            builder.sequence(),
                        ),
                        builder.module_builder.return_to("f", builder.use("n")),
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "h_get",
            _function(
                builder,
                "h_get",
                ["h"],
                _function_type(builder, [number], any_, throws),
                builder.module_builder.labeled(
                    "f",
                    builder.sequence(
                        not_live(" is not live"),
                        builder.module_builder.return_to(
                            "f", builder.call(builder.field(lowered("handles"), "at"), builder.use("h"))
                        ),
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "h_free",
            _function(
                builder,
                "h_free",
                ["h"],
                _function_type(builder, [number], void, throws),
                builder.sequence(
                    not_live(" freed twice"),
                    builder.let("d", builder.call(builder.field(lowered("drop_fns"), "at"), builder.use("h"))),
                    builder.module_builder.set(
                        builder.call(builder.field(lowered("handles"), "at"), builder.use("h")), lowered("freed")
                    ),
                    builder.module_builder.set(
                        builder.call(builder.field(lowered("drop_fns"), "at"), builder.use("h")), builder.number(-1)
                    ),
                    builder.sequence(
                        builder.call(builder.field(lowered("free_handles"), "push"), builder.use("h")),
                        builder.sequence(),
                    ),
                    # a callback's handle: its cell is marked released (the JS function, wherever it is still held,
                    # panics when called from then on), then its closure is destroyed, after the slot is free
                    builder.if_only(
                        builder.module_builder.operator_ge(builder.use("d"), builder.number(0)),
                        builder.sequence(
                            builder.let(
                                "c", builder.call(builder.field(lowered("drop_cells"), "at"), builder.use("h"))
                            ),
                            builder.let("o", builder.call(builder.field(builder.use("c"), "at"), builder.number(0))),
                            builder.module_builder.set(
                                builder.call(builder.field(builder.use("c"), "at"), builder.number(0)),
                                builder.number(-1),
                            ),
                            builder.call(
                                builder.call(
                                    builder.field(
                                        _any_cast(
                                            builder,
                                            builder.module_builder.as_(lowered("table"), lowered("any_t")),
                                            lowered("dtable_t"),
                                        ),
                                        "get",
                                    ),
                                    builder.use("d"),
                                ),
                                builder.use("o"),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "h_new_cb",
            _function(
                builder,
                "h_new_cb",
                ["t", "w", "d", "obj"],
                _function_type(builder, [any_, any_, number, number], number),
                builder.module_builder.labeled(
                    "fn",
                    builder.sequence(
                        builder.let("c", builder.call(lowered("Numbers"), builder.tuple())),
                        builder.sequence(
                            builder.call(builder.field(builder.use("c"), "push"), builder.use("obj")),
                            builder.sequence(),
                        ),
                        builder.let(
                            "h",
                            builder.call(
                                lowered("h_new"),
                                builder.call(
                                    lowered("bind_cb"),
                                    builder.tuple(
                                        builder.use("t"),
                                        builder.module_builder.as_(builder.tuple(), lowered("null_t")),
                                        builder.use("w"),
                                        builder.use("c"),
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.call(builder.field(lowered("drop_fns"), "at"), builder.use("h")), builder.use("d")
                        ),
                        builder.module_builder.set(
                            builder.call(builder.field(lowered("drop_cells"), "at"), builder.use("h")), builder.use("c")
                        ),
                        builder.module_builder.return_to("fn", builder.use("h")),
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "cb_obj",
            _function(
                builder,
                "cb_obj",
                ["c"],
                _function_type(builder, [builder.use("numbers_t")], number),
                builder.module_builder.labeled(
                    "fn",
                    builder.sequence(
                        builder.let("o", builder.call(builder.field(builder.use("c"), "at"), builder.number(0))),
                        # released: the closure is gone, the call never reaches wasm (a JS Error, `Panic$`)
                        builder.if_only(
                            builder.module_builder.operator_lt(builder.use("o"), builder.number(0)),
                            builder.call(
                                lowered("panic_v"),
                                string_literal("webidl: a callback called after its handle was released"),
                            ),
                        ),
                        builder.module_builder.return_to("fn", builder.use("o")),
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
                ["ptr", "len"],
                _function_type(builder, [number, number], builder.use("u8array_t")),
                builder.call(
                    lowered("Uint8Array"),
                    builder.tuple(
                        builder.field(lowered("instance"), "exports", "memory", "buffer"),
                        builder.use("ptr"),
                        builder.use("len"),
                    ),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "str",
            _function(
                builder,
                "str",
                ["ptr", "len"],
                _function_type(builder, [number, number], string),
                builder.call(
                    builder.field(lowered("decoder"), "decode"),
                    builder.call(lowered("bytes"), builder.tuple(builder.use("ptr"), builder.use("len"))),
                ),
            ),
        )
    )

    # A callback's handle argument typed as an interface (a listener's event: webidl.atz types it by the event's
    # static interface), `cb_arg(o, iface)`: the JS value `o` when it is one (the interface's prototype on its
    # prototype chain, what `instanceof` tests), else a TypeError thrown before the call reaches wasm (a synthetic
    # event dispatched under a type whose spec interface it does not implement).
    def prototype_of(base, name):
        return builder.call(
            lowered("reflect_get"),
            builder.tuple(builder.call(lowered("reflect_get"), builder.tuple(base, name)), string_literal("prototype")),
        )

    statements.append(
        builder.let(
            "cb_arg",
            _function(
                builder,
                "cb_arg",
                ["o", "iface"],
                _function_type(builder, [any_, string], any_, builder.use("typeerror_t")),
                builder.module_builder.labeled(
                    "fn",
                    builder.sequence(
                        builder.let("cargs", builder.call(lowered("Anys"), builder.tuple())),
                        builder.sequence(
                            builder.call(builder.field(builder.use("cargs"), "push"), builder.use("o")),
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
                                            prototype_of(lowered("global_this"), builder.use("iface")),
                                            builder.use("cargs"),
                                        ),
                                    ),
                                    lowered("bool_t"),
                                )
                            ),
                            builder.call(
                                lowered("throw_v"),
                                builder.call(
                                    lowered("TypeError"),
                                    builder.module_builder.operator_add(
                                        string_literal("webidl: a callback's argument is not a "), builder.use("iface")
                                    ),
                                ),
                            ),
                        ),
                        builder.module_builder.return_to("fn", builder.use("o")),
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
    """The intrinsics as fixed-shape functions: `(name, params, param types, ret, body)` over the runtime `rt`
    (lowered into the body as `R`) and the js types (`T`)."""

    def dynamic_value(name):
        return builder.lower(_dynamic_field(builder, name))

    def js_type(name):
        return builder.lower(builder.use(name + "_t"))

    def handle_get(handle):
        return builder.call(dynamic_value("h_get"), handle)

    def handle_new(value):
        return builder.call(dynamic_value("h_new"), value)

    def string_of(handle):
        return _any_cast(builder, handle_get(handle), js_type("string"))

    def sequence_of(handle):
        return _any_cast(builder, handle_get(handle), builder.lower(_dynamic_field(builder, "anys_t")))

    number = builder.use("number_t")
    void = builder.use("void_t")
    handle, index, pointer, length, x, y = (builder.use(n) for n in ["h", "i", "ptr", "len", "x", "y"])
    definitions = [
        ("handle_dup", ["h"], [number], number, handle_new(handle_get(handle))),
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
            "string_len",
            ["h"],
            [number],
            number,
            builder.field(builder.call(builder.field(dynamic_value("encoder"), "encode"), string_of(handle)), "length"),
        ),
        (
            "string_copy",
            ["h", "ptr", "len"],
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
        ("seq_len", ["h"], [number], number, builder.field(sequence_of(handle), "length")),
        (
            "seq_get",
            ["h", "i"],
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
    ), "webidl-js intrinsics differ from INTRINSICS"
    for name, parameters, _, _, _ in definitions:
        assert len(parameters) == sum(2 if kind == "str" else 1 for kind in INTRINSICS[name][0]), name
    return definitions


# ---- the generators: a hook's body from its parameters ------------------------------------------------------------


_BLOCKS = [0]


def _block(builder, statements, value):
    """A valued block: `stmts` then `value` returned from it (a sequence yields no value by itself)."""
    _BLOCKS[0] += 1
    label = "b" + str(_BLOCKS[0])
    return builder.module_builder.labeled(
        label, builder.sequence(*statements, builder.module_builder.return_to(label, value))
    )


def _take(builder, name, fail):
    """Host statements binding `var` to the next parameter code value (`els`, at `pi`); its errors leave by
    `fail`."""
    return [
        builder.let(
            name,
            tm.unwrap_or(
                builder,
                builder.call_method(
                    builder.use("els"), "get", tm.index_key(builder, builder.field(builder.use("pi"), "v"))
                ),
                fail,
            ),
        ),
        builder.increment(builder.field(builder.use("pi"), "v")),
    ]


def _value_without_code(builder, code_value):
    """The value of `cv` without its code (a variable reference: spliced as many times as needed; the code is
    emitted once by whoever took the code value)."""
    return code_value_of(builder, code_none(builder, loc(builder)), code_value_value(builder, code_value))


def _emit(builder, code_value):
    """Host statement: the code of `cv` into the body's codes (`codes`)."""
    return push(builder, builder.use("codes"), code_value_code(builder, code_value))


def _codes(builder):
    """The body's codes as one code."""
    return unwrap_method(
        builder,
        tm.interface_call(
            builder,
            builder.module_builder.eval_target(),
            "seq",
            builder.field(xx(builder), "target"),
            builder.record(entry("loc", loc(builder)), entry("entries", builder.use("codes"))),
        ),
        builder.module_builder.types_code_value(),
    )


def _tuple_code_value(builder, items):
    """The tuple code value of the list `items` (eresult(cve)s), the target's: its record keyed 0..n-1."""
    return builder.module_builder.labeled(
        "__tc",
        builder.sequence(
            builder.let("__tp", tm.parts_new(builder)),
            builder.let("__ti", builder.record(entry("v", builder.int_of(0)))),
            builder.foreach(
                items,
                "__te",
                builder.sequence(
                    builder.call_method(
                        builder.use("__tp"),
                        "put",
                        builder.tuple(
                            tm.index_key(builder, builder.field(builder.use("__ti"), "v")), builder.use("__te")
                        ),
                    ),
                    builder.increment(builder.field(builder.use("__ti"), "v")),
                ),
            ),
            builder.module_builder.return_to(
                "__tc",
                tm.interface_call(
                    builder,
                    builder.module_builder.eval_target(),
                    "record",
                    builder.field(xx(builder), "target"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("code", code_none(builder, loc(builder))),
                        entry("fields", builder.use("__tp")),
                    ),
                ),
            ),
        ),
    )


def _generator_lets(builder):
    """Host statements opening a generator's body: the parameter code values (`els`, `pi`), the codes, the js
    types (`<name>_t`, host values lowered into the staged pieces)."""
    out = [
        builder.let("els", composite_parts(builder, argument(builder, "argument"), "record")),
        builder.let("pi", builder.record(entry("v", builder.int_of(0)))),
        builder.let("codes", builder.list_new(code_type(builder))),
    ]
    for name in ["any", "number", "bigint", "bool", "string", "null", "undefined"]:
        out.append(builder.let(name + "_t", builder.lower(builder.field(builder.use("js"), name))))
    return out


def _staged_dynamic(builder, name):
    """In a generator's staged piece: the runtime value `name`."""
    return builder.lower(builder.field(in_dynamic(builder), name))


def in_dynamic(builder):
    return tm.inner_field(builder, "rt")


def _staged_type(builder, name):
    """In a generator's staged piece: the js type `name` (a `_gen_lets` let)."""
    return builder.lower(builder.use(name + "_t"))


def _as_any(builder, value):
    return builder.module_builder.as_(value, _staged_type(builder, "any"))


def _string_literal(builder, host_string):
    """In a generator's staged piece: the host string `host_str` as a js string literal."""
    return builder.module_builder.as_(builder.lower(host_string), _staged_type(builder, "string"))


def _nullish(builder, name):
    """In a staged piece: `null`/`undefined` as an `any`."""
    return _as_any(builder, builder.module_builder.as_(builder.tuple(), _staged_type(builder, name)))


def _argument_conversions(builder, argument_list, items):
    """Host statements converting the hook's argument parameters (the signature's `args_list`) to the JS argument
    values, each pushed to `items` (eresult(cve)s of `any`): a handle to its object, a string or buffer from its
    pointer and length, a bool from its flag, a bigint to a number; an optional or nullable one from its presence
    flag and the value, `undefined`/`null` when absent. Every argument is converted before any failure leaves, so
    the errors of all of them are the hook's: a failed one skips the rest of its parameters (`pi` past all of
    them)."""

    def flag(condition):
        return builder.if_else(condition, builder.int_of(1), builder.int_of(0))

    # the failed argument's parameters are skipped: the presence flags, then two for a string or buffer, else one
    fail = tm.fail_collect(
        builder,
        "__acc",
        builder.sequence(
            builder.module_builder.set(
                builder.field(builder.use("pi"), "v"),
                builder.module_builder.operator_add(
                    builder.use("pi0"),
                    builder.module_builder.operator_add(
                        builder.module_builder.operator_add(
                            flag(builder.use("optional")), flag(builder.use("nullable"))
                        ),
                        builder.if_else(
                            variant_is(builder, builder.use("ak"), "str", "buf"), builder.int_of(2), builder.int_of(1)
                        ),
                    ),
                ),
            ),
            builder.module_builder.return_label("__acl"),
        ),
    )

    def staged(expr):
        return tm.unwrap_or(builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(expr)), fail)

    return [
        tm.gather_let(builder, "__acc"),
        builder.foreach(
            argument_list,
            "ap",
            builder.sequence(
                builder.let("ak", builder.call_method(builder.use("ap"), "kind", builder.tuple())),
                builder.let("optional", builder.call_method(builder.use("ap"), "optional", builder.tuple())),
                builder.let("nullable", builder.call_method(builder.use("ap"), "nullable", builder.tuple())),
                builder.let("pi0", builder.field(builder.use("pi"), "v")),
                builder.module_builder.labeled(
                    "__acl",
                    builder.sequence(
                        builder.let(
                            "of",
                            builder.record(entry("v", builder.option_none(builder.module_builder.types_code_value()))),
                        ),
                        builder.let(
                            "nf",
                            builder.record(entry("v", builder.option_none(builder.module_builder.types_code_value()))),
                        ),
                        builder.if_only(
                            builder.use("optional"),
                            builder.sequence(
                                *_take(builder, "o", fail),
                                builder.module_builder.set(
                                    builder.field(builder.use("of"), "v"),
                                    builder.option_some(builder.module_builder.types_code_value(), builder.use("o")),
                                ),
                            ),
                        ),
                        builder.if_only(
                            builder.use("nullable"),
                            builder.sequence(
                                *_take(builder, "n", fail),
                                builder.module_builder.set(
                                    builder.field(builder.use("nf"), "v"),
                                    builder.option_some(builder.module_builder.types_code_value(), builder.use("n")),
                                ),
                            ),
                        ),
                        builder.let(
                            "x",
                            builder.if_else(
                                variant_is(builder, builder.use("ak"), "str", "buf"),
                                _block(
                                    builder,
                                    [*_take(builder, "ap_", fail), *_take(builder, "al", fail)],
                                    builder.if_else(
                                        variant_is(builder, builder.use("ak"), "str"),
                                        staged(
                                            _as_any(
                                                builder,
                                                builder.call(
                                                    _staged_dynamic(builder, "str"),
                                                    builder.tuple(
                                                        graft(builder, builder.use("ap_")),
                                                        graft(builder, builder.use("al")),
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
                                                        graft(builder, builder.use("ap_")),
                                                        graft(builder, builder.use("al")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                                _block(
                                    builder,
                                    _take(builder, "av", fail),
                                    builder.if_else(
                                        variant_is(builder, builder.use("ak"), "handle"),
                                        staged(
                                            builder.call(
                                                _staged_dynamic(builder, "h_get"), graft(builder, builder.use("av"))
                                            )
                                        ),
                                        builder.if_else(
                                            variant_is(builder, builder.use("ak"), "bool"),
                                            staged(
                                                _as_any(
                                                    builder,
                                                    builder.module_builder.operator_ne(
                                                        graft(builder, builder.use("av")), builder.number(0)
                                                    ),
                                                ),
                                            ),
                                            builder.if_else(
                                                variant_is(builder, builder.use("ak"), "i64", "u64"),
                                                staged(
                                                    _as_any(
                                                        builder,
                                                        builder.call(
                                                            builder.field(
                                                                graft(builder, builder.use("av")), "to_float"
                                                            ),
                                                            _staged_type(builder, "number"),
                                                        ),
                                                    ),
                                                ),
                                                staged(_as_any(builder, graft(builder, builder.use("av")))),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "xn",
                            builder.match_of(
                                builder.field(builder.use("nf"), "v"),
                                "n",
                                None,
                                entry("none", builder.use("x")),
                                entry(
                                    "some",
                                    staged(
                                        builder.if_else(
                                            builder.module_builder.operator_ne(
                                                graft(builder, builder.use("n")), builder.number(0)
                                            ),
                                            graft(builder, builder.use("x")),
                                            _nullish(builder, "null"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "xo",
                            builder.match_of(
                                builder.field(builder.use("of"), "v"),
                                "o",
                                None,
                                entry("none", builder.use("xn")),
                                entry(
                                    "some",
                                    staged(
                                        builder.if_else(
                                            builder.module_builder.operator_ne(
                                                graft(builder, builder.use("o")), builder.number(0)
                                            ),
                                            graft(builder, builder.use("xn")),
                                            _nullish(builder, "undefined"),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        push(builder, items, ok_code_value(builder, builder.use("xo"))),
                    ),
                ),
            ),
        ),
        tm.fail_gathered(builder, "__acc", tm.fail_return(builder)),
    ]


def _argument_items(builder, argument_list):
    """Host statements binding `items` to the converted argument values (eresult(cve)s of `any`, in order) and
    `targs` to their tuple code value."""
    return [
        builder.let(
            "items",
            builder.list_new(
                builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value())
            ),
        ),
        *_argument_conversions(builder, argument_list, builder.use("items")),
        builder.let("targs", _tuple_code_value(builder, builder.use("items"))),
    ]


def _result(builder, result_kind, result):
    """Host statements binding `rx` to the option of the converted result (`r`, an `any`): none for void; a handle
    or string as a new handle; a bool as 0/1; a bigint from the number; else the number.
    """

    def convert(expr):
        return builder.option_some(builder.module_builder.types_code_value(), staged_in(builder, expr))

    return [
        builder.let(
            "rx",
            builder.if_else(
                variant_is(builder, result_kind, "void"),
                builder.option_none(builder.module_builder.types_code_value()),
                builder.if_else(
                    variant_is(builder, result_kind, "handle", "str"),
                    convert(builder.call(_staged_dynamic(builder, "h_new"), graft(builder, result))),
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
    """Host statements ending a hook body over the result `r` (an `any` code value, already emitted; none for a
    setter): the body's code value, valued with the converted result, or for a nullable result (`ret_out`) with
    the pair `[0, zero]`/`[1, value]` of the option's representation (a multi-value return).
    """
    big = variant_is(builder, result_kind, "i64", "u64")
    return [
        *_result(builder, result_kind, result),
        builder.let("ret_arr_t", tm.inner_field(builder, "ret_t")),
        return_method(
            builder,
            ok_code_value(
                builder,
                builder.if_else(
                    return_out,
                    builder.match_of(
                        builder.use("rx"),
                        "rxv",
                        None,
                        entry("none", builder.module_builder.panic(builder.string("webidl-js: nullable void result"))),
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
                                                    builder.lower(builder.use("ret_arr_t")),
                                                ),
                                                builder.module_builder.as_(
                                                    builder.tuple(
                                                        builder.module_builder.as_(
                                                            builder.number(1), _staged_type(builder, "number")
                                                        ),
                                                        graft(builder, builder.use("rxv")),
                                                    ),
                                                    builder.lower(builder.use("ret_arr_t")),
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
                        builder.use("rx"),
                        "rxv",
                        None,
                        entry("none", code_value_no_value(builder, _codes(builder))),
                        entry(
                            "some",
                            _block(
                                builder,
                                [_emit(builder, builder.use("rxv"))],
                                code_value_of(builder, _codes(builder), code_value_value(builder, builder.use("rxv"))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ]


def _hook_generator(builder, out):
    """`wjhook`: the body of a member hook (an operation, a getter, a setter, a constructor, the global, a cast) from
    its parameters: the receiver (the handle's object, or the interface's constructor on `globalThis`), the arguments
    converted into an `any` array, the member reached and called, set or constructed through `Reflect` (a cast or a
    borrow cast tests the interface's prototype against its argument's), the result converted."""
    signature = tm.inner_field(builder, "sig")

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
                        graft(builder, builder.use("recv_v")),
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
                    graft(builder, builder.use("recv_v")),
                    _string_literal(builder, signature_call("iface")),
                ),
                _string_literal(builder, builder.string("prototype")),
            ),
            graft(builder, builder.use("args_v")),
        )

    callable_type(
        builder,
        out,
        "wjhook",
        builder.concatenate(builder.string("webidl-js hook "), tm.inner_field(builder, "name")),
        [
            entry("sig", builder.field(builder.use("webidl"), "isig_t")),
            entry("rt", _dynamic_type(builder)),
            entry("ret_t", eval_type(builder)),
            entry("name", tm.string_type(builder)),
        ],
        lambda other: builder.equal(
            tm.inner_field(builder, "name"), tm.aspect_call(builder, xx(builder), other, "wjhook_m", "name")
        ),
        "wjebinding",
        [
            *_generator_lets(builder),
            builder.let("kind", signature_call("kind")),
            # the receiver: the handle's object, or the interface's constructor
            builder.let(
                "recv",
                builder.if_else(
                    signature_call("self"),
                    _block(
                        builder,
                        _take(builder, "self_", tm.fail_return(builder)),
                        staged_in(
                            builder,
                            builder.call(_staged_dynamic(builder, "h_get"), graft(builder, builder.use("self_"))),
                        ),
                    ),
                    builder.if_else(
                        variant_is(builder, builder.use("kind"), "ctor"),
                        staged_in(
                            builder,
                            reflect(
                                "reflect_get",
                                _staged_dynamic(builder, "global_this"),
                                _string_literal(builder, signature_call("iface")),
                            ),
                        ),
                        staged_in(builder, _staged_dynamic(builder, "global_this")),
                    ),
                ),
            ),
            _emit(builder, builder.use("recv")),
            builder.let("recv_v", _value_without_code(builder, builder.use("recv"))),
            *_argument_items(builder, signature_call("args")),
            # the arguments: a setter's one value; else the `any` array a `Reflect` call takes
            builder.let(
                "args",
                builder.if_else(
                    variant_is(builder, builder.use("kind"), "set"),
                    unwrap_code_value_method(
                        builder, builder.call_method(builder.use("items"), "get", builder.int_of(0))
                    ),
                    staged_in(
                        builder,
                        builder.module_builder.as_(
                            graft(builder, builder.use("targs")),
                            builder.lower(builder.field(in_dynamic(builder), "anys_t")),
                        ),
                    ),
                ),
            ),
            _emit(builder, builder.use("args")),
            builder.let("args_v", _value_without_code(builder, builder.use("args"))),
            builder.let(
                "r_opt", builder.record(entry("v", builder.option_none(builder.module_builder.types_code_value())))
            ),
            builder.if_only(
                variant_is(builder, builder.use("kind"), "op"),
                builder.module_builder.set(
                    builder.field(builder.use("r_opt"), "v"),
                    builder.option_some(
                        builder.module_builder.types_code_value(),
                        staged_in(
                            builder,
                            reflect(
                                "reflect_apply",
                                reflect(
                                    "reflect_get",
                                    graft(builder, builder.use("recv_v")),
                                    _string_literal(builder, _member_name(builder, signature)),
                                ),
                                graft(builder, builder.use("recv_v")),
                                graft(builder, builder.use("args_v")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                variant_is(builder, builder.use("kind"), "get"),
                builder.module_builder.set(
                    builder.field(builder.use("r_opt"), "v"),
                    builder.option_some(
                        builder.module_builder.types_code_value(),
                        staged_in(
                            builder,
                            reflect(
                                "reflect_get",
                                graft(builder, builder.use("recv_v")),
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
                        "setr",
                        staged_in(
                            builder,
                            builder.sequence(
                                reflect(
                                    "reflect_set",
                                    graft(builder, builder.use("recv_v")),
                                    _string_literal(builder, _member_name(builder, signature)),
                                    graft(builder, builder.use("args_v")),
                                ),
                                builder.sequence(),
                            ),
                        ),
                    ),
                    _emit(builder, builder.use("setr")),
                ),
            ),
            builder.if_only(
                variant_is(builder, builder.use("kind"), "ctor"),
                builder.module_builder.set(
                    builder.field(builder.use("r_opt"), "v"),
                    builder.option_some(
                        builder.module_builder.types_code_value(),
                        staged_in(
                            builder,
                            reflect(
                                "reflect_construct",
                                graft(builder, builder.use("recv_v")),
                                graft(builder, builder.use("args_v")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                variant_is(builder, builder.use("kind"), "global"),
                builder.module_builder.set(
                    builder.field(builder.use("r_opt"), "v"),
                    builder.option_some(builder.module_builder.types_code_value(), builder.use("recv_v")),
                ),
            ),
            # a cast (the receiver is `globalThis`): the argument when the interface's prototype is on its prototype
            # chain (`Object.prototype.isPrototypeOf`, what `instanceof` tests), else null; a borrow cast: that test
            builder.if_only(
                variant_is(builder, builder.use("kind"), "cast"),
                builder.module_builder.set(
                    builder.field(builder.use("r_opt"), "v"),
                    builder.option_some(
                        builder.module_builder.types_code_value(),
                        staged_in(
                            builder,
                            builder.if_else(
                                _any_cast(builder, is_prototype(), _staged_type(builder, "bool")),
                                builder.call(
                                    builder.field(graft(builder, builder.use("args_v")), "at"),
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
                    builder.field(builder.use("r_opt"), "v"),
                    builder.option_some(builder.module_builder.types_code_value(), staged_in(builder, is_prototype())),
                ),
            ),
            builder.match_of(
                builder.field(builder.use("r_opt"), "v"),
                "r",
                None,
                entry(
                    "none",
                    return_method(builder, ok_code_value(builder, code_value_no_value(builder, _codes(builder)))),
                ),
                entry(
                    "some",
                    builder.sequence(
                        _emit(builder, builder.use("r")),
                        builder.let("r_v", _value_without_code(builder, builder.use("r"))),
                        *_finish(builder, signature_call("ret_kind"), signature_call("ret_out"), builder.use("r_v")),
                    ),
                ),
            ),
        ],
    )


def _callback_hook_generator(builder, out):
    """`wjcbhook`: the body of a callback hook from its three parameters, the owned callback's `(call, object,
    destroy)` triple: the trampoline (`tramp`, a generated function) and the wasm function at the call's table index
    to `h_new_cb`, which binds the trampoline to the function and a cell holding the object pointer and makes the
    bound function a new handle owning the closure (its release marks the cell released, then calls the destroy on
    the object)."""
    callable_type(
        builder,
        out,
        "wjcbhook",
        builder.concatenate(builder.string("webidl-js callback hook "), tm.inner_field(builder, "name")),
        [
            entry("rt", _dynamic_type(builder)),
            entry("tramp", builder.module_builder.eval_value()),
            entry("table_t", eval_type(builder)),
            entry("name", tm.string_type(builder)),
        ],
        lambda other: builder.equal(
            tm.inner_field(builder, "name"), tm.aspect_call(builder, xx(builder), other, "wjcbhook_m", "name")
        ),
        "wjebinding",
        [
            *_generator_lets(builder),
            # the parameters are all taken before any failure leaves: the errors of all of them are the hook's
            builder.let(
                "a0_p",
                builder.call_method(
                    builder.use("els"), "get", tm.index_key(builder, builder.field(builder.use("pi"), "v"))
                ),
            ),
            builder.increment(builder.field(builder.use("pi"), "v")),
            builder.let(
                "a1_p",
                builder.call_method(
                    builder.use("els"), "get", tm.index_key(builder, builder.field(builder.use("pi"), "v"))
                ),
            ),
            builder.increment(builder.field(builder.use("pi"), "v")),
            builder.let(
                "a2_p",
                builder.call_method(
                    builder.use("els"), "get", tm.index_key(builder, builder.field(builder.use("pi"), "v"))
                ),
            ),
            builder.increment(builder.field(builder.use("pi"), "v")),
            *tm.deferred_method(
                builder,
                tm.code_value_type(builder),
                ("a0", builder.use("a0_p")),
                ("a1", builder.use("a1_p")),
                ("a2", builder.use("a2_p")),
                collector="__cbh",
            ),
            builder.let(
                "cb",
                staged_in(
                    builder,
                    builder.call(
                        _staged_dynamic(builder, "h_new_cb"),
                        builder.tuple(
                            _as_any(builder, builder.lower(tm.inner_field(builder, "tramp"))),
                            _as_any(
                                builder,
                                builder.call(
                                    builder.field(
                                        _any_cast(
                                            builder,
                                            _as_any(builder, _staged_dynamic(builder, "table")),
                                            builder.lower(tm.inner_field(builder, "table_t")),
                                        ),
                                        "get",
                                    ),
                                    graft(builder, builder.use("a0")),
                                ),
                            ),
                            graft(builder, builder.use("a2")),
                            graft(builder, builder.use("a1")),
                        ),
                    ),
                ),
            ),
            _emit(builder, builder.use("cb")),
            return_method(
                builder,
                ok_code_value(
                    builder, code_value_of(builder, _codes(builder), code_value_value(builder, builder.use("cb")))
                ),
            ),
        ],
    )


def _trampoline_generator(builder, out):
    """`wjtramp`: the body of a callback trampoline from its parameters, the wasm function `f`, the callback's cell
    (`obj`: its object pointer, read by `cb_obj`, which throws a JS Error once the handle is released) and the
    callback's JS arguments: each argument converted to what the wasm function takes (a handle or a string
    as a new handle, a bool as 0/1, a number as a bigint; an optional or nullable one as its presence flag then the
    value or its zero), the function applied (`Reflect.apply`, its result an `any`), the result converted back
    (`cb_ret`: nothing, a bool, a number from the bigint, the number)."""
    signature = tm.inner_field(builder, "sig")

    def signature_call(field):
        return builder.call_method(signature, field, builder.tuple())

    def zero(kind):
        return builder.if_else(
            builder.lower(variant_is(builder, kind, "i64", "u64")),
            _as_any(builder, builder.module_builder.as_(builder.number(0), _staged_type(builder, "bigint"))),
            _as_any(builder, builder.module_builder.as_(builder.number(0), _staged_type(builder, "number"))),
        )

    def convert(kind, value):
        """The JS value `v` (its own type) as what the wasm function takes, an `any` (a handle the signature types
        as an interface checked to be one first: `cb_arg`, `iface` the argument's interface or "")."""
        return builder.if_else(
            builder.lower(variant_is(builder, kind, "handle", "str")),
            _as_any(
                builder,
                builder.call(
                    _staged_dynamic(builder, "h_new"),
                    builder.if_else(
                        builder.lower(builder.not_(builder.equal(builder.use("iface"), builder.string("")))),
                        builder.call(
                            _staged_dynamic(builder, "cb_arg"),
                            builder.tuple(_as_any(builder, value), _string_literal(builder, builder.use("iface"))),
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
        "wjtramp",
        builder.concatenate(builder.string("webidl-js callback trampoline "), tm.inner_field(builder, "name")),
        [
            entry("sig", builder.field(builder.use("webidl"), "isig_t")),
            entry("rt", _dynamic_type(builder)),
            entry("name", tm.string_type(builder)),
        ],
        lambda other: builder.equal(
            tm.inner_field(builder, "name"), tm.aspect_call(builder, xx(builder), other, "wjtramp_m", "name")
        ),
        "wjebinding",
        [
            *_generator_lets(builder),
            *_take(builder, "f", tm.fail_return(builder)),
            *_take(builder, "obj", tm.fail_return(builder)),
            builder.let(
                "items",
                builder.list_new(
                    builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value())
                ),
            ),
            # the object pointer out of the callback's cell (`cb_obj` panics once the handle is released)
            push(
                builder,
                builder.use("items"),
                ok_code_value(
                    builder,
                    staged_in(
                        builder,
                        _as_any(
                            builder,
                            builder.call(_staged_dynamic(builder, "cb_obj"), graft(builder, builder.use("obj"))),
                        ),
                    ),
                ),
            ),
            builder.foreach(
                signature_call("cb_args"),
                "cp",
                builder.sequence(
                    builder.let("ck", builder.call_method(builder.use("cp"), "kind", builder.tuple())),
                    builder.let("optional", builder.call_method(builder.use("cp"), "optional", builder.tuple())),
                    builder.let("nullable", builder.call_method(builder.use("cp"), "nullable", builder.tuple())),
                    builder.let("absent_able", or_bool(builder, builder.use("optional"), builder.use("nullable"))),
                    builder.let(
                        "iface",
                        builder.match_of(
                            builder.call_method(builder.use("cp"), "iface", builder.tuple()),
                            "__i",
                            None,
                            entry("some", builder.use("__i")),
                            entry("none", builder.string_constant("")),
                        ),
                    ),
                    *_take(builder, "c", tm.fail_return(builder)),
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
                                        graft(builder, builder.use("c")),
                                        "v",
                                        _as_any(
                                            builder,
                                            builder.module_builder.as_(
                                                builder.number(1), _staged_type(builder, "number")
                                            ),
                                        ),
                                        entry(
                                            "u",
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
                                        graft(builder, builder.use("c")),
                                        "v",
                                        _as_any(
                                            builder,
                                            builder.module_builder.as_(
                                                builder.number(1), _staged_type(builder, "number")
                                            ),
                                        ),
                                        entry(
                                            "n",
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
                                        graft(builder, builder.use("c")),
                                        "v",
                                        zero(builder.use("ck")),
                                        entry("v", convert(builder.use("ck"), builder.use("v"))),
                                    ),
                                ),
                                staged_in(builder, convert(builder.use("ck"), graft(builder, builder.use("c")))),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("targs", _tuple_code_value(builder, builder.use("items"))),
            builder.let(
                "r",
                staged_in(
                    builder,
                    builder.call(
                        _staged_dynamic(builder, "reflect_apply"),
                        builder.tuple(
                            _as_any(builder, graft(builder, builder.use("f"))),
                            _nullish(builder, "undefined"),
                            builder.module_builder.as_(
                                graft(builder, builder.use("targs")),
                                builder.lower(builder.field(in_dynamic(builder), "anys_t")),
                            ),
                        ),
                    ),
                ),
            ),
            _emit(builder, builder.use("r")),
            builder.let("r_v", _value_without_code(builder, builder.use("r"))),
            builder.let("crk", signature_call("cb_ret")),
            builder.let(
                "rx",
                builder.if_else(
                    variant_is(builder, builder.use("crk"), "void"),
                    builder.option_none(builder.module_builder.types_code_value()),
                    builder.option_some(
                        builder.module_builder.types_code_value(),
                        builder.if_else(
                            variant_is(builder, builder.use("crk"), "bool"),
                            staged_in(
                                builder,
                                builder.module_builder.operator_ne(
                                    _any_cast(
                                        builder, graft(builder, builder.use("r_v")), _staged_type(builder, "number")
                                    ),
                                    builder.number(0),
                                ),
                            ),
                            builder.if_else(
                                variant_is(builder, builder.use("crk"), "i64", "u64"),
                                staged_in(
                                    builder,
                                    builder.call(
                                        builder.field(
                                            _any_cast(
                                                builder,
                                                graft(builder, builder.use("r_v")),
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
                                        builder, graft(builder, builder.use("r_v")), _staged_type(builder, "number")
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
                        builder.use("rx"),
                        "rxv",
                        None,
                        entry("none", code_value_no_value(builder, _codes(builder))),
                        entry(
                            "some",
                            _block(
                                builder,
                                [_emit(builder, builder.use("rxv"))],
                                code_value_of(builder, _codes(builder), code_value_value(builder, builder.use("rxv"))),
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
        return builder.module_builder.as_(builder.use(name + "_t"), eval_type(builder))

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
    `null` (nullable); the members are named `v`, `u`, `n` (the trampoline matches on them).
    """

    def union(*pairs):
        return js_constant_call(
            builder,
            "h_union",
            builder.entry(
                "variants",
                builder.list_new(
                    builder.record(
                        builder.entry("key", builder.module_builder.types_constkey()),
                        builder.entry("ty", eval_type(builder)),
                    ),
                    *[
                        builder.record(
                            builder.entry(
                                "key",
                                builder.module_builder.as_(
                                    builder.string(key), builder.module_builder.types_constkey()
                                ),
                            ),
                            builder.entry("ty", type_),
                        )
                        for key, type_ in pairs
                    ],
                ),
            ),
        )

    undefined_variant, null_variant = ("u", builder.use("undefined_t")), ("n", builder.use("null_t"))
    return builder.if_else(
        and_bool(builder, optional, nullable),
        union(("v", base), undefined_variant, null_variant),
        builder.if_else(
            optional,
            union(("v", base), undefined_variant),
            builder.if_else(
                nullable, union(("v", base), null_variant), builder.module_builder.as_(base, eval_type(builder))
            ),
        ),
    )


def _hook_params(builder):
    """Host statements binding `params` (names) and `ptys` (wasm-side js types) of a member hook's parameters: the
    receiver's handle, then per argument its presence flags and the value (a string or buffer: pointer and
    length)."""
    return [
        builder.let("params", builder.list_new(builder.module_builder.types_string())),
        builder.let("ptys", builder.list_new(eval_type(builder))),
        builder.if_only(
            _signature(builder, "self"),
            builder.sequence(
                builder.push(builder.use("params"), builder.string_constant("self")),
                builder.push(builder.use("ptys"), builder.use("number_t")),
            ),
        ),
        builder.let("i", builder.record(builder.entry("v", builder.int_of(0)))),
        builder.foreach(
            _signature(builder, "args"),
            "ap",
            builder.sequence(
                builder.let("n", tm.to_string(builder, builder.field(builder.use("i"), "v"))),
                builder.increment(builder.field(builder.use("i"), "v")),
                builder.let("ak", builder.call_method(builder.use("ap"), "kind", builder.tuple())),
                *[
                    builder.if_only(
                        builder.call_method(builder.use("ap"), flag, builder.tuple()),
                        builder.sequence(
                            builder.push(
                                builder.use("params"), builder.concatenate(builder.string(prefix), builder.use("n"))
                            ),
                            builder.push(builder.use("ptys"), builder.use("number_t")),
                        ),
                    )
                    for flag, prefix in [("optional", "o"), ("nullable", "n")]
                ],
                builder.if_else(
                    variant_is(builder, builder.use("ak"), "str", "buf"),
                    builder.sequence(
                        builder.push(
                            builder.use("params"),
                            builder.concatenate(builder.string("a"), builder.use("n"), builder.string("p")),
                        ),
                        builder.push(builder.use("ptys"), builder.use("number_t")),
                        builder.push(
                            builder.use("params"),
                            builder.concatenate(builder.string("a"), builder.use("n"), builder.string("l")),
                        ),
                        builder.push(builder.use("ptys"), builder.use("number_t")),
                    ),
                    builder.sequence(
                        builder.push(builder.use("params"), builder.concatenate(builder.string("a"), builder.use("n"))),
                        builder.push(builder.use("ptys"), _js_types(builder, builder.use("ak"), "wasm")),
                    ),
                ),
            ),
        ),
    ]


def _hook_return_type(builder):
    """Host statements binding `ret_t`, the hook's return type: the wasm-side type of the result kind, in a pair
    array (the tag, then the value) for a nullable result."""
    result_kind = _signature(builder, "ret_kind")
    return [
        builder.let("rbase", _js_types(builder, result_kind, "wasm")),
        builder.let(
            "ret_t",
            builder.if_else(
                _signature(builder, "ret_out"),
                builder.if_else(
                    variant_is(builder, result_kind, "i64", "u64"),
                    builder.module_builder.as_(
                        js_constant_call(
                            builder,
                            "array",
                            builder.entry(
                                "elem",
                                js_constant_call(
                                    builder,
                                    "union",
                                    builder.entry("n", builder.use("number_t")),
                                    builder.entry("b", builder.use("bigint_t")),
                                ),
                            ),
                        ),
                        eval_type(builder),
                    ),
                    builder.module_builder.as_(
                        js_constant_call(builder, "array", builder.entry("elem", builder.use("number_t"))),
                        eval_type(builder),
                    ),
                ),
                builder.if_else(
                    variant_is(builder, result_kind, "handle", "str", "bool"),
                    builder.module_builder.as_(builder.use("number_t"), eval_type(builder)),
                    builder.use("rbase"),
                ),
            ),
        ),
    ]


def _generated_function(builder, name, parameters, type_, generator_object):
    """A generated function in the module `m`: `gen_obj` (a generator type object) called with the parameters."""
    return js_constant_call(
        builder,
        "gen_fn",
        builder.entry("mod", builder.use("m")),
        builder.entry("name", name),
        builder.entry("params", parameters),
        builder.entry("ty", type_),
        builder.entry("loc", _some_loc(builder)),
        builder.entry(
            "gen",
            builder.call(
                builder.eval_builtin("value_empty"), builder.module_builder.as_(generator_object, eval_type(builder))
            ),
        ),
    )


def _define_statements(builder):
    """The host statements of `define({mod, name, rt})`."""
    statements = []
    statements.append(builder.let("m", builder.field(builder.use("arg"), "mod")))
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
        statements.append(builder.let(name + "_t", _js_field(builder, name)))
    number, string = builder.use("number_t"), builder.use("string_t")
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
                    "wi_release",
                    ["h"],
                    _function_type(builder, [number], builder.use("void_t"), throws),
                    builder.call(builder.lower(_dynamic_field(builder, "h_free")), builder.use("h")),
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
                        "wi_" + name,
                        parameters,
                        _function_type(builder, parameter_types, return_type, throws),
                        body_,
                    ),
                ),
            )
        )
    statements.append(
        builder.let(
            "sig",
            builder.call(
                builder.lower(builder.field(builder.use("webidl"), "sig_name")),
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
                builder.concatenate(builder.string("webidl-js: "), _signature(builder, "err"))
            ),
        )
    )
    statements.append(builder.let("kind", _signature(builder, "kind")))
    statements.append(
        builder.let("fname", builder.concatenate(builder.string("wi_"), builder.field(builder.use("arg"), "name")))
    )
    # A callback hook: the trampoline over the callback's signature (the wasm function and the callback's cell
    # first), the table's `get` typed with the wasm function's type, then the hook over the triple.
    callback_statements = []
    callback_statements.append(
        builder.let(
            "cparams",
            builder.list_new(builder.module_builder.types_string(), builder.string("f"), builder.string("obj")),
        )
    )
    callback_statements.append(builder.let("ctys", builder.list_new(eval_type(builder))))
    callback_statements.append(builder.let("wtys", builder.list_new(eval_type(builder), number)))
    callback_statements.append(builder.let("jtys", builder.list_new(eval_type(builder))))
    callback_statements.append(builder.let("ci", builder.record(builder.entry("v", builder.int_of(0)))))
    callback_statements.append(
        builder.foreach(
            _signature(builder, "cb_args"),
            "cp",
            builder.sequence(
                builder.let("ck", builder.call_method(builder.use("cp"), "kind", builder.tuple())),
                builder.let("optional", builder.call_method(builder.use("cp"), "optional", builder.tuple())),
                builder.let("nullable", builder.call_method(builder.use("cp"), "nullable", builder.tuple())),
                builder.if_only(
                    variant_is(builder, builder.use("ck"), "buf"),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("webidl-js: buffer callback arguments are not supported: "),
                            builder.field(builder.use("arg"), "name"),
                        )
                    ),
                ),
                builder.push(
                    builder.use("cparams"),
                    builder.concatenate(
                        builder.string("c"), tm.to_string(builder, builder.field(builder.use("ci"), "v"))
                    ),
                ),
                builder.increment(builder.field(builder.use("ci"), "v")),
                *[
                    builder.if_only(builder.use(flag), builder.push(builder.use("wtys"), number))
                    for flag in ["optional", "nullable"]
                ],
                builder.push(builder.use("wtys"), _js_types(builder, builder.use("ck"), "wasm")),
                builder.let("jt", _js_types(builder, builder.use("ck"), "js")),
                builder.push(
                    builder.use("jtys"),
                    _absent_able_type(builder, builder.use("jt"), builder.use("optional"), builder.use("nullable")),
                ),
            ),
        )
    )
    callback_statements.append(builder.let("crk", _signature(builder, "cb_ret")))
    callback_statements.append(
        builder.if_only(
            variant_is(builder, builder.use("crk"), "handle", "str", "buf"),
            builder.module_builder.panic(
                builder.concatenate(
                    builder.string("webidl-js: callback result kind is not supported: "),
                    builder.field(builder.use("arg"), "name"),
                )
            ),
        )
    )
    callback_statements.append(
        builder.let(
            "cbfn_t",
            _host_function_type(
                builder,
                builder.use("wtys"),
                _js_types(builder, builder.use("crk"), "wasm"),
                builder.option_none(eval_type(builder)),
            ),
        )
    )
    callback_statements.append(
        builder.let(
            "cb_ret_t",
            builder.if_else(
                variant_is(builder, builder.use("crk"), "i64", "u64"),
                builder.module_builder.as_(number, eval_type(builder)),
                _js_types(builder, builder.use("crk"), "js"),
            ),
        )
    )
    callback_statements.append(
        builder.let(
            "cb_t",
            _host_function_type(
                builder, builder.use("jtys"), builder.use("cb_ret_t"), builder.option_none(eval_type(builder))
            ),
        )
    )
    callback_statements.append(
        builder.let(
            "ttys",
            builder.list_new(
                eval_type(builder),
                builder.use("cbfn_t"),
                builder.field(builder.field(builder.use("arg"), "rt"), "numbers_t"),
            ),
        )
    )
    callback_statements.append(
        builder.foreach(builder.use("jtys"), "jt", builder.push(builder.use("ttys"), builder.use("jt")))
    )
    # the trampoline throws a TypeError for an argument that is not its interface (`cb_arg`)
    callback_statements.append(
        builder.let(
            "tramp_t",
            _host_function_type(
                builder,
                builder.use("ttys"),
                builder.use("cb_ret_t"),
                builder.option_some(
                    eval_type(builder), builder.field(builder.field(builder.use("arg"), "rt"), "typeerror_t")
                ),
            ),
        )
    )
    callback_statements.append(
        builder.let(
            "tramp",
            _generated_function(
                builder,
                builder.concatenate(builder.string("cb_"), builder.field(builder.use("arg"), "name")),
                builder.use("cparams"),
                builder.use("tramp_t"),
                tm.construct(
                    builder,
                    "wjtramp",
                    builder.entry("sig", builder.use("sig")),
                    builder.entry("rt", builder.field(builder.use("arg"), "rt")),
                    builder.entry("name", builder.field(builder.use("arg"), "name")),
                ),
            ),
        )
    )
    # the table viewed with `get` typed by this hook's function type: an object type of its own (object types are
    # identified by their name: one per hook)
    callback_statements.append(
        builder.let(
            "table_t",
            js_constant_call(
                builder,
                "h_object",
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
            builder.use("table_t"),
            [],
            [
                (
                    "get",
                    _host_function_type(
                        builder,
                        builder.list_new(eval_type(builder), number),
                        builder.use("cbfn_t"),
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
                builder.use("fname"),
                builder.list_new(
                    builder.module_builder.types_string(),
                    builder.string("a0"),
                    builder.string("a1"),
                    builder.string("a2"),
                ),
                _function_type(builder, [number, number, number], number, throws),
                tm.construct(
                    builder,
                    "wjcbhook",
                    builder.entry("rt", builder.field(builder.use("arg"), "rt")),
                    builder.entry("tramp", builder.use("tramp")),
                    builder.entry("table_t", builder.use("table_t")),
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
                builder.use("fname"),
                builder.use("params"),
                _host_function_type(builder, builder.use("ptys"), builder.use("ret_t"), throws_option),
                tm.construct(
                    builder,
                    "wjhook",
                    builder.entry("sig", builder.use("sig")),
                    builder.entry("rt", builder.field(builder.use("arg"), "rt")),
                    builder.entry("ret_t", builder.use("ret_t")),
                    builder.entry("name", builder.field(builder.use("arg"), "name")),
                ),
            )
        )
    )
    return statements


def module(builder):
    top = []
    top.append(builder.let("js", builder.import_local("js", "js-es2020.atz")))
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl.atz")))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    define_empty_binding(builder, top, "wjebinding", "webidl-js generator binding")
    _hook_generator(builder, top)
    _callback_hook_generator(builder, top)
    _trampoline_generator(builder, top)

    top.append(builder.let("runtime_b", builder.define_function(builder.use("d"), "runtime")))
    top.append(
        builder.function_implementation(
            builder.use("runtime_b"),
            builder.record(builder.entry("mod", builder.field(builder.use("js"), "mod_t"))),
            builder.option_type_some(_dynamic_type(builder)),
            # a definition function: its statements' compile errors are thrown to the module's top level
            builder.module_builder.option_some_type(tm.errors_type(builder)),
            builder.stage(builder.module_builder.sequence(_dynamic_statements(builder))),
        )
    )
    top.append(builder.let("define_b", builder.define_function(builder.use("d"), "define")))
    top.append(
        builder.function_implementation(
            builder.use("define_b"),
            builder.record(
                builder.entry("mod", builder.field(builder.use("js"), "mod_t")),
                builder.entry("name", builder.module_builder.types_string()),
                builder.entry("rt", _dynamic_type(builder)),
            ),
            builder.option_type_some(builder.module_builder.eval_value()),
            # a definition function: the member functions it compiles throw their compile errors to module code
            builder.module_builder.option_some_type(tm.errors_type(builder)),
            builder.stage(body(builder, *_define_statements(builder))),
        )
    )
    top.append(builder.finish(builder.use("d")))
    top.append(
        builder.return_(
            builder.record(
                builder.entry("runtime", builder.field(builder.use("runtime_b"), "func")),
                builder.entry("define", builder.field(builder.use("define_b"), "func")),
                builder.entry("rt_t", _dynamic_type(builder)),
            )
        )
    )
    return top
