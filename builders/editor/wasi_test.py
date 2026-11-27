"""Shared shape of the editor project's WASI test apps: llvm apps for wasm32 on WASI (commands run by
wasmtime), whose `main` runs the checks the builder gives; when one fails it prints the 1-based index of the first
that did (a line on stdout) and exits with 1, else with 0 (tests/editor); editor_types.atz's `str` and `bytes` (and
its other exports) are bound for the checks, libc as `libc` and text_llvm.atz as `text`."""

from . import editor_types
from ..llvm.kit import Kit
from ..numeric import text_llvm
from ..numeric.text_test_llvm import app_main, line


def module(builder, imports, checks):
    """`imports`: (binding, file) pairs; `checks(kit)`: the list of statements, using `check(condition)` from the kit
    (`kit.check`), `str_const(text)` (the constant text as a `str`) and `print(value)` (an i32 and a newline on
    stdout, for looking at values while a test is being written); `kit.extra` takes module statements over the imports
    (dependencies the checks call)."""
    kit = Kit(builder)
    top = []
    kit.bind(top)
    kit.text(top, "newline", "\n")
    count = [0]
    use = builder.use

    def check(condition):
        count[0] += 1
        return kit.if_(
            kit.not_(condition),
            kit.if_(kit.equal(use("fail"), builder.number(0)), kit.set(use("fail"), builder.number(count[0]))),
        )

    def print_(value):
        return line(
            builder,
            kit,
            kit.library_call(
                "text",
                "int_text",
                kit.mut(use("print_buffer"), "bytes"),
                builder.module_builder.as_(value, kit.lower_use("type_i32")),
            ),
        )

    extra = []
    texts = [0]

    def str_const(text):
        name = "text_%d" % texts[0]
        texts[0] += 1
        kit.text(extra, name, text)
        return kit.string_constant(name)

    kit.check = check
    kit.print = print_
    kit.str_const = str_const
    kit.extra = extra
    body = [
        builder.let("print_buffer", kit.call("bytes_new", builder.tuple())),
        builder.let("fail", kit.i32(0)),
        *checks(kit),
        kit.if_(
            kit.not_equal(use("fail"), builder.number(0)),
            print_(use("fail")),
            builder.module_builder.return_to("main", kit.i32(1)),
        ),
    ]
    libraries = [(name, file, []) for name, file in imports]
    libraries.append(("types", editor_types.FILE, [name for name in editor_types.EXPORTS if name != "type_pointer_u8"]))
    libraries.append(("text", text_llvm.FILE, []))
    return app_main(builder, kit, top, libraries, body, extra)
