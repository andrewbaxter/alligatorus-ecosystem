"""union-wasm.atz / union-llvm.atz: a tagged union, a value that is one of a fixed set of named variants each with a
payload, one module per target from this builder.

`union.declare(("idle", "painting", ...))` yields `{raw}`, the union's view type over variant keys (a tuple of constant
keys: strings, integers, booleans, uniques, or records of those), usable at once as a field or payload type behind a
pointer or an owned handle; `union.impl({union: raw, payloads: {idle: unit, painting: paint_t, ...}})` gives it its
payloads (a map from each name to its type; the target's unit for a variant without one) and yields `{type, own, ref,
mut, raw, make}`: the types and `make`, a map from each name to its constructor, `make.get("painting")(v)` the value of
that variant over `v` (a function value, as option.atz's `some`). Both take the function at the caller's compile time
for constant arguments and its host-runtime twin for types made at runtime, as every library factory.

A union is laid out as a C union over the target's scalar values: the target's tuple `(i32, s1, ..., sn)` viewed as
its own type (`raw`). The first component is the tag (the variant's index in the declared order); the rest are the
union's parts. A payload without a destructor is flattened to its leaves (the target's `flat_slots`: the components
of records and tuples, nested unions and options, recursively, in order) and each leaf travels as its slot type: the
target's scalar of the leaf's representation (wasm: i32, i64, f32 or f64; a pointer or a narrower integer is an i32;
llvm: one integer type per width, float, double, x86_fp80, and the opaque pointer); a leaf that is no scalar (an
llvm array, a value type of its own) is its own slot type. The parts begin with one pool per slot type, in the order
the variants (in declared order, leaves in order) first use them; a pool has as many slots as the variant with the
most leaves of its type, and a variant's leaves take the first slots of their pools in leaf order. A payload with a
destructor is not flattened: it is one part of its own (its stored type, the payload itself), after the pools, in
variant order, because its binding keeps per-variant state (its moves and borrows, tracked by the payload type's own
binding, `tagged.py`) that a slot shared with other variants cannot hold. A unit payload has no storage. The parts of
inactive variants hold their type's zero (values.atz's `zero_i`, required of every pool type and of every payload with
a destructor). A constructor writes the active variant's leaves into its slots (or its payload into its own part) and
zeros elsewhere; the value binds, is assigned, passed and returned exactly like that tuple, but exposes no
components. It is read with `match`: the type implements `eval.aspect_union` (one variant per name with its payload,
the unit for a variant without one), whose `test` compares the tag and whose `extract` rebuilds the payload from its
slots (the target's `flat_join`) or takes its own part. The type's values.atz aspects (size, zero, ...) are the
tuple's. A payload that reaches a union still being implemented (itself, or another declared one, through records and
tuples) would make it infinite: `impl` refuses it; such a payload sits behind a pointer or an owned handle.

A payload type with a destructor (destructor.atz) is stored as itself, in its own part, and `type` is then an owned type
over the view (`own` its adopting type; with no owned payload `type` and `own` are the view itself): the constructors
take ownership of the payload (`make.get("painting")(v.move())`), dropping an unmatched union destroys the active
payload when it has a destructor, and `match` moves the payload out of a union it consumes (a temporary, or a binding's
`.move()`); matched in place (a bound owned union, or one held in a record), it hands the payload out as its under value
(the raw form an owned type's borrow converts to), leaving the union as it is.
"""

from .. import target_mb as tm
from ..core import elem_view, values
from ..eco_mb import p
from ..memory import destructor, lifetimes
from ..memory.borrows import bind_exports
from ..memory.destructor import floor_none, levels_impl, refuse_borrow_part
from ..target_mb import (
    bind_value_aspects,
    drop_i,
    drop_id,
    elem_id,
    TargetKind,
    a,
    acc,
    and_b,
    asp_id,
    asp_iface,
    bim,
    bim0,
    body,
    bool_t,
    callable_type,
    cast_value,
    code_none,
    code_seq,
    const_arg,
    const_eval_in,
    const_fn,
    const_result,
    count_let,
    count_loop,
    cv_of,
    cve_code,
    cve_t,
    cve_type,
    cve_value,
    def_empty_binding,
    def_iface,
    def_obj,
    err_cve,
    fail_ret,
    fn_def,
    fn_impl,
    fresh_unique,
    graft,
    has,
    has_b,
    hf_rec,
    in_,
    int_t,
    is_equal,
    loc,
    lookup,
    lower_wrap,
    lv,
    mk,
    no_cast_to,
    ok_cve,
    or_b,
    outer,
    owned_result,
    ret_m,
    retag_values,
    self_type,
    t,
    ty,
    ty_desc,
    type_aspect,
    unique_t,
    unwrap_cve_m,
    unwrap_m,
    view_result,
    wrapper_data,
    xx,
    xx_t,
)
from . import tagged

WASM = "wasm"
LLVM = "llvm"

FILES = {WASM: "union-wasm.atz", LLVM: "union-llvm.atz"}

TARGET = "union"

