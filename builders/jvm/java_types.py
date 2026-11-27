"""java.atz, part two: the value types. Every java type answers `aspect_java_type` (its descriptor, its sort, itself as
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
absent result). `function{parameters, return_type[, throws]}` is a function type: its values are `MethodHandle`s; a call
of a value whose source is a function symbol or a JDK static method is `invokestatic`, of any other
`MethodHandle.invokeExact`. `array{elem}` is a JVM array (`a.length`, `a.at(i)` a place, a tuple literal converts),
`array_new{elem}(len)` makes one; `is{ty}(v)` is `instanceof`, `cast{ty}(v)` `checkcast`."""

import functools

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
from .assembler_tables import OP
from .java_core import (
    call_arguments_converted,
    opcodes_operation,
    opcodes_operation_of,
    push_opcode,
    HANDLE_DESCRIPTOR,
    METHOD_HANDLE,
    SORT_DOUBLE,
    SORT_FLOAT,
    SORT_INT,
    SORT_LONG,
    SORT_REFERENCE,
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
    ("type_int", "int", "aspect_int", SORT_INT, "I", "int"),
    ("type_long", "long", "aspect_long", SORT_LONG, "J", "int"),
    ("type_float", "float", "aspect_float", SORT_FLOAT, "F", "float"),
    ("type_double", "double", "aspect_double", SORT_DOUBLE, "D", "float"),
    ("type_byte", "byte", "aspect_byte", SORT_INT, "B", "int"),
    ("type_short", "short", "aspect_short", SORT_INT, "S", "int"),
    ("type_char", "char", "aspect_char", SORT_INT, "C", "int"),
]
# the types each numeric type converts from losslessly (markers), and the conversion instruction
WIDEN = {
    "type_short": {"aspect_byte": None},
    "type_int": {"aspect_byte": None, "aspect_short": None, "aspect_char": None},
    "type_long": {"aspect_byte": "i2l", "aspect_short": "i2l", "aspect_char": "i2l", "aspect_int": "i2l"},
    "type_float": {"aspect_byte": "i2f", "aspect_short": "i2f", "aspect_char": "i2f"},
    "type_double": {
        "aspect_byte": "i2d",
        "aspect_short": "i2d",
        "aspect_char": "i2d",
        "aspect_int": "i2d",
        "aspect_float": "f2d",
    },
    "type_byte": {},
    "type_char": {},
}
# integer ranges
RANGES = {
    "type_int": (-(2**31), 2**31 - 1),
    "type_byte": (-128, 127),
    "type_short": (-32768, 32767),
    "type_char": (0, 65535),
}
NARROW = {"type_byte": "i2b", "type_short": "i2s", "type_char": "i2c"}
PREFIX = {SORT_INT: "i", SORT_LONG: "l", SORT_FLOAT: "f", SORT_DOUBLE: "d"}
BINARY_OPERATORS = ["add", "sub", "mul", "div", "mod"]
BIT_OPERATORS = ["and", "or", "xor", "shl", "shr", "ushr"]
JVM_OPCODE_NAMES = {"mod": "rem"}
COMPARE_OPERATORS = {"eq": "eq", "ne": "ne", "lt": "lt", "le": "le", "gt": "gt", "ge": "ge"}
# the comparison instruction of a sort: `lt`/`le` on floats take the NaN-is-greater form
COMPARE_INSTRUCTIONS = {SORT_LONG: ("lcmp", "lcmp"), SORT_FLOAT: ("fcmpl", "fcmpg"), SORT_DOUBLE: ("dcmpl", "dcmpg")}
# the java types whose values sit in their slot by value (a mutable reference to such a place cannot be kept)
SLOT_TYPES = frozenset([object_name for object_name, *_ in NUMERIC] + ["type_bool", "type_string", "type_unit"])
# the identity markers: a stand-in answers every aspect of the type it names except these
IDENTITY_MARKERS = [
    "aspect_unit",
    "aspect_int",
    "aspect_long",
    "aspect_float",
    "aspect_double",
    "aspect_byte",
    "aspect_short",
    "aspect_char",
    "aspect_bool",
    "aspect_string",
    "aspect_void",
    "aspect_function",
    "aspect_array",
    "java_function_dependency_interface",
    "aspect_static",
    "aspect_record",
    "aspect_tagged",
    "aspect_object",
    "aspect_implementation",
]


def java_bool_type(builder):
    return target_builder.construct_with(builder, "type_bool", builder.tuple())


def java_int_type(builder):
    return target_builder.construct_with(builder, "type_int", builder.tuple())


def java_string_type(builder):
    return target_builder.construct_with(builder, "type_string", builder.tuple())


def java_array_type(builder, element, descriptor):
    """The `array{elem}` type (`descriptor`: the element's descriptor)."""
    return target_builder.construct_with(
        builder, "type_array", builder.record(entry("element", element), entry("descriptor", descriptor))
    )


def _java_type(
    builder,
    statements,
    shorthands,
    object_name,
    descriptor,
    marker,
    sort,
    descriptor_character,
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
        object_name,
        descriptor,
        "aspect_java_type",
        [
            entry("descriptor", descriptor_character),
            entry("sort", shorthands.int_of(sort)),
            entry("base", outer(builder)),
        ],
        marker,
        aspect_ids,
        can_cast_from,
        cast_from,
        is_equal_,
        marker_fields,
        exporter,
        cast_to,
        "java_binding",
        [
            lambda builder, statements, object_name: _bind_implementation(builder, statements, shorthands, object_name),
            lambda builder, statements, object_name: _set_implementation(builder, statements, shorthands, object_name),
            # the reference aspect (the value model): a place is a `java_value` that can be stored to; a kept reference
            # is the same value no longer marked a place; a mutable reference to a `SLOT_TYPES` place cannot be kept
            lambda builder, statements, object_name: target_builder.reference_implementation_kept(
                builder,
                statements,
                object_name,
                object_name in SLOT_TYPES,
                "java",
                "local or field",
                lambda code_value: java_value_of(builder, code_value),
                lambda value_object: java_value(
                    builder,
                    outer(builder),
                    builder.call_method(value_object, "src", builder.tuple()),
                    builder.call_method(value_object, "temp", builder.tuple()),
                    False,
                ),
            ),
        ],
    )


def _bind_implementation(builder, statements, shorthands, object_name):
    """`let` of an `obj` value (the module function `java_bind`)."""
    target_builder.module_function_implementation(
        builder,
        statements,
        object_name,
        builder.module_builder.eval_aspect_bind(),
        "bind",
        _java_bind(builder, shorthands),
        ["cv"],
    )


