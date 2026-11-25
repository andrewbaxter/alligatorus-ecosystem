"""java.atz, part two: the value types. Every java type answers `vtype_m` (its descriptor, its sort, itself as
base), `bind` (a value already in a fresh local of its own is the binding; anything else is stored into one),
`initial_bind` (a parameter's or a catch's slot is a local), `set` (a store into a local, a static or an instance
field, an array element) and the reference aspect of the value model (primitives and strings sit in their slot;
objects are references).

Numeric types: `int`, `long`, `float`, `double`, `byte`, `short`, `char` (`byte`, `short` and `char` compute as
ints and narrow their results), with the JVM's operators; a constant converts to each (an integer in range, an
integral or any value for the floats), a narrower type widens losslessly (`byte`/`short` into every wider one,
`char` into `int`, `long`, `float` and `double`, `int` into `long` and `double`, `float` into `double`); `wrap`,
`to_float` and `trunc` convert lossily; `lt`/`le` on floats compare with `fcmpg`/`dcmpg` and `gt`/`ge` with
`fcmpl`/`dcmpl`, so every ordering of a NaN is false. `bool` (`and`/`or` short-circuit by jumps, a constant
`true`/`false`), `string` (`+` is `concat`, comparisons `equals`/`compareTo`, `length`), `void` (a function's
absent result). `fn{params, ret[, throws]}` is a function type: its values are `MethodHandle`s; a call of a value
whose source is a function symbol or a JDK static method is `invokestatic`, of any other `MethodHandle.invokeExact`.
`array{elem}` is a JVM array (`a.length`, `a.at(i)` a place, a tuple literal converts), `array_new{elem}(len)` makes
one; `is{ty}(v)` is `instanceof`, `cast{ty}(v)` `checkcast`."""

from .. import target_builder
from ..source_builder import entry
from ..target_builder import (
    argument,
    aspect_call,
    aspect_id,
    aspect_interface,
    body,
    cast_to_panic,
    cast_value,
    count_let,
    code_value_code,
    code_value_type,
    code_value_value_type,
    code_value_value,
    bool_false,
    error_code_value,
    has_aspect,
    has_aspect_type,
    inner_field,
    is_const,
    is_equal,
    loc,
    aspect_of_type,
    lower_use,
    no_cast_to,
    ok_code_value,
    operator_interface,
    operator_id,
    or_bool,
    outer,
    reinterpret,
    return_method,
    self_type,
    source_type,
    object_type,
    eval_type,
    type_description,
    type_can_cast_from,
    xx,
)
from .asm_tables import OP
from .java_core import (
    HANDLE_DESCRIPTOR,
    METHOD_HANDLE,
    SORT_DOUBLE,
    SORT_FLOAT,
    SORT_INT,
    SORT_LONG,
    SORT_REF,
    SORT_VOID,
    append_code,
    class_of,
    code_of,
    java_code_value,
    ensure_local,
    fresh_local,
    host_call,
    host_call_record,
    instructions_new,
    load,
    method_descriptor_of,
    sort_of,
    store_into,
    use_unit_option,
    java_value_of,
    java_value,
    current_module,
    current_module_in,
)

# (object, description, marker, sort, descriptor, category)
NUMERIC = [
    ("vt_int", "int", "vint_m", SORT_INT, "I", "int"),
    ("vt_long", "long", "vlong_m", SORT_LONG, "J", "int"),
    ("vt_float", "float", "vfloat_m", SORT_FLOAT, "F", "float"),
    ("vt_double", "double", "vdouble_m", SORT_DOUBLE, "D", "float"),
    ("vt_byte", "byte", "vbyte_m", SORT_INT, "B", "int"),
    ("vt_short", "short", "vshort_m", SORT_INT, "S", "int"),
    ("vt_char", "char", "vchar_m", SORT_INT, "C", "int"),
]
# the types each numeric type converts from losslessly (markers), and the conversion instruction
WIDEN = {
    "vt_short": {"vbyte_m": None},
    "vt_int": {"vbyte_m": None, "vshort_m": None, "vchar_m": None},
    "vt_long": {"vbyte_m": "i2l", "vshort_m": "i2l", "vchar_m": "i2l", "vint_m": "i2l"},
    "vt_float": {"vbyte_m": "i2f", "vshort_m": "i2f", "vchar_m": "i2f"},
    "vt_double": {"vbyte_m": "i2d", "vshort_m": "i2d", "vchar_m": "i2d", "vint_m": "i2d", "vfloat_m": "f2d"},
    "vt_byte": {},
    "vt_char": {},
}
# integer ranges
RANGES = {
    "vt_int": (-(2**31), 2**31 - 1),
    "vt_byte": (-128, 127),
    "vt_short": (-32768, 32767),
    "vt_char": (0, 65535),
}
NARROW = {"vt_byte": "i2b", "vt_short": "i2s", "vt_char": "i2c"}
PREFIX = {SORT_INT: "i", SORT_LONG: "l", SORT_FLOAT: "f", SORT_DOUBLE: "d"}
BIN_OPS = ["add", "sub", "mul", "div", "mod"]
BIT_OPS = ["and", "or", "xor", "shl", "shr", "ushr"]
JVM_OP = {"mod": "rem"}
COMPARE_OPERATORS = {"eq": "eq", "ne": "ne", "lt": "lt", "le": "le", "gt": "gt", "ge": "ge"}
# the comparison instruction of a sort: `lt`/`le` on floats take the NaN-is-greater form
COMPARE_INSTRUCTIONS = {SORT_LONG: ("lcmp", "lcmp"), SORT_FLOAT: ("fcmpl", "fcmpg"), SORT_DOUBLE: ("dcmpl", "dcmpg")}
# the java types whose values sit in their slot by value (a mutable reference to such a place cannot be kept)
SLOT_TYPES = frozenset([obj for obj, *_ in NUMERIC] + ["vt_bool", "vt_string", "vt_unit"])
# the identity markers: a stand-in answers every aspect of the type it names except these
IDENTITY_MARKERS = [
    "vunitt_m",
    "vint_m",
    "vlong_m",
    "vfloat_m",
    "vdouble_m",
    "vbyte_m",
    "vshort_m",
    "vchar_m",
    "vbool_m",
    "vstring_m",
    "vvoid_m",
    "vfn_m",
    "varray_m",
    "vfdep_m",
    "vstatic_m",
    "vrec_m",
    "vtagged_m",
    "vobj_m",
    "vimpl_m",
]


def java_bool_type(builder):
    return target_builder.construct_with(builder, "vt_bool", builder.tuple())


def java_int_type(builder):
    return target_builder.construct_with(builder, "vt_int", builder.tuple())


def java_string_type(builder):
    return target_builder.construct_with(builder, "vt_string", builder.tuple())


def java_array_type(builder, element, descriptor):
    """The `array{elem}` type (`desc`: the element's descriptor)."""
    return target_builder.construct_with(
        builder, "vt_array", builder.record(entry("element", element), entry("desc", descriptor))
    )


