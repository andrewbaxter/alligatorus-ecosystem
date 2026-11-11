"""union-wasm.atz / union-llvm.atz: a tagged union, a value that is one of a fixed set of named variants each with a
payload, one module per target from this builder.

`union.declare(("idle", "painting", ...))` yields `{raw}`, the union's view type over variant keys (a tuple of
constant keys: strings, integers, booleans, uniques, or records of those), usable at once as a field or payload type behind a pointer or an owned handle; `union.impl({union: raw,
payloads: {idle: unit, painting: paint_t, ...}})` gives it its payloads (a map from each name to its type; the
target's unit for a variant without one) and yields `{type, own, ref, mut, raw, make}`: the types and `make`, a map
from each name to its constructor, `make.get("painting")(v)` the value of that variant over `v` (a function value, as
option.atz's `some`). Both take the function at the caller's compile time for constant arguments and its host-runtime
twin for types made at runtime, as every library factory. A union is the target's tuple `(i32, p1, ..., pn)` (the
tag: the variant's index in the declared order; then one component per variant with a payload, in that order, each
holding the payload when its variant is active and the component type's zero otherwise: values.atz's `zero_i`,
required of every payload) viewed as its own type (`raw`): it binds, is assigned, passed and returned exactly like
that tuple, but exposes no components. It is read with `match`: the type implements `eval.aspect_union` (one
variant per name with its payload, the unit for a variant without one), whose `test` compares the tag and whose
`extract` yields the active component. A payload that reaches a union still being implemented (itself, or another
declared one, through records and tuples) would make it infinite: `impl` refuses it; such a payload sits behind a
pointer or an owned handle.

A payload type with a destructor (destructor.atz) is stored as its under type, and `type` is then an owned type over
the view (`own` its adopting type; with no owned payload `type` and `own` are the view itself): the constructors take
ownership of the payload (`make.get("painting")(v.move())`), dropping an unmatched union destroys the active payload
when it has a destructor, and `match` moves the payload out of a union it consumes (a temporary, or a binding's
`.move()`); matched in place (a bound owned union, or one held in a record), it hands the payload out as its under
value (the raw form an owned type's borrow converts to), leaving the union as it is.
"""

from .. import target_mb as tm
from ..core import values
from ..memory import destructor
from ..memory.destructor import refuse_borrow_part, floor_none, levels_impl
from ..eco_mb import p
from ..target_mb import (
    TargetKind,
    callable_type,
    wrapper_data,
    const_arg,
    const_result,
    fn_def,
    fn_impl,
    fresh_unique,
    hf_rec,
    lower_wrap,
    owned_result,
    retag_values,
    unique_t,
    view_result,
    a,
    acc,
    and_b,
    asp_id,
    asp_iface,
    bim,
    bim0,
    body,
    bool_t,
    cast_value,
    code_none,
    code_seq,
    code_t,
    cv_no,
    const_eval_in,
    const_fn,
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
    graft,
    has,
    has_b,
    ident_of,
    in_,
    int_t,
    is_equal,
    loc,
    lookup,
    lv,
    mk,
    no_cast_to,
    ok_cve,
    or_b,
    outer,
    ret_m,
    self_type,
    t,
    ty,
    ty_desc,
    type_aspect,
    unwrap_cve_m,
    unwrap_m,
    xx,
    xx_t,
)

WASM = "wasm"
LLVM = "llvm"

FILES = {WASM: "union-wasm.atz", LLVM: "union-llvm.atz"}

TARGET = "union"

# What a union type carries: its identity, the variant names, their payload types, the types the payloads are
# stored as (a payload's under type when it has a destructor), each variant's component index in the tuple (none
# for a unit payload), whether each payload has a destructor, i32 (the tag), the target's unit, the tuple type the
# union is a view of, the level floor of the payloads, and whether the payloads are given (`impl`).
BASE_TYPES = [
    ("id", unique_t),
    ("names", lambda e: e.list_type(e.mb.types_constkey())),
    ("elems", lambda e: e.list_type(ty(e))),
    ("estores", lambda e: e.list_type(ty(e))),
    ("comps", lambda e: e.list_type(e.call(e.mb.types_option(), int_t(e)))),
    ("drops", lambda e: e.list_type(bool_t(e))),
    ("i32", ty),
    ("unit", ty),
    ("pt", ty),
    ("impl", bool_t),
]
BASE = [n for n, _ in BASE_TYPES] + ["floor"]
# What `impl` sets.
PAYLOAD_FIELDS = ["elems", "estores", "comps", "drops", "pt", "floor"]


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


def _component(e, pair_cv, index_expr, fail):
    """The component `index_expr` (a host int: a component index plus one, after the tag) of the tuple `pair_cv`,
    its errors leaving by `fail` (a `Fail`)."""
    return _staged(e, e.mb.field(graft(e, pair_cv), e.lower(index_expr)), fail)


