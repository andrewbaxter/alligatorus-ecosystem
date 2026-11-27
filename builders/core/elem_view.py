"""elem_view.atz: the element view, what values.atz's element aspect (`element_aspect`) of a composite whose components
drop gives for an element used where its container's storage holds it (`v.at(i)`, a map's value place).

`of(under)` is the view type over the composite type `under` (a host function); `element_view_interface` is the views'
interface (`under`), `element_view_interface_id` its aspect id. A view is the element's place viewed as its own type
(the runtime representation of the place): a field read is the field type's in-place use of the component's place (an
owned component is a mutable borrow of it, a dropping composite one a view again); assigning it drops the element there
(taken out of the place) and puts the new value; it is never bound and converts to nothing but itself (the element stays
in its container: its fields are used, or it is moved out through the container's own operations); a view itself drops
nothing (it has no drop aspect). Every target's composites use it; lifetimes.atz's borrows take one as their own place.

The view's methods share three host functions: `view_place({under, cv})` (the viewed element's place, as the composite
type), `under_reference({xx, under})` (the composite's reference aspect) and `view_replace({xx, loc, target, value})`
(an assignment to the place `target`, `replace_in_place`).
"""

from . import values
from ..source_builder import entry
from ..target_builder import (
    and_bool,
    argument,
    aspect_call,
    aspect_id,
    aspect_interface,
    aspect_lookup,
    aspect_of_type,
    bind_value_aspects,
    body,
    cast_from_panic,
    code_value_code,
    code_value_type,
    construct,
    define_interface,
    define_object,
    eval_type,
    function_definition,
    function_implementation,
    has_aspect,
    has_aspect_type,
    inner_field,
    interface_call,
    interface_call_no_argument,
    is_equal,
    loc,
    loc_type,
    lower_use,
    no_cast_from,
    object_type,
    ok_code_value,
    outer,
    replace_in_place,
    retag_values,
    self_type,
    type_description,
    unwrap_code_value_method,
    unwrap_method,
    xx,
    xx_type,
)

FILE = "elem_view.atz"


def _call(builder, name, *fields):
    """The module's host function `name` on the record of `fields`."""
    return builder.call(builder.lower(builder.use(name)), builder.record(*fields))


def _element_use(builder, code_value):
    """values.atz's `element_use_function` (the in-place use of a component place) of `code_value`."""
    return builder.call(
        builder.lower(builder.field(builder.use("values"), "element_use_function")),
        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", code_value)),
    )


def _host_functions(builder, out):
    reference_aspect = builder.module_builder.eval_aspect_reference()
    eresult_code_value = builder.call(builder.module_builder.types_eresult(), code_value_type(builder))
    function_definition(
        builder,
        out,
        "elem_view",
        "view_place",
        builder.record(entry("under", eval_type(builder)), entry("cv", code_value_type(builder))),
        code_value_type(builder),
    )
    function_implementation(
        builder,
        out,
        "view_place",
        body(builder, builder.return_(retag_values(builder, argument(builder, "cv"), argument(builder, "under")))),
    )
    function_definition(
        builder,
        out,
        "elem_view",
        "under_reference",
        builder.record(entry("xx", xx_type(builder)), entry("under", eval_type(builder))),
        reference_aspect,
    )
    function_implementation(
        builder,
        out,
        "under_reference",
        body(
            builder,
            builder.return_(aspect_of_type(builder, xx(builder), argument(builder, "under"), reference_aspect)),
        ),
    )
    function_definition(
        builder,
        out,
        "elem_view",
        "view_replace",
        builder.record(
            entry("xx", xx_type(builder)),
            entry("loc", loc_type(builder)),
            entry("target", code_value_type(builder)),
            entry("value", code_value_type(builder)),
        ),
        eresult_code_value,
    )
    function_implementation(
        builder,
        out,
        "view_replace",
        body(builder, *replace_in_place(builder, argument(builder, "target"), argument(builder, "value"))),
    )


