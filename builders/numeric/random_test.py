"""random-test.atz: an llvm app (built for Linux and WASI, a file per triple) printing random-llvm.atz's first
three states after the seed 1 (one per line, the text library's `int_text`) and `ok` when each state's `r_unit` lies
in [0, 1)."""

from ..llvm.kit import Kit
from . import random, text_llvm, text_test_llvm

SEED = 1
STEPS = 3


def module(builder):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    kit.text(top, "newline", "\n")
    kit.text(top, "ok_text", "ok")
    kit.text(top, "bad_text", "bad")
    use = builder.use

    def line(text):
        return text_test_llvm.line(builder, kit, text)

    def string_constant(name):
        return text_test_llvm.string_constant(builder, kit, name)

    def i32(number):
        return kit.num(number, "t_i32")

    body = [
        builder.let("out", kit.call("bytes_new", builder.tuple())),
        builder.let("state", i32(SEED)),
        builder.let("good", i32(1)),
    ]
    for _ in range(STEPS):
        body.append(builder.module_builder.set(use("state"), kit.lib("random", "r_next", use("state"))))
        body.append(
            line(kit.lib("text", "int_text", builder.module_builder.as_(use("out"), kit.lo("bytes_mut")), use("state")))
        )
        body.append(builder.let("unit", kit.lib("random", "r_unit", use("state"))))
        body.append(
            kit.if_(
                kit.or_(kit.lt(use("unit"), builder.number(0.0)), kit.ge(use("unit"), builder.number(1.0))),
                builder.module_builder.set(use("good"), i32(0)),
            )
        )
    body.append(
        line(
            kit.if_else(kit.ne(use("good"), builder.number(0)), string_constant("ok_text"), string_constant("bad_text"))
        )
    )
    imports = [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS), ("random", random.FILE, [])]
    return text_test_llvm.app_main(builder, kit, top, imports, body)
