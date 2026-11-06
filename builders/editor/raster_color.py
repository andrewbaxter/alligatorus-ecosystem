"""raster-color.atz: how ink mixes, in two swappable models behind one interface (wat target; dependencies, typed with
the ecosystem's libraries).

Wet ink, on the paper or in a bristle, is an `ink_t`, a record of three channels `c0, c1, c2` and an `amount`
(f64) whose meaning is the model's: RGB
premultiplied linear red, green, blue and coverage, mixing by painting over; Kubelka-Munk (three bands) the pigments'
absorption (K, scattering taken as 1) of red, green and blue summed by concentration, and the amount, so mixed inks
absorb what each absorbs (blue and yellow make green). Paper pixels are four f32 values of the same, in an `f32s`
(editor-types.atz) at a pixel's index (its first value's).

A model is a `color` interface value (iface-wasm.atz: `color_t` owned, `color_raw` borrowed): `rc_model(model)`
makes one (owned) for the model `model` (a `cmodel`: `rgb` or `km`, Kubelka-Munk; both implementations are
stateless). Its
methods: `ink((lr, lg, lb))` is one unit of ink of a linear RGB color; `deposit((data, i, ink, amount))` puts
`amount` (0..1) of the ink `ink` (an amount-weighted mixture: its fourth value is its amount) on the pixel at `i` of
`data`; `take((data, i, frac, ink))` takes the fraction `frac` of the pixel's ink and is `ink` plus it; `rgb((data,
i))` is the pixel over white paper as linear RGB (`rgb_t`, three f64). Model-free: `rc_mix(dst, src, frac)` is `dst`
moved the fraction `frac` toward `src` (a reservoir refilled); `rc_srgb(c)` encodes a linear value for display
(a `u8`, rounded); `rc_gradient(stops, t)` is the linear RGB color at `t` (0..1) of the evenly spaced sRGB stops
`stops` (`rgbs_t`: a vec of `rgb_t`, at least one), interpolated in linear light.
"""

from ..collections import iface_wasm
from ..eco_mb import p
from . import component, editor_types
from .component import trap
from ..wasm import math_wasm
from ..wasm.kit import Kit, library

FILE = "raster-color.atz"
# The paper's reflectance (a little below white, so its absorption is finite).
PAPER = 0.97
# The sRGB encoder's table size (entries over 0..1).
LUT_N = 4096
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
        "color_raw",
        "color_ref",
        "cmodel_t",
        "cmodel_rgb",
        "cmodel_km",
    ]
    + ["cmodel_of_index"]
    + ["rgbs_" + f for f in component.VEC_PARTS]
)
EXPORTS = ["rc_model", "rc_mix", "rc_srgb", "rc_gradient"]


