"""raster-brush.atz: a brush of bristles painting wet ink along sampled strokes, a job done in slices (wat target;
dependencies, typed with the ecosystem's libraries).

The brush is an owned record (`brush_t`, `brush_own`, `brush_raw`; `brush_make({...})` makes one, owned, from every
field): the f64 fields `radius` (mm, at full pressure), `bristle` (a bristle's tip radius, a fraction of the brush's),
`deposit` (the share of a bristle's ink a fully covered pixel takes per dab), `pickup` (the share of a pixel's wet
ink a bristle takes per dab), `reload` (how far a bristle's ink moves toward fresh ink per dab), `dry_from`, `dry_to`
(speeds, mm/s, over which the brush dries out, depositing less), `tilt` (how far tilt pushes the bristles, in radii),
and the i32 fields `bristles` (count, up to 1024) and `seed` (the bristles' layout).

A job is an owned record (`job_t`, `job_own`; `job_mut` its mutable borrow type, which the `br_*` take):
`br_new(color, brush, stops)` makes one (owned) in the color model `color` (raster-color.atz, owned: the job takes
it) with the brush `brush` and the ink colors of the gradient `stops` (an `rgbs_t`, raster-color.atz's
`rc_gradient`), both borrowed and copied: the job holds its own brush and stops, so it refers to nothing of the
caller's. `br_stroke(job, dabs)` adds a stroke: a `dabs` vec (owned: the job takes it) of `dab_t` records, one per
dab, spaced `br_spacing(brush, mmpp)` apart: the position (mm), the direction (a unit vector), the pressure (0..1),
the speed (mm/ms), the tilts (degrees) and the time (ms); the caller maps its channels to them. `br_reach(brush)` is
how far (mm) a dab paints around its position. `br_start(job)` lays the bristles out and loads them with the
gradient's first color; then `br_step(job, img, dabs)` paints up to `dabs` dabs on the image `img` (raster-tiles.atz,
borrowed for the call) and is the number painted (fewer than asked: every stroke is painted). The run position of a
dab is the time painted before it over the strokes' total time (each stroke's own span, gaps not counted).
"""

from .component import imports, record, use, vec
from ..eco_mb import p
from .raster_tiles import TILE
from . import component, editor_types, raster_color, raster_tiles
from ..wasm import math_wasm, random_wasm
from ..wasm.kit import Kit, library

FILE = "raster-brush.atz"

BRUSH_FIELDS = [
    "radius",
    "bristles",
    "bristle",
    "deposit",
    "pickup",
    "reload",
    "dry_from",
    "dry_to",
    "tilt",
    "seed",
]
# The brush's integer fields (the rest are f64).
BRUSH_INTS = ["bristles", "seed"]
# A dab's fields (see the module's documentation).
DAB_FIELDS = ["x", "y", "dx", "dy", "pressure", "speed", "tilt_x", "tilt_y", "t"]
# A bristle: its offset in the brush (`ox`, `oy`: the unit disk), its length (0.5..1, the longer touch first) and
# the ink it holds.
BRISTLE_FIELDS = [("ox", "t_f64"), ("oy", "t_f64"), ("len", "t_f64"), ("ink", "ink_t")]
# The brush's shape under pressure `pr` (0..1): the contact radius is RADIUS_REST + RADIUS_PRESS * pr of the brush's
# radius; a bristle's tip is TIP_REST + TIP_PRESS * pr of its radius; a bristle of length `len` (0.5..1) touches when
# `len` >= 1 - TOUCH * pr; bristles are flattened along the stroke by ALONG and leaned by the tilt in proportion to
# LEAN - `len`; the dryness from the speed is at most DRY_MAX.
RADIUS_REST, RADIUS_PRESS = 0.3, 0.7
TIP_REST, TIP_PRESS = 0.6, 0.6
TOUCH = 1.2
ALONG = 0.6
LEAN = 1.5
DRY_MAX = 0.85

