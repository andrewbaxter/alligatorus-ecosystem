"""json-echo.atz: an llvm app reading a json document from stdin and writing it back out compactly
(built for Linux and WASI: json-echo-x86_64-unknown-linux-gnu.atz, json-echo-wasm32-unknown-wasi.atz).

The app is a reader of stdin and a sink to stdout as target functions (libc's getchar and putchar), a parser and a
writer of json-llvm.atz over them, and a loop matching each event of the document into the writer. A malformed
document prints `json error <code>` and `main` returns 1 (what it holds dropped).
"""

from .. import target_builder

from ..root_mode import APP, platform_let, root_mode_finish
from ..target_builder import library_function_dependency

ERROR_TEXT = "json error "
PIECES = [
    "null",
    "bool",
    "int",
    "number",
    "string",
    "key",
    "object_begin",
    "object_end",
    "array_begin",
    "array_end",
]


def _lowered(builder, name):
    return builder.lower(builder.use(name))


def _json_bindings(builder, top, lib_file, read, write):
    """The parser over `read` and the writer over `write` (both with a plain pointer argument), as top-level values
    the body lowers: `json_parser_<new|next>` and `json_writer_<new|piece>`."""
    top.append(builder.let("json", builder.import_local("json", lib_file)))
    top.append(
        builder.let(
            "type_pointer_void",
            builder.call(builder.field(builder.use("llvm"), "pointer"), builder.field(builder.use("llvm"), "void")),
        )
    )
    top.append(
        builder.let(
            "json_parser",
            builder.call(
                builder.field(builder.use("json"), "parser"),
                builder.record(
                    builder.entry("name", builder.string(read)),
                    builder.entry("read", builder.use(read)),
                    builder.entry("context", builder.use("type_pointer_void")),
                ),
            ),
        )
    )
    for member in ["new", "next"]:
        top.append(builder.let("json_parser_" + member, builder.field(builder.use("json_parser"), member)))
    top.append(
        builder.let(
            "json_writer",
            builder.call(
                builder.field(builder.use("json"), "writer"),
                builder.record(
                    builder.entry("name", builder.string(write)),
                    builder.entry("write", builder.use(write)),
                    builder.entry("context", builder.use("type_pointer_void")),
                ),
            ),
        )
    )
    for member in ["new"] + PIECES:
        top.append(builder.let("json_writer_" + member, builder.field(builder.use("json_writer"), member)))


def _echo(builder, null, on_error, write_byte):
    """The parse loop: every event of the document into the writer; `on_error(code)` reports and leaves `main`."""

    def piece(name, *arguments):
        return builder.entry(
            name,
            builder.call(
                _lowered(builder, "json_writer_" + name),
                builder.tuple(builder.use("writer"), *arguments) if arguments else builder.use("writer"),
            ),
        )

    return builder.sequence(
        builder.let("parser", builder.call(_lowered(builder, "json_parser_new"), null)),
        builder.let("writer", builder.call(_lowered(builder, "json_writer_new"), null)),
        builder.module_builder.labeled(
            "doc",
            builder.module_builder.loop(
                builder.match_of(
                    builder.call(_lowered(builder, "json_parser_next"), builder.use("parser")),
                    "event",
                    None,
                    builder.entry("end", builder.module_builder.return_label("doc")),
                    builder.entry("error", on_error(builder.use("event"))),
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
        ),
        write_byte(builder.number(ord("\n"))),
    )


def _error_report(builder, null, write_byte, code):
    """`json error <code>` on its own line, through a fresh writer for the digits."""
    return builder.sequence(
        *[write_byte(builder.number(ord(character))) for character in ERROR_TEXT],
        builder.sequence(
            builder.let("error_writer", builder.call(_lowered(builder, "json_writer_new"), null)),
            builder.call(_lowered(builder, "json_writer_int"), builder.tuple(builder.use("error_writer"), code)),
        ),
        write_byte(builder.number(ord("\n"))),
    )


def module(builder, mode=APP):
    # The module, the reader and sink dependencies (typed by the library's contract) and the entry point's type.
    setup = []
    setup.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    setup.append(builder.let("libc", builder.import_local("libc", "libc-hosted.atz")))
    setup.append(builder.let("json", builder.import_local("json", "json-llvm.atz")))
    setup.append(builder.let("llvm_module", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    setup.append(builder.let("type_i32", builder.field(builder.use("llvm"), "i32")))
    setup.append(
        builder.let("main_function_type", target_builder.library_function_type(builder, "llvm", [], "type_i32"))
    )
    setup.append(builder.let("null", builder.call_method(builder.use("llvm_module"), "null", builder.tuple())))
    setup.append(builder.let("read_type", builder.field(builder.use("json"), "read_type")))
    setup.append(builder.let("write_type", builder.field(builder.use("json"), "write_type")))
    library_function_dependency(
        builder,
        setup,
        "llvm",
        "stdin_read",
        ["context"],
        builder.use("read_type"),
        builder.sequence(
            builder.return_(builder.call(builder.lower(builder.field(builder.use("libc"), "getchar")), builder.tuple()))
        ),
    )
    library_function_dependency(
        builder,
        setup,
        "llvm",
        "stdout_write",
        ["context", "byte"],
        builder.use("write_type"),
        builder.sequence(
            builder.call(builder.lower(builder.field(builder.use("libc"), "putchar")), builder.use("byte")),
            builder.sequence(),
        ),
    )
    top = setup
    _json_bindings(builder, top, "json-llvm.atz", "stdin_read", "stdout_write")

    def write_byte(byte):
        return builder.sequence(
            builder.call(builder.lower(builder.field(builder.use("libc"), "putchar")), byte), builder.sequence()
        )

    def on_error(code):
        return builder.sequence(
            _error_report(builder, _lowered(builder, "null"), write_byte, code),
            builder.module_builder.return_to("main", status(1)),
        )

    def status(value):
        """The exit status `value` as `main`'s i32."""
        return builder.module_builder.as_(builder.number(value), _lowered(builder, "type_i32"))

    body = builder.sequence(
        builder.let(
            "main_status",
            builder.module_builder.labeled(
                "main",
                builder.sequence(
                    _echo(builder, _lowered(builder, "null"), on_error, write_byte),
                    builder.module_builder.return_to("main", status(0)),
                ),
            ),
        ),
        builder.return_(builder.use("main_status")),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
