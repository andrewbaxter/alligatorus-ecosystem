"""editor_canvas_test.atz: an editor showing editor_canvas.atz: a 2x2 texture over a world rectangle, a circle and a
line on the vector layer, the grid; its pointer and wheel events reach the canvas, a press reaches the child as
world coordinates, and the fit handler (an event body) takes the child itself and calls its `up`; the exports
`tex_set_n`/`tex_sub_n` upload the texture from a byte count the host picks (a length mismatch traps)
(tests/editor/editor_canvas_test.att). The app record owns the canvas, the texture and the four listeners on the canvas
element."""

from ..source_builder import entry
from .app import App
from .editor_json import written
from . import editor_canvas
from .component import constant, white
from .editor_types import POINTER_FIELDS, RECTANGLE_FIELDS

PIXELS = [255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255, 255, 255, 255, 255]


CHURN = 6


def module(builder):
    app = App(
        builder,
        "editor_canvas_test.json",
        "1",
        [("canvas", "editor_canvas.atz"), ("webidl", "webidl_llvm.atz")],
        [("canvas_component", "canvas.canvas_component_type"), ("texture", "canvas.texture_type")],
        "Canvas test",
    )
    kit = app.kit
    use = builder.use
    for name, text in [
        ("text_div", "div"),
        ("class_app", "ed_app"),
        ("text_label", "label"),
    ]:
        app.text(name, text)
    app.let(
        "host_handle_count",
        builder.call(
            builder.field(builder.use("webidl"), "intrinsic"),
            builder.record(
                builder.entry("iface", builder.string("")), builder.entry("member", builder.string("handle_count"))
            ),
        ),
    )
    app.let(
        "pixels",
        builder.call(
            builder.field(builder.use("llvm"), "data_dependency"),
            builder.record(
                builder.entry("name", builder.string("pixels")),
                builder.entry("element", builder.use("type_u8")),
                builder.entry(
                    "values",
                    builder.list_new(builder.module_builder.types_int(), *[builder.number(byte) for byte in PIXELS]),
                ),
            ),
        ),
    )

    def canvas_operation(function, *arguments):
        return kit.library_call(
            "canvas",
            function,
            builder.module_builder.as_(
                builder.field(app.field("canvas_component"), "state"),
                builder.lower(app._type("canvas.canvas_shared_ref")),
            ),
            *arguments,
        )

    def canvas_start_operation(function, *arguments):
        return kit.library_call(
            "canvas",
            function,
            builder.module_builder.as_(
                builder.field(use("canvas_component"), "state"), builder.lower(app._type("canvas.canvas_shared_ref"))
            ),
            *arguments,
        )

    # the canvas's child: a press logs its world position and the view's world rectangle (the test checks both
    # against the canvas's size and scale)
    logged = builder.sequence(
        builder.let("view", canvas_operation("canvas_view")),
        builder.let("writer", kit.library_call("json", "json_writer_new", kit.call("bytes_new", builder.tuple()))),
        kit.library_call("json", "json_writer_array_begin", use("writer")),
        kit.library_call("json", "json_writer_f64", use("writer"), builder.field(use("pointer"), "x")),
        kit.library_call("json", "json_writer_f64", use("writer"), builder.field(use("pointer"), "y")),
        *[
            kit.library_call("json", "json_writer_f64", use("writer"), builder.field(use("view"), field_name))
            for field_name in RECTANGLE_FIELDS
        ],
        kit.library_call("json", "json_writer_array_end", use("writer")),
        builder.let("buffer", written(builder, use("writer"))),
        kit.call("log", *kit.string_arguments(kit.bytes_string(use("buffer")))),
    )
    app.implement(
        "tool",
        "canvas.canvas_child_type",
        [
            (["down"], "pointer", "pointer_type", logged),
            (["move", "up", "dblclick"], "pointer", "pointer_type", builder.sequence()),
        ],
    )
    start = builder.sequence(
        # a canvas made and dropped CHURN times (in a scratch element) leaves no handle behind: the difference is
        # logged (the churn runs before the editor's own canvas: a page holds few WebGL contexts)
        builder.let("before", kit.call("host_handle_count")),
        builder.sequence(
            builder.let(
                "scratch", app.ui_call("element", use("root"), app.string("text_div"), app.string("class_app"))
            ),
            kit.for_(
                "i",
                0,
                builder.number(CHURN),
                "churn",
                builder.sequence(
                    builder.let(
                        "scratch_canvas",
                        kit.library_call(
                            "canvas",
                            "canvas_new",
                            use("scratch"),
                            app.handler("on_fit"),
                            app.child("tool"),
                            editor_canvas.default_options(
                                builder, kit, builder.lower(app._type("canvas.canvas_options_type"))
                            ),
                        ),
                    )
                ),
            ),
            app.ui_call("remove", use("scratch")),
        ),
        builder.let("after", kit.call("host_handle_count")),
        builder.sequence(
            builder.let("writer", kit.library_call("json", "json_writer_new", kit.call("bytes_new", builder.tuple()))),
            kit.library_call(
                "json",
                "json_writer_int",
                use("writer"),
                kit.subtract(
                    kit.call_method(use("after"), "wrap", kit.lower_use("type_i32")),
                    kit.call_method(use("before"), "wrap", kit.lower_use("type_i32")),
                ),
            ),
            builder.let("buffer", written(builder, use("writer"))),
            kit.call("log", *kit.string_arguments(kit.bytes_string(use("buffer")))),
        ),
        builder.let("main", app.ui_call("element", use("root"), app.string("text_div"), app.string("class_app"))),
        builder.let(
            "canvas_component",
            kit.library_call(
                "canvas",
                "canvas_new",
                use("main"),
                app.handler("on_fit"),
                app.child("tool"),
                editor_canvas.default_options(builder, kit, builder.lower(app._type("canvas.canvas_options_type"))),
            ),
        ),
        builder.let("texture", canvas_start_operation("canvas_texture_new")),
        # the pixels copied into a byte vec the texture upload borrows
        builder.let("pixel_bytes", kit.call("bytes_new", builder.tuple())),
        kit.call_method(
            use("pixel_bytes"), "extend", kit.string_of(kit.global_pointer("pixels"), builder.number(len(PIXELS)))
        ),
        canvas_start_operation(
            "canvas_texture_set", use("texture"), builder.number(2), builder.number(2), use("pixel_bytes")
        ),
    )
    fields = {name: kit.call_method(use(name), "move", builder.tuple()) for name in ["canvas_component", "texture"]}
    # the frame draws with every vector-layer call: the circle and line, a rectangle outline, a filled polygon (the
    # triangle under the circle) and a text (the check counts the overlay's drawn pixels and reads the triangle)
    app.frame(
        builder.sequence(
            canvas_operation("canvas_begin"),
            canvas_operation(
                "canvas_image",
                app.field("texture"),
                kit.f64(-10),
                kit.f64(-10),
                kit.f64(10),
                kit.f64(10),
                kit.f64(1),
            ),
            canvas_operation(
                "canvas_style",
                white(builder, kit, kit.f64(1)),
                kit.f64(2),
                constant(builder, kit, "canvas_blend", "normal"),
            ),
            canvas_operation("canvas_circle", kit.f64(0), kit.f64(0), kit.f64(15), kit.boolean(False)),
            canvas_operation("canvas_line", kit.f64(-20), kit.f64(20), kit.f64(20), kit.f64(20)),
            canvas_operation(
                "canvas_rectangle", kit.f64(-25), kit.f64(-25), kit.f64(25), kit.f64(25), kit.boolean(False)
            ),
            builder.let("points", kit.call("f64s_new", builder.tuple())),
            *[kit.call_method(use("points"), "push", kit.f64(coordinate)) for coordinate in [-6, 22, 6, 22, 0, 30]],
            canvas_operation("canvas_polygon", use("points"), kit.boolean(True)),
            canvas_operation("canvas_text", kit.f64(-30), kit.f64(-30), app.string("text_label")),
        )
    )
    app.event(
        "on_fit",
        builder.sequence(
            canvas_operation(
                "canvas_fit",
                builder.call(
                    builder.lower(builder.field(builder.use("canvas"), "rectangle_option_some")),
                    builder.module_builder.as_(
                        builder.record(
                            *[
                                entry(field_name, kit.f64(-10 if field_name in ("x0", "y0") else 10))
                                for field_name in RECTANGLE_FIELDS
                            ]
                        ),
                        builder.lower(builder.field(builder.use("canvas"), "rectangle_type")),
                    ),
                ),
            ),
            # the child taken in an event body (its `up` method's dependency and the upcast are distinct bindings)
            builder.let("child", app.child("tool")),
            builder.call(
                builder.field(use("child"), "up"),
                builder.module_builder.as_(
                    builder.record(
                        entry("kind", constant(builder, kit, "pointer_kind", "up")),
                        *[
                            entry(field_name, kit.f64(0))
                            for field_name, field_type in POINTER_FIELDS
                            if field_type == "type_f64"
                        ],
                        *[
                            entry(field_name, kit.call("option_f64_none", builder.tuple()))
                            for field_name, field_type in POINTER_FIELDS
                            if field_type == "option_f64_type"
                        ],
                        entry("button", kit.i32(0)),
                        *[entry(field_name, kit.boolean(False)) for field_name in ["shift", "control", "alt"]],
                    ),
                    kit.lower_use("pointer_type"),
                ),
            ),
        ),
    )
    # `tex_set_n(count)` / `tex_sub_n(count)`: the texture's upload (the whole 2x2 / the 1x1 rectangle at (0, 0)) from
    # the first `count` pixel bytes; a length other than 16 / 4 traps (the check calls each with the right length, then
    # with one byte less, on a page of its own)
    app.let("function_count_type", kit.function_type(["type_usize"], "type_void"))
    for name, function, dimensions in [
        ("tex_set_n", "canvas_texture_set", [2, 2]),
        ("tex_sub_n", "canvas_texture_sub_image", [0, 0, 1, 1]),
    ]:
        app.export(
            name,
            ["count"],
            "function_count_type",
            app.with_app(
                builder.let("pixel_bytes", kit.call("bytes_new", builder.tuple())),
                kit.call_method(
                    use("pixel_bytes"), "extend", kit.string_of(kit.global_pointer("pixels"), use("count"))
                ),
                canvas_operation(
                    function,
                    app.field("texture"),
                    *[builder.number(dimension) for dimension in dimensions],
                    use("pixel_bytes"),
                ),
            ),
        )
    return app.finish(start, fields, builder.sequence(), builder.sequence(), builder.sequence())
