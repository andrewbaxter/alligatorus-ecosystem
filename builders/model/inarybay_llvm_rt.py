"""inarybay-llvm.atz, part one: what generated code calls at run time (the crate's runtime crate) and the error the
codecs throw. See inarybay_llvm.py for the module's description.

The helpers are module-level function dependencies (a module gets each when its code first uses one) over raw
memory: a byte pointer and lengths, so they serve any byte vec a graph makes. Integers travel as `u64` (the bits) and
`i64` (a signed value); positions, lengths and byte counts are the triple's `usize`, as vec lengths are; a bit
width is an `i32`.
"""

from ..eco_mb import entry
from ..target_mb import body, convert, library_function_type, library_function_dependency, pointer_at, return_method

# The error kinds: tag -> payload fields (name, llvm type binding). Reading: `eof` (the input ended before `needed`
# bytes), `unterminated` (it ended before a delimiter), `before_start` (a region `distance` bytes before the end of a
# shorter stream), `varint` (a varint overflowing 64 bits), `magic` (a const that did not match), `tag` (an enum tag
# no variant takes), `utf8`, `mismatch` (an `assert_eq`), `unconsumed` (a sized or scanned region read `consumed` of
# its `len` bytes), `not_found` (no signature found by a scan), `range` (a length or position `value` read that is
# negative or doesn't fit a usize: `bits` usize's width). Writing: `range` (`value` doesn't fit in `bits` bits),
# `length` (a fixed byte field given `len` bytes, not `expected`), `count` (a fixed array of `len` elements, not
# `expected`), `inconsistent` (two derived values differ), `region` (a region of `len` bytes with `room` for fewer).
# `custom`: a custom node's function failed (`detail` its own text, a C string). As inarybay-dynamic.atz's.
ERROR_KINDS = {
    "eof": [("needed", "t_usize")],
    "unterminated": [],
    "before_start": [("distance", "t_usize")],
    "varint": [],
    "magic": [],
    "tag": [],
    "utf8": [],
    "mismatch": [],
    "unconsumed": [("consumed", "t_usize"), ("len", "t_usize")],
    "not_found": [],
    "range": [("value", "t_i64"), ("bits", "t_i32")],
    "length": [("len", "t_usize"), ("expected", "t_usize")],
    "count": [("len", "t_usize"), ("expected", "t_usize")],
    "inconsistent": [],
    "region": [("len", "t_usize"), ("room", "t_usize")],
    "custom": [("detail", "t_pu8")],
}

# The bytes of a fixup record's header (`end`, `pos`, the region's length: iby_fixups_len).
FIXUP_HEADER_SIZE = 17

PRIMITIVES = ["i1", "i8", "i32", "i64", "u8", "u32", "u64", "usize", "f32", "f64", "void"]

# The runtime functions: name -> (parameter names and type bindings, result type binding).
SIGNATURES = {
    "iby_get_uint": ([("p", "t_pu8"), ("n", "t_usize"), ("big", "t_i1")], "t_u64"),
    "iby_put_uint": ([("p", "t_pu8"), ("n", "t_usize"), ("big", "t_i1"), ("v", "t_u64")], "t_void"),
    "iby_bits_get": ([("p", "t_pu8"), ("start", "t_usize"), ("n", "t_usize"), ("msb", "t_i1")], "t_u64"),
    "iby_bits_set": (
        [("p", "t_pu8"), ("start", "t_usize"), ("n", "t_usize"), ("msb", "t_i1"), ("v", "t_u64")],
        "t_void",
    ),
    "iby_sign_extend": ([("v", "t_u64"), ("bits", "t_i32")], "t_i64"),
    "iby_fits": ([("v", "t_i64"), ("bits", "t_i32"), ("signed", "t_i1")], "t_i1"),
    "iby_fits_u": ([("v", "t_u64"), ("bits", "t_i32")], "t_i1"),
    "iby_bytes_eq": ([("a", "t_pu8"), ("an", "t_usize"), ("b", "t_pu8"), ("bn", "t_usize")], "t_i1"),
    "iby_find": ([("p", "t_pu8"), ("n", "t_usize"), ("d", "t_pu8"), ("dn", "t_usize")], "t_ousize"),
    "iby_utf8_ok": ([("p", "t_pu8"), ("n", "t_usize")], "t_i1"),
    "iby_copy": ([("dst", "t_pu8"), ("src", "t_pu8"), ("n", "t_usize")], "t_void"),
    "iby_varint_len": ([("v", "t_u64")], "t_usize"),
    "iby_varint_put": ([("p", "t_pu8"), ("v", "t_u64")], "t_void"),
    "iby_varint_size": ([("p", "t_pu8"), ("n", "t_usize")], "t_usize"),
    "iby_varint_fits": ([("p", "t_pu8"), ("k", "t_usize")], "t_i1"),
    "iby_varint_get": ([("p", "t_pu8"), ("n", "t_usize")], "t_u64"),
    "iby_find_back": (
        [("p", "t_pu8"), ("n", "t_usize"), ("d", "t_pu8"), ("dn", "t_usize"), ("before", "t_usize")],
        "t_ousize",
    ),
    "iby_fixups_len": ([("fx", "t_pu8"), ("fn", "t_usize"), ("len", "t_usize")], "t_usize"),
    "iby_fixups_apply": ([("out", "t_pu8"), ("len", "t_usize"), ("fx", "t_pu8"), ("fn", "t_usize")], "t_void"),
    "iby_get_f64": ([("p", "t_pu8"), ("big", "t_i1")], "t_f64"),
    "iby_put_f64": ([("p", "t_pu8"), ("big", "t_i1"), ("v", "t_f64")], "t_void"),
    "iby_get_f32": ([("p", "t_pu8"), ("big", "t_i1")], "t_f32"),
    "iby_put_f32": ([("p", "t_pu8"), ("big", "t_i1"), ("v", "t_f32")], "t_void"),
}


