"""recv-test-lib-llvm.atz: a test library (recv-test's): a kinded owned handle whose `mut`-self method takes a tracked
borrow of its own type. `recv.cell(())` (a const function, as every library's type factory) yields `{new, ref}`:
`new()` an owned cell (destructor-sys's `h_owning`: a heap i32 holding 1) of the handle type `ct` (target_mb's
`handle_type` over `ptr(void)`, the cell read as an i32), `ref` the owned type's shared borrow type. On a cell: `get()` (`shared` self) is its
value, `add(o)` (`mut` self; `o` a `ref`) adds the referenced cell's value into it. `x.add(y as ref)` over two cells
is fine; `x.add(x as ref)` must be refused by the tracker (lifetimes.atz `activation_check`: an argument holding a
borrow of the receiver's root while the receiver is promoted to mutable for the call), not by a type error. `mk()`
(`shared` self, a `borrow` result: values.atz's `mr_borrow`) yields a NEW owned cell by value: a borrow-result
method's body must yield a place of the receiver, so `x.mk()` is a compile error (lifetimes `h_wrap`: a borrow needs
a place), not a compiler panic (recv-test-err-borrow).
The method dependencies are fields of the handle (host locals of the method bodies): `m_get` directly; `m_add`, whose
type names the owned type's borrow (made from the handle value, which holds the fields), through `m_late`, a map by
method name filled once the owned type exists."""

from ..core import values
from ..eco_mb import p
from ..memory import destructor
from ..memory.destructor import floor_none, levels_dispatch, levels_impl
from ..target_mb import (
    TargetLlvm,
    a,
    bind_value_aspects,
    body,
    const_fn,
    const_result,
    conv,
    fn_type_of,
    func_dep,
    graft,
    handle_methods,
    handle_type,
    mk,
    ptr_at,
    self_v,
    str_,
    ty,
    up,
)

FILE = "recv-test-lib-llvm.atz"
METHODS = ["add", "get", "mk"]
KINDS = {"add": ("mut", "value"), "get": ("shared", "value"), "mk": ("shared", "borrow")}
# A dependency body is staged in the const function's host body: a host local is one stage up, a module binding two.
BODY_HOST = 1
BODY_MOD = 2


def _cell(e, ptr):
    """The cell of the block `ptr` (a `pv`, the representation: the void pointer every handle keeps), as an i32."""
    return ptr_at(e, conv(e, up(e, e.v("ptr_cast"), BODY_HOST), ptr, up(e, e.v("pi32"), BODY_HOST)), e.n(0))


def _dep(e, name, params, param_types, ret, *body_):
    """Host statement: the dependency `name` over the host-local types `param_types`/`ret`, bound as `name`."""
    lib = e.lower(e.v("lib"))
    return e.let(
        name,
        func_dep(
            e,
            e.fld(lib, "h_func_dep"),
            e.s(name),
            params,
            fn_type_of(e, lib, [e.v(t_) for t_ in param_types], e.v(ret)),
            e.stage(e.seq(*body_)),
        ),
    )


def _setup(e, out, tg):
    """In the const function's host body: the dependencies, the handle value, the owned type and the result."""
    for name in ["i32", "void", "ptr_cast", "pv", "pi32"]:
        out.append(e.let(name, e.lower(e.v(name))))
    out.append(
        _dep(
            e,
            "m_new",
            [],
            [],
            "pv",
            e.let("__p", tg.malloc(e, e.n(4), BODY_MOD)),
            e.mb.set(_cell(e, e.v("__p")), e.mb.as_(e.n(1), up(e, e.v("i32"), BODY_HOST))),
            e.ret(e.v("__p")),
        )
    )
    out.append(_dep(e, "m_free", ["self"], ["pv"], "void", tg.free(e, e.v("self"), BODY_MOD)))
    out.append(_dep(e, "m_get", ["self"], ["pv"], "i32", e.ret(_cell(e, e.v("self")))))
    out.append(e.let("m_late", e.map_new(str_(e), e.mb.eval_value())))
    out.append(
        e.let(
            "raw",
            e.mb.as_(
                mk(
                    e,
                    "ct",
                    p("floor", floor_none(e)),
                    p("pv", e.v("pv")),
                    p("m_get", e.v("m_get")),
                    p("m_late", e.v("m_late")),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    out.append(
        e.let(
            "owned_r",
            e.call(
                e.lower(e.fld(e.v("destructor"), "h_owning")),
                e.rec(
                    p("under", e.v("raw")),
                    p("destroy", e.stage(e.call(e.lower(e.v("m_free")), e.mb.as_(e.v("self"), e.lower(e.v("pv")))))),
                    p("new", e.v("m_new")),
                ),
            ),
        )
    )
    out.append(e.let("ref_t", e.fld(e.v("owned_r"), "ref")))
    # the referenced cell's value through its own `get` (a `shared`-self method on the borrow)
    out.append(
        _dep(
            e,
            "m_add",
            ["self", "other"],
            ["pv", "ref_t"],
            "void",
            e.mb.set(
                _cell(e, e.v("self")),
                e.mb.operator_add(_cell(e, e.v("self")), e.call(e.fld(e.v("other"), "get"), e.tup())),
            ),
        )
    )
    out.append(e.call_m(e.v("m_late"), "put", e.tup(e.s("add"), e.v("m_add"))))
    out.append(e.call_m(e.v("m_late"), "put", e.tup(e.s("new"), e.fld(e.v("owned_r"), "new"))))
    out.append(const_result(e, ("new", e.fld(e.v("owned_r"), "new")), ("ref", e.v("ref_t"))))


def module(e):
    tg = TargetLlvm()
    x = []
    tg.imports(e, x, heap=True)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    for name in ["i32", "void", "ptr_cast", "ptr_to_int"]:
        x.append(e.let(name, e.fld(e.v("lib"), name)))
    x.append(e.let("pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("void"))))
    x.append(e.let("pi32", e.call(e.fld(e.v("lib"), "ptr"), e.v("i32"))))
    fields = [
        p("floor", e.fld(e.v("destructor"), "floor_t")),
        p("pv", ty(e)),
        p("m_get", e.mb.eval_value()),
        p("m_late", e.map_type(str_(e), e.mb.eval_value())),
    ]
    handle_type(
        e,
        x,
        "ct",
        "ct_m",
        "recv cell",
        fields,
        {},
        METHODS,
        under="pv",
        kinds=KINDS,
        extra_dispatch=[levels_dispatch(e)],
    )
    levels_impl(e, x, "ct")

    def method_body(name):
        if name == "add":
            return e.call(
                e.lower(e.call_m(e.v("m_late"), "get", e.s("add"))), e.tup(self_v(e, "pv"), graft(e, a(e, "argument")))
            )
        if name == "get":
            return e.call(e.lower(e.v("m_get")), self_v(e, "pv"))
        if name == "mk":
            return e.call(e.lower(e.call_m(e.v("m_late"), "get", e.s("new"))), e.tup())
        raise AssertionError(name)

    handle_methods(e, x, "ct", "ct_m", fields, METHODS, method_body)
    parts = []
    _setup(e, parts, tg)
    const_fn(e, x, "cell_b", "recv.cell", body(e, *parts))
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("cell", e.fld(e.v("cell_b"), "func")))))
    return x
