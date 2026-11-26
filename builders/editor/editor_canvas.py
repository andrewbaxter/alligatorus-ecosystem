"""editor_canvas.atz: the drawing area of an editor (llvm target; dependencies over webidl_llvm.atz's hooks, typed
with the ecosystem's libraries).

A canvas is three stacked canvas elements filling a container: a grid (2D), the raster layers (WebGL2) and the
vector layers (2D, on top, taking the pointer). The area doesn't follow the ide's theme: its background is a fixed
neutral grey, and the grid and vector layers draw by inverting what is under them (white, blended by difference), so
they show over the background, the paper and any ink alike. World coordinates are millimetres, y down; the view has
a center (the world point at the middle of the area) and a scale (CSS pixels per millimetre).

A canvas is two owned records. Its state (`canvas_type`: component.shared_record, a record in a cell shared by reference
count; `canvas_shared_ref` a borrow of an owner, which the exported `canvas_*` take, each holding the state's guard for
the call) holds its elements, contexts, WebGL program and uniform locations and its view. Its child is shared apart
(`child`): a pointer closure computes the pointer record under the state's writer and calls the child with the state
released, since the child reaches the canvas again. The component (`canvas_component_type`, what `canvas_new(parent,
fit, child)` makes in `parent`, a node, and
yields) holds its listeners, toolbar buttons and the `ResizeObserver` on its area, and one owner of the state
(`state`): every closure the canvas registers owns another, so the state lives while any of them does and none holds
a bare pointer; dropping the component removes the listeners, disconnects the observer, drops the state's last
owner (releasing the elements) and frees both records. The toolbar: recentering and toggling the grid are handled
by closures the canvas owns, fitting by the editor's callable `fit` (editor_ui.atz `event_callable`, owned: the editor
knows the extent, and calls `canvas_fit`). The canvas listens
on its top element: panning (the middle or right button) and zooming (the wheel) are its own, the context menu is
suppressed, and every other pointer event goes to the `child` (an owned `canvas_child` interface value,
interface_llvm.atz: `down(p)`, `move(p)`, `up(p)`, `dblclick(p)`, each with the pointer record the canvas reads from the
event, editor_types `pointer_type`; a double click's is a `MouseEvent`'s, without pen readings; a move's coalesced
events each give one). The listeners are typed (editor_ui's `listen_<event>`): each closure takes its event's interface,
so no event is cast, but for a move's coalesced events (any handles: borrowed as the `PointerEvent`s they are).

The area's size follows its element through the observer (the device pixel ratio is read each frame). Each frame:
`canvas_begin(canvas)` sizes the canvases to the area, clears, draws the grid and the origin, and sets the vector canvas
to world coordinates. Then layers draw: raster layers with `canvas_image(canvas, texture, x0,
y0, x1, y1, alpha)` (a texture over a world rectangle, premultiplied RGBA, mipmapped), vector layers with
`canvas_style(canvas, alpha, width)` (`width` in CSS pixels whatever the zoom) and `canvas_line`, `canvas_circle(canvas,
x, y, radius, fill)` (`fill` a bool: filled, else stroked), `canvas_move`/`canvas_line_to`/`canvas_stroke` (a path).
Textures (`WebGLTexture` handles: `texture_type`, `texture_raw`): `canvas_texture_new(canvas)` (owned),
`canvas_texture_set(canvas, texture, image_width, image_height, pixels)` (RGBA8 rows, top row first: `pixels` a borrowed
`bytes` of exactly `image_width * image_height * 4` bytes, any other length traps) and `canvas_texture_sub_image(canvas,
texture, x, y, image_width, image_height, pixels)` (a rectangle at (x, y) replaced, `pixels` the same).

The view: `canvas_world_x(canvas, event)` and `canvas_world_y(canvas, event)` are a pointer event's world position;
`canvas_scale(canvas)`; `canvas_fit(canvas, rectangle)` fits an extent (`rectangle_option_type`: an option of
`rectangle_type`, `(x0, y0, x1, y1)`; a component's `*_extent` yields one; measuring the area first, so it works before
the first frame; none, or an empty rectangle: the origin in the middle, 1 CSS pixel per CSS pixel's worth of
millimetres: 96 dpi). The grid's step is 1, 2 or 5 times a power of ten millimetres, the smallest at least 24 CSS
pixels.
"""

from .. import target_builder

from ..collections import closure as closure_lib, interface as iface_lib
from ..source_builder import entry
from .component import constant, record, trap, import_names
from . import component, editor_memory, editor_types, editor_ui
from ..numeric import math_llvm
from ..llvm.kit import library

FILE = "editor_canvas.atz"
SHADERS_FILE = "editor_canvas_shaders.atz"

# The default options: a neutral grey, millimetres (a CSS pixel is 1/96 inch), the layers blended by difference.
MILLIMETERS_PER_PIXEL = 25.4 / 96
GREY = 200 / 255


def default_options(builder, kit, options_type):
    """The canvas's default options as a literal of `options_type` (the `canvas_options_type` type, lowered), in a
    staged body."""
    return builder.module_builder.as_(
        builder.record(
            builder.entry(
                "background",
                builder.module_builder.as_(
                    builder.tuple(builder.number(GREY), builder.number(GREY), builder.number(GREY), builder.number(1)),
                    kit.lower_use("rgba_type"),
                ),
            ),
            builder.entry("units", builder.number(MILLIMETERS_PER_PIXEL)),
            builder.entry("blend", builder.call(kit.lower_use("canvas_blend_difference"), builder.tuple())),
        ),
        options_type,
    )


