"""raster-test.atz: a WASI app checking raster-color.atz, raster-tiles.atz, raster-brush.atz and image-png.atz: a
blue stroke then a yellow one crossing it make green where they cross in the Kubelka-Munk model, and yellow over blue
in the RGB model; the image encodes as a PNG with the right chunks; it prints the index of the first
failed check (exit status 1)."""

import struct
import zlib

from ..numeric import math_llvm
from . import (
    wasi_test,
    editor_types,
    vector_spline,
    raster_color,
    raster_tiles,
    raster_brush,
    image_png,
)
from .raster_brush import BRUSH_FIELDS, BRUSH_INTEGERS, DAB_FIELDS

WIDTH, HEIGHT, MILLIMETERS_PER_PIXEL = 64, 32, 0.5
BRUSH_VALUES = {
    "radius": 2.0,
    "bristles": 48,
    "bristle": 0.25,
    "deposit": 0.5,
    "pickup": 0.05,
    "reload": 0.3,
    "dry_from": 1e6,
    "dry_to": 2e6,
    "tilt": 0.0,
    "seed": 7,
}
IHDR = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)
IHDR_CRC = zlib.crc32(b"IHDR" + IHDR)
PNG_LENGTH = 8 + (12 + 13) + (12 + 9) + (12 + 2 + 5 + HEIGHT * (1 + 3 * WIDTH) + 4) + 12


