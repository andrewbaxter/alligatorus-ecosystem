"""inarybay_dynamic.atz, part four: each node's code: `generate_read_node`, `generate_write_node` (the value phase),
`generate_stream_node` (the stream phase), all `((codec, scope, node, io, state))`; `generate_arguments` and
`generate_results` compose a target function's argument record and spread its result over a node's inputs. See
inarybay_dynamic.py."""

from ..source_builder import entry
from ..target_builder import (
    body,
    cast_value,
    code_type,
    graft,
    loc,
    or_bool,
    record_target,
    unwrap_code_value_method,
    xx,
)
from .inarybay_dynamic_code import (
    NodeGenerator,
    _bump,
    _long,
    _new_reader,
    _new_writer,
    _offset,
    _read_bytes,
    _segment_get,
    _segment_set,
    _wrap_int,
    _wrap_long,
    context_value,
    element_lets,
    first_element,
    node_prelude,
    tuple_code_value,
)
from .inarybay_dynamic_codec import dynamic_call, cell_get, cell_set, throw
from .gen import by_constant_value, constant_function_implementation
from .inarybay_snippets import (
    constant_call,
    snippet,
    arguments,
    inarybay_call,
    key,
    lower_use,
    lower_key,
    object_read,
    push_code,
    return_code,
    sequence_codes,
    up,
    with_length,
)

# generate_arguments modes: what the function of the node is called for
# The argument modes with a node context and contexts (`check` takes its contexts as its inputs).
CONTEXT_MODES = (
    "serial_read",
    "serial_write",
    "custom_read",
    "custom_write",
    "derive",
    "computed_check",
    "computed_compute",
    "check",
)
ARGUMENT_MODES = {
    "call_read": 0,
    "call_write": 1,
    "serial_read": 2,
    "serial_write": 3,
    "custom_read": 4,
    "custom_write": 5,
    "derive": 6,
    "check": 7,
    "computed_check": 8,
    "computed_compute": 9,
}


def _kind_arms(builder, names_bodies):
    return [entry(tag, arm_body) for tag, arm_body in names_bodies]


def _port(builder, variable, name):
    return builder.let(variable, inarybay_call(builder, "port_named", builder.use("node"), builder.string(name)))


def _net_type(builder, library, port_variable, bind):
    return builder.let(
        bind,
        library.call("net_type", builder.use("codec"), inarybay_call(builder, "net_of", builder.use(port_variable))),
    )


def _make(builder, payload):
    """In a snippet: the union value of the variant `variant_handle` over `payload` (themodel_dynamic's `make`)."""
    return builder.call(
        up(builder, builder.field(builder.use("themodel_dynamic"), "make")),
        builder.tuple(lower_use(builder, "codec_graph"), lower_use(builder, "variant_handle"), payload),
    )


def _condition_expression(builder, kind, value):
    """In a snippet: `value` equals the constant `constant_payload` (lowered) of the constv kind `kind`."""
    if kind == "int":
        return builder.equal(_wrap_long(builder, value), lower_use(builder, "constant_payload"))
    if kind == "bytes":
        return dynamic_call(builder, "bytes_equal", value, lower_use(builder, "constant_payload"))
    return builder.equal(value, lower_use(builder, "constant_payload"))


def _tag_condition(builder, library, tag_value):
    """Host: the code value of the condition that the tag value (a self-contained snippet expression) equals the
    variant's tag (`tag_value` bound, a constv)."""
    return by_constant_value(
        builder,
        builder.use("tag_value"),
        lambda kind: snippet(builder, _condition_expression(builder, kind, tag_value)),
        library.block,
    )


def _tag_literal(builder, library, type_variable):
    """Host: the code value of the constant `tag_value` (a constv) as a value of the type bound as `type_variable`."""
    literals = {
        "int": lambda: snippet(
            builder,
            builder.module_builder.as_(lower_use(builder, "constant_payload"), lower_use(builder, type_variable)),
        ),
        "bool": lambda: snippet(builder, lower_use(builder, "constant_payload")),
        "str": lambda: snippet(
            builder,
            builder.module_builder.as_(lower_use(builder, "constant_payload"), builder.module_builder.types_string()),
        ),
        "bytes": lambda: snippet(builder, lower_use(builder, "constant_payload")),
    }
    return by_constant_value(builder, builder.use("tag_value"), lambda kind: literals[kind](), library.block)


def _checked_length(builder, library, generator, port_variable, length_expression):
    """Snippet statements assigning the length `length_expression` (an int) to the length port, a range error when it
    does not fit the port's integer (host lets `length_signed`, `length_bits`, `length_type` bound by `_length_lets`).
    """
    return [
        builder.let("__length", _wrap_long(builder, length_expression)),
        builder.if_only(
            builder.not_(
                dynamic_call(
                    builder,
                    "fits",
                    builder.use("__length"),
                    lower_use(builder, "length_bits"),
                    lower_use(builder, "length_signed"),
                )
            ),
            throw(
                builder,
                library,
                "range",
                [("value", builder.use("__length")), ("bits", lower_use(builder, "length_bits"))],
            ),
        ),
        builder.let(
            "__length_value", builder.call_method(builder.use("__length"), "wrap", lower_use(builder, "length_type"))
        ),
        generator.assign(port_variable, builder.use("__length_value"), True),
    ]


def _length_lets(builder, library, port_variable):
    """Host lets for a length port: its assignment `length_assign_mode`, its int's `length_signed`, `length_bits` and
    type `length_type`."""
    return [
        builder.let(
            "length_assign_mode", inarybay_call(builder, "assign_mode", builder.use(port_variable), library.true())
        ),
        _net_type(builder, library, port_variable, "length_type"),
        builder.let(
            "__length_ref",
            builder.call_method_no_argument(
                inarybay_call(
                    builder,
                    "port_type_ref",
                    library.first(builder.field(inarybay_call(builder, "net_of", builder.use(port_variable)), "type")),
                ),
                "view",
            ),
        ),
        builder.let(
            "length_signed",
            builder.match_of(
                builder.use("__length_ref"),
                "__length_integer",
                library.panic(builder.string("a length that is not an integer")),
                entry("int", builder.field(builder.use("__length_integer"), "signed")),
            ),
        ),
        builder.let(
            "length_bits",
            builder.match_of(
                builder.use("__length_ref"),
                "__length_integer",
                library.panic(builder.string("a length that is not an integer")),
                entry("int", builder.field(builder.use("__length_integer"), "bits")),
            ),
        ),
    ]


def _function_call(builder, library, function_field, mode, io_expression=None, result=True):
    """Snippet: the node's function `function_field` (of the kind payload, a host-lowered value bound as
    `function_<field>`) called with the argument record of `mode`."""
    io = graft(builder, builder.use("io")) if io_expression is None else io_expression
    call = builder.call(
        lower_use(builder, "function_" + function_field),
        constant_call(
            builder,
            "generate_arguments",
            lower_use(builder, "codec"),
            lower_key(builder, "scope"),
            lower_key(builder, "node"),
            graft(builder, builder.use("state")),
            io,
            builder.number(ARGUMENT_MODES[mode]),
        ),
    )
    return call


