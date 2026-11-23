"""vector-spline-test.atz: a WASI app checking vector-spline.atz: every geometry through (or, B-spline, near) its
nodes, the natural and Hobby splines smooth across nodes (Hobby's handles against reference values), arc lengths,
even sampling with channel interpolation, node insertion and removal; it
prints the index of the first failed check (exit status 1)."""

import math

from ..numeric import math_llvm
from . import wasi_test, vector_spline
from .vector_spline import sample_channel_at


def module(builder):
    def checks(k):
        v = builder.use

        def S(f, *args):
            return k.lib("spline", f, *args)

        def near(a, b, tol):
            return k.le(k.fabs(k.sub(a, b)), builder.number(tol))

        def col(vec_, name, i):
            """The field `name` of element `i` of the vec `vec_` (segments, samples)."""
            return builder.field(k.m(vec_, "at", i), name)

        def nd(sp, i):
            """Node `i` of the spline `sp` (raw)."""
            return builder.module_builder.as_(
                k.m(builder.field(sp, "nodes"), "at", i),
                builder.lower(builder.field(builder.use("spline"), "node_mut")),
            )

        def nat(sp, name, i):
            return builder.field(nd(sp, i), name)

        def chan(sp, i, c):
            return k.m(builder.field(nd(sp, i), "c"), "at", c)

        def chani(sp, i, c):
            return k.m(builder.field(nd(sp, i), "ci"), "at", c)

        def gc(name):
            return builder.call(
                builder.lower(
                    builder.call_method(
                        builder.field(builder.field(builder.use("spline"), "geom"), "make"), "get", builder.string(name)
                    )
                ),
                builder.tuple(),
            )

        def ic(name):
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

        def count(vec_):
            return builder.field(vec_, "len")

        def pt(i, u):
            """Statements binding `pt` to the point of segment `i` at `u`."""
            return [builder.let("pt", S("sp_point", v("segs"), builder.number(i), k.f64(u)))]

        def ptf(j):
            return builder.field(v("pt"), vector_spline.PT_FIELDS[j])

        def nodes(name, pts, geom, values):
            out = [builder.let(name, S("sp_new", builder.number(1)))]
            for (x, y), val in zip(pts, values):
                out += [
                    builder.let("ni", S("sp_push", v(name))),
                    k.set(nat(v(name), "x", v("ni")), k.f64(x)),
                    k.set(nat(v(name), "y", v("ni")), k.f64(y)),
                    k.set(nat(v(name), "geom", v("ni")), gc(geom)),
                    k.set(chan(v(name), v("ni"), builder.number(0)), k.f64(val)),
                    k.set(chani(v(name), v("ni"), builder.number(0)), ic("linear")),
                ]
            return out

        pts = [(0, 0), (10, 0), (10, 10), (0, 10), (-5, 5)]
        out = [builder.let("segs", S("segs_new"))]
        # interpolating geometries pass through the nodes at the segments' ends
        for geom in ["line", "catmull", "natural", "hobby"]:
            out += nodes("g_" + geom, pts, geom, [0, 1, 2, 3, 4])
            out += [
                S("sp_prepare", v("g_" + geom), v("segs")),
                k.check(k.eq(count(v("segs")), builder.number(4))),
            ]
            for i in range(4):
                out += [
                    *pt(i, 1),
                    k.check(near(ptf(0), builder.number(pts[i + 1][0]), 1e-9)),
                    k.check(near(ptf(1), builder.number(pts[i + 1][1]), 1e-9)),
                ]
        # a line's length is its chord; the natural spline is smooth: its tangent continues across a node
        out += [
            S("sp_prepare", v("g_line"), v("segs")),
            k.check(
                near(
                    S("sp_length", v("segs")),
                    builder.number(10 + 10 + 10 + math.hypot(5, 5)),
                    1e-9,
                )
            ),
        ]
        out += [
            S("sp_prepare", v("g_natural"), v("segs")),
            *pt(1, 1),
            builder.let("tx", ptf(2)),
            builder.let("ty", ptf(3)),
            *pt(2, 0),
            k.check(near(ptf(2), v("tx"), 1e-9)),
            k.check(near(ptf(3), v("ty"), 1e-9)),
        ]
        # Hobby's spline is smooth across a node too, and its third segment's handles are MetaPost's (a reference
        # implementation of the same equations)
        out += [
            S("sp_prepare", v("g_hobby"), v("segs")),
            *pt(1, 1),
            builder.let("hx", ptf(2)),
            builder.let("hy", ptf(3)),
            *pt(2, 0),
            k.check(near(ptf(2), v("hx"), 1e-9)),
            k.check(near(ptf(3), v("hy"), 1e-9)),
            *[
                k.check(near(col(v("segs"), field, builder.number(2)), builder.number(want), 1e-9))
                for field, want in [
                    ("x1", 7.26168544900934),
                    ("y1", 12.388223340350548),
                    ("x2", 3.2210275258485326),
                    ("y2", 11.910649090507773),
                ]
            ],
        ]
        # the B-spline's segment starts at (a + 4b + c) / 6
        out += nodes("g_bspline", pts, "bspline", [0, 0, 0, 0, 0])
        out += [
            S("sp_prepare", v("g_bspline"), v("segs")),
            *pt(1, 0),
            k.check(near(ptf(0), builder.number((0 + 4 * 10 + 10) / 6), 1e-9)),
            k.check(near(ptf(1), builder.number((0 + 0 + 10) / 6), 1e-9)),
        ]
        # sampling a line every 1 mm: 36 samples plus the end, the channel linear over each segment
        out += [
            S("sp_prepare", v("g_line"), v("segs")),
            builder.let("smp", S("samples_new")),
            S("sp_sample", v("g_line"), v("segs"), k.f64(1), v("smp")),
            k.check(k.eq(count(v("smp")), builder.number(30 + int(math.hypot(5, 5)) + 2))),
            k.check(near(col(v("smp"), "x", builder.number(5)), builder.number(5), 1e-6)),
            k.check(
                near(
                    sample_channel_at(k, builder, v("smp"), builder.number(5), builder.number(0)),
                    builder.number(0.5),
                    1e-6,
                )
            ),
            k.check(near(col(v("smp"), "s", builder.number(5)), builder.number(5), 1e-9)),
            k.check(k.eq(col(v("smp"), "seg", builder.number(5)), builder.number(0))),
        ]
        # inserting a node shifts the ones after it (and their channels); removing it restores them
        out += [
            S("sp_insert", v("g_line"), builder.number(1)),
            k.check(k.eq(S("sp_count", v("g_line")), builder.number(6))),
            k.check(near(nat(v("g_line"), "x", builder.number(1)), builder.number(0), 1e-9)),
            k.check(near(nat(v("g_line"), "x", builder.number(2)), builder.number(10), 1e-9)),
            k.check(near(chan(v("g_line"), builder.number(2), builder.number(0)), builder.number(1), 1e-9)),
            k.check(k.eq(chani(v("g_line"), builder.number(2), builder.number(0)), ic("linear"))),
            S("sp_remove", v("g_line"), builder.number(1)),
            k.check(k.eq(S("sp_count", v("g_line")), builder.number(5))),
            k.check(near(nat(v("g_line"), "x", builder.number(1)), builder.number(10), 1e-9)),
            k.check(near(chan(v("g_line"), builder.number(1), builder.number(0)), builder.number(1), 1e-9)),
            k.check(
                builder.match_of(
                    S("sp_nearest_node", v("g_line"), k.f64(9), k.f64(9)),
                    "ni",
                    None,
                    builder.entry("some", k.eq(v("ni"), builder.number(2))),
                    builder.entry("none", k.b(False)),
                )
            ),
            builder.match_of(
                S("sp_nearest_seg", v("segs"), k.f64(5), k.f64(-1)),
                "ns",
                None,
                builder.entry(
                    "some",
                    builder.sequence(
                        k.check(k.eq(builder.field(v("ns"), "seg"), builder.number(0))),
                        k.check(near(builder.field(v("ns"), "u"), builder.number(0.5), 1e-9)),
                    ),
                ),
                builder.entry("none", k.check(k.b(False))),
            ),
            # the nearest parameter is refined past the preparation's 1/SUBDIV steps
            builder.match_of(
                S("sp_nearest_seg", v("segs"), k.f64(5.3), k.f64(-1)),
                "ns",
                None,
                builder.entry(
                    "some",
                    builder.sequence(
                        k.check(k.eq(builder.field(v("ns"), "seg"), builder.number(0))),
                        k.check(near(builder.field(v("ns"), "u"), builder.number(0.53), 1e-6)),
                    ),
                ),
                builder.entry("none", k.check(k.b(False))),
            ),
        ]
        # a straight 10 mm stroke sampled every 1 mm: 11 samples, the end once
        out += nodes("g_ten", [(0, 0), (10, 0)], "line", [0, 1])
        out += [
            S("sp_prepare", v("g_ten"), v("segs")),
            builder.let("smp2", S("samples_new")),
            S("sp_sample", v("g_ten"), v("segs"), k.f64(1), v("smp2")),
            k.check(k.eq(count(v("smp2")), builder.number(11))),
            k.check(near(col(v("smp2"), "s", builder.number(10)), builder.number(10), 1e-9)),
        ]
        # splitting a Bézier segment keeps its curve: the pieces are the curve reparametrised (a split at 0.3 puts
        # the old u = 0.6 at 3/7 of the second piece and the old u = 0.15 at 0.5 of the first)
        out += nodes("g_bez", [(0, 0), (10, 0)], "bezier", [0, 1])
        out += [
            k.set(nat(v("g_bez"), "hox", builder.number(0)), k.f64(0)),
            k.set(nat(v("g_bez"), "hoy", builder.number(0)), k.f64(10)),
            k.set(nat(v("g_bez"), "hix", builder.number(1)), k.f64(0)),
            k.set(nat(v("g_bez"), "hiy", builder.number(1)), k.f64(10)),
            S("sp_prepare", v("g_bez"), v("segs")),
            *pt(0, 0.6),
            builder.let("qx", ptf(0)),
            builder.let("qy", ptf(1)),
            *pt(0, 0.15),
            builder.let("rx", ptf(0)),
            builder.let("ry", ptf(1)),
            S("sp_split", v("g_bez"), v("segs"), builder.number(0), k.f64(0.3)),
            k.check(k.eq(S("sp_count", v("g_bez")), builder.number(3))),
            k.check(near(chan(v("g_bez"), builder.number(1), builder.number(0)), builder.number(0.3), 1e-9)),
            S("sp_prepare", v("g_bez"), v("segs")),
            k.check(k.eq(count(v("segs")), builder.number(2))),
            *pt(1, 3 / 7),
            k.check(near(ptf(0), v("qx"), 1e-9)),
            k.check(near(ptf(1), v("qy"), 1e-9)),
            *pt(0, 0.5),
            k.check(near(ptf(0), v("rx"), 1e-9)),
            k.check(near(ptf(1), v("ry"), 1e-9)),
        ]
        return out

    return wasi_test.module(builder, [("math", math_llvm.FILE), ("spline", vector_spline.FILE)], checks)
