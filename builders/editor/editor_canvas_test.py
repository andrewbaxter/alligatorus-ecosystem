"""editor-canvas-test.atz: an editor showing editor-canvas.atz: a 2x2 texture over a world rectangle, a circle and a
line on the vector layer, the grid; its pointer and wheel events reach the canvas, a press reaches the child as
world coordinates, and the fit handler (an event body) takes the child itself and calls its `up`; the exports
`tex_set_n`/`tex_sub_n` upload the texture from a byte count the host picks (a length mismatch traps)
(tests/editor/editor-canvas-test.att). The app record owns the canvas, the texture and the four listeners on the canvas
element."""

from ..eco_mb import p
from .app import App
from .editor_json import written
from . import editor_canvas
from .component import constant, white
from .editor_types import POINTER_FIELDS, RECT_FIELDS

PIXELS = [255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255, 255, 255, 255, 255]


CHURN = 6


def module(e):
    app = App(
        e,
        "editor-canvas-test.json",
        "1",
        [("canvas", "editor-canvas.atz"), ("webidl", "webidl-llvm.atz")],
        [("cv", "canvas.cvc_t"), ("tex", "canvas.tex_t")],
    )
    k = app.k
    v = e.v
    for name, text in [
        ("s_div", "div"),
        ("s_app", "ed_app"),
        ("s_label", "label"),
    ]:
        app.text(name, text)
    app.let(
        "h_count",
        e.call(
            e.fld(e.v("webidl"), "intrinsic"),
            e.rec(e.p("iface", e.s("")), e.p("member", e.s("handle_count"))),
        ),
    )
    app.let(
        "pixels",
        e.call(
            e.fld(e.v("llvm"), "data_dep"),
            e.rec(
                e.p("name", e.s("pixels")),
                e.p("elem", e.v("t_u8")),
                e.p("values", e.list_new(e.mb.types_int(), *[e.n(b) for b in PIXELS])),
            ),
        ),
    )

    def C(f, *args):
        return k.lib(
            "canvas",
            f,
            e.mb.as_(e.fld(app.g("cv"), "state"), e.lower(app._type("canvas.cv_sref"))),
            *args,
        )

    def C0(f, *args):
        return k.lib(
            "canvas",
            f,
            e.mb.as_(e.fld(v("cv"), "state"), e.lower(app._type("canvas.cv_sref"))),
            *args,
        )

    # the canvas's child: a press logs its world position and the view's world rectangle (the test checks both
    # against the canvas's size and scale)
    logged = e.seq(
        e.let("view", C("cv_view")),
        e.let("w", k.lib("json", "jw_new", k.call("bytes_new", e.tup()))),
        k.lib("json", "jw_array_begin", v("w")),
        k.lib("json", "jw_num", v("w"), e.fld(v("ptr"), "x")),
        k.lib("json", "jw_num", v("w"), e.fld(v("ptr"), "y")),
        *[k.lib("json", "jw_num", v("w"), e.fld(v("view"), n)) for n in RECT_FIELDS],
        k.lib("json", "jw_array_end", v("w")),
        e.let("buf", written(e, v("w"))),
        k.call("log", e.fld(v("buf"), "data"), e.fld(v("buf"), "len")),
    )
    app.implement(
        "tool",
        "canvas.cv_child_t",
        [("down", "ptr", "pointer_t", logged)] + [(m, "ptr", "pointer_t", e.seq()) for m in ["move", "up", "dblclick"]],
    )
    start = e.seq(
        # a canvas made and dropped CHURN times (in a scratch element) leaves no handle behind: the difference is
        # logged (the churn runs before the editor's own canvas: a page holds few WebGL contexts)
        e.let("before", k.call("h_count")),
        e.seq(
            e.let("scratch", app.ui("el", v("root"), app.s("s_div"), app.s("s_app"))),
            k.for_(
                "i",
                0,
                e.n(CHURN),
                "churn",
                e.seq(
                    e.let(
                        "c",
                        k.lib(
                            "canvas",
                            "cv_new",
                            v("scratch"),
                            app.handler("on_fit"),
                            app.child("tool"),
                            editor_canvas.default_opts(e, k, e.lower(app._type("canvas.cv_opts_t"))),
                        ),
                    )
                ),
            ),
            app.ui("remove", v("scratch")),
        ),
        e.let("after", k.call("h_count")),
        e.seq(
            e.let("w", k.lib("json", "jw_new", k.call("bytes_new", e.tup()))),
            k.lib(
                "json",
                "jw_int",
                v("w"),
                k.sub(
                    k.m(v("after"), "wrap", k.lo("t_i32")),
                    k.m(v("before"), "wrap", k.lo("t_i32")),
                ),
            ),
            e.let("buf", written(e, v("w"))),
            k.call("log", e.fld(v("buf"), "data"), e.fld(v("buf"), "len")),
        ),
        e.let("main", app.ui("el", v("root"), app.s("s_div"), app.s("s_app"))),
        e.let(
            "cv",
            k.lib(
                "canvas",
                "cv_new",
                v("main"),
                app.handler("on_fit"),
                app.child("tool"),
                editor_canvas.default_opts(e, k, e.lower(app._type("canvas.cv_opts_t"))),
            ),
        ),
        e.let("tex", C0("cv_tex_new")),
        # the pixels copied into a byte vec the texture upload borrows
        e.let("px", k.call("bytes_new", e.tup())),
        k.m(v("px"), "extend", k.str_of(k.gptr("pixels"), e.n(len(PIXELS)))),
        C0("cv_tex_set", v("tex"), e.n(2), e.n(2), v("px")),
    )
    fields = {name: k.m(v(name), "move", e.tup()) for name in ["cv", "tex"]}
    # the frame draws with every vector-layer call: the circle and line, a rectangle outline, a filled polygon (the
    # triangle under the circle) and a text (the check counts the overlay's drawn pixels and reads the triangle)
    app.frame(
        e.seq(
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
                white(e, k, k.f64(1)),
                k.f64(2),
                constant(e, k, "cblend", "normal"),
            ),
            C("cv_circle", k.f64(0), k.f64(0), k.f64(15), k.b(False)),
            C("cv_line", k.f64(-20), k.f64(20), k.f64(20), k.f64(20)),
            C("cv_rect", k.f64(-25), k.f64(-25), k.f64(25), k.f64(25), k.b(False)),
            e.let("pts", k.call("f64s_new", e.tup())),
            *[k.m(v("pts"), "push", k.f64(c)) for c in [-6, 22, 6, 22, 0, 30]],
            C("cv_polygon", v("pts"), k.b(True)),
            C("cv_text", k.f64(-30), k.f64(-30), app.s("s_label")),
        )
    )
    app.event(
        "on_fit",
        e.seq(
            C(
                "cv_fit",
                e.call(
                    e.lower(e.fld(e.v("canvas"), "rect_opt_some")),
                    e.mb.as_(
                        e.rec(*[p(f, k.f64(-10 if f in ("x0", "y0") else 10)) for f in RECT_FIELDS]),
                        e.lower(e.fld(e.v("canvas"), "rect_t")),
                    ),
                ),
            ),
            # the child taken in an event body (its `up` method's dependency and the upcast are distinct bindings)
            e.let("child", app.child("tool")),
            e.call(
                e.fld(v("child"), "up"),
                e.mb.as_(
                    e.rec(
                        p("kind", constant(e, k, "pkind", "up")),
                        *[p(f, k.f64(0)) for f, t in POINTER_FIELDS if t == "t_f64"],
                        *[p(f, k.call("opt_f64_none", e.tup())) for f, t in POINTER_FIELDS if t == "opt_f64_t"],
                        p("button", k.i32(0)),
                        *[p(f, k.b(False)) for f in ["shift", "ctrl", "alt"]],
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
                e.let("px", k.call("bytes_new", e.tup())),
                k.m(v("px"), "extend", k.str_of(k.gptr("pixels"), v("n"))),
                C(f, app.g("tex"), *[e.n(d) for d in dims], v("px")),
            ),
        )
    return app.finish(start, fields, e.seq(), e.seq(), e.seq())
