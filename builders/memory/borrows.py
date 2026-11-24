"""Builders of lifetimes.atz's borrow checking (built into that module by `lifetimes.py`): the borrow types and
the tracked values reached through them.

A borrow type (`lborrow`: `lifetimes.ref(T)` / `lifetimes.mut(T)`, kind `ref` or `mut`, values.atz's `bkind_t`) is a
reference to a value of type `under`; when `T` is an owner type (`owner_m`: a type over an `under` it owns,
destructor.atz's owned types) the reference reads as the under and `owned` names the owner type (assigning through the
reference is the owner type's assignment). Every binding of a borrow is a root in the tracker (the module's `tracker`
set); a reference loaded from a root, and everything reached from it through fields (`delegate_field`), element
accessors and methods (`lmeth`, kinds from values.atz's `mkind_i`) and `match` (`lunion`), carries the root (an
`rref_t`: its id and the handle leading to the binding, through which the tracker resolves the root's own state in
the context of each check) and the path down from it, and holds a reservation of its place while it is a value
(`h_wrap`, `h_use`).
Passed to a call, it is held as a borrow at its parameter's kind until the call has all its arguments (values.atz's
`arg_i`): a call's argument borrows coexist, so two overlapping ones of which one is mutable are refused. A
reference to an owned thing refuses to convert to its plain under (the plain value could outlive the borrow); only a
host import's argument gets it, through values.atz's `plain_i`, and the sys surface's `raw` field (`braw`, named by
destructor-sys.atz's `raw_key` alone: a plain `.raw()` call is refused). The hooks
`h_use`, `h_wrap`, `h_cat` and the helpers here that build calls to them are shared with destructor.atz, which binds the
same names from this module's exports for its owned root references."""

from .. import target_mb as tm

from ..eco_mb import p
from ..target_mb import (
    drop_i,
    drop_id,
    a,
    acc,
    and_b,
    asp_id,
    asp_iface,
    bim,
    bim0,
    body,
    bool_t,
    call_result,
    cast_to_panic,
    cast_value,
    code_none,
    code_seq,
    code_t,
    cv_no,
    cv_of,
    cve_code,
    cve_has,
    cve_t,
    cve_type,
    cve_value,
    def_iface,
    def_obj,
    err_cve,
    fn_def,
    fn_impl,
    fn_fails,
    has,
    has_b,
    hf_rec,
    in_,
    int_t,
    is_equal,
    is_target_code,
    loc,
    lookup,
    lt,
    lookup_v,
    lv,
    mk,
    ok_cve,
    or_b,
    outer,
    reinterpret,
    ret_m,
    self_type,
    t,
    as_er,
    ty,
    ty_desc,
    type_aspect,
    type_can_convert,
    unwrap_cve_m,
    unwrap_m,
    use_then,
    xx,
)

TARGET = "lifetimes"


def binding_t(e):
    return e.mb.eval_binding()


def setter_t(e):
    return e.mb.builtin("eval", "binding_setter")


def must(e, res):
    """Unwraps an eresult inside a failing host function, its errors leaving it."""
    return tm.must_ok(e, res)


def rec_xl(e, *fields):
    return e.rec(p("xx", xx(e)), p("loc", loc(e)), *fields)


def retag(e, cv, type_):
    """The runtime value of `cv` viewed as `type_` (values.atz's `retag_value`; throws for a constant)."""
    return e.call(
        e.lower(e.fld(e.v("values"), "retag_value")),
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", cv), p("type", type_)),
    )


def retag_use(e, res, type_):
    """A wrapping binding's `use` (an eresult(cve)): the value of the under binding's use `res` viewed as `type_`;
    `res`'s errors, or the retag's, as they are."""
    return use_then(e, res, lambda u: as_er(e, retag(e, u, type_), cve_t(e)), cve_t(e))


def under_bind(e, label, under, br_t, between=(), value=None):
    """Statements opening a wrapping type's `bind`: `ub` the under type `under`'s bind aspect (an error, as
    `label`, without one), `between` (statements before the value is handed down), `v` the value handed down (`value`;
    the value retagged to the under type by default) and `r` the under's bind result."""
    return [
        e.let("ub", lookup(e, xx(e), under, e.mb.eval_aspect_bind())),
        e.if_only(
            e.not_(e.fld(e.v("ub"), "is_some")),
            ret_m(
                e,
                e.eresult_err(
                    br_t,
                    loc(e),
                    e.cat(e.s(label + ": "), ty_desc(e, under), e.s(" cannot be bound")),
                ),
            ),
        ),
        *between,
        e.let("v", retag_m(e, a(e, "cv"), under, br_t) if value is None else value),
        e.let(
            "r",
            unwrap_m(
                e,
                bim(
                    e,
                    e.mb.eval_aspect_bind(),
                    "bind",
                    e.fld(e.v("ub"), "value"),
                    rec_xl(e, p("cv", e.v("v"))),
                ),
                br_t,
            ),
        ),
    ]


def under_initial_bind(e, label, under, slot):
    """Statements opening a wrapping type's `initial_bind`: `ui` the under type's initial-bind aspect (an error
    without one) and `r` its binding over `slot` (the parameter slot expression)."""
    return [
        e.let("ui", lookup(e, xx(e), under, e.mb.eval_aspect_initial_bind())),
        e.if_only(
            e.not_(e.fld(e.v("ui"), "is_some")),
            ret_m(
                e,
                e.eresult_err(
                    binding_t(e),
                    loc(e),
                    e.cat(
                        e.s(label + ": "),
                        ty_desc(e, under),
                        e.s(" cannot be a parameter"),
                    ),
                ),
            ),
        ),
        e.let(
            "r",
            unwrap_m(
                e,
                bim(
                    e,
                    e.mb.eval_aspect_initial_bind(),
                    "initial_bind",
                    e.fld(e.v("ui"), "value"),
                    rec_xl(e, p("slot", slot)),
                ),
                binding_t(e),
            ),
        ),
    ]


def slot_retagged(e, under):
    """The parameter slot viewed as one of the under type `under`, as `bind` retags the value: a typed slot (one
    answering values.atz's `retag_slot`: the in-language targets' parameter objects carry their type) retagged; a
    slot carrying no type (the compiler's `eval.binding_slot_dynamic`, a binding id alone) is the slot itself."""
    retag_t = e.lower(e.fld(e.v("values"), "retag_slot"))
    return e.match_er(
        e.call(e.mb.reinterpret(), e.tup(loc(e), a(e, "slot"), retag_t)),
        "__typed",
        bim(e, retag_t, "retag_slot", e.v("__typed"), under),
        a(e, "slot"),
    )


