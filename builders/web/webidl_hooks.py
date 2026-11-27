"""webidl_llvm.atz: WebIDL binding hooks for the llvm target compiled for wasm32 (wasm imports from the `webidl`
module).

Handles are typed by interface: `handle(name)` yields `{raw, type, ...}` for an interface name (`handle_any()` for any
handle: unions, mixins, callbacks and strings JS hands over as handles). `raw` is the handle as a plain value, an i32 by
representation that converts only to its ancestors in the spec's inheritance (`Element` passes where a `Node` is
expected, never the reverse) and to i32, and is made from nothing: no value (an i32, an ancestor's handle) converts into
it. `type` is destructor.atz's owned type over it, whose destroy function is the `webidl.release` import (webidl_js.atz
frees the table slot); its adopting type stays in this module, so a handle exists only as a hook made it. A hook's
parameters take the raw handle of their interface (a borrowed use: an owned handle's binding converts through its
reference); a hook returning a handle yields an owned one of the returned interface, released when the binding holding
it is dropped (a handle kept for the app's lifetime is held where the app keeps its state: a global static block holding
an option of it). The downcast is a hook: `cast({iface})` takes any handle and yields an option of a new owned handle of
`iface` (none when the handle's object does not implement the interface: JS tests its prototype chain), the argument
staying the caller's. Its borrow form, `cast_ref({iface})`, makes no handle: it takes a borrow of any handle and
yields what `match` reads as an option of a shared borrow of `iface`'s owned handle over the same handle place, with
the argument's provenance (lifetimes.atz: binding the payload borrows the argument's root, so it cannot outlive the
handle), one JS test and no new table slot; bound, it borrows the argument's root for the binding's life (borrows.py's
`payload_borrow_bind`), and it never leaves its function or a call past the argument's borrow. A string or buffer
argument is two parameters, `(ptr(u8), usize)` (its pointer and byte length, the address-sized integer: an i32 on
wasm32, what webidl_js.atz's glue reads as a number); `bytes_type` is that pair as one tuple type. An optional or
nullable argument is an option (option_llvm.atz) of the argument's type (`bytes_type` for a string or buffer; an option
of an option when both), the import taking the option's pair: `handle(name)` yields `opt` (the option of the raw
handle), `some` (a const function making one from an owned handle or a borrow of one: the handle as the plain value it
is at the boundary, as a hook argument of the handle type is) and `none` for them; a scalar's or bytes' option is
option_llvm.atz's own. A hook whose result is nullable yields an option of the result (an owned option
over an owned handle or string handle, an option of the scalar otherwise), the import returning the option's pair; it is
read with `match`. A callback hook takes the owned callback by move (closure_llvm.atz's `callback_of`: an owned callable
as the triple of its call function's pointer, its object pointer and its destroy's pointer), whose call function type
must be the callback's signature behind the object pointer (its optional or nullable arguments options likewise), and
yields the owned handle of the callback's name, which owns the closure: the JS side holds the destroy with the handle's
slot and calls it when the handle is released (webidl_js.atz). A listener for one event type (`callback` with the
type as `member`, "" for any event) takes a callback over the event's static interface (webidl.atz
`host_event_interface`): a handler of another interface does not convert.
"""

from .. import target_builder
from ..llvm.extern import bind_types
from ..memory import borrows, lifetimes
from ..core import values
from ..memory import destructor
from ..source_builder import entry
from ..target_builder import (
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    aspect_interface,
    interface_call,
    interface_call_no_argument,
    bind_empty,
    body,
    bool_type,
    boundary_argument,
    call_result,
    callable_type,
    can_cast_from_self,
    cast_from_self,
    cast_to_panic,
    cast_value,
    code_none,
    const_eval_in,
    const_function,
    const_result,
    function_type_of,
    count_let,
    count_loop,
    code_value_of,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_empty_binding,
    define_interface,
    define_object,
    bool_false,
    error_code_value,
    function_definition,
    function_implementation,
    function_fails,
    graft,
    handle_binding,
    handle_binds,
    has_aspect,
    has_aspect_type,
    host_call_record,
    inner_field,
    int_type,
    is_equal,
    loc,
    loc_type,
    aspect_lookup,
    aspect_of_type,
    lower_wrapper,
    lower_use,
    construct,
    no_cast_to,
    ok_code_value,
    or_bool,
    outer,
    push,
    return_method,
    retag_values,
    self_type,
    string_type,
    object_type,
    fail_error,
    as_eresult,
    eval_type,
    type_description,
    type_aspect,
    unwrap_code_value_method,
    must_ok,
    unwrap_method,
    lower_times,
    variant_is,
    xx,
    xx_type,
)
from .webidl import CALLBACK_BOUNDARY, HOOK_KINDS_ALL, TYPE_KINDS, kind_equal, kind_name


def _callback_triple(builder, call_type):
    """The types of a callback hook's boundary parameters (`CALLBACK_BOUNDARY`, all i32 at the boundary): the
    pointer to the call function of type `call_type` (`ptr(call_type)`: a function pointer, a table index on wasm32),
    the object pointer, then the pointer to the object's destroy (`ptr(fn([ptr(void)], void))`)."""
    typed = [
        builder.call(builder.lower(builder.field(builder.use("target"), "host_pointer")), call_type),
        builder.lower_use("type_pointer_void"),
        builder.call(
            builder.lower(builder.field(builder.use("target"), "host_pointer")),
            builder.call(
                builder.lower(builder.field(builder.use("target"), "host_function")),
                builder.record(
                    entry("parameters", builder.list_new(eval_type(builder), builder.lower_use("type_pointer_void"))),
                    entry("return_type", builder.lower_use("type_void")),
                ),
            ),
        ),
    ]
    assert len(typed) == len(CALLBACK_BOUNDARY)
    return typed


def _target_imports(builder):
    """The target module as `target` (the llvm target built for wasm32) and its wasm32 extension as `wasm32` (the
    imports)."""
    return [
        builder.let("target", builder.import_local("llvm", "llvm_ir_22.atz")),
        builder.let("wasm32", builder.import_local("wasm32", "llvm_wasm32.atz")),
    ]


MODULE = "webidl"
# the import of the JS global object (a Window handle): a set of its own, not a hook kind
GLOBAL = "global"


def _target_of(builder):
    """Field accessor over the target binding `target` (the llvm target), for the type bindings (`bind_types`)."""
    return lambda name: builder.field(builder.use("target"), name)


# The hook kinds webidl_llvm.atz offers as const functions (`webidl.op`, ...): webidl.atz's `hook_kind` variants but
# `global` (the global object is `webidl.global`'s own import, by name).
HOOK_KINDS = [kind for kind in HOOK_KINDS_ALL if kind != "global"]

# The wasm type of a scalar or handle parameter by its abi kind (a string or buffer is its pointer and length, or
# the bytes record when it may be absent: the caller's choice), and of a result (a string or handle result is the
# new handle's i32; a buffer result is refused by `signature`).
WASM_PARAMETER_TYPES = [
    ("handle", "type_i32"),
    ("bool", "type_i1"),
    ("i8", "type_i8"),
    ("u8", "type_u8"),
    ("i16", "type_i16"),
    ("u16", "type_u16"),
    ("i32", "type_i32"),
    ("u32", "type_u32"),
    ("i64", "type_i64"),
    ("u64", "type_u64"),
    ("f32", "type_f32"),
    ("f64", "type_f64"),
]
WASM_RESULT_TYPES = [("void", "type_void"), ("str", "type_i32")] + WASM_PARAMETER_TYPES


def _kind_is(builder, *kinds):
    return variant_is(builder, inner_field(builder, "kind"), *kinds)


def _kind_type(builder, kind, pairs, what):
    """The wasm type `kind` maps to in `pairs` (a module type let, lowered); a kind outside them is impossible here
    (the callers decide strings, buffers and void before)."""
    return builder.match_of(
        kind,
        "__kind",
        builder.module_builder.panic(builder.string("webidl: no " + what + " type for the kind")),
        *[
            entry(variant, builder.module_builder.as_(builder.lower_use(type_name), eval_type(builder)))
            for variant, type_name in pairs
        ],
    )


def _webidl(builder, member):
    return builder.lower(builder.field(builder.use("webidl"), member))


def _string_option_type(builder):
    return builder.call(builder.module_builder.types_option(), string_type(builder))


def _option_types(builder, element, fail):
    """In a hook's host code: option_llvm.atz's types record over the element type `element` (option.types); its errors
    leave by `fail`."""
    return target_builder.unwrap_or(
        builder,
        builder.call(
            builder.lower(builder.field(builder.use("option"), "types")),
            builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("element", element)),
        ),
        fail,
    )


