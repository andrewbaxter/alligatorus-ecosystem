"""float-test-llvm.atz: float-test-wasm.atz on the llvm target (native; float-test-wasm32.atz runs it as a WASI
command): each of float-test-wasm's doubles printed by text-llvm.atz's `f64_text`, then parsed back by `f64_parse`
and printed again; then each of its texts parsed and printed, or `none`."""

from ..eco_mb import p
from ..llvm.kit import Kit
from . import text_llvm
from .float_test_wasm import FLOATS, FPARSES
from .text_test_llvm import app_main, line, sconst


def module(e):
    top = []
    k = Kit(e)
    k.bind(top)
    v = e.v
    for name, text in FPARSES:
        k.text(top, name, text)
    k.text(top, "nl", "\n")
    k.text(top, "none_s", "none")

    def f64_text(x, out="out"):
        return k.lib("text", "f64_text", e.mb.as_(v(out), k.lo("bytes_mut")), x)

    def fresh(name="out"):
        return e.let(name, k.call("bytes_new", e.tup()))

    def parsed_line(s):
        return e.match_of(
            k.lib("text", "f64_parse", s),
            "fv",
            None,
            p("some", line(e, k, f64_text(v("fv")))),
            p("none", line(e, k, sconst(e, k, "none_s"))),
        )

    # `show(x)` prints the double's text and the text parsed back; `show_parse(s)` prints what the text parses to;
    # `show_fields(x)` prints a str made of the projections of two unbound call results (each into a buffer of its
    # own: the second's growth would move the first's text)
    extra = []
    k.dep(extra, "show", ["x"], ["t_f64"], "t_void", fresh(), e.let("ft", f64_text(v("x"))), line(e, k, v("ft")), parsed_line(v("ft")))
    k.dep(extra, "show_parse", ["s"], ["str_t"], "t_void", fresh(), parsed_line(v("s")))
    k.dep(
        extra,
        "show_fields",
        ["x"],
        ["t_f64"],
        "t_void",
        fresh(),
        fresh("out2"),
        line(
            e,
            k,
            e.mb.as_(e.tup(e.fld(f64_text(v("x")), "data"), e.fld(f64_text(v("x"), "out2"), "len")), k.lo("str_of")),
        ),
    )
    body = [k.call("show_fields", k.num(4.35, "t_f64"))]
    body += [k.call("show", k.num(x, "t_f64")) for x in FLOATS]
    body += [k.call("show_parse", sconst(e, k, name)) for name, _ in FPARSES]
    return app_main(e, k, top, [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS)], body, extra)
