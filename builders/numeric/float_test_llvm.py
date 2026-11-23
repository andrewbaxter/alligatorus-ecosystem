"""float-test.atz: an llvm app (built for Linux and WASI, a file per triple) exercising text-llvm.atz's
doubles: each of `FLOATS` printed by `f64_text` (the shortest round-trip text in ECMAScript's layout), then parsed
back by `f64_parse` and printed again; then each text of `FPARSES` parsed and printed, or `none` (a refused text: not
a JSON number, or past the f64 range). A module of its own beside text-test: one module-level body per group
keeps each within what the JVM root method holds."""

from ..eco_mb import entry
from ..llvm.kit import Kit
from . import text_llvm
from .text_test_llvm import app_main, line, string_constant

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
FLOAT_PARSES = [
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


def module(builder):
    top = []
    kit = Kit(builder)
    kit.bind(top)
    use = builder.use
    for name, text in FLOAT_PARSES:
        kit.text(top, name, text)
    kit.text(top, "nl", "\n")
    kit.text(top, "none_s", "none")

    def f64_text(value, out="out"):
        return kit.lib("text", "f64_text", builder.module_builder.as_(use(out), kit.lo("bytes_mut")), value)

    def fresh(name="out"):
        return builder.let(name, kit.call("bytes_new", builder.tuple()))

    def parsed_line(text):
        return builder.match_of(
            kit.lib("text", "f64_parse", text),
            "fv",
            None,
            entry("some", line(builder, kit, f64_text(use("fv")))),
            entry("none", line(builder, kit, string_constant(builder, kit, "none_s"))),
        )

    # `show(x)` prints the double's text and the text parsed back; `show_parse(s)` prints what the text parses to;
    # `show_fields(x)` prints a str made of the projections of two unbound call results (each into a buffer of its
    # own: the second's growth would move the first's text)
    extra = []
    kit.dep(
        extra,
        "show",
        ["x"],
        ["t_f64"],
        "t_void",
        fresh(),
        builder.let("ft", f64_text(use("x"))),
        line(builder, kit, use("ft")),
        parsed_line(use("ft")),
    )
    kit.dep(extra, "show_parse", ["s"], ["str_t"], "t_void", fresh(), parsed_line(use("s")))
    kit.dep(
        extra,
        "show_fields",
        ["x"],
        ["t_f64"],
        "t_void",
        fresh(),
        fresh("out2"),
        line(
            builder,
            kit,
            builder.module_builder.as_(
                builder.tuple(
                    builder.field(f64_text(use("x")), "data"), builder.field(f64_text(use("x"), "out2"), "len")
                ),
                kit.lo("str_of"),
            ),
        ),
    )
    body = [kit.call("show_fields", kit.num(4.35, "t_f64"))]
    body += [kit.call("show", kit.num(value, "t_f64")) for value in FLOATS]
    body += [kit.call("show_parse", string_constant(builder, kit, name)) for name, _ in FLOAT_PARSES]
    return app_main(builder, kit, top, [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS)], body, extra)
