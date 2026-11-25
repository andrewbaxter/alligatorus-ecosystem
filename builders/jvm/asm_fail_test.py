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
    string_type = builder.module_builder.types_string()
    assembler = lambda *fs: builder.field(builder.use("assembler"), *fs)  # noqa: E731
    opcode = lambda name: builder.field(builder.use("ops"), name)  # noqa: E731

    def method_call(name, argument):
        return builder.call_method(builder.use("m"), name, argument)

    def opcode_instruction(name):
        return method_call("op", opcode(name))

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
                        opcode_instruction("nop"),
                        builder.increment(builder.use("i")),
                    )
                ),
            ),
            opcode_instruction("return"),
        ]
    elif kind == UNMARKED:
        insns = [
            builder.let("l", method_call("label", builder.tuple())),
            method_call("jump", builder.tuple(opcode("goto"), builder.use("l"))),
            opcode_instruction("return"),
        ]
    elif kind == DEAD:
        insns = [
            opcode_instruction("return"),
            opcode_instruction("iconst_0"),
            opcode_instruction("pop"),
            opcode_instruction("return"),
        ]
    else:
        raise ValueError(kind)
    body = [
        builder.let(
            "c",
            builder.call(
                assembler("class_new"),
                builder.record(
                    entry("name", builder.string("Main")),
                    entry("super_name", builder.string("java/lang/Object")),
                    entry("interfaces", builder.list_new(string_type)),
                    entry(
                        "flags",
                        builder.module_builder.operator_or(
                            builder.field(builder.use("access"), "public"),
                            builder.field(builder.use("access"), "super"),
                        ),
                    ),
                    entry("major", builder.int_of(MAJOR)),
                    entry("supers", builder.map_new(string_type, string_type)),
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
        builder.let("assembler", builder.import_local("assembler", asm.FILE)),
        builder.let("ops", builder.field(builder.use("assembler"), "ops")),
        builder.let("access", builder.field(builder.use("assembler"), "access")),
        builder.return_(
            builder.module_builder.try_catch_finally(
                builder.sequence(*body),
                (
                    "err",
                    assembler("error_type"),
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
