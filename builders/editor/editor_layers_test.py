"""editor-layers-test.atz: an editor with a layer list (editor-layers.atz) of three layers (ids 1, 2, 3: A, B, C) and
three buttons: one moves C first, one removes B, one adds and removes a layer CHURN times and logs how many WebIDL
handles that left behind (the rooting check: 0). A row's visibility and opacity write the document as undo levels
(tests/editor/editor-layers-test.att)."""

from ..eco_mb import p
from . import editor_layers
from .app import App
from .editor_json import written

LAYERS = [(1, "n_a"), (2, "n_b"), (3, "n_c")]
CHURN = 50


def module(e):
    app = App(
        e,
        "editor-layers-test.json",
        "1",
        [("layers", editor_layers.FILE), ("webidl", "webidl-llvm.atz")],
        [
            ("b_move", "button_t"),
            ("b_remove", "button_t"),
            ("b_churn", "button_t"),
            ("ll", "layers.llc_t"),
        ],
        "Layers test",
    )
    k = app.k
    v = e.v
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
        e.call(
            e.fld(e.v("webidl"), "intrinsic"),
            e.rec(p("iface", e.s("")), p("member", e.s("handle_count"))),
        ),
    )

    start = e.seq(
        e.let("side", app.ui("el", v("root"), app.s("s_div"), app.s("s_side"))),
        e.let(
            "b_move",
            app.ui("button", v("side"), app.s("s_move"), app.handler("on_move")),
        ),
        e.let(
            "b_remove",
            app.ui("button", v("side"), app.s("s_remove"), app.handler("on_remove")),
        ),
        e.let(
            "b_churn",
            app.ui("button", v("side"), app.s("s_churn"), app.handler("on_churn")),
        ),
        e.let(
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
        *[k.lib("layers", "ll_add", v("ll"), e.n(id_), app.s(name)) for id_, name in LAYERS],
    )
    fields = {name: k.m(v(name), "move", e.tup()) for name in ["b_move", "b_remove", "b_churn", "ll"]}
    app.event("on_layer", app.commit())
    app.event("on_move", LL("ll_move", e.n(3), e.n(0)))
    app.event("on_remove", e.seq(LL("ll_remove", e.n(2)), app.commit()))
    # a layer made and dropped CHURN times leaves no handle behind: the difference is logged
    app.event(
        "on_churn",
        e.seq(
            e.let("before", k.call("h_count")),
            k.for_(
                "i",
                0,
                e.n(CHURN),
                "churn",
                LL("ll_add", e.n(9), app.s("n_x")),
                LL("ll_remove", e.n(9)),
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
                k.call("log", *k.sargs(k.bytes_str(v("buf")))),
            ),
        ),
    )
    app.frame(e.seq())
    return app.finish(start, fields, LL("ll_sync"), e.seq(), e.seq())
