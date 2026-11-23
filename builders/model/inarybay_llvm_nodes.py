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
    LIB,
    M,
    RT,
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
    tm_ref,
    tml,
    trap,
    usize,
    wrap,
)
from .inarybay_llvm_rt import FIXUP_HEAD

# gen_args modes: what the node's function is called for
ARG_MODES = {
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
    return builder.module_builder.as_(builder.boolean(True), M(builder, "t_i1"))


def _false(builder):
    return builder.module_builder.as_(builder.boolean(False), M(builder, "t_i1"))


def _hb(builder, x):
    """A host boolean."""
    return builder.module_builder.as_(builder.boolean(x), builder.module_builder.types_bool())


def _port(builder, var, name):
    return builder.let(var, inarybay_call(builder, "port_named", builder.use("node"), builder.string(name)))


def _V(builder, port_var, write):
    return constant_call(
        builder,
        "gen_val",
        lower_use(builder, "codec"),
        lower_key(builder, "scope"),
        lower_key(builder, port_var),
        builder.boolean(bool(write)),
    )


def _VR(builder, port_var, ref_var):
    """Writing: the port's value lent as the type the host local `ref_var` holds (`_lend_lets`)."""
    return builder.module_builder.as_(_V(builder, port_var, True), lower_use(builder, ref_var))


def _TK(builder, port_var):
    return constant_call(
        builder, "gen_take", lower_use(builder, "codec"), lower_key(builder, "scope"), lower_key(builder, port_var)
    )


def _A(builder, port_var, value, write):
    """Snippet: `value` assigned to the port in the pass."""
    return constant_call(
        builder,
        "gen_assign",
        lower_use(builder, "codec"),
        lower_key(builder, "scope"),
        lower_key(builder, port_var),
        value,
        builder.boolean(bool(write)),
    )


def _type_lets(builder, port_var, bind):
    """Host lets: the type of the port's net's value as `bind`, its ref as `bind_ref`."""
    return [
        builder.let(bind + "_net", inarybay_call(builder, "net_of", builder.use(port_var))),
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


def _lend_lets(builder, port_var, bind):
    """Host lets: `_type_lets`, and the type the port's value is lent as (`bind_b`: the net's `lent`, one type per net:
    inarybay_llvm_gen.build)."""
    return [
        *_type_lets(builder, port_var, bind),
        builder.let(
            bind + "_b",
            builder.call_method_no_argument(
                builder.call_method(builder.use("codec"), "info", builder.use(bind + "_net")), "lent"
            ),
        ),
    ]


def _len_lets(builder, port_var):
    """Host lets for a length port: its assignment `lmode`, its int's type `lt`, `lsigned` and `lbits`, and `lvbits`,
    the bits a value of it has (its width less the sign bit when signed)."""
    panic = builder.module_builder.panic(builder.string("inarybay-llvm: a length that is not an integer"))
    return [
        builder.let("lmode", inarybay_call(builder, "assign_mode", builder.use(port_var), _hb(builder, True))),
        *_int_lets(builder, port_var, panic),
    ]


def _int_lets(builder, port_var, panic):
    """Host lets for an int port (`panic` when it is not an int): its type `lt`, `lsigned`, `lbits` and `lvbits` (the
    bits a value of it has: its width less the sign bit when signed)."""
    view = builder.call_method_no_argument(builder.use("lt_ref"), "view")
    return [
        *_type_lets(builder, port_var, "lt"),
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


def _checked_len(builder, n_expr):
    """Snippet statements assigning the length `n_expr` (a usize) to the port `p_len` (`_len_lets` bound): the one
    conversion of a length to a length field, a range error when it does not fit the port's integer (its `lvbits`;
    the wrap of a usize to u64 widens on every triple, so it is exact)."""
    return [
        builder.let("__ln", wrap(builder, n_expr, M(builder, "t_u64"))),
        builder.if_only(
            builder.not_(RT(builder, "iby_fits_u", builder.use("__ln"), i32(builder, lower_use(builder, "lvbits")))),
            throw(
                builder,
                "range",
                [
                    ("value", wrap(builder, builder.use("__ln"), M(builder, "t_i64"))),
                    ("bits", i32(builder, lower_use(builder, "lbits"))),
                ],
            ),
        ),
        builder.let("__lv", wrap(builder, builder.use("__ln"), lower_use(builder, "lt"))),
        _A(builder, "p_len", builder.use("__lv"), True),
    ]


def _eof_check(builder, n_expr):
    """Snippet: an eof error when fewer than `n_expr` (a usize binding or constant: `_count`) bytes remain in the
    region."""
    return builder.if_only(
        builder.module_builder.operator_lt(
            builder.module_builder.operator_sub(builder.use("__end"), builder.use("__pos")), n_expr
        ),
        throw(builder, "eof", [("needed", n_expr)], builder.use("__pos")),
    )


def _count_lets(builder, cvar, value, port_var, write=False):
    """Host lets: `cvar`, the code of the count or position `value` (an integer read from the input, yielded by a
    node function or, `write`, the value of a position field written) as a usize, grafted where it is used: the one
    conversion of a count field to a usize. The int port `port_var` (None: a node function's count, its width not
    the codec's) unsigned of at most 32 bits widens losslessly on every triple (`as`); any other is checked: a
    `range` error (`bits` usize's width) unless it is 0 or more and fits a usize (and an i64), so no count is
    negative or wrapped where it is used (reading, at `__pos`)."""
    checked = snippet(builder, _checked_count(builder, value, write))
    if port_var is None:
        return [builder.let(cvar, checked)]
    panic = builder.module_builder.panic(builder.string("inarybay-llvm: a count that is not an integer"))
    widens = and_bool(
        builder,
        builder.not_(builder.use("lsigned")),
        builder.module_builder.operator_le(builder.use("lbits"), builder.int_of(32)),
    )
    return [
        *_int_lets(builder, port_var, panic),
        builder.let(cvar, builder.if_else(widens, snippet(builder, usize(builder, value)), checked)),
    ]


def _checked_count(builder, value, write):
    """Snippet: the count `value` as a usize, checked (`_count_lets`)."""
    w = builder.use("__cw")
    bits = i32(builder, M(builder, "usize_bits"))
    return _valued(
        builder,
        "__cnt",
        builder.let("__cw", wrap(builder, value, M(builder, "t_i64"))),
        builder.if_only(
            builder.not_(
                builder.if_else(
                    builder.module_builder.operator_lt(w, builder.number(0)),
                    _false(builder),
                    RT(builder, "iby_fits_u", wrap(builder, w, M(builder, "t_u64")), bits),
                )
            ),
            throw(builder, "range", [("value", w), ("bits", bits)], None if write else builder.use("__pos")),
        ),
        wrap(builder, w, M(builder, "t_usize")),
    )


def _count(builder, bind, cvar):
    """Snippet: `bind` (a usize) bound to the count `_count_lets` made as `cvar`."""
    return builder.let(bind, graft(builder, builder.use(cvar)))


def _bump(builder, n_expr):
    return builder.module_builder.set(
        builder.use("__pos"), builder.module_builder.operator_add(builder.use("__pos"), n_expr)
    )


def _here(builder):
    return builder.module_builder.operator_add(builder.use("__data"), builder.use("__pos"))


def _seg_set(builder, value):
    """Snippet: the bytes of `value` (a byte vec) appended to the node's segment (a field of the writing state, empty
    until then)."""
    return builder.call(
        builder.field(field(builder, state(builder), "ssk"), "extend"),
        builder.call(builder.field(value, "slice"), builder.tuple()),
    )


def _seg_stream(builder):
    """Snippet: the node's segment appended to the scope's output."""
    return _extend(builder, field(builder, state(builder), "ssk"))


def _extend(builder, value):
    """Snippet: the bytes of the byte vec `value` (a borrow or a binding) appended to the scope's output."""
    return builder.call(
        builder.field(builder.use("__out"), "extend"), builder.call(builder.field(value, "slice"), builder.tuple())
    )


def _run(builder, elem_var, write):
    """Snippet: the nested scope `elem_var` run: its block's value (reading: its root; writing: its buffer)."""
    return constant_call(
        builder, "gen_scope", lower_use(builder, "codec"), lower_key(builder, elem_var), builder.boolean(bool(write))
    )


def _root_port(builder, elem_var, port_var):
    """Host, writing: the nested scope's root is the value of the port `port_var` of the node's scope (codec
    `rport`)."""
    return builder.call_method(
        builder.call_method_no_argument(builder.use("codec"), "rport"),
        "put",
        builder.tuple(
            key(builder, builder.field(builder.use(elem_var + "_rnet"), "uid")),
            builder.list_new(
                builder.module_builder.types_constkey(),
                key(builder, builder.field(builder.use("scope"), "uid")),
                key(builder, builder.field(builder.use(port_var), "uid")),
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


def _boxed(builder, net_expr, x):
    """Snippet: the value `x` of the net (the type itself) moved into a fresh box (themodel-llvm `box`), as its
    holder stores it; the net's handle and the graph lowered in."""
    k = key(builder, builder.field(net_expr, "uid"))
    return builder.call(
        up(builder, builder.field(builder.use("tml"), "box")),
        builder.tuple(
            builder.lower(builder.call_method_no_argument(builder.use("codec"), "graph")),
            builder.lower(
                builder.call_method(builder.call_method_no_argument(builder.use("codec"), "boxes"), "get", k)
            ),
            x,
        ),
    )


def _unboxed(builder, net_expr, x):
    """Snippet: the value a holder stores as the box `x` (the net's), in place: the box's element as the one type the
    net's value is lent as (its netinfo's `lent`: a borrow of it when it drops), which a payload binding holds."""
    lent = builder.call_method_no_argument(builder.call_method(builder.use("codec"), "info", net_expr), "lent")
    return builder.module_builder.as_(builder.call(builder.field(x, "get"), builder.tuple()), builder.lower(lent))


def _elem_lets(builder, elem_expr, var="elem"):
    """Host lets: the nested scope `var`, its root port `var_rp` and net `var_rnet`, its root's binding name `var_rk`
    (writing, a match binds the payload by it), its root's ref `var_ref` and type `var_t`."""
    return [
        builder.let(var, elem_expr),
        builder.let(var + "_rp", inarybay_call(builder, "root_port", builder.use(var))),
        builder.let(var + "_rnet", inarybay_call(builder, "net_of", builder.use(var + "_rp"))),
        builder.let(var + "_rk", root_key(builder, builder.field(builder.use(var + "_rnet"), "uid"))),
        builder.let(
            var + "_ref",
            inarybay_call(
                builder,
                "ptype_ref",
                builder.call_method(builder.field(builder.use(var + "_rnet"), "type"), "get", builder.int_of(0)),
            ),
        ),
        builder.let(
            var + "_t",
            builder.call_method_no_argument(
                builder.call_method(builder.use("codec"), "info", builder.use(var + "_rnet")), "type"
            ),
        ),
    ]


def _first_elem(builder):
    return builder.call_method(builder.field(builder.use("node"), "element"), "get", builder.int_of(0))


def _info(builder, name, ref_expr, bind):
    """Host let: themodel-llvm's `name` info (`list_of`, `option_of`) of `ref_expr` as `bind`."""
    return builder.let(
        bind,
        tml(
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


def _valued(builder, label, *stmts):
    """A block yielding its last element (an `if` or `match` arm: a sequence ending in a value yields nothing)."""
    return builder.module_builder.labeled(
        label, builder.sequence(*stmts[:-1], builder.module_builder.return_to(label, stmts[-1]))
    )


def lit_lets(builder, which):
    """Host lets (`node`, `codec` bound): `lit_p`, the data dependency (a constant byte array of the module) holding
    a literal of the node: its own (`which` -1: a delimiter, a signature, a constant's text or bytes) or the tag of
    its variant `which` (an enum's), one dependency per literal of the codec (`codec.lits`, by the node and the
    index); `lit_n`, its length (`lit_dep`, a function of its own: inlined at every literal site it made `gen_node`'s
    body too large for one JVM method). Generated code reads it in place (`lit_ptr`, `lit_len`): no literal is built
    at run time."""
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


def lit_fn(builder, top):
    """`lit_dep((codec, node, which))`: the data dependency holding the node's literal `which` (lit_lets) and its
    length, made once per literal of the codec (`codec.lits`)."""
    ub = builder.module_builder.builtin("types", "ubyte")
    canon = lambda k: builder.call(builder.eval_builtin("constkey_canonical"), key(builder, k))  # noqa: E731
    lits = builder.call_method_no_argument(builder.use("codec"), "lits")

    def constv_bytes(tv):
        return builder.match_of(
            tv,
            "__lc",
            builder.module_builder.panic(builder.string("inarybay-llvm: a literal that is not text or bytes")),
            entry(
                "str",
                builder.foreach(
                    builder.call(builder.module_builder.eval_str_utf8(), builder.field(builder.use("__lc"), "v")),
                    "__sb",
                    builder.push(
                        builder.field(builder.use("lit"), "v"), builder.call_method(builder.use("__sb"), "wrap", ub)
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
            builder.let("lit", builder.record(entry("v", builder.list_new(ub)))),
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
                    entry("const_", constv_bytes(builder.field(builder.use("__lk"), "value"))),
                ),
                constv_bytes(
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
                        canon(builder.field(builder.use("node"), "uid")),
                        builder.string("/"),
                        builder.call_method_no_argument(builder.use("lit_w"), "to_string"),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.call_method(lits, "has", builder.use("lit_k"))),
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
                        lits,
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
                builder.tuple(builder.call_method(lits, "get", builder.use("lit_k")), builder.use("lit_n"))
            ),
        ),
    )


def _lits(builder, kind, which):
    """Host lets of the constant's literal (`lit_lets`) when its kind holds one (text or bytes)."""
    return lit_lets(builder, which) if kind in ("str", "bytes") else []


def lit_ptr(builder):
    """Snippet: the pointer to the literal's bytes (`lit_lets` bound)."""
    return builder.call(lower_use(builder, "lit_p"), builder.tuple())


def lit_len(builder):
    """Snippet: the literal's length, a usize (`lit_lets` bound)."""
    return usize(builder, lower_use(builder, "lit_n"))


def _append(builder, vec, ptr, n):
    """Snippet statements appending the `n` bytes at `ptr` to the byte vec `vec` (a place)."""
    return [
        builder.let("__ao", builder.field(vec, "len")),
        builder.call(builder.field(vec, "zeroed"), builder.module_builder.operator_add(builder.use("__ao"), n)),
        RT(
            builder,
            "iby_copy",
            builder.module_builder.operator_add(
                builder.module_builder.field(vec, M(builder, "vec_data_key")), builder.use("__ao")
            ),
            ptr,
            n,
        ),
    ]


def _const_cond(builder, kind, value):
    """Snippet: whether `value` (a snippet expression of the constant's type: a byte vec for text and bytes) equals
    the constant (`tvv` host local; text and bytes: the literal `lit_lets` bound)."""
    if kind == "int":
        return builder.equal(
            wrap(builder, value, M(builder, "t_i64")),
            builder.module_builder.as_(lower_use(builder, "tvv"), M(builder, "t_i64")),
        )
    if kind == "bool":
        return builder.equal(value, builder.module_builder.as_(lower_use(builder, "tvv"), M(builder, "t_i1")))
    return _valued(
        builder,
        "__cc",
        builder.let("__cx", value),
        RT(
            builder,
            "iby_bytes_eq",
            builder.module_builder.field(builder.use("__cx"), M(builder, "vec_data_key")),
            builder.field(builder.use("__cx"), "len"),
            lit_ptr(builder),
            lit_len(builder),
        ),
    )


def _const_value(builder, kind, type_var):
    """Snippet: the constant as a value of the type bound as `type_var` (text and bytes: a new owned byte vec, a copy
    of the literal `lit_lets` bound: the value is stored)."""
    if kind == "int":
        return builder.module_builder.as_(lower_use(builder, "tvv"), lower_use(builder, type_var))
    if kind == "bool":
        return builder.module_builder.as_(lower_use(builder, "tvv"), M(builder, "t_i1"))
    return _valued(
        builder,
        "__cv",
        *copy_bytes(builder, "__cvb", lit_ptr(builder), lit_len(builder)),
        taken(builder, builder.use("__cvb"), "btype"),
    )


def _loop(builder, label, cond, *stmts):
    """In a snippet: `stmts` while `cond` holds, in a block labeled `label`."""
    return builder.module_builder.labeled(
        label,
        builder.foreach(
            LIB(builder, "loop"),
            "_",
            builder.sequence(builder.if_only(builder.not_(cond), builder.module_builder.return_label(label)), *stmts),
        ),
    )


def _host_loop(builder, label, cond, *stmts):
    return builder.module_builder.labeled(
        label,
        builder.module_builder.loop(
            builder.sequence(builder.if_only(builder.not_(cond), builder.module_builder.return_label(label)), *stmts)
        ),
    )


def fn_eval(builder, top):
    """The host function `node_fn{xx, loc, fn, fa}` (failing; declared and defined here, before the bodies lowering it):
    the code value of a node function `fn` (the schema's `value`: a staged body, a `types.expr`, iby_llvm_fns; anything
    else is a compile error) applied to the code value `fa` of its argument record. The body is evaluated in a scope
    nested in the generator's where each field of the record is bound under its key through its type's bind aspect (as
    `eval.scope_with`: pushed on the generator's scope, so the body's branches fork and merge every live binding
    together and the tracker's generations stay one chain; a field that is the constant `()`, the `context` or
    `inputs` of a node without ports, binds as an empty composite); the result's code is the record's, the bindings',
    the body's and the bindings' drops (a lent value's borrow is released) in order, its value the body's (none for a
    statement body)."""
    ck = builder.module_builder.types_constkey()
    cve_t = builder.module_builder.types_code_value()
    function_definition(
        builder,
        top,
        "inarybay_llvm",
        "node_fn",
        builder.record(
            entry("xx", builder.types_expr_context()),
            entry("loc", builder.types_loc()),
            entry("fn", builder.module_builder.eval_value()),
            entry("fa", cve_t),
        ),
        cve_t,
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
            builder.let("entries", builder.map_new(ck, builder.module_builder.eval_binding())),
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


def _fn_lets(builder, fn_var, fn_expr, mode):
    """Host statements binding the node's function `fn_var` (`fn_expr`: the schema's value, a staged body: a constant
    `types.expr`, iby_llvm_fns) and `__fv`, its code value over the argument record of `mode` (`node_fn`,
    `fn_eval`)."""
    return [
        builder.let(fn_var, fn_expr),
        builder.let(
            "__fv",
            unwrap_code_value_method(
                builder,
                host_call_record(
                    builder,
                    "node_fn",
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("fn", builder.use(fn_var)),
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
                                builder.number(ARG_MODES[mode]),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    ]


def _fn_call(builder, fn_var, mode):
    """Snippet: the node's function called with the argument record of `mode`: a procedure (`call_*`: an llvm
    dependency, the host local `fn_var`) is called in the code; any other node function's code (`__fv`, `_fn_lets`)
    is spliced."""
    if mode in ("call_read", "call_write"):
        return builder.call(
            lower_use(builder, fn_var),
            constant_call(
                builder,
                "gen_args",
                lower_use(builder, "codec"),
                lower_key(builder, "scope"),
                lower_key(builder, "node"),
                builder.number(ARG_MODES[mode]),
            ),
        )
    return graft(builder, builder.use("__fv"))


def _results(builder, res):
    """Snippet: a writing function's result spread over the node's inputs."""
    return constant_call(
        builder,
        "gen_results",
        lower_use(builder, "codec"),
        lower_key(builder, "scope"),
        lower_key(builder, "node"),
        res,
    )


def node(builder, top):
    """`gen_node((codec, scope, node, pass))`: the node's code in the pass; the read and write passes each dispatch
    in a constant function of their own (`gen_node_read`, `gen_node_write`: one function holding every arm is too
    large a JVM method)."""
    lit_fn(builder, top)
    nothing = return_code(builder, snippet(builder, builder.sequence()))

    def dispatch(arms):
        return builder.match_of(
            builder.field(builder.use("node"), "kind"), "__k", nothing, *[entry(tag, b) for tag, b in arms]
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
    k = builder.use("__k")
    S_ = lambda *stmts: return_code(builder, snippet(builder, builder.sequence(*stmts)))  # noqa: E731
    return [
        (
            "fixed_range",
            builder.sequence(
                builder.let("len", builder.field(k, "len")),
                S_(
                    _eof_check(builder, usize(builder, lower_use(builder, "len"))),
                    builder.module_builder.set(field(builder, state(builder), "spk"), builder.use("__pos")),
                    _bump(builder, usize(builder, lower_use(builder, "len"))),
                ),
            ),
        ),
        (
            "align",
            builder.sequence(
                builder.let("al", builder.field(k, "alignment")),
                builder.let("sh", builder.field(k, "shift")),
                S_(
                    builder.let(
                        "__pad",
                        _pad(
                            builder, builder.module_builder.operator_sub(builder.use("__pos"), builder.use("__start"))
                        ),
                    ),
                    _eof_check(builder, builder.use("__pad")),
                    _bump(builder, builder.use("__pad")),
                ),
            ),
        ),
        (
            "dynamic_bytes",
            builder.sequence(
                _port(builder, "p_len", "len"),
                _port(builder, "p_out", "output"),
                *_count_lets(builder, "__cn", _V(builder, "p_len", False), "p_len"),
                S_(
                    _count(builder, "__n", "__cn"),
                    _eof_check(builder, builder.use("__n")),
                    *copy_bytes(builder, "__b", _here(builder), builder.use("__n")),
                    _bump(builder, builder.use("__n")),
                    _A(builder, "p_out", builder.use("__b"), False),
                ),
            ),
        ),
        (
            "delimited_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *lit_lets(builder, builder.int_of(-1)),
                S_(
                    builder.let(
                        "__i",
                        builder.match_of(
                            RT(
                                builder,
                                "iby_find",
                                _here(builder),
                                builder.module_builder.operator_sub(builder.use("__end"), builder.use("__pos")),
                                lit_ptr(builder),
                                lit_len(builder),
                            ),
                            "__fi",
                            None,
                            entry("some", builder.use("__fi")),
                            entry("none", throw(builder, "unterminated", (), builder.use("__pos"))),
                        ),
                    ),
                    *copy_bytes(builder, "__b", _here(builder), builder.use("__i")),
                    _bump(builder, builder.module_builder.operator_add(builder.use("__i"), lit_len(builder))),
                    _A(builder, "p_out", builder.use("__b"), False),
                ),
            ),
        ),
        (
            "remaining_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                S_(
                    *copy_bytes(
                        builder,
                        "__b",
                        _here(builder),
                        builder.module_builder.operator_sub(builder.use("__end"), builder.use("__pos")),
                    ),
                    builder.module_builder.set(builder.use("__pos"), builder.use("__end")),
                    _A(builder, "p_out", builder.use("__b"), False),
                ),
            ),
        ),
        ("varint", _varint_read(builder, k)),
        ("array", _array_read(builder, k)),
        ("enum_", _enum_read(builder)),
        (
            "enum_tag",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("tgk", tag_key(builder, builder.field(builder.use("node"), "uid"))),
                S_(
                    builder.let("__tg", builder.module_builder.scope_use_key(lower_use(builder, "tgk"))),
                    _A(builder, "p_out", builder.use("__tg"), False),
                ),
            ),
        ),
        (
            "option",
            builder.sequence(
                _port(builder, "p_present", "present"),
                _port(builder, "p_out", "output"),
                *_elem_lets(builder, _first_elem(builder)),
                _info(builder, "option_of", tm_ref(builder, "option", builder.use("elem_ref")), "oi"),
                builder.let("osome", builder.call_method_no_argument(builder.use("oi"), "some")),
                builder.let("onone", builder.call_method_no_argument(builder.use("oi"), "none")),
                *[
                    stmt
                    for wrap, guard in [
                        (
                            lambda x: _boxed(builder, builder.use("elem_rnet"), x),
                            lambda st: builder.if_only(_box_has(builder, builder.use("elem_rnet")), st),
                        ),
                        (lambda x: x, lambda st: st),
                    ]
                    for stmt in [
                        guard(
                            S_(
                                builder.let(
                                    "__ov",
                                    builder.if_else(
                                        _V(builder, "p_present", False),
                                        _valued(
                                            builder,
                                            "__os",
                                            builder.let("__x", _run(builder, "elem", False)),
                                            builder.call(lower_use(builder, "osome"), wrap(builder.use("__x"))),
                                        ),
                                        builder.call(lower_use(builder, "onone"), builder.tuple()),
                                    ),
                                ),
                                _A(builder, "p_out", builder.use("__ov"), False),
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
                *_elem_lets(builder, _first_elem(builder)),
                S_(
                    builder.let("__c0", builder.use("__pos")),
                    builder.let("__x", _run(builder, "elem", False)),
                    *copy_bytes(
                        builder,
                        "__cb",
                        builder.module_builder.operator_add(builder.use("__data"), builder.use("__c0")),
                        builder.module_builder.operator_sub(builder.use("__pos"), builder.use("__c0")),
                    ),
                    _A(builder, "p_bytes", builder.use("__cb"), False),
                    _A(builder, "p_out", builder.use("__x"), False),
                ),
            ),
        ),
        ("at", _at_read(builder, k)),
        ("scan_back", _scan_read(builder, k)),
        (
            "call",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let(
                    "fn_read", builder.call_method(builder.use("codec"), "pread", builder.field(k, "procedure"))
                ),
                S_(
                    builder.let("__res", _fn_call(builder, "fn_read", "call_read")),
                    builder.module_builder.set(builder.use("__pos"), builder.field(builder.use("__res"), "pos")),
                    builder.let("__v", builder.field(builder.use("__res"), "value")),
                    _A(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        ),
        (
            "serial_custom",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *_fn_lets(builder, "fn_read", builder.field(k, "read"), "serial_read"),
                S_(
                    builder.let("__res", _fn_call(builder, "fn_read", "serial_read")),
                    builder.let("__n", _checked_count(builder, builder.field(builder.use("__res"), "len"), False)),
                    _eof_check(builder, builder.use("__n")),
                    _bump(builder, builder.use("__n")),
                    builder.let("__v", builder.field(builder.use("__res"), "value")),
                    _A(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        ),
        (
            "custom",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *_fn_lets(builder, "fn_read", builder.field(k, "read"), "custom_read"),
                S_(
                    builder.let("__v", _fn_call(builder, "fn_read", "custom_read")),
                    _A(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        ),
        (
            "derive",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *_fn_lets(builder, "fn_code", builder.field(k, "code"), "derive"),
                S_(
                    builder.let("__v", _fn_call(builder, "fn_code", "derive")),
                    _A(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        ),
        (
            "check",
            builder.sequence(
                *_fn_lets(builder, "fn_code", builder.field(k, "code"), "check"),
                S_(_fn_call(builder, "fn_code", "check")),
            ),
        ),
        (
            "computed",
            builder.sequence(
                *_fn_lets(builder, "fn_check", builder.field(k, "check"), "computed_check"),
                S_(_fn_call(builder, "fn_check", "computed_check")),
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
                S_(
                    builder.if_only(
                        builder.not_(
                            constant_call(
                                builder,
                                "gen_eq",
                                lower_use(builder, "codec"),
                                lower_use(builder, "netk"),
                                _V(builder, "p_a", False),
                                _V(builder, "p_b", False),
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
                    builder.field(k, "value"),
                    lambda kind: builder.sequence(
                        *_lits(builder, kind, builder.int_of(-1)),
                        S_(
                            builder.if_only(
                                builder.not_(_const_cond(builder, kind, _V(builder, "p_in", False))),
                                throw(builder, "magic", (), builder.use("__pos")),
                            )
                        ),
                    ),
                ),
            ),
        ),
        ("object", _object_read(builder, k)),
        ("int", _int(builder, k, False)),
        (
            "bool_",
            builder.sequence(
                _port(builder, "p_in", "int"),
                _port(builder, "p_out", "output"),
                S_(
                    builder.let(
                        "__v",
                        builder.not_(
                            builder.equal(
                                wrap(builder, _V(builder, "p_in", False), M(builder, "t_u64")), builder.number(0)
                            )
                        ),
                    ),
                    _A(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        ),
        ("float_", _float(builder, k, False)),
        (
            "string_utf8",
            builder.sequence(
                _port(builder, "p_in", "bytes"),
                _port(builder, "p_out", "output"),
                S_(
                    builder.let("__bi", _V(builder, "p_in", False)),
                    builder.if_only(
                        builder.not_(
                            RT(
                                builder,
                                "iby_utf8_ok",
                                builder.module_builder.field(builder.use("__bi"), M(builder, "vec_data_key")),
                                builder.field(builder.use("__bi"), "len"),
                            )
                        ),
                        throw(builder, "utf8", (), builder.use("__pos")),
                    ),
                    *copy_bytes(
                        builder,
                        "__s",
                        builder.module_builder.field(builder.use("__bi"), M(builder, "vec_data_key")),
                        builder.field(builder.use("__bi"), "len"),
                    ),
                    _A(builder, "p_out", builder.use("__s"), False),
                ),
            ),
        ),
    ]


def _pad(builder, rel):
    """Snippet: the padding (a usize) to the alignment (`al`, `sh` host lets) after `rel` (a usize) bytes from the
    scope's start."""
    al = usize(builder, lower_use(builder, "al"))
    return builder.module_builder.operator_mod(
        builder.module_builder.operator_sub(
            al,
            builder.module_builder.operator_mod(
                builder.module_builder.operator_add(rel, usize(builder, lower_use(builder, "sh"))), al
            ),
        ),
        al,
    )


def _varint_read(builder, k):
    u = builder.use("__u")
    return builder.sequence(
        _port(builder, "p_out", "output"),
        *_type_lets(builder, "p_out", "ot"),
        builder.let("zig", builder.field(k, "zigzag")),
        return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    builder.let(
                        "__vk",
                        RT(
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
                        builder.not_(RT(builder, "iby_varint_fits", _here(builder), builder.use("__vk"))),
                        throw(builder, "varint", (), builder.use("__pos")),
                    ),
                    builder.let("__u", RT(builder, "iby_varint_get", _here(builder), builder.use("__vk"))),
                    _bump(builder, builder.use("__vk")),
                    builder.let(
                        "__v",
                        builder.if_else(
                            builder.module_builder.as_(lower_use(builder, "zig"), M(builder, "t_i1")),
                            wrap(
                                builder,
                                builder.module_builder.operator_xor(
                                    wrap(
                                        builder,
                                        builder.module_builder.operator_ushr(u, builder.number(1)),
                                        M(builder, "t_i64"),
                                    ),
                                    builder.module_builder.operator_neg(
                                        wrap(
                                            builder,
                                            builder.module_builder.operator_and(u, builder.number(1)),
                                            M(builder, "t_i64"),
                                        )
                                    ),
                                ),
                                lower_use(builder, "ot"),
                            ),
                            wrap(builder, u, lower_use(builder, "ot")),
                        ),
                    ),
                    _A(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        ),
    )


def _array_read(builder, k):
    """An array: elements read into a vec: `len` of them (dynamic), `count` (fixed), to the region's end
    (remaining), or until an element's `stop` is true (that element included)."""

    def wrap_elem(x):
        return _boxed(builder, builder.use("elem_rnet"), x)

    def code(cond, pre, wrap):
        return return_code(
            builder,
            snippet(
                builder,
                builder.sequence(
                    *pre(),
                    builder.let("__ar", builder.call(lower_use(builder, "lnew"), builder.tuple())),
                    builder.let("__ai", usize(builder, builder.number(0))),
                    _loop(
                        builder,
                        "__al",
                        cond(),
                        builder.let("__ae", _run(builder, "elem", False)),
                        builder.call(builder.field(builder.use("__ar"), "push"), wrap(builder.use("__ae"))),
                        builder.module_builder.set(
                            builder.use("__ai"),
                            builder.module_builder.operator_add(builder.use("__ai"), builder.number(1)),
                        ),
                    ),
                    _A(builder, "p_out", builder.use("__ar"), False),
                ),
            ),
        )

    def coded(cond, pre=lambda: []):
        """Host: the elements boxed when the element scope's root net is held as a box (each snippet made once)."""
        return builder.sequence(
            builder.if_only(_box_has(builder, builder.use("elem_rnet")), code(cond, pre, wrap_elem)),
            code(cond, pre, lambda x: x),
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
                    _A(builder, "p_out", builder.use("__ar"), False),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "p_out", "output"),
        *_elem_lets(builder, _first_elem(builder)),
        _info(builder, "list_of", tm_ref(builder, "list", builder.use("elem_ref")), "li"),
        builder.let("lnew", builder.call_method_no_argument(builder.use("li"), "new")),
        builder.let("mode", builder.field(k, "mode")),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(0)),
            builder.sequence(
                _port(builder, "p_len", "len"),
                *_count_lets(builder, "__cn", _V(builder, "p_len", False), "p_len"),
                coded(
                    lambda: builder.module_builder.operator_lt(builder.use("__ai"), builder.use("__an")),
                    lambda: [_count(builder, "__an", "__cn")],
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(1)),
            builder.sequence(
                builder.let("count", builder.field(k, "count")),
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
        until(lambda x: x),
    )


def _enum_read(builder):
    """An enum: the variants' tags tested in order, the first matching variant's scope read as the payload (a
    variant carrying nothing has none); for any other tag the default's (its tag node reading the tag from a
    binding the enum makes), or a `tag` error."""
    tag = _V(builder, "p_tag", False)

    # Each link of the chain yields the union value (assigned once after it): the links are staged apart and grafted
    # into each other's branches, which leaves the branches' bindings alone only if nothing is stored in them.
    def wrap_vs(x):
        return _boxed(builder, builder.use("vs_rnet"), x)

    def arm(with_elem, wrap=lambda x: x):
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
                    builder.module_builder.field(builder.use("__tb"), M(builder, "vec_data_key")),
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
                *_elem_lets(builder, builder.field(builder.use("d"), "element"), "vs"),
                builder.let("vh", builder.field(builder.use("d"), "variant")),
                builder.let("tgk", tag_key(builder, builder.field(builder.field(builder.use("d"), "dummy"), "uid"))),
                builder.if_else(
                    is_byte_vec(builder, inarybay_call(builder, "net_of", builder.use("p_tag"))),
                    by_box(
                        builder.push(builder.use("rest"), snippet(builder, default_arm(True, wrap_vs))),
                        builder.push(builder.use("rest"), snippet(builder, default_arm(True, lambda x: x))),
                    ),
                    by_box(
                        builder.push(builder.use("rest"), snippet(builder, default_arm(False, wrap_vs))),
                        builder.push(builder.use("rest"), snippet(builder, default_arm(False, lambda x: x))),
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
                    *_lits(builder, kind, builder.use("vi")),
                    builder.push(builder.use("condl"), snippet(builder, _const_cond(builder, kind, tag))),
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
                    *_elem_lets(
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
                                        arm(True, wrap_vs),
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
                    _A(builder, "p_out", builder.use("__u"), False),
                ),
            ),
        ),
    )


def _region(builder, n_expr, seeks):
    """Snippet lets entering an isolated region of `n_expr` bytes at `__pos` (its stream root's region; `seeks`:
    it seeks from its end, so it tracks how far before its end a positioned region reached)."""
    return [
        builder.let("__end", builder.module_builder.operator_add(builder.use("__pos"), n_expr)),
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
                    _A(builder, "p_out", builder.use("__sz"), False),
                ),
            ),
        )

    return builder.sequence(
        _port(builder, "p_len", "len"),
        _port(builder, "p_out", "output"),
        *_elem_lets(builder, _first_elem(builder)),
        *_count_lets(builder, "__cn", _V(builder, "p_len", False), "p_len"),
        builder.if_else(inarybay_call(builder, "seeks_from_end", builder.use("elem")), code(True), code(False)),
    )


def _at_read(builder, k):
    """A positioned region: the element read at `pos` from the stream root's region's start (an `eof` error past its
    end) or before its end (a `before_start` error past its start), the position restored after."""

    def code(end, iso):
        stmts = [_count(builder, "__p0", "__cn")]
        if end:
            if iso:
                stmts.append(
                    builder.if_only(
                        builder.module_builder.operator_gt(builder.use("__p0"), builder.use("__tail")),
                        builder.module_builder.set(builder.use("__tail"), builder.use("__p0")),
                    )
                )
            stmts += [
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
            stmts += [
                builder.let("__p", builder.use("__p0")),
                builder.if_only(
                    builder.module_builder.operator_gt(
                        builder.use("__p"),
                        builder.module_builder.operator_sub(builder.use("__end"), builder.use("__rbase")),
                    ),
                    throw(builder, "eof", [("needed", builder.use("__p"))], builder.use("__pos")),
                ),
            ]
        stmts += [
            builder.let("__saved", builder.use("__pos")),
            builder.module_builder.set(
                builder.use("__pos"), builder.module_builder.operator_add(builder.use("__rbase"), builder.use("__p"))
            ),
            builder.let("__x", _run(builder, "elem", False)),
            builder.module_builder.set(builder.use("__pos"), builder.use("__saved")),
            _A(builder, "p_out", builder.use("__x"), False),
        ]
        return return_code(builder, snippet(builder, builder.sequence(*stmts)))

    return builder.sequence(
        _port(builder, "p_pos", "pos"),
        _port(builder, "p_out", "output"),
        *_elem_lets(builder, _first_elem(builder)),
        *_count_lets(builder, "__cn", _V(builder, "p_pos", False), "p_pos"),
        builder.let(
            "iso", inarybay_call(builder, "is_isolated", inarybay_call(builder, "stream_root", builder.use("scope")))
        ),
        builder.if_else(
            builder.field(k, "end"),
            builder.if_else(builder.use("iso"), code(True, True), code(True, False)),
            code(False, False),
        ),
    )


def _scan_read(builder, k):
    """A scanned region: the signature searched backwards in the last `max_distance` bytes of the stream root's
    region, the element read from after each match (an isolated region to the end; a candidate that fails to parse
    or leaves bytes after it is passed over) until one reads, else a `not_found` error."""
    siglen = lit_len(builder)

    def code(iso, seeks):
        stmts = [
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
                        RT(
                            builder,
                            "iby_find_back",
                            builder.module_builder.operator_add(builder.use("__data"), builder.use("__wst")),
                            builder.use("__wn"),
                            lit_ptr(builder),
                            siglen,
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
                        builder.module_builder.operator_add(builder.use("__wst"), builder.use("__i")), siglen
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
                    ("__e", M(builder, "err_t"), builder.sequence()),
                    None,
                ),
            ),
            builder.if_only(builder.not_(builder.use("__hit")), throw(builder, "not_found", (), builder.use("__pos"))),
        ]
        if iso:
            tail = builder.module_builder.operator_sub(builder.use("__wn"), builder.use("__found"))
            stmts.append(
                builder.if_only(
                    builder.module_builder.operator_gt(tail, builder.use("__tail")),
                    builder.module_builder.set(builder.use("__tail"), tail),
                )
            )
        stmts += [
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
            _A(builder, "p_out", builder.use("__y"), False),
        ]
        return return_code(builder, snippet(builder, builder.sequence(*stmts)))

    return builder.sequence(
        _port(builder, "p_out", "output"),
        *_elem_lets(builder, _first_elem(builder)),
        _info(builder, "option_of", tm_ref(builder, "option", builder.use("elem_ref")), "oi"),
        builder.let("osome", builder.call_method_no_argument(builder.use("oi"), "some")),
        builder.let("onone", builder.call_method_no_argument(builder.use("oi"), "none")),
        *lit_lets(builder, builder.int_of(-1)),
        builder.let(
            "maxd", builder.call_method(builder.field(k, "max_distance"), "wrap", builder.module_builder.types_int())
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


def _object_read(builder, k):
    """An object: its fields' values taken into the struct (one without fields is its type's zero: values.zero)."""
    fnet = inarybay_call(builder, "net_of", builder.use("fp"))
    return object_read(
        builder,
        builder.use("gr"),
        builder.field(k, "type"),
        lambda: builder.if_else(
            _box_has(builder, fnet),
            snippet(builder, _boxed(builder, fnet, _TK(builder, "fp"))),
            snippet(builder, _TK(builder, "fp")),
        ),
        lambda v: _A(builder, "p_out", v, False),
        lambda: snippet(
            builder,
            builder.call(
                up(builder, builder.field(builder.use("values"), "zero")),
                builder.lower(builder.call_method(builder.use("gr"), "type", builder.field(k, "type"))),
            ),
        ),
    )


def _int(builder, k, write):
    """An int: reading, its value from its input (whole bytes assembled by endianness, or a bit field), sign-extended
    when signed, at the output's width; writing, its input from its value (whole bytes: the value must fit them; a
    bit field: the assignment checks its width)."""
    signed = builder.module_builder.as_(lower_use(builder, "signed"), M(builder, "t_i1"))

    def width(bytes_):
        return (
            i32(builder, builder.module_builder.operator_mul(lower_use(builder, "n"), builder.number(8)))
            if bytes_
            else i32(builder, lower_use(builder, "n"))
        )

    def read_code(bytes_):
        if bytes_:
            raw = [
                builder.let("__iv", _V(builder, "p_in", False)),
                builder.let(
                    "__u",
                    RT(
                        builder,
                        "iby_get_uint",
                        builder.module_builder.field(builder.use("__iv"), M(builder, "vec_data_key")),
                        usize(builder, lower_use(builder, "n")),
                        builder.module_builder.as_(lower_use(builder, "big"), M(builder, "t_i1")),
                    ),
                ),
            ]
        else:
            raw = [builder.let("__u", wrap(builder, _V(builder, "p_in", False), M(builder, "t_u64")))]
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
                                RT(builder, "iby_sign_extend", builder.use("__u"), width(bytes_)),
                                lower_use(builder, "ot"),
                            ),
                            wrap(builder, builder.use("__u"), lower_use(builder, "ot")),
                        ),
                    ),
                    _A(builder, "p_out", builder.use("__v"), False),
                ),
            ),
        )

    def write_code(bytes_):
        v64 = wrap(builder, builder.use("__v"), M(builder, "t_i64"))
        stmts = [
            builder.let("__v", _V(builder, "p_out", True)),
            builder.if_only(
                builder.not_(RT(builder, "iby_fits", v64, width(bytes_), signed)),
                throw(builder, "range", [("value", v64), ("bits", width(bytes_))]),
            ),
        ]
        if bytes_:
            stmts += [
                builder.let("__b", bytes_new(builder)),
                builder.call(builder.field(builder.use("__b"), "zeroed"), usize(builder, lower_use(builder, "n"))),
                RT(
                    builder,
                    "iby_put_uint",
                    builder.module_builder.field(builder.use("__b"), M(builder, "vec_data_key")),
                    usize(builder, lower_use(builder, "n")),
                    builder.module_builder.as_(lower_use(builder, "big"), M(builder, "t_i1")),
                    wrap(builder, builder.use("__v"), M(builder, "t_u64")),
                ),
                _A(builder, "p_in", builder.use("__b"), True),
            ]
        else:
            stmts += [
                builder.let(
                    "__iv",
                    wrap(builder, wrap(builder, builder.use("__v"), M(builder, "t_u64")), lower_use(builder, "it")),
                ),
                _A(builder, "p_in", builder.use("__iv"), True),
            ]
        return return_code(builder, snippet(builder, builder.sequence(*stmts)))

    code = write_code if write else read_code
    return builder.sequence(
        _port(builder, "p_in", "input"),
        _port(builder, "p_out", "output"),
        *_type_lets(builder, "p_out", "ot"),
        *_type_lets(builder, "p_in", "it"),
        builder.let("big", builder.field(k, "big")),
        builder.let("signed", builder.field(k, "signed")),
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


def _float(builder, k, write):
    """A float: the IEEE 754 bits of its 4 or 8 bytes by endianness."""

    def code(size):
        get, put = ("iby_get_f64", "iby_put_f64") if size == 8 else ("iby_get_f32", "iby_put_f32")
        big = builder.module_builder.as_(lower_use(builder, "big"), M(builder, "t_i1"))
        if not write:
            stmts = [
                builder.let("__iv", _V(builder, "p_in", False)),
                builder.let(
                    "__v",
                    RT(
                        builder, get, builder.module_builder.field(builder.use("__iv"), M(builder, "vec_data_key")), big
                    ),
                ),
                _A(builder, "p_out", builder.use("__v"), False),
            ]
        else:
            stmts = [
                builder.let("__fv", _V(builder, "p_out", True)),
                builder.let("__b", bytes_new(builder)),
                builder.call(builder.field(builder.use("__b"), "zeroed"), usize(builder, builder.number(size))),
                RT(
                    builder,
                    put,
                    builder.module_builder.field(builder.use("__b"), M(builder, "vec_data_key")),
                    big,
                    builder.use("__fv"),
                ),
                _A(builder, "p_in", builder.use("__b"), True),
            ]
        return return_code(builder, snippet(builder, builder.sequence(*stmts)))

    return builder.sequence(
        _port(builder, "p_in", "bytes"),
        _port(builder, "p_out", "output"),
        builder.let("big", builder.field(k, "big")),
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
    k = builder.use("__k")
    S_ = lambda *stmts: return_code(builder, snippet(builder, builder.sequence(*stmts)))  # noqa: E731
    new_w = builder.let("__w2", bytes_new(builder))
    return [
        (
            "dynamic_bytes",
            builder.sequence(
                _port(builder, "p_len", "len"),
                _port(builder, "p_out", "output"),
                *_len_lets(builder, "p_len"),
                with_length(builder, [], _checked_len(builder, builder.field(_V(builder, "p_out", True), "len"))),
            ),
        ),
        (
            "varint",
            builder.sequence(
                _port(builder, "p_out", "output"),
                builder.let("zig", builder.field(k, "zigzag")),
                S_(
                    builder.let("__x", wrap(builder, _V(builder, "p_out", True), M(builder, "t_i64"))),
                    builder.let(
                        "__u",
                        builder.if_else(
                            builder.module_builder.as_(lower_use(builder, "zig"), M(builder, "t_i1")),
                            wrap(
                                builder,
                                builder.module_builder.operator_xor(
                                    builder.module_builder.operator_shl(builder.use("__x"), builder.number(1)),
                                    builder.module_builder.operator_shr(builder.use("__x"), builder.number(63)),
                                ),
                                M(builder, "t_u64"),
                            ),
                            wrap(builder, builder.use("__x"), M(builder, "t_u64")),
                        ),
                    ),
                    builder.let("__vb", bytes_new(builder)),
                    builder.call(
                        builder.field(builder.use("__vb"), "zeroed"), RT(builder, "iby_varint_len", builder.use("__u"))
                    ),
                    RT(
                        builder,
                        "iby_varint_put",
                        builder.module_builder.field(builder.use("__vb"), M(builder, "vec_data_key")),
                        builder.use("__u"),
                    ),
                    _seg_set(builder, builder.use("__vb")),
                ),
            ),
        ),
        ("array", _array_write(builder, k)),
        ("enum_", _enum_write(builder)),
        (
            "option",
            builder.sequence(
                _port(builder, "p_present", "present"),
                _port(builder, "p_out", "output"),
                *_elem_lets(builder, _first_elem(builder)),
                # matched in place (the option is left as it is), the payload bound by the root's name (through its
                # box when the element scope's root net is held as one)
                builder.if_only(
                    _box_has(builder, builder.use("elem_rnet")),
                    S_(
                        builder.module_builder.match_of(
                            _V(builder, "p_out", True),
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
                                        _seg_set(builder, builder.use("__ob")),
                                        builder.let("__pr", _true(builder)),
                                        _A(builder, "p_present", builder.use("__pr"), True),
                                    ),
                                ),
                                (
                                    builder.module_builder.string("none"),
                                    builder.sequence(
                                        builder.let("__pr", _false(builder)),
                                        _A(builder, "p_present", builder.use("__pr"), True),
                                    ),
                                ),
                            ],
                            None,
                        )
                    ),
                ),
                S_(
                    builder.module_builder.match_of(
                        _V(builder, "p_out", True),
                        lower_use(builder, "elem_rk"),
                        [
                            (
                                builder.module_builder.string("some"),
                                builder.sequence(
                                    builder.let("__ob", _run(builder, "elem", True)),
                                    _seg_set(builder, builder.use("__ob")),
                                    builder.let("__pr", _true(builder)),
                                    _A(builder, "p_present", builder.use("__pr"), True),
                                ),
                            ),
                            (
                                builder.module_builder.string("none"),
                                builder.sequence(
                                    builder.let("__pr", _false(builder)),
                                    _A(builder, "p_present", builder.use("__pr"), True),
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
                *_elem_lets(builder, _first_elem(builder)),
                _root_port(builder, "elem", "p_out"),
                *_len_lets(builder, "p_len"),
                with_length(
                    builder,
                    [
                        builder.let("__sb", _run(builder, "elem", True)),
                        builder.let("__sn", builder.field(builder.use("__sb"), "len")),
                        _seg_set(builder, builder.use("__sb")),
                    ],
                    _checked_len(builder, builder.use("__sn")),
                ),
            ),
        ),
        (
            "captured",
            builder.sequence(
                _port(builder, "p_bytes", "bytes"),
                _port(builder, "p_out", "output"),
                *_elem_lets(builder, _first_elem(builder)),
                _root_port(builder, "elem", "p_out"),
                S_(
                    builder.let("__cb", _run(builder, "elem", True)),
                    *copy_bytes(
                        builder,
                        "__cc",
                        builder.module_builder.field(builder.use("__cb"), M(builder, "vec_data_key")),
                        builder.field(builder.use("__cb"), "len"),
                    ),
                    _seg_set(builder, builder.use("__cb")),
                    _A(builder, "p_bytes", builder.use("__cc"), True),
                ),
            ),
        ),
        (
            "at",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *_elem_lets(builder, _first_elem(builder)),
                _root_port(builder, "elem", "p_out"),
                S_(
                    builder.let("__ab", _run(builder, "elem", True)),
                    _seg_set(builder, builder.use("__ab")),
                ),
            ),
        ),
        (
            "scan_back",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *_elem_lets(builder, _first_elem(builder)),
                *lit_lets(builder, builder.int_of(-1)),
                _root_port(builder, "elem", "p_out"),
                S_(
                    builder.let("__eb", _run(builder, "elem", True)),
                    *_append(builder, field(builder, state(builder), "ssk"), lit_ptr(builder), lit_len(builder)),
                    _seg_set(builder, builder.use("__eb")),
                ),
            ),
        ),
        (
            "call",
            builder.sequence(
                builder.let(
                    "fn_write", builder.call_method(builder.use("codec"), "pwrite", builder.field(k, "procedure"))
                ),
                S_(
                    builder.let("__w2", _fn_call(builder, "fn_write", "call_write")),
                    _seg_set(builder, builder.use("__w2")),
                ),
            ),
        ),
        (
            "serial_custom",
            builder.sequence(
                *_fn_lets(builder, "fn_write", builder.field(k, "write"), "serial_write"),
                builder.if_else(
                    builder.equal(
                        builder.field(inarybay_call(builder, "inputs_of", builder.use("node")), "len"),
                        builder.int_of(0),
                    ),
                    S_(new_w, _fn_call(builder, "fn_write", "serial_write"), _seg_set(builder, builder.use("__w2"))),
                    S_(
                        new_w,
                        builder.let("__res", _fn_call(builder, "fn_write", "serial_write")),
                        _results(builder, builder.use("__res")),
                        _seg_set(builder, builder.use("__w2")),
                    ),
                ),
            ),
        ),
        (
            "custom",
            builder.sequence(
                *_fn_lets(builder, "fn_write", builder.field(k, "write"), "custom_write"),
                builder.if_else(
                    builder.equal(
                        builder.field(inarybay_call(builder, "inputs_of", builder.use("node")), "len"),
                        builder.int_of(0),
                    ),
                    S_(_fn_call(builder, "fn_write", "custom_write")),
                    S_(
                        builder.let("__res", _fn_call(builder, "fn_write", "custom_write")),
                        _results(builder, builder.use("__res")),
                    ),
                ),
            ),
        ),
        (
            "derive",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *_fn_lets(builder, "fn_code", builder.field(k, "code"), "derive_write"),
                S_(
                    builder.let("__v", _fn_call(builder, "fn_code", "derive_write")),
                    _A(builder, "p_out", builder.use("__v"), True),
                ),
            ),
        ),
        (
            "computed",
            builder.sequence(
                *_fn_lets(builder, "fn_compute", builder.field(k, "compute"), "computed_compute"),
                builder.if_else(
                    builder.equal(
                        builder.field(inarybay_call(builder, "inputs_of", builder.use("node")), "len"),
                        builder.int_of(0),
                    ),
                    S_(_fn_call(builder, "fn_compute", "computed_compute")),
                    S_(
                        builder.let("__res", _fn_call(builder, "fn_compute", "computed_compute")),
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
                    builder.field(k, "value"),
                    lambda kind: builder.sequence(
                        *_lits(builder, kind, builder.int_of(-1)),
                        S_(
                            builder.let("__cv", _const_value(builder, kind, "cty")),
                            _A(builder, "p_in", builder.use("__cv"), True),
                        ),
                    ),
                ),
            ),
        ),
        ("object", _object_write(builder)),
        ("int", _int(builder, k, True)),
        (
            "bool_",
            builder.sequence(
                _port(builder, "p_in", "int"),
                _port(builder, "p_out", "output"),
                *_type_lets(builder, "p_in", "it"),
                S_(
                    builder.let(
                        "__iv",
                        builder.if_else(
                            _V(builder, "p_out", True),
                            builder.module_builder.as_(builder.number(1), lower_use(builder, "it")),
                            builder.module_builder.as_(builder.number(0), lower_use(builder, "it")),
                        ),
                    ),
                    _A(builder, "p_in", builder.use("__iv"), True),
                ),
            ),
        ),
        ("float_", _float(builder, k, True)),
        (
            "string_utf8",
            builder.sequence(
                _port(builder, "p_in", "bytes"),
                _port(builder, "p_out", "output"),
                S_(
                    *copy_bytes(
                        builder,
                        "__sb",
                        builder.module_builder.field(_V(builder, "p_out", True), M(builder, "vec_data_key")),
                        builder.field(_V(builder, "p_out", True), "len"),
                    ),
                    _A(builder, "p_in", builder.use("__sb"), True),
                ),
            ),
        ),
    ]


def _array_write(builder, k):
    """An array: each element's scope written in order into the array's segment (the element's root is the element
    of the array's value in place: `relem`, the index bound by a name unique to the node); the element count is the
    length (dynamic), must be the count (fixed)."""
    ai = builder.module_builder.scope_use_key(lower_use(builder, "aik"))

    def loop():
        """Snippet statements (made once per snippet) writing the elements into `__ab`, `__an` the element count."""
        return [
            builder.let("__ab", bytes_new(builder)),
            builder.let("__an", builder.field(_V(builder, "p_out", True), "len")),
            builder.module_builder.bind_key(lower_use(builder, "aik"), usize(builder, builder.number(0))),
            _loop(
                builder,
                "__al",
                builder.module_builder.operator_lt(ai, builder.use("__an")),
                builder.let("__eb", _run(builder, "elem", True)),
                builder.call(
                    builder.field(builder.use("__ab"), "extend"),
                    builder.call(builder.field(builder.use("__eb"), "slice"), builder.tuple()),
                ),
                builder.module_builder.set(ai, builder.module_builder.operator_add(ai, builder.number(1))),
            ),
        ]

    canon = builder.call(
        builder.eval_builtin("constkey_canonical"), key(builder, builder.field(builder.use("node"), "uid"))
    )
    return builder.sequence(
        _port(builder, "p_out", "output"),
        *_elem_lets(builder, _first_elem(builder)),
        builder.let("aik", key(builder, builder.concatenate(builder.string("__iby_ai"), canon))),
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
        builder.let("mode", builder.field(k, "mode")),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(0)),
            builder.sequence(
                _port(builder, "p_len", "len"),
                *_len_lets(builder, "p_len"),
                with_length(
                    builder,
                    [*loop(), _seg_set(builder, builder.use("__ab"))],
                    _checked_len(builder, builder.use("__an")),
                ),
            ),
        ),
        builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(1)),
            builder.sequence(
                builder.let("count", builder.field(k, "count")),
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
                            _seg_set(builder, builder.use("__ab")),
                        ),
                    ),
                ),
            ),
        ),
        return_code(builder, snippet(builder, builder.sequence(*loop(), _seg_set(builder, builder.use("__ab"))))),
    )


def _enum_write(builder):
    """An enum: the value matched by variant (in place: a union hands its payload out leaving itself as it is; one
    match built as an expression, `expr_match`, so every arm's stores join the match's branches): a variant's payload
    is its scope's root (bound by the root's name), the scope written into the enum's segment, and the variant's tag
    the tag port's value (the default's tag what its tag node's port holds once its scope's values are made)."""
    expr_t = builder.module_builder.types_expr()

    def case(*stmts):
        """A case: `stmts`."""
        return builder.push(
            builder.use("cases"),
            builder.call(
                builder.eval_builtin("expr_match_branch"),
                builder.record(
                    entry("condition", builder.stage(builder.lower(builder.use("vname")))),
                    entry("body", builder.stage(builder.sequence(*stmts))),
                ),
            ),
        )

    def root(wrap):
        return builder.module_builder.bind_key(lower_use(builder, "vs_rk"), wrap(builder.use("__pl")))

    def by_box(mk):
        """Host: the case with the payload read through its box when the variant's scope root net is held as one,
        else as it is (`mk(root)` the case over the root binding statement)."""
        return builder.if_else(
            _box_has(builder, builder.use("vs_rnet")),
            mk(root(lambda x: _unboxed(builder, builder.use("vs_rnet"), x))),
            mk(root(lambda x: x)),
        )

    def lit_tag(kind):
        return [builder.let("__tv", _const_value(builder, kind, "tt")), _A(builder, "p_tag", builder.use("__tv"), True)]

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
                *_elem_lets(builder, builder.field(builder.use("d"), "element"), "vs"),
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
                    lambda rt: case(
                        rt,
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
                        _seg_set(builder, builder.use("__vb")),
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
                        *_lits(builder, kind, builder.use("vix")),
                        builder.if_else(
                            builder.equal(
                                builder.field(builder.field(builder.use("vr"), "element"), "len"), builder.int_of(0)
                            ),
                            case(
                                *lit_tag(kind),
                                builder.let("__vb", bytes_new(builder)),
                                builder.call(builder.field(builder.use("__vb"), "move"), builder.tuple()),
                            ),
                            builder.sequence(
                                *_elem_lets(
                                    builder,
                                    builder.call_method(
                                        builder.field(builder.use("vr"), "element"), "get", builder.int_of(0)
                                    ),
                                    "vs",
                                ),
                                by_box(
                                    lambda rt: case(
                                        rt,
                                        builder.let("__vb", _run(builder, "vs", True)),
                                        *lit_tag(kind),
                                        _seg_set(builder, builder.use("__vb")),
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
                            entry("base", builder.stage(_VR(builder, "p_out", "po_b"))),
                            entry("element_key", builder.stage(builder.string("__pl"))),
                            entry("cases", builder.use("cases")),
                            entry("fallback", builder.option_none(expr_t)),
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
                            _A(
                                builder,
                                "fp",
                                builder.module_builder.field(_V(builder, "p_out", True), lower_use(builder, "fk")),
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
    k = builder.use("__k")
    held = return_code(builder, snippet(builder, _seg_stream(builder)))
    arms = [
        (tag, held)
        for tag in ["fixed_range", "varint", "array", "enum_", "option", "sized", "captured", "call", "serial_custom"]
    ]

    def fixup(end, pos):
        """Snippet statements: the node's segment appended to the stream root's fixups (`pos` a usize; the record's
        layout: inarybay_llvm_rt's `iby_fixups_len`)."""
        return [
            builder.let("__fo", builder.field(builder.use("__fx"), "len")),
            builder.call(
                builder.field(builder.use("__fx"), "zeroed"),
                builder.module_builder.operator_add(builder.use("__fo"), builder.number(FIXUP_HEAD)),
            ),
            *[
                RT(
                    builder,
                    "iby_put_uint",
                    builder.module_builder.operator_add(
                        builder.module_builder.field(builder.use("__fx"), M(builder, "vec_data_key")),
                        builder.module_builder.operator_add(builder.use("__fo"), builder.number(off)),
                    ),
                    usize(builder, builder.number(n)),
                    _false(builder),
                    wrap(builder, v, M(builder, "t_u64")),
                )
                for off, n, v in [
                    (0, 1, _true(builder) if end else _false(builder)),
                    (1, 8, pos),
                    (9, 8, builder.field(field(builder, state(builder), "ssk"), "len")),
                ]
            ],
            builder.call(
                builder.field(builder.use("__fx"), "extend"),
                builder.call(builder.field(field(builder, state(builder), "ssk"), "slice"), builder.tuple()),
            ),
        ]

    def with_seg(*stmts):
        return return_code(builder, snippet(builder, builder.sequence(*stmts)))

    region = lambda room: throw(  # noqa: E731
        builder, "region", [("len", builder.field(field(builder, state(builder), "ssk"), "len")), ("room", room)]
    )  # noqa: E731
    arms += [
        (
            "dynamic_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                return_code(builder, snippet(builder, _extend(builder, _V(builder, "p_out", True)))),
            ),
        ),
        (
            "remaining_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                return_code(builder, snippet(builder, _extend(builder, _V(builder, "p_out", True)))),
            ),
        ),
        (
            "delimited_bytes",
            builder.sequence(
                _port(builder, "p_out", "output"),
                *lit_lets(builder, builder.int_of(-1)),
                return_code(
                    builder,
                    snippet(
                        builder,
                        builder.sequence(
                            _extend(builder, _V(builder, "p_out", True)),
                            *_append(builder, builder.use("__out"), lit_ptr(builder), lit_len(builder)),
                        ),
                    ),
                ),
            ),
        ),
        (
            "align",
            builder.sequence(
                builder.let("al", builder.field(k, "alignment")),
                builder.let("sh", builder.field(k, "shift")),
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
                *_count_lets(builder, "__cn", _V(builder, "p_pos", True), "p_pos", True),
                builder.if_else(
                    builder.field(k, "end"),
                    with_seg(
                        _count(builder, "__p", "__cn"),
                        builder.if_only(
                            builder.module_builder.operator_gt(
                                builder.field(field(builder, state(builder), "ssk"), "len"), builder.use("__p")
                            ),
                            region(builder.use("__p")),
                        ),
                        *fixup(True, builder.use("__p")),
                    ),
                    with_seg(_count(builder, "__p", "__cn"), *fixup(False, builder.use("__p"))),
                ),
            ),
        ),
        (
            "scan_back",
            builder.sequence(
                builder.let(
                    "maxd",
                    builder.call_method(builder.field(k, "max_distance"), "wrap", builder.module_builder.types_int()),
                ),
                with_seg(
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


def fn_args(builder, top):
    """`gen_args((codec, scope, node, mode))`: the argument record of the node's function (see ARG_MODES): a
    procedure's call `(__data, __end, __pos, <params>)` reading, `(value, <params>)` writing; a function's
    `{ctx, inputs, context, bytes_new}` and kin (`inputs`/`context` the value of a single port, a tuple
    of several, `()` for none; a custom node's read inputs taken: a dropping one moved out of its slot (the function
    owns it), a plain one copied; `bytes_new` the codec's byte vec constructor (an owner out), for a function making
    bytes or text; a custom node's `types`, `ctors` and `lists` (`model_cv`), for a function making a list, an
    object or a union value of the model; a serial function's input `data` (at the position) and `len` (what remains
    of the region), its output `out`, the segment's buffer `__w2`). `gen_results((codec, scope, node, res))`: a writing function's result stored to
    the node's inputs (one value, or each element of a tuple); `gen_spread((codec, scope, node, r))` the
    elements of the tuple `r` (a binding) stored."""
    ck = builder.module_builder.types_constkey()

    def put(name, cv):
        return builder.call_method(
            builder.use("rf"),
            "put",
            builder.tuple(
                key(builder, builder.string(name)), builder.eresult_ok(builder.module_builder.types_code_value(), cv)
            ),
        )

    def put_i(i_expr, cv):
        return builder.call_method(
            builder.use("rf"),
            "put",
            builder.tuple(
                builder.call(
                    builder.eval_builtin("constkey_int"),
                    builder.call_method(i_expr, "wrap", builder.module_builder.types_long()),
                ),
                builder.eresult_ok(builder.module_builder.types_code_value(), cv),
            ),
        )

    def ctx(writing):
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
                M(builder, "ctx_t"),
            ),
        )

    def tuple_cv(ports_expr, write, take=False):
        """Host: the cve of the ports' values: the value itself for one port, a tuple for several, `()` for none.
        Writing, each value is lent as its net's `lent` type (`_VR`: a dropping value read in place, an array's
        element say, is a borrow the function binds; a plain one a copy); reading, the stored value is already a
        reference or a copy (gen_val's `held`), or with `take` (a custom node's inputs: the raw form the function
        presents, which nothing reads after it) a dropping value is the function's own (`gen_take`: moved out of its
        slot, so the function moves its parts into what it yields), a plain one a copy."""

        def val(pv):
            if take:
                vty = builder.call_method_no_argument(
                    builder.call_method(
                        builder.use("codec"), "info", inarybay_call(builder, "net_of", builder.use(pv))
                    ),
                    "type",
                )
                return builder.if_else(
                    builder.field(
                        builder.call(
                            builder.module_builder.eval_aspect_lookup(),
                            builder.tuple(vty, builder.lower(builder.use("drop_i")), xx(builder)),
                        ),
                        "is_some",
                    ),
                    snippet(builder, _TK(builder, pv)),
                    snippet(
                        builder,
                        constant_call(
                            builder,
                            "gen_val",
                            lower_use(builder, "codec"),
                            lower_key(builder, "scope"),
                            lower_key(builder, pv),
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
                        lower_key(builder, pv),
                        builder.boolean(False),
                    ),
                )
            return builder.module_builder.labeled(
                "__lv",
                builder.sequence(
                    *_lend_lets(builder, pv, "lp"),
                    builder.module_builder.return_to("__lv", snippet(builder, _VR(builder, pv, "lp_b"))),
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
                        builder.module_builder.return_to("__tv", val("__p0")),
                    ),
                ),
                builder.let(
                    "__parts",
                    builder.map_new(
                        ck,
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
                                builder.eresult_ok(builder.module_builder.types_code_value(), val("__pi")),
                            ),
                        ),
                        builder.increment(builder.use("__i")),
                    ),
                ),
                builder.module_builder.return_to("__tv", record_target(builder, builder.use("__parts"))),
            ),
        )

    def ins(write, take=False):
        return tuple_cv(inarybay_call(builder, "inputs_of", builder.use("node")), write, take)

    def model_cv():
        """Host statements: a custom node's `types`, `ctors` and `lists` (every one a record of constants lowered in,
        empty when the model has none): `types` the llvm type of each named type of the model by name; `ctors` the
        constructors of each union's variants, by union name then variant name (a function over the payload, as
        `bytes_new` is one over `()`); `lists` the constructors of the node's list-typed ports' vecs by port name
        (`output` the value's)."""
        cve_res = builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value())
        true_ = builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())
        false_ = builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool())

        def put_in(map_name, key_expr, cv):
            return builder.call_method(
                builder.use(map_name),
                "put",
                builder.tuple(
                    key(builder, key_expr), builder.eresult_ok(builder.module_builder.types_code_value(), cv)
                ),
            )

        return [
            builder.let("__mtypes", builder.map_new(ck, cve_res)),
            builder.let("__mctors", builder.map_new(ck, cve_res)),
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
                                builder.let("__mvs", builder.map_new(ck, cve_res)),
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
            builder.let("__mlists", builder.map_new(ck, cve_res)),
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

    def ctxs(write):
        return tuple_cv(inarybay_call(builder, "contexts_of", builder.use("node")), write)

    def mode(m, *stmts):
        return builder.if_only(
            builder.equal(builder.use("mode"), builder.int_of(ARG_MODES[m])), builder.sequence(*stmts)
        )

    rv = record_target(builder, builder.use("rf"))

    def params(first, write):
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
                    put_i(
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

    out_mut = snippet(builder, builder.module_builder.as_(builder.use("__w2"), lower_use(builder, "bmut")))
    # the written value, lent (the modes passing it bind its port and lend type first)
    vlets = [
        builder.let("p_out", inarybay_call(builder, "port_named", builder.use("node"), builder.string("output"))),
        *_lend_lets(builder, "p_out", "ot"),
    ]
    value = snippet(builder, _VR(builder, "p_out", "ot_b"))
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
                    ck, builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value())
                ),
            ),
            # a function (not a procedure's call) can make byte vecs: the codec's constructor and adopting type
            builder.if_only(
                builder.module_builder.operator_ge(builder.use("mode"), builder.int_of(ARG_MODES["serial_read"])),
                put("bytes_new", snippet(builder, lower_use(builder, "bnew"))),
            ),
            mode(
                "call_read",
                put_i(builder.int_of(0), snippet(builder, builder.use("__data"))),
                put_i(builder.int_of(1), snippet(builder, builder.use("__end"))),
                put_i(builder.int_of(2), snippet(builder, builder.use("__pos"))),
                *params(3, False),
            ),
            # (a procedure with no parameter takes the value alone: a call's single argument is the value itself)
            mode(
                "call_write",
                *vlets,
                *params(1, True),
                builder.if_only(
                    builder.equal(
                        builder.field(builder.field(builder.use("proc"), "params"), "len"), builder.int_of(0)
                    ),
                    return_code(builder, value),
                ),
                put_i(builder.int_of(0), value),
            ),
            mode(
                "serial_read",
                put("ctx", ctx(False)),
                put("data", snippet(builder, _here(builder))),
                put(
                    "len",
                    snippet(builder, builder.module_builder.operator_sub(builder.use("__end"), builder.use("__pos"))),
                ),
                put("inputs", ins(False)),
                put("context", ctxs(False)),
            ),
            mode(
                "serial_write",
                *vlets,
                put("ctx", ctx(True)),
                put("out", out_mut),
                put("value", value),
                put("context", ctxs(True)),
            ),
            mode(
                "custom_read",
                put("ctx", ctx(False)),
                put("inputs", ins(False, True)),
                put("context", ctxs(False)),
                *model_cv(),
            ),
            mode(
                "custom_write",
                *vlets,
                put("ctx", ctx(True)),
                put("value", value),
                put("context", ctxs(True)),
                *model_cv(),
            ),
            mode("derive", put("ctx", ctx(False)), put("context", ctxs(False))),
            mode("derive_write", put("ctx", ctx(True)), put("context", ctxs(True))),
            mode("check", put("ctx", ctx(False)), put("inputs", ctxs(False))),
            mode("computed_check", put("ctx", ctx(False)), put("inputs", ins(False)), put("context", ctxs(False))),
            mode("computed_compute", put("ctx", ctx(True)), put("context", ctxs(True))),
            return_code(builder, rv),
        ),
    )
    res = graft(builder, builder.use("res"))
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
                                res,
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
                        builder.let("__r", res),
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
