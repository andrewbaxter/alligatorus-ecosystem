"""web-wiggle.atz: a WebGL2 demo on the llvm target (wasm32, browser) drawing a wiggling square via glsl shaders and
a std140 uniform block (webgl-uniforms.atz: `llvm_block` lays the block out in memory, `glsl_block` declares it in the
fragment shader). The frame callback is a closure (closure-llvm.atz) without captures, owned by its callback handle
(`callback_of` moves it in); the window, context and callback handles live in the one global, a static block holding
an option of the owned state record (none until `_start` sets it; the page keeps it for its lifetime)."""

from ..target_builder import int_as
from ..collections import closure as closure_library
from ..collections import record as record_library
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish

BLOCK = "uniforms"
SIZE_CENTIMETERS = 3.0


def _glsl_member(builder, name):
    return builder.lower(builder.field(builder.use("glsl"), name))


def _glsl_builtin(builder, name, argument):
    return builder.call(builder.lower(builder.field(builder.use("glsl"), "builtins", name)), argument)


def _glsl_builtin_tuple(builder, name, *arguments):
    return builder.call(builder.lower(builder.field(builder.use("glsl"), "builtins", name)), builder.tuple(*arguments))


def block_fields(builder):
    return builder.tuple(
        builder.tuple(builder.string("time"), builder.field(builder.use("glsl"), "float")),
        builder.tuple(builder.string("resolution"), builder.field(builder.use("glsl"), "vec2")),
    )


def shader_setup(builder):
    setup = []
    setup.append(builder.let("glsl", builder.import_local("glsl", "glsl-es-3.00.atz")))
    setup.append(builder.let("vertex_shader", builder.call(builder.field(builder.use("glsl"), "new"), builder.tuple())))
    setup.append(
        builder.let("fragment_shader", builder.call(builder.field(builder.use("glsl"), "new"), builder.tuple()))
    )
    setup.append(
        builder.let(
            "main_type",
            builder.call(
                builder.field(builder.use("glsl"), "function"),
                builder.record(
                    builder.entry("parameters", builder.list_new(builder.module_builder.eval_type())),
                    builder.entry("return_type", builder.field(builder.use("glsl"), "void")),
                ),
            ),
        )
    )
    return setup


