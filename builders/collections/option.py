"""option-llvm.atz: a value that is either `some(v)` or `none`.

`option.type(elem)` yields `{type, ref, mut, some, none, of}` for a constant element type `elem` with a zero
(values.atz's `zero_i`); `option.types({xx, loc, elem})` is the host-function face of the same (for a library making
options in its own host body, as webidl-llvm.atz does for nullable results), yielding the types `{type, ref, mut,
some_t, none_t, of_t}` (`types_t`). An option is laid out as union.atz lays out a union of `some` and `none`: the
target's tuple `(i32, s1, ..., sn)` (the tag, zero for none, then the element's parts; a unit element has none) viewed
as its own type (`type`): it binds, is assigned, passed and returned exactly like that tuple, but exposes no components.
The one part is the storage holding the element whole (the target's `union_storage`; zero when none), so an element (a
record, a tuple, a union) is a place of its own layout inside an option that is one. `some(v)`, `none(())` and `of((tag,
v))` are function values, the empty values of constructor types (returned too, as `some_t`, `none_t` and `of_t`, for
types that carry them); modules hold them in lowered setup blocks and bodies lower them. An option is read with `match`:
the type implements `eval.aspect_union` (variants `some` with the payload and `none` with the target's unit), whose
`test` compares the tag and whose `extract` reads the payload from its part (the storage's view) for the case to bind.

An element type with a destructor (destructor.atz) makes the option drop; `type` is the view itself either
way (the option is an owner over its tuple, `ref` and `mut` destructor's borrow types of it). The storage stays the
plain tuple; the ownership is tracked by the bound option's binding (`tagged.py`): it keeps whether the payload was
moved out, and is a root in the borrow tracker. The constructors take ownership of the payload (`some(v.move())`,
`some(new())`) and yield owned temporaries, dropping an unmatched option destroys its payload (read from its
parts) when it holds one, and `match` moves the payload out of an option it consumes (a temporary, or a bound option:
the case gets the payload as an owned value and the binding marks it moved; a binding's `.move()`); matched in
place (an option borrowed, or one held in a record or a container), it hands the payload out as its under value (the
raw form an owned type's borrow converts to), leaving the option as it is.
"""

from .. import target_mb as tm
from . import tagged
from ..core import elem_view, errs, values
from ..memory import destructor, lifetimes
from ..memory.borrows import bind_exports
from ..memory.destructor import refuse_borrow_part, floor_none, floor_join, levels_impl
from ..eco_mb import entry
from ..target_mb import (
    bind_value_aspects,
    drop_aspect,
    drop_aspect_id,
    element_aspect_id,
    Fail,
    deferred_method,
    fail_collect,
    fail_errors,
    fail_gathered,
    gather_let,
    tuple_elements_any,
    callable_type,
    view_result,
    TargetLlvm,
    owner_result,
    lower_wrapper,
    retag_values,
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    define_empty_binding,
    interface_call,
    body,
    bool_type,
    cast_to_panic,
    cast_value,
    code_none,
    code_sequence,
    const_eval_in,
    const_function,
    count_let,
    count_loop,
    code_value_of,
    code_value_code,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_interface,
    define_object,
    error_code_value,
    fail_return,
    function_definition,
    function_implementation,
    function_fails,
    graft,
    has_aspect,
    has_aspect_type,
    inner_field,
    is_equal,
    loc,
    loc_type,
    aspect_lookup,
    lower_use,
    construct,
    no_cast_to,
    ok_code_value,
    or_bool,
    outer,
    return_method,
    self_type,
    object_type,
    fail_error,
    eval_type,
    type_description,
    type_aspect,
    unwrap_code_value_method,
    unwrap_method,
    xx,
    xx_type,
)
from .vec import const_type_argument

FILE = "option-llvm.atz"

KINDS = ["some", "none", "of"]
# What an option type carries: the element type, i32 (the tag), the target's unit (the payload type of `none`), the
# tuple type `(i32, s1, ..., sn)` the option is a view of, whether the element has a destructor, its level floor, the
# slot types of the element's leaves (`slots`) and the part index of each (`spool`: none for a unit element).
BASE_TYPES = ["elem", "i32", "unit", "pt"]
BASE = BASE_TYPES + ["drops", "floor", "slots", "spool"]
SOME = 0


