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

from .. import target_mb as tm
from ..eco_mb import p
from ..target_mb import (
    a,
    acc,
    asp_id,
    asp_iface,
    body,
    cast_to_panic,
    cast_value,
    count_let,
    cve_code,
    cve_t,
    cve_type,
    cve_value,
    dfalse,
    err_cve,
    has,
    has_b,
    in_,
    is_const,
    is_equal,
    loc,
    lookup_v,
    lv,
    no_cast_to,
    ok_cve,
    op_iface,
    op_id,
    or_b,
    outer,
    reinterpret,
    ret_m,
    self_type,
    src_type,
    t,
    ty,
    ty_desc,
    type_can_cast_from,
    xx,
)
from .asm_tables import OP
from .java_core import (
    HANDLE_DESC,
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
    cv_of_val,
    ensure_local,
    fresh_local,
    hf,
    hf_rec,
    insts_new,
    load,
    mdesc_of,
    sort_of,
    store_into,
    use_unit_opt,
    vv,
    vval,
    xmod,
    xmod_ret,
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
CMP_OPS = {"eq": "eq", "ne": "ne", "lt": "lt", "le": "le", "gt": "gt", "ge": "ge"}
# the comparison instruction of a sort: `lt`/`le` on floats take the NaN-is-greater form
CMP_INSN = {SORT_LONG: ("lcmp", "lcmp"), SORT_FLOAT: ("fcmpl", "fcmpg"), SORT_DOUBLE: ("dcmpl", "dcmpg")}
# the java types whose values sit in their slot by value (a mutable reference to such a place cannot be kept)
SLOT_TYPES = frozenset([obj for obj, *_ in NUMERIC] + ["vt_bool", "vt_string", "vt_unit"])
# the identity markers: a stand-in answers every aspect of the type it names except these
VT_IDENT = [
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


def bool_t(e):
    return tm.mk_arg(e, "vt_bool", e.tup())


def int_jt(e):
    return tm.mk_arg(e, "vt_int", e.tup())


def string_t(e):
    return tm.mk_arg(e, "vt_string", e.tup())


def array_t(e, elem, desc):
    """The `array{elem}` type (`desc`: the element's descriptor)."""
    return tm.mk_arg(e, "vt_array", e.rec(p("elem", elem), p("desc", desc)))


def _java_type(
    e,
    x,
    j,
    obj,
    desc,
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
    tm.target_value_type(
        e,
        x,
        obj,
        desc,
        "vtype_m",
        [p("desc", jdesc), p("sort", j.n(sort)), p("base", outer(e))],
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
            lambda e, x, obj: _bind_impl(e, x, j, obj),
            lambda e, x, obj: _set_impl(e, x, j, obj),
            # the reference aspect (the value model): a place is a `vval` that can be stored to; a kept reference is
            # the same value no longer marked a place; a mutable reference to a `SLOT_TYPES` place cannot be kept
            lambda e, x, obj: tm.reference_impl_kept(
                e,
                x,
                obj,
                obj in SLOT_TYPES,
                "java",
                "local or field",
                lambda cv: vv(e, cv),
                lambda vo: vval(e, outer(e), e.call_m(vo, "src", e.tup()), e.call_m(vo, "temp", e.tup()), False),
            ),
        ],
    )


def _bind_impl(e, x, j, obj):
    """`let` of an `obj` value: a temp (a fresh local of its own) is the binding; anything else is stored into one."""
    br_t = e.mb.types_bind_result()
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                body(
                    e,
                    e.let("v", tm.unwrap_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "cv")), br_t)),
                    e.let("out", insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    e.let("vo", vv(e, e.v("v"))),
                    e.let(
                        "r",
                        e.if_else(
                            e.call_m(e.v("vo"), "temp", e.tup()),
                            hf(e, "h_local_index", e.call_m(e.v("vo"), "src", e.tup())),
                            fresh_local(e, xmod_ret(e, br_t), outer(e)),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.call_m(e.v("vo"), "temp", e.tup())),
                        e.seq(load(e, e.v("out"), e.v("v")), store_into(e, e.v("out"), e.v("r"), outer(e))),
                    ),
                    e.ret(
                        e.eresult_ok(
                            br_t,
                            e.call(
                                e.mb.eval_bind_result(),
                                e.rec(
                                    p("code", code_of(e, e.v("out"))),
                                    p("binding", tm.mk(e, "vbinding", p("index", e.v("r")), p("ty", outer(e)))),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def _set_impl(e, x, j, obj):
    """Assignment to an `obj` place (a local, a static field, an instance field)."""
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    *tm.deferred_m(
                        e,
                        cve_t(e),
                        (
                            "tg",
                            tm.as_er(
                                e,
                                e.mb.labeled(
                                    "__tpl",
                                    e.seq(
                                        e.let(
                                            "__t0",
                                            tm.must_ok(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "target"))),
                                        ),
                                        e.if_only(
                                            e.not_(e.call_m(vv(e, e.v("__t0")), "place", e.tup())),
                                            tm.fail_err(e, loc(e), "java: this value is not a variable or field"),
                                        ),
                                        e.mb.return_to("__tpl", e.v("__t0")),
                                    ),
                                ),
                                cve_t(e),
                            ),
                        ),
                        ("v", cast_value(e, xx(e), loc(e), outer(e), a(e, "value"))),
                    ),
                    e.let("out", insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, e.v("tg"))),
                    append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    e.foreach(
                        hf_rec(
                            e, "h_store_to", p("xx", xx(e)), p("place", vv(e, e.v("tg"))), p("value", vv(e, e.v("v")))
                        ),
                        "__si",
                        tm.push(e, e.v("out"), e.v("__si")),
                    ),
                    e.ret(ok_cve(e, tm.cv_no(e, code_of(e, e.v("out"))))),
                ),
            ),
        )
    )


def stand_in_dispatch(e, own_marker, held):
    """The aspects of a type standing in for the type `held` (a dependency, a static): `tm.stand_in_dispatch` over
    VT_IDENT."""
    return tm.stand_in_dispatch(e, own_marker, held, VT_IDENT)


# --- operations ---


