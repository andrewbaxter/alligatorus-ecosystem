"""raster_brush.atz: a brush of bristles painting wet ink along sampled strokes, a job done in slices (llvm target;
dependencies, typed with the ecosystem's libraries).

The brush is an owned record (`brush_type`; `brush_make({...})` makes one, owned, from every
field): the f64 fields `radius` (mm, at full pressure), `bristle` (a bristle's tip radius, a fraction of the brush's),
`deposit` (the share of a bristle's ink a fully covered pixel takes per dab), `pickup` (the share of a pixel's wet
ink a bristle takes per dab), `reload` (how far a bristle's ink moves toward fresh ink per dab), `dry_from`, `dry_to`
(speeds, mm/s, over which the brush dries out, depositing less), `tilt` (how far tilt pushes the bristles, in radii),
and the i32 fields `bristles` (count, up to 1024) and `seed` (the bristles' layout).

A job is an owned record (`job_type`; `job_mut` its mutable borrow type, which the `brush_*` take):
`brush_new(color, brush, stops)` makes one (owned) in the color model `color` (raster_color.atz, owned: the job takes
it) with the brush `brush` and the ink colors of the gradient `stops` (an `rgbs_type`, raster_color.atz's
`color_gradient`), both borrowed and copied: the job holds its own brush and stops, so it refers to nothing of the
caller's. `brush_stroke(job, dabs)` adds a stroke: a `dabs` vec (owned: the job takes it) of `dab_type` records, one per
dab, spaced `brush_spacing(brush, millimeters_per_pixel)` apart: the position (mm), the direction (a unit vector), the
pressure (0..1), the speed (mm/ms), the tilts (degrees) and the time (ms); the caller maps its channels to them.
`brush_reach(brush)` is how far (mm) a dab paints around its position. `brush_start(job)` lays the bristles out and
loads them with the gradient's first color; then `brush_step(job, image, dabs)` paints up to `dabs` dabs on the image
`image` (raster_tiles.atz, borrowed for the call) and is the number painted (fewer than asked: every stroke is painted;
both `usize`). The run position of a dab is the time painted before it over the strokes' total time (each stroke's own
span, gaps not counted).
"""

from .component import imports, record, import_names, vec
from ..source_builder import entry
from .raster_tiles import TILE, to_index
from . import component, editor_types, raster_color, raster_tiles
from ..numeric import math_llvm, random
from ..llvm.kit import Kit, library

FILE = "raster_brush.atz"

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
DAB_FIELDS = ["x", "y", "direction_x", "direction_y", "pressure", "speed", "tilt_x", "tilt_y", "time"]
# A bristle: its offset in the brush (`offset_x`, `offset_y`: the unit disk), its length (0.5..1, the longer touch
# first) and the ink it holds.
BRISTLE_FIELDS = [("offset_x", "type_f64"), ("offset_y", "type_f64"), ("length", "type_f64"), ("ink", "ink_type")]
# The brush's shape under pressure `clamped_pressure` (0..1): the contact radius is RADIUS_REST + RADIUS_PRESS *
# clamped_pressure of the brush's radius; a bristle's tip is TIP_REST + TIP_PRESS * clamped_pressure of its radius; a
# bristle of length `length` (0.5..1) touches when `length` >= 1 - TOUCH * clamped_pressure; bristles are flattened
# along the stroke by ALONG and leaned by the tilt in proportion to LEAN - `length`; the dryness from the speed is at
# most DRY_MAX.
RADIUS_REST, RADIUS_PRESS = 0.3, 0.7
TIP_REST, TIP_PRESS = 0.6, 0.6
TOUCH = 1.2
ALONG = 0.6
LEAN = 1.5
DRY_MAX = 0.85