# The record: (field, type binding); the owned handles first, then the view.
# The state's DOM and GL objects, made (and bound under their field names) before the state record.
MADE_FIELDS = [
    ("element", "element_type"),
    ("grid_canvas", "canvas_element_type"),
    ("gl_canvas", "canvas_element_type"),
    ("overlay_canvas", "canvas_element_type"),
    ("grid_context", "context_2d_type"),
    ("overlay_context", "context_2d_type"),
    ("gl", "gl_type"),
    ("program", "program_type"),
    ("rectangle_uniform", "uniform_location_type"),
    ("alpha_uniform", "uniform_location_type"),
]
FIELDS = MADE_FIELDS + [
    ("grid_on", "type_bool"),
    ("panning", "type_bool"),
    ("device_width", "type_i32"),
    ("device_height", "type_i32"),
    ("area_width", "type_f64"),
    ("area_height", "type_f64"),
    ("device_pixel_ratio", "type_f64"),
    ("center_x", "type_f64"),
    ("center_y", "type_f64"),
    ("scale", "type_f64"),
    ("pan_x", "type_f64"),
    ("pan_y", "type_f64"),
    ("unit_scale", "type_f64"),
]
# The component: its controls (dropped first, in order: the pointer listeners, the toolbar's recenter, fit and grid
# buttons, the resize observer) and the state's owner.
COMPONENT_FIELDS = [
    ("listeners", "listeners_type"),
    ("recenter", "button_type"),
    ("fit", "button_type"),
    ("grid", "button_type"),
    ("resize", "resize_type"),
    ("state", "canvas_type"),
]
HOOKS = [
    ("host_context", "op", "HTMLCanvasElement", "getContext"),
    # the checked downcasts: a new handle of the interface (none when the object is not one)
    ("host_as_canvas_element", "cast", "HTMLCanvasElement", ""),
    ("host_as_context_2d", "cast", "CanvasRenderingContext2D", ""),
    ("host_as_gl", "cast", "WebGL2RenderingContext", ""),
    # the borrow cast of a coalesced event (any handle, a sequence's element) to the `PointerEvent` it is: a borrow of
    # the same handle (none when the object is not one); the listeners' events are typed (editor_ui's `listen_*`)
    ("host_ref_pointer_event", "cast_ref", "PointerEvent", ""),
    ("host_set_width", "set", "HTMLCanvasElement", "width"),
    ("host_set_height", "set", "HTMLCanvasElement", "height"),
    ("host_client_width", "get", "Element", "clientWidth"),
    ("host_client_height", "get", "Element", "clientHeight"),
    ("host_device_pixel_ratio", "get", "Window", "devicePixelRatio"),
    ("host_capture", "op", "Element", "setPointerCapture"),
    ("host_button", "get", "MouseEvent", "button"),
    ("host_client_x", "get", "MouseEvent", "clientX#0"),
    ("host_client_y", "get", "MouseEvent", "clientY#0"),
    ("host_offset_x", "get", "MouseEvent", "offsetX"),
    ("host_offset_y", "get", "MouseEvent", "offsetY"),
    ("host_pointer_id", "get", "PointerEvent", "pointerId"),
    ("host_pressure", "get", "PointerEvent", "pressure"),
    ("host_tilt_x", "get", "PointerEvent", "tiltX"),
    ("host_tilt_y", "get", "PointerEvent", "tiltY"),
    ("host_twist", "get", "PointerEvent", "twist"),
    ("host_tangential", "get", "PointerEvent", "tangentialPressure"),
    ("host_altitude", "get", "PointerEvent", "altitudeAngle"),
    ("host_azimuth", "get", "PointerEvent", "azimuthAngle"),
    ("host_width", "get", "PointerEvent", "width"),
    ("host_height", "get", "PointerEvent", "height"),
    ("host_coalesced", "op", "PointerEvent", "getCoalescedEvents"),
    ("host_shift", "get", "MouseEvent", "shiftKey"),
    ("host_control", "get", "MouseEvent", "ctrlKey"),
    ("host_alt", "get", "MouseEvent", "altKey"),
    ("host_time", "get", "Event", "timeStamp"),
    ("host_sequence_length", "intrinsic", "", "sequence_length"),
    ("host_sequence_get", "intrinsic", "", "sequence_get"),
    ("host_delta_y", "get", "WheelEvent", "deltaY"),
    ("host_delta_mode", "get", "WheelEvent", "deltaMode"),
    ("host_resize_observer_new", "ctor", "ResizeObserver", ""),
    ("host_resize_observer_observe", "op", "ResizeObserver", "observe"),
    ("host_resize_observer_callback", "callback", "ResizeObserverCallback", ""),
    ("context_set_transform", "op", "CanvasRenderingContext2D", "setTransform#0"),
    ("context_reset", "op", "CanvasRenderingContext2D", "resetTransform"),
    ("context_clear", "op", "CanvasRenderingContext2D", "clearRect"),
    ("context_begin", "op", "CanvasRenderingContext2D", "beginPath"),
    ("context_move", "op", "CanvasRenderingContext2D", "moveTo"),
    ("context_line", "op", "CanvasRenderingContext2D", "lineTo"),
    ("context_arc", "op", "CanvasRenderingContext2D", "arc"),
    ("context_stroke", "op", "CanvasRenderingContext2D", "stroke#0"),
    ("context_fill", "op", "CanvasRenderingContext2D", "fill#0"),
    ("context_line_width", "set", "CanvasRenderingContext2D", "lineWidth"),
    ("context_stroke_style", "set", "CanvasRenderingContext2D", "strokeStyle"),
    ("context_fill_style", "set", "CanvasRenderingContext2D", "fillStyle"),
    ("context_alpha", "set", "CanvasRenderingContext2D", "globalAlpha"),
    ("context_composite", "set", "CanvasRenderingContext2D", "globalCompositeOperation"),
    ("context_rectangle", "op", "CanvasRenderingContext2D", "rect"),
    ("context_close", "op", "CanvasRenderingContext2D", "closePath"),
    ("context_font", "set", "CanvasRenderingContext2D", "font"),
    ("context_fill_text", "op", "CanvasRenderingContext2D", "fillText"),
    ("host_set_attribute", "op", "Element", "setAttribute"),
    ("context_line_cap", "set", "CanvasRenderingContext2D", "lineCap"),
    ("context_line_join", "set", "CanvasRenderingContext2D", "lineJoin"),
    ("gl_viewport", "op", "WebGL2RenderingContext", "viewport"),
    ("gl_clear_color", "op", "WebGL2RenderingContext", "clearColor"),
    ("gl_clear", "op", "WebGL2RenderingContext", "clear"),
    ("gl_create_shader", "op", "WebGL2RenderingContext", "createShader"),
    ("gl_shader_source", "op", "WebGL2RenderingContext", "shaderSource"),
    ("gl_compile_shader", "op", "WebGL2RenderingContext", "compileShader"),
    ("gl_create_program", "op", "WebGL2RenderingContext", "createProgram"),
    ("gl_attach", "op", "WebGL2RenderingContext", "attachShader"),
    ("gl_link", "op", "WebGL2RenderingContext", "linkProgram"),
    ("gl_use", "op", "WebGL2RenderingContext", "useProgram"),
    ("gl_uniform_location", "op", "WebGL2RenderingContext", "getUniformLocation"),
    ("gl_uniform4f", "op", "WebGL2RenderingContext", "uniform4f"),
    ("gl_uniform1f", "op", "WebGL2RenderingContext", "uniform1f"),
    ("gl_uniform1i", "op", "WebGL2RenderingContext", "uniform1i"),
    ("gl_enable", "op", "WebGL2RenderingContext", "enable"),
    ("gl_blend", "op", "WebGL2RenderingContext", "blendFunc"),
    ("gl_create_texture", "op", "WebGL2RenderingContext", "createTexture"),
    ("gl_bind_texture", "op", "WebGL2RenderingContext", "bindTexture"),
    ("gl_texture_parameter", "op", "WebGL2RenderingContext", "texParameteri"),
    ("gl_texture_image", "op", "WebGL2RenderingContext", "texImage2D#0"),
    ("gl_texture_sub_image", "op", "WebGL2RenderingContext", "texSubImage2D#0"),
    ("gl_mipmap", "op", "WebGL2RenderingContext", "generateMipmap"),
    ("gl_draw", "op", "WebGL2RenderingContext", "drawArrays"),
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
    "text_empty": "",
    "text_div": "div",
    "text_canvas": "canvas",
    "text_2d": "2d",
    "text_webgl2": "webgl2",
    "text_round": "round",
    "text_white": "#fff",
    "text_source_over": "source-over",
    "text_difference": "difference",
    "text_style": "style",
    "text_background": "background: ",
    "text_blend_css": "mix-blend-mode: difference",
    "text_font": "12px sans-serif",
    "text_u_rect": "u_rect",
    "text_u_alpha": "u_alpha",
    "text_u_tex": "u_tex",
    "class_canvas": "ed_canvas",
    "class_toolbar": "ed_toolbar",
    "text_css": """
.ed_canvas { position: relative; flex: 1 1 0; min-width: 0; min-height: 0; overflow: hidden; touch-action: none;
  isolation: isolate; }
.ed_canvas > canvas { position: absolute; left: 0; top: 0; width: 100%; height: 100%; }
.ed_toolbar { position: absolute; left: var(--merman-spacing-panel); top: var(--merman-spacing-panel);
  display: flex; gap: var(--merman-spacing-inline_gap); }
""",
    "text_recenter": "Recenter",
    "text_fit": "Fit",
    "text_grid": "Grid",
}


# The handle types bound: (binding prefix, interface; None: `handle_any()`).
HANDLES = [
    ("canvas_element", "HTMLCanvasElement"),
    ("context_2d", "CanvasRenderingContext2D"),
    ("gl", "WebGL2RenderingContext"),
    ("program", "WebGLProgram"),
    ("shader", "WebGLShader"),
    ("texture", "WebGLTexture"),
    ("uniform_location", "WebGLUniformLocation"),
    ("resize_observer", "ResizeObserver"),
    ("resize_observer_callback", "ResizeObserverCallback"),
    ("any", None),
]
UI_TYPES = [
    "element_type",
    "element_raw",
    "element_ref",
    "node_raw",
    "node_ref",
    "target_raw",
    "event_type",
    "event_raw",
    "event_ref",
    "mouse_ref",
    "pointer_event_ref",
    "wheel_ref",
    "button_type",
    "string_type",
    "string_of",
    "event_callable_type",
    "mouse_callable_type",
    "pointer_event_callable_type",
    "wheel_callable_type",
    "listener_type",
]
VEC_TYPES = [("listeners", "listener_type")]
# The event each pointer closure (`<name>_make`) listens for on the top canvas (editor_ui's `listen_<event>`).
LISTENED = {
    "down": "pointerdown",
    "move": "pointermove",
    "up": "pointerup",
    "cancel": "pointercancel",
    "dblclick": "dblclick",
    "wheel": "wheel",
    "context_menu": "contextmenu",
}
# The callable of each closure the canvas registers (editor_ui's): the interface of the event it listens for.
CLOSURE_CALLABLES = {
    "recenter_make": "event_callable_type",
    "grid_make": "event_callable_type",
    "down_make": "pointer_event_callable_type",
    "move_make": "pointer_event_callable_type",
    "up_make": "pointer_event_callable_type",
    "cancel_make": "pointer_event_callable_type",
    "dblclick_make": "mouse_callable_type",
    "wheel_make": "wheel_callable_type",
    "context_menu_make": "pointer_event_callable_type",
}
# The child interface's methods, each taking the pointer record (editor_types `pointer_type`) the canvas read from
# the event: a child never sees the DOM.
CHILD_METHODS = ["down", "move", "up", "dblclick"]
TYPE_EXPORTS = [
    "canvas_type",
    "canvas_shared_ref",
    "canvas_component_type",
    "texture_type",
    "texture_raw",
    "canvas_child_type",
    "canvas_options_type",
] + [
    "rectangle_type",
    "rectangle_option_type",
    "rectangle_option_some",
    "rectangle_option_none",
]
EXPORTS = [
    "canvas_new",
    "canvas_begin",
    "canvas_image",
    "canvas_texture_new",
    "canvas_texture_set",
    "canvas_texture_sub_image",
    "canvas_style",
    "canvas_line",
    "canvas_rectangle",
    "canvas_polygon",
    "canvas_text",
    "canvas_circle",
    "canvas_move",
    "canvas_line_to",
    "canvas_stroke",
    "canvas_view",
    "canvas_scale",
    "canvas_fit",
]