def bind_wrapping(e, x, obj, label, under, make_binding, slot=None):
    """`bind` and `initial_bind` of the wrapping type `obj` over the type `under` (an expression over the type's
    fields): the under type's binding, wrapped by `make_binding(inner, ret_t, initial)` (`ret_t` the method's result
    type, `initial` whether this is the initial bind: a parameter's); `slot` is the parameter slot handed down (the
    type's own by default)."""
    br_t = e.mb.types_bind_result()
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                body(
                    e,
                    *under_bind(e, label, under, br_t),
                    e.ret(
                        e.eresult_ok(
                            br_t,
                            e.call(
                                e.mb.eval_bind_result(),
                                e.rec(
                                    p("code", e.fld(e.v("r"), "code")),
                                    p(
                                        "binding",
                                        make_binding(e.fld(e.v("r"), "binding"), br_t, False),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_initial_bind(),
            p(
                "initial_bind",
                body(
                    e,
                    *under_initial_bind(e, label, under, a(e, "slot") if slot is None else slot),
                    e.ret(e.eresult_ok(binding_t(e), make_binding(e.v("r"), binding_t(e), True))),
                ),
            ),
        )
    )


def retag_m(e, cv, type_, ret_inner):
    return unwrap_m(e, as_er(e, retag(e, cv, type_), cve_t(e)), ret_inner)


def cat_m(e, first, second, ret_inner):
    return unwrap_m(
        e,
        as_er(
            e,
            hf_rec(
                e,
                "h_cat",
                p("xx", xx(e)),
                p("loc", loc(e)),
                p("first", first),
                p("second", second),
            ),
            code_t(e),
        ),
        ret_inner,
    )


def setter_set(e, setter, binding, drop_modified):
    return bim(
        e,
        setter_t(e),
        "set",
        setter,
        rec_xl(e, p("new_binding", binding), p("drop_modified", drop_modified)),
    )


def consume_through_cell(e, inner, cell):
    """Host expression: the use of the binding `inner` through a `cellsetter` over the cell `cell` (a `bcell` holding
    it): the value, consumed by what takes it; what that moves out of the binding is recorded in the cell (its `get`
    after is the binding as that left it)."""
    return binding_use(e, inner, mk(e, "cellsetter", p("cell", cell)), code_none(e, loc(e)))


def _setter_current(e, setter, obj, none, some):
    """The wrapper the parent handle `setter` leads to now (as `get` finds it, an object of type `obj`): `some(it)`,
    or `none` where the parent leads nowhere."""
    return e.match_of(
        tm.setter_get(e, setter),
        "__g",
        None,
        p("none", none),
        p("some", some(reinterpret(e, e.v("__g"), obj))),
    )


def setter_set_inner(e, setter, obj, rebuild, drop_modified):
    """A wrapper binding's part setter `set`: the wrapper the parent handle `setter` leads to now (as `get` finds it,
    an object of type `obj`), rebuilt by `rebuild(current)` around the new inner binding and set through the parent;
    false where the parent leads nowhere. The rebuild reads what changes in the wrapper over its life from `current`,
    not from the fields the setter was made with: a part set after the whole moved must leave it moved."""
    return _setter_current(
        e, setter, obj, e.mb.as_(e.b(False), bool_t(e)), lambda cur: setter_set(e, setter, rebuild(cur), drop_modified)
    )


def setter_get_inner(e, setter, obj):
    """A wrapper binding's part setter `get`: the binding the parent handle `setter` leads to now, a wrapper of
    object type `obj` (its `inner` the wrapped binding), unwrapped; none where the parent leads nowhere."""
    return _setter_current(
        e,
        setter,
        obj,
        e.opt_none(binding_t(e)),
        lambda cur: e.opt_some(binding_t(e), e.call_m(cur, "inner", e.tup())),
    )


def binding_use(e, binding, setter, code):
    return bim(e, binding_t(e), "use", binding, rec_xl(e, p("setter", setter), p("code", code)))


def consumed(e):
    return e.call(e.mb.eval_binding_setter_consumed(), e.tup())


def drop_value(e, cv):
    return e.call(e.mb.eval_drop_value(), rec_xl(e, p("cv", cv)))


def dispatch(e, own_ids, fallback):
    branches = []
    for id_ in own_ids:
        branches.append((e.eq(a(e, "key"), id_), e.opt_some(e.mb.types_aspect(), outer(e))))
    return e.mb.if_of(branches, fallback)


def tr(e):
    """The borrow tracker: the module's lifetimes set."""
    return e.lower(e.v("tracker"))


def _mkind_t(e):
    return e.lower(e.fld(e.v("values"), "mkind_i"))


def path_t(e):
    """A borrow's path: the field keys from its root."""
    return e.list_type(e.mb.types_constkey())


def _path_add(e, path, key):
    """A new path: `path` with `key` appended."""
    return e.seq(
        e.let("__np", e.list_new(e.mb.types_constkey())),
        e.foreach(path, "__pc", e.push(e.v("__np"), e.v("__pc"))),
        e.push(e.v("__np"), key),
        e.ret(e.v("__np")),
    )


def bkind_t(e):
    """The borrow kind type (values.atz), at module level."""
    return e.fld(e.v("values"), "bkind_t")


def bk(e, mut):
    """A borrow kind value (in a host body): `bk_mut` or `bk_ref`."""
    return e.call(e.lower(e.fld(e.v("values"), "bk_mut" if mut else "bk_ref")), e.rec())


def is_mut(e, kind):
    """Whether the borrow kind `kind` is the mutable one."""
    return e.match_of(
        kind,
        "__k",
        None,
        p("mut", e.mb.as_(e.b(True), bool_t(e))),
        p("ref", e.mb.as_(e.b(False), bool_t(e))),
    )


def kind_eq(e, k1, k2):
    return e.eq(is_mut(e, k1), is_mut(e, k2))


def kind_min(e, k1, k2):
    """The weaker of two borrow kinds: mutable only when both are."""
    return e.if_else(and_b(e, is_mut(e, k1), is_mut(e, k2)), k1, bk(e, False))


def kind_above(e, asked, given):
    """Whether the kind `asked` wants more than the kind `given` allows (a mutable borrow of a shared reference)."""
    return and_b(e, is_mut(e, asked), e.not_(is_mut(e, given)))


def ms_is(e, mself, tag):
    """Whether the method self kind `mself` is the variant `tag` (`shared`, `mut`, `inherit`)."""
    return e.match_of(
        mself,
        "__m",
        e.mb.as_(e.b(False), bool_t(e)),
        p(tag, e.mb.as_(e.b(True), bool_t(e))),
    )


def mr_is_borrow(e, mresult):
    return e.match_of(
        mresult,
        "__r",
        None,
        p("borrow", e.mb.as_(e.b(True), bool_t(e))),
        p("value", e.mb.as_(e.b(False), bool_t(e))),
    )


def lb(e, kind, under, owned, declared, origin, path, held, level=None, loans=None, payload=None):
    """A borrow type (`lborrow`); `level` its declared level (a `lifetimes.func` input or output, else none), `loans`
    the loans it holds besides its origin's (a function's result: none else); `payload` marks a `match` payload read
    in place (`_payload_in_place`), whose binding is no root (`lbb`'s `alias`): what derives from it, the bound
    reference's provenance, is the matched place's (false for every other borrow, derived ones included)."""
    return e.mb.as_(
        mk(
            e,
            "lborrow",
            p("kind", kind),
            p("under", under),
            p("owned", owned),
            p("declared", declared),
            p("origin", origin),
            p("path", path),
            p("held", held),
            p("level", level if level is not None else e.opt_none(io_level_t(e))),
            p("loans", loans if loans is not None else e.list_new(loan_t(e))),
            p("payload", payload if payload is not None else e.b(False)),
        ),
        e.mb.eval_type(),
    )


def rref_t(e):
    """A root reference: a root binding's id in the tracker and the handle (`eval.binding_setter`) leading to the
    binding in a context, which resolves the root's current state there (its fork's)."""
    return e.rec(p("id", int_t(e)), p("setter", setter_t(e)))


def rref(e, id_, setter):
    return e.rec(p("id", id_), p("setter", setter))


def stake_t(e, module=False):
    """One stake of a reservation on a root: the reservation's id, the kind and the path borrowed, and where and how
    (`how`) it was registered, for the errors of a drop it outlives and of a use it refuses. In a body by default;
    `module` at module level (the kind unlowered, as `loan_t` does)."""
    kind = bkind_t(e) if module else e.lower(bkind_t(e))
    return e.rec(
        p("id", int_t(e)), p("kind", kind), p("path", path_t(e)), p("loc", e.types_loc()), p("how", e.mb.types_string())
    )


def rstate_t(e, module=False):
    """A root binding's own tracker state: its live stakes (a mutable record the binding object holds; a fork copies
    it, a merge unions the branches')."""
    return e.rec(p("stakes", e.list_type(stake_t(e, module))))


def state_copy(e, st):
    """Expression: a fork's copy of the root state `st`."""
    return e.call_m(tr(e), "state_copy", st)


def states_merge(e, self_st, others, obj, name):
    """Statements binding `name` to the merged root state of a binding (`self_st` this branch's) and its `others`
    (`obj` bindings, their `st` read): the union of the branches' stakes (tracker `state_merge`)."""
    return [
        e.let(name + "_o", e.list_new(rstate_t(e))),
        e.foreach(
            others,
            "o2",
            e.push(e.v(name + "_o"), e.call_m(reinterpret(e, e.v("o2"), obj), "st", e.tup())),
        ),
        e.let(name, e.call_m(tr(e), "state_merge", e.rec(p("self", self_st), p("others", e.v(name + "_o"))))),
    ]


def _reserve(e, root, path, kind):
    """Expression: a new reservation (a borrow of `kind` registered unchecked) of `path` of `root` (an `rref_t`); its
    id, an eresult (a reservation needs a live root)."""
    return e.call_m(
        tr(e),
        "reserve",
        e.rec(
            p("xx", xx(e)),
            p("loc", loc(e)),
            p("root", root),
            p("path", path),
            p("kind", kind),
            p("id", e.call_m(tr(e), "next_id", e.tup())),
        ),
    )


def load_held(e, root, path, ret_inner):
    """Statement value: the reservation id a reference made by a load (an access, a borrow binding's use) holds:
    shared, of `path` of `root` (the mutation it may lead to is checked at its use, two-phase); the method (yielding
    an eresult of `ret_inner`) leaves on an error."""
    return unwrap_m(e, _reserve(e, root, path, bk(e, False)), ret_inner)


def cast_held(e, kind, root, path, ret_inner):
    """Statement value: the reservation (an option) a borrow of `kind` made by a cast to a borrow type holds: of
    `path` of `root`, at the cast's kind. The borrow exists as a value from the cast on, so until it is consumed
    (converted, bound, held by a call, dropped) the root is not moved, dropped or used in a way the borrow excludes
    (a mutable one: any other use of a related path; `f(x as mut, x.move())`, `f(x as mut, x as ref)`: a call holds
    its arguments' borrows only once it has them all). The method (yielding an eresult of `ret_inner`) leaves on an
    error."""
    return e.opt_some(int_t(e), unwrap_m(e, _reserve(e, root, path, kind), ret_inner))


def opt_int_t(e):
    """The type of an optional id: a reservation a reference holds (none for no reservation), a level assigned."""
    return e.call(e.mb.types_option(), int_t(e))


def opt_level_t(e):
    """A lifetime level a reference carries (`lifetimes.input`): an int, none for a reference that has none. A level
    never leaves the body of the function it belongs to (a result leaves as a level-less borrow; a borrow is never
    stored in a field or element), so every level in a body is that function's own."""
    return e.call(e.mb.types_option(), int_t(e))


def io_level_t(e):
    """A borrow type's declared level: the level and whether the type is a function's output (else one of its inputs,
    or a call's result inside a body: what it carries)."""
    return e.rec(p("level", int_t(e)), p("output", bool_t(e)))


def opt_io_level_t(e):
    return e.call(e.mb.types_option(), io_level_t(e))


def loan_t(e, module=False):
    """A loan a value holds on a root besides its origin's (a function's result on its borrowed arguments' roots; a
    block landing on the roots of its arrivals other than its origin's): the root (an `rref_t`), the path borrowed,
    the kind it is borrowed as (the parameter's: a mutable borrow stays one while the result lives, whatever the
    result's kind; a landing's kind) and the id of that borrow in the tracker (registered where the value is made,
    ended where it is). In a body by default; `module` at module level."""
    kind = bkind_t(e) if module else e.lower(bkind_t(e))
    return e.rec(
        p("root", rref_t(e)), p("path", path_t(e)), p("kind", kind), p("id", int_t(e)), p("via", e.list_type(int_t(e)))
    )


def _loan_spec_t(e):
    """A loan to register (in a body): the root, the path, the kind and the payload bindings the borrowed argument
    reaches the root through (`origin_t`'s `via`)."""
    return e.rec(
        p("root", rref_t(e)), p("path", path_t(e)), p("kind", e.lower(bkind_t(e))), p("via", e.list_type(int_t(e)))
    )


def loans_release(e, loans):
    """Statement: the loans `loans` end (each its stake on its root; a root out of scope has nothing to end): their
    value is consumed, dropped or has become a binding's."""
    return e.foreach(
        loans,
        "__lu",
        e.seq(
            e.let(
                "__lun",
                e.call_m(
                    tr(e),
                    "unborrow",
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("root", e.fld(e.v("__lu"), "root")),
                        p("id", e.fld(e.v("__lu"), "id")),
                    ),
                ),
            )
        ),
    )


def loans_add(e, into, loans, var):
    """Statement: the loans of `loans` not yet in the list `into` (by id) are pushed onto it (`var` names the loop
    variables): the union of loan lists, a loan held under several ids kept under each (every id is a stake of its
    own; the branches of a merge register the same loan under their own ids)."""
    return e.foreach(
        loans,
        var,
        e.if_only(
            e.not_(tm.any_of(e, into, var + "x", e.eq(e.fld(e.v(var + "x"), "id"), e.fld(e.v(var), "id")), var + "l")),
            e.push(into, e.v(var)),
        ),
    )


def origin_t(e):
    """A reference's provenance: its root binding (an `rref_t`: the id and the handle resolving the root's state in
    the context of a use), the level it carries (inside a function made by `lifetimes.func`: reached from a parameter
    of that level; else none), and the payload bindings it reaches the root through (`via`, ids: Rust's `match &slot {
    Some(h) => .. }` binds `h` as a reborrow of `slot`'s place, no root of its own; each holds its borrow of the root,
    which what derives from it never conflicts with)."""
    return e.rec(p("root", rref_t(e)), p("level", opt_level_t(e)), p("via", e.list_type(int_t(e))))


def opt_origin_t(e):
    """The type of a reference's provenance: none for a reference nothing checks against."""
    return e.call(e.mb.types_option(), origin_t(e))


def origin_of(e, root, level=None, via=None):
    """The provenance (an option) rooted at `root` (an `rref_t`)."""
    return e.opt_some(
        origin_t(e),
        e.rec(
            p("root", root),
            p("level", level if level is not None else e.opt_none(int_t(e))),
            p("via", via if via is not None else e.list_new(int_t(e))),
        ),
    )


def origin_level(e, origin):
    """The level the provenance `origin` (one that has a root) carries, an option."""
    return e.fld(e.fld(origin, "value"), "level")


def no_origin(e):
    return e.opt_none(origin_t(e))


def has_origin(e, origin):
    return e.fld(origin, "is_some")


def origin_root(e, origin):
    """The root (an `rref_t`) of the provenance `origin` (one that has a root)."""
    return e.fld(e.fld(origin, "value"), "root")


def origin_via(e, origin):
    """The payload bindings the provenance `origin` (one that has a root) reaches its root through."""
    return e.fld(e.fld(origin, "value"), "via")


def opt_ty_t(e):
    """The type of an optional type: a reference's owned type, when its referent is an owned thing."""
    return e.call(e.mb.types_option(), ty(e))


def has_owned(e, owned):
    return e.fld(owned, "is_some")


def _unreserve(e, origin, held):
    """Statement: reservation `held` (an option) of the reference with provenance `origin` ends: its stake on the
    root (nothing when `held` is none: no reservation; a reservation always has a root)."""
    return e.if_only(
        e.fld(held, "is_some"),
        e.seq(
            e.let(
                "__rel",
                e.call_m(
                    tr(e),
                    "unborrow",
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("root", origin_root(e, origin)),
                        p("id", e.fld(held, "value")),
                    ),
                ),
            )
        ),
    )


def promote_m(e, origin, held, path, kind, how, ret_inner):
    """Statement value: the reference with provenance `origin` (one with a root) at `path`, holding reservation `held`
    (an option: none for a root's own reference, an owned binding's), becomes a borrow at `kind` (`how`: an argument,
    a receiver, carried) checked against the live borrows (tracker `borrow_as`), under the reservation's own id (the
    type goes on naming it) or, holding none, a new one; the id."""
    return e.seq(
        e.let("__pid", e.if_else(e.fld(held, "is_some"), e.fld(held, "value"), e.call_m(tr(e), "next_id", e.tup()))),
        e.let(
            "__pb",
            unwrap_m(
                e,
                e.call_m(
                    tr(e),
                    "borrow_as",
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("root", origin_root(e, origin)),
                        p("from", held),
                        p("to", e.v("__pid")),
                        p("path", path),
                        p("kind", kind),
                        p("via", origin_via(e, origin)),
                        p("how", e.s(how)),
                    ),
                ),
                ret_inner,
            ),
        ),
        e.ret(e.v("__pid")),
    )


def level_view(e, under, owned, root, ret_inner):
    """Statement value: the view of a level reference cast from a root binding's reference (lifetimes.atz's owner
    binding, destructor.atz's owned binding): a shared borrow of `under` (`owned`: the root's owned type when `under`
    is its under, an option) rooted at `root` (an `rref_t`), holding the cast's reservation (the method, yielding an
    eresult of `ret_inner`, leaves on an error)."""
    return lb(
        e,
        bk(e, False),
        under,
        owned,
        e.b(True),
        origin_of(e, root),
        empty_path(e),
        cast_held(e, bk(e, False), root, empty_path(e), ret_inner),
    )


def reservation_end(e, typ):
    """Statement: the reservation the borrow type `typ` holds ends (nothing when it holds none): its value is consumed
    by host code deriving another borrow from its provenance (which registers its own when bound)."""
    return _unreserve(e, lb_acc(e, typ, "origin"), lb_acc(e, typ, "held"))


def is_output(e, io_level):
    """Whether the declared level `io_level` (an option) is a function's output."""
    return and_b(e, e.fld(io_level, "is_some"), e.fld(io_level, "value", "output"))


def level_within(e, level, io_level):
    """Whether the carried level `level` (an option) is at or before the declared level `io_level`."""
    return and_b(
        e,
        e.fld(level, "is_some"),
        e.not_(e.mb.operator_gt(e.fld(level, "value"), e.fld(io_level, "level"))),
    )


def carried_level(e, origin, io_level):
    """The level a reference carries: its provenance's (reached from a parameter), else its own declared level when
    that is not an output (a call's result inside a body), else none."""
    return e.if_else(
        has_origin(e, origin),
        origin_level(e, origin),
        e.if_else(
            and_b(e, e.fld(io_level, "is_some"), e.not_(e.fld(io_level, "value", "output"))),
            e.opt_some(int_t(e), e.fld(io_level, "value", "level")),
            e.opt_none(int_t(e)),
        ),
    )


def lb_acc(e, typ, field):
    return acc(e, xx(e), typ, "lb_m", field)


def _view_m(e):
    """elem-view.atz's view interface (the module binds the imported `elem_view`), in a body one level down."""
    return e.lower(e.fld(e.v("elem_view"), "view_m"))


def is_view_of(e, typ, under_):
    """Whether `typ` is an element view (elem-view.atz) over `under_`, or over an owner type (`owner_m`) reading as
    `under_` (an element that is an owned union, viewed as its tuple): the place of an element its container holds,
    which a borrow of `under_` borrows as it is."""
    return and_b(
        e,
        has_b(e, xx(e), typ, _view_m(e)),
        or_b(
            e,
            is_equal(e, xx(e), under_, bim0(e, _view_m(e), "under", lookup_v(e, xx(e), typ, _view_m(e)))),
            is_owner_over(e, bim0(e, _view_m(e), "under", lookup_v(e, xx(e), typ, _view_m(e))), under_),
        ),
    )


def is_owner_over(e, under_, dest_under):
    """Whether `under_` is an owner type (`owner_m`) whose under is `dest_under`: a reference to it reads as that
    (an owned union's view over its tuple), so a borrow over `dest_under` takes it as it is."""
    return and_b(
        e,
        has(e, xx(e), under_, "owner_m"),
        is_equal(e, xx(e), acc(e, xx(e), under_, "owner_m", "under"), dest_under),
    )


def is_lb_over(e, under_, dest):
    """Whether `dest` is a borrow type over `under_`, over a type it converts to (an upcast), over what `under_` reads
    as when it is an owner (`is_owner_over`) or, `under_` an element view, over the viewed type (the element's place
    borrowed)."""
    return and_b(
        e,
        is_lb(e, dest),
        or_b(
            e,
            or_b(
                e,
                is_equal(e, xx(e), under_, lb_acc(e, dest, "under")),
                type_can_convert(e, xx(e), loc(e), under_, lb_acc(e, dest, "under")),
            ),
            or_b(
                e,
                is_owner_over(e, under_, lb_acc(e, dest, "under")),
                is_view_of(e, under_, lb_acc(e, dest, "under")),
            ),
        ),
    )


def _is_runtime(e, cv):
    """Whether the value of `cv` is a runtime value (one a reference can be retagged over), not a constant
    (values.atz's `is_runtime_value`)."""
    return e.call(
        e.lower(e.fld(e.v("values"), "is_runtime_value")),
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", cv)),
    )


OPERATORS = [
    "add",
    "sub",
    "mul",
    "div",
    "mod",
    "and",
    "or",
    "xor",
    "shl",
    "shr",
    "ushr",
    "eq",
    "ne",
    "lt",
    "le",
    "gt",
    "ge",
    "neg",
    "bit_not",
]


def is_operator_key(e, key):
    """Whether the aspect key `key` is an operator's."""
    r = e.eq(key, tm.op_id(e, OPERATORS[0]))
    for op_ in OPERATORS[1:]:
        r = or_b(e, r, e.eq(key, tm.op_id(e, op_)))
    return r


def ref_i(e):
    """The compiler's reference aspect (`eval.aspect_reference`, docs/borrows-per-target-2026-11-20.md): what a target
    type answers for its places, and all the library asks of the target about a reference: `ref_type`, `is_place`,
    `make`, `read`, `write`, `materialize`. The library holds no runtime model of a reference."""
    return e.mb.eval_aspect_reference()


def has_ref(e, under):
    """Whether the target's places of type `under` can be referenced (the type answers the reference aspect): only
    then are there borrows of them."""
    return has_b(e, xx(e), under, ref_i(e))


def ref_kind(e, kind):
    """The compiler's reference kind of the borrow kind `kind` (values.atz's `bk_ref`/`bk_mut`; a constant kind is
    widened to the kind type first: a match sees both variants)."""
    return e.match_of(
        e.mb.as_(kind, e.lower(bkind_t(e))),
        "__k",
        None,
        p("mut", e.mb.eval_reference_kind_mut()),
        p("ref", e.mb.eval_reference_kind_ref()),
    )


def _ref_call(e, method, typ, cv, *fields):
    """The reference aspect of the type `typ`'s `method` on `{xx, loc, cv, fields...}`."""
    return bim(e, ref_i(e), method, lookup_v(e, xx(e), typ, ref_i(e)), rec_xl(e, p("cv", cv), *fields))


def ref_type(e, under, kind):
    """The target's type of a reference to an `under` place at `kind` (the aspect's `ref_type`): what a borrow of
    such a place is to the target (its storage, size, alignment, zero: `_lborrow`'s dispatch)."""
    return bim(
        e,
        ref_i(e),
        "ref_type",
        lookup_v(e, xx(e), under, ref_i(e)),
        e.rec(p("xx", xx(e)), p("kind", ref_kind(e, kind))),
    )


def ref_is_place(e, under, cv):
    """Whether the runtime value `cv` (of `under`, which it is retagged to) is a place the target can reference (the
    aspect's `is_place`: what `make` accepts at some kind; a temporary is not). Asked before `make` where a value that
    is not a place is not an error but a plain value: `make`'s own errors are then the target's refusals, and
    propagate."""
    return bim(
        e,
        ref_i(e),
        "is_place",
        lookup_v(e, xx(e), under, ref_i(e)),
        e.rec(p("xx", xx(e)), p("cv", retag(e, cv, under))),
    )


def as_ref(e, under, cv, kind):
    """The borrow value `cv` without its code (grafted, it would run again) as the target's reference type."""
    return retag(e, cv_of(e, code_none(e, loc(e)), cve_value(e, cv)), ref_type(e, under, kind))


def ref_make_er(e, under, cv, kind):
    """eresult(cve): the reference at `kind` to the place `cv` (a value of `under`, which it is retagged to), a value
    of the reference type over `under` (`ref_type`: the aspect's `make`); an error for a type the target cannot
    reference, a constant, or what the target refuses (a value that is not a place: a temporary, nothing to borrow).
    `cv` is evaluated once."""
    no_ref = err_cve(
        e,
        loc(e),
        e.cat(e.s("borrow: "), ty_desc(e, under), e.s(" cannot be referenced on this target: it cannot be borrowed")),
    )
    constant = err_cve(
        e,
        loc(e),
        e.cat(e.s("borrow: a constant "), ty_desc(e, under), e.s(" is not a place: it cannot be borrowed")),
    )
    make = _ref_call(e, "make", under, retag(e, e.v("__lac"), under), p("kind", ref_kind(e, kind)))
    return e.mb.labeled(
        "__la",
        e.seq(
            e.let("__lac", cv),
            e.mb.return_to(
                "__la",
                e.if_else(
                    e.not_(has_ref(e, under)),
                    no_ref,
                    e.if_else(e.not_(_is_runtime(e, e.v("__lac"))), constant, make),
                ),
            ),
        ),
    )


def ref_make_m(e, under, cv, kind, type_, ret_inner):
    """Statement value: the reference to the place `cv` (`ref_make_er`) as a value of the borrow type `type_`; the
    errors leave the method."""
    return retag_m(e, unwrap_m(e, ref_make_er(e, under, cv, kind), ret_inner), type_, ret_inner)


def is_ref_place(e, under, cv, kind):
    """Whether the borrow value `cv` (of a reference type over `under` at `kind`) is itself held at a place (a
    composite's part where the composite stores it): the reference type's own `is_place` over it. A reference type
    the target cannot reference holds no borrow at a place."""
    rt = ref_type(e, under, kind)
    return and_b(e, has_ref(e, rt), ref_is_place(e, rt, cv))


def ref_read_er(e, under, cv, kind):
    """eresult(cve): the place the borrow `cv` (a value of the reference type over `under` at `kind`) denotes, as a
    value of `under` (the aspect's `read`); the result is `cv`'s code, then the read's. `cv` is evaluated once."""
    return e.mb.labeled(
        "__ld",
        e.seq(
            e.let("__ldi", cv),
            e.mb.return_to(
                "__ld",
                e.match_er(
                    _ref_call(e, "read", under, as_ref(e, under, e.v("__ldi"), kind)),
                    "__ldp",
                    e.match_er(
                        code_seq(e, cve_code(e, e.v("__ldi")), cve_code(e, e.v("__ldp"))),
                        "__ldc",
                        as_er(e, retag(e, cv_of(e, e.v("__ldc"), cve_value(e, e.v("__ldp"))), under), cve_t(e)),
                        e.eresult_errs(cve_t(e), e.v("__ldc")),
                    ),
                    e.eresult_errs(cve_t(e), e.v("__ldp")),
                ),
            ),
        ),
    )


def ref_read_m(e, under, cv, kind, ret_inner):
    """Statement value: the place the borrow `cv` denotes (`ref_read_er`); the errors leave the method."""
    return unwrap_m(e, ref_read_er(e, under, cv, kind), ret_inner)


def ref_write_er(e, under, cv, kind, value):
    """eresult(code): the place the mutable borrow `cv` denotes replaced by `value` (the aspect's `write`: an error
    where the target cannot reach the place through the reference); the result is `cv`'s code, then the store's.
    `cv` is evaluated once."""
    return e.mb.labeled(
        "__lw",
        e.seq(
            e.let("__lwi", cv),
            e.mb.return_to(
                "__lw",
                e.match_er(
                    _ref_call(e, "write", under, as_ref(e, under, e.v("__lwi"), kind), p("value", value)),
                    "__lwc",
                    code_seq(e, cve_code(e, e.v("__lwi")), e.v("__lwc")),
                    e.eresult_errs(code_t(e), e.v("__lwc")),
                ),
            ),
        ),
    )


def ref_materialize_er(e, under, cv, kind):
    """eresult(cve): the borrow `cv` as the target keeps it past the expression it was made in (the aspect's
    `materialize`: bound, passed, returned, stored or carried out of a block; an error for a reference the target
    cannot keep), a value of the reference type over `under` at `kind` whose code is `cv`'s, then the
    materialization's. The library asks it at those points and nowhere else: an in-place use never materializes.
    `cv` is evaluated once."""
    return e.mb.labeled(
        "__lm",
        e.seq(
            e.let("__lmi", cv),
            e.mb.return_to(
                "__lm",
                e.match_er(
                    _ref_call(
                        e, "materialize", under, as_ref(e, under, e.v("__lmi"), kind), p("kind", ref_kind(e, kind))
                    ),
                    "__lmp",
                    e.match_er(
                        code_seq(e, cve_code(e, e.v("__lmi")), cve_code(e, e.v("__lmp"))),
                        "__lmc",
                        as_er(e, cv_of(e, e.v("__lmc"), cve_value(e, e.v("__lmp"))), cve_t(e)),
                        e.eresult_errs(cve_t(e), e.v("__lmc")),
                    ),
                    e.eresult_errs(cve_t(e), e.v("__lmp")),
                ),
            ),
        ),
    )


def ref_materialize_m(e, under, cv, kind, type_, ret_inner):
    """Statement value: the borrow `cv` kept (`ref_materialize_er`) as a value of the borrow type `type_`; the errors
    leave the method."""
    return retag_m(e, unwrap_m(e, ref_materialize_er(e, under, cv, kind), ret_inner), type_, ret_inner)


def use_m(e, origin, path, kind, held, ret_inner, what=""):
    """Statement value: the borrow check of a temporary `kind` use (h_use) by the holder of reservation `held` (an
    option), leaving the method on an error; `what` names the operation in the error."""
    return unwrap_m(
        e,
        as_er(
            e,
            hf_rec(
                e,
                "h_use",
                p("xx", xx(e)),
                p("loc", loc(e)),
                p("origin", origin),
                p("path", path),
                p("kind", kind),
                p("held", held),
                p("what", e.s(what)),
            ),
            e.mb.types_int_box(),
        ),
        ret_inner,
    )


def wrap_m(e, r, cap, origin, path, key, held, loans, ret_inner):
    """Statement value: `h_wrap` of the access result `r`, given the accessed reference's provenance and the loans it
    holds (`loans`: a `lifetimes.call_of` result's, which the reference reached from it holds from here on)."""
    return unwrap_m(
        e,
        as_er(
            e,
            hf_rec(
                e,
                "h_wrap",
                p("xx", xx(e)),
                p("loc", loc(e)),
                p("r", r),
                p("cap", cap),
                p("origin", origin),
                p("path", path),
                p("key", key),
                p("held", held),
                p("loans", loans),
            ),
            cve_t(e),
        ),
        ret_inner,
    )


def branch_check(e, c, others, obj, differs, msg):
    """Statement of a binding's `merge` (the `others` being `obj` bindings): the first branch `o` (the other
    binding) for which `differs(o)` adds the error `msg` to the expr_err list `c` (`tm.gather_let`)."""
    label = c + "_bc"
    return e.mb.labeled(
        label,
        e.seq(
            e.foreach(
                others,
                "o",
                e.if_only(
                    differs(reinterpret(e, e.v("o"), obj)),
                    tm.fail_collect(e, c, e.mb.return_label(label))(msg),
                ),
            ),
        ),
    )


def inner_merge(e, c):
    """The statement of a binding's `merge` merging its inner binding with `inners` (`inners_let`): `m`, a part of
    the expr_err list `c` (`tm.part_opt`; read it by `tm.part_value` after `tm.fail_gathered`)."""
    return tm.part_opt(
        e,
        c,
        "m",
        binding_t(e),
        lambda fail: [
            e.let(
                "m",
                tm.unwrap_or(
                    e,
                    bim(e, binding_t(e), "merge", in_(e, "inner"), rec_xl(e, p("others", e.v("inners")))),
                    fail,
                ),
            )
        ],
    )


def inners_let(e, others, obj):
    """Statements binding `inners`, the inner bindings of the `others` (`obj` bindings) of a binding's `merge`."""
    return [
        e.let("inners", e.list_new(binding_t(e))),
        e.foreach(others, "o", e.push(e.v("inners"), e.call_m(reinterpret(e, e.v("o"), obj), "inner", e.tup()))),
    ]


def field_stmts(e, label, name, read):
    """The statements of a const function's argument field part (`tm.part_opt`): `<name>cv`, the field `name` of
    `fields`, which must have a value, then `read(fail)`; `label` names the function in the errors."""

    def stmts(fail):
        return [
            e.let(name + "cv", tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s(name)), fail)),
            e.if_only(e.not_(cve_has(e, e.v(name + "cv"))), fail(label + ": " + name + " has no value")),
            *read(fail),
        ]

    return stmts


def fail_result(e, ret_inner):
    """The `fail` of a method body (label `m`) returning an eresult of `ret_inner`: its error result."""
    return tm.Fail(
        lambda msg: ret_m(e, e.eresult_err(ret_inner, loc(e), e.s(msg) if isinstance(msg, str) else msg)),
        lambda errs: ret_m(e, e.eresult_errs(ret_inner, errs)),
        True,
    )


def root_drop_er(e, state, what):
    """The tracker's check that the root binding whose state is `state` (its own: the binding's handle no longer
    leads to it while it drops) may be dropped, moved or reassigned (`what`: a Python string or a string expression),
    an eresult."""
    return e.call_m(
        tr(e),
        "root_drop",
        e.rec(p("loc", loc(e)), p("state", state), p("what", e.s(what) if isinstance(what, str) else what)),
    )


def root_drop_m(e, state, what, ret_inner):
    """Statement value: the tracker's check that the root binding whose state is `state` may be dropped, moved or
    reassigned (`what`)."""
    return unwrap_m(e, root_drop_er(e, state, what), ret_inner)


def escape_refused(e, typ):
    """values.atz's `escape` of a tracked reference of type `typ`: the error (a frame made by a coroutine's `new` or
    `init` would hold the borrow for as long as the frame lives, which nothing bounds)."""
    return e.eresult_err(
        e.tup(),
        a(e, "loc"),
        e.cat(
            e.s("borrow: a coroutine frame made by new or init can be spawned or stored, so it cannot hold this "),
            ty_desc(e, typ),
            e.s(": await the coroutine in place (its call), which lends the borrow for the await"),
        ),
    )


def plain_refused(e, owned, under):
    """The error text for a reference to an owned thing converted to its plain under type."""
    return e.cat(
        e.s("borrow: a reference to "),
        ty_desc(e, owned),
        e.s(" cannot become a plain "),
        ty_desc(e, under),
        e.s(" (the plain value could outlive the borrow): declare a ref or mut of the owned type there, or move() the"),
        e.s(" owner"),
    )


def is_raw_key(e, key):
    """Whether the constkey `key` is the sys-only `raw` key (`raw_key`, a unique the sys surface exports: no other
    module can name the field)."""
    return e.eq(key, e.mb.as_(e.lower(e.v("raw_key")), e.mb.types_constkey()))


def empty_path(e):
    return e.list_new(e.mb.types_constkey())