def _binop(e, x, j, obj, op_, rty, emit, numeric=False):
    """`op_` on `obj` values: both operands converted to this type, their loads then `emit(out)` (statements appending
    the operation), the result stored into a fresh local of type `rty`. `numeric`: an operand of a wider java
    numeric type (one this type widens into losslessly) makes it the wider type's operation."""
    widen = []
    if numeric:
        rt = cve_type(e, a(e, "reference"))
        widen = [
            e.if_only(
                tm.and_b(
                    e,
                    tm.and_b(e, e.not_(is_equal(e, xx(e), outer(e), rt)), e.not_(is_const(e, xx(e), rt))),
                    tm.and_b(
                        e,
                        e.not_(tm.type_can_cast_from(e, xx(e), loc(e), outer(e), rt)),
                        tm.and_b(
                            e, has(e, xx(e), rt, "vtype_m"), tm.type_can_cast_from(e, xx(e), loc(e), rt, outer(e))
                        ),
                    ),
                ),
                ret_m(
                    e,
                    tm.bim(
                        e,
                        op_iface(e, op_),
                        op_,
                        lookup_v(e, xx(e), rt, op_iface(e, op_)),
                        e.rec(
                            p("xx", xx(e)), p("loc", loc(e)), p("base", a(e, "base")), p("reference", a(e, "reference"))
                        ),
                    ),
                ),
            )
        ]
    x.append(
        e.impl_interface(
            e.v(obj),
            op_iface(e, op_),
            p(
                op_,
                body(
                    e,
                    *widen,
                    *tm.deferred_m(
                        e,
                        cve_t(e),
                        ("o1", cast_value(e, xx(e), loc(e), outer(e), a(e, "base"))),
                        ("o2", cast_value(e, xx(e), loc(e), outer(e), a(e, "reference"))),
                    ),
                    e.let("mod", xmod(e)),
                    e.let("out", insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, e.v("o1"))),
                    append_code(e, e.v("out"), cve_code(e, e.v("o2"))),
                    e.let("__rl", fresh_local(e, e.v("mod"), rty)),
                    load(e, e.v("out"), e.v("o1")),
                    load(e, e.v("out"), e.v("o2")),
                    *emit(e.v("out")),
                    store_into(e, e.v("out"), e.v("__rl"), rty),
                    e.ret(
                        ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), rty, j.src("local", index=e.v("__rl")), True))
                    ),
                ),
            ),
        )
    )


def _unop(e, x, j, obj, op_, rty, emit):
    x.append(
        e.impl_interface(
            e.v(obj),
            op_iface(e, op_),
            p(
                op_,
                body(
                    e,
                    *tm.deferred_m(e, cve_t(e), ("o1", cast_value(e, xx(e), loc(e), outer(e), a(e, "base")))),
                    e.let("mod", xmod(e)),
                    e.let("out", insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, e.v("o1"))),
                    e.let("__rl", fresh_local(e, e.v("mod"), rty)),
                    load(e, e.v("out"), e.v("o1")),
                    *emit(e.v("out")),
                    store_into(e, e.v("out"), e.v("__rl"), rty),
                    e.ret(
                        ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), rty, j.src("local", index=e.v("__rl")), True))
                    ),
                ),
            ),
        )
    )


def _bool_of_jump(e, j, out, jump_name):
    """Instructions turning a comparison into a bool on the stack: `jump_name` (taken: true) over the operands on
    the stack."""
    return [
        e.let("__lt", e.call_m(e.v("mod"), "label_fresh", e.tup())),
        e.let("__le", e.call_m(e.v("mod"), "label_fresh", e.tup())),
        tm.push(e, out, j.jump(jump_name, e.v("__lt"))),
        tm.push(e, out, j.op("iconst_0")),
        tm.push(e, out, j.jump("goto", e.v("__le"))),
        tm.push(e, out, j.mark(e.v("__lt"))),
        tm.push(e, out, j.op("iconst_1")),
        tm.push(e, out, j.mark(e.v("__le"))),
    ]


def _num_literal(e, j, obj, sort):
    """A constant converted to the numeric type `obj`: its literal source, range-checked."""
    d = e.v("d")
    if sort == SORT_INT:
        lo, hi = RANGES[obj]
        return e.seq(
            e.let("d", _const_double(e, a(e, "cv"))),
            e.let("l", e.call_m(d, "trunc", e.mb.types_long())),
            e.if_only(
                e.not_(e.eq(e.call_m(e.v("l"), "to_float", e.types_double()), d)),
                ret_m(e, err_cve(e, loc(e), "java: an integer constant must be integral")),
            ),
            e.if_only(
                or_b(
                    e,
                    e.mb.operator_lt(e.v("l"), e.mb.as_(e.n(lo), e.mb.types_long())),
                    e.mb.operator_gt(e.v("l"), e.mb.as_(e.n(hi), e.mb.types_long())),
                ),
                ret_m(e, err_cve(e, loc(e), "java: the constant does not fit in " + obj[3:])),
            ),
            ret_m(
                e,
                ok_cve(
                    e,
                    cv_of_val(
                        e,
                        cve_code(e, a(e, "cv")),
                        outer(e),
                        j.src("cint", v=e.call_m(e.v("l"), "wrap", e.mb.types_int())),
                    ),
                ),
            ),
        )
    if sort == SORT_LONG:
        # an integer constant's own text (exact: a double holds integers only to 2^53); any other an integral double
        return e.seq(
            e.let("d", _const_double(e, a(e, "cv"))),
            e.let("l", e.call_m(d, "trunc", e.mb.types_long())),
            e.let(
                "exact",
                e.mb.as_(
                    e.call(
                        e.eval_builtin("str_to_long"),
                        e.call(
                            e.eval_builtin("const_numeric_to_str"),
                            e.rec(p("xx", xx(e)), p("value", cve_value(e, a(e, "cv")))),
                        ),
                    ),
                    e.call(e.mb.types_option(), e.mb.types_long()),
                ),
            ),
            e.if_only(
                tm.and_b(
                    e,
                    e.not_(e.fld(e.v("exact"), "is_some")),
                    e.not_(e.eq(e.call_m(e.v("l"), "to_float", e.types_double()), d)),
                ),
                ret_m(e, err_cve(e, loc(e), "java: a long constant must be an integer in the 64-bit range")),
            ),
            ret_m(
                e,
                ok_cve(
                    e,
                    cv_of_val(
                        e,
                        cve_code(e, a(e, "cv")),
                        outer(e),
                        j.src(
                            "clong", v=e.match_of(e.v("exact"), "__x", None, p("some", e.v("__x")), p("none", e.v("l")))
                        ),
                    ),
                ),
            ),
        )
    if sort == SORT_FLOAT:
        return e.seq(
            e.let("d", _const_double(e, a(e, "cv"))),
            ret_m(
                e,
                ok_cve(
                    e,
                    cv_of_val(
                        e,
                        cve_code(e, a(e, "cv")),
                        outer(e),
                        j.src(
                            "cfloat",
                            bits=e.call_m(
                                e.call(e.eval_builtin("float_to_bits"), e.call_m(d, "to_float", e.types_float())),
                                "wrap",
                                j.ui,
                            ),
                        ),
                    ),
                ),
            ),
        )
    return e.seq(
        e.let("d", _const_double(e, a(e, "cv"))),
        ret_m(
            e,
            ok_cve(
                e,
                cv_of_val(
                    e,
                    cve_code(e, a(e, "cv")),
                    outer(e),
                    j.src("cdouble", bits=e.call_m(e.call(e.eval_builtin("double_to_bits"), d), "wrap", j.ul)),
                ),
            ),
        ),
    )


