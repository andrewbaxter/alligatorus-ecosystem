"""jvm_assembler_fail_<kind>.atz: a class jvm_assembler.atz refuses, one module per refusal, each a `build_fail` test
(tests/jvm/jvm_assembler_fail_<kind>.att). `limit`: a method whose code is longer than 65535 bytes, the assembler's
captured error (`error_type`) caught and reported; `unmarked`: a jump to a label that is never marked (a panic);
`dead`: an instruction after a `return` that nothing reaches (a panic)."""

from ..source_builder import entry
from . import assembler

MAJOR = 65
LIMIT = "limit"
UNMARKED = "unmarked"
DEAD = "dead"
NOPS = 70000


def module(builder, kind):
    string_type = builder.module_builder.types_string()
    assembler_field = lambda *path: builder.field(builder.use("assembler"), *path)  # noqa: E731
    opcode = lambda name: builder.field(builder.use("opcodes"), name)  # noqa: E731

    def method_call(name, argument):
        return builder.call_method(builder.use("method_builder"), name, argument)

    def opcode_instruction(name):
        return method_call("no_operand", opcode(name))

    if kind == LIMIT:
        instructions = [
            builder.let("i", builder.int_of(0)),
            builder.module_builder.labeled(
                "nop_loop",
                builder.module_builder.loop(
                    builder.sequence(
                        builder.if_only(
                            builder.not_(builder.module_builder.operator_lt(builder.use("i"), builder.int_of(NOPS))),
                            builder.module_builder.return_label("nop_loop"),
                        ),
                        opcode_instruction("nop"),
                        builder.increment(builder.use("i")),
                    )
                ),
            ),
            opcode_instruction("return"),
        ]
    elif kind == UNMARKED:
        instructions = [
            builder.let("label", method_call("label", builder.tuple())),
            method_call("jump", builder.tuple(opcode("goto"), builder.use("label"))),
            opcode_instruction("return"),
        ]
    elif kind == DEAD:
        instructions = [
            opcode_instruction("return"),
            opcode_instruction("iconst_0"),
            opcode_instruction("pop"),
            opcode_instruction("return"),
        ]
    else:
        raise ValueError(kind)
    body = [
        builder.let(
            "class_builder",
            builder.call(
                assembler_field("class_new"),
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
            "method_builder",
            builder.call_method(
                builder.use("class_builder"),
                "method",
                builder.record(
                    entry("name", builder.string("run")),
                    entry("descriptor", builder.string("()V")),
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
        *instructions,
        builder.return_(
            builder.field(builder.call_method(builder.use("class_builder"), "bytes", builder.tuple()), "len")
        ),
    ]
    block = [
        builder.let("assembler", builder.import_local("assembler", assembler.FILE)),
        builder.let("opcodes", builder.field(builder.use("assembler"), "opcodes")),
        builder.let("access", builder.field(builder.use("assembler"), "access")),
        builder.return_(
            builder.module_builder.try_catch_finally(
                builder.sequence(*body),
                (
                    "error",
                    assembler_field("error_type"),
                    builder.module_builder.panic(
                        builder.concatenate(
                            builder.string("assembler error: "), builder.field(builder.use("error"), "message")
                        )
                    ),
                ),
                None,
            )
        ),
    ]
    return [builder.let("result", builder.lower(builder.sequence(*block))), builder.return_(builder.use("result"))]
