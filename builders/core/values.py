"""values.atz: interfaces every target's runtime value object implements, plus the value aspects target TYPES
implement so generic libraries (collections) can work with any element type.

Interfaces on values: `retag(type) -> value`, the same runtime value (same place or register) viewed as `type`;
`retag_slot(type) -> binding_slot`, a target's parameter slot viewed as a slot of `type`. On bindings:
`binding_parts(()) -> list(binding)`, the part bindings of a target's composite binding (a composite whose components
drop binds them part by part, in component order), for a type that keeps its own binding over those parts (a union).

Aspects on types (looked up through the type's aspect dispatch):
- `drop_i`: `drop({xx, loc, cv}) -> eresult(code)`, answered by a type whose values drop (an owned type, a composite
  or container holding one): stages the drop of the value `cv`. Every ecosystem target's `drop` asks it, and a
  container asks it of its element type (whether the element drops, and to drop one).
- `elem_i`: the element aspect, answered by a type whose values a container (a vec, map, record or other
  aggregate in memory) cannot handle as plain places: an owned type, a composite or union holding one. Its methods
  take the element's place `cv`/`place` (a runtime place of the type, as the container's storage gives it):
  `use({xx, loc, cv}) -> eresult(cve)` is an access of the element where it is (what `v.at(i)` or a field read
  yields: an owned type's mutable borrow of the place, a composite's place whose parts are reached through their own
  element aspects), `put({xx, loc, place, cv}) -> eresult(cve)` moves the value `cv` into the place, which holds no
  value (nothing is dropped; `cv` is consumed), and `take({xx, loc, cv}) -> eresult(cve)` moves the element out of
  its place (the result is the type's own value, which the caller owns; the place holds no value after it). A type
  without the aspect is a plain place: used as it is, put by assignment, taken by reading it; one whose values drop
  must have it (the functions below refuse a dropping type without it). A container drops a stored element by
  dropping what `take` yields.
- `size_i`: `size(xx) -> int`, the byte size of a stored value of the type, padded to its alignment (as C's sizeof).
- `align_i`: `align(xx) -> int`, the alignment of a stored value of the type.
- `hash_i`: `hash({xx, loc, cv}) -> eresult(cve)`, stages a 32-bit integer hash of the value `cv`.
- `eq_i`: `eq({xx, loc, a, b}) -> eresult(cve)`, stages the target's native comparison of two values (usable as an
  `if` condition).
- `zero_i`: `zero({xx, loc}) -> eresult(cve)`, stages the type's zero value (all bits clear: zero numbers, the null
  pointer, a tuple of zeros), the value a container holds where there is none yet.
- `leaves_i`: `leaves({xx, loc}) -> eresult(())`, asked by a target of a function body's result type when the value
  leaves the function; a reference rooted at a binding of that function (destructor.atz's reference to a bound owned
  value, lifetimes.atz's borrows with a root, whatever borrow type they are spelled as) refuses: the binding drops as
  the function returns.
- `escape_i`: `escape({xx, loc}) -> eresult(())`, asked by a target of an argument passed as a reference parameter of
  a function that keeps it past the call (a coroutine frame by value: its `new` and `init`, a frame that can be
  spawned or stored); a reference into the borrow tracker (lifetimes.atz's borrow with a root, destructor.atz's
  reference to an owned binding) refuses: nothing bounds how long the frame holds it. An awaited call lends it
  instead.
- `arg_i`: a reference passed as a call's argument, converted to its parameter: `arg_hold({xx, loc}) -> eresult(int)`
  registers a borrow of its place at its kind for the call's duration (an error when a live borrow conflicts, the
  call's earlier arguments' among them: every argument borrow of one call coexists), yielding its id;
  `arg_release({xx, id}) -> int` ends it once the call has all its arguments (nothing else runs before it returns).
  Answered by a reference into the borrow tracker (lifetimes.atz's borrow with a root).
- `carry_i`: `carry({xx, loc, cv}) -> eresult(cve)`, asked by a target of a value leaving a block for its landing
  (the block's result), before the block's bindings drop: a reference into the borrow tracker (lifetimes.atz's
  borrow with a root) registers a borrow of its place at its kind and yields itself holding it, so a root the block
  drops refuses to drop under it (the result would outlive it); the target's conversion of the carried value to the
  landing's type, after the drops, keeps it held by the landing value (the landing's type names it) until that value
  is consumed.
- `join_i`: `join({xx, loc, arrivals}) -> eresult(option(types.join_result))`, asked by a target of a block landing's
  arrival types (the valued arms of an `if`/`match`, the value of a try and its catch, a labeled block's return sites
  and its fall-through; the target's `join` hook, through the host function `join` below) when the type is one of
  the arrivals': the landing's type (`join`) and `anchor`, the index of the arrival whose type it is (the compiler
  casts every OTHER arrival to the join, in that arrival's own scope, after the exit's cleanups), or none when the
  join is none of the arrivals' types (every arrival casts). A type answers `some` for an arrival list it joins as a
  whole (lifetimes.atz's borrow types: a borrow of every rooted arrival's roots at the lesser kind, which each
  arrival's cast to it reserves; its level references: the shorter-lived level, over the joined views) and `none`
  for one it has no rule for (another type's, or a mix), which the next arrival type with the aspect is asked about;
  with no answer, the compiler's default (`eval.join_default`: the first arrival type every other arrival converts
  to, by its cast predicates alone) decides. The casts a join asks for are ordinary casts: what a landing needs of
  the arriving value (holding a borrow until the landing value is consumed) is the cast's doing.
- `plain_i`: `plain({xx, loc, cv}) -> eresult(cve)`, answered by the same types: the borrowed value as its plain under
  type, which a borrow refuses to convert to anywhere else (the plain value could outlive the borrow); the targets
  ask it for a host import's argument alone, the foreign call boundary where tracking ends.
- `mkind_i`: `method_kinds(()) -> {self: mself_t, result: mresult_t}`, answered by a bound method's type (a value
  whose data is its receiver): how the call borrows the receiver (`self`: `ms_shared`, `ms_mut`, or `ms_inherit`
  for an accessor whose result is a part of the receiver) and what it yields (`result`: `mr_value`, or `mr_borrow`
  for a part of the receiver, which keeps the receiver's provenance; destructor.atz checks calls through tracked
  references). The kinds are closed unions (`bkind_t` with `bk_ref`/`bk_mut` for borrows and uses, `mself_t`,
  `mresult_t`), read with `match`.
- `deref_i`: `pointee(()) -> type`, answered by a target's pointer types: the type a pointer's element place has.
- `under_i`: `under(()) -> type`, answered by a reference type represented as the address of its place
  (lifetimes.atz's borrows): the type of the place it reads as. A target reading a value where nothing fixes its type
  (a pointer offset, an element index) casts a reference to its under, which reads the place.
- `ident_i`: `ident(()) -> unique`, the identity of the type's kind. A type answers it for itself, never by
  delegating to a representation, so a wrapper (a handle, a read-only view) is told apart from the type it reads as:
  two types are equal only when their identities agree and the type accepts the other's parameters.

Host functions: `elem_use_fn({xx, loc, cv})`, `elem_put_fn({xx, loc, place, cv})` and `elem_take_fn({xx, loc,
cv})` (each `-> eresult(cve)`) are the element aspect's methods of the place's type, a plain place's operation for a
type without it; `retag_value({xx, loc, cv, type}) -> cve`, the runtime value of `cv` viewed as `type`, the dynamic
target's values and the target libraries' value objects alike (a constant is a bug of the caller), and
`is_runtime_value({xx, loc, cv}) -> bool`, whether `cv` holds such a value; `arg_hold({xx, loc, type}) ->
eresult(int)` and `arg_release({xx, type, id}) -> int`, a call argument's `arg_i` (id -1: a type holding no borrow);
`carry({xx, loc, cv}) -> eresult(cve)`, a block's carried result's `carry_i` (the value itself for a type without
it); `join({xx, loc, arrivals}) -> eresult(types.join_result)`, a landing's join: the first arrival type answering
`join_i` decides, else `eval.join_default`.

Callables for use in target code: `elem_use(place)`, `elem_put((place, v))` and `elem_take(place)` (the element
operations above), `hash(v)`, `eq((a, b))`, `size(type)` and `align(type)` (host integers) and
`zero(type)`; each errors when the type lacks the aspect. The aspect ids (`drop_id`, `elem_id`, `size_id`, `align_id`,
`hash_id`, `eq_id`, `zero_id`, `ident_id`, `leaves_id`, `escape_id`, `arg_id`, `carry_id`, `join_id`, `plain_id`,
`mkind_id`,
`deref_id`, `under_id`, `parts_id`, `loans_id`) are exported for type dispatch tables.
"""

