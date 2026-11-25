"""jvm-asm-fail-<kind>.atz: a class jvm_asm.atz refuses, one module per refusal, each a `build_fail` test
(tests/jvm/jvm-asm-fail-<kind>.att). `limit`: a method whose code is longer than 65535 bytes, the assembler's
captured error (`error_type`) caught and reported; `unmarked`: a jump to a label that is never marked (a panic);
`dead`: an instruction after a `return` that nothing reaches (a panic)."""

from ..source_builder import entry
from . import asm

MAJOR = 65
LIMIT = "limit"
UNMARKED = "unmarked"
DEAD = "dead"
NOPS = 70000


def module(builder, kind):
    str_t = builder.module_builder.types_string()
    asm_ = lambda *fs: builder.field(builder.use("asm"), *fs)  # noqa: E731
    op = lambda name: builder.field(builder.use("ops"), name)  # noqa: E731

    def m(name, arg):
        return builder.call_method(builder.use("m"), name, arg)

    def opc(name):
        return m("op", op(name))

    if kind == LIMIT:
        insns = [
            builder.let("i", builder.int_of(0)),
            builder.module_builder.labeled(
                "nops",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.not_(builder.module_builder.operator_lt(builder.use("i"), builder.int_of(NOPS))),
                            builder.module_builder.return_label("nops"),
                        ),
                        opc("nop"),
                        builder.increment(builder.use("i")),
                    )
                ),
            ),
            opc("return"),
        ]
    elif kind == UNMARKED:
        insns = [
            builder.let("l", m("label", builder.tuple())),
            m("jump", builder.tuple(op("goto"), builder.use("l"))),
            opc("return"),
        ]
    elif kind == DEAD:
        insns = [opc("return"), opc("iconst_0"), opc("pop"), opc("return")]
    else:
        raise ValueError(kind)
    body = [
        builder.let(
            "c",
            builder.call(
                asm_("class_new"),
                builder.record(
                    entry("name", builder.string("Main")),
                    entry("super_name", builder.string("java/lang/Object")),
                    entry("interfaces", builder.list_new(str_t)),
                    entry(
                        "flags",
                        builder.module_builder.operator_or(
                            builder.field(builder.use("access"), "public"),
                            builder.field(builder.use("access"), "super"),
                        ),
                    ),
                    entry("major", builder.int_of(MAJOR)),
                    entry("supers", builder.map_new(str_t, str_t)),
                ),
            ),
        ),
        builder.let(
            "m",
            builder.call_method(
                builder.use("c"),
                "method",
                builder.record(
                    entry("name", builder.string("run")),
                    entry("desc", builder.string("()V")),
                    entry(
                        "flags",
                        builder.module_builder.operator_or(
                            builder.field(builder.use("access"), "public"),
                            builder.field(builder.use("access"), "static"),
                        ),
                    ),
                ),
            ),
        ),
        *insns,
        builder.return_(builder.field(builder.call_method(builder.use("c"), "bytes", builder.tuple()), "len")),
    ]
    block = [
        builder.let("asm", builder.import_local("asm", asm.FILE)),
        builder.let("ops", builder.field(builder.use("asm"), "ops")),
        builder.let("access", builder.field(builder.use("asm"), "access")),
        builder.return_(
            builder.module_builder.try_catch_finally(
                builder.sequence(*body),
                (
                    "err",
                    asm_("error_type"),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("assembler error: "), builder.field(builder.use("err"), "message")
                        )
                    ),
                ),
                None,
            )
        ),
    ]
    return [builder.let("k", builder.lower(builder.sequence(*block))), builder.return_(builder.use("k"))]
