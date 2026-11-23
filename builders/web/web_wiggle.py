"""web-wiggle.atz: a WebGL2 demo on the llvm target (wasm32, browser) drawing a wiggling square via glsl shaders and
a std140 uniform block (webgl-uniforms.atz: `llvm_fn` lays the block out in memory, `glsl_fn` declares it in the
fragment shader). The frame callback is a closure (closure-llvm.atz) without captures, owned by its callback handle
(`callback_of` moves it in); the window, context and callback handles live in the one global, a static block holding
an option of the owned state record (none until `_start` sets it; the page keeps it for its lifetime)."""

from ..target_mb import int_as
from ..collections import closure as closure_library
from ..collections import record as record_library
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish

BLOCK = "u"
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
    setup.append(builder.let("vs", builder.call(builder.field(builder.use("glsl"), "new"), builder.tuple())))
    setup.append(builder.let("fs", builder.call(builder.field(builder.use("glsl"), "new"), builder.tuple())))
    setup.append(
        builder.let(
            "main_t",
            builder.call(
                builder.field(builder.use("glsl"), "fn"),
                builder.record(
                    builder.entry("params", builder.list_new(builder.module_builder.eval_type())),
                    builder.entry("ret", builder.field(builder.use("glsl"), "void")),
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
                "x",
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
                "y",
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
                    builder.tuple(builder.use("x"), builder.use("y"), builder.number(0), builder.number(1)),
                    _glsl_member(builder, "vec4"),
                ),
            ),
        )
    )
    shader_block = builder.lower(builder.use("u"))
    fragment_coordinate = builder.lower(builder.use("gl_FragCoord"))
    on_square_x = builder.field(builder.use("q"), "x")
    on_square_y = builder.field(builder.use("q"), "y")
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
                "p",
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
            builder.let("a", _glsl_builtin(builder, "abs", builder.use("p"))),
            builder.let(
                "d",
                _glsl_builtin_tuple(
                    builder, "max", builder.field(builder.use("a"), "x"), builder.field(builder.use("a"), "y")
                ),
            ),
            builder.let("q", builder.module_builder.operator_div(builder.use("p"), builder.use("d"))),
            builder.let(
                "s",
                builder.if_else(
                    builder.module_builder.operator_ge(
                        builder.field(builder.use("a"), "y"), builder.field(builder.use("a"), "x")
                    ),
                    builder.if_else(
                        builder.module_builder.operator_gt(builder.field(builder.use("p"), "y"), builder.number(0)),
                        perimeter_top,
                        perimeter_bottom,
                    ),
                    builder.if_else(
                        builder.module_builder.operator_gt(builder.field(builder.use("p"), "x"), builder.number(0)),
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
                            builder.module_builder.operator_mul(builder.use("s"), builder.number(6.283185307179586)),
                            builder.module_builder.operator_mul(builder.field(shader_block, "time"), builder.number(3)),
                        ),
                    ),
                    builder.number(0.05),
                ),
            ),
            builder.let(
                "dist",
                builder.module_builder.operator_sub(
                    builder.use("d"), builder.module_builder.operator_add(builder.use("wave"), builder.number(0.6))
                ),
            ),
            builder.let("aa", _glsl_builtin(builder, "fwidth", builder.use("dist"))),
            builder.let(
                "cov",
                _glsl_builtin_tuple(
                    builder,
                    "smoothstep",
                    builder.module_builder.operator_neg(builder.use("aa")),
                    builder.use("aa"),
                    builder.use("dist"),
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
                            builder.use("cov"),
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
                    builder.field(builder.use("glsl"), "gl_fn"),
                    builder.record(builder.entry("name", builder.string(builtin_name))),
                ),
            )
        )
    out.append(
        builder.let(
            "color",
            builder.call(
                builder.field(builder.use("glsl"), "out_fn"),
                builder.record(
                    builder.entry("mod", builder.use("fs")),
                    builder.entry("name", builder.string("color")),
                    builder.entry("ty", builder.field(builder.use("glsl"), "vec4")),
                ),
            ),
        )
    )
    out.append(
        builder.call(
            builder.field(builder.use("glsl"), "export_fn"),
            builder.record(
                builder.entry("mod", builder.use("vs")),
                builder.entry("name", builder.string("main")),
                builder.entry("params", builder.tuple()),
                builder.entry("ty", builder.use("main_t")),
                builder.entry("body", vertex_body),
            ),
        )
    )
    out.append(
        builder.call(
            builder.field(builder.use("glsl"), "export_fn"),
            builder.record(
                builder.entry("mod", builder.use("fs")),
                builder.entry("name", builder.string("main")),
                builder.entry("params", builder.tuple()),
                builder.entry("ty", builder.use("main_t")),
                builder.entry("body", fragment_body),
            ),
        )
    )


