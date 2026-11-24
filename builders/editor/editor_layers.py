"""editor-layers.atz: an editor's list of layers (llvm target; dependencies over editor-ui.atz, typed with the
ecosystem's libraries).

Each layer has an id (the editor's, not 0) and a row: a visibility checkbox, its name, an opacity slider; clicking a
row selects its layer, and the selected layer's properties (an element the layer fills with its controls) show under
the list. Visibility and opacity are entries of the document's section the list registers (entry: the layer's id,
`{"v": true|false, "o": opacity}`), so they are undone like everything else; the selection is the view's.

The list is two owned records. Its state (`layers_type`: component.shared_record, a record in a cell shared by reference
count; the operations reach its record under its guard) holds its elements, the rows' elements and values and the
selection; the editor's callable is shared apart (`change`), called by a row's closure with the state released (the
editor then reads the list again). The component (`layers_component_type`, what `layers_new(store, key, parent,
changed)` makes in `parent` (a node;
the properties under it), its section under `key`, taking the editor's callable `changed` (editor-ui.atz
`event_callable`, owned), called with the event after a row changes the document (the editor commits)) holds the rows'
listeners and one owner of the state: every row listener's closure owns another, so the state lives while any does and
none holds a bare pointer; dropping the component removes the listeners first, then drops the state's last owner. The
`layers_*` take the component (`layers_component_ref`/`layers_component_mut`). `layers_add(layers, id, name)` adds a
layer at the end (the first added is selected): its row's listeners are closures sharing the state and capturing the id,
so a row knows which layer it is. `layers_remove(layers, id)` removes a layer, its row and its entry (the selection
moves to the first layer); `layers_move(layers, id, to)` moves a layer's row to position `to` (a `usize`; past the last
traps). `layers_properties(layers, id)` is another owned handle of the element for the layer's properties (the element
goes with the layer); `layers_visible(layers, id)`, `layers_opacity(layers, id)`, `layers_selected(layers)` (an option).
`layers_sync(layers)` follows the document."""

from ..collections import closure as closure_lib
from ..source_builder import entry
from . import component, editor_json, editor_memory, editor_state, editor_types, editor_ui
from .component import imports, record, trap, import_names, vec
from .editor_json import expect, read_object, written
from ..llvm.kit import Kit, library

FILE = "editor-layers.atz"

CSS = """
.ed_layer { display: flex; flex-direction: row; align-items: center; gap: var(--merman-spacing-inline_gap);
  padding: var(--merman-spacing-row_transverse) var(--merman-spacing-row_converse);
  border: 1px solid transparent; border-radius: 0.3em; cursor: pointer; }
.ed_layer:hover { border-color: var(--merman-hover-color); }
.ed_layer_selected, .ed_layer_selected:hover { border-color: var(--merman-cursor-color); }
.ed_layer_name { flex: 1 1 0; }
"""

TEXTS = {
    "text_css": CSS,
    "text_div": "div",
    "text_span": "span",
    "class_section": "ed_section",
    "class_heading": "ed_heading",
    "class_layer": "ed_layer",
    "class_layer_selected": "ed_layer ed_layer_selected",
    "class_name": "ed_layer_name",
    "text_layers": "Layers",
    "key_visible": "v",
    "key_opacity": "o",
}
# The editor-ui names the module binds.
UI_TYPES = [
    "element_type",
    "element_raw",
    "node_raw",
    "node_ref",
    "input_type",
    "input_raw",
    "input_ref",
    "event_raw",
    "listener_type",
    "event_callable_type",
]
# The row's record (in the state): the elements and the entry's values.
ROW_FIELDS = [
    ("row", "element_type"),
    ("check", "input_type"),
    ("range", "input_type"),
    ("properties", "element_type"),
    ("visible", "type_bool"),
    ("opacity", "type_f64"),
    ("id", "type_i32"),
]
# The row's listeners (in the component; each owns its closure, a share of the state), by the layer's id.
LISTENER_ROW_FIELDS = [
    ("select_listener", "listener_type"),
    ("check_listener", "listener_type"),
    ("range_listener", "listener_type"),
    ("id", "type_i32"),
]
# The state: the elements, the rows and the selection.
STATE_FIELDS = [
    ("store", "store_type"),
    ("section", "section_type"),
    ("list", "element_type"),
    ("properties", "element_type"),
    ("rows", "rows_type"),
    ("selected", "option_i32_type"),
]
# The component: the rows' listeners (dropped first), the state's owner and the editor's callable (shared apart from
# the state: a row's closure calls it with the state released, since the editor then reads the list again).
COMPONENT_FIELDS = [("listener_rows", "listener_rows_type"), ("state", "layers_type"), ("change", "change_type")]