def _java_bind(builder, shorthands):
    """The module function: `let` of an `outer` value `cv`: a temp (a fresh local of its own) is the binding; anything
    else is stored into one."""

    def implementation():
        bind_result_type = builder.module_builder.types_bind_result()
        return body(
            builder,
            builder.let("outer", argument(builder, "outer")),
            builder.let(
                "code_value",
                target_builder.unwrap_method(
                    builder,
                    cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "cv")),
                    bind_result_type,
                ),
            ),
            builder.let("out", instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("code_value"))),
            builder.let("value_object", java_value_of(builder, builder.use("code_value"))),
            builder.let(
                "local_index",
                builder.if_else(
                    builder.call_method(builder.use("value_object"), "temp", builder.tuple()),
                    host_call(
                        builder,
                        "host_local_index",
                        builder.call_method(builder.use("value_object"), "src", builder.tuple()),
                    ),
                    fresh_local(builder, current_module_in(builder, bind_result_type), outer(builder)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.call_method(builder.use("value_object"), "temp", builder.tuple())),
                builder.sequence(
                    load(builder, builder.use("out"), builder.use("code_value")),
                    store_into(builder, builder.use("out"), builder.use("local_index"), outer(builder)),
                ),
            ),
            builder.return_(
                builder.eresult_ok(
                    bind_result_type,
                    builder.call(
                        builder.module_builder.eval_bind_result(),
                        builder.record(
                            entry("code", code_of(builder, builder.use("out"))),
                            entry(
                                "binding",
                                target_builder.construct(
                                    builder,
                                    "java_binding",
                                    entry("index", builder.use("local_index")),
                                    entry("type", outer(builder)),
                                ),
                            ),
                        ),
                    ),
                )
            ),
        )

    return target_builder.module_function(
        builder,
        "java_bind",
        [
            ("xx", functools.partial(target_builder.xx_type, builder)),
            ("loc", functools.partial(target_builder.loc_type, builder)),
            ("outer", functools.partial(eval_type, builder)),
            ("cv", functools.partial(code_value_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_bind_result()),
        implementation,
    )


def _set_implementation(builder, statements, shorthands, object_name):
    """Assignment to an `object_name` place (the module function `java_set`)."""
    target_builder.module_function_implementation(
        builder,
        statements,
        object_name,
        builder.module_builder.eval_aspect_set(),
        "set",
        _java_set(builder, shorthands),
        ["target", "value"],
    )


def _java_set(builder, shorthands):
    """The module function: assignment of `value` to the `outer` place `target` (a local, a static field, an instance
    field)."""

    def implementation():
        return body(
            builder,
            builder.let("outer", argument(builder, "outer")),
            *target_builder.set_operands(
                builder, functools.partial(java_value_of, builder), "java: this value is not a variable or field"
            ),
            builder.let("out", instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("place"))),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("value"))),
            builder.foreach(
                host_call_record(
                    builder,
                    "host_store_to",
                    entry("xx", xx(builder)),
                    entry("place", java_value_of(builder, builder.use("place"))),
                    entry("value", java_value_of(builder, builder.use("value"))),
                ),
                "__set_instruction",
                target_builder.push(builder, builder.use("out"), builder.use("__set_instruction")),
            ),
            builder.return_(
                ok_code_value(
                    builder, target_builder.code_value_no_value(builder, code_of(builder, builder.use("out")))
                )
            ),
        )

    return target_builder.module_function(
        builder,
        "java_set",
        [
            ("xx", functools.partial(target_builder.xx_type, builder)),
            ("loc", functools.partial(target_builder.loc_type, builder)),
            ("outer", functools.partial(eval_type, builder)),
            ("target", functools.partial(code_value_type, builder)),
            ("value", functools.partial(code_value_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        implementation,
    )


def stand_in_dispatch(builder, own_marker, held):
    """The aspects of a type standing in for the type `held` (a dependency, a static): `tm.stand_in_dispatch` over
    VT_IDENT."""
    return target_builder.stand_in_dispatch(builder, own_marker, held, IDENTITY_MARKERS, "java_identity_marker")


# --- operations ---


def _binary_operator(builder, statements, shorthands, object_name, operator_name, result_type, emit, jump=None):
    """`op_` on `obj` values: both operands converted to this type, their loads then `emit(out)` (statements appending
    the operation) and, with a `jump` (an opcode name), the bool that jump takes, the result stored into a fresh
    local of type `rty` (the module function `java_binary`)."""
    statements.append(
        builder.implement_interface(
            builder.use(object_name),
            operator_interface(builder, operator_name),
            entry(
                operator_name,
                body(
                    builder,
                    builder.let("operation", instructions_new(builder)),
                    *emit(builder.use("operation")),
                    builder.return_(
                        _binary_call(
                            builder, _java_binary(builder, shorthands), builder.use("operation"), result_type, jump
                        )
                    ),
                ),
            ),
        )
    )


def _numeric_operator(builder, statements, shorthands, object_name, operator_name, result_type, opcodes, jump=None):
    """`op_` on a java numeric type's values: as `_binary_operator`, the operation the operand-less instructions
    `opcodes`; an operand of a wider java numeric type (one this type widens into losslessly) makes it the wider
    type's operation (the module function `java_numeric_<operator_name>`)."""
    statements.append(
        builder.implement_interface(
            builder.use(object_name),
            operator_interface(builder, operator_name),
            entry(
                operator_name,
                body(
                    builder,
                    builder.return_(
                        _binary_call(
                            builder,
                            _java_numeric(builder, shorthands, operator_name),
                            opcodes_operation(builder, shorthands, opcodes),
                            result_type,
                            jump,
                        )
                    ),
                ),
            ),
        )
    )


def _binary_call(builder, function, operation, result_type, jump):
    """The call of `java_binary` or `java_numeric_<operator>` (`function`) from an operator method."""
    return target_builder.module_function_call(
        builder,
        function,
        entry("arg", builder.use("arg")),
        entry("outer", outer(builder)),
        entry("operation", operation),
        entry("result_type", result_type),
        entry("jump", _jump_option(builder, jump)),
    )


# The argument fields of `java_binary` and `java_numeric_<operator>` (`_binary_fields`).
_BINARY_FIELD_NAMES = ("arg", "outer", "operation", "result_type", "jump")


def _binary_fields(builder):
    """The argument fields of `java_binary` and `java_numeric_<operator>`."""
    return [
        (
            "arg",
            lambda: builder.module_builder.constant(
                "type_java_operator_argument", lambda: _operator_argument_type(builder)
            ),
        ),
        ("outer", functools.partial(eval_type, builder)),
        ("operation", functools.partial(_instructions_type, builder)),
        ("result_type", functools.partial(eval_type, builder)),
        ("jump", functools.partial(_jump_type, builder)),
    ]


def _java_numeric(builder, shorthands, operator_name):
    """The module function: the operation `operator_name` on `outer` (a java numeric type) as `java_binary`, or, when
    the operand `reference` is of a wider java numeric type (`java_widens`), as that type's operation."""

    def numeric():
        # the operator method's own argument record, passed whole as the field `arg`
        method_argument = argument(builder, "arg")
        widened = builder.use("__widened")
        return body(
            builder,
            builder.let(
                "__widened",
                builder.call(_java_widens(builder), builder.use("arg")),
            ),
            builder.if_only(
                builder.field(widened, "is_some"),
                return_method(
                    builder,
                    target_builder.interface_call(
                        builder,
                        operator_interface(builder, operator_name),
                        operator_name,
                        aspect_of_type(
                            builder,
                            builder.field(method_argument, "xx"),
                            builder.field(widened, "value"),
                            operator_interface(builder, operator_name),
                        ),
                        method_argument,
                    ),
                ),
            ),
            builder.return_(builder.call(_java_binary(builder, shorthands), builder.use("arg"))),
        )

    return target_builder.module_function(
        builder,
        "java_numeric_" + operator_name,
        _binary_fields(builder),
        lambda: builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        numeric,
        argument_type="type_java_binary_argument",
    )


def _instructions_type(builder):
    return builder.list_type(builder.use("java_instruction_type"))


def _java_widens(builder):
    """The module function: the type of the operand `reference` of the operator method argument `arg` of an operation
    on `outer` (a java numeric type) when it is a wider java numeric type, one `outer` widens into losslessly (the
    operation is then that type's); none otherwise."""

    def widens():
        method_argument = argument(builder, "arg")
        method_xx = builder.field(method_argument, "xx")
        method_loc = builder.field(method_argument, "loc")
        reference_type = builder.use("__reference_type")
        return body(
            builder,
            builder.let("outer", argument(builder, "outer")),
            builder.let(
                "__reference_type", code_value_value_type(builder, builder.field(method_argument, "reference"))
            ),
            builder.if_only(
                target_builder.and_bool(
                    builder,
                    target_builder.and_bool(
                        builder,
                        builder.not_(is_equal(builder, method_xx, outer(builder), reference_type)),
                        builder.not_(is_const(builder, method_xx, reference_type)),
                    ),
                    target_builder.and_bool(
                        builder,
                        builder.not_(
                            target_builder.type_can_cast_from(
                                builder, method_xx, method_loc, outer(builder), reference_type
                            )
                        ),
                        target_builder.and_bool(
                            builder,
                            has_aspect(builder, method_xx, reference_type, "aspect_java_type"),
                            target_builder.type_can_cast_from(
                                builder, method_xx, method_loc, reference_type, outer(builder)
                            ),
                        ),
                    ),
                ),
                return_method(builder, builder.option_some(eval_type(builder), reference_type)),
            ),
            builder.return_(builder.option_none(eval_type(builder))),
        )

    return target_builder.module_function(
        builder,
        "java_widens",
        _binary_fields(builder),
        lambda: builder.call(builder.module_builder.types_option(), eval_type(builder)),
        widens,
        argument_type="type_java_binary_argument",
    )


def _jump_option(builder, jump):
    """The `jump` argument of `java_operation`: the opcode of the jump named `jump` (taken: true), none without."""
    int_type = target_builder.int_type(builder)
    if jump is None:
        return builder.option_none(int_type)
    return builder.option_some(int_type, builder.int_of(OP[jump]))


def _java_binary(builder, shorthands):
    """The module function: a binary operation on `outer` (its instructions `operation`, then the bool of `jump`) over
    the operands `base` and `reference`, both converted to `outer` (the conversions' errors gathered), as
    `java_operation` over them."""

    def binary():
        return body(
            builder,
            # The operator method's own argument, as the body reads it.
            builder.let("outer", argument(builder, "outer")),
            builder.let("operation", argument(builder, "operation")),
            builder.let("result_type", argument(builder, "result_type")),
            builder.let("jump", argument(builder, "jump")),
            builder.let("arg", argument(builder, "arg")),
            *target_builder.deferred_method(
                builder,
                code_value_type(builder),
                (
                    "first_operand",
                    cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "base")),
                ),
                (
                    "second_operand",
                    cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "reference")),
                ),
            ),
            builder.return_(
                java_operation(
                    builder,
                    shorthands,
                    [builder.use("first_operand"), builder.use("second_operand")],
                    builder.use("operation"),
                    builder.use("result_type"),
                    builder.use("jump"),
                )
            ),
        )

    return target_builder.module_function(
        builder,
        "java_binary",
        _binary_fields(builder),
        lambda: builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        binary,
        argument_type="type_java_binary_argument",
    )


