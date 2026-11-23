"""vector-spline-test.atz: a WASI app checking vector-spline.atz: every geometry through (or, B-spline, near) its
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
            return kit.lib("spline", function, *arguments)

        def near(actual, expected, tolerance):
            return kit.le(kit.fabs(kit.sub(actual, expected)), builder.number(tolerance))

        def field_of(elements, name, i):
            """The field `name` of element `i` of the vec `vec_` (segments, samples)."""
            return builder.field(kit.m(elements, "at", i), name)

        def node_raw(spline, i):
            """Node `i` of the spline `sp` (raw)."""
            return builder.module_builder.as_(
                kit.m(builder.field(spline, "nodes"), "at", i),
                builder.lower(builder.field(builder.use("spline"), "node_mut")),
            )

        def node_field(spline, name, i):
            return builder.field(node_raw(spline, i), name)

        def channel_place(spline, i, channel):
            return kit.m(builder.field(node_raw(spline, i), "c"), "at", channel)

        def interpolation_place(spline, i, channel):
            return kit.m(builder.field(node_raw(spline, i), "ci"), "at", channel)

        def geometry_constant(name):
            return builder.call(
                builder.lower(
                    builder.call_method(
                        builder.field(builder.field(builder.use("spline"), "geom"), "make"), "get", builder.string(name)
                    )
                ),
                builder.tuple(),
            )

        def interpolation_constant(name):
            return builder.call(
                builder.lower(
                    builder.call_method(
                        builder.field(builder.field(builder.use("spline"), "interp"), "make"),
                        "get",
                        builder.string(name),
                    )
                ),
                builder.tuple(),
            )

        def count(elements):
            return builder.field(elements, "len")

        def point_statements(i, parameter):
            """Statements binding `pt` to the point of segment `i` at `u`."""
            return [builder.let("pt", spline_call("sp_point", use("segs"), builder.number(i), kit.f64(parameter)))]

        def point_field(j):
            return builder.field(use("pt"), vector_spline.POINT_FIELDS[j])

        def nodes(name, points, geometry, values):
            out = [builder.let(name, spline_call("sp_new", builder.number(1)))]
            for (x, y), value in zip(points, values):
                out += [
                    builder.let("ni", spline_call("sp_push", use(name))),
                    kit.set(node_field(use(name), "x", use("ni")), kit.f64(x)),
                    kit.set(node_field(use(name), "y", use("ni")), kit.f64(y)),
                    kit.set(node_field(use(name), "geom", use("ni")), geometry_constant(geometry)),
                    kit.set(channel_place(use(name), use("ni"), builder.number(0)), kit.f64(value)),
                    kit.set(
                        interpolation_place(use(name), use("ni"), builder.number(0)), interpolation_constant("linear")
                    ),
                ]
            return out

        points = [(0, 0), (10, 0), (10, 10), (0, 10), (-5, 5)]
        out = [builder.let("segs", spline_call("segs_new"))]
        # interpolating geometries pass through the nodes at the segments' ends
        for geometry in ["line", "catmull", "natural", "hobby"]:
            out += nodes("g_" + geometry, points, geometry, [0, 1, 2, 3, 4])
            out += [
                spline_call("sp_prepare", use("g_" + geometry), use("segs")),
                kit.check(kit.eq(count(use("segs")), builder.number(4))),
            ]
            for i in range(4):
                out += [
                    *point_statements(i, 1),
                    kit.check(near(point_field(0), builder.number(points[i + 1][0]), 1e-9)),
                    kit.check(near(point_field(1), builder.number(points[i + 1][1]), 1e-9)),
                ]
        # a line's length is its chord; the natural spline is smooth: its tangent continues across a node
        out += [
            spline_call("sp_prepare", use("g_line"), use("segs")),
            kit.check(
                near(
                    spline_call("sp_length", use("segs")),
                    builder.number(10 + 10 + 10 + math.hypot(5, 5)),
                    1e-9,
                )
            ),
        ]
        out += [
            spline_call("sp_prepare", use("g_natural"), use("segs")),
            *point_statements(1, 1),
            builder.let("tx", point_field(2)),
            builder.let("ty", point_field(3)),
            *point_statements(2, 0),
            kit.check(near(point_field(2), use("tx"), 1e-9)),
            kit.check(near(point_field(3), use("ty"), 1e-9)),
        ]
        # Hobby's spline is smooth across a node too, and its third segment's handles are MetaPost's (a reference
        # implementation of the same equations)
        out += [
            spline_call("sp_prepare", use("g_hobby"), use("segs")),
            *point_statements(1, 1),
            builder.let("hx", point_field(2)),
            builder.let("hy", point_field(3)),
            *point_statements(2, 0),
            kit.check(near(point_field(2), use("hx"), 1e-9)),
            kit.check(near(point_field(3), use("hy"), 1e-9)),
            *[
                kit.check(near(field_of(use("segs"), field, builder.number(2)), builder.number(want), 1e-9))
                for field, want in [
                    ("x1", 7.26168544900934),
                    ("y1", 12.388223340350548),
                    ("x2", 3.2210275258485326),
                    ("y2", 11.910649090507773),
                ]
            ],
        ]
        # the B-spline's segment starts at (a + 4b + c) / 6
        out += nodes("g_bspline", points, "bspline", [0, 0, 0, 0, 0])
        out += [
            spline_call("sp_prepare", use("g_bspline"), use("segs")),
            *point_statements(1, 0),
            kit.check(near(point_field(0), builder.number((0 + 4 * 10 + 10) / 6), 1e-9)),
            kit.check(near(point_field(1), builder.number((0 + 0 + 10) / 6), 1e-9)),
        ]
        # sampling a line every 1 mm: 36 samples plus the end, the channel linear over each segment
        out += [
            spline_call("sp_prepare", use("g_line"), use("segs")),
            builder.let("smp", spline_call("samples_new")),
            spline_call("sp_sample", use("g_line"), use("segs"), kit.f64(1), use("smp")),
            kit.check(kit.eq(count(use("smp")), builder.number(30 + int(math.hypot(5, 5)) + 2))),
            kit.check(near(field_of(use("smp"), "x", builder.number(5)), builder.number(5), 1e-6)),
            kit.check(
                near(
                    sample_channel_at(kit, builder, use("smp"), builder.number(5), builder.number(0)),
                    builder.number(0.5),
                    1e-6,
                )
            ),
            kit.check(near(field_of(use("smp"), "s", builder.number(5)), builder.number(5), 1e-9)),
            kit.check(kit.eq(field_of(use("smp"), "seg", builder.number(5)), builder.number(0))),
        ]
        # inserting a node shifts the ones after it (and their channels); removing it restores them
        out += [
            spline_call("sp_insert", use("g_line"), builder.number(1)),
            kit.check(kit.eq(spline_call("sp_count", use("g_line")), builder.number(6))),
            kit.check(near(node_field(use("g_line"), "x", builder.number(1)), builder.number(0), 1e-9)),
            kit.check(near(node_field(use("g_line"), "x", builder.number(2)), builder.number(10), 1e-9)),
            kit.check(
                near(channel_place(use("g_line"), builder.number(2), builder.number(0)), builder.number(1), 1e-9)
            ),
            kit.check(
                kit.eq(
                    interpolation_place(use("g_line"), builder.number(2), builder.number(0)),
                    interpolation_constant("linear"),
                )
            ),
            spline_call("sp_remove", use("g_line"), builder.number(1)),
            kit.check(kit.eq(spline_call("sp_count", use("g_line")), builder.number(5))),
            kit.check(near(node_field(use("g_line"), "x", builder.number(1)), builder.number(10), 1e-9)),
            kit.check(
                near(channel_place(use("g_line"), builder.number(1), builder.number(0)), builder.number(1), 1e-9)
            ),
            kit.check(
                builder.match_of(
                    spline_call("sp_nearest_node", use("g_line"), kit.f64(9), kit.f64(9)),
                    "ni",
                    None,
                    builder.entry("some", kit.eq(use("ni"), builder.number(2))),
                    builder.entry("none", kit.b(False)),
                )
            ),
            builder.match_of(
                spline_call("sp_nearest_seg", use("segs"), kit.f64(5), kit.f64(-1)),
                "ns",
                None,
                builder.entry(
                    "some",
                    builder.sequence(
                        kit.check(kit.eq(builder.field(use("ns"), "seg"), builder.number(0))),
                        kit.check(near(builder.field(use("ns"), "u"), builder.number(0.5), 1e-9)),
                    ),
                ),
                builder.entry("none", kit.check(kit.b(False))),
            ),
            # the nearest parameter is refined past the preparation's 1/SUBDIV steps
            builder.match_of(
                spline_call("sp_nearest_seg", use("segs"), kit.f64(5.3), kit.f64(-1)),
                "ns",
                None,
                builder.entry(
                    "some",
                    builder.sequence(
                        kit.check(kit.eq(builder.field(use("ns"), "seg"), builder.number(0))),
                        kit.check(near(builder.field(use("ns"), "u"), builder.number(0.53), 1e-6)),
                    ),
                ),
                builder.entry("none", kit.check(kit.b(False))),
            ),
        ]
        # a straight 10 mm stroke sampled every 1 mm: 11 samples, the end once
        out += nodes("g_ten", [(0, 0), (10, 0)], "line", [0, 1])
        out += [
            spline_call("sp_prepare", use("g_ten"), use("segs")),
            builder.let("smp2", spline_call("samples_new")),
            spline_call("sp_sample", use("g_ten"), use("segs"), kit.f64(1), use("smp2")),
            kit.check(kit.eq(count(use("smp2")), builder.number(11))),
            kit.check(near(field_of(use("smp2"), "s", builder.number(10)), builder.number(10), 1e-9)),
        ]
        # splitting a Bézier segment keeps its curve: the pieces are the curve reparametrised (a split at 0.3 puts
        # the old u = 0.6 at 3/7 of the second piece and the old u = 0.15 at 0.5 of the first)
        out += nodes("g_bez", [(0, 0), (10, 0)], "bezier", [0, 1])
        out += [
            kit.set(node_field(use("g_bez"), "hox", builder.number(0)), kit.f64(0)),
            kit.set(node_field(use("g_bez"), "hoy", builder.number(0)), kit.f64(10)),
            kit.set(node_field(use("g_bez"), "hix", builder.number(1)), kit.f64(0)),
            kit.set(node_field(use("g_bez"), "hiy", builder.number(1)), kit.f64(10)),
            spline_call("sp_prepare", use("g_bez"), use("segs")),
            *point_statements(0, 0.6),
            builder.let("qx", point_field(0)),
            builder.let("qy", point_field(1)),
            *point_statements(0, 0.15),
            builder.let("rx", point_field(0)),
            builder.let("ry", point_field(1)),
            spline_call("sp_split", use("g_bez"), use("segs"), builder.number(0), kit.f64(0.3)),
            kit.check(kit.eq(spline_call("sp_count", use("g_bez")), builder.number(3))),
            kit.check(
                near(channel_place(use("g_bez"), builder.number(1), builder.number(0)), builder.number(0.3), 1e-9)
            ),
            spline_call("sp_prepare", use("g_bez"), use("segs")),
            kit.check(kit.eq(count(use("segs")), builder.number(2))),
            *point_statements(1, 3 / 7),
            kit.check(near(point_field(0), use("qx"), 1e-9)),
            kit.check(near(point_field(1), use("qy"), 1e-9)),
            *point_statements(0, 0.5),
            kit.check(near(point_field(0), use("rx"), 1e-9)),
            kit.check(near(point_field(1), use("ry"), 1e-9)),
        ]
        return out

    return wasi_test.module(builder, [("math", math_llvm.FILE), ("spline", vector_spline.FILE)], checks)
