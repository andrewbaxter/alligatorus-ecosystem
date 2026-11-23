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


def _g(e, name):
    return e.lower(e.fld(e.v("glsl"), name))


def _fn(e, name, arg):
    return e.call(e.lower(e.fld(e.v("glsl"), "builtins", name)), arg)


def _fn_tup(e, name, *args):
    return e.call(e.lower(e.fld(e.v("glsl"), "builtins", name)), e.tup(*args))


def block_fields(e):
    return e.tup(
        e.tup(e.s("time"), e.fld(e.v("glsl"), "float")),
        e.tup(e.s("resolution"), e.fld(e.v("glsl"), "vec2")),
    )


def shader_setup(e):
    setup = []
    setup.append(e.let("glsl", e.import_local("glsl", "glsl-es-3.00.atz")))
    setup.append(e.let("vs", e.call(e.fld(e.v("glsl"), "new"), e.tup())))
    setup.append(e.let("fs", e.call(e.fld(e.v("glsl"), "new"), e.tup())))
    setup.append(
        e.let(
            "main_t",
            e.call(
                e.fld(e.v("glsl"), "fn"),
                e.rec(
                    e.p("params", e.list_new(e.mb.eval_type())),
                    e.p("ret", e.fld(e.v("glsl"), "void")),
                ),
            ),
        )
    )
    return setup


