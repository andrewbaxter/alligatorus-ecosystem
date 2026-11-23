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
LUT_N = 4096


def _srgb_table():
    """The sRGB encoder's table: entry i the standard curve's encoding of i / LUT_N as a byte, rounded."""
    out = []
    for i in range(LUT_N + 1):
        c = i / LUT_N
        s = c * 12.92 if c <= 0.0031308 else 1.055 * math.pow(c, 1 / 2.4) - 0.055
        out.append(math.floor(s * 255 + 0.5))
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
    + ["rgbs_" + f for f in component.VEC_PARTS]
)
EXPORTS = ["rc_model", "rc_mix", "rc_srgb", "rc_gradient"]


def module(builder):
    k = Kit(builder)

    def _types(x):
        x.append(builder.let("types", builder.import_local("types", editor_types.FILE)))
        x.append(builder.let("enum", builder.import_local("enum", "enum-llvm.atz")))
        # the color model: RGB (paint over) or Kubelka-Munk (pigment)
        component.enum(builder, x, "cmodel", ["rgb", "km"])
        for n in [
            "f64s_ref",
            "f32s_ref",
            "f32s_mut",
            "bytes_t",
            "bytes_new",
        ]:
            x.append(builder.let(n, builder.field(builder.use("types"), n)))
        x.append(
            builder.let(
                "ink_t",
                builder.call(
                    builder.field(builder.use("llvm"), "record"),
                    builder.record(*[entry(f, builder.use("t_f64")) for f in ["c0", "c1", "c2", "amount"]]),
                ),
            )
        )
        x.append(builder.let("rgb_t", builder.field(builder.use("types"), "rgb_t")))
        x.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
        component.vec(builder, x, "rgbs", "rgb_t")
        x.append(builder.let("deposit_args_t", k.tuple_t(["f32s_mut", "t_usize", "ink_t", "t_f64"])))
        x.append(builder.let("take_args_t", k.tuple_t(["f32s_mut", "t_usize", "t_f64", "ink_t"])))
        x.append(builder.let("rgb_args_t", k.tuple_t(["f32s_ref", "t_usize"])))
        return [
            "f64s_ref",
            "t_pv",
            "ink_t",
            "rgb_t",
            *["rgbs_" + f for f in component.VEC_PARTS],
            "deposit_args_t",
            "take_args_t",
            "rgb_args_t",
        ]

    def _model(x):
        x.append(builder.let("iface", builder.import_local("iface", iface_lib.FILE)))
        x.append(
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
                                        m,
                                        builder.record(
                                            entry("arg", builder.use(arg)),
                                            entry("ret", builder.use(ret)),
                                            entry("self", builder.string("shared")),
                                        ),
                                    )
                                    for m, arg, ret in METHODS
                                ]
                            ),
                        )
                    ),
                ),
            )
        )
        for f in ["t", "ref", "mut"]:
            x.append(builder.let("color_" + f, builder.field(builder.use("color_r"), "type" if f == "t" else f)))
        return ["color_t", "color_ref"]

    def _methods(x):
        x.append(builder.let("math", builder.import_local("math", math_llvm.FILE)))
        x.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
        v = builder.use
        f = k.f64

        def M(fn, *args):
            return k.lib("math", fn, *args)

        def ink(c0, c1, c2, amount):
            return builder.module_builder.as_(
                builder.record(entry("c0", c0), entry("c1", c1), entry("c2", c2), entry("amount", amount)),
                k.lo("ink_t"),
            )

        def inkf(val, c):
            """Channel `c` (0..2) of the ink `val`, or its amount (3)."""
            return builder.field(val, "amount" if c == 3 else "c%d" % c)

        def rgb(*vals):
            return builder.module_builder.as_(builder.tuple(*vals), k.lo("rgb_t"))

        def fld(tup, i):
            return builder.module_builder.field(tup, builder.number(i))

        def px(i):
            """The paper value `i` from the pixel's index (f32), as f64."""
            return k.m(k.m(v("data"), "at", k.add(v("i"), builder.number(i))), "to_float", k.lo("t_f64"))

        def set_px(i, val):
            return k.set(
                k.m(v("data"), "at", k.add(v("i"), builder.number(i))),
                k.m(val, "to_float", k.lo("t_f32")),
            )

        # sRGB decoding and encoding (the standard curve).
        k.dep(
            x,
            "rc_linear",
            ["c"],
            ["t_f64"],
            "t_f64",
            builder.sequence(
                k.if_(k.le(v("c"), builder.number(0.04045)), k.ret(k.div(v("c"), builder.number(12.92)))),
                builder.return_(
                    M("m_pow", k.div(k.add(v("c"), builder.number(0.055)), builder.number(1.055)), k.f64(2.4))
                ),
            ),
        )
        # The encoder's table: LUT_N + 1 entries over 0..1 (`_srgb_table`, constant data), read with linear
        # interpolation (within 1/512 of the exact curve).
        x.append(
            builder.let(
                "srgb_table",
                builder.call(
                    builder.field(builder.use("llvm"), "data_dep"),
                    builder.record(
                        entry("name", builder.string("rc_srgb_table")),
                        entry("elem", builder.use("t_u8")),
                        entry("values", builder.tuple(*[builder.number(b) for b in _srgb_table()])),
                    ),
                ),
            )
        )

        def lut_f64(table, i):
            return k.m(k.at(table, i), "to_float", k.lo("t_f64"))

        k.dep(
            x,
            "rc_srgb",
            ["c"],
            ["t_f64"],
            "t_u8",
            builder.sequence(
                builder.let("l", builder.call(k.lo("srgb_table"), builder.tuple())),
                builder.let("t", k.mul(M("m_clamp", v("c"), f(0), f(1)), builder.number(LUT_N))),
                # the table position (`t` is clamped non-negative)
                builder.let("i", k.m(k.floor(v("t")), "trunc", k.lo("t_usize"))),
                k.if_(k.ge(v("i"), builder.number(LUT_N)), k.ret(k.at(v("l"), builder.number(LUT_N)))),
                builder.let("a", lut_f64(v("l"), v("i"))),
                builder.let("b", lut_f64(v("l"), k.add(v("i"), builder.number(1)))),
                builder.let("s", k.add(v("a"), k.mul(k.sub(v("b"), v("a")), k.sub(v("t"), k.to_f64(v("i")))))),
                builder.return_(k.m(k.trunc(k.floor(k.add(v("s"), builder.number(0.5)))), "wrap", k.lo("t_u8"))),
            ),
        )

        def ks(r):
            """Kubelka-Munk absorption over scattering of a reflectance (kept within 0.001..0.999)."""
            rr = M("m_clamp", r, f(0.001), f(0.999))
            return k.div(
                k.mul(k.sub(builder.number(1), rr), k.sub(builder.number(1), rr)), k.mul(builder.number(2), rr)
            )

        # The two models' methods: dependencies over the model handle and the method's argument tuple.
        def method(name, args_t, ret, names, *body_):
            k.dep(
                x,
                name,
                ["self", "args"],
                ["t_pv", args_t],
                ret,
                builder.sequence(
                    *[
                        builder.let(n, builder.module_builder.field(v("args"), builder.number(i)))
                        for i, n in enumerate(names)
                    ],
                    *body_,
                ),
            )

        method(
            "rgb_ink",
            "rgb_t",
            "ink_t",
            ["lr", "lg", "lb"],
            builder.return_(ink(v("lr"), v("lg"), v("lb"), f(1))),
        )
        method(
            "km_ink",
            "rgb_t",
            "ink_t",
            ["lr", "lg", "lb"],
            builder.return_(ink(ks(v("lr")), ks(v("lg")), ks(v("lb")), f(1))),
        )
        # painting over: the ink's color at coverage `amount` over what is there
        method(
            "rgb_deposit",
            "deposit_args_t",
            "t_void",
            ["data", "i", "ink", "amount"],
            builder.let("have", inkf(v("ink"), 3)),
            k.if_(k.le(v("have"), builder.number(1e-12)), k.ret()),
            builder.let("a", M("m_clamp", v("amount"), f(0), f(1))),
            *[
                set_px(
                    c,
                    k.add(
                        k.mul(k.div(inkf(v("ink"), c), v("have")), v("a")),
                        k.mul(px(c), k.sub(builder.number(1), v("a"))),
                    ),
                )
                for c in range(3)
            ],
            set_px(3, k.add(v("a"), k.mul(px(3), k.sub(builder.number(1), v("a"))))),
        )
        # pigment adds to pigment
        method(
            "km_deposit",
            "deposit_args_t",
            "t_void",
            ["data", "i", "ink", "amount"],
            builder.let("have", inkf(v("ink"), 3)),
            k.if_(k.le(v("have"), builder.number(1e-12)), k.ret()),
            *[
                set_px(
                    c,
                    k.add(px(c), k.mul(k.div(inkf(v("ink"), c), v("have")), v("amount"))),
                )
                for c in range(3)
            ],
            set_px(3, k.add(px(3), v("amount"))),
        )
        # taking is the same in both models: a fraction of each value
        method(
            "rc_take_m",
            "take_args_t",
            "ink_t",
            ["data", "i", "frac", "ink"],
            *[builder.let("t%d" % c, k.mul(px(c), v("frac"))) for c in range(4)],
            *[set_px(c, k.sub(px(c), v("t%d" % c))) for c in range(4)],
            builder.return_(ink(*[k.add(inkf(v("ink"), c), v("t%d" % c)) for c in range(4)])),
        )
        # premultiplied color over white
        method(
            "rgb_rgb",
            "rgb_args_t",
            "rgb_t",
            ["data", "i"],
            builder.return_(rgb(*[k.add(px(c), k.sub(builder.number(1), px(3))) for c in range(3)])),
        )
        paper_k = ((1 - PAPER) ** 2) / (2 * PAPER)
        method(
            "km_rgb",
            "rgb_args_t",
            "rgb_t",
            ["data", "i"],
            *[builder.let("q%d" % c, k.add(builder.number(paper_k), px(c))) for c in range(3)],
            builder.return_(
                rgb(
                    *[
                        k.sub(
                            k.add(builder.number(1), v("q%d" % c)),
                            k.sqrt(
                                k.add(
                                    k.mul(v("q%d" % c), v("q%d" % c)),
                                    k.mul(builder.number(2), v("q%d" % c)),
                                )
                            ),
                        )
                        for c in range(3)
                    ]
                )
            ),
        )
        k.dep(
            x,
            "rc_mix",
            ["dst", "src", "frac"],
            ["ink_t", "ink_t", "t_f64"],
            "ink_t",
            builder.return_(ink(*[M("m_lerp", inkf(v("dst"), c), inkf(v("src"), c), v("frac")) for c in range(4)])),
        )
        k.dep(
            x,
            "rc_gradient",
            ["stops", "t"],
            ["rgbs_ref", "t_f64"],
            "rgb_t",
            builder.sequence(
                builder.let("n", k.num(builder.field(v("stops"), "len"), "t_usize")),
                k.if_(k.eq(v("n"), builder.number(0)), trap(builder)),
                k.if_(
                    k.eq(v("n"), builder.number(1)),
                    builder.let("only", k.m(v("stops"), "at", builder.number(0))),
                    k.ret(rgb(*[k.call("rc_linear", fld(v("only"), c)) for c in range(3)])),
                ),
                builder.let(
                    "pos",
                    k.mul(
                        M("m_clamp", v("t"), f(0), f(1)),
                        k.to_f64(k.sub(v("n"), builder.number(1))),
                    ),
                ),
                builder.let(
                    "i0",
                    k.m(
                        k.fmin(k.floor(v("pos")), k.to_f64(k.sub(v("n"), builder.number(2)))), "trunc", k.lo("t_usize")
                    ),
                ),
                builder.let("fr", k.sub(v("pos"), k.to_f64(v("i0")))),
                builder.let("a", k.m(v("stops"), "at", v("i0"))),
                builder.let("b", k.m(v("stops"), "at", k.add(v("i0"), builder.number(1)))),
                builder.return_(
                    rgb(
                        *[
                            M(
                                "m_lerp",
                                k.call("rc_linear", fld(v("a"), c)),
                                k.call("rc_linear", fld(v("b"), c)),
                                v("fr"),
                            )
                            for c in range(3)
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

    def _impls(x):
        for pre in ["rgb", "km"]:
            x.append(
                builder.let(
                    pre + "_up",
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
                                        entry("ink", builder.use(pre + "_ink")),
                                        entry("deposit", builder.use(pre + "_deposit")),
                                        entry("take", builder.use("rc_take_m")),
                                        entry("rgb", builder.use(pre + "_rgb")),
                                    ),
                                ),
                            ),
                        ),
                        "upcast",
                    ),
                )
            )
        v = builder.use
        k.dep(
            x,
            "rc_model",
            ["model"],
            ["cmodel_t"],
            "color_t",
            builder.return_(
                builder.match_of(
                    v("model"),
                    "_",
                    None,
                    entry("rgb", k.call("rgb_up", k.null())),
                    entry("km", k.call("km_up", k.null())),
                )
            ),
        )
        return ["rc_model"]

    x = []
    k.bind(x)
    for section in [_types, _model, _methods, _impls]:
        section(x)
    return library(builder, x, TYPE_EXPORTS, EXPORTS)
