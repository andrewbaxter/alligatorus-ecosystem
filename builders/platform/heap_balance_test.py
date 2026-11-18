"""heap-balance-test.atz / heap-balance-test-leak.atz: platform-linux.atz's heap balance check. The balanced app goes
through every counting rule (`malloc`, `calloc`, `realloc(NULL, n)`, a moving `realloc`, `realloc(p, 0)`, `free` of
each block, `free(NULL)`) and exits 0; the leaking one keeps one `malloc` block live past `main`, and the check exits
86. Each block is passed to `write(1, p, 0)` (writes nothing) so the optimizer keeps the allocation."""

from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish


def module(e, leak=False):
    k = Kit(e)
    top = []
    k.bind(top)
    v = e.v
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("c", e.import_local("libc", "libc-2.42.atz")))
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))

    def size(n):
        return k.num(n, "t_usize")

    def keep(name):
        return k.lib("c", "write", k.i32(1), v(name), size(0))

    if leak:
        body = [e.let("p", k.lib("c", "malloc", size(8))), keep("p")]
    else:
        body = [
            e.let("p", k.lib("c", "malloc", size(8))),
            keep("p"),
            k.lib("c", "free", v("p")),
            e.let("q", k.lib("c", "calloc", size(4), size(8))),
            keep("q"),
            k.lib("c", "free", v("q")),
            e.let("r", k.lib("c", "realloc", k.null(), size(8))),
            keep("r"),
            k.set(v("r"), k.lib("c", "realloc", v("r"), size(4096))),
            keep("r"),
            e.let("s", k.lib("c", "realloc", v("r"), size(0))),
            keep("s"),
            k.lib("c", "free", k.null()),
        ]
    body.append(e.ret(k.i32(0)))
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", v("ll")),
                    e.p("params", e.tup()),
                    e.p("ty", v("main_fn_t")),
                    e.p("body", e.stage(e.seq(*body))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, v("platform"), v("ll")))
    return top
