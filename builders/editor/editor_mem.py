"""editor-mem.atz: raw memory for the editor protocol's buffers the ide hands over and takes back (llvm target;
dependencies): `mem_alloc(n)` is a pointer to `n` zeroed bytes (libc's `calloc`; an allocation that fails traps),
`mem_free(a)` frees one."""

from .. import target_mb as tm
from ..llvm.kit import Kit
from ..wasm.kit import library

FILE = "editor-mem.atz"

EXPORTS = ["mem_alloc", "mem_free"]


def module(e):
    k = Kit(e)
    x = []
    k.bind(x)
    x.append(e.let("libc", e.import_local("libc", "libc-2.42.atz")))
    k.dep(
        x,
        "mem_alloc",
        ["n"],
        ["t_i32"],
        "t_pu8",
        k.ret(
            k.cast(
                tm.alloc_or_trap(
                    e,
                    k.lib("libc", "calloc", k.numc(e.v("n"), "t_usize"), k.num(1, "t_usize")),
                    k.lof("llvm", "ptr_to_int"),
                    k.lo("t_isize"),
                    k.trap(),
                ),
                "t_pu8",
            )
        ),
    )
    k.dep(x, "mem_free", ["a"], ["t_pu8"], "t_void", k.lib("libc", "free", k.cast(e.v("a"), "t_pv")))
    return library(e, x, [], EXPORTS)
