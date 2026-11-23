"""raster-brush.atz: a brush of bristles painting wet ink along sampled strokes, a job done in slices (llvm target;
dependencies, typed with the ecosystem's libraries).

The brush is an owned record (`brush_t`; `brush_make({...})` makes one, owned, from every
field): the f64 fields `radius` (mm, at full pressure), `bristle` (a bristle's tip radius, a fraction of the brush's),
`deposit` (the share of a bristle's ink a fully covered pixel takes per dab), `pickup` (the share of a pixel's wet
ink a bristle takes per dab), `reload` (how far a bristle's ink moves toward fresh ink per dab), `dry_from`, `dry_to`
(speeds, mm/s, over which the brush dries out, depositing less), `tilt` (how far tilt pushes the bristles, in radii),
and the i32 fields `bristles` (count, up to 1024) and `seed` (the bristles' layout).

A job is an owned record (`job_t`; `job_mut` its mutable borrow type, which the `br_*` take):
`br_new(color, brush, stops)` makes one (owned) in the color model `color` (raster-color.atz, owned: the job takes
it) with the brush `brush` and the ink colors of the gradient `stops` (an `rgbs_t`, raster-color.atz's
`rc_gradient`), both borrowed and copied: the job holds its own brush and stops, so it refers to nothing of the
caller's. `br_stroke(job, dabs)` adds a stroke: a `dabs` vec (owned: the job takes it) of `dab_t` records, one per
dab, spaced `br_spacing(brush, mmpp)` apart: the position (mm), the direction (a unit vector), the pressure (0..1),
the speed (mm/ms), the tilts (degrees) and the time (ms); the caller maps its channels to them. `br_reach(brush)` is
how far (mm) a dab paints around its position. `br_start(job)` lays the bristles out and loads them with the
gradient's first color; then `br_step(job, img, dabs)` paints up to `dabs` dabs on the image `img` (raster-tiles.atz,
borrowed for the call) and is the number painted (fewer than asked: every stroke is painted; both `usize`). The run
position of a dab is the time painted before it over the strokes' total time (each stroke's own span, gaps not counted).
"""

from .component import imports, record, use, vec
from ..eco_mb import entry
from .raster_tiles import TILE, to_index
from . import component, editor_types, raster_color, raster_tiles
from ..numeric import math_llvm, random
from ..llvm.kit import Kit, library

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
    "job_t",
    "job_mut",
    "dab_t",
] + ["dabs_" + f for f in ["t", "ref", "mut"]]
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


