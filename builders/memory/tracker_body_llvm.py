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
    k = Kit(builder)
    top = []
    k.bind(top)
    v = builder.use
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(
        builder.let(
            "blk_r",
            builder.call(
                builder.field(v("destructor"), "type"),
                builder.record(
                    entry("under", v("t_pv")), entry("destroy", builder.stage(k.lib("c", "free", v("self"))))
                ),
            ),
        )
    )
    top.append(builder.let("own_blk", builder.field(v("blk_r"), "own")))
    top.append(builder.let("blk_ref", builder.field(v("blk_r"), "ref")))
    top.append(builder.let("main_fn_t", k.fn_t([], "t_i32")))

    def block():
        return builder.module_builder.as_(k.lib("c", "malloc", k.num(8, "t_usize")), k.lo("own_blk"))

    k.dep(top, "peek", ["b"], ["blk_ref"], "t_void", k.ret())
    k.dep(
        top,
        "mk",
        ["n"],
        ["t_i32"],
        "t_i32",
        builder.let("c1", block()),
        k.if_(k.gt(v("n"), builder.number(1)), builder.let("c2", block()), k.call("peek", v("c2"))),
        k.call("peek", v("c1")),
        k.ret(v("n")),
    )
    if mode == ERR_BORROW:
        body = builder.sequence(
            builder.let("a", block()),
            builder.let("r", k.call("mk", k.num(2, "t_i32"))),
            builder.let("ra", builder.module_builder.as_(v("a"), k.lo("blk_ref"))),
            builder.let("stolen", builder.call(builder.field(v("a"), "move"), builder.tuple())),
            k.call("peek", v("ra")),
            builder.return_(k.num(0, "t_i32")),
        )
    else:
        body = None
    body = body or builder.sequence(
        builder.let("a", block()),
        builder.let("i", k.num(0, "t_i32")),
        k.loop(
            "rounds",
            builder.let("b", block()),
            builder.let("ra", builder.module_builder.as_(v("a"), k.lo("blk_ref"))),
            builder.let("r", k.call("mk", v("i"))),
            builder.let("q", block()),
            k.if_(k.ge(v("r"), builder.number(3)), k.brk("rounds")),
            k.call("peek", v("q")),
            k.call("peek", v("b")),
            k.set(v("i"), k.add(v("i"), builder.number(1))),
        ),
        builder.return_(k.num(0, "t_i32")),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    entry("mod", v("ll")),
                    entry("params", builder.tuple()),
                    entry("ty", v("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), v("ll")))
    return top
