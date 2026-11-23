"""Shared shape of the editor project's WASI test apps: llvm apps for wasm32 on WASI (commands run by
wasmtime), whose `main` runs the checks the builder gives; when one fails it prints the 1-based index of the first
that did (a line on stdout) and exits with 1, else with 0 (tests/editor); editor-types.atz's `str` and `bytes` (and
its other exports) are bound for the checks, libc as `libc` and text-llvm.atz as `text`."""

from . import editor_types
from ..llvm.kit import Kit
from ..numeric import text_llvm
from ..numeric.text_test_llvm import app_main, line


def module(builder, imports, checks):
    """`imports`: (binding, file) pairs; `checks(k)`: the list of statements, using `check(cond)` from the kit
    (`k.check`), `str_const(text)` (the constant text as a `str`) and `print(value)` (an i32 and a newline on
    stdout, for looking at values while a test is being written)."""
    k = Kit(builder)
    top = []
    k.bind(top)
    k.text(top, "nl", "\n")
    count = [0]
    v = builder.use

    def check(cond):
        count[0] += 1
        return k.if_(
            k.not_(cond), k.if_(k.eq(v("fail"), builder.number(0)), k.set(v("fail"), builder.number(count[0])))
        )

    def print_(value):
        return line(
            builder,
            k,
            k.lib("text", "int_text", k.mut(v("print_buf"), "bytes"), builder.module_builder.as_(value, k.lo("t_i32"))),
        )

    texts = []

    def str_const(text):
        name = "text_%d" % len(texts)
        k.text(texts, name, text)
        return k.sconst(name)

    k.check = check
    k.print = print_
    k.str_const = str_const
    body = [
        builder.let("print_buf", k.call("bytes_new", builder.tuple())),
        builder.let("fail", k.i32(0)),
        *checks(k),
        k.if_(
            k.ne(v("fail"), builder.number(0)), print_(v("fail")), builder.module_builder.return_to("main", k.i32(1))
        ),
    ]
    libs = [(name, file, []) for name, file in imports]
    libs.append(("types", editor_types.FILE, [n for n in editor_types.EXPORTS if n != "t_pu8"]))
    libs.append(("text", text_llvm.FILE, []))
    return app_main(builder, k, top, libs, body, texts)
