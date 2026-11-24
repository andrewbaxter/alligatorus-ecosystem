"""tracker-body-test.atz: an llvm app whose `main` loops over owned heap blocks (destructor.atz), borrowing one
and branching, and calls `make_blocks`, a function with owned blocks and a branch of its own, compiled at that first
call, inside main's body. The borrow tracker's state is each root binding's own: `make_blocks`'s bindings and branches
leave main's bindings as they were, so main's next fresh binding and its branch are checked against main's own.
Its exit status is 0. ERROR_BORROW borrows a block of main's right after that first call and moves the block out
while the borrow is alive, which must fail to compile: the borrow is main's, on main's binding, whatever `make_blocks`'s
compile did meanwhile."""

from ..llvm.kit import Kit
from ..source_builder import entry
from . import destructor
from ..root_mode import APP, platform_let, root_mode_finish

LOOP = "loop"
ERROR_BORROW = "error_borrow"


def module(builder, mode=LOOP):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    use = builder.use
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("libc", builder.import_local("libc", "libc-hosted.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(
        builder.let(
            "block_parts",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("type_pointer_void")),
                    entry("destroy", builder.stage(kit.library_call("libc", "free", use("self")))),
                ),
            ),
        )
    )
    top.append(builder.let("owned_block", builder.field(use("block_parts"), "own")))
    top.append(builder.let("block_reference", builder.field(use("block_parts"), "ref")))
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))

    def block():
        return builder.module_builder.as_(
            kit.library_call("libc", "malloc", kit.number(8, "type_usize")), kit.lower_use("owned_block")
        )

    kit.dependency(top, "peek", ["block"], ["block_reference"], "type_void", kit.return_())
    kit.dependency(
        top,
        "make_blocks",
        ["number"],
        ["type_i32"],
        "type_i32",
        builder.let("first_block", block()),
        kit.if_(
            kit.greater(use("number"), builder.number(1)),
            builder.let("second_block", block()),
            kit.call("peek", use("second_block")),
        ),
        kit.call("peek", use("first_block")),
        kit.return_(use("number")),
    )
    if mode == ERROR_BORROW:
        body = builder.sequence(
            builder.let("outer_block", block()),
            builder.let("result", kit.call("make_blocks", kit.number(2, "type_i32"))),
            builder.let(
                "outer_reference", builder.module_builder.as_(use("outer_block"), kit.lower_use("block_reference"))
            ),
            builder.let("stolen", builder.call(builder.field(use("outer_block"), "move"), builder.tuple())),
            kit.call("peek", use("outer_reference")),
            builder.return_(kit.number(0, "type_i32")),
        )
    else:
        body = None
    body = body or builder.sequence(
        builder.let("outer_block", block()),
        builder.let("i", kit.number(0, "type_i32")),
        kit.loop(
            "rounds",
            builder.let("block", block()),
            builder.let(
                "outer_reference", builder.module_builder.as_(use("outer_block"), kit.lower_use("block_reference"))
            ),
            builder.let("result", kit.call("make_blocks", use("i"))),
            builder.let("other_block", block()),
            kit.if_(kit.greater_equal(use("result"), builder.number(3)), kit.break_("rounds")),
            kit.call("peek", use("other_block")),
            kit.call("peek", use("block")),
            kit.set(use("i"), kit.add(use("i"), builder.number(1))),
        ),
        builder.return_(kit.number(0, "type_i32")),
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
