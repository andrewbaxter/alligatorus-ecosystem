"""iface-tagged-wasm.atz / iface-tagged-llvm.atz: an interface over a closed set of implementations, called through
the interface (`S.m((x))`), its value holding the implementation's value itself; one module per target from this
builder.

`iface.declare({methods: {m: ret, ...}, impls: {A: {self, methods: {m: f, ...}}, ...}})` declares the interface's
methods (each without arguments, `ret` its result type) and every implementation at once: `self` the
implementation's type (a struct, or any type with a zero, values.atz's `zero_i`, that doesn't drop; two
implementations' types must differ) and one function per method (a function dependency of type `fn([self], ret)`).
It yields `{type, methods}`: `type` the interface type, and `methods` a map from each name to its method reference,
`methods.get("m")((x))` calling `m` on `x` (the flat method-reference shape: the receiver alone in a tuple).

An interface value is the target's tuple `(i32, s1, ..., sn)` (the tag: the implementation's index in the declared
order; then one component per implementation, holding its value when it is the one held and the component type's
zero otherwise) viewed as the interface type: it binds, is assigned, passed and returned exactly like that tuple, but
exposes no components. A value of an implementation's type converts to the interface (`a as S`, or where an `S` is
expected); nothing else does, and an interface value converts to nothing. A method reference converts its receiver
to the interface and calls the method's dispatch function (a dependency of the caller's module, one per method),
which compares the tag with each implementation's index in turn and returns that implementation's function on its
component.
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
    body,
    bool_t,
    call_result,
    callable_type,
    cast_value,
    const_arg,
    const_fn,
    const_result,
    count_let,
    count_loop,
    cve_type,
    def_empty_binding,
    def_iface,
    def_obj,
    err_cve,
    fail_ret,
    fn_type_of,
    fresh_unique,
    graft,
    has,
    has_b,
    ident_of,
    in_,
    is_equal,
    loc,
    lower_wrap,
    lv,
    mk,
    no_cast_to,
    ok_cve,
    outer,
    ret_m,
    retag_values,
    self_type,
    staged_in,
    t,
    tuple_elements,
    ty,
    ty_desc,
    type_aspect,
    unique_t,
    unwrap_cve_m,
    wrapper_data,
    xx,
)

WASM = "wasm"
LLVM = "llvm"

FILES = {WASM: "iface-tagged-wasm.atz", LLVM: "iface-tagged-llvm.atz"}

# What an interface type carries: its identity, the implementations' names and types (in the declared order), i32
# (the tag) and the tuple type the interface is a view of.
TYPE_FIELDS = [
    ("id", unique_t),
    ("names", lambda e: e.list_type(e.mb.types_constkey())),
    ("selves", lambda e: e.list_type(ty(e))),
    ("i32", ty),
    ("pt", ty),
]

DECLARE_SPEC = (
    "rec",
    [
        ("methods", ("keyed", "type")),
        (
            "impls",
            ("keyed", ("rec", [("self", "type"), ("methods", ("keyed", "wrapper"))])),
        ),
    ],
)


def _variant(e):
    """Host statements of the interface type's `cast_from` for the value `cv` of the implementation at `i.v`: the
    tuple with the tag and the value in the implementation's component, zeros elsewhere, viewed as the interface.
    """
    zero_i = e.lower(e.fld(e.v("values"), "zero_i"))
    return [
        e.let("cells", e.list_new(e.mb.types_expr())),
        e.push(
            e.v("cells"),
            e.stage(e.mb.as_(e.lower(e.fld(e.v("i"), "v")), e.lower(in_(e, "i32")))),
        ),
        e.let("j", e.rec(p("v", e.int_of(0)))),
        # every other implementation's zero is made before any failure leaves: the errors of all of them are the
        # cast's
        *tm.parts_each(
            e,
            fail_ret(e),
            "vz",
            lambda part: e.foreach(
                in_(e, "selves"),
                "__t",
                e.seq(
                    part.block(
                        e.let(
                            "part",
                            e.if_else(
                                e.eq(e.fld(e.v("j"), "v"), e.fld(e.v("i"), "v")),
                                a(e, "cv"),
                                tm.unwrap_or(
                                    e,
                                    tm.bim(
                                        e,
                                        zero_i,
                                        "zero",
                                        e.fld(tm.lookup(e, xx(e), e.v("__t"), zero_i), "value"),
                                        e.rec(p("xx", xx(e)), p("loc", loc(e))),
                                    ),
                                    part.fail,
                                ),
                            ),
                        ),
                        e.push(e.v("cells"), e.stage(graft(e, e.v("part")))),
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
            unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "pt"), e.v("tup"))),
        ),
        ret_m(e, ok_cve(e, retag_values(e, e.v("pv"), outer(e)))),
    ]


def _objs(e, x):
    fields = [p(f, ft(e)) for f, ft in TYPE_FIELDS]
    def_iface(e, x, "itt_m", *fields)
    def_obj(e, x, "itt", "interface type", e.rec(*fields))
    def_empty_binding(e, x, "iebinding", "interface method binding")

    # ---- the method reference `im` (the interface type, the method's name, its dispatch function): a call
    # converts the receiver to the interface and calls the dispatch function on the tuple the value is a view of ----
    callable_type(
        e,
        x,
        "im",
        e.cat(e.s("interface method "), ty_desc(e, in_(e, "it")), e.s("."), tm.key_str(e, in_(e, "key"))),
        [p("it", ty(e)), p("key", e.mb.types_constkey()), p("fn", e.mb.types_lower_empty())],
        lambda other: and_b(
            e,
            e.eq(in_(e, "key"), acc(e, xx(e), other, "im_m", "key")),
            is_equal(e, xx(e), in_(e, "it"), acc(e, xx(e), other, "im_m", "it")),
        ),
        "iebinding",
        [
            *tuple_elements(
                e,
                "iface: a method takes its receiver alone in a tuple: `S.m((x))`",
                a(e, "argument"),
                "els",
                1,
            ),
            e.let(
                "recv",
                unwrap_cve_m(
                    e,
                    cast_value(
                        e,
                        xx(e),
                        loc(e),
                        in_(e, "it"),
                        e.call_m(e.v("els"), "get", e.int_of(0)),
                    ),
                ),
            ),
            e.let(
                "pair",
                retag_values(e, e.v("recv"), acc(e, xx(e), in_(e, "it"), "itt_m", "pt")),
            ),
            *call_result(
                e,
                staged_in(e, e.call(e.lower(in_(e, "fn")), graft(e, e.v("pair")))),
            ),
        ],
    )

    # ---- the interface type: the tuple's aspects, except that it has no components ----
    x.append(e.impl_interface(e.v("itt"), t(e, "itt_m"), *[p(f, in_(e, f)) for f, _ in TYPE_FIELDS]))
    self_type(
        e,
        x,
        "itt",
        e.cat(e.s("iface("), tm.keys_joined(e, in_(e, "names"), "|"), e.s(")")),
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), lv(e, "itt_m_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    e.eq(a(e, "key"), asp_id(e, "field")),
                    e.opt_none(e.mb.types_aspect()),
                ),
            ],
            type_aspect(e, xx(e), in_(e, "pt"), a(e, "key")),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "source_type")),
                ret_m(e, e.mb.as_(e.b(True), bool_t(e))),
            ),
            e.foreach(
                in_(e, "selves"),
                "__s",
                e.if_only(
                    is_equal(e, xx(e), e.v("__s"), a(e, "source_type")),
                    ret_m(e, e.mb.as_(e.b(True), bool_t(e))),
                ),
            ),
            e.ret(e.mb.as_(e.b(False), bool_t(e))),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            e.let("i", e.rec(p("v", e.int_of(0)))),
            e.foreach(
                in_(e, "selves"),
                "__s",
                e.seq(
                    e.if_only(
                        is_equal(e, xx(e), e.v("__s"), cve_type(e, a(e, "cv"))),
                        e.seq(*_variant(e)),
                    ),
                    e.incr(e.fld(e.v("i"), "v")),
                ),
            ),
            e.ret(
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s("iface: only a value of an implementation converts to "),
                        ty_desc(e, outer(e)),
                        e.s(", not a "),
                        ty_desc(e, cve_type(e, a(e, "cv"))),
                    ),
                )
            ),
        ),
        no_cast_to(e),
        body(
            e,
            e.ret(err_cve(e, loc(e), "iface: an interface value converts to nothing")),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "itt_m"),
                    e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "itt_m", "id")),
                )
            ),
        ),
    )


def _declare_parts(e):
    """Host statements of `iface.declare` over `__a` (`{methods, impls}`), ending in its constant result. Every
    implementation's checks run, their errors (and the implementation count's) gathered in `id_ec`, before they leave
    together."""
    fail = fail_ret(e)
    # an independent check: its error is gathered and the checks go on
    check_fail = tm.fail_collect(e, "id_ec", e.seq())
    # the duplicate check: one error for the implementation, leaving the scan of the earlier ones
    dup_fail = tm.fail_collect(e, "id_ec", e.mb.return_label("id_dl"))
    # in a dispatch body: the implementation's function `fw` on its component `ci` of the tuple `s`, returned
    ret_call = e.ret(e.call(e.lower(e.v("fw")), e.mb.field(e.v("s"), e.lower(e.v("ci")))))
    return [
        e.let("mets", e.fld(e.v("__a"), "methods")),
        e.let("ims", e.fld(e.v("__a"), "impls")),
        e.let("i32", e.lower(e.v("i32"))),
        e.let("names", e.list_new(e.mb.types_constkey())),
        e.let("selves", e.list_new(ty(e))),
        e.let("ctypes", e.list_new(ty(e), e.v("i32"))),
        count_let(e, "nm"),
        count_loop(e, "nm", e.v("mets")),
        tm.gather_let(e, "id_ec"),
        e.foreach(
            e.v("ims"),
            "ie",
            e.seq(
                e.let("iname", e.fld(e.v("ie"), "key")),
                e.let("sel", e.fld(e.fld(e.v("ie"), "value"), "self")),
                e.let("ims_m", e.fld(e.fld(e.v("ie"), "value"), "methods")),
                e.if_only(
                    e.not_(
                        has_b(
                            e,
                            xx(e),
                            e.v("sel"),
                            e.lower(e.fld(e.v("values"), "zero_i")),
                        )
                    ),
                    check_fail(
                        e.cat(
                            e.s("iface.declare: the type of "),
                            tm.key_str(e, e.v("iname")),
                            e.s(", "),
                            ty_desc(e, e.v("sel")),
                            e.s(", has no zero (values.zero_i)"),
                        )
                    ),
                ),
                e.if_only(
                    has_b(e, xx(e), e.v("sel"), e.mb.eval_aspect_drop_dynamic()),
                    check_fail(
                        e.cat(
                            e.s("iface.declare: the type of "),
                            tm.key_str(e, e.v("iname")),
                            e.s(", "),
                            ty_desc(e, e.v("sel")),
                            e.s(", drops: an implementation's value is held by value"),
                        )
                    ),
                ),
                e.mb.labeled(
                    "id_dl",
                    e.foreach(
                        e.v("selves"),
                        "__o",
                        e.if_only(
                            is_equal(e, xx(e), e.v("__o"), e.v("sel")),
                            dup_fail(
                                e.cat(
                                    e.s("iface.declare: two implementations are of the type "),
                                    ty_desc(e, e.v("sel")),
                                )
                            ),
                        ),
                    ),
                ),
                count_let(e, "nf"),
                count_loop(e, "nf", e.v("ims_m")),
                e.if_only(
                    e.not_(e.eq(e.fld(e.v("nf"), "v"), e.fld(e.v("nm"), "v"))),
                    check_fail(
                        e.cat(
                            e.s("iface.declare: "),
                            tm.key_str(e, e.v("iname")),
                            e.s(" must implement exactly the interface's methods"),
                        )
                    ),
                ),
                e.foreach(
                    e.v("mets"),
                    "__m",
                    e.if_only(
                        e.not_(e.call_m(e.v("ims_m"), "has", e.fld(e.v("__m"), "key"))),
                        check_fail(
                            e.cat(
                                e.s("iface.declare: "),
                                tm.key_str(e, e.v("iname")),
                                e.s(" does not implement "),
                                tm.key_str(e, e.fld(e.v("__m"), "key")),
                            )
                        ),
                    ),
                ),
                e.push(e.v("names"), e.v("iname")),
                e.push(e.v("selves"), e.v("sel")),
                e.push(e.v("ctypes"), e.v("sel")),
            ),
        ),
        count_let(e, "ni"),
        count_loop(e, "ni", e.v("names")),
        e.if_only(
            e.eq(e.fld(e.v("ni"), "v"), e.int_of(0)),
            check_fail("iface.declare: an interface needs an implementation"),
        ),
        tm.fail_gathered(e, "id_ec", fail),
        # The tuple type `(i32, s1, ..., sn)` the interface is a view of, and the interface type.
        e.let("pt", e.call(e.lower(e.fld(e.v("lib"), "h_tuple")), e.v("ctypes"))),
        e.let(
            "it",
            e.mb.as_(
                mk(
                    e,
                    "itt",
                    p("id", fresh_unique(e)),
                    p("names", e.v("names")),
                    p("selves", e.v("selves")),
                    p("i32", e.v("i32")),
                    p("pt", e.v("pt")),
                ),
                e.mb.eval_type(),
            ),
        ),
        # One dispatch function per method over the tuple `s`: the implementation whose index the tag holds (the
        # last one when no other's does) runs its function on its component.
        e.let("refs", e.map_new(e.mb.types_constkey(), e.mb.types_lower_empty())),
        e.foreach(
            e.v("mets"),
            "me",
            e.seq(
                e.let("mname", e.fld(e.v("me"), "key")),
                e.let("cells", e.list_new(e.mb.types_expr())),
                e.let("k", e.rec(p("v", e.int_of(0)))),
                e.foreach(
                    e.v("names"),
                    "__n",
                    e.seq(
                        e.let(
                            "fw",
                            e.call_m(
                                e.fld(e.call_m(e.v("ims"), "get", e.v("__n")), "methods"),
                                "get",
                                e.v("mname"),
                            ),
                        ),
                        e.let("ci", e.mb.operator_add(e.fld(e.v("k"), "v"), e.int_of(1))),
                        e.if_else(
                            e.eq(e.v("ci"), e.fld(e.v("ni"), "v")),
                            e.push(e.v("cells"), e.stage(ret_call)),
                            e.push(
                                e.v("cells"),
                                e.stage(
                                    e.if_only(
                                        e.eq(
                                            e.mb.field(e.v("s"), e.n(0)),
                                            e.mb.as_(
                                                e.lower(e.fld(e.v("k"), "v")),
                                                e.lower(e.v("i32")),
                                            ),
                                        ),
                                        ret_call,
                                    )
                                ),
                            ),
                        ),
                        e.incr(e.fld(e.v("k"), "v")),
                    ),
                ),
                e.let(
                    "dispatch",
                    e.call(
                        e.lower(e.fld(e.v("lib"), "h_func_dep")),
                        e.rec(
                            p(
                                "name",
                                e.cat(
                                    e.s("iface_"),
                                    ident_of(e, tm.keys_joined(e, e.v("names"), "_")),
                                    e.s("_"),
                                    ident_of(e, tm.key_str(e, e.v("mname"))),
                                ),
                            ),
                            p("params", e.list_new(e.mb.types_string(), e.s("s"))),
                            p(
                                "ty",
                                fn_type_of(
                                    e,
                                    e.lower(e.v("lib")),
                                    [e.v("pt")],
                                    e.fld(e.v("me"), "value"),
                                ),
                            ),
                            p(
                                "body",
                                e.call(
                                    e.eval_builtin("expr_seq"),
                                    e.rec(p("loc", loc(e)), p("exprs", e.v("cells")), p("return_stop", e.b(True))),
                                ),
                            ),
                        ),
                    ),
                ),
                e.call_m(
                    e.v("refs"),
                    "put",
                    e.tup(
                        e.v("mname"),
                        wrapper_data(
                            e,
                            lower_wrap(
                                e,
                                mk(
                                    e,
                                    "im",
                                    p("it", e.v("it")),
                                    p("key", e.v("mname")),
                                    p("fn", wrapper_data(e, e.v("dispatch"))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        const_result(e, ("type", e.v("it")), ("methods", e.v("refs"))),
    ]


def module(e, kind):
    tg = TargetKind(kind)
    x = []
    tg.imports(e, x)
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    _objs(e, x)
    const_fn(
        e,
        x,
        "declare_b",
        "iface.declare",
        body(
            e,
            *const_arg(e, "iface.declare", a(e, "argument"), DECLARE_SPEC, "__a"),
            *_declare_parts(e),
        ),
        result=("rec", [("type", "type"), ("methods", ("keyed", "wrapper"))]),
        arg=DECLARE_SPEC,
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("declare", e.fld(e.v("declare_b"), "func")))))
    return x
