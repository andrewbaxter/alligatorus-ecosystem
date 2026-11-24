"""raster_tiles.atz: a painted image (llvm target; dependencies, typed with the ecosystem's libraries): `width` x
`height` pixels of wet ink (four f32 each, raster_color.atz's models; `color` a model value, borrowed) over a world
rectangle, held as tiles of TILE x TILE pixels (edge tiles smaller) that are allocated when first painted on and redrawn
when painted on; an absent tile is paper.

An image is an owned record (`image_type`; `image_ref`/`image_mut` its borrow types, which the `image_*` take):
`image_new(width, height, x0, y0, millimeters_per_pixel)` makes one whose top-left pixel corner is at world (x0, y0) mm,
`millimeters_per_pixel` mm per pixel (owned: dropping it frees the tiles); its fields `width`, `height`, `x0`, `y0`,
`millimeters_per_pixel` read it back. A pixel's tile is `image_tile_at(image, x, y)` (a tile index, row by row) and
`image_local_index(image, x, y)` its index in that tile's pixels (both `usize`: the image's dimensions and pixel
coordinates are i32 geometry, its tile and pixel positions `usize`s; `to_index`/`to_coordinate` in the builders convert
between them); `image_tile_data(image, i)` is tile `i`'s pixels (an `f32s` of `image_tile_width * image_tile_height *
4`), allocated zeroed when absent; `image_tile_allocated(image, i)` whether it is allocated and
`image_allocated_count(image)` how many are (a `usize`). `image_mark(image, x0, y0, x1, y1)` makes the allocated tiles
over a pixel rectangle (inclusive) dirty: each tile keeps the rectangle (tile pixels, inclusive: `pixel_rectangle_type`,
a record x0, y0, x1, y1 of i32) painted on since its last redraw. Tiles: `image_tile_count(image)` is their count (a
`usize`), `image_tile_dirty(image, i)` / `image_tile_clean(image, i)` (an absent tile is never dirty),
`image_tile_width(image, i)` and `image_tile_height(image, i)`, `image_tile_rectangle(image, i)` (its world rectangle:
`rectangle_type`, a record x0, y0, x1, y1 of f64), `image_tile_rgba(image, i, color, out)` (the dirty rectangle's
pixels, the whole tile when absent or never redrawn, as opaque RGBA8 rows over white into the emptied `bytes` `out`;
yields that rectangle). `image_rgb8_row(image, color, y, out)` writes row `y` as RGB8 the same way (paper where no tile
is)."""

from .component import imports, record, import_names, vec
from ..source_builder import entry
from . import component, editor_types, raster_color
from ..llvm.kit import Kit, library

FILE = "raster_tiles.atz"
TILE = 256


def to_index(kit, value):
    """Builders: `value`, a non-negative i32 offset of pixels or tiles inside an image (every caller clips its pixel
    coordinates to the image first), as the `usize` position of a tile or of a pixel's values: the one conversion from
    the image's i32 geometry to positions, a `wrap` (lossless for a non-negative i32 at both pointer widths)."""
    return kit.wrap(value, "type_usize")


def to_coordinate(kit, i):
    """Builders: the tile position `i` (a `usize` below the tile count, which fits an i32 as the image's pixel count
    does) as an i32 for the image's geometry: a `wrap`."""
    return kit.wrap(i, "type_i32")


TYPE_EXPORTS = [
    "image_type",
    "image_ref",
    "image_mut",
    "rectangle_type",
    "pixel_rectangle_type",
]
EXPORTS = [
    "image_new",
    "image_tile_at",
    "image_local_index",
    "image_tile_data",
    "image_tile_allocated",
    "image_allocated_count",
    "image_mark",
    "image_tile_count",
    "image_tile_dirty",
    "image_tile_clean",
    "image_tile_width",
    "image_tile_height",
    "image_tile_rectangle",
    "image_tile_rgba",
    "image_rgb8_row",
]


