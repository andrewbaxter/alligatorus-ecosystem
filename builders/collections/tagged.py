"""Builders of the binding of a tagged value (a union, an option: a tuple of a tag and parts) whose payloads drop,
shared by union.py and option.py: a module calls `bound(e, sh, x)` among its objects and `bound_type(e, sh, x)` among
its type's impls, `sh` the `Shape` telling how to read its type's variants.

A part is a variant's own (its payload, one that drops: `comps`) or a shared slot (a scalar leaf of the payloads that
do not drop, a union's `pooled`). A bound tagged value binds each part through its own type (an owned payload tracks
its own moves; a slot is a plain value), keeps the variants it may be (`active`) and drops, by its tag, the payload of
each active variant; a use is a reference to the binding: matched, a case's extraction narrows it to the case's
variant and loads the payload's binding (an owned payload moves into the case by default; a payload in shared slots is
rebuilt from them); taken whole it loads every part into a new value; borrowed (cast to a borrow type over its tuple,
lifetimes.atz) it borrows every part in place. The binding is a root in the borrow tracker: matching, taking and
assigning it are uses checked against the borrows of it."""

from .. import target_mb as tm
from ..eco_mb import p
from ..memory.borrows import (
    bk,
    empty_path,
    is_lb,
    is_lb_over,
    is_mut,
    is_owner_over,
    lb,
    lb_acc,
    merge_gen,
    origin_of,
    root_drop_m,
    slot_retagged,
    tr,
    use_m,
)
from ..target_mb import (
    drop_id,
    a,
    acc,
    and_b,
    asp_id,
    bim,
    bim0,
    body,
    bool_t,
    cast_value,
    code_none,
    code_seq,
    code_t,
    const_eval_in,
    count_let,
    cv_no,
    cv_of,
    cve_code,
    cve_t,
    def_iface,
    def_obj,
    graft,
    has,
    in_,
    int_t,
    is_equal,
    loc,
    lookup,
    lv,
    mk,
    ok_cve,
    or_b,
    outer,
    reinterpret,
    retag_values,
    self_type,
    t,
    ty,
    ty_desc,
    unwrap_m,
    xx,
)


class Shape:
    """How a tagged type reads: `f(e, ty, field)` (with the method's `xx`) and `f_bare(e, ty, field)` (without) read
    the field of the type object `ty`: `names` (constkeys, the variants in order), `comps` (each variant's own part
    index, an option), `pooled` (each variant's slots' part indices, an option), `drops` (each variant's payload
    drops), `estores` (each variant's stored type), `elems` (each variant's payload type), `i32`, `unit`, `pt` (the
    tuple); `tag_test(e, tag_cv, ty, index, ret_t)` stages the
    test of the tag code value against a variant index (a host int) as a code value (errors leaving as `ret_t`);
    `pair_in(e)` is the tuple type inside the type's own methods; `obj` names the module's type object."""

    def __init__(self, obj, f, f_bare, tag_test, pair_in):
        self.obj = obj
        self.f = f
        self.f_bare = f_bare
        self.tag_test = tag_test
        self.pair_in = pair_in


def component(e, pair_cv, index_expr, fail=None):
    """The component `index_expr` (a host int: a component index plus one, after the tag) of the tuple `pair_cv`,
    projected (the tuple's record aspect: reading it takes nothing else out of the tuple, whose other components
    belong to inactive variants); its errors leave by `fail` (a `Fail`), or the method as an eresult of a code
    value."""
    res = e.call_m(tm.composite_parts(e, pair_cv, "record"), "get", tm.index_key(e, index_expr))
    if fail is not None:
        return tm.unwrap_or(e, res, fail)
    return unwrap_m(e, res, cve_t(e))


def flat_join(e, ty_, leaves):
    """The value of `ty_` over `leaves` (code values of its leaves' slot types, in order): the target's
    `flat_join`."""
    return e.call(
        e.lower(e.fld(e.v("lib"), "flat_join")),
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("ty", ty_), p("leaves", leaves)),
    )


def _codes(e, *codes):
    """The target's sequence of the host code values `codes`; errors return an eresult(cve)."""
    return unwrap_m(e, code_seq(e, *codes), e.mb.types_cve())


def _bt(e):
    return e.mb.eval_binding()


def _st(e):
    return e.mb.builtin("eval", "binding_setter")


def _ub_new(e, ut, tag, parts, active, gen, id_):
    return mk(
        e,
        "ubinding",
        p("ut", ut),
        p("tag", tag),
        p("parts", parts),
        p("active", active),
        p("gen", gen),
        p("id", id_),
    )


def _ub_with(e, ub, tag, parts, active):
    """The union binding `ub` with new parts: the same root (its type, generation and id)."""
    return _ub_new(
        e,
        e.call_m(ub, "ut", e.tup()),
        tag,
        parts,
        active,
        e.call_m(ub, "gen", e.tup()),
        e.call_m(ub, "id", e.tup()),
    )


def _ub_origin(e, ub):
    """The provenance of a reference to the union binding `ub`: the binding as the root, in its generation."""
    return origin_of(e, e.call_m(ub, "id", e.tup()), e.call_m(ub, "gen", e.tup()))


def _ub_use(e, ub, kind, ret_t):
    """Statement: a `kind` use of the union binding `ub` (a temporary one, checked against the borrows of it)."""
    return e.let("__u", use_m(e, _ub_origin(e, ub), empty_path(e), kind, e.opt_none(int_t(e)), ret_t))


