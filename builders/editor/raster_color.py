"""raster_color.atz: how ink mixes, in two swappable models behind one interface (llvm target; dependencies, typed with
the ecosystem's libraries).

Wet ink, on the paper or in a bristle, is an `ink_type`, a record of three channels `channel_0, channel_1, channel_2`
and an `amount` (f64) whose meaning is the model's: RGB
premultiplied linear red, green, blue and coverage, mixing by painting over; Kubelka-Munk (three bands) the pigments'
absorption (K, scattering taken as 1) of red, green and blue summed by concentration, and the amount, so mixed inks
absorb what each absorbs (blue and yellow make green). Paper pixels are four f32 values of the same, in an `f32s`
(editor_types.atz) at a pixel's index (its first value's).

A model is a `color` interface value (interface_llvm.atz: `color_type` owned, `color_ref` borrowed): `color_new(model)`
makes one (owned) for the model `model` (a `color_model`: `rgb` or `km`, Kubelka-Munk; both implementations are
stateless). Its
methods: `ink((linear_red, linear_green, linear_blue))` is one unit of ink of a linear RGB color; `deposit((data, i,
ink, amount))` puts `amount` (0..1) of the ink `ink` (an amount-weighted mixture: its fourth value is its amount) on the
pixel at `i` (a `usize` position) of `data`; `take((data, i, fraction, ink))` takes the fraction `fraction` of the
pixel's ink and is `ink` plus it; `rgb((data, i))` is the pixel over white paper as linear RGB (`rgb_type`, three f64).
Model-free: `color_mix(held, refill, fraction)` is `held` moved the fraction `fraction` toward `refill` (a reservoir
refilled); `color_srgb(channel)` encodes a linear value for display (a `u8`, rounded); `color_gradient(stops, position)`
is the linear RGB color at `position` (0..1) of the evenly spaced sRGB stops `stops` (`rgbs_type`: a vec of `rgb_type`,
at least one), interpolated in linear light.
"""

import math

from ..collections import interface as iface_lib
from ..source_builder import entry
from . import component, editor_types
from .component import trap
from ..numeric import math_llvm
from ..llvm.kit import Kit, library

FILE = "raster_color.atz"
# The paper's reflectance (a little below white, so its absorption is finite).
PAPER = 0.97
# The sRGB encoder's table size (entries over 0..1).
SRGB_TABLE_SIZE = 4096


def _srgb_table():
    """The sRGB encoder's table: entry i the standard curve's encoding of i / SRGB_TABLE_SIZE as a byte, rounded."""
    out = []
    for i in range(SRGB_TABLE_SIZE + 1):
        linear = i / SRGB_TABLE_SIZE
        encoded = linear * 12.92 if linear <= 0.0031308 else 1.055 * math.pow(linear, 1 / 2.4) - 0.055
        out.append(math.floor(encoded * 255 + 0.5))
    return out


# The interface's methods: (name, argument type binding, result type binding).
METHODS = [
    ("ink", "rgb_type", "ink_type"),
    ("deposit", "deposit_arguments_type", "type_void"),
    ("take", "take_arguments_type", "ink_type"),
    ("rgb", "rgb_arguments_type", "rgb_type"),
]

TYPE_EXPORTS = (
    [
        "ink_type",
        "rgb_type",
        "color_type",
        "color_ref",
        "color_model_type",
        "color_model_rgb",
        "color_model_km",
    ]
    + ["color_model_of_index"]
    + ["rgbs_" + part for part in component.VEC_PARTS]
)
EXPORTS = ["color_new", "color_mix", "color_srgb", "color_gradient"]