def _const_double(e, cv):
    return e.call(e.eval_builtin("const_numeric_to_double"), e.rec(p("xx", xx(e)), p("value", cve_value(e, cv))))


def numeric_types(e, x, j):
    """The six numeric types with their operators, casts and conversion methods."""
    conv_methods(e, x, j)
    for obj, desc, marker, sort, jdesc, cat in NUMERIC:
        widen = WIDEN[obj]
        bins = BIN_OPS + (BIT_OPS if cat == "int" else [])
        unaries = ["neg"] + (["bit_not"] if cat == "int" else [])
        can_from = or_b(e, is_equal(e, xx(e), outer(e), src_type(e)), is_const(e, xx(e), src_type(e)))
        for m in widen:
            can_from = or_b(e, can_from, has(e, xx(e), src_type(e), m))
        # the cast: itself, a constant's literal, or a narrower java value widened
        widen_arms = []
        for m, conv in widen.items():
            stmts = [
                e.let("mod", xmod(e)),
                e.let("out", insts_new(e)),
                append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
                e.let("__rl", fresh_local(e, e.v("mod"), outer(e))),
                load(e, e.v("out"), a(e, "cv")),
            ]
            if conv is not None:
                stmts.append(tm.push(e, e.v("out"), j.op(conv)))
            stmts += [
                store_into(e, e.v("out"), e.v("__rl"), outer(e)),
                ret_m(
                    e,
                    ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), outer(e), j.src("local", index=e.v("__rl")), True)),
                ),
            ]
            widen_arms.append(e.if_only(has(e, xx(e), cve_type(e, a(e, "cv")), m), e.seq(*stmts)))
        _java_type(
            e,
            x,
            j,
            obj,
            e.s(desc),
            marker,
            sort,
            e.s(jdesc),
            [asp_id(e, "field")] + [op_id(e, o) for o in bins + list(CMP_OPS) + unaries],
            body(e, e.ret(can_from)),
            body(
                e,
                e.if_only(is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))), ret_m(e, ok_cve(e, a(e, "cv")))),
                *widen_arms,
                _num_literal(e, j, obj, sort),
            ),
            body(e, e.ret(has(e, xx(e), a(e, "other"), marker))),
        )
        prefix = PREFIX[sort]
        narrow = [j.op(NARROW[obj])] if obj in NARROW else []

        def arith(jop, long_shift):
            """The operation's instructions: a long shift takes an int count; a byte or short narrows its result."""

            def emit(out):
                pre = [tm.push(e, out, j.op("l2i"))] if long_shift else []
                return pre + [tm.push(e, out, j.op(jop))] + [tm.push(e, out, n_) for n_ in narrow]

            return emit

        def compare(cond, cmp):
            def emit(out):
                pre = [] if cmp is None else [tm.push(e, out, j.op(cmp))]
                return pre + _bool_of_jump(e, j, out, ("if_icmp" if cmp is None else "if") + cond)

            return emit

        for o in bins:
            jop = prefix + JVM_OP.get(o, o)
            _binop(
                e, x, j, obj, o, outer(e), arith(jop, sort == SORT_LONG and o in ("shl", "shr", "ushr")), numeric=True
            )
        _unop(
            e,
            x,
            j,
            obj,
            "neg",
            outer(e),
            lambda out: [tm.push(e, out, j.op(prefix + "neg"))] + [tm.push(e, out, n_) for n_ in narrow],
        )
        if cat == "int":
            if sort == SORT_LONG:
                _unop(
                    e,
                    x,
                    j,
                    obj,
                    "bit_not",
                    outer(e),
                    lambda out: [
                        tm.push(e, out, j.insn("push_long", v=e.mb.as_(e.n(-1), e.mb.types_long()))),
                        tm.push(e, out, j.op("lxor")),
                    ],
                )
            else:
                _unop(
                    e,
                    x,
                    j,
                    obj,
                    "bit_not",
                    outer(e),
                    lambda out: [tm.push(e, out, j.op("iconst_m1")), tm.push(e, out, j.op("ixor"))]
                    + [tm.push(e, out, n_) for n_ in narrow],
                )
        for o, cond in CMP_OPS.items():
            cmp = None if sort == SORT_INT else CMP_INSN[sort][1 if o in ("lt", "le") else 0]
            _binop(e, x, j, obj, o, bool_t(e), compare(cond, cmp), numeric=True)
        convs = ["wrap", "to_float"] if cat == "int" else ["to_float", "trunc"]
        tm.method_fields(e, x, obj, [(m, "vconv_" + m) for m in convs])


