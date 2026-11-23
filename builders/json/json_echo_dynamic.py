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


def _host(builder):
    """The host statements parsing the document and binding the compact text as `message` (with a `status`)."""
    out = []
    out.append(builder.let("jd", builder.import_local("jd", json_dynamic.FILE)))
    out.append(builder.let("f", builder.import_local("doc", DOC)))
    out.append(
        builder.let(
            "bytes",
            tm.unsigned_bytes(
                builder,
                builder.call_method(
                    builder.use("f"),
                    "read",
                    builder.record(
                        builder.entry("offset", builder.int_of(0)),
                        builder.entry("len", builder.field(builder.use("f"), "len")),
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.let(
            "r",
            builder.call(
                builder.field(builder.field(builder.use("jd"), "reader"), "new"),
                builder.record(builder.entry("bytes", builder.use("bytes")), builder.entry("pos", builder.int_of(0))),
            ),
        )
    )
    out.append(
        builder.let(
            "p", builder.call(builder.field(builder.field(builder.use("jd"), "parser"), "new"), builder.use("r"))
        )
    )
    out.append(
        builder.let(
            "w", builder.call(builder.field(builder.field(builder.use("jd"), "writer"), "new"), builder.tuple())
        )
    )
    out.append(builder.let("status", builder.int_of(0)))
    out.append(builder.let("err", builder.int_of(0)))

    def method(value, name, *arguments):
        return builder.call_method(
            builder.use(value), name, arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def piece(name, *arguments):
        return builder.entry(name, method("w", name, *arguments) if arguments else method("w", name, builder.tuple()))

    out.append(
        builder.module_builder.labeled(
            "doc",
            builder.module_builder.loop(
                builder.match_of(
                    method("p", "next", builder.tuple()),
                    "ev",
                    None,
                    builder.entry("end", builder.module_builder.return_label("doc")),
                    builder.entry(
                        "error",
                        builder.sequence(
                            builder.module_builder.set(builder.use("status"), builder.int_of(1)),
                            builder.module_builder.set(builder.use("err"), builder.use("ev")),
                            builder.module_builder.return_label("doc"),
                        ),
                    ),
                    piece("null"),
                    piece("bool", builder.use("ev")),
                    piece("number", builder.use("ev")),
                    piece("string", builder.use("ev")),
                    piece("key", builder.use("ev")),
                    piece("object_begin"),
                    piece("object_end"),
                    piece("array_begin"),
                    piece("array_end"),
                )
            ),
        )
    )
    out.append(
        builder.let(
            "message",
            builder.if_else(
                builder.equal(builder.use("status"), builder.int_of(0)),
                builder.concatenate(method("w", "text", builder.tuple()), builder.string("\n")),
                builder.concatenate(
                    builder.string("json error "), builder.to_string(builder.use("err")), builder.string("\n")
                ),
            ),
        )
    )
    return out


def module(builder):
    top = []
    llvm_setup(builder, top)
    fn_types(builder, top, "llvm", [("main_fn_t", [], "t_i32")])
    top.extend(_host(builder))
    top.append(builder.let("s_text", builder.call_method(builder.use("ll"), "cstr", builder.use("message"))))
    top.append(builder.let("s_fmt", builder.call_method(builder.use("ll"), "cstr", builder.string("%s"))))
    body = builder.sequence(
        builder.let(
            "written",
            builder.call(
                builder.lower(builder.field(builder.use("c"), "printf")),
                builder.tuple(builder.lower(builder.use("s_fmt")), builder.lower(builder.use("s_text"))),
            ),
        ),
        builder.return_(
            builder.module_builder.as_(builder.lower(builder.use("status")), builder.lower(builder.use("t_i32")))
        ),
    )
    top.append(main_func(builder, "ll", "main_fn_t", body))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