def _option_parameter(builder, out, signature_argument, base, fail):
    """Host statements pushing to `out` the parameter type of the argument `signature_argument`: `base` (the argument's
    own type), in an option when the argument is nullable, in another when it is optional (the import takes the pairs,
    the optional's tag first); the options' errors leave by `fail`."""
    return builder.sequence(
        builder.let("parameter_cell", builder.record(entry("value", base))),
        builder.if_only(
            builder.call_method(signature_argument, "nullable", builder.tuple()),
            builder.module_builder.set(
                builder.field(builder.use("parameter_cell"), "value"),
                builder.field(
                    _option_types(builder, builder.field(builder.use("parameter_cell"), "value"), fail), "type"
                ),
            ),
        ),
        builder.if_only(
            builder.call_method(signature_argument, "optional", builder.tuple()),
            builder.module_builder.set(
                builder.field(builder.use("parameter_cell"), "value"),
                builder.field(
                    _option_types(builder, builder.field(builder.use("parameter_cell"), "value"), fail), "type"
                ),
            ),
        ),
        push(builder, out, builder.field(builder.use("parameter_cell"), "value")),
    )


def _raw_of(builder, name):
    """In a hook's host code: the raw handle type of the interface `name` (an option: none is any handle; an i32 by
    representation), carrying its ancestors' names (so the type needs no spec table where it is used).
    """
    return builder.module_builder.as_(
        construct(
            builder,
            "handle_raw",
            entry("name", name),
            entry("under", builder.lower(builder.use("type_i32"))),
            entry(
                "ancestors",
                builder.match_of(
                    name,
                    "interface_name",
                    None,
                    entry(
                        "some",
                        builder.call(
                            _webidl(builder, "ancestors"),
                            builder.record(
                                entry("table", _webidl(builder, "spec")),
                                entry("interface", builder.use("interface_name")),
                            ),
                        ),
                    ),
                    entry("none", builder.list_new(string_type(builder))),
                ),
            ),
        ),
        eval_type(builder),
    )


def _handle_types(builder, name):
    """In a hook's host code: `{type, own}` of the interface `name` (a host expression), destructor.atz's owned type
    over its raw handle type, destroyed by the release dependency (plain types: destructor.owned_of).
    """
    return builder.call(
        builder.lower(builder.field(builder.use("destructor"), "owned_of")),
        builder.record(
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("under", _raw_of(builder, name)),
            entry(
                "destroy",
                builder.stage(
                    builder.call(lower_times(builder, builder.use("release_dependency"), 2), builder.use("self"))
                ),
            ),
            # a host object handle: of the browser's one thread
            entry("elements", builder.list_new(eval_type(builder))),
        ),
    )


def _handle_result(builder):
    """The result of `webidl.handle`/`handle_any` over the host bindings `raw` and `handle_types` (`_handle_types`): the
    types and the raw handle's option with its constructors (`some` converting its argument as the boundary does).
    """
    return [
        builder.let("option_types", _option_types(builder, builder.use("raw"), target_builder.fail_return(builder))),
        builder.let(
            "some_wrapper",
            lower_wrapper(
                builder,
                construct(
                    builder,
                    "handle_some",
                    entry("element", builder.use("raw")),
                    entry("some", builder.field(builder.use("option_types"), "some")),
                ),
            ),
        ),
        const_result(
            builder,
            ("raw", builder.use("raw")),
            ("type", builder.field(builder.use("handle_types"), "type")),
            ("ref", builder.field(builder.use("handle_types"), "ref")),
            ("mut", builder.field(builder.use("handle_types"), "mut")),
            ("opt", builder.field(builder.use("option_types"), "type")),
            ("some", builder.use("some_wrapper")),
            ("none", builder.field(builder.use("option_types"), "none")),
        ),
    ]


def _some_type(builder, out):
    """`handle_some{element, some}`: the constructor of an option over the raw handle type `element` from a hook
    argument: its argument converted as a hook's argument of the handle type is (an owned handle or a borrow of one as
    the plain handle: `boundary_argument`), then option_llvm.atz's `some`."""
    define_interface(builder, out, "aspect_handle_some")
    define_object(
        builder,
        out,
        "handle_some",
        "webidl handle option constructor",
        builder.record(entry("element", eval_type(builder)), entry("some", builder.module_builder.eval_value())),
    )
    self_type(
        builder,
        out,
        "handle_some",
        builder.concatenate(
            builder.string("webidl some of "), type_description(builder, inner_field(builder, "element"))
        ),
        builder.aspect_dispatch(aspect_id(builder, "function"), aspect_id(builder, "bind")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_handle_some"))
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("handle_some"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", bind_empty(builder, "binding_hook")),
        )
    )
    out.append(builder.implement_interface(builder.use("handle_some"), object_type(builder, "aspect_handle_some")))
    out.append(
        builder.implement_interface(
            builder.use("handle_some"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let("boundary_value", boundary_argument(builder, argument(builder, "argument"))),
                    *call_result(
                        builder,
                        unwrap_code_value_method(
                            builder,
                            const_eval_in(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.stage(
                                    builder.call(
                                        builder.lower(inner_field(builder, "some")),
                                        graft(builder, builder.use("boundary_value")),
                                    )
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _name_argument(builder, what):
    """Host statements of a const function `what` taking an interface name: `name`, the constant string argument."""
    return [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(builder, error_code_value(builder, loc(builder), what + ": argument has no value")),
        ),
        builder.if_only(
            builder.not_(
                has_aspect_type(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("argument_value")),
                    builder.module_builder.eval_aspect_string_const(),
                )
            ),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    what + ": the interface name must be a constant string",
                ),
            ),
        ),
        builder.let(
            "name",
            interface_call(
                builder,
                builder.module_builder.eval_aspect_string_const(),
                "get",
                aspect_of_type(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("argument_value")),
                    builder.module_builder.eval_aspect_string_const(),
                ),
                code_value_value(builder, builder.use("argument_value")),
            ),
        ),
    ]


def _handle_function(builder, out):
    """`webidl.handle(name)`: a const function yielding the handle types of the interface `name`, `{raw, type, ref,
    mut, opt, some, none}`: the raw handle type (one per name: any two are the same type), destructor.atz's owned type
    over it (destroyed by the release import), its borrow types, and the raw handle's option with its constructors.
    The adopting type stays here: a handle is made only by a hook (`handle_adopter`, `_handle_adopter`), the global's by
    `_global_hook`."""
    const_function(
        builder,
        out,
        "handle_definition",
        "webidl.handle",
        body(
            builder,
            *_name_argument(builder, "webidl.handle"),
            builder.let("raw", _raw_of(builder, builder.option_some(string_type(builder), builder.use("name")))),
            builder.let(
                "handle_types", _handle_types(builder, builder.option_some(string_type(builder), builder.use("name")))
            ),
            *_handle_result(builder),
        ),
        definer_name="definer_spec",
    )
    # `webidl.handle_any()`: the handle types of any interface (unions, mixins and the rest JS hands over as a
    # handle), above every named one.
    const_function(
        builder,
        out,
        "handle_any_definition",
        "webidl.handle_any",
        body(
            builder,
            builder.let("raw", _raw_of(builder, builder.option_none(string_type(builder)))),
            builder.let("handle_types", _handle_types(builder, builder.option_none(string_type(builder)))),
            *_handle_result(builder),
        ),
        definer_name="definer_spec",
    )


def _global_hook(builder, out):
    """`webidl.global_hook(())`: a const function of this module only yielding `{hook}`, the owning hook (`hook_owning`)
    of the `global` import (`() -> i32`, the JS global object's handle: a Window, adopted by `_handle_adopter` here, in
    this module's own host code; no adopter leaves the module)."""
    const_function(
        builder,
        out,
        "global_hook_definition",
        "webidl.global_hook",
        body(
            builder,
            builder.let(
                "global_function_type",
                function_type_of(
                    builder,
                    builder.lower(builder.use("target")),
                    [],
                    builder.module_builder.as_(builder.lower_use("type_i32"), eval_type(builder)),
                ),
            ),
            builder.let(
                "global_import_type",
                builder.call(
                    builder.lower(builder.field(builder.use("wasm32"), "host_import_type")),
                    builder.record(
                        entry("module", builder.string(MODULE)),
                        entry("name", builder.string(GLOBAL)),
                        entry("type", builder.use("global_function_type")),
                    ),
                ),
            ),
            const_result(
                builder,
                (
                    "hook",
                    construct(
                        builder,
                        "hook_owning",
                        entry("import_type", builder.use("global_import_type")),
                        entry("name", builder.string(GLOBAL)),
                        entry("take", builder.boolean(False)),
                        entry(
                            "adopt",
                            _handle_adopter(
                                builder, builder.option_some(string_type(builder), builder.string("Window"))
                            ),
                        ),
                    ),
                ),
            ),
        ),
        definer_name="definer_spec",
    )


def _raw_type(builder, out):
    """`handle_raw`: a handle of an interface as a plain value: an i32 by representation (`under`) that converts to i32
    and to the raw handle of any ancestor interface (the spec's `parent` chain; the any handle, name none, is above
    all), and is made from nothing else: a handle value comes only from an import (`handle_adopter`). Two are the same
    type when their names are."""
    description = "webidl handle"
    define_interface(builder, out, "aspect_handle_raw", entry("name", _string_option_type(builder)))
    define_object(
        builder,
        out,
        "handle_raw",
        description,
        builder.record(
            entry("name", _string_option_type(builder)),
            entry("under", eval_type(builder)),
            entry("ancestors", builder.list_type(string_type(builder))),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("handle_raw"),
            object_type(builder, "aspect_handle_raw"),
            entry("name", inner_field(builder, "name")),
        )
    )

    def name_text(name):
        return builder.match_of(
            name, "__name", None, entry("some", builder.use("__name")), entry("none", builder.string_constant("(any)"))
        )

    def same_name(first, second):
        return builder.match_of(
            first,
            "__first",
            None,
            entry(
                "some",
                builder.match_of(
                    second,
                    "__second",
                    None,
                    entry("some", builder.equal(builder.use("__first"), builder.use("__second"))),
                    entry("none", bool_false(builder)),
                ),
            ),
            entry(
                "none",
                builder.match_of(
                    second,
                    "__second",
                    None,
                    entry("some", bool_false(builder)),
                    entry("none", builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                ),
            ),
        )

    self_type(
        builder,
        out,
        "handle_raw",
        builder.concatenate(builder.string("webidl handle "), name_text(inner_field(builder, "name"))),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "bind")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "initial_bind")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "aspect_handle_raw_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
            ],
            type_aspect(builder, xx(builder), inner_field(builder, "under"), argument(builder, "key")),
        ),
        # From itself only: an i32 never becomes a handle, nor an ancestor's handle a descendant's (the checked
        # downcast is the `cast` hook kind, a new handle the JS side made after testing the object's interface).
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), inner_field(builder, "under"), argument(builder, "dest_type")),
                return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
            ),
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "dest_type"), "aspect_handle_raw")),
                return_method(builder, bool_false(builder)),
            ),
            builder.let(
                "destination_name",
                builder.match_of(
                    aspect_call(builder, xx(builder), argument(builder, "dest_type"), "aspect_handle_raw", "name"),
                    "found_name",
                    None,
                    entry("some", builder.use("found_name")),
                    entry(
                        "none",
                        return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                    ),
                ),
            ),
            builder.foreach(
                inner_field(builder, "ancestors"),
                "ancestor",
                builder.if_only(
                    builder.equal(builder.use("ancestor"), builder.use("destination_name")),
                    return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                ),
            ),
            builder.return_(bool_false(builder)),
        ),
        body(
            builder,
            builder.return_(
                ok_code_value(builder, retag_values(builder, argument(builder, "cv"), argument(builder, "dest_type")))
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_handle_raw"),
                    same_name(
                        inner_field(builder, "name"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_handle_raw", "name"),
                    ),
                )
            ),
        ),
    )
    handle_binding(builder, out, "binding_handle_raw", description + " binding")
    handle_binds(builder, out, "handle_raw", "under", "binding_handle_raw", description)


