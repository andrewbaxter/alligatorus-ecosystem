"""editor-spline.atz: editing the smoothed strokes' splines (llvm target; dependencies over vector-spline.atz, typed
with the ecosystem's libraries).

The layer shows each stroke's spline: its edit when it has one, else the smoothing layer's fit (editor-smooth.atz).
An edit is an entry of the document's section the layer registers (id: the stroke's): `{"a": amount, "n": [[x, y,
hix, hiy, hox, hoy, t, geom, i0..i(n-1), c0..c(n-1)], ...]}` for `n` channels, the nodes (vector-spline.atz's node
fields) and the smoothing
amount the edit was based on: when the stroke's amount changes the fit changes, and `ed_stale` removes such edits
(and edits of strokes that are gone) in the same change.

The editor gives the channels to edit as a vec (`chds_t`, `chds_new`) of channel
descriptors (`chd_t`; `ed_chd(kind, slot, scale, name)` makes one, owned): `kind` (`chk_t`: `radius`, a circle
around the node; `angle`, in degrees: a line from it; `point`, a 2D value: a handle, in the slots `slot` and
`slot` + 1), the channel `slot`, `scale` (mm per unit), and the name (a constant `str`).

The layer is two owned records. Its state (`ed_t`: component.shared_record, a record in a cell shared by reference
count; `ed_sref` a borrow of an owner, which the exported `ed_*` take, each holding the state's guard for the call;
another module borrows an edit record through `ed.effs` under the state's reader, `ed_rguard`, as `ed_ref`,
`eff_ref`; the editor's callable is shared apart, called by a control's closure with the state released) holds the
store share, the section, the descriptors, the edits, the selection and drag state, the status label and the
controls' elements (`geom_sel`, `interp_sel`: the geometry and interpolation selects the handlers read). The component
(`edc_t`, what `ed_new(st, key, chans, parent, sm, changed)` makes with its controls in `parent` and yields) holds
the controls and one owner of the state (`state`); each control's closure owns another share of the state and a
share of the smoothing layer's state `sm`, so neither holds a bare pointer, and the component's drop removes the
controls before the state's last owner goes. The controls: the selected node's segment geometry, the active
channel's interpolation over it, and removing the stroke's edit; each writes the document and then calls the
editor's callable `changed` (editor-ui.atz `ev_cb`, owned) with the event (when nothing was selected the event is
released without a call).

Pointer (`ed_pointer(ed, sm, cv, ptr)`, `ptr` a `pointer_t`, its `kind` a `pkind`; true when an edit is finished:
the editor commits): pressing a node selects it and drags it; pressing the selected node's active channel handle drags
the
channel; pressing a handle of a Bézier segment of the selected node drags the handle; clicking the selected node
again makes the next channel active (the others fade). `ed_insert(ed, sm, cv, ptr)` (a double click) adds a node
where the curve is; `ed_key(ed, sm, ev)` removes the selected node on Delete or Backspace. Along the selected stroke,
the active channel is drawn every 4 mm, faded.

`ed_sync(ed, sm)` follows the document and the fits. The splines for later layers, in stroke id order: `ed_count(ed)`,
`ed_id(ed, i)` (a `usize` count and position), `ed_extent(ed)` (their extent), `ed_version(ed)` (changes whenever any
does). `ed_draw(ed, cv, alpha)`."""

from ..collections import closure as closure_lib
from ..eco_mb import entry
from .component import (
    white,
    constant,
    enum,
    imports,
    record,
    trap,
    use,
    vec,
    with_entry,
)
from .editor_json import expect, read_array, read_object, written
from . import (
    component,
    editor_canvas,
    editor_json,
    editor_mem,
    editor_smooth,
    editor_state,
    editor_types,
    editor_ui,
    vector_spline,
)
from ..numeric import math_llvm
from ..llvm.kit import library
from .vector_spline import (
    draw_segs,
    NODE_COLUMNS,
    channel_at,
    interp_at,
    node_at,
    sample_channel_at,
)

FILE = "editor-spline.atz"
HIT_PX = 8.0
GLYPH_SPACING = 4.0

# What a drag moves (the enumeration `dragkind`; a drag is `dragging_t`, an option in the state: none between drags)
# and a channel descriptor's kinds (`chk`: a radius, an angle, a 2D value).
DRAG_KINDS = ["node", "channel", "handle_in", "handle_out"]
DRAGGING_FIELDS = [
    ("kind", "dragkind_t"),
    ("down_x", "t_f64"),
    ("down_y", "t_f64"),
    ("moved", "t_bool"),
    ("again", "t_bool"),
]
KINDS = ["radius", "angle", "point"]
GEOMS = ["Line", "Catmull-Rom", "Bézier", "B-spline", "Natural", "Hobby"]
INTERPS = ["Step", "Linear", "Smooth", "Catmull-Rom"]

TEXTS = {
    "t_delete": "Delete",
    "t_backspace": "Backspace",
    "t_div": "div",
    "c_status": "ed_status",
    "t_geom": "Segment",
    "t_interp": "Interpolation",
    "t_reset": "Remove this stroke's edits",
    "k_a": "a",
    "k_n": "n",
    **{"g%d" % i: name for i, name in enumerate(GEOMS)},
    **{"i%d" % i: name for i, name in enumerate(INTERPS)},
}

HOOKS = [
    ("h_dup", "intrinsic", "", "handle_dup"),
]
HANDLES = []
UI_TYPES = [
    "node_raw",
    "node_ref",
    "listener_t",
    "el_t",
    "key_ref",
    "select_raw",
    "select_ref",
    "select_t",
    "ev_cb_t",
    "button_t",
]
SPLINE_TYPES = [pre + "_" + f for pre in ["spline", "segs", "samples"] for f in ["t", "ref", "mut"]] + [
    "pt_t",
    "near_t",
]
# The fixed node values of an edit's JSON, in order: the columns, the geometry; the interpolations and the channel
# values (the spline's channel count of each) follow.
NODE_FIXED = [("col", c) for c in NODE_COLUMNS] + [("geom", None)]

TYPE_EXPORTS = (
    ["ed_t", "ed_sref", "ed_ref", "ed_rguard", "edc_t", "eff_ref", "chk_t"]
    + ["chk_" + kind for kind in KINDS]
    + ["chds_" + f for f in ["t", "new", "ref", "mut"]]
)
EXPORTS = [
    "ed_chd",
    "ed_new",
    "ed_sync",
    "ed_stale",
    "ed_pointer",
    "ed_insert",
    "ed_key",
    "ed_count",
    "ed_id",
    "ed_extent",
    "ed_version",
    "ed_draw",
]


