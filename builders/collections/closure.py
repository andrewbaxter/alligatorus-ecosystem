"""closure-llvm.atz: closures, as sugar over an object and a method: a heap record of
explicit captures (record-llvm.atz's machinery) behind a one-method interface (iface-llvm.atz).

`closure.callable({arg, ret})` declares the interface of callables taking `arg` and returning `ret` (one method,
`call`): `iface.declare`'s `{type, ref, mut}`. A module declares it once per signature, so every closure of that
signature is a value of the same type.

`closure.new({callable, capture: {name: type, ...}, body: stage(...)})` yields `{make}`: `make` is a constant
callable whose call `make({name: value, ...})` allocates the record (libc) holding the captures and yields
the owned callable value over it (`callable` is the owned callable type). `body` is the `call` method's body: it sees
`self`, the record as a handle whose fields are the captures (`self.name` reads and assigns the capture's place; a
capture whose type drops is held through its type's element aspect (values.atz's `elem_i`, as record-llvm.atz holds
its fields): `make` moves it in (a temporary, or a binding: the default move), `self.name` is its in-place use (an
owned type's is a mutable borrow) and the closure's destroy drops it), and `arg` (absent for a `void` argument). The
body cannot see the enclosing function's locals: a capture is a value copied (or moved) into the record. Dropping the
owned callable value runs the closure's destroy: the dropping captures' drops, then the record's `free`. A closure
without captures has no record (a null object pointer).

`closure.of({callable, fn})` yields `{make}` for a plain function `fn` (a dependency, given as its type) of type
`fn([ptr(void), arg], ret)`
(`fn([ptr(void)], ret)` for a `void` arg): `make(())` is an owned callable value over a null object pointer with a
no-op destroy; its receiver parameter is the null pointer.

`closure.callback_of(c)`, for an owned callable value `c` taken by move (a temporary: a binding is moved out,
`callback_of(b.move())`; a reference or a borrow is refused: a callback outlives the scope that lends), is the owned
callback a WebIDL callback hook takes by move as its one argument (`h(closure.callback_of(c))`, webidl-llvm.atz): an
owned value over the target tuple `(call, object, destroy)` of the reference to its `call` function (the vtable's first
entry: the pointer to that function type, `ptr(fn([ptr(void), arg], ret))`, a table index on wasm32), its object pointer
(`ptr(void)`) and the reference to its destroy (the vtable's last entry, `ptr(fn([ptr(void)], void))`). Dropping it
unhooked destroys the closure; the hook moves it into the callback's handle, whose release destroys it. The hook
checks the reference's function type against the callback's signature.
"""

from .. import target_mb as tm

from ..eco_mb import p
from ..target_mb import (
    func_dep,
    argument_fields,
    cve_has,
    a,
    bim0,
    body,
    call_result,
    const_eval_in,
    const_fn,
    const_type_arg,
    conv,
    cve_type,
    cve_value,
    err_cve,
    fn_type_of,
    graft,
    has_b,
    in_,
    is_equal,
    loc,
    lookup,
    lookup_v,
    ok_cve,
    ret_m,
    staged_in,
    ty,
    ty_desc,
    up,
    xx,
)
from . import iface, record
from .record import BODY_MOD, alloc

FILE = "closure-llvm.atz"


def _cctor(e, x, tg):
    """The callable constructor types: `cctor_make` (the record, then the pair of its pointer and the vtable's
    address, as the callable type `raw`) and `cctor_of` (the pair over a null pointer).
    """

    def pair():
        return e.mb.as_(
            e.mb.as_(
                e.tup(
                    e.mb.as_(e.v("__p"), e.lower(in_(e, "pv"))),
                    e.mb.as_(e.call(e.lower(in_(e, "vt")), e.tup()), e.lower(in_(e, "pvt"))),
                ),
                e.lower(in_(e, "pt")),
            ),
            e.lower(in_(e, "raw")),
        )

    make = [
        *call_result(
            e,
            staged_in(
                e,
                e.mb.labeled(
                    "m",
                    e.seq(
                        e.let("__p", alloc(e, tg, e.lower(in_(e, "size")))),
                        e.call(
                            e.lower(in_(e, "store")),
                            e.tup(e.v("__p"), graft(e, a(e, "argument"))),
                        ),
                        e.mb.return_to("m", pair()),
                    ),
                ),
            ),
        )
    ]
    of = [
        *call_result(
            e,
            staged_in(
                e,
                e.mb.labeled("m", e.seq(e.let("__p", tg.null(e, BODY_MOD)), e.mb.return_to("m", pair()))),
            ),
        )
    ]
    # `vt` (the vtable segment dependency) and `store` (the layout's constructor) are lowering wrappers.
    extra = [
        ("raw", ty(e)),
        ("vt", e.mb.eval_value()),
        ("pvt", ty(e)),
        ("pt", ty(e)),
        ("store", e.mb.eval_value()),
    ]
    record.ctor_type(e, x, "cctor_make", "closure constructor make", make, extra)
    record.ctor_type(e, x, "cctor_of", "closure constructor of", of, extra)


