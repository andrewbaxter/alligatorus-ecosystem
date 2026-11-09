"""enum-wasm.atz / enum-llvm.atz: an enumeration, a value that is one of a fixed set of named variants without
payloads, one module per target from this builder.

`enum.type(("red", "green", ...))` yields `{type, of_index, make}` for variant keys (a tuple of constant keys:
strings, integers, booleans, uniques, or records of those; constant keys take the function at the caller's compile time, names made at runtime take its host-runtime twin, as every
library factory): the type, `of_index(i)` (the variant at the runtime i32 index `i` as an option, option.atz's over
the enumeration: none out of range; a variant's index is the value `as i32`) and `make`, a map from each name to
its constructor, `make.get("red")(())` the constant of that variant (a function value, as option.atz's `none`: a
target constant exists only in target code, so the record holds callables). An enumeration is the target's
i32 (the variant's index) viewed as its own type: it binds, is assigned, compares with `==`, passes to and returns
from functions and is stored (values.atz `size`, `zero`: the first variant) exactly like an i32, but nothing
converts into it except a constant integer in range (how the constructors make the constants). It is read with
`match`: the type implements `eval.aspect_union` (one variant per name, each with the target's unit as its payload),
whose `test` compares the index and whose `extract` yields the unit, so a match over an enumeration is checked for
exhaustiveness.
"""

from .. import target_mb as tm
from ..core import values
from ..eco_mb import p
from ..target_mb import (
    TargetKind,
    a,
    acc,
    and_b,
    asp_id,
    asp_iface,
    bim,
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
    fresh_unique,
    graft,
    has,
    in_,
    int_t,
    is_const,
    is_equal,
    loc,
    lookup_v,
    lower_wrap,
    lv,
    mk,
    ok_cve,
    op_id,
    or_b,
    outer,
    ret_m,
    retag_values,
    self_type,
    t,
    try_er,
    ty,
    ty_desc,
    type_aspect,
    unique_t,
    unwrap_cve_m,
    unwrap_m,
    wrapper_data,
    xx,
)
from . import option as option_lib

WASM = "wasm"
LLVM = "llvm"

FILES = {WASM: "enum-wasm.atz", LLVM: "enum-llvm.atz"}

# What an enumeration type carries: its identity, the variant names, i32 (its representation) and the target's unit
# (every variant's payload type).
FIELDS = [
    ("id", unique_t),
    ("names", lambda e: e.list_type(e.mb.types_constkey())),
    ("i32", ty),
    ("unit", ty),
]


def _staged(e, expr):
    return unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(expr)))


def _as_i32(e, cv):
    """The enumeration value `cv` viewed as its i32."""
    return retag_values(e, cv, in_(e, "i32"))


def _index_const(e, index_expr):
    """The i32 constant `index_expr` (a host int) in target code."""
    return _staged(e, e.mb.as_(e.lower(index_expr), e.lower(in_(e, "i32"))))


def _unit_value(e):
    return cv_of(e, code_none(e, loc(e)), e.call(e.eval_builtin("value_empty"), in_(e, "unit")))


def _callable(e, x, obj, desc, fields, same, stmts):
    """An enumeration's callable object type `obj` over `fields`: described by `desc` after the enumeration's, equal
    to another over the same `et` when `same(other)` holds; its call runs `stmts`, which end in `_call_result`.
    """
    callable_type(
        e,
        x,
        obj,
        e.cat(ty_desc(e, in_(e, "et")), e.s("." + desc)),
        fields,
        lambda other: and_b(
            e,
            is_equal(e, xx(e), in_(e, "et"), acc(e, xx(e), other, obj + "_m", "et")),
            same(other),
        ),
        "eebinding",
        stmts,
    )


def _call_result(e, cv):
    """Ends a callable's call: the code value `cv` after the callee's own code."""
    return e.ret(
        ok_cve(
            e,
            cv_of(
                e,
                unwrap_m(
                    e,
                    code_seq(e, cve_code(e, a(e, "function")), cve_code(e, cv)),
                    e.mb.types_cve(),
                ),
                cve_value(e, cv),
            ),
        )
    )


