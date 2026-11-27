"""readonly.atz: read-only and sealed-after-init wrappers over any dynamic type.

`readonly.type(T)` is `T` whose values cannot be assigned: `set` on a read-only value is a compile error, everything
else (fields, calls, operators, conversions to `T`) behaves as `T`. It is shallow, like Java's `final`: a field read
yields the plain field value. Bindings of a read-only value keep it read-only when loaded.

`readonly.sealed(T)` is `T` that may be assigned until it is sealed: loading a sealed binding yields a reference that
acts as `T`; `set` through it assigns until `.seal()` is called on it, after which `set` is a compile error. Sealing
is a compile-time state of the binding, so a binding sealed in some branches but not others is a compile error.

Both have the dynamic representation of `T` (retagged values).
"""

from .. import target_builder
from ..core import values
from ..source_builder import entry
from ..target_builder import (
    bind_value_aspects,
    drop_aspect,
    has_aspect_type,
    drop_aspect_id,
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    aspect_interface,
    interface_call,
    body,
    bool_type,
    cast_to_panic,
    cast_value,
    code_none,
    code_type,
    code_value_no_value,
    code_value_of,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    define_interface,
    define_object,
    error_code_value,
    function_definition,
    function_implementation,
    has_aspect,
    lowered_interface_call_no_argument,
    inner_field,
    int_type,
    is_equal,
    loc,
    aspect_lookup,
    lowered_object_type,
    lower_use,
    construct,
    ok_code_value,
    or_bool,
    outer,
    reinterpret,
    return_method,
    self_type,
    object_type,
    eval_type,
    type_description,
    type_aspect,
    type_can_cast_from,
    unwrap_method,
    xx,
)
from . import borrows, lifetimes
from .borrows import (
    binding_type,
    binding_use,
    delegate_field,
    dispatch,
    record_xx_loc,
    retag_in_method,
    retag_use,
    setter_get_inner,
    setter_set,
    setter_set_inner,
    setter_type,
)

FILE = "readonly.atz"

TARGET = "readonly"


def _wrapper_casts(builder, under):
    """can_cast_from / cast_from / can_cast_to / cast_to for a wrapper that reads as `under()`: the module functions
    `wrapper_can_cast_from`, `wrapper_cast_from`, `wrapper_can_cast_to`, `wrapper_cast_to` (`_wrapper_cast_bodies`)."""

    def eresult_code_value():
        return builder.call(builder.module_builder.types_eresult(), code_value_type(builder))

    def boolean():
        return bool_type(builder)

    out = []
    for i, (name, arguments, result_type) in enumerate(
        [
            ("wrapper_can_cast_from", ["xx", "loc", "source_type"], boolean),
            ("wrapper_cast_from", ["xx", "loc", "cv"], eresult_code_value),
            ("wrapper_can_cast_to", ["xx", "loc", "dest_type"], boolean),
            ("wrapper_cast_to", ["xx", "loc", "cv", "dest_type"], eresult_code_value),
        ]
    ):

        def make(i=i):
            return _wrapper_cast_bodies(builder)[i]()

        out.append(
            body(
                builder,
                builder.return_(
                    target_builder.method_function(builder, name, arguments, result_type, make, [("under", under())])
                ),
            )
        )
    return out