def _adopt_type(builder, out):
    """`handle_adopter{under, via, own}`: what a hook makes of an import's result, a callable of this module only (an
    app never turns a value into a handle): its argument converted to `under` (the boundary's type), a dynamic value
    viewed as `via` (values.atz's retag: the raw handle type of the result's interface, an i32 by representation),
    then converted to `own` (the handle's adopting type: the result is the owned handle). A scalar result is all three
    its own type."""
    callable_type(
        builder,
        out,
        "handle_adopter",
        builder.concatenate(builder.string("webidl adopt "), type_description(builder, inner_field(builder, "own"))),
        [entry("under", eval_type(builder)), entry("via", eval_type(builder)), entry("own", eval_type(builder))],
        None,
        "binding_hook",
        [
            builder.let(
                "under_value",
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), inner_field(builder, "under"), argument(builder, "argument")
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    builder.call(
                        builder.lower(builder.field(builder.use("values"), "is_dynamic_value")),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("cv", builder.use("under_value")),
                        ),
                    )
                ),
                return_method(
                    builder,
                    error_code_value(builder, loc(builder), "webidl adopt: only a dynamic value becomes a handle"),
                ),
            ),
            builder.return_(
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    inner_field(builder, "own"),
                    retag_values(builder, builder.use("under_value"), inner_field(builder, "via")),
                )
            ),
        ],
    )


def _adopter(builder, under, via, own):
    """In a hook's host code: the `handle_adopter` type object over the host type expressions."""
    return construct(builder, "handle_adopter", entry("under", under), entry("via", via), entry("own", own))


def _handle_adopter(builder, name):
    """In a hook's host code: the `handle_adopter` making an owned handle of the interface `name` (an option: none is
    any handle) of an import's i32."""
    return _adopter(
        builder,
        builder.lower(builder.use("type_i32")),
        _raw_of(builder, name),
        builder.field(_handle_types(builder, name), "own"),
    )


