"""iface-wasm.atz / iface-llvm.atz: interface values, one module per target from this builder: a value whose concrete
type is unknown where it is used, dispatching its methods at runtime (docs/wat-closures.md §2).

`iface.declare({methods: {name: {arg, ret}, ...}})` yields `{type, own, raw}`: `raw` the interface value type, `type`
its owned form (destructor.atz) and `own` the adopting type. An interface value is the pair `(object: ptr(void),
vtable)` (a target tuple): the vtable holds a reference to each method's function in declaration order, then to the
implementation's destroy; on wasm an entry is the function's table index (wat-2.0's `fnref`, the vtable a
`ptr(i32)`), on llvm its function pointer (the vtable a `ptr(ptr(void))`). `v.name(arg)` calls through the vtable
with the object pointer first; dropping an owned interface value destroys the object through the vtable's last
entry. A method's `arg` is one target type (`void` for none) and `ret` one target type (`void` for none).

`iface.impl({iface, self, methods: {name: fn, ...}})` for the type `self` and one function per declared method (a
function dependency, given as its type, or any function value the table takes) of type `fn([under, arg], ret)`
(`fn([under], ret)` for a `void` arg), `under` what `self` reads as (an owner type's under, lifetimes' `owner_m`;
else `self` itself) yields `{upcast}`: `upcast(u)` (a function dependency) is the owned interface value over the
under value `u`. A `self` that drops (values.atz's `drop_i`; an owned handle, destructor.atz) hands its object to the
interface value, which drops it when dropped: the vtable's destroy takes the object as a `self` value, which its
parameter drops (`upcast(v.forget())` for an owned `v`). A `self` that does not drop (a pointer, or a value that
casts to one; on llvm a pointer, `ptr_cast` to the object pointer) makes interface values that own nothing: their
drop does nothing, and the object must outlive them (a stateless implementation's self is the null pointer). The
vtable is one constant table per implementation and module (wasm's `fnref_dep_keys`, llvm's `fnptr_dep_keys`).

Method arguments and results are scalars (an i32 handle, a pointer, a number); tuples are not taken.

`it_m` is the interface value types' interface (fields `id`, `methods`, `pt`, `pv`, `pvt`: the pair, object pointer
and vtable pointer types), for libraries building on interface values (closure-<kind>.atz).
"""

from .. import target_mb as tm

from ..eco_mb import p
from ..core import values
from ..memory import destructor
from ..target_mb import (
    LLVM,
    WASM,
    bind_value_aspects,
    drop_i,
    argument_fields,
    field,
    record_fields,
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
    ty,
    ty_desc,
    unique_t,
    xx,
)

FILES = {WASM: "iface-wasm.atz", LLVM: "iface-llvm.atz"}
FILE = FILES[WASM]

# Stage depths (as vec.py): a dependency body made in a const function's host body is two stages below the module
# and one below the host locals.
BODY_MOD = 2
BODY_HOST = 1

# The named conversion reading a vtable entry as the function it refers to: wasm's table index to its `fnref`, llvm's
# function pointer to its function type (an indirect call).
ENTRY_CONV = {WASM: "int_to_fnref", LLVM: "ptr_to_fn"}


def callee_t(e, kind, fnt):
    """Host expression: the type a vtable entry converts to for a call of the function type `fnt` (wasm's
    `fnref(fnt)`, llvm's `fnt` itself)."""
    if kind == WASM:
        return e.call(e.lower(e.fld(e.v("lib"), "h_fnref")), fnt)
    return fnt


def vtable_ptr_t(e, kind):
    """Module-level: the vtable's pointer type (its entries: wasm's i32 table indices, llvm's function pointers)."""
    if kind == WASM:
        return e.call(e.fld(e.v("lib"), "ptr"), e.v("i32"))
    return e.call(e.fld(e.v("lib"), "ptr"), e.v("pv"))


def ptr_bytes(e, kind):
    """Module-level: a pointer's bytes (wasm's 4, llvm's the configuration's address size)."""
    if kind == WASM:
        return e.int_of(4)
    return e.mb.operator_div(e.fld(e.v("lib"), "config", "usize", "bits"), e.int_of(8))