CALLABLE_TYPES = ["ct0", "raw", "margt", "mret", "pt"]


def _callable_lets(e):
    """Host statements binding the target types the constructors take and the owned and interface aspects
    (`owned_m`, `it_m`) `_callable_part` reads."""
    return [
        *record.host_lets(e),
        e.let("pvt", e.lower(e.v("pvt"))),
        e.let("owned_m", e.lower(e.fld(e.v("destructor"), "owned_m"))),
        e.let("it_m", e.lower(e.fld(e.v("iface"), "it_m"))),
    ]


def _callable_part(e, label, c):
    """The statement binding `cl_o` to an option (none when it failed, its errors added to the expr_err list `c`) of
    the record of `CALLABLE_TYPES`: `ct0` (the argument's `callable`, the owned callable type), `raw` (its callable
    interface type), the method's `margt` and `mret`, and `pt`."""

    def stmts(fail):
        return [
            *const_type_arg(
                e, label, tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("callable")), fail), "ct0", fail
            ),
            e.if_only(
                e.not_(has_b(e, xx(e), e.v("ct0"), e.v("owned_m"))),
                fail(e.cat(e.s(label + ": callable must be the owned callable type, not "), ty_desc(e, e.v("ct0")))),
            ),
            e.let(
                "raw",
                bim0(
                    e,
                    e.v("owned_m"),
                    "under",
                    e.fld(lookup(e, xx(e), e.v("ct0"), e.v("owned_m")), "value"),
                ),
            ),
            e.if_only(
                e.not_(has_b(e, xx(e), e.v("raw"), e.v("it_m"))),
                fail(e.cat(e.s(label + ": callable is not an interface: "), ty_desc(e, e.v("raw")))),
            ),
            e.let(
                "methods",
                bim0(e, e.v("it_m"), "methods", lookup_v(e, xx(e), e.v("raw"), e.v("it_m"))),
            ),
            e.let("n", e.rec(p("v", e.int_of(0)))),
            e.foreach(e.v("methods"), "_", e.incr(e.fld(e.v("n"), "v"))),
            e.if_only(
                e.not_(e.eq(e.fld(e.v("n"), "v"), e.int_of(1))),
                fail(label + ": callable must have exactly one method, call"),
            ),
            e.let("m", e.call_m(e.v("methods"), "get", e.int_of(0))),
            e.if_only(
                e.not_(tm.key_eq(e, e.call_m(e.v("m"), "key", e.tup()), "call")),
                fail(label + ": callable's method must be call"),
            ),
            e.let(
                "cl",
                e.rec(
                    p("ct0", e.v("ct0")),
                    p("raw", e.v("raw")),
                    p("margt", e.call_m(e.v("m"), "arg", e.tup())),
                    p("mret", e.call_m(e.v("m"), "ret", e.tup())),
                    p("pt", bim0(e, e.v("it_m"), "pt", lookup_v(e, xx(e), e.v("raw"), e.v("it_m")))),
                ),
            ),
        ]

    return tm.part_opt(e, c, "cl", e.rec(*[p(n, ty(e)) for n in CALLABLE_TYPES]), stmts)


def _callable_bind(e):
    """Host statements after `_callable_part` passed: `CALLABLE_TYPES` bound, `cown` (the callable's adopting type)
    and `noarg`."""
    return [
        *[e.let(n, e.fld(e.fld(e.v("cl_o"), "value"), n)) for n in CALLABLE_TYPES],
        e.let("cown", e.call(e.lower(e.fld(e.v("destructor"), "adopt")), e.v("ct0"))),
        e.let("noarg", is_equal(e, xx(e), e.v("margt"), e.lower(e.v("void")))),
    ]


