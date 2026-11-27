"""inarybay_llvm.atz, part three: each node's code, `generate_node((codec, scope, node, pass))` (the pass reading,
writing's value phase or its stream phase), and the argument records of a node's function (`generate_arguments`) and the
spreading of a writing function's result over the node's inputs (`generate_results`, `generate_spread`). See
inarybay_llvm.py for the module's description.

Reading, a node's code reads the input at `__position` (the region ends at `__end`; `__root_base` is where the stream
root's region starts, `__tail` how far before its end a positioned region reached, where the root is isolated); writing,
the value phase makes each serial node's segment (or nothing, when the stream phase writes the value itself) and the
stream phase appends the segments to `__output` (regions placed at a position go to the stream root's fixups,
`__fixups`). A written value is bound only as a borrow (cast to its borrow type): the in-place use of an owned field or
element is not bindable.
"""

from ..source_builder import entry
from ..target_builder import (
    and_bool,
    aspect_interface,
    is_equal,
    variant_is,
    argument,
    interface_call,
    body,
    code_type,
    composite_parts,
    const_eval_in,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_has_value,
    code_value_value_type,
    code_value_value,
    fail_error,
    function_definition,
    function_fails,
    function_implementation,
    graft,
    host_call_record,
    key_string,
    loc,
    aspect_lookup,
    must_ok,
    record_target,
    set_function,
    type_description,
    unwrap_code_value_method,
    value_type,
    xx,
)
from . import gen
from .gen import constant_function_implementation, modes_any
from .inarybay_snippets import (
    constant_call,
    snippet,
    arguments,
    inarybay_field,
    inarybay_call,
    key,
    lower_use,
    key_let,
    keyed_let,
    lower_bound_key,
    lower_key,
    object_read,
    push_code,
    code_snippet,
    return_code,
    sequence_codes,
    up,
    with_length,
)
from .inarybay_llvm_codec import (
    READ,
    WRITE,
    llvm_binding,
    module_binding,
    dynamic_call,
    assign_does,
    bytes_lets,
    bytes_new,
    copy_bytes,
    field,
    i32,
    is_byte_vec,
    position,
    root_key,
    slot_key,
    state,
    state_key,
    stop_key,
    taken,
    throw,
    themodel_ref,
    themodel_llvm_call,
    trap,
    usize,
    wrap,
)
from .inarybay_llvm_helpers import FIXUP_HEADER_SIZE

# generate_arguments modes: what the node's function is called for
# The argument modes whose fields are lent (`__write`), and those with a node context and contexts (`check` takes
# its contexts as its inputs).
WRITE_MODES = ("serial_write", "custom_write", "derive_write", "computed_compute")
CONTEXT_MODES = (
    "serial_read",
    "serial_write",
    "custom_read",
    "custom_write",
    "derive",
    "derive_write",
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
    "derive_write": 10,
}


def tag_key(builder, uid):
    """The name of the binding an enum's default variant reads its tag from, by the tag node's uid (host)."""
    return key(
        builder,
        builder.concatenate(
            builder.string("__inarybay_tag"),
            builder.call(builder.eval_builtin("constkey_canonical"), key(builder, uid)),
        ),
    )


def _true(builder):
    return builder.module_builder.as_(builder.boolean(True), module_binding(builder, "type_i1"))


def _false(builder):
    return builder.module_builder.as_(builder.boolean(False), module_binding(builder, "type_i1"))


def _host_boolean(builder, value):
    """A host boolean."""
    return builder.module_builder.as_(builder.boolean(value), builder.module_builder.types_bool())


def _port(builder, binding, name):
    return keyed_let(builder, binding, inarybay_call(builder, "port_named", builder.use("node"), builder.string(name)))


def _port_value(builder, port_binding, write):
    return constant_call(
        builder,
        "generate_value",
        lower_use(builder, "codec"),
        lower_bound_key(builder, "scope"),
        lower_bound_key(builder, port_binding),
        builder.boolean(bool(write)),
    )


def _port_value_lent(builder, port_binding, ref_binding):
    """Writing: the port's value lent as the type the host local `ref_binding` holds (`_lend_lets`)."""
    return builder.module_builder.as_(_port_value(builder, port_binding, True), lower_use(builder, ref_binding))


def _port_take(builder, port_binding, port_key=None):
    """Snippet: the port's value taken; `port_key` the snippet's key of a port bound without one (`_port`)."""
    return constant_call(
        builder,
        "generate_take",
        lower_use(builder, "codec"),
        lower_bound_key(builder, "scope"),
        lower_bound_key(builder, port_binding) if port_key is None else port_key,
    )


def _port_assign(builder, port_binding, value, write, port_key=None):
    """Snippet: `value` assigned to the port in the pass; `port_key` the snippet's key of a port bound without one
    (`_port`)."""
    return constant_call(
        builder,
        "generate_assign",
        lower_use(builder, "codec"),
        lower_bound_key(builder, "scope"),
        lower_bound_key(builder, port_binding) if port_key is None else port_key,
        value,
        builder.boolean(bool(write)),
    )


def _type_lets(builder, port_binding, bind):
    """Host lets: the type of the port's net's value as `bind`, its ref as `bind_ref`."""
    return [
        builder.let(bind + "_net", inarybay_call(builder, "net_of", builder.use(port_binding))),
        builder.let(
            bind + "_ref",
            inarybay_call(builder, "net_type_ref", builder.use(bind + "_net")),
        ),
        builder.let(
            bind,
            builder.call_method_no_argument(
                builder.call_method(builder.use("codec"), "information", builder.use(bind + "_net")), "type"
            ),
        ),
    ]


def _lend_lets(builder, port_binding, bind):
    """Host lets: `_type_lets`, and the type the port's value is lent as (`bind_b`: the net's `lent`, one type per net:
    inarybay_llvm_gen.build)."""
    return [
        *_type_lets(builder, port_binding, bind),
        builder.let(
            bind + "_lent",
            builder.call_method_no_argument(
                builder.call_method(builder.use("codec"), "information", builder.use(bind + "_net")), "lent"
            ),
        ),
    ]


def _length_lets(builder, port_binding):
    """Host lets for a length port: its assignment `length_assign_mode`, its int's type `int_type`, `int_signed` and
    `int_bits`, and `int_value_bits`, the bits a value of it has (its width less the sign bit when signed)."""
    panic = builder.module_builder.panic(builder.string("inarybay_llvm: a length that is not an integer"))
    return [
        builder.let(
            "length_assign_mode",
            inarybay_call(builder, "assign_mode", builder.use(port_binding), _host_boolean(builder, True)),
        ),
        *_int_lets(builder, port_binding, panic),
    ]


def _int_lets(builder, port_binding, panic):
    """Host lets for an int port (`panic` when it is not an int): its type `int_type`, `int_signed`, `int_bits` and
    `int_value_bits` (the bits a value of it has: its width less the sign bit when signed)."""
    view = builder.call_method_no_argument(builder.use("int_type_ref"), "view")
    return [
        *_type_lets(builder, port_binding, "int_type"),
        builder.let(
            "int_signed",
            builder.match_of(
                view, "__literal_int", panic, entry("int", builder.field(builder.use("__literal_int"), "signed"))
            ),
        ),
        builder.let(
            "int_bits",
            builder.match_of(
                view, "__literal_int", panic, entry("int", builder.field(builder.use("__literal_int"), "bits"))
            ),
        ),
        builder.let(
            "int_value_bits",
            builder.if_else(
                builder.use("int_signed"),
                builder.module_builder.operator_sub(builder.use("int_bits"), builder.int_of(1)),
                builder.use("int_bits"),
            ),
        ),
    ]


def _checked_length(builder, length_expr):
    """Snippet statements assigning the length `length_expr` (a usize) to the port `port_length` (`_length_lets` bound):
    the one conversion of a length to a length field, a range error when it does not fit the port's integer (its
    `int_value_bits`; the wrap of a usize to u64 widens on every triple, so it is exact)."""
    return [
        builder.let("__length", wrap(builder, length_expr, module_binding(builder, "type_u64"))),
        builder.if_only(
            builder.not_(
                dynamic_call(
                    builder,
                    "inarybay_fits_unsigned",
                    builder.use("__length"),
                    i32(builder, lower_use(builder, "int_value_bits")),
                )
            ),
            throw(
                builder,
                "range",
                [
                    ("value", wrap(builder, builder.use("__length"), module_binding(builder, "type_i64"))),
                    ("bits", i32(builder, lower_use(builder, "int_bits"))),
                ],
            ),
        ),
        builder.let("__lent_view", wrap(builder, builder.use("__length"), lower_use(builder, "int_type"))),
        _port_assign(builder, "port_length", builder.use("__lent_view"), True),
    ]


def _eof_check(builder, length_expr):
    """Snippet: an eof error when fewer than `length_expr` (a usize binding or constant: `_count`) bytes remain in the
    region."""
    return builder.if_only(
        builder.module_builder.operator_lt(
            builder.module_builder.operator_sub(builder.use("__end"), builder.use("__position")), length_expr
        ),
        throw(builder, "eof", [("needed", length_expr)], builder.use("__position")),
    )


def _count_lets(builder, count_binding, value, port_binding, write=False):
    """Host lets: `count_binding`, the code of the count or position `value` (an integer read from the input, yielded by
    a node function or, `write`, the value of a position field written) as a usize, grafted where it is used: the one
    conversion of a count field to a usize. The int port `port_binding` (None: a node function's count, its width not
    the codec's) unsigned of at most 32 bits widens losslessly on every triple (`as`); any other is checked: a
    `range` error (`bits` usize's width) unless it is 0 or more and fits a usize (and an i64), so no count is
    negative or wrapped where it is used (reading, at `__position`)."""
    checked = snippet(builder, _checked_count(builder, value, write))
    if port_binding is None:
        return [builder.let(count_binding, checked)]
    panic = builder.module_builder.panic(builder.string("inarybay_llvm: a count that is not an integer"))
    widens = and_bool(
        builder,
        builder.not_(builder.use("int_signed")),
        builder.module_builder.operator_le(builder.use("int_bits"), builder.int_of(32)),
    )
    return [
        *_int_lets(builder, port_binding, panic),
        builder.let(count_binding, builder.if_else(widens, snippet(builder, usize(builder, value)), checked)),
    ]


def _length_count(builder):
    """Host let: `__count_number`, the code of the length port `port_length`'s value as a checked usize (the constant
    function `generate_count`, `_count_lets`)."""
    return builder.let(
        "__count_number",
        snippet(
            builder,
            constant_call(
                builder,
                "generate_count",
                lower_use(builder, "codec"),
                lower_bound_key(builder, "scope"),
                lower_bound_key(builder, "node"),
                lower_bound_key(builder, "port_length"),
            ),
        ),
    )


def _node_id_let(builder):
    """Host let: `node_id`, the C string dependency of the node's id (`throw`)."""
    return builder.let(
        "node_id",
        builder.call_method(builder.use("codec"), "id_by", key(builder, builder.field(builder.use("node"), "uid"))),
    )


def count_function(builder, top):
    """`generate_count((codec, scope, node, port_length))`: the code of a length port's value as a usize, checked
    (`_count_lets`), where a count is read."""
    constant_function_implementation(
        builder,
        top,
        "generate_count",
        body(
            builder,
            *arguments(
                builder,
                "generate_count",
                [("codec", "codec"), ("scope", "scope"), ("node", "node"), ("port_length", "port")],
            ),
            _node_id_let(builder),
            *_count_lets(builder, "__count_number", _port_value(builder, "port_length", False), "port_length"),
            return_code(builder, builder.use("__count_number")),
        ),
    )


def _checked_count(builder, value, write):
    """Snippet: the count `value` as a usize, checked (`_count_lets`)."""
    count_value = builder.use("__count_wide")
    bits = i32(builder, module_binding(builder, "usize_bits"))
    return _valued(
        builder,
        "__count",
        builder.let("__count_wide", wrap(builder, value, module_binding(builder, "type_i64"))),
        builder.if_only(
            builder.not_(
                builder.if_else(
                    builder.module_builder.operator_lt(count_value, builder.number(0)),
                    _false(builder),
                    dynamic_call(
                        builder,
                        "inarybay_fits_unsigned",
                        wrap(builder, count_value, module_binding(builder, "type_u64")),
                        bits,
                    ),
                )
            ),
            throw(
                builder, "range", [("value", count_value), ("bits", bits)], None if write else builder.use("__position")
            ),
        ),
        wrap(builder, count_value, module_binding(builder, "type_usize")),
    )


def _count(builder, bind, count_binding):
    """Snippet: `bind` (a usize) bound to the count `_count_lets` made as `count_binding`."""
    return builder.let(bind, graft(builder, builder.use(count_binding)))


def _advance(builder, length_expr):
    return builder.module_builder.set(
        builder.use("__position"), builder.module_builder.operator_add(builder.use("__position"), length_expr)
    )


def _here(builder):
    return builder.module_builder.operator_add(builder.use("__data"), builder.use("__position"))


def _segment_append(builder, value):
    """Snippet: the bytes of `value` (a byte vec) appended to the node's segment (a field of the writing state, empty
    until then)."""
    return builder.call(
        builder.field(field(builder, state(builder), "segment_slot_key"), "extend"),
        builder.call(builder.field(value, "slice"), builder.tuple()),
    )


def _segment_stream(builder):
    """Snippet: the node's segment appended to the scope's output."""
    return _extend(builder, field(builder, state(builder), "segment_slot_key"))


def _extend(builder, value):
    """Snippet: the bytes of the byte vec `value` (a borrow or a binding) appended to the scope's output."""
    return builder.call(
        builder.field(builder.use("__output"), "extend"), builder.call(builder.field(value, "slice"), builder.tuple())
    )


def _run(builder, element_binding, write):
    """Snippet: the nested scope `element_binding` run: its block's value (reading: its root; writing: its buffer)."""
    return constant_call(
        builder,
        "generate_scope",
        lower_use(builder, "codec"),
        lower_bound_key(builder, element_binding),
        builder.boolean(bool(write)),
    )


def _root_port(builder, element_binding, port_binding):
    """Host, writing: the nested scope's root is the value of the port `port_binding` of the node's scope (codec
    `root_origins`)."""
    return builder.call_method(
        builder.call_method_no_argument(builder.use("codec"), "root_origins"),
        "put",
        builder.tuple(
            key(builder, builder.field(builder.use(element_binding + "_root_net"), "uid")),
            builder.list_new(
                builder.module_builder.types_constkey(), builder.use("scope_key"), builder.use(port_binding + "_key")
            ),
        ),
    )


def _box_has(builder, net_expr):
    """Host: whether a holder of the net's value stores it as a box (codec `boxes`: the graph boxes its named type)."""
    return builder.call_method(
        builder.call_method_no_argument(builder.use("codec"), "boxes"),
        "has",
        key(builder, builder.field(net_expr, "uid")),
    )


def _boxed(builder, net_expr, value):
    """Snippet: the value `value` of the net (the type itself) moved into a fresh box (themodel_llvm `box`), as its
    holder stores it; the net's handle and the graph lowered in."""
    uid_key = key(builder, builder.field(net_expr, "uid"))
    return builder.call(
        up(builder, builder.field(builder.use("themodel_llvm"), "box")),
        builder.tuple(
            builder.lower(builder.call_method_no_argument(builder.use("codec"), "graph")),
            builder.lower(
                builder.call_method(builder.call_method_no_argument(builder.use("codec"), "boxes"), "get", uid_key)
            ),
            value,
        ),
    )


