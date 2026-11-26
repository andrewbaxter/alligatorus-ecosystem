"""editor_ui_test.atz: an editor with one control of each kind of editor_ui.atz, each writing its value into the
document (section `t`: 1 the button's count, 2 the slider, 3 the dropdown, 4 the checkbox, 5 the text field) as one
undo level; the document's values are shown back in the controls (tests/editor/editor_ui_test.att). The app record owns
the widgets (and so their listeners and elements) and the byte buffer the entries are written through.
"""

from ..source_builder import entry
from .app import App
from .editor_json import written


def module(builder):
    app = App(
        builder,
        "editor_ui_test.json",
        "1",
        [],
        [
            ("section", "state.section_type"),
            ("bump_button", "button_type"),
            ("size_range", "input_widget_type"),
            ("kind_select", "select_widget_type"),
            ("checkbox", "input_widget_type"),
            ("name_textbox", "input_widget_type"),
        ],
        "UI test",
    )
    kit = app.kit
    use = builder.use
    for name, text in [
        ("text_div", "div"),
        ("class_side", "ed_side"),
        ("text_section", "t"),
        ("text_bump", "Bump"),
        ("text_size", "Size"),
        ("text_kind", "Kind"),
        ("text_alpha", "alpha"),
        ("text_beta", "beta"),
        ("text_on", "On"),
        ("text_name", "Name"),
    ]:
        app.text(name, text)

    def state_call(function, *arguments):
        return kit.library_call("state", function, *arguments)

    def json_call(function, *arguments):
        return kit.library_call("json", function, *arguments)

    def put(entry_id, piece, value):
        """Writes the entry `entry_id` as the writer's `piece` of `value` and commits."""
        return builder.sequence(
            builder.let("writer", json_call("json_writer_new", kit.call("bytes_new", builder.tuple()))),
            json_call("json_writer_" + piece, use("writer"), value),
            state_call(
                "store_put",
                app.store(),
                app.field("section"),
                builder.number(entry_id),
                written(builder, use("writer")),
            ),
            app.commit(),
        )

    def entry_view(entry_id, some, none):
        """`some(text)` (a `str` view of the entry's copy) when the entry `entry_id` exists, else `none`."""
        return builder.match_of(
            state_call("store_get", app.store(), app.field("section"), builder.number(entry_id)),
            "text",
            None,
            entry("some", some(kit.bytes_string(use("text")))),
            entry("none", none),
        )

    def widget_element(name):
        """A widget's element (a borrow)."""
        return builder.field(app.field(name), "element")

    start = builder.sequence(
        builder.let("section", state_call("store_section", use("store"), app.string("text_section"))),
        builder.let("side", app.ui_call("element", use("root"), app.string("text_div"), app.string("class_side"))),
        builder.let("bump_button", app.ui_call("button", use("side"), app.string("text_bump"), app.handler("on_bump"))),
        builder.let(
            "size_range",
            app.ui_call(
                "range",
                use("side"),
                app.string("text_size"),
                kit.f64(0),
                kit.f64(10),
                kit.f64(0.5),
                kit.f64(2),
                app.handler("on_size"),
            ),
        ),
        builder.let("kind_select", app.ui_call("select", use("side"), app.string("text_kind"), app.handler("on_kind"))),
        app.ui_call("option", builder.field(use("kind_select"), "element"), app.string("text_alpha")),
        app.ui_call("option", builder.field(use("kind_select"), "element"), app.string("text_beta")),
        builder.let(
            "checkbox",
            app.ui_call("check", use("side"), app.string("text_on"), kit.boolean(False), app.handler("on_on")),
        ),
        builder.let(
            "name_textbox", app.ui_call("textbox", use("side"), app.string("text_name"), app.handler("on_name"))
        ),
    )
    fields = {
        "section": use("section"),
        **{
            widget: kit.call_method(use(widget), "move", builder.tuple())
            for widget in ["bump_button", "size_range", "kind_select", "checkbox", "name_textbox"]
        },
    }
    app.event(
        "on_bump",
        builder.sequence(
            builder.let("count", entry_view(1, lambda entry_text: json_call("json_read_int", entry_text), kit.i32(0))),
            put(1, "int", kit.add(use("count"), builder.number(1))),
        ),
    )
    app.event("on_size", put(2, "f64", app.ui_call("value", widget_element("size_range"))))
    app.event("on_kind", put(3, "int", app.ui_call("selected", widget_element("kind_select"))))
    app.event("on_on", put(4, "bool", app.ui_call("checked", widget_element("checkbox"))))
    app.event(
        "on_name",
        builder.sequence(
            builder.let("raw", app.ui_call("textbox_get", widget_element("name_textbox"))),
            put(5, "string", kit.bytes_string(use("raw"))),
        ),
    )
    app.frame(builder.sequence())
    sync = builder.sequence(
        kit.for_(
            "i",
            kit.number(0, "type_usize"),
            state_call("store_changed_count", app.store(), app.field("section")),
            "changed",
            builder.let("id", state_call("store_changed_at", app.store(), app.field("section"), use("i"))),
            builder.match_of(
                state_call("store_get", app.store(), app.field("section"), use("id")),
                "text",
                None,
                entry(
                    "some",
                    builder.sequence(
                        kit.if_(
                            kit.equal(use("id"), builder.number(2)),
                            app.ui_call(
                                "set_value",
                                widget_element("size_range"),
                                json_call("json_read_f64", kit.bytes_string(use("text"))),
                            ),
                        ),
                        kit.if_(
                            kit.equal(use("id"), builder.number(3)),
                            app.ui_call(
                                "set_selected",
                                widget_element("kind_select"),
                                json_call("json_read_int", kit.bytes_string(use("text"))),
                            ),
                        ),
                        kit.if_(
                            kit.equal(use("id"), builder.number(4)),
                            app.ui_call(
                                "set_checked", widget_element("checkbox"), json_call("json_read_bool", use("text"))
                            ),
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
        ),
        state_call("store_changed_clear", app.store(), app.field("section")),
    )
    return app.finish(start, fields, sync, builder.sequence(), builder.sequence())