from .. import target_mb as tm
from ..eco_mb import p
from ..target_mb import (
    unwrap_cve_m,
    unwrap_m,
    tuple_parts,
    def_iface,
    fn_impl,
    fn_def,
    a,
    bim,
    body,
    const_fn,
    const_type_arg,
    cve_has,
    code_t,
    cve_t,
    cve_type,
    cve_value,
    err_cve,
    const_eval_in,
    int_t,
    loc,
    loc_t,
    lookup,
    ok_cve,
    ret_m,
    ty_desc,
    unique_t,
    xx,
    xx_t,
)

FILE = "values.atz"


def _eres_cve_t(e):
    return e.call(e.mb.types_eresult(), cve_t(e))


def opt_join_t(e):
    """A join aspect's answer: the landing's join (`types.join_result`), or none for an arrival list the type has no
    rule for."""
    return e.call(e.mb.types_option(), e.mb.types_join_result())


def _eresopt_join_t(e):
    return e.call(e.mb.types_eresult(), opt_join_t(e))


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
                    e.cat(e.s(label + ": type "), ty_desc(e, typ), e.s(" has no " + what)),
                ),
            ),
        ),
    ]


def _impl(e):
    """The implementation `_need` found (an interface value cannot be bound, so it is read where it is used)."""
    return e.fld(e.v("ik"), "value")


