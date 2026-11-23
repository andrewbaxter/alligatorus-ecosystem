"""inarybay-llvm.atz, part three: each node's code, `gen_node((codec, scope, node, pass))` (the pass reading,
writing's value phase or its stream phase), and the argument records of a node's function (`gen_args`) and the
spreading of a writing function's result over the node's inputs (`gen_results`, `gen_spread`). See
inarybay_llvm.py for the module's description.

Reading, a node's code reads the input at `__pos` (the region ends at `__end`; `__rbase` is where the stream root's
region starts, `__tail` how far before its end a positioned region reached, where the root is isolated); writing,
the value phase makes each serial node's segment (or nothing, when the stream phase writes the value itself) and the
stream phase appends the segments to `__out` (regions placed at a position go to the stream root's fixups, `__fx`).
A written value is bound only as a borrow (cast to its borrow type): the in-place use of an owned field or element is
not bindable.
"""

from ..eco_mb import entry
from ..target_mb import (
    and_bool,
    aspect_interface,
    is_equal,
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
from .gen import by_constant_value, cf_impl
from .iby_snip import (
    constant_call,
    snippet,
    arguments,
    inarybay_field,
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
from .inarybay_llvm_gen import (
    READ,
    WRITE,
    llvm_binding,
    module_binding,
    dynamic_call,
    assign_does,
    bytes_lets,
    bytes_new,
    codec_spec,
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
from .inarybay_llvm_rt import FIXUP_HEADER_SIZE

# gen_args modes: what the node's function is called for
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
            builder.string("__iby_tag"), builder.call(builder.eval_builtin("constkey_canonical"), key(builder, uid))
        ),
    )


def _true(builder):
    return builder.module_builder.as_(builder.boolean(True), module_binding(builder, "t_i1"))


def _false(builder):
    return builder.module_builder.as_(builder.boolean(False), module_binding(builder, "t_i1"))


def _host_boolean(builder, value):
    """A host boolean."""
    return builder.module_builder.as_(builder.boolean(value), builder.module_builder.types_bool())


def _port(builder, binding, name):
    return builder.let(binding, inarybay_call(builder, "port_named", builder.use("node"), builder.string(name)))


def _port_value(builder, port_binding, write):
    return constant_call(
        builder,
        "gen_val",
        lower_use(builder, "codec"),
        lower_key(builder, "scope"),
        lower_key(builder, port_binding),
        builder.boolean(bool(write)),
    )


def _port_value_lent(builder, port_binding, ref_binding):
    """Writing: the port's value lent as the type the host local `ref_binding` holds (`_lend_lets`)."""
    return builder.module_builder.as_(_port_value(builder, port_binding, True), lower_use(builder, ref_binding))


def _port_take(builder, port_binding):
    return constant_call(
        builder, "gen_take", lower_use(builder, "codec"), lower_key(builder, "scope"), lower_key(builder, port_binding)
    )


def _port_assign(builder, port_binding, value, write):
    """Snippet: `value` assigned to the port in the pass."""
    return constant_call(
        builder,
        "gen_assign",
        lower_use(builder, "codec"),
        lower_key(builder, "scope"),
        lower_key(builder, port_binding),
        value,
        builder.boolean(bool(write)),
    )


def _type_lets(builder, port_binding, bind):
    """Host lets: the type of the port's net's value as `bind`, its ref as `bind_ref`."""
    return [
        builder.let(bind + "_net", inarybay_call(builder, "net_of", builder.use(port_binding))),
        builder.let(
            bind + "_ref",
            inarybay_call(
                builder,
                "ptype_ref",
                builder.call_method(builder.field(builder.use(bind + "_net"), "type"), "get", builder.int_of(0)),
            ),
        ),
        builder.let(
            bind,
            builder.call_method_no_argument(
                builder.call_method(builder.use("codec"), "info", builder.use(bind + "_net")), "type"
            ),
        ),
    ]


def _lend_lets(builder, port_binding, bind):
    """Host lets: `_type_lets`, and the type the port's value is lent as (`bind_b`: the net's `lent`, one type per net:
    inarybay_llvm_gen.build)."""
    return [
        *_type_lets(builder, port_binding, bind),
        builder.let(
            bind + "_b",
            builder.call_method_no_argument(
                builder.call_method(builder.use("codec"), "info", builder.use(bind + "_net")), "lent"
            ),
        ),
    ]


def _length_lets(builder, port_binding):
    """Host lets for a length port: its assignment `lmode`, its int's type `lt`, `lsigned` and `lbits`, and `lvbits`,
    the bits a value of it has (its width less the sign bit when signed)."""
    panic = builder.module_builder.panic(builder.string("inarybay-llvm: a length that is not an integer"))
    return [
        builder.let(
            "lmode", inarybay_call(builder, "assign_mode", builder.use(port_binding), _host_boolean(builder, True))
        ),
        *_int_lets(builder, port_binding, panic),
    ]


def _int_lets(builder, port_binding, panic):
    """Host lets for an int port (`panic` when it is not an int): its type `lt`, `lsigned`, `lbits` and `lvbits` (the
    bits a value of it has: its width less the sign bit when signed)."""
    view = builder.call_method_no_argument(builder.use("lt_ref"), "view")
    return [
        *_type_lets(builder, port_binding, "lt"),
        builder.let(
            "lsigned", builder.match_of(view, "__li", panic, entry("int", builder.field(builder.use("__li"), "signed")))
        ),
        builder.let(
            "lbits", builder.match_of(view, "__li", panic, entry("int", builder.field(builder.use("__li"), "bits")))
        ),
        builder.let(
            "lvbits",
            builder.if_else(
                builder.use("lsigned"),
                builder.module_builder.operator_sub(builder.use("lbits"), builder.int_of(1)),
                builder.use("lbits"),
            ),
        ),
    ]


def _checked_length(builder, length_expr):
    """Snippet statements assigning the length `length_expr` (a usize) to the port `p_len` (`_length_lets` bound): the
    one conversion of a length to a length field, a range error when it does not fit the port's integer (its `lvbits`;
    the wrap of a usize to u64 widens on every triple, so it is exact)."""
    return [
        builder.let("__ln", wrap(builder, length_expr, module_binding(builder, "t_u64"))),
        builder.if_only(
            builder.not_(
                dynamic_call(builder, "iby_fits_u", builder.use("__ln"), i32(builder, lower_use(builder, "lvbits")))
            ),
            throw(
                builder,
                "range",
                [
                    ("value", wrap(builder, builder.use("__ln"), module_binding(builder, "t_i64"))),
                    ("bits", i32(builder, lower_use(builder, "lbits"))),
                ],
            ),
        ),
        builder.let("__lv", wrap(builder, builder.use("__ln"), lower_use(builder, "lt"))),
        _port_assign(builder, "p_len", builder.use("__lv"), True),
    ]


def _eof_check(builder, length_expr):
    """Snippet: an eof error when fewer than `length_expr` (a usize binding or constant: `_count`) bytes remain in the
    region."""
    return builder.if_only(
        builder.module_builder.operator_lt(
            builder.module_builder.operator_sub(builder.use("__end"), builder.use("__pos")), length_expr
        ),
        throw(builder, "eof", [("needed", length_expr)], builder.use("__pos")),
    )


def _count_lets(builder, count_binding, value, port_binding, write=False):
    """Host lets: `count_binding`, the code of the count or position `value` (an integer read from the input, yielded by
    a node function or, `write`, the value of a position field written) as a usize, grafted where it is used: the one
    conversion of a count field to a usize. The int port `port_binding` (None: a node function's count, its width not
    the codec's) unsigned of at most 32 bits widens losslessly on every triple (`as`); any other is checked: a
    `range` error (`bits` usize's width) unless it is 0 or more and fits a usize (and an i64), so no count is
    negative or wrapped where it is used (reading, at `__pos`)."""
    checked = snippet(builder, _checked_count(builder, value, write))
    if port_binding is None:
        return [builder.let(count_binding, checked)]
    panic = builder.module_builder.panic(builder.string("inarybay-llvm: a count that is not an integer"))
    widens = and_bool(
        builder,
        builder.not_(builder.use("lsigned")),
        builder.module_builder.operator_le(builder.use("lbits"), builder.int_of(32)),
    )
    return [
        *_int_lets(builder, port_binding, panic),
        builder.let(count_binding, builder.if_else(widens, snippet(builder, usize(builder, value)), checked)),
    ]


def _checked_count(builder, value, write):
    """Snippet: the count `value` as a usize, checked (`_count_lets`)."""
    count_value = builder.use("__cw")
    bits = i32(builder, module_binding(builder, "usize_bits"))
    return _valued(
        builder,
        "__cnt",
        builder.let("__cw", wrap(builder, value, module_binding(builder, "t_i64"))),
        builder.if_only(
            builder.not_(
                builder.if_else(
                    builder.module_builder.operator_lt(count_value, builder.number(0)),
                    _false(builder),
                    dynamic_call(
                        builder, "iby_fits_u", wrap(builder, count_value, module_binding(builder, "t_u64")), bits
                    ),
                )
            ),
            throw(builder, "range", [("value", count_value), ("bits", bits)], None if write else builder.use("__pos")),
        ),
        wrap(builder, count_value, module_binding(builder, "t_usize")),
    )


def _count(builder, bind, count_binding):
    """Snippet: `bind` (a usize) bound to the count `_count_lets` made as `count_binding`."""
    return builder.let(bind, graft(builder, builder.use(count_binding)))


def _advance(builder, length_expr):
    return builder.module_builder.set(
        builder.use("__pos"), builder.module_builder.operator_add(builder.use("__pos"), length_expr)
    )


def _here(builder):
    return builder.module_builder.operator_add(builder.use("__data"), builder.use("__pos"))


def _segment_append(builder, value):
    """Snippet: the bytes of `value` (a byte vec) appended to the node's segment (a field of the writing state, empty
    until then)."""
    return builder.call(
        builder.field(field(builder, state(builder), "ssk"), "extend"),
        builder.call(builder.field(value, "slice"), builder.tuple()),
    )


def _segment_stream(builder):
    """Snippet: the node's segment appended to the scope's output."""
    return _extend(builder, field(builder, state(builder), "ssk"))


def _extend(builder, value):
    """Snippet: the bytes of the byte vec `value` (a borrow or a binding) appended to the scope's output."""
    return builder.call(
        builder.field(builder.use("__out"), "extend"), builder.call(builder.field(value, "slice"), builder.tuple())
    )


def _run(builder, element_binding, write):
    """Snippet: the nested scope `element_binding` run: its block's value (reading: its root; writing: its buffer)."""
    return constant_call(
        builder,
        "gen_scope",
        lower_use(builder, "codec"),
        lower_key(builder, element_binding),
        builder.boolean(bool(write)),
    )


def _root_port(builder, element_binding, port_binding):
    """Host, writing: the nested scope's root is the value of the port `port_binding` of the node's scope (codec
    `rport`)."""
    return builder.call_method(
        builder.call_method_no_argument(builder.use("codec"), "rport"),
        "put",
        builder.tuple(
            key(builder, builder.field(builder.use(element_binding + "_rnet"), "uid")),
            builder.list_new(
                builder.module_builder.types_constkey(),
                key(builder, builder.field(builder.use("scope"), "uid")),
                key(builder, builder.field(builder.use(port_binding), "uid")),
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
    """Snippet: the value `value` of the net (the type itself) moved into a fresh box (themodel-llvm `box`), as its
    holder stores it; the net's handle and the graph lowered in."""
    uid_key = key(builder, builder.field(net_expr, "uid"))
    return builder.call(
        up(builder, builder.field(builder.use("tml"), "box")),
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
    the net's value is lent as (its netinfo's `lent`: a borrow of it when it drops), which a payload binding holds."""
    lent = builder.call_method_no_argument(builder.call_method(builder.use("codec"), "info", net_expr), "lent")
    return builder.module_builder.as_(builder.call(builder.field(value, "get"), builder.tuple()), builder.lower(lent))


def _element_lets(builder, element_expr, binding="elem"):
    """Host lets: the nested scope `binding`, its root port `binding_rp` and net `binding_rnet`, its root's binding name
    `binding_rk` (writing, a match binds the payload by it), its root's ref `binding_ref` and type `binding_t`."""
    return [
        builder.let(binding, element_expr),
        builder.let(binding + "_rp", inarybay_call(builder, "root_port", builder.use(binding))),
        builder.let(binding + "_rnet", inarybay_call(builder, "net_of", builder.use(binding + "_rp"))),
        builder.let(binding + "_rk", root_key(builder, builder.field(builder.use(binding + "_rnet"), "uid"))),
        builder.let(
            binding + "_ref",
            inarybay_call(
                builder,
                "ptype_ref",
                builder.call_method(builder.field(builder.use(binding + "_rnet"), "type"), "get", builder.int_of(0)),
            ),
        ),
        builder.let(
            binding + "_t",
            builder.call_method_no_argument(
                builder.call_method(builder.use("codec"), "info", builder.use(binding + "_rnet")), "type"
            ),
        ),
    ]


def _first_element(builder):
    return builder.call_method(builder.field(builder.use("node"), "element"), "get", builder.int_of(0))


def _info(builder, name, ref_expr, bind):
    """Host let: themodel-llvm's `name` info (`list_of`, `option_of`) of `ref_expr` as `bind`."""
    return builder.let(
        bind,
        themodel_llvm_call(
            builder,
            name,
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("graph", builder.use("gr")),
            entry("ref", ref_expr),
        ),
    )


def _make(builder, payload):
    """In a snippet: the union value of the variant `vh` over `payload` (themodel-llvm's `make`)."""
    return builder.call(
        up(builder, builder.field(builder.use("tml"), "make")),
        builder.tuple(lower_use(builder, "gr"), lower_use(builder, "vh"), payload),
    )


def _valued(builder, label, *statements):
    """A block yielding its last element (an `if` or `match` arm: a sequence ending in a value yields nothing)."""
    return builder.module_builder.labeled(
        label, builder.sequence(*statements[:-1], builder.module_builder.return_to(label, statements[-1]))
    )


def literal_lets(builder, which):
    """Host lets (`node`, `codec` bound): `lit_p`, the data dependency (a constant byte array of the module) holding
    a literal of the node: its own (`which` -1: a delimiter, a signature, a constant's text or bytes) or the tag of
    its variant `which` (an enum's), one dependency per literal of the codec (`codec.lits`, by the node and the
    index); `lit_n`, its length (`lit_dep`, a function of its own: inlined at every literal site it made `gen_node`'s
    body too large for one JVM method). Generated code reads it in place (`literal_pointer`, `literal_length`): no
    literal is built at run time."""
    return [
        builder.let(
            "__ld",
            builder.call(
                builder.lower(builder.use("lit_dep")), builder.tuple(builder.use("codec"), builder.use("node"), which)
            ),
        ),
        builder.let("lit_p", builder.module_builder.field(builder.use("__ld"), builder.number(0))),
        builder.let("lit_n", builder.module_builder.field(builder.use("__ld"), builder.number(1))),
    ]


def literal_function(builder, top):
    """`lit_dep((codec, node, which))`: the data dependency holding the node's literal `which` (literal_lets) and its
    length, made once per literal of the codec (`codec.lits`)."""
    ubyte_type = builder.module_builder.builtin("types", "ubyte")

    def canonical(uid):
        return builder.call(builder.eval_builtin("constkey_canonical"), key(builder, uid))

    literals = builder.call_method_no_argument(builder.use("codec"), "lits")

    def constant_value_bytes(constant_value):
        return builder.match_of(
            constant_value,
            "__lc",
            builder.module_builder.panic(builder.string("inarybay-llvm: a literal that is not text or bytes")),
            entry(
                "str",
                builder.foreach(
                    builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("__lc"), "v")),
                    "__sb",
                    builder.push(
                        builder.field(builder.use("lit"), "v"),
                        builder.call_method(builder.use("__sb"), "wrap", ubyte_type),
                    ),
                ),
            ),
            entry(
                "bytes",
                builder.module_builder.set(
                    builder.field(builder.use("lit"), "v"), builder.field(builder.use("__lc"), "v")
                ),
            ),
        )

    set_function(
        builder,
        top,
        "inarybay_llvm",
        "lit_dep",
        builder.tuple(
            builder.field(builder.use("codec"), "type"),
            inarybay_field(builder, "types", "node"),
            builder.module_builder.types_int(),
        ),
        builder.tuple(builder.module_builder.eval_value(), builder.module_builder.types_int()),
        builder.sequence(
            builder.let("codec", builder.module_builder.field(builder.use("arg"), builder.number(0))),
            builder.let("node", builder.module_builder.field(builder.use("arg"), builder.number(1))),
            builder.let("lit", builder.record(entry("v", builder.list_new(ubyte_type)))),
            builder.let("lit_w", builder.module_builder.field(builder.use("arg"), builder.number(2))),
            builder.if_else(
                builder.module_builder.operator_lt(builder.use("lit_w"), builder.int_of(0)),
                builder.match_of(
                    builder.field(builder.use("node"), "kind"),
                    "__lk",
                    builder.module_builder.panic(builder.string("inarybay-llvm: a node without a literal")),
                    entry(
                        "delimited_bytes",
                        builder.module_builder.set(
                            builder.field(builder.use("lit"), "v"), builder.field(builder.use("__lk"), "delimiter")
                        ),
                    ),
                    entry(
                        "scan_back",
                        builder.module_builder.set(
                            builder.field(builder.use("lit"), "v"), builder.field(builder.use("__lk"), "signature")
                        ),
                    ),
                    entry("const_", constant_value_bytes(builder.field(builder.use("__lk"), "value"))),
                ),
                constant_value_bytes(
                    builder.field(
                        builder.call_method(
                            builder.field(builder.use("node"), "variants"), "get", builder.use("lit_w")
                        ),
                        "tag",
                    )
                ),
            ),
            builder.let("lit_n", builder.field(builder.field(builder.use("lit"), "v"), "len")),
            builder.let(
                "lit_k",
                key(
                    builder,
                    builder.concatenate(
                        builder.string("l"),
                        canonical(builder.field(builder.use("node"), "uid")),
                        builder.string("/"),
                        builder.call_method_no_argument(builder.use("lit_w"), "to_string"),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.call_method(literals, "has", builder.use("lit_k"))),
                builder.sequence(
                    builder.let("lit_vs", builder.list_new(builder.module_builder.types_int())),
                    builder.foreach(
                        builder.field(builder.use("lit"), "v"),
                        "__lb",
                        builder.push(
                            builder.use("lit_vs"),
                            builder.call_method(builder.use("__lb"), "wrap", builder.module_builder.types_int()),
                        ),
                    ),
                    builder.call_method(
                        literals,
                        "put",
                        builder.tuple(
                            builder.use("lit_k"),
                            builder.call(
                                builder.lower(builder.field(builder.use("lib"), "data_dep")),
                                builder.record(
                                    entry(
                                        "name",
                                        builder.concatenate(
                                            builder.string("iby_lit_"), builder.field(builder.use("node"), "id")
                                        ),
                                    ),
                                    entry("elem", builder.lower(builder.use("t_u8"))),
                                    entry("values", builder.use("lit_vs")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.tuple(builder.call_method(literals, "get", builder.use("lit_k")), builder.use("lit_n"))
            ),
        ),
    )


def _literals(builder, kind, which):
    """Host lets of the constant's literal (`literal_lets`) when its kind holds one (text or bytes)."""
    return literal_lets(builder, which) if kind in ("str", "bytes") else []


def literal_pointer(builder):
    """Snippet: the pointer to the literal's bytes (`literal_lets` bound)."""
    return builder.call(lower_use(builder, "lit_p"), builder.tuple())


def literal_length(builder):
    """Snippet: the literal's length, a usize (`literal_lets` bound)."""
    return usize(builder, lower_use(builder, "lit_n"))


def _append(builder, destination, pointer, length):
    """Snippet statements appending the `length` bytes at `pointer` to the byte vec `destination` (a place)."""
    return [
        builder.let("__ao", builder.field(destination, "len")),
        builder.call(
            builder.field(destination, "zeroed"), builder.module_builder.operator_add(builder.use("__ao"), length)
        ),
        dynamic_call(
            builder,
            "iby_copy",
            builder.module_builder.operator_add(
                builder.module_builder.field(destination, module_binding(builder, "vec_data_key")), builder.use("__ao")
            ),
            pointer,
            length,
        ),
    ]


def _constant_condition(builder, kind, value):
    """Snippet: whether `value` (a snippet expression of the constant's type: a byte vec for text and bytes) equals
    the constant (`tvv` host local; text and bytes: the literal `literal_lets` bound)."""
    if kind == "int":
        return builder.equal(
            wrap(builder, value, module_binding(builder, "t_i64")),
            builder.module_builder.as_(lower_use(builder, "tvv"), module_binding(builder, "t_i64")),
        )
    if kind == "bool":
        return builder.equal(
            value, builder.module_builder.as_(lower_use(builder, "tvv"), module_binding(builder, "t_i1"))
        )
    return _valued(
        builder,
        "__cc",
        builder.let("__cx", value),
        dynamic_call(
            builder,
            "iby_bytes_eq",
            builder.module_builder.field(builder.use("__cx"), module_binding(builder, "vec_data_key")),
            builder.field(builder.use("__cx"), "len"),
            literal_pointer(builder),
            literal_length(builder),
        ),
    )


def _constant_value(builder, kind, type_binding):
    """Snippet: the constant as a value of the type bound as `type_binding` (text and bytes: a new owned byte vec, a
    copy of the literal `literal_lets` bound: the value is stored)."""
    if kind == "int":
        return builder.module_builder.as_(lower_use(builder, "tvv"), lower_use(builder, type_binding))
    if kind == "bool":
        return builder.module_builder.as_(lower_use(builder, "tvv"), module_binding(builder, "t_i1"))
    return _valued(
        builder,
        "__cv",
        *copy_bytes(builder, "__cvb", literal_pointer(builder), literal_length(builder)),
        taken(builder, builder.use("__cvb"), "btype"),
    )


def _loop(builder, label, condition, *statements):
    """In a snippet: `stmts` while `cond` holds, in a block labeled `label`."""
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
    """The host function `node_fn{xx, loc, fn, fa}` (failing; declared and defined here, before the bodies lowering it):
    the code value of a node function `fn` (the schema's `value`: a staged body, a `types.expr`, iby_llvm_fns; anything
    else is a compile error) applied to the code value `fa` of its argument record. The body is evaluated in a scope
    nested in the generator's where each field of the record is bound under its key through its type's bind aspect (as
    `eval.scope_with`: pushed on the generator's scope, so the body's branches fork and merge every live binding
    together and the tracker's generations stay one chain; a field that is the constant `()`, the `context` or
    `inputs` of a node without ports, binds as an empty composite); the result's code is the record's, the bindings',
    the body's and the bindings' drops (a lent value's borrow is released) in order, its value the body's (none for a
    statement body)."""
    constkey_type = builder.module_builder.types_constkey()
    code_value_type = builder.module_builder.types_code_value()
    function_definition(
        builder,
        top,
        "inarybay_llvm",
        "node_fn",
        builder.record(
            entry("xx", builder.types_expr_context()),
            entry("loc", builder.types_loc()),
            entry("fn", builder.module_builder.eval_value()),
            entry("fa", code_value_type),
        ),
        code_value_type,
    )
    function_fails(builder, "node_fn")
    function_implementation(
        builder,
        top,
        "node_fn",
        body(
            builder,
            builder.let(
                "fnk",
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
                        builder.field(builder.use("fnk"), "is_some"),
                        is_equal(
                            builder,
                            xx(builder),
                            builder.module_builder.types_expr(),
                            interface_call(
                                builder,
                                aspect_interface(builder, "const_dynamic"),
                                "dynamic_form",
                                builder.field(builder.use("fnk"), "value"),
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
            builder.let("fnx", builder.call(builder.eval_builtin("expr_cell"), argument(builder, "fn"))),
            builder.let("parts", composite_parts(builder, argument(builder, "fa"), "record")),
            builder.let("entries", builder.map_new(constkey_type, builder.module_builder.eval_binding())),
            builder.let(
                "codes", builder.list_new(code_type(builder), code_value_code(builder, argument(builder, "fa")))
            ),
            builder.foreach(
                builder.use("parts"),
                "en",
                builder.sequence(
                    builder.let("pcv", must_ok(builder, builder.field(builder.use("en"), "value"))),
                    builder.let(
                        "pb",
                        aspect_lookup(
                            builder,
                            xx(builder),
                            code_value_value_type(builder, builder.use("pcv")),
                            builder.module_builder.eval_aspect_bind(),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("pb"), "is_some")),
                        fail_error(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("node function: the argument "),
                                key_string(builder, builder.field(builder.use("en"), "key")),
                                builder.string(" cannot be bound: "),
                                type_description(builder, code_value_value_type(builder, builder.use("pcv"))),
                            ),
                        ),
                    ),
                    builder.let(
                        "br",
                        must_ok(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_bind(),
                                "bind",
                                builder.field(builder.use("pb"), "value"),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("cv", builder.use("pcv")),
                                ),
                            ),
                        ),
                    ),
                    builder.push(builder.use("codes"), builder.field(builder.use("br"), "code")),
                    builder.call_method(
                        builder.use("entries"),
                        "put",
                        builder.tuple(
                            builder.field(builder.use("en"), "key"), builder.field(builder.use("br"), "binding")
                        ),
                    ),
                ),
            ),
            # the body runs in the generator's own scope with the arguments pushed, then dropped and popped
            # (`eval.scope_with`: forks and merges inside the body move every binding of the scope together, so
            # the tracker's generations stay one chain; a lent value's borrow ends with its binding)
            builder.let(
                "r",
                must_ok(
                    builder,
                    builder.call(
                        builder.eval_builtin("scope_with"),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("entries", builder.use("entries")),
                            entry("staged", builder.use("fnx")),
                        ),
                    ),
                ),
            ),
            builder.push(builder.use("codes"), code_value_code(builder, builder.use("r"))),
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
                    code_value_has_value(builder, builder.use("r")),
                    code_value_of(builder, builder.use("code"), code_value_value(builder, builder.use("r"))),
                    code_value_no_value(builder, builder.use("code")),
                )
            ),
        ),
    )


def _function_lets(builder, function_binding, function_expr, mode):
    """Host statements binding the node's function `function_binding` (`fn_expr`: the schema's value, a staged body: a
    constant `types.expr`, iby_llvm_fns) and `__fv`, its code value over the argument record of `mode` (`node_fn`,
    `node_function_eval`)."""
    return [
        builder.let(function_binding, function_expr),
        builder.let(
            "__fv",
            unwrap_code_value_method(
                builder,
                host_call_record(
                    builder,
                    "node_fn",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("fn", builder.use(function_binding)),
                    entry(
                        "fa",
                        snippet(
                            builder,
                            constant_call(
                                builder,
                                "gen_args",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                lower_key(builder, "node"),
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
    dependency, the host local `function_binding`) is called in the code; any other node function's code (`__fv`,
    `_function_lets`) is spliced."""
    if mode in ("call_read", "call_write"):
        return builder.call(
            lower_use(builder, function_binding),
            constant_call(
                builder,
                "gen_args",
                lower_use(builder, "codec"),
                lower_key(builder, "scope"),
                lower_key(builder, "node"),
                builder.number(ARGUMENT_MODES[mode]),
            ),
        )
    return graft(builder, builder.use("__fv"))


def _results(builder, result):
    """Snippet: a writing function's result spread over the node's inputs."""
    return constant_call(
        builder,
        "gen_results",
        lower_use(builder, "codec"),
        lower_key(builder, "scope"),
        lower_key(builder, "node"),
        result,
    )


def node(builder, top):
    """`gen_node((codec, scope, node, pass))`: the node's code in the pass; the read and write passes each dispatch
    in a constant function of their own (`gen_node_read`, `gen_node_write`: one function holding every arm is too
    large a JVM method)."""
    literal_function(builder, top)
    nothing = return_code(builder, snippet(builder, builder.sequence()))

    def dispatch(arms):
        return builder.match_of(
            builder.field(builder.use("node"), "kind"),
            "__k",
            nothing,
            *[entry(tag, arm_code) for tag, arm_code in arms],
        )

    def lets(label):
        return [
            *arguments(
                builder,
                label,
                [("codec", codec_spec(builder)), ("scope", "scope"), ("node", "node"), ("pass", "int")],
            ),
            builder.let(
                "nid",
                builder.call_method(
                    builder.use("codec"), "id_by", key(builder, builder.field(builder.use("node"), "uid"))
                ),
            ),
            builder.let("gr", builder.call_method_no_argument(builder.use("codec"), "graph")),
            builder.let("stk", state_key(builder, builder.field(builder.use("scope"), "uid"))),
            builder.let("ssk", slot_key(builder, "s", builder.field(builder.use("node"), "uid"))),
            builder.let("spk", slot_key(builder, "p", builder.field(builder.use("node"), "uid"))),
            *bytes_lets(builder),
            builder.let(
                "bref",
                builder.call_method_no_argument(builder.call_method_no_argument(builder.use("codec"), "bytes"), "ref"),
            ),
            builder.let(
                "bmut",
                builder.call_method_no_argument(builder.call_method_no_argument(builder.use("codec"), "bytes"), "mut"),
            ),
        ]

    def delegate(name):
        # a constant function of the same (unfinished) set is called through its `func_impl`
        return builder.return_(
            builder.call(
                builder.lower(builder.field(builder.use(name + "_b"), "func_impl")),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("argument", argument(builder, "argument")),
                ),
            )
        )

    cf_impl(builder, top, "gen_node_read", body(builder, *lets("gen_node_read"), dispatch(_read_arms(builder))))
    cf_impl(builder, top, "gen_node_write", body(builder, *lets("gen_node_write"), dispatch(_write_arms(builder))))
    cf_impl(
        builder,
        top,
        "gen_node",
        body(
            builder,
            *lets("gen_node"),
            builder.if_only(builder.equal(builder.use("pass"), builder.int_of(READ)), delegate("gen_node_read")),
            builder.if_only(builder.equal(builder.use("pass"), builder.int_of(WRITE)), delegate("gen_node_write")),
            dispatch(_stream_arms(builder)),
        ),
    )


# --- reading ---


def _read_arms(builder):
    node_kind = builder.use("__k")

    def return_snippet(*statements):
        return return_code(builder, snippet(builder, builder.sequence(*statements)))

    return [
        (
            "fixed_range",
            builder.sequence(
                builder.let("len", builder.field(node_kind, "len")),
                return_snippet(
                    _eof_check(builder, usize(builder, lower_use(builder, "len"))),
                    builder.module_builder.set(field(builder, state(builder), "spk"), builder.use("__pos")),
                    _advance(builder, usize(builder, lower_use(builder, "len"))),
                ),
            ),
        ),
        (
            "align",
            builder.sequence(
                builder.let("al", builder.field(node_kind, "alignment")),
                builder.let("sh", builder.field(node_kind, "shift")),
                return_snippet(
                    builder.let(
                        "__pad",
                        _pad(
                            builder, builder.module_builder.operator_sub(builder.use("__pos"), builder.use("__start"))
                        ),
                    ),
                    _eof_check(builder, builder.use("__pad")),
                    _advance(builder, builder.use("__pad")),
                ),
            ),
        ),
        (
            "dynamic_bytes",
            builder.sequence(
                _port(builder, "p_len", "len"),
                _port(builder, "p_out", "output"),
                *_count_lets(builder, "__cn", _port_value(builder, "p_len", False), "p_len"),
                return_snippet(
                    _count(builder, "__n", "__cn"),
                    _eof_check(builder, builder.use("__n")),
                    *copy_bytes(builder, "__b", _here(builder), builder.use("__n")),
                    _advance(builder, builder.use("__n")),
                    _port_assign(builder, "p_out", builder.use("__b"), False),
                ),
            ),
        ),
        (
            "delimited_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *literal_lets(builder, builder.int_of(-1)),
                return_snippet(
                    builder.let(
                        "__i",
                        builder.match_of(
                            dynamic_call(
                                builder,
                                "iby_find",
                                _here(builder),
                                builder.module_builder.operator_sub(builder.use("__end"), builder.use("__pos")),
                                literal_pointer(builder),
                                literal_length(builder),
                            ),
                            "__fi",
                            None,
                            entry("some", builder.use("__fi")),
                            entry("none", throw(builder, "unterminated", (), builder.use("__pos"))),
                        ),
                    ),
                    *copy_bytes(builder, "__b", _here(builder), builder.use("__i")),
                    _advance(builder, builder.module_builder.operator_add(builder.use("__i"), literal_length(builder))),
                    _port_assign(builder, "p_out", builder.use("__b"), False),
                ),
            ),
        ),
        (
            "remaining_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                return_snippet(
                    *copy_bytes(
                        builder,
                        "__b",
                        _here(builder),
                        builder.module_builder.operator_sub(builder.use("__end"), builder.use("__pos")),
                    ),
                    builder.module_builder.set(builder.use("__pos"), builder.use("__end")),
                    _port_assign(builder, "p_out", builder.use("__b"), False),
                ),
            ),
        ),
        ("varint", _varint_read(builder, node_kind)),
        ("array", _array_read(builder, node_kind)),
        ("enum_", _enum_read(builder)),
        (
            "enum_tag",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("tgk", tag_key(builder, builder.field(builder.use("node"), "uid"))),
                return_snippet(
                    builder.let("__tg", builder.module_builder.scope_use_key(lower_use(builder, "tgk"))),
                    _port_assign(builder, "p_out", builder.use("__tg"), False),
                ),
            ),
        ),
        (
            "option",
            builder.sequence(
                _port(builder, "p_present", "present"),
                _port(builder, "p_out", "output"),
                *_element_lets(builder, _first_element(builder)),
                _info(builder, "option_of", themodel_ref(builder, "option", builder.use("elem_ref")), "oi"),
                builder.let("osome", builder.call_method_no_argument(builder.use("oi"), "some")),
                builder.let("onone", builder.call_method_no_argument(builder.use("oi"), "none")),
                *[
                    statement
                    for wrap, guard in [
                        (
                            lambda value: _boxed(builder, builder.use("elem_rnet"), value),
                            lambda statement: builder.if_only(_box_has(builder, builder.use("elem_rnet")), statement),
                        ),
                        (lambda value: value, lambda statement: statement),
                    ]
                    for statement in [
                        guard(
                            return_snippet(
                                builder.let(
                                    "__ov",
                                    builder.if_else(
                                        _port_value(builder, "p_present", False),
                                        _valued(
                                            builder,
                                            "__os",
                                            builder.let("__x", _run(builder, "elem", False)),
                                            builder.call(lower_use(builder, "osome"), wrap(builder.use("__x"))),
                                        ),
                                        builder.call(lower_use(builder, "onone"), builder.tuple()),
                                    ),
                                ),
                                _port_assign(builder, "p_out", builder.use("__ov"), False),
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
                _port(builder, "p_bytes", "bytes"),
                _port(builder, "p_out", "output"),
                *_element_lets(builder, _first_element(builder)),
                return_snippet(
                    builder.let("__c0", builder.use("__pos")),
                    builder.let("__x", _run(builder, "elem", False)),
                    *copy_bytes(
                        builder,
                        "__cb",
                        builder.module_builder.operator_add(builder.use("__data"), builder.use("__c0")),
                        builder.module_builder.operator_sub(builder.use("__pos"), builder.use("__c0")),
                    ),
                    _port_assign(builder, "p_bytes", builder.use("__cb"), False),
                    _port_assign(builder, "p_out", builder.use("__x"), False),
                ),
            ),
        ),
        ("at", _at_read(builder, node_kind)),
        ("scan_back", _scan_read(builder, node_kind)),
        (
            "call",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let(
                    "fn_read", builder.call_method(builder.use("codec"), "pread", builder.field(node_kind, "procedure"))
                ),
                return_snippet(
                    builder.let("__res", _function_call(builder, "fn_read", "call_read")),
                    builder.module_builder.set(builder.use("__pos"), builder.field(builder.use("__res"), "pos")),
                    builder.let("__v", builder.field(builder.use("__res"), "value")),
                    _port_assign(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        ),
        (
            "serial_custom",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *_function_lets(builder, "fn_read", builder.field(node_kind, "read"), "serial_read"),
                return_snippet(
                    builder.let("__res", _function_call(builder, "fn_read", "serial_read")),
                    builder.let("__n", _checked_count(builder, builder.field(builder.use("__res"), "len"), False)),
                    _eof_check(builder, builder.use("__n")),
                    _advance(builder, builder.use("__n")),
                    builder.let("__v", builder.field(builder.use("__res"), "value")),
                    _port_assign(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        ),
        (
            "custom",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *_function_lets(builder, "fn_read", builder.field(node_kind, "read"), "custom_read"),
                return_snippet(
                    builder.let("__v", _function_call(builder, "fn_read", "custom_read")),
                    _port_assign(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        ),
        (
            "derive",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *_function_lets(builder, "fn_code", builder.field(node_kind, "code"), "derive"),
                return_snippet(
                    builder.let("__v", _function_call(builder, "fn_code", "derive")),
                    _port_assign(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        ),
        (
            "check",
            builder.sequence(
                *_function_lets(builder, "fn_code", builder.field(node_kind, "code"), "check"),
                return_snippet(_function_call(builder, "fn_code", "check")),
            ),
        ),
        (
            "computed",
            builder.sequence(
                *_function_lets(builder, "fn_check", builder.field(node_kind, "check"), "computed_check"),
                return_snippet(_function_call(builder, "fn_check", "computed_check")),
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
                return_snippet(
                    builder.if_only(
                        builder.not_(
                            constant_call(
                                builder,
                                "gen_eq",
                                lower_use(builder, "codec"),
                                lower_use(builder, "netk"),
                                _port_value(builder, "p_a", False),
                                _port_value(builder, "p_b", False),
                            )
                        ),
                        throw(builder, "mismatch", (), builder.use("__pos")),
                    )
                ),
            ),
        ),
        (
            "const_",
            builder.sequence(
                _port(builder, "p_in", "input"),
                by_constant_value(
                    builder,
                    builder.field(node_kind, "value"),
                    lambda kind: builder.sequence(
                        *_literals(builder, kind, builder.int_of(-1)),
                        return_snippet(
                            builder.if_only(
                                builder.not_(_constant_condition(builder, kind, _port_value(builder, "p_in", False))),
                                throw(builder, "magic", (), builder.use("__pos")),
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
                _port(builder, "p_in", "int"),
                _port(builder, "p_out", "output"),
                return_snippet(
                    builder.let(
                        "__v",
                        builder.not_(
                            builder.equal(
                                wrap(builder, _port_value(builder, "p_in", False), module_binding(builder, "t_u64")),
                                builder.number(0),
                            )
                        ),
                    ),
                    _port_assign(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        ),
        ("float_", _float(builder, node_kind, False)),
        (
            "string_utf8",
            builder.sequence(
                _port(builder, "p_in", "bytes"),
                _port(builder, "p_out", "output"),
                return_snippet(
                    builder.let("__bi", _port_value(builder, "p_in", False)),
                    builder.if_only(
                        builder.not_(
                            dynamic_call(
                                builder,
                                "iby_utf8_ok",
                                builder.module_builder.field(
                                    builder.use("__bi"), module_binding(builder, "vec_data_key")
                                ),
                                builder.field(builder.use("__bi"), "len"),
                            )
                        ),
                        throw(builder, "utf8", (), builder.use("__pos")),
                    ),
                    *copy_bytes(
                        builder,
                        "__s",
                        builder.module_builder.field(builder.use("__bi"), module_binding(builder, "vec_data_key")),
                        builder.field(builder.use("__bi"), "len"),
                    ),
                    _port_assign(builder, "p_out", builder.use("__s"), False),
                ),
            ),
        ),
    ]


def _pad(builder, offset):
    """Snippet: the padding (a usize) to the alignment (`al`, `sh` host lets) after `offset` (a usize) bytes from the
    scope's start."""
    alignment = usize(builder, lower_use(builder, "al"))
    return builder.module_builder.operator_mod(
        builder.module_builder.operator_sub(
            alignment,
            builder.module_builder.operator_mod(
                builder.module_builder.operator_add(offset, usize(builder, lower_use(builder, "sh"))), alignment
            ),
        ),
        alignment,
    )


def _varint_read(builder, node_kind):
    raw_value = builder.use("__u")
    return builder.sequence(
        _port(builder, "p_out", "output"),
        *_type_lets(builder, "p_out", "ot"),
        builder.let("zig", builder.field(node_kind, "zigzag")),
        return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let(
                        "__vk",
                        dynamic_call(
                            builder,
                            "iby_varint_size",
                            _here(builder),
                            builder.module_builder.operator_sub(builder.use("__end"), builder.use("__pos")),
                        ),
                    ),
                    builder.if_only(
                        builder.equal(builder.use("__vk"), builder.number(0)),
                        throw(builder, "eof", [("needed", usize(builder, builder.number(1)))], builder.use("__pos")),
                    ),
                    builder.if_only(
                        builder.not_(dynamic_call(builder, "iby_varint_fits", _here(builder), builder.use("__vk"))),
                        throw(builder, "varint", (), builder.use("__pos")),
                    ),
                    builder.let("__u", dynamic_call(builder, "iby_varint_get", _here(builder), builder.use("__vk"))),
                    _advance(builder, builder.use("__vk")),
                    builder.let(
                        "__v",
                        builder.if_else(
                            builder.module_builder.as_(lower_use(builder, "zig"), module_binding(builder, "t_i1")),
                            wrap(
                                builder,
                                builder.module_builder.operator_xor(
                                    wrap(
                                        builder,
                                        builder.module_builder.operator_ushr(raw_value, builder.number(1)),
                                        module_binding(builder, "t_i64"),
                                    ),
                                    builder.module_builder.operator_neg(
                                        wrap(
                                            builder,
                                            builder.module_builder.operator_and(raw_value, builder.number(1)),
                                            module_binding(builder, "t_i64"),
                                        )
                                    ),
                                ),
                                lower_use(builder, "ot"),
                            ),
                            wrap(builder, raw_value, lower_use(builder, "ot")),
                        ),
                    ),
                    _port_assign(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        ),
    )


def _array_read(builder, node_kind):
    """An array: elements read into a vec: `len` of them (dynamic), `count` (fixed), to the region's end
    (remaining), or until an element's `stop` is true (that element included)."""

    def wrap_elem(value):
        return _boxed(builder, builder.use("elem_rnet"), value)

    def code(condition, prelude, wrap):
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    *prelude(),
                    builder.let("__ar", builder.call(lower_use(builder, "lnew"), builder.tuple())),
                    builder.let("__ai", usize(builder, builder.number(0))),
                    _loop(
                        builder,
                        "__al",
                        condition(),
                        builder.let("__ae", _run(builder, "elem", False)),
                        builder.call(builder.field(builder.use("__ar"), "push"), wrap(builder.use("__ae"))),
                        builder.module_builder.set(
                            builder.use("__ai"),
                            builder.module_builder.operator_add(builder.use("__ai"), builder.number(1)),
                        ),
                    ),
                    _port_assign(builder, "p_out", builder.use("__ar"), False),
                ),
            ),
        )

    def coded(condition, prelude=lambda: []):
        """Host: the elements boxed when the element scope's root net is held as a box (each snippet made once)."""
        return builder.sequence(
            builder.if_only(_box_has(builder, builder.use("elem_rnet")), code(condition, prelude, wrap_elem)),
            code(condition, prelude, lambda value: value),
        )

    stop = builder.module_builder.scope_use_key(lower_use(builder, "stk2"))

    def until(wrap):
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let("__ar", builder.call(lower_use(builder, "lnew"), builder.tuple())),
                    _loop(
                        builder,
                        "__al",
                        _true(builder),
                        builder.module_builder.bind_key(lower_use(builder, "stk2"), _false(builder)),
                        builder.let(
                            "__ae",
                            constant_call(
                                builder,
                                "gen_scope_stop",
                                lower_use(builder, "codec"),
                                lower_key(builder, "elem"),
                                lower_key(builder, "p_stop"),
                            ),
                        ),
                        builder.call(builder.field(builder.use("__ar"), "push"), wrap(builder.use("__ae"))),
                        builder.if_only(stop, builder.module_builder.return_label("__al")),
                    ),
                    _port_assign(builder, "p_out", builder.use("__ar"), False),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "p_out", "output"),
        *_element_lets(builder, _first_element(builder)),
        _info(builder, "list_of", themodel_ref(builder, "list", builder.use("elem_ref")), "li"),
        builder.let("lnew", builder.call_method_no_argument(builder.use("li"), "new")),
        builder.let("mode", builder.field(node_kind, "mode")),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(0)),
            builder.sequence(
                _port(builder, "p_len", "len"),
                *_count_lets(builder, "__cn", _port_value(builder, "p_len", False), "p_len"),
                coded(
                    lambda: builder.module_builder.operator_lt(builder.use("__ai"), builder.use("__an")),
                    lambda: [_count(builder, "__an", "__cn")],
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(1)),
            builder.sequence(
                builder.let("count", builder.field(node_kind, "count")),
                coded(
                    lambda: builder.module_builder.operator_lt(
                        builder.use("__ai"), usize(builder, lower_use(builder, "count"))
                    )
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(2)),
            coded(lambda: builder.module_builder.operator_lt(builder.use("__pos"), builder.use("__end"))),
        ),
        builder.let(
            "p_stop",
            inarybay_call(
                builder,
                "port_named",
                builder.call_method(builder.field(builder.use("elem"), "nodes"), "get", builder.int_of(0)),
                builder.string("stop"),
            ),
        ),
        builder.let("stk2", stop_key(builder, builder.field(builder.use("p_stop"), "uid"))),
        builder.if_only(_box_has(builder, builder.use("elem_rnet")), until(wrap_elem)),
        until(lambda value: value),
    )


def _enum_read(builder):
    """An enum: the variants' tags tested in order, the first matching variant's scope read as the payload (a
    variant carrying nothing has none); for any other tag the default's (its tag node reading the tag from a
    binding the enum makes), or a `tag` error."""
    tag = _port_value(builder, "p_tag", False)

    # Each link of the chain yields the union value (assigned once after it): the links are staged apart and grafted
    # into each other's branches, which leaves the branches' bindings alone only if nothing is stored in them.
    def wrap_variant(value):
        return _boxed(builder, builder.use("vs_rnet"), value)

    def arm(with_elem, wrap=lambda value: value):
        if not with_elem:
            return _make(builder, builder.tuple())
        return _valued(
            builder, "__ea", builder.let("__pl", _run(builder, "vs", False)), _make(builder, wrap(builder.use("__pl")))
        )

    def default_arm(copy, wrap):
        bind = (
            [
                builder.let("__tb", tag),
                *copy_bytes(
                    builder,
                    "__tg",
                    builder.module_builder.field(builder.use("__tb"), module_binding(builder, "vec_data_key")),
                    builder.field(builder.use("__tb"), "len"),
                ),
            ]
            if copy
            else [builder.let("__tg", tag)]
        )
        return _valued(
            builder,
            "__ea",
            *bind,
            builder.module_builder.bind_key(lower_use(builder, "tgk"), builder.use("__tg")),
            builder.let("__pl", _run(builder, "vs", False)),
            _make(builder, wrap(builder.use("__pl"))),
        )

    def by_box(boxed, plain):
        """Host: `boxed` when the variant's scope root net is held as a box, else `plain`."""
        return builder.if_else(_box_has(builder, builder.use("vs_rnet")), boxed, plain)

    return builder.sequence(
        _port(builder, "p_tag", "tag"),
        _port(builder, "p_out", "output"),
        builder.let("rest", builder.list_new(builder.module_builder.types_code_value())),
        builder.if_else(
            builder.module_builder.operator_gt(
                builder.field(builder.field(builder.use("node"), "default"), "len"), builder.int_of(0)
            ),
            builder.sequence(
                builder.let(
                    "d", builder.call_method(builder.field(builder.use("node"), "default"), "get", builder.int_of(0))
                ),
                *_element_lets(builder, builder.field(builder.use("d"), "element"), "vs"),
                builder.let("vh", builder.field(builder.use("d"), "variant")),
                builder.let("tgk", tag_key(builder, builder.field(builder.field(builder.use("d"), "dummy"), "uid"))),
                builder.if_else(
                    is_byte_vec(builder, inarybay_call(builder, "net_of", builder.use("p_tag"))),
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
            builder.push(builder.use("rest"), snippet(builder, throw(builder, "tag", (), builder.use("__pos")))),
        ),
        # the variants checked in order: the chain is built from the last
        builder.let("vars", builder.field(builder.use("node"), "variants")),
        builder.let(
            "vi", builder.module_builder.operator_sub(builder.field(builder.use("vars"), "len"), builder.int_of(1))
        ),
        _host_loop(
            builder,
            "__vl",
            builder.module_builder.operator_ge(builder.use("vi"), builder.int_of(0)),
            builder.let("vr", builder.call_method(builder.use("vars"), "get", builder.use("vi"))),
            builder.let("vh", builder.field(builder.use("vr"), "variant")),
            builder.let("condl", builder.list_new(builder.module_builder.types_code_value())),
            by_constant_value(
                builder,
                builder.field(builder.use("vr"), "tag"),
                lambda kind: builder.sequence(
                    *_literals(builder, kind, builder.use("vi")),
                    builder.push(builder.use("condl"), snippet(builder, _constant_condition(builder, kind, tag))),
                ),
            ),
            builder.let("cond", builder.call_method(builder.use("condl"), "get", builder.int_of(0))),
            builder.let("tail", builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
            builder.if_else(
                builder.equal(builder.field(builder.field(builder.use("vr"), "element"), "len"), builder.int_of(0)),
                builder.call_method(
                    builder.use("rest"),
                    "set",
                    builder.tuple(
                        builder.int_of(0),
                        snippet(
                            builder,
                            builder.if_else(
                                graft(builder, builder.use("cond")), arm(False), graft(builder, builder.use("tail"))
                            ),
                        ),
                    ),
                ),
                builder.sequence(
                    *_element_lets(
                        builder,
                        builder.call_method(builder.field(builder.use("vr"), "element"), "get", builder.int_of(0)),
                        "vs",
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
                                        graft(builder, builder.use("cond")),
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
                                        graft(builder, builder.use("cond")),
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
                builder.use("vi"), builder.module_builder.operator_sub(builder.use("vi"), builder.int_of(1))
            ),
        ),
        builder.let("chain", builder.call_method(builder.use("rest"), "get", builder.int_of(0))),
        return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let("__u", graft(builder, builder.use("chain"))),
                    _port_assign(builder, "p_out", builder.use("__u"), False),
                ),
            ),
        ),
    )


def _region(builder, length_expr, seeks):
    """Snippet lets entering an isolated region of `length_expr` bytes at `__pos` (its stream root's region; `seeks`:
    it seeks from its end, so it tracks how far before its end a positioned region reached)."""
    return [
        builder.let("__end", builder.module_builder.operator_add(builder.use("__pos"), length_expr)),
        builder.let("__rbase", builder.use("__pos")),
        *([builder.let("__tail", usize(builder, builder.number(0)))] if seeks else []),
    ]


def _sized_read(builder):
    """A sized region: the element read from exactly `len` bytes (an isolated region: its own stream root), an
    `unconsumed` error unless it consumed all of them (a positioned region read from the end counts)."""

    def code(seeks):
        consumed = builder.module_builder.operator_sub(builder.use("__pos"), builder.use("__s0"))
        if seeks:
            consumed = builder.module_builder.operator_add(consumed, builder.use("__tail"))
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    _count(builder, "__n", "__cn"),
                    _eof_check(builder, builder.use("__n")),
                    builder.let("__s0", builder.use("__pos")),
                    builder.let(
                        "__sz",
                        _valued(
                            builder,
                            "__szb",
                            *_region(builder, builder.use("__n"), seeks),
                            builder.let("__x", _run(builder, "elem", False)),
                            builder.let("__c", consumed),
                            builder.if_only(
                                builder.not_(builder.equal(builder.use("__c"), builder.use("__n"))),
                                throw(
                                    builder,
                                    "unconsumed",
                                    [("consumed", builder.use("__c")), ("len", builder.use("__n"))],
                                    builder.use("__s0"),
                                ),
                            ),
                            taken(builder, builder.use("__x"), "elem_t"),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.use("__pos"),
                        builder.module_builder.operator_add(builder.use("__s0"), builder.use("__n")),
                    ),
                    _port_assign(builder, "p_out", builder.use("__sz"), False),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "p_len", "len"),
        _port(builder, "p_out", "output"),
        *_element_lets(builder, _first_element(builder)),
        *_count_lets(builder, "__cn", _port_value(builder, "p_len", False), "p_len"),
        builder.if_else(inarybay_call(builder, "seeks_from_end", builder.use("elem")), code(True), code(False)),
    )


def _at_read(builder, node_kind):
    """A positioned region: the element read at `pos` from the stream root's region's start (an `eof` error past its
    end) or before its end (a `before_start` error past its start), the position restored after."""

    def code(end, isolated):
        statements = [_count(builder, "__p0", "__cn")]
        if end:
            if isolated:
                statements.append(
                    builder.if_only(
                        builder.module_builder.operator_gt(builder.use("__p0"), builder.use("__tail")),
                        builder.module_builder.set(builder.use("__tail"), builder.use("__p0")),
                    )
                )
            statements += [
                builder.if_only(
                    builder.module_builder.operator_gt(
                        builder.use("__p0"),
                        builder.module_builder.operator_sub(builder.use("__end"), builder.use("__rbase")),
                    ),
                    throw(builder, "before_start", [("distance", builder.use("__p0"))], builder.use("__pos")),
                ),
                builder.let(
                    "__p",
                    builder.module_builder.operator_sub(
                        builder.module_builder.operator_sub(builder.use("__end"), builder.use("__rbase")),
                        builder.use("__p0"),
                    ),
                ),
            ]
        else:
            statements += [
                builder.let("__p", builder.use("__p0")),
                builder.if_only(
                    builder.module_builder.operator_gt(
                        builder.use("__p"),
                        builder.module_builder.operator_sub(builder.use("__end"), builder.use("__rbase")),
                    ),
                    throw(builder, "eof", [("needed", builder.use("__p"))], builder.use("__pos")),
                ),
            ]
        statements += [
            builder.let("__saved", builder.use("__pos")),
            builder.module_builder.set(
                builder.use("__pos"), builder.module_builder.operator_add(builder.use("__rbase"), builder.use("__p"))
            ),
            builder.let("__x", _run(builder, "elem", False)),
            builder.module_builder.set(builder.use("__pos"), builder.use("__saved")),
            _port_assign(builder, "p_out", builder.use("__x"), False),
        ]
        return return_code(builder, snippet(builder, builder.sequence(*statements)))

    return builder.sequence(
        _port(builder, "p_pos", "pos"),
        _port(builder, "p_out", "output"),
        *_element_lets(builder, _first_element(builder)),
        *_count_lets(builder, "__cn", _port_value(builder, "p_pos", False), "p_pos"),
        builder.let(
            "iso", inarybay_call(builder, "is_isolated", inarybay_call(builder, "stream_root", builder.use("scope")))
        ),
        builder.if_else(
            builder.field(node_kind, "end"),
            builder.if_else(builder.use("iso"), code(True, True), code(True, False)),
            code(False, False),
        ),
    )


def _scan_read(builder, node_kind):
    """A scanned region: the signature searched backwards in the last `max_distance` bytes of the stream root's
    region, the element read from after each match (an isolated region to the end; a candidate that fails to parse
    or leaves bytes after it is passed over) until one reads, else a `not_found` error."""
    signature_length = literal_length(builder)

    def code(isolated, seeks):
        statements = [
            builder.let("__len", builder.module_builder.operator_sub(builder.use("__end"), builder.use("__rbase"))),
            builder.let(
                "__wst",
                builder.if_else(
                    builder.module_builder.operator_gt(
                        builder.use("__len"), usize(builder, lower_use(builder, "maxd"))
                    ),
                    builder.module_builder.operator_sub(
                        builder.use("__end"), usize(builder, lower_use(builder, "maxd"))
                    ),
                    builder.use("__rbase"),
                ),
            ),
            builder.let("__wn", builder.module_builder.operator_sub(builder.use("__end"), builder.use("__wst"))),
            # whether a match read (`__hit`) and its index in the window (`__found`, read only once one did)
            builder.let("__hit", _false(builder)),
            builder.let("__found", usize(builder, builder.number(0))),
            builder.let("__next", builder.use("__wn")),
            builder.let("__val", builder.call(lower_use(builder, "onone"), builder.tuple())),
            _loop(
                builder,
                "__scan",
                builder.not_(builder.use("__hit")),
                builder.let(
                    "__i",
                    builder.match_of(
                        dynamic_call(
                            builder,
                            "iby_find_back",
                            builder.module_builder.operator_add(builder.use("__data"), builder.use("__wst")),
                            builder.use("__wn"),
                            literal_pointer(builder),
                            signature_length,
                            builder.use("__next"),
                        ),
                        "__fi",
                        None,
                        entry("some", builder.use("__fi")),
                        entry("none", builder.module_builder.return_label("__scan")),
                    ),
                ),
                builder.module_builder.set(builder.use("__next"), builder.use("__i")),
                builder.let(
                    "__at",
                    builder.module_builder.operator_add(
                        builder.module_builder.operator_add(builder.use("__wst"), builder.use("__i")), signature_length
                    ),
                ),
                builder.module_builder.try_catch_finally(
                    builder.sequence(
                        builder.let("__pos", builder.use("__at")),
                        *_region(
                            builder,
                            builder.module_builder.operator_sub(builder.use("__end"), builder.use("__at")),
                            seeks,
                        ),
                        builder.let("__x", _run(builder, "elem", False)),
                        builder.if_only(
                            builder.not_(builder.equal(builder.use("__pos"), builder.use("__end"))),
                            throw(
                                builder,
                                "unconsumed",
                                [
                                    (
                                        "consumed",
                                        builder.module_builder.operator_sub(builder.use("__pos"), builder.use("__at")),
                                    ),
                                    (
                                        "len",
                                        builder.module_builder.operator_sub(builder.use("__end"), builder.use("__at")),
                                    ),
                                ],
                                builder.use("__at"),
                            ),
                        ),
                        builder.module_builder.set(
                            builder.use("__val"), builder.call(lower_use(builder, "osome"), builder.use("__x"))
                        ),
                        builder.module_builder.set(builder.use("__found"), builder.use("__i")),
                        builder.module_builder.set(builder.use("__hit"), _true(builder)),
                    ),
                    ("__e", module_binding(builder, "err_t"), builder.sequence()),
                    None,
                ),
            ),
            builder.if_only(builder.not_(builder.use("__hit")), throw(builder, "not_found", (), builder.use("__pos"))),
        ]
        if isolated:
            tail = builder.module_builder.operator_sub(builder.use("__wn"), builder.use("__found"))
            statements.append(
                builder.if_only(
                    builder.module_builder.operator_gt(tail, builder.use("__tail")),
                    builder.module_builder.set(builder.use("__tail"), tail),
                )
            )
        statements += [
            builder.let(
                "__y",
                builder.match_of(
                    builder.use("__val"),
                    "__yv",
                    None,
                    entry("some", taken(builder, builder.use("__yv"), "elem_t")),
                    entry("none", trap(builder)),
                ),
            ),
            _port_assign(builder, "p_out", builder.use("__y"), False),
        ]
        return return_code(builder, snippet(builder, builder.sequence(*statements)))

    return builder.sequence(
        _port(builder, "p_out", "output"),
        *_element_lets(builder, _first_element(builder)),
        _info(builder, "option_of", themodel_ref(builder, "option", builder.use("elem_ref")), "oi"),
        builder.let("osome", builder.call_method_no_argument(builder.use("oi"), "some")),
        builder.let("onone", builder.call_method_no_argument(builder.use("oi"), "none")),
        *literal_lets(builder, builder.int_of(-1)),
        builder.let(
            "maxd",
            builder.call_method(builder.field(node_kind, "max_distance"), "wrap", builder.module_builder.types_int()),
        ),
        builder.let(
            "iso", inarybay_call(builder, "is_isolated", inarybay_call(builder, "stream_root", builder.use("scope")))
        ),
        builder.let("seeks", inarybay_call(builder, "seeks_from_end", builder.use("elem"))),
        builder.if_else(
            builder.use("iso"),
            builder.if_else(builder.use("seeks"), code(True, True), code(True, False)),
            builder.if_else(builder.use("seeks"), code(False, True), code(False, False)),
        ),
    )


def _object_read(builder, node_kind):
    """An object: its fields' values taken into the struct (one without fields is its type's zero: values.zero)."""
    field_net = inarybay_call(builder, "net_of", builder.use("fp"))
    return object_read(
        builder,
        builder.use("gr"),
        builder.field(node_kind, "type"),
        lambda: builder.if_else(
            _box_has(builder, field_net),
            snippet(builder, _boxed(builder, field_net, _port_take(builder, "fp"))),
            snippet(builder, _port_take(builder, "fp")),
        ),
        lambda value: _port_assign(builder, "p_out", value, False),
        lambda: snippet(
            builder,
            builder.call(
                up(builder, builder.field(builder.use("values"), "zero")),
                builder.lower(builder.call_method(builder.use("gr"), "type", builder.field(node_kind, "type"))),
            ),
        ),
    )


def _int(builder, node_kind, write):
    """An int: reading, its value from its input (whole bytes assembled by endianness, or a bit field), sign-extended
    when signed, at the output's width; writing, its input from its value (whole bytes: the value must fit them; a
    bit field: the assignment checks its width)."""
    signed = builder.module_builder.as_(lower_use(builder, "signed"), module_binding(builder, "t_i1"))

    def width(bytes_):
        return (
            i32(builder, builder.module_builder.operator_mul(lower_use(builder, "n"), builder.number(8)))
            if bytes_
            else i32(builder, lower_use(builder, "n"))
        )

    def read_code(bytes_):
        if bytes_:
            raw = [
                builder.let("__iv", _port_value(builder, "p_in", False)),
                builder.let(
                    "__u",
                    dynamic_call(
                        builder,
                        "iby_get_uint",
                        builder.module_builder.field(builder.use("__iv"), module_binding(builder, "vec_data_key")),
                        usize(builder, lower_use(builder, "n")),
                        builder.module_builder.as_(lower_use(builder, "big"), module_binding(builder, "t_i1")),
                    ),
                ),
            ]
        else:
            raw = [
                builder.let("__u", wrap(builder, _port_value(builder, "p_in", False), module_binding(builder, "t_u64")))
            ]
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    *raw,
                    builder.let(
                        "__v",
                        builder.if_else(
                            signed,
                            wrap(
                                builder,
                                dynamic_call(builder, "iby_sign_extend", builder.use("__u"), width(bytes_)),
                                lower_use(builder, "ot"),
                            ),
                            wrap(builder, builder.use("__u"), lower_use(builder, "ot")),
                        ),
                    ),
                    _port_assign(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        )

    def write_code(bytes_):
        value_i64 = wrap(builder, builder.use("__v"), module_binding(builder, "t_i64"))
        statements = [
            builder.let("__v", _port_value(builder, "p_out", True)),
            builder.if_only(
                builder.not_(dynamic_call(builder, "iby_fits", value_i64, width(bytes_), signed)),
                throw(builder, "range", [("value", value_i64), ("bits", width(bytes_))]),
            ),
        ]
        if bytes_:
            statements += [
                builder.let("__b", bytes_new(builder)),
                builder.call(builder.field(builder.use("__b"), "zeroed"), usize(builder, lower_use(builder, "n"))),
                dynamic_call(
                    builder,
                    "iby_put_uint",
                    builder.module_builder.field(builder.use("__b"), module_binding(builder, "vec_data_key")),
                    usize(builder, lower_use(builder, "n")),
                    builder.module_builder.as_(lower_use(builder, "big"), module_binding(builder, "t_i1")),
                    wrap(builder, builder.use("__v"), module_binding(builder, "t_u64")),
                ),
                _port_assign(builder, "p_in", builder.use("__b"), True),
            ]
        else:
            statements += [
                builder.let(
                    "__iv",
                    wrap(
                        builder,
                        wrap(builder, builder.use("__v"), module_binding(builder, "t_u64")),
                        lower_use(builder, "it"),
                    ),
                ),
                _port_assign(builder, "p_in", builder.use("__iv"), True),
            ]
        return return_code(builder, snippet(builder, builder.sequence(*statements)))

    code = write_code if write else read_code
    return builder.sequence(
        _port(builder, "p_in", "input"),
        _port(builder, "p_out", "output"),
        *_type_lets(builder, "p_out", "ot"),
        *_type_lets(builder, "p_in", "it"),
        builder.let("big", builder.field(node_kind, "big")),
        builder.let("signed", builder.field(node_kind, "signed")),
        builder.match_of(
            builder.call_method(
                builder.field(inarybay_call(builder, "net_of", builder.use("p_in")), "type"), "get", builder.int_of(0)
            ),
            "__it",
            builder.module_builder.panic(builder.string("inarybay-llvm: an int's input must be bytes or bits")),
            entry("bytes", builder.sequence(builder.let("n", builder.field(builder.use("__it"), "n")), code(True))),
            entry("bits", builder.sequence(builder.let("n", builder.field(builder.use("__it"), "n")), code(False))),
        ),
    )


def _float(builder, node_kind, write):
    """A float: the IEEE 754 bits of its 4 or 8 bytes by endianness."""

    def code(size):
        get, put = ("iby_get_f64", "iby_put_f64") if size == 8 else ("iby_get_f32", "iby_put_f32")
        big = builder.module_builder.as_(lower_use(builder, "big"), module_binding(builder, "t_i1"))
        if not write:
            statements = [
                builder.let("__iv", _port_value(builder, "p_in", False)),
                builder.let(
                    "__v",
                    dynamic_call(
                        builder,
                        get,
                        builder.module_builder.field(builder.use("__iv"), module_binding(builder, "vec_data_key")),
                        big,
                    ),
                ),
                _port_assign(builder, "p_out", builder.use("__v"), False),
            ]
        else:
            statements = [
                builder.let("__fv", _port_value(builder, "p_out", True)),
                builder.let("__b", bytes_new(builder)),
                builder.call(builder.field(builder.use("__b"), "zeroed"), usize(builder, builder.number(size))),
                dynamic_call(
                    builder,
                    put,
                    builder.module_builder.field(builder.use("__b"), module_binding(builder, "vec_data_key")),
                    big,
                    builder.use("__fv"),
                ),
                _port_assign(builder, "p_in", builder.use("__b"), True),
            ]
        return return_code(builder, snippet(builder, builder.sequence(*statements)))

    return builder.sequence(
        _port(builder, "p_in", "bytes"),
        _port(builder, "p_out", "output"),
        builder.let("big", builder.field(node_kind, "big")),
        builder.match_of(
            builder.call_method(
                builder.field(inarybay_call(builder, "net_of", builder.use("p_in")), "type"), "get", builder.int_of(0)
            ),
            "__ft",
            builder.module_builder.panic(builder.string("inarybay-llvm: a float's input must be 4 or 8 bytes")),
            entry(
                "bytes",
                builder.if_else(
                    builder.equal(builder.field(builder.use("__ft"), "n"), builder.int_of(4)), code(4), code(8)
                ),
            ),
        ),
    )


# --- writing: the value phase ---


def _write_arms(builder):
    node_kind = builder.use("__k")

    def return_snippet(*statements):
        return return_code(builder, snippet(builder, builder.sequence(*statements)))

    new_writer = builder.let("__w2", bytes_new(builder))
    return [
        (
            "dynamic_bytes",
            builder.sequence(
                _port(builder, "p_len", "len"),
                _port(builder, "p_out", "output"),
                *_length_lets(builder, "p_len"),
                with_length(
                    builder, [], _checked_length(builder, builder.field(_port_value(builder, "p_out", True), "len"))
                ),
            ),
        ),
        (
            "varint",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("zig", builder.field(node_kind, "zigzag")),
                return_snippet(
                    builder.let(
                        "__x", wrap(builder, _port_value(builder, "p_out", True), module_binding(builder, "t_i64"))
                    ),
                    builder.let(
                        "__u",
                        builder.if_else(
                            builder.module_builder.as_(lower_use(builder, "zig"), module_binding(builder, "t_i1")),
                            wrap(
                                builder,
                                builder.module_builder.operator_xor(
                                    builder.module_builder.operator_shl(builder.use("__x"), builder.number(1)),
                                    builder.module_builder.operator_shr(builder.use("__x"), builder.number(63)),
                                ),
                                module_binding(builder, "t_u64"),
                            ),
                            wrap(builder, builder.use("__x"), module_binding(builder, "t_u64")),
                        ),
                    ),
                    builder.let("__vb", bytes_new(builder)),
                    builder.call(
                        builder.field(builder.use("__vb"), "zeroed"),
                        dynamic_call(builder, "iby_varint_len", builder.use("__u")),
                    ),
                    dynamic_call(
                        builder,
                        "iby_varint_put",
                        builder.module_builder.field(builder.use("__vb"), module_binding(builder, "vec_data_key")),
                        builder.use("__u"),
                    ),
                    _segment_append(builder, builder.use("__vb")),
                ),
            ),
        ),
        ("array", _array_write(builder, node_kind)),
        ("enum_", _enum_write(builder)),
        (
            "option",
            builder.sequence(
                _port(builder, "p_present", "present"),
                _port(builder, "p_out", "output"),
                *_element_lets(builder, _first_element(builder)),
                # matched in place (the option is left as it is), the payload bound by the root's name (through its
                # box when the element scope's root net is held as one)
                builder.if_only(
                    _box_has(builder, builder.use("elem_rnet")),
                    return_snippet(
                        builder.module_builder.match_of(
                            _port_value(builder, "p_out", True),
                            builder.module_builder.string("__ob0"),
                            [
                                (
                                    builder.module_builder.string("some"),
                                    builder.sequence(
                                        builder.module_builder.bind_key(
                                            lower_use(builder, "elem_rk"),
                                            _unboxed(builder, builder.use("elem_rnet"), builder.use("__ob0")),
                                        ),
                                        builder.let("__ob", _run(builder, "elem", True)),
                                        _segment_append(builder, builder.use("__ob")),
                                        builder.let("__pr", _true(builder)),
                                        _port_assign(builder, "p_present", builder.use("__pr"), True),
                                    ),
                                ),
                                (
                                    builder.module_builder.string("none"),
                                    builder.sequence(
                                        builder.let("__pr", _false(builder)),
                                        _port_assign(builder, "p_present", builder.use("__pr"), True),
                                    ),
                                ),
                            ],
                            None,
                        )
                    ),
                ),
                return_snippet(
                    builder.module_builder.match_of(
                        _port_value(builder, "p_out", True),
                        lower_use(builder, "elem_rk"),
                        [
                            (
                                builder.module_builder.string("some"),
                                builder.sequence(
                                    builder.let("__ob", _run(builder, "elem", True)),
                                    _segment_append(builder, builder.use("__ob")),
                                    builder.let("__pr", _true(builder)),
                                    _port_assign(builder, "p_present", builder.use("__pr"), True),
                                ),
                            ),
                            (
                                builder.module_builder.string("none"),
                                builder.sequence(
                                    builder.let("__pr", _false(builder)),
                                    _port_assign(builder, "p_present", builder.use("__pr"), True),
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
                _port(builder, "p_len", "len"),
                _port(builder, "p_out", "output"),
                *_element_lets(builder, _first_element(builder)),
                _root_port(builder, "elem", "p_out"),
                *_length_lets(builder, "p_len"),
                with_length(
                    builder,
                    [
                        builder.let("__sb", _run(builder, "elem", True)),
                        builder.let("__sn", builder.field(builder.use("__sb"), "len")),
                        _segment_append(builder, builder.use("__sb")),
                    ],
                    _checked_length(builder, builder.use("__sn")),
                ),
            ),
        ),
        (
            "captured",
            builder.sequence(
                _port(builder, "p_bytes", "bytes"),
                _port(builder, "p_out", "output"),
                *_element_lets(builder, _first_element(builder)),
                _root_port(builder, "elem", "p_out"),
                return_snippet(
                    builder.let("__cb", _run(builder, "elem", True)),
                    *copy_bytes(
                        builder,
                        "__cc",
                        builder.module_builder.field(builder.use("__cb"), module_binding(builder, "vec_data_key")),
                        builder.field(builder.use("__cb"), "len"),
                    ),
                    _segment_append(builder, builder.use("__cb")),
                    _port_assign(builder, "p_bytes", builder.use("__cc"), True),
                ),
            ),
        ),
        (
            "at",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *_element_lets(builder, _first_element(builder)),
                _root_port(builder, "elem", "p_out"),
                return_snippet(
                    builder.let("__ab", _run(builder, "elem", True)),
                    _segment_append(builder, builder.use("__ab")),
                ),
            ),
        ),
        (
            "scan_back",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *_element_lets(builder, _first_element(builder)),
                *literal_lets(builder, builder.int_of(-1)),
                _root_port(builder, "elem", "p_out"),
                return_snippet(
                    builder.let("__eb", _run(builder, "elem", True)),
                    *_append(
                        builder,
                        field(builder, state(builder), "ssk"),
                        literal_pointer(builder),
                        literal_length(builder),
                    ),
                    _segment_append(builder, builder.use("__eb")),
                ),
            ),
        ),
        (
            "call",
            builder.sequence(
                builder.let(
                    "fn_write",
                    builder.call_method(builder.use("codec"), "pwrite", builder.field(node_kind, "procedure")),
                ),
                return_snippet(
                    builder.let("__w2", _function_call(builder, "fn_write", "call_write")),
                    _segment_append(builder, builder.use("__w2")),
                ),
            ),
        ),
        (
            "serial_custom",
            builder.sequence(
                *_function_lets(builder, "fn_write", builder.field(node_kind, "write"), "serial_write"),
                builder.if_else(
                    builder.equal(
                        builder.field(inarybay_call(builder, "inputs_of", builder.use("node")), "len"),
                        builder.int_of(0),
                    ),
                    return_snippet(
                        new_writer,
                        _function_call(builder, "fn_write", "serial_write"),
                        _segment_append(builder, builder.use("__w2")),
                    ),
                    return_snippet(
                        new_writer,
                        builder.let("__res", _function_call(builder, "fn_write", "serial_write")),
                        _results(builder, builder.use("__res")),
                        _segment_append(builder, builder.use("__w2")),
                    ),
                ),
            ),
        ),
        (
            "custom",
            builder.sequence(
                *_function_lets(builder, "fn_write", builder.field(node_kind, "write"), "custom_write"),
                builder.if_else(
                    builder.equal(
                        builder.field(inarybay_call(builder, "inputs_of", builder.use("node")), "len"),
                        builder.int_of(0),
                    ),
                    return_snippet(_function_call(builder, "fn_write", "custom_write")),
                    return_snippet(
                        builder.let("__res", _function_call(builder, "fn_write", "custom_write")),
                        _results(builder, builder.use("__res")),
                    ),
                ),
            ),
        ),
        (
            "derive",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *_function_lets(builder, "fn_code", builder.field(node_kind, "code"), "derive_write"),
                return_snippet(
                    builder.let("__v", _function_call(builder, "fn_code", "derive_write")),
                    _port_assign(builder, "p_out", builder.use("__v"), True),
                ),
            ),
        ),
        (
            "computed",
            builder.sequence(
                *_function_lets(builder, "fn_compute", builder.field(node_kind, "compute"), "computed_compute"),
                builder.if_else(
                    builder.equal(
                        builder.field(inarybay_call(builder, "inputs_of", builder.use("node")), "len"),
                        builder.int_of(0),
                    ),
                    return_snippet(_function_call(builder, "fn_compute", "computed_compute")),
                    return_snippet(
                        builder.let("__res", _function_call(builder, "fn_compute", "computed_compute")),
                        _results(builder, builder.use("__res")),
                    ),
                ),
            ),
        ),
        (
            "const_",
            builder.sequence(
                _port(builder, "p_in", "input"),
                *_type_lets(builder, "p_in", "cty"),
                by_constant_value(
                    builder,
                    builder.field(node_kind, "value"),
                    lambda kind: builder.sequence(
                        *_literals(builder, kind, builder.int_of(-1)),
                        return_snippet(
                            builder.let("__cv", _constant_value(builder, kind, "cty")),
                            _port_assign(builder, "p_in", builder.use("__cv"), True),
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
                _port(builder, "p_in", "int"),
                _port(builder, "p_out", "output"),
                *_type_lets(builder, "p_in", "it"),
                return_snippet(
                    builder.let(
                        "__iv",
                        builder.if_else(
                            _port_value(builder, "p_out", True),
                            builder.module_builder.as_(builder.number(1), lower_use(builder, "it")),
                            builder.module_builder.as_(builder.number(0), lower_use(builder, "it")),
                        ),
                    ),
                    _port_assign(builder, "p_in", builder.use("__iv"), True),
                ),
            ),
        ),
        ("float_", _float(builder, node_kind, True)),
        (
            "string_utf8",
            builder.sequence(
                _port(builder, "p_in", "bytes"),
                _port(builder, "p_out", "output"),
                return_snippet(
                    *copy_bytes(
                        builder,
                        "__sb",
                        builder.module_builder.field(
                            _port_value(builder, "p_out", True), module_binding(builder, "vec_data_key")
                        ),
                        builder.field(_port_value(builder, "p_out", True), "len"),
                    ),
                    _port_assign(builder, "p_in", builder.use("__sb"), True),
                ),
            ),
        ),
    ]


def _array_write(builder, node_kind):
    """An array: each element's scope written in order into the array's segment (the element's root is the element
    of the array's value in place: `relem`, the index bound by a name unique to the node); the element count is the
    length (dynamic), must be the count (fixed)."""
    array_index = builder.module_builder.scope_use_key(lower_use(builder, "aik"))

    def loop():
        """Snippet statements (made once per snippet) writing the elements into `__ab`, `__an` the element count."""
        return [
            builder.let("__ab", bytes_new(builder)),
            builder.let("__an", builder.field(_port_value(builder, "p_out", True), "len")),
            builder.module_builder.bind_key(lower_use(builder, "aik"), usize(builder, builder.number(0))),
            _loop(
                builder,
                "__al",
                builder.module_builder.operator_lt(array_index, builder.use("__an")),
                builder.let("__eb", _run(builder, "elem", True)),
                builder.call(
                    builder.field(builder.use("__ab"), "extend"),
                    builder.call(builder.field(builder.use("__eb"), "slice"), builder.tuple()),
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
        _port(builder, "p_out", "output"),
        *_element_lets(builder, _first_element(builder)),
        builder.let("aik", key(builder, builder.concatenate(builder.string("__iby_ai"), canonical))),
        builder.call_method(
            builder.call_method_no_argument(builder.use("codec"), "relem"),
            "put",
            builder.tuple(
                key(builder, builder.field(builder.use("elem_rnet"), "uid")),
                builder.list_new(
                    builder.module_builder.types_constkey(),
                    key(builder, builder.field(builder.use("scope"), "uid")),
                    key(builder, builder.field(builder.use("p_out"), "uid")),
                    builder.use("aik"),
                ),
            ),
        ),
        builder.let("mode", builder.field(node_kind, "mode")),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(0)),
            builder.sequence(
                _port(builder, "p_len", "len"),
                *_length_lets(builder, "p_len"),
                with_length(
                    builder,
                    [*loop(), _segment_append(builder, builder.use("__ab"))],
                    _checked_length(builder, builder.use("__an")),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(1)),
            builder.sequence(
                builder.let("count", builder.field(node_kind, "count")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            *loop(),
                            builder.if_only(
                                builder.not_(
                                    builder.equal(builder.use("__an"), usize(builder, lower_use(builder, "count")))
                                ),
                                throw(
                                    builder,
                                    "count",
                                    [
                                        ("len", builder.use("__an")),
                                        ("expected", usize(builder, lower_use(builder, "count"))),
                                    ],
                                ),
                            ),
                            _segment_append(builder, builder.use("__ab")),
                        ),
                    ),
                ),
            ),
        ),
        return_code(
            builder, snippet(builder, builder.sequence(*loop(), _segment_append(builder, builder.use("__ab"))))
        ),
    )


def _enum_write(builder):
    """An enum: the value matched by variant (in place: a union hands its payload out leaving itself as it is; one
    match built as an expression, `expr_match`, so every arm's stores join the match's branches): a variant's payload
    is its scope's root (bound by the root's name), the scope written into the enum's segment, and the variant's tag
    the tag port's value (the default's tag what its tag node's port holds once its scope's values are made)."""
    expr_type = builder.module_builder.types_expr()

    def case(*statements):
        """A case: `stmts`."""
        return builder.push(
            builder.use("cases"),
            builder.call(
                builder.eval_builtin("expr_match_branch"),
                builder.record(
                    entry("condition", builder.stage(builder.lower(builder.use("vname")))),
                    entry("body", builder.stage(builder.sequence(*statements))),
                ),
            ),
        )

    def root(wrap):
        return builder.module_builder.bind_key(lower_use(builder, "vs_rk"), wrap(builder.use("__pl")))

    def by_box(make_case):
        """Host: the case with the payload read through its box when the variant's scope root net is held as one,
        else as it is (`make_case(root)` the case over the root binding statement)."""
        return builder.if_else(
            _box_has(builder, builder.use("vs_rnet")),
            make_case(root(lambda value: _unboxed(builder, builder.use("vs_rnet"), value))),
            make_case(root(lambda value: value)),
        )

    def literal_tag(kind):
        return [
            builder.let("__tv", _constant_value(builder, kind, "tt")),
            _port_assign(builder, "p_tag", builder.use("__tv"), True),
        ]

    return builder.sequence(
        _port(builder, "p_tag", "tag"),
        _port(builder, "p_out", "output"),
        *_type_lets(builder, "p_tag", "tt"),
        *_lend_lets(builder, "p_out", "po"),
        builder.let("cases", builder.list_new(builder.module_builder.builtin("types", "expr_match_branch"))),
        builder.foreach(
            builder.field(builder.use("node"), "default"),
            "d",
            builder.sequence(
                *_element_lets(builder, builder.field(builder.use("d"), "element"), "vs"),
                builder.let(
                    "vname", builder.call_method_no_argument(builder.field(builder.use("d"), "variant"), "name")
                ),
                builder.let(
                    "p_dummy",
                    inarybay_call(
                        builder, "port_named", builder.field(builder.use("d"), "dummy"), builder.string("output")
                    ),
                ),
                by_box(
                    lambda root_statement: case(
                        root_statement,
                        builder.let(
                            "__vb",
                            constant_call(
                                builder,
                                "gen_scope_tag",
                                lower_use(builder, "codec"),
                                lower_key(builder, "vs"),
                                lower_key(builder, "p_dummy"),
                                lower_key(builder, "scope"),
                                lower_key(builder, "p_tag"),
                            ),
                        ),
                        _segment_append(builder, builder.use("__vb")),
                    )
                ),
            ),
        ),
        builder.let("vix", builder.int_of(0)),
        builder.foreach(
            builder.field(builder.use("node"), "variants"),
            "vr",
            builder.sequence(
                builder.let(
                    "vname", builder.call_method_no_argument(builder.field(builder.use("vr"), "variant"), "name")
                ),
                by_constant_value(
                    builder,
                    builder.field(builder.use("vr"), "tag"),
                    lambda kind: builder.sequence(
                        *_literals(builder, kind, builder.use("vix")),
                        builder.if_else(
                            builder.equal(
                                builder.field(builder.field(builder.use("vr"), "element"), "len"), builder.int_of(0)
                            ),
                            case(
                                *literal_tag(kind),
                                builder.let("__vb", bytes_new(builder)),
                                builder.call(builder.field(builder.use("__vb"), "move"), builder.tuple()),
                            ),
                            builder.sequence(
                                *_element_lets(
                                    builder,
                                    builder.call_method(
                                        builder.field(builder.use("vr"), "element"), "get", builder.int_of(0)
                                    ),
                                    "vs",
                                ),
                                by_box(
                                    lambda root_statement: case(
                                        root_statement,
                                        builder.let("__vb", _run(builder, "vs", True)),
                                        *literal_tag(kind),
                                        _segment_append(builder, builder.use("__vb")),
                                    )
                                ),
                            ),
                        ),
                    ),
                ),
                builder.increment(builder.use("vix")),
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
                            entry("base", builder.stage(_port_value_lent(builder, "p_out", "po_b"))),
                            entry("element_key", builder.stage(builder.string("__pl"))),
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
        _port(builder, "p_out", "output"),
        *_type_lets(builder, "p_out", "ot"),
        builder.let("codes", builder.list_new(code_type(builder))),
        builder.foreach(
            builder.field(builder.use("node"), "fields"),
            "f",
            builder.sequence(
                builder.let("fp", builder.field(builder.use("f"), "port")),
                builder.let(
                    "fk",
                    key(builder, builder.call_method_no_argument(builder.field(builder.use("f"), "field"), "name")),
                ),
                *assign_does(builder, "fp", True),
                builder.if_only(
                    builder.use("adoes"),
                    push_code(
                        builder,
                        "codes",
                        snippet(
                            builder,
                            _port_assign(
                                builder,
                                "fp",
                                builder.module_builder.field(
                                    _port_value(builder, "p_out", True), lower_use(builder, "fk")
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


def _stream_arms(builder):
    node_kind = builder.use("__k")
    held = return_code(builder, snippet(builder, _segment_stream(builder)))
    arms = [
        (tag, held)
        for tag in ["fixed_range", "varint", "array", "enum_", "option", "sized", "captured", "call", "serial_custom"]
    ]

    def fixup(end, position):
        """Snippet statements: the node's segment appended to the stream root's fixups (`pos` a usize; the record's
        layout: inarybay_llvm_rt's `iby_fixups_len`)."""
        return [
            builder.let("__fo", builder.field(builder.use("__fx"), "len")),
            builder.call(
                builder.field(builder.use("__fx"), "zeroed"),
                builder.module_builder.operator_add(builder.use("__fo"), builder.number(FIXUP_HEADER_SIZE)),
            ),
            *[
                dynamic_call(
                    builder,
                    "iby_put_uint",
                    builder.module_builder.operator_add(
                        builder.module_builder.field(builder.use("__fx"), module_binding(builder, "vec_data_key")),
                        builder.module_builder.operator_add(builder.use("__fo"), builder.number(offset)),
                    ),
                    usize(builder, builder.number(width)),
                    _false(builder),
                    wrap(builder, value, module_binding(builder, "t_u64")),
                )
                for offset, width, value in [
                    (0, 1, _true(builder) if end else _false(builder)),
                    (1, 8, position),
                    (9, 8, builder.field(field(builder, state(builder), "ssk"), "len")),
                ]
            ],
            builder.call(
                builder.field(builder.use("__fx"), "extend"),
                builder.call(builder.field(field(builder, state(builder), "ssk"), "slice"), builder.tuple()),
            ),
        ]

    def with_segment(*statements):
        return return_code(builder, snippet(builder, builder.sequence(*statements)))

    region = lambda room: throw(  # noqa: E731
        builder, "region", [("len", builder.field(field(builder, state(builder), "ssk"), "len")), ("room", room)]
    )  # noqa: E731
    arms += [
        (
            "dynamic_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                return_code(builder, snippet(builder, _extend(builder, _port_value(builder, "p_out", True)))),
            ),
        ),
        (
            "remaining_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                return_code(builder, snippet(builder, _extend(builder, _port_value(builder, "p_out", True)))),
            ),
        ),
        (
            "delimited_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *literal_lets(builder, builder.int_of(-1)),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            _extend(builder, _port_value(builder, "p_out", True)),
                            *_append(builder, builder.use("__out"), literal_pointer(builder), literal_length(builder)),
                        ),
                    ),
                ),
            ),
        ),
        (
            "align",
            builder.sequence(
                builder.let("al", builder.field(node_kind, "alignment")),
                builder.let("sh", builder.field(node_kind, "shift")),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            builder.let("__pad", _pad(builder, builder.field(builder.use("__out"), "len"))),
                            builder.call(
                                builder.field(builder.use("__out"), "zeroed"),
                                builder.module_builder.operator_add(
                                    builder.field(builder.use("__out"), "len"), builder.use("__pad")
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        (
            "at",
            builder.sequence(
                _port(builder, "p_pos", "pos"),
                *_count_lets(builder, "__cn", _port_value(builder, "p_pos", True), "p_pos", True),
                builder.if_else(
                    builder.field(node_kind, "end"),
                    with_segment(
                        _count(builder, "__p", "__cn"),
                        builder.if_only(
                            builder.module_builder.operator_gt(
                                builder.field(field(builder, state(builder), "ssk"), "len"), builder.use("__p")
                            ),
                            region(builder.use("__p")),
                        ),
                        *fixup(True, builder.use("__p")),
                    ),
                    with_segment(_count(builder, "__p", "__cn"), *fixup(False, builder.use("__p"))),
                ),
            ),
        ),
        (
            "scan_back",
            builder.sequence(
                builder.let(
                    "maxd",
                    builder.call_method(
                        builder.field(node_kind, "max_distance"), "wrap", builder.module_builder.types_int()
                    ),
                ),
                with_segment(
                    builder.if_only(
                        builder.module_builder.operator_gt(
                            builder.field(field(builder, state(builder), "ssk"), "len"),
                            usize(builder, lower_use(builder, "maxd")),
                        ),
                        region(usize(builder, lower_use(builder, "maxd"))),
                    ),
                    *fixup(True, builder.field(field(builder, state(builder), "ssk"), "len")),
                ),
            ),
        ),
    ]
    return arms


# --- node functions ---


def function_arguments(builder, top):
    """`gen_args((codec, scope, node, mode))`: the argument record of the node's function (see ARGUMENT_MODES): a
    procedure's call `(__data, __end, __pos, <params>)` reading, `(value, <params>)` writing; a function's
    `{ctx, inputs, context, bytes_new}` and kin (`inputs`/`context` the value of a single port, a tuple
    of several, `()` for none; a custom node's read inputs taken: a dropping one moved out of its slot (the function
    owns it), a plain one copied; `bytes_new` the codec's byte vec constructor (an owner out), for a function making
    bytes or text; a custom node's `types`, `ctors` and `lists` (`model_code_values`), for a function making a list, an
    object or a union value of the model; a serial function's input `data` (at the position) and `len` (what remains
    of the region), its output `out`, the segment's buffer `__w2`). `gen_results((codec, scope, node, res))`: a writing
    function's result stored to the node's inputs (one value, or each element of a tuple); `gen_spread((codec, scope,
    node, r))` the elements of the tuple `r` (a binding) stored."""
    constkey_type = builder.module_builder.types_constkey()

    def put(name, code_value):
        return builder.call_method(
            builder.use("rf"),
            "put",
            builder.tuple(
                key(builder, builder.string(name)),
                builder.eresult_ok(builder.module_builder.types_code_value(), code_value),
            ),
        )

    def put_index(index_expr, code_value):
        return builder.call_method(
            builder.use("rf"),
            "put",
            builder.tuple(
                builder.call(
                    builder.eval_builtin("constkey_int"),
                    builder.call_method(index_expr, "wrap", builder.module_builder.types_long()),
                ),
                builder.eresult_ok(builder.module_builder.types_code_value(), code_value),
            ),
        )

    def context_value(writing):
        return snippet(
            builder,
            builder.module_builder.as_(
                builder.record(
                    entry(
                        "node",
                        builder.module_builder.field(
                            builder.call(lower_use(builder, "nid"), builder.tuple()), builder.number(0)
                        ),
                    ),
                    entry("offset", position(builder, None if writing else builder.use("__pos"))),
                ),
                module_binding(builder, "ctx_t"),
            ),
        )

    def tuple_code_value(ports_expr, write, take=False):
        """Host: the code value of the ports' values: the value itself for one port, a tuple for several, `()` for none.
        Writing, each value is lent as its net's `lent` type (`_port_value_lent`: a dropping value read in place, an
        array's element say, is a borrow the function binds; a plain one a copy); reading, the stored value is already a
        reference or a copy (gen_val's `held`), or with `take` (a custom node's inputs: the raw form the function
        presents, which nothing reads after it) a dropping value is the function's own (`gen_take`: moved out of its
        slot, so the function moves its parts into what it yields), a plain one a copy."""

        def port_code_value(port_binding):
            if take:
                value_type = builder.call_method_no_argument(
                    builder.call_method(
                        builder.use("codec"), "info", inarybay_call(builder, "net_of", builder.use(port_binding))
                    ),
                    "type",
                )
                return builder.if_else(
                    builder.field(
                        builder.call(
                            builder.module_builder.eval_aspect_lookup(),
                            builder.tuple(value_type, builder.lower(builder.use("drop_i")), xx(builder)),
                        ),
                        "is_some",
                    ),
                    snippet(builder, _port_take(builder, port_binding)),
                    snippet(
                        builder,
                        constant_call(
                            builder,
                            "gen_val",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            lower_key(builder, port_binding),
                            builder.boolean(False),
                        ),
                    ),
                )
            if not write:
                return snippet(
                    builder,
                    constant_call(
                        builder,
                        "gen_val",
                        lower_use(builder, "codec"),
                        lower_key(builder, "scope"),
                        lower_key(builder, port_binding),
                        builder.boolean(False),
                    ),
                )
            return builder.module_builder.labeled(
                "__lv",
                builder.sequence(
                    *_lend_lets(builder, port_binding, "lp"),
                    builder.module_builder.return_to(
                        "__lv", snippet(builder, _port_value_lent(builder, port_binding, "lp_b"))
                    ),
                ),
            )

        return builder.module_builder.labeled(
            "__tv",
            builder.sequence(
                builder.let("__ps", ports_expr),
                builder.if_only(
                    builder.equal(builder.field(builder.use("__ps"), "len"), builder.int_of(0)),
                    builder.module_builder.return_to("__tv", snippet(builder, builder.tuple())),
                ),
                builder.if_only(
                    builder.equal(builder.field(builder.use("__ps"), "len"), builder.int_of(1)),
                    builder.sequence(
                        builder.let("__p0", builder.call_method(builder.use("__ps"), "get", builder.int_of(0))),
                        builder.module_builder.return_to("__tv", port_code_value("__p0")),
                    ),
                ),
                builder.let(
                    "__parts",
                    builder.map_new(
                        constkey_type,
                        builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
                    ),
                ),
                builder.let("__i", builder.int_of(0)),
                builder.foreach(
                    builder.use("__ps"),
                    "__pi",
                    builder.sequence(
                        builder.call_method(
                            builder.use("__parts"),
                            "put",
                            builder.tuple(
                                builder.call(
                                    builder.eval_builtin("constkey_int"),
                                    builder.call_method(
                                        builder.use("__i"), "wrap", builder.module_builder.types_long()
                                    ),
                                ),
                                builder.eresult_ok(builder.module_builder.types_code_value(), port_code_value("__pi")),
                            ),
                        ),
                        builder.increment(builder.use("__i")),
                    ),
                ),
                builder.module_builder.return_to("__tv", record_target(builder, builder.use("__parts"))),
            ),
        )

    def inputs(write, take=False):
        return tuple_code_value(inarybay_call(builder, "inputs_of", builder.use("node")), write, take)

    def model_code_values():
        """Host statements: a custom node's `types`, `ctors` and `lists` (every one a record of constants lowered in,
        empty when the model has none): `types` the llvm type of each named type of the model by name; `ctors` the
        constructors of each union's variants, by union name then variant name (a function over the payload, as
        `bytes_new` is one over `()`); `lists` the constructors of the node's list-typed ports' vecs by port name
        (`output` the value's)."""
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
            builder.let("__mtypes", builder.map_new(constkey_type, code_value_result_type)),
            builder.let("__mctors", builder.map_new(constkey_type, code_value_result_type)),
            builder.foreach(
                builder.call_method_no_argument(builder.call_method_no_argument(builder.use("gr"), "model"), "handles"),
                "__mh",
                builder.sequence(
                    put_in(
                        "__mtypes",
                        builder.call_method_no_argument(builder.use("__mh"), "name"),
                        snippet(
                            builder, builder.lower(builder.call_method(builder.use("gr"), "type", builder.use("__mh")))
                        ),
                    ),
                    builder.match_of(
                        builder.call_method_no_argument(builder.use("__mh"), "kind"),
                        "__mk",
                        builder.sequence(),
                        entry(
                            "union",
                            builder.sequence(
                                builder.let("__mvs", builder.map_new(constkey_type, code_value_result_type)),
                                builder.foreach(
                                    builder.call_method_no_argument(builder.use("__mh"), "variants"),
                                    "__mv",
                                    put_in(
                                        "__mvs",
                                        builder.call_method_no_argument(builder.use("__mv"), "name"),
                                        snippet(
                                            builder,
                                            builder.lower(
                                                builder.call_method(builder.use("gr"), "ctor", builder.use("__mv"))
                                            ),
                                        ),
                                    ),
                                ),
                                put_in(
                                    "__mctors",
                                    builder.call_method_no_argument(builder.use("__mh"), "name"),
                                    record_target(builder, builder.use("__mvs")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            put("types", record_target(builder, builder.use("__mtypes"))),
            put("ctors", record_target(builder, builder.use("__mctors"))),
            builder.let("__mlists", builder.map_new(constkey_type, code_value_result_type)),
            builder.foreach(
                builder.field(builder.use("node"), "ports"),
                "__mp",
                builder.sequence(
                    builder.let(
                        "__mr",
                        inarybay_call(
                            builder,
                            "ptype_ref",
                            builder.call_method(
                                builder.field(inarybay_call(builder, "net_of", builder.use("__mp")), "type"),
                                "get",
                                builder.int_of(0),
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.match_of(
                            builder.call_method_no_argument(builder.use("__mr"), "view"),
                            "__mrv",
                            false_,
                            entry("list", true_),
                        ),
                        builder.sequence(
                            _info(builder, "list_of", builder.use("__mr"), "__mli"),
                            put_in(
                                "__mlists",
                                builder.field(builder.use("__mp"), "name"),
                                snippet(
                                    builder, builder.lower(builder.call_method_no_argument(builder.use("__mli"), "new"))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            put("lists", record_target(builder, builder.use("__mlists"))),
        ]

    def contexts(write):
        return tuple_code_value(inarybay_call(builder, "contexts_of", builder.use("node")), write)

    def mode(mode_name, *statements):
        return builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(ARGUMENT_MODES[mode_name])), builder.sequence(*statements)
        )

    record_value = record_target(builder, builder.use("rf"))

    def parameters(first, write):
        """Host: the procedure's parameters, the call's elements from `first` on."""
        return [
            builder.let(
                "proc",
                builder.match_of(
                    builder.field(builder.use("node"), "kind"),
                    "__ck",
                    builder.module_builder.panic(builder.string("inarybay-llvm: not a call node")),
                    entry("call", builder.field(builder.use("__ck"), "procedure")),
                ),
            ),
            builder.let("pi", builder.int_of(first)),
            builder.foreach(
                builder.field(builder.use("proc"), "params"),
                "pp",
                builder.sequence(
                    builder.let(
                        "cp",
                        inarybay_call(
                            builder, "port_named", builder.use("node"), builder.field(builder.use("pp"), "name")
                        ),
                    ),
                    put_index(
                        builder.use("pi"),
                        snippet(
                            builder,
                            constant_call(
                                builder,
                                "gen_val",
                                lower_use(builder, "codec"),
                                lower_key(builder, "scope"),
                                lower_key(builder, "cp"),
                                builder.boolean(write),
                            ),
                        ),
                    ),
                    builder.increment(builder.use("pi")),
                ),
            ),
        ]

    output_mutable = snippet(builder, builder.module_builder.as_(builder.use("__w2"), lower_use(builder, "bmut")))
    # the written value, lent (the modes passing it bind its port and lend type first)
    value_lets = [
        builder.let("p_out", inarybay_call(builder, "port_named", builder.use("node"), builder.string("output"))),
        *_lend_lets(builder, "p_out", "ot"),
    ]
    value = snippet(builder, _port_value_lent(builder, "p_out", "ot_b"))
    cf_impl(
        builder,
        top,
        "gen_args",
        body(
            builder,
            *arguments(
                builder,
                "gen_args",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("node", "node"), ("mode", "int")],
            ),
            builder.let(
                "nid",
                builder.call_method(
                    builder.use("codec"), "id_by", key(builder, builder.field(builder.use("node"), "uid"))
                ),
            ),
            builder.let("gr", builder.call_method_no_argument(builder.use("codec"), "graph")),
            builder.let(
                "bmut",
                builder.call_method_no_argument(builder.call_method_no_argument(builder.use("codec"), "bytes"), "mut"),
            ),
            builder.let(
                "bnew",
                builder.call_method_no_argument(builder.call_method_no_argument(builder.use("codec"), "bytes"), "new"),
            ),
            builder.let(
                "rf",
                builder.map_new(
                    constkey_type,
                    builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
                ),
            ),
            # a function (not a procedure's call) can make byte vecs: the codec's constructor and adopting type
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("mode"), builder.int_of(ARGUMENT_MODES["serial_read"])),
                put("bytes_new", snippet(builder, lower_use(builder, "bnew"))),
            ),
            mode(
                "call_read",
                put_index(builder.int_of(0), snippet(builder, builder.use("__data"))),
                put_index(builder.int_of(1), snippet(builder, builder.use("__end"))),
                put_index(builder.int_of(2), snippet(builder, builder.use("__pos"))),
                *parameters(3, False),
            ),
            # (a procedure with no parameter takes the value alone: a call's single argument is the value itself)
            mode(
                "call_write",
                *value_lets,
                *parameters(1, True),
                builder.if_only(
                    builder.equal(
                        builder.field(builder.field(builder.use("proc"), "params"), "len"), builder.int_of(0)
                    ),
                    return_code(builder, value),
                ),
                put_index(builder.int_of(0), value),
            ),
            mode(
                "serial_read",
                put("ctx", context_value(False)),
                put("data", snippet(builder, _here(builder))),
                put(
                    "len",
                    snippet(builder, builder.module_builder.operator_sub(builder.use("__end"), builder.use("__pos"))),
                ),
                put("inputs", inputs(False)),
                put("context", contexts(False)),
            ),
            mode(
                "serial_write",
                *value_lets,
                put("ctx", context_value(True)),
                put("out", output_mutable),
                put("value", value),
                put("context", contexts(True)),
            ),
            mode(
                "custom_read",
                put("ctx", context_value(False)),
                put("inputs", inputs(False, True)),
                put("context", contexts(False)),
                *model_code_values(),
            ),
            mode(
                "custom_write",
                *value_lets,
                put("ctx", context_value(True)),
                put("value", value),
                put("context", contexts(True)),
                *model_code_values(),
            ),
            mode("derive", put("ctx", context_value(False)), put("context", contexts(False))),
            mode("derive_write", put("ctx", context_value(True)), put("context", contexts(True))),
            mode("check", put("ctx", context_value(False)), put("inputs", contexts(False))),
            mode(
                "computed_check",
                put("ctx", context_value(False)),
                put("inputs", inputs(False)),
                put("context", contexts(False)),
            ),
            mode("computed_compute", put("ctx", context_value(True)), put("context", contexts(True))),
            return_code(builder, record_value),
        ),
    )
    result = graft(builder, builder.use("res"))
    cf_impl(
        builder,
        top,
        "gen_results",
        body(
            builder,
            *arguments(
                builder,
                "gen_results",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("node", "node"), ("res", None)],
            ),
            builder.let("ins", inarybay_call(builder, "inputs_of", builder.use("node"))),
            builder.if_only(
                builder.equal(builder.field(builder.use("ins"), "len"), builder.int_of(1)),
                builder.sequence(
                    builder.let("p0", builder.call_method(builder.use("ins"), "get", builder.int_of(0))),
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
                                result,
                                builder.boolean(True),
                            ),
                        ),
                    ),
                ),
            ),
            return_code(
                builder,
                snippet(
                    builder,
                    builder.sequence(
                        builder.let("__r", result),
                        constant_call(
                            builder,
                            "gen_spread",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            lower_key(builder, "node"),
                            builder.use("__r"),
                        ),
                    ),
                ),
            ),
        ),
    )
    cf_impl(
        builder,
        top,
        "gen_spread",
        body(
            builder,
            *arguments(
                builder,
                "gen_spread",
                [("codec", codec_spec(builder)), ("scope", "scope"), ("node", "node"), ("r", None)],
            ),
            builder.let("codes", builder.list_new(code_type(builder))),
            builder.let("i", builder.int_of(0)),
            builder.foreach(
                inarybay_call(builder, "inputs_of", builder.use("node")),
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
                                    "__ri",
                                    builder.module_builder.field(
                                        graft(builder, builder.use("r")), lower_use(builder, "ik")
                                    ),
                                ),
                                constant_call(
                                    builder,
                                    "gen_assign",
                                    lower_use(builder, "codec"),
                                    lower_key(builder, "scope"),
                                    lower_key(builder, "pi"),
                                    builder.use("__ri"),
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