def _wrapper_cast_bodies(builder):
    """The bodies of can_cast_from / cast_from / can_cast_to / cast_to for a wrapper (`outer`) that reads as the type
    `under` (both bound in the module functions running them, `_wrapper_casts`)."""

    def under():
        return builder.use("under")

    return [
        # An `under` value casts to the wrapper (wrapping it); a wrapped value is its own type.
        lambda: body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")),
                    type_can_cast_from(builder, xx(builder), loc(builder), under(), argument(builder, "source_type")),
                )
            ),
        ),
        lambda: body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "cv"))),
                return_method(builder, error_code_value(builder, loc(builder), "cast source has no value")),
            ),
            builder.let(
                "retagged",
                unwrap_method(
                    builder,
                    cast_value(builder, xx(builder), loc(builder), under(), argument(builder, "cv")),
                    code_value_type(builder),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder, retag_in_method(builder, builder.use("retagged"), outer(builder), code_value_type(builder))
                )
            ),
        ),
        # A wrapped value converts to `under` itself (unwrapping it: the wrapper's identity is its own, so the under
        # type does not take the wrapped value for its own) and to whatever `under` converts to.
        lambda: body(
            builder,
            builder.return_(
                builder.if_else(
                    or_bool(
                        builder,
                        is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                        is_equal(builder, xx(builder), under(), argument(builder, "dest_type")),
                    ),
                    builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                    interface_call(
                        builder,
                        builder.module_builder.eval_type(),
                        "can_cast_to",
                        under(),
                        record_xx_loc(builder, entry("dest_type", argument(builder, "dest_type"))),
                    ),
                )
            ),
        ),
        lambda: body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let(
                "retagged", retag_in_method(builder, argument(builder, "cv"), under(), code_value_type(builder))
            ),
            builder.if_only(
                is_equal(builder, xx(builder), under(), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, builder.use("retagged"))),
            ),
            builder.return_(
                interface_call(
                    builder,
                    builder.module_builder.eval_type(),
                    "cast_to",
                    under(),
                    record_xx_loc(
                        builder,
                        entry("cv", builder.use("retagged")),
                        entry("dest_type", argument(builder, "dest_type")),
                    ),
                )
            ),
        ),
    ]


def _drops_dispatch(builder, under):
    """The rest of a wrapper's aspect dispatch, the module function `wrapper_aspect`: the drop aspect (`_under_drop`)
    when the under type `under()` drops (a wrapper over a type that does not drop does not either), every other aspect
    the under type's."""

    def make():
        return body(
            builder,
            builder.return_(
                builder.module_builder.if_of(
                    [
                        (
                            and_bool(
                                builder,
                                builder.equal(argument(builder, "key"), drop_aspect_id(builder)),
                                has_aspect_type(builder, xx(builder), argument(builder, "under"), drop_aspect(builder)),
                            ),
                            builder.option_some(builder.module_builder.types_aspect(), argument(builder, "drop")),
                        )
                    ],
                    type_aspect(builder, xx(builder), argument(builder, "under"), argument(builder, "key")),
                )
            ),
        )

    function = target_builder.module_function(
        builder,
        "wrapper_aspect",
        [
            ("xx", lambda: target_builder.xx_type(builder)),
            ("key", builder.module_builder.types_unique),
            ("under", lambda: eval_type(builder)),
            # the wrapper itself as the drop aspect it implements
            ("drop", builder.module_builder.types_aspect),
        ],
        lambda: builder.call(builder.module_builder.types_option(), builder.module_builder.types_aspect()),
        make,
    )
    return target_builder.module_function_call(
        builder,
        function,
        entry("xx", xx(builder)),
        entry("key", argument(builder, "key")),
        entry("under", under()),
        entry("drop", outer(builder)),
    )