def _ub_get(e, ret_t):
    """Inside a `uref` method (errors leaving as `ret_t`): statements binding `ub` to the union binding the
    reference's handle leads to in the method's context (the current fork's own); a handle leading nowhere (the
    binding left its scope, or was consumed) is the error."""
    return [
        e.let(
            "ub",
            e.match_of(
                tm.setter_get(e, in_(e, "setter")),
                "__g",
                None,
                p(
                    "none",
                    tm.ret_m(
                        e, e.eresult_err(ret_t, loc(e), e.s("union reference: its binding is no longer in scope"))
                    ),
                ),
                p("some", reinterpret(e, e.v("__g"), "ubinding")),
            ),
        )
    ]


def _usetter(e, index):
    """Inside a `uref` method: the handle to part `index` (-1 the tag) of the referenced binding."""
    return mk(e, "usetter", p("setter", in_(e, "setter")), p("index", index))


def _use(e, binding, setter, ret_t):
    """Inside a method yielding an eresult of `ret_t`: the use of `binding` through `setter` (its errors leave)."""
    return unwrap_m(
        e,
        bim(
            e,
            _bt(e),
            "use",
            binding,
            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("setter", setter), p("code", code_none(e, loc(e)))),
        ),
        ret_t,
    )


def _set_through(e, setter, binding, drop_modified):
    return bim(
        e,
        _st(e),
        "set",
        setter,
        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("new_binding", binding), p("drop_modified", drop_modified)),
    )


def _consumed(e):
    return e.call(e.mb.eval_binding_setter_consumed(), e.tup())


def _active_all(e, sh, ut):
    """Every variant index of `ut`."""
    return e.mb.labeled(
        "aa",
        e.seq(
            e.let("aal", e.list_new(int_t(e))),
            count_let(e, "aai"),
            e.foreach(
                sh.f(e, ut, "names"),
                "_",
                e.seq(e.push(e.v("aal"), e.fld(e.v("aai"), "v")), e.incr(e.fld(e.v("aai"), "v"))),
            ),
            e.mb.return_to("aa", e.v("aal")),
        ),
    )


def part_owners(e, sh, ut, parts, bind):
    """Statements binding `bind` to the variant owning each of the parts `parts` (a list, in part order) of the tagged
    type `ut`: the variant whose own part it is (`comps`), or -1 for a shared slot."""
    return [
        e.let(bind, e.list_new(int_t(e))),
        count_let(e, bind + "_j"),
        e.foreach(
            parts,
            "_",
            e.seq(
                e.let(bind + "_f", e.rec(p("v", e.int_of(-1)))),
                count_let(e, bind + "_v"),
                e.foreach(
                    sh.f(e, ut, "comps"),
                    bind + "_c",
                    e.seq(
                        e.match_of(
                            e.v(bind + "_c"),
                            bind + "_s",
                            None,
                            p("none", e.seq()),
                            p(
                                "some",
                                e.if_only(
                                    e.eq(e.v(bind + "_s"), e.fld(e.v(bind + "_j"), "v")),
                                    e.mb.set(e.fld(e.v(bind + "_f"), "v"), e.fld(e.v(bind + "_v"), "v")),
                                ),
                            ),
                        ),
                        e.incr(e.fld(e.v(bind + "_v"), "v")),
                    ),
                ),
                e.push(e.v(bind), e.fld(e.v(bind + "_f"), "v")),
                e.incr(e.fld(e.v(bind + "_j"), "v")),
            ),
        ),
    ]