def read_node(builder, library, top):
    generator = NodeGenerator(builder, library)
    io, state = generator.io, generator.state
    kind_payload = builder.use("__kind_payload")
    nothing = return_code(builder, snippet(builder, builder.sequence()))
    element = first_element(builder)

    def nest_read(io_expression, offset=None):
        return [
            *generator.nest_state("element", "initial_state", offset),
            generator.run("element", io_expression, False),
        ]

    arms = [
        (
            "fixed_range",
            builder.sequence(
                builder.let("length", builder.field(kind_payload, "length")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__bytes", _read_bytes(builder, library, io, lower_use(builder, "length"), state)
                            ),
                            _segment_set(builder, library, state, builder.use("__bytes")),
                            _bump(builder, state, lower_use(builder, "length")),
                        ),
                    ),
                ),
            ),
        ),
        (
            "align",
            builder.sequence(
                builder.let("alignment", builder.field(kind_payload, "alignment")),
                builder.let("shift", builder.field(kind_payload, "shift")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__pad", _pad(builder, state)),
                            builder.if_only(
                                builder.module_builder.operator_gt(builder.use("__pad"), builder.int_of(0)),
                                builder.sequence(
                                    builder.let(
                                        "__padding", _read_bytes(builder, library, io, builder.use("__pad"), state)
                                    ),
                                    _bump(builder, state, builder.use("__pad")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "dynamic_bytes",
            builder.sequence(
                _port(builder, "port_length", "len"),
                _port(builder, "port_output", "output"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__length", _wrap_int(builder, generator.value("port_length"))),
                            builder.let("__value", _read_bytes(builder, library, io, builder.use("__length"), state)),
                            _bump(builder, state, builder.use("__length")),
                            generator.assign("port_output", builder.use("__value"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "delimited_bytes",
            builder.sequence(
                builder.let("delimiter", builder.field(kind_payload, "delimiter")),
                _port(builder, "port_output", "output"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__value",
                                builder.match_of(
                                    builder.call_method(io, "read_delimited", lower_use(builder, "delimiter")),
                                    "__read_bytes",
                                    None,
                                    entry("some", builder.use("__read_bytes")),
                                    entry(
                                        "none",
                                        throw(builder, library, "unterminated", (), _offset(builder, state)),
                                    ),
                                ),
                            ),
                            _bump(
                                builder,
                                state,
                                builder.module_builder.operator_add(
                                    builder.field(builder.use("__value"), "len"),
                                    builder.field(lower_use(builder, "delimiter"), "len"),
                                ),
                            ),
                            generator.assign("port_output", builder.use("__value"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "remaining_bytes",
            builder.sequence(
                _port(builder, "port_output", "output"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__value", builder.call_method(io, "read_all", builder.tuple())),
                            _bump(builder, state, builder.field(builder.use("__value"), "len")),
                            generator.assign("port_output", builder.use("__value"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "varint",
            builder.sequence(
                _port(builder, "port_output", "output"),
                _net_type(builder, library, "port_output", "output_type"),
                builder.let("zigzag", builder.field(kind_payload, "zigzag")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__varint", dynamic_call(builder, "varint_read", io)),
                            builder.if_only(
                                builder.equal(builder.field(builder.use("__varint"), "status"), builder.int_of(1)),
                                throw(
                                    builder, library, "eof", [("needed", builder.int_of(1))], _offset(builder, state)
                                ),
                            ),
                            builder.if_only(
                                builder.equal(builder.field(builder.use("__varint"), "status"), builder.int_of(2)),
                                throw(builder, library, "varint", (), _offset(builder, state)),
                            ),
                            _bump(builder, state, builder.field(builder.use("__varint"), "length")),
                            builder.let(
                                "__value",
                                builder.call_method(
                                    builder.if_else(
                                        lower_use(builder, "zigzag"),
                                        dynamic_call(
                                            builder, "zigzag_decode", builder.field(builder.use("__varint"), "value")
                                        ),
                                        builder.field(builder.use("__varint"), "value"),
                                    ),
                                    "wrap",
                                    lower_use(builder, "output_type"),
                                ),
                            ),
                            generator.assign("port_output", builder.use("__value"), False),
                        ),
                    ),
                ),
            ),
        ),
        ("array", _read_array(builder, library, generator, kind_payload, element, nest_read)),
        ("enum_", _read_enum(builder, library, generator, kind_payload)),
        (
            "option",
            builder.sequence(
                _port(builder, "port_present", "present"),
                _port(builder, "port_output", "output"),
                *element_lets(builder, library, element),
                _net_type(builder, library, "root_port", "element_type"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.if_else(
                            generator.value("port_present"),
                            builder.sequence(
                                *nest_read(io),
                                builder.module_builder.set(
                                    _offset(builder, state), _offset(builder, builder.use("__element_state"))
                                ),
                                builder.let("__element_value", generator.element_value("element", "root_port")),
                                builder.let(
                                    "__value",
                                    builder.call_method(
                                        builder.call(
                                            builder.module_builder.types_option(), lower_use(builder, "element_type")
                                        ),
                                        "some",
                                        builder.use("__element_value"),
                                    ),
                                ),
                                generator.assign("port_output", builder.use("__value"), False),
                            ),
                            builder.sequence(
                                builder.let(
                                    "__value",
                                    builder.call_method(
                                        builder.call(
                                            builder.module_builder.types_option(), lower_use(builder, "element_type")
                                        ),
                                        "none",
                                        builder.tuple(),
                                    ),
                                ),
                                generator.assign("port_output", builder.use("__value"), False),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        ("sized", _read_sized(builder, library, generator, element, nest_read)),
        (
            "captured",
            builder.sequence(
                _port(builder, "port_bytes", "bytes"),
                _port(builder, "port_output", "output"),
                *element_lets(builder, library, element),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__start", builder.call_method_no_argument(io, "position")),
                            *nest_read(io),
                            builder.module_builder.set(
                                _offset(builder, state), _offset(builder, builder.use("__element_state"))
                            ),
                            builder.let(
                                "__captured_bytes",
                                dynamic_call(
                                    builder,
                                    "sublist",
                                    builder.call_method_no_argument(io, "data"),
                                    builder.use("__start"),
                                    builder.module_builder.operator_sub(
                                        builder.call_method_no_argument(io, "position"), builder.use("__start")
                                    ),
                                ),
                            ),
                            generator.assign("port_bytes", builder.use("__captured_bytes"), False),
                            builder.let("__element_value", generator.element_value("element", "root_port")),
                            generator.assign("port_output", builder.use("__element_value"), False),
                        ),
                    ),
                ),
            ),
        ),
        ("at", _read_at(builder, library, generator, kind_payload, element, nest_read)),
        ("scan_back", _read_scan(builder, library, generator, kind_payload, element)),
        (
            "call",
            builder.sequence(
                _port(builder, "port_output", "output"),
                builder.let(
                    "function_read",
                    builder.call_method(
                        builder.use("codec"), "procedure_read", builder.field(kind_payload, "procedure")
                    ),
                ),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__result", _function_call(builder, library, "read", "call_read")),
                            builder.module_builder.set(
                                _offset(builder, state), builder.field(builder.use("__result"), "offset")
                            ),
                            builder.let("__value", builder.field(builder.use("__result"), "value")),
                            generator.assign("port_output", builder.use("__value"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "serial_custom",
            builder.sequence(
                _port(builder, "port_output", "output"),
                builder.let("function_read", builder.field(kind_payload, "read")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__before", builder.call_method_no_argument(io, "position")),
                            builder.let("__value", _function_call(builder, library, "read", "serial_read")),
                            _bump(
                                builder,
                                state,
                                builder.module_builder.operator_sub(
                                    builder.call_method_no_argument(io, "position"), builder.use("__before")
                                ),
                            ),
                            generator.assign("port_output", builder.use("__value"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "custom",
            builder.sequence(
                _port(builder, "port_output", "output"),
                builder.let("function_read", builder.field(kind_payload, "read")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__value", _function_call(builder, library, "read", "custom_read")),
                            generator.assign("port_output", builder.use("__value"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "derive",
            builder.sequence(
                _port(builder, "port_output", "output"),
                builder.let("function_code", builder.field(kind_payload, "code")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__value", _function_call(builder, library, "code", "derive")),
                            generator.assign("port_output", builder.use("__value"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "check",
            builder.sequence(
                builder.let("function_code", builder.field(kind_payload, "code")),
                return_code(builder, snippet(builder, _function_call(builder, library, "code", "check"))),
            ),
        ),
        (
            "computed",
            builder.sequence(
                builder.let("function_check", builder.field(kind_payload, "check")),
                return_code(builder, snippet(builder, _function_call(builder, library, "check", "computed_check"))),
            ),
        ),
        (
            "assert_eq",
            builder.sequence(
                _port(builder, "port_a", "a"),
                _port(builder, "port_b", "b"),
                builder.let(
                    "net_key",
                    key(builder, builder.field(inarybay_call(builder, "net_of", builder.use("port_a")), "uid")),
                ),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__left", generator.value("port_a")),
                            builder.let("__right", generator.value("port_b")),
                            builder.if_only(
                                builder.not_(
                                    constant_call(
                                        builder,
                                        "generate_equal",
                                        lower_use(builder, "codec"),
                                        lower_use(builder, "net_key"),
                                        builder.use("__left"),
                                        builder.use("__right"),
                                    )
                                ),
                                throw(builder, library, "mismatch", (), _offset(builder, state)),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "const_",
            builder.sequence(
                _port(builder, "port_input", "input"),
                builder.let("tag_value", builder.field(kind_payload, "value")),
                by_constant_value(
                    builder,
                    builder.use("tag_value"),
                    lambda kind: return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                builder.let("__input_value", generator.value("port_input")),
                                builder.if_only(
                                    builder.not_(_condition_expression(builder, kind, builder.use("__input_value"))),
                                    throw(builder, library, "magic", (), _offset(builder, state)),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        ("object", _read_object(builder, library, generator, kind_payload)),
        ("int", _read_int(builder, library, generator, kind_payload)),
        (
            "bool_",
            builder.sequence(
                _port(builder, "port_input", "int"),
                _port(builder, "port_output", "output"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__value",
                                builder.not_(
                                    builder.equal(_wrap_long(builder, generator.value("port_input")), _long(builder, 0))
                                ),
                            ),
                            generator.assign("port_output", builder.use("__value"), False),
                        ),
                    ),
                ),
            ),
        ),
        ("float_", _read_float(builder, library, generator, kind_payload)),
        (
            "string_utf8",
            builder.sequence(
                _port(builder, "port_input", "bytes"),
                _port(builder, "port_output", "output"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__value",
                                builder.match_of(
                                    dynamic_call(builder, "text", generator.value("port_input")),
                                    "__text",
                                    None,
                                    entry("some", builder.use("__text")),
                                    entry("none", throw(builder, library, "utf8", (), _offset(builder, state))),
                                ),
                            ),
                            generator.assign("port_output", builder.use("__value"), False),
                        ),
                    ),
                ),
            ),
        ),
    ]
    constant_function_implementation(
        builder,
        top,
        "generate_read_node",
        body(
            builder,
            *node_prelude(builder, library, "generate_read_node"),
            builder.match_of(
                builder.field(builder.use("node"), "kind"), "__kind_payload", nothing, *_kind_arms(builder, arms)
            ),
        ),
    )


def _pad(builder, state):
    """In a snippet: the padding to the alignment (`alignment`, `shift` bound) from the scope's start."""
    relative_offset = builder.module_builder.operator_sub(
        _offset(builder, state), builder.module_builder.field(state, builder.string("start"))
    )
    return builder.module_builder.operator_mod(
        builder.module_builder.operator_sub(
            lower_use(builder, "alignment"),
            builder.module_builder.operator_mod(
                builder.module_builder.operator_add(relative_offset, lower_use(builder, "shift")),
                lower_use(builder, "alignment"),
            ),
        ),
        lower_use(builder, "alignment"),
    )


def _read_array(builder, library, generator, kind_payload, element, nest_read):
    io, state = generator.io, generator.state
    step = [
        *nest_read(io),
        builder.module_builder.set(_offset(builder, state), _offset(builder, builder.use("__element_state"))),
        builder.push(builder.use("__out"), generator.element_value("element", "root_port")),
    ]
    finish = [
        builder.let("__value", builder.use("__out")),
        generator.assign("port_output", builder.use("__value"), False),
    ]
    start = builder.let(
        "__out",
        builder.call_method(
            builder.call(builder.module_builder.types_list(), lower_use(builder, "element_type")),
            "new",
            builder.tuple(),
        ),
    )

    def code(*loop):
        return return_code(builder, snippet(builder, builder.sequence(start, *loop, *finish)))

    return builder.sequence(
        _port(builder, "port_output", "output"),
        *element_lets(builder, library, element),
        _net_type(builder, library, "root_port", "element_type"),
        builder.let("mode", builder.field(kind_payload, "mode")),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(0)),
            builder.sequence(
                _port(builder, "port_length", "len"),
                code(
                    builder.let("__length", _wrap_int(builder, generator.value("port_length"))),
                    library.for_range("__loop", "__index", builder.use("__length"), *step),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(1)),
            builder.sequence(
                builder.let("count", builder.field(kind_payload, "count")),
                code(library.for_range("__loop", "__index", lower_use(builder, "count"), *step)),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(2)),
            code(library.while_("__loop", builder.not_(builder.call_method_no_argument(io, "at_eof")), *step)),
        ),
        # until: the element scope's stop predicate, read after each element (that element included)
        builder.let(
            "port_stop",
            inarybay_call(
                builder,
                "port_named",
                library.first(builder.field(builder.use("element"), "nodes")),
                builder.string("stop"),
            ),
        ),
        code(
            library.while_(
                "__loop",
                library.true(),
                *step,
                builder.let("__stop", generator.element_value("element", "port_stop")),
                builder.if_only(builder.use("__stop"), builder.module_builder.return_label("__loop")),
            )
        ),
    )


def _read_enum(builder, library, generator, kind_payload):
    io, state = generator.io, generator.state

    def arm(with_dummy):
        statements = [
            builder.let("__tag", generator.value("port_tag")),
            *generator.nest_state("variant_scope", "initial_state"),
        ]
        if with_dummy:
            statements.append(
                generator.assign(
                    "port_dummy",
                    builder.use("__tag"),
                    False,
                    state=builder.use("__element_state"),
                    scope_variable="variant_scope",
                )
            )
        statements += [
            generator.run("variant_scope", io, False),
            builder.module_builder.set(_offset(builder, state), _offset(builder, builder.use("__element_state"))),
            builder.let("__payload", generator.element_value("variant_scope", "variant_root_port")),
            builder.let("__union_value", _make(builder, builder.use("__payload"))),
            generator.assign("port_output", builder.use("__union_value"), False),
        ]
        return builder.sequence(*statements)

    unit_arm = builder.sequence(
        builder.let("__union_value", _make(builder, builder.tuple())),
        generator.assign("port_output", builder.use("__union_value"), False),
    )

    def variant_scope_lets(variant_scope_expression):
        return [
            builder.let("variant_scope", variant_scope_expression),
            builder.let(
                "initial_state",
                snippet(
                    builder,
                    constant_call(
                        builder, "generate_init", lower_use(builder, "codec"), lower_key(builder, "variant_scope")
                    ),
                ),
            ),
            builder.let("variant_root_port", inarybay_call(builder, "root_port", builder.use("variant_scope"))),
        ]

    return builder.sequence(
        _port(builder, "port_tag", "tag"),
        _port(builder, "port_output", "output"),
        builder.let("parent_state_type", builder.call_method(builder.use("codec"), "state", builder.use("scope"))),
        builder.let("rest", library.new_list(builder.module_builder.types_code_value())),
        builder.if_else(
            library.nonempty(builder.field(builder.use("node"), "default")),
            builder.sequence(
                builder.let("default_variant", library.first(builder.field(builder.use("node"), "default"))),
                *variant_scope_lets(builder.field(builder.use("default_variant"), "element")),
                builder.let("variant_handle", builder.field(builder.use("default_variant"), "variant")),
                builder.let(
                    "port_dummy",
                    inarybay_call(
                        builder,
                        "port_named",
                        builder.field(builder.use("default_variant"), "dummy"),
                        builder.string("output"),
                    ),
                ),
                builder.push(builder.use("rest"), snippet(builder, arm(True))),
            ),
            builder.push(
                builder.use("rest"),
                snippet(
                    builder,
                    builder.sequence(
                        builder.let("__tag", generator.value("port_tag")),
                        throw(builder, library, "tag", (), _offset(builder, state)),
                    ),
                ),
            ),
        ),
        # the variants checked in order (the chain is built from the last)
        builder.let("variants", builder.field(builder.use("node"), "variants")),
        builder.let(
            "variant_index",
            builder.module_builder.operator_sub(library.length(builder.use("variants")), builder.int_of(1)),
        ),
        library.while_(
            "__variant_loop",
            builder.module_builder.operator_ge(builder.use("variant_index"), builder.int_of(0)),
            builder.let("variant", library.get(builder.use("variants"), builder.use("variant_index"))),
            builder.let("variant_handle", builder.field(builder.use("variant"), "variant")),
            builder.let("tag_value", builder.field(builder.use("variant"), "tag")),
            builder.let("condition", _tag_condition(builder, library, generator.value("port_tag"))),
            builder.let("tail", library.first(builder.use("rest"))),
            builder.if_else(
                library.empty(builder.field(builder.use("variant"), "element")),
                library.set_at(
                    builder.use("rest"),
                    builder.int_of(0),
                    snippet(
                        builder,
                        builder.if_else(
                            graft(builder, builder.use("condition")), unit_arm, graft(builder, builder.use("tail"))
                        ),
                    ),
                ),
                builder.sequence(
                    *variant_scope_lets(library.first(builder.field(builder.use("variant"), "element"))),
                    library.set_at(
                        builder.use("rest"),
                        builder.int_of(0),
                        snippet(
                            builder,
                            builder.if_else(
                                graft(builder, builder.use("condition")),
                                arm(False),
                                graft(builder, builder.use("tail")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.module_builder.set(
                builder.use("variant_index"),
                builder.module_builder.operator_sub(builder.use("variant_index"), builder.int_of(1)),
            ),
        ),
        return_code(builder, library.first(builder.use("rest"))),
    )


def _read_sized(builder, library, generator, element, nest_read):
    io, state = generator.io, generator.state

    def code(consumed):
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let("__length", _wrap_int(builder, generator.value("port_length"))),
                    builder.let("__bytes", _read_bytes(builder, library, io, builder.use("__length"), state)),
                    builder.let("__nested_reader", _new_reader(builder, builder.use("__bytes"))),
                    *nest_read(builder.use("__nested_reader")),
                    builder.let("__consumed", consumed),
                    builder.if_only(
                        builder.not_(builder.equal(builder.use("__consumed"), builder.use("__length"))),
                        throw(
                            builder,
                            library,
                            "unconsumed",
                            [("consumed", builder.use("__consumed")), ("length", builder.use("__length"))],
                            _offset(builder, state),
                        ),
                    ),
                    builder.module_builder.set(
                        _offset(builder, state), _offset(builder, builder.use("__element_state"))
                    ),
                    builder.let("__element_value", generator.element_value("element", "root_port")),
                    generator.assign("port_output", builder.use("__element_value"), False),
                ),
            ),
        )

    nested_reader = builder.use("__nested_reader")
    return builder.sequence(
        _port(builder, "port_length", "len"),
        _port(builder, "port_output", "output"),
        *element_lets(builder, library, element),
        builder.if_else(
            inarybay_call(builder, "seeks_from_end", builder.use("element")),
            code(
                builder.module_builder.operator_add(
                    builder.call_method_no_argument(nested_reader, "position"),
                    builder.call_method_no_argument(nested_reader, "end_tail"),
                )
            ),
            code(builder.call_method_no_argument(nested_reader, "position")),
        ),
    )


def _read_at(builder, library, generator, kind_payload, element, nest_read):
    io, state = generator.io, generator.state

    def code(end, isolated):
        statements = [
            builder.let("__given_position", _wrap_int(builder, generator.value("port_position"))),
            builder.let("__saved_position", builder.call_method_no_argument(io, "position")),
        ]
        if end:
            if isolated:
                statements.append(builder.call_method(io, "tail_at_least", builder.use("__given_position")))
            statements += [
                builder.let(
                    "__position",
                    builder.module_builder.operator_sub(
                        builder.call_method_no_argument(io, "length"), builder.use("__given_position")
                    ),
                ),
                builder.if_only(
                    builder.module_builder.operator_lt(builder.use("__position"), builder.int_of(0)),
                    throw(
                        builder,
                        library,
                        "before_start",
                        [("distance", builder.use("__given_position"))],
                        _offset(builder, state),
                    ),
                ),
            ]
        else:
            statements.append(builder.let("__position", builder.use("__given_position")))
        statements += [
            builder.call_method(io, "seek", builder.use("__position")),
            *nest_read(io, builder.use("__position")),
            builder.call_method(io, "seek", builder.use("__saved_position")),
            builder.let("__element_value", generator.element_value("element", "root_port")),
            generator.assign("port_output", builder.use("__element_value"), False),
        ]
        return return_code(builder, snippet(builder, builder.sequence(*statements)))

    return builder.sequence(
        _port(builder, "port_position", "pos"),
        _port(builder, "port_output", "output"),
        *element_lets(builder, library, element),
        builder.let(
            "isolated",
            inarybay_call(builder, "is_isolated", inarybay_call(builder, "stream_root", builder.use("scope"))),
        ),
        builder.if_else(
            builder.field(kind_payload, "end"),
            builder.if_else(builder.use("isolated"), code(True, True), code(True, False)),
            code(False, False),
        ),
    )


def _read_scan(builder, library, generator, kind_payload, element):
    io, state = generator.io, generator.state
    error_type = up(builder, builder.field(builder.use("error_record"), "type"))

    def code(isolated):
        signature_length = builder.field(lower_use(builder, "signature"), "len")
        statements = [
            builder.let("__saved_position", builder.call_method_no_argument(io, "position")),
            builder.let("__input_length", builder.call_method_no_argument(io, "length")),
            builder.let(
                "__start",
                builder.if_else(
                    builder.module_builder.operator_gt(
                        builder.use("__input_length"), lower_use(builder, "maximum_distance")
                    ),
                    builder.module_builder.operator_sub(
                        builder.use("__input_length"), lower_use(builder, "maximum_distance")
                    ),
                    builder.int_of(0),
                ),
            ),
            builder.let(
                "__window",
                dynamic_call(
                    builder,
                    "sublist",
                    builder.call_method_no_argument(io, "data"),
                    builder.use("__start"),
                    builder.module_builder.operator_sub(builder.use("__input_length"), builder.use("__start")),
                ),
            ),
            builder.let("__found", builder.record(entry("value", builder.int_of(-1)))),
            builder.let(
                "__next",
                builder.record(
                    entry(
                        "value",
                        builder.module_builder.operator_add(
                            builder.module_builder.operator_sub(
                                builder.field(builder.use("__window"), "len"), signature_length
                            ),
                            builder.int_of(1),
                        ),
                    )
                ),
            ),
            builder.let(
                "__found_value",
                builder.record(
                    entry(
                        "value",
                        builder.call_method(
                            builder.call(builder.module_builder.types_option(), lower_use(builder, "element_type")),
                            "none",
                            builder.tuple(),
                        ),
                    )
                ),
            ),
            library.while_(
                "__scan",
                builder.module_builder.operator_lt(builder.field(builder.use("__found"), "value"), builder.int_of(0)),
                builder.let(
                    "__index",
                    dynamic_call(
                        builder,
                        "find_back",
                        builder.use("__window"),
                        lower_use(builder, "signature"),
                        builder.field(builder.use("__next"), "value"),
                    ),
                ),
                builder.if_only(
                    builder.module_builder.operator_lt(builder.use("__index"), builder.int_of(0)),
                    builder.module_builder.return_label("__scan"),
                ),
                builder.module_builder.set(builder.field(builder.use("__next"), "value"), builder.use("__index")),
                builder.let("__at", builder.module_builder.operator_add(builder.use("__index"), signature_length)),
                builder.let(
                    "__nested_reader",
                    _new_reader(
                        builder,
                        dynamic_call(
                            builder,
                            "sublist",
                            builder.use("__window"),
                            builder.use("__at"),
                            builder.module_builder.operator_sub(
                                builder.field(builder.use("__window"), "len"), builder.use("__at")
                            ),
                        ),
                    ),
                ),
                *generator.nest_state(
                    "element",
                    "initial_state",
                    builder.module_builder.operator_add(builder.use("__start"), builder.use("__at")),
                ),
                # a candidate that fails to parse (or leaves bytes after the region) is passed over
                builder.module_builder.try_catch_finally(
                    builder.sequence(
                        generator.run("element", builder.use("__nested_reader"), False),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.call_method_no_argument(builder.use("__nested_reader"), "position"),
                                    builder.call_method_no_argument(builder.use("__nested_reader"), "length"),
                                )
                            ),
                            throw(
                                builder,
                                library,
                                "unconsumed",
                                [
                                    (
                                        "consumed",
                                        builder.call_method_no_argument(builder.use("__nested_reader"), "position"),
                                    ),
                                    (
                                        "length",
                                        builder.call_method_no_argument(builder.use("__nested_reader"), "length"),
                                    ),
                                ],
                                _offset(builder, builder.use("__element_state")),
                            ),
                        ),
                        builder.let("__element_value", generator.element_value("element", "root_port")),
                        builder.module_builder.set(
                            builder.field(builder.use("__found_value"), "value"),
                            builder.call_method(
                                builder.call(builder.module_builder.types_option(), lower_use(builder, "element_type")),
                                "some",
                                builder.use("__element_value"),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("__found"), "value"), builder.use("__index")
                        ),
                    ),
                    ("__error", error_type, builder.sequence()),
                    None,
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_lt(builder.field(builder.use("__found"), "value"), builder.int_of(0)),
                throw(builder, library, "not_found", (), _offset(builder, state)),
            ),
        ]
        if isolated:
            statements.append(
                builder.call_method(
                    io,
                    "tail_at_least",
                    builder.module_builder.operator_sub(
                        builder.module_builder.operator_sub(builder.use("__input_length"), builder.use("__start")),
                        builder.field(builder.use("__found"), "value"),
                    ),
                )
            )
        statements += [
            builder.call_method(io, "seek", builder.use("__saved_position")),
            builder.let(
                "__yielded",
                builder.match_of(
                    builder.field(builder.use("__found_value"), "value"),
                    "__yielded_value",
                    None,
                    entry("some", builder.use("__yielded_value")),
                    entry(
                        "none", builder.module_builder.panic(builder.string("inarybay_dynamic: scan without a value"))
                    ),
                ),
            ),
            generator.assign("port_output", builder.use("__yielded"), False),
        ]
        return return_code(builder, snippet(builder, builder.sequence(*statements)))

    return builder.sequence(
        _port(builder, "port_output", "output"),
        *element_lets(builder, library, element),
        _net_type(builder, library, "root_port", "element_type"),
        builder.let("signature", builder.field(kind_payload, "signature")),
        builder.let(
            "maximum_distance",
            builder.call_method(
                builder.field(kind_payload, "max_distance"), "wrap", builder.module_builder.types_int()
            ),
        ),
        builder.if_else(
            inarybay_call(builder, "is_isolated", inarybay_call(builder, "stream_root", builder.use("scope"))),
            code(True),
            code(False),
        ),
    )


def _read_object(builder, library, generator, kind_payload):
    return object_read(
        builder,
        builder.use("codec_graph"),
        builder.field(kind_payload, "type"),
        lambda: snippet(builder, generator.value("field_port")),
        lambda value: generator.assign("port_output", value, False),
        None,
    )


def _read_int(builder, library, generator, kind_payload):
    def bytes_code():
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let(
                        "__value",
                        builder.call_method(
                            dynamic_call(
                                builder,
                                "int_from_bytes",
                                generator.value("port_input"),
                                builder.int_of(0),
                                lower_use(builder, "size"),
                                lower_use(builder, "big"),
                                lower_use(builder, "signed"),
                            ),
                            "wrap",
                            lower_use(builder, "output_type"),
                        ),
                    ),
                    generator.assign("port_output", builder.use("__value"), False),
                ),
            ),
        )

    def bits_code(signed):
        raw = builder.use("__raw")
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let("__raw", _wrap_long(builder, generator.value("port_input"))),
                    builder.let(
                        "__value",
                        builder.call_method(
                            dynamic_call(builder, "sign_extend", raw, lower_use(builder, "size")) if signed else raw,
                            "wrap",
                            lower_use(builder, "output_type"),
                        ),
                    ),
                    generator.assign("port_output", builder.use("__value"), False),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "port_input", "input"),
        _port(builder, "port_output", "output"),
        _net_type(builder, library, "port_output", "output_type"),
        builder.let("big", builder.field(kind_payload, "big")),
        builder.let("signed", builder.field(kind_payload, "signed")),
        builder.match_of(
            library.first(builder.field(inarybay_call(builder, "net_of", builder.use("port_input")), "type")),
            "__input_kind",
            library.panic(
                builder.string("int "), builder.use("node_id"), builder.string(" input must be bytes or bits")
            ),
            entry(
                "bytes",
                builder.sequence(
                    builder.let("size", builder.field(builder.use("__input_kind"), "count")), bytes_code()
                ),
            ),
            entry(
                "bits",
                builder.sequence(
                    builder.let("size", builder.field(builder.use("__input_kind"), "count")),
                    builder.if_else(builder.use("signed"), bits_code(True), bits_code(False)),
                ),
            ),
        ),
    )


def _read_float(builder, library, generator, kind_payload):
    def code(width):
        raw = dynamic_call(
            builder,
            "int_from_bytes",
            generator.value("port_input"),
            builder.int_of(0),
            builder.int_of(width),
            lower_use(builder, "big"),
            library.false(),
        )
        value = (
            dynamic_call(builder, "float_from_bits", _wrap_int(builder, raw))
            if width == 4
            else dynamic_call(builder, "double_from_bits", raw)
        )
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let("__value", value), generator.assign("port_output", builder.use("__value"), False)
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "port_input", "bytes"),
        _port(builder, "port_output", "output"),
        builder.let("big", builder.field(kind_payload, "big")),
        builder.match_of(
            library.first(builder.field(inarybay_call(builder, "net_of", builder.use("port_input")), "type")),
            "__input_kind",
            library.panic(builder.string("float input must be 4 or 8 bytes")),
            entry(
                "bytes",
                builder.if_else(
                    builder.equal(builder.field(builder.use("__input_kind"), "count"), builder.int_of(4)),
                    code(4),
                    code(8),
                ),
            ),
        ),
    )


def write_node(builder, library, top):
    generator = NodeGenerator(builder, library)
    state = generator.state
    kind_payload = builder.use("__kind_payload")
    nothing = return_code(builder, snippet(builder, builder.sequence()))
    element = first_element(builder)
    empty = library.new_list(library.ubyte_type())

    def nest_write(payload, writer):
        """Snippet statements: the element scope run into `writer` with its root taking `payload`."""
        return [
            *generator.nest_write_state("initial_state"),
            generator.assign(
                "root_port", payload, True, state=builder.use("__element_state"), scope_variable="element"
            ),
            generator.run("element", writer, True),
        ]

    nested_writer = builder.use("__nested_writer")
    new_nested_writer = builder.let("__nested_writer", _new_writer(builder, library))
    arms = [
        (
            "dynamic_bytes",
            builder.sequence(
                _port(builder, "port_length", "len"),
                _port(builder, "port_output", "output"),
                *_length_lets(builder, library, "port_length"),
                with_length(
                    builder,
                    [
                        builder.let("__bytes", generator.value("port_output")),
                        _segment_set(builder, library, state, builder.use("__bytes")),
                    ],
                    _checked_length(
                        builder, library, generator, "port_length", builder.field(builder.use("__bytes"), "len")
                    ),
                ),
            ),
        ),
        (
            "delimited_bytes",
            builder.sequence(
                _port(builder, "port_output", "output"),
                builder.let("delimiter", builder.field(kind_payload, "delimiter")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        _segment_set(
                            builder,
                            library,
                            state,
                            dynamic_call(
                                builder, "concatenate", generator.value("port_output"), lower_use(builder, "delimiter")
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "remaining_bytes",
            builder.sequence(
                _port(builder, "port_output", "output"),
                return_code(
                    builder, snippet(builder, _segment_set(builder, library, state, generator.value("port_output")))
                ),
            ),
        ),
        (
            "varint",
            builder.sequence(
                _port(builder, "port_output", "output"),
                builder.if_else(
                    builder.field(kind_payload, "zigzag"),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            _segment_set(
                                builder,
                                library,
                                state,
                                dynamic_call(
                                    builder,
                                    "varint_bytes",
                                    dynamic_call(
                                        builder, "zigzag_encode", _wrap_long(builder, generator.value("port_output"))
                                    ),
                                ),
                            ),
                        ),
                    ),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            _segment_set(
                                builder,
                                library,
                                state,
                                dynamic_call(
                                    builder, "varint_bytes", _wrap_long(builder, generator.value("port_output"))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        ("array", _write_array(builder, library, generator, kind_payload, element, nest_write)),
        ("enum_", _write_enum(builder, library, generator, kind_payload)),
        (
            "option",
            builder.sequence(
                _port(builder, "port_present", "present"),
                _port(builder, "port_output", "output"),
                *element_lets(builder, library, element),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.match_of(
                            generator.value("port_output"),
                            "__element_value",
                            None,
                            entry(
                                "some",
                                builder.sequence(
                                    new_nested_writer,
                                    *nest_write(builder.use("__element_value"), nested_writer),
                                    _segment_set(
                                        builder, library, state, builder.call_method_no_argument(nested_writer, "bytes")
                                    ),
                                    builder.let("__present_value", library.true()),
                                    generator.assign("port_present", builder.use("__present_value"), True),
                                ),
                            ),
                            entry(
                                "none",
                                builder.sequence(
                                    _segment_set(builder, library, state, empty),
                                    builder.let("__false", library.false()),
                                    generator.assign("port_present", builder.use("__false"), True),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "sized",
            builder.sequence(
                _port(builder, "port_length", "len"),
                _port(builder, "port_output", "output"),
                *element_lets(builder, library, element),
                *_length_lets(builder, library, "port_length"),
                with_length(
                    builder,
                    [
                        builder.let("__element_value", generator.value("port_output")),
                        new_nested_writer,
                        *nest_write(builder.use("__element_value"), nested_writer),
                        builder.let("__bytes", builder.call_method_no_argument(nested_writer, "bytes")),
                        _segment_set(builder, library, state, builder.use("__bytes")),
                    ],
                    _checked_length(
                        builder, library, generator, "port_length", builder.field(builder.use("__bytes"), "len")
                    ),
                ),
            ),
        ),
        (
            "captured",
            builder.sequence(
                _port(builder, "port_bytes", "bytes"),
                _port(builder, "port_output", "output"),
                *element_lets(builder, library, element),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__element_value", generator.value("port_output")),
                            new_nested_writer,
                            *nest_write(builder.use("__element_value"), nested_writer),
                            builder.let("__bytes", builder.call_method_no_argument(nested_writer, "bytes")),
                            _segment_set(builder, library, state, builder.use("__bytes")),
                            generator.assign("port_bytes", builder.use("__bytes"), True),
                        ),
                    ),
                ),
            ),
        ),
        (
            "at",
            builder.sequence(
                _port(builder, "port_output", "output"),
                *element_lets(builder, library, element),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__element_value", generator.value("port_output")),
                            new_nested_writer,
                            *nest_write(builder.use("__element_value"), nested_writer),
                            _segment_set(
                                builder, library, state, builder.call_method_no_argument(nested_writer, "bytes")
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "scan_back",
            builder.sequence(
                _port(builder, "port_output", "output"),
                *element_lets(builder, library, element),
                builder.let("signature", builder.field(kind_payload, "signature")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__element_value", generator.value("port_output")),
                            new_nested_writer,
                            *nest_write(builder.use("__element_value"), nested_writer),
                            _segment_set(
                                builder,
                                library,
                                state,
                                dynamic_call(
                                    builder,
                                    "concatenate",
                                    lower_use(builder, "signature"),
                                    builder.call_method_no_argument(nested_writer, "bytes"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "call",
            builder.sequence(
                builder.let(
                    "function_write",
                    builder.call_method(
                        builder.use("codec"), "procedure_write", builder.field(kind_payload, "procedure")
                    ),
                ),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            new_nested_writer,
                            _function_call(builder, library, "write", "call_write", nested_writer),
                            _segment_set(
                                builder, library, state, builder.call_method_no_argument(nested_writer, "bytes")
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "serial_custom",
            builder.sequence(
                builder.let("function_write", builder.field(kind_payload, "write")),
                builder.if_else(
                    library.empty(inarybay_call(builder, "inputs_of", builder.use("node"))),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                new_nested_writer,
                                _function_call(builder, library, "write", "serial_write", nested_writer),
                                _segment_set(
                                    builder, library, state, builder.call_method_no_argument(nested_writer, "bytes")
                                ),
                            ),
                        ),
                    ),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                new_nested_writer,
                                builder.let(
                                    "__result", _function_call(builder, library, "write", "serial_write", nested_writer)
                                ),
                                _results(builder, library, builder.use("__result")),
                                _segment_set(
                                    builder, library, state, builder.call_method_no_argument(nested_writer, "bytes")
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "custom",
            builder.sequence(
                builder.let("function_write", builder.field(kind_payload, "write")),
                builder.if_else(
                    library.empty(inarybay_call(builder, "inputs_of", builder.use("node"))),
                    return_code(builder, snippet(builder, _function_call(builder, library, "write", "custom_write"))),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                builder.let("__result", _function_call(builder, library, "write", "custom_write")),
                                _results(builder, library, builder.use("__result")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "derive",
            builder.sequence(
                _port(builder, "port_output", "output"),
                builder.let("function_code", builder.field(kind_payload, "code")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__value", _function_call(builder, library, "code", "derive")),
                            generator.assign("port_output", builder.use("__value"), True),
                        ),
                    ),
                ),
            ),
        ),
        (
            "computed",
            builder.sequence(
                builder.let("function_compute", builder.field(kind_payload, "compute")),
                builder.if_else(
                    library.empty(inarybay_call(builder, "inputs_of", builder.use("node"))),
                    return_code(
                        builder, snippet(builder, _function_call(builder, library, "compute", "computed_compute"))
                    ),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                builder.let(
                                    "__result", _function_call(builder, library, "compute", "computed_compute")
                                ),
                                _results(builder, library, builder.use("__result")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "const_",
            builder.sequence(
                _port(builder, "port_input", "input"),
                _net_type(builder, library, "port_input", "input_type"),
                builder.let("tag_value", builder.field(kind_payload, "value")),
                builder.let("literal", _tag_literal(builder, library, "input_type")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__value", graft(builder, builder.use("literal"))),
                            generator.assign("port_input", builder.use("__value"), True),
                        ),
                    ),
                ),
            ),
        ),
        ("object", _write_object(builder, library, generator)),
        ("int", _write_int(builder, library, generator, kind_payload)),
        (
            "bool_",
            builder.sequence(
                _port(builder, "port_input", "int"),
                _port(builder, "port_output", "output"),
                _net_type(builder, library, "port_input", "input_type"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__value",
                                builder.call_method(
                                    builder.if_else(
                                        generator.value("port_output"), _long(builder, 1), _long(builder, 0)
                                    ),
                                    "wrap",
                                    lower_use(builder, "input_type"),
                                ),
                            ),
                            generator.assign("port_input", builder.use("__value"), True),
                        ),
                    ),
                ),
            ),
        ),
        ("float_", _write_float(builder, library, generator, kind_payload)),
        (
            "string_utf8",
            builder.sequence(
                _port(builder, "port_input", "bytes"),
                _port(builder, "port_output", "output"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__bytes", dynamic_call(builder, "utf8", generator.value("port_output"))),
                            generator.assign("port_input", builder.use("__bytes"), True),
                        ),
                    ),
                ),
            ),
        ),
    ]
    constant_function_implementation(
        builder,
        top,
        "generate_write_node",
        body(
            builder,
            *node_prelude(builder, library, "generate_write_node"),
            builder.match_of(
                builder.field(builder.use("node"), "kind"), "__kind_payload", nothing, *_kind_arms(builder, arms)
            ),
        ),
    )


def _results(builder, library, result):
    """Snippet: a write function's result spread over the node's inputs."""
    return constant_call(
        builder,
        "generate_results",
        lower_use(builder, "codec"),
        lower_key(builder, "scope"),
        lower_key(builder, "node"),
        graft(builder, builder.use("state")),
        result,
    )


def _write_array(builder, library, generator, kind_payload, element, nest_write):
    state = generator.state
    nested_writer = builder.use("__nested_writer")
    body_ = [
        builder.let("__nested_writer", _new_writer(builder, library)),
        builder.foreach(
            builder.use("__elements"),
            "__element",
            builder.sequence(*nest_write(builder.use("__element"), nested_writer)),
        ),
        _segment_set(builder, library, state, builder.call_method_no_argument(nested_writer, "bytes")),
    ]
    return builder.sequence(
        _port(builder, "port_output", "output"),
        *element_lets(builder, library, element),
        builder.let("mode", builder.field(kind_payload, "mode")),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(0)),
            builder.sequence(
                _port(builder, "port_length", "len"),
                *_length_lets(builder, library, "port_length"),
                with_length(
                    builder,
                    [builder.let("__elements", generator.value("port_output")), *body_],
                    _checked_length(
                        builder, library, generator, "port_length", builder.field(builder.use("__elements"), "len")
                    ),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(1)),
            builder.sequence(
                builder.let("count", builder.field(kind_payload, "count")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__elements", generator.value("port_output")),
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        builder.field(builder.use("__elements"), "len"), lower_use(builder, "count")
                                    )
                                ),
                                throw(
                                    builder,
                                    library,
                                    "count",
                                    [
                                        ("length", builder.field(builder.use("__elements"), "len")),
                                        ("expected", lower_use(builder, "count")),
                                    ],
                                ),
                            ),
                            *body_,
                        ),
                    ),
                ),
            ),
        ),
        return_code(
            builder,
            snippet(builder, builder.sequence(builder.let("__elements", generator.value("port_output")), *body_)),
        ),
    )


def _write_enum(builder, library, generator, kind_payload):
    state = generator.state
    nested_writer = builder.use("__nested_writer")

    def arm(tag_statements):
        return builder.sequence(
            *generator.nest_write_state("initial_state"),
            generator.assign(
                "variant_root_port",
                builder.use("__payload"),
                True,
                state=builder.use("__element_state"),
                scope_variable="variant_scope",
            ),
            builder.let("__nested_writer", _new_writer(builder, library)),
            generator.run("variant_scope", nested_writer, True),
            _segment_set(builder, library, state, builder.call_method_no_argument(nested_writer, "bytes")),
            *tag_statements,
        )

    literal_tag = [
        builder.let("__tag_value", graft(builder, builder.use("literal"))),
        generator.assign("port_tag", builder.use("__tag_value"), True),
    ]

    def variant_scope_lets(variant_scope_expression):
        return [
            builder.let("variant_scope", variant_scope_expression),
            builder.let(
                "initial_state",
                snippet(
                    builder,
                    constant_call(
                        builder, "generate_init", lower_use(builder, "codec"), lower_key(builder, "variant_scope")
                    ),
                ),
            ),
            builder.let("variant_root_port", inarybay_call(builder, "root_port", builder.use("variant_scope"))),
        ]

    def link(arm_expression):
        return library.set_at(
            builder.use("rest"),
            builder.int_of(0),
            snippet(
                builder,
                builder.module_builder.match_of(
                    generator.value("port_output"),
                    builder.string("__payload"),
                    [(lower_use(builder, "variant_name"), arm_expression)],
                    graft(builder, builder.use("tail")),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "port_tag", "tag"),
        _port(builder, "port_output", "output"),
        _net_type(builder, library, "port_tag", "tag_type"),
        builder.let("parent_state_type", builder.call_method(builder.use("codec"), "state", builder.use("scope"))),
        builder.let(
            "rest",
            library.new_list(
                builder.module_builder.types_code_value(),
                snippet(
                    builder,
                    builder.module_builder.panic(builder.string("inarybay_dynamic: an enum value of no variant")),
                ),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("node"), "default"),
            "default_variant",
            builder.sequence(
                *variant_scope_lets(builder.field(builder.use("default_variant"), "element")),
                builder.let(
                    "variant_name",
                    builder.call_method_no_argument(builder.field(builder.use("default_variant"), "variant"), "name"),
                ),
                builder.let(
                    "port_dummy",
                    inarybay_call(
                        builder,
                        "port_named",
                        builder.field(builder.use("default_variant"), "dummy"),
                        builder.string("output"),
                    ),
                ),
                builder.let("tail", library.first(builder.use("rest"))),
                link(
                    arm(
                        [
                            builder.let("__tag_value", generator.element_value("variant_scope", "port_dummy")),
                            generator.assign("port_tag", builder.use("__tag_value"), True),
                        ]
                    )
                ),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("node"), "variants"),
            "variant",
            builder.sequence(
                builder.let(
                    "variant_name",
                    builder.call_method_no_argument(builder.field(builder.use("variant"), "variant"), "name"),
                ),
                builder.let("tag_value", builder.field(builder.use("variant"), "tag")),
                builder.let("literal", _tag_literal(builder, library, "tag_type")),
                builder.let("tail", library.first(builder.use("rest"))),
                builder.if_else(
                    library.empty(builder.field(builder.use("variant"), "element")),
                    link(
                        builder.sequence(
                            _segment_set(builder, library, state, library.new_list(library.ubyte_type())), *literal_tag
                        )
                    ),
                    builder.sequence(
                        *variant_scope_lets(library.first(builder.field(builder.use("variant"), "element"))),
                        link(arm(literal_tag)),
                    ),
                ),
            ),
        ),
        return_code(builder, library.first(builder.use("rest"))),
    )


def _write_object(builder, library, generator):
    return builder.sequence(
        _port(builder, "port_output", "output"),
        builder.let("codes", library.new_list(code_type(builder))),
        builder.foreach(
            builder.field(builder.use("node"), "fields"),
            "node_field",
            builder.sequence(
                builder.let("field_port", builder.field(builder.use("node_field"), "port")),
                builder.let(
                    "field_key",
                    key(
                        builder,
                        builder.call_method_no_argument(builder.field(builder.use("node_field"), "field"), "name"),
                    ),
                ),
                push_code(
                    builder,
                    "codes",
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__field_value",
                                builder.module_builder.field(
                                    generator.value("port_output"), lower_use(builder, "field_key")
                                ),
                            ),
                            generator.assign("field_port", builder.use("__field_value"), True),
                        ),
                    ),
                ),
            ),
        ),
        return_code(builder, sequence_codes(builder, builder.use("codes"))),
    )


def _write_int(builder, library, generator, kind_payload):
    def bytes_code():
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let("__value", _wrap_long(builder, generator.value("port_output"))),
                    builder.if_only(
                        builder.not_(
                            dynamic_call(
                                builder,
                                "fits",
                                builder.use("__value"),
                                builder.module_builder.operator_mul(lower_use(builder, "size"), builder.int_of(8)),
                                lower_use(builder, "signed"),
                            )
                        ),
                        throw(
                            builder,
                            library,
                            "range",
                            [
                                ("value", builder.use("__value")),
                                (
                                    "bits",
                                    builder.module_builder.operator_mul(lower_use(builder, "size"), builder.int_of(8)),
                                ),
                            ],
                        ),
                    ),
                    builder.let("__bytes", dynamic_call(builder, "zeros", lower_use(builder, "size"))),
                    dynamic_call(
                        builder,
                        "int_to_bytes",
                        builder.use("__bytes"),
                        builder.int_of(0),
                        lower_use(builder, "size"),
                        lower_use(builder, "big"),
                        builder.use("__value"),
                    ),
                    generator.assign("port_input", builder.use("__bytes"), True),
                ),
            ),
        )

    def bits_code():
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let("__value", _wrap_long(builder, generator.value("port_output"))),
                    builder.if_only(
                        builder.not_(
                            dynamic_call(
                                builder,
                                "fits",
                                builder.use("__value"),
                                lower_use(builder, "size"),
                                lower_use(builder, "signed"),
                            )
                        ),
                        throw(
                            builder,
                            library,
                            "range",
                            [("value", builder.use("__value")), ("bits", lower_use(builder, "size"))],
                        ),
                    ),
                    builder.let(
                        "__int_value",
                        builder.call_method(builder.use("__value"), "wrap", lower_use(builder, "input_type")),
                    ),
                    generator.assign("port_input", builder.use("__int_value"), True),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "port_input", "input"),
        _port(builder, "port_output", "output"),
        _net_type(builder, library, "port_input", "input_type"),
        builder.let("big", builder.field(kind_payload, "big")),
        builder.let("signed", builder.field(kind_payload, "signed")),
        builder.match_of(
            library.first(builder.field(inarybay_call(builder, "net_of", builder.use("port_input")), "type")),
            "__input_kind",
            library.panic(
                builder.string("int "), builder.use("node_id"), builder.string(" input must be bytes or bits")
            ),
            entry(
                "bytes",
                builder.sequence(
                    builder.let("size", builder.field(builder.use("__input_kind"), "count")), bytes_code()
                ),
            ),
            entry(
                "bits",
                builder.sequence(builder.let("size", builder.field(builder.use("__input_kind"), "count")), bits_code()),
            ),
        ),
    )


def _write_float(builder, library, generator, kind_payload):
    def code(width):
        bits = (
            _wrap_long(builder, dynamic_call(builder, "float_to_bits", generator.value("port_output")))
            if width == 4
            else dynamic_call(builder, "double_to_bits", generator.value("port_output"))
        )
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let("__bits", bits),
                    builder.let("__bytes", dynamic_call(builder, "zeros", builder.int_of(width))),
                    dynamic_call(
                        builder,
                        "int_to_bytes",
                        builder.use("__bytes"),
                        builder.int_of(0),
                        builder.int_of(width),
                        lower_use(builder, "big"),
                        builder.use("__bits"),
                    ),
                    generator.assign("port_input", builder.use("__bytes"), True),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "port_input", "bytes"),
        _port(builder, "port_output", "output"),
        builder.let("big", builder.field(kind_payload, "big")),
        builder.match_of(
            library.first(builder.field(inarybay_call(builder, "net_of", builder.use("port_input")), "type")),
            "__input_kind",
            library.panic(builder.string("float input must be 4 or 8 bytes")),
            entry(
                "bytes",
                builder.if_else(
                    builder.equal(builder.field(builder.use("__input_kind"), "count"), builder.int_of(4)),
                    code(4),
                    code(8),
                ),
            ),
        ),
    )


def stream_node(builder, library, top):
    generator = NodeGenerator(builder, library)
    io, state = generator.io, generator.state
    kind_payload = builder.use("__kind_payload")
    nothing = return_code(builder, snippet(builder, builder.sequence()))
    plain = return_code(
        builder,
        snippet(
            builder,
            builder.sequence(
                builder.let("__segment", _segment_get(builder, library, state)),
                builder.call_method(io, "write", builder.use("__segment")),
                _bump(builder, state, builder.field(builder.use("__segment"), "len")),
            ),
        ),
    )
    fixups = builder.module_builder.field(graft(builder, builder.use("stream_state")), builder.string("fixups"))

    def fixup(end, position, bytes_):
        return builder.push(
            fixups,
            builder.module_builder.as_(
                builder.record(
                    entry("end", library.true() if end else library.false()),
                    entry("position", position),
                    entry("bytes", bytes_),
                ),
                up(builder, builder.field(builder.use("fixup_record"), "type")),
            ),
        )

    stream_root_state = builder.let(
        "stream_state",
        library.call(
            "chain",
            builder.record(
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("from", builder.use("scope")),
                entry("to", inarybay_call(builder, "stream_root", builder.use("scope"))),
                entry("state", builder.use("state")),
            ),
        ),
    )
    region_error = throw(
        builder,
        library,
        "region",
        [("length", builder.field(builder.use("__segment"), "len")), ("room", builder.use("__position"))],
    )
    arms = [
        (tag, plain)
        for tag in [
            "fixed_range",
            "dynamic_bytes",
            "delimited_bytes",
            "remaining_bytes",
            "varint",
            "array",
            "enum_",
            "option",
            "sized",
            "captured",
            "call",
            "serial_custom",
        ]
    ]
    arms += [
        (
            "align",
            builder.sequence(
                builder.let("alignment", builder.field(kind_payload, "alignment")),
                builder.let("shift", builder.field(kind_payload, "shift")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__pad", _pad(builder, state)),
                            builder.call_method(io, "write", dynamic_call(builder, "zeros", builder.use("__pad"))),
                            _bump(builder, state, builder.use("__pad")),
                        ),
                    ),
                ),
            ),
        ),
        (
            "at",
            builder.sequence(
                _port(builder, "port_position", "pos"),
                stream_root_state,
                builder.if_else(
                    builder.field(kind_payload, "end"),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                builder.let("__segment", _segment_get(builder, library, state)),
                                builder.let("__position", _wrap_int(builder, generator.value("port_position"))),
                                builder.if_only(
                                    builder.module_builder.operator_gt(
                                        builder.field(builder.use("__segment"), "len"), builder.use("__position")
                                    ),
                                    region_error,
                                ),
                                fixup(True, builder.use("__position"), builder.use("__segment")),
                            ),
                        ),
                    ),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                builder.let("__segment", _segment_get(builder, library, state)),
                                builder.let("__position", _wrap_int(builder, generator.value("port_position"))),
                                fixup(False, builder.use("__position"), builder.use("__segment")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "scan_back",
            builder.sequence(
                stream_root_state,
                builder.let(
                    "maximum_distance",
                    builder.call_method(
                        builder.field(kind_payload, "max_distance"), "wrap", builder.module_builder.types_int()
                    ),
                ),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__segment", _segment_get(builder, library, state)),
                            builder.if_only(
                                builder.module_builder.operator_gt(
                                    builder.field(builder.use("__segment"), "len"),
                                    lower_use(builder, "maximum_distance"),
                                ),
                                throw(
                                    builder,
                                    library,
                                    "region",
                                    [
                                        ("length", builder.field(builder.use("__segment"), "len")),
                                        ("room", lower_use(builder, "maximum_distance")),
                                    ],
                                ),
                            ),
                            fixup(True, builder.field(builder.use("__segment"), "len"), builder.use("__segment")),
                        ),
                    ),
                ),
            ),
        ),
    ]
    constant_function_implementation(
        builder,
        top,
        "generate_stream_node",
        body(
            builder,
            *node_prelude(builder, library, "generate_stream_node"),
            builder.match_of(
                builder.field(builder.use("node"), "kind"), "__kind_payload", nothing, *_kind_arms(builder, arms)
            ),
        ),
    )


def function_arguments(builder, library, top):
    """`generate_arguments((codec, scope, node, state, io, mode))`: the argument record of the node's function (see
    ARGUMENT_MODES): `{node_context, inputs, context}` and kin, `inputs`/`context` the value of a single port, a tuple
    of several, `()` for none; a procedure call's `{reader, offset, <parameters>}` or `{writer, value, <parameters>}`.
    `generate_results((codec, scope, node, state, result))`: a write function's result stored to the node's inputs (one
    value, or a tuple stored in the node's result slot first, each input then taking its element)."""
    constkey_type = builder.module_builder.types_constkey()
    state_use = builder.use("state")

    def put(name, code_value):
        return builder.call_method(
            builder.use("record_fields"),
            "put",
            builder.tuple(
                key(builder, builder.string(name)),
                builder.eresult_ok(builder.module_builder.types_code_value(), code_value),
            ),
        )

    def context(writing):
        return snippet(builder, context_value(builder, library, graft(builder, state_use), writing))

    io = graft(builder, builder.use("io"))
    inputs = tuple_code_value(builder, library, inarybay_call(builder, "inputs_of", builder.use("node")), state_use)
    contexts = tuple_code_value(builder, library, inarybay_call(builder, "contexts_of", builder.use("node")), state_use)

    def mode(mode_name, *statements):
        return builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(ARGUMENT_MODES[mode_name])), builder.sequence(*statements)
        )

    def modes_any(*mode_names):
        """Host: whether `mode` is one of `mode_names`."""
        test = builder.equal(builder.use("mode"), builder.int_of(ARGUMENT_MODES[mode_names[-1]]))
        for mode_name in reversed(mode_names[:-1]):
            test = or_bool(builder, builder.equal(builder.use("mode"), builder.int_of(ARGUMENT_MODES[mode_name])), test)
        return test

    record_value = record_target(builder, builder.use("record_fields"))
    parameters = (
        builder.let(
            "procedure",
            builder.match_of(
                builder.field(builder.use("node"), "kind"),
                "__call_kind",
                library.panic(builder.string("not a call node")),
                entry("call", builder.field(builder.use("__call_kind"), "procedure")),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("procedure"), "parameters"),
            "parameter",
            builder.sequence(
                builder.let(
                    "parameter_port",
                    inarybay_call(
                        builder, "port_named", builder.use("node"), builder.field(builder.use("parameter"), "name")
                    ),
                ),
                builder.call_method(
                    builder.use("record_fields"),
                    "put",
                    builder.tuple(
                        key(builder, builder.field(builder.use("parameter"), "name")),
                        builder.eresult_ok(
                            builder.module_builder.types_code_value(),
                            snippet(
                                builder,
                                constant_call(
                                    builder,
                                    "generate_value",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    lower_key(builder, "parameter_port"),
                                    graft(builder, state_use),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    output_value = snippet(
        builder,
        constant_call(
            builder,
            "generate_value",
            lower_use(builder, "codec"),
            lower_key(builder, "scope"),
            lower_key(builder, "port_output"),
            graft(builder, state_use),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "generate_arguments",
        body(
            builder,
            *arguments(
                builder,
                "generate_arguments",
                [
                    ("codec", "codec"),
                    ("scope", "scope"),
                    ("node", "node"),
                    ("state", None),
                    ("io", None),
                    ("mode", "int"),
                ],
            ),
            builder.let("node_id", builder.field(builder.use("node"), "id")),
            builder.let(
                "record_fields",
                builder.map_new(
                    constkey_type,
                    builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
                ),
            ),
            # a procedure's argument record is cast to its function's argument type
            mode(
                "call_read",
                put("reader", snippet(builder, io)),
                put("offset", snippet(builder, _offset(builder, graft(builder, state_use)))),
                *parameters,
                return_code(
                    builder,
                    unwrap_code_value_method(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            library.call(
                                "procedure_arguments_type",
                                builder.use("codec"),
                                builder.use("procedure"),
                                library.true(),
                            ),
                            record_value,
                        ),
                    ),
                ),
            ),
            mode(
                "call_write",
                put("writer", snippet(builder, io)),
                builder.let(
                    "port_output", inarybay_call(builder, "port_named", builder.use("node"), builder.string("output"))
                ),
                put("value", output_value),
                *parameters,
                return_code(
                    builder,
                    unwrap_code_value_method(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            library.call(
                                "procedure_arguments_type",
                                builder.use("codec"),
                                builder.use("procedure"),
                                library.false(),
                            ),
                            record_value,
                        ),
                    ),
                ),
            ),
            # the other modes' fields, in one order (a mode puts a subset of them)
            builder.let("__write", modes_any("serial_write", "custom_write", "computed_compute")),
            builder.if_only(
                modes_any(*CONTEXT_MODES),
                builder.sequence(
                    put("node_context", builder.if_else(builder.use("__write"), context(True), context(False))),
                    builder.if_only(modes_any("serial_read"), put("reader", snippet(builder, io))),
                    builder.if_only(modes_any("serial_write"), put("writer", snippet(builder, io))),
                    builder.if_only(
                        modes_any("serial_write", "custom_write"),
                        builder.sequence(
                            builder.let(
                                "port_output",
                                inarybay_call(builder, "port_named", builder.use("node"), builder.string("output")),
                            ),
                            put("value", output_value),
                        ),
                    ),
                    builder.if_only(modes_any("serial_read", "custom_read", "computed_check"), put("inputs", inputs)),
                    # `check` takes its contexts as its inputs
                    builder.let("__contexts", contexts),
                    builder.if_else(
                        modes_any("check"),
                        put("inputs", builder.use("__contexts")),
                        put("context", builder.use("__contexts")),
                    ),
                ),
            ),
            return_code(builder, record_value),
        ),
    )
    result = graft(builder, builder.use("result"))
    state = graft(builder, state_use)
    constant_function_implementation(
        builder,
        top,
        "generate_results",
        body(
            builder,
            *arguments(
                builder,
                "generate_results",
                [
                    ("codec", "codec"),
                    ("scope", "scope"),
                    ("node", "node"),
                    ("state", None),
                    ("result", None),
                ],
            ),
            builder.let("input_ports", inarybay_call(builder, "inputs_of", builder.use("node"))),
            builder.if_only(
                builder.equal(library.length(builder.use("input_ports")), builder.int_of(1)),
                builder.sequence(
                    builder.let("only_input", library.first(builder.use("input_ports"))),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            constant_call(
                                builder,
                                "generate_assign",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                lower_key(builder, "only_input"),
                                state,
                                result,
                                builder.boolean(True),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let(
                "result_key",
                library.call("slot_key", builder.string("result"), builder.field(builder.use("node"), "uid")),
            ),
            builder.let(
                "result_type",
                builder.call_method(
                    builder.use("codec"), "slot_type", builder.tuple(builder.use("scope"), builder.use("result_key"))
                ),
            ),
            builder.let("codes", library.new_list(code_type(builder))),
            push_code(
                builder,
                "codes",
                snippet(builder, cell_set(builder, state, lower_use(builder, "result_key"), result)),
            ),
            builder.let("i", builder.int_of(0)),
            builder.foreach(
                builder.use("input_ports"),
                "input_port",
                builder.sequence(
                    builder.let(
                        "input_key",
                        builder.call(
                            builder.eval_builtin("constkey_int"),
                            builder.call_method(builder.use("i"), "wrap", builder.module_builder.types_long()),
                        ),
                    ),
                    push_code(
                        builder,
                        "codes",
                        snippet(
                            builder,
                            builder.sequence(
                                builder.let(
                                    "__result_element",
                                    builder.module_builder.field(
                                        cell_get(builder, state, lower_use(builder, "result_key")),
                                        lower_use(builder, "input_key"),
                                    ),
                                ),
                                constant_call(
                                    builder,
                                    "generate_assign",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    lower_key(builder, "input_port"),
                                    state,
                                    builder.use("__result_element"),
                                    builder.boolean(True),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.use("i")),
                ),
            ),
            return_code(builder, sequence_codes(builder, builder.use("codes"))),
        ),
    )
