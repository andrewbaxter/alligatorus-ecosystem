"""json-echo-dynamic.atz: json-echo-dynamic.json parsed and rewritten compactly on the dynamic target.

The document is read and echoed on the host at compile time, through json-dynamic.atz's parser and writer; the
result then becomes the message of a hello-wasi style wasm app, only so `at run` has something to print: the
json work is all done by the time that app is built. A malformed document makes the message `json error <code>`
and the app exit with status 1.
"""

from .. import target_mb as tm
from ..wasm.wat_types import bind_types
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
    out.append(e.let("mlen", e.fld(e.call(e.mb.eval_str_utf8(), e.v("message")), "len")))
    return out


def module(e):
    # The wasm app printing the message, as hello-wasi does.
    setup = []
    setup.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
    setup.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
    setup.append(e.let("m", e.call(e.fld(e.v("wasm"), "new"), e.tup())))
    bind_types(e, setup)
    for name in ["fd_write", "proc_exit"]:
        setup.append(e.let(name + "_fn_t", e.fld(e.v("wasi"), name + "_t")))
    setup.append(
        e.let(
            "start_fn_t",
            e.call(
                e.fld(e.v("wasm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_void"))),
            ),
        )
    )
    setup.append(e.let("ptr_cast", e.fld(e.v("wasm"), "ptr_cast")))

    top = setup
    top.extend(_host(e))
    for name in ["fd_write", "proc_exit"]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm"), "import_fn"),
                    e.rec(
                        e.p("module", e.fld(e.v("wasi"), "module")),
                        e.p("name", e.s(name)),
                        e.p("ty", e.v(name + "_fn_t")),
                    ),
                ),
            )
        )
    top.append(e.let("text", e.call_m(e.v("m"), "cstr", e.v("message"))))
    no_relocs = e.list_new(e.rec(e.p("index", e.mb.types_int()), e.p("decl", e.mb.eval_value())))
    for name, values, relocs in [
        ("iov", e.tup(e.n(0), e.v("mlen")), e.tup(e.rec(e.p("index", e.n(0)), e.p("decl", e.v("text"))))),
        ("nwritten", e.tup(e.n(0)), no_relocs),
    ]:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm"), "data_fn"),
                    e.rec(
                        e.p("mod", e.v("m")),
                        e.p("name", e.s(name)),
                        e.p("elem", e.v("t_u32")),
                        e.p("values", values),
                        e.p("relocs", relocs),
                    ),
                ),
            )
        )
    body = e.seq(
        e.call(
            e.lower(e.v("fd_write")),
            e.tup(
                e.n(1),
                tm.conv(
                    e,
                    e.lower(e.v("ptr_cast")),
                    e.lower(e.v("iov")),
                    e.lower(e.v("t_pv")),
                ),
                e.n(1),
                e.lower(e.v("nwritten")),
            ),
        ),
        e.call(
            e.lower(e.v("proc_exit")),
            e.mb.as_(e.lower(e.v("status")), e.lower(e.v("t_u32"))),
        ),
    )
    top.append(
        e.let(
            "start",
            e.call(
                e.fld(e.v("wasm"), "export_fn"),
                e.rec(
                    e.p("mod", e.v("m")),
                    e.p("name", e.s("_start")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("start_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(e.ret(e.call(e.fld(e.v("wasm"), "build"), tm.module_must(e, e.call_m0(e.v("m"), "render")))))
    return top
