"""enum-llvm.atz: an enumeration, a value that is one of a fixed set of named variants without payloads.

`enum.type(("red", "green", ...))` yields `{type, of_index, make}` for variant keys (a tuple of constant keys:
strings, integers, booleans, uniques, or records of those; constant keys take the function at the caller's compile time,
names made at runtime take its host-runtime twin, as every library factory): the type, `of_index(i)` (the variant at the
runtime i32 index `i` as an option, option.atz's over the enumeration: none out of range; a variant's index is the value
`as i32`) and `make`, a map from each name to its constructor, `make.get("red")(())` the constant of that variant (a
function value, as option.atz's `none`: a target constant exists only in target code, so the record holds callables). An
enumeration is the target's i32 (the variant's index) viewed as its own type: it binds, is assigned, compares with `==`,
passes to and returns from functions and is stored (values.atz `size`, `zero`: the first variant) exactly like an i32,
but nothing converts into it except a constant integer in range (how the constructors make the constants). It is read
with `match`: the type implements `eval.aspect_union` (one variant per name, each with the target's unit as its
payload), whose `test` compares the index and whose `extract` yields the unit, so a match over an enumeration is checked
for exhaustiveness.
"""

from .. import target_mb as tm
from ..core import values
from ..eco_mb import entry
from ..target_mb import (
    TargetLlvm,
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    aspect_interface,
    interface_call,
    body,
    bool_type,
    callable_type,
    cast_value,
    code_none,
    code_sequence,
    const_argument,
    const_eval_in,
    const_function,
    const_result,
    count_let,
    count_loop,
    code_value_of,
    code_value_code,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_empty_binding,
    define_interface,
    define_object,
    error_code_value,
    fresh_unique,
    graft,
    has_aspect,
    inner_field,
    int_type,
    is_const,
    is_equal,
    loc,
    aspect_of_type,
    lower_wrapper,
    lower_use,
    construct,
    ok_code_value,
    operator_id,
    or_bool,
    outer,
    return_method,
    retag_values,
    self_type,
    object_type,
    eval_type,
    type_description,
    type_aspect,
    unique_type,
    unwrap_code_value_method,
    unwrap_method,
    wrapper_data,
    xx,
)
from . import option as option_lib

FILE = "enum-llvm.atz"

# What an enumeration type carries: its identity, the variant names, i32 (its representation) and the target's unit
# (every variant's payload type).
FIELDS = [
    ("id", unique_type),
    ("names", lambda builder: builder.list_type(builder.module_builder.types_constkey())),
    ("i32", eval_type),
    ("unit", eval_type),
]


def _staged(builder, expr):
    return unwrap_code_value_method(builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(expr)))


def _as_i32(builder, code_value):
    """The enumeration value `cv` viewed as its i32."""
    return retag_values(builder, code_value, inner_field(builder, "i32"))


def _index_constant(builder, index_expr):
    """The i32 constant `index_expr` (a host int) in target code."""
    return _staged(
        builder, builder.module_builder.as_(builder.lower(index_expr), builder.lower(inner_field(builder, "i32")))
    )


def _unit_value(builder):
    return code_value_of(
        builder,
        code_none(builder, loc(builder)),
        builder.call(builder.eval_builtin("value_empty"), inner_field(builder, "unit")),
    )


def _callable(builder, statements, object_name, description, fields, same, call_statements):
    """An enumeration's callable object type `obj` over `fields`: described by `desc` after the enumeration's, equal
    to another over the same `et` when `same(other)` holds; its call runs `stmts`, which end in `_call_result`.
    """
    callable_type(
        builder,
        statements,
        object_name,
        builder.concatenate(type_description(builder, inner_field(builder, "et")), builder.string("." + description)),
        fields,
        lambda other: and_bool(
            builder,
            is_equal(
                builder,
                xx(builder),
                inner_field(builder, "et"),
                aspect_call(builder, xx(builder), other, object_name + "_m", "et"),
            ),
            same(other),
        ),
        "eebinding",
        call_statements,
    )


def _call_result(builder, code_value):
    """Ends a callable's call: the code value `cv` after the callee's own code."""
    return builder.return_(
        ok_code_value(
            builder,
            code_value_of(
                builder,
                unwrap_method(
                    builder,
                    code_sequence(
                        builder,
                        code_value_code(builder, argument(builder, "function")),
                        code_value_code(builder, code_value),
                    ),
                    builder.module_builder.types_code_value(),
                ),
                code_value_value(builder, code_value),
            ),
        )
    )