def _ctor_out(e, ctor, call_dep, destroy_dep):
    """Host expression: the owning constructor type (destructor.owning_of over the callable's adopting type) of the
    constructor `ctor` (`make` or `of`) over the vtable of the two dependency types (the call first, the destroy last)
    and the host's record and callable types."""
    keys = [e.call(e.lower(e.fld(e.v("lib"), "dep_key")), e.rec(p("dep", d))) for d in [call_dep, destroy_dep]]
    vt = iface.vtable(e, "closure_vtable", e.v("pv"), e.list_new(e.lower(e.fld(e.v("lib"), "fnkey_t")), *keys))
    # The constructor as host code holds it: its lowering wrapper.
    inner = tm.lower_wrap(
        e,
        e.call(
            e.lower(e.fld(e.v("cctor_" + ctor), "new")),
            e.rec(
                p("size", e.v("size")),
                p("rt", e.v("rtt")),
                *[p(f, e.v(f)) for f in ["pv", "pvt", "raw", "pt", "store"]],
                p("vt", vt),
            ),
        ),
    )
    return e.call(
        e.lower(e.fld(e.v("destructor"), "owning_of")),
        e.rec(p("own", e.v("cown")), p("new", inner)),
    )


def _destroy_dep(e, name, body_expr):
    """Host expression: the destroy dependency over the record handle type `rtt` running the staged body
    `body_expr` (a `types.expr` host value)."""
    return func_dep(
        e,
        e.lower(e.fld(e.v("lib"), "h_func_dep")),
        e.s(name),
        ["self"],
        fn_type_of(e, e.lower(e.v("lib")), [e.v("rtt")], e.lower(e.v("void"))),
        body_expr,
    )


def _layout_macro(e, label, fields_expr, fail):
    """Host statements laying out the captures' record `fields_expr` (a staged record of types) as the struct
    `llvm.record(fields)` through `record.over` (record-llvm.atz), its errors leaving by `fail`: bind `lay_raw` (the
    handle type), `lay_store` (the store constructor) and `lay_destroy` (the record's staged destroy body)."""
    return [
        e.let(
            "lay_cv",
            tm.unwrap_or(
                e,
                tm.macro_result(
                    e,
                    e.fld(e.v("record"), "over"),
                    e.call(up(e, e.fld(e.v("lib"), "record"), BODY_MOD), fields_expr),
                ),
                fail,
            ),
        ),
        *tm.macro_fields(e, label, "lay", ["raw"], ["store", "destroy"], fail),
    ]


def _layout_rest(e):
    """Host statements over `_layout_macro`'s bindings: `rtt` (the handle type), `size`, `store` and `destroy_body`
    (a `types.expr`)."""
    return [
        e.let("rtt", e.v("lay_raw")),
        e.let("store", e.v("lay_store")),
        e.let("rt_m", e.lower(e.v("handle_m"))),
        e.let(
            "size",
            bim0(e, e.v("rt_m"), "size", lookup_v(e, xx(e), e.v("rtt"), e.v("rt_m"))),
        ),
        e.let("destroy_body", e.call(e.eval_builtin("expr_cell"), e.v("lay_destroy"))),
    ]


def _callable(e, x):
    """`closure.callable`: `iface.declare` of the one method `call`."""
    parts = []
    parts += argument_fields(e, "closure.callable", "fields")
    # the argument and result types: the errors of both together
    parts.append(tm.gather_let(e, "__cc"))
    for name, bind in [("arg", "argt"), ("ret", "rett")]:
        parts.append(
            tm.part_opt(
                e,
                "__cc",
                bind,
                ty(e),
                lambda fail, name=name, bind=bind: const_type_arg(
                    e,
                    "closure.callable",
                    tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s(name)), fail),
                    bind,
                    fail,
                ),
            )
        )
    parts.append(tm.fail_gathered(e, "__cc", tm.fail_ret(e)))
    parts += [tm.part_value(e, "argt"), tm.part_value(e, "rett")]
    parts.append(
        e.ret(
            const_eval_in(
                e,
                xx(e),
                loc(e),
                e.stage(
                    e.call(
                        up(e, e.fld(e.v("iface"), "declare"), BODY_MOD),
                        e.rec(
                            p(
                                "methods",
                                e.rec(
                                    p(
                                        "call",
                                        e.rec(
                                            p("arg", e.lower(e.v("argt"))),
                                            p("ret", e.lower(e.v("rett"))),
                                            p("self", e.s("mut")),
                                        ),
                                    )
                                ),
                            )
                        ),
                    )
                ),
            )
        )
    )
    const_fn(
        e,
        x,
        "callable_b",
        "closure.callable",
        body(e, *parts),
        result=tm.owner_result(),
        arg=("rec", [("arg", "type"), ("ret", "type")]),
    )