def _java_type(
    builder,
    statements,
    shorthands,
    obj,
    descriptor,
    marker,
    sort,
    jdesc,
    aspect_ids,
    can_cast_from,
    cast_from,
    is_equal_,
    marker_fields=(),
    exporter=None,
    cast_to=None,
):
    """A java value type (`tm.target_value_type`): `jdesc` its descriptor, `sort` its sort; its storage class is
    `SLOT_TYPES`."""
    target_builder.target_value_type(
        builder,
        statements,
        obj,
        descriptor,
        "vtype_m",
        [entry("desc", jdesc), entry("sort", shorthands.n(sort)), entry("base", outer(builder))],
        marker,
        aspect_ids,
        can_cast_from,
        cast_from,
        is_equal_,
        marker_fields,
        exporter,
        cast_to,
        "vbinding",
        [
            lambda builder, statements, obj: _bind_implementation(builder, statements, shorthands, obj),
            lambda builder, statements, obj: _set_implementation(builder, statements, shorthands, obj),
            # the reference aspect (the value model): a place is a `vval` that can be stored to; a kept reference is
            # the same value no longer marked a place; a mutable reference to a `SLOT_TYPES` place cannot be kept
            lambda builder, statements, obj: target_builder.reference_impl_kept(
                builder,
                statements,
                obj,
                obj in SLOT_TYPES,
                "java",
                "local or field",
                lambda code_value: java_value_of(builder, code_value),
                lambda vo: java_value(
                    builder,
                    outer(builder),
                    builder.call_method(vo, "src", builder.tuple()),
                    builder.call_method(vo, "temp", builder.tuple()),
                    False,
                ),
            ),
        ],
    )