def vtable(e, kind, name, pv, keys):
    """Host expression: the vtable data dependency `name` over the function keys `keys` (in order), `pv` the host's
    `ptr(void)` (llvm's entry type)."""
    if kind == WASM:
        return e.call(
            e.lower(e.fld(e.v("lib"), "fnref_dep_keys")),
            e.rec(p("name", e.s(name)), p("keys", keys)),
        )
    return e.call(
        e.lower(e.fld(e.v("lib"), "fnptr_dep_keys")),
        e.rec(p("name", e.s(name)), p("elem", pv), p("keys", keys)),
    )


def entry_fn(e, kind, vt, index, to):
    """Staged in a body (two stages below the module): the vtable `vt`'s entry `index` as the callable `to`
    (`callee_t`); called where it stands (a function value does not bind)."""
    return conv(e, up(e, e.fld(e.v("lib"), ENTRY_CONV[kind]), BODY_MOD), tm.ptr_at(e, vt, index), to)


def object_ptr(e, kind, value, pv):
    """Staged in a dependency body: `value` (the implementation's under) as the object pointer `pv` (a cast on wasm,
    where pointers are i32s; llvm's pointer retag, `ptr_cast`)."""
    if kind == WASM:
        return e.mb.as_(value, pv)
    return conv(e, up(e, e.fld(e.v("lib"), "ptr_cast"), BODY_MOD), value, pv)