def module(builder):
    k = component.StateKit(builder, "ed", [n for n in EXPORTS if n not in ("ed_chd", "ed_new")])
    x = []
    k.bind(x)
    x.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    imports(
        builder,
        x,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("idmap", "idmap-llvm.atz"),
        ("enum", "enum-llvm.atz"),
        ("option", "option-llvm.atz"),
        ("types", editor_types.FILE),
        ("state", editor_state.FILE),
        ("ui", editor_ui.FILE),
        ("canvas", editor_canvas.FILE),
        ("smooth", editor_smooth.FILE),
        ("spline", vector_spline.FILE),
        ("webidl", "webidl-llvm.atz"),
        ("json", editor_json.FILE),
        ("math", math_llvm.FILE),
        ("closure", closure_lib.FILE),
        ("shared", "shared-llvm.atz"),
        ("cell", "cell-llvm.atz"),
        ("mem", editor_mem.FILE),
    )
    use(builder, x, "types", editor_types.EXPORTS)
    # the selection: a stroke id and a node index, none when nothing is selected
    x.append(
        builder.let(
            "sel_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("stroke", builder.use("t_i32")), entry("node", builder.use("t_usize"))),
            ),
        )
    )
    x.append(builder.let("sel_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("sel_t"))))
    for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(builder.let("sel_opt_" + f, builder.field(builder.use("sel_opt_r"), g)))
    use(builder, x, "ui", UI_TYPES)
    use(
        builder,
        x,
        "canvas",
        [
            "cv_sref",
            "rect_t",
            "rect_opt_t",
            "rect_opt_some",
            "rect_opt_none",
        ],
    )
    use(builder, x, "smooth", ["sm_t", "sm_sref", "sm_clone", "sm_ref", "sm_rguard", "fit_ref"])
    use(builder, x, "state", ["st_t", "st_sref", "sec_t"])
    use(builder, x, "spline", SPLINE_TYPES)
    enum(builder, x, "chk", KINDS)
    enum(builder, x, "dragkind", DRAG_KINDS)
    # a drag under way: what it moves, where it started, whether it moved past the tolerance, and whether it began on
    # the already selected node (a click there cycles the channel)
    x.append(
        builder.let(
            "dragging_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(f, builder.use(t)) for f, t in DRAGGING_FIELDS]),
            ),
        )
    )
    x.append(
        builder.let("drag_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("dragging_t")))
    )
    for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(builder.let("drag_opt_" + f, builder.field(builder.use("drag_opt_r"), g)))
    for pre, iface in HANDLES:
        x.append(
            builder.let("h_" + pre, builder.call(builder.field(builder.use("webidl"), "handle"), builder.string(iface)))
        )
        for f in ["raw", "ref"]:
            x.append(builder.let(pre + "_" + f, builder.field(builder.use("h_" + pre), f)))
    record(
        builder,
        x,
        "chd",
        [("kind", "chk_t"), ("slot", "t_usize"), ("scale", "t_f64"), ("name", "str_t")],
    )
    record(
        builder,
        x,
        "eff",
        [
            ("id", "t_i32"),
            ("fit_stamp", "opt_i32_t"),
            ("own", "t_bool"),
            ("sp", "spline_t"),
            ("segs", "segs_t"),
        ],
    )
    vec(builder, x, "chds", "chd_t")
    vec(builder, x, "effs", "eff_t", lib="idmap")
    # the controls' elements (the state's: what the handlers read)
    component.shared_record(
        builder,
        x,
        "ed",
        [
            ("st", "st_t"),
            ("sec", "sec_t"),
            ("chans", "chds_t"),
            ("effs", "effs_t"),
            ("smp", "samples_t"),
            ("sel", "sel_opt_t"),
            ("active", "t_usize"),
            ("drag", "drag_opt_t"),
            ("label", "el_t"),
            ("geom_sel", "select_t"),
            ("interp_sel", "select_t"),
            ("version", "t_i32"),
        ],
    )
    # the editor's callable, shared apart from the state: a control's closure calls it with the state released
    # (the editor then reads the layer again)
    component.shared_cell(builder, x, "chg", "ev_cb_t")
    # the component: the controls (dropped first, in order: the geometry and interpolation selects, the reset
    # button), the state's owner and the editor's callable
    record(
        builder,
        x,
        "edc",
        [
            ("geom_l", "listener_t"),
            ("interp_l", "listener_t"),
            ("reset", "button_t"),
            ("state", "ed_t"),
            ("chg", "chg_t"),
        ],
    )
    # the controls as `ed_new` makes them under the state's writer
    x.append(
        builder.let(
            "edctl_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    entry("geom_l", builder.use("listener_t")),
                    entry("interp_l", builder.use("listener_t")),
                    entry("reset", builder.use("button_t")),
                ),
            ),
        )
    )
    for bind, kind, iface, member in HOOKS:
        x.append(
            builder.let(
                bind,
                builder.call(
                    builder.field(builder.use("webidl"), kind),
                    builder.record(entry("iface", builder.string(iface)), entry("member", builder.string(member))),
                ),
            )
        )
    for name, text in TEXTS.items():
        k.text(x, name, text)
    v = builder.use
    f = k.f64

    def lib(name):
        return lambda fn, *args: k.lib(name, fn, *args)

    J, S, U, C, SM, SP, T, M = (lib(n) for n in ["json", "state", "ui", "canvas", "smooth", "spline", "types", "math"])

    def ts(name):
        return k.sconst(name)

    def down(pre, val):
        return builder.module_builder.as_(val, k.lo(pre + "_ref"))

    def ed(name):
        return builder.field(v("ed"), name)

    def setv(name, val):
        return builder.module_builder.set(v(name), val)

    def at(vec_, name, i):
        """The place of the field `name` of element `i` of the vec `vec_` (samples)."""
        return builder.field(k.m(vec_, "at", i), name)

    def nat(sp, name, i):
        """The place of the field `name` of node `i` of the spline `sp`."""
        return builder.field(node_at(k, builder, sp, i), name)

    def nch(sp):
        return builder.field(sp, "nch")

    def chan(sp, i, c):
        return channel_at(k, builder, sp, i, c)

    def chani(sp, i, c):
        return interp_at(k, builder, sp, i, c)

    def count(vec_):
        return builder.field(vec_, "len")

    def chd_at(i):
        """Statements binding `ch` to a shared borrow of the channel descriptor `i`."""
        return [builder.let("ch", k.ref(k.m(ed("chans"), "at", i), "chd"))]

    def with_eff(id_, kind, *body_):
        """A statement running `body_` with `ea` a borrow (`kind`: ref or mut) of the edit record of stroke `id_`
        (one the order lists is in the map: a missing one traps)."""
        return with_entry(builder, k, ed("effs"), id_, "ea", kind, "eff", *body_)

    def with_sp(id_, kind, *body_):
        """`with_eff`, with `sp` a borrow of the same kind of the edit's spline too."""
        return with_eff(
            id_,
            kind,
            builder.let("sp", getattr(k, kind)(builder.field(v("ea"), "sp"), "spline")),
            *body_,
        )

    def cd(name):
        return builder.field(v("ch"), name)

    def dk(name):
        """The drag kind constant `name`."""
        return constant(builder, k, "dragkind", name)

    def drag_start(kind, again):
        """Statement: the drag of `kind` begins at the event's world position (`wx`, `wy`)."""
        return k.set(
            ed("drag"),
            k.call(
                "drag_opt_some",
                k.make(
                    "dragging_t",
                    kind=dk(kind),
                    down_x=v("wx"),
                    down_y=v("wy"),
                    moved=k.b(False),
                    again=again,
                ),
            ),
        )

    def kc(name):
        """The channel kind constant `name`."""
        return constant(builder, k, "chk", name)

    def bezier():
        """The Bézier geometry constant (vector-spline's enumeration, lowered from the import where used)."""
        return builder.call(
            builder.lower(
                builder.call_method(
                    builder.field(builder.field(builder.use("spline"), "geom"), "make"), "get", builder.string("bezier")
                )
            ),
            builder.tuple(),
        )

    k.dep(
        x,
        "ed_chd",
        ["kind", "slot", "scale", "name"],
        ["chk_t", "t_usize", "t_f64", "str_t"],
        "chd_t",
        builder.return_(
            k.call(
                "chd_make",
                builder.record(
                    entry("kind", v("kind")),
                    entry("slot", v("slot")),
                    entry("scale", v("scale")),
                    entry("name", v("name")),
                ),
            )
        ),
    )
    k.dep(
        x,
        "ed_has",
        ["ed", "id"],
        ["ed_ref", "t_i32"],
        "t_bool",
        builder.return_(
            builder.match_of(
                k.m(ed("effs"), "index_of", v("id")),
                "_",
                None,
                entry("some", k.b(True)),
                entry("none", k.b(False)),
            )
        ),
    )
    # The strokes with splines, in id order.
    k.dep(
        x,
        "ed_count",
        ["ed"],
        ["ed_ref"],
        "t_usize",
        builder.return_(k.val(builder.field(ed("effs"), "len"), "t_usize")),
    )
    k.dep(
        x,
        "ed_id",
        ["ed", "i"],
        ["ed_ref", "t_usize"],
        "t_i32",
        builder.return_(k.m(ed("effs"), "id_at", v("i"))),
    )
    # The extent of what a component draws: an accumulating rectangle, none until a point joins it.
    k.dep(
        x,
        "ed_extent",
        ["ed"],
        ["ed_ref"],
        "rect_opt_t",
        builder.sequence(
            builder.let("x0", k.f64(1e300)),
            builder.let("y0", k.f64(1e300)),
            builder.let("x1", k.f64(-1e300)),
            builder.let("y1", k.f64(-1e300)),
            builder.let("any", k.b(False)),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                k.call("ed_count", v("ed")),
                "strokes",
                with_sp(
                    k.call("ed_id", v("ed"), v("i")),
                    "ref",
                    k.for_(
                        "n",
                        k.num(0, "t_usize"),
                        SP("sp_count", v("sp")),
                        "nodes",
                        builder.module_builder.set(v("any"), k.b(True)),
                        builder.module_builder.set(v("x0"), k.fmin(v("x0"), nat(v("sp"), "x", v("n")))),
                        builder.module_builder.set(v("x1"), k.fmax(v("x1"), nat(v("sp"), "x", v("n")))),
                        builder.module_builder.set(v("y0"), k.fmin(v("y0"), nat(v("sp"), "y", v("n")))),
                        builder.module_builder.set(v("y1"), k.fmax(v("y1"), nat(v("sp"), "y", v("n")))),
                    ),
                ),
            ),
            builder.return_(
                k.if_else(
                    v("any"),
                    k.call(
                        "rect_opt_some",
                        k.make("rect_t", x0=v("x0"), y0=v("y0"), x1=v("x1"), y1=v("y1")),
                    ),
                    k.call("rect_opt_none", builder.tuple()),
                )
            ),
        ),
    )

    def node_value(sp, i, what, c):
        """The place of a fixed node value: a column or the geometry."""
        return nat(sp, c if what == "col" else "geom", i)

    # The edit of stroke `id` (section `sec` of the store `st`) read into `sp` (1), or 0 when it has none.
    k.dep(
        x,
        "ed_read",
        ["st", "sec", "id", "sp"],
        ["st_sref", "sec_t", "t_i32", "spline_mut"],
        "t_bool",
        builder.match_of(
            S("st_get", v("st"), v("sec"), v("id")),
            "text",
            None,
            entry(
                "some",
                builder.sequence(
                    SP("sp_clear", v("sp")),
                    builder.let("p", J("jp_new", v("text"))),
                    *read_object(
                        k,
                        builder,
                        J,
                        v("p"),
                        [
                            (
                                ts("k_n"),
                                read_array(
                                    k,
                                    builder,
                                    v("p"),
                                    "nodes",
                                    "array_begin",
                                    # a node: the fixed values, the interpolations, the channel values
                                    builder.let("i", SP("sp_push", v("sp"))),
                                    *[
                                        (
                                            expect(
                                                k,
                                                builder,
                                                v("p"),
                                                "string",
                                                k.set(
                                                    node_value(v("sp"), v("i"), what, c),
                                                    SP("sp_geom_of_name", v("ev")),
                                                ),
                                            )
                                            if what == "geom"
                                            else expect(
                                                k,
                                                builder,
                                                v("p"),
                                                "number",
                                                k.set(
                                                    node_value(v("sp"), v("i"), what, c),
                                                    J("jr_num", v("ev")),
                                                ),
                                            )
                                        )
                                        for what, c in NODE_FIXED
                                    ],
                                    k.for_(
                                        "c",
                                        k.num(0, "t_usize"),
                                        nch(v("sp")),
                                        "interps",
                                        expect(
                                            k,
                                            builder,
                                            v("p"),
                                            "string",
                                            k.set(
                                                chani(v("sp"), v("i"), v("c")),
                                                SP("sp_interp_of_name", v("ev")),
                                            ),
                                        ),
                                    ),
                                    k.for_(
                                        "c",
                                        k.num(0, "t_usize"),
                                        nch(v("sp")),
                                        "values",
                                        expect(
                                            k,
                                            builder,
                                            v("p"),
                                            "number",
                                            k.set(
                                                chan(v("sp"), v("i"), v("c")),
                                                J("jr_num", v("ev")),
                                            ),
                                        ),
                                    ),
                                    expect(k, builder, v("p"), "array_end"),
                                ),
                            )
                        ],
                    ),
                    k.ret(k.b(True)),
                ),
            ),
            entry("none", k.ret(k.b(False))),
        ),
    )
    k.dep(
        x,
        "ed_write",
        ["ed", "sm", "id"],
        ["ed_mut", "sm_sref", "t_i32"],
        "t_void",
        with_sp(
            v("id"),
            "ref",
            builder.let("w", J("jw_new", k.call("bytes_new", builder.tuple()))),
            J("jw_object_begin", v("w")),
            J("jw_key", v("w"), ts("k_a")),
            J("jw_num", v("w"), SM("sm_amount", v("sm"), v("id"))),
            J("jw_key", v("w"), ts("k_n")),
            J("jw_array_begin", v("w")),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                SP("sp_count", v("sp")),
                "nodes",
                J("jw_array_begin", v("w")),
                *[
                    (
                        J(
                            "jw_string",
                            v("w"),
                            SP("sp_geom_name", node_value(v("sp"), v("i"), what, c)),
                        )
                        if what == "geom"
                        else J("jw_num", v("w"), node_value(v("sp"), v("i"), what, c))
                    )
                    for what, c in NODE_FIXED
                ],
                k.for_(
                    "c",
                    k.num(0, "t_usize"),
                    nch(v("sp")),
                    "interps",
                    J(
                        "jw_string",
                        v("w"),
                        SP("sp_interp_name", chani(v("sp"), v("i"), v("c"))),
                    ),
                ),
                k.for_(
                    "c",
                    k.num(0, "t_usize"),
                    nch(v("sp")),
                    "values",
                    J("jw_num", v("w"), chan(v("sp"), v("i"), v("c"))),
                ),
                J("jw_array_end", v("w")),
            ),
            J("jw_array_end", v("w")),
            J("jw_object_end", v("w")),
            S("st_put", ed("st"), ed("sec"), v("id"), written(builder, v("w"))),
        ),
    )

    def enum_at(opt):
        """The variant a select's index names (`opt`, an enumeration's `of_index`: the select's options are the
        variants, in order)."""
        return builder.match_of(opt, "__v", None, entry("some", v("__v")), entry("none", trap(builder)))

    def sel_widget(name):
        """A select control's element (a reference): the state's `<name>_sel`."""
        return builder.module_builder.as_(ed(name + "_sel"), k.lo("select_ref"))

    def with_sel(none, *body):
        """A statement running `body` with `stroke` and `node` the selection, `none` when there is none."""
        return builder.match_of(
            ed("sel"),
            "__sel",
            None,
            entry("none", none),
            entry(
                "some",
                builder.sequence(
                    builder.let("stroke", builder.field(v("__sel"), "stroke")),
                    builder.let("node", builder.field(v("__sel"), "node")),
                    *body,
                ),
            ),
        )

    def sel_set(stroke, node):
        return k.set(ed("sel"), k.call("sel_opt_some", k.make("sel_t", stroke=stroke, node=node)))

    def sel_clear():
        return k.set(ed("sel"), k.call("sel_opt_none"))

    k.dep(
        x,
        "ed_show",
        ["ed"],
        ["ed_ref"],
        "t_void",
        builder.sequence(
            *chd_at(ed("active")),
            U("text", ed("label"), cd("name")),
            with_sel(
                k.ret(),
                with_sp(
                    v("stroke"),
                    "ref",
                    U(
                        "set_selected",
                        sel_widget("geom"),
                        SP("sp_geom_index", nat(v("sp"), "geom", v("node"))),
                    ),
                    U(
                        "set_selected",
                        sel_widget("interp"),
                        SP("sp_interp_index", chani(v("sp"), v("node"), cd("slot"))),
                    ),
                ),
            ),
        ),
    )
    k.dep(
        x,
        "ed_sync",
        ["ed", "sm"],
        ["ed_mut", "sm_sref"],
        "t_void",
        builder.sequence(
            # edited strokes rebuild
            k.for_(
                "c",
                k.num(0, "t_usize"),
                S("st_changed_count", ed("st"), ed("sec")),
                "changed",
                builder.let("cid", S("st_changed_at", ed("st"), ed("sec"), v("c"))),
                k.if_(
                    k.call("ed_has", v("ed"), v("cid")),
                    with_eff(
                        v("cid"),
                        "mut",
                        k.set(builder.field(v("ea"), "fit_stamp"), k.call("opt_i32_none")),
                    ),
                ),
            ),
            S("st_changed_clear", ed("st"), ed("sec")),
            # strokes the smoothing layer no longer fits go (from the end: the positions shift)
            builder.sequence(
                builder.let("effs", k.mut(ed("effs"), "effs")),
                builder.let("i", k.num(builder.field(v("effs"), "len"), "t_usize")),
                k.loop(
                    "gone",
                    k.if_(k.le(v("i"), builder.number(0)), k.brk("gone")),
                    setv("i", k.sub(v("i"), builder.number(1))),
                    builder.let("gid", k.m(v("effs"), "id_at", v("i"))),
                    k.if_(
                        k.not_(SM("sm_has", v("sm"), v("gid"))),
                        builder.sequence(builder.let("was", k.m(v("effs"), "remove", v("gid")))),
                        k.set(ed("version"), k.add(ed("version"), builder.number(1))),
                    ),
                ),
            ),
            k.for_(
                "s",
                k.num(0, "t_usize"),
                SM("sm_count", v("sm")),
                "fits",
                builder.let("id", SM("sm_id", v("sm"), v("s"))),
                k.if_(
                    k.not_(k.call("ed_has", v("ed"), v("id"))),
                    k.m(
                        ed("effs"),
                        "put",
                        builder.tuple(
                            v("id"),
                            k.call(
                                "eff_make",
                                builder.record(
                                    entry("id", v("id")),
                                    entry("fit_stamp", k.call("opt_i32_none")),
                                    entry("own", k.b(False)),
                                    # the channel count is the fit's (a descriptor may span two channels)
                                    entry("sp", SP("sp_new", SM("sm_nch", v("sm")))),
                                    entry("segs", SP("segs_new")),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let("fs", SM("sm_stamp", v("sm"), v("s"))),
                with_eff(
                    v("id"),
                    "mut",
                    builder.match_of(
                        builder.field(v("ea"), "fit_stamp"),
                        "efs",
                        None,
                        entry("some", k.if_(k.eq(v("efs"), v("fs")), k.cont("fits"))),
                        entry("none", builder.sequence()),
                    ),
                    k.set(builder.field(v("ea"), "fit_stamp"), k.call("opt_i32_some", v("fs"))),
                    k.set(
                        builder.field(v("ea"), "own"),
                        k.call(
                            "ed_read",
                            ed("st"),
                            ed("sec"),
                            v("id"),
                            builder.field(v("ea"), "sp"),
                        ),
                    ),
                    k.if_(
                        k.not_(builder.field(v("ea"), "own")),
                        # the smoothing layer's fit, borrowed through its map (its reader held)
                        builder.sequence(
                            *component.guarded(builder, k, "sm", v("sm"), "smr", "ref"),
                            builder.match_of(
                                k.m(builder.field(v("smr"), "fits"), "get", v("id")),
                                "fpl",
                                None,
                                entry(
                                    "some",
                                    SP(
                                        "sp_copy",
                                        builder.field(v("ea"), "sp"),
                                        builder.field(k.ref(k.at(v("fpl"), 0), "fit"), "sp"),
                                    ),
                                ),
                                entry("none", trap(builder)),
                            ),
                        ),
                    ),
                    SP("sp_prepare", builder.field(v("ea"), "sp"), builder.field(v("ea"), "segs")),
                ),
                k.set(ed("version"), k.add(ed("version"), builder.number(1))),
            ),
            # the selection follows
            with_sel(
                builder.sequence(),
                k.if_else(
                    k.not_(k.call("ed_has", v("ed"), v("stroke"))),
                    sel_clear(),
                    builder.sequence(
                        builder.let("sn", k.num(0, "t_usize")),
                        with_sp(
                            v("stroke"),
                            "ref",
                            builder.module_builder.set(v("sn"), SP("sp_count", v("sp"))),
                        ),
                        k.if_(
                            k.ge(v("node"), v("sn")),
                            k.if_else(
                                k.eq(v("sn"), builder.number(0)),
                                sel_clear(),
                                sel_set(v("stroke"), k.sub(v("sn"), builder.number(1))),
                            ),
                        ),
                    ),
                ),
            ),
            k.call("ed_show", v("ed")),
        ),
    )
    k.dep(
        x,
        "ed_stale",
        ["ed", "sm"],
        ["ed_mut", "sm_sref"],
        "t_void",
        builder.sequence(
            builder.let("i", k.num(0, "t_usize")),
            k.loop(
                "entries",
                k.if_(k.ge(v("i"), S("st_count", ed("st"), ed("sec"))), k.brk("entries")),
                builder.let("id", S("st_id_at", ed("st"), ed("sec"), v("i"))),
                builder.let("text", S("st_text_at", ed("st"), ed("sec"), v("i"))),
                builder.let("p", J("jp_new", v("text"))),
                builder.let("base", f(0)),
                *read_object(
                    k,
                    builder,
                    J,
                    v("p"),
                    [
                        (
                            ts("k_a"),
                            [
                                expect(
                                    k,
                                    builder,
                                    v("p"),
                                    "number",
                                    builder.module_builder.set(v("base"), J("jr_num", v("ev"))),
                                )
                            ],
                        )
                    ],
                ),
                k.if_(
                    k.or_(
                        k.not_(SM("sm_has", v("sm"), v("id"))),
                        k.ne(v("base"), SM("sm_amount", v("sm"), v("id"))),
                    ),
                    S("st_del", ed("st"), ed("sec"), v("id")),
                    k.cont("entries"),
                ),
                setv("i", k.add(v("i"), builder.number(1))),
            ),
        ),
    )

    # --- controls ---
    def with_selection(*body):
        """Statements over the selected node (`ea` its edit record, `sp` its spline), then the spline re-prepared and
        the edit written (over the smoothing layer `sm`); false when nothing is selected, else true.
        """
        return with_sel(
            k.ret(k.b(False)),
            with_sp(
                v("stroke"),
                "mut",
                *body,
                SP("sp_prepare", v("sp"), builder.field(v("ea"), "segs")),
            ),
            k.call("ed_write", v("ed"), v("sm"), v("stroke")),
            k.ret(k.b(True)),
        )

    k.dep(
        x,
        "ed_on_geom",
        ["ed", "sm"],
        ["ed_mut", "sm_sref"],
        "t_bool",
        with_selection(
            k.set(
                nat(v("sp"), "geom", v("node")),
                enum_at(SP("geom_of_index", U("selected", sel_widget("geom")))),
            )
        ),
    )
    k.dep(
        x,
        "ed_on_interp",
        ["ed", "sm"],
        ["ed_mut", "sm_sref"],
        "t_bool",
        with_selection(
            *chd_at(ed("active")),
            builder.let(
                "mode",
                enum_at(SP("interp_of_index", U("selected", sel_widget("interp")))),
            ),
            k.set(chani(v("sp"), v("node"), cd("slot")), v("mode")),
            # a 2D value's second slot goes along
            k.if_(
                k.eq(cd("kind"), kc("point")),
                k.set(chani(v("sp"), v("node"), k.add(cd("slot"), builder.number(1))), v("mode")),
            ),
        ),
    )
    k.dep(
        x,
        "ed_on_reset",
        ["ed"],
        ["ed_mut"],
        "t_bool",
        with_sel(
            k.ret(k.b(False)),
            S("st_del", ed("st"), ed("sec"), v("stroke")),
            k.ret(k.b(True)),
        ),
    )

    # The controls' closures (editor-ui's `ev_cb`): each owns a share of the layer's state (and of the smoothing
    # layer's, which writing an edit reads) and of the editor's callable, and runs its handler (the state's writer
    # held); when it changed the document the editor's `changed` gets the event (the state released: the editor
    # reads the layer again), else the event is released.
    for name, handler, with_sm in [
        ("geom_make", "ed_on_geom", True),
        ("interp_make", "ed_on_interp", True),
        ("reset_make", "ed_on_reset", False),
    ]:
        cap = builder.field(builder.use("self"), "ed")
        handled = (
            k.call(handler, v("ed"), builder.field(builder.use("self"), "sm")) if with_sm else k.call(handler, v("ed"))
        )
        call = builder.module_builder.labeled(
            "__hd",
            builder.sequence(
                *component.guarded(builder, k, "ed", cap, "ed"), builder.module_builder.return_to("__hd", handled)
            ),
        )
        captures = (
            [entry("ed", builder.use("ed_t"))]
            + ([entry("sm", builder.use("sm_t"))] if with_sm else [])
            + [entry("chg", builder.use("chg_t"))]
        )
        x.append(
            builder.let(
                name,
                builder.field(
                    builder.call(
                        builder.field(builder.use("closure"), "new"),
                        builder.record(
                            entry("callable", builder.use("ev_cb_t")),
                            entry("capture", builder.record(*captures)),
                            entry(
                                "body",
                                builder.stage(
                                    k.if_else(
                                        call,
                                        component.notify(
                                            builder,
                                            k,
                                            "chg",
                                            builder.field(builder.use("self"), "chg"),
                                            k.m(builder.use("arg"), "move", builder.tuple()),
                                        ),
                                        builder.sequence(
                                            builder.let(
                                                "released",
                                                k.m(builder.use("arg"), "move", builder.tuple()),
                                            )
                                        ),
                                    )
                                ),
                            ),
                        ),
                    ),
                    "make",
                ),
            )
        )

    def closure(name, with_sm=True):
        """An owned closure owning a share of the layer's state (and of the smoothing layer's, `sm`) and of the
        editor's callable (in `ed_new`)."""
        extra = [("sm", component.share(builder, k, "sm", v("sm")))] if with_sm else []
        return component.notifying_closure(builder, k, name, "ed", extra)

    def select_el(text, name, options):
        """Statements making the select `name`'s element with `options` in `parent`, bound as `<name>_sel` (the
        state's field)."""
        return [
            builder.let(name + "_sel", U("select_el", v("parent"), ts(text))),
            *[U("option", v(name + "_sel"), ts(o)) for o in options],
        ]

    def select_listener(name):
        """The select `name`'s change listener (its closure), bound as `<name>_l` (the component's)."""
        return builder.let(
            name + "_l",
            U("listen_change", ed(name + "_sel"), closure(name + "_make")),
        )

    k.dep(
        x,
        "ed_new",
        ["st", "key", "chans", "parent", "sm", "changed"],
        ["st_sref", "str_t", "chds_t", "node_ref", "sm_sref", "ev_cb_t"],
        "edc_t",
        builder.sequence(
            builder.let("label", U("el", v("parent"), ts("t_div"), ts("c_status"))),
            *select_el("t_geom", "geom", ["g%d" % i for i in range(len(GEOMS))]),
            *select_el("t_interp", "interp", ["i%d" % i for i in range(len(INTERPS))]),
            builder.let("sec", S("st_section", v("st"), v("key"))),
            builder.let("chg_o", component.shared_value(builder, k, "chg", k.m(v("changed"), "move", builder.tuple()))),
            builder.let(
                "ed_o",
                component.shared_new(
                    builder,
                    k,
                    "ed",
                    [
                        # the component is an owner of the shared store
                        ("st", S("st_share", v("st"))),
                        ("sec", v("sec")),
                        ("chans", k.m(v("chans"), "move", builder.tuple())),
                        ("effs", k.call("effs_new", builder.tuple())),
                        ("smp", SP("samples_new")),
                        ("sel", k.call("sel_opt_none")),
                        ("active", k.num(0, "t_usize")),
                        ("drag", k.call("drag_opt_none")),
                        ("label", k.m(v("label"), "move", builder.tuple())),
                        ("geom_sel", k.m(v("geom_sel"), "move", builder.tuple())),
                        ("interp_sel", k.m(v("interp_sel"), "move", builder.tuple())),
                        ("version", k.i32(0)),
                    ],
                ),
            ),
            # the controls' listeners and the button, each with a closure sharing the state (the selects reached
            # under the state's writer, which ends with the block), then the component record once
            builder.let(
                "ctl",
                component.made_under(
                    builder,
                    k,
                    "ed",
                    v("ed_o"),
                    "ed",
                    "edctl_t",
                    ["geom_l", "interp_l", "reset"],
                    select_listener("geom"),
                    select_listener("interp"),
                    builder.let("reset", U("button", v("parent"), ts("t_reset"), closure("reset_make", with_sm=False))),
                ),
            ),
            builder.return_(
                k.call(
                    "edc_make",
                    builder.record(
                        *[entry(c, builder.field(v("ctl"), c)) for c in ["geom_l", "interp_l", "reset"]],
                        entry("state", k.m(v("ed_o"), "move", builder.tuple())),
                        entry("chg", k.m(v("chg_o"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )

    # --- channel widgets ---
    # The point the channel `ch`'s widget ends at, for node `i` of `sp` (into `hx`, `hy`).
    def widget_end(sp, i):
        kind = cd("kind")
        slot = cd("slot")
        scale = cd("scale")
        val0 = chan(sp, i, slot)
        val1 = chan(sp, i, k.add(slot, builder.number(1)))
        rad = k.mul(val0, builder.number(0.017453292519943295))
        return [
            builder.let(
                "hx",
                builder.match_of(
                    kind,
                    "_",
                    None,
                    entry("radius", k.add(nat(sp, "x", i), k.mul(val0, scale))),
                    entry("angle", k.add(nat(sp, "x", i), k.mul(M("m_cos", rad), scale))),
                    entry("point", k.add(nat(sp, "x", i), k.mul(val0, scale))),
                ),
            ),
            builder.let(
                "hy",
                builder.match_of(
                    kind,
                    "_",
                    None,
                    entry("radius", builder.module_builder.as_(nat(sp, "y", i), k.lo("t_f64"))),
                    entry("angle", k.add(nat(sp, "y", i), k.mul(M("m_sin", rad), scale))),
                    entry("point", k.add(nat(sp, "y", i), k.mul(val1, scale))),
                ),
            ),
        ]

    def hit(px_, py_):
        return k.lt(M("m_hypot", k.sub(px_, v("wx")), k.sub(py_, v("wy"))), v("tol"))

    def bezier_before(sp, node):
        """Whether `node` has a segment before it, a Bézier one (`and_` short-circuits: the index is read only when
        there is one)."""
        return k.and_(k.gt(node, builder.number(0)), k.eq(nat(sp, "geom", k.sub(node, builder.number(1))), bezier()))

    def bezier_after(sp, node):
        return k.and_(
            k.lt(node, k.sub(SP("sp_count", sp), builder.number(1))),
            k.eq(nat(sp, "geom", node), bezier()),
        )

    def handle(sp, i, which):
        """The in (`which` "i") or out ("o") handle point of node `i`."""
        return [
            k.add(nat(sp, "x", i), nat(sp, "h" + which + "x", i)),
            k.add(nat(sp, "y", i), nat(sp, "h" + which + "y", i)),
        ]

    k.dep(
        x,
        "ed_pointer",
        ["ed", "sm", "cv", "ptr"],
        ["ed_mut", "sm_sref", "cv_sref", "pointer_t"],
        "t_bool",
        builder.sequence(
            builder.let("kind", builder.field(v("ptr"), "kind")),
            builder.let("wx", builder.field(v("ptr"), "x")),
            builder.let("wy", builder.field(v("ptr"), "y")),
            builder.let("tol", k.div(builder.number(HIT_PX), C("cv_scale", v("cv")))),
            k.if_(
                k.eq(v("kind"), constant(builder, k, "pkind", "down")),
                k.if_(k.ne(builder.field(v("ptr"), "button"), builder.number(0)), k.ret(k.b(False))),
                k.set(ed("drag"), k.call("drag_opt_none")),
                # the selected node's widgets first
                with_sel(
                    builder.sequence(),
                    with_sp(
                        v("stroke"),
                        "ref",
                        *chd_at(ed("active")),
                        *widget_end(v("sp"), v("node")),
                        k.if_(
                            hit(v("hx"), v("hy")),
                            drag_start("channel", k.b(False)),
                            k.ret(k.b(False)),
                        ),
                        k.if_(
                            bezier_before(v("sp"), v("node")),
                            k.if_(
                                hit(*handle(v("sp"), v("node"), "i")),
                                drag_start("handle_in", k.b(False)),
                                k.ret(k.b(False)),
                            ),
                        ),
                        k.if_(
                            bezier_after(v("sp"), v("node")),
                            k.if_(
                                hit(*handle(v("sp"), v("node"), "o")),
                                drag_start("handle_out", k.b(False)),
                                k.ret(k.b(False)),
                            ),
                        ),
                    ),
                ),
                # then the nodes, the selected stroke's first
                builder.let("best", f(1e300)),
                builder.let("found", k.b(False)),
                builder.let("bs", k.i32(0)),
                builder.let("bn", k.num(0, "t_usize")),
                k.for_(
                    "i",
                    k.num(0, "t_usize"),
                    k.call("ed_count", v("ed")),
                    "strokes",
                    builder.let("id", k.call("ed_id", v("ed"), v("i"))),
                    with_sp(
                        v("id"),
                        "ref",
                        builder.match_of(
                            SP("sp_nearest_node", v("sp"), v("wx"), v("wy")),
                            "ni",
                            None,
                            entry("none", k.cont("strokes")),
                            entry(
                                "some",
                                builder.sequence(
                                    builder.let(
                                        "d",
                                        M(
                                            "m_hypot",
                                            k.sub(nat(v("sp"), "x", v("ni")), v("wx")),
                                            k.sub(nat(v("sp"), "y", v("ni")), v("wy")),
                                        ),
                                    ),
                                    with_sel(
                                        builder.sequence(),
                                        k.if_(
                                            k.eq(v("id"), v("stroke")),
                                            setv("d", k.mul(v("d"), builder.number(0.5))),
                                        ),
                                    ),
                                    k.if_(
                                        k.lt(v("d"), v("best")),
                                        setv("best", v("d")),
                                        setv("found", k.b(True)),
                                        setv("bs", v("id")),
                                        setv("bn", v("ni")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                k.if_(
                    k.and_(v("found"), k.lt(v("best"), v("tol"))),
                    builder.let("again", k.b(False)),
                    with_sel(
                        builder.sequence(),
                        setv(
                            "again",
                            k.and_(k.eq(v("bs"), v("stroke")), k.eq(v("bn"), v("node"))),
                        ),
                    ),
                    sel_set(v("bs"), v("bn")),
                    drag_start("node", v("again")),
                    SM("sm_select", v("sm"), k.call("opt_i32_some", v("bs"))),
                    k.call("ed_show", v("ed")),
                    k.ret(k.b(False)),
                ),
                sel_clear(),
                SM("sm_select", v("sm"), k.call("opt_i32_none")),
                k.ret(k.b(False)),
            ),
            builder.match_of(
                ed("drag"),
                "dg",
                None,
                entry("none", k.ret(k.b(False))),
                entry(
                    "some",
                    builder.sequence(
                        # the drag moved once it left the tolerance around its start
                        builder.let(
                            "moved",
                            k.or_(
                                builder.field(v("dg"), "moved"),
                                k.gt(
                                    M(
                                        "m_hypot",
                                        k.sub(v("wx"), builder.field(v("dg"), "down_x")),
                                        k.sub(v("wy"), builder.field(v("dg"), "down_y")),
                                    ),
                                    k.mul(v("tol"), builder.number(0.25)),
                                ),
                            ),
                        ),
                        k.if_(
                            k.and_(v("moved"), k.not_(builder.field(v("dg"), "moved"))),
                            k.set(
                                ed("drag"),
                                k.call(
                                    "drag_opt_some",
                                    k.make(
                                        "dragging_t",
                                        kind=builder.field(v("dg"), "kind"),
                                        down_x=builder.field(v("dg"), "down_x"),
                                        down_y=builder.field(v("dg"), "down_y"),
                                        moved=k.b(True),
                                        again=builder.field(v("dg"), "again"),
                                    ),
                                ),
                            ),
                        ),
                        with_sel(
                            builder.sequence(),
                            builder.let("n", v("node")),
                            k.if_(
                                v("moved"),
                                with_sp(
                                    v("stroke"),
                                    "mut",
                                    builder.match_of(
                                        builder.field(v("dg"), "kind"),
                                        "_",
                                        None,
                                        entry(
                                            "node",
                                            builder.sequence(
                                                k.set(nat(v("sp"), "x", v("n")), v("wx")),
                                                k.set(nat(v("sp"), "y", v("n")), v("wy")),
                                            ),
                                        ),
                                        entry(
                                            "handle_in",
                                            builder.sequence(
                                                k.set(
                                                    nat(v("sp"), "hix", v("n")),
                                                    k.sub(
                                                        v("wx"),
                                                        nat(v("sp"), "x", v("n")),
                                                    ),
                                                ),
                                                k.set(
                                                    nat(v("sp"), "hiy", v("n")),
                                                    k.sub(
                                                        v("wy"),
                                                        nat(v("sp"), "y", v("n")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        entry(
                                            "handle_out",
                                            builder.sequence(
                                                k.set(
                                                    nat(v("sp"), "hox", v("n")),
                                                    k.sub(
                                                        v("wx"),
                                                        nat(v("sp"), "x", v("n")),
                                                    ),
                                                ),
                                                k.set(
                                                    nat(v("sp"), "hoy", v("n")),
                                                    k.sub(
                                                        v("wy"),
                                                        nat(v("sp"), "y", v("n")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        entry(
                                            "channel",
                                            builder.sequence(
                                                *chd_at(ed("active")),
                                                builder.let(
                                                    "dx",
                                                    k.div(
                                                        k.sub(
                                                            v("wx"),
                                                            nat(v("sp"), "x", v("n")),
                                                        ),
                                                        cd("scale"),
                                                    ),
                                                ),
                                                builder.let(
                                                    "dy",
                                                    k.div(
                                                        k.sub(
                                                            v("wy"),
                                                            nat(v("sp"), "y", v("n")),
                                                        ),
                                                        cd("scale"),
                                                    ),
                                                ),
                                                builder.match_of(
                                                    cd("kind"),
                                                    "_",
                                                    None,
                                                    entry(
                                                        "radius",
                                                        k.set(
                                                            chan(
                                                                v("sp"),
                                                                v("n"),
                                                                cd("slot"),
                                                            ),
                                                            M(
                                                                "m_hypot",
                                                                v("dx"),
                                                                v("dy"),
                                                            ),
                                                        ),
                                                    ),
                                                    entry(
                                                        "angle",
                                                        k.set(
                                                            chan(
                                                                v("sp"),
                                                                v("n"),
                                                                cd("slot"),
                                                            ),
                                                            k.mul(
                                                                M(
                                                                    "m_atan2",
                                                                    v("dy"),
                                                                    v("dx"),
                                                                ),
                                                                builder.number(57.29577951308232),
                                                            ),
                                                        ),
                                                    ),
                                                    entry(
                                                        "point",
                                                        builder.sequence(
                                                            k.set(
                                                                chan(
                                                                    v("sp"),
                                                                    v("n"),
                                                                    cd("slot"),
                                                                ),
                                                                v("dx"),
                                                            ),
                                                            k.set(
                                                                chan(
                                                                    v("sp"),
                                                                    v("n"),
                                                                    k.add(
                                                                        cd("slot"),
                                                                        builder.number(1),
                                                                    ),
                                                                ),
                                                                v("dy"),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    SP("sp_prepare", v("sp"), builder.field(v("ea"), "segs")),
                                ),
                                k.set(ed("version"), k.add(ed("version"), builder.number(1))),
                            ),
                        ),
                        k.if_(
                            k.ne(v("kind"), constant(builder, k, "pkind", "up")),
                            k.ret(k.b(False)),
                        ),
                        k.set(ed("drag"), k.call("drag_opt_none")),
                        k.if_(
                            v("moved"),
                            with_sel(
                                builder.sequence(),
                                k.call("ed_write", v("ed"), v("sm"), v("stroke")),
                            ),
                            k.ret(k.b(True)),
                        ),
                        # a click on the selected node: the next channel
                        k.if_(
                            k.and_(
                                k.eq(builder.field(v("dg"), "kind"), dk("node")),
                                builder.field(v("dg"), "again"),
                            ),
                            k.set(
                                ed("active"),
                                k.rem(
                                    k.add(ed("active"), builder.number(1)),
                                    builder.field(ed("chans"), "len"),
                                ),
                            ),
                            k.call("ed_show", v("ed")),
                        ),
                        k.ret(k.b(False)),
                    ),
                ),
            ),
        ),
    )
    k.dep(
        x,
        "ed_insert",
        ["ed", "sm", "cv", "ptr"],
        ["ed_mut", "sm_sref", "cv_sref", "pointer_t"],
        "t_bool",
        builder.sequence(
            builder.let("wx", builder.field(v("ptr"), "x")),
            builder.let("wy", builder.field(v("ptr"), "y")),
            builder.let("tol", k.div(builder.number(HIT_PX), C("cv_scale", v("cv")))),
            # the nearest point of any stroke's curve
            builder.let("best", f(1e300)),
            builder.let("found", k.b(False)),
            builder.let("bid", k.i32(0)),
            builder.let("bsi", k.num(0, "t_usize")),
            builder.let("bu", f(0)),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                k.call("ed_count", v("ed")),
                "strokes",
                builder.let("id", k.call("ed_id", v("ed"), v("i"))),
                with_sp(
                    v("id"),
                    "ref",
                    builder.let("segs", k.ref(builder.field(v("ea"), "segs"), "segs")),
                    builder.match_of(
                        SP("sp_nearest_seg", v("segs"), v("wx"), v("wy")),
                        "near",
                        None,
                        entry("none", builder.sequence()),
                        entry(
                            "some",
                            builder.sequence(
                                builder.let(
                                    "pt",
                                    SP(
                                        "sp_point",
                                        v("segs"),
                                        builder.field(v("near"), "seg"),
                                        builder.field(v("near"), "u"),
                                    ),
                                ),
                                builder.let(
                                    "d",
                                    M(
                                        "m_hypot",
                                        k.sub(builder.field(v("pt"), "x"), v("wx")),
                                        k.sub(builder.field(v("pt"), "y"), v("wy")),
                                    ),
                                ),
                                k.if_(
                                    k.lt(v("d"), v("best")),
                                    builder.module_builder.set(v("best"), v("d")),
                                    builder.module_builder.set(v("found"), k.b(True)),
                                    builder.module_builder.set(v("bid"), v("id")),
                                    builder.module_builder.set(v("bsi"), builder.field(v("near"), "seg")),
                                    builder.module_builder.set(v("bu"), builder.field(v("near"), "u")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            k.if_(k.not_(k.and_(v("found"), k.lt(v("best"), v("tol")))), k.ret(k.b(False))),
            with_sp(
                v("bid"),
                "mut",
                builder.let("segs", k.mut(builder.field(v("ea"), "segs"), "segs")),
                SP("sp_split", v("sp"), v("segs"), v("bsi"), v("bu")),
                SP("sp_prepare", v("sp"), v("segs")),
                sel_set(v("bid"), k.add(v("bsi"), builder.number(1))),
            ),
            SM("sm_select", v("sm"), k.call("opt_i32_some", v("bid"))),
            k.call("ed_write", v("ed"), v("sm"), v("bid")),
            k.call("ed_show", v("ed")),
            k.ret(k.b(True)),
        ),
    )
    k.dep(
        x,
        "ed_key",
        ["ed", "sm", "ev"],
        ["ed_mut", "sm_sref", "key_ref"],
        "t_bool",
        builder.sequence(
            builder.let("key", U("key", v("ev"))),
            builder.let("name", k.bytes_str(v("key"))),
            k.if_(
                k.not_(
                    k.or_(
                        k.lib("types", "str_eq", v("name"), k.sconst("t_delete")),
                        k.lib("types", "str_eq", v("name"), k.sconst("t_backspace")),
                    )
                ),
                k.ret(k.b(False)),
            ),
            with_sel(
                k.ret(k.b(False)),
                with_sp(
                    v("stroke"),
                    "mut",
                    k.if_(k.le(SP("sp_count", v("sp")), builder.number(2)), k.ret(k.b(False))),
                    SP("sp_remove", v("sp"), v("node")),
                    k.if_(
                        k.gt(v("node"), builder.number(0)),
                        sel_set(v("stroke"), k.sub(v("node"), builder.number(1))),
                    ),
                    SP("sp_prepare", v("sp"), builder.field(v("ea"), "segs")),
                ),
                k.call("ed_write", v("ed"), v("sm"), v("stroke")),
                k.call("ed_show", v("ed")),
                U("prevent", v("ev")),
                k.ret(k.b(True)),
            ),
        ),
    )
    k.dep(x, "ed_version", ["ed"], ["ed_ref"], "t_i32", builder.return_(k.val(ed("version"), "t_i32")))

    # --- drawing ---
    # A channel's glyph at (x, y) for the values `v0` (the channel's slot) and `v1` (the next).
    k.dep(
        x,
        "ed_glyph",
        ["cv", "ch", "x", "y", "v0", "v1"],
        ["cv_sref", "chd_ref", "t_f64", "t_f64", "t_f64", "t_f64"],
        "t_void",
        builder.sequence(
            builder.let("scale", cd("scale")),
            builder.match_of(
                cd("kind"),
                "_",
                None,
                entry(
                    "radius",
                    C(
                        "cv_circle",
                        v("cv"),
                        v("x"),
                        v("y"),
                        k.fmax(k.mul(k.fabs(v("v0")), v("scale")), builder.number(0.01)),
                        k.b(False),
                    ),
                ),
                entry(
                    "angle",
                    builder.sequence(
                        builder.let("rad", k.mul(v("v0"), builder.number(0.017453292519943295))),
                        C(
                            "cv_line",
                            v("cv"),
                            v("x"),
                            v("y"),
                            k.add(v("x"), k.mul(M("m_cos", v("rad")), v("scale"))),
                            k.add(v("y"), k.mul(M("m_sin", v("rad")), v("scale"))),
                        ),
                    ),
                ),
                entry(
                    "point",
                    builder.sequence(
                        C(
                            "cv_line",
                            v("cv"),
                            v("x"),
                            v("y"),
                            k.add(v("x"), k.mul(v("v0"), v("scale"))),
                            k.add(v("y"), k.mul(v("v1"), v("scale"))),
                        ),
                    ),
                ),
            ),
        ),
    )

    def glyph(ch, x_, y_, v0, v1):
        return k.call("ed_glyph", v("cv"), ch, x_, y_, v0, v1)

    k.dep(
        x,
        "ed_draw",
        ["ed", "cv", "alpha"],
        ["ed_mut", "cv_sref", "t_f64"],
        "t_void",
        builder.sequence(
            builder.let("px", k.div(builder.number(1), C("cv_scale", v("cv")))),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                k.call("ed_count", v("ed")),
                "strokes",
                builder.let("id", k.call("ed_id", v("ed"), v("i"))),
                with_sp(
                    v("id"),
                    "ref",
                    builder.let("segs", k.ref(builder.field(v("ea"), "segs"), "segs")),
                    # the sample scratch, written per stroke (the layer is taken mutably for it)
                    builder.let("smp", k.mut(ed("smp"), "samples")),
                    builder.let("selected", k.b(False)),
                    with_sel(builder.sequence(), builder.module_builder.set(v("selected"), k.eq(v("id"), v("stroke")))),
                    C(
                        "cv_style",
                        v("cv"),
                        white(builder, k, v("alpha")),
                        k.if_else(v("selected"), f(2), f(1.25)),
                        constant(builder, k, "cblend", "normal"),
                    ),
                    draw_segs(builder, k, SP, C, v("cv"), v("segs")),
                    C("cv_stroke", v("cv")),
                    k.for_(
                        "n",
                        k.num(0, "t_usize"),
                        SP("sp_count", v("sp")),
                        "nodes",
                        C(
                            "cv_circle",
                            v("cv"),
                            nat(v("sp"), "x", v("n")),
                            nat(v("sp"), "y", v("n")),
                            k.mul(v("px"), k.if_else(v("selected"), f(3.5), f(2))),
                            k.b(True),
                        ),
                    ),
                    k.if_(k.not_(v("selected")), k.cont("strokes")),
                    # the active channel along the stroke, faded
                    *chd_at(ed("active")),
                    SP("sp_sample", v("sp"), v("segs"), f(GLYPH_SPACING), v("smp")),
                    C(
                        "cv_style",
                        v("cv"),
                        white(builder, k, k.mul(v("alpha"), builder.number(0.3))),
                        f(1),
                        constant(builder, k, "cblend", "normal"),
                    ),
                    k.for_(
                        "g",
                        k.num(0, "t_usize"),
                        count(v("smp")),
                        "glyphs",
                        glyph(
                            v("ch"),
                            at(v("smp"), "x", v("g")),
                            at(v("smp"), "y", v("g")),
                            sample_channel_at(k, builder, v("smp"), v("g"), cd("slot")),
                            sample_channel_at(k, builder, v("smp"), v("g"), k.add(cd("slot"), builder.number(1))),
                        ),
                    ),
                    # the selected node's channels: the active one strong with its handle, the others faint
                    with_sel(
                        k.cont("strokes"),
                        builder.let("sn", v("node")),
                        k.for_(
                            "c",
                            k.num(0, "t_usize"),
                            builder.field(ed("chans"), "len"),
                            "chans",
                            builder.let("cc", k.ref(k.m(ed("chans"), "at", v("c")), "chd")),
                            builder.let("strong", k.eq(v("c"), ed("active"))),
                            C(
                                "cv_style",
                                v("cv"),
                                white(
                                    builder,
                                    k,
                                    k.mul(v("alpha"), k.if_else(v("strong"), f(1), f(0.2))),
                                ),
                                k.if_else(v("strong"), f(2), f(1)),
                                constant(builder, k, "cblend", "normal"),
                            ),
                            glyph(
                                v("cc"),
                                nat(v("sp"), "x", v("sn")),
                                nat(v("sp"), "y", v("sn")),
                                chan(v("sp"), v("sn"), builder.field(v("cc"), "slot")),
                                chan(
                                    v("sp"),
                                    v("sn"),
                                    k.add(builder.field(v("cc"), "slot"), builder.number(1)),
                                ),
                            ),
                        ),
                        *widget_end(v("sp"), v("sn")),
                        C(
                            "cv_style",
                            v("cv"),
                            white(builder, k, v("alpha")),
                            f(1),
                            constant(builder, k, "cblend", "normal"),
                        ),
                        C(
                            "cv_circle",
                            v("cv"),
                            v("hx"),
                            v("hy"),
                            k.mul(v("px"), builder.number(4)),
                            k.b(True),
                        ),
                        # Bézier handles of its segments
                        C(
                            "cv_style",
                            v("cv"),
                            white(builder, k, k.mul(v("alpha"), builder.number(0.6))),
                            f(1),
                            constant(builder, k, "cblend", "normal"),
                        ),
                        k.if_(
                            bezier_before(v("sp"), v("sn")),
                            C(
                                "cv_line",
                                v("cv"),
                                nat(v("sp"), "x", v("sn")),
                                nat(v("sp"), "y", v("sn")),
                                *handle(v("sp"), v("sn"), "i"),
                            ),
                            C(
                                "cv_circle",
                                v("cv"),
                                *handle(v("sp"), v("sn"), "i"),
                                k.mul(v("px"), builder.number(3)),
                                k.b(True),
                            ),
                        ),
                        k.if_(
                            bezier_after(v("sp"), v("sn")),
                            C(
                                "cv_line",
                                v("cv"),
                                nat(v("sp"), "x", v("sn")),
                                nat(v("sp"), "y", v("sn")),
                                *handle(v("sp"), v("sn"), "o"),
                            ),
                            C(
                                "cv_circle",
                                v("cv"),
                                *handle(v("sp"), v("sn"), "o"),
                                k.mul(v("px"), builder.number(3)),
                                k.b(True),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    k.finish(x)
    return library(builder, x, TYPE_EXPORTS, EXPORTS)
