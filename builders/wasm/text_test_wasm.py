"""text-test-wasm.atz: a WASI app printing text-wasm.atz's results, one per line: `int_text` of 0, 7, -7 and the
i32 extremes, then `int_parse` of "42", "-9", "", "-", "1x", "007", "2147483648", "-2147483648" and "-2147483649"
(the value's text, or `none`: out of range is none).
"""

from ..eco_mb import p
from . import text_wasm
from .kit import Kit
from .. import target_mb as tm

INTS = [0, 7, -7, 2147483647, -2147483648]
PARSES = [
    ("p42", "42"),
    ("pm9", "-9"),
    ("pe", ""),
    ("pm", "-"),
    ("p1x", "1x"),
    ("p007", "007"),
    ("pmax1", "2147483648"),
    ("pmin", "-2147483648"),
    ("pmin1", "-2147483649"),
]


def app_start(e, k, top, imports, body, extra=()):
    """A WASI app's module level: `wasm`, `wasi`, the module `m`, `fd_write` and `proc_exit`, the libraries
    `imports` ((binding, file, names) triples, each name bound from the library), the iov block, `extra`
    (module statements over all of those: dependencies the body calls) and the `_start` export over `body`
    (statements); returns the module's statements ending in the built app.
    """
    top.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
    top.append(e.let("m", e.call(e.fld(e.v("wasm"), "new"), e.tup())))
    top.append(e.let("t_pv", e.call(e.fld(e.v("wasm"), "ptr"), e.fld(e.v("wasm"), "void"))))
    top.append(e.let("t_pu8", e.call(e.fld(e.v("wasm"), "ptr"), e.v("t_u8"))))
    for bind, file, names in imports:
        top.append(e.let(bind, e.import_local(bind, file)))
        for n in names:
            top.append(e.let(n, e.fld(e.v(bind), n)))
    for name in ["fd_write", "proc_exit"]:
        top.append(e.let(name + "_t", e.fld(e.v("wasi"), name + "_t")))
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm"), "import_fn"),
                    e.rec(
                        p("module", e.fld(e.v("wasi"), "module")),
                        p("name", e.s(name)),
                        p("ty", e.v(name + "_t")),
                    ),
                ),
            )
        )
    top.append(e.let("start_t", k.fn_t([], "t_void")))
    # an iovec (pointer, length) at 0, the count written at 8
    k.block(top, "iov", 16)
    top.extend(extra)
    top.append(
        e.call(
            e.fld(e.v("wasm"), "export_fn"),
            e.rec(
                p("mod", e.v("m")),
                p("name", e.s("_start")),
                p("params", e.tup()),
                p("ty", e.v("start_t")),
                p("body", e.stage(e.seq(*body, k.call("proc_exit", e.n(0))))),
            ),
        )
    )
    top.append(e.ret(e.call(e.fld(e.v("wasm"), "build"), tm.module_must(e, e.call_m0(e.v("m"), "render")))))
    return top


def print_str(e, k, s):
    """Statements writing the `str` `s` to stdout."""
    v = e.v
    return e.seq(
        e.let("ps", s),
        k.set(k.at(k.block_addr("iov"), 0), k.addr(e.fld(v("ps"), "data"))),
        k.set(k.at(k.block_addr("iov"), 1), e.fld(v("ps"), "len")),
        e.seq(
            e.let(
                "werr",
                k.call(
                    "fd_write",
                    e.n(1),
                    k.ptr_of(k.block_addr("iov"), "t_pv"),
                    e.n(1),
                    k.ptr_of(k.add(k.block_addr("iov"), e.n(8)), "t_pu32"),
                ),
            )
        ),
    )


def module(e):
    k = Kit(e)
    top = []
    k.bind(top)
    k.text(top, "nl", "\n")
    k.text(top, "none_s", "none")
    for name, text in PARSES:
        k.text(top, name, text)
    v = e.v

    def int_text(n):
        return k.lib("text", "int_text", k.mut(v("out"), "bytes"), n)

    def line(s):
        return e.seq(print_str(e, k, s), print_str(e, k, k.sconst("nl")))

    body = [e.let("out", k.call("bytes_new", e.tup()))] + [line(int_text(k.i32(n))) for n in INTS]
    for name, _ in PARSES:
        body.append(
            e.match_of(
                k.lib("text", "int_parse", k.sconst(name)),
                "pv",
                None,
                p("some", line(int_text(v("pv")))),
                p("none", line(k.sconst("none_s"))),
            )
        )

    return app_start(
        e,
        k,
        top,
        [("text", text_wasm.FILE, text_wasm.TYPE_EXPORTS + text_wasm.EXPORTS)],
        body,
    )
