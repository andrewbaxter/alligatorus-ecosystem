"""raster_test.atz: a WASI app checking raster_color.atz, raster_tiles.atz, raster_brush.atz and image_png.atz: a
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
            return kit.library_call("spline", function, *arguments)

        def node_field(spline, name, i):
            """The field `name` of node `i` of the spline `spline`."""
            node = builder.module_builder.as_(
                kit.call_method(builder.field(spline, "nodes"), "at", i),
                builder.lower(builder.field(builder.use("spline"), "node_mut")),
            )
            return builder.field(node, name)

        def stroke(name, points):
            """Statements binding `name` to an owned samples record of the line through `points`, sampled a quarter
            millimetre apart."""
            out = [builder.let(name + "_spline", spline_call("spline_new", builder.number(0)))]
            for i, (point_x, point_y) in enumerate(points):
                out += [
                    builder.let("node", spline_call("spline_push", use(name + "_spline"))),
                    kit.set(node_field(use(name + "_spline"), "x", use("node")), kit.f64(point_x)),
                    kit.set(node_field(use(name + "_spline"), "y", use("node")), kit.f64(point_y)),
                    kit.set(node_field(use(name + "_spline"), "t", use("node")), kit.f64(i * 1000.0)),
                ]
            out += [
                builder.let(name + "_segments", spline_call("segments_new")),
                spline_call("spline_prepare", use(name + "_spline"), use(name + "_segments")),
                builder.let(name, spline_call("samples_new")),
                spline_call("spline_sample", use(name + "_spline"), use(name + "_segments"), kit.f64(0.25), use(name)),
            ]
            return out

        def color_model_constant(name):
            """The color model constant `name` (`rgb` or `km`)."""
            return builder.call(
                builder.lower(builder.field(builder.use("color"), "color_model_" + name)), builder.tuple()
            )

        # `paint_stroke(image, brush, spline, segments, model, red, green, blue)`: paints the stroke of `spline` and
        # `segments` (sampled again: the job takes the samples) in the color (red, green, blue) of the model `model` on
        # `image` with a job of its own; whether the job's first step painted all three dabs it was given.
        for name, library in [
            ("image_mut", "tiles"),
            ("brush_ref", "brush"),
            ("spline_ref", "spline"),
            ("segments_ref", "spline"),
            ("color_model_type", "color"),
        ]:
            kit.extra.append(builder.let(name, builder.field(use(library), name)))
        kit.dependency(
            kit.extra,
            "paint_stroke",
            ["image", "brush", "spline", "segments", "model", "red", "green", "blue"],
            [
                "image_mut",
                "brush_ref",
                "spline_ref",
                "segments_ref",
                "color_model_type",
                "type_f64",
                "type_f64",
                "type_f64",
            ],
            "type_bool",
            builder.let(
                "stops",
                builder.call(builder.lower(builder.field(builder.use("color"), "rgbs_new")), builder.tuple()),
            ),
            kit.call_method(
                use("stops"),
                "push",
                builder.module_builder.as_(
                    builder.tuple(use("red"), use("green"), use("blue")),
                    builder.lower(builder.field(builder.use("color"), "rgb_type")),
                ),
            ),
            builder.let("copy", spline_call("samples_new")),
            spline_call("spline_sample", use("spline"), use("segments"), kit.f64(0.25), use("copy")),
            builder.let(
                "job",
                kit.library_call(
                    "brush",
                    "brush_new",
                    kit.library_call("color", "color_new", use("model")),
                    use("brush"),
                    use("stops"),
                ),
            ),
            # the samples as dabs: full pressure, no speed or tilt
            builder.let("dabs", kit.library_call("brush", "dabs_new", builder.tuple())),
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                builder.field(use("copy"), "len"),
                "dabs",
                kit.call_method(
                    use("dabs"),
                    "push",
                    builder.module_builder.as_(
                        builder.record(
                            *[
                                builder.entry(name, value)
                                for name, value in zip(
                                    DAB_FIELDS,
                                    [
                                        builder.field(kit.call_method(use("copy"), "at", use("j")), "x"),
                                        builder.field(kit.call_method(use("copy"), "at", use("j")), "y"),
                                        builder.field(kit.call_method(use("copy"), "at", use("j")), "tangent_x"),
                                        builder.field(kit.call_method(use("copy"), "at", use("j")), "tangent_y"),
                                        kit.f64(1),
                                        kit.f64(0),
                                        kit.f64(0),
                                        kit.f64(0),
                                        builder.field(kit.call_method(use("copy"), "at", use("j")), "t"),
                                    ],
                                )
                            ]
                        ),
                        builder.lower(builder.field(builder.use("brush"), "dab_type")),
                    ),
                ),
            ),
            kit.library_call(
                "brush", "brush_stroke", use("job"), kit.call_method(use("dabs"), "move", builder.tuple())
            ),
            kit.library_call("brush", "brush_start", use("job")),
            builder.let(
                "first",
                kit.equal(
                    kit.library_call("brush", "brush_step", use("job"), use("image"), builder.number(3)),
                    builder.number(3),
                ),
            ),
            kit.loop(
                "paint",
                kit.if_(
                    kit.less(
                        kit.library_call("brush", "brush_step", use("job"), use("image"), builder.number(50)),
                        builder.number(50),
                    ),
                    kit.break_("paint"),
                ),
            ),
            builder.return_(use("first")),
        )

        def paint(model, stroke_name, color):
            """Paints the stroke `stroke_name` in `color` (the model `model`, a name) on `image` (`paint_stroke`),
            checking its first step."""
            return [
                kit.check(
                    kit.call(
                        "paint_stroke",
                        use("image"),
                        use("brush"),
                        use(stroke_name + "_spline"),
                        use(stroke_name + "_segments"),
                        color_model_constant(model),
                        *[kit.f64(channel) for channel in color],
                    )
                )
            ]

        def rgb_at(pixel_x, pixel_y):
            # the tile index first: `image_tile_data`'s result borrows the image mutably until `rgb` returns
            return [
                builder.let(
                    "local",
                    kit.library_call(
                        "tiles", "image_local_index", use("image"), builder.number(pixel_x), builder.number(pixel_y)
                    ),
                ),
                builder.let(
                    "rgb",
                    kit.call_method(
                        use("color"),
                        "rgb",
                        builder.tuple(
                            kit.library_call(
                                "tiles",
                                "image_tile_data",
                                use("image"),
                                kit.library_call(
                                    "tiles",
                                    "image_tile_at",
                                    use("image"),
                                    builder.number(pixel_x),
                                    builder.number(pixel_y),
                                ),
                            ),
                            use("local"),
                        ),
                    ),
                ),
                builder.let("red", builder.module_builder.field(use("rgb"), builder.number(0))),
                builder.let("green", builder.module_builder.field(use("rgb"), builder.number(1))),
                builder.let("blue", builder.module_builder.field(use("rgb"), builder.number(2))),
            ]

        def png_byte(i):
            return builder.module_builder.as_(kit.call_method(use("png"), "at", i), kit.lower_use("type_i32"))

        out = [
            builder.let(
                "brush",
                kit.library_call(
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
            *stroke("horizontal", [(2, 8), (30, 8)]),
            *stroke("vertical", [(16, 1), (16, 15)]),
        ]
        blue = (0.1, 0.2, 0.9)
        yellow = (0.95, 0.85, 0.1)
        # Kubelka-Munk: blue, then yellow across it: green where they cross, each color alone elsewhere
        out += [
            builder.let("color", kit.library_call("color", "color_new", color_model_constant("km"))),
            builder.let(
                "image",
                kit.library_call(
                    "tiles",
                    "image_new",
                    builder.number(WIDTH),
                    builder.number(HEIGHT),
                    kit.f64(0),
                    kit.f64(0),
                    kit.f64(MILLIMETERS_PER_PIXEL),
                ),
            ),
            *paint("km", "horizontal", blue),
            *paint("km", "vertical", yellow),
            builder.sequence(
                *rgb_at(32, 16),
                kit.check(kit.greater(use("green"), use("red"))),
                kit.check(kit.greater(use("green"), use("blue"))),
            ),
            builder.sequence(
                *rgb_at(10, 16),
                kit.check(kit.greater(use("blue"), use("red"))),
                kit.check(kit.greater(use("blue"), use("green"))),
            ),
            builder.sequence(
                *rgb_at(32, 4),
                kit.check(kit.greater(use("red"), use("blue"))),
                kit.check(kit.greater(use("green"), use("blue"))),
            ),
            # bare paper is white
            builder.sequence(
                *rgb_at(60, 30),
                kit.check(kit.greater(use("red"), builder.number(0.9))),
                kit.check(kit.greater(use("blue"), builder.number(0.9))),
            ),
            kit.check(kit.library_call("tiles", "image_tile_dirty", use("image"), builder.number(0))),
            # the strokes touched the one tile of a small image; on a large image, few of its many
            kit.check(kit.equal(kit.library_call("tiles", "image_allocated_count", use("image")), builder.number(1))),
            builder.sequence(
                builder.let(
                    "big",
                    kit.library_call(
                        "tiles",
                        "image_new",
                        builder.number(4000),
                        builder.number(4000),
                        kit.f64(0),
                        kit.f64(0),
                        kit.f64(MILLIMETERS_PER_PIXEL),
                    ),
                ),
                kit.check(kit.equal(kit.library_call("tiles", "image_allocated_count", use("big")), builder.number(0))),
                builder.module_builder.set(use("image"), kit.call_method(use("big"), "move", builder.tuple())),
                *paint("km", "horizontal", blue),
                kit.check(
                    kit.greater_equal(
                        kit.library_call("tiles", "image_allocated_count", use("image")), builder.number(1)
                    )
                ),
                kit.check(
                    kit.less(kit.library_call("tiles", "image_allocated_count", use("image")), builder.number(16))
                ),
                builder.module_builder.set(
                    use("image"),
                    kit.library_call(
                        "tiles",
                        "image_new",
                        builder.number(WIDTH),
                        builder.number(HEIGHT),
                        kit.f64(0),
                        kit.f64(0),
                        kit.f64(MILLIMETERS_PER_PIXEL),
                    ),
                ),
                *paint("km", "horizontal", blue),
                # a new tile is dirty whole (uploaded whole); once uploaded and cleaned, one horizontal stroke dirties
                # a band of it: the rectangle the next upload yields spans the stroke's length but not the tile's height
                builder.let("tile_buffer", kit.call("bytes_new", builder.tuple())),
                builder.sequence(
                    builder.let(
                        "whole",
                        kit.library_call(
                            "tiles",
                            "image_tile_rgba",
                            use("image"),
                            builder.number(0),
                            use("color"),
                            use("tile_buffer"),
                        ),
                    )
                ),
                kit.library_call("tiles", "image_tile_clean", use("image"), builder.number(0)),
                *paint("km", "horizontal", blue),
                builder.let(
                    "dirty_rectangle",
                    kit.library_call(
                        "tiles", "image_tile_rgba", use("image"), builder.number(0), use("color"), use("tile_buffer")
                    ),
                ),
                kit.check(
                    kit.greater(
                        kit.subtract(
                            builder.field(use("dirty_rectangle"), "x1"), builder.field(use("dirty_rectangle"), "x0")
                        ),
                        builder.number(20),
                    )
                ),
                kit.check(
                    kit.less(
                        kit.subtract(
                            builder.field(use("dirty_rectangle"), "y1"), builder.field(use("dirty_rectangle"), "y0")
                        ),
                        builder.number(HEIGHT - 1),
                    )
                ),
                # the stroke runs at y = 8 mm, 16 px
                kit.check(kit.less_equal(builder.field(use("dirty_rectangle"), "y0"), builder.number(16))),
                kit.check(kit.greater_equal(builder.field(use("dirty_rectangle"), "y1"), builder.number(16))),
                *paint("km", "vertical", yellow),
            ),
            # the PNG of it, row by row
            builder.let("png", kit.call("bytes_new", builder.tuple())),
            builder.let(
                "png_writer",
                kit.library_call(
                    "png", "png_begin", use("png"), builder.number(WIDTH), builder.number(HEIGHT), kit.f64(300)
                ),
            ),
            builder.let("row_buffer", kit.call("bytes_new", builder.tuple())),
            kit.for_(
                "y",
                0,
                builder.number(HEIGHT),
                "rows",
                kit.library_call("tiles", "image_rgb8_row", use("image"), use("color"), use("y"), use("row_buffer")),
                kit.check(kit.equal(builder.field(use("row_buffer"), "len"), builder.number(WIDTH * 3))),
                kit.library_call("png", "png_row", use("png_writer"), use("png"), kit.bytes_string(use("row_buffer"))),
            ),
            kit.library_call("png", "png_end", kit.call_method(use("png_writer"), "move", builder.tuple()), use("png")),
            kit.check(kit.equal(builder.field(use("png"), "len"), builder.number(PNG_LENGTH))),
            *[
                kit.check(kit.equal(png_byte(builder.number(i)), builder.number(byte)))
                for i, byte in enumerate([137, 80, 78, 71])
            ],
            *[
                kit.check(kit.equal(png_byte(builder.number(8 + 8 + 13 + i)), builder.number(byte)))
                for i, byte in enumerate(struct.pack(">I", IHDR_CRC))
            ],
            *[
                kit.check(
                    kit.equal(
                        png_byte(kit.subtract(builder.field(use("png"), "len"), builder.number(4 - i))),
                        builder.number(byte),
                    )
                )
                for i, byte in enumerate([0xAE, 0x42, 0x60, 0x82])
            ],
        ]
        # RGB: the yellow covers the blue where they cross (a fresh image, assigned over the old one)
        out += [
            builder.module_builder.set(
                use("image"),
                kit.library_call(
                    "tiles",
                    "image_new",
                    builder.number(WIDTH),
                    builder.number(HEIGHT),
                    kit.f64(0),
                    kit.f64(0),
                    kit.f64(MILLIMETERS_PER_PIXEL),
                ),
            ),
            builder.module_builder.set(
                use("color"), kit.library_call("color", "color_new", color_model_constant("rgb"))
            ),
            *paint("rgb", "horizontal", blue),
            *paint("rgb", "vertical", yellow),
            builder.sequence(
                *rgb_at(32, 16),
                kit.check(kit.greater(use("red"), use("blue"))),
                kit.check(kit.greater(use("green"), use("blue"))),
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