def shaders(builder, out):
    vertex_id = builder.lower(builder.use("gl_VertexID"))
    vertex_body = builder.stage(
        builder.sequence(
            builder.let(
                "vertex_x",
                builder.module_builder.operator_sub(
                    builder.call(
                        builder.field(
                            builder.module_builder.operator_shl(
                                builder.module_builder.operator_and(vertex_id, builder.number(1)), builder.number(2)
                            ),
                            "to_float",
                        ),
                        _glsl_member(builder, "float"),
                    ),
                    builder.number(1),
                ),
            ),
            builder.let(
                "vertex_y",
                builder.module_builder.operator_sub(
                    builder.call(
                        builder.field(
                            builder.module_builder.operator_shl(
                                builder.module_builder.operator_and(vertex_id, builder.number(2)), builder.number(1)
                            ),
                            "to_float",
                        ),
                        _glsl_member(builder, "float"),
                    ),
                    builder.number(1),
                ),
            ),
            builder.module_builder.set(
                builder.lower(builder.use("gl_Position")),
                builder.module_builder.as_(
                    builder.tuple(
                        builder.use("vertex_x"), builder.use("vertex_y"), builder.number(0), builder.number(1)
                    ),
                    _glsl_member(builder, "vec4"),
                ),
            ),
        )
    )
    shader_block = builder.lower(builder.use("shader_block"))
    fragment_coordinate = builder.lower(builder.use("gl_FragCoord"))
    on_square_x = builder.field(builder.use("on_square"), "x")
    on_square_y = builder.field(builder.use("on_square"), "y")
    half = builder.number(0.5)
    perimeter_top = builder.module_builder.operator_mul(
        builder.module_builder.operator_add(on_square_x, builder.number(1)), half
    )
    perimeter_right = builder.module_builder.operator_add(
        builder.module_builder.operator_mul(
            builder.module_builder.operator_add(builder.module_builder.operator_neg(on_square_y), builder.number(1)),
            half,
        ),
        builder.number(1),
    )
    perimeter_bottom = builder.module_builder.operator_add(
        builder.module_builder.operator_mul(
            builder.module_builder.operator_add(builder.module_builder.operator_neg(on_square_x), builder.number(1)),
            half,
        ),
        builder.number(2),
    )
    perimeter_left = builder.module_builder.operator_add(
        builder.module_builder.operator_mul(builder.module_builder.operator_add(on_square_y, builder.number(1)), half),
        builder.number(3),
    )
    fragment_body = builder.stage(
        builder.sequence(
            builder.let(
                "position",
                builder.module_builder.operator_sub(
                    builder.module_builder.operator_mul(
                        builder.module_builder.operator_div(
                            builder.field(fragment_coordinate, "xy"), builder.field(shader_block, "resolution")
                        ),
                        builder.number(2),
                    ),
                    builder.number(1),
                ),
            ),
            builder.let("magnitude", _glsl_builtin(builder, "abs", builder.use("position"))),
            builder.let(
                "square_distance",
                _glsl_builtin_tuple(
                    builder,
                    "max",
                    builder.field(builder.use("magnitude"), "x"),
                    builder.field(builder.use("magnitude"), "y"),
                ),
            ),
            builder.let(
                "on_square",
                builder.module_builder.operator_div(builder.use("position"), builder.use("square_distance")),
            ),
            builder.let(
                "perimeter",
                builder.if_else(
                    builder.module_builder.operator_ge(
                        builder.field(builder.use("magnitude"), "y"), builder.field(builder.use("magnitude"), "x")
                    ),
                    builder.if_else(
                        builder.module_builder.operator_gt(
                            builder.field(builder.use("position"), "y"), builder.number(0)
                        ),
                        perimeter_top,
                        perimeter_bottom,
                    ),
                    builder.if_else(
                        builder.module_builder.operator_gt(
                            builder.field(builder.use("position"), "x"), builder.number(0)
                        ),
                        perimeter_right,
                        perimeter_left,
                    ),
                ),
            ),
            builder.let(
                "wave",
                builder.module_builder.operator_mul(
                    _glsl_builtin(
                        builder,
                        "sin",
                        builder.module_builder.operator_sub(
                            builder.module_builder.operator_mul(
                                builder.use("perimeter"), builder.number(6.283185307179586)
                            ),
                            builder.module_builder.operator_mul(builder.field(shader_block, "time"), builder.number(3)),
                        ),
                    ),
                    builder.number(0.05),
                ),
            ),
            builder.let(
                "edge_distance",
                builder.module_builder.operator_sub(
                    builder.use("square_distance"),
                    builder.module_builder.operator_add(builder.use("wave"), builder.number(0.6)),
                ),
            ),
            builder.let("antialias_width", _glsl_builtin(builder, "fwidth", builder.use("edge_distance"))),
            builder.let(
                "coverage",
                _glsl_builtin_tuple(
                    builder,
                    "smoothstep",
                    builder.module_builder.operator_neg(builder.use("antialias_width")),
                    builder.use("antialias_width"),
                    builder.use("edge_distance"),
                ),
            ),
            builder.module_builder.set(
                builder.lower(builder.use("color")),
                builder.module_builder.as_(
                    builder.tuple(
                        _glsl_builtin_tuple(
                            builder,
                            "mix",
                            builder.module_builder.as_(builder.number(0), _glsl_member(builder, "vec3")),
                            builder.module_builder.as_(builder.number(0.5), _glsl_member(builder, "vec3")),
                            builder.use("coverage"),
                        ),
                        builder.number(1),
                    ),
                    _glsl_member(builder, "vec4"),
                ),
            ),
        )
    )
    for builtin_name in ["gl_VertexID", "gl_Position", "gl_FragCoord"]:
        out.append(
            builder.let(
                builtin_name,
                builder.call(
                    builder.field(builder.use("glsl"), "gl_function"),
                    builder.record(builder.entry("name", builder.string(builtin_name))),
                ),
            )
        )
    out.append(
        builder.let(
            "color",
            builder.call(
                builder.field(builder.use("glsl"), "out_function"),
                builder.record(
                    builder.entry("module", builder.use("fragment_shader")),
                    builder.entry("name", builder.string("color")),
                    builder.entry("type", builder.field(builder.use("glsl"), "vec4")),
                ),
            ),
        )
    )
    out.append(
        builder.call(
            builder.field(builder.use("glsl"), "export_function"),
            builder.record(
                builder.entry("module", builder.use("vertex_shader")),
                builder.entry("name", builder.string("main")),
                builder.entry("parameters", builder.tuple()),
                builder.entry("type", builder.use("main_type")),
                builder.entry("body", vertex_body),
            ),
        )
    )
    out.append(
        builder.call(
            builder.field(builder.use("glsl"), "export_function"),
            builder.record(
                builder.entry("module", builder.use("fragment_shader")),
                builder.entry("name", builder.string("main")),
                builder.entry("parameters", builder.tuple()),
                builder.entry("type", builder.use("main_type")),
                builder.entry("body", fragment_body),
            ),
        )
    )