def raw_method(e, under, self_cv, origin, path, held):
    """The sys key's `raw` method value of a reference to an owned thing (`braw` over the reference's provenance)."""
    return cv_of(
        e,
        code_none(e, loc(e)),
        e.call(
            e.eval_builtin("value_empty"),
            mk(
                e,
                "braw",
                p("under", under),
                p("self", self_cv),
                p("origin", origin),
                p("path", path),
                p("held", held),
            ),
        ),
    )


def _braw(e, x):
    """`braw`: the sys key's `raw` method of a reference to an owned thing. Its call is a shared use of the referent that
    yields the plain under value, unchecked from there on (nothing relates it to the owner any more): for a record
    field, a closure capture or a global typed as the raw pointer, whose holder keeps the owner alive while it is
    used. Besides a host import's argument it is the one way a reference becomes plain, so `raw` finds every
    such place."""
    no = e.mb.as_(e.b(False), bool_t(e))
    self_type(
        e,
        x,
        "braw",
        e.cat(e.s("raw of "), ty_desc(e, in_(e, "under"))),
        e.aspect_dispatch(asp_id(e, "function")),
        no,
        cast_to_panic(e),
        no,
        cast_to_panic(e),
        no,
    )
    x.append(
        e.impl_interface(
            e.v("braw"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let(
                        "__u",
                        use_m(
                            e,
                            in_(e, "origin"),
                            in_(e, "path"),
                            bk(e, False),
                            in_(e, "held"),
                            cve_t(e),
                            "raw call",
                        ),
                    ),
                    _unreserve(e, in_(e, "origin"), in_(e, "held")),
                    e.ret(ok_cve(e, retag_m(e, in_(e, "self"), in_(e, "under"), cve_t(e)))),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def _lbun(e, x):
    """`lbun`: the sys-only unchecked borrow type over the borrow type `lb` (lifetimes-sys.atz's `unchecked(B)`):
    casting a plain value of `lb`'s under type (one that does not drop: nothing would destroy it) to it yields the
    borrow, a fresh root nothing checks against (a pointer a foreign library hands out, a raw handle a sys layer
    keeps). Nothing else converts a plain value into a borrow, so above the sys layers every borrow is checked."""
    x.append(e.impl_interface(e.v("lbun"), t(e, "lbun_m"), p("lb", in_(e, "lb"))))

    def under():
        return lb_acc(e, in_(e, "lb"), "under")

    self_type(
        e,
        x,
        "lbun",
        e.cat(e.s("unchecked "), ty_desc(e, in_(e, "lb"))),
        dispatch(e, [e.lower(e.v("lbun_m_id"))], e.opt_none(e.mb.types_aspect())),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    is_equal(e, xx(e), under(), a(e, "source_type")),
                    e.not_(has_b(e, xx(e), a(e, "source_type"), drop_i(e))),
                )
            ),
        ),
        body(
            e,
            e.ret(
                ok_cve(e, ref_make_m(e, under(), a(e, "cv"), lb_acc(e, in_(e, "lb"), "kind"), in_(e, "lb"), cve_t(e)))
            ),
        ),
        e.mb.as_(e.b(False), bool_t(e)),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "lbun_m"),
                    is_equal(e, xx(e), in_(e, "lb"), acc(e, xx(e), a(e, "other"), "lbun_m", "lb")),
                )
            ),
        ),
    )


def delegate_field(e, x, obj, under, missing, wrap=None, prelude=(), read=None):
    """The field aspect of a wrapper or reference type `obj` over its under type: the `prelude` statements first
    (keys the type answers itself, each ending the method with a return), then the under type's field over the
    value read as the under (`read(cv)`, a statement value; retagged by default: a wrapper is its under's
    representation), the result through `wrap` (a reference gives it its provenance). `under()` names the under
    type; `missing` is the error when the under has no fields."""

    def result(r):
        return wrap(r) if wrap else r

    x.append(
        e.impl_interface(
            e.v(obj),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    *prelude,
                    e.let("uf", lookup(e, xx(e), under(), asp_iface(e, "field"))),
                    e.if_only(
                        e.not_(e.fld(e.v("uf"), "is_some")),
                        ret_m(e, err_cve(e, loc(e), missing)),
                    ),
                    e.let(
                        "v",
                        retag_m(e, a(e, "value"), under(), cve_t(e)) if read is None else read(a(e, "value")),
                    ),
                    e.let(
                        "r",
                        unwrap_cve_m(
                            e,
                            bim(
                                e,
                                asp_iface(e, "field"),
                                "field",
                                e.fld(e.v("uf"), "value"),
                                rec_xl(e, p("value", e.v("v")), p("key", a(e, "key"))),
                            ),
                        ),
                    ),
                    e.ret(ok_cve(e, result(e.v("r")))),
                ),
            ),
        )
    )


def lunion_dispatch(e, under, cap, origin, path, held, loans, owned=None, through=False):
    """A dispatch branch of a reference type: `match` on it, when its under type has a union aspect (else, with
    `owned`, an option of the owner type, when the owner has one: a borrowed owned union reads as its tuple), goes to
    a `lunion` over that aspect (resolved here, where the context is at hand) carrying the reference's provenance.
    `through`: the reference is a borrow (the pointer to an `under` place, which the match reads), else it is the
    under's representation (an owned root's reference, read in place).
    """
    union_t = asp_iface(e, "union")
    owner_has = (
        and_b(e, has_owned(e, owned), has_b(e, xx(e), e.fld(owned, "value"), union_t))
        if owned is not None
        else e.mb.as_(e.b(False), bool_t(e))
    )
    inner = (
        e.if_else(
            has_b(e, xx(e), under, union_t),
            lookup_v(e, xx(e), under, union_t),
            lookup_v(e, xx(e), e.fld(owned, "value"), union_t),
        )
        if owned is not None
        else lookup_v(e, xx(e), under, union_t)
    )
    return (
        and_b(
            e,
            e.eq(a(e, "key"), asp_id(e, "union")),
            or_b(e, has_b(e, xx(e), under, union_t), owner_has),
        ),
        e.opt_some(
            e.mb.types_aspect(),
            mk(
                e,
                "lunion",
                p("inner", inner),
                p("through", e.opt_some(ty(e), under) if through else e.opt_none(ty(e))),
                p("cap", cap),
                p("origin", origin),
                p("path", path),
                p("held", held),
                p("loans", loans),
            ),
        ),
    )


def _payload_in_place(e, w):
    """The payload reference `w` (h_wrap's result, a variable) of a `match` on a reference, read in place: a borrow is
    marked a payload (`lb`'s `payload`), so the case binds it as a reborrow of the matched place (Rust's
    `match &slot { Some(h) => .. }` binding `h: &P`, `&mut P` through a mutable place: no root of its own, `lbb`'s
    `alias`), which the arm can yield; a reference to an element view (elem-view.atz: a payload whose parts drop, read
    in place in the matched union's storage) is declared too, so the case binds it as the borrow it is: a view is
    never copied out. Any other payload is `w` as it is."""
    wt = cve_type(e, w)
    return e.if_else(
        has(e, xx(e), wt, "lb_m"),
        retag(
            e,
            w,
            lb(
                e,
                lb_acc(e, wt, "kind"),
                lb_acc(e, wt, "under"),
                lb_acc(e, wt, "owned"),
                or_b(e, lb_acc(e, wt, "declared"), has_b(e, xx(e), lb_acc(e, wt, "under"), _view_m(e))),
                lb_acc(e, wt, "origin"),
                lb_acc(e, wt, "path"),
                lb_acc(e, wt, "held"),
                level=lb_acc(e, wt, "level"),
                loans=lb_acc(e, wt, "loans"),
                payload=e.b(True),
            ),
        ),
        w,
    )


def _lunion_impl(e, x):
    """`lunion`: the union aspect (`match`) of a reference: the under type's aspect `inner` over the base read as
    the under (a borrow's place: `through`, the type it points at; else as it is: the under type reads it in place),
    the extracted payload given the reference's provenance at `*` (a payload read in place as an element view bound
    as that borrow: `_payload_in_place`).
    """

    def base_stmts():
        """Statements binding `bd`, the base read as the under: a borrow's place (the dereference's code alone in
        `bd`: the base's own code is the match's), else the base as it is; `bb` the base the under's aspect reads."""
        return [
            e.let(
                "bd",
                e.if_else(
                    e.fld(in_(e, "through"), "is_some"),
                    ref_read_m(
                        e,
                        e.fld(in_(e, "through"), "value"),
                        cv_of(e, code_none(e, loc(e)), cve_value(e, a(e, "base"))),
                        in_(e, "cap"),
                        cve_t(e),
                    ),
                    a(e, "base"),
                ),
            ),
            # the base the under's aspect reads: a borrow's place without the dereference's code (the result is
            # preceded by it, `after_deref`: an aspect may carry its base's code into its result or not)
            e.let(
                "bb",
                e.if_else(
                    e.fld(in_(e, "through"), "is_some"),
                    cv_of(e, code_none(e, loc(e)), cve_value(e, e.v("bd"))),
                    e.v("bd"),
                ),
            ),
        ]

    def after_deref(r):
        """The result `r` (a variable: it is read twice) after the dereference's code (none for a base as it is)."""
        return e.if_else(
            e.fld(in_(e, "through"), "is_some"),
            cv_of(e, unwrap_m(e, code_seq(e, cve_code(e, e.v("bd")), cve_code(e, r)), cve_t(e)), cve_value(e, r)),
            r,
        )

    def call(method):
        return unwrap_cve_m(
            e,
            bim(
                e,
                asp_iface(e, "union"),
                method,
                in_(e, "inner"),
                rec_xl(e, p("base", e.v("bb")), p("variant_index", a(e, "variant_index"))),
            ),
        )

    x.append(
        e.impl_interface(
            e.v("lunion"),
            asp_iface(e, "union"),
            p("variants", bim0(e, asp_iface(e, "union"), "variants", in_(e, "inner"))),
            p(
                "test",
                body(e, *base_stmts(), e.let("r", call("test")), e.ret(ok_cve(e, after_deref(e.v("r"))))),
            ),
            p(
                "extract",
                body(
                    e,
                    *base_stmts(),
                    e.let("rx", call("extract")),
                    e.let("r", after_deref(e.v("rx"))),
                    e.let(
                        "w",
                        wrap_m(
                            e,
                            e.v("r"),
                            in_(e, "cap"),
                            in_(e, "origin"),
                            in_(e, "path"),
                            e.dstr("*"),
                            in_(e, "held"),
                            in_(e, "loans"),
                            cve_t(e),
                        ),
                    ),
                    e.ret(ok_cve(e, _payload_in_place(e, e.v("w")))),
                ),
            ),
        )
    )


