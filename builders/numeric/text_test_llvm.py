"""text-test-llvm.atz: an llvm app (built for Linux and WASI, a file per triple) printing text-llvm.atz's
results, one per line: `int_text` of 0, 7, -7 and the i32 extremes, then `int_parse` of "42", "-9", "", "-", "1x",
"007", "2147483648", "-2147483648" and "-2147483649" (the value's text, or `none`: out of range is none)."""

from ..eco_mb import p
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish
from . import text_llvm

INTS = [0, 7, -7, 2147483647, -2147483648]
PARSES = [
    ("p42", "42"),
    ("pm9", "-9"),
    ("pe", ""),
    ("pm", "-"),
    ("p1x", "1x"),
    ("p007", "007"),
    ("pmax1", "2147483648"),
    ("pmin", "-2147483648"),
    ("pmin1", "-2147483649"),
]


def app_main(e, k, top, imports, body, extra=()):
    """An llvm app's module level: libc, the module `ll`, the libraries `imports` ((binding, file, names) triples,
    each name bound from the library), `extra` (module statements over all of those: dependencies the body calls)
    and the `main` export over `body` (statements in a block labeled `main`: `return_to("main", status)` leaves it
    with an i32 status, its values dropped; main yields 0 after the last); returns the module's statements ending in
    the built app."""
    top.append(e.let("libc", e.import_local("libc", "libc-hosted.atz")))
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    for bind, file, names in imports:
        top.append(e.let(bind, e.import_local(bind, file)))
        for n in names:
            top.append(e.let(n, e.fld(e.v(bind), n)))
    top.extend(extra)
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    p("mod", e.v("ll")),
                    p("params", e.tup()),
                    p("ty", e.v("main_fn_t")),
                    p("body", e.stage(e.mb.labeled("main", e.seq(*body, e.mb.return_to("main", k.num(0, "t_i32")))))),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top


def print_str(e, k, s):
    """A statement writing the `str` `s` to stdout (libc's `write`)."""
    return e.seq(
        e.let("ps", s),
        e.let(
            "pw",
            k.lib(
                "libc",
                "write",
                k.num(1, "t_i32"),
                k.cast(e.fld(e.v("ps"), "data"), "t_pv"),
                e.fld(e.v("ps"), "len"),
            ),
        ),
    )


def sconst(e, k, name):
    """The text dependency `name` as a `str`."""
    return e.mb.as_(e.call(k.lo(name), e.tup()), k.lo("str_of"))


def line(e, k, s):
    """A statement writing the `str` `s` and a newline (the text dependency `nl`)."""
    return e.seq(print_str(e, k, s), print_str(e, k, sconst(e, k, "nl")))


def module(e):
    top = []
    k = Kit(e)
    k.bind(top)
    k.text(top, "nl", "\n")
    k.text(top, "none_s", "none")
    for name, text in PARSES:
        k.text(top, name, text)
    v = e.v

    def int_text(n):
        return k.lib("text", "int_text", e.mb.as_(v("out"), k.lo("bytes_mut")), n)

    body = [e.let("out", k.call("bytes_new", e.tup()))] + [line(e, k, int_text(k.num(n, "t_i32"))) for n in INTS]
    for name, _ in PARSES:
        body.append(
            e.match_of(
                k.lib("text", "int_parse", sconst(e, k, name)),
                "pv",
                None,
                p("some", line(e, k, int_text(v("pv")))),
                p("none", line(e, k, sconst(e, k, "none_s"))),
            )
        )
    return app_main(e, k, top, [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS)], body)