def _jump_type(builder):
    return builder.call(builder.module_builder.types_option(), target_builder.int_type(builder))


def java_operation(builder, shorthands, operands, operation, result_type, jump=None):
    """The code value of the operation `operation` (instructions, then the bool of the jump opcode `jump`, an option;
    none: `jump` absent) over the code values `operands` (a list of them) stored into a fresh local of `result_type`
    (the module function `java_operation`, at the current module), an eresult."""
    return target_builder.module_function_call(
        builder,
        _java_operation(builder, shorthands),
        entry("xx", xx(builder)),
        entry("loc", loc(builder)),
        entry("operands", builder.list_new(code_value_type(builder), *operands)),
        entry("operation", operation),
        entry("result_type", result_type),
        entry("jump", _jump_option(builder, None) if jump is None else jump),
    )


def _java_operation(builder, shorthands):
    """The module function: the operands' code, a fresh local of `result_type`, the operands' loads, `operation`, the
    bool of `jump` (when some), the store into the local, as the code value of that local."""

    def operation():
        result_type = argument(builder, "result_type")
        return body(
            builder,
            builder.let("module", current_module(builder)),
            builder.let("out", instructions_new(builder)),
            builder.foreach(
                argument(builder, "operands"),
                "__operand",
                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("__operand"))),
            ),
            builder.let("__result_local", fresh_local(builder, builder.use("module"), result_type)),
            builder.foreach(
                argument(builder, "operands"), "__operand", load(builder, builder.use("out"), builder.use("__operand"))
            ),
            builder.foreach(
                argument(builder, "operation"),
                "__operation_instruction",
                target_builder.push(builder, builder.use("out"), builder.use("__operation_instruction")),
            ),
            builder.if_only(
                builder.field(argument(builder, "jump"), "is_some"),
                target_builder.module_function_call(
                    builder,
                    _java_bool_of_jump(builder, shorthands),
                    entry("out", builder.use("out")),
                    entry("module", builder.use("module")),
                    entry("opcode", builder.field(argument(builder, "jump"), "value")),
                ),
            ),
            store_into(builder, builder.use("out"), builder.use("__result_local"), result_type),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_of(builder, builder.use("out")),
                        result_type,
                        shorthands.operand("local", index=builder.use("__result_local")),
                        True,
                    ),
                )
            ),
        )

    return target_builder.module_function(
        builder,
        "java_operation",
        [
            ("xx", functools.partial(target_builder.xx_type, builder)),
            ("loc", functools.partial(target_builder.loc_type, builder)),
            ("operands", lambda: builder.list_type(code_value_type(builder))),
            ("operation", functools.partial(_instructions_type, builder)),
            ("result_type", functools.partial(eval_type, builder)),
            ("jump", functools.partial(_jump_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        operation,
    )


def _operator_argument_type(builder):
    """The argument record of a binary operator method: `{xx, loc, base, reference}`."""
    return builder.record(
        entry("xx", target_builder.xx_type(builder)),
        entry("loc", target_builder.loc_type(builder)),
        entry("base", code_value_type(builder)),
        entry("reference", code_value_type(builder)),
    )


def _unary_operator(builder, statements, shorthands, object_name, operator_name, result_type, emit):
    """`op_` on `obj` values: the operand converted to this type, its load then `emit(out)` (statements appending the
    operation), the result stored into a fresh local of type `rty` (the module function `java_unary`)."""
    statements.append(
        builder.implement_interface(
            builder.use(object_name),
            operator_interface(builder, operator_name),
            entry(
                operator_name,
                body(
                    builder,
                    builder.let("operation", instructions_new(builder)),
                    *emit(builder.use("operation")),
                    builder.return_(
                        target_builder.module_function_call(
                            builder,
                            _java_unary(builder, shorthands),
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("outer", outer(builder)),
                            entry("base", argument(builder, "base")),
                            entry("operation", builder.use("operation")),
                            entry("result_type", result_type),
                        )
                    ),
                ),
            ),
        )
    )


def _java_unary(builder, shorthands):
    """The module function: a unary operation on `outer` (its instructions `operation`) over the operand `base`
    converted to `outer`, as `java_operation` over it."""

    def unary():
        return body(
            builder,
            builder.let("outer", argument(builder, "outer")),
            builder.let("operation", argument(builder, "operation")),
            builder.let("result_type", argument(builder, "result_type")),
            *target_builder.deferred_method(
                builder,
                code_value_type(builder),
                (
                    "first_operand",
                    cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "base")),
                ),
            ),
            builder.return_(
                java_operation(
                    builder,
                    shorthands,
                    [builder.use("first_operand")],
                    builder.use("operation"),
                    builder.use("result_type"),
                )
            ),
        )

    return target_builder.module_function(
        builder,
        "java_unary",
        [
            ("xx", functools.partial(target_builder.xx_type, builder)),
            ("loc", functools.partial(target_builder.loc_type, builder)),
            ("outer", functools.partial(eval_type, builder)),
            ("base", functools.partial(code_value_type, builder)),
            ("operation", functools.partial(_instructions_type, builder)),
            ("result_type", functools.partial(eval_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        unary,
    )


def _java_bool_of_jump(builder, shorthands):
    """The module function: onto `out`, the jump `opcode` (taken: true) over the operands on the stack, then the bool
    it took on the stack, at fresh labels of `module`."""

    def bool_of_jump():
        out = argument(builder, "out")
        module_ = argument(builder, "module")
        return body(
            builder,
            builder.let("__label_true", builder.call_method(module_, "label_fresh", builder.tuple())),
            builder.let("__label_end", builder.call_method(module_, "label_fresh", builder.tuple())),
            target_builder.push(
                builder,
                out,
                shorthands.symbolic_instruction(
                    "jump", opcode=argument(builder, "opcode"), label=builder.use("__label_true")
                ),
            ),
            push_opcode(builder, shorthands, out, "iconst_0"),
            target_builder.push(builder, out, shorthands.jump("goto", builder.use("__label_end"))),
            target_builder.push(builder, out, shorthands.mark(builder.use("__label_true"))),
            push_opcode(builder, shorthands, out, "iconst_1"),
            target_builder.push(builder, out, shorthands.mark(builder.use("__label_end"))),
        )

    return target_builder.module_function(
        builder,
        "java_bool_of_jump",
        [
            ("out", functools.partial(_instructions_type, builder)),
            ("module", functools.partial(target_builder.object_type, builder, "java_module")),
            ("opcode", functools.partial(target_builder.int_type, builder)),
        ],
        lambda: None,
        bool_of_jump,
    )


def _numeric_widen(builder, shorthands, conversion):
    """The method argument `cv` (of a java numeric type narrower than `outer`) converted to `outer` by the opcode
    `conversion` (None: none needed) (the module function `java_numeric_widen`), an eresult."""
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "java_numeric_widen",
            [
                ("xx", functools.partial(target_builder.xx_type, builder)),
                ("loc", functools.partial(target_builder.loc_type, builder)),
                ("outer", functools.partial(eval_type, builder)),
                ("cv", functools.partial(code_value_type, builder)),
                ("opcodes", lambda: builder.list_type(target_builder.int_type(builder))),
            ],
            lambda: builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
            lambda: body(
                builder,
                builder.return_(
                    java_operation(
                        builder,
                        shorthands,
                        [argument(builder, "cv")],
                        opcodes_operation_of(builder, shorthands, argument(builder, "opcodes")),
                        argument(builder, "outer"),
                    )
                ),
            ),
        ),
        entry("xx", xx(builder)),
        entry("loc", loc(builder)),
        entry("outer", outer(builder)),
        entry("cv", argument(builder, "cv")),
        entry(
            "opcodes",
            builder.list_new(
                target_builder.int_type(builder), *([] if conversion is None else [builder.int_of(OP[conversion])])
            ),
        ),
    )


def _int_literal_body(builder, shorthands):
    """The integer constant `cv` as the java integer type `outer` named `name`, range-checked by `low`..`high`."""
    double_value = builder.use("double_value")
    return body(
        builder,
        builder.let("outer", argument(builder, "outer")),
        builder.let("double_value", _constant_double(builder, argument(builder, "cv"))),
        builder.let("truncated", builder.call_method(double_value, "trunc", builder.module_builder.types_long())),
        builder.if_only(
            builder.not_(
                builder.equal(
                    builder.call_method(builder.use("truncated"), "to_float", builder.types_double()), double_value
                )
            ),
            return_method(
                builder, error_code_value(builder, loc(builder), "java: an integer constant must be integral")
            ),
        ),
        builder.if_only(
            or_bool(
                builder,
                builder.module_builder.operator_lt(
                    builder.use("truncated"),
                    argument(builder, "low"),
                ),
                builder.module_builder.operator_gt(
                    builder.use("truncated"),
                    argument(builder, "high"),
                ),
            ),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("java: the constant does not fit in "), argument(builder, "name")
                    ),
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
                    shorthands.operand(
                        "constant_int",
                        value=builder.call_method(builder.use("truncated"), "wrap", builder.module_builder.types_int()),
                    ),
                ),
            ),
        ),
    )


