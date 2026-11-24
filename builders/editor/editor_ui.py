"""editor_ui.atz: the DOM controls of the editor components (llvm target; dependencies over webidl_llvm.atz's hooks,
typed with the ecosystem's libraries).

Types (exported): `str` and `bytes` are editor_types.atz's (a text dependency's `str` is `Kit.string_constant`);
elements are webidl_llvm.atz handles, owned (`element_type`, released when the binding holding them drops) or raw
(`element_raw`, a borrowed use), for `Element`, `HTMLInputElement` (`input_*`), `HTMLSelectElement` (`select_*`),
`Event` (`event_*`), `KeyboardEvent` (`key_*`), `MouseEvent` (`mouse_*`), `PointerEvent` (`pev_*`), `WheelEvent`
(`wheel_*`), `Node` (`node_raw`) and `EventTarget` (`target_raw`); `ev_cb`, `key_cb`, `mouse_cb`, `pev_cb` and
`wheel_cb` are the callables (closure_llvm.atz) of event handlers, `callable(event_type)` (`key_type`, ...): the `call`
takes the owned event of the handler's interface, released when the handler returns unless moved; `frame_cb` is
`callable(f64)` (the frame's time).

`init(root)` adds the stylesheet (classes `ed_*`, styled only with the ide's `--merman-*` variables) to `root`;
`style(parent, css)` adds a component's own stylesheet (a `str`) under `parent`.
`el(parent, tag, class)` appends an element (an owned `Element` handle); `text(el, s)` sets its
text; `attribute(el, name, value)` and `attribute_number(el, name, x)` (`x` as its shortest text) set attributes;
`hide(el, hidden)` (`hidden` a bool); `class(el, s)`
replaces its classes; `remove(el)` detaches an element, `dup(el)` is another owned handle of it (a JS object is shared
by its handles). `listen_<event>(target, cb)` listens for `event` (`click`, `input`, `change` with an `ev_cb`,
`keydown` a `key_cb`, `pointerdown`/`pointermove`/`pointerup`/`pointercancel`/`contextmenu` a `pev_cb`, `dblclick` a
`mouse_cb`, `wheel` a `wheel_cb`: the event's interface is the spec's, webidl.atz's typed listener hook, so a handler
never casts its event) with the callable `cb` (owned: the listener keeps it) and yields the listener record (owned;
it holds a handle of its own to the target): dropped, it removes the listener and releases its JS function, that
handle and the callable. A synthetic event (`dispatchEvent`) of another interface under the type throws a JS
TypeError and never reaches the handler.

Bare inputs: `row(parent, label)` appends a labeled row (an owned `Element`), `input(parent, kind)` an input of the
type `kind` (a `str`: `"text"`, `"color"`, ...; an owned `HTMLInputElement`), `input_range(parent, min, max, step,
value)` a slider and `input_check(parent, checked)` a checkbox. Controls, each a labeled row appended to `parent`
with one such input, take their callable `cb` owned (the listener keeps it) and yield a widget record `{el,
listener}` (owned: the element and the listener reporting its event, both released when the widget is dropped):
`button(parent, label, cb)` (no row: the button itself, reporting `click`; `button_type`, `el` an `Element`);
`range(parent, label, min, max, step, value, cb)` (a slider reporting `input`), `check(parent, label, checked, cb)`
(a checkbox reporting `change`; `checked` a bool), `textbox(parent, label, cb)` (a text field reporting `change`) and
`color(parent,
label, cb)` (a color picker reporting `input`) (`input_widget_type`, `el` an `HTMLInputElement`); `select(parent, label,
cb)` (a dropdown reporting `change`, its options added with `option(select, text)`; `select_widget_type`, `el` an
`HTMLSelectElement`). Their values: `value(el)` / `set_value(el, x)` (a slider's number),
`selected(el)` / `set_selected(el, i)`, `checked(el)` / `set_checked(el, on)` (bools), `textbox_get(el, into)` (appends
the
text to the `bytes` vec `into`) / `textbox_set(el, s)`, `color_get(el)` (its color as an `(f64, f64, f64)` tuple,
0..1) / `color_set(el, rgb)`.

Events: `prevent(ev)` and `stop(ev)` prevent the default action and stop the propagation. `now()` is the page's
clock (ms).

Frames: the editor draws only when something may have changed. `frame_set(cb)` makes the callable `cb` (`frame_cb`,
owned: the frame state keeps it until `frame_clear()`) the frame handler; `invalidate()` requests one animation frame
for it unless one is pending (every listener made with `listen_<event>` invalidates after its handler ran, so a DOM
event redraws; a component doing work over frames invalidates from the frame); the handler calls `frame_begin()` first
(the request is spent: the handler's own invalidation requests the next); `frame_clear()` cancels a pending frame and
forgets the handler."""

from ..collections import vec
from ..collections import closure as closure_lib
from ..source_builder import entry
from . import component, editor_types
from .component import record
from ..numeric import text_llvm
from ..llvm.kit import Kit, library

FILE = "editor_ui.atz"

