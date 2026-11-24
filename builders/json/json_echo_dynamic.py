"""json-echo-dynamic.atz: json-echo-dynamic.json parsed and rewritten compactly on the dynamic target.

The document is read and echoed on the host at compile time, through json-dynamic.atz's parser and writer; the
result then becomes the message an llvm app prints (libc's `printf`), only so `at run` has something to print: the
json work is all done by the time that app is built. A malformed document makes the message `json error <code>`
and the app exit with status 1.
"""

from .. import target_builder
from ..llvm.app import function_types, llvm_setup, main_function
from ..root_mode import APP, root_mode_finish
from . import json_dynamic

DOC = "json-echo-dynamic.json"


def _host(builder):
    """The host statements parsing the document and binding the compact text as `message` (with a `status`)."""
    out = []
    out.append(builder.let("json_dynamic", builder.import_local("json_dynamic", json_dynamic.FILE)))
    out.append(builder.let("document", builder.import_local("doc", DOC)))
    out.append(
        builder.let(
            "bytes",
            target_builder.unsigned_bytes(
                builder,
                builder.call_method(
                    builder.use("document"),
                    "read",
                    builder.record(
                        builder.entry("offset", builder.int_of(0)),
                        builder.entry("len", builder.field(builder.use("document"), "len")),
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.let(
            "reader",
            builder.call(
                builder.field(builder.field(builder.use("json_dynamic"), "reader"), "new"),
                builder.record(
                    builder.entry("bytes", builder.use("bytes")), builder.entry("position", builder.int_of(0))
                ),
            ),
        )
    )
    out.append(
        builder.let(
            "parser",
            builder.call(
                builder.field(builder.field(builder.use("json_dynamic"), "parser"), "new"), builder.use("reader")
            ),
        )
    )
    out.append(
        builder.let(
            "writer",
            builder.call(builder.field(builder.field(builder.use("json_dynamic"), "writer"), "new"), builder.tuple()),
        )
    )
    out.append(builder.let("status", builder.int_of(0)))
    out.append(builder.let("error", builder.int_of(0)))

    def method(value, name, *arguments):
        return builder.call_method(
            builder.use(value), name, arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def piece(name, *arguments):
        return builder.entry(
            name, method("writer", name, *arguments) if arguments else method("writer", name, builder.tuple())
        )

    out.append(
        builder.module_builder.labeled(
            "doc",
            builder.module_builder.loop(
                builder.match_of(
                    method("parser", "next", builder.tuple()),
                    "event",
                    None,
                    builder.entry("end", builder.module_builder.return_label("doc")),
                    builder.entry(
                        "error",
                        builder.sequence(
                            builder.module_builder.set(builder.use("status"), builder.int_of(1)),
                            builder.module_builder.set(builder.use("error"), builder.use("event")),
                            builder.module_builder.return_label("doc"),
                        ),
                    ),
                    piece("null"),
                    piece("bool", builder.use("event")),
                    piece("number", builder.use("event")),
                    piece("string", builder.use("event")),
                    piece("key", builder.use("event")),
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
                builder.concatenate(method("writer", "text", builder.tuple()), builder.string("\n")),
                builder.concatenate(
                    builder.string("json error "), builder.to_string(builder.use("error")), builder.string("\n")
                ),
            ),
        )
    )
    return out


def module(builder):
    top = []
    llvm_setup(builder, top)
    function_types(builder, top, "llvm", [("main_function_type", [], "type_i32")])
    top.extend(_host(builder))
    top.append(
        builder.let("string_text", builder.call_method(builder.use("llvm_module"), "c_string", builder.use("message")))
    )
    top.append(
        builder.let("string_format", builder.call_method(builder.use("llvm_module"), "c_string", builder.string("%s")))
    )
    body = builder.sequence(
        builder.let(
            "written",
            builder.call(
                builder.lower(builder.field(builder.use("libc"), "printf")),
                builder.tuple(builder.lower(builder.use("string_format")), builder.lower(builder.use("string_text"))),
            ),
        ),
        builder.return_(
            builder.module_builder.as_(builder.lower(builder.use("status")), builder.lower(builder.use("type_i32")))
        ),
    )
    top.append(main_function(builder, "llvm_module", "main_function_type", body))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