def _bound_of(e, sh, ut, br, br_t):
    """The bind result (an eresult of `br_t`) of the union binding over the tuple binding of the bind result `br` (a
    composite binding: the tag, then the payload components), every variant active, its code `br`'s."""
    return e.mb.labeled(
        "bo",
        e.seq(
            e.let(
                "bps",
                bim(
                    e,
                    e.lower(e.fld(e.v("values"), "binding_parts")),
                    "binding_parts",
                    e.call(
                        e.mb.must_reinterpret(),
                        e.tup(e.fld(br, "binding"), e.lower(e.fld(e.v("values"), "binding_parts"))),
                    ),
                    e.tup(),
                ),
            ),
            e.let("btag", e.list_new(_bt(e))),
            e.let("bparts", e.list_new(_bt(e))),
            count_let(e, "bpi"),
            e.foreach(
                e.v("bps"),
                "bp",
                e.seq(
                    e.if_else(
                        e.eq(e.fld(e.v("bpi"), "v"), e.int_of(0)),
                        e.push(e.v("btag"), e.v("bp")),
                        e.push(e.v("bparts"), e.v("bp")),
                    ),
                    e.incr(e.fld(e.v("bpi"), "v")),
                ),
            ),
            e.mb.return_to(
                "bo",
                e.eresult_ok(
                    br_t,
                    e.call(
                        e.mb.eval_bind_result(),
                        e.rec(
                            p("code", e.fld(br, "code")),
                            p(
                                "binding",
                                _ub_new(
                                    e,
                                    ut,
                                    e.call_m(e.v("btag"), "get", e.int_of(0)),
                                    e.v("bparts"),
                                    _active_all(e, sh, ut),
                                    e.call_m(tr(e), "cur_gen", e.tup()),
                                    e.call_m(tr(e), "next_id", e.tup()),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def bound(e, sh, x):
    """The union binding `ubinding{ut, tag, parts, active, gen, id}` of a union whose payloads drop, its use's
    reference type `uref{ut, setter}` and the part setter `usetter{setter, index}` (index -1 the tag). `parts` are
    the payload components' bindings (each bound through its payload type, so an owned payload tracks its own
    moves); `active` the variants the value may be (every one when bound; the one a match case extracts, there);
    `gen` and `id` make it a root in the borrow tracker (lifetimes.atz): a borrow of the union registers against it,
    and matching, taking whole, assigning and dropping the binding are uses checked against the live borrows (a
    match that may move a payload out, and taking it whole, are mutable uses; the test of a tag is shared).

    A use is the reference (no runtime value) carrying only the handle to the binding: each operation reads the binding
    through it in its own context, so a match case (a fork of the scope the reference was read in) works on its own
    copy, and a part's setter is a handle through the union's. Matched, a case's extraction narrows the binding to its
    variant and loads the payload's binding (an owned payload moves into the case's binding by default); taken whole
    (converted to the union type, bound, passed) it loads every part (moving the owned ones) into a new tuple; assigned,
    the old value's live payload drops and the new value binds. Dropping the binding drops, for each active variant, its
    payload's binding when the tag is that variant (a moved one drops nothing). Branches merge their active sets; a
    payload merges over the branches where its variant is active."""
    bt = _bt(e)
    st = _st(e)
    parts_t = e.list_type(bt)
    ints_t = e.list_type(int_t(e))
    def_obj(
        e,
        x,
        "ubinding",
        "union binding",
        e.rec(
            p("ut", ty(e)),
            p("tag", bt),
            p("parts", parts_t),
            p("active", ints_t),
            p("gen", int_t(e)),
            p("id", int_t(e)),
        ),
    )
    tm.accessor(e, x, "ubinding", "ut", ty(e))
    tm.accessor(e, x, "ubinding", "tag", bt)
    tm.accessor(e, x, "ubinding", "parts", parts_t)
    tm.accessor(e, x, "ubinding", "active", ints_t)
    tm.accessor(e, x, "ubinding", "gen", int_t(e))
    tm.accessor(e, x, "ubinding", "id", int_t(e))
    def_obj(e, x, "usetter", "union part setter", e.rec(p("setter", st), p("index", int_t(e))))

    def part_of(ub):
        return e.if_else(
            e.eq(in_(e, "index"), e.int_of(-1)),
            e.call_m(ub, "tag", e.tup()),
            e.call_m(e.call_m(ub, "parts", e.tup()), "get", in_(e, "index")),
        )

    x.append(
        e.impl_interface(
            e.v("usetter"),
            st,
            p(
                "get",
                e.match_of(
                    tm.setter_get(e, in_(e, "setter")),
                    "__g",
                    None,
                    p("none", e.opt_none(bt)),
                    p("some", e.opt_some(bt, part_of(reinterpret(e, e.v("__g"), "ubinding")))),
                ),
            ),
            p(
                "set",
                e.match_of(
                    tm.setter_get(e, in_(e, "setter")),
                    "__g",
                    None,
                    p("none", e.mb.as_(e.b(False), bool_t(e))),
                    p(
                        "some",
                        e.mb.labeled(
                            "us",
                            e.seq(
                                e.let("gb", reinterpret(e, e.v("__g"), "ubinding")),
                                e.let("np", e.list_new(bt)),
                                count_let(e, "npi"),
                                e.foreach(
                                    e.call_m(e.v("gb"), "parts", e.tup()),
                                    "op",
                                    e.seq(
                                        e.push(
                                            e.v("np"),
                                            e.if_else(
                                                e.eq(e.fld(e.v("npi"), "v"), in_(e, "index")),
                                                a(e, "new_binding"),
                                                e.v("op"),
                                            ),
                                        ),
                                        e.incr(e.fld(e.v("npi"), "v")),
                                    ),
                                ),
                                e.mb.return_to(
                                    "us",
                                    _set_through(
                                        e,
                                        in_(e, "setter"),
                                        _ub_with(
                                            e,
                                            e.v("gb"),
                                            e.if_else(
                                                e.eq(in_(e, "index"), e.int_of(-1)),
                                                a(e, "new_binding"),
                                                e.call_m(e.v("gb"), "tag", e.tup()),
                                            ),
                                            e.v("np"),
                                            e.call_m(e.v("gb"), "active", e.tup()),
                                        ),
                                        a(e, "drop_modified"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    def_iface(e, x, "uref_m", p("ut", ty(e)))
    def_obj(e, x, "uref", "union reference", e.rec(p("ut", ty(e)), p("setter", st)))
    x.append(e.impl_interface(e.v("uref"), t(e, "uref_m"), p("ut", in_(e, "ut"))))

    def rec_xl(*fields):
        return e.rec(p("xx", xx(e)), p("loc", loc(e)), *fields)

    def merge_parts():
        """Inside the union binding's merge: `mparts`, the part bindings merged in part order: a variant's own part
        (its payload, one that drops) over the branches where the variant is active (this branch's own when none is),
        a shared slot (a plain leaf of the payloads that do not drop) over every branch."""
        return [
            *part_owners(e, sh, in_(e, "ut"), in_(e, "parts"), "mown"),
            e.let("mparts", e.list_new(bt)),
            count_let(e, "mj"),
            e.foreach(
                in_(e, "parts"),
                "mp",
                e.seq(
                    e.let("vi", e.call_m(e.v("mown"), "get", e.fld(e.v("mj"), "v"))),
                    e.let("act", e.list_new(bt)),
                    e.if_else(
                        e.not_(e.eq(e.v("vi"), e.int_of(-1))),
                        e.seq(
                            e.if_only(
                                tm.any_of(e, in_(e, "active"), "cq", e.eq(e.v("cq"), e.v("vi")), "ct_self"),
                                e.push(e.v("act"), e.v("mp")),
                            ),
                            e.foreach(
                                e.v("obs"),
                                "ob",
                                e.if_only(
                                    tm.any_of(
                                        e,
                                        e.call_m(e.v("ob"), "active", e.tup()),
                                        "cq",
                                        e.eq(e.v("cq"), e.v("vi")),
                                        "ct_other",
                                    ),
                                    e.push(
                                        e.v("act"),
                                        e.call_m(e.call_m(e.v("ob"), "parts", e.tup()), "get", e.fld(e.v("mj"), "v")),
                                    ),
                                ),
                            ),
                        ),
                        e.seq(
                            e.push(e.v("act"), e.v("mp")),
                            e.foreach(
                                e.v("obs"),
                                "ob",
                                e.push(
                                    e.v("act"),
                                    e.call_m(e.call_m(e.v("ob"), "parts", e.tup()), "get", e.fld(e.v("mj"), "v")),
                                ),
                            ),
                        ),
                    ),
                    e.let("arest", e.list_new(bt)),
                    count_let(e, "ari"),
                    e.foreach(
                        e.v("act"),
                        "ab",
                        e.seq(
                            e.if_only(
                                e.not_(e.eq(e.fld(e.v("ari"), "v"), e.int_of(0))),
                                e.push(e.v("arest"), e.v("ab")),
                            ),
                            e.incr(e.fld(e.v("ari"), "v")),
                        ),
                    ),
                    e.push(
                        e.v("mparts"),
                        e.if_else(
                            e.eq(e.fld(e.v("ari"), "v"), e.int_of(0)),
                            e.v("mp"),
                            unwrap_m(
                                e,
                                bim(
                                    e,
                                    bt,
                                    "merge",
                                    e.call_m(e.v("act"), "get", e.int_of(0)),
                                    rec_xl(p("others", e.v("arest"))),
                                ),
                                bt,
                            ),
                        ),
                    ),
                    e.incr(e.fld(e.v("mj"), "v")),
                ),
            ),
        ]

    x.append(
        e.impl_interface(
            e.v("ubinding"),
            bt,
            p(
                "use",
                e.seq(
                    e.let("__ev", e.call_m(tr(e), "event", in_(e, "gen"))),
                    e.ret(
                        e.eresult_ok(
                            cve_t(e),
                            cv_of(
                                e,
                                a(e, "code"),
                                e.call(
                                    e.eval_builtin("value_empty"),
                                    e.mb.as_(
                                        mk(e, "uref", p("ut", in_(e, "ut")), p("setter", a(e, "setter"))),
                                        e.mb.eval_type(),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            # dropped: refused while borrowed; then the active variants' payloads, by the tag
            p(
                "drop",
                body(
                    e,
                    e.let("__rd", root_drop_m(e, in_(e, "gen"), in_(e, "id"), "dropped", code_t(e))),
                    *_ub_drop_parts(e, sh, lambda f: in_(e, f), code_t(e)),
                    e.ret(_ub_codes(e, e.v("dcodes"))),
                ),
            ),
            p(
                "fork",
                e.seq(
                    e.let("fparts", e.list_new(bt)),
                    e.foreach(in_(e, "parts"), "fp", e.push(e.v("fparts"), bim0(e, bt, "fork", e.v("fp")))),
                    e.ret(
                        _ub_new(
                            e,
                            in_(e, "ut"),
                            bim0(e, bt, "fork", in_(e, "tag")),
                            e.v("fparts"),
                            in_(e, "active"),
                            e.call_m(tr(e), "fork_gen", e.rec(p("src", in_(e, "gen")), p("id", in_(e, "id")))),
                            in_(e, "id"),
                        )
                    ),
                ),
            ),
            p(
                "merge",
                body(
                    e,
                    e.let("obs", e.list_new(tm.lt(e, "ubinding"))),
                    e.let("otags", e.list_new(bt)),
                    e.let("mact", e.list_new(int_t(e))),
                    e.foreach(in_(e, "active"), "sa", e.push(e.v("mact"), e.v("sa"))),
                    e.foreach(
                        a(e, "others"),
                        "o",
                        e.seq(
                            e.let("ob", reinterpret(e, e.v("o"), "ubinding")),
                            e.push(e.v("obs"), e.v("ob")),
                            e.push(e.v("otags"), e.call_m(e.v("ob"), "tag", e.tup())),
                            e.foreach(
                                e.call_m(e.v("ob"), "active", e.tup()),
                                "oa",
                                e.if_only(
                                    e.not_(tm.any_of(e, e.v("mact"), "cq", e.eq(e.v("cq"), e.v("oa")), "ct_merged")),
                                    e.push(e.v("mact"), e.v("oa")),
                                ),
                            ),
                        ),
                    ),
                    *merge_parts(),
                    e.let(
                        "mtag", unwrap_m(e, bim(e, bt, "merge", in_(e, "tag"), rec_xl(p("others", e.v("otags")))), bt)
                    ),
                    *merge_gen(e, tr(e), in_(e, "gen"), in_(e, "id"), a(e, "others"), "ubinding"),
                    e.ret(
                        e.eresult_ok(
                            bt,
                            _ub_new(
                                e, in_(e, "ut"), e.v("mtag"), e.v("mparts"), e.v("mact"), e.v("mgen"), in_(e, "id")
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    _bound_ref(e, sh, x)


def _ub_codes(e, codes):
    """The target's sequence of the code list `codes` (an eresult of a code)."""
    return bim(
        e,
        e.mb.eval_target(),
        "seq",
        e.fld(xx(e), "target"),
        e.rec(p("loc", loc(e)), p("entries", codes)),
    )


def _ub_drop_parts(e, sh, field, ret_t):
    """Statements binding `dcodes`, the drops of a union binding's active variants' payloads (`field(name)` reads the
    binding's fields), each under the test of the tag against its variant; errors leave as `ret_t`."""
    bt = _bt(e)
    return [
        e.let("dtag", _use(e, field("tag"), _consumed(e), ret_t)),
        e.let("dcodes", e.list_new(code_t(e))),
        e.foreach(
            field("active"),
            "aj",
            e.match_of(
                e.call_m(sh.f(e, field("ut"), "comps"), "get", e.v("aj")),
                "__dc",
                None,
                p("none", e.seq()),
                p(
                    "some",
                    e.if_only(
                        e.call_m(sh.f(e, field("ut"), "drops"), "get", e.v("aj")),
                        e.seq(
                            e.let(
                                "pdc",
                                unwrap_m(
                                    e,
                                    bim(
                                        e,
                                        bt,
                                        "drop",
                                        e.call_m(field("parts"), "get", e.v("__dc")),
                                        e.rec(p("xx", xx(e)), p("loc", loc(e))),
                                    ),
                                    ret_t,
                                ),
                            ),
                            e.let("pcond", sh.tag_test(e, e.v("dtag"), field("ut"), e.v("aj"), ret_t)),
                            e.let(
                                "pst",
                                unwrap_m(
                                    e,
                                    const_eval_in(
                                        e,
                                        xx(e),
                                        loc(e),
                                        e.stage(
                                            e.if_only(
                                                graft(e, e.v("pcond")),
                                                e.seq(graft(e, cv_no(e, e.v("pdc")))),
                                            )
                                        ),
                                    ),
                                    ret_t,
                                ),
                            ),
                            e.push(e.v("dcodes"), cve_code(e, e.v("pst"))),
                        ),
                    ),
                ),
            ),
        ),
    ]


def _uref_consume(e, sh, ret_t):
    """Inside a `uref` method: statements binding `ub` and `uv`, the union value the reference loads whole (a
    mutable use of the binding): every part's binding loaded (an owned payload moves out of it: the binding ends
    moved) and cast to its stored type."""
    return _uref_load(
        e,
        sh,
        ret_t,
        bk(e, True),
        lambda j, use: unwrap_m(
            e, cast_value(e, xx(e), loc(e), e.call_m(sh.f(e, in_(e, "ut"), "estores"), "get", j), use), ret_t
        ),
    )


def _uref_load(e, sh, ret_t, kind, part):
    """Inside a `uref` method: statements binding `ub` to the binding and `uv` to the union value read from it after
    a `kind` use of it: the tag's binding loaded first, then each part in order, a variant's own as `part(j, use)`
    gives it (`j` the variant index, `use` the part binding's use: a code value of the stored type), a shared slot as
    its use (a plain value), built into the union's tuple and viewed as the union."""
    ut = in_(e, "ut")
    ub = e.v("ub")

    return [
        *_ub_get(e, ret_t),
        _ub_use(e, ub, kind, ret_t),
        e.let("ccells", e.list_new(e.mb.types_expr())),
        e.let("ctag", _use(e, e.call_m(ub, "tag", e.tup()), _usetter(e, e.int_of(-1)), ret_t)),
        e.push(e.v("ccells"), e.stage(graft(e, e.v("ctag")))),
        *part_owners(e, sh, ut, e.call_m(ub, "parts", e.tup()), "lown"),
        count_let(e, "cj"),
        e.foreach(
            e.call_m(ub, "parts", e.tup()),
            "lp",
            e.seq(
                e.let("lvo", e.call_m(e.v("lown"), "get", e.fld(e.v("cj"), "v"))),
                e.let("cuse", _use(e, e.v("lp"), _usetter(e, e.fld(e.v("cj"), "v")), ret_t)),
                e.let(
                    "cpart",
                    e.if_else(
                        e.not_(e.eq(e.v("lvo"), e.int_of(-1))),
                        part(e.v("lvo"), e.v("cuse")),
                        e.v("cuse"),
                    ),
                ),
                e.push(e.v("ccells"), e.stage(graft(e, e.v("cpart")))),
                e.incr(e.fld(e.v("cj"), "v")),
            ),
        ),
        e.let(
            "ctup",
            unwrap_m(
                e,
                e.call(
                    e.eval_builtin("const_eval"),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p(
                            "staged",
                            e.call(e.eval_builtin("expr_tuple"), e.rec(p("loc", loc(e)), p("elements", e.v("ccells")))),
                        ),
                    ),
                ),
                ret_t,
            ),
        ),
        e.let("cpv", unwrap_m(e, cast_value(e, xx(e), loc(e), sh.f(e, ut, "pt"), e.v("ctup")), ret_t)),
        e.let("uv", retag_values(e, e.v("cpv"), ut)),
    ]


def bound_type(e, sh, x):
    """The union type's `bind`, `initial_bind` and drop when a payload drops (its dispatch routes them here only
    then): the tuple's binding, part by part (target_mb.composite_binding), taken over as the union binding; a
    dropped value is bound and its binding dropped."""
    br_t = e.mb.types_bind_result()

    def pair_bind(cv, ret_t):
        return unwrap_m(
            e,
            bim(
                e,
                e.mb.eval_aspect_bind(),
                "bind",
                e.fld(lookup(e, xx(e), sh.pair_in(e), e.mb.eval_aspect_bind()), "value"),
                e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", retag_values(e, cv, sh.pair_in(e)))),
            ),
            ret_t,
        )

    x.append(
        e.impl_interface(
            e.v(sh.obj),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                body(e, e.let("ubr", pair_bind(a(e, "cv"), br_t)), e.ret(_bound_of(e, sh, outer(e), e.v("ubr"), br_t))),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(sh.obj),
            e.mb.eval_aspect_initial_bind(),
            p(
                "initial_bind",
                body(
                    e,
                    e.let(
                        "uib",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_initial_bind(),
                                "initial_bind",
                                e.fld(lookup(e, xx(e), sh.pair_in(e), e.mb.eval_aspect_initial_bind()), "value"),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p(
                                        "slot",
                                        slot_retagged(e, sh.pair_in(e)),
                                    ),
                                ),
                            ),
                            _bt(e),
                        ),
                    ),
                    e.let("ibr", e.rec(p("code", code_none(e, loc(e))), p("binding", e.v("uib")))),
                    e.let(
                        "ibound",
                        unwrap_m(e, _bound_of(e, sh, outer(e), e.v("ibr"), br_t), _bt(e)),
                    ),
                    e.ret(e.eresult_ok(_bt(e), e.fld(e.v("ibound"), "binding"))),
                ),
            ),
        )
    )
    x.append(
        e.impl_interface(
            e.v(sh.obj),
            e.v("drop_i"),
            p(
                "drop",
                body(
                    e,
                    e.let("dbr", pair_bind(a(e, "cv"), code_t(e))),
                    e.let(
                        "dub",
                        unwrap_m(e, _bound_of(e, sh, outer(e), e.v("dbr"), br_t), code_t(e)),
                    ),
                    e.let(
                        "ddc",
                        unwrap_m(
                            e,
                            bim(
                                e, _bt(e), "drop", e.fld(e.v("dub"), "binding"), e.rec(p("xx", xx(e)), p("loc", loc(e)))
                            ),
                            code_t(e),
                        ),
                    ),
                    e.ret(code_seq(e, e.fld(e.v("dub"), "code"), e.v("ddc"))),
                ),
            ),
        )
    )


def elem_impl(e, sh, x):
    """values.atz's element aspect of the union type (its dispatch routes it here when a payload drops): used in
    its container's storage, the element is its view (elem-view.atz: `match` on it borrows the payload in place); put,
    the value (cast to the union: a binding's use moves) is put as its tuple, part by part; taken, the place is read
    as the union value."""
    x.append(
        e.impl_interface(
            e.v(sh.obj),
            e.v("elem_i"),
            p(
                "use",
                body(
                    e,
                    e.ret(
                        ok_cve(e, retag_values(e, a(e, "cv"), e.call(e.lower(e.fld(e.v("elem_view"), "of")), outer(e))))
                    ),
                ),
            ),
            p(
                "put",
                body(
                    e,
                    e.let("uv", unwrap_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "cv")), e.mb.types_cve())),
                    e.ret(
                        e.call(
                            e.lower(e.fld(e.v("values"), "elem_put_fn")),
                            e.rec(
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("place", retag_values(e, a(e, "place"), sh.pair_in(e))),
                                p("cv", retag_values(e, e.v("uv"), sh.pair_in(e))),
                            ),
                        )
                    ),
                ),
            ),
            p("take", body(e, e.ret(ok_cve(e, a(e, "cv"))))),
        )
    )


def _uref_borrow_part(e, sh, j, use):
    """Inside the `uref` borrow cast (`bk` the borrow's kind): the payload component of variant `j` borrowed in
    place from its binding's use `use`: a plain payload is read as it is; one that drops is cast to the borrow of
    its stored type at the kind (a borrow type itself: a reborrow; an owned type: the owned binding's borrow, checked
    against the part's own borrows; a union: this cast again), then viewed as the stored type for the tuple. A
    payload moved out of the binding (by a match) is refused."""
    ut = in_(e, "ut")
    return e.mb.labeled(
        "bp",
        e.seq(
            e.let("bes", e.call_m(sh.f(e, ut, "estores"), "get", j)),
            e.let("bpu", use),
            e.if_only(
                e.not_(e.call_m(sh.f(e, ut, "drops"), "get", j)),
                e.mb.return_to("bp", unwrap_m(e, cast_value(e, xx(e), loc(e), e.v("bes"), e.v("bpu")), cve_t(e))),
            ),
            e.let("brt", tm.cve_type(e, e.v("bpu"))),
            e.if_only(
                and_b(
                    e,
                    has(e, xx(e), e.v("brt"), "oref_m"),
                    acc(e, xx(e), e.v("brt"), "oref_m", "moved"),
                ),
                tm.ret_m(
                    e,
                    tm.err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s("borrow: the payload of "),
                            tm.key_str(e, e.call_m(sh.f(e, ut, "names"), "get", j)),
                            e.s(" was moved out of this "),
                            ty_desc(e, ut),
                            e.s(" (by a match): nothing to borrow"),
                        ),
                    ),
                ),
            ),
            e.let(
                "bpd",
                e.if_else(
                    is_lb(e, e.v("bes")),
                    e.v("bes"),
                    e.if_else(
                        is_mut(e, e.v("bk")),
                        tm.hf_rec(e, "c_mut", p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("bes"))),
                        tm.hf_rec(e, "c_ref", p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("bes"))),
                    ),
                ),
            ),
            e.let("bpc", unwrap_m(e, cast_value(e, xx(e), loc(e), e.v("bpd"), e.v("bpu")), cve_t(e))),
            e.mb.return_to("bp", retag_values(e, e.v("bpc"), e.v("bes"))),
        ),
    )


def _bound_ref(e, sh, x):
    """The `uref` type's aspects (see `_bound`)."""
    br_t = e.mb.types_bind_result()
    ut = in_(e, "ut")
    ub = e.v("ub")
    self_type(
        e,
        x,
        "uref",
        e.cat(e.s("reference to "), ty_desc(e, ut)),
        e.mb.if_of(
            [
                (e.eq(a(e, "key"), k), e.opt_some(e.mb.types_aspect(), outer(e)))
                for k in [
                    asp_id(e, "union"),
                    asp_id(e, "bind"),
                    asp_id(e, "set"),
                    drop_id(e),
                    lv(e, "uref_m_id"),
                ]
            ],
            e.opt_none(e.mb.types_aspect()),
        ),
        e.mb.as_(e.b(False), bool_t(e)),
        tm.cast_from_panic(e),
        # taken as the union itself (a parameter, a return, a store): loaded whole; as a borrow type over what the
        # union reads as (its tuple: lifetimes' `owner_m`): borrowed in place, part by part
        or_b(e, is_equal(e, xx(e), ut, a(e, "dest_type")), is_lb_over(e, ut, a(e, "dest_type"))),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), ut, a(e, "dest_type")),
                e.seq(*_uref_consume(e, sh, cve_t(e)), tm.ret_m(e, ok_cve(e, e.v("uv")))),
            ),
            e.let("bk", lb_acc(e, a(e, "dest_type"), "kind")),
            *_uref_load(e, sh, cve_t(e), e.v("bk"), lambda j, use: _uref_borrow_part(e, sh, j, use)),
            e.let("du", lb_acc(e, a(e, "dest_type"), "under")),
            e.let(
                "uc",
                e.if_else(
                    or_b(e, is_equal(e, xx(e), ut, e.v("du")), is_owner_over(e, ut, e.v("du"))),
                    retag_values(e, e.v("uv"), e.v("du")),
                    unwrap_m(e, cast_value(e, xx(e), loc(e), e.v("du"), e.v("uv")), cve_t(e)),
                ),
            ),
            e.let(
                "blt",
                lb(
                    e,
                    e.v("bk"),
                    e.v("du"),
                    lb_acc(e, a(e, "dest_type"), "owned"),
                    e.b(True),
                    _ub_origin(e, ub),
                    empty_path(e),
                    e.opt_none(int_t(e)),
                ),
            ),
            e.ret(ok_cve(e, retag_values(e, e.v("uc"), e.v("blt")))),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "uref_m"),
                    is_equal(e, xx(e), ut, acc(e, xx(e), a(e, "other"), "uref_m", "ut")),
                )
            ),
        ),
    )
    # bound: loaded whole into the new binding
    x.append(
        e.impl_interface(
            e.v("uref"),
            e.mb.eval_aspect_bind(),
            p(
                "bind",
                body(
                    e,
                    *_uref_consume(e, sh, br_t),
                    e.ret(
                        bim(
                            e,
                            e.mb.eval_aspect_bind(),
                            "bind",
                            e.fld(lookup(e, xx(e), ut, e.mb.eval_aspect_bind()), "value"),
                            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("uv"))),
                        )
                    ),
                ),
            ),
        )
    )
    # an unused reference drops nothing
    x.append(
        e.impl_interface(
            e.v("uref"),
            e.v("drop_i"),
            p("drop", e.eresult_ok(code_t(e), code_none(e, loc(e)))),
        )
    )
    # assigned: the new value binds, then the old one's live payload drops (refused while borrowed), and the
    # binding is the new one, the same root
    x.append(
        e.impl_interface(
            e.v("uref"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    e.let(
                        "nbr",
                        unwrap_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_aspect_bind(),
                                "bind",
                                e.fld(lookup(e, xx(e), ut, e.mb.eval_aspect_bind()), "value"),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("cv", unwrap_m(e, cast_value(e, xx(e), loc(e), ut, a(e, "value")), cve_t(e))),
                                ),
                            ),
                            cve_t(e),
                        ),
                    ),
                    *_ub_get(e, cve_t(e)),
                    e.let(
                        "__rd",
                        root_drop_m(
                            e, e.call_m(ub, "gen", e.tup()), e.call_m(ub, "id", e.tup()), "reassigned", cve_t(e)
                        ),
                    ),
                    *_ub_drop_parts(e, sh, lambda f: e.call_m(ub, f, e.tup()), cve_t(e)),
                    e.let("odc", unwrap_m(e, _ub_codes(e, e.v("dcodes")), cve_t(e))),
                    e.let("nb", reinterpret(e, e.fld(e.v("nbr"), "binding"), "ubinding")),
                    e.let(
                        "__set",
                        _set_through(
                            e,
                            in_(e, "setter"),
                            _ub_with(
                                e,
                                ub,
                                e.call_m(e.v("nb"), "tag", e.tup()),
                                e.call_m(e.v("nb"), "parts", e.tup()),
                                e.call_m(e.v("nb"), "active", e.tup()),
                            ),
                            e.mb.as_(e.b(True), bool_t(e)),
                        ),
                    ),
                    e.ret(ok_cve(e, cv_no(e, _codes(e, e.fld(e.v("nbr"), "code"), e.v("odc"))))),
                ),
            ),
        )
    )
    # matched: the tag is the binding's (a shared use); a case's extraction narrows the binding to its variant and
    # loads the payload's binding (a mutable use when the payload drops: it may move out)
    x.append(
        e.impl_interface(
            e.v("uref"),
            e.eval_builtin("aspect_union"),
            p(
                "variants",
                variants(
                    e,
                    sh.f_bare(e, ut, "names"),
                    sh.f_bare(e, ut, "elems"),
                ),
            ),
            p(
                "test",
                body(
                    e,
                    *_ub_get(e, cve_t(e)),
                    _ub_use(e, ub, bk(e, False), cve_t(e)),
                    e.let("ttag", _use(e, e.call_m(ub, "tag", e.tup()), _consumed(e), cve_t(e))),
                    e.ret(e.eresult_ok(cve_t(e), sh.tag_test(e, e.v("ttag"), ut, a(e, "variant_index"), cve_t(e)))),
                ),
            ),
            p(
                "extract",
                body(
                    e,
                    *_ub_get(e, cve_t(e)),
                    e.let("xv", a(e, "variant_index")),
                    _ub_use(
                        e,
                        ub,
                        e.if_else(e.call_m(sh.f(e, ut, "drops"), "get", e.v("xv")), bk(e, True), bk(e, False)),
                        cve_t(e),
                    ),
                    e.let(
                        "__nar",
                        _set_through(
                            e,
                            in_(e, "setter"),
                            _ub_with(
                                e,
                                ub,
                                e.call_m(ub, "tag", e.tup()),
                                e.call_m(ub, "parts", e.tup()),
                                e.list_new(int_t(e), e.v("xv")),
                            ),
                            e.mb.as_(e.b(False), bool_t(e)),
                        ),
                    ),
                    e.ret(
                        e.match_of(
                            e.call_m(sh.f(e, ut, "comps"), "get", e.v("xv")),
                            "__xc",
                            None,
                            p(
                                "none",
                                e.match_of(
                                    e.call_m(sh.f(e, ut, "pooled"), "get", e.v("xv")),
                                    "__xl",
                                    None,
                                    p(
                                        "none",
                                        e.eresult_ok(
                                            cve_t(e),
                                            cv_of(
                                                e,
                                                code_none(e, loc(e)),
                                                e.call(e.eval_builtin("value_empty"), sh.f(e, ut, "unit")),
                                            ),
                                        ),
                                    ),
                                    # a payload in the shared slots: rebuilt from the slots' uses
                                    p(
                                        "some",
                                        e.seq(
                                            e.let("xls", e.list_new(cve_t(e))),
                                            e.foreach(
                                                e.v("__xl"),
                                                "xj",
                                                e.push(
                                                    e.v("xls"),
                                                    _use(
                                                        e,
                                                        e.call_m(e.call_m(ub, "parts", e.tup()), "get", e.v("xj")),
                                                        _usetter(e, e.v("xj")),
                                                        cve_t(e),
                                                    ),
                                                ),
                                            ),
                                            e.ret(
                                                e.eresult_ok(
                                                    cve_t(e),
                                                    flat_join(
                                                        e,
                                                        e.call_m(sh.f(e, ut, "estores"), "get", e.v("xv")),
                                                        e.v("xls"),
                                                    ),
                                                )
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            p(
                                "some",
                                e.eresult_ok(
                                    cve_t(e),
                                    _use(
                                        e,
                                        e.call_m(e.call_m(ub, "parts", e.tup()), "get", e.v("__xc")),
                                        _usetter(e, e.v("__xc")),
                                        cve_t(e),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def variants(e, names, elems):
    """The `aspect_union` variants of a union type (its `names` and payload `elems`): one per name with its
    payload type."""
    return e.seq(
        e.let("vs", e.list_new(e.mb.builtin("types", "aspect_union_variant"))),
        e.let("vi", e.rec(p("v", e.int_of(0)))),
        e.foreach(
            names,
            "n",
            e.seq(
                e.push(
                    e.v("vs"),
                    e.call(
                        e.eval_builtin("aspect_union_variant"),
                        e.rec(
                            p("key", e.v("n")),
                            p("type", e.call_m(elems, "get", e.fld(e.v("vi"), "v"))),
                        ),
                    ),
                ),
                e.incr(e.fld(e.v("vi"), "v")),
            ),
        ),
        e.ret(e.v("vs")),
    )