# What a union type carries: its identity, the variant names, their payload types, the types the payloads are
# stored as (each payload itself), each variant's own part (`comps`: the part index of a payload that drops; none
# otherwise), each variant's slots (`pooled`: the part index of each leaf of a payload that does not drop; none for a
# unit payload and one that drops), the type of every part (the tuple's components after the tag), whether each
# payload has a destructor, i32 (the tag), the target's unit, the tuple type the union is a view of, the level floor
# of the payloads, and whether the payloads are given (`impl`).
BASE_TYPES = [
    ("id", unique_t),
    ("names", lambda e: e.list_type(e.mb.types_constkey())),
    ("elems", lambda e: e.list_type(ty(e))),
    ("estores", lambda e: e.list_type(ty(e))),
    ("comps", lambda e: e.list_type(e.call(e.mb.types_option(), int_t(e)))),
    ("pooled", lambda e: e.list_type(e.call(e.mb.types_option(), e.list_type(int_t(e))))),
    ("parts", lambda e: e.list_type(ty(e))),
    ("drops", lambda e: e.list_type(bool_t(e))),
    ("i32", ty),
    ("unit", ty),
    ("pt", ty),
    ("impl", bool_t),
]
BASE = [n for n, _ in BASE_TYPES] + ["floor"]
# What `impl` sets.
PAYLOAD_FIELDS = ["elems", "estores", "comps", "pooled", "parts", "drops", "pt", "floor"]


def _valued(e, label, *stmts):
    """A valued block `label` over `stmts`, which leave it with `_leave`."""
    return e.mb.labeled(label, e.seq(*stmts))


def _leave(e, label, value):
    return e.mb.return_to(label, value)


def _staged(e, expr, fail):
    """The code value of `expr` staged in, its errors leaving by `fail` (a `Fail`)."""
    return tm.unwrap_or(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)), fail)


def _codes(e, *codes):
    """The target's sequence of the host code values `codes`; errors return an eresult(cve)."""
    return unwrap_m(e, code_seq(e, *codes), e.mb.types_cve())


def _split_t(e):
    """What the target's `flat_split` yields: the code read, and the leaves."""
    return e.rec(p("code", tm.code_t(e)), p("leaves", e.list_type(cve_t(e))))