def module(builder):
    def checks(kit):
        use = builder.use

        def spline_call(function, *arguments):
            return kit.lib("spline", function, *arguments)

        def node_field(spline, name, i):
            """The field `name` of node `i` of the spline `sp`."""
            node = builder.module_builder.as_(
                kit.m(builder.field(spline, "nodes"), "at", i),
                builder.lower(builder.field(builder.use("spline"), "node_mut")),
            )
            return builder.field(node, name)

        def stroke(name, points):
            """Statements binding `name` to an owned samples record of the line through `pts`, sampled a quarter
            millimetre apart."""
            out = [builder.let(name + "_n", spline_call("sp_new", builder.number(0)))]
            for i, (point_x, point_y) in enumerate(points):
                out += [
                    builder.let("nd", spline_call("sp_push", use(name + "_n"))),
                    kit.set(node_field(use(name + "_n"), "x", use("nd")), kit.f64(point_x)),
                    kit.set(node_field(use(name + "_n"), "y", use("nd")), kit.f64(point_y)),
                    kit.set(node_field(use(name + "_n"), "t", use("nd")), kit.f64(i * 1000.0)),
                ]
            out += [
                builder.let(name + "_s", spline_call("segs_new")),
                spline_call("sp_prepare", use(name + "_n"), use(name + "_s")),
                builder.let(name, spline_call("samples_new")),
                spline_call("sp_sample", use(name + "_n"), use(name + "_s"), kit.f64(0.25), use(name)),
            ]
            return out

        def color_model_constant(name):
            """The color model constant `name` (`rgb` or `km`)."""
            return builder.call(builder.lower(builder.field(builder.use("color"), "cmodel_" + name)), builder.tuple())

        def paint(model, stroke_name, color):
            """Paints the stroke `stroke_name` (sampled again: the job takes the samples) in `color` (the model
            `model`, a name) on `img` with a job of its own."""
            return [
                builder.let(
                    "st", builder.call(builder.lower(builder.field(builder.use("color"), "rgbs_new")), builder.tuple())
                ),
                kit.m(
                    use("st"),
                    "push",
                    builder.module_builder.as_(
                        builder.tuple(*[kit.f64(channel) for channel in color]),
                        builder.lower(builder.field(builder.use("color"), "rgb_t")),
                    ),
                ),
                builder.let("copy", spline_call("samples_new")),
                spline_call(
                    "sp_sample",
                    use(stroke_name + "_n"),
                    use(stroke_name + "_s"),
                    kit.f64(0.25),
                    use("copy"),
                ),
                builder.let(
                    "job",
                    kit.lib(
                        "brush",
                        "br_new",
                        kit.lib("color", "rc_model", color_model_constant(model)),
                        use("brush"),
                        use("st"),
                    ),
                ),
                # the samples as dabs: full pressure, no speed or tilt
                builder.let("dabs", kit.lib("brush", "dabs_new", builder.tuple())),
                kit.for_(
                    "j",
                    kit.num(0, "t_usize"),
                    builder.field(use("copy"), "len"),
                    "dabs",
                    kit.m(
                        use("dabs"),
                        "push",
                        builder.module_builder.as_(
                            builder.record(
                                *[
                                    builder.entry(name, value)
                                    for name, value in zip(
                                        DAB_FIELDS,
                                        [
                                            builder.field(kit.m(use("copy"), "at", use("j")), "x"),
                                            builder.field(kit.m(use("copy"), "at", use("j")), "y"),
                                            builder.field(kit.m(use("copy"), "at", use("j")), "tx"),
                                            builder.field(kit.m(use("copy"), "at", use("j")), "ty"),
                                            kit.f64(1),
                                            kit.f64(0),
                                            kit.f64(0),
                                            kit.f64(0),
                                            builder.field(kit.m(use("copy"), "at", use("j")), "t"),
                                        ],
                                    )
                                ]
                            ),
                            builder.lower(builder.field(builder.use("brush"), "dab_t")),
                        ),
                    ),
                ),
                kit.lib("brush", "br_stroke", use("job"), kit.m(use("dabs"), "move", builder.tuple())),
                kit.lib("brush", "br_start", use("job")),
                kit.check(
                    kit.eq(kit.lib("brush", "br_step", use("job"), use("img"), builder.number(3)), builder.number(3))
                ),
                kit.loop(
                    "paint",
                    kit.if_(
                        kit.lt(
                            kit.lib("brush", "br_step", use("job"), use("img"), builder.number(50)),
                            builder.number(50),
                        ),
                        kit.brk("paint"),
                    ),
                ),
            ]

        def rgb_at(pixel_x, pixel_y):
            # the tile index first: `rt_data`'s result borrows the image mutably until `rgb` returns
            return [
                builder.let(
                    "local", kit.lib("tiles", "rt_local", use("img"), builder.number(pixel_x), builder.number(pixel_y))
                ),
                builder.let(
                    "rgb",
                    kit.m(
                        use("color"),
                        "rgb",
                        builder.tuple(
                            kit.lib(
                                "tiles",
                                "rt_data",
                                use("img"),
                                kit.lib(
                                    "tiles", "rt_tile_at", use("img"), builder.number(pixel_x), builder.number(pixel_y)
                                ),
                            ),
                            use("local"),
                        ),
                    ),
                ),
                builder.let("r", builder.module_builder.field(use("rgb"), builder.number(0))),
                builder.let("g", builder.module_builder.field(use("rgb"), builder.number(1))),
                builder.let("b", builder.module_builder.field(use("rgb"), builder.number(2))),
            ]

        def png_byte(i):
            return builder.module_builder.as_(kit.m(use("png"), "at", i), kit.lo("t_i32"))

        out = [
            builder.let(
                "brush",
                kit.lib(
                    "brush",
                    "brush_make",
                    builder.record(
                        *[
                            builder.entry(
                                name,
                                (
                                    kit.i32(BRUSH_VALUES[name])
                                    if name in BRUSH_INTEGERS
                                    else kit.f64(BRUSH_VALUES[name])
                                ),
                            )
                            for name in BRUSH_FIELDS
                        ]
                    ),
                ),
            ),
            *stroke("horiz", [(2, 8), (30, 8)]),
            *stroke("vert", [(16, 1), (16, 15)]),
        ]
        blue = (0.1, 0.2, 0.9)
        yellow = (0.95, 0.85, 0.1)
        # Kubelka-Munk: blue, then yellow across it: green where they cross, each color alone elsewhere
        out += [
            builder.let("color", kit.lib("color", "rc_model", color_model_constant("km"))),
            builder.let(
                "img",
                kit.lib(
                    "tiles",
                    "rt_new",
                    builder.number(WIDTH),
                    builder.number(HEIGHT),
                    kit.f64(0),
                    kit.f64(0),
                    kit.f64(MILLIMETERS_PER_PIXEL),
                ),
            ),
            *paint("km", "horiz", blue),
            *paint("km", "vert", yellow),
            builder.sequence(
                *rgb_at(32, 16),
                kit.check(kit.gt(use("g"), use("r"))),
                kit.check(kit.gt(use("g"), use("b"))),
            ),
            builder.sequence(
                *rgb_at(10, 16),
                kit.check(kit.gt(use("b"), use("r"))),
                kit.check(kit.gt(use("b"), use("g"))),
            ),
            builder.sequence(
                *rgb_at(32, 4),
                kit.check(kit.gt(use("r"), use("b"))),
                kit.check(kit.gt(use("g"), use("b"))),
            ),
            # bare paper is white
            builder.sequence(
                *rgb_at(60, 30),
                kit.check(kit.gt(use("r"), builder.number(0.9))),
                kit.check(kit.gt(use("b"), builder.number(0.9))),
            ),
            kit.check(kit.lib("tiles", "rt_dirty", use("img"), builder.number(0))),
            # the strokes touched the one tile of a small image; on a large image, few of its many
            kit.check(kit.eq(kit.lib("tiles", "rt_used", use("img")), builder.number(1))),
            builder.sequence(
                builder.let(
                    "big",
                    kit.lib(
                        "tiles",
                        "rt_new",
                        builder.number(4000),
                        builder.number(4000),
                        kit.f64(0),
                        kit.f64(0),
                        kit.f64(MILLIMETERS_PER_PIXEL),
                    ),
                ),
                kit.check(kit.eq(kit.lib("tiles", "rt_used", use("big")), builder.number(0))),
                builder.module_builder.set(use("img"), kit.m(use("big"), "move", builder.tuple())),
                *paint("km", "horiz", blue),
                kit.check(kit.ge(kit.lib("tiles", "rt_used", use("img")), builder.number(1))),
                kit.check(kit.lt(kit.lib("tiles", "rt_used", use("img")), builder.number(16))),
                builder.module_builder.set(
                    use("img"),
                    kit.lib(
                        "tiles",
                        "rt_new",
                        builder.number(WIDTH),
                        builder.number(HEIGHT),
                        kit.f64(0),
                        kit.f64(0),
                        kit.f64(MILLIMETERS_PER_PIXEL),
                    ),
                ),
                *paint("km", "horiz", blue),
                # a new tile is dirty whole (uploaded whole); once uploaded and cleaned, one horizontal stroke dirties
                # a band of it: the rectangle the next upload yields spans the stroke's length but not the tile's height
                builder.let("tbuf", kit.call("bytes_new", builder.tuple())),
                builder.sequence(
                    builder.let(
                        "whole",
                        kit.lib(
                            "tiles",
                            "rt_tile_rgba",
                            use("img"),
                            builder.number(0),
                            use("color"),
                            use("tbuf"),
                        ),
                    )
                ),
                kit.lib("tiles", "rt_clean", use("img"), builder.number(0)),
                *paint("km", "horiz", blue),
                builder.let(
                    "drect",
                    kit.lib("tiles", "rt_tile_rgba", use("img"), builder.number(0), use("color"), use("tbuf")),
                ),
                kit.check(
                    kit.gt(
                        kit.sub(builder.field(use("drect"), "x1"), builder.field(use("drect"), "x0")),
                        builder.number(20),
                    )
                ),
                kit.check(
                    kit.lt(
                        kit.sub(builder.field(use("drect"), "y1"), builder.field(use("drect"), "y0")),
                        builder.number(HEIGHT - 1),
                    )
                ),
                # the stroke runs at y = 8 mm, 16 px
                kit.check(kit.le(builder.field(use("drect"), "y0"), builder.number(16))),
                kit.check(kit.ge(builder.field(use("drect"), "y1"), builder.number(16))),
                *paint("km", "vert", yellow),
            ),
            # the PNG of it, row by row
            builder.let("png", kit.call("bytes_new", builder.tuple())),
            builder.let(
                "pw",
                kit.lib("png", "png_begin", use("png"), builder.number(WIDTH), builder.number(HEIGHT), kit.f64(300)),
            ),
            builder.let("rowbuf", kit.call("bytes_new", builder.tuple())),
            kit.for_(
                "y",
                0,
                builder.number(HEIGHT),
                "rows",
                kit.lib("tiles", "rt_rgb8_row", use("img"), use("color"), use("y"), use("rowbuf")),
                kit.check(kit.eq(builder.field(use("rowbuf"), "len"), builder.number(WIDTH * 3))),
                kit.lib("png", "png_row", use("pw"), use("png"), kit.bytes_str(use("rowbuf"))),
            ),
            kit.lib("png", "png_end", kit.m(use("pw"), "move", builder.tuple()), use("png")),
            kit.check(kit.eq(builder.field(use("png"), "len"), builder.number(PNG_LENGTH))),
            *[
                kit.check(kit.eq(png_byte(builder.number(i)), builder.number(byte)))
                for i, byte in enumerate([137, 80, 78, 71])
            ],
            *[
                kit.check(kit.eq(png_byte(builder.number(8 + 8 + 13 + i)), builder.number(byte)))
                for i, byte in enumerate(struct.pack(">I", IHDR_CRC))
            ],
            *[
                kit.check(
                    kit.eq(
                        png_byte(kit.sub(builder.field(use("png"), "len"), builder.number(4 - i))), builder.number(byte)
                    )
                )
                for i, byte in enumerate([0xAE, 0x42, 0x60, 0x82])
            ],
        ]
        # RGB: the yellow covers the blue where they cross (a fresh image, assigned over the old one)
        out += [
            builder.module_builder.set(
                use("img"),
                kit.lib(
                    "tiles",
                    "rt_new",
                    builder.number(WIDTH),
                    builder.number(HEIGHT),
                    kit.f64(0),
                    kit.f64(0),
                    kit.f64(MILLIMETERS_PER_PIXEL),
                ),
            ),
            builder.module_builder.set(use("color"), kit.lib("color", "rc_model", color_model_constant("rgb"))),
            *paint("rgb", "horiz", blue),
            *paint("rgb", "vert", yellow),
            builder.sequence(
                *rgb_at(32, 16),
                kit.check(kit.gt(use("r"), use("b"))),
                kit.check(kit.gt(use("g"), use("b"))),
            ),
        ]
        return out

    return wasi_test.module(
        builder,
        [
            ("math", math_llvm.FILE),
            ("types", editor_types.FILE),
            ("spline", vector_spline.FILE),
            ("color", raster_color.FILE),
            ("tiles", raster_tiles.FILE),
            ("brush", raster_brush.FILE),
            ("png", image_png.FILE),
        ],
        checks,
    )
