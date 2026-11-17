"""hello-web.atz / hello-web-llvm.atz: wasm web app appending an <h1> to the document via the WebIDL hooks, on the wat
target or on the llvm target for the wasm32-browser configuration. Its handles (window, document, the h1, the body
matched out of its option) are owned and released when `_start` returns.
"""

from ..wasm.wat import bind_types
from .. import target_mb as tm
from ..llvm.kit import Kit
from ..llvm.llvm_config import config_select
from ..target_mb import WASM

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


def _setup(e, kind, top):
    """The target bound as `target` with its module `m`, the texts bound as `tag` and `text` (lowered in a body,
    their pointers), the type `start_fn_t` of `_start`."""
    if kind == WASM:
        top.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
        top.append(e.let("target", e.v("wasm")))
        top.append(e.let("m", e.call(e.fld(e.v("wasm"), "new"), e.tup())))
        bind_types(e, top)
        for name, text in [("tag", TAG), ("text", MESSAGE)]:
            top.append(e.let(name, e.call_m(e.v("m"), "cstr", e.s(text))))
        return lambda name: e.lower(e.v(name))
    top.append(config_select(e, "wasm32-browser"))
    k = Kit(e)
    k.bind(top)
    top.append(e.let("target", e.v("llvm")))
    top.append(e.let("m", e.call(k.llvm("new"), e.tup())))
    for name, text in [("tag", TAG), ("text", MESSAGE)]:
        k.text(top, name, text)
    return k.cstr


def module(e, kind):
    top = []
    text = _setup(e, kind, top)
    top.append(
        e.let(
            "start_fn_t",
            e.call(
                e.fld(e.v("target"), "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_void"))),
            ),
        )
    )
    top.append(e.let("webidl", e.import_local("webidl", "webidl-" + kind + ".atz")))
    top.append(e.let("web", e.import_local("web", "web-" + kind + ".atz")))
    top.append(e.let("option", e.import_local("option", "option-" + kind + ".atz")))
    # the option of a hook's optional text argument
    top.append(
        e.let(
            "opt_bytes",
            e.call(e.fld(e.v("option"), "type"), e.fld(e.v("webidl"), "bytes_t")),
        )
    )
    top.append(e.let("document", _hook(e, "get", "Window", "document")))
    top.append(e.let("create", _hook(e, "op", "Document", "createElement")))
    top.append(e.let("set_text", _hook(e, "set", "Node", "textContent")))
    top.append(e.let("body", _hook(e, "get", "Document", "body")))
    top.append(e.let("append", _hook(e, "op", "Node", "appendChild")))
    top.append(
        e.let(
            "start",
            e.call(
                e.fld(e.v("target"), "export_fn" if kind == WASM else "export_host_fn"),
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
                                    e.call(e.lower(e.fld(e.v("webidl"), "global")), e.tup()),
                                ),
                                e.let("doc", e.call(e.lower(e.v("document")), e.v("win"))),
                                e.let(
                                    "h1",
                                    e.call(
                                        e.lower(e.v("create")),
                                        e.tup(
                                            e.v("doc"),
                                            text("tag"),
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
                                            e.tup(text("text"), _len(e, MESSAGE)),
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
                                        e.call(e.lower(e.fld(e.v("target"), "trap")), e.tup()),
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(e.ret(e.call(e.fld(e.v("web"), "build"), tm.module_must(e, e.call_m0(e.v("m"), "render")))))
    return top
