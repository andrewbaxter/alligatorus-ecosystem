"""shared-wasm.atz / shared-llvm.atz: reference-counted pointers over destructor.atz, one module per target.

wasm: `shared.type({struct, destroy})`, for a struct type `struct` (a `wasm.record` of the declared field types,
owned ones included) and a staged body `destroy` (run with `self` the record handle when the last owner drops, the
fields still intact), yields `{type, own, ref, mut, raw, new, clone}`: the library lays the block out itself, a
4-byte count then the record (record-wasm.atz's `over`: the fields' struct, its store and its fields-only drop), so
nothing else touches the count;
- `raw` is the record handle (`record.over(struct).raw`: `r.name` the field places), `type` the owned handle (an
  owner), `own` its adopting type, `ref`/`mut` its borrows;
- `new({name: value, ...})` (a constant callable: its lowering wrapper, the function value where lowered) allocates
  the block, sets the count to one, stores the fields and yields an owner (destructor.atz's owning constructor:
  nothing adopts at the call site); `clone(r)`, over a `ref` to a shared value, adds one and yields another owner;
- dropping an owner runs `shared_<struct>_release`, which subtracts one and, at zero, runs `destroy`, drops the
  owned fields and frees the block (wasm-alloc.atz).
llvm: `shared.type({under, destroy})` over a constant pointer type whose block starts with a 4-byte count that this
module owns, `destroy` a constant callable `fn(under) -> void` (a `func_dep` or an extern) run at zero; yields
`{type, own, ref, mut, adopt, clone}`: `adopt(p)` sets the count to 1 and yields `p`, `clone(r)` adds one and yields
the plain pointer, `as own` on either takes it as an owner.
The functions are dependencies (`func_dep`): a module gets them when its code first uses them.
"""

from .. import target_mb as tm

from . import borrows, destructor
from ..core import values
from ..collections import record_wasm
from ..eco_mb import p
from ..target_mb import (
    argument_fields,
    owned_result,
    const_arg,
    fn_type_of,
    up,
    a,
    asp_iface,
    bim,
    bim0,
    body,
    call_result,
    const_fn,
    const_result,
    conv,
    cve_has,
    cve_type,
    cve_value,
    err_cve,
    graft,
    ident_of,
    in_,
    loc,
    lookup,
    lookup_v,
    lower_wrap,
    mk,
    ret_m,
    staged_in,
    ty_desc,
    xx,
)
from ..collections.vec import align_of, const_type_arg

WASM = "wasm"
LLVM = "llvm"

FILES = {WASM: "shared-wasm.atz", LLVM: "shared-llvm.atz"}

# Stage depths, as in vec.py: bodies are staged in the const function's host body.
BODY_MOD = 2
BODY_HOST = 1


def _lo(e, name):
    return e.lower(e.v(name))


def _imports(e, kind, out):
    if kind == WASM:
        out.append(e.let("lib", e.import_local("wasm", "wat-2.0.atz")))
        out.append(e.let("heap", e.import_local("wasm_alloc", "wasm-alloc.atz")))
    else:
        out.append(e.let("lib", e.import_local("llvm", "llvm-ir-22.atz")))
        out.append(e.let("heap", e.import_local("libc", "libc-2.42.atz")))


def _count_cell(e, ptr, depth):
    """The count cell of the block `ptr` points at (the pointer types are host locals, `depth` stages up)."""
    return tm.ptr_at(e, conv(e, up(e, e.v("ptr_cast"), depth), ptr, up(e, e.v("pi32"), depth)), e.n(0))


def _release_body(e):
    return e.seq(
        e.let("n", e.mb.operator_sub(_count_cell(e, e.v("p"), BODY_HOST), e.n(1))),
        e.if_else(
            e.eq(e.v("n"), e.n(0)),
            e.seq(
                e.call(up(e, e.v("destroy"), BODY_HOST), e.v("p")),
                e.call(
                    up(e, e.fld(e.v("heap"), "free"), BODY_MOD),
                    conv(e, e.lower(e.v("ptr_cast")), e.v("p"), _lo(e, "pv")),
                ),
            ),
            e.mb.set(_count_cell(e, e.v("p"), BODY_HOST), e.v("n")),
        ),
    )


