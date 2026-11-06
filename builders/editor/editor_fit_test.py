"""editor-fit-test.atz: a WASI app checking editor-fit.atz: fitting a recorded quarter circle gives few nodes, ends
near the ends, a curve near the circle, the pressure channel kept and the speed computed into the track; it prints
the index of the first failed check (exit status 1)."""

import math

from ..wasm import math_wasm
from . import wasi_test, vector_spline, editor_fit
from .vector_spline import sample_channel_at
from .editor_fit import track_channel_at

# A quarter circle of radius 50 mm recorded at 100 samples a second over a second: t, x, y, pressure.
RAW = [
    (
        i * 10.0,
        50 * math.cos(math.pi / 2 * i / 100),
        50 * math.sin(math.pi / 2 * i / 100),
        i / 100,
    )
    for i in range(101)
]


def module(e):
    def checks(k):
        v = e.v

        def S(f, *args):
            return k.lib("spline", f, *args)

        def F(f, *args):
            return k.lib("fit", f, *args)

        def near(a, b, tol):
            return k.le(k.fabs(k.sub(a, b)), e.n(tol))

        def col(vec_, name, i):
            """The field `name` of element `i` of the vec `vec_` (samples)."""
            return e.fld(k.m(vec_, "at", i), name)

        def nat(sp, name, i):
            return e.fld(
                e.mb.as_(
                    k.m(e.fld(sp, "nodes"), "at", i),
                    e.lower(e.fld(e.v("spline"), "node_mut")),
                ),
                name,
            )

        def count(vec_):
            return e.fld(vec_, "len")

        out = [e.let("segs", S("segs_new")), e.let("smp", S("samples_new"))]
        # fitting the quarter circle: few nodes, ends near the ends, the curve near the circle, pressure kept and the
        # speed (channel 1, computed into the track: a quarter of a 100 mm circle per second)
        out.append(e.let("track", F("track_new")))
        for i, (t, x, y, pr) in enumerate(RAW):
            if i == 0:
                speed = 0
            else:
                tp, xp, yp, _ = RAW[i - 1]
                speed = math.hypot(x - xp, y - yp) * 1000 / (t - tp)
            if i == 0:
                speed = (
                    math.hypot(RAW[1][1] - x, RAW[1][2] - y) * 1000 / (RAW[1][0] - t)
                )
            out += [
                e.let("cs", k.call("f64s_new", e.tup())),
                *[k.m(v("cs"), "push", k.f64(val)) for val in [pr, speed]],
                k.m(
                    v("track"),
                    "push",
                    e.call(
                        e.lower(e.fld(e.v("fit"), "tsample_make")),
                        e.rec(
                            e.p("t", k.f64(t)),
                            e.p("x", k.f64(x)),
                            e.p("y", k.f64(y)),
                            e.p("c", k.m(v("cs"), "move", e.tup())),
                        ),
                    ),
                ),
            ]
        out += [
            e.let("fit", S("sp_new", e.n(2))),
            F("fit_spline", v("track"), e.n(2), k.f64(0.5), v("fit")),
            k.check(k.ge(S("sp_count", v("fit")), e.n(3))),
            k.check(k.le(S("sp_count", v("fit")), e.n(20))),
            k.check(near(nat(v("fit"), "x", e.n(0)), e.n(50), 1.0)),
            k.check(near(nat(v("fit"), "y", e.n(0)), e.n(0), 1.0)),
            S("sp_prepare", v("fit"), v("segs")),
            k.check(near(S("sp_length", v("segs")), e.n(math.pi * 25), 2.0)),
            S("sp_sample", v("fit"), v("segs"), k.f64(2), v("smp")),
            e.let("worst", k.f64(0)),
            k.for_(
                "i",
                0,
                count(v("smp")),
                "circle",
                e.let(
                    "off",
                    k.fabs(
                        k.sub(
                            k.lib(
                                "math",
                                "m_hypot",
                                col(v("smp"), "x", v("i")),
                                col(v("smp"), "y", v("i")),
                            ),
                            e.n(50),
                        )
                    ),
                ),
                k.if_(k.gt(v("off"), v("worst")), e.mb.set(v("worst"), v("off"))),
            ),
            k.check(k.lt(v("worst"), e.n(0.3))),
            e.let("mid", k.div(e.mb.as_(count(v("smp")), k.lo("t_i32")), e.n(2))),
            k.check(
                near(sample_channel_at(k, e, v("smp"), v("mid"), e.n(0)), e.n(0.5), 0.1)
            ),
            k.check(
                near(
                    sample_channel_at(k, e, v("smp"), v("mid"), e.n(1)),
                    e.n(math.pi * 25),
                    3.0,
                )
            ),
            k.check(
                near(
                    track_channel_at(k, e, v("track"), e.n(50), e.n(0)), e.n(0.5), 1e-9
                )
            ),
        ]
        return out

    return wasi_test.module(
        e,
        [
            ("math", math_wasm.FILE),
            ("spline", vector_spline.FILE),
            ("fit", editor_fit.FILE),
        ],
        checks,
    )