# conversion instructions between sorts: (from sort, to sort) -> opcode (None: nothing)
CONV = {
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


def conv_methods(e, x, j):
    """`wrap(T)` (integer to integer), `to_float(T)` (to a float type), `trunc(T)` (a float to an integer) as bound
    methods; the conversion instruction follows the sorts, a narrowing to byte or short adds `i2b`/`i2s`."""
    rc = e.v("rc")

    def converted():
        narrow_to = e.mb.as_(
            e.call_m(e.lower(e.v("vconv_table")), "get", e.cat(e.s("n:"), acc(e, xx(e), e.v("to"), "vtype_m", "desc"))),
            e.mb.types_int(),
        )
        return [
            e.let("mod", xmod(e)),
            e.let("out", insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, rc)),
            e.let("__rl", fresh_local(e, e.v("mod"), e.v("to"))),
            load(e, e.v("out"), rc),
            e.let(
                "__conv",
                e.mb.as_(
                    e.call_m(
                        e.lower(e.v("vconv_table")),
                        "get",
                        e.cat(
                            e.to_str(acc(e, xx(e), cve_type(e, rc), "vtype_m", "sort")),
                            e.s(":"),
                            e.to_str(acc(e, xx(e), e.v("to"), "vtype_m", "sort")),
                        ),
                    ),
                    e.mb.types_int(),
                ),
            ),
            e.if_only(
                e.mb.operator_ge(e.v("__conv"), e.int_of(0)), tm.push(e, e.v("out"), j.insn("op", opcode=e.v("__conv")))
            ),
            e.if_only(e.mb.operator_ge(narrow_to, e.int_of(0)), tm.push(e, e.v("out"), j.insn("op", opcode=narrow_to))),
            store_into(e, e.v("out"), e.v("__rl"), e.v("to")),
            e.ret(ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), e.v("to"), j.src("local", index=e.v("__rl")), True))),
        ]

    def conversion(op_, from_cat, to_cat):
        obj = "vconv_" + op_
        tm.method_type(e, x, obj, "java conversion " + op_)
        x.append(
            e.impl_interface(
                e.v(obj),
                asp_iface(e, "function"),
                p(
                    "call",
                    body(
                        e,
                        *tm.const_type_arg(e, "java conversion", a(e, "argument"), "to"),
                        e.if_only(
                            e.not_(_is_cat(e, e.v("to"), to_cat)),
                            ret_m(
                                e,
                                err_cve(
                                    e,
                                    loc(e),
                                    e.cat(
                                        e.s("java: " + op_ + " converts to " + to_cat + " types, not "),
                                        ty_desc(e, e.v("to")),
                                    ),
                                ),
                            ),
                        ),
                        e.let("rc", tm.cv_of(e, cve_code(e, a(e, "function")), cve_value(e, tm.recv_of(e)))),
                        e.if_only(
                            e.not_(_is_cat(e, cve_type(e, rc), from_cat)),
                            ret_m(
                                e,
                                err_cve(
                                    e,
                                    loc(e),
                                    e.cat(
                                        e.s("java: " + op_ + " converts " + from_cat + " values, not "),
                                        ty_desc(e, cve_type(e, rc)),
                                    ),
                                ),
                            ),
                        ),
                        *converted(),
                    ),
                ),
                p("exception_type", e.option_type_lowered_none()),
            )
        )

    conversion("wrap", "int", "int")
    conversion("to_float", "any", "float")
    conversion("trunc", "float", "int")


def _is_cat(e, typ, cat):
    """Whether the java type `typ` is of the numeric category `cat` ("int", "float", "any")."""
    markers = [m for _, _, m, _, _, c in NUMERIC if cat == "any" or c == cat]
    out = has(e, xx(e), typ, markers[0])
    for m in markers[1:]:
        out = or_b(e, out, has(e, xx(e), typ, m))
    return out


def conv_table(e, x):
    """`vconv_table`: a map of the conversion opcodes by "<from sort>:<to sort>" (-1: none) and of the narrowing
    opcodes by "n:<descriptor>" (-1: none)."""
    box = e.mb.types_int_box()
    entries = []
    for (fs, ts), name in CONV.items():
        entries.append(p(f"{fs}:{ts}", e.mb.as_(e.int_of(-1 if name is None else OP[name]), box)))
    for d in ["I", "J", "F", "D", "Z"]:
        entries.append(p("n:" + d, e.mb.as_(e.int_of(-1), box)))
    entries.append(p("n:B", e.mb.as_(e.int_of(OP["i2b"]), box)))
    entries.append(p("n:S", e.mb.as_(e.int_of(OP["i2s"]), box)))
    entries.append(p("n:C", e.mb.as_(e.int_of(OP["i2c"]), box)))
    x.append(e.let("vconv_table", e.map_new(e.mb.types_string(), box, *entries)))