def _adopt_body(e):
    return e.seq(e.mb.set(_count_cell(e, e.v("p"), BODY_HOST), e.n(1)), e.ret(e.v("p")))


def _clone_body(e, count_cell):
    """Over a reference `p` to a shared value: one more count (`count_cell(q)`, the count of the plain pointer `q`)
    and the plain pointer (the caller adopts it as a shared value of its own: `clone(a) as own`; the owning
    constructor over the record dependency adopts it as an owner)."""
    q = e.v("q")
    return e.seq(
        e.let("q", e.call(e.fld(e.v("p"), "raw"), e.tup())),
        e.mb.set(count_cell(q), e.mb.operator_add(count_cell(q), e.n(1))),
        e.ret(q),
    )


def _fn_type(e, params, ret):
    return fn_type_of(e, e.lower(e.v("lib")), params, ret)


def _wasm_block(e, data_ptr, depth):
    """The block whose record `data_ptr` points at, as `pv`: it starts `off` bytes before (the host locals `off`,
    `pu8`, `pv` and the conversion are `depth` stages up)."""
    return conv(
        e,
        up(e, e.v("ptr_cast"), depth),
        e.mb.operator_sub(
            conv(e, up(e, e.v("ptr_cast"), depth), data_ptr, up(e, e.v("pu8"), depth)),
            up(e, e.v("off"), depth),
        ),
        up(e, e.v("pv"), depth),
    )


def _wasm_count_cell(e, data_ptr, depth):
    """The count cell of the block whose record `data_ptr` points at (the host locals `pi32` and the rest of
    `_wasm_block`'s are `depth` stages up)."""
    return tm.ptr_at(
        e,
        conv(
            e,
            up(e, e.v("ptr_cast"), depth),
            _wasm_block(e, data_ptr, depth),
            up(e, e.v("pi32"), depth),
        ),
        e.n(0),
    )


def _wasm_release_body(e):
    """Over the record handle `p`: one less; at zero the user's destroy, the owned fields' drop, then the block
    freed."""
    cell = _wasm_count_cell(e, e.v("p"), BODY_HOST)
    blk = _wasm_block(e, e.v("p"), BODY_HOST)
    return e.seq(
        e.let("n", e.mb.operator_sub(cell, e.n(1))),
        e.if_else(
            e.eq(e.v("n"), e.n(0)),
            e.seq(
                e.call(up(e, e.v("destroy_dep"), BODY_HOST), e.v("p")),
                e.call(up(e, e.v("drop"), BODY_HOST), e.v("p")),
                e.call(up(e, e.fld(e.v("heap"), "free"), BODY_MOD), blk),
            ),
            e.mb.set(cell, e.v("n")),
        ),
    )


def _wasm_ctor(e, x):
    """`shctor_new`: the constructor over the block (`size` the block's bytes, `off` the record's offset in it,
    `store` the record's store constructor): allocate, count one, store the fields at the record, yield the handle.
    """

    def count_cell(blk):
        return tm.ptr_at(
            e,
            conv(e, up(e, e.v("ptr_cast"), BODY_MOD), blk, e.lower(in_(e, "pi32"))),
            e.n(0),
        )

    data = conv(
        e,
        up(e, e.v("ptr_cast"), BODY_MOD),
        e.mb.operator_add(
            conv(e, up(e, e.v("ptr_cast"), BODY_MOD), e.v("__b"), e.lower(in_(e, "pu8"))),
            e.lower(in_(e, "off")),
        ),
        e.lower(in_(e, "rt")),
    )
    make = [
        *call_result(
            e,
            staged_in(
                e,
                e.mb.labeled(
                    "m",
                    e.seq(
                        e.let("__b", record_wasm.alloc(e, e.lower(in_(e, "size")))),
                        e.mb.set(count_cell(e.v("__b")), e.n(1)),
                        e.let("__p", data),
                        e.call(
                            e.lower(in_(e, "store")),
                            e.tup(e.v("__p"), graft(e, a(e, "argument"))),
                        ),
                        e.mb.return_to("m", e.v("__p")),
                    ),
                ),
            ),
        )
    ]
    record_wasm.ctor_type(
        e,
        x,
        "shctor_new",
        "shared constructor new",
        make,
        [("pu8", tm.ty(e)), ("off", e.mb.types_int()), ("store", e.mb.eval_value())],
    )


