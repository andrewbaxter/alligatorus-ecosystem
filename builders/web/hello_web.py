"""hello-web.atz: wasm web app appending an <h1> to the document via the WebIDL hooks, on the llvm target for
a browser app on wasm32. Its handles (window, document, the h1, the body
matched out of its option) are owned and released when `_start` returns.
"""

from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish

TAG = "h1"
MESSAGE = "Hello world"


def _length(builder, text):
    return builder.number(len(text.encode()))


def _some(builder, option_name, value):
    return builder.call(builder.lower(builder.field(builder.use(option_name), "some")), value)


def _none(builder, option_name):
    return builder.call(builder.lower(builder.field(builder.use(option_name), "none")), builder.tuple())


def _hook(builder, kind, interface, member):
    return builder.call(
        builder.field(builder.use("webidl"), kind),
        builder.record(
            builder.entry("iface", builder.string(interface)), builder.entry("member", builder.string(member))
        ),
    )


def module(builder):
    top = []
    kit = Kit(builder)
    kit.bind(top)
    top.append(builder.let("target", builder.use("llvm")))
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    for name, text in [("tag", TAG), ("text", MESSAGE)]:
        kit.text(top, name, text)
    top.append(
        builder.let(
            "start_function_type",
            builder.call(
                builder.field(builder.use("target"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_void"))
                ),
            ),
        )
    )
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl-llvm.atz")))
    top.append(platform_let(builder))
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    # the option of a hook's optional text argument
    top.append(
        builder.let(
            "option_bytes",
            builder.call(
                builder.field(builder.use("option"), "type"), builder.field(builder.use("webidl"), "bytes_type")
            ),
        )
    )
    top.append(builder.let("hook_document", _hook(builder, "get", "Window", "document")))
    top.append(builder.let("hook_create", _hook(builder, "op", "Document", "createElement")))
    top.append(builder.let("hook_set_text", _hook(builder, "set", "Node", "textContent")))
    top.append(builder.let("hook_body", _hook(builder, "get", "Document", "body")))
    top.append(builder.let("hook_append", _hook(builder, "op", "Node", "appendChild")))
    top.append(
        builder.let(
            "start",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("start_function_type")),
                    builder.entry(
                        "body",
                        builder.stage(
                            builder.sequence(
                                builder.let(
                                    "window",
                                    builder.call(
                                        builder.lower(builder.field(builder.use("webidl"), "global")), builder.tuple()
                                    ),
                                ),
                                builder.let(
                                    "document",
                                    builder.call(builder.lower(builder.use("hook_document")), builder.use("window")),
                                ),
                                builder.let(
                                    "h1",
                                    builder.call(
                                        builder.lower(builder.use("hook_create")),
                                        builder.tuple(
                                            builder.use("document"),
                                            kit.c_string("tag"),
                                            _length(builder, TAG),
                                            _none(builder, "option_bytes"),
                                        ),
                                    ),
                                ),
                                builder.call(
                                    builder.lower(builder.use("hook_set_text")),
                                    builder.tuple(
                                        builder.use("h1"),
                                        _some(
                                            builder,
                                            "option_bytes",
                                            builder.tuple(kit.c_string("text"), _length(builder, MESSAGE)),
                                        ),
                                    ),
                                ),
                                # `Document.body` is nullable: its option is matched (a document without one traps).
                                builder.match_of(
                                    builder.call(builder.lower(builder.use("hook_body")), builder.use("document")),
                                    "body",
                                    None,
                                    builder.entry(
                                        "some",
                                        builder.call(
                                            builder.lower(builder.use("hook_append")),
                                            builder.tuple(builder.use("body"), builder.use("h1")),
                                        ),
                                    ),
                                    builder.entry(
                                        "none",
                                        builder.call(
                                            builder.lower(builder.field(builder.use("target"), "trap")), builder.tuple()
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
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