def scalar_types(e, x, j):
    """`bool`, `string`, `void`."""
    _java_type(
        e,
        x,
        j,
        "vt_bool",
        e.s("bool"),
        "vbool_m",
        SORT_INT,
        e.s("Z"),
        [op_id(e, o) for o in ["and", "or", "xor", "eq", "ne", "bit_not"]],
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), src_type(e)),
                    has_b(e, xx(e), src_type(e), e.eval_builtin("aspect_bool_const")),
                )
            ),
        ),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.ret(
                ok_cve(
                    e,
                    cv_of_val(
                        e,
                        cve_code(e, a(e, "cv")),
                        outer(e),
                        j.src(
                            "cint",
                            v=e.if_else(
                                tm.bim(
                                    e,
                                    e.eval_builtin("aspect_bool_const"),
                                    "get",
                                    lookup_v(e, xx(e), e.v("st"), e.eval_builtin("aspect_bool_const")),
                                    cve_value(e, a(e, "cv")),
                                ),
                                e.int_of(1),
                                e.int_of(0),
                            ),
                        ),
                    ),
                )
            ),
        ),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "vbool_m"))),
    )
    _short_impl(e, x, j, "and", "ifeq")
    _short_impl(e, x, j, "or", "ifne")
    _binop(e, x, j, "vt_bool", "xor", outer(e), lambda out: [tm.push(e, out, j.op("ixor"))])
    _binop(e, x, j, "vt_bool", "eq", outer(e), lambda out: _bool_of_jump(e, j, out, "if_icmpeq"))
    _binop(e, x, j, "vt_bool", "ne", outer(e), lambda out: _bool_of_jump(e, j, out, "if_icmpne"))
    _unop(
        e,
        x,
        j,
        "vt_bool",
        "bit_not",
        outer(e),
        lambda out: [tm.push(e, out, j.op("iconst_1")), tm.push(e, out, j.op("ixor"))],
    )

    _java_type(
        e,
        x,
        j,
        "vt_string",
        e.s("string"),
        "vstring_m",
        SORT_REF,
        e.s("Ljava/lang/String;"),
        [op_id(e, "add"), asp_id(e, "field")] + [op_id(e, o) for o in CMP_OPS],
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), src_type(e)),
                    has_b(e, xx(e), src_type(e), e.mb.eval_aspect_string_const()),
                )
            ),
        ),
        body(
            e,
            e.let("st", cve_type(e, a(e, "cv"))),
            e.if_only(is_equal(e, xx(e), outer(e), e.v("st")), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.ret(
                ok_cve(
                    e,
                    cv_of_val(
                        e,
                        cve_code(e, a(e, "cv")),
                        outer(e),
                        j.src("cstr", v=hf_rec(e, "h_const_str", p("xx", xx(e)), p("cv", a(e, "cv")))),
                    ),
                )
            ),
        ),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "vstring_m"))),
    )
    STRING = e.s("java/lang/String")
    _binop(
        e,
        x,
        j,
        "vt_string",
        "add",
        outer(e),
        lambda out: [
            tm.push(
                e, out, j.invoke("invokevirtual", STRING, e.s("concat"), e.s("(Ljava/lang/String;)Ljava/lang/String;"))
            )
        ],
    )
    _binop(
        e,
        x,
        j,
        "vt_string",
        "eq",
        bool_t(e),
        lambda out: [tm.push(e, out, j.invoke("invokevirtual", STRING, e.s("equals"), e.s("(Ljava/lang/Object;)Z")))],
    )
    _binop(
        e,
        x,
        j,
        "vt_string",
        "ne",
        bool_t(e),
        lambda out: [
            tm.push(e, out, j.invoke("invokevirtual", STRING, e.s("equals"), e.s("(Ljava/lang/Object;)Z"))),
            tm.push(e, out, j.op("iconst_1")),
            tm.push(e, out, j.op("ixor")),
        ],
    )
    for o in ["lt", "le", "gt", "ge"]:
        _binop(
            e,
            x,
            j,
            "vt_string",
            o,
            bool_t(e),
            lambda out, o=o: [
                tm.push(e, out, j.invoke("invokevirtual", STRING, e.s("compareTo"), e.s("(Ljava/lang/String;)I")))
            ]
            + _bool_of_jump(e, j, out, "if" + o),
        )
    x.append(
        e.impl_interface(
            e.v("vt_string"),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    e.let("v__r", cast_value(e, xx(e), loc(e), outer(e), a(e, "value"))),
                    e.if_only(
                        e.not_(tm.key_eq(e, a(e, "key"), "length")),
                        ret_m(e, err_cve(e, loc(e), "java: a string's only field is length")),
                    ),
                    e.let("v", tm.unwrap_cve_m(e, e.v("v__r"))),
                    e.let("mod", xmod(e)),
                    e.let("out", insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    e.let("it", tm.mk_arg(e, "vt_int", e.tup())),
                    e.let("__rl", fresh_local(e, e.v("mod"), e.v("it"))),
                    load(e, e.v("out"), e.v("v")),
                    tm.push(e, e.v("out"), j.invoke("invokevirtual", STRING, e.s("length"), e.s("()I"))),
                    store_into(e, e.v("out"), e.v("__rl"), e.v("it")),
                    e.ret(
                        ok_cve(
                            e, cv_of_val(e, code_of(e, e.v("out")), e.v("it"), j.src("local", index=e.v("__rl")), True)
                        )
                    ),
                ),
            ),
        )
    )
    # `unit`: the one value `()`, an int 0 (a tagged union's variant without a payload takes it)
    empty_tuple = body(
        e,
        e.let("__tt", tm.tuple_types(e, xx(e), src_type(e))),
        e.if_only(e.not_(e.fld(e.v("__tt"), "is_some")), ret_m(e, dfalse(e))),
        e.ret(e.eq(e.fld(e.fld(e.v("__tt"), "value"), "len"), e.int_of(0))),
    )
    _java_type(
        e,
        x,
        j,
        "vt_unit",
        e.s("unit"),
        "vunitt_m",
        SORT_INT,
        e.s("I"),
        [op_id(e, "eq"), op_id(e, "ne")],
        body(e, e.ret(or_b(e, is_equal(e, xx(e), outer(e), src_type(e)), empty_tuple))),
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.ret(ok_cve(e, cv_of_val(e, cve_code(e, a(e, "cv")), outer(e), j.src("cint", v=e.int_of(0))))),
        ),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "vunitt_m"))),
    )
    _binop(e, x, j, "vt_unit", "eq", bool_t(e), lambda out: _bool_of_jump(e, j, out, "if_icmpeq"))
    _binop(e, x, j, "vt_unit", "ne", bool_t(e), lambda out: _bool_of_jump(e, j, out, "if_icmpne"))
    self_type(
        e,
        x,
        "vt_void",
        e.s("void"),
        e.aspect_dispatch(lv(e, "vvoid_m_id"), lv(e, "vtype_m_id")),
        e.mb.as_(e.b(False), tm.bool_t(e)),
        cast_to_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "vvoid_m"))),
    )
    x.append(e.impl_interface(e.v("vt_void"), t(e, "vvoid_m")))
    x.append(
        e.impl_interface(
            e.v("vt_void"), t(e, "vtype_m"), p("desc", e.s("V")), p("sort", j.n(SORT_VOID)), p("base", outer(e))
        )
    )


def _short_impl(e, x, j, op_, skip_jump):
    """Short-circuiting `and`/`or`: the left operand decides (`skip_jump` taken: the result is the left operand's
    value), else the right operand's code runs and its value is the result."""
    x.append(
        e.impl_interface(
            e.v("vt_bool"),
            op_iface(e, op_),
            p(
                op_,
                body(
                    e,
                    *tm.deferred_m(
                        e,
                        cve_t(e),
                        ("o1", cast_value(e, xx(e), loc(e), outer(e), a(e, "base"))),
                        ("o2", cast_value(e, xx(e), loc(e), outer(e), a(e, "reference"))),
                    ),
                    e.let("mod", xmod(e)),
                    e.let("out", insts_new(e)),
                    e.let("__rl", fresh_local(e, e.v("mod"), outer(e))),
                    e.let("__ls", e.call_m(e.v("mod"), "label_fresh", e.tup())),
                    append_code(e, e.v("out"), cve_code(e, e.v("o1"))),
                    load(e, e.v("out"), e.v("o1")),
                    store_into(e, e.v("out"), e.v("__rl"), outer(e)),
                    tm.push(e, e.v("out"), j.local("iload", e.v("__rl"))),
                    tm.push(e, e.v("out"), j.jump(skip_jump, e.v("__ls"))),
                    append_code(e, e.v("out"), cve_code(e, e.v("o2"))),
                    load(e, e.v("out"), e.v("o2")),
                    store_into(e, e.v("out"), e.v("__rl"), outer(e)),
                    tm.push(e, e.v("out"), j.mark(e.v("__ls"))),
                    e.ret(
                        ok_cve(
                            e, cv_of_val(e, code_of(e, e.v("out")), outer(e), j.src("local", index=e.v("__rl")), True)
                        )
                    ),
                ),
            ),
        )
    )


