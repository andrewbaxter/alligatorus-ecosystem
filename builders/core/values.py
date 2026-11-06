"""values.atz: interfaces every target's runtime value object implements, plus the value aspects target TYPES
implement so generic libraries (collections) can work with any element type.

Interfaces on values: `retag(type) -> value`, the same runtime value (same place or register) viewed as `type`;
`retag_slot(type) -> binding_slot`, a target's parameter slot viewed as a slot of `type`.

Aspects on types (looked up through the type's aspect dispatch):
- `size_i`: `size(xx) -> int`, the byte size of a stored value of the type, padded to its alignment (as C's sizeof).
- `align_i`: `align(xx) -> int`, the alignment of a stored value of the type.
- `hash_i`: `hash({xx, loc, cv}) -> eresult(cve)`, stages a 32-bit integer hash of the value `cv`.
- `eq_i`: `eq({xx, loc, a, b}) -> eresult(cve)`, stages the target's native comparison of two values (usable as an
  `if` condition).
- `zero_i`: `zero({xx, loc}) -> eresult(cve)`, stages the type's zero value (all bits clear: zero numbers, the null
  pointer, a tuple of zeros), the value a container holds where there is none yet.
- `leaves_i`: `leaves({xx, loc}) -> eresult(())`, asked by a target of a function body's result type when the value
  leaves the function; a borrow's type (destructor.atz's reference to a bound owned value, lifetimes.atz's borrows
  of one) refuses with the error naming what it was borrowed from: its origin is a local of that function, dropped
  as it returns.
- `plain_i`: `plain({xx, loc, cv}) -> eresult(cve)`, answered by the same types: the borrowed value as its plain under
  type, which a borrow refuses to convert to anywhere else (the plain value could outlive the borrow); the targets
  ask it for a host import's argument alone, the foreign call boundary where tracking ends.
- `mkind_i`: `method_kinds(()) -> {self: mself_t, result: mresult_t}`, answered by a bound method's type (a value
  whose data is its receiver): how the call borrows the receiver (`self`: `ms_shared`, `ms_mut`, or `ms_inherit`
  for an accessor whose result is a part of the receiver) and what it yields (`result`: `mr_value`, or `mr_borrow`
  for a part of the receiver, which keeps the receiver's provenance; destructor.atz checks calls through tracked
  references). The kinds are closed unions (`bkind_t` with `bk_ref`/`bk_mut` for borrows and uses, `mself_t`,
  `mresult_t`), read with `match`.
- `deref_i`: `pointee(()) -> type`, answered by a target's pointer types: the type a pointer's element place has
  (destructor.atz keeps a reference's provenance through a pointer to a borrow, as a container's `get` yields).
- `ident_i`: `ident(()) -> unique`, the identity of the type's kind. A type answers it for itself, never by
  delegating to a representation, so a wrapper (a handle, a read-only view) is told apart from the type it reads as:
  two types are equal only when their identities agree and the type accepts the other's parameters.

Host functions: `retag_value({xx, loc, cv, type}) -> cve`, the runtime value of `cv` viewed as `type`, the dynamic
target's values and the target libraries' value objects alike (a constant is a bug of the caller), and
`is_runtime_value({xx, loc, cv}) -> bool`, whether `cv` holds such a value.

Callables for use in target code: `hash(v)`, `eq((a, b))`, `size(type)` and `align(type)` (host integers) and
`zero(type)`; each errors when the type lacks the aspect. The aspect ids (`size_id`, `align_id`, `hash_id`, `eq_id`,
`zero_id`, `ident_id`, `leaves_id`, `plain_id`, `mkind_id`, `deref_id`) are exported for type dispatch tables.
"""

from ..eco_mb import p
from ..target_mb import (
    def_iface,
    fn_impl,
    fn_def,
    a,
    asp_iface,
    bim,
    body,
    const_fn,
    const_type_arg,
    cve_has,
    cve_t,
    cve_type,
    cve_value,
    err_cve,
    const_eval_in,
    int_t,
    loc,
    loc_t,
    lookup,
    ret_m,
    ty_desc,
    unique_t,
    unwrap_cve_m,
    xx,
    xx_t,
)

FILE = "values.atz"


def _eres_cve_t(e):
    return e.call(e.mb.types_eresult(), cve_t(e))


def _arg_cve(e, label):
    return [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), label + ": argument has no value")),
        ),
    ]


def _need(e, label, typ, iface, what):
    """Checks `typ` implements the aspect `iface` (the lookup is left in `ik`), else errors out of the const
    function."""
    return [
        e.let("ik", lookup(e, xx(e), typ, e.lower(e.fld(e.v(iface), "type")))),
        e.if_only(
            e.not_(e.fld(e.v("ik"), "is_some")),
            ret_m(
                e,
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s(label + ": type "), ty_desc(e, typ), e.s(" has no " + what)
                    ),
                ),
            ),
        ),
    ]


