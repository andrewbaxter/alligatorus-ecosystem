"""editor-canvas-shaders.atz: editor-canvas.atz's tile shaders as GLSL ES 3.00 text (`vs_text`, `fs_text`, and their
UTF-8 lengths), made at compile time (glsl-es-3.00.atz needs its declarations at a module's top level).
"""

from ..eco_mb import entry


def module(builder):
    """The vertex shader makes a strip over `u_rect` (clip space x0, y0, x1, y1) from the vertex index; the fragment
    shader samples `u_tex` scaled by `u_alpha` (premultiplied alpha)."""
    statements = []

    def glsl_type(name):
        return builder.lower(builder.field(builder.use("glsl"), name))

    def builtin_call(name, *arguments):
        return builder.call(
            builder.lower(builder.field(builder.use("glsl"), "builtins", name)),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    statements.append(builder.let("glsl", builder.import_local("glsl", "glsl-es-3.00.atz")))
    # The shader modules and the entry point's type are constants made in a lowered setup.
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
                    entry("params", builder.list_new(builder.module_builder.eval_type())),
                    entry("ret", builder.field(builder.use("glsl"), "void")),
                ),
            ),
        )
    )
    setup.append(
        builder.return_(
            builder.record(
                entry("vs", builder.use("vs")), entry("fs", builder.use("fs")), entry("main_t", builder.use("main_t"))
            )
        )
    )
    statements.append(builder.let("gsh", builder.lower(builder.module_builder.sequence(setup))))
    for field_name in ["vs", "fs", "main_t"]:
        statements.append(builder.let(field_name, builder.field(builder.use("gsh"), field_name)))
    for builtin_variable in ["gl_VertexID", "gl_Position"]:
        statements.append(
            builder.let(
                builtin_variable,
                builder.call(
                    builder.field(builder.use("glsl"), "gl_fn"),
                    builder.record(entry("name", builder.string(builtin_variable))),
                ),
            )
        )
    for name, kind, shader, type_ in [
        ("u_rect", "uniform_fn", "vs", "vec4"),
        ("v_uv_out", "out_fn", "vs", "vec2"),
        ("v_uv", "in_fn", "fs", "vec2"),
        ("u_alpha", "uniform_fn", "fs", "float"),
        ("u_tex", "uniform_fn", "fs", "sampler2D"),
        ("color", "out_fn", "fs", "vec4"),
    ]:
        glsl_name = "v_uv" if name == "v_uv_out" else name
        statements.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("glsl"), kind),
                    builder.record(
                        entry("mod", builder.use(shader)),
                        entry("name", builder.string(glsl_name)),
                        entry("ty", builder.field(builder.use("glsl"), type_)),
                    ),
                ),
            )
        )
    vertex_id = builder.lower(builder.use("gl_VertexID"))
    rectangle = builder.lower(builder.use("u_rect"))
    vertex = builder.sequence(
        builder.let(
            "fx",
            builder.call(
                builder.field(builder.module_builder.operator_and(vertex_id, builder.number(1)), "to_float"),
                glsl_type("float"),
            ),
        ),
        builder.let(
            "fy",
            builder.call(
                builder.field(builder.module_builder.operator_shr(vertex_id, builder.number(1)), "to_float"),
                glsl_type("float"),
            ),
        ),
        builder.module_builder.set(
            builder.lower(builder.use("v_uv_out")),
            builder.module_builder.as_(builder.tuple(builder.use("fx"), builder.use("fy")), glsl_type("vec2")),
        ),
        builder.module_builder.set(
            builder.lower(builder.use("gl_Position")),
            builder.module_builder.as_(
                builder.tuple(
                    builtin_call(
                        "mix", builder.field(rectangle, "x"), builder.field(rectangle, "z"), builder.use("fx")
                    ),
                    builtin_call(
                        "mix", builder.field(rectangle, "y"), builder.field(rectangle, "w"), builder.use("fy")
                    ),
                    builder.number(0),
                    builder.number(1),
                ),
                glsl_type("vec4"),
            ),
        ),
    )
    fragment = builder.module_builder.set(
        builder.lower(builder.use("color")),
        builder.module_builder.operator_mul(
            builtin_call("texture", builder.lower(builder.use("u_tex")), builder.lower(builder.use("v_uv"))),
            builder.lower(builder.use("u_alpha")),
        ),
    )
    for shader, body in [("vs", vertex), ("fs", fragment)]:
        statements.append(
            builder.call(
                builder.field(builder.use("glsl"), "export_fn"),
                builder.record(
                    entry("mod", builder.use(shader)),
                    entry("name", builder.string("main")),
                    entry("params", builder.tuple()),
                    entry("ty", builder.use("main_t")),
                    entry("body", builder.stage(body)),
                ),
            )
        )
    for shader, name in [("vs", "vs_text"), ("fs", "fs_text")]:
        statements.append(
            builder.let(name, builder.field(builder.call_method_no_argument(builder.use(shader), "render"), "glsl"))
        )
    statements.append(
        builder.return_(
            builder.record(*[entry(field_name, builder.use(field_name)) for field_name in ["vs_text", "fs_text"]])
        )
    )
    return statements