def _under_drop(builder, out, object_name):
    """Dropping a wrapped value outside a binding drops the `under` value."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.use("drop_aspect"),
            entry(
                "drop",
                body(
                    builder,
                    builder.let(
                        "retagged",
                        retag_in_method(
                            builder, argument(builder, "cv"), inner_field(builder, "under"), code_type(builder)
                        ),
                    ),
                    builder.return_(
                        builder.call(
                            builder.module_builder.eval_drop_value(),
                            record_xx_loc(builder, entry("cv", builder.use("retagged"))),
                        )
                    ),
                ),
            ),
        )
    )


def _holds(builder, inner):
    """Host expression (where the method has a `loc`): whether the binding `inner` holds lifetime levels (lifetimes'
    `holder_interface`), the module function `binding_holds`: a wrapper records it when it is made, so its `levels`
    (no `loc`) can forward."""
    function = target_builder.module_function(
        builder,
        "binding_holds",
        [("loc", lambda: target_builder.loc_type(builder)), ("inner", builder.module_builder.eval_binding)],
        lambda: bool_type(builder),
        lambda: body(
            builder,
            builder.return_(
                builder.field(
                    target_builder.reinterpret_option(
                        builder,
                        argument(builder, "inner"),
                        lowered_object_type(builder, "holder_interface"),
                        "__holder",
                    ),
                    "is_some",
                )
            ),
        ),
    )
    return target_builder.module_function_call(builder, function, entry("loc", loc(builder)), entry("inner", inner))


def _tracker_forwards(builder, out, object_name, make):
    """The borrow tracker's interfaces of the wrapper binding `object_name` over `inner`, forwarded to it (lifetimes.atz
    scans the live scope for level holders, and resolves roots: a wrapper is what its inner is): `holder_interface`
    lists the inner's levels where the inner holds any (`holder`, recorded at bind), else none; `root_interface` is the
    inner's own state, and a registration's `retracked` is the wrapper (`make(inner)` rebuilds it, its other fields as
    they are) over the inner holding the new state (a wrapper over a binding that is no root is never resolved as one:
    `must_reinterpret`)."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, "holder_interface"),
            entry(
                "levels",
                builder.if_else(
                    inner_field(builder, "holder"),
                    lowered_interface_call_no_argument(
                        builder,
                        "holder_interface",
                        "levels",
                        reinterpret(builder, inner_field(builder, "inner"), "holder_interface"),
                    ),
                    builder.list_new(lower_use(builder, "level_holder_type")),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, "root_interface"),
            entry(
                "tracked",
                lowered_interface_call_no_argument(
                    builder,
                    "root_interface",
                    "tracked",
                    reinterpret(builder, inner_field(builder, "inner"), "root_interface"),
                ),
            ),
            entry("retracked", make(borrows.retracked(builder, inner_field(builder, "inner"), builder.use("arg")))),
        )
    )


def _plain_binding(builder, out, object_name, setter_object_name, wrap_type, make):
    """A binding wrapping the under binding whose loads are retagged to `wrap_type()`; `make(inner, holder)` rebuilds
    it (`holder`: whether the inner holds lifetime levels, carried from the binding it rebuilds)."""
    _tracker_forwards(builder, out, object_name, lambda inner: make(inner, inner_field(builder, "holder")))
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            binding_type(builder),
            entry(
                "use",
                retag_use(
                    builder,
                    binding_use(
                        builder,
                        inner_field(builder, "inner"),
                        construct(
                            builder,
                            setter_object_name,
                            entry("setter", argument(builder, "setter")),
                            entry("wrap_type", wrap_type()),
                        ),
                        argument(builder, "code"),
                    ),
                    wrap_type(),
                ),
            ),
            entry(
                "drop",
                interface_call(
                    builder, binding_type(builder), "drop", inner_field(builder, "inner"), record_xx_loc(builder)
                ),
            ),
            entry(
                "fork",
                make(
                    target_builder.fork_inner(builder, binding_type(builder), inner_field(builder, "inner")),
                    inner_field(builder, "holder"),
                ),
            ),
            entry(
                "merge",
                body(
                    builder,
                    builder.let("inners", builder.list_new(binding_type(builder))),
                    builder.foreach(
                        argument(builder, "others"),
                        "other",
                        builder.push(
                            builder.use("inners"),
                            builder.call_method(
                                reinterpret(builder, builder.use("other"), object_name), "inner", builder.tuple()
                            ),
                        ),
                    ),
                    builder.let(
                        "merged",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                binding_type(builder),
                                "merge",
                                inner_field(builder, "inner"),
                                record_xx_loc(builder, entry("others", builder.use("inners"))),
                            ),
                            binding_type(builder),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            binding_type(builder), make(builder.use("merged"), inner_field(builder, "holder"))
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(setter_object_name),
            setter_type(builder),
            entry("get", setter_get_inner(builder, inner_field(builder, "setter"), object_name)),
            entry(
                "set",
                setter_set_inner(
                    builder,
                    inner_field(builder, "setter"),
                    object_name,
                    lambda current: make(
                        argument(builder, "new_binding"), builder.call_method(current, "holder", builder.tuple())
                    ),
                    argument(builder, "drop_modified"),
                ),
            ),
        )
    )


