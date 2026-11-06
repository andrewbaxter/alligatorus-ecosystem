"""iface-wasm.atz: interface values on the wasm target: a value whose concrete type is unknown where it is used,
dispatching its methods at runtime (docs/wat-closures.md §2).

`iface.declare({methods: {name: {arg, ret}, ...}})` yields `{type, own, raw}`: `raw` the interface value type, `type`
its owned form (destructor.atz) and `own` the adopting type. An interface value is the pair `(object: ptr(void),
vtable: ptr(i32))` (a wasm tuple): the vtable holds the table index (wat-2.0's `fnref`) of each method's function in
declaration order, then of the implementation's destroy. `v.name(arg)` calls through the vtable with the object
pointer first; dropping an owned interface value destroys the object through the vtable's last entry. A method's
`arg` is one wasm type (`void` for none) and `ret` one wasm type (`void` for none).

`iface.impl({iface, self, methods: {name: fn, ...}})` for the type `self` and one function per declared method (a
function dependency, given as its type, or any function value the table takes) of type `fn([under, arg], ret)`
(`fn([under], ret)` for a `void` arg) yields `{upcast}`: `upcast(u)` (a function dependency) is the owned interface
value over the under value `u`. An owned handle type `self` (destructor.atz: its `owned_m` gives the under type and
the destroy function) hands its object to the interface value, which destroys it when dropped: `upcast(v.forget())`
for an owned `v`. A plain `self` (its own under; a pointer, or a value that casts to one) makes interface values that
own nothing: their drop does nothing, and the object must outlive them (a stateless implementation's self is the null
pointer). The vtable is one data segment per implementation and module (`fnref_dep`).

Method arguments and results are scalars (an i32 handle, a pointer, a number); tuples are not taken.

`it_m` is the interface value types' interface (fields `id`, `methods`, `pt`, `pv`, `pi32`, `i32`), for libraries
building on interface values (closure-wasm.atz).
"""

from ..eco_mb import p
from .. import target_mb as tm
from ..core import values
from ..memory import destructor
from ..target_mb import (
    argument_fields,
    field,
    record_fields,
    fn_def,
    fn_impl,
    hf_rec,
    fn_type_of,
    up,
    a,
    acc,
    accessor,
    asp_iface,
    bim,
    bim0,
    body,
    call_result,
    code_none,
    const_eval_in,
    const_fn,
    const_type_arg,
    conv,
    cv_of,
    cve_code,
    cve_type,
    cve_value,
    def_obj,
    err_cve,
    fresh_unique,
    graft,
    handle_type,
    has,
    has_b,
    in_,
    int_t,
    is_equal,
    key_str,
    loc,
    lookup,
    lookup_v,
    or_b,
    lt,
    mk,
    ok_cve,
    outer,
    recv_of,
    ret_m,
    staged_in,
    t,
    try_er,
    ty,
    ty_desc,
    unique_t,
    unwrap_cve_m,
    xx,
)

FILE = "iface-wasm.atz"

# Stage depths (as vec.py): a dependency body made in a const function's host body is two stages below the module
# and one below the host locals.
BODY_MOD = 2
BODY_HOST = 1