def _constructors(builder, statements):
    """`ec{index, et}`: a variant's constructor, the callable whose call `red(())` yields the variant's constant;
    `eo{et, i32}`: the adopter, whose call views a runtime i32 as the enumeration (the library's own: nothing else
    converts a runtime integer into it); `eof{et, i32, count, some, none, adopt}`: `of_index`, whose call yields the
    option of the variant at a runtime index (`adopt` the adopter, `some`/`none` the option's constructors).
    """
    define_empty_binding(builder, statements, "eebinding", "enumeration constant binding")
    _callable(
        builder,
        statements,
        "ec",
        "constant",
        [entry("index", builder.module_builder.types_int()), entry("et", eval_type(builder))],
        lambda other: builder.equal(
            inner_field(builder, "index"), aspect_call(builder, xx(builder), other, "ec_m", "index")
        ),
        [
            builder.let(
                "c",
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder,
                        xx(builder),
                        loc(builder),
                        inner_field(builder, "et"),
                        _host_int(builder, inner_field(builder, "index")),
                    ),
                ),
            ),
            _call_result(builder, builder.use("c")),
        ],
    )
    _callable(
        builder,
        statements,
        "eo",
        "adopt",
        [entry("et", eval_type(builder)), entry("i32", eval_type(builder))],
        lambda other: builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
        [
            builder.let(
                "c",
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), inner_field(builder, "i32"), argument(builder, "argument")
                    ),
                ),
            ),
            builder.let("r", retag_values(builder, builder.use("c"), inner_field(builder, "et"))),
            _call_result(builder, builder.use("r")),
        ],
    )
    _callable(
        builder,
        statements,
        "eof",
        "of_index",
        [
            entry("et", eval_type(builder)),
            entry("i32", eval_type(builder)),
            entry("count", builder.module_builder.types_int()),
            entry("some", builder.module_builder.eval_value()),
            entry("none", builder.module_builder.eval_value()),
            entry("adopt", builder.module_builder.eval_value()),
        ],
        lambda other: builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
        [
            builder.let(
                "icv",
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), inner_field(builder, "i32"), argument(builder, "argument")
                    ),
                ),
            ),
            builder.let(
                "r",
                _staged(
                    builder,
                    builder.module_builder.labeled(
                        "c",
                        builder.sequence(
                            builder.let("__i", graft(builder, builder.use("icv"))),
                            builder.module_builder.return_to(
                                "c",
                                builder.if_else(
                                    builder.module_builder.operator_lt(builder.use("__i"), builder.number(0)),
                                    builder.call(builder.lower(inner_field(builder, "none")), builder.tuple()),
                                    builder.if_else(
                                        builder.module_builder.operator_ge(
                                            builder.use("__i"), builder.lower(inner_field(builder, "count"))
                                        ),
                                        builder.call(builder.lower(inner_field(builder, "none")), builder.tuple()),
                                        builder.call(
                                            builder.lower(inner_field(builder, "some")),
                                            builder.call(
                                                builder.lower(inner_field(builder, "adopt")), builder.use("__i")
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            _call_result(builder, builder.use("r")),
        ],
    )


def _host_int(builder, value):
    """The host integer `n` as a code value (a constant: it casts to the enumeration in the caller's context)."""
    return unwrap_code_value_method(
        builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(builder.lower(value)))
    )


def _delegated(builder, key):
    """Whether the aspect `key` is one an enumeration takes from its i32."""
    ids = [
        builder.lower(builder.field(builder.use("lib"), "type_id")),
        builder.lower(builder.field(builder.use("lib"), "int_id")),
    ]
    ids += [
        builder.lower(builder.field(builder.use("values"), name))
        for name in ["size_id", "align_id", "zero_id", "hash_id", "eq_id"]
    ]
    ids += [aspect_id(builder, name) for name in ["initial_bind", "bind", "reference"]] + [
        operator_id(builder, "eq"),
        operator_id(builder, "ne"),
    ]
    test = builder.equal(key, ids[0])
    for aspect_key in ids[1:]:
        test = or_bool(builder, test, builder.equal(key, aspect_key))
    return test


def _objects(builder, statements):
    _constructors(builder, statements)
    fields = [entry(field_name, field_type(builder)) for field_name, field_type in FIELDS]
    define_interface(builder, statements, "et_m", *fields)
    define_object(builder, statements, "et", "enumeration type", builder.record(*fields))
    statements.append(
        builder.implement_interface(
            builder.use("et"),
            object_type(builder, "et_m"),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in FIELDS]
        )
    )
    # ---- the type: an i32's aspects, except that it is read with `match`, its constants are its fields and
    # nothing but itself converts into it ----
    self_type(
        builder,
        statements,
        "et",
        builder.concatenate(
            builder.string("enum("), tm.keys_joined(builder, inner_field(builder, "names"), "|"), builder.string(")")
        ),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "union")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "field")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "set")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "et_m_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
            ],
            # the integer's aspects an enumeration keeps: its target type, storage, identity, size and alignment,
            # hashing and equality; never its arithmetic, ordering or bit operations
            builder.if_else(
                _delegated(builder, argument(builder, "key")),
                type_aspect(builder, xx(builder), inner_field(builder, "i32"), argument(builder, "key")),
                builder.option_none(builder.module_builder.types_aspect()),
            ),
        ),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")),
                    is_const(builder, xx(builder), argument(builder, "source_type")),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let(
                "index",
                builder.call(
                    builder.eval_builtin("const_numeric_to_double"),
                    builder.record(
                        entry("xx", xx(builder)), entry("value", code_value_value(builder, argument(builder, "cv")))
                    ),
                ),
            ),
            builder.let("ii", builder.call_method(builder.use("index"), "trunc", int_type(builder))),
            count_let(builder, "n"),
            count_loop(builder, "n", inner_field(builder, "names")),
            builder.if_only(
                or_bool(
                    builder,
                    builder.not_(
                        builder.equal(
                            builder.module_builder.as_(builder.use("ii"), builder.types_double()), builder.use("index")
                        )
                    ),
                    or_bool(
                        builder,
                        builder.module_builder.operator_lt(builder.use("ii"), builder.int_of(0)),
                        builder.not_(
                            builder.module_builder.operator_lt(builder.use("ii"), builder.field(builder.use("n"), "v"))
                        ),
                    ),
                ),
                return_method(
                    builder,
                    error_code_value(builder, loc(builder), "enum: the index is out of the enumeration's range"),
                ),
            ),
            builder.let(
                "iv",
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), inner_field(builder, "i32"), argument(builder, "cv")
                    ),
                ),
            ),
            builder.return_(ok_code_value(builder, retag_values(builder, builder.use("iv"), outer(builder)))),
        ),
        # an enumeration value converts to its i32 (its index), and to nothing else
        is_equal(builder, xx(builder), inner_field(builder, "i32"), argument(builder, "dest_type")),
        body(builder, builder.return_(ok_code_value(builder, _as_i32(builder, argument(builder, "cv"))))),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "et_m"),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "et_m", "id"),
                    ),
                )
            ),
        ),
    )
    # Assignment: the value converted to the enumeration (a variant, or a constant index; never a runtime integer),
    # then the i32's store of it. A delegated `set` would let the i32's conversion take any integer.
    statements.append(
        builder.implement_interface(
            builder.use("et"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder,
                    builder.let(
                        "ev",
                        unwrap_code_value_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                        ),
                    ),
                    builder.return_(
                        interface_call(
                            builder,
                            builder.module_builder.eval_aspect_set(),
                            "set",
                            aspect_of_type(
                                builder,
                                xx(builder),
                                inner_field(builder, "i32"),
                                builder.module_builder.eval_aspect_set(),
                            ),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("target", argument(builder, "target")),
                                entry("value", _as_i32(builder, builder.use("ev"))),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # `match`: variant `i` holds when the index is `i`; every payload is the unit.
    statements.append(
        builder.implement_interface(
            builder.use("et"),
            builder.eval_builtin("aspect_union"),
            entry(
                "variants",
                builder.sequence(
                    builder.let(
                        "vs", builder.list_new(builder.module_builder.builtin("types", "aspect_union_variant"))
                    ),
                    builder.foreach(
                        inner_field(builder, "names"),
                        "n",
                        builder.push(
                            builder.use("vs"),
                            builder.call(
                                builder.eval_builtin("aspect_union_variant"),
                                builder.record(
                                    entry("key", builder.use("n")),
                                    entry("type", inner_field(builder, "unit")),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(builder.use("vs")),
                ),
            ),
            entry(
                "test",
                body(
                    builder,
                    builder.let("v", _as_i32(builder, argument(builder, "base"))),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            _staged(
                                builder,
                                builder.equal(
                                    graft(builder, builder.use("v")),
                                    builder.module_builder.as_(
                                        builder.lower(argument(builder, "variant_index")),
                                        builder.lower(inner_field(builder, "i32")),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "extract",
                body(builder, builder.return_(builder.eresult_ok(code_value_type(builder), _unit_value(builder)))),
            ),
        )
    )
    # The constants: `color.red` is the index of `red` as the enumeration.
    statements.append(
        builder.implement_interface(
            builder.use("et"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.let(
                        "vi", tm.member_index(builder, inner_field(builder, "names"), argument(builder, "key"))
                    ),
                    builder.if_only(
                        builder.not_(builder.equal(builder.use("vi"), builder.int_of(-1))),
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                retag_values(builder, _index_constant(builder, builder.use("vi")), outer(builder)),
                            ),
                        ),
                    ),
                    builder.return_(
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("enum: no variant "), tm.key_string(builder, argument(builder, "key"))
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def module(builder):
    target = TargetLlvm()
    statements = []
    target.imports(builder, statements)
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    statements.append(builder.let("option", builder.import_local("option", option_lib.FILE)))
    statements.append(builder.let("d", builder.define()))
    statements.append(builder.option_type_let())
    statements.append(builder.let("i32", builder.field(builder.use("lib"), "i32")))
    statements.append(builder.let("unit", builder.field(builder.use("lib"), "unit")))
    _objects(builder, statements)
    names_specification = ("tuple", "key", builder.module_builder.types_constkey())
    parts = [
        *const_argument(builder, "enum.type", argument(builder, "argument"), names_specification, "names"),
        builder.let(
            "et_i",
            construct(
                builder,
                "et",
                entry("id", fresh_unique(builder)),
                entry("names", builder.use("names")),
                entry("i32", builder.lower(builder.use("i32"))),
                entry("unit", builder.lower(builder.use("unit"))),
            ),
        ),
        builder.let("et_t", builder.module_builder.as_(builder.use("et_i"), builder.module_builder.eval_type())),
        # the option over the enumeration (`of_index`'s result) and its constructors
        builder.let(
            "optr",
            unwrap_method(
                builder,
                builder.call(
                    builder.lower(builder.field(builder.use("option"), "types")),
                    builder.record(
                        entry("xx", xx(builder)), entry("loc", loc(builder)), entry("elem", builder.use("et_t"))
                    ),
                ),
                code_value_type(builder),
            ),
        ),
        count_let(builder, "n"),
        count_loop(builder, "n", builder.use("names")),
        builder.let(
            "eo_w",
            lower_wrapper(
                builder,
                construct(
                    builder, "eo", entry("et", builder.use("et_t")), entry("i32", builder.lower(builder.use("i32")))
                ),
            ),
        ),
        builder.let(
            "eof_w",
            lower_wrapper(
                builder,
                construct(
                    builder,
                    "eof",
                    entry("et", builder.use("et_t")),
                    entry("i32", builder.lower(builder.use("i32"))),
                    entry("count", builder.field(builder.use("n"), "v")),
                    entry("some", builder.field(builder.use("optr"), "some")),
                    entry("none", builder.field(builder.use("optr"), "none")),
                    entry("adopt", builder.use("eo_w")),
                ),
            ),
        ),
        # the constructors by name
        builder.let(
            "make", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.types_lower_empty())
        ),
        builder.let("mi", builder.record(entry("v", builder.int_of(0)))),
        builder.foreach(
            builder.use("names"),
            "mn",
            builder.sequence(
                builder.call_method(
                    builder.use("make"),
                    "put",
                    builder.tuple(
                        builder.use("mn"),
                        wrapper_data(
                            builder,
                            lower_wrapper(
                                builder,
                                construct(
                                    builder,
                                    "ec",
                                    entry("index", builder.field(builder.use("mi"), "v")),
                                    entry("et", builder.use("et_t")),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.increment(builder.field(builder.use("mi"), "v")),
            ),
        ),
        const_result(
            builder, ("type", builder.use("et_t")), ("of_index", builder.use("eof_w")), ("make", builder.use("make"))
        ),
    ]
    const_function(
        builder,
        statements,
        "enum_b",
        "enum.type",
        body(builder, *parts),
        result=(
            "rec",
            [("type", "type"), ("of_index", "wrapper"), ("make", ("keyed", "wrapper"))],
        ),
        arg=names_specification,
    )
    statements.append(builder.finish(builder.use("d")))
    statements.append(builder.return_(builder.record(entry("type", builder.field(builder.use("enum_b"), "func")))))

    return statements