def module(builder):
    kit = component.StateKit(builder, "canvas", [name for name in EXPORTS if name != "canvas_new"])
    # Level one: the handle types, the editor_ui types, the WebGL constants.
    statements = []
    kit.bind(statements)
    statements.append(builder.let("libc", builder.import_local("libc", "libc_core.atz")))
    statements.append(builder.let("webidl", builder.import_local("webidl", "webidl_llvm.atz")))
    statements.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    statements.append(builder.let("ui", builder.import_local("ui", editor_ui.FILE)))
    for type_name in UI_TYPES:
        statements.append(builder.let(type_name, builder.field(builder.use("ui"), type_name)))
    # the pointer event kinds
    statements.append(builder.let("types", builder.import_local("types", editor_types.FILE)))
    import_names(
        builder,
        statements,
        "types",
        [
            "pointer_kind_type",
            "pointer_kind_down",
            "pointer_kind_move",
            "pointer_kind_up",
            "pointer_kind_cancel",
            "pointer_type",
        ]
        + [
            "rgb_type",
            "rgba_type",
            "canvas_blend_type",
            "canvas_blend_normal",
            "canvas_blend_difference",
            "f64s_ref",
        ]
        + ["bytes_type", "bytes_ref", "bytes_mut", "bytes_new", "option_f64_some", "option_f64_none"],
    )
    # the canvas's options: its background, the world units per CSS pixel at scale 1 and the blend of the grid and
    # vector layers over the picture
    statements.append(
        builder.let(
            "canvas_options_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    entry("background", builder.use("rgba_type")),
                    entry("units", builder.use("type_f64")),
                    entry("blend", builder.use("canvas_blend_type")),
                ),
            ),
        )
    )
    # the listeners' vec (made before the closures capture the state)
    statements.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    for name, element in VEC_TYPES:
        statements.append(
            builder.let(
                name + "_definition", builder.call(builder.field(builder.use("vec"), "type"), builder.use(element))
            )
        )
        for part in ["type", "new", "ref", "mut"]:
            statements.append(
                builder.let(
                    name + "_" + part,
                    builder.field(builder.use(name + "_definition"), "type" if part == "type" else part),
                )
            )
    # the child interface
    statements.append(builder.let("interface", builder.import_local("interface", iface_lib.FILE)))
    statements.append(
        builder.let(
            "canvas_child_definition",
            builder.call(
                builder.field(builder.use("interface"), "declare"),
                builder.record(
                    entry(
                        "methods",
                        builder.record(
                            *[
                                entry(
                                    method,
                                    builder.record(
                                        entry("arg", builder.use("pointer_type")),
                                        entry("ret", builder.use("type_void")),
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
    for part in ["type", "ref", "mut"]:
        statements.append(
            builder.let(
                "canvas_child_" + part,
                builder.field(builder.use("canvas_child_definition"), part if part != "type" else "type"),
            )
        )
    for prefix, interface in HANDLES:
        statements.append(
            builder.let(
                "handle_" + prefix,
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
                    prefix + "_" + part,
                    builder.field(builder.use("handle_" + prefix), "type" if part == "type" else part),
                )
            )
    editor_ui.hook_options(builder, statements)
    # the resize callback's argument: the observer's entries and the observer (owned handles, released unused)
    statements.append(builder.let("resize_arguments_type", kit.tuple_type(["any_type", "resize_observer_type"])))
    for state_field in CONSTANTS:
        statements.append(
            builder.let(
                "constant_" + state_field,
                builder.call(
                    builder.field(builder.use("webidl"), "const"),
                    builder.record(
                        entry("iface", builder.string("WebGL2RenderingContext")),
                        entry("member", builder.string(state_field)),
                    ),
                ),
            )
        )

    # The resize callback's callable (closure_llvm.atz) over the argument tuple.
    statements.append(builder.let("closure", builder.import_local("closure", closure_lib.FILE)))
    statements.append(
        builder.let(
            "resize_callable_definition",
            builder.call(
                builder.field(builder.use("closure"), "callable"),
                builder.record(
                    entry("arg", builder.use("resize_arguments_type")), entry("ret", builder.use("type_void"))
                ),
            ),
        )
    )
    for part in ["type", "ref", "mut"]:
        statements.append(
            builder.let(
                "resize_callable_" + part,
                builder.field(builder.use("resize_callable_definition"), part if part != "type" else "type"),
            )
        )

    # The resize observer's record (the observer and its callback's function, which owns the closure) and the
    # dependency disconnecting the observer, which the record's destroy runs before releasing them.
    statements.append(builder.let("record", builder.import_local("record", component.RECORD_FILE)))
    statements.append(
        builder.let(
            "host_resize_observer_disconnect",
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
            "resize_struct",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    entry("resize_observer", builder.use("resize_observer_type")),
                    entry("function", builder.use("resize_observer_callback_type")),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "resize_layout", builder.call(builder.field(builder.use("record"), "over"), builder.use("resize_struct"))
        )
    )
    statements.append(builder.let("resize_raw", builder.field(builder.use("resize_layout"), "raw")))
    kit.dependency(
        statements,
        "resize_stop",
        ["observer_record"],
        ["resize_raw"],
        "type_void",
        builder.sequence(
            builder.call(
                builder.lower(builder.use("host_resize_observer_disconnect")),
                builder.field(builder.use("observer_record"), "resize_observer"),
            )
        ),
    )

    # The owned resize record type over the struct and the dependency.
    statements.append(
        builder.let(
            "resize_definition",
            builder.call(
                builder.field(builder.use("record"), "owning"),
                builder.record(
                    entry("struct", builder.use("resize_struct")), entry("drop", builder.use("resize_stop"))
                ),
            ),
        )
    )
    statements.append(builder.let("resize_type", builder.field(builder.use("resize_definition"), "type")))
    statements.append(builder.let("resize_new", builder.field(builder.use("resize_definition"), "new")))

    # The record, the hooks and the dependencies.
    # an extent: a world rectangle, or none
    statements.append(
        builder.let(
            "rectangle_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(field, builder.use("type_f64")) for field in editor_types.RECTANGLE_FIELDS]),
            ),
        )
    )
    statements.append(
        builder.let(
            "rectangle_option_definition",
            builder.call(builder.field(builder.use("option"), "type"), builder.use("rectangle_type")),
        )
    )
    for part in ["type", "some", "none"]:
        statements.append(
            builder.let(
                "rectangle_option_" + part,
                builder.field(builder.use("rectangle_option_definition"), "type" if part == "type" else part),
            )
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
    for name in ["vertex_shader_text", "fragment_shader_text"]:
        statements.append(
            builder.let(
                "c_string_" + name,
                builder.call(
                    builder.field(builder.use("llvm"), "c_string_dependency"),
                    builder.record(
                        entry("name", builder.string(name)), entry("text", builder.field(builder.use("shaders"), name))
                    ),
                ),
            )
        )
    statements.append(builder.let("shared", builder.import_local("shared", "shared_llvm.atz")))
    statements.append(builder.let("cell", builder.import_local("cell", "cell_llvm.atz")))
    statements.append(builder.let("memory", builder.import_local("memory", editor_memory.FILE)))
    component.shared_record(builder, statements, "canvas", FIELDS)
    # the child, shared apart from the state: a pointer closure computes the pointer record under the state's guard,
    # then calls the child with the state released (the child reaches the canvas again)
    component.shared_cell(builder, statements, "child", "canvas_child_type")
    statements.append(
        builder.let(
            "option_pointer_definition",
            builder.call(builder.field(builder.use("option"), "type"), builder.use("pointer_type")),
        )
    )
    for option_part, option_field in [("type", "type"), ("some", "some"), ("none", "none")]:
        statements.append(
            builder.let(
                "option_pointer_" + option_part, builder.field(builder.use("option_pointer_definition"), option_field)
            )
        )
    record(builder, statements, "canvas_component", COMPONENT_FIELDS)
    use = builder.use

    def math_call(function, *arguments):
        return kit.library_call("math", function, *arguments)

    def ui_call(function, *arguments):
        return kit.library_call("ui", function, *arguments)

    def share():
        """Another owner of the canvas's state, for a closure it registers (canvas_new)."""
        return component.share(builder, kit, "canvas", use("canvas_owner"))

    def state_field(name):
        return builder.field(use("canvas"), name)

    def text_string(name):
        return kit.string_constant(name)

    def text_arguments(name):
        return kit.string_arguments(text_string(name))

    def webgl_constant(constant_name):
        return kit.lower_use("constant_" + constant_name)

    def gl():
        return state_field("gl")

    def state_context(name):
        return state_field(name)

    def f64(value):
        return builder.module_builder.as_(value, kit.lower_use("type_f64"))

    def return_payload(option):
        """Returns the payload of the option `option`, a downcast that holds here (none traps)."""
        return builder.match_of(
            option,
            "payload",
            None,
            entry("some", kit.return_(kit.call_method(use("payload"), "move", builder.tuple()))),
            entry("none", trap(builder)),
        )

    # a canvas element (`createElement` yields an `Element`: the canvas is its cast)
    kit.dependency(
        statements,
        "canvas_element_new",
        ["parent"],
        ["node_ref"],
        "canvas_element_type",
        builder.sequence(
            builder.let(
                "element",
                ui_call("element", use("parent"), text_string("text_canvas"), kit.string_constant("text_empty")),
            ),
            return_payload(kit.call("host_as_canvas_element", use("element"))),
        ),
    )

    # The nullable results the canvas needs are never null here (a fresh canvas gives its contexts, a live WebGL
    # context its shaders and uniform locations): a missing one traps.
    kit.dependency(
        statements,
        "canvas_context",
        ["canvas_element", "kind", "length"],
        ["canvas_element_ref", "type_pointer_u8", "type_usize"],
        "any_type",
        builder.match_of(
            kit.call("host_context", use("canvas_element"), use("kind"), use("length"), kit.call("any_none")),
            "payload",
            None,
            entry("some", kit.return_(kit.call_method(use("payload"), "move", builder.tuple()))),
            entry("none", trap(builder)),
        ),
    )
    kit.dependency(
        statements,
        "canvas_shader",
        ["gl", "kind"],
        ["gl_ref", "type_u32"],
        "shader_type",
        builder.match_of(
            kit.call("gl_create_shader", use("gl"), use("kind")),
            "payload",
            None,
            entry("some", kit.return_(kit.call_method(use("payload"), "move", builder.tuple()))),
            entry("none", trap(builder)),
        ),
    )
    kit.dependency(
        statements,
        "canvas_uniform_location",
        ["gl", "program", "name", "length"],
        ["gl_ref", "program_ref", "type_pointer_u8", "type_usize"],
        "uniform_location_type",
        builder.match_of(
            kit.call("gl_uniform_location", use("gl"), use("program"), use("name"), use("length")),
            "payload",
            None,
            entry("some", kit.return_(kit.call_method(use("payload"), "move", builder.tuple()))),
            entry("none", trap(builder)),
        ),
    )

    # The canvas's context of a kind as its interface's handle (`getContext` yields any handle: the context's cast).
    for name, return_type, hook in [
        ("canvas_context_2d", "context_2d_type", "host_as_context_2d"),
        ("canvas_context_gl", "gl_type", "host_as_gl"),
    ]:
        kit.dependency(
            statements,
            name,
            ["canvas_element", "kind", "length"],
            ["canvas_element_ref", "type_pointer_u8", "type_usize"],
            return_type,
            builder.sequence(
                builder.let("any", kit.call("canvas_context", use("canvas_element"), use("kind"), use("length"))),
                return_payload(kit.call(hook, use("any"))),
            ),
        )

    def context(canvas, kind, dependency):
        """The canvas's context of `kind` by the dependency `dependency` (`canvas_context_2d`, `canvas_context_gl`)."""
        return kit.call(dependency, canvas, *text_arguments(kind))

    def shader(gl_context, program, kind, text):
        """Statements compiling a shader and attaching it to `program` (the shader handle released after)."""
        return [
            builder.let("compiled_shader", kit.call("canvas_shader", gl_context, webgl_constant(kind))),
            kit.call(
                "gl_shader_source", gl_context, use("compiled_shader"), kit.c_string(text), kit.c_string_length(text)
            ),
            kit.call("gl_compile_shader", gl_context, use("compiled_shader")),
            kit.call("gl_attach", gl_context, program, use("compiled_shader")),
        ]

    kit.dependency(
        statements,
        "canvas_scale",
        ["canvas"],
        ["canvas_ref"],
        "type_f64",
        builder.return_(kit.value_copy(state_field("scale"), "type_f64")),
    )
    # The area captures the pointer of `event` (a child's drag goes on outside the area).

    # world to CSS pixels of the area
    def area_x(world_x):
        return kit.add(
            kit.multiply(kit.subtract(world_x, state_field("center_x")), state_field("scale")),
            kit.multiply(state_field("area_width"), builder.number(0.5)),
        )

    def area_y(world_y):
        return kit.add(
            kit.multiply(kit.subtract(world_y, state_field("center_y")), state_field("scale")),
            kit.multiply(state_field("area_height"), builder.number(0.5)),
        )

    def world_x_of(pixel_x):
        return kit.add(
            state_field("center_x"),
            kit.divide(
                kit.subtract(pixel_x, kit.multiply(state_field("area_width"), builder.number(0.5))),
                state_field("scale"),
            ),
        )

    def world_y_of(pixel_y):
        return kit.add(
            state_field("center_y"),
            kit.divide(
                kit.subtract(pixel_y, kit.multiply(state_field("area_height"), builder.number(0.5))),
                state_field("scale"),
            ),
        )

    def set_world(context_name):
        """The 2D context drawing in world coordinates."""
        device_scale = kit.multiply(state_field("scale"), state_field("device_pixel_ratio"))
        return kit.call(
            "context_set_transform",
            state_context(context_name),
            device_scale,
            kit.f64(0),
            kit.f64(0),
            device_scale,
            kit.multiply(
                kit.subtract(
                    kit.multiply(state_field("area_width"), builder.number(0.5)),
                    kit.multiply(state_field("center_x"), state_field("scale")),
                ),
                state_field("device_pixel_ratio"),
            ),
            kit.multiply(
                kit.subtract(
                    kit.multiply(state_field("area_height"), builder.number(0.5)),
                    kit.multiply(state_field("center_y"), state_field("scale")),
                ),
                state_field("device_pixel_ratio"),
            ),
        )

    def white(context_name):
        return [
            kit.call("context_stroke_style", state_context(context_name), *text_arguments("text_white")),
            kit.call("context_fill_style", state_context(context_name), *text_arguments("text_white")),
        ]

    # The grid: lines every 1, 2 or 5 times a power of ten millimetres, at least 24 CSS pixels apart; the origin's
    # axes stronger.
    kit.dependency(
        statements,
        "canvas_grid_draw",
        ["canvas"],
        ["canvas_mut"],
        "type_void",
        builder.sequence(
            # the step: down to a power of ten under 24 pixels, then up through 1, 2, 5 to the first at or over
            builder.let("step", kit.f64(1)),
            kit.loop(
                "down",
                kit.if_(
                    kit.less(kit.multiply(use("step"), state_field("scale")), builder.number(24)), kit.break_("down")
                ),
                builder.module_builder.set(use("step"), kit.multiply(use("step"), builder.number(0.1))),
            ),
            kit.loop(
                "pick",
                kit.if_(
                    kit.greater_equal(kit.multiply(use("step"), state_field("scale")), builder.number(24)),
                    kit.break_("pick"),
                ),
                kit.if_else(
                    kit.less(
                        kit.multiply(kit.multiply(use("step"), builder.number(2)), state_field("scale")),
                        builder.number(24),
                    ),
                    kit.if_else(
                        kit.less(
                            kit.multiply(kit.multiply(use("step"), builder.number(5)), state_field("scale")),
                            builder.number(24),
                        ),
                        builder.module_builder.set(use("step"), kit.multiply(use("step"), builder.number(10))),
                        builder.module_builder.set(use("step"), kit.multiply(use("step"), builder.number(5))),
                    ),
                    builder.module_builder.set(use("step"), kit.multiply(use("step"), builder.number(2))),
                ),
            ),
            set_world("grid_context"),
            *white("grid_context"),
            kit.call("context_alpha", state_context("grid_context"), kit.f64(0.25)),
            kit.call(
                "context_line_width", state_context("grid_context"), kit.divide(builder.number(1), state_field("scale"))
            ),
            builder.let("x0", world_x_of(kit.f64(0))),
            builder.let("x1", world_x_of(state_field("area_width"))),
            builder.let("y0", world_y_of(kit.f64(0))),
            builder.let("y1", world_y_of(state_field("area_height"))),
            kit.call("context_begin", state_context("grid_context")),
            builder.let("grid_x", kit.multiply(kit.floor(kit.divide(use("x0"), use("step"))), use("step"))),
            kit.loop(
                "vertical",
                kit.if_(kit.greater(use("grid_x"), use("x1")), kit.break_("vertical")),
                kit.call("context_move", state_context("grid_context"), use("grid_x"), use("y0")),
                kit.call("context_line", state_context("grid_context"), use("grid_x"), use("y1")),
                builder.module_builder.set(use("grid_x"), kit.add(use("grid_x"), use("step"))),
            ),
            builder.let("grid_y", kit.multiply(kit.floor(kit.divide(use("y0"), use("step"))), use("step"))),
            kit.loop(
                "horizontal",
                kit.if_(kit.greater(use("grid_y"), use("y1")), kit.break_("horizontal")),
                kit.call("context_move", state_context("grid_context"), use("x0"), use("grid_y")),
                kit.call("context_line", state_context("grid_context"), use("x1"), use("grid_y")),
                builder.module_builder.set(use("grid_y"), kit.add(use("grid_y"), use("step"))),
            ),
            kit.call("context_stroke", state_context("grid_context")),
            kit.call("context_alpha", state_context("grid_context"), kit.f64(0.6)),
            kit.call("context_begin", state_context("grid_context")),
            kit.call("context_move", state_context("grid_context"), kit.f64(0), use("y0")),
            kit.call("context_line", state_context("grid_context"), kit.f64(0), use("y1")),
            kit.call("context_move", state_context("grid_context"), use("x0"), kit.f64(0)),
            kit.call("context_line", state_context("grid_context"), use("x1"), kit.f64(0)),
            kit.call("context_stroke", state_context("grid_context")),
            kit.call("context_alpha", state_context("grid_context"), kit.f64(1)),
        ),
    )
    # The area's CSS size and the device pixel ratio, as they are now (the observer's callback, and a fit before the
    # first observation).
    kit.dependency(
        statements,
        "canvas_measure",
        ["canvas"],
        ["canvas_mut"],
        "type_void",
        builder.sequence(
            builder.let(
                "window", builder.call(builder.lower(builder.field(builder.use("webidl"), "global")), builder.tuple())
            ),
            kit.set(state_field("device_pixel_ratio"), kit.call("host_device_pixel_ratio", use("window"))),
            kit.set(state_field("area_width"), f64(kit.call("host_client_width", state_field("element")))),
            kit.set(state_field("area_height"), f64(kit.call("host_client_height", state_field("element")))),
        ),
    )
    kit.dependency(
        statements,
        "canvas_begin",
        ["canvas"],
        ["canvas_mut"],
        "type_void",
        builder.sequence(
            builder.let(
                "window", builder.call(builder.lower(builder.field(builder.use("webidl"), "global")), builder.tuple())
            ),
            kit.set(state_field("device_pixel_ratio"), kit.call("host_device_pixel_ratio", use("window"))),
            builder.let(
                "device_width",
                kit.truncate(kit.ceil(kit.multiply(state_field("area_width"), state_field("device_pixel_ratio")))),
            ),
            builder.let(
                "device_height",
                kit.truncate(kit.ceil(kit.multiply(state_field("area_height"), state_field("device_pixel_ratio")))),
            ),
            kit.if_(
                kit.or_(
                    kit.not_equal(use("device_width"), state_field("device_width")),
                    kit.not_equal(use("device_height"), state_field("device_height")),
                ),
                kit.set(state_field("device_width"), use("device_width")),
                kit.set(state_field("device_height"), use("device_height")),
                *[
                    builder.sequence(
                        kit.call(
                            "host_set_width",
                            state_field(canvas_name),
                            kit.call_method(use("device_width"), "wrap", kit.lower_use("type_u32")),
                        ),
                        kit.call(
                            "host_set_height",
                            state_field(canvas_name),
                            kit.call_method(use("device_height"), "wrap", kit.lower_use("type_u32")),
                        ),
                    )
                    for canvas_name in ["grid_canvas", "gl_canvas", "overlay_canvas"]
                ],
                kit.call("context_line_cap", state_context("overlay_context"), *text_arguments("text_round")),
                kit.call("context_line_join", state_context("overlay_context"), *text_arguments("text_round")),
            ),
            *[
                builder.sequence(
                    kit.call("context_reset", state_context(context_name)),
                    kit.call(
                        "context_clear",
                        state_context(context_name),
                        kit.f64(0),
                        kit.f64(0),
                        f64(state_field("device_width")),
                        f64(state_field("device_height")),
                    ),
                )
                for context_name in ["grid_context", "overlay_context"]
            ],
            kit.call(
                "gl_viewport",
                gl(),
                builder.number(0),
                builder.number(0),
                state_field("device_width"),
                state_field("device_height"),
            ),
            kit.call(
                "gl_clear_color", gl(), builder.number(0), builder.number(0), builder.number(0), builder.number(0)
            ),
            kit.call("gl_clear", gl(), webgl_constant("COLOR_BUFFER_BIT")),
            kit.if_(state_field("grid_on"), kit.call("canvas_grid_draw", use("canvas"))),
            set_world("overlay_context"),
        ),
    )

    def hex_push(buffer, channel):
        """Pushes the channel (0..1) as two hex digits."""
        return ui_call(
            "hex_byte",
            buffer,
            kit.truncate(
                kit.add(
                    kit.multiply(math_call("math_clamp", channel, kit.f64(0), kit.f64(1)), builder.number(255)),
                    builder.number(0.5),
                )
            ),
        )

    # A colour as CSS text (`#rrggbb` for three channels, `#rrggbbaa` for four) in a byte buffer.
    kit.dependency(
        statements,
        "canvas_css",
        ["buffer", "red", "green", "blue", "opacity"],
        ["bytes_mut", "type_f64", "type_f64", "type_f64", "type_f64"],
        "type_void",
        builder.sequence(
            kit.call_method(
                use("buffer"), "push", builder.module_builder.as_(builder.number(35), kit.lower_use("type_u8"))
            ),
            hex_push(use("buffer"), use("red")),
            hex_push(use("buffer"), use("green")),
            hex_push(use("buffer"), use("blue")),
            kit.if_(kit.less(use("opacity"), kit.f64(1)), hex_push(use("buffer"), use("opacity"))),
        ),
    )
    # The vector layer's style for what follows: the colour (stroke and fill), the line width in world units and
    # the blend of the drawing over the layer.
    kit.dependency(
        statements,
        "canvas_style",
        ["canvas", "color", "width", "blend"],
        ["canvas_mut", "rgba_type", "type_f64", "canvas_blend_type"],
        "type_void",
        builder.sequence(
            builder.let("buffer", kit.call("bytes_new", builder.tuple())),
            kit.call(
                "canvas_css",
                use("buffer"),
                *[builder.module_builder.field(use("color"), builder.number(i)) for i in range(4)],
            ),
            kit.call(
                "context_stroke_style",
                state_context("overlay_context"),
                *kit.string_arguments(kit.bytes_string(use("buffer"))),
            ),
            kit.call(
                "context_fill_style",
                state_context("overlay_context"),
                *kit.string_arguments(kit.bytes_string(use("buffer"))),
            ),
            kit.call("context_alpha", state_context("overlay_context"), kit.f64(1)),
            kit.call(
                "context_line_width", state_context("overlay_context"), kit.divide(use("width"), state_field("scale"))
            ),
            builder.match_of(
                use("blend"),
                "_",
                None,
                entry(
                    "normal",
                    kit.call(
                        "context_composite", state_context("overlay_context"), *text_arguments("text_source_over")
                    ),
                ),
                entry(
                    "difference",
                    kit.call("context_composite", state_context("overlay_context"), *text_arguments("text_difference")),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "canvas_rectangle",
        ["canvas", "x0", "y0", "x1", "y1", "fill"],
        ["canvas_mut", "type_f64", "type_f64", "type_f64", "type_f64", "type_bool"],
        "type_void",
        builder.sequence(
            kit.call("context_begin", state_context("overlay_context")),
            kit.call(
                "context_rectangle",
                state_context("overlay_context"),
                use("x0"),
                use("y0"),
                kit.subtract(use("x1"), use("x0")),
                kit.subtract(use("y1"), use("y0")),
            ),
            kit.if_else(
                use("fill"),
                kit.call("context_fill", state_context("overlay_context"), kit.call("option_bytes_none")),
                kit.call("context_stroke", state_context("overlay_context")),
            ),
        ),
    )
    # A polygon over `pts` (x, y pairs; fewer than two points draw nothing), closed.
    kit.dependency(
        statements,
        "canvas_polygon",
        ["canvas", "coordinates", "fill"],
        ["canvas_mut", "f64s_ref", "type_bool"],
        "type_void",
        builder.sequence(
            builder.let("count", kit.divide(builder.field(use("coordinates"), "len"), builder.number(2))),
            kit.if_(kit.less(use("count"), builder.number(2)), kit.return_()),
            kit.call("context_begin", state_context("overlay_context")),
            kit.call(
                "context_move",
                state_context("overlay_context"),
                kit.call_method(use("coordinates"), "at", builder.number(0)),
                kit.call_method(use("coordinates"), "at", builder.number(1)),
            ),
            kit.for_(
                "i",
                kit.number(1, "type_usize"),
                use("count"),
                "points",
                kit.call(
                    "context_line",
                    state_context("overlay_context"),
                    kit.call_method(use("coordinates"), "at", kit.multiply(use("i"), builder.number(2))),
                    kit.call_method(
                        use("coordinates"), "at", kit.add(kit.multiply(use("i"), builder.number(2)), builder.number(1))
                    ),
                ),
            ),
            kit.call("context_close", state_context("overlay_context")),
            kit.if_else(
                use("fill"),
                kit.call("context_fill", state_context("overlay_context"), kit.call("option_bytes_none")),
                kit.call("context_stroke", state_context("overlay_context")),
            ),
        ),
    )
    # Text at a world position, in device pixels (unscaled: the transform is reset for it, then restored).
    kit.dependency(
        statements,
        "canvas_text",
        ["canvas", "x", "y", "text"],
        ["canvas_mut", "type_f64", "type_f64", "string_type"],
        "type_void",
        builder.sequence(
            builder.let(
                "pixel_x",
                kit.add(
                    kit.multiply(kit.subtract(use("x"), state_field("center_x")), state_field("scale")),
                    kit.multiply(state_field("area_width"), builder.number(0.5)),
                ),
            ),
            builder.let(
                "pixel_y",
                kit.add(
                    kit.multiply(kit.subtract(use("y"), state_field("center_y")), state_field("scale")),
                    kit.multiply(state_field("area_height"), builder.number(0.5)),
                ),
            ),
            kit.call("context_reset", state_context("overlay_context")),
            kit.call(
                "context_set_transform",
                state_context("overlay_context"),
                state_field("device_pixel_ratio"),
                kit.f64(0),
                kit.f64(0),
                state_field("device_pixel_ratio"),
                kit.f64(0),
                kit.f64(0),
            ),
            kit.call("context_font", state_context("overlay_context"), *text_arguments("text_font")),
            kit.call(
                "context_fill_text",
                state_context("overlay_context"),
                *kit.string_arguments(use("text")),
                use("pixel_x"),
                use("pixel_y"),
                kit.call("option_f64_none"),
            ),
            set_world("overlay_context"),
        ),
    )
    kit.dependency(
        statements,
        "canvas_line",
        ["canvas", "x0", "y0", "x1", "y1"],
        ["canvas_mut", "type_f64", "type_f64", "type_f64", "type_f64"],
        "type_void",
        builder.sequence(
            kit.call("context_begin", state_context("overlay_context")),
            kit.call("context_move", state_context("overlay_context"), use("x0"), use("y0")),
            kit.call("context_line", state_context("overlay_context"), use("x1"), use("y1")),
            kit.call("context_stroke", state_context("overlay_context")),
        ),
    )
    kit.dependency(
        statements,
        "canvas_circle",
        ["canvas", "x", "y", "radius", "fill"],
        ["canvas_mut", "type_f64", "type_f64", "type_f64", "type_bool"],
        "type_void",
        builder.sequence(
            kit.call("context_begin", state_context("overlay_context")),
            kit.call(
                "context_arc",
                state_context("overlay_context"),
                use("x"),
                use("y"),
                use("radius"),
                kit.f64(0),
                kit.f64(6.283185307179586),
                kit.call("option_bool_none"),
            ),
            kit.if_else(
                use("fill"),
                kit.call("context_fill", state_context("overlay_context"), kit.call("option_bytes_none")),
                kit.call("context_stroke", state_context("overlay_context")),
            ),
        ),
    )
    # A path: `canvas_move` starts it at a point, `canvas_line_to` extends it, `canvas_stroke` strokes it.
    kit.dependency(
        statements,
        "canvas_move",
        ["canvas", "x", "y"],
        ["canvas_mut", "type_f64", "type_f64"],
        "type_void",
        builder.sequence(
            kit.call("context_begin", state_context("overlay_context")),
            kit.call("context_move", state_context("overlay_context"), use("x"), use("y")),
        ),
    )
    kit.dependency(
        statements,
        "canvas_line_to",
        ["canvas", "x", "y"],
        ["canvas_mut", "type_f64", "type_f64"],
        "type_void",
        kit.call("context_line", state_context("overlay_context"), use("x"), use("y")),
    )
    kit.dependency(
        statements,
        "canvas_stroke",
        ["canvas"],
        ["canvas_mut"],
        "type_void",
        kit.call("context_stroke", state_context("overlay_context")),
    )
    kit.dependency(
        statements,
        "canvas_texture_new",
        ["canvas"],
        ["canvas_mut"],
        "texture_type",
        builder.sequence(
            builder.let("texture", kit.call("gl_create_texture", gl())),
            kit.call("gl_bind_texture", gl(), webgl_constant("TEXTURE_2D"), kit.call("texture_some", use("texture"))),
            kit.call(
                "gl_texture_parameter",
                gl(),
                webgl_constant("TEXTURE_2D"),
                webgl_constant("TEXTURE_MIN_FILTER"),
                webgl_constant("LINEAR_MIPMAP_LINEAR"),
            ),
            kit.call(
                "gl_texture_parameter",
                gl(),
                webgl_constant("TEXTURE_2D"),
                webgl_constant("TEXTURE_MAG_FILTER"),
                webgl_constant("LINEAR"),
            ),
            kit.call(
                "gl_texture_parameter",
                gl(),
                webgl_constant("TEXTURE_2D"),
                webgl_constant("TEXTURE_WRAP_S"),
                webgl_constant("CLAMP_TO_EDGE"),
            ),
            kit.call(
                "gl_texture_parameter",
                gl(),
                webgl_constant("TEXTURE_2D"),
                webgl_constant("TEXTURE_WRAP_T"),
                webgl_constant("CLAMP_TO_EDGE"),
            ),
            builder.return_(kit.call_method(use("texture"), "move", builder.tuple())),
        ),
    )

    def pixels_checked():
        """Statements binding `byte_count` to the byte length (a `usize`) of `image_width` by `image_height` RGBA8
        pixels (GL's i32 dimensions: a negative one traps, the rest `wrap` losslessly); `pixels` holding another traps
        (the GL call reads exactly `byte_count` bytes from it)."""
        return [
            kit.if_(
                kit.or_(
                    kit.less(use("image_width"), builder.number(0)), kit.less(use("image_height"), builder.number(0))
                ),
                trap(builder),
            ),
            builder.let(
                "byte_count",
                kit.multiply(
                    kit.multiply(
                        kit.wrap(use("image_width"), "type_usize"), kit.wrap(use("image_height"), "type_usize")
                    ),
                    builder.number(4),
                ),
            ),
            kit.if_(kit.not_equal(builder.field(use("pixels"), "len"), use("byte_count")), trap(builder)),
        ]

    kit.dependency(
        statements,
        "canvas_texture_set",
        ["canvas", "texture", "image_width", "image_height", "pixels"],
        ["canvas_mut", "texture_ref", "type_i32", "type_i32", "bytes_ref"],
        "type_void",
        builder.sequence(
            *pixels_checked(),
            kit.call("gl_bind_texture", gl(), webgl_constant("TEXTURE_2D"), kit.call("texture_some", use("texture"))),
            kit.call(
                "gl_texture_image",
                gl(),
                webgl_constant("TEXTURE_2D"),
                builder.number(0),
                webgl_constant("RGBA"),
                use("image_width"),
                use("image_height"),
                builder.number(0),
                webgl_constant("RGBA"),
                webgl_constant("UNSIGNED_BYTE"),
                kit.call(
                    "option_bytes_some",
                    builder.tuple(builder.field(kit.bytes_string(use("pixels")), "data"), use("byte_count")),
                ),
            ),
            kit.call("gl_mipmap", gl(), webgl_constant("TEXTURE_2D")),
        ),
    )

    # A rectangle of a texture's pixels replaced (RGBA8 rows, `image_width` wide), at (x, y) of a texture
    # `canvas_texture_set` filled.
    kit.dependency(
        statements,
        "canvas_texture_sub_image",
        ["canvas", "texture", "x", "y", "image_width", "image_height", "pixels"],
        ["canvas_mut", "texture_ref", "type_i32", "type_i32", "type_i32", "type_i32", "bytes_ref"],
        "type_void",
        builder.sequence(
            *pixels_checked(),
            kit.call("gl_bind_texture", gl(), webgl_constant("TEXTURE_2D"), kit.call("texture_some", use("texture"))),
            kit.call(
                "gl_texture_sub_image",
                gl(),
                webgl_constant("TEXTURE_2D"),
                builder.number(0),
                use("x"),
                use("y"),
                use("image_width"),
                use("image_height"),
                webgl_constant("RGBA"),
                webgl_constant("UNSIGNED_BYTE"),
                kit.call(
                    "option_bytes_some",
                    builder.tuple(builder.field(kit.bytes_string(use("pixels")), "data"), use("byte_count")),
                ),
            ),
            kit.call("gl_mipmap", gl(), webgl_constant("TEXTURE_2D")),
        ),
    )

    def clip_x(world_x):
        return kit.subtract(
            kit.multiply(kit.divide(area_x(world_x), state_field("area_width")), builder.number(2)), builder.number(1)
        )

    def clip_y(world_y):
        return kit.subtract(
            builder.number(1), kit.multiply(kit.divide(area_y(world_y), state_field("area_height")), builder.number(2))
        )

    def f32(value):
        return kit.call_method(value, "to_float", kit.lower_use("type_f32"))

    kit.dependency(
        statements,
        "canvas_image",
        ["canvas", "texture", "x0", "y0", "x1", "y1", "alpha"],
        ["canvas_mut", "texture_ref", "type_f64", "type_f64", "type_f64", "type_f64", "type_f64"],
        "type_void",
        builder.sequence(
            kit.call("gl_bind_texture", gl(), webgl_constant("TEXTURE_2D"), kit.call("texture_some", use("texture"))),
            kit.call(
                "gl_uniform4f",
                gl(),
                kit.call("uniform_location_some", state_field("rectangle_uniform")),
                f32(clip_x(use("x0"))),
                f32(clip_y(use("y0"))),
                f32(clip_x(use("x1"))),
                f32(clip_y(use("y1"))),
            ),
            kit.call(
                "gl_uniform1f", gl(), kit.call("uniform_location_some", state_field("alpha_uniform")), f32(use("alpha"))
            ),
            kit.call("gl_draw", gl(), webgl_constant("TRIANGLE_STRIP"), builder.number(0), builder.number(4)),
        ),
    )

    # The pointer record of the event `event` as a `kind` event: the child's view of it (world and device positions,
    # button, stylus channels, time, modifiers).
    def given(value):
        """A double attribute `value` the DOM gave as an option: none when it is NaN (an attribute the device or the
        browser does not have). A valued block: the attribute is read once, then the option is the block's return.
        """
        return target_builder.body(
            builder,
            builder.let("raw", value),
            target_builder.return_method(
                builder,
                kit.if_else(
                    kit.not_equal(use("raw"), use("raw")),
                    kit.call("option_f64_none", builder.tuple()),
                    kit.call("option_f64_some", use("raw")),
                ),
            ),
        )

    def pointer_record(mouse_event, pointer_event):
        """The pointer record of the event `mouse_event` (a `MouseEvent` borrow) as a `kind` event, its pen readings
        from `pointer_event` (a `PointerEvent` borrow of the same event; None: a mouse event has none)."""

        def pen(reader):
            return reader(pointer_event) if pointer_event is not None else kit.call("option_f64_none", builder.tuple())

        return builder.return_(
            builder.module_builder.as_(
                builder.record(
                    entry("kind", use("kind")),
                    entry("x", world_x_of(use("offset_x"))),
                    entry("y", world_y_of(use("offset_y"))),
                    entry("px", use("offset_x")),
                    entry("py", use("offset_y")),
                    entry(
                        "button",
                        builder.module_builder.as_(kit.call("host_button", mouse_event), kit.lower_use("type_i32")),
                    ),
                    entry("pressure", pen(lambda pointer_event: given(f64(kit.call("host_pressure", pointer_event))))),
                    entry(
                        "tilt_x",
                        pen(
                            lambda pointer_event: kit.call(
                                "option_f64_some", kit.to_f64(kit.call("host_tilt_x", pointer_event))
                            )
                        ),
                    ),
                    entry(
                        "tilt_y",
                        pen(
                            lambda pointer_event: kit.call(
                                "option_f64_some", kit.to_f64(kit.call("host_tilt_y", pointer_event))
                            )
                        ),
                    ),
                    entry(
                        "twist",
                        pen(
                            lambda pointer_event: kit.call(
                                "option_f64_some", kit.to_f64(kit.call("host_twist", pointer_event))
                            )
                        ),
                    ),
                    entry(
                        "tangential", pen(lambda pointer_event: given(f64(kit.call("host_tangential", pointer_event))))
                    ),
                    entry("altitude", pen(lambda pointer_event: given(kit.call("host_altitude", pointer_event)))),
                    entry("azimuth", pen(lambda pointer_event: given(kit.call("host_azimuth", pointer_event)))),
                    entry("width", pen(lambda pointer_event: given(kit.call("host_width", pointer_event)))),
                    entry("height", pen(lambda pointer_event: given(kit.call("host_height", pointer_event)))),
                    entry("time", kit.call("host_time", mouse_event)),
                    entry("shift", kit.call("host_shift", mouse_event)),
                    entry("control", kit.call("host_control", mouse_event)),
                    entry("alt", kit.call("host_alt", mouse_event)),
                ),
                kit.lower_use("pointer_type"),
            )
        )

    # a pointer event's record (`canvas_event`) and a mouse event's (`canvas_event_mouse`, a double click: no pen
    # readings)
    for name, event_type, pen_event in [
        ("canvas_event", "pointer_event_ref", use("event")),
        ("canvas_event_mouse", "mouse_ref", None),
    ]:
        kit.dependency(
            statements,
            name,
            ["canvas", "event", "kind"],
            ["canvas_ref", event_type, "pointer_kind_type"],
            "pointer_type",
            builder.sequence(
                builder.let("offset_x", kit.call("host_offset_x", use("event"))),
                builder.let("offset_y", kit.call("host_offset_y", use("event"))),
                pointer_record(use("event"), pen_event),
            ),
        )
    # The visible world rectangle.
    kit.dependency(
        statements,
        "canvas_view",
        ["canvas"],
        ["canvas_ref"],
        "rectangle_type",
        builder.return_(
            kit.make(
                "rectangle_type",
                x0=world_x_of(kit.f64(0)),
                y0=world_y_of(kit.f64(0)),
                x1=world_x_of(state_field("area_width")),
                y1=world_y_of(state_field("area_height")),
            )
        ),
    )
    kit.dependency(
        statements,
        "canvas_pointer",
        ["canvas", "event", "kind"],
        ["canvas_mut", "pointer_event_ref", "pointer_kind_type"],
        "type_bool",
        builder.sequence(
            builder.let("client_x", f64(kit.call("host_client_x", use("event")))),
            builder.let("client_y", f64(kit.call("host_client_y", use("event")))),
            kit.if_(
                kit.equal(use("kind"), constant(builder, kit, "pointer_kind", "down")),
                builder.let(
                    "button",
                    builder.module_builder.as_(kit.call("host_button", use("event")), kit.lower_use("type_i32")),
                ),
                kit.if_(
                    kit.and_(
                        kit.not_equal(use("button"), builder.number(1)), kit.not_equal(use("button"), builder.number(2))
                    ),
                    kit.return_(kit.boolean(False)),
                ),
                kit.set(state_field("panning"), kit.boolean(True)),
                kit.set(state_field("pan_x"), use("client_x")),
                kit.set(state_field("pan_y"), use("client_y")),
                kit.call("host_capture", state_field("overlay_canvas"), kit.call("host_pointer_id", use("event"))),
                ui_call("prevent", use("event")),
                kit.return_(kit.boolean(True)),
            ),
            kit.if_(kit.not_(state_field("panning")), kit.return_(kit.boolean(False))),
            # a cancelled pointer ends the pan where it is (the event's position means nothing)
            kit.if_(
                kit.equal(use("kind"), constant(builder, kit, "pointer_kind", "cancel")),
                kit.set(state_field("panning"), kit.boolean(False)),
                kit.return_(kit.boolean(True)),
            ),
            kit.set(
                state_field("center_x"),
                kit.subtract(
                    state_field("center_x"),
                    kit.divide(kit.subtract(use("client_x"), state_field("pan_x")), state_field("scale")),
                ),
            ),
            kit.set(
                state_field("center_y"),
                kit.subtract(
                    state_field("center_y"),
                    kit.divide(kit.subtract(use("client_y"), state_field("pan_y")), state_field("scale")),
                ),
            ),
            kit.set(state_field("pan_x"), use("client_x")),
            kit.set(state_field("pan_y"), use("client_y")),
            kit.if_(
                kit.equal(use("kind"), constant(builder, kit, "pointer_kind", "up")),
                kit.set(state_field("panning"), kit.boolean(False)),
            ),
            builder.return_(kit.boolean(True)),
        ),
    )
    kit.dependency(
        statements,
        "canvas_wheel",
        ["canvas", "event"],
        ["canvas_mut", "wheel_ref"],
        "type_void",
        builder.sequence(
            ui_call("prevent", use("event")),
            builder.let("delta_y", kit.call("host_delta_y", use("event"))),
            # lines and pages as about 16 and 400 pixels
            builder.let(
                "mode", kit.call_method(kit.call("host_delta_mode", use("event")), "wrap", kit.lower_use("type_i32"))
            ),
            kit.if_(
                kit.equal(use("mode"), builder.number(1)),
                builder.module_builder.set(use("delta_y"), kit.multiply(use("delta_y"), builder.number(16))),
            ),
            kit.if_(
                kit.equal(use("mode"), builder.number(2)),
                builder.module_builder.set(use("delta_y"), kit.multiply(use("delta_y"), builder.number(400))),
            ),
            builder.let("offset_x", kit.call("host_offset_x", use("event"))),
            builder.let("offset_y", kit.call("host_offset_y", use("event"))),
            builder.let("world_x", world_x_of(use("offset_x"))),
            builder.let("world_y", world_y_of(use("offset_y"))),
            builder.let("factor", math_call("math_exp", kit.multiply(use("delta_y"), builder.number(-0.0015)))),
            kit.set(
                state_field("scale"),
                math_call(
                    "math_clamp", kit.multiply(state_field("scale"), use("factor")), kit.f64(0.01), kit.f64(10000)
                ),
            ),
            kit.set(
                state_field("center_x"),
                kit.subtract(
                    use("world_x"),
                    kit.divide(
                        kit.subtract(use("offset_x"), kit.multiply(state_field("area_width"), builder.number(0.5))),
                        state_field("scale"),
                    ),
                ),
            ),
            kit.set(
                state_field("center_y"),
                kit.subtract(
                    use("world_y"),
                    kit.divide(
                        kit.subtract(use("offset_y"), kit.multiply(state_field("area_height"), builder.number(0.5))),
                        state_field("scale"),
                    ),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "canvas_recenter",
        ["canvas"],
        ["canvas_mut"],
        "type_void",
        builder.sequence(
            kit.set(state_field("center_x"), kit.f64(0)),
            kit.set(state_field("center_y"), kit.f64(0)),
            kit.set(state_field("scale"), state_field("unit_scale")),
        ),
    )
    kit.dependency(
        statements,
        "canvas_fit",
        ["canvas", "rectangle"],
        ["canvas_mut", "rectangle_option_type"],
        "type_void",
        builder.sequence(
            builder.let("x0", kit.f64(0)),
            builder.let("y0", kit.f64(0)),
            builder.let("x1", kit.f64(0)),
            builder.let("y1", kit.f64(0)),
            builder.match_of(
                use("rectangle"),
                "extent",
                None,
                entry(
                    "some",
                    builder.sequence(
                        *[
                            builder.module_builder.set(use(name), builder.field(use("extent"), name))
                            for name in editor_types.RECTANGLE_FIELDS
                        ]
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            kit.if_(
                kit.or_(kit.less_equal(use("x1"), use("x0")), kit.less_equal(use("y1"), use("y0"))),
                kit.call("canvas_recenter", use("canvas")),
                kit.return_(),
            ),
            kit.call("canvas_measure", use("canvas")),
            kit.set(state_field("center_x"), kit.multiply(kit.add(use("x0"), use("x1")), builder.number(0.5))),
            kit.set(state_field("center_y"), kit.multiply(kit.add(use("y0"), use("y1")), builder.number(0.5))),
            kit.set(
                state_field("scale"),
                kit.multiply(
                    kit.fmin(
                        kit.divide(state_field("area_width"), kit.subtract(use("x1"), use("x0"))),
                        kit.divide(state_field("area_height"), kit.subtract(use("y1"), use("y0"))),
                    ),
                    builder.number(0.9),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "canvas_grid",
        ["canvas"],
        ["canvas_mut"],
        "type_void",
        kit.set(state_field("grid_on"), kit.not_(state_field("grid_on"))),
    )
    # The canvas's closures (editor_ui's `event_callable`), each owning a share of its state (the pointer ones a share
    # of the child too): the toolbar's change its view; the listeners' pan (`canvas_pointer`, else the child gets the
    # event), zoom, suppress the context menu and pass double clicks on. Each holds the state's writer for its own work
    # only: the child is called with it released. The event is released after.
    captured_state = builder.field(builder.use("self"), "canvas")

    def with_canvas(*statements):
        """`statements` with `canvas` the state's record (its writer held until they end)."""
        return builder.sequence(*component.guarded(builder, kit, "canvas", captured_state, "canvas"), *statements)

    def pointer_of(event, kind, panned=None, record="canvas_event"):
        """Statements leaving the block `__pointer_block` with none when the canvas takes the event for its own pan
        (`panned` the kind it checks, when given), and the option of the pointer record of the event `event` as a `kind`
        event (`record`: `canvas_event` of a pointer event, `canvas_event_mouse` of a mouse event); both over the
        state's record `canvas` (its guard held by the caller)."""
        statements = []
        if panned is not None:
            statements.append(
                kit.if_(
                    kit.call(
                        "canvas_pointer",
                        use("canvas"),
                        builder.use("arg"),
                        constant(builder, kit, "pointer_kind", panned),
                    ),
                    builder.module_builder.return_to("__pointer_block", kit.call("option_pointer_none")),
                )
            )
        return statements, kit.call(
            "option_pointer_some", kit.call(record, use("canvas"), event, constant(builder, kit, "pointer_kind", kind))
        )

    def to_child(method, option):
        """The child's `method` with the pointer record `option` holds (nothing for none), the child's writer held."""
        return builder.match_of(
            option,
            "__pointer",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.let(
                        "__child_guard",
                        kit.call(
                            "child_write_guard",
                            builder.call(
                                builder.field(builder.field(builder.use("self"), "child"), "get"), builder.tuple()
                            ),
                        ),
                    ),
                    builder.call(
                        builder.field(
                            builder.call(builder.field(use("__child_guard"), "get"), builder.tuple()), method
                        ),
                        use("__pointer"),
                    ),
                ),
            ),
            entry("none", builder.sequence()),
        )

    def phased(method, kind, panned=None, before=(), record="canvas_event"):
        """The pointer record computed under the state's guard (`before` statements there first), then the child's
        `method` with the state released."""
        statements, value = pointer_of(builder.use("arg"), kind, panned, record)
        return builder.sequence(
            builder.let(
                "__pointer_record",
                builder.module_builder.labeled(
                    "__pointer_block",
                    builder.sequence(
                        *component.guarded(builder, kit, "canvas", captured_state, "canvas"),
                        *statements,
                        *before,
                        builder.module_builder.return_to("__pointer_block", value),
                    ),
                ),
            ),
            to_child(method, use("__pointer_record")),
        )

    def coalesced():
        """The child's `move` once per coalesced event of the move `arg` (the event itself when it carries none),
        unless the canvas took the move for its pan."""

        def one(event):
            _, value = pointer_of(event, "move")
            return builder.sequence(
                builder.let(
                    "__pointer_record",
                    builder.module_builder.labeled(
                        "__pointer_block",
                        builder.sequence(
                            *component.guarded(builder, kit, "canvas", captured_state, "canvas"),
                            builder.module_builder.return_to("__pointer_block", value),
                        ),
                    ),
                ),
                to_child("move", use("__pointer_record")),
            )

        return builder.sequence(
            builder.let(
                "__panned",
                builder.module_builder.labeled(
                    "__pan_block",
                    builder.sequence(
                        *component.guarded(builder, kit, "canvas", captured_state, "canvas"),
                        builder.module_builder.return_to(
                            "__pan_block",
                            kit.call(
                                "canvas_pointer",
                                use("canvas"),
                                builder.use("arg"),
                                constant(builder, kit, "pointer_kind", "move"),
                            ),
                        ),
                    ),
                ),
            ),
            kit.if_(
                kit.not_(use("__panned")),
                builder.let("sequence", kit.call("host_coalesced", builder.use("arg"))),
                # the hooks' u32 count and index are wasm32's `usize`
                builder.let("count", kit.call("host_sequence_length", use("sequence"))),
                kit.if_else(
                    kit.equal(use("count"), builder.number(0)),
                    one(builder.use("arg")),
                    kit.for_(
                        "i",
                        kit.number(0, "type_usize"),
                        use("count"),
                        "coalesced",
                        builder.let("coalesced_handle", kit.call("host_sequence_get", use("sequence"), use("i"))),
                        # a sequence's element is any handle: borrowed as the PointerEvent the spec's
                        # `getCoalescedEvents` yields (none traps)
                        builder.match_of(
                            kit.call("host_ref_pointer_event", use("coalesced_handle")),
                            "coalesced_event",
                            None,
                            entry("some", one(use("coalesced_event"))),
                            entry("none", trap(builder)),
                        ),
                    ),
                ),
            ),
        )

    # (closure, body, whether it shares the child); the callable is the closure's event's (`CLOSURE_CALLABLES`: a
    # pointer event's, a double click's mouse event, a wheel event; a toolbar button's click an `Event`)
    closures = [
        ("recenter_make", with_canvas(kit.call("canvas_recenter", use("canvas"))), False),
        ("grid_make", with_canvas(kit.call("canvas_grid", use("canvas"))), False),
        # a press the child gets captures the pointer, so its moves and release reach the child too
        (
            "down_make",
            phased(
                "down",
                "down",
                "down",
                [
                    kit.call(
                        "host_capture",
                        builder.field(use("canvas"), "overlay_canvas"),
                        kit.call("host_pointer_id", builder.use("arg")),
                    )
                ],
            ),
            True,
        ),
        ("move_make", coalesced(), True),
        ("up_make", phased("up", "up", "up"), True),
        # a cancelled pointer (the browser took it: a gesture, a lost capture) ends what it was doing, as a release
        ("cancel_make", phased("up", "up", "cancel"), True),
        ("dblclick_make", phased("dblclick", "down", record="canvas_event_mouse"), True),
        ("wheel_make", with_canvas(kit.call("canvas_wheel", use("canvas"), builder.use("arg"))), False),
        ("context_menu_make", ui_call("prevent", builder.use("arg")), False),
    ]
    POINTER = {name for name, _, child in closures if child}
    for name, body, child in closures:
        capture = [entry("canvas", builder.use("canvas_type"))] + (
            [entry("child", builder.use("child_type"))] if child else []
        )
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
                        entry("callable", builder.use("resize_callable_type")),
                        entry("capture", builder.record(entry("canvas", builder.use("canvas_type")))),
                        entry(
                            "body",
                            builder.stage(
                                builder.sequence(
                                    with_canvas(kit.call("canvas_measure", use("canvas"))), ui_call("invalidate")
                                )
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
        captures = [entry("canvas", share())]
        if name in POINTER:
            captures.append(entry("child", component.share(builder, kit, "child", use("child_owner"))))
        return component.closure(builder, kit, name, builder.record(*captures))

    kit.dependency(
        statements,
        "canvas_new",
        ["parent", "fit", "child", "options"],
        ["node_ref", "event_callable_type", "canvas_child_type", "canvas_options_type"],
        "canvas_component_type",
        builder.sequence(
            ui_call("style", use("parent"), text_string("text_css")),
            builder.let(
                "element", ui_call("element", use("parent"), text_string("text_div"), text_string("class_canvas"))
            ),
            # the background as an inline style
            builder.sequence(
                builder.let("css", kit.call("bytes_new", builder.tuple())),
                *[
                    kit.call_method(
                        use("css"), "push", builder.module_builder.as_(builder.number(byte), kit.lower_use("type_u8"))
                    )
                    for byte in b"background: "
                ],
                kit.call(
                    "canvas_css",
                    use("css"),
                    *[
                        builder.module_builder.field(builder.field(use("options"), "background"), builder.number(i))
                        for i in range(4)
                    ],
                ),
                kit.call(
                    "host_set_attribute",
                    use("element"),
                    *text_arguments("text_style"),
                    *kit.string_arguments(kit.bytes_string(use("css"))),
                ),
            ),
            *[
                builder.let(canvas_name, kit.call("canvas_element_new", use("element")))
                for canvas_name in ["grid_canvas", "gl_canvas", "overlay_canvas"]
            ],
            # the grid and vector layers blend over the picture as the options say
            builder.match_of(
                builder.field(use("options"), "blend"),
                "_",
                None,
                entry("normal", builder.sequence()),
                entry(
                    "difference",
                    builder.sequence(
                        *[
                            kit.call(
                                "host_set_attribute",
                                use(canvas_name),
                                *text_arguments("text_style"),
                                *text_arguments("text_blend_css"),
                            )
                            for canvas_name in ["grid_canvas", "overlay_canvas"]
                        ]
                    ),
                ),
            ),
            builder.let(
                "toolbar", ui_call("element", use("element"), text_string("text_div"), text_string("class_toolbar"))
            ),
            builder.let("grid_context", context(use("grid_canvas"), "text_2d", "canvas_context_2d")),
            builder.let("overlay_context", context(use("overlay_canvas"), "text_2d", "canvas_context_2d")),
            builder.let("gl", context(use("gl_canvas"), "text_webgl2", "canvas_context_gl")),
            kit.call("context_line_cap", use("overlay_context"), *text_arguments("text_round")),
            kit.call("context_line_join", use("overlay_context"), *text_arguments("text_round")),
            # The tile program.
            builder.let("program", kit.call("gl_create_program", use("gl"))),
            *shader(use("gl"), use("program"), "VERTEX_SHADER", "c_string_vertex_shader_text"),
            *shader(use("gl"), use("program"), "FRAGMENT_SHADER", "c_string_fragment_shader_text"),
            kit.call("gl_link", use("gl"), use("program")),
            kit.call("gl_use", use("gl"), kit.call("program_some", use("program"))),
            builder.let(
                "rectangle_uniform",
                kit.call("canvas_uniform_location", use("gl"), use("program"), *text_arguments("text_u_rect")),
            ),
            builder.let(
                "alpha_uniform",
                kit.call("canvas_uniform_location", use("gl"), use("program"), *text_arguments("text_u_alpha")),
            ),
            # the sampler reads texture unit 0, where `canvas_image` binds the texture
            builder.let(
                "texture_uniform",
                kit.call("canvas_uniform_location", use("gl"), use("program"), *text_arguments("text_u_tex")),
            ),
            kit.call("gl_uniform1i", use("gl"), kit.call("uniform_location_some", use("texture_uniform")), kit.i32(0)),
            kit.call("gl_enable", use("gl"), webgl_constant("BLEND")),
            kit.call("gl_blend", use("gl"), webgl_constant("ONE"), webgl_constant("ONE_MINUS_SRC_ALPHA")),
            builder.let(
                "child_owner",
                component.shared_value(builder, kit, "child", kit.call_method(use("child"), "move", builder.tuple())),
            ),
            builder.let(
                "canvas_owner",
                component.shared_new(
                    builder,
                    kit,
                    "canvas",
                    [
                        *[(field, kit.call_method(use(field), "move", builder.tuple())) for field, _ in MADE_FIELDS],
                        ("grid_on", kit.boolean(True)),
                        ("panning", kit.boolean(False)),
                        ("device_width", kit.i32(0)),
                        ("device_height", kit.i32(0)),
                        ("area_width", kit.f64(0)),
                        ("area_height", kit.f64(0)),
                        ("device_pixel_ratio", kit.f64(1)),
                        ("center_x", kit.f64(0)),
                        ("center_y", kit.f64(0)),
                        ("scale", kit.divide(builder.number(1), builder.field(use("options"), "units"))),
                        ("pan_x", kit.f64(0)),
                        ("pan_y", kit.f64(0)),
                        ("unit_scale", kit.divide(builder.number(1), builder.field(use("options"), "units"))),
                    ],
                ),
            ),
            # the listeners and the toolbar's buttons over closures sharing the state (the area and the element
            # reached under the state's guard, released before the record is made)
            builder.let("listeners", kit.call("listeners_new", builder.tuple())),
            builder.sequence(
                *component.guarded(builder, kit, "canvas", use("canvas_owner"), "canvas"),
                *[
                    kit.call_method(
                        use("listeners"),
                        "push",
                        ui_call("listen_" + LISTENED[event], state_field("overlay_canvas"), closure(event + "_make")),
                    )
                    for event in LISTENED
                ],
            ),
            # the resize observer on the area, owned with its callback (disconnected when the canvas drops)
            builder.let(
                "resize_closure", builder.call(kit.lower_use("resize_make"), builder.record(entry("canvas", share())))
            ),
            builder.let(
                "resize_callback",
                kit.call(
                    "host_resize_observer_callback",
                    kit.library_call(
                        "closure", "callback_of", kit.call_method(use("resize_closure"), "move", builder.tuple())
                    ),
                ),
            ),
            builder.let("resize_observer", kit.call("host_resize_observer_new", use("resize_callback"))),
            builder.sequence(
                *component.guarded(builder, kit, "canvas", use("canvas_owner"), "canvas"),
                kit.call(
                    "host_resize_observer_observe", use("resize_observer"), state_field("element"), kit.call("any_none")
                ),
            ),
            builder.let(
                "resize_record",
                kit.call(
                    "resize_new",
                    builder.record(
                        entry("resize_observer", kit.call_method(use("resize_observer"), "move", builder.tuple())),
                        entry("function", kit.call_method(use("resize_callback"), "move", builder.tuple())),
                    ),
                ),
            ),
            # the toolbar's buttons (`fit` is the editor's callable, taken owned), then the component record once
            builder.let(
                "recenter_button",
                ui_call("button", use("toolbar"), text_string("text_recenter"), closure("recenter_make")),
            ),
            builder.let(
                "fit_button",
                ui_call(
                    "button",
                    use("toolbar"),
                    text_string("text_fit"),
                    kit.call_method(use("fit"), "move", builder.tuple()),
                ),
            ),
            builder.let(
                "grid_button", ui_call("button", use("toolbar"), text_string("text_grid"), closure("grid_make"))
            ),
            builder.return_(
                kit.call(
                    "canvas_component_make",
                    builder.record(
                        entry("listeners", kit.call_method(use("listeners"), "move", builder.tuple())),
                        *[
                            entry(button, kit.call_method(use(button + "_button"), "move", builder.tuple()))
                            for button in ["recenter", "fit", "grid"]
                        ],
                        entry("resize", kit.call_method(use("resize_record"), "move", builder.tuple())),
                        entry("state", kit.call_method(use("canvas_owner"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    kit.finish(statements)
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