def _new(e, x):
    """`closure.new`: the captures' record, the destroy dependency, and (in the staged result, where the body's
    stage is a value) the call dependency over the body, the vtable and the `make` constructor.
    """
    parts = []
    parts += argument_fields(e, "closure.new", "fields")
    parts += _callable_lets(e)
    # the callable, the captures' layout and the body: the errors of all of them together
    parts.append(tm.gather_let(e, "__nc"))
    parts.append(_callable_part(e, "closure.new", "__nc"))
    lay_t = e.rec(p("raw", ty(e)), p("store", e.mb.eval_value()), p("destroy", e.mb.eval_value()))
    parts.append(
        tm.part_opt(
            e,
            "__nc",
            "lay",
            lay_t,
            lambda fail: [
                e.let("capcv", tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("capture")), fail)),
                *_layout_macro(e, "closure.new", graft(e, e.v("capcv")), fail),
                e.let("lay", e.rec(*[p(f, e.v("lay_" + f)) for f in ["raw", "store", "destroy"]])),
            ],
        )
    )
    parts.append(
        tm.part_opt(
            e,
            "__nc",
            "bodycv",
            tm.cve_t(e),
            lambda fail: [
                e.let("bodycv", tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("body")), fail)),
                e.if_only(
                    e.not_(tm.type_can_cast_from(e, xx(e), loc(e), e.mb.types_expr(), cve_type(e, e.v("bodycv")))),
                    fail("closure.new: body must be a staged body"),
                ),
            ],
        )
    )
    parts.append(tm.fail_gathered(e, "__nc", tm.fail_ret(e)))
    parts += _callable_bind(e)
    parts += [e.let("lay_" + f, e.fld(e.fld(e.v("lay_o"), "value"), f)) for f in ["raw", "store", "destroy"]]
    parts += _layout_rest(e)
    parts.append(tm.part_value(e, "bodycv"))
    parts.append(
        e.let(
            "call_t",
            e.if_else(
                e.v("noarg"),
                fn_type_of(e, e.lower(e.v("lib")), [e.v("rtt")], e.v("mret")),
                fn_type_of(e, e.lower(e.v("lib")), [e.v("rtt"), e.v("margt")], e.v("mret")),
            ),
        )
    )
    parts.append(e.let("destroy", _destroy_dep(e, "closure_destroy", e.v("destroy_body"))))
    parts.append(
        e.let(
            "__cd",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.rec(
                    p("name", e.s("closure_call")),
                    p(
                        "params",
                        e.if_else(
                            e.v("noarg"),
                            e.list_new(e.mb.types_string(), e.s("self")),
                            e.list_new(e.mb.types_string(), e.s("self"), e.s("arg")),
                        ),
                    ),
                    p("ty", e.v("call_t")),
                    p(
                        "body",
                        e.call(e.eval_builtin("expr_cell"), cve_value(e, e.v("bodycv"))),
                    ),
                ),
            ),
        )
    )
    parts.append(tm.const_result(e, ("make", _ctor_out(e, "make", e.v("__cd"), e.v("destroy")))))
    const_fn(
        e,
        x,
        "new_b",
        "closure.new",
        body(e, *parts),
        result=("rec", [("make", "wrapper")]),
        arg=(
            "rec",
            [("callable", "type"), ("capture", ("keyed", "type")), ("body", "expr")],
        ),
    )