def _bind_implementation(builder, statements, shorthands, obj):
    """`let` of an `obj` value: a temp (a fresh local of its own) is the binding; anything else is stored into one."""
    br_t = builder.module_builder.types_bind_result()
    statements.append(
        builder.implement_interface(
            builder.use(obj),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                body(
                    builder,
                    builder.let(
                        "v",
                        target_builder.unwrap_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "cv")),
                            br_t,
                        ),
                    ),
                    builder.let("out", instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                    builder.let("vo", java_value_of(builder, builder.use("v"))),
                    builder.let(
                        "r",
                        builder.if_else(
                            builder.call_method(builder.use("vo"), "temp", builder.tuple()),
                            host_call(
                                builder, "h_local_index", builder.call_method(builder.use("vo"), "src", builder.tuple())
                            ),
                            fresh_local(builder, current_module_in(builder, br_t), outer(builder)),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.call_method(builder.use("vo"), "temp", builder.tuple())),
                        builder.sequence(
                            load(builder, builder.use("out"), builder.use("v")),
                            store_into(builder, builder.use("out"), builder.use("r"), outer(builder)),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            br_t,
                            builder.call(
                                builder.module_builder.eval_bind_result(),
                                builder.record(
                                    entry("code", code_of(builder, builder.use("out"))),
                                    entry(
                                        "binding",
                                        target_builder.construct(
                                            builder,
                                            "vbinding",
                                            entry("index", builder.use("r")),
                                            entry("ty", outer(builder)),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _set_implementation(builder, statements, shorthands, obj):
    """Assignment to an `obj` place (a local, a static field, an instance field)."""
    statements.append(
        builder.implement_interface(
            builder.use(obj),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder,
                    *target_builder.deferred_method(
                        builder,
                        code_value_type(builder),
                        (
                            "tg",
                            target_builder.as_eresult(
                                builder,
                                builder.module_builder.labeled(
                                    "__tpl",
                                    builder.sequence(
                                        builder.let(
                                            "__t0",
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
                                                    java_value_of(builder, builder.use("__t0")),
                                                    "place",
                                                    builder.tuple(),
                                                )
                                            ),
                                            target_builder.fail_error(
                                                builder, loc(builder), "java: this value is not a variable or field"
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
                    builder.let("out", instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("tg"))),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                    builder.foreach(
                        host_call_record(
                            builder,
                            "h_store_to",
                            entry("xx", xx(builder)),
                            entry("place", java_value_of(builder, builder.use("tg"))),
                            entry("value", java_value_of(builder, builder.use("v"))),
                        ),
                        "__si",
                        target_builder.push(builder, builder.use("out"), builder.use("__si")),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder, target_builder.code_value_no_value(builder, code_of(builder, builder.use("out")))
                        )
                    ),
                ),
            ),
        )
    )


def stand_in_dispatch(builder, own_marker, held):
    """The aspects of a type standing in for the type `held` (a dependency, a static): `tm.stand_in_dispatch` over
    VT_IDENT."""
    return target_builder.stand_in_dispatch(builder, own_marker, held, IDENTITY_MARKERS)


# --- operations ---


def _binary_operator(builder, statements, shorthands, obj, op_, rty, emit, numeric=False):
    """`op_` on `obj` values: both operands converted to this type, their loads then `emit(out)` (statements appending
    the operation), the result stored into a fresh local of type `rty`. `numeric`: an operand of a wider java
    numeric type (one this type widens into losslessly) makes it the wider type's operation."""
    widen = []
    if numeric:
        rt = code_value_value_type(builder, argument(builder, "reference"))
        widen = [
            builder.if_only(
                target_builder.and_bool(
                    builder,
                    target_builder.and_bool(
                        builder,
                        builder.not_(is_equal(builder, xx(builder), outer(builder), rt)),
                        builder.not_(is_const(builder, xx(builder), rt)),
                    ),
                    target_builder.and_bool(
                        builder,
                        builder.not_(
                            target_builder.type_can_cast_from(builder, xx(builder), loc(builder), outer(builder), rt)
                        ),
                        target_builder.and_bool(
                            builder,
                            has_aspect(builder, xx(builder), rt, "vtype_m"),
                            target_builder.type_can_cast_from(builder, xx(builder), loc(builder), rt, outer(builder)),
                        ),
                    ),
                ),
                return_method(
                    builder,
                    target_builder.interface_call(
                        builder,
                        operator_interface(builder, op_),
                        op_,
                        aspect_of_type(builder, xx(builder), rt, operator_interface(builder, op_)),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("base", argument(builder, "base")),
                            entry("reference", argument(builder, "reference")),
                        ),
                    ),
                ),
            )
        ]
    statements.append(
        builder.implement_interface(
            builder.use(obj),
            operator_interface(builder, op_),
            entry(
                op_,
                body(
                    builder,
                    *widen,
                    *target_builder.deferred_method(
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
                    builder.let("mod", current_module(builder)),
                    builder.let("out", instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("o1"))),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("o2"))),
                    builder.let("__rl", fresh_local(builder, builder.use("mod"), rty)),
                    load(builder, builder.use("out"), builder.use("o1")),
                    load(builder, builder.use("out"), builder.use("o2")),
                    *emit(builder.use("out")),
                    store_into(builder, builder.use("out"), builder.use("__rl"), rty),
                    builder.return_(
                        ok_code_value(
                            builder,
                            java_code_value(
                                builder,
                                code_of(builder, builder.use("out")),
                                rty,
                                shorthands.src("local", index=builder.use("__rl")),
                                True,
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _unary_operator(builder, statements, shorthands, obj, op_, rty, emit):
    statements.append(
        builder.implement_interface(
            builder.use(obj),
            operator_interface(builder, op_),
            entry(
                op_,
                body(
                    builder,
                    *target_builder.deferred_method(
                        builder,
                        code_value_type(builder),
                        (
                            "o1",
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "base")),
                        ),
                    ),
                    builder.let("mod", current_module(builder)),
                    builder.let("out", instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("o1"))),
                    builder.let("__rl", fresh_local(builder, builder.use("mod"), rty)),
                    load(builder, builder.use("out"), builder.use("o1")),
                    *emit(builder.use("out")),
                    store_into(builder, builder.use("out"), builder.use("__rl"), rty),
                    builder.return_(
                        ok_code_value(
                            builder,
                            java_code_value(
                                builder,
                                code_of(builder, builder.use("out")),
                                rty,
                                shorthands.src("local", index=builder.use("__rl")),
                                True,
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _bool_of_jump(builder, shorthands, out, jump_name):
    """Instructions turning a comparison into a bool on the stack: `jump_name` (taken: true) over the operands on
    the stack."""
    return [
        builder.let("__lt", builder.call_method(builder.use("mod"), "label_fresh", builder.tuple())),
        builder.let("__le", builder.call_method(builder.use("mod"), "label_fresh", builder.tuple())),
        target_builder.push(builder, out, shorthands.jump(jump_name, builder.use("__lt"))),
        target_builder.push(builder, out, shorthands.op("iconst_0")),
        target_builder.push(builder, out, shorthands.jump("goto", builder.use("__le"))),
        target_builder.push(builder, out, shorthands.mark(builder.use("__lt"))),
        target_builder.push(builder, out, shorthands.op("iconst_1")),
        target_builder.push(builder, out, shorthands.mark(builder.use("__le"))),
    ]


def _number_literal(builder, shorthands, obj, sort):
    """A constant converted to the numeric type `obj`: its literal source, range-checked."""
    d = builder.use("d")
    if sort == SORT_INT:
        lo, hi = RANGES[obj]
        return builder.sequence(
            builder.let("d", _const_double(builder, argument(builder, "cv"))),
            builder.let("l", builder.call_method(d, "trunc", builder.module_builder.types_long())),
            builder.if_only(
                builder.not_(
                    builder.equal(builder.call_method(builder.use("l"), "to_float", builder.types_double()), d)
                ),
                return_method(
                    builder, error_code_value(builder, loc(builder), "java: an integer constant must be integral")
                ),
            ),
            builder.if_only(
                or_bool(
                    builder,
                    builder.module_builder.operator_lt(
                        builder.use("l"),
                        builder.module_builder.as_(builder.number(lo), builder.module_builder.types_long()),
                    ),
                    builder.module_builder.operator_gt(
                        builder.use("l"),
                        builder.module_builder.as_(builder.number(hi), builder.module_builder.types_long()),
                    ),
                ),
                return_method(
                    builder, error_code_value(builder, loc(builder), "java: the constant does not fit in " + obj[3:])
                ),
            ),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        outer(builder),
                        shorthands.src(
                            "cint", v=builder.call_method(builder.use("l"), "wrap", builder.module_builder.types_int())
                        ),
                    ),
                ),
            ),
        )
    if sort == SORT_LONG:
        # an integer constant's own text (exact: a double holds integers only to 2^53); any other an integral double
        return builder.sequence(
            builder.let("d", _const_double(builder, argument(builder, "cv"))),
            builder.let("l", builder.call_method(d, "trunc", builder.module_builder.types_long())),
            builder.let(
                "exact",
                builder.module_builder.as_(
                    builder.call(
                        builder.eval_builtin("str_to_long"),
                        builder.call(
                            builder.eval_builtin("const_numeric_to_str"),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("value", code_value_value(builder, argument(builder, "cv"))),
                            ),
                        ),
                    ),
                    builder.call(builder.module_builder.types_option(), builder.module_builder.types_long()),
                ),
            ),
            builder.if_only(
                target_builder.and_bool(
                    builder,
                    builder.not_(builder.field(builder.use("exact"), "is_some")),
                    builder.not_(
                        builder.equal(builder.call_method(builder.use("l"), "to_float", builder.types_double()), d)
                    ),
                ),
                return_method(
                    builder,
                    error_code_value(
                        builder, loc(builder), "java: a long constant must be an integer in the 64-bit range"
                    ),
                ),
            ),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        outer(builder),
                        shorthands.src(
                            "clong",
                            v=builder.match_of(
                                builder.use("exact"),
                                "__x",
                                None,
                                entry("some", builder.use("__x")),
                                entry("none", builder.use("l")),
                            ),
                        ),
                    ),
                ),
            ),
        )
    if sort == SORT_FLOAT:
        return builder.sequence(
            builder.let("d", _const_double(builder, argument(builder, "cv"))),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        outer(builder),
                        shorthands.src(
                            "cfloat",
                            bits=builder.call_method(
                                builder.call(
                                    builder.eval_builtin("float_to_bits"),
                                    builder.call_method(d, "to_float", builder.types_float()),
                                ),
                                "wrap",
                                shorthands.ui,
                            ),
                        ),
                    ),
                ),
            ),
        )
    return builder.sequence(
        builder.let("d", _const_double(builder, argument(builder, "cv"))),
        return_method(
            builder,
            ok_code_value(
                builder,
                java_code_value(
                    builder,
                    code_value_code(builder, argument(builder, "cv")),
                    outer(builder),
                    shorthands.src(
                        "cdouble",
                        bits=builder.call_method(
                            builder.call(builder.eval_builtin("double_to_bits"), d), "wrap", shorthands.ul
                        ),
                    ),
                ),
            ),
        ),
    )


def _const_double(builder, code_value):
    return builder.call(
        builder.eval_builtin("const_numeric_to_double"),
        builder.record(entry("xx", xx(builder)), entry("value", code_value_value(builder, code_value))),
    )


def numeric_types(builder, statements, shorthands):
    """The six numeric types with their operators, casts and conversion methods."""
    conversion_methods(builder, statements, shorthands)
    for obj, descriptor, marker, sort, jdesc, cat in NUMERIC:
        widen = WIDEN[obj]
        bins = BIN_OPS + (BIT_OPS if cat == "int" else [])
        unaries = ["neg"] + (["bit_not"] if cat == "int" else [])
        can_from = or_bool(
            builder,
            is_equal(builder, xx(builder), outer(builder), source_type(builder)),
            is_const(builder, xx(builder), source_type(builder)),
        )
        for m in widen:
            can_from = or_bool(builder, can_from, has_aspect(builder, xx(builder), source_type(builder), m))
        # the cast: itself, a constant's literal, or a narrower java value widened
        widen_arms = []
        for m, conv in widen.items():
            method_statements = [
                builder.let("mod", current_module(builder)),
                builder.let("out", instructions_new(builder)),
                append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
                builder.let("__rl", fresh_local(builder, builder.use("mod"), outer(builder))),
                load(builder, builder.use("out"), argument(builder, "cv")),
            ]
            if conv is not None:
                method_statements.append(target_builder.push(builder, builder.use("out"), shorthands.op(conv)))
            method_statements += [
                store_into(builder, builder.use("out"), builder.use("__rl"), outer(builder)),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        java_code_value(
                            builder,
                            code_of(builder, builder.use("out")),
                            outer(builder),
                            shorthands.src("local", index=builder.use("__rl")),
                            True,
                        ),
                    ),
                ),
            ]
            widen_arms.append(
                builder.if_only(
                    has_aspect(builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")), m),
                    builder.sequence(*method_statements),
                )
            )
        _java_type(
            builder,
            statements,
            shorthands,
            obj,
            builder.string(descriptor),
            marker,
            sort,
            builder.string(jdesc),
            [aspect_id(builder, "field")] + [operator_id(builder, o) for o in bins + list(COMPARE_OPERATORS) + unaries],
            body(builder, builder.return_(can_from)),
            body(
                builder,
                builder.if_only(
                    is_equal(
                        builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))
                    ),
                    return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
                ),
                *widen_arms,
                _number_literal(builder, shorthands, obj, sort),
            ),
            body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), marker))),
        )
        prefix = PREFIX[sort]
        narrow = [shorthands.op(NARROW[obj])] if obj in NARROW else []

        def arith(jop, long_shift):
            """The operation's instructions: a long shift takes an int count; a byte or short narrows its result."""

            def emit(out):
                pre = [target_builder.push(builder, out, shorthands.op("l2i"))] if long_shift else []
                return (
                    pre
                    + [target_builder.push(builder, out, shorthands.op(jop))]
                    + [target_builder.push(builder, out, n_) for n_ in narrow]
                )

            return emit

        def compare(cond, cmp):
            def emit(out):
                pre = [] if cmp is None else [target_builder.push(builder, out, shorthands.op(cmp))]
                return pre + _bool_of_jump(builder, shorthands, out, ("if_icmp" if cmp is None else "if") + cond)

            return emit

        for o in bins:
            jop = prefix + JVM_OP.get(o, o)
            _binary_operator(
                builder,
                statements,
                shorthands,
                obj,
                o,
                outer(builder),
                arith(jop, sort == SORT_LONG and o in ("shl", "shr", "ushr")),
                numeric=True,
            )
        _unary_operator(
            builder,
            statements,
            shorthands,
            obj,
            "neg",
            outer(builder),
            lambda out: [target_builder.push(builder, out, shorthands.op(prefix + "neg"))]
            + [target_builder.push(builder, out, n_) for n_ in narrow],
        )
        if cat == "int":
            if sort == SORT_LONG:
                _unary_operator(
                    builder,
                    statements,
                    shorthands,
                    obj,
                    "bit_not",
                    outer(builder),
                    lambda out: [
                        target_builder.push(
                            builder,
                            out,
                            shorthands.insn(
                                "push_long",
                                v=builder.module_builder.as_(builder.number(-1), builder.module_builder.types_long()),
                            ),
                        ),
                        target_builder.push(builder, out, shorthands.op("lxor")),
                    ],
                )
            else:
                _unary_operator(
                    builder,
                    statements,
                    shorthands,
                    obj,
                    "bit_not",
                    outer(builder),
                    lambda out: [
                        target_builder.push(builder, out, shorthands.op("iconst_m1")),
                        target_builder.push(builder, out, shorthands.op("ixor")),
                    ]
                    + [target_builder.push(builder, out, n_) for n_ in narrow],
                )
        for o, cond in COMPARE_OPERATORS.items():
            cmp = None if sort == SORT_INT else COMPARE_INSTRUCTIONS[sort][1 if o in ("lt", "le") else 0]
            _binary_operator(
                builder, statements, shorthands, obj, o, java_bool_type(builder), compare(cond, cmp), numeric=True
            )
        convs = ["wrap", "to_float"] if cat == "int" else ["to_float", "trunc"]
        target_builder.method_fields(builder, statements, obj, [(m, "vconv_" + m) for m in convs])