def _wasm_module(e):
    label = "shared.type"
    x = []
    _imports(e, WASM, x)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    x.append(e.let("record", e.import_local("record", record_wasm.FILE)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    x.append(e.let("handle_m", e.fld(e.v("record"), "handle_m")))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("void", e.fld(e.v("lib"), "void")))
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    x.append(e.let("pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("void"))))
    x.append(e.let("pi32", e.call(e.fld(e.v("lib"), "ptr"), e.v("i32"))))
    x.append(e.let("pu8", e.call(e.fld(e.v("lib"), "ptr"), e.fld(e.v("lib"), "u8"))))
    for name in ["ptr_cast", "ptr_to_int"]:
        x.append(e.let(name, e.fld(e.v("lib"), name)))
    _wasm_ctor(e, x)
    parts = []
    parts += argument_fields(e, label, "fields")
    # the struct and the destroy body are both read before any failure leaves: the errors of both are the call's
    parts += [
        tm.gather_let(e, "__sec"),
        tm.part_opt(
            e,
            "__sec",
            "struct",
            tm.ty(e),
            lambda fail: const_type_arg(
                e, label, tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("struct")), fail), "struct", fail
            ),
        ),
        tm.part_opt(
            e,
            "__sec",
            "destroy",
            e.mb.types_expr(),
            lambda fail: const_arg(
                e,
                label,
                tm.unwrap_or(e, e.call_m(e.v("fields"), "get", e.s("destroy")), fail),
                "expr",
                "destroy",
                fail=fail,
            ),
        ),
        tm.fail_gathered(e, "__sec", tm.fail_ret(e)),
        tm.part_value(e, "struct"),
        tm.part_value(e, "destroy"),
    ]
    for tname in ["pv", "pi32", "pu8", "i32", "ptr_cast", "ptr_to_int"]:
        parts.append(e.let(tname, e.lower(e.v(tname))))
    # The record over the struct: its handle, store and fields-only drop; the block is the count then the record,
    # the record at the struct's alignment.
    parts += tm.macro_types(
        e,
        label,
        e.fld(e.v("record"), "over"),
        e.lower(e.v("struct")),
        "lay",
        ["raw"],
        values=["store", "drop"],
    )
    parts.append(e.let("rtt", e.v("lay_raw")))
    parts.append(e.let("rt_m", e.lower(e.v("handle_m"))))
    parts.append(
        e.let(
            "size",
            bim0(e, e.v("rt_m"), "size", lookup_v(e, xx(e), e.v("rtt"), e.v("rt_m"))),
        )
    )
    parts.append(
        e.let(
            "st",
            bim0(e, e.v("rt_m"), "st", lookup_v(e, xx(e), e.v("rtt"), e.v("rt_m"))),
        )
    )
    parts += align_of(e, label, e.v("st"), "al")
    parts.append(e.let("off", tm.round_up(e, e.int_of(4), e.v("al"))))
    parts.append(e.let("bsize", e.mb.operator_add(e.v("off"), e.v("size"))))
    parts.append(e.let("drop", e.v("lay_drop")))
    parts.append(e.let("name", e.cat(e.s("shared_"), ident_of(e, ty_desc(e, e.v("rtt"))))))
    parts.append(e.let("release_t", _fn_type(e, [e.v("rtt")], e.lower(e.v("void")))))
    for fn, params, body_ in [
        ("destroy_dep", ["self"], e.v("destroy")),
        ("release", ["p"], e.stage(_wasm_release_body(e))),
    ]:
        parts.append(
            e.let(
                fn,
                e.call(
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.rec(
                        p("name", e.cat(e.v("name"), e.s("_" + fn))),
                        p(
                            "params",
                            e.list_new(e.mb.types_string(), *[e.s(pn) for pn in params]),
                        ),
                        p("ty", e.v("release_t")),
                        p("body", body_),
                    ),
                ),
            )
        )
    parts.append(
        e.let(
            "owned",
            e.call(
                e.lower(e.fld(e.v("destructor"), "owned_of")),
                e.rec(
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("under", e.v("rtt")),
                    p("destroy", e.stage(e.call(e.lower(e.v("release")), e.v("self")))),
                ),
            ),
        )
    )
    parts.append(e.let("own", e.fld(e.v("owned"), "own")))
    parts.append(e.let("ref", e.fld(e.v("owned"), "ref")))
    parts.append(
        e.let(
            "newt",
            lower_wrap(
                e,
                mk(
                    e,
                    "shctor_new",
                    p("size", e.v("bsize")),
                    p("rt", e.v("rtt")),
                    *[p(f, e.v(f)) for f in ["pv", "pi32", "i32", "pu8"]],
                    p("off", e.v("off")),
                    p("store", e.v("lay_store")),
                ),
            ),
        )
    )
    parts.append(
        e.let(
            "clone_dep",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.rec(
                    p("name", e.cat(e.v("name"), e.s("_clone"))),
                    p("params", e.list_new(e.mb.types_string(), e.s("p"))),
                    p("ty", _fn_type(e, [e.v("ref")], e.v("rtt"))),
                    p(
                        "body",
                        e.stage(_clone_body(e, lambda q: _wasm_count_cell(e, q, BODY_HOST))),
                    ),
                ),
            ),
        )
    )
    for out, inner in [("new", "newt"), ("clone", "clone_dep")]:
        parts.append(
            e.let(
                out,
                e.call(
                    e.lower(e.fld(e.v("destructor"), "owning_of")),
                    e.rec(p("own", e.v("own")), p("new", e.v(inner))),
                ),
            )
        )
    parts.append(
        const_result(
            e,
            *[(f, e.fld(e.v("owned"), f)) for f in ["type", "own", "ref", "mut"]],
            ("raw", e.v("rtt")),
            ("new", e.v("new")),
            ("clone", e.v("clone")),
        )
    )
    const_fn(
        e,
        x,
        "shctor_b",
        label,
        body(e, *parts),
        result=owned_result(("raw", "type"), ("new", "wrapper"), ("clone", "wrapper")),
        arg=("rec", [("struct", "type"), ("destroy", "expr")]),
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("type", e.fld(e.v("shctor_b"), "func")))))

    return x