TYPE_EXPORTS = ["layers_type", "layers_component_type"]
EXPORTS = [
    "layers_new",
    "layers_add",
    "layers_remove",
    "layers_move",
    "layers_properties",
    "layers_visible",
    "layers_opacity",
    "layers_selected",
    "layers_sync",
]


def module(builder):
    kit = Kit(builder)
    statements = []
    kit.bind(statements)
    imports(
        builder,
        statements,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("types", editor_types.FILE),
        ("state", editor_state.FILE),
        ("ui", editor_ui.FILE),
        ("json", editor_json.FILE),
        ("closure", closure_lib.FILE),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    import_names(builder, statements, "ui", UI_TYPES)
    import_names(builder, statements, "state", ["store_type", "store_shared_ref", "section_type"])
    record(builder, statements, "row", ROW_FIELDS)
    vec(builder, statements, "rows", "row_type")
    record(builder, statements, "listener_row", LISTENER_ROW_FIELDS)
    vec(builder, statements, "listener_rows", "listener_row_type")
    statements.append(builder.let("shared", builder.import_local("shared", "shared-llvm.atz")))
    statements.append(builder.let("cell", builder.import_local("cell", "cell-llvm.atz")))
    statements.append(builder.let("memory", builder.import_local("memory", editor_memory.FILE)))
    component.shared_record(builder, statements, "layers", STATE_FIELDS)
    component.shared_cell(builder, statements, "change", "event_callable_type")
    record(builder, statements, "layers_component", COMPONENT_FIELDS)
    for name, text in TEXTS.items():
        kit.text(statements, name, text)
    use = builder.use
    f64 = kit.f64

    def json_call(function, *arguments):
        return kit.library_call("json", function, *arguments)

    def state_call(function, *arguments):
        return kit.library_call("state", function, *arguments)

    def ui_call(function, *arguments):
        return kit.library_call("ui", function, *arguments)

    def text_string(name):
        return kit.string_constant(name)

    def layers_field(name):
        return builder.field(use("layers"), name)

    def over(kind, *body_):
        """Statements of an operation over the component `layers_component`: `layers` bound to its state's record
        (`kind`: ref or mut, the state's reader or writer held), then `body_`."""
        return builder.sequence(
            *component.guarded(builder, kit, "layers", builder.field(use("layers_component"), "state"), "layers", kind),
            *body_,
        )

    def row_at(i, kind="ref"):
        """Statements binding `current_row` to a borrow (`kind`: ref or mut) of row `i`."""
        return [builder.let("current_row", getattr(kit, kind)(kit.call_method(layers_field("rows"), "at", i), "row"))]

    def with_row(id_, kind, *body_):
        """A statement running `body_` with `current_row` a borrow (`kind`: ref or mut) of layer `id_`'s row (a missing
        layer traps)."""
        return found(id_, "row_index", *row_at(use("row_index"), kind), *body_)

    def row_field(name):
        return builder.field(use("current_row"), name)

    def is_selected(id_):
        """Whether layer `id_` is the selected one."""
        return builder.match_of(
            layers_field("selected"),
            "__selected",
            None,
            entry("some", kit.equal(id_, use("__selected"))),
            entry("none", kit.boolean(False)),
        )

    def found(id_, bind, *body_):
        """A statement running `body_` with `bind` the position of layer `id_`'s row; a missing layer traps."""
        return builder.match_of(
            kit.call("layers_find", use("layers"), id_),
            bind,
            None,
            entry("some", builder.sequence(*body_)),
            entry("none", trap(builder)),
        )

    kit.dependency(
        statements,
        "layers_new",
        ["store", "key", "parent", "changed"],
        ["store_shared_ref", "string_type", "node_ref", "event_callable_type"],
        "layers_component_type",
        builder.sequence(
            ui_call("style", use("parent"), text_string("text_css")),
            builder.let(
                "list", ui_call("element", use("parent"), text_string("text_div"), text_string("class_section"))
            ),
            builder.let("head", ui_call("element", use("list"), text_string("text_div"), text_string("class_heading"))),
            ui_call("text", use("head"), text_string("text_layers")),
            builder.let(
                "properties", ui_call("element", use("parent"), text_string("text_div"), text_string("class_section"))
            ),
            builder.let("section", state_call("store_section", use("store"), use("key"))),
            builder.let(
                "layers",
                component.shared_new(
                    builder,
                    kit,
                    "layers",
                    [
                        # the component is an owner of the shared store
                        ("store", state_call("store_share", use("store"))),
                        ("section", use("section")),
                        ("list", kit.call_method(use("list"), "move", builder.tuple())),
                        ("properties", kit.call_method(use("properties"), "move", builder.tuple())),
                        ("rows", kit.call("rows_new", builder.tuple())),
                        ("selected", kit.call("option_i32_none")),
                    ],
                ),
            ),
            builder.return_(
                kit.call(
                    "layers_component_make",
                    builder.record(
                        entry("listener_rows", kit.call("listener_rows_new", builder.tuple())),
                        entry("state", kit.call_method(use("layers"), "move", builder.tuple())),
                        entry(
                            "change",
                            component.shared_value(
                                builder, kit, "change", kit.call_method(use("changed"), "move", builder.tuple())
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    # The position of layer `id`'s row, none for an unknown id.
    kit.dependency(
        statements,
        "layers_find",
        ["layers", "id"],
        ["layers_ref", "type_i32"],
        "option_usize_type",
        builder.sequence(
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                builder.field(layers_field("rows"), "len"),
                "rows",
                *row_at(use("i")),
                kit.if_(kit.equal(row_field("id"), use("id")), kit.return_(kit.call("option_usize_some", use("i")))),
            ),
            builder.return_(kit.call("option_usize_none")),
        ),
    )
    # The rows' look and the properties shown: the selected layer's.
    kit.dependency(
        statements,
        "layers_show",
        ["layers"],
        ["layers_ref"],
        "type_void",
        kit.for_(
            "i",
            kit.number(0, "type_usize"),
            builder.field(layers_field("rows"), "len"),
            "rows",
            *row_at(use("i")),
            kit.if_else(
                is_selected(row_field("id")),
                ui_call("class", row_field("row"), text_string("class_layer_selected")),
                ui_call("class", row_field("row"), text_string("class_layer")),
            ),
            ui_call("hide", row_field("properties"), kit.not_(is_selected(row_field("id")))),
        ),
    )

    # Writes layer `id`'s entry from its row.
    kit.dependency(
        statements,
        "layers_put",
        ["layers", "id"],
        ["layers_mut", "type_i32"],
        "type_void",
        with_row(
            use("id"),
            "ref",
            builder.let("writer", json_call("json_writer_new", kit.call("bytes_new", builder.tuple()))),
            json_call("json_writer_object_begin", use("writer")),
            json_call("json_writer_key", use("writer"), text_string("key_visible")),
            json_call("json_writer_bool", use("writer"), row_field("visible")),
            json_call("json_writer_key", use("writer"), text_string("key_opacity")),
            json_call("json_writer_f64", use("writer"), row_field("opacity")),
            json_call("json_writer_object_end", use("writer")),
            state_call(
                "store_put", layers_field("store"), layers_field("section"), use("id"), written(builder, use("writer"))
            ),
        ),
    )
    # The rows' handlers: layer `id`'s row changed its visibility or opacity (written to the document), or was
    # clicked (selected).
    kit.dependency(
        statements,
        "layers_on_visible",
        ["layers", "id"],
        ["layers_mut", "type_i32"],
        "type_void",
        builder.sequence(
            with_row(use("id"), "mut", kit.set(row_field("visible"), ui_call("checked", row_field("check")))),
            kit.call("layers_put", use("layers"), use("id")),
        ),
    )
    kit.dependency(
        statements,
        "layers_on_opacity",
        ["layers", "id"],
        ["layers_mut", "type_i32"],
        "type_void",
        builder.sequence(
            with_row(use("id"), "mut", kit.set(row_field("opacity"), ui_call("value", row_field("range")))),
            kit.call("layers_put", use("layers"), use("id")),
        ),
    )
    kit.dependency(
        statements,
        "layers_select",
        ["layers", "id"],
        ["layers_mut", "type_i32"],
        "type_void",
        builder.sequence(
            kit.set(layers_field("selected"), kit.call("option_i32_some", use("id"))),
            kit.call("layers_show", use("layers")),
        ),
    )
    # The rows' closures (editor-ui's `event_callable`): each captures the list, its layer's id and the editor's
    # callable, runs the handler (the state's writer held) and, after a change of the document, the editor's `changed`
    # with the event (the state released: the editor reads the list again).
    for name, handler, notifies in [
        ("select_make", "layers_select", False),
        ("check_make", "layers_on_visible", True),
        ("range_make", "layers_on_opacity", True),
    ]:
        capture = builder.use("self")
        steps = [
            builder.sequence(
                *component.guarded(builder, kit, "layers", builder.field(capture, "layers"), "layers"),
                kit.call(handler, use("layers"), builder.field(capture, "id")),
            )
        ]
        if notifies:
            steps.append(
                component.notify(
                    builder,
                    kit,
                    "change",
                    builder.field(capture, "change"),
                    kit.call_method(builder.use("arg"), "move", builder.tuple()),
                )
            )
        statements.append(
            builder.let(
                name,
                builder.field(
                    builder.call(
                        builder.field(builder.use("closure"), "new"),
                        builder.record(
                            entry("callable", builder.use("event_callable_type")),
                            entry(
                                "capture",
                                builder.record(
                                    entry("layers", builder.use("layers_type")),
                                    entry("id", builder.use("type_i32")),
                                    entry("change", builder.use("change_type")),
                                ),
                            ),
                            entry("body", builder.stage(builder.sequence(*steps))),
                        ),
                    ),
                    "make",
                ),
            )
        )

    def row_closure(name):
        """A row's closure (owned, for its listener) owning a share of the state and of the editor's callable and
        capturing the layer's id: `lo(name)({layers, id, change})` (in an operation over the component
        `layers_component`).
        """
        return builder.call(
            kit.lower_use(name),
            builder.record(
                entry(
                    "layers", component.share(builder, kit, "layers", builder.field(use("layers_component"), "state"))
                ),
                entry("id", use("id")),
                entry(
                    "change", component.share(builder, kit, "change", builder.field(use("layers_component"), "change"))
                ),
            ),
        )

    kit.dependency(
        statements,
        "layers_add",
        ["layers_component", "id", "name"],
        ["layers_component_mut", "type_i32", "string_type"],
        "type_void",
        builder.sequence(
            # the row's listeners come out of the block holding the state's writer (it borrows through
            # `layers_component`), then go to the component
            builder.let(
                "listener_row",
                builder.module_builder.labeled(
                    "__add",
                    over(
                        "mut",
                        kit.if_(kit.equal(use("id"), builder.number(0)), trap(builder)),
                        builder.match_of(
                            kit.call("layers_find", use("layers"), use("id")),
                            "_",
                            None,
                            entry("some", trap(builder)),
                            entry("none", builder.sequence()),
                        ),
                        builder.let(
                            "row",
                            ui_call(
                                "element", layers_field("list"), text_string("text_div"), text_string("class_layer")
                            ),
                        ),
                        builder.let("select_listener", ui_call("listen_click", use("row"), row_closure("select_make"))),
                        builder.let("check", ui_call("input_check", use("row"), kit.boolean(True))),
                        builder.let(
                            "check_listener",
                            ui_call("listen_change", use("check"), row_closure("check_make")),
                        ),
                        builder.let(
                            "label", ui_call("element", use("row"), text_string("text_span"), text_string("class_name"))
                        ),
                        ui_call("text", use("label"), use("name")),
                        builder.let("range", ui_call("input_range", use("row"), f64(0), f64(1), f64(0.05), f64(1))),
                        builder.let(
                            "range_listener",
                            ui_call("listen_input", use("range"), row_closure("range_make")),
                        ),
                        builder.let(
                            "properties",
                            ui_call(
                                "element",
                                layers_field("properties"),
                                text_string("text_div"),
                                text_string("class_section"),
                            ),
                        ),
                        kit.call_method(
                            layers_field("rows"),
                            "push",
                            kit.call(
                                "row_make",
                                builder.record(
                                    *[
                                        entry(name, kit.call_method(use(name), "move", builder.tuple()))
                                        for name in ["row", "check", "range", "properties"]
                                    ],
                                    entry("visible", kit.boolean(True)),
                                    entry("opacity", f64(1)),
                                    entry("id", use("id")),
                                ),
                            ),
                        ),
                        builder.match_of(
                            layers_field("selected"),
                            "_",
                            None,
                            entry("none", kit.set(layers_field("selected"), kit.call("option_i32_some", use("id")))),
                            entry("some", builder.sequence()),
                        ),
                        kit.call("layers_show", use("layers")),
                        builder.module_builder.return_to(
                            "__add",
                            kit.call(
                                "listener_row_make",
                                builder.record(
                                    *[
                                        entry(name, kit.call_method(use(name), "move", builder.tuple()))
                                        for name in ["select_listener", "check_listener", "range_listener"]
                                    ],
                                    entry("id", use("id")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            kit.call_method(builder.field(use("layers_component"), "listener_rows"), "push", use("listener_row")),
        ),
    )
    kit.dependency(
        statements,
        "layers_remove",
        ["layers_component", "id"],
        ["layers_component_mut", "type_i32"],
        "type_void",
        builder.sequence(
            # the row's listeners, by the id (before the state's writer is taken: it borrows through `layers_component`)
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                builder.field(builder.field(use("layers_component"), "listener_rows"), "len"),
                "listener_rows",
                kit.if_(
                    kit.equal(
                        builder.field(
                            kit.call_method(builder.field(use("layers_component"), "listener_rows"), "at", use("j")),
                            "id",
                        ),
                        use("id"),
                    ),
                    builder.sequence(
                        builder.let(
                            "gone",
                            kit.call_method(
                                builder.field(use("layers_component"), "listener_rows"), "remove", use("j")
                            ),
                        )
                    ),
                    kit.break_("listener_rows"),
                ),
            ),
            over(
                "mut",
                found(
                    use("id"),
                    "i",
                    builder.sequence(
                        *row_at(use("i")),
                        ui_call("remove", row_field("row")),
                        ui_call("remove", row_field("properties")),
                    ),
                    builder.sequence(builder.let("gone", kit.call_method(layers_field("rows"), "remove", use("i")))),
                ),
                state_call("store_delete", layers_field("store"), layers_field("section"), use("id")),
                kit.if_(
                    is_selected(use("id")),
                    kit.if_else(
                        kit.greater(builder.field(layers_field("rows"), "len"), builder.number(0)),
                        kit.set(
                            layers_field("selected"),
                            kit.call(
                                "option_i32_some",
                                builder.field(kit.call_method(layers_field("rows"), "at", builder.number(0)), "id"),
                            ),
                        ),
                        kit.set(layers_field("selected"), kit.call("option_i32_none")),
                    ),
                ),
                kit.call("layers_show", use("layers")),
            ),
        ),
    )
    kit.dependency(
        statements,
        "layers_move",
        ["layers_component", "id", "to"],
        ["layers_component_mut", "type_i32", "type_usize"],
        "type_void",
        over(
            "mut",
            found(
                use("id"),
                "i",
                kit.if_(
                    kit.greater_equal(use("to"), builder.field(layers_field("rows"), "len")),
                    trap(builder),
                ),
                builder.let("moved", kit.call_method(layers_field("rows"), "remove", use("i"))),
                kit.call_method(
                    layers_field("rows"),
                    "insert",
                    builder.tuple(use("to"), kit.call_method(use("moved"), "move", builder.tuple())),
                ),
                *row_at(use("to")),
                kit.if_else(
                    kit.less(kit.add(use("to"), builder.number(1)), builder.field(layers_field("rows"), "len")),
                    ui_call(
                        "insert_before",
                        layers_field("list"),
                        row_field("row"),
                        builder.field(
                            kit.call_method(layers_field("rows"), "at", kit.add(use("to"), builder.number(1))), "row"
                        ),
                    ),
                    ui_call("append", layers_field("list"), row_field("row")),
                ),
            ),
        ),
    )
    # The properties element of layer `id`, another owned handle of it, for a component to build its controls in (the
    # element goes with the layer; the handle is the caller's).
    kit.dependency(
        statements,
        "layers_properties",
        ["layers_component", "id"],
        ["layers_component_ref", "type_i32"],
        "element_type",
        over(
            "ref",
            found(
                use("id"),
                "row_index",
                kit.return_(
                    ui_call(
                        "duplicate",
                        builder.field(kit.call_method(layers_field("rows"), "at", use("row_index")), "properties"),
                    )
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "layers_visible",
        ["layers_component", "id"],
        ["layers_component_ref", "type_i32"],
        "type_bool",
        over("ref", with_row(use("id"), "ref", kit.return_(kit.value_copy(row_field("visible"), "type_bool")))),
    )
    kit.dependency(
        statements,
        "layers_opacity",
        ["layers_component", "id"],
        ["layers_component_ref", "type_i32"],
        "type_f64",
        over("ref", with_row(use("id"), "ref", kit.return_(kit.value_copy(row_field("opacity"), "type_f64")))),
    )
    kit.dependency(
        statements,
        "layers_selected",
        ["layers_component"],
        ["layers_component_ref"],
        "option_i32_type",
        over("ref", builder.return_(kit.value_copy(layers_field("selected"), "option_i32_type"))),
    )
    kit.dependency(
        statements,
        "layers_sync",
        ["layers_component"],
        ["layers_component_mut"],
        "type_void",
        over(
            "mut",
            kit.for_(
                "changed_index",
                kit.number(0, "type_usize"),
                state_call("store_changed_count", layers_field("store"), layers_field("section")),
                "changed",
                builder.let(
                    "id",
                    state_call(
                        "store_changed_at", layers_field("store"), layers_field("section"), use("changed_index")
                    ),
                ),
                builder.match_of(
                    kit.call("layers_find", use("layers"), use("id")),
                    "i",
                    None,
                    entry("none", kit.continue_("changed")),
                    entry(
                        "some",
                        builder.sequence(
                            *row_at(use("i"), "mut"),
                            builder.match_of(
                                state_call("store_get", layers_field("store"), layers_field("section"), use("id")),
                                "text",
                                None,
                                entry(
                                    "some",
                                    builder.sequence(
                                        builder.let("parser", json_call("json_parser_new", use("text"))),
                                        *read_object(
                                            kit,
                                            builder,
                                            json_call,
                                            use("parser"),
                                            [
                                                (
                                                    text_string("key_visible"),
                                                    [
                                                        expect(
                                                            kit,
                                                            builder,
                                                            use("parser"),
                                                            "bool",
                                                            kit.set(row_field("visible"), use("event")),
                                                        )
                                                    ],
                                                ),
                                                (
                                                    text_string("key_opacity"),
                                                    [
                                                        expect(
                                                            kit,
                                                            builder,
                                                            use("parser"),
                                                            "number",
                                                            kit.set(
                                                                row_field("opacity"),
                                                                json_call("json_read_f64", use("event")),
                                                            ),
                                                        )
                                                    ],
                                                ),
                                            ],
                                        ),
                                    ),
                                ),
                                entry(
                                    "none",
                                    builder.sequence(
                                        kit.set(row_field("visible"), kit.boolean(True)),
                                        kit.set(row_field("opacity"), f64(1)),
                                    ),
                                ),
                            ),
                            ui_call("set_checked", row_field("check"), row_field("visible")),
                            ui_call("set_value", row_field("range"), row_field("opacity")),
                        ),
                    ),
                ),
            ),
            state_call("store_changed_clear", layers_field("store"), layers_field("section")),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
