"""editor-types.atz: the value types the editor modules share, and the operations on them they all need (llvm
target).

`str` (`string_type`) is slice-llvm.atz's `slice(u8)`: a `(ptr(u8), usize)` view of UTF-8 text (`string_of` makes one
from the pair; `string_equal(left, b)` compares two; `Kit.string_constant`/`Kit.string_of`); `bytes` (`bytes_type`,
`bytes_new`, `bytes_ref`, `bytes_mut`) is vec-llvm.atz's `vec(u8)`, a growable byte buffer (`bytes_new()`, owned);
`type_pointer_u8` is `ptr(u8)`. A function taking a `bytes` borrows it (`bytes_ref`/`bytes_mut`); `bytes_str(b)` in the
Kit views a buffer's contents as a `str`.

`integers` (`integers_type`, `integers_new`, `integers_ref`, `integers_mut`) is `vec(i32)`, `usizes` (...) `vec(usize)`
(positions), `f64s` (`f64s_type`, ...) `vec(f64)` and `f32s`
`vec(f32)`. `pointer_kind` (`pointer_kind_type`, `pointer_kind_down/move/up/cancel`) is a pointer event's kind;
`pointer` (`pointer_type`, a value record) is a pointer event as the canvas hands it to its child: its kind, the world
position `x, y` and the device position `px, py` (CSS pixels on the canvas), the button, the stylus channels (pressure,
tilts, twist, tangential pressure, altitude, azimuth, width, height), the time stamp and the modifier keys. `rgb_type`
and `rgba_type` are colours (three or four f64, 0..1); `canvas_blend` (`canvas_blend_type`,
`canvas_blend_normal/difference`) is a canvas blend mode. An `integers` kept sorted is an index:
`integers_lower_bound(sorted, n)` is the first position (a `usize`) whose element is not below `n` (the position to
insert `n` at), `integers_add(sorted, n)` inserts `n` when absent (the vec's own `remove(i)` keeps the order).
`option_i32` (`option_i32_type`, `_some`, `_none`) is an optional i32 value (an id), `option_usize` an optional position
or count; `option_f64` an optional number.
"""

from ..source_builder import entry
from . import component
from ..llvm.kit import Kit, library

FILE = "editor-types.atz"

# The fields of a rectangle record (`rectangle_type` world rectangles, raster-tiles' pixel `pixel_rectangle_type`).
RECTANGLE_FIELDS = ["x0", "y0", "x1", "y1"]

EXPORTS = [
    "type_pointer_u8",
    "string_type",
    "string_of",
    "option_i32_type",
    "option_i32_some",
    "option_i32_none",
    "option_usize_type",
    "option_usize_some",
    "option_usize_none",
    "option_f64_type",
    "option_f64_some",
    "option_f64_none",
    "pointer_kind_type",
    "pointer_kind_down",
    "pointer_kind_move",
    "pointer_kind_up",
    "pointer_kind_cancel",
    "pointer_type",
    "rgb_type",
    "rgba_type",
    "canvas_blend_type",
    "canvas_blend_normal",
    "canvas_blend_difference",
] + [
    prefix + "_" + part
    for prefix in ["bytes", "integers", "usizes", "f64s", "f32s"]
    for part in ["type", "new", "ref", "mut"]
]
FUNCTION_EXPORTS = ["integers_lower_bound", "integers_add", "string_equal"]
# A pointer event's record: the stylus channels are the recorder's columns (editor-record.atz).
# The stylus fields (and the contact size): what the device may not give, options decided where the DOM is read.
STYLUS_FIELDS = [
    "pressure",
    "tilt_x",
    "tilt_y",
    "twist",
    "tangential",
    "altitude",
    "azimuth",
    "width",
    "height",
]
POINTER_FIELDS = (
    [
        ("kind", "pointer_kind_type"),
        ("x", "type_f64"),
        ("y", "type_f64"),
        ("px", "type_f64"),
        ("py", "type_f64"),
        ("button", "type_i32"),
    ]
    + [(channel, "option_f64_type") for channel in STYLUS_FIELDS]
    + [
        ("time", "type_f64"),
        ("shift", "type_bool"),
        ("control", "type_bool"),
        ("alt", "type_bool"),
    ]
)


