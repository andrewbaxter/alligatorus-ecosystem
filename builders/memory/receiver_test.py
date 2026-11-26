"""receiver_test.atz: an llvm app over receiver_test_library_llvm.atz (a kinded owned handle whose `mut`-self method
`add` takes a shared borrow of its own type): `first = new(); second = new(); first.add(second as ref)` over two roots,
then `first.get()` is 2; exits with the number of failed checks (`fail N` each). receiver_test_error.atz (mode `error`)
must fail to build: `first.add(first as ref)`, the receiver's own root held shared by the argument while the receiver is
promoted to mutable for the call (lifetimes.atz `activation_check`). receiver_test_error_borrow.atz (mode
`error_borrow`) must fail to build: `first.make()`, a borrow-result method whose body yields a new owned cell by value
(not a place of the receiver: lifetimes.atz `host_wrap` reports it, instead of panicking)."""

from ..llvm.app import llvm_check, llvm_fails_body, llvm_setup, llvm_top_start
from ..root_mode import APP, root_mode_finish

ERROR = "error"
ERROR_BORROW = "error_borrow"


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode):
    setup = []
    llvm_setup(builder, setup)
    setup.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    top = []
    printf = llvm_top_start(builder, top, setup)
    top.append(builder.let("recv", builder.import_local("recv", "receiver_test_library_llvm.atz")))
    top.append(builder.let("cell_parts", builder.call(builder.field(builder.use("recv"), "cell"), builder.tuple())))
    for field in ["new", "ref"]:
        top.append(builder.let("cell_" + field, builder.field(builder.use("cell_parts"), field)))
    check = llvm_check(builder, printf, lambda name: _lower_use(builder, name))

    def new():
        return builder.call(_lower_use(builder, "cell_new"), builder.tuple())

    def as_ref(name):
        return builder.module_builder.as_(builder.use(name), _lower_use(builder, "cell_ref"))

    def method(receiver, name, *arguments):
        return builder.call(
            builder.field(builder.use(receiver), name),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    if mode == APP:
        body = llvm_fails_body(
            builder,
            [
                builder.let("first", new()),
                builder.let("second", new()),
                method("first", "add", as_ref("second")),
                check(
                    builder.equal(
                        method("first", "get"),
                        builder.module_builder.as_(builder.number(2), _lower_use(builder, "type_i32")),
                    )
                ),
            ],
            lambda name: _lower_use(builder, name),
        )
    elif mode == ERROR:
        body = builder.sequence(
            builder.let("first", new()),
            method("first", "add", as_ref("first")),
            builder.return_(builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_i32"))),
        )
    elif mode == ERROR_BORROW:
        body = builder.sequence(
            builder.let("first", new()),
            builder.let("second", method("first", "make")),
            builder.return_(builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_i32"))),
        )
    else:
        raise AssertionError(mode)
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