# --- the function type ---


def fn_type(e, x, j):
    """`fn{params, ret[, throws]}`: a function type; its values are `MethodHandle`s (`mdesc`: the method
    descriptor). A call of a value whose source is a function symbol is `invokestatic` of its holder's method, of a
    JDK static method `invokestatic` of it, of any other value `MethodHandle.invokeExact`."""
    marker = "vfn_m"
    _java_type(
        e,
        x,
        j,
        "vt_fn",
        e.seq(
            e.let("__ds", e.list_new(e.mb.types_string())),
            e.foreach(in_(e, "params"), "__p", tm.push(e, e.v("__ds"), ty_desc(e, e.v("__p")))),
            e.ret(e.cat(e.s("fn("), e.join(e.v("__ds"), ", "), e.s(") -> "), ty_desc(e, in_(e, "ret")))),
        ),
        marker,
        SORT_REF,
        e.s(HANDLE_DESC),
        [asp_id(e, "function")],
        body(e, e.ret(is_equal(e, xx(e), outer(e), src_type(e)))),
        body(e, e.ret(ok_cve(e, a(e, "cv")))),
        body(
            e,
            e.if_only(e.not_(has(e, xx(e), a(e, "other"), marker)), ret_m(e, dfalse(e))),
            e.if_only(
                e.not_(is_equal(e, xx(e), in_(e, "ret"), acc(e, xx(e), a(e, "other"), marker, "ret"))),
                ret_m(e, dfalse(e)),
            ),
            e.if_only(
                e.not_(_same_opt_type(e, in_(e, "throws"), acc(e, xx(e), a(e, "other"), marker, "throws"))),
                ret_m(e, dfalse(e)),
            ),
            e.ret(_same_types(e, in_(e, "params"), acc(e, xx(e), a(e, "other"), marker, "params"))),
        ),
        [
            ("params", in_(e, "params")),
            ("ret", in_(e, "ret")),
            ("throws", in_(e, "throws")),
            ("mdesc", in_(e, "mdesc")),
        ],
    )
    # the call: the callee converted to this type, its handle loaded unless it is a symbol, the arguments loaded in
    # order, then the invocation
    tm.fn_call_impl(
        e,
        x,
        "vt_fn",
        in_(e, "params"),
        in_(e, "ret"),
        [
            tm.part_opt(
                e,
                "__aec",
                "f",
                cve_t(e),
                lambda fail: [
                    e.let("f", tm.unwrap_or(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "function")), fail)),
                    append_code(e, e.v("out"), cve_code(e, e.v("f"))),
                ],
            )
        ],
        False,
        insts_new=lambda: insts_new(e),
        append_code=lambda out, code: append_code(e, out, code),
        code_of=lambda insts: code_of(e, insts),
        xmod=lambda: xmod(e),
        val_t=cve_t(e),
        val_of=lambda cv: cv,
        operand=lambda xx_, loc_, mod_, ty_, cv: tm.must_ok(e, cast_value(e, xx_, loc_, ty_, cv)),
        varargs=None,
        is_void=lambda ty_: has(e, xx(e), ty_, "vvoid_m"),
        call_void=lambda: [_call_insns(e, j, in_(e, "ret"))],
        call_valued=lambda: (
            [
                e.let("__rl", fresh_local(e, xmod(e), in_(e, "ret"))),
                _call_insns(e, j, in_(e, "ret")),
                store_into(e, e.v("out"), e.v("__rl"), in_(e, "ret")),
            ],
            vval(e, in_(e, "ret"), j.src("local", index=e.v("__rl")), True),
        ),
        exception_type=in_(e, "throws"),
        callee_bind=[tm.part_value(e, "f")],
    )


def _call_insns(e, j, ret):
    """The callee `f`'s handle loaded first unless its source is a symbol or a JDK static method, the loads of the
    arguments (`args`, code values), then `call_fn` (a symbol), `invokestatic` (a static method) or
    `MethodHandle.invokeExact` with the method descriptor."""
    sy = e.v("__sy")
    return e.seq(
        e.let("__fs", e.call_m(vv(e, e.v("f")), "src", e.tup())),
        e.let("__md", mdesc_of(e, xx(e), cve_type(e, e.v("f")))),
        e.let("__direct", j.match(e.v("__fs"), "__sy", [("sym", j.L.true()), ("smethod", j.L.true())], j.L.false())),
        e.if_only(e.not_(e.v("__direct")), load(e, e.v("out"), e.v("f"))),
        e.foreach(e.v("args"), "__ac", load(e, e.v("out"), e.v("__ac"))),
        j.match(
            e.v("__fs"),
            "__sy",
            [
                ("sym", tm.push(e, e.v("out"), j.insn("call_fn", sym=e.fld(sy, "name"), desc=e.v("__md")))),
                (
                    "smethod",
                    tm.push(
                        e,
                        e.v("out"),
                        j.invoke("invokestatic", e.fld(sy, "owner"), e.fld(sy, "name"), e.v("__md"), e.fld(sy, "itf")),
                    ),
                ),
            ],
            tm.push(e, e.v("out"), j.invoke("invokevirtual", e.s(METHOD_HANDLE), e.s("invokeExact"), e.v("__md"))),
        ),
    )


