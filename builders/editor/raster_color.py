"""raster-color.atz: how ink mixes, in two swappable models behind one interface (llvm target; dependencies, typed with
the ecosystem's libraries).

Wet ink, on the paper or in a bristle, is an `ink_t`, a record of three channels `c0, c1, c2` and an `amount`
(f64) whose meaning is the model's: RGB
premultiplied linear red, green, blue and coverage, mixing by painting over; Kubelka-Munk (three bands) the pigments'
absorption (K, scattering taken as 1) of red, green and blue summed by concentration, and the amount, so mixed inks
absorb what each absorbs (blue and yellow make green). Paper pixels are four f32 values of the same, in an `f32s`
(editor-types.atz) at a pixel's index (its first value's).

A model is a `color` interface value (iface-llvm.atz: `color_t` owned, `color_ref` borrowed): `rc_model(model)`
makes one (owned) for the model `model` (a `cmodel`: `rgb` or `km`, Kubelka-Munk; both implementations are
stateless). Its
methods: `ink((lr, lg, lb))` is one unit of ink of a linear RGB color; `deposit((data, i, ink, amount))` puts
`amount` (0..1) of the ink `ink` (an amount-weighted mixture: its fourth value is its amount) on the pixel at `i` (a
`usize` position) of `data`; `take((data, i, frac, ink))` takes the fraction `frac` of the pixel's ink and is `ink` plus
it; `rgb((data, i))` is the pixel over white paper as linear RGB (`rgb_t`, three f64). Model-free: `rc_mix(dst, src,
frac)` is `dst` moved the fraction `frac` toward `src` (a reservoir refilled); `rc_srgb(c)` encodes a linear value for
display (a `u8`, rounded); `rc_gradient(stops, t)` is the linear RGB color at `t` (0..1) of the evenly spaced sRGB stops
`stops` (`rgbs_t`: a vec of `rgb_t`, at least one), interpolated in linear light.
"""

import math

from ..collections import iface as iface_lib
from ..eco_mb import entry
from . import component, editor_types
from .component import trap
from ..numeric import math_llvm
from ..llvm.kit import Kit, library

FILE = "raster-color.atz"
# The paper's reflectance (a little below white, so its absorption is finite).
PAPER = 0.97
# The sRGB encoder's table size (entries over 0..1).
SRGB_TABLE_SIZE = 4096


def _srgb_table():
    """The sRGB encoder's table: entry i the standard curve's encoding of i / LUT_N as a byte, rounded."""
    out = []
    for i in range(SRGB_TABLE_SIZE + 1):
        linear = i / SRGB_TABLE_SIZE
        encoded = linear * 12.92 if linear <= 0.0031308 else 1.055 * math.pow(linear, 1 / 2.4) - 0.055
        out.append(math.floor(encoded * 255 + 0.5))
    return out


# The interface's methods: (name, argument type binding, result type binding).
METHODS = [
    ("ink", "rgb_t", "ink_t"),
    ("deposit", "deposit_args_t", "t_void"),
    ("take", "take_args_t", "ink_t"),
    ("rgb", "rgb_args_t", "rgb_t"),
]

TYPE_EXPORTS = (
    [
        "ink_t",
        "rgb_t",
        "color_t",
        "color_ref",
        "cmodel_t",
        "cmodel_rgb",
        "cmodel_km",
    ]
    + ["cmodel_of_index"]
    + ["rgbs_" + part for part in component.VEC_PARTS]
)
EXPORTS = ["rc_model", "rc_mix", "rc_srgb", "rc_gradient"]


