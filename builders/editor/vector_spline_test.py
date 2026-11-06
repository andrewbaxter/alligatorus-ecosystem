"""vector-spline-test.atz: a WASI app checking vector-spline.atz: every geometry through (or, B-spline, near) its
nodes, the natural and Hobby splines smooth across nodes (Hobby's handles against reference values), arc lengths,
even sampling with channel interpolation, node insertion and removal; it
prints the index of the first failed check (exit status 1)."""

import math

from ..wasm import math_wasm
from . import wasi_test, vector_spline
from .vector_spline import sample_channel_at


def module(e):
    def checks(k):
        v = e.v

        def S(f, *args):
            return k.lib("spline", f, *args)

        def near(a, b, tol):
            return k.le(k.fabs(k.sub(a, b)), e.n(tol))

        def col(vec_, name, i):
            """The field `name` of element `i` of the vec `vec_` (segments, samples)."""
            return e.fld(k.m(vec_, "at", i), name)

        def nd(sp, i):
            """Node `i` of the spline `sp` (raw)."""
            return e.mb.as_(
                k.m(e.fld(sp, "nodes"), "at", i),
                e.lower(e.fld(e.v("spline"), "node_mut")),
            )

        def nat(sp, name, i):
            return e.fld(nd(sp, i), name)

        def chan(sp, i, c):
            return k.m(e.fld(nd(sp, i), "c"), "at", c)

        def chani(sp, i, c):
            return k.m(e.fld(nd(sp, i), "ci"), "at", c)

        def gc(name):
            return e.call(
                e.lower(
                    e.call_m(
                        e.fld(e.fld(e.v("spline"), "geom"), "make"), "get", e.s(name)
                    )
                ),
                e.tup(),
            )

        def ic(name):
            return e.call(
                e.lower(
                    e.call_m(
                        e.fld(e.fld(e.v("spline"), "interp"), "make"), "get", e.s(name)
                    )
                ),
                e.tup(),
            )

        def count(vec_):
            return e.fld(vec_, "len")

        def pt(i, u):
            """Statements binding `pt` to the point of segment `i` at `u`."""
            return [e.let("pt", S("sp_point", v("segs"), e.n(i), k.f64(u)))]

        def ptf(j):
            return e.fld(v("pt"), vector_spline.PT_FIELDS[j])

        def nodes(name, pts, geom, values):
            out = [e.let(name, S("sp_new", e.n(1)))]
            for (x, y), val in zip(pts, values):
                out += [
                    e.let("ni", S("sp_push", v(name))),
                    k.set(nat(v(name), "x", v("ni")), k.f64(x)),
                    k.set(nat(v(name), "y", v("ni")), k.f64(y)),
                    k.set(nat(v(name), "geom", v("ni")), gc(geom)),
                    k.set(chan(v(name), v("ni"), e.n(0)), k.f64(val)),
                    k.set(chani(v(name), v("ni"), e.n(0)), ic("linear")),
                ]
            return out

        pts = [(0, 0), (10, 0), (10, 10), (0, 10), (-5, 5)]
        out = [e.let("segs", S("segs_new"))]
        # interpolating geometries pass through the nodes at the segments' ends
        for geom in ["line", "catmull", "natural", "hobby"]:
            out += nodes("g_" + geom, pts, geom, [0, 1, 2, 3, 4])
            out += [
                S("sp_prepare", v("g_" + geom), v("segs")),
                k.check(k.eq(count(v("segs")), e.n(4))),
            ]
            for i in range(4):
                out += [
                    *pt(i, 1),
                    k.check(near(ptf(0), e.n(pts[i + 1][0]), 1e-9)),
                    k.check(near(ptf(1), e.n(pts[i + 1][1]), 1e-9)),
                ]
        # a line's length is its chord; the natural spline is smooth: its tangent continues across a node
        out += [
            S("sp_prepare", v("g_line"), v("segs")),
            k.check(
                near(
                    S("sp_length", v("segs")),
                    e.n(10 + 10 + 10 + math.hypot(5, 5)),
                    1e-9,
                )
            ),
        ]
        out += [
            S("sp_prepare", v("g_natural"), v("segs")),
            *pt(1, 1),
            e.let("tx", ptf(2)),
            e.let("ty", ptf(3)),
            *pt(2, 0),
            k.check(near(ptf(2), v("tx"), 1e-9)),
            k.check(near(ptf(3), v("ty"), 1e-9)),
        ]
        # Hobby's spline is smooth across a node too, and its third segment's handles are MetaPost's (a reference
        # implementation of the same equations)
        out += [
            S("sp_prepare", v("g_hobby"), v("segs")),
            *pt(1, 1),
            e.let("hx", ptf(2)),
            e.let("hy", ptf(3)),
            *pt(2, 0),
            k.check(near(ptf(2), v("hx"), 1e-9)),
            k.check(near(ptf(3), v("hy"), 1e-9)),
            *[
                k.check(near(col(v("segs"), field, e.n(2)), e.n(want), 1e-9))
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
            k.check(near(ptf(0), e.n((0 + 4 * 10 + 10) / 6), 1e-9)),
            k.check(near(ptf(1), e.n((0 + 0 + 10) / 6), 1e-9)),
        ]
        # sampling a line every 1 mm: 36 samples plus the end, the channel linear over each segment
        out += [
            S("sp_prepare", v("g_line"), v("segs")),
            e.let("smp", S("samples_new")),
            S("sp_sample", v("g_line"), v("segs"), k.f64(1), v("smp")),
            k.check(k.eq(count(v("smp")), e.n(30 + int(math.hypot(5, 5)) + 2))),
            k.check(near(col(v("smp"), "x", e.n(5)), e.n(5), 1e-6)),
            k.check(
                near(sample_channel_at(k, e, v("smp"), e.n(5), e.n(0)), e.n(0.5), 1e-6)
            ),
            k.check(near(col(v("smp"), "s", e.n(5)), e.n(5), 1e-9)),
            k.check(k.eq(col(v("smp"), "seg", e.n(5)), e.n(0))),
        ]
        # inserting a node shifts the ones after it (and their channels); removing it restores them
        out += [
            S("sp_insert", v("g_line"), e.n(1)),
            k.check(k.eq(S("sp_count", v("g_line")), e.n(6))),
            k.check(near(nat(v("g_line"), "x", e.n(1)), e.n(0), 1e-9)),
            k.check(near(nat(v("g_line"), "x", e.n(2)), e.n(10), 1e-9)),
            k.check(near(chan(v("g_line"), e.n(2), e.n(0)), e.n(1), 1e-9)),
            k.check(k.eq(chani(v("g_line"), e.n(2), e.n(0)), ic("linear"))),
            S("sp_remove", v("g_line"), e.n(1)),
            k.check(k.eq(S("sp_count", v("g_line")), e.n(5))),
            k.check(near(nat(v("g_line"), "x", e.n(1)), e.n(10), 1e-9)),
            k.check(near(chan(v("g_line"), e.n(1), e.n(0)), e.n(1), 1e-9)),
            k.check(
                e.match_of(
                    S("sp_nearest_node", v("g_line"), k.f64(9), k.f64(9)),
                    "ni",
                    None,
                    e.p("some", k.eq(v("ni"), e.n(2))),
                    e.p("none", k.b(False)),
                )
            ),
            e.match_of(
                S("sp_nearest_seg", v("segs"), k.f64(5), k.f64(-1)),
                "ns",
                None,
                e.p(
                    "some",
                    e.seq(
                        k.check(k.eq(e.fld(v("ns"), "seg"), e.n(0))),
                        k.check(near(e.fld(v("ns"), "u"), e.n(0.5), 1e-9)),
                    ),
                ),
                e.p("none", k.check(k.b(False))),
            ),
            # the nearest parameter is refined past the preparation's 1/SUBDIV steps
            e.match_of(
                S("sp_nearest_seg", v("segs"), k.f64(5.3), k.f64(-1)),
                "ns",
                None,
                e.p(
                    "some",
                    e.seq(
                        k.check(k.eq(e.fld(v("ns"), "seg"), e.n(0))),
                        k.check(near(e.fld(v("ns"), "u"), e.n(0.53), 1e-6)),
                    ),
                ),
                e.p("none", k.check(k.b(False))),
            ),
        ]
        # a straight 10 mm stroke sampled every 1 mm: 11 samples, the end once
        out += nodes("g_ten", [(0, 0), (10, 0)], "line", [0, 1])
        out += [
            S("sp_prepare", v("g_ten"), v("segs")),
            e.let("smp2", S("samples_new")),
            S("sp_sample", v("g_ten"), v("segs"), k.f64(1), v("smp2")),
            k.check(k.eq(count(v("smp2")), e.n(11))),
            k.check(near(col(v("smp2"), "s", e.n(10)), e.n(10), 1e-9)),
        ]
        # splitting a Bézier segment keeps its curve: the pieces are the curve reparametrised (a split at 0.3 puts
        # the old u = 0.6 at 3/7 of the second piece and the old u = 0.15 at 0.5 of the first)
        out += nodes("g_bez", [(0, 0), (10, 0)], "bezier", [0, 1])
        out += [
            k.set(nat(v("g_bez"), "hox", e.n(0)), k.f64(0)),
            k.set(nat(v("g_bez"), "hoy", e.n(0)), k.f64(10)),
            k.set(nat(v("g_bez"), "hix", e.n(1)), k.f64(0)),
            k.set(nat(v("g_bez"), "hiy", e.n(1)), k.f64(10)),
            S("sp_prepare", v("g_bez"), v("segs")),
            *pt(0, 0.6),
            e.let("qx", ptf(0)),
            e.let("qy", ptf(1)),
            *pt(0, 0.15),
            e.let("rx", ptf(0)),
            e.let("ry", ptf(1)),
            S("sp_split", v("g_bez"), v("segs"), e.n(0), k.f64(0.3)),
            k.check(k.eq(S("sp_count", v("g_bez")), e.n(3))),
            k.check(near(chan(v("g_bez"), e.n(1), e.n(0)), e.n(0.3), 1e-9)),
            S("sp_prepare", v("g_bez"), v("segs")),
            k.check(k.eq(count(v("segs")), e.n(2))),
            *pt(1, 3 / 7),
            k.check(near(ptf(0), v("qx"), 1e-9)),
            k.check(near(ptf(1), v("qy"), 1e-9)),
            *pt(0, 0.5),
            k.check(near(ptf(0), v("rx"), 1e-9)),
            k.check(near(ptf(1), v("ry"), 1e-9)),
        ]
        return out

    return wasi_test.module(
        e, [("math", math_wasm.FILE), ("spline", vector_spline.FILE)], checks
    )