def lower_use(builder, name):
    return builder.lower(builder.use(name))


def _constant(builder, number, type_name):
    """The constant `number` of the type bound as `type_name`, in a dependency body."""
    return builder.module_builder.as_(builder.number(number), lower_use(builder, type_name))


def _while(builder, label, condition, *statements):
    """In a dependency body: `stmts` while `cond` holds, in a block labeled `label` (a `return_label` leaves it)."""
    return builder.module_builder.labeled(
        label,
        builder.foreach(
            builder.lower(builder.field(builder.use("lib"), "loop")),
            "_",
            builder.sequence(
                builder.if_only(builder.not_(condition), builder.module_builder.return_label(label)), *statements
            ),
        ),
    )


def _increment(builder, var):
    return builder.module_builder.set(
        builder.use(var), builder.module_builder.operator_add(builder.use(var), builder.number(1))
    )


def _some(builder, value):
    """In a dependency body: `some` of the usize `value` (`t_ousize`)."""
    return builder.call(lower_use(builder, "ou_some"), value)


def _none(builder):
    return builder.call(lower_use(builder, "ou_none"), builder.tuple())


def _wrap(builder, value, type_name):
    return builder.call(builder.field(value, "wrap"), lower_use(builder, type_name))


def _element_at(builder, pointer, index):
    return pointer_at(builder, builder.use(pointer), index)


def types(builder, top):
    """Module-level type bindings: the llvm primitives as `t_<name>`, `t_pu8`, `t_pf32`, `t_pf64`, `t_pv`;
    `usize_bits`, the bit width of the triple's `usize` (a host number); the conversions `ptr_cast` and `ptr_to_int`;
    `t_scratch`, the stack block a float's bytes go through (a struct of one i64: 8 bytes, 8-byte aligned); `src_t`,
    the input a reader reads (slice-llvm.atz's slice of u8: a borrowed view, never copied); `t_ousize`, an option of
    a usize (option-llvm.atz: a position that may be absent), `ou_some`/`ou_none` its constructors."""
    for name in PRIMITIVES:
        top.append(builder.let("t_" + name, builder.field(builder.use("lib"), name)))
    top.append(
        builder.let(
            "src_t",
            builder.field(builder.call(builder.field(builder.use("slice"), "type"), builder.use("t_u8")), "type"),
        )
    )
    top.append(
        builder.let("ousize", builder.call(builder.field(builder.use("option"), "type"), builder.use("t_usize")))
    )
    top.append(builder.let("t_ousize", builder.field(builder.use("ousize"), "type")))
    top.append(builder.let("ou_some", builder.field(builder.use("ousize"), "some")))
    top.append(builder.let("ou_none", builder.field(builder.use("ousize"), "none")))
    top.append(builder.let("usize_bits", builder.field(builder.use("lib"), "arch", "usize", "bits")))
    for name, element in [("t_pu8", "t_u8"), ("t_pf32", "t_f32"), ("t_pf64", "t_f64"), ("t_pv", "t_void")]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("lib"), "ptr"), builder.use(element))))
    top.append(builder.let("ptr_cast", builder.field(builder.use("lib"), "ptr_cast")))
    top.append(builder.let("ptr_to_int", builder.field(builder.use("lib"), "ptr_to_int")))
    top.append(
        builder.let(
            "t_scratch",
            builder.call(
                builder.field(builder.use("lib"), "struct"),
                builder.record(
                    entry("name", builder.string("iby.scratch")),
                    entry(
                        "fields",
                        builder.tuple(
                            builder.call(
                                builder.field(builder.use("lib"), "field"),
                                builder.record(entry("key", builder.string("w")), entry("ty", builder.use("t_i64"))),
                            )
                        ),
                    ),
                ),
            ),
        )
    )


