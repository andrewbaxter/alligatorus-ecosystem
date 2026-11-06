"""vector-spline.atz: splines with per-node parameters, shared by the spline editor and the rasterizer so both get the
same curve (wat target; dependencies, typed with the ecosystem's libraries).

A spline is an owned record (`spline_t`, `spline_own`, `spline_raw`; `sp_new(nch)` makes an empty one with `nch`
channels, owned; `spline_ref`/`spline_mut` its borrow types, which every `sp_*` takes) of its channel count `nch`
and its `nodes`, a vec of node records (`node_t`, `node_raw`; `sp.nodes.at(i)` is node `i`'s place, a borrow of the
record): the position `x`, `y`; the Bézier handles relative to the node, in (`hix`, `hiy`) and out
(`hox`, `hoy`); the time `t` (ms); `geom`, the geometry of the segment to the next node (the enumeration `geom`,
enum-wasm.atz: `geom_t`, constants `geom.line`...); and per channel the channel's value (`c`, an `f64s` of `nch`)
and the interpolation of the channel over the segment to the next node (`ci`, a vec of the enumeration `interp`,
`interp_t`; `channel_at`, `interp_at` in the builders). `geom_of_index(i)`/`sp_geom_index(g)` and
`interp_of_index(i)`/`sp_interp_index(m)` convert between the enumerations and their indices (a dropdown's;
`*_of_index` an option, enum-wasm.atz's);
`sp_geom_name(g)`/`sp_geom_of_name(s)` and `sp_interp_name(m)`/`sp_interp_of_name(s)` between them and their names (a
document's).
`sp_count(sp)` is the node count; `sp_push(sp)`, `sp_insert(sp, i)` add a zeroed node (at the end, at `i`),
`sp_remove(sp, i)` takes one out, `sp_clear(sp)` all, and `sp_copy(dst, src)` makes `dst` a copy of `src` (its
channel count too).


Geometry, chosen per segment: `line`; `catmull`, centripetal Catmull-Rom (through the nodes, from the neighbors);
`bezier` (the handles); `bspline`, uniform cubic B-spline (the nodes are control points: the curve passes near them);
`natural` (the C2 cubic through a run of such segments that minimizes bending, chord-length parameterized,
handle-less); `hobby` (the METAFONT/MetaPost spline through a run of such segments: tension 1, curl 1 ends,
handle-less). Every segment
compiles to one cubic Bézier: `sp_prepare(sp, segs)` fills the segments vec `segs` (`segs_t`; `segs_new()`), one
`seg` record per segment: its four control points (`x0`..`y3`) and its arc length table (`l`, an `f64s` of `SUBDIV +
1` entries). Channel interpolation, chosen per segment and channel: `step`, `linear`, `smooth` (smoothstep),
`catmull` (uniform Catmull-Rom, from the neighbors' values).

Evaluation: `sp_point(segs, i, u)` is the position and unit tangent (`pt_t`, a record `x, y, tx, ty`) at parameter
`u` of segment `i`; `sp_length(segs)` is the total arc length; `sp_sample(sp, segs, spacing, out)` fills the samples
vec `out` (`samples_t`; `samples_new()`), one `sample` record per sample: `x`, `y`, `tx`, `ty`, `s` the arc length,
`seg`, `u`, `t` and the channel values `c` (an `f64s`, the spline's `nch` of them; `sample_channel_at`), with a
sample every `spacing` along the curve (and at its end).
`sp_channel(sp, i, u, c)` is channel `c` at `u` of segment `i`.

Fitting: a recorded track is a vec (`track_t`; `track_new()`) of `tsample` records: the time `t` (ms), `x`, `y`
(mm) and the channel values `c` (an `f64s`; `track_channel_at`). `sp_speeds(track, out)` gives the track's speeds
(mm/s) per sample, for its speed channel. `sp_fit(track, nch, amount, out)`
makes the nodes of the track's first `nch` channels: the samples are smoothed with a Gaussian of `amount` mm along
the track, then simplified (Ramer-Douglas-Peucker, tolerance a quarter of `amount`, at least 0.05 mm) to the nodes of
`out` (emptied), centripetal Catmull-Rom segments with linear channels whose handles hold the Catmull-Rom tangents.

Editing: `sp_nearest_node(sp, x, y)` is the node nearest a point (an `option(i32)`, none of an empty
spline) and `sp_nearest_seg(segs, x, y)` the
segment nearest it and the parameter there, `{seg, u}` (`near_t`, a record, an option: none of an empty spline), the
parameter refined past the preparation's steps. `sp_split(sp, segs, i, u)` inserts a node on the curve at `u` of
segment `i` (a Bézier segment keeps its curve).
"""

from ..eco_mb import p
from .component import enum, imports, record, trap, use, vec
from . import component, editor_types
from ..wasm import math_wasm
from ..wasm.kit import Kit, library

FILE = "vector-spline.atz"

# The fields of a point on a spline (`pt_t`): the position and the unit tangent.
PT_FIELDS = ["x", "y", "tx", "ty"]

# The arc length table: lengths at SUBDIV + 1 evenly spaced parameters.
SUBDIV = 32
NODE_COLUMNS = ["x", "y", "hix", "hiy", "hox", "hoy", "t"]
CTRL_COLUMNS = ["x0", "y0", "x1", "y1", "x2", "y2", "x3", "y3"]
SAMPLE_COLUMNS = ["x", "y", "tx", "ty", "s", "u", "t"]

# The geometries of a segment (enum-wasm.atz `geom`) and the interpolations of a channel over one (`interp`), in
# the order their indices (the document's, the editor's dropdowns') count.
GEOMS = ["line", "catmull", "bezier", "bspline", "natural", "hobby"]
# Newton steps refining the nearest point of a segment (sp_nearest_seg) from the nearest of its SUBDIV + 1 samples
NEWTON_STEPS = 8
SQRT2 = 2**0.5
# Hobby's velocity denominator coefficients: (sqrt 5 - 1) / 2 and (3 - sqrt 5) / 2.
HOBBY_A = (5**0.5 - 1) / 2
HOBBY_B = (3 - 5**0.5) / 2
INTERPS = ["step", "linear", "smooth", "catmull"]

TYPE_EXPORTS = [
    pre + "_" + f
    for pre in ["spline", "segs", "samples"]
    for f in ["t", "own", "raw", "ref", "mut"]
] + [
    "node_t",
    "node_raw",
    "node_mut",
    "geom",
    "geom_t",
    "interp",
    "interp_t",
    "pt_t",
    "near_t",
]
EXPORTS = [
    "sp_new",
    "sp_count",
    "geom_of_index",
    "sp_geom_index",
    "sp_geom_name",
    "sp_geom_of_name",
    "interp_of_index",
    "sp_interp_index",
    "sp_interp_name",
    "sp_interp_of_name",
    "sp_push",
    "sp_insert",
    "sp_remove",
    "sp_clear",
    "sp_copy",
    "segs_new",
    "samples_new",
    "sp_prepare",
    "sp_point",
    "sp_length",
    "sp_channel",
    "sp_sample",
    "sp_nearest_node",
    "sp_nearest_seg",
    "sp_split",
]


def node_at(k, e, sp, i):
    """Builders: the place of node `i` of the spline `sp` (a reference to the record): a borrow of the node record,
    read and assigned through its fields."""
    return k.m(e.fld(sp, "nodes"), "at", i)


def channel_at(k, e, sp, i, c):
    """Builders: the place of channel `c` of node `i` of the spline `sp` (a raw record)."""
    return k.m(e.fld(node_at(k, e, sp, i), "c"), "at", c)


def interp_at(k, e, sp, i, c):
    """Builders: the place of the interpolation of channel `c` over the segment from node `i`."""
    return k.m(e.fld(node_at(k, e, sp, i), "ci"), "at", c)


def sample_channel_at(k, e, out, j, c):
    """Builders: the place of channel `c` of sample `j` of the samples vec `out` (and of editor-fit's track)."""
    return k.m(e.fld(k.m(out, "at", j), "c"), "at", c)


