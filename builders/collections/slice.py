"""slice-wasm.atz / slice-llvm.atz: bounds-checked views over a run of elements, one module per target from this
builder.

`slice.type(elem)` yields `{type, idx, of}` for a constant element type `elem` (which must have values.atz's `size`
aspect). A slice is the target's tuple `(ptr(elem), i32)` (the data pointer and the length) viewed as its own type,
so it binds, is assigned, passed and returned exactly like that tuple; `(ptr, len) as of` makes one (`of` is the
constructing type; the cast's result is the slice type), and nothing else does: a pair never coerces into a slice.
On a slice value:
`len` and `data` are its parts (places; `data`'s places are plain places of the element type, so reading an element
that drops through it is the unsafe path); `at(i)` is the element's in-place use (through its type's element aspect,
values.atz's `elem_i`: an owned type's is a mutable borrow); `sub((from, to))` is the sub-slice. Both trap
(wasm `unreachable`, llvm `llvm.trap`) when the index or range is out of bounds, through the `slice_idx` and
`slice_range` dependencies (`func_dep`), which a module gets when its code first uses them; `idx` is the
`slice_idx` dependency's callable type, for other bounds-checked element access (vec's `at`). A slice never owns its
elements.
"""

from .. import target_mb as tm

from ..core import values
from ..eco_mb import p
from ..target_mb import (
    TargetKind,
    tuple_elements,
    a,
    acc,
    and_b,
    body,
    cast_to_panic,
    cast_value,
    const_eval_in,
    const_fn,
    const_type_arg,
    cve_has,
    def_iface,
    def_obj,
    err_cve,
    graft,
    handle_methods,
    handle_type,
    has,
    in_,
    int_t,
    is_equal,
    loc,
    mk,
    no_cast_to,
    ok_cve,
    ret_m,
    retag_values,
    self_type,
    staged_in,
    t,
    ty,
    ty_desc,
    type_can_cast_from,
    unwrap_cve_m,
    xx,
)
from .vec import size_of

WASM = "wasm"
LLVM = "llvm"

FILES = {WASM: "slice-wasm.atz", LLVM: "slice-llvm.atz"}

METHODS = ["at", "sub"]
# What a slice type carries: the element, pointer, i32 and tuple types, the two checking dependencies (callable
# types) and the element size.
BASE = ["elem", "pelem", "i32", "pt", "idx", "range", "elem_size"]

# Stage depths, as in vec.py: dependency bodies are staged in the const function's host body, two below the module;
# the setup staged in the caller's context also sits two below the module.
BODY_MOD = 2


def _arg(e, i):
    return e.call_m(e.v("args"), "get", e.int_of(i))


def _idx_body(e, tg):
    """slice_idx(i, len) -> i32: `i` when 0 <= i < len, else a trap."""
    d = BODY_MOD
    return e.seq(
        e.if_only(e.mb.operator_lt(e.v("i"), e.n(0)), tg.trap(e, d)),
        e.if_only(e.mb.operator_ge(e.v("i"), e.v("len")), tg.trap(e, d)),
        e.ret(e.v("i")),
    )


def _range_body(e, tg):
    """slice_range(from, to, len) -> i32: `to - from` when 0 <= from <= to <= len, else a trap."""
    d = BODY_MOD
    return e.seq(
        e.if_only(e.mb.operator_lt(e.v("from"), e.n(0)), tg.trap(e, d)),
        e.if_only(e.mb.operator_lt(e.v("to"), e.v("from")), tg.trap(e, d)),
        e.if_only(e.mb.operator_gt(e.v("to"), e.v("len")), tg.trap(e, d)),
        e.ret(e.mb.operator_sub(e.v("to"), e.v("from"))),
    )