def _cast_ref_types(builder, out):
    """The borrow cast: `hook_cast_borrow{import_type, name, argument_type, pointer, option, some, none, under, owned}`,
    a `cast_ref` hook (the import `import_type` named `name`, testing whether any handle's object implements the
    interface), and `cast_borrow{option, element}`, what its call yields (`none_variant` the option's `none` variant).

    The hook takes a borrow of any handle (a reference to an owned handle's binding, a borrow of one): the argument
    converts to `argument_type`, the shared borrow of the any handle (the pointer to a handle's place, an upcast keeping
    the argument's provenance: lifetimes.atz), the import tests the handle that place holds, and the result is an option
    of that pointer (`option` over `pointer`, `some`/`none` its constructors' lowering wrappers): no new handle, one JS
    call. The result's type is a `cast_borrow` whose `some` payload is the shared borrow of the interface's owned handle
    (`under` its raw handle, `owned` its owned type) over the same place, with the argument's provenance: binding it
    borrows the argument's root, so it cannot outlive the handle it was cast from. A bound `cast_borrow` borrows that
    root itself (`payload_borrow_bind`) until it drops, so `let` binds it; leaving the function, a frame or a call's
    argument hold are the payload borrow's (refused or held as the borrow is)."""
    # The result: the option's representation and match, the `some` payload retagged as the borrow `element`.
    variant_type = builder.module_builder.builtin("types", "aspect_union_variant")
    define_interface(
        builder, out, "aspect_cast_borrow", entry("option", eval_type(builder)), entry("element", eval_type(builder))
    )
    define_object(
        builder,
        out,
        "cast_borrow",
        "webidl borrow cast",
        builder.record(
            entry("option", eval_type(builder)),
            entry("element", eval_type(builder)),
            entry("none_variant", variant_type),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("cast_borrow"),
            object_type(builder, "aspect_cast_borrow"),
            entry("option", inner_field(builder, "option")),
            entry("element", inner_field(builder, "element")),
        )
    )
    union_type = aspect_interface(builder, "union")
    self_type(
        builder,
        out,
        "cast_borrow",
        builder.concatenate(
            builder.string("webidl borrow cast to "), type_description(builder, inner_field(builder, "element"))
        ),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "union")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "aspect_cast_borrow_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                # bound tracked (borrows.py's `payload_borrow_bind`), never assigned (the new value's borrow would
                # not be registered: bind another)
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "bind")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "initial_bind")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "set")),
                    builder.option_none(builder.module_builder.types_aspect()),
                ),
                # leaving its function, escaping into a frame and a call's argument hold are the payload borrow's
                *[
                    (
                        builder.equal(
                            argument(builder, "key"),
                            builder.lower(builder.field(builder.use("values"), aspect_id_name)),
                        ),
                        type_aspect(builder, xx(builder), inner_field(builder, "element"), argument(builder, "key")),
                    )
                    for aspect_id_name in ["leaves_aspect_id", "escape_aspect_id", "argument_aspect_id"]
                ],
            ],
            type_aspect(builder, xx(builder), inner_field(builder, "option"), argument(builder, "key")),
        ),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_cast_borrow"),
                    and_bool(
                        builder,
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "option"),
                            aspect_call(
                                builder, xx(builder), argument(builder, "other"), "aspect_cast_borrow", "option"
                            ),
                        ),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "element"),
                            aspect_call(
                                builder, xx(builder), argument(builder, "other"), "aspect_cast_borrow", "element"
                            ),
                        ),
                    ),
                )
            ),
        ),
    )

    def inner():
        return aspect_of_type(builder, xx(builder), inner_field(builder, "option"), union_type)

    def inner_call(method):
        return interface_call(
            builder,
            union_type,
            method,
            inner(),
            builder.record(
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("base", retag_values(builder, argument(builder, "base"), inner_field(builder, "option"))),
                entry("variant_index", argument(builder, "variant_index")),
            ),
        )

    out.append(
        builder.implement_interface(
            builder.use("cast_borrow"),
            union_type,
            entry(
                "variants",
                builder.list_new(
                    builder.module_builder.builtin("types", "aspect_union_variant"),
                    builder.call(
                        builder.eval_builtin("aspect_union_variant"),
                        builder.record(
                            entry(
                                "key",
                                builder.module_builder.as_(
                                    builder.string("some"), builder.module_builder.types_constkey()
                                ),
                            ),
                            entry("type", inner_field(builder, "element")),
                        ),
                    ),
                    inner_field(builder, "none_variant"),
                ),
            ),
            entry("test", body(builder, builder.return_(inner_call("test")))),
            entry(
                "extract",
                body(
                    builder,
                    builder.let("extracted", unwrap_code_value_method(builder, inner_call("extract"))),
                    builder.if_only(
                        builder.equal(argument(builder, "variant_index"), builder.int_of(0)),
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                retag_values(builder, builder.use("extracted"), inner_field(builder, "element")),
                            ),
                        ),
                    ),
                    builder.return_(ok_code_value(builder, builder.use("extracted"))),
                ),
            ),
        )
    )
    borrows.payload_borrow_bind(
        builder, out, "cast_borrow", inner_field(builder, "option"), inner_field(builder, "element")
    )
    define_interface(builder, out, "aspect_hook_cast_borrow")
    define_object(
        builder,
        out,
        "hook_cast_borrow",
        "webidl borrow cast hook",
        builder.record(
            entry("import_type", eval_type(builder)),
            entry("name", string_type(builder)),
            entry("argument_type", eval_type(builder)),
            entry("pointer", eval_type(builder)),
            entry("option", eval_type(builder)),
            entry("some", builder.module_builder.eval_value()),
            entry("none", builder.module_builder.eval_value()),
            entry("under", eval_type(builder)),
            entry("owned", eval_type(builder)),
        ),
    )
    self_type(
        builder,
        out,
        "hook_cast_borrow",
        builder.concatenate(builder.string("webidl borrow cast hook "), inner_field(builder, "name")),
        builder.aspect_dispatch(aspect_id(builder, "function"), aspect_id(builder, "bind")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_hook_cast_borrow")),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("hook_cast_borrow"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", bind_empty(builder, "binding_hook")),
        )
    )
    out.append(
        builder.implement_interface(builder.use("hook_cast_borrow"), object_type(builder, "aspect_hook_cast_borrow"))
    )
    out.append(
        builder.implement_interface(
            builder.use("hook_cast_borrow"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let(
                        "argument_borrow",
                        unwrap_code_value_method(
                            builder,
                            cast_value(
                                builder,
                                xx(builder),
                                loc(builder),
                                inner_field(builder, "argument_type"),
                                argument(builder, "argument"),
                            ),
                        ),
                    ),
                    builder.let("argument_borrow_type", code_value_value_type(builder, builder.use("argument_borrow"))),
                    builder.let(
                        "pointer_code_value",
                        retag_values(builder, builder.use("argument_borrow"), inner_field(builder, "pointer")),
                    ),
                    builder.let(
                        "function_value",
                        code_value_of(
                            builder,
                            code_none(builder, loc(builder)),
                            builder.call(builder.eval_builtin("value_empty"), inner_field(builder, "import_type")),
                        ),
                    ),
                    builder.let(
                        "result",
                        unwrap_code_value_method(
                            builder,
                            const_eval_in(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.stage(
                                    builder.module_builder.labeled(
                                        "hook_call",
                                        builder.sequence(
                                            builder.let("__pointer", graft(builder, builder.use("pointer_code_value"))),
                                            builder.module_builder.return_to(
                                                "hook_call",
                                                builder.if_else(
                                                    builder.call(
                                                        graft(builder, builder.use("function_value")),
                                                        target_builder.pointer_at(
                                                            builder, builder.use("__pointer"), builder.number(0)
                                                        ),
                                                    ),
                                                    builder.call(
                                                        builder.lower(inner_field(builder, "some")),
                                                        builder.use("__pointer"),
                                                    ),
                                                    builder.call(
                                                        builder.lower(inner_field(builder, "none")), builder.tuple()
                                                    ),
                                                ),
                                            ),
                                        ),
                                    )
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "element",
                        borrows.borrow_type(
                            builder,
                            borrows.borrow_type_field(builder, builder.use("argument_borrow_type"), "kind"),
                            inner_field(builder, "under"),
                            builder.option_some(eval_type(builder), inner_field(builder, "owned")),
                            builder.boolean(True),
                            borrows.borrow_type_field(builder, builder.use("argument_borrow_type"), "origin"),
                            borrows.borrow_type_field(builder, builder.use("argument_borrow_type"), "path"),
                            builder.option_none(int_type(builder)),
                            loans=borrows.borrow_type_field(builder, builder.use("argument_borrow_type"), "loans"),
                        ),
                    ),
                    # the converted argument is consumed: the payload borrow takes its provenance
                    borrows.reservation_end(builder, builder.use("argument_borrow_type")),
                    *call_result(
                        builder,
                        retag_values(
                            builder,
                            builder.use("result"),
                            construct(
                                builder,
                                "cast_borrow",
                                entry("option", inner_field(builder, "option")),
                                entry("element", builder.use("element")),
                                # the option's `none` variant, as it is
                                entry(
                                    "none_variant",
                                    builder.call_method(
                                        interface_call_no_argument(
                                            builder,
                                            aspect_interface(builder, "union"),
                                            "variants",
                                            aspect_of_type(
                                                builder,
                                                xx(builder),
                                                inner_field(builder, "option"),
                                                aspect_interface(builder, "union"),
                                            ),
                                        ),
                                        "get",
                                        builder.int_of(1),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _hook_name(builder, name, fail):
    """Host statements binding `name` to the string of the binding hook argument's field `name` (`fields`); its
    errors leave by `fail`."""
    return [
        builder.let(
            name + "_code_value",
            target_builder.unwrap_or(
                builder, builder.call_method(builder.use("fields"), "get", builder.string(name)), fail
            ),
        ),
        builder.let(
            name,
            target_builder.unwrap_or(
                builder,
                as_eresult(
                    builder,
                    host_call_record(
                        builder,
                        "host_string",
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("cv", builder.use(name + "_code_value")),
                    ),
                    string_type(builder),
                ),
                fail,
            ),
        ),
    ]


# The module of the type objects and hooks (`module(builder, "types")`): the module imports it as `type_stage` and
# builds the exported surface over it.
TYPES_FILE = "webidl_llvm_types.atz"


def module(builder, part="hooks"):
    """The webidl llvm hooks module (`part` "hooks"), or the module of its types (`part` "types", `TYPES_FILE`)."""
    out = []
    out.extend(_target_imports(builder))
    out.append(builder.let("webidl", builder.import_local("webidl", "webidl.atz")))
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_types(builder, out, _target_of(builder))
    out.append(
        builder.let(
            "bytes_type",
            builder.call(
                builder.field(builder.use("target"), "tuple"),
                builder.tuple(builder.use("type_pointer_u8"), builder.use("type_usize")),
            ),
        )
    )
    # The release import's type, raised (an import's type must be a constant), and the import.
    release_setup = []
    release_setup.append(_target_imports(builder)[0])
    bind_types(builder, release_setup, _target_of(builder))
    release_setup.append(
        builder.let(
            "release_type",
            builder.call(
                builder.field(builder.use("target"), "function"),
                builder.record(
                    entry("parameters", builder.tuple(builder.use("type_i32"))),
                    entry("return_type", builder.use("type_void")),
                ),
            ),
        )
    )
    release_setup.append(builder.return_(builder.record(entry("release_type", builder.use("release_type")))))
    out.append(builder.let("release_stage", builder.lower(builder.module_builder.sequence(release_setup))))
    out.append(builder.let("release_type", builder.field(builder.use("release_stage"), "release_type")))
    out.append(
        builder.let(
            "release",
            builder.call(
                builder.field(builder.use("wasm32"), "import_function"),
                builder.record(
                    entry("module", builder.string(MODULE)),
                    entry("name", builder.string("release")),
                    entry("type", builder.use("release_type")),
                ),
            ),
        )
    )
    # The release as a dependency (a callable type, so owned handle types are made as plain types).
    out.append(
        builder.let(
            "release_dependency",
            builder.call(
                builder.field(builder.use("target"), "function_dependency"),
                builder.record(
                    entry("name", builder.string("webidl_release")),
                    entry("parameters", builder.tuple(builder.string("handle"))),
                    entry("type", builder.use("release_type")),
                    entry(
                        "body",
                        builder.stage(builder.call(builder.lower(builder.use("release")), builder.use("handle"))),
                    ),
                ),
            ),
        )
    )
    out.append(builder.let("definer", builder.define()))
    # The definitions that read the spec table (the hook kinds, `webidl.handle`) are a set of their own: the hooks
    # and handle types a module makes and exports reach only `definer`, so an importer never loads the table.
    out.append(builder.let("definer_spec", builder.define()))
    out.append(builder.option_type_let())
    define_empty_binding(builder, out, "binding_hook", "webidl hook binding")
    member_kind_type = builder.field(builder.use("webidl"), "hook_kind_type")
    define_interface(builder, out, "aspect_hook_kind", entry("kind", member_kind_type), definer_name="definer_spec")
    define_object(
        builder,
        out,
        "hook_kind",
        "webidl binding hook",
        builder.record(entry("kind", member_kind_type)),
        definer_name="definer_spec",
    )
    # A hook returning a handle: calls the import (rebuilt from its type and name), then adopts the i32 as an owned
    # handle of the returned interface (`adopt`, a `handle_adopter`). A callback hook (`take`) takes its argument, the
    # owned callback (closure.callback_of), by move: the import gets its plain triple and the handle owns the closure.
    define_interface(builder, out, "aspect_hook_owning")
    define_object(
        builder,
        out,
        "hook_owning",
        "webidl owning hook",
        builder.record(
            entry("import_type", eval_type(builder)),
            entry("name", string_type(builder)),
            entry("adopt", eval_type(builder)),
            entry("take", bool_type(builder)),
        ),
    )
    _raw_type(builder, out)
    _adopt_type(builder, out)
    _some_type(builder, out)
    out.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    out.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    # The borrow machinery (lifetimes.atz) under the names borrows.py's builders use: the borrow cast's payload.
    out.append(builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE_SYS)))
    borrows.bind_exports(builder, out, builder.use("lifetimes"))
    _handle_function(builder, out)
    _global_hook(builder, out)
    _cast_ref_types(builder, out)
    self_type(
        builder,
        out,
        "hook_owning",
        builder.concatenate(builder.string("webidl owning hook "), inner_field(builder, "name")),
        builder.aspect_dispatch(aspect_id(builder, "function"), aspect_id(builder, "bind")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_hook_owning"))
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("hook_owning"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", bind_empty(builder, "binding_hook")),
        )
    )
    out.append(builder.implement_interface(builder.use("hook_owning"), object_type(builder, "aspect_hook_owning")))
    out.append(
        builder.implement_interface(
            builder.use("hook_owning"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    # The caller's context may be a target function body (no builtins), so the string is made here.
                    builder.let(
                        "function_value",
                        code_value_of(
                            builder,
                            code_none(builder, loc(builder)),
                            builder.call(builder.eval_builtin("value_empty"), inner_field(builder, "import_type")),
                        ),
                    ),
                    *call_result(
                        builder,
                        unwrap_code_value_method(
                            builder,
                            const_eval_in(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.if_else(
                                    inner_field(builder, "take"),
                                    builder.module_builder.as_(
                                        builder.stage(
                                            builder.module_builder.labeled(
                                                "hook_call",
                                                builder.sequence(
                                                    builder.let(
                                                        "__callback", graft(builder, argument(builder, "argument"))
                                                    ),
                                                    builder.module_builder.return_to(
                                                        "hook_call",
                                                        builder.call(
                                                            builder.lower(
                                                                lower_wrapper(builder, inner_field(builder, "adopt"))
                                                            ),
                                                            builder.call(
                                                                graft(builder, builder.use("function_value")),
                                                                target_builder.sys_forget(
                                                                    builder,
                                                                    builder.use("__callback"),
                                                                    lower_times(
                                                                        builder,
                                                                        builder.field(
                                                                            builder.use("destructor"), "forget_key"
                                                                        ),
                                                                        2,
                                                                    ),
                                                                ),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            )
                                        ),
                                        builder.module_builder.types_expr(),
                                    ),
                                    builder.module_builder.as_(
                                        builder.stage(
                                            builder.call(
                                                builder.lower(lower_wrapper(builder, inner_field(builder, "adopt"))),
                                                builder.call(
                                                    graft(builder, builder.use("function_value")),
                                                    graft(builder, argument(builder, "argument")),
                                                ),
                                            )
                                        ),
                                        builder.module_builder.types_expr(),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    # A hook with a nullable result: calls the import (yielding the option's pair), adopts the payload (`adopt`, a
    # `handle_adopter`: an owned handle, or the scalar as itself) and makes the option through its `of` constructor.
    define_interface(builder, out, "aspect_hook_optional")
    define_object(
        builder,
        out,
        "hook_optional",
        "webidl optional hook",
        builder.record(
            entry("import_type", eval_type(builder)),
            entry("name", string_type(builder)),
            entry("option_of", builder.module_builder.eval_value()),
            entry("adopt", eval_type(builder)),
        ),
    )
    self_type(
        builder,
        out,
        "hook_optional",
        builder.concatenate(builder.string("webidl optional hook "), inner_field(builder, "name")),
        builder.aspect_dispatch(aspect_id(builder, "function"), aspect_id(builder, "bind")),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_hook_optional")),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("hook_optional"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", bind_empty(builder, "binding_hook")),
        )
    )
    out.append(builder.implement_interface(builder.use("hook_optional"), object_type(builder, "aspect_hook_optional")))
    out.append(
        builder.implement_interface(
            builder.use("hook_optional"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let(
                        "function_value",
                        code_value_of(
                            builder,
                            code_none(builder, loc(builder)),
                            builder.call(builder.eval_builtin("value_empty"), inner_field(builder, "import_type")),
                        ),
                    ),
                    *call_result(
                        builder,
                        unwrap_code_value_method(
                            builder,
                            const_eval_in(
                                builder,
                                xx(builder),
                                loc(builder),
                                builder.stage(
                                    builder.module_builder.labeled(
                                        "hook_call",
                                        builder.sequence(
                                            builder.let(
                                                "__result",
                                                builder.call(
                                                    graft(builder, builder.use("function_value")),
                                                    graft(builder, argument(builder, "argument")),
                                                ),
                                            ),
                                            builder.module_builder.return_to(
                                                "hook_call",
                                                builder.call(
                                                    builder.lower(inner_field(builder, "option_of")),
                                                    builder.tuple(
                                                        builder.module_builder.field(
                                                            builder.use("__result"), builder.number(0)
                                                        ),
                                                        builder.call(
                                                            builder.lower(
                                                                lower_wrapper(builder, inner_field(builder, "adopt"))
                                                            ),
                                                            builder.module_builder.field(
                                                                builder.use("__result"), builder.number(1)
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    )
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    self_type(
        builder,
        out,
        "hook_kind",
        builder.concatenate(
            builder.string("webidl "), kind_name(builder, inner_field(builder, "kind"), HOOK_KINDS_ALL)
        ),
        builder.aspect_dispatch(
            lower_use(builder, "aspect_hook_kind_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
        ),
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_hook_kind")),
                return_method(builder, bool_false(builder)),
            ),
            builder.return_(
                kind_equal(
                    builder,
                    inner_field(builder, "kind"),
                    aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_hook_kind", "kind"),
                    HOOK_KINDS_ALL,
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("hook_kind"),
            object_type(builder, "aspect_hook_kind"),
            entry("kind", inner_field(builder, "kind")),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("hook_kind"),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", bind_empty(builder, "binding_hook")),
        )
    )

    function_definition(
        builder,
        out,
        "webidl",
        "host_string",
        builder.record(
            entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("cv", code_value_type(builder))
        ),
        string_type(builder),
    )
    function_fails(builder, "host_string")
    function_implementation(
        builder,
        out,
        "host_string",
        body(
            builder,
            builder.let(
                "evaluated",
                must_ok(
                    builder,
                    const_eval_in(
                        builder, xx(builder), loc(builder), builder.stage(graft(builder, argument(builder, "cv")))
                    ),
                ),
            ),
            builder.let(
                "string_aspect",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("evaluated")),
                    builder.module_builder.eval_aspect_string_const(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("string_aspect"), "is_some")),
                fail_error(builder, loc(builder), "webidl: iface and member must be strings"),
            ),
            builder.return_(
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_string_const(),
                    "get",
                    builder.field(builder.use("string_aspect"), "value"),
                    code_value_value(builder, builder.use("evaluated")),
                )
            ),
        ),
    )

    out.append(
        builder.implement_interface(
            builder.use("hook_kind"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let("kind", inner_field(builder, "kind")),
                    builder.let("argument_value", argument(builder, "argument")),
                    builder.if_only(
                        builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
                        return_method(
                            builder, error_code_value(builder, loc(builder), "webidl: hook argument has no value")
                        ),
                    ),
                    builder.let(
                        "record_aspect",
                        aspect_lookup(
                            builder,
                            xx(builder),
                            code_value_value_type(builder, builder.use("argument_value")),
                            aspect_interface(builder, "record"),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("record_aspect"), "is_some")),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                "webidl: hook argument must be {iface, member}",
                            ),
                        ),
                    ),
                    builder.let(
                        "fields",
                        interface_call(
                            builder,
                            aspect_interface(builder, "record"),
                            "take_fields",
                            builder.field(builder.use("record_aspect"), "value"),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("value", code_value_value(builder, builder.use("argument_value"))),
                            ),
                        ),
                    ),
                    # the interface and the member are both read before any failure leaves: the errors of both
                    # are the call's
                    target_builder.gather_let(builder, "__hook_argument_collector"),
                    target_builder.part_option(
                        builder,
                        "__hook_argument_collector",
                        "iface",
                        string_type(builder),
                        lambda fail: _hook_name(builder, "iface", fail),
                    ),
                    builder.let("member_cell", builder.record(entry("value", builder.string_constant("constructor")))),
                    builder.if_only(
                        builder.not_(_kind_is(builder, "ctor", "cast", "cast_ref")),
                        builder.module_builder.labeled(
                            "__hook_member",
                            builder.sequence(
                                *_hook_name(
                                    builder,
                                    "member",
                                    target_builder.fail_collect(
                                        builder,
                                        "__hook_argument_collector",
                                        builder.module_builder.return_label("__hook_member"),
                                    ),
                                ),
                                builder.module_builder.set(
                                    builder.field(builder.use("member_cell"), "value"), builder.use("member")
                                ),
                            ),
                        ),
                    ),
                    target_builder.fail_gathered(
                        builder, "__hook_argument_collector", target_builder.fail_return(builder)
                    ),
                    target_builder.part_value(builder, "iface"),
                    builder.let("member", builder.field(builder.use("member_cell"), "value")),
                    builder.if_only(
                        _kind_is(builder, "const"),
                        builder.sequence(
                            builder.let(
                                "value",
                                builder.call(
                                    _webidl(builder, "const_value"),
                                    builder.record(
                                        entry(
                                            "table",
                                            builder.lower(builder.field(builder.use("webidl"), "spec")),
                                        ),
                                        entry("interface", builder.use("iface")),
                                        entry("member", builder.use("member")),
                                    ),
                                ),
                            ),
                            return_method(
                                builder,
                                ok_code_value(
                                    builder,
                                    unwrap_code_value_method(
                                        builder,
                                        const_eval_in(
                                            builder,
                                            xx(builder),
                                            loc(builder),
                                            builder.stage(
                                                builder.lower(
                                                    builder.call_method(
                                                        builder.use("value"), "trunc", int_type(builder)
                                                    )
                                                )
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "signature",
                        builder.call(
                            _webidl(builder, "signature"),
                            builder.record(
                                entry("table", builder.lower(builder.field(builder.use("webidl"), "spec"))),
                                entry("interface", builder.use("iface")),
                                # a callback's member is the event type of a listener for one ("": any event)
                                entry(
                                    "member",
                                    builder.if_else(
                                        or_bool(
                                            builder,
                                            _kind_is(builder, "cast", "cast_ref"),
                                            and_bool(
                                                builder,
                                                _kind_is(builder, "callback"),
                                                builder.equal(builder.use("member"), builder.string("")),
                                            ),
                                        ),
                                        builder.option_none(string_type(builder)),
                                        builder.option_some(string_type(builder), builder.use("member")),
                                    ),
                                ),
                                entry("kind", builder.use("kind")),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.call_method(builder.use("signature"), "ok", builder.tuple())),
                        return_method(
                            builder,
                            error_code_value(
                                builder,
                                loc(builder),
                                builder.concatenate(
                                    builder.string("webidl: "),
                                    builder.call_method(builder.use("signature"), "error", builder.tuple()),
                                ),
                            ),
                        ),
                    ),
                    # The parameter types: handles as the raw handle type of their interface, the rest by kind.
                    builder.let("parameters", builder.list_new(eval_type(builder))),
                    builder.if_only(
                        builder.call_method(builder.use("signature"), "self", builder.tuple()),
                        push(
                            builder,
                            builder.use("parameters"),
                            _raw_of(
                                builder,
                                builder.option_some(
                                    string_type(builder),
                                    builder.call_method(builder.use("signature"), "interface", builder.tuple()),
                                ),
                            ),
                        ),
                    ),
                    # A callback hook's one parameter: the owned callback's `(call, object, destroy)` triple
                    # (closure.callback_of, taken by move),
                    # the call's function type derived from the callback's signature: the object pointer, then its
                    # arguments (a handle or a string as a new owned handle of its interface, an optional or nullable
                    # one as an option of it) as one parameter (a tuple of them when several), and its scalar result.
                    builder.if_only(
                        _kind_is(builder, "callback"),
                        builder.sequence(
                            builder.let("callback_parameters", builder.list_new(eval_type(builder))),
                            # the arguments (the first buffer one) and the result are checked before any failure
                            # leaves: the errors of both are the hook's
                            target_builder.gather_let(builder, "__callback_collector"),
                            builder.module_builder.labeled(
                                "__callback_arguments",
                                builder.sequence(
                                    builder.foreach(
                                        builder.call_method(
                                            builder.use("signature"), "callback_arguments", builder.tuple()
                                        ),
                                        "callback_argument",
                                        builder.sequence(
                                            builder.if_only(
                                                variant_is(
                                                    builder,
                                                    builder.call_method(
                                                        builder.use("callback_argument"), "kind", builder.tuple()
                                                    ),
                                                    "buf",
                                                ),
                                                target_builder.fail_collect(
                                                    builder,
                                                    "__callback_collector",
                                                    builder.module_builder.return_label("__callback_arguments"),
                                                )(
                                                    builder.concatenate(
                                                        builder.string(
                                                            "webidl: buffer callback arguments are not supported: "
                                                        ),
                                                        builder.use("iface"),
                                                    )
                                                ),
                                            ),
                                            _option_parameter(
                                                builder,
                                                builder.use("callback_parameters"),
                                                builder.use("callback_argument"),
                                                builder.if_else(
                                                    variant_is(
                                                        builder,
                                                        builder.call_method(
                                                            builder.use("callback_argument"), "kind", builder.tuple()
                                                        ),
                                                        "handle",
                                                        "str",
                                                    ),
                                                    builder.field(
                                                        _handle_types(
                                                            builder,
                                                            builder.call_method(
                                                                builder.use("callback_argument"),
                                                                "interface",
                                                                builder.tuple(),
                                                            ),
                                                        ),
                                                        "type",
                                                    ),
                                                    _kind_type(
                                                        builder,
                                                        builder.call_method(
                                                            builder.use("callback_argument"), "kind", builder.tuple()
                                                        ),
                                                        WASM_PARAMETER_TYPES,
                                                        "parameter",
                                                    ),
                                                ),
                                                target_builder.fail_collect(
                                                    builder,
                                                    "__callback_collector",
                                                    builder.module_builder.return_label("__callback_arguments"),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            builder.let(
                                "callback_result_kind",
                                builder.call_method(builder.use("signature"), "callback_return", builder.tuple()),
                            ),
                            builder.if_only(
                                variant_is(builder, builder.use("callback_result_kind"), "handle", "str", "buf"),
                                target_builder.fail_collect(builder, "__callback_collector", builder.sequence())(
                                    builder.concatenate(
                                        builder.string("webidl: callback result of kind "),
                                        kind_name(builder, builder.use("callback_result_kind"), TYPE_KINDS),
                                        builder.string(" is not supported: "),
                                        builder.use("iface"),
                                    )
                                ),
                            ),
                            target_builder.fail_gathered(
                                builder, "__callback_collector", target_builder.fail_return(builder)
                            ),
                            builder.let(
                                "callback_result_type",
                                _kind_type(builder, builder.use("callback_result_kind"), WASM_RESULT_TYPES, "result"),
                            ),
                            count_let(builder, "callback_parameter_count"),
                            count_loop(builder, "callback_parameter_count", builder.use("callback_parameters")),
                            builder.let(
                                "function_parameters",
                                builder.list_new(eval_type(builder), builder.lower_use("type_pointer_void")),
                            ),
                            builder.if_only(
                                builder.equal(
                                    builder.field(builder.use("callback_parameter_count"), "value"), builder.int_of(1)
                                ),
                                push(
                                    builder,
                                    builder.use("function_parameters"),
                                    builder.call_method(builder.use("callback_parameters"), "get", builder.int_of(0)),
                                ),
                            ),
                            builder.if_only(
                                builder.module_builder.operator_gt(
                                    builder.field(builder.use("callback_parameter_count"), "value"), builder.int_of(1)
                                ),
                                push(
                                    builder,
                                    builder.use("function_parameters"),
                                    builder.call(
                                        builder.lower(builder.field(builder.use("target"), "host_tuple")),
                                        builder.use("callback_parameters"),
                                    ),
                                ),
                            ),
                            builder.let(
                                "call_function_type",
                                builder.call(
                                    builder.lower(builder.field(builder.use("target"), "host_function")),
                                    builder.record(
                                        entry("parameters", builder.use("function_parameters")),
                                        entry("return_type", builder.use("callback_result_type")),
                                    ),
                                ),
                            ),
                            # the boundary's three i32s (webidl.atz's `CALLBACK_BOUNDARY`) typed: the call's function
                            # reference, the object pointer and the destroy's function reference
                            push(
                                builder,
                                builder.use("parameters"),
                                builder.call(
                                    builder.lower(builder.field(builder.use("target"), "host_tuple")),
                                    builder.list_new(
                                        eval_type(builder),
                                        *_callback_triple(builder, builder.use("call_function_type")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    # every argument's parameter type is made before any failure leaves: the errors of all of them
                    # are the hook's
                    target_builder.gather_let(builder, "__argument_collector"),
                    builder.if_only(
                        builder.not_(_kind_is(builder, "callback")),
                        builder.foreach(
                            builder.call_method(builder.use("signature"), "args", builder.tuple()),
                            "signature_argument",
                            builder.sequence(
                                builder.let(
                                    "argument_kind",
                                    builder.call_method(builder.use("signature_argument"), "kind", builder.tuple()),
                                ),
                                builder.let(
                                    "argument_bytes", variant_is(builder, builder.use("argument_kind"), "str", "buf")
                                ),
                                builder.let(
                                    "absent_able",
                                    or_bool(
                                        builder,
                                        builder.call_method(
                                            builder.use("signature_argument"), "optional", builder.tuple()
                                        ),
                                        builder.call_method(
                                            builder.use("signature_argument"), "nullable", builder.tuple()
                                        ),
                                    ),
                                ),
                                # a required string or buffer is its two parameters; any other argument is one
                                builder.if_else(
                                    and_bool(
                                        builder, builder.use("argument_bytes"), builder.not_(builder.use("absent_able"))
                                    ),
                                    builder.sequence(
                                        push(builder, builder.use("parameters"), builder.lower_use("type_pointer_u8")),
                                        push(builder, builder.use("parameters"), builder.lower_use("type_usize")),
                                    ),
                                    builder.module_builder.labeled(
                                        "__argument_option",
                                        builder.sequence(
                                            _option_parameter(
                                                builder,
                                                builder.use("parameters"),
                                                builder.use("signature_argument"),
                                                builder.if_else(
                                                    builder.use("argument_bytes"),
                                                    builder.module_builder.as_(
                                                        builder.lower_use("bytes_type"), eval_type(builder)
                                                    ),
                                                    builder.if_else(
                                                        variant_is(builder, builder.use("argument_kind"), "handle"),
                                                        # a borrow cast's import takes the handle its argument's
                                                        # place holds as the i32 it is (hook_cast_borrow)
                                                        builder.if_else(
                                                            _kind_is(builder, "cast_ref"),
                                                            builder.module_builder.as_(
                                                                builder.lower_use("type_i32"), eval_type(builder)
                                                            ),
                                                            _raw_of(
                                                                builder,
                                                                builder.call_method(
                                                                    builder.use("signature_argument"),
                                                                    "interface",
                                                                    builder.tuple(),
                                                                ),
                                                            ),
                                                        ),
                                                        _kind_type(
                                                            builder,
                                                            builder.use("argument_kind"),
                                                            WASM_PARAMETER_TYPES,
                                                            "parameter",
                                                        ),
                                                    ),
                                                ),
                                                target_builder.fail_collect(
                                                    builder,
                                                    "__argument_collector",
                                                    builder.module_builder.return_label("__argument_option"),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    target_builder.fail_gathered(builder, "__argument_collector", target_builder.fail_return(builder)),
                    builder.let(
                        "result_out", builder.call_method(builder.use("signature"), "return_out", builder.tuple())
                    ),
                    builder.let(
                        "result_kind", builder.call_method(builder.use("signature"), "return_kind", builder.tuple())
                    ),
                    builder.let("result_handle", variant_is(builder, builder.use("result_kind"), "handle", "str")),
                    builder.let(
                        "result_type",
                        builder.if_else(
                            builder.use("result_out"),
                            builder.call(
                                builder.lower(builder.field(builder.use("target"), "host_tuple")),
                                builder.list_new(
                                    eval_type(builder),
                                    builder.module_builder.as_(builder.lower_use("type_i32"), eval_type(builder)),
                                    _kind_type(builder, builder.use("result_kind"), WASM_RESULT_TYPES, "result"),
                                ),
                            ),
                            _kind_type(builder, builder.use("result_kind"), WASM_RESULT_TYPES, "result"),
                        ),
                    ),
                    builder.let(
                        "function_type",
                        builder.call(
                            builder.lower(builder.field(builder.use("target"), "host_function")),
                            builder.record(
                                entry("parameters", builder.use("parameters")),
                                entry("return_type", builder.use("result_type")),
                            ),
                        ),
                    ),
                    builder.let(
                        "name",
                        builder.call(
                            _webidl(builder, "mangle"),
                            builder.record(
                                entry(
                                    "interface",
                                    builder.call_method(builder.use("signature"), "interface", builder.tuple()),
                                ),
                                entry(
                                    "member", builder.call_method(builder.use("signature"), "member", builder.tuple())
                                ),
                                entry("kind", builder.use("kind")),
                            ),
                        ),
                    ),
                    builder.let(
                        "import_type",
                        builder.call(
                            builder.lower(builder.field(builder.use("wasm32"), "host_import_type")),
                            builder.record(
                                entry("module", builder.string(MODULE)),
                                entry("name", builder.use("name")),
                                entry("type", builder.use("function_type")),
                            ),
                        ),
                    ),
                    # A borrow cast: the `hook_cast_borrow` over the import, with the types its calls need (made here,
                    # where the spec table is read).
                    builder.if_only(
                        _kind_is(builder, "cast_ref"),
                        builder.sequence(
                            builder.let(
                                "cast_handle_types",
                                _handle_types(builder, builder.option_some(string_type(builder), builder.use("iface"))),
                            ),
                            builder.let(
                                "cast_any_handle_types",
                                _handle_types(builder, builder.option_none(string_type(builder))),
                            ),
                            builder.let("cast_any_raw", _raw_of(builder, builder.option_none(string_type(builder)))),
                            builder.let(
                                "cast_pointer",
                                borrows.ref_type(
                                    builder, builder.use("cast_any_raw"), borrows.borrow_kind(builder, False)
                                ),
                            ),
                            builder.let(
                                "cast_option_types",
                                _option_types(
                                    builder, builder.use("cast_pointer"), target_builder.fail_return(builder)
                                ),
                            ),
                            return_method(
                                builder,
                                ok_code_value(
                                    builder,
                                    code_value_of(
                                        builder,
                                        code_none(builder, loc(builder)),
                                        builder.call(
                                            builder.eval_builtin("value_object_const"),
                                            builder.record(
                                                entry(
                                                    "type",
                                                    construct(
                                                        builder,
                                                        "hook_cast_borrow",
                                                        entry("import_type", builder.use("import_type")),
                                                        entry("name", builder.use("name")),
                                                        entry(
                                                            "argument_type",
                                                            builder.field(builder.use("cast_any_handle_types"), "ref"),
                                                        ),
                                                        entry("pointer", builder.use("cast_pointer")),
                                                        entry(
                                                            "option",
                                                            builder.field(builder.use("cast_option_types"), "type"),
                                                        ),
                                                        entry(
                                                            "some",
                                                            builder.field(builder.use("cast_option_types"), "some"),
                                                        ),
                                                        entry(
                                                            "none",
                                                            builder.field(builder.use("cast_option_types"), "none"),
                                                        ),
                                                        entry(
                                                            "under",
                                                            _raw_of(
                                                                builder,
                                                                builder.option_some(
                                                                    string_type(builder), builder.use("iface")
                                                                ),
                                                            ),
                                                        ),
                                                        entry(
                                                            "owned",
                                                            builder.field(builder.use("cast_handle_types"), "type"),
                                                        ),
                                                    ),
                                                ),
                                                # The import's name: the data a lifted hook exports (as a string).
                                                entry("data", builder.use("name")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.use("result_out"),
                        builder.sequence(
                            builder.let(
                                "result_handle_types",
                                builder.if_else(
                                    builder.use("result_handle"),
                                    _handle_types(
                                        builder,
                                        builder.call_method(
                                            builder.use("signature"), "return_interface", builder.tuple()
                                        ),
                                    ),
                                    builder.record(
                                        entry(
                                            "type",
                                            _kind_type(
                                                builder, builder.use("result_kind"), WASM_RESULT_TYPES, "result"
                                            ),
                                        ),
                                        entry(
                                            "own",
                                            _kind_type(
                                                builder, builder.use("result_kind"), WASM_RESULT_TYPES, "result"
                                            ),
                                        ),
                                        *[
                                            entry(
                                                borrow_kind,
                                                builder.call(
                                                    builder.lower(
                                                        builder.field(builder.use("destructor"), borrow_kind)
                                                    ),
                                                    builder.record(
                                                        entry("xx", xx(builder)),
                                                        entry("loc", loc(builder)),
                                                        entry(
                                                            "type",
                                                            _kind_type(
                                                                builder,
                                                                builder.use("result_kind"),
                                                                WASM_RESULT_TYPES,
                                                                "result",
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            )
                                            for borrow_kind in ["ref", "mut"]
                                        ],
                                    ),
                                ),
                            ),
                            builder.let(
                                "result_adopter",
                                builder.if_else(
                                    builder.use("result_handle"),
                                    _handle_adopter(
                                        builder,
                                        builder.call_method(
                                            builder.use("signature"), "return_interface", builder.tuple()
                                        ),
                                    ),
                                    _adopter(
                                        builder,
                                        builder.field(builder.use("result_handle_types"), "type"),
                                        builder.field(builder.use("result_handle_types"), "type"),
                                        builder.field(builder.use("result_handle_types"), "type"),
                                    ),
                                ),
                            ),
                            builder.let(
                                "option_types",
                                unwrap_method(
                                    builder,
                                    builder.call(
                                        builder.lower(builder.field(builder.use("option"), "types")),
                                        builder.record(
                                            entry("xx", xx(builder)),
                                            entry("loc", loc(builder)),
                                            entry("element", builder.field(builder.use("result_handle_types"), "type")),
                                        ),
                                    ),
                                    code_value_type(builder),
                                ),
                            ),
                            return_method(
                                builder,
                                ok_code_value(
                                    builder,
                                    code_value_of(
                                        builder,
                                        code_none(builder, loc(builder)),
                                        builder.call(
                                            builder.eval_builtin("value_object_const"),
                                            builder.record(
                                                entry(
                                                    "type",
                                                    construct(
                                                        builder,
                                                        "hook_optional",
                                                        entry("import_type", builder.use("import_type")),
                                                        entry("name", builder.use("name")),
                                                        entry(
                                                            "option_of",
                                                            builder.field(builder.use("option_types"), "of"),
                                                        ),
                                                        entry("adopt", builder.use("result_adopter")),
                                                    ),
                                                ),
                                                entry("data", builder.use("name")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.use("result_handle"),
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                code_value_of(
                                    builder,
                                    code_none(builder, loc(builder)),
                                    builder.call(
                                        builder.eval_builtin("value_object_const"),
                                        builder.record(
                                            entry(
                                                "type",
                                                construct(
                                                    builder,
                                                    "hook_owning",
                                                    entry("import_type", builder.use("import_type")),
                                                    entry("name", builder.use("name")),
                                                    entry("take", _kind_is(builder, "callback")),
                                                    entry(
                                                        "adopt",
                                                        _handle_adopter(
                                                            builder,
                                                            builder.call_method(
                                                                builder.use("signature"),
                                                                "return_interface",
                                                                builder.tuple(),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                            # The import's name: the data a lifted hook exports (as a string).
                                            entry("data", builder.use("name")),
                                        ),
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
                                code_none(builder, loc(builder)),
                                builder.call(builder.eval_builtin("value_empty"), builder.use("import_type")),
                            ),
                        )
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    out.append(builder.finish(builder.use("definer")))
    out.append(builder.finish(builder.use("definer_spec")))
    definitions = []
    definitions.append(entry("hook_kind_new", builder.field(builder.use("hook_kind"), "new")))
    definitions.append(entry("handle", builder.field(builder.use("handle_definition"), "func")))
    definitions.append(entry("handle_any", builder.field(builder.use("handle_any_definition"), "func")))
    definitions.append(entry("global_hook", builder.field(builder.use("global_hook_definition"), "func")))
    definitions.append(entry("type_i32", builder.use("type_i32")))
    definitions.append(entry("bytes_type", builder.use("bytes_type")))
    definitions.append(entry("release_type", builder.use("release_type")))
    out.append(builder.return_(builder.record(*definitions)))
    if part == "types":
        return out

    # The type objects and hooks are made at the stage above: lowered, their constructors (callable types) are the
    # functions this host-facing level calls (`lty`, `mk_arg`); at one level a constructor is a type, not callable.
    top = []
    top.extend(_target_imports(builder))
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl.atz")))
    top.append(builder.let("type_stage", builder.import_local("type_stage", TYPES_FILE)))
    exports = []
    exports.append(entry("module", builder.string(MODULE)))
    top.append(builder.let("definer_hooks", builder.define()))
    # The hook kinds as const functions: each calls its kind object's function aspect with the caller's argument.
    for kind in HOOK_KINDS:
        top.append(
            builder.let(
                kind + "_object",
                builder.call(
                    builder.field(builder.use("type_stage"), "hook_kind_new"),
                    builder.record(
                        entry(
                            "kind",
                            builder.call(builder.field(builder.use("webidl"), "hook_kind_" + kind), builder.tuple()),
                        )
                    ),
                ),
            )
        )
        const_function(
            builder,
            top,
            kind + "_definition",
            "webidl." + kind,
            interface_call(
                builder,
                aspect_interface(builder, "function"),
                "call",
                builder.lower(builder.use(kind + "_object")),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry(
                        "function",
                        code_value_of(
                            builder,
                            code_none(builder, loc(builder)),
                            builder.call(
                                builder.eval_builtin("value_empty"), builder.lower(builder.use(kind + "_object"))
                            ),
                        ),
                    ),
                    entry("argument", argument(builder, "argument")),
                ),
            ),
            definer_name="definer_hooks",
        )
        exports.append(entry(kind, builder.field(builder.use(kind + "_definition"), "func")))
    exports.append(entry("handle", builder.field(builder.use("type_stage"), "handle")))
    exports.append(entry("handle_any", builder.field(builder.use("type_stage"), "handle_any")))
    exports.append(entry("bytes_type", builder.field(builder.use("type_stage"), "bytes_type")))
    # `global` is a set of its own: code that calls it (in a function body) reaches only it, not the hook kinds
    # (whose definitions reach the spec table).
    top.append(builder.let("definer_global", builder.define()))
    for special in [GLOBAL]:
        top.append(
            builder.let(
                special + "_object",
                builder.field(
                    builder.call(builder.field(builder.use("type_stage"), "global_hook"), builder.tuple()), "hook"
                ),
            )
        )
        const_function(
            builder,
            top,
            special + "_definition",
            "webidl." + special,
            interface_call(
                builder,
                aspect_interface(builder, "function"),
                "call",
                builder.lower(builder.use(special + "_object")),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry(
                        "function",
                        code_value_of(
                            builder,
                            code_none(builder, loc(builder)),
                            builder.call(
                                builder.eval_builtin("value_empty"),
                                builder.lower(builder.use(special + "_object")),
                            ),
                        ),
                    ),
                    entry("argument", argument(builder, "argument")),
                ),
            ),
            definer_name="definer_global",
        )
        exports.append(entry(special, builder.field(builder.use(special + "_definition"), "func")))
    top.append(builder.finish(builder.use("definer_hooks")))
    top.append(builder.finish(builder.use("definer_global")))
    top.append(builder.return_(builder.record(*exports)))
    return top
