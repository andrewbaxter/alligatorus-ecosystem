"""web-wiggle.atz: a WebGL2 demo on the llvm target (wasm32, browser) drawing a wiggling square via glsl shaders and
a std140 uniform block (webgl-uniforms.atz: `llvm_fn` lays the block out in memory, `glsl_fn` declares it in the
fragment shader). The frame callback is a closure (closure-llvm.atz) without captures, owned by its callback handle
(`callback_of` moves it in); the window, context and callback handles live in the one global, a static block holding
an option of the owned state record (none until `_start` sets it; the page keeps it for its lifetime)."""

from ..target_mb import int_as
from ..collections import closure as closure_lib
from ..collections import record as record_lib
from ..llvm.kit import Kit
from ..root_mode import APP, platform_let, root_mode_finish

BLOCK = "u"
SIZE_CM = 3.0


def _g(builder, name):
    return builder.lower(builder.field(builder.use("glsl"), name))


def _fn(builder, name, arg):
    return builder.call(builder.lower(builder.field(builder.use("glsl"), "builtins", name)), arg)


def _fn_tup(builder, name, *args):
    return builder.call(builder.lower(builder.field(builder.use("glsl"), "builtins", name)), builder.tuple(*args))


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
    id_ = builder.lower(builder.use("gl_VertexID"))
    vertex_body = builder.stage(
        builder.sequence(
            builder.let(
                "x",
                builder.module_builder.operator_sub(
                    builder.call(
                        builder.field(
                            builder.module_builder.operator_shl(
                                builder.module_builder.operator_and(id_, builder.number(1)), builder.number(2)
                            ),
                            "to_float",
                        ),
                        _g(builder, "float"),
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
                                builder.module_builder.operator_and(id_, builder.number(2)), builder.number(1)
                            ),
                            "to_float",
                        ),
                        _g(builder, "float"),
                    ),
                    builder.number(1),
                ),
            ),
            builder.module_builder.set(
                builder.lower(builder.use("gl_Position")),
                builder.module_builder.as_(
                    builder.tuple(builder.use("x"), builder.use("y"), builder.number(0), builder.number(1)),
                    _g(builder, "vec4"),
                ),
            ),
        )
    )
    u = builder.lower(builder.use("u"))
    frag = builder.lower(builder.use("gl_FragCoord"))
    qx = builder.field(builder.use("q"), "x")
    qy = builder.field(builder.use("q"), "y")
    half = builder.number(0.5)
    s_top = builder.module_builder.operator_mul(builder.module_builder.operator_add(qx, builder.number(1)), half)
    s_right = builder.module_builder.operator_add(
        builder.module_builder.operator_mul(
            builder.module_builder.operator_add(builder.module_builder.operator_neg(qy), builder.number(1)), half
        ),
        builder.number(1),
    )
    s_bottom = builder.module_builder.operator_add(
        builder.module_builder.operator_mul(
            builder.module_builder.operator_add(builder.module_builder.operator_neg(qx), builder.number(1)), half
        ),
        builder.number(2),
    )
    s_left = builder.module_builder.operator_add(
        builder.module_builder.operator_mul(builder.module_builder.operator_add(qy, builder.number(1)), half),
        builder.number(3),
    )
    fragment_body = builder.stage(
        builder.sequence(
            builder.let(
                "p",
                builder.module_builder.operator_sub(
                    builder.module_builder.operator_mul(
                        builder.module_builder.operator_div(builder.field(frag, "xy"), builder.field(u, "resolution")),
                        builder.number(2),
                    ),
                    builder.number(1),
                ),
            ),
            builder.let("a", _fn(builder, "abs", builder.use("p"))),
            builder.let(
                "d", _fn_tup(builder, "max", builder.field(builder.use("a"), "x"), builder.field(builder.use("a"), "y"))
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
                        s_top,
                        s_bottom,
                    ),
                    builder.if_else(
                        builder.module_builder.operator_gt(builder.field(builder.use("p"), "x"), builder.number(0)),
                        s_right,
                        s_left,
                    ),
                ),
            ),
            builder.let(
                "wave",
                builder.module_builder.operator_mul(
                    _fn(
                        builder,
                        "sin",
                        builder.module_builder.operator_sub(
                            builder.module_builder.operator_mul(builder.use("s"), builder.number(6.283185307179586)),
                            builder.module_builder.operator_mul(builder.field(u, "time"), builder.number(3)),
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
            builder.let("aa", _fn(builder, "fwidth", builder.use("dist"))),
            builder.let(
                "cov",
                _fn_tup(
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
                        _fn_tup(
                            builder,
                            "mix",
                            builder.module_builder.as_(builder.number(0), _g(builder, "vec3")),
                            builder.module_builder.as_(builder.number(0.5), _g(builder, "vec3")),
                            builder.use("cov"),
                        ),
                        builder.number(1),
                    ),
                    _g(builder, "vec4"),
                ),
            ),
        )
    )
    for gv in ["gl_VertexID", "gl_Position", "gl_FragCoord"]:
        out.append(
            builder.let(
                gv,
                builder.call(
                    builder.field(builder.use("glsl"), "gl_fn"),
                    builder.record(builder.entry("name", builder.string(gv))),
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
CANVAS_STYLE = "width:" + str(int(SIZE_CM)) + "cm;height:" + str(int(SIZE_CM)) + "cm"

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
    k = Kit(builder)
    k.bind(top)
    v = builder.use
    top.append(builder.let("m", builder.call(k.llvm("new"), builder.tuple())))
    top.append(builder.let("closure", builder.import_local("closure", closure_lib.FILE)))
    top.append(builder.let("record", builder.import_local("record", record_lib.FILE)))
    top.append(builder.let("webidl", builder.import_local("webidl", "webidl-llvm.atz")))
    top.append(platform_let(builder))
    top.append(builder.let("uniforms", builder.import_local("uniforms", "webgl-uniforms.atz")))
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    top.append(builder.let("start_fn_t", k.fn_t([], "t_void")))
    top.append(
        builder.let(
            "frame_cb_t",
            builder.field(
                builder.call(
                    builder.field(v("closure"), "callable"),
                    builder.record(builder.entry("arg", v("t_f64")), builder.entry("ret", v("t_void"))),
                ),
                "type",
            ),
        )
    )
    # the options of the hooks' optional arguments: a text, any handle
    top.append(
        builder.let(
            "opt_bytes", builder.call(builder.field(v("option"), "type"), builder.field(v("webidl"), "bytes_t"))
        )
    )
    top.append(builder.let("any_h", builder.call(builder.field(v("webidl"), "handle_any"), builder.tuple())))
    for name, iface in HANDLES:
        top.append(builder.let(name, builder.call(builder.field(v("webidl"), "handle"), builder.string(iface))))
    top.extend(shader_setup(builder))
    for bind, fn, mod in [("u", "glsl_fn", "fs"), ("ub", "llvm_fn", "m")]:
        top.append(
            builder.let(
                bind,
                builder.call(
                    builder.field(v("uniforms"), fn),
                    builder.record(
                        builder.entry("mod", v(mod)),
                        builder.entry("name", builder.string(BLOCK)),
                        builder.entry("fields", block_fields(builder)),
                    ),
                ),
            )
        )
    shaders(builder, top)
    for name, shader in [("v", "vs"), ("f", "fs")]:
        top.append(
            builder.let(name + "text", builder.field(builder.call_method_no_argument(v(shader), "render"), "glsl"))
        )
        top.append(
            builder.let(
                name + "src",
                builder.call(
                    k.llvm("cstr_dep"),
                    builder.record(
                        builder.entry("name", builder.string(name + "src")), builder.entry("text", v(name + "text"))
                    ),
                ),
            )
        )
        top.append(builder.let(name + "len", _byte_count(builder, v(name + "text"))))
    for bind, text in TEXTS:
        k.text(top, bind, text)
    # The state: the window, the context and the frame callback's handle, owned; the global holds an option of it.
    top.append(
        builder.let(
            "st_r",
            builder.call(
                builder.field(v("record"), "type"),
                builder.record(
                    builder.entry(
                        "fields", builder.record(*[builder.entry(f, builder.field(v(h), "type")) for f, h in STATE])
                    )
                ),
            ),
        )
    )
    top.append(builder.let("st_new", builder.field(v("st_r"), "new")))
    top.append(
        builder.let("st_opt", builder.call(builder.field(v("option"), "type"), builder.field(v("st_r"), "type")))
    )
    top.append(
        builder.let(
            "cell_s",
            builder.call(k.llvm("record"), builder.record(builder.entry("st", builder.field(v("st_opt"), "type")))),
        )
    )
    top.append(
        builder.let("cell_raw", builder.field(builder.call(builder.field(v("record"), "over"), v("cell_s")), "raw"))
    )
    top.append(
        builder.let(
            "cell",
            builder.call(
                k.llvm("alloc_dep"),
                builder.record(builder.entry("name", builder.string("cell")), builder.entry("ty", v("cell_s"))),
            ),
        )
    )
    for bind, kind, iface, member in HOOKS:
        top.append(
            builder.let(
                bind,
                builder.call(
                    builder.field(v("webidl"), kind),
                    builder.record(
                        builder.entry("iface", builder.string(iface)), builder.entry("member", builder.string(member))
                    ),
                ),
            )
        )

    def text(name):
        """The text dependency `name` as a hook's text argument: (ptr(u8), its byte count)."""
        return [k.cstr(name), builder.number(len(dict(TEXTS)[name].encode()))]

    def cell():
        """The global's place: the option of the state."""
        return builder.field(builder.module_builder.as_(k.gptr("cell"), k.lo("cell_raw")), "st")

    def must(opt, name, *rest):
        """`rest` with `name` bound to the payload of the option `opt` (a nullable result that is never null here;
        none traps)."""
        return builder.match_of(
            opt,
            name,
            None,
            builder.entry("some", builder.sequence(*rest)),
            builder.entry("none", builder.call(k.lof("llvm", "trap"), builder.tuple())),
        )

    px = v("px")
    ub = builder.lower(v("ub"))
    start = builder.sequence(
        builder.let("win", builder.call(k.lof("webidl", "global"), builder.tuple())),
        builder.let("doc", k.call("h_document", v("win"))),
        must(
            k.call("h_body", v("doc")),
            "body",
            k.call("h_set_attr", v("body"), *text("s_style"), *text("s_body_style")),
            # `createElement` yields an `Element`: the canvas's handle is its cast
            builder.let("el", k.call("h_create", v("doc"), *text("s_canvas"), k.none("opt_bytes"))),
            must(
                k.call("h_as_canvas", v("el")),
                "canvas",
                k.call("h_set_attr", v("canvas"), *text("s_style"), *text("s_canvas_style")),
                k.call("h_append", v("body"), v("canvas")),
                builder.let("dpr", k.call("h_dpr", v("win"))),
                builder.let("cw", k.call("h_client_width", v("canvas"))),
                builder.let("px", k.trunc(k.mul(k.to_f64(v("cw")), v("dpr")))),
                k.call("h_width", v("canvas"), int_as(builder, px, k.lo("t_u32"))),
                k.call("h_height", v("canvas"), int_as(builder, px, k.lo("t_u32"))),
                must(
                    k.call("h_get_context", v("canvas"), *text("s_webgl2"), k.none("any_h")),
                    "gl0",
                    must(
                        k.call("h_as_gl", v("gl0")),
                        "gl",
                        must(
                            k.call("h_create_shader", v("gl"), k.lo("c_vertex")),
                            "vsh",
                            k.call("h_shader_source", v("gl"), v("vsh"), k.cstr("vsrc"), builder.lower(v("vlen"))),
                            k.call("h_compile_shader", v("gl"), v("vsh")),
                            must(
                                k.call("h_create_shader", v("gl"), k.lo("c_fragment")),
                                "fsh",
                                k.call("h_shader_source", v("gl"), v("fsh"), k.cstr("fsrc"), builder.lower(v("flen"))),
                                k.call("h_compile_shader", v("gl"), v("fsh")),
                                builder.let("prog", k.call("h_create_program", v("gl"))),
                                k.call("h_attach", v("gl"), v("prog"), v("vsh")),
                                k.call("h_attach", v("gl"), v("prog"), v("fsh")),
                                k.call("h_link", v("gl"), v("prog")),
                                k.call("h_use_program", v("gl"), k.some("prog_h", v("prog"))),
                                builder.let("buf", k.call("h_create_buffer", v("gl"))),
                                k.call("h_bind_buffer", v("gl"), k.lo("c_uniform_buffer"), k.some("buf_h", v("buf"))),
                                k.call(
                                    "h_bind_buffer_base",
                                    v("gl"),
                                    k.lo("c_uniform_buffer"),
                                    builder.number(0),
                                    k.some("buf_h", v("buf")),
                                ),
                                builder.let("idx", k.call("h_block_index", v("gl"), v("prog"), *text("s_block"))),
                                k.call("h_block_binding", v("gl"), v("prog"), v("idx"), builder.number(0)),
                                k.call("h_viewport", v("gl"), builder.number(0), builder.number(0), px, px),
                                builder.module_builder.set(
                                    builder.field(ub, "resolution"),
                                    builder.tuple(
                                        builder.call(builder.field(px, "to_float"), k.lo("t_f32")),
                                        builder.call(builder.field(px, "to_float"), k.lo("t_f32")),
                                    ),
                                ),
                                # The frame closure moves into the callback's handle; the handle, the window and the
                                # context outlive `_start`: they move into the state the global holds.
                                builder.let("frame", builder.call(k.lo("frame_make"), builder.record())),
                                builder.let(
                                    "cb",
                                    k.call(
                                        "h_frame_cb",
                                        builder.call(
                                            k.lof("closure", "callback_of"),
                                            builder.call(builder.field(v("frame"), "move"), builder.tuple()),
                                        ),
                                    ),
                                ),
                                k.call("h_raf", v("win"), v("cb")),
                                builder.let(
                                    "st",
                                    builder.call(
                                        k.lo("st_new"),
                                        builder.record(
                                            *[
                                                builder.entry(
                                                    f, builder.call(builder.field(v(f), "move"), builder.tuple())
                                                )
                                                for f, _ in STATE
                                            ]
                                        ),
                                    ),
                                ),
                                k.set(
                                    cell(),
                                    builder.call(
                                        k.lof("st_opt", "some"),
                                        builder.call(builder.field(v("st"), "move"), builder.tuple()),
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
            builder.field(ub, "time"),
            builder.call(builder.field(k.mul(v("arg"), builder.number(0.001)), "to_float"), k.lo("t_f32")),
        ),
        # the state, borrowed from the global (set before the first frame runs)
        builder.match_of(
            cell(),
            "st",
            None,
            builder.entry(
                "some",
                builder.sequence(
                    k.call(
                        "h_buffer_data",
                        builder.field(v("st"), "gl"),
                        k.lo("c_uniform_buffer"),
                        k.some(
                            "opt_bytes",
                            builder.tuple(k.cast(builder.field(ub, "ptr"), "t_pu8"), builder.field(ub, "size")),
                        ),
                        k.lo("c_dynamic_draw"),
                    ),
                    k.call(
                        "h_draw_arrays",
                        builder.field(v("st"), "gl"),
                        k.lo("c_triangles"),
                        builder.number(0),
                        builder.number(3),
                    ),
                    k.call("h_raf", builder.field(v("st"), "win"), builder.field(v("st"), "cb")),
                ),
            ),
            builder.entry("none", builder.call(k.lof("llvm", "trap"), builder.tuple())),
        ),
    )
    # the frame: a closure without captures (the window and callback handles are in the global's state)
    top.append(
        builder.let(
            "frame_make",
            builder.field(
                builder.call(
                    builder.field(v("closure"), "new"),
                    builder.record(
                        builder.entry("callable", v("frame_cb_t")),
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
                builder.entry("mod", v("m")),
                builder.entry("params", builder.tuple()),
                builder.entry("ty", v("start_fn_t")),
                builder.entry("body", builder.stage(start)),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("m")))
    return top
