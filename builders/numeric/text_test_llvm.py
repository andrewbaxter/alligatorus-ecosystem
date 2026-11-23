"""text-test.atz: an llvm app (built for Linux and WASI, a file per triple) printing text-llvm.atz's
results, one per line: `int_text` of 0, 7, -7 and the i32 extremes, then `int_parse` of "42", "-9", "", "-", "1x",
"007", "2147483648", "-2147483648" and "-2147483649" (the value's text, or `none`: out of range is none)."""

from ..eco_mb import entry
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


def app_main(builder, k, top, imports, body, extra=()):
    """An llvm app's module level: libc, the module `ll`, the libraries `imports` ((binding, file, names) triples,
    each name bound from the library), `extra` (module statements over all of those: dependencies the body calls)
    and the `main` export over `body` (statements in a block labeled `main`: `return_to("main", status)` leaves it
    with an i32 status, its values dropped; main yields 0 after the last); returns the module's statements ending in
    the built app."""
    top.append(builder.let("libc", builder.import_local("libc", "libc-hosted.atz")))
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    for bind, file, names in imports:
        top.append(builder.let(bind, builder.import_local(bind, file)))
        for n in names:
            top.append(builder.let(n, builder.field(builder.use(bind), n)))
    top.extend(extra)
    top.append(builder.let("main_fn_t", k.fn_t([], "t_i32")))
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    entry("mod", builder.use("ll")),
                    entry("params", builder.tuple()),
                    entry("ty", builder.use("main_fn_t")),
                    entry(
                        "body",
                        builder.stage(
                            builder.module_builder.labeled(
                                "main",
                                builder.sequence(*body, builder.module_builder.return_to("main", k.num(0, "t_i32"))),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top


def print_str(builder, k, s):
    """A statement writing the `str` `s` to stdout (libc's `write`)."""
    return builder.sequence(
        builder.let("ps", s),
        builder.let(
            "pw",
            k.lib(
                "libc",
                "write",
                k.num(1, "t_i32"),
                k.cast(builder.field(builder.use("ps"), "data"), "t_pv"),
                builder.field(builder.use("ps"), "len"),
            ),
        ),
    )


def sconst(builder, k, name):
    """The text dependency `name` as a `str`."""
    return builder.module_builder.as_(builder.call(k.lo(name), builder.tuple()), k.lo("str_of"))


def line(builder, k, s):
    """A statement writing the `str` `s` and a newline (the text dependency `nl`)."""
    return builder.sequence(print_str(builder, k, s), print_str(builder, k, sconst(builder, k, "nl")))


def module(builder):
    top = []
    k = Kit(builder)
    k.bind(top)
    k.text(top, "nl", "\n")
    k.text(top, "none_s", "none")
    for name, text in PARSES:
        k.text(top, name, text)
    v = builder.use

    def int_text(n):
        return k.lib("text", "int_text", builder.module_builder.as_(v("out"), k.lo("bytes_mut")), n)

    body = [builder.let("out", k.call("bytes_new", builder.tuple()))] + [
        line(builder, k, int_text(k.num(n, "t_i32"))) for n in INTS
    ]
    for name, _ in PARSES:
        body.append(
            builder.match_of(
                k.lib("text", "int_parse", sconst(builder, k, name)),
                "pv",
                None,
                entry("some", line(builder, k, int_text(v("pv")))),
                entry("none", line(builder, k, sconst(builder, k, "none_s"))),
            )
        )
    return app_main(builder, k, top, [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS)], body)