def _flat_split(e, cv):
    """The leaves of the code value `cv` and the code reading them (the target's `flat_split`)."""
    return e.call(e.lower(e.fld(e.v("lib"), "flat_split")), e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", cv)))


def _flat_slots(e, ty_):
    """The slot type of each leaf of `ty_` (the target's `flat_slots`)."""
    return e.call(e.lower(e.fld(e.v("lib"), "flat_slots")), e.rec(p("xx", xx(e)), p("ty", ty_)))


def _u(e, field):
    """Inside a constructor method: the union type's field `field` (through its interface)."""
    return acc(e, xx(e), in_(e, "ut"), "ut_m", field)


def _pair_of(e):
    """Inside a union type method: the tuple the union is a view of; a union without its payloads yet has none."""
    return _valued(
        e,
        "__pt",
        e.if_only(
            e.not_(in_(e, "impl")),
            e.mb.panic(
                e.cat(
                    e.s("union: "),
                    tm.keys_joined(e, in_(e, "names"), "|"),
                    e.s(" is declared but its payloads are not given"),
                )
            ),
        ),
        _leave(e, "__pt", in_(e, "pt")),
    )


def _as_pair(e, cv):
    """The union value `cv` viewed as its tuple."""
    return retag_values(e, cv, _pair_of(e))


def _objs(e, x):
    base_fields = [p(f, ft(e)) for f, ft in BASE_TYPES] + [p("floor", e.fld(e.v("destructor"), "floor_t"))]
    def_iface(e, x, "ut_m", *base_fields)
    def_obj(e, x, "ut", "union type", e.rec(*base_fields))
    def_empty_binding(e, x, "uebinding", "union constructor binding")
    tagged.bound(e, _SHAPE, x)

    # ---- the constructors, one callable object type `uc` (the union type, the variant's index, the result type):
    # `make.get("painting")(v)` is the tuple with the tag and `v` in its component, zeros elsewhere, viewed as the
    # union ----
    def cell(expr):
        return e.stage(expr)

    zero_i = e.lower(e.fld(e.v("values"), "zero_i"))

    callable_type(
        e,
        x,
        "uc",
        e.cat(e.s("union constructor "), ty_desc(e, in_(e, "ut"))),
        [p("ut", ty(e)), p("index", int_t(e)), p("rt", ty(e))],
        lambda other: and_b(
            e,
            e.eq(in_(e, "index"), acc(e, xx(e), other, "uc_m", "index")),
            is_equal(e, xx(e), in_(e, "ut"), acc(e, xx(e), other, "uc_m", "ut")),
        ),
        "uebinding",
        [
            e.let("cells", e.list_new(e.mb.types_expr())),
            e.push(
                e.v("cells"),
                cell(e.mb.as_(e.lower(in_(e, "index")), e.lower(_u(e, "i32")))),
            ),
            # the payload, converted and (owned) stored as its under value; a unit variant takes `()`
            e.let(
                "pay",
                e.match_of(
                    e.if_else(
                        e.fld(e.call_m(_u(e, "pooled"), "get", in_(e, "index")), "is_some"),
                        e.opt_some(int_t(e), e.int_of(0)),
                        e.call_m(_u(e, "comps"), "get", in_(e, "index")),
                    ),
                    "__c",
                    None,
                    p("none", e.opt_none(cve_t(e))),
                    p(
                        "some",
                        _valued(
                            e,
                            "__pay",
                            e.let(
                                "c",
                                unwrap_cve_m(
                                    e,
                                    cast_value(
                                        e,
                                        xx(e),
                                        loc(e),
                                        e.call_m(_u(e, "elems"), "get", in_(e, "index")),
                                        a(e, "argument"),
                                    ),
                                ),
                            ),
                            _leave(
                                e,
                                "__pay",
                                e.opt_some(cve_t(e), e.v("c")),
                            ),
                        ),
                    ),
                ),
            ),
            # a payload in the shared slots, split into its leaves (their code, and the payload's, before the tuple's)
            e.let(
                "spl",
                e.match_of(
                    e.call_m(_u(e, "pooled"), "get", in_(e, "index")),
                    "__l",
                    None,
                    p("none", e.opt_none(_split_t(e))),
                    p(
                        "some",
                        e.opt_some(
                            _split_t(e),
                            _flat_split(
                                e,
                                e.match_of(
                                    e.v("pay"),
                                    "__p",
                                    None,
                                    p("some", e.v("__p")),
                                    p("none", e.mb.panic(e.s("union: slots without a payload"))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            # each part's leaf of the variant (its position among the leaves), or -1
            e.let("lslot", e.list_new(int_t(e))),
            e.let(
                "lvl",
                e.match_of(
                    e.call_m(_u(e, "pooled"), "get", in_(e, "index")),
                    "__l",
                    None,
                    p("none", e.list_new(int_t(e))),
                    p("some", e.v("__l")),
                ),
            ),
            count_let(e, "lj"),
            e.foreach(
                _u(e, "parts"),
                "_",
                e.seq(
                    e.let("lf", e.rec(p("v", e.int_of(-1)))),
                    count_let(e, "lk"),
                    e.foreach(
                        e.v("lvl"),
                        "lq",
                        e.seq(
                            e.if_only(
                                e.eq(e.v("lq"), e.fld(e.v("lj"), "v")),
                                e.mb.set(e.fld(e.v("lf"), "v"), e.fld(e.v("lk"), "v")),
                            ),
                            e.incr(e.fld(e.v("lk"), "v")),
                        ),
                    ),
                    e.push(e.v("lslot"), e.fld(e.v("lf"), "v")),
                    e.incr(e.fld(e.v("lj"), "v")),
                ),
            ),
            # every part in order: the variant's leaf in its slot, its payload in its own part, the zero elsewhere;
            # every zero is made before any failure leaves (the errors of all of them are the call's)
            e.let("j", e.rec(p("v", e.int_of(0)))),
            *tm.parts_each(
                e,
                fail_ret(e),
                "uz",
                lambda part: e.foreach(
                    _u(e, "parts"),
                    "zst",
                    e.seq(
                        part.block(
                            e.let("jl", e.call_m(e.v("lslot"), "get", e.fld(e.v("j"), "v"))),
                            e.let(
                                "part",
                                e.mb.if_of(
                                    [
                                        (
                                            e.not_(e.eq(e.v("jl"), e.int_of(-1))),
                                            e.call_m(e.fld(e.fld(e.v("spl"), "value"), "leaves"), "get", e.v("jl")),
                                        ),
                                        (
                                            e.match_of(
                                                e.call_m(_u(e, "comps"), "get", in_(e, "index")),
                                                "__c",
                                                None,
                                                p("none", e.mb.as_(e.b(False), bool_t(e))),
                                                p("some", e.eq(e.v("__c"), e.fld(e.v("j"), "v"))),
                                            ),
                                            e.match_of(
                                                e.v("pay"),
                                                "__p",
                                                None,
                                                p("some", e.v("__p")),
                                                p("none", e.mb.panic(e.s("union: a part without a payload"))),
                                            ),
                                        ),
                                    ],
                                    # an inactive part: its type's zero (a dropping payload's zero is never
                                    # destroyed, as the tag never selects it)
                                    retag_values(
                                        e,
                                        tm.unwrap_or(
                                            e,
                                            bim(
                                                e,
                                                zero_i,
                                                "zero",
                                                e.fld(lookup(e, xx(e), e.v("zst"), zero_i), "value"),
                                                e.rec(p("xx", xx(e)), p("loc", loc(e))),
                                            ),
                                            part.fail,
                                        ),
                                        e.v("zst"),
                                    ),
                                ),
                            ),
                            e.push(e.v("cells"), cell(graft(e, e.v("part")))),
                        ),
                        e.incr(e.fld(e.v("j"), "v")),
                    ),
                ),
            ),
            e.let(
                "tup",
                unwrap_cve_m(
                    e,
                    e.call(
                        e.eval_builtin("const_eval"),
                        e.rec(
                            p("xx", xx(e)),
                            p("loc", loc(e)),
                            p(
                                "staged",
                                e.call(
                                    e.eval_builtin("expr_tuple"),
                                    e.rec(p("loc", loc(e)), p("elements", e.v("cells"))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.let(
                "pv",
                unwrap_cve_m(e, cast_value(e, xx(e), loc(e), _u(e, "pt"), e.v("tup"))),
            ),
            # a unit variant's call keeps its argument's code (`()` has none; a sequence of statements would)
            view_result(
                e,
                e.match_of(
                    e.v("pay"),
                    "__q",
                    None,
                    p(
                        "some",
                        e.if_else(
                            e.fld(e.v("spl"), "is_some"),
                            cv_of(
                                e,
                                _codes(e, e.fld(e.fld(e.v("spl"), "value"), "code"), cve_code(e, e.v("pv"))),
                                cve_value(e, e.v("pv")),
                            ),
                            e.v("pv"),
                        ),
                    ),
                    p(
                        "none",
                        cv_of(
                            e,
                            _codes(e, cve_code(e, a(e, "argument")), cve_code(e, e.v("pv"))),
                            cve_value(e, e.v("pv")),
                        ),
                    ),
                ),
                in_(e, "rt"),
            ),
        ],
    )

    # ---- the union type: the tuple's aspects, except that it has no components and matches as a union ----
    x.append(e.impl_interface(e.v("ut"), t(e, "ut_m"), *[p(f, in_(e, f)) for f in BASE]))
    levels_impl(e, x, "ut")
    x.append(e.impl_interface(e.v("ut"), e.fld(e.v("destructor"), "owner_m"), p("under", _pair_of(e))))
    tagged.bound_type(e, _SHAPE, x)
    tagged.elem_impl(e, _SHAPE, x)
    # `impl` gives a declared union its payloads, once.
    x.append(
        e.method_impl(
            e.v("ut"),
            "set_payloads",
            e.rec(
                *[p(f, ft(e)) for f, ft in BASE_TYPES if f in PAYLOAD_FIELDS],
                p("floor", e.fld(e.v("destructor"), "floor_t")),
            ),
            e.option_type_none(),
            e.stage(
                e.seq(
                    e.if_only(
                        in_(e, "impl"),
                        e.mb.panic(
                            e.cat(
                                e.s("union: "),
                                tm.keys_joined(e, in_(e, "names"), "|"),
                                e.s(" is implemented twice"),
                            )
                        ),
                    ),
                    *[e.mb.set(in_(e, f), a(e, f)) for f in PAYLOAD_FIELDS],
                    e.mb.set(in_(e, "impl"), e.mb.as_(e.b(True), bool_t(e))),
                )
            ),
        )
    )
    self_type(
        e,
        x,
        "ut",
        e.cat(e.s("union("), tm.keys_joined(e, in_(e, "names"), "|"), e.s(")")),
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), asp_id(e, "union")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), lv(e, "ut_m_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), e.lower(e.fld(e.v("destructor"), "levels_m_id"))),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                # a union whose payloads drop is an owner over its tuple (lifetimes' `owner_m`): a borrow of it
                # reads as the tuple, matched through this type's union aspect
                (
                    e.eq(a(e, "key"), e.lower(e.fld(e.v("destructor"), "owner_m_id"))),
                    e.if_else(
                        _any_drops(e), e.opt_some(e.mb.types_aspect(), outer(e)), e.opt_none(e.mb.types_aspect())
                    ),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "field")),
                    e.opt_none(e.mb.types_aspect()),
                ),
                # a union whose payloads drop drops, binds and takes parameters per variant (`_bound`)
                (
                    e.eq(a(e, "key"), drop_id(e)),
                    e.if_else(
                        _any_drops(e), e.opt_some(e.mb.types_aspect(), outer(e)), e.opt_none(e.mb.types_aspect())
                    ),
                ),
                (
                    e.eq(a(e, "key"), elem_id(e)),
                    e.if_else(
                        _any_drops(e), e.opt_some(e.mb.types_aspect(), outer(e)), e.opt_none(e.mb.types_aspect())
                    ),
                ),
                *[
                    (
                        e.eq(a(e, "key"), asp_id(e, k)),
                        e.if_else(
                            _any_drops(e),
                            e.opt_some(e.mb.types_aspect(), outer(e)),
                            type_aspect(e, xx(e), _pair_of(e), a(e, "key")),
                        ),
                    )
                    for k in ["bind", "initial_bind"]
                ],
            ],
            type_aspect(e, xx(e), _pair_of(e), a(e, "key")),
        ),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "source_type")),
                    is_equal(e, xx(e), _pair_of(e), a(e, "source_type")),
                )
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.if_only(
                e.not_(is_equal(e, xx(e), _pair_of(e), cve_type(e, a(e, "cv")))),
                ret_m(
                    e,
                    err_cve(e, loc(e), "union: only the union's tuple can become a union"),
                ),
            ),
            e.ret(ok_cve(e, retag_values(e, a(e, "cv"), outer(e)))),
        ),
        no_cast_to(e),
        body(e, e.ret(err_cve(e, loc(e), "union: a union converts to nothing"))),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "ut_m"),
                    e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "ut_m", "id")),
                )
            ),
        ),
    )
    # `match`: variant `i` holds when the tag is `i`; its payload is the variant's own part, or rebuilt from its leaves'
    # slots (the unit for a variant without a payload).
    x.append(
        e.impl_interface(
            e.v("ut"),
            e.eval_builtin("aspect_union"),
            p("variants", tagged.variants(e, in_(e, "names"), in_(e, "elems"))),
            p(
                "test",
                body(
                    e,
                    e.let("pair", _as_pair(e, a(e, "base"))),
                    e.let("ptag", tagged.component(e, e.v("pair"), e.int_of(0))),
                    e.ret(
                        e.eresult_ok(
                            cve_t(e), _SHAPE.tag_test(e, e.v("ptag"), outer(e), a(e, "variant_index"), cve_t(e))
                        )
                    ),
                ),
            ),
            p(
                "extract",
                body(
                    e,
                    e.let("pair", _as_pair(e, a(e, "base"))),
                    e.let("vix", a(e, "variant_index")),
                    e.ret(
                        e.match_of(
                            e.call_m(in_(e, "comps"), "get", e.v("vix")),
                            "__c",
                            None,
                            p(
                                "none",
                                e.match_of(
                                    e.call_m(in_(e, "pooled"), "get", e.v("vix")),
                                    "__l",
                                    None,
                                    p(
                                        "none",
                                        e.eresult_ok(
                                            cve_t(e),
                                            cv_of(
                                                e,
                                                code_none(e, loc(e)),
                                                e.call(
                                                    e.eval_builtin("value_empty"),
                                                    in_(e, "unit"),
                                                ),
                                            ),
                                        ),
                                    ),
                                    # a payload in the shared slots: rebuilt from its leaves' slots
                                    p(
                                        "some",
                                        e.seq(
                                            e.let("xparts", tm.composite_parts(e, e.v("pair"), "record")),
                                            e.let("xls", e.list_new(cve_t(e))),
                                            e.foreach(
                                                e.v("__l"),
                                                "xj",
                                                e.push(
                                                    e.v("xls"),
                                                    unwrap_m(
                                                        e,
                                                        e.call_m(
                                                            e.v("xparts"),
                                                            "get",
                                                            tm.index_key(e, e.mb.operator_add(e.v("xj"), e.int_of(1))),
                                                        ),
                                                        cve_t(e),
                                                    ),
                                                ),
                                            ),
                                            e.ret(
                                                e.eresult_ok(
                                                    cve_t(e),
                                                    tagged.flat_join(
                                                        e, e.call_m(in_(e, "elems"), "get", e.v("vix")), e.v("xls")
                                                    ),
                                                )
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            p(
                                "some",
                                _valued(
                                    e,
                                    "__ex",
                                    e.let(
                                        "payload",
                                        tagged.component(
                                            e,
                                            e.v("pair"),
                                            e.mb.operator_add(e.v("__c"), e.int_of(1)),
                                            fail_ret(e),
                                        ),
                                    ),
                                    e.let(
                                        "elem",
                                        e.call_m(in_(e, "elems"), "get", e.v("vix")),
                                    ),
                                    # A union value (a temporary: a bound one whose payloads drop is matched
                                    # through its binding's reference) gives its payload up: the case takes it.
                                    _leave(
                                        e,
                                        "__ex",
                                        e.eresult_ok(
                                            cve_t(e),
                                            retag_values(e, e.v("payload"), e.v("elem")),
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


def _reaches_unimplemented(e, x):
    """`h_reaches_unimplemented{xx, ty}`: whether `ty` is, or holds as a record field or tuple element, a union
    without its payloads yet (one being implemented: a payload of it would make the union infinite).
    """
    fn_def(
        e,
        x,
        TARGET,
        "h_reaches_unimplemented",
        e.rec(p("xx", xx_t(e)), p("ty", ty(e))),
        bool_t(e),
    )
    rk = asp_iface(e, "record")

    def part_reaches(types_expr):
        return e.foreach(
            types_expr,
            "__pt",
            e.if_only(
                hf_rec(
                    e,
                    "h_reaches_unimplemented",
                    p("xx", a(e, "xx")),
                    p("ty", e.v("__pt")),
                ),
                ret_m(e, e.mb.as_(e.b(True), bool_t(e))),
            ),
        )

    fn_impl(
        e,
        x,
        "h_reaches_unimplemented",
        body(
            e,
            e.if_only(
                has(e, a(e, "xx"), a(e, "ty"), "ut_m"),
                ret_m(e, e.not_(acc(e, a(e, "xx"), a(e, "ty"), "ut_m", "impl"))),
            ),
            e.let("rk", lookup(e, a(e, "xx"), a(e, "ty"), rk)),
            e.if_only(
                e.fld(e.v("rk"), "is_some"),
                e.seq(
                    e.let("fts", e.list_new(ty(e))),
                    e.foreach(
                        bim0(e, rk, "field_types", e.fld(e.v("rk"), "value")),
                        "__fe",
                        e.push(e.v("fts"), e.fld(e.v("__fe"), "value")),
                    ),
                    part_reaches(e.v("fts")),
                ),
            ),
            e.ret(e.mb.as_(e.b(False), bool_t(e))),
        ),
    )


def _impl_parts(e, fail):
    """Host statements of `union.impl` over `__a` (`{union, payloads}`): the payloads in the declared order, the
    tuple type, the destroy dependency, the owned type and the constructors; binds `rt`, `uown`, `uref`, `umut`,
    `view_t` and `make`. Past the union's own check, every error (implemented twice, the payload count, each
    variant's payload) is gathered in `ui_ec` and they leave by `fail` together."""
    zero_i = e.lower(e.fld(e.v("values"), "zero_i"))
    # an independent check: its error is gathered and the checks go on
    check_fail = tm.fail_collect(e, "ui_ec", e.seq())
    # a variant's checks: its first error is gathered and the variant left
    variant_fail = tm.fail_collect(e, "ui_ec", e.mb.return_label("ui_pl"))
    return [
        e.let("view_t", e.fld(e.v("__a"), "union")),
        e.let("pays", e.fld(e.v("__a"), "payloads")),
        e.if_only(
            e.not_(has(e, xx(e), e.v("view_t"), "ut_m")),
            fail(
                e.cat(
                    e.s("union.impl: union must be a declared union, not "),
                    ty_desc(e, e.v("view_t")),
                )
            ),
        ),
        e.let("names", acc(e, xx(e), e.v("view_t"), "ut_m", "names")),
        tm.gather_let(e, "ui_ec"),
        e.if_only(
            acc(e, xx(e), e.v("view_t"), "ut_m", "impl"),
            check_fail(
                e.cat(
                    e.s("union.impl: "),
                    ty_desc(e, e.v("view_t")),
                    e.s(" is implemented twice"),
                )
            ),
        ),
        count_let(e, "nn"),
        count_loop(e, "nn", e.v("names")),
        count_let(e, "np"),
        count_loop(e, "np", e.v("pays")),
        e.if_only(
            e.not_(e.eq(e.fld(e.v("nn"), "v"), e.fld(e.v("np"), "v"))),
            check_fail(
                e.cat(
                    e.s("union.impl: the payloads must name exactly the variants of "),
                    ty_desc(e, e.v("view_t")),
                )
            ),
        ),
        e.let("i32", e.lower(e.v("i32"))),
        e.let("unit", e.lower(e.v("unit"))),
        e.let("elems", e.list_new(ty(e))),
        e.let("estores", e.list_new(ty(e))),
        e.let("drops", e.list_new(bool_t(e))),
        # each variant's leaves by their slot type's pool (a payload that does not drop), or none
        e.let("vpools", e.list_new(e.call(e.mb.types_option(), e.list_type(int_t(e))))),
        e.let("pools", e.list_new(ty(e))),
        e.let("fl", e.rec(p("v", floor_none(e)))),
        e.let("nd", e.rec(p("v", e.int_of(0)))),
        e.foreach(
            e.v("names"),
            "name",
            e.mb.labeled(
                "ui_pl",
                e.seq(
                    e.if_only(
                        e.not_(e.call_m(e.v("pays"), "has", e.v("name"))),
                        variant_fail(e.cat(e.s("union.impl: no payload for the variant "), tm.key_str(e, e.v("name")))),
                    ),
                    e.let("pl", e.call_m(e.v("pays"), "get", e.v("name"))),
                    e.if_only(
                        hf_rec(e, "h_reaches_unimplemented", p("xx", xx(e)), p("ty", e.v("pl"))),
                        variant_fail(
                            e.cat(
                                e.s("union.impl: the payload of "),
                                tm.key_str(e, e.v("name")),
                                e.s(", "),
                                ty_desc(e, e.v("pl")),
                                e.s(", holds a union being implemented: an infinite union (put it behind a pointer)"),
                            )
                        ),
                    ),
                    refuse_borrow_part(
                        e,
                        "union.impl",
                        e.cat(e.s("the payload of "), tm.key_str(e, e.v("name"))),
                        e.v("pl"),
                        variant_fail,
                    ),
                    e.mb.set(
                        e.fld(e.v("fl"), "v"),
                        tm.unwrap_or(
                            e,
                            e.call(
                                e.lower(e.fld(e.v("destructor"), "floor_join")),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("acc", e.fld(e.v("fl"), "v")),
                                    p("type", e.v("pl")),
                                ),
                            ),
                            variant_fail,
                        ),
                    ),
                    # A payload is stored as itself; one that drops makes the union drop (by its tag).
                    e.let("d", has_b(e, xx(e), e.v("pl"), drop_i(e))),
                    e.let("estore", e.v("pl")),
                    e.if_only(e.v("d"), e.incr(e.fld(e.v("nd"), "v"))),
                    e.push(e.v("elems"), e.v("pl")),
                    e.push(e.v("estores"), e.v("estore")),
                    e.push(e.v("drops"), e.v("d")),
                    # a unit payload has no storage; one that drops is its own part (its zero fills it when the
                    # variant is inactive); any other is its leaves, each in a slot of its slot type's pool (a new
                    # pool's type needs a zero)
                    e.mb.if_of(
                        [
                            (
                                is_equal(e, xx(e), e.v("pl"), e.v("unit")),
                                e.push(e.v("vpools"), e.opt_none(e.list_type(int_t(e)))),
                            ),
                            (
                                e.v("d"),
                                e.seq(
                                    e.if_only(
                                        e.not_(has_b(e, xx(e), e.v("estore"), zero_i)),
                                        variant_fail(
                                            e.cat(
                                                e.s("union.impl: the payload of "),
                                                tm.key_str(e, e.v("name")),
                                                e.s(", "),
                                                ty_desc(e, e.v("pl")),
                                                e.s(", has no zero (values.zero_i)"),
                                            )
                                        ),
                                    ),
                                    e.push(e.v("vpools"), e.opt_none(e.list_type(int_t(e)))),
                                ),
                            ),
                        ],
                        e.seq(
                            e.let("vp", e.list_new(int_t(e))),
                            e.foreach(
                                _flat_slots(e, e.v("estore")),
                                "sl",
                                e.seq(
                                    e.let("found", e.rec(p("v", e.int_of(-1)))),
                                    count_let(e, "pq"),
                                    e.foreach(
                                        e.v("pools"),
                                        "pty",
                                        e.seq(
                                            e.if_only(
                                                and_b(
                                                    e,
                                                    e.eq(e.fld(e.v("found"), "v"), e.int_of(-1)),
                                                    is_equal(e, xx(e), e.v("pty"), e.v("sl")),
                                                ),
                                                e.mb.set(e.fld(e.v("found"), "v"), e.fld(e.v("pq"), "v")),
                                            ),
                                            e.incr(e.fld(e.v("pq"), "v")),
                                        ),
                                    ),
                                    e.if_only(
                                        e.eq(e.fld(e.v("found"), "v"), e.int_of(-1)),
                                        e.seq(
                                            e.if_only(
                                                e.not_(has_b(e, xx(e), e.v("sl"), zero_i)),
                                                variant_fail(
                                                    e.cat(
                                                        e.s("union.impl: the payload of "),
                                                        tm.key_str(e, e.v("name")),
                                                        e.s(", "),
                                                        ty_desc(e, e.v("pl")),
                                                        e.s(", has a part of type "),
                                                        ty_desc(e, e.v("sl")),
                                                        e.s(" with no zero (values.zero_i)"),
                                                    )
                                                ),
                                            ),
                                            e.mb.set(e.fld(e.v("found"), "v"), e.fld(e.v("pq"), "v")),
                                            e.push(e.v("pools"), e.v("sl")),
                                        ),
                                    ),
                                    e.push(e.v("vp"), e.fld(e.v("found"), "v")),
                                ),
                            ),
                            e.push(e.v("vpools"), e.opt_some(e.list_type(int_t(e)), e.v("vp"))),
                        ),
                    ),
                ),
            ),
        ),
        tm.fail_gathered(e, "ui_ec", fail),
        *_layout(e),
        # The tuple type the union is a view of: the tag, then the parts.
        e.let("ctypes", e.list_new(ty(e), e.v("i32"))),
        e.foreach(e.v("parts"), "ctp", e.push(e.v("ctypes"), e.v("ctp"))),
        e.let("pt", e.call(e.lower(e.fld(e.v("lib"), "h_tuple")), e.v("ctypes"))),
        # the declared type gets its payloads
        e.call_m(
            e.call(e.mb.must_reinterpret(), e.tup(e.v("view_t"), lt_ut(e))),
            "set_payloads",
            e.rec(
                p("elems", e.v("elems")),
                p("estores", e.v("estores")),
                p("comps", e.v("comps")),
                p("pooled", e.v("pooled")),
                p("parts", e.v("parts")),
                p("drops", e.v("drops")),
                p("pt", e.v("pt")),
                p("floor", e.fld(e.v("fl"), "v")),
            ),
        ),
        # The union is its own type: what it holds is owned through the payloads' own types (`_bound`).
        e.let(
            "oo",
            e.rec(
                p("type", e.v("view_t")),
                p("own", e.v("view_t")),
                *[
                    p(
                        kname,
                        e.call(
                            e.lower(e.fld(e.v("destructor"), kname)),
                            e.rec(p("xx", xx(e)), p("loc", loc(e)), p("type", e.v("view_t"))),
                        ),
                    )
                    for kname in ["ref", "mut"]
                ],
            ),
        ),
        e.let("rt", e.fld(e.v("oo"), "type")),
        e.let("uown", e.fld(e.v("oo"), "own")),
        e.let("uref", e.fld(e.v("oo"), "ref")),
        e.let("umut", e.fld(e.v("oo"), "mut")),
        # the constructors by name
        e.let("make", e.map_new(e.mb.types_constkey(), e.mb.types_lower_empty())),
        e.let("ci", e.rec(p("v", e.int_of(0)))),
        e.foreach(
            e.v("names"),
            "__n",
            e.seq(
                e.call_m(
                    e.v("make"),
                    "put",
                    e.tup(
                        e.v("__n"),
                        wrapper_data(
                            e,
                            lower_wrap(
                                e,
                                mk(
                                    e,
                                    "uc",
                                    p("ut", e.v("view_t")),
                                    p("index", e.fld(e.v("ci"), "v")),
                                    p("rt", e.v("rt")),
                                ),
                            ),
                        ),
                    ),
                ),
                e.incr(e.fld(e.v("ci"), "v")),
            ),
        ),
    ]


def _layout(e):
    """Host statements of `union.impl` past the payload checks: from `vpools` (each variant's leaves by pool, or none),
    `pools` (each pool's slot type), `drops` and `estores`, the parts in order and each variant's place in them. A pool
    has as many slots as the variant with most leaves in it (`pmax`, `pmaxv` that variant), laid out pool by pool in
    first-use order (`poff`, the first slot's part index); a variant's leaves take the first slots of their pools in
    leaf order; then each payload that drops has a part of its own, in variant order. Binds `parts` (each part's
    type), `pooled` (each variant's leaves' part indices, or none) and `comps` (each variant's own part, or none)."""

    def count_in(list_, v, bind):
        """Statements binding `bind` (a counter) to the number of times `v` occurs in the int list `list_`."""
        return [
            count_let(e, bind),
            e.foreach(list_, bind + "_q", e.if_only(e.eq(e.v(bind + "_q"), v), e.incr(e.fld(e.v(bind), "v")))),
        ]

    return [
        e.let("parts", e.list_new(ty(e))),
        e.let("poff", e.list_new(int_t(e))),
        count_let(e, "pi"),
        e.foreach(
            e.v("pools"),
            "pty",
            e.seq(
                e.push(e.v("poff"), e.fld(e.v("parts"), "len")),
                e.let("pmax", e.rec(p("v", e.int_of(0)), p("vp", e.list_new(int_t(e))))),
                e.foreach(
                    e.v("vpools"),
                    "pvo",
                    e.match_of(
                        e.v("pvo"),
                        "__pv",
                        None,
                        p("none", e.seq()),
                        p(
                            "some",
                            e.seq(
                                *count_in(e.v("__pv"), e.fld(e.v("pi"), "v"), "pn"),
                                e.if_only(
                                    e.mb.operator_gt(e.fld(e.v("pn"), "v"), e.fld(e.v("pmax"), "v")),
                                    e.seq(
                                        e.mb.set(e.fld(e.v("pmax"), "v"), e.fld(e.v("pn"), "v")),
                                        e.mb.set(e.fld(e.v("pmax"), "vp"), e.v("__pv")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                # one slot per leaf of the pool's widest variant
                e.foreach(
                    e.fld(e.v("pmax"), "vp"),
                    "pmq",
                    e.if_only(e.eq(e.v("pmq"), e.fld(e.v("pi"), "v")), e.push(e.v("parts"), e.v("pty"))),
                ),
                e.incr(e.fld(e.v("pi"), "v")),
            ),
        ),
        # each leaf's slot: its pool's first slot plus the number of earlier leaves of the variant in that pool
        e.let("pooled", e.list_new(e.call(e.mb.types_option(), e.list_type(int_t(e))))),
        e.foreach(
            e.v("vpools"),
            "pvo",
            e.match_of(
                e.v("pvo"),
                "__pv",
                None,
                p("none", e.push(e.v("pooled"), e.opt_none(e.list_type(int_t(e))))),
                p(
                    "some",
                    e.seq(
                        e.let("lps", e.list_new(int_t(e))),
                        e.let("seen", e.list_new(int_t(e))),
                        e.foreach(
                            e.v("__pv"),
                            "lpp",
                            e.seq(
                                *count_in(e.v("seen"), e.v("lpp"), "lpk"),
                                e.push(
                                    e.v("lps"),
                                    e.mb.operator_add(e.call_m(e.v("poff"), "get", e.v("lpp")), e.fld(e.v("lpk"), "v")),
                                ),
                                e.push(e.v("seen"), e.v("lpp")),
                            ),
                        ),
                        e.push(e.v("pooled"), e.opt_some(e.list_type(int_t(e)), e.v("lps"))),
                    ),
                ),
            ),
        ),
        # each payload that drops: a part of its own
        e.let("comps", e.list_new(e.call(e.mb.types_option(), int_t(e)))),
        count_let(e, "dvi"),
        e.foreach(
            e.v("drops"),
            "dq",
            e.seq(
                e.if_else(
                    e.v("dq"),
                    e.seq(
                        e.push(e.v("comps"), e.opt_some(int_t(e), e.fld(e.v("parts"), "len"))),
                        e.push(e.v("parts"), e.call_m(e.v("estores"), "get", e.fld(e.v("dvi"), "v"))),
                    ),
                    e.push(e.v("comps"), e.opt_none(int_t(e))),
                ),
                e.incr(e.fld(e.v("dvi"), "v")),
            ),
        ),
    ]


def lt_ut(e):
    return e.lower(t(e, "ut"))


def _tag_test(e, tag_cv, ut, index, ret_t):
    """The staged test of the tag code value `tag_cv` against the variant `index` (a host int) of the union type
    `ut`: the tag is the variant's index."""
    return unwrap_m(
        e,
        const_eval_in(
            e,
            xx(e),
            loc(e),
            e.stage(e.eq(graft(e, tag_cv), e.mb.as_(e.lower(index), e.lower(acc(e, xx(e), ut, "ut_m", "i32"))))),
        ),
        ret_t,
    )


# A union's variants, for the bound-union machinery (tagged.py).
_SHAPE = tagged.Shape(
    "ut",
    lambda e, ut, field: acc(e, xx(e), ut, "ut_m", field),
    lambda e, ut, field: tm.im0(e, "ut_m", field, e.call(e.mb.must_reinterpret(), e.tup(ut, lt_ut(e)))),
    _tag_test,
    lambda e: _pair_of(e),
)


def module(e, kind):
    tg = TargetKind(kind)
    x = []
    tg.imports(e, x)
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("elem_view", e.import_local("elem_view", elem_view.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    # The borrow machinery (lifetimes.atz) under the names the shared builders use (borrows.py): a bound union whose
    # payloads drop is a root in its tracker and borrows as a borrow type over its tuple (tagged.py).
    x.append(e.let("lifetimes", e.import_local("lifetimes", lifetimes.FILE)))
    bind_exports(e, x, e.v("lifetimes"))
    for n in ["ref", "mut"]:
        x.append(e.let("c_" + n, e.fld(e.v("lifetimes"), n)))
    x.append(e.let("oref_m", e.rec(p("type", e.fld(e.v("destructor"), "oref_m")))))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    x.append(e.let("unit", e.fld(e.v("lib"), "unit")))
    x.append(e.let("void", e.fld(e.v("lib"), "void")))
    _objs(e, x)
    _reaches_unimplemented(e, x)
    names_spec = ("tuple", "key", e.mb.types_constkey())
    const_fn(
        e,
        x,
        "declare_b",
        "union.declare",
        body(
            e,
            *const_arg(e, "union.declare", a(e, "argument"), names_spec, "names"),
            e.let(
                "ut_i",
                mk(
                    e,
                    "ut",
                    p("id", fresh_unique(e)),
                    p("names", e.v("names")),
                    p("elems", e.list_new(ty(e))),
                    p("estores", e.list_new(ty(e))),
                    p("comps", e.list_new(e.call(e.mb.types_option(), int_t(e)))),
                    p("pooled", e.list_new(e.call(e.mb.types_option(), e.list_type(int_t(e))))),
                    p("parts", e.list_new(ty(e))),
                    p("drops", e.list_new(bool_t(e))),
                    p("i32", e.lower(e.v("i32"))),
                    p("unit", e.lower(e.v("unit"))),
                    p("pt", e.lower(e.v("unit"))),
                    p("impl", e.mb.as_(e.b(False), bool_t(e))),
                    p("floor", floor_none(e)),
                ),
            ),
            const_result(e, ("raw", e.mb.as_(e.v("ut_i"), e.mb.eval_type()))),
        ),
        result=("rec", [("raw", "type")]),
        arg=names_spec,
    )
    impl_spec = ("rec", [("union", "type"), ("payloads", ("keyed", "type"))])
    const_fn(
        e,
        x,
        "impl_b",
        "union.impl",
        body(
            e,
            *const_arg(e, "union.impl", a(e, "argument"), impl_spec, "__a"),
            *_impl_parts(e, fail_ret(e)),
            const_result(
                e,
                ("type", e.v("rt")),
                ("own", e.v("uown")),
                ("ref", e.v("uref")),
                ("mut", e.v("umut")),
                ("raw", e.v("view_t")),
                ("make", e.v("make")),
            ),
        ),
        result=owned_result(("raw", "type"), ("make", ("keyed", "wrapper"))),
        arg=impl_spec,
    )
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                p("declare", e.fld(e.v("declare_b"), "func")),
                p("impl", e.fld(e.v("impl_b"), "func")),
            )
        )
    )
    return x


def _any_drops(e):
    """Inside a union type method: whether a payload drops."""
    return tm.any_of(e, in_(e, "drops"), "dq", e.v("dq"), "ad")