# conversion instructions between sorts: (from sort, to sort) -> opcode (None: nothing)
CONVERSIONS = {
    (SORT_INT, SORT_INT): None,
    (SORT_INT, SORT_LONG): "i2l",
    (SORT_INT, SORT_FLOAT): "i2f",
    (SORT_INT, SORT_DOUBLE): "i2d",
    (SORT_LONG, SORT_INT): "l2i",
    (SORT_LONG, SORT_LONG): None,
    (SORT_LONG, SORT_FLOAT): "l2f",
    (SORT_LONG, SORT_DOUBLE): "l2d",
    (SORT_FLOAT, SORT_INT): "f2i",
    (SORT_FLOAT, SORT_LONG): "f2l",
    (SORT_FLOAT, SORT_FLOAT): None,
    (SORT_FLOAT, SORT_DOUBLE): "f2d",
    (SORT_DOUBLE, SORT_INT): "d2i",
    (SORT_DOUBLE, SORT_LONG): "d2l",
    (SORT_DOUBLE, SORT_FLOAT): "d2f",
    (SORT_DOUBLE, SORT_DOUBLE): None,
}


def conversion_methods(builder, statements, shorthands):
    """`wrap(T)` (integer to integer), `to_float(T)` (to a float type), `trunc(T)` (a float to an integer) as bound
    methods; the conversion instruction follows the sorts, a narrowing to byte or short adds `i2b`/`i2s`."""
    rc = builder.use("rc")

    def converted():
        narrow_to = builder.module_builder.as_(
            builder.call_method(
                builder.lower(builder.use("vconv_table")),
                "get",
                builder.concatenate(
                    builder.string("n:"), aspect_call(builder, xx(builder), builder.use("to"), "vtype_m", "desc")
                ),
            ),
            builder.module_builder.types_int(),
        )
        return [
            builder.let("mod", current_module(builder)),
            builder.let("out", instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, rc)),
            builder.let("__rl", fresh_local(builder, builder.use("mod"), builder.use("to"))),
            load(builder, builder.use("out"), rc),
            builder.let(
                "__conv",
                builder.module_builder.as_(
                    builder.call_method(
                        builder.lower(builder.use("vconv_table")),
                        "get",
                        builder.concatenate(
                            builder.to_string(
                                aspect_call(builder, xx(builder), code_value_value_type(builder, rc), "vtype_m", "sort")
                            ),
                            builder.string(":"),
                            builder.to_string(aspect_call(builder, xx(builder), builder.use("to"), "vtype_m", "sort")),
                        ),
                    ),
                    builder.module_builder.types_int(),
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("__conv"), builder.int_of(0)),
                target_builder.push(builder, builder.use("out"), shorthands.insn("op", opcode=builder.use("__conv"))),
            ),
            builder.if_only(
                builder.module_builder.operator_ge(narrow_to, builder.int_of(0)),
                target_builder.push(builder, builder.use("out"), shorthands.insn("op", opcode=narrow_to)),
            ),
            store_into(builder, builder.use("out"), builder.use("__rl"), builder.use("to")),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_of(builder, builder.use("out")),
                        builder.use("to"),
                        shorthands.src("local", index=builder.use("__rl")),
                        True,
                    ),
                )
            ),
        ]

    def conversion(op_, from_cat, to_cat):
        obj = "vconv_" + op_
        target_builder.method_type(builder, statements, obj, "java conversion " + op_)
        statements.append(
            builder.implement_interface(
                builder.use(obj),
                aspect_interface(builder, "function"),
                entry(
                    "call",
                    body(
                        builder,
                        *target_builder.const_type_argument(
                            builder, "java conversion", argument(builder, "argument"), "to"
                        ),
                        builder.if_only(
                            builder.not_(_is_category(builder, builder.use("to"), to_cat)),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("java: " + op_ + " converts to " + to_cat + " types, not "),
                                        type_description(builder, builder.use("to")),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "rc",
                            target_builder.code_value_of(
                                builder,
                                code_value_code(builder, argument(builder, "function")),
                                code_value_value(builder, target_builder.receiver_of(builder)),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(_is_category(builder, code_value_value_type(builder, rc), from_cat)),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string("java: " + op_ + " converts " + from_cat + " values, not "),
                                        type_description(builder, code_value_value_type(builder, rc)),
                                    ),
                                ),
                            ),
                        ),
                        *converted(),
                    ),
                ),
                entry("exception_type", builder.option_type_lowered_none()),
            )
        )

    conversion("wrap", "int", "int")
    conversion("to_float", "any", "float")
    conversion("trunc", "float", "int")


