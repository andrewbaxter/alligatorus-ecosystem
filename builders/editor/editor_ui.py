"""editor-ui.atz: the DOM controls of the editor components (llvm target; dependencies over webidl-llvm.atz's hooks,
typed with the ecosystem's libraries).

Types (exported): `str` and `bytes` are editor-types.atz's (a text dependency's `str` is `Kit.sconst`); elements are
webidl-llvm.atz handles, owned (`el_t`, released when the binding holding them drops) or raw (`el_raw`, a borrowed
use), for `Element`, `HTMLInputElement` (`input_*`), `HTMLSelectElement` (`select_*`), `Event` (`event_*`),
`KeyboardEvent` (`key_*`), `MouseEvent` (`mouse_*`), `PointerEvent` (`pev_*`), `WheelEvent` (`wheel_*`), `Node`
(`node_raw`) and `EventTarget` (`target_raw`); `ev_cb`, `key_cb`, `mouse_cb`, `pev_cb` and `wheel_cb` are the
callables (closure-llvm.atz) of event handlers, `callable(event_t)` (`key_t`, ...): the `call` takes the owned event
of the handler's interface, released when the handler returns unless moved; `frame_cb` is `callable(f64)` (the
frame's time).

`init(root)` adds the stylesheet (classes `ed_*`, styled only with the ide's `--merman-*` variables) to `root`;
`style(parent, css)` adds a component's own stylesheet (a `str`) under `parent`.
`el(parent, tag, class)` appends an element (an owned `Element` handle); `text(el, s)` sets its
text; `attr(el, name, value)` and `attr_num(el, name, x)` (`x` as its shortest text) set attributes;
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
`button(parent, label, cb)` (no row: the button itself, reporting `click`; `button_t`, `el` an `Element`);
`range(parent, label, min, max, step, value, cb)` (a slider reporting `input`), `check(parent, label, checked, cb)`
(a checkbox reporting `change`; `checked` a bool), `textbox(parent, label, cb)` (a text field reporting `change`) and
`color(parent,
label, cb)` (a color picker reporting `input`) (`inputw_t`, `el` an `HTMLInputElement`); `select(parent, label,
cb)` (a dropdown reporting `change`, its options added with `option(select, text)`; `selectw_t`, `el` an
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
from ..eco_mb import p
from . import component, editor_types
from .component import record
from ..numeric import text_llvm
from ..llvm.kit import Kit, library

FILE = "editor-ui.atz"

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
    ("h_as_el", "cast", "Element", ""),
    ("h_as_target", "cast", "EventTarget", ""),
    ("h_as_input", "cast", "HTMLInputElement", ""),
    ("h_as_select", "cast", "HTMLSelectElement", ""),
    ("h_owner", "get", "Node", "ownerDocument"),
    ("h_create", "op", "Document", "createElement"),
    ("h_append", "op", "Node", "appendChild"),
    ("h_insert_before", "op", "Node", "insertBefore"),
    ("h_remove", "op", "Element", "remove"),
    ("h_text", "set", "Node", "textContent"),
    ("h_class", "set", "Element", "className"),
    ("h_set_attr", "op", "Element", "setAttribute"),
    ("h_get_attr", "op", "Element", "getAttribute"),
    ("h_del_attr", "op", "Element", "removeAttribute"),
    ("h_listen", "op", "EventTarget", "addEventListener"),
    ("h_frame_cb", "callback", "FrameRequestCallback", ""),
    ("h_raf", "op", "Window", "requestAnimationFrame"),
    ("h_caf", "op", "Window", "cancelAnimationFrame"),
    ("h_performance", "get", "Window", "performance"),
    ("h_now", "op", "Performance", "now"),
    ("h_prevent", "op", "Event", "preventDefault"),
    ("h_stop", "op", "Event", "stopPropagation"),
    ("h_value_num", "get", "HTMLInputElement", "valueAsNumber"),
    ("h_set_value_num", "set", "HTMLInputElement", "valueAsNumber"),
    ("h_checked", "get", "HTMLInputElement", "checked"),
    ("h_set_checked", "set", "HTMLInputElement", "checked"),
    ("h_value_str", "get", "HTMLInputElement", "value"),
    ("h_key", "get", "KeyboardEvent", "key"),
    ("h_set_value_str", "set", "HTMLInputElement", "value"),
    ("h_selected", "get", "HTMLSelectElement", "selectedIndex"),
    ("h_set_selected", "set", "HTMLSelectElement", "selectedIndex"),
    ("h_string_len", "intrinsic", "", "string_len"),
    ("h_string_copy", "intrinsic", "", "string_copy"),
]

# The handle types bound: (binding prefix, interface; None: `handle_any()`, the handle of anything JS hands over:
# functions and strings), each under `<prefix>_<field>` (`t` the owned type; `opt`/`some`/`none` the raw handle's
# option for a hook's optional or nullable argument).
HANDLE_FIELDS = ["raw", "t", "ref", "mut", "opt", "some", "none"]
HANDLES = [
    ("key", "KeyboardEvent"),
    ("mouse", "MouseEvent"),
    ("pev", "PointerEvent"),
    ("wheel", "WheelEvent"),
    ("node", "Node"),
    ("el", "Element"),
    ("target", "EventTarget"),
    ("doc", "Document"),
    ("win", "Window"),
    ("event", "Event"),
    ("input", "HTMLInputElement"),
    ("select", "HTMLSelectElement"),
    ("perf", "Performance"),
    ("listener_fn", "EventListener"),
    ("frame_fn", "FrameRequestCallback"),
    ("any", None),
]

TEXTS = {
    "t_style": "style",
    "t_div": "div",
    "t_span": "span",
    "t_button": "button",
    "t_input": "input",
    "t_select": "select",
    "t_option": "option",
    "t_type": "type",
    "t_range": "range",
    "t_checkbox": "checkbox",
    "t_textfield": "text",
    "t_color": "color",
    "t_min": "min",
    "t_max": "max",
    "t_step": "step",
    "t_hidden": "hidden",
    "t_css": CSS,
    "t_hexdigits": "0123456789abcdef",
    "t_empty": "",
    "c_row": "ed_row",
    "c_label": "ed_label",
    "c_button": "ed_button",
    "c_input": "ed_input",
}

# The callables (closure-llvm.atz): (name, argument type). An event handler's takes the owned event of its listener's
# interface (`ev_cb` an `Event`, `key_cb` a `KeyboardEvent`, ...); `frame_cb` the frame's time.
CALLABLES = [
    ("ev_cb", "event_t"),
    ("key_cb", "key_t"),
    ("mouse_cb", "mouse_t"),
    ("pev_cb", "pev_t"),
    ("wheel_cb", "wheel_t"),
    ("frame_cb", "t_f64"),
]
# The events listened for (`listen_<event>`), each with its handler's callable: the event's static interface is the
# spec's (webidl.atz meets the interfaces webref's event data declares for it; the callback hook of the event refuses
# a handler of any other interface).
LISTEN_EVENTS = {
    "click": "ev_cb",
    "input": "ev_cb",
    "change": "ev_cb",
    "keydown": "key_cb",
    "pointerdown": "pev_cb",
    "pointermove": "pev_cb",
    "pointerup": "pev_cb",
    "pointercancel": "pev_cb",
    "contextmenu": "pev_cb",
    "dblclick": "mouse_cb",
    "wheel": "wheel_cb",
}

# The names the module exports beside its widgets: the string, byte vec, handle and callable types.
SHARED_TYPES = (
    [
        "t_pu8",
        "str_t",
        "str_of",
        "bytes_t",
        "bytes_ref",
        "bytes_mut",
        "bytes_new",
        "rgb_t",
    ]
    + [pre + "_" + f for pre, _ in HANDLES for f in ["raw", "t", "ref", "mut"]]
    + [cb + "_" + f for cb, _ in CALLABLES for f in ["t", "ref"]]
)
WIDGETS = [("button", "el_t"), ("inputw", "input_t"), ("selectw", "select_t")]
TYPE_EXPORTS = SHARED_TYPES + ["listener_t"] + [w + "_" + f for w, _ in WIDGETS for f in ["t", "ref", "mut"]]
EXPORTS = [
    "init",
    "style",
    "el",
    "text",
    "attr",
    "attr_num",
    "hide",
    "class",
    "remove",
    "dup",
    "hex_byte",
    "append",
    "insert_before",
    *["listen_" + ev for ev in LISTEN_EVENTS],
    "row",
    "input",
    "input_range",
    "input_check",
    "input_text",
    "select_el",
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


def hook_options(e, x):
    """Binds the options of a hook's optional text (`opt_bytes_*`, over webidl's `bytes_t`) and boolean (`opt_bool_*`)
    arguments, in a module with `webidl`, `option` and the llvm types bound."""
    for pre, elem in [
        ("opt_bytes", e.fld(e.v("webidl"), "bytes_t")),
        ("opt_bool", e.v("t_bool")),
    ]:
        x.append(e.let(pre + "_r", e.call(e.fld(e.v("option"), "type"), elem)))
        for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
            x.append(e.let(pre + "_" + f, e.fld(e.v(pre + "_r"), g)))


def shared_types(e, k, x):
    """The types every editor module shares, made here: the handles, the callables, the byte vec and the string."""
    k.bind(x)
    x.append(e.let("webidl", e.import_local("webidl", "webidl-llvm.atz")))
    # the hooks' string copy fills vec storage from the host: the sys-only key (registry.py SYS_IMPORTERS)
    x.append(e.let("vec_sys", e.import_local("vec_sys", vec.FILE_SYS)))
    x.append(e.let("vec_data_key", e.fld(e.v("vec_sys"), "data_key")))
    x.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    x.append(e.let("textlib", e.import_local("textlib", text_llvm.FILE)))
    x.append(e.let("libc", e.import_local("libc", "libc-core.atz")))
    x.append(e.let("closure", e.import_local("closure", closure_lib.FILE)))
    x.append(e.let("types", e.import_local("types", editor_types.FILE)))
    for n in editor_types.EXPORTS:
        x.append(e.let(n, e.fld(e.v("types"), n)))
    for pre, iface in HANDLES:
        x.append(
            e.let(
                "h_" + pre,
                (
                    e.call(e.fld(e.v("webidl"), "handle_any"), e.tup())
                    if iface is None
                    else e.call(e.fld(e.v("webidl"), "handle"), e.s(iface))
                ),
            )
        )
        for f in HANDLE_FIELDS:
            x.append(e.let(pre + "_" + f, e.fld(e.v("h_" + pre), "type" if f == "t" else f)))
    hook_options(e, x)
    for name, arg in CALLABLES:
        x.append(
            e.let(
                name + "_r",
                e.call(
                    e.fld(e.v("closure"), "callable"),
                    e.rec(p("arg", e.v(arg)), p("ret", e.v("t_void"))),
                ),
            )
        )
        for f in ["t", "ref", "mut"]:
            x.append(e.let(name + "_" + f, e.fld(e.v(name + "_r"), "type" if f == "t" else f)))


def module(e):
    k = Kit(e)
    x = []
    shared_types(e, k, x)

    # The listener record's layout and its removal dependency, declared over the layout.
    x.append(e.let("record", e.import_local("record", component.RECORD_FILE)))
    x.append(
        e.let(
            "h_unlisten",
            e.call(
                e.fld(e.v("webidl"), "op"),
                e.rec(
                    p("iface", e.s("EventTarget")),
                    p("member", e.s("removeEventListener")),
                ),
            ),
        )
    )
    v = e.v
    # The frame state: a record holding the handler's JS function (which owns the handler closure) and the pending
    # request's id (none when no frame is requested).
    record(
        e,
        x,
        "fstate",
        [("fn", "frame_fn_t"), ("pending", "opt_i32_t")],
    )
    # the module's one global: a static block holding an option of the owned frame state (none until `frame_set`,
    # none again after `frame_clear`: assigning it drops the state)
    x.append(e.let("fstate_opt_r", e.call(e.fld(e.v("option"), "type"), e.v("fstate_t"))))
    for f, g in [("t", "type"), ("mut", "mut"), ("some", "some"), ("none", "none")]:
        x.append(e.let("fstate_opt_" + f, e.fld(e.v("fstate_opt_r"), g)))
    x.append(
        e.let(
            "fcell_s",
            e.call(e.fld(e.v("llvm"), "record"), e.rec(p("fs", e.v("fstate_opt_t")))),
        )
    )
    x.append(e.let("fcell_lay", e.call(e.fld(e.v("record"), "over"), e.v("fcell_s"))))
    x.append(e.let("fcell_raw", e.fld(e.v("fcell_lay"), "raw")))
    x.append(
        e.let(
            "ui_frame",
            e.call(
                e.fld(e.v("llvm"), "alloc_dep"),
                e.rec(p("name", e.s("ui_frame")), p("ty", e.v("fcell_s"))),
            ),
        )
    )
    # The listener record and its owned type: dropping a listener removes it (`unlisten`, over the record's handle),
    # then the record's destroy drops its target and function handles (the function's owning the wrapper, which owns
    # the handler it calls) and frees it.
    x.append(
        e.let(
            "lrec_s",
            e.call(
                e.fld(e.v("llvm"), "record"),
                e.rec(
                    p("target", e.v("target_t")),
                    p("ev", e.v("bytes_t")),
                    p("fn", e.v("listener_fn_t")),
                ),
            ),
        )
    )
    x.append(e.let("lrec", e.call(e.fld(e.v("record"), "over"), e.v("lrec_s"))))
    x.append(e.let("lrec_raw", e.fld(e.v("lrec"), "raw")))
    k.dep(
        x,
        "unlisten",
        ["r"],
        ["lrec_raw"],
        "t_void",
        e.seq(
            k.call(
                "h_unlisten",
                e.fld(v("r"), "target"),
                *k.sargs(k.bytes_str(e.fld(v("r"), "ev"))),
                k.call("any_some", e.fld(v("r"), "fn")),
                k.call("any_none"),
            ),
        ),
    )

    # The listener's owned type over the struct and the dependency.
    x.append(
        e.let(
            "listener_r",
            e.call(
                e.fld(e.v("record"), "owning"),
                e.rec(p("struct", e.v("lrec_s")), p("drop", e.v("unlisten"))),
            ),
        )
    )
    x.append(e.let("listener_t", e.fld(e.v("listener_r"), "type")))
    x.append(e.let("lrec_new", e.fld(e.v("listener_r"), "new")))

    # The widget records and the dependencies; a listener's callback hook per event (`h_listener_<event>`: the
    # event typed as its static interface).
    for bind, kind, iface, member in HOOKS + [
        ("h_listener_" + ev, "callback", "EventListener", ev) for ev in LISTEN_EVENTS
    ]:
        x.append(
            e.let(
                bind,
                e.call(
                    e.fld(e.v("webidl"), kind),
                    e.rec(p("iface", e.s(iface)), p("member", e.s(member))),
                ),
            )
        )
    for name, text in TEXTS.items():
        k.text(x, name, text)
    for ev in LISTEN_EVENTS:
        k.text(x, "e_" + ev, ev)
    for w, el_t in WIDGETS:
        x.append(
            e.let(
                w + "_r",
                e.call(
                    e.fld(e.v("record"), "type"),
                    e.rec(
                        p(
                            "fields",
                            e.rec(p("el", e.v(el_t)), p("listener", e.v("listener_t"))),
                        )
                    ),
                ),
            )
        )
        for f in ["t", "new", "ref", "mut"]:
            x.append(e.let(w + "_" + f, e.fld(e.v(w + "_r"), "type" if f == "t" else f)))

    def s(value):
        return k.sargs(value)

    def t(name):
        return k.sargs(k.sconst(name))

    def ts(name):
        return k.sconst(name)

    def dep(name, params, types, ret, body_):
        k.dep(x, name, params, types, ret, body_)

    def cast_ret(opt):
        """Returns the payload of the option `opt`, a downcast that holds here (none traps)."""
        return e.match_of(
            opt,
            "c",
            None,
            p("some", k.ret(k.m(v("c"), "move", e.tup()))),
            p("none", component.trap(e)),
        )

    # The owned document of a node (an element in a document has one; a missing one traps).
    dep(
        "node_doc",
        ["node"],
        ["node_ref"],
        "doc_t",
        e.match_of(
            k.call("h_owner", v("node")),
            "d",
            None,
            p("some", k.ret(k.m(v("d"), "move", e.tup()))),
            p("none", component.trap(e)),
        ),
    )

    def with_doc(node, *rest):
        """Statements run with `doc`, the owned document of `node`."""
        return [e.let("doc", k.call("node_doc", node)), *rest]

    dep(
        "style",
        ["parent", "css"],
        ["node_ref", "str_t"],
        "t_void",
        e.seq(
            *with_doc(
                v("parent"),
                e.let(
                    "style",
                    k.call("h_create", v("doc"), *t("t_style"), k.call("opt_bytes_none")),
                ),
                k.call("h_text", v("style"), k.call("opt_bytes_some", e.tup(*s(v("css"))))),
                k.call("h_append", v("parent"), v("style")),
            )
        ),
    )
    dep("init", ["root"], ["el_ref"], "t_void", k.call("style", v("root"), ts("t_css")))
    dep(
        "el",
        ["parent", "tag", "cls"],
        ["node_ref", "str_t", "str_t"],
        "el_t",
        e.seq(
            *with_doc(
                v("parent"),
                e.let(
                    "el",
                    k.call("h_create", v("doc"), *s(v("tag")), k.call("opt_bytes_none")),
                ),
                k.if_(
                    k.gt(e.fld(v("cls"), "len"), e.n(0)),
                    k.call("h_class", v("el"), *s(v("cls"))),
                ),
                k.call("h_append", v("parent"), v("el")),
                e.ret(k.m(v("el"), "move", e.tup())),
            )
        ),
    )

    def el(parent, tag, cls):
        return k.call("el", parent, ts(tag), ts(cls))

    dep(
        "text",
        ["el", "s"],
        ["node_ref", "str_t"],
        "t_void",
        k.call("h_text", v("el"), k.call("opt_bytes_some", e.tup(*s(v("s"))))),
    )
    dep(
        "attr",
        ["el", "name", "value"],
        ["el_ref", "str_t", "str_t"],
        "t_void",
        k.call("h_set_attr", v("el"), *s(v("name")), *s(v("value"))),
    )

    def read_string(h, into):
        """Appends the JS string handle `h` (owned) to the byte vec `into` (the hooks' u32 byte count is wasm32's
        `usize`)."""
        return [
            e.let("n", k.call("h_string_len", v(h))),
            e.let("at", k.num(e.fld(v(into), "len"), "t_usize")),
            k.for_("i", k.num(0, "t_usize"), v("n"), "grow", k.m(v(into), "push", e.n(0))),
            k.call(
                "h_string_copy",
                v(h),
                k.add(e.mb.field(v(into), k.lo("vec_data_key")), v("at")),
                v("n"),
            ),
        ]

    # a number attribute: the shortest text of the double (text-llvm.atz)
    dep(
        "attr_num",
        ["el", "name", "x"],
        ["el_ref", "str_t", "t_f64"],
        "t_void",
        e.seq(
            e.let("b", k.call("bytes_new", e.tup())),
            e.let("t", k.lib("textlib", "f64_text", k.mut(v("b"), "bytes"), v("x"))),
            k.call("h_set_attr", v("el"), *s(v("name")), *s(v("t"))),
        ),
    )
    dep(
        "hide",
        ["el", "hidden"],
        ["el_ref", "t_bool"],
        "t_void",
        k.if_else(
            v("hidden"),
            k.call("h_set_attr", v("el"), *t("t_hidden"), *t("t_hidden")),
            k.call("h_del_attr", v("el"), *t("t_hidden")),
        ),
    )
    dep(
        "class",
        ["el", "cls"],
        ["el_ref", "str_t"],
        "t_void",
        k.call("h_class", v("el"), *s(v("cls"))),
    )
    dep("remove", ["el"], ["el_ref"], "t_void", k.call("h_remove", v("el")))
    # Another owned handle of an element (a JS object is shared by its handles: each is released on its own): the
    # element's cast to its own interface.
    dep("dup", ["el"], ["el_ref"], "el_t", cast_ret(k.call("h_as_el", v("el"))))
    dep(
        "append",
        ["parent", "el"],
        ["node_ref", "node_ref"],
        "t_void",
        k.call("h_append", v("parent"), v("el")),
    )
    dep(
        "insert_before",
        ["parent", "el", "ref"],
        ["node_ref", "node_ref", "node_ref"],
        "t_void",
        k.call("h_insert_before", v("parent"), v("el"), k.call("node_some", v("ref"))),
    )

    def fplace():
        """The global cell's place: the option of the owned frame state."""
        return e.fld(e.mb.as_(k.gptr("ui_frame"), k.lo("fcell_raw")), "fs")

    def with_fstate(*body):
        """A statement running `body` with the frame state borrowed mutably as `fs` when there is one."""
        return e.match_of(fplace(), "fs", None, p("some", e.seq(*body)), p("none", e.seq()))

    def win():
        return e.call(e.lower(e.fld(e.v("webidl"), "global")), e.tup())

    dep(
        "frame_set",
        ["cb"],
        ["frame_cb_t"],
        "t_void",
        e.seq(
            # the JS function calls the handler closure by its pointer and owns it; the frame state owns the function
            # until `frame_clear`
            e.let("fn", k.call("h_frame_cb", k.lib("closure", "callback_of", k.m(v("cb"), "move", e.tup())))),
            e.let(
                "fs",
                k.call(
                    "fstate_make",
                    e.rec(
                        p("fn", k.m(v("fn"), "move", e.tup())),
                        p("pending", k.call("opt_i32_none")),
                    ),
                ),
            ),
            k.set(fplace(), k.call("fstate_opt_some", k.m(v("fs"), "move", e.tup()))),
        ),
    )
    dep(
        "frame_clear",
        [],
        [],
        "t_void",
        e.seq(
            with_fstate(
                e.match_of(
                    e.fld(v("fs"), "pending"),
                    "__p",
                    None,
                    p(
                        "some",
                        e.seq(
                            e.let("win", win()),
                            k.call("h_caf", v("win"), k.m(v("__p"), "wrap", k.lo("t_u32"))),
                        ),
                    ),
                    p("none", e.seq()),
                ),
            ),
            # the state drops with the value the cell held: its function and handler are released
            k.set(fplace(), k.call("fstate_opt_none")),
        ),
    )
    dep(
        "frame_begin",
        [],
        [],
        "t_void",
        with_fstate(k.set(e.fld(v("fs"), "pending"), k.call("opt_i32_none"))),
    )
    dep(
        "invalidate",
        [],
        [],
        "t_void",
        with_fstate(
            e.match_of(
                e.fld(v("fs"), "pending"),
                "__p",
                None,
                p(
                    "none",
                    e.seq(
                        e.let("win", win()),
                        k.set(
                            e.fld(v("fs"), "pending"),
                            k.call(
                                "opt_i32_some",
                                k.m(
                                    k.call("h_raf", v("win"), e.fld(v("fs"), "fn")),
                                    "wrap",
                                    k.lo("t_i32"),
                                ),
                            ),
                        ),
                    ),
                ),
                p("some", e.seq()),
            )
        ),
    )
    # A listener's wrapper closure per handler callable: the handler (owned by the wrapper) with the owned event, then
    # a frame request.
    for cb in sorted(set(LISTEN_EVENTS.values())):
        x.append(
            e.let(
                cb + "_wrap_make",
                e.fld(
                    e.call(
                        e.fld(e.v("closure"), "new"),
                        e.rec(
                            p("callable", e.v(cb + "_t")),
                            p("capture", e.rec(p("cb", e.v(cb + "_t")))),
                            p(
                                "body",
                                e.stage(
                                    e.seq(
                                        k.m(
                                            e.fld(e.v("self"), "cb"),
                                            "call",
                                            k.m(e.v("arg"), "move", e.tup()),
                                        ),
                                        k.call("invalidate"),
                                    )
                                ),
                            ),
                        ),
                    ),
                    "make",
                ),
            )
        )

    def listen(ev, cb):
        """`listen_<ev>(target, cb)`: listens for the event `ev` with the handler `cb` (the callable `cb`, of the
        event's interface)."""
        dep(
            "listen_" + ev,
            ["target", "cb"],
            ["target_ref", cb + "_t"],
            "listener_t",
            e.seq(
                e.let("ev", ts("e_" + ev)),
                # the JS function calls the wrapper (the handler, then a frame request) by its pointer and owns it (the
                # wrapper owns the handler); the listener owns the function while listening
                e.let(
                    "wrap",
                    e.call(k.lo(cb + "_wrap_make"), e.rec(p("cb", k.m(v("cb"), "move", e.tup())))),
                ),
                e.let(
                    "fn",
                    k.call("h_listener_" + ev, k.lib("closure", "callback_of", k.m(v("wrap"), "move", e.tup()))),
                ),
                k.call(
                    "h_listen",
                    v("target"),
                    *s(v("ev")),
                    k.call("any_some", v("fn")),
                    k.call("any_none"),
                ),
                # the record keeps the event's name for the removal
                e.let("evb", k.call("bytes_new", e.tup())),
                k.m(v("evb"), "extend", v("ev")),
                # The listener keeps a handle of its own to the target (the target's cast to its own interface): its
                # removal does not depend on who else still holds the element.
                e.match_of(
                    k.call("h_as_target", v("target")),
                    "tdup",
                    None,
                    p(
                        "some",
                        k.ret(
                            k.call(
                                "lrec_new",
                                e.rec(
                                    p("target", k.m(v("tdup"), "move", e.tup())),
                                    p("ev", k.m(v("evb"), "move", e.tup())),
                                    p("fn", k.m(v("fn"), "move", e.tup())),
                                ),
                            )
                        ),
                    ),
                    p("none", component.trap(e)),
                ),
            ),
        )

    for ev, cb in LISTEN_EVENTS.items():
        listen(ev, cb)

    dep(
        "row",
        ["parent", "label"],
        ["node_ref", "str_t"],
        "el_t",
        e.seq(
            e.let("row", el(v("parent"), "t_div", "c_row")),
            e.let("lab", el(v("row"), "t_span", "c_label")),
            k.call("text", v("lab"), v("label")),
            e.ret(k.m(v("row"), "move", e.tup())),
        ),
    )
    dep(
        "input",
        ["parent", "kind"],
        ["node_ref", "str_t"],
        "input_t",
        e.seq(
            e.let("in0", el(v("parent"), "t_input", "c_input")),
            k.call("attr", v("in0"), ts("t_type"), v("kind")),
            cast_ret(k.call("h_as_input", v("in0"))),
        ),
    )

    def row(parent, label):
        """A labeled row in `parent`: binds `row`."""
        return [e.let("row", k.call("row", parent, label))]

    def input_(kind):
        """An input of type `kind` in the row (binds `in`, an owned `HTMLInputElement`)."""
        return [e.let("in", k.call("input", v("row"), ts(kind)))]

    dep(
        "input_range",
        ["parent", "min", "max", "step", "value"],
        ["node_ref", "t_f64", "t_f64", "t_f64", "t_f64"],
        "input_t",
        e.seq(
            e.let("in", k.call("input", v("parent"), ts("t_range"))),
            k.call("attr_num", v("in"), ts("t_min"), v("min")),
            k.call("attr_num", v("in"), ts("t_max"), v("max")),
            k.call("attr_num", v("in"), ts("t_step"), v("step")),
            k.call("h_set_value_num", v("in"), v("value")),
            e.ret(k.m(v("in"), "move", e.tup())),
        ),
    )
    dep(
        "input_check",
        ["parent", "checked"],
        ["node_ref", "t_bool"],
        "input_t",
        e.seq(
            e.let("in", k.call("input", v("parent"), ts("t_checkbox"))),
            k.call("h_set_checked", v("in"), v("checked")),
            e.ret(k.m(v("in"), "move", e.tup())),
        ),
    )

    dep(
        "input_text",
        ["parent"],
        ["node_ref"],
        "input_t",
        e.ret(k.call("input", v("parent"), ts("t_textfield"))),
    )
    dep(
        "select_el",
        ["parent", "label"],
        ["node_ref", "str_t"],
        "select_t",
        e.seq(
            *row(v("parent"), v("label")),
            e.let("sel", el(v("row"), "t_select", "c_input")),
            cast_ret(k.call("h_as_select", v("sel"))),
        ),
    )

    dep(
        "button",
        ["parent", "label", "cb"],
        ["node_ref", "str_t", "ev_cb_t"],
        "button_t",
        e.seq(
            e.let("b", el(v("parent"), "t_button", "c_button")),
            k.call("text", v("b"), v("label")),
            e.let(
                "l",
                k.call("listen_click", v("b"), k.m(v("cb"), "move", e.tup())),
            ),
            e.ret(
                k.call(
                    "button_new",
                    e.rec(
                        p("el", k.m(v("b"), "move", e.tup())),
                        p("listener", k.m(v("l"), "move", e.tup())),
                    ),
                )
            ),
        ),
    )
    dep(
        "range",
        ["parent", "label", "min", "max", "step", "value", "cb"],
        ["node_ref", "str_t", "t_f64", "t_f64", "t_f64", "t_f64", "ev_cb_t"],
        "inputw_t",
        e.seq(
            *row(v("parent"), v("label")),
            e.let(
                "in",
                k.call("input_range", v("row"), v("min"), v("max"), v("step"), v("value")),
            ),
            e.let(
                "l",
                k.call("listen_input", v("in"), k.m(v("cb"), "move", e.tup())),
            ),
            e.ret(
                k.call(
                    "inputw_new",
                    e.rec(
                        p("el", k.m(v("in"), "move", e.tup())),
                        p("listener", k.m(v("l"), "move", e.tup())),
                    ),
                )
            ),
        ),
    )
    dep(
        "select",
        ["parent", "label", "cb"],
        ["node_ref", "str_t", "ev_cb_t"],
        "selectw_t",
        e.seq(
            e.let("sel", k.call("select_el", v("parent"), v("label"))),
            e.let(
                "l",
                k.call("listen_change", v("sel"), k.m(v("cb"), "move", e.tup())),
            ),
            e.ret(
                k.call(
                    "selectw_new",
                    e.rec(
                        p("el", k.m(v("sel"), "move", e.tup())),
                        p("listener", k.m(v("l"), "move", e.tup())),
                    ),
                )
            ),
        ),
    )
    dep(
        "option",
        ["sel", "s"],
        ["select_ref", "str_t"],
        "t_void",
        e.seq(
            e.let("o", k.call("el", v("sel"), ts("t_option"), k.sconst("t_empty"))),
            k.call("text", v("o"), v("s")),
        ),
    )
    dep(
        "check",
        ["parent", "label", "checked", "cb"],
        ["node_ref", "str_t", "t_bool", "ev_cb_t"],
        "inputw_t",
        e.seq(
            *row(v("parent"), v("label")),
            e.let("in", k.call("input_check", v("row"), v("checked"))),
            e.let(
                "l",
                k.call("listen_change", v("in"), k.m(v("cb"), "move", e.tup())),
            ),
            e.ret(
                k.call(
                    "inputw_new",
                    e.rec(
                        p("el", k.m(v("in"), "move", e.tup())),
                        p("listener", k.m(v("l"), "move", e.tup())),
                    ),
                )
            ),
        ),
    )
    dep(
        "textbox",
        ["parent", "label", "cb"],
        ["node_ref", "str_t", "ev_cb_t"],
        "inputw_t",
        e.seq(
            *row(v("parent"), v("label")),
            e.let("in", k.call("input_text", v("row"))),
            e.let(
                "l",
                k.call("listen_change", v("in"), k.m(v("cb"), "move", e.tup())),
            ),
            e.ret(
                k.call(
                    "inputw_new",
                    e.rec(
                        p("el", k.m(v("in"), "move", e.tup())),
                        p("listener", k.m(v("l"), "move", e.tup())),
                    ),
                )
            ),
        ),
    )
    dep(
        "color",
        ["parent", "label", "cb"],
        ["node_ref", "str_t", "ev_cb_t"],
        "inputw_t",
        e.seq(
            *row(v("parent"), v("label")),
            *input_("t_color"),
            e.let(
                "l",
                k.call("listen_input", v("in"), k.m(v("cb"), "move", e.tup())),
            ),
            e.ret(
                k.call(
                    "inputw_new",
                    e.rec(
                        p("el", k.m(v("in"), "move", e.tup())),
                        p("listener", k.m(v("l"), "move", e.tup())),
                    ),
                )
            ),
        ),
    )
    dep("value", ["el"], ["input_ref"], "t_f64", e.ret(k.call("h_value_num", v("el"))))
    dep(
        "set_value",
        ["el", "x"],
        ["input_ref", "t_f64"],
        "t_void",
        k.call("h_set_value_num", v("el"), v("x")),
    )
    dep(
        "selected",
        ["el"],
        ["select_ref"],
        "t_i32",
        e.ret(k.call("h_selected", v("el"))),
    )
    dep(
        "set_selected",
        ["el", "i"],
        ["select_ref", "t_i32"],
        "t_void",
        k.call("h_set_selected", v("el"), v("i")),
    )
    dep("checked", ["el"], ["input_ref"], "t_bool", e.ret(k.call("h_checked", v("el"))))
    dep(
        "set_checked",
        ["el", "on"],
        ["input_ref", "t_bool"],
        "t_void",
        k.call("h_set_checked", v("el"), v("on")),
    )
    dep(
        "textbox_get",
        ["el"],
        ["input_ref"],
        "bytes_t",
        e.seq(
            e.let("buf", k.call("bytes_new", e.tup())),
            e.let("h", k.call("h_value_str", v("el"))),
            *read_string("h", "buf"),
            e.ret(k.m(v("buf"), "move", e.tup())),
        ),
    )
    dep(
        "textbox_set",
        ["el", "s"],
        ["input_ref", "str_t"],
        "t_void",
        k.call("h_set_value_str", v("el"), *s(v("s"))),
    )
    # a keyboard event's key name (`Delete`, `a`, ...)
    dep(
        "key",
        ["ev"],
        ["key_ref"],
        "bytes_t",
        e.seq(
            e.let("buf", k.call("bytes_new", e.tup())),
            e.let("h", k.call("h_key", v("ev"))),
            *read_string("h", "buf"),
            k.ret(k.m(v("buf"), "move", e.tup())),
        ),
    )

    def hexval(c):
        """A hexadecimal digit's value (an ASCII code: '0'-'9', 'a'-'f')."""
        return k.if_else(k.le(c, e.n(57)), k.sub(c, e.n(48)), k.sub(c, e.n(87)))

    def hexat(buf, i):
        return hexval(e.mb.as_(k.m(buf, "at", e.n(i)), k.lo("t_i32")))

    dep(
        "color_get",
        ["el"],
        ["input_ref"],
        "rgb_t",
        e.seq(
            e.let("buf", k.call("textbox_get", v("el"))),
            # a color input's value is always `#rrggbb` (the DOM's contract: anything else is a malformed page)
            k.if_(k.ne(e.fld(v("buf"), "len"), e.n(7)), component.trap(e)),
            e.ret(
                e.mb.as_(
                    e.tup(
                        *[
                            k.div(
                                k.to_f64(
                                    k.add(
                                        k.mul(hexat(v("buf"), 1 + 2 * i), e.n(16)),
                                        hexat(v("buf"), 2 + 2 * i),
                                    )
                                ),
                                e.n(255),
                            )
                            for i in range(3)
                        ]
                    ),
                    k.lo("rgb_t"),
                )
            ),
        ),
    )

    def hexdigit(n):
        return e.mb.as_(k.at(k.cstr("t_hexdigits"), n), k.lo("t_u8"))

    # A byte as two lowercase hex digits appended to a byte buffer.
    dep(
        "hex_byte",
        ["buf", "b"],
        ["bytes_mut", "t_i32"],
        "t_void",
        e.seq(
            k.m(v("buf"), "push", hexdigit(k.shr(v("b"), e.n(4)))),
            k.m(v("buf"), "push", hexdigit(k.and_(v("b"), e.n(15)))),
        ),
    )

    dep(
        "color_set",
        ["el", "rgb"],
        ["input_ref", "rgb_t"],
        "t_void",
        e.seq(
            e.let("buf", k.call("bytes_new", e.tup())),
            k.m(v("buf"), "push", e.mb.as_(e.n(35), k.lo("t_u8"))),
            *[
                stmt
                for i in range(3)
                for stmt in [
                    e.let(
                        "b%d" % i,
                        k.trunc(
                            k.fmin(
                                k.fmax(
                                    k.floor(
                                        k.add(
                                            k.mul(e.mb.field(v("rgb"), e.n(i)), e.n(255)),
                                            e.n(0.5),
                                        )
                                    ),
                                    k.f64(0),
                                ),
                                k.f64(255),
                            )
                        ),
                    ),
                    k.call("hex_byte", v("buf"), v("b%d" % i)),
                ]
            ],
            k.call("textbox_set", v("el"), k.bytes_str(v("buf"))),
        ),
    )
    dep("prevent", ["ev"], ["event_ref"], "t_void", k.call("h_prevent", v("ev")))
    dep("stop", ["ev"], ["event_ref"], "t_void", k.call("h_stop", v("ev")))
    dep(
        "now",
        [],
        [],
        "t_f64",
        e.seq(
            e.let("win", e.call(e.lower(e.fld(e.v("webidl"), "global")), e.tup())),
            e.let("perf", k.call("h_performance", v("win"))),
            e.ret(k.call("h_now", v("perf"))),
        ),
    )
    return library(e, x, TYPE_EXPORTS, EXPORTS)
