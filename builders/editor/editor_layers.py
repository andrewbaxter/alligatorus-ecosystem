"""editor-layers.atz: an editor's list of layers (llvm target; dependencies over editor-ui.atz, typed with the
ecosystem's libraries).

Each layer has an id (the editor's, not 0) and a row: a visibility checkbox, its name, an opacity slider; clicking a
row selects its layer, and the selected layer's properties (an element the layer fills with its controls) show under
the list. Visibility and opacity are entries of the document's section the list registers (entry: the layer's id,
`{"v": true|false, "o": opacity}`), so they are undone like everything else; the selection is the view's.

The list is two owned records. Its state (`ll_t`: component.shared_record, a record in a cell shared by reference
count; the operations reach its record under its guard) holds its elements, the rows' elements and values and the
selection; the editor's callable is shared apart (`chg`), called by a row's closure with the state released (the
editor then reads the list again). The component (`llc_t`, what `ll_new(st, key, parent, changed)` makes in `parent` (a
node;
the properties under it), its section under `key`, taking the editor's callable `changed` (editor-ui.atz `ev_cb`,
owned), called with the event after a row changes the document (the editor commits)) holds the rows' listeners and
one owner of the state: every row listener's closure owns another, so the state lives while any does and none holds
a bare pointer; dropping the component removes the listeners first, then drops the state's last owner. The `ll_*`
take the component (`llc_ref`/`llc_mut`). `ll_add(ll, id, name)` adds a layer at the end (the first added is
selected): its row's listeners are closures sharing the state and capturing the id, so a row knows which layer it is.
`ll_remove(ll, id)` removes a layer, its row and its entry (the selection moves to the first layer);
`ll_move(ll, id, to)` moves a layer's row to position `to` (a `usize`; past the last traps). `ll_props(ll, id)` is
another owned handle of the element for the layer's properties (the element goes with the layer); `ll_visible(ll, id)`,
`ll_opacity(ll, id)`, `ll_selected(ll)` (an option).
`ll_sync(ll)` follows the document."""

from ..collections import closure as closure_lib
from ..eco_mb import entry
from . import component, editor_json, editor_mem, editor_state, editor_types, editor_ui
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
    "t_css": CSS,
    "t_div": "div",
    "t_span": "span",
    "c_section": "ed_section",
    "c_heading": "ed_heading",
    "c_layer": "ed_layer",
    "c_layer_sel": "ed_layer ed_layer_selected",
    "c_name": "ed_layer_name",
    "t_layers": "Layers",
    "k_v": "v",
    "k_o": "o",
}
# The editor-ui names the module binds.
UI_TYPES = [
    "el_t",
    "el_raw",
    "node_raw",
    "node_ref",
    "input_t",
    "input_raw",
    "input_ref",
    "event_raw",
    "listener_t",
    "ev_cb_t",
]
# The row's record (in the state): the elements and the entry's values.
ROW_FIELDS = [
    ("row", "el_t"),
    ("check", "input_t"),
    ("range", "input_t"),
    ("props", "el_t"),
    ("visible", "t_bool"),
    ("opacity", "t_f64"),
    ("id", "t_i32"),
]
# The row's listeners (in the component; each owns its closure, a share of the state), by the layer's id.
LISTENER_ROW_FIELDS = [
    ("l_sel", "listener_t"),
    ("l_check", "listener_t"),
    ("l_range", "listener_t"),
    ("id", "t_i32"),
]
# The state: the elements, the rows and the selection.
STATE_FIELDS = [
    ("st", "st_t"),
    ("sec", "sec_t"),
    ("list", "el_t"),
    ("props", "el_t"),
    ("rows", "rows_t"),
    ("selected", "opt_i32_t"),
]
# The component: the rows' listeners (dropped first), the state's owner and the editor's callable (shared apart from
# the state: a row's closure calls it with the state released, since the editor then reads the list again).
COMPONENT_FIELDS = [("rowls", "rowls_t"), ("state", "ll_t"), ("chg", "chg_t")]