def module(builder):
    kit = Kit(builder)
    statements = []
    kit.bind(statements)
    imports(
        builder,
        statements,
        ("record", component.RECORD_FILE),
        ("vec", "vec_llvm.atz"),
        ("option", "option_llvm.atz"),
        ("types", editor_types.FILE),
        ("color", raster_color.FILE),
        ("lifetimes", "lifetimes.atz"),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    for name, element in [("rectangle_type", "type_f64"), ("pixel_rectangle_type", "type_i32")]:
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
        builder.let(
            "pixel_rectangle_option_definition",
            builder.call(builder.field(builder.use("option"), "type"), builder.use("pixel_rectangle_type")),
        )
    )
    for field in ["type", "some", "none"]:
        statements.append(
            builder.let(
                "pixel_rectangle_option_" + field,
                builder.field(builder.use("pixel_rectangle_option_definition"), "type" if field == "type" else field),
            )
        )
    # a tile: its pixels and the rectangle painted on since its last redraw
    record(builder, statements, "tile", [("data", "f32s_type"), ("dirty", "pixel_rectangle_option_type")])
    statements.append(
        builder.let(
            "tile_option_definition",
            builder.call(builder.field(builder.use("option"), "type"), builder.use("tile_type")),
        )
    )
    for field in ["type", "some", "none"]:
        statements.append(
            builder.let(
                "tile_option_" + field,
                builder.field(builder.use("tile_option_definition"), "type" if field == "type" else field),
            )
        )
    vec(builder, statements, "tiles", "tile_option_type")
    record(
        builder,
        statements,
        "image",
        [
            ("width", "type_i32"),
            ("height", "type_i32"),
            ("tile_columns", "type_i32"),
            ("tile_rows", "type_i32"),
            ("x0", "type_f64"),
            ("y0", "type_f64"),
            ("millimeters_per_pixel", "type_f64"),
            ("tiles", "tiles_type"),
            ("used", "type_usize"),
            ("paper", "f32s_type"),
        ],
    )
    import_names(builder, statements, "color", ["color_ref"])
    use = builder.use

    def color_call(function, *arguments):
        return kit.library_call("color", function, *arguments)

    def image_field(name):
        return builder.field(use("image"), name)

    def f32(value):
        return builder.module_builder.as_(builder.number(value), kit.lower_use("type_f32"))

    kit.dependency(
        statements,
        "image_new",
        ["width", "height", "x0", "y0", "millimeters_per_pixel"],
        ["type_i32", "type_i32", "type_f64", "type_f64", "type_f64"],
        "image_type",
        builder.sequence(
            builder.let(
                "tile_columns", kit.divide(kit.add(use("width"), builder.number(TILE - 1)), builder.number(TILE))
            ),
            builder.let(
                "tile_rows", kit.divide(kit.add(use("height"), builder.number(TILE - 1)), builder.number(TILE))
            ),
            builder.let("tiles", kit.call("tiles_new", builder.tuple())),
            kit.for_(
                "i",
                0,
                kit.multiply(use("tile_columns"), use("tile_rows")),
                "tiles",
                kit.call_method(use("tiles"), "push", kit.call("tile_option_none", builder.tuple())),
            ),
            # one unpainted pixel: what an absent tile shows
            builder.let("paper", kit.call("f32s_new", builder.tuple())),
            kit.for_("i", 0, builder.number(4), "paper", kit.call_method(use("paper"), "push", f32(0))),
            builder.return_(
                kit.call(
                    "image_make",
                    builder.record(
                        entry("width", use("width")),
                        entry("height", use("height")),
                        entry("tile_columns", use("tile_columns")),
                        entry("tile_rows", use("tile_rows")),
                        entry("x0", use("x0")),
                        entry("y0", use("y0")),
                        entry("millimeters_per_pixel", use("millimeters_per_pixel")),
                        entry("tiles", kit.call_method(use("tiles"), "move", builder.tuple())),
                        entry("used", kit.number(0, "type_usize")),
                        entry("paper", kit.call_method(use("paper"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )

    def tile_x(i):
        return kit.multiply(kit.remainder(to_coordinate(kit, i), image_field("tile_columns")), builder.number(TILE))

    def tile_y(i):
        return kit.multiply(kit.divide(to_coordinate(kit, i), image_field("tile_columns")), builder.number(TILE))

    def pixel_rectangle(x0, y0, x1, y1):
        return kit.make("pixel_rectangle_type", x0=x0, y0=y0, x1=x1, y1=y1)

    def integer_minimum(left, right):
        return kit.if_else(kit.less(left, right), left, right)

    def integer_maximum(left, right):
        return kit.if_else(kit.greater(left, right), left, right)

    kit.dependency(
        statements,
        "image_tile_width",
        ["image", "i"],
        ["image_ref", "type_usize"],
        "type_i32",
        builder.return_(
            kit.if_else(
                kit.greater(kit.add(tile_x(use("i")), builder.number(TILE)), image_field("width")),
                kit.subtract(image_field("width"), tile_x(use("i"))),
                kit.i32(TILE),
            )
        ),
    )
    kit.dependency(
        statements,
        "image_tile_height",
        ["image", "i"],
        ["image_ref", "type_usize"],
        "type_i32",
        builder.return_(
            kit.if_else(
                kit.greater(kit.add(tile_y(use("i")), builder.number(TILE)), image_field("height")),
                kit.subtract(image_field("height"), tile_y(use("i"))),
                kit.i32(TILE),
            )
        ),
    )
    kit.dependency(
        statements,
        "image_tile_at",
        ["image", "x", "y"],
        ["image_ref", "type_i32", "type_i32"],
        "type_usize",
        builder.return_(
            to_index(
                kit,
                kit.add(
                    kit.multiply(kit.divide(use("y"), builder.number(TILE)), image_field("tile_columns")),
                    kit.divide(use("x"), builder.number(TILE)),
                ),
            )
        ),
    )
    kit.dependency(
        statements,
        "image_local_index",
        ["image", "x", "y"],
        ["image_ref", "type_i32", "type_i32"],
        "type_usize",
        builder.sequence(
            builder.let(
                "tile_width",
                kit.call(
                    "image_tile_width",
                    use("image"),
                    kit.call("image_tile_at", use("image"), use("x"), use("y")),
                ),
            ),
            builder.return_(
                to_index(
                    kit,
                    kit.multiply(
                        kit.add(
                            kit.multiply(kit.remainder(use("y"), builder.number(TILE)), use("tile_width")),
                            kit.remainder(use("x"), builder.number(TILE)),
                        ),
                        builder.number(4),
                    ),
                )
            ),
        ),
    )
    kit.dependency(
        statements,
        "image_tile_allocated",
        ["image", "i"],
        ["image_ref", "type_usize"],
        "type_bool",
        builder.return_(
            builder.match_of(
                kit.call_method(image_field("tiles"), "at", use("i")),
                "_",
                None,
                entry("some", kit.boolean(True)),
                entry("none", kit.boolean(False)),
            )
        ),
    )
    kit.dependency(
        statements,
        "image_allocated_count",
        ["image"],
        ["image_ref"],
        "type_usize",
        builder.return_(kit.value_copy(image_field("used"), "type_usize")),
    )
    # Tile `i`'s pixels, allocated zeroed (unpainted) when absent.
    # its result borrows the image (lifetimes.atz's `func`: reached from `image`, held as long as the caller holds it)
    kit.lifetime_dependency(
        statements,
        "image_tile_data",
        ["image", "i"],
        ["image_mut", "type_usize"],
        "f32s_mut",
        builder.sequence(
            kit.if_(
                kit.not_(kit.call("image_tile_allocated", use("image"), use("i"))),
                builder.let("tile_width", kit.call("image_tile_width", use("image"), use("i"))),
                builder.let("tile_height", kit.call("image_tile_height", use("image"), use("i"))),
                builder.let("data", kit.call("f32s_new", builder.tuple())),
                kit.call_method(
                    use("data"),
                    "zeroed",
                    to_index(kit, kit.multiply(kit.multiply(use("tile_width"), use("tile_height")), builder.number(4))),
                ),
                kit.set(image_field("used"), kit.add(image_field("used"), builder.number(1))),
                builder.sequence(
                    builder.let("tiles", kit.mut(image_field("tiles"), "tiles")),
                    kit.set(
                        kit.call_method(use("tiles"), "at", use("i")),
                        kit.call(
                            "tile_option_some",
                            kit.call(
                                "tile_make",
                                builder.record(
                                    entry("data", kit.call_method(use("data"), "move", builder.tuple())),
                                    entry(
                                        "dirty",
                                        kit.call(
                                            "pixel_rectangle_option_some",
                                            pixel_rectangle(
                                                kit.i32(0),
                                                kit.i32(0),
                                                kit.subtract(use("tile_width"), builder.number(1)),
                                                kit.subtract(use("tile_height"), builder.number(1)),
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
                kit.call_method(use("tiles"), "at", use("i")),
                "present_tile",
                None,
                entry("some", kit.return_(kit.mut(builder.field(use("present_tile"), "data"), "f32s"))),
                entry("none", component.trap(builder)),
            ),
        ),
    )

    def integer_clamp(value, low, high):
        return kit.if_else(kit.less(value, low), low, kit.if_else(kit.greater(value, high), high, value))

    # The dirty rectangle of tile `i` grown by the pixel rectangle (image pixels, inclusive) when the tile is
    # allocated.
    kit.dependency(
        statements,
        "image_mark_tile",
        ["image", "i", "x0", "y0", "x1", "y1"],
        ["image_mut", "type_usize"] + ["type_i32"] * 4,
        "type_void",
        builder.sequence(
            builder.let("origin_x", tile_x(use("i"))),
            builder.let("origin_y", tile_y(use("i"))),
            builder.let("tile_width", kit.call("image_tile_width", use("image"), use("i"))),
            builder.let("tile_height", kit.call("image_tile_height", use("image"), use("i"))),
            builder.let(
                "local_x0",
                integer_clamp(
                    kit.subtract(use("x0"), use("origin_x")),
                    kit.i32(0),
                    kit.subtract(use("tile_width"), builder.number(1)),
                ),
            ),
            builder.let(
                "local_y0",
                integer_clamp(
                    kit.subtract(use("y0"), use("origin_y")),
                    kit.i32(0),
                    kit.subtract(use("tile_height"), builder.number(1)),
                ),
            ),
            builder.let(
                "local_x1",
                integer_clamp(
                    kit.subtract(use("x1"), use("origin_x")),
                    kit.i32(0),
                    kit.subtract(use("tile_width"), builder.number(1)),
                ),
            ),
            builder.let(
                "local_y1",
                integer_clamp(
                    kit.subtract(use("y1"), use("origin_y")),
                    kit.i32(0),
                    kit.subtract(use("tile_height"), builder.number(1)),
                ),
            ),
            builder.match_of(
                kit.call_method(image_field("tiles"), "at", use("i")),
                "present_tile",
                None,
                entry(
                    "some",
                    builder.match_of(
                        builder.field(use("present_tile"), "dirty"),
                        "rectangle",
                        None,
                        entry(
                            "some",
                            kit.set(
                                builder.field(use("present_tile"), "dirty"),
                                kit.call(
                                    "pixel_rectangle_option_some",
                                    pixel_rectangle(
                                        integer_minimum(use("local_x0"), builder.field(use("rectangle"), "x0")),
                                        integer_minimum(use("local_y0"), builder.field(use("rectangle"), "y0")),
                                        integer_maximum(use("local_x1"), builder.field(use("rectangle"), "x1")),
                                        integer_maximum(use("local_y1"), builder.field(use("rectangle"), "y1")),
                                    ),
                                ),
                            ),
                        ),
                        entry(
                            "none",
                            kit.set(
                                builder.field(use("present_tile"), "dirty"),
                                kit.call(
                                    "pixel_rectangle_option_some",
                                    pixel_rectangle(use("local_x0"), use("local_y0"), use("local_x1"), use("local_y1")),
                                ),
                            ),
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
        ),
    )
    kit.dependency(
        statements,
        "image_mark",
        ["image", "x0", "y0", "x1", "y1"],
        ["image_mut"] + ["type_i32"] * 4,
        "type_void",
        builder.sequence(
            # an empty rectangle (inclusive bounds crossed) marks nothing
            kit.if_(kit.or_(kit.less(use("x1"), use("x0")), kit.less(use("y1"), use("y0"))), kit.return_()),
            builder.let(
                "first_column",
                integer_clamp(
                    kit.divide(use("x0"), builder.number(TILE)),
                    kit.i32(0),
                    kit.subtract(image_field("tile_columns"), builder.number(1)),
                ),
            ),
            builder.let(
                "last_column",
                integer_clamp(
                    kit.divide(use("x1"), builder.number(TILE)),
                    kit.i32(0),
                    kit.subtract(image_field("tile_columns"), builder.number(1)),
                ),
            ),
            builder.let(
                "first_row",
                integer_clamp(
                    kit.divide(use("y0"), builder.number(TILE)),
                    kit.i32(0),
                    kit.subtract(image_field("tile_rows"), builder.number(1)),
                ),
            ),
            builder.let(
                "last_row",
                integer_clamp(
                    kit.divide(use("y1"), builder.number(TILE)),
                    kit.i32(0),
                    kit.subtract(image_field("tile_rows"), builder.number(1)),
                ),
            ),
            kit.for_(
                "j",
                use("first_row"),
                kit.add(use("last_row"), builder.number(1)),
                "rows",
                kit.for_(
                    "i",
                    use("first_column"),
                    kit.add(use("last_column"), builder.number(1)),
                    "columns",
                    kit.call(
                        "image_mark_tile",
                        use("image"),
                        to_index(kit, kit.add(kit.multiply(use("j"), image_field("tile_columns")), use("i"))),
                        use("x0"),
                        use("y0"),
                        use("x1"),
                        use("y1"),
                    ),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "image_tile_count",
        ["image"],
        ["image_ref"],
        "type_usize",
        builder.return_(kit.value_copy(builder.field(image_field("tiles"), "len"), "type_usize")),
    )
    kit.dependency(
        statements,
        "image_tile_dirty",
        ["image", "i"],
        ["image_ref", "type_usize"],
        "type_bool",
        builder.return_(
            builder.match_of(
                kit.call_method(image_field("tiles"), "at", use("i")),
                "present_tile",
                None,
                entry(
                    "some",
                    builder.match_of(
                        builder.field(use("present_tile"), "dirty"),
                        "_",
                        None,
                        entry("some", kit.boolean(True)),
                        entry("none", kit.boolean(False)),
                    ),
                ),
                entry("none", kit.boolean(False)),
            )
        ),
    )
    kit.dependency(
        statements,
        "image_tile_clean",
        ["image", "i"],
        ["image_mut", "type_usize"],
        "type_void",
        builder.match_of(
            kit.call_method(image_field("tiles"), "at", use("i")),
            "present_tile",
            None,
            entry(
                "some",
                kit.set(
                    builder.field(use("present_tile"), "dirty"),
                    kit.call("pixel_rectangle_option_none", builder.tuple()),
                ),
            ),
            entry("none", builder.sequence()),
        ),
    )
    kit.dependency(
        statements,
        "image_tile_rectangle",
        ["image", "i"],
        ["image_ref", "type_usize"],
        "rectangle_type",
        builder.return_(
            kit.make(
                "rectangle_type",
                x0=kit.add(
                    image_field("x0"), kit.multiply(kit.to_f64(tile_x(use("i"))), image_field("millimeters_per_pixel"))
                ),
                y0=kit.add(
                    image_field("y0"), kit.multiply(kit.to_f64(tile_y(use("i"))), image_field("millimeters_per_pixel"))
                ),
                x1=kit.add(
                    image_field("x0"),
                    kit.multiply(
                        kit.to_f64(kit.add(tile_x(use("i")), kit.call("image_tile_width", use("image"), use("i")))),
                        image_field("millimeters_per_pixel"),
                    ),
                ),
                y1=kit.add(
                    image_field("y0"),
                    kit.multiply(
                        kit.to_f64(kit.add(tile_y(use("i")), kit.call("image_tile_height", use("image"), use("i")))),
                        image_field("millimeters_per_pixel"),
                    ),
                ),
            )
        ),
    )

    def push_rgb(out, data, pixel_index, alpha):
        """Pushes a pixel's display bytes (and 255 when `alpha`) from `data` (an `f32s` borrow) at `pixel_index` (a
        `usize`)."""
        return builder.sequence(
            builder.let("rgb", kit.call_method(use("color"), "rgb", builder.tuple(data, pixel_index))),
            *[
                kit.call_method(
                    out,
                    "push",
                    color_call("color_srgb", builder.module_builder.field(use("rgb"), builder.number(channel))),
                )
                for channel in range(3)
            ],
            *(
                [
                    kit.call_method(
                        out, "push", builder.module_builder.as_(builder.number(255), kit.lower_use("type_u8"))
                    )
                ]
                if alpha
                else []
            ),
        )

    def with_tile(i, present, absent):
        """Statement: `present` with `data` a shared borrow of tile `i`'s pixels, else `absent`."""
        return builder.match_of(
            kit.call_method(image_field("tiles"), "at", i),
            "present_tile",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.let("data", kit.ref(builder.field(use("present_tile"), "data"), "f32s")), present
                ),
            ),
            entry("none", absent),
        )

    kit.dependency(
        statements,
        "image_tile_rgba",
        ["image", "i", "color", "out"],
        ["image_ref", "type_usize", "color_ref", "bytes_mut"],
        "pixel_rectangle_type",
        builder.sequence(
            kit.call_method(use("out"), "clear", builder.tuple()),
            builder.let("tile_width", kit.call("image_tile_width", use("image"), use("i"))),
            builder.let("tile_height", kit.call("image_tile_height", use("image"), use("i"))),
            builder.let(
                "full",
                pixel_rectangle(
                    kit.i32(0),
                    kit.i32(0),
                    kit.subtract(use("tile_width"), builder.number(1)),
                    kit.subtract(use("tile_height"), builder.number(1)),
                ),
            ),
            builder.match_of(
                kit.call_method(image_field("tiles"), "at", use("i")),
                "present_tile",
                None,
                entry(
                    "some",
                    builder.sequence(
                        builder.let("data", kit.ref(builder.field(use("present_tile"), "data"), "f32s")),
                        builder.let(
                            "rectangle",
                            builder.match_of(
                                builder.field(use("present_tile"), "dirty"),
                                "dirty_rectangle",
                                None,
                                entry("some", use("dirty_rectangle")),
                                entry("none", use("full")),
                            ),
                        ),
                        kit.for_(
                            "pixel_row",
                            builder.field(use("rectangle"), "y0"),
                            kit.add(builder.field(use("rectangle"), "y1"), builder.number(1)),
                            "rows",
                            kit.for_(
                                "pixel_column",
                                builder.field(use("rectangle"), "x0"),
                                kit.add(builder.field(use("rectangle"), "x1"), builder.number(1)),
                                "columns",
                                push_rgb(
                                    use("out"),
                                    use("data"),
                                    to_index(
                                        kit,
                                        kit.multiply(
                                            kit.add(
                                                kit.multiply(use("pixel_row"), use("tile_width")), use("pixel_column")
                                            ),
                                            builder.number(4),
                                        ),
                                    ),
                                    True,
                                ),
                            ),
                        ),
                        kit.return_(use("rectangle")),
                    ),
                ),
                entry(
                    "none",
                    builder.sequence(
                        builder.let("paper", kit.ref(image_field("paper"), "f32s")),
                        kit.for_(
                            "pixel",
                            0,
                            kit.multiply(use("tile_width"), use("tile_height")),
                            "pixels",
                            push_rgb(use("out"), use("paper"), kit.number(0, "type_usize"), True),
                        ),
                        kit.return_(use("full")),
                    ),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "image_rgb8_row",
        ["image", "color", "y", "out"],
        ["image_ref", "color_ref", "type_i32", "bytes_mut"],
        "type_void",
        builder.sequence(
            kit.call_method(use("out"), "clear", builder.tuple()),
            kit.for_(
                "pixel_column",
                0,
                image_field("width"),
                "columns",
                with_tile(
                    kit.call("image_tile_at", use("image"), use("pixel_column"), use("y")),
                    push_rgb(
                        use("out"),
                        use("data"),
                        kit.call("image_local_index", use("image"), use("pixel_column"), use("y")),
                        False,
                    ),
                    builder.sequence(
                        builder.let("paper", kit.ref(image_field("paper"), "f32s")),
                        push_rgb(use("out"), use("paper"), kit.number(0, "type_usize"), False),
                    ),
                ),
            ),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
