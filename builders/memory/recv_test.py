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


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode):
    setup = []
    llvm_setup(builder, setup)
    setup.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    top = []
    printf = llvm_top(builder, top, setup)
    top.append(builder.let("recv", builder.import_local("recv", "recv-test-lib-llvm.atz")))
    top.append(builder.let("ct", builder.call(builder.field(builder.use("recv"), "cell"), builder.tuple())))
    for field in ["new", "ref"]:
        top.append(builder.let("ct_" + field, builder.field(builder.use("ct"), field)))
    check = llvm_check(builder, printf, lambda name: _lower_use(builder, name))

    def new():
        return builder.call(_lower_use(builder, "ct_new"), builder.tuple())

    def as_ref(name):
        return builder.module_builder.as_(builder.use(name), _lower_use(builder, "ct_ref"))

    def method(receiver, name, *arguments):
        return builder.call(
            builder.field(builder.use(receiver), name),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    if mode == APP:
        body = llvm_fails_body(
            builder,
            [
                builder.let("x", new()),
                builder.let("y", new()),
                method("x", "add", as_ref("y")),
                check(
                    builder.equal(
                        method("x", "get"), builder.module_builder.as_(builder.number(2), _lower_use(builder, "t_i32"))
                    )
                ),
            ],
            lambda name: _lower_use(builder, name),
        )
    elif mode == ERR:
        body = builder.sequence(
            builder.let("x", new()),
            method("x", "add", as_ref("x")),
            builder.return_(builder.module_builder.as_(builder.number(0), _lower_use(builder, "t_i32"))),
        )
    elif mode == ERR_BORROW:
        body = builder.sequence(
            builder.let("x", new()),
            builder.let("y", method("x", "mk")),
            builder.return_(builder.module_builder.as_(builder.number(0), _lower_use(builder, "t_i32"))),
        )
    else:
        raise AssertionError(mode)
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
