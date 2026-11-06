"""float-test-wasm.atz: a WASI app exercising text-wasm.atz's doubles: each of `FLOATS` printed by `f64_text`
(the shortest round-trip text in ECMAScript's layout), then parsed back by `f64_parse` and printed again; then each
text of `FPARSES` parsed and printed, or `none` (a refused text: not a JSON number, or past the f64 range). A
module of its own beside text-test-wasm: one module-level body per group keeps each within what the JVM root
method holds."""

from . import text_wasm
from .text_test_wasm import app_start, print_str
from ..wasm.kit import Kit
from ..eco_mb import p

# The doubles printed (shortest round-trip text, ECMAScript layout), each parsed back and printed again.
FLOATS = [
    0.1,
    1e300,
    1e-300,
    9007199254740993.0,
    123456.789,
    1e21,
    1e-7,
    0.000001,
    -2.5,
    1.0,
    100.0,
    5e-324,
    1.7976931348623157e308,
    2.0 / 3,
    1234567890123456789.0,
    0.3,
    1e22,
    123456789012345680000.0,
    4.35,
    2.2250738585072011e-308,
]
# Texts parsed as doubles (`none` for a refused one): refusals, the hard cases, a halfway value and its neighbours.
FPARSES = [
    ("fnan", "NaN"),
    ("finf", "Infinity"),
    ("fbig", "1e999"),
    ("fdot", ".5"),
    ("ftrail", "1."),
    ("fminus", "-"),
    ("fempty", ""),
    ("fphp", "2.2250738585072011e-308"),
    ("f53", "9007199254740993"),
    ("fe1", "0.1e1"),
    ("ftiny", "1e-400"),
    ("f123", "123e-2"),
    ("fE", "1E+2"),
    ("fm0", "-0"),
    ("fhalf", "1.00000000000000011102230246251565404236316680908203125"),
    ("fbelow", "1.00000000000000011102230246251565404236316680908203124"),
    ("fabove", "1.00000000000000011102230246251565404236316680908203126"),
]


def module(e):
    k = Kit(e)
    top = []
    k.bind(top)
    v = e.v
    for name, text in FPARSES:
        k.text(top, name, text)
    k.text(top, "nl", "\n")
    k.text(top, "none_s", "none")

    def line(s):
        return e.seq(print_str(e, k, s), print_str(e, k, k.sconst("nl")))

    def f64_text(x, out="out"):
        return k.lib("text", "f64_text", k.mut(v(out), "bytes"), x)

    def fresh(name="out"):
        return e.let(name, k.call("bytes_new", e.tup()))

    def parsed_line(s):
        return e.match_of(
            k.lib("text", "f64_parse", s),
            "fv",
            None,
            p("some", line(f64_text(v("fv")))),
            p("none", line(k.sconst("none_s"))),
        )

    # One function per check kind keeps the module small: `show(x)` prints the double's text and the text parsed
    # back; `show_parse(s)` prints what the text parses to.
    extra = []
    k.dep(
        extra,
        "show",
        ["x"],
        ["t_f64"],
        "t_void",
        e.seq(
            fresh(), e.let("ft", f64_text(v("x"))), line(v("ft")), parsed_line(v("ft"))
        ),
    )
    k.dep(
        extra,
        "show_parse",
        ["s"],
        ["str_t"],
        "t_void",
        e.seq(fresh(), parsed_line(v("s"))),
    )
    # a projection of the unbound call result, twice (the `len` of the second call: a slice's second component);
    # each call into a buffer of its own (the second's growth would move the first's text)
    k.dep(
        extra,
        "show_fields",
        ["x"],
        ["t_f64"],
        "t_void",
        e.seq(
            fresh(),
            fresh("out2"),
            line(
                k.str_of(
                    e.fld(f64_text(v("x")), "data"),
                    e.fld(f64_text(v("x"), "out2"), "len"),
                )
            ),
        ),
    )
    body = [k.dcall("show_fields", k.f64(4.35))]
    body += [k.dcall("show", k.f64(x)) for x in FLOATS] + [
        k.dcall("show_parse", k.sconst(name)) for name, _ in FPARSES
    ]
    return app_start(
        e,
        k,
        top,
        [("text", text_wasm.FILE, text_wasm.TYPE_EXPORTS + text_wasm.EXPORTS)],
        body,
        extra,
    )