def errors(builder, top):
    """The error: `ekind` (a union of the failure kinds, each a record of what it knows) and `err_t`, the record
    `{kind, node, offset}` (`node` the failing node's id, a C string; `offset` (`t_ousize`) `some` of the byte offset
    in the input where the node started reading, `none` for a write error: a writer has no input position);
    `ek_<kind>` each kind's constructor; `ctx_t`, the record a node's function is given as its `ctx`: `{node,
    offset}` (`offset` `some` input position reading, `none` writing)."""
    top.append(
        builder.let(
            "ek_d",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(*[builder.string(kind) for kind in ERROR_KINDS]),
            ),
        )
    )
    payloads = []
    for kind, fields in ERROR_KINDS.items():
        if fields:
            top.append(
                builder.let(
                    "ekp_" + kind,
                    builder.call(
                        builder.field(builder.use("lib"), "record"),
                        builder.record(*[entry(name, builder.use(type_name)) for name, type_name in fields]),
                    ),
                )
            )
            payloads.append(entry(kind, builder.use("ekp_" + kind)))
        else:
            payloads.append(entry(kind, builder.field(builder.use("lib"), "unit")))
    top.append(
        builder.let(
            "ek_i",
            builder.call(
                builder.field(builder.use("union"), "impl"),
                builder.record(
                    entry("union", builder.field(builder.use("ek_d"), "raw")),
                    entry("payloads", builder.record(*payloads)),
                ),
            ),
        )
    )
    top.append(builder.let("ekind_t", builder.field(builder.use("ek_i"), "type")))
    for kind in ERROR_KINDS:
        top.append(
            builder.let(
                "ek_" + kind,
                builder.call(builder.field(builder.field(builder.use("ek_i"), "make"), "get"), builder.string(kind)),
            )
        )
    top.append(
        builder.let(
            "err_t",
            builder.call(
                builder.field(builder.use("lib"), "record"),
                builder.record(
                    entry("kind", builder.use("ekind_t")),
                    entry("node", builder.use("t_pu8")),
                    entry("offset", builder.use("t_ousize")),
                ),
            ),
        )
    )
    # what a node's function is told: the node's id and where it reads (none writing)
    top.append(
        builder.let(
            "ctx_t",
            builder.call(
                builder.field(builder.use("lib"), "record"),
                builder.record(entry("node", builder.use("t_pu8")), entry("offset", builder.use("t_ousize"))),
            ),
        )
    )


def dynamic_functions(builder, top):
    """The runtime dependencies (`SIGNATURES`), each bound by its name."""
    bodies = _bodies(builder)
    for name, (parameters, result_type) in SIGNATURES.items():
        library_function_dependency(
            builder,
            top,
            "lib",
            name,
            [name for name, _ in parameters],
            library_function_type(builder, "lib", [type_name for _, type_name in parameters], result_type),
            bodies[name],
        )


