"""heap-balance-test.atz / heap-balance-test-leak.atz: platform-linux.atz's heap balance check. The balanced app goes
through every counting rule (`malloc`, `calloc`, `realloc(NULL, n)`, a moving `realloc`, `realloc(p, 0)`, `free` of
each block, `free(NULL)`) and exits 0; the leaking one keeps one `malloc` block live past `main`, and the check exits
86. Nothing reads a block: the optimizer, not knowing the heap functions, keeps every call (a leaked block nothing
reads is still counted)."""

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

    if leak:
        body = [k.lib("c", "malloc", size(8))]
    else:
        body = [
            e.let("p", k.lib("c", "malloc", size(8))),
            k.lib("c", "free", v("p")),
            e.let("q", k.lib("c", "calloc", size(4), size(8))),
            k.lib("c", "free", v("q")),
            e.let("r", k.lib("c", "realloc", k.null(), size(8))),
            k.set(v("r"), k.lib("c", "realloc", v("r"), size(4096))),
            k.lib("c", "realloc", v("r"), size(0)),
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
