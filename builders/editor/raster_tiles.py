"""raster-tiles.atz: a painted image (llvm target; dependencies, typed with the ecosystem's libraries): `w` x `h`
pixels of wet ink (four f32 each, raster-color.atz's models; `color` a model value, borrowed) over a world rectangle,
held as tiles of TILE x TILE pixels (edge tiles smaller) that are allocated when first painted on and redrawn when
painted on; an absent tile is paper.

An image is an owned record (`img_t`; `img_ref`/`img_mut` its borrow types, which the `rt_*` take):
`rt_new(w, h, x0, y0, mmpp)` makes one whose top-left pixel corner is at world (x0, y0) mm, `mmpp` mm per pixel
(owned: dropping it frees the tiles); its fields `w`, `h`, `x0`, `y0`, `mmpp` read it back. A pixel's tile is
`rt_tile_at(img, x, y)` (a tile index, row by row) and `rt_local(img, x, y)` its index in that tile's pixels (both
`usize`: the image's dimensions and pixel coordinates are i32 geometry, its tile and pixel positions `usize`s;
`to_index`/`to_coord` in the builders convert between them); `rt_data(img, i)` is tile `i`'s pixels (an `f32s` of
`rt_tile_w * rt_tile_h * 4`), allocated zeroed when absent; `rt_has(img, i)` whether it is allocated and `rt_used(img)`
how many are (a `usize`). `rt_mark(img, x0, y0, x1, y1)` makes the allocated tiles over a pixel rectangle (inclusive)
dirty: each tile keeps the rectangle (tile pixels, inclusive: `drect_t`, a record x0, y0, x1, y1 of i32) painted on
since its last redraw. Tiles: `rt_tiles(img)` is their count (a `usize`), `rt_dirty(img, i)` /
`rt_clean(img, i)` (an absent tile is never dirty), `rt_tile_w(img, i)` and `rt_tile_h(img, i)`,
`rt_tile_rect(img, i)` (its world rectangle: `rect_t`, a record x0, y0, x1, y1 of f64), `rt_tile_rgba(img, i, color,
out)`
(the dirty rectangle's pixels, the whole tile when absent or never redrawn, as opaque RGBA8 rows over white into
the emptied `bytes` `out`; yields that rectangle). `rt_rgb8_row(img, color, y, out)` writes row `y` as RGB8 the
same way (paper where no tile is)."""

from .component import imports, record, use, vec
from ..eco_mb import entry
from . import component, editor_types, raster_color
from ..llvm.kit import Kit, library

FILE = "raster-tiles.atz"
TILE = 256


def to_index(k, val):
    """Builders: `val`, a non-negative i32 offset of pixels or tiles inside an image (every caller clips its pixel
    coordinates to the image first), as the `usize` position of a tile or of a pixel's values: the one conversion from
    the image's i32 geometry to positions, a `wrap` (lossless for a non-negative i32 at both pointer widths)."""
    return k.wrap(val, "t_usize")


def to_coord(k, i):
    """Builders: the tile position `i` (a `usize` below the tile count, which fits an i32 as the image's pixel count
    does) as an i32 for the image's geometry: a `wrap`."""
    return k.wrap(i, "t_i32")


TYPE_EXPORTS = [
    "img_t",
    "img_ref",
    "img_mut",
    "rect_t",
    "drect_t",
]
EXPORTS = [
    "rt_new",
    "rt_tile_at",
    "rt_local",
    "rt_data",
    "rt_has",
    "rt_used",
    "rt_mark",
    "rt_tiles",
    "rt_dirty",
    "rt_clean",
    "rt_tile_w",
    "rt_tile_h",
    "rt_tile_rect",
    "rt_tile_rgba",
    "rt_rgb8_row",
]