def _spool_type(builder):
    return builder.call(builder.module_builder.types_option(), builder.list_type(tm.int_type(builder)))


def _split(builder, code_value):
    """The parts of the element value `cv` and the code reading them (`{code, leaves}`): the storage holding it whole
    (the target's `union_store`; a constructor errors out with its errors); a unit element has none, its code
    `cv`'s."""
    return builder.match_of(
        inner_field(builder, "spool"),
        "__sp",
        None,
        entry(
            "none",
            builder.record(
                entry("code", code_value_code(builder, code_value)),
                entry("leaves", builder.list_new(code_value_type(builder))),
            ),
        ),
        entry("some", _stored(builder, code_value)),
    )


def _stored(builder, code_value):
    return builder.module_builder.labeled(
        "__ss",
        builder.sequence(
            builder.let(
                "__st",
                unwrap_code_value_method(
                    builder,
                    tagged.storage_store(
                        builder,
                        builder.call_method(inner_field(builder, "slots"), "get", builder.int_of(0)),
                        builder.option_some(code_value_type(builder), code_value),
                    ),
                ),
            ),
            builder.module_builder.return_to(
                "__ss",
                builder.record(
                    entry("code", code_value_code(builder, builder.use("__st"))),
                    entry(
                        "leaves",
                        builder.list_new(
                            code_value_type(builder),
                            code_value_of(
                                builder,
                                code_none(builder, loc(builder)),
                                code_value_value(builder, builder.use("__st")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def _pair_value(builder, tag_cell, leaves, code):
    """Inside a constructor: statements ending its call with the option over the tuple of the tag (`tag_cell`, a
    staged expression) and the slot values `leaves` (code values, in slot order), after the code `code`."""
    return [
        builder.let("cells", builder.list_new(builder.module_builder.types_expr(), tag_cell)),
        builder.foreach(
            leaves, "pl", builder.push(builder.use("cells"), builder.stage(graft(builder, builder.use("pl"))))
        ),
        builder.let(
            "tup",
            unwrap_code_value_method(
                builder,
                builder.call(
                    builder.eval_builtin("const_eval"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry(
                            "staged",
                            builder.call(
                                builder.eval_builtin("expr_tuple"),
                                builder.record(entry("loc", loc(builder)), entry("elements", builder.use("cells"))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "pv",
            unwrap_code_value_method(
                builder, cast_value(builder, xx(builder), loc(builder), inner_field(builder, "pt"), builder.use("tup"))
            ),
        ),
        view_result(
            builder,
            code_value_of(
                builder,
                _codes(builder, code, code_value_code(builder, builder.use("pv"))),
                code_value_value(builder, builder.use("pv")),
            ),
            inner_field(builder, "rt"),
        ),
    ]


def _tag_cell(builder, tag):
    return builder.stage(builder.module_builder.as_(builder.number(tag), builder.lower(inner_field(builder, "i32"))))


def _codes(builder, *codes):
    """The target's sequence of the host code values `codes`; errors return an eresult(cve)."""
    return unwrap_method(builder, code_sequence(builder, *codes), builder.module_builder.types_code_value())


def _as_pair(builder, code_value):
    """The option value `cv` viewed as its tuple."""
    return retag_values(builder, code_value, inner_field(builder, "pt"))


def _variant(builder, key, type_):
    return builder.call(
        builder.eval_builtin("aspect_union_variant"),
        builder.record(
            entry("key", builder.module_builder.as_(builder.string(key), builder.module_builder.types_constkey())),
            entry("type", type_),
        ),
    )


def _setup(builder):
    """Staged in the caller's context: the option type (`type`: the view, an owner for an owned element), its borrow
    types and the constructor types for `elem` (made in the host body, constants here), and the constructors'
    function values."""
    out = []
    out.append(builder.let("type", builder.lower(builder.use("rt"))))
    out.append(builder.let("ref", builder.lower(builder.use("oref"))))
    out.append(builder.let("mut", builder.lower(builder.use("omut"))))
    for kind in KINDS:
        out.append(
            builder.let(
                kind + "_t",
                builder.lower(builder.module_builder.as_(builder.use(kind + "_i"), builder.module_builder.eval_type())),
            )
        )
        out.append(builder.let(kind, builder.lower(builder.use(kind + "_w"))))
    out.append(
        builder.return_(
            builder.record(
                entry("type", builder.use("type")),
                entry("ref", builder.use("ref")),
                entry("mut", builder.use("mut")),
                *[entry(constructor_kind, builder.use(constructor_kind)) for constructor_kind in KINDS],
                *[entry(constructor_kind + "_t", builder.use(constructor_kind + "_t")) for constructor_kind in KINDS],
            )
        )
    )
    return builder.module_builder.sequence(out)


def _tag_test(builder, tag_code_value, option_type, index, return_type):
    """The staged test of the tag code value `tag_cv` against the variant `index` (a host int: `some` is 0, `none`
    1): `some` holds when the tag is not zero."""

    def staged(expr):
        return unwrap_method(
            builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(expr)), return_type
        )

    zero = builder.module_builder.as_(
        builder.number(0), builder.lower(aspect_call(builder, xx(builder), option_type, "ot_m", "i32"))
    )
    return builder.if_else(
        builder.equal(index, builder.int_of(SOME)),
        staged(builder.not_(builder.equal(graft(builder, tag_code_value), zero))),
        staged(builder.equal(graft(builder, tag_code_value), zero)),
    )


def _field(builder, read, field):
    """An option type's variant info as the union-shaped field `field` (`tagged.Shape`), over `read(name)`, its own
    fields: the variants `some` (the element, in every slot) and `none` (the unit, no storage)."""
    names = {
        "names": lambda: builder.list_new(
            builder.module_builder.types_constkey(),
            builder.module_builder.as_(builder.string("some"), builder.module_builder.types_constkey()),
            builder.module_builder.as_(builder.string("none"), builder.module_builder.types_constkey()),
        ),
        "pooled": lambda: builder.list_new(
            _spool_type(builder), read("spool"), builder.option_none(builder.list_type(tm.int_type(builder)))
        ),
        "drops": lambda: builder.list_new(
            bool_type(builder), read("drops"), builder.module_builder.as_(builder.boolean(False), bool_type(builder))
        ),
        "elems": lambda: builder.list_new(eval_type(builder), read("elem"), read("unit")),
    }
    if field in names:
        return names[field]()
    return read(field)


def _shape():
    """An option's variants, for the bound-tagged-value machinery (tagged.py): the element is read from the
    storage."""
    return tagged.Shape(
        "ot",
        lambda builder, option_type, field: _field(
            builder, lambda field_name: aspect_call(builder, xx(builder), option_type, "ot_m", field_name), field
        ),
        lambda builder, option_type, field: _field(
            builder,
            lambda field_name: tm.lowered_interface_call_no_argument(
                builder,
                "ot_m",
                field_name,
                builder.call(
                    builder.module_builder.must_reinterpret(),
                    builder.tuple(option_type, builder.lower(object_type(builder, "ot"))),
                ),
            ),
            field,
        ),
        _tag_test,
        lambda builder: inner_field(builder, "pt"),
    )


def _objects(builder, statements):
    shape = _shape()
    base_fields = [entry(field_name, eval_type(builder)) for field_name in BASE_TYPES] + [
        entry("drops", bool_type(builder)),
        entry("floor", builder.field(builder.use("destructor"), "floor_t")),
        entry("slots", builder.list_type(eval_type(builder))),
        entry("spool", _spool_type(builder)),
    ]
    define_interface(builder, statements, "ot_m", *base_fields)
    define_object(builder, statements, "ot", "option type", builder.record(*base_fields))
    tagged.bound(builder, shape, statements)
    no = no_cast_to(builder)

    # ---- the constructors `some(v)`, `none(())`, `of((tag, v))`: constant callables that modules bind and export,
    # one object type each (`oc_some`, `oc_none`, `oc_of`) over the option's types and its result type `rt` ----
    define_empty_binding(builder, statements, "oebinding", "option constructor binding")

    def constructor(kind, call_statements):
        """The constructor `kind`'s object type: the option's types and `rt`; its call runs `stmts`."""
        object_name = "oc_" + kind
        callable_type(
            builder,
            statements,
            object_name,
            builder.concatenate(
                builder.string("option." + kind + "("),
                type_description(builder, inner_field(builder, "elem")),
                builder.string(")"),
            ),
            base_fields + [entry("rt", eval_type(builder))],
            lambda other: is_equal(
                builder,
                xx(builder),
                inner_field(builder, "elem"),
                aspect_call(builder, xx(builder), other, object_name + "_m", "elem"),
            ),
            "oebinding",
            call_statements,
        )

    # some(v): the tag 1 and the element's leaves
    constructor(
        "some",
        [
            builder.let(
                "c",
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), inner_field(builder, "elem"), argument(builder, "argument")
                    ),
                ),
            ),
            # the option takes the converted element whole (what the conversion made it hold ends)
            *tm.taken_whole(
                builder,
                builder.use("c"),
                lambda errors: tm.return_method(builder, builder.eresult_errors(tm.code_value_type(builder), errors)),
            ),
            builder.let("spl", _split(builder, builder.use("c"))),
            *_pair_value(
                builder,
                _tag_cell(builder, 1),
                builder.field(builder.use("spl"), "leaves"),
                builder.field(builder.use("spl"), "code"),
            ),
        ],
    )
    # none(()): the tag 0 and every slot's zero
    constructor(
        "none",
        [
            builder.let("zs", builder.list_new(code_value_type(builder))),
            builder.foreach(
                inner_field(builder, "slots"),
                "zt",
                builder.push(
                    builder.use("zs"),
                    retag_values(
                        builder,
                        unwrap_code_value_method(
                            builder,
                            interface_call(
                                builder,
                                builder.lower(builder.field(builder.use("values"), "zero_i")),
                                "zero",
                                builder.field(
                                    aspect_lookup(
                                        builder,
                                        xx(builder),
                                        builder.use("zt"),
                                        builder.lower(builder.field(builder.use("values"), "zero_i")),
                                    ),
                                    "value",
                                ),
                                builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                            ),
                        ),
                        builder.use("zt"),
                    ),
                ),
            ),
            *_pair_value(
                builder,
                _tag_cell(builder, 0),
                builder.use("zs"),
                code_value_code(builder, argument(builder, "argument")),
            ),
        ],
    )
    # of((tag, v)): the tag as given (its code first) and the element's leaves
    constructor(
        "of",
        [
            *tuple_elements_any(
                builder, "option.of: the argument must be a (tag, value) tuple", argument(builder, "argument"), "els"
            ),
            count_let(builder, "nels"),
            count_loop(builder, "nels", builder.use("els")),
            builder.if_only(
                builder.not_(builder.equal(builder.field(builder.use("nels"), "v"), builder.int_of(2))),
                return_method(
                    builder,
                    error_code_value(builder, loc(builder), "option.of: the argument must be a (tag, value) tuple"),
                ),
            ),
            # the tag and the value cast: the errors of both together
            *deferred_method(
                builder,
                code_value_type(builder),
                (
                    "tag",
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        inner_field(builder, "i32"),
                        builder.call_method(builder.use("els"), "get", builder.int_of(0)),
                    ),
                ),
                (
                    "ov",
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        inner_field(builder, "elem"),
                        builder.call_method(builder.use("els"), "get", builder.int_of(1)),
                    ),
                ),
            ),
            *tm.taken_whole(
                builder,
                builder.use("ov"),
                lambda errors: tm.return_method(builder, builder.eresult_errors(tm.code_value_type(builder), errors)),
            ),
            builder.let("spl", _split(builder, builder.use("ov"))),
            *_pair_value(
                builder,
                builder.stage(
                    graft(
                        builder,
                        code_value_of(
                            builder, code_none(builder, loc(builder)), code_value_value(builder, builder.use("tag"))
                        ),
                    )
                ),
                builder.field(builder.use("spl"), "leaves"),
                _codes(
                    builder, code_value_code(builder, builder.use("tag")), builder.field(builder.use("spl"), "code")
                ),
            ),
        ],
    )

    # ---- the option type: the pair tuple's aspects, except that it has no components and matches as a union ----
    statements.append(
        builder.implement_interface(
            builder.use("ot"),
            object_type(builder, "ot_m"),
            *[entry(field_name, inner_field(builder, field_name)) for field_name in BASE],
        )
    )
    levels_impl(builder, statements, "ot")
    statements.append(
        builder.implement_interface(
            builder.use("ot"),
            builder.field(builder.use("destructor"), "owner_m"),
            entry("under", inner_field(builder, "pt")),
        )
    )
    tagged.bound_type(builder, shape, statements)
    tagged.element_implementation(builder, shape, statements)
    tagged.raw_set_implementation(builder, shape, statements)
    self_type(
        builder,
        statements,
        "ot",
        builder.concatenate(
            builder.string("option("), type_description(builder, inner_field(builder, "elem")), builder.string(")")
        ),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "union")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "ot_m_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(
                        argument(builder, "key"), builder.lower(builder.field(builder.use("destructor"), "levels_m_id"))
                    ),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                # an option whose element drops is an owner over its pair (lifetimes' `owner_m`): a borrow of it
                # reads as the pair, matched through this type's union aspect
                (
                    builder.equal(
                        argument(builder, "key"), builder.lower(builder.field(builder.use("destructor"), "owner_m_id"))
                    ),
                    builder.if_else(
                        inner_field(builder, "drops"),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                        builder.option_none(builder.module_builder.types_aspect()),
                    ),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "field")),
                    builder.option_none(builder.module_builder.types_aspect()),
                ),
                # an option whose element drops drops, binds and takes parameters per variant (`tagged.py`)
                (
                    builder.equal(argument(builder, "key"), drop_aspect_id(builder)),
                    builder.if_else(
                        inner_field(builder, "drops"),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                        builder.option_none(builder.module_builder.types_aspect()),
                    ),
                ),
                (
                    builder.equal(argument(builder, "key"), element_aspect_id(builder)),
                    builder.if_else(
                        inner_field(builder, "drops"),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                        builder.option_none(builder.module_builder.types_aspect()),
                    ),
                ),
                *[
                    (
                        builder.equal(argument(builder, "key"), aspect_id(builder, constructor_kind)),
                        builder.if_else(
                            inner_field(builder, "drops"),
                            builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                            type_aspect(builder, xx(builder), inner_field(builder, "pt"), argument(builder, "key")),
                        ),
                    )
                    for constructor_kind in ["bind", "initial_bind", "set"]
                ],
            ],
            type_aspect(builder, xx(builder), inner_field(builder, "pt"), argument(builder, "key")),
        ),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")),
                    is_equal(builder, xx(builder), inner_field(builder, "pt"), argument(builder, "source_type")),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.if_only(
                builder.not_(
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "pt"),
                        code_value_value_type(builder, argument(builder, "cv")),
                    )
                ),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        "option: only the option's pair tuple can become an option",
                    ),
                ),
            ),
            builder.return_(ok_code_value(builder, retag_values(builder, argument(builder, "cv"), outer(builder)))),
        ),
        no,
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "ot_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "elem"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "ot_m", "elem"),
                    ),
                )
            ),
        ),
    )
    # `match` reads the pair: variant `some` holds when the tag is not zero; the `none` payload is the unit.
    statements.append(
        builder.implement_interface(
            builder.use("ot"),
            builder.eval_builtin("aspect_union"),
            entry(
                "variants",
                builder.list_new(
                    builder.module_builder.builtin("types", "aspect_union_variant"),
                    _variant(builder, "some", inner_field(builder, "elem")),
                    _variant(builder, "none", inner_field(builder, "unit")),
                ),
            ),
            entry(
                "test",
                body(
                    builder,
                    builder.let(
                        "ptag",
                        tagged.component(
                            builder,
                            _as_pair(builder, argument(builder, "base")),
                            builder.int_of(0),
                            code_value_type(builder),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            _tag_test(
                                builder,
                                builder.use("ptag"),
                                outer(builder),
                                argument(builder, "variant_index"),
                                code_value_type(builder),
                            ),
                        )
                    ),
                ),
            ),
            # an option value (a temporary: a bound one whose element drops is matched through its binding's
            # reference) gives its payload up, rebuilt from its slots: the case takes it
            entry(
                "extract",
                body(
                    builder,
                    builder.let("pair", _as_pair(builder, argument(builder, "base"))),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            tagged.payload_of(
                                builder,
                                shape,
                                outer(builder),
                                builder.use("pair"),
                                argument(builder, "variant_index"),
                                code_value_type(builder),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _type_parts(builder, fail, inner_return_type):
    """Host statements over `elem` (a constant element type) binding the option's types and constructors: `rt`
    (`type`), `oref`, `omut` (the borrow types), `view_t` (the view) and `<kind>_i`; `fail` (a `Fail`) leaves with the
    errors.
    """
    # the element type's drop and zero checks: the errors of both together
    each = fail_collect(builder, "__tc", builder.sequence())
    return [
        refuse_borrow_part(builder, "option.type", builder.string("the element type"), builder.use("elem"), fail),
        builder.let("floor", floor_join(builder, floor_none(builder), builder.use("elem"), inner_return_type)),
        # An element that drops makes the option drop (when some): the option's binding tracks it (`tagged.py`).
        builder.let("drops", has_aspect_type(builder, xx(builder), builder.use("elem"), drop_aspect(builder))),
        gather_let(builder, "__tc"),
        builder.if_only(
            builder.not_(
                has_aspect_type(
                    builder,
                    xx(builder),
                    builder.use("elem"),
                    builder.lower(builder.field(builder.use("values"), "zero_i")),
                )
            ),
            each(
                builder.concatenate(
                    builder.string("option.type: element type "),
                    type_description(builder, builder.use("elem")),
                    builder.string(" has no zero (values.zero_i)"),
                )
            ),
        ),
        fail_gathered(builder, "__tc", fail),
        builder.let("i32", builder.lower(builder.use("i32"))),
        builder.let("unit", builder.lower(builder.use("unit"))),
        # The element's part (a unit element has none): the storage holding it whole (the target's `union_storage`).
        builder.let("slots", builder.list_new(eval_type(builder))),
        builder.let(
            "spool",
            builder.if_else(
                is_equal(builder, xx(builder), builder.use("elem"), builder.use("unit")),
                builder.option_none(builder.list_type(tm.int_type(builder))),
                _storage_spool(builder),
            ),
        ),
        # The tuple type `(i32, s1, ..., sn)` the option is a view of.
        builder.let("ptypes", builder.list_new(builder.module_builder.eval_type(), builder.use("i32"))),
        builder.foreach(builder.use("slots"), "pst", builder.push(builder.use("ptypes"), builder.use("pst"))),
        builder.let(
            "pt", builder.call(builder.lower(builder.field(builder.use("lib"), "h_tuple")), builder.use("ptypes"))
        ),
        builder.let(
            "ot_i", construct(builder, "ot", *[entry(field_name, builder.use(field_name)) for field_name in BASE])
        ),
        builder.let("view_t", builder.module_builder.as_(builder.use("ot_i"), builder.module_builder.eval_type())),
        # The option is its own type: what it holds is owned through its binding (`tagged.py`).
        builder.let(
            "oo",
            builder.record(
                entry("type", builder.use("view_t")),
                *[
                    entry(
                        borrow_kind,
                        builder.call(
                            builder.lower(builder.field(builder.use("destructor"), borrow_kind)),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("type", builder.use("view_t")),
                            ),
                        ),
                    )
                    for borrow_kind in ["ref", "mut"]
                ],
            ),
        ),
        builder.let("rt", builder.field(builder.use("oo"), "type")),
        builder.let("oref", builder.field(builder.use("oo"), "ref")),
        builder.let("omut", builder.field(builder.use("oo"), "mut")),
        *[
            builder.let(
                kind + "_i",
                construct(
                    builder,
                    "oc_" + kind,
                    *[entry(field_name, builder.use(field_name)) for field_name in BASE],
                    entry("rt", builder.use("rt")),
                ),
            )
            for kind in KINDS
        ],
    ]


def _storage_spool(builder):
    """`option.type`'s slots of a non-unit element: the storage holding it whole, pushed on `slots`; its part
    index."""
    return builder.module_builder.labeled(
        "__sl",
        builder.sequence(
            builder.push(
                builder.use("slots"),
                tagged.storage_type(builder, builder.list_new(eval_type(builder), builder.use("elem"))),
            ),
            builder.module_builder.return_to(
                "__sl",
                builder.option_some(
                    builder.list_type(tm.int_type(builder)), builder.list_new(tm.int_type(builder), builder.int_of(0))
                ),
            ),
        ),
    )


def _types_record_type(builder):
    """The record of types `option.types` yields."""
    return builder.record(
        entry("type", eval_type(builder)),
        entry("ref", eval_type(builder)),
        entry("mut", eval_type(builder)),
        *[entry(kind + "_t", eval_type(builder)) for kind in KINDS],
        *[entry(kind, builder.module_builder.eval_value()) for kind in KINDS],
    )


def module(builder):
    target = TargetLlvm()
    statements = []
    target.imports(builder, statements)
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    statements.append(builder.let("elem_view", builder.import_local("elem_view", elem_view.FILE)))
    bind_value_aspects(builder, statements)
    statements.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    statements.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    # The borrow machinery (lifetimes.atz) under the names the shared builders use (borrows.py): a bound union whose
    # payloads drop is a root in its tracker and borrows as a borrow type over its tuple (tagged.py).
    statements.append(builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE_SYS)))
    bind_exports(builder, statements, builder.use("lifetimes"))
    for borrow_kind in ["ref", "mut"]:
        statements.append(builder.let("c_" + borrow_kind, builder.field(builder.use("lifetimes"), borrow_kind)))
    statements.append(
        builder.let("oref_m", builder.record(entry("type", builder.field(builder.use("destructor"), "oref_m"))))
    )
    statements.append(builder.let("d", builder.define()))
    statements.append(builder.option_type_let())
    statements.append(builder.let("i32", builder.field(builder.use("lib"), "i32")))
    statements.append(builder.let("unit", builder.field(builder.use("lib"), "unit")))
    statements.append(builder.let("void", builder.field(builder.use("lib"), "void")))
    _objects(builder, statements)
    parts = [
        builder.let("argv", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(builder, error_code_value(builder, loc(builder), "option.type: argument has no value")),
        ),
        *const_type_argument(builder, "option.type", builder.use("argv"), "elem"),
        *_type_parts(builder, fail_return(builder), code_value_type(builder)),
        # The constructors' lowering wrappers, made here (host code) and lowered into the result.
        *[builder.let(kind + "_w", lower_wrapper(builder, builder.use(kind + "_i"))) for kind in KINDS],
        builder.return_(
            builder.eresult_ok(
                builder.module_builder.types_code_value(),
                unwrap_code_value_method(
                    builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(_setup(builder)))
                ),
            )
        ),
    ]
    const_function(
        builder,
        statements,
        "option_b",
        "option.type",
        body(builder, *parts),
        result=owner_result(
            *[(constructor_kind, "wrapper") for constructor_kind in KINDS],
            *[(constructor_kind + "_t", "type") for constructor_kind in KINDS],
        ),
        arg="type",
    )
    # `option.types({xx, loc, elem})`: a host function (callable from another module's host code, like
    # destructor.owned_of) yielding the same types as plain types: `{type, ref, mut, some_t, none_t, of_t}`.
    function_definition(
        builder,
        statements,
        "option",
        "c_types",
        builder.record(
            entry("xx", xx_type(builder)), entry("loc", loc_type(builder)), entry("elem", eval_type(builder))
        ),
        _types_record_type(builder),
    )
    function_fails(builder, "c_types")
    function_implementation(
        builder,
        statements,
        "c_types",
        body(
            builder,
            builder.let("elem", argument(builder, "elem")),
            *_type_parts(
                builder,
                Fail(
                    lambda message: fail_error(builder, loc(builder), message),
                    lambda errors: fail_errors(builder, errors),
                    True,
                ),
                None,
            ),
            builder.return_(
                builder.record(
                    entry("type", builder.use("rt")),
                    entry("ref", builder.use("oref")),
                    entry("mut", builder.use("omut")),
                    *[
                        entry(
                            kind + "_t",
                            builder.module_builder.as_(builder.use(kind + "_i"), builder.module_builder.eval_type()),
                        )
                        for kind in KINDS
                    ],
                    # the constructors' lowering wrappers
                    *[entry(kind, lower_wrapper(builder, builder.use(kind + "_i"))) for kind in KINDS],
                )
            ),
        ),
    )
    statements.append(builder.finish(builder.use("d")))
    statements.append(
        builder.return_(
            builder.record(
                entry("type", builder.field(builder.use("option_b"), "func")),
                entry("types", builder.use("c_types")),
                entry("types_t", _types_record_type(builder)),
            )
        )
    )

    return statements