# ---- read-only ---------------------------------------------------------------------------------------------------


def _readonly(builder, out):
    def under():
        return inner_field(builder, "under")

    out.append(
        builder.implement_interface(
            builder.use("readonly"), object_type(builder, "readonly_interface"), entry("under", under())
        )
    )
    self_type(
        builder,
        out,
        "readonly",
        builder.concatenate(builder.string("read-only "), type_description(builder, under())),
        dispatch(
            builder,
            [
                aspect_id(builder, "set"),
                aspect_id(builder, "field"),
                aspect_id(builder, "bind"),
                aspect_id(builder, "initial_bind"),
                lower_use(builder, "readonly_interface_id"),
            ],
            _drops_dispatch(builder, under),
        ),
        *_wrapper_casts(builder, under),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "readonly_interface"),
                    is_equal(
                        builder,
                        xx(builder),
                        under(),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "readonly_interface", "under"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("readonly"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("read-only "),
                        type_description(builder, under()),
                        builder.string(" cannot be assigned"),
                    ),
                ),
            ),
        )
    )
    delegate_field(builder, out, "readonly", under, "the value has no fields")
    _under_drop(builder, out, "readonly")
    borrows.bind_wrapping(
        builder,
        out,
        "readonly",
        "readonly",
        inner_field(builder, "under"),
        lambda inner, result_type, initial: construct(
            builder,
            "readonly_binding",
            entry("inner", inner),
            entry("wrap_type", outer(builder)),
            entry("holder", _holds(builder, inner)),
        ),
    )
    _plain_binding(
        builder,
        out,
        "readonly_binding",
        "readonly_binding_setter",
        lambda: inner_field(builder, "wrap_type"),
        lambda inner, holder: construct(
            builder,
            "readonly_binding",
            entry("inner", inner),
            entry("wrap_type", inner_field(builder, "wrap_type")),
            entry("holder", holder),
        ),
    )


# ---- sealed ------------------------------------------------------------------------------------------------------


def _sealed_binding(builder, inner, sealed, done, holder):
    return construct(
        builder,
        "sealed_binding",
        entry("inner", inner),
        entry("sealed", sealed),
        entry("done", done),
        entry("holder", holder),
    )


