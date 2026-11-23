"""editor-types.atz: the value types the editor modules share, and the operations on them they all need (llvm
target).

`str` (`str_t`) is slice-llvm.atz's `slice(u8)`: a `(ptr(u8), usize)` view of UTF-8 text (`str_of` makes one from the
pair; `str_eq(a, b)` compares two; `Kit.sconst`/`Kit.str_of`); `bytes` (`bytes_t`, `bytes_new`, `bytes_ref`,
`bytes_mut`) is vec-llvm.atz's `vec(u8)`, a growable byte buffer (`bytes_new()`, owned); `t_pu8` is `ptr(u8)`. A
function taking a `bytes` borrows it (`bytes_ref`/`bytes_mut`); `bytes_str(b)` in the Kit views a buffer's contents
as a `str`.

`ints` (`ints_t`, `ints_new`, `ints_ref`, `ints_mut`) is `vec(i32)`, `usizes` (...) `vec(usize)` (positions),
`f64s` (`f64s_t`, ...) `vec(f64)` and `f32s`
`vec(f32)`. `pkind` (`pkind_t`, `pkind_down/move/up/cancel`) is a pointer event's kind; `pointer` (`pointer_t`, a
value record) is a pointer event as the canvas hands it to its child: its kind, the world position `x, y` and the
device position `px, py` (CSS pixels on the canvas), the button, the stylus channels (pressure, tilts, twist,
tangential pressure, altitude, azimuth, width, height), the time stamp and the modifier keys. `rgb_t` and `rgba_t`
are colours (three or four f64, 0..1); `cblend` (`cblend_t`, `cblend_normal/difference`) is a canvas blend mode. An
`ints` kept sorted is an index: `ints_lower(a, n)` is the first position (a `usize`) whose element is not below `n`
(the position to insert `n` at), `ints_add(a, n)` inserts `n` when absent (the vec's own `remove(i)` keeps the
order). `opt_i32` (`opt_i32_t`, `_some`, `_none`) is an optional i32 value (an id), `opt_usize` an optional position
or count; `opt_f64` an optional number.
"""

from ..eco_mb import entry
from . import component
from ..llvm.kit import Kit, library

FILE = "editor-types.atz"

# The fields of a rectangle record (`rect_t` world rectangles, raster-tiles' pixel `drect_t`).
RECTANGLE_FIELDS = ["x0", "y0", "x1", "y1"]