def module(builder):
    kit = Kit(builder)

    def _types(statements):
        statements.append(builder.let("types", builder.import_local("types", editor_types.FILE)))
        statements.append(builder.let("enum", builder.import_local("enum", "enum-llvm.atz")))
        # the color model: RGB (paint over) or Kubelka-Munk (pigment)
        component.enum(builder, statements, "cmodel", ["rgb", "km"])
        for name in [
            "f64s_ref",
            "f32s_ref",
            "f32s_mut",
            "bytes_t",
            "bytes_new",
        ]:
            statements.append(builder.let(name, builder.field(builder.use("types"), name)))
        statements.append(
            builder.let(
                "ink_t",
                builder.call(
                    builder.field(builder.use("llvm"), "record"),
                    builder.record(*[entry(part, builder.use("t_f64")) for part in ["c0", "c1", "c2", "amount"]]),
                ),
            )
        )
        statements.append(builder.let("rgb_t", builder.field(builder.use("types"), "rgb_t")))
        statements.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
        component.vec(builder, statements, "rgbs", "rgb_t")
        statements.append(builder.let("deposit_args_t", kit.tuple_t(["f32s_mut", "t_usize", "ink_t", "t_f64"])))
        statements.append(builder.let("take_args_t", kit.tuple_t(["f32s_mut", "t_usize", "t_f64", "ink_t"])))
        statements.append(builder.let("rgb_args_t", kit.tuple_t(["f32s_ref", "t_usize"])))
        return [
            "f64s_ref",
            "t_pv",
            "ink_t",
            "rgb_t",
            *["rgbs_" + part for part in component.VEC_PARTS],
            "deposit_args_t",
            "take_args_t",
            "rgb_args_t",
        ]

    def _model(statements):
        statements.append(builder.let("iface", builder.import_local("iface", iface_lib.FILE)))
        statements.append(
            builder.let(
                "color_r",
                builder.call(
                    builder.field(builder.use("iface"), "declare"),
                    builder.record(
                        entry(
                            "methods",
                            builder.record(
                                *[
                                    entry(
                                        method,
                                        builder.record(
                                            entry("arg", builder.use(argument)),
                                            entry("ret", builder.use(result)),
                                            entry("self", builder.string("shared")),
                                        ),
                                    )
                                    for method, argument, result in METHODS
                                ]
                            ),
                        )
                    ),
                ),
            )
        )
        for part in ["t", "ref", "mut"]:
            statements.append(
                builder.let("color_" + part, builder.field(builder.use("color_r"), "type" if part == "t" else part))
            )
        return ["color_t", "color_ref"]

    def _methods(statements):
        statements.append(builder.let("math", builder.import_local("math", math_llvm.FILE)))
        statements.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
        use = builder.use
        f64 = kit.f64

        def math_call(function, *arguments):
            return kit.lib("math", function, *arguments)

        def ink(channel_0, channel_1, channel_2, amount):
            return builder.module_builder.as_(
                builder.record(
                    entry("c0", channel_0), entry("c1", channel_1), entry("c2", channel_2), entry("amount", amount)
                ),
                kit.lo("ink_t"),
            )

        def ink_channel(value, channel):
            """Channel `c` (0..2) of the ink `val`, or its amount (3)."""
            return builder.field(value, "amount" if channel == 3 else "c%d" % channel)

        def rgb(*values):
            return builder.module_builder.as_(builder.tuple(*values), kit.lo("rgb_t"))

        def tuple_item(tuple_value, i):
            return builder.module_builder.field(tuple_value, builder.number(i))

        def pixel_value(i):
            """The paper value `i` from the pixel's index (f32), as f64."""
            return kit.m(kit.m(use("data"), "at", kit.add(use("i"), builder.number(i))), "to_float", kit.lo("t_f64"))

        def set_pixel_value(i, value):
            return kit.set(
                kit.m(use("data"), "at", kit.add(use("i"), builder.number(i))),
                kit.m(value, "to_float", kit.lo("t_f32")),
            )

        # sRGB decoding and encoding (the standard curve).
        kit.dep(
            statements,
            "rc_linear",
            ["c"],
            ["t_f64"],
            "t_f64",
            builder.sequence(
                kit.if_(kit.le(use("c"), builder.number(0.04045)), kit.ret(kit.div(use("c"), builder.number(12.92)))),
                builder.return_(
                    math_call(
                        "m_pow", kit.div(kit.add(use("c"), builder.number(0.055)), builder.number(1.055)), kit.f64(2.4)
                    )
                ),
            ),
        )
        # The encoder's table: LUT_N + 1 entries over 0..1 (`_srgb_table`, constant data), read with linear
        # interpolation (within 1/512 of the exact curve).
        statements.append(
            builder.let(
                "srgb_table",
                builder.call(
                    builder.field(builder.use("llvm"), "data_dep"),
                    builder.record(
                        entry("name", builder.string("rc_srgb_table")),
                        entry("elem", builder.use("t_u8")),
                        entry("values", builder.tuple(*[builder.number(byte) for byte in _srgb_table()])),
                    ),
                ),
            )
        )

        def table_f64(table, i):
            return kit.m(kit.at(table, i), "to_float", kit.lo("t_f64"))

        kit.dep(
            statements,
            "rc_srgb",
            ["c"],
            ["t_f64"],
            "t_u8",
            builder.sequence(
                builder.let("l", builder.call(kit.lo("srgb_table"), builder.tuple())),
                builder.let(
                    "t", kit.mul(math_call("m_clamp", use("c"), f64(0), f64(1)), builder.number(SRGB_TABLE_SIZE))
                ),
                # the table position (`t` is clamped non-negative)
                builder.let("i", kit.m(kit.floor(use("t")), "trunc", kit.lo("t_usize"))),
                kit.if_(
                    kit.ge(use("i"), builder.number(SRGB_TABLE_SIZE)),
                    kit.ret(kit.at(use("l"), builder.number(SRGB_TABLE_SIZE))),
                ),
                builder.let("a", table_f64(use("l"), use("i"))),
                builder.let("b", table_f64(use("l"), kit.add(use("i"), builder.number(1)))),
                builder.let(
                    "s",
                    kit.add(use("a"), kit.mul(kit.sub(use("b"), use("a")), kit.sub(use("t"), kit.to_f64(use("i"))))),
                ),
                builder.return_(
                    kit.m(kit.trunc(kit.floor(kit.add(use("s"), builder.number(0.5)))), "wrap", kit.lo("t_u8"))
                ),
            ),
        )

        def kubelka_munk_ratio(reflectance):
            """Kubelka-Munk absorption over scattering of a reflectance (kept within 0.001..0.999)."""
            clamped = math_call("m_clamp", reflectance, f64(0.001), f64(0.999))
            return kit.div(
                kit.mul(kit.sub(builder.number(1), clamped), kit.sub(builder.number(1), clamped)),
                kit.mul(builder.number(2), clamped),
            )

        # The two models' methods: dependencies over the model handle and the method's argument tuple.
        def method(name, arguments_type, result_type, names, *body):
            kit.dep(
                statements,
                name,
                ["self", "args"],
                ["t_pv", arguments_type],
                result_type,
                builder.sequence(
                    *[
                        builder.let(binding_name, builder.module_builder.field(use("args"), builder.number(i)))
                        for i, binding_name in enumerate(names)
                    ],
                    *body,
                ),
            )

        method(
            "rgb_ink",
            "rgb_t",
            "ink_t",
            ["lr", "lg", "lb"],
            builder.return_(ink(use("lr"), use("lg"), use("lb"), f64(1))),
        )
        method(
            "km_ink",
            "rgb_t",
            "ink_t",
            ["lr", "lg", "lb"],
            builder.return_(
                ink(kubelka_munk_ratio(use("lr")), kubelka_munk_ratio(use("lg")), kubelka_munk_ratio(use("lb")), f64(1))
            ),
        )
        # painting over: the ink's color at coverage `amount` over what is there
        method(
            "rgb_deposit",
            "deposit_args_t",
            "t_void",
            ["data", "i", "ink", "amount"],
            builder.let("have", ink_channel(use("ink"), 3)),
            kit.if_(kit.le(use("have"), builder.number(1e-12)), kit.ret()),
            builder.let("a", math_call("m_clamp", use("amount"), f64(0), f64(1))),
            *[
                set_pixel_value(
                    channel,
                    kit.add(
                        kit.mul(kit.div(ink_channel(use("ink"), channel), use("have")), use("a")),
                        kit.mul(pixel_value(channel), kit.sub(builder.number(1), use("a"))),
                    ),
                )
                for channel in range(3)
            ],
            set_pixel_value(3, kit.add(use("a"), kit.mul(pixel_value(3), kit.sub(builder.number(1), use("a"))))),
        )
        # pigment adds to pigment
        method(
            "km_deposit",
            "deposit_args_t",
            "t_void",
            ["data", "i", "ink", "amount"],
            builder.let("have", ink_channel(use("ink"), 3)),
            kit.if_(kit.le(use("have"), builder.number(1e-12)), kit.ret()),
            *[
                set_pixel_value(
                    channel,
                    kit.add(
                        pixel_value(channel),
                        kit.mul(kit.div(ink_channel(use("ink"), channel), use("have")), use("amount")),
                    ),
                )
                for channel in range(3)
            ],
            set_pixel_value(3, kit.add(pixel_value(3), use("amount"))),
        )
        # taking is the same in both models: a fraction of each value
        method(
            "rc_take_m",
            "take_args_t",
            "ink_t",
            ["data", "i", "frac", "ink"],
            *[builder.let("t%d" % channel, kit.mul(pixel_value(channel), use("frac"))) for channel in range(4)],
            *[set_pixel_value(channel, kit.sub(pixel_value(channel), use("t%d" % channel))) for channel in range(4)],
            builder.return_(
                ink(*[kit.add(ink_channel(use("ink"), channel), use("t%d" % channel)) for channel in range(4)])
            ),
        )
        # premultiplied color over white
        method(
            "rgb_rgb",
            "rgb_args_t",
            "rgb_t",
            ["data", "i"],
            builder.return_(
                rgb(
                    *[kit.add(pixel_value(channel), kit.sub(builder.number(1), pixel_value(3))) for channel in range(3)]
                )
            ),
        )
        paper_ratio = ((1 - PAPER) ** 2) / (2 * PAPER)
        method(
            "km_rgb",
            "rgb_args_t",
            "rgb_t",
            ["data", "i"],
            *[
                builder.let("q%d" % channel, kit.add(builder.number(paper_ratio), pixel_value(channel)))
                for channel in range(3)
            ],
            builder.return_(
                rgb(
                    *[
                        kit.sub(
                            kit.add(builder.number(1), use("q%d" % channel)),
                            kit.sqrt(
                                kit.add(
                                    kit.mul(use("q%d" % channel), use("q%d" % channel)),
                                    kit.mul(builder.number(2), use("q%d" % channel)),
                                )
                            ),
                        )
                        for channel in range(3)
                    ]
                )
            ),
        )
        kit.dep(
            statements,
            "rc_mix",
            ["dst", "src", "frac"],
            ["ink_t", "ink_t", "t_f64"],
            "ink_t",
            builder.return_(
                ink(
                    *[
                        math_call(
                            "m_lerp", ink_channel(use("dst"), channel), ink_channel(use("src"), channel), use("frac")
                        )
                        for channel in range(4)
                    ]
                )
            ),
        )
        kit.dep(
            statements,
            "rc_gradient",
            ["stops", "t"],
            ["rgbs_ref", "t_f64"],
            "rgb_t",
            builder.sequence(
                builder.let("n", kit.num(builder.field(use("stops"), "len"), "t_usize")),
                kit.if_(kit.eq(use("n"), builder.number(0)), trap(builder)),
                kit.if_(
                    kit.eq(use("n"), builder.number(1)),
                    builder.let("only", kit.m(use("stops"), "at", builder.number(0))),
                    kit.ret(rgb(*[kit.call("rc_linear", tuple_item(use("only"), channel)) for channel in range(3)])),
                ),
                builder.let(
                    "pos",
                    kit.mul(
                        math_call("m_clamp", use("t"), f64(0), f64(1)),
                        kit.to_f64(kit.sub(use("n"), builder.number(1))),
                    ),
                ),
                builder.let(
                    "i0",
                    kit.m(
                        kit.fmin(kit.floor(use("pos")), kit.to_f64(kit.sub(use("n"), builder.number(2)))),
                        "trunc",
                        kit.lo("t_usize"),
                    ),
                ),
                builder.let("fr", kit.sub(use("pos"), kit.to_f64(use("i0")))),
                builder.let("a", kit.m(use("stops"), "at", use("i0"))),
                builder.let("b", kit.m(use("stops"), "at", kit.add(use("i0"), builder.number(1)))),
                builder.return_(
                    rgb(
                        *[
                            math_call(
                                "m_lerp",
                                kit.call("rc_linear", tuple_item(use("a"), channel)),
                                kit.call("rc_linear", tuple_item(use("b"), channel)),
                                use("fr"),
                            )
                            for channel in range(3)
                        ]
                    )
                ),
            ),
        )
        return [
            "rgb_ink",
            "km_ink",
            "rgb_deposit",
            "km_deposit",
            "rc_take_m",
            "rgb_rgb",
            "km_rgb",
            "rc_mix",
            "rc_srgb",
            "rc_linear",
            "rc_gradient",
        ]

    def _impls(statements):
        for model_name in ["rgb", "km"]:
            statements.append(
                builder.let(
                    model_name + "_up",
                    builder.field(
                        builder.call(
                            builder.field(builder.use("iface"), "impl"),
                            builder.record(
                                entry("iface", builder.use("color_t")),
                                # a model is stateless: implemented over the null pointer, owning nothing
                                entry("self", builder.use("t_pv")),
                                entry(
                                    "methods",
                                    builder.record(
                                        entry("ink", builder.use(model_name + "_ink")),
                                        entry("deposit", builder.use(model_name + "_deposit")),
                                        entry("take", builder.use("rc_take_m")),
                                        entry("rgb", builder.use(model_name + "_rgb")),
                                    ),
                                ),
                            ),
                        ),
                        "upcast",
                    ),
                )
            )
        use = builder.use
        kit.dep(
            statements,
            "rc_model",
            ["model"],
            ["cmodel_t"],
            "color_t",
            builder.return_(
                builder.match_of(
                    use("model"),
                    "_",
                    None,
                    entry("rgb", kit.call("rgb_up", kit.null())),
                    entry("km", kit.call("km_up", kit.null())),
                )
            ),
        )
        return ["rc_model"]

    statements = []
    kit.bind(statements)
    for section in [_types, _model, _methods, _impls]:
        section(statements)
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