BODY_STYLE = "margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:#808080"
CANVAS_STYLE = "width:" + str(int(SIZE_CENTIMETERS)) + "cm;height:" + str(int(SIZE_CENTIMETERS)) + "cm"

TEXTS = [
    ("text_canvas", "canvas"),
    ("text_style", "style"),
    ("text_body_style", BODY_STYLE),
    ("text_canvas_style", CANVAS_STYLE),
    ("text_webgl2", "webgl2"),
    ("text_block", BLOCK + "_block"),
]

HANDLES = [
    ("program_handle", "WebGLProgram"),
    ("buffer_handle", "WebGLBuffer"),
    ("window_handle", "Window"),
    ("gl_handle", "WebGL2RenderingContext"),
    ("callback_handle", "FrameRequestCallback"),
]

# The state's fields: the window, the context and the frame callback's handle, by their handle types.
STATE = [("window", "window_handle"), ("gl", "gl_handle"), ("callback", "callback_handle")]

HOOKS = [
    ("hook_document", "get", "Window", "document"),
    ("hook_body", "get", "Document", "body"),
    ("hook_create", "op", "Document", "createElement"),
    ("hook_set_attribute", "op", "Element", "setAttribute"),
    ("hook_append", "op", "Node", "appendChild"),
    ("hook_device_pixel_ratio", "get", "Window", "devicePixelRatio"),
    ("hook_client_width", "get", "Element", "clientWidth"),
    ("hook_width", "set", "HTMLCanvasElement", "width"),
    ("hook_height", "set", "HTMLCanvasElement", "height"),
    ("hook_get_context", "op", "HTMLCanvasElement", "getContext"),
    # the context `getContext` yields (any handle: a union) as the WebGL2 context it is, checked by the JS side
    ("hook_as_gl", "cast", "WebGL2RenderingContext", ""),
    ("hook_as_canvas", "cast", "HTMLCanvasElement", ""),
    ("hook_request_animation_frame", "op", "Window", "requestAnimationFrame"),
    ("hook_frame_callback", "callback", "FrameRequestCallback", ""),
    ("hook_create_shader", "op", "WebGL2RenderingContext", "createShader"),
    ("hook_shader_source", "op", "WebGL2RenderingContext", "shaderSource"),
    ("hook_compile_shader", "op", "WebGL2RenderingContext", "compileShader"),
    ("hook_create_program", "op", "WebGL2RenderingContext", "createProgram"),
    ("hook_attach", "op", "WebGL2RenderingContext", "attachShader"),
    ("hook_link", "op", "WebGL2RenderingContext", "linkProgram"),
    ("hook_use_program", "op", "WebGL2RenderingContext", "useProgram"),
    ("hook_create_buffer", "op", "WebGL2RenderingContext", "createBuffer"),
    ("hook_bind_buffer", "op", "WebGL2RenderingContext", "bindBuffer"),
    ("hook_bind_buffer_base", "op", "WebGL2RenderingContext", "bindBufferBase"),
    ("hook_block_index", "op", "WebGL2RenderingContext", "getUniformBlockIndex"),
    ("hook_block_binding", "op", "WebGL2RenderingContext", "uniformBlockBinding"),
    ("hook_viewport", "op", "WebGL2RenderingContext", "viewport"),
    ("hook_buffer_data", "op", "WebGL2RenderingContext", "bufferData#1"),
    ("hook_draw_arrays", "op", "WebGL2RenderingContext", "drawArrays"),
    ("constant_vertex_shader", "const", "WebGL2RenderingContext", "VERTEX_SHADER"),
    ("constant_fragment_shader", "const", "WebGL2RenderingContext", "FRAGMENT_SHADER"),
    ("constant_uniform_buffer", "const", "WebGL2RenderingContext", "UNIFORM_BUFFER"),
    ("constant_dynamic_draw", "const", "WebGL2RenderingContext", "DYNAMIC_DRAW"),
    ("constant_triangles", "const", "WebGL2RenderingContext", "TRIANGLES"),
]