def _is_category(builder, type_, cat):
    """Whether the java type `typ` is of the numeric category `cat` ("int", "float", "any")."""
    markers = [m for _, _, m, _, _, c in NUMERIC if cat == "any" or c == cat]
    out = has_aspect(builder, xx(builder), type_, markers[0])
    for m in markers[1:]:
        out = or_bool(builder, out, has_aspect(builder, xx(builder), type_, m))
    return out


def conversion_table(builder, statements):
    """`vconv_table`: a map of the conversion opcodes by "<from sort>:<to sort>" (-1: none) and of the narrowing
    opcodes by "n:<descriptor>" (-1: none)."""
    box = builder.module_builder.types_int_box()
    entries = []
    for (fields, ts), name in CONVERSIONS.items():
        entries.append(
            entry(f"{fields}:{ts}", builder.module_builder.as_(builder.int_of(-1 if name is None else OP[name]), box))
        )
    for d in ["I", "J", "F", "D", "Z"]:
        entries.append(entry("n:" + d, builder.module_builder.as_(builder.int_of(-1), box)))
    entries.append(entry("n:B", builder.module_builder.as_(builder.int_of(OP["i2b"]), box)))
    entries.append(entry("n:S", builder.module_builder.as_(builder.int_of(OP["i2s"]), box)))
    entries.append(entry("n:C", builder.module_builder.as_(builder.int_of(OP["i2c"]), box)))
    statements.append(builder.let("vconv_table", builder.map_new(builder.module_builder.types_string(), box, *entries)))


def scalar_types(builder, statements, shorthands):
    """`bool`, `string`, `void`."""
    _java_type(
        builder,
        statements,
        shorthands,
        "vt_bool",
        builder.string("bool"),
        "vbool_m",
        SORT_INT,
        builder.string("Z"),
        [operator_id(builder, o) for o in ["and", "or", "xor", "eq", "ne", "bit_not"]],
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
                    java_code_value(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        outer(builder),
                        shorthands.src(
                            "cint",
                            v=builder.if_else(
                                target_builder.interface_call(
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
                                builder.int_of(1),
                                builder.int_of(0),
                            ),
                        ),
                    ),
                )
            ),
        ),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "vbool_m"))),
    )
    _short_circuit_implementation(builder, statements, shorthands, "and", "ifeq")
    _short_circuit_implementation(builder, statements, shorthands, "or", "ifne")
    _binary_operator(
        builder,
        statements,
        shorthands,
        "vt_bool",
        "xor",
        outer(builder),
        lambda out: [target_builder.push(builder, out, shorthands.op("ixor"))],
    )
    _binary_operator(
        builder,
        statements,
        shorthands,
        "vt_bool",
        "eq",
        outer(builder),
        lambda out: _bool_of_jump(builder, shorthands, out, "if_icmpeq"),
    )
    _binary_operator(
        builder,
        statements,
        shorthands,
        "vt_bool",
        "ne",
        outer(builder),
        lambda out: _bool_of_jump(builder, shorthands, out, "if_icmpne"),
    )
    _unary_operator(
        builder,
        statements,
        shorthands,
        "vt_bool",
        "bit_not",
        outer(builder),
        lambda out: [
            target_builder.push(builder, out, shorthands.op("iconst_1")),
            target_builder.push(builder, out, shorthands.op("ixor")),
        ],
    )

    _java_type(
        builder,
        statements,
        shorthands,
        "vt_string",
        builder.string("string"),
        "vstring_m",
        SORT_REF,
        builder.string("Ljava/lang/String;"),
        [operator_id(builder, "add"), aspect_id(builder, "field")]
        + [operator_id(builder, o) for o in COMPARE_OPERATORS],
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
                    java_code_value(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        outer(builder),
                        shorthands.src(
                            "c_string",
                            v=host_call_record(
                                builder,
                                "host_constant_string",
                                entry("xx", xx(builder)),
                                entry("cv", argument(builder, "cv")),
                            ),
                        ),
                    ),
                )
            ),
        ),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "vstring_m"))),
    )
    STRING = builder.string("java/lang/String")
    _binary_operator(
        builder,
        statements,
        shorthands,
        "vt_string",
        "add",
        outer(builder),
        lambda out: [
            target_builder.push(
                builder,
                out,
                shorthands.invoke(
                    "invokevirtual",
                    STRING,
                    builder.string("concat"),
                    builder.string("(Ljava/lang/String;)Ljava/lang/String;"),
                ),
            )
        ],
    )
    _binary_operator(
        builder,
        statements,
        shorthands,
        "vt_string",
        "eq",
        java_bool_type(builder),
        lambda out: [
            target_builder.push(
                builder,
                out,
                shorthands.invoke(
                    "invokevirtual", STRING, builder.string("equals"), builder.string("(Ljava/lang/Object;)Z")
                ),
            )
        ],
    )
    _binary_operator(
        builder,
        statements,
        shorthands,
        "vt_string",
        "ne",
        java_bool_type(builder),
        lambda out: [
            target_builder.push(
                builder,
                out,
                shorthands.invoke(
                    "invokevirtual", STRING, builder.string("equals"), builder.string("(Ljava/lang/Object;)Z")
                ),
            ),
            target_builder.push(builder, out, shorthands.op("iconst_1")),
            target_builder.push(builder, out, shorthands.op("ixor")),
        ],
    )
    for o in ["lt", "le", "gt", "ge"]:
        _binary_operator(
            builder,
            statements,
            shorthands,
            "vt_string",
            o,
            java_bool_type(builder),
            lambda out, o=o: [
                target_builder.push(
                    builder,
                    out,
                    shorthands.invoke(
                        "invokevirtual", STRING, builder.string("compareTo"), builder.string("(Ljava/lang/String;)I")
                    ),
                )
            ]
            + _bool_of_jump(builder, shorthands, out, "if" + o),
        )
    statements.append(
        builder.implement_interface(
            builder.use("vt_string"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.let(
                        "v__r",
                        cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                    ),
                    builder.if_only(
                        builder.not_(target_builder.key_equals(builder, argument(builder, "key"), "length")),
                        return_method(
                            builder, error_code_value(builder, loc(builder), "java: a string's only field is length")
                        ),
                    ),
                    builder.let("v", target_builder.unwrap_code_value_method(builder, builder.use("v__r"))),
                    builder.let("mod", current_module(builder)),
                    builder.let("out", instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                    builder.let("it", target_builder.construct_with(builder, "vt_int", builder.tuple())),
                    builder.let("__rl", fresh_local(builder, builder.use("mod"), builder.use("it"))),
                    load(builder, builder.use("out"), builder.use("v")),
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.invoke("invokevirtual", STRING, builder.string("length"), builder.string("()I")),
                    ),
                    store_into(builder, builder.use("out"), builder.use("__rl"), builder.use("it")),
                    builder.return_(
                        ok_code_value(
                            builder,
                            java_code_value(
                                builder,
                                code_of(builder, builder.use("out")),
                                builder.use("it"),
                                shorthands.src("local", index=builder.use("__rl")),
                                True,
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # `unit`: the one value `()`, an int 0 (a tagged union's variant without a payload takes it)
    empty_tuple = body(
        builder,
        builder.let("__tt", target_builder.tuple_types(builder, xx(builder), source_type(builder))),
        builder.if_only(
            builder.not_(builder.field(builder.use("__tt"), "is_some")), return_method(builder, bool_false(builder))
        ),
        builder.return_(
            builder.equal(builder.field(builder.field(builder.use("__tt"), "value"), "len"), builder.int_of(0))
        ),
    )
    _java_type(
        builder,
        statements,
        shorthands,
        "vt_unit",
        builder.string("unit"),
        "vunitt_m",
        SORT_INT,
        builder.string("I"),
        [operator_id(builder, "eq"), operator_id(builder, "ne")],
        body(
            builder,
            builder.return_(
                or_bool(builder, is_equal(builder, xx(builder), outer(builder), source_type(builder)), empty_tuple)
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        outer(builder),
                        shorthands.src("cint", v=builder.int_of(0)),
                    ),
                )
            ),
        ),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "vunitt_m"))),
    )
    _binary_operator(
        builder,
        statements,
        shorthands,
        "vt_unit",
        "eq",
        java_bool_type(builder),
        lambda out: _bool_of_jump(builder, shorthands, out, "if_icmpeq"),
    )
    _binary_operator(
        builder,
        statements,
        shorthands,
        "vt_unit",
        "ne",
        java_bool_type(builder),
        lambda out: _bool_of_jump(builder, shorthands, out, "if_icmpne"),
    )
    self_type(
        builder,
        statements,
        "vt_void",
        builder.string("void"),
        builder.aspect_dispatch(lower_use(builder, "vvoid_m_id"), lower_use(builder, "vtype_m_id")),
        builder.module_builder.as_(builder.boolean(False), target_builder.bool_type(builder)),
        cast_to_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "vvoid_m"))),
    )
    statements.append(builder.implement_interface(builder.use("vt_void"), object_type(builder, "vvoid_m")))
    statements.append(
        builder.implement_interface(
            builder.use("vt_void"),
            object_type(builder, "vtype_m"),
            entry("desc", builder.string("V")),
            entry("sort", shorthands.n(SORT_VOID)),
            entry("base", outer(builder)),
        )
    )


