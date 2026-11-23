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
from .editor_types import POINTER_FIELDS, RECT_FIELDS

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
    k = app.k
    v = builder.use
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
                    "values", builder.list_new(builder.module_builder.types_int(), *[builder.number(b) for b in PIXELS])
                ),
            ),
        ),
    )

    def C(f, *args):
        return k.lib(
            "canvas",
            f,
            builder.module_builder.as_(builder.field(app.g("cv"), "state"), builder.lower(app._type("canvas.cv_sref"))),
            *args,
        )

    def C0(f, *args):
        return k.lib(
            "canvas",
            f,
            builder.module_builder.as_(builder.field(v("cv"), "state"), builder.lower(app._type("canvas.cv_sref"))),
            *args,
        )

    # the canvas's child: a press logs its world position and the view's world rectangle (the test checks both
    # against the canvas's size and scale)
    logged = builder.sequence(
        builder.let("view", C("cv_view")),
        builder.let("w", k.lib("json", "jw_new", k.call("bytes_new", builder.tuple()))),
        k.lib("json", "jw_array_begin", v("w")),
        k.lib("json", "jw_num", v("w"), builder.field(v("ptr"), "x")),
        k.lib("json", "jw_num", v("w"), builder.field(v("ptr"), "y")),
        *[k.lib("json", "jw_num", v("w"), builder.field(v("view"), n)) for n in RECT_FIELDS],
        k.lib("json", "jw_array_end", v("w")),
        builder.let("buf", written(builder, v("w"))),
        k.call("log", *k.sargs(k.bytes_str(v("buf")))),
    )
    app.implement(
        "tool",
        "canvas.cv_child_t",
        [("down", "ptr", "pointer_t", logged)]
        + [(m, "ptr", "pointer_t", builder.sequence()) for m in ["move", "up", "dblclick"]],
    )
    start = builder.sequence(
        # a canvas made and dropped CHURN times (in a scratch element) leaves no handle behind: the difference is
        # logged (the churn runs before the editor's own canvas: a page holds few WebGL contexts)
        builder.let("before", k.call("h_count")),
        builder.sequence(
            builder.let("scratch", app.ui("el", v("root"), app.s("s_div"), app.s("s_app"))),
            k.for_(
                "i",
                0,
                builder.number(CHURN),
                "churn",
                builder.sequence(
                    builder.let(
                        "c",
                        k.lib(
                            "canvas",
                            "cv_new",
                            v("scratch"),
                            app.handler("on_fit"),
                            app.child("tool"),
                            editor_canvas.default_opts(builder, k, builder.lower(app._type("canvas.cv_opts_t"))),
                        ),
                    )
                ),
            ),
            app.ui("remove", v("scratch")),
        ),
        builder.let("after", k.call("h_count")),
        builder.sequence(
            builder.let("w", k.lib("json", "jw_new", k.call("bytes_new", builder.tuple()))),
            k.lib(
                "json",
                "jw_int",
                v("w"),
                k.sub(
                    k.m(v("after"), "wrap", k.lo("t_i32")),
                    k.m(v("before"), "wrap", k.lo("t_i32")),
                ),
            ),
            builder.let("buf", written(builder, v("w"))),
            k.call("log", *k.sargs(k.bytes_str(v("buf")))),
        ),
        builder.let("main", app.ui("el", v("root"), app.s("s_div"), app.s("s_app"))),
        builder.let(
            "cv",
            k.lib(
                "canvas",
                "cv_new",
                v("main"),
                app.handler("on_fit"),
                app.child("tool"),
                editor_canvas.default_opts(builder, k, builder.lower(app._type("canvas.cv_opts_t"))),
            ),
        ),
        builder.let("tex", C0("cv_tex_new")),
        # the pixels copied into a byte vec the texture upload borrows
        builder.let("px", k.call("bytes_new", builder.tuple())),
        k.m(v("px"), "extend", k.str_of(k.gptr("pixels"), builder.number(len(PIXELS)))),
        C0("cv_tex_set", v("tex"), builder.number(2), builder.number(2), v("px")),
    )
    fields = {name: k.m(v(name), "move", builder.tuple()) for name in ["cv", "tex"]}
    # the frame draws with every vector-layer call: the circle and line, a rectangle outline, a filled polygon (the
    # triangle under the circle) and a text (the check counts the overlay's drawn pixels and reads the triangle)
    app.frame(
        builder.sequence(
            C("cv_begin"),
            C(
                "cv_image",
                app.g("tex"),
                k.f64(-10),
                k.f64(-10),
                k.f64(10),
                k.f64(10),
                k.f64(1),
            ),
            C(
                "cv_style",
                white(builder, k, k.f64(1)),
                k.f64(2),
                constant(builder, k, "cblend", "normal"),
            ),
            C("cv_circle", k.f64(0), k.f64(0), k.f64(15), k.b(False)),
            C("cv_line", k.f64(-20), k.f64(20), k.f64(20), k.f64(20)),
            C("cv_rect", k.f64(-25), k.f64(-25), k.f64(25), k.f64(25), k.b(False)),
            builder.let("pts", k.call("f64s_new", builder.tuple())),
            *[k.m(v("pts"), "push", k.f64(c)) for c in [-6, 22, 6, 22, 0, 30]],
            C("cv_polygon", v("pts"), k.b(True)),
            C("cv_text", k.f64(-30), k.f64(-30), app.s("s_label")),
        )
    )
    app.event(
        "on_fit",
        builder.sequence(
            C(
                "cv_fit",
                builder.call(
                    builder.lower(builder.field(builder.use("canvas"), "rect_opt_some")),
                    builder.module_builder.as_(
                        builder.record(*[entry(f, k.f64(-10 if f in ("x0", "y0") else 10)) for f in RECT_FIELDS]),
                        builder.lower(builder.field(builder.use("canvas"), "rect_t")),
                    ),
                ),
            ),
            # the child taken in an event body (its `up` method's dependency and the upcast are distinct bindings)
            builder.let("child", app.child("tool")),
            builder.call(
                builder.field(v("child"), "up"),
                builder.module_builder.as_(
                    builder.record(
                        entry("kind", constant(builder, k, "pkind", "up")),
                        *[entry(f, k.f64(0)) for f, t in POINTER_FIELDS if t == "t_f64"],
                        *[
                            entry(f, k.call("opt_f64_none", builder.tuple()))
                            for f, t in POINTER_FIELDS
                            if t == "opt_f64_t"
                        ],
                        entry("button", k.i32(0)),
                        *[entry(f, k.b(False)) for f in ["shift", "ctrl", "alt"]],
                    ),
                    k.lo("pointer_t"),
                ),
            ),
        ),
    )
    # `tex_set_n(n)` / `tex_sub_n(n)`: the texture's upload (the whole 2x2 / the 1x1 rectangle at (0, 0)) from the
    # first `n` pixel bytes; a length other than 16 / 4 traps (the check calls each with the right length, then with
    # one byte less, on a page of its own)
    app.let("fn_n_t", k.fn_t(["t_usize"], "t_void"))
    for name, f, dims in [("tex_set_n", "cv_tex_set", [2, 2]), ("tex_sub_n", "cv_tex_sub", [0, 0, 1, 1])]:
        app.export(
            name,
            ["n"],
            "fn_n_t",
            app.with_app(
                builder.let("px", k.call("bytes_new", builder.tuple())),
                k.m(v("px"), "extend", k.str_of(k.gptr("pixels"), v("n"))),
                C(f, app.g("tex"), *[builder.number(d) for d in dims], v("px")),
            ),
        )
    return app.finish(start, fields, builder.sequence(), builder.sequence(), builder.sequence())