BODY_STYLE = "margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:#808080"
CANVAS_STYLE = "width:" + str(int(SIZE_CENTIMETERS)) + "cm;height:" + str(int(SIZE_CENTIMETERS)) + "cm"

TEXTS = [
    ("s_canvas", "canvas"),
    ("s_style", "style"),
    ("s_body_style", BODY_STYLE),
    ("s_canvas_style", CANVAS_STYLE),
    ("s_webgl2", "webgl2"),
    ("s_block", BLOCK + "_block"),
]

HANDLES = [
    ("prog_h", "WebGLProgram"),
    ("buf_h", "WebGLBuffer"),
    ("win_h", "Window"),
    ("gl_h", "WebGL2RenderingContext"),
    ("cb_h", "FrameRequestCallback"),
]

# The state's fields: the window, the context and the frame callback's handle, by their handle types.
STATE = [("win", "win_h"), ("gl", "gl_h"), ("cb", "cb_h")]

HOOKS = [
    ("h_document", "get", "Window", "document"),
    ("h_body", "get", "Document", "body"),
    ("h_create", "op", "Document", "createElement"),
    ("h_set_attr", "op", "Element", "setAttribute"),
    ("h_append", "op", "Node", "appendChild"),
    ("h_dpr", "get", "Window", "devicePixelRatio"),
    ("h_client_width", "get", "Element", "clientWidth"),
    ("h_width", "set", "HTMLCanvasElement", "width"),
    ("h_height", "set", "HTMLCanvasElement", "height"),
    ("h_get_context", "op", "HTMLCanvasElement", "getContext"),
    # the context `getContext` yields (any handle: a union) as the WebGL2 context it is, checked by the JS side
    ("h_as_gl", "cast", "WebGL2RenderingContext", ""),
    ("h_as_canvas", "cast", "HTMLCanvasElement", ""),
    ("h_raf", "op", "Window", "requestAnimationFrame"),
    ("h_frame_cb", "callback", "FrameRequestCallback", ""),
    ("h_create_shader", "op", "WebGL2RenderingContext", "createShader"),
    ("h_shader_source", "op", "WebGL2RenderingContext", "shaderSource"),
    ("h_compile_shader", "op", "WebGL2RenderingContext", "compileShader"),
    ("h_create_program", "op", "WebGL2RenderingContext", "createProgram"),
    ("h_attach", "op", "WebGL2RenderingContext", "attachShader"),
    ("h_link", "op", "WebGL2RenderingContext", "linkProgram"),
    ("h_use_program", "op", "WebGL2RenderingContext", "useProgram"),
    ("h_create_buffer", "op", "WebGL2RenderingContext", "createBuffer"),
    ("h_bind_buffer", "op", "WebGL2RenderingContext", "bindBuffer"),
    ("h_bind_buffer_base", "op", "WebGL2RenderingContext", "bindBufferBase"),
    ("h_block_index", "op", "WebGL2RenderingContext", "getUniformBlockIndex"),
    ("h_block_binding", "op", "WebGL2RenderingContext", "uniformBlockBinding"),
    ("h_viewport", "op", "WebGL2RenderingContext", "viewport"),
    ("h_buffer_data", "op", "WebGL2RenderingContext", "bufferData#1"),
    ("h_draw_arrays", "op", "WebGL2RenderingContext", "drawArrays"),
    ("c_vertex", "const", "WebGL2RenderingContext", "VERTEX_SHADER"),
    ("c_fragment", "const", "WebGL2RenderingContext", "FRAGMENT_SHADER"),
    ("c_uniform_buffer", "const", "WebGL2RenderingContext", "UNIFORM_BUFFER"),
    ("c_dynamic_draw", "const", "WebGL2RenderingContext", "DYNAMIC_DRAW"),
    ("c_triangles", "const", "WebGL2RenderingContext", "TRIANGLES"),
]


def _byte_count(builder, text):
    return builder.sequence(
        builder.let("__n", builder.record(builder.entry("v", builder.int_of(0)))),
        builder.foreach(
            builder.call(builder.module_builder.eval_str_utf8(), text),
            "_",
            builder.increment(builder.field(builder.use("__n"), "v")),
        ),
        builder.return_(builder.field(builder.use("__n"), "v")),
    )


