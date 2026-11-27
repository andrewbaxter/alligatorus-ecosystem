"""float_test.atz: an llvm app (built for Linux and WASI, a file per triple) exercising text_llvm.atz's doubles: each of
`FLOATS` printed by `f64_text` (the shortest round-trip text in ECMAScript's layout), then parsed back by `f64_parse`
and printed again; then each text of `FLOAT_PARSES` parsed and printed, or `none` (a refused text: not a JSON number, or
past the f64 range). A module of its own beside text_test: one module-level body per group keeps each within what the
JVM root method holds."""

from ..source_builder import entry
from ..llvm.kit import Kit
from . import text_llvm
from .text_test_llvm import app_main, print_line, print_line_definitions, string_constant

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
    ("parse_nan", "NaN"),
    ("parse_infinity", "Infinity"),
    ("parse_huge", "1e999"),
    ("parse_leading_dot", ".5"),
    ("parse_trailing_dot", "1."),
    ("parse_minus", "-"),
    ("parse_empty", ""),
    ("parse_php_hang", "2.2250738585072011e-308"),
    ("parse_two_to_53_plus_one", "9007199254740993"),
    ("parse_exponent_one", "0.1e1"),
    ("parse_tiny", "1e-400"),
    ("parse_negative_exponent", "123e-2"),
    ("parse_capital_exponent", "1E+2"),
    ("parse_minus_zero", "-0"),
    ("parse_halfway", "1.00000000000000011102230246251565404236316680908203125"),
    ("parse_below_halfway", "1.00000000000000011102230246251565404236316680908203124"),
    ("parse_above_halfway", "1.00000000000000011102230246251565404236316680908203126"),
]


def module(builder):
    top = []
    kit = Kit(builder)
    kit.bind(top)
    use = builder.use
    for name, text in FLOAT_PARSES:
        kit.text(top, name, text)
    kit.text(top, "newline", "\n")
    kit.text(top, "none_text", "none")

    def f64_text(value, out="out"):
        return kit.library_call(
            "text", "f64_text", builder.module_builder.as_(use(out), kit.lower_use("bytes_mut")), value
        )

    def fresh(name="out"):
        return builder.let(name, kit.call("bytes_new", builder.tuple()))

    def parsed_line(text):
        return builder.match_of(
            kit.library_call("text", "f64_parse", text),
            "parsed",
            None,
            entry("some", print_line(builder, kit, f64_text(use("parsed")))),
            entry("none", print_line(builder, kit, string_constant(builder, kit, "none_text"))),
        )

    # `show(x)` prints the double's text and the text parsed back; `show_parse(s)` prints what the text parses to;
    # `show_fields(x)` prints a str made of the projections of two unbound call results (each into a buffer of its
    # own: the second's growth would move the first's text)
    extra = print_line_definitions(builder, kit)
    kit.dependency(
        extra,
        "show",
        ["value"],
        ["type_f64"],
        "type_void",
        fresh(),
        builder.let("text", f64_text(use("value"))),
        print_line(builder, kit, use("text")),
        parsed_line(use("text")),
    )
    kit.dependency(extra, "show_parse", ["text"], ["string_type"], "type_void", fresh(), parsed_line(use("text")))
    kit.dependency(
        extra,
        "show_fields",
        ["value"],
        ["type_f64"],
        "type_void",
        fresh(),
        fresh("out_second"),
        print_line(
            builder,
            kit,
            builder.module_builder.as_(
                builder.tuple(
                    builder.field(f64_text(use("value")), "data"),
                    builder.field(f64_text(use("value"), "out_second"), "len"),
                ),
                kit.lower_use("string_of"),
            ),
        ),
    )
    body = [kit.call("show_fields", kit.number(4.35, "type_f64"))]
    body += [kit.call("show", kit.number(value, "type_f64")) for value in FLOATS]
    body += [kit.call("show_parse", string_constant(builder, kit, name)) for name, _ in FLOAT_PARSES]
    return app_main(builder, kit, top, [("text", text_llvm.FILE, text_llvm.TYPE_EXPORTS)], body, extra)