def _it(e, x, kind):
    """The interface value type `it`: a handle over the pair tuple, whose fields are the declared methods."""
    fields = [
        p("id", unique_t(e)),
        p("methods", e.list_type(t(e, "imeth"))),
        p("pt", ty(e)),
        p("pv", ty(e)),
        p("pvt", ty(e)),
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
                    p("self", e.call_m(e.fld(e.v("mf"), "value", "m"), "self", e.tup())),
                    p("index", e.fld(e.v("mf"), "value", "at")),
                    p("method", e.fld(e.v("mf"), "value", "m")),
                    p(
                        "recv",
                        cv_of(e, code_none(e, loc(e)), cve_value(e, a(e, "value"))),
                    ),
                ),
            ),
        )

    field_body = body(
        e,
        e.let(
            "mf",
            tm.member_find(e, in_(e, "methods"), lt(e, "imeth"), lambda m: e.call_m(m, "key", e.tup()), a(e, "key")),
        ),
        e.if_only(e.fld(e.v("mf"), "is_some"), ret_m(e, ok_cve(e, method_value()))),
        e.ret(err_cve(e, loc(e), e.cat(e.s("interface has no method "), tm.key_str(e, a(e, "key"))))),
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
        desc_expr=e.cat(e.s("interface."), tm.key_str(e, e.call_m(in_(e, "method"), "key", e.tup()))),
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
        field=field_body,
        extra_dispatch=[
            (e.lower(e.v("size_id")), outer(e)),
            (e.lower(e.v("align_id")), outer(e)),
        ],
    )
    # An interface value's size (values.atz): the pair's two pointers, so records and vecs can hold one.
    x.append(
        e.impl_interface(
            e.v("it"),
            e.fld(e.v("values"), "size_i"),
            p("size", e.mb.operator_mul(e.lower(e.v("ptr_bytes")), e.int_of(2))),
        )
    )
    x.append(e.impl_interface(e.v("it"), e.fld(e.v("values"), "align_i"), p("align", e.lower(e.v("ptr_bytes")))))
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
    def callee():
        return entry_fn(e, kind, e.v("__v"), e.lower(e.v("kidx")), e.lower(e.v("frt")))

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
                    e.let("noarg", is_equal(e, xx(e), e.v("marg"), e.lower(e.v("void")))),
                    e.let(
                        "fnt",
                        e.if_else(
                            e.v("noarg"),
                            fn_type_of(e, e.lower(e.v("lib")), [e.v("pv")], e.v("mret")),
                            fn_type_of(
                                e,
                                e.lower(e.v("lib")),
                                [e.v("pv"), e.v("marg")],
                                e.v("mret"),
                            ),
                        ),
                    ),
                    e.let("frt", callee_t(e, kind, e.v("fnt"))),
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
                                        e.mb.as_(graft(e, e.v("recv")), e.lower(e.v("pt"))),
                                    ),
                                    e.let("__o", e.mb.field(e.v("__s"), e.n(0))),
                                    e.let("__v", e.mb.field(e.v("__s"), e.n(1))),
                                    e.mb.return_to(
                                        "c",
                                        e.if_else(
                                            e.lower(e.v("noarg")),
                                            e.call(callee(), e.v("__o")),
                                            e.call(
                                                callee(),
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


def _declare(e, x, kind):
    """`iface.declare`: the method list from the record, the pair type, the destroy dependency, the owned type."""
    parts = []
    parts += argument_fields(e, "iface.declare", "fields")
    parts.append(e.let("mcv", field(e, e.v("fields"), "methods")))
    parts += record_fields(e, "iface.declare", e.v("mcv"), "mfields")
    parts.append(e.let("methods", e.list_new(lt(e, "imeth"))))

    def sig_get(name, fail):
        return tm.unwrap_or(e, e.call_m(e.v("sig"), "get", e.s(name)), fail)

    def self_stmts(fail):
        self_msg = 'iface.declare: a method\'s self must be "shared" or "mut"'
        return [
            e.let("selfcv", sig_get("self", fail)),
            e.if_only(
                e.not_(has_b(e, xx(e), cve_type(e, e.v("selfcv")), e.mb.eval_aspect_string_const())),
                fail(self_msg),
            ),
            e.let(
                "mself",
                bim(
                    e,
                    e.mb.eval_aspect_string_const(),
                    "get",
                    lookup_v(e, xx(e), cve_type(e, e.v("selfcv")), e.mb.eval_aspect_string_const()),
                    cve_value(e, e.v("selfcv")),
                ),
            ),
            e.if_only(
                e.not_(or_b(e, e.eq(e.v("mself"), e.s("shared")), e.eq(e.v("mself"), e.s("mut")))),
                fail(self_msg),
            ),
        ]

    # every method is checked before any failure leaves; within one, its arg, ret and self together (their errors
    # go to the methods' collector `__dm_ec`, and a failed one leaves the method's block `__dm_pl`)
    def method_part(part):
        return part.block(
            e.let("mname", e.fld(e.v("ment"), "key")),
            e.let("sigcv", tm.unwrap_or(e, e.fld(e.v("ment"), "value"), part.fail)),
            *tm.record_fields(e, "iface.declare", e.v("sigcv"), "sig", part.fail),
            tm.part_opt(
                e,
                "__dm_ec",
                "margt",
                ty(e),
                lambda fail: const_type_arg(e, "iface.declare", sig_get("arg", fail), "margt", fail),
            ),
            tm.part_opt(
                e,
                "__dm_ec",
                "mrett",
                ty(e),
                lambda fail: const_type_arg(e, "iface.declare", sig_get("ret", fail), "mrett", fail),
            ),
            tm.part_opt(e, "__dm_ec", "mself", tm.str_(e), self_stmts),
            e.if_only(
                e.not_(
                    tm.and_b(
                        e,
                        e.fld(e.v("margt_o"), "is_some"),
                        tm.and_b(e, e.fld(e.v("mrett_o"), "is_some"), e.fld(e.v("mself_o"), "is_some")),
                    )
                ),
                e.mb.return_label("__dm_pl"),
            ),
            *[tm.part_value(e, n) for n in ["margt", "mrett", "mself"]],
            e.push(
                e.v("methods"),
                mk(
                    e,
                    "imeth",
                    p("key", e.v("mname")),
                    p("arg", e.v("margt")),
                    p("ret", e.v("mrett")),
                    p(
                        "self",
                        e.if_else(
                            e.eq(e.v("mself"), e.s("mut")),
                            e.call(e.lower(e.fld(e.v("values"), "ms_mut")), e.rec()),
                            e.call(e.lower(e.fld(e.v("values"), "ms_shared")), e.rec()),
                        ),
                    ),
                ),
            ),
        )

    parts += tm.parts_each(e, tm.fail_ret(e), "__dm", lambda part: e.foreach(e.v("mfields"), "ment", method_part(part)))
    parts.append(e.let("n", e.rec(p("v", e.int_of(0)))))
    parts.append(e.foreach(e.v("methods"), "_", e.incr(e.fld(e.v("n"), "v"))))
    parts.append(e.let("pv", e.lower(e.v("pv"))))
    parts.append(e.let("pvt", e.lower(e.v("pvt"))))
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
            callee_t(e, kind, fn_type_of(e, e.lower(e.v("lib")), [e.v("pv")], e.lower(e.v("void")))),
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
                                e.call(
                                    entry_fn(
                                        e, kind, e.v("__v"), up(e, e.v("nidx"), BODY_HOST), up(e, e.v("dref_t"), BODY_HOST)
                                    ),
                                    e.mb.field(e.v("v"), e.n(0)),
                                ),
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
                        p("pvt", e.v("pvt")),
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


def _impl(e, x, kind):
    """`iface.impl`: checks the implementation's functions against the declaration, makes the vtable segment and
    the upcast dependency (`upcast(under)` yields the OWNED interface value, like every constructor).
    """
    parts = []
    parts += argument_fields(e, "iface.impl", "fields")
    parts.append(e.let("owned_m", e.lower(e.fld(e.v("destructor"), "owned_m"))))

    # the interface and self types: the errors of both together
    parts.append(tm.gather_let(e, "__ic"))
    parts.append(
        tm.part_opt(
            e,
            "__ic",
            "ifacet",
            ty(e),
            lambda fail: [
                *const_type_arg(
                    e, "iface.impl", tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("iface")), fail), "ifacet", fail
                ),
                # the interface is given as its owned type (iface.declare's `type`); `raw` is its under, `own` its
                # adopting type
                e.if_only(
                    e.not_(has_b(e, xx(e), e.v("ifacet"), e.v("owned_m"))),
                    fail(
                        e.cat(
                            e.s("iface.impl: iface must be the owned interface type, not "),
                            ty_desc(e, e.v("ifacet")),
                        )
                    ),
                ),
            ],
        )
    )
    parts.append(
        tm.part_opt(
            e,
            "__ic",
            "selft",
            ty(e),
            lambda fail: const_type_arg(
                e, "iface.impl", tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("self")), fail), "selft", fail
            ),
        )
    )
    parts.append(tm.fail_gathered(e, "__ic", tm.fail_ret(e)))
    parts.append(tm.part_value(e, "ifacet"))
    parts.append(tm.part_value(e, "selft"))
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
    parts.append(e.let("own", e.call(e.lower(e.fld(e.v("destructor"), "adopt")), e.v("ifacet"))))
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
    # `self` drops (the interface value owns the object: the vtable's destroy takes it as a `self` value, which its
    # parameter drops) or does not (the interface value owns nothing: its destroy takes the value and does nothing,
    # and the object must outlive it); it reads as `under`: an owner type's under (lifetimes' `owner_m`), else itself
    parts.append(e.let("plain", e.not_(has_b(e, xx(e), e.v("selft"), drop_i(e)))))
    parts.append(e.let("owner_m", e.lower(e.fld(e.v("lifetimes"), "owner_m"))))
    parts.append(
        e.let(
            "under",
            e.if_else(
                has_b(e, xx(e), e.v("selft"), e.v("owner_m")),
                bim0(e, e.v("owner_m"), "under", e.fld(lookup(e, xx(e), e.v("selft"), e.v("owner_m")), "value")),
                e.v("selft"),
            ),
        )
    )
    # the destroy function: a dependency taking the object as a `self` value (the same wasm type as the object
    # pointer the vtable call passes), whose empty body leaves the parameter to drop
    parts.append(
        e.let(
            "ddep",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.rec(
                    p("name", e.s("impl_destroy")),
                    p("params", e.list_new(e.mb.types_string(), e.s("self"))),
                    p("ty", fn_type_of(e, e.lower(e.v("lib")), [e.v("selft")], e.lower(e.v("void")))),
                    p("body", e.mb.as_(e.stage(e.seq()), e.mb.types_expr())),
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
        return tm.lib_call_m(e, "lib", "fn_key", p("ty", tm.wrap_type(e, wrapper)))

    def key_fn(key):
        return e.call(e.lower(e.fld(e.v("lib"), "key_fn")), e.rec(p("xx", xx(e)), p("key", key)))

    def check_fn(key, expected, what, fail):
        return e.if_only(
            e.not_(is_equal(e, xx(e), key_fn(key), expected)),
            fail(
                e.cat(
                    e.s("iface.impl: "),
                    what,
                    e.s(" has type "),
                    ty_desc(e, key_fn(key)),
                    e.s(", not "),
                    ty_desc(e, expected),
                )
            ),
        )

    # every method is checked before any failure leaves
    parts += tm.parts_each(
        e,
        tm.fail_ret(e),
        "__im",
        lambda part: e.foreach(
            acc(e, xx(e), e.v("raw"), "it_m", "methods"),
            "m0",
            part.block(
                e.let("mname", e.call_m(e.v("m0"), "key", e.tup())),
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
                e.let("fcv", tm.unwrap_or(e, e.call_m(e.v("mfields"), "get", e.v("mname")), part.fail)),
                *tm.const_arg(e, "iface.impl", e.v("fcv"), "wrapper", "fw", "method", part.fail),
                e.let("key", fn_key(e.v("fw"))),
                check_fn(e.v("key"), e.v("expected"), e.cat(e.s("method "), tm.key_str(e, e.v("mname"))), part.fail),
                e.push(e.v("keys"), e.v("key")),
            ),
        ),
    )
    parts.append(
        e.let(
            "dkey",
            e.call(e.lower(e.fld(e.v("lib"), "dep_key")), e.rec(p("dep", e.v("ddep")))),
        )
    )
    parts.append(e.push(e.v("keys"), e.v("dkey")))
    parts.append(e.let("vt", vtable(e, kind, "vtable", e.v("pv"), e.v("keys"))))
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
                                                    object_ptr(e, kind, e.v("u"), up(e, e.v("pv"), BODY_HOST)),
                                                    e.mb.as_(
                                                        e.call(
                                                            up(e, e.v("vt"), BODY_HOST),
                                                            e.tup(),
                                                        ),
                                                        up(e, e.v("pvt"), BODY_MOD),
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
    parts.append(e.ret(const_eval_in(e, xx(e), loc(e), e.stage(e.rec(p("upcast", e.lower(e.v("upcast"))))))))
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


def module(e, kind):
    x = []
    tm.TargetKind(kind).imports(e, x)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    x.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes.atz")))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("size_id", e.fld(e.v("values"), "size_id")))
    x.append(e.let("align_id", e.fld(e.v("values"), "align_id")))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("void", e.fld(e.v("lib"), "void")))
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    x.append(e.let("pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("void"))))
    x.append(e.let("pvt", vtable_ptr_t(e, kind)))
    x.append(e.let("pt", e.call(e.fld(e.v("lib"), "tuple"), e.tup(e.v("pv"), e.v("pvt")))))
    x.append(e.let("ptr_bytes", ptr_bytes(e, kind)))
    def_obj(
        e,
        x,
        "imeth",
        "interface method",
        e.rec(
            p("key", e.mb.types_constkey()),
            p("arg", ty(e)),
            p("ret", ty(e)),
            p("self", _mself_t(e)),
        ),
    )
    for f, ft in [
        ("key", e.mb.types_constkey()),
        ("arg", ty(e)),
        ("ret", ty(e)),
        ("self", _mself_t(e)),
    ]:
        accessor(e, x, "imeth", f, ft)
    _it(e, x, kind)
    _declare(e, x, kind)
    _impl(e, x, kind)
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
