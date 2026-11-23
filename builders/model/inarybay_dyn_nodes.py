"""inarybay-dynamic.atz, part four: each node's code: `gen_read_node`, `gen_write_node` (the value phase),
`gen_stream_node` (the stream phase), all `((codec, scope, node, io, st))`; `gen_args` and `gen_results` compose a
target function's argument record and spread its result over a node's inputs. See inarybay_dynamic.py."""

from ..eco_mb import entry
from ..target_mb import body, cast_value, code_type, graft, loc, record_target, unwrap_code_value_method, xx
from .inarybay_dyn_code import (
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
from .inarybay_dyn_gen import dynamic_call, cell_get, cell_set, codec_spec, throw
from .gen import by_constant_value, cf_impl
from .iby_snip import (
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

# gen_args modes: what the function of the node is called for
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
    """In a snippet: the union value of the variant `vh` over `payload` (themodel-dynamic's `make`)."""
    return builder.call(
        up(builder, builder.field(builder.use("tmd"), "make")),
        builder.tuple(lower_use(builder, "g"), lower_use(builder, "vh"), payload),
    )


def _condition_expression(builder, kind, value):
    """In a snippet: `value` equals the constant `tvv` (lowered) of the constv kind `kind`."""
    if kind == "int":
        return builder.equal(_wrap_long(builder, value), lower_use(builder, "tvv"))
    if kind == "bytes":
        return dynamic_call(builder, "bytes_eq", value, lower_use(builder, "tvv"))
    return builder.equal(value, lower_use(builder, "tvv"))


def _tag_condition(builder, library, tag_value):
    """Host: the code value of the condition that the tag value (a self-contained snippet expression) equals the
    variant's tag (`tv` bound, a constv)."""
    return by_constant_value(
        builder,
        builder.use("tv"),
        lambda kind: snippet(builder, _condition_expression(builder, kind, tag_value)),
        library.block,
    )


def _tag_literal(builder, library, type_variable):
    """Host: the code value of the constant `tv` (a constv) as a value of the type bound as `type_variable`."""
    literals = {
        "int": lambda: snippet(
            builder, builder.module_builder.as_(lower_use(builder, "tvv"), lower_use(builder, type_variable))
        ),
        "bool": lambda: snippet(builder, lower_use(builder, "tvv")),
        "str": lambda: snippet(
            builder, builder.module_builder.as_(lower_use(builder, "tvv"), builder.module_builder.types_string())
        ),
        "bytes": lambda: snippet(builder, lower_use(builder, "tvv")),
    }
    return by_constant_value(builder, builder.use("tv"), lambda kind: literals[kind](), library.block)


def _checked_length(builder, library, generator, port_variable, length_expression):
    """Snippet statements assigning the length `length_expression` (an int) to the length port, a range error when it
    does not fit the port's integer (host lets `lsigned`, `lbits`, `lt` bound by `_length_lets`)."""
    return [
        builder.let("__n", _wrap_long(builder, length_expression)),
        builder.if_only(
            builder.not_(
                dynamic_call(
                    builder, "fits", builder.use("__n"), lower_use(builder, "lbits"), lower_use(builder, "lsigned")
                )
            ),
            throw(builder, library, "range", [("value", builder.use("__n")), ("bits", lower_use(builder, "lbits"))]),
        ),
        builder.let("__lv", builder.call_method(builder.use("__n"), "wrap", lower_use(builder, "lt"))),
        generator.assign(port_variable, builder.use("__lv"), True),
    ]


def _length_lets(builder, library, port_variable):
    """Host lets for a length port: its assignment `lmode`, its int's `lsigned`, `lbits` and type `lt`."""
    return [
        builder.let("lmode", inarybay_call(builder, "assign_mode", builder.use(port_variable), library.true())),
        _net_type(builder, library, port_variable, "lt"),
        builder.let(
            "__lr",
            builder.call_method_no_argument(
                inarybay_call(
                    builder,
                    "ptype_ref",
                    library.first(builder.field(inarybay_call(builder, "net_of", builder.use(port_variable)), "type")),
                ),
                "view",
            ),
        ),
        builder.let(
            "lsigned",
            builder.match_of(
                builder.use("__lr"),
                "__li",
                library.panic(builder.string("a length that is not an integer")),
                entry("int", builder.field(builder.use("__li"), "signed")),
            ),
        ),
        builder.let(
            "lbits",
            builder.match_of(
                builder.use("__lr"),
                "__li",
                library.panic(builder.string("a length that is not an integer")),
                entry("int", builder.field(builder.use("__li"), "bits")),
            ),
        ),
    ]


def _function_call(builder, library, function_field, mode, io_expression=None, result=True):
    """Snippet: the node's function `fn_field` (of the kind payload, a host-lowered value bound as `fn_<field>`)
    called with the argument record of `mode`."""
    io = graft(builder, builder.use("io")) if io_expression is None else io_expression
    call = builder.call(
        lower_use(builder, "fn_" + function_field),
        constant_call(
            builder,
            "gen_args",
            lower_use(builder, "codec"),
            lower_key(builder, "scope"),
            lower_key(builder, "node"),
            graft(builder, builder.use("st")),
            io,
            builder.number(ARGUMENT_MODES[mode]),
        ),
    )
    return call


def read_node(builder, library, top):
    generator = NodeGenerator(builder, library)
    io, state = generator.io, generator.state
    kind_payload = builder.use("__k")
    nothing = return_code(builder, snippet(builder, builder.sequence()))
    element = first_element(builder)

    def nest_read(io_expression, offset=None):
        return [*generator.nest_state("elem", "init", offset), generator.run("elem", io_expression, False)]

    arms = [
        (
            "fixed_range",
            builder.sequence(
                builder.let("len", builder.field(kind_payload, "len")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__b", _read_bytes(builder, library, io, lower_use(builder, "len"), state)),
                            _segment_set(builder, library, state, builder.use("__b")),
                            _bump(builder, state, lower_use(builder, "len")),
                        ),
                    ),
                ),
            ),
        ),
        (
            "align",
            builder.sequence(
                builder.let("al", builder.field(kind_payload, "alignment")),
                builder.let("sh", builder.field(kind_payload, "shift")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__pad", _pad(builder, state)),
                            builder.if_only(
                                builder.module_builder.operator_gt(builder.use("__pad"), builder.int_of(0)),
                                builder.sequence(
                                    builder.let("__x", _read_bytes(builder, library, io, builder.use("__pad"), state)),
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
                _port(builder, "p_len", "len"),
                _port(builder, "p_out", "output"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__n", _wrap_int(builder, generator.value("p_len"))),
                            builder.let("__v", _read_bytes(builder, library, io, builder.use("__n"), state)),
                            _bump(builder, state, builder.use("__n")),
                            generator.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "delimited_bytes",
            builder.sequence(
                builder.let("delim", builder.field(kind_payload, "delimiter")),
                _port(builder, "p_out", "output"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__v",
                                builder.match_of(
                                    builder.call_method(io, "read_delimited", lower_use(builder, "delim")),
                                    "__rb",
                                    None,
                                    entry("some", builder.use("__rb")),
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
                                    builder.field(builder.use("__v"), "len"),
                                    builder.field(lower_use(builder, "delim"), "len"),
                                ),
                            ),
                            generator.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "remaining_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__v", builder.call_method(io, "read_all", builder.tuple())),
                            _bump(builder, state, builder.field(builder.use("__v"), "len")),
                            generator.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "varint",
            builder.sequence(
                _port(builder, "p_out", "output"),
                _net_type(builder, library, "p_out", "ot"),
                builder.let("zig", builder.field(kind_payload, "zigzag")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__r", dynamic_call(builder, "varint_read", io)),
                            builder.if_only(
                                builder.equal(builder.field(builder.use("__r"), "status"), builder.int_of(1)),
                                throw(
                                    builder, library, "eof", [("needed", builder.int_of(1))], _offset(builder, state)
                                ),
                            ),
                            builder.if_only(
                                builder.equal(builder.field(builder.use("__r"), "status"), builder.int_of(2)),
                                throw(builder, library, "varint", (), _offset(builder, state)),
                            ),
                            _bump(builder, state, builder.field(builder.use("__r"), "len")),
                            builder.let(
                                "__v",
                                builder.call_method(
                                    builder.if_else(
                                        lower_use(builder, "zig"),
                                        dynamic_call(
                                            builder, "zigzag_decode", builder.field(builder.use("__r"), "value")
                                        ),
                                        builder.field(builder.use("__r"), "value"),
                                    ),
                                    "wrap",
                                    lower_use(builder, "ot"),
                                ),
                            ),
                            generator.assign("p_out", builder.use("__v"), False),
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
                _port(builder, "p_present", "present"),
                _port(builder, "p_out", "output"),
                *element_lets(builder, library, element),
                _net_type(builder, library, "rp", "et"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.if_else(
                            generator.value("p_present"),
                            builder.sequence(
                                *nest_read(io),
                                builder.module_builder.set(
                                    _offset(builder, state), _offset(builder, builder.use("__st2"))
                                ),
                                builder.let("__x", generator.element_value("elem", "rp")),
                                builder.let(
                                    "__v",
                                    builder.call_method(
                                        builder.call(builder.module_builder.types_option(), lower_use(builder, "et")),
                                        "some",
                                        builder.use("__x"),
                                    ),
                                ),
                                generator.assign("p_out", builder.use("__v"), False),
                            ),
                            builder.sequence(
                                builder.let(
                                    "__v",
                                    builder.call_method(
                                        builder.call(builder.module_builder.types_option(), lower_use(builder, "et")),
                                        "none",
                                        builder.tuple(),
                                    ),
                                ),
                                generator.assign("p_out", builder.use("__v"), False),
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
                _port(builder, "p_bytes", "bytes"),
                _port(builder, "p_out", "output"),
                *element_lets(builder, library, element),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__start", builder.call_method_no_argument(io, "pos")),
                            *nest_read(io),
                            builder.module_builder.set(_offset(builder, state), _offset(builder, builder.use("__st2"))),
                            builder.let(
                                "__cb",
                                dynamic_call(
                                    builder,
                                    "sublist",
                                    builder.call_method_no_argument(io, "data"),
                                    builder.use("__start"),
                                    builder.module_builder.operator_sub(
                                        builder.call_method_no_argument(io, "pos"), builder.use("__start")
                                    ),
                                ),
                            ),
                            generator.assign("p_bytes", builder.use("__cb"), False),
                            builder.let("__x", generator.element_value("elem", "rp")),
                            generator.assign("p_out", builder.use("__x"), False),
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
                _port(builder, "p_out", "output"),
                builder.let(
                    "fn_read",
                    builder.call_method(builder.use("codec"), "pread", builder.field(kind_payload, "procedure")),
                ),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__res", _function_call(builder, library, "read", "call_read")),
                            builder.module_builder.set(
                                _offset(builder, state), builder.field(builder.use("__res"), "offset")
                            ),
                            builder.let("__v", builder.field(builder.use("__res"), "value")),
                            generator.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "serial_custom",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("fn_read", builder.field(kind_payload, "read")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__before", builder.call_method_no_argument(io, "pos")),
                            builder.let("__v", _function_call(builder, library, "read", "serial_read")),
                            _bump(
                                builder,
                                state,
                                builder.module_builder.operator_sub(
                                    builder.call_method_no_argument(io, "pos"), builder.use("__before")
                                ),
                            ),
                            generator.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "custom",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("fn_read", builder.field(kind_payload, "read")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__v", _function_call(builder, library, "read", "custom_read")),
                            generator.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "derive",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("fn_code", builder.field(kind_payload, "code")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__v", _function_call(builder, library, "code", "derive")),
                            generator.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        (
            "check",
            builder.sequence(
                builder.let("fn_code", builder.field(kind_payload, "code")),
                return_code(builder, snippet(builder, _function_call(builder, library, "code", "check"))),
            ),
        ),
        (
            "computed",
            builder.sequence(
                builder.let("fn_check", builder.field(kind_payload, "check")),
                return_code(builder, snippet(builder, _function_call(builder, library, "check", "computed_check"))),
            ),
        ),
        (
            "assert_eq",
            builder.sequence(
                _port(builder, "p_a", "a"),
                _port(builder, "p_b", "b"),
                builder.let(
                    "netk", key(builder, builder.field(inarybay_call(builder, "net_of", builder.use("p_a")), "uid"))
                ),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__a", generator.value("p_a")),
                            builder.let("__b", generator.value("p_b")),
                            builder.if_only(
                                builder.not_(
                                    constant_call(
                                        builder,
                                        "gen_eq",
                                        lower_use(builder, "codec"),
                                        lower_use(builder, "netk"),
                                        builder.use("__a"),
                                        builder.use("__b"),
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
                _port(builder, "p_in", "input"),
                builder.let("tv", builder.field(kind_payload, "value")),
                by_constant_value(
                    builder,
                    builder.use("tv"),
                    lambda kind: return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                builder.let("__cv", generator.value("p_in")),
                                builder.if_only(
                                    builder.not_(_condition_expression(builder, kind, builder.use("__cv"))),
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
                _port(builder, "p_in", "int"),
                _port(builder, "p_out", "output"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__v",
                                builder.not_(
                                    builder.equal(_wrap_long(builder, generator.value("p_in")), _long(builder, 0))
                                ),
                            ),
                            generator.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
        ("float_", _read_float(builder, library, generator, kind_payload)),
        (
            "string_utf8",
            builder.sequence(
                _port(builder, "p_in", "bytes"),
                _port(builder, "p_out", "output"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__v",
                                builder.match_of(
                                    dynamic_call(builder, "text", generator.value("p_in")),
                                    "__tx",
                                    None,
                                    entry("some", builder.use("__tx")),
                                    entry("none", throw(builder, library, "utf8", (), _offset(builder, state))),
                                ),
                            ),
                            generator.assign("p_out", builder.use("__v"), False),
                        ),
                    ),
                ),
            ),
        ),
    ]
    cf_impl(
        builder,
        top,
        "gen_read_node",
        body(
            builder,
            *node_prelude(builder, library, "gen_read_node"),
            builder.match_of(builder.field(builder.use("node"), "kind"), "__k", nothing, *_kind_arms(builder, arms)),
        ),
    )


def _pad(builder, state):
    """In a snippet: the padding to the alignment (`al`, `sh` bound) from the scope's start."""
    relative_offset = builder.module_builder.operator_sub(
        _offset(builder, state), builder.module_builder.field(state, builder.string("start"))
    )
    return builder.module_builder.operator_mod(
        builder.module_builder.operator_sub(
            lower_use(builder, "al"),
            builder.module_builder.operator_mod(
                builder.module_builder.operator_add(relative_offset, lower_use(builder, "sh")), lower_use(builder, "al")
            ),
        ),
        lower_use(builder, "al"),
    )


def _read_array(builder, library, generator, kind_payload, element, nest_read):
    io, state = generator.io, generator.state
    step = [
        *nest_read(io),
        builder.module_builder.set(_offset(builder, state), _offset(builder, builder.use("__st2"))),
        builder.push(builder.use("__out"), generator.element_value("elem", "rp")),
    ]
    finish = [builder.let("__v", builder.use("__out")), generator.assign("p_out", builder.use("__v"), False)]
    start = builder.let(
        "__out",
        builder.call_method(
            builder.call(builder.module_builder.types_list(), lower_use(builder, "et")), "new", builder.tuple()
        ),
    )

    def code(*loop):
        return return_code(builder, snippet(builder, builder.sequence(start, *loop, *finish)))

    return builder.sequence(
        _port(builder, "p_out", "output"),
        *element_lets(builder, library, element),
        _net_type(builder, library, "rp", "et"),
        builder.let("mode", builder.field(kind_payload, "mode")),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(0)),
            builder.sequence(
                _port(builder, "p_len", "len"),
                code(
                    builder.let("__n", _wrap_int(builder, generator.value("p_len"))),
                    library.for_range("__l", "__i", builder.use("__n"), *step),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(1)),
            builder.sequence(
                builder.let("count", builder.field(kind_payload, "count")),
                code(library.for_range("__l", "__i", lower_use(builder, "count"), *step)),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(2)),
            code(library.while_("__l", builder.not_(builder.call_method_no_argument(io, "at_eof")), *step)),
        ),
        # until: the element scope's stop predicate, read after each element (that element included)
        builder.let(
            "p_stop",
            inarybay_call(
                builder,
                "port_named",
                library.first(builder.field(builder.use("elem"), "nodes")),
                builder.string("stop"),
            ),
        ),
        code(
            library.while_(
                "__l",
                library.true(),
                *step,
                builder.let("__stop", generator.element_value("elem", "p_stop")),
                builder.if_only(builder.use("__stop"), builder.module_builder.return_label("__l")),
            )
        ),
    )


def _read_enum(builder, library, generator, kind_payload):
    io, state = generator.io, generator.state

    def arm(with_dummy):
        statements = [builder.let("__tag", generator.value("p_tag")), *generator.nest_state("vs", "init")]
        if with_dummy:
            statements.append(
                generator.assign(
                    "p_dummy", builder.use("__tag"), False, state=builder.use("__st2"), scope_variable="vs"
                )
            )
        statements += [
            generator.run("vs", io, False),
            builder.module_builder.set(_offset(builder, state), _offset(builder, builder.use("__st2"))),
            builder.let("__pl", generator.element_value("vs", "vrp")),
            builder.let("__u", _make(builder, builder.use("__pl"))),
            generator.assign("p_out", builder.use("__u"), False),
        ]
        return builder.sequence(*statements)

    unit_arm = builder.sequence(
        builder.let("__u", _make(builder, builder.tuple())), generator.assign("p_out", builder.use("__u"), False)
    )

    def variant_scope_lets(variant_scope_expression):
        return [
            builder.let("vs", variant_scope_expression),
            builder.let(
                "init",
                snippet(
                    builder, constant_call(builder, "gen_init", lower_use(builder, "codec"), lower_key(builder, "vs"))
                ),
            ),
            builder.let("vrp", inarybay_call(builder, "root_port", builder.use("vs"))),
        ]

    return builder.sequence(
        _port(builder, "p_tag", "tag"),
        _port(builder, "p_out", "output"),
        builder.let("pst", builder.call_method(builder.use("codec"), "state", builder.use("scope"))),
        builder.let("rest", library.new_list(builder.module_builder.types_code_value())),
        builder.if_else(
            library.nonempty(builder.field(builder.use("node"), "default")),
            builder.sequence(
                builder.let("d", library.first(builder.field(builder.use("node"), "default"))),
                *variant_scope_lets(builder.field(builder.use("d"), "element")),
                builder.let("vh", builder.field(builder.use("d"), "variant")),
                builder.let(
                    "p_dummy",
                    inarybay_call(
                        builder, "port_named", builder.field(builder.use("d"), "dummy"), builder.string("output")
                    ),
                ),
                builder.push(builder.use("rest"), snippet(builder, arm(True))),
            ),
            builder.push(
                builder.use("rest"),
                snippet(
                    builder,
                    builder.sequence(
                        builder.let("__tag", generator.value("p_tag")),
                        throw(builder, library, "tag", (), _offset(builder, state)),
                    ),
                ),
            ),
        ),
        # the variants checked in order (the chain is built from the last)
        builder.let("vars", builder.field(builder.use("node"), "variants")),
        builder.let("vi", builder.module_builder.operator_sub(library.length(builder.use("vars")), builder.int_of(1))),
        library.while_(
            "__vl",
            builder.module_builder.operator_ge(builder.use("vi"), builder.int_of(0)),
            builder.let("vr", library.get(builder.use("vars"), builder.use("vi"))),
            builder.let("vh", builder.field(builder.use("vr"), "variant")),
            builder.let("tv", builder.field(builder.use("vr"), "tag")),
            builder.let("cond", _tag_condition(builder, library, generator.value("p_tag"))),
            builder.let("tail", library.first(builder.use("rest"))),
            builder.if_else(
                library.empty(builder.field(builder.use("vr"), "element")),
                library.set_at(
                    builder.use("rest"),
                    builder.int_of(0),
                    snippet(
                        builder,
                        builder.if_else(
                            graft(builder, builder.use("cond")), unit_arm, graft(builder, builder.use("tail"))
                        ),
                    ),
                ),
                builder.sequence(
                    *variant_scope_lets(library.first(builder.field(builder.use("vr"), "element"))),
                    library.set_at(
                        builder.use("rest"),
                        builder.int_of(0),
                        snippet(
                            builder,
                            builder.if_else(
                                graft(builder, builder.use("cond")), arm(False), graft(builder, builder.use("tail"))
                            ),
                        ),
                    ),
                ),
            ),
            builder.module_builder.set(
                builder.use("vi"), builder.module_builder.operator_sub(builder.use("vi"), builder.int_of(1))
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
                    builder.let("__n", _wrap_int(builder, generator.value("p_len"))),
                    builder.let("__b", _read_bytes(builder, library, io, builder.use("__n"), state)),
                    builder.let("__r2", _new_reader(builder, builder.use("__b"))),
                    *nest_read(builder.use("__r2")),
                    builder.let("__c", consumed),
                    builder.if_only(
                        builder.not_(builder.equal(builder.use("__c"), builder.use("__n"))),
                        throw(
                            builder,
                            library,
                            "unconsumed",
                            [("consumed", builder.use("__c")), ("len", builder.use("__n"))],
                            _offset(builder, state),
                        ),
                    ),
                    builder.module_builder.set(_offset(builder, state), _offset(builder, builder.use("__st2"))),
                    builder.let("__x", generator.element_value("elem", "rp")),
                    generator.assign("p_out", builder.use("__x"), False),
                ),
            ),
        )

    nested_reader = builder.use("__r2")
    return builder.sequence(
        _port(builder, "p_len", "len"),
        _port(builder, "p_out", "output"),
        *element_lets(builder, library, element),
        builder.if_else(
            inarybay_call(builder, "seeks_from_end", builder.use("elem")),
            code(
                builder.module_builder.operator_add(
                    builder.call_method_no_argument(nested_reader, "pos"),
                    builder.call_method_no_argument(nested_reader, "end_tail"),
                )
            ),
            code(builder.call_method_no_argument(nested_reader, "pos")),
        ),
    )


def _read_at(builder, library, generator, kind_payload, element, nest_read):
    io, state = generator.io, generator.state

    def code(end, isolated):
        statements = [
            builder.let("__p0", _wrap_int(builder, generator.value("p_pos"))),
            builder.let("__saved", builder.call_method_no_argument(io, "pos")),
        ]
        if end:
            if isolated:
                statements.append(builder.call_method(io, "tail_at_least", builder.use("__p0")))
            statements += [
                builder.let(
                    "__p",
                    builder.module_builder.operator_sub(
                        builder.call_method_no_argument(io, "len"), builder.use("__p0")
                    ),
                ),
                builder.if_only(
                    builder.module_builder.operator_lt(builder.use("__p"), builder.int_of(0)),
                    throw(
                        builder, library, "before_start", [("distance", builder.use("__p0"))], _offset(builder, state)
                    ),
                ),
            ]
        else:
            statements.append(builder.let("__p", builder.use("__p0")))
        statements += [
            builder.call_method(io, "seek", builder.use("__p")),
            *nest_read(io, builder.use("__p")),
            builder.call_method(io, "seek", builder.use("__saved")),
            builder.let("__x", generator.element_value("elem", "rp")),
            generator.assign("p_out", builder.use("__x"), False),
        ]
        return return_code(builder, snippet(builder, builder.sequence(*statements)))

    return builder.sequence(
        _port(builder, "p_pos", "pos"),
        _port(builder, "p_out", "output"),
        *element_lets(builder, library, element),
        builder.let(
            "iso", inarybay_call(builder, "is_isolated", inarybay_call(builder, "stream_root", builder.use("scope")))
        ),
        builder.if_else(
            builder.field(kind_payload, "end"),
            builder.if_else(builder.use("iso"), code(True, True), code(True, False)),
            code(False, False),
        ),
    )


def _read_scan(builder, library, generator, kind_payload, element):
    io, state = generator.io, generator.state
    error_type = up(builder, builder.field(builder.use("err_r"), "type"))

    def code(isolated):
        signature_length = builder.field(lower_use(builder, "sig"), "len")
        statements = [
            builder.let("__saved", builder.call_method_no_argument(io, "pos")),
            builder.let("__len", builder.call_method_no_argument(io, "len")),
            builder.let(
                "__start",
                builder.if_else(
                    builder.module_builder.operator_gt(builder.use("__len"), lower_use(builder, "maxd")),
                    builder.module_builder.operator_sub(builder.use("__len"), lower_use(builder, "maxd")),
                    builder.int_of(0),
                ),
            ),
            builder.let(
                "__win",
                dynamic_call(
                    builder,
                    "sublist",
                    builder.call_method_no_argument(io, "data"),
                    builder.use("__start"),
                    builder.module_builder.operator_sub(builder.use("__len"), builder.use("__start")),
                ),
            ),
            builder.let("__found", builder.record(entry("v", builder.int_of(-1)))),
            builder.let(
                "__next",
                builder.record(
                    entry(
                        "v",
                        builder.module_builder.operator_add(
                            builder.module_builder.operator_sub(
                                builder.field(builder.use("__win"), "len"), signature_length
                            ),
                            builder.int_of(1),
                        ),
                    )
                ),
            ),
            builder.let(
                "__val",
                builder.record(
                    entry(
                        "v",
                        builder.call_method(
                            builder.call(builder.module_builder.types_option(), lower_use(builder, "et")),
                            "none",
                            builder.tuple(),
                        ),
                    )
                ),
            ),
            library.while_(
                "__scan",
                builder.module_builder.operator_lt(builder.field(builder.use("__found"), "v"), builder.int_of(0)),
                builder.let(
                    "__i",
                    dynamic_call(
                        builder,
                        "find_back",
                        builder.use("__win"),
                        lower_use(builder, "sig"),
                        builder.field(builder.use("__next"), "v"),
                    ),
                ),
                builder.if_only(
                    builder.module_builder.operator_lt(builder.use("__i"), builder.int_of(0)),
                    builder.module_builder.return_label("__scan"),
                ),
                builder.module_builder.set(builder.field(builder.use("__next"), "v"), builder.use("__i")),
                builder.let("__at", builder.module_builder.operator_add(builder.use("__i"), signature_length)),
                builder.let(
                    "__r2",
                    _new_reader(
                        builder,
                        dynamic_call(
                            builder,
                            "sublist",
                            builder.use("__win"),
                            builder.use("__at"),
                            builder.module_builder.operator_sub(
                                builder.field(builder.use("__win"), "len"), builder.use("__at")
                            ),
                        ),
                    ),
                ),
                *generator.nest_state(
                    "elem", "init", builder.module_builder.operator_add(builder.use("__start"), builder.use("__at"))
                ),
                # a candidate that fails to parse (or leaves bytes after the region) is passed over
                builder.module_builder.try_catch_finally(
                    builder.sequence(
                        generator.run("elem", builder.use("__r2"), False),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.call_method_no_argument(builder.use("__r2"), "pos"),
                                    builder.call_method_no_argument(builder.use("__r2"), "len"),
                                )
                            ),
                            throw(
                                builder,
                                library,
                                "unconsumed",
                                [
                                    ("consumed", builder.call_method_no_argument(builder.use("__r2"), "pos")),
                                    ("len", builder.call_method_no_argument(builder.use("__r2"), "len")),
                                ],
                                _offset(builder, builder.use("__st2")),
                            ),
                        ),
                        builder.let("__x", generator.element_value("elem", "rp")),
                        builder.module_builder.set(
                            builder.field(builder.use("__val"), "v"),
                            builder.call_method(
                                builder.call(builder.module_builder.types_option(), lower_use(builder, "et")),
                                "some",
                                builder.use("__x"),
                            ),
                        ),
                        builder.module_builder.set(builder.field(builder.use("__found"), "v"), builder.use("__i")),
                    ),
                    ("__e", error_type, builder.sequence()),
                    None,
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_lt(builder.field(builder.use("__found"), "v"), builder.int_of(0)),
                throw(builder, library, "not_found", (), _offset(builder, state)),
            ),
        ]
        if isolated:
            statements.append(
                builder.call_method(
                    io,
                    "tail_at_least",
                    builder.module_builder.operator_sub(
                        builder.module_builder.operator_sub(builder.use("__len"), builder.use("__start")),
                        builder.field(builder.use("__found"), "v"),
                    ),
                )
            )
        statements += [
            builder.call_method(io, "seek", builder.use("__saved")),
            builder.let(
                "__y",
                builder.match_of(
                    builder.field(builder.use("__val"), "v"),
                    "__yv",
                    None,
                    entry("some", builder.use("__yv")),
                    entry(
                        "none", builder.module_builder.panic(builder.string("inarybay-dynamic: scan without a value"))
                    ),
                ),
            ),
            generator.assign("p_out", builder.use("__y"), False),
        ]
        return return_code(builder, snippet(builder, builder.sequence(*statements)))

    return builder.sequence(
        _port(builder, "p_out", "output"),
        *element_lets(builder, library, element),
        _net_type(builder, library, "rp", "et"),
        builder.let("sig", builder.field(kind_payload, "signature")),
        builder.let(
            "maxd",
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
        builder.use("g"),
        builder.field(kind_payload, "type"),
        lambda: snippet(builder, generator.value("fp")),
        lambda value: generator.assign("p_out", value, False),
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
                        "__v",
                        builder.call_method(
                            dynamic_call(
                                builder,
                                "int_from_bytes",
                                generator.value("p_in"),
                                builder.int_of(0),
                                lower_use(builder, "n"),
                                lower_use(builder, "big"),
                                lower_use(builder, "signed"),
                            ),
                            "wrap",
                            lower_use(builder, "ot"),
                        ),
                    ),
                    generator.assign("p_out", builder.use("__v"), False),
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
                    builder.let("__raw", _wrap_long(builder, generator.value("p_in"))),
                    builder.let(
                        "__v",
                        builder.call_method(
                            dynamic_call(builder, "sign_extend", raw, lower_use(builder, "n")) if signed else raw,
                            "wrap",
                            lower_use(builder, "ot"),
                        ),
                    ),
                    generator.assign("p_out", builder.use("__v"), False),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "p_in", "input"),
        _port(builder, "p_out", "output"),
        _net_type(builder, library, "p_out", "ot"),
        builder.let("big", builder.field(kind_payload, "big")),
        builder.let("signed", builder.field(kind_payload, "signed")),
        builder.match_of(
            library.first(builder.field(inarybay_call(builder, "net_of", builder.use("p_in")), "type")),
            "__it",
            library.panic(builder.string("int "), builder.use("nid"), builder.string(" input must be bytes or bits")),
            entry("bytes", builder.sequence(builder.let("n", builder.field(builder.use("__it"), "n")), bytes_code())),
            entry(
                "bits",
                builder.sequence(
                    builder.let("n", builder.field(builder.use("__it"), "n")),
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
            generator.value("p_in"),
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
                builder.sequence(builder.let("__v", value), generator.assign("p_out", builder.use("__v"), False)),
            ),
        )

    return builder.sequence(
        _port(builder, "p_in", "bytes"),
        _port(builder, "p_out", "output"),
        builder.let("big", builder.field(kind_payload, "big")),
        builder.match_of(
            library.first(builder.field(inarybay_call(builder, "net_of", builder.use("p_in")), "type")),
            "__it",
            library.panic(builder.string("float input must be 4 or 8 bytes")),
            entry(
                "bytes",
                builder.if_else(
                    builder.equal(builder.field(builder.use("__it"), "n"), builder.int_of(4)), code(4), code(8)
                ),
            ),
        ),
    )


def write_node(builder, library, top):
    generator = NodeGenerator(builder, library)
    state = generator.state
    kind_payload = builder.use("__k")
    nothing = return_code(builder, snippet(builder, builder.sequence()))
    element = first_element(builder)
    empty = library.new_list(library.ubyte_type())

    def nest_write(payload, writer):
        """Snippet statements: the element scope run into `writer` with its root taking `payload`."""
        return [
            *generator.nest_write_state("init"),
            generator.assign("rp", payload, True, state=builder.use("__st2"), scope_variable="elem"),
            generator.run("elem", writer, True),
        ]

    nested_writer = builder.use("__w2")
    new_nested_writer = builder.let("__w2", _new_writer(builder, library))
    arms = [
        (
            "dynamic_bytes",
            builder.sequence(
                _port(builder, "p_len", "len"),
                _port(builder, "p_out", "output"),
                *_length_lets(builder, library, "p_len"),
                with_length(
                    builder,
                    [
                        builder.let("__b", generator.value("p_out")),
                        _segment_set(builder, library, state, builder.use("__b")),
                    ],
                    _checked_length(builder, library, generator, "p_len", builder.field(builder.use("__b"), "len")),
                ),
            ),
        ),
        (
            "delimited_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("delim", builder.field(kind_payload, "delimiter")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        _segment_set(
                            builder,
                            library,
                            state,
                            dynamic_call(builder, "concat", generator.value("p_out"), lower_use(builder, "delim")),
                        ),
                    ),
                ),
            ),
        ),
        (
            "remaining_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                return_code(builder, snippet(builder, _segment_set(builder, library, state, generator.value("p_out")))),
            ),
        ),
        (
            "varint",
            builder.sequence(
                _port(builder, "p_out", "output"),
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
                                        builder, "zigzag_encode", _wrap_long(builder, generator.value("p_out"))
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
                                dynamic_call(builder, "varint_bytes", _wrap_long(builder, generator.value("p_out"))),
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
                _port(builder, "p_present", "present"),
                _port(builder, "p_out", "output"),
                *element_lets(builder, library, element),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.match_of(
                            generator.value("p_out"),
                            "__x",
                            None,
                            entry(
                                "some",
                                builder.sequence(
                                    new_nested_writer,
                                    *nest_write(builder.use("__x"), nested_writer),
                                    _segment_set(
                                        builder, library, state, builder.call_method_no_argument(nested_writer, "bytes")
                                    ),
                                    builder.let("__t", library.true()),
                                    generator.assign("p_present", builder.use("__t"), True),
                                ),
                            ),
                            entry(
                                "none",
                                builder.sequence(
                                    _segment_set(builder, library, state, empty),
                                    builder.let("__f", library.false()),
                                    generator.assign("p_present", builder.use("__f"), True),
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
                _port(builder, "p_len", "len"),
                _port(builder, "p_out", "output"),
                *element_lets(builder, library, element),
                *_length_lets(builder, library, "p_len"),
                with_length(
                    builder,
                    [
                        builder.let("__x", generator.value("p_out")),
                        new_nested_writer,
                        *nest_write(builder.use("__x"), nested_writer),
                        builder.let("__b", builder.call_method_no_argument(nested_writer, "bytes")),
                        _segment_set(builder, library, state, builder.use("__b")),
                    ],
                    _checked_length(builder, library, generator, "p_len", builder.field(builder.use("__b"), "len")),
                ),
            ),
        ),
        (
            "captured",
            builder.sequence(
                _port(builder, "p_bytes", "bytes"),
                _port(builder, "p_out", "output"),
                *element_lets(builder, library, element),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__x", generator.value("p_out")),
                            new_nested_writer,
                            *nest_write(builder.use("__x"), nested_writer),
                            builder.let("__b", builder.call_method_no_argument(nested_writer, "bytes")),
                            _segment_set(builder, library, state, builder.use("__b")),
                            generator.assign("p_bytes", builder.use("__b"), True),
                        ),
                    ),
                ),
            ),
        ),
        (
            "at",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *element_lets(builder, library, element),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__x", generator.value("p_out")),
                            new_nested_writer,
                            *nest_write(builder.use("__x"), nested_writer),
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
                _port(builder, "p_out", "output"),
                *element_lets(builder, library, element),
                builder.let("sig", builder.field(kind_payload, "signature")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__x", generator.value("p_out")),
                            new_nested_writer,
                            *nest_write(builder.use("__x"), nested_writer),
                            _segment_set(
                                builder,
                                library,
                                state,
                                dynamic_call(
                                    builder,
                                    "concat",
                                    lower_use(builder, "sig"),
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
                    "fn_write",
                    builder.call_method(builder.use("codec"), "pwrite", builder.field(kind_payload, "procedure")),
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
                builder.let("fn_write", builder.field(kind_payload, "write")),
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
                                    "__res", _function_call(builder, library, "write", "serial_write", nested_writer)
                                ),
                                _results(builder, library, builder.use("__res")),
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
                builder.let("fn_write", builder.field(kind_payload, "write")),
                builder.if_else(
                    library.empty(inarybay_call(builder, "inputs_of", builder.use("node"))),
                    return_code(builder, snippet(builder, _function_call(builder, library, "write", "custom_write"))),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                builder.let("__res", _function_call(builder, library, "write", "custom_write")),
                                _results(builder, library, builder.use("__res")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "derive",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("fn_code", builder.field(kind_payload, "code")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__v", _function_call(builder, library, "code", "derive")),
                            generator.assign("p_out", builder.use("__v"), True),
                        ),
                    ),
                ),
            ),
        ),
        (
            "computed",
            builder.sequence(
                builder.let("fn_compute", builder.field(kind_payload, "compute")),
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
                                builder.let("__res", _function_call(builder, library, "compute", "computed_compute")),
                                _results(builder, library, builder.use("__res")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "const_",
            builder.sequence(
                _port(builder, "p_in", "input"),
                _net_type(builder, library, "p_in", "it"),
                builder.let("tv", builder.field(kind_payload, "value")),
                builder.let("lit", _tag_literal(builder, library, "it")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__v", graft(builder, builder.use("lit"))),
                            generator.assign("p_in", builder.use("__v"), True),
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
                _port(builder, "p_in", "int"),
                _port(builder, "p_out", "output"),
                _net_type(builder, library, "p_in", "it"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__v",
                                builder.call_method(
                                    builder.if_else(generator.value("p_out"), _long(builder, 1), _long(builder, 0)),
                                    "wrap",
                                    lower_use(builder, "it"),
                                ),
                            ),
                            generator.assign("p_in", builder.use("__v"), True),
                        ),
                    ),
                ),
            ),
        ),
        ("float_", _write_float(builder, library, generator, kind_payload)),
        (
            "string_utf8",
            builder.sequence(
                _port(builder, "p_in", "bytes"),
                _port(builder, "p_out", "output"),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__b", dynamic_call(builder, "utf8", generator.value("p_out"))),
                            generator.assign("p_in", builder.use("__b"), True),
                        ),
                    ),
                ),
            ),
        ),
    ]
    cf_impl(
        builder,
        top,
        "gen_write_node",
        body(
            builder,
            *node_prelude(builder, library, "gen_write_node"),
            builder.match_of(builder.field(builder.use("node"), "kind"), "__k", nothing, *_kind_arms(builder, arms)),
        ),
    )


def _results(builder, library, result):
    """Snippet: a write function's result spread over the node's inputs."""
    return constant_call(
        builder,
        "gen_results",
        lower_use(builder, "codec"),
        lower_key(builder, "scope"),
        lower_key(builder, "node"),
        graft(builder, builder.use("st")),
        result,
    )


def _write_array(builder, library, generator, kind_payload, element, nest_write):
    state = generator.state
    nested_writer = builder.use("__w2")
    body_ = [
        builder.let("__w2", _new_writer(builder, library)),
        builder.foreach(builder.use("__xs"), "__x", builder.sequence(*nest_write(builder.use("__x"), nested_writer))),
        _segment_set(builder, library, state, builder.call_method_no_argument(nested_writer, "bytes")),
    ]
    return builder.sequence(
        _port(builder, "p_out", "output"),
        *element_lets(builder, library, element),
        builder.let("mode", builder.field(kind_payload, "mode")),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(0)),
            builder.sequence(
                _port(builder, "p_len", "len"),
                *_length_lets(builder, library, "p_len"),
                with_length(
                    builder,
                    [builder.let("__xs", generator.value("p_out")), *body_],
                    _checked_length(builder, library, generator, "p_len", builder.field(builder.use("__xs"), "len")),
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
                            builder.let("__xs", generator.value("p_out")),
                            builder.if_only(
                                builder.not_(
                                    builder.equal(
                                        builder.field(builder.use("__xs"), "len"), lower_use(builder, "count")
                                    )
                                ),
                                throw(
                                    builder,
                                    library,
                                    "count",
                                    [
                                        ("len", builder.field(builder.use("__xs"), "len")),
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
        return_code(builder, snippet(builder, builder.sequence(builder.let("__xs", generator.value("p_out")), *body_))),
    )


def _write_enum(builder, library, generator, kind_payload):
    state = generator.state
    nested_writer = builder.use("__w2")

    def arm(tag_statements):
        return builder.sequence(
            *generator.nest_write_state("init"),
            generator.assign("vrp", builder.use("__pl"), True, state=builder.use("__st2"), scope_variable="vs"),
            builder.let("__w2", _new_writer(builder, library)),
            generator.run("vs", nested_writer, True),
            _segment_set(builder, library, state, builder.call_method_no_argument(nested_writer, "bytes")),
            *tag_statements,
        )

    literal_tag = [
        builder.let("__tv", graft(builder, builder.use("lit"))),
        generator.assign("p_tag", builder.use("__tv"), True),
    ]

    def variant_scope_lets(variant_scope_expression):
        return [
            builder.let("vs", variant_scope_expression),
            builder.let(
                "init",
                snippet(
                    builder, constant_call(builder, "gen_init", lower_use(builder, "codec"), lower_key(builder, "vs"))
                ),
            ),
            builder.let("vrp", inarybay_call(builder, "root_port", builder.use("vs"))),
        ]

    def link(arm_expression):
        return library.set_at(
            builder.use("rest"),
            builder.int_of(0),
            snippet(
                builder,
                builder.module_builder.match_of(
                    generator.value("p_out"),
                    builder.string("__pl"),
                    [(lower_use(builder, "vname"), arm_expression)],
                    graft(builder, builder.use("tail")),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "p_tag", "tag"),
        _port(builder, "p_out", "output"),
        _net_type(builder, library, "p_tag", "tt"),
        builder.let("pst", builder.call_method(builder.use("codec"), "state", builder.use("scope"))),
        builder.let(
            "rest",
            library.new_list(
                builder.module_builder.types_code_value(),
                snippet(
                    builder,
                    builder.module_builder.panic(builder.string("inarybay-dynamic: an enum value of no variant")),
                ),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("node"), "default"),
            "d",
            builder.sequence(
                *variant_scope_lets(builder.field(builder.use("d"), "element")),
                builder.let(
                    "vname", builder.call_method_no_argument(builder.field(builder.use("d"), "variant"), "name")
                ),
                builder.let(
                    "p_dummy",
                    inarybay_call(
                        builder, "port_named", builder.field(builder.use("d"), "dummy"), builder.string("output")
                    ),
                ),
                builder.let("tail", library.first(builder.use("rest"))),
                link(
                    arm(
                        [
                            builder.let("__tv", generator.element_value("vs", "p_dummy")),
                            generator.assign("p_tag", builder.use("__tv"), True),
                        ]
                    )
                ),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("node"), "variants"),
            "vr",
            builder.sequence(
                builder.let(
                    "vname", builder.call_method_no_argument(builder.field(builder.use("vr"), "variant"), "name")
                ),
                builder.let("tv", builder.field(builder.use("vr"), "tag")),
                builder.let("lit", _tag_literal(builder, library, "tt")),
                builder.let("tail", library.first(builder.use("rest"))),
                builder.if_else(
                    library.empty(builder.field(builder.use("vr"), "element")),
                    link(
                        builder.sequence(
                            _segment_set(builder, library, state, library.new_list(library.ubyte_type())), *literal_tag
                        )
                    ),
                    builder.sequence(
                        *variant_scope_lets(library.first(builder.field(builder.use("vr"), "element"))),
                        link(arm(literal_tag)),
                    ),
                ),
            ),
        ),
        return_code(builder, library.first(builder.use("rest"))),
    )


def _write_object(builder, library, generator):
    return builder.sequence(
        _port(builder, "p_out", "output"),
        builder.let("codes", library.new_list(code_type(builder))),
        builder.foreach(
            builder.field(builder.use("node"), "fields"),
            "f",
            builder.sequence(
                builder.let("fp", builder.field(builder.use("f"), "port")),
                builder.let(
                    "fk",
                    key(builder, builder.call_method_no_argument(builder.field(builder.use("f"), "field"), "name")),
                ),
                push_code(
                    builder,
                    "codes",
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let(
                                "__fv", builder.module_builder.field(generator.value("p_out"), lower_use(builder, "fk"))
                            ),
                            generator.assign("fp", builder.use("__fv"), True),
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
                    builder.let("__v", _wrap_long(builder, generator.value("p_out"))),
                    builder.if_only(
                        builder.not_(
                            dynamic_call(
                                builder,
                                "fits",
                                builder.use("__v"),
                                builder.module_builder.operator_mul(lower_use(builder, "n"), builder.int_of(8)),
                                lower_use(builder, "signed"),
                            )
                        ),
                        throw(
                            builder,
                            library,
                            "range",
                            [
                                ("value", builder.use("__v")),
                                (
                                    "bits",
                                    builder.module_builder.operator_mul(lower_use(builder, "n"), builder.int_of(8)),
                                ),
                            ],
                        ),
                    ),
                    builder.let("__b", dynamic_call(builder, "zeros", lower_use(builder, "n"))),
                    dynamic_call(
                        builder,
                        "int_to_bytes",
                        builder.use("__b"),
                        builder.int_of(0),
                        lower_use(builder, "n"),
                        lower_use(builder, "big"),
                        builder.use("__v"),
                    ),
                    generator.assign("p_in", builder.use("__b"), True),
                ),
            ),
        )

    def bits_code():
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let("__v", _wrap_long(builder, generator.value("p_out"))),
                    builder.if_only(
                        builder.not_(
                            dynamic_call(
                                builder,
                                "fits",
                                builder.use("__v"),
                                lower_use(builder, "n"),
                                lower_use(builder, "signed"),
                            )
                        ),
                        throw(
                            builder,
                            library,
                            "range",
                            [("value", builder.use("__v")), ("bits", lower_use(builder, "n"))],
                        ),
                    ),
                    builder.let("__iv", builder.call_method(builder.use("__v"), "wrap", lower_use(builder, "it"))),
                    generator.assign("p_in", builder.use("__iv"), True),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "p_in", "input"),
        _port(builder, "p_out", "output"),
        _net_type(builder, library, "p_in", "it"),
        builder.let("big", builder.field(kind_payload, "big")),
        builder.let("signed", builder.field(kind_payload, "signed")),
        builder.match_of(
            library.first(builder.field(inarybay_call(builder, "net_of", builder.use("p_in")), "type")),
            "__it",
            library.panic(builder.string("int "), builder.use("nid"), builder.string(" input must be bytes or bits")),
            entry("bytes", builder.sequence(builder.let("n", builder.field(builder.use("__it"), "n")), bytes_code())),
            entry("bits", builder.sequence(builder.let("n", builder.field(builder.use("__it"), "n")), bits_code())),
        ),
    )


def _write_float(builder, library, generator, kind_payload):
    def code(width):
        bits = (
            _wrap_long(builder, dynamic_call(builder, "float_to_bits", generator.value("p_out")))
            if width == 4
            else dynamic_call(builder, "double_to_bits", generator.value("p_out"))
        )
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let("__bits", bits),
                    builder.let("__b", dynamic_call(builder, "zeros", builder.int_of(width))),
                    dynamic_call(
                        builder,
                        "int_to_bytes",
                        builder.use("__b"),
                        builder.int_of(0),
                        builder.int_of(width),
                        lower_use(builder, "big"),
                        builder.use("__bits"),
                    ),
                    generator.assign("p_in", builder.use("__b"), True),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "p_in", "bytes"),
        _port(builder, "p_out", "output"),
        builder.let("big", builder.field(kind_payload, "big")),
        builder.match_of(
            library.first(builder.field(inarybay_call(builder, "net_of", builder.use("p_in")), "type")),
            "__it",
            library.panic(builder.string("float input must be 4 or 8 bytes")),
            entry(
                "bytes",
                builder.if_else(
                    builder.equal(builder.field(builder.use("__it"), "n"), builder.int_of(4)), code(4), code(8)
                ),
            ),
        ),
    )


def stream_node(builder, library, top):
    generator = NodeGenerator(builder, library)
    io, state = generator.io, generator.state
    kind_payload = builder.use("__k")
    nothing = return_code(builder, snippet(builder, builder.sequence()))
    plain = return_code(
        builder,
        snippet(
            builder,
            builder.sequence(
                builder.let("__s", _segment_get(builder, library, state)),
                builder.call_method(io, "write", builder.use("__s")),
                _bump(builder, state, builder.field(builder.use("__s"), "len")),
            ),
        ),
    )
    fixups = builder.module_builder.field(graft(builder, builder.use("fst")), builder.string("fixups"))

    def fixup(end, position, bytes_):
        return builder.push(
            fixups,
            builder.module_builder.as_(
                builder.record(
                    entry("end", library.true() if end else library.false()),
                    entry("pos", position),
                    entry("bytes", bytes_),
                ),
                up(builder, builder.field(builder.use("fixup_r"), "type")),
            ),
        )

    stream_root_state = builder.let(
        "fst",
        library.call(
            "chain",
            builder.record(
                entry("xx", xx(builder)),
                entry("loc", loc(builder)),
                entry("from", builder.use("scope")),
                entry("to", inarybay_call(builder, "stream_root", builder.use("scope"))),
                entry("st", builder.use("st")),
            ),
        ),
    )
    region_error = throw(
        builder, library, "region", [("len", builder.field(builder.use("__s"), "len")), ("room", builder.use("__pos"))]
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
                builder.let("al", builder.field(kind_payload, "alignment")),
                builder.let("sh", builder.field(kind_payload, "shift")),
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
                _port(builder, "p_pos", "pos"),
                stream_root_state,
                builder.if_else(
                    builder.field(kind_payload, "end"),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                builder.let("__s", _segment_get(builder, library, state)),
                                builder.let("__pos", _wrap_int(builder, generator.value("p_pos"))),
                                builder.if_only(
                                    builder.module_builder.operator_gt(
                                        builder.field(builder.use("__s"), "len"), builder.use("__pos")
                                    ),
                                    region_error,
                                ),
                                fixup(True, builder.use("__pos"), builder.use("__s")),
                            ),
                        ),
                    ),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            builder.sequence(
                                builder.let("__s", _segment_get(builder, library, state)),
                                builder.let("__pos", _wrap_int(builder, generator.value("p_pos"))),
                                fixup(False, builder.use("__pos"), builder.use("__s")),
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
                    "maxd",
                    builder.call_method(
                        builder.field(kind_payload, "max_distance"), "wrap", builder.module_builder.types_int()
                    ),
                ),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__s", _segment_get(builder, library, state)),
                            builder.if_only(
                                builder.module_builder.operator_gt(
                                    builder.field(builder.use("__s"), "len"), lower_use(builder, "maxd")
                                ),
                                throw(
                                    builder,
                                    library,
                                    "region",
                                    [
                                        ("len", builder.field(builder.use("__s"), "len")),
                                        ("room", lower_use(builder, "maxd")),
                                    ],
                                ),
                            ),
                            fixup(True, builder.field(builder.use("__s"), "len"), builder.use("__s")),
                        ),
                    ),
                ),
            ),
        ),
    ]
    cf_impl(
        builder,
        top,
        "gen_stream_node",
        body(
            builder,
            *node_prelude(builder, library, "gen_stream_node"),
            builder.match_of(builder.field(builder.use("node"), "kind"), "__k", nothing, *_kind_arms(builder, arms)),
        ),
    )


def function_arguments(builder, library, top):
    """`gen_args((codec, scope, node, st, io, mode))`: the argument record of the node's function (see ARGUMENT_MODES):
    `{ctx, inputs, context}` and kin, `inputs`/`context` the value of a single port, a tuple of several, `()` for
    none; a procedure call's `{reader, offset, <params>}` or `{writer, value, <params>}`.
    `gen_results((codec, scope, node, st, res))`: a write function's result stored to the node's inputs (one value,
    or a tuple stored in the node's result slot first, each input then taking its element)."""
    constkey_type = builder.module_builder.types_constkey()
    state_use = builder.use("st")

    def put(name, code_value):
        return builder.call_method(
            builder.use("rf"),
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

    record_value = record_target(builder, builder.use("rf"))
    parameters = (
        builder.let(
            "proc",
            builder.match_of(
                builder.field(builder.use("node"), "kind"),
                "__ck",
                library.panic(builder.string("not a call node")),
                entry("call", builder.field(builder.use("__ck"), "procedure")),
            ),
        ),
        builder.foreach(
            builder.field(builder.use("proc"), "params"),
            "pp",
            builder.sequence(
                builder.let(
                    "cp",
                    inarybay_call(builder, "port_named", builder.use("node"), builder.field(builder.use("pp"), "name")),
                ),
                builder.call_method(
                    builder.use("rf"),
                    "put",
                    builder.tuple(
                        key(builder, builder.field(builder.use("pp"), "name")),
                        builder.eresult_ok(
                            builder.module_builder.types_code_value(),
                            snippet(
                                builder,
                                constant_call(
                                    builder,
                                    "gen_val",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    lower_key(builder, "cp"),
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
            "gen_val",
            lower_use(builder, "codec"),
            lower_key(builder, "scope"),
            lower_key(builder, "p_out"),
            graft(builder, state_use),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_args",
        body(
            builder,
            *arguments(
                builder,
                "gen_args",
                [
                    ("codec", codec_spec(builder)),
                    ("scope", "scope"),
                    ("node", "node"),
                    ("st", None),
                    ("io", None),
                    ("mode", "int"),
                ],
            ),
            builder.let("nid", builder.field(builder.use("node"), "id")),
            builder.let(
                "rf",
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
                            library.call("proc_args_type", builder.use("codec"), builder.use("proc"), library.true()),
                            record_value,
                        ),
                    ),
                ),
            ),
            mode(
                "call_write",
                put("writer", snippet(builder, io)),
                builder.let(
                    "p_out", inarybay_call(builder, "port_named", builder.use("node"), builder.string("output"))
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
                            library.call("proc_args_type", builder.use("codec"), builder.use("proc"), library.false()),
                            record_value,
                        ),
                    ),
                ),
            ),
            mode(
                "serial_read",
                put("ctx", context(False)),
                put("reader", snippet(builder, io)),
                put("inputs", inputs),
                put("context", contexts),
            ),
            mode(
                "serial_write",
                put("ctx", context(True)),
                put("writer", snippet(builder, io)),
                builder.let(
                    "p_out", inarybay_call(builder, "port_named", builder.use("node"), builder.string("output"))
                ),
                put("value", output_value),
                put("context", contexts),
            ),
            mode("custom_read", put("ctx", context(False)), put("inputs", inputs), put("context", contexts)),
            mode(
                "custom_write",
                put("ctx", context(True)),
                builder.let(
                    "p_out", inarybay_call(builder, "port_named", builder.use("node"), builder.string("output"))
                ),
                put("value", output_value),
                put("context", contexts),
            ),
            mode("derive", put("ctx", context(False)), put("context", contexts)),
            mode("check", put("ctx", context(False)), put("inputs", contexts)),
            mode("computed_check", put("ctx", context(False)), put("inputs", inputs), put("context", contexts)),
            mode("computed_compute", put("ctx", context(True)), put("context", contexts)),
            return_code(builder, record_value),
        ),
    )
    result = graft(builder, builder.use("res"))
    state = graft(builder, state_use)
    cf_impl(
        builder,
        top,
        "gen_results",
        body(
            builder,
            *arguments(
                builder,
                "gen_results",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("node", "node"), ("st", None), ("res", None)],
            ),
            builder.let("ins", inarybay_call(builder, "inputs_of", builder.use("node"))),
            builder.if_only(
                builder.equal(library.length(builder.use("ins")), builder.int_of(1)),
                builder.sequence(
                    builder.let("p0", library.first(builder.use("ins"))),
                    return_code(
                        builder,
                        snippet(
                            builder,
                            constant_call(
                                builder,
                                "gen_assign",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                lower_key(builder, "p0"),
                                state,
                                result,
                                builder.boolean(True),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("rk", library.call("slot_key", builder.string("r"), builder.field(builder.use("node"), "uid"))),
            builder.let(
                "rt",
                builder.call_method(
                    builder.use("codec"), "slot_type", builder.tuple(builder.use("scope"), builder.use("rk"))
                ),
            ),
            builder.let("codes", library.new_list(code_type(builder))),
            push_code(
                builder,
                "codes",
                snippet(builder, cell_set(builder, state, lower_use(builder, "rk"), result)),
            ),
            builder.let("i", builder.int_of(0)),
            builder.foreach(
                builder.use("ins"),
                "pi",
                builder.sequence(
                    builder.let(
                        "ik",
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
                                    "__r",
                                    builder.module_builder.field(
                                        cell_get(builder, state, lower_use(builder, "rk")), lower_use(builder, "ik")
                                    ),
                                ),
                                constant_call(
                                    builder,
                                    "gen_assign",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    lower_key(builder, "pi"),
                                    state,
                                    builder.use("__r"),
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