def _short_circuit_implementation(builder, statements, shorthands, op_, skip_jump):
    """Short-circuiting `and`/`or`: the left operand decides (`skip_jump` taken: the result is the left operand's
    value), else the right operand's code runs and its value is the result."""
    statements.append(
        builder.implement_interface(
            builder.use("vt_bool"),
            operator_interface(builder, op_),
            entry(
                op_,
                body(
                    builder,
                    *target_builder.deferred_method(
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
                    builder.let("mod", current_module(builder)),
                    builder.let("out", instructions_new(builder)),
                    builder.let("__rl", fresh_local(builder, builder.use("mod"), outer(builder))),
                    builder.let("__ls", builder.call_method(builder.use("mod"), "label_fresh", builder.tuple())),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("o1"))),
                    load(builder, builder.use("out"), builder.use("o1")),
                    store_into(builder, builder.use("out"), builder.use("__rl"), outer(builder)),
                    target_builder.push(builder, builder.use("out"), shorthands.local("iload", builder.use("__rl"))),
                    target_builder.push(builder, builder.use("out"), shorthands.jump(skip_jump, builder.use("__ls"))),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("o2"))),
                    load(builder, builder.use("out"), builder.use("o2")),
                    store_into(builder, builder.use("out"), builder.use("__rl"), outer(builder)),
                    target_builder.push(builder, builder.use("out"), shorthands.mark(builder.use("__ls"))),
                    builder.return_(
                        ok_code_value(
                            builder,
                            java_code_value(
                                builder,
                                code_of(builder, builder.use("out")),
                                outer(builder),
                                shorthands.src("local", index=builder.use("__rl")),
                                True,
                            ),
                        )
                    ),
                ),
            ),
        )
    )


# --- the function type ---


def function_type(builder, statements, shorthands):
    """`fn{params, ret[, throws]}`: a function type; its values are `MethodHandle`s (`mdesc`: the method
    descriptor). A call of a value whose source is a function symbol is `invokestatic` of its holder's method, of a
    JDK static method `invokestatic` of it, of any other value `MethodHandle.invokeExact`."""
    marker = "vfn_m"
    _java_type(
        builder,
        statements,
        shorthands,
        "vt_fn",
        builder.sequence(
            builder.let("__ds", builder.list_new(builder.module_builder.types_string())),
            builder.foreach(
                inner_field(builder, "parameters"),
                "__p",
                target_builder.push(builder, builder.use("__ds"), type_description(builder, builder.use("__p"))),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string("fn("),
                    builder.join(builder.use("__ds"), ", "),
                    builder.string(") -> "),
                    type_description(builder, inner_field(builder, "ret")),
                )
            ),
        ),
        marker,
        SORT_REF,
        builder.string(HANDLE_DESCRIPTOR),
        [aspect_id(builder, "function")],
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
                    inner_field(builder, "parameters"),
                    aspect_call(builder, xx(builder), argument(builder, "other"), marker, "parameters"),
                )
            ),
        ),
        [
            ("params", inner_field(builder, "parameters")),
            ("ret", inner_field(builder, "ret")),
            ("throws", inner_field(builder, "throws")),
            ("mdesc", inner_field(builder, "mdesc")),
        ],
    )
    # the call: the callee converted to this type, its handle loaded unless it is a symbol, the arguments loaded in
    # order, then the invocation
    target_builder.function_call_implementation(
        builder,
        statements,
        "vt_fn",
        inner_field(builder, "parameters"),
        inner_field(builder, "ret"),
        [
            target_builder.part_option(
                builder,
                "__aec",
                "f",
                code_value_type(builder),
                lambda fail: [
                    builder.let(
                        "f",
                        target_builder.unwrap_or(
                            builder,
                            cast_value(
                                builder, xx(builder), loc(builder), outer(builder), argument(builder, "function")
                            ),
                            fail,
                        ),
                    ),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("f"))),
                ],
            )
        ],
        False,
        instructions_new=lambda: instructions_new(builder),
        append_code=lambda out, code: append_code(builder, out, code),
        code_of=lambda instructions: code_of(builder, instructions),
        current_module=lambda: current_module(builder),
        operand_value_type=code_value_type(builder),
        operand_value_of=lambda code_value: code_value,
        operand=lambda xx_, loc_, mod_, type_, code_value: target_builder.must_ok(
            builder, cast_value(builder, xx_, loc_, type_, code_value)
        ),
        variadic=None,
        is_void=lambda type_: has_aspect(builder, xx(builder), type_, "vvoid_m"),
        call_void=lambda: [_call_instructions(builder, shorthands, inner_field(builder, "ret"))],
        call_valued=lambda: (
            [
                builder.let("__rl", fresh_local(builder, current_module(builder), inner_field(builder, "ret"))),
                _call_instructions(builder, shorthands, inner_field(builder, "ret")),
                store_into(builder, builder.use("out"), builder.use("__rl"), inner_field(builder, "ret")),
            ],
            java_value(builder, inner_field(builder, "ret"), shorthands.src("local", index=builder.use("__rl")), True),
        ),
        exception_type=inner_field(builder, "throws"),
        callee_bind=[target_builder.part_value(builder, "f")],
    )