def _same_types(e, xs, ys):
    return e.mb.labeled(
        "__st",
        e.seq(
            e.if_only(e.not_(e.eq(e.fld(xs, "len"), e.fld(ys, "len"))), e.mb.return_to("__st", dfalse(e))),
            tm.zip_lists(
                e,
                xs,
                ys,
                "__sa",
                "__sb",
                ty(e),
                e.if_only(e.not_(is_equal(e, xx(e), e.v("__sa"), e.v("__sb"))), e.mb.return_to("__st", dfalse(e))),
            ),
            e.mb.return_to("__st", e.not_(dfalse(e))),
        ),
    )


def _same_opt_type(e, xo, yo):
    return e.match_of(
        xo,
        "__xa",
        None,
        p("none", e.not_(e.fld(yo, "is_some"))),
        p(
            "some",
            e.match_of(yo, "__ya", None, p("none", dfalse(e)), p("some", is_equal(e, xx(e), e.v("__xa"), e.v("__ya")))),
        ),
    )


def empty_callable(e, x, obj, marker, desc, is_equal_, fields, call):
    """A callable type whose value is empty (a const function yields its lowering wrapper)."""
    self_type(
        e,
        x,
        obj,
        desc,
        e.aspect_dispatch(lv(e, marker + "_id"), asp_id(e, "function"), asp_id(e, "bind")),
        tm.no_cast_from(e),
        tm.cast_from_panic(e),
        no_cast_to(e),
        cast_to_panic(e),
        is_equal_,
    )
    x.append(e.impl_interface(e.v(obj), t(e, marker), *[p(k, v) for k, v in fields]))
    x.append(e.impl_interface(e.v(obj), e.mb.eval_aspect_bind(), p("bind", tm.bind_empty(e, "vebinding"))))
    x.append(
        e.impl_interface(
            e.v(obj), asp_iface(e, "function"), p("call", call), p("exception_type", e.option_type_lowered_none())
        )
    )


def _ref_value(e, label, cv):
    """Statements binding `v` to the code value `cv`, a java value of a reference type (the error otherwise)."""
    return [
        e.let("v", cv),
        e.if_only(
            e.not_(
                tm.and_b(
                    e,
                    has(e, xx(e), cve_type(e, e.v("v")), "vtype_m"),
                    e.eq(sort_of(e, xx(e), cve_type(e, e.v("v"))), e.int_of(SORT_REF)),
                )
            ),
            ret_m(
                e,
                err_cve(
                    e,
                    loc(e),
                    e.cat(e.s(label + " takes a java reference value, not "), ty_desc(e, cve_type(e, e.v("v")))),
                ),
            ),
        ),
    ]


