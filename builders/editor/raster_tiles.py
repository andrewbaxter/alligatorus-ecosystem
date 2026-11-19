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
from ..eco_mb import p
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


def module(e):
    k = Kit(e)
    x = []
    k.bind(x)
    imports(
        e,
        x,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("option", "option-llvm.atz"),
        ("types", editor_types.FILE),
        ("color", raster_color.FILE),
        ("lifetimes", "lifetimes.atz"),
    )
    use(e, x, "types", editor_types.EXPORTS)
    for name, elem in [("rect_t", "t_f64"), ("drect_t", "t_i32")]:
        x.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("llvm"), "record"),
                    e.rec(*[p(f, e.v(elem)) for f in editor_types.RECT_FIELDS]),
                ),
            )
        )
    x.append(e.let("drect_opt_r", e.call(e.fld(e.v("option"), "type"), e.v("drect_t"))))
    for f in ["t", "some", "none"]:
        x.append(e.let("drect_opt_" + f, e.fld(e.v("drect_opt_r"), "type" if f == "t" else f)))
    # a tile: its pixels and the rectangle painted on since its last redraw
    record(e, x, "tile", [("data", "f32s_t"), ("dirty", "drect_opt_t")])
    x.append(e.let("tile_opt_r", e.call(e.fld(e.v("option"), "type"), e.v("tile_t"))))
    for f in ["t", "some", "none"]:
        x.append(e.let("tile_opt_" + f, e.fld(e.v("tile_opt_r"), "type" if f == "t" else f)))
    vec(e, x, "tiles", "tile_opt_t")
    record(
        e,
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
    use(e, x, "color", ["color_ref"])
    v = e.v

    def C(fn, *args):
        return k.lib("color", fn, *args)

    def g(name):
        return e.fld(v("img"), name)

    def f32(val):
        return e.mb.as_(e.n(val), k.lo("t_f32"))

    k.dep(
        x,
        "rt_new",
        ["w", "h", "x0", "y0", "mmpp"],
        ["t_i32", "t_i32", "t_f64", "t_f64", "t_f64"],
        "img_t",
        e.seq(
            e.let("tx", k.div(k.add(v("w"), e.n(TILE - 1)), e.n(TILE))),
            e.let("ty", k.div(k.add(v("h"), e.n(TILE - 1)), e.n(TILE))),
            e.let("tiles", k.call("tiles_new", e.tup())),
            k.for_(
                "i",
                0,
                k.mul(v("tx"), v("ty")),
                "tiles",
                k.m(v("tiles"), "push", k.call("tile_opt_none", e.tup())),
            ),
            # one unpainted pixel: what an absent tile shows
            e.let("paper", k.call("f32s_new", e.tup())),
            k.for_("i", 0, e.n(4), "paper", k.m(v("paper"), "push", f32(0))),
            e.ret(
                k.call(
                    "img_make",
                    e.rec(
                        p("w", v("w")),
                        p("h", v("h")),
                        p("tx", v("tx")),
                        p("ty", v("ty")),
                        p("x0", v("x0")),
                        p("y0", v("y0")),
                        p("mmpp", v("mmpp")),
                        p("tiles", k.m(v("tiles"), "move", e.tup())),
                        p("used", k.num(0, "t_usize")),
                        p("paper", k.m(v("paper"), "move", e.tup())),
                    ),
                )
            ),
        ),
    )

    def tile_x(i):
        return k.mul(k.rem(to_coord(k, i), g("tx")), e.n(TILE))

    def tile_y(i):
        return k.mul(k.div(to_coord(k, i), g("tx")), e.n(TILE))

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
        e.ret(
            k.if_else(
                k.gt(k.add(tile_x(v("i")), e.n(TILE)), g("w")),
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
        e.ret(
            k.if_else(
                k.gt(k.add(tile_y(v("i")), e.n(TILE)), g("h")),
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
        e.ret(to_index(k, k.add(k.mul(k.div(v("y"), e.n(TILE)), g("tx")), k.div(v("x"), e.n(TILE))))),
    )
    k.dep(
        x,
        "rt_local",
        ["img", "x", "y"],
        ["img_ref", "t_i32", "t_i32"],
        "t_usize",
        e.seq(
            e.let(
                "tw",
                k.call(
                    "rt_tile_w",
                    v("img"),
                    k.call("rt_tile_at", v("img"), v("x"), v("y")),
                ),
            ),
            e.ret(
                to_index(
                    k,
                    k.mul(
                        k.add(
                            k.mul(k.rem(v("y"), e.n(TILE)), v("tw")),
                            k.rem(v("x"), e.n(TILE)),
                        ),
                        e.n(4),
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
        e.ret(
            e.match_of(
                k.m(g("tiles"), "at", v("i")),
                "_",
                None,
                p("some", k.b(True)),
                p("none", k.b(False)),
            )
        ),
    )
    k.dep(x, "rt_used", ["img"], ["img_ref"], "t_usize", e.ret(k.val(g("used"), "t_usize")))
    # Tile `i`'s pixels, allocated zeroed (unpainted) when absent.
    # its result borrows the image (lifetimes.atz's `func`: reached from `img`, held as long as the caller holds it)
    k.ldep(
        x,
        "rt_data",
        ["img", "i"],
        ["img_mut", "t_usize"],
        "f32s_mut",
        e.seq(
            k.if_(
                k.not_(k.call("rt_has", v("img"), v("i"))),
                e.let("tw", k.call("rt_tile_w", v("img"), v("i"))),
                e.let("th", k.call("rt_tile_h", v("img"), v("i"))),
                e.let("data", k.call("f32s_new", e.tup())),
                k.m(v("data"), "zeroed", to_index(k, k.mul(k.mul(v("tw"), v("th")), e.n(4)))),
                k.set(g("used"), k.add(g("used"), e.n(1))),
                e.seq(
                    e.let("tiles", k.mut(g("tiles"), "tiles")),
                    k.set(
                        k.m(v("tiles"), "at", v("i")),
                        k.call(
                            "tile_opt_some",
                            k.call(
                                "tile_make",
                                e.rec(
                                    p("data", k.m(v("data"), "move", e.tup())),
                                    p(
                                        "dirty",
                                        k.call(
                                            "drect_opt_some",
                                            drect(
                                                k.i32(0),
                                                k.i32(0),
                                                k.sub(v("tw"), e.n(1)),
                                                k.sub(v("th"), e.n(1)),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            e.let("tiles", k.mut(g("tiles"), "tiles")),
            e.match_of(
                k.m(v("tiles"), "at", v("i")),
                "t",
                None,
                p("some", k.ret(k.mut(e.fld(v("t"), "data"), "f32s"))),
                p("none", component.trap(e)),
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
        e.seq(
            e.let("ox", tile_x(v("i"))),
            e.let("oy", tile_y(v("i"))),
            e.let("tw", k.call("rt_tile_w", v("img"), v("i"))),
            e.let("th", k.call("rt_tile_h", v("img"), v("i"))),
            e.let("a", clamp_i(k.sub(v("x0"), v("ox")), k.i32(0), k.sub(v("tw"), e.n(1)))),
            e.let("b", clamp_i(k.sub(v("y0"), v("oy")), k.i32(0), k.sub(v("th"), e.n(1)))),
            e.let("c", clamp_i(k.sub(v("x1"), v("ox")), k.i32(0), k.sub(v("tw"), e.n(1)))),
            e.let("d", clamp_i(k.sub(v("y1"), v("oy")), k.i32(0), k.sub(v("th"), e.n(1)))),
            e.match_of(
                k.m(g("tiles"), "at", v("i")),
                "t",
                None,
                p(
                    "some",
                    e.match_of(
                        e.fld(v("t"), "dirty"),
                        "r",
                        None,
                        p(
                            "some",
                            k.set(
                                e.fld(v("t"), "dirty"),
                                k.call(
                                    "drect_opt_some",
                                    drect(
                                        imin(v("a"), e.fld(v("r"), "x0")),
                                        imin(v("b"), e.fld(v("r"), "y0")),
                                        imax(v("c"), e.fld(v("r"), "x1")),
                                        imax(v("d"), e.fld(v("r"), "y1")),
                                    ),
                                ),
                            ),
                        ),
                        p(
                            "none",
                            k.set(
                                e.fld(v("t"), "dirty"),
                                k.call(
                                    "drect_opt_some",
                                    drect(v("a"), v("b"), v("c"), v("d")),
                                ),
                            ),
                        ),
                    ),
                ),
                p("none", e.seq()),
            ),
        ),
    )
    k.dep(
        x,
        "rt_mark",
        ["img", "x0", "y0", "x1", "y1"],
        ["img_mut"] + ["t_i32"] * 4,
        "t_void",
        e.seq(
            # an empty rectangle (inclusive bounds crossed) marks nothing
            k.if_(k.or_(k.lt(v("x1"), v("x0")), k.lt(v("y1"), v("y0"))), k.ret()),
            e.let(
                "ta",
                clamp_i(k.div(v("x0"), e.n(TILE)), k.i32(0), k.sub(g("tx"), e.n(1))),
            ),
            e.let(
                "tb",
                clamp_i(k.div(v("x1"), e.n(TILE)), k.i32(0), k.sub(g("tx"), e.n(1))),
            ),
            e.let(
                "tc",
                clamp_i(k.div(v("y0"), e.n(TILE)), k.i32(0), k.sub(g("ty"), e.n(1))),
            ),
            e.let(
                "td",
                clamp_i(k.div(v("y1"), e.n(TILE)), k.i32(0), k.sub(g("ty"), e.n(1))),
            ),
            k.for_(
                "j",
                v("tc"),
                k.add(v("td"), e.n(1)),
                "rows",
                k.for_(
                    "i",
                    v("ta"),
                    k.add(v("tb"), e.n(1)),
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
    k.dep(x, "rt_tiles", ["img"], ["img_ref"], "t_usize", e.ret(k.val(e.fld(g("tiles"), "len"), "t_usize")))
    k.dep(
        x,
        "rt_dirty",
        ["img", "i"],
        ["img_ref", "t_usize"],
        "t_bool",
        e.ret(
            e.match_of(
                k.m(g("tiles"), "at", v("i")),
                "t",
                None,
                p(
                    "some",
                    e.match_of(
                        e.fld(v("t"), "dirty"),
                        "_",
                        None,
                        p("some", k.b(True)),
                        p("none", k.b(False)),
                    ),
                ),
                p("none", k.b(False)),
            )
        ),
    )
    k.dep(
        x,
        "rt_clean",
        ["img", "i"],
        ["img_mut", "t_usize"],
        "t_void",
        e.match_of(
            k.m(g("tiles"), "at", v("i")),
            "t",
            None,
            p("some", k.set(e.fld(v("t"), "dirty"), k.call("drect_opt_none", e.tup()))),
            p("none", e.seq()),
        ),
    )
    k.dep(
        x,
        "rt_tile_rect",
        ["img", "i"],
        ["img_ref", "t_usize"],
        "rect_t",
        e.ret(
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
        return e.seq(
            e.let("rgb", k.m(v("color"), "rgb", e.tup(data, px_index))),
            *[k.m(out, "push", C("rc_srgb", e.mb.field(v("rgb"), e.n(c)))) for c in range(3)],
            *([k.m(out, "push", e.mb.as_(e.n(255), k.lo("t_u8")))] if alpha else []),
        )

    def with_tile(i, present, absent):
        """Statement: `present` with `data` a shared borrow of tile `i`'s pixels, else `absent`."""
        return e.match_of(
            k.m(g("tiles"), "at", i),
            "t",
            None,
            p(
                "some",
                e.seq(e.let("data", k.ref(e.fld(v("t"), "data"), "f32s")), present),
            ),
            p("none", absent),
        )

    k.dep(
        x,
        "rt_tile_rgba",
        ["img", "i", "color", "out"],
        ["img_ref", "t_usize", "color_ref", "bytes_mut"],
        "drect_t",
        e.seq(
            k.m(v("out"), "clear", e.tup()),
            e.let("tw", k.call("rt_tile_w", v("img"), v("i"))),
            e.let("th", k.call("rt_tile_h", v("img"), v("i"))),
            e.let(
                "full",
                drect(k.i32(0), k.i32(0), k.sub(v("tw"), e.n(1)), k.sub(v("th"), e.n(1))),
            ),
            e.match_of(
                k.m(g("tiles"), "at", v("i")),
                "t",
                None,
                p(
                    "some",
                    e.seq(
                        e.let("data", k.ref(e.fld(v("t"), "data"), "f32s")),
                        e.let(
                            "r",
                            e.match_of(
                                e.fld(v("t"), "dirty"),
                                "d",
                                None,
                                p("some", v("d")),
                                p("none", v("full")),
                            ),
                        ),
                        k.for_(
                            "yy",
                            e.fld(v("r"), "y0"),
                            k.add(e.fld(v("r"), "y1"), e.n(1)),
                            "rows",
                            k.for_(
                                "xx",
                                e.fld(v("r"), "x0"),
                                k.add(e.fld(v("r"), "x1"), e.n(1)),
                                "cols",
                                push_rgb(
                                    v("out"),
                                    v("data"),
                                    to_index(k, k.mul(k.add(k.mul(v("yy"), v("tw")), v("xx")), e.n(4))),
                                    True,
                                ),
                            ),
                        ),
                        k.ret(v("r")),
                    ),
                ),
                p(
                    "none",
                    e.seq(
                        e.let("paper", k.ref(g("paper"), "f32s")),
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
        e.seq(
            k.m(v("out"), "clear", e.tup()),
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
                    e.seq(
                        e.let("paper", k.ref(g("paper"), "f32s")),
                        push_rgb(v("out"), v("paper"), k.num(0, "t_usize"), False),
                    ),
                ),
            ),
        ),
    )
    return library(e, x, TYPE_EXPORTS, EXPORTS)