def _byte_count(builder, text):
    return builder.sequence(
        builder.let("__count", builder.record(builder.entry("value", builder.int_of(0)))),
        builder.foreach(
            builder.call(builder.module_builder.eval_str_utf8(), text),
            "_",
            builder.increment(builder.field(builder.use("__count"), "value")),
        ),
        builder.return_(builder.field(builder.use("__count"), "value")),
    )


def module(builder):
    top = []
    kit = Kit(builder)
    kit.bind(top)
    use = builder.use
    top.append(builder.let("llvm_module", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("closure", builder.import_local("closure", closure_library.FILE)))
    top.append(builder.let("record", builder.import_local("record", record_library.FILE)))
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl-llvm.atz")))
    top.append(platform_let(builder))
    top.append(builder.let("uniforms", builder.import_local("uniforms", "webgl-uniforms.atz")))
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    top.append(builder.let("start_function_type", kit.function_type([], "type_void")))
    top.append(
        builder.let(
            "frame_callback_type",
            builder.field(
                builder.call(
                    builder.field(use("closure"), "callable"),
                    builder.record(builder.entry("arg", use("type_f64")), builder.entry("ret", use("type_void"))),
                ),
                "type",
            ),
        )
    )
    # the options of the hooks' optional arguments: a text, any handle
    top.append(
        builder.let(
            "option_bytes",
            builder.call(builder.field(use("option"), "type"), builder.field(use("webidl"), "bytes_type")),
        )
    )
    top.append(builder.let("any_handle", builder.call(builder.field(use("webidl"), "handle_any"), builder.tuple())))
    for name, interface in HANDLES:
        top.append(builder.let(name, builder.call(builder.field(use("webidl"), "handle"), builder.string(interface))))
    top.extend(shader_setup(builder))
    for bind, function, module_ in [
        ("shader_block", "glsl_block", "fragment_shader"),
        ("memory_block", "llvm_block", "llvm_module"),
    ]:
        top.append(
            builder.let(
                bind,
                builder.call(
                    builder.field(use("uniforms"), function),
                    builder.record(
                        builder.entry("module", use(module_)),
                        builder.entry("name", builder.string(BLOCK)),
                        builder.entry("fields", block_fields(builder)),
                    ),
                ),
            )
        )
    shaders(builder, top)
    for name, shader in [("vertex_", "vertex_shader"), ("fragment_", "fragment_shader")]:
        top.append(
            builder.let(name + "text", builder.field(builder.call_method_no_argument(use(shader), "render"), "glsl"))
        )
        top.append(
            builder.let(
                name + "source",
                builder.call(
                    kit.llvm("c_string_dependency"),
                    builder.record(
                        builder.entry("name", builder.string(name + "source")),
                        builder.entry("text", use(name + "text")),
                    ),
                ),
            )
        )
        top.append(builder.let(name + "length", _byte_count(builder, use(name + "text"))))
    for bind, text in TEXTS:
        kit.text(top, bind, text)
    # The state: the window, the context and the frame callback's handle, owned; the global holds an option of it.
    top.append(
        builder.let(
            "state_record",
            builder.call(
                builder.field(use("record"), "type"),
                builder.record(
                    builder.entry(
                        "fields",
                        builder.record(
                            *[builder.entry(field, builder.field(use(handle), "type")) for field, handle in STATE]
                        ),
                    )
                ),
            ),
        )
    )
    top.append(builder.let("state_new", builder.field(use("state_record"), "new")))
    top.append(
        builder.let(
            "state_option",
            builder.call(builder.field(use("option"), "type"), builder.field(use("state_record"), "type")),
        )
    )
    top.append(
        builder.let(
            "cell_struct",
            builder.call(
                kit.llvm("record"), builder.record(builder.entry("state", builder.field(use("state_option"), "type")))
            ),
        )
    )
    top.append(
        builder.let(
            "cell_raw", builder.field(builder.call(builder.field(use("record"), "over"), use("cell_struct")), "raw")
        )
    )
    top.append(
        builder.let(
            "cell",
            builder.call(
                kit.llvm("allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("cell")), builder.entry("type", use("cell_struct"))
                ),
            ),
        )
    )
    for bind, kind, interface, member in HOOKS:
        top.append(
            builder.let(
                bind,
                builder.call(
                    builder.field(use("webidl"), kind),
                    builder.record(
                        builder.entry("iface", builder.string(interface)),
                        builder.entry("member", builder.string(member)),
                    ),
                ),
            )
        )

    def text(name):
        """The text dependency `name` as a hook's text argument: (ptr(u8), its byte count)."""
        return [kit.c_string(name), builder.number(len(dict(TEXTS)[name].encode()))]

    def cell():
        """The global's place: the option of the state."""
        return builder.field(builder.module_builder.as_(kit.global_pointer("cell"), kit.lower_use("cell_raw")), "state")

    def must(option, name, *rest):
        """`rest` with `name` bound to the payload of the option `option` (a nullable result that is never null here;
        none traps)."""
        return builder.match_of(
            option,
            name,
            None,
            builder.entry("some", builder.sequence(*rest)),
            builder.entry("none", builder.call(kit.lower_field("llvm", "trap"), builder.tuple())),
        )

    pixels = use("pixels")
    memory_block = builder.lower(use("memory_block"))
    start = builder.sequence(
        builder.let("window", builder.call(kit.lower_field("webidl", "global"), builder.tuple())),
        builder.let("document", kit.call("hook_document", use("window"))),
        must(
            kit.call("hook_body", use("document")),
            "body",
            kit.call("hook_set_attribute", use("body"), *text("text_style"), *text("text_body_style")),
            # `createElement` yields an `Element`: the canvas's handle is its cast
            builder.let(
                "element", kit.call("hook_create", use("document"), *text("text_canvas"), kit.none("option_bytes"))
            ),
            must(
                kit.call("hook_as_canvas", use("element")),
                "canvas",
                kit.call("hook_set_attribute", use("canvas"), *text("text_style"), *text("text_canvas_style")),
                kit.call("hook_append", use("body"), use("canvas")),
                builder.let("device_pixel_ratio", kit.call("hook_device_pixel_ratio", use("window"))),
                builder.let("client_width", kit.call("hook_client_width", use("canvas"))),
                builder.let(
                    "pixels", kit.truncate(kit.multiply(kit.to_f64(use("client_width")), use("device_pixel_ratio")))
                ),
                kit.call("hook_width", use("canvas"), int_as(builder, pixels, kit.lower_use("type_u32"))),
                kit.call("hook_height", use("canvas"), int_as(builder, pixels, kit.lower_use("type_u32"))),
                must(
                    kit.call("hook_get_context", use("canvas"), *text("text_webgl2"), kit.none("any_handle")),
                    "context",
                    must(
                        kit.call("hook_as_gl", use("context")),
                        "gl",
                        must(
                            kit.call("hook_create_shader", use("gl"), kit.lower_use("constant_vertex_shader")),
                            "vertex_shader_handle",
                            kit.call(
                                "hook_shader_source",
                                use("gl"),
                                use("vertex_shader_handle"),
                                kit.c_string("vertex_source"),
                                builder.lower(use("vertex_length")),
                            ),
                            kit.call("hook_compile_shader", use("gl"), use("vertex_shader_handle")),
                            must(
                                kit.call("hook_create_shader", use("gl"), kit.lower_use("constant_fragment_shader")),
                                "fragment_shader_handle",
                                kit.call(
                                    "hook_shader_source",
                                    use("gl"),
                                    use("fragment_shader_handle"),
                                    kit.c_string("fragment_source"),
                                    builder.lower(use("fragment_length")),
                                ),
                                kit.call("hook_compile_shader", use("gl"), use("fragment_shader_handle")),
                                builder.let("program", kit.call("hook_create_program", use("gl"))),
                                kit.call("hook_attach", use("gl"), use("program"), use("vertex_shader_handle")),
                                kit.call("hook_attach", use("gl"), use("program"), use("fragment_shader_handle")),
                                kit.call("hook_link", use("gl"), use("program")),
                                kit.call("hook_use_program", use("gl"), kit.some("program_handle", use("program"))),
                                builder.let("buffer", kit.call("hook_create_buffer", use("gl"))),
                                kit.call(
                                    "hook_bind_buffer",
                                    use("gl"),
                                    kit.lower_use("constant_uniform_buffer"),
                                    kit.some("buffer_handle", use("buffer")),
                                ),
                                kit.call(
                                    "hook_bind_buffer_base",
                                    use("gl"),
                                    kit.lower_use("constant_uniform_buffer"),
                                    builder.number(0),
                                    kit.some("buffer_handle", use("buffer")),
                                ),
                                builder.let(
                                    "block_index",
                                    kit.call("hook_block_index", use("gl"), use("program"), *text("text_block")),
                                ),
                                kit.call(
                                    "hook_block_binding",
                                    use("gl"),
                                    use("program"),
                                    use("block_index"),
                                    builder.number(0),
                                ),
                                kit.call(
                                    "hook_viewport", use("gl"), builder.number(0), builder.number(0), pixels, pixels
                                ),
                                builder.module_builder.set(
                                    builder.field(memory_block, "resolution"),
                                    builder.tuple(
                                        builder.call(builder.field(pixels, "to_float"), kit.lower_use("type_f32")),
                                        builder.call(builder.field(pixels, "to_float"), kit.lower_use("type_f32")),
                                    ),
                                ),
                                # The frame closure moves into the callback's handle; the handle, the window and the
                                # context outlive `_start`: they move into the state the global holds.
                                builder.let("frame", builder.call(kit.lower_use("frame_make"), builder.record())),
                                builder.let(
                                    "callback",
                                    kit.call(
                                        "hook_frame_callback",
                                        builder.call(
                                            kit.lower_field("closure", "callback_of"),
                                            builder.call(builder.field(use("frame"), "move"), builder.tuple()),
                                        ),
                                    ),
                                ),
                                kit.call("hook_request_animation_frame", use("window"), use("callback")),
                                builder.let(
                                    "state",
                                    builder.call(
                                        kit.lower_use("state_new"),
                                        builder.record(
                                            *[
                                                builder.entry(
                                                    field,
                                                    builder.call(builder.field(use(field), "move"), builder.tuple()),
                                                )
                                                for field, _ in STATE
                                            ]
                                        ),
                                    ),
                                ),
                                kit.set(
                                    cell(),
                                    builder.call(
                                        kit.lower_field("state_option", "some"),
                                        builder.call(builder.field(use("state"), "move"), builder.tuple()),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    frame = builder.sequence(
        builder.module_builder.set(
            builder.field(memory_block, "time"),
            builder.call(
                builder.field(kit.multiply(use("arg"), builder.number(0.001)), "to_float"), kit.lower_use("type_f32")
            ),
        ),
        # the state, borrowed from the global (set before the first frame runs)
        builder.match_of(
            cell(),
            "state",
            None,
            builder.entry(
                "some",
                builder.sequence(
                    kit.call(
                        "hook_buffer_data",
                        builder.field(use("state"), "gl"),
                        kit.lower_use("constant_uniform_buffer"),
                        kit.some(
                            "option_bytes",
                            builder.tuple(
                                kit.cast(builder.field(memory_block, "pointer"), "type_pointer_u8"),
                                builder.field(memory_block, "size"),
                            ),
                        ),
                        kit.lower_use("constant_dynamic_draw"),
                    ),
                    kit.call(
                        "hook_draw_arrays",
                        builder.field(use("state"), "gl"),
                        kit.lower_use("constant_triangles"),
                        builder.number(0),
                        builder.number(3),
                    ),
                    kit.call(
                        "hook_request_animation_frame",
                        builder.field(use("state"), "window"),
                        builder.field(use("state"), "callback"),
                    ),
                ),
            ),
            builder.entry("none", builder.call(kit.lower_field("llvm", "trap"), builder.tuple())),
        ),
    )
    # the frame: a closure without captures (the window and callback handles are in the global's state)
    top.append(
        builder.let(
            "frame_make",
            builder.field(
                builder.call(
                    builder.field(use("closure"), "new"),
                    builder.record(
                        builder.entry("callable", use("frame_callback_type")),
                        builder.entry("capture", builder.record()),
                        builder.entry("body", builder.stage(frame)),
                    ),
                ),
                "make",
            ),
        )
    )
    top.append(
        builder.call(
            builder.field(builder.use("platform"), "main_function"),
            builder.record(
                builder.entry("module", use("llvm_module")),
                builder.entry("parameters", builder.tuple()),
                builder.entry("type", use("start_function_type")),
                builder.entry("body", builder.stage(start)),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
