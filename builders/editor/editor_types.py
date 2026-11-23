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

from ..eco_mb import p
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


def module(e):
    k = Kit(e)
    x = []
    k.bind(x)
    x.append(e.let("slice", e.import_local("slice", "slice-llvm.atz")))
    x.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    x.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    x.append(e.let("enum", e.import_local("enum", "enum-llvm.atz")))
    # a pointer event's kind
    component.enum(e, x, "pkind", ["down", "move", "up", "cancel"])
    # a colour (linear or sRGB by use: three or four f64 in 0..1) and the canvas's blend modes
    x.append(e.let("rgb_t", e.call(e.fld(e.v("llvm"), "tuple"), e.tup(*[e.v("t_f64")] * 3))))
    x.append(e.let("rgba_t", e.call(e.fld(e.v("llvm"), "tuple"), e.tup(*[e.v("t_f64")] * 4))))
    component.enum(e, x, "cblend", ["normal", "difference"])
    # an optional value (an id) and an optional position or count
    for pre, elem in [("opt_i32", "t_i32"), ("opt_usize", "t_usize")]:
        x.append(e.let(pre + "_r", e.call(e.fld(e.v("option"), "type"), e.v(elem))))
        for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
            x.append(e.let(pre + "_" + f, e.fld(e.v(pre + "_r"), g)))
    # an optional number (a recorded sample's field the device did not give)
    x.append(e.let("opt_f64_r", e.call(e.fld(e.v("option"), "type"), e.v("t_f64"))))
    for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(e.let("opt_f64_" + f, e.fld(e.v("opt_f64_r"), g)))
    x.append(
        e.let(
            "pointer_t",
            e.call(
                e.fld(e.v("llvm"), "record"),
                e.rec(*[p(f, e.v(t)) for f, t in POINTER_FIELDS]),
            ),
        )
    )
    x.append(e.let("str_r", e.call(e.fld(e.v("slice"), "type"), e.v("t_u8"))))
    x.append(e.let("str_t", e.fld(e.v("str_r"), "type")))
    x.append(e.let("str_of", e.fld(e.v("str_r"), "of")))
    for pre, elem in [
        ("bytes", "t_u8"),
        ("ints", "t_i32"),
        ("usizes", "t_usize"),
        ("f64s", "t_f64"),
        ("f32s", "t_f32"),
    ]:
        x.append(e.let(pre + "_r", e.call(e.fld(e.v("vec"), "type"), e.v(elem))))
        for f in ["t", "new", "ref", "mut"]:
            x.append(e.let(pre + "_" + f, e.fld(e.v(pre + "_r"), "type" if f == "t" else f)))
    v = e.v
    k.dep(
        x,
        "str_eq",
        ["a", "b"],
        ["str_t", "str_t"],
        "t_bool",
        e.seq(
            k.if_(k.ne(e.fld(v("a"), "len"), e.fld(v("b"), "len")), k.ret(k.b(False))),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                e.fld(v("a"), "len"),
                "bytes",
                k.if_(
                    k.ne(k.m(v("a"), "at", v("i")), k.m(v("b"), "at", v("i"))),
                    k.ret(k.b(False)),
                ),
            ),
            e.ret(k.b(True)),
        ),
    )
    k.dep(
        x,
        "ints_lower",
        ["a", "n"],
        ["ints_ref", "t_i32"],
        "t_usize",
        e.seq(
            e.let("lo", k.num(0, "t_usize")),
            e.let("hi", k.num(e.fld(v("a"), "len"), "t_usize")),
            k.loop(
                "search",
                k.if_(k.ge(v("lo"), v("hi")), k.brk("search")),
                e.let("mid", k.ushr(k.add(v("lo"), v("hi")), e.n(1))),
                k.if_else(
                    k.lt(k.m(v("a"), "at", v("mid")), v("n")),
                    e.mb.set(v("lo"), k.add(v("mid"), e.n(1))),
                    e.mb.set(v("hi"), v("mid")),
                ),
            ),
            e.ret(v("lo")),
        ),
    )
    k.dep(
        x,
        "ints_add",
        ["a", "n"],
        ["ints_mut", "t_i32"],
        "t_void",
        e.seq(
            e.let("lo", k.call("ints_lower", v("a"), v("n"))),
            k.if_(
                k.or_(
                    k.ge(v("lo"), e.fld(v("a"), "len")),
                    k.ne(k.m(v("a"), "at", v("lo")), v("n")),
                ),
                k.m(v("a"), "insert", e.tup(v("lo"), v("n"))),
            ),
        ),
    )
    return library(e, x, EXPORTS, FN_EXPORTS)
