"""owned-returns-test.atz: a function returning an owned heap block (destructor.atz) from two returns, the
caller binding the result of a call through each and letting both drop; both returns convert to the one declared
type. The block's destroy counts into a global; the app exits with the count less the two expected destroys (0)."""

from ..llvm.kit import Kit
from ..source_builder import entry
from ..root_mode import APP, platform_let, root_mode_finish
from . import destructor

EXPECTED_DESTROYS = 2


def module(builder):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    use = builder.use
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("libc", builder.import_local("libc", "libc-hosted.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    kit.global_zeroed(top, "destroys", "type_i32")

    def destroys():
        return kit.at(kit.global_pointer("destroys"))

    top.append(
        builder.let(
            "block_parts",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("type_pointer_void")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.sequence(
                                kit.library_call("libc", "free", use("self")),
                                kit.set(destroys(), kit.add(destroys(), builder.number(1))),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("block_type", builder.field(use("block_parts"), "type")))
    top.append(builder.let("owned_block", builder.field(use("block_parts"), "own")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))

    def fresh():
        return builder.module_builder.as_(
            kit.library_call("libc", "malloc", kit.number(8, "type_usize")), kit.lower_use("owned_block")
        )

    kit.dependency(
        top,
        "two",
        ["selector"],
        ["type_i32"],
        "block_type",
        kit.if_(builder.equal(use("selector"), builder.number(0)), kit.return_(fresh())),
        kit.return_(fresh()),
    )
    body = builder.sequence(
        builder.sequence(
            builder.let("first", kit.call("two", kit.number(0, "type_i32"))),
            builder.let("second", kit.call("two", kit.number(1, "type_i32"))),
        ),
        builder.return_(kit.subtract(destroys(), builder.number(EXPECTED_DESTROYS))),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("module", use("llvm_module")),
                    entry("parameters", builder.tuple()),
                    entry("type", use("main_function_type")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), use("llvm_module")))
    return top
