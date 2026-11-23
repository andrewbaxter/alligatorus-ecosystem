"""editor-canvas.atz: the drawing area of an editor (llvm target; dependencies over webidl-llvm.atz's hooks, typed
with the ecosystem's libraries).

A canvas is three stacked canvas elements filling a container: a grid (2D), the raster layers (WebGL2) and the
vector layers (2D, on top, taking the pointer). The area doesn't follow the ide's theme: its background is a fixed
neutral grey, and the grid and vector layers draw by inverting what is under them (white, blended by difference), so
they show over the background, the paper and any ink alike. World coordinates are millimetres, y down; the view has
a center (the world point at the middle of the area) and a scale (CSS pixels per millimetre).

A canvas is two owned records. Its state (`cv_t`: component.shared_record, a record in a cell shared by reference
count; `cv_sref` a borrow of an owner, which the exported `cv_*` take, each holding the state's guard for the call)
holds its elements, contexts, WebGL program and uniform locations and its view. Its child is shared apart (`chd`):
a pointer closure computes the pointer record under the state's writer and calls the child with the state released,
since the child reaches the canvas again. The component (`cvc_t`, what `cv_new(parent, fit, child)` makes in `parent`, a
node, and
yields) holds its listeners, toolbar buttons and the `ResizeObserver` on its area, and one owner of the state
(`state`): every closure the canvas registers owns another, so the state lives while any of them does and none holds
a bare pointer; dropping the component removes the listeners, disconnects the observer, drops the state's last
owner (releasing the elements) and frees both records. The toolbar: recentering and toggling the grid are handled
by closures the canvas owns, fitting by the editor's callable `fit` (editor-ui.atz `ev_cb`, owned: the editor knows
the extent, and calls `cv_fit`). The canvas listens
on its top element: panning (the middle or right button) and zooming (the wheel) are its own, the context menu is
suppressed, and every other pointer event goes to the `child` (an owned `cv_child` interface value, iface-llvm.atz:
`down(p)`, `move(p)`, `up(p)`, `dblclick(p)`, each with the pointer record the canvas reads from the event, editor-types
`pointer_t`; a double click's is a `MouseEvent`'s, without pen readings; a move's coalesced events each give one).
The listeners are typed (editor-ui's `listen_<event>`): each closure takes its event's interface, so no event is
cast, but for a move's coalesced events (any handles: borrowed as the `PointerEvent`s they are).

The area's size follows its element through the observer (the device pixel ratio is read each frame). Each frame:
`cv_begin(cv)` sizes the canvases to the area, clears, draws the grid and the origin, and sets the vector canvas to
world coordinates. Then layers draw: raster layers with `cv_image(cv, tex, x0,
y0, x1, y1, alpha)` (a texture over a world rectangle, premultiplied RGBA, mipmapped), vector layers with
`cv_style(cv, alpha, width)` (`width` in CSS pixels whatever the zoom) and `cv_line`, `cv_circle(cv, x, y, r,
fill)` (`fill` a bool: filled, else stroked), `cv_move`/`cv_line_to`/`cv_stroke` (a path). Textures
(`WebGLTexture` handles: `tex_t`, `tex_raw`): `cv_tex_new(cv)` (owned),
`cv_tex_set(cv, tex, w, h, px)` (RGBA8 rows, top row first: `px` a borrowed `bytes` of exactly `w * h * 4` bytes,
any other length traps) and `cv_tex_sub(cv, tex, x, y, w, h, px)` (a rectangle at (x, y) replaced, `px` the same).

The view: `cv_wx(cv, ev)` and `cv_wy(cv, ev)` are a pointer event's world position; `cv_scale(cv)`; `cv_fit(cv,
rect)` fits an extent (`rect_opt_t`: an option of `rect_t`, `(x0, y0, x1, y1)`; a component's `*_extent` yields
one; measuring the area first, so it works before the first frame; none, or an empty rectangle: the origin in the
middle, 1 CSS pixel per CSS pixel's worth of millimetres: 96 dpi). The grid's step is 1, 2 or 5 times a power of
ten millimetres, the smallest at least 24 CSS pixels.
"""

from .. import target_mb as tm

from ..collections import closure as closure_lib, iface as iface_lib
from ..eco_mb import entry
from .component import constant, record, trap, use
from . import component, editor_mem, editor_types, editor_ui
from ..numeric import math_llvm
from ..llvm.kit import library

FILE = "editor-canvas.atz"
SHADERS_FILE = "editor-canvas-shaders.atz"

# The default options: a neutral grey, millimetres (a CSS pixel is 1/96 inch), the layers blended by difference.
MM_PER_PX = 25.4 / 96
GREY = 200 / 255


def default_opts(builder, k, opts_t):
    """The canvas's default options as a literal of `opts_t` (the `cv_opts_t` type, lowered), in a staged body."""
    return builder.module_builder.as_(
        builder.record(
            builder.entry(
                "background",
                builder.module_builder.as_(
                    builder.tuple(builder.number(GREY), builder.number(GREY), builder.number(GREY), builder.number(1)),
                    k.lo("rgba_t"),
                ),
            ),
            builder.entry("units", builder.number(MM_PER_PX)),
            builder.entry("blend", builder.call(k.lo("cblend_difference"), builder.tuple())),
        ),
        opts_t,
    )


