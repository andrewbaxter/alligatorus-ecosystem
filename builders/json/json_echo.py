"""json-echo-libc.atz: an llvm app reading a json document from stdin and writing it back out compactly
(built for Linux and WASI: json-echo-libc-x86_64-unknown-linux-gnu.atz, json-echo-libc-wasm32-unknown-wasi.atz).

The app is a reader of stdin and a sink to stdout as target functions (libc's getchar and putchar), a parser and a
writer of json-llvm.atz over them, and a loop matching each event of the document into the writer. A malformed
document prints `json error <code>` and `main` returns 1 (what it holds dropped).
"""

from .. import target_mb as tm

from ..root_mode import APP, platform_let, root_mode_finish
from ..target_mb import lib_func_dep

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


def _lo(e, name):
    return e.lower(e.v(name))


def _json_lets(e, top, lib_file, read, write):
    """The parser over `read` and the writer over `write` (both with a plain pointer argument), as top-level values
    the body lowers: `jp_<new|next>` and `jw_<new|piece>`."""
    top.append(e.let("json", e.import_local("json", lib_file)))
    top.append(e.let("t_pv", e.call(e.fld(e.v("llvm"), "ptr"), e.fld(e.v("llvm"), "void"))))
    top.append(
        e.let(
            "jp",
            e.call(
                e.fld(e.v("json"), "parser"),
                e.rec(e.p("name", e.s(read)), e.p("read", e.v(read)), e.p("ctx", e.v("t_pv"))),
            ),
        )
    )
    for f in ["new", "next"]:
        top.append(e.let("jp_" + f, e.fld(e.v("jp"), f)))
    top.append(
        e.let(
            "jw",
            e.call(
                e.fld(e.v("json"), "writer"),
                e.rec(e.p("name", e.s(write)), e.p("write", e.v(write)), e.p("ctx", e.v("t_pv"))),
            ),
        )
    )
    for f in ["new"] + PIECES:
        top.append(e.let("jw_" + f, e.fld(e.v("jw"), f)))


def _echo(e, null, on_error, write_byte):
    """The parse loop: every event of the document into the writer; `on_error(code)` reports and leaves `main`."""

    def piece(name, *args):
        return e.p(name, e.call(_lo(e, "jw_" + name), e.tup(e.v("w"), *args) if args else e.v("w")))

    return e.seq(
        e.let("p", e.call(_lo(e, "jp_new"), null)),
        e.let("w", e.call(_lo(e, "jw_new"), null)),
        e.mb.labeled(
            "doc",
            e.mb.loop(
                e.match_of(
                    e.call(_lo(e, "jp_next"), e.v("p")),
                    "ev",
                    None,
                    e.p("end", e.mb.return_label("doc")),
                    e.p("error", on_error(e.v("ev"))),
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
        ),
        write_byte(e.n(ord("\n"))),
    )


def _error_report(e, null, write_byte, code):
    """`json error <code>` on its own line, through a fresh writer for the digits."""
    return e.seq(
        *[write_byte(e.n(ord(ch))) for ch in ERROR_TEXT],
        e.seq(
            e.let("w2", e.call(_lo(e, "jw_new"), null)),
            e.call(_lo(e, "jw_int"), e.tup(e.v("w2"), code)),
        ),
        write_byte(e.n(ord("\n"))),
    )


def module(e, mode=APP):
    # The module, the reader and sink dependencies (typed by the library's contract) and the entry point's type.
    setup = []
    setup.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    setup.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    setup.append(e.let("json", e.import_local("json", "json-llvm.atz")))
    setup.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    setup.append(e.let("t_i32", e.fld(e.v("llvm"), "i32")))
    setup.append(e.let("main_fn_t", tm.lib_fn_t(e, "llvm", [], "t_i32")))
    setup.append(e.let("null", e.call_m(e.v("ll"), "null", e.tup())))
    setup.append(e.let("read_t", e.fld(e.v("json"), "read_t")))
    setup.append(e.let("write_t", e.fld(e.v("json"), "write_t")))
    lib_func_dep(
        e,
        setup,
        "llvm",
        "stdin_read",
        ["ctx"],
        e.v("read_t"),
        e.seq(e.ret(e.call(e.lower(e.fld(e.v("c"), "getchar")), e.tup()))),
    )
    lib_func_dep(
        e,
        setup,
        "llvm",
        "stdout_write",
        ["ctx", "b"],
        e.v("write_t"),
        e.seq(e.call(e.lower(e.fld(e.v("c"), "putchar")), e.v("b")), e.seq()),
    )
    top = setup
    _json_lets(e, top, "json-llvm.atz", "stdin_read", "stdout_write")

    def write_byte(b):
        return e.seq(e.call(e.lower(e.fld(e.v("c"), "putchar")), b), e.seq())

    def on_error(code):
        return e.seq(
            _error_report(e, _lo(e, "null"), write_byte, code),
            e.mb.return_to("main", status(1)),
        )

    def status(n):
        """The exit status `n` as `main`'s i32."""
        return e.mb.as_(e.n(n), _lo(e, "t_i32"))

    body = e.seq(
        e.let(
            "main_status",
            e.mb.labeled(
                "main", e.seq(_echo(e, _lo(e, "null"), on_error, write_byte), e.mb.return_to("main", status(0)))
            ),
        ),
        e.ret(e.v("main_status")),
    )
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(mode, e, e.v("platform"), e.v("ll")))
    return top
