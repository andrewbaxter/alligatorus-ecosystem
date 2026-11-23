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
    import_names,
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
    draw_segments,
    NODE_COLUMNS,
    channel_at,
    interpolation_at,
    node_at,
    sample_channel_at,
)

FILE = "editor-spline.atz"
HIT_PIXELS = 8.0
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
GEOMETRIES = ["Line", "Catmull-Rom", "Bézier", "B-spline", "Natural", "Hobby"]
INTERPOLATIONS = ["Step", "Linear", "Smooth", "Catmull-Rom"]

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
    **{"g%d" % i: name for i, name in enumerate(GEOMETRIES)},
    **{"i%d" % i: name for i, name in enumerate(INTERPOLATIONS)},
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
SPLINE_TYPES = [prefix + "_" + part for prefix in ["spline", "segs", "samples"] for part in ["t", "ref", "mut"]] + [
    "pt_t",
    "near_t",
]
# The fixed node values of an edit's JSON, in order: the columns, the geometry; the interpolations and the channel
# values (the spline's channel count of each) follow.
NODE_FIXED = [("col", column) for column in NODE_COLUMNS] + [("geom", None)]

TYPE_EXPORTS = (
    ["ed_t", "ed_sref", "ed_ref", "ed_rguard", "edc_t", "eff_ref", "chk_t"]
    + ["chk_" + kind for kind in KINDS]
    + ["chds_" + part for part in ["t", "new", "ref", "mut"]]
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
    kit = component.StateKit(builder, "ed", [name for name in EXPORTS if name not in ("ed_chd", "ed_new")])
    statements = []
    kit.bind(statements)
    statements.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    imports(
        builder,
        statements,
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
    import_names(builder, statements, "types", editor_types.EXPORTS)
    # the selection: a stroke id and a node index, none when nothing is selected
    statements.append(
        builder.let(
            "sel_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("stroke", builder.use("t_i32")), entry("node", builder.use("t_usize"))),
            ),
        )
    )
    statements.append(
        builder.let("sel_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("sel_t")))
    )
    for f64, field in [("t", "type"), ("some", "some"), ("none", "none")]:
        statements.append(builder.let("sel_opt_" + f64, builder.field(builder.use("sel_opt_r"), field)))
    import_names(builder, statements, "ui", UI_TYPES)
    import_names(
        builder,
        statements,
        "canvas",
        [
            "cv_sref",
            "rect_t",
            "rect_opt_t",
            "rect_opt_some",
            "rect_opt_none",
        ],
    )
    import_names(builder, statements, "smooth", ["sm_t", "sm_sref", "sm_clone", "sm_ref", "sm_rguard", "fit_ref"])
    import_names(builder, statements, "state", ["st_t", "st_sref", "sec_t"])
    import_names(builder, statements, "spline", SPLINE_TYPES)
    enum(builder, statements, "chk", KINDS)
    enum(builder, statements, "dragkind", DRAG_KINDS)
    # a drag under way: what it moves, where it started, whether it moved past the tolerance, and whether it began on
    # the already selected node (a click there cycles the channel)
    statements.append(
        builder.let(
            "dragging_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(field, builder.use(type_name)) for field, type_name in DRAGGING_FIELDS]),
            ),
        )
    )
    statements.append(
        builder.let("drag_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("dragging_t")))
    )
    for f64, field in [("t", "type"), ("some", "some"), ("none", "none")]:
        statements.append(builder.let("drag_opt_" + f64, builder.field(builder.use("drag_opt_r"), field)))
    for prefix, interface in HANDLES:
        statements.append(
            builder.let(
                "h_" + prefix, builder.call(builder.field(builder.use("webidl"), "handle"), builder.string(interface))
            )
        )
        for f64 in ["raw", "ref"]:
            statements.append(builder.let(prefix + "_" + f64, builder.field(builder.use("h_" + prefix), f64)))
    record(
        builder,
        statements,
        "chd",
        [("kind", "chk_t"), ("slot", "t_usize"), ("scale", "t_f64"), ("name", "str_t")],
    )
    record(
        builder,
        statements,
        "eff",
        [
            ("id", "t_i32"),
            ("fit_stamp", "opt_i32_t"),
            ("own", "t_bool"),
            ("sp", "spline_t"),
            ("segs", "segs_t"),
        ],
    )
    vec(builder, statements, "chds", "chd_t")
    vec(builder, statements, "effs", "eff_t", library="idmap")
    # the controls' elements (the state's: what the handlers read)
    component.shared_record(
        builder,
        statements,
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
    component.shared_cell(builder, statements, "chg", "ev_cb_t")
    # the component: the controls (dropped first, in order: the geometry and interpolation selects, the reset
    # button), the state's owner and the editor's callable
    record(
        builder,
        statements,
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
    statements.append(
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
    for bind, kind, interface, member in HOOKS:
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
    use = builder.use
    f64 = kit.f64

    def library_call(name):
        return lambda function, *arguments: kit.lib(name, function, *arguments)

    json_call, state_call, ui_call, canvas_call, smooth_call, spline_call, types_call, math_call = (
        library_call(name) for name in ["json", "state", "ui", "canvas", "smooth", "spline", "types", "math"]
    )

    def text_string(name):
        return kit.sconst(name)

    def down(prefix, value):
        return builder.module_builder.as_(value, kit.lo(prefix + "_ref"))

    def state_field(name):
        return builder.field(use("ed"), name)

    def assign(name, value):
        return builder.module_builder.set(use(name), value)

    def element_field(elements, name, i):
        """The place of the field `name` of element `i` of the vec `vec_` (samples)."""
        return builder.field(kit.m(elements, "at", i), name)

    def node_field(spline, name, i):
        """The place of the field `name` of node `i` of the spline `sp`."""
        return builder.field(node_at(kit, builder, spline, i), name)

    def channel_count(spline):
        return builder.field(spline, "nch")

    def channel_place(spline, i, channel):
        return channel_at(kit, builder, spline, i, channel)

    def interpolation_place(spline, i, channel):
        return interpolation_at(kit, builder, spline, i, channel)

    def count(elements):
        return builder.field(elements, "len")

    def descriptor_at(i):
        """Statements binding `ch` to a shared borrow of the channel descriptor `i`."""
        return [builder.let("ch", kit.ref(kit.m(state_field("chans"), "at", i), "chd"))]

    def with_effective(id_, kind, *body_):
        """A statement running `body_` with `ea` a borrow (`kind`: ref or mut) of the edit record of stroke `id_`
        (one the order lists is in the map: a missing one traps)."""
        return with_entry(builder, kit, state_field("effs"), id_, "ea", kind, "eff", *body_)

    def with_spline(id_, kind, *body_):
        """`with_eff`, with `sp` a borrow of the same kind of the edit's spline too."""
        return with_effective(
            id_,
            kind,
            builder.let("sp", getattr(kit, kind)(builder.field(use("ea"), "sp"), "spline")),
            *body_,
        )

    def descriptor_field(name):
        return builder.field(use("ch"), name)

    def drag_kind_constant(name):
        """The drag kind constant `name`."""
        return constant(builder, kit, "dragkind", name)

    def drag_start(kind, again):
        """Statement: the drag of `kind` begins at the event's world position (`wx`, `wy`)."""
        return kit.set(
            state_field("drag"),
            kit.call(
                "drag_opt_some",
                kit.make(
                    "dragging_t",
                    kind=drag_kind_constant(kind),
                    down_x=use("wx"),
                    down_y=use("wy"),
                    moved=kit.b(False),
                    again=again,
                ),
            ),
        )

    def channel_kind_constant(name):
        """The channel kind constant `name`."""
        return constant(builder, kit, "chk", name)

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

    kit.dep(
        statements,
        "ed_chd",
        ["kind", "slot", "scale", "name"],
        ["chk_t", "t_usize", "t_f64", "str_t"],
        "chd_t",
        builder.return_(
            kit.call(
                "chd_make",
                builder.record(
                    entry("kind", use("kind")),
                    entry("slot", use("slot")),
                    entry("scale", use("scale")),
                    entry("name", use("name")),
                ),
            )
        ),
    )
    kit.dep(
        statements,
        "ed_has",
        ["ed", "id"],
        ["ed_ref", "t_i32"],
        "t_bool",
        builder.return_(
            builder.match_of(
                kit.m(state_field("effs"), "index_of", use("id")),
                "_",
                None,
                entry("some", kit.b(True)),
                entry("none", kit.b(False)),
            )
        ),
    )
    # The strokes with splines, in id order.
    kit.dep(
        statements,
        "ed_count",
        ["ed"],
        ["ed_ref"],
        "t_usize",
        builder.return_(kit.val(builder.field(state_field("effs"), "len"), "t_usize")),
    )
    kit.dep(
        statements,
        "ed_id",
        ["ed", "i"],
        ["ed_ref", "t_usize"],
        "t_i32",
        builder.return_(kit.m(state_field("effs"), "id_at", use("i"))),
    )
    # The extent of what a component draws: an accumulating rectangle, none until a point joins it.
    kit.dep(
        statements,
        "ed_extent",
        ["ed"],
        ["ed_ref"],
        "rect_opt_t",
        builder.sequence(
            builder.let("x0", kit.f64(1e300)),
            builder.let("y0", kit.f64(1e300)),
            builder.let("x1", kit.f64(-1e300)),
            builder.let("y1", kit.f64(-1e300)),
            builder.let("any", kit.b(False)),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                kit.call("ed_count", use("ed")),
                "strokes",
                with_spline(
                    kit.call("ed_id", use("ed"), use("i")),
                    "ref",
                    kit.for_(
                        "n",
                        kit.num(0, "t_usize"),
                        spline_call("sp_count", use("sp")),
                        "nodes",
                        builder.module_builder.set(use("any"), kit.b(True)),
                        builder.module_builder.set(
                            use("x0"), kit.fmin(use("x0"), node_field(use("sp"), "x", use("n")))
                        ),
                        builder.module_builder.set(
                            use("x1"), kit.fmax(use("x1"), node_field(use("sp"), "x", use("n")))
                        ),
                        builder.module_builder.set(
                            use("y0"), kit.fmin(use("y0"), node_field(use("sp"), "y", use("n")))
                        ),
                        builder.module_builder.set(
                            use("y1"), kit.fmax(use("y1"), node_field(use("sp"), "y", use("n")))
                        ),
                    ),
                ),
            ),
            builder.return_(
                kit.if_else(
                    use("any"),
                    kit.call(
                        "rect_opt_some",
                        kit.make("rect_t", x0=use("x0"), y0=use("y0"), x1=use("x1"), y1=use("y1")),
                    ),
                    kit.call("rect_opt_none", builder.tuple()),
                )
            ),
        ),
    )

    def node_value(spline, i, what, field):
        """The place of a fixed node value: a column or the geometry."""
        return node_field(spline, field if what == "col" else "geom", i)

    # The edit of stroke `id` (section `sec` of the store `st`) read into `sp` (1), or 0 when it has none.
    kit.dep(
        statements,
        "ed_read",
        ["st", "sec", "id", "sp"],
        ["st_sref", "sec_t", "t_i32", "spline_mut"],
        "t_bool",
        builder.match_of(
            state_call("st_get", use("st"), use("sec"), use("id")),
            "text",
            None,
            entry(
                "some",
                builder.sequence(
                    spline_call("sp_clear", use("sp")),
                    builder.let("p", json_call("jp_new", use("text"))),
                    *read_object(
                        kit,
                        builder,
                        json_call,
                        use("p"),
                        [
                            (
                                text_string("k_n"),
                                read_array(
                                    kit,
                                    builder,
                                    use("p"),
                                    "nodes",
                                    "array_begin",
                                    # a node: the fixed values, the interpolations, the channel values
                                    builder.let("i", spline_call("sp_push", use("sp"))),
                                    *[
                                        (
                                            expect(
                                                kit,
                                                builder,
                                                use("p"),
                                                "string",
                                                kit.set(
                                                    node_value(use("sp"), use("i"), what, field),
                                                    spline_call("sp_geom_of_name", use("ev")),
                                                ),
                                            )
                                            if what == "geom"
                                            else expect(
                                                kit,
                                                builder,
                                                use("p"),
                                                "number",
                                                kit.set(
                                                    node_value(use("sp"), use("i"), what, field),
                                                    json_call("jr_num", use("ev")),
                                                ),
                                            )
                                        )
                                        for what, field in NODE_FIXED
                                    ],
                                    kit.for_(
                                        "c",
                                        kit.num(0, "t_usize"),
                                        channel_count(use("sp")),
                                        "interps",
                                        expect(
                                            kit,
                                            builder,
                                            use("p"),
                                            "string",
                                            kit.set(
                                                interpolation_place(use("sp"), use("i"), use("c")),
                                                spline_call("sp_interp_of_name", use("ev")),
                                            ),
                                        ),
                                    ),
                                    kit.for_(
                                        "c",
                                        kit.num(0, "t_usize"),
                                        channel_count(use("sp")),
                                        "values",
                                        expect(
                                            kit,
                                            builder,
                                            use("p"),
                                            "number",
                                            kit.set(
                                                channel_place(use("sp"), use("i"), use("c")),
                                                json_call("jr_num", use("ev")),
                                            ),
                                        ),
                                    ),
                                    expect(kit, builder, use("p"), "array_end"),
                                ),
                            )
                        ],
                    ),
                    kit.ret(kit.b(True)),
                ),
            ),
            entry("none", kit.ret(kit.b(False))),
        ),
    )
    kit.dep(
        statements,
        "ed_write",
        ["ed", "sm", "id"],
        ["ed_mut", "sm_sref", "t_i32"],
        "t_void",
        with_spline(
            use("id"),
            "ref",
            builder.let("w", json_call("jw_new", kit.call("bytes_new", builder.tuple()))),
            json_call("jw_object_begin", use("w")),
            json_call("jw_key", use("w"), text_string("k_a")),
            json_call("jw_num", use("w"), smooth_call("sm_amount", use("sm"), use("id"))),
            json_call("jw_key", use("w"), text_string("k_n")),
            json_call("jw_array_begin", use("w")),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                spline_call("sp_count", use("sp")),
                "nodes",
                json_call("jw_array_begin", use("w")),
                *[
                    (
                        json_call(
                            "jw_string",
                            use("w"),
                            spline_call("sp_geom_name", node_value(use("sp"), use("i"), what, field)),
                        )
                        if what == "geom"
                        else json_call("jw_num", use("w"), node_value(use("sp"), use("i"), what, field))
                    )
                    for what, field in NODE_FIXED
                ],
                kit.for_(
                    "c",
                    kit.num(0, "t_usize"),
                    channel_count(use("sp")),
                    "interps",
                    json_call(
                        "jw_string",
                        use("w"),
                        spline_call("sp_interp_name", interpolation_place(use("sp"), use("i"), use("c"))),
                    ),
                ),
                kit.for_(
                    "c",
                    kit.num(0, "t_usize"),
                    channel_count(use("sp")),
                    "values",
                    json_call("jw_num", use("w"), channel_place(use("sp"), use("i"), use("c"))),
                ),
                json_call("jw_array_end", use("w")),
            ),
            json_call("jw_array_end", use("w")),
            json_call("jw_object_end", use("w")),
            state_call("st_put", state_field("st"), state_field("sec"), use("id"), written(builder, use("w"))),
        ),
    )

    def enum_at(option):
        """The variant a select's index names (`opt`, an enumeration's `of_index`: the select's options are the
        variants, in order)."""
        return builder.match_of(option, "__v", None, entry("some", use("__v")), entry("none", trap(builder)))

    def select_reference(name):
        """A select control's element (a reference): the state's `<name>_sel`."""
        return builder.module_builder.as_(state_field(name + "_sel"), kit.lo("select_ref"))

    def with_selected(none, *body):
        """A statement running `body` with `stroke` and `node` the selection, `none` when there is none."""
        return builder.match_of(
            state_field("sel"),
            "__sel",
            None,
            entry("none", none),
            entry(
                "some",
                builder.sequence(
                    builder.let("stroke", builder.field(use("__sel"), "stroke")),
                    builder.let("node", builder.field(use("__sel"), "node")),
                    *body,
                ),
            ),
        )

    def select_node(stroke, node):
        return kit.set(state_field("sel"), kit.call("sel_opt_some", kit.make("sel_t", stroke=stroke, node=node)))

    def clear_selection():
        return kit.set(state_field("sel"), kit.call("sel_opt_none"))

    kit.dep(
        statements,
        "ed_show",
        ["ed"],
        ["ed_ref"],
        "t_void",
        builder.sequence(
            *descriptor_at(state_field("active")),
            ui_call("text", state_field("label"), descriptor_field("name")),
            with_selected(
                kit.ret(),
                with_spline(
                    use("stroke"),
                    "ref",
                    ui_call(
                        "set_selected",
                        select_reference("geom"),
                        spline_call("sp_geom_index", node_field(use("sp"), "geom", use("node"))),
                    ),
                    ui_call(
                        "set_selected",
                        select_reference("interp"),
                        spline_call(
                            "sp_interp_index", interpolation_place(use("sp"), use("node"), descriptor_field("slot"))
                        ),
                    ),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "ed_sync",
        ["ed", "sm"],
        ["ed_mut", "sm_sref"],
        "t_void",
        builder.sequence(
            # edited strokes rebuild
            kit.for_(
                "c",
                kit.num(0, "t_usize"),
                state_call("st_changed_count", state_field("st"), state_field("sec")),
                "changed",
                builder.let("cid", state_call("st_changed_at", state_field("st"), state_field("sec"), use("c"))),
                kit.if_(
                    kit.call("ed_has", use("ed"), use("cid")),
                    with_effective(
                        use("cid"),
                        "mut",
                        kit.set(builder.field(use("ea"), "fit_stamp"), kit.call("opt_i32_none")),
                    ),
                ),
            ),
            state_call("st_changed_clear", state_field("st"), state_field("sec")),
            # strokes the smoothing layer no longer fits go (from the end: the positions shift)
            builder.sequence(
                builder.let("effs", kit.mut(state_field("effs"), "effs")),
                builder.let("i", kit.num(builder.field(use("effs"), "len"), "t_usize")),
                kit.loop(
                    "gone",
                    kit.if_(kit.le(use("i"), builder.number(0)), kit.brk("gone")),
                    assign("i", kit.sub(use("i"), builder.number(1))),
                    builder.let("gid", kit.m(use("effs"), "id_at", use("i"))),
                    kit.if_(
                        kit.not_(smooth_call("sm_has", use("sm"), use("gid"))),
                        builder.sequence(builder.let("was", kit.m(use("effs"), "remove", use("gid")))),
                        kit.set(state_field("version"), kit.add(state_field("version"), builder.number(1))),
                    ),
                ),
            ),
            kit.for_(
                "s",
                kit.num(0, "t_usize"),
                smooth_call("sm_count", use("sm")),
                "fits",
                builder.let("id", smooth_call("sm_id", use("sm"), use("s"))),
                kit.if_(
                    kit.not_(kit.call("ed_has", use("ed"), use("id"))),
                    kit.m(
                        state_field("effs"),
                        "put",
                        builder.tuple(
                            use("id"),
                            kit.call(
                                "eff_make",
                                builder.record(
                                    entry("id", use("id")),
                                    entry("fit_stamp", kit.call("opt_i32_none")),
                                    entry("own", kit.b(False)),
                                    # the channel count is the fit's (a descriptor may span two channels)
                                    entry("sp", spline_call("sp_new", smooth_call("sm_nch", use("sm")))),
                                    entry("segs", spline_call("segs_new")),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let("fs", smooth_call("sm_stamp", use("sm"), use("s"))),
                with_effective(
                    use("id"),
                    "mut",
                    builder.match_of(
                        builder.field(use("ea"), "fit_stamp"),
                        "efs",
                        None,
                        entry("some", kit.if_(kit.eq(use("efs"), use("fs")), kit.cont("fits"))),
                        entry("none", builder.sequence()),
                    ),
                    kit.set(builder.field(use("ea"), "fit_stamp"), kit.call("opt_i32_some", use("fs"))),
                    kit.set(
                        builder.field(use("ea"), "own"),
                        kit.call(
                            "ed_read",
                            state_field("st"),
                            state_field("sec"),
                            use("id"),
                            builder.field(use("ea"), "sp"),
                        ),
                    ),
                    kit.if_(
                        kit.not_(builder.field(use("ea"), "own")),
                        # the smoothing layer's fit, borrowed through its map (its reader held)
                        builder.sequence(
                            *component.guarded(builder, kit, "sm", use("sm"), "smr", "ref"),
                            builder.match_of(
                                kit.m(builder.field(use("smr"), "fits"), "get", use("id")),
                                "fpl",
                                None,
                                entry(
                                    "some",
                                    spline_call(
                                        "sp_copy",
                                        builder.field(use("ea"), "sp"),
                                        builder.field(kit.ref(kit.at(use("fpl"), 0), "fit"), "sp"),
                                    ),
                                ),
                                entry("none", trap(builder)),
                            ),
                        ),
                    ),
                    spline_call("sp_prepare", builder.field(use("ea"), "sp"), builder.field(use("ea"), "segs")),
                ),
                kit.set(state_field("version"), kit.add(state_field("version"), builder.number(1))),
            ),
            # the selection follows
            with_selected(
                builder.sequence(),
                kit.if_else(
                    kit.not_(kit.call("ed_has", use("ed"), use("stroke"))),
                    clear_selection(),
                    builder.sequence(
                        builder.let("sn", kit.num(0, "t_usize")),
                        with_spline(
                            use("stroke"),
                            "ref",
                            builder.module_builder.set(use("sn"), spline_call("sp_count", use("sp"))),
                        ),
                        kit.if_(
                            kit.ge(use("node"), use("sn")),
                            kit.if_else(
                                kit.eq(use("sn"), builder.number(0)),
                                clear_selection(),
                                select_node(use("stroke"), kit.sub(use("sn"), builder.number(1))),
                            ),
                        ),
                    ),
                ),
            ),
            kit.call("ed_show", use("ed")),
        ),
    )
    kit.dep(
        statements,
        "ed_stale",
        ["ed", "sm"],
        ["ed_mut", "sm_sref"],
        "t_void",
        builder.sequence(
            builder.let("i", kit.num(0, "t_usize")),
            kit.loop(
                "entries",
                kit.if_(
                    kit.ge(use("i"), state_call("st_count", state_field("st"), state_field("sec"))), kit.brk("entries")
                ),
                builder.let("id", state_call("st_id_at", state_field("st"), state_field("sec"), use("i"))),
                builder.let("text", state_call("st_text_at", state_field("st"), state_field("sec"), use("i"))),
                builder.let("p", json_call("jp_new", use("text"))),
                builder.let("base", f64(0)),
                *read_object(
                    kit,
                    builder,
                    json_call,
                    use("p"),
                    [
                        (
                            text_string("k_a"),
                            [
                                expect(
                                    kit,
                                    builder,
                                    use("p"),
                                    "number",
                                    builder.module_builder.set(use("base"), json_call("jr_num", use("ev"))),
                                )
                            ],
                        )
                    ],
                ),
                kit.if_(
                    kit.or_(
                        kit.not_(smooth_call("sm_has", use("sm"), use("id"))),
                        kit.ne(use("base"), smooth_call("sm_amount", use("sm"), use("id"))),
                    ),
                    state_call("st_del", state_field("st"), state_field("sec"), use("id")),
                    kit.cont("entries"),
                ),
                assign("i", kit.add(use("i"), builder.number(1))),
            ),
        ),
    )

    # --- controls ---
    def edit_selection(*body):
        """Statements over the selected node (`ea` its edit record, `sp` its spline), then the spline re-prepared and
        the edit written (over the smoothing layer `sm`); false when nothing is selected, else true.
        """
        return with_selected(
            kit.ret(kit.b(False)),
            with_spline(
                use("stroke"),
                "mut",
                *body,
                spline_call("sp_prepare", use("sp"), builder.field(use("ea"), "segs")),
            ),
            kit.call("ed_write", use("ed"), use("sm"), use("stroke")),
            kit.ret(kit.b(True)),
        )

    kit.dep(
        statements,
        "ed_on_geom",
        ["ed", "sm"],
        ["ed_mut", "sm_sref"],
        "t_bool",
        edit_selection(
            kit.set(
                node_field(use("sp"), "geom", use("node")),
                enum_at(spline_call("geom_of_index", ui_call("selected", select_reference("geom")))),
            )
        ),
    )
    kit.dep(
        statements,
        "ed_on_interp",
        ["ed", "sm"],
        ["ed_mut", "sm_sref"],
        "t_bool",
        edit_selection(
            *descriptor_at(state_field("active")),
            builder.let(
                "mode",
                enum_at(spline_call("interp_of_index", ui_call("selected", select_reference("interp")))),
            ),
            kit.set(interpolation_place(use("sp"), use("node"), descriptor_field("slot")), use("mode")),
            # a 2D value's second slot goes along
            kit.if_(
                kit.eq(descriptor_field("kind"), channel_kind_constant("point")),
                kit.set(
                    interpolation_place(use("sp"), use("node"), kit.add(descriptor_field("slot"), builder.number(1))),
                    use("mode"),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "ed_on_reset",
        ["ed"],
        ["ed_mut"],
        "t_bool",
        with_selected(
            kit.ret(kit.b(False)),
            state_call("st_del", state_field("st"), state_field("sec"), use("stroke")),
            kit.ret(kit.b(True)),
        ),
    )

    # The controls' closures (editor-ui's `ev_cb`): each owns a share of the layer's state (and of the smoothing
    # layer's, which writing an edit reads) and of the editor's callable, and runs its handler (the state's writer
    # held); when it changed the document the editor's `changed` gets the event (the state released: the editor
    # reads the layer again), else the event is released.
    for name, handler, with_smooth in [
        ("geom_make", "ed_on_geom", True),
        ("interp_make", "ed_on_interp", True),
        ("reset_make", "ed_on_reset", False),
    ]:
        captured = builder.field(builder.use("self"), "ed")
        handled = (
            kit.call(handler, use("ed"), builder.field(builder.use("self"), "sm"))
            if with_smooth
            else kit.call(handler, use("ed"))
        )
        handler_call = builder.module_builder.labeled(
            "__hd",
            builder.sequence(
                *component.guarded(builder, kit, "ed", captured, "ed"),
                builder.module_builder.return_to("__hd", handled),
            ),
        )
        captures = (
            [entry("ed", builder.use("ed_t"))]
            + ([entry("sm", builder.use("sm_t"))] if with_smooth else [])
            + [entry("chg", builder.use("chg_t"))]
        )
        statements.append(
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
                                    kit.if_else(
                                        handler_call,
                                        component.notify(
                                            builder,
                                            kit,
                                            "chg",
                                            builder.field(builder.use("self"), "chg"),
                                            kit.m(builder.use("arg"), "move", builder.tuple()),
                                        ),
                                        builder.sequence(
                                            builder.let(
                                                "released",
                                                kit.m(builder.use("arg"), "move", builder.tuple()),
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

    def closure(name, with_smooth=True):
        """An owned closure owning a share of the layer's state (and of the smoothing layer's, `sm`) and of the
        editor's callable (in `ed_new`)."""
        extra = [("sm", component.share(builder, kit, "sm", use("sm")))] if with_smooth else []
        return component.notifying_closure(builder, kit, name, "ed", extra)

    def select_element(text, name, options):
        """Statements making the select `name`'s element with `options` in `parent`, bound as `<name>_sel` (the
        state's field)."""
        return [
            builder.let(name + "_sel", ui_call("select_el", use("parent"), text_string(text))),
            *[ui_call("option", use(name + "_sel"), text_string(option)) for option in options],
        ]

    def select_listener(name):
        """The select `name`'s change listener (its closure), bound as `<name>_l` (the component's)."""
        return builder.let(
            name + "_l",
            ui_call("listen_change", state_field(name + "_sel"), closure(name + "_make")),
        )

    kit.dep(
        statements,
        "ed_new",
        ["st", "key", "chans", "parent", "sm", "changed"],
        ["st_sref", "str_t", "chds_t", "node_ref", "sm_sref", "ev_cb_t"],
        "edc_t",
        builder.sequence(
            builder.let("label", ui_call("el", use("parent"), text_string("t_div"), text_string("c_status"))),
            *select_element("t_geom", "geom", ["g%d" % i for i in range(len(GEOMETRIES))]),
            *select_element("t_interp", "interp", ["i%d" % i for i in range(len(INTERPOLATIONS))]),
            builder.let("sec", state_call("st_section", use("st"), use("key"))),
            builder.let(
                "chg_o", component.shared_value(builder, kit, "chg", kit.m(use("changed"), "move", builder.tuple()))
            ),
            builder.let(
                "ed_o",
                component.shared_new(
                    builder,
                    kit,
                    "ed",
                    [
                        # the component is an owner of the shared store
                        ("st", state_call("st_share", use("st"))),
                        ("sec", use("sec")),
                        ("chans", kit.m(use("chans"), "move", builder.tuple())),
                        ("effs", kit.call("effs_new", builder.tuple())),
                        ("smp", spline_call("samples_new")),
                        ("sel", kit.call("sel_opt_none")),
                        ("active", kit.num(0, "t_usize")),
                        ("drag", kit.call("drag_opt_none")),
                        ("label", kit.m(use("label"), "move", builder.tuple())),
                        ("geom_sel", kit.m(use("geom_sel"), "move", builder.tuple())),
                        ("interp_sel", kit.m(use("interp_sel"), "move", builder.tuple())),
                        ("version", kit.i32(0)),
                    ],
                ),
            ),
            # the controls' listeners and the button, each with a closure sharing the state (the selects reached
            # under the state's writer, which ends with the block), then the component record once
            builder.let(
                "ctl",
                component.made_under(
                    builder,
                    kit,
                    "ed",
                    use("ed_o"),
                    "ed",
                    "edctl_t",
                    ["geom_l", "interp_l", "reset"],
                    select_listener("geom"),
                    select_listener("interp"),
                    builder.let(
                        "reset",
                        ui_call(
                            "button", use("parent"), text_string("t_reset"), closure("reset_make", with_smooth=False)
                        ),
                    ),
                ),
            ),
            builder.return_(
                kit.call(
                    "edc_make",
                    builder.record(
                        *[entry(field, builder.field(use("ctl"), field)) for field in ["geom_l", "interp_l", "reset"]],
                        entry("state", kit.m(use("ed_o"), "move", builder.tuple())),
                        entry("chg", kit.m(use("chg_o"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )

    # --- channel widgets ---
    # The point the channel `ch`'s widget ends at, for node `i` of `sp` (into `hx`, `hy`).
    def widget_end(spline, i):
        kind = descriptor_field("kind")
        slot = descriptor_field("slot")
        scale = descriptor_field("scale")
        first_value = channel_place(spline, i, slot)
        second_value = channel_place(spline, i, kit.add(slot, builder.number(1)))
        radians = kit.mul(first_value, builder.number(0.017453292519943295))
        return [
            builder.let(
                "hx",
                builder.match_of(
                    kind,
                    "_",
                    None,
                    entry("radius", kit.add(node_field(spline, "x", i), kit.mul(first_value, scale))),
                    entry("angle", kit.add(node_field(spline, "x", i), kit.mul(math_call("m_cos", radians), scale))),
                    entry("point", kit.add(node_field(spline, "x", i), kit.mul(first_value, scale))),
                ),
            ),
            builder.let(
                "hy",
                builder.match_of(
                    kind,
                    "_",
                    None,
                    entry("radius", builder.module_builder.as_(node_field(spline, "y", i), kit.lo("t_f64"))),
                    entry("angle", kit.add(node_field(spline, "y", i), kit.mul(math_call("m_sin", radians), scale))),
                    entry("point", kit.add(node_field(spline, "y", i), kit.mul(second_value, scale))),
                ),
            ),
        ]

    def hit(point_x, point_y):
        return kit.lt(math_call("m_hypot", kit.sub(point_x, use("wx")), kit.sub(point_y, use("wy"))), use("tol"))

    def bezier_before(spline, node):
        """Whether `node` has a segment before it, a Bézier one (`and_` short-circuits: the index is read only when
        there is one)."""
        return kit.and_(
            kit.gt(node, builder.number(0)),
            kit.eq(node_field(spline, "geom", kit.sub(node, builder.number(1))), bezier()),
        )

    def bezier_after(spline, node):
        return kit.and_(
            kit.lt(node, kit.sub(spline_call("sp_count", spline), builder.number(1))),
            kit.eq(node_field(spline, "geom", node), bezier()),
        )

    def handle(spline, i, which):
        """The in (`which` "i") or out ("o") handle point of node `i`."""
        return [
            kit.add(node_field(spline, "x", i), node_field(spline, "h" + which + "x", i)),
            kit.add(node_field(spline, "y", i), node_field(spline, "h" + which + "y", i)),
        ]

    kit.dep(
        statements,
        "ed_pointer",
        ["ed", "sm", "cv", "ptr"],
        ["ed_mut", "sm_sref", "cv_sref", "pointer_t"],
        "t_bool",
        builder.sequence(
            builder.let("kind", builder.field(use("ptr"), "kind")),
            builder.let("wx", builder.field(use("ptr"), "x")),
            builder.let("wy", builder.field(use("ptr"), "y")),
            builder.let("tol", kit.div(builder.number(HIT_PIXELS), canvas_call("cv_scale", use("cv")))),
            kit.if_(
                kit.eq(use("kind"), constant(builder, kit, "pkind", "down")),
                kit.if_(kit.ne(builder.field(use("ptr"), "button"), builder.number(0)), kit.ret(kit.b(False))),
                kit.set(state_field("drag"), kit.call("drag_opt_none")),
                # the selected node's widgets first
                with_selected(
                    builder.sequence(),
                    with_spline(
                        use("stroke"),
                        "ref",
                        *descriptor_at(state_field("active")),
                        *widget_end(use("sp"), use("node")),
                        kit.if_(
                            hit(use("hx"), use("hy")),
                            drag_start("channel", kit.b(False)),
                            kit.ret(kit.b(False)),
                        ),
                        kit.if_(
                            bezier_before(use("sp"), use("node")),
                            kit.if_(
                                hit(*handle(use("sp"), use("node"), "i")),
                                drag_start("handle_in", kit.b(False)),
                                kit.ret(kit.b(False)),
                            ),
                        ),
                        kit.if_(
                            bezier_after(use("sp"), use("node")),
                            kit.if_(
                                hit(*handle(use("sp"), use("node"), "o")),
                                drag_start("handle_out", kit.b(False)),
                                kit.ret(kit.b(False)),
                            ),
                        ),
                    ),
                ),
                # then the nodes, the selected stroke's first
                builder.let("best", f64(1e300)),
                builder.let("found", kit.b(False)),
                builder.let("bs", kit.i32(0)),
                builder.let("bn", kit.num(0, "t_usize")),
                kit.for_(
                    "i",
                    kit.num(0, "t_usize"),
                    kit.call("ed_count", use("ed")),
                    "strokes",
                    builder.let("id", kit.call("ed_id", use("ed"), use("i"))),
                    with_spline(
                        use("id"),
                        "ref",
                        builder.match_of(
                            spline_call("sp_nearest_node", use("sp"), use("wx"), use("wy")),
                            "ni",
                            None,
                            entry("none", kit.cont("strokes")),
                            entry(
                                "some",
                                builder.sequence(
                                    builder.let(
                                        "d",
                                        math_call(
                                            "m_hypot",
                                            kit.sub(node_field(use("sp"), "x", use("ni")), use("wx")),
                                            kit.sub(node_field(use("sp"), "y", use("ni")), use("wy")),
                                        ),
                                    ),
                                    with_selected(
                                        builder.sequence(),
                                        kit.if_(
                                            kit.eq(use("id"), use("stroke")),
                                            assign("d", kit.mul(use("d"), builder.number(0.5))),
                                        ),
                                    ),
                                    kit.if_(
                                        kit.lt(use("d"), use("best")),
                                        assign("best", use("d")),
                                        assign("found", kit.b(True)),
                                        assign("bs", use("id")),
                                        assign("bn", use("ni")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                kit.if_(
                    kit.and_(use("found"), kit.lt(use("best"), use("tol"))),
                    builder.let("again", kit.b(False)),
                    with_selected(
                        builder.sequence(),
                        assign(
                            "again",
                            kit.and_(kit.eq(use("bs"), use("stroke")), kit.eq(use("bn"), use("node"))),
                        ),
                    ),
                    select_node(use("bs"), use("bn")),
                    drag_start("node", use("again")),
                    smooth_call("sm_select", use("sm"), kit.call("opt_i32_some", use("bs"))),
                    kit.call("ed_show", use("ed")),
                    kit.ret(kit.b(False)),
                ),
                clear_selection(),
                smooth_call("sm_select", use("sm"), kit.call("opt_i32_none")),
                kit.ret(kit.b(False)),
            ),
            builder.match_of(
                state_field("drag"),
                "dg",
                None,
                entry("none", kit.ret(kit.b(False))),
                entry(
                    "some",
                    builder.sequence(
                        # the drag moved once it left the tolerance around its start
                        builder.let(
                            "moved",
                            kit.or_(
                                builder.field(use("dg"), "moved"),
                                kit.gt(
                                    math_call(
                                        "m_hypot",
                                        kit.sub(use("wx"), builder.field(use("dg"), "down_x")),
                                        kit.sub(use("wy"), builder.field(use("dg"), "down_y")),
                                    ),
                                    kit.mul(use("tol"), builder.number(0.25)),
                                ),
                            ),
                        ),
                        kit.if_(
                            kit.and_(use("moved"), kit.not_(builder.field(use("dg"), "moved"))),
                            kit.set(
                                state_field("drag"),
                                kit.call(
                                    "drag_opt_some",
                                    kit.make(
                                        "dragging_t",
                                        kind=builder.field(use("dg"), "kind"),
                                        down_x=builder.field(use("dg"), "down_x"),
                                        down_y=builder.field(use("dg"), "down_y"),
                                        moved=kit.b(True),
                                        again=builder.field(use("dg"), "again"),
                                    ),
                                ),
                            ),
                        ),
                        with_selected(
                            builder.sequence(),
                            builder.let("n", use("node")),
                            kit.if_(
                                use("moved"),
                                with_spline(
                                    use("stroke"),
                                    "mut",
                                    builder.match_of(
                                        builder.field(use("dg"), "kind"),
                                        "_",
                                        None,
                                        entry(
                                            "node",
                                            builder.sequence(
                                                kit.set(node_field(use("sp"), "x", use("n")), use("wx")),
                                                kit.set(node_field(use("sp"), "y", use("n")), use("wy")),
                                            ),
                                        ),
                                        entry(
                                            "handle_in",
                                            builder.sequence(
                                                kit.set(
                                                    node_field(use("sp"), "hix", use("n")),
                                                    kit.sub(
                                                        use("wx"),
                                                        node_field(use("sp"), "x", use("n")),
                                                    ),
                                                ),
                                                kit.set(
                                                    node_field(use("sp"), "hiy", use("n")),
                                                    kit.sub(
                                                        use("wy"),
                                                        node_field(use("sp"), "y", use("n")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        entry(
                                            "handle_out",
                                            builder.sequence(
                                                kit.set(
                                                    node_field(use("sp"), "hox", use("n")),
                                                    kit.sub(
                                                        use("wx"),
                                                        node_field(use("sp"), "x", use("n")),
                                                    ),
                                                ),
                                                kit.set(
                                                    node_field(use("sp"), "hoy", use("n")),
                                                    kit.sub(
                                                        use("wy"),
                                                        node_field(use("sp"), "y", use("n")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        entry(
                                            "channel",
                                            builder.sequence(
                                                *descriptor_at(state_field("active")),
                                                builder.let(
                                                    "dx",
                                                    kit.div(
                                                        kit.sub(
                                                            use("wx"),
                                                            node_field(use("sp"), "x", use("n")),
                                                        ),
                                                        descriptor_field("scale"),
                                                    ),
                                                ),
                                                builder.let(
                                                    "dy",
                                                    kit.div(
                                                        kit.sub(
                                                            use("wy"),
                                                            node_field(use("sp"), "y", use("n")),
                                                        ),
                                                        descriptor_field("scale"),
                                                    ),
                                                ),
                                                builder.match_of(
                                                    descriptor_field("kind"),
                                                    "_",
                                                    None,
                                                    entry(
                                                        "radius",
                                                        kit.set(
                                                            channel_place(
                                                                use("sp"),
                                                                use("n"),
                                                                descriptor_field("slot"),
                                                            ),
                                                            math_call(
                                                                "m_hypot",
                                                                use("dx"),
                                                                use("dy"),
                                                            ),
                                                        ),
                                                    ),
                                                    entry(
                                                        "angle",
                                                        kit.set(
                                                            channel_place(
                                                                use("sp"),
                                                                use("n"),
                                                                descriptor_field("slot"),
                                                            ),
                                                            kit.mul(
                                                                math_call(
                                                                    "m_atan2",
                                                                    use("dy"),
                                                                    use("dx"),
                                                                ),
                                                                builder.number(57.29577951308232),
                                                            ),
                                                        ),
                                                    ),
                                                    entry(
                                                        "point",
                                                        builder.sequence(
                                                            kit.set(
                                                                channel_place(
                                                                    use("sp"),
                                                                    use("n"),
                                                                    descriptor_field("slot"),
                                                                ),
                                                                use("dx"),
                                                            ),
                                                            kit.set(
                                                                channel_place(
                                                                    use("sp"),
                                                                    use("n"),
                                                                    kit.add(
                                                                        descriptor_field("slot"),
                                                                        builder.number(1),
                                                                    ),
                                                                ),
                                                                use("dy"),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    spline_call("sp_prepare", use("sp"), builder.field(use("ea"), "segs")),
                                ),
                                kit.set(state_field("version"), kit.add(state_field("version"), builder.number(1))),
                            ),
                        ),
                        kit.if_(
                            kit.ne(use("kind"), constant(builder, kit, "pkind", "up")),
                            kit.ret(kit.b(False)),
                        ),
                        kit.set(state_field("drag"), kit.call("drag_opt_none")),
                        kit.if_(
                            use("moved"),
                            with_selected(
                                builder.sequence(),
                                kit.call("ed_write", use("ed"), use("sm"), use("stroke")),
                            ),
                            kit.ret(kit.b(True)),
                        ),
                        # a click on the selected node: the next channel
                        kit.if_(
                            kit.and_(
                                kit.eq(builder.field(use("dg"), "kind"), drag_kind_constant("node")),
                                builder.field(use("dg"), "again"),
                            ),
                            kit.set(
                                state_field("active"),
                                kit.rem(
                                    kit.add(state_field("active"), builder.number(1)),
                                    builder.field(state_field("chans"), "len"),
                                ),
                            ),
                            kit.call("ed_show", use("ed")),
                        ),
                        kit.ret(kit.b(False)),
                    ),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "ed_insert",
        ["ed", "sm", "cv", "ptr"],
        ["ed_mut", "sm_sref", "cv_sref", "pointer_t"],
        "t_bool",
        builder.sequence(
            builder.let("wx", builder.field(use("ptr"), "x")),
            builder.let("wy", builder.field(use("ptr"), "y")),
            builder.let("tol", kit.div(builder.number(HIT_PIXELS), canvas_call("cv_scale", use("cv")))),
            # the nearest point of any stroke's curve
            builder.let("best", f64(1e300)),
            builder.let("found", kit.b(False)),
            builder.let("bid", kit.i32(0)),
            builder.let("bsi", kit.num(0, "t_usize")),
            builder.let("bu", f64(0)),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                kit.call("ed_count", use("ed")),
                "strokes",
                builder.let("id", kit.call("ed_id", use("ed"), use("i"))),
                with_spline(
                    use("id"),
                    "ref",
                    builder.let("segs", kit.ref(builder.field(use("ea"), "segs"), "segs")),
                    builder.match_of(
                        spline_call("sp_nearest_seg", use("segs"), use("wx"), use("wy")),
                        "near",
                        None,
                        entry("none", builder.sequence()),
                        entry(
                            "some",
                            builder.sequence(
                                builder.let(
                                    "pt",
                                    spline_call(
                                        "sp_point",
                                        use("segs"),
                                        builder.field(use("near"), "seg"),
                                        builder.field(use("near"), "u"),
                                    ),
                                ),
                                builder.let(
                                    "d",
                                    math_call(
                                        "m_hypot",
                                        kit.sub(builder.field(use("pt"), "x"), use("wx")),
                                        kit.sub(builder.field(use("pt"), "y"), use("wy")),
                                    ),
                                ),
                                kit.if_(
                                    kit.lt(use("d"), use("best")),
                                    builder.module_builder.set(use("best"), use("d")),
                                    builder.module_builder.set(use("found"), kit.b(True)),
                                    builder.module_builder.set(use("bid"), use("id")),
                                    builder.module_builder.set(use("bsi"), builder.field(use("near"), "seg")),
                                    builder.module_builder.set(use("bu"), builder.field(use("near"), "u")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            kit.if_(kit.not_(kit.and_(use("found"), kit.lt(use("best"), use("tol")))), kit.ret(kit.b(False))),
            with_spline(
                use("bid"),
                "mut",
                builder.let("segs", kit.mut(builder.field(use("ea"), "segs"), "segs")),
                spline_call("sp_split", use("sp"), use("segs"), use("bsi"), use("bu")),
                spline_call("sp_prepare", use("sp"), use("segs")),
                select_node(use("bid"), kit.add(use("bsi"), builder.number(1))),
            ),
            smooth_call("sm_select", use("sm"), kit.call("opt_i32_some", use("bid"))),
            kit.call("ed_write", use("ed"), use("sm"), use("bid")),
            kit.call("ed_show", use("ed")),
            kit.ret(kit.b(True)),
        ),
    )
    kit.dep(
        statements,
        "ed_key",
        ["ed", "sm", "ev"],
        ["ed_mut", "sm_sref", "key_ref"],
        "t_bool",
        builder.sequence(
            builder.let("key", ui_call("key", use("ev"))),
            builder.let("name", kit.bytes_str(use("key"))),
            kit.if_(
                kit.not_(
                    kit.or_(
                        kit.lib("types", "str_eq", use("name"), kit.sconst("t_delete")),
                        kit.lib("types", "str_eq", use("name"), kit.sconst("t_backspace")),
                    )
                ),
                kit.ret(kit.b(False)),
            ),
            with_selected(
                kit.ret(kit.b(False)),
                with_spline(
                    use("stroke"),
                    "mut",
                    kit.if_(kit.le(spline_call("sp_count", use("sp")), builder.number(2)), kit.ret(kit.b(False))),
                    spline_call("sp_remove", use("sp"), use("node")),
                    kit.if_(
                        kit.gt(use("node"), builder.number(0)),
                        select_node(use("stroke"), kit.sub(use("node"), builder.number(1))),
                    ),
                    spline_call("sp_prepare", use("sp"), builder.field(use("ea"), "segs")),
                ),
                kit.call("ed_write", use("ed"), use("sm"), use("stroke")),
                kit.call("ed_show", use("ed")),
                ui_call("prevent", use("ev")),
                kit.ret(kit.b(True)),
            ),
        ),
    )
    kit.dep(
        statements, "ed_version", ["ed"], ["ed_ref"], "t_i32", builder.return_(kit.val(state_field("version"), "t_i32"))
    )

    # --- drawing ---
    # A channel's glyph at (x, y) for the values `v0` (the channel's slot) and `v1` (the next).
    kit.dep(
        statements,
        "ed_glyph",
        ["cv", "ch", "x", "y", "v0", "v1"],
        ["cv_sref", "chd_ref", "t_f64", "t_f64", "t_f64", "t_f64"],
        "t_void",
        builder.sequence(
            builder.let("scale", descriptor_field("scale")),
            builder.match_of(
                descriptor_field("kind"),
                "_",
                None,
                entry(
                    "radius",
                    canvas_call(
                        "cv_circle",
                        use("cv"),
                        use("x"),
                        use("y"),
                        kit.fmax(kit.mul(kit.fabs(use("v0")), use("scale")), builder.number(0.01)),
                        kit.b(False),
                    ),
                ),
                entry(
                    "angle",
                    builder.sequence(
                        builder.let("rad", kit.mul(use("v0"), builder.number(0.017453292519943295))),
                        canvas_call(
                            "cv_line",
                            use("cv"),
                            use("x"),
                            use("y"),
                            kit.add(use("x"), kit.mul(math_call("m_cos", use("rad")), use("scale"))),
                            kit.add(use("y"), kit.mul(math_call("m_sin", use("rad")), use("scale"))),
                        ),
                    ),
                ),
                entry(
                    "point",
                    builder.sequence(
                        canvas_call(
                            "cv_line",
                            use("cv"),
                            use("x"),
                            use("y"),
                            kit.add(use("x"), kit.mul(use("v0"), use("scale"))),
                            kit.add(use("y"), kit.mul(use("v1"), use("scale"))),
                        ),
                    ),
                ),
            ),
        ),
    )

    def glyph(descriptor, x_, y_, first_value, second_value):
        return kit.call("ed_glyph", use("cv"), descriptor, x_, y_, first_value, second_value)

    kit.dep(
        statements,
        "ed_draw",
        ["ed", "cv", "alpha"],
        ["ed_mut", "cv_sref", "t_f64"],
        "t_void",
        builder.sequence(
            builder.let("px", kit.div(builder.number(1), canvas_call("cv_scale", use("cv")))),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                kit.call("ed_count", use("ed")),
                "strokes",
                builder.let("id", kit.call("ed_id", use("ed"), use("i"))),
                with_spline(
                    use("id"),
                    "ref",
                    builder.let("segs", kit.ref(builder.field(use("ea"), "segs"), "segs")),
                    # the sample scratch, written per stroke (the layer is taken mutably for it)
                    builder.let("smp", kit.mut(state_field("smp"), "samples")),
                    builder.let("selected", kit.b(False)),
                    with_selected(
                        builder.sequence(),
                        builder.module_builder.set(use("selected"), kit.eq(use("id"), use("stroke"))),
                    ),
                    canvas_call(
                        "cv_style",
                        use("cv"),
                        white(builder, kit, use("alpha")),
                        kit.if_else(use("selected"), f64(2), f64(1.25)),
                        constant(builder, kit, "cblend", "normal"),
                    ),
                    draw_segments(builder, kit, spline_call, canvas_call, use("cv"), use("segs")),
                    canvas_call("cv_stroke", use("cv")),
                    kit.for_(
                        "n",
                        kit.num(0, "t_usize"),
                        spline_call("sp_count", use("sp")),
                        "nodes",
                        canvas_call(
                            "cv_circle",
                            use("cv"),
                            node_field(use("sp"), "x", use("n")),
                            node_field(use("sp"), "y", use("n")),
                            kit.mul(use("px"), kit.if_else(use("selected"), f64(3.5), f64(2))),
                            kit.b(True),
                        ),
                    ),
                    kit.if_(kit.not_(use("selected")), kit.cont("strokes")),
                    # the active channel along the stroke, faded
                    *descriptor_at(state_field("active")),
                    spline_call("sp_sample", use("sp"), use("segs"), f64(GLYPH_SPACING), use("smp")),
                    canvas_call(
                        "cv_style",
                        use("cv"),
                        white(builder, kit, kit.mul(use("alpha"), builder.number(0.3))),
                        f64(1),
                        constant(builder, kit, "cblend", "normal"),
                    ),
                    kit.for_(
                        "g",
                        kit.num(0, "t_usize"),
                        count(use("smp")),
                        "glyphs",
                        glyph(
                            use("ch"),
                            element_field(use("smp"), "x", use("g")),
                            element_field(use("smp"), "y", use("g")),
                            sample_channel_at(kit, builder, use("smp"), use("g"), descriptor_field("slot")),
                            sample_channel_at(
                                kit, builder, use("smp"), use("g"), kit.add(descriptor_field("slot"), builder.number(1))
                            ),
                        ),
                    ),
                    # the selected node's channels: the active one strong with its handle, the others faint
                    with_selected(
                        kit.cont("strokes"),
                        builder.let("sn", use("node")),
                        kit.for_(
                            "c",
                            kit.num(0, "t_usize"),
                            builder.field(state_field("chans"), "len"),
                            "chans",
                            builder.let("cc", kit.ref(kit.m(state_field("chans"), "at", use("c")), "chd")),
                            builder.let("strong", kit.eq(use("c"), state_field("active"))),
                            canvas_call(
                                "cv_style",
                                use("cv"),
                                white(
                                    builder,
                                    kit,
                                    kit.mul(use("alpha"), kit.if_else(use("strong"), f64(1), f64(0.2))),
                                ),
                                kit.if_else(use("strong"), f64(2), f64(1)),
                                constant(builder, kit, "cblend", "normal"),
                            ),
                            glyph(
                                use("cc"),
                                node_field(use("sp"), "x", use("sn")),
                                node_field(use("sp"), "y", use("sn")),
                                channel_place(use("sp"), use("sn"), builder.field(use("cc"), "slot")),
                                channel_place(
                                    use("sp"),
                                    use("sn"),
                                    kit.add(builder.field(use("cc"), "slot"), builder.number(1)),
                                ),
                            ),
                        ),
                        *widget_end(use("sp"), use("sn")),
                        canvas_call(
                            "cv_style",
                            use("cv"),
                            white(builder, kit, use("alpha")),
                            f64(1),
                            constant(builder, kit, "cblend", "normal"),
                        ),
                        canvas_call(
                            "cv_circle",
                            use("cv"),
                            use("hx"),
                            use("hy"),
                            kit.mul(use("px"), builder.number(4)),
                            kit.b(True),
                        ),
                        # Bézier handles of its segments
                        canvas_call(
                            "cv_style",
                            use("cv"),
                            white(builder, kit, kit.mul(use("alpha"), builder.number(0.6))),
                            f64(1),
                            constant(builder, kit, "cblend", "normal"),
                        ),
                        kit.if_(
                            bezier_before(use("sp"), use("sn")),
                            canvas_call(
                                "cv_line",
                                use("cv"),
                                node_field(use("sp"), "x", use("sn")),
                                node_field(use("sp"), "y", use("sn")),
                                *handle(use("sp"), use("sn"), "i"),
                            ),
                            canvas_call(
                                "cv_circle",
                                use("cv"),
                                *handle(use("sp"), use("sn"), "i"),
                                kit.mul(use("px"), builder.number(3)),
                                kit.b(True),
                            ),
                        ),
                        kit.if_(
                            bezier_after(use("sp"), use("sn")),
                            canvas_call(
                                "cv_line",
                                use("cv"),
                                node_field(use("sp"), "x", use("sn")),
                                node_field(use("sp"), "y", use("sn")),
                                *handle(use("sp"), use("sn"), "o"),
                            ),
                            canvas_call(
                                "cv_circle",
                                use("cv"),
                                *handle(use("sp"), use("sn"), "o"),
                                kit.mul(use("px"), builder.number(3)),
                                kit.b(True),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    kit.finish(statements)
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