def _call_instructions(builder, shorthands, ret):
    """The callee `f`'s handle loaded first unless its source is a symbol or a JDK static method, the loads of the
    arguments (`args`, code values), then `call_fn` (a symbol), `invokestatic` (a static method) or
    `MethodHandle.invokeExact` with the method descriptor."""
    sy = builder.use("__sy")
    return builder.sequence(
        builder.let("__fs", builder.call_method(java_value_of(builder, builder.use("f")), "src", builder.tuple())),
        builder.let(
            "__md", method_descriptor_of(builder, xx(builder), code_value_value_type(builder, builder.use("f")))
        ),
        builder.let(
            "__direct",
            shorthands.match(
                builder.use("__fs"),
                "__sy",
                [("sym", shorthands.L.true()), ("smethod", shorthands.L.true())],
                shorthands.L.false(),
            ),
        ),
        builder.if_only(builder.not_(builder.use("__direct")), load(builder, builder.use("out"), builder.use("f"))),
        builder.foreach(builder.use("args"), "__ac", load(builder, builder.use("out"), builder.use("__ac"))),
        shorthands.match(
            builder.use("__fs"),
            "__sy",
            [
                (
                    "sym",
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.insn("call_fn", sym=builder.field(sy, "name"), desc=builder.use("__md")),
                    ),
                ),
                (
                    "smethod",
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.invoke(
                            "invokestatic",
                            builder.field(sy, "owner"),
                            builder.field(sy, "name"),
                            builder.use("__md"),
                            builder.field(sy, "itf"),
                        ),
                    ),
                ),
            ],
            target_builder.push(
                builder,
                builder.use("out"),
                shorthands.invoke(
                    "invokevirtual", builder.string(METHOD_HANDLE), builder.string("invokeExact"), builder.use("__md")
                ),
            ),
        ),
    )


def _same_types(builder, xs, ys):
    return builder.module_builder.labeled(
        "__st",
        builder.sequence(
            builder.if_only(
                builder.not_(builder.equal(builder.field(xs, "len"), builder.field(ys, "len"))),
                builder.module_builder.return_to("__st", bool_false(builder)),
            ),
            target_builder.zip_lists(
                builder,
                xs,
                ys,
                "__sa",
                "__sb",
                eval_type(builder),
                builder.if_only(
                    builder.not_(is_equal(builder, xx(builder), builder.use("__sa"), builder.use("__sb"))),
                    builder.module_builder.return_to("__st", bool_false(builder)),
                ),
            ),
            builder.module_builder.return_to("__st", builder.not_(bool_false(builder))),
        ),
    )


def _same_option_type(builder, xo, yo):
    return builder.match_of(
        xo,
        "__xa",
        None,
        entry("none", builder.not_(builder.field(yo, "is_some"))),
        entry(
            "some",
            builder.match_of(
                yo,
                "__ya",
                None,
                entry("none", bool_false(builder)),
                entry("some", is_equal(builder, xx(builder), builder.use("__xa"), builder.use("__ya"))),
            ),
        ),
    )


def empty_callable(builder, statements, obj, marker, descriptor, is_equal_, fields, call):
    """A callable type whose value is empty (a const function yields its lowering wrapper)."""
    self_type(
        builder,
        statements,
        obj,
        descriptor,
        builder.aspect_dispatch(
            lower_use(builder, marker + "_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
        ),
        target_builder.no_cast_from(builder),
        target_builder.cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        is_equal_,
    )
    statements.append(
        builder.implement_interface(builder.use(obj), object_type(builder, marker), *[entry(k, v) for k, v in fields])
    )
    statements.append(
        builder.implement_interface(
            builder.use(obj),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", target_builder.bind_empty(builder, "vebinding")),
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use(obj),
            aspect_interface(builder, "function"),
            entry("call", call),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _ref_value(builder, label, code_value):
    """Statements binding `v` to the code value `cv`, a java value of a reference type (the error otherwise)."""
    return [
        builder.let("v", code_value),
        builder.if_only(
            builder.not_(
                target_builder.and_bool(
                    builder,
                    has_aspect(builder, xx(builder), code_value_value_type(builder, builder.use("v")), "vtype_m"),
                    builder.equal(
                        sort_of(builder, xx(builder), code_value_value_type(builder, builder.use("v"))),
                        builder.int_of(SORT_REF),
                    ),
                )
            ),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string(label + " takes a java reference value, not "),
                        type_description(builder, code_value_value_type(builder, builder.use("v"))),
                    ),
                ),
            ),
        ),
    ]


def _array_at_type(builder, statements, shorthands):
    """`a.at(i)` on a java array: the bound method, its call the element (a place over the array's and the index's
    locals)."""
    target_builder.method_type(
        builder,
        statements,
        "vt_array_at",
        "java array at",
        fields=(entry("element", eval_type(builder)), entry("desc", builtin_string_type(builder))),
    )
    statements.append(
        builder.implement_interface(
            builder.use("vt_array_at"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let(
                        "v",
                        target_builder.code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "function")),
                            code_value_value(builder, target_builder.receiver_of(builder)),
                        ),
                    ),
                    builder.let(
                        "i",
                        target_builder.unwrap_code_value_method(
                            builder,
                            cast_value(
                                builder,
                                xx(builder),
                                loc(builder),
                                java_int_type(builder),
                                argument(builder, "argument"),
                            ),
                        ),
                    ),
                    builder.let("mod", current_module(builder)),
                    builder.let("out", instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("i"))),
                    *ensure_local(
                        builder,
                        shorthands,
                        builder.use("out"),
                        builder.use("mod"),
                        builder.use("v"),
                        code_value_value_type(builder, builder.use("v")),
                        "__al",
                    ),
                    *ensure_local(
                        builder,
                        shorthands,
                        builder.use("out"),
                        builder.use("mod"),
                        builder.use("i"),
                        java_int_type(builder),
                        "__il",
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            java_code_value(
                                builder,
                                code_of(builder, builder.use("out")),
                                inner_field(builder, "element"),
                                shorthands.src(
                                    "element",
                                    arr=builder.use("__al"),
                                    index=builder.use("__il"),
                                    desc=inner_field(builder, "desc"),
                                ),
                                False,
                                True,
                            ),
                        )
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def builtin_string_type(builder):
    return builder.module_builder.types_string()


