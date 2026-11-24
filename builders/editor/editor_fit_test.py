"""editor_fit_test.atz: a WASI app checking editor_fit.atz: fitting a recorded quarter circle gives few nodes, ends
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
    def checks(kit):
        use = builder.use

        def spline_call(function, *arguments):
            return kit.library_call("spline", function, *arguments)

        def fit_call(function, *arguments):
            return kit.library_call("fit", function, *arguments)

        def near(actual, expected, tolerance):
            return kit.less_equal(kit.fabs(kit.subtract(actual, expected)), builder.number(tolerance))

        def field_of(elements, name, i):
            """The field `name` of element `i` of the vec `elements` (samples)."""
            return builder.field(kit.call_method(elements, "at", i), name)

        def node_field(spline, name, i):
            return builder.field(
                builder.module_builder.as_(
                    kit.call_method(builder.field(spline, "nodes"), "at", i),
                    builder.lower(builder.field(builder.use("spline"), "node_mut")),
                ),
                name,
            )

        def count(elements):
            return builder.field(elements, "len")

        out = [builder.let("segments", spline_call("segments_new")), builder.let("samples", spline_call("samples_new"))]
        # fitting the quarter circle: few nodes, ends near the ends, the curve near the circle, pressure kept and the
        # speed (channel 1, computed into the track: a quarter of a 100 mm circle per second)
        out.append(builder.let("track", fit_call("track_new")))
        for i, (time, x, y, pressure) in enumerate(RAW):
            if i == 0:
                speed = 0
            else:
                time_before, x_before, y_before, _ = RAW[i - 1]
                speed = math.hypot(x - x_before, y - y_before) * 1000 / (time - time_before)
            if i == 0:
                speed = math.hypot(RAW[1][1] - x, RAW[1][2] - y) * 1000 / (RAW[1][0] - time)
            out += [
                builder.let("channel_values", kit.call("f64s_new", builder.tuple())),
                *[kit.call_method(use("channel_values"), "push", kit.f64(value)) for value in [pressure, speed]],
                kit.call_method(
                    use("track"),
                    "push",
                    builder.call(
                        builder.lower(builder.field(builder.use("fit"), "track_sample_make")),
                        builder.record(
                            builder.entry("t", kit.f64(time)),
                            builder.entry("x", kit.f64(x)),
                            builder.entry("y", kit.f64(y)),
                            builder.entry("channels", kit.call_method(use("channel_values"), "move", builder.tuple())),
                        ),
                    ),
                ),
            ]
        out += [
            builder.let("fitted", spline_call("spline_new", builder.number(2))),
            fit_call("fit_spline", use("track"), builder.number(2), kit.f64(0.5), use("fitted")),
            kit.check(kit.greater_equal(spline_call("spline_count", use("fitted")), builder.number(3))),
            kit.check(kit.less_equal(spline_call("spline_count", use("fitted")), builder.number(20))),
            kit.check(near(node_field(use("fitted"), "x", builder.number(0)), builder.number(50), 1.0)),
            kit.check(near(node_field(use("fitted"), "y", builder.number(0)), builder.number(0), 1.0)),
            spline_call("spline_prepare", use("fitted"), use("segments")),
            kit.check(near(spline_call("spline_length", use("segments")), builder.number(math.pi * 25), 2.0)),
            spline_call("spline_sample", use("fitted"), use("segments"), kit.f64(2), use("samples")),
            builder.let("worst", kit.f64(0)),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                count(use("samples")),
                "circle",
                builder.let(
                    "offset",
                    kit.fabs(
                        kit.subtract(
                            kit.library_call(
                                "math",
                                "math_hypot",
                                field_of(use("samples"), "x", use("i")),
                                field_of(use("samples"), "y", use("i")),
                            ),
                            builder.number(50),
                        )
                    ),
                ),
                kit.if_(
                    kit.greater(use("offset"), use("worst")), builder.module_builder.set(use("worst"), use("offset"))
                ),
            ),
            kit.check(kit.less(use("worst"), builder.number(0.3))),
            builder.let("mid", kit.divide(count(use("samples")), builder.number(2))),
            kit.check(
                near(
                    sample_channel_at(kit, builder, use("samples"), use("mid"), builder.number(0)),
                    builder.number(0.5),
                    0.1,
                )
            ),
            kit.check(
                near(
                    sample_channel_at(kit, builder, use("samples"), use("mid"), builder.number(1)),
                    builder.number(math.pi * 25),
                    3.0,
                )
            ),
            kit.check(
                near(
                    track_channel_at(kit, builder, use("track"), builder.number(50), builder.number(0)),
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