def module(builder):
    k = Kit(builder)
    x = []
    k.bind(x)
    imports(
        builder,
        x,
        ("record", component.RECORD_FILE),
        ("random", random.FILE),
        ("libc", "libc-core.atz"),
        ("vec", "vec-llvm.atz"),
        ("types", editor_types.FILE),
        ("color", raster_color.FILE),
        ("tiles", raster_tiles.FILE),
        ("math", math_llvm.FILE),
    )
    use(builder, x, "types", editor_types.EXPORTS)
    use(builder, x, "color", ["ink_t", "rgb_t", "color_t", "rgbs_t", "rgbs_new", "rgbs_ref"])
    use(builder, x, "tiles", ["img_mut"])
    record(
        builder,
        x,
        "brush",
        [(f, "t_i32" if f in BRUSH_INTS else "t_f64") for f in BRUSH_FIELDS],
    )
    x.append(
        builder.let(
            "dab_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(f, builder.use("t_f64")) for f in DAB_FIELDS]),
            ),
        )
    )
    vec(builder, x, "dabs", "dab_t")
    record(builder, x, "bristle", BRISTLE_FIELDS)
    vec(builder, x, "bristles", "bristle_t")
    vec(builder, x, "strokes", "dabs_t")
    record(
        builder,
        x,
        "job",
        [
            ("color", "color_t"),
            ("brush", "brush_t"),
            ("stops", "rgbs_t"),
            ("strokes", "strokes_t"),
            ("bristles", "bristles_t"),
            ("si", "t_usize"),
            ("ki", "t_usize"),
            ("fresh", "ink_t"),
            ("total", "t_f64"),
            ("before", "t_f64"),
        ],
    )
    v = builder.use
    f = k.f64

    def M(fn, *args):
        return k.lib("math", fn, *args)

    def C(fn, *args):
        return k.lib("color", fn, *args)

    def T(fn, *args):
        return k.lib("tiles", fn, *args)

    def j(name):
        return builder.field(v("job"), name)

    def b(name):
        return builder.field(j("brush"), name)

    def setv(name, val):
        return builder.module_builder.set(v(name), val)

    def at(vec_, name, i):
        """The place of the field `name` of element `i` of the vec `vec_` (samples)."""
        return builder.field(k.m(vec_, "at", i), name)

    def cur_dabs():
        """The dabs of the job's current stroke (`si`)."""
        return k.m(j("strokes"), "at", j("si"))

    def fld(tup, i):
        return builder.module_builder.field(tup, builder.number(i))

    def ink(c0, c1, c2, amount):
        return builder.module_builder.as_(
            builder.record(entry("c0", c0), entry("c1", c1), entry("c2", c2), entry("amount", amount)),
            k.lo("ink_t"),
        )

    def inkf(val, c):
        """Channel `c` (0..2) of the ink `val`, or its amount (3)."""
        return builder.field(val, "amount" if c == 3 else "c%d" % c)

    # The brush's reach around a dab (mm): the contact radius at full pressure, the bristles' lean, and a margin.
    k.dep(
        x,
        "br_reach",
        ["brush"],
        ["brush_ref"],
        "t_f64",
        builder.return_(
            k.add(
                k.mul(
                    builder.field(v("brush"), "radius"),
                    k.add(builder.number(1.5), builder.field(v("brush"), "tilt")),
                ),
                builder.number(2),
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
        builder.return_(
            k.fmax(
                k.mul(
                    k.mul(builder.field(v("brush"), "radius"), builder.field(v("brush"), "bristle")),
                    builder.number(0.35),
                ),
                k.mul(v("mmpp"), builder.number(0.5)),
            )
        ),
    )
    k.dep(
        x,
        "br_new",
        ["color", "brush", "stops"],
        ["color_t", "brush_ref", "rgbs_ref"],
        "job_t",
        builder.sequence(
            builder.let("stops_copy", k.call("rgbs_new", builder.tuple())),
            k.m(v("stops_copy"), "extend", k.m(v("stops"), "slice", builder.tuple())),
            builder.return_(
                k.call(
                    "job_make",
                    builder.record(
                        entry("color", k.m(v("color"), "move", builder.tuple())),
                        entry(
                            "brush",
                            k.call(
                                "brush_make",
                                builder.record(*[entry(f, builder.field(v("brush"), f)) for f in BRUSH_FIELDS]),
                            ),
                        ),
                        entry("stops", k.m(v("stops_copy"), "move", builder.tuple())),
                        entry("strokes", k.call("strokes_new", builder.tuple())),
                        entry("bristles", k.call("bristles_new", builder.tuple())),
                        entry("si", k.num(0, "t_usize")),
                        entry("ki", k.num(0, "t_usize")),
                        entry("fresh", ink(f(0), f(0), f(0), f(0))),
                        entry("total", f(0)),
                        entry("before", f(0)),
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
        builder.sequence(
            builder.let("n", k.num(builder.field(v("dabs"), "len"), "t_usize")),
            k.if_(
                k.gt(v("n"), builder.number(1)),
                k.set(
                    j("total"),
                    k.add(
                        j("total"),
                        k.sub(
                            at(v("dabs"), "t", k.sub(v("n"), builder.number(1))),
                            at(v("dabs"), "t", builder.number(0)),
                        ),
                    ),
                ),
            ),
            k.m(j("strokes"), "push", k.m(v("dabs"), "move", builder.tuple())),
        ),
    )

    # The fresh ink at run position `t` (0..1) into the job's `fresh`.
    k.dep(
        x,
        "br_fresh",
        ["job", "t"],
        ["job_mut", "t_f64"],
        "t_void",
        builder.sequence(
            builder.let("rgb", C("rc_gradient", j("stops"), v("t"))),
            k.set(j("fresh"), k.m(j("color"), "ink", v("rgb"))),
        ),
    )

    def rand():
        """The next value of the layout's generator in [0, 1) (random-llvm.atz over the i32 `state`)."""
        return builder.sequence(
            setv("state", k.lib("random", "r_next", v("state"))),
            builder.return_(k.lib("random", "r_unit", v("state"))),
        )

    k.dep(
        x,
        "br_start",
        ["job"],
        ["job_mut"],
        "t_void",
        builder.sequence(
            k.set(j("si"), builder.number(0)),
            k.set(j("ki"), builder.number(0)),
            k.set(j("before"), f(0)),
            k.call("br_fresh", v("job"), f(0)),
            builder.let("brs", k.mut(j("bristles"), "bristles")),
            k.m(v("brs"), "clear", builder.tuple()),
            builder.let("state", b("seed")),
            builder.let(
                "count",
                k.if_else(
                    k.lt(b("bristles"), builder.number(1)),
                    k.i32(1),
                    k.if_else(k.gt(b("bristles"), builder.number(1024)), k.i32(1024), b("bristles")),
                ),
            ),
            k.for_(
                "i",
                0,
                v("count"),
                "lay",
                # a point of the unit disk, by rejection
                builder.let("ux", f(0)),
                builder.let("uy", f(0)),
                k.loop(
                    "disk",
                    setv("ux", k.sub(k.mul(rand(), builder.number(2)), builder.number(1))),
                    setv("uy", k.sub(k.mul(rand(), builder.number(2)), builder.number(1))),
                    k.if_(
                        k.le(
                            k.add(k.mul(v("ux"), v("ux")), k.mul(v("uy"), v("uy"))),
                            builder.number(1),
                        ),
                        k.brk("disk"),
                    ),
                ),
                k.m(
                    v("brs"),
                    "push",
                    k.call(
                        "bristle_make",
                        builder.record(
                            entry("ox", v("ux")),
                            entry("oy", v("uy")),
                            entry("len", k.add(builder.number(0.5), k.mul(builder.number(0.5), rand()))),
                            entry("ink", j("fresh")),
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
        builder.sequence(
            builder.let("mmpp", builder.field(v("img"), "mmpp")),
            builder.let("w", builder.field(v("img"), "w")),
            builder.let("h", builder.field(v("img"), "h")),
            builder.let("pr", M("m_clamp", builder.field(v("dab"), "pressure"), f(0), f(1))),
            builder.let("speed", builder.field(v("dab"), "speed")),
            builder.let("tlx", k.div(builder.field(v("dab"), "tilt_x"), builder.number(90))),
            builder.let("tly", k.div(builder.field(v("dab"), "tilt_y"), builder.number(90))),
            builder.let(
                "dry",
                M(
                    "m_clamp",
                    k.div(
                        k.sub(v("speed"), b("dry_from")),
                        k.fmax(k.sub(b("dry_to"), b("dry_from")), builder.number(1e-6)),
                    ),
                    f(0),
                    f(DRY_MAX),
                ),
            ),
            # the run position and the fresh ink there
            builder.let(
                "run",
                k.if_else(
                    k.gt(j("total"), builder.number(0)),
                    k.div(
                        k.add(j("before"), k.sub(builder.field(v("dab"), "t"), v("t0"))),
                        j("total"),
                    ),
                    f(0),
                ),
            ),
            k.call("br_fresh", v("job"), v("run")),
            # the brush in pixels: its contact radius grows with pressure
            builder.let(
                "rad",
                k.div(
                    k.mul(
                        b("radius"),
                        k.add(builder.number(RADIUS_REST), k.mul(builder.number(RADIUS_PRESS), v("pr"))),
                    ),
                    v("mmpp"),
                ),
            ),
            builder.let(
                "cx",
                k.div(k.sub(builder.field(v("dab"), "x"), builder.field(v("img"), "x0")), v("mmpp")),
            ),
            builder.let(
                "cy",
                k.div(k.sub(builder.field(v("dab"), "y"), builder.field(v("img"), "y0")), v("mmpp")),
            ),
            builder.let("ax", builder.field(v("dab"), "dx")),
            builder.let("ay", builder.field(v("dab"), "dy")),
            builder.let(
                "rb",
                k.fmax(
                    k.mul(
                        k.mul(b("bristle"), v("rad")),
                        k.add(builder.number(TIP_REST), k.mul(builder.number(TIP_PRESS), v("pr"))),
                    ),
                    builder.number(0.5),
                ),
            ),
            builder.let("brs", k.mut(j("bristles"), "bristles")),
            k.for_(
                "q",
                k.num(0, "t_usize"),
                builder.field(v("brs"), "len"),
                "bristles",
                builder.let("br", k.mut(k.m(v("brs"), "at", v("q")), "bristle")),
                # the longer bristles touch first; more touch as the brush is pressed
                k.if_(
                    k.lt(
                        builder.field(v("br"), "len"), k.sub(builder.number(1), k.mul(v("pr"), builder.number(TOUCH)))
                    ),
                    k.cont("bristles"),
                ),
                # flattened along the stroke, pushed by the tilt (the shorter bristles more)
                builder.let("along", k.mul(builder.field(v("br"), "ox"), builder.number(ALONG))),
                builder.let("across", builder.field(v("br"), "oy")),
                builder.let(
                    "lean",
                    k.mul(
                        k.mul(b("tilt"), v("rad")),
                        k.sub(builder.number(LEAN), builder.field(v("br"), "len")),
                    ),
                ),
                builder.let(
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
                builder.let(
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
                builder.let(
                    "x0",
                    k.trunc(k.fmax(k.floor(k.sub(v("bx"), k.add(v("rb"), builder.number(1)))), builder.number(0))),
                ),
                builder.let(
                    "y0",
                    k.trunc(k.fmax(k.floor(k.sub(v("by"), k.add(v("rb"), builder.number(1)))), builder.number(0))),
                ),
                builder.let(
                    "x1",
                    k.trunc(
                        k.fmin(
                            k.ceil(k.add(v("bx"), k.add(v("rb"), builder.number(1)))),
                            k.to_f64(k.sub(v("w"), builder.number(1))),
                        )
                    ),
                ),
                builder.let(
                    "y1",
                    k.trunc(
                        k.fmin(
                            k.ceil(k.add(v("by"), k.add(v("rb"), builder.number(1)))),
                            k.to_f64(k.sub(v("h"), builder.number(1))),
                        )
                    ),
                ),
                k.if_(
                    k.or_(k.gt(v("x0"), v("x1")), k.gt(v("y0"), v("y1"))),
                    k.cont("bristles"),
                ),
                # the bristle's ink, a tuple updated through the dab
                builder.let("res", builder.field(v("br"), "ink")),
                # the bristle's box tile by tile: each tile's pixels are borrowed once, and a pixel's offset in them
                # is computed in place (raster-tiles' `rt_local` per pixel would look the tile up again)
                k.for_(
                    "ty",
                    k.div(v("y0"), builder.number(TILE)),
                    k.add(k.div(v("y1"), builder.number(TILE)), builder.number(1)),
                    "trows",
                    builder.let("ty0", k.mul(v("ty"), builder.number(TILE))),
                    builder.let("ry0", k.if_else(k.gt(v("y0"), v("ty0")), v("y0"), v("ty0"))),
                    builder.let(
                        "ry1",
                        k.if_else(
                            k.lt(v("y1"), k.add(v("ty0"), builder.number(TILE - 1))),
                            v("y1"),
                            k.add(v("ty0"), builder.number(TILE - 1)),
                        ),
                    ),
                    k.for_(
                        "tx",
                        k.div(v("x0"), builder.number(TILE)),
                        k.add(k.div(v("x1"), builder.number(TILE)), builder.number(1)),
                        "tcols",
                        builder.let("tx0", k.mul(v("tx"), builder.number(TILE))),
                        builder.let("rx0", k.if_else(k.gt(v("x0"), v("tx0")), v("x0"), v("tx0"))),
                        builder.let(
                            "rx1",
                            k.if_else(
                                k.lt(v("x1"), k.add(v("tx0"), builder.number(TILE - 1))),
                                v("x1"),
                                k.add(v("tx0"), builder.number(TILE - 1)),
                            ),
                        ),
                        builder.let("ti", to_index(k, k.add(k.mul(v("ty"), builder.field(v("img"), "tx")), v("tx")))),
                        builder.let("tw", T("rt_tile_w", v("img"), v("ti"))),
                        builder.let("data", T("rt_data", v("img"), v("ti"))),
                        k.for_(
                            "py",
                            v("ry0"),
                            k.add(v("ry1"), builder.number(1)),
                            "rows",
                            k.for_(
                                "px",
                                v("rx0"),
                                k.add(v("rx1"), builder.number(1)),
                                "cols",
                                builder.let(
                                    "dist",
                                    M(
                                        "m_hypot",
                                        k.sub(k.add(k.to_f64(v("px")), builder.number(0.5)), v("bx")),
                                        k.sub(k.add(k.to_f64(v("py")), builder.number(0.5)), v("by")),
                                    ),
                                ),
                                builder.let(
                                    "cov",
                                    M(
                                        "m_clamp",
                                        k.sub(k.add(v("rb"), builder.number(0.5)), v("dist")),
                                        f(0),
                                        f(1),
                                    ),
                                ),
                                k.if_(k.le(v("cov"), builder.number(0)), k.cont("cols")),
                                builder.let(
                                    "pa",
                                    to_index(
                                        k,
                                        k.mul(
                                            k.add(
                                                k.mul(k.sub(v("py"), v("ty0")), v("tw")),
                                                k.sub(v("px"), v("tx0")),
                                            ),
                                            builder.number(4),
                                        ),
                                    ),
                                ),
                                # the bristle takes up some of the wet ink there, then lays some of its own
                                setv(
                                    "res",
                                    k.m(
                                        j("color"),
                                        "take",
                                        builder.tuple(
                                            v("data"),
                                            v("pa"),
                                            k.mul(b("pickup"), v("cov")),
                                            v("res"),
                                        ),
                                    ),
                                ),
                                builder.let("have", inkf(v("res"), 3)),
                                builder.let(
                                    "amount",
                                    k.fmin(
                                        k.mul(
                                            k.mul(
                                                k.mul(b("deposit"), v("cov")),
                                                k.sub(builder.number(1), v("dry")),
                                            ),
                                            v("have"),
                                        ),
                                        v("have"),
                                    ),
                                ),
                                k.m(
                                    j("color"),
                                    "deposit",
                                    builder.tuple(v("data"), v("pa"), v("res"), v("amount")),
                                ),
                                k.if_(
                                    k.gt(v("have"), builder.number(1e-12)),
                                    builder.let(
                                        "keepf",
                                        k.sub(builder.number(1), k.div(v("amount"), v("have"))),
                                    ),
                                    setv(
                                        "res",
                                        ink(*[k.mul(inkf(v("res"), c), v("keepf")) for c in range(4)]),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                T("rt_mark", v("img"), v("x0"), v("y0"), v("x1"), v("y1")),
                # the bristle soaks up fresh ink
                setv("res", C("rc_mix", v("res"), j("fresh"), b("reload"))),
                k.set(builder.field(v("br"), "ink"), v("res")),
            ),
        ),
    )
    k.dep(
        x,
        "br_step",
        ["job", "img", "dabs"],
        ["job_mut", "img_mut", "t_usize"],
        "t_usize",
        # The current stroke's dabs are reached through the job each time (no borrow is held: `br_dab` takes the job
        # mutably, so the dab and its stroke's start time are copied out before the call).
        builder.sequence(
            builder.let("left", v("dabs")),
            k.loop(
                "work",
                k.if_(
                    k.ge(j("si"), builder.field(j("strokes"), "len")),
                    k.ret(k.sub(v("dabs"), v("left"))),
                ),
                k.if_(k.le(v("left"), builder.number(0)), k.ret(k.sub(v("dabs"), v("left")))),
                builder.let("n", k.num(builder.field(cur_dabs(), "len"), "t_usize")),
                k.if_(
                    k.ge(j("ki"), v("n")),
                    # the stroke is done: its time counts toward the run
                    k.if_(
                        k.gt(v("n"), builder.number(1)),
                        k.set(
                            j("before"),
                            k.add(
                                j("before"),
                                k.sub(
                                    at(cur_dabs(), "t", k.sub(v("n"), builder.number(1))),
                                    at(cur_dabs(), "t", builder.number(0)),
                                ),
                            ),
                        ),
                    ),
                    k.set(j("si"), k.add(j("si"), builder.number(1))),
                    k.set(j("ki"), builder.number(0)),
                    k.cont("work"),
                ),
                builder.let("dab", k.m(cur_dabs(), "at", j("ki"))),
                builder.let("t0", at(cur_dabs(), "t", builder.number(0))),
                k.call("br_dab", v("job"), v("img"), v("dab"), v("t0")),
                k.set(j("ki"), k.add(j("ki"), builder.number(1))),
                setv("left", k.sub(v("left"), builder.number(1))),
            ),
        ),
    )
    return library(builder, x, TYPE_EXPORTS, EXPORTS)