def shaders(e, out):
    id_ = e.lower(e.v("gl_VertexID"))
    vertex_body = e.stage(
        e.seq(
            e.let(
                "x",
                e.mb.operator_sub(
                    e.call(
                        e.fld(
                            e.mb.operator_shl(e.mb.operator_and(id_, e.n(1)), e.n(2)),
                            "to_float",
                        ),
                        _g(e, "float"),
                    ),
                    e.n(1),
                ),
            ),
            e.let(
                "y",
                e.mb.operator_sub(
                    e.call(
                        e.fld(
                            e.mb.operator_shl(e.mb.operator_and(id_, e.n(2)), e.n(1)),
                            "to_float",
                        ),
                        _g(e, "float"),
                    ),
                    e.n(1),
                ),
            ),
            e.mb.set(
                e.lower(e.v("gl_Position")),
                e.mb.as_(e.tup(e.v("x"), e.v("y"), e.n(0), e.n(1)), _g(e, "vec4")),
            ),
        )
    )
    u = e.lower(e.v("u"))
    frag = e.lower(e.v("gl_FragCoord"))
    qx = e.fld(e.v("q"), "x")
    qy = e.fld(e.v("q"), "y")
    half = e.n(0.5)
    s_top = e.mb.operator_mul(e.mb.operator_add(qx, e.n(1)), half)
    s_right = e.mb.operator_add(
        e.mb.operator_mul(e.mb.operator_add(e.mb.operator_neg(qy), e.n(1)), half),
        e.n(1),
    )
    s_bottom = e.mb.operator_add(
        e.mb.operator_mul(e.mb.operator_add(e.mb.operator_neg(qx), e.n(1)), half),
        e.n(2),
    )
    s_left = e.mb.operator_add(e.mb.operator_mul(e.mb.operator_add(qy, e.n(1)), half), e.n(3))
    fragment_body = e.stage(
        e.seq(
            e.let(
                "p",
                e.mb.operator_sub(
                    e.mb.operator_mul(
                        e.mb.operator_div(e.fld(frag, "xy"), e.fld(u, "resolution")),
                        e.n(2),
                    ),
                    e.n(1),
                ),
            ),
            e.let("a", _fn(e, "abs", e.v("p"))),
            e.let("d", _fn_tup(e, "max", e.fld(e.v("a"), "x"), e.fld(e.v("a"), "y"))),
            e.let("q", e.mb.operator_div(e.v("p"), e.v("d"))),
            e.let(
                "s",
                e.if_else(
                    e.mb.operator_ge(e.fld(e.v("a"), "y"), e.fld(e.v("a"), "x")),
                    e.if_else(e.mb.operator_gt(e.fld(e.v("p"), "y"), e.n(0)), s_top, s_bottom),
                    e.if_else(e.mb.operator_gt(e.fld(e.v("p"), "x"), e.n(0)), s_right, s_left),
                ),
            ),
            e.let(
                "wave",
                e.mb.operator_mul(
                    _fn(
                        e,
                        "sin",
                        e.mb.operator_sub(
                            e.mb.operator_mul(e.v("s"), e.n(6.283185307179586)),
                            e.mb.operator_mul(e.fld(u, "time"), e.n(3)),
                        ),
                    ),
                    e.n(0.05),
                ),
            ),
            e.let(
                "dist",
                e.mb.operator_sub(e.v("d"), e.mb.operator_add(e.v("wave"), e.n(0.6))),
            ),
            e.let("aa", _fn(e, "fwidth", e.v("dist"))),
            e.let(
                "cov",
                _fn_tup(
                    e,
                    "smoothstep",
                    e.mb.operator_neg(e.v("aa")),
                    e.v("aa"),
                    e.v("dist"),
                ),
            ),
            e.mb.set(
                e.lower(e.v("color")),
                e.mb.as_(
                    e.tup(
                        _fn_tup(
                            e,
                            "mix",
                            e.mb.as_(e.n(0), _g(e, "vec3")),
                            e.mb.as_(e.n(0.5), _g(e, "vec3")),
                            e.v("cov"),
                        ),
                        e.n(1),
                    ),
                    _g(e, "vec4"),
                ),
            ),
        )
    )
    for gv in ["gl_VertexID", "gl_Position", "gl_FragCoord"]:
        out.append(e.let(gv, e.call(e.fld(e.v("glsl"), "gl_fn"), e.rec(e.p("name", e.s(gv))))))
    out.append(
        e.let(
            "color",
            e.call(
                e.fld(e.v("glsl"), "out_fn"),
                e.rec(
                    e.p("mod", e.v("fs")),
                    e.p("name", e.s("color")),
                    e.p("ty", e.fld(e.v("glsl"), "vec4")),
                ),
            ),
        )
    )
    out.append(
        e.call(
            e.fld(e.v("glsl"), "export_fn"),
            e.rec(
                e.p("mod", e.v("vs")),
                e.p("name", e.s("main")),
                e.p("params", e.tup()),
                e.p("ty", e.v("main_t")),
                e.p("body", vertex_body),
            ),
        )
    )
    out.append(
        e.call(
            e.fld(e.v("glsl"), "export_fn"),
            e.rec(
                e.p("mod", e.v("fs")),
                e.p("name", e.s("main")),
                e.p("params", e.tup()),
                e.p("ty", e.v("main_t")),
                e.p("body", fragment_body),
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


def _byte_count(e, text):
    return e.seq(
        e.let("__n", e.rec(e.p("v", e.int_of(0)))),
        e.foreach(e.call(e.mb.eval_str_utf8(), text), "_", e.incr(e.fld(e.v("__n"), "v"))),
        e.ret(e.fld(e.v("__n"), "v")),
    )


def module(e):
    top = []
    k = Kit(e)
    k.bind(top)
    v = e.v
    top.append(e.let("m", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("closure", e.import_local("closure", closure_lib.FILE)))
    top.append(e.let("record", e.import_local("record", record_lib.FILE)))
    top.append(e.let("webidl", e.import_local("webidl", "webidl-llvm.atz")))
    top.append(platform_let(e))
    top.append(e.let("uniforms", e.import_local("uniforms", "webgl-uniforms.atz")))
    top.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    top.append(e.let("start_fn_t", k.fn_t([], "t_void")))
    top.append(
        e.let(
            "frame_cb_t",
            e.fld(
                e.call(e.fld(v("closure"), "callable"), e.rec(e.p("arg", v("t_f64")), e.p("ret", v("t_void")))),
                "type",
            ),
        )
    )
    # the options of the hooks' optional arguments: a text, any handle
    top.append(e.let("opt_bytes", e.call(e.fld(v("option"), "type"), e.fld(v("webidl"), "bytes_t"))))
    top.append(e.let("any_h", e.call(e.fld(v("webidl"), "handle_any"), e.tup())))
    for name, iface in HANDLES:
        top.append(e.let(name, e.call(e.fld(v("webidl"), "handle"), e.s(iface))))
    top.extend(shader_setup(e))
    for bind, fn, mod in [("u", "glsl_fn", "fs"), ("ub", "llvm_fn", "m")]:
        top.append(
            e.let(
                bind,
                e.call(
                    e.fld(v("uniforms"), fn),
                    e.rec(e.p("mod", v(mod)), e.p("name", e.s(BLOCK)), e.p("fields", block_fields(e))),
                ),
            )
        )
    shaders(e, top)
    for name, shader in [("v", "vs"), ("f", "fs")]:
        top.append(e.let(name + "text", e.fld(e.call_m0(v(shader), "render"), "glsl")))
        top.append(
            e.let(
                name + "src",
                e.call(k.llvm("cstr_dep"), e.rec(e.p("name", e.s(name + "src")), e.p("text", v(name + "text")))),
            )
        )
        top.append(e.let(name + "len", _byte_count(e, v(name + "text"))))
    for bind, text in TEXTS:
        k.text(top, bind, text)
    # The state: the window, the context and the frame callback's handle, owned; the global holds an option of it.
    top.append(
        e.let(
            "st_r",
            e.call(
                e.fld(v("record"), "type"),
                e.rec(e.p("fields", e.rec(*[e.p(f, e.fld(v(h), "type")) for f, h in STATE]))),
            ),
        )
    )
    top.append(e.let("st_new", e.fld(v("st_r"), "new")))
    top.append(e.let("st_opt", e.call(e.fld(v("option"), "type"), e.fld(v("st_r"), "type"))))
    top.append(e.let("cell_s", e.call(k.llvm("record"), e.rec(e.p("st", e.fld(v("st_opt"), "type"))))))
    top.append(e.let("cell_raw", e.fld(e.call(e.fld(v("record"), "over"), v("cell_s")), "raw")))
    top.append(e.let("cell", e.call(k.llvm("alloc_dep"), e.rec(e.p("name", e.s("cell")), e.p("ty", v("cell_s"))))))
    for bind, kind, iface, member in HOOKS:
        top.append(
            e.let(bind, e.call(e.fld(v("webidl"), kind), e.rec(e.p("iface", e.s(iface)), e.p("member", e.s(member)))))
        )

    def text(name):
        """The text dependency `name` as a hook's text argument: (ptr(u8), its byte count)."""
        return [k.cstr(name), e.n(len(dict(TEXTS)[name].encode()))]

    def cell():
        """The global's place: the option of the state."""
        return e.fld(e.mb.as_(k.gptr("cell"), k.lo("cell_raw")), "st")

    def must(opt, name, *rest):
        """`rest` with `name` bound to the payload of the option `opt` (a nullable result that is never null here;
        none traps)."""
        return e.match_of(
            opt,
            name,
            None,
            e.p("some", e.seq(*rest)),
            e.p("none", e.call(k.lof("llvm", "trap"), e.tup())),
        )

    px = v("px")
    ub = e.lower(v("ub"))
    start = e.seq(
        e.let("win", e.call(k.lof("webidl", "global"), e.tup())),
        e.let("doc", k.call("h_document", v("win"))),
        must(
            k.call("h_body", v("doc")),
            "body",
            k.call("h_set_attr", v("body"), *text("s_style"), *text("s_body_style")),
            # `createElement` yields an `Element`: the canvas's handle is its cast
            e.let("el", k.call("h_create", v("doc"), *text("s_canvas"), k.none("opt_bytes"))),
            must(
                k.call("h_as_canvas", v("el")),
                "canvas",
                k.call("h_set_attr", v("canvas"), *text("s_style"), *text("s_canvas_style")),
                k.call("h_append", v("body"), v("canvas")),
                e.let("dpr", k.call("h_dpr", v("win"))),
                e.let("cw", k.call("h_client_width", v("canvas"))),
                e.let("px", k.trunc(k.mul(k.to_f64(v("cw")), v("dpr")))),
                k.call("h_width", v("canvas"), int_as(e, px, k.lo("t_u32"))),
                k.call("h_height", v("canvas"), int_as(e, px, k.lo("t_u32"))),
                must(
                    k.call("h_get_context", v("canvas"), *text("s_webgl2"), k.none("any_h")),
                    "gl0",
                    must(
                        k.call("h_as_gl", v("gl0")),
                        "gl",
                        must(
                            k.call("h_create_shader", v("gl"), k.lo("c_vertex")),
                            "vsh",
                            k.call("h_shader_source", v("gl"), v("vsh"), k.cstr("vsrc"), e.lower(v("vlen"))),
                            k.call("h_compile_shader", v("gl"), v("vsh")),
                            must(
                                k.call("h_create_shader", v("gl"), k.lo("c_fragment")),
                                "fsh",
                                k.call("h_shader_source", v("gl"), v("fsh"), k.cstr("fsrc"), e.lower(v("flen"))),
                                k.call("h_compile_shader", v("gl"), v("fsh")),
                                e.let("prog", k.call("h_create_program", v("gl"))),
                                k.call("h_attach", v("gl"), v("prog"), v("vsh")),
                                k.call("h_attach", v("gl"), v("prog"), v("fsh")),
                                k.call("h_link", v("gl"), v("prog")),
                                k.call("h_use_program", v("gl"), k.some("prog_h", v("prog"))),
                                e.let("buf", k.call("h_create_buffer", v("gl"))),
                                k.call("h_bind_buffer", v("gl"), k.lo("c_uniform_buffer"), k.some("buf_h", v("buf"))),
                                k.call(
                                    "h_bind_buffer_base",
                                    v("gl"),
                                    k.lo("c_uniform_buffer"),
                                    e.n(0),
                                    k.some("buf_h", v("buf")),
                                ),
                                e.let("idx", k.call("h_block_index", v("gl"), v("prog"), *text("s_block"))),
                                k.call("h_block_binding", v("gl"), v("prog"), v("idx"), e.n(0)),
                                k.call("h_viewport", v("gl"), e.n(0), e.n(0), px, px),
                                e.mb.set(
                                    e.fld(ub, "resolution"),
                                    e.tup(
                                        e.call(e.fld(px, "to_float"), k.lo("t_f32")),
                                        e.call(e.fld(px, "to_float"), k.lo("t_f32")),
                                    ),
                                ),
                                # The frame closure moves into the callback's handle; the handle, the window and the
                                # context outlive `_start`: they move into the state the global holds.
                                e.let("frame", e.call(k.lo("frame_make"), e.rec())),
                                e.let(
                                    "cb",
                                    k.call(
                                        "h_frame_cb",
                                        e.call(
                                            k.lof("closure", "callback_of"), e.call(e.fld(v("frame"), "move"), e.tup())
                                        ),
                                    ),
                                ),
                                k.call("h_raf", v("win"), v("cb")),
                                e.let(
                                    "st",
                                    e.call(
                                        k.lo("st_new"),
                                        e.rec(*[e.p(f, e.call(e.fld(v(f), "move"), e.tup())) for f, _ in STATE]),
                                    ),
                                ),
                                k.set(cell(), e.call(k.lof("st_opt", "some"), e.call(e.fld(v("st"), "move"), e.tup()))),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    frame = e.seq(
        e.mb.set(
            e.fld(ub, "time"),
            e.call(e.fld(k.mul(v("arg"), e.n(0.001)), "to_float"), k.lo("t_f32")),
        ),
        # the state, borrowed from the global (set before the first frame runs)
        e.match_of(
            cell(),
            "st",
            None,
            e.p(
                "some",
                e.seq(
                    k.call(
                        "h_buffer_data",
                        e.fld(v("st"), "gl"),
                        k.lo("c_uniform_buffer"),
                        k.some("opt_bytes", e.tup(k.cast(e.fld(ub, "ptr"), "t_pu8"), e.fld(ub, "size"))),
                        k.lo("c_dynamic_draw"),
                    ),
                    k.call("h_draw_arrays", e.fld(v("st"), "gl"), k.lo("c_triangles"), e.n(0), e.n(3)),
                    k.call("h_raf", e.fld(v("st"), "win"), e.fld(v("st"), "cb")),
                ),
            ),
            e.p("none", e.call(k.lof("llvm", "trap"), e.tup())),
        ),
    )
    # the frame: a closure without captures (the window and callback handles are in the global's state)
    top.append(
        e.let(
            "frame_make",
            e.fld(
                e.call(
                    e.fld(v("closure"), "new"),
                    e.rec(e.p("callable", v("frame_cb_t")), e.p("capture", e.rec()), e.p("body", e.stage(frame))),
                ),
                "make",
            ),
        )
    )
    top.append(
        e.call(
            e.fld(e.v("platform"), "main_fn"),
            e.rec(
                e.p("mod", v("m")),
                e.p("params", e.tup()),
                e.p("ty", v("start_fn_t")),
                e.p("body", e.stage(start)),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("m")))
    return top