def module(builder):
    top = []
    kit = Kit(builder)
    kit.bind(top)
    use = builder.use
    top.append(builder.let("m", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("closure", builder.import_local("closure", closure_library.FILE)))
    top.append(builder.let("record", builder.import_local("record", record_library.FILE)))
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl-llvm.atz")))
    top.append(platform_let(builder))
    top.append(builder.let("uniforms", builder.import_local("uniforms", "webgl-uniforms.atz")))
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    top.append(builder.let("start_fn_t", kit.fn_t([], "t_void")))
    top.append(
        builder.let(
            "frame_cb_t",
            builder.field(
                builder.call(
                    builder.field(use("closure"), "callable"),
                    builder.record(builder.entry("arg", use("t_f64")), builder.entry("ret", use("t_void"))),
                ),
                "type",
            ),
        )
    )
    # the options of the hooks' optional arguments: a text, any handle
    top.append(
        builder.let(
            "opt_bytes", builder.call(builder.field(use("option"), "type"), builder.field(use("webidl"), "bytes_t"))
        )
    )
    top.append(builder.let("any_h", builder.call(builder.field(use("webidl"), "handle_any"), builder.tuple())))
    for name, interface in HANDLES:
        top.append(builder.let(name, builder.call(builder.field(use("webidl"), "handle"), builder.string(interface))))
    top.extend(shader_setup(builder))
    for bind, function, module_ in [("u", "glsl_fn", "fs"), ("ub", "llvm_fn", "m")]:
        top.append(
            builder.let(
                bind,
                builder.call(
                    builder.field(use("uniforms"), function),
                    builder.record(
                        builder.entry("mod", use(module_)),
                        builder.entry("name", builder.string(BLOCK)),
                        builder.entry("fields", block_fields(builder)),
                    ),
                ),
            )
        )
    shaders(builder, top)
    for name, shader in [("v", "vs"), ("f", "fs")]:
        top.append(
            builder.let(name + "text", builder.field(builder.call_method_no_argument(use(shader), "render"), "glsl"))
        )
        top.append(
            builder.let(
                name + "src",
                builder.call(
                    kit.llvm("cstr_dep"),
                    builder.record(
                        builder.entry("name", builder.string(name + "src")), builder.entry("text", use(name + "text"))
                    ),
                ),
            )
        )
        top.append(builder.let(name + "len", _byte_count(builder, use(name + "text"))))
    for bind, text in TEXTS:
        kit.text(top, bind, text)
    # The state: the window, the context and the frame callback's handle, owned; the global holds an option of it.
    top.append(
        builder.let(
            "st_r",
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
    top.append(builder.let("st_new", builder.field(use("st_r"), "new")))
    top.append(
        builder.let("st_opt", builder.call(builder.field(use("option"), "type"), builder.field(use("st_r"), "type")))
    )
    top.append(
        builder.let(
            "cell_s",
            builder.call(kit.llvm("record"), builder.record(builder.entry("st", builder.field(use("st_opt"), "type")))),
        )
    )
    top.append(
        builder.let("cell_raw", builder.field(builder.call(builder.field(use("record"), "over"), use("cell_s")), "raw"))
    )
    top.append(
        builder.let(
            "cell",
            builder.call(
                kit.llvm("alloc_dep"),
                builder.record(builder.entry("name", builder.string("cell")), builder.entry("ty", use("cell_s"))),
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
        return [kit.cstr(name), builder.number(len(dict(TEXTS)[name].encode()))]

    def cell():
        """The global's place: the option of the state."""
        return builder.field(builder.module_builder.as_(kit.gptr("cell"), kit.lo("cell_raw")), "st")

    def must(option, name, *rest):
        """`rest` with `name` bound to the payload of the option `opt` (a nullable result that is never null here;
        none traps)."""
        return builder.match_of(
            option,
            name,
            None,
            builder.entry("some", builder.sequence(*rest)),
            builder.entry("none", builder.call(kit.lof("llvm", "trap"), builder.tuple())),
        )

    pixels = use("px")
    memory_block = builder.lower(use("ub"))
    start = builder.sequence(
        builder.let("win", builder.call(kit.lof("webidl", "global"), builder.tuple())),
        builder.let("doc", kit.call("h_document", use("win"))),
        must(
            kit.call("h_body", use("doc")),
            "body",
            kit.call("h_set_attr", use("body"), *text("s_style"), *text("s_body_style")),
            # `createElement` yields an `Element`: the canvas's handle is its cast
            builder.let("el", kit.call("h_create", use("doc"), *text("s_canvas"), kit.none("opt_bytes"))),
            must(
                kit.call("h_as_canvas", use("el")),
                "canvas",
                kit.call("h_set_attr", use("canvas"), *text("s_style"), *text("s_canvas_style")),
                kit.call("h_append", use("body"), use("canvas")),
                builder.let("dpr", kit.call("h_dpr", use("win"))),
                builder.let("cw", kit.call("h_client_width", use("canvas"))),
                builder.let("px", kit.trunc(kit.mul(kit.to_f64(use("cw")), use("dpr")))),
                kit.call("h_width", use("canvas"), int_as(builder, pixels, kit.lo("t_u32"))),
                kit.call("h_height", use("canvas"), int_as(builder, pixels, kit.lo("t_u32"))),
                must(
                    kit.call("h_get_context", use("canvas"), *text("s_webgl2"), kit.none("any_h")),
                    "gl0",
                    must(
                        kit.call("h_as_gl", use("gl0")),
                        "gl",
                        must(
                            kit.call("h_create_shader", use("gl"), kit.lo("c_vertex")),
                            "vsh",
                            kit.call(
                                "h_shader_source", use("gl"), use("vsh"), kit.cstr("vsrc"), builder.lower(use("vlen"))
                            ),
                            kit.call("h_compile_shader", use("gl"), use("vsh")),
                            must(
                                kit.call("h_create_shader", use("gl"), kit.lo("c_fragment")),
                                "fsh",
                                kit.call(
                                    "h_shader_source",
                                    use("gl"),
                                    use("fsh"),
                                    kit.cstr("fsrc"),
                                    builder.lower(use("flen")),
                                ),
                                kit.call("h_compile_shader", use("gl"), use("fsh")),
                                builder.let("prog", kit.call("h_create_program", use("gl"))),
                                kit.call("h_attach", use("gl"), use("prog"), use("vsh")),
                                kit.call("h_attach", use("gl"), use("prog"), use("fsh")),
                                kit.call("h_link", use("gl"), use("prog")),
                                kit.call("h_use_program", use("gl"), kit.some("prog_h", use("prog"))),
                                builder.let("buf", kit.call("h_create_buffer", use("gl"))),
                                kit.call(
                                    "h_bind_buffer",
                                    use("gl"),
                                    kit.lo("c_uniform_buffer"),
                                    kit.some("buf_h", use("buf")),
                                ),
                                kit.call(
                                    "h_bind_buffer_base",
                                    use("gl"),
                                    kit.lo("c_uniform_buffer"),
                                    builder.number(0),
                                    kit.some("buf_h", use("buf")),
                                ),
                                builder.let("idx", kit.call("h_block_index", use("gl"), use("prog"), *text("s_block"))),
                                kit.call("h_block_binding", use("gl"), use("prog"), use("idx"), builder.number(0)),
                                kit.call("h_viewport", use("gl"), builder.number(0), builder.number(0), pixels, pixels),
                                builder.module_builder.set(
                                    builder.field(memory_block, "resolution"),
                                    builder.tuple(
                                        builder.call(builder.field(pixels, "to_float"), kit.lo("t_f32")),
                                        builder.call(builder.field(pixels, "to_float"), kit.lo("t_f32")),
                                    ),
                                ),
                                # The frame closure moves into the callback's handle; the handle, the window and the
                                # context outlive `_start`: they move into the state the global holds.
                                builder.let("frame", builder.call(kit.lo("frame_make"), builder.record())),
                                builder.let(
                                    "cb",
                                    kit.call(
                                        "h_frame_cb",
                                        builder.call(
                                            kit.lof("closure", "callback_of"),
                                            builder.call(builder.field(use("frame"), "move"), builder.tuple()),
                                        ),
                                    ),
                                ),
                                kit.call("h_raf", use("win"), use("cb")),
                                builder.let(
                                    "st",
                                    builder.call(
                                        kit.lo("st_new"),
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
                                        kit.lof("st_opt", "some"),
                                        builder.call(builder.field(use("st"), "move"), builder.tuple()),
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
            builder.call(builder.field(kit.mul(use("arg"), builder.number(0.001)), "to_float"), kit.lo("t_f32")),
        ),
        # the state, borrowed from the global (set before the first frame runs)
        builder.match_of(
            cell(),
            "st",
            None,
            builder.entry(
                "some",
                builder.sequence(
                    kit.call(
                        "h_buffer_data",
                        builder.field(use("st"), "gl"),
                        kit.lo("c_uniform_buffer"),
                        kit.some(
                            "opt_bytes",
                            builder.tuple(
                                kit.cast(builder.field(memory_block, "ptr"), "t_pu8"),
                                builder.field(memory_block, "size"),
                            ),
                        ),
                        kit.lo("c_dynamic_draw"),
                    ),
                    kit.call(
                        "h_draw_arrays",
                        builder.field(use("st"), "gl"),
                        kit.lo("c_triangles"),
                        builder.number(0),
                        builder.number(3),
                    ),
                    kit.call("h_raf", builder.field(use("st"), "win"), builder.field(use("st"), "cb")),
                ),
            ),
            builder.entry("none", builder.call(kit.lof("llvm", "trap"), builder.tuple())),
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
                        builder.entry("callable", use("frame_cb_t")),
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
            builder.field(builder.use("platform"), "main_fn"),
            builder.record(
                builder.entry("mod", use("m")),
                builder.entry("params", builder.tuple()),
                builder.entry("ty", use("start_fn_t")),
                builder.entry("body", builder.stage(start)),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("m")))
    return top