def module(e):
    k = Kit(e)

    def _types(x):
        x.append(e.let("types", e.import_local("types", editor_types.FILE)))
        x.append(e.let("enum", e.import_local("enum", "enum-wasm.atz")))
        # the color model: RGB (paint over) or Kubelka-Munk (pigment)
        component.enum(e, x, "cmodel", ["rgb", "km"])
        for n in [
            "f64s_raw",
            "f64s_ref",
            "f32s_raw",
            "f32s_ref",
            "f32s_mut",
            "bytes_t",
            "bytes_new",
        ]:
            x.append(e.let(n, e.fld(e.v("types"), n)))
        x.append(e.let("t_pv", e.call(e.fld(e.v("wasm"), "ptr"), e.v("t_void"))))
        x.append(
            e.let(
                "ink_t",
                e.call(
                    e.fld(e.v("wasm"), "record"),
                    e.rec(*[p(f, e.v("t_f64")) for f in ["c0", "c1", "c2", "amount"]]),
                ),
            )
        )
        x.append(e.let("rgb_t", e.fld(e.v("types"), "rgb_t")))
        x.append(e.let("vec", e.import_local("vec", "vec-wasm.atz")))
        component.vec(e, x, "rgbs", "rgb_t")
        x.append(
            e.let("deposit_args_t", k.tuple_t(["f32s_mut", "t_i32", "ink_t", "t_f64"]))
        )
        x.append(
            e.let("take_args_t", k.tuple_t(["f32s_mut", "t_i32", "t_f64", "ink_t"]))
        )
        x.append(e.let("rgb_args_t", k.tuple_t(["f32s_ref", "t_i32"])))
        return [
            "f64s_raw",
            "f64s_ref",
            "f32s_raw",
            "t_pv",
            "ink_t",
            "rgb_t",
            *["rgbs_" + f for f in component.VEC_PARTS],
            "deposit_args_t",
            "take_args_t",
            "rgb_args_t",
        ]

    def _model(x):
        x.append(e.let("iface", e.import_local("iface", iface_wasm.FILE)))
        x.append(
            e.let(
                "color_r",
                e.call(
                    e.fld(e.v("iface"), "declare"),
                    e.rec(
                        p(
                            "methods",
                            e.rec(
                                *[
                                    p(
                                        m,
                                        e.rec(
                                            p("arg", e.v(arg)),
                                            p("ret", e.v(ret)),
                                            p("self", e.s("shared")),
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
        for f in ["t", "own", "raw", "ref", "mut"]:
            x.append(
                e.let("color_" + f, e.fld(e.v("color_r"), "type" if f == "t" else f))
            )
        return ["color_t", "color_own", "color_raw", "color_ref"]

    def _methods(x):
        x.append(e.let("math", e.import_local("math", math_wasm.FILE)))
        v = e.v
        f = k.f64

        def M(fn, *args):
            return k.lib("math", fn, *args)

        def ink(c0, c1, c2, amount):
            return e.mb.as_(
                e.rec(p("c0", c0), p("c1", c1), p("c2", c2), p("amount", amount)),
                k.lo("ink_t"),
            )

        def inkf(val, c):
            """Channel `c` (0..2) of the ink `val`, or its amount (3)."""
            return e.fld(val, "amount" if c == 3 else "c%d" % c)

        def rgb(*vals):
            return e.mb.as_(e.tup(*vals), k.lo("rgb_t"))

        def fld(tup, i):
            return e.mb.field(tup, e.n(i))

        def px(i):
            """The paper value `i` from the pixel's index (f32), as f64."""
            return k.m(
                k.m(v("data"), "at", k.add(v("i"), e.n(i))), "to_float", k.lo("t_f64")
            )

        def set_px(i, val):
            return k.set(
                k.m(v("data"), "at", k.add(v("i"), e.n(i))),
                k.m(val, "to_float", k.lo("t_f32")),
            )

        # sRGB decoding and encoding (the standard curve).
        k.dep(
            x,
            "rc_linear",
            ["c"],
            ["t_f64"],
            "t_f64",
            e.seq(
                k.if_(k.le(v("c"), e.n(0.04045)), k.ret(k.div(v("c"), e.n(12.92)))),
                e.ret(
                    M("m_pow", k.div(k.add(v("c"), e.n(0.055)), e.n(1.055)), k.f64(2.4))
                ),
            ),
        )
        k.dep(
            x,
            "rc_srgb_exact",
            ["c"],
            ["t_f64"],
            "t_u8",
            e.seq(
                e.let("cl", M("m_clamp", v("c"), f(0), f(1))),
                e.let(
                    "s",
                    k.ifelse(
                        k.le(v("cl"), e.n(0.0031308)),
                        k.mul(v("cl"), e.n(12.92)),
                        k.sub(
                            k.mul(e.n(1.055), M("m_pow", v("cl"), k.f64(1 / 2.4))),
                            e.n(0.055),
                        ),
                    ),
                ),
                e.ret(
                    k.m(
                        k.trunc(k.floor(k.add(k.mul(v("s"), e.n(255)), e.n(0.5)))),
                        "wrap",
                        k.lo("t_u8"),
                    )
                ),
            ),
        )

        # The encoder's table: LUT_N + 1 entries over 0..1, read with linear interpolation (within 1/512 of the
        # exact curve). The module's one global: a static cell holding an option of the owned byte vec, none until
        # the first use makes it.
        x.append(e.let("record", e.import_local("record", component.RECORD_FILE)))
        x.append(e.let("option", e.import_local("option", "option-wasm.atz")))
        x.append(
            e.let("lut_opt_r", e.call(e.fld(e.v("option"), "type"), e.v("bytes_t")))
        )
        for fname, g in [("t", "type"), ("some", "some")]:
            x.append(e.let("lut_opt_" + fname, e.fld(e.v("lut_opt_r"), g)))
        x.append(
            e.let(
                "lut_s",
                e.call(e.fld(e.v("wasm"), "record"), e.rec(p("lut", e.v("lut_opt_t")))),
            )
        )
        x.append(e.let("lut_lay", e.call(e.fld(e.v("record"), "over"), e.v("lut_s"))))
        x.append(e.let("lut_raw", e.fld(e.v("lut_lay"), "raw")))
        x.append(
            e.let(
                "rc_lut",
                e.call(
                    e.fld(e.v("wasm"), "alloc_dep"),
                    e.rec(
                        p("name", e.s("rc_lut")),
                        p("size", e.fld(e.v("lut_lay"), "size")),
                    ),
                ),
            )
        )

        def lut_place():
            """The cell's place: the option of the owned table."""
            return e.fld(k.ptr_of(k.block_addr("rc_lut"), "lut_raw"), "lut")

        def lut_f64(table, i):
            return k.m(
                e.mb.as_(k.m(table, "at", i), k.lo("t_u8")), "to_float", k.lo("t_f64")
            )

        k.dep(
            x,
            "rc_lut_fill",
            [],
            [],
            "t_void",
            e.match_of(
                lut_place(),
                "__l",
                None,
                p("some", e.seq()),
                p(
                    "none",
                    e.seq(
                        e.let("b", k.call("bytes_new", e.tup())),
                        k.for_(
                            "i",
                            0,
                            e.n(LUT_N + 1),
                            "entries",
                            k.m(
                                v("b"),
                                "push",
                                k.dcall(
                                    "rc_srgb_exact", k.div(k.to_f64(v("i")), e.n(LUT_N))
                                ),
                            ),
                        ),
                        k.set(
                            lut_place(),
                            k.call("lut_opt_some", k.m(v("b"), "move", e.tup())),
                        ),
                    ),
                ),
            ),
        )
        k.dep(
            x,
            "rc_srgb",
            ["c"],
            ["t_f64"],
            "t_u8",
            e.seq(
                k.dcall("rc_lut_fill"),
                e.let("t", k.mul(M("m_clamp", v("c"), f(0), f(1)), e.n(LUT_N))),
                e.let("i", k.trunc(k.floor(v("t")))),
                e.let("out", e.mb.as_(e.n(0), k.lo("t_u8"))),
                e.match_of(
                    lut_place(),
                    "l",
                    None,
                    # the fill above made the table
                    p("none", trap(e)),
                    p(
                        "some",
                        k.ifelse(
                            k.ge(v("i"), e.n(LUT_N)),
                            k.set(
                                v("out"),
                                e.mb.as_(k.m(v("l"), "at", e.n(LUT_N)), k.lo("t_u8")),
                            ),
                            e.seq(
                                e.let("a", lut_f64(v("l"), v("i"))),
                                e.let("b", lut_f64(v("l"), k.add(v("i"), e.n(1)))),
                                e.let(
                                    "s",
                                    k.add(
                                        v("a"),
                                        k.mul(
                                            k.sub(v("b"), v("a")),
                                            k.sub(v("t"), k.to_f64(v("i"))),
                                        ),
                                    ),
                                ),
                                k.set(
                                    v("out"),
                                    k.m(
                                        k.trunc(k.floor(k.add(v("s"), e.n(0.5)))),
                                        "wrap",
                                        k.lo("t_u8"),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                e.ret(v("out")),
            ),
        )

        def ks(r):
            """Kubelka-Munk absorption over scattering of a reflectance (kept within 0.001..0.999)."""
            rr = M("m_clamp", r, f(0.001), f(0.999))
            return k.div(k.mul(k.sub(e.n(1), rr), k.sub(e.n(1), rr)), k.mul(e.n(2), rr))

        # The two models' methods: dependencies over the model handle and the method's argument tuple.
        def method(name, args_t, ret, names, *body_):
            k.dep(
                x,
                name,
                ["self", "args"],
                ["t_pv", args_t],
                ret,
                e.seq(
                    *[
                        e.let(n, e.mb.field(v("args"), e.n(i)))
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
            e.ret(ink(v("lr"), v("lg"), v("lb"), f(1))),
        )
        method(
            "km_ink",
            "rgb_t",
            "ink_t",
            ["lr", "lg", "lb"],
            e.ret(ink(ks(v("lr")), ks(v("lg")), ks(v("lb")), f(1))),
        )
        # painting over: the ink's color at coverage `amount` over what is there
        method(
            "rgb_deposit",
            "deposit_args_t",
            "t_void",
            ["data", "i", "ink", "amount"],
            e.let("have", inkf(v("ink"), 3)),
            k.if_(k.le(v("have"), e.n(1e-12)), k.ret()),
            e.let("a", M("m_clamp", v("amount"), f(0), f(1))),
            *[
                set_px(
                    c,
                    k.add(
                        k.mul(k.div(inkf(v("ink"), c), v("have")), v("a")),
                        k.mul(px(c), k.sub(e.n(1), v("a"))),
                    ),
                )
                for c in range(3)
            ],
            set_px(3, k.add(v("a"), k.mul(px(3), k.sub(e.n(1), v("a"))))),
        )
        # pigment adds to pigment
        method(
            "km_deposit",
            "deposit_args_t",
            "t_void",
            ["data", "i", "ink", "amount"],
            e.let("have", inkf(v("ink"), 3)),
            k.if_(k.le(v("have"), e.n(1e-12)), k.ret()),
            *[
                set_px(
                    c,
                    k.add(
                        px(c), k.mul(k.div(inkf(v("ink"), c), v("have")), v("amount"))
                    ),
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
            *[e.let("t%d" % c, k.mul(px(c), v("frac"))) for c in range(4)],
            *[set_px(c, k.sub(px(c), v("t%d" % c))) for c in range(4)],
            e.ret(ink(*[k.add(inkf(v("ink"), c), v("t%d" % c)) for c in range(4)])),
        )
        # premultiplied color over white
        method(
            "rgb_rgb",
            "rgb_args_t",
            "rgb_t",
            ["data", "i"],
            e.ret(rgb(*[k.add(px(c), k.sub(e.n(1), px(3))) for c in range(3)])),
        )
        paper_k = ((1 - PAPER) ** 2) / (2 * PAPER)
        method(
            "km_rgb",
            "rgb_args_t",
            "rgb_t",
            ["data", "i"],
            *[e.let("q%d" % c, k.add(e.n(paper_k), px(c))) for c in range(3)],
            e.ret(
                rgb(
                    *[
                        k.sub(
                            k.add(e.n(1), v("q%d" % c)),
                            k.sqrt(
                                k.add(
                                    k.mul(v("q%d" % c), v("q%d" % c)),
                                    k.mul(e.n(2), v("q%d" % c)),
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
            e.ret(
                ink(
                    *[
                        M("m_lerp", inkf(v("dst"), c), inkf(v("src"), c), v("frac"))
                        for c in range(4)
                    ]
                )
            ),
        )
        k.dep(
            x,
            "rc_gradient",
            ["stops", "t"],
            ["rgbs_ref", "t_f64"],
            "rgb_t",
            e.seq(
                e.let("n", e.mb.as_(e.fld(v("stops"), "len"), k.lo("t_i32"))),
                k.if_(k.le(v("n"), e.n(0)), trap(e)),
                k.if_(
                    k.eq(v("n"), e.n(1)),
                    e.let("only", k.m(v("stops"), "at", e.n(0))),
                    k.ret(
                        rgb(
                            *[k.dcall("rc_linear", fld(v("only"), c)) for c in range(3)]
                        )
                    ),
                ),
                e.let(
                    "pos",
                    k.mul(
                        M("m_clamp", v("t"), f(0), f(1)),
                        k.to_f64(k.sub(v("n"), e.n(1))),
                    ),
                ),
                e.let(
                    "i0",
                    k.trunc(k.fmin(k.floor(v("pos")), k.to_f64(k.sub(v("n"), e.n(2))))),
                ),
                e.let("fr", k.sub(v("pos"), k.to_f64(v("i0")))),
                e.let("a", k.m(v("stops"), "at", v("i0"))),
                e.let("b", k.m(v("stops"), "at", k.add(v("i0"), e.n(1)))),
                e.ret(
                    rgb(
                        *[
                            M(
                                "m_lerp",
                                k.dcall("rc_linear", fld(v("a"), c)),
                                k.dcall("rc_linear", fld(v("b"), c)),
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
                e.let(
                    pre + "_up",
                    e.fld(
                        e.call(
                            e.fld(e.v("iface"), "impl"),
                            e.rec(
                                p("iface", e.v("color_t")),
                                # a model is stateless: implemented over the null pointer, owning nothing
                                p("self", e.v("t_pv")),
                                p(
                                    "methods",
                                    e.rec(
                                        p("ink", e.v(pre + "_ink")),
                                        p("deposit", e.v(pre + "_deposit")),
                                        p("take", e.v("rc_take_m")),
                                        p("rgb", e.v(pre + "_rgb")),
                                    ),
                                ),
                            ),
                        ),
                        "upcast",
                    ),
                )
            )
        v = e.v
        k.dep(
            x,
            "rc_model",
            ["model"],
            ["cmodel_t"],
            "color_t",
            e.ret(
                e.match_of(
                    v("model"),
                    "_",
                    None,
                    p("rgb", k.dcall("rgb_up", k.ptr_of(k.i32(0), "t_pv"))),
                    p("km", k.dcall("km_up", k.ptr_of(k.i32(0), "t_pv"))),
                )
            ),
        )
        return ["rc_model"]

    x = []
    k.bind(x)
    for section in [_types, _model, _methods, _impls]:
        section(x)
    return library(e, x, TYPE_EXPORTS, EXPORTS)