# The record: (field, type binding); the owned handles first, then the view.
# The state's DOM and GL objects, made (and bound under their field names) before the state record.
MADE_FIELDS = [
    ("el", "el_t"),
    ("c_grid", "canvas_t"),
    ("c_gl", "canvas_t"),
    ("c_over", "canvas_t"),
    ("x_grid", "ctx2d_t"),
    ("x_over", "ctx2d_t"),
    ("gl", "gl_t"),
    ("prog", "prog_t"),
    ("u_rect", "uloc_t"),
    ("u_alpha", "uloc_t"),
]
FIELDS = MADE_FIELDS + [
    ("grid_on", "t_bool"),
    ("panning", "t_bool"),
    ("pw", "t_i32"),
    ("ph", "t_i32"),
    ("w", "t_f64"),
    ("h", "t_f64"),
    ("dpr", "t_f64"),
    ("cx", "t_f64"),
    ("cy", "t_f64"),
    ("scale", "t_f64"),
    ("pan_x", "t_f64"),
    ("pan_y", "t_f64"),
    ("unit_px", "t_f64"),
]
# The component: its controls (dropped first, in order: the pointer listeners, the toolbar's recenter, fit and grid
# buttons, the resize observer) and the state's owner.
COMPONENT_FIELDS = [
    ("listeners", "listeners_t"),
    ("recenter", "button_t"),
    ("fit", "button_t"),
    ("grid", "button_t"),
    ("resize", "resize_t"),
    ("state", "cv_t"),
]
HOOKS = [
    ("h_context", "op", "HTMLCanvasElement", "getContext"),
    # the checked downcasts: a new handle of the interface (none when the object is not one)
    ("h_as_canvas", "cast", "HTMLCanvasElement", ""),
    ("h_as_ctx2d", "cast", "CanvasRenderingContext2D", ""),
    ("h_as_gl", "cast", "WebGL2RenderingContext", ""),
    # the borrow cast of a coalesced event (any handle, a sequence's element) to the `PointerEvent` it is: a borrow of
    # the same handle (none when the object is not one); the listeners' events are typed (editor-ui's `listen_*`)
    ("h_ref_pev", "cast_ref", "PointerEvent", ""),
    ("h_set_w", "set", "HTMLCanvasElement", "width"),
    ("h_set_h", "set", "HTMLCanvasElement", "height"),
    ("h_client_w", "get", "Element", "clientWidth"),
    ("h_client_h", "get", "Element", "clientHeight"),
    ("h_dpr", "get", "Window", "devicePixelRatio"),
    ("h_capture", "op", "Element", "setPointerCapture"),
    ("h_button", "get", "MouseEvent", "button"),
    ("h_client_x", "get", "MouseEvent", "clientX#0"),
    ("h_client_y", "get", "MouseEvent", "clientY#0"),
    ("h_offset_x", "get", "MouseEvent", "offsetX"),
    ("h_offset_y", "get", "MouseEvent", "offsetY"),
    ("h_pointer_id", "get", "PointerEvent", "pointerId"),
    ("h_pressure", "get", "PointerEvent", "pressure"),
    ("h_tilt_x", "get", "PointerEvent", "tiltX"),
    ("h_tilt_y", "get", "PointerEvent", "tiltY"),
    ("h_twist", "get", "PointerEvent", "twist"),
    ("h_tangential", "get", "PointerEvent", "tangentialPressure"),
    ("h_altitude", "get", "PointerEvent", "altitudeAngle"),
    ("h_azimuth", "get", "PointerEvent", "azimuthAngle"),
    ("h_width", "get", "PointerEvent", "width"),
    ("h_height", "get", "PointerEvent", "height"),
    ("h_coalesced", "op", "PointerEvent", "getCoalescedEvents"),
    ("h_shift", "get", "MouseEvent", "shiftKey"),
    ("h_ctrl", "get", "MouseEvent", "ctrlKey"),
    ("h_alt", "get", "MouseEvent", "altKey"),
    ("h_time", "get", "Event", "timeStamp"),
    ("h_seq_len", "intrinsic", "", "seq_len"),
    ("h_seq_get", "intrinsic", "", "seq_get"),
    ("h_delta_y", "get", "WheelEvent", "deltaY"),
    ("h_delta_mode", "get", "WheelEvent", "deltaMode"),
    ("h_ro_new", "ctor", "ResizeObserver", ""),
    ("h_ro_observe", "op", "ResizeObserver", "observe"),
    ("h_ro_cb", "callback", "ResizeObserverCallback", ""),
    ("x_set_transform", "op", "CanvasRenderingContext2D", "setTransform#0"),
    ("x_reset", "op", "CanvasRenderingContext2D", "resetTransform"),
    ("x_clear", "op", "CanvasRenderingContext2D", "clearRect"),
    ("x_begin", "op", "CanvasRenderingContext2D", "beginPath"),
    ("x_move", "op", "CanvasRenderingContext2D", "moveTo"),
    ("x_line", "op", "CanvasRenderingContext2D", "lineTo"),
    ("x_arc", "op", "CanvasRenderingContext2D", "arc"),
    ("x_stroke", "op", "CanvasRenderingContext2D", "stroke#0"),
    ("x_fill", "op", "CanvasRenderingContext2D", "fill#0"),
    ("x_line_width", "set", "CanvasRenderingContext2D", "lineWidth"),
    ("x_stroke_style", "set", "CanvasRenderingContext2D", "strokeStyle"),
    ("x_fill_style", "set", "CanvasRenderingContext2D", "fillStyle"),
    ("x_alpha", "set", "CanvasRenderingContext2D", "globalAlpha"),
    ("x_composite", "set", "CanvasRenderingContext2D", "globalCompositeOperation"),
    ("x_rect", "op", "CanvasRenderingContext2D", "rect"),
    ("x_close", "op", "CanvasRenderingContext2D", "closePath"),
    ("x_font", "set", "CanvasRenderingContext2D", "font"),
    ("x_fill_text", "op", "CanvasRenderingContext2D", "fillText"),
    ("h_set_attr", "op", "Element", "setAttribute"),
    ("x_cap", "set", "CanvasRenderingContext2D", "lineCap"),
    ("x_join", "set", "CanvasRenderingContext2D", "lineJoin"),
    ("g_viewport", "op", "WebGL2RenderingContext", "viewport"),
    ("g_clear_color", "op", "WebGL2RenderingContext", "clearColor"),
    ("g_clear", "op", "WebGL2RenderingContext", "clear"),
    ("g_create_shader", "op", "WebGL2RenderingContext", "createShader"),
    ("g_shader_source", "op", "WebGL2RenderingContext", "shaderSource"),
    ("g_compile_shader", "op", "WebGL2RenderingContext", "compileShader"),
    ("g_create_program", "op", "WebGL2RenderingContext", "createProgram"),
    ("g_attach", "op", "WebGL2RenderingContext", "attachShader"),
    ("g_link", "op", "WebGL2RenderingContext", "linkProgram"),
    ("g_use", "op", "WebGL2RenderingContext", "useProgram"),
    ("g_uniform_loc", "op", "WebGL2RenderingContext", "getUniformLocation"),
    ("g_uniform4f", "op", "WebGL2RenderingContext", "uniform4f"),
    ("g_uniform1f", "op", "WebGL2RenderingContext", "uniform1f"),
    ("g_uniform1i", "op", "WebGL2RenderingContext", "uniform1i"),
    ("g_enable", "op", "WebGL2RenderingContext", "enable"),
    ("g_blend", "op", "WebGL2RenderingContext", "blendFunc"),
    ("g_create_tex", "op", "WebGL2RenderingContext", "createTexture"),
    ("g_bind_tex", "op", "WebGL2RenderingContext", "bindTexture"),
    ("g_tex_param", "op", "WebGL2RenderingContext", "texParameteri"),
    ("g_tex_image", "op", "WebGL2RenderingContext", "texImage2D#0"),
    ("g_tex_sub", "op", "WebGL2RenderingContext", "texSubImage2D#0"),
    ("g_mipmap", "op", "WebGL2RenderingContext", "generateMipmap"),
    ("g_draw", "op", "WebGL2RenderingContext", "drawArrays"),
]

CONSTS = [
    "VERTEX_SHADER",
    "FRAGMENT_SHADER",
    "TEXTURE_2D",
    "RGBA",
    "UNSIGNED_BYTE",
    "TEXTURE_MIN_FILTER",
    "TEXTURE_MAG_FILTER",
    "TEXTURE_WRAP_S",
    "TEXTURE_WRAP_T",
    "LINEAR",
    "LINEAR_MIPMAP_LINEAR",
    "CLAMP_TO_EDGE",
    "BLEND",
    "ONE",
    "ONE_MINUS_SRC_ALPHA",
    "COLOR_BUFFER_BIT",
    "TRIANGLE_STRIP",
]

TEXTS = {
    "t_empty": "",
    "t_div": "div",
    "t_canvas": "canvas",
    "t_2d": "2d",
    "t_webgl2": "webgl2",
    "t_round": "round",
    "t_white": "#fff",
    "t_source_over": "source-over",
    "t_difference": "difference",
    "t_style": "style",
    "t_background": "background: ",
    "t_blend_css": "mix-blend-mode: difference",
    "t_font": "12px sans-serif",
    "t_u_rect": "u_rect",
    "t_u_alpha": "u_alpha",
    "t_u_tex": "u_tex",
    "c_canvas": "ed_canvas",
    "c_toolbar": "ed_toolbar",
    "t_css": """
.ed_canvas { position: relative; flex: 1 1 0; min-width: 0; min-height: 0; overflow: hidden; touch-action: none;
  isolation: isolate; }
.ed_canvas > canvas { position: absolute; left: 0; top: 0; width: 100%; height: 100%; }
.ed_toolbar { position: absolute; left: var(--merman-spacing-panel); top: var(--merman-spacing-panel);
  display: flex; gap: var(--merman-spacing-inline_gap); }
""",
    "t_recenter": "Recenter",
    "t_fit": "Fit",
    "t_grid": "Grid",
}


# The handle types bound: (binding prefix, interface; None: `handle_any()`).
HANDLES = [
    ("canvas", "HTMLCanvasElement"),
    ("ctx2d", "CanvasRenderingContext2D"),
    ("gl", "WebGL2RenderingContext"),
    ("prog", "WebGLProgram"),
    ("shader", "WebGLShader"),
    ("tex", "WebGLTexture"),
    ("uloc", "WebGLUniformLocation"),
    ("ro", "ResizeObserver"),
    ("ro_fn", "ResizeObserverCallback"),
    ("any", None),
]
UI_TYPES = [
    "el_t",
    "el_raw",
    "el_ref",
    "node_raw",
    "node_ref",
    "target_raw",
    "event_t",
    "event_raw",
    "event_ref",
    "mouse_ref",
    "pev_ref",
    "wheel_ref",
    "button_t",
    "str_t",
    "str_of",
    "ev_cb_t",
    "mouse_cb_t",
    "pev_cb_t",
    "wheel_cb_t",
    "listener_t",
]
VEC_TYPES = [("listeners", "listener_t")]
# The event each pointer closure (`<name>_make`) listens for on the top canvas (editor-ui's `listen_<event>`).
LISTENED = {
    "down": "pointerdown",
    "move": "pointermove",
    "up": "pointerup",
    "cancel": "pointercancel",
    "dblclick": "dblclick",
    "wheel": "wheel",
    "ctxmenu": "contextmenu",
}
# The callable of each closure the canvas registers (editor-ui's): the interface of the event it listens for.
CLOSURE_CALLABLES = {
    "recenter_make": "ev_cb_t",
    "grid_make": "ev_cb_t",
    "down_make": "pev_cb_t",
    "move_make": "pev_cb_t",
    "up_make": "pev_cb_t",
    "cancel_make": "pev_cb_t",
    "dblclick_make": "mouse_cb_t",
    "wheel_make": "wheel_cb_t",
    "ctxmenu_make": "pev_cb_t",
}
# The child interface's methods, each taking the pointer record (editor-types `pointer_t`) the canvas read from
# the event: a child never sees the DOM.
CHILD_METHODS = ["down", "move", "up", "dblclick"]
TYPE_EXPORTS = [
    "cv_t",
    "cv_sref",
    "cvc_t",
    "tex_t",
    "tex_raw",
    "cv_child_t",
    "cv_opts_t",
] + [
    "rect_t",
    "rect_opt_t",
    "rect_opt_some",
    "rect_opt_none",
]
EXPORTS = [
    "cv_new",
    "cv_begin",
    "cv_image",
    "cv_tex_new",
    "cv_tex_set",
    "cv_tex_sub",
    "cv_style",
    "cv_line",
    "cv_rect",
    "cv_polygon",
    "cv_text",
    "cv_circle",
    "cv_move",
    "cv_line_to",
    "cv_stroke",
    "cv_view",
    "cv_scale",
    "cv_fit",
]