def _number_literal(builder, shorthands, object_name, sort):
    """A constant converted to the numeric type `obj`: its literal source, range-checked."""
    double_value = builder.use("double_value")
    if sort == SORT_INT:
        low, high = RANGES[object_name]
        return return_method(
            builder,
            target_builder.module_function_call(
                builder,
                target_builder.module_function(
                    builder,
                    "java_int_literal",
                    [
                        ("xx", functools.partial(target_builder.xx_type, builder)),
                        ("loc", functools.partial(target_builder.loc_type, builder)),
                        ("outer", functools.partial(eval_type, builder)),
                        ("cv", functools.partial(code_value_type, builder)),
                        ("low", builder.module_builder.types_long),
                        ("high", builder.module_builder.types_long),
                        ("name", builder.module_builder.types_string),
                    ],
                    lambda: builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
                    functools.partial(_int_literal_body, builder, shorthands),
                ),
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("outer", outer(builder)),
                entry("cv", argument(builder, "cv")),
                entry("low", builder.module_builder.as_(builder.number(low), builder.module_builder.types_long())),
                entry("high", builder.module_builder.as_(builder.number(high), builder.module_builder.types_long())),
                entry("name", builder.string(object_name[3:])),
            ),
        )
    if sort == SORT_LONG:
        # an integer constant's own text (exact: a double holds integers only to 2^53); any other an integral double
        return builder.sequence(
            builder.let("double_value", _constant_double(builder, argument(builder, "cv"))),
            builder.let("truncated", builder.call_method(double_value, "trunc", builder.module_builder.types_long())),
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
                        builder.equal(
                            builder.call_method(builder.use("truncated"), "to_float", builder.types_double()),
                            double_value,
                        )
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
                        shorthands.operand(
                            "constant_long",
                            value=builder.match_of(
                                builder.use("exact"),
                                "__exact",
                                None,
                                entry("some", builder.use("__exact")),
                                entry("none", builder.use("truncated")),
                            ),
                        ),
                    ),
                ),
            ),
        )
    if sort == SORT_FLOAT:
        return builder.sequence(
            builder.let("double_value", _constant_double(builder, argument(builder, "cv"))),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        outer(builder),
                        shorthands.operand(
                            "constant_float",
                            bits=builder.call_method(
                                builder.call(
                                    builder.eval_builtin("float_to_bits"),
                                    builder.call_method(double_value, "to_float", builder.types_float()),
                                ),
                                "wrap",
                                shorthands.uint,
                            ),
                        ),
                    ),
                ),
            ),
        )
    return builder.sequence(
        builder.let("double_value", _constant_double(builder, argument(builder, "cv"))),
        return_method(
            builder,
            ok_code_value(
                builder,
                java_code_value(
                    builder,
                    code_value_code(builder, argument(builder, "cv")),
                    outer(builder),
                    shorthands.operand(
                        "constant_double",
                        bits=builder.call_method(
                            builder.call(builder.eval_builtin("double_to_bits"), double_value), "wrap", shorthands.ulong
                        ),
                    ),
                ),
            ),
        ),
    )


def _constant_double(builder, code_value):
    return builder.call(
        builder.eval_builtin("const_numeric_to_double"),
        builder.record(entry("xx", xx(builder)), entry("value", code_value_value(builder, code_value))),
    )


