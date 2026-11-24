"""editor_canvas_shaders.atz: editor_canvas.atz's tile shaders as GLSL ES 3.00 text (`vertex_shader_text`,
`fragment_shader_text`, and their UTF-8 lengths), made at compile time (glsl_es_3_00.atz needs its declarations at a
module's top level).
"""

from ..source_builder import entry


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

    statements.append(builder.let("glsl", builder.import_local("glsl", "glsl_es_3_00.atz")))
    # The shader modules and the entry point's type are constants made in a lowered setup.
    setup = []
    setup.append(builder.let("glsl", builder.import_local("glsl", "glsl_es_3_00.atz")))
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
                    entry("parameters", builder.list_new(builder.module_builder.eval_type())),
                    entry("return_type", builder.field(builder.use("glsl"), "void")),
                ),
            ),
        )
    )
    setup.append(
        builder.return_(
            builder.record(
                entry("vertex_shader", builder.use("vertex_shader")),
                entry("fragment_shader", builder.use("fragment_shader")),
                entry("main_type", builder.use("main_type")),
            )
        )
    )
    statements.append(builder.let("glsl_shaders", builder.lower(builder.module_builder.sequence(setup))))
    for field_name in ["vertex_shader", "fragment_shader", "main_type"]:
        statements.append(builder.let(field_name, builder.field(builder.use("glsl_shaders"), field_name)))
    for builtin_variable in ["gl_VertexID", "gl_Position"]:
        statements.append(
            builder.let(
                builtin_variable,
                builder.call(
                    builder.field(builder.use("glsl"), "gl_function"),
                    builder.record(entry("name", builder.string(builtin_variable))),
                ),
            )
        )
    for name, kind, shader, type_ in [
        ("u_rect", "uniform_function", "vertex_shader", "vec4"),
        ("v_uv_out", "out_function", "vertex_shader", "vec2"),
        ("v_uv", "in_function", "fragment_shader", "vec2"),
        ("u_alpha", "uniform_function", "fragment_shader", "float"),
        ("u_tex", "uniform_function", "fragment_shader", "sampler2D"),
        ("color", "out_function", "fragment_shader", "vec4"),
    ]:
        glsl_name = "v_uv" if name == "v_uv_out" else name
        statements.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("glsl"), kind),
                    builder.record(
                        entry("module", builder.use(shader)),
                        entry("name", builder.string(glsl_name)),
                        entry("type", builder.field(builder.use("glsl"), type_)),
                    ),
                ),
            )
        )
    vertex_id = builder.lower(builder.use("gl_VertexID"))
    rectangle = builder.lower(builder.use("u_rect"))
    vertex = builder.sequence(
        builder.let(
            "corner_x",
            builder.call(
                builder.field(builder.module_builder.operator_and(vertex_id, builder.number(1)), "to_float"),
                glsl_type("float"),
            ),
        ),
        builder.let(
            "corner_y",
            builder.call(
                builder.field(builder.module_builder.operator_shr(vertex_id, builder.number(1)), "to_float"),
                glsl_type("float"),
            ),
        ),
        builder.module_builder.set(
            builder.lower(builder.use("v_uv_out")),
            builder.module_builder.as_(
                builder.tuple(builder.use("corner_x"), builder.use("corner_y")), glsl_type("vec2")
            ),
        ),
        builder.module_builder.set(
            builder.lower(builder.use("gl_Position")),
            builder.module_builder.as_(
                builder.tuple(
                    builtin_call(
                        "mix", builder.field(rectangle, "x"), builder.field(rectangle, "z"), builder.use("corner_x")
                    ),
                    builtin_call(
                        "mix", builder.field(rectangle, "y"), builder.field(rectangle, "w"), builder.use("corner_y")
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
    for shader, body in [("vertex_shader", vertex), ("fragment_shader", fragment)]:
        statements.append(
            builder.call(
                builder.field(builder.use("glsl"), "export_function"),
                builder.record(
                    entry("module", builder.use(shader)),
                    entry("name", builder.string("main")),
                    entry("parameters", builder.tuple()),
                    entry("type", builder.use("main_type")),
                    entry("body", builder.stage(body)),
                ),
            )
        )
    for shader, name in [("vertex_shader", "vertex_shader_text"), ("fragment_shader", "fragment_shader_text")]:
        statements.append(
            builder.let(name, builder.field(builder.call_method_no_argument(builder.use(shader), "render"), "glsl"))
        )
    statements.append(
        builder.return_(
            builder.record(
                *[
                    entry(field_name, builder.use(field_name))
                    for field_name in ["vertex_shader_text", "fragment_shader_text"]
                ]
            )
        )
    )
    return statements
