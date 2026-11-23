"""editor-fit-test.atz: a WASI app checking editor-fit.atz: fitting a recorded quarter circle gives few nodes, ends
near the ends, a curve near the circle, the pressure channel kept and the speed computed into the track; it prints
the index of the first failed check (exit status 1)."""

import math

from ..numeric import math_llvm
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


def module(builder):
    def checks(k):
        v = builder.use

        def S(f, *args):
            return k.lib("spline", f, *args)

        def F(f, *args):
            return k.lib("fit", f, *args)

        def near(a, b, tol):
            return k.le(k.fabs(k.sub(a, b)), builder.number(tol))

        def col(vec_, name, i):
            """The field `name` of element `i` of the vec `vec_` (samples)."""
            return builder.field(k.m(vec_, "at", i), name)

        def nat(sp, name, i):
            return builder.field(
                builder.module_builder.as_(
                    k.m(builder.field(sp, "nodes"), "at", i),
                    builder.lower(builder.field(builder.use("spline"), "node_mut")),
                ),
                name,
            )

        def count(vec_):
            return builder.field(vec_, "len")

        out = [builder.let("segs", S("segs_new")), builder.let("smp", S("samples_new"))]
        # fitting the quarter circle: few nodes, ends near the ends, the curve near the circle, pressure kept and the
        # speed (channel 1, computed into the track: a quarter of a 100 mm circle per second)
        out.append(builder.let("track", F("track_new")))
        for i, (t, x, y, pr) in enumerate(RAW):
            if i == 0:
                speed = 0
            else:
                tp, xp, yp, _ = RAW[i - 1]
                speed = math.hypot(x - xp, y - yp) * 1000 / (t - tp)
            if i == 0:
                speed = math.hypot(RAW[1][1] - x, RAW[1][2] - y) * 1000 / (RAW[1][0] - t)
            out += [
                builder.let("cs", k.call("f64s_new", builder.tuple())),
                *[k.m(v("cs"), "push", k.f64(val)) for val in [pr, speed]],
                k.m(
                    v("track"),
                    "push",
                    builder.call(
                        builder.lower(builder.field(builder.use("fit"), "tsample_make")),
                        builder.record(
                            builder.entry("t", k.f64(t)),
                            builder.entry("x", k.f64(x)),
                            builder.entry("y", k.f64(y)),
                            builder.entry("c", k.m(v("cs"), "move", builder.tuple())),
                        ),
                    ),
                ),
            ]
        out += [
            builder.let("fit", S("sp_new", builder.number(2))),
            F("fit_spline", v("track"), builder.number(2), k.f64(0.5), v("fit")),
            k.check(k.ge(S("sp_count", v("fit")), builder.number(3))),
            k.check(k.le(S("sp_count", v("fit")), builder.number(20))),
            k.check(near(nat(v("fit"), "x", builder.number(0)), builder.number(50), 1.0)),
            k.check(near(nat(v("fit"), "y", builder.number(0)), builder.number(0), 1.0)),
            S("sp_prepare", v("fit"), v("segs")),
            k.check(near(S("sp_length", v("segs")), builder.number(math.pi * 25), 2.0)),
            S("sp_sample", v("fit"), v("segs"), k.f64(2), v("smp")),
            builder.let("worst", k.f64(0)),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                count(v("smp")),
                "circle",
                builder.let(
                    "off",
                    k.fabs(
                        k.sub(
                            k.lib(
                                "math",
                                "m_hypot",
                                col(v("smp"), "x", v("i")),
                                col(v("smp"), "y", v("i")),
                            ),
                            builder.number(50),
                        )
                    ),
                ),
                k.if_(k.gt(v("off"), v("worst")), builder.module_builder.set(v("worst"), v("off"))),
            ),
            k.check(k.lt(v("worst"), builder.number(0.3))),
            builder.let("mid", k.div(count(v("smp")), builder.number(2))),
            k.check(
                near(sample_channel_at(k, builder, v("smp"), v("mid"), builder.number(0)), builder.number(0.5), 0.1)
            ),
            k.check(
                near(
                    sample_channel_at(k, builder, v("smp"), v("mid"), builder.number(1)),
                    builder.number(math.pi * 25),
                    3.0,
                )
            ),
            k.check(
                near(
                    track_channel_at(k, builder, v("track"), builder.number(50), builder.number(0)),
                    builder.number(0.5),
                    1e-9,
                )
            ),
        ]
        return out

    return wasi_test.module(
        builder,
        [
            ("math", math_llvm.FILE),
            ("spline", vector_spline.FILE),
            ("fit", editor_fit.FILE),
        ],
        checks,
    )
