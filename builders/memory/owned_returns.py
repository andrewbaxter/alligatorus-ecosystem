"""owned-returns-test.atz: a function returning an owned heap block (destructor.atz) from two returns, the
caller binding the result of a call through each and letting both drop; both returns convert to the one declared
type. The block's destroy counts into a global; the app exits with the count less the two expected destroys (0)."""

from ..llvm.kit import Kit
from ..eco_mb import entry
from ..root_mode import APP, platform_let, root_mode_finish
from . import destructor

EXPECTED_DESTROYS = 2


def module(builder):
    k = Kit(builder)
    top = []
    k.bind(top)
    v = builder.use
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    k.global_(top, "destroys", "t_i32")

    def destroys():
        return k.at(k.gptr("destroys"))

    top.append(
        builder.let(
            "blk_r",
            builder.call(
                builder.field(v("destructor"), "type"),
                builder.record(
                    entry("under", v("t_pv")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.sequence(
                                k.lib("c", "free", v("self")), k.set(destroys(), k.add(destroys(), builder.number(1)))
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("blk_t", builder.field(v("blk_r"), "type")))
    top.append(builder.let("own_blk", builder.field(v("blk_r"), "own")))
    top.append(builder.let("main_fn_t", k.fn_t([], "t_i32")))

    def fresh():
        return builder.module_builder.as_(k.lib("c", "malloc", k.num(8, "t_usize")), k.lo("own_blk"))

    k.dep(
        top,
        "two",
        ["n"],
        ["t_i32"],
        "blk_t",
        k.if_(builder.equal(v("n"), builder.number(0)), k.ret(fresh())),
        k.ret(fresh()),
    )
    body = builder.sequence(
        builder.sequence(
            builder.let("a", k.call("two", k.num(0, "t_i32"))),
            builder.let("b", k.call("two", k.num(1, "t_i32"))),
        ),
        builder.return_(k.sub(destroys(), builder.number(EXPECTED_DESTROYS))),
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
