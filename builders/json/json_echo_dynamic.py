"""json-echo-dynamic.atz: json-echo-dynamic.json parsed and rewritten compactly on the dynamic target.

The document is read and echoed on the host at compile time, through json-dynamic.atz's parser and writer; the
result then becomes the message an llvm app prints (libc's `printf`), only so `at run` has something to print: the
json work is all done by the time that app is built. A malformed document makes the message `json error <code>`
and the app exit with status 1.
"""

from .. import target_mb as tm
from ..llvm.app import fn_types, llvm_setup, main_func
from ..root_mode import APP, root_mode_finish
from . import json_dynamic

DOC = "json-echo-dynamic.json"


def _host(e):
    """The host statements parsing the document and binding the compact text as `message` (with a `status`)."""
    out = []
    out.append(e.let("jd", e.import_local("jd", json_dynamic.FILE)))
    out.append(e.let("f", e.import_local("doc", DOC)))
    out.append(
        e.let(
            "bytes",
            tm.ubytes(
                e,
                e.call_m(
                    e.v("f"),
                    "read",
                    e.rec(e.p("offset", e.int_of(0)), e.p("len", e.fld(e.v("f"), "len"))),
                ),
            ),
        )
    )
    out.append(
        e.let(
            "r",
            e.call(
                e.fld(e.fld(e.v("jd"), "reader"), "new"),
                e.rec(e.p("bytes", e.v("bytes")), e.p("pos", e.int_of(0))),
            ),
        )
    )
    out.append(e.let("p", e.call(e.fld(e.fld(e.v("jd"), "parser"), "new"), e.v("r"))))
    out.append(e.let("w", e.call(e.fld(e.fld(e.v("jd"), "writer"), "new"), e.tup())))
    out.append(e.let("status", e.int_of(0)))
    out.append(e.let("err", e.int_of(0)))

    def method(v, name, *args):
        return e.call_m(e.v(v), name, args[0] if len(args) == 1 else e.tup(*args))

    def piece(name, *args):
        return e.p(name, method("w", name, *args) if args else method("w", name, e.tup()))

    out.append(
        e.mb.labeled(
            "doc",
            e.mb.loop(
                e.match_of(
                    method("p", "next", e.tup()),
                    "ev",
                    None,
                    e.p("end", e.mb.return_label("doc")),
                    e.p(
                        "error",
                        e.seq(
                            e.mb.set(e.v("status"), e.int_of(1)),
                            e.mb.set(e.v("err"), e.v("ev")),
                            e.mb.return_label("doc"),
                        ),
                    ),
                    piece("null"),
                    piece("bool", e.v("ev")),
                    piece("number", e.v("ev")),
                    piece("string", e.v("ev")),
                    piece("key", e.v("ev")),
                    piece("object_begin"),
                    piece("object_end"),
                    piece("array_begin"),
                    piece("array_end"),
                )
            ),
        )
    )
    out.append(
        e.let(
            "message",
            e.if_else(
                e.eq(e.v("status"), e.int_of(0)),
                e.cat(method("w", "text", e.tup()), e.s("\n")),
                e.cat(e.s("json error "), e.to_str(e.v("err")), e.s("\n")),
            ),
        )
    )
    return out


def module(e):
    top = []
    llvm_setup(e, top)
    fn_types(e, top, "llvm", [("main_fn_t", [], "t_i32")])
    top.extend(_host(e))
    top.append(e.let("s_text", e.call_m(e.v("ll"), "cstr", e.v("message"))))
    top.append(e.let("s_fmt", e.call_m(e.v("ll"), "cstr", e.s("%s"))))
    body = e.seq(
        e.let(
            "written",
            e.call(e.lower(e.fld(e.v("c"), "printf")), e.tup(e.lower(e.v("s_fmt")), e.lower(e.v("s_text")))),
        ),
        e.ret(e.mb.as_(e.lower(e.v("status")), e.lower(e.v("t_i32")))),
    )
    top.append(main_func(e, "ll", "main_fn_t", body))
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