def array_type(builder, statements, shorthands):
    """`array{elem}`: a JVM array of `elem` (`desc` the element's descriptor): `a.length`, `a.at(i)` (a place); a
    tuple whose elements convert to `elem` converts to an array literal. `array_new{elem}(len)` makes one; `is{ty}(v)`
    tests a reference's class, `cast{ty}(v)` casts it."""
    element = inner_field(builder, "element")
    _array_at_type(builder, statements, shorthands)
    _java_type(
        builder,
        statements,
        shorthands,
        "vt_array",
        builder.concatenate(builder.string("java.array("), type_description(builder, element), builder.string(")")),
        "varray_m",
        SORT_REF,
        builder.concatenate(builder.string("["), inner_field(builder, "desc")),
        [aspect_id(builder, "field")],
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let("tk", target_builder.tuple_types(builder, xx(builder), source_type(builder))),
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
            builder.let("mod", current_module(builder)),
            builder.let("tp", target_builder.composite_parts(builder, argument(builder, "cv"), "record")),
            builder.let(
                "tk",
                target_builder.tuple_types(
                    builder, xx(builder), code_value_value_type(builder, argument(builder, "cv"))
                ),
            ),
            count_let(builder, "tn"),
            target_builder.count_loop(builder, "tn", builder.field(builder.use("tk"), "value")),
            builder.let("out", instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("evs", builder.list_new(code_value_type(builder))),
            # every element is converted before any failure leaves: the errors of all of them together
            *target_builder.parts_each(
                builder,
                target_builder.fail_return(builder),
                "acf",
                lambda part: shorthands.L.for_range(
                    "__ae",
                    "__ai",
                    builder.field(builder.use("tn"), "v"),
                    part.block(
                        builder.let(
                            "ev",
                            target_builder.unwrap_or(
                                builder,
                                cast_value(
                                    builder,
                                    xx(builder),
                                    loc(builder),
                                    element,
                                    target_builder.unwrap_or(
                                        builder,
                                        builder.call_method(
                                            builder.use("tp"),
                                            "get",
                                            target_builder.index_key(builder, builder.use("__ai")),
                                        ),
                                        part.fail,
                                    ),
                                ),
                                part.fail,
                            ),
                        ),
                        append_code(builder, builder.use("out"), code_value_code(builder, builder.use("ev"))),
                        target_builder.push(builder, builder.use("evs"), builder.use("ev")),
                    ),
                ),
            ),
            builder.let("__rl", fresh_local(builder, builder.use("mod"), outer(builder))),
            target_builder.push(
                builder, builder.use("out"), shorthands.insn("push_int", v=builder.field(builder.use("tn"), "v"))
            ),
            target_builder.push(
                builder, builder.use("out"), host_call(builder, "h_array_new", inner_field(builder, "desc"))
            ),
            target_builder.push(builder, builder.use("out"), shorthands.local("astore", builder.use("__rl"))),
            count_let(builder, "ei"),
            builder.foreach(
                builder.use("evs"),
                "ev",
                builder.sequence(
                    target_builder.push(builder, builder.use("out"), shorthands.local("aload", builder.use("__rl"))),
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.insn("push_int", v=builder.field(builder.use("ei"), "v")),
                    ),
                    load(builder, builder.use("out"), builder.use("ev")),
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.insn("op", opcode=host_call(builder, "h_astore_op", inner_field(builder, "desc"))),
                    ),
                    builder.increment(builder.field(builder.use("ei"), "v")),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_of(builder, builder.use("out")),
                        outer(builder),
                        shorthands.src("local", index=builder.use("__rl")),
                        True,
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                target_builder.and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "varray_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        element,
                        aspect_call(builder, xx(builder), argument(builder, "other"), "varray_m", "element"),
                    ),
                )
            ),
        ),
        [("elem", element)],
    )
    statements.append(
        builder.implement_interface(
            builder.use("vt_array"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.let(
                        "v",
                        target_builder.unwrap_code_value_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                        ),
                    ),
                    builder.if_only(
                        target_builder.key_equals(builder, argument(builder, "key"), "at"),
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                target_builder.code_value_of(
                                    builder,
                                    code_value_code(builder, builder.use("v")),
                                    builder.call(
                                        builder.eval_builtin("value_empty"),
                                        target_builder.construct(
                                            builder,
                                            "vt_array_at",
                                            entry("element", element),
                                            entry("desc", inner_field(builder, "desc")),
                                            entry(
                                                "recv",
                                                target_builder.code_value_of(
                                                    builder,
                                                    target_builder.code_none(builder, loc(builder)),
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
                        builder.not_(target_builder.key_equals(builder, argument(builder, "key"), "length")),
                        return_method(
                            builder,
                            error_code_value(builder, loc(builder), "java: an array's fields are at and length"),
                        ),
                    ),
                    builder.let("mod", current_module(builder)),
                    builder.let("out", instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                    builder.let("it", java_int_type(builder)),
                    builder.let("__rl", fresh_local(builder, builder.use("mod"), builder.use("it"))),
                    load(builder, builder.use("out"), builder.use("v")),
                    target_builder.push(builder, builder.use("out"), shorthands.op("arraylength")),
                    store_into(builder, builder.use("out"), builder.use("__rl"), builder.use("it")),
                    builder.return_(
                        ok_code_value(
                            builder,
                            java_code_value(
                                builder,
                                code_of(builder, builder.use("out")),
                                builder.use("it"),
                                shorthands.src("local", index=builder.use("__rl")),
                                True,
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    empty_callable(
        builder,
        statements,
        "vt_array_new",
        "varraynew_m",
        builder.concatenate(builder.string("java.array_new("), type_description(builder, element), builder.string(")")),
        body(
            builder,
            builder.return_(
                target_builder.and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "varraynew_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        element,
                        aspect_call(builder, xx(builder), argument(builder, "other"), "varraynew_m", "element"),
                    ),
                )
            ),
        ),
        [("elem", element)],
        body(
            builder,
            builder.let(
                "n",
                target_builder.unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), java_int_type(builder), argument(builder, "argument")
                    ),
                ),
            ),
            builder.let("mod", current_module(builder)),
            builder.let("at", java_array_type(builder, element, inner_field(builder, "desc"))),
            builder.let("out", instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("n"))),
            builder.let("__rl", fresh_local(builder, builder.use("mod"), builder.use("at"))),
            load(builder, builder.use("out"), builder.use("n")),
            target_builder.push(
                builder, builder.use("out"), host_call(builder, "h_array_new", inner_field(builder, "desc"))
            ),
            target_builder.push(builder, builder.use("out"), shorthands.local("astore", builder.use("__rl"))),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_of(builder, builder.use("out")),
                        builder.use("at"),
                        shorthands.src("local", index=builder.use("__rl")),
                        True,
                    ),
                )
            ),
        ),
    )
    for obj, marker, label, op_, rty in [
        ("vt_is", "vis_m", "java.is", "instanceof", java_bool_type(builder)),
        ("vt_cast", "vcast_m", "java.cast", "checkcast", inner_field(builder, "ty")),
    ]:
        empty_callable(
            builder,
            statements,
            obj,
            marker,
            builder.concatenate(
                builder.string(label + "("), type_description(builder, inner_field(builder, "ty")), builder.string(")")
            ),
            body(
                builder,
                builder.return_(
                    target_builder.and_bool(
                        builder,
                        has_aspect(builder, xx(builder), argument(builder, "other"), marker),
                        is_equal(
                            builder,
                            xx(builder),
                            inner_field(builder, "ty"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "ty"),
                        ),
                    )
                ),
            ),
            [("ty", inner_field(builder, "ty"))],
            body(
                builder,
                *_ref_value(builder, label, argument(builder, "argument")),
                builder.let("mod", current_module(builder)),
                builder.if_only(
                    has_aspect(builder, xx(builder), inner_field(builder, "ty"), "vobj_m"),
                    use_unit_option(
                        builder,
                        builder.use("mod"),
                        builder.call_method(
                            reinterpret(builder, inner_field(builder, "ty"), "vt_obj"), "unit", builder.tuple()
                        ),
                    ),
                ),
                builder.let("rt", rty),
                builder.let("out", instructions_new(builder)),
                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                builder.let("__rl", fresh_local(builder, builder.use("mod"), builder.use("rt"))),
                load(builder, builder.use("out"), builder.use("v")),
                target_builder.push(
                    builder,
                    builder.use("out"),
                    shorthands.type_op(op_, class_of(builder, xx(builder), inner_field(builder, "ty"))),
                ),
                store_into(builder, builder.use("out"), builder.use("__rl"), builder.use("rt")),
                builder.return_(
                    ok_code_value(
                        builder,
                        java_code_value(
                            builder,
                            code_of(builder, builder.use("out")),
                            builder.use("rt"),
                            shorthands.src("local", index=builder.use("__rl")),
                            True,
                        ),
                    )
                ),
            ),
        )


def define_types(builder, statements, shorthands):
    """All the value types, in the `x` stage."""
    conversion_table(builder, statements)
    numeric_types(builder, statements, shorthands)
    scalar_types(builder, statements, shorthands)
    function_type(builder, statements, shorthands)
    array_type(builder, statements, shorthands)
