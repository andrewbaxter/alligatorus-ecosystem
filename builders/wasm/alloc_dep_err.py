"""alloc-dep-err-float.atz / alloc-dep-err-str.atz: modules that must fail to build: `wasm.alloc_dep` given a size
that is not an integer (2.5, then a string): the host function's `int` parameter refuses the argument with a captured
conversion error (a non-integral constant is never truncated).
"""

FLOAT = "float"
STR = "str"


def module(e, mode):
    top = []
    top.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
    size = e.n(2.5) if mode == FLOAT else e.s("big")
    top.append(
        e.let(
            "blk",
            e.call(
                e.fld(e.v("wasm"), "alloc_dep"),
                e.rec(e.p("name", e.s("blk")), e.p("size", size)),
            ),
        )
    )
    top.append(e.ret(e.v("blk")))
    return top
