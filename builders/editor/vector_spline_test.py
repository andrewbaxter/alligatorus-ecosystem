"""vector_spline_test.atz: a WASI app checking vector_spline.atz: every geometry through (or, B-spline, near) its
nodes, the natural and Hobby splines smooth across nodes (Hobby's handles against reference values), arc lengths,
even sampling with channel interpolation, node insertion and removal; it
prints the index of the first failed check (exit status 1)."""

import math

from ..numeric import math_llvm
from . import wasi_test, vector_spline
from .vector_spline import sample_channel_at


def module(builder):
    def checks(kit):
        use = builder.use

        def spline_call(function, *arguments):
            return kit.library_call("spline", function, *arguments)

        def near(actual, expected, tolerance):
            return kit.less_equal(kit.fabs(kit.subtract(actual, expected)), builder.number(tolerance))

        def field_of(elements, name, i):
            """The field `name` of element `i` of the vec `elements` (segments, samples)."""
            return builder.field(kit.call_method(elements, "at", i), name)

        def node_raw(spline, i):
            """Node `i` of the spline `spline` (raw)."""
            return builder.module_builder.as_(
                kit.call_method(builder.field(spline, "nodes"), "at", i),
                builder.lower(builder.field(builder.use("spline"), "node_mut")),
            )

        def node_field(spline, name, i):
            return builder.field(node_raw(spline, i), name)

        def channel_place(spline, i, channel):
            return kit.call_method(builder.field(node_raw(spline, i), "channels"), "at", channel)

        def interpolation_place(spline, i, channel):
            return kit.call_method(builder.field(node_raw(spline, i), "interpolations"), "at", channel)

        def geometry_constant(name):
            return builder.call(
                builder.lower(
                    builder.call_method(
                        builder.field(builder.field(builder.use("spline"), "geometry"), "make"),
                        "get",
                        builder.string(name),
                    )
                ),
                builder.tuple(),
            )

        def interpolation_constant(name):
            return builder.call(
                builder.lower(
                    builder.call_method(
                        builder.field(builder.field(builder.use("spline"), "interpolation"), "make"),
                        "get",
                        builder.string(name),
                    )
                ),
                builder.tuple(),
            )

        def count(elements):
            return builder.field(elements, "len")

        def point_statements(i, parameter):
            """Statements binding `point` to the point of segment `i` at `parameter`."""
            return [
                builder.let(
                    "point", spline_call("spline_point", use("segments"), builder.number(i), kit.f64(parameter))
                )
            ]

        def point_field(j):
            return builder.field(use("point"), vector_spline.POINT_FIELDS[j])

        # `node_push(spline, x, y, geometry, value)`: a node pushed at (x, y) with `geometry` and channel 0 `value`
        # (linear)
        for name in ["spline_mut", "geometry_type"]:
            kit.extra.append(builder.let(name, builder.field(use("spline"), name)))
        kit.dependency(
            kit.extra,
            "node_push",
            ["spline", "x", "y", "geometry", "value"],
            ["spline_mut", "type_f64", "type_f64", "geometry_type", "type_f64"],
            "type_void",
            builder.let("node_index", spline_call("spline_push", use("spline"))),
            kit.set(node_field(use("spline"), "x", use("node_index")), use("x")),
            kit.set(node_field(use("spline"), "y", use("node_index")), use("y")),
            kit.set(node_field(use("spline"), "geometry", use("node_index")), use("geometry")),
            kit.set(channel_place(use("spline"), use("node_index"), builder.number(0)), use("value")),
            kit.set(
                interpolation_place(use("spline"), use("node_index"), builder.number(0)),
                interpolation_constant("linear"),
            ),
        )

        def nodes(name, points, geometry, values):
            out = [builder.let(name, spline_call("spline_new", builder.number(1)))]
            for (x, y), value in zip(points, values):
                out.append(
                    kit.call(
                        "node_push", use(name), kit.f64(x), kit.f64(y), geometry_constant(geometry), kit.f64(value)
                    )
                )
            return out

        points = [(0, 0), (10, 0), (10, 10), (0, 10), (-5, 5)]
        out = [builder.let("segments", spline_call("segments_new"))]
        # interpolating geometries pass through the nodes at the segments' ends
        for geometry in ["line", "catmull", "natural", "hobby"]:
            out += nodes("spline_" + geometry, points, geometry, [0, 1, 2, 3, 4])
            out += [
                spline_call("spline_prepare", use("spline_" + geometry), use("segments")),
                kit.check(kit.equal(count(use("segments")), builder.number(4))),
            ]
            for i in range(4):
                out += [
                    *point_statements(i, 1),
                    kit.check(near(point_field(0), builder.number(points[i + 1][0]), 1e-9)),
                    kit.check(near(point_field(1), builder.number(points[i + 1][1]), 1e-9)),
                ]
        # a line's length is its chord; the natural spline is smooth: its tangent continues across a node
        out += [
            spline_call("spline_prepare", use("spline_line"), use("segments")),
            kit.check(
                near(
                    spline_call("spline_length", use("segments")),
                    builder.number(10 + 10 + 10 + math.hypot(5, 5)),
                    1e-9,
                )
            ),
        ]
        out += [
            spline_call("spline_prepare", use("spline_natural"), use("segments")),
            *point_statements(1, 1),
            builder.let("tangent_x", point_field(2)),
            builder.let("tangent_y", point_field(3)),
            *point_statements(2, 0),
            kit.check(near(point_field(2), use("tangent_x"), 1e-9)),
            kit.check(near(point_field(3), use("tangent_y"), 1e-9)),
        ]
        # Hobby's spline is smooth across a node too, and its third segment's handles are MetaPost's (a reference
        # implementation of the same equations)
        out += [
            spline_call("spline_prepare", use("spline_hobby"), use("segments")),
            *point_statements(1, 1),
            builder.let("hobby_tangent_x", point_field(2)),
            builder.let("hobby_tangent_y", point_field(3)),
            *point_statements(2, 0),
            kit.check(near(point_field(2), use("hobby_tangent_x"), 1e-9)),
            kit.check(near(point_field(3), use("hobby_tangent_y"), 1e-9)),
            *[
                kit.check(near(field_of(use("segments"), field, builder.number(2)), builder.number(want), 1e-9))
                for field, want in [
                    ("x1", 7.26168544900934),
                    ("y1", 12.388223340350548),
                    ("x2", 3.2210275258485326),
                    ("y2", 11.910649090507773),
                ]
            ],
        ]
        # the B-spline's segment starts at (a + 4b + c) / 6
        out += nodes("spline_bspline", points, "bspline", [0, 0, 0, 0, 0])
        out += [
            spline_call("spline_prepare", use("spline_bspline"), use("segments")),
            *point_statements(1, 0),
            kit.check(near(point_field(0), builder.number((0 + 4 * 10 + 10) / 6), 1e-9)),
            kit.check(near(point_field(1), builder.number((0 + 0 + 10) / 6), 1e-9)),
        ]
        # sampling a line every 1 mm: 36 samples plus the end, the channel linear over each segment
        out += [
            spline_call("spline_prepare", use("spline_line"), use("segments")),
            builder.let("samples", spline_call("samples_new")),
            spline_call("spline_sample", use("spline_line"), use("segments"), kit.f64(1), use("samples")),
            kit.check(kit.equal(count(use("samples")), builder.number(30 + int(math.hypot(5, 5)) + 2))),
            kit.check(near(field_of(use("samples"), "x", builder.number(5)), builder.number(5), 1e-6)),
            kit.check(
                near(
                    sample_channel_at(kit, builder, use("samples"), builder.number(5), builder.number(0)),
                    builder.number(0.5),
                    1e-6,
                )
            ),
            kit.check(near(field_of(use("samples"), "s", builder.number(5)), builder.number(5), 1e-9)),
            kit.check(kit.equal(field_of(use("samples"), "segment", builder.number(5)), builder.number(0))),
        ]
        # inserting a node shifts the ones after it (and their channels); removing it restores them
        out += [
            spline_call("spline_insert", use("spline_line"), builder.number(1)),
            kit.check(kit.equal(spline_call("spline_count", use("spline_line")), builder.number(6))),
            kit.check(near(node_field(use("spline_line"), "x", builder.number(1)), builder.number(0), 1e-9)),
            kit.check(near(node_field(use("spline_line"), "x", builder.number(2)), builder.number(10), 1e-9)),
            kit.check(
                near(channel_place(use("spline_line"), builder.number(2), builder.number(0)), builder.number(1), 1e-9)
            ),
            kit.check(
                kit.equal(
                    interpolation_place(use("spline_line"), builder.number(2), builder.number(0)),
                    interpolation_constant("linear"),
                )
            ),
            spline_call("spline_remove", use("spline_line"), builder.number(1)),
            kit.check(kit.equal(spline_call("spline_count", use("spline_line")), builder.number(5))),
            kit.check(near(node_field(use("spline_line"), "x", builder.number(1)), builder.number(10), 1e-9)),
            kit.check(
                near(channel_place(use("spline_line"), builder.number(1), builder.number(0)), builder.number(1), 1e-9)
            ),
            kit.check(
                builder.match_of(
                    spline_call("spline_nearest_node", use("spline_line"), kit.f64(9), kit.f64(9)),
                    "node_index",
                    None,
                    builder.entry("some", kit.equal(use("node_index"), builder.number(2))),
                    builder.entry("none", kit.boolean(False)),
                )
            ),
            builder.match_of(
                spline_call("spline_nearest_segment", use("segments"), kit.f64(5), kit.f64(-1)),
                "nearest",
                None,
                builder.entry(
                    "some",
                    builder.sequence(
                        kit.check(kit.equal(builder.field(use("nearest"), "segment"), builder.number(0))),
                        kit.check(near(builder.field(use("nearest"), "u"), builder.number(0.5), 1e-9)),
                    ),
                ),
                builder.entry("none", kit.check(kit.boolean(False))),
            ),
            # the nearest parameter is refined past the preparation's 1/SUBDIVISIONS steps
            builder.match_of(
                spline_call("spline_nearest_segment", use("segments"), kit.f64(5.3), kit.f64(-1)),
                "nearest",
                None,
                builder.entry(
                    "some",
                    builder.sequence(
                        kit.check(kit.equal(builder.field(use("nearest"), "segment"), builder.number(0))),
                        kit.check(near(builder.field(use("nearest"), "u"), builder.number(0.53), 1e-6)),
                    ),
                ),
                builder.entry("none", kit.check(kit.boolean(False))),
            ),
        ]
        # a straight 10 mm stroke sampled every 1 mm: 11 samples, the end once
        out += nodes("spline_ten", [(0, 0), (10, 0)], "line", [0, 1])
        out += [
            spline_call("spline_prepare", use("spline_ten"), use("segments")),
            builder.let("samples_ten", spline_call("samples_new")),
            spline_call("spline_sample", use("spline_ten"), use("segments"), kit.f64(1), use("samples_ten")),
            kit.check(kit.equal(count(use("samples_ten")), builder.number(11))),
            kit.check(near(field_of(use("samples_ten"), "s", builder.number(10)), builder.number(10), 1e-9)),
        ]
        # splitting a Bézier segment keeps its curve: the pieces are the curve reparametrised (a split at 0.3 puts
        # the old u = 0.6 at 3/7 of the second piece and the old u = 0.15 at 0.5 of the first)
        out += nodes("spline_bezier", [(0, 0), (10, 0)], "bezier", [0, 1])
        out += [
            kit.set(node_field(use("spline_bezier"), "handle_out_x", builder.number(0)), kit.f64(0)),
            kit.set(node_field(use("spline_bezier"), "handle_out_y", builder.number(0)), kit.f64(10)),
            kit.set(node_field(use("spline_bezier"), "handle_in_x", builder.number(1)), kit.f64(0)),
            kit.set(node_field(use("spline_bezier"), "handle_in_y", builder.number(1)), kit.f64(10)),
            spline_call("spline_prepare", use("spline_bezier"), use("segments")),
            *point_statements(0, 0.6),
            builder.let("late_x", point_field(0)),
            builder.let("late_y", point_field(1)),
            *point_statements(0, 0.15),
            builder.let("early_x", point_field(0)),
            builder.let("early_y", point_field(1)),
            spline_call("spline_split", use("spline_bezier"), use("segments"), builder.number(0), kit.f64(0.3)),
            kit.check(kit.equal(spline_call("spline_count", use("spline_bezier")), builder.number(3))),
            kit.check(
                near(
                    channel_place(use("spline_bezier"), builder.number(1), builder.number(0)), builder.number(0.3), 1e-9
                )
            ),
            spline_call("spline_prepare", use("spline_bezier"), use("segments")),
            kit.check(kit.equal(count(use("segments")), builder.number(2))),
            *point_statements(1, 3 / 7),
            kit.check(near(point_field(0), use("late_x"), 1e-9)),
            kit.check(near(point_field(1), use("late_y"), 1e-9)),
            *point_statements(0, 0.5),
            kit.check(near(point_field(0), use("early_x"), 1e-9)),
            kit.check(near(point_field(1), use("early_y"), 1e-9)),
        ]
        return out

    return wasi_test.module(builder, [("math", math_llvm.FILE), ("spline", vector_spline.FILE)], checks)