def _deps(e, tg, out):
    """In the const function's host body: the checking dependencies (constants from here on)."""
    for fn, fn_t, params, fbody in [
        ("idx", "idx_t", ("i", "len"), _idx_body(e, tg)),
        ("range", "range_t", ("from", "to", "len"), _range_body(e, tg)),
    ]:
        out.append(
            e.let(
                fn,
                e.call(
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.rec(
                        p("name", e.s("slice_" + fn)),
                        p(
                            "params",
                            e.list_new(e.mb.types_string(), *[e.s(pn) for pn in params]),
                        ),
                        p("ty", e.lower(e.v(fn_t))),
                        p("body", e.stage(fbody)),
                    ),
                ),
            )
        )


def _setup(e):
    """Staged in the caller's context: the slice type for `elem` over the lowered dependencies and types."""
    out = []
    for name in BASE:
        out.append(e.let(name, e.lower(e.v(name))))
    out.append(
        e.ret(
            e.rec(
                p("type", e.lower(e.v("sl_t"))),
                p("idx", e.v("idx")),
                p("of", e.lower(e.v("of_t"))),
            )
        )
    )
    return e.mb.seq(out)


def _objs(e, x, tg):
    # `idx` and `range` are dependencies: their lowering wrappers.
    fields = [
        p(
            f,
            (int_t(e) if f == "elem_size" else e.mb.eval_value() if f in ("idx", "range") else ty(e)),
        )
        for f in BASE
    ]

    # The parts: places over the receiver cast to the tuple (a handle casts to its representation).
    places = {
        "data": lambda self_as: e.mb.field(self_as("pt"), e.n(0)),
        "len": lambda self_as: e.mb.field(self_as("pt"), e.n(1)),
    }
    handle_type(
        e,
        x,
        "sl",
        "sl_m",
        "slice",
        fields,
        places,
        METHODS,
        under="pt",
        from_under=False,
        desc_expr=e.cat(e.s("slice("), ty_desc(e, in_(e, "elem")), e.s(")")),
        identity="elem",
    )
    # `of`: the constructing type, the one way to make a slice from a (pointer, length) pair: casting the pair to it
    # yields the slice (the cast's result has the slice type, not `of`).
    def_iface(e, x, "slof_m", p("sl", ty(e)))
    def_obj(e, x, "slof", "slice constructor", e.rec(p("sl", ty(e))))
    x.append(e.impl_interface(e.v("slof"), t(e, "slof_m"), p("sl", in_(e, "sl"))))
    self_type(
        e,
        x,
        "slof",
        e.cat(e.s("constructor of "), ty_desc(e, in_(e, "sl"))),
        e.mb.if_of([], e.opt_none(e.mb.types_aspect())),
        body(
            e,
            e.ret(
                type_can_cast_from(
                    e,
                    xx(e),
                    loc(e),
                    acc(e, xx(e), in_(e, "sl"), "sl_m", "pt"),
                    a(e, "source_type"),
                )
            ),
        ),
        body(
            e,
            e.if_only(
                e.not_(cve_has(e, a(e, "cv"))),
                ret_m(e, err_cve(e, loc(e), "slice.of: the pair is missing")),
            ),
            e.let("pt", acc(e, xx(e), in_(e, "sl"), "sl_m", "pt")),
            e.let(
                "tv",
                unwrap_cve_m(e, cast_value(e, xx(e), loc(e), e.v("pt"), a(e, "cv"))),
            ),
            e.ret(ok_cve(e, retag_values(e, e.v("tv"), in_(e, "sl")))),
        ),
        no_cast_to(e),
        cast_to_panic(e),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "slof_m"),
                    is_equal(
                        e,
                        xx(e),
                        in_(e, "sl"),
                        acc(e, xx(e), a(e, "other"), "slof_m", "sl"),
                    ),
                )
            ),
        ),
    )

    def tv():
        return graft(e, e.v("tv"))

    def data():
        return e.mb.as_(e.mb.field(tv(), e.n(0)), e.lower(e.v("pelem")))

    def length():
        return e.mb.field(tv(), e.n(1))

    def method_body(kind):
        if kind == "at":
            # the element's place, used through its type's element aspect (host: the code value itself)
            return unwrap_cve_m(
                e,
                e.call(
                    e.lower(e.fld(e.v("values"), "elem_use_fn")),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p(
                            "cv",
                            staged_in(
                                e,
                                tm.ptr_at(
                                    e,
                                    data(),
                                    e.call(e.lower(e.v("idx")), e.tup(graft(e, a(e, "argument")), length())),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        if kind == "sub":
            # sub((from, to)): the arguments run once each; the range check traps before the pointer moves.
            return e.mb.labeled(
                "sub",
                e.seq(
                    e.let("from", graft(e, _arg(e, 0))),
                    e.let("to", graft(e, _arg(e, 1))),
                    e.let(
                        "n",
                        e.call(
                            e.lower(e.v("range")),
                            e.tup(e.v("from"), e.v("to"), length()),
                        ),
                    ),
                    e.mb.return_to(
                        "sub",
                        e.mb.as_(
                            e.tup(
                                tg.elem_ptr(e, data(), e.v("from"), e.lower(e.v("pelem"))),
                                e.v("n"),
                            ),
                            e.lower(e.v("slof_t")),
                        ),
                    ),
                ),
            )
        raise AssertionError(kind)

    handle_methods(
        e,
        x,
        "sl",
        "sl_m",
        fields,
        METHODS,
        method_body,
        host=("at",),
        prelude=lambda: [
            e.let("tv", retag_values(e, e.v("recv"), e.v("pt"))),
            e.let("slof_t", e.mb.as_(mk(e, "slof", p("sl", in_(e, "ht"))), ty(e))),
            e.let("ptr_cast", e.lower(e.fld(e.v("lib"), "ptr_cast"))),
        ],
        method_prelude={
            "sub": tuple_elements(
                e,
                "slice.sub: argument must be a tuple of 2 values",
                a(e, "argument"),
                "args",
                2,
            )
        },
    )


def module(e, kind):
    tg = TargetKind(kind)
    x = []
    tg.imports(e, x)
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    for name, count in [("idx_t", 2), ("range_t", 3)]:
        x.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("lib"), "fn"),
                    e.rec(
                        p("params", e.tup(*[e.v("i32") for _ in range(count)])),
                        p("ret", e.v("i32")),
                    ),
                ),
            )
        )
    _objs(e, x, tg)
    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "slice.type: argument has no value")),
        ),
        *const_type_arg(e, "slice.type", e.v("argv"), "elem"),
        *size_of(e, "slice.type", e.v("elem"), "elem_size"),
    ]
    _deps(e, tg, parts)
    parts.append(e.let("i32", e.lower(e.v("i32"))))
    parts.append(e.let("pelem", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("elem"))))
    parts.append(
        e.let(
            "pt",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_tuple")),
                e.list_new(e.mb.eval_type(), e.v("pelem"), e.v("i32")),
            ),
        )
    )
    # The slice type and its constructor's function value, made here (constants) for the setup to lower.
    parts.append(
        e.let(
            "sl_t",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("sl"), "new")),
                    e.rec(*[p(f, e.v(f)) for f in BASE]),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    parts.append(
        e.let(
            "of_t",
            e.mb.as_(
                e.call(e.lower(e.fld(e.v("slof"), "new")), e.rec(p("sl", e.v("sl_t")))),
                e.mb.eval_type(),
            ),
        )
    )
    parts.append(
        e.ret(
            e.eresult_ok(
                e.mb.types_cve(),
                unwrap_cve_m(e, const_eval_in(e, xx(e), loc(e), e.stage(_setup(e)))),
            )
        )
    )
    const_fn(
        e,
        x,
        "slice_b",
        "slice.type",
        body(e, *parts),
        result=("rec", [("type", "type"), ("idx", "wrapper"), ("of", "type")]),
        arg="type",
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("type", e.fld(e.v("slice_b"), "func")))))

    return x