def _of(e, x):
    """`closure.of`: a vtable over the plain function (checked against the callable's signature) and a no-op
    destroy; `make(())` yields the value."""
    parts = []
    parts += argument_fields(e, "closure.of", "fields")
    parts += _callable_lets(e)
    # the callable and the function: the errors of both together
    parts.append(tm.gather_let(e, "__oc"))
    parts.append(_callable_part(e, "closure.of", "__oc"))
    parts.append(
        tm.part_opt(
            e,
            "__oc",
            "fnt",
            e.mb.eval_value(),
            lambda fail: [
                e.let("fncv", tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("fn")), fail)),
                *tm.const_arg(e, "closure.of", e.v("fncv"), "wrapper", "fnt", fail=fail),
            ],
        )
    )
    parts.append(tm.fail_gathered(e, "__oc", tm.fail_ret(e)))
    parts += _callable_bind(e)
    parts.append(tm.part_value(e, "fnt"))
    parts.append(
        e.let(
            "fkey",
            e.call(e.lower(e.fld(e.v("lib"), "dep_key")), e.rec(p("dep", e.v("fnt")))),
        )
    )
    parts.append(
        e.let(
            "ffn",
            e.call(
                e.lower(e.fld(e.v("lib"), "key_fn")),
                e.rec(p("xx", xx(e)), p("key", e.v("fkey"))),
            ),
        )
    )
    parts.append(
        e.let(
            "expected",
            e.if_else(
                e.v("noarg"),
                fn_type_of(e, e.lower(e.v("lib")), [e.v("pv")], e.v("mret")),
                fn_type_of(e, e.lower(e.v("lib")), [e.v("pv"), e.v("margt")], e.v("mret")),
            ),
        )
    )
    parts.append(
        e.if_only(
            e.not_(is_equal(e, xx(e), e.v("ffn"), e.v("expected"))),
            ret_m(
                e,
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s("closure.of: fn has type "),
                        ty_desc(e, e.v("ffn")),
                        e.s(", not "),
                        ty_desc(e, e.v("expected")),
                    ),
                ),
            ),
        )
    )
    # the static function's record type: no fields, no storage
    parts += _layout_macro(e, "closure.of", e.rec(), tm.fail_ret(e))
    parts += _layout_rest(e)
    parts.append(
        e.let(
            "noop_t",
            fn_type_of(e, e.lower(e.v("lib")), [e.v("pv")], e.lower(e.v("void"))),
        )
    )
    parts.append(
        e.let(
            "__dd",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.rec(
                    p("name", e.s("closure_noop")),
                    p("params", e.list_new(e.mb.types_string(), e.s("v"))),
                    p("ty", e.v("noop_t")),
                    p("body", e.stage(e.seq())),
                ),
            ),
        )
    )
    parts.append(tm.const_result(e, ("make", _ctor_out(e, "of", e.v("fnt"), e.v("__dd")))))
    const_fn(
        e,
        x,
        "of_b",
        "closure.of",
        body(e, *parts),
        result=("rec", [("make", "wrapper")]),
        arg=("rec", [("callable", "type"), ("fn", "wrapper")]),
    )