def _bodies(builder):
    module_builder = builder.module_builder
    add, subtract, multiply = module_builder.operator_add, module_builder.operator_sub, module_builder.operator_mul
    shift_left, shift_right_unsigned, or_, and_ = (
        module_builder.operator_shl,
        module_builder.operator_ushr,
        module_builder.operator_or,
        module_builder.operator_and,
    )
    less_than = module_builder.operator_lt
    value, index = builder.use("v"), builder.use("i")
    as_u64 = lambda operand: builder.module_builder.as_(operand, lower_use(builder, "t_u64"))  # noqa: E731
    let_zero = lambda name: builder.let(name, _constant(builder, 0, "t_usize"))  # noqa: E731

    def byte_at(pointer, offset):
        return module_builder.as_(_element_at(builder, pointer, offset), lower_use(builder, "t_u64"))

    def significance_index(count, rank):
        """The memory index of the `rank`-th byte in significance order (most significant first big-endian)."""
        return builder.if_else(builder.use("big"), rank, subtract(subtract(count, rank), builder.number(1)))

    def bit_shift(position):
        """The shift of bit `position` within its byte: from the top (msb-first) or the bottom."""
        return builder.if_else(
            builder.use("msb"),
            subtract(builder.number(7), module_builder.operator_mod(position, builder.number(8))),
            module_builder.operator_mod(position, builder.number(8)),
        )

    def scratch():
        """Statements binding `tm`, a zeroed stack block a float fits (a value in a register has no address, so the
        bytes go through memory), and `t`, its address as a byte pointer."""
        return [
            builder.let(
                "tm",
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "zero")), lower_use(builder, "t_scratch")
                ),
            ),
            builder.let(
                "t",
                builder.call(
                    builder.lower(builder.field(builder.use("lib"), "addr_of")),
                    builder.record(entry("value", builder.use("tm")), entry("to", lower_use(builder, "t_pu8"))),
                ),
            ),
        ]

    def float_get(float_type, pointer_type, size):
        """A float of `size` bytes read through an aligned scratch block (reversed when big-endian)."""
        return body(
            builder,
            *scratch(),
            let_zero("i"),
            _while(
                builder,
                "cp",
                less_than(index, builder.number(size)),
                module_builder.set(
                    _element_at(
                        builder,
                        "t",
                        builder.if_else(builder.use("big"), subtract(builder.number(size - 1), index), index),
                    ),
                    _element_at(builder, "p", index),
                ),
                _increment(builder, "i"),
            ),
            builder.let(
                "r",
                pointer_at(
                    builder,
                    convert(
                        builder, lower_use(builder, "ptr_cast"), builder.use("t"), lower_use(builder, pointer_type)
                    ),
                    builder.number(0),
                ),
            ),
            builder.let("rv", module_builder.as_(builder.use("r"), lower_use(builder, float_type))),
            return_method(builder, builder.use("rv")),
        )

    def float_put(float_type, pointer_type, size):
        """A float of `size` bytes written through a scratch block (reversed when big-endian)."""
        return body(
            builder,
            *scratch(),
            module_builder.set(
                pointer_at(
                    builder,
                    convert(
                        builder, lower_use(builder, "ptr_cast"), builder.use("t"), lower_use(builder, pointer_type)
                    ),
                    builder.number(0),
                ),
                builder.use("v"),
            ),
            let_zero("i"),
            _while(
                builder,
                "cp",
                less_than(index, builder.number(size)),
                module_builder.set(
                    _element_at(builder, "p", index),
                    _element_at(
                        builder,
                        "t",
                        builder.if_else(builder.use("big"), subtract(builder.number(size - 1), index), index),
                    ),
                ),
                _increment(builder, "i"),
            ),
        )

    return {
        # the n bytes at p as an unsigned value, by endianness
        "iby_get_uint": body(
            builder,
            builder.let("v", _constant(builder, 0, "t_u64")),
            let_zero("i"),
            _while(
                builder,
                "l",
                less_than(index, builder.use("n")),
                module_builder.set(
                    value,
                    or_(
                        shift_left(value, builder.number(8)), byte_at("p", significance_index(builder.use("n"), index))
                    ),
                ),
                _increment(builder, "i"),
            ),
            return_method(builder, value),
        ),
        # the low n bytes of v into p, by endianness
        "iby_put_uint": body(
            builder,
            builder.let("w", builder.use("v")),
            let_zero("i"),
            _while(
                builder,
                "l",
                less_than(index, builder.use("n")),
                module_builder.set(
                    _element_at(
                        builder,
                        "p",
                        significance_index(
                            builder.use("n"), subtract(subtract(builder.use("n"), index), builder.number(1))
                        ),
                    ),
                    _wrap(builder, and_(builder.use("w"), builder.number(255)), "t_u8"),
                ),
                module_builder.set(builder.use("w"), shift_right_unsigned(builder.use("w"), builder.number(8))),
                _increment(builder, "i"),
            ),
        ),
        # n bits from bit `start`: msb-first, bit 0 is the most significant bit of byte 0 and the value is
        # assembled most significant bit first (network order); otherwise bit 0 is the least significant bit of
        # byte 0 and bit i of the value is bit start + i
        "iby_bits_get": body(
            builder,
            builder.let("v", _constant(builder, 0, "t_u64")),
            let_zero("i"),
            _while(
                builder,
                "l",
                less_than(index, builder.use("n")),
                builder.let("pos", add(builder.use("start"), index)),
                builder.let(
                    "bit",
                    and_(
                        shift_right_unsigned(
                            byte_at("p", module_builder.operator_div(builder.use("pos"), builder.number(8))),
                            _wrap(builder, bit_shift(builder.use("pos")), "t_u64"),
                        ),
                        builder.number(1),
                    ),
                ),
                module_builder.set(
                    value,
                    builder.if_else(
                        builder.use("msb"),
                        or_(shift_left(value, builder.number(1)), builder.use("bit")),
                        or_(value, shift_left(builder.use("bit"), _wrap(builder, index, "t_u64"))),
                    ),
                ),
                _increment(builder, "i"),
            ),
            return_method(builder, value),
        ),
        # the low n bits of v into the field (bits outside it kept)
        "iby_bits_set": body(
            builder,
            let_zero("i"),
            _while(
                builder,
                "l",
                less_than(index, builder.use("n")),
                builder.let(
                    "bit",
                    and_(
                        shift_right_unsigned(
                            value,
                            _wrap(
                                builder,
                                builder.if_else(
                                    builder.use("msb"),
                                    subtract(subtract(builder.use("n"), builder.number(1)), index),
                                    index,
                                ),
                                "t_u64",
                            ),
                        ),
                        builder.number(1),
                    ),
                ),
                builder.let("pos", add(builder.use("start"), index)),
                builder.let("sh", _wrap(builder, bit_shift(builder.use("pos")), "t_u64")),
                builder.let("at", module_builder.operator_div(builder.use("pos"), builder.number(8))),
                builder.let("old", byte_at("p", builder.use("at"))),
                builder.let(
                    "new",
                    or_(
                        and_(
                            builder.use("old"),
                            module_builder.operator_bit_not(shift_left(as_u64(builder.number(1)), builder.use("sh"))),
                        ),
                        shift_left(builder.use("bit"), builder.use("sh")),
                    ),
                ),
                module_builder.set(
                    _element_at(builder, "p", builder.use("at")),
                    _wrap(builder, and_(builder.use("new"), builder.number(255)), "t_u8"),
                ),
                _increment(builder, "i"),
            ),
        ),
        # the low `bits` bits of v as a signed value
        "iby_sign_extend": body(
            builder,
            builder.if_only(
                module_builder.operator_ge(builder.use("bits"), builder.number(64)),
                return_method(builder, _wrap(builder, value, "t_i64")),
            ),
            builder.let(
                "sign",
                shift_left(
                    as_u64(builder.number(1)), _wrap(builder, subtract(builder.use("bits"), builder.number(1)), "t_u64")
                ),
            ),
            builder.let(
                "mask",
                subtract(
                    shift_left(as_u64(builder.number(1)), _wrap(builder, builder.use("bits"), "t_u64")),
                    builder.number(1),
                ),
            ),
            builder.let("w", and_(value, builder.use("mask"))),
            return_method(
                builder,
                _wrap(
                    builder,
                    builder.if_else(
                        builder.equal(and_(builder.use("w"), builder.use("sign")), builder.number(0)),
                        builder.use("w"),
                        or_(builder.use("w"), module_builder.operator_bit_not(builder.use("mask"))),
                    ),
                    "t_i64",
                ),
            ),
        ),
        # v is representable in `bits` bits (signed: two's complement)
        "iby_fits": body(
            builder,
            builder.if_only(
                module_builder.operator_ge(builder.use("bits"), builder.number(64)),
                return_method(builder, module_builder.as_(builder.boolean(True), lower_use(builder, "t_i1"))),
            ),
            builder.if_only(
                builder.use("signed"),
                builder.sequence(
                    builder.let(
                        "lim",
                        shift_left(
                            module_builder.as_(builder.number(1), lower_use(builder, "t_i64")),
                            _wrap(builder, subtract(builder.use("bits"), builder.number(1)), "t_i64"),
                        ),
                    ),
                    return_method(
                        builder,
                        builder.if_else(
                            module_builder.operator_ge(value, module_builder.operator_neg(builder.use("lim"))),
                            less_than(value, builder.use("lim")),
                            module_builder.as_(builder.boolean(False), lower_use(builder, "t_i1")),
                        ),
                    ),
                ),
            ),
            return_method(
                builder,
                builder.equal(
                    shift_right_unsigned(_wrap(builder, value, "t_u64"), _wrap(builder, builder.use("bits"), "t_u64")),
                    builder.number(0),
                ),
            ),
        ),
        # the unsigned v is representable in `bits` bits
        "iby_fits_u": body(
            builder,
            builder.if_only(
                module_builder.operator_ge(builder.use("bits"), builder.number(64)),
                return_method(builder, module_builder.as_(builder.boolean(True), lower_use(builder, "t_i1"))),
            ),
            return_method(
                builder,
                builder.equal(
                    shift_right_unsigned(value, _wrap(builder, builder.use("bits"), "t_u64")), builder.number(0)
                ),
            ),
        ),
        "iby_bytes_eq": body(
            builder,
            builder.if_only(
                builder.not_(builder.equal(builder.use("an"), builder.use("bn"))),
                return_method(builder, module_builder.as_(builder.boolean(False), lower_use(builder, "t_i1"))),
            ),
            let_zero("i"),
            _while(
                builder,
                "l",
                less_than(index, builder.use("an")),
                builder.if_only(
                    builder.not_(builder.equal(_element_at(builder, "a", index), _element_at(builder, "b", index))),
                    return_method(builder, module_builder.as_(builder.boolean(False), lower_use(builder, "t_i1"))),
                ),
                _increment(builder, "i"),
            ),
            return_method(builder, module_builder.as_(builder.boolean(True), lower_use(builder, "t_i1"))),
        ),
        # `some` index of the first occurrence of the dn (1 or more) bytes at d in the n bytes at p, `none` when there
        # is none (an occurrence starts before n - dn + 1)
        "iby_find": body(
            builder,
            let_zero("i"),
            _while(
                builder,
                "l",
                module_builder.operator_le(add(index, builder.use("dn")), builder.use("n")),
                builder.if_only(
                    builder.call(
                        lower_use(builder, "iby_bytes_eq"),
                        builder.tuple(
                            module_builder.operator_add(builder.use("p"), index),
                            builder.use("dn"),
                            builder.use("d"),
                            builder.use("dn"),
                        ),
                    ),
                    return_method(builder, _some(builder, index)),
                ),
                _increment(builder, "i"),
            ),
            return_method(builder, _none(builder)),
        ),
        # well-formed UTF-8 (no overlong forms, surrogates or values past U+10FFFF)
        "iby_utf8_ok": _utf8_body(builder),
        "iby_copy": body(
            builder,
            let_zero("i"),
            _while(
                builder,
                "l",
                less_than(index, builder.use("n")),
                module_builder.set(_element_at(builder, "dst", index), _element_at(builder, "src", index)),
                _increment(builder, "i"),
            ),
        ),
        # LEB128: the byte count of v, its bytes into p, and reading: the count of bytes of the varint at p within
        # n bytes (up to its last byte, at most 10: a tenth byte is the last a 64-bit value has, whatever its
        # continuation bit says; 0: the input ends first), whether the k-byte varint at p fits 64 bits (a tenth byte
        # holds bit 63 alone: 0 or 1), its value
        "iby_varint_len": body(
            builder,
            builder.let("w", shift_right_unsigned(value, builder.number(7))),
            builder.let("k", _constant(builder, 1, "t_usize")),
            _while(
                builder,
                "l",
                builder.not_(builder.equal(builder.use("w"), builder.number(0))),
                module_builder.set(builder.use("w"), shift_right_unsigned(builder.use("w"), builder.number(7))),
                _increment(builder, "k"),
            ),
            return_method(builder, builder.use("k")),
        ),
        "iby_varint_put": body(
            builder,
            builder.let("w", value),
            let_zero("i"),
            _while(
                builder,
                "l",
                module_builder.as_(builder.boolean(True), lower_use(builder, "t_i1")),
                builder.let("b", and_(builder.use("w"), builder.number(127))),
                module_builder.set(builder.use("w"), shift_right_unsigned(builder.use("w"), builder.number(7))),
                builder.if_only(
                    builder.equal(builder.use("w"), builder.number(0)),
                    builder.sequence(
                        module_builder.set(_element_at(builder, "p", index), _wrap(builder, builder.use("b"), "t_u8")),
                        builder.module_builder.return_label("l"),
                    ),
                ),
                module_builder.set(
                    _element_at(builder, "p", index), _wrap(builder, or_(builder.use("b"), builder.number(128)), "t_u8")
                ),
                _increment(builder, "i"),
            ),
        ),
        "iby_varint_size": body(
            builder,
            let_zero("i"),
            _while(
                builder,
                "l",
                less_than(index, builder.use("n")),
                builder.let("b", module_builder.as_(_element_at(builder, "p", index), lower_use(builder, "t_u64"))),
                builder.if_only(
                    builder.if_else(
                        builder.equal(index, builder.number(9)),
                        module_builder.as_(builder.boolean(True), lower_use(builder, "t_i1")),
                        builder.equal(and_(builder.use("b"), builder.number(128)), builder.number(0)),
                    ),
                    return_method(builder, add(index, builder.number(1))),
                ),
                _increment(builder, "i"),
            ),
            return_method(builder, _constant(builder, 0, "t_usize")),
        ),
        "iby_varint_fits": body(
            builder,
            builder.if_only(
                less_than(builder.use("k"), builder.number(10)),
                return_method(builder, module_builder.as_(builder.boolean(True), lower_use(builder, "t_i1"))),
            ),
            return_method(
                builder, module_builder.operator_le(_element_at(builder, "p", builder.number(9)), builder.number(1))
            ),
        ),
        "iby_varint_get": body(
            builder,
            builder.let("v", _constant(builder, 0, "t_u64")),
            let_zero("i"),
            _while(
                builder,
                "l",
                less_than(index, builder.use("n")),
                builder.let("b", module_builder.as_(_element_at(builder, "p", index), lower_use(builder, "t_u64"))),
                module_builder.set(
                    value,
                    or_(
                        value,
                        shift_left(
                            and_(builder.use("b"), builder.number(127)),
                            _wrap(builder, multiply(index, builder.number(7)), "t_u64"),
                        ),
                    ),
                ),
                _increment(builder, "i"),
            ),
            return_method(builder, value),
        ),
        # `some` last index below `before` where the dn (1 or more) bytes at d start within the n bytes at p, `none`
        # when there is none (an occurrence starts before n - dn + 1)
        "iby_find_back": body(
            builder,
            builder.if_only(
                module_builder.operator_gt(builder.use("dn"), builder.use("n")), return_method(builder, _none(builder))
            ),
            builder.let("i", add(subtract(builder.use("n"), builder.use("dn")), builder.number(1))),
            builder.if_only(less_than(builder.use("before"), index), module_builder.set(index, builder.use("before"))),
            _while(
                builder,
                "l",
                module_builder.operator_gt(index, builder.number(0)),
                module_builder.set(index, subtract(index, builder.number(1))),
                builder.if_only(
                    builder.call(
                        lower_use(builder, "iby_bytes_eq"),
                        builder.tuple(
                            add(builder.use("p"), index), builder.use("dn"), builder.use("d"), builder.use("dn")
                        ),
                    ),
                    return_method(builder, _some(builder, index)),
                ),
            ),
            return_method(builder, _none(builder)),
        ),
        # Fixups (regions a stream root places after the rest of it is written) are records in a byte buffer:
        # `end` (1 byte), `pos` and the region's length (usizes, as 8 bytes each, little-endian: FIXUP_HEADER_SIZE bytes
        # of header), then the region's bytes. The length of the stream once they are placed: start-relative ones
        # extend it to their end, then it grows by the largest end distance.
        "iby_fixups_len": body(
            builder,
            builder.let("out", builder.use("len")),
            builder.let("tail", _constant(builder, 0, "t_usize")),
            let_zero("i"),
            _while(
                builder,
                "l",
                less_than(index, builder.use("fn")),
                *_fixup_fields(builder),
                builder.if_else(
                    builder.equal(builder.use("fe"), builder.number(0)),
                    builder.if_only(
                        module_builder.operator_gt(add(builder.use("fp"), builder.use("fl")), builder.use("out")),
                        module_builder.set(builder.use("out"), add(builder.use("fp"), builder.use("fl"))),
                    ),
                    builder.if_only(
                        module_builder.operator_gt(builder.use("fp"), builder.use("tail")),
                        module_builder.set(builder.use("tail"), builder.use("fp")),
                    ),
                ),
                module_builder.set(index, add(add(index, builder.number(FIXUP_HEADER_SIZE)), builder.use("fl"))),
            ),
            return_method(builder, add(builder.use("out"), builder.use("tail"))),
        ),
        # each region copied to its place in the `len` bytes at out (already that long, zero past what was written):
        # a start-relative one at `pos`, an end-relative one `pos` before the end
        "iby_fixups_apply": body(
            builder,
            let_zero("i"),
            _while(
                builder,
                "l",
                less_than(index, builder.use("fn")),
                *_fixup_fields(builder),
                builder.let(
                    "at",
                    builder.if_else(
                        builder.equal(builder.use("fe"), builder.number(0)),
                        builder.use("fp"),
                        subtract(builder.use("len"), builder.use("fp")),
                    ),
                ),
                builder.call(
                    lower_use(builder, "iby_copy"),
                    builder.tuple(
                        add(builder.use("out"), builder.use("at")),
                        add(add(builder.use("fx"), index), builder.number(FIXUP_HEADER_SIZE)),
                        builder.use("fl"),
                    ),
                ),
                module_builder.set(index, add(add(index, builder.number(FIXUP_HEADER_SIZE)), builder.use("fl"))),
            ),
        ),
        "iby_get_f64": float_get("t_f64", "t_pf64", 8),
        "iby_put_f64": float_put("t_f64", "t_pf64", 8),
        "iby_get_f32": float_get("t_f32", "t_pf32", 4),
        "iby_put_f32": float_put("t_f32", "t_pf32", 4),
    }