def module(builder):
    kit = Kit(builder)
    statements = []
    kit.bind(statements)
    statements.append(builder.let("slice", builder.import_local("slice", "slice-llvm.atz")))
    statements.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    statements.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    statements.append(builder.let("enum", builder.import_local("enum", "enum-llvm.atz")))
    # a pointer event's kind
    component.enum(builder, statements, "pointer_kind", ["down", "move", "up", "cancel"])
    # a colour (linear or sRGB by use: three or four f64 in 0..1) and the canvas's blend modes
    statements.append(
        builder.let(
            "rgb_type",
            builder.call(builder.field(builder.use("llvm"), "tuple"), builder.tuple(*[builder.use("type_f64")] * 3)),
        )
    )
    statements.append(
        builder.let(
            "rgba_type",
            builder.call(builder.field(builder.use("llvm"), "tuple"), builder.tuple(*[builder.use("type_f64")] * 4)),
        )
    )
    component.enum(builder, statements, "canvas_blend", ["normal", "difference"])
    # an optional value (an id) and an optional position or count
    for prefix, element in [("option_i32", "type_i32"), ("option_usize", "type_usize")]:
        statements.append(
            builder.let(
                prefix + "_definition", builder.call(builder.field(builder.use("option"), "type"), builder.use(element))
            )
        )
        for part, key in [("type", "type"), ("some", "some"), ("none", "none")]:
            statements.append(builder.let(prefix + "_" + part, builder.field(builder.use(prefix + "_definition"), key)))
    # an optional number (a recorded sample's field the device did not give)
    statements.append(
        builder.let(
            "option_f64_definition", builder.call(builder.field(builder.use("option"), "type"), builder.use("type_f64"))
        )
    )
    for part, key in [("type", "type"), ("some", "some"), ("none", "none")]:
        statements.append(builder.let("option_f64_" + part, builder.field(builder.use("option_f64_definition"), key)))
    statements.append(
        builder.let(
            "pointer_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(part, builder.use(type_)) for part, type_ in POINTER_FIELDS]),
            ),
        )
    )
    statements.append(
        builder.let(
            "string_definition", builder.call(builder.field(builder.use("slice"), "type"), builder.use("type_u8"))
        )
    )
    statements.append(builder.let("string_type", builder.field(builder.use("string_definition"), "type")))
    statements.append(builder.let("string_of", builder.field(builder.use("string_definition"), "of")))
    for prefix, element in [
        ("bytes", "type_u8"),
        ("integers", "type_i32"),
        ("usizes", "type_usize"),
        ("f64s", "type_f64"),
        ("f32s", "type_f32"),
    ]:
        statements.append(
            builder.let(
                prefix + "_definition", builder.call(builder.field(builder.use("vec"), "type"), builder.use(element))
            )
        )
        for part in ["type", "new", "ref", "mut"]:
            statements.append(
                builder.let(
                    prefix + "_" + part,
                    builder.field(builder.use(prefix + "_definition"), "type" if part == "type" else part),
                )
            )
    use = builder.use
    kit.dependency(
        statements,
        "string_equal",
        ["left", "right"],
        ["string_type", "string_type"],
        "type_bool",
        builder.sequence(
            kit.if_(
                kit.not_equal(builder.field(use("left"), "len"), builder.field(use("right"), "len")),
                kit.return_(kit.boolean(False)),
            ),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                builder.field(use("left"), "len"),
                "bytes",
                kit.if_(
                    kit.not_equal(
                        kit.call_method(use("left"), "at", use("i")), kit.call_method(use("right"), "at", use("i"))
                    ),
                    kit.return_(kit.boolean(False)),
                ),
            ),
            builder.return_(kit.boolean(True)),
        ),
    )
    kit.dependency(
        statements,
        "integers_lower_bound",
        ["sorted", "value"],
        ["integers_ref", "type_i32"],
        "type_usize",
        builder.sequence(
            builder.let("low", kit.number(0, "type_usize")),
            builder.let("high", kit.number(builder.field(use("sorted"), "len"), "type_usize")),
            kit.loop(
                "search",
                kit.if_(kit.greater_equal(use("low"), use("high")), kit.break_("search")),
                builder.let("middle", kit.shift_right_unsigned(kit.add(use("low"), use("high")), builder.number(1))),
                kit.if_else(
                    kit.less(kit.call_method(use("sorted"), "at", use("middle")), use("value")),
                    builder.module_builder.set(use("low"), kit.add(use("middle"), builder.number(1))),
                    builder.module_builder.set(use("high"), use("middle")),
                ),
            ),
            builder.return_(use("low")),
        ),
    )
    kit.dependency(
        statements,
        "integers_add",
        ["sorted", "value"],
        ["integers_mut", "type_i32"],
        "type_void",
        builder.sequence(
            builder.let("low", kit.call("integers_lower_bound", use("sorted"), use("value"))),
            kit.if_(
                kit.or_(
                    kit.greater_equal(use("low"), builder.field(use("sorted"), "len")),
                    kit.not_equal(kit.call_method(use("sorted"), "at", use("low")), use("value")),
                ),
                kit.call_method(use("sorted"), "insert", builder.tuple(use("low"), use("value"))),
            ),
        ),
    )
    return library(builder, statements, EXPORTS, FUNCTION_EXPORTS)