def draw_segs(e, k, SP, C, cv, segs):
    """Builders: the statement drawing the curve of the segments `segs` on the canvas `cv` as a polyline (sixteen
    steps per segment; `SP` and `C` the spline's and the canvas's call helpers), as one path to stroke.
    """
    v = e.v
    return k.for_(
        "s",
        0,
        e.fld(segs, "len"),
        "segs",
        k.for_(
            "j",
            0,
            e.n(17),
            "steps",
            e.let("pt", SP("sp_point", segs, v("s"), k.div(k.to_f64(v("j")), e.n(16)))),
            k.ifelse(
                k.and_(k.eq(v("s"), e.n(0)), k.eq(v("j"), e.n(0))),
                C("cv_move", cv, e.fld(v("pt"), "x"), e.fld(v("pt"), "y")),
                C("cv_line_to", cv, e.fld(v("pt"), "x"), e.fld(v("pt"), "y")),
            ),
        ),
    )


def module(e):
    k = Kit(e)
    x = []
    k.bind(x)
    imports(
        e,
        x,
        ("record", component.RECORD_FILE),
        ("vec", "vec-wasm.atz"),
        ("enum", "enum-wasm.atz"),
        ("option", "option-wasm.atz"),
        ("types", editor_types.FILE),
        ("math", math_wasm.FILE),
    )
    use(e, x, "types", editor_types.EXPORTS)
    x.append(
        e.let(
            "pt_t",
            e.call(
                e.fld(e.v("wasm"), "record"),
                e.rec(*[p(f, e.v("t_f64")) for f in PT_FIELDS]),
            ),
        )
    )
    # the nearest segment: its index and the parameter along it, none of an empty spline
    x.append(
        e.let(
            "near_t",
            e.call(
                e.fld(e.v("wasm"), "record"),
                e.rec(p("seg", e.v("t_i32")), p("u", e.v("t_f64"))),
            ),
        )
    )
    x.append(e.let("near_opt_r", e.call(e.fld(e.v("option"), "type"), e.v("near_t"))))
    for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(e.let("near_opt_" + f, e.fld(e.v("near_opt_r"), g)))
    enum(e, x, "geom", GEOMS)
    enum(e, x, "interp", INTERPS)
    vec(e, x, "interps", "interp_t")
    record(
        e,
        x,
        "node",
        [(c, "t_f64") for c in NODE_COLUMNS]
        + [("geom", "geom_t"), ("c", "f64s_t"), ("ci", "interps_t")],
    )
    record(e, x, "seg", [(c, "t_f64") for c in CTRL_COLUMNS] + [("l", "f64s_t")])
    record(
        e,
        x,
        "sample",
        [(c, "t_f64") for c in SAMPLE_COLUMNS] + [("seg", "t_i32"), ("c", "f64s_t")],
    )
    # the vecs of those (their constructors are the `*_new` dependencies below, so the vec's own is `_vnew`)
    for name, elem in [("segs", "seg_t"), ("samples", "sample_t")]:
        x.append(e.let(name + "_r", e.call(e.fld(e.v("vec"), "type"), e.v(elem))))
        for f_ in ["t", "own", "raw", "ref", "mut"]:
            x.append(
                e.let(
                    name + "_" + f_,
                    e.fld(e.v(name + "_r"), "type" if f_ == "t" else f_),
                )
            )
        x.append(e.let(name + "_vnew", e.fld(e.v(name + "_r"), "new")))
    vec(e, x, "nodes", "node_t")
    record(e, x, "spline", [("nodes", "nodes_t"), ("nch", "t_i32")])
    v = e.v
    f = k.f64

    def M(fn, *args):
        return k.lib("math", fn, *args)

    def T(fn, *args):
        return k.lib("types", fn, *args)

    def setv(name, val):
        return e.mb.set(v(name), val)

    def col(rec, name):
        return e.fld(rec, name)

    def at(vec_, name, i):
        """The place of the field `name` of element `i` of the vec `vec_` (segments, samples, track samples)."""
        return e.fld(k.m(vec_, "at", i), name)

    def node(sp, i):
        return node_at(k, e, sp, i)

    def nat(sp, name, i):
        """The place of the field `name` of node `i` of the spline `sp`."""
        return e.fld(node(sp, i), name)

    def chan(sp, i, c):
        return channel_at(k, e, sp, i, c)

    def chani(sp, i, c):
        return interp_at(k, e, sp, i, c)

    def gc(name):
        """The geometry constant `name`."""
        return e.call(k.lo("geom_" + name), e.tup())

    def ic(name):
        """The interpolation constant `name`."""
        return e.call(k.lo("interp_" + name), e.tup())

    def seg_l(segs, i, j):
        """The arc length table entry `j` of segment `i`."""
        return k.m(at(segs, "l", i), "at", j)

    def zeros(name, n):
        """Statements binding `name` to a new owned `f64s` of `n` zeros (a solve's scratch)."""
        return [e.let(name, k.call("f64s_new", e.tup())), k.m(v(name), "zeroed", n)]

    k.dep(
        x,
        "sp_new",
        ["nch"],
        ["t_i32"],
        "spline_t",
        e.ret(
            k.call(
                "spline_make",
                e.rec(p("nodes", k.call("nodes_new", e.tup())), p("nch", v("nch"))),
            )
        ),
    )
    k.dep(
        x,
        "sp_count",
        ["sp"],
        ["spline_ref"],
        "t_i32",
        e.ret(e.mb.as_(e.fld(col(v("sp"), "nodes"), "len"), k.lo("t_i32"))),
    )
    # The geometries and interpolations by name (a document's), and back; an unknown name traps.
    for name, variants, c in [("geom", GEOMS, gc), ("interp", INTERPS, ic)]:
        for vn in variants:
            k.text(x, "n_%s_%s" % (name, vn), vn)
        k.dep(
            x,
            "sp_%s_name" % name,
            ["v"],
            [name + "_t"],
            "str_t",
            e.ret(
                e.match_of(
                    v("v"),
                    "_",
                    None,
                    *[p(vn, k.sconst("n_%s_%s" % (name, vn))) for vn in variants],
                )
            ),
        )
        k.dep(
            x,
            "sp_%s_of_name" % name,
            ["s"],
            ["str_t"],
            name + "_t",
            e.seq(
                *[
                    k.if_(
                        k.lib(
                            "types", "str_eq", v("s"), k.sconst("n_%s_%s" % (name, vn))
                        ),
                        k.ret(c(vn)),
                    )
                    for vn in variants
                ],
                trap(e),
            ),
        )
        k.dep(
            x,
            "sp_%s_index" % name,
            ["v"],
            [name + "_t"],
            "t_i32",
            e.ret(e.mb.as_(v("v"), k.lo("t_i32"))),
        )
    # A zeroed node of the spline's channel count (owned).
    k.dep(
        x,
        "sp_node_new",
        ["sp"],
        ["spline_ref"],
        "node_t",
        e.seq(
            e.let("cz", k.call("f64s_new", e.tup())),
            e.let("iz", k.call("interps_new", e.tup())),
            k.for_(
                "__c",
                0,
                col(v("sp"), "nch"),
                "chs",
                k.m(v("cz"), "push", f(0)),
                k.m(v("iz"), "push", ic("step")),
            ),
            e.ret(
                k.call(
                    "node_make",
                    e.rec(
                        *[p(c, f(0)) for c in NODE_COLUMNS],
                        p("geom", gc("line")),
                        p("c", k.m(v("cz"), "move", e.tup())),
                        p("ci", k.m(v("iz"), "move", e.tup())),
                    ),
                )
            ),
        ),
    )
    k.dep(
        x,
        "sp_push",
        ["sp"],
        ["spline_mut"],
        "t_i32",
        e.seq(
            e.let("i", k.dcall("sp_count", v("sp"))),
            k.m(col(v("sp"), "nodes"), "push", k.dcall("sp_node_new", v("sp"))),
            e.ret(v("i")),
        ),
    )
    k.dep(
        x,
        "sp_insert",
        ["sp", "i"],
        ["spline_mut", "t_i32"],
        "t_void",
        k.m(
            col(v("sp"), "nodes"),
            "insert",
            e.tup(v("i"), k.dcall("sp_node_new", v("sp"))),
        ),
    )
    k.dep(
        x,
        "sp_remove",
        ["sp", "i"],
        ["spline_mut", "t_i32"],
        "t_void",
        # the removed node, bound so it drops (an owned temporary cannot be dropped in place)
        e.seq(e.let("gone", k.m(col(v("sp"), "nodes"), "remove", v("i")))),
    )
    k.dep(
        x,
        "sp_clear",
        ["sp"],
        ["spline_mut"],
        "t_void",
        k.m(col(v("sp"), "nodes"), "clear", e.tup()),
    )
    k.dep(
        x,
        "sp_copy",
        ["dst", "src"],
        ["spline_mut", "spline_ref"],
        "t_void",
        e.seq(
            k.dcall("sp_clear", v("dst")),
            k.set(col(v("dst"), "nch"), col(v("src"), "nch")),
            k.for_(
                "i",
                0,
                k.dcall("sp_count", v("src")),
                "nodes",
                e.let("j", k.dcall("sp_push", v("dst"))),
                *[
                    k.set(nat(v("dst"), c, v("j")), nat(v("src"), c, v("i")))
                    for c in NODE_COLUMNS + ["geom"]
                ],
                k.for_(
                    "c",
                    0,
                    col(v("src"), "nch"),
                    "chs",
                    k.set(
                        chan(v("dst"), v("j"), v("c")), chan(v("src"), v("i"), v("c"))
                    ),
                    k.set(
                        chani(v("dst"), v("j"), v("c")), chani(v("src"), v("i"), v("c"))
                    ),
                ),
            ),
        ),
    )
    for name in ["segs", "samples"]:
        k.dep(
            x,
            name + "_new",
            [],
            [],
            name + "_t",
            e.ret(k.call(name + "_vnew", e.tup())),
        )
    # A zeroed segment (owned): its arc length table has its SUBDIV + 1 entries.
    k.dep(
        x,
        "seg_zero",
        [],
        [],
        "seg_t",
        e.seq(
            *zeros("l", e.n(SUBDIV + 1)),
            e.ret(
                k.call(
                    "seg_make",
                    e.rec(
                        *[p(c, f(0)) for c in CTRL_COLUMNS],
                        p("l", k.m(v("l"), "move", e.tup())),
                    ),
                )
            ),
        ),
    )
    # The segments vec resized to `n` zeroed segments.
    k.dep(
        x,
        "segs_resize",
        ["segs", "n"],
        ["segs_mut", "t_i32"],
        "t_void",
        e.seq(
            k.m(v("segs"), "clear", e.tup()),
            k.for_(
                "__z", 0, v("n"), "zeros", k.m(v("segs"), "push", k.dcall("seg_zero"))
            ),
        ),
    )

    # --- preparing: each segment as a cubic Bézier ---

    def set_ctrl(segs, i, xs, ys):
        out = []
        for j in range(4):
            out.append(k.set(at(segs, "x%d" % j, i), xs[j]))
            out.append(k.set(at(segs, "y%d" % j, i), ys[j]))
        return out

    def nx(sp, i):
        return nat(sp, "x", i)

    def ny(sp, i):
        return nat(sp, "y", i)

    # The centripetal Catmull-Rom segment `i` from node b to node c, with a before and d after (at the ends, the
    # reflections `sp_prepare` makes).
    k.dep(
        x,
        "sp_catmull",
        [n + q for n in "abcd" for q in "xy"] + ["segs", "i"],
        ["t_f64"] * 8 + ["segs_mut", "t_i32"],
        "t_void",
        e.seq(
            # knot intervals: square roots of the chords (centripetal), never zero
            e.let(
                "d0",
                k.fmax(
                    k.sqrt(
                        M("m_hypot", k.sub(v("bx"), v("ax")), k.sub(v("by"), v("ay")))
                    ),
                    e.n(1e-6),
                ),
            ),
            e.let(
                "d1",
                k.fmax(
                    k.sqrt(
                        M("m_hypot", k.sub(v("cx"), v("bx")), k.sub(v("cy"), v("by")))
                    ),
                    e.n(1e-6),
                ),
            ),
            e.let(
                "d2",
                k.fmax(
                    k.sqrt(
                        M("m_hypot", k.sub(v("dx"), v("cx")), k.sub(v("dy"), v("cy")))
                    ),
                    e.n(1e-6),
                ),
            ),
            *[
                e.let(
                    "m1" + q,
                    k.mul(
                        v("d1"),
                        k.add(
                            k.sub(
                                k.div(k.sub(v("b" + q), v("a" + q)), v("d0")),
                                k.div(
                                    k.sub(v("c" + q), v("a" + q)),
                                    k.add(v("d0"), v("d1")),
                                ),
                            ),
                            k.div(k.sub(v("c" + q), v("b" + q)), v("d1")),
                        ),
                    ),
                )
                for q in "xy"
            ],
            *[
                e.let(
                    "m2" + q,
                    k.mul(
                        v("d1"),
                        k.add(
                            k.sub(
                                k.div(k.sub(v("c" + q), v("b" + q)), v("d1")),
                                k.div(
                                    k.sub(v("d" + q), v("b" + q)),
                                    k.add(v("d1"), v("d2")),
                                ),
                            ),
                            k.div(k.sub(v("d" + q), v("c" + q)), v("d2")),
                        ),
                    ),
                )
                for q in "xy"
            ],
            *set_ctrl(
                v("segs"),
                v("i"),
                [
                    v("bx"),
                    k.add(v("bx"), k.div(v("m1x"), e.n(3))),
                    k.sub(v("cx"), k.div(v("m2x"), e.n(3))),
                    v("cx"),
                ],
                [
                    v("by"),
                    k.add(v("by"), k.div(v("m1y"), e.n(3))),
                    k.sub(v("cy"), k.div(v("m2y"), e.n(3))),
                    v("cy"),
                ],
            ),
        ),
    )

    def bez(c0, c1, c2, c3, u):
        mu = k.sub(e.n(1), u)
        return k.add(
            k.add(
                k.mul(k.mul(k.mul(mu, mu), mu), c0),
                k.mul(k.mul(k.mul(e.n(3), k.mul(mu, mu)), u), c1),
            ),
            k.add(
                k.mul(k.mul(k.mul(e.n(3), mu), k.mul(u, u)), c2),
                k.mul(k.mul(k.mul(u, u), u), c3),
            ),
        )

    def ddbez(c0, c1, c2, c3, u):
        """The second derivative: 6 ((1 - u) (c2 - 2 c1 + c0) + u (c3 - 2 c2 + c1))."""
        mu = k.sub(e.n(1), u)
        return k.mul(
            e.n(6),
            k.add(
                k.mul(mu, k.add(k.sub(c2, k.mul(e.n(2), c1)), c0)),
                k.mul(u, k.add(k.sub(c3, k.mul(e.n(2), c2)), c1)),
            ),
        )

    def dbez(c0, c1, c2, c3, u):
        mu = k.sub(e.n(1), u)
        return k.add(
            k.add(
                k.mul(k.mul(e.n(3), k.mul(mu, mu)), k.sub(c1, c0)),
                k.mul(k.mul(k.mul(e.n(6), mu), u), k.sub(c2, c1)),
            ),
            k.mul(k.mul(e.n(3), k.mul(u, u)), k.sub(c3, c2)),
        )

    # The position and unit tangent at parameter u of the prepared segment `i`.
    k.dep(
        x,
        "sp_point",
        ["segs", "i", "u"],
        ["segs_ref", "t_i32", "t_f64"],
        "pt_t",
        e.seq(
            *[e.let(c, at(v("segs"), c, v("i"))) for c in CTRL_COLUMNS],
            e.let("px", bez(v("x0"), v("x1"), v("x2"), v("x3"), v("u"))),
            e.let("py", bez(v("y0"), v("y1"), v("y2"), v("y3"), v("u"))),
            e.let("dx", dbez(v("x0"), v("x1"), v("x2"), v("x3"), v("u"))),
            e.let("dy", dbez(v("y0"), v("y1"), v("y2"), v("y3"), v("u"))),
            # the unit tangent (the zero vector where the derivative vanishes: coincident nodes)
            e.let("dl", M("m_hypot", v("dx"), v("dy"))),
            e.let("nl", k.ifelse(k.gt(v("dl"), e.n(0)), v("dl"), f(1))),
            e.ret(
                k.make(
                    "pt_t",
                    x=v("px"),
                    y=v("py"),
                    tx=k.div(v("dx"), v("nl")),
                    ty=k.div(v("dy"), v("nl")),
                )
            ),
        ),
    )
    # The arc length table of the prepared segment `i`.
    k.dep(
        x,
        "sp_measure",
        ["segs", "i"],
        ["segs_mut", "t_i32"],
        "t_void",
        e.seq(
            e.let("acc", f(0)),
            e.let("px", at(v("segs"), "x0", v("i"))),
            e.let("py", at(v("segs"), "y0", v("i"))),
            k.set(seg_l(v("segs"), v("i"), e.n(0)), f(0)),
            k.for_(
                "j",
                1,
                e.n(SUBDIV + 1),
                "steps",
                e.let(
                    "pt",
                    k.dcall(
                        "sp_point",
                        v("segs"),
                        v("i"),
                        k.div(k.to_f64(v("j")), e.n(SUBDIV)),
                    ),
                ),
                e.let("qx", e.fld(v("pt"), "x")),
                e.let("qy", e.fld(v("pt"), "y")),
                setv(
                    "acc",
                    k.add(
                        v("acc"),
                        M("m_hypot", k.sub(v("qx"), v("px")), k.sub(v("qy"), v("py"))),
                    ),
                ),
                setv("px", v("qx")),
                setv("py", v("qy")),
                k.set(seg_l(v("segs"), v("i"), v("j")), v("acc")),
            ),
        ),
    )

    def scratch(name, j):
        """The solve's scratch column `name` at `j`."""
        return k.m(v(name), "at", j)

    # The natural spline through the nodes from..to (a run of natural segments): second derivatives by the Thomas
    # algorithm over chord-length knots, then each segment's Bézier.
    k.dep(
        x,
        "sp_natural",
        ["sp", "segs", "from", "to"],
        ["spline_ref", "segs_mut", "t_i32", "t_i32"],
        "t_void",
        e.seq(
            e.let("n", k.sub(v("to"), v("from"))),
            # per node j: h (chord to the next), mx, my (second derivatives), c' and dx', dy' of the elimination
            *[
                s
                for name in ["h", "mx", "my", "cp", "dpx", "dpy"]
                for s in zeros(name, k.add(v("n"), e.n(1)))
            ],
            k.for_(
                "j",
                0,
                v("n"),
                "chords",
                e.let("ia", k.add(v("from"), v("j"))),
                e.let("ib", k.add(v("ia"), e.n(1))),
                k.set(
                    scratch("h", v("j")),
                    k.fmax(
                        M(
                            "m_hypot",
                            k.sub(nx(v("sp"), v("ib")), nx(v("sp"), v("ia"))),
                            k.sub(ny(v("sp"), v("ib")), ny(v("sp"), v("ia"))),
                        ),
                        e.n(1e-6),
                    ),
                ),
            ),
            # forward elimination over the interior nodes 1..n-1 (the ends' second derivatives are 0)
            k.for_(
                "j",
                1,
                v("n"),
                "fwd",
                e.let("hp", scratch("h", k.sub(v("j"), e.n(1)))),
                e.let("hn", scratch("h", v("j"))),
                e.let("ip", k.add(k.add(v("from"), v("j")), e.n(-1))),
                e.let("ic", k.add(v("from"), v("j"))),
                e.let("inx", k.add(k.add(v("from"), v("j")), e.n(1))),
                e.let("diag", k.mul(e.n(2), k.add(v("hp"), v("hn")))),
                e.let(
                    "cprev",
                    k.ifelse(
                        k.gt(v("j"), e.n(1)), scratch("cp", k.sub(v("j"), e.n(1))), f(0)
                    ),
                ),
                e.let("den", k.sub(v("diag"), k.mul(v("hp"), v("cprev")))),
                k.set(scratch("cp", v("j")), k.div(v("hn"), v("den"))),
                *[
                    e.seq(
                        e.let(
                            "rhs" + q,
                            k.mul(
                                e.n(6),
                                k.sub(
                                    k.div(
                                        k.sub(
                                            nat(v("sp"), q, v("inx")),
                                            nat(v("sp"), q, v("ic")),
                                        ),
                                        v("hn"),
                                    ),
                                    k.div(
                                        k.sub(
                                            nat(v("sp"), q, v("ic")),
                                            nat(v("sp"), q, v("ip")),
                                        ),
                                        v("hp"),
                                    ),
                                ),
                            ),
                        ),
                        e.let(
                            "dprev" + q,
                            k.ifelse(
                                k.gt(v("j"), e.n(1)),
                                scratch("dp" + q, k.sub(v("j"), e.n(1))),
                                f(0),
                            ),
                        ),
                        k.set(
                            scratch("dp" + q, v("j")),
                            k.div(
                                k.sub(v("rhs" + q), k.mul(v("hp"), v("dprev" + q))),
                                v("den"),
                            ),
                        ),
                    )
                    for q in "xy"
                ],
            ),
            # back substitution
            e.let("jb", k.sub(v("n"), e.n(1))),
            k.loop(
                "back",
                k.if_(k.lt(v("jb"), e.n(1)), k.brk("back")),
                *[
                    k.set(
                        scratch("m" + q, v("jb")),
                        k.sub(
                            scratch("dp" + q, v("jb")),
                            k.mul(
                                scratch("cp", v("jb")),
                                scratch("m" + q, k.add(v("jb"), e.n(1))),
                            ),
                        ),
                    )
                    for q in "xy"
                ],
                setv("jb", k.sub(v("jb"), e.n(1))),
            ),
            # each segment's Bézier: the end derivatives of its cubic
            k.for_(
                "j",
                0,
                v("n"),
                "segs",
                e.let("h", scratch("h", v("j"))),
                e.let("ia", k.add(v("from"), v("j"))),
                e.let("ib", k.add(v("ia"), e.n(1))),
                *[
                    stmt
                    for q in "xy"
                    for stmt in [
                        e.let("ma" + q, scratch("m" + q, v("j"))),
                        e.let("mb" + q, scratch("m" + q, k.add(v("j"), e.n(1)))),
                        e.let(
                            "sl" + q,
                            k.div(
                                k.sub(
                                    nat(v("sp"), q, v("ib")), nat(v("sp"), q, v("ia"))
                                ),
                                v("h"),
                            ),
                        ),
                        e.let(
                            "da" + q,
                            k.sub(
                                v("sl" + q),
                                k.div(
                                    k.mul(
                                        v("h"),
                                        k.add(k.mul(e.n(2), v("ma" + q)), v("mb" + q)),
                                    ),
                                    e.n(6),
                                ),
                            ),
                        ),
                        e.let(
                            "db" + q,
                            k.add(
                                v("sl" + q),
                                k.div(
                                    k.mul(
                                        v("h"),
                                        k.add(v("ma" + q), k.mul(e.n(2), v("mb" + q))),
                                    ),
                                    e.n(6),
                                ),
                            ),
                        ),
                    ]
                ],
                *set_ctrl(
                    v("segs"),
                    v("ia"),
                    [
                        nx(v("sp"), v("ia")),
                        k.add(
                            nx(v("sp"), v("ia")), k.div(k.mul(v("dax"), v("h")), e.n(3))
                        ),
                        k.sub(
                            nx(v("sp"), v("ib")), k.div(k.mul(v("dbx"), v("h")), e.n(3))
                        ),
                        nx(v("sp"), v("ib")),
                    ],
                    [
                        ny(v("sp"), v("ia")),
                        k.add(
                            ny(v("sp"), v("ia")), k.div(k.mul(v("day"), v("h")), e.n(3))
                        ),
                        k.sub(
                            ny(v("sp"), v("ib")), k.div(k.mul(v("dby"), v("h")), e.n(3))
                        ),
                        ny(v("sp"), v("ib")),
                    ],
                ),
            ),
        ),
    )

    # Hobby's velocity function (tension 1): the handle length over a third of the chord, for departure angle th and
    # arrival angle ph.
    k.dep(
        x,
        "sp_hobby_velocity",
        ["th", "ph"],
        ["t_f64", "t_f64"],
        "t_f64",
        e.seq(
            e.let("st", M("m_sin", v("th"))),
            e.let("sp", M("m_sin", v("ph"))),
            e.let("ct", M("m_cos", v("th"))),
            e.let("cpp", M("m_cos", v("ph"))),
            e.ret(
                k.div(
                    k.add(
                        e.n(2),
                        k.mul(
                            k.mul(
                                k.mul(
                                    e.n(SQRT2), k.sub(v("st"), k.div(v("sp"), e.n(16)))
                                ),
                                k.sub(v("sp"), k.div(v("st"), e.n(16))),
                            ),
                            k.sub(v("ct"), v("cpp")),
                        ),
                    ),
                    k.add(
                        k.add(e.n(1), k.mul(e.n(HOBBY_A), v("ct"))),
                        k.mul(e.n(HOBBY_B), v("cpp")),
                    ),
                )
            ),
        ),
    )

    def hv(name, j):
        """Hobby's per-node scratch value `name` of node j of the run."""
        return scratch(name, j)

    # Hobby's spline through the nodes from..to (a run of Hobby segments), MetaPost's with tension 1 and curl 1 ends:
    # the departure angles th_j (from each chord) make the mock curvature continuous at the interior nodes, with
    # th_0 + th_1 = -psi_1 and th_n-1 + th_n = 0 at the ends (psi_j the turning angle at node j, psi_n = 0) substituted
    # into the first and last rows, leaving a diagonally dominant tridiagonal system (Thomas algorithm); the arrival
    # angles are ph_j+1 = -psi_j+1 - th_j+1, and the control points come from Hobby's velocity function. A run of one
    # segment is straight.
    k.dep(
        x,
        "sp_hobby",
        ["sp", "segs", "from", "to"],
        ["spline_ref", "segs_mut", "t_i32", "t_i32"],
        "t_void",
        e.seq(
            e.let("n", k.sub(v("to"), v("from"))),
            # per node j: d and w (the chord to the next node: length and angle), psi, the row (a, b, c, r) and the
            # elimination's c', then th
            *[
                s
                for name in ["d", "w", "psi", "a", "b", "c", "r", "cp", "th"]
                for s in zeros(name, k.add(v("n"), e.n(1)))
            ],
            k.for_(
                "j",
                0,
                v("n"),
                "chords",
                e.let("ia", k.add(v("from"), v("j"))),
                e.let("ib", k.add(v("ia"), e.n(1))),
                e.let("dx", k.sub(nx(v("sp"), v("ib")), nx(v("sp"), v("ia")))),
                e.let("dy", k.sub(ny(v("sp"), v("ib")), ny(v("sp"), v("ia")))),
                k.set(
                    hv("d", v("j")), k.fmax(M("m_hypot", v("dx"), v("dy")), e.n(1e-6))
                ),
                k.set(hv("w", v("j")), M("m_atan2", v("dy"), v("dx"))),
            ),
            # the turning angles: the angle from the previous chord to the next (atan2 of their cross and dot)
            k.set(hv("psi", e.n(0)), f(0)),
            k.set(hv("psi", v("n")), f(0)),
            k.for_(
                "j",
                1,
                v("n"),
                "turns",
                e.let("ia", k.add(k.add(v("from"), v("j")), e.n(-1))),
                e.let("ib", k.add(v("from"), v("j"))),
                e.let("ic", k.add(k.add(v("from"), v("j")), e.n(1))),
                e.let("ux", k.sub(nx(v("sp"), v("ib")), nx(v("sp"), v("ia")))),
                e.let("uy", k.sub(ny(v("sp"), v("ib")), ny(v("sp"), v("ia")))),
                e.let("vx", k.sub(nx(v("sp"), v("ic")), nx(v("sp"), v("ib")))),
                e.let("vy", k.sub(ny(v("sp"), v("ic")), ny(v("sp"), v("ib")))),
                k.set(
                    hv("psi", v("j")),
                    M(
                        "m_atan2",
                        k.sub(k.mul(v("ux"), v("vy")), k.mul(v("uy"), v("vx"))),
                        k.add(k.mul(v("ux"), v("vx")), k.mul(v("uy"), v("vy"))),
                    ),
                ),
            ),
            k.ifelse(
                k.eq(v("n"), e.n(1)),
                e.seq(k.set(hv("th", e.n(0)), f(0)), k.set(hv("th", e.n(1)), f(0))),
                e.seq(
                    # the rows of th_1..th_n-1
                    k.for_(
                        "j",
                        1,
                        v("n"),
                        "rows",
                        e.let("dp", hv("d", k.sub(v("j"), e.n(1)))),
                        e.let("dn", hv("d", v("j"))),
                        k.set(hv("a", v("j")), k.div(e.n(1), v("dp"))),
                        k.set(
                            hv("b", v("j")),
                            k.add(k.div(e.n(2), v("dp")), k.div(e.n(2), v("dn"))),
                        ),
                        k.set(hv("c", v("j")), k.div(e.n(1), v("dn"))),
                        k.set(
                            hv("r", v("j")),
                            k.sub(
                                k.div(k.mul(e.n(-2), hv("psi", v("j"))), v("dp")),
                                k.div(hv("psi", k.add(v("j"), e.n(1))), v("dn")),
                            ),
                        ),
                    ),
                    # the curl ends: th_0 = -psi_1 - th_1 into row 1, th_n = -th_n-1 into row n-1
                    k.set(hv("b", e.n(1)), k.sub(hv("b", e.n(1)), hv("a", e.n(1)))),
                    k.set(
                        hv("r", e.n(1)),
                        k.add(
                            hv("r", e.n(1)), k.mul(hv("a", e.n(1)), hv("psi", e.n(1)))
                        ),
                    ),
                    k.set(hv("a", e.n(1)), f(0)),
                    e.let("last", k.sub(v("n"), e.n(1))),
                    k.set(
                        hv("b", v("last")),
                        k.sub(hv("b", v("last")), hv("c", v("last"))),
                    ),
                    k.set(hv("c", v("last")), f(0)),
                    # forward elimination
                    k.for_(
                        "j",
                        1,
                        v("n"),
                        "fwd",
                        e.let(
                            "cprev",
                            k.ifelse(
                                k.gt(v("j"), e.n(1)),
                                hv("cp", k.sub(v("j"), e.n(1))),
                                f(0),
                            ),
                        ),
                        e.let(
                            "rprev",
                            k.ifelse(
                                k.gt(v("j"), e.n(1)),
                                hv("th", k.sub(v("j"), e.n(1))),
                                f(0),
                            ),
                        ),
                        e.let(
                            "den",
                            k.sub(hv("b", v("j")), k.mul(hv("a", v("j")), v("cprev"))),
                        ),
                        k.set(hv("cp", v("j")), k.div(hv("c", v("j")), v("den"))),
                        k.set(
                            hv("th", v("j")),
                            k.div(
                                k.sub(
                                    hv("r", v("j")), k.mul(hv("a", v("j")), v("rprev"))
                                ),
                                v("den"),
                            ),
                        ),
                    ),
                    # back substitution (th holds r' until replaced)
                    e.let("jb", k.sub(v("n"), e.n(2))),
                    k.loop(
                        "back",
                        k.if_(k.lt(v("jb"), e.n(1)), k.brk("back")),
                        k.set(
                            hv("th", v("jb")),
                            k.sub(
                                hv("th", v("jb")),
                                k.mul(
                                    hv("cp", v("jb")), hv("th", k.add(v("jb"), e.n(1)))
                                ),
                            ),
                        ),
                        setv("jb", k.sub(v("jb"), e.n(1))),
                    ),
                    k.set(
                        hv("th", e.n(0)),
                        k.sub(k.sub(f(0), hv("psi", e.n(1))), hv("th", e.n(1))),
                    ),
                    k.set(hv("th", v("n")), k.sub(f(0), hv("th", v("last")))),
                ),
            ),
            # each segment's Bézier
            k.for_(
                "j",
                0,
                v("n"),
                "segs",
                e.let("ia", k.add(v("from"), v("j"))),
                e.let("ib", k.add(v("ia"), e.n(1))),
                # (the angles as locals, named apart from the scratch columns)
                e.let("tha", hv("th", v("j"))),
                e.let(
                    "phb",
                    k.sub(
                        k.sub(f(0), hv("psi", k.add(v("j"), e.n(1)))),
                        hv("th", k.add(v("j"), e.n(1))),
                    ),
                ),
                e.let("dd", k.div(hv("d", v("j")), e.n(3))),
                e.let("wj", hv("w", v("j"))),
                e.let(
                    "rho",
                    k.mul(v("dd"), k.dcall("sp_hobby_velocity", v("tha"), v("phb"))),
                ),
                e.let(
                    "sig",
                    k.mul(v("dd"), k.dcall("sp_hobby_velocity", v("phb"), v("tha"))),
                ),
                e.let("wa", k.add(v("wj"), v("tha"))),
                e.let("wb", k.sub(v("wj"), v("phb"))),
                *set_ctrl(
                    v("segs"),
                    v("ia"),
                    [
                        nx(v("sp"), v("ia")),
                        k.add(
                            nx(v("sp"), v("ia")), k.mul(v("rho"), M("m_cos", v("wa")))
                        ),
                        k.sub(
                            nx(v("sp"), v("ib")), k.mul(v("sig"), M("m_cos", v("wb")))
                        ),
                        nx(v("sp"), v("ib")),
                    ],
                    [
                        ny(v("sp"), v("ia")),
                        k.add(
                            ny(v("sp"), v("ia")), k.mul(v("rho"), M("m_sin", v("wa")))
                        ),
                        k.sub(
                            ny(v("sp"), v("ib")), k.mul(v("sig"), M("m_sin", v("wb")))
                        ),
                        ny(v("sp"), v("ib")),
                    ],
                ),
            ),
        ),
    )

    k.dep(
        x,
        "sp_prepare",
        ["sp", "segs"],
        ["spline_ref", "segs_mut"],
        "t_void",
        e.seq(
            e.let("n", k.dcall("sp_count", v("sp"))),
            e.let(
                "ns", k.ifelse(k.gt(v("n"), e.n(0)), k.sub(v("n"), e.n(1)), k.i32(0))
            ),
            k.dcall("segs_resize", v("segs"), v("ns")),
            k.for_(
                "i",
                0,
                v("ns"),
                "segs",
                e.let("b", v("i")),
                e.let("c", k.add(v("i"), e.n(1))),
                e.let("g", nat(v("sp"), "geom", v("b"))),
                *[e.let(n + q, nat(v("sp"), q, v(n))) for n in "bc" for q in "xy"],
                # the neighbours beyond the ends are phantom nodes, the ends' reflections of their neighbours
                *[
                    e.let(
                        "a" + q,
                        k.ifelse(
                            k.eq(v("i"), e.n(0)),
                            k.sub(k.mul(e.n(2), v("b" + q)), v("c" + q)),
                            nat(v("sp"), q, k.sub(v("i"), e.n(1))),
                        ),
                    )
                    for q in "xy"
                ],
                *[
                    e.let(
                        "d" + q,
                        k.ifelse(
                            k.ge(k.add(v("i"), e.n(2)), v("n")),
                            k.sub(k.mul(e.n(2), v("c" + q)), v("b" + q)),
                            nat(v("sp"), q, k.add(v("i"), e.n(2))),
                        ),
                    )
                    for q in "xy"
                ],
                e.match_of(
                    v("g"),
                    "_",
                    None,
                    p(
                        "line",
                        e.seq(
                            *set_ctrl(
                                v("segs"),
                                v("i"),
                                [
                                    v("bx"),
                                    k.add(
                                        v("bx"), k.div(k.sub(v("cx"), v("bx")), e.n(3))
                                    ),
                                    k.sub(
                                        v("cx"), k.div(k.sub(v("cx"), v("bx")), e.n(3))
                                    ),
                                    v("cx"),
                                ],
                                [
                                    v("by"),
                                    k.add(
                                        v("by"), k.div(k.sub(v("cy"), v("by")), e.n(3))
                                    ),
                                    k.sub(
                                        v("cy"), k.div(k.sub(v("cy"), v("by")), e.n(3))
                                    ),
                                    v("cy"),
                                ],
                            ),
                        ),
                    ),
                    p(
                        "catmull",
                        k.dcall(
                            "sp_catmull",
                            *[v(n + q) for n in "abcd" for q in "xy"],
                            v("segs"),
                            v("i"),
                        ),
                    ),
                    p(
                        "bezier",
                        e.seq(
                            *set_ctrl(
                                v("segs"),
                                v("i"),
                                [
                                    v("bx"),
                                    k.add(v("bx"), nat(v("sp"), "hox", v("b"))),
                                    k.add(v("cx"), nat(v("sp"), "hix", v("c"))),
                                    v("cx"),
                                ],
                                [
                                    v("by"),
                                    k.add(v("by"), nat(v("sp"), "hoy", v("b"))),
                                    k.add(v("cy"), nat(v("sp"), "hiy", v("c"))),
                                    v("cy"),
                                ],
                            ),
                        ),
                    ),
                    p(
                        "bspline",
                        e.seq(
                            *set_ctrl(
                                v("segs"),
                                v("i"),
                                *[
                                    [
                                        k.div(
                                            k.add(
                                                k.add(
                                                    v("a" + q),
                                                    k.mul(e.n(4), v("b" + q)),
                                                ),
                                                v("c" + q),
                                            ),
                                            e.n(6),
                                        ),
                                        k.div(
                                            k.add(
                                                k.mul(e.n(2), v("b" + q)), v("c" + q)
                                            ),
                                            e.n(3),
                                        ),
                                        k.div(
                                            k.add(
                                                v("b" + q), k.mul(e.n(2), v("c" + q))
                                            ),
                                            e.n(3),
                                        ),
                                        k.div(
                                            k.add(
                                                k.add(
                                                    v("b" + q),
                                                    k.mul(e.n(4), v("c" + q)),
                                                ),
                                                v("d" + q),
                                            ),
                                            e.n(6),
                                        ),
                                    ]
                                    for q in "xy"
                                ],
                            ),
                        ),
                    ),
                    # natural and Hobby segments are solved as runs, below
                    p("natural", e.seq()),
                    p("hobby", e.seq()),
                ),
            ),
            # runs of natural segments, then of Hobby segments: each solved as a whole
            *[
                e.seq(
                    e.let("run", k.call("opt_i32_none")),
                    k.for_(
                        "i",
                        0,
                        k.add(v("ns"), e.n(1)),
                        "runs",
                        e.let(
                            "in_run",
                            k.and_(
                                k.lt(v("i"), v("ns")),
                                k.eq(nat(v("sp"), "geom", v("i")), gc(kind)),
                            ),
                        ),
                        k.if_(
                            v("in_run"),
                            e.match_of(
                                v("run"),
                                "__r",
                                None,
                                p("none", setv("run", k.call("opt_i32_some", v("i")))),
                                p("some", e.seq()),
                            ),
                        ),
                        k.if_(
                            k.not_(v("in_run")),
                            e.match_of(
                                v("run"),
                                "__r",
                                None,
                                p(
                                    "some",
                                    e.seq(
                                        k.dcall(
                                            solve, v("sp"), v("segs"), v("__r"), v("i")
                                        ),
                                        setv("run", k.call("opt_i32_none")),
                                    ),
                                ),
                                p("none", e.seq()),
                            ),
                        ),
                    ),
                )
                for kind, solve in [("natural", "sp_natural"), ("hobby", "sp_hobby")]
            ],
            k.for_(
                "i", 0, v("ns"), "measure", k.dcall("sp_measure", v("segs"), v("i"))
            ),
        ),
    )
    k.dep(
        x,
        "sp_length",
        ["segs"],
        ["segs_ref"],
        "t_f64",
        e.seq(
            e.let("acc", f(0)),
            k.for_(
                "i",
                0,
                e.fld(v("segs"), "len"),
                "sum",
                setv("acc", k.add(v("acc"), seg_l(v("segs"), v("i"), e.n(SUBDIV)))),
            ),
            e.ret(v("acc")),
        ),
    )

    # --- channels ---
    k.dep(
        x,
        "sp_channel",
        ["sp", "i", "u", "c"],
        ["spline_ref", "t_i32", "t_f64", "t_i32"],
        "t_f64",
        e.seq(
            e.let("n", k.dcall("sp_count", v("sp"))),
            e.let("v1", chan(v("sp"), v("i"), v("c"))),
            k.if_(k.ge(k.add(v("i"), e.n(1)), v("n")), k.ret(v("v1"))),
            e.let("v2", chan(v("sp"), k.add(v("i"), e.n(1)), v("c"))),
            e.match_of(
                chani(v("sp"), v("i"), v("c")),
                "_",
                None,
                p("step", k.ret(v("v1"))),
                p("linear", k.ret(M("m_lerp", v("v1"), v("v2"), v("u")))),
                p(
                    "smooth",
                    k.ret(
                        M(
                            "m_lerp",
                            v("v1"),
                            v("v2"),
                            k.mul(
                                k.mul(v("u"), v("u")),
                                k.sub(e.n(3), k.mul(e.n(2), v("u"))),
                            ),
                        )
                    ),
                ),
                p("catmull", e.seq()),
            ),
            # Catmull-Rom on the values (phantom values beyond the ends: the ends' reflections of their neighbours)
            e.let(
                "v0",
                k.ifelse(
                    k.eq(v("i"), e.n(0)),
                    k.sub(k.mul(e.n(2), v("v1")), v("v2")),
                    chan(v("sp"), k.sub(v("i"), e.n(1)), v("c")),
                ),
            ),
            e.let(
                "v3",
                k.ifelse(
                    k.ge(k.add(v("i"), e.n(2)), v("n")),
                    k.sub(k.mul(e.n(2), v("v2")), v("v1")),
                    chan(v("sp"), k.add(v("i"), e.n(2)), v("c")),
                ),
            ),
            e.let("u2", k.mul(v("u"), v("u"))),
            e.let("u3", k.mul(v("u2"), v("u"))),
            e.ret(
                k.mul(
                    e.n(0.5),
                    k.add(
                        k.add(
                            k.mul(e.n(2), v("v1")),
                            k.mul(k.sub(v("v2"), v("v0")), v("u")),
                        ),
                        k.add(
                            k.mul(
                                k.add(
                                    k.sub(
                                        k.mul(e.n(2), v("v0")), k.mul(e.n(5), v("v1"))
                                    ),
                                    k.sub(k.mul(e.n(4), v("v2")), v("v3")),
                                ),
                                v("u2"),
                            ),
                            k.mul(
                                k.add(
                                    k.sub(k.mul(e.n(3), v("v1")), v("v0")),
                                    k.sub(v("v3"), k.mul(e.n(3), v("v2"))),
                                ),
                                v("u3"),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )

    # --- sampling by arc length ---
    # The parameter of segment `i` at arc length `l` into it (from its table, linear between entries).
    k.dep(
        x,
        "sp_param",
        ["segs", "i", "l"],
        ["segs_ref", "t_i32", "t_f64"],
        "t_f64",
        e.seq(
            k.for_(
                "j",
                1,
                e.n(SUBDIV + 1),
                "find",
                e.let("lj", seg_l(v("segs"), v("i"), v("j"))),
                k.if_(
                    k.ge(v("lj"), v("l")),
                    e.let("lp", seg_l(v("segs"), v("i"), k.sub(v("j"), e.n(1)))),
                    e.let(
                        "frac",
                        k.ifelse(
                            k.gt(k.sub(v("lj"), v("lp")), e.n(1e-12)),
                            k.div(k.sub(v("l"), v("lp")), k.sub(v("lj"), v("lp"))),
                            f(0),
                        ),
                    ),
                    k.ret(
                        k.div(
                            k.add(k.to_f64(k.sub(v("j"), e.n(1))), v("frac")),
                            e.n(SUBDIV),
                        )
                    ),
                ),
            ),
            e.ret(f(1)),
        ),
    )
    # A sample appended to `out`: segment `i` at `u`, at arc length `s`.
    k.dep(
        x,
        "sp_fill",
        ["sp", "segs", "i", "u", "s", "out"],
        ["spline_ref", "segs_ref", "t_i32", "t_f64", "t_f64", "samples_mut"],
        "t_void",
        e.seq(
            e.let("pt", k.dcall("sp_point", v("segs"), v("i"), v("u"))),
            e.let("cs", k.call("f64s_new", e.tup())),
            k.for_(
                "c",
                0,
                col(v("sp"), "nch"),
                "chs",
                k.m(
                    v("cs"),
                    "push",
                    k.dcall("sp_channel", v("sp"), v("i"), v("u"), v("c")),
                ),
            ),
            k.m(
                v("out"),
                "push",
                k.call(
                    "sample_make",
                    e.rec(
                        *[p(c, e.fld(v("pt"), c)) for c in PT_FIELDS],
                        p("s", v("s")),
                        p("seg", v("i")),
                        p("u", v("u")),
                        p(
                            "t",
                            M(
                                "m_lerp",
                                nat(v("sp"), "t", v("i")),
                                nat(v("sp"), "t", k.add(v("i"), e.n(1))),
                                v("u"),
                            ),
                        ),
                        p("c", k.m(v("cs"), "move", e.tup())),
                    ),
                ),
            ),
        ),
    )
    k.dep(
        x,
        "sp_sample",
        ["sp", "segs", "spacing", "out"],
        ["spline_ref", "segs_ref", "t_f64", "samples_mut"],
        "t_void",
        e.seq(
            k.m(v("out"), "clear", e.tup()),
            e.let("ns", e.mb.as_(e.fld(v("segs"), "len"), k.lo("t_i32"))),
            k.if_(k.eq(v("ns"), e.n(0)), k.ret()),
            e.let("base", f(0)),
            e.let("next", f(0)),
            k.for_(
                "i",
                0,
                v("ns"),
                "segs",
                e.let("len", seg_l(v("segs"), v("i"), e.n(SUBDIV))),
                k.loop(
                    "inside",
                    k.if_(k.ge(k.sub(v("next"), v("base")), v("len")), k.brk("inside")),
                    e.let(
                        "u",
                        k.dcall(
                            "sp_param", v("segs"), v("i"), k.sub(v("next"), v("base"))
                        ),
                    ),
                    k.dcall(
                        "sp_fill",
                        v("sp"),
                        v("segs"),
                        v("i"),
                        v("u"),
                        v("next"),
                        v("out"),
                    ),
                    setv("next", k.add(v("next"), v("spacing"))),
                ),
                setv("base", k.add(v("base"), v("len"))),
            ),
            # the end
            k.dcall(
                "sp_fill",
                v("sp"),
                v("segs"),
                k.sub(v("ns"), e.n(1)),
                f(1),
                v("base"),
                v("out"),
            ),
        ),
    )

    # --- editing ---
    k.dep(
        x,
        "sp_nearest_node",
        ["sp", "x", "y"],
        ["spline_ref", "t_f64", "t_f64"],
        "opt_i32_t",
        e.seq(
            e.let("best", f(1e300)),
            e.let("found", k.b(False)),
            e.let("bi", k.i32(0)),
            k.for_(
                "i",
                0,
                k.dcall("sp_count", v("sp")),
                "nodes",
                e.let(
                    "d",
                    M(
                        "m_hypot",
                        k.sub(nx(v("sp"), v("i")), v("x")),
                        k.sub(ny(v("sp"), v("i")), v("y")),
                    ),
                ),
                k.if_(
                    k.lt(v("d"), v("best")),
                    setv("best", v("d")),
                    setv("bi", v("i")),
                    setv("found", k.b(True)),
                ),
            ),
            e.ret(
                k.ifelse(
                    v("found"), k.call("opt_i32_some", v("bi")), k.call("opt_i32_none")
                )
            ),
        ),
    )
    k.dep(
        x,
        "sp_nearest_seg",
        ["segs", "x", "y"],
        ["segs_ref", "t_f64", "t_f64"],
        "near_opt_t",
        e.seq(
            e.let("best", f(1e300)),
            e.let("found", k.b(False)),
            e.let("bi", k.i32(0)),
            e.let("bu", f(0)),
            k.for_(
                "i",
                0,
                e.fld(v("segs"), "len"),
                "segs",
                k.for_(
                    "j",
                    0,
                    e.n(SUBDIV + 1),
                    "steps",
                    e.let("u", k.div(k.to_f64(v("j")), e.n(SUBDIV))),
                    e.let("pt", k.dcall("sp_point", v("segs"), v("i"), v("u"))),
                    e.let(
                        "d",
                        M(
                            "m_hypot",
                            k.sub(e.fld(v("pt"), "x"), v("x")),
                            k.sub(e.fld(v("pt"), "y"), v("y")),
                        ),
                    ),
                    k.if_(
                        k.lt(v("d"), v("best")),
                        setv("best", v("d")),
                        setv("bi", v("i")),
                        setv("bu", v("u")),
                        setv("found", k.b(True)),
                    ),
                ),
            ),
            k.if_(k.not_(v("found")), k.ret(k.call("near_opt_none"))),
            # the scan's best sample is within a step of the nearest point: Newton's method on the derivative of the
            # squared distance, g(u) = (P - X) . P', from there (kept within that step; the distance itself is flat
            # to second order at the minimum, so minimising it cannot resolve past the square root of the precision)
            *[e.let(c, at(v("segs"), c, v("bi"))) for c in CTRL_COLUMNS],
            e.let(
                "lo",
                k.ifelse(
                    k.gt(v("bu"), f(1 / SUBDIV)), k.sub(v("bu"), f(1 / SUBDIV)), f(0)
                ),
            ),
            e.let(
                "hi",
                k.ifelse(
                    k.lt(v("bu"), f(1 - 1 / SUBDIV)),
                    k.add(v("bu"), f(1 / SUBDIV)),
                    f(1),
                ),
            ),
            k.for_(
                "it",
                0,
                e.n(NEWTON_STEPS),
                "newton",
                e.let(
                    "ex",
                    k.sub(bez(v("x0"), v("x1"), v("x2"), v("x3"), v("bu")), v("x")),
                ),
                e.let(
                    "ey",
                    k.sub(bez(v("y0"), v("y1"), v("y2"), v("y3"), v("bu")), v("y")),
                ),
                e.let("dx", dbez(v("x0"), v("x1"), v("x2"), v("x3"), v("bu"))),
                e.let("dy", dbez(v("y0"), v("y1"), v("y2"), v("y3"), v("bu"))),
                e.let("ddx", ddbez(v("x0"), v("x1"), v("x2"), v("x3"), v("bu"))),
                e.let("ddy", ddbez(v("y0"), v("y1"), v("y2"), v("y3"), v("bu"))),
                e.let("g", k.add(k.mul(v("ex"), v("dx")), k.mul(v("ey"), v("dy")))),
                e.let(
                    "dg",
                    k.add(
                        k.add(k.mul(v("dx"), v("dx")), k.mul(v("dy"), v("dy"))),
                        k.add(k.mul(v("ex"), v("ddx")), k.mul(v("ey"), v("ddy"))),
                    ),
                ),
                k.if_(k.not_(k.gt(v("dg"), f(0))), k.brk("newton")),
                setv(
                    "bu",
                    M(
                        "m_clamp",
                        k.sub(v("bu"), k.div(v("g"), v("dg"))),
                        v("lo"),
                        v("hi"),
                    ),
                ),
            ),
            e.ret(k.call("near_opt_some", k.make("near_t", seg=v("bi"), u=v("bu")))),
        ),
    )
    # Splits the prepared segment `si` at `u`: a new node there, after node `si`, with the curve's channel values,
    # the time interpolated, the geometry and interpolations of node `si`; a Bézier segment keeps its curve (the two
    # pieces are de Casteljau's halves, so the handles of both ends change), any other gets tangent handles a sixth
    # of the segment long (used when it is made a Bézier). The caller prepares again.
    k.dep(
        x,
        "sp_split",
        ["sp", "segs", "si", "u"],
        ["spline_mut", "segs_ref", "t_i32", "t_f64"],
        "t_void",
        e.seq(
            e.let("pt", k.dcall("sp_point", v("segs"), v("si"), v("u"))),
            e.let("px", e.fld(v("pt"), "x")),
            e.let("py", e.fld(v("pt"), "y")),
            e.let("tx", e.fld(v("pt"), "tx")),
            e.let("ty", e.fld(v("pt"), "ty")),
            e.let("seglen", seg_l(v("segs"), v("si"), e.n(SUBDIV))),
            e.let("sj", k.add(v("si"), e.n(1))),
            e.let(
                "nt",
                M(
                    "m_lerp",
                    nat(v("sp"), "t", v("si")),
                    nat(v("sp"), "t", v("sj")),
                    v("u"),
                ),
            ),
            e.let("ng", nat(v("sp"), "geom", v("si"))),
            e.let("bez", k.eq(v("ng"), component.constant(e, k, "geom", "bezier"))),
            # the Bézier control points and de Casteljau's points at u (read before the insertion shifts the nodes)
            *[e.let("p0" + q, nat(v("sp"), q, v("si"))) for q in "xy"],
            *[e.let("p3" + q, nat(v("sp"), q, v("sj"))) for q in "xy"],
            *[
                e.let("p1" + q, k.add(v("p0" + q), nat(v("sp"), "ho" + q, v("si"))))
                for q in "xy"
            ],
            *[
                e.let("p2" + q, k.add(v("p3" + q), nat(v("sp"), "hi" + q, v("sj"))))
                for q in "xy"
            ],
            *[
                e.let("q1" + q, M("m_lerp", v("p0" + q), v("p1" + q), v("u")))
                for q in "xy"
            ],
            *[
                e.let("mm" + q, M("m_lerp", v("p1" + q), v("p2" + q), v("u")))
                for q in "xy"
            ],
            *[
                e.let("r2" + q, M("m_lerp", v("p2" + q), v("p3" + q), v("u")))
                for q in "xy"
            ],
            *[
                e.let("q2" + q, M("m_lerp", v("q1" + q), v("mm" + q), v("u")))
                for q in "xy"
            ],
            *[
                e.let("r1" + q, M("m_lerp", v("mm" + q), v("r2" + q), v("u")))
                for q in "xy"
            ],
            e.let("cvs", k.call("f64s_new", e.tup())),
            k.for_(
                "c",
                0,
                col(v("sp"), "nch"),
                "chvals",
                k.m(
                    v("cvs"),
                    "push",
                    k.dcall("sp_channel", v("sp"), v("si"), v("u"), v("c")),
                ),
            ),
            k.dcall("sp_insert", v("sp"), v("sj")),
            k.set(nat(v("sp"), "x", v("sj")), v("px")),
            k.set(nat(v("sp"), "y", v("sj")), v("py")),
            k.set(nat(v("sp"), "t", v("sj")), v("nt")),
            k.set(nat(v("sp"), "geom", v("sj")), v("ng")),
            k.for_(
                "c",
                0,
                col(v("sp"), "nch"),
                "chset",
                k.set(chan(v("sp"), v("sj"), v("c")), k.m(v("cvs"), "at", v("c"))),
                k.set(chani(v("sp"), v("sj"), v("c")), chani(v("sp"), v("si"), v("c"))),
            ),
            k.if_(
                v("bez"),
                *[
                    k.set(
                        nat(v("sp"), "ho" + q, v("si")), k.sub(v("q1" + q), v("p0" + q))
                    )
                    for q in "xy"
                ],
                *[
                    k.set(
                        nat(v("sp"), "hi" + q, v("sj")), k.sub(v("q2" + q), v("p" + q))
                    )
                    for q in "xy"
                ],
                *[
                    k.set(
                        nat(v("sp"), "ho" + q, v("sj")), k.sub(v("r1" + q), v("p" + q))
                    )
                    for q in "xy"
                ],
                *[
                    k.set(
                        nat(v("sp"), "hi" + q, k.add(v("sj"), e.n(1))),
                        k.sub(v("r2" + q), v("p3" + q)),
                    )
                    for q in "xy"
                ],
            ),
            k.if_(
                k.not_(v("bez")),
                k.set(
                    nat(v("sp"), "hix", v("sj")),
                    k.mul(v("tx"), k.div(v("seglen"), e.n(-6))),
                ),
                k.set(
                    nat(v("sp"), "hiy", v("sj")),
                    k.mul(v("ty"), k.div(v("seglen"), e.n(-6))),
                ),
                k.set(
                    nat(v("sp"), "hox", v("sj")),
                    k.mul(v("tx"), k.div(v("seglen"), e.n(6))),
                ),
                k.set(
                    nat(v("sp"), "hoy", v("sj")),
                    k.mul(v("ty"), k.div(v("seglen"), e.n(6))),
                ),
            ),
        ),
    )
    return library(e, x, TYPE_EXPORTS, EXPORTS)