TYPE_EXPORTS = [
    "brush_type",
    "brush_ref",
    "job_type",
    "job_mut",
    "dab_type",
] + ["dabs_" + part for part in ["type", "ref", "mut"]]
EXPORTS = [
    "brush_make",
    "dabs_new",
    "brush_new",
    "brush_stroke",
    "brush_start",
    "brush_step",
    "brush_reach",
    "brush_spacing",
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
        ("libc", "libc_core.atz"),
        ("vec", "vec_llvm.atz"),
        ("types", editor_types.FILE),
        ("color", raster_color.FILE),
        ("tiles", raster_tiles.FILE),
        ("math", math_llvm.FILE),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    import_names(
        builder, statements, "color", ["ink_type", "rgb_type", "color_type", "rgbs_type", "rgbs_new", "rgbs_ref"]
    )
    import_names(builder, statements, "tiles", ["image_mut"])
    record(
        builder,
        statements,
        "brush",
        [(field, "type_i32" if field in BRUSH_INTEGERS else "type_f64") for field in BRUSH_FIELDS],
    )
    statements.append(
        builder.let(
            "dab_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(field, builder.use("type_f64")) for field in DAB_FIELDS]),
            ),
        )
    )
    vec(builder, statements, "dabs", "dab_type")
    record(builder, statements, "bristle", BRISTLE_FIELDS)
    vec(builder, statements, "bristles", "bristle_type")
    vec(builder, statements, "strokes", "dabs_type")
    record(
        builder,
        statements,
        "job",
        [
            ("color", "color_type"),
            ("brush", "brush_type"),
            ("stops", "rgbs_type"),
            ("strokes", "strokes_type"),
            ("bristles", "bristles_type"),
            ("stroke_index", "type_usize"),
            ("dab_index", "type_usize"),
            ("fresh", "ink_type"),
            ("total", "type_f64"),
            ("before", "type_f64"),
        ],
    )
    use = builder.use
    f64 = kit.f64

    def math_call(function, *arguments):
        return kit.library_call("math", function, *arguments)

    def color_call(function, *arguments):
        return kit.library_call("color", function, *arguments)

    def tiles_call(function, *arguments):
        return kit.library_call("tiles", function, *arguments)

    def job_field(name):
        return builder.field(use("job"), name)

    def brush_field(name):
        return builder.field(job_field("brush"), name)

    def assign(name, value):
        return builder.module_builder.set(use(name), value)

    def element_field(vector, name, i):
        """The place of the field `name` of element `i` of the vec `vector` (samples)."""
        return builder.field(kit.call_method(vector, "at", i), name)

    def current_dabs():
        """The dabs of the job's current stroke (`stroke_index`)."""
        return kit.call_method(job_field("strokes"), "at", job_field("stroke_index"))

    def tuple_item(tuple_value, i):
        return builder.module_builder.field(tuple_value, builder.number(i))

    def ink(channel_0, channel_1, channel_2, amount):
        return builder.module_builder.as_(
            builder.record(
                entry("channel_0", channel_0),
                entry("channel_1", channel_1),
                entry("channel_2", channel_2),
                entry("amount", amount),
            ),
            kit.lower_use("ink_type"),
        )

    def ink_channel(value, channel):
        """Channel `channel` (0..2) of the ink `value`, or its amount (3)."""
        return builder.field(value, "amount" if channel == 3 else "channel_%d" % channel)

    # The brush's reach around a dab (mm): the contact radius at full pressure, the bristles' lean, and a margin.
    kit.dependency(
        statements,
        "brush_reach",
        ["brush"],
        ["brush_ref"],
        "type_f64",
        builder.return_(
            kit.add(
                kit.multiply(
                    builder.field(use("brush"), "radius"),
                    kit.add(builder.number(1.5), builder.field(use("brush"), "tilt")),
                ),
                builder.number(2),
            )
        ),
    )
    # The spacing of dabs along a stroke (mm) at `millimeters_per_pixel` mm per pixel: a fraction of a bristle, half a
    # pixel at least.
    kit.dependency(
        statements,
        "brush_spacing",
        ["brush", "millimeters_per_pixel"],
        ["brush_ref", "type_f64"],
        "type_f64",
        builder.return_(
            kit.fmax(
                kit.multiply(
                    kit.multiply(builder.field(use("brush"), "radius"), builder.field(use("brush"), "bristle")),
                    builder.number(0.35),
                ),
                kit.multiply(use("millimeters_per_pixel"), builder.number(0.5)),
            )
        ),
    )
    kit.dependency(
        statements,
        "brush_new",
        ["color", "brush", "stops"],
        ["color_type", "brush_ref", "rgbs_ref"],
        "job_type",
        builder.sequence(
            builder.let("stops_copy", kit.call("rgbs_new", builder.tuple())),
            kit.call_method(use("stops_copy"), "extend", kit.call_method(use("stops"), "slice", builder.tuple())),
            builder.return_(
                kit.call(
                    "job_make",
                    builder.record(
                        entry("color", kit.call_method(use("color"), "move", builder.tuple())),
                        entry(
                            "brush",
                            kit.call(
                                "brush_make",
                                builder.record(
                                    *[entry(field, builder.field(use("brush"), field)) for field in BRUSH_FIELDS]
                                ),
                            ),
                        ),
                        entry("stops", kit.call_method(use("stops_copy"), "move", builder.tuple())),
                        entry("strokes", kit.call("strokes_new", builder.tuple())),
                        entry("bristles", kit.call("bristles_new", builder.tuple())),
                        entry("stroke_index", kit.number(0, "type_usize")),
                        entry("dab_index", kit.number(0, "type_usize")),
                        entry("fresh", ink(f64(0), f64(0), f64(0), f64(0))),
                        entry("total", f64(0)),
                        entry("before", f64(0)),
                    ),
                )
            ),
        ),
    )
    kit.dependency(
        statements,
        "brush_stroke",
        ["job", "dabs"],
        ["job_mut", "dabs_type"],
        "type_void",
        builder.sequence(
            builder.let("dab_count", kit.number(builder.field(use("dabs"), "len"), "type_usize")),
            kit.if_(
                kit.greater(use("dab_count"), builder.number(1)),
                kit.set(
                    job_field("total"),
                    kit.add(
                        job_field("total"),
                        kit.subtract(
                            element_field(use("dabs"), "time", kit.subtract(use("dab_count"), builder.number(1))),
                            element_field(use("dabs"), "time", builder.number(0)),
                        ),
                    ),
                ),
            ),
            kit.call_method(job_field("strokes"), "push", kit.call_method(use("dabs"), "move", builder.tuple())),
        ),
    )

    # The fresh ink at run position `position` (0..1) into the job's `fresh`.
    kit.dependency(
        statements,
        "brush_fresh",
        ["job", "position"],
        ["job_mut", "type_f64"],
        "type_void",
        builder.sequence(
            builder.let("rgb", color_call("color_gradient", job_field("stops"), use("position"))),
            kit.set(job_field("fresh"), kit.call_method(job_field("color"), "ink", use("rgb"))),
        ),
    )

    def next_random():
        """The next value of the layout's generator in [0, 1) (random_llvm.atz over the i32 `state`)."""
        return builder.sequence(
            assign("state", kit.library_call("random", "random_next", use("state"))),
            builder.return_(kit.library_call("random", "random_unit", use("state"))),
        )

    kit.dependency(
        statements,
        "brush_start",
        ["job"],
        ["job_mut"],
        "type_void",
        builder.sequence(
            kit.set(job_field("stroke_index"), builder.number(0)),
            kit.set(job_field("dab_index"), builder.number(0)),
            kit.set(job_field("before"), f64(0)),
            kit.call("brush_fresh", use("job"), f64(0)),
            builder.let("all_bristles", kit.mut(job_field("bristles"), "bristles")),
            kit.call_method(use("all_bristles"), "clear", builder.tuple()),
            builder.let("state", brush_field("seed")),
            builder.let(
                "count",
                kit.if_else(
                    kit.less(brush_field("bristles"), builder.number(1)),
                    kit.i32(1),
                    kit.if_else(
                        kit.greater(brush_field("bristles"), builder.number(1024)),
                        kit.i32(1024),
                        brush_field("bristles"),
                    ),
                ),
            ),
            kit.for_(
                "i",
                0,
                use("count"),
                "lay",
                # a point of the unit disk, by rejection
                builder.let("unit_x", f64(0)),
                builder.let("unit_y", f64(0)),
                kit.loop(
                    "disk",
                    assign("unit_x", kit.subtract(kit.multiply(next_random(), builder.number(2)), builder.number(1))),
                    assign("unit_y", kit.subtract(kit.multiply(next_random(), builder.number(2)), builder.number(1))),
                    kit.if_(
                        kit.less_equal(
                            kit.add(
                                kit.multiply(use("unit_x"), use("unit_x")), kit.multiply(use("unit_y"), use("unit_y"))
                            ),
                            builder.number(1),
                        ),
                        kit.break_("disk"),
                    ),
                ),
                kit.call_method(
                    use("all_bristles"),
                    "push",
                    kit.call(
                        "bristle_make",
                        builder.record(
                            entry("offset_x", use("unit_x")),
                            entry("offset_y", use("unit_y")),
                            entry(
                                "length", kit.add(builder.number(0.5), kit.multiply(builder.number(0.5), next_random()))
                            ),
                            entry("ink", job_field("fresh")),
                        ),
                    ),
                ),
            ),
        ),
    )
    # One dab of every bristle on `image`: `dab` of a stroke whose first time is `start_time`.
    kit.dependency(
        statements,
        "brush_dab",
        ["job", "image", "dab", "start_time"],
        ["job_mut", "image_mut", "dab_type", "type_f64"],
        "type_void",
        builder.sequence(
            builder.let("millimeters_per_pixel", builder.field(use("image"), "millimeters_per_pixel")),
            builder.let("width", builder.field(use("image"), "width")),
            builder.let("height", builder.field(use("image"), "height")),
            builder.let(
                "clamped_pressure", math_call("math_clamp", builder.field(use("dab"), "pressure"), f64(0), f64(1))
            ),
            builder.let("speed", builder.field(use("dab"), "speed")),
            builder.let("tilt_fraction_x", kit.divide(builder.field(use("dab"), "tilt_x"), builder.number(90))),
            builder.let("tilt_fraction_y", kit.divide(builder.field(use("dab"), "tilt_y"), builder.number(90))),
            builder.let(
                "dry",
                math_call(
                    "math_clamp",
                    kit.divide(
                        kit.subtract(use("speed"), brush_field("dry_from")),
                        kit.fmax(kit.subtract(brush_field("dry_to"), brush_field("dry_from")), builder.number(1e-6)),
                    ),
                    f64(0),
                    f64(DRY_MAX),
                ),
            ),
            # the run position and the fresh ink there
            builder.let(
                "run",
                kit.if_else(
                    kit.greater(job_field("total"), builder.number(0)),
                    kit.divide(
                        kit.add(
                            job_field("before"), kit.subtract(builder.field(use("dab"), "time"), use("start_time"))
                        ),
                        job_field("total"),
                    ),
                    f64(0),
                ),
            ),
            kit.call("brush_fresh", use("job"), use("run")),
            # the brush in pixels: its contact radius grows with pressure
            builder.let(
                "contact_radius",
                kit.divide(
                    kit.multiply(
                        brush_field("radius"),
                        kit.add(
                            builder.number(RADIUS_REST),
                            kit.multiply(builder.number(RADIUS_PRESS), use("clamped_pressure")),
                        ),
                    ),
                    use("millimeters_per_pixel"),
                ),
            ),
            builder.let(
                "center_x",
                kit.divide(
                    kit.subtract(builder.field(use("dab"), "x"), builder.field(use("image"), "x0")),
                    use("millimeters_per_pixel"),
                ),
            ),
            builder.let(
                "center_y",
                kit.divide(
                    kit.subtract(builder.field(use("dab"), "y"), builder.field(use("image"), "y0")),
                    use("millimeters_per_pixel"),
                ),
            ),
            builder.let("along_x", builder.field(use("dab"), "direction_x")),
            builder.let("along_y", builder.field(use("dab"), "direction_y")),
            builder.let(
                "tip_radius",
                kit.fmax(
                    kit.multiply(
                        kit.multiply(brush_field("bristle"), use("contact_radius")),
                        kit.add(
                            builder.number(TIP_REST), kit.multiply(builder.number(TIP_PRESS), use("clamped_pressure"))
                        ),
                    ),
                    builder.number(0.5),
                ),
            ),
            builder.let("all_bristles", kit.mut(job_field("bristles"), "bristles")),
            kit.for_(
                "bristle_index",
                kit.number(0, "type_usize"),
                builder.field(use("all_bristles"), "len"),
                "bristles",
                builder.let(
                    "current_bristle",
                    kit.mut(kit.call_method(use("all_bristles"), "at", use("bristle_index")), "bristle"),
                ),
                # the longer bristles touch first; more touch as the brush is pressed
                kit.if_(
                    kit.less(
                        builder.field(use("current_bristle"), "length"),
                        kit.subtract(builder.number(1), kit.multiply(use("clamped_pressure"), builder.number(TOUCH))),
                    ),
                    kit.continue_("bristles"),
                ),
                # flattened along the stroke, pushed by the tilt (the shorter bristles more)
                builder.let(
                    "along", kit.multiply(builder.field(use("current_bristle"), "offset_x"), builder.number(ALONG))
                ),
                builder.let("across", builder.field(use("current_bristle"), "offset_y")),
                builder.let(
                    "lean",
                    kit.multiply(
                        kit.multiply(brush_field("tilt"), use("contact_radius")),
                        kit.subtract(builder.number(LEAN), builder.field(use("current_bristle"), "length")),
                    ),
                ),
                builder.let(
                    "bristle_x",
                    kit.add(
                        kit.add(
                            use("center_x"),
                            kit.multiply(
                                kit.subtract(
                                    kit.multiply(use("along"), use("along_x")),
                                    kit.multiply(use("across"), use("along_y")),
                                ),
                                use("contact_radius"),
                            ),
                        ),
                        kit.multiply(use("tilt_fraction_x"), use("lean")),
                    ),
                ),
                builder.let(
                    "bristle_y",
                    kit.add(
                        kit.add(
                            use("center_y"),
                            kit.multiply(
                                kit.add(
                                    kit.multiply(use("along"), use("along_y")),
                                    kit.multiply(use("across"), use("along_x")),
                                ),
                                use("contact_radius"),
                            ),
                        ),
                        kit.multiply(use("tilt_fraction_y"), use("lean")),
                    ),
                ),
                builder.let(
                    "x0",
                    kit.truncate(
                        kit.fmax(
                            kit.floor(kit.subtract(use("bristle_x"), kit.add(use("tip_radius"), builder.number(1)))),
                            builder.number(0),
                        )
                    ),
                ),
                builder.let(
                    "y0",
                    kit.truncate(
                        kit.fmax(
                            kit.floor(kit.subtract(use("bristle_y"), kit.add(use("tip_radius"), builder.number(1)))),
                            builder.number(0),
                        )
                    ),
                ),
                builder.let(
                    "x1",
                    kit.truncate(
                        kit.fmin(
                            kit.ceil(kit.add(use("bristle_x"), kit.add(use("tip_radius"), builder.number(1)))),
                            kit.to_f64(kit.subtract(use("width"), builder.number(1))),
                        )
                    ),
                ),
                builder.let(
                    "y1",
                    kit.truncate(
                        kit.fmin(
                            kit.ceil(kit.add(use("bristle_y"), kit.add(use("tip_radius"), builder.number(1)))),
                            kit.to_f64(kit.subtract(use("height"), builder.number(1))),
                        )
                    ),
                ),
                kit.if_(
                    kit.or_(kit.greater(use("x0"), use("x1")), kit.greater(use("y0"), use("y1"))),
                    kit.continue_("bristles"),
                ),
                # the bristle's ink, a tuple updated through the dab
                builder.let("held_ink", builder.field(use("current_bristle"), "ink")),
                # the bristle's box tile by tile: each tile's pixels are borrowed once, and a pixel's offset in them
                # is computed in place (raster_tiles' `image_local_index` per pixel would look the tile up again)
                kit.for_(
                    "tile_y",
                    kit.divide(use("y0"), builder.number(TILE)),
                    kit.add(kit.divide(use("y1"), builder.number(TILE)), builder.number(1)),
                    "tiles_down",
                    builder.let("tile_y0", kit.multiply(use("tile_y"), builder.number(TILE))),
                    builder.let(
                        "span_y0", kit.if_else(kit.greater(use("y0"), use("tile_y0")), use("y0"), use("tile_y0"))
                    ),
                    builder.let(
                        "span_y1",
                        kit.if_else(
                            kit.less(use("y1"), kit.add(use("tile_y0"), builder.number(TILE - 1))),
                            use("y1"),
                            kit.add(use("tile_y0"), builder.number(TILE - 1)),
                        ),
                    ),
                    kit.for_(
                        "tile_x",
                        kit.divide(use("x0"), builder.number(TILE)),
                        kit.add(kit.divide(use("x1"), builder.number(TILE)), builder.number(1)),
                        "tiles_across",
                        builder.let("tile_x0", kit.multiply(use("tile_x"), builder.number(TILE))),
                        builder.let(
                            "span_x0", kit.if_else(kit.greater(use("x0"), use("tile_x0")), use("x0"), use("tile_x0"))
                        ),
                        builder.let(
                            "span_x1",
                            kit.if_else(
                                kit.less(use("x1"), kit.add(use("tile_x0"), builder.number(TILE - 1))),
                                use("x1"),
                                kit.add(use("tile_x0"), builder.number(TILE - 1)),
                            ),
                        ),
                        builder.let(
                            "tile_index",
                            to_index(
                                kit,
                                kit.add(
                                    kit.multiply(use("tile_y"), builder.field(use("image"), "tile_columns")),
                                    use("tile_x"),
                                ),
                            ),
                        ),
                        builder.let("tile_width", tiles_call("image_tile_width", use("image"), use("tile_index"))),
                        builder.let("data", tiles_call("image_tile_data", use("image"), use("tile_index"))),
                        kit.for_(
                            "pixel_y",
                            use("span_y0"),
                            kit.add(use("span_y1"), builder.number(1)),
                            "rows",
                            kit.for_(
                                "pixel_x",
                                use("span_x0"),
                                kit.add(use("span_x1"), builder.number(1)),
                                "columns",
                                builder.let(
                                    "distance",
                                    math_call(
                                        "math_hypot",
                                        kit.subtract(
                                            kit.add(kit.to_f64(use("pixel_x")), builder.number(0.5)), use("bristle_x")
                                        ),
                                        kit.subtract(
                                            kit.add(kit.to_f64(use("pixel_y")), builder.number(0.5)), use("bristle_y")
                                        ),
                                    ),
                                ),
                                builder.let(
                                    "coverage",
                                    math_call(
                                        "math_clamp",
                                        kit.subtract(kit.add(use("tip_radius"), builder.number(0.5)), use("distance")),
                                        f64(0),
                                        f64(1),
                                    ),
                                ),
                                kit.if_(kit.less_equal(use("coverage"), builder.number(0)), kit.continue_("columns")),
                                builder.let(
                                    "pixel_index",
                                    to_index(
                                        kit,
                                        kit.multiply(
                                            kit.add(
                                                kit.multiply(
                                                    kit.subtract(use("pixel_y"), use("tile_y0")), use("tile_width")
                                                ),
                                                kit.subtract(use("pixel_x"), use("tile_x0")),
                                            ),
                                            builder.number(4),
                                        ),
                                    ),
                                ),
                                # the bristle takes up some of the wet ink there, then lays some of its own
                                assign(
                                    "held_ink",
                                    kit.call_method(
                                        job_field("color"),
                                        "take",
                                        builder.tuple(
                                            use("data"),
                                            use("pixel_index"),
                                            kit.multiply(brush_field("pickup"), use("coverage")),
                                            use("held_ink"),
                                        ),
                                    ),
                                ),
                                builder.let("have", ink_channel(use("held_ink"), 3)),
                                builder.let(
                                    "amount",
                                    kit.fmin(
                                        kit.multiply(
                                            kit.multiply(
                                                kit.multiply(brush_field("deposit"), use("coverage")),
                                                kit.subtract(builder.number(1), use("dry")),
                                            ),
                                            use("have"),
                                        ),
                                        use("have"),
                                    ),
                                ),
                                kit.call_method(
                                    job_field("color"),
                                    "deposit",
                                    builder.tuple(use("data"), use("pixel_index"), use("held_ink"), use("amount")),
                                ),
                                kit.if_(
                                    kit.greater(use("have"), builder.number(1e-12)),
                                    builder.let(
                                        "keep_fraction",
                                        kit.subtract(builder.number(1), kit.divide(use("amount"), use("have"))),
                                    ),
                                    assign(
                                        "held_ink",
                                        ink(
                                            *[
                                                kit.multiply(
                                                    ink_channel(use("held_ink"), channel), use("keep_fraction")
                                                )
                                                for channel in range(4)
                                            ]
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                tiles_call("image_mark", use("image"), use("x0"), use("y0"), use("x1"), use("y1")),
                # the bristle soaks up fresh ink
                assign("held_ink", color_call("color_mix", use("held_ink"), job_field("fresh"), brush_field("reload"))),
                kit.set(builder.field(use("current_bristle"), "ink"), use("held_ink")),
            ),
        ),
    )
    kit.dependency(
        statements,
        "brush_step",
        ["job", "image", "dabs"],
        ["job_mut", "image_mut", "type_usize"],
        "type_usize",
        # The current stroke's dabs are reached through the job each time (no borrow is held: `brush_dab` takes the job
        # mutably, so the dab and its stroke's start time are copied out before the call).
        builder.sequence(
            builder.let("left", use("dabs")),
            kit.loop(
                "work",
                kit.if_(
                    kit.greater_equal(job_field("stroke_index"), builder.field(job_field("strokes"), "len")),
                    kit.return_(kit.subtract(use("dabs"), use("left"))),
                ),
                kit.if_(
                    kit.less_equal(use("left"), builder.number(0)), kit.return_(kit.subtract(use("dabs"), use("left")))
                ),
                builder.let("dab_count", kit.number(builder.field(current_dabs(), "len"), "type_usize")),
                kit.if_(
                    kit.greater_equal(job_field("dab_index"), use("dab_count")),
                    # the stroke is done: its time counts toward the run
                    kit.if_(
                        kit.greater(use("dab_count"), builder.number(1)),
                        kit.set(
                            job_field("before"),
                            kit.add(
                                job_field("before"),
                                kit.subtract(
                                    element_field(
                                        current_dabs(), "time", kit.subtract(use("dab_count"), builder.number(1))
                                    ),
                                    element_field(current_dabs(), "time", builder.number(0)),
                                ),
                            ),
                        ),
                    ),
                    kit.set(job_field("stroke_index"), kit.add(job_field("stroke_index"), builder.number(1))),
                    kit.set(job_field("dab_index"), builder.number(0)),
                    kit.continue_("work"),
                ),
                builder.let("dab", kit.call_method(current_dabs(), "at", job_field("dab_index"))),
                builder.let("start_time", element_field(current_dabs(), "time", builder.number(0))),
                kit.call("brush_dab", use("job"), use("image"), use("dab"), use("start_time")),
                kit.set(job_field("dab_index"), kit.add(job_field("dab_index"), builder.number(1))),
                assign("left", kit.subtract(use("left"), builder.number(1))),
            ),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