CSS = """
.ed_app [hidden] { display: none !important; }
.ed_app { display: flex; flex: 1 1 0; min-width: 0; min-height: 0; background: var(--merman-background);
  color: var(--merman-text-color); font-family: var(--merman-font-family); font-size: var(--merman-font-size); }
.ed_row { display: flex; flex-direction: row; align-items: center; gap: var(--merman-spacing-inline_gap); }
.ed_col { display: flex; flex-direction: column; gap: var(--merman-spacing-inline_gap); }
.ed_side { flex: none; width: 20em; overflow: auto; padding: var(--merman-spacing-panel);
  border-left: 1px solid var(--merman-hover-color); display: flex; flex-direction: column;
  gap: var(--merman-spacing-panel); }
.ed_section { display: flex; flex-direction: column; gap: var(--merman-spacing-inline_gap); }
.ed_heading { font-weight: bold; }
.ed_label { flex: none; min-width: 6em; opacity: 0.8; }
.ed_button, .ed_input { font: inherit; color: inherit; background: var(--merman-details-background);
  border: 1px solid var(--merman-hover-color); border-radius: 0.3em;
  padding: var(--merman-spacing-row_transverse) var(--merman-spacing-row_converse); }
.ed_button { cursor: pointer; }
.ed_button:hover, .ed_input:focus { border-color: var(--merman-cursor-color); outline: none; }
input[type=range].ed_input { flex: 1 1 0; min-width: 0; padding: 0; accent-color: var(--merman-cursor-color); }
input[type=checkbox].ed_input { accent-color: var(--merman-cursor-color); }
input[type=text].ed_input, select.ed_input { flex: 1 1 0; min-width: 0; }
.ed_status { opacity: 0.6; }
"""

HOOKS = [
    # the checked downcasts: a new handle of the interface (none when the object is not one)
    ("host_as_element", "cast", "Element", ""),
    ("host_as_target", "cast", "EventTarget", ""),
    ("host_as_input", "cast", "HTMLInputElement", ""),
    ("host_as_select", "cast", "HTMLSelectElement", ""),
    ("host_owner", "get", "Node", "ownerDocument"),
    ("host_create", "op", "Document", "createElement"),
    ("host_append", "op", "Node", "appendChild"),
    ("host_insert_before", "op", "Node", "insertBefore"),
    ("host_remove", "op", "Element", "remove"),
    ("host_text", "set", "Node", "textContent"),
    ("host_class", "set", "Element", "className"),
    ("host_set_attribute", "op", "Element", "setAttribute"),
    ("host_get_attribute", "op", "Element", "getAttribute"),
    ("host_remove_attribute", "op", "Element", "removeAttribute"),
    ("host_listen", "op", "EventTarget", "addEventListener"),
    ("host_frame_callback", "callback", "FrameRequestCallback", ""),
    ("host_request_animation_frame", "op", "Window", "requestAnimationFrame"),
    ("host_cancel_animation_frame", "op", "Window", "cancelAnimationFrame"),
    ("host_performance", "get", "Window", "performance"),
    ("host_now", "op", "Performance", "now"),
    ("host_prevent", "op", "Event", "preventDefault"),
    ("host_stop", "op", "Event", "stopPropagation"),
    ("host_value_number", "get", "HTMLInputElement", "valueAsNumber"),
    ("host_set_value_number", "set", "HTMLInputElement", "valueAsNumber"),
    ("host_checked", "get", "HTMLInputElement", "checked"),
    ("host_set_checked", "set", "HTMLInputElement", "checked"),
    ("host_value_string", "get", "HTMLInputElement", "value"),
    ("host_key", "get", "KeyboardEvent", "key"),
    ("host_set_value_string", "set", "HTMLInputElement", "value"),
    ("host_selected", "get", "HTMLSelectElement", "selectedIndex"),
    ("host_set_selected", "set", "HTMLSelectElement", "selectedIndex"),
    ("host_string_length", "intrinsic", "", "string_length"),
    ("host_string_copy", "intrinsic", "", "string_copy"),
]

# The handle types bound: (binding prefix, interface; None: `handle_any()`, the handle of anything JS hands over:
# functions and strings), each under `<prefix>_<field>` (`t` the owned type; `opt`/`some`/`none` the raw handle's
# option for a hook's optional or nullable argument).
HANDLE_FIELDS = ["raw", "type", "ref", "mut", "opt", "some", "none"]
HANDLES = [
    ("key", "KeyboardEvent"),
    ("mouse", "MouseEvent"),
    ("pointer_event", "PointerEvent"),
    ("wheel", "WheelEvent"),
    ("node", "Node"),
    ("element", "Element"),
    ("target", "EventTarget"),
    ("document", "Document"),
    ("window", "Window"),
    ("event", "Event"),
    ("input", "HTMLInputElement"),
    ("select", "HTMLSelectElement"),
    ("performance", "Performance"),
    ("listener_function", "EventListener"),
    ("frame_function", "FrameRequestCallback"),
    ("any", None),
]

TEXTS = {
    "text_style": "style",
    "text_div": "div",
    "text_span": "span",
    "text_button": "button",
    "text_input": "input",
    "text_select": "select",
    "text_option": "option",
    "text_type": "type",
    "text_range": "range",
    "text_checkbox": "checkbox",
    "text_text_field": "text",
    "text_color": "color",
    "text_min": "min",
    "text_max": "max",
    "text_step": "step",
    "text_hidden": "hidden",
    "text_css": CSS,
    "text_hex_digits": "0123456789abcdef",
    "text_empty": "",
    "class_row": "ed_row",
    "class_label": "ed_label",
    "class_button": "ed_button",
    "class_input": "ed_input",
}

# The callables (closure_llvm.atz): (name, argument type). An event handler's takes the owned event of its listener's
# interface (`ev_cb` an `Event`, `key_cb` a `KeyboardEvent`, ...); `frame_cb` the frame's time.
CALLABLES = [
    ("event_callable", "event_type"),
    ("key_callable", "key_type"),
    ("mouse_callable", "mouse_type"),
    ("pointer_event_callable", "pointer_event_type"),
    ("wheel_callable", "wheel_type"),
    ("frame_callable", "type_f64"),
]
# The events listened for (`listen_<event>`), each with its handler's callable: the event's static interface is the
# spec's (webidl.atz meets the interfaces webref's event data declares for it; the callback hook of the event refuses
# a handler of any other interface).
LISTEN_EVENTS = {
    "click": "event_callable",
    "input": "event_callable",
    "change": "event_callable",
    "keydown": "key_callable",
    "pointerdown": "pointer_event_callable",
    "pointermove": "pointer_event_callable",
    "pointerup": "pointer_event_callable",
    "pointercancel": "pointer_event_callable",
    "contextmenu": "pointer_event_callable",
    "dblclick": "mouse_callable",
    "wheel": "wheel_callable",
}

