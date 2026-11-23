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

from .component import imports, record, import_names, vec
from ..eco_mb import entry
from . import component, editor_types, raster_color
from ..llvm.kit import Kit, library

FILE = "raster-tiles.atz"
TILE = 256


def to_index(kit, value):
    """Builders: `val`, a non-negative i32 offset of pixels or tiles inside an image (every caller clips its pixel
    coordinates to the image first), as the `usize` position of a tile or of a pixel's values: the one conversion from
    the image's i32 geometry to positions, a `wrap` (lossless for a non-negative i32 at both pointer widths)."""
    return kit.wrap(value, "t_usize")


def to_coordinate(kit, i):
    """Builders: the tile position `i` (a `usize` below the tile count, which fits an i32 as the image's pixel count
    does) as an i32 for the image's geometry: a `wrap`."""
    return kit.wrap(i, "t_i32")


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
    kit = Kit(builder)
    statements = []
    kit.bind(statements)
    imports(
        builder,
        statements,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("option", "option-llvm.atz"),
        ("types", editor_types.FILE),
        ("color", raster_color.FILE),
        ("lifetimes", "lifetimes.atz"),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    for name, element in [("rect_t", "t_f64"), ("drect_t", "t_i32")]:
        statements.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "record"),
                    builder.record(*[entry(field, builder.use(element)) for field in editor_types.RECTANGLE_FIELDS]),
                ),
            )
        )
    statements.append(
        builder.let("drect_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("drect_t")))
    )
    for field in ["t", "some", "none"]:
        statements.append(
            builder.let(
                "drect_opt_" + field, builder.field(builder.use("drect_opt_r"), "type" if field == "t" else field)
            )
        )
    # a tile: its pixels and the rectangle painted on since its last redraw
    record(builder, statements, "tile", [("data", "f32s_t"), ("dirty", "drect_opt_t")])
    statements.append(
        builder.let("tile_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("tile_t")))
    )
    for field in ["t", "some", "none"]:
        statements.append(
            builder.let(
                "tile_opt_" + field, builder.field(builder.use("tile_opt_r"), "type" if field == "t" else field)
            )
        )
    vec(builder, statements, "tiles", "tile_opt_t")
    record(
        builder,
        statements,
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
    import_names(builder, statements, "color", ["color_ref"])
    use = builder.use

    def color_call(function, *arguments):
        return kit.lib("color", function, *arguments)

    def image_field(name):
        return builder.field(use("img"), name)

    def f32(value):
        return builder.module_builder.as_(builder.number(value), kit.lo("t_f32"))

    kit.dep(
        statements,
        "rt_new",
        ["w", "h", "x0", "y0", "mmpp"],
        ["t_i32", "t_i32", "t_f64", "t_f64", "t_f64"],
        "img_t",
        builder.sequence(
            builder.let("tx", kit.div(kit.add(use("w"), builder.number(TILE - 1)), builder.number(TILE))),
            builder.let("ty", kit.div(kit.add(use("h"), builder.number(TILE - 1)), builder.number(TILE))),
            builder.let("tiles", kit.call("tiles_new", builder.tuple())),
            kit.for_(
                "i",
                0,
                kit.mul(use("tx"), use("ty")),
                "tiles",
                kit.m(use("tiles"), "push", kit.call("tile_opt_none", builder.tuple())),
            ),
            # one unpainted pixel: what an absent tile shows
            builder.let("paper", kit.call("f32s_new", builder.tuple())),
            kit.for_("i", 0, builder.number(4), "paper", kit.m(use("paper"), "push", f32(0))),
            builder.return_(
                kit.call(
                    "img_make",
                    builder.record(
                        entry("w", use("w")),
                        entry("h", use("h")),
                        entry("tx", use("tx")),
                        entry("ty", use("ty")),
                        entry("x0", use("x0")),
                        entry("y0", use("y0")),
                        entry("mmpp", use("mmpp")),
                        entry("tiles", kit.m(use("tiles"), "move", builder.tuple())),
                        entry("used", kit.num(0, "t_usize")),
                        entry("paper", kit.m(use("paper"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )

    def tile_x(i):
        return kit.mul(kit.rem(to_coordinate(kit, i), image_field("tx")), builder.number(TILE))

    def tile_y(i):
        return kit.mul(kit.div(to_coordinate(kit, i), image_field("tx")), builder.number(TILE))

    def pixel_rectangle(x0, y0, x1, y1):
        return kit.make("drect_t", x0=x0, y0=y0, x1=x1, y1=y1)

    def integer_minimum(left, right):
        return kit.if_else(kit.lt(left, right), left, right)

    def integer_maximum(left, right):
        return kit.if_else(kit.gt(left, right), left, right)

    kit.dep(
        statements,
        "rt_tile_w",
        ["img", "i"],
        ["img_ref", "t_usize"],
        "t_i32",
        builder.return_(
            kit.if_else(
                kit.gt(kit.add(tile_x(use("i")), builder.number(TILE)), image_field("w")),
                kit.sub(image_field("w"), tile_x(use("i"))),
                kit.i32(TILE),
            )
        ),
    )
    kit.dep(
        statements,
        "rt_tile_h",
        ["img", "i"],
        ["img_ref", "t_usize"],
        "t_i32",
        builder.return_(
            kit.if_else(
                kit.gt(kit.add(tile_y(use("i")), builder.number(TILE)), image_field("h")),
                kit.sub(image_field("h"), tile_y(use("i"))),
                kit.i32(TILE),
            )
        ),
    )
    kit.dep(
        statements,
        "rt_tile_at",
        ["img", "x", "y"],
        ["img_ref", "t_i32", "t_i32"],
        "t_usize",
        builder.return_(
            to_index(
                kit,
                kit.add(
                    kit.mul(kit.div(use("y"), builder.number(TILE)), image_field("tx")),
                    kit.div(use("x"), builder.number(TILE)),
                ),
            )
        ),
    )
    kit.dep(
        statements,
        "rt_local",
        ["img", "x", "y"],
        ["img_ref", "t_i32", "t_i32"],
        "t_usize",
        builder.sequence(
            builder.let(
                "tw",
                kit.call(
                    "rt_tile_w",
                    use("img"),
                    kit.call("rt_tile_at", use("img"), use("x"), use("y")),
                ),
            ),
            builder.return_(
                to_index(
                    kit,
                    kit.mul(
                        kit.add(
                            kit.mul(kit.rem(use("y"), builder.number(TILE)), use("tw")),
                            kit.rem(use("x"), builder.number(TILE)),
                        ),
                        builder.number(4),
                    ),
                )
            ),
        ),
    )
    kit.dep(
        statements,
        "rt_has",
        ["img", "i"],
        ["img_ref", "t_usize"],
        "t_bool",
        builder.return_(
            builder.match_of(
                kit.m(image_field("tiles"), "at", use("i")),
                "_",
                None,
                entry("some", kit.b(True)),
                entry("none", kit.b(False)),
            )
        ),
    )
    kit.dep(
        statements, "rt_used", ["img"], ["img_ref"], "t_usize", builder.return_(kit.val(image_field("used"), "t_usize"))
    )
    # Tile `i`'s pixels, allocated zeroed (unpainted) when absent.
    # its result borrows the image (lifetimes.atz's `func`: reached from `img`, held as long as the caller holds it)
    kit.ldep(
        statements,
        "rt_data",
        ["img", "i"],
        ["img_mut", "t_usize"],
        "f32s_mut",
        builder.sequence(
            kit.if_(
                kit.not_(kit.call("rt_has", use("img"), use("i"))),
                builder.let("tw", kit.call("rt_tile_w", use("img"), use("i"))),
                builder.let("th", kit.call("rt_tile_h", use("img"), use("i"))),
                builder.let("data", kit.call("f32s_new", builder.tuple())),
                kit.m(use("data"), "zeroed", to_index(kit, kit.mul(kit.mul(use("tw"), use("th")), builder.number(4)))),
                kit.set(image_field("used"), kit.add(image_field("used"), builder.number(1))),
                builder.sequence(
                    builder.let("tiles", kit.mut(image_field("tiles"), "tiles")),
                    kit.set(
                        kit.m(use("tiles"), "at", use("i")),
                        kit.call(
                            "tile_opt_some",
                            kit.call(
                                "tile_make",
                                builder.record(
                                    entry("data", kit.m(use("data"), "move", builder.tuple())),
                                    entry(
                                        "dirty",
                                        kit.call(
                                            "drect_opt_some",
                                            pixel_rectangle(
                                                kit.i32(0),
                                                kit.i32(0),
                                                kit.sub(use("tw"), builder.number(1)),
                                                kit.sub(use("th"), builder.number(1)),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            builder.let("tiles", kit.mut(image_field("tiles"), "tiles")),
            builder.match_of(
                kit.m(use("tiles"), "at", use("i")),
                "t",
                None,
                entry("some", kit.ret(kit.mut(builder.field(use("t"), "data"), "f32s"))),
                entry("none", component.trap(builder)),
            ),
        ),
    )

    def integer_clamp(value, low, high):
        return kit.if_else(kit.lt(value, low), low, kit.if_else(kit.gt(value, high), high, value))

    # The dirty rectangle of tile `i` grown by the pixel rectangle (image pixels, inclusive) when the tile is
    # allocated.
    kit.dep(
        statements,
        "rt_mark_tile",
        ["img", "i", "x0", "y0", "x1", "y1"],
        ["img_mut", "t_usize"] + ["t_i32"] * 4,
        "t_void",
        builder.sequence(
            builder.let("ox", tile_x(use("i"))),
            builder.let("oy", tile_y(use("i"))),
            builder.let("tw", kit.call("rt_tile_w", use("img"), use("i"))),
            builder.let("th", kit.call("rt_tile_h", use("img"), use("i"))),
            builder.let(
                "a", integer_clamp(kit.sub(use("x0"), use("ox")), kit.i32(0), kit.sub(use("tw"), builder.number(1)))
            ),
            builder.let(
                "b", integer_clamp(kit.sub(use("y0"), use("oy")), kit.i32(0), kit.sub(use("th"), builder.number(1)))
            ),
            builder.let(
                "c", integer_clamp(kit.sub(use("x1"), use("ox")), kit.i32(0), kit.sub(use("tw"), builder.number(1)))
            ),
            builder.let(
                "d", integer_clamp(kit.sub(use("y1"), use("oy")), kit.i32(0), kit.sub(use("th"), builder.number(1)))
            ),
            builder.match_of(
                kit.m(image_field("tiles"), "at", use("i")),
                "t",
                None,
                entry(
                    "some",
                    builder.match_of(
                        builder.field(use("t"), "dirty"),
                        "r",
                        None,
                        entry(
                            "some",
                            kit.set(
                                builder.field(use("t"), "dirty"),
                                kit.call(
                                    "drect_opt_some",
                                    pixel_rectangle(
                                        integer_minimum(use("a"), builder.field(use("r"), "x0")),
                                        integer_minimum(use("b"), builder.field(use("r"), "y0")),
                                        integer_maximum(use("c"), builder.field(use("r"), "x1")),
                                        integer_maximum(use("d"), builder.field(use("r"), "y1")),
                                    ),
                                ),
                            ),
                        ),
                        entry(
                            "none",
                            kit.set(
                                builder.field(use("t"), "dirty"),
                                kit.call(
                                    "drect_opt_some",
                                    pixel_rectangle(use("a"), use("b"), use("c"), use("d")),
                                ),
                            ),
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
        ),
    )
    kit.dep(
        statements,
        "rt_mark",
        ["img", "x0", "y0", "x1", "y1"],
        ["img_mut"] + ["t_i32"] * 4,
        "t_void",
        builder.sequence(
            # an empty rectangle (inclusive bounds crossed) marks nothing
            kit.if_(kit.or_(kit.lt(use("x1"), use("x0")), kit.lt(use("y1"), use("y0"))), kit.ret()),
            builder.let(
                "ta",
                integer_clamp(
                    kit.div(use("x0"), builder.number(TILE)), kit.i32(0), kit.sub(image_field("tx"), builder.number(1))
                ),
            ),
            builder.let(
                "tb",
                integer_clamp(
                    kit.div(use("x1"), builder.number(TILE)), kit.i32(0), kit.sub(image_field("tx"), builder.number(1))
                ),
            ),
            builder.let(
                "tc",
                integer_clamp(
                    kit.div(use("y0"), builder.number(TILE)), kit.i32(0), kit.sub(image_field("ty"), builder.number(1))
                ),
            ),
            builder.let(
                "td",
                integer_clamp(
                    kit.div(use("y1"), builder.number(TILE)), kit.i32(0), kit.sub(image_field("ty"), builder.number(1))
                ),
            ),
            kit.for_(
                "j",
                use("tc"),
                kit.add(use("td"), builder.number(1)),
                "rows",
                kit.for_(
                    "i",
                    use("ta"),
                    kit.add(use("tb"), builder.number(1)),
                    "cols",
                    kit.call(
                        "rt_mark_tile",
                        use("img"),
                        to_index(kit, kit.add(kit.mul(use("j"), image_field("tx")), use("i"))),
                        use("x0"),
                        use("y0"),
                        use("x1"),
                        use("y1"),
                    ),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "rt_tiles",
        ["img"],
        ["img_ref"],
        "t_usize",
        builder.return_(kit.val(builder.field(image_field("tiles"), "len"), "t_usize")),
    )
    kit.dep(
        statements,
        "rt_dirty",
        ["img", "i"],
        ["img_ref", "t_usize"],
        "t_bool",
        builder.return_(
            builder.match_of(
                kit.m(image_field("tiles"), "at", use("i")),
                "t",
                None,
                entry(
                    "some",
                    builder.match_of(
                        builder.field(use("t"), "dirty"),
                        "_",
                        None,
                        entry("some", kit.b(True)),
                        entry("none", kit.b(False)),
                    ),
                ),
                entry("none", kit.b(False)),
            )
        ),
    )
    kit.dep(
        statements,
        "rt_clean",
        ["img", "i"],
        ["img_mut", "t_usize"],
        "t_void",
        builder.match_of(
            kit.m(image_field("tiles"), "at", use("i")),
            "t",
            None,
            entry("some", kit.set(builder.field(use("t"), "dirty"), kit.call("drect_opt_none", builder.tuple()))),
            entry("none", builder.sequence()),
        ),
    )
    kit.dep(
        statements,
        "rt_tile_rect",
        ["img", "i"],
        ["img_ref", "t_usize"],
        "rect_t",
        builder.return_(
            kit.make(
                "rect_t",
                x0=kit.add(image_field("x0"), kit.mul(kit.to_f64(tile_x(use("i"))), image_field("mmpp"))),
                y0=kit.add(image_field("y0"), kit.mul(kit.to_f64(tile_y(use("i"))), image_field("mmpp"))),
                x1=kit.add(
                    image_field("x0"),
                    kit.mul(
                        kit.to_f64(kit.add(tile_x(use("i")), kit.call("rt_tile_w", use("img"), use("i")))),
                        image_field("mmpp"),
                    ),
                ),
                y1=kit.add(
                    image_field("y0"),
                    kit.mul(
                        kit.to_f64(kit.add(tile_y(use("i")), kit.call("rt_tile_h", use("img"), use("i")))),
                        image_field("mmpp"),
                    ),
                ),
            )
        ),
    )

    def push_rgb(out, data, pixel_index, alpha):
        """Pushes a pixel's display bytes (and 255 when `alpha`) from `data` (an `f32s` borrow) at `px_index` (a
        `usize`)."""
        return builder.sequence(
            builder.let("rgb", kit.m(use("color"), "rgb", builder.tuple(data, pixel_index))),
            *[
                kit.m(
                    out,
                    "push",
                    color_call("rc_srgb", builder.module_builder.field(use("rgb"), builder.number(channel))),
                )
                for channel in range(3)
            ],
            *([kit.m(out, "push", builder.module_builder.as_(builder.number(255), kit.lo("t_u8")))] if alpha else []),
        )

    def with_tile(i, present, absent):
        """Statement: `present` with `data` a shared borrow of tile `i`'s pixels, else `absent`."""
        return builder.match_of(
            kit.m(image_field("tiles"), "at", i),
            "t",
            None,
            entry(
                "some",
                builder.sequence(builder.let("data", kit.ref(builder.field(use("t"), "data"), "f32s")), present),
            ),
            entry("none", absent),
        )

    kit.dep(
        statements,
        "rt_tile_rgba",
        ["img", "i", "color", "out"],
        ["img_ref", "t_usize", "color_ref", "bytes_mut"],
        "drect_t",
        builder.sequence(
            kit.m(use("out"), "clear", builder.tuple()),
            builder.let("tw", kit.call("rt_tile_w", use("img"), use("i"))),
            builder.let("th", kit.call("rt_tile_h", use("img"), use("i"))),
            builder.let(
                "full",
                pixel_rectangle(
                    kit.i32(0), kit.i32(0), kit.sub(use("tw"), builder.number(1)), kit.sub(use("th"), builder.number(1))
                ),
            ),
            builder.match_of(
                kit.m(image_field("tiles"), "at", use("i")),
                "t",
                None,
                entry(
                    "some",
                    builder.sequence(
                        builder.let("data", kit.ref(builder.field(use("t"), "data"), "f32s")),
                        builder.let(
                            "r",
                            builder.match_of(
                                builder.field(use("t"), "dirty"),
                                "d",
                                None,
                                entry("some", use("d")),
                                entry("none", use("full")),
                            ),
                        ),
                        kit.for_(
                            "yy",
                            builder.field(use("r"), "y0"),
                            kit.add(builder.field(use("r"), "y1"), builder.number(1)),
                            "rows",
                            kit.for_(
                                "xx",
                                builder.field(use("r"), "x0"),
                                kit.add(builder.field(use("r"), "x1"), builder.number(1)),
                                "cols",
                                push_rgb(
                                    use("out"),
                                    use("data"),
                                    to_index(
                                        kit,
                                        kit.mul(kit.add(kit.mul(use("yy"), use("tw")), use("xx")), builder.number(4)),
                                    ),
                                    True,
                                ),
                            ),
                        ),
                        kit.ret(use("r")),
                    ),
                ),
                entry(
                    "none",
                    builder.sequence(
                        builder.let("paper", kit.ref(image_field("paper"), "f32s")),
                        kit.for_(
                            "q",
                            0,
                            kit.mul(use("tw"), use("th")),
                            "pixels",
                            push_rgb(use("out"), use("paper"), kit.num(0, "t_usize"), True),
                        ),
                        kit.ret(use("full")),
                    ),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "rt_rgb8_row",
        ["img", "color", "y", "out"],
        ["img_ref", "color_ref", "t_i32", "bytes_mut"],
        "t_void",
        builder.sequence(
            kit.m(use("out"), "clear", builder.tuple()),
            kit.for_(
                "xx",
                0,
                image_field("w"),
                "cols",
                with_tile(
                    kit.call("rt_tile_at", use("img"), use("xx"), use("y")),
                    push_rgb(
                        use("out"),
                        use("data"),
                        kit.call("rt_local", use("img"), use("xx"), use("y")),
                        False,
                    ),
                    builder.sequence(
                        builder.let("paper", kit.ref(image_field("paper"), "f32s")),
                        push_rgb(use("out"), use("paper"), kit.num(0, "t_usize"), False),
                    ),
                ),
            ),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
