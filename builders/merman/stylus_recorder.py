"""stylus-recorder.atz: an editor pane recording stylus strokes (editor-record.atz) on a drawing area
(editor-canvas.atz): every pointer sample with all its fields, a stroke per undo level, the strokes kept in
`stylus-recorder.json` next to this module; the middle and right buttons pan, the wheel zooms, and a button removes
every stroke. The app record owns the canvas, the recorder, the button and the listeners on the canvas element
(tests/merman/stylus-recorder.att)."""

from ..editor.app import App
from ..editor import editor_canvas, editor_record

TEXTS = {
    "s_div": "div",
    "s_app": "ed_app",
    "s_side": "ed_side",
    "k_strokes": "strokes",
    "t_clear": "Remove all strokes",
}


def module(builder):
    app = App(
        builder,
        "stylus-recorder.json",
        "2",
        [("canvas", editor_canvas.FILE), ("rec", editor_record.FILE)],
        [("cv", "canvas.cvc_t"), ("rec", "rec.rc_t"), ("b_clear", "button_t")],
    )
    k = app.k
    v = builder.use
    for name, text in TEXTS.items():
        app.text(name, text)

    def cvs():
        """The canvas's state (what the canvas operations take; the app owns the component)."""
        return builder.module_builder.as_(
            builder.field(app.g("cv"), "state"), builder.lower(app._type("canvas.cv_sref"))
        )

    def CV(fn, *args):
        return k.lib("canvas", fn, cvs(), *args)

    def REC(fn, *args):
        return k.lib("rec", fn, app.g("rec"), *args)

    refresh = REC("rec_sync")
    # the canvas's child: the pointer events the canvas did not take record strokes
    app.implement(
        "tool",
        "canvas.cv_child_t",
        [
            *[
                (
                    m,
                    "ptr",
                    "pointer_t",
                    builder.match_of(
                        REC("rec_pointer", v("ptr")),
                        "_",
                        None,
                        builder.entry("some", builder.sequence(app.commit(), refresh)),
                        builder.entry("none", builder.sequence()),
                    ),
                )
                for m in ["down", "move", "up"]
            ],
            ("dblclick", "ptr", "pointer_t", builder.sequence()),
        ],
    )
    start = builder.sequence(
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
        builder.let("side", app.ui("el", v("main"), app.s("s_div"), app.s("s_side"))),
        builder.let(
            "b_clear",
            app.ui("button", v("side"), app.s("t_clear"), app.handler("on_clear")),
        ),
        builder.let("rec", k.lib("rec", "rec_new", v("st"), app.s("k_strokes"))),
    )
    fields = {name: k.m(v(name), "move", builder.tuple()) for name in ["cv", "rec", "b_clear"]}
    app.event("on_fit", CV("cv_fit", REC("rec_extent")))
    app.event("on_clear", builder.sequence(REC("rec_clear"), app.commit(), refresh))
    app.frame(builder.sequence(CV("cv_begin"), REC("rec_draw", cvs(), k.f64(1))))
    return app.finish(start, fields, refresh, builder.sequence(), builder.sequence())
