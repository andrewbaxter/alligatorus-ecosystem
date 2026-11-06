"""hello-web.atz: wasm web app appending an <h1> to the document via the WebIDL hooks. Its handles (window, document,
the h1, the body matched out of its option) are owned and released when `_start` returns.
"""

from ..wasm.wat import bind_types

TAG = "h1"
MESSAGE = "Hello world"


def _len(e, s):
    return e.n(len(s.encode()))


def _some(e, opt, value):
    return e.call(e.lower(e.fld(e.v(opt), "some")), value)


def _none(e, opt):
    return e.call(e.lower(e.fld(e.v(opt), "none")), e.tup())


def _hook(e, kind, iface, member):
    return e.call(
        e.fld(e.v("webidl"), kind),
        e.rec(e.p("iface", e.s(iface)), e.p("member", e.s(member))),
    )


def module(e):
    setup = []
    setup.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
    setup.append(e.let("m", e.call(e.fld(e.v("wasm"), "new"), e.tup())))
    bind_types(e, setup)
    setup.append(
        e.let(
            "start_fn_t",
            e.call(
                e.fld(e.v("wasm"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_void"))),
            ),
        )
    )

    top = setup
    top.append(e.let("webidl", e.import_local("webidl", "webidl-wasm.atz")))
    top.append(e.let("web", e.import_local("web", "web-wasm.atz")))
    top.append(e.let("option", e.import_local("option", "option-wasm.atz")))
    # the option of a hook's optional text argument
    top.append(
        e.let(
            "opt_bytes",
            e.call(e.fld(e.v("option"), "type"), e.fld(e.v("webidl"), "bytes_t")),
        )
    )
    top.append(e.let("tag", e.call_m(e.v("m"), "cstr", e.s(TAG))))
    top.append(e.let("text", e.call_m(e.v("m"), "cstr", e.s(MESSAGE))))
    top.append(e.let("document", _hook(e, "get", "Window", "document")))
    top.append(e.let("create", _hook(e, "op", "Document", "createElement")))
    top.append(e.let("set_text", _hook(e, "set", "Node", "textContent")))
    top.append(e.let("body", _hook(e, "get", "Document", "body")))
    top.append(e.let("append", _hook(e, "op", "Node", "appendChild")))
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
                    e.p(
                        "body",
                        e.stage(
                            e.seq(
                                e.let(
                                    "win",
                                    e.call(
                                        e.lower(e.fld(e.v("webidl"), "global")), e.tup()
                                    ),
                                ),
                                e.let(
                                    "doc", e.call(e.lower(e.v("document")), e.v("win"))
                                ),
                                e.let(
                                    "h1",
                                    e.call(
                                        e.lower(e.v("create")),
                                        e.tup(
                                            e.v("doc"),
                                            e.lower(e.v("tag")),
                                            _len(e, TAG),
                                            _none(e, "opt_bytes"),
                                        ),
                                    ),
                                ),
                                e.call(
                                    e.lower(e.v("set_text")),
                                    e.tup(
                                        e.v("h1"),
                                        _some(
                                            e,
                                            "opt_bytes",
                                            e.tup(
                                                e.lower(e.v("text")), _len(e, MESSAGE)
                                            ),
                                        ),
                                    ),
                                ),
                                # `Document.body` is nullable: its option is matched (a document without one traps).
                                e.match_of(
                                    e.call(e.lower(e.v("body")), e.v("doc")),
                                    "b",
                                    None,
                                    e.p(
                                        "some",
                                        e.call(
                                            e.lower(e.v("append")),
                                            e.tup(e.v("b"), e.v("h1")),
                                        ),
                                    ),
                                    e.p(
                                        "none",
                                        e.call(
                                            e.lower(e.fld(e.v("wasm"), "trap")), e.tup()
                                        ),
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(e.ret(e.call(e.fld(e.v("web"), "build"), e.call_m0(e.v("m"), "render"))))
    return top
