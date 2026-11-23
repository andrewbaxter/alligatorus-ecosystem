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
from .component import constant, record, trap, import_names
from . import component, editor_mem, editor_types, editor_ui
from ..numeric import math_llvm
from ..llvm.kit import library

FILE = "editor-canvas.atz"
SHADERS_FILE = "editor-canvas-shaders.atz"

# The default options: a neutral grey, millimetres (a CSS pixel is 1/96 inch), the layers blended by difference.
MILLIMETERS_PER_PIXEL = 25.4 / 96
GREY = 200 / 255


def default_options(builder, kit, options_type):
    """The canvas's default options as a literal of `opts_t` (the `cv_opts_t` type, lowered), in a staged body."""
    return builder.module_builder.as_(
        builder.record(
            builder.entry(
                "background",
                builder.module_builder.as_(
                    builder.tuple(builder.number(GREY), builder.number(GREY), builder.number(GREY), builder.number(1)),
                    kit.lo("rgba_t"),
                ),
            ),
            builder.entry("units", builder.number(MILLIMETERS_PER_PIXEL)),
            builder.entry("blend", builder.call(kit.lo("cblend_difference"), builder.tuple())),
        ),
        options_type,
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

CONSTANTS = [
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
    kit = component.StateKit(builder, "cv", [name for name in EXPORTS if name != "cv_new"])
    # Level one: the handle types, the editor-ui types, the WebGL constants.
    statements = []
    kit.bind(statements)
    statements.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    statements.append(builder.let("webidl", builder.import_local("webidl", "webidl-llvm.atz")))
    statements.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    statements.append(builder.let("ui", builder.import_local("ui", editor_ui.FILE)))
    for type_name in UI_TYPES:
        statements.append(builder.let(type_name, builder.field(builder.use("ui"), type_name)))
    # the pointer event kinds
    statements.append(builder.let("types", builder.import_local("types", editor_types.FILE)))
    import_names(
        builder,
        statements,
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
    statements.append(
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
    statements.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    for name, element in VEC_TYPES:
        statements.append(
            builder.let(name + "_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use(element)))
        )
        for part in ["t", "new", "ref", "mut"]:
            statements.append(
                builder.let(name + "_" + part, builder.field(builder.use(name + "_r"), "type" if part == "t" else part))
            )
    # the child interface
    statements.append(builder.let("iface", builder.import_local("iface", iface_lib.FILE)))
    statements.append(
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
                                    method,
                                    builder.record(
                                        entry("arg", builder.use("pointer_t")),
                                        entry("ret", builder.use("t_void")),
                                        entry("self", builder.string("mut")),
                                    ),
                                )
                                for method in CHILD_METHODS
                            ]
                        ),
                    )
                ),
            ),
        )
    )
    for part in ["t", "ref", "mut"]:
        statements.append(
            builder.let("cv_child_" + part, builder.field(builder.use("cv_child_r"), part if part != "t" else "type"))
        )
    for prefix, interface in HANDLES:
        statements.append(
            builder.let(
                "h_" + prefix,
                (
                    builder.call(builder.field(builder.use("webidl"), "handle_any"), builder.tuple())
                    if interface is None
                    else builder.call(builder.field(builder.use("webidl"), "handle"), builder.string(interface))
                ),
            )
        )
        for part in editor_ui.HANDLE_FIELDS:
            statements.append(
                builder.let(
                    prefix + "_" + part, builder.field(builder.use("h_" + prefix), "type" if part == "t" else part)
                )
            )
    editor_ui.hook_options(builder, statements)
    # the resize callback's argument: the observer's entries and the observer (owned handles, released unused)
    statements.append(builder.let("ro_args_t", kit.tuple_t(["any_t", "ro_t"])))
    for state_field in CONSTANTS:
        statements.append(
            builder.let(
                "k_" + state_field,
                builder.call(
                    builder.field(builder.use("webidl"), "const"),
                    builder.record(
                        entry("iface", builder.string("WebGL2RenderingContext")),
                        entry("member", builder.string(state_field)),
                    ),
                ),
            )
        )

    # The resize callback's callable (closure-llvm.atz) over the argument tuple.
    statements.append(builder.let("closure", builder.import_local("closure", closure_lib.FILE)))
    statements.append(
        builder.let(
            "ro_cb_r",
            builder.call(
                builder.field(builder.use("closure"), "callable"),
                builder.record(entry("arg", builder.use("ro_args_t")), entry("ret", builder.use("t_void"))),
            ),
        )
    )
    for part in ["t", "ref", "mut"]:
        statements.append(
            builder.let("ro_cb_" + part, builder.field(builder.use("ro_cb_r"), part if part != "t" else "type"))
        )

    # The resize observer's record (the observer and its callback's function, which owns the closure) and the
    # dependency disconnecting the observer, which the record's destroy runs before releasing them.
    statements.append(builder.let("record", builder.import_local("record", component.RECORD_FILE)))
    statements.append(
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
    statements.append(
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
    statements.append(
        builder.let("rorec_r", builder.call(builder.field(builder.use("record"), "over"), builder.use("rorec_s")))
    )
    statements.append(builder.let("rorec_raw", builder.field(builder.use("rorec_r"), "raw")))
    kit.dep(
        statements,
        "ro_stop",
        ["r"],
        ["rorec_raw"],
        "t_void",
        builder.sequence(
            builder.call(builder.lower(builder.use("h_ro_disconnect")), builder.field(builder.use("r"), "ro"))
        ),
    )

    # The owned resize record type over the struct and the dependency.
    statements.append(
        builder.let(
            "resize_r",
            builder.call(
                builder.field(builder.use("record"), "owning"),
                builder.record(entry("struct", builder.use("rorec_s")), entry("drop", builder.use("ro_stop"))),
            ),
        )
    )
    statements.append(builder.let("resize_t", builder.field(builder.use("resize_r"), "type")))
    statements.append(builder.let("rorec_new", builder.field(builder.use("resize_r"), "new")))

    # The record, the hooks and the dependencies.
    # an extent: a world rectangle, or none
    statements.append(
        builder.let(
            "rect_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(field, builder.use("t_f64")) for field in editor_types.RECTANGLE_FIELDS]),
            ),
        )
    )
    statements.append(
        builder.let("rect_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("rect_t")))
    )
    for part in ["t", "some", "none"]:
        statements.append(
            builder.let("rect_opt_" + part, builder.field(builder.use("rect_opt_r"), "type" if part == "t" else part))
        )
    statements.append(builder.let("math", builder.import_local("math", math_llvm.FILE)))
    for bind, kind, interface, member in HOOKS:
        statements.append(
            builder.let(
                bind,
                builder.call(
                    builder.field(builder.use("webidl"), kind),
                    builder.record(entry("iface", builder.string(interface)), entry("member", builder.string(member))),
                ),
            )
        )
    for name, text in TEXTS.items():
        kit.text(statements, name, text)
    statements.append(builder.let("shaders", builder.import_local("shaders", SHADERS_FILE)))
    for name in ["vs_text", "fs_text"]:
        statements.append(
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
    statements.append(builder.let("shared", builder.import_local("shared", "shared-llvm.atz")))
    statements.append(builder.let("cell", builder.import_local("cell", "cell-llvm.atz")))
    statements.append(builder.let("mem", builder.import_local("mem", editor_mem.FILE)))
    component.shared_record(builder, statements, "cv", FIELDS)
    # the child, shared apart from the state: a pointer closure computes the pointer record under the state's guard,
    # then calls the child with the state released (the child reaches the canvas again)
    component.shared_cell(builder, statements, "chd", "cv_child_t")
    statements.append(
        builder.let("opt_ptr_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("pointer_t")))
    )
    for option_part, option_field in [("t", "type"), ("some", "some"), ("none", "none")]:
        statements.append(builder.let("opt_ptr_" + option_part, builder.field(builder.use("opt_ptr_r"), option_field)))
    record(builder, statements, "cvc", COMPONENT_FIELDS)
    use = builder.use

    def math_call(function, *arguments):
        return kit.lib("math", function, *arguments)

    def ui_call(function, *arguments):
        return kit.lib("ui", function, *arguments)

    def share():
        """Another owner of the canvas's state, for a closure it registers (cv_new)."""
        return component.share(builder, kit, "cv", use("cv_o"))

    def state_field(name):
        return builder.field(use("cv"), name)

    def text_string(name):
        return kit.sconst(name)

    def text_arguments(name):
        return kit.sargs(text_string(name))

    def webgl_constant(constant_name):
        return kit.lo("k_" + constant_name)

    def gl():
        return state_field("gl")

    def state_context(name):
        return state_field(name)

    def f64(value):
        return builder.module_builder.as_(value, kit.lo("t_f64"))

    def return_payload(option):
        """Returns the payload of the option `opt`, a downcast that holds here (none traps)."""
        return builder.match_of(
            option,
            "c",
            None,
            entry("some", kit.ret(kit.m(use("c"), "move", builder.tuple()))),
            entry("none", trap(builder)),
        )

    # a canvas element (`createElement` yields an `Element`: the canvas is its cast)
    kit.dep(
        statements,
        "cv_canvas",
        ["parent"],
        ["node_ref"],
        "canvas_t",
        builder.sequence(
            builder.let("el", ui_call("el", use("parent"), text_string("t_canvas"), kit.sconst("t_empty"))),
            return_payload(kit.call("h_as_canvas", use("el"))),
        ),
    )

    # The nullable results the canvas needs are never null here (a fresh canvas gives its contexts, a live WebGL
    # context its shaders and uniform locations): a missing one traps.
    kit.dep(
        statements,
        "cv_context",
        ["canvas", "kind", "len"],
        ["canvas_ref", "t_pu8", "t_usize"],
        "any_t",
        builder.match_of(
            kit.call("h_context", use("canvas"), use("kind"), use("len"), kit.call("any_none")),
            "c",
            None,
            entry("some", kit.ret(kit.m(use("c"), "move", builder.tuple()))),
            entry("none", trap(builder)),
        ),
    )
    kit.dep(
        statements,
        "cv_shader",
        ["gl", "kind"],
        ["gl_ref", "t_u32"],
        "shader_t",
        builder.match_of(
            kit.call("g_create_shader", use("gl"), use("kind")),
            "s",
            None,
            entry("some", kit.ret(kit.m(use("s"), "move", builder.tuple()))),
            entry("none", trap(builder)),
        ),
    )
    kit.dep(
        statements,
        "cv_uloc",
        ["gl", "prog", "name", "len"],
        ["gl_ref", "prog_ref", "t_pu8", "t_usize"],
        "uloc_t",
        builder.match_of(
            kit.call("g_uniform_loc", use("gl"), use("prog"), use("name"), use("len")),
            "u",
            None,
            entry("some", kit.ret(kit.m(use("u"), "move", builder.tuple()))),
            entry("none", trap(builder)),
        ),
    )

    # The canvas's context of a kind as its interface's handle (`getContext` yields any handle: the context's cast).
    for name, return_type, hook in [("cv_ctx2d", "ctx2d_t", "h_as_ctx2d"), ("cv_gl", "gl_t", "h_as_gl")]:
        kit.dep(
            statements,
            name,
            ["canvas", "kind", "len"],
            ["canvas_ref", "t_pu8", "t_usize"],
            return_type,
            builder.sequence(
                builder.let("any", kit.call("cv_context", use("canvas"), use("kind"), use("len"))),
                return_payload(kit.call(hook, use("any"))),
            ),
        )

    def context(canvas, kind, dependency):
        """The canvas's context of `kind` by the dependency `dep` (`cv_ctx2d`, `cv_gl`)."""
        return kit.call(dependency, canvas, *text_arguments(kind))

    def shader(gl_context, program, kind, text):
        """Statements compiling a shader and attaching it to `prog` (the shader handle released after)."""
        return [
            builder.let("sh", kit.call("cv_shader", gl_context, webgl_constant(kind))),
            kit.call("g_shader_source", gl_context, use("sh"), kit.cstr(text), kit.clen(text)),
            kit.call("g_compile_shader", gl_context, use("sh")),
            kit.call("g_attach", gl_context, program, use("sh")),
        ]

    kit.dep(
        statements, "cv_scale", ["cv"], ["cv_ref"], "t_f64", builder.return_(kit.val(state_field("scale"), "t_f64"))
    )
    # The area captures the pointer of `ev` (a child's drag goes on outside the area).

    # world to CSS pixels of the area
    def area_x(world_x):
        return kit.add(
            kit.mul(kit.sub(world_x, state_field("cx")), state_field("scale")),
            kit.mul(state_field("w"), builder.number(0.5)),
        )

    def area_y(world_y):
        return kit.add(
            kit.mul(kit.sub(world_y, state_field("cy")), state_field("scale")),
            kit.mul(state_field("h"), builder.number(0.5)),
        )

    def world_x_of(pixel_x):
        return kit.add(
            state_field("cx"),
            kit.div(kit.sub(pixel_x, kit.mul(state_field("w"), builder.number(0.5))), state_field("scale")),
        )

    def world_y_of(pixel_y):
        return kit.add(
            state_field("cy"),
            kit.div(kit.sub(pixel_y, kit.mul(state_field("h"), builder.number(0.5))), state_field("scale")),
        )

    def set_world(context_name):
        """The 2D context drawing in world coordinates."""
        device_scale = kit.mul(state_field("scale"), state_field("dpr"))
        return kit.call(
            "x_set_transform",
            state_context(context_name),
            device_scale,
            kit.f64(0),
            kit.f64(0),
            device_scale,
            kit.mul(
                kit.sub(
                    kit.mul(state_field("w"), builder.number(0.5)), kit.mul(state_field("cx"), state_field("scale"))
                ),
                state_field("dpr"),
            ),
            kit.mul(
                kit.sub(
                    kit.mul(state_field("h"), builder.number(0.5)), kit.mul(state_field("cy"), state_field("scale"))
                ),
                state_field("dpr"),
            ),
        )

    def white(context_name):
        return [
            kit.call("x_stroke_style", state_context(context_name), *text_arguments("t_white")),
            kit.call("x_fill_style", state_context(context_name), *text_arguments("t_white")),
        ]

    # The grid: lines every 1, 2 or 5 times a power of ten millimetres, at least 24 CSS pixels apart; the origin's
    # axes stronger.
    kit.dep(
        statements,
        "cv_grid_draw",
        ["cv"],
        ["cv_mut"],
        "t_void",
        builder.sequence(
            # the step: down to a power of ten under 24 pixels, then up through 1, 2, 5 to the first at or over
            builder.let("step", kit.f64(1)),
            kit.loop(
                "down",
                kit.if_(kit.lt(kit.mul(use("step"), state_field("scale")), builder.number(24)), kit.brk("down")),
                builder.module_builder.set(use("step"), kit.mul(use("step"), builder.number(0.1))),
            ),
            kit.loop(
                "pick",
                kit.if_(kit.ge(kit.mul(use("step"), state_field("scale")), builder.number(24)), kit.brk("pick")),
                kit.if_else(
                    kit.lt(kit.mul(kit.mul(use("step"), builder.number(2)), state_field("scale")), builder.number(24)),
                    kit.if_else(
                        kit.lt(
                            kit.mul(kit.mul(use("step"), builder.number(5)), state_field("scale")), builder.number(24)
                        ),
                        builder.module_builder.set(use("step"), kit.mul(use("step"), builder.number(10))),
                        builder.module_builder.set(use("step"), kit.mul(use("step"), builder.number(5))),
                    ),
                    builder.module_builder.set(use("step"), kit.mul(use("step"), builder.number(2))),
                ),
            ),
            set_world("x_grid"),
            *white("x_grid"),
            kit.call("x_alpha", state_context("x_grid"), kit.f64(0.25)),
            kit.call("x_line_width", state_context("x_grid"), kit.div(builder.number(1), state_field("scale"))),
            builder.let("x0", world_x_of(kit.f64(0))),
            builder.let("x1", world_x_of(state_field("w"))),
            builder.let("y0", world_y_of(kit.f64(0))),
            builder.let("y1", world_y_of(state_field("h"))),
            kit.call("x_begin", state_context("x_grid")),
            builder.let("gx", kit.mul(kit.floor(kit.div(use("x0"), use("step"))), use("step"))),
            kit.loop(
                "vert",
                kit.if_(kit.gt(use("gx"), use("x1")), kit.brk("vert")),
                kit.call("x_move", state_context("x_grid"), use("gx"), use("y0")),
                kit.call("x_line", state_context("x_grid"), use("gx"), use("y1")),
                builder.module_builder.set(use("gx"), kit.add(use("gx"), use("step"))),
            ),
            builder.let("gy", kit.mul(kit.floor(kit.div(use("y0"), use("step"))), use("step"))),
            kit.loop(
                "horiz",
                kit.if_(kit.gt(use("gy"), use("y1")), kit.brk("horiz")),
                kit.call("x_move", state_context("x_grid"), use("x0"), use("gy")),
                kit.call("x_line", state_context("x_grid"), use("x1"), use("gy")),
                builder.module_builder.set(use("gy"), kit.add(use("gy"), use("step"))),
            ),
            kit.call("x_stroke", state_context("x_grid")),
            kit.call("x_alpha", state_context("x_grid"), kit.f64(0.6)),
            kit.call("x_begin", state_context("x_grid")),
            kit.call("x_move", state_context("x_grid"), kit.f64(0), use("y0")),
            kit.call("x_line", state_context("x_grid"), kit.f64(0), use("y1")),
            kit.call("x_move", state_context("x_grid"), use("x0"), kit.f64(0)),
            kit.call("x_line", state_context("x_grid"), use("x1"), kit.f64(0)),
            kit.call("x_stroke", state_context("x_grid")),
            kit.call("x_alpha", state_context("x_grid"), kit.f64(1)),
        ),
    )
    # The area's CSS size and the device pixel ratio, as they are now (the observer's callback, and a fit before the
    # first observation).
    kit.dep(
        statements,
        "cv_measure",
        ["cv"],
        ["cv_mut"],
        "t_void",
        builder.sequence(
            builder.let(
                "win", builder.call(builder.lower(builder.field(builder.use("webidl"), "global")), builder.tuple())
            ),
            kit.set(state_field("dpr"), kit.call("h_dpr", use("win"))),
            kit.set(state_field("w"), f64(kit.call("h_client_w", state_field("el")))),
            kit.set(state_field("h"), f64(kit.call("h_client_h", state_field("el")))),
        ),
    )
    kit.dep(
        statements,
        "cv_begin",
        ["cv"],
        ["cv_mut"],
        "t_void",
        builder.sequence(
            builder.let(
                "win", builder.call(builder.lower(builder.field(builder.use("webidl"), "global")), builder.tuple())
            ),
            kit.set(state_field("dpr"), kit.call("h_dpr", use("win"))),
            builder.let("pw", kit.trunc(kit.ceil(kit.mul(state_field("w"), state_field("dpr"))))),
            builder.let("ph", kit.trunc(kit.ceil(kit.mul(state_field("h"), state_field("dpr"))))),
            kit.if_(
                kit.or_(kit.ne(use("pw"), state_field("pw")), kit.ne(use("ph"), state_field("ph"))),
                kit.set(state_field("pw"), use("pw")),
                kit.set(state_field("ph"), use("ph")),
                *[
                    builder.sequence(
                        kit.call("h_set_w", state_field(canvas_name), kit.m(use("pw"), "wrap", kit.lo("t_u32"))),
                        kit.call("h_set_h", state_field(canvas_name), kit.m(use("ph"), "wrap", kit.lo("t_u32"))),
                    )
                    for canvas_name in ["c_grid", "c_gl", "c_over"]
                ],
                kit.call("x_cap", state_context("x_over"), *text_arguments("t_round")),
                kit.call("x_join", state_context("x_over"), *text_arguments("t_round")),
            ),
            *[
                builder.sequence(
                    kit.call("x_reset", state_context(context_name)),
                    kit.call(
                        "x_clear",
                        state_context(context_name),
                        kit.f64(0),
                        kit.f64(0),
                        f64(state_field("pw")),
                        f64(state_field("ph")),
                    ),
                )
                for context_name in ["x_grid", "x_over"]
            ],
            kit.call("g_viewport", gl(), builder.number(0), builder.number(0), state_field("pw"), state_field("ph")),
            kit.call("g_clear_color", gl(), builder.number(0), builder.number(0), builder.number(0), builder.number(0)),
            kit.call("g_clear", gl(), webgl_constant("COLOR_BUFFER_BIT")),
            kit.if_(state_field("grid_on"), kit.call("cv_grid_draw", use("cv"))),
            set_world("x_over"),
        ),
    )

    def hex_push(buffer, channel):
        """Pushes the channel (0..1) as two hex digits."""
        return ui_call(
            "hex_byte",
            buffer,
            kit.trunc(
                kit.add(
                    kit.mul(math_call("m_clamp", channel, kit.f64(0), kit.f64(1)), builder.number(255)),
                    builder.number(0.5),
                )
            ),
        )

    # A colour as CSS text (`#rrggbb` for three channels, `#rrggbbaa` for four) in a byte buffer.
    kit.dep(
        statements,
        "cv_css",
        ["buf", "r", "g", "b", "a"],
        ["bytes_mut", "t_f64", "t_f64", "t_f64", "t_f64"],
        "t_void",
        builder.sequence(
            kit.m(use("buf"), "push", builder.module_builder.as_(builder.number(35), kit.lo("t_u8"))),
            hex_push(use("buf"), use("r")),
            hex_push(use("buf"), use("g")),
            hex_push(use("buf"), use("b")),
            kit.if_(kit.lt(use("a"), kit.f64(1)), hex_push(use("buf"), use("a"))),
        ),
    )
    # The vector layer's style for what follows: the colour (stroke and fill), the line width in world units and
    # the blend of the drawing over the layer.
    kit.dep(
        statements,
        "cv_style",
        ["cv", "color", "width", "blend"],
        ["cv_mut", "rgba_t", "t_f64", "cblend_t"],
        "t_void",
        builder.sequence(
            builder.let("buf", kit.call("bytes_new", builder.tuple())),
            kit.call(
                "cv_css", use("buf"), *[builder.module_builder.field(use("color"), builder.number(i)) for i in range(4)]
            ),
            kit.call(
                "x_stroke_style",
                state_context("x_over"),
                *kit.sargs(kit.bytes_str(use("buf"))),
            ),
            kit.call(
                "x_fill_style",
                state_context("x_over"),
                *kit.sargs(kit.bytes_str(use("buf"))),
            ),
            kit.call("x_alpha", state_context("x_over"), kit.f64(1)),
            kit.call("x_line_width", state_context("x_over"), kit.div(use("width"), state_field("scale"))),
            builder.match_of(
                use("blend"),
                "_",
                None,
                entry("normal", kit.call("x_composite", state_context("x_over"), *text_arguments("t_source_over"))),
                entry(
                    "difference",
                    kit.call("x_composite", state_context("x_over"), *text_arguments("t_difference")),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "cv_rect",
        ["cv", "x0", "y0", "x1", "y1", "fill"],
        ["cv_mut", "t_f64", "t_f64", "t_f64", "t_f64", "t_bool"],
        "t_void",
        builder.sequence(
            kit.call("x_begin", state_context("x_over")),
            kit.call(
                "x_rect",
                state_context("x_over"),
                use("x0"),
                use("y0"),
                kit.sub(use("x1"), use("x0")),
                kit.sub(use("y1"), use("y0")),
            ),
            kit.if_else(
                use("fill"),
                kit.call("x_fill", state_context("x_over"), kit.call("opt_bytes_none")),
                kit.call("x_stroke", state_context("x_over")),
            ),
        ),
    )
    # A polygon over `pts` (x, y pairs; fewer than two points draw nothing), closed.
    kit.dep(
        statements,
        "cv_polygon",
        ["cv", "pts", "fill"],
        ["cv_mut", "f64s_ref", "t_bool"],
        "t_void",
        builder.sequence(
            builder.let("n", kit.div(builder.field(use("pts"), "len"), builder.number(2))),
            kit.if_(kit.lt(use("n"), builder.number(2)), kit.ret()),
            kit.call("x_begin", state_context("x_over")),
            kit.call(
                "x_move",
                state_context("x_over"),
                kit.m(use("pts"), "at", builder.number(0)),
                kit.m(use("pts"), "at", builder.number(1)),
            ),
            kit.for_(
                "i",
                kit.num(1, "t_usize"),
                use("n"),
                "points",
                kit.call(
                    "x_line",
                    state_context("x_over"),
                    kit.m(use("pts"), "at", kit.mul(use("i"), builder.number(2))),
                    kit.m(use("pts"), "at", kit.add(kit.mul(use("i"), builder.number(2)), builder.number(1))),
                ),
            ),
            kit.call("x_close", state_context("x_over")),
            kit.if_else(
                use("fill"),
                kit.call("x_fill", state_context("x_over"), kit.call("opt_bytes_none")),
                kit.call("x_stroke", state_context("x_over")),
            ),
        ),
    )
    # Text at a world position, in device pixels (unscaled: the transform is reset for it, then restored).
    kit.dep(
        statements,
        "cv_text",
        ["cv", "x", "y", "text"],
        ["cv_mut", "t_f64", "t_f64", "str_t"],
        "t_void",
        builder.sequence(
            builder.let(
                "px",
                kit.add(
                    kit.mul(kit.sub(use("x"), state_field("cx")), state_field("scale")),
                    kit.mul(state_field("w"), builder.number(0.5)),
                ),
            ),
            builder.let(
                "py",
                kit.add(
                    kit.mul(kit.sub(use("y"), state_field("cy")), state_field("scale")),
                    kit.mul(state_field("h"), builder.number(0.5)),
                ),
            ),
            kit.call("x_reset", state_context("x_over")),
            kit.call(
                "x_set_transform",
                state_context("x_over"),
                state_field("dpr"),
                kit.f64(0),
                kit.f64(0),
                state_field("dpr"),
                kit.f64(0),
                kit.f64(0),
            ),
            kit.call("x_font", state_context("x_over"), *text_arguments("t_font")),
            kit.call(
                "x_fill_text",
                state_context("x_over"),
                *kit.sargs(use("text")),
                use("px"),
                use("py"),
                kit.call("opt_f64_none"),
            ),
            set_world("x_over"),
        ),
    )
    kit.dep(
        statements,
        "cv_line",
        ["cv", "x0", "y0", "x1", "y1"],
        ["cv_mut", "t_f64", "t_f64", "t_f64", "t_f64"],
        "t_void",
        builder.sequence(
            kit.call("x_begin", state_context("x_over")),
            kit.call("x_move", state_context("x_over"), use("x0"), use("y0")),
            kit.call("x_line", state_context("x_over"), use("x1"), use("y1")),
            kit.call("x_stroke", state_context("x_over")),
        ),
    )
    kit.dep(
        statements,
        "cv_circle",
        ["cv", "x", "y", "r", "fill"],
        ["cv_mut", "t_f64", "t_f64", "t_f64", "t_bool"],
        "t_void",
        builder.sequence(
            kit.call("x_begin", state_context("x_over")),
            kit.call(
                "x_arc",
                state_context("x_over"),
                use("x"),
                use("y"),
                use("r"),
                kit.f64(0),
                kit.f64(6.283185307179586),
                kit.call("opt_bool_none"),
            ),
            kit.if_else(
                use("fill"),
                kit.call("x_fill", state_context("x_over"), kit.call("opt_bytes_none")),
                kit.call("x_stroke", state_context("x_over")),
            ),
        ),
    )
    # A path: `cv_move` starts it at a point, `cv_line_to` extends it, `cv_stroke` strokes it.
    kit.dep(
        statements,
        "cv_move",
        ["cv", "x", "y"],
        ["cv_mut", "t_f64", "t_f64"],
        "t_void",
        builder.sequence(
            kit.call("x_begin", state_context("x_over")),
            kit.call("x_move", state_context("x_over"), use("x"), use("y")),
        ),
    )
    kit.dep(
        statements,
        "cv_line_to",
        ["cv", "x", "y"],
        ["cv_mut", "t_f64", "t_f64"],
        "t_void",
        kit.call("x_line", state_context("x_over"), use("x"), use("y")),
    )
    kit.dep(statements, "cv_stroke", ["cv"], ["cv_mut"], "t_void", kit.call("x_stroke", state_context("x_over")))
    kit.dep(
        statements,
        "cv_tex_new",
        ["cv"],
        ["cv_mut"],
        "tex_t",
        builder.sequence(
            builder.let("tex", kit.call("g_create_tex", gl())),
            kit.call("g_bind_tex", gl(), webgl_constant("TEXTURE_2D"), kit.call("tex_some", use("tex"))),
            kit.call(
                "g_tex_param",
                gl(),
                webgl_constant("TEXTURE_2D"),
                webgl_constant("TEXTURE_MIN_FILTER"),
                webgl_constant("LINEAR_MIPMAP_LINEAR"),
            ),
            kit.call(
                "g_tex_param",
                gl(),
                webgl_constant("TEXTURE_2D"),
                webgl_constant("TEXTURE_MAG_FILTER"),
                webgl_constant("LINEAR"),
            ),
            kit.call(
                "g_tex_param",
                gl(),
                webgl_constant("TEXTURE_2D"),
                webgl_constant("TEXTURE_WRAP_S"),
                webgl_constant("CLAMP_TO_EDGE"),
            ),
            kit.call(
                "g_tex_param",
                gl(),
                webgl_constant("TEXTURE_2D"),
                webgl_constant("TEXTURE_WRAP_T"),
                webgl_constant("CLAMP_TO_EDGE"),
            ),
            builder.return_(kit.m(use("tex"), "move", builder.tuple())),
        ),
    )

    def pixels_checked():
        """Statements binding `n` to the byte length (a `usize`) of `w` by `h` RGBA8 pixels (GL's i32 dimensions: a
        negative one traps, the rest `wrap` losslessly); `px` holding another traps (the GL call reads exactly `n`
        bytes from it)."""
        return [
            kit.if_(kit.or_(kit.lt(use("w"), builder.number(0)), kit.lt(use("h"), builder.number(0))), trap(builder)),
            builder.let(
                "n", kit.mul(kit.mul(kit.wrap(use("w"), "t_usize"), kit.wrap(use("h"), "t_usize")), builder.number(4))
            ),
            kit.if_(kit.ne(builder.field(use("px"), "len"), use("n")), trap(builder)),
        ]

    kit.dep(
        statements,
        "cv_tex_set",
        ["cv", "tex", "w", "h", "px"],
        ["cv_mut", "tex_ref", "t_i32", "t_i32", "bytes_ref"],
        "t_void",
        builder.sequence(
            *pixels_checked(),
            kit.call("g_bind_tex", gl(), webgl_constant("TEXTURE_2D"), kit.call("tex_some", use("tex"))),
            kit.call(
                "g_tex_image",
                gl(),
                webgl_constant("TEXTURE_2D"),
                builder.number(0),
                webgl_constant("RGBA"),
                use("w"),
                use("h"),
                builder.number(0),
                webgl_constant("RGBA"),
                webgl_constant("UNSIGNED_BYTE"),
                kit.call(
                    "opt_bytes_some",
                    builder.tuple(builder.field(kit.bytes_str(use("px")), "data"), use("n")),
                ),
            ),
            kit.call("g_mipmap", gl(), webgl_constant("TEXTURE_2D")),
        ),
    )

    # A rectangle of a texture's pixels replaced (RGBA8 rows, `w` wide), at (x, y) of a texture `cv_tex_set` filled.
    kit.dep(
        statements,
        "cv_tex_sub",
        ["cv", "tex", "x", "y", "w", "h", "px"],
        ["cv_mut", "tex_ref", "t_i32", "t_i32", "t_i32", "t_i32", "bytes_ref"],
        "t_void",
        builder.sequence(
            *pixels_checked(),
            kit.call("g_bind_tex", gl(), webgl_constant("TEXTURE_2D"), kit.call("tex_some", use("tex"))),
            kit.call(
                "g_tex_sub",
                gl(),
                webgl_constant("TEXTURE_2D"),
                builder.number(0),
                use("x"),
                use("y"),
                use("w"),
                use("h"),
                webgl_constant("RGBA"),
                webgl_constant("UNSIGNED_BYTE"),
                kit.call(
                    "opt_bytes_some",
                    builder.tuple(builder.field(kit.bytes_str(use("px")), "data"), use("n")),
                ),
            ),
            kit.call("g_mipmap", gl(), webgl_constant("TEXTURE_2D")),
        ),
    )

    def clip_x(world_x):
        return kit.sub(kit.mul(kit.div(area_x(world_x), state_field("w")), builder.number(2)), builder.number(1))

    def clip_y(world_y):
        return kit.sub(builder.number(1), kit.mul(kit.div(area_y(world_y), state_field("h")), builder.number(2)))

    def f32(value):
        return kit.m(value, "to_float", kit.lo("t_f32"))

    kit.dep(
        statements,
        "cv_image",
        ["cv", "tex", "x0", "y0", "x1", "y1", "alpha"],
        ["cv_mut", "tex_ref", "t_f64", "t_f64", "t_f64", "t_f64", "t_f64"],
        "t_void",
        builder.sequence(
            kit.call("g_bind_tex", gl(), webgl_constant("TEXTURE_2D"), kit.call("tex_some", use("tex"))),
            kit.call(
                "g_uniform4f",
                gl(),
                kit.call("uloc_some", state_field("u_rect")),
                f32(clip_x(use("x0"))),
                f32(clip_y(use("y0"))),
                f32(clip_x(use("x1"))),
                f32(clip_y(use("y1"))),
            ),
            kit.call("g_uniform1f", gl(), kit.call("uloc_some", state_field("u_alpha")), f32(use("alpha"))),
            kit.call("g_draw", gl(), webgl_constant("TRIANGLE_STRIP"), builder.number(0), builder.number(4)),
        ),
    )

    # The pointer record of the event `ev` as a `kind` event: the child's view of it (world and device positions,
    # button, stylus channels, time, modifiers).
    def given(value):
        """A double attribute `val` the DOM gave as an option: none when it is NaN (an attribute the device or the
        browser does not have). A valued block: the attribute is read once, then the option is the block's return.
        """
        return tm.body(
            builder,
            builder.let("raw", value),
            tm.return_method(
                builder,
                kit.if_else(
                    kit.ne(use("raw"), use("raw")),
                    kit.call("opt_f64_none", builder.tuple()),
                    kit.call("opt_f64_some", use("raw")),
                ),
            ),
        )

    def pointer_record(mouse_event, pointer_event):
        """The pointer record of the event `me` (a `MouseEvent` borrow) as a `kind` event, its pen readings from `pe`
        (a `PointerEvent` borrow of the same event; None: a mouse event has none)."""

        def pen(reader):
            return reader(pointer_event) if pointer_event is not None else kit.call("opt_f64_none", builder.tuple())

        return builder.return_(
            builder.module_builder.as_(
                builder.record(
                    entry("kind", use("kind")),
                    entry("x", world_x_of(use("ox"))),
                    entry("y", world_y_of(use("oy"))),
                    entry("px", use("ox")),
                    entry("py", use("oy")),
                    entry("button", builder.module_builder.as_(kit.call("h_button", mouse_event), kit.lo("t_i32"))),
                    entry("pressure", pen(lambda pointer_event: given(f64(kit.call("h_pressure", pointer_event))))),
                    entry(
                        "tilt_x",
                        pen(
                            lambda pointer_event: kit.call(
                                "opt_f64_some", kit.to_f64(kit.call("h_tilt_x", pointer_event))
                            )
                        ),
                    ),
                    entry(
                        "tilt_y",
                        pen(
                            lambda pointer_event: kit.call(
                                "opt_f64_some", kit.to_f64(kit.call("h_tilt_y", pointer_event))
                            )
                        ),
                    ),
                    entry(
                        "twist",
                        pen(
                            lambda pointer_event: kit.call(
                                "opt_f64_some", kit.to_f64(kit.call("h_twist", pointer_event))
                            )
                        ),
                    ),
                    entry("tangential", pen(lambda pointer_event: given(f64(kit.call("h_tangential", pointer_event))))),
                    entry("altitude", pen(lambda pointer_event: given(kit.call("h_altitude", pointer_event)))),
                    entry("azimuth", pen(lambda pointer_event: given(kit.call("h_azimuth", pointer_event)))),
                    entry("width", pen(lambda pointer_event: given(kit.call("h_width", pointer_event)))),
                    entry("height", pen(lambda pointer_event: given(kit.call("h_height", pointer_event)))),
                    entry("time", kit.call("h_time", mouse_event)),
                    entry("shift", kit.call("h_shift", mouse_event)),
                    entry("ctrl", kit.call("h_ctrl", mouse_event)),
                    entry("alt", kit.call("h_alt", mouse_event)),
                ),
                kit.lo("pointer_t"),
            )
        )

    # a pointer event's record (`cv_event`) and a mouse event's (`cv_event_mouse`, a double click: no pen readings)
    for name, event_type, pen_event in [("cv_event", "pev_ref", use("ev")), ("cv_event_mouse", "mouse_ref", None)]:
        kit.dep(
            statements,
            name,
            ["cv", "ev", "kind"],
            ["cv_ref", event_type, "pkind_t"],
            "pointer_t",
            builder.sequence(
                builder.let("ox", kit.call("h_offset_x", use("ev"))),
                builder.let("oy", kit.call("h_offset_y", use("ev"))),
                pointer_record(use("ev"), pen_event),
            ),
        )
    # The visible world rectangle.
    kit.dep(
        statements,
        "cv_view",
        ["cv"],
        ["cv_ref"],
        "rect_t",
        builder.return_(
            kit.make(
                "rect_t",
                x0=world_x_of(kit.f64(0)),
                y0=world_y_of(kit.f64(0)),
                x1=world_x_of(state_field("w")),
                y1=world_y_of(state_field("h")),
            )
        ),
    )
    kit.dep(
        statements,
        "cv_pointer",
        ["cv", "ev", "kind"],
        ["cv_mut", "pev_ref", "pkind_t"],
        "t_bool",
        builder.sequence(
            builder.let("px", f64(kit.call("h_client_x", use("ev")))),
            builder.let("py", f64(kit.call("h_client_y", use("ev")))),
            kit.if_(
                kit.eq(use("kind"), constant(builder, kit, "pkind", "down")),
                builder.let("button", builder.module_builder.as_(kit.call("h_button", use("ev")), kit.lo("t_i32"))),
                kit.if_(
                    kit.and_(kit.ne(use("button"), builder.number(1)), kit.ne(use("button"), builder.number(2))),
                    kit.ret(kit.b(False)),
                ),
                kit.set(state_field("panning"), kit.b(True)),
                kit.set(state_field("pan_x"), use("px")),
                kit.set(state_field("pan_y"), use("py")),
                kit.call("h_capture", state_field("c_over"), kit.call("h_pointer_id", use("ev"))),
                ui_call("prevent", use("ev")),
                kit.ret(kit.b(True)),
            ),
            kit.if_(kit.not_(state_field("panning")), kit.ret(kit.b(False))),
            # a cancelled pointer ends the pan where it is (the event's position means nothing)
            kit.if_(
                kit.eq(use("kind"), constant(builder, kit, "pkind", "cancel")),
                kit.set(state_field("panning"), kit.b(False)),
                kit.ret(kit.b(True)),
            ),
            kit.set(
                state_field("cx"),
                kit.sub(state_field("cx"), kit.div(kit.sub(use("px"), state_field("pan_x")), state_field("scale"))),
            ),
            kit.set(
                state_field("cy"),
                kit.sub(state_field("cy"), kit.div(kit.sub(use("py"), state_field("pan_y")), state_field("scale"))),
            ),
            kit.set(state_field("pan_x"), use("px")),
            kit.set(state_field("pan_y"), use("py")),
            kit.if_(
                kit.eq(use("kind"), constant(builder, kit, "pkind", "up")),
                kit.set(state_field("panning"), kit.b(False)),
            ),
            builder.return_(kit.b(True)),
        ),
    )
    kit.dep(
        statements,
        "cv_wheel",
        ["cv", "ev"],
        ["cv_mut", "wheel_ref"],
        "t_void",
        builder.sequence(
            ui_call("prevent", use("ev")),
            builder.let("dy", kit.call("h_delta_y", use("ev"))),
            # lines and pages as about 16 and 400 pixels
            builder.let("mode", kit.m(kit.call("h_delta_mode", use("ev")), "wrap", kit.lo("t_i32"))),
            kit.if_(
                kit.eq(use("mode"), builder.number(1)),
                builder.module_builder.set(use("dy"), kit.mul(use("dy"), builder.number(16))),
            ),
            kit.if_(
                kit.eq(use("mode"), builder.number(2)),
                builder.module_builder.set(use("dy"), kit.mul(use("dy"), builder.number(400))),
            ),
            builder.let("ox", kit.call("h_offset_x", use("ev"))),
            builder.let("oy", kit.call("h_offset_y", use("ev"))),
            builder.let("wx", world_x_of(use("ox"))),
            builder.let("wy", world_y_of(use("oy"))),
            builder.let("f", math_call("m_exp", kit.mul(use("dy"), builder.number(-0.0015)))),
            kit.set(
                state_field("scale"),
                math_call("m_clamp", kit.mul(state_field("scale"), use("f")), kit.f64(0.01), kit.f64(10000)),
            ),
            kit.set(
                state_field("cx"),
                kit.sub(
                    use("wx"),
                    kit.div(kit.sub(use("ox"), kit.mul(state_field("w"), builder.number(0.5))), state_field("scale")),
                ),
            ),
            kit.set(
                state_field("cy"),
                kit.sub(
                    use("wy"),
                    kit.div(kit.sub(use("oy"), kit.mul(state_field("h"), builder.number(0.5))), state_field("scale")),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "cv_recenter",
        ["cv"],
        ["cv_mut"],
        "t_void",
        builder.sequence(
            kit.set(state_field("cx"), kit.f64(0)),
            kit.set(state_field("cy"), kit.f64(0)),
            kit.set(state_field("scale"), state_field("unit_px")),
        ),
    )
    kit.dep(
        statements,
        "cv_fit",
        ["cv", "rect"],
        ["cv_mut", "rect_opt_t"],
        "t_void",
        builder.sequence(
            builder.let("x0", kit.f64(0)),
            builder.let("y0", kit.f64(0)),
            builder.let("x1", kit.f64(0)),
            builder.let("y1", kit.f64(0)),
            builder.match_of(
                use("rect"),
                "r",
                None,
                entry(
                    "some",
                    builder.sequence(
                        *[
                            builder.module_builder.set(use(name), builder.field(use("r"), name))
                            for name in editor_types.RECTANGLE_FIELDS
                        ]
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            kit.if_(
                kit.or_(kit.le(use("x1"), use("x0")), kit.le(use("y1"), use("y0"))),
                kit.call("cv_recenter", use("cv")),
                kit.ret(),
            ),
            kit.call("cv_measure", use("cv")),
            kit.set(state_field("cx"), kit.mul(kit.add(use("x0"), use("x1")), builder.number(0.5))),
            kit.set(state_field("cy"), kit.mul(kit.add(use("y0"), use("y1")), builder.number(0.5))),
            kit.set(
                state_field("scale"),
                kit.mul(
                    kit.fmin(
                        kit.div(state_field("w"), kit.sub(use("x1"), use("x0"))),
                        kit.div(state_field("h"), kit.sub(use("y1"), use("y0"))),
                    ),
                    builder.number(0.9),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "cv_grid",
        ["cv"],
        ["cv_mut"],
        "t_void",
        kit.set(state_field("grid_on"), kit.not_(state_field("grid_on"))),
    )
    # The canvas's closures (editor-ui's `ev_cb`), each owning a share of its state (the pointer ones a share of the
    # child too): the toolbar's change its view; the listeners' pan (`cv_pointer`, else the child gets the event),
    # zoom, suppress the context menu and pass double clicks on. Each holds the state's writer for its own work only:
    # the child is called with it released. The event is released after.
    captured_state = builder.field(builder.use("self"), "cv")

    def with_canvas(*statements):
        """`stmts` with `cv` the state's record (its writer held until they end)."""
        return builder.sequence(*component.guarded(builder, kit, "cv", captured_state, "cv"), *statements)

    def pointer_of(event, kind, panned=None, record="cv_event"):
        """Statements leaving the block `__ph` with none when the canvas takes the event for its own pan (`panned` the
        kind it checks, when given), and the option of the pointer record of the event `ev` as a `kind` event
        (`record`: `cv_event` of a pointer event, `cv_event_mouse` of a mouse event); both over the state's record
        `cv` (its guard held by the caller)."""
        statements = []
        if panned is not None:
            statements.append(
                kit.if_(
                    kit.call("cv_pointer", use("cv"), builder.use("arg"), constant(builder, kit, "pkind", panned)),
                    builder.module_builder.return_to("__ph", kit.call("opt_ptr_none")),
                )
            )
        return statements, kit.call(
            "opt_ptr_some", kit.call(record, use("cv"), event, constant(builder, kit, "pkind", kind))
        )

    def to_child(method, option):
        """The child's `method` with the pointer record `opt` holds (nothing for none), the child's writer held."""
        return builder.match_of(
            option,
            "__p",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.let(
                        "__cg",
                        kit.call(
                            "chd_wguard",
                            builder.call(
                                builder.field(builder.field(builder.use("self"), "chd"), "get"), builder.tuple()
                            ),
                        ),
                    ),
                    builder.call(
                        builder.field(builder.call(builder.field(use("__cg"), "get"), builder.tuple()), method),
                        use("__p"),
                    ),
                ),
            ),
            entry("none", builder.sequence()),
        )

    def phased(method, kind, panned=None, before=(), record="cv_event"):
        """The pointer record computed under the state's guard (`before` statements there first), then the child's
        `method` with the state released."""
        statements, value = pointer_of(builder.use("arg"), kind, panned, record)
        return builder.sequence(
            builder.let(
                "__pr",
                builder.module_builder.labeled(
                    "__ph",
                    builder.sequence(
                        *component.guarded(builder, kit, "cv", captured_state, "cv"),
                        *statements,
                        *before,
                        builder.module_builder.return_to("__ph", value),
                    ),
                ),
            ),
            to_child(method, use("__pr")),
        )

    def coalesced():
        """The child's `move` once per coalesced event of the move `arg` (the event itself when it carries none),
        unless the canvas took the move for its pan."""

        def one(event):
            _, value = pointer_of(event, "move")
            return builder.sequence(
                builder.let(
                    "__pr",
                    builder.module_builder.labeled(
                        "__ph",
                        builder.sequence(
                            *component.guarded(builder, kit, "cv", captured_state, "cv"),
                            builder.module_builder.return_to("__ph", value),
                        ),
                    ),
                ),
                to_child("move", use("__pr")),
            )

        return builder.sequence(
            builder.let(
                "__panned",
                builder.module_builder.labeled(
                    "__pp",
                    builder.sequence(
                        *component.guarded(builder, kit, "cv", captured_state, "cv"),
                        builder.module_builder.return_to(
                            "__pp",
                            kit.call(
                                "cv_pointer", use("cv"), builder.use("arg"), constant(builder, kit, "pkind", "move")
                            ),
                        ),
                    ),
                ),
            ),
            kit.if_(
                kit.not_(use("__panned")),
                builder.let("seq", kit.call("h_coalesced", builder.use("arg"))),
                # the hooks' u32 count and index are wasm32's `usize`
                builder.let("n", kit.call("h_seq_len", use("seq"))),
                kit.if_else(
                    kit.eq(use("n"), builder.number(0)),
                    one(builder.use("arg")),
                    kit.for_(
                        "i",
                        kit.num(0, "t_usize"),
                        use("n"),
                        "coalesced",
                        builder.let("one", kit.call("h_seq_get", use("seq"), use("i"))),
                        # a sequence's element is any handle: borrowed as the PointerEvent the spec's
                        # `getCoalescedEvents` yields (none traps)
                        builder.match_of(
                            kit.call("h_ref_pev", use("one")),
                            "one_ev",
                            None,
                            entry("some", one(use("one_ev"))),
                            entry("none", trap(builder)),
                        ),
                    ),
                ),
            ),
        )

    # (closure, body, whether it shares the child); the callable is the closure's event's (`CLOSURE_CALLABLES`: a
    # pointer event's, a double click's mouse event, a wheel event; a toolbar button's click an `Event`)
    closures = [
        ("recenter_make", with_canvas(kit.call("cv_recenter", use("cv"))), False),
        ("grid_make", with_canvas(kit.call("cv_grid", use("cv"))), False),
        # a press the child gets captures the pointer, so its moves and release reach the child too
        (
            "down_make",
            phased(
                "down",
                "down",
                "down",
                [
                    kit.call(
                        "h_capture", builder.field(use("cv"), "c_over"), kit.call("h_pointer_id", builder.use("arg"))
                    )
                ],
            ),
            True,
        ),
        ("move_make", coalesced(), True),
        ("up_make", phased("up", "up", "up"), True),
        # a cancelled pointer (the browser took it: a gesture, a lost capture) ends what it was doing, as a release
        ("cancel_make", phased("up", "up", "cancel"), True),
        ("dblclick_make", phased("dblclick", "down", record="cv_event_mouse"), True),
        ("wheel_make", with_canvas(kit.call("cv_wheel", use("cv"), builder.use("arg"))), False),
        ("ctxmenu_make", ui_call("prevent", builder.use("arg")), False),
    ]
    POINTER = {name for name, _, child in closures if child}
    for name, body, child in closures:
        capture = [entry("cv", builder.use("cv_t"))] + ([entry("chd", builder.use("chd_t"))] if child else [])
        statements.append(
            builder.let(
                name,
                builder.field(
                    builder.call(
                        builder.field(builder.use("closure"), "new"),
                        builder.record(
                            entry("callable", builder.use(CLOSURE_CALLABLES[name])),
                            entry("capture", builder.record(*capture)),
                            entry("body", builder.stage(body)),
                        ),
                    ),
                    "make",
                ),
            )
        )

    # The observer's callback: the area's size followed and a frame asked for (its arguments, two handles, are
    # released unused).
    statements.append(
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
                            builder.stage(
                                builder.sequence(with_canvas(kit.call("cv_measure", use("cv"))), ui_call("invalidate"))
                            ),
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
            captures.append(entry("chd", component.share(builder, kit, "chd", use("chd_o"))))
        return component.closure(builder, kit, name, builder.record(*captures))

    kit.dep(
        statements,
        "cv_new",
        ["parent", "fit", "child", "opts"],
        ["node_ref", "ev_cb_t", "cv_child_t", "cv_opts_t"],
        "cvc_t",
        builder.sequence(
            ui_call("style", use("parent"), text_string("t_css")),
            builder.let("el", ui_call("el", use("parent"), text_string("t_div"), text_string("c_canvas"))),
            # the background as an inline style
            builder.sequence(
                builder.let("css", kit.call("bytes_new", builder.tuple())),
                *[
                    kit.m(use("css"), "push", builder.module_builder.as_(builder.number(byte), kit.lo("t_u8")))
                    for byte in b"background: "
                ],
                kit.call(
                    "cv_css",
                    use("css"),
                    *[
                        builder.module_builder.field(builder.field(use("opts"), "background"), builder.number(i))
                        for i in range(4)
                    ],
                ),
                kit.call(
                    "h_set_attr",
                    use("el"),
                    *text_arguments("t_style"),
                    *kit.sargs(kit.bytes_str(use("css"))),
                ),
            ),
            *[
                builder.let(canvas_name, kit.call("cv_canvas", use("el")))
                for canvas_name in ["c_grid", "c_gl", "c_over"]
            ],
            # the grid and vector layers blend over the picture as the options say
            builder.match_of(
                builder.field(use("opts"), "blend"),
                "_",
                None,
                entry("normal", builder.sequence()),
                entry(
                    "difference",
                    builder.sequence(
                        *[
                            kit.call(
                                "h_set_attr",
                                use(canvas_name),
                                *text_arguments("t_style"),
                                *text_arguments("t_blend_css"),
                            )
                            for canvas_name in ["c_grid", "c_over"]
                        ]
                    ),
                ),
            ),
            builder.let("bar", ui_call("el", use("el"), text_string("t_div"), text_string("c_toolbar"))),
            builder.let("x_grid", context(use("c_grid"), "t_2d", "cv_ctx2d")),
            builder.let("x_over", context(use("c_over"), "t_2d", "cv_ctx2d")),
            builder.let("gl", context(use("c_gl"), "t_webgl2", "cv_gl")),
            kit.call("x_cap", use("x_over"), *text_arguments("t_round")),
            kit.call("x_join", use("x_over"), *text_arguments("t_round")),
            # The tile program.
            builder.let("prog", kit.call("g_create_program", use("gl"))),
            *shader(use("gl"), use("prog"), "VERTEX_SHADER", "c_vs_text"),
            *shader(use("gl"), use("prog"), "FRAGMENT_SHADER", "c_fs_text"),
            kit.call("g_link", use("gl"), use("prog")),
            kit.call("g_use", use("gl"), kit.call("prog_some", use("prog"))),
            builder.let("u_rect", kit.call("cv_uloc", use("gl"), use("prog"), *text_arguments("t_u_rect"))),
            builder.let("u_alpha", kit.call("cv_uloc", use("gl"), use("prog"), *text_arguments("t_u_alpha"))),
            # the sampler reads texture unit 0, where `cv_image` binds the texture
            builder.let("u_tex", kit.call("cv_uloc", use("gl"), use("prog"), *text_arguments("t_u_tex"))),
            kit.call("g_uniform1i", use("gl"), kit.call("uloc_some", use("u_tex")), kit.i32(0)),
            kit.call("g_enable", use("gl"), webgl_constant("BLEND")),
            kit.call("g_blend", use("gl"), webgl_constant("ONE"), webgl_constant("ONE_MINUS_SRC_ALPHA")),
            builder.let(
                "chd_o", component.shared_value(builder, kit, "chd", kit.m(use("child"), "move", builder.tuple()))
            ),
            builder.let(
                "cv_o",
                component.shared_new(
                    builder,
                    kit,
                    "cv",
                    [
                        *[(field, kit.m(use(field), "move", builder.tuple())) for field, _ in MADE_FIELDS],
                        ("grid_on", kit.b(True)),
                        ("panning", kit.b(False)),
                        ("pw", kit.i32(0)),
                        ("ph", kit.i32(0)),
                        ("w", kit.f64(0)),
                        ("h", kit.f64(0)),
                        ("dpr", kit.f64(1)),
                        ("cx", kit.f64(0)),
                        ("cy", kit.f64(0)),
                        ("scale", kit.div(builder.number(1), builder.field(use("opts"), "units"))),
                        ("pan_x", kit.f64(0)),
                        ("pan_y", kit.f64(0)),
                        ("unit_px", kit.div(builder.number(1), builder.field(use("opts"), "units"))),
                    ],
                ),
            ),
            # the listeners and the toolbar's buttons over closures sharing the state (the area and the element
            # reached under the state's guard, released before the record is made)
            builder.let("listeners", kit.call("listeners_new", builder.tuple())),
            builder.sequence(
                *component.guarded(builder, kit, "cv", use("cv_o"), "cv"),
                *[
                    kit.m(
                        use("listeners"),
                        "push",
                        ui_call("listen_" + LISTENED[event], state_field("c_over"), closure(event + "_make")),
                    )
                    for event in LISTENED
                ],
            ),
            # the resize observer on the area, owned with its callback (disconnected when the canvas drops)
            builder.let("rcb", builder.call(kit.lo("resize_make"), builder.record(entry("cv", share())))),
            builder.let(
                "rfn",
                kit.call("h_ro_cb", kit.lib("closure", "callback_of", kit.m(use("rcb"), "move", builder.tuple()))),
            ),
            builder.let("ro", kit.call("h_ro_new", use("rfn"))),
            builder.sequence(
                *component.guarded(builder, kit, "cv", use("cv_o"), "cv"),
                kit.call("h_ro_observe", use("ro"), state_field("el"), kit.call("any_none")),
            ),
            builder.let(
                "rrec",
                kit.call(
                    "rorec_new",
                    builder.record(
                        entry("ro", kit.m(use("ro"), "move", builder.tuple())),
                        entry("fn", kit.m(use("rfn"), "move", builder.tuple())),
                    ),
                ),
            ),
            # the toolbar's buttons (`fit` is the editor's callable, taken owned), then the component record once
            builder.let(
                "recenter_b",
                ui_call("button", use("bar"), text_string("t_recenter"), closure("recenter_make")),
            ),
            builder.let(
                "fit_b",
                ui_call("button", use("bar"), text_string("t_fit"), kit.m(use("fit"), "move", builder.tuple())),
            ),
            builder.let("grid_b", ui_call("button", use("bar"), text_string("t_grid"), closure("grid_make"))),
            builder.return_(
                kit.call(
                    "cvc_make",
                    builder.record(
                        entry("listeners", kit.m(use("listeners"), "move", builder.tuple())),
                        *[
                            entry(button, kit.m(use(button + "_b"), "move", builder.tuple()))
                            for button in ["recenter", "fit", "grid"]
                        ],
                        entry("resize", kit.m(use("rrec"), "move", builder.tuple())),
                        entry("state", kit.m(use("cv_o"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    kit.finish(statements)
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
