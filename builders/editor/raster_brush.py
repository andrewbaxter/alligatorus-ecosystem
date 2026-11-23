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

from .component import imports, record, import_names, vec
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
BRUSH_INTEGERS = ["bristles", "seed"]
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
] + ["dabs_" + part for part in ["t", "ref", "mut"]]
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
    kit = Kit(builder)
    statements = []
    kit.bind(statements)
    imports(
        builder,
        statements,
        ("record", component.RECORD_FILE),
        ("random", random.FILE),
        ("libc", "libc-core.atz"),
        ("vec", "vec-llvm.atz"),
        ("types", editor_types.FILE),
        ("color", raster_color.FILE),
        ("tiles", raster_tiles.FILE),
        ("math", math_llvm.FILE),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    import_names(builder, statements, "color", ["ink_t", "rgb_t", "color_t", "rgbs_t", "rgbs_new", "rgbs_ref"])
    import_names(builder, statements, "tiles", ["img_mut"])
    record(
        builder,
        statements,
        "brush",
        [(field, "t_i32" if field in BRUSH_INTEGERS else "t_f64") for field in BRUSH_FIELDS],
    )
    statements.append(
        builder.let(
            "dab_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(field, builder.use("t_f64")) for field in DAB_FIELDS]),
            ),
        )
    )
    vec(builder, statements, "dabs", "dab_t")
    record(builder, statements, "bristle", BRISTLE_FIELDS)
    vec(builder, statements, "bristles", "bristle_t")
    vec(builder, statements, "strokes", "dabs_t")
    record(
        builder,
        statements,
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
    use = builder.use
    f64 = kit.f64

    def math_call(function, *arguments):
        return kit.lib("math", function, *arguments)

    def color_call(function, *arguments):
        return kit.lib("color", function, *arguments)

    def tiles_call(function, *arguments):
        return kit.lib("tiles", function, *arguments)

    def job_field(name):
        return builder.field(use("job"), name)

    def brush_field(name):
        return builder.field(job_field("brush"), name)

    def assign(name, value):
        return builder.module_builder.set(use(name), value)

    def element_field(vector, name, i):
        """The place of the field `name` of element `i` of the vec `vec_` (samples)."""
        return builder.field(kit.m(vector, "at", i), name)

    def current_dabs():
        """The dabs of the job's current stroke (`si`)."""
        return kit.m(job_field("strokes"), "at", job_field("si"))

    def tuple_item(tuple_value, i):
        return builder.module_builder.field(tuple_value, builder.number(i))

    def ink(channel_0, channel_1, channel_2, amount):
        return builder.module_builder.as_(
            builder.record(
                entry("c0", channel_0), entry("c1", channel_1), entry("c2", channel_2), entry("amount", amount)
            ),
            kit.lo("ink_t"),
        )

    def ink_channel(value, channel):
        """Channel `c` (0..2) of the ink `val`, or its amount (3)."""
        return builder.field(value, "amount" if channel == 3 else "c%d" % channel)

    # The brush's reach around a dab (mm): the contact radius at full pressure, the bristles' lean, and a margin.
    kit.dep(
        statements,
        "br_reach",
        ["brush"],
        ["brush_ref"],
        "t_f64",
        builder.return_(
            kit.add(
                kit.mul(
                    builder.field(use("brush"), "radius"),
                    kit.add(builder.number(1.5), builder.field(use("brush"), "tilt")),
                ),
                builder.number(2),
            )
        ),
    )
    # The spacing of dabs along a stroke (mm) at `mmpp` mm per pixel: a fraction of a bristle, half a pixel at least.
    kit.dep(
        statements,
        "br_spacing",
        ["brush", "mmpp"],
        ["brush_ref", "t_f64"],
        "t_f64",
        builder.return_(
            kit.fmax(
                kit.mul(
                    kit.mul(builder.field(use("brush"), "radius"), builder.field(use("brush"), "bristle")),
                    builder.number(0.35),
                ),
                kit.mul(use("mmpp"), builder.number(0.5)),
            )
        ),
    )
    kit.dep(
        statements,
        "br_new",
        ["color", "brush", "stops"],
        ["color_t", "brush_ref", "rgbs_ref"],
        "job_t",
        builder.sequence(
            builder.let("stops_copy", kit.call("rgbs_new", builder.tuple())),
            kit.m(use("stops_copy"), "extend", kit.m(use("stops"), "slice", builder.tuple())),
            builder.return_(
                kit.call(
                    "job_make",
                    builder.record(
                        entry("color", kit.m(use("color"), "move", builder.tuple())),
                        entry(
                            "brush",
                            kit.call(
                                "brush_make",
                                builder.record(
                                    *[entry(field, builder.field(use("brush"), field)) for field in BRUSH_FIELDS]
                                ),
                            ),
                        ),
                        entry("stops", kit.m(use("stops_copy"), "move", builder.tuple())),
                        entry("strokes", kit.call("strokes_new", builder.tuple())),
                        entry("bristles", kit.call("bristles_new", builder.tuple())),
                        entry("si", kit.num(0, "t_usize")),
                        entry("ki", kit.num(0, "t_usize")),
                        entry("fresh", ink(f64(0), f64(0), f64(0), f64(0))),
                        entry("total", f64(0)),
                        entry("before", f64(0)),
                    ),
                )
            ),
        ),
    )
    kit.dep(
        statements,
        "br_stroke",
        ["job", "dabs"],
        ["job_mut", "dabs_t"],
        "t_void",
        builder.sequence(
            builder.let("n", kit.num(builder.field(use("dabs"), "len"), "t_usize")),
            kit.if_(
                kit.gt(use("n"), builder.number(1)),
                kit.set(
                    job_field("total"),
                    kit.add(
                        job_field("total"),
                        kit.sub(
                            element_field(use("dabs"), "t", kit.sub(use("n"), builder.number(1))),
                            element_field(use("dabs"), "t", builder.number(0)),
                        ),
                    ),
                ),
            ),
            kit.m(job_field("strokes"), "push", kit.m(use("dabs"), "move", builder.tuple())),
        ),
    )

    # The fresh ink at run position `t` (0..1) into the job's `fresh`.
    kit.dep(
        statements,
        "br_fresh",
        ["job", "t"],
        ["job_mut", "t_f64"],
        "t_void",
        builder.sequence(
            builder.let("rgb", color_call("rc_gradient", job_field("stops"), use("t"))),
            kit.set(job_field("fresh"), kit.m(job_field("color"), "ink", use("rgb"))),
        ),
    )

    def next_random():
        """The next value of the layout's generator in [0, 1) (random-llvm.atz over the i32 `state`)."""
        return builder.sequence(
            assign("state", kit.lib("random", "r_next", use("state"))),
            builder.return_(kit.lib("random", "r_unit", use("state"))),
        )

    kit.dep(
        statements,
        "br_start",
        ["job"],
        ["job_mut"],
        "t_void",
        builder.sequence(
            kit.set(job_field("si"), builder.number(0)),
            kit.set(job_field("ki"), builder.number(0)),
            kit.set(job_field("before"), f64(0)),
            kit.call("br_fresh", use("job"), f64(0)),
            builder.let("brs", kit.mut(job_field("bristles"), "bristles")),
            kit.m(use("brs"), "clear", builder.tuple()),
            builder.let("state", brush_field("seed")),
            builder.let(
                "count",
                kit.if_else(
                    kit.lt(brush_field("bristles"), builder.number(1)),
                    kit.i32(1),
                    kit.if_else(
                        kit.gt(brush_field("bristles"), builder.number(1024)), kit.i32(1024), brush_field("bristles")
                    ),
                ),
            ),
            kit.for_(
                "i",
                0,
                use("count"),
                "lay",
                # a point of the unit disk, by rejection
                builder.let("ux", f64(0)),
                builder.let("uy", f64(0)),
                kit.loop(
                    "disk",
                    assign("ux", kit.sub(kit.mul(next_random(), builder.number(2)), builder.number(1))),
                    assign("uy", kit.sub(kit.mul(next_random(), builder.number(2)), builder.number(1))),
                    kit.if_(
                        kit.le(
                            kit.add(kit.mul(use("ux"), use("ux")), kit.mul(use("uy"), use("uy"))),
                            builder.number(1),
                        ),
                        kit.brk("disk"),
                    ),
                ),
                kit.m(
                    use("brs"),
                    "push",
                    kit.call(
                        "bristle_make",
                        builder.record(
                            entry("ox", use("ux")),
                            entry("oy", use("uy")),
                            entry("len", kit.add(builder.number(0.5), kit.mul(builder.number(0.5), next_random()))),
                            entry("ink", job_field("fresh")),
                        ),
                    ),
                ),
            ),
        ),
    )
    # One dab of every bristle on `img`: `dab` of a stroke whose first time is `t0`.
    kit.dep(
        statements,
        "br_dab",
        ["job", "img", "dab", "t0"],
        ["job_mut", "img_mut", "dab_t", "t_f64"],
        "t_void",
        builder.sequence(
            builder.let("mmpp", builder.field(use("img"), "mmpp")),
            builder.let("w", builder.field(use("img"), "w")),
            builder.let("h", builder.field(use("img"), "h")),
            builder.let("pr", math_call("m_clamp", builder.field(use("dab"), "pressure"), f64(0), f64(1))),
            builder.let("speed", builder.field(use("dab"), "speed")),
            builder.let("tlx", kit.div(builder.field(use("dab"), "tilt_x"), builder.number(90))),
            builder.let("tly", kit.div(builder.field(use("dab"), "tilt_y"), builder.number(90))),
            builder.let(
                "dry",
                math_call(
                    "m_clamp",
                    kit.div(
                        kit.sub(use("speed"), brush_field("dry_from")),
                        kit.fmax(kit.sub(brush_field("dry_to"), brush_field("dry_from")), builder.number(1e-6)),
                    ),
                    f64(0),
                    f64(DRY_MAX),
                ),
            ),
            # the run position and the fresh ink there
            builder.let(
                "run",
                kit.if_else(
                    kit.gt(job_field("total"), builder.number(0)),
                    kit.div(
                        kit.add(job_field("before"), kit.sub(builder.field(use("dab"), "t"), use("t0"))),
                        job_field("total"),
                    ),
                    f64(0),
                ),
            ),
            kit.call("br_fresh", use("job"), use("run")),
            # the brush in pixels: its contact radius grows with pressure
            builder.let(
                "rad",
                kit.div(
                    kit.mul(
                        brush_field("radius"),
                        kit.add(builder.number(RADIUS_REST), kit.mul(builder.number(RADIUS_PRESS), use("pr"))),
                    ),
                    use("mmpp"),
                ),
            ),
            builder.let(
                "cx",
                kit.div(kit.sub(builder.field(use("dab"), "x"), builder.field(use("img"), "x0")), use("mmpp")),
            ),
            builder.let(
                "cy",
                kit.div(kit.sub(builder.field(use("dab"), "y"), builder.field(use("img"), "y0")), use("mmpp")),
            ),
            builder.let("ax", builder.field(use("dab"), "dx")),
            builder.let("ay", builder.field(use("dab"), "dy")),
            builder.let(
                "rb",
                kit.fmax(
                    kit.mul(
                        kit.mul(brush_field("bristle"), use("rad")),
                        kit.add(builder.number(TIP_REST), kit.mul(builder.number(TIP_PRESS), use("pr"))),
                    ),
                    builder.number(0.5),
                ),
            ),
            builder.let("brs", kit.mut(job_field("bristles"), "bristles")),
            kit.for_(
                "q",
                kit.num(0, "t_usize"),
                builder.field(use("brs"), "len"),
                "bristles",
                builder.let("br", kit.mut(kit.m(use("brs"), "at", use("q")), "bristle")),
                # the longer bristles touch first; more touch as the brush is pressed
                kit.if_(
                    kit.lt(
                        builder.field(use("br"), "len"),
                        kit.sub(builder.number(1), kit.mul(use("pr"), builder.number(TOUCH))),
                    ),
                    kit.cont("bristles"),
                ),
                # flattened along the stroke, pushed by the tilt (the shorter bristles more)
                builder.let("along", kit.mul(builder.field(use("br"), "ox"), builder.number(ALONG))),
                builder.let("across", builder.field(use("br"), "oy")),
                builder.let(
                    "lean",
                    kit.mul(
                        kit.mul(brush_field("tilt"), use("rad")),
                        kit.sub(builder.number(LEAN), builder.field(use("br"), "len")),
                    ),
                ),
                builder.let(
                    "bx",
                    kit.add(
                        kit.add(
                            use("cx"),
                            kit.mul(
                                kit.sub(
                                    kit.mul(use("along"), use("ax")),
                                    kit.mul(use("across"), use("ay")),
                                ),
                                use("rad"),
                            ),
                        ),
                        kit.mul(use("tlx"), use("lean")),
                    ),
                ),
                builder.let(
                    "by",
                    kit.add(
                        kit.add(
                            use("cy"),
                            kit.mul(
                                kit.add(
                                    kit.mul(use("along"), use("ay")),
                                    kit.mul(use("across"), use("ax")),
                                ),
                                use("rad"),
                            ),
                        ),
                        kit.mul(use("tly"), use("lean")),
                    ),
                ),
                builder.let(
                    "x0",
                    kit.trunc(
                        kit.fmax(
                            kit.floor(kit.sub(use("bx"), kit.add(use("rb"), builder.number(1)))), builder.number(0)
                        )
                    ),
                ),
                builder.let(
                    "y0",
                    kit.trunc(
                        kit.fmax(
                            kit.floor(kit.sub(use("by"), kit.add(use("rb"), builder.number(1)))), builder.number(0)
                        )
                    ),
                ),
                builder.let(
                    "x1",
                    kit.trunc(
                        kit.fmin(
                            kit.ceil(kit.add(use("bx"), kit.add(use("rb"), builder.number(1)))),
                            kit.to_f64(kit.sub(use("w"), builder.number(1))),
                        )
                    ),
                ),
                builder.let(
                    "y1",
                    kit.trunc(
                        kit.fmin(
                            kit.ceil(kit.add(use("by"), kit.add(use("rb"), builder.number(1)))),
                            kit.to_f64(kit.sub(use("h"), builder.number(1))),
                        )
                    ),
                ),
                kit.if_(
                    kit.or_(kit.gt(use("x0"), use("x1")), kit.gt(use("y0"), use("y1"))),
                    kit.cont("bristles"),
                ),
                # the bristle's ink, a tuple updated through the dab
                builder.let("res", builder.field(use("br"), "ink")),
                # the bristle's box tile by tile: each tile's pixels are borrowed once, and a pixel's offset in them
                # is computed in place (raster-tiles' `rt_local` per pixel would look the tile up again)
                kit.for_(
                    "ty",
                    kit.div(use("y0"), builder.number(TILE)),
                    kit.add(kit.div(use("y1"), builder.number(TILE)), builder.number(1)),
                    "trows",
                    builder.let("ty0", kit.mul(use("ty"), builder.number(TILE))),
                    builder.let("ry0", kit.if_else(kit.gt(use("y0"), use("ty0")), use("y0"), use("ty0"))),
                    builder.let(
                        "ry1",
                        kit.if_else(
                            kit.lt(use("y1"), kit.add(use("ty0"), builder.number(TILE - 1))),
                            use("y1"),
                            kit.add(use("ty0"), builder.number(TILE - 1)),
                        ),
                    ),
                    kit.for_(
                        "tx",
                        kit.div(use("x0"), builder.number(TILE)),
                        kit.add(kit.div(use("x1"), builder.number(TILE)), builder.number(1)),
                        "tcols",
                        builder.let("tx0", kit.mul(use("tx"), builder.number(TILE))),
                        builder.let("rx0", kit.if_else(kit.gt(use("x0"), use("tx0")), use("x0"), use("tx0"))),
                        builder.let(
                            "rx1",
                            kit.if_else(
                                kit.lt(use("x1"), kit.add(use("tx0"), builder.number(TILE - 1))),
                                use("x1"),
                                kit.add(use("tx0"), builder.number(TILE - 1)),
                            ),
                        ),
                        builder.let(
                            "ti", to_index(kit, kit.add(kit.mul(use("ty"), builder.field(use("img"), "tx")), use("tx")))
                        ),
                        builder.let("tw", tiles_call("rt_tile_w", use("img"), use("ti"))),
                        builder.let("data", tiles_call("rt_data", use("img"), use("ti"))),
                        kit.for_(
                            "py",
                            use("ry0"),
                            kit.add(use("ry1"), builder.number(1)),
                            "rows",
                            kit.for_(
                                "px",
                                use("rx0"),
                                kit.add(use("rx1"), builder.number(1)),
                                "cols",
                                builder.let(
                                    "dist",
                                    math_call(
                                        "m_hypot",
                                        kit.sub(kit.add(kit.to_f64(use("px")), builder.number(0.5)), use("bx")),
                                        kit.sub(kit.add(kit.to_f64(use("py")), builder.number(0.5)), use("by")),
                                    ),
                                ),
                                builder.let(
                                    "cov",
                                    math_call(
                                        "m_clamp",
                                        kit.sub(kit.add(use("rb"), builder.number(0.5)), use("dist")),
                                        f64(0),
                                        f64(1),
                                    ),
                                ),
                                kit.if_(kit.le(use("cov"), builder.number(0)), kit.cont("cols")),
                                builder.let(
                                    "pa",
                                    to_index(
                                        kit,
                                        kit.mul(
                                            kit.add(
                                                kit.mul(kit.sub(use("py"), use("ty0")), use("tw")),
                                                kit.sub(use("px"), use("tx0")),
                                            ),
                                            builder.number(4),
                                        ),
                                    ),
                                ),
                                # the bristle takes up some of the wet ink there, then lays some of its own
                                assign(
                                    "res",
                                    kit.m(
                                        job_field("color"),
                                        "take",
                                        builder.tuple(
                                            use("data"),
                                            use("pa"),
                                            kit.mul(brush_field("pickup"), use("cov")),
                                            use("res"),
                                        ),
                                    ),
                                ),
                                builder.let("have", ink_channel(use("res"), 3)),
                                builder.let(
                                    "amount",
                                    kit.fmin(
                                        kit.mul(
                                            kit.mul(
                                                kit.mul(brush_field("deposit"), use("cov")),
                                                kit.sub(builder.number(1), use("dry")),
                                            ),
                                            use("have"),
                                        ),
                                        use("have"),
                                    ),
                                ),
                                kit.m(
                                    job_field("color"),
                                    "deposit",
                                    builder.tuple(use("data"), use("pa"), use("res"), use("amount")),
                                ),
                                kit.if_(
                                    kit.gt(use("have"), builder.number(1e-12)),
                                    builder.let(
                                        "keepf",
                                        kit.sub(builder.number(1), kit.div(use("amount"), use("have"))),
                                    ),
                                    assign(
                                        "res",
                                        ink(
                                            *[
                                                kit.mul(ink_channel(use("res"), channel), use("keepf"))
                                                for channel in range(4)
                                            ]
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                tiles_call("rt_mark", use("img"), use("x0"), use("y0"), use("x1"), use("y1")),
                # the bristle soaks up fresh ink
                assign("res", color_call("rc_mix", use("res"), job_field("fresh"), brush_field("reload"))),
                kit.set(builder.field(use("br"), "ink"), use("res")),
            ),
        ),
    )
    kit.dep(
        statements,
        "br_step",
        ["job", "img", "dabs"],
        ["job_mut", "img_mut", "t_usize"],
        "t_usize",
        # The current stroke's dabs are reached through the job each time (no borrow is held: `br_dab` takes the job
        # mutably, so the dab and its stroke's start time are copied out before the call).
        builder.sequence(
            builder.let("left", use("dabs")),
            kit.loop(
                "work",
                kit.if_(
                    kit.ge(job_field("si"), builder.field(job_field("strokes"), "len")),
                    kit.ret(kit.sub(use("dabs"), use("left"))),
                ),
                kit.if_(kit.le(use("left"), builder.number(0)), kit.ret(kit.sub(use("dabs"), use("left")))),
                builder.let("n", kit.num(builder.field(current_dabs(), "len"), "t_usize")),
                kit.if_(
                    kit.ge(job_field("ki"), use("n")),
                    # the stroke is done: its time counts toward the run
                    kit.if_(
                        kit.gt(use("n"), builder.number(1)),
                        kit.set(
                            job_field("before"),
                            kit.add(
                                job_field("before"),
                                kit.sub(
                                    element_field(current_dabs(), "t", kit.sub(use("n"), builder.number(1))),
                                    element_field(current_dabs(), "t", builder.number(0)),
                                ),
                            ),
                        ),
                    ),
                    kit.set(job_field("si"), kit.add(job_field("si"), builder.number(1))),
                    kit.set(job_field("ki"), builder.number(0)),
                    kit.cont("work"),
                ),
                builder.let("dab", kit.m(current_dabs(), "at", job_field("ki"))),
                builder.let("t0", element_field(current_dabs(), "t", builder.number(0))),
                kit.call("br_dab", use("job"), use("img"), use("dab"), use("t0")),
                kit.set(job_field("ki"), kit.add(job_field("ki"), builder.number(1))),
                assign("left", kit.sub(use("left"), builder.number(1))),
            ),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