def _host_fns(e, x):
    def xl():
        return [p("xx", e.types_expr_context()), p("loc", e.types_loc())]

    fn_def(
        e,
        x,
        TARGET,
        "h_cat",
        e.rec(*xl(), p("first", code_t(e)), p("second", code_t(e))),
        code_t(e),
    )
    fn_fails(e, "h_cat")
    fn_impl(
        e,
        x,
        "h_cat",
        body(
            e,
            e.if_only(e.not_(is_target_code(e, a(e, "first"))), ret_m(e, a(e, "second"))),
            e.if_only(e.not_(is_target_code(e, a(e, "second"))), ret_m(e, a(e, "first"))),
            e.ret(
                must(
                    e,
                    bim(
                        e,
                        e.mb.eval_target(),
                        "seq",
                        e.fld(xx(e), "target"),
                        e.rec(
                            p("loc", loc(e)),
                            p(
                                "entries",
                                e.list_new(code_t(e), a(e, "first"), a(e, "second")),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )

    # h_use({xx, loc, origin, path, kind, held, what}): a temporary `kind` use of a reference holding reservation
    # `held` (an option): checked against the other live borrows of its root when it has one.
    fn_def(
        e,
        x,
        TARGET,
        "h_use",
        e.rec(
            *xl(),
            p("origin", opt_origin_t(e)),
            p("path", path_t(e)),
            p("kind", bkind_t(e)),
            p("held", opt_int_t(e)),
            p("what", e.mb.types_string()),
        ),
        int_t(e),
    )
    fn_fails(e, "h_use", boxed=e.mb.types_int_box())
    fn_impl(
        e,
        x,
        "h_use",
        body(
            e,
            e.if_only(e.not_(has_origin(e, a(e, "origin"))), ret_m(e, e.int_of(0))),
            e.ret(
                must(
                    e,
                    e.call_m(
                        tr(e),
                        "use_check",
                        e.rec(
                            p("xx", xx(e)),
                            p("loc", loc(e)),
                            # resolved in the body's current context: a reference made before a fork is used
                            # inside a branch against that branch's state, never the state it was made in
                            p("root", origin_root(e, a(e, "origin"))),
                            p("path", a(e, "path")),
                            p("kind", a(e, "kind")),
                            p("except", a(e, "held")),
                            p("via", origin_via(e, a(e, "origin"))),
                            p("what", a(e, "what")),
                        ),
                    ),
                )
            ),
        ),
    )
    # h_wrap({xx, loc, r, cap, origin, path, key, held, loans}): the result `r` of a field access, element
    # access or match on a reference, given the reference's provenance: a bound method becomes a tracked method
    # (`lmeth`), a borrow place a reference at the path extended by `key` (its kind narrowed to `cap`), any other
    # runtime place a plain reference at that path (an owned part a borrow of its owner at the path), a runtime
    # temporary that drops an error (a borrow needs a place), else itself (a constant stays what it is, a temporary
    # that does not drop is a plain value). A reference to a place with a root holds a reservation from here on,
    # derived from the accessed reference's (`held`, ended here: a chain of accesses narrows one reservation to the
    # part reached) or new for a root's own reference (an owned binding's). The loans the accessed
    # reference holds (`loans`: a `lifetimes.call_of` result's, consumed by the access) are the result's when it is a
    # reference (or a tracked method), ending where it ends (consumed, assigned through, bound, dropped), and end here
    # when it is a plain value (a match arm binding nothing ends them in that arm: a payload-less variant's payload is
    # a unit value). Every result is a value (field and element accessors, borrow-returning methods and union
    # `extract` all yield one): one without is a static error.
    fn_def(
        e,
        x,
        TARGET,
        "h_wrap",
        e.rec(
            *xl(),
            p("r", cve_t(e)),
            p("cap", bkind_t(e)),
            p("origin", opt_origin_t(e)),
            p("path", path_t(e)),
            p("key", e.mb.types_constkey()),
            p("held", opt_int_t(e)),
            p("loans", e.list_type(loan_t(e, module=True))),
        ),
        cve_t(e),
    )
    fn_fails(e, "h_wrap")

    def hold(tracked, path):
        """Expression (in h_wrap): the reservation the wrapped reference holds when it would bind tracked (`tracked`)
        and has a root: a new one derived from the one passed in (tracker `derive`: a shared stake on the access's
        path `path`; the loans the reference holds, a block landing's other roots, stay its as they are), which ends
        (the reference it came from is consumed by this access, so what stays reserved is only the part reached);
        otherwise none, and the one passed in ends (a plain result is a copy nothing checks).
        """
        return e.if_else(
            and_b(
                e,
                tracked,
                and_b(e, has_origin(e, a(e, "origin")), _is_runtime(e, a(e, "r"))),
            ),
            e.mb.labeled(
                "hn",
                e.seq(
                    e.let("__hd", e.call_m(tr(e), "next_id", e.tup())),
                    e.let(
                        "__hdr",
                        must(
                            e,
                            e.call_m(
                                tr(e),
                                "derive",
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("root", origin_root(e, a(e, "origin"))),
                                    p("from", a(e, "held")),
                                    p("id", e.v("__hd")),
                                    p("path", path),
                                    p("kind", bk(e, False)),
                                    p("ext", _path_add(e, empty_path(e), a(e, "key"))),
                                    p("how", e.s("reached")),
                                ),
                            ),
                        ),
                    ),
                    _unreserve(e, a(e, "origin"), a(e, "held")),
                    e.mb.return_to("hn", e.opt_some(int_t(e), e.v("__hd"))),
                ),
            ),
            e.mb.labeled(
                "hz",
                e.seq(
                    _unreserve(e, a(e, "origin"), a(e, "held")),
                    e.mb.return_to("hz", e.opt_none(int_t(e))),
                ),
            ),
        )

    def not_place_err():
        """Statement (in h_wrap): the error for an owned result (`rt` its owner type) that is not a place (a
        borrow-result method's body yielding an owned value by value, a temporary): a borrow needs a place. Asked
        (`ref_is_place`) before `make`, whose own errors are then the target's refusals."""
        return tm.fail_err(
            e,
            loc(e),
            e.cat(
                e.s("borrow: "),
                ty_desc(e, e.v("rt")),
                e.s(" reached through a reference is not a place (a temporary): a borrow needs a place"),
            ),
        )

    def need_place(under):
        return e.if_only(e.not_(ref_is_place(e, under, a(e, "r"))), not_place_err())

    fn_impl(
        e,
        x,
        "h_wrap",
        body(
            e,
            # every access result is a value (a payload-less variant's payload is a unit value)
            e.if_only(
                e.not_(cve_has(e, a(e, "r"))),
                e.mb.panic(e.s("lifetimes.h_wrap: an access result without a value")),
            ),
            e.let("rt", cve_type(e, a(e, "r"))),
            e.let("npath", _path_add(e, a(e, "path"), a(e, "key"))),
            # A runtime result is a part of the referenced place, whatever the reference's provenance (reached from a
            # root, or through a reference without one: a `lifetimes.call_of` result, a level reference's view, an
            # unchecked borrow): what is a place becomes a reference to it at the access's kind, so nothing is
            # assigned through a shared reference and nothing mutable is reached untracked.
            e.let("reached", _is_runtime(e, a(e, "r"))),
            e.if_only(
                has_b(e, xx(e), e.v("rt"), _mkind_t(e)),
                ret_m(
                    e,
                    cv_of(
                        e,
                        cve_code(e, a(e, "r")),
                        e.call(
                            e.eval_builtin("value_empty"),
                            mk(
                                e,
                                "lmeth",
                                p(
                                    "mcv",
                                    cv_of(e, code_none(e, loc(e)), cve_value(e, a(e, "r"))),
                                ),
                                p("cap", a(e, "cap")),
                                p("origin", a(e, "origin")),
                                p("path", a(e, "path")),
                                p("held", a(e, "held")),
                                p("loans", a(e, "loans")),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                has(e, xx(e), e.v("rt"), "lb_m"),
                e.seq(
                    e.let("rk", lb_acc(e, e.v("rt"), "kind")),
                    e.let("k2", kind_min(e, a(e, "cap"), e.v("rk"))),
                    e.let(
                        "h1",
                        hold(
                            or_b(
                                e,
                                lb_acc(e, e.v("rt"), "declared"),
                                has_owned(e, lb_acc(e, e.v("rt"), "owned")),
                            ),
                            e.v("npath"),
                        ),
                    ),
                    ret_m(
                        e,
                        retag(
                            e,
                            a(e, "r"),
                            lb(
                                e,
                                e.v("k2"),
                                lb_acc(e, e.v("rt"), "under"),
                                lb_acc(e, e.v("rt"), "owned"),
                                e.b(False),
                                a(e, "origin"),
                                e.v("npath"),
                                e.v("h1"),
                                loans=a(e, "loans"),
                            ),
                        ),
                    ),
                ),
            ),
            # An owned value reached from a root (a field of an owned type through a borrow of its record) is a
            # borrow of that owner at the path: it reads as the owner's under, assigning it is the owner type's
            # assignment, and it never binds as a copy.
            e.if_only(
                and_b(
                    e,
                    has(e, xx(e), e.v("rt"), "owner_m"),
                    e.v("reached"),
                ),
                e.seq(
                    need_place(acc(e, xx(e), e.v("rt"), "owner_m", "under")),
                    e.let("h3", hold(e.b(True), e.v("npath"))),
                    ret_m(
                        e,
                        retag(
                            e,
                            must(
                                e, ref_make_er(e, acc(e, xx(e), e.v("rt"), "owner_m", "under"), a(e, "r"), a(e, "cap"))
                            ),
                            lb(
                                e,
                                a(e, "cap"),
                                acc(e, xx(e), e.v("rt"), "owner_m", "under"),
                                e.opt_some(ty(e), e.v("rt")),
                                e.b(False),
                                a(e, "origin"),
                                e.v("npath"),
                                e.v("h3"),
                                loans=a(e, "loans"),
                            ),
                        ),
                    ),
                ),
            ),
            # A reference to an owned binding reached from a root (`owner_ref_m`: a part of an owned record read
            # through a reference to it, the payload of a borrowed union) is a borrow of that owner at the path:
            # the owner's destroy takes the whole, so nothing moves out of it through the reference.
            e.if_only(
                and_b(
                    e,
                    has(e, xx(e), e.v("rt"), "owner_ref_m"),
                    e.v("reached"),
                ),
                e.seq(
                    e.let("own_t", acc(e, xx(e), e.v("rt"), "owner_ref_m", "owner")),
                    need_place(acc(e, xx(e), e.v("own_t"), "owner_m", "under")),
                    e.let("h4", hold(e.b(True), e.v("npath"))),
                    ret_m(
                        e,
                        retag(
                            e,
                            must(
                                e,
                                ref_make_er(e, acc(e, xx(e), e.v("own_t"), "owner_m", "under"), a(e, "r"), a(e, "cap")),
                            ),
                            lb(
                                e,
                                a(e, "cap"),
                                acc(e, xx(e), e.v("own_t"), "owner_m", "under"),
                                e.opt_some(ty(e), e.v("own_t")),
                                e.b(False),
                                a(e, "origin"),
                                e.v("npath"),
                                e.v("h4"),
                                loans=a(e, "loans"),
                            ),
                        ),
                    ),
                ),
            ),
            # Any other runtime place reached from a root is a place of it: a plain reference to it at the path (its
            # address), holding a shared reservation of the place until it is consumed (a derived borrow of a plain
            # heap element: `v.at(0) = { v.push(1); 5 }` is refused, the push would move the place); a temporary (a
            # value computed or loaded from it) that does not drop is a plain value (the aspect's `is_place` is
            # false), as is a constant; a place the target refuses to reference at `cap` is `make`'s error.
            e.let(
                "__rp",
                e.if_else(
                    and_b(
                        e,
                        and_b(e, e.v("reached"), has_ref(e, e.v("rt"))),
                        and_b(e, _is_runtime(e, a(e, "r")), ref_is_place(e, e.v("rt"), a(e, "r"))),
                    ),
                    e.opt_some(cve_t(e), must(e, ref_make_er(e, e.v("rt"), a(e, "r"), a(e, "cap")))),
                    e.opt_none(cve_t(e)),
                ),
            ),
            e.if_only(
                e.fld(e.v("__rp"), "is_some"),
                e.seq(
                    e.let("h2", hold(e.b(True), e.v("npath"))),
                    ret_m(
                        e,
                        retag(
                            e,
                            e.fld(e.v("__rp"), "value"),
                            lb(
                                e,
                                a(e, "cap"),
                                e.v("rt"),
                                e.opt_none(ty(e)),
                                e.b(False),
                                a(e, "origin"),
                                e.v("npath"),
                                e.v("h2"),
                                loans=a(e, "loans"),
                            ),
                        ),
                    ),
                ),
            ),
            # A temporary reached through a reference (a value computed or loaded from a place; with a root or
            # without one) whose type drops would be a copy of what the referent owns: a borrow of it needs a place. A
            # level reference (lifetimes.atz's `lat_m`) is plain data, the pointer: its copy is a plain value (only its
            # binding counts as live).
            e.if_only(
                and_b(
                    e,
                    _is_runtime(e, a(e, "r")),
                    and_b(
                        e,
                        has_b(e, xx(e), e.v("rt"), drop_i(e)),
                        e.not_(has_b(e, xx(e), e.v("rt"), lt(e, "lat_m"))),
                    ),
                ),
                tm.fail_err(
                    e,
                    loc(e),
                    e.cat(
                        e.s("borrow: a temporary "),
                        ty_desc(e, e.v("rt")),
                        e.s(" (which drops) reached through a reference is not a place: a borrow needs a place"),
                    ),
                ),
            ),
            # a plain value: nothing reached from the reference outlives the access
            _unreserve(e, a(e, "origin"), a(e, "held")),
            loans_release(e, a(e, "loans")),
            e.ret(a(e, "r")),
        ),
    )


def same_set(e, s1, s2):
    """Whether two lifetime sets are the same set (by identity)."""
    return e.eq(e.call_m(s1, "id", e.tup()), e.call_m(s2, "id", e.tup()))


def is_lb(e, typ):
    """Whether `typ` is a borrow type (`lborrow`) itself, by its identity: a type delegating its aspects to a borrow
    type (a target's slot type over a returned reference) answers `lb_m` but is not one, and casts to it must store.
    """
    ident_t = e.lower(e.fld(e.v("values"), "ident_i"))
    return and_b(
        e,
        has_b(e, xx(e), typ, ident_t),
        e.eq(
            bim0(e, ident_t, "ident", lookup_v(e, xx(e), typ, ident_t)),
            lv(e, "lborrow_ident_id"),
        ),
    )


def is_lb_of(e, dest, under):
    """Whether `dest` is a borrow type (`lborrow`) over `under`."""
    return and_b(e, is_lb(e, dest), is_equal(e, xx(e), under, lb_acc(e, dest, "under")))


def _lborrow(e, x):
    """`lborrow`: a reference of a kind (0 shared, 1 mutable) to a value of type `under` (`owned` its owned type when it
    has one: assigning through the reference then destroys the old value), with its provenance when it has one
    (`origin`: the root binding's reference and the `path` down from it). `declared` marks a type
    written as such (`destructor.ref/mut`, a cast, a container's pointee type), which binds as a tracked borrow; a
    reference derived from another (a field, an element) must be cast to a kind before it binds, unless it is plain (no
    owned type), which binds a copy. A plain value of the under type never converts to one (borrows come only from owned
    values; the sys layers' `lbun` makes a raw pointer or host handle a borrow). Its value is the pointer to the place
    (`ref_type`). `held` is the reservation the reference holds while it is a value (an option): a borrow of its
    place (shared for one a load makes, of the cast's kind for one a cast makes) that refuses conflicting uses and
    borrows by others, made where the reference is (h_wrap, loading a borrow binding, a cast), derived down a chain of
    accesses and casts (tracker `derive`), and ended when the value is consumed (`consume_dynamic`), converted (a
    cast), bound (the binding borrows at its kind under its own id) or dropped. The tracker owns what a reservation
    covers: a block landing's covers every arrival's root (`land`), while its type names one root (the landing's
    join, its `merge` below: the first rooted arrival's provenance under a fresh reservation at the lesser
    kind, which every arrival's cast to it joins). Its own uses are checked against the other borrows: a mutable use
    through the reference is allowed while only its reservation stands (two-phase).
    """
    br_t = e.mb.types_bind_result()
    fields = [
        ("kind", bkind_t(e)),
        ("under", ty(e)),
        ("owned", opt_ty_t(e)),
        ("declared", bool_t(e)),
        ("origin", opt_origin_t(e)),
        ("path", path_t(e)),
        ("held", opt_int_t(e)),
        ("level", opt_io_level_t(e)),
        ("loans", e.list_type(loan_t(e, module=True))),
        ("payload", bool_t(e)),
    ]
    x.append(e.impl_interface(e.v("lborrow"), t(e, "lb_m"), *[p(f, in_(e, f)) for f, _ in fields]))

    def under():
        return in_(e, "under")

    def use_(kind, ret_inner, what=""):
        return use_m(e, in_(e, "origin"), in_(e, "path"), kind, in_(e, "held"), ret_inner, what)

    def release():
        """Statement: the reservation ends (the value is consumed, converted, bound or dropped)."""
        return _unreserve(e, in_(e, "origin"), in_(e, "held"))

    def release_to(dest):
        """Statements of a conversion to `dest`: the reservation ends, and the loans too when `dest` is a function's
        output (the value leaves the function: its loans are on the function's own bindings; the caller's call
        registers its own on the arguments)."""
        return e.seq(
            release(),
            e.if_only(
                and_b(e, is_lb(e, dest), is_output(e, lb_acc(e, dest, "level"))), loans_release(e, in_(e, "loans"))
            ),
        )

    def release_all():
        """Statements: the reservation and the loans end (the value is dropped, or consumed as a plain value: a
        conversion to the under, a host import's argument, an assignment through it, a runtime operand)."""
        return e.seq(release(), loans_release(e, in_(e, "loans")))

    def same_lb(other):
        """Whether `other` is a borrow type of this kind over this under (its provenance aside)."""
        return and_b(
            e,
            is_lb(e, other),
            and_b(
                e,
                kind_eq(e, in_(e, "kind"), lb_acc(e, other, "kind")),
                and_b(
                    e,
                    e.eq(
                        has_owned(e, in_(e, "owned")),
                        has_owned(e, lb_acc(e, other, "owned")),
                    ),
                    is_equal(e, xx(e), under(), lb_acc(e, other, "under")),
                ),
            ),
        )

    def derived_held(kind):
        """The reservation a borrow of `kind` derived from this reference by a cast holds (tracker `derive`: a stake
        on this reference's path of its root at the cast's kind; its loans stay as they are; none for a reference
        with no root). The source's own ends as the derived one takes over (`release_to`): the derived borrow exists
        as a value from the cast on, so until it is consumed the root is not used in a way it excludes (`f(m as mut,
        marker(m))` with `m` a borrow binding). In a method yielding an eresult of a code value."""
        return e.if_else(
            has_origin(e, in_(e, "origin")),
            e.seq(
                e.let("__dh", e.call_m(tr(e), "next_id", e.tup())),
                e.let(
                    "__dhr",
                    unwrap_cve_m(
                        e,
                        e.call_m(
                            tr(e),
                            "derive",
                            e.rec(
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("root", origin_root(e, in_(e, "origin"))),
                                p("from", in_(e, "held")),
                                p("id", e.v("__dh")),
                                p("path", in_(e, "path")),
                                p("kind", kind),
                                p("ext", empty_path(e)),
                                p("how", e.s("cast")),
                            ),
                        ),
                    ),
                ),
                e.ret(e.opt_some(int_t(e), e.v("__dh"))),
            ),
            e.opt_none(int_t(e)),
        )

    def reborrow(kind, declared):
        return lb(
            e,
            kind,
            under(),
            in_(e, "owned"),
            declared,
            in_(e, "origin"),
            in_(e, "path"),
            derived_held(kind),
            loans=in_(e, "loans"),
        )

    def dest_names():
        """Whether `dest_type` is a borrow type naming a reservation: another value's type, the landing of a block
        (its join, `merge`)."""
        return and_b(e, is_lb(e, a(e, "dest_type")), e.fld(lb_acc(e, a(e, "dest_type"), "held"), "is_some"))

    def dest_holds():
        """Whether `dest_type` is a block's landing holding the reservation it names: a join over a rooted arrival
        with no carried level (`merge`: a fresh reservation every arrival's cast joins), or a carried value's type
        (`carry_i`: a reference with a root and no carried level, holding the borrow registered as it left). A
        reference carrying a level is not carried (what it borrows lives in the caller, so it may outlive a root the
        block drops, a borrow binding it was reached through): its reservation ends at the landing."""
        return and_b(
            e,
            dest_names(),
            and_b(
                e,
                has_origin(e, lb_acc(e, a(e, "dest_type"), "origin")),
                e.not_(
                    e.fld(
                        carried_level(e, lb_acc(e, a(e, "dest_type"), "origin"), lb_acc(e, a(e, "dest_type"), "level")),
                        "is_some",
                    )
                ),
            ),
        )

    def dest_lends():
        """Whether `dest_type` is a block's landing (or another value's type) whose loans carry: one holding no
        reservation of its own (no root: a lifetime function's result) but loans, named by its type."""
        d = a(e, "dest_type")
        return and_b(
            e,
            is_lb(e, d),
            and_b(
                e,
                e.not_(e.fld(lb_acc(e, d, "held"), "is_some")),
                e.not_(e.eq(e.fld(lb_acc(e, d, "loans"), "len"), e.int_of(0))),
            ),
        )

    def rooted():
        """Whether this reference holds a reservation on its root (a borrow a landing joins)."""
        return and_b(e, has_origin(e, in_(e, "origin")), e.fld(in_(e, "held"), "is_some"))

    def same_held():
        """Whether this reference holds what `dest_type` names (a value converted to its own type again; a lending
        arrival at the join that kept its loans): the reservation, or (holding none) the loans (the first loan's id: a
        loan's id is one value's)."""
        d = a(e, "dest_type")
        return or_b(
            e,
            and_b(
                e,
                dest_holds(),
                and_b(
                    e,
                    e.fld(in_(e, "held"), "is_some"),
                    e.eq(e.fld(in_(e, "held"), "value"), e.fld(lb_acc(e, d, "held"), "value")),
                ),
            ),
            and_b(
                e,
                dest_lends(),
                and_b(
                    e,
                    e.not_(e.fld(in_(e, "held"), "is_some")),
                    and_b(
                        e,
                        e.not_(e.eq(e.fld(in_(e, "loans"), "len"), e.int_of(0))),
                        e.eq(
                            e.fld(e.call_m(in_(e, "loans"), "get", e.int_of(0)), "id"),
                            e.fld(e.call_m(lb_acc(e, d, "loans"), "get", e.int_of(0)), "id"),
                        ),
                    ),
                ),
            ),
        )

    def landing_to():
        """Statements (in `land`, for a rooted arrival): `__lto` and `__ltk`, the id and kind the landing `dest_type`
        holds this arrival's root under: its own reservation when this root is the landing's origin's, else the loan
        of the landing on this root (`merge` made one per other root)."""
        d = a(e, "dest_type")
        return [
            e.let("__lrt", origin_root(e, in_(e, "origin"))),
            e.let("__lto", e.rec(p("v", e.int_of(0)))),
            e.let("__ltk", e.rec(p("v", lb_acc(e, d, "kind")))),
            e.if_else(
                and_b(
                    e,
                    dest_holds(),
                    e.eq(e.fld(e.v("__lrt"), "id"), e.fld(origin_root(e, lb_acc(e, d, "origin")), "id")),
                ),
                e.mb.set(e.fld(e.v("__lto"), "v"), e.fld(lb_acc(e, d, "held"), "value")),
                e.foreach(
                    lb_acc(e, d, "loans"),
                    "__ll",
                    e.if_only(
                        e.eq(e.fld(e.v("__ll"), "root", "id"), e.fld(e.v("__lrt"), "id")),
                        e.seq(
                            e.mb.set(e.fld(e.v("__lto"), "v"), e.fld(e.v("__ll"), "id")),
                            e.mb.set(e.fld(e.v("__ltk"), "v"), e.fld(e.v("__ll"), "kind")),
                        ),
                    ),
                ),
            ),
        ]

    def land():
        """Statements of a conversion to `dest_type`: this reference's reservation ends (`release_to`), except at a
        block's landing (its join, `merge`; or another value's type naming a reservation), which holds what its type
        names until the landing value is consumed: a value holding that already keeps it (`same_held`); a rooted
        arrival's stake becomes the landing's borrow of its root (tracker `borrow_as`, checked in the arrival's own
        branch) under the id the landing holds that root by (`landing_to`: the landing's reservation for its origin's
        root, at the landing's kind; the landing's loan for another), and the arrival's own reservation ends; its loans
        are the landing's (`merge` unioned them: they go on as they are). An arrival holding nothing (no reservation,
        no loans: an unchecked or declared borrow) has nothing to join. A landing whose reference carries a level is
        not held (what it borrows lives in the caller): the arrival's reservation ends."""
        dest = a(e, "dest_type")
        return e.if_only(
            e.not_(same_held()),
            e.if_else(
                and_b(
                    e,
                    e.not_(is_output(e, lb_acc(e, dest, "level"))),
                    and_b(
                        e,
                        or_b(e, dest_holds(), dest_lends()),
                        or_b(e, rooted(), e.not_(e.eq(e.fld(in_(e, "loans"), "len"), e.int_of(0)))),
                    ),
                ),
                e.seq(
                    e.if_only(
                        rooted(),
                        e.seq(
                            *landing_to(),
                            e.let(
                                "__lad",
                                unwrap_m(
                                    e,
                                    e.call_m(
                                        tr(e),
                                        "borrow_as",
                                        e.rec(
                                            p("xx", xx(e)),
                                            p("loc", loc(e)),
                                            p("root", e.v("__lrt")),
                                            p("from", in_(e, "held")),
                                            p("to", e.fld(e.v("__lto"), "v")),
                                            p("path", in_(e, "path")),
                                            p("kind", e.fld(e.v("__ltk"), "v")),
                                            p("via", origin_via(e, in_(e, "origin"))),
                                            p("how", e.s("landing")),
                                        ),
                                    ),
                                    cve_t(e),
                                ),
                            ),
                        ),
                    ),
                    release(),
                ),
                release_to(dest),
            ),
        )

    def to_out(derived):
        """The type a cast to `dest_type` yields: the destination itself when it is a function's output (a
        function-level return's value, checked above: it carries the output typing, not a provenance) or a block's
        landing (`dest_names`, `dest_lends`: the value holds what the landing's type names, `land`, and nothing else: a
        derived reservation would go unnamed), else the derived borrow `derived`."""
        return e.if_else(
            or_b(
                e,
                and_b(e, is_lb(e, a(e, "dest_type")), is_output(e, lb_acc(e, a(e, "dest_type"), "level"))),
                or_b(e, dest_names(), dest_lends()),
            ),
            a(e, "dest_type"),
            derived,
        )

    def to_plain(what):
        """Statements (in a method yielding an eresult of a code value): the reference becomes a plain value of its
        under (a cast to the under or to what it converts to; a runtime operand, `consume_dynamic`): refused for a
        reference to an owned thing with a root (the plain value could outlive the borrow) and for an under that
        drops (the copy would drop it again: a field is used through the borrow, or the value moved out of its owner);
        else a shared use (`what`), then the reservation and the loans end."""
        return [
            e.if_only(
                and_b(e, has_owned(e, in_(e, "owned")), has_origin(e, in_(e, "origin"))),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        plain_refused(e, e.fld(in_(e, "owned"), "value"), under()),
                    ),
                ),
            ),
            e.if_only(
                has_b(e, xx(e), under(), drop_i(e)),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s("borrow: a reference to "),
                            ty_desc(e, under()),
                            e.s(
                                " (which drops) cannot become a plain copy of it: use its fields through the reference,"
                                " or move the value out of its owner"
                            ),
                        ),
                    ),
                ),
            ),
            e.let("__u2", use_(bk(e, False), cve_t(e), what)),
            release_all(),
        ]

    def upcast_borrow(dest):
        """The borrow type `dest` (over a type this under converts to) with this reference's provenance."""
        return lb(
            e,
            lb_acc(e, dest, "kind"),
            lb_acc(e, dest, "under"),
            lb_acc(e, dest, "owned"),
            e.b(True),
            in_(e, "origin"),
            in_(e, "path"),
            derived_held(lb_acc(e, dest, "kind")),
            loans=in_(e, "loans"),
        )

    def is_lb_over_convertible(dest):
        """Whether `dest` is a borrow type over a type this under converts to (an upcast of the referent)."""
        return and_b(e, e.not_(is_lb_of(e, dest, under())), is_lb_over(e, under(), dest))

    # The type of a block landing fed by borrows (`merge`, asked of the first arrival's type with the other
    # arrivals' types in order): a list every member of which is a borrow type over this under (an owned type's
    # reference or a plain one, as this one) is joined as a whole; any other list is the compiler's default rule's
    # (`type_merge_default`: another type's, or a mix). The join is a borrow of the lesser kind (shared when any
    # arrival is: a `mut` arriving at it is derived as `ref`, as any cast lowers a kind; a `ref` can never arrive at
    # a `mut` landing). When no arrival borrows anything (unchecked or declared borrows: no root, no loans) the
    # first arrival of that kind is the join itself (every arrival's cast to it, this one's included, holds nothing to
    # join: a reborrow holding no reservation). Otherwise the join takes the first rooted or lending arrival's
    # provenance (its origin, path and declared level) and, when that provenance is a root with no carried level, a
    # fresh reservation of the tracker in place of the arrival's own; its loans are the union of every arrival's
    # (an id once) and, unless the provenance carries a level, one loan per other root the rooted arrivals hold
    # (that arrival's path, the common prefix for two arrivals on one root; the join's kind; a fresh id). Every
    # arrival casts to it, and the cast (`land` above) registers, in the arrival's own branch, the landing's borrow
    # of the arrival's root under the id the join holds it by, so the landing value borrows every arrival's roots
    # until it is consumed, and nothing is registered for an arrival that borrowed nothing. A join over a provenance
    # that carries a level (what it borrows lives in the caller) is not held: every arrival's reservation ends at it.
    def _lb_over_under(t_):
        return and_b(
            e,
            is_lb(e, t_),
            and_b(
                e,
                is_equal(e, xx(e), under(), lb_acc(e, t_, "under")),
                e.eq(has_owned(e, in_(e, "owned")), has_owned(e, lb_acc(e, t_, "owned"))),
            ),
        )

    def _borrows_something(t_):
        return or_b(
            e,
            has_origin(e, lb_acc(e, t_, "origin")),
            e.not_(e.eq(e.fld(lb_acc(e, t_, "loans"), "len"), e.int_of(0))),
        )

    def _first_index(list_, var, cond, lbl, idx):
        """The index of the first element of `list_` (bound to `var`) satisfying `cond`, -1 for none."""
        return e.mb.labeled(
            lbl,
            e.seq(
                e.let(idx, e.rec(p("v", e.int_of(0)))),
                e.foreach(
                    list_,
                    var,
                    e.seq(
                        e.if_only(cond, e.mb.return_to(lbl, e.fld(e.v(idx), "v"))),
                        e.incr(e.fld(e.v(idx), "v")),
                    ),
                ),
                e.mb.return_to(lbl, e.int_of(-1)),
            ),
        )

    def _merge():
        """The `merge` method body: the landing's type over this type (the first arrival's) and `others`."""
        return body(
            e,
            e.if_only(
                tm.any_of(e, a(e, "others"), "__ja", e.not_(_lb_over_under(e.v("__ja"))), "__jal"),
                ret_m(
                    e,
                    e.call(
                        e.mb.eval_type_merge_default(),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("self", outer(e)), p("others", a(e, "others"))),
                    ),
                ),
            ),
            e.let("__jall", e.list_new(ty(e), outer(e))),
            e.foreach(a(e, "others"), "__jo", e.push(e.v("__jall"), e.v("__jo"))),
            e.let(
                "__jk",
                e.if_else(
                    tm.any_of(
                        e,
                        e.v("__jall"),
                        "__jr",
                        e.not_(is_mut(e, lb_acc(e, e.v("__jr"), "kind"))),
                        "__jrl",
                    ),
                    e.mb.as_(bk(e, False), e.lower(bkind_t(e))),
                    e.mb.as_(bk(e, True), e.lower(bkind_t(e))),
                ),
            ),
            e.let(
                "__jb",
                _first_index(e.v("__jall"), "__jx", _borrows_something(e.v("__jx")), "__jbl", "__jbi"),
            ),
            e.if_only(
                e.eq(e.v("__jb"), e.int_of(-1)),
                e.seq(
                    e.let(
                        "__jf",
                        _first_index(
                            e.v("__jall"),
                            "__jy",
                            kind_eq(e, lb_acc(e, e.v("__jy"), "kind"), e.v("__jk")),
                            "__jfl",
                            "__jfi",
                        ),
                    ),
                    ret_m(e, e.eresult_ok(ty(e), e.call_m(e.v("__jall"), "get", e.v("__jf")))),
                ),
            ),
            e.let("__jt", e.call_m(e.v("__jall"), "get", e.v("__jb"))),
            # the join holds its origin's root: a root with no carried level
            e.let(
                "__jh",
                and_b(
                    e,
                    has_origin(e, lb_acc(e, e.v("__jt"), "origin")),
                    e.not_(
                        e.fld(
                            carried_level(e, lb_acc(e, e.v("__jt"), "origin"), lb_acc(e, e.v("__jt"), "level")),
                            "is_some",
                        )
                    ),
                ),
            ),
            # the join takes the roots of the arrivals: unless its origin carries a level, every rooted arrival's
            # root other than its origin's is a loan of the join (one per root)
            e.let(
                "__jtakes",
                e.not_(
                    and_b(
                        e,
                        has_origin(e, lb_acc(e, e.v("__jt"), "origin")),
                        e.fld(
                            carried_level(e, lb_acc(e, e.v("__jt"), "origin"), lb_acc(e, e.v("__jt"), "level")),
                            "is_some",
                        ),
                    )
                ),
            ),
            e.let("__jl", e.rec(p("l", e.list_new(loan_t(e))))),
            e.foreach(
                e.v("__jall"),
                "__ja",
                e.seq(
                    loans_add(e, e.fld(e.v("__jl"), "l"), lb_acc(e, e.v("__ja"), "loans"), "__jal"),
                    e.if_only(
                        and_b(
                            e,
                            e.v("__jtakes"),
                            and_b(
                                e,
                                has_origin(e, lb_acc(e, e.v("__ja"), "origin")),
                                and_b(
                                    e,
                                    e.fld(lb_acc(e, e.v("__ja"), "held"), "is_some"),
                                    e.not_(
                                        and_b(
                                            e,
                                            has_origin(e, lb_acc(e, e.v("__jt"), "origin")),
                                            e.eq(
                                                e.fld(origin_root(e, lb_acc(e, e.v("__ja"), "origin")), "id"),
                                                e.fld(origin_root(e, lb_acc(e, e.v("__jt"), "origin")), "id"),
                                            ),
                                        )
                                    ),
                                ),
                            ),
                        ),
                        e.seq(
                            e.let("__jar", origin_root(e, lb_acc(e, e.v("__ja"), "origin"))),
                            e.let("__jnl", e.list_new(loan_t(e))),
                            e.let("__jseen", e.rec(p("v", e.mb.as_(e.b(False), bool_t(e))))),
                            e.foreach(
                                e.fld(e.v("__jl"), "l"),
                                "__jo",
                                e.if_else(
                                    e.eq(e.fld(e.v("__jo"), "root", "id"), e.fld(e.v("__jar"), "id")),
                                    e.seq(
                                        e.mb.set(e.fld(e.v("__jseen"), "v"), e.b(True)),
                                        e.push(
                                            e.v("__jnl"),
                                            e.rec(
                                                p("root", e.fld(e.v("__jo"), "root")),
                                                p(
                                                    "path",
                                                    hf_rec(
                                                        e,
                                                        "h_common",
                                                        p("a", e.fld(e.v("__jo"), "path")),
                                                        p("b", lb_acc(e, e.v("__ja"), "path")),
                                                    ),
                                                ),
                                                p("kind", e.fld(e.v("__jo"), "kind")),
                                                p("id", e.fld(e.v("__jo"), "id")),
                                                p("via", e.fld(e.v("__jo"), "via")),
                                            ),
                                        ),
                                    ),
                                    e.push(e.v("__jnl"), e.v("__jo")),
                                ),
                            ),
                            e.if_only(
                                e.not_(e.fld(e.v("__jseen"), "v")),
                                e.push(
                                    e.v("__jnl"),
                                    e.rec(
                                        p("root", e.v("__jar")),
                                        p("path", lb_acc(e, e.v("__ja"), "path")),
                                        p("kind", e.v("__jk")),
                                        p("id", e.call_m(tr(e), "next_id", e.tup())),
                                        p("via", origin_via(e, lb_acc(e, e.v("__ja"), "origin"))),
                                    ),
                                ),
                            ),
                            e.mb.set(e.fld(e.v("__jl"), "l"), e.v("__jnl")),
                        ),
                    ),
                ),
            ),
            e.ret(
                e.eresult_ok(
                    ty(e),
                    lb(
                        e,
                        e.v("__jk"),
                        under(),
                        in_(e, "owned"),
                        lb_acc(e, e.v("__jt"), "declared"),
                        lb_acc(e, e.v("__jt"), "origin"),
                        lb_acc(e, e.v("__jt"), "path"),
                        e.if_else(
                            e.v("__jh"),
                            e.opt_some(int_t(e), e.call_m(tr(e), "next_id", e.tup())),
                            lb_acc(e, e.v("__jt"), "held"),
                        ),
                        level=lb_acc(e, e.v("__jt"), "level"),
                        loans=e.fld(e.v("__jl"), "l"),
                        payload=lb_acc(e, e.v("__jt"), "payload"),
                    ),
                )
            ),
        )

    self_type(
        e,
        x,
        "lborrow",
        e.cat(
            e.if_else(is_mut(e, in_(e, "kind")), e.dstr("mut "), e.dstr("ref ")),
            ty_desc(e, under()),
        ),
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), asp_id(e, "field")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "set")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "bind")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "initial_bind")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), drop_id(e)),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), lv(e, "lb_m_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), "loans_id"))),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), "under_id"))),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                # the thread aspects are the borrow's own (below), whatever it is a borrow of
                *[(e.eq(a(e, "key"), tid), e.opt_some(e.mb.types_aspect(), outer(e))) for tid in tm.thread_ids(e)],
                # a reference carries its under's view (h_wrap applies it where the reference is made) and has none
                # of its own: a composite's bind/initial_bind seeing no view binds the borrowed value whole
                (
                    e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), "view_id"))),
                    e.opt_none(e.mb.types_aspect()),
                ),
                # a runtime operand (a register of the dynamic target): the kept reference, as its reference type
                # becomes one
                (
                    and_b(
                        e,
                        e.eq(a(e, "key"), e.mb.eval_aspect_consume_dynamic_id()),
                        and_b(
                            e,
                            has_ref(e, under()),
                            has_b(e, xx(e), ref_type(e, under(), in_(e, "kind")), asp_iface(e, "consume_dynamic")),
                        ),
                    ),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                # a reference with a root is a borrow of a binding of the function it is in (an owner, a local, a
                # borrow parameter): it refuses to leave it (values.atz's `leaves_i`, below), whatever its type
                # names; one carrying a level leaves through the output's cast, which checks it
                (
                    and_b(
                        e,
                        e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), "leaves_id"))),
                        and_b(
                            e,
                            has_origin(e, in_(e, "origin")),
                            e.not_(e.fld(carried_level(e, in_(e, "origin"), in_(e, "level")), "is_some")),
                        ),
                    ),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                # a reference to an owned thing with a root reads as its plain under only at a host boundary
                (
                    and_b(
                        e,
                        e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), "plain_id"))),
                        and_b(e, has_origin(e, in_(e, "origin")), has_owned(e, in_(e, "owned"))),
                    ),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                # a reference with a root refuses to be kept past a call (values.atz's `escape_i`, below) and is held
                # for a call it is an argument of (`arg_i`)
                *[
                    (
                        and_b(
                            e,
                            e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), aid))),
                            has_origin(e, in_(e, "origin")),
                        ),
                        e.opt_some(e.mb.types_aspect(), outer(e)),
                    )
                    for aid in ["escape_id", "arg_id"]
                ],
                # and is held while it leaves a block for its landing (`carry_i`); one carrying a level (reached from a
                # lifetime function's borrowed parameter: what it borrows lives in the caller) leaves as `leaves_i`
                # lets it, through the output's cast
                (
                    and_b(
                        e,
                        e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), "carry_id"))),
                        and_b(
                            e,
                            has_origin(e, in_(e, "origin")),
                            e.not_(e.fld(carried_level(e, in_(e, "origin"), in_(e, "level")), "is_some")),
                        ),
                    ),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                # hashing and equality are the under's over the place (`hash_i`, `eq_i` below)
                *[
                    (
                        and_b(
                            e,
                            e.eq(a(e, "key"), e.lower(e.fld(e.v("values"), vid))),
                            has_b(e, xx(e), under(), e.lower(e.fld(e.v("values"), vi))),
                        ),
                        e.opt_some(e.mb.types_aspect(), outer(e)),
                    )
                    for vid, vi in [("hash_id", "hash_i"), ("eq_id", "eq_i")]
                ],
                lunion_dispatch(
                    e,
                    under(),
                    in_(e, "kind"),
                    in_(e, "origin"),
                    in_(e, "path"),
                    in_(e, "held"),
                    in_(e, "loans"),
                    owned=in_(e, "owned"),
                    through=True,
                ),
            ],
            # An operator is the under's, which takes its operands by casting them to its type (a borrow reads as
            # its place); what the borrow is to the target (its storage, size, alignment, zero) is the pointer
            # reference type's (the reference aspect's `ref_type`); nothing else.
            e.if_else(
                is_operator_key(e, a(e, "key")),
                type_aspect(e, xx(e), under(), a(e, "key")),
                e.if_else(
                    has_ref(e, under()),
                    type_aspect(e, xx(e), ref_type(e, under(), in_(e, "kind")), a(e, "key")),
                    e.opt_none(e.mb.types_aspect()),
                ),
            ),
        ),
        # A borrow type is made by a cast from a reference (which does the conversion), is itself, or is made from a
        # value of its under type that is a dropping composite (a record with owned parts: the payload of a union read
        # in place) as its view (values.atz's `view_i`: the parts read as owner-typed values, nothing moved, so no
        # later materialization moves a part out of its owner; `h_wrap` gives the reference its provenance where it is
        # derived), or an element view of it (the element's place, elem-view.atz). A plain value (one that does not
        # drop: a plain local, parameter, field or temporary) never converts: borrows come only from owned values
        # (make the value owned first: destructor.local), and a raw pointer or host handle re-enters as a borrow only
        # through the sys layers' `lbun`.
        body(
            e,
            # an output (a `lifetimes.func` result) is made only from a reference (its cast checks the level)
            e.if_only(
                is_output(e, in_(e, "level")),
                ret_m(e, same_lb(a(e, "source_type"))),
            ),
            e.ret(
                or_b(
                    e,
                    or_b(
                        e,
                        same_lb(a(e, "source_type")),
                        and_b(
                            e,
                            is_equal(e, xx(e), under(), a(e, "source_type")),
                            and_b(
                                e,
                                has_b(e, xx(e), a(e, "source_type"), drop_i(e)),
                                e.fld(
                                    lookup(e, xx(e), a(e, "source_type"), e.lower(e.fld(e.v("values"), "view_i"))),
                                    "is_some",
                                ),
                            ),
                        ),
                    ),
                    is_view_of(e, a(e, "source_type"), under()),
                )
            ),
        ),
        body(e, e.ret(ok_cve(e, ref_make_m(e, under(), a(e, "cv"), in_(e, "kind"), outer(e), cve_t(e))))),
        # A reference casts to a borrow type whose kind it allows over the same under (a reborrow) or over a type the
        # under converts to (an upcast, the provenance kept) and, unless it is a borrow of an owned thing with a root
        # (the plain value could outlive the borrow), to the under type itself (a shared use) and to whatever the
        # under type converts to (its cast to the destination, else the destination's cast from it: a target's slot
        # type takes the value by storing it).
        or_b(
            e,
            and_b(
                e,
                or_b(
                    e,
                    is_lb_of(e, a(e, "dest_type"), under()),
                    is_lb_over_convertible(a(e, "dest_type")),
                ),
                or_b(
                    e,
                    is_output(e, lb_acc(e, a(e, "dest_type"), "level")),
                    e.not_(kind_above(e, lb_acc(e, a(e, "dest_type"), "kind"), in_(e, "kind"))),
                ),
            ),
            or_b(
                e,
                is_equal(e, xx(e), under(), a(e, "dest_type")),
                type_can_convert(e, xx(e), loc(e), under(), a(e, "dest_type")),
            ),
        ),
        body(
            e,
            # A reference already typed as a function's output (a function-level return's value, checked when it was
            # made) converts to that output type as it is.
            e.if_only(
                and_b(
                    e,
                    is_output(e, in_(e, "level")),
                    and_b(
                        e,
                        same_lb(a(e, "dest_type")),
                        and_b(
                            e,
                            is_output(e, lb_acc(e, a(e, "dest_type"), "level")),
                            e.eq(
                                e.fld(in_(e, "level"), "value", "level"),
                                e.fld(lb_acc(e, a(e, "dest_type"), "level"), "value", "level"),
                            ),
                        ),
                    ),
                ),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            # To a function's output (`lifetimes.output`): the reference must carry a level at or before the output's
            # (reached from a borrowed parameter, or a call's result over such); a local's borrow carries none.
            e.if_only(
                and_b(e, is_lb(e, a(e, "dest_type")), is_output(e, lb_acc(e, a(e, "dest_type"), "level"))),
                e.if_only(
                    e.not_(
                        level_within(
                            e,
                            carried_level(e, in_(e, "origin"), in_(e, "level")),
                            e.fld(lb_acc(e, a(e, "dest_type"), "level"), "value"),
                        )
                    ),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            e.cat(
                                e.s("borrow: a function's result ("),
                                ty_desc(e, a(e, "dest_type")),
                                e.s(") borrows only from its borrowed parameters; this reference to "),
                                ty_desc(e, under()),
                                e.s(" is not reached from one"),
                            ),
                        ),
                    ),
                ),
            ),
            e.if_only(
                and_b(
                    e,
                    is_lb(e, a(e, "dest_type")),
                    and_b(
                        e,
                        is_output(e, lb_acc(e, a(e, "dest_type"), "level")),
                        kind_above(e, lb_acc(e, a(e, "dest_type"), "kind"), in_(e, "kind")),
                    ),
                ),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s("borrow: a function's result ("),
                            ty_desc(e, a(e, "dest_type")),
                            e.s(") is a mutable borrow, but this reference to "),
                            ty_desc(e, under()),
                            e.s(" is shared: a shared parameter cannot give a mutable result"),
                        ),
                    ),
                ),
            ),
            e.if_only(
                is_lb_of(e, a(e, "dest_type"), under()),
                e.seq(
                    e.let("bk", lb_acc(e, a(e, "dest_type"), "kind")),
                    e.if_only(
                        kind_above(e, e.v("bk"), in_(e, "kind")),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                "a shared reference cannot be borrowed mutably",
                            ),
                        ),
                    ),
                    e.let("__u", use_(e.v("bk"), cve_t(e), "borrow cast")),
                    land(),
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            retag_m(e, a(e, "cv"), to_out(reborrow(e.v("bk"), e.b(True))), cve_t(e)),
                        ),
                    ),
                ),
            ),
            e.if_only(
                is_lb_over_convertible(a(e, "dest_type")),
                e.seq(
                    e.let("bk", lb_acc(e, a(e, "dest_type"), "kind")),
                    e.if_only(
                        kind_above(e, e.v("bk"), in_(e, "kind")),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                "a shared reference cannot be borrowed mutably",
                            ),
                        ),
                    ),
                    e.let("__u", use_(e.v("bk"), cve_t(e), "borrow upcast")),
                    land(),
                    # an element view's place is the viewed type's, an owner's under is what it reads as (the
                    # same place: the pointer as it is); another under converts, the converted value's place
                    # borrowed
                    e.let(
                        "uc",
                        e.if_else(
                            or_b(
                                e,
                                is_view_of(e, under(), lb_acc(e, a(e, "dest_type"), "under")),
                                is_owner_over(e, under(), lb_acc(e, a(e, "dest_type"), "under")),
                            ),
                            a(e, "cv"),
                            unwrap_cve_m(
                                e,
                                ref_make_er(
                                    e,
                                    lb_acc(e, a(e, "dest_type"), "under"),
                                    unwrap_cve_m(
                                        e,
                                        cast_value(
                                            e,
                                            xx(e),
                                            loc(e),
                                            lb_acc(e, a(e, "dest_type"), "under"),
                                            ref_read_m(e, under(), a(e, "cv"), in_(e, "kind"), cve_t(e)),
                                        ),
                                    ),
                                    e.v("bk"),
                                ),
                            ),
                        ),
                    ),
                    # the converted reference is kept by whatever the cast is for (a declared binding, a parameter,
                    # a result, a composite's part, a landing): the target keeps it (`materialize`)
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            ref_materialize_m(
                                e,
                                lb_acc(e, a(e, "dest_type"), "under"),
                                e.v("uc"),
                                e.v("bk"),
                                to_out(upcast_borrow(a(e, "dest_type"))),
                                cve_t(e),
                            ),
                        ),
                    ),
                ),
            ),
            *to_plain("borrow to under"),
            e.let("v", ref_read_m(e, under(), a(e, "cv"), in_(e, "kind"), cve_t(e))),
            e.if_only(
                is_equal(e, xx(e), under(), a(e, "dest_type")),
                ret_m(e, ok_cve(e, e.v("v"))),
            ),
            e.ret(cast_value(e, xx(e), loc(e), a(e, "dest_type"), e.v("v"))),
        ),
        same_lb(a(e, "other")),
        merge=_merge(),
    )
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.fld(e.v("values"), "leaves_i"),
            p(
                "leaves",
                e.eresult_err(
                    e.tup(),
                    a(e, "loc"),
                    e.cat(
                        e.s("function returns a borrow ("),
                        ty_desc(e, outer(e)),
                        e.s(") of one of its own bindings, which drop as it returns: return an owned value (move() it"),
                        e.s(" out), or make it a lifetime function whose output borrows from a borrowed parameter"),
                    ),
                ),
            ),
        )
    )
    # Kept past the call it is passed to (a coroutine frame by value, which can be spawned or stored): nothing
    # bounds how long its root would stay borrowed. Awaiting the coroutine in place lends it for the await instead.
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.fld(e.v("values"), "escape_i"),
            p("escape", escape_refused(e, outer(e))),
        )
    )
    # The thread aspects (values.atz): a borrow refers to a binding of the function (its root, or the loans of the
    # value it was reached through), so it never detaches; a mutable borrow moves to another thread when its under
    # does (the thread then has the only access), a shared one when the under may be shared, and either is shared
    # between threads when the under is.
    # (what the borrow refers to: the owned type when it borrows an owned thing, else its under)
    thread_check = lambda name: e.call(
        e.lower(e.fld(e.v("values"), name + "_check")),
        rec_xl(e, p("type", e.if_else(has_owned(e, in_(e, "owned")), e.fld(in_(e, "owned"), "value"), under()))),
    )
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.fld(e.v("values"), "detach_i"),
            p(
                "detach",
                tm.thread_no(
                    e, outer(e), e.s("a borrow refers to a binding of the function: it may not outlive the function")
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.fld(e.v("values"), "send_i"),
            p("send", e.if_else(is_mut(e, in_(e, "kind")), thread_check("send"), thread_check("sync"))),
        )
    )
    x.append(e.impl_interface(e.v("lborrow"), e.fld(e.v("values"), "sync_i"), p("sync", thread_check("sync"))))
    # A block's result leaving the block (values.atz's `carry_i`): its reservation becomes a borrow of its place at
    # its kind (`promote_m`, checked), registered before the block's bindings drop and held by the carried value
    # under the id its type already names (an `if`/`match` arm is converted to the landing's join first, so it holds
    # the join's reservation here: promoting in place keeps the type and the tracker in step; a labeled block's
    # return site is carried as its own type, and its cast to the join after the exit's cleanups moves the borrow
    # under the join's), so a root the block drops refuses to drop while the result borrows it; the landing value
    # goes on holding it (the cast's `land`) until it is consumed.
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.fld(e.v("values"), "carry_i"),
            p(
                "carry",
                body(
                    e,
                    e.let(
                        "id",
                        promote_m(
                            e, in_(e, "origin"), in_(e, "held"), in_(e, "path"), in_(e, "kind"), "carried", cve_t(e)
                        ),
                    ),
                    # the carried reference is kept past the block: the target keeps it (`materialize`)
                    e.ret(
                        ok_cve(
                            e,
                            ref_materialize_m(
                                e,
                                under(),
                                a(e, "cv"),
                                in_(e, "kind"),
                                lb(
                                    e,
                                    in_(e, "kind"),
                                    under(),
                                    in_(e, "owned"),
                                    in_(e, "declared"),
                                    in_(e, "origin"),
                                    in_(e, "path"),
                                    e.opt_some(int_t(e), e.v("id")),
                                    level=in_(e, "level"),
                                    loans=in_(e, "loans"),
                                ),
                                cve_t(e),
                            ),
                        )
                    ),
                ),
            ),
        )
    )

    # An argument of a call: its reservation (an owned binding's reference converted to the parameter reserves it)
    # becomes a borrow of its place at its kind for the call (`promote_m`: checked against the live borrows, the
    # call's earlier arguments' among them, and against the receivers awaiting their mutable borrow at the call,
    # tracker `activation_check`: `x.m(x as ref)` with a `mut` self is refused), ended once the call has all its
    # arguments.
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.fld(e.v("values"), "arg_i"),
            p(
                "arg_hold",
                body(
                    e,
                    e.let(
                        "id",
                        promote_m(
                            e,
                            in_(e, "origin"),
                            in_(e, "held"),
                            in_(e, "path"),
                            in_(e, "kind"),
                            "argument",
                            e.mb.types_int_box(),
                        ),
                    ),
                    e.let(
                        "__ak",
                        unwrap_m(
                            e,
                            e.call_m(
                                tr(e),
                                "activation_check",
                                e.rec(
                                    p("loc", loc(e)),
                                    p("root", e.fld(origin_root(e, in_(e, "origin")), "id")),
                                    p("path", in_(e, "path")),
                                    p("id", e.v("id")),
                                ),
                            ),
                            e.mb.types_int_box(),
                        ),
                    ),
                    e.ret(e.eresult_ok(e.mb.types_int_box(), e.v("id"))),
                ),
            ),
            p(
                "arg_release",
                body(
                    e,
                    _unreserve(e, in_(e, "origin"), e.opt_some(int_t(e), a(e, "id"))),
                    e.ret(e.int_of(0)),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.fld(e.v("values"), "plain_i"),
            p(
                "plain",
                body(
                    e,
                    e.let("__u", use_(bk(e, False), cve_t(e), "borrow plain")),
                    release_all(),
                    e.ret(ref_read_er(e, under(), a(e, "cv"), in_(e, "kind"))),
                ),
            ),
        )
    )

    # what the borrow reads as where nothing fixes a type for it (values.atz's `under_i`): its cast to it reads the
    # place
    x.append(e.impl_interface(e.v("lborrow"), e.fld(e.v("values"), "under_i"), p("under", under())))

    for vi, method, args in [("hash_i", "hash", ["cv"]), ("eq_i", "eq", ["a", "b"])]:
        iface = e.lower(e.fld(e.v("values"), vi))
        x.append(
            e.impl_interface(
                e.v("lborrow"),
                e.fld(e.v("values"), vi),
                p(
                    method,
                    body(
                        e,
                        e.let("__u", use_(bk(e, False), cve_t(e), "borrow " + method)),
                        e.ret(
                            bim(
                                e,
                                iface,
                                method,
                                lookup_v(e, xx(e), under(), iface),
                                rec_xl(
                                    e,
                                    p(args[0], ref_read_m(e, under(), a(e, args[0]), in_(e, "kind"), cve_t(e))),
                                    *[p(n, a(e, n)) for n in args[1:]],
                                ),
                            )
                        ),
                    ),
                ),
            )
        )

    def wrap_part(r):
        return wrap_m(
            e,
            r,
            in_(e, "kind"),
            in_(e, "origin"),
            in_(e, "path"),
            a(e, "key"),
            in_(e, "held"),
            in_(e, "loans"),
            cve_t(e),
        )

    # `.raw()` on a reference to an owned thing; a part of a composite under (the record aspect's `take_fields`: the
    # part read in place, the other parts left to the owner; the under's own field access treats a value it reads as
    # a temporary, whose parts not read drop); the under type's fields otherwise (methods).
    record_t = asp_iface(e, "record")
    delegate_field(
        e,
        x,
        "lborrow",
        under,
        "the value has no fields",
        wrap=wrap_part,
        read=lambda cv: ref_read_m(e, under(), cv, in_(e, "kind"), cve_t(e)),
        prelude=[
            e.if_only(
                and_b(
                    e,
                    has_owned(e, in_(e, "owned")),
                    is_raw_key(e, a(e, "key")),
                ),
                # the raw pointer is unchecked: the loans end with the reference it is read from
                e.seq(
                    loans_release(e, in_(e, "loans")),
                    ret_m(
                        e,
                        ok_cve(
                            e,
                            raw_method(
                                e,
                                under(),
                                ref_read_m(e, under(), a(e, "value"), in_(e, "kind"), cve_t(e)),
                                in_(e, "origin"),
                                in_(e, "path"),
                                in_(e, "held"),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("urk", lookup(e, xx(e), under(), record_t)),
            e.if_only(
                and_b(
                    e,
                    e.fld(e.v("urk"), "is_some"),
                    e.call_m(bim0(e, record_t, "field_types", e.fld(e.v("urk"), "value")), "has", a(e, "key")),
                ),
                e.seq(
                    e.let("upv", ref_read_m(e, under(), a(e, "value"), in_(e, "kind"), cve_t(e))),
                    e.let(
                        "upr",
                        unwrap_m(
                            e,
                            e.call_m(
                                bim(
                                    e,
                                    record_t,
                                    "take_fields",
                                    e.fld(e.v("urk"), "value"),
                                    rec_xl(e, p("value", cve_value(e, e.v("upv")))),
                                ),
                                "get",
                                a(e, "key"),
                            ),
                            cve_t(e),
                        ),
                    ),
                    e.let(
                        "upc",
                        unwrap_m(e, code_seq(e, cve_code(e, e.v("upv")), cve_code(e, e.v("upr"))), cve_t(e)),
                    ),
                    ret_m(e, ok_cve(e, wrap_part(cv_of(e, e.v("upc"), cve_value(e, e.v("upr")))))),
                ),
            ),
        ],
    )

    # Assigning through a reference: the place's value replaced, then the target's mutable use. A place whose type
    # drops (the owner type's when the under has one: destructor.atz's owned values, a dropping union; a composite
    # whose components drop) holds a value: it is taken out and dropped and the new one put in (`replace_in_place`);
    # any other place is replaced through the reference (the aspect's `write`). Each converts the value (consuming a
    # reservation it holds: `c.at(i) = c.at(j)`, the read element's shared reservation) before the mutable use of the
    # target is checked (`assigned`), as the write follows the read.
    def assigned(r):
        """Leaves the `set` method with the assignment's result `r` after the target's mutable use and release."""
        return e.seq(
            e.let("__sr", r),
            e.let("__u", use_(bk(e, True), cve_t(e), "borrow set")),
            release_all(),
            ret_m(e, e.v("__sr")),
        )

    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    e.if_only(
                        e.not_(is_mut(e, in_(e, "kind"))),
                        ret_m(
                            e,
                            err_cve(e, loc(e), "assignment through a shared reference"),
                        ),
                    ),
                    e.if_only(
                        e.not_(cve_has(e, a(e, "value"))),
                        ret_m(e, err_cve(e, loc(e), "assigned expression has no value")),
                    ),
                    # a dropping place is replaced in the place itself (the old value taken out of it, the new one
                    # put in): the place read through the reference must still be one the target reaches (the
                    # aspect's `is_place`, what its `write` refuses on: a kept reference of the value model is a copy)
                    e.if_only(
                        and_b(
                            e,
                            or_b(e, has_owned(e, in_(e, "owned")), has_b(e, xx(e), under(), drop_i(e))),
                            e.not_(
                                ref_is_place(
                                    e, under(), ref_read_m(e, under(), a(e, "target"), in_(e, "kind"), cve_t(e))
                                )
                            ),
                        ),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                e.cat(
                                    e.s("borrow: a "),
                                    ty_desc(e, under()),
                                    e.s(" place cannot be replaced through a kept reference on this target: the"),
                                    e.s(" old value is taken out of the place and the new one put in it, and the"),
                                    e.s(" reference no longer reaches the place"),
                                ),
                            ),
                        ),
                    ),
                    e.if_only(
                        has_owned(e, in_(e, "owned")),
                        e.seq(
                            *tm.replace_in_place(
                                e,
                                retag_m(
                                    e,
                                    ref_read_m(e, under(), a(e, "target"), in_(e, "kind"), cve_t(e)),
                                    e.fld(in_(e, "owned"), "value"),
                                    cve_t(e),
                                ),
                                a(e, "value"),
                                assigned,
                            )
                        ),
                    ),
                    e.if_only(
                        has_b(e, xx(e), under(), drop_i(e)),
                        e.seq(
                            *tm.replace_in_place(
                                e,
                                ref_read_m(e, under(), a(e, "target"), in_(e, "kind"), cve_t(e)),
                                a(e, "value"),
                                assigned,
                            )
                        ),
                    ),
                    # any other place is replaced through the reference (the aspect's `write`: the target's store,
                    # refused where it cannot reach the place through a kept reference)
                    assigned(
                        e.match_er(
                            ref_write_er(e, under(), a(e, "target"), in_(e, "kind"), a(e, "value")),
                            "__wc",
                            ok_cve(e, cv_no(e, e.v("__wc"))),
                            e.eresult_errs(cve_t(e), e.v("__wc")),
                        )
                    ),
                ),
            ),
        )
    )

    def lbb(inner, id_, lloans=None, alias=None):
        return mk(
            e,
            "lbb",
            p("inner", inner),
            p("lb", outer(e)),
            p("st", e.call_m(tr(e), "state_new", e.tup())),
            p("id", id_),
            p("lloans", lloans if lloans is not None else e.list_new(loan_t(e))),
            p("alias", alias if alias is not None else e.b(False)),
        )

    # Binding: a declared borrow type, or a derived reference to an owned thing (at the kind it allows: cast it to
    # its ref type to hold less), binds as a tracked borrow (registered with its root when it has one; a root itself
    # for what is derived from it): the pointer is bound (the pointer type's binding: the borrow moves). A derived
    # plain reference binds a copy of the place's value, unless its under drops or the reference is itself stored (a
    # composite's part bound at its place in the composite's slot, as the composite's type holds it). One question
    # decides it, the one Rust's Copy answers: a type that drops (values.atz's `drop_i`: an owner, or a composite with
    # owned parts) is a place, never copied; a borrow of it is bound as the borrow it is. Reads through the binding
    # derive from the borrow (`h_wrap`). A type that does not drop is a value: a derived reference to one is a copy,
    # read once where it is bound.
    def no_ref(ret_t, what):
        return e.if_only(
            e.not_(has_ref(e, under())),
            ret_m(
                e,
                e.eresult_err(
                    ret_t,
                    loc(e),
                    e.cat(
                        e.s("borrow: "),
                        ty_desc(e, under()),
                        e.s(" cannot be referenced on this target: a borrow of it cannot " + what),
                    ),
                ),
            ),
        )

    copied = and_b(
        e,
        e.not_(in_(e, "declared")),
        and_b(
            e,
            and_b(e, e.not_(has_owned(e, in_(e, "owned"))), e.not_(has_b(e, xx(e), under(), drop_i(e)))),
            # the reference held at a place already (a composite's part bound where the composite stores it) is
            # bound as the pointer it is there: the composite's type holds the borrow
            e.not_(is_ref_place(e, under(), a(e, "cv"), in_(e, "kind"))),
        ),
    )
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                body(
                    e,
                    no_ref(br_t, "be bound"),
                    e.let("__lcp", copied),
                    e.let(
                        "r",
                        e.mb.labeled(
                            "__lbr",
                            e.seq(
                                e.if_only(
                                    e.v("__lcp"),
                                    e.seq(
                                        *under_bind(
                                            e,
                                            "reference",
                                            under(),
                                            br_t,
                                            between=[e.let("__u", use_(bk(e, False), br_t, "borrow bind")), release()],
                                            value=ref_read_m(e, under(), a(e, "cv"), in_(e, "kind"), br_t),
                                        ),
                                        e.mb.return_to("__lbr", e.v("r")),
                                    ),
                                ),
                                # the reservation stays until the binding has taken it over (`borrow_as` below
                                # keeps the stake's own path: a landing's join over several paths of one root)
                                *under_bind(
                                    e,
                                    "reference",
                                    ref_type(e, under(), in_(e, "kind")),
                                    br_t,
                                    between=[e.let("__u", use_(bk(e, False), br_t, "borrow bind"))],
                                    value=unwrap_m(e, ref_materialize_er(e, under(), a(e, "cv"), in_(e, "kind")), br_t),
                                ),
                                e.mb.return_to("__lbr", e.v("r")),
                            ),
                        ),
                    ),
                    e.if_only(e.v("__lcp"), ret_m(e, e.eresult_ok(br_t, e.v("r")))),
                    e.let("id", e.call_m(tr(e), "next_id", e.tup())),
                    # the binding borrows what the reference's reservation covered (its root at the reference's kind,
                    # at the stake's path: `borrow_as` reads it, so the reservation ends only after) under its own id
                    e.if_else(
                        e.not_(has_origin(e, in_(e, "origin"))),
                        release(),
                        e.seq(
                            e.let(
                                "__b",
                                unwrap_m(
                                    e,
                                    e.call_m(
                                        tr(e),
                                        "borrow_as",
                                        e.rec(
                                            p("xx", xx(e)),
                                            p("loc", loc(e)),
                                            p("root", origin_root(e, in_(e, "origin"))),
                                            p("from", in_(e, "held")),
                                            p("to", e.v("id")),
                                            p("path", in_(e, "path")),
                                            p("kind", in_(e, "kind")),
                                            p("via", origin_via(e, in_(e, "origin"))),
                                            p("how", e.s("bound")),
                                        ),
                                    ),
                                    br_t,
                                ),
                            ),
                            release(),
                        ),
                    ),
                    # The loans it holds besides its origin's (a function's result on its borrowed arguments'
                    # roots, a landing's other roots): registered where the value was made, the binding's from now on
                    # (it ends them).
                    e.ret(
                        e.eresult_ok(
                            br_t,
                            e.call(
                                e.mb.eval_bind_result(),
                                e.rec(
                                    p("code", e.fld(e.v("r"), "code")),
                                    p(
                                        "binding",
                                        lbb(
                                            e.fld(e.v("r"), "binding"),
                                            e.v("id"),
                                            in_(e, "loans"),
                                            alias=in_(e, "payload"),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # A parameter slot: the pointer type's binding over it, a root (no borrow of the caller's values is known).
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.mb.eval_aspect_initial_bind(),
            p(
                "initial_bind",
                body(
                    e,
                    no_ref(binding_t(e), "be a parameter"),
                    *under_initial_bind(
                        e,
                        "reference",
                        ref_type(e, under(), in_(e, "kind")),
                        slot_retagged(e, ref_type(e, under(), in_(e, "kind"))),
                    ),
                    e.ret(e.eresult_ok(binding_t(e), lbb(e.v("r"), e.call_m(tr(e), "next_id", e.tup())))),
                ),
            ),
        )
    )
    # Passed to a call: the loans end once the call has its arguments (target_mb's `fn_call_impl`).
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.fld(e.v("values"), "loans_i"),
            p("loans_end", body(e, loans_release(e, in_(e, "loans")), e.ret(e.fld(in_(e, "loans"), "len")))),
        )
    )
    # Dropped unbound (a temporary: a discarded call result): the reservation and the loans end (released through the
    # roots' handles in the drop's context: the live scope).
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            e.v("drop_i"),
            p(
                "drop",
                body(
                    e,
                    release_all(),
                    e.ret(e.eresult_ok(code_t(e), code_none(e, loc(e)))),
                ),
            ),
        )
    )
    # Consuming the value (it becomes a runtime operand) is a plain use of it (`to_plain`: the same refusals as the
    # cast to the under); the under type converts it.
    consume_t = asp_iface(e, "consume_dynamic")
    x.append(
        e.impl_interface(
            e.v("lborrow"),
            consume_t,
            # A runtime operand (the dynamic target's register for an argument, a result, a stored value): the
            # reference is kept past its expression (`materialize`: the value model keeps an object reference, refuses
            # a mutable reference to a slot value), and the register is the reference type's; the reservation and the
            # loans end as for any consumed value.
            p(
                "to_dynamic",
                body(
                    e,
                    e.let("__u2", use_(in_(e, "kind"), cve_t(e), "borrow operand")),
                    release_all(),
                    e.let("__rt", ref_type(e, under(), in_(e, "kind"))),
                    e.let(
                        "v",
                        ref_materialize_m(e, under(), a(e, "cv"), in_(e, "kind"), e.v("__rt"), cve_t(e)),
                    ),
                    e.ret(
                        bim(
                            e,
                            consume_t,
                            "to_dynamic",
                            lookup_v(e, xx(e), e.v("__rt"), consume_t),
                            rec_xl(e, p("cv", e.v("v"))),
                        )
                    ),
                ),
            ),
        )
    )
    _lbb_impl(e, x)


def _lbb_impl(e, x):
    """The borrow binding `lbb`. Loading one bound from a rooted reference (it has an origin: `let t = x.f as mut`)
    yields a REBORROW with the bound reference's provenance (the borrowed place's root and path, the binding added to
    its `via`: what derives from it never conflicts with the binding's own borrow of the place), holding a reservation
    of that place: the binding is a holder of its own stake on the root (ended when it drops), not a root, so what is
    reached through it borrows the place itself and can outlive the binding (a block's or function's result, as Rust's
    `&mut t.data` through `t: &mut T` lives as long as the borrow of the place, not the local), never the place. Only
    a binding without an origin (a borrow parameter: the callee sees nothing past it) is itself a root: loading it
    yields the reference rooted at it, holding a reservation of the binding. An `alias` (a `match` payload read in
    place: `lb`'s `payload`) is read in place, not materialized. Dropping the binding ends its borrow (refused while
    something derived from a root binding is borrowed) and nothing else: the referent belongs to its owner, so the
    under's binding (a composite's parts bound through their own types) drops nothing.
    """

    def lb_f(f):
        return lb_acc(e, in_(e, "lb"), f)

    def lbb(inner, st, lloans=None):
        return mk(
            e,
            "lbb",
            p("inner", inner),
            p("lb", in_(e, "lb")),
            p("st", st),
            p("id", in_(e, "id")),
            p("lloans", lloans if lloans is not None else in_(e, "lloans")),
            p("alias", in_(e, "alias")),
        )

    def through():
        """Whether loading yields a reborrow of the bound reference's place (the binding has an origin)."""
        return has_origin(e, lb_f("origin"))

    def aliased():
        """Whether loading yields the bound reference read in place (an alias of a place with a root)."""
        return and_b(e, in_(e, "alias"), through())

    def self_root():
        """The binding as a root: its id and the handle the use was given."""
        return rref(e, in_(e, "id"), a(e, "setter"))

    x.append(e.impl_interface(e.v("lbb"), t(e, "root_m"), p("tracked", in_(e, "st"))))
    x.append(
        e.impl_interface(
            e.v("lbb"),
            binding_t(e),
            p(
                "use",
                body(
                    e,
                    # the reservation: of the borrowed place (a reborrow), or of the binding (a root)
                    e.let(
                        "rid",
                        e.if_else(
                            through(),
                            load_held(e, origin_root(e, lb_f("origin")), lb_f("path"), cve_t(e)),
                            load_held(e, self_root(), empty_path(e), cve_t(e)),
                        ),
                    ),
                    e.let("__uvia", e.list_new(int_t(e))),
                    e.if_only(
                        through(), e.foreach(origin_via(e, lb_f("origin")), "__vi", e.push(e.v("__uvia"), e.v("__vi")))
                    ),
                    e.push(e.v("__uvia"), in_(e, "id")),
                    # the level its references carry: the bound type's declared level (a function's parameter),
                    # else the one its own provenance carries (a binding of a reference reached from one)
                    e.let(
                        "lvl",
                        e.if_else(
                            e.fld(lb_f("level"), "is_some"),
                            e.opt_some(int_t(e), e.fld(lb_f("level"), "value", "level")),
                            e.if_else(
                                has_origin(e, lb_f("origin")),
                                origin_level(e, lb_f("origin")),
                                e.opt_none(int_t(e)),
                            ),
                        ),
                    ),
                    e.let(
                        "__lu",
                        binding_use(
                            e,
                            in_(e, "inner"),
                            mk(
                                e,
                                "lbs",
                                p("setter", a(e, "setter")),
                                p("lb", in_(e, "lb")),
                                p("id", in_(e, "id")),
                                p("lloans", in_(e, "lloans")),
                                p("alias", in_(e, "alias")),
                            ),
                            a(e, "code"),
                        ),
                    ),
                    e.ret(
                        retag_use(
                            e,
                            # a binding's reference is one kept past the expression that made it: the target's kept
                            # form (`materialize`: on the value model no longer the place it was made from, so a
                            # replacement through it is refused); an alias is the matched place read in place
                            e.if_else(
                                aliased(),
                                e.v("__lu"),
                                use_then(
                                    e,
                                    e.v("__lu"),
                                    lambda u: ref_materialize_er(e, lb_f("under"), u, lb_f("kind")),
                                    cve_t(e),
                                ),
                            ),
                            lb(
                                e,
                                lb_f("kind"),
                                lb_f("under"),
                                lb_f("owned"),
                                e.b(False),
                                e.if_else(
                                    through(),
                                    origin_of(e, origin_root(e, lb_f("origin")), e.v("lvl"), e.v("__uvia")),
                                    origin_of(e, self_root(), e.v("lvl")),
                                ),
                                e.if_else(through(), lb_f("path"), empty_path(e)),
                                e.opt_some(int_t(e), e.v("rid")),
                            ),
                        )
                    ),
                ),
            ),
            p(
                "drop",
                body(
                    e,
                    e.let(
                        "__rd",
                        root_drop_m(
                            e,
                            in_(e, "st"),
                            e.cat(e.s("dropped (borrow of "), ty_desc(e, lb_f("under")), e.s(")")),
                            code_t(e),
                        ),
                    ),
                    # its borrow of its root ends, and its loans (each its stake on its root)
                    _unreserve(
                        e,
                        lb_f("origin"),
                        e.if_else(
                            has_origin(e, lb_f("origin")), e.opt_some(int_t(e), in_(e, "id")), e.opt_none(int_t(e))
                        ),
                    ),
                    loans_release(e, in_(e, "lloans")),
                    e.ret(e.eresult_ok(code_t(e), code_none(e, loc(e)))),
                ),
            ),
            p(
                "fork",
                lbb(tm.fork_inner(e, binding_t(e), in_(e, "inner")), state_copy(e, in_(e, "st"))),
            ),
            p(
                "merge",
                body(
                    e,
                    e.let("inners", e.list_new(binding_t(e))),
                    e.foreach(
                        a(e, "others"),
                        "o",
                        e.push(
                            e.v("inners"),
                            e.call_m(reinterpret(e, e.v("o"), "lbb"), "inner", e.tup()),
                        ),
                    ),
                    *states_merge(e, in_(e, "st"), a(e, "others"), "lbb", "mst"),
                    # the loans the merged binding holds: every branch's (each branch's value registered its own
                    # ids; each is a live stake until this binding ends)
                    e.let("mloans", e.list_new(loan_t(e))),
                    loans_add(e, e.v("mloans"), in_(e, "lloans"), "__ml"),
                    e.foreach(
                        a(e, "others"),
                        "o2",
                        loans_add(
                            e, e.v("mloans"), e.call_m(reinterpret(e, e.v("o2"), "lbb"), "lloans", e.tup()), "__ml"
                        ),
                    ),
                    e.let(
                        "m",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                binding_t(e),
                                "merge",
                                in_(e, "inner"),
                                rec_xl(e, p("others", e.v("inners"))),
                            ),
                            binding_t(e),
                        ),
                    ),
                    e.ret(e.eresult_ok(binding_t(e), lbb(e.v("m"), e.v("mst"), e.v("mloans")))),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lbs"),
            setter_t(e),
            p("get", setter_get_inner(e, in_(e, "setter"), "lbb")),
            # the binding as it is now keeps its tracker state (the current fork's)
            p(
                "set",
                setter_set_inner(
                    e,
                    in_(e, "setter"),
                    "lbb",
                    lambda cur: mk(
                        e,
                        "lbb",
                        p("inner", a(e, "new_binding")),
                        p("lb", in_(e, "lb")),
                        p("st", e.call_m(cur, "st", e.tup())),
                        p("id", in_(e, "id")),
                        p("lloans", in_(e, "lloans")),
                        p("alias", in_(e, "alias")),
                    ),
                    a(e, "drop_modified"),
                ),
            ),
        )
    )


def _lpb(e, inner, st, ids):
    """An `lpb` over `inner` with this one's (`in_`) types and id."""
    return mk(
        e,
        "lpb",
        p("inner", inner),
        p("ty", in_(e, "ty")),
        p("elem", in_(e, "elem")),
        p("st", st),
        p("id", in_(e, "id")),
        p("ids", ids),
    )


def _lpb_impl(e, x):
    """The payload borrow binding `lpb` (`payload_borrow_bind`): loading it yields the bound value as its type, whose
    payload (read by `match`) is the borrow `elem` with its origin, so binding the payload borrows that root again;
    dropping it ends the borrows it registered on the root (nothing of the value drops: a borrow owns nothing). The
    binding is no root: what is read through it carries the payload's origin."""

    def elem_origin():
        return lb_acc(e, in_(e, "elem"), "origin")

    x.append(e.impl_interface(e.v("lpb"), t(e, "root_m"), p("tracked", in_(e, "st"))))
    x.append(
        e.impl_interface(
            e.v("lpb"),
            binding_t(e),
            p(
                "use",
                e.seq(
                    e.ret(
                        retag_use(
                            e,
                            binding_use(
                                e,
                                in_(e, "inner"),
                                mk(
                                    e,
                                    "lps",
                                    p("setter", a(e, "setter")),
                                    p("ty", in_(e, "ty")),
                                    p("elem", in_(e, "elem")),
                                    p("id", in_(e, "id")),
                                    p("ids", in_(e, "ids")),
                                ),
                                a(e, "code"),
                            ),
                            in_(e, "ty"),
                        )
                    ),
                ),
            ),
            p(
                "drop",
                body(
                    e,
                    e.let(
                        "__rd",
                        root_drop_m(
                            e,
                            in_(e, "st"),
                            e.cat(e.s("dropped ("), ty_desc(e, in_(e, "ty")), e.s(")")),
                            code_t(e),
                        ),
                    ),
                    e.foreach(
                        in_(e, "ids"),
                        "__pi",
                        _unreserve(e, elem_origin(), e.opt_some(int_t(e), e.v("__pi"))),
                    ),
                    e.ret(e.eresult_ok(code_t(e), code_none(e, loc(e)))),
                ),
            ),
            p(
                "fork",
                _lpb(e, tm.fork_inner(e, binding_t(e), in_(e, "inner")), state_copy(e, in_(e, "st")), in_(e, "ids")),
            ),
            p(
                "merge",
                body(
                    e,
                    e.let("inners", e.list_new(binding_t(e))),
                    e.foreach(
                        a(e, "others"),
                        "o",
                        e.push(e.v("inners"), e.call_m(reinterpret(e, e.v("o"), "lpb"), "inner", e.tup())),
                    ),
                    *states_merge(e, in_(e, "st"), a(e, "others"), "lpb", "mst"),
                    e.let(
                        "m",
                        unwrap_m(
                            e,
                            bim(e, binding_t(e), "merge", in_(e, "inner"), rec_xl(e, p("others", e.v("inners")))),
                            binding_t(e),
                        ),
                    ),
                    e.ret(e.eresult_ok(binding_t(e), _lpb(e, e.v("m"), e.v("mst"), in_(e, "ids")))),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v("lps"),
            setter_t(e),
            p("get", setter_get_inner(e, in_(e, "setter"), "lpb")),
            # the binding as it is now keeps its tracker state (the current fork's)
            p(
                "set",
                setter_set_inner(
                    e,
                    in_(e, "setter"),
                    "lpb",
                    lambda cur: _lpb(e, a(e, "new_binding"), e.call_m(cur, "st", e.tup()), in_(e, "ids")),
                    a(e, "drop_modified"),
                ),
            ),
        )
    )


def payload_borrow_bind(e, x, obj, under, elem):
    """`bind` and `initial_bind` of the type `obj` whose values hold a borrow as a payload (an option of a borrow, a
    union with one): `under` its representation's type, `elem` the payload's borrow type (expressions over `obj`'s
    fields; the client binds this module's exports, `bind_exports`). The value binds as its representation, wrapped by
    an `lpb`: binding it borrows the payload's origin at its kind and path (refused while that conflicts; the root
    cannot drop, move or be reassigned while the binding lives), so the value cannot outlive what it borrows and
    `match`ing the binding yields the tracked borrow. A parameter of the type registers nothing: the caller holds
    its argument for the call (values.atz's `arg_i`)."""
    br_t = e.mb.types_bind_result()

    def wrapped(inner, ids):
        return mk(
            e,
            "lpb",
            p("inner", inner),
            p("ty", outer(e)),
            p("elem", elem),
            p("st", e.call_m(tr(e), "state_new", e.tup())),
            p("id", e.v("id")),
            p("ids", ids),
        )

    def fresh():
        return [
            e.let("id", e.call_m(tr(e), "next_id", e.tup())),
            e.let("ids", e.list_new(int_t(e))),
        ]

    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                body(
                    e,
                    *under_bind(e, "payload borrow", under, br_t),
                    *fresh(),
                    e.if_only(
                        has_origin(e, lb_acc(e, elem, "origin")),
                        e.seq(
                            e.let(
                                "__b",
                                unwrap_m(
                                    e,
                                    e.call_m(
                                        tr(e),
                                        "borrow",
                                        e.rec(
                                            p("xx", xx(e)),
                                            p("loc", loc(e)),
                                            p("root", origin_root(e, lb_acc(e, elem, "origin"))),
                                            p("path", lb_acc(e, elem, "path")),
                                            p("kind", lb_acc(e, elem, "kind")),
                                            p("id", e.v("id")),
                                            p("via", origin_via(e, lb_acc(e, elem, "origin"))),
                                        ),
                                    ),
                                    br_t,
                                ),
                            ),
                            e.push(e.v("ids"), e.v("id")),
                        ),
                    ),
                    e.ret(
                        e.eresult_ok(
                            br_t,
                            e.call(
                                e.mb.eval_bind_result(),
                                e.rec(
                                    p("code", e.fld(e.v("r"), "code")),
                                    p("binding", wrapped(e.fld(e.v("r"), "binding"), e.v("ids"))),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(obj),
            e.mb.eval_aspect_initial_bind(),
            p(
                "initial_bind",
                body(
                    e,
                    *under_initial_bind(e, "payload borrow", under, a(e, "slot")),
                    *fresh(),
                    e.ret(e.eresult_ok(binding_t(e), wrapped(e.v("r"), e.v("ids")))),
                ),
            ),
        )
    )


def _lmeth(e, x):
    """`lmeth`: a bound method reached through a reference: its call borrows the receiver as the method's type
    declares (values.atz's `mkind_i`) and gives a `borrow` result the receiver's provenance and reservation (`held`)
    and its capability, shared when the method only shares its receiver (`ms_shared`: a shared value's element, say);
    a value result ends the reservation (the receiver is consumed by the call)."""
    no = e.mb.as_(e.b(False), bool_t(e))
    self_type(
        e,
        x,
        "lmeth",
        e.cat(e.s("tracked "), ty_desc(e, cve_type(e, in_(e, "mcv")))),
        e.aspect_dispatch(asp_id(e, "function")),
        no,
        cast_to_panic(e),
        no,
        cast_to_panic(e),
        no,
    )

    def mt():
        return cve_type(e, in_(e, "mcv"))

    def fimpl():
        return lookup_v(e, xx(e), mt(), asp_iface(e, "function"))

    x.append(
        e.impl_interface(
            e.v("lmeth"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let(
                        "kinds",
                        bim0(
                            e,
                            _mkind_t(e),
                            "method_kinds",
                            lookup_v(e, xx(e), mt(), _mkind_t(e)),
                        ),
                    ),
                    e.let("sk", e.fld(e.v("kinds"), "self")),
                    e.if_only(
                        and_b(
                            e,
                            ms_is(e, e.v("sk"), "mut"),
                            e.not_(is_mut(e, in_(e, "cap"))),
                        ),
                        ret_m(
                            e,
                            err_cve(
                                e,
                                loc(e),
                                e.cat(
                                    ty_desc(e, mt()),
                                    e.s(" mutates its receiver, reached through a shared reference"),
                                ),
                            ),
                        ),
                    ),
                    # the receiver is held as a borrow for the call under its reservation or a new one (`rh`), in
                    # two phases as in Rust: shared while the inner call converts the arguments (`promote_m`: checked
                    # against the live borrows), and for a `mut` self promoted to mutable once it has them (checked
                    # against the borrows still live: a bound element reference, say; one consumed by the conversion,
                    # `v.push(v.at(0))`, is gone); meanwhile the awaited promotion is registered with the tracker
                    # (`activate`), which refuses an argument holding a borrow of the receiver for the call
                    # (`arg_hold`). The result derives from `rh` or ends it below.
                    e.let(
                        "tracked",
                        and_b(e, e.not_(ms_is(e, e.v("sk"), "inherit")), has_origin(e, in_(e, "origin"))),
                    ),
                    e.let(
                        "rh",
                        e.if_else(
                            e.v("tracked"),
                            e.opt_some(
                                int_t(e),
                                promote_m(
                                    e,
                                    in_(e, "origin"),
                                    in_(e, "held"),
                                    in_(e, "path"),
                                    bk(e, False),
                                    "receiver",
                                    cve_t(e),
                                ),
                            ),
                            in_(e, "held"),
                        ),
                    ),
                    e.let("activates", and_b(e, e.v("tracked"), ms_is(e, e.v("sk"), "mut"))),
                    e.if_only(
                        e.v("activates"),
                        e.seq(
                            e.let(
                                "__act",
                                e.call_m(
                                    tr(e),
                                    "activate",
                                    e.rec(
                                        p("loc", loc(e)),
                                        p("root", e.fld(origin_root(e, in_(e, "origin")), "id")),
                                        p("path", in_(e, "path")),
                                        p("id", e.fld(e.v("rh"), "value")),
                                    ),
                                ),
                            )
                        ),
                    ),
                    e.let(
                        "rr",
                        bim(
                            e,
                            asp_iface(e, "function"),
                            "call",
                            fimpl(),
                            rec_xl(
                                e,
                                p("function", in_(e, "mcv")),
                                p("argument", a(e, "argument")),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.v("activates"),
                        e.seq(
                            e.let(
                                "__dact",
                                e.call_m(tr(e), "deactivate", e.rec(p("id", e.fld(e.v("rh"), "value")))),
                            )
                        ),
                    ),
                    e.let("r", unwrap_cve_m(e, e.v("rr"))),
                    e.if_only(
                        e.v("activates"),
                        e.seq(
                            e.let(
                                "__pm",
                                promote_m(
                                    e, in_(e, "origin"), e.v("rh"), in_(e, "path"), bk(e, True), "receiver", cve_t(e)
                                ),
                            )
                        ),
                    ),
                    e.let("is_borrow", mr_is_borrow(e, e.fld(e.v("kinds"), "result"))),
                    e.if_only(
                        e.not_(e.v("is_borrow")),
                        e.seq(_unreserve(e, in_(e, "origin"), e.v("rh")), loans_release(e, in_(e, "loans"))),
                    ),
                    *call_result(
                        e,
                        e.if_else(
                            e.v("is_borrow"),
                            wrap_m(
                                e,
                                e.v("r"),
                                e.if_else(ms_is(e, e.v("sk"), "shared"), bk(e, False), in_(e, "cap")),
                                in_(e, "origin"),
                                in_(e, "path"),
                                e.dstr("*"),
                                e.v("rh"),
                                in_(e, "loans"),
                                cve_t(e),
                            ),
                            e.v("r"),
                        ),
                    ),
                ),
            ),
            p(
                "exception_type",
                bim(
                    e,
                    asp_iface(e, "function"),
                    "exception_type",
                    fimpl(),
                    rec_xl(e, p("function", in_(e, "mcv"))),
                ),
            ),
        )
    )


def _derive_fns(e, x):
    """`lifetimes.ref({xx, loc, type})` / `lifetimes.mut(...)`: host functions (callable from host code with a
    context, like option.types) yielding the shared / mutable borrow type of `type` (an owner type, `owner_m`: the
    reference reads as its under; any other type: as itself); `lifetimes.ref_type(T)` / `lifetimes.mut_type(T)`:
    the same as constant functions, for a module's own bindings (`ropt_ref = lt.ref_type(ropt_t)`: a borrow type of
    a plain record, a union or an owner, declared where the module declares its types)."""
    for name, mut in [("c_ref", False), ("c_mut", True)]:
        fn_def(
            e,
            x,
            TARGET,
            name,
            e.rec(
                p("xx", e.types_expr_context()),
                p("loc", e.types_loc()),
                p("type", ty(e)),
            ),
            ty(e),
        )
        fn_impl(
            e,
            x,
            name,
            body(
                e,
                e.let("__ho", has(e, xx(e), a(e, "type"), "owner_m")),
                # the under: the end of the chain of owners (an owned union's view is an owner over its tuple)
                e.let("__u", e.rec(p("v", a(e, "type")))),
                e.mb.labeled(
                    "__ch",
                    e.mb.loop(
                        e.seq(
                            e.if_only(
                                e.not_(has(e, xx(e), e.fld(e.v("__u"), "v"), "owner_m")), e.mb.return_label("__ch")
                            ),
                            e.mb.set(e.fld(e.v("__u"), "v"), acc(e, xx(e), e.fld(e.v("__u"), "v"), "owner_m", "under")),
                        )
                    ),
                ),
                e.ret(
                    lb(
                        e,
                        bk(e, mut),
                        e.fld(e.v("__u"), "v"),
                        e.if_else(
                            e.v("__ho"),
                            e.opt_some(ty(e), a(e, "type")),
                            e.opt_none(ty(e)),
                        ),
                        e.b(True),
                        no_origin(e),
                        empty_path(e),
                        e.opt_none(int_t(e)),
                    )
                ),
            ),
        )
    for name, mut in [("ref_type", False), ("mut_type", True)]:
        label = "lifetimes." + name
        tm.const_fn(
            e,
            x,
            name + "_b",
            label,
            body(
                e,
                e.let("argv", a(e, "argument")),
                e.if_only(
                    e.not_(cve_has(e, e.v("argv"))), ret_m(e, err_cve(e, loc(e), label + ": argument has no value"))
                ),
                *tm.const_type_arg(e, label, e.v("argv"), "under"),
                e.ret(
                    ok_cve(
                        e,
                        unwrap_cve_m(
                            e,
                            tm.const_eval_in(
                                e,
                                xx(e),
                                loc(e),
                                e.stage(
                                    e.lower(
                                        tm.hf_rec(
                                            e,
                                            "c_mut" if mut else "c_ref",
                                            p("xx", xx(e)),
                                            p("loc", loc(e)),
                                            p("type", e.v("under")),
                                        )
                                    )
                                ),
                            ),
                        ),
                    )
                ),
            ),
            result="type",
            arg="type",
        )


def defs(e, x):
    """The borrow objects and interfaces (`d` is the module's define set)."""
    root_id = [p("st", rstate_t(e, module=True)), p("id", int_t(e))]
    def_iface(e, x, "owner_m", p("under", ty(e)))
    # A reference to an owned binding (destructor's `oref`): the owner type it refers to. Reached from a root (a part
    # of an owned record through a reference to it, the payload of a borrowed union), `h_wrap` makes it a borrow of
    # that owner at the root.
    def_iface(e, x, "owner_ref_m", p("owner", ty(e)))
    # A type whose values hold loans (destructor's owned types; a `lifetimes.call_of` result holds its borrowed
    # arguments'): `loans`, the roots, paths and kinds borrowed while a value lives, and `with_loans(loans)`, the same
    # type holding those instead.
    def_iface(
        e,
        x,
        "loans_m",
        p("loans", e.list_type(loan_t(e, module=True))),
        ("with_loans", e.list_type(loan_t(e, module=True)), ty(e)),
    )
    # A handle of a wrapper's own: a cell holding the inner binding, for a use that consumes it inside the wrapper
    # (its drop: what the destroy moves out of the inner is recorded in the cell, so the inner dropped after is the
    # inner as the destroy left it).
    def_obj(e, x, "bcell", "binding cell", e.rec(p("v", binding_t(e))))
    def_obj(e, x, "cellsetter", "binding cell setter", e.rec(p("cell", t(e, "bcell"))))
    lb_fields = [
        p("kind", bkind_t(e)),
        p("under", ty(e)),
        p("owned", opt_ty_t(e)),
        p("declared", bool_t(e)),
        p("origin", opt_origin_t(e)),
        p("path", path_t(e)),
        p("held", opt_int_t(e)),
        p("level", opt_io_level_t(e)),
        p("loans", e.list_type(loan_t(e, module=True))),
        p("payload", bool_t(e)),
    ]
    def_iface(e, x, "lb_m", *lb_fields)
    def_obj(e, x, "lborrow", "borrow type", e.rec(*lb_fields))
    def_obj(
        e,
        x,
        "lbb",
        "borrow binding",
        e.rec(
            p("inner", binding_t(e)),
            p("lb", ty(e)),
            *root_id,
            p("lloans", e.list_type(loan_t(e, module=True))),
            p("alias", bool_t(e)),
        ),
    )
    # the binding of a borrowed composite: the value as the reference holds it (a place, or the view it carries); the
    # setter carries no state: it reads the binding's as it is now
    def_obj(
        e,
        x,
        "lbs",
        "borrow binding setter",
        e.rec(
            p("setter", setter_t(e)),
            p("lb", ty(e)),
            p("id", int_t(e)),
            p("lloans", e.list_type(loan_t(e, module=True))),
            p("alias", bool_t(e)),
        ),
    )
    for f, ft in [
        ("inner", binding_t(e)),
        ("st", rstate_t(e, module=True)),
        ("lloans", e.list_type(loan_t(e, module=True))),
    ]:
        x.append(
            e.method_impl(e.v("lbb"), f, e.tup(), e.option_type_some(ft), e.mb.opt_none_type(), e.stage(in_(e, f)))
        )
    # The binding of a value whose payload is a borrow (an option of one, a union with one as a payload: a borrow
    # cast's result): `ty` the value's type, `elem` the payload's borrow type (its origin the borrowed root), `ids`
    # the borrows the binding registered on that root (`payload_borrow_bind`).
    pb_fields = [p("ty", ty(e)), p("elem", ty(e)), p("id", int_t(e)), p("ids", e.list_type(int_t(e)))]
    def_obj(e, x, "lpb", "payload borrow binding", e.rec(p("inner", binding_t(e)), *root_id[:1], *pb_fields))
    def_obj(e, x, "lps", "payload borrow binding setter", e.rec(p("setter", setter_t(e)), *pb_fields))
    for f, ft in [("inner", binding_t(e)), ("st", rstate_t(e, module=True))]:
        x.append(
            e.method_impl(e.v("lpb"), f, e.tup(), e.option_type_some(ft), e.mb.opt_none_type(), e.stage(in_(e, f)))
        )
    provenance = [
        p("cap", bkind_t(e)),
        p("origin", opt_origin_t(e)),
        p("path", path_t(e)),
        p("held", opt_int_t(e)),
        p("loans", e.list_type(loan_t(e, module=True))),
    ]
    def_obj(
        e,
        x,
        "lunion",
        "tracked match",
        e.rec(p("inner", asp_iface(e, "union")), p("through", opt_ty_t(e)), *provenance),
    )
    def_obj(e, x, "lmeth", "tracked method", e.rec(p("mcv", cve_t(e)), *provenance))
    def_iface(e, x, "lbun_m", p("lb", ty(e)))
    def_obj(e, x, "lbun", "unchecked borrow", e.rec(p("lb", ty(e))))
    def_obj(
        e,
        x,
        "braw",
        "borrow raw read",
        e.rec(
            p("under", ty(e)),
            p("self", cve_t(e)),
            p("origin", opt_origin_t(e)),
            p("path", path_t(e)),
            p("held", opt_int_t(e)),
        ),
    )


def build(e, x):
    """The hooks, the borrow types' aspects and `ref`/`mut` (`c_ref`/`c_mut`); after `defs` and the `tracker` let."""
    tm.method(e, x, "bcell", "get", e.tup(), binding_t(e), in_(e, "v"))
    tm.method(e, x, "bcell", "put", binding_t(e), e.tup(), e.seq(e.mb.set(in_(e, "v"), e.v("arg")), e.ret(e.tup())))
    x.append(
        e.impl_interface(
            e.v("cellsetter"),
            setter_t(e),
            p("get", e.opt_some(binding_t(e), e.call_m(in_(e, "cell"), "get", e.tup()))),
            p(
                "set",
                body(
                    e,
                    e.call_m(in_(e, "cell"), "put", a(e, "new_binding")),
                    e.ret(e.mb.as_(e.b(True), bool_t(e))),
                ),
            ),
        )
    )
    _host_fns(e, x)
    _lborrow(e, x)
    _lmeth(e, x)
    _lunion_impl(e, x)
    _braw(e, x)
    _lbun(e, x)
    _lpb_impl(e, x)
    _derive_fns(e, x)


VALUE_EXPORTS = [
    "tracker",
    "raw_key",
    "h_cat",
    "h_use",
    "h_wrap",
    "lborrow_ident_id",
    "owner_m_id",
    "owner_ref_m_id",
    "loans_m_id",
]
TYPE_EXPORTS = ["lb_m", "owner_m", "owner_ref_m", "loans_m"]
# The tracker's interfaces of a root binding (`root_m`: its own state) and a level holder (`holder_m`): the sets'
# module defines them (lifetimes.py); the sys layers' root bindings (destructor's, a bound union's) implement them.
SYS_TYPE_EXPORTS = ["root_m", "holder_m"]
NEW_EXPORTS = ["lborrow", "lunion", "braw", "bcell", "cellsetter", "lbun", "lpb"]
# What lifetimes.atz (the public surface) re-exports of these: the interfaces and the ids recognizing the borrow and
# owner types; the tracker, the hooks, the object constructors, the tracker interfaces and the `raw` key are the sys
# surface's alone.
PUBLIC_EXPORTS = ["lborrow_ident_id", "owner_m_id", "owner_ref_m_id", "loans_m_id", *TYPE_EXPORTS]


def exports(e):
    """The fields lifetimes.atz exports for destructor.atz: the tracker, the hooks and ids as they are, the
    interfaces as their types, the objects as their constructors."""
    return (
        [p(n, e.v(n)) for n in VALUE_EXPORTS]
        + [p(n, t(e, n)) for n in TYPE_EXPORTS + SYS_TYPE_EXPORTS]
        + [p(n + "_new", e.fld(e.v(n), "new")) for n in NEW_EXPORTS]
    )


def bind_exports(e, x, lib):
    """Statements binding what `exports` exported from the imported module `lib` (an expression) under the names the
    builders here use: an interface as `{type}`, an object as `{new}`."""
    for n in VALUE_EXPORTS:
        x.append(e.let(n, e.fld(lib, n)))
    # The host functions among them fail (fn_fails in `_host_fns`): their calls here are unwrapped too.
    tm.fails_imported(e, "h_cat", code_t(e))
    tm.fails_imported(e, "h_use", int_t(e), boxed=e.mb.types_int_box())
    tm.fails_imported(e, "h_wrap", cve_t(e))
    for n in TYPE_EXPORTS + SYS_TYPE_EXPORTS:
        x.append(e.let(n, e.rec(p("type", e.fld(lib, n)))))
    for n in NEW_EXPORTS:
        x.append(e.let(n, e.rec(p("new", e.fld(lib, n + "_new")))))


LEVELED_SPEC = ("rec", [("level", "int"), ("type", "type")])


def CALL_OF_SPEC(e):
    return ("rec", [("dep", "wrapper"), ("params", ("tuple", "type", ty(e))), ("ret", "type")])


def func_builder(e, x):
    """Functions whose borrows have lifetimes, as Rust's `fn f<'a, 'b, 'c>(x: &'a T, y: &'b U) -> &'c V where
    'a: 'c, 'b: 'c`, built from three const functions a function builder (a target kit's) composes:
    `lifetimes.input({level, type})` is the borrow type `type` as an input of the function at `level` (each
    parameter its own, in order), `lifetimes.output({level, type})` the same as its output (at the level after the
    inputs); either yields `type` itself when it is not a borrow type. The function is defined with those types (the
    target's `func_dep`), and `lifetimes.call_of({dep, params, ret})` is the callable over it (`dep` the function's
    lowering wrapper, as the target's `func_dep` yields it; `params`, `ret` its parameter and result types as made
    above): a constant callable (its lowering wrapper; the function in a body). All three serve runtime arguments
    too (a dependency is a host value), as the targets' factories do. Levels need no set to qualify them: a level
    never leaves the body of its function, so every level in a body is that function's own.

    In the body, a parameter's references carry its level, as does everything reached from them (fields, elements,
    `match`, reborrows); converting to the output checks the level (`_lborrow`'s cast): the result can only be
    reached from a borrowed parameter (a local's borrow carries none), never with a stronger kind. At a call, the
    arguments convert to the inputs without taking a level, and the result is a declared borrow whose loans are the
    borrowed arguments' roots and paths, each registered at the call as a borrow of its root: while the result lives
    (bound, moved on, or carried out of a block as a value) those roots stay borrowed as the loan's kind (dropping,
    moving or reassigning them, or borrowing them against that kind, is refused), until it is dropped or consumed as a
    plain value. A result of a type
    holding loans (`loans_m`: an owned type, destructor.atz) holds the same loans, each as its parameter's kind: a
    pending operation on its arguments keeps them borrowed until it is dropped; such a value only converts to a type
    holding its loans, so it never outlives the caller's bindings by being passed or returned as a plain owned
    value. Inside a body with
    levels, the result also carries the latest level its borrowed arguments carry (none when one carries none), so
    a function can return what a call over its parameters returns."""
    def_iface(e, x, "lfn_m", p("dep", e.mb.eval_value()))
    def_obj(
        e,
        x,
        "lfn",
        "lifetime function",
        e.rec(p("dep", e.mb.eval_value()), p("params", e.list_type(ty(e))), p("ret", ty(e))),
    )
    x.append(e.impl_interface(e.v("lfn"), t(e, "lfn_m"), p("dep", in_(e, "dep"))))
    self_type(
        e,
        x,
        "lfn",
        e.s("lifetime function"),
        e.aspect_dispatch(asp_id(e, "function")),
        e.mb.as_(e.b(False), bool_t(e)),
        e.mb.panic(e.s("cast_from unreachable")),
        e.mb.as_(e.b(False), bool_t(e)),
        cast_to_panic(e),
        body(e, e.ret(has(e, xx(e), a(e, "other"), "lfn_m"))),
    )
    er_t = e.call(e.mb.types_eresult(), cve_t(e))

    def is_input(t_):
        return and_b(
            e,
            is_lb(e, t_),
            and_b(e, e.fld(lb_acc(e, t_, "level"), "is_some"), e.not_(is_output(e, lb_acc(e, t_, "level")))),
        )

    x.append(
        e.impl_interface(
            e.v("lfn"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    # the arguments: the one argument itself for one parameter, else the tuple's parts
                    e.let("n", e.fld(in_(e, "params"), "len")),
                    e.let("elems", e.list_new(cve_t(e))),
                    e.if_else(
                        e.eq(e.v("n"), e.int_of(1)),
                        e.push(e.v("elems"), a(e, "argument")),
                        e.seq(
                            e.let("tk", tm.tuple_parts(e, xx(e), loc(e), a(e, "argument"))),
                            e.if_only(
                                e.not_(e.fld(e.v("tk"), "is_some")),
                                ret_m(e, err_cve(e, loc(e), "lifetime function: the argument must be a tuple")),
                            ),
                            e.foreach(
                                e.fld(e.v("tk"), "value"),
                                "er",
                                e.push(e.v("elems"), unwrap_cve_m(e, e.v("er"))),
                            ),
                        ),
                    ),
                    e.if_only(
                        e.not_(e.eq(e.fld(e.v("elems"), "len"), e.v("n"))),
                        ret_m(
                            e,
                            err_cve(e, loc(e), "lifetime function: the call has the wrong number of arguments"),
                        ),
                    ),
                    # each converted to its parameter type; a borrowed one's provenance is a loan of the result (the
                    # loans to register: root, path and kind)
                    e.let("loans", e.list_new(_loan_spec_t(e))),
                    # the latest level the borrowed arguments carry (a result lives no longer than the shortest of
                    # them); none when one carries none
                    e.let(
                        "rl",
                        e.rec(
                            p("v", e.int_of(0)),
                            p("any", e.mb.as_(e.b(False), bool_t(e))),
                            p("ok", e.mb.as_(e.b(True), bool_t(e))),
                        ),
                    ),
                    e.let("fields", e.map_new(e.mb.types_constkey(), er_t)),
                    e.let("k", e.rec(p("v", e.int_of(0)))),
                    # each converted argument borrow is held for the call (target_mb's `fn_call_impl` alike): all of
                    # the call's argument borrows coexist, so overlapping ones (a mutable one and any other of a
                    # related path) are refused; the holds end once the call has its arguments
                    tm.arg_holds_let(e),
                    e.foreach(
                        in_(e, "params"),
                        "pt",
                        e.seq(
                            e.let(
                                "acv",
                                unwrap_cve_m(
                                    e,
                                    cast_value(
                                        e,
                                        xx(e),
                                        loc(e),
                                        e.v("pt"),
                                        e.call_m(e.v("elems"), "get", e.fld(e.v("k"), "v")),
                                    ),
                                ),
                            ),
                            *tm.arg_hold_stmts(e, "acv", lambda errs: ret_m(e, e.eresult_errs(cve_t(e), errs))),
                            e.let("at", cve_type(e, e.v("acv"))),
                            # a borrowed argument: its own provenance is a loan (as the parameter's kind), and the
                            # loans it holds (another call's result passed on) stay the result's (registered anew
                            # below: the argument's own end as the call consumes it)
                            e.if_only(
                                and_b(e, is_input(e.v("pt")), is_lb(e, e.v("at"))),
                                e.seq(
                                    e.if_only(
                                        has_origin(e, lb_acc(e, e.v("at"), "origin")),
                                        e.push(
                                            e.v("loans"),
                                            e.rec(
                                                p("root", origin_root(e, lb_acc(e, e.v("at"), "origin"))),
                                                p("path", lb_acc(e, e.v("at"), "path")),
                                                p("kind", lb_acc(e, e.v("pt"), "kind")),
                                                p("via", origin_via(e, lb_acc(e, e.v("at"), "origin"))),
                                            ),
                                        ),
                                    ),
                                    e.foreach(
                                        lb_acc(e, e.v("at"), "loans"),
                                        "__al",
                                        e.push(
                                            e.v("loans"),
                                            e.rec(
                                                p("root", e.fld(e.v("__al"), "root")),
                                                p("path", e.fld(e.v("__al"), "path")),
                                                p("kind", e.fld(e.v("__al"), "kind")),
                                                p("via", e.fld(e.v("__al"), "via")),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            e.if_only(
                                is_input(e.v("pt")),
                                e.seq(
                                    e.let(
                                        "cl",
                                        e.if_else(
                                            is_lb(e, e.v("at")),
                                            carried_level(
                                                e, lb_acc(e, e.v("at"), "origin"), lb_acc(e, e.v("at"), "level")
                                            ),
                                            e.opt_none(int_t(e)),
                                        ),
                                    ),
                                    e.if_else(
                                        e.fld(e.v("cl"), "is_some"),
                                        e.seq(
                                            e.mb.set(e.fld(e.v("rl"), "any"), e.mb.as_(e.b(True), bool_t(e))),
                                            e.if_only(
                                                e.mb.operator_gt(e.fld(e.v("cl"), "value"), e.fld(e.v("rl"), "v")),
                                                e.mb.set(e.fld(e.v("rl"), "v"), e.fld(e.v("cl"), "value")),
                                            ),
                                        ),
                                        e.mb.set(e.fld(e.v("rl"), "ok"), e.mb.as_(e.b(False), bool_t(e))),
                                    ),
                                ),
                            ),
                            e.call_m(
                                e.v("fields"),
                                "put",
                                e.tup(tm.index_key(e, e.fld(e.v("k"), "v")), ok_cve(e, e.v("acv"))),
                            ),
                            e.incr(e.fld(e.v("k"), "v")),
                        ),
                    ),
                    tm.arg_holds_release(e),
                    # no `loans_end` over the arguments here (unlike `fn_call_impl`): a borrow argument's loans stay
                    # the result's, carried into the converted type (`release_to` keeps them: the parameter is an
                    # input, not an output) and registered anew below with the result's own ids
                    e.let(
                        "argcv",
                        e.if_else(
                            e.eq(e.v("n"), e.int_of(1)),
                            unwrap_cve_m(e, e.call_m(e.v("fields"), "get", tm.index_key(e, e.int_of(0)))),
                            bim(
                                e,
                                e.mb.eval_target(),
                                "record",
                                e.fld(xx(e), "target"),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("code", code_none(e, loc(e))),
                                    p("fields", e.v("fields")),
                                ),
                            ),
                        ),
                    ),
                    e.let(
                        "r",
                        unwrap_cve_m(
                            e,
                            tm.const_eval_in(
                                e,
                                xx(e),
                                loc(e),
                                e.stage(e.call(e.lower(in_(e, "dep")), e.mb.graft(e.v("argcv")))),
                            ),
                        ),
                    ),
                    # the result's loans, each a borrow registered now (checked: a conflicting live borrow is an
                    # error), its id in the loan: the result ends them where it ends
                    e.let("rloans", e.list_new(loan_t(e))),
                    e.if_only(
                        or_b(
                            e,
                            has(e, xx(e), in_(e, "ret"), "loans_m"),
                            and_b(e, is_lb(e, in_(e, "ret")), is_output(e, lb_acc(e, in_(e, "ret"), "level"))),
                        ),
                        e.seq(
                            e.foreach(
                                e.v("loans"),
                                "__nl",
                                e.seq(
                                    e.let("lid", e.call_m(tr(e), "next_id", e.tup())),
                                    e.let(
                                        "__nlb",
                                        unwrap_m(
                                            e,
                                            e.call_m(
                                                tr(e),
                                                "borrow",
                                                e.rec(
                                                    p("xx", xx(e)),
                                                    p("loc", loc(e)),
                                                    p("root", e.fld(e.v("__nl"), "root")),
                                                    p("path", e.fld(e.v("__nl"), "path")),
                                                    p("kind", e.fld(e.v("__nl"), "kind")),
                                                    p("id", e.v("lid")),
                                                    p("via", e.fld(e.v("__nl"), "via")),
                                                ),
                                            ),
                                            cve_t(e),
                                        ),
                                    ),
                                    e.push(
                                        e.v("rloans"),
                                        e.rec(
                                            p("root", e.fld(e.v("__nl"), "root")),
                                            p("path", e.fld(e.v("__nl"), "path")),
                                            p("kind", e.fld(e.v("__nl"), "kind")),
                                            p("id", e.v("lid")),
                                            p("via", e.fld(e.v("__nl"), "via")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                    # a result of a type holding loans holds the borrowed arguments'
                    e.if_only(
                        has(e, xx(e), in_(e, "ret"), "loans_m"),
                        ret_m(
                            e,
                            ok_cve(
                                e,
                                retag_m(
                                    e,
                                    e.v("r"),
                                    bim(
                                        e,
                                        lt(e, "loans_m"),
                                        "with_loans",
                                        e.fld(lookup(e, xx(e), in_(e, "ret"), lt(e, "loans_m")), "value"),
                                        e.v("rloans"),
                                    ),
                                    cve_t(e),
                                ),
                            ),
                        ),
                    ),
                    # an output result is a declared borrow holding the loans (no origin: a root of its own)
                    e.if_only(
                        e.not_(and_b(e, is_lb(e, in_(e, "ret")), is_output(e, lb_acc(e, in_(e, "ret"), "level")))),
                        ret_m(e, ok_cve(e, e.v("r"))),
                    ),
                    e.ret(
                        ok_cve(
                            e,
                            retag_m(
                                e,
                                e.v("r"),
                                lb(
                                    e,
                                    lb_acc(e, in_(e, "ret"), "kind"),
                                    lb_acc(e, in_(e, "ret"), "under"),
                                    lb_acc(e, in_(e, "ret"), "owned"),
                                    e.b(True),
                                    no_origin(e),
                                    empty_path(e),
                                    e.opt_none(int_t(e)),
                                    level=e.if_else(
                                        and_b(e, e.fld(e.v("rl"), "any"), e.fld(e.v("rl"), "ok")),
                                        e.opt_some(
                                            io_level_t(e),
                                            e.rec(
                                                p("level", e.fld(e.v("rl"), "v")),
                                                p("output", e.mb.as_(e.b(False), bool_t(e))),
                                            ),
                                        ),
                                        e.opt_none(io_level_t(e)),
                                    ),
                                    loans=e.v("rloans"),
                                ),
                                cve_t(e),
                            ),
                        )
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )

    def lowered(value):
        """The const function's result: the host value `value` lowered into the caller's stage."""
        return e.ret(ok_cve(e, unwrap_cve_m(e, tm.const_eval_in(e, xx(e), loc(e), e.stage(e.lower(value))))))

    for name, output in [("input", False), ("output", True)]:
        label = "lifetimes." + name
        tm.const_fn(
            e,
            x,
            name + "_b",
            label,
            body(
                e,
                *tm.const_arg(
                    e,
                    label,
                    a(e, "argument"),
                    LEVELED_SPEC,
                    "__a",
                ),
                e.let("bt", e.fld(e.v("__a"), "type")),
                e.if_only(e.not_(is_lb(e, e.v("bt"))), lowered(e.v("bt"))),
                e.let(
                    "lt",
                    lb(
                        e,
                        lb_acc(e, e.v("bt"), "kind"),
                        lb_acc(e, e.v("bt"), "under"),
                        lb_acc(e, e.v("bt"), "owned"),
                        e.b(True),
                        no_origin(e),
                        empty_path(e),
                        e.opt_none(int_t(e)),
                        level=e.opt_some(
                            io_level_t(e),
                            e.rec(
                                p("level", e.fld(e.v("__a"), "level")),
                                p("output", e.mb.as_(e.b(output), bool_t(e))),
                            ),
                        ),
                    ),
                ),
                lowered(e.v("lt")),
            ),
            result="type",
            arg=LEVELED_SPEC,
        )
    tm.const_fn(
        e,
        x,
        "call_of_b",
        "lifetimes.call_of",
        body(
            e,
            *tm.const_arg(
                e,
                "lifetimes.call_of",
                a(e, "argument"),
                CALL_OF_SPEC(e),
                "__a",
            ),
            e.let(
                "lfw",
                tm.lower_wrap(
                    e,
                    mk(
                        e,
                        "lfn",
                        p("dep", e.fld(e.v("__a"), "dep")),
                        p("params", e.fld(e.v("__a"), "params")),
                        p("ret", e.fld(e.v("__a"), "ret")),
                    ),
                ),
            ),
            lowered(e.v("lfw")),
        ),
        result="wrapper",
        arg=CALL_OF_SPEC(e),
    )