def _callback_of(e, x):
    """`closure.callback_of`: the owned callable temporary taken by move (its pair), as the owned
    callback over the triple of the reference to its `call` function (its vtable's first entry, a retag of the
    function pointer to the pointer to the call's function type), its object pointer and the reference to its destroy
    (the vtable's last entry); dropping it destroys the object."""
    parts = []
    parts.append(e.let("argv", a(e, "argument")))
    parts.append(
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "closure.callback_of: argument has no value")),
        )
    )
    parts.append(e.let("ct0", cve_type(e, e.v("argv"))))
    parts.append(e.let("it_m", e.lower(e.fld(e.v("iface"), "it_m"))))
    parts.append(e.let("owned_m", e.lower(e.fld(e.v("destructor"), "owned_m"))))

    def not_callable():
        return ret_m(
            e,
            err_cve(
                e,
                loc(e),
                e.cat(e.s("closure.callback_of: not an owned callable: "), ty_desc(e, e.v("ct0"))),
            ),
        )

    parts.append(e.if_only(e.not_(has_b(e, xx(e), e.v("ct0"), e.v("owned_m"))), not_callable()))
    # the callable's interface type: what the owned value is over
    parts.append(
        e.let("raw", bim0(e, e.v("owned_m"), "under", lookup_v(e, xx(e), e.v("ct0"), e.v("owned_m")))),
    )
    parts.append(e.if_only(e.not_(has_b(e, xx(e), e.v("raw"), e.v("it_m"))), not_callable()))
    for name in ["pt", "pv", "methods"]:
        parts.append(e.let(name, bim0(e, e.v("it_m"), name, lookup_v(e, xx(e), e.v("raw"), e.v("it_m")))))
    parts.append(e.let("m", e.call_m(e.v("methods"), "get", e.int_of(0))))
    parts.append(e.let("margt", e.call_m(e.v("m"), "arg", e.tup())))
    parts.append(e.let("mret", e.call_m(e.v("m"), "ret", e.tup())))
    parts.append(
        e.let(
            "call_t",
            e.if_else(
                is_equal(e, xx(e), e.v("margt"), e.lower(e.v("void"))),
                fn_type_of(e, e.lower(e.v("lib")), [e.v("pv")], e.v("mret")),
                fn_type_of(e, e.lower(e.v("lib")), [e.v("pv"), e.v("margt")], e.v("mret")),
            ),
        )
    )
    parts.append(e.let("fr_t", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("call_t"))))
    parts.append(e.let("dfn_t", fn_type_of(e, e.lower(e.v("lib")), [e.v("pv")], e.lower(e.v("void")))))
    parts.append(e.let("dr_t", e.call(e.lower(e.fld(e.v("lib"), "h_ptr")), e.v("dfn_t"))))
    parts.append(
        e.let(
            "trip_t",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_tuple")),
                e.list_new(e.mb.eval_type(), e.v("fr_t"), e.v("pv"), e.v("dr_t")),
            ),
        )
    )

    def cast(name, value, to):
        return conv(e, up(e, e.fld(e.v("lib"), name), BODY_MOD), value, to)

    # the owned callback: its destroy calls the closure's destroy on the object
    parts.append(
        e.let(
            "cbo",
            e.call(
                e.lower(e.fld(e.v("destructor"), "owned_of")),
                e.rec(
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("elems", e.list_new(ty(e))),
                    p("under", e.v("trip_t")),
                    p(
                        "destroy",
                        e.stage(
                            e.call(
                                cast(
                                    "ptr_to_fn",
                                    cast("ptr_cast", e.mb.field(e.v("self"), e.n(2)), e.lower(e.v("pv"))),
                                    e.lower(e.v("dfn_t")),
                                ),
                                e.mb.field(e.v("self"), e.n(1)),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    # the destroy's vtable entry: after the methods'
    parts.append(tm.count_let(e, "nm"))
    parts.append(tm.count_loop(e, "nm", e.v("methods")))
    parts.append(
        e.ret(
            ok_cve(
                e,
                staged_in(
                    e,
                    e.mb.labeled(
                        "c",
                        e.seq(
                            e.let("__o", graft(e, e.v("argv"))),
                            e.let(
                                "__s",
                                e.mb.as_(
                                    tm.sys_forget(
                                        e,
                                        e.v("__o"),
                                        up(e, e.fld(e.v("destructor"), "forget_key"), BODY_MOD),
                                    ),
                                    e.lower(e.v("pt")),
                                ),
                            ),
                            e.mb.return_to(
                                "c",
                                e.mb.as_(
                                    e.mb.as_(
                                        e.tup(
                                            cast(
                                                "ptr_cast",
                                                tm.ptr_at(e, e.mb.field(e.v("__s"), e.n(1)), e.n(0)),
                                                e.lower(e.v("fr_t")),
                                            ),
                                            e.mb.field(e.v("__s"), e.n(0)),
                                            cast(
                                                "ptr_cast",
                                                tm.ptr_at(
                                                    e, e.mb.field(e.v("__s"), e.n(1)), e.lower(e.fld(e.v("nm"), "v"))
                                                ),
                                                e.lower(e.v("dr_t")),
                                            ),
                                        ),
                                        e.lower(e.v("trip_t")),
                                    ),
                                    e.lower(e.fld(e.v("cbo"), "own")),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        )
    )
    const_fn(e, x, "callback_of_b", "closure.callback_of", body(e, *parts))


def module(e):
    tg = tm.TargetLlvm()
    x = []
    record.module_lets(e, x, tg)
    x.append(e.let("iface", e.import_local("iface", iface.FILE)))
    x.append(e.let("record", e.import_local("record", record.FILE)))
    x.append(e.let("handle_m", e.fld(e.v("record"), "handle_m")))
    x.append(e.let("pvt", iface.vtable_ptr_t(e)))
    x.append(e.let("pt", e.call(e.fld(e.v("lib"), "tuple"), e.tup(e.v("pv"), e.v("pvt")))))
    _cctor(e, x, tg)
    _callable(e, x)
    _new(e, x)
    _of(e, x)
    _callback_of(e, x)
    x.append(e.finish(e.v("d")))
    names = ["callable", "new", "of", "callback_of"]
    x.append(e.ret(e.rec(*[p(n, e.fld(e.v(n + "_b"), "func")) for n in names])))

    return x