EXPORTS = [
    "t_pu8",
    "str_t",
    "str_of",
    "opt_i32_t",
    "opt_i32_some",
    "opt_i32_none",
    "opt_usize_t",
    "opt_usize_some",
    "opt_usize_none",
    "opt_f64_t",
    "opt_f64_some",
    "opt_f64_none",
    "pkind_t",
    "pkind_down",
    "pkind_move",
    "pkind_up",
    "pkind_cancel",
    "pointer_t",
    "rgb_t",
    "rgba_t",
    "cblend_t",
    "cblend_normal",
    "cblend_difference",
] + [
    prefix + "_" + part for prefix in ["bytes", "ints", "usizes", "f64s", "f32s"] for part in ["t", "new", "ref", "mut"]
]
FUNCTION_EXPORTS = ["ints_lower", "ints_add", "str_eq"]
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
        ("kind", "pkind_t"),
        ("x", "t_f64"),
        ("y", "t_f64"),
        ("px", "t_f64"),
        ("py", "t_f64"),
        ("button", "t_i32"),
    ]
    + [(channel, "opt_f64_t") for channel in STYLUS_FIELDS]
    + [
        ("time", "t_f64"),
        ("shift", "t_bool"),
        ("ctrl", "t_bool"),
        ("alt", "t_bool"),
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
    component.enum(builder, statements, "pkind", ["down", "move", "up", "cancel"])
    # a colour (linear or sRGB by use: three or four f64 in 0..1) and the canvas's blend modes
    statements.append(
        builder.let(
            "rgb_t",
            builder.call(builder.field(builder.use("llvm"), "tuple"), builder.tuple(*[builder.use("t_f64")] * 3)),
        )
    )
    statements.append(
        builder.let(
            "rgba_t",
            builder.call(builder.field(builder.use("llvm"), "tuple"), builder.tuple(*[builder.use("t_f64")] * 4)),
        )
    )
    component.enum(builder, statements, "cblend", ["normal", "difference"])
    # an optional value (an id) and an optional position or count
    for prefix, element in [("opt_i32", "t_i32"), ("opt_usize", "t_usize")]:
        statements.append(
            builder.let(prefix + "_r", builder.call(builder.field(builder.use("option"), "type"), builder.use(element)))
        )
        for part, key in [("t", "type"), ("some", "some"), ("none", "none")]:
            statements.append(builder.let(prefix + "_" + part, builder.field(builder.use(prefix + "_r"), key)))
    # an optional number (a recorded sample's field the device did not give)
    statements.append(
        builder.let("opt_f64_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("t_f64")))
    )
    for part, key in [("t", "type"), ("some", "some"), ("none", "none")]:
        statements.append(builder.let("opt_f64_" + part, builder.field(builder.use("opt_f64_r"), key)))
    statements.append(
        builder.let(
            "pointer_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(part, builder.use(type_)) for part, type_ in POINTER_FIELDS]),
            ),
        )
    )
    statements.append(
        builder.let("str_r", builder.call(builder.field(builder.use("slice"), "type"), builder.use("t_u8")))
    )
    statements.append(builder.let("str_t", builder.field(builder.use("str_r"), "type")))
    statements.append(builder.let("str_of", builder.field(builder.use("str_r"), "of")))
    for prefix, element in [
        ("bytes", "t_u8"),
        ("ints", "t_i32"),
        ("usizes", "t_usize"),
        ("f64s", "t_f64"),
        ("f32s", "t_f32"),
    ]:
        statements.append(
            builder.let(prefix + "_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use(element)))
        )
        for part in ["t", "new", "ref", "mut"]:
            statements.append(
                builder.let(
                    prefix + "_" + part, builder.field(builder.use(prefix + "_r"), "type" if part == "t" else part)
                )
            )
    use = builder.use
    kit.dep(
        statements,
        "str_eq",
        ["a", "b"],
        ["str_t", "str_t"],
        "t_bool",
        builder.sequence(
            kit.if_(kit.ne(builder.field(use("a"), "len"), builder.field(use("b"), "len")), kit.ret(kit.b(False))),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                builder.field(use("a"), "len"),
                "bytes",
                kit.if_(
                    kit.ne(kit.m(use("a"), "at", use("i")), kit.m(use("b"), "at", use("i"))),
                    kit.ret(kit.b(False)),
                ),
            ),
            builder.return_(kit.b(True)),
        ),
    )
    kit.dep(
        statements,
        "ints_lower",
        ["a", "n"],
        ["ints_ref", "t_i32"],
        "t_usize",
        builder.sequence(
            builder.let("lo", kit.num(0, "t_usize")),
            builder.let("hi", kit.num(builder.field(use("a"), "len"), "t_usize")),
            kit.loop(
                "search",
                kit.if_(kit.ge(use("lo"), use("hi")), kit.brk("search")),
                builder.let("mid", kit.ushr(kit.add(use("lo"), use("hi")), builder.number(1))),
                kit.if_else(
                    kit.lt(kit.m(use("a"), "at", use("mid")), use("n")),
                    builder.module_builder.set(use("lo"), kit.add(use("mid"), builder.number(1))),
                    builder.module_builder.set(use("hi"), use("mid")),
                ),
            ),
            builder.return_(use("lo")),
        ),
    )
    kit.dep(
        statements,
        "ints_add",
        ["a", "n"],
        ["ints_mut", "t_i32"],
        "t_void",
        builder.sequence(
            builder.let("lo", kit.call("ints_lower", use("a"), use("n"))),
            kit.if_(
                kit.or_(
                    kit.ge(use("lo"), builder.field(use("a"), "len")),
                    kit.ne(kit.m(use("a"), "at", use("lo")), use("n")),
                ),
                kit.m(use("a"), "insert", builder.tuple(use("lo"), use("n"))),
            ),
        ),
    )
    return library(builder, statements, EXPORTS, FUNCTION_EXPORTS)
