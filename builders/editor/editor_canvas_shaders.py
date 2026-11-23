"""editor-canvas-shaders.atz: editor-canvas.atz's tile shaders as GLSL ES 3.00 text (`vs_text`, `fs_text`, and their
UTF-8 lengths), made at compile time (glsl-es-3.00.atz needs its declarations at a module's top level).
"""

from ..eco_mb import entry


def module(builder):
    """The vertex shader makes a strip over `u_rect` (clip space x0, y0, x1, y1) from the vertex index; the fragment
    shader samples `u_tex` scaled by `u_alpha` (premultiplied alpha)."""
    x = []

    def g(name):
        return builder.lower(builder.field(builder.use("glsl"), name))

    def fn(name, *args):
        return builder.call(
            builder.lower(builder.field(builder.use("glsl"), "builtins", name)),
            args[0] if len(args) == 1 else builder.tuple(*args),
        )

    x.append(builder.let("glsl", builder.import_local("glsl", "glsl-es-3.00.atz")))
    # The shader modules and the entry point's type are constants made in a lowered setup.
    gs = []
    gs.append(builder.let("glsl", builder.import_local("glsl", "glsl-es-3.00.atz")))
    gs.append(builder.let("vs", builder.call(builder.field(builder.use("glsl"), "new"), builder.tuple())))
    gs.append(builder.let("fs", builder.call(builder.field(builder.use("glsl"), "new"), builder.tuple())))
    gs.append(
        builder.let(
            "main_t",
            builder.call(
                builder.field(builder.use("glsl"), "fn"),
                builder.record(
                    entry("params", builder.list_new(builder.module_builder.eval_type())),
                    entry("ret", builder.field(builder.use("glsl"), "void")),
                ),
            ),
        )
    )
    gs.append(
        builder.return_(
            builder.record(
                entry("vs", builder.use("vs")), entry("fs", builder.use("fs")), entry("main_t", builder.use("main_t"))
            )
        )
    )
    x.append(builder.let("gsh", builder.lower(builder.module_builder.sequence(gs))))
    for n in ["vs", "fs", "main_t"]:
        x.append(builder.let(n, builder.field(builder.use("gsh"), n)))
    for gv in ["gl_VertexID", "gl_Position"]:
        x.append(
            builder.let(
                gv,
                builder.call(
                    builder.field(builder.use("glsl"), "gl_fn"), builder.record(entry("name", builder.string(gv)))
                ),
            )
        )
    for name, kind, mod, ty_ in [
        ("u_rect", "uniform_fn", "vs", "vec4"),
        ("v_uv_out", "out_fn", "vs", "vec2"),
        ("v_uv", "in_fn", "fs", "vec2"),
        ("u_alpha", "uniform_fn", "fs", "float"),
        ("u_tex", "uniform_fn", "fs", "sampler2D"),
        ("color", "out_fn", "fs", "vec4"),
    ]:
        glsl_name = "v_uv" if name == "v_uv_out" else name
        x.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("glsl"), kind),
                    builder.record(
                        entry("mod", builder.use(mod)),
                        entry("name", builder.string(glsl_name)),
                        entry("ty", builder.field(builder.use("glsl"), ty_)),
                    ),
                ),
            )
        )
    id_ = builder.lower(builder.use("gl_VertexID"))
    rect = builder.lower(builder.use("u_rect"))
    vertex = builder.sequence(
        builder.let(
            "fx",
            builder.call(
                builder.field(builder.module_builder.operator_and(id_, builder.number(1)), "to_float"), g("float")
            ),
        ),
        builder.let(
            "fy",
            builder.call(
                builder.field(builder.module_builder.operator_shr(id_, builder.number(1)), "to_float"), g("float")
            ),
        ),
        builder.module_builder.set(
            builder.lower(builder.use("v_uv_out")),
            builder.module_builder.as_(builder.tuple(builder.use("fx"), builder.use("fy")), g("vec2")),
        ),
        builder.module_builder.set(
            builder.lower(builder.use("gl_Position")),
            builder.module_builder.as_(
                builder.tuple(
                    fn("mix", builder.field(rect, "x"), builder.field(rect, "z"), builder.use("fx")),
                    fn("mix", builder.field(rect, "y"), builder.field(rect, "w"), builder.use("fy")),
                    builder.number(0),
                    builder.number(1),
                ),
                g("vec4"),
            ),
        ),
    )
    fragment = builder.module_builder.set(
        builder.lower(builder.use("color")),
        builder.module_builder.operator_mul(
            fn("texture", builder.lower(builder.use("u_tex")), builder.lower(builder.use("v_uv"))),
            builder.lower(builder.use("u_alpha")),
        ),
    )
    for mod, body_ in [("vs", vertex), ("fs", fragment)]:
        x.append(
            builder.call(
                builder.field(builder.use("glsl"), "export_fn"),
                builder.record(
                    entry("mod", builder.use(mod)),
                    entry("name", builder.string("main")),
                    entry("params", builder.tuple()),
                    entry("ty", builder.use("main_t")),
                    entry("body", builder.stage(body_)),
                ),
            )
        )
    for mod, name in [("vs", "vs_text"), ("fs", "fs_text")]:
        x.append(builder.let(name, builder.field(builder.call_method_no_argument(builder.use(mod), "render"), "glsl")))
    x.append(builder.return_(builder.record(*[entry(n, builder.use(n)) for n in ["vs_text", "fs_text"]])))
    return x
