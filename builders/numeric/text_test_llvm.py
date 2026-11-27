"""text_test.atz: an llvm app (built for Linux and WASI, a file per triple) printing text_llvm.atz's
results, one per line: `int_text` of 0, 7, -7 and the i32 extremes, then `int_parse` of "42", "-9", "", "-", "1x",
"007", "2147483648", "-2147483648" and "-2147483649" (the value's text, or `none`: out of range is none)."""

from ..source_builder import entry
from ..llvm.app import module_function
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from . import text_llvm

INTEGERS = [0, 7, -7, 2147483647, -2147483648]
PARSES = [
    ("parse_42", "42"),
    ("parse_minus_9", "-9"),
    ("parse_empty", ""),
    ("parse_minus", "-"),
    ("parse_1x", "1x"),
    ("parse_007", "007"),
    ("parse_max_plus_one", "2147483648"),
    ("parse_min", "-2147483648"),
    ("parse_min_minus_one", "-2147483649"),
]


def app_main(builder, kit, top, imports, body, extra=()):
    """An llvm app's module level: libc, the module `llvm_module`, the libraries `imports` ((binding, file, names)
    triples, each name bound from the library), `extra` (module statements over all of those: dependencies the body
    calls) and the `main` export over `body` (statements in a block labeled `main`: `return_to("main", status)` leaves
    it with an i32 status, its values dropped; main yields 0 after the last); returns the module's statements ending in
    the built app."""
    top.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    for binding, file, names in imports:
        top.append(builder.let(binding, builder.import_local(binding, file)))
        for name in names:
            top.append(builder.let(name, builder.field(builder.use(binding), name)))
    top.extend(extra)
    top.append(builder.let("main_function_type", kit.function_type([], "type_i32")))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("module", builder.use("llvm_module")),
                    entry("parameters", builder.tuple()),
                    entry("type", builder.use("main_function_type")),
                    entry(
                        "body",
                        builder.stage(
                            builder.module_builder.labeled(
                                "main",
                                builder.sequence(
                                    *body, builder.module_builder.return_to("main", kit.number(0, "type_i32"))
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


def print_string(builder, kit, text):
    """A statement writing the `str` `text` to stdout (libc's `write`)."""
    return builder.sequence(
        builder.let("printed", text),
        builder.let(
            "written",
            kit.library_call(
                "libc",
                "write",
                kit.number(1, "type_i32"),
                kit.cast(builder.field(builder.use("printed"), "data"), "type_pointer_void"),
                builder.field(builder.use("printed"), "len"),
            ),
        ),
    )


def string_constant(builder, kit, name):
    """The text dependency `name` as a `str`."""
    return builder.module_builder.as_(builder.call(kit.lower_use(name), builder.tuple()), kit.lower_use("string_of"))


def line(builder, kit, text):
    """A statement writing the `str` `text` and a newline (the text dependency `newline`)."""
    return builder.sequence(
        print_string(builder, kit, text), print_string(builder, kit, string_constant(builder, kit, "newline"))
    )


def print_line_definitions(builder, kit):
    """Module statements defining the app's function `print_line` (the `str` parameter and a newline, written to stdout
    as `line` writes them), for an app over the text library's `string_type` and the text dependency `newline`."""
    return [
        builder.let("print_line_type", kit.function_type(["string_type"], "type_void")),
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "print_line",
            ["line_text"],
            "print_line_type",
            line(builder, kit, builder.use("line_text")),
        ),
    ]


def print_line(builder, kit, text):
    """A statement calling the app's `print_line` (`print_line_definitions`) on the `str` `text`."""
    return builder.call(kit.lower_use("print_line"), text)


def module(builder):
    top = []
    kit = Kit(builder)
    kit.bind(top)
    kit.text(top, "newline", "\n")
    kit.text(top, "none_text", "none")
    for name, text in PARSES:
        kit.text(top, name, text)
    use = builder.use

    def int_text(value):
        return kit.library_call(
            "text", "int_text", builder.module_builder.as_(use("out"), kit.lower_use("bytes_mut")), value
        )

    body = [builder.let("out", kit.call("bytes_new", builder.tuple()))] + [
        print_line(builder, kit, int_text(kit.number(value, "type_i32"))) for value in INTEGERS
    ]
    for name, _ in PARSES:
        body.append(
            builder.match_of(
                kit.library_call("text", "int_parse", string_constant(builder, kit, name)),
                "parsed",
                None,
                entry("some", print_line(builder, kit, int_text(use("parsed")))),
                entry("none", print_line(builder, kit, string_constant(builder, kit, "none_text"))),
            )
        )
    return app_main(
        builder,
        kit,
        top,
        [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS)],
        body,
        print_line_definitions(builder, kit),
    )