def _unboxed(builder, net_expr, value):
    """Snippet: the value a holder stores as the box `value` (the net's), in place: the box's element as the one type
    the net's value is lent as (its net information's `lent`: a borrow of it when it drops), which a payload binding
    holds.
    """
    lent = builder.call_method_no_argument(builder.call_method(builder.use("codec"), "information", net_expr), "lent")
    return builder.module_builder.as_(builder.call(builder.field(value, "get"), builder.tuple()), builder.lower(lent))


def _element_lets(builder, element_expr, binding="element", root_key_bound=False):
    """Host lets: the nested scope `binding` (and its key), its root port `binding_root_port` and net
    `binding_root_net`, with `root_key_bound` its root's binding name `binding_root_key` (writing, a match binds the
    payload by it), its root's ref `binding_ref` and type `binding_type`."""
    root_key_lets = (
        [
            builder.let(
                binding + "_root_key", root_key(builder, builder.field(builder.use(binding + "_root_net"), "uid"))
            )
        ]
        if root_key_bound
        else []
    )
    return [
        *keyed_let(builder, binding, element_expr),
        builder.let(binding + "_root_port", inarybay_call(builder, "root_port", builder.use(binding))),
        builder.let(binding + "_root_net", inarybay_call(builder, "net_of", builder.use(binding + "_root_port"))),
        *root_key_lets,
        builder.let(
            binding + "_ref",
            inarybay_call(builder, "net_type_ref", builder.use(binding + "_root_net")),
        ),
        builder.let(
            binding + "_type",
            builder.call_method_no_argument(
                builder.call_method(builder.use("codec"), "information", builder.use(binding + "_root_net")), "type"
            ),
        ),
    ]


def _first_element(builder):
    return builder.call_method(builder.field(builder.use("node"), "element"), "get", builder.int_of(0))


def _information(builder, name, ref_expr, bind):
    """Host let: themodel_llvm's `name` information (`list_of`, `option_of`) of `ref_expr` as `bind`."""
    return builder.let(
        bind,
        themodel_llvm_call(
            builder,
            name,
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("graph", builder.use("codec_graph")),
            entry("ref", ref_expr),
        ),
    )


def _make(builder, payload):
    """In a snippet: the union value of the variant `variant_handle` over `payload` (themodel_llvm's `make`)."""
    return builder.call(
        up(builder, builder.field(builder.use("themodel_llvm"), "make")),
        builder.tuple(lower_use(builder, "codec_graph"), lower_use(builder, "variant_handle"), payload),
    )


def _valued(builder, label, *statements):
    """A block yielding its last element (an `if` or `match` arm: a sequence ending in a value yields nothing)."""
    return builder.module_builder.labeled(
        label, builder.sequence(*statements[:-1], builder.module_builder.return_to(label, statements[-1]))
    )


def literal_lets(builder, which):
    """Host lets (`node`, `codec` bound): `literal_pointer`, the data dependency (a constant byte array of the module)
    holding a literal of the node: its own (`which` -1: a delimiter, a signature, a constant's text or bytes) or the tag
    of its variant `which` (an enum's), one dependency per literal of the codec (`codec.lits`, by the node and the
    index); `literal_length`, its length (`literal_dependency`, a function of its own: inlined at every literal site it
    made `generate_node`'s body too large for one JVM method). Generated code reads it in place (`literal_pointer`,
    `literal_length`): no literal is built at run time."""
    return [
        builder.let(
            "__lend",
            builder.call(
                builder.lower(builder.use("literal_dependency")),
                builder.tuple(builder.use("codec"), builder.use("node"), which),
            ),
        ),
        builder.let("literal_pointer", builder.module_builder.field(builder.use("__lend"), builder.number(0))),
        builder.let("literal_length", builder.module_builder.field(builder.use("__lend"), builder.number(1))),
    ]


