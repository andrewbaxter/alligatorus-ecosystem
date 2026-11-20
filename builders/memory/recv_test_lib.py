"""recv-test-lib-llvm.atz: a test library (recv-test's): a kinded owned handle whose `mut`-self method takes a tracked
borrow of its own type. `recv.new()` yields an owned cell (destructor-sys's `owning`: a heap i32 holding 1) of the
handle type `ct` (target_mb's `handle_type` over `ptr(i32)`); `recv.ref` is the handle's shared borrow type
(lifetimes `ref_type`). On a cell: `get()` (`shared` self) is its value, `add(o)` (`mut` self; `o` a `recv.ref`) adds
the referenced cell's value into it. `x.add(y as ref)` over two cells is fine; `x.add(x as ref)` must be refused by the
tracker (lifetimes.atz `activation_check`: an argument holding a borrow of the receiver's root while the receiver is
promoted to mutable for the call), not by a type error. The method dependencies (`m_add`, `m_get`) are module
bindings declared after the handle type (the `add` dependency's type names the borrow of the handle, made from the
handle type) and declared before the method bodies that call them (a staged body resolves its names where it is
written)."""

from ..apps import typed_func_dep
from ..core import values
from ..eco_mb import p
from ..memory import destructor, lifetimes
from ..memory.destructor import levels_dispatch, levels_impl
from ..target_mb import (
    TargetLlvm,
    a,
    bind_value_aspects,
    conv,
    graft,
    handle_methods,
    handle_type,
    ptr_at,
    self_v,
    ty,
    up,
)

FILE = "recv-test-lib-llvm.atz"
METHODS = ["add", "get"]
KINDS = {"add": ("mut", "value"), "get": ("shared", "value")}
# A method body is staged in the call's host body: a module binding is two stages up; a dependency body one.
BODY_MOD = 2
BODY_DEP = 1


def module(e):
    tg = TargetLlvm()
    x = []
    tg.imports(e, x, heap=True)
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    x.append(e.let("lt", e.import_local("lifetimes", lifetimes.FILE)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    for name in ["i32", "void", "ptr_cast", "ptr_to_int"]:
        x.append(e.let(name, e.fld(e.v("lib"), name)))
    x.append(e.let("pv", e.call(e.fld(e.v("lib"), "ptr"), e.v("i32"))))
    fields = [p("floor", e.fld(e.v("destructor"), "floor_t")), p("pv", ty(e))]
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

    x.append(e.finish(e.v("d")))
    x.append(
        e.let(
            "raw",
            e.mb.as_(
                e.call(
                    e.fld(e.v("ct"), "new"),
                    e.rec(p("floor", e.opt_none(e.fld(e.v("destructor"), "floor_rec_t"))), p("pv", e.v("pv"))),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    x.append(e.let("ref_t", e.call(e.fld(e.v("lt"), "ref_type"), e.v("raw"))))

    def dep(name, params, param_types, ret, *body):
        return typed_func_dep(e, e.v("lib"), name, params, param_types, ret, e.seq(*body))

    def cell(ptr):
        return ptr_at(e, ptr, e.n(0))

    x.append(
        dep(
            "m_new",
            [],
            [],
            "pv",
            e.let(
                "__p",
                conv(e, up(e, e.v("ptr_cast"), BODY_DEP), tg.malloc(e, e.n(4), BODY_DEP), up(e, e.v("pv"), BODY_DEP)),
            ),
            e.mb.set(cell(e.v("__p")), e.mb.as_(e.n(1), up(e, e.v("i32"), BODY_DEP))),
            e.ret(e.v("__p")),
        )
    )
    x.append(dep("m_free", ["self"], ["pv"], "void", tg.free(e, e.v("self"), BODY_DEP)))
    x.append(dep("m_get", ["self"], ["pv"], "i32", e.ret(cell(e.v("self")))))
    # the referenced cell's value through its own `get` (a `shared`-self method on the borrow)
    x.append(
        dep(
            "m_add",
            ["self", "other"],
            ["pv", "ref_t"],
            "void",
            e.mb.set(
                cell(e.v("self")),
                e.mb.operator_add(cell(e.v("self")), e.call(e.fld(e.v("other"), "get"), e.tup())),
            ),
        )
    )

    def method_body(name):
        if name == "add":
            return e.call(up(e, e.v("m_add"), BODY_MOD), e.tup(self_v(e, "pv"), graft(e, a(e, "argument"))))
        if name == "get":
            return e.call(up(e, e.v("m_get"), BODY_MOD), self_v(e, "pv"))
        raise AssertionError(name)

    handle_methods(e, x, "ct", "ct_m", fields, METHODS, method_body)
    x.append(
        e.let(
            "owned_r",
            e.call(
                e.fld(e.v("destructor"), "owning"),
                e.rec(
                    p("under", e.v("raw")),
                    p("destroy", e.stage(e.call(e.lower(e.v("m_free")), e.mb.as_(e.v("self"), e.lower(e.v("pv")))))),
                    p("new", e.v("m_new")),
                ),
            ),
        )
    )
    x.append(e.ret(e.rec(p("new", e.fld(e.v("owned_r"), "new")), p("ref", e.v("ref_t")))))
    return x
