"""recv-test.atz: an llvm app over recv-test-lib-llvm.atz (a kinded owned handle whose `mut`-self method `add` takes
a shared borrow of its own type): `x = new(); y = new(); x.add(y as ref)` over two roots, then `x.get()` is 2; exits
with the number of failed checks (`fail N` each).
recv-test-err.atz (mode `err`) must fail to build: `x.add(x as ref)`, the receiver's own root held shared by the
argument while the receiver is promoted to mutable for the call (lifetimes.atz `activation_check`).
recv-test-err-borrow.atz (mode `errb`) must fail to build: `x.mk()`, a borrow-result method whose body yields a new
owned cell by value (not a place of the receiver: lifetimes.atz `h_wrap` reports it, instead of panicking)."""

from ..llvm.app import llvm_check, llvm_fails_body, llvm_setup, llvm_top
from ..root_mode import APP, root_mode_finish

ERR = "err"
ERR_BORROW = "errb"


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, mode):
    setup = []
    llvm_setup(e, setup)
    setup.append(
        e.let(
            "main_fn_t",
            e.call(e.fld(e.v("llvm"), "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32")))),
        )
    )
    top = []
    printf = llvm_top(e, top, setup)
    top.append(e.let("recv", e.import_local("recv", "recv-test-lib-llvm.atz")))
    top.append(e.let("ct", e.call(e.fld(e.v("recv"), "cell"), e.tup())))
    for f in ["new", "ref"]:
        top.append(e.let("ct_" + f, e.fld(e.v("ct"), f)))
    check = llvm_check(e, printf, lambda name: _lo(e, name))

    def new():
        return e.call(_lo(e, "ct_new"), e.tup())

    def as_ref(name):
        return e.mb.as_(e.v(name), _lo(e, "ct_ref"))

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    if mode == APP:
        body = llvm_fails_body(
            e,
            [
                e.let("x", new()),
                e.let("y", new()),
                method("x", "add", as_ref("y")),
                check(e.eq(method("x", "get"), e.mb.as_(e.n(2), _lo(e, "t_i32")))),
            ],
            lambda name: _lo(e, name),
        )
    elif mode == ERR:
        body = e.seq(e.let("x", new()), method("x", "add", as_ref("x")), e.ret(e.mb.as_(e.n(0), _lo(e, "t_i32"))))
    elif mode == ERR_BORROW:
        body = e.seq(e.let("x", new()), e.let("y", method("x", "mk")), e.ret(e.mb.as_(e.n(0), _lo(e, "t_i32"))))
    else:
        raise AssertionError(mode)
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