def _impl(e):
    """The implementation `_need` found (an interface value cannot be bound, so it is read where it is used)."""
    return e.fld(e.v("ik"), "value")


def module(e):
    top = []
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    # The closed kinds: how a borrow or a use takes its value (`bkind`: `ref` shared, `mut` mutable), how a bound
    # method takes its receiver (`mself`: `shared`, `mut`, or `inherit` for an accessor yielding a part of it) and
    # what it yields (`mresult`: a `value`, or a `borrow` of the receiver). Each is a union of empty variants, read
    # with `match`; its constructors take `()`.
    for union, variants in [
        ("bkind_u", [("bk_ref", "ref"), ("bk_mut", "mut")]),
        (
            "mself_u",
            [("ms_shared", "shared"), ("ms_mut", "mut"), ("ms_inherit", "inherit")],
        ),
        ("mresult_u", [("mr_value", "value"), ("mr_borrow", "borrow")]),
    ]:
        top.append(e.let(union, e.call_m0(e.v("d"), "union")))
        for name, tag in variants:
            top.append(
                e.let(
                    name,
                    e.call_m(
                        e.v(union),
                        "variant",
                        e.rec(p("tag", e.s(tag)), p("type_ref", e.rec())),
                    ),
                )
            )
    top.append(e.let("retag", e.call_m0(e.v("d"), "interface")))
    top.append(e.interface_impl(e.v("retag"), False))
    top.append(
        e.call_m(
            e.v("retag"),
            "func",
            e.rec(
                e.p("name", e.s("retag")),
                e.p("arg", e.mb.eval_type()),
                e.p("ret", e.option_type_some(e.mb.eval_value())),
            ),
        )
    )
    # The slot analog: a parameter slot of a target viewed as a slot of `type`, for a type that wraps another's
    # parameter binding.
    top.append(e.let("retag_slot", e.call_m0(e.v("d"), "interface")))
    top.append(e.interface_impl(e.v("retag_slot"), False))
    top.append(
        e.call_m(
            e.v("retag_slot"),
            "func",
            e.rec(
                e.p("name", e.s("retag_slot")),
                e.p("arg", e.mb.eval_type()),
                e.p("ret", e.option_type_some(e.mb.eval_binding_slot())),
            ),
        )
    )
    def_iface(e, top, "size_i", ("size", xx_t(e), int_t(e)), id_name="size_id")
    def_iface(e, top, "align_i", ("align", xx_t(e), int_t(e)), id_name="align_id")
    def_iface(
        e,
        top,
        "hash_i",
        (
            "hash",
            e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("cv", cve_t(e))),
            _eres_cve_t(e),
        ),
        id_name="hash_id",
    )
    def_iface(
        e,
        top,
        "eq_i",
        (
            "eq",
            e.rec(
                p("xx", xx_t(e)), p("loc", loc_t(e)), p("a", cve_t(e)), p("b", cve_t(e))
            ),
            _eres_cve_t(e),
        ),
        id_name="eq_id",
    )
    def_iface(
        e,
        top,
        "zero_i",
        ("zero", e.rec(p("xx", xx_t(e)), p("loc", loc_t(e))), _eres_cve_t(e)),
        id_name="zero_id",
    )
    def_iface(e, top, "ident_i", ("ident", e.tup(), unique_t(e)), id_name="ident_id")
    def_iface(
        e,
        top,
        "leaves_i",
        (
            "leaves",
            e.rec(p("xx", xx_t(e)), p("loc", loc_t(e))),
            e.call(e.mb.types_eresult(), e.tup()),
        ),
        id_name="leaves_id",
    )
    def_iface(
        e,
        top,
        "plain_i",
        (
            "plain",
            e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("cv", cve_t(e))),
            _eres_cve_t(e),
        ),
        id_name="plain_id",
    )
    def_iface(
        e, top, "deref_i", ("pointee", e.tup(), e.mb.eval_type()), id_name="deref_id"
    )
    def_iface(
        e,
        top,
        "mkind_i",
        (
            "method_kinds",
            e.tup(),
            e.rec(
                p("self", e.fld(e.v("mself_u"), "type")),
                p("result", e.fld(e.v("mresult_u"), "type")),
            ),
        ),
        id_name="mkind_id",
    )
    const_fn(
        e,
        top,
        "hash_b",
        "values.hash",
        body(
            e,
            *_arg_cve(e, "values.hash"),
            *_need(e, "values.hash", cve_type(e, e.v("argv")), "hash_i", "hash"),
            e.ret(
                bim(
                    e,
                    e.lower(e.fld(e.v("hash_i"), "type")),
                    "hash",
                    _impl(e),
                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("argv"))),
                )
            ),
        ),
    )
    const_fn(
        e,
        top,
        "eq_b",
        "values.eq",
        body(
            e,
            *_arg_cve(e, "values.eq"),
            e.let(
                "tk", lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "tuple"))
            ),
            e.if_only(
                e.not_(e.fld(e.v("tk"), "is_some")),
                ret_m(
                    e, err_cve(e, loc(e), "values.eq: argument must be a tuple (a, b)")
                ),
            ),
            e.let("parts", e.map_new(e.mb.types_string(), cve_t(e))),
            e.let("ni", e.rec(p("i", e.int_of(0)))),
            e.foreach(
                bim(
                    e,
                    asp_iface(e, "tuple"),
                    "take_elements",
                    e.fld(e.v("tk"), "value"),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("value", cve_value(e, e.v("argv"))),
                    ),
                ),
                "er",
                e.seq(
                    e.call_m(
                        e.v("parts"),
                        "put",
                        e.tup(
                            e.to_str(e.fld(e.v("ni"), "i")), unwrap_cve_m(e, e.v("er"))
                        ),
                    ),
                    e.incr(e.fld(e.v("ni"), "i")),
                ),
            ),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("ni"), "i"), e.int_of(2))),
                ret_m(
                    e,
                    err_cve(
                        e, loc(e), "values.eq: argument must be a tuple of two values"
                    ),
                ),
            ),
            e.let("av", e.call_m(e.v("parts"), "get", e.s("0"))),
            e.let("bv", e.call_m(e.v("parts"), "get", e.s("1"))),
            *_need(e, "values.eq", cve_type(e, e.v("av")), "eq_i", "eq"),
            e.ret(
                bim(
                    e,
                    e.lower(e.fld(e.v("eq_i"), "type")),
                    "eq",
                    _impl(e),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("a", e.v("av")),
                        p("b", e.v("bv")),
                    ),
                )
            ),
        ),
    )
    const_fn(
        e,
        top,
        "size_b",
        "values.size",
        body(
            e,
            *_arg_cve(e, "values.size"),
            *const_type_arg(e, "values.size", e.v("argv"), "st"),
            *_need(e, "values.size", e.v("st"), "size_i", "size"),
            e.let(
                "n",
                bim(e, e.lower(e.fld(e.v("size_i"), "type")), "size", _impl(e), xx(e)),
            ),
            e.ret(const_eval_in(e, xx(e), loc(e), e.stage(e.lower(e.v("n"))))),
        ),
    )
    const_fn(
        e,
        top,
        "align_b",
        "values.align",
        body(
            e,
            *_arg_cve(e, "values.align"),
            *const_type_arg(e, "values.align", e.v("argv"), "st"),
            *_need(e, "values.align", e.v("st"), "align_i", "alignment"),
            e.let(
                "n",
                bim(
                    e, e.lower(e.fld(e.v("align_i"), "type")), "align", _impl(e), xx(e)
                ),
            ),
            e.ret(const_eval_in(e, xx(e), loc(e), e.stage(e.lower(e.v("n"))))),
        ),
    )
    # One retag for every runtime value: a register of the current target (`value_dynamic`, retagged by source and
    # type: a target library's value object, one that implements `retag`); a
    # constant is neither, and reinterpreting it as a `retag` implementer is the caller's bug.
    # Whether `cv` holds a runtime value: a register of the current target, or a value object answering `retag`
    # (asked of the value itself, the one carrier of its interfaces: a dynamic cast, none for a constant).
    fn_def(
        e,
        top,
        "values",
        "is_runtime_value",
        e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("cv", cve_t(e))),
        e.mb.types_bool(),
    )
    fn_impl(
        e,
        top,
        "is_runtime_value",
        body(
            e,
            e.ret(
                e.match_of(
                    e.call(
                        e.mb.reinterpret(),
                        e.tup(
                            loc(e),
                            cve_value(e, a(e, "cv")),
                            e.lower(e.fld(e.v("retag"), "type")),
                        ),
                    ),
                    "__t",
                    None,
                    p("ok", e.mb.as_(e.b(True), e.mb.types_bool())),
                    p("errs", e.mb.as_(e.b(False), e.mb.types_bool())),
                )
            ),
        ),
    )
    fn_def(
        e,
        top,
        "values",
        "retag_value",
        e.rec(
            p("xx", xx_t(e)),
            p("loc", loc_t(e)),
            p("cv", cve_t(e)),
            p("type", e.mb.eval_type()),
        ),
        cve_t(e),
    )
    fn_impl(
        e,
        top,
        "retag_value",
        body(
            e,
            # A register (a dynamic value: the value reinterprets as one) keeps its source under the new type.
            e.match_of(
                e.call(
                    e.mb.reinterpret(),
                    e.tup(
                        loc(e),
                        cve_value(e, a(e, "cv")),
                        e.mb.builtin("types", "value_dynamic"),
                    ),
                ),
                "__d",
                None,
                p(
                    "ok",
                    ret_m(
                        e,
                        e.call(
                            e.mb.eval_codevalue(),
                            e.rec(
                                p("code", e.fld(a(e, "cv"), "code")),
                                p(
                                    "value",
                                    e.call(
                                        e.eval_builtin("value_dynamic"),
                                        e.rec(
                                            p("source", e.fld(e.v("__d"), "source")),
                                            p("type", a(e, "type")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                p("errs", e.seq()),
            ),
            e.ret(
                e.call(
                    e.mb.eval_codevalue(),
                    e.rec(
                        p("code", e.fld(a(e, "cv"), "code")),
                        p(
                            "value",
                            bim(
                                e,
                                e.lower(e.fld(e.v("retag"), "type")),
                                "retag",
                                e.call(
                                    e.mb.must_reinterpret(),
                                    e.tup(
                                        cve_value(e, a(e, "cv")),
                                        e.lower(e.fld(e.v("retag"), "type")),
                                    ),
                                ),
                                a(e, "type"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    const_fn(
        e,
        top,
        "zero_b",
        "values.zero",
        body(
            e,
            *_arg_cve(e, "values.zero"),
            *const_type_arg(e, "values.zero", e.v("argv"), "st"),
            *_need(e, "values.zero", e.v("st"), "zero_i", "zero"),
            e.ret(
                bim(
                    e,
                    e.lower(e.fld(e.v("zero_i"), "type")),
                    "zero",
                    _impl(e),
                    e.rec(p("xx", xx(e)), p("loc", loc(e))),
                )
            ),
        ),
    )
    top.append(e.finish(e.v("d")))
    exported = [
        p("retag", e.fld(e.v("retag"), "type")),
        p("retag_slot", e.fld(e.v("retag_slot"), "type")),
        p("size_i", e.fld(e.v("size_i"), "type")),
        p("align_i", e.fld(e.v("align_i"), "type")),
        p("hash_i", e.fld(e.v("hash_i"), "type")),
        p("eq_i", e.fld(e.v("eq_i"), "type")),
        p("zero_i", e.fld(e.v("zero_i"), "type")),
        p("ident_i", e.fld(e.v("ident_i"), "type")),
        p("leaves_i", e.fld(e.v("leaves_i"), "type")),
        p("plain_i", e.fld(e.v("plain_i"), "type")),
        p("mkind_i", e.fld(e.v("mkind_i"), "type")),
        p("deref_i", e.fld(e.v("deref_i"), "type")),
        p("bkind_t", e.fld(e.v("bkind_u"), "type")),
        p("bk_ref", e.v("bk_ref")),
        p("bk_mut", e.v("bk_mut")),
        p("mself_t", e.fld(e.v("mself_u"), "type")),
        p("ms_shared", e.v("ms_shared")),
        p("ms_mut", e.v("ms_mut")),
        p("ms_inherit", e.v("ms_inherit")),
        p("mresult_t", e.fld(e.v("mresult_u"), "type")),
        p("mr_value", e.v("mr_value")),
        p("mr_borrow", e.v("mr_borrow")),
        p("size_id", e.v("size_id")),
        p("align_id", e.v("align_id")),
        p("hash_id", e.v("hash_id")),
        p("eq_id", e.v("eq_id")),
        p("zero_id", e.v("zero_id")),
        p("ident_id", e.v("ident_id")),
        p("leaves_id", e.v("leaves_id")),
        p("plain_id", e.v("plain_id")),
        p("mkind_id", e.v("mkind_id")),
        p("deref_id", e.v("deref_id")),
        p("size", e.fld(e.v("size_b"), "func")),
        p("align", e.fld(e.v("align_b"), "func")),
        p("hash", e.fld(e.v("hash_b"), "func")),
        p("eq", e.fld(e.v("eq_b"), "func")),
        p("zero", e.fld(e.v("zero_b"), "func")),
        p("retag_value", e.v("retag_value")),
        p("is_runtime_value", e.v("is_runtime_value")),
    ]
    top.append(e.ret(e.rec(*exported)))
    return top