def _sealed(builder, out):
    def under():
        return inner_field(builder, "under")

    out.append(
        builder.implement_interface(
            builder.use("sealed"), object_type(builder, "sealed_interface"), entry("under", under())
        )
    )
    self_type(
        builder,
        out,
        "sealed",
        builder.concatenate(builder.string("sealed "), type_description(builder, under())),
        dispatch(
            builder,
            [
                aspect_id(builder, "bind"),
                aspect_id(builder, "initial_bind"),
                lower_use(builder, "sealed_interface_id"),
            ],
            _drops_dispatch(builder, under),
        ),
        *_wrapper_casts(builder, under),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "sealed_interface"),
                    is_equal(
                        builder,
                        xx(builder),
                        under(),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "sealed_interface", "under"),
                    ),
                )
            ),
        ),
    )
    _under_drop(builder, out, "sealed")
    borrows.bind_wrapping(
        builder,
        out,
        "sealed",
        "sealed",
        inner_field(builder, "under"),
        lambda inner, result_type, initial: _sealed_binding(
            builder, inner, outer(builder), builder.boolean(False), _holds(builder, inner)
        ),
    )
    _tracker_forwards(
        builder,
        out,
        "sealed_binding",
        lambda inner: _sealed_binding(
            builder, inner, inner_field(builder, "sealed"), inner_field(builder, "done"), inner_field(builder, "holder")
        ),
    )
    # the binding: loads yield a reference that knows whether the binding is sealed
    out.append(
        builder.implement_interface(
            builder.use("sealed_binding"),
            binding_type(builder),
            entry(
                "use",
                retag_use(
                    builder,
                    binding_use(
                        builder,
                        inner_field(builder, "inner"),
                        construct(
                            builder,
                            "sealed_binding_setter",
                            entry("setter", argument(builder, "setter")),
                            entry("sealed", inner_field(builder, "sealed")),
                            entry("done", inner_field(builder, "done")),
                        ),
                        argument(builder, "code"),
                    ),
                    construct(
                        builder,
                        "sealed_reference",
                        entry("sealed", inner_field(builder, "sealed")),
                        entry("inner", inner_field(builder, "inner")),
                        entry("setter", argument(builder, "setter")),
                        entry("done", inner_field(builder, "done")),
                    ),
                ),
            ),
            entry(
                "drop",
                interface_call(
                    builder, binding_type(builder), "drop", inner_field(builder, "inner"), record_xx_loc(builder)
                ),
            ),
            entry(
                "fork",
                _sealed_binding(
                    builder,
                    target_builder.fork_inner(builder, binding_type(builder), inner_field(builder, "inner")),
                    inner_field(builder, "sealed"),
                    inner_field(builder, "done"),
                    inner_field(builder, "holder"),
                ),
            ),
            entry(
                "merge",
                body(
                    builder,
                    # the branches' sealed states and the inner merge are independent: the errors of both (the
                    # first disagreement of the states) are the merge's
                    target_builder.gather_let(builder, "__merge_collector"),
                    borrows.branch_check(
                        builder,
                        "__merge_collector",
                        argument(builder, "others"),
                        "sealed_binding",
                        lambda other: builder.not_(
                            builder.equal(
                                builder.call_method(other, "done", builder.tuple()), inner_field(builder, "done")
                            )
                        ),
                        "value sealed in some branches but not others",
                    ),
                    *borrows.inners_let(builder, argument(builder, "others"), "sealed_binding"),
                    borrows.inner_merge(builder, "__merge_collector"),
                    target_builder.fail_gathered(
                        builder, "__merge_collector", borrows.fail_result(builder, binding_type(builder))
                    ),
                    target_builder.part_value(builder, "merged"),
                    builder.return_(
                        builder.eresult_ok(
                            binding_type(builder),
                            _sealed_binding(
                                builder,
                                builder.use("merged"),
                                inner_field(builder, "sealed"),
                                inner_field(builder, "done"),
                                inner_field(builder, "holder"),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("sealed_binding_setter"),
            setter_type(builder),
            entry("get", setter_get_inner(builder, inner_field(builder, "setter"), "sealed_binding")),
            # the binding as it is now keeps its sealed flag (sealed since the reference was taken)
            entry(
                "set",
                setter_set_inner(
                    builder,
                    inner_field(builder, "setter"),
                    "sealed_binding",
                    lambda current: _sealed_binding(
                        builder,
                        argument(builder, "new_binding"),
                        inner_field(builder, "sealed"),
                        builder.call_method(current, "done", builder.tuple()),
                        builder.call_method(current, "holder", builder.tuple()),
                    ),
                    argument(builder, "drop_modified"),
                ),
            ),
        )
    )

    # the reference: acts as `under`; `set` assigns until sealed; `.seal()` seals the binding
    def reference_under():
        """The sealed type's under (the module function `sealed_under`)."""
        return target_builder.module_function_call(
            builder, sealed_under, entry("xx", xx(builder)), entry("sealed", inner_field(builder, "sealed"))
        )

    sealed_under = target_builder.module_function(
        builder,
        "sealed_under",
        [("xx", lambda: target_builder.xx_type(builder)), ("sealed", lambda: eval_type(builder))],
        lambda: eval_type(builder),
        lambda: body(
            builder,
            builder.return_(
                aspect_call(builder, xx(builder), argument(builder, "sealed"), "sealed_interface", "under")
            ),
        ),
    )

    out.append(
        builder.implement_interface(
            builder.use("sealed_reference"),
            object_type(builder, "sealed_reference_interface"),
            entry("sealed", inner_field(builder, "sealed")),
            entry("inner", inner_field(builder, "inner")),
            entry("setter", inner_field(builder, "setter")),
            entry("done", inner_field(builder, "done")),
        )
    )
    self_type(
        builder,
        out,
        "sealed_reference",
        builder.concatenate(builder.string("reference to "), type_description(builder, inner_field(builder, "sealed"))),
        dispatch(
            builder,
            [
                aspect_id(builder, "set"),
                aspect_id(builder, "field"),
                drop_aspect_id(builder),
                aspect_id(builder, "bind"),
                lower_use(builder, "sealed_reference_interface_id"),
            ],
            type_aspect(builder, xx(builder), reference_under(), argument(builder, "key")),
        ),
        builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
        cast_to_panic(builder),
        # the reference reads as its under: it converts to the under itself and to whatever the under converts to
        or_bool(
            builder,
            is_equal(builder, xx(builder), reference_under(), argument(builder, "dest_type")),
            interface_call(
                builder,
                builder.module_builder.eval_type(),
                "can_cast_to",
                reference_under(),
                record_xx_loc(builder, entry("dest_type", argument(builder, "dest_type"))),
            ),
        ),
        body(
            builder,
            builder.let(
                "retagged",
                retag_in_method(builder, argument(builder, "cv"), reference_under(), code_value_type(builder)),
            ),
            builder.if_only(
                is_equal(builder, xx(builder), reference_under(), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, builder.use("retagged"))),
            ),
            builder.return_(
                interface_call(
                    builder,
                    builder.module_builder.eval_type(),
                    "cast_to",
                    reference_under(),
                    record_xx_loc(
                        builder,
                        entry("cv", builder.use("retagged")),
                        entry("dest_type", argument(builder, "dest_type")),
                    ),
                )
            ),
        ),
        # equal to another reference to a sealed value of the same under
        and_bool(
            builder,
            has_aspect(builder, xx(builder), argument(builder, "other"), "sealed_reference_interface"),
            is_equal(
                builder,
                xx(builder),
                reference_under(),
                aspect_call(
                    builder,
                    xx(builder),
                    aspect_call(
                        builder, xx(builder), argument(builder, "other"), "sealed_reference_interface", "sealed"
                    ),
                    "sealed_interface",
                    "under",
                ),
            ),
        ),
    )
    delegate_field(
        builder,
        out,
        "sealed_reference",
        reference_under,
        "the value has no fields",
        prelude=[
            builder.if_only(
                target_builder.key_equals(builder, argument(builder, "key"), "seal"),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_none(builder, loc(builder)),
                            builder.call(
                                builder.eval_builtin("value_empty"),
                                construct(
                                    builder,
                                    "seal_method",
                                    entry("ref", outer(builder)),
                                    entry("self", argument(builder, "value")),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        ],
    )
    out.append(
        builder.implement_interface(
            builder.use("sealed_reference"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder,
                    # the seal, the under's set, the value and the target are independent: the errors of all of
                    # them are the assignment's
                    target_builder.gather_let(builder, "__set_collector"),
                    builder.if_only(
                        inner_field(builder, "done"),
                        target_builder.fail_collect(builder, "__set_collector", builder.sequence())(
                            builder.concatenate(
                                builder.string("sealed "),
                                type_description(builder, reference_under()),
                                builder.string(" cannot be assigned"),
                            )
                        ),
                    ),
                    builder.let(
                        "set_aspect",
                        aspect_lookup(
                            builder, xx(builder), reference_under(), builder.module_builder.eval_aspect_set()
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("set_aspect"), "is_some")),
                        target_builder.fail_collect(builder, "__set_collector", builder.sequence())(
                            "the value is not assignable"
                        ),
                    ),
                    target_builder.part_option(
                        builder,
                        "__set_collector",
                        "new_value",
                        code_value_type(builder),
                        lambda fail: [
                            builder.if_only(
                                builder.not_(code_value_has_value(builder, argument(builder, "value"))),
                                fail("assigned expression has no value"),
                            ),
                            builder.let(
                                "new_value",
                                target_builder.unwrap_or(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        reference_under(),
                                        argument(builder, "value"),
                                    ),
                                    fail,
                                ),
                            ),
                        ],
                    ),
                    target_builder.part_option(
                        builder,
                        "__set_collector",
                        "target_value",
                        code_value_type(builder),
                        lambda fail: [
                            builder.let(
                                "target_value",
                                target_builder.unwrap_or(
                                    builder,
                                    target_builder.as_eresult(
                                        builder,
                                        borrows.retag(builder, argument(builder, "target"), reference_under()),
                                        code_value_type(builder),
                                    ),
                                    fail,
                                ),
                            )
                        ],
                    ),
                    target_builder.fail_gathered(builder, "__set_collector", target_builder.fail_return(builder)),
                    target_builder.part_value(builder, "new_value"),
                    target_builder.part_value(builder, "target_value"),
                    builder.return_(
                        interface_call(
                            builder,
                            builder.module_builder.eval_aspect_set(),
                            "set",
                            builder.field(builder.use("set_aspect"), "value"),
                            record_xx_loc(
                                builder,
                                entry("target", builder.use("target_value")),
                                entry("value", builder.use("new_value")),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("sealed_reference"),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                builder.eresult_error(
                    builder.module_builder.types_bind_result(),
                    loc(builder),
                    builder.string("a reference to a sealed binding cannot be bound; convert it to its type"),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("sealed_reference"),
            builder.use("drop_aspect"),
            entry("drop", builder.eresult_ok(code_type(builder), code_none(builder, loc(builder)))),
        )
    )
    # `.seal()`: marks the binding sealed; yields no value.
    no = builder.module_builder.as_(builder.boolean(False), bool_type(builder))
    self_type(
        builder,
        out,
        "seal_method",
        builder.string("seal"),
        builder.aspect_dispatch(aspect_id(builder, "function")),
        no,
        cast_to_panic(builder),
        no,
        cast_to_panic(builder),
        no,
    )
    out.append(
        builder.implement_interface(
            builder.use("seal_method"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let("reference", inner_field(builder, "ref")),
                    builder.let(
                        "__sealed_set",
                        setter_set(
                            builder,
                            aspect_call(
                                builder, xx(builder), builder.use("reference"), "sealed_reference_interface", "setter"
                            ),
                            _sealed_binding(
                                builder,
                                aspect_call(
                                    builder,
                                    xx(builder),
                                    builder.use("reference"),
                                    "sealed_reference_interface",
                                    "inner",
                                ),
                                aspect_call(
                                    builder,
                                    xx(builder),
                                    builder.use("reference"),
                                    "sealed_reference_interface",
                                    "sealed",
                                ),
                                builder.boolean(True),
                                _holds(
                                    builder,
                                    aspect_call(
                                        builder,
                                        xx(builder),
                                        builder.use("reference"),
                                        "sealed_reference_interface",
                                        "inner",
                                    ),
                                ),
                            ),
                            builder.boolean(True),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(builder, code_value_no_value(builder, code_none(builder, loc(builder))))
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def module(builder):
    out = []
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, out)
    out.append(builder.let("definer", builder.define()))
    out.append(builder.option_type_let())
    # The borrow tracker's interfaces (lifetimes.atz) a wrapper binding forwards to its inner: a root's state
    # (`root_interface`) and the levels a binding holds (`holder_interface`, one as `level_holder_type`: the set and the
    # level).
    out.append(builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE_SYS)))
    for name in ["root_interface", "holder_interface"]:
        out.append(builder.let(name, builder.record(entry("type", builder.field(builder.use("lifetimes"), name)))))
    out.append(
        builder.let(
            "level_holder_type",
            builder.record(
                entry("set", builder.field(builder.use("lifetimes"), "set_type")), entry("level", int_type(builder))
            ),
        )
    )
    define_interface(builder, out, "readonly_interface", entry("under", eval_type(builder)))
    define_interface(builder, out, "sealed_interface", entry("under", eval_type(builder)))
    define_interface(
        builder,
        out,
        "sealed_reference_interface",
        entry("sealed", eval_type(builder)),
        entry("inner", binding_type(builder)),
        entry("setter", setter_type(builder)),
        entry("done", bool_type(builder)),
    )
    define_object(builder, out, "readonly", "read-only type", builder.record(entry("under", eval_type(builder))))
    define_object(
        builder,
        out,
        "readonly_binding",
        "read-only binding",
        builder.record(
            entry("inner", binding_type(builder)),
            entry("wrap_type", eval_type(builder)),
            entry("holder", bool_type(builder)),
        ),
    )
    define_object(
        builder,
        out,
        "readonly_binding_setter",
        "read-only binding setter",
        builder.record(entry("setter", setter_type(builder)), entry("wrap_type", eval_type(builder))),
    )
    define_object(builder, out, "sealed", "sealed type", builder.record(entry("under", eval_type(builder))))
    define_object(
        builder,
        out,
        "sealed_binding",
        "sealed binding",
        builder.record(
            entry("inner", binding_type(builder)),
            entry("sealed", eval_type(builder)),
            entry("done", bool_type(builder)),
            entry("holder", bool_type(builder)),
        ),
    )
    define_object(
        builder,
        out,
        "sealed_binding_setter",
        "sealed binding setter",
        builder.record(
            entry("setter", setter_type(builder)),
            entry("sealed", eval_type(builder)),
            entry("done", bool_type(builder)),
        ),
    )
    define_object(
        builder,
        out,
        "sealed_reference",
        "sealed reference type",
        builder.record(
            entry("sealed", eval_type(builder)),
            entry("inner", binding_type(builder)),
            entry("setter", setter_type(builder)),
            entry("done", bool_type(builder)),
        ),
    )
    define_object(
        builder,
        out,
        "seal_method",
        "seal",
        builder.record(entry("ref", eval_type(builder)), entry("self", code_value_type(builder))),
    )
    out.append(
        builder.method_implementation(
            builder.use("readonly_binding"),
            "inner",
            builder.tuple(),
            builder.option_type_some(binding_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(inner_field(builder, "inner")),
        )
    )
    for field, field_type in [
        ("inner", binding_type(builder)),
        ("done", bool_type(builder)),
        ("holder", bool_type(builder)),
    ]:
        out.append(
            builder.method_implementation(
                builder.use("sealed_binding"),
                field,
                builder.tuple(),
                builder.option_type_some(field_type),
                builder.module_builder.option_none_type(),
                builder.stage(inner_field(builder, field)),
            )
        )
    out.append(
        builder.method_implementation(
            builder.use("readonly_binding"),
            "holder",
            builder.tuple(),
            builder.option_type_some(bool_type(builder)),
            builder.module_builder.option_none_type(),
            builder.stage(inner_field(builder, "holder")),
        )
    )
    _readonly(builder, out)
    _sealed(builder, out)
    function_definition(builder, out, TARGET, "host_readonly", eval_type(builder), eval_type(builder))
    function_implementation(
        builder,
        out,
        "host_readonly",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(builder, "readonly", entry("under", builder.use("arg"))), eval_type(builder)
                )
            ),
        ),
    )
    function_definition(builder, out, TARGET, "host_sealed", eval_type(builder), eval_type(builder))
    function_implementation(
        builder,
        out,
        "host_sealed",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(builder, "sealed", entry("under", builder.use("arg"))), eval_type(builder)
                )
            ),
        ),
    )
    # The type factories as const functions (a constant type in, a constant type out); the host functions
    # (`host_type`, `host_sealed`) are for other libraries' host code.
    target_builder.const_factory(
        builder, out, "readonly_definition", "readonly.type", builder.use("host_readonly"), "type"
    )
    target_builder.const_factory(
        builder, out, "sealed_definition", "readonly.sealed", builder.use("host_sealed"), "type"
    )
    out.append(builder.finish(builder.use("definer")))
    out.append(
        builder.return_(
            builder.record(
                entry("type", builder.field(builder.use("readonly_definition"), "func")),
                entry("sealed", builder.field(builder.use("sealed_definition"), "func")),
                entry("host_type", builder.use("host_readonly")),
                entry("host_sealed", builder.use("host_sealed")),
            )
        )
    )

    return out