def numeric_types(builder, statements, shorthands):
    """The six numeric types with their operators, casts and conversion methods."""
    conversion_methods(builder, statements, shorthands)
    for object_name, descriptor, marker, sort, descriptor_character, category in NUMERIC:
        widen = WIDEN[object_name]
        binary_operators = BINARY_OPERATORS + (BIT_OPERATORS if category == "int" else [])
        unary_operators = ["neg"] + (["bit_not"] if category == "int" else [])
        can_cast = or_bool(
            builder,
            is_equal(builder, xx(builder), outer(builder), source_type(builder)),
            is_const(builder, xx(builder), source_type(builder)),
        )
        for wider_marker in widen:
            can_cast = or_bool(builder, can_cast, has_aspect(builder, xx(builder), source_type(builder), wider_marker))
        _java_type(
            builder,
            statements,
            shorthands,
            object_name,
            builder.string(descriptor),
            marker,
            sort,
            builder.string(descriptor_character),
            [aspect_id(builder, "field")]
            + [
                operator_id(builder, operator_name)
                for operator_name in binary_operators + list(COMPARE_OPERATORS) + unary_operators
            ],
            body(builder, builder.return_(can_cast)),
            body(
                builder,
                # the cast: itself, a narrower java value widened, or a constant's literal
                builder.let("__cv_type", code_value_value_type(builder, argument(builder, "cv"))),
                builder.if_only(
                    is_equal(builder, xx(builder), outer(builder), builder.use("__cv_type")),
                    return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
                ),
                *[
                    builder.if_only(
                        functools.reduce(
                            lambda left, right: or_bool(builder, left, right),
                            [
                                has_aspect(builder, xx(builder), builder.use("__cv_type"), wider_marker)
                                for wider_marker, wider_conversion in widen.items()
                                if wider_conversion == conversion
                            ],
                        ),
                        return_method(builder, _numeric_widen(builder, shorthands, conversion)),
                    )
                    for conversion in dict.fromkeys(widen.values())
                ],
                _number_literal(builder, shorthands, object_name, sort),
            ),
            body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), marker))),
        )
        prefix = PREFIX[sort]
        narrow = [NARROW[object_name]] if object_name in NARROW else []

        for operator_name in binary_operators:
            # a long shift takes an int count; a byte or short narrows its result
            long_shift = sort == SORT_LONG and operator_name in ("shl", "shr", "ushr")
            _numeric_operator(
                builder,
                statements,
                shorthands,
                object_name,
                operator_name,
                outer(builder),
                (["l2i"] if long_shift else [])
                + [prefix + JVM_OPCODE_NAMES.get(operator_name, operator_name)]
                + narrow,
            )
        _unary_operator(
            builder,
            statements,
            shorthands,
            object_name,
            "neg",
            outer(builder),
            lambda out: [push_opcode(builder, shorthands, out, prefix + "neg")]
            + [push_opcode(builder, shorthands, out, narrowing) for narrowing in narrow],
        )
        if category == "int":
            if sort == SORT_LONG:
                _unary_operator(
                    builder,
                    statements,
                    shorthands,
                    object_name,
                    "bit_not",
                    outer(builder),
                    lambda out: [
                        target_builder.push(
                            builder,
                            out,
                            shorthands.symbolic_instruction(
                                "push_long",
                                value=builder.module_builder.as_(
                                    builder.number(-1), builder.module_builder.types_long()
                                ),
                            ),
                        ),
                        push_opcode(builder, shorthands, out, "lxor"),
                    ],
                )
            else:
                _unary_operator(
                    builder,
                    statements,
                    shorthands,
                    object_name,
                    "bit_not",
                    outer(builder),
                    lambda out: [
                        push_opcode(builder, shorthands, out, "iconst_m1"),
                        push_opcode(builder, shorthands, out, "ixor"),
                    ]
                    + [push_opcode(builder, shorthands, out, narrowing) for narrowing in narrow],
                )
        for operator_name, condition in COMPARE_OPERATORS.items():
            compare_instruction = (
                None if sort == SORT_INT else COMPARE_INSTRUCTIONS[sort][1 if operator_name in ("lt", "le") else 0]
            )
            _numeric_operator(
                builder,
                statements,
                shorthands,
                object_name,
                operator_name,
                java_bool_type(builder),
                [] if compare_instruction is None else [compare_instruction],
                jump=("if_icmp" if compare_instruction is None else "if") + condition,
            )
        conversions = ["wrap", "to_float"] if category == "int" else ["to_float", "trunc"]
        target_builder.method_fields(
            builder,
            statements,
            object_name,
            [(method_name, "conversion_" + method_name) for method_name in conversions],
        )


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
    result_code_value = builder.use("result_code_value")

    def converted():
        narrow_to = builder.module_builder.as_(
            builder.call_method(
                builder.lower(builder.use("conversion_table")),
                "get",
                builder.concatenate(
                    builder.string("n:"),
                    aspect_call(builder, xx(builder), builder.use("to"), "aspect_java_type", "descriptor"),
                ),
            ),
            builder.module_builder.types_int(),
        )
        return body(
            builder,
            builder.let("to", argument(builder, "to")),
            builder.let("result_code_value", argument(builder, "value")),
            builder.let("operation", instructions_new(builder)),
            builder.let(
                "__converted",
                builder.module_builder.as_(
                    builder.call_method(
                        builder.lower(builder.use("conversion_table")),
                        "get",
                        builder.concatenate(
                            builder.to_string(
                                aspect_call(
                                    builder,
                                    xx(builder),
                                    code_value_value_type(builder, result_code_value),
                                    "aspect_java_type",
                                    "sort",
                                )
                            ),
                            builder.string(":"),
                            builder.to_string(
                                aspect_call(builder, xx(builder), builder.use("to"), "aspect_java_type", "sort")
                            ),
                        ),
                    ),
                    builder.module_builder.types_int(),
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("__converted"), builder.int_of(0)),
                target_builder.push(
                    builder,
                    builder.use("operation"),
                    shorthands.symbolic_instruction("no_operand", opcode=builder.use("__converted")),
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_ge(narrow_to, builder.int_of(0)),
                target_builder.push(
                    builder, builder.use("operation"), shorthands.symbolic_instruction("no_operand", opcode=narrow_to)
                ),
            ),
            builder.return_(
                java_operation(builder, shorthands, [result_code_value], builder.use("operation"), builder.use("to"))
            ),
        )

    def conversion(operator_name, from_category, to_category):
        object_name = "conversion_" + operator_name
        target_builder.method_type(builder, statements, object_name, "java conversion " + operator_name)
        statements.append(
            builder.implement_interface(
                builder.use(object_name),
                aspect_interface(builder, "function"),
                entry(
                    "call",
                    body(
                        builder,
                        *target_builder.const_type_argument(
                            builder, "java conversion", argument(builder, "argument"), "to"
                        ),
                        builder.if_only(
                            builder.not_(_is_category(builder, builder.use("to"), to_category)),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string(
                                            "java: " + operator_name + " converts to " + to_category + " types, not "
                                        ),
                                        type_description(builder, builder.use("to")),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "result_code_value",
                            target_builder.code_value_of(
                                builder,
                                code_value_code(builder, argument(builder, "function")),
                                code_value_value(builder, target_builder.receiver_of(builder)),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(
                                _is_category(builder, code_value_value_type(builder, result_code_value), from_category)
                            ),
                            return_method(
                                builder,
                                error_code_value(
                                    builder,
                                    loc(builder),
                                    builder.concatenate(
                                        builder.string(
                                            "java: " + operator_name + " converts " + from_category + " values, not "
                                        ),
                                        type_description(builder, code_value_value_type(builder, result_code_value)),
                                    ),
                                ),
                            ),
                        ),
                        builder.return_(
                            target_builder.module_function_call(
                                builder,
                                target_builder.module_function(
                                    builder,
                                    "java_conversion",
                                    [
                                        ("xx", functools.partial(target_builder.xx_type, builder)),
                                        ("loc", functools.partial(target_builder.loc_type, builder)),
                                        ("value", functools.partial(code_value_type, builder)),
                                        ("to", functools.partial(eval_type, builder)),
                                    ],
                                    lambda: builder.call(
                                        builder.module_builder.types_eresult(), code_value_type(builder)
                                    ),
                                    converted,
                                ),
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("value", result_code_value),
                                entry("to", builder.use("to")),
                            )
                        ),
                    ),
                ),
                entry("exception_type", builder.option_type_lowered_none()),
            )
        )

    conversion("wrap", "int", "int")
    conversion("to_float", "any", "float")
    conversion("trunc", "float", "int")


def _is_category(builder, type_, category):
    """Whether the java type `type_` is of the numeric category `category` ("int", "float", "any")."""
    markers = [
        marker for _, _, marker, _, _, marker_category in NUMERIC if category == "any" or marker_category == category
    ]
    out = has_aspect(builder, xx(builder), type_, markers[0])
    for marker in markers[1:]:
        out = or_bool(builder, out, has_aspect(builder, xx(builder), type_, marker))
    return out


def conversion_table(builder, statements):
    """`conversion_table`: a map of the conversion opcodes by "<from sort>:<to sort>" (-1: none) and of the narrowing
    opcodes by "n:<descriptor>" (-1: none)."""
    box = builder.module_builder.types_int_box()
    entries = []
    for (from_sort, to_sort), name in CONVERSIONS.items():
        entries.append(
            entry(
                f"{from_sort}:{to_sort}",
                builder.module_builder.as_(builder.int_of(-1 if name is None else OP[name]), box),
            )
        )
    for descriptor in ["I", "J", "F", "D", "Z"]:
        entries.append(entry("n:" + descriptor, builder.module_builder.as_(builder.int_of(-1), box)))
    entries.append(entry("n:B", builder.module_builder.as_(builder.int_of(OP["i2b"]), box)))
    entries.append(entry("n:S", builder.module_builder.as_(builder.int_of(OP["i2s"]), box)))
    entries.append(entry("n:C", builder.module_builder.as_(builder.int_of(OP["i2c"]), box)))
    statements.append(
        builder.let("conversion_table", builder.map_new(builder.module_builder.types_string(), box, *entries))
    )


def scalar_types(builder, statements, shorthands):
    """`bool`, `string`, `void`."""
    _java_type(
        builder,
        statements,
        shorthands,
        "type_bool",
        builder.string("bool"),
        "aspect_bool",
        SORT_INT,
        builder.string("Z"),
        [operator_id(builder, operator_name) for operator_name in ["and", "or", "xor", "eq", "ne", "bit_not"]],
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
            builder.let("source_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("source_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        outer(builder),
                        shorthands.operand(
                            "constant_int",
                            value=builder.if_else(
                                target_builder.interface_call(
                                    builder,
                                    builder.eval_builtin("aspect_bool_const"),
                                    "get",
                                    aspect_of_type(
                                        builder,
                                        xx(builder),
                                        builder.use("source_type"),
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
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_bool"))),
    )
    _short_circuit_implementation(builder, statements, shorthands, "and", "ifeq")
    _short_circuit_implementation(builder, statements, shorthands, "or", "ifne")
    _binary_operator(
        builder,
        statements,
        shorthands,
        "type_bool",
        "xor",
        outer(builder),
        lambda out: [push_opcode(builder, shorthands, out, "ixor")],
    )
    _binary_operator(
        builder,
        statements,
        shorthands,
        "type_bool",
        "eq",
        outer(builder),
        lambda out: [],
        jump="if_icmpeq",
    )
    _binary_operator(
        builder,
        statements,
        shorthands,
        "type_bool",
        "ne",
        outer(builder),
        lambda out: [],
        jump="if_icmpne",
    )
    _unary_operator(
        builder,
        statements,
        shorthands,
        "type_bool",
        "bit_not",
        outer(builder),
        lambda out: [
            push_opcode(builder, shorthands, out, "iconst_1"),
            push_opcode(builder, shorthands, out, "ixor"),
        ],
    )

    _java_type(
        builder,
        statements,
        shorthands,
        "type_string",
        builder.string("string"),
        "aspect_string",
        SORT_REFERENCE,
        builder.string("Ljava/lang/String;"),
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
            builder.let("source_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), builder.use("source_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        outer(builder),
                        shorthands.operand(
                            "constant_string",
                            value=host_call_record(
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
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_string"))),
    )
    STRING = builder.string("java/lang/String")
    _binary_operator(
        builder,
        statements,
        shorthands,
        "type_string",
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
        "type_string",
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
        "type_string",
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
            push_opcode(builder, shorthands, out, "iconst_1"),
            push_opcode(builder, shorthands, out, "ixor"),
        ],
    )
    for operator_name in ["lt", "le", "gt", "ge"]:
        _binary_operator(
            builder,
            statements,
            shorthands,
            "type_string",
            operator_name,
            java_bool_type(builder),
            lambda out, operator_name=operator_name: [
                target_builder.push(
                    builder,
                    out,
                    shorthands.invoke(
                        "invokevirtual", STRING, builder.string("compareTo"), builder.string("(Ljava/lang/String;)I")
                    ),
                )
            ],
            jump="if" + operator_name,
        )
    statements.append(
        builder.implement_interface(
            builder.use("type_string"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.let(
                        "code_value__result",
                        cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value")),
                    ),
                    builder.if_only(
                        builder.not_(target_builder.key_equals(builder, argument(builder, "key"), "length")),
                        return_method(
                            builder, error_code_value(builder, loc(builder), "java: a string's only field is length")
                        ),
                    ),
                    builder.let(
                        "code_value",
                        target_builder.unwrap_code_value_method(builder, builder.use("code_value__result")),
                    ),
                    builder.let("operation", instructions_new(builder)),
                    target_builder.push(
                        builder,
                        builder.use("operation"),
                        shorthands.invoke("invokevirtual", STRING, builder.string("length"), builder.string("()I")),
                    ),
                    builder.return_(
                        java_operation(
                            builder,
                            shorthands,
                            [builder.use("code_value")],
                            builder.use("operation"),
                            target_builder.construct_with(builder, "type_int", builder.tuple()),
                        )
                    ),
                ),
            ),
        )
    )
    # `unit`: the one value `()`, an int 0 (a tagged union's variant without a payload takes it)
    empty_tuple = body(
        builder,
        builder.let("__tuple_element_types", target_builder.tuple_types(builder, xx(builder), source_type(builder))),
        builder.if_only(
            builder.not_(builder.field(builder.use("__tuple_element_types"), "is_some")),
            return_method(builder, bool_false(builder)),
        ),
        builder.return_(
            builder.equal(
                builder.field(builder.field(builder.use("__tuple_element_types"), "value"), "len"), builder.int_of(0)
            )
        ),
    )
    _java_type(
        builder,
        statements,
        shorthands,
        "type_unit",
        builder.string("unit"),
        "aspect_unit",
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
                        shorthands.operand("constant_int", value=builder.int_of(0)),
                    ),
                )
            ),
        ),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_unit"))),
    )
    _binary_operator(
        builder,
        statements,
        shorthands,
        "type_unit",
        "eq",
        java_bool_type(builder),
        lambda out: [],
        jump="if_icmpeq",
    )
    _binary_operator(
        builder,
        statements,
        shorthands,
        "type_unit",
        "ne",
        java_bool_type(builder),
        lambda out: [],
        jump="if_icmpne",
    )
    self_type(
        builder,
        statements,
        "type_void",
        builder.string("void"),
        builder.aspect_dispatch(lower_use(builder, "aspect_void_id"), lower_use(builder, "aspect_java_type_id")),
        builder.module_builder.as_(builder.boolean(False), target_builder.bool_type(builder)),
        cast_to_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_void"))),
    )
    statements.append(builder.implement_interface(builder.use("type_void"), object_type(builder, "aspect_void")))
    statements.append(
        builder.implement_interface(
            builder.use("type_void"),
            object_type(builder, "aspect_java_type"),
            entry("descriptor", builder.string("V")),
            entry("sort", shorthands.int_of(SORT_VOID)),
            entry("base", outer(builder)),
        )
    )


def _short_circuit_implementation(builder, statements, shorthands, operator_name, skip_jump):
    """Short-circuiting `and`/`or`: the left operand decides (`skip_jump` taken: the result is the left operand's
    value), else the right operand's code runs and its value is the result (the module function
    `java_short_circuit`)."""
    statements.append(
        builder.implement_interface(
            builder.use("type_bool"),
            operator_interface(builder, operator_name),
            entry(
                operator_name,
                body(
                    builder,
                    builder.return_(
                        target_builder.module_function_call(
                            builder,
                            _java_short_circuit(builder, shorthands),
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("outer", outer(builder)),
                            entry("base", argument(builder, "base")),
                            entry("reference", argument(builder, "reference")),
                            entry("skip", builder.int_of(OP[skip_jump])),
                        )
                    ),
                ),
            ),
        )
    )


def _java_short_circuit(builder, shorthands):
    """The module function: `base` decides (the jump `skip` taken: the result is `base`'s value), else `reference`'s
    code runs and its value is the result; both converted to `outer`."""

    def short_circuit():
        return body(
            builder,
            builder.let("outer", argument(builder, "outer")),
            *target_builder.deferred_method(
                builder,
                code_value_type(builder),
                (
                    "first_operand",
                    cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "base")),
                ),
                (
                    "second_operand",
                    cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "reference")),
                ),
            ),
            builder.let("module", current_module(builder)),
            builder.let("out", instructions_new(builder)),
            builder.let("__result_local", fresh_local(builder, builder.use("module"), outer(builder))),
            builder.let("__label_short", builder.call_method(builder.use("module"), "label_fresh", builder.tuple())),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("first_operand"))),
            load(builder, builder.use("out"), builder.use("first_operand")),
            store_into(builder, builder.use("out"), builder.use("__result_local"), outer(builder)),
            target_builder.push(builder, builder.use("out"), shorthands.local("iload", builder.use("__result_local"))),
            target_builder.push(
                builder,
                builder.use("out"),
                shorthands.symbolic_instruction(
                    "jump", opcode=argument(builder, "skip"), label=builder.use("__label_short")
                ),
            ),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("second_operand"))),
            load(builder, builder.use("out"), builder.use("second_operand")),
            store_into(builder, builder.use("out"), builder.use("__result_local"), outer(builder)),
            target_builder.push(builder, builder.use("out"), shorthands.mark(builder.use("__label_short"))),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_of(builder, builder.use("out")),
                        outer(builder),
                        shorthands.operand("local", index=builder.use("__result_local")),
                        True,
                    ),
                )
            ),
        )

    return target_builder.module_function(
        builder,
        "java_short_circuit",
        [
            ("xx", functools.partial(target_builder.xx_type, builder)),
            ("loc", functools.partial(target_builder.loc_type, builder)),
            ("outer", functools.partial(eval_type, builder)),
            ("base", functools.partial(code_value_type, builder)),
            ("reference", functools.partial(code_value_type, builder)),
            ("skip", functools.partial(target_builder.int_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        short_circuit,
    )


def function_type(builder, statements, shorthands):
    """`function{parameters, return_type[, throws]}`: a function type; its values are `MethodHandle`s
    (`method_descriptor`: the method descriptor). A call of a value whose source is a function symbol is `invokestatic`
    of its holder's method, of a JDK static method `invokestatic` of it, of any other value
    `MethodHandle.invokeExact`."""
    marker = "aspect_function"
    _java_type(
        builder,
        statements,
        shorthands,
        "type_function",
        builder.sequence(
            builder.let("__descriptions", builder.list_new(builder.module_builder.types_string())),
            builder.foreach(
                inner_field(builder, "parameters"),
                "__parameter",
                target_builder.push(
                    builder, builder.use("__descriptions"), type_description(builder, builder.use("__parameter"))
                ),
            ),
            builder.return_(
                builder.concatenate(
                    builder.string("function("),
                    builder.join(builder.use("__descriptions"), ", "),
                    builder.string(") -> "),
                    type_description(builder, inner_field(builder, "return_type")),
                )
            ),
        ),
        marker,
        SORT_REFERENCE,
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
                        inner_field(builder, "return_type"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), marker, "return_type"),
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
            ("parameters", inner_field(builder, "parameters")),
            ("return_type", inner_field(builder, "return_type")),
            ("throws", inner_field(builder, "throws")),
            ("method_descriptor", inner_field(builder, "method_descriptor")),
        ],
    )
    # the call: the callee converted to this type, its handle loaded unless it is a symbol, the arguments loaded in
    # order, then the invocation
    target_builder.function_call_implementation(
        builder,
        statements,
        "type_function",
        inner_field(builder, "parameters"),
        inner_field(builder, "return_type"),
        [
            target_builder.part_option(
                builder,
                "__argument_errors",
                "callee",
                code_value_type(builder),
                lambda fail: [
                    builder.let(
                        "callee",
                        target_builder.unwrap_or(
                            builder,
                            cast_value(
                                builder, xx(builder), loc(builder), outer(builder), argument(builder, "function")
                            ),
                            fail,
                        ),
                    ),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("callee"))),
                ],
            )
        ],
        False,
        instructions_new=lambda: instructions_new(builder),
        code_of=lambda instructions: code_of(builder, instructions),
        current_module=lambda: current_module(builder),
        call_arguments_converted=lambda: call_arguments_converted(builder),
        operand_value_type=code_value_type(builder),
        variadic=None,
        is_void=lambda type_: has_aspect(builder, xx(builder), type_, "aspect_void"),
        call_void=lambda: [_call_instructions(builder, shorthands)],
        call_valued=lambda: (
            [
                builder.let(
                    "__result_local",
                    fresh_local(builder, builder.use("call_module"), inner_field(builder, "return_type")),
                ),
                _call_instructions(builder, shorthands),
                store_into(
                    builder, builder.use("out"), builder.use("__result_local"), inner_field(builder, "return_type")
                ),
            ],
            java_value(
                builder,
                inner_field(builder, "return_type"),
                shorthands.operand("local", index=builder.use("__result_local")),
                True,
            ),
        ),
        exception_type=inner_field(builder, "throws"),
        callee_bind=[target_builder.part_value(builder, "callee")],
    )


