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
`ll_move(ll, id, to)` moves a layer's row to position `to`. `ll_props(ll, id)` is another owned handle of the
element for the layer's properties (the element goes with the layer); `ll_visible(ll, id)`, `ll_opacity(ll, id)`,
`ll_selected(ll)` (an option).
`ll_sync(ll)` follows the document."""

from ..collections import closure as closure_lib
from ..eco_mb import p
from . import component, editor_json, editor_mem, editor_state, editor_types, editor_ui
from .component import imports, record, trap, use, vec
from .editor_json import expect, read_object
from ..llvm.kit import Kit
from ..wasm.kit import library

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
    "t_change": "change",
    "t_input_ev": "input",
    "t_click": "click",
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
    "el_own",
    "el_raw",
    "node_raw",
    "node_ref",
    "input_t",
    "input_own",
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
ROWL_FIELDS = [
    ("l_sel", "listener_t"),
    ("l_check", "listener_t"),
    ("l_range", "listener_t"),
    ("id", "t_i32"),
]
# The state: the elements, the rows, the selection and the write buffer.
STATE_FIELDS = [
    ("st", "st_t"),
    ("sec", "sec_t"),
    ("list", "el_t"),
    ("props", "el_t"),
    ("rows", "rows_t"),
    ("selected", "opt_i32_t"),
    ("buf", "bytes_t"),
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


def module(e):
    k = Kit(e)
    x = []
    k.bind(x)
    imports(
        e,
        x,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("types", editor_types.FILE),
        ("state", editor_state.FILE),
        ("ui", editor_ui.FILE),
        ("json", editor_json.FILE),
        ("closure", closure_lib.FILE),
    )
    use(e, x, "types", editor_types.EXPORTS)
    use(e, x, "ui", UI_TYPES)
    use(e, x, "state", ["st_t", "st_sref", "sec_t"])
    record(e, x, "row", ROW_FIELDS)
    vec(e, x, "rows", "row_t")
    record(e, x, "rowl", ROWL_FIELDS)
    vec(e, x, "rowls", "rowl_t")
    x.append(e.let("shared", e.import_local("shared", "shared-llvm.atz")))
    x.append(e.let("cell", e.import_local("cell", "cell-llvm.atz")))
    x.append(e.let("mem", e.import_local("mem", editor_mem.FILE)))
    component.shared_record(e, x, "ll", STATE_FIELDS)
    component.shared_cell(e, x, "chg", "ev_cb_t")
    record(e, x, "llc", COMPONENT_FIELDS)
    for name, text in TEXTS.items():
        k.text(x, name, text)
    v = e.v
    f = k.f64

    def J(fn, *args):
        return k.lib("json", fn, *args)

    def S(fn, *args):
        return k.lib("state", fn, *args)

    def U(fn, *args):
        return k.lib("ui", fn, *args)

    def ts(name):
        return k.sconst(name)

    def ll(name):
        return e.fld(v("ll"), name)

    def over(kind, *body_):
        """Statements of an operation over the component `llc`: `ll` bound to its state's record (`kind`: ref or mut,
        the state's reader or writer held), then `body_`."""
        return e.seq(*component.guarded(e, k, "ll", e.fld(v("llc"), "state"), "ll", kind), *body_)

    def row_at(i, kind="ref"):
        """Statements binding `r` to a borrow (`kind`: ref or mut) of row `i`."""
        return [e.let("r", getattr(k, kind)(k.m(ll("rows"), "at", i), "row"))]

    def with_row(id_, kind, *body_):
        """A statement running `body_` with `r` a borrow (`kind`: ref or mut) of layer `id_`'s row (a missing layer
        traps)."""
        return found(id_, "ri", *row_at(v("ri"), kind), *body_)

    def rf(name):
        return e.fld(v("r"), name)

    def sel_is(id_):
        """Whether layer `id_` is the selected one."""
        return e.match_of(
            ll("selected"),
            "__s",
            None,
            p("some", k.eq(id_, v("__s"))),
            p("none", k.b(False)),
        )

    def found(id_, bind, *body_):
        """A statement running `body_` with `bind` the position of layer `id_`'s row; a missing layer traps."""
        return e.match_of(
            k.call("ll_find", v("ll"), id_),
            bind,
            None,
            p("some", e.seq(*body_)),
            p("none", trap(e)),
        )

    k.dep(
        x,
        "ll_new",
        ["st", "key", "parent", "changed"],
        ["st_sref", "str_t", "node_ref", "ev_cb_t"],
        "llc_t",
        e.seq(
            U("style", v("parent"), ts("t_css")),
            e.let("list", U("el", v("parent"), ts("t_div"), ts("c_section"))),
            e.let("head", U("el", v("list"), ts("t_div"), ts("c_heading"))),
            U("text", v("head"), ts("t_layers")),
            e.let("props", U("el", v("parent"), ts("t_div"), ts("c_section"))),
            e.let("sec", S("st_section", v("st"), v("key"))),
            e.let(
                "ll",
                component.shared_new(
                    e,
                    k,
                    "ll",
                    [
                        # the component is an owner of the shared store
                        ("st", S("st_share", v("st"))),
                        ("sec", v("sec")),
                        ("list", k.m(v("list"), "move", e.tup())),
                        ("props", k.m(v("props"), "move", e.tup())),
                        ("rows", k.call("rows_new", e.tup())),
                        ("selected", k.call("opt_i32_none")),
                        ("buf", k.call("bytes_new", e.tup())),
                    ],
                ),
            ),
            e.ret(
                k.call(
                    "llc_make",
                    e.rec(
                        p("rowls", k.call("rowls_new", e.tup())),
                        p("state", k.m(v("ll"), "move", e.tup())),
                        p("chg", component.shared_value(e, k, "chg", k.m(v("changed"), "move", e.tup()))),
                    ),
                )
            ),
        ),
    )
    # The position of layer `id`'s row, none for an unknown id.
    k.dep(
        x,
        "ll_find",
        ["ll", "id"],
        ["ll_ref", "t_i32"],
        "opt_i32_t",
        e.seq(
            k.for_(
                "i",
                0,
                e.fld(ll("rows"), "len"),
                "rows",
                *row_at(v("i")),
                k.if_(k.eq(rf("id"), v("id")), k.ret(k.call("opt_i32_some", v("i")))),
            ),
            e.ret(k.call("opt_i32_none")),
        ),
    )
    # The rows' look and the properties shown: the selected layer's.
    k.dep(
        x,
        "ll_show",
        ["ll"],
        ["ll_ref"],
        "t_void",
        k.for_(
            "i",
            0,
            e.fld(ll("rows"), "len"),
            "rows",
            *row_at(v("i")),
            k.if_else(
                sel_is(rf("id")),
                U("class", rf("row"), ts("c_layer_sel")),
                U("class", rf("row"), ts("c_layer")),
            ),
            U("hide", rf("props"), k.not_(sel_is(rf("id")))),
        ),
    )

    # Writes layer `id`'s entry from its row.
    k.dep(
        x,
        "ll_put",
        ["ll", "id"],
        ["ll_mut", "t_i32"],
        "t_void",
        with_row(
            v("id"),
            "ref",
            e.let("buf", k.mut(ll("buf"), "bytes")),
            k.m(v("buf"), "clear", e.tup()),
            e.let("w", J("jw_new", v("buf"))),
            k.m(v("w"), "object_begin", e.tup()),
            k.m(v("w"), "key", ts("k_v")),
            k.m(v("w"), "bool", rf("visible")),
            k.m(v("w"), "key", ts("k_o")),
            J("jw_num", v("w"), rf("opacity")),
            k.m(v("w"), "object_end", e.tup()),
            S("st_put", ll("st"), ll("sec"), v("id"), v("buf")),
        ),
    )
    # The rows' handlers: layer `id`'s row changed its visibility or opacity (written to the document), or was
    # clicked (selected).
    k.dep(
        x,
        "ll_on_visible",
        ["ll", "id"],
        ["ll_mut", "t_i32"],
        "t_void",
        e.seq(
            with_row(v("id"), "mut", k.set(rf("visible"), U("checked", rf("check")))),
            k.call("ll_put", v("ll"), v("id")),
        ),
    )
    k.dep(
        x,
        "ll_on_opacity",
        ["ll", "id"],
        ["ll_mut", "t_i32"],
        "t_void",
        e.seq(
            with_row(v("id"), "mut", k.set(rf("opacity"), U("value", rf("range")))),
            k.call("ll_put", v("ll"), v("id")),
        ),
    )
    k.dep(
        x,
        "ll_select",
        ["ll", "id"],
        ["ll_mut", "t_i32"],
        "t_void",
        e.seq(
            k.set(ll("selected"), k.call("opt_i32_some", v("id"))),
            k.call("ll_show", v("ll")),
        ),
    )
    # The rows' closures (editor-ui's `ev_cb`): each captures the list, its layer's id and the editor's callable,
    # runs the handler (the state's writer held) and, after a change of the document, the editor's `changed` with
    # the event (the state released: the editor reads the list again).
    for name, handler, notify in [
        ("sel_make", "ll_select", False),
        ("check_make", "ll_on_visible", True),
        ("range_make", "ll_on_opacity", True),
    ]:
        cap = e.v("self")
        steps = [
            e.seq(*component.guarded(e, k, "ll", e.fld(cap, "ll"), "ll"), k.call(handler, v("ll"), e.fld(cap, "id")))
        ]
        if notify:
            steps.append(component.notify(e, k, "chg", e.fld(cap, "chg"), k.m(e.v("arg"), "move", e.tup())))
        x.append(
            e.let(
                name,
                e.fld(
                    e.call(
                        e.fld(e.v("closure"), "new"),
                        e.rec(
                            p("callable", e.v("ev_cb_t")),
                            p(
                                "capture",
                                e.rec(p("ll", e.v("ll_t")), p("id", e.v("t_i32")), p("chg", e.v("chg_t"))),
                            ),
                            p("body", e.stage(e.seq(*steps))),
                        ),
                    ),
                    "make",
                ),
            )
        )

    def row_closure(name):
        """A row's closure (owned, for its listener) owning a share of the state and of the editor's callable and
        capturing the layer's id: `lo(name)({ll, id, chg})` (in an operation over the component `llc`)."""
        return e.call(
            k.lo(name),
            e.rec(
                p("ll", component.share(e, k, "ll", e.fld(v("llc"), "state"))),
                p("id", v("id")),
                p("chg", component.share(e, k, "chg", e.fld(v("llc"), "chg"))),
            ),
        )

    k.dep(
        x,
        "ll_add",
        ["llc", "id", "name"],
        ["llc_mut", "t_i32", "str_t"],
        "t_void",
        e.seq(
            # the row's listeners come out of the block holding the state's writer (it borrows through `llc`), then
            # go to the component
            e.let(
                "rowl",
                e.mb.labeled(
                    "__add",
                    over(
                        "mut",
                        k.if_(k.eq(v("id"), e.n(0)), trap(e)),
                        e.match_of(
                            k.call("ll_find", v("ll"), v("id")),
                            "_",
                            None,
                            p("some", trap(e)),
                            p("none", e.seq()),
                        ),
                        e.let("row", U("el", ll("list"), ts("t_div"), ts("c_layer"))),
                        e.let("l_sel", U("listen", v("row"), ts("t_click"), row_closure("sel_make"))),
                        e.let("check", U("input_check", v("row"), k.b(True))),
                        e.let(
                            "l_check",
                            U("listen", v("check"), ts("t_change"), row_closure("check_make")),
                        ),
                        e.let("label", U("el", v("row"), ts("t_span"), ts("c_name"))),
                        U("text", v("label"), v("name")),
                        e.let("range", U("input_range", v("row"), f(0), f(1), f(0.05), f(1))),
                        e.let(
                            "l_range",
                            U("listen", v("range"), ts("t_input_ev"), row_closure("range_make")),
                        ),
                        e.let("props", U("el", ll("props"), ts("t_div"), ts("c_section"))),
                        k.m(
                            ll("rows"),
                            "push",
                            k.call(
                                "row_make",
                                e.rec(
                                    *[
                                        p(name, k.m(v(name), "move", e.tup()))
                                        for name in ["row", "check", "range", "props"]
                                    ],
                                    p("visible", k.b(True)),
                                    p("opacity", f(1)),
                                    p("id", v("id")),
                                ),
                            ),
                        ),
                        e.match_of(
                            ll("selected"),
                            "_",
                            None,
                            p("none", k.set(ll("selected"), k.call("opt_i32_some", v("id")))),
                            p("some", e.seq()),
                        ),
                        k.call("ll_show", v("ll")),
                        e.mb.return_to(
                            "__add",
                            k.call(
                                "rowl_make",
                                e.rec(
                                    *[
                                        p(name, k.m(v(name), "move", e.tup()))
                                        for name in ["l_sel", "l_check", "l_range"]
                                    ],
                                    p("id", v("id")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            k.m(e.fld(v("llc"), "rowls"), "push", v("rowl")),
        ),
    )
    k.dep(
        x,
        "ll_remove",
        ["llc", "id"],
        ["llc_mut", "t_i32"],
        "t_void",
        e.seq(
            # the row's listeners, by the id (before the state's writer is taken: it borrows through `llc`)
            k.for_(
                "j",
                0,
                e.fld(e.fld(v("llc"), "rowls"), "len"),
                "rowls",
                k.if_(
                    k.eq(
                        e.fld(k.m(e.fld(v("llc"), "rowls"), "at", v("j")), "id"),
                        v("id"),
                    ),
                    e.seq(e.let("gone", k.m(e.fld(v("llc"), "rowls"), "remove", v("j")))),
                    k.brk("rowls"),
                ),
            ),
            over(
                "mut",
                found(
                    v("id"),
                    "i",
                    e.seq(*row_at(v("i")), U("remove", rf("row")), U("remove", rf("props"))),
                    e.seq(e.let("gone", k.m(ll("rows"), "remove", v("i")))),
                ),
                S("st_del", ll("st"), ll("sec"), v("id")),
                k.if_(
                    sel_is(v("id")),
                    k.if_else(
                        k.gt(e.fld(ll("rows"), "len"), e.n(0)),
                        k.set(
                            ll("selected"),
                            k.call("opt_i32_some", e.fld(k.m(ll("rows"), "at", e.n(0)), "id")),
                        ),
                        k.set(ll("selected"), k.call("opt_i32_none")),
                    ),
                ),
                k.call("ll_show", v("ll")),
            ),
        ),
    )
    k.dep(
        x,
        "ll_move",
        ["llc", "id", "to"],
        ["llc_mut", "t_i32", "t_i32"],
        "t_void",
        over(
            "mut",
            found(
                v("id"),
                "i",
                k.if_(
                    k.or_(k.lt(v("to"), e.n(0)), k.ge(v("to"), e.fld(ll("rows"), "len"))),
                    trap(e),
                ),
                e.let("moved", k.m(ll("rows"), "remove", v("i"))),
                k.m(
                    ll("rows"),
                    "insert",
                    e.tup(v("to"), k.m(v("moved"), "move", e.tup())),
                ),
                *row_at(v("to")),
                k.if_else(
                    k.lt(k.add(v("to"), e.n(1)), e.fld(ll("rows"), "len")),
                    U(
                        "insert_before",
                        ll("list"),
                        rf("row"),
                        e.fld(k.m(ll("rows"), "at", k.add(v("to"), e.n(1))), "row"),
                    ),
                    U("append", ll("list"), rf("row")),
                ),
            ),
        ),
    )
    # The properties element of layer `id`, another owned handle of it, for a component to build its controls in (the
    # element goes with the layer; the handle is the caller's).
    k.dep(
        x,
        "ll_props",
        ["llc", "id"],
        ["llc_ref", "t_i32"],
        "el_t",
        over(
            "ref",
            found(
                v("id"),
                "ri",
                k.ret(U("dup", e.fld(k.m(ll("rows"), "at", v("ri")), "props"))),
            ),
        ),
    )
    k.dep(
        x,
        "ll_visible",
        ["llc", "id"],
        ["llc_ref", "t_i32"],
        "t_bool",
        over("ref", with_row(v("id"), "ref", k.ret(rf("visible")))),
    )
    k.dep(
        x,
        "ll_opacity",
        ["llc", "id"],
        ["llc_ref", "t_i32"],
        "t_f64",
        over("ref", with_row(v("id"), "ref", k.ret(rf("opacity")))),
    )
    k.dep(
        x,
        "ll_selected",
        ["llc"],
        ["llc_ref"],
        "opt_i32_t",
        over("ref", e.ret(ll("selected"))),
    )
    k.dep(
        x,
        "ll_sync",
        ["llc"],
        ["llc_mut"],
        "t_void",
        over(
            "mut",
            k.for_(
                "c",
                0,
                S("st_changed_count", ll("st"), ll("sec")),
                "changed",
                e.let("id", S("st_changed_at", ll("st"), ll("sec"), v("c"))),
                e.match_of(
                    k.call("ll_find", v("ll"), v("id")),
                    "i",
                    None,
                    p("none", k.cont("changed")),
                    p(
                        "some",
                        e.seq(
                            *row_at(v("i"), "mut"),
                            e.match_of(
                                S("st_get", ll("st"), ll("sec"), v("id")),
                                "text",
                                None,
                                p(
                                    "some",
                                    e.seq(
                                        e.let("p", J("jp_new", k.bytes_str(v("text")))),
                                        *read_object(
                                            k,
                                            e,
                                            J,
                                            v("p"),
                                            [
                                                (
                                                    ts("k_v"),
                                                    [
                                                        expect(
                                                            k,
                                                            e,
                                                            v("p"),
                                                            "bool",
                                                            k.set(rf("visible"), v("ev")),
                                                        )
                                                    ],
                                                ),
                                                (
                                                    ts("k_o"),
                                                    [
                                                        expect(
                                                            k,
                                                            e,
                                                            v("p"),
                                                            "number",
                                                            k.set(
                                                                rf("opacity"),
                                                                J("jr_num", v("ev")),
                                                            ),
                                                        )
                                                    ],
                                                ),
                                            ],
                                        ),
                                    ),
                                ),
                                p(
                                    "none",
                                    e.seq(
                                        k.set(rf("visible"), k.b(True)),
                                        k.set(rf("opacity"), f(1)),
                                    ),
                                ),
                            ),
                            U("set_checked", rf("check"), rf("visible")),
                            U("set_value", rf("range"), rf("opacity")),
                        ),
                    ),
                ),
            ),
            S("st_changed_clear", ll("st"), ll("sec")),
        ),
    )
    return library(e, x, TYPE_EXPORTS, EXPORTS)