def _plain(e, var, out):
    """Statements binding `out` to the code value `var` read as a plain value: an element place of a type with the
    element aspect is used in place first (`elem_i`: an owned element's use is a borrow of it), then a value whose
    type answers `plain_i` (a borrow of an owned thing, a reference to an owned binding) is read as its plain under:
    a hash or a comparison reads the value and keeps nothing, as a host import's argument does."""
    pi = e.lower(e.fld(e.v("plain_i"), "type"))
    ei = e.lower(e.fld(e.v("elem_i"), "type"))
    return [
        e.let(out + "_ek", lookup(e, xx(e), cve_type(e, e.v(var)), ei)),
        e.let(
            out + "_u",
            e.if_else(
                e.fld(e.v(out + "_ek"), "is_some"),
                unwrap_cve_m(
                    e,
                    bim(
                        e,
                        ei,
                        "use",
                        e.fld(e.v(out + "_ek"), "value"),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v(var))),
                    ),
                ),
                e.v(var),
            ),
        ),
        e.let(out + "_pl", lookup(e, xx(e), cve_type(e, e.v(out + "_u")), pi)),
        e.let(
            out,
            e.if_else(
                e.fld(e.v(out + "_pl"), "is_some"),
                unwrap_cve_m(
                    e,
                    bim(
                        e,
                        pi,
                        "plain",
                        e.fld(e.v(out + "_pl"), "value"),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v(out + "_u"))),
                    ),
                ),
                e.v(out + "_u"),
            ),
        ),
    ]


