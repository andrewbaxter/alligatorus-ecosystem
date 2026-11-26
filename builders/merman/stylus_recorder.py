"""stylus_recorder.atz: an editor pane recording stylus strokes (editor_record.atz) on a drawing area
(editor_canvas.atz): every pointer sample with all its fields, a stroke per undo level, the strokes kept in
`stylus_recorder.json` next to this module; the middle and right buttons pan, the wheel zooms, and a button removes
every stroke. The app record owns the canvas, the recorder, the button and the listeners on the canvas element
(tests/merman/stylus_recorder.att)."""

from ..editor.app import App
from ..editor import editor_canvas, editor_record

TEXTS = {
    "text_div": "div",
    "class_app": "ed_app",
    "class_side": "ed_side",
    "key_strokes": "strokes",
    "text_clear": "Remove all strokes",
}


def module(builder):
    app = App(
        builder,
        "stylus_recorder.json",
        "2",
        [("canvas", editor_canvas.FILE), ("recorder", editor_record.FILE)],
        [
            ("canvas_component", "canvas.canvas_component_type"),
            ("recorder", "recorder.recorder_type"),
            ("clear_button", "button_type"),
        ],
        "Stylus recorder",
    )
    kit = app.kit
    use = builder.use
    for name, text in TEXTS.items():
        app.text(name, text)

    def canvas_state():
        """The canvas's state (what the canvas operations take; the app owns the component)."""
        return builder.module_builder.as_(
            builder.field(app.field("canvas_component"), "state"), builder.lower(app._type("canvas.canvas_shared_ref"))
        )

    def canvas_operation(function, *arguments):
        return kit.library_call("canvas", function, canvas_state(), *arguments)

    def recorder_operation(function, *arguments):
        return kit.library_call("recorder", function, app.field("recorder"), *arguments)

    refresh = recorder_operation("recorder_sync")
    # the canvas's child: the pointer events the canvas did not take record strokes
    app.implement(
        "tool",
        "canvas.canvas_child_type",
        [
            *[
                (
                    method,
                    "pointer",
                    "pointer_type",
                    builder.match_of(
                        recorder_operation("recorder_pointer", use("pointer")),
                        "_",
                        None,
                        builder.entry("some", builder.sequence(app.commit(), refresh)),
                        builder.entry("none", builder.sequence()),
                    ),
                )
                for method in ["down", "move", "up"]
            ],
            ("dblclick", "pointer", "pointer_type", builder.sequence()),
        ],
    )
    start = builder.sequence(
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
        builder.let("side", app.ui_call("element", use("main"), app.string("text_div"), app.string("class_side"))),
        builder.let(
            "clear_button",
            app.ui_call("button", use("side"), app.string("text_clear"), app.handler("on_clear")),
        ),
        builder.let("recorder", kit.library_call("recorder", "recorder_new", use("store"), app.string("key_strokes"))),
    )
    fields = {
        name: kit.call_method(use(name), "move", builder.tuple())
        for name in ["canvas_component", "recorder", "clear_button"]
    }
    app.event("on_fit", canvas_operation("canvas_fit", recorder_operation("recorder_extent")))
    app.event("on_clear", builder.sequence(recorder_operation("recorder_clear"), app.commit(), refresh))
    app.frame(
        builder.sequence(
            canvas_operation("canvas_begin"), recorder_operation("recorder_draw", canvas_state(), kit.f64(1))
        )
    )
    return app.finish(start, fields, refresh, builder.sequence(), builder.sequence())
