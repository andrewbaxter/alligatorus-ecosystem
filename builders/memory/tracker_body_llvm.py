"""tracker-body-test.atz: an llvm app whose `main` loops over owned heap blocks (destructor.atz), borrowing one
and branching, and calls `mk`, a function with owned blocks and a branch of its own, compiled at that first call,
inside main's body. The borrow tracker's state is each root binding's own: `mk`'s bindings and branches leave
main's bindings as they were, so main's next fresh binding and its branch are checked against main's own.
Its exit status is 0. ERR_BORROW borrows a block of main's right after that first call and moves the block out
while the borrow is alive, which must fail to compile: the borrow is main's, on main's binding, whatever `mk`'s
compile did meanwhile."""

from ..llvm.kit import Kit
from ..eco_mb import entry
from . import destructor
from ..root_mode import APP, platform_let, root_mode_finish

LOOP = "loop"
ERR_BORROW = "err_borrow"


def module(builder, mode=LOOP):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    use = builder.use
    top.append(builder.let("ll", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(
        builder.let(
            "blk_r",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("t_pv")), entry("destroy", builder.stage(kit.lib("c", "free", use("self"))))
                ),
            ),
        )
    )
    top.append(builder.let("own_blk", builder.field(use("blk_r"), "own")))
    top.append(builder.let("blk_ref", builder.field(use("blk_r"), "ref")))
    top.append(builder.let("main_fn_t", kit.fn_t([], "t_i32")))

    def block():
        return builder.module_builder.as_(kit.lib("c", "malloc", kit.num(8, "t_usize")), kit.lo("own_blk"))

    kit.dep(top, "peek", ["b"], ["blk_ref"], "t_void", kit.ret())
    kit.dep(
        top,
        "mk",
        ["n"],
        ["t_i32"],
        "t_i32",
        builder.let("c1", block()),
        kit.if_(kit.gt(use("n"), builder.number(1)), builder.let("c2", block()), kit.call("peek", use("c2"))),
        kit.call("peek", use("c1")),
        kit.ret(use("n")),
    )
    if mode == ERR_BORROW:
        body = builder.sequence(
            builder.let("a", block()),
            builder.let("r", kit.call("mk", kit.num(2, "t_i32"))),
            builder.let("ra", builder.module_builder.as_(use("a"), kit.lo("blk_ref"))),
            builder.let("stolen", builder.call(builder.field(use("a"), "move"), builder.tuple())),
            kit.call("peek", use("ra")),
            builder.return_(kit.num(0, "t_i32")),
        )
    else:
        body = None
    body = body or builder.sequence(
        builder.let("a", block()),
        builder.let("i", kit.num(0, "t_i32")),
        kit.loop(
            "rounds",
            builder.let("b", block()),
            builder.let("ra", builder.module_builder.as_(use("a"), kit.lo("blk_ref"))),
            builder.let("r", kit.call("mk", use("i"))),
            builder.let("q", block()),
            kit.if_(kit.ge(use("r"), builder.number(3)), kit.brk("rounds")),
            kit.call("peek", use("q")),
            kit.call("peek", use("b")),
            kit.set(use("i"), kit.add(use("i"), builder.number(1))),
        ),
        builder.return_(kit.num(0, "t_i32")),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    entry("mod", use("ll")),
                    entry("params", builder.tuple()),
                    entry("ty", use("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), use("ll")))
    return top
