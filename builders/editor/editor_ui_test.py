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
    kit = app.kit
    use = builder.use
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

    def state_call(function, *arguments):
        return kit.lib("state", function, *arguments)

    def json_call(function, *arguments):
        return kit.lib("json", function, *arguments)

    def put(entry_id, piece, value):
        """Writes the entry `id_` as the writer's `piece` of `value` and commits."""
        return builder.sequence(
            builder.let("w", json_call("jw_new", kit.call("bytes_new", builder.tuple()))),
            json_call("jw_" + piece, use("w"), value),
            state_call("st_put", app.store(), app.field("sec"), builder.number(entry_id), written(builder, use("w"))),
            app.commit(),
        )

    def entry_view(entry_id, some, none):
        """`some(text)` (a `str` view of the entry's copy) when the entry `id_` exists, else `none`."""
        return builder.match_of(
            state_call("st_get", app.store(), app.field("sec"), builder.number(entry_id)),
            "text",
            None,
            entry("some", some(kit.bytes_str(use("text")))),
            entry("none", none),
        )

    def widget_element(name):
        """A widget's element (a borrow)."""
        return builder.field(app.field(name), "el")

    start = builder.sequence(
        builder.let("sec", state_call("st_section", use("st"), app.string("s_t"))),
        builder.let("side", app.ui_call("el", use("root"), app.string("s_div"), app.string("s_side"))),
        builder.let("btn", app.ui_call("button", use("side"), app.string("s_bump"), app.handler("on_bump"))),
        builder.let(
            "rng",
            app.ui_call(
                "range",
                use("side"),
                app.string("s_size"),
                kit.f64(0),
                kit.f64(10),
                kit.f64(0.5),
                kit.f64(2),
                app.handler("on_size"),
            ),
        ),
        builder.let("sel", app.ui_call("select", use("side"), app.string("s_kind"), app.handler("on_kind"))),
        app.ui_call("option", builder.field(use("sel"), "el"), app.string("s_a")),
        app.ui_call("option", builder.field(use("sel"), "el"), app.string("s_b")),
        builder.let(
            "chk",
            app.ui_call("check", use("side"), app.string("s_on"), kit.b(False), app.handler("on_on")),
        ),
        builder.let("txt", app.ui_call("textbox", use("side"), app.string("s_name"), app.handler("on_name"))),
    )
    fields = {
        "sec": use("sec"),
        **{widget: kit.m(use(widget), "move", builder.tuple()) for widget in ["btn", "rng", "sel", "chk", "txt"]},
    }
    app.event(
        "on_bump",
        builder.sequence(
            builder.let("n", entry_view(1, lambda entry_text: json_call("jr_int", entry_text), kit.i32(0))),
            put(1, "int", kit.add(use("n"), builder.number(1))),
        ),
    )
    app.event("on_size", put(2, "num", app.ui_call("value", widget_element("rng"))))
    app.event("on_kind", put(3, "int", app.ui_call("selected", widget_element("sel"))))
    app.event("on_on", put(4, "bool", app.ui_call("checked", widget_element("chk"))))
    app.event(
        "on_name",
        builder.sequence(
            builder.let("raw", app.ui_call("textbox_get", widget_element("txt"))),
            put(5, "string", kit.bytes_str(use("raw"))),
        ),
    )
    app.frame(builder.sequence())
    sync = builder.sequence(
        kit.for_(
            "i",
            kit.num(0, "t_usize"),
            state_call("st_changed_count", app.store(), app.field("sec")),
            "changed",
            builder.let("id", state_call("st_changed_at", app.store(), app.field("sec"), use("i"))),
            builder.match_of(
                state_call("st_get", app.store(), app.field("sec"), use("id")),
                "text",
                None,
                entry(
                    "some",
                    builder.sequence(
                        kit.if_(
                            kit.eq(use("id"), builder.number(2)),
                            app.ui_call(
                                "set_value", widget_element("rng"), json_call("jr_num", kit.bytes_str(use("text")))
                            ),
                        ),
                        kit.if_(
                            kit.eq(use("id"), builder.number(3)),
                            app.ui_call(
                                "set_selected", widget_element("sel"), json_call("jr_int", kit.bytes_str(use("text")))
                            ),
                        ),
                        kit.if_(
                            kit.eq(use("id"), builder.number(4)),
                            app.ui_call("set_checked", widget_element("chk"), json_call("jr_bool", use("text"))),
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
        ),
        state_call("st_changed_clear", app.store(), app.field("sec")),
    )
    return app.finish(start, fields, sync, builder.sequence(), builder.sequence())