def literal_function(builder, top):
    """`literal_dependency((codec, node, which))`: the data dependency holding the node's literal `which` (literal_lets)
    and its length, made once per literal of the codec (`codec.lits`)."""
    ubyte_type = builder.module_builder.builtin("types", "ubyte")

    def canonical(uid):
        return builder.call(builder.eval_builtin("constkey_canonical"), key(builder, uid))

    literals = builder.call_method_no_argument(builder.use("codec"), "literals")

    def constant_value_bytes(constant_value):
        return builder.match_of(
            constant_value,
            "__literal_constant",
            builder.module_builder.panic(builder.string("inarybay_llvm: a literal that is not text or bytes")),
            entry(
                "str",
                builder.foreach(
                    builder.call(
                        builder.module_builder.eval_str_utf8(),
                        builder.field(builder.use("__literal_constant"), "value"),
                    ),
                    "__string_byte",
                    builder.push(
                        builder.field(builder.use("literal"), "value"),
                        builder.call_method(builder.use("__string_byte"), "wrap", ubyte_type),
                    ),
                ),
            ),
            entry(
                "bytes",
                builder.module_builder.set(
                    builder.field(builder.use("literal"), "value"),
                    builder.field(builder.use("__literal_constant"), "value"),
                ),
            ),
        )

    set_function(
        builder,
        top,
        "inarybay_llvm",
        "literal_dependency",
        builder.tuple(
            builder.field(builder.use("codec"), "type"),
            inarybay_field(builder, "types", "node"),
            builder.module_builder.types_int(),
        ),
        builder.tuple(builder.module_builder.eval_value(), builder.module_builder.types_int()),
        builder.sequence(
            builder.let("codec", builder.module_builder.field(builder.use("arg"), builder.number(0))),
            builder.let("node", builder.module_builder.field(builder.use("arg"), builder.number(1))),
            builder.let("literal", builder.record(entry("value", builder.list_new(ubyte_type)))),
            builder.let("literal_width", builder.module_builder.field(builder.use("arg"), builder.number(2))),
            builder.if_else(
                builder.module_builder.operator_lt(builder.use("literal_width"), builder.int_of(0)),
                builder.match_of(
                    builder.field(builder.use("node"), "kind"),
                    "__literal_kind",
                    builder.module_builder.panic(builder.string("inarybay_llvm: a node without a literal")),
                    entry(
                        "delimited_bytes",
                        builder.module_builder.set(
                            builder.field(builder.use("literal"), "value"),
                            builder.field(builder.use("__literal_kind"), "delimiter"),
                        ),
                    ),
                    entry(
                        "scan_back",
                        builder.module_builder.set(
                            builder.field(builder.use("literal"), "value"),
                            builder.field(builder.use("__literal_kind"), "signature"),
                        ),
                    ),
                    entry("const_", constant_value_bytes(builder.field(builder.use("__literal_kind"), "value"))),
                ),
                constant_value_bytes(
                    builder.field(
                        builder.call_method(
                            builder.field(builder.use("node"), "variants"), "get", builder.use("literal_width")
                        ),
                        "tag",
                    )
                ),
            ),
            builder.let("literal_length", builder.field(builder.field(builder.use("literal"), "value"), "len")),
            builder.let(
                "literal_key",
                key(
                    builder,
                    builder.concatenate(
                        builder.string("literal"),
                        canonical(builder.field(builder.use("node"), "uid")),
                        builder.string("/"),
                        builder.call_method_no_argument(builder.use("literal_width"), "to_string"),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.call_method(literals, "has", builder.use("literal_key"))),
                builder.sequence(
                    builder.let("literal_values", builder.list_new(builder.module_builder.types_int())),
                    builder.foreach(
                        builder.field(builder.use("literal"), "value"),
                        "__literal_byte",
                        builder.push(
                            builder.use("literal_values"),
                            builder.call_method(
                                builder.use("__literal_byte"), "wrap", builder.module_builder.types_int()
                            ),
                        ),
                    ),
                    builder.call_method(
                        literals,
                        "put",
                        builder.tuple(
                            builder.use("literal_key"),
                            builder.call(
                                builder.lower(builder.field(builder.use("lib"), "data_dependency")),
                                builder.record(
                                    entry(
                                        "name",
                                        builder.concatenate(
                                            builder.string("inarybay_literal_"),
                                            builder.field(builder.use("node"), "id"),
                                        ),
                                    ),
                                    entry("element", builder.lower(builder.use("type_u8"))),
                                    entry("values", builder.use("literal_values")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.tuple(
                    builder.call_method(literals, "get", builder.use("literal_key")), builder.use("literal_length")
                )
            ),
        ),
    )


def by_constant_value(builder, constant_value, build):
    """`gen.by_constant_value` here: text and bytes are both the literal `literal_lets` binds (one arm)."""
    return gen.by_constant_value(builder, constant_value, build, literals_alike=True)


def _literals(builder, kind, which):
    """Host lets of the constant's literal (`literal_lets`) when its kind holds one (text or bytes)."""
    return literal_lets(builder, which) if kind in ("str", "bytes") else []


def literal_pointer(builder):
    """Snippet: the pointer to the literal's bytes (`literal_lets` bound)."""
    return builder.call(lower_use(builder, "literal_pointer"), builder.tuple())


def literal_length(builder):
    """Snippet: the literal's length, a usize (`literal_lets` bound)."""
    return usize(builder, lower_use(builder, "literal_length"))


def _append(builder, destination, pointer, length):
    """Snippet statements appending the `length` bytes at `pointer` to the byte vec `destination` (a place)."""
    return [
        builder.let("__append_offset", builder.field(destination, "len")),
        builder.call(
            builder.field(destination, "zeroed"),
            builder.module_builder.operator_add(builder.use("__append_offset"), length),
        ),
        dynamic_call(
            builder,
            "inarybay_copy",
            builder.module_builder.operator_add(
                builder.module_builder.field(destination, module_binding(builder, "vec_data_key")),
                builder.use("__append_offset"),
            ),
            pointer,
            length,
        ),
    ]


def _constant_condition(builder, kind, value):
    """Snippet: whether `value` (a snippet expression of the constant's type: a byte vec for text and bytes) equals
    the constant (`constant_payload` host local; text and bytes: the literal `literal_lets` bound)."""
    if kind == "int":
        return builder.equal(
            wrap(builder, value, module_binding(builder, "type_i64")),
            builder.module_builder.as_(lower_use(builder, "constant_payload"), module_binding(builder, "type_i64")),
        )
    if kind == "bool":
        return builder.equal(
            value,
            builder.module_builder.as_(lower_use(builder, "constant_payload"), module_binding(builder, "type_i1")),
        )
    return _valued(
        builder,
        "__copy_code",
        builder.let("__compared_bytes", value),
        dynamic_call(
            builder,
            "inarybay_bytes_equal",
            builder.module_builder.field(builder.use("__compared_bytes"), module_binding(builder, "vec_data_key")),
            builder.field(builder.use("__compared_bytes"), "len"),
            literal_pointer(builder),
            literal_length(builder),
        ),
    )


def _constant_value(builder, kind, type_binding):
    """Snippet: the constant as a value of the type bound as `type_binding` (text and bytes: a new owned byte vec, a
    copy of the literal `literal_lets` bound: the value is stored)."""
    if kind == "int":
        return builder.module_builder.as_(lower_use(builder, "constant_payload"), lower_use(builder, type_binding))
    if kind == "bool":
        return builder.module_builder.as_(lower_use(builder, "constant_payload"), module_binding(builder, "type_i1"))
    return _valued(
        builder,
        "__copied",
        *copy_bytes(builder, "__copied_bytes", literal_pointer(builder), literal_length(builder)),
        taken(builder, builder.use("__copied_bytes"), "bytes_type"),
    )


def _loop(builder, label, condition, *statements):
    """In a snippet: `statements` while `condition` holds, in a block labeled `label`."""
    return builder.module_builder.labeled(
        label,
        builder.foreach(
            llvm_binding(builder, "loop"),
            "_",
            builder.sequence(
                builder.if_only(builder.not_(condition), builder.module_builder.return_label(label)), *statements
            ),
        ),
    )


def _host_loop(builder, label, condition, *statements):
    return builder.module_builder.labeled(
        label,
        builder.module_builder.loop(
            builder.sequence(
                builder.if_only(builder.not_(condition), builder.module_builder.return_label(label)), *statements
            )
        ),
    )


def node_function_eval(builder, top):
    """The host function `node_function{xx, loc, fn, fa}` (failing; declared and defined here, before the bodies
    lowering it): the code value of a node function `fn` (the schema's `value`: a staged body, a `types.expr`,
    inarybay_llvm_functions; anything else is a compile error) applied to the code value `function_arguments` of its
    argument record. The body is evaluated in a scope nested in the generator's where each field of the record is bound
    under its key through its type's bind aspect (as `eval.scope_with`: pushed on the generator's scope, so the body's
    branches fork and merge every live binding together and the tracker's generations stay one chain; a field that is
    the constant `()`, the `context` or `inputs` of a node without ports, binds as an empty composite); the result's
    code is the record's, the bindings', the body's and the bindings' drops (a lent value's borrow is released) in
    order, its value the body's (none for a statement body)."""
    constkey_type = builder.module_builder.types_constkey()
    code_value_type = builder.module_builder.types_code_value()
    function_definition(
        builder,
        top,
        "inarybay_llvm",
        "node_function",
        builder.record(
            entry("xx", builder.types_expr_context()),
            entry("loc", builder.types_loc()),
            entry("fn", builder.module_builder.eval_value()),
            entry("function_arguments", code_value_type),
        ),
        code_value_type,
    )
    function_fails(builder, "node_function")
    function_implementation(
        builder,
        top,
        "node_function",
        body(
            builder,
            builder.let(
                "function_dynamic_aspect",
                aspect_lookup(
                    builder,
                    xx(builder),
                    value_type(builder, argument(builder, "fn")),
                    aspect_interface(builder, "const_dynamic"),
                ),
            ),
            builder.if_only(
                builder.not_(
                    and_bool(
                        builder,
                        builder.field(builder.use("function_dynamic_aspect"), "is_some"),
                        is_equal(
                            builder,
                            xx(builder),
                            builder.module_builder.types_expr(),
                            interface_call(
                                builder,
                                aspect_interface(builder, "const_dynamic"),
                                "dynamic_form",
                                builder.field(builder.use("function_dynamic_aspect"), "value"),
                                xx(builder),
                            ),
                        ),
                    )
                ),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("node function: the schema's function must be a staged body (types.expr), not "),
                        type_description(builder, value_type(builder, argument(builder, "fn"))),
                    ),
                ),
            ),
            builder.let("function_cell", builder.call(builder.eval_builtin("expr_cell"), argument(builder, "fn"))),
            builder.let("parts", composite_parts(builder, argument(builder, "function_arguments"), "record")),
            builder.let("entries", builder.map_new(constkey_type, builder.module_builder.eval_binding())),
            builder.let(
                "codes",
                builder.list_new(code_type(builder), code_value_code(builder, argument(builder, "function_arguments"))),
            ),
            builder.foreach(
                builder.use("parts"),
                "part",
                builder.sequence(
                    builder.let("part_code_value", must_ok(builder, builder.field(builder.use("part"), "value"))),
                    builder.let(
                        "part_bind_aspect",
                        aspect_lookup(
                            builder,
                            xx(builder),
                            code_value_value_type(builder, builder.use("part_code_value")),
                            builder.module_builder.eval_aspect_bind(),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("part_bind_aspect"), "is_some")),
                        fail_error(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("node function: the argument "),
                                key_string(builder, builder.field(builder.use("part"), "key")),
                                builder.string(" cannot be bound: "),
                                type_description(
                                    builder, code_value_value_type(builder, builder.use("part_code_value"))
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "bind_result",
                        must_ok(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_bind(),
                                "bind",
                                builder.field(builder.use("part_bind_aspect"), "value"),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("cv", builder.use("part_code_value")),
                                ),
                            ),
                        ),
                    ),
                    builder.push(builder.use("codes"), builder.field(builder.use("bind_result"), "code")),
                    builder.call_method(
                        builder.use("entries"),
                        "put",
                        builder.tuple(
                            builder.field(builder.use("part"), "key"),
                            builder.field(builder.use("bind_result"), "binding"),
                        ),
                    ),
                ),
            ),
            # the body runs in the generator's own scope with the arguments pushed, then dropped and popped
            # (`eval.scope_with`: forks and merges inside the body move every binding of the scope together, so
            # the tracker's generations stay one chain; a lent value's borrow ends with its binding)
            builder.let(
                "scope_result",
                must_ok(
                    builder,
                    builder.call(
                        builder.eval_builtin("scope_with"),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("entries", builder.use("entries")),
                            entry("staged", builder.use("function_cell")),
                        ),
                    ),
                ),
            ),
            builder.push(builder.use("codes"), code_value_code(builder, builder.use("scope_result"))),
            builder.let(
                "code",
                must_ok(
                    builder,
                    interface_call(
                        builder,
                        builder.module_builder.eval_target(),
                        "seq",
                        builder.field(xx(builder), "target"),
                        builder.record(entry("loc", loc(builder)), entry("entries", builder.use("codes"))),
                    ),
                ),
            ),
            builder.return_(
                builder.if_else(
                    code_value_has_value(builder, builder.use("scope_result")),
                    code_value_of(builder, builder.use("code"), code_value_value(builder, builder.use("scope_result"))),
                    code_value_no_value(builder, builder.use("code")),
                )
            ),
        ),
    )


def _function_lets(builder, function_binding, function_expr, mode):
    """Host statements binding the node's function `function_binding` (`function_expr`: the schema's value, a staged
    body: a constant `types.expr`, inarybay_llvm_functions) and `__field_value`, its code value over the argument record
    of `mode` (`node_function`, `node_function_eval`)."""
    return [
        builder.let(function_binding, function_expr),
        builder.let(
            "__field_value",
            unwrap_code_value_method(
                builder,
                host_call_record(
                    builder,
                    "node_function",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("fn", builder.use(function_binding)),
                    entry(
                        "function_arguments",
                        snippet(
                            builder,
                            constant_call(
                                builder,
                                "generate_arguments",
                                lower_use(builder, "codec"),
                                lower_bound_key(builder, "scope"),
                                lower_bound_key(builder, "node"),
                                builder.number(ARGUMENT_MODES[mode]),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ]


def _function_call(builder, function_binding, mode):
    """Snippet: the node's function called with the argument record of `mode`: a procedure (`call_*`: an llvm
    dependency, the host local `function_binding`) is called in the code; any other node function's code
    (`__field_value`, `_function_lets`) is spliced."""
    if mode in ("call_read", "call_write"):
        return builder.call(
            lower_use(builder, function_binding),
            constant_call(
                builder,
                "generate_arguments",
                lower_use(builder, "codec"),
                lower_bound_key(builder, "scope"),
                lower_bound_key(builder, "node"),
                builder.number(ARGUMENT_MODES[mode]),
            ),
        )
    return graft(builder, builder.use("__field_value"))


def _results(builder, result):
    """Snippet: a writing function's result spread over the node's inputs."""
    return constant_call(
        builder,
        "generate_results",
        lower_use(builder, "codec"),
        lower_bound_key(builder, "scope"),
        lower_bound_key(builder, "node"),
        result,
    )


def node(builder, top):
    """`generate_node((codec, scope, node, pass))`: the node's code in the pass; the read and write passes each dispatch
    in a constant function of their own (`generate_node_read`, `generate_node_write`: one function holding every arm is
    too large a JVM method)."""
    literal_function(builder, top)
    count_function(builder, top)
    scan_loop_function(builder, top)
    nothing = code_snippet(builder, builder.sequence())

    def dispatch(arms):
        return builder.match_of(
            builder.field(builder.use("node"), "kind"),
            "__kind_payload",
            nothing,
            *[entry(tag, arm_code) for tag, arm_code in arms],
        )

    def lets(label, slot):
        """The function's lets: its arguments, the scope's state key and the key of the node's state slot `slot`
        (reading its "position", writing and streaming its "segment")."""
        return [
            *arguments(
                builder,
                label,
                [("codec", "codec"), ("scope", "scope"), ("node", "node"), ("pass", "int")],
            ),
            _node_id_let(builder),
            builder.let("codec_graph", builder.call_method_no_argument(builder.use("codec"), "graph")),
            builder.let("state_key", state_key(builder, builder.field(builder.use("scope"), "uid"))),
            builder.let(slot + "_slot_key", slot_key(builder, slot, builder.field(builder.use("node"), "uid"))),
            *bytes_lets(builder),
            builder.let(
                "bytes_ref",
                builder.call_method_no_argument(builder.call_method_no_argument(builder.use("codec"), "bytes"), "ref"),
            ),
            builder.let(
                "bytes_mutable",
                builder.call_method_no_argument(builder.call_method_no_argument(builder.use("codec"), "bytes"), "mut"),
            ),
        ]

    def delegate(name):
        # a constant function of the same (unfinished) set is called through its `function_implementation`
        return builder.return_(
            builder.call(
                builder.lower(builder.field(builder.use(name + "_definition"), "func_impl")),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("argument", argument(builder, "argument")),
                ),
            )
        )

    constant_function_implementation(
        builder,
        top,
        "generate_node_read",
        body(builder, *lets("generate_node_read", "position"), dispatch(_read_arms(builder))),
    )
    constant_function_implementation(
        builder,
        top,
        "generate_node_write",
        body(builder, *lets("generate_node_write", "segment"), dispatch(_write_arms(builder))),
    )
    constant_function_implementation(
        builder,
        top,
        "generate_node",
        body(
            builder,
            *lets("generate_node", "segment"),
            builder.if_only(builder.equal(builder.use("pass"), builder.int_of(READ)), delegate("generate_node_read")),
            builder.if_only(builder.equal(builder.use("pass"), builder.int_of(WRITE)), delegate("generate_node_write")),
            _stream_held(builder),
            dispatch(_stream_arms(builder)),
        ),
    )


# --- reading ---


def _read_arms(builder):
    node_kind = builder.use("__kind_payload")

    def return_snippet(*statements):
        return code_snippet(builder, builder.sequence(*statements))

    return [
        (
            "fixed_range",
            builder.sequence(
                builder.let("length", builder.field(node_kind, "length")),
                return_snippet(
                    _eof_check(builder, usize(builder, lower_use(builder, "length"))),
                    builder.module_builder.set(
                        field(builder, state(builder), "position_slot_key"), builder.use("__position")
                    ),
                    _advance(builder, usize(builder, lower_use(builder, "length"))),
                ),
            ),
        ),
        (
            "align",
            builder.sequence(
                builder.let("alignment", builder.field(node_kind, "alignment")),
                builder.let("alignment_shift", builder.field(node_kind, "shift")),
                return_snippet(
                    builder.let(
                        "__padding",
                        _pad(
                            builder,
                            builder.module_builder.operator_sub(builder.use("__position"), builder.use("__start")),
                        ),
                    ),
                    _eof_check(builder, builder.use("__padding")),
                    _advance(builder, builder.use("__padding")),
                ),
            ),
        ),
        (
            "dynamic_bytes",
            builder.sequence(
                *_port(builder, "port_length", "len"),
                *_port(builder, "port_output", "output"),
                _length_count(builder),
                return_snippet(
                    _count(builder, "__byte_count", "__count_number"),
                    _eof_check(builder, builder.use("__byte_count")),
                    *copy_bytes(builder, "__bytes", _here(builder), builder.use("__byte_count")),
                    _advance(builder, builder.use("__byte_count")),
                    _port_assign(builder, "port_output", builder.use("__bytes"), False),
                ),
            ),
        ),
        (
            "delimited_bytes",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                *literal_lets(builder, builder.int_of(-1)),
                return_snippet(
                    builder.let(
                        "__index",
                        builder.match_of(
                            dynamic_call(
                                builder,
                                "inarybay_find",
                                _here(builder),
                                builder.module_builder.operator_sub(builder.use("__end"), builder.use("__position")),
                                literal_pointer(builder),
                                literal_length(builder),
                            ),
                            "__found_index",
                            None,
                            entry("some", builder.use("__found_index")),
                            entry("none", throw(builder, "unterminated", (), builder.use("__position"))),
                        ),
                    ),
                    *copy_bytes(builder, "__bytes", _here(builder), builder.use("__index")),
                    _advance(
                        builder, builder.module_builder.operator_add(builder.use("__index"), literal_length(builder))
                    ),
                    _port_assign(builder, "port_output", builder.use("__bytes"), False),
                ),
            ),
        ),
        (
            "remaining_bytes",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                return_snippet(
                    *copy_bytes(
                        builder,
                        "__bytes",
                        _here(builder),
                        builder.module_builder.operator_sub(builder.use("__end"), builder.use("__position")),
                    ),
                    builder.module_builder.set(builder.use("__position"), builder.use("__end")),
                    _port_assign(builder, "port_output", builder.use("__bytes"), False),
                ),
            ),
        ),
        ("varint", _varint_read(builder, node_kind)),
        ("array", _array_read(builder, node_kind)),
        ("enum_", _enum_read(builder)),
        (
            "enum_tag",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                builder.let("tag_state_key", tag_key(builder, builder.field(builder.use("node"), "uid"))),
                return_snippet(
                    builder.let("__tag", builder.module_builder.scope_use_key(lower_use(builder, "tag_state_key"))),
                    _port_assign(builder, "port_output", builder.use("__tag"), False),
                ),
            ),
        ),
        (
            "option",
            builder.sequence(
                *_port(builder, "port_present", "present"),
                *_port(builder, "port_output", "output"),
                *_element_lets(builder, _first_element(builder)),
                _information(
                    builder,
                    "option_of",
                    themodel_ref(builder, "option", builder.use("element_ref")),
                    "option_information",
                ),
                builder.let("option_some", builder.call_method_no_argument(builder.use("option_information"), "some")),
                builder.let("option_none", builder.call_method_no_argument(builder.use("option_information"), "none")),
                *[
                    statement
                    for wrap, guard in [
                        (
                            lambda value: _boxed(builder, builder.use("element_root_net"), value),
                            lambda statement: builder.if_only(
                                _box_has(builder, builder.use("element_root_net")), statement
                            ),
                        ),
                        (lambda value: value, lambda statement: statement),
                    ]
                    for statement in [
                        guard(
                            return_snippet(
                                builder.let(
                                    "__option_value",
                                    builder.if_else(
                                        _port_value(builder, "port_present", False),
                                        _valued(
                                            builder,
                                            "__option_some",
                                            builder.let("__element_value", _run(builder, "element", False)),
                                            builder.call(
                                                lower_use(builder, "option_some"), wrap(builder.use("__element_value"))
                                            ),
                                        ),
                                        builder.call(lower_use(builder, "option_none"), builder.tuple()),
                                    ),
                                ),
                                _port_assign(builder, "port_output", builder.use("__option_value"), False),
                            )
                        )
                    ]
                ],
            ),
        ),
        ("sized", _sized_read(builder)),
        (
            "captured",
            builder.sequence(
                *_port(builder, "port_bytes", "bytes"),
                *_port(builder, "port_output", "output"),
                *_element_lets(builder, _first_element(builder)),
                return_snippet(
                    builder.let("__consumed_start", builder.use("__position")),
                    builder.let("__element_value", _run(builder, "element", False)),
                    *copy_bytes(
                        builder,
                        "__captured_bytes",
                        builder.module_builder.operator_add(builder.use("__data"), builder.use("__consumed_start")),
                        builder.module_builder.operator_sub(builder.use("__position"), builder.use("__consumed_start")),
                    ),
                    _port_assign(builder, "port_bytes", builder.use("__captured_bytes"), False),
                    _port_assign(builder, "port_output", builder.use("__element_value"), False),
                ),
            ),
        ),
        ("at", _at_read(builder, node_kind)),
        ("scan_back", _scan_read(builder, node_kind)),
        (
            "call",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                builder.let(
                    "function_read",
                    builder.call_method(builder.use("codec"), "procedure_read", builder.field(node_kind, "procedure")),
                ),
                return_snippet(
                    builder.let("__function_result", _function_call(builder, "function_read", "call_read")),
                    builder.module_builder.set(
                        builder.use("__position"), builder.field(builder.use("__function_result"), "position")
                    ),
                    builder.let("__value", builder.field(builder.use("__function_result"), "value")),
                    _port_assign(builder, "port_output", builder.use("__value"), False),
                ),
            ),
        ),
        (
            "serial_custom",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                *_function_lets(builder, "function_read", builder.field(node_kind, "read"), "serial_read"),
                return_snippet(
                    builder.let("__function_result", _function_call(builder, "function_read", "serial_read")),
                    builder.let(
                        "__byte_count",
                        _checked_count(builder, builder.field(builder.use("__function_result"), "length"), False),
                    ),
                    _eof_check(builder, builder.use("__byte_count")),
                    _advance(builder, builder.use("__byte_count")),
                    builder.let("__value", builder.field(builder.use("__function_result"), "value")),
                    _port_assign(builder, "port_output", builder.use("__value"), False),
                ),
            ),
        ),
        (
            "custom",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                *_function_lets(builder, "function_read", builder.field(node_kind, "read"), "custom_read"),
                return_snippet(
                    builder.let("__value", _function_call(builder, "function_read", "custom_read")),
                    _port_assign(builder, "port_output", builder.use("__value"), False),
                ),
            ),
        ),
        (
            "derive",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                *_function_lets(builder, "function_code", builder.field(node_kind, "code"), "derive"),
                return_snippet(
                    builder.let("__value", _function_call(builder, "function_code", "derive")),
                    _port_assign(builder, "port_output", builder.use("__value"), False),
                ),
            ),
        ),
        (
            "check",
            builder.sequence(
                *_function_lets(builder, "function_code", builder.field(node_kind, "code"), "check"),
                return_snippet(_function_call(builder, "function_code", "check")),
            ),
        ),
        (
            "computed",
            builder.sequence(
                *_function_lets(builder, "function_check", builder.field(node_kind, "check"), "computed_check"),
                return_snippet(_function_call(builder, "function_check", "computed_check")),
            ),
        ),
        (
            "assert_eq",
            builder.sequence(
                *_port(builder, "port_a", "a"),
                *_port(builder, "port_b", "b"),
                builder.let(
                    "net_key_value",
                    key(builder, builder.field(inarybay_call(builder, "net_of", builder.use("port_a")), "uid")),
                ),
                return_snippet(
                    builder.if_only(
                        builder.not_(
                            constant_call(
                                builder,
                                "generate_equal",
                                lower_use(builder, "codec"),
                                lower_use(builder, "net_key_value"),
                                _port_value(builder, "port_a", False),
                                _port_value(builder, "port_b", False),
                            )
                        ),
                        throw(builder, "mismatch", (), builder.use("__position")),
                    )
                ),
            ),
        ),
        (
            "const_",
            builder.sequence(
                *_port(builder, "port_input", "input"),
                by_constant_value(
                    builder,
                    builder.field(node_kind, "value"),
                    lambda kind: builder.sequence(
                        *_literals(builder, kind, builder.int_of(-1)),
                        return_snippet(
                            builder.if_only(
                                builder.not_(
                                    _constant_condition(builder, kind, _port_value(builder, "port_input", False))
                                ),
                                throw(builder, "magic", (), builder.use("__position")),
                            )
                        ),
                    ),
                ),
            ),
        ),
        ("object", _object_read(builder, node_kind)),
        ("int", _int(builder, node_kind, False)),
        (
            "bool_",
            builder.sequence(
                *_port(builder, "port_input", "int"),
                *_port(builder, "port_output", "output"),
                return_snippet(
                    builder.let(
                        "__value",
                        builder.not_(
                            builder.equal(
                                wrap(
                                    builder,
                                    _port_value(builder, "port_input", False),
                                    module_binding(builder, "type_u64"),
                                ),
                                builder.number(0),
                            )
                        ),
                    ),
                    _port_assign(builder, "port_output", builder.use("__value"), False),
                ),
            ),
        ),
        ("float_", _float(builder, node_kind, False)),
        (
            "string_utf8",
            builder.sequence(
                *_port(builder, "port_input", "bytes"),
                *_port(builder, "port_output", "output"),
                return_snippet(
                    builder.let("__bytes_input", _port_value(builder, "port_input", False)),
                    builder.if_only(
                        builder.not_(
                            dynamic_call(
                                builder,
                                "inarybay_utf8_valid",
                                builder.module_builder.field(
                                    builder.use("__bytes_input"), module_binding(builder, "vec_data_key")
                                ),
                                builder.field(builder.use("__bytes_input"), "len"),
                            )
                        ),
                        throw(builder, "utf8", (), builder.use("__position")),
                    ),
                    *copy_bytes(
                        builder,
                        "__string_bytes",
                        builder.module_builder.field(
                            builder.use("__bytes_input"), module_binding(builder, "vec_data_key")
                        ),
                        builder.field(builder.use("__bytes_input"), "len"),
                    ),
                    _port_assign(builder, "port_output", builder.use("__string_bytes"), False),
                ),
            ),
        ),
    ]


def _pad(builder, offset):
    """Snippet: the padding (a usize) to the alignment (`alignment`, `alignment_shift` host lets) after `offset` (a
    usize) bytes from the scope's start."""
    alignment = usize(builder, lower_use(builder, "alignment"))
    return builder.module_builder.operator_mod(
        builder.module_builder.operator_sub(
            alignment,
            builder.module_builder.operator_mod(
                builder.module_builder.operator_add(offset, usize(builder, lower_use(builder, "alignment_shift"))),
                alignment,
            ),
        ),
        alignment,
    )


def _varint_read(builder, node_kind):
    raw_value = builder.use("__unsigned")
    return builder.sequence(
        *_port(builder, "port_output", "output"),
        *_type_lets(builder, "port_output", "output_type"),
        builder.let("zigzag", builder.field(node_kind, "zigzag")),
        code_snippet(
            builder,
            builder.sequence(
                builder.let(
                    "__varint_length",
                    dynamic_call(
                        builder,
                        "inarybay_varint_size",
                        _here(builder),
                        builder.module_builder.operator_sub(builder.use("__end"), builder.use("__position")),
                    ),
                ),
                builder.if_only(
                    builder.equal(builder.use("__varint_length"), builder.number(0)),
                    throw(builder, "eof", [("needed", usize(builder, builder.number(1)))], builder.use("__position")),
                ),
                builder.if_only(
                    builder.not_(
                        dynamic_call(builder, "inarybay_varint_fits", _here(builder), builder.use("__varint_length"))
                    ),
                    throw(builder, "varint", (), builder.use("__position")),
                ),
                builder.let(
                    "__unsigned",
                    dynamic_call(builder, "inarybay_varint_get", _here(builder), builder.use("__varint_length")),
                ),
                _advance(builder, builder.use("__varint_length")),
                builder.let(
                    "__value",
                    builder.if_else(
                        builder.module_builder.as_(lower_use(builder, "zigzag"), module_binding(builder, "type_i1")),
                        wrap(
                            builder,
                            builder.module_builder.operator_xor(
                                wrap(
                                    builder,
                                    builder.module_builder.operator_ushr(raw_value, builder.number(1)),
                                    module_binding(builder, "type_i64"),
                                ),
                                builder.module_builder.operator_neg(
                                    wrap(
                                        builder,
                                        builder.module_builder.operator_and(raw_value, builder.number(1)),
                                        module_binding(builder, "type_i64"),
                                    )
                                ),
                            ),
                            lower_use(builder, "output_type"),
                        ),
                        wrap(builder, raw_value, lower_use(builder, "output_type")),
                    ),
                ),
                _port_assign(builder, "port_output", builder.use("__value"), False),
            ),
        ),
    )


def _array_read(builder, node_kind):
    """An array: elements read into a vec: `len` of them (dynamic), `count` (fixed), to the region's end
    (remaining), or until an element's `stop` is true (that element included)."""

    def wrap_elem(value):
        return _boxed(builder, builder.use("element_root_net"), value)

    def code(condition, prelude, wrap):
        return code_snippet(
            builder,
            builder.sequence(
                *prelude(),
                builder.let("__array", builder.call(lower_use(builder, "list_new"), builder.tuple())),
                builder.let("__array_index", usize(builder, builder.number(0))),
                _loop(
                    builder,
                    "__array_loop",
                    condition(),
                    builder.let("__array_element", _run(builder, "element", False)),
                    builder.call(builder.field(builder.use("__array"), "push"), wrap(builder.use("__array_element"))),
                    builder.module_builder.set(
                        builder.use("__array_index"),
                        builder.module_builder.operator_add(builder.use("__array_index"), builder.number(1)),
                    ),
                ),
                _port_assign(builder, "port_output", builder.use("__array"), False),
            ),
        )

    def coded(condition, prelude=lambda: []):
        """Host: the elements boxed when the element scope's root net is held as a box (each snippet made once)."""
        return builder.sequence(
            builder.if_only(_box_has(builder, builder.use("element_root_net")), code(condition, prelude, wrap_elem)),
            code(condition, prelude, lambda value: value),
        )

    stop = builder.module_builder.scope_use_key(lower_use(builder, "stop_state_key"))

    def until(wrap):
        return code_snippet(
            builder,
            builder.sequence(
                builder.let("__array", builder.call(lower_use(builder, "list_new"), builder.tuple())),
                _loop(
                    builder,
                    "__array_loop",
                    _true(builder),
                    builder.module_builder.bind_key(lower_use(builder, "stop_state_key"), _false(builder)),
                    builder.let(
                        "__array_element",
                        constant_call(
                            builder,
                            "generate_scope_stop",
                            lower_use(builder, "codec"),
                            lower_bound_key(builder, "element"),
                            lower_key(builder, "port_stop"),
                        ),
                    ),
                    builder.call(builder.field(builder.use("__array"), "push"), wrap(builder.use("__array_element"))),
                    builder.if_only(stop, builder.module_builder.return_label("__array_loop")),
                ),
                _port_assign(builder, "port_output", builder.use("__array"), False),
            ),
        )

    return builder.sequence(
        *_port(builder, "port_output", "output"),
        *_element_lets(builder, _first_element(builder)),
        _information(builder, "list_of", themodel_ref(builder, "list", builder.use("element_ref")), "list_information"),
        builder.let("list_new", builder.call_method_no_argument(builder.use("list_information"), "new")),
        builder.let("mode", builder.field(node_kind, "mode")),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(0)),
            builder.sequence(
                *_port(builder, "port_length", "len"),
                _length_count(builder),
                coded(
                    lambda: builder.module_builder.operator_lt(
                        builder.use("__array_index"), builder.use("__array_length")
                    ),
                    lambda: [_count(builder, "__array_length", "__count_number")],
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(1)),
            builder.sequence(
                builder.let("count", builder.field(node_kind, "count")),
                coded(
                    lambda: builder.module_builder.operator_lt(
                        builder.use("__array_index"), usize(builder, lower_use(builder, "count"))
                    )
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(2)),
            coded(lambda: builder.module_builder.operator_lt(builder.use("__position"), builder.use("__end"))),
        ),
        builder.let(
            "port_stop",
            inarybay_call(
                builder,
                "port_named",
                builder.call_method(builder.field(builder.use("element"), "nodes"), "get", builder.int_of(0)),
                builder.string("stop"),
            ),
        ),
        builder.let("stop_state_key", stop_key(builder, builder.field(builder.use("port_stop"), "uid"))),
        builder.if_only(_box_has(builder, builder.use("element_root_net")), until(wrap_elem)),
        until(lambda value: value),
    )


def _enum_read(builder):
    """An enum: the variants' tags tested in order, the first matching variant's scope read as the payload (a
    variant carrying nothing has none); for any other tag the default's (its tag node reading the tag from a
    binding the enum makes), or a `tag` error."""
    tag = _port_value(builder, "port_tag", False)

    # Each link of the chain yields the union value (assigned once after it): the links are staged apart and grafted
    # into each other's branches, which leaves the branches' bindings alone only if nothing is stored in them.
    def wrap_variant(value):
        return _boxed(builder, builder.use("variants_root_net"), value)

    def arm(with_elem, wrap=lambda value: value):
        if not with_elem:
            return _make(builder, builder.tuple())
        return _valued(
            builder,
            "__enum_assign",
            builder.let("__payload", _run(builder, "variants", False)),
            _make(builder, wrap(builder.use("__payload"))),
        )

    def default_arm(copy, wrap):
        bind = (
            [
                builder.let("__tag_bytes", tag),
                *copy_bytes(
                    builder,
                    "__tag",
                    builder.module_builder.field(builder.use("__tag_bytes"), module_binding(builder, "vec_data_key")),
                    builder.field(builder.use("__tag_bytes"), "len"),
                ),
            ]
            if copy
            else [builder.let("__tag", tag)]
        )
        return _valued(
            builder,
            "__enum_assign",
            *bind,
            builder.module_builder.bind_key(lower_use(builder, "tag_state_key"), builder.use("__tag")),
            builder.let("__payload", _run(builder, "variants", False)),
            _make(builder, wrap(builder.use("__payload"))),
        )

    def by_box(boxed, plain):
        """Host: `boxed` when the variant's scope root net is held as a box, else `plain`."""
        return builder.if_else(_box_has(builder, builder.use("variants_root_net")), boxed, plain)

    return builder.sequence(
        *_port(builder, "port_tag", "tag"),
        *_port(builder, "port_output", "output"),
        builder.let("rest", builder.list_new(builder.module_builder.types_code_value())),
        builder.if_else(
            builder.module_builder.operator_gt(
                builder.field(builder.field(builder.use("node"), "default"), "len"), builder.int_of(0)
            ),
            builder.sequence(
                builder.let(
                    "default_entry",
                    builder.call_method(builder.field(builder.use("node"), "default"), "get", builder.int_of(0)),
                ),
                *_element_lets(builder, builder.field(builder.use("default_entry"), "element"), "variants"),
                builder.let("variant_handle", builder.field(builder.use("default_entry"), "variant")),
                builder.let(
                    "tag_state_key",
                    tag_key(builder, builder.field(builder.field(builder.use("default_entry"), "dummy"), "uid")),
                ),
                builder.if_else(
                    is_byte_vec(builder, inarybay_call(builder, "net_of", builder.use("port_tag"))),
                    by_box(
                        builder.push(builder.use("rest"), snippet(builder, default_arm(True, wrap_variant))),
                        builder.push(builder.use("rest"), snippet(builder, default_arm(True, lambda value: value))),
                    ),
                    by_box(
                        builder.push(builder.use("rest"), snippet(builder, default_arm(False, wrap_variant))),
                        builder.push(builder.use("rest"), snippet(builder, default_arm(False, lambda value: value))),
                    ),
                ),
            ),
            builder.push(builder.use("rest"), snippet(builder, throw(builder, "tag", (), builder.use("__position")))),
        ),
        # the variants checked in order: the chain is built from the last
        builder.let("node_variants", builder.field(builder.use("node"), "variants")),
        builder.let(
            "node_variant_index",
            builder.module_builder.operator_sub(builder.field(builder.use("node_variants"), "len"), builder.int_of(1)),
        ),
        _host_loop(
            builder,
            "__variant_loop",
            builder.module_builder.operator_ge(builder.use("node_variant_index"), builder.int_of(0)),
            builder.let(
                "node_variant",
                builder.call_method(builder.use("node_variants"), "get", builder.use("node_variant_index")),
            ),
            builder.let("variant_handle", builder.field(builder.use("node_variant"), "variant")),
            builder.let("conditions", builder.list_new(builder.module_builder.types_code_value())),
            by_constant_value(
                builder,
                builder.field(builder.use("node_variant"), "tag"),
                lambda kind: builder.sequence(
                    *_literals(builder, kind, builder.use("node_variant_index")),
                    builder.push(builder.use("conditions"), snippet(builder, _constant_condition(builder, kind, tag))),
                ),
            ),
            builder.let("condition", builder.call_method(builder.use("conditions"), "get", builder.int_of(0))),
            builder.let("tail", builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
            builder.if_else(
                builder.equal(
                    builder.field(builder.field(builder.use("node_variant"), "element"), "len"), builder.int_of(0)
                ),
                builder.call_method(
                    builder.use("rest"),
                    "set",
                    builder.tuple(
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
                builder.sequence(
                    *_element_lets(
                        builder,
                        builder.call_method(
                            builder.field(builder.use("node_variant"), "element"), "get", builder.int_of(0)
                        ),
                        "variants",
                    ),
                    by_box(
                        builder.call_method(
                            builder.use("rest"),
                            "set",
                            builder.tuple(
                                builder.int_of(0),
                                snippet(
                                    builder,
                                    builder.if_else(
                                        graft(builder, builder.use("condition")),
                                        arm(True, wrap_variant),
                                        graft(builder, builder.use("tail")),
                                    ),
                                ),
                            ),
                        ),
                        builder.call_method(
                            builder.use("rest"),
                            "set",
                            builder.tuple(
                                builder.int_of(0),
                                snippet(
                                    builder,
                                    builder.if_else(
                                        graft(builder, builder.use("condition")),
                                        arm(True),
                                        graft(builder, builder.use("tail")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.module_builder.set(
                builder.use("node_variant_index"),
                builder.module_builder.operator_sub(builder.use("node_variant_index"), builder.int_of(1)),
            ),
        ),
        builder.let("chain", builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
        code_snippet(
            builder,
            builder.sequence(
                builder.let("__unsigned", graft(builder, builder.use("chain"))),
                _port_assign(builder, "port_output", builder.use("__unsigned"), False),
            ),
        ),
    )


def _region(builder, length_expr, seeks):
    """Snippet lets entering an isolated region of `length_expr` bytes at `__position` (its stream root's region;
    `seeks`: it seeks from its end, so it tracks how far before its end a positioned region reached)."""
    return [
        builder.let("__end", builder.module_builder.operator_add(builder.use("__position"), length_expr)),
        builder.let("__root_base", builder.use("__position")),
        *([builder.let("__tail", usize(builder, builder.number(0)))] if seeks else []),
    ]


def _sized_read(builder):
    """A sized region: the element read from exactly `len` bytes (an isolated region: its own stream root), an
    `unconsumed` error unless it consumed all of them (a positioned region read from the end counts)."""

    def code(seeks):
        consumed = builder.module_builder.operator_sub(builder.use("__position"), builder.use("__segment_start"))
        if seeks:
            consumed = builder.module_builder.operator_add(consumed, builder.use("__tail"))
        return code_snippet(
            builder,
            builder.sequence(
                _count(builder, "__sized_length", "__count_number"),
                _eof_check(builder, builder.use("__sized_length")),
                builder.let("__segment_start", builder.use("__position")),
                builder.let(
                    "__size",
                    _valued(
                        builder,
                        "__size_bytes",
                        *_region(builder, builder.use("__sized_length"), seeks),
                        builder.let("__element_value", _run(builder, "element", False)),
                        builder.let("__consumed", consumed),
                        builder.if_only(
                            builder.not_(builder.equal(builder.use("__consumed"), builder.use("__sized_length"))),
                            throw(
                                builder,
                                "unconsumed",
                                [
                                    ("consumed", builder.use("__consumed")),
                                    ("length", builder.use("__sized_length")),
                                ],
                                builder.use("__segment_start"),
                            ),
                        ),
                        taken(builder, builder.use("__element_value"), "element_type"),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__position"),
                    builder.module_builder.operator_add(builder.use("__segment_start"), builder.use("__sized_length")),
                ),
                _port_assign(builder, "port_output", builder.use("__size"), False),
            ),
        )

    return builder.sequence(
        *_port(builder, "port_length", "len"),
        *_port(builder, "port_output", "output"),
        *_element_lets(builder, _first_element(builder)),
        _length_count(builder),
        builder.if_else(inarybay_call(builder, "seeks_from_end", builder.use("element")), code(True), code(False)),
    )


def _at_read(builder, node_kind):
    """A positioned region: the element read at `pos` from the stream root's region's start (an `eof` error past its
    end) or before its end (a `before_start` error past its start), the position restored after."""

    def code(end, isolated):
        statements = [_count(builder, "__position_initial", "__count_number")]
        if end:
            if isolated:
                statements.append(
                    builder.if_only(
                        builder.module_builder.operator_gt(builder.use("__position_initial"), builder.use("__tail")),
                        builder.module_builder.set(builder.use("__tail"), builder.use("__position_initial")),
                    )
                )
            statements += [
                builder.if_only(
                    builder.module_builder.operator_gt(
                        builder.use("__position_initial"),
                        builder.module_builder.operator_sub(builder.use("__end"), builder.use("__root_base")),
                    ),
                    throw(
                        builder,
                        "before_start",
                        [("distance", builder.use("__position_initial"))],
                        builder.use("__position"),
                    ),
                ),
                builder.let(
                    "__root_offset",
                    builder.module_builder.operator_sub(
                        builder.module_builder.operator_sub(builder.use("__end"), builder.use("__root_base")),
                        builder.use("__position_initial"),
                    ),
                ),
            ]
        else:
            statements += [
                builder.let("__root_offset", builder.use("__position_initial")),
                builder.if_only(
                    builder.module_builder.operator_gt(
                        builder.use("__root_offset"),
                        builder.module_builder.operator_sub(builder.use("__end"), builder.use("__root_base")),
                    ),
                    throw(builder, "eof", [("needed", builder.use("__root_offset"))], builder.use("__position")),
                ),
            ]
        statements += [
            builder.let("__saved_position", builder.use("__position")),
            builder.module_builder.set(
                builder.use("__position"),
                builder.module_builder.operator_add(builder.use("__root_base"), builder.use("__root_offset")),
            ),
            builder.let("__element_value", _run(builder, "element", False)),
            builder.module_builder.set(builder.use("__position"), builder.use("__saved_position")),
            _port_assign(builder, "port_output", builder.use("__element_value"), False),
        ]
        return code_snippet(builder, builder.sequence(*statements))

    return builder.sequence(
        *_port(builder, "port_position", "pos"),
        *_port(builder, "port_output", "output"),
        *_element_lets(builder, _first_element(builder)),
        *_count_lets(builder, "__count_number", _port_value(builder, "port_position", False), "port_position"),
        builder.let(
            "isolated",
            inarybay_call(builder, "is_isolated", inarybay_call(builder, "stream_root", builder.use("scope"))),
        ),
        builder.if_else(
            builder.field(node_kind, "end"),
            builder.if_else(builder.use("isolated"), code(True, True), code(True, False)),
            code(False, False),
        ),
    )


def _scan_loop(builder, seeks):
    """Snippet: the scan's loop (`_scan_read`): the signature searched backwards in the window, from before the last
    match (`__next`), the element read from after each one until one reads (`__hit`, its value `__found_value`, its
    index `__found`); `seeks`: the element seeks from its region's end."""
    signature_length = literal_length(builder)
    return _loop(
        builder,
        "__scan",
        builder.not_(builder.use("__hit")),
        builder.let(
            "__index",
            builder.match_of(
                dynamic_call(
                    builder,
                    "inarybay_find_back",
                    builder.module_builder.operator_add(builder.use("__data"), builder.use("__write_start")),
                    builder.use("__write_length"),
                    literal_pointer(builder),
                    signature_length,
                    builder.use("__next"),
                ),
                "__found_index",
                None,
                entry("some", builder.use("__found_index")),
                entry("none", builder.module_builder.return_label("__scan")),
            ),
        ),
        builder.module_builder.set(builder.use("__next"), builder.use("__index")),
        builder.let(
            "__at_position",
            builder.module_builder.operator_add(
                builder.module_builder.operator_add(builder.use("__write_start"), builder.use("__index")),
                signature_length,
            ),
        ),
        builder.module_builder.try_catch_finally(
            builder.sequence(
                builder.let("__position", builder.use("__at_position")),
                *_region(
                    builder,
                    builder.module_builder.operator_sub(builder.use("__end"), builder.use("__at_position")),
                    seeks,
                ),
                builder.let("__element_value", _run(builder, "element", False)),
                builder.if_only(
                    builder.not_(builder.equal(builder.use("__position"), builder.use("__end"))),
                    throw(
                        builder,
                        "unconsumed",
                        [
                            (
                                "consumed",
                                builder.module_builder.operator_sub(
                                    builder.use("__position"), builder.use("__at_position")
                                ),
                            ),
                            (
                                "length",
                                builder.module_builder.operator_sub(builder.use("__end"), builder.use("__at_position")),
                            ),
                        ],
                        builder.use("__at_position"),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("__found_value"),
                    builder.call(lower_use(builder, "option_some"), builder.use("__element_value")),
                ),
                builder.module_builder.set(builder.use("__found"), builder.use("__index")),
                builder.module_builder.set(builder.use("__hit"), _true(builder)),
            ),
            ("__error", module_binding(builder, "type_error"), builder.sequence()),
            None,
        ),
    )


def scan_loop_function(builder, top):
    """`generate_scan_loop((codec, scope, node, seeks))`: a scan node's loop (`_scan_loop`), in the reading code of the
    node (`_scan_read`), whose bindings it reads and sets."""
    constant_function_implementation(
        builder,
        top,
        "generate_scan_loop",
        body(
            builder,
            *arguments(
                builder,
                "generate_scan_loop",
                [("codec", "codec"), ("scope", "scope"), ("node", "node"), ("seeks", "bool")],
            ),
            _node_id_let(builder),
            builder.let("codec_graph", builder.call_method_no_argument(builder.use("codec"), "graph")),
            *_element_lets(builder, _first_element(builder)),
            _information(
                builder, "option_of", themodel_ref(builder, "option", builder.use("element_ref")), "option_information"
            ),
            builder.let("option_some", builder.call_method_no_argument(builder.use("option_information"), "some")),
            *literal_lets(builder, builder.int_of(-1)),
            builder.if_only(builder.use("seeks"), code_snippet(builder, _scan_loop(builder, True))),
            code_snippet(builder, _scan_loop(builder, False)),
        ),
    )


def _scan_read(builder, node_kind):
    """A scanned region: the signature searched backwards in the last `max_distance` bytes of the stream root's
    region, the element read from after each match (an isolated region to the end; a candidate that fails to parse
    or leaves bytes after it is passed over) until one reads, else a `not_found` error."""

    def code(isolated, seeks):
        statements = [
            builder.let(
                "__region_length", builder.module_builder.operator_sub(builder.use("__end"), builder.use("__root_base"))
            ),
            builder.let(
                "__write_start",
                builder.if_else(
                    builder.module_builder.operator_gt(
                        builder.use("__region_length"), usize(builder, lower_use(builder, "maximum_distance"))
                    ),
                    builder.module_builder.operator_sub(
                        builder.use("__end"), usize(builder, lower_use(builder, "maximum_distance"))
                    ),
                    builder.use("__root_base"),
                ),
            ),
            builder.let(
                "__write_length",
                builder.module_builder.operator_sub(builder.use("__end"), builder.use("__write_start")),
            ),
            # whether a match read (`__hit`) and its index in the window (`__found`, read only once one did)
            builder.let("__hit", _false(builder)),
            builder.let("__found", usize(builder, builder.number(0))),
            builder.let("__next", builder.use("__write_length")),
            builder.let("__found_value", builder.call(lower_use(builder, "option_none"), builder.tuple())),
            constant_call(
                builder,
                "generate_scan_loop",
                lower_use(builder, "codec"),
                lower_bound_key(builder, "scope"),
                lower_bound_key(builder, "node"),
                builder.boolean(seeks),
            ),
            builder.if_only(
                builder.not_(builder.use("__hit")), throw(builder, "not_found", (), builder.use("__position"))
            ),
        ]
        if isolated:
            tail = builder.module_builder.operator_sub(builder.use("__write_length"), builder.use("__found"))
            statements.append(
                builder.if_only(
                    builder.module_builder.operator_gt(tail, builder.use("__tail")),
                    builder.module_builder.set(builder.use("__tail"), tail),
                )
            )
        statements += [
            builder.let(
                "__yielded",
                builder.match_of(
                    builder.use("__found_value"),
                    "__yielded_value",
                    None,
                    entry("some", taken(builder, builder.use("__yielded_value"), "element_type")),
                    entry("none", trap(builder)),
                ),
            ),
            _port_assign(builder, "port_output", builder.use("__yielded"), False),
        ]
        return code_snippet(builder, builder.sequence(*statements))

    return builder.sequence(
        *_port(builder, "port_output", "output"),
        *_element_lets(builder, _first_element(builder)),
        _information(
            builder, "option_of", themodel_ref(builder, "option", builder.use("element_ref")), "option_information"
        ),
        builder.let("option_none", builder.call_method_no_argument(builder.use("option_information"), "none")),
        builder.let(
            "maximum_distance",
            builder.call_method(builder.field(node_kind, "max_distance"), "wrap", builder.module_builder.types_int()),
        ),
        builder.let(
            "isolated",
            inarybay_call(builder, "is_isolated", inarybay_call(builder, "stream_root", builder.use("scope"))),
        ),
        builder.let("seeks", inarybay_call(builder, "seeks_from_end", builder.use("element"))),
        builder.if_else(
            builder.use("isolated"),
            builder.if_else(builder.use("seeks"), code(True, True), code(True, False)),
            builder.if_else(builder.use("seeks"), code(False, True), code(False, False)),
        ),
    )


def _object_read(builder, node_kind):
    """An object: its fields' values taken into the struct (one without fields is its type's zero: values.zero)."""
    field_net = inarybay_call(builder, "net_of", builder.use("field_port"))
    return object_read(
        builder,
        builder.use("codec_graph"),
        builder.field(node_kind, "type"),
        lambda: builder.if_else(
            _box_has(builder, field_net),
            snippet(
                builder, _boxed(builder, field_net, _port_take(builder, "field_port", lower_key(builder, "field_port")))
            ),
            snippet(builder, _port_take(builder, "field_port", lower_key(builder, "field_port"))),
        ),
        lambda value: _port_assign(builder, "port_output", value, False, lower_key(builder, "port_output")),
        lambda: snippet(
            builder,
            builder.call(
                up(builder, builder.field(builder.use("values"), "zero")),
                builder.lower(
                    builder.call_method(builder.use("codec_graph"), "type", builder.field(node_kind, "type"))
                ),
            ),
        ),
    )


def _int(builder, node_kind, write):
    """An int: reading, its value from its input (whole bytes assembled by endianness, or a bit field), sign-extended
    when signed, at the output's width; writing, its input from its value (whole bytes: the value must fit them; a
    bit field: the assignment checks its width)."""
    signed = builder.module_builder.as_(lower_use(builder, "signed"), module_binding(builder, "type_i1"))

    def width(bytes_):
        return (
            i32(builder, builder.module_builder.operator_mul(lower_use(builder, "size"), builder.number(8)))
            if bytes_
            else i32(builder, lower_use(builder, "size"))
        )

    def read_code(bytes_):
        if bytes_:
            raw = [
                builder.let("__int_value", _port_value(builder, "port_input", False)),
                builder.let(
                    "__unsigned",
                    dynamic_call(
                        builder,
                        "inarybay_get_uint",
                        builder.module_builder.field(
                            builder.use("__int_value"), module_binding(builder, "vec_data_key")
                        ),
                        usize(builder, lower_use(builder, "size")),
                        builder.module_builder.as_(lower_use(builder, "big"), module_binding(builder, "type_i1")),
                    ),
                ),
            ]
        else:
            raw = [
                builder.let(
                    "__unsigned",
                    wrap(builder, _port_value(builder, "port_input", False), module_binding(builder, "type_u64")),
                )
            ]
        return code_snippet(
            builder,
            builder.sequence(
                *raw,
                builder.let(
                    "__value",
                    builder.if_else(
                        signed,
                        wrap(
                            builder,
                            dynamic_call(builder, "inarybay_sign_extend", builder.use("__unsigned"), width(bytes_)),
                            lower_use(builder, "output_type"),
                        ),
                        wrap(builder, builder.use("__unsigned"), lower_use(builder, "output_type")),
                    ),
                ),
                _port_assign(builder, "port_output", builder.use("__value"), False),
            ),
        )

    def write_code(bytes_):
        value_i64 = wrap(builder, builder.use("__value"), module_binding(builder, "type_i64"))
        statements = [
            builder.let("__value", _port_value(builder, "port_output", True)),
            builder.if_only(
                builder.not_(dynamic_call(builder, "inarybay_fits", value_i64, width(bytes_), signed)),
                throw(builder, "range", [("value", value_i64), ("bits", width(bytes_))]),
            ),
        ]
        if bytes_:
            statements += [
                builder.let("__bytes", bytes_new(builder)),
                builder.call(
                    builder.field(builder.use("__bytes"), "zeroed"), usize(builder, lower_use(builder, "size"))
                ),
                dynamic_call(
                    builder,
                    "inarybay_put_uint",
                    builder.module_builder.field(builder.use("__bytes"), module_binding(builder, "vec_data_key")),
                    usize(builder, lower_use(builder, "size")),
                    builder.module_builder.as_(lower_use(builder, "big"), module_binding(builder, "type_i1")),
                    wrap(builder, builder.use("__value"), module_binding(builder, "type_u64")),
                ),
                _port_assign(builder, "port_input", builder.use("__bytes"), True),
            ]
        else:
            statements += [
                builder.let(
                    "__int_value",
                    wrap(
                        builder,
                        wrap(builder, builder.use("__value"), module_binding(builder, "type_u64")),
                        lower_use(builder, "input_type"),
                    ),
                ),
                _port_assign(builder, "port_input", builder.use("__int_value"), True),
            ]
        return code_snippet(builder, builder.sequence(*statements))

    code = write_code if write else read_code
    return builder.sequence(
        *_port(builder, "port_input", "input"),
        *_port(builder, "port_output", "output"),
        *_type_lets(builder, "port_output", "output_type"),
        *_type_lets(builder, "port_input", "input_type"),
        builder.let("big", builder.field(node_kind, "big")),
        builder.let("signed", builder.field(node_kind, "signed")),
        builder.match_of(
            builder.call_method(
                builder.field(inarybay_call(builder, "net_of", builder.use("port_input")), "type"),
                "get",
                builder.int_of(0),
            ),
            "__int_type",
            builder.module_builder.panic(builder.string("inarybay_llvm: an int's input must be bytes or bits")),
            entry(
                "bytes",
                builder.sequence(builder.let("size", builder.field(builder.use("__int_type"), "count")), code(True)),
            ),
            entry(
                "bits",
                builder.sequence(builder.let("size", builder.field(builder.use("__int_type"), "count")), code(False)),
            ),
        ),
    )


def _float(builder, node_kind, write):
    """A float: the IEEE 754 bits of its 4 or 8 bytes by endianness."""

    def code(size):
        get, put = ("inarybay_get_f64", "inarybay_put_f64") if size == 8 else ("inarybay_get_f32", "inarybay_put_f32")
        big = builder.module_builder.as_(lower_use(builder, "big"), module_binding(builder, "type_i1"))
        if not write:
            statements = [
                builder.let("__int_value", _port_value(builder, "port_input", False)),
                builder.let(
                    "__value",
                    dynamic_call(
                        builder,
                        get,
                        builder.module_builder.field(
                            builder.use("__int_value"), module_binding(builder, "vec_data_key")
                        ),
                        big,
                    ),
                ),
                _port_assign(builder, "port_output", builder.use("__value"), False),
            ]
        else:
            statements = [
                builder.let("__field_value", _port_value(builder, "port_output", True)),
                builder.let("__bytes", bytes_new(builder)),
                builder.call(builder.field(builder.use("__bytes"), "zeroed"), usize(builder, builder.number(size))),
                dynamic_call(
                    builder,
                    put,
                    builder.module_builder.field(builder.use("__bytes"), module_binding(builder, "vec_data_key")),
                    big,
                    builder.use("__field_value"),
                ),
                _port_assign(builder, "port_input", builder.use("__bytes"), True),
            ]
        return code_snippet(builder, builder.sequence(*statements))

    return builder.sequence(
        *_port(builder, "port_input", "bytes"),
        *_port(builder, "port_output", "output"),
        builder.let("big", builder.field(node_kind, "big")),
        builder.match_of(
            builder.call_method(
                builder.field(inarybay_call(builder, "net_of", builder.use("port_input")), "type"),
                "get",
                builder.int_of(0),
            ),
            "__float_type",
            builder.module_builder.panic(builder.string("inarybay_llvm: a float's input must be 4 or 8 bytes")),
            entry(
                "bytes",
                builder.if_else(
                    builder.equal(builder.field(builder.use("__float_type"), "count"), builder.int_of(4)),
                    code(4),
                    code(8),
                ),
            ),
        ),
    )


# --- writing: the value phase ---


def _write_arms(builder):
    node_kind = builder.use("__kind_payload")

    def return_snippet(*statements):
        return code_snippet(builder, builder.sequence(*statements))

    new_writer = builder.let("__writer_inner", bytes_new(builder))
    return [
        (
            "dynamic_bytes",
            builder.sequence(
                *_port(builder, "port_length", "len"),
                *_port(builder, "port_output", "output"),
                *_length_lets(builder, "port_length"),
                with_length(
                    builder,
                    [],
                    _checked_length(builder, builder.field(_port_value(builder, "port_output", True), "len")),
                ),
            ),
        ),
        (
            "varint",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                builder.let("zigzag", builder.field(node_kind, "zigzag")),
                return_snippet(
                    builder.let(
                        "__signed",
                        wrap(builder, _port_value(builder, "port_output", True), module_binding(builder, "type_i64")),
                    ),
                    builder.let(
                        "__unsigned",
                        builder.if_else(
                            builder.module_builder.as_(
                                lower_use(builder, "zigzag"), module_binding(builder, "type_i1")
                            ),
                            wrap(
                                builder,
                                builder.module_builder.operator_xor(
                                    builder.module_builder.operator_shl(builder.use("__signed"), builder.number(1)),
                                    builder.module_builder.operator_shr(builder.use("__signed"), builder.number(63)),
                                ),
                                module_binding(builder, "type_u64"),
                            ),
                            wrap(builder, builder.use("__signed"), module_binding(builder, "type_u64")),
                        ),
                    ),
                    builder.let("__varint_bytes", bytes_new(builder)),
                    builder.call(
                        builder.field(builder.use("__varint_bytes"), "zeroed"),
                        dynamic_call(builder, "inarybay_varint_length", builder.use("__unsigned")),
                    ),
                    dynamic_call(
                        builder,
                        "inarybay_varint_put",
                        builder.module_builder.field(
                            builder.use("__varint_bytes"), module_binding(builder, "vec_data_key")
                        ),
                        builder.use("__unsigned"),
                    ),
                    _segment_append(builder, builder.use("__varint_bytes")),
                ),
            ),
        ),
        ("array", _array_write(builder, node_kind)),
        ("enum_", _enum_write(builder)),
        (
            "option",
            builder.sequence(
                *_port(builder, "port_present", "present"),
                *_port(builder, "port_output", "output"),
                *_element_lets(builder, _first_element(builder), root_key_bound=True),
                # matched in place (the option is left as it is), the payload bound by the root's name (through its
                # box when the element scope's root net is held as one)
                builder.if_only(
                    _box_has(builder, builder.use("element_root_net")),
                    return_snippet(
                        builder.module_builder.match_of(
                            _port_value(builder, "port_output", True),
                            builder.module_builder.string("__output_bytes_start"),
                            [
                                (
                                    builder.module_builder.string("some"),
                                    builder.sequence(
                                        builder.module_builder.bind_key(
                                            lower_use(builder, "element_root_key"),
                                            _unboxed(
                                                builder,
                                                builder.use("element_root_net"),
                                                builder.use("__output_bytes_start"),
                                            ),
                                        ),
                                        builder.let("__output_bytes", _run(builder, "element", True)),
                                        _segment_append(builder, builder.use("__output_bytes")),
                                        builder.let("__present", _true(builder)),
                                        _port_assign(builder, "port_present", builder.use("__present"), True),
                                    ),
                                ),
                                (
                                    builder.module_builder.string("none"),
                                    builder.sequence(
                                        builder.let("__present", _false(builder)),
                                        _port_assign(builder, "port_present", builder.use("__present"), True),
                                    ),
                                ),
                            ],
                            None,
                        )
                    ),
                ),
                return_snippet(
                    builder.module_builder.match_of(
                        _port_value(builder, "port_output", True),
                        lower_use(builder, "element_root_key"),
                        [
                            (
                                builder.module_builder.string("some"),
                                builder.sequence(
                                    builder.let("__output_bytes", _run(builder, "element", True)),
                                    _segment_append(builder, builder.use("__output_bytes")),
                                    builder.let("__present", _true(builder)),
                                    _port_assign(builder, "port_present", builder.use("__present"), True),
                                ),
                            ),
                            (
                                builder.module_builder.string("none"),
                                builder.sequence(
                                    builder.let("__present", _false(builder)),
                                    _port_assign(builder, "port_present", builder.use("__present"), True),
                                ),
                            ),
                        ],
                        None,
                    )
                ),
            ),
        ),
        (
            "sized",
            builder.sequence(
                *_port(builder, "port_length", "len"),
                *_port(builder, "port_output", "output"),
                *_element_lets(builder, _first_element(builder)),
                _root_port(builder, "element", "port_output"),
                *_length_lets(builder, "port_length"),
                with_length(
                    builder,
                    [
                        builder.let("__string_byte", _run(builder, "element", True)),
                        builder.let("__string_length", builder.field(builder.use("__string_byte"), "len")),
                        _segment_append(builder, builder.use("__string_byte")),
                    ],
                    _checked_length(builder, builder.use("__string_length")),
                ),
            ),
        ),
        (
            "captured",
            builder.sequence(
                *_port(builder, "port_bytes", "bytes"),
                *_port(builder, "port_output", "output"),
                *_element_lets(builder, _first_element(builder)),
                _root_port(builder, "element", "port_output"),
                return_snippet(
                    builder.let("__element_output", _run(builder, "element", True)),
                    *copy_bytes(
                        builder,
                        "__copy_code",
                        builder.module_builder.field(
                            builder.use("__element_output"), module_binding(builder, "vec_data_key")
                        ),
                        builder.field(builder.use("__element_output"), "len"),
                    ),
                    _segment_append(builder, builder.use("__element_output")),
                    _port_assign(builder, "port_bytes", builder.use("__copy_code"), True),
                ),
            ),
        ),
        (
            "at",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                *_element_lets(builder, _first_element(builder)),
                _root_port(builder, "element", "port_output"),
                return_snippet(
                    builder.let("__array_bytes", _run(builder, "element", True)),
                    _segment_append(builder, builder.use("__array_bytes")),
                ),
            ),
        ),
        (
            "scan_back",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                *_element_lets(builder, _first_element(builder)),
                *literal_lets(builder, builder.int_of(-1)),
                _root_port(builder, "element", "port_output"),
                return_snippet(
                    builder.let("__element_bytes", _run(builder, "element", True)),
                    *_append(
                        builder,
                        field(builder, state(builder), "segment_slot_key"),
                        literal_pointer(builder),
                        literal_length(builder),
                    ),
                    _segment_append(builder, builder.use("__element_bytes")),
                ),
            ),
        ),
        (
            "call",
            builder.sequence(
                builder.let(
                    "function_write",
                    builder.call_method(builder.use("codec"), "procedure_write", builder.field(node_kind, "procedure")),
                ),
                return_snippet(
                    builder.let("__writer_inner", _function_call(builder, "function_write", "call_write")),
                    _segment_append(builder, builder.use("__writer_inner")),
                ),
            ),
        ),
        (
            "serial_custom",
            builder.sequence(
                *_function_lets(builder, "function_write", builder.field(node_kind, "write"), "serial_write"),
                builder.if_else(
                    builder.equal(
                        builder.field(inarybay_call(builder, "inputs_of", builder.use("node")), "len"),
                        builder.int_of(0),
                    ),
                    return_snippet(
                        new_writer,
                        _function_call(builder, "function_write", "serial_write"),
                        _segment_append(builder, builder.use("__writer_inner")),
                    ),
                    return_snippet(
                        new_writer,
                        builder.let("__function_result", _function_call(builder, "function_write", "serial_write")),
                        _results(builder, builder.use("__function_result")),
                        _segment_append(builder, builder.use("__writer_inner")),
                    ),
                ),
            ),
        ),
        (
            "custom",
            builder.sequence(
                *_function_lets(builder, "function_write", builder.field(node_kind, "write"), "custom_write"),
                builder.if_else(
                    builder.equal(
                        builder.field(inarybay_call(builder, "inputs_of", builder.use("node")), "len"),
                        builder.int_of(0),
                    ),
                    return_snippet(_function_call(builder, "function_write", "custom_write")),
                    return_snippet(
                        builder.let("__function_result", _function_call(builder, "function_write", "custom_write")),
                        _results(builder, builder.use("__function_result")),
                    ),
                ),
            ),
        ),
        (
            "derive",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                *_function_lets(builder, "function_code", builder.field(node_kind, "code"), "derive_write"),
                return_snippet(
                    builder.let("__value", _function_call(builder, "function_code", "derive_write")),
                    _port_assign(builder, "port_output", builder.use("__value"), True),
                ),
            ),
        ),
        (
            "computed",
            builder.sequence(
                *_function_lets(builder, "function_compute", builder.field(node_kind, "compute"), "computed_compute"),
                builder.if_else(
                    builder.equal(
                        builder.field(inarybay_call(builder, "inputs_of", builder.use("node")), "len"),
                        builder.int_of(0),
                    ),
                    return_snippet(_function_call(builder, "function_compute", "computed_compute")),
                    return_snippet(
                        builder.let(
                            "__function_result", _function_call(builder, "function_compute", "computed_compute")
                        ),
                        _results(builder, builder.use("__function_result")),
                    ),
                ),
            ),
        ),
        (
            "const_",
            builder.sequence(
                *_port(builder, "port_input", "input"),
                *_type_lets(builder, "port_input", "context_type"),
                by_constant_value(
                    builder,
                    builder.field(node_kind, "value"),
                    lambda kind: builder.sequence(
                        *_literals(builder, kind, builder.int_of(-1)),
                        return_snippet(
                            builder.let("__copied", _constant_value(builder, kind, "context_type")),
                            _port_assign(builder, "port_input", builder.use("__copied"), True),
                        ),
                    ),
                ),
            ),
        ),
        ("object", _object_write(builder)),
        ("int", _int(builder, node_kind, True)),
        (
            "bool_",
            builder.sequence(
                *_port(builder, "port_input", "int"),
                *_port(builder, "port_output", "output"),
                *_type_lets(builder, "port_input", "input_type"),
                return_snippet(
                    builder.let(
                        "__int_value",
                        builder.if_else(
                            _port_value(builder, "port_output", True),
                            builder.module_builder.as_(builder.number(1), lower_use(builder, "input_type")),
                            builder.module_builder.as_(builder.number(0), lower_use(builder, "input_type")),
                        ),
                    ),
                    _port_assign(builder, "port_input", builder.use("__int_value"), True),
                ),
            ),
        ),
        ("float_", _float(builder, node_kind, True)),
        (
            "string_utf8",
            builder.sequence(
                *_port(builder, "port_input", "bytes"),
                *_port(builder, "port_output", "output"),
                return_snippet(
                    *copy_bytes(
                        builder,
                        "__string_byte",
                        builder.module_builder.field(
                            _port_value(builder, "port_output", True), module_binding(builder, "vec_data_key")
                        ),
                        builder.field(_port_value(builder, "port_output", True), "len"),
                    ),
                    _port_assign(builder, "port_input", builder.use("__string_byte"), True),
                ),
            ),
        ),
    ]


def _array_write(builder, node_kind):
    """An array: each element's scope written in order into the array's segment (the element's root is the element
    of the array's value in place: `element_origins`, the index bound by a name unique to the node); the element count
    is the length (dynamic), must be the count (fixed)."""
    array_index = builder.module_builder.scope_use_key(lower_use(builder, "array_index_key"))

    def loop():
        """Snippet statements (made once per snippet) writing the elements into `__array_bytes`, `__array_length` the
        element count."""
        return [
            builder.let("__array_bytes", bytes_new(builder)),
            builder.let("__array_length", builder.field(_port_value(builder, "port_output", True), "len")),
            builder.module_builder.bind_key(lower_use(builder, "array_index_key"), usize(builder, builder.number(0))),
            _loop(
                builder,
                "__array_loop",
                builder.module_builder.operator_lt(array_index, builder.use("__array_length")),
                builder.let("__element_bytes", _run(builder, "element", True)),
                builder.call(
                    builder.field(builder.use("__array_bytes"), "extend"),
                    builder.call(builder.field(builder.use("__element_bytes"), "slice"), builder.tuple()),
                ),
                builder.module_builder.set(
                    array_index, builder.module_builder.operator_add(array_index, builder.number(1))
                ),
            ),
        ]

    canonical = builder.call(
        builder.eval_builtin("constkey_canonical"), key(builder, builder.field(builder.use("node"), "uid"))
    )
    return builder.sequence(
        *_port(builder, "port_output", "output"),
        *_element_lets(builder, _first_element(builder)),
        builder.let(
            "array_index_key", key(builder, builder.concatenate(builder.string("__inarybay_array_index"), canonical))
        ),
        builder.call_method(
            builder.call_method_no_argument(builder.use("codec"), "element_origins"),
            "put",
            builder.tuple(
                key(builder, builder.field(builder.use("element_root_net"), "uid")),
                builder.list_new(
                    builder.module_builder.types_constkey(),
                    key(builder, builder.field(builder.use("scope"), "uid")),
                    key(builder, builder.field(builder.use("port_output"), "uid")),
                    builder.use("array_index_key"),
                ),
            ),
        ),
        builder.let("mode", builder.field(node_kind, "mode")),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(0)),
            builder.sequence(
                *_port(builder, "port_length", "len"),
                *_length_lets(builder, "port_length"),
                with_length(
                    builder,
                    [*loop(), _segment_append(builder, builder.use("__array_bytes"))],
                    _checked_length(builder, builder.use("__array_length")),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(1)),
            builder.sequence(
                builder.let("count", builder.field(node_kind, "count")),
                code_snippet(
                    builder,
                    builder.sequence(
                        *loop(),
                        builder.if_only(
                            builder.not_(
                                builder.equal(
                                    builder.use("__array_length"), usize(builder, lower_use(builder, "count"))
                                )
                            ),
                            throw(
                                builder,
                                "count",
                                [
                                    ("length", builder.use("__array_length")),
                                    ("expected", usize(builder, lower_use(builder, "count"))),
                                ],
                            ),
                        ),
                        _segment_append(builder, builder.use("__array_bytes")),
                    ),
                ),
            ),
        ),
        code_snippet(builder, builder.sequence(*loop(), _segment_append(builder, builder.use("__array_bytes")))),
    )


def _enum_write(builder):
    """An enum: the value matched by variant (in place: a union hands its payload out leaving itself as it is; one
    match built as an expression, `expr_match`, so every arm's stores join the match's branches): a variant's payload
    is its scope's root (bound by the root's name), the scope written into the enum's segment, and the variant's tag
    the tag port's value (the default's tag what its tag node's port holds once its scope's values are made)."""
    expr_type = builder.module_builder.types_expr()

    def case(*statements):
        """A case: `statements`."""
        return builder.push(
            builder.use("cases"),
            builder.call(
                builder.eval_builtin("expr_match_branch"),
                builder.record(
                    entry("condition", builder.stage(builder.lower(builder.use("variant_name")))),
                    entry("body", builder.stage(builder.sequence(*statements))),
                ),
            ),
        )

    def root(wrap):
        return builder.module_builder.bind_key(lower_use(builder, "variants_root_key"), wrap(builder.use("__payload")))

    def by_box(make_case):
        """Host: the case with the payload read through its box when the variant's scope root net is held as one,
        else as it is (`make_case(root)` the case over the root binding statement)."""
        return builder.if_else(
            _box_has(builder, builder.use("variants_root_net")),
            make_case(root(lambda value: _unboxed(builder, builder.use("variants_root_net"), value))),
            make_case(root(lambda value: value)),
        )

    def literal_tag(kind):
        return [
            builder.let("__tag_value", _constant_value(builder, kind, "tag_type")),
            _port_assign(builder, "port_tag", builder.use("__tag_value"), True),
        ]

    return builder.sequence(
        *_port(builder, "port_tag", "tag"),
        *_port(builder, "port_output", "output"),
        *_type_lets(builder, "port_tag", "tag_type"),
        *_lend_lets(builder, "port_output", "output_lent"),
        builder.let("cases", builder.list_new(builder.module_builder.builtin("types", "expr_match_branch"))),
        builder.foreach(
            builder.field(builder.use("node"), "default"),
            "default_entry",
            builder.sequence(
                *_element_lets(builder, builder.field(builder.use("default_entry"), "element"), "variants", True),
                builder.let(
                    "variant_name",
                    builder.call_method_no_argument(builder.field(builder.use("default_entry"), "variant"), "name"),
                ),
                builder.let(
                    "port_dummy",
                    inarybay_call(
                        builder,
                        "port_named",
                        builder.field(builder.use("default_entry"), "dummy"),
                        builder.string("output"),
                    ),
                ),
                by_box(
                    lambda root_statement: case(
                        root_statement,
                        builder.let(
                            "__varint_bytes",
                            constant_call(
                                builder,
                                "generate_scope_tag",
                                lower_use(builder, "codec"),
                                lower_bound_key(builder, "variants"),
                                lower_key(builder, "port_dummy"),
                                lower_bound_key(builder, "scope"),
                                lower_bound_key(builder, "port_tag"),
                            ),
                        ),
                        _segment_append(builder, builder.use("__varint_bytes")),
                    )
                ),
            ),
        ),
        builder.let("variant_index", builder.int_of(0)),
        builder.foreach(
            builder.field(builder.use("node"), "variants"),
            "node_variant",
            builder.sequence(
                builder.let(
                    "variant_name",
                    builder.call_method_no_argument(builder.field(builder.use("node_variant"), "variant"), "name"),
                ),
                by_constant_value(
                    builder,
                    builder.field(builder.use("node_variant"), "tag"),
                    lambda kind: builder.sequence(
                        *_literals(builder, kind, builder.use("variant_index")),
                        builder.if_else(
                            builder.equal(
                                builder.field(builder.field(builder.use("node_variant"), "element"), "len"),
                                builder.int_of(0),
                            ),
                            case(
                                *literal_tag(kind),
                                builder.let("__varint_bytes", bytes_new(builder)),
                                builder.call(builder.field(builder.use("__varint_bytes"), "move"), builder.tuple()),
                            ),
                            builder.sequence(
                                *_element_lets(
                                    builder,
                                    builder.call_method(
                                        builder.field(builder.use("node_variant"), "element"), "get", builder.int_of(0)
                                    ),
                                    "variants",
                                    True,
                                ),
                                by_box(
                                    lambda root_statement: case(
                                        root_statement,
                                        builder.let("__varint_bytes", _run(builder, "variants", True)),
                                        *literal_tag(kind),
                                        _segment_append(builder, builder.use("__varint_bytes")),
                                    )
                                ),
                            ),
                        ),
                    ),
                ),
                builder.increment(builder.use("variant_index")),
            ),
        ),
        return_code(
            builder,
            unwrap_code_value_method(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.call(
                        builder.eval_builtin("expr_match"),
                        builder.record(
                            entry("loc", loc(builder)),
                            entry("base", builder.stage(_port_value_lent(builder, "port_output", "output_lent_lent"))),
                            entry("element_key", builder.stage(builder.string("__payload"))),
                            entry("cases", builder.use("cases")),
                            entry("fallback", builder.option_none(expr_type)),
                        ),
                    ),
                ),
            ),
        ),
    )


def _object_write(builder):
    """An object: each field's value is the field of the object's value (assigned where a field feeds a range or is
    checked against a derived value)."""
    return builder.sequence(
        *_port(builder, "port_output", "output"),
        *_type_lets(builder, "port_output", "output_type"),
        builder.let("codes", builder.list_new(code_type(builder))),
        builder.foreach(
            builder.field(builder.use("node"), "fields"),
            "node_field",
            builder.sequence(
                *keyed_let(builder, "field_port", builder.field(builder.use("node_field"), "port")),
                builder.let(
                    "field_key",
                    key(
                        builder,
                        builder.call_method_no_argument(builder.field(builder.use("node_field"), "field"), "name"),
                    ),
                ),
                *assign_does(builder, "field_port", True),
                builder.if_only(
                    builder.use("assignment_happens"),
                    push_code(
                        builder,
                        "codes",
                        snippet(
                            builder,
                            _port_assign(
                                builder,
                                "field_port",
                                builder.module_builder.field(
                                    _port_value(builder, "port_output", True), lower_use(builder, "field_key")
                                ),
                                True,
                            ),
                        ),
                    ),
                ),
            ),
        ),
        return_code(builder, sequence_codes(builder, builder.use("codes"))),
    )


# --- writing: the stream phase ---


# The node kinds whose segment the stream phase appends to the scope's output as it is (`_stream_held`).
STREAM_HELD_KINDS = ["fixed_range", "varint", "array", "enum_", "option", "sized", "captured", "call", "serial_custom"]


def _stream_held(builder):
    """Host statement: for a node of the `STREAM_HELD_KINDS`, its segment appended to the scope's output."""
    return builder.if_only(
        variant_is(builder, builder.field(builder.use("node"), "kind"), *STREAM_HELD_KINDS),
        code_snippet(builder, _segment_stream(builder)),
    )


def _stream_arms(builder):
    """The stream phase of the other node kinds (`_stream_held`)."""
    node_kind = builder.use("__kind_payload")

    def fixup(end, position):
        """Snippet statements: the node's segment appended to the stream root's fixups (`pos` a usize; the record's
        layout: inarybay_llvm_rt's `inarybay_fixups_length`)."""
        return [
            builder.let("__fixup_offset", builder.field(builder.use("__fixups"), "len")),
            builder.call(
                builder.field(builder.use("__fixups"), "zeroed"),
                builder.module_builder.operator_add(builder.use("__fixup_offset"), builder.number(FIXUP_HEADER_SIZE)),
            ),
            *[
                dynamic_call(
                    builder,
                    "inarybay_put_uint",
                    builder.module_builder.operator_add(
                        builder.module_builder.field(builder.use("__fixups"), module_binding(builder, "vec_data_key")),
                        builder.module_builder.operator_add(builder.use("__fixup_offset"), builder.number(offset)),
                    ),
                    usize(builder, builder.number(width)),
                    _false(builder),
                    wrap(builder, value, module_binding(builder, "type_u64")),
                )
                for offset, width, value in [
                    (0, 1, _true(builder) if end else _false(builder)),
                    (1, 8, position),
                    (9, 8, builder.field(field(builder, state(builder), "segment_slot_key"), "len")),
                ]
            ],
            builder.call(
                builder.field(builder.use("__fixups"), "extend"),
                builder.call(
                    builder.field(field(builder, state(builder), "segment_slot_key"), "slice"), builder.tuple()
                ),
            ),
        ]

    def with_segment(*statements):
        return code_snippet(builder, builder.sequence(*statements))

    def region(room):
        return throw(
            builder,
            "region",
            [("length", builder.field(field(builder, state(builder), "segment_slot_key"), "len")), ("room", room)],
        )

    return [
        (
            "dynamic_bytes",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                code_snippet(builder, _extend(builder, _port_value(builder, "port_output", True))),
            ),
        ),
        (
            "remaining_bytes",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                code_snippet(builder, _extend(builder, _port_value(builder, "port_output", True))),
            ),
        ),
        (
            "delimited_bytes",
            builder.sequence(
                *_port(builder, "port_output", "output"),
                *literal_lets(builder, builder.int_of(-1)),
                code_snippet(
                    builder,
                    builder.sequence(
                        _extend(builder, _port_value(builder, "port_output", True)),
                        *_append(builder, builder.use("__output"), literal_pointer(builder), literal_length(builder)),
                    ),
                ),
            ),
        ),
        (
            "align",
            builder.sequence(
                builder.let("alignment", builder.field(node_kind, "alignment")),
                builder.let("alignment_shift", builder.field(node_kind, "shift")),
                code_snippet(
                    builder,
                    builder.sequence(
                        builder.let("__padding", _pad(builder, builder.field(builder.use("__output"), "len"))),
                        builder.call(
                            builder.field(builder.use("__output"), "zeroed"),
                            builder.module_builder.operator_add(
                                builder.field(builder.use("__output"), "len"), builder.use("__padding")
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "at",
            builder.sequence(
                *_port(builder, "port_position", "pos"),
                *_count_lets(
                    builder, "__count_number", _port_value(builder, "port_position", True), "port_position", True
                ),
                builder.if_else(
                    builder.field(node_kind, "end"),
                    with_segment(
                        _count(builder, "__root_offset", "__count_number"),
                        builder.if_only(
                            builder.module_builder.operator_gt(
                                builder.field(field(builder, state(builder), "segment_slot_key"), "len"),
                                builder.use("__root_offset"),
                            ),
                            region(builder.use("__root_offset")),
                        ),
                        *fixup(True, builder.use("__root_offset")),
                    ),
                    with_segment(
                        _count(builder, "__root_offset", "__count_number"), *fixup(False, builder.use("__root_offset"))
                    ),
                ),
            ),
        ),
        (
            "scan_back",
            builder.sequence(
                builder.let(
                    "maximum_distance",
                    builder.call_method(
                        builder.field(node_kind, "max_distance"), "wrap", builder.module_builder.types_int()
                    ),
                ),
                with_segment(
                    builder.if_only(
                        builder.module_builder.operator_gt(
                            builder.field(field(builder, state(builder), "segment_slot_key"), "len"),
                            usize(builder, lower_use(builder, "maximum_distance")),
                        ),
                        region(usize(builder, lower_use(builder, "maximum_distance"))),
                    ),
                    *fixup(True, builder.field(field(builder, state(builder), "segment_slot_key"), "len")),
                ),
            ),
        ),
    ]


# --- node functions ---


def function_arguments(builder, top):
    """`generate_arguments((codec, scope, node, mode))`: the argument record of the node's function (see
    ARGUMENT_MODES): a procedure's call `(__data, __end, __position, <parameters>)` reading, `(value, <parameters>)`
    writing; a function's `{node_context, inputs, context, new_bytes}` and kin (`inputs`/`context` the value of a single
    port, a tuple of several, `()` for none; a custom node's read inputs taken: a dropping one moved out of its slot
    (the function owns it), a plain one copied; `new_bytes` the codec's byte vec constructor (an owner out), for a
    function making bytes or text; a custom node's `types`, `constructors` and `lists` (`model_code_values`), for a
    function making a list, an object or a union value of the model; a serial function's input `data` (at the position)
    and `length` (what remains of the region), its output `out`, the segment's buffer `__writer_inner`).
    `generate_results((codec, scope, node, result))`: a writing function's result stored to the node's inputs (one
    value, or each element of a tuple); `generate_spread((codec, scope, node, r))` the elements of the tuple `r` (a
    binding) stored."""
    constkey_type = builder.module_builder.types_constkey()

    def put(name, code_value):
        return builder.call_method(
            builder.use("result_fields"),
            "put",
            builder.tuple(
                key(builder, builder.string(name)),
                builder.eresult_ok(builder.module_builder.types_code_value(), code_value),
            ),
        )

    def put_index(index_expr, code_value):
        return builder.call_method(
            builder.use("result_fields"),
            "put",
            builder.tuple(
                builder.call(
                    builder.eval_builtin("constkey_int"),
                    builder.call_method(index_expr, "wrap", builder.module_builder.types_long()),
                ),
                builder.eresult_ok(builder.module_builder.types_code_value(), code_value),
            ),
        )

    def context_value():
        """Host: the code value of the node context (writing, `__write`, at the pass's position, else at
        `__position`)."""

        def at(writing):
            return snippet(
                builder,
                builder.module_builder.as_(
                    builder.record(
                        entry(
                            "node",
                            builder.module_builder.field(
                                builder.call(lower_use(builder, "node_id"), builder.tuple()), builder.number(0)
                            ),
                        ),
                        entry("offset", position(builder, None if writing else builder.use("__position"))),
                    ),
                    module_binding(builder, "type_context"),
                ),
            )

        return builder.if_else(builder.use("__write"), at(True), at(False))

    def tuple_code_value(ports_expr, write, take=False):
        """Host: the code value of the ports' values: the value itself for one port, a tuple for several, `()` for none.
        With `write`, in a writing mode (`__write`), each value is lent as its net's `lent` type (`_port_value_lent`: a
        dropping value read in place, an array's element say, is a borrow the function binds; a plain one a copy);
        reading, the stored value is already a
        reference or a copy (generate_value's `held`), or with `take` (a custom node's inputs: the raw form the function
        presents, which nothing reads after it) a dropping value is the function's own (`generate_take`: moved out of
        its slot, so the function moves its parts into what it yields), a plain one a copy."""

        def port_code_value(port_binding):
            if take:
                value_type = builder.call_method_no_argument(
                    builder.call_method(
                        builder.use("codec"), "information", inarybay_call(builder, "net_of", builder.use(port_binding))
                    ),
                    "type",
                )
                return builder.if_else(
                    builder.field(
                        builder.call(
                            builder.module_builder.eval_aspect_lookup(),
                            builder.tuple(value_type, builder.lower(builder.use("drop_aspect")), xx(builder)),
                        ),
                        "is_some",
                    ),
                    snippet(builder, _port_take(builder, port_binding)),
                    snippet(
                        builder,
                        constant_call(
                            builder,
                            "generate_value",
                            lower_use(builder, "codec"),
                            lower_bound_key(builder, "scope"),
                            lower_bound_key(builder, port_binding),
                            builder.boolean(False),
                        ),
                    ),
                )
            read = snippet(
                builder,
                constant_call(
                    builder,
                    "generate_value",
                    lower_use(builder, "codec"),
                    lower_bound_key(builder, "scope"),
                    lower_bound_key(builder, port_binding),
                    builder.boolean(False),
                ),
            )
            if not write:
                return read
            return builder.if_else(
                builder.use("__write"),
                builder.module_builder.labeled(
                    "__lent_view",
                    builder.sequence(
                        *_lend_lets(builder, port_binding, "port_lent"),
                        builder.module_builder.return_to(
                            "__lent_view", snippet(builder, _port_value_lent(builder, port_binding, "port_lent_lent"))
                        ),
                    ),
                ),
                read,
            )

        return builder.module_builder.labeled(
            "__tuple_value",
            builder.sequence(
                builder.let("__ports", ports_expr),
                builder.if_only(
                    builder.equal(builder.field(builder.use("__ports"), "len"), builder.int_of(0)),
                    builder.module_builder.return_to("__tuple_value", snippet(builder, builder.tuple())),
                ),
                builder.if_only(
                    builder.equal(builder.field(builder.use("__ports"), "len"), builder.int_of(1)),
                    builder.sequence(
                        *keyed_let(
                            builder,
                            "__position_initial",
                            builder.call_method(builder.use("__ports"), "get", builder.int_of(0)),
                        ),
                        builder.module_builder.return_to("__tuple_value", port_code_value("__position_initial")),
                    ),
                ),
                builder.let(
                    "__parts",
                    builder.map_new(
                        constkey_type,
                        builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
                    ),
                ),
                builder.let("__index", builder.int_of(0)),
                builder.foreach(
                    builder.use("__ports"),
                    "__parameter_item",
                    builder.sequence(
                        key_let(builder, "__parameter_item"),
                        builder.call_method(
                            builder.use("__parts"),
                            "put",
                            builder.tuple(
                                builder.call(
                                    builder.eval_builtin("constkey_int"),
                                    builder.call_method(
                                        builder.use("__index"), "wrap", builder.module_builder.types_long()
                                    ),
                                ),
                                builder.eresult_ok(
                                    builder.module_builder.types_code_value(), port_code_value("__parameter_item")
                                ),
                            ),
                        ),
                        builder.increment(builder.use("__index")),
                    ),
                ),
                builder.module_builder.return_to("__tuple_value", record_target(builder, builder.use("__parts"))),
            ),
        )

    def inputs(write, take=False):
        return tuple_code_value(inarybay_call(builder, "inputs_of", builder.use("node")), write, take)

    def model_code_values():
        """Host statements: a custom node's `types`, `constructors` and `lists` (every one a record of constants lowered
        in, empty when the model has none): `types` the llvm type of each named type of the model by name;
        `constructors` the constructors of each union's variants, by union name then variant name (a function over the
        payload, as `new_bytes` is one over `()`); `lists` the constructors of the node's list-typed ports' vecs by port
        name (`output` the value's)."""
        code_value_result_type = builder.call(
            builder.module_builder.types_eresult(), builder.module_builder.types_code_value()
        )
        true_ = builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())
        false_ = builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool())

        def put_in(map_name, key_expr, code_value):
            return builder.call_method(
                builder.use(map_name),
                "put",
                builder.tuple(
                    key(builder, key_expr), builder.eresult_ok(builder.module_builder.types_code_value(), code_value)
                ),
            )

        return [
            builder.let("__model_types", builder.map_new(constkey_type, code_value_result_type)),
            builder.let("__model_constructors", builder.map_new(constkey_type, code_value_result_type)),
            builder.foreach(
                builder.call_method_no_argument(
                    builder.call_method_no_argument(builder.use("codec_graph"), "model"), "handles"
                ),
                "__model_handle",
                builder.sequence(
                    put_in(
                        "__model_types",
                        builder.call_method_no_argument(builder.use("__model_handle"), "name"),
                        snippet(
                            builder,
                            builder.lower(
                                builder.call_method(builder.use("codec_graph"), "type", builder.use("__model_handle"))
                            ),
                        ),
                    ),
                    builder.match_of(
                        builder.call_method_no_argument(builder.use("__model_handle"), "kind"),
                        "__model_kind",
                        builder.sequence(),
                        entry(
                            "union",
                            builder.sequence(
                                builder.let("__model_variants", builder.map_new(constkey_type, code_value_result_type)),
                                builder.foreach(
                                    builder.call_method_no_argument(builder.use("__model_handle"), "variants"),
                                    "__model_variant",
                                    put_in(
                                        "__model_variants",
                                        builder.call_method_no_argument(builder.use("__model_variant"), "name"),
                                        snippet(
                                            builder,
                                            builder.lower(
                                                builder.call_method(
                                                    builder.use("codec_graph"),
                                                    "constructor",
                                                    builder.use("__model_variant"),
                                                )
                                            ),
                                        ),
                                    ),
                                ),
                                put_in(
                                    "__model_constructors",
                                    builder.call_method_no_argument(builder.use("__model_handle"), "name"),
                                    record_target(builder, builder.use("__model_variants")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            put("types", record_target(builder, builder.use("__model_types"))),
            put("constructors", record_target(builder, builder.use("__model_constructors"))),
            builder.let("__model_lists", builder.map_new(constkey_type, code_value_result_type)),
            builder.foreach(
                builder.field(builder.use("node"), "ports"),
                "__model_part",
                builder.sequence(
                    builder.let(
                        "__model_ref",
                        inarybay_call(
                            builder,
                            "port_type_ref",
                            builder.call_method(
                                builder.field(inarybay_call(builder, "net_of", builder.use("__model_part")), "type"),
                                "get",
                                builder.int_of(0),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.match_of(
                            builder.call_method_no_argument(builder.use("__model_ref"), "view"),
                            "__model_ref_view",
                            false_,
                            entry("list", true_),
                        ),
                        builder.sequence(
                            _information(builder, "list_of", builder.use("__model_ref"), "__model_list_information"),
                            put_in(
                                "__model_lists",
                                builder.field(builder.use("__model_part"), "name"),
                                snippet(
                                    builder,
                                    builder.lower(
                                        builder.call_method_no_argument(builder.use("__model_list_information"), "new")
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            put("lists", record_target(builder, builder.use("__model_lists"))),
        ]

    def contexts(write):
        return tuple_code_value(inarybay_call(builder, "contexts_of", builder.use("node")), write)

    def mode(mode_name, *statements):
        return builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(ARGUMENT_MODES[mode_name])), builder.sequence(*statements)
        )

    record_value = record_target(builder, builder.use("result_fields"))

    def parameters(first, write):
        """Host: the procedure's parameters, the call's elements from `first` on."""
        return [
            builder.let(
                "procedure",
                builder.match_of(
                    builder.field(builder.use("node"), "kind"),
                    "__call_kind",
                    builder.module_builder.panic(builder.string("inarybay_llvm: not a call node")),
                    entry("call", builder.field(builder.use("__call_kind"), "procedure")),
                ),
            ),
            builder.let("parameter_index", builder.int_of(first)),
            builder.foreach(
                builder.field(builder.use("procedure"), "parameters"),
                "parameter_port",
                builder.sequence(
                    builder.let(
                        "call_parameter",
                        inarybay_call(
                            builder,
                            "port_named",
                            builder.use("node"),
                            builder.field(builder.use("parameter_port"), "name"),
                        ),
                    ),
                    put_index(
                        builder.use("parameter_index"),
                        snippet(
                            builder,
                            constant_call(
                                builder,
                                "generate_value",
                                lower_use(builder, "codec"),
                                lower_bound_key(builder, "scope"),
                                lower_key(builder, "call_parameter"),
                                builder.boolean(write),
                            ),
                        ),
                    ),
                    builder.increment(builder.use("parameter_index")),
                ),
            ),
        ]

    output_mutable = snippet(
        builder, builder.module_builder.as_(builder.use("__writer_inner"), lower_use(builder, "bytes_mutable"))
    )
    # the written value, lent (the modes passing it bind its port and lend type first)
    value_lets = [
        *_port(builder, "port_output", "output"),
        *_lend_lets(builder, "port_output", "output_type"),
    ]
    value = snippet(builder, _port_value_lent(builder, "port_output", "output_type_lent"))
    constant_function_implementation(
        builder,
        top,
        "generate_arguments",
        body(
            builder,
            *arguments(
                builder,
                "generate_arguments",
                [("codec", "codec"), ("scope", "scope"), ("node", "node"), ("mode", "int")],
            ),
            _node_id_let(builder),
            builder.let("codec_graph", builder.call_method_no_argument(builder.use("codec"), "graph")),
            builder.let(
                "bytes_mutable",
                builder.call_method_no_argument(builder.call_method_no_argument(builder.use("codec"), "bytes"), "mut"),
            ),
            builder.let(
                "new_bytes",
                builder.call_method_no_argument(builder.call_method_no_argument(builder.use("codec"), "bytes"), "new"),
            ),
            builder.let(
                "result_fields",
                builder.map_new(
                    constkey_type,
                    builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
                ),
            ),
            # a function (not a procedure's call) can make byte vecs: the codec's constructor and adopting type
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("mode"), builder.int_of(ARGUMENT_MODES["serial_read"])),
                put("new_bytes", snippet(builder, lower_use(builder, "new_bytes"))),
            ),
            mode(
                "call_read",
                put_index(builder.int_of(0), snippet(builder, builder.use("__data"))),
                put_index(builder.int_of(1), snippet(builder, builder.use("__end"))),
                put_index(builder.int_of(2), snippet(builder, builder.use("__position"))),
                *parameters(3, False),
            ),
            # (a procedure with no parameter takes the value alone: a call's single argument is the value itself)
            mode(
                "call_write",
                *value_lets,
                *parameters(1, True),
                builder.if_only(
                    builder.equal(
                        builder.field(builder.field(builder.use("procedure"), "parameters"), "len"), builder.int_of(0)
                    ),
                    return_code(builder, value),
                ),
                put_index(builder.int_of(0), value),
            ),
            # the other modes' fields, in one order (a mode puts a subset of them); writing modes lend the values
            builder.let("__write", modes_any(builder, ARGUMENT_MODES, *WRITE_MODES)),
            builder.if_only(modes_any(builder, ARGUMENT_MODES, *CONTEXT_MODES), put("node_context", context_value())),
            builder.if_only(
                modes_any(builder, ARGUMENT_MODES, "serial_read"),
                builder.sequence(
                    put("data", snippet(builder, _here(builder))),
                    put(
                        "length",
                        snippet(
                            builder,
                            builder.module_builder.operator_sub(builder.use("__end"), builder.use("__position")),
                        ),
                    ),
                ),
            ),
            builder.if_only(modes_any(builder, ARGUMENT_MODES, "serial_write"), put("out", output_mutable)),
            builder.if_only(
                modes_any(builder, ARGUMENT_MODES, "serial_write", "custom_write"),
                builder.sequence(*value_lets, put("value", value)),
            ),
            builder.if_only(
                modes_any(builder, ARGUMENT_MODES, "serial_read", "computed_check"), put("inputs", inputs(False))
            ),
            builder.if_only(modes_any(builder, ARGUMENT_MODES, "custom_read"), put("inputs", inputs(False, True))),
            # `check` takes its contexts as its inputs
            builder.if_only(
                modes_any(builder, ARGUMENT_MODES, *CONTEXT_MODES),
                builder.sequence(
                    builder.let("__contexts", contexts(True)),
                    builder.if_else(
                        modes_any(builder, ARGUMENT_MODES, "check"),
                        put("inputs", builder.use("__contexts")),
                        put("context", builder.use("__contexts")),
                    ),
                ),
            ),
            builder.if_only(
                modes_any(builder, ARGUMENT_MODES, "custom_read", "custom_write"),
                builder.sequence(*model_code_values()),
            ),
            return_code(builder, record_value),
        ),
    )
    result = graft(builder, builder.use("result"))
    constant_function_implementation(
        builder,
        top,
        "generate_results",
        body(
            builder,
            *arguments(
                builder,
                "generate_results",
                [("codec", "codec"), ("scope", "scope"), ("node", "node"), ("result", None)],
            ),
            builder.let("inputs_list", inarybay_call(builder, "inputs_of", builder.use("node"))),
            builder.if_only(
                builder.equal(builder.field(builder.use("inputs_list"), "len"), builder.int_of(1)),
                builder.sequence(
                    builder.let(
                        "first_input", builder.call_method(builder.use("inputs_list"), "get", builder.int_of(0))
                    ),
                    code_snippet(
                        builder,
                        constant_call(
                            builder,
                            "generate_assign",
                            lower_use(builder, "codec"),
                            lower_bound_key(builder, "scope"),
                            lower_key(builder, "first_input"),
                            result,
                            builder.boolean(True),
                        ),
                    ),
                ),
            ),
            code_snippet(
                builder,
                builder.sequence(
                    builder.let("__result", result),
                    constant_call(
                        builder,
                        "generate_spread",
                        lower_use(builder, "codec"),
                        lower_bound_key(builder, "scope"),
                        lower_bound_key(builder, "node"),
                        builder.use("__result"),
                    ),
                ),
            ),
        ),
    )
    constant_function_implementation(
        builder,
        top,
        "generate_spread",
        body(
            builder,
            *arguments(
                builder,
                "generate_spread",
                [("codec", "codec"), ("scope", "scope"), ("node", "node"), ("scope_result", None)],
            ),
            builder.let("codes", builder.list_new(code_type(builder))),
            builder.let("i", builder.int_of(0)),
            builder.foreach(
                inarybay_call(builder, "inputs_of", builder.use("node")),
                "parameter_index",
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
                                    "__result_index",
                                    builder.module_builder.field(
                                        graft(builder, builder.use("scope_result")), lower_use(builder, "input_key")
                                    ),
                                ),
                                constant_call(
                                    builder,
                                    "generate_assign",
                                    lower_use(builder, "codec"),
                                    lower_bound_key(builder, "scope"),
                                    lower_key(builder, "parameter_index"),
                                    builder.use("__result_index"),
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