def _call_instructions(builder, shorthands):
    """The callee `callee`'s handle loaded first unless its source is a symbol or a JDK static method, the loads of the
    arguments (`args`, code values), then `call_function` (a symbol), `invokestatic` (a static method) or
    `MethodHandle.invokeExact` with the method descriptor (the module function `java_call_instructions`)."""
    return target_builder.module_function_call(
        builder,
        target_builder.module_function(
            builder,
            "java_call_instructions",
            [
                ("xx", functools.partial(target_builder.xx_type, builder)),
                ("out", functools.partial(_instructions_type, builder)),
                ("callee", functools.partial(code_value_type, builder)),
                ("args", lambda: builder.list_type(code_value_type(builder))),
            ],
            lambda: None,
            functools.partial(_call_instructions_body, builder, shorthands),
        ),
        entry("xx", xx(builder)),
        entry("out", builder.use("out")),
        entry("callee", builder.use("callee")),
        entry("args", builder.use("args")),
    )


def _call_instructions_body(builder, shorthands):
    callee_variant = builder.use("__callee_variant")
    return body(
        builder,
        builder.let("out", argument(builder, "out")),
        builder.let("callee", argument(builder, "callee")),
        builder.let("args", argument(builder, "args")),
        builder.let(
            "__function_operand",
            builder.call_method(java_value_of(builder, builder.use("callee")), "src", builder.tuple()),
        ),
        builder.let(
            "__method_descriptor",
            method_descriptor_of(builder, xx(builder), code_value_value_type(builder, builder.use("callee"))),
        ),
        builder.let(
            "__direct",
            shorthands.match(
                builder.use("__function_operand"),
                "__callee_variant",
                [("symbol", shorthands.library.true()), ("static_method", shorthands.library.true())],
                shorthands.library.false(),
            ),
        ),
        builder.if_only(
            builder.not_(builder.use("__direct")), load(builder, builder.use("out"), builder.use("callee"))
        ),
        builder.foreach(
            builder.use("args"), "__argument", load(builder, builder.use("out"), builder.use("__argument"))
        ),
        shorthands.match(
            builder.use("__function_operand"),
            "__callee_variant",
            [
                (
                    "symbol",
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.symbolic_instruction(
                            "call_function",
                            symbol=builder.field(callee_variant, "name"),
                            descriptor=builder.use("__method_descriptor"),
                        ),
                    ),
                ),
                (
                    "static_method",
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.invoke(
                            "invokestatic",
                            builder.field(callee_variant, "owner"),
                            builder.field(callee_variant, "name"),
                            builder.use("__method_descriptor"),
                            builder.field(callee_variant, "interface"),
                        ),
                    ),
                ),
            ],
            target_builder.push(
                builder,
                builder.use("out"),
                shorthands.invoke(
                    "invokevirtual",
                    builder.string(METHOD_HANDLE),
                    builder.string("invokeExact"),
                    builder.use("__method_descriptor"),
                ),
            ),
        ),
    )


