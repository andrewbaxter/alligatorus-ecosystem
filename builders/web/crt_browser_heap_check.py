"""crt_browser_heap_check.atz: crt_browser.atz (crt_browser.Crt) with the heap balance check's counting, the runtime
platform_browser_heap_check.atz links. dlmalloc is compiled under `USE_DL_PREFIX` (`dlmalloc`, `dlfree`, ...) and
`malloc`, `calloc`, `realloc` and `free` are defined in llvm code over them (platform/heap_check.py
`counting_functions`, the rule platform_linux_heap_check.atz counts by), counting the live blocks in `heap_live`,
exported to the host as `heap_live()`: a test reads it at its end point. A link-time `--wrap` cannot count dlmalloc:
wasm-ld wraps the references inside its own object too (its `calloc` calls `malloc`)."""

from ..libc import libc_core
from ..platform import heap_check
from . import crt_browser

FILE = "crt_browser_heap_check.atz"


def module(builder):
    crt = crt_browser.Crt(builder)
    kit = crt.kit
    for name in heap_check.HEAP_FUNCTIONS:
        extern = next(candidate for candidate in libc_core.EXTERNS if candidate.name == name)
        crt.extern("dl" + name, "dl" + name, extern.parameters, extern.result)
    crt.global_zeroed("heap_live", "type_i32")
    live = kit.at(kit.global_pointer("heap_live"))
    for name, parameters, statements in heap_check.counting_functions(
        builder,
        kit,
        lambda name: "dl" + name,
        lambda delta: kit.set(live, kit.add(live, builder.number(delta))),
        kit.return_,
    ):
        crt.function(name, parameters, statements)
    crt.host_function("heap_live", kit.function_type([], "type_i32"), [kit.return_(live)])
    crt.dlmalloc_flags.append("-DUSE_DL_PREFIX")
    return crt.finish()
