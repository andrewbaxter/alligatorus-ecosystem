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
RECT_FIELDS = ["x0", "y0", "x1", "y1"]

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
] + [pre + "_" + f for pre in ["bytes", "ints", "usizes", "f64s", "f32s"] for f in ["t", "new", "ref", "mut"]]
FN_EXPORTS = ["ints_lower", "ints_add", "str_eq"]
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
    + [(c, "opt_f64_t") for c in STYLUS_FIELDS]
    + [
        ("time", "t_f64"),
        ("shift", "t_bool"),
        ("ctrl", "t_bool"),
        ("alt", "t_bool"),
    ]
)


def module(builder):
    k = Kit(builder)
    x = []
    k.bind(x)
    x.append(builder.let("slice", builder.import_local("slice", "slice-llvm.atz")))
    x.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    x.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    x.append(builder.let("enum", builder.import_local("enum", "enum-llvm.atz")))
    # a pointer event's kind
    component.enum(builder, x, "pkind", ["down", "move", "up", "cancel"])
    # a colour (linear or sRGB by use: three or four f64 in 0..1) and the canvas's blend modes
    x.append(
        builder.let(
            "rgb_t",
            builder.call(builder.field(builder.use("llvm"), "tuple"), builder.tuple(*[builder.use("t_f64")] * 3)),
        )
    )
    x.append(
        builder.let(
            "rgba_t",
            builder.call(builder.field(builder.use("llvm"), "tuple"), builder.tuple(*[builder.use("t_f64")] * 4)),
        )
    )
    component.enum(builder, x, "cblend", ["normal", "difference"])
    # an optional value (an id) and an optional position or count
    for pre, elem in [("opt_i32", "t_i32"), ("opt_usize", "t_usize")]:
        x.append(builder.let(pre + "_r", builder.call(builder.field(builder.use("option"), "type"), builder.use(elem))))
        for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
            x.append(builder.let(pre + "_" + f, builder.field(builder.use(pre + "_r"), g)))
    # an optional number (a recorded sample's field the device did not give)
    x.append(builder.let("opt_f64_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("t_f64"))))
    for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(builder.let("opt_f64_" + f, builder.field(builder.use("opt_f64_r"), g)))
    x.append(
        builder.let(
            "pointer_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(f, builder.use(t)) for f, t in POINTER_FIELDS]),
            ),
        )
    )
    x.append(builder.let("str_r", builder.call(builder.field(builder.use("slice"), "type"), builder.use("t_u8"))))
    x.append(builder.let("str_t", builder.field(builder.use("str_r"), "type")))
    x.append(builder.let("str_of", builder.field(builder.use("str_r"), "of")))
    for pre, elem in [
        ("bytes", "t_u8"),
        ("ints", "t_i32"),
        ("usizes", "t_usize"),
        ("f64s", "t_f64"),
        ("f32s", "t_f32"),
    ]:
        x.append(builder.let(pre + "_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use(elem))))
        for f in ["t", "new", "ref", "mut"]:
            x.append(builder.let(pre + "_" + f, builder.field(builder.use(pre + "_r"), "type" if f == "t" else f)))
    v = builder.use
    k.dep(
        x,
        "str_eq",
        ["a", "b"],
        ["str_t", "str_t"],
        "t_bool",
        builder.sequence(
            k.if_(k.ne(builder.field(v("a"), "len"), builder.field(v("b"), "len")), k.ret(k.b(False))),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                builder.field(v("a"), "len"),
                "bytes",
                k.if_(
                    k.ne(k.m(v("a"), "at", v("i")), k.m(v("b"), "at", v("i"))),
                    k.ret(k.b(False)),
                ),
            ),
            builder.return_(k.b(True)),
        ),
    )
    k.dep(
        x,
        "ints_lower",
        ["a", "n"],
        ["ints_ref", "t_i32"],
        "t_usize",
        builder.sequence(
            builder.let("lo", k.num(0, "t_usize")),
            builder.let("hi", k.num(builder.field(v("a"), "len"), "t_usize")),
            k.loop(
                "search",
                k.if_(k.ge(v("lo"), v("hi")), k.brk("search")),
                builder.let("mid", k.ushr(k.add(v("lo"), v("hi")), builder.number(1))),
                k.if_else(
                    k.lt(k.m(v("a"), "at", v("mid")), v("n")),
                    builder.module_builder.set(v("lo"), k.add(v("mid"), builder.number(1))),
                    builder.module_builder.set(v("hi"), v("mid")),
                ),
            ),
            builder.return_(v("lo")),
        ),
    )
    k.dep(
        x,
        "ints_add",
        ["a", "n"],
        ["ints_mut", "t_i32"],
        "t_void",
        builder.sequence(
            builder.let("lo", k.call("ints_lower", v("a"), v("n"))),
            k.if_(
                k.or_(
                    k.ge(v("lo"), builder.field(v("a"), "len")),
                    k.ne(k.m(v("a"), "at", v("lo")), v("n")),
                ),
                k.m(v("a"), "insert", builder.tuple(v("lo"), v("n"))),
            ),
        ),
    )
    return library(builder, x, EXPORTS, FN_EXPORTS)