TYPE_EXPORTS = ["ll_t", "llc_t"]
EXPORTS = [
    "ll_new",
    "ll_add",
    "ll_remove",
    "ll_move",
    "ll_props",
    "ll_visible",
    "ll_opacity",
    "ll_selected",
    "ll_sync",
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
    import_names(builder, statements, "state", ["st_t", "st_sref", "sec_t"])
    record(builder, statements, "row", ROW_FIELDS)
    vec(builder, statements, "rows", "row_t")
    record(builder, statements, "rowl", LISTENER_ROW_FIELDS)
    vec(builder, statements, "rowls", "rowl_t")
    statements.append(builder.let("shared", builder.import_local("shared", "shared-llvm.atz")))
    statements.append(builder.let("cell", builder.import_local("cell", "cell-llvm.atz")))
    statements.append(builder.let("mem", builder.import_local("mem", editor_mem.FILE)))
    component.shared_record(builder, statements, "ll", STATE_FIELDS)
    component.shared_cell(builder, statements, "chg", "ev_cb_t")
    record(builder, statements, "llc", COMPONENT_FIELDS)
    for name, text in TEXTS.items():
        kit.text(statements, name, text)
    use = builder.use
    f64 = kit.f64

    def json_call(function, *arguments):
        return kit.lib("json", function, *arguments)

    def state_call(function, *arguments):
        return kit.lib("state", function, *arguments)

    def ui_call(function, *arguments):
        return kit.lib("ui", function, *arguments)

    def text_string(name):
        return kit.sconst(name)

    def layers_field(name):
        return builder.field(use("ll"), name)

    def over(kind, *body_):
        """Statements of an operation over the component `llc`: `ll` bound to its state's record (`kind`: ref or mut,
        the state's reader or writer held), then `body_`."""
        return builder.sequence(
            *component.guarded(builder, kit, "ll", builder.field(use("llc"), "state"), "ll", kind), *body_
        )

    def row_at(i, kind="ref"):
        """Statements binding `r` to a borrow (`kind`: ref or mut) of row `i`."""
        return [builder.let("r", getattr(kit, kind)(kit.m(layers_field("rows"), "at", i), "row"))]

    def with_row(id_, kind, *body_):
        """A statement running `body_` with `r` a borrow (`kind`: ref or mut) of layer `id_`'s row (a missing layer
        traps)."""
        return found(id_, "ri", *row_at(use("ri"), kind), *body_)

    def row_field(name):
        return builder.field(use("r"), name)

    def is_selected(id_):
        """Whether layer `id_` is the selected one."""
        return builder.match_of(
            layers_field("selected"),
            "__s",
            None,
            entry("some", kit.eq(id_, use("__s"))),
            entry("none", kit.b(False)),
        )

    def found(id_, bind, *body_):
        """A statement running `body_` with `bind` the position of layer `id_`'s row; a missing layer traps."""
        return builder.match_of(
            kit.call("ll_find", use("ll"), id_),
            bind,
            None,
            entry("some", builder.sequence(*body_)),
            entry("none", trap(builder)),
        )

    kit.dep(
        statements,
        "ll_new",
        ["st", "key", "parent", "changed"],
        ["st_sref", "str_t", "node_ref", "ev_cb_t"],
        "llc_t",
        builder.sequence(
            ui_call("style", use("parent"), text_string("t_css")),
            builder.let("list", ui_call("el", use("parent"), text_string("t_div"), text_string("c_section"))),
            builder.let("head", ui_call("el", use("list"), text_string("t_div"), text_string("c_heading"))),
            ui_call("text", use("head"), text_string("t_layers")),
            builder.let("props", ui_call("el", use("parent"), text_string("t_div"), text_string("c_section"))),
            builder.let("sec", state_call("st_section", use("st"), use("key"))),
            builder.let(
                "ll",
                component.shared_new(
                    builder,
                    kit,
                    "ll",
                    [
                        # the component is an owner of the shared store
                        ("st", state_call("st_share", use("st"))),
                        ("sec", use("sec")),
                        ("list", kit.m(use("list"), "move", builder.tuple())),
                        ("props", kit.m(use("props"), "move", builder.tuple())),
                        ("rows", kit.call("rows_new", builder.tuple())),
                        ("selected", kit.call("opt_i32_none")),
                    ],
                ),
            ),
            builder.return_(
                kit.call(
                    "llc_make",
                    builder.record(
                        entry("rowls", kit.call("rowls_new", builder.tuple())),
                        entry("state", kit.m(use("ll"), "move", builder.tuple())),
                        entry(
                            "chg",
                            component.shared_value(builder, kit, "chg", kit.m(use("changed"), "move", builder.tuple())),
                        ),
                    ),
                )
            ),
        ),
    )
    # The position of layer `id`'s row, none for an unknown id.
    kit.dep(
        statements,
        "ll_find",
        ["ll", "id"],
        ["ll_ref", "t_i32"],
        "opt_usize_t",
        builder.sequence(
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                builder.field(layers_field("rows"), "len"),
                "rows",
                *row_at(use("i")),
                kit.if_(kit.eq(row_field("id"), use("id")), kit.ret(kit.call("opt_usize_some", use("i")))),
            ),
            builder.return_(kit.call("opt_usize_none")),
        ),
    )
    # The rows' look and the properties shown: the selected layer's.
    kit.dep(
        statements,
        "ll_show",
        ["ll"],
        ["ll_ref"],
        "t_void",
        kit.for_(
            "i",
            kit.num(0, "t_usize"),
            builder.field(layers_field("rows"), "len"),
            "rows",
            *row_at(use("i")),
            kit.if_else(
                is_selected(row_field("id")),
                ui_call("class", row_field("row"), text_string("c_layer_sel")),
                ui_call("class", row_field("row"), text_string("c_layer")),
            ),
            ui_call("hide", row_field("props"), kit.not_(is_selected(row_field("id")))),
        ),
    )

    # Writes layer `id`'s entry from its row.
    kit.dep(
        statements,
        "ll_put",
        ["ll", "id"],
        ["ll_mut", "t_i32"],
        "t_void",
        with_row(
            use("id"),
            "ref",
            builder.let("w", json_call("jw_new", kit.call("bytes_new", builder.tuple()))),
            json_call("jw_object_begin", use("w")),
            json_call("jw_key", use("w"), text_string("k_v")),
            json_call("jw_bool", use("w"), row_field("visible")),
            json_call("jw_key", use("w"), text_string("k_o")),
            json_call("jw_num", use("w"), row_field("opacity")),
            json_call("jw_object_end", use("w")),
            state_call("st_put", layers_field("st"), layers_field("sec"), use("id"), written(builder, use("w"))),
        ),
    )
    # The rows' handlers: layer `id`'s row changed its visibility or opacity (written to the document), or was
    # clicked (selected).
    kit.dep(
        statements,
        "ll_on_visible",
        ["ll", "id"],
        ["ll_mut", "t_i32"],
        "t_void",
        builder.sequence(
            with_row(use("id"), "mut", kit.set(row_field("visible"), ui_call("checked", row_field("check")))),
            kit.call("ll_put", use("ll"), use("id")),
        ),
    )
    kit.dep(
        statements,
        "ll_on_opacity",
        ["ll", "id"],
        ["ll_mut", "t_i32"],
        "t_void",
        builder.sequence(
            with_row(use("id"), "mut", kit.set(row_field("opacity"), ui_call("value", row_field("range")))),
            kit.call("ll_put", use("ll"), use("id")),
        ),
    )
    kit.dep(
        statements,
        "ll_select",
        ["ll", "id"],
        ["ll_mut", "t_i32"],
        "t_void",
        builder.sequence(
            kit.set(layers_field("selected"), kit.call("opt_i32_some", use("id"))),
            kit.call("ll_show", use("ll")),
        ),
    )
    # The rows' closures (editor-ui's `ev_cb`): each captures the list, its layer's id and the editor's callable,
    # runs the handler (the state's writer held) and, after a change of the document, the editor's `changed` with
    # the event (the state released: the editor reads the list again).
    for name, handler, notifies in [
        ("sel_make", "ll_select", False),
        ("check_make", "ll_on_visible", True),
        ("range_make", "ll_on_opacity", True),
    ]:
        capture = builder.use("self")
        steps = [
            builder.sequence(
                *component.guarded(builder, kit, "ll", builder.field(capture, "ll"), "ll"),
                kit.call(handler, use("ll"), builder.field(capture, "id")),
            )
        ]
        if notifies:
            steps.append(
                component.notify(
                    builder,
                    kit,
                    "chg",
                    builder.field(capture, "chg"),
                    kit.m(builder.use("arg"), "move", builder.tuple()),
                )
            )
        statements.append(
            builder.let(
                name,
                builder.field(
                    builder.call(
                        builder.field(builder.use("closure"), "new"),
                        builder.record(
                            entry("callable", builder.use("ev_cb_t")),
                            entry(
                                "capture",
                                builder.record(
                                    entry("ll", builder.use("ll_t")),
                                    entry("id", builder.use("t_i32")),
                                    entry("chg", builder.use("chg_t")),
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
        capturing the layer's id: `lo(name)({ll, id, chg})` (in an operation over the component `llc`)."""
        return builder.call(
            kit.lo(name),
            builder.record(
                entry("ll", component.share(builder, kit, "ll", builder.field(use("llc"), "state"))),
                entry("id", use("id")),
                entry("chg", component.share(builder, kit, "chg", builder.field(use("llc"), "chg"))),
            ),
        )

    kit.dep(
        statements,
        "ll_add",
        ["llc", "id", "name"],
        ["llc_mut", "t_i32", "str_t"],
        "t_void",
        builder.sequence(
            # the row's listeners come out of the block holding the state's writer (it borrows through `llc`), then
            # go to the component
            builder.let(
                "rowl",
                builder.module_builder.labeled(
                    "__add",
                    over(
                        "mut",
                        kit.if_(kit.eq(use("id"), builder.number(0)), trap(builder)),
                        builder.match_of(
                            kit.call("ll_find", use("ll"), use("id")),
                            "_",
                            None,
                            entry("some", trap(builder)),
                            entry("none", builder.sequence()),
                        ),
                        builder.let(
                            "row", ui_call("el", layers_field("list"), text_string("t_div"), text_string("c_layer"))
                        ),
                        builder.let("l_sel", ui_call("listen_click", use("row"), row_closure("sel_make"))),
                        builder.let("check", ui_call("input_check", use("row"), kit.b(True))),
                        builder.let(
                            "l_check",
                            ui_call("listen_change", use("check"), row_closure("check_make")),
                        ),
                        builder.let("label", ui_call("el", use("row"), text_string("t_span"), text_string("c_name"))),
                        ui_call("text", use("label"), use("name")),
                        builder.let("range", ui_call("input_range", use("row"), f64(0), f64(1), f64(0.05), f64(1))),
                        builder.let(
                            "l_range",
                            ui_call("listen_input", use("range"), row_closure("range_make")),
                        ),
                        builder.let(
                            "props",
                            ui_call("el", layers_field("props"), text_string("t_div"), text_string("c_section")),
                        ),
                        kit.m(
                            layers_field("rows"),
                            "push",
                            kit.call(
                                "row_make",
                                builder.record(
                                    *[
                                        entry(name, kit.m(use(name), "move", builder.tuple()))
                                        for name in ["row", "check", "range", "props"]
                                    ],
                                    entry("visible", kit.b(True)),
                                    entry("opacity", f64(1)),
                                    entry("id", use("id")),
                                ),
                            ),
                        ),
                        builder.match_of(
                            layers_field("selected"),
                            "_",
                            None,
                            entry("none", kit.set(layers_field("selected"), kit.call("opt_i32_some", use("id")))),
                            entry("some", builder.sequence()),
                        ),
                        kit.call("ll_show", use("ll")),
                        builder.module_builder.return_to(
                            "__add",
                            kit.call(
                                "rowl_make",
                                builder.record(
                                    *[
                                        entry(name, kit.m(use(name), "move", builder.tuple()))
                                        for name in ["l_sel", "l_check", "l_range"]
                                    ],
                                    entry("id", use("id")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            kit.m(builder.field(use("llc"), "rowls"), "push", use("rowl")),
        ),
    )
    kit.dep(
        statements,
        "ll_remove",
        ["llc", "id"],
        ["llc_mut", "t_i32"],
        "t_void",
        builder.sequence(
            # the row's listeners, by the id (before the state's writer is taken: it borrows through `llc`)
            kit.for_(
                "j",
                kit.num(0, "t_usize"),
                builder.field(builder.field(use("llc"), "rowls"), "len"),
                "rowls",
                kit.if_(
                    kit.eq(
                        builder.field(kit.m(builder.field(use("llc"), "rowls"), "at", use("j")), "id"),
                        use("id"),
                    ),
                    builder.sequence(
                        builder.let("gone", kit.m(builder.field(use("llc"), "rowls"), "remove", use("j")))
                    ),
                    kit.brk("rowls"),
                ),
            ),
            over(
                "mut",
                found(
                    use("id"),
                    "i",
                    builder.sequence(
                        *row_at(use("i")), ui_call("remove", row_field("row")), ui_call("remove", row_field("props"))
                    ),
                    builder.sequence(builder.let("gone", kit.m(layers_field("rows"), "remove", use("i")))),
                ),
                state_call("st_del", layers_field("st"), layers_field("sec"), use("id")),
                kit.if_(
                    is_selected(use("id")),
                    kit.if_else(
                        kit.gt(builder.field(layers_field("rows"), "len"), builder.number(0)),
                        kit.set(
                            layers_field("selected"),
                            kit.call(
                                "opt_i32_some",
                                builder.field(kit.m(layers_field("rows"), "at", builder.number(0)), "id"),
                            ),
                        ),
                        kit.set(layers_field("selected"), kit.call("opt_i32_none")),
                    ),
                ),
                kit.call("ll_show", use("ll")),
            ),
        ),
    )
    kit.dep(
        statements,
        "ll_move",
        ["llc", "id", "to"],
        ["llc_mut", "t_i32", "t_usize"],
        "t_void",
        over(
            "mut",
            found(
                use("id"),
                "i",
                kit.if_(
                    kit.ge(use("to"), builder.field(layers_field("rows"), "len")),
                    trap(builder),
                ),
                builder.let("moved", kit.m(layers_field("rows"), "remove", use("i"))),
                kit.m(
                    layers_field("rows"),
                    "insert",
                    builder.tuple(use("to"), kit.m(use("moved"), "move", builder.tuple())),
                ),
                *row_at(use("to")),
                kit.if_else(
                    kit.lt(kit.add(use("to"), builder.number(1)), builder.field(layers_field("rows"), "len")),
                    ui_call(
                        "insert_before",
                        layers_field("list"),
                        row_field("row"),
                        builder.field(kit.m(layers_field("rows"), "at", kit.add(use("to"), builder.number(1))), "row"),
                    ),
                    ui_call("append", layers_field("list"), row_field("row")),
                ),
            ),
        ),
    )
    # The properties element of layer `id`, another owned handle of it, for a component to build its controls in (the
    # element goes with the layer; the handle is the caller's).
    kit.dep(
        statements,
        "ll_props",
        ["llc", "id"],
        ["llc_ref", "t_i32"],
        "el_t",
        over(
            "ref",
            found(
                use("id"),
                "ri",
                kit.ret(ui_call("dup", builder.field(kit.m(layers_field("rows"), "at", use("ri")), "props"))),
            ),
        ),
    )
    kit.dep(
        statements,
        "ll_visible",
        ["llc", "id"],
        ["llc_ref", "t_i32"],
        "t_bool",
        over("ref", with_row(use("id"), "ref", kit.ret(kit.val(row_field("visible"), "t_bool")))),
    )
    kit.dep(
        statements,
        "ll_opacity",
        ["llc", "id"],
        ["llc_ref", "t_i32"],
        "t_f64",
        over("ref", with_row(use("id"), "ref", kit.ret(kit.val(row_field("opacity"), "t_f64")))),
    )
    kit.dep(
        statements,
        "ll_selected",
        ["llc"],
        ["llc_ref"],
        "opt_i32_t",
        over("ref", builder.return_(kit.val(layers_field("selected"), "opt_i32_t"))),
    )
    kit.dep(
        statements,
        "ll_sync",
        ["llc"],
        ["llc_mut"],
        "t_void",
        over(
            "mut",
            kit.for_(
                "c",
                kit.num(0, "t_usize"),
                state_call("st_changed_count", layers_field("st"), layers_field("sec")),
                "changed",
                builder.let("id", state_call("st_changed_at", layers_field("st"), layers_field("sec"), use("c"))),
                builder.match_of(
                    kit.call("ll_find", use("ll"), use("id")),
                    "i",
                    None,
                    entry("none", kit.cont("changed")),
                    entry(
                        "some",
                        builder.sequence(
                            *row_at(use("i"), "mut"),
                            builder.match_of(
                                state_call("st_get", layers_field("st"), layers_field("sec"), use("id")),
                                "text",
                                None,
                                entry(
                                    "some",
                                    builder.sequence(
                                        builder.let("p", json_call("jp_new", use("text"))),
                                        *read_object(
                                            kit,
                                            builder,
                                            json_call,
                                            use("p"),
                                            [
                                                (
                                                    text_string("k_v"),
                                                    [
                                                        expect(
                                                            kit,
                                                            builder,
                                                            use("p"),
                                                            "bool",
                                                            kit.set(row_field("visible"), use("ev")),
                                                        )
                                                    ],
                                                ),
                                                (
                                                    text_string("k_o"),
                                                    [
                                                        expect(
                                                            kit,
                                                            builder,
                                                            use("p"),
                                                            "number",
                                                            kit.set(
                                                                row_field("opacity"),
                                                                json_call("jr_num", use("ev")),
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
                                        kit.set(row_field("visible"), kit.b(True)),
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
            state_call("st_changed_clear", layers_field("st"), layers_field("sec")),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