def _elem_ops(e, top):
    """The element aspect's host functions (`elem_use_fn`, `elem_put_fn`, `elem_take_fn`) and their const function
    twins for target code (`elem_use`, `elem_put`, `elem_take`)."""
    iface = e.lower(e.fld(e.v("elem_i"), "type"))

    def dispatch(label, method, arg_rec, plain):
        """The host body: the method `method` of the element aspect of the place's type (`a.place` for `put`, `a.cv`
        otherwise) on `arg_rec`; a type without it is a plain place (`plain`), unless its values drop."""
        place = a(e, "place") if method == "put" else a(e, "cv")
        return body(
            e,
            e.let("pt", cve_type(e, place)),
            e.let("ek", lookup(e, xx(e), e.v("pt"), iface)),
            e.if_only(
                e.fld(e.v("ek"), "is_some"),
                ret_m(e, bim(e, iface, method, e.fld(e.v("ek"), "value"), arg_rec)),
            ),
            e.if_only(
                e.fld(lookup(e, xx(e), e.v("pt"), e.lower(e.fld(e.v("drop_i"), "type"))), "is_some"),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s(label + ": the element type "),
                            ty_desc(e, e.v("pt")),
                            e.s(" drops but has no element aspect (values.elem_i)"),
                        ),
                    ),
                ),
            ),
            e.ret(plain),
        )

    one = e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("cv", cve_t(e)))
    pair = e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("place", cve_t(e)), p("cv", cve_t(e)))
    for name, arg_t in [("elem_use_fn", one), ("elem_put_fn", pair), ("elem_take_fn", one)]:
        fn_def(e, top, "values", name, arg_t, _eres_cve_t(e))
    one_rec = e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", a(e, "cv")))
    # A plain place is used and taken as it is (reading it is the use's business), and put by assignment.
    fn_impl(e, top, "elem_use_fn", dispatch("values.elem_use", "use", one_rec, ok_cve(e, a(e, "cv"))))
    fn_impl(e, top, "elem_take_fn", dispatch("values.elem_take", "take", one_rec, ok_cve(e, a(e, "cv"))))
    fn_impl(
        e,
        top,
        "elem_put_fn",
        dispatch(
            "values.elem_put",
            "put",
            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("place", a(e, "place")), p("cv", a(e, "cv"))),
            const_eval_in(
                e,
                xx(e),
                loc(e),
                e.stage(e.mb.set(e.mb.graft(a(e, "place")), e.mb.graft(a(e, "cv")))),
            ),
        ),
    )
    for name, fn in [("elem_use", "elem_use_fn"), ("elem_take", "elem_take_fn")]:
        const_fn(
            e,
            top,
            name + "_b",
            "values." + name,
            body(
                e,
                *_arg_cve(e, "values." + name),
                e.ret(
                    e.call(
                        e.lower(e.v(fn)),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("argv"))),
                    )
                ),
            ),
        )
    const_fn(
        e,
        top,
        "elem_put_b",
        "values.elem_put",
        body(
            e,
            *_arg_cve(e, "values.elem_put"),
            e.let("tk", tuple_parts(e, xx(e), loc(e), e.v("argv"))),
            e.if_only(
                e.not_(e.fld(e.v("tk"), "is_some")),
                ret_m(e, err_cve(e, loc(e), "values.elem_put: argument must be a tuple (place, value)")),
            ),
            e.let("parts", e.list_new(cve_t(e))),
            e.foreach(
                e.fld(e.v("tk"), "value"),
                "er",
                e.call_m(e.v("parts"), "push", unwrap_cve_m(e, e.v("er"))),
            ),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("parts"), "len"), e.int_of(2))),
                ret_m(e, err_cve(e, loc(e), "values.elem_put: argument must be a tuple of two values")),
            ),
            e.ret(
                e.call(
                    e.lower(e.v("elem_put_fn")),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("place", e.call_m(e.v("parts"), "get", e.int_of(0))),
                        p("cv", e.call_m(e.v("parts"), "get", e.int_of(1))),
                    ),
                )
            ),
        ),
    )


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
    top.append(e.let("binding_parts", e.call_m0(e.v("d"), "interface")))
    top.append(e.interface_impl(e.v("binding_parts"), False))
    top.append(
        e.call_m(
            e.v("binding_parts"),
            "func",
            e.rec(
                e.p("name", e.s("binding_parts")),
                e.p("arg", e.tup()),
                e.p("ret", e.option_type_some(e.list_type(e.mb.eval_binding()))),
            ),
        )
    )
    def_iface(
        e,
        top,
        "drop_i",
        (
            "drop",
            e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("cv", cve_t(e))),
            e.call(e.mb.types_eresult(), code_t(e)),
        ),
        id_name="drop_id",
    )
    def_iface(
        e,
        top,
        "elem_i",
        ("use", e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("cv", cve_t(e))), _eres_cve_t(e)),
        (
            "put",
            e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("place", cve_t(e)), p("cv", cve_t(e))),
            _eres_cve_t(e),
        ),
        ("take", e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("cv", cve_t(e))), _eres_cve_t(e)),
        id_name="elem_id",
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
            e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("a", cve_t(e)), p("b", cve_t(e))),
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
        "escape_i",
        (
            "escape",
            e.rec(p("xx", xx_t(e)), p("loc", loc_t(e))),
            e.call(e.mb.types_eresult(), e.tup()),
        ),
        id_name="escape_id",
    )
    def_iface(
        e,
        top,
        "arg_i",
        (
            "arg_hold",
            e.rec(p("xx", xx_t(e)), p("loc", loc_t(e))),
            e.call(e.mb.types_eresult(), e.mb.types_int_box()),
        ),
        ("arg_release", e.rec(p("xx", xx_t(e)), p("id", int_t(e))), int_t(e)),
        id_name="arg_id",
    )
    def_iface(
        e,
        top,
        "carry_i",
        (
            "carry",
            e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("cv", cve_t(e))),
            _eres_cve_t(e),
        ),
        id_name="carry_id",
    )
    def_iface(
        e,
        top,
        "join_i",
        (
            "join",
            e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("arrivals", e.list_type(e.mb.eval_type()))),
            _eresopt_join_t(e),
        ),
        id_name="join_id",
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
    # `view_i`: the value read as a plain value of its own type without taking it: an owned binding's reference reads
    # as its owner-typed value (nothing moves), a composite as its parts viewed. What a borrow of a value carries: no
    # later materialization of it can move a part out of its owner.
    # Invariant: a view's owner-typed parts are not owners (nothing destroys them, nothing may move them); only a
    # borrow (`lborrow`) hands them out, as references derived from its root.
    def_iface(
        e,
        top,
        "view_i",
        (
            "view",
            e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("cv", cve_t(e))),
            _eres_cve_t(e),
        ),
        id_name="view_id",
    )
    def_iface(e, top, "deref_i", ("pointee", e.tup(), e.mb.eval_type()), id_name="deref_id")
    def_iface(e, top, "under_i", ("under", e.tup(), e.mb.eval_type()), id_name="under_id")
    # `parts_i`: a composite type's parts (a target's record, tuple, array or struct): `part_types(())`, the type of
    # every part by key (a constant held in the type by the constant's type). A library reading a composite's parts
    # (destructor.atz's level floors) needs no code of the target's.
    types_t = e.map_type(e.mb.types_constkey(), e.mb.eval_type())
    def_iface(
        e,
        top,
        "parts_i",
        ("part_types", e.tup(), types_t),
        id_name="parts_id",
    )
    # `loans_i`: a value holding loans on bindings (lifetimes.atz: a lifetime function's result) passed to a call:
    # `loans_end({xx, loc})` ends them once the call has its arguments (the call borrows them for its duration only,
    # its parameter knowing nothing of them); yields how many ended.
    def_iface(
        e,
        top,
        "loans_i",
        ("loans_end", e.rec(p("xx", e.types_expr_context()), p("loc", e.types_loc())), e.mb.types_int()),
        id_name="loans_id",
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
            *_plain(e, "argv", "argp"),
            *_need(e, "values.hash", cve_type(e, e.v("argp")), "hash_i", "hash"),
            e.ret(
                bim(
                    e,
                    e.lower(e.fld(e.v("hash_i"), "type")),
                    "hash",
                    _impl(e),
                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("argp"))),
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
            e.let("tk", tuple_parts(e, xx(e), loc(e), e.v("argv"))),
            e.if_only(
                e.not_(e.fld(e.v("tk"), "is_some")),
                ret_m(e, err_cve(e, loc(e), "values.eq: argument must be a tuple (a, b)")),
            ),
            # every part and the count are checked before any failure leaves: the errors of all of them are the
            # call's
            tm.gather_let(e, "__eqc"),
            e.let("parts", e.list_new(cve_t(e))),
            e.foreach(
                e.fld(e.v("tk"), "value"),
                "er",
                e.mb.labeled(
                    "__eql",
                    e.seq(
                        e.push(
                            e.v("parts"),
                            tm.unwrap_or(e, e.v("er"), tm.fail_collect(e, "__eqc", e.mb.return_label("__eql"))),
                        )
                    ),
                ),
            ),
            e.if_only(
                e.not_(e.eq(e.fld(e.fld(e.v("tk"), "value"), "len"), e.int_of(2))),
                tm.fail_collect(e, "__eqc", e.seq())("values.eq: argument must be a tuple of two values"),
            ),
            tm.fail_gathered(e, "__eqc", tm.fail_ret(e)),
            e.let("av", e.call_m(e.v("parts"), "get", e.int_of(0))),
            e.let("bv", e.call_m(e.v("parts"), "get", e.int_of(1))),
            *_plain(e, "av", "ap"),
            *_plain(e, "bv", "bp"),
            *_need(e, "values.eq", cve_type(e, e.v("ap")), "eq_i", "eq"),
            e.ret(
                bim(
                    e,
                    e.lower(e.fld(e.v("eq_i"), "type")),
                    "eq",
                    _impl(e),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("a", e.v("ap")),
                        p("b", e.v("bp")),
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
                bim(e, e.lower(e.fld(e.v("align_i"), "type")), "align", _impl(e), xx(e)),
            ),
            e.ret(const_eval_in(e, xx(e), loc(e), e.stage(e.lower(e.v("n"))))),
        ),
    )
    _elem_ops(e, top)
    # `loans_end({xx, loc, type})`: the loans a value of `type` holds end (`loans_i`), those of its parts too (a
    # composite's, `parts_i`): a call has the value as an argument; yields how many ended.
    fn_def(
        e,
        top,
        "values",
        "loans_end",
        e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("type", e.mb.eval_type())),
        int_t(e),
    )
    loans_i = e.lower(e.fld(e.v("loans_i"), "type"))
    parts_i = e.lower(e.fld(e.v("parts_i"), "type"))
    fn_impl(
        e,
        top,
        "loans_end",
        body(
            e,
            e.if_only(
                e.fld(lookup(e, xx(e), a(e, "type"), loans_i), "is_some"),
                ret_m(
                    e,
                    bim(
                        e,
                        loans_i,
                        "loans_end",
                        e.fld(lookup(e, xx(e), a(e, "type"), loans_i), "value"),
                        e.rec(p("xx", xx(e)), p("loc", loc(e))),
                    ),
                ),
            ),
            e.let("__ln", e.rec(p("v", e.int_of(0)))),
            e.if_only(
                e.fld(lookup(e, xx(e), a(e, "type"), parts_i), "is_some"),
                e.foreach(
                    bim(e, parts_i, "part_types", e.fld(lookup(e, xx(e), a(e, "type"), parts_i), "value"), e.tup()),
                    "__lp",
                    e.mb.set(
                        e.fld(e.v("__ln"), "v"),
                        e.mb.operator_add(
                            e.fld(e.v("__ln"), "v"),
                            e.call(
                                e.lower(e.v("loans_end")),
                                e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", e.fld(e.v("__lp"), "value"))),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.fld(e.v("__ln"), "v")),
        ),
    )
    # `arg_hold({xx, loc, type})`: a call's argument of `type` (converted to its parameter) holds its borrow for the
    # call's duration (`arg_i`); its id, -1 for a value holding none. `arg_release({xx, type, id})` ends it.
    eres_int = e.call(e.mb.types_eresult(), e.mb.types_int_box())
    fn_def(
        e,
        top,
        "values",
        "arg_hold",
        e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("type", e.mb.eval_type())),
        eres_int,
    )
    arg_i = e.lower(e.fld(e.v("arg_i"), "type"))
    fn_impl(
        e,
        top,
        "arg_hold",
        body(
            e,
            e.if_only(
                e.fld(lookup(e, xx(e), a(e, "type"), arg_i), "is_some"),
                ret_m(
                    e,
                    bim(
                        e,
                        arg_i,
                        "arg_hold",
                        e.fld(lookup(e, xx(e), a(e, "type"), arg_i), "value"),
                        e.rec(p("xx", xx(e)), p("loc", loc(e))),
                    ),
                ),
            ),
            e.ret(e.eresult_ok(e.mb.types_int_box(), e.int_of(-1))),
        ),
    )
    fn_def(
        e,
        top,
        "values",
        "arg_release",
        e.rec(p("xx", xx_t(e)), p("type", e.mb.eval_type()), p("id", int_t(e))),
        int_t(e),
    )
    fn_impl(
        e,
        top,
        "arg_release",
        body(
            e,
            e.if_only(
                e.not_(e.eq(a(e, "id"), e.int_of(-1))),
                ret_m(
                    e,
                    bim(
                        e,
                        arg_i,
                        "arg_release",
                        e.fld(lookup(e, xx(e), a(e, "type"), arg_i), "value"),
                        e.rec(p("xx", xx(e)), p("id", a(e, "id"))),
                    ),
                ),
            ),
            e.ret(e.int_of(0)),
        ),
    )
    # `carry({xx, loc, cv})`: the value `cv` leaving a block for its landing, holding its borrow across the block's
    # drops and, as the landing value, until it is consumed (`carry_i`); the value itself for a type without the aspect.
    fn_def(
        e,
        top,
        "values",
        "carry",
        e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("cv", cve_t(e))),
        _eres_cve_t(e),
    )
    carry_i = e.lower(e.fld(e.v("carry_i"), "type"))
    fn_impl(
        e,
        top,
        "carry",
        body(
            e,
            e.let("__ct", lookup(e, xx(e), cve_type(e, a(e, "cv")), carry_i)),
            e.if_only(
                e.fld(e.v("__ct"), "is_some"),
                ret_m(
                    e,
                    bim(
                        e,
                        carry_i,
                        "carry",
                        e.fld(e.v("__ct"), "value"),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", a(e, "cv"))),
                    ),
                ),
            ),
            e.ret(e.eresult_ok(e.mb.types_cve(), a(e, "cv"))),
        ),
    )
    # `join({xx, loc, arrivals})`: a block landing's type over its arrivals' types, as the first arrival type
    # answering `join_i` decides (asked in arrival order; a type declines a list it has no rule for), else the
    # compiler's default rule (`eval.join_default`).
    fn_def(
        e,
        top,
        "values",
        "join",
        e.rec(p("xx", xx_t(e)), p("loc", loc_t(e)), p("arrivals", e.list_type(e.mb.eval_type()))),
        e.call(e.mb.types_eresult(), e.mb.types_join_result()),
    )
    join_i = e.lower(e.fld(e.v("join_i"), "type"))
    fn_impl(
        e,
        top,
        "join",
        body(
            e,
            e.foreach(
                a(e, "arrivals"),
                "__jt",
                e.seq(
                    e.let("__jl", lookup(e, xx(e), e.v("__jt"), join_i)),
                    e.if_only(
                        e.fld(e.v("__jl"), "is_some"),
                        e.seq(
                            e.let(
                                "__jr",
                                unwrap_m(
                                    e,
                                    bim(
                                        e,
                                        join_i,
                                        "join",
                                        e.fld(e.v("__jl"), "value"),
                                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("arrivals", a(e, "arrivals"))),
                                    ),
                                    e.mb.types_join_result(),
                                ),
                            ),
                            e.if_only(
                                e.fld(e.v("__jr"), "is_some"),
                                ret_m(e, e.eresult_ok(e.mb.types_join_result(), e.fld(e.v("__jr"), "value"))),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(
                e.call(
                    e.mb.eval_join_default(),
                    e.rec(p("xx", xx(e)), p("loc", loc(e)), p("arrivals", a(e, "arrivals"))),
                )
            ),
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
            # a target's value object (it retags) or a register (`types.value_dynamic`, as `retag_value` retags it)
            e.ret(
                e.match_er(
                    e.call(
                        e.mb.reinterpret(),
                        e.tup(
                            loc(e),
                            cve_value(e, a(e, "cv")),
                            e.lower(e.fld(e.v("retag"), "type")),
                        ),
                    ),
                    "__t",
                    e.mb.as_(e.b(True), e.mb.types_bool()),
                    e.match_er(
                        e.call(
                            e.mb.reinterpret(),
                            e.tup(loc(e), cve_value(e, a(e, "cv")), e.mb.builtin("types", "value_dynamic")),
                        ),
                        "__d",
                        e.mb.as_(e.b(True), e.mb.types_bool()),
                        e.mb.as_(e.b(False), e.mb.types_bool()),
                    ),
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
            e.match_er(
                e.call(
                    e.mb.reinterpret(),
                    e.tup(
                        loc(e),
                        cve_value(e, a(e, "cv")),
                        e.mb.builtin("types", "value_dynamic"),
                    ),
                ),
                "__d",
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
                e.seq(),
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
        p("binding_parts", e.fld(e.v("binding_parts"), "type")),
        p("drop_i", e.fld(e.v("drop_i"), "type")),
        p("elem_i", e.fld(e.v("elem_i"), "type")),
        p("size_i", e.fld(e.v("size_i"), "type")),
        p("align_i", e.fld(e.v("align_i"), "type")),
        p("hash_i", e.fld(e.v("hash_i"), "type")),
        p("eq_i", e.fld(e.v("eq_i"), "type")),
        p("zero_i", e.fld(e.v("zero_i"), "type")),
        p("ident_i", e.fld(e.v("ident_i"), "type")),
        p("leaves_i", e.fld(e.v("leaves_i"), "type")),
        p("escape_i", e.fld(e.v("escape_i"), "type")),
        p("arg_i", e.fld(e.v("arg_i"), "type")),
        p("carry_i", e.fld(e.v("carry_i"), "type")),
        p("join_i", e.fld(e.v("join_i"), "type")),
        p("plain_i", e.fld(e.v("plain_i"), "type")),
        p("view_i", e.fld(e.v("view_i"), "type")),
        p("mkind_i", e.fld(e.v("mkind_i"), "type")),
        p("deref_i", e.fld(e.v("deref_i"), "type")),
        p("under_i", e.fld(e.v("under_i"), "type")),
        p("parts_i", e.fld(e.v("parts_i"), "type")),
        p("loans_i", e.fld(e.v("loans_i"), "type")),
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
        p("drop_id", e.v("drop_id")),
        p("elem_id", e.v("elem_id")),
        p("size_id", e.v("size_id")),
        p("align_id", e.v("align_id")),
        p("hash_id", e.v("hash_id")),
        p("eq_id", e.v("eq_id")),
        p("zero_id", e.v("zero_id")),
        p("ident_id", e.v("ident_id")),
        p("leaves_id", e.v("leaves_id")),
        p("escape_id", e.v("escape_id")),
        p("arg_id", e.v("arg_id")),
        p("carry_id", e.v("carry_id")),
        p("join_id", e.v("join_id")),
        p("plain_id", e.v("plain_id")),
        p("view_id", e.v("view_id")),
        p("mkind_id", e.v("mkind_id")),
        p("deref_id", e.v("deref_id")),
        p("under_id", e.v("under_id")),
        p("parts_id", e.v("parts_id")),
        p("loans_id", e.v("loans_id")),
        p("size", e.fld(e.v("size_b"), "func")),
        p("align", e.fld(e.v("align_b"), "func")),
        p("hash", e.fld(e.v("hash_b"), "func")),
        p("eq", e.fld(e.v("eq_b"), "func")),
        p("zero", e.fld(e.v("zero_b"), "func")),
        p("elem_use", e.fld(e.v("elem_use_b"), "func")),
        p("elem_put", e.fld(e.v("elem_put_b"), "func")),
        p("elem_take", e.fld(e.v("elem_take_b"), "func")),
        p("elem_use_fn", e.v("elem_use_fn")),
        p("elem_put_fn", e.v("elem_put_fn")),
        p("elem_take_fn", e.v("elem_take_fn")),
        p("retag_value", e.v("retag_value")),
        p("is_runtime_value", e.v("is_runtime_value")),
        p("loans_end", e.v("loans_end")),
        p("arg_hold", e.v("arg_hold")),
        p("arg_release", e.v("arg_release")),
        p("carry", e.v("carry")),
        p("join", e.v("join")),
    ]
    top.append(e.ret(e.rec(*exported)))
    return top