# The names the module exports beside its widgets: the string, byte vec, handle and callable types.
SHARED_TYPES = (
    [
        "type_pointer_u8",
        "string_type",
        "string_of",
        "bytes_type",
        "bytes_ref",
        "bytes_mut",
        "bytes_new",
        "rgb_type",
    ]
    + [pre + "_" + suffix for pre, _ in HANDLES for suffix in ["raw", "type", "ref", "mut"]]
    + [cb + "_" + suffix for cb, _ in CALLABLES for suffix in ["type", "ref"]]
)
WIDGETS = [("button", "element_type"), ("input_widget", "input_type"), ("select_widget", "select_type")]
TYPE_EXPORTS = (
    SHARED_TYPES
    + ["listener_type"]
    + [widget + "_" + suffix for widget, _ in WIDGETS for suffix in ["type", "ref", "mut"]]
)
EXPORTS = [
    "init",
    "style",
    "element",
    "text",
    "attribute",
    "attribute_number",
    "hide",
    "class",
    "remove",
    "duplicate",
    "hex_byte",
    "append",
    "insert_before",
    *["listen_" + ev for ev in LISTEN_EVENTS],
    "row",
    "input",
    "input_range",
    "input_check",
    "input_text",
    "select_element",
    "button",
    "range",
    "select",
    "option",
    "check",
    "textbox",
    "color",
    "color_get",
    "color_set",
    "value",
    "set_value",
    "selected",
    "set_selected",
    "checked",
    "set_checked",
    "textbox_get",
    "key",
    "textbox_set",
    "prevent",
    "stop",
    "now",
    "frame_set",
    "frame_clear",
    "frame_begin",
    "invalidate",
]


def hook_options(builder, statements):
    """Binds the options of a hook's optional text (`opt_bytes_*`, over webidl's `bytes_type`) and boolean
    (`opt_bool_*`) arguments, in a module with `webidl`, `option` and the llvm types bound."""
    for prefix, element in [
        ("option_bytes", builder.field(builder.use("webidl"), "bytes_type")),
        ("option_bool", builder.use("type_bool")),
    ]:
        statements.append(
            builder.let(prefix + "_definition", builder.call(builder.field(builder.use("option"), "type"), element))
        )
        for part, key in [("type", "type"), ("some", "some"), ("none", "none")]:
            statements.append(builder.let(prefix + "_" + part, builder.field(builder.use(prefix + "_definition"), key)))


def shared_types(builder, kit, statements):
    """The types every editor module shares, made here: the handles, the callables, the byte vec and the string."""
    kit.bind(statements)
    statements.append(builder.let("webidl", builder.import_local("webidl", "webidl_llvm.atz")))
    # the hooks' string copy fills vec storage from the host: the sys-only key (registry.py SYS_IMPORTERS)
    statements.append(builder.let("vec_system", builder.import_local("vec_system", vec.FILE_SYS)))
    statements.append(builder.let("vec_data_key", builder.field(builder.use("vec_system"), "data_key")))
    statements.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    statements.append(builder.let("text_library", builder.import_local("text_library", text_llvm.FILE)))
    statements.append(builder.let("libc", builder.import_local("libc", "libc_core.atz")))
    statements.append(builder.let("closure", builder.import_local("closure", closure_lib.FILE)))
    statements.append(builder.let("types", builder.import_local("types", editor_types.FILE)))
    for export_name in editor_types.EXPORTS:
        statements.append(builder.let(export_name, builder.field(builder.use("types"), export_name)))
    for prefix, interface in HANDLES:
        statements.append(
            builder.let(
                "handle_" + prefix,
                (
                    builder.call(builder.field(builder.use("webidl"), "handle_any"), builder.tuple())
                    if interface is None
                    else builder.call(builder.field(builder.use("webidl"), "handle"), builder.string(interface))
                ),
            )
        )
        for part in HANDLE_FIELDS:
            statements.append(
                builder.let(
                    prefix + "_" + part,
                    builder.field(builder.use("handle_" + prefix), "type" if part == "type" else part),
                )
            )
    hook_options(builder, statements)
    for name, argument in CALLABLES:
        statements.append(
            builder.let(
                name + "_definition",
                builder.call(
                    builder.field(builder.use("closure"), "callable"),
                    builder.record(entry("arg", builder.use(argument)), entry("ret", builder.use("type_void"))),
                ),
            )
        )
        for part in ["type", "ref", "mut"]:
            statements.append(
                builder.let(
                    name + "_" + part,
                    builder.field(builder.use(name + "_definition"), "type" if part == "type" else part),
                )
            )


