"""editor_layers_test.atz: an editor with a layer list (editor_layers.atz) of three layers (ids 1, 2, 3: A, B, C) and
three buttons: one moves C first, one removes B, one adds and removes a layer CHURN times and logs how many WebIDL
handles that left behind (the rooting check: 0). A row's visibility and opacity write the document as undo levels
(tests/editor/editor_layers_test.att)."""

from ..source_builder import entry
from . import editor_layers
from .app import App
from .editor_json import written

LAYERS = [(1, "name_a"), (2, "name_b"), (3, "name_c")]
CHURN = 50


def module(builder):
    app = App(
        builder,
        "editor_layers_test.json",
        "1",
        [("layers", editor_layers.FILE), ("webidl", "webidl_llvm.atz")],
        [
            ("move_button", "button_type"),
            ("remove_button", "button_type"),
            ("churn_button", "button_type"),
            ("layers_component", "layers.layers_component_type"),
        ],
        "Layers test",
    )
    kit = app.kit
    use = builder.use
    for name, text in [
        ("text_div", "div"),
        ("class_side", "ed_side"),
        ("key_layers", "layers"),
        ("text_move", "Move C first"),
        ("text_remove", "Remove B"),
        ("text_churn", "Churn"),
        ("name_churn", "X"),
        ("name_a", "A"),
        ("name_b", "B"),
        ("name_c", "C"),
    ]:
        app.text(name, text)

    def layers_operation(function, *arguments):
        return kit.library_call("layers", function, app.field("layers_component"), *arguments)

    app.let(
        "host_handle_count",
        builder.call(
            builder.field(builder.use("webidl"), "intrinsic"),
            builder.record(entry("iface", builder.string("")), entry("member", builder.string("handle_count"))),
        ),
    )

    start = builder.sequence(
        builder.let("side", app.ui_call("element", use("root"), app.string("text_div"), app.string("class_side"))),
        builder.let(
            "move_button",
            app.ui_call("button", use("side"), app.string("text_move"), app.handler("on_move")),
        ),
        builder.let(
            "remove_button",
            app.ui_call("button", use("side"), app.string("text_remove"), app.handler("on_remove")),
        ),
        builder.let(
            "churn_button",
            app.ui_call("button", use("side"), app.string("text_churn"), app.handler("on_churn")),
        ),
        builder.let(
            "layers_component",
            kit.library_call(
                "layers",
                "layers_new",
                use("store"),
                app.string("key_layers"),
                use("side"),
                app.handler("on_layer"),
            ),
        ),
        *[
            kit.library_call(
                "layers", "layers_add", use("layers_component"), builder.number(layer_id), app.string(name)
            )
            for layer_id, name in LAYERS
        ],
    )
    fields = {
        name: kit.call_method(use(name), "move", builder.tuple())
        for name in ["move_button", "remove_button", "churn_button", "layers_component"]
    }
    app.event("on_layer", app.commit())
    app.event("on_move", layers_operation("layers_move", builder.number(3), builder.number(0)))
    app.event("on_remove", builder.sequence(layers_operation("layers_remove", builder.number(2)), app.commit()))
    # a layer made and dropped CHURN times leaves no handle behind: the difference is logged
    app.event(
        "on_churn",
        builder.sequence(
            builder.let("before", kit.call("host_handle_count")),
            kit.for_(
                "i",
                0,
                builder.number(CHURN),
                "churn",
                layers_operation("layers_add", builder.number(9), app.string("name_churn")),
                layers_operation("layers_remove", builder.number(9)),
            ),
            builder.let("after", kit.call("host_handle_count")),
            builder.sequence(
                builder.let(
                    "writer", kit.library_call("json", "json_writer_new", kit.call("bytes_new", builder.tuple()))
                ),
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
        ),
    )
    app.frame(builder.sequence())
    return app.finish(start, fields, layers_operation("layers_sync"), builder.sequence(), builder.sequence())
