"""public-test.atz: an llvm app over the public memory surface alone (destructor.atz, lifetimes.atz, a container
library's owning constructor): an owned vec made by its constructor, filled, read through its shared and mutable
borrow types (the vec type's `ref`/`mut`) and dropped at the end; the exit status is the number of failed
checks. Its builder is not one of registry.py's `SYS_IMPORTERS`: it could not import the sys files.

ERR_<name> builds one use of the sys-only surface, which the public surface refuses (the build fails): adopting a
raw value as an owned one (`adopt`: `destructor.adopt` of the vec type), making an owned type over a raw under
(`type`: `destructor.type`), and reading the raw pointer out of an owned vec (`raw`: `v.raw()`) or giving up its
ownership (`forget`: `v.forget()`), the fields only the sys surface's keys name."""

from ..llvm.app import llvm_check, llvm_fails_body, llvm_setup, llvm_top, main_func
from ..root_mode import APP, root_mode_finish

ERR_STEPS = ["adopt", "type", "raw", "forget"]


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, mode=APP):
    err = mode[4:] if mode.startswith("err_") else None
    setup = []
    llvm_setup(e, setup)
    setup.append(e.let("t_void", e.fld(e.v("llvm"), "void")))
    setup.append(e.let("t_pv", e.call(e.fld(e.v("llvm"), "ptr"), e.v("t_void"))))
    setup.append(
        e.let("main_fn_t", e.call(e.fld(e.v("llvm"), "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32")))))
    )
    setup.append(e.let("destructor", e.import_local("destructor", "destructor.atz")))
    setup.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes.atz")))
    setup.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    setup.append(e.let("ints", e.call(e.fld(e.v("vec"), "type"), e.v("t_i32"))))
    for f in ["type", "new", "ref", "mut"]:
        setup.append(e.let("ints_" + f, e.fld(e.v("ints"), f)))
    if err == "adopt":
        setup.append(e.let("ints_own", e.call(e.fld(e.v("destructor"), "adopt"), e.v("ints_type"))))
    elif err == "type":
        setup.append(
            e.let(
                "blk",
                e.call(
                    e.fld(e.v("destructor"), "type"),
                    e.rec(e.p("under", e.v("t_pv")), e.p("destroy", e.stage(e.tup()))),
                ),
            )
        )
    top = []
    printf = llvm_top(e, top, setup)
    check = llvm_check(e, printf, lambda name: _lo(e, name))

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    stmts = [
        e.let("v", e.call(_lo(e, "ints_new"), e.tup())),
        method("v", "push", e.n(3)),
        method("v", "push", e.n(4)),
        e.seq(
            e.let("w", e.mb.as_(e.v("v"), _lo(e, "ints_mut"))),
            method("w", "push", e.n(5)),
        ),
        e.seq(
            e.let("r", e.mb.as_(e.v("v"), _lo(e, "ints_ref"))),
            check(e.eq(e.fld(e.v("r"), "len"), e.n(3))),
            check(e.eq(method("r", "at", e.n(2)), e.n(5))),
        ),
    ]
    if err == "raw":
        stmts.append(e.let("p", method("v", "raw", e.tup())))
    elif err == "forget":
        stmts.append(e.let("p", method("v", "forget", e.tup())))
    top.append(main_func(e, "ll", "main_fn_t", llvm_fails_body(e, stmts, lambda name: _lo(e, name))))
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