def _objs(e, x):
    base_fields = [p(f, ft(e)) for f, ft in BASE_TYPES] + [p("floor", e.fld(e.v("destructor"), "floor_t"))]
    def_iface(e, x, "ut_m", *base_fields)
    def_obj(e, x, "ut", "union type", e.rec(*base_fields))
    def_empty_binding(e, x, "uebinding", "union constructor binding")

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
                    e.call_m(_u(e, "comps"), "get", in_(e, "index")),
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
                                e.opt_some(
                                    cve_t(e),
                                    e.if_else(
                                        e.call_m(_u(e, "drops"), "get", in_(e, "index")),
                                        retag_values(
                                            e,
                                            e.v("c"),
                                            e.call_m(_u(e, "estores"), "get", in_(e, "index")),
                                        ),
                                        e.v("c"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            # every component in order: the payload in the variant's own, the zero elsewhere; every zero is made
            # before any failure leaves (the errors of all of them are the call's)
            e.let("j", e.rec(p("v", e.int_of(0)))),
            *tm.parts_each(
                e,
                fail_ret(e),
                "uz",
                lambda part: e.foreach(
                    _u(e, "comps"),
                    "cj",
                    e.seq(
                        part.block(
                            e.match_of(
                                e.v("cj"),
                                "__cj",
                                None,
                                p("none", e.seq()),
                                p(
                                    "some",
                                    e.seq(
                                        e.let("zst", e.call_m(_u(e, "estores"), "get", e.fld(e.v("j"), "v"))),
                                        e.let(
                                            "part",
                                            e.if_else(
                                                e.eq(e.fld(e.v("j"), "v"), in_(e, "index")),
                                                e.match_of(
                                                    e.v("pay"),
                                                    "__p",
                                                    None,
                                                    p("some", e.v("__p")),
                                                    p(
                                                        "none",
                                                        e.mb.panic(e.s("union: a component without a payload")),
                                                    ),
                                                ),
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
                                            ),
                                        ),
                                        e.push(e.v("cells"), cell(graft(e, e.v("part")))),
                                    ),
                                ),
                            ),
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
                    p("some", e.v("pv")),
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

    # ---- the destroyer `ud` (the union type): its call takes the tuple and yields the drop code: for every variant
    # whose payload drops, when the tag is its index, the component adopted into an owned binding that drops at
    # once ----
    callable_type(
        e,
        x,
        "ud",
        e.cat(e.s("union destroy "), ty_desc(e, in_(e, "ut"))),
        [p("ut", ty(e))],
        lambda other: is_equal(e, xx(e), in_(e, "ut"), acc(e, xx(e), other, "ud_m", "ut")),
        "uebinding",
        [
            e.let("o", a(e, "argument")),
            e.let("codes", e.list_new(code_t(e), cve_code(e, a(e, "function")))),
            e.let("di", e.rec(p("v", e.int_of(0)))),
            # every dropping component is staged before any failure leaves: the errors of all of them are the call's
            *tm.parts_each(
                e,
                fail_ret(e),
                "ux",
                lambda part: e.foreach(
                    _u(e, "comps"),
                    "dc",
                    e.seq(
                        part.block(
                            e.match_of(
                                e.v("dc"),
                                "__dc",
                                None,
                                p("none", e.seq()),
                                p(
                                    "some",
                                    e.if_only(
                                        e.call_m(_u(e, "drops"), "get", e.fld(e.v("di"), "v")),
                                        e.seq(
                                            e.let(
                                                "comp",
                                                _component(
                                                    e,
                                                    e.v("o"),
                                                    e.mb.operator_add(e.v("__dc"), e.int_of(1)),
                                                    part.fail,
                                                ),
                                            ),
                                            e.let(
                                                "eown",
                                                e.call(
                                                    e.lower(e.fld(e.v("destructor"), "adopt")),
                                                    e.call_m(
                                                        _u(e, "elems"),
                                                        "get",
                                                        e.fld(e.v("di"), "v"),
                                                    ),
                                                ),
                                            ),
                                            e.let(
                                                "stmt",
                                                _staged(
                                                    e,
                                                    e.if_only(
                                                        e.eq(
                                                            e.mb.field(graft(e, e.v("o")), e.n(0)),
                                                            e.mb.as_(
                                                                e.lower(e.fld(e.v("di"), "v")),
                                                                e.lower(_u(e, "i32")),
                                                            ),
                                                        ),
                                                        e.seq(
                                                            e.let(
                                                                "__p",
                                                                e.mb.as_(
                                                                    graft(e, e.v("comp")),
                                                                    e.lower(e.v("eown")),
                                                                ),
                                                            )
                                                        ),
                                                    ),
                                                    part.fail,
                                                ),
                                            ),
                                            e.push(e.v("codes"), cve_code(e, e.v("stmt"))),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        e.incr(e.fld(e.v("di"), "v")),
                    ),
                ),
            ),
            ret_m(
                e,
                ok_cve(
                    e,
                    cv_no(
                        e,
                        unwrap_m(
                            e,
                            bim(
                                e,
                                e.mb.eval_target(),
                                "seq",
                                e.fld(xx(e), "target"),
                                e.rec(p("loc", loc(e)), p("entries", e.v("codes"))),
                            ),
                            e.mb.types_cve(),
                        ),
                    ),
                ),
            ),
        ],
    )

    # ---- the union type: the tuple's aspects, except that it has no components and matches as a union ----
    x.append(e.impl_interface(e.v("ut"), t(e, "ut_m"), *[p(f, in_(e, f)) for f in BASE]))
    levels_impl(e, x, "ut")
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
                (
                    e.eq(a(e, "key"), asp_id(e, "field")),
                    e.opt_none(e.mb.types_aspect()),
                ),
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
    # `match`: variant `i` holds when the tag is `i`; its payload is the variant's component (the unit for none).
    x.append(
        e.impl_interface(
            e.v("ut"),
            e.eval_builtin("aspect_union"),
            p(
                "variants",
                e.seq(
                    e.let("vs", e.list_new(e.mb.builtin("types", "aspect_union_variant"))),
                    e.let("vi", e.rec(p("v", e.int_of(0)))),
                    e.foreach(
                        in_(e, "names"),
                        "n",
                        e.seq(
                            e.push(
                                e.v("vs"),
                                e.call(
                                    e.eval_builtin("aspect_union_variant"),
                                    e.rec(
                                        p(
                                            "key",
                                            e.v("n"),
                                        ),
                                        p(
                                            "type",
                                            e.call_m(
                                                in_(e, "elems"),
                                                "get",
                                                e.fld(e.v("vi"), "v"),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                            e.incr(e.fld(e.v("vi"), "v")),
                        ),
                    ),
                    e.ret(e.v("vs")),
                ),
            ),
            p(
                "test",
                body(
                    e,
                    e.let("pair", _as_pair(e, a(e, "base"))),
                    e.ret(
                        e.eresult_ok(
                            cve_t(e),
                            _staged(
                                e,
                                e.eq(
                                    e.mb.field(graft(e, e.v("pair")), e.n(0)),
                                    e.mb.as_(
                                        e.lower(a(e, "variant_index")),
                                        e.lower(in_(e, "i32")),
                                    ),
                                ),
                                fail_ret(e),
                            ),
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
                            p(
                                "some",
                                _valued(
                                    e,
                                    "__ex",
                                    e.let(
                                        "payload",
                                        _component(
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
                                    # An owned payload moves out of the union the match consumes: an owned temporary
                                    # or the view itself; a bound owned union is matched through its `.move()`.
                                    e.let(
                                        "consuming",
                                        or_b(
                                            e,
                                            has_b(
                                                e,
                                                xx(e),
                                                cve_type(e, a(e, "base")),
                                                e.lower(e.fld(e.v("destructor"), "owned_m")),
                                            ),
                                            is_equal(
                                                e,
                                                xx(e),
                                                outer(e),
                                                cve_type(e, a(e, "base")),
                                            ),
                                        ),
                                    ),
                                    # Read in place (a bound owned union, or one held in a record), the payload is
                                    # handed out as its under value (the raw, untracked form an owned type's borrow
                                    # converts to), left in the union.
                                    e.if_only(
                                        and_b(
                                            e,
                                            e.call_m(in_(e, "drops"), "get", e.v("vix")),
                                            e.not_(e.v("consuming")),
                                        ),
                                        _leave(
                                            e,
                                            "__ex",
                                            e.eresult_ok(
                                                cve_t(e),
                                                retag_values(
                                                    e,
                                                    e.v("payload"),
                                                    e.call_m(
                                                        in_(e, "estores"),
                                                        "get",
                                                        e.v("vix"),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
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
        e.let("owned_m", e.lower(e.fld(e.v("destructor"), "owned_m"))),
        e.let("i32", e.lower(e.v("i32"))),
        e.let("unit", e.lower(e.v("unit"))),
        e.let("elems", e.list_new(ty(e))),
        e.let("estores", e.list_new(ty(e))),
        e.let("comps", e.list_new(e.call(e.mb.types_option(), int_t(e)))),
        e.let("drops", e.list_new(bool_t(e))),
        e.let("ctypes", e.list_new(ty(e), e.v("i32"))),
        e.let("fl", e.rec(p("v", floor_none(e)))),
        e.let("nc", e.rec(p("v", e.int_of(0)))),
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
                    e.let("d", has_b(e, xx(e), e.v("pl"), e.v("owned_m"))),
                    e.if_only(
                        and_b(
                            e,
                            e.not_(e.v("d")),
                            has_b(e, xx(e), e.v("pl"), e.mb.eval_aspect_drop_dynamic()),
                        ),
                        variant_fail(
                            e.cat(
                                e.s("union.impl: the payload of "),
                                tm.key_str(e, e.v("name")),
                                e.s(", "),
                                ty_desc(e, e.v("pl")),
                                e.s(", drops but is not an owned type"),
                            )
                        ),
                    ),
                    # An owned payload is stored as its under value, read through a borrow and given back as the owned
                    # value.
                    e.let(
                        "estore",
                        e.if_else(
                            e.v("d"),
                            bim0(
                                e,
                                e.v("owned_m"),
                                "under",
                                e.fld(lookup(e, xx(e), e.v("pl"), e.v("owned_m")), "value"),
                            ),
                            e.v("pl"),
                        ),
                    ),
                    e.if_only(e.v("d"), e.incr(e.fld(e.v("nd"), "v"))),
                    e.push(e.v("elems"), e.v("pl")),
                    e.push(e.v("estores"), e.v("estore")),
                    e.push(e.v("drops"), e.v("d")),
                    # a unit payload has no component; any other needs a zero
                    e.if_else(
                        is_equal(e, xx(e), e.v("pl"), e.v("unit")),
                        e.push(e.v("comps"), e.opt_none(int_t(e))),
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
                            e.push(e.v("comps"), e.opt_some(int_t(e), e.fld(e.v("nc"), "v"))),
                            e.push(e.v("ctypes"), e.v("estore")),
                            e.incr(e.fld(e.v("nc"), "v")),
                        ),
                    ),
                ),
            ),
        ),
        tm.fail_gathered(e, "ui_ec", fail),
        # The tuple type `(i32, p1, ..., pn)` the union is a view of.
        e.let("pt", e.call(e.lower(e.fld(e.v("lib"), "h_tuple")), e.v("ctypes"))),
        # The owned union type's destroy (a dependency of the caller's module; unused without an owned payload): the
        # drop code the destroyer `ud` builds for the tuple, adopting the active payload (when its variant drops)
        # into an owned binding that drops at once.
        e.let("ud_w", lower_wrap(e, mk(e, "ud", p("ut", e.v("view_t"))))),
        e.let(
            "udestroy",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.rec(
                    p(
                        "name",
                        e.cat(
                            e.s("union_destroy_"),
                            ident_of(e, tm.keys_joined(e, e.v("names"), "_")),
                        ),
                    ),
                    p("params", e.list_new(e.mb.types_string(), e.s("o"))),
                    p(
                        "ty",
                        e.call(
                            e.lower(e.fld(e.v("lib"), "h_fn")),
                            e.rec(
                                p("params", e.list_new(e.mb.eval_type(), e.v("pt"))),
                                p("ret", e.lower(e.v("void"))),
                            ),
                        ),
                    ),
                    p("body", e.stage(e.call(e.lower(e.v("ud_w")), e.v("o")))),
                ),
            ),
        ),
        # the declared type gets its payloads
        e.call_m(
            e.call(e.mb.must_reinterpret(), e.tup(e.v("view_t"), lt_ut(e))),
            "set_payloads",
            e.rec(
                p("elems", e.v("elems")),
                p("estores", e.v("estores")),
                p("comps", e.v("comps")),
                p("drops", e.v("drops")),
                p("pt", e.v("pt")),
                p("floor", e.fld(e.v("fl"), "v")),
            ),
        ),
        # The owned union type over the view (destructor.owned_of: made here, so the constructors carry it); with
        # no owned payload the union is the view itself.
        e.let(
            "oo",
            e.if_else(
                e.mb.operator_gt(e.fld(e.v("nd"), "v"), e.int_of(0)),
                e.call(
                    e.lower(e.fld(e.v("destructor"), "owned_of")),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("under", e.v("view_t")),
                        p(
                            "destroy",
                            e.stage(e.call(e.lower(e.v("udestroy")), e.v("self"))),
                        ),
                    ),
                ),
                e.rec(
                    p("type", e.v("view_t")),
                    p("own", e.v("view_t")),
                    *[
                        p(
                            kname,
                            e.call(
                                e.lower(e.fld(e.v("destructor"), kname)),
                                e.rec(
                                    p("xx", xx(e)),
                                    p("loc", loc(e)),
                                    p("type", e.v("view_t")),
                                ),
                            ),
                        )
                        for kname in ["ref", "mut"]
                    ],
                ),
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


def lt_ut(e):
    return e.lower(t(e, "ut"))


def module(e, kind):
    tg = TargetKind(kind)
    x = []
    tg.imports(e, x)
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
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