TYPE_EXPORTS = [
    "brush_t",
    "brush_own",
    "brush_raw",
    "job_t",
    "job_own",
    "job_raw",
    "job_mut",
    "dab_t",
] + ["dabs_" + f for f in ["t", "own", "raw", "ref", "mut"]]
EXPORTS = [
    "brush_make",
    "dabs_new",
    "br_new",
    "br_stroke",
    "br_start",
    "br_step",
    "br_reach",
    "br_spacing",
]


def module(e):
    k = Kit(e)
    x = []
    k.bind(x)
    imports(
        e,
        x,
        ("record", component.RECORD_FILE),
        ("random", random_wasm.FILE),
        ("vec", "vec-wasm.atz"),
        ("types", editor_types.FILE),
        ("color", raster_color.FILE),
        ("tiles", raster_tiles.FILE),
        ("math", math_wasm.FILE),
    )
    use(e, x, "types", editor_types.EXPORTS)
    use(e, x, "color", ["ink_t", "rgb_t", "color_t", "rgbs_t", "rgbs_new", "rgbs_ref"])
    use(e, x, "tiles", ["img_mut"])
    record(
        e,
        x,
        "brush",
        [(f, "t_i32" if f in BRUSH_INTS else "t_f64") for f in BRUSH_FIELDS],
    )
    x.append(
        e.let(
            "dab_t",
            e.call(
                e.fld(e.v("wasm"), "record"),
                e.rec(*[p(f, e.v("t_f64")) for f in DAB_FIELDS]),
            ),
        )
    )
    vec(e, x, "dabs", "dab_t")
    record(e, x, "bristle", BRISTLE_FIELDS)
    vec(e, x, "bristles", "bristle_t")
    vec(e, x, "strokes", "dabs_t")
    record(
        e,
        x,
        "job",
        [
            ("color", "color_t"),
            ("brush", "brush_t"),
            ("stops", "rgbs_t"),
            ("strokes", "strokes_t"),
            ("bristles", "bristles_t"),
            ("si", "t_i32"),
            ("ki", "t_i32"),
            ("fresh", "ink_t"),
            ("total", "t_f64"),
            ("before", "t_f64"),
        ],
    )
    v = e.v
    f = k.f64

    def M(fn, *args):
        return k.lib("math", fn, *args)

    def C(fn, *args):
        return k.lib("color", fn, *args)

    def T(fn, *args):
        return k.lib("tiles", fn, *args)

    def j(name):
        return e.fld(v("job"), name)

    def b(name):
        return e.fld(j("brush"), name)

    def setv(name, val):
        return e.mb.set(v(name), val)

    def at(vec_, name, i):
        """The place of the field `name` of element `i` of the vec `vec_` (samples)."""
        return e.fld(k.m(vec_, "at", i), name)

    def fld(tup, i):
        return e.mb.field(tup, e.n(i))

    def ink(c0, c1, c2, amount):
        return e.mb.as_(
            e.rec(p("c0", c0), p("c1", c1), p("c2", c2), p("amount", amount)),
            k.lo("ink_t"),
        )

    def inkf(val, c):
        """Channel `c` (0..2) of the ink `val`, or its amount (3)."""
        return e.fld(val, "amount" if c == 3 else "c%d" % c)

    # The brush's reach around a dab (mm): the contact radius at full pressure, the bristles' lean, and a margin.
    k.dep(
        x,
        "br_reach",
        ["brush"],
        ["brush_ref"],
        "t_f64",
        e.ret(
            k.add(
                k.mul(
                    e.fld(v("brush"), "radius"),
                    k.add(e.n(1.5), e.fld(v("brush"), "tilt")),
                ),
                e.n(2),
            )
        ),
    )
    # The spacing of dabs along a stroke (mm) at `mmpp` mm per pixel: a fraction of a bristle, half a pixel at least.
    k.dep(
        x,
        "br_spacing",
        ["brush", "mmpp"],
        ["brush_ref", "t_f64"],
        "t_f64",
        e.ret(
            k.fmax(
                k.mul(
                    k.mul(e.fld(v("brush"), "radius"), e.fld(v("brush"), "bristle")),
                    e.n(0.35),
                ),
                k.mul(v("mmpp"), e.n(0.5)),
            )
        ),
    )
    k.dep(
        x,
        "br_new",
        ["color", "brush", "stops"],
        ["color_t", "brush_ref", "rgbs_ref"],
        "job_t",
        e.seq(
            e.let("stops_copy", k.call("rgbs_new", e.tup())),
            k.m(v("stops_copy"), "extend", k.m(v("stops"), "slice", e.tup())),
            e.ret(
                k.call(
                    "job_make",
                    e.rec(
                        p("color", k.m(v("color"), "move", e.tup())),
                        p(
                            "brush",
                            k.call(
                                "brush_make",
                                e.rec(
                                    *[p(f, e.fld(v("brush"), f)) for f in BRUSH_FIELDS]
                                ),
                            ),
                        ),
                        p("stops", k.m(v("stops_copy"), "move", e.tup())),
                        p("strokes", k.call("strokes_new", e.tup())),
                        p("bristles", k.call("bristles_new", e.tup())),
                        p("si", k.i32(0)),
                        p("ki", k.i32(0)),
                        p("fresh", ink(f(0), f(0), f(0), f(0))),
                        p("total", f(0)),
                        p("before", f(0)),
                    ),
                )
            ),
        ),
    )
    k.dep(
        x,
        "br_stroke",
        ["job", "dabs"],
        ["job_mut", "dabs_t"],
        "t_void",
        e.seq(
            e.let("n", e.mb.as_(e.fld(v("dabs"), "len"), k.lo("t_i32"))),
            k.if_(
                k.gt(v("n"), e.n(1)),
                k.set(
                    j("total"),
                    k.add(
                        j("total"),
                        k.sub(
                            at(v("dabs"), "t", k.sub(v("n"), e.n(1))),
                            at(v("dabs"), "t", e.n(0)),
                        ),
                    ),
                ),
            ),
            k.m(j("strokes"), "push", k.m(v("dabs"), "move", e.tup())),
        ),
    )

    # The fresh ink at run position `t` (0..1) into the job's `fresh`.
    k.dep(
        x,
        "br_fresh",
        ["job", "t"],
        ["job_mut", "t_f64"],
        "t_void",
        e.seq(
            e.let("rgb", C("rc_gradient", j("stops"), v("t"))),
            k.set(j("fresh"), k.m(j("color"), "ink", v("rgb"))),
        ),
    )

    def rand():
        """The next value of the layout's generator in [0, 1) (random-wasm.atz over the i32 `state`)."""
        return e.seq(
            setv("state", k.lib("random", "r_next", v("state"))),
            e.ret(k.lib("random", "r_unit", v("state"))),
        )

    k.dep(
        x,
        "br_start",
        ["job"],
        ["job_mut"],
        "t_void",
        e.seq(
            k.set(j("si"), e.n(0)),
            k.set(j("ki"), e.n(0)),
            k.set(j("before"), f(0)),
            k.dcall("br_fresh", v("job"), f(0)),
            e.let("brs", k.mut(j("bristles"), "bristles")),
            k.m(v("brs"), "clear", e.tup()),
            e.let("state", b("seed")),
            e.let(
                "count",
                k.ifelse(
                    k.lt(b("bristles"), e.n(1)),
                    k.i32(1),
                    k.ifelse(
                        k.gt(b("bristles"), e.n(1024)), k.i32(1024), b("bristles")
                    ),
                ),
            ),
            k.for_(
                "i",
                0,
                v("count"),
                "lay",
                # a point of the unit disk, by rejection
                e.let("ux", f(0)),
                e.let("uy", f(0)),
                k.loop(
                    "disk",
                    setv("ux", k.sub(k.mul(rand(), e.n(2)), e.n(1))),
                    setv("uy", k.sub(k.mul(rand(), e.n(2)), e.n(1))),
                    k.if_(
                        k.le(
                            k.add(k.mul(v("ux"), v("ux")), k.mul(v("uy"), v("uy"))),
                            e.n(1),
                        ),
                        k.brk("disk"),
                    ),
                ),
                k.m(
                    v("brs"),
                    "push",
                    k.call(
                        "bristle_make",
                        e.rec(
                            p("ox", v("ux")),
                            p("oy", v("uy")),
                            p("len", k.add(e.n(0.5), k.mul(e.n(0.5), rand()))),
                            p("ink", j("fresh")),
                        ),
                    ),
                ),
            ),
        ),
    )
    # One dab of every bristle on `img`: `dab` of a stroke whose first time is `t0`.
    k.dep(
        x,
        "br_dab",
        ["job", "img", "dab", "t0"],
        ["job_mut", "img_mut", "dab_t", "t_f64"],
        "t_void",
        e.seq(
            e.let("mmpp", e.fld(v("img"), "mmpp")),
            e.let("w", e.fld(v("img"), "w")),
            e.let("h", e.fld(v("img"), "h")),
            e.let("pr", M("m_clamp", e.fld(v("dab"), "pressure"), f(0), f(1))),
            e.let("speed", e.fld(v("dab"), "speed")),
            e.let("tlx", k.div(e.fld(v("dab"), "tilt_x"), e.n(90))),
            e.let("tly", k.div(e.fld(v("dab"), "tilt_y"), e.n(90))),
            e.let(
                "dry",
                M(
                    "m_clamp",
                    k.div(
                        k.sub(v("speed"), b("dry_from")),
                        k.fmax(k.sub(b("dry_to"), b("dry_from")), e.n(1e-6)),
                    ),
                    f(0),
                    f(DRY_MAX),
                ),
            ),
            # the run position and the fresh ink there
            e.let(
                "run",
                k.ifelse(
                    k.gt(j("total"), e.n(0)),
                    k.div(
                        k.add(j("before"), k.sub(e.fld(v("dab"), "t"), v("t0"))),
                        j("total"),
                    ),
                    f(0),
                ),
            ),
            k.dcall("br_fresh", v("job"), v("run")),
            # the brush in pixels: its contact radius grows with pressure
            e.let(
                "rad",
                k.div(
                    k.mul(
                        b("radius"),
                        k.add(e.n(RADIUS_REST), k.mul(e.n(RADIUS_PRESS), v("pr"))),
                    ),
                    v("mmpp"),
                ),
            ),
            e.let(
                "cx",
                k.div(k.sub(e.fld(v("dab"), "x"), e.fld(v("img"), "x0")), v("mmpp")),
            ),
            e.let(
                "cy",
                k.div(k.sub(e.fld(v("dab"), "y"), e.fld(v("img"), "y0")), v("mmpp")),
            ),
            e.let("ax", e.fld(v("dab"), "dx")),
            e.let("ay", e.fld(v("dab"), "dy")),
            e.let(
                "rb",
                k.fmax(
                    k.mul(
                        k.mul(b("bristle"), v("rad")),
                        k.add(e.n(TIP_REST), k.mul(e.n(TIP_PRESS), v("pr"))),
                    ),
                    e.n(0.5),
                ),
            ),
            e.let("brs", k.mut(j("bristles"), "bristles")),
            k.for_(
                "q",
                0,
                e.fld(v("brs"), "len"),
                "bristles",
                e.let("br", k.mut(k.m(v("brs"), "at", v("q")), "bristle")),
                # the longer bristles touch first; more touch as the brush is pressed
                k.if_(
                    k.lt(
                        e.fld(v("br"), "len"), k.sub(e.n(1), k.mul(v("pr"), e.n(TOUCH)))
                    ),
                    k.cont("bristles"),
                ),
                # flattened along the stroke, pushed by the tilt (the shorter bristles more)
                e.let("along", k.mul(e.fld(v("br"), "ox"), e.n(ALONG))),
                e.let("across", e.fld(v("br"), "oy")),
                e.let(
                    "lean",
                    k.mul(
                        k.mul(b("tilt"), v("rad")),
                        k.sub(e.n(LEAN), e.fld(v("br"), "len")),
                    ),
                ),
                e.let(
                    "bx",
                    k.add(
                        k.add(
                            v("cx"),
                            k.mul(
                                k.sub(
                                    k.mul(v("along"), v("ax")),
                                    k.mul(v("across"), v("ay")),
                                ),
                                v("rad"),
                            ),
                        ),
                        k.mul(v("tlx"), v("lean")),
                    ),
                ),
                e.let(
                    "by",
                    k.add(
                        k.add(
                            v("cy"),
                            k.mul(
                                k.add(
                                    k.mul(v("along"), v("ay")),
                                    k.mul(v("across"), v("ax")),
                                ),
                                v("rad"),
                            ),
                        ),
                        k.mul(v("tly"), v("lean")),
                    ),
                ),
                e.let(
                    "x0",
                    k.trunc(
                        k.fmax(k.floor(k.sub(v("bx"), k.add(v("rb"), e.n(1)))), e.n(0))
                    ),
                ),
                e.let(
                    "y0",
                    k.trunc(
                        k.fmax(k.floor(k.sub(v("by"), k.add(v("rb"), e.n(1)))), e.n(0))
                    ),
                ),
                e.let(
                    "x1",
                    k.trunc(
                        k.fmin(
                            k.ceil(k.add(v("bx"), k.add(v("rb"), e.n(1)))),
                            k.to_f64(k.sub(v("w"), e.n(1))),
                        )
                    ),
                ),
                e.let(
                    "y1",
                    k.trunc(
                        k.fmin(
                            k.ceil(k.add(v("by"), k.add(v("rb"), e.n(1)))),
                            k.to_f64(k.sub(v("h"), e.n(1))),
                        )
                    ),
                ),
                k.if_(
                    k.or_(k.gt(v("x0"), v("x1")), k.gt(v("y0"), v("y1"))),
                    k.cont("bristles"),
                ),
                # the bristle's ink, a tuple updated through the dab
                e.let("res", e.fld(v("br"), "ink")),
                # the bristle's box tile by tile: each tile's pixels are borrowed once, and a pixel's offset in them
                # is computed in place (raster-tiles' `rt_local` per pixel would look the tile up again)
                k.for_(
                    "ty",
                    k.div(v("y0"), e.n(TILE)),
                    k.add(k.div(v("y1"), e.n(TILE)), e.n(1)),
                    "trows",
                    e.let("ty0", k.mul(v("ty"), e.n(TILE))),
                    e.let("ry0", k.ifelse(k.gt(v("y0"), v("ty0")), v("y0"), v("ty0"))),
                    e.let(
                        "ry1",
                        k.ifelse(
                            k.lt(v("y1"), k.add(v("ty0"), e.n(TILE - 1))),
                            v("y1"),
                            k.add(v("ty0"), e.n(TILE - 1)),
                        ),
                    ),
                    k.for_(
                        "tx",
                        k.div(v("x0"), e.n(TILE)),
                        k.add(k.div(v("x1"), e.n(TILE)), e.n(1)),
                        "tcols",
                        e.let("tx0", k.mul(v("tx"), e.n(TILE))),
                        e.let(
                            "rx0", k.ifelse(k.gt(v("x0"), v("tx0")), v("x0"), v("tx0"))
                        ),
                        e.let(
                            "rx1",
                            k.ifelse(
                                k.lt(v("x1"), k.add(v("tx0"), e.n(TILE - 1))),
                                v("x1"),
                                k.add(v("tx0"), e.n(TILE - 1)),
                            ),
                        ),
                        e.let(
                            "ti", k.add(k.mul(v("ty"), e.fld(v("img"), "tx")), v("tx"))
                        ),
                        e.let("tw", T("rt_tile_w", v("img"), v("ti"))),
                        e.let("data", T("rt_data", v("img"), v("ti"))),
                        k.for_(
                            "py",
                            v("ry0"),
                            k.add(v("ry1"), e.n(1)),
                            "rows",
                            k.for_(
                                "px",
                                v("rx0"),
                                k.add(v("rx1"), e.n(1)),
                                "cols",
                                e.let(
                                    "dist",
                                    M(
                                        "m_hypot",
                                        k.sub(
                                            k.add(k.to_f64(v("px")), e.n(0.5)), v("bx")
                                        ),
                                        k.sub(
                                            k.add(k.to_f64(v("py")), e.n(0.5)), v("by")
                                        ),
                                    ),
                                ),
                                e.let(
                                    "cov",
                                    M(
                                        "m_clamp",
                                        k.sub(k.add(v("rb"), e.n(0.5)), v("dist")),
                                        f(0),
                                        f(1),
                                    ),
                                ),
                                k.if_(k.le(v("cov"), e.n(0)), k.cont("cols")),
                                e.let(
                                    "pa",
                                    k.mul(
                                        k.add(
                                            k.mul(k.sub(v("py"), v("ty0")), v("tw")),
                                            k.sub(v("px"), v("tx0")),
                                        ),
                                        e.n(4),
                                    ),
                                ),
                                # the bristle takes up some of the wet ink there, then lays some of its own
                                setv(
                                    "res",
                                    k.m(
                                        j("color"),
                                        "take",
                                        e.tup(
                                            v("data"),
                                            v("pa"),
                                            k.mul(b("pickup"), v("cov")),
                                            v("res"),
                                        ),
                                    ),
                                ),
                                e.let("have", inkf(v("res"), 3)),
                                e.let(
                                    "amount",
                                    k.fmin(
                                        k.mul(
                                            k.mul(
                                                k.mul(b("deposit"), v("cov")),
                                                k.sub(e.n(1), v("dry")),
                                            ),
                                            v("have"),
                                        ),
                                        v("have"),
                                    ),
                                ),
                                k.m(
                                    j("color"),
                                    "deposit",
                                    e.tup(v("data"), v("pa"), v("res"), v("amount")),
                                ),
                                k.if_(
                                    k.gt(v("have"), e.n(1e-12)),
                                    e.let(
                                        "keepf",
                                        k.sub(e.n(1), k.div(v("amount"), v("have"))),
                                    ),
                                    setv(
                                        "res",
                                        ink(
                                            *[
                                                k.mul(inkf(v("res"), c), v("keepf"))
                                                for c in range(4)
                                            ]
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                T("rt_mark", v("img"), v("x0"), v("y0"), v("x1"), v("y1")),
                # the bristle soaks up fresh ink
                setv("res", C("rc_mix", v("res"), j("fresh"), b("reload"))),
                k.set(e.fld(v("br"), "ink"), v("res")),
            ),
        ),
    )
    k.dep(
        x,
        "br_step",
        ["job", "img", "dabs"],
        ["job_mut", "img_mut", "t_i32"],
        "t_i32",
        e.seq(
            e.let("left", v("dabs")),
            e.let("strokes", k.mut(j("strokes"), "strokes")),
            k.loop(
                "work",
                k.if_(
                    k.ge(j("si"), e.fld(v("strokes"), "len")),
                    k.ret(k.sub(v("dabs"), v("left"))),
                ),
                k.if_(k.le(v("left"), e.n(0)), k.ret(k.sub(v("dabs"), v("left")))),
                e.let("dabs", k.mut(k.m(v("strokes"), "at", j("si")), "dabs")),
                e.let("n", e.mb.as_(e.fld(v("dabs"), "len"), k.lo("t_i32"))),
                k.if_(
                    k.ge(j("ki"), v("n")),
                    # the stroke is done: its time counts toward the run
                    k.if_(
                        k.gt(v("n"), e.n(1)),
                        k.set(
                            j("before"),
                            k.add(
                                j("before"),
                                k.sub(
                                    at(v("dabs"), "t", k.sub(v("n"), e.n(1))),
                                    at(v("dabs"), "t", e.n(0)),
                                ),
                            ),
                        ),
                    ),
                    k.set(j("si"), k.add(j("si"), e.n(1))),
                    k.set(j("ki"), e.n(0)),
                    k.cont("work"),
                ),
                k.dcall(
                    "br_dab",
                    v("job"),
                    v("img"),
                    k.m(v("dabs"), "at", j("ki")),
                    at(v("dabs"), "t", e.n(0)),
                ),
                k.set(j("ki"), k.add(j("ki"), e.n(1))),
                setv("left", k.sub(v("left"), e.n(1))),
            ),
            e.ret(k.sub(v("dabs"), v("left"))),
        ),
    )
    return library(e, x, TYPE_EXPORTS, EXPORTS)