def _fixup_fields(builder):
    """In a fixup function's loop: the fixup at `i` of the buffer `fx`: `fe` its end flag, `fp` its position, `fl`
    its region's length (usizes: the u64 fields hold what a usize was, so the wrap is exact)."""
    add = builder.module_builder.operator_add

    def get(offset, count):
        return builder.call(
            lower_use(builder, "iby_get_uint"),
            builder.tuple(
                add(add(builder.use("fx"), builder.use("i")), builder.number(offset)),
                builder.number(count),
                builder.module_builder.as_(builder.boolean(False), lower_use(builder, "t_i1")),
            ),
        )

    return [
        builder.let("fe", get(0, 1)),
        builder.let("fp", _wrap(builder, get(1, 8), "t_usize")),
        builder.let("fl", _wrap(builder, get(9, 8), "t_usize")),
    ]


def _utf8_body(builder):
    """`iby_utf8_ok(p, n)`: each sequence a lead byte and its continuation bytes, the code point in range for its
    length (no overlong forms), not a surrogate, at most U+10FFFF."""
    module_builder = builder.module_builder
    add, less_than = module_builder.operator_add, module_builder.operator_lt
    and_, or_, shift_left = module_builder.operator_and, module_builder.operator_or, module_builder.operator_shl
    reject = return_method(builder, module_builder.as_(builder.boolean(False), lower_use(builder, "t_i1")))

    def byte(offset):
        return module_builder.as_(
            _element_at(builder, "p", add(builder.use("i"), builder.number(offset))), lower_use(builder, "t_i32")
        )

    def continuation(offset):
        return builder.if_only(
            builder.not_(builder.equal(and_(byte(offset), builder.number(192)), builder.number(128))), reject
        )

    return body(
        builder,
        builder.let("i", _constant(builder, 0, "t_usize")),
        _while(
            builder,
            "l",
            less_than(builder.use("i"), builder.use("n")),
            builder.let("c", byte(0)),
            builder.if_else(
                less_than(builder.use("c"), builder.number(128)),
                module_builder.set(builder.use("i"), add(builder.use("i"), builder.number(1))),
                builder.sequence(
                    builder.let(
                        "len",
                        builder.if_else(
                            builder.equal(and_(builder.use("c"), builder.number(224)), builder.number(192)),
                            _constant(builder, 2, "t_usize"),
                            builder.if_else(
                                builder.equal(and_(builder.use("c"), builder.number(240)), builder.number(224)),
                                _constant(builder, 3, "t_usize"),
                                builder.if_else(
                                    builder.equal(and_(builder.use("c"), builder.number(248)), builder.number(240)),
                                    _constant(builder, 4, "t_usize"),
                                    _constant(builder, 0, "t_usize"),
                                ),
                            ),
                        ),
                    ),
                    builder.if_only(builder.equal(builder.use("len"), builder.number(0)), reject),
                    builder.if_only(
                        module_builder.operator_gt(add(builder.use("i"), builder.use("len")), builder.use("n")), reject
                    ),
                    continuation(1),
                    builder.if_only(module_builder.operator_ge(builder.use("len"), builder.number(3)), continuation(2)),
                    builder.if_only(builder.equal(builder.use("len"), builder.number(4)), continuation(3)),
                    builder.let(
                        "cp",
                        builder.if_else(
                            builder.equal(builder.use("len"), builder.number(2)),
                            or_(
                                shift_left(and_(builder.use("c"), builder.number(31)), builder.number(6)),
                                and_(byte(1), builder.number(63)),
                            ),
                            builder.if_else(
                                builder.equal(builder.use("len"), builder.number(3)),
                                or_(
                                    or_(
                                        shift_left(and_(builder.use("c"), builder.number(15)), builder.number(12)),
                                        shift_left(and_(byte(1), builder.number(63)), builder.number(6)),
                                    ),
                                    and_(byte(2), builder.number(63)),
                                ),
                                or_(
                                    or_(
                                        or_(
                                            shift_left(and_(builder.use("c"), builder.number(7)), builder.number(18)),
                                            shift_left(and_(byte(1), builder.number(63)), builder.number(12)),
                                        ),
                                        shift_left(and_(byte(2), builder.number(63)), builder.number(6)),
                                    ),
                                    and_(byte(3), builder.number(63)),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "min",
                        builder.if_else(
                            builder.equal(builder.use("len"), builder.number(2)),
                            _constant(builder, 128, "t_i32"),
                            builder.if_else(
                                builder.equal(builder.use("len"), builder.number(3)),
                                _constant(builder, 2048, "t_i32"),
                                _constant(builder, 65536, "t_i32"),
                            ),
                        ),
                    ),
                    builder.if_only(less_than(builder.use("cp"), builder.use("min")), reject),
                    builder.if_only(module_builder.operator_gt(builder.use("cp"), builder.number(0x10FFFF)), reject),
                    builder.if_only(
                        builder.if_else(
                            module_builder.operator_ge(builder.use("cp"), builder.number(0xD800)),
                            module_builder.operator_le(builder.use("cp"), builder.number(0xDFFF)),
                            module_builder.as_(builder.boolean(False), lower_use(builder, "t_i1")),
                        ),
                        reject,
                    ),
                    module_builder.set(builder.use("i"), add(builder.use("i"), builder.use("len"))),
                ),
            ),
        ),
        return_method(builder, module_builder.as_(builder.boolean(True), lower_use(builder, "t_i1"))),
    )