def _same_types(builder, left_types, right_types):
    return builder.module_builder.labeled(
        "__same_types",
        builder.sequence(
            builder.if_only(
                builder.not_(builder.equal(builder.field(left_types, "len"), builder.field(right_types, "len"))),
                builder.module_builder.return_to("__same_types", bool_false(builder)),
            ),
            target_builder.zip_lists(
                builder,
                left_types,
                right_types,
                "__source_a",
                "__source_b",
                eval_type(builder),
                builder.if_only(
                    builder.not_(is_equal(builder, xx(builder), builder.use("__source_a"), builder.use("__source_b"))),
                    builder.module_builder.return_to("__same_types", bool_false(builder)),
                ),
            ),
            builder.module_builder.return_to("__same_types", builder.not_(bool_false(builder))),
        ),
    )


def _same_option_type(builder, left_option, right_option):
    return builder.match_of(
        left_option,
        "__left",
        None,
        entry("none", builder.not_(builder.field(right_option, "is_some"))),
        entry(
            "some",
            builder.match_of(
                right_option,
                "__right",
                None,
                entry("none", bool_false(builder)),
                entry("some", is_equal(builder, xx(builder), builder.use("__left"), builder.use("__right"))),
            ),
        ),
    )


def empty_callable(builder, statements, object_name, marker, descriptor, is_equal_, fields, call):
    """A callable type whose value is empty (a const function yields its lowering wrapper)."""
    self_type(
        builder,
        statements,
        object_name,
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
        builder.implement_interface(
            builder.use(object_name), object_type(builder, marker), *[entry(key, value) for key, value in fields]
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", target_builder.bind_empty(builder, "java_empty_binding")),
        )
    )
    statements.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "function"),
            entry("call", call),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _reference_value(builder, label, code_value):
    """Statements binding `code_value` to the given code value, a java value of a reference type (the error
    otherwise)."""
    return [
        builder.let("code_value", code_value),
        builder.if_only(
            builder.not_(
                target_builder.and_bool(
                    builder,
                    has_aspect(
                        builder,
                        xx(builder),
                        code_value_value_type(builder, builder.use("code_value")),
                        "aspect_java_type",
                    ),
                    builder.equal(
                        sort_of(builder, xx(builder), code_value_value_type(builder, builder.use("code_value"))),
                        builder.int_of(SORT_REFERENCE),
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
                        type_description(builder, code_value_value_type(builder, builder.use("code_value"))),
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
        "type_array_at",
        "java array at",
        fields=(entry("element", eval_type(builder)), entry("descriptor", builtin_string_type(builder))),
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_array_at"),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let(
                        "code_value",
                        target_builder.code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "function")),
                            code_value_value(builder, target_builder.receiver_of(builder)),
                        ),
                    ),
                    builder.let(
                        "index",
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
                    builder.let("module", current_module(builder)),
                    builder.let("out", instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("code_value"))),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("index"))),
                    *ensure_local(
                        builder,
                        shorthands,
                        builder.use("out"),
                        builder.use("module"),
                        builder.use("code_value"),
                        code_value_value_type(builder, builder.use("code_value")),
                        "__array_local",
                    ),
                    *ensure_local(
                        builder,
                        shorthands,
                        builder.use("out"),
                        builder.use("module"),
                        builder.use("index"),
                        java_int_type(builder),
                        "__index_local",
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            java_code_value(
                                builder,
                                code_of(builder, builder.use("out")),
                                inner_field(builder, "element"),
                                shorthands.operand(
                                    "element",
                                    array_local=builder.use("__array_local"),
                                    index=builder.use("__index_local"),
                                    descriptor=inner_field(builder, "descriptor"),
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
    """`array{elem}`: a JVM array of `elem` (`descriptor` the element's descriptor): `a.length`, `a.at(i)` (a place); a
    tuple whose elements convert to `elem` converts to an array literal. `array_new{elem}(len)` makes one; `is{ty}(v)`
    tests a reference's class, `cast{ty}(v)` casts it."""
    element = inner_field(builder, "element")
    _array_at_type(builder, statements, shorthands)
    _java_type(
        builder,
        statements,
        shorthands,
        "type_array",
        builder.concatenate(builder.string("java.array("), type_description(builder, element), builder.string(")")),
        "aspect_array",
        SORT_REFERENCE,
        builder.concatenate(builder.string("["), inner_field(builder, "descriptor")),
        [aspect_id(builder, "field")],
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), source_type(builder)),
                return_method(builder, builder.not_(bool_false(builder))),
            ),
            builder.let("tuple_types", target_builder.tuple_types(builder, xx(builder), source_type(builder))),
            builder.if_only(
                builder.not_(builder.field(builder.use("tuple_types"), "is_some")),
                return_method(builder, bool_false(builder)),
            ),
            builder.foreach(
                builder.field(builder.use("tuple_types"), "value"),
                "element_type",
                builder.if_only(
                    builder.not_(
                        type_can_cast_from(builder, xx(builder), loc(builder), element, builder.use("element_type"))
                    ),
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
            builder.let("module", current_module(builder)),
            builder.let("tuple_parts", target_builder.composite_parts(builder, argument(builder, "cv"), "record")),
            builder.let(
                "tuple_types",
                target_builder.tuple_types(
                    builder, xx(builder), code_value_value_type(builder, argument(builder, "cv"))
                ),
            ),
            count_let(builder, "tuple_counter"),
            target_builder.count_loop(builder, "tuple_counter", builder.field(builder.use("tuple_types"), "value")),
            builder.let("out", instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "cv"))),
            builder.let("element_values", builder.list_new(code_value_type(builder))),
            # every element is converted before any failure leaves: the errors of all of them together
            *target_builder.parts_each(
                builder,
                target_builder.fail_return(builder),
                "array_fail",
                lambda part: shorthands.library.for_range(
                    "__element_loop",
                    "__element_index",
                    builder.field(builder.use("tuple_counter"), "value"),
                    part.block(
                        builder.let(
                            "element_value",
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
                                            builder.use("tuple_parts"),
                                            "get",
                                            target_builder.index_key(builder, builder.use("__element_index")),
                                        ),
                                        part.fail,
                                    ),
                                ),
                                part.fail,
                            ),
                        ),
                        append_code(
                            builder, builder.use("out"), code_value_code(builder, builder.use("element_value"))
                        ),
                        target_builder.push(builder, builder.use("element_values"), builder.use("element_value")),
                    ),
                ),
            ),
            builder.let("__result_local", fresh_local(builder, builder.use("module"), outer(builder))),
            target_builder.push(
                builder,
                builder.use("out"),
                shorthands.symbolic_instruction("push_int", value=builder.field(builder.use("tuple_counter"), "value")),
            ),
            target_builder.push(
                builder, builder.use("out"), host_call(builder, "host_array_new", inner_field(builder, "descriptor"))
            ),
            target_builder.push(builder, builder.use("out"), shorthands.local("astore", builder.use("__result_local"))),
            count_let(builder, "element_index"),
            builder.foreach(
                builder.use("element_values"),
                "element_value",
                builder.sequence(
                    target_builder.push(
                        builder, builder.use("out"), shorthands.local("aload", builder.use("__result_local"))
                    ),
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.symbolic_instruction(
                            "push_int", value=builder.field(builder.use("element_index"), "value")
                        ),
                    ),
                    load(builder, builder.use("out"), builder.use("element_value")),
                    target_builder.push(
                        builder,
                        builder.use("out"),
                        shorthands.symbolic_instruction(
                            "no_operand",
                            opcode=host_call(builder, "host_array_store_opcode", inner_field(builder, "descriptor")),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("element_index"), "value")),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_of(builder, builder.use("out")),
                        outer(builder),
                        shorthands.operand("local", index=builder.use("__result_local")),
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_array"),
                    is_equal(
                        builder,
                        xx(builder),
                        element,
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_array", "element"),
                    ),
                )
            ),
        ),
        [("element", element)],
    )
    statements.append(
        builder.implement_interface(
            builder.use("type_array"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.let(
                        "code_value",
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
                                    code_value_code(builder, builder.use("code_value")),
                                    builder.call(
                                        builder.eval_builtin("value_empty"),
                                        target_builder.construct(
                                            builder,
                                            "type_array_at",
                                            entry("element", element),
                                            entry("descriptor", inner_field(builder, "descriptor")),
                                            entry(
                                                "receiver",
                                                target_builder.code_value_of(
                                                    builder,
                                                    target_builder.code_none(builder, loc(builder)),
                                                    code_value_value(builder, builder.use("code_value")),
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
                    builder.let("module", current_module(builder)),
                    builder.let("out", instructions_new(builder)),
                    append_code(builder, builder.use("out"), code_value_code(builder, builder.use("code_value"))),
                    builder.let("int_type", java_int_type(builder)),
                    builder.let("__result_local", fresh_local(builder, builder.use("module"), builder.use("int_type"))),
                    load(builder, builder.use("out"), builder.use("code_value")),
                    push_opcode(builder, shorthands, builder.use("out"), "arraylength"),
                    store_into(builder, builder.use("out"), builder.use("__result_local"), builder.use("int_type")),
                    builder.return_(
                        ok_code_value(
                            builder,
                            java_code_value(
                                builder,
                                code_of(builder, builder.use("out")),
                                builder.use("int_type"),
                                shorthands.operand("local", index=builder.use("__result_local")),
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
        "type_array_new",
        "aspect_array_new",
        builder.concatenate(builder.string("java.array_new("), type_description(builder, element), builder.string(")")),
        body(
            builder,
            builder.return_(
                target_builder.and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "aspect_array_new"),
                    is_equal(
                        builder,
                        xx(builder),
                        element,
                        aspect_call(builder, xx(builder), argument(builder, "other"), "aspect_array_new", "element"),
                    ),
                )
            ),
        ),
        [("element", element)],
        body(
            builder,
            builder.let(
                "length",
                target_builder.unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), java_int_type(builder), argument(builder, "argument")
                    ),
                ),
            ),
            builder.let("module", current_module(builder)),
            builder.let("array_type", java_array_type(builder, element, inner_field(builder, "descriptor"))),
            builder.let("out", instructions_new(builder)),
            append_code(builder, builder.use("out"), code_value_code(builder, builder.use("length"))),
            builder.let("__result_local", fresh_local(builder, builder.use("module"), builder.use("array_type"))),
            load(builder, builder.use("out"), builder.use("length")),
            target_builder.push(
                builder, builder.use("out"), host_call(builder, "host_array_new", inner_field(builder, "descriptor"))
            ),
            target_builder.push(builder, builder.use("out"), shorthands.local("astore", builder.use("__result_local"))),
            builder.return_(
                ok_code_value(
                    builder,
                    java_code_value(
                        builder,
                        code_of(builder, builder.use("out")),
                        builder.use("array_type"),
                        shorthands.operand("local", index=builder.use("__result_local")),
                        True,
                    ),
                )
            ),
        ),
    )
    for object_name, marker, label, operator_name, result_type in [
        ("type_is", "aspect_is", "java.is", "instanceof", java_bool_type(builder)),
        ("type_cast", "aspect_cast", "java.cast", "checkcast", inner_field(builder, "type")),
    ]:
        empty_callable(
            builder,
            statements,
            object_name,
            marker,
            builder.concatenate(
                builder.string(label + "("),
                type_description(builder, inner_field(builder, "type")),
                builder.string(")"),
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
                            inner_field(builder, "type"),
                            aspect_call(builder, xx(builder), argument(builder, "other"), marker, "type"),
                        ),
                    )
                ),
            ),
            [("type", inner_field(builder, "type"))],
            body(
                builder,
                *_reference_value(builder, label, argument(builder, "argument")),
                builder.let("module", current_module(builder)),
                builder.if_only(
                    has_aspect(builder, xx(builder), inner_field(builder, "type"), "aspect_object"),
                    use_unit_option(
                        builder,
                        builder.use("module"),
                        builder.call_method(
                            reinterpret(builder, inner_field(builder, "type"), "type_object"), "unit", builder.tuple()
                        ),
                    ),
                ),
                builder.let("result_type", result_type),
                builder.let("out", instructions_new(builder)),
                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("code_value"))),
                builder.let("__result_local", fresh_local(builder, builder.use("module"), builder.use("result_type"))),
                load(builder, builder.use("out"), builder.use("code_value")),
                target_builder.push(
                    builder,
                    builder.use("out"),
                    shorthands.type_instruction(
                        operator_name, class_of(builder, xx(builder), inner_field(builder, "type"))
                    ),
                ),
                store_into(builder, builder.use("out"), builder.use("__result_local"), builder.use("result_type")),
                builder.return_(
                    ok_code_value(
                        builder,
                        java_code_value(
                            builder,
                            code_of(builder, builder.use("out")),
                            builder.use("result_type"),
                            shorthands.operand("local", index=builder.use("__result_local")),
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
