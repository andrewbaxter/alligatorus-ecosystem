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
    k = app.k
    v = builder.use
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

    def LL(f, *args):
        return k.lib("layers", f, app.g("ll"), *args)

    app.let(
        "h_count",
        builder.call(
            builder.field(builder.use("webidl"), "intrinsic"),
            builder.record(entry("iface", builder.string("")), entry("member", builder.string("handle_count"))),
        ),
    )

    start = builder.sequence(
        builder.let("side", app.ui("el", v("root"), app.s("s_div"), app.s("s_side"))),
        builder.let(
            "b_move",
            app.ui("button", v("side"), app.s("s_move"), app.handler("on_move")),
        ),
        builder.let(
            "b_remove",
            app.ui("button", v("side"), app.s("s_remove"), app.handler("on_remove")),
        ),
        builder.let(
            "b_churn",
            app.ui("button", v("side"), app.s("s_churn"), app.handler("on_churn")),
        ),
        builder.let(
            "ll",
            k.lib(
                "layers",
                "ll_new",
                v("st"),
                app.s("k_layers"),
                v("side"),
                app.handler("on_layer"),
            ),
        ),
        *[k.lib("layers", "ll_add", v("ll"), builder.number(id_), app.s(name)) for id_, name in LAYERS],
    )
    fields = {name: k.m(v(name), "move", builder.tuple()) for name in ["b_move", "b_remove", "b_churn", "ll"]}
    app.event("on_layer", app.commit())
    app.event("on_move", LL("ll_move", builder.number(3), builder.number(0)))
    app.event("on_remove", builder.sequence(LL("ll_remove", builder.number(2)), app.commit()))
    # a layer made and dropped CHURN times leaves no handle behind: the difference is logged
    app.event(
        "on_churn",
        builder.sequence(
            builder.let("before", k.call("h_count")),
            k.for_(
                "i",
                0,
                builder.number(CHURN),
                "churn",
                LL("ll_add", builder.number(9), app.s("n_x")),
                LL("ll_remove", builder.number(9)),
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
        ),
    )
    app.frame(builder.sequence())
    return app.finish(start, fields, LL("ll_sync"), builder.sequence(), builder.sequence())
