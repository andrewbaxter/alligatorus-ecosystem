"""owned-returns-test.atz: a function returning an owned heap block (destructor.atz) from two returns, the
caller binding the result of a call through each and letting both drop; both returns convert to the one declared
type. The block's destroy counts into a global; the app exits with the count less the two expected destroys (0)."""

from ..llvm.kit import Kit
from ..eco_mb import entry
from ..root_mode import APP, platform_let, root_mode_finish
from . import destructor

EXPECTED_DESTROYS = 2


def module(builder):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    use = builder.use
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    kit.global_(top, "destroys", "t_i32")

    def destroys():
        return kit.at(kit.gptr("destroys"))

    top.append(
        builder.let(
            "block_parts",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("t_pointer_void")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.sequence(
                                kit.lib("c", "free", use("self")),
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
    top.append(builder.let("main_function_type", kit.fn_t([], "t_i32")))

    def fresh():
        return builder.module_builder.as_(kit.lib("c", "malloc", kit.num(8, "t_usize")), kit.lo("owned_block"))

    kit.dep(
        top,
        "two",
        ["selector"],
        ["t_i32"],
        "block_type",
        kit.if_(builder.equal(use("selector"), builder.number(0)), kit.ret(fresh())),
        kit.ret(fresh()),
    )
    body = builder.sequence(
        builder.sequence(
            builder.let("first", kit.call("two", kit.num(0, "t_i32"))),
            builder.let("second", kit.call("two", kit.num(1, "t_i32"))),
        ),
        builder.return_(kit.sub(destroys(), builder.number(EXPECTED_DESTROYS))),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    entry("mod", use("llvm_module")),
                    entry("params", builder.tuple()),
                    entry("ty", use("main_function_type")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), use("llvm_module")))
    return top
