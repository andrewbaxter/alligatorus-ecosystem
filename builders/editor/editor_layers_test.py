"""editor-layers-test.atz: an editor with a layer list (editor-layers.atz) of three layers (ids 1, 2, 3: A, B, C) and
three buttons: one moves C first, one removes B, one adds and removes a layer CHURN times and logs how many WebIDL
handles that left behind (the rooting check: 0). A row's visibility and opacity write the document as undo levels
(tests/editor/editor-layers-test.att)."""

from ..eco_mb import entry
from . import editor_layers
from .app import App
from .editor_json import written

LAYERS = [(1, "n_a"), (2, "n_b"), (3, "n_c")]
CHURN = 50


def module(builder):
    app = App(
        builder,
        "editor-layers-test.json",
        "1",
        [("layers", editor_layers.FILE), ("webidl", "webidl-llvm.atz")],
        [
            ("b_move", "button_t"),
            ("b_remove", "button_t"),
            ("b_churn", "button_t"),
            ("ll", "layers.llc_t"),
        ],
    )
    kit = app.kit
    use = builder.use
    for name, text in [
        ("s_div", "div"),
        ("s_side", "ed_side"),
        ("k_layers", "layers"),
        ("s_move", "Move C first"),
        ("s_remove", "Remove B"),
        ("s_churn", "Churn"),
        ("n_x", "X"),
        ("n_a", "A"),
        ("n_b", "B"),
        ("n_c", "C"),
    ]:
        app.text(name, text)

    def layers_operation(function, *arguments):
        return kit.lib("layers", function, app.field("ll"), *arguments)

    app.let(
        "h_count",
        builder.call(
            builder.field(builder.use("webidl"), "intrinsic"),
            builder.record(entry("iface", builder.string("")), entry("member", builder.string("handle_count"))),
        ),
    )

    start = builder.sequence(
        builder.let("side", app.ui_call("el", use("root"), app.string("s_div"), app.string("s_side"))),
        builder.let(
            "b_move",
            app.ui_call("button", use("side"), app.string("s_move"), app.handler("on_move")),
        ),
        builder.let(
            "b_remove",
            app.ui_call("button", use("side"), app.string("s_remove"), app.handler("on_remove")),
        ),
        builder.let(
            "b_churn",
            app.ui_call("button", use("side"), app.string("s_churn"), app.handler("on_churn")),
        ),
        builder.let(
            "ll",
            kit.lib(
                "layers",
                "ll_new",
                use("st"),
                app.string("k_layers"),
                use("side"),
                app.handler("on_layer"),
            ),
        ),
        *[
            kit.lib("layers", "ll_add", use("ll"), builder.number(layer_id), app.string(name))
            for layer_id, name in LAYERS
        ],
    )
    fields = {name: kit.m(use(name), "move", builder.tuple()) for name in ["b_move", "b_remove", "b_churn", "ll"]}
    app.event("on_layer", app.commit())
    app.event("on_move", layers_operation("ll_move", builder.number(3), builder.number(0)))
    app.event("on_remove", builder.sequence(layers_operation("ll_remove", builder.number(2)), app.commit()))
    # a layer made and dropped CHURN times leaves no handle behind: the difference is logged
    app.event(
        "on_churn",
        builder.sequence(
            builder.let("before", kit.call("h_count")),
            kit.for_(
                "i",
                0,
                builder.number(CHURN),
                "churn",
                layers_operation("ll_add", builder.number(9), app.string("n_x")),
                layers_operation("ll_remove", builder.number(9)),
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
        ),
    )
    app.frame(builder.sequence())
    return app.finish(start, fields, layers_operation("ll_sync"), builder.sequence(), builder.sequence())
