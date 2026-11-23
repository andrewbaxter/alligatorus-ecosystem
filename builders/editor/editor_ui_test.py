"""editor-ui-test.atz: an editor with one control of each kind of editor-ui.atz, each writing its value into the
document (section `t`: 1 the button's count, 2 the slider, 3 the dropdown, 4 the checkbox, 5 the text field) as one
undo level; the document's values are shown back in the controls (tests/editor/editor-ui-test.att). The app record owns
the widgets (and so their listeners and elements) and the byte buffer the entries are written through.
"""

from ..eco_mb import entry
from .app import App
from .editor_json import written


def module(builder):
    app = App(
        builder,
        "editor-ui-test.json",
        "1",
        [],
        [
            ("sec", "state.sec_t"),
            ("btn", "button_t"),
            ("rng", "inputw_t"),
            ("sel", "selectw_t"),
            ("chk", "inputw_t"),
            ("txt", "inputw_t"),
        ],
    )
    k = app.k
    v = builder.use
    for name, text in [
        ("s_div", "div"),
        ("s_side", "ed_side"),
        ("s_t", "t"),
        ("s_bump", "Bump"),
        ("s_size", "Size"),
        ("s_kind", "Kind"),
        ("s_a", "alpha"),
        ("s_b", "beta"),
        ("s_on", "On"),
        ("s_name", "Name"),
    ]:
        app.text(name, text)

    def S(f, *args):
        return k.lib("state", f, *args)

    def J(f, *args):
        return k.lib("json", f, *args)

    def put(id_, piece, value):
        """Writes the entry `id_` as the writer's `piece` of `value` and commits."""
        return builder.sequence(
            builder.let("w", J("jw_new", k.call("bytes_new", builder.tuple()))),
            J("jw_" + piece, v("w"), value),
            S("st_put", app.st(), app.g("sec"), builder.number(id_), written(builder, v("w"))),
            app.commit(),
        )

    def entry_view(id_, some, none):
        """`some(text)` (a `str` view of the entry's copy) when the entry `id_` exists, else `none`."""
        return builder.match_of(
            S("st_get", app.st(), app.g("sec"), builder.number(id_)),
            "text",
            None,
            entry("some", some(k.bytes_str(v("text")))),
            entry("none", none),
        )

    def widget_el(name):
        """A widget's element (a borrow)."""
        return builder.field(app.g(name), "el")

    start = builder.sequence(
        builder.let("sec", S("st_section", v("st"), app.s("s_t"))),
        builder.let("side", app.ui("el", v("root"), app.s("s_div"), app.s("s_side"))),
        builder.let("btn", app.ui("button", v("side"), app.s("s_bump"), app.handler("on_bump"))),
        builder.let(
            "rng",
            app.ui(
                "range",
                v("side"),
                app.s("s_size"),
                k.f64(0),
                k.f64(10),
                k.f64(0.5),
                k.f64(2),
                app.handler("on_size"),
            ),
        ),
        builder.let("sel", app.ui("select", v("side"), app.s("s_kind"), app.handler("on_kind"))),
        app.ui("option", builder.field(v("sel"), "el"), app.s("s_a")),
        app.ui("option", builder.field(v("sel"), "el"), app.s("s_b")),
        builder.let(
            "chk",
            app.ui("check", v("side"), app.s("s_on"), k.b(False), app.handler("on_on")),
        ),
        builder.let("txt", app.ui("textbox", v("side"), app.s("s_name"), app.handler("on_name"))),
    )
    fields = {
        "sec": v("sec"),
        **{w: k.m(v(w), "move", builder.tuple()) for w in ["btn", "rng", "sel", "chk", "txt"]},
    }
    app.event(
        "on_bump",
        builder.sequence(
            builder.let("n", entry_view(1, lambda t: J("jr_int", t), k.i32(0))),
            put(1, "int", k.add(v("n"), builder.number(1))),
        ),
    )
    app.event("on_size", put(2, "num", app.ui("value", widget_el("rng"))))
    app.event("on_kind", put(3, "int", app.ui("selected", widget_el("sel"))))
    app.event("on_on", put(4, "bool", app.ui("checked", widget_el("chk"))))
    app.event(
        "on_name",
        builder.sequence(
            builder.let("raw", app.ui("textbox_get", widget_el("txt"))),
            put(5, "string", k.bytes_str(v("raw"))),
        ),
    )
    app.frame(builder.sequence())
    sync = builder.sequence(
        k.for_(
            "i",
            k.num(0, "t_usize"),
            S("st_changed_count", app.st(), app.g("sec")),
            "changed",
            builder.let("id", S("st_changed_at", app.st(), app.g("sec"), v("i"))),
            builder.match_of(
                S("st_get", app.st(), app.g("sec"), v("id")),
                "text",
                None,
                entry(
                    "some",
                    builder.sequence(
                        k.if_(
                            k.eq(v("id"), builder.number(2)),
                            app.ui("set_value", widget_el("rng"), J("jr_num", k.bytes_str(v("text")))),
                        ),
                        k.if_(
                            k.eq(v("id"), builder.number(3)),
                            app.ui("set_selected", widget_el("sel"), J("jr_int", k.bytes_str(v("text")))),
                        ),
                        k.if_(
                            k.eq(v("id"), builder.number(4)),
                            app.ui("set_checked", widget_el("chk"), J("jr_bool", v("text"))),
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
        ),
        S("st_changed_clear", app.st(), app.g("sec")),
    )
    return app.finish(start, fields, sync, builder.sequence(), builder.sequence())