def _ctor(e, x):
    """`ec{index, et}`: a variant's constructor, the callable whose call `red(())` yields the variant's constant;
    `eo{et, i32}`: the adopter, whose call views a runtime i32 as the enumeration (the library's own: nothing else
    converts a runtime integer into it); `eof{et, i32, count, some, none, adopt}`: `of_index`, whose call yields the
    option of the variant at a runtime index (`adopt` the adopter, `some`/`none` the option's constructors).
    """
    def_empty_binding(e, x, "eebinding", "enumeration constant binding")
    _callable(
        e,
        x,
        "ec",
        "constant",
        [p("index", e.mb.types_int()), p("et", ty(e))],
        lambda other: e.eq(in_(e, "index"), acc(e, xx(e), other, "ec_m", "index")),
        [
            e.let(
                "c",
                unwrap_cve_m(
                    e,
                    cast_value(e, xx(e), loc(e), in_(e, "et"), _host_int(e, in_(e, "index"))),
                ),
            ),
            _call_result(e, e.v("c")),
        ],
    )
    _callable(
        e,
        x,
        "eo",
        "adopt",
        [p("et", ty(e)), p("i32", ty(e))],
        lambda other: e.mb.as_(e.b(True), bool_t(e)),
        [
            e.let(
                "c",
                unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "i32"), a(e, "argument"))),
            ),
            e.let("r", retag_values(e, e.v("c"), in_(e, "et"))),
            _call_result(e, e.v("r")),
        ],
    )
    _callable(
        e,
        x,
        "eof",
        "of_index",
        [
            p("et", ty(e)),
            p("i32", ty(e)),
            p("count", e.mb.types_int()),
            p("some", e.mb.eval_value()),
            p("none", e.mb.eval_value()),
            p("adopt", e.mb.eval_value()),
        ],
        lambda other: e.mb.as_(e.b(True), bool_t(e)),
        [
            e.let(
                "icv",
                unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "i32"), a(e, "argument"))),
            ),
            e.let(
                "r",
                _staged(
                    e,
                    e.mb.labeled(
                        "c",
                        e.seq(
                            e.let("__i", graft(e, e.v("icv"))),
                            e.mb.return_to(
                                "c",
                                e.if_else(
                                    e.mb.operator_lt(e.v("__i"), e.n(0)),
                                    e.call(e.lower(in_(e, "none")), e.tup()),
                                    e.if_else(
                                        e.mb.operator_ge(e.v("__i"), e.lower(in_(e, "count"))),
                                        e.call(e.lower(in_(e, "none")), e.tup()),
                                        e.call(
                                            e.lower(in_(e, "some")),
                                            e.call(e.lower(in_(e, "adopt")), e.v("__i")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            _call_result(e, e.v("r")),
        ],
    )


def _host_int(e, n):
    """The host integer `n` as a code value (a constant: it casts to the enumeration in the caller's context)."""
    return unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(e.lower(n))))


def _delegated(e, key):
    """Whether the aspect `key` is one an enumeration takes from its i32."""
    ids = [e.lower(e.fld(e.v("lib"), "type_id")), e.lower(e.fld(e.v("lib"), "int_id"))]
    ids += [e.lower(e.fld(e.v("values"), n)) for n in ["size_id", "align_id", "zero_id", "hash_id", "eq_id"]]
    ids += [asp_id(e, n) for n in ["initial_bind", "bind"]] + [
        op_id(e, "eq"),
        op_id(e, "ne"),
    ]
    test = e.eq(key, ids[0])
    for i in ids[1:]:
        test = or_b(e, test, e.eq(key, i))
    return test


def _objs(e, x):
    _ctor(e, x)
    fields = [p(f, ft(e)) for f, ft in FIELDS]
    def_iface(e, x, "et_m", *fields)
    def_obj(e, x, "et", "enumeration type", e.rec(*fields))
    x.append(e.impl_interface(e.v("et"), t(e, "et_m"), *[p(f, in_(e, f)) for f, _ in FIELDS]))
    # ---- the type: an i32's aspects, except that it is read with `match`, its constants are its fields and
    # nothing but itself converts into it ----
    self_type(
        e,
        x,
        "et",
        e.cat(e.s("enum("), tm.keys_joined(e, in_(e, "names"), "|"), e.s(")")),
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), asp_id(e, "union")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "field")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "set")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), lv(e, "et_m_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
            ],
            # the integer's aspects an enumeration keeps: its target type, storage, identity, size and alignment,
            # hashing and equality; never its arithmetic, ordering or bit operations
            e.if_else(
                _delegated(e, a(e, "key")),
                type_aspect(e, xx(e), in_(e, "i32"), a(e, "key")),
                e.opt_none(e.mb.types_aspect()),
            ),
        ),
        body(
            e,
            e.ret(
                or_b(
                    e,
                    is_equal(e, xx(e), outer(e), a(e, "source_type")),
                    is_const(e, xx(e), a(e, "source_type")),
                )
            ),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.let(
                "index",
                e.call(
                    e.eval_builtin("const_numeric_to_double"),
                    e.rec(p("xx", xx(e)), p("value", cve_value(e, a(e, "cv")))),
                ),
            ),
            e.let("ii", e.call_m(e.v("index"), "trunc", int_t(e))),
            count_let(e, "n"),
            count_loop(e, "n", in_(e, "names")),
            e.if_only(
                or_b(
                    e,
                    e.not_(e.eq(e.mb.as_(e.v("ii"), e.types_double()), e.v("index"))),
                    or_b(
                        e,
                        e.mb.operator_lt(e.v("ii"), e.int_of(0)),
                        e.not_(e.mb.operator_lt(e.v("ii"), e.fld(e.v("n"), "v"))),
                    ),
                ),
                ret_m(
                    e,
                    err_cve(e, loc(e), "enum: the index is out of the enumeration's range"),
                ),
            ),
            e.let(
                "iv",
                unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "i32"), a(e, "cv"))),
            ),
            e.ret(ok_cve(e, retag_values(e, e.v("iv"), outer(e)))),
        ),
        # an enumeration value converts to its i32 (its index), and to nothing else
        is_equal(e, xx(e), in_(e, "i32"), a(e, "dest_type")),
        body(e, e.ret(ok_cve(e, _as_i32(e, a(e, "cv"))))),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "et_m"),
                    e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "et_m", "id")),
                )
            ),
        ),
    )
    # Assignment: the value converted to the enumeration (a variant, or a constant index; never a runtime integer),
    # then the i32's store of it. A delegated `set` would let the i32's conversion take any integer.
    x.append(
        e.impl_interface(
            e.v("et"),
            e.mb.eval_aspect_set(),
            p(
                "set",
                body(
                    e,
                    e.let(
                        "ev",
                        unwrap_cve_m(e, cast_value(e, xx(e), loc(e), outer(e), a(e, "value"))),
                    ),
                    e.ret(
                        bim(
                            e,
                            e.mb.eval_aspect_set(),
                            "set",
                            lookup_v(e, xx(e), in_(e, "i32"), e.mb.eval_aspect_set()),
                            e.rec(
                                p("xx", xx(e)),
                                p("loc", loc(e)),
                                p("target", a(e, "target")),
                                p("value", _as_i32(e, e.v("ev"))),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    # `match`: variant `i` holds when the index is `i`; every payload is the unit.
    x.append(
        e.impl_interface(
            e.v("et"),
            e.eval_builtin("aspect_union"),
            p(
                "variants",
                e.seq(
                    e.let("vs", e.list_new(e.mb.builtin("types", "aspect_union_variant"))),
                    e.foreach(
                        in_(e, "names"),
                        "n",
                        e.push(
                            e.v("vs"),
                            e.call(
                                e.eval_builtin("aspect_union_variant"),
                                e.rec(
                                    p("key", e.v("n")),
                                    p("type", in_(e, "unit")),
                                ),
                            ),
                        ),
                    ),
                    e.ret(e.v("vs")),
                ),
            ),
            p(
                "test",
                body(
                    e,
                    e.let("v", _as_i32(e, a(e, "base"))),
                    e.ret(
                        e.eresult_ok(
                            cve_t(e),
                            _staged(
                                e,
                                e.eq(
                                    graft(e, e.v("v")),
                                    e.mb.as_(
                                        e.lower(a(e, "variant_index")),
                                        e.lower(in_(e, "i32")),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            p("extract", body(e, e.ret(e.eresult_ok(cve_t(e), _unit_value(e))))),
        )
    )
    # The constants: `color.red` is the index of `red` as the enumeration.
    x.append(
        e.impl_interface(
            e.v("et"),
            asp_iface(e, "field"),
            p(
                "field",
                body(
                    e,
                    e.let("vi", tm.member_index(e, in_(e, "names"), a(e, "key"))),
                    e.if_only(
                        e.not_(e.eq(e.v("vi"), e.int_of(-1))),
                        ret_m(e, ok_cve(e, retag_values(e, _index_const(e, e.v("vi")), outer(e)))),
                    ),
                    e.ret(err_cve(e, loc(e), e.cat(e.s("enum: no variant "), tm.key_str(e, a(e, "key"))))),
                ),
            ),
        )
    )


def module(e, kind):
    tg = TargetKind(kind)
    x = []
    tg.imports(e, x)
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("option", e.import_local("option", option_lib.FILES[kind])))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    x.append(e.let("unit", e.fld(e.v("lib"), "unit")))
    _objs(e, x)
    names_spec = ("tuple", "key", e.mb.types_constkey())
    parts = [
        *const_arg(e, "enum.type", a(e, "argument"), names_spec, "names"),
        e.let(
            "et_i",
            mk(
                e,
                "et",
                p("id", fresh_unique(e)),
                p("names", e.v("names")),
                p("i32", e.lower(e.v("i32"))),
                p("unit", e.lower(e.v("unit"))),
            ),
        ),
        e.let("et_t", e.mb.as_(e.v("et_i"), e.mb.eval_type())),
        # the option over the enumeration (`of_index`'s result) and its constructors
        e.let(
            "optr",
            unwrap_m(
                e,
                try_er(
                    e,
                    e.call(
                        e.lower(e.fld(e.v("option"), "types")),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("elem", e.v("et_t"))),
                    ),
                    e.lower(e.fld(e.v("option"), "types_t")),
                ),
                cve_t(e),
            ),
        ),
        count_let(e, "n"),
        count_loop(e, "n", e.v("names")),
        e.let(
            "eo_w",
            lower_wrap(e, mk(e, "eo", p("et", e.v("et_t")), p("i32", e.lower(e.v("i32"))))),
        ),
        e.let(
            "eof_w",
            lower_wrap(
                e,
                mk(
                    e,
                    "eof",
                    p("et", e.v("et_t")),
                    p("i32", e.lower(e.v("i32"))),
                    p("count", e.fld(e.v("n"), "v")),
                    p("some", e.fld(e.v("optr"), "some")),
                    p("none", e.fld(e.v("optr"), "none")),
                    p("adopt", e.v("eo_w")),
                ),
            ),
        ),
        # the constructors by name
        e.let("make", e.map_new(e.mb.types_constkey(), e.mb.types_lower_empty())),
        e.let("mi", e.rec(p("v", e.int_of(0)))),
        e.foreach(
            e.v("names"),
            "mn",
            e.seq(
                e.call_m(
                    e.v("make"),
                    "put",
                    e.tup(
                        e.v("mn"),
                        wrapper_data(
                            e,
                            lower_wrap(
                                e,
                                mk(
                                    e,
                                    "ec",
                                    p("index", e.fld(e.v("mi"), "v")),
                                    p("et", e.v("et_t")),
                                ),
                            ),
                        ),
                    ),
                ),
                e.incr(e.fld(e.v("mi"), "v")),
            ),
        ),
        const_result(e, ("type", e.v("et_t")), ("of_index", e.v("eof_w")), ("make", e.v("make"))),
    ]
    const_fn(
        e,
        x,
        "enum_b",
        "enum.type",
        body(e, *parts),
        result=(
            "rec",
            [("type", "type"), ("of_index", "wrapper"), ("make", ("keyed", "wrapper"))],
        ),
        arg=names_spec,
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("type", e.fld(e.v("enum_b"), "func")))))

    return x