def module(builder):
    kit = Kit(builder)
    statements = []
    shared_types(builder, kit, statements)

    # The listener record's layout and its removal dependency, declared over the layout.
    statements.append(builder.let("record", builder.import_local("record", component.RECORD_FILE)))
    statements.append(
        builder.let(
            "host_unlisten",
            builder.call(
                builder.field(builder.use("webidl"), "op"),
                builder.record(
                    entry("iface", builder.string("EventTarget")),
                    entry("member", builder.string("removeEventListener")),
                ),
            ),
        )
    )
    use = builder.use
    # The frame state: a record holding the handler's JS function (which owns the handler closure) and the pending
    # request's id (none when no frame is requested).
    record(
        builder,
        statements,
        "frame_state",
        [("function", "frame_function_type"), ("pending", "option_i32_type")],
    )
    # the module's one global: a static block holding an option of the owned frame state (none until `frame_set`,
    # none again after `frame_clear`: assigning it drops the state)
    statements.append(
        builder.let(
            "frame_state_option_definition",
            builder.call(builder.field(builder.use("option"), "type"), builder.use("frame_state_type")),
        )
    )
    for part, field_name in [("type", "type"), ("mut", "mut"), ("some", "some"), ("none", "none")]:
        statements.append(
            builder.let(
                "frame_state_option_" + part, builder.field(builder.use("frame_state_option_definition"), field_name)
            )
        )
    statements.append(
        builder.let(
            "frame_cell_struct",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("state", builder.use("frame_state_option_type"))),
            ),
        )
    )
    statements.append(
        builder.let(
            "frame_cell_layout",
            builder.call(builder.field(builder.use("record"), "over"), builder.use("frame_cell_struct")),
        )
    )
    statements.append(builder.let("frame_cell_raw", builder.field(builder.use("frame_cell_layout"), "raw")))
    statements.append(
        builder.let(
            "ui_frame",
            builder.call(
                builder.field(builder.use("llvm"), "allocation_dependency"),
                builder.record(
                    entry("name", builder.string("ui_frame")), entry("type", builder.use("frame_cell_struct"))
                ),
            ),
        )
    )
    # The listener record and its owned type: dropping a listener removes it (`unlisten`, over the record's handle),
    # then the record's destroy drops its target and function handles (the function's owning the wrapper, which owns
    # the handler it calls) and frees it.
    statements.append(
        builder.let(
            "listener_struct",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    entry("target", builder.use("target_type")),
                    entry("event_name", builder.use("bytes_type")),
                    entry("function", builder.use("listener_function_type")),
                ),
            ),
        )
    )
    statements.append(
        builder.let(
            "listener_layout",
            builder.call(builder.field(builder.use("record"), "over"), builder.use("listener_struct")),
        )
    )
    statements.append(builder.let("listener_raw", builder.field(builder.use("listener_layout"), "raw")))
    kit.dependency(
        statements,
        "unlisten",
        ["listener_record"],
        ["listener_raw"],
        "type_void",
        builder.sequence(
            kit.call(
                "host_unlisten",
                builder.field(use("listener_record"), "target"),
                *kit.string_arguments(kit.bytes_string(builder.field(use("listener_record"), "event_name"))),
                kit.call("any_some", builder.field(use("listener_record"), "function")),
                kit.call("any_none"),
            ),
        ),
    )

    # The listener's owned type over the struct and the dependency.
    statements.append(
        builder.let(
            "listener_definition",
            builder.call(
                builder.field(builder.use("record"), "owning"),
                builder.record(entry("struct", builder.use("listener_struct")), entry("drop", builder.use("unlisten"))),
            ),
        )
    )
    statements.append(builder.let("listener_type", builder.field(builder.use("listener_definition"), "type")))
    statements.append(builder.let("listener_new", builder.field(builder.use("listener_definition"), "new")))

    # The widget records and the dependencies; a listener's callback hook per event (`h_listener_<event>`: the
    # event typed as its static interface).
    for bind, kind, interface, member in HOOKS + [
        ("host_listener_" + event_name, "callback", "EventListener", event_name) for event_name in LISTEN_EVENTS
    ]:
        statements.append(
            builder.let(
                bind,
                builder.call(
                    builder.field(builder.use("webidl"), kind),
                    builder.record(entry("iface", builder.string(interface)), entry("member", builder.string(member))),
                ),
            )
        )
    for name, text in TEXTS.items():
        kit.text(statements, name, text)
    for event_name in LISTEN_EVENTS:
        kit.text(statements, "event_name_" + event_name, event_name)
    for widget, element_type in WIDGETS:
        statements.append(
            builder.let(
                widget + "_definition",
                builder.call(
                    builder.field(builder.use("record"), "type"),
                    builder.record(
                        entry(
                            "fields",
                            builder.record(
                                entry("element", builder.use(element_type)),
                                entry("listener", builder.use("listener_type")),
                            ),
                        )
                    ),
                ),
            )
        )
        for part in ["type", "new", "ref", "mut"]:
            statements.append(
                builder.let(
                    widget + "_" + part,
                    builder.field(builder.use(widget + "_definition"), "type" if part == "type" else part),
                )
            )

    def string_arguments(value):
        return kit.string_arguments(value)

    def text_arguments(name):
        return kit.string_arguments(kit.string_constant(name))

    def text_string(name):
        return kit.string_constant(name)

    def dep(name, parameters, types, return_type, body):
        kit.dependency(statements, name, parameters, types, return_type, body)

    def return_payload(option):
        """Returns the payload of the option `opt`, a downcast that holds here (none traps)."""
        return builder.match_of(
            option,
            "cast",
            None,
            entry("some", kit.return_(kit.call_method(use("cast"), "move", builder.tuple()))),
            entry("none", component.trap(builder)),
        )

    # The owned document of a node (an element in a document has one; a missing one traps).
    dep(
        "node_doc",
        ["node"],
        ["node_ref"],
        "document_type",
        builder.match_of(
            kit.call("host_owner", use("node")),
            "owner_document",
            None,
            entry("some", kit.return_(kit.call_method(use("owner_document"), "move", builder.tuple()))),
            entry("none", component.trap(builder)),
        ),
    )

    def with_document(node, *rest):
        """Statements run with `doc`, the owned document of `node`."""
        return [builder.let("document", kit.call("node_doc", node)), *rest]

    dep(
        "style",
        ["parent", "css"],
        ["node_ref", "string_type"],
        "type_void",
        builder.sequence(
            *with_document(
                use("parent"),
                builder.let(
                    "style",
                    kit.call(
                        "host_create", use("document"), *text_arguments("text_style"), kit.call("option_bytes_none")
                    ),
                ),
                kit.call(
                    "host_text",
                    use("style"),
                    kit.call("option_bytes_some", builder.tuple(*string_arguments(use("css")))),
                ),
                kit.call("host_append", use("parent"), use("style")),
            )
        ),
    )
    dep("init", ["root"], ["element_ref"], "type_void", kit.call("style", use("root"), text_string("text_css")))
    dep(
        "element",
        ["parent", "tag", "class_name"],
        ["node_ref", "string_type", "string_type"],
        "element_type",
        builder.sequence(
            *with_document(
                use("parent"),
                builder.let(
                    "element",
                    kit.call(
                        "host_create", use("document"), *string_arguments(use("tag")), kit.call("option_bytes_none")
                    ),
                ),
                kit.if_(
                    kit.greater(builder.field(use("class_name"), "len"), builder.number(0)),
                    kit.call("host_class", use("element"), *string_arguments(use("class_name"))),
                ),
                kit.call("host_append", use("parent"), use("element")),
                builder.return_(kit.call_method(use("element"), "move", builder.tuple())),
            )
        ),
    )

    def el(parent, tag, class_name):
        return kit.call("element", parent, text_string(tag), text_string(class_name))

    dep(
        "text",
        ["element", "text"],
        ["node_ref", "string_type"],
        "type_void",
        kit.call(
            "host_text", use("element"), kit.call("option_bytes_some", builder.tuple(*string_arguments(use("text"))))
        ),
    )
    dep(
        "attribute",
        ["element", "name", "value"],
        ["element_ref", "string_type", "string_type"],
        "type_void",
        kit.call("host_set_attribute", use("element"), *string_arguments(use("name")), *string_arguments(use("value"))),
    )

    def read_string(handle, into):
        """Appends the JS string handle `h` (owned) to the byte vec `into` (the hooks' u32 byte count is wasm32's
        `usize`)."""
        return [
            builder.let("length", kit.call("host_string_length", use(handle))),
            builder.let("offset", kit.number(builder.field(use(into), "len"), "type_usize")),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                use("length"),
                "grow",
                kit.call_method(use(into), "push", builder.number(0)),
            ),
            kit.call(
                "host_string_copy",
                use(handle),
                kit.add(builder.module_builder.field(use(into), kit.lower_use("vec_data_key")), use("offset")),
                use("length"),
            ),
        ]

    # a number attribute: the shortest text of the double (text_llvm.atz)
    dep(
        "attribute_number",
        ["element", "name", "number"],
        ["element_ref", "string_type", "type_f64"],
        "type_void",
        builder.sequence(
            builder.let("buffer", kit.call("bytes_new", builder.tuple())),
            builder.let(
                "formatted",
                kit.library_call("text_library", "f64_text", kit.mut(use("buffer"), "bytes"), use("number")),
            ),
            kit.call(
                "host_set_attribute",
                use("element"),
                *string_arguments(use("name")),
                *string_arguments(use("formatted")),
            ),
        ),
    )
    dep(
        "hide",
        ["element", "hidden"],
        ["element_ref", "type_bool"],
        "type_void",
        kit.if_else(
            use("hidden"),
            kit.call(
                "host_set_attribute", use("element"), *text_arguments("text_hidden"), *text_arguments("text_hidden")
            ),
            kit.call("host_remove_attribute", use("element"), *text_arguments("text_hidden")),
        ),
    )
    dep(
        "class",
        ["element", "class_name"],
        ["element_ref", "string_type"],
        "type_void",
        kit.call("host_class", use("element"), *string_arguments(use("class_name"))),
    )
    dep("remove", ["element"], ["element_ref"], "type_void", kit.call("host_remove", use("element")))
    # Another owned handle of an element (a JS object is shared by its handles: each is released on its own): the
    # element's cast to its own interface.
    dep(
        "duplicate",
        ["element"],
        ["element_ref"],
        "element_type",
        return_payload(kit.call("host_as_element", use("element"))),
    )
    dep(
        "append",
        ["parent", "element"],
        ["node_ref", "node_ref"],
        "type_void",
        kit.call("host_append", use("parent"), use("element")),
    )
    dep(
        "insert_before",
        ["parent", "element", "ref"],
        ["node_ref", "node_ref", "node_ref"],
        "type_void",
        kit.call("host_insert_before", use("parent"), use("element"), kit.call("node_some", use("ref"))),
    )

    def frame_place():
        """The global cell's place: the option of the owned frame state."""
        return builder.field(
            builder.module_builder.as_(kit.global_pointer("ui_frame"), kit.lower_use("frame_cell_raw")), "state"
        )

    def with_frame_state(*body):
        """A statement running `body` with the frame state borrowed mutably as `fs` when there is one."""
        return builder.match_of(
            frame_place(), "state", None, entry("some", builder.sequence(*body)), entry("none", builder.sequence())
        )

    def window():
        return builder.call(builder.lower(builder.field(builder.use("webidl"), "global")), builder.tuple())

    dep(
        "frame_set",
        ["handler"],
        ["frame_callable_type"],
        "type_void",
        builder.sequence(
            # the JS function calls the handler closure by its pointer and owns it; the frame state owns the function
            # until `frame_clear`
            builder.let(
                "function",
                kit.call(
                    "host_frame_callback",
                    kit.library_call(
                        "closure", "callback_of", kit.call_method(use("handler"), "move", builder.tuple())
                    ),
                ),
            ),
            builder.let(
                "state",
                kit.call(
                    "frame_state_make",
                    builder.record(
                        entry("function", kit.call_method(use("function"), "move", builder.tuple())),
                        entry("pending", kit.call("option_i32_none")),
                    ),
                ),
            ),
            kit.set(
                frame_place(),
                kit.call("frame_state_option_some", kit.call_method(use("state"), "move", builder.tuple())),
            ),
        ),
    )
    dep(
        "frame_clear",
        [],
        [],
        "type_void",
        builder.sequence(
            with_frame_state(
                builder.match_of(
                    builder.field(use("state"), "pending"),
                    "__pending",
                    None,
                    entry(
                        "some",
                        builder.sequence(
                            builder.let("window", window()),
                            kit.call(
                                "host_cancel_animation_frame",
                                use("window"),
                                kit.call_method(use("__pending"), "wrap", kit.lower_use("type_u32")),
                            ),
                        ),
                    ),
                    entry("none", builder.sequence()),
                ),
            ),
            # the state drops with the value the cell held: its function and handler are released
            kit.set(frame_place(), kit.call("frame_state_option_none")),
        ),
    )
    dep(
        "frame_begin",
        [],
        [],
        "type_void",
        with_frame_state(kit.set(builder.field(use("state"), "pending"), kit.call("option_i32_none"))),
    )
    dep(
        "invalidate",
        [],
        [],
        "type_void",
        with_frame_state(
            builder.match_of(
                builder.field(use("state"), "pending"),
                "__pending",
                None,
                entry(
                    "none",
                    builder.sequence(
                        builder.let("window", window()),
                        kit.set(
                            builder.field(use("state"), "pending"),
                            kit.call(
                                "option_i32_some",
                                kit.call_method(
                                    kit.call(
                                        "host_request_animation_frame",
                                        use("window"),
                                        builder.field(use("state"), "function"),
                                    ),
                                    "wrap",
                                    kit.lower_use("type_i32"),
                                ),
                            ),
                        ),
                    ),
                ),
                entry("some", builder.sequence()),
            )
        ),
    )
    # A listener's wrapper closure per handler callable: the handler (owned by the wrapper) with the owned event, then
    # a frame request.
    for callable_name in sorted(set(LISTEN_EVENTS.values())):
        statements.append(
            builder.let(
                callable_name + "_wrapper_make",
                builder.field(
                    builder.call(
                        builder.field(builder.use("closure"), "new"),
                        builder.record(
                            entry("callable", builder.use(callable_name + "_type")),
                            entry("capture", builder.record(entry("handler", builder.use(callable_name + "_type")))),
                            entry(
                                "body",
                                builder.stage(
                                    builder.sequence(
                                        kit.call_method(
                                            builder.field(builder.use("self"), "handler"),
                                            "call",
                                            kit.call_method(builder.use("arg"), "move", builder.tuple()),
                                        ),
                                        kit.call("invalidate"),
                                    )
                                ),
                            ),
                        ),
                    ),
                    "make",
                ),
            )
        )

    def listen(event_name, callable_name):
        """`listen_<ev>(target, cb)`: listens for the event `ev` with the handler `cb` (the callable `cb`, of the
        event's interface)."""
        dep(
            "listen_" + event_name,
            ["target", "handler"],
            ["target_ref", callable_name + "_type"],
            "listener_type",
            builder.sequence(
                builder.let("event_name", text_string("event_name_" + event_name)),
                # the JS function calls the wrapper (the handler, then a frame request) by its pointer and owns it (the
                # wrapper owns the handler); the listener owns the function while listening
                builder.let(
                    "wrap",
                    builder.call(
                        kit.lower_use(callable_name + "_wrapper_make"),
                        builder.record(entry("handler", kit.call_method(use("handler"), "move", builder.tuple()))),
                    ),
                ),
                builder.let(
                    "function",
                    kit.call(
                        "host_listener_" + event_name,
                        kit.library_call(
                            "closure", "callback_of", kit.call_method(use("wrap"), "move", builder.tuple())
                        ),
                    ),
                ),
                kit.call(
                    "host_listen",
                    use("target"),
                    *string_arguments(use("event_name")),
                    kit.call("any_some", use("function")),
                    kit.call("any_none"),
                ),
                # the record keeps the event's name for the removal
                builder.let("event_name_bytes", kit.call("bytes_new", builder.tuple())),
                kit.call_method(use("event_name_bytes"), "extend", use("event_name")),
                # The listener keeps a handle of its own to the target (the target's cast to its own interface): its
                # removal does not depend on who else still holds the element.
                builder.match_of(
                    kit.call("host_as_target", use("target")),
                    "target_duplicate",
                    None,
                    entry(
                        "some",
                        kit.return_(
                            kit.call(
                                "listener_new",
                                builder.record(
                                    entry("target", kit.call_method(use("target_duplicate"), "move", builder.tuple())),
                                    entry(
                                        "event_name", kit.call_method(use("event_name_bytes"), "move", builder.tuple())
                                    ),
                                    entry("function", kit.call_method(use("function"), "move", builder.tuple())),
                                ),
                            )
                        ),
                    ),
                    entry("none", component.trap(builder)),
                ),
            ),
        )

    for event_name, callable_name in LISTEN_EVENTS.items():
        listen(event_name, callable_name)

    dep(
        "row",
        ["parent", "label"],
        ["node_ref", "string_type"],
        "element_type",
        builder.sequence(
            builder.let("row", el(use("parent"), "text_div", "class_row")),
            builder.let("label_element", el(use("row"), "text_span", "class_label")),
            kit.call("text", use("label_element"), use("label")),
            builder.return_(kit.call_method(use("row"), "move", builder.tuple())),
        ),
    )
    dep(
        "input",
        ["parent", "kind"],
        ["node_ref", "string_type"],
        "input_type",
        builder.sequence(
            builder.let("input_element", el(use("parent"), "text_input", "class_input")),
            kit.call("attribute", use("input_element"), text_string("text_type"), use("kind")),
            return_payload(kit.call("host_as_input", use("input_element"))),
        ),
    )

    def row(parent, label):
        """A labeled row in `parent`: binds `row`."""
        return [builder.let("row", kit.call("row", parent, label))]

    def input_(kind):
        """An input of type `kind` in the row (binds `in`, an owned `HTMLInputElement`)."""
        return [builder.let("input_element", kit.call("input", use("row"), text_string(kind)))]

    dep(
        "input_range",
        ["parent", "min", "max", "step", "value"],
        ["node_ref", "type_f64", "type_f64", "type_f64", "type_f64"],
        "input_type",
        builder.sequence(
            builder.let("input_element", kit.call("input", use("parent"), text_string("text_range"))),
            kit.call("attribute_number", use("input_element"), text_string("text_min"), use("min")),
            kit.call("attribute_number", use("input_element"), text_string("text_max"), use("max")),
            kit.call("attribute_number", use("input_element"), text_string("text_step"), use("step")),
            kit.call("host_set_value_number", use("input_element"), use("value")),
            builder.return_(kit.call_method(use("input_element"), "move", builder.tuple())),
        ),
    )
    dep(
        "input_check",
        ["parent", "checked"],
        ["node_ref", "type_bool"],
        "input_type",
        builder.sequence(
            builder.let("input_element", kit.call("input", use("parent"), text_string("text_checkbox"))),
            kit.call("host_set_checked", use("input_element"), use("checked")),
            builder.return_(kit.call_method(use("input_element"), "move", builder.tuple())),
        ),
    )

    dep(
        "input_text",
        ["parent"],
        ["node_ref"],
        "input_type",
        builder.return_(kit.call("input", use("parent"), text_string("text_text_field"))),
    )
    dep(
        "select_element",
        ["parent", "label"],
        ["node_ref", "string_type"],
        "select_type",
        builder.sequence(
            *row(use("parent"), use("label")),
            builder.let("select_element_value", el(use("row"), "text_select", "class_input")),
            return_payload(kit.call("host_as_select", use("select_element_value"))),
        ),
    )

    dep(
        "button",
        ["parent", "label", "handler"],
        ["node_ref", "string_type", "event_callable_type"],
        "button_type",
        builder.sequence(
            builder.let("button_element", el(use("parent"), "text_button", "class_button")),
            kit.call("text", use("button_element"), use("label")),
            builder.let(
                "listener_value",
                kit.call(
                    "listen_click", use("button_element"), kit.call_method(use("handler"), "move", builder.tuple())
                ),
            ),
            builder.return_(
                kit.call(
                    "button_new",
                    builder.record(
                        entry("element", kit.call_method(use("button_element"), "move", builder.tuple())),
                        entry("listener", kit.call_method(use("listener_value"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    dep(
        "range",
        ["parent", "label", "min", "max", "step", "value", "handler"],
        ["node_ref", "string_type", "type_f64", "type_f64", "type_f64", "type_f64", "event_callable_type"],
        "input_widget_type",
        builder.sequence(
            *row(use("parent"), use("label")),
            builder.let(
                "input_element",
                kit.call("input_range", use("row"), use("min"), use("max"), use("step"), use("value")),
            ),
            builder.let(
                "listener_value",
                kit.call(
                    "listen_input", use("input_element"), kit.call_method(use("handler"), "move", builder.tuple())
                ),
            ),
            builder.return_(
                kit.call(
                    "input_widget_new",
                    builder.record(
                        entry("element", kit.call_method(use("input_element"), "move", builder.tuple())),
                        entry("listener", kit.call_method(use("listener_value"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    dep(
        "select",
        ["parent", "label", "handler"],
        ["node_ref", "string_type", "event_callable_type"],
        "select_widget_type",
        builder.sequence(
            builder.let("select_element_value", kit.call("select_element", use("parent"), use("label"))),
            builder.let(
                "listener_value",
                kit.call(
                    "listen_change",
                    use("select_element_value"),
                    kit.call_method(use("handler"), "move", builder.tuple()),
                ),
            ),
            builder.return_(
                kit.call(
                    "select_widget_new",
                    builder.record(
                        entry("element", kit.call_method(use("select_element_value"), "move", builder.tuple())),
                        entry("listener", kit.call_method(use("listener_value"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    dep(
        "option",
        ["select_element_value", "text"],
        ["select_ref", "string_type"],
        "type_void",
        builder.sequence(
            builder.let(
                "option_element",
                kit.call(
                    "element",
                    use("select_element_value"),
                    text_string("text_option"),
                    kit.string_constant("text_empty"),
                ),
            ),
            kit.call("text", use("option_element"), use("text")),
        ),
    )
    dep(
        "check",
        ["parent", "label", "checked", "handler"],
        ["node_ref", "string_type", "type_bool", "event_callable_type"],
        "input_widget_type",
        builder.sequence(
            *row(use("parent"), use("label")),
            builder.let("input_element", kit.call("input_check", use("row"), use("checked"))),
            builder.let(
                "listener_value",
                kit.call(
                    "listen_change", use("input_element"), kit.call_method(use("handler"), "move", builder.tuple())
                ),
            ),
            builder.return_(
                kit.call(
                    "input_widget_new",
                    builder.record(
                        entry("element", kit.call_method(use("input_element"), "move", builder.tuple())),
                        entry("listener", kit.call_method(use("listener_value"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    dep(
        "textbox",
        ["parent", "label", "handler"],
        ["node_ref", "string_type", "event_callable_type"],
        "input_widget_type",
        builder.sequence(
            *row(use("parent"), use("label")),
            builder.let("input_element", kit.call("input_text", use("row"))),
            builder.let(
                "listener_value",
                kit.call(
                    "listen_change", use("input_element"), kit.call_method(use("handler"), "move", builder.tuple())
                ),
            ),
            builder.return_(
                kit.call(
                    "input_widget_new",
                    builder.record(
                        entry("element", kit.call_method(use("input_element"), "move", builder.tuple())),
                        entry("listener", kit.call_method(use("listener_value"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    dep(
        "color",
        ["parent", "label", "handler"],
        ["node_ref", "string_type", "event_callable_type"],
        "input_widget_type",
        builder.sequence(
            *row(use("parent"), use("label")),
            *input_("text_color"),
            builder.let(
                "listener_value",
                kit.call(
                    "listen_input", use("input_element"), kit.call_method(use("handler"), "move", builder.tuple())
                ),
            ),
            builder.return_(
                kit.call(
                    "input_widget_new",
                    builder.record(
                        entry("element", kit.call_method(use("input_element"), "move", builder.tuple())),
                        entry("listener", kit.call_method(use("listener_value"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    dep("value", ["element"], ["input_ref"], "type_f64", builder.return_(kit.call("host_value_number", use("element"))))
    dep(
        "set_value",
        ["element", "number"],
        ["input_ref", "type_f64"],
        "type_void",
        kit.call("host_set_value_number", use("element"), use("number")),
    )
    dep(
        "selected",
        ["element"],
        ["select_ref"],
        "type_i32",
        builder.return_(kit.call("host_selected", use("element"))),
    )
    dep(
        "set_selected",
        ["element", "i"],
        ["select_ref", "type_i32"],
        "type_void",
        kit.call("host_set_selected", use("element"), use("i")),
    )
    dep("checked", ["element"], ["input_ref"], "type_bool", builder.return_(kit.call("host_checked", use("element"))))
    dep(
        "set_checked",
        ["element", "enabled"],
        ["input_ref", "type_bool"],
        "type_void",
        kit.call("host_set_checked", use("element"), use("enabled")),
    )
    dep(
        "textbox_get",
        ["element"],
        ["input_ref"],
        "bytes_type",
        builder.sequence(
            builder.let("buffer", kit.call("bytes_new", builder.tuple())),
            builder.let("handle", kit.call("host_value_string", use("element"))),
            *read_string("handle", "buffer"),
            builder.return_(kit.call_method(use("buffer"), "move", builder.tuple())),
        ),
    )
    dep(
        "textbox_set",
        ["element", "text"],
        ["input_ref", "string_type"],
        "type_void",
        kit.call("host_set_value_string", use("element"), *string_arguments(use("text"))),
    )
    # a keyboard event's key name (`Delete`, `a`, ...)
    dep(
        "key",
        ["event"],
        ["key_ref"],
        "bytes_type",
        builder.sequence(
            builder.let("buffer", kit.call("bytes_new", builder.tuple())),
            builder.let("handle", kit.call("host_key", use("event"))),
            *read_string("handle", "buffer"),
            kit.return_(kit.call_method(use("buffer"), "move", builder.tuple())),
        ),
    )

    def hex_value(code):
        """A hexadecimal digit's value (an ASCII code: '0'-'9', 'a'-'f')."""
        return kit.if_else(
            kit.less_equal(code, builder.number(57)),
            kit.subtract(code, builder.number(48)),
            kit.subtract(code, builder.number(87)),
        )

    def hex_at(buffer, i):
        return hex_value(
            builder.module_builder.as_(kit.call_method(buffer, "at", builder.number(i)), kit.lower_use("type_i32"))
        )

    dep(
        "color_get",
        ["element"],
        ["input_ref"],
        "rgb_type",
        builder.sequence(
            builder.let("buffer", kit.call("textbox_get", use("element"))),
            # a color input's value is always `#rrggbb` (the DOM's contract: anything else is a malformed page)
            kit.if_(kit.not_equal(builder.field(use("buffer"), "len"), builder.number(7)), component.trap(builder)),
            builder.return_(
                builder.module_builder.as_(
                    builder.tuple(
                        *[
                            kit.divide(
                                kit.to_f64(
                                    kit.add(
                                        kit.multiply(hex_at(use("buffer"), 1 + 2 * i), builder.number(16)),
                                        hex_at(use("buffer"), 2 + 2 * i),
                                    )
                                ),
                                builder.number(255),
                            )
                            for i in range(3)
                        ]
                    ),
                    kit.lower_use("rgb_type"),
                )
            ),
        ),
    )

    def hex_digit(value):
        return builder.module_builder.as_(kit.at(kit.c_string("text_hex_digits"), value), kit.lower_use("type_u8"))

    # A byte as two lowercase hex digits appended to a byte buffer.
    dep(
        "hex_byte",
        ["buffer", "byte"],
        ["bytes_mut", "type_i32"],
        "type_void",
        builder.sequence(
            kit.call_method(use("buffer"), "push", hex_digit(kit.shift_right(use("byte"), builder.number(4)))),
            kit.call_method(use("buffer"), "push", hex_digit(kit.and_(use("byte"), builder.number(15)))),
        ),
    )

    dep(
        "color_set",
        ["element", "rgb"],
        ["input_ref", "rgb_type"],
        "type_void",
        builder.sequence(
            builder.let("buffer", kit.call("bytes_new", builder.tuple())),
            kit.call_method(
                use("buffer"), "push", builder.module_builder.as_(builder.number(35), kit.lower_use("type_u8"))
            ),
            *[
                stmt
                for i in range(3)
                for stmt in [
                    builder.let(
                        "byte_%d" % i,
                        kit.truncate(
                            kit.fmin(
                                kit.fmax(
                                    kit.floor(
                                        kit.add(
                                            kit.multiply(
                                                builder.module_builder.field(use("rgb"), builder.number(i)),
                                                builder.number(255),
                                            ),
                                            builder.number(0.5),
                                        )
                                    ),
                                    kit.f64(0),
                                ),
                                kit.f64(255),
                            )
                        ),
                    ),
                    kit.call("hex_byte", use("buffer"), use("byte_%d" % i)),
                ]
            ],
            kit.call("textbox_set", use("element"), kit.bytes_string(use("buffer"))),
        ),
    )
    dep("prevent", ["event"], ["event_ref"], "type_void", kit.call("host_prevent", use("event")))
    dep("stop", ["event"], ["event_ref"], "type_void", kit.call("host_stop", use("event")))
    dep(
        "now",
        [],
        [],
        "type_f64",
        builder.sequence(
            builder.let(
                "window", builder.call(builder.lower(builder.field(builder.use("webidl"), "global")), builder.tuple())
            ),
            builder.let("performance", kit.call("host_performance", use("window"))),
            builder.return_(kit.call("host_now", use("performance"))),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
