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
    kit = app.kit
    use = builder.use
    for name, text in TEXTS.items():
        app.text(name, text)

    def canvas_state():
        """The canvas's state (what the canvas operations take; the app owns the component)."""
        return builder.module_builder.as_(
            builder.field(app.field("cv"), "state"), builder.lower(app._type("canvas.cv_sref"))
        )

    def canvas_operation(function, *arguments):
        return kit.lib("canvas", function, canvas_state(), *arguments)

    def recorder_operation(function, *arguments):
        return kit.lib("rec", function, app.field("rec"), *arguments)

    refresh = recorder_operation("rec_sync")
    # the canvas's child: the pointer events the canvas did not take record strokes
    app.implement(
        "tool",
        "canvas.cv_child_t",
        [
            *[
                (
                    method,
                    "ptr",
                    "pointer_t",
                    builder.match_of(
                        recorder_operation("rec_pointer", use("ptr")),
                        "_",
                        None,
                        builder.entry("some", builder.sequence(app.commit(), refresh)),
                        builder.entry("none", builder.sequence()),
                    ),
                )
                for method in ["down", "move", "up"]
            ],
            ("dblclick", "ptr", "pointer_t", builder.sequence()),
        ],
    )
    start = builder.sequence(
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
        builder.let("side", app.ui_call("el", use("main"), app.string("s_div"), app.string("s_side"))),
        builder.let(
            "b_clear",
            app.ui_call("button", use("side"), app.string("t_clear"), app.handler("on_clear")),
        ),
        builder.let("rec", kit.lib("rec", "rec_new", use("st"), app.string("k_strokes"))),
    )
    fields = {name: kit.m(use(name), "move", builder.tuple()) for name in ["cv", "rec", "b_clear"]}
    app.event("on_fit", canvas_operation("cv_fit", recorder_operation("rec_extent")))
    app.event("on_clear", builder.sequence(recorder_operation("rec_clear"), app.commit(), refresh))
    app.frame(
        builder.sequence(canvas_operation("cv_begin"), recorder_operation("rec_draw", canvas_state(), kit.f64(1)))
    )
    return app.finish(start, fields, refresh, builder.sequence(), builder.sequence())