def module(builder):
    k = component.StateKit(builder, "cv", [n for n in EXPORTS if n != "cv_new"])
    # Level one: the handle types, the editor-ui types, the WebGL constants.
    x = []
    k.bind(x)
    x.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    x.append(builder.let("webidl", builder.import_local("webidl", "webidl-llvm.atz")))
    x.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    x.append(builder.let("ui", builder.import_local("ui", editor_ui.FILE)))
    for n in UI_TYPES:
        x.append(builder.let(n, builder.field(builder.use("ui"), n)))
    # the pointer event kinds
    x.append(builder.let("types", builder.import_local("types", editor_types.FILE)))
    use(
        builder,
        x,
        "types",
        ["pkind_t", "pkind_down", "pkind_move", "pkind_up", "pkind_cancel", "pointer_t"]
        + [
            "rgb_t",
            "rgba_t",
            "cblend_t",
            "cblend_normal",
            "cblend_difference",
            "f64s_ref",
        ]
        + ["bytes_t", "bytes_ref", "bytes_mut", "bytes_new", "opt_f64_some", "opt_f64_none"],
    )
    # the canvas's options: its background, the world units per CSS pixel at scale 1 and the blend of the grid and
    # vector layers over the picture
    x.append(
        builder.let(
            "cv_opts_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    entry("background", builder.use("rgba_t")),
                    entry("units", builder.use("t_f64")),
                    entry("blend", builder.use("cblend_t")),
                ),
            ),
        )
    )
    # the listeners' vec (made before the closures capture the state)
    x.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    for name, elem in VEC_TYPES:
        x.append(builder.let(name + "_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use(elem))))
        for f in ["t", "new", "ref", "mut"]:
            x.append(builder.let(name + "_" + f, builder.field(builder.use(name + "_r"), "type" if f == "t" else f)))
    # the child interface
    x.append(builder.let("iface", builder.import_local("iface", iface_lib.FILE)))
    x.append(
        builder.let(
            "cv_child_r",
            builder.call(
                builder.field(builder.use("iface"), "declare"),
                builder.record(
                    entry(
                        "methods",
                        builder.record(
                            *[
                                entry(
                                    m,
                                    builder.record(
                                        entry("arg", builder.use("pointer_t")),
                                        entry("ret", builder.use("t_void")),
                                        entry("self", builder.string("mut")),
                                    ),
                                )
                                for m in CHILD_METHODS
                            ]
                        ),
                    )
                ),
            ),
        )
    )
    for f in ["t", "ref", "mut"]:
        x.append(builder.let("cv_child_" + f, builder.field(builder.use("cv_child_r"), f if f != "t" else "type")))
    for pre, iface in HANDLES:
        x.append(
            builder.let(
                "h_" + pre,
                (
                    builder.call(builder.field(builder.use("webidl"), "handle_any"), builder.tuple())
                    if iface is None
                    else builder.call(builder.field(builder.use("webidl"), "handle"), builder.string(iface))
                ),
            )
        )
        for f in editor_ui.HANDLE_FIELDS:
            x.append(builder.let(pre + "_" + f, builder.field(builder.use("h_" + pre), "type" if f == "t" else f)))
    editor_ui.hook_options(builder, x)
    # the resize callback's argument: the observer's entries and the observer (owned handles, released unused)
    x.append(builder.let("ro_args_t", k.tuple_t(["any_t", "ro_t"])))
    for c in CONSTS:
        x.append(
            builder.let(
                "k_" + c,
                builder.call(
                    builder.field(builder.use("webidl"), "const"),
                    builder.record(
                        entry("iface", builder.string("WebGL2RenderingContext")), entry("member", builder.string(c))
                    ),
                ),
            )
        )

    # The resize callback's callable (closure-llvm.atz) over the argument tuple.
    x.append(builder.let("closure", builder.import_local("closure", closure_lib.FILE)))
    x.append(
        builder.let(
            "ro_cb_r",
            builder.call(
                builder.field(builder.use("closure"), "callable"),
                builder.record(entry("arg", builder.use("ro_args_t")), entry("ret", builder.use("t_void"))),
            ),
        )
    )
    for f in ["t", "ref", "mut"]:
        x.append(builder.let("ro_cb_" + f, builder.field(builder.use("ro_cb_r"), f if f != "t" else "type")))

    # The resize observer's record (the observer and its callback's function, which owns the closure) and the
    # dependency disconnecting the observer, which the record's destroy runs before releasing them.
    x.append(builder.let("record", builder.import_local("record", component.RECORD_FILE)))
    x.append(
        builder.let(
            "h_ro_disconnect",
            builder.call(
                builder.field(builder.use("webidl"), "op"),
                builder.record(
                    entry("iface", builder.string("ResizeObserver")), entry("member", builder.string("disconnect"))
                ),
            ),
        )
    )
    x.append(
        builder.let(
            "rorec_s",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    entry("ro", builder.use("ro_t")),
                    entry("fn", builder.use("ro_fn_t")),
                ),
            ),
        )
    )
    x.append(builder.let("rorec_r", builder.call(builder.field(builder.use("record"), "over"), builder.use("rorec_s"))))
    x.append(builder.let("rorec_raw", builder.field(builder.use("rorec_r"), "raw")))
    k.dep(
        x,
        "ro_stop",
        ["r"],
        ["rorec_raw"],
        "t_void",
        builder.sequence(
            builder.call(builder.lower(builder.use("h_ro_disconnect")), builder.field(builder.use("r"), "ro"))
        ),
    )

    # The owned resize record type over the struct and the dependency.
    x.append(
        builder.let(
            "resize_r",
            builder.call(
                builder.field(builder.use("record"), "owning"),
                builder.record(entry("struct", builder.use("rorec_s")), entry("drop", builder.use("ro_stop"))),
            ),
        )
    )
    x.append(builder.let("resize_t", builder.field(builder.use("resize_r"), "type")))
    x.append(builder.let("rorec_new", builder.field(builder.use("resize_r"), "new")))

    # The record, the hooks and the dependencies.
    # an extent: a world rectangle, or none
    x.append(
        builder.let(
            "rect_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(f, builder.use("t_f64")) for f in editor_types.RECT_FIELDS]),
            ),
        )
    )
    x.append(
        builder.let("rect_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("rect_t")))
    )
    for f in ["t", "some", "none"]:
        x.append(builder.let("rect_opt_" + f, builder.field(builder.use("rect_opt_r"), "type" if f == "t" else f)))
    x.append(builder.let("math", builder.import_local("math", math_llvm.FILE)))
    for bind, kind, iface, member in HOOKS:
        x.append(
            builder.let(
                bind,
                builder.call(
                    builder.field(builder.use("webidl"), kind),
                    builder.record(entry("iface", builder.string(iface)), entry("member", builder.string(member))),
                ),
            )
        )
    for name, text in TEXTS.items():
        k.text(x, name, text)
    x.append(builder.let("shaders", builder.import_local("shaders", SHADERS_FILE)))
    for name in ["vs_text", "fs_text"]:
        x.append(
            builder.let(
                "c_" + name,
                builder.call(
                    builder.field(builder.use("llvm"), "cstr_dep"),
                    builder.record(
                        entry("name", builder.string(name)), entry("text", builder.field(builder.use("shaders"), name))
                    ),
                ),
            )
        )
    x.append(builder.let("shared", builder.import_local("shared", "shared-llvm.atz")))
    x.append(builder.let("cell", builder.import_local("cell", "cell-llvm.atz")))
    x.append(builder.let("mem", builder.import_local("mem", editor_mem.FILE)))
    component.shared_record(builder, x, "cv", FIELDS)
    # the child, shared apart from the state: a pointer closure computes the pointer record under the state's guard,
    # then calls the child with the state released (the child reaches the canvas again)
    component.shared_cell(builder, x, "chd", "cv_child_t")
    x.append(
        builder.let("opt_ptr_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("pointer_t")))
    )
    for f_, g_ in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(builder.let("opt_ptr_" + f_, builder.field(builder.use("opt_ptr_r"), g_)))
    record(builder, x, "cvc", COMPONENT_FIELDS)
    v = builder.use

    def M(f, *args):
        return k.lib("math", f, *args)

    def U(f, *args):
        return k.lib("ui", f, *args)

    def share():
        """Another owner of the canvas's state, for a closure it registers (cv_new)."""
        return component.share(builder, k, "cv", v("cv_o"))

    def c(name):
        return builder.field(v("cv"), name)

    def ts(name):
        return k.sconst(name)

    def t(name):
        return k.sargs(ts(name))

    def K(cname):
        return k.lo("k_" + cname)

    def gl():
        return c("gl")

    def cx(name):
        return c(name)

    def f64(i):
        return builder.module_builder.as_(i, k.lo("t_f64"))

    def cast_ret(opt):
        """Returns the payload of the option `opt`, a downcast that holds here (none traps)."""
        return builder.match_of(
            opt,
            "c",
            None,
            entry("some", k.ret(k.m(v("c"), "move", builder.tuple()))),
            entry("none", trap(builder)),
        )

    # a canvas element (`createElement` yields an `Element`: the canvas is its cast)
    k.dep(
        x,
        "cv_canvas",
        ["parent"],
        ["node_ref"],
        "canvas_t",
        builder.sequence(
            builder.let("el", U("el", v("parent"), ts("t_canvas"), k.sconst("t_empty"))),
            cast_ret(k.call("h_as_canvas", v("el"))),
        ),
    )

    # The nullable results the canvas needs are never null here (a fresh canvas gives its contexts, a live WebGL
    # context its shaders and uniform locations): a missing one traps.
    k.dep(
        x,
        "cv_context",
        ["canvas", "kind", "len"],
        ["canvas_ref", "t_pu8", "t_usize"],
        "any_t",
        builder.match_of(
            k.call("h_context", v("canvas"), v("kind"), v("len"), k.call("any_none")),
            "c",
            None,
            entry("some", k.ret(k.m(v("c"), "move", builder.tuple()))),
            entry("none", trap(builder)),
        ),
    )
    k.dep(
        x,
        "cv_shader",
        ["gl", "kind"],
        ["gl_ref", "t_u32"],
        "shader_t",
        builder.match_of(
            k.call("g_create_shader", v("gl"), v("kind")),
            "s",
            None,
            entry("some", k.ret(k.m(v("s"), "move", builder.tuple()))),
            entry("none", trap(builder)),
        ),
    )
    k.dep(
        x,
        "cv_uloc",
        ["gl", "prog", "name", "len"],
        ["gl_ref", "prog_ref", "t_pu8", "t_usize"],
        "uloc_t",
        builder.match_of(
            k.call("g_uniform_loc", v("gl"), v("prog"), v("name"), v("len")),
            "u",
            None,
            entry("some", k.ret(k.m(v("u"), "move", builder.tuple()))),
            entry("none", trap(builder)),
        ),
    )

    # The canvas's context of a kind as its interface's handle (`getContext` yields any handle: the context's cast).
    for name, ret, hook in [("cv_ctx2d", "ctx2d_t", "h_as_ctx2d"), ("cv_gl", "gl_t", "h_as_gl")]:
        k.dep(
            x,
            name,
            ["canvas", "kind", "len"],
            ["canvas_ref", "t_pu8", "t_usize"],
            ret,
            builder.sequence(
                builder.let("any", k.call("cv_context", v("canvas"), v("kind"), v("len"))),
                cast_ret(k.call(hook, v("any"))),
            ),
        )

    def context(canvas, kind, dep):
        """The canvas's context of `kind` by the dependency `dep` (`cv_ctx2d`, `cv_gl`)."""
        return k.call(dep, canvas, *t(kind))

    def shader(glv, prog, kind, text):
        """Statements compiling a shader and attaching it to `prog` (the shader handle released after)."""
        return [
            builder.let("sh", k.call("cv_shader", glv, K(kind))),
            k.call("g_shader_source", glv, v("sh"), k.cstr(text), k.clen(text)),
            k.call("g_compile_shader", glv, v("sh")),
            k.call("g_attach", glv, prog, v("sh")),
        ]

    k.dep(x, "cv_scale", ["cv"], ["cv_ref"], "t_f64", builder.return_(k.val(c("scale"), "t_f64")))
    # The area captures the pointer of `ev` (a child's drag goes on outside the area).

    # world to CSS pixels of the area
    def sx(wx):
        return k.add(k.mul(k.sub(wx, c("cx")), c("scale")), k.mul(c("w"), builder.number(0.5)))

    def sy(wy):
        return k.add(k.mul(k.sub(wy, c("cy")), c("scale")), k.mul(c("h"), builder.number(0.5)))

    def wx_of(px):
        return k.add(c("cx"), k.div(k.sub(px, k.mul(c("w"), builder.number(0.5))), c("scale")))

    def wy_of(py):
        return k.add(c("cy"), k.div(k.sub(py, k.mul(c("h"), builder.number(0.5))), c("scale")))

    def set_world(ctx):
        """The 2D context drawing in world coordinates."""
        d = k.mul(c("scale"), c("dpr"))
        return k.call(
            "x_set_transform",
            cx(ctx),
            d,
            k.f64(0),
            k.f64(0),
            d,
            k.mul(k.sub(k.mul(c("w"), builder.number(0.5)), k.mul(c("cx"), c("scale"))), c("dpr")),
            k.mul(k.sub(k.mul(c("h"), builder.number(0.5)), k.mul(c("cy"), c("scale"))), c("dpr")),
        )

    def white(ctx):
        return [
            k.call("x_stroke_style", cx(ctx), *t("t_white")),
            k.call("x_fill_style", cx(ctx), *t("t_white")),
        ]

    # The grid: lines every 1, 2 or 5 times a power of ten millimetres, at least 24 CSS pixels apart; the origin's
    # axes stronger.
    k.dep(
        x,
        "cv_grid_draw",
        ["cv"],
        ["cv_mut"],
        "t_void",
        builder.sequence(
            # the step: down to a power of ten under 24 pixels, then up through 1, 2, 5 to the first at or over
            builder.let("step", k.f64(1)),
            k.loop(
                "down",
                k.if_(k.lt(k.mul(v("step"), c("scale")), builder.number(24)), k.brk("down")),
                builder.module_builder.set(v("step"), k.mul(v("step"), builder.number(0.1))),
            ),
            k.loop(
                "pick",
                k.if_(k.ge(k.mul(v("step"), c("scale")), builder.number(24)), k.brk("pick")),
                k.if_else(
                    k.lt(k.mul(k.mul(v("step"), builder.number(2)), c("scale")), builder.number(24)),
                    k.if_else(
                        k.lt(k.mul(k.mul(v("step"), builder.number(5)), c("scale")), builder.number(24)),
                        builder.module_builder.set(v("step"), k.mul(v("step"), builder.number(10))),
                        builder.module_builder.set(v("step"), k.mul(v("step"), builder.number(5))),
                    ),
                    builder.module_builder.set(v("step"), k.mul(v("step"), builder.number(2))),
                ),
            ),
            set_world("x_grid"),
            *white("x_grid"),
            k.call("x_alpha", cx("x_grid"), k.f64(0.25)),
            k.call("x_line_width", cx("x_grid"), k.div(builder.number(1), c("scale"))),
            builder.let("x0", wx_of(k.f64(0))),
            builder.let("x1", wx_of(c("w"))),
            builder.let("y0", wy_of(k.f64(0))),
            builder.let("y1", wy_of(c("h"))),
            k.call("x_begin", cx("x_grid")),
            builder.let("gx", k.mul(k.floor(k.div(v("x0"), v("step"))), v("step"))),
            k.loop(
                "vert",
                k.if_(k.gt(v("gx"), v("x1")), k.brk("vert")),
                k.call("x_move", cx("x_grid"), v("gx"), v("y0")),
                k.call("x_line", cx("x_grid"), v("gx"), v("y1")),
                builder.module_builder.set(v("gx"), k.add(v("gx"), v("step"))),
            ),
            builder.let("gy", k.mul(k.floor(k.div(v("y0"), v("step"))), v("step"))),
            k.loop(
                "horiz",
                k.if_(k.gt(v("gy"), v("y1")), k.brk("horiz")),
                k.call("x_move", cx("x_grid"), v("x0"), v("gy")),
                k.call("x_line", cx("x_grid"), v("x1"), v("gy")),
                builder.module_builder.set(v("gy"), k.add(v("gy"), v("step"))),
            ),
            k.call("x_stroke", cx("x_grid")),
            k.call("x_alpha", cx("x_grid"), k.f64(0.6)),
            k.call("x_begin", cx("x_grid")),
            k.call("x_move", cx("x_grid"), k.f64(0), v("y0")),
            k.call("x_line", cx("x_grid"), k.f64(0), v("y1")),
            k.call("x_move", cx("x_grid"), v("x0"), k.f64(0)),
            k.call("x_line", cx("x_grid"), v("x1"), k.f64(0)),
            k.call("x_stroke", cx("x_grid")),
            k.call("x_alpha", cx("x_grid"), k.f64(1)),
        ),
    )
    # The area's CSS size and the device pixel ratio, as they are now (the observer's callback, and a fit before the
    # first observation).
    k.dep(
        x,
        "cv_measure",
        ["cv"],
        ["cv_mut"],
        "t_void",
        builder.sequence(
            builder.let(
                "win", builder.call(builder.lower(builder.field(builder.use("webidl"), "global")), builder.tuple())
            ),
            k.set(c("dpr"), k.call("h_dpr", v("win"))),
            k.set(c("w"), f64(k.call("h_client_w", c("el")))),
            k.set(c("h"), f64(k.call("h_client_h", c("el")))),
        ),
    )
    k.dep(
        x,
        "cv_begin",
        ["cv"],
        ["cv_mut"],
        "t_void",
        builder.sequence(
            builder.let(
                "win", builder.call(builder.lower(builder.field(builder.use("webidl"), "global")), builder.tuple())
            ),
            k.set(c("dpr"), k.call("h_dpr", v("win"))),
            builder.let("pw", k.trunc(k.ceil(k.mul(c("w"), c("dpr"))))),
            builder.let("ph", k.trunc(k.ceil(k.mul(c("h"), c("dpr"))))),
            k.if_(
                k.or_(k.ne(v("pw"), c("pw")), k.ne(v("ph"), c("ph"))),
                k.set(c("pw"), v("pw")),
                k.set(c("ph"), v("ph")),
                *[
                    builder.sequence(
                        k.call("h_set_w", c(cn), k.m(v("pw"), "wrap", k.lo("t_u32"))),
                        k.call("h_set_h", c(cn), k.m(v("ph"), "wrap", k.lo("t_u32"))),
                    )
                    for cn in ["c_grid", "c_gl", "c_over"]
                ],
                k.call("x_cap", cx("x_over"), *t("t_round")),
                k.call("x_join", cx("x_over"), *t("t_round")),
            ),
            *[
                builder.sequence(
                    k.call("x_reset", cx(ctx)),
                    k.call(
                        "x_clear",
                        cx(ctx),
                        k.f64(0),
                        k.f64(0),
                        f64(c("pw")),
                        f64(c("ph")),
                    ),
                )
                for ctx in ["x_grid", "x_over"]
            ],
            k.call("g_viewport", gl(), builder.number(0), builder.number(0), c("pw"), c("ph")),
            k.call("g_clear_color", gl(), builder.number(0), builder.number(0), builder.number(0), builder.number(0)),
            k.call("g_clear", gl(), K("COLOR_BUFFER_BIT")),
            k.if_(c("grid_on"), k.call("cv_grid_draw", v("cv"))),
            set_world("x_over"),
        ),
    )

    def hex_push(buf, channel):
        """Pushes the channel (0..1) as two hex digits."""
        return U(
            "hex_byte",
            buf,
            k.trunc(k.add(k.mul(M("m_clamp", channel, k.f64(0), k.f64(1)), builder.number(255)), builder.number(0.5))),
        )

    # A colour as CSS text (`#rrggbb` for three channels, `#rrggbbaa` for four) in a byte buffer.
    k.dep(
        x,
        "cv_css",
        ["buf", "r", "g", "b", "a"],
        ["bytes_mut", "t_f64", "t_f64", "t_f64", "t_f64"],
        "t_void",
        builder.sequence(
            k.m(v("buf"), "push", builder.module_builder.as_(builder.number(35), k.lo("t_u8"))),
            hex_push(v("buf"), v("r")),
            hex_push(v("buf"), v("g")),
            hex_push(v("buf"), v("b")),
            k.if_(k.lt(v("a"), k.f64(1)), hex_push(v("buf"), v("a"))),
        ),
    )
    # The vector layer's style for what follows: the colour (stroke and fill), the line width in world units and
    # the blend of the drawing over the layer.
    k.dep(
        x,
        "cv_style",
        ["cv", "color", "width", "blend"],
        ["cv_mut", "rgba_t", "t_f64", "cblend_t"],
        "t_void",
        builder.sequence(
            builder.let("buf", k.call("bytes_new", builder.tuple())),
            k.call(
                "cv_css", v("buf"), *[builder.module_builder.field(v("color"), builder.number(i)) for i in range(4)]
            ),
            k.call(
                "x_stroke_style",
                cx("x_over"),
                *k.sargs(k.bytes_str(v("buf"))),
            ),
            k.call(
                "x_fill_style",
                cx("x_over"),
                *k.sargs(k.bytes_str(v("buf"))),
            ),
            k.call("x_alpha", cx("x_over"), k.f64(1)),
            k.call("x_line_width", cx("x_over"), k.div(v("width"), c("scale"))),
            builder.match_of(
                v("blend"),
                "_",
                None,
                entry("normal", k.call("x_composite", cx("x_over"), *t("t_source_over"))),
                entry(
                    "difference",
                    k.call("x_composite", cx("x_over"), *t("t_difference")),
                ),
            ),
        ),
    )
    k.dep(
        x,
        "cv_rect",
        ["cv", "x0", "y0", "x1", "y1", "fill"],
        ["cv_mut", "t_f64", "t_f64", "t_f64", "t_f64", "t_bool"],
        "t_void",
        builder.sequence(
            k.call("x_begin", cx("x_over")),
            k.call(
                "x_rect",
                cx("x_over"),
                v("x0"),
                v("y0"),
                k.sub(v("x1"), v("x0")),
                k.sub(v("y1"), v("y0")),
            ),
            k.if_else(
                v("fill"),
                k.call("x_fill", cx("x_over"), k.call("opt_bytes_none")),
                k.call("x_stroke", cx("x_over")),
            ),
        ),
    )
    # A polygon over `pts` (x, y pairs; fewer than two points draw nothing), closed.
    k.dep(
        x,
        "cv_polygon",
        ["cv", "pts", "fill"],
        ["cv_mut", "f64s_ref", "t_bool"],
        "t_void",
        builder.sequence(
            builder.let("n", k.div(builder.field(v("pts"), "len"), builder.number(2))),
            k.if_(k.lt(v("n"), builder.number(2)), k.ret()),
            k.call("x_begin", cx("x_over")),
            k.call(
                "x_move",
                cx("x_over"),
                k.m(v("pts"), "at", builder.number(0)),
                k.m(v("pts"), "at", builder.number(1)),
            ),
            k.for_(
                "i",
                k.num(1, "t_usize"),
                v("n"),
                "points",
                k.call(
                    "x_line",
                    cx("x_over"),
                    k.m(v("pts"), "at", k.mul(v("i"), builder.number(2))),
                    k.m(v("pts"), "at", k.add(k.mul(v("i"), builder.number(2)), builder.number(1))),
                ),
            ),
            k.call("x_close", cx("x_over")),
            k.if_else(
                v("fill"),
                k.call("x_fill", cx("x_over"), k.call("opt_bytes_none")),
                k.call("x_stroke", cx("x_over")),
            ),
        ),
    )
    # Text at a world position, in device pixels (unscaled: the transform is reset for it, then restored).
    k.dep(
        x,
        "cv_text",
        ["cv", "x", "y", "text"],
        ["cv_mut", "t_f64", "t_f64", "str_t"],
        "t_void",
        builder.sequence(
            builder.let(
                "px",
                k.add(k.mul(k.sub(v("x"), c("cx")), c("scale")), k.mul(c("w"), builder.number(0.5))),
            ),
            builder.let(
                "py",
                k.add(k.mul(k.sub(v("y"), c("cy")), c("scale")), k.mul(c("h"), builder.number(0.5))),
            ),
            k.call("x_reset", cx("x_over")),
            k.call(
                "x_set_transform",
                cx("x_over"),
                c("dpr"),
                k.f64(0),
                k.f64(0),
                c("dpr"),
                k.f64(0),
                k.f64(0),
            ),
            k.call("x_font", cx("x_over"), *t("t_font")),
            k.call(
                "x_fill_text",
                cx("x_over"),
                *k.sargs(v("text")),
                v("px"),
                v("py"),
                k.call("opt_f64_none"),
            ),
            set_world("x_over"),
        ),
    )
    k.dep(
        x,
        "cv_line",
        ["cv", "x0", "y0", "x1", "y1"],
        ["cv_mut", "t_f64", "t_f64", "t_f64", "t_f64"],
        "t_void",
        builder.sequence(
            k.call("x_begin", cx("x_over")),
            k.call("x_move", cx("x_over"), v("x0"), v("y0")),
            k.call("x_line", cx("x_over"), v("x1"), v("y1")),
            k.call("x_stroke", cx("x_over")),
        ),
    )
    k.dep(
        x,
        "cv_circle",
        ["cv", "x", "y", "r", "fill"],
        ["cv_mut", "t_f64", "t_f64", "t_f64", "t_bool"],
        "t_void",
        builder.sequence(
            k.call("x_begin", cx("x_over")),
            k.call(
                "x_arc",
                cx("x_over"),
                v("x"),
                v("y"),
                v("r"),
                k.f64(0),
                k.f64(6.283185307179586),
                k.call("opt_bool_none"),
            ),
            k.if_else(
                v("fill"),
                k.call("x_fill", cx("x_over"), k.call("opt_bytes_none")),
                k.call("x_stroke", cx("x_over")),
            ),
        ),
    )
    # A path: `cv_move` starts it at a point, `cv_line_to` extends it, `cv_stroke` strokes it.
    k.dep(
        x,
        "cv_move",
        ["cv", "x", "y"],
        ["cv_mut", "t_f64", "t_f64"],
        "t_void",
        builder.sequence(
            k.call("x_begin", cx("x_over")),
            k.call("x_move", cx("x_over"), v("x"), v("y")),
        ),
    )
    k.dep(
        x,
        "cv_line_to",
        ["cv", "x", "y"],
        ["cv_mut", "t_f64", "t_f64"],
        "t_void",
        k.call("x_line", cx("x_over"), v("x"), v("y")),
    )
    k.dep(x, "cv_stroke", ["cv"], ["cv_mut"], "t_void", k.call("x_stroke", cx("x_over")))
    k.dep(
        x,
        "cv_tex_new",
        ["cv"],
        ["cv_mut"],
        "tex_t",
        builder.sequence(
            builder.let("tex", k.call("g_create_tex", gl())),
            k.call("g_bind_tex", gl(), K("TEXTURE_2D"), k.call("tex_some", v("tex"))),
            k.call(
                "g_tex_param",
                gl(),
                K("TEXTURE_2D"),
                K("TEXTURE_MIN_FILTER"),
                K("LINEAR_MIPMAP_LINEAR"),
            ),
            k.call(
                "g_tex_param",
                gl(),
                K("TEXTURE_2D"),
                K("TEXTURE_MAG_FILTER"),
                K("LINEAR"),
            ),
            k.call(
                "g_tex_param",
                gl(),
                K("TEXTURE_2D"),
                K("TEXTURE_WRAP_S"),
                K("CLAMP_TO_EDGE"),
            ),
            k.call(
                "g_tex_param",
                gl(),
                K("TEXTURE_2D"),
                K("TEXTURE_WRAP_T"),
                K("CLAMP_TO_EDGE"),
            ),
            builder.return_(k.m(v("tex"), "move", builder.tuple())),
        ),
    )

    def px_checked():
        """Statements binding `n` to the byte length (a `usize`) of `w` by `h` RGBA8 pixels (GL's i32 dimensions: a
        negative one traps, the rest `wrap` losslessly); `px` holding another traps (the GL call reads exactly `n`
        bytes from it)."""
        return [
            k.if_(k.or_(k.lt(v("w"), builder.number(0)), k.lt(v("h"), builder.number(0))), trap(builder)),
            builder.let("n", k.mul(k.mul(k.wrap(v("w"), "t_usize"), k.wrap(v("h"), "t_usize")), builder.number(4))),
            k.if_(k.ne(builder.field(v("px"), "len"), v("n")), trap(builder)),
        ]

    k.dep(
        x,
        "cv_tex_set",
        ["cv", "tex", "w", "h", "px"],
        ["cv_mut", "tex_ref", "t_i32", "t_i32", "bytes_ref"],
        "t_void",
        builder.sequence(
            *px_checked(),
            k.call("g_bind_tex", gl(), K("TEXTURE_2D"), k.call("tex_some", v("tex"))),
            k.call(
                "g_tex_image",
                gl(),
                K("TEXTURE_2D"),
                builder.number(0),
                K("RGBA"),
                v("w"),
                v("h"),
                builder.number(0),
                K("RGBA"),
                K("UNSIGNED_BYTE"),
                k.call(
                    "opt_bytes_some",
                    builder.tuple(builder.field(k.bytes_str(v("px")), "data"), v("n")),
                ),
            ),
            k.call("g_mipmap", gl(), K("TEXTURE_2D")),
        ),
    )

    # A rectangle of a texture's pixels replaced (RGBA8 rows, `w` wide), at (x, y) of a texture `cv_tex_set` filled.
    k.dep(
        x,
        "cv_tex_sub",
        ["cv", "tex", "x", "y", "w", "h", "px"],
        ["cv_mut", "tex_ref", "t_i32", "t_i32", "t_i32", "t_i32", "bytes_ref"],
        "t_void",
        builder.sequence(
            *px_checked(),
            k.call("g_bind_tex", gl(), K("TEXTURE_2D"), k.call("tex_some", v("tex"))),
            k.call(
                "g_tex_sub",
                gl(),
                K("TEXTURE_2D"),
                builder.number(0),
                v("x"),
                v("y"),
                v("w"),
                v("h"),
                K("RGBA"),
                K("UNSIGNED_BYTE"),
                k.call(
                    "opt_bytes_some",
                    builder.tuple(builder.field(k.bytes_str(v("px")), "data"), v("n")),
                ),
            ),
            k.call("g_mipmap", gl(), K("TEXTURE_2D")),
        ),
    )

    def clip_x(wx):
        return k.sub(k.mul(k.div(sx(wx), c("w")), builder.number(2)), builder.number(1))

    def clip_y(wy):
        return k.sub(builder.number(1), k.mul(k.div(sy(wy), c("h")), builder.number(2)))

    def f32(val):
        return k.m(val, "to_float", k.lo("t_f32"))

    k.dep(
        x,
        "cv_image",
        ["cv", "tex", "x0", "y0", "x1", "y1", "alpha"],
        ["cv_mut", "tex_ref", "t_f64", "t_f64", "t_f64", "t_f64", "t_f64"],
        "t_void",
        builder.sequence(
            k.call("g_bind_tex", gl(), K("TEXTURE_2D"), k.call("tex_some", v("tex"))),
            k.call(
                "g_uniform4f",
                gl(),
                k.call("uloc_some", c("u_rect")),
                f32(clip_x(v("x0"))),
                f32(clip_y(v("y0"))),
                f32(clip_x(v("x1"))),
                f32(clip_y(v("y1"))),
            ),
            k.call("g_uniform1f", gl(), k.call("uloc_some", c("u_alpha")), f32(v("alpha"))),
            k.call("g_draw", gl(), K("TRIANGLE_STRIP"), builder.number(0), builder.number(4)),
        ),
    )

    # The pointer record of the event `ev` as a `kind` event: the child's view of it (world and device positions,
    # button, stylus channels, time, modifiers).
    def given(val):
        """A double attribute `val` the DOM gave as an option: none when it is NaN (an attribute the device or the
        browser does not have). A valued block: the attribute is read once, then the option is the block's return.
        """
        return tm.body(
            builder,
            builder.let("raw", val),
            tm.return_method(
                builder,
                k.if_else(
                    k.ne(v("raw"), v("raw")),
                    k.call("opt_f64_none", builder.tuple()),
                    k.call("opt_f64_some", v("raw")),
                ),
            ),
        )

    def pointer_record(me, pe):
        """The pointer record of the event `me` (a `MouseEvent` borrow) as a `kind` event, its pen readings from `pe`
        (a `PointerEvent` borrow of the same event; None: a mouse event has none)."""

        def pen(f):
            return f(pe) if pe is not None else k.call("opt_f64_none", builder.tuple())

        return builder.return_(
            builder.module_builder.as_(
                builder.record(
                    entry("kind", v("kind")),
                    entry("x", wx_of(v("ox"))),
                    entry("y", wy_of(v("oy"))),
                    entry("px", v("ox")),
                    entry("py", v("oy")),
                    entry("button", builder.module_builder.as_(k.call("h_button", me), k.lo("t_i32"))),
                    entry("pressure", pen(lambda pe: given(f64(k.call("h_pressure", pe))))),
                    entry("tilt_x", pen(lambda pe: k.call("opt_f64_some", k.to_f64(k.call("h_tilt_x", pe))))),
                    entry("tilt_y", pen(lambda pe: k.call("opt_f64_some", k.to_f64(k.call("h_tilt_y", pe))))),
                    entry("twist", pen(lambda pe: k.call("opt_f64_some", k.to_f64(k.call("h_twist", pe))))),
                    entry("tangential", pen(lambda pe: given(f64(k.call("h_tangential", pe))))),
                    entry("altitude", pen(lambda pe: given(k.call("h_altitude", pe)))),
                    entry("azimuth", pen(lambda pe: given(k.call("h_azimuth", pe)))),
                    entry("width", pen(lambda pe: given(k.call("h_width", pe)))),
                    entry("height", pen(lambda pe: given(k.call("h_height", pe)))),
                    entry("time", k.call("h_time", me)),
                    entry("shift", k.call("h_shift", me)),
                    entry("ctrl", k.call("h_ctrl", me)),
                    entry("alt", k.call("h_alt", me)),
                ),
                k.lo("pointer_t"),
            )
        )

    # a pointer event's record (`cv_event`) and a mouse event's (`cv_event_mouse`, a double click: no pen readings)
    for name, ref, pen_of in [("cv_event", "pev_ref", v("ev")), ("cv_event_mouse", "mouse_ref", None)]:
        k.dep(
            x,
            name,
            ["cv", "ev", "kind"],
            ["cv_ref", ref, "pkind_t"],
            "pointer_t",
            builder.sequence(
                builder.let("ox", k.call("h_offset_x", v("ev"))),
                builder.let("oy", k.call("h_offset_y", v("ev"))),
                pointer_record(v("ev"), pen_of),
            ),
        )
    # The visible world rectangle.
    k.dep(
        x,
        "cv_view",
        ["cv"],
        ["cv_ref"],
        "rect_t",
        builder.return_(
            k.make(
                "rect_t",
                x0=wx_of(k.f64(0)),
                y0=wy_of(k.f64(0)),
                x1=wx_of(c("w")),
                y1=wy_of(c("h")),
            )
        ),
    )
    k.dep(
        x,
        "cv_pointer",
        ["cv", "ev", "kind"],
        ["cv_mut", "pev_ref", "pkind_t"],
        "t_bool",
        builder.sequence(
            builder.let("px", f64(k.call("h_client_x", v("ev")))),
            builder.let("py", f64(k.call("h_client_y", v("ev")))),
            k.if_(
                k.eq(v("kind"), constant(builder, k, "pkind", "down")),
                builder.let("button", builder.module_builder.as_(k.call("h_button", v("ev")), k.lo("t_i32"))),
                k.if_(
                    k.and_(k.ne(v("button"), builder.number(1)), k.ne(v("button"), builder.number(2))),
                    k.ret(k.b(False)),
                ),
                k.set(c("panning"), k.b(True)),
                k.set(c("pan_x"), v("px")),
                k.set(c("pan_y"), v("py")),
                k.call("h_capture", c("c_over"), k.call("h_pointer_id", v("ev"))),
                U("prevent", v("ev")),
                k.ret(k.b(True)),
            ),
            k.if_(k.not_(c("panning")), k.ret(k.b(False))),
            # a cancelled pointer ends the pan where it is (the event's position means nothing)
            k.if_(
                k.eq(v("kind"), constant(builder, k, "pkind", "cancel")),
                k.set(c("panning"), k.b(False)),
                k.ret(k.b(True)),
            ),
            k.set(c("cx"), k.sub(c("cx"), k.div(k.sub(v("px"), c("pan_x")), c("scale")))),
            k.set(c("cy"), k.sub(c("cy"), k.div(k.sub(v("py"), c("pan_y")), c("scale")))),
            k.set(c("pan_x"), v("px")),
            k.set(c("pan_y"), v("py")),
            k.if_(
                k.eq(v("kind"), constant(builder, k, "pkind", "up")),
                k.set(c("panning"), k.b(False)),
            ),
            builder.return_(k.b(True)),
        ),
    )
    k.dep(
        x,
        "cv_wheel",
        ["cv", "ev"],
        ["cv_mut", "wheel_ref"],
        "t_void",
        builder.sequence(
            U("prevent", v("ev")),
            builder.let("dy", k.call("h_delta_y", v("ev"))),
            # lines and pages as about 16 and 400 pixels
            builder.let("mode", k.m(k.call("h_delta_mode", v("ev")), "wrap", k.lo("t_i32"))),
            k.if_(
                k.eq(v("mode"), builder.number(1)),
                builder.module_builder.set(v("dy"), k.mul(v("dy"), builder.number(16))),
            ),
            k.if_(
                k.eq(v("mode"), builder.number(2)),
                builder.module_builder.set(v("dy"), k.mul(v("dy"), builder.number(400))),
            ),
            builder.let("ox", k.call("h_offset_x", v("ev"))),
            builder.let("oy", k.call("h_offset_y", v("ev"))),
            builder.let("wx", wx_of(v("ox"))),
            builder.let("wy", wy_of(v("oy"))),
            builder.let("f", M("m_exp", k.mul(v("dy"), builder.number(-0.0015)))),
            k.set(
                c("scale"),
                M("m_clamp", k.mul(c("scale"), v("f")), k.f64(0.01), k.f64(10000)),
            ),
            k.set(
                c("cx"),
                k.sub(v("wx"), k.div(k.sub(v("ox"), k.mul(c("w"), builder.number(0.5))), c("scale"))),
            ),
            k.set(
                c("cy"),
                k.sub(v("wy"), k.div(k.sub(v("oy"), k.mul(c("h"), builder.number(0.5))), c("scale"))),
            ),
        ),
    )
    k.dep(
        x,
        "cv_recenter",
        ["cv"],
        ["cv_mut"],
        "t_void",
        builder.sequence(
            k.set(c("cx"), k.f64(0)),
            k.set(c("cy"), k.f64(0)),
            k.set(c("scale"), c("unit_px")),
        ),
    )
    k.dep(
        x,
        "cv_fit",
        ["cv", "rect"],
        ["cv_mut", "rect_opt_t"],
        "t_void",
        builder.sequence(
            builder.let("x0", k.f64(0)),
            builder.let("y0", k.f64(0)),
            builder.let("x1", k.f64(0)),
            builder.let("y1", k.f64(0)),
            builder.match_of(
                v("rect"),
                "r",
                None,
                entry(
                    "some",
                    builder.sequence(
                        *[builder.module_builder.set(v(n), builder.field(v("r"), n)) for n in editor_types.RECT_FIELDS]
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            k.if_(
                k.or_(k.le(v("x1"), v("x0")), k.le(v("y1"), v("y0"))),
                k.call("cv_recenter", v("cv")),
                k.ret(),
            ),
            k.call("cv_measure", v("cv")),
            k.set(c("cx"), k.mul(k.add(v("x0"), v("x1")), builder.number(0.5))),
            k.set(c("cy"), k.mul(k.add(v("y0"), v("y1")), builder.number(0.5))),
            k.set(
                c("scale"),
                k.mul(
                    k.fmin(
                        k.div(c("w"), k.sub(v("x1"), v("x0"))),
                        k.div(c("h"), k.sub(v("y1"), v("y0"))),
                    ),
                    builder.number(0.9),
                ),
            ),
        ),
    )
    k.dep(
        x,
        "cv_grid",
        ["cv"],
        ["cv_mut"],
        "t_void",
        k.set(c("grid_on"), k.not_(c("grid_on"))),
    )
    # The canvas's closures (editor-ui's `ev_cb`), each owning a share of its state (the pointer ones a share of the
    # child too): the toolbar's change its view; the listeners' pan (`cv_pointer`, else the child gets the event),
    # zoom, suppress the context menu and pass double clicks on. Each holds the state's writer for its own work only:
    # the child is called with it released. The event is released after.
    cap = builder.field(builder.use("self"), "cv")

    def with_cv(*stmts):
        """`stmts` with `cv` the state's record (its writer held until they end)."""
        return builder.sequence(*component.guarded(builder, k, "cv", cap, "cv"), *stmts)

    def pointer_of(ev, kind, panned=None, record="cv_event"):
        """Statements leaving the block `__ph` with none when the canvas takes the event for its own pan (`panned` the
        kind it checks, when given), and the option of the pointer record of the event `ev` as a `kind` event
        (`record`: `cv_event` of a pointer event, `cv_event_mouse` of a mouse event); both over the state's record
        `cv` (its guard held by the caller)."""
        stmts = []
        if panned is not None:
            stmts.append(
                k.if_(
                    k.call("cv_pointer", v("cv"), builder.use("arg"), constant(builder, k, "pkind", panned)),
                    builder.module_builder.return_to("__ph", k.call("opt_ptr_none")),
                )
            )
        return stmts, k.call("opt_ptr_some", k.call(record, v("cv"), ev, constant(builder, k, "pkind", kind)))

    def to_child(method, opt):
        """The child's `method` with the pointer record `opt` holds (nothing for none), the child's writer held."""
        return builder.match_of(
            opt,
            "__p",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.let(
                        "__cg",
                        k.call(
                            "chd_wguard",
                            builder.call(
                                builder.field(builder.field(builder.use("self"), "chd"), "get"), builder.tuple()
                            ),
                        ),
                    ),
                    builder.call(
                        builder.field(builder.call(builder.field(v("__cg"), "get"), builder.tuple()), method), v("__p")
                    ),
                ),
            ),
            entry("none", builder.sequence()),
        )

    def phased(method, kind, panned=None, before=(), record="cv_event"):
        """The pointer record computed under the state's guard (`before` statements there first), then the child's
        `method` with the state released."""
        stmts, value = pointer_of(builder.use("arg"), kind, panned, record)
        return builder.sequence(
            builder.let(
                "__pr",
                builder.module_builder.labeled(
                    "__ph",
                    builder.sequence(
                        *component.guarded(builder, k, "cv", cap, "cv"),
                        *stmts,
                        *before,
                        builder.module_builder.return_to("__ph", value),
                    ),
                ),
            ),
            to_child(method, v("__pr")),
        )

    def coalesced():
        """The child's `move` once per coalesced event of the move `arg` (the event itself when it carries none),
        unless the canvas took the move for its pan."""

        def one(ev):
            _, value = pointer_of(ev, "move")
            return builder.sequence(
                builder.let(
                    "__pr",
                    builder.module_builder.labeled(
                        "__ph",
                        builder.sequence(
                            *component.guarded(builder, k, "cv", cap, "cv"),
                            builder.module_builder.return_to("__ph", value),
                        ),
                    ),
                ),
                to_child("move", v("__pr")),
            )

        return builder.sequence(
            builder.let(
                "__panned",
                builder.module_builder.labeled(
                    "__pp",
                    builder.sequence(
                        *component.guarded(builder, k, "cv", cap, "cv"),
                        builder.module_builder.return_to(
                            "__pp",
                            k.call("cv_pointer", v("cv"), builder.use("arg"), constant(builder, k, "pkind", "move")),
                        ),
                    ),
                ),
            ),
            k.if_(
                k.not_(v("__panned")),
                builder.let("seq", k.call("h_coalesced", builder.use("arg"))),
                # the hooks' u32 count and index are wasm32's `usize`
                builder.let("n", k.call("h_seq_len", v("seq"))),
                k.if_else(
                    k.eq(v("n"), builder.number(0)),
                    one(builder.use("arg")),
                    k.for_(
                        "i",
                        k.num(0, "t_usize"),
                        v("n"),
                        "coalesced",
                        builder.let("one", k.call("h_seq_get", v("seq"), v("i"))),
                        # a sequence's element is any handle: borrowed as the PointerEvent the spec's
                        # `getCoalescedEvents` yields (none traps)
                        builder.match_of(
                            k.call("h_ref_pev", v("one")),
                            "one_ev",
                            None,
                            entry("some", one(v("one_ev"))),
                            entry("none", trap(builder)),
                        ),
                    ),
                ),
            ),
        )

    # (closure, body, whether it shares the child); the callable is the closure's event's (`CLOSURE_CALLABLES`: a
    # pointer event's, a double click's mouse event, a wheel event; a toolbar button's click an `Event`)
    closures = [
        ("recenter_make", with_cv(k.call("cv_recenter", v("cv"))), False),
        ("grid_make", with_cv(k.call("cv_grid", v("cv"))), False),
        # a press the child gets captures the pointer, so its moves and release reach the child too
        (
            "down_make",
            phased(
                "down",
                "down",
                "down",
                [k.call("h_capture", builder.field(v("cv"), "c_over"), k.call("h_pointer_id", builder.use("arg")))],
            ),
            True,
        ),
        ("move_make", coalesced(), True),
        ("up_make", phased("up", "up", "up"), True),
        # a cancelled pointer (the browser took it: a gesture, a lost capture) ends what it was doing, as a release
        ("cancel_make", phased("up", "up", "cancel"), True),
        ("dblclick_make", phased("dblclick", "down", record="cv_event_mouse"), True),
        ("wheel_make", with_cv(k.call("cv_wheel", v("cv"), builder.use("arg"))), False),
        ("ctxmenu_make", U("prevent", builder.use("arg")), False),
    ]
    POINTER = {name for name, _, child in closures if child}
    for name, body_, child in closures:
        capture = [entry("cv", builder.use("cv_t"))] + ([entry("chd", builder.use("chd_t"))] if child else [])
        x.append(
            builder.let(
                name,
                builder.field(
                    builder.call(
                        builder.field(builder.use("closure"), "new"),
                        builder.record(
                            entry("callable", builder.use(CLOSURE_CALLABLES[name])),
                            entry("capture", builder.record(*capture)),
                            entry("body", builder.stage(body_)),
                        ),
                    ),
                    "make",
                ),
            )
        )

    # The observer's callback: the area's size followed and a frame asked for (its arguments, two handles, are
    # released unused).
    x.append(
        builder.let(
            "resize_make",
            builder.field(
                builder.call(
                    builder.field(builder.use("closure"), "new"),
                    builder.record(
                        entry("callable", builder.use("ro_cb_t")),
                        entry("capture", builder.record(entry("cv", builder.use("cv_t")))),
                        entry(
                            "body",
                            builder.stage(builder.sequence(with_cv(k.call("cv_measure", v("cv"))), U("invalidate"))),
                        ),
                    ),
                ),
                "make",
            ),
        )
    )

    def closure(name):
        """An owned closure owning a share of the canvas's state (and of its child, for a pointer closure)."""
        captures = [entry("cv", share())]
        if name in POINTER:
            captures.append(entry("chd", component.share(builder, k, "chd", v("chd_o"))))
        return component.closure(builder, k, name, builder.record(*captures))

    k.dep(
        x,
        "cv_new",
        ["parent", "fit", "child", "opts"],
        ["node_ref", "ev_cb_t", "cv_child_t", "cv_opts_t"],
        "cvc_t",
        builder.sequence(
            U("style", v("parent"), ts("t_css")),
            builder.let("el", U("el", v("parent"), ts("t_div"), ts("c_canvas"))),
            # the background as an inline style
            builder.sequence(
                builder.let("css", k.call("bytes_new", builder.tuple())),
                *[
                    k.m(v("css"), "push", builder.module_builder.as_(builder.number(b), k.lo("t_u8")))
                    for b in b"background: "
                ],
                k.call(
                    "cv_css",
                    v("css"),
                    *[
                        builder.module_builder.field(builder.field(v("opts"), "background"), builder.number(i))
                        for i in range(4)
                    ],
                ),
                k.call(
                    "h_set_attr",
                    v("el"),
                    *t("t_style"),
                    *k.sargs(k.bytes_str(v("css"))),
                ),
            ),
            *[builder.let(cn, k.call("cv_canvas", v("el"))) for cn in ["c_grid", "c_gl", "c_over"]],
            # the grid and vector layers blend over the picture as the options say
            builder.match_of(
                builder.field(v("opts"), "blend"),
                "_",
                None,
                entry("normal", builder.sequence()),
                entry(
                    "difference",
                    builder.sequence(
                        *[k.call("h_set_attr", v(cn), *t("t_style"), *t("t_blend_css")) for cn in ["c_grid", "c_over"]]
                    ),
                ),
            ),
            builder.let("bar", U("el", v("el"), ts("t_div"), ts("c_toolbar"))),
            builder.let("x_grid", context(v("c_grid"), "t_2d", "cv_ctx2d")),
            builder.let("x_over", context(v("c_over"), "t_2d", "cv_ctx2d")),
            builder.let("gl", context(v("c_gl"), "t_webgl2", "cv_gl")),
            k.call("x_cap", v("x_over"), *t("t_round")),
            k.call("x_join", v("x_over"), *t("t_round")),
            # The tile program.
            builder.let("prog", k.call("g_create_program", v("gl"))),
            *shader(v("gl"), v("prog"), "VERTEX_SHADER", "c_vs_text"),
            *shader(v("gl"), v("prog"), "FRAGMENT_SHADER", "c_fs_text"),
            k.call("g_link", v("gl"), v("prog")),
            k.call("g_use", v("gl"), k.call("prog_some", v("prog"))),
            builder.let("u_rect", k.call("cv_uloc", v("gl"), v("prog"), *t("t_u_rect"))),
            builder.let("u_alpha", k.call("cv_uloc", v("gl"), v("prog"), *t("t_u_alpha"))),
            # the sampler reads texture unit 0, where `cv_image` binds the texture
            builder.let("u_tex", k.call("cv_uloc", v("gl"), v("prog"), *t("t_u_tex"))),
            k.call("g_uniform1i", v("gl"), k.call("uloc_some", v("u_tex")), k.i32(0)),
            k.call("g_enable", v("gl"), K("BLEND")),
            k.call("g_blend", v("gl"), K("ONE"), K("ONE_MINUS_SRC_ALPHA")),
            builder.let("chd_o", component.shared_value(builder, k, "chd", k.m(v("child"), "move", builder.tuple()))),
            builder.let(
                "cv_o",
                component.shared_new(
                    builder,
                    k,
                    "cv",
                    [
                        *[(f, k.m(v(f), "move", builder.tuple())) for f, _ in MADE_FIELDS],
                        ("grid_on", k.b(True)),
                        ("panning", k.b(False)),
                        ("pw", k.i32(0)),
                        ("ph", k.i32(0)),
                        ("w", k.f64(0)),
                        ("h", k.f64(0)),
                        ("dpr", k.f64(1)),
                        ("cx", k.f64(0)),
                        ("cy", k.f64(0)),
                        ("scale", k.div(builder.number(1), builder.field(v("opts"), "units"))),
                        ("pan_x", k.f64(0)),
                        ("pan_y", k.f64(0)),
                        ("unit_px", k.div(builder.number(1), builder.field(v("opts"), "units"))),
                    ],
                ),
            ),
            # the listeners and the toolbar's buttons over closures sharing the state (the area and the element
            # reached under the state's guard, released before the record is made)
            builder.let("listeners", k.call("listeners_new", builder.tuple())),
            builder.sequence(
                *component.guarded(builder, k, "cv", v("cv_o"), "cv"),
                *[
                    k.m(
                        v("listeners"),
                        "push",
                        U("listen_" + LISTENED[ev], c("c_over"), closure(ev + "_make")),
                    )
                    for ev in LISTENED
                ],
            ),
            # the resize observer on the area, owned with its callback (disconnected when the canvas drops)
            builder.let("rcb", builder.call(k.lo("resize_make"), builder.record(entry("cv", share())))),
            builder.let(
                "rfn", k.call("h_ro_cb", k.lib("closure", "callback_of", k.m(v("rcb"), "move", builder.tuple())))
            ),
            builder.let("ro", k.call("h_ro_new", v("rfn"))),
            builder.sequence(
                *component.guarded(builder, k, "cv", v("cv_o"), "cv"),
                k.call("h_ro_observe", v("ro"), c("el"), k.call("any_none")),
            ),
            builder.let(
                "rrec",
                k.call(
                    "rorec_new",
                    builder.record(
                        entry("ro", k.m(v("ro"), "move", builder.tuple())),
                        entry("fn", k.m(v("rfn"), "move", builder.tuple())),
                    ),
                ),
            ),
            # the toolbar's buttons (`fit` is the editor's callable, taken owned), then the component record once
            builder.let(
                "recenter_b",
                U("button", v("bar"), ts("t_recenter"), closure("recenter_make")),
            ),
            builder.let(
                "fit_b",
                U("button", v("bar"), ts("t_fit"), k.m(v("fit"), "move", builder.tuple())),
            ),
            builder.let("grid_b", U("button", v("bar"), ts("t_grid"), closure("grid_make"))),
            builder.return_(
                k.call(
                    "cvc_make",
                    builder.record(
                        entry("listeners", k.m(v("listeners"), "move", builder.tuple())),
                        *[entry(c, k.m(v(c + "_b"), "move", builder.tuple())) for c in ["recenter", "fit", "grid"]],
                        entry("resize", k.m(v("rrec"), "move", builder.tuple())),
                        entry("state", k.m(v("cv_o"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    k.finish(x)
    return library(builder, x, TYPE_EXPORTS, EXPORTS)
