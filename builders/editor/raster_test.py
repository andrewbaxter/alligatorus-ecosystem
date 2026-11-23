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
from .raster_brush import BRUSH_FIELDS, BRUSH_INTS, DAB_FIELDS

W, H, MMPP = 64, 32, 0.5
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
IHDR = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
IHDR_CRC = zlib.crc32(b"IHDR" + IHDR)
PNG_LEN = 8 + (12 + 13) + (12 + 9) + (12 + 2 + 5 + H * (1 + 3 * W) + 4) + 12


def module(builder):
    def checks(k):
        v = builder.use

        def S(f, *args):
            return k.lib("spline", f, *args)

        def nat(sp, name, i):
            """The field `name` of node `i` of the spline `sp`."""
            node = builder.module_builder.as_(
                k.m(builder.field(sp, "nodes"), "at", i),
                builder.lower(builder.field(builder.use("spline"), "node_mut")),
            )
            return builder.field(node, name)

        def stroke(name, pts):
            """Statements binding `name` to an owned samples record of the line through `pts`, sampled a quarter
            millimetre apart."""
            out = [builder.let(name + "_n", S("sp_new", builder.number(0)))]
            for i, (px_, py_) in enumerate(pts):
                out += [
                    builder.let("nd", S("sp_push", v(name + "_n"))),
                    k.set(nat(v(name + "_n"), "x", v("nd")), k.f64(px_)),
                    k.set(nat(v(name + "_n"), "y", v("nd")), k.f64(py_)),
                    k.set(nat(v(name + "_n"), "t", v("nd")), k.f64(i * 1000.0)),
                ]
            out += [
                builder.let(name + "_s", S("segs_new")),
                S("sp_prepare", v(name + "_n"), v(name + "_s")),
                builder.let(name, S("samples_new")),
                S("sp_sample", v(name + "_n"), v(name + "_s"), k.f64(0.25), v(name)),
            ]
            return out

        def cm(name):
            """The color model constant `name` (`rgb` or `km`)."""
            return builder.call(builder.lower(builder.field(builder.use("color"), "cmodel_" + name)), builder.tuple())

        def paint(model, stroke_name, color):
            """Paints the stroke `stroke_name` (sampled again: the job takes the samples) in `color` (the model
            `model`, a name) on `img` with a job of its own."""
            return [
                builder.let(
                    "st", builder.call(builder.lower(builder.field(builder.use("color"), "rgbs_new")), builder.tuple())
                ),
                k.m(
                    v("st"),
                    "push",
                    builder.module_builder.as_(
                        builder.tuple(*[k.f64(c) for c in color]),
                        builder.lower(builder.field(builder.use("color"), "rgb_t")),
                    ),
                ),
                builder.let("copy", S("samples_new")),
                S(
                    "sp_sample",
                    v(stroke_name + "_n"),
                    v(stroke_name + "_s"),
                    k.f64(0.25),
                    v("copy"),
                ),
                builder.let(
                    "job",
                    k.lib(
                        "brush",
                        "br_new",
                        k.lib("color", "rc_model", cm(model)),
                        v("brush"),
                        v("st"),
                    ),
                ),
                # the samples as dabs: full pressure, no speed or tilt
                builder.let("dabs", k.lib("brush", "dabs_new", builder.tuple())),
                k.for_(
                    "j",
                    k.num(0, "t_usize"),
                    builder.field(v("copy"), "len"),
                    "dabs",
                    k.m(
                        v("dabs"),
                        "push",
                        builder.module_builder.as_(
                            builder.record(
                                *[
                                    builder.entry(name, val)
                                    for name, val in zip(
                                        DAB_FIELDS,
                                        [
                                            builder.field(k.m(v("copy"), "at", v("j")), "x"),
                                            builder.field(k.m(v("copy"), "at", v("j")), "y"),
                                            builder.field(k.m(v("copy"), "at", v("j")), "tx"),
                                            builder.field(k.m(v("copy"), "at", v("j")), "ty"),
                                            k.f64(1),
                                            k.f64(0),
                                            k.f64(0),
                                            k.f64(0),
                                            builder.field(k.m(v("copy"), "at", v("j")), "t"),
                                        ],
                                    )
                                ]
                            ),
                            builder.lower(builder.field(builder.use("brush"), "dab_t")),
                        ),
                    ),
                ),
                k.lib("brush", "br_stroke", v("job"), k.m(v("dabs"), "move", builder.tuple())),
                k.lib("brush", "br_start", v("job")),
                k.check(k.eq(k.lib("brush", "br_step", v("job"), v("img"), builder.number(3)), builder.number(3))),
                k.loop(
                    "paint",
                    k.if_(
                        k.lt(
                            k.lib("brush", "br_step", v("job"), v("img"), builder.number(50)),
                            builder.number(50),
                        ),
                        k.brk("paint"),
                    ),
                ),
            ]

        def rgb_at(px_, py_):
            # the tile index first: `rt_data`'s result borrows the image mutably until `rgb` returns
            return [
                builder.let("local", k.lib("tiles", "rt_local", v("img"), builder.number(px_), builder.number(py_))),
                builder.let(
                    "rgb",
                    k.m(
                        v("color"),
                        "rgb",
                        builder.tuple(
                            k.lib(
                                "tiles",
                                "rt_data",
                                v("img"),
                                k.lib("tiles", "rt_tile_at", v("img"), builder.number(px_), builder.number(py_)),
                            ),
                            v("local"),
                        ),
                    ),
                ),
                builder.let("r", builder.module_builder.field(v("rgb"), builder.number(0))),
                builder.let("g", builder.module_builder.field(v("rgb"), builder.number(1))),
                builder.let("b", builder.module_builder.field(v("rgb"), builder.number(2))),
            ]

        def png_byte(i):
            return builder.module_builder.as_(k.m(v("png"), "at", i), k.lo("t_i32"))

        out = [
            builder.let(
                "brush",
                k.lib(
                    "brush",
                    "brush_make",
                    builder.record(
                        *[
                            builder.entry(
                                name,
                                (k.i32(BRUSH_VALUES[name]) if name in BRUSH_INTS else k.f64(BRUSH_VALUES[name])),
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
            builder.let("color", k.lib("color", "rc_model", cm("km"))),
            builder.let(
                "img",
                k.lib("tiles", "rt_new", builder.number(W), builder.number(H), k.f64(0), k.f64(0), k.f64(MMPP)),
            ),
            *paint("km", "horiz", blue),
            *paint("km", "vert", yellow),
            builder.sequence(
                *rgb_at(32, 16),
                k.check(k.gt(v("g"), v("r"))),
                k.check(k.gt(v("g"), v("b"))),
            ),
            builder.sequence(
                *rgb_at(10, 16),
                k.check(k.gt(v("b"), v("r"))),
                k.check(k.gt(v("b"), v("g"))),
            ),
            builder.sequence(
                *rgb_at(32, 4),
                k.check(k.gt(v("r"), v("b"))),
                k.check(k.gt(v("g"), v("b"))),
            ),
            # bare paper is white
            builder.sequence(
                *rgb_at(60, 30),
                k.check(k.gt(v("r"), builder.number(0.9))),
                k.check(k.gt(v("b"), builder.number(0.9))),
            ),
            k.check(k.lib("tiles", "rt_dirty", v("img"), builder.number(0))),
            # the strokes touched the one tile of a small image; on a large image, few of its many
            k.check(k.eq(k.lib("tiles", "rt_used", v("img")), builder.number(1))),
            builder.sequence(
                builder.let(
                    "big",
                    k.lib(
                        "tiles",
                        "rt_new",
                        builder.number(4000),
                        builder.number(4000),
                        k.f64(0),
                        k.f64(0),
                        k.f64(MMPP),
                    ),
                ),
                k.check(k.eq(k.lib("tiles", "rt_used", v("big")), builder.number(0))),
                builder.module_builder.set(v("img"), k.m(v("big"), "move", builder.tuple())),
                *paint("km", "horiz", blue),
                k.check(k.ge(k.lib("tiles", "rt_used", v("img")), builder.number(1))),
                k.check(k.lt(k.lib("tiles", "rt_used", v("img")), builder.number(16))),
                builder.module_builder.set(
                    v("img"),
                    k.lib(
                        "tiles",
                        "rt_new",
                        builder.number(W),
                        builder.number(H),
                        k.f64(0),
                        k.f64(0),
                        k.f64(MMPP),
                    ),
                ),
                *paint("km", "horiz", blue),
                # a new tile is dirty whole (uploaded whole); once uploaded and cleaned, one horizontal stroke dirties
                # a band of it: the rectangle the next upload yields spans the stroke's length but not the tile's height
                builder.let("tbuf", k.call("bytes_new", builder.tuple())),
                builder.sequence(
                    builder.let(
                        "whole",
                        k.lib(
                            "tiles",
                            "rt_tile_rgba",
                            v("img"),
                            builder.number(0),
                            v("color"),
                            v("tbuf"),
                        ),
                    )
                ),
                k.lib("tiles", "rt_clean", v("img"), builder.number(0)),
                *paint("km", "horiz", blue),
                builder.let(
                    "drect",
                    k.lib("tiles", "rt_tile_rgba", v("img"), builder.number(0), v("color"), v("tbuf")),
                ),
                k.check(
                    k.gt(k.sub(builder.field(v("drect"), "x1"), builder.field(v("drect"), "x0")), builder.number(20))
                ),
                k.check(
                    k.lt(
                        k.sub(builder.field(v("drect"), "y1"), builder.field(v("drect"), "y0")),
                        builder.number(H - 1),
                    )
                ),
                # the stroke runs at y = 8 mm, 16 px
                k.check(k.le(builder.field(v("drect"), "y0"), builder.number(16))),
                k.check(k.ge(builder.field(v("drect"), "y1"), builder.number(16))),
                *paint("km", "vert", yellow),
            ),
            # the PNG of it, row by row
            builder.let("png", k.call("bytes_new", builder.tuple())),
            builder.let("pw", k.lib("png", "png_begin", v("png"), builder.number(W), builder.number(H), k.f64(300))),
            builder.let("rowbuf", k.call("bytes_new", builder.tuple())),
            k.for_(
                "y",
                0,
                builder.number(H),
                "rows",
                k.lib("tiles", "rt_rgb8_row", v("img"), v("color"), v("y"), v("rowbuf")),
                k.check(k.eq(builder.field(v("rowbuf"), "len"), builder.number(W * 3))),
                k.lib("png", "png_row", v("pw"), v("png"), k.bytes_str(v("rowbuf"))),
            ),
            k.lib("png", "png_end", k.m(v("pw"), "move", builder.tuple()), v("png")),
            k.check(k.eq(builder.field(v("png"), "len"), builder.number(PNG_LEN))),
            *[k.check(k.eq(png_byte(builder.number(i)), builder.number(b))) for i, b in enumerate([137, 80, 78, 71])],
            *[
                k.check(k.eq(png_byte(builder.number(8 + 8 + 13 + i)), builder.number(b)))
                for i, b in enumerate(struct.pack(">I", IHDR_CRC))
            ],
            *[
                k.check(k.eq(png_byte(k.sub(builder.field(v("png"), "len"), builder.number(4 - i))), builder.number(b)))
                for i, b in enumerate([0xAE, 0x42, 0x60, 0x82])
            ],
        ]
        # RGB: the yellow covers the blue where they cross (a fresh image, assigned over the old one)
        out += [
            builder.module_builder.set(
                v("img"),
                k.lib("tiles", "rt_new", builder.number(W), builder.number(H), k.f64(0), k.f64(0), k.f64(MMPP)),
            ),
            builder.module_builder.set(v("color"), k.lib("color", "rc_model", cm("rgb"))),
            *paint("rgb", "horiz", blue),
            *paint("rgb", "vert", yellow),
            builder.sequence(
                *rgb_at(32, 16),
                k.check(k.gt(v("r"), v("b"))),
                k.check(k.gt(v("g"), v("b"))),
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