def _place(builder, code_value):
    """The viewed element's place, as the composite type (with the code of `code_value`)."""
    return _call(builder, "view_place", entry("under", inner_field(builder, "under")), entry("cv", code_value))


def _replace(builder, target):
    """eresult(code value): the assignment of the method's `value` to the place `target`."""
    return _call(
        builder,
        "view_replace",
        entry("xx", xx(builder)),
        entry("loc", loc(builder)),
        entry("target", target),
        entry("value", argument(builder, "value")),
    )


def _element_view(builder, out):
    """The element view type `element_view{under}` over a composite type `under` whose components drop."""
    define_interface(builder, out, "element_view_interface", entry("under", eval_type(builder)))
    define_object(builder, out, "element_view", "element view", builder.record(entry("under", eval_type(builder))))
    # `match` on a view: the under type's union aspect (`inner`) over the place as the under type; the extracted
    # payload (a component place of the element) is the payload type's in-place use.
    define_object(
        builder,
        out,
        "element_view_union",
        "element view union",
        builder.record(entry("inner", aspect_interface(builder, "union")), entry("under", eval_type(builder))),
    )
    out.append(
        builder.implement_interface(
            builder.use("element_view"),
            object_type(builder, "element_view_interface"),
            entry("under", inner_field(builder, "under")),
        )
    )
    _host_functions(builder, out)

    # The view's place is the element's: a reference to it (the compiler's reference aspect) is the under's of the
    # place, and the under's reference type, read and materialization are the view's. A write through it is the
    # view's own assignment (`view_replace`: the element taken out and dropped, the new one put in) over the place the
    # under reads at the reference: never the under's bare store.
    reference_aspect = builder.module_builder.eval_aspect_reference()
    types_code = builder.module_builder.types_code()

    def under_reference(method, *fields):
        return interface_call(
            builder,
            reference_aspect,
            method,
            _call(builder, "under_reference", entry("xx", xx(builder)), entry("under", inner_field(builder, "under"))),
            builder.record(entry("xx", xx(builder)), *fields),
        )

    out.append(
        builder.implement_interface(
            builder.use("element_view"),
            reference_aspect,
            entry("ref_type", under_reference("ref_type", entry("kind", argument(builder, "kind")))),
            entry("is_place", under_reference("is_place", entry("cv", _place(builder, argument(builder, "cv"))))),
            entry(
                "make",
                under_reference(
                    "make",
                    entry("loc", loc(builder)),
                    entry("cv", _place(builder, argument(builder, "cv"))),
                    entry("kind", argument(builder, "kind")),
                ),
            ),
            entry("read", under_reference("read", entry("loc", loc(builder)), entry("cv", argument(builder, "cv")))),
            entry(
                "write",
                body(
                    builder,
                    builder.let(
                        "__write_place",
                        unwrap_method(
                            builder,
                            under_reference("read", entry("loc", loc(builder)), entry("cv", argument(builder, "cv"))),
                            types_code,
                        ),
                    ),
                    builder.return_(
                        builder.match_eresult(
                            _replace(builder, _place(builder, builder.use("__write_place"))),
                            "__write_result",
                            builder.eresult_ok(types_code, code_value_code(builder, builder.use("__write_result"))),
                            builder.eresult_errors(types_code, builder.use("__write_result")),
                        )
                    ),
                ),
            ),
            entry(
                "materialize",
                under_reference(
                    "materialize",
                    entry("loc", loc(builder)),
                    entry("cv", argument(builder, "cv")),
                    entry("kind", argument(builder, "kind")),
                ),
            ),
        )
    )

    self_type(
        builder,
        out,
        "element_view",
        builder.concatenate(builder.string("element "), type_description(builder, inner_field(builder, "under"))),
        builder.module_builder.if_of(
            [
                *[
                    (
                        builder.equal(argument(builder, "key"), key),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                    )
                    for key in [
                        aspect_id(builder, "field"),
                        aspect_id(builder, "set"),
                        aspect_id(builder, "bind"),
                        lower_use(builder, "element_view_interface_id"),
                    ]
                ],
                (
                    and_bool(
                        builder,
                        builder.equal(argument(builder, "key"), aspect_id(builder, "reference")),
                        has_aspect_type(builder, xx(builder), inner_field(builder, "under"), reference_aspect),
                    ),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    and_bool(
                        builder,
                        builder.equal(argument(builder, "key"), aspect_id(builder, "union")),
                        has_aspect_type(
                            builder, xx(builder), inner_field(builder, "under"), aspect_interface(builder, "union")
                        ),
                    ),
                    builder.option_some(
                        builder.module_builder.types_aspect(),
                        construct(
                            builder,
                            "element_view_union",
                            entry(
                                "inner",
                                aspect_of_type(
                                    builder,
                                    xx(builder),
                                    inner_field(builder, "under"),
                                    aspect_interface(builder, "union"),
                                ),
                            ),
                            entry("under", inner_field(builder, "under")),
                        ),
                    ),
                ),
            ],
            builder.option_none(builder.module_builder.types_aspect()),
        ),
        no_cast_from(builder),
        cast_from_panic(builder),
        is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
        body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv")))),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "element_view_interface"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "under"),
                        aspect_call(
                            builder, xx(builder), argument(builder, "other"), "element_view_interface", "under"
                        ),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("element_view"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.let("view_place", _place(builder, argument(builder, "value"))),
                    builder.let(
                        "field_place",
                        unwrap_code_value_method(
                            builder,
                            interface_call(
                                builder,
                                aspect_interface(builder, "field"),
                                "field",
                                builder.field(
                                    aspect_lookup(
                                        builder,
                                        xx(builder),
                                        inner_field(builder, "under"),
                                        aspect_interface(builder, "field"),
                                    ),
                                    "value",
                                ),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("value", builder.use("view_place")),
                                    entry("key", argument(builder, "key")),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(_element_use(builder, builder.use("field_place"))),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("element_view"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(builder, builder.return_(_replace(builder, _place(builder, argument(builder, "target"))))),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("element_view_union"),
            aspect_interface(builder, "union"),
            entry(
                "variants",
                interface_call_no_argument(
                    builder, aspect_interface(builder, "union"), "variants", inner_field(builder, "inner")
                ),
            ),
            entry(
                "test",
                interface_call(
                    builder,
                    aspect_interface(builder, "union"),
                    "test",
                    inner_field(builder, "inner"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("base", _place(builder, argument(builder, "base"))),
                        entry("variant_index", argument(builder, "variant_index")),
                    ),
                ),
            ),
            entry(
                "extract",
                body(
                    builder,
                    builder.let(
                        "extracted",
                        unwrap_code_value_method(
                            builder,
                            interface_call(
                                builder,
                                aspect_interface(builder, "union"),
                                "extract",
                                inner_field(builder, "inner"),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("base", _place(builder, argument(builder, "base"))),
                                    entry("variant_index", argument(builder, "variant_index")),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(_element_use(builder, builder.use("extracted"))),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("element_view"),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                builder.eresult_error(
                    builder.module_builder.types_bind_result(),
                    loc(builder),
                    builder.concatenate(
                        builder.string("an element "),
                        type_description(builder, inner_field(builder, "under")),
                        builder.string(
                            " is used where its container holds it and cannot be bound: bind a field, or move it out"
                            " through the container"
                        ),
                    ),
                ),
            ),
        )
    )


def module(builder):
    statements = []
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, statements)
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    _element_view(builder, statements)
    function_definition(builder, statements, "elem_view", "of", eval_type(builder), eval_type(builder))
    function_implementation(
        builder,
        statements,
        "of",
        body(
            builder,
            builder.return_(
                builder.module_builder.as_(
                    construct(builder, "element_view", entry("under", builder.use("arg"))),
                    builder.module_builder.eval_type(),
                )
            ),
        ),
    )
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(
            builder.record(
                entry("of", builder.use("of")),
                entry("element_view_interface", builder.field(builder.use("element_view_interface"), "type")),
                entry("element_view_interface_id", builder.use("element_view_interface_id")),
            )
        )
    )
    return statements
