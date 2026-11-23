"""editor-canvas-test.atz: an editor showing editor-canvas.atz: a 2x2 texture over a world rectangle, a circle and a
line on the vector layer, the grid; its pointer and wheel events reach the canvas, a press reaches the child as
world coordinates, and the fit handler (an event body) takes the child itself and calls its `up`; the exports
`tex_set_n`/`tex_sub_n` upload the texture from a byte count the host picks (a length mismatch traps)
(tests/editor/editor-canvas-test.att). The app record owns the canvas, the texture and the four listeners on the canvas
element."""

from ..eco_mb import entry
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
        "editor-canvas-test.json",
        "1",
        [("canvas", "editor-canvas.atz"), ("webidl", "webidl-llvm.atz")],
        [("cv", "canvas.cvc_t"), ("tex", "canvas.tex_t")],
    )
    kit = app.kit
    use = builder.use
    for name, text in [
        ("s_div", "div"),
        ("s_app", "ed_app"),
        ("s_label", "label"),
    ]:
        app.text(name, text)
    app.let(
        "h_count",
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
            builder.field(builder.use("llvm"), "data_dep"),
            builder.record(
                builder.entry("name", builder.string("pixels")),
                builder.entry("elem", builder.use("t_u8")),
                builder.entry(
                    "values",
                    builder.list_new(builder.module_builder.types_int(), *[builder.number(byte) for byte in PIXELS]),
                ),
            ),
        ),
    )

    def canvas_operation(function, *arguments):
        return kit.lib(
            "canvas",
            function,
            builder.module_builder.as_(
                builder.field(app.field("cv"), "state"), builder.lower(app._type("canvas.cv_sref"))
            ),
            *arguments,
        )

    def canvas_start_operation(function, *arguments):
        return kit.lib(
            "canvas",
            function,
            builder.module_builder.as_(builder.field(use("cv"), "state"), builder.lower(app._type("canvas.cv_sref"))),
            *arguments,
        )

    # the canvas's child: a press logs its world position and the view's world rectangle (the test checks both
    # against the canvas's size and scale)
    logged = builder.sequence(
        builder.let("view", canvas_operation("cv_view")),
        builder.let("w", kit.lib("json", "jw_new", kit.call("bytes_new", builder.tuple()))),
        kit.lib("json", "jw_array_begin", use("w")),
        kit.lib("json", "jw_num", use("w"), builder.field(use("ptr"), "x")),
        kit.lib("json", "jw_num", use("w"), builder.field(use("ptr"), "y")),
        *[
            kit.lib("json", "jw_num", use("w"), builder.field(use("view"), field_name))
            for field_name in RECTANGLE_FIELDS
        ],
        kit.lib("json", "jw_array_end", use("w")),
        builder.let("buf", written(builder, use("w"))),
        kit.call("log", *kit.sargs(kit.bytes_str(use("buf")))),
    )
    app.implement(
        "tool",
        "canvas.cv_child_t",
        [("down", "ptr", "pointer_t", logged)]
        + [(method, "ptr", "pointer_t", builder.sequence()) for method in ["move", "up", "dblclick"]],
    )
    start = builder.sequence(
        # a canvas made and dropped CHURN times (in a scratch element) leaves no handle behind: the difference is
        # logged (the churn runs before the editor's own canvas: a page holds few WebGL contexts)
        builder.let("before", kit.call("h_count")),
        builder.sequence(
            builder.let("scratch", app.ui_call("el", use("root"), app.string("s_div"), app.string("s_app"))),
            kit.for_(
                "i",
                0,
                builder.number(CHURN),
                "churn",
                builder.sequence(
                    builder.let(
                        "c",
                        kit.lib(
                            "canvas",
                            "cv_new",
                            use("scratch"),
                            app.handler("on_fit"),
                            app.child("tool"),
                            editor_canvas.default_options(builder, kit, builder.lower(app._type("canvas.cv_opts_t"))),
                        ),
                    )
                ),
            ),
            app.ui_call("remove", use("scratch")),
        ),
        builder.let("after", kit.call("h_count")),
        builder.sequence(
            builder.let("w", kit.lib("json", "jw_new", kit.call("bytes_new", builder.tuple()))),
            kit.lib(
                "json",
                "jw_int",
                use("w"),
                kit.sub(
                    kit.m(use("after"), "wrap", kit.lo("t_i32")),
                    kit.m(use("before"), "wrap", kit.lo("t_i32")),
                ),
            ),
            builder.let("buf", written(builder, use("w"))),
            kit.call("log", *kit.sargs(kit.bytes_str(use("buf")))),
        ),
        builder.let("main", app.ui_call("el", use("root"), app.string("s_div"), app.string("s_app"))),
        builder.let(
            "cv",
            kit.lib(
                "canvas",
                "cv_new",
                use("main"),
                app.handler("on_fit"),
                app.child("tool"),
                editor_canvas.default_options(builder, kit, builder.lower(app._type("canvas.cv_opts_t"))),
            ),
        ),
        builder.let("tex", canvas_start_operation("cv_tex_new")),
        # the pixels copied into a byte vec the texture upload borrows
        builder.let("px", kit.call("bytes_new", builder.tuple())),
        kit.m(use("px"), "extend", kit.str_of(kit.gptr("pixels"), builder.number(len(PIXELS)))),
        canvas_start_operation("cv_tex_set", use("tex"), builder.number(2), builder.number(2), use("px")),
    )
    fields = {name: kit.m(use(name), "move", builder.tuple()) for name in ["cv", "tex"]}
    # the frame draws with every vector-layer call: the circle and line, a rectangle outline, a filled polygon (the
    # triangle under the circle) and a text (the check counts the overlay's drawn pixels and reads the triangle)
    app.frame(
        builder.sequence(
            canvas_operation("cv_begin"),
            canvas_operation(
                "cv_image",
                app.field("tex"),
                kit.f64(-10),
                kit.f64(-10),
                kit.f64(10),
                kit.f64(10),
                kit.f64(1),
            ),
            canvas_operation(
                "cv_style",
                white(builder, kit, kit.f64(1)),
                kit.f64(2),
                constant(builder, kit, "cblend", "normal"),
            ),
            canvas_operation("cv_circle", kit.f64(0), kit.f64(0), kit.f64(15), kit.b(False)),
            canvas_operation("cv_line", kit.f64(-20), kit.f64(20), kit.f64(20), kit.f64(20)),
            canvas_operation("cv_rect", kit.f64(-25), kit.f64(-25), kit.f64(25), kit.f64(25), kit.b(False)),
            builder.let("pts", kit.call("f64s_new", builder.tuple())),
            *[kit.m(use("pts"), "push", kit.f64(coordinate)) for coordinate in [-6, 22, 6, 22, 0, 30]],
            canvas_operation("cv_polygon", use("pts"), kit.b(True)),
            canvas_operation("cv_text", kit.f64(-30), kit.f64(-30), app.string("s_label")),
        )
    )
    app.event(
        "on_fit",
        builder.sequence(
            canvas_operation(
                "cv_fit",
                builder.call(
                    builder.lower(builder.field(builder.use("canvas"), "rect_opt_some")),
                    builder.module_builder.as_(
                        builder.record(
                            *[
                                entry(field_name, kit.f64(-10 if field_name in ("x0", "y0") else 10))
                                for field_name in RECTANGLE_FIELDS
                            ]
                        ),
                        builder.lower(builder.field(builder.use("canvas"), "rect_t")),
                    ),
                ),
            ),
            # the child taken in an event body (its `up` method's dependency and the upcast are distinct bindings)
            builder.let("child", app.child("tool")),
            builder.call(
                builder.field(use("child"), "up"),
                builder.module_builder.as_(
                    builder.record(
                        entry("kind", constant(builder, kit, "pkind", "up")),
                        *[
                            entry(field_name, kit.f64(0))
                            for field_name, field_type in POINTER_FIELDS
                            if field_type == "t_f64"
                        ],
                        *[
                            entry(field_name, kit.call("opt_f64_none", builder.tuple()))
                            for field_name, field_type in POINTER_FIELDS
                            if field_type == "opt_f64_t"
                        ],
                        entry("button", kit.i32(0)),
                        *[entry(field_name, kit.b(False)) for field_name in ["shift", "ctrl", "alt"]],
                    ),
                    kit.lo("pointer_t"),
                ),
            ),
        ),
    )
    # `tex_set_n(n)` / `tex_sub_n(n)`: the texture's upload (the whole 2x2 / the 1x1 rectangle at (0, 0)) from the
    # first `n` pixel bytes; a length other than 16 / 4 traps (the check calls each with the right length, then with
    # one byte less, on a page of its own)
    app.let("fn_n_t", kit.fn_t(["t_usize"], "t_void"))
    for name, function, dimensions in [("tex_set_n", "cv_tex_set", [2, 2]), ("tex_sub_n", "cv_tex_sub", [0, 0, 1, 1])]:
        app.export(
            name,
            ["n"],
            "fn_n_t",
            app.with_app(
                builder.let("px", kit.call("bytes_new", builder.tuple())),
                kit.m(use("px"), "extend", kit.str_of(kit.gptr("pixels"), use("n"))),
                canvas_operation(
                    function, app.field("tex"), *[builder.number(dimension) for dimension in dimensions], use("px")
                ),
            ),
        )
    return app.finish(start, fields, builder.sequence(), builder.sequence(), builder.sequence())