def module(e, kind):
    if kind == WASM:
        return _wasm_module(e)
    return _llvm_module(e)


def _llvm_module(e):
    kind = LLVM
    x = []
    _imports(e, kind, x)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("void", e.fld(e.v("lib"), "void")))
    x.append(e.let("pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("void"))))
    x.append(e.let("pi32", e.call(e.fld(e.v("lib"), "ptr"), e.fld(e.v("lib"), "i32"))))
    x.append(e.let("ptr_cast", e.fld(e.v("lib"), "ptr_cast")))
    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "shared.type: argument has no value")),
        ),
        e.let("rk", lookup(e, xx(e), cve_type(e, e.v("argv")), asp_iface(e, "record"))),
        e.if_only(
            e.not_(e.fld(e.v("rk"), "is_some")),
            ret_m(e, err_cve(e, loc(e), "shared.type: argument must be {under, destroy}")),
        ),
        e.let(
            "fields",
            bim(
                e,
                asp_iface(e, "record"),
                "take_fields",
                e.fld(e.v("rk"), "value"),
                e.rec(
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("value", cve_value(e, e.v("argv"))),
                ),
            ),
        ),
    ]
    # The destroy function is called from the release dependency, so it must be a constant callable (a dependency
    # or an extern): a lowering wrapper. Both fields are read before any failure leaves: the errors of both are the
    # call's.
    parts += [
        tm.gather_let(e, "__sec"),
        tm.part_opt(
            e,
            "__sec",
            "under",
            tm.ty(e),
            borrows.field_stmts(
                e, "shared.type", "under", lambda fail: const_type_arg(e, "shared.type", e.v("undercv"), "under", fail)
            ),
        ),
        tm.part_opt(
            e,
            "__sec",
            "destroy",
            tm.bound_type(e, "wrapper"),
            borrows.field_stmts(
                e,
                "shared.type",
                "destroy",
                lambda fail: const_arg(e, "shared.type", e.v("destroycv"), "wrapper", "destroy", fail=fail),
            ),
        ),
        tm.fail_gathered(e, "__sec", tm.fail_ret(e)),
        tm.part_value(e, "under"),
        tm.part_value(e, "destroy"),
    ]
    parts.append(e.let("name", e.cat(e.s("shared_"), ident_of(e, ty_desc(e, e.v("under"))))))
    for tname in ["pv", "pi32", "ptr_cast"]:
        parts.append(e.let(tname, e.lower(e.v(tname))))
    parts.append(e.let("release_t", _fn_type(e, [e.v("under")], e.lower(e.v("void")))))
    parts.append(e.let("id_t", _fn_type(e, [e.v("under")], e.v("under"))))
    for fn, fn_t, fbody in [
        ("release", "release_t", _release_body(e)),
        ("adopt", "id_t", _adopt_body(e)),
    ]:
        parts.append(
            e.let(
                fn,
                e.call(
                    e.lower(e.fld(e.v("lib"), "h_func_dep")),
                    e.rec(
                        p("name", e.cat(e.v("name"), e.s("_" + fn))),
                        p("params", e.list_new(e.mb.types_string(), e.s("p"))),
                        p("ty", e.v(fn_t)),
                        p("body", e.stage(fbody)),
                    ),
                ),
            )
        )
    # The owned type over the release dependency (destructor.owned_of, the host form) and, over its `ref`, the clone
    # dependency: made here, in the host, so both dependencies are constants a module's own dependencies may lower.
    parts.append(
        e.let(
            "owned",
            e.call(
                e.lower(e.fld(e.v("destructor"), "owned_of")),
                e.rec(
                    p("xx", xx(e)),
                    p("loc", loc(e)),
                    p("under", e.v("under")),
                    p("destroy", e.stage(e.call(e.lower(e.v("release")), e.v("self")))),
                ),
            ),
        )
    )
    parts.append(e.let("ref", e.fld(e.v("owned"), "ref")))
    parts.append(
        e.let(
            "clone",
            e.call(
                e.lower(e.fld(e.v("lib"), "h_func_dep")),
                e.rec(
                    p("name", e.cat(e.v("name"), e.s("_clone"))),
                    p("params", e.list_new(e.mb.types_string(), e.s("p"))),
                    p("ty", _fn_type(e, [e.v("ref")], e.v("under"))),
                    p(
                        "body",
                        e.stage(_clone_body(e, lambda q: _count_cell(e, q, BODY_HOST))),
                    ),
                ),
            ),
        )
    )
    parts.append(
        const_result(
            e,
            *[(f, e.fld(e.v("owned"), f)) for f in ["type", "own", "ref", "mut"]],
            ("adopt", e.v("adopt")),
            ("clone", e.v("clone")),
        )
    )
    const_fn(
        e,
        x,
        "shctor_b",
        "shared.type",
        body(e, *parts),
        result=owned_result(("adopt", "wrapper"), ("clone", "wrapper")),
        arg=("rec", [("under", "type"), ("destroy", "wrapper")]),
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("type", e.fld(e.v("shctor_b"), "func")))))

    return x