def module(builder):
    k = Kit(builder)
    x = []
    k.bind(x)
    imports(
        builder,
        x,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("option", "option-llvm.atz"),
        ("types", editor_types.FILE),
        ("color", raster_color.FILE),
        ("lifetimes", "lifetimes.atz"),
    )
    use(builder, x, "types", editor_types.EXPORTS)
    for name, elem in [("rect_t", "t_f64"), ("drect_t", "t_i32")]:
        x.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "record"),
                    builder.record(*[entry(f, builder.use(elem)) for f in editor_types.RECT_FIELDS]),
                ),
            )
        )
    x.append(
        builder.let("drect_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("drect_t")))
    )
    for f in ["t", "some", "none"]:
        x.append(builder.let("drect_opt_" + f, builder.field(builder.use("drect_opt_r"), "type" if f == "t" else f)))
    # a tile: its pixels and the rectangle painted on since its last redraw
    record(builder, x, "tile", [("data", "f32s_t"), ("dirty", "drect_opt_t")])
    x.append(
        builder.let("tile_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("tile_t")))
    )
    for f in ["t", "some", "none"]:
        x.append(builder.let("tile_opt_" + f, builder.field(builder.use("tile_opt_r"), "type" if f == "t" else f)))
    vec(builder, x, "tiles", "tile_opt_t")
    record(
        builder,
        x,
        "img",
        [
            ("w", "t_i32"),
            ("h", "t_i32"),
            ("tx", "t_i32"),
            ("ty", "t_i32"),
            ("x0", "t_f64"),
            ("y0", "t_f64"),
            ("mmpp", "t_f64"),
            ("tiles", "tiles_t"),
            ("used", "t_usize"),
            ("paper", "f32s_t"),
        ],
    )
    use(builder, x, "color", ["color_ref"])
    v = builder.use

    def C(fn, *args):
        return k.lib("color", fn, *args)

    def g(name):
        return builder.field(v("img"), name)

    def f32(val):
        return builder.module_builder.as_(builder.number(val), k.lo("t_f32"))

    k.dep(
        x,
        "rt_new",
        ["w", "h", "x0", "y0", "mmpp"],
        ["t_i32", "t_i32", "t_f64", "t_f64", "t_f64"],
        "img_t",
        builder.sequence(
            builder.let("tx", k.div(k.add(v("w"), builder.number(TILE - 1)), builder.number(TILE))),
            builder.let("ty", k.div(k.add(v("h"), builder.number(TILE - 1)), builder.number(TILE))),
            builder.let("tiles", k.call("tiles_new", builder.tuple())),
            k.for_(
                "i",
                0,
                k.mul(v("tx"), v("ty")),
                "tiles",
                k.m(v("tiles"), "push", k.call("tile_opt_none", builder.tuple())),
            ),
            # one unpainted pixel: what an absent tile shows
            builder.let("paper", k.call("f32s_new", builder.tuple())),
            k.for_("i", 0, builder.number(4), "paper", k.m(v("paper"), "push", f32(0))),
            builder.return_(
                k.call(
                    "img_make",
                    builder.record(
                        entry("w", v("w")),
                        entry("h", v("h")),
                        entry("tx", v("tx")),
                        entry("ty", v("ty")),
                        entry("x0", v("x0")),
                        entry("y0", v("y0")),
                        entry("mmpp", v("mmpp")),
                        entry("tiles", k.m(v("tiles"), "move", builder.tuple())),
                        entry("used", k.num(0, "t_usize")),
                        entry("paper", k.m(v("paper"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )

    def tile_x(i):
        return k.mul(k.rem(to_coord(k, i), g("tx")), builder.number(TILE))

    def tile_y(i):
        return k.mul(k.div(to_coord(k, i), g("tx")), builder.number(TILE))

    def drect(x0, y0, x1, y1):
        return k.make("drect_t", x0=x0, y0=y0, x1=x1, y1=y1)

    def imin(a, b):
        return k.if_else(k.lt(a, b), a, b)

    def imax(a, b):
        return k.if_else(k.gt(a, b), a, b)

    k.dep(
        x,
        "rt_tile_w",
        ["img", "i"],
        ["img_ref", "t_usize"],
        "t_i32",
        builder.return_(
            k.if_else(
                k.gt(k.add(tile_x(v("i")), builder.number(TILE)), g("w")),
                k.sub(g("w"), tile_x(v("i"))),
                k.i32(TILE),
            )
        ),
    )
    k.dep(
        x,
        "rt_tile_h",
        ["img", "i"],
        ["img_ref", "t_usize"],
        "t_i32",
        builder.return_(
            k.if_else(
                k.gt(k.add(tile_y(v("i")), builder.number(TILE)), g("h")),
                k.sub(g("h"), tile_y(v("i"))),
                k.i32(TILE),
            )
        ),
    )
    k.dep(
        x,
        "rt_tile_at",
        ["img", "x", "y"],
        ["img_ref", "t_i32", "t_i32"],
        "t_usize",
        builder.return_(
            to_index(k, k.add(k.mul(k.div(v("y"), builder.number(TILE)), g("tx")), k.div(v("x"), builder.number(TILE))))
        ),
    )
    k.dep(
        x,
        "rt_local",
        ["img", "x", "y"],
        ["img_ref", "t_i32", "t_i32"],
        "t_usize",
        builder.sequence(
            builder.let(
                "tw",
                k.call(
                    "rt_tile_w",
                    v("img"),
                    k.call("rt_tile_at", v("img"), v("x"), v("y")),
                ),
            ),
            builder.return_(
                to_index(
                    k,
                    k.mul(
                        k.add(
                            k.mul(k.rem(v("y"), builder.number(TILE)), v("tw")),
                            k.rem(v("x"), builder.number(TILE)),
                        ),
                        builder.number(4),
                    ),
                )
            ),
        ),
    )
    k.dep(
        x,
        "rt_has",
        ["img", "i"],
        ["img_ref", "t_usize"],
        "t_bool",
        builder.return_(
            builder.match_of(
                k.m(g("tiles"), "at", v("i")),
                "_",
                None,
                entry("some", k.b(True)),
                entry("none", k.b(False)),
            )
        ),
    )
    k.dep(x, "rt_used", ["img"], ["img_ref"], "t_usize", builder.return_(k.val(g("used"), "t_usize")))
    # Tile `i`'s pixels, allocated zeroed (unpainted) when absent.
    # its result borrows the image (lifetimes.atz's `func`: reached from `img`, held as long as the caller holds it)
    k.ldep(
        x,
        "rt_data",
        ["img", "i"],
        ["img_mut", "t_usize"],
        "f32s_mut",
        builder.sequence(
            k.if_(
                k.not_(k.call("rt_has", v("img"), v("i"))),
                builder.let("tw", k.call("rt_tile_w", v("img"), v("i"))),
                builder.let("th", k.call("rt_tile_h", v("img"), v("i"))),
                builder.let("data", k.call("f32s_new", builder.tuple())),
                k.m(v("data"), "zeroed", to_index(k, k.mul(k.mul(v("tw"), v("th")), builder.number(4)))),
                k.set(g("used"), k.add(g("used"), builder.number(1))),
                builder.sequence(
                    builder.let("tiles", k.mut(g("tiles"), "tiles")),
                    k.set(
                        k.m(v("tiles"), "at", v("i")),
                        k.call(
                            "tile_opt_some",
                            k.call(
                                "tile_make",
                                builder.record(
                                    entry("data", k.m(v("data"), "move", builder.tuple())),
                                    entry(
                                        "dirty",
                                        k.call(
                                            "drect_opt_some",
                                            drect(
                                                k.i32(0),
                                                k.i32(0),
                                                k.sub(v("tw"), builder.number(1)),
                                                k.sub(v("th"), builder.number(1)),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("tiles", k.mut(g("tiles"), "tiles")),
            builder.match_of(
                k.m(v("tiles"), "at", v("i")),
                "t",
                None,
                entry("some", k.ret(k.mut(builder.field(v("t"), "data"), "f32s"))),
                entry("none", component.trap(builder)),
            ),
        ),
    )

    def clamp_i(val, lo, hi):
        return k.if_else(k.lt(val, lo), lo, k.if_else(k.gt(val, hi), hi, val))

    # The dirty rectangle of tile `i` grown by the pixel rectangle (image pixels, inclusive) when the tile is
    # allocated.
    k.dep(
        x,
        "rt_mark_tile",
        ["img", "i", "x0", "y0", "x1", "y1"],
        ["img_mut", "t_usize"] + ["t_i32"] * 4,
        "t_void",
        builder.sequence(
            builder.let("ox", tile_x(v("i"))),
            builder.let("oy", tile_y(v("i"))),
            builder.let("tw", k.call("rt_tile_w", v("img"), v("i"))),
            builder.let("th", k.call("rt_tile_h", v("img"), v("i"))),
            builder.let("a", clamp_i(k.sub(v("x0"), v("ox")), k.i32(0), k.sub(v("tw"), builder.number(1)))),
            builder.let("b", clamp_i(k.sub(v("y0"), v("oy")), k.i32(0), k.sub(v("th"), builder.number(1)))),
            builder.let("c", clamp_i(k.sub(v("x1"), v("ox")), k.i32(0), k.sub(v("tw"), builder.number(1)))),
            builder.let("d", clamp_i(k.sub(v("y1"), v("oy")), k.i32(0), k.sub(v("th"), builder.number(1)))),
            builder.match_of(
                k.m(g("tiles"), "at", v("i")),
                "t",
                None,
                entry(
                    "some",
                    builder.match_of(
                        builder.field(v("t"), "dirty"),
                        "r",
                        None,
                        entry(
                            "some",
                            k.set(
                                builder.field(v("t"), "dirty"),
                                k.call(
                                    "drect_opt_some",
                                    drect(
                                        imin(v("a"), builder.field(v("r"), "x0")),
                                        imin(v("b"), builder.field(v("r"), "y0")),
                                        imax(v("c"), builder.field(v("r"), "x1")),
                                        imax(v("d"), builder.field(v("r"), "y1")),
                                    ),
                                ),
                            ),
                        ),
                        entry(
                            "none",
                            k.set(
                                builder.field(v("t"), "dirty"),
                                k.call(
                                    "drect_opt_some",
                                    drect(v("a"), v("b"), v("c"), v("d")),
                                ),
                            ),
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
        ),
    )
    k.dep(
        x,
        "rt_mark",
        ["img", "x0", "y0", "x1", "y1"],
        ["img_mut"] + ["t_i32"] * 4,
        "t_void",
        builder.sequence(
            # an empty rectangle (inclusive bounds crossed) marks nothing
            k.if_(k.or_(k.lt(v("x1"), v("x0")), k.lt(v("y1"), v("y0"))), k.ret()),
            builder.let(
                "ta",
                clamp_i(k.div(v("x0"), builder.number(TILE)), k.i32(0), k.sub(g("tx"), builder.number(1))),
            ),
            builder.let(
                "tb",
                clamp_i(k.div(v("x1"), builder.number(TILE)), k.i32(0), k.sub(g("tx"), builder.number(1))),
            ),
            builder.let(
                "tc",
                clamp_i(k.div(v("y0"), builder.number(TILE)), k.i32(0), k.sub(g("ty"), builder.number(1))),
            ),
            builder.let(
                "td",
                clamp_i(k.div(v("y1"), builder.number(TILE)), k.i32(0), k.sub(g("ty"), builder.number(1))),
            ),
            k.for_(
                "j",
                v("tc"),
                k.add(v("td"), builder.number(1)),
                "rows",
                k.for_(
                    "i",
                    v("ta"),
                    k.add(v("tb"), builder.number(1)),
                    "cols",
                    k.call(
                        "rt_mark_tile",
                        v("img"),
                        to_index(k, k.add(k.mul(v("j"), g("tx")), v("i"))),
                        v("x0"),
                        v("y0"),
                        v("x1"),
                        v("y1"),
                    ),
                ),
            ),
        ),
    )
    k.dep(
        x,
        "rt_tiles",
        ["img"],
        ["img_ref"],
        "t_usize",
        builder.return_(k.val(builder.field(g("tiles"), "len"), "t_usize")),
    )
    k.dep(
        x,
        "rt_dirty",
        ["img", "i"],
        ["img_ref", "t_usize"],
        "t_bool",
        builder.return_(
            builder.match_of(
                k.m(g("tiles"), "at", v("i")),
                "t",
                None,
                entry(
                    "some",
                    builder.match_of(
                        builder.field(v("t"), "dirty"),
                        "_",
                        None,
                        entry("some", k.b(True)),
                        entry("none", k.b(False)),
                    ),
                ),
                entry("none", k.b(False)),
            )
        ),
    )
    k.dep(
        x,
        "rt_clean",
        ["img", "i"],
        ["img_mut", "t_usize"],
        "t_void",
        builder.match_of(
            k.m(g("tiles"), "at", v("i")),
            "t",
            None,
            entry("some", k.set(builder.field(v("t"), "dirty"), k.call("drect_opt_none", builder.tuple()))),
            entry("none", builder.sequence()),
        ),
    )
    k.dep(
        x,
        "rt_tile_rect",
        ["img", "i"],
        ["img_ref", "t_usize"],
        "rect_t",
        builder.return_(
            k.make(
                "rect_t",
                x0=k.add(g("x0"), k.mul(k.to_f64(tile_x(v("i"))), g("mmpp"))),
                y0=k.add(g("y0"), k.mul(k.to_f64(tile_y(v("i"))), g("mmpp"))),
                x1=k.add(
                    g("x0"),
                    k.mul(
                        k.to_f64(k.add(tile_x(v("i")), k.call("rt_tile_w", v("img"), v("i")))),
                        g("mmpp"),
                    ),
                ),
                y1=k.add(
                    g("y0"),
                    k.mul(
                        k.to_f64(k.add(tile_y(v("i")), k.call("rt_tile_h", v("img"), v("i")))),
                        g("mmpp"),
                    ),
                ),
            )
        ),
    )

    def push_rgb(out, data, px_index, alpha):
        """Pushes a pixel's display bytes (and 255 when `alpha`) from `data` (an `f32s` borrow) at `px_index` (a
        `usize`)."""
        return builder.sequence(
            builder.let("rgb", k.m(v("color"), "rgb", builder.tuple(data, px_index))),
            *[
                k.m(out, "push", C("rc_srgb", builder.module_builder.field(v("rgb"), builder.number(c))))
                for c in range(3)
            ],
            *([k.m(out, "push", builder.module_builder.as_(builder.number(255), k.lo("t_u8")))] if alpha else []),
        )

    def with_tile(i, present, absent):
        """Statement: `present` with `data` a shared borrow of tile `i`'s pixels, else `absent`."""
        return builder.match_of(
            k.m(g("tiles"), "at", i),
            "t",
            None,
            entry(
                "some",
                builder.sequence(builder.let("data", k.ref(builder.field(v("t"), "data"), "f32s")), present),
            ),
            entry("none", absent),
        )

    k.dep(
        x,
        "rt_tile_rgba",
        ["img", "i", "color", "out"],
        ["img_ref", "t_usize", "color_ref", "bytes_mut"],
        "drect_t",
        builder.sequence(
            k.m(v("out"), "clear", builder.tuple()),
            builder.let("tw", k.call("rt_tile_w", v("img"), v("i"))),
            builder.let("th", k.call("rt_tile_h", v("img"), v("i"))),
            builder.let(
                "full",
                drect(k.i32(0), k.i32(0), k.sub(v("tw"), builder.number(1)), k.sub(v("th"), builder.number(1))),
            ),
            builder.match_of(
                k.m(g("tiles"), "at", v("i")),
                "t",
                None,
                entry(
                    "some",
                    builder.sequence(
                        builder.let("data", k.ref(builder.field(v("t"), "data"), "f32s")),
                        builder.let(
                            "r",
                            builder.match_of(
                                builder.field(v("t"), "dirty"),
                                "d",
                                None,
                                entry("some", v("d")),
                                entry("none", v("full")),
                            ),
                        ),
                        k.for_(
                            "yy",
                            builder.field(v("r"), "y0"),
                            k.add(builder.field(v("r"), "y1"), builder.number(1)),
                            "rows",
                            k.for_(
                                "xx",
                                builder.field(v("r"), "x0"),
                                k.add(builder.field(v("r"), "x1"), builder.number(1)),
                                "cols",
                                push_rgb(
                                    v("out"),
                                    v("data"),
                                    to_index(k, k.mul(k.add(k.mul(v("yy"), v("tw")), v("xx")), builder.number(4))),
                                    True,
                                ),
                            ),
                        ),
                        k.ret(v("r")),
                    ),
                ),
                entry(
                    "none",
                    builder.sequence(
                        builder.let("paper", k.ref(g("paper"), "f32s")),
                        k.for_(
                            "q",
                            0,
                            k.mul(v("tw"), v("th")),
                            "pixels",
                            push_rgb(v("out"), v("paper"), k.num(0, "t_usize"), True),
                        ),
                        k.ret(v("full")),
                    ),
                ),
            ),
        ),
    )
    k.dep(
        x,
        "rt_rgb8_row",
        ["img", "color", "y", "out"],
        ["img_ref", "color_ref", "t_i32", "bytes_mut"],
        "t_void",
        builder.sequence(
            k.m(v("out"), "clear", builder.tuple()),
            k.for_(
                "xx",
                0,
                g("w"),
                "cols",
                with_tile(
                    k.call("rt_tile_at", v("img"), v("xx"), v("y")),
                    push_rgb(
                        v("out"),
                        v("data"),
                        k.call("rt_local", v("img"), v("xx"), v("y")),
                        False,
                    ),
                    builder.sequence(
                        builder.let("paper", k.ref(g("paper"), "f32s")),
                        push_rgb(v("out"), v("paper"), k.num(0, "t_usize"), False),
                    ),
                ),
            ),
        ),
    )
    return library(builder, x, TYPE_EXPORTS, EXPORTS)