def _array_at_type(e, x, j):
    """`a.at(i)` on a java array: the bound method, its call the element (a place over the array's and the index's
    locals)."""
    tm.method_type(e, x, "vt_array_at", "java array at", fields=(p("elem", ty(e)), p("desc", str_t(e))))
    x.append(
        e.impl_interface(
            e.v("vt_array_at"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let("v", tm.cv_of(e, cve_code(e, a(e, "function")), cve_value(e, tm.recv_of(e)))),
                    e.let("i", tm.unwrap_cve_m(e, cast_value(e, xx(e), loc(e), int_jt(e), a(e, "argument")))),
                    e.let("mod", xmod(e)),
                    e.let("out", insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    append_code(e, e.v("out"), cve_code(e, e.v("i"))),
                    *ensure_local(e, j, e.v("out"), e.v("mod"), e.v("v"), cve_type(e, e.v("v")), "__al"),
                    *ensure_local(e, j, e.v("out"), e.v("mod"), e.v("i"), int_jt(e), "__il"),
                    e.ret(
                        ok_cve(
                            e,
                            cv_of_val(
                                e,
                                code_of(e, e.v("out")),
                                in_(e, "elem"),
                                j.src("elem", arr=e.v("__al"), index=e.v("__il"), desc=in_(e, "desc")),
                                False,
                                True,
                            ),
                        )
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def str_t(e):
    return e.mb.types_string()


def array_type(e, x, j):
    """`array{elem}`: a JVM array of `elem` (`desc` the element's descriptor): `a.length`, `a.at(i)` (a place); a
    tuple whose elements convert to `elem` converts to an array literal. `array_new{elem}(len)` makes one; `is{ty}(v)`
    tests a reference's class, `cast{ty}(v)` casts it."""
    elem = in_(e, "elem")
    _array_at_type(e, x, j)
    _java_type(
        e,
        x,
        j,
        "vt_array",
        e.cat(e.s("java.array("), ty_desc(e, elem), e.s(")")),
        "varray_m",
        SORT_REF,
        e.cat(e.s("["), in_(e, "desc")),
        [asp_id(e, "field")],
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), src_type(e)), ret_m(e, e.not_(dfalse(e)))),
            e.let("tk", tm.tuple_types(e, xx(e), src_type(e))),
            e.if_only(e.not_(e.fld(e.v("tk"), "is_some")), ret_m(e, dfalse(e))),
            e.foreach(
                e.fld(e.v("tk"), "value"),
                "et",
                e.if_only(e.not_(type_can_cast_from(e, xx(e), loc(e), elem, e.v("et"))), ret_m(e, dfalse(e))),
            ),
            e.ret(e.not_(dfalse(e))),
        ),
        body(
            e,
            e.if_only(is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))), ret_m(e, ok_cve(e, a(e, "cv")))),
            e.let("mod", xmod(e)),
            e.let("tp", tm.composite_parts(e, a(e, "cv"), "record")),
            e.let("tk", tm.tuple_types(e, xx(e), cve_type(e, a(e, "cv")))),
            count_let(e, "tn"),
            tm.count_loop(e, "tn", e.fld(e.v("tk"), "value")),
            e.let("out", insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, a(e, "cv"))),
            e.let("evs", e.list_new(cve_t(e))),
            # every element is converted before any failure leaves: the errors of all of them together
            *tm.parts_each(
                e,
                tm.fail_ret(e),
                "acf",
                lambda part: j.L.for_range(
                    "__ae",
                    "__ai",
                    e.fld(e.v("tn"), "v"),
                    part.block(
                        e.let(
                            "ev",
                            tm.unwrap_or(
                                e,
                                cast_value(
                                    e,
                                    xx(e),
                                    loc(e),
                                    elem,
                                    tm.unwrap_or(
                                        e, e.call_m(e.v("tp"), "get", tm.index_key(e, e.v("__ai"))), part.fail
                                    ),
                                ),
                                part.fail,
                            ),
                        ),
                        append_code(e, e.v("out"), cve_code(e, e.v("ev"))),
                        tm.push(e, e.v("evs"), e.v("ev")),
                    ),
                ),
            ),
            e.let("__rl", fresh_local(e, e.v("mod"), outer(e))),
            tm.push(e, e.v("out"), j.insn("push_int", v=e.fld(e.v("tn"), "v"))),
            tm.push(e, e.v("out"), hf(e, "h_array_new", in_(e, "desc"))),
            tm.push(e, e.v("out"), j.local("astore", e.v("__rl"))),
            count_let(e, "ei"),
            e.foreach(
                e.v("evs"),
                "ev",
                e.seq(
                    tm.push(e, e.v("out"), j.local("aload", e.v("__rl"))),
                    tm.push(e, e.v("out"), j.insn("push_int", v=e.fld(e.v("ei"), "v"))),
                    load(e, e.v("out"), e.v("ev")),
                    tm.push(e, e.v("out"), j.insn("op", opcode=hf(e, "h_astore_op", in_(e, "desc")))),
                    e.incr(e.fld(e.v("ei"), "v")),
                ),
            ),
            e.ret(ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), outer(e), j.src("local", index=e.v("__rl")), True))),
        ),
        body(
            e,
            e.ret(
                tm.and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "varray_m"),
                    is_equal(e, xx(e), elem, acc(e, xx(e), a(e, "other"), "varray_m", "elem")),
                )
            ),
        ),
        [("elem", elem)],
    )
    x.append(
        e.impl_interface(
            e.v("vt_array"),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    e.let("v", tm.unwrap_cve_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "value")))),
                    e.if_only(
                        tm.key_eq(e, a(e, "key"), "at"),
                        ret_m(
                            e,
                            ok_cve(
                                e,
                                tm.cv_of(
                                    e,
                                    cve_code(e, e.v("v")),
                                    e.call(
                                        e.eval_builtin("value_empty"),
                                        tm.mk(
                                            e,
                                            "vt_array_at",
                                            p("elem", elem),
                                            p("desc", in_(e, "desc")),
                                            p("recv", tm.cv_of(e, tm.code_none(e, loc(e)), cve_value(e, e.v("v")))),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.not_(tm.key_eq(e, a(e, "key"), "length")),
                        ret_m(e, err_cve(e, loc(e), "java: an array's fields are at and length")),
                    ),
                    e.let("mod", xmod(e)),
                    e.let("out", insts_new(e)),
                    append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                    e.let("it", int_jt(e)),
                    e.let("__rl", fresh_local(e, e.v("mod"), e.v("it"))),
                    load(e, e.v("out"), e.v("v")),
                    tm.push(e, e.v("out"), j.op("arraylength")),
                    store_into(e, e.v("out"), e.v("__rl"), e.v("it")),
                    e.ret(
                        ok_cve(
                            e, cv_of_val(e, code_of(e, e.v("out")), e.v("it"), j.src("local", index=e.v("__rl")), True)
                        )
                    ),
                ),
            ),
        )
    )
    empty_callable(
        e,
        x,
        "vt_array_new",
        "varraynew_m",
        e.cat(e.s("java.array_new("), ty_desc(e, elem), e.s(")")),
        body(
            e,
            e.ret(
                tm.and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "varraynew_m"),
                    is_equal(e, xx(e), elem, acc(e, xx(e), a(e, "other"), "varraynew_m", "elem")),
                )
            ),
        ),
        [("elem", elem)],
        body(
            e,
            e.let("n", tm.unwrap_cve_m(e, cast_value(e, xx(e), loc(e), int_jt(e), a(e, "argument")))),
            e.let("mod", xmod(e)),
            e.let("at", array_t(e, elem, in_(e, "desc"))),
            e.let("out", insts_new(e)),
            append_code(e, e.v("out"), cve_code(e, e.v("n"))),
            e.let("__rl", fresh_local(e, e.v("mod"), e.v("at"))),
            load(e, e.v("out"), e.v("n")),
            tm.push(e, e.v("out"), hf(e, "h_array_new", in_(e, "desc"))),
            tm.push(e, e.v("out"), j.local("astore", e.v("__rl"))),
            e.ret(ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), e.v("at"), j.src("local", index=e.v("__rl")), True))),
        ),
    )
    for obj, marker, label, op_, rty in [
        ("vt_is", "vis_m", "java.is", "instanceof", bool_t(e)),
        ("vt_cast", "vcast_m", "java.cast", "checkcast", in_(e, "ty")),
    ]:
        empty_callable(
            e,
            x,
            obj,
            marker,
            e.cat(e.s(label + "("), ty_desc(e, in_(e, "ty")), e.s(")")),
            body(
                e,
                e.ret(
                    tm.and_b(
                        e,
                        has(e, xx(e), a(e, "other"), marker),
                        is_equal(e, xx(e), in_(e, "ty"), acc(e, xx(e), a(e, "other"), marker, "ty")),
                    )
                ),
            ),
            [("ty", in_(e, "ty"))],
            body(
                e,
                *_ref_value(e, label, a(e, "argument")),
                e.let("mod", xmod(e)),
                e.if_only(
                    has(e, xx(e), in_(e, "ty"), "vobj_m"),
                    use_unit_opt(e, e.v("mod"), e.call_m(reinterpret(e, in_(e, "ty"), "vt_obj"), "unit", e.tup())),
                ),
                e.let("rt", rty),
                e.let("out", insts_new(e)),
                append_code(e, e.v("out"), cve_code(e, e.v("v"))),
                e.let("__rl", fresh_local(e, e.v("mod"), e.v("rt"))),
                load(e, e.v("out"), e.v("v")),
                tm.push(e, e.v("out"), j.type_op(op_, class_of(e, xx(e), in_(e, "ty")))),
                store_into(e, e.v("out"), e.v("__rl"), e.v("rt")),
                e.ret(
                    ok_cve(e, cv_of_val(e, code_of(e, e.v("out")), e.v("rt"), j.src("local", index=e.v("__rl")), True))
                ),
            ),
        )


def types_x(e, x, j):
    """All the value types, in the `x` stage."""
    conv_table(e, x)
    numeric_types(e, x, j)
    scalar_types(e, x, j)
    fn_type(e, x, j)
    array_type(e, x, j)