def module(builder):
    kit = Kit(builder)

    def _types(statements):
        statements.append(builder.let("types", builder.import_local("types", editor_types.FILE)))
        statements.append(builder.let("enum", builder.import_local("enum", "enum_llvm.atz")))
        # the color model: RGB (paint over) or Kubelka-Munk (pigment)
        component.enum(builder, statements, "color_model", ["rgb", "km"])
        for name in [
            "f64s_ref",
            "f32s_ref",
            "f32s_mut",
            "bytes_type",
            "bytes_new",
        ]:
            statements.append(builder.let(name, builder.field(builder.use("types"), name)))
        statements.append(
            builder.let(
                "ink_type",
                builder.call(
                    builder.field(builder.use("llvm"), "record"),
                    builder.record(
                        *[
                            entry(part, builder.use("type_f64"))
                            for part in ["channel_0", "channel_1", "channel_2", "amount"]
                        ]
                    ),
                ),
            )
        )
        statements.append(builder.let("rgb_type", builder.field(builder.use("types"), "rgb_type")))
        statements.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
        component.vec(builder, statements, "rgbs", "rgb_type")
        statements.append(
            builder.let("deposit_arguments_type", kit.tuple_type(["f32s_mut", "type_usize", "ink_type", "type_f64"]))
        )
        statements.append(
            builder.let("take_arguments_type", kit.tuple_type(["f32s_mut", "type_usize", "type_f64", "ink_type"]))
        )
        statements.append(builder.let("rgb_arguments_type", kit.tuple_type(["f32s_ref", "type_usize"])))
        return [
            "f64s_ref",
            "type_pointer_void",
            "ink_type",
            "rgb_type",
            *["rgbs_" + part for part in component.VEC_PARTS],
            "deposit_arguments_type",
            "take_arguments_type",
            "rgb_arguments_type",
        ]

    def _model(statements):
        statements.append(builder.let("interface", builder.import_local("interface", iface_lib.FILE)))
        statements.append(
            builder.let(
                "color_definition",
                builder.call(
                    builder.field(builder.use("interface"), "declare"),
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
        for part in ["type", "ref", "mut"]:
            statements.append(
                builder.let(
                    "color_" + part, builder.field(builder.use("color_definition"), "type" if part == "type" else part)
                )
            )
        return ["color_type", "color_ref"]

    def _methods(statements):
        statements.append(builder.let("math", builder.import_local("math", math_llvm.FILE)))
        statements.append(builder.let("libc", builder.import_local("libc", "libc_core.atz")))
        use = builder.use
        f64 = kit.f64

        def math_call(function, *arguments):
            return kit.library_call("math", function, *arguments)

        def ink(channel_0, channel_1, channel_2, amount):
            return builder.module_builder.as_(
                builder.record(
                    entry("channel_0", channel_0),
                    entry("channel_1", channel_1),
                    entry("channel_2", channel_2),
                    entry("amount", amount),
                ),
                kit.lower_use("ink_type"),
            )

        def ink_channel(value, channel):
            """Channel `channel` (0..2) of the ink `value`, or its amount (3)."""
            return builder.field(value, "amount" if channel == 3 else "channel_%d" % channel)

        def rgb(*values):
            return builder.module_builder.as_(builder.tuple(*values), kit.lower_use("rgb_type"))

        def tuple_item(tuple_value, i):
            return builder.module_builder.field(tuple_value, builder.number(i))

        def pixel_value(i):
            """The paper value `i` from the pixel's index (f32), as f64."""
            return kit.call_method(
                kit.call_method(use("data"), "at", kit.add(use("i"), builder.number(i))),
                "to_float",
                kit.lower_use("type_f64"),
            )

        def set_pixel_value(i, value):
            return kit.set(
                kit.call_method(use("data"), "at", kit.add(use("i"), builder.number(i))),
                kit.call_method(value, "to_float", kit.lower_use("type_f32")),
            )

        # sRGB decoding and encoding (the standard curve).
        kit.dependency(
            statements,
            "color_linear",
            ["channel"],
            ["type_f64"],
            "type_f64",
            builder.sequence(
                kit.if_(
                    kit.less_equal(use("channel"), builder.number(0.04045)),
                    kit.return_(kit.divide(use("channel"), builder.number(12.92))),
                ),
                builder.return_(
                    math_call(
                        "math_pow",
                        kit.divide(kit.add(use("channel"), builder.number(0.055)), builder.number(1.055)),
                        kit.f64(2.4),
                    )
                ),
            ),
        )
        # The encoder's table: SRGB_TABLE_SIZE + 1 entries over 0..1 (`_srgb_table`, constant data), read with linear
        # interpolation (within 1/512 of the exact curve).
        statements.append(
            builder.let(
                "srgb_table",
                builder.call(
                    builder.field(builder.use("llvm"), "data_dependency"),
                    builder.record(
                        entry("name", builder.string("color_srgb_table")),
                        entry("element", builder.use("type_u8")),
                        entry("values", builder.tuple(*[builder.number(byte) for byte in _srgb_table()])),
                    ),
                ),
            )
        )

        def table_f64(table, i):
            return kit.call_method(kit.at(table, i), "to_float", kit.lower_use("type_f64"))

        kit.dependency(
            statements,
            "color_srgb",
            ["channel"],
            ["type_f64"],
            "type_u8",
            builder.sequence(
                builder.let("encoder_table", builder.call(kit.lower_use("srgb_table"), builder.tuple())),
                builder.let(
                    "table_position",
                    kit.multiply(
                        math_call("math_clamp", use("channel"), f64(0), f64(1)), builder.number(SRGB_TABLE_SIZE)
                    ),
                ),
                # the table position (`table_position` is clamped non-negative)
                builder.let(
                    "i", kit.call_method(kit.floor(use("table_position")), "trunc", kit.lower_use("type_usize"))
                ),
                kit.if_(
                    kit.greater_equal(use("i"), builder.number(SRGB_TABLE_SIZE)),
                    kit.return_(kit.at(use("encoder_table"), builder.number(SRGB_TABLE_SIZE))),
                ),
                builder.let("lower", table_f64(use("encoder_table"), use("i"))),
                builder.let("upper", table_f64(use("encoder_table"), kit.add(use("i"), builder.number(1)))),
                builder.let(
                    "encoded",
                    kit.add(
                        use("lower"),
                        kit.multiply(
                            kit.subtract(use("upper"), use("lower")),
                            kit.subtract(use("table_position"), kit.to_f64(use("i"))),
                        ),
                    ),
                ),
                builder.return_(
                    kit.call_method(
                        kit.truncate(kit.floor(kit.add(use("encoded"), builder.number(0.5)))),
                        "wrap",
                        kit.lower_use("type_u8"),
                    )
                ),
            ),
        )

        def kubelka_munk_ratio(reflectance):
            """Kubelka-Munk absorption over scattering of a reflectance (kept within 0.001..0.999)."""
            clamped = math_call("math_clamp", reflectance, f64(0.001), f64(0.999))
            return kit.divide(
                kit.multiply(kit.subtract(builder.number(1), clamped), kit.subtract(builder.number(1), clamped)),
                kit.multiply(builder.number(2), clamped),
            )

        # The two models' methods: dependencies over the model handle and the method's argument tuple.
        def method(name, arguments_type, result_type, names, *body):
            kit.dependency(
                statements,
                name,
                ["self", "arguments"],
                ["type_pointer_void", arguments_type],
                result_type,
                builder.sequence(
                    *[
                        builder.let(binding_name, builder.module_builder.field(use("arguments"), builder.number(i)))
                        for i, binding_name in enumerate(names)
                    ],
                    *body,
                ),
            )

        method(
            "rgb_ink",
            "rgb_type",
            "ink_type",
            ["linear_red", "linear_green", "linear_blue"],
            builder.return_(ink(use("linear_red"), use("linear_green"), use("linear_blue"), f64(1))),
        )
        method(
            "km_ink",
            "rgb_type",
            "ink_type",
            ["linear_red", "linear_green", "linear_blue"],
            builder.return_(
                ink(
                    kubelka_munk_ratio(use("linear_red")),
                    kubelka_munk_ratio(use("linear_green")),
                    kubelka_munk_ratio(use("linear_blue")),
                    f64(1),
                )
            ),
        )
        # painting over: the ink's color at coverage `amount` over what is there
        method(
            "rgb_deposit",
            "deposit_arguments_type",
            "type_void",
            ["data", "i", "ink", "amount"],
            builder.let("have", ink_channel(use("ink"), 3)),
            kit.if_(kit.less_equal(use("have"), builder.number(1e-12)), kit.return_()),
            builder.let("clamped_amount", math_call("math_clamp", use("amount"), f64(0), f64(1))),
            *[
                set_pixel_value(
                    channel,
                    kit.add(
                        kit.multiply(kit.divide(ink_channel(use("ink"), channel), use("have")), use("clamped_amount")),
                        kit.multiply(pixel_value(channel), kit.subtract(builder.number(1), use("clamped_amount"))),
                    ),
                )
                for channel in range(3)
            ],
            set_pixel_value(
                3,
                kit.add(
                    use("clamped_amount"),
                    kit.multiply(pixel_value(3), kit.subtract(builder.number(1), use("clamped_amount"))),
                ),
            ),
        )
        # pigment adds to pigment
        method(
            "km_deposit",
            "deposit_arguments_type",
            "type_void",
            ["data", "i", "ink", "amount"],
            builder.let("have", ink_channel(use("ink"), 3)),
            kit.if_(kit.less_equal(use("have"), builder.number(1e-12)), kit.return_()),
            *[
                set_pixel_value(
                    channel,
                    kit.add(
                        pixel_value(channel),
                        kit.multiply(kit.divide(ink_channel(use("ink"), channel), use("have")), use("amount")),
                    ),
                )
                for channel in range(3)
            ],
            set_pixel_value(3, kit.add(pixel_value(3), use("amount"))),
        )
        # taking is the same in both models: a fraction of each value
        method(
            "color_take",
            "take_arguments_type",
            "ink_type",
            ["data", "i", "fraction", "ink"],
            *[
                builder.let("taken_%d" % channel, kit.multiply(pixel_value(channel), use("fraction")))
                for channel in range(4)
            ],
            *[
                set_pixel_value(channel, kit.subtract(pixel_value(channel), use("taken_%d" % channel)))
                for channel in range(4)
            ],
            builder.return_(
                ink(*[kit.add(ink_channel(use("ink"), channel), use("taken_%d" % channel)) for channel in range(4)])
            ),
        )
        # premultiplied color over white
        method(
            "rgb_rgb",
            "rgb_arguments_type",
            "rgb_type",
            ["data", "i"],
            builder.return_(
                rgb(
                    *[
                        kit.add(pixel_value(channel), kit.subtract(builder.number(1), pixel_value(3)))
                        for channel in range(3)
                    ]
                )
            ),
        )
        paper_ratio = ((1 - PAPER) ** 2) / (2 * PAPER)
        method(
            "km_rgb",
            "rgb_arguments_type",
            "rgb_type",
            ["data", "i"],
            *[
                builder.let("ratio_%d" % channel, kit.add(builder.number(paper_ratio), pixel_value(channel)))
                for channel in range(3)
            ],
            builder.return_(
                rgb(
                    *[
                        kit.subtract(
                            kit.add(builder.number(1), use("ratio_%d" % channel)),
                            kit.sqrt(
                                kit.add(
                                    kit.multiply(use("ratio_%d" % channel), use("ratio_%d" % channel)),
                                    kit.multiply(builder.number(2), use("ratio_%d" % channel)),
                                )
                            ),
                        )
                        for channel in range(3)
                    ]
                )
            ),
        )
        kit.dependency(
            statements,
            "color_mix",
            ["held", "refill", "fraction"],
            ["ink_type", "ink_type", "type_f64"],
            "ink_type",
            builder.return_(
                ink(
                    *[
                        math_call(
                            "math_lerp",
                            ink_channel(use("held"), channel),
                            ink_channel(use("refill"), channel),
                            use("fraction"),
                        )
                        for channel in range(4)
                    ]
                )
            ),
        )
        kit.dependency(
            statements,
            "color_gradient",
            ["stops", "position"],
            ["rgbs_ref", "type_f64"],
            "rgb_type",
            builder.sequence(
                builder.let("stop_count", kit.number(builder.field(use("stops"), "len"), "type_usize")),
                kit.if_(kit.equal(use("stop_count"), builder.number(0)), trap(builder)),
                kit.if_(
                    kit.equal(use("stop_count"), builder.number(1)),
                    builder.let("only", kit.call_method(use("stops"), "at", builder.number(0))),
                    kit.return_(
                        rgb(*[kit.call("color_linear", tuple_item(use("only"), channel)) for channel in range(3)])
                    ),
                ),
                builder.let(
                    "stop_position",
                    kit.multiply(
                        math_call("math_clamp", use("position"), f64(0), f64(1)),
                        kit.to_f64(kit.subtract(use("stop_count"), builder.number(1))),
                    ),
                ),
                builder.let(
                    "lower_index",
                    kit.call_method(
                        kit.fmin(
                            kit.floor(use("stop_position")),
                            kit.to_f64(kit.subtract(use("stop_count"), builder.number(2))),
                        ),
                        "trunc",
                        kit.lower_use("type_usize"),
                    ),
                ),
                builder.let("stop_fraction", kit.subtract(use("stop_position"), kit.to_f64(use("lower_index")))),
                builder.let("lower", kit.call_method(use("stops"), "at", use("lower_index"))),
                builder.let(
                    "upper", kit.call_method(use("stops"), "at", kit.add(use("lower_index"), builder.number(1)))
                ),
                builder.return_(
                    rgb(
                        *[
                            math_call(
                                "math_lerp",
                                kit.call("color_linear", tuple_item(use("lower"), channel)),
                                kit.call("color_linear", tuple_item(use("upper"), channel)),
                                use("stop_fraction"),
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
            "color_take",
            "rgb_rgb",
            "km_rgb",
            "color_mix",
            "color_srgb",
            "color_linear",
            "color_gradient",
        ]

    def _impls(statements):
        for model_name in ["rgb", "km"]:
            statements.append(
                builder.let(
                    model_name + "_upcast",
                    builder.field(
                        builder.call(
                            builder.field(builder.use("interface"), "implement"),
                            builder.record(
                                entry("iface", builder.use("color_type")),
                                # a model is stateless: implemented over the null pointer, owning nothing
                                entry("self", builder.use("type_pointer_void")),
                                entry(
                                    "methods",
                                    builder.record(
                                        entry("ink", builder.use(model_name + "_ink")),
                                        entry("deposit", builder.use(model_name + "_deposit")),
                                        entry("take", builder.use("color_take")),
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
        kit.dependency(
            statements,
            "color_new",
            ["model"],
            ["color_model_type"],
            "color_type",
            builder.return_(
                builder.match_of(
                    use("model"),
                    "_",
                    None,
                    entry("rgb", kit.call("rgb_upcast", kit.null())),
                    entry("km", kit.call("km_upcast", kit.null())),
                )
            ),
        )
        return ["color_new"]

    statements = []
    kit.bind(statements)
    for section in [_types, _model, _methods, _impls]:
        section(statements)
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