def _it(e, x):
    """The interface value type `it`: a handle over the pair tuple, whose fields are the declared methods."""
    fields = [
        p("id", unique_t(e)),
        p("methods", e.list_type(t(e, "imeth"))),
        p("pt", ty(e)),
        p("pv", ty(e)),
        p("pi32", ty(e)),
        p("i32", ty(e)),
    ]

    def method_value():
        return cv_of(
            e,
            cve_code(e, a(e, "value")),
            e.call(
                e.eval_builtin("value_empty"),
                mk(
                    e,
                    "it_meth",
                    p("ht", outer(e)),
                    p("self", e.call_m(e.v("m0"), "self", e.tup())),
                    p("index", e.fld(e.v("mi"), "v")),
                    p("method", e.v("m0")),
                    p(
                        "recv",
                        cv_of(e, code_none(e, loc(e)), cve_value(e, a(e, "value"))),
                    ),
                ),
            ),
        )

    field_body = body(
        e,
        e.if_only(
            e.not_(
                has_b(
                    e, xx(e), cve_type(e, a(e, "key")), e.mb.eval_aspect_string_const()
                )
            ),
            ret_m(e, err_cve(e, loc(e), "interface: field must be a constant string")),
        ),
        e.let(
            "key",
            bim(
                e,
                e.mb.eval_aspect_string_const(),
                "get",
                lookup_v(
                    e, xx(e), cve_type(e, a(e, "key")), e.mb.eval_aspect_string_const()
                ),
                cve_value(e, a(e, "key")),
            ),
        ),
        e.let("mi", e.rec(p("v", e.int_of(0)))),
        e.foreach(
            in_(e, "methods"),
            "m0",
            e.seq(
                e.if_only(
                    e.eq(e.call_m(e.v("m0"), "name", e.tup()), e.v("key")),
                    ret_m(e, ok_cve(e, method_value())),
                ),
                e.incr(e.fld(e.v("mi"), "v")),
            ),
        ),
        e.ret(err_cve(e, loc(e), e.cat(e.s("interface has no method "), e.v("key")))),
    )
    keys = e.seq(
        e.let("ks", e.list_new(e.mb.types_constkey())),
        e.foreach(
            in_(e, "methods"),
            "m0",
            e.push(
                e.v("ks"),
                e.mb.as_(e.call_m(e.v("m0"), "name", e.tup()), e.mb.types_constkey()),
            ),
        ),
        e.ret(e.v("ks")),
    )
    # The bound method type: the declared method (`method`, at `index` in the vtable, declared with `self`) bound to
    # a receiver; a call runs through the vtable (below), so one type serves every declared method.
    tm.method_type(
        e,
        x,
        "it_meth",
        "interface method",
        fields=[
            p("ht", ty(e)),
            p("self", e.fld(e.v("values"), "mself_t")),
            p("index", int_t(e)),
            p("method", t(e, "imeth")),
        ],
        desc_expr=e.cat(e.s("interface."), e.call_m(in_(e, "method"), "name", e.tup())),
        tracked=True,
    )
    handle_type(
        e,
        x,
        "it",
        "it_m",
        "interface",
        fields,
        {},
        [],
        under="pt",
        from_under=True,
        desc_expr=e.s("interface"),
        identity="id",
        identity_eq=lambda e_, xx_, mine, theirs: e_.eq(mine, theirs),
        field=(field_body, keys),
        extra_dispatch=[
            (e.lower(e.v("size_id")), outer(e)),
            (e.lower(e.v("align_id")), outer(e)),
        ],
    )
    # An interface value's size (values.atz): the pair's two i32s, so records and vecs can hold one.
    x.append(
        e.impl_interface(
            e.v("it"), e.fld(e.v("values"), "size_i"), p("size", e.int_of(8))
        )
    )
    x.append(
        e.impl_interface(
            e.v("it"), e.fld(e.v("values"), "align_i"), p("align", e.int_of(4))
        )
    )
    # How a bound method borrows its receiver: as the method was declared; its result is a value.
    x.append(
        e.impl_interface(
            e.v("it_meth"),
            e.fld(e.v("values"), "mkind_i"),
            p(
                "method_kinds",
                e.rec(
                    p("self", in_(e, "self")),
                    p(
                        "result",
                        e.call(e.lower(e.fld(e.v("values"), "mr_value")), e.rec()),
                    ),
                ),
            ),
        )
    )
    # The bound method's call: its function type over the object pointer, and the staged call through the vtable at
    # the method's index (in the caller's code).
    x.append(
        e.impl_interface(
            e.v("it_meth"),
            asp_iface(e, "function"),
            p(
                "call",
                body(
                    e,
                    e.let("recv", recv_of(e)),
                    e.let("ht", in_(e, "ht")),
                    e.let("m", in_(e, "method")),
                    e.let("marg", e.call_m(e.v("m"), "arg", e.tup())),
                    e.let("mret", e.call_m(e.v("m"), "ret", e.tup())),
                    e.let("pv", acc(e, xx(e), e.v("ht"), "it_m", "pv")),
                    e.let("pt", acc(e, xx(e), e.v("ht"), "it_m", "pt")),
                    e.let(
                        "noarg", is_equal(e, xx(e), e.v("marg"), e.lower(e.v("void")))
                    ),
                    e.let(
                        "fnt",
                        e.if_else(
                            e.v("noarg"),
                            fn_type_of(
                                e, e.lower(e.v("lib")), [e.v("pv")], e.v("mret")
                            ),
                            fn_type_of(
                                e,
                                e.lower(e.v("lib")),
                                [e.v("pv"), e.v("marg")],
                                e.v("mret"),
                            ),
                        ),
                    ),
                    e.let(
                        "frt", e.call(e.lower(e.fld(e.v("lib"), "h_fnref")), e.v("fnt"))
                    ),
                    e.let("kidx", in_(e, "index")),
                    *call_result(
                        e,
                        staged_in(
                            e,
                            e.mb.labeled(
                                "c",
                                e.seq(
                                    e.let(
                                        "__s",
                                        e.mb.as_(
                                            graft(e, e.v("recv")), e.lower(e.v("pt"))
                                        ),
                                    ),
                                    e.let("__o", e.mb.field(e.v("__s"), e.n(0))),
                                    e.let("__v", e.mb.field(e.v("__s"), e.n(1))),
                                    e.let(
                                        "__f",
                                        conv(
                                            e,
                                            up(
                                                e,
                                                e.fld(e.v("lib"), "int_to_fnref"),
                                                BODY_MOD,
                                            ),
                                            e.mb.field(
                                                e.v("__v"), e.lower(e.v("kidx"))
                                            ),
                                            e.lower(e.v("frt")),
                                        ),
                                    ),
                                    e.mb.return_to(
                                        "c",
                                        e.if_else(
                                            e.lower(e.v("noarg")),
                                            e.call(e.v("__f"), e.v("__o")),
                                            e.call(
                                                e.v("__f"),
                                                e.tup(
                                                    e.v("__o"),
                                                    graft(e, a(e, "argument")),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            p("exception_type", e.option_type_lowered_none()),
        )
    )


def _declare(e, x):
    """`iface.declare`: the method list from the record, the pair type, the destroy dependency, the owned type."""
    parts = []
    parts += argument_fields(e, "iface.declare", "fields")
    parts.append(e.let("mcv", field(e, e.v("fields"), "methods")))
    parts += record_fields(e, "iface.declare", e.v("mcv"), "mfields")
    parts.append(e.let("methods", e.list_new(lt(e, "imeth"))))
    parts.append(
        e.foreach(
            e.v("mfields"),
            "ment",
            e.seq(
                e.let("mname", key_str(e, e.fld(e.v("ment"), "key"))),
                e.let("sigcv", unwrap_cve_m(e, e.fld(e.v("ment"), "value"))),
                *record_fields(e, "iface.declare", e.v("sigcv"), "sig"),
                *const_type_arg(
                    e, "iface.declare", field(e, e.v("sig"), "arg"), "margt"
                ),
                *const_type_arg(
                    e, "iface.declare", field(e, e.v("sig"), "ret"), "mrett"
                ),
                e.let("selfcv", field(e, e.v("sig"), "self")),
                e.if_only(
                    e.not_(
                        has_b(
                            e,
                            xx(e),
                            cve_type(e, e.v("selfcv")),
                            e.mb.eval_aspect_string_const(),
                        )
                    ),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            'iface.declare: a method\'s self must be "shared" or "mut"',
                        ),
                    ),
                ),
                e.let(
                    "mself",
                    bim(
                        e,
                        e.mb.eval_aspect_string_const(),
                        "get",
                        lookup_v(
                            e,
                            xx(e),
                            cve_type(e, e.v("selfcv")),
                            e.mb.eval_aspect_string_const(),
                        ),
                        cve_value(e, e.v("selfcv")),
                    ),
                ),
                e.if_only(
                    e.not_(
                        or_b(
                            e,
                            e.eq(e.v("mself"), e.s("shared")),
                            e.eq(e.v("mself"), e.s("mut")),
                        )
                    ),
                    ret_m(
                        e,
                        err_cve(
                            e,
                            loc(e),
                            'iface.declare: a method\'s self must be "shared" or "mut"',
                        ),
                    ),
                ),
                e.push(
                    e.v("methods"),
                    mk(
                        e,
                        "imeth",
                        p("name", e.v("mname")),
                        p("arg", e.v("margt")),
                        p("ret", e.v("mrett")),
                        p(
                            "self",
                            e.if_else(
                                e.eq(e.v("mself"), e.s("mut")),
                                e.call(
                                    e.lower(e.fld(e.v("values"), "ms_mut")), e.rec()
                                ),
                                e.call(
                                    e.lower(e.fld(e.v("values"), "ms_shared")), e.rec()
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )
    parts.append(e.let("n", e.rec(p("v", e.int_of(0)))))
    parts.append(e.foreach(e.v("methods"), "_", e.incr(e.fld(e.v("n"), "v"))))
    parts.append(e.let("pv", e.lower(e.v("pv"))))
    parts.append(e.let("pi32", e.lower(e.v("pi32"))))
    parts.append(e.let("i32", e.lower(e.v("i32"))))
    parts.append(e.let("pt", e.lower(e.v("pt"))))
    parts.append(
        e.let(
            "destroy_t",
            fn_type_of(e, e.lower(e.v("lib")), [e.v("pt")], e.lower(e.v("void"))),
        )
    )
    parts.append(
        e.let(
            "dref_t",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_fnref")),
                fn_type_of(e, e.lower(e.v("lib")), [e.v("pv")], e.lower(e.v("void"))),
            ),
        )
    )
    parts.append(e.let("nidx", e.fld(e.v("n"), "v")))
    # destroy(v): the vtable's entry after the methods, called with the object pointer
    parts.append(
        e.let(
            "destroy",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.rec(
                    p("name", e.s("iface_destroy")),
                    p("params", e.list_new(e.mb.types_string(), e.s("v"))),
                    p("ty", e.v("destroy_t")),
                    p(
                        "body",
                        e.stage(
                            e.seq(
                                e.let("__v", e.mb.field(e.v("v"), e.n(1))),
                                e.let(
                                    "__f",
                                    conv(
                                        e,
                                        up(
                                            e,
                                            e.fld(e.v("lib"), "int_to_fnref"),
                                            BODY_MOD,
                                        ),
                                        e.mb.field(
                                            e.v("__v"), up(e, e.v("nidx"), BODY_HOST)
                                        ),
                                        up(e, e.v("dref_t"), BODY_HOST),
                                    ),
                                ),
                                e.call(e.v("__f"), e.mb.field(e.v("v"), e.n(0))),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    parts.append(
        e.let(
            "__raw",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("it"), "new")),
                    e.rec(
                        p("id", fresh_unique(e)),
                        p("methods", e.v("methods")),
                        p("pt", e.v("pt")),
                        p("pv", e.v("pv")),
                        p("pi32", e.v("pi32")),
                        p("i32", e.v("i32")),
                    ),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    parts.append(
        e.let(
            "__owned",
            e.call(
                e.lower(e.fld(e.v("destructor"), "h_type")),
                e.rec(
                    p("under", e.v("__raw")),
                    p("destroy", e.stage(e.call(e.lower(e.v("destroy")), e.v("self")))),
                ),
            ),
        )
    )
    parts.append(
        tm.const_result(
            e,
            *[(f, e.fld(e.v("__owned"), f)) for f in ["type", "own", "ref", "mut"]],
            ("raw", e.v("__raw")),
        )
    )
    const_fn(
        e,
        x,
        "declare_b",
        "iface.declare",
        body(e, *parts),
        result=tm.owned_result(("raw", "type")),
        arg=(
            "rec",
            [
                (
                    "methods",
                    (
                        "map",
                        ("rec", [("arg", "type"), ("ret", "type"), ("self", "str")]),
                    ),
                )
            ],
        ),
    )


def _impl(e, x):
    """`iface.impl`: checks the implementation's functions against the declaration, makes the vtable segment and
    the upcast dependency (`upcast(under)` yields the OWNED interface value, like every constructor).
    """
    # the destroy body of an implementation over a plain self: nothing (a host function, so the body is a value of
    # the host's run like an owned type's destroy body is)
    fn_def(e, x, "iface", "noop_destroy", e.rec(), e.mb.types_expr())
    fn_impl(
        e,
        x,
        "noop_destroy",
        body(e, e.ret(e.mb.as_(e.stage(e.seq()), e.mb.types_expr()))),
    )
    parts = []
    parts += argument_fields(e, "iface.impl", "fields")
    parts += const_type_arg(e, "iface.impl", field(e, e.v("fields"), "iface"), "ifacet")
    parts += const_type_arg(e, "iface.impl", field(e, e.v("fields"), "self"), "selft")
    parts.append(e.let("owned_m", e.lower(e.fld(e.v("destructor"), "owned_m"))))
    # the interface is given as its owned type (iface.declare's `type`); `raw` is its under, `own` its adopting type
    parts.append(
        e.if_only(
            e.not_(has_b(e, xx(e), e.v("ifacet"), e.v("owned_m"))),
            ret_m(
                e,
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s("iface.impl: iface must be the owned interface type, not "),
                        ty_desc(e, e.v("ifacet")),
                    ),
                ),
            ),
        )
    )
    parts.append(
        e.let(
            "raw",
            bim0(
                e,
                e.v("owned_m"),
                "under",
                e.fld(lookup(e, xx(e), e.v("ifacet"), e.v("owned_m")), "value"),
            ),
        )
    )
    parts.append(
        e.let("own", e.call(e.lower(e.fld(e.v("destructor"), "adopt")), e.v("ifacet")))
    )
    parts.append(
        e.if_only(
            e.not_(has(e, xx(e), e.v("raw"), "it_m")),
            ret_m(
                e,
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s("iface.impl: iface is not an interface: "),
                        ty_desc(e, e.v("raw")),
                    ),
                ),
            ),
        )
    )
    # `self` is an owned type (the interface value owns the object: the vtable's destroy is the owned type's) or a
    # plain type (the interface value owns nothing: its destroy does nothing, and the object must outlive it)
    parts.append(e.let("plain", e.not_(has_b(e, xx(e), e.v("selft"), e.v("owned_m")))))
    parts.append(
        e.let(
            "under",
            e.if_else(
                e.v("plain"),
                e.v("selft"),
                bim0(
                    e,
                    e.v("owned_m"),
                    "under",
                    e.fld(lookup(e, xx(e), e.v("selft"), e.v("owned_m")), "value"),
                ),
            ),
        )
    )
    parts.append(
        e.let(
            "dbody",
            e.if_else(
                e.v("plain"),
                hf_rec(e, "noop_destroy"),
                bim0(
                    e,
                    e.v("owned_m"),
                    "destroy",
                    e.fld(lookup(e, xx(e), e.v("selft"), e.v("owned_m")), "value"),
                ),
            ),
        )
    )
    # the destroy function: a dependency over the under type running the destroy body (`self` its value)
    parts.append(
        e.let(
            "ddep",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.rec(
                    p("name", e.s("impl_destroy")),
                    p("params", e.list_new(e.mb.types_string(), e.s("self"))),
                    p(
                        "ty",
                        fn_type_of(
                            e, e.lower(e.v("lib")), [e.v("under")], e.lower(e.v("void"))
                        ),
                    ),
                    p("body", e.v("dbody")),
                ),
            ),
        )
    )
    parts.append(e.let("mcv", field(e, e.v("fields"), "methods")))
    parts += record_fields(e, "iface.impl", e.v("mcv"), "mfields")
    parts.append(e.let("keys", e.list_new(e.lower(e.fld(e.v("lib"), "fnkey_t")))))
    parts.append(e.let("pv", acc(e, xx(e), e.v("raw"), "it_m", "pv")))
    parts.append(e.let("pt", acc(e, xx(e), e.v("raw"), "it_m", "pt")))

    def fn_key(wrapper):
        """The key of the function `wrapper` (a lowering wrapper: the method as the implementation's host code holds
        it)."""
        return unwrap_cve_m(
            e,
            try_er(
                e,
                e.call(
                    e.lower(e.fld(e.v("lib"), "fn_key")),
                    e.rec(
                        p("xx", xx(e)),
                        p("loc", loc(e)),
                        p("ty", tm.wrap_type(e, wrapper)),
                    ),
                ),
                e.lower(e.fld(e.v("lib"), "fnkey_t")),
            ),
        )

    def key_fn(key):
        return e.call(
            e.lower(e.fld(e.v("lib"), "key_fn")), e.rec(p("xx", xx(e)), p("key", key))
        )

    def check_fn(key, expected, what):
        return e.if_only(
            e.not_(is_equal(e, xx(e), key_fn(key), expected)),
            ret_m(
                e,
                err_cve(
                    e,
                    loc(e),
                    e.cat(
                        e.s("iface.impl: "),
                        what,
                        e.s(" has type "),
                        ty_desc(e, key_fn(key)),
                        e.s(", not "),
                        ty_desc(e, expected),
                    ),
                ),
            ),
        )

    parts.append(
        e.foreach(
            acc(e, xx(e), e.v("raw"), "it_m", "methods"),
            "m0",
            e.seq(
                e.let("mname", e.call_m(e.v("m0"), "name", e.tup())),
                e.let("margt", e.call_m(e.v("m0"), "arg", e.tup())),
                e.let(
                    "expected",
                    e.if_else(
                        is_equal(e, xx(e), e.v("margt"), e.lower(e.v("void"))),
                        fn_type_of(
                            e,
                            e.lower(e.v("lib")),
                            [e.v("under")],
                            e.call_m(e.v("m0"), "ret", e.tup()),
                        ),
                        fn_type_of(
                            e,
                            e.lower(e.v("lib")),
                            [e.v("under"), e.v("margt")],
                            e.call_m(e.v("m0"), "ret", e.tup()),
                        ),
                    ),
                ),
                *tm.const_arg(
                    e,
                    "iface.impl",
                    field(e, e.v("mfields"), e.v("mname")),
                    "wrapper",
                    "fw",
                    "method",
                ),
                e.let("key", fn_key(e.v("fw"))),
                check_fn(
                    e.v("key"), e.v("expected"), e.cat(e.s("method "), e.v("mname"))
                ),
                e.push(e.v("keys"), e.v("key")),
            ),
        )
    )
    parts.append(
        e.let(
            "dkey",
            e.call(e.lower(e.fld(e.v("lib"), "dep_key")), e.rec(p("dep", e.v("ddep")))),
        )
    )
    parts.append(e.push(e.v("keys"), e.v("dkey")))
    parts.append(
        e.let(
            "vt",
            e.call(
                e.lower(e.fld(e.v("lib"), "fnref_dep_keys")),
                e.rec(p("name", e.s("vtable")), p("keys", e.v("keys"))),
            ),
        )
    )
    parts.append(
        e.let(
            "upcast_t",
            fn_type_of(e, e.lower(e.v("lib")), [e.v("under")], e.v("ifacet")),
        )
    )
    # upcast(u): the pair of the object pointer and the vtable's address, as the interface, owned
    parts.append(
        e.let(
            "upcast",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.rec(
                    p("name", e.s("upcast")),
                    p("params", e.list_new(e.mb.types_string(), e.s("u"))),
                    p("ty", e.v("upcast_t")),
                    p(
                        "body",
                        e.stage(
                            e.seq(
                                e.ret(
                                    e.mb.as_(
                                        e.mb.as_(
                                            e.mb.as_(
                                                e.tup(
                                                    e.mb.as_(
                                                        e.v("u"),
                                                        up(e, e.v("pv"), BODY_HOST),
                                                    ),
                                                    e.mb.as_(
                                                        e.call(
                                                            up(e, e.v("vt"), BODY_HOST),
                                                            e.tup(),
                                                        ),
                                                        up(e, e.v("pi32"), BODY_MOD),
                                                    ),
                                                ),
                                                up(e, e.v("pt"), BODY_HOST),
                                            ),
                                            up(e, e.v("raw"), BODY_HOST),
                                        ),
                                        up(e, e.v("own"), BODY_HOST),
                                    )
                                )
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    parts.append(
        e.ret(
            const_eval_in(
                e, xx(e), loc(e), e.stage(e.rec(p("upcast", e.lower(e.v("upcast")))))
            )
        )
    )
    const_fn(
        e,
        x,
        "impl_b",
        "iface.impl",
        body(e, *parts),
        result=("rec", [("upcast", "wrapper")]),
        arg=(
            "rec",
            [("iface", "type"), ("self", "type"), ("methods", ("map", "wrapper"))],
        ),
    )


def _mself_t(e):
    return e.fld(e.v("values"), "mself_t")


def module(e):
    x = []
    x.append(e.let("lib", e.import_local("wasm", "wat-2.0.atz")))
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("size_id", e.fld(e.v("values"), "size_id")))
    x.append(e.let("align_id", e.fld(e.v("values"), "align_id")))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("void", e.fld(e.v("lib"), "void")))
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    x.append(e.let("pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("void"))))
    x.append(e.let("pi32", e.call(e.fld(e.v("lib"), "ptr"), e.v("i32"))))
    x.append(
        e.let("pt", e.call(e.fld(e.v("lib"), "tuple"), e.tup(e.v("pv"), e.v("pi32"))))
    )
    def_obj(
        e,
        x,
        "imeth",
        "interface method",
        e.rec(
            p("name", e.mb.types_string()),
            p("arg", ty(e)),
            p("ret", ty(e)),
            p("self", _mself_t(e)),
        ),
    )
    for f, ft in [
        ("name", e.mb.types_string()),
        ("arg", ty(e)),
        ("ret", ty(e)),
        ("self", _mself_t(e)),
    ]:
        accessor(e, x, "imeth", f, ft)
    _it(e, x)
    _declare(e, x)
    _impl(e, x)
    x.append(e.finish(e.v("d")))
    x.append(
        e.ret(
            e.rec(
                p("declare", e.fld(e.v("declare_b"), "func")),
                p("impl", e.fld(e.v("impl_b"), "func")),
                p("it_m", t(e, "it_m")),
            )
        )
    )

    return x
