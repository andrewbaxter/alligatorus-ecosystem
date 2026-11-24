"""editor-spline.atz: editing the smoothed strokes' splines (llvm target; dependencies over vector-spline.atz, typed
with the ecosystem's libraries).

The layer shows each stroke's spline: its edit when it has one, else the smoothing layer's fit (editor-smooth.atz).
An edit is an entry of the document's section the layer registers (id: the stroke's): `{"a": amount, "n": [[x, y,
handle_in_x, handle_in_y, handle_out_x, handle_out_y, t, geometry, i0..i(n-1), c0..c(n-1)], ...]}` for `n` channels, the
nodes (vector-spline.atz's node fields) and the smoothing
amount the edit was based on: when the stroke's amount changes the fit changes, and `spline_editor_stale` removes such
edits (and edits of strokes that are gone) in the same change.

The editor gives the channels to edit as a vec (`channel_descriptors_type`, `channel_descriptors_new`) of channel
descriptors (`channel_descriptor_type`; `spline_editor_channel_descriptor(kind, slot, scale, name)` makes one, owned):
`kind` (`channel_kind_type`: `radius`, a circle around the node; `angle`, in degrees: a line from it; `point`, a 2D
value: a handle, in the slots `slot` and `slot` + 1), the channel `slot`, `scale` (mm per unit), and the name (a
constant `str`).

The layer is two owned records. Its state (`spline_editor_type`: component.shared_record, a record in a cell shared by
reference count; `spline_editor_shared_ref` a borrow of an owner, which the exported `spline_editor_*` take, each
holding the state's guard for the call; another module borrows an edit record through `spline_editor.effective_splines`
under the state's reader, `spline_editor_read_guard`, as `spline_editor_ref`, `effective_spline_ref`; the editor's
callable is shared apart, called by a control's closure with the state released) holds the store share, the section, the
descriptors, the edits, the selection and drag state, the status label and the controls' elements (`geometry_select`,
`interpolation_select`: the geometry and interpolation selects the handlers read). The component
(`spline_editor_component_type`, what `spline_editor_new(store, key, channels, parent, smooth, changed)` makes with its
controls in `parent` and yields) holds the controls and one owner of the state (`state`); each control's closure owns
another share of the state and a share of the smoothing layer's state `smooth`, so neither holds a bare pointer, and the
component's drop removes the controls before the state's last owner goes. The controls: the selected node's segment
geometry, the active channel's interpolation over it, and removing the stroke's edit; each writes the document and then
calls the editor's callable `changed` (editor-ui.atz `event_callable`, owned) with the event (when nothing was selected
the event is released without a call).

Pointer (`spline_editor_pointer(spline_editor, smooth, canvas, pointer)`, `pointer` a `pointer_type`, its `kind` a
`pointer_kind`; true when an edit is finished: the editor commits): pressing a node selects it and drags it; pressing
the selected node's active channel handle drags the
channel; pressing a handle of a Bézier segment of the selected node drags the handle; clicking the selected node
again makes the next channel active (the others fade). `spline_editor_insert(spline_editor, smooth, canvas, pointer)` (a
double click) adds a node where the curve is; `spline_editor_key(spline_editor, smooth, event)` removes the selected
node on Delete or Backspace. Along the selected stroke, the active channel is drawn every 4 mm, faded.

`spline_editor_sync(spline_editor, smooth)` follows the document and the fits. The splines for later layers, in stroke
id order: `spline_editor_count(spline_editor)`, `spline_editor_id(spline_editor, i)` (a `usize` count and position),
`spline_editor_extent(spline_editor)` (their extent), `spline_editor_version(spline_editor)` (changes whenever any
does). `spline_editor_draw(spline_editor, canvas, alpha)`."""

from ..collections import closure as closure_lib
from ..source_builder import entry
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
    editor_memory,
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

# What a drag moves (the enumeration `drag_kind`; a drag is `dragging_type`, an option in the state: none between drags)
# and a channel descriptor's kinds (`channel_kind`: a radius, an angle, a 2D value).
DRAG_KINDS = ["node", "channel", "handle_in", "handle_out"]
DRAGGING_FIELDS = [
    ("kind", "drag_kind_type"),
    ("down_x", "type_f64"),
    ("down_y", "type_f64"),
    ("moved", "type_bool"),
    ("again", "type_bool"),
]
KINDS = ["radius", "angle", "point"]
GEOMETRIES = ["Line", "Catmull-Rom", "Bézier", "B-spline", "Natural", "Hobby"]
INTERPOLATIONS = ["Step", "Linear", "Smooth", "Catmull-Rom"]

TEXTS = {
    "text_delete": "Delete",
    "text_backspace": "Backspace",
    "text_div": "div",
    "class_status": "ed_status",
    "text_geometry": "Segment",
    "text_interpolation": "Interpolation",
    "text_reset": "Remove this stroke's edits",
    "key_amount": "a",
    "key_nodes": "n",
    **{"geometry_%d" % i: name for i, name in enumerate(GEOMETRIES)},
    **{"interpolation_%d" % i: name for i, name in enumerate(INTERPOLATIONS)},
}

HOOKS = [
    ("host_duplicate", "intrinsic", "", "handle_duplicate"),
]
HANDLES = []
UI_TYPES = [
    "node_raw",
    "node_ref",
    "listener_type",
    "element_type",
    "key_ref",
    "select_raw",
    "select_ref",
    "select_type",
    "event_callable_type",
    "button_type",
]
SPLINE_TYPES = [
    prefix + "_" + part for prefix in ["spline", "segments", "samples"] for part in ["type", "ref", "mut"]
] + [
    "point_type",
    "nearest_type",
]
# The fixed node values of an edit's JSON, in order: the columns, the geometry; the interpolations and the channel
# values (the spline's channel count of each) follow.
NODE_FIXED = [("column", column) for column in NODE_COLUMNS] + [("geometry", None)]

TYPE_EXPORTS = (
    [
        "spline_editor_type",
        "spline_editor_shared_ref",
        "spline_editor_ref",
        "spline_editor_read_guard",
        "spline_editor_component_type",
        "effective_spline_ref",
        "channel_kind_type",
    ]
    + ["channel_kind_" + kind for kind in KINDS]
    + ["channel_descriptors_" + part for part in ["type", "new", "ref", "mut"]]
)
EXPORTS = [
    "spline_editor_channel_descriptor",
    "spline_editor_new",
    "spline_editor_sync",
    "spline_editor_stale",
    "spline_editor_pointer",
    "spline_editor_insert",
    "spline_editor_key",
    "spline_editor_count",
    "spline_editor_id",
    "spline_editor_extent",
    "spline_editor_version",
    "spline_editor_draw",
]


def module(builder):
    kit = component.StateKit(
        builder,
        "spline_editor",
        [name for name in EXPORTS if name not in ("spline_editor_channel_descriptor", "spline_editor_new")],
    )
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
        ("memory", editor_memory.FILE),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    # the selection: a stroke id and a node index, none when nothing is selected
    statements.append(
        builder.let(
            "selection_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("stroke", builder.use("type_i32")), entry("node", builder.use("type_usize"))),
            ),
        )
    )
    statements.append(
        builder.let(
            "selection_option_definition",
            builder.call(builder.field(builder.use("option"), "type"), builder.use("selection_type")),
        )
    )
    for f64, field in [("type", "type"), ("some", "some"), ("none", "none")]:
        statements.append(
            builder.let("selection_option_" + f64, builder.field(builder.use("selection_option_definition"), field))
        )
    import_names(builder, statements, "ui", UI_TYPES)
    import_names(
        builder,
        statements,
        "canvas",
        [
            "canvas_shared_ref",
            "rectangle_type",
            "rectangle_option_type",
            "rectangle_option_some",
            "rectangle_option_none",
        ],
    )
    import_names(
        builder,
        statements,
        "smooth",
        ["smooth_type", "smooth_shared_ref", "smooth_clone", "smooth_ref", "smooth_read_guard", "fit_ref"],
    )
    import_names(builder, statements, "state", ["store_type", "store_shared_ref", "section_type"])
    import_names(builder, statements, "spline", SPLINE_TYPES)
    enum(builder, statements, "channel_kind", KINDS)
    enum(builder, statements, "drag_kind", DRAG_KINDS)
    # a drag under way: what it moves, where it started, whether it moved past the tolerance, and whether it began on
    # the already selected node (a click there cycles the channel)
    statements.append(
        builder.let(
            "dragging_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(field, builder.use(type_name)) for field, type_name in DRAGGING_FIELDS]),
            ),
        )
    )
    statements.append(
        builder.let(
            "drag_option_definition",
            builder.call(builder.field(builder.use("option"), "type"), builder.use("dragging_type")),
        )
    )
    for f64, field in [("type", "type"), ("some", "some"), ("none", "none")]:
        statements.append(
            builder.let("drag_option_" + f64, builder.field(builder.use("drag_option_definition"), field))
        )
    for prefix, interface in HANDLES:
        statements.append(
            builder.let(
                "handle_" + prefix,
                builder.call(builder.field(builder.use("webidl"), "handle"), builder.string(interface)),
            )
        )
        for f64 in ["raw", "ref"]:
            statements.append(builder.let(prefix + "_" + f64, builder.field(builder.use("handle_" + prefix), f64)))
    record(
        builder,
        statements,
        "channel_descriptor",
        [("kind", "channel_kind_type"), ("slot", "type_usize"), ("scale", "type_f64"), ("name", "string_type")],
    )
    record(
        builder,
        statements,
        "effective_spline",
        [
            ("id", "type_i32"),
            ("fit_stamp", "option_i32_type"),
            ("own", "type_bool"),
            ("spline", "spline_type"),
            ("segments", "segments_type"),
        ],
    )
    vec(builder, statements, "channel_descriptors", "channel_descriptor_type")
    vec(builder, statements, "effective_splines", "effective_spline_type", library="idmap")
    # the controls' elements (the state's: what the handlers read)
    component.shared_record(
        builder,
        statements,
        "spline_editor",
        [
            ("store", "store_type"),
            ("section", "section_type"),
            ("channels", "channel_descriptors_type"),
            ("effective_splines", "effective_splines_type"),
            ("samples", "samples_type"),
            ("selection", "selection_option_type"),
            ("active", "type_usize"),
            ("drag", "drag_option_type"),
            ("label", "element_type"),
            ("geometry_select", "select_type"),
            ("interpolation_select", "select_type"),
            ("version", "type_i32"),
        ],
    )
    # the editor's callable, shared apart from the state: a control's closure calls it with the state released
    # (the editor then reads the layer again)
    component.shared_cell(builder, statements, "change", "event_callable_type")
    # the component: the controls (dropped first, in order: the geometry and interpolation selects, the reset
    # button), the state's owner and the editor's callable
    record(
        builder,
        statements,
        "spline_editor_component",
        [
            ("geometry_listener", "listener_type"),
            ("interpolation_listener", "listener_type"),
            ("reset", "button_type"),
            ("state", "spline_editor_type"),
            ("change", "change_type"),
        ],
    )
    # the controls as `spline_editor_new` makes them under the state's writer
    statements.append(
        builder.let(
            "spline_editor_controls_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    entry("geometry_listener", builder.use("listener_type")),
                    entry("interpolation_listener", builder.use("listener_type")),
                    entry("reset", builder.use("button_type")),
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
        return lambda function, *arguments: kit.library_call(name, function, *arguments)

    json_call, state_call, ui_call, canvas_call, smooth_call, spline_call, types_call, math_call = (
        library_call(name) for name in ["json", "state", "ui", "canvas", "smooth", "spline", "types", "math"]
    )

    def text_string(name):
        return kit.string_constant(name)

    def down(prefix, value):
        return builder.module_builder.as_(value, kit.lower_use(prefix + "_ref"))

    def state_field(name):
        return builder.field(use("spline_editor"), name)

    def assign(name, value):
        return builder.module_builder.set(use(name), value)

    def element_field(elements, name, i):
        """The place of the field `name` of element `i` of the vec `elements` (samples)."""
        return builder.field(kit.call_method(elements, "at", i), name)

    def node_field(spline, name, i):
        """The place of the field `name` of node `i` of the spline `spline`."""
        return builder.field(node_at(kit, builder, spline, i), name)

    def channel_count(spline):
        return builder.field(spline, "channel_count")

    def channel_place(spline, i, channel):
        return channel_at(kit, builder, spline, i, channel)

    def interpolation_place(spline, i, channel):
        return interpolation_at(kit, builder, spline, i, channel)

    def count(elements):
        return builder.field(elements, "len")

    def descriptor_at(i):
        """Statements binding `descriptor` to a shared borrow of the channel descriptor `i`."""
        return [
            builder.let("descriptor", kit.ref(kit.call_method(state_field("channels"), "at", i), "channel_descriptor"))
        ]

    def with_effective(id_, kind, *body_):
        """A statement running `body_` with `effective` a borrow (`kind`: ref or mut) of the edit record of stroke `id_`
        (one the order lists is in the map: a missing one traps)."""
        return with_entry(
            builder, kit, state_field("effective_splines"), id_, "effective", kind, "effective_spline", *body_
        )

    def with_spline(id_, kind, *body_):
        """`with_effective`, with `spline` a borrow of the same kind of the edit's spline too."""
        return with_effective(
            id_,
            kind,
            builder.let("spline", getattr(kit, kind)(builder.field(use("effective"), "spline"), "spline")),
            *body_,
        )

    def descriptor_field(name):
        return builder.field(use("descriptor"), name)

    def drag_kind_constant(name):
        """The drag kind constant `name`."""
        return constant(builder, kit, "drag_kind", name)

    def drag_start(kind, again):
        """Statement: the drag of `kind` begins at the event's world position (`world_x`, `world_y`)."""
        return kit.set(
            state_field("drag"),
            kit.call(
                "drag_option_some",
                kit.make(
                    "dragging_type",
                    kind=drag_kind_constant(kind),
                    down_x=use("world_x"),
                    down_y=use("world_y"),
                    moved=kit.boolean(False),
                    again=again,
                ),
            ),
        )

    def channel_kind_constant(name):
        """The channel kind constant `name`."""
        return constant(builder, kit, "channel_kind", name)

    def bezier():
        """The Bézier geometry constant (vector-spline's enumeration, lowered from the import where used)."""
        return builder.call(
            builder.lower(
                builder.call_method(
                    builder.field(builder.field(builder.use("spline"), "geometry"), "make"),
                    "get",
                    builder.string("bezier"),
                )
            ),
            builder.tuple(),
        )

    kit.dependency(
        statements,
        "spline_editor_channel_descriptor",
        ["kind", "slot", "scale", "name"],
        ["channel_kind_type", "type_usize", "type_f64", "string_type"],
        "channel_descriptor_type",
        builder.return_(
            kit.call(
                "channel_descriptor_make",
                builder.record(
                    entry("kind", use("kind")),
                    entry("slot", use("slot")),
                    entry("scale", use("scale")),
                    entry("name", use("name")),
                ),
            )
        ),
    )
    kit.dependency(
        statements,
        "spline_editor_has",
        ["spline_editor", "id"],
        ["spline_editor_ref", "type_i32"],
        "type_bool",
        builder.return_(
            builder.match_of(
                kit.call_method(state_field("effective_splines"), "index_of", use("id")),
                "_",
                None,
                entry("some", kit.boolean(True)),
                entry("none", kit.boolean(False)),
            )
        ),
    )
    # The strokes with splines, in id order.
    kit.dependency(
        statements,
        "spline_editor_count",
        ["spline_editor"],
        ["spline_editor_ref"],
        "type_usize",
        builder.return_(kit.value_copy(builder.field(state_field("effective_splines"), "len"), "type_usize")),
    )
    kit.dependency(
        statements,
        "spline_editor_id",
        ["spline_editor", "i"],
        ["spline_editor_ref", "type_usize"],
        "type_i32",
        builder.return_(kit.call_method(state_field("effective_splines"), "id_at", use("i"))),
    )
    # The extent of what a component draws: an accumulating rectangle, none until a point joins it.
    kit.dependency(
        statements,
        "spline_editor_extent",
        ["spline_editor"],
        ["spline_editor_ref"],
        "rectangle_option_type",
        builder.sequence(
            builder.let("x0", kit.f64(1e300)),
            builder.let("y0", kit.f64(1e300)),
            builder.let("x1", kit.f64(-1e300)),
            builder.let("y1", kit.f64(-1e300)),
            builder.let("any", kit.boolean(False)),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                kit.call("spline_editor_count", use("spline_editor")),
                "strokes",
                with_spline(
                    kit.call("spline_editor_id", use("spline_editor"), use("i")),
                    "ref",
                    kit.for_(
                        "node_index",
                        kit.number(0, "type_usize"),
                        spline_call("spline_count", use("spline")),
                        "nodes",
                        builder.module_builder.set(use("any"), kit.boolean(True)),
                        builder.module_builder.set(
                            use("x0"), kit.fmin(use("x0"), node_field(use("spline"), "x", use("node_index")))
                        ),
                        builder.module_builder.set(
                            use("x1"), kit.fmax(use("x1"), node_field(use("spline"), "x", use("node_index")))
                        ),
                        builder.module_builder.set(
                            use("y0"), kit.fmin(use("y0"), node_field(use("spline"), "y", use("node_index")))
                        ),
                        builder.module_builder.set(
                            use("y1"), kit.fmax(use("y1"), node_field(use("spline"), "y", use("node_index")))
                        ),
                    ),
                ),
            ),
            builder.return_(
                kit.if_else(
                    use("any"),
                    kit.call(
                        "rectangle_option_some",
                        kit.make("rectangle_type", x0=use("x0"), y0=use("y0"), x1=use("x1"), y1=use("y1")),
                    ),
                    kit.call("rectangle_option_none", builder.tuple()),
                )
            ),
        ),
    )

    def node_value(spline, i, what, field):
        """The place of a fixed node value: a column or the geometry."""
        return node_field(spline, field if what == "column" else "geometry", i)

    # The edit of stroke `id` (section `section` of the store `store`) read into `spline` (1), or 0 when it has none.
    kit.dependency(
        statements,
        "spline_editor_read",
        ["store", "section", "id", "spline"],
        ["store_shared_ref", "section_type", "type_i32", "spline_mut"],
        "type_bool",
        builder.match_of(
            state_call("store_get", use("store"), use("section"), use("id")),
            "text",
            None,
            entry(
                "some",
                builder.sequence(
                    spline_call("spline_clear", use("spline")),
                    builder.let("parser", json_call("json_parser_new", use("text"))),
                    *read_object(
                        kit,
                        builder,
                        json_call,
                        use("parser"),
                        [
                            (
                                text_string("key_nodes"),
                                read_array(
                                    kit,
                                    builder,
                                    use("parser"),
                                    "nodes",
                                    "array_begin",
                                    # a node: the fixed values, the interpolations, the channel values
                                    builder.let("i", spline_call("spline_push", use("spline"))),
                                    *[
                                        (
                                            expect(
                                                kit,
                                                builder,
                                                use("parser"),
                                                "string",
                                                kit.set(
                                                    node_value(use("spline"), use("i"), what, field),
                                                    spline_call("spline_geometry_of_name", use("event")),
                                                ),
                                            )
                                            if what == "geometry"
                                            else expect(
                                                kit,
                                                builder,
                                                use("parser"),
                                                "number",
                                                kit.set(
                                                    node_value(use("spline"), use("i"), what, field),
                                                    json_call("json_read_f64", use("event")),
                                                ),
                                            )
                                        )
                                        for what, field in NODE_FIXED
                                    ],
                                    kit.for_(
                                        "channel",
                                        kit.number(0, "type_usize"),
                                        channel_count(use("spline")),
                                        "interpolations",
                                        expect(
                                            kit,
                                            builder,
                                            use("parser"),
                                            "string",
                                            kit.set(
                                                interpolation_place(use("spline"), use("i"), use("channel")),
                                                spline_call("spline_interpolation_of_name", use("event")),
                                            ),
                                        ),
                                    ),
                                    kit.for_(
                                        "channel",
                                        kit.number(0, "type_usize"),
                                        channel_count(use("spline")),
                                        "values",
                                        expect(
                                            kit,
                                            builder,
                                            use("parser"),
                                            "number",
                                            kit.set(
                                                channel_place(use("spline"), use("i"), use("channel")),
                                                json_call("json_read_f64", use("event")),
                                            ),
                                        ),
                                    ),
                                    expect(kit, builder, use("parser"), "array_end"),
                                ),
                            )
                        ],
                    ),
                    kit.return_(kit.boolean(True)),
                ),
            ),
            entry("none", kit.return_(kit.boolean(False))),
        ),
    )
    kit.dependency(
        statements,
        "spline_editor_write",
        ["spline_editor", "smooth", "id"],
        ["spline_editor_mut", "smooth_shared_ref", "type_i32"],
        "type_void",
        with_spline(
            use("id"),
            "ref",
            builder.let("writer", json_call("json_writer_new", kit.call("bytes_new", builder.tuple()))),
            json_call("json_writer_object_begin", use("writer")),
            json_call("json_writer_key", use("writer"), text_string("key_amount")),
            json_call("json_writer_f64", use("writer"), smooth_call("smooth_amount", use("smooth"), use("id"))),
            json_call("json_writer_key", use("writer"), text_string("key_nodes")),
            json_call("json_writer_array_begin", use("writer")),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                spline_call("spline_count", use("spline")),
                "nodes",
                json_call("json_writer_array_begin", use("writer")),
                *[
                    (
                        json_call(
                            "json_writer_string",
                            use("writer"),
                            spline_call("spline_geometry_name", node_value(use("spline"), use("i"), what, field)),
                        )
                        if what == "geometry"
                        else json_call(
                            "json_writer_f64", use("writer"), node_value(use("spline"), use("i"), what, field)
                        )
                    )
                    for what, field in NODE_FIXED
                ],
                kit.for_(
                    "channel",
                    kit.number(0, "type_usize"),
                    channel_count(use("spline")),
                    "interpolations",
                    json_call(
                        "json_writer_string",
                        use("writer"),
                        spline_call(
                            "spline_interpolation_name", interpolation_place(use("spline"), use("i"), use("channel"))
                        ),
                    ),
                ),
                kit.for_(
                    "channel",
                    kit.number(0, "type_usize"),
                    channel_count(use("spline")),
                    "values",
                    json_call("json_writer_f64", use("writer"), channel_place(use("spline"), use("i"), use("channel"))),
                ),
                json_call("json_writer_array_end", use("writer")),
            ),
            json_call("json_writer_array_end", use("writer")),
            json_call("json_writer_object_end", use("writer")),
            state_call(
                "store_put", state_field("store"), state_field("section"), use("id"), written(builder, use("writer"))
            ),
        ),
    )

    def enum_at(option):
        """The variant a select's index names (`option`, an enumeration's `of_index`: the select's options are the
        variants, in order)."""
        return builder.match_of(
            option, "__variant", None, entry("some", use("__variant")), entry("none", trap(builder))
        )

    def select_reference(name):
        """A select control's element (a reference): the state's `<name>_select`."""
        return builder.module_builder.as_(state_field(name + "_select"), kit.lower_use("select_ref"))

    def with_selected(none, *body):
        """A statement running `body` with `stroke` and `node` the selection, `none` when there is none."""
        return builder.match_of(
            state_field("selection"),
            "__selection",
            None,
            entry("none", none),
            entry(
                "some",
                builder.sequence(
                    builder.let("stroke", builder.field(use("__selection"), "stroke")),
                    builder.let("node", builder.field(use("__selection"), "node")),
                    *body,
                ),
            ),
        )

    def select_node(stroke, node):
        return kit.set(
            state_field("selection"),
            kit.call("selection_option_some", kit.make("selection_type", stroke=stroke, node=node)),
        )

    def clear_selection():
        return kit.set(state_field("selection"), kit.call("selection_option_none"))

    kit.dependency(
        statements,
        "spline_editor_show",
        ["spline_editor"],
        ["spline_editor_ref"],
        "type_void",
        builder.sequence(
            *descriptor_at(state_field("active")),
            ui_call("text", state_field("label"), descriptor_field("name")),
            with_selected(
                kit.return_(),
                with_spline(
                    use("stroke"),
                    "ref",
                    ui_call(
                        "set_selected",
                        select_reference("geometry"),
                        spline_call("spline_geometry_index", node_field(use("spline"), "geometry", use("node"))),
                    ),
                    ui_call(
                        "set_selected",
                        select_reference("interpolation"),
                        spline_call(
                            "spline_interpolation_index",
                            interpolation_place(use("spline"), use("node"), descriptor_field("slot")),
                        ),
                    ),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "spline_editor_sync",
        ["spline_editor", "smooth"],
        ["spline_editor_mut", "smooth_shared_ref"],
        "type_void",
        builder.sequence(
            # edited strokes rebuild
            kit.for_(
                "changed_index",
                kit.number(0, "type_usize"),
                state_call("store_changed_count", state_field("store"), state_field("section")),
                "changed",
                builder.let(
                    "changed_id",
                    state_call("store_changed_at", state_field("store"), state_field("section"), use("changed_index")),
                ),
                kit.if_(
                    kit.call("spline_editor_has", use("spline_editor"), use("changed_id")),
                    with_effective(
                        use("changed_id"),
                        "mut",
                        kit.set(builder.field(use("effective"), "fit_stamp"), kit.call("option_i32_none")),
                    ),
                ),
            ),
            state_call("store_changed_clear", state_field("store"), state_field("section")),
            # strokes the smoothing layer no longer fits go (from the end: the positions shift)
            builder.sequence(
                builder.let("effective_splines", kit.mut(state_field("effective_splines"), "effective_splines")),
                builder.let("i", kit.number(builder.field(use("effective_splines"), "len"), "type_usize")),
                kit.loop(
                    "gone",
                    kit.if_(kit.less_equal(use("i"), builder.number(0)), kit.break_("gone")),
                    assign("i", kit.subtract(use("i"), builder.number(1))),
                    builder.let("stroke_id", kit.call_method(use("effective_splines"), "id_at", use("i"))),
                    kit.if_(
                        kit.not_(smooth_call("smooth_has", use("smooth"), use("stroke_id"))),
                        builder.sequence(
                            builder.let(
                                "removed", kit.call_method(use("effective_splines"), "remove", use("stroke_id"))
                            )
                        ),
                        kit.set(state_field("version"), kit.add(state_field("version"), builder.number(1))),
                    ),
                ),
            ),
            kit.for_(
                "fit_index",
                kit.number(0, "type_usize"),
                smooth_call("smooth_count", use("smooth")),
                "fits",
                builder.let("id", smooth_call("smooth_id", use("smooth"), use("fit_index"))),
                kit.if_(
                    kit.not_(kit.call("spline_editor_has", use("spline_editor"), use("id"))),
                    kit.call_method(
                        state_field("effective_splines"),
                        "put",
                        builder.tuple(
                            use("id"),
                            kit.call(
                                "effective_spline_make",
                                builder.record(
                                    entry("id", use("id")),
                                    entry("fit_stamp", kit.call("option_i32_none")),
                                    entry("own", kit.boolean(False)),
                                    # the channel count is the fit's (a descriptor may span two channels)
                                    entry(
                                        "spline",
                                        spline_call("spline_new", smooth_call("smooth_channel_count", use("smooth"))),
                                    ),
                                    entry("segments", spline_call("segments_new")),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let("stamp", smooth_call("smooth_stamp", use("smooth"), use("fit_index"))),
                with_effective(
                    use("id"),
                    "mut",
                    builder.match_of(
                        builder.field(use("effective"), "fit_stamp"),
                        "known_stamp",
                        None,
                        entry("some", kit.if_(kit.equal(use("known_stamp"), use("stamp")), kit.continue_("fits"))),
                        entry("none", builder.sequence()),
                    ),
                    kit.set(builder.field(use("effective"), "fit_stamp"), kit.call("option_i32_some", use("stamp"))),
                    kit.set(
                        builder.field(use("effective"), "own"),
                        kit.call(
                            "spline_editor_read",
                            state_field("store"),
                            state_field("section"),
                            use("id"),
                            builder.field(use("effective"), "spline"),
                        ),
                    ),
                    kit.if_(
                        kit.not_(builder.field(use("effective"), "own")),
                        # the smoothing layer's fit, borrowed through its map (its reader held)
                        builder.sequence(
                            *component.guarded(builder, kit, "smooth", use("smooth"), "smooth_state", "ref"),
                            builder.match_of(
                                kit.call_method(builder.field(use("smooth_state"), "fits"), "get", use("id")),
                                "fit_payload",
                                None,
                                entry(
                                    "some",
                                    spline_call(
                                        "spline_copy",
                                        builder.field(use("effective"), "spline"),
                                        builder.field(kit.ref(kit.at(use("fit_payload"), 0), "fit"), "spline"),
                                    ),
                                ),
                                entry("none", trap(builder)),
                            ),
                        ),
                    ),
                    spline_call(
                        "spline_prepare",
                        builder.field(use("effective"), "spline"),
                        builder.field(use("effective"), "segments"),
                    ),
                ),
                kit.set(state_field("version"), kit.add(state_field("version"), builder.number(1))),
            ),
            # the selection follows
            with_selected(
                builder.sequence(),
                kit.if_else(
                    kit.not_(kit.call("spline_editor_has", use("spline_editor"), use("stroke"))),
                    clear_selection(),
                    builder.sequence(
                        builder.let("node_count", kit.number(0, "type_usize")),
                        with_spline(
                            use("stroke"),
                            "ref",
                            builder.module_builder.set(use("node_count"), spline_call("spline_count", use("spline"))),
                        ),
                        kit.if_(
                            kit.greater_equal(use("node"), use("node_count")),
                            kit.if_else(
                                kit.equal(use("node_count"), builder.number(0)),
                                clear_selection(),
                                select_node(use("stroke"), kit.subtract(use("node_count"), builder.number(1))),
                            ),
                        ),
                    ),
                ),
            ),
            kit.call("spline_editor_show", use("spline_editor")),
        ),
    )
    kit.dependency(
        statements,
        "spline_editor_stale",
        ["spline_editor", "smooth"],
        ["spline_editor_mut", "smooth_shared_ref"],
        "type_void",
        builder.sequence(
            builder.let("i", kit.number(0, "type_usize")),
            kit.loop(
                "entries",
                kit.if_(
                    kit.greater_equal(
                        use("i"), state_call("store_count", state_field("store"), state_field("section"))
                    ),
                    kit.break_("entries"),
                ),
                builder.let("id", state_call("store_id_at", state_field("store"), state_field("section"), use("i"))),
                builder.let(
                    "text", state_call("store_text_at", state_field("store"), state_field("section"), use("i"))
                ),
                builder.let("parser", json_call("json_parser_new", use("text"))),
                builder.let("base", f64(0)),
                *read_object(
                    kit,
                    builder,
                    json_call,
                    use("parser"),
                    [
                        (
                            text_string("key_amount"),
                            [
                                expect(
                                    kit,
                                    builder,
                                    use("parser"),
                                    "number",
                                    builder.module_builder.set(use("base"), json_call("json_read_f64", use("event"))),
                                )
                            ],
                        )
                    ],
                ),
                kit.if_(
                    kit.or_(
                        kit.not_(smooth_call("smooth_has", use("smooth"), use("id"))),
                        kit.not_equal(use("base"), smooth_call("smooth_amount", use("smooth"), use("id"))),
                    ),
                    state_call("store_delete", state_field("store"), state_field("section"), use("id")),
                    kit.continue_("entries"),
                ),
                assign("i", kit.add(use("i"), builder.number(1))),
            ),
        ),
    )

    # --- controls ---
    def edit_selection(*body):
        """Statements over the selected node (`effective` its edit record, `spline` its spline), then the spline
        re-prepared and the edit written (over the smoothing layer `smooth`); false when nothing is selected, else true.
        """
        return with_selected(
            kit.return_(kit.boolean(False)),
            with_spline(
                use("stroke"),
                "mut",
                *body,
                spline_call("spline_prepare", use("spline"), builder.field(use("effective"), "segments")),
            ),
            kit.call("spline_editor_write", use("spline_editor"), use("smooth"), use("stroke")),
            kit.return_(kit.boolean(True)),
        )

    kit.dependency(
        statements,
        "spline_editor_on_geometry",
        ["spline_editor", "smooth"],
        ["spline_editor_mut", "smooth_shared_ref"],
        "type_bool",
        edit_selection(
            kit.set(
                node_field(use("spline"), "geometry", use("node")),
                enum_at(spline_call("geometry_of_index", ui_call("selected", select_reference("geometry")))),
            )
        ),
    )
    kit.dependency(
        statements,
        "spline_editor_on_interpolation",
        ["spline_editor", "smooth"],
        ["spline_editor_mut", "smooth_shared_ref"],
        "type_bool",
        edit_selection(
            *descriptor_at(state_field("active")),
            builder.let(
                "mode",
                enum_at(spline_call("interpolation_of_index", ui_call("selected", select_reference("interpolation")))),
            ),
            kit.set(interpolation_place(use("spline"), use("node"), descriptor_field("slot")), use("mode")),
            # a 2D value's second slot goes along
            kit.if_(
                kit.equal(descriptor_field("kind"), channel_kind_constant("point")),
                kit.set(
                    interpolation_place(
                        use("spline"), use("node"), kit.add(descriptor_field("slot"), builder.number(1))
                    ),
                    use("mode"),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "spline_editor_on_reset",
        ["spline_editor"],
        ["spline_editor_mut"],
        "type_bool",
        with_selected(
            kit.return_(kit.boolean(False)),
            state_call("store_delete", state_field("store"), state_field("section"), use("stroke")),
            kit.return_(kit.boolean(True)),
        ),
    )

    # The controls' closures (editor-ui's `event_callable`): each owns a share of the layer's state (and of the
    # smoothing layer's, which writing an edit reads) and of the editor's callable, and runs its handler (the state's
    # writer held); when it changed the document the editor's `changed` gets the event (the state released: the editor
    # reads the layer again), else the event is released.
    for name, handler, with_smooth in [
        ("geometry_make", "spline_editor_on_geometry", True),
        ("interpolation_make", "spline_editor_on_interpolation", True),
        ("reset_make", "spline_editor_on_reset", False),
    ]:
        captured = builder.field(builder.use("self"), "spline_editor")
        handled = (
            kit.call(handler, use("spline_editor"), builder.field(builder.use("self"), "smooth"))
            if with_smooth
            else kit.call(handler, use("spline_editor"))
        )
        handler_call = builder.module_builder.labeled(
            "__handled",
            builder.sequence(
                *component.guarded(builder, kit, "spline_editor", captured, "spline_editor"),
                builder.module_builder.return_to("__handled", handled),
            ),
        )
        captures = (
            [entry("spline_editor", builder.use("spline_editor_type"))]
            + ([entry("smooth", builder.use("smooth_type"))] if with_smooth else [])
            + [entry("change", builder.use("change_type"))]
        )
        statements.append(
            builder.let(
                name,
                builder.field(
                    builder.call(
                        builder.field(builder.use("closure"), "new"),
                        builder.record(
                            entry("callable", builder.use("event_callable_type")),
                            entry("capture", builder.record(*captures)),
                            entry(
                                "body",
                                builder.stage(
                                    kit.if_else(
                                        handler_call,
                                        component.notify(
                                            builder,
                                            kit,
                                            "change",
                                            builder.field(builder.use("self"), "change"),
                                            kit.call_method(builder.use("arg"), "move", builder.tuple()),
                                        ),
                                        builder.sequence(
                                            builder.let(
                                                "released",
                                                kit.call_method(builder.use("arg"), "move", builder.tuple()),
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
        """An owned closure owning a share of the layer's state (and of the smoothing layer's, `smooth`) and of the
        editor's callable (in `spline_editor_new`)."""
        extra = [("smooth", component.share(builder, kit, "smooth", use("smooth")))] if with_smooth else []
        return component.notifying_closure(builder, kit, name, "spline_editor", extra)

    def select_element(text, name, options):
        """Statements making the select `name`'s element with `options` in `parent`, bound as `<name>_select` (the
        state's field)."""
        return [
            builder.let(name + "_select", ui_call("select_element", use("parent"), text_string(text))),
            *[ui_call("option", use(name + "_select"), text_string(option)) for option in options],
        ]

    def select_listener(name):
        """The select `name`'s change listener (its closure), bound as `<name>_listener` (the component's)."""
        return builder.let(
            name + "_listener",
            ui_call("listen_change", state_field(name + "_select"), closure(name + "_make")),
        )

    kit.dependency(
        statements,
        "spline_editor_new",
        ["store", "key", "channels", "parent", "smooth", "changed"],
        [
            "store_shared_ref",
            "string_type",
            "channel_descriptors_type",
            "node_ref",
            "smooth_shared_ref",
            "event_callable_type",
        ],
        "spline_editor_component_type",
        builder.sequence(
            builder.let(
                "label", ui_call("element", use("parent"), text_string("text_div"), text_string("class_status"))
            ),
            *select_element("text_geometry", "geometry", ["geometry_%d" % i for i in range(len(GEOMETRIES))]),
            *select_element(
                "text_interpolation", "interpolation", ["interpolation_%d" % i for i in range(len(INTERPOLATIONS))]
            ),
            builder.let("section", state_call("store_section", use("store"), use("key"))),
            builder.let(
                "change_owner",
                component.shared_value(
                    builder, kit, "change", kit.call_method(use("changed"), "move", builder.tuple())
                ),
            ),
            builder.let(
                "spline_editor_owner",
                component.shared_new(
                    builder,
                    kit,
                    "spline_editor",
                    [
                        # the component is an owner of the shared store
                        ("store", state_call("store_share", use("store"))),
                        ("section", use("section")),
                        ("channels", kit.call_method(use("channels"), "move", builder.tuple())),
                        ("effective_splines", kit.call("effective_splines_new", builder.tuple())),
                        ("samples", spline_call("samples_new")),
                        ("selection", kit.call("selection_option_none")),
                        ("active", kit.number(0, "type_usize")),
                        ("drag", kit.call("drag_option_none")),
                        ("label", kit.call_method(use("label"), "move", builder.tuple())),
                        ("geometry_select", kit.call_method(use("geometry_select"), "move", builder.tuple())),
                        ("interpolation_select", kit.call_method(use("interpolation_select"), "move", builder.tuple())),
                        ("version", kit.i32(0)),
                    ],
                ),
            ),
            # the controls' listeners and the button, each with a closure sharing the state (the selects reached
            # under the state's writer, which ends with the block), then the component record once
            builder.let(
                "controls",
                component.made_under(
                    builder,
                    kit,
                    "spline_editor",
                    use("spline_editor_owner"),
                    "spline_editor",
                    "spline_editor_controls_type",
                    ["geometry_listener", "interpolation_listener", "reset"],
                    select_listener("geometry"),
                    select_listener("interpolation"),
                    builder.let(
                        "reset",
                        ui_call(
                            "button", use("parent"), text_string("text_reset"), closure("reset_make", with_smooth=False)
                        ),
                    ),
                ),
            ),
            builder.return_(
                kit.call(
                    "spline_editor_component_make",
                    builder.record(
                        *[
                            entry(field, builder.field(use("controls"), field))
                            for field in ["geometry_listener", "interpolation_listener", "reset"]
                        ],
                        entry("state", kit.call_method(use("spline_editor_owner"), "move", builder.tuple())),
                        entry("change", kit.call_method(use("change_owner"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )

    # --- channel widgets ---
    # The point the channel `descriptor`'s widget ends at, for node `i` of `spline` (into `widget_x`, `widget_y`).
    def widget_end(spline, i):
        kind = descriptor_field("kind")
        slot = descriptor_field("slot")
        scale = descriptor_field("scale")
        first_value = channel_place(spline, i, slot)
        second_value = channel_place(spline, i, kit.add(slot, builder.number(1)))
        radians = kit.multiply(first_value, builder.number(0.017453292519943295))
        return [
            builder.let(
                "widget_x",
                builder.match_of(
                    kind,
                    "_",
                    None,
                    entry("radius", kit.add(node_field(spline, "x", i), kit.multiply(first_value, scale))),
                    entry(
                        "angle",
                        kit.add(node_field(spline, "x", i), kit.multiply(math_call("math_cos", radians), scale)),
                    ),
                    entry("point", kit.add(node_field(spline, "x", i), kit.multiply(first_value, scale))),
                ),
            ),
            builder.let(
                "widget_y",
                builder.match_of(
                    kind,
                    "_",
                    None,
                    entry("radius", builder.module_builder.as_(node_field(spline, "y", i), kit.lower_use("type_f64"))),
                    entry(
                        "angle",
                        kit.add(node_field(spline, "y", i), kit.multiply(math_call("math_sin", radians), scale)),
                    ),
                    entry("point", kit.add(node_field(spline, "y", i), kit.multiply(second_value, scale))),
                ),
            ),
        ]

    def hit(point_x, point_y):
        return kit.less(
            math_call("math_hypot", kit.subtract(point_x, use("world_x")), kit.subtract(point_y, use("world_y"))),
            use("tolerance"),
        )

    def bezier_before(spline, node):
        """Whether `node` has a segment before it, a Bézier one (`and_` short-circuits: the index is read only when
        there is one)."""
        return kit.and_(
            kit.greater(node, builder.number(0)),
            kit.equal(node_field(spline, "geometry", kit.subtract(node, builder.number(1))), bezier()),
        )

    def bezier_after(spline, node):
        return kit.and_(
            kit.less(node, kit.subtract(spline_call("spline_count", spline), builder.number(1))),
            kit.equal(node_field(spline, "geometry", node), bezier()),
        )

    def handle(spline, i, which):
        """The in (`which` "in_") or out ("out_") handle point of node `i`."""
        return [
            kit.add(node_field(spline, "x", i), node_field(spline, "handle_" + which + "x", i)),
            kit.add(node_field(spline, "y", i), node_field(spline, "handle_" + which + "y", i)),
        ]

    kit.dependency(
        statements,
        "spline_editor_pointer",
        ["spline_editor", "smooth", "canvas", "pointer"],
        ["spline_editor_mut", "smooth_shared_ref", "canvas_shared_ref", "pointer_type"],
        "type_bool",
        builder.sequence(
            builder.let("kind", builder.field(use("pointer"), "kind")),
            builder.let("world_x", builder.field(use("pointer"), "x")),
            builder.let("world_y", builder.field(use("pointer"), "y")),
            builder.let(
                "tolerance", kit.divide(builder.number(HIT_PIXELS), canvas_call("canvas_scale", use("canvas")))
            ),
            kit.if_(
                kit.equal(use("kind"), constant(builder, kit, "pointer_kind", "down")),
                kit.if_(
                    kit.not_equal(builder.field(use("pointer"), "button"), builder.number(0)),
                    kit.return_(kit.boolean(False)),
                ),
                kit.set(state_field("drag"), kit.call("drag_option_none")),
                # the selected node's widgets first
                with_selected(
                    builder.sequence(),
                    with_spline(
                        use("stroke"),
                        "ref",
                        *descriptor_at(state_field("active")),
                        *widget_end(use("spline"), use("node")),
                        kit.if_(
                            hit(use("widget_x"), use("widget_y")),
                            drag_start("channel", kit.boolean(False)),
                            kit.return_(kit.boolean(False)),
                        ),
                        kit.if_(
                            bezier_before(use("spline"), use("node")),
                            kit.if_(
                                hit(*handle(use("spline"), use("node"), "in_")),
                                drag_start("handle_in", kit.boolean(False)),
                                kit.return_(kit.boolean(False)),
                            ),
                        ),
                        kit.if_(
                            bezier_after(use("spline"), use("node")),
                            kit.if_(
                                hit(*handle(use("spline"), use("node"), "out_")),
                                drag_start("handle_out", kit.boolean(False)),
                                kit.return_(kit.boolean(False)),
                            ),
                        ),
                    ),
                ),
                # then the nodes, the selected stroke's first
                builder.let("best", f64(1e300)),
                builder.let("found", kit.boolean(False)),
                builder.let("best_stroke", kit.i32(0)),
                builder.let("best_node", kit.number(0, "type_usize")),
                kit.for_(
                    "i",
                    kit.number(0, "type_usize"),
                    kit.call("spline_editor_count", use("spline_editor")),
                    "strokes",
                    builder.let("id", kit.call("spline_editor_id", use("spline_editor"), use("i"))),
                    with_spline(
                        use("id"),
                        "ref",
                        builder.match_of(
                            spline_call("spline_nearest_node", use("spline"), use("world_x"), use("world_y")),
                            "nearest_node",
                            None,
                            entry("none", kit.continue_("strokes")),
                            entry(
                                "some",
                                builder.sequence(
                                    builder.let(
                                        "distance",
                                        math_call(
                                            "math_hypot",
                                            kit.subtract(
                                                node_field(use("spline"), "x", use("nearest_node")), use("world_x")
                                            ),
                                            kit.subtract(
                                                node_field(use("spline"), "y", use("nearest_node")), use("world_y")
                                            ),
                                        ),
                                    ),
                                    with_selected(
                                        builder.sequence(),
                                        kit.if_(
                                            kit.equal(use("id"), use("stroke")),
                                            assign("distance", kit.multiply(use("distance"), builder.number(0.5))),
                                        ),
                                    ),
                                    kit.if_(
                                        kit.less(use("distance"), use("best")),
                                        assign("best", use("distance")),
                                        assign("found", kit.boolean(True)),
                                        assign("best_stroke", use("id")),
                                        assign("best_node", use("nearest_node")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                kit.if_(
                    kit.and_(use("found"), kit.less(use("best"), use("tolerance"))),
                    builder.let("again", kit.boolean(False)),
                    with_selected(
                        builder.sequence(),
                        assign(
                            "again",
                            kit.and_(
                                kit.equal(use("best_stroke"), use("stroke")), kit.equal(use("best_node"), use("node"))
                            ),
                        ),
                    ),
                    select_node(use("best_stroke"), use("best_node")),
                    drag_start("node", use("again")),
                    smooth_call("smooth_select", use("smooth"), kit.call("option_i32_some", use("best_stroke"))),
                    kit.call("spline_editor_show", use("spline_editor")),
                    kit.return_(kit.boolean(False)),
                ),
                clear_selection(),
                smooth_call("smooth_select", use("smooth"), kit.call("option_i32_none")),
                kit.return_(kit.boolean(False)),
            ),
            builder.match_of(
                state_field("drag"),
                "dragging",
                None,
                entry("none", kit.return_(kit.boolean(False))),
                entry(
                    "some",
                    builder.sequence(
                        # the drag moved once it left the tolerance around its start
                        builder.let(
                            "moved",
                            kit.or_(
                                builder.field(use("dragging"), "moved"),
                                kit.greater(
                                    math_call(
                                        "math_hypot",
                                        kit.subtract(use("world_x"), builder.field(use("dragging"), "down_x")),
                                        kit.subtract(use("world_y"), builder.field(use("dragging"), "down_y")),
                                    ),
                                    kit.multiply(use("tolerance"), builder.number(0.25)),
                                ),
                            ),
                        ),
                        kit.if_(
                            kit.and_(use("moved"), kit.not_(builder.field(use("dragging"), "moved"))),
                            kit.set(
                                state_field("drag"),
                                kit.call(
                                    "drag_option_some",
                                    kit.make(
                                        "dragging_type",
                                        kind=builder.field(use("dragging"), "kind"),
                                        down_x=builder.field(use("dragging"), "down_x"),
                                        down_y=builder.field(use("dragging"), "down_y"),
                                        moved=kit.boolean(True),
                                        again=builder.field(use("dragging"), "again"),
                                    ),
                                ),
                            ),
                        ),
                        with_selected(
                            builder.sequence(),
                            builder.let("node_index", use("node")),
                            kit.if_(
                                use("moved"),
                                with_spline(
                                    use("stroke"),
                                    "mut",
                                    builder.match_of(
                                        builder.field(use("dragging"), "kind"),
                                        "_",
                                        None,
                                        entry(
                                            "node",
                                            builder.sequence(
                                                kit.set(
                                                    node_field(use("spline"), "x", use("node_index")), use("world_x")
                                                ),
                                                kit.set(
                                                    node_field(use("spline"), "y", use("node_index")), use("world_y")
                                                ),
                                            ),
                                        ),
                                        entry(
                                            "handle_in",
                                            builder.sequence(
                                                kit.set(
                                                    node_field(use("spline"), "handle_in_x", use("node_index")),
                                                    kit.subtract(
                                                        use("world_x"),
                                                        node_field(use("spline"), "x", use("node_index")),
                                                    ),
                                                ),
                                                kit.set(
                                                    node_field(use("spline"), "handle_in_y", use("node_index")),
                                                    kit.subtract(
                                                        use("world_y"),
                                                        node_field(use("spline"), "y", use("node_index")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        entry(
                                            "handle_out",
                                            builder.sequence(
                                                kit.set(
                                                    node_field(use("spline"), "handle_out_x", use("node_index")),
                                                    kit.subtract(
                                                        use("world_x"),
                                                        node_field(use("spline"), "x", use("node_index")),
                                                    ),
                                                ),
                                                kit.set(
                                                    node_field(use("spline"), "handle_out_y", use("node_index")),
                                                    kit.subtract(
                                                        use("world_y"),
                                                        node_field(use("spline"), "y", use("node_index")),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        entry(
                                            "channel",
                                            builder.sequence(
                                                *descriptor_at(state_field("active")),
                                                builder.let(
                                                    "value_x",
                                                    kit.divide(
                                                        kit.subtract(
                                                            use("world_x"),
                                                            node_field(use("spline"), "x", use("node_index")),
                                                        ),
                                                        descriptor_field("scale"),
                                                    ),
                                                ),
                                                builder.let(
                                                    "value_y",
                                                    kit.divide(
                                                        kit.subtract(
                                                            use("world_y"),
                                                            node_field(use("spline"), "y", use("node_index")),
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
                                                                use("spline"),
                                                                use("node_index"),
                                                                descriptor_field("slot"),
                                                            ),
                                                            math_call(
                                                                "math_hypot",
                                                                use("value_x"),
                                                                use("value_y"),
                                                            ),
                                                        ),
                                                    ),
                                                    entry(
                                                        "angle",
                                                        kit.set(
                                                            channel_place(
                                                                use("spline"),
                                                                use("node_index"),
                                                                descriptor_field("slot"),
                                                            ),
                                                            kit.multiply(
                                                                math_call(
                                                                    "math_atan2",
                                                                    use("value_y"),
                                                                    use("value_x"),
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
                                                                    use("spline"),
                                                                    use("node_index"),
                                                                    descriptor_field("slot"),
                                                                ),
                                                                use("value_x"),
                                                            ),
                                                            kit.set(
                                                                channel_place(
                                                                    use("spline"),
                                                                    use("node_index"),
                                                                    kit.add(
                                                                        descriptor_field("slot"),
                                                                        builder.number(1),
                                                                    ),
                                                                ),
                                                                use("value_y"),
                                                            ),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    spline_call(
                                        "spline_prepare", use("spline"), builder.field(use("effective"), "segments")
                                    ),
                                ),
                                kit.set(state_field("version"), kit.add(state_field("version"), builder.number(1))),
                            ),
                        ),
                        kit.if_(
                            kit.not_equal(use("kind"), constant(builder, kit, "pointer_kind", "up")),
                            kit.return_(kit.boolean(False)),
                        ),
                        kit.set(state_field("drag"), kit.call("drag_option_none")),
                        kit.if_(
                            use("moved"),
                            with_selected(
                                builder.sequence(),
                                kit.call("spline_editor_write", use("spline_editor"), use("smooth"), use("stroke")),
                            ),
                            kit.return_(kit.boolean(True)),
                        ),
                        # a click on the selected node: the next channel
                        kit.if_(
                            kit.and_(
                                kit.equal(builder.field(use("dragging"), "kind"), drag_kind_constant("node")),
                                builder.field(use("dragging"), "again"),
                            ),
                            kit.set(
                                state_field("active"),
                                kit.remainder(
                                    kit.add(state_field("active"), builder.number(1)),
                                    builder.field(state_field("channels"), "len"),
                                ),
                            ),
                            kit.call("spline_editor_show", use("spline_editor")),
                        ),
                        kit.return_(kit.boolean(False)),
                    ),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "spline_editor_insert",
        ["spline_editor", "smooth", "canvas", "pointer"],
        ["spline_editor_mut", "smooth_shared_ref", "canvas_shared_ref", "pointer_type"],
        "type_bool",
        builder.sequence(
            builder.let("world_x", builder.field(use("pointer"), "x")),
            builder.let("world_y", builder.field(use("pointer"), "y")),
            builder.let(
                "tolerance", kit.divide(builder.number(HIT_PIXELS), canvas_call("canvas_scale", use("canvas")))
            ),
            # the nearest point of any stroke's curve
            builder.let("best", f64(1e300)),
            builder.let("found", kit.boolean(False)),
            builder.let("best_id", kit.i32(0)),
            builder.let("best_segment", kit.number(0, "type_usize")),
            builder.let("best_parameter", f64(0)),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                kit.call("spline_editor_count", use("spline_editor")),
                "strokes",
                builder.let("id", kit.call("spline_editor_id", use("spline_editor"), use("i"))),
                with_spline(
                    use("id"),
                    "ref",
                    builder.let("segments", kit.ref(builder.field(use("effective"), "segments"), "segments")),
                    builder.match_of(
                        spline_call("spline_nearest_segment", use("segments"), use("world_x"), use("world_y")),
                        "nearest",
                        None,
                        entry("none", builder.sequence()),
                        entry(
                            "some",
                            builder.sequence(
                                builder.let(
                                    "point",
                                    spline_call(
                                        "spline_point",
                                        use("segments"),
                                        builder.field(use("nearest"), "segment"),
                                        builder.field(use("nearest"), "u"),
                                    ),
                                ),
                                builder.let(
                                    "distance",
                                    math_call(
                                        "math_hypot",
                                        kit.subtract(builder.field(use("point"), "x"), use("world_x")),
                                        kit.subtract(builder.field(use("point"), "y"), use("world_y")),
                                    ),
                                ),
                                kit.if_(
                                    kit.less(use("distance"), use("best")),
                                    builder.module_builder.set(use("best"), use("distance")),
                                    builder.module_builder.set(use("found"), kit.boolean(True)),
                                    builder.module_builder.set(use("best_id"), use("id")),
                                    builder.module_builder.set(
                                        use("best_segment"), builder.field(use("nearest"), "segment")
                                    ),
                                    builder.module_builder.set(
                                        use("best_parameter"), builder.field(use("nearest"), "u")
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            kit.if_(
                kit.not_(kit.and_(use("found"), kit.less(use("best"), use("tolerance")))),
                kit.return_(kit.boolean(False)),
            ),
            with_spline(
                use("best_id"),
                "mut",
                builder.let("segments", kit.mut(builder.field(use("effective"), "segments"), "segments")),
                spline_call("spline_split", use("spline"), use("segments"), use("best_segment"), use("best_parameter")),
                spline_call("spline_prepare", use("spline"), use("segments")),
                select_node(use("best_id"), kit.add(use("best_segment"), builder.number(1))),
            ),
            smooth_call("smooth_select", use("smooth"), kit.call("option_i32_some", use("best_id"))),
            kit.call("spline_editor_write", use("spline_editor"), use("smooth"), use("best_id")),
            kit.call("spline_editor_show", use("spline_editor")),
            kit.return_(kit.boolean(True)),
        ),
    )
    kit.dependency(
        statements,
        "spline_editor_key",
        ["spline_editor", "smooth", "event"],
        ["spline_editor_mut", "smooth_shared_ref", "key_ref"],
        "type_bool",
        builder.sequence(
            builder.let("key", ui_call("key", use("event"))),
            builder.let("name", kit.bytes_string(use("key"))),
            kit.if_(
                kit.not_(
                    kit.or_(
                        kit.library_call("types", "string_equal", use("name"), kit.string_constant("text_delete")),
                        kit.library_call("types", "string_equal", use("name"), kit.string_constant("text_backspace")),
                    )
                ),
                kit.return_(kit.boolean(False)),
            ),
            with_selected(
                kit.return_(kit.boolean(False)),
                with_spline(
                    use("stroke"),
                    "mut",
                    kit.if_(
                        kit.less_equal(spline_call("spline_count", use("spline")), builder.number(2)),
                        kit.return_(kit.boolean(False)),
                    ),
                    spline_call("spline_remove", use("spline"), use("node")),
                    kit.if_(
                        kit.greater(use("node"), builder.number(0)),
                        select_node(use("stroke"), kit.subtract(use("node"), builder.number(1))),
                    ),
                    spline_call("spline_prepare", use("spline"), builder.field(use("effective"), "segments")),
                ),
                kit.call("spline_editor_write", use("spline_editor"), use("smooth"), use("stroke")),
                kit.call("spline_editor_show", use("spline_editor")),
                ui_call("prevent", use("event")),
                kit.return_(kit.boolean(True)),
            ),
        ),
    )
    kit.dependency(
        statements,
        "spline_editor_version",
        ["spline_editor"],
        ["spline_editor_ref"],
        "type_i32",
        builder.return_(kit.value_copy(state_field("version"), "type_i32")),
    )

    # --- drawing ---
    # A channel's glyph at (x, y) for the values `first_value` (the channel's slot) and `second_value` (the next).
    kit.dependency(
        statements,
        "spline_editor_glyph",
        ["canvas", "descriptor", "x", "y", "first_value", "second_value"],
        ["canvas_shared_ref", "channel_descriptor_ref", "type_f64", "type_f64", "type_f64", "type_f64"],
        "type_void",
        builder.sequence(
            builder.let("scale", descriptor_field("scale")),
            builder.match_of(
                descriptor_field("kind"),
                "_",
                None,
                entry(
                    "radius",
                    canvas_call(
                        "canvas_circle",
                        use("canvas"),
                        use("x"),
                        use("y"),
                        kit.fmax(kit.multiply(kit.fabs(use("first_value")), use("scale")), builder.number(0.01)),
                        kit.boolean(False),
                    ),
                ),
                entry(
                    "angle",
                    builder.sequence(
                        builder.let("radians", kit.multiply(use("first_value"), builder.number(0.017453292519943295))),
                        canvas_call(
                            "canvas_line",
                            use("canvas"),
                            use("x"),
                            use("y"),
                            kit.add(use("x"), kit.multiply(math_call("math_cos", use("radians")), use("scale"))),
                            kit.add(use("y"), kit.multiply(math_call("math_sin", use("radians")), use("scale"))),
                        ),
                    ),
                ),
                entry(
                    "point",
                    builder.sequence(
                        canvas_call(
                            "canvas_line",
                            use("canvas"),
                            use("x"),
                            use("y"),
                            kit.add(use("x"), kit.multiply(use("first_value"), use("scale"))),
                            kit.add(use("y"), kit.multiply(use("second_value"), use("scale"))),
                        ),
                    ),
                ),
            ),
        ),
    )

    def glyph(descriptor, x_, y_, first_value, second_value):
        return kit.call("spline_editor_glyph", use("canvas"), descriptor, x_, y_, first_value, second_value)

    kit.dependency(
        statements,
        "spline_editor_draw",
        ["spline_editor", "canvas", "alpha"],
        ["spline_editor_mut", "canvas_shared_ref", "type_f64"],
        "type_void",
        builder.sequence(
            builder.let("pixel", kit.divide(builder.number(1), canvas_call("canvas_scale", use("canvas")))),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                kit.call("spline_editor_count", use("spline_editor")),
                "strokes",
                builder.let("id", kit.call("spline_editor_id", use("spline_editor"), use("i"))),
                with_spline(
                    use("id"),
                    "ref",
                    builder.let("segments", kit.ref(builder.field(use("effective"), "segments"), "segments")),
                    # the sample scratch, written per stroke (the layer is taken mutably for it)
                    builder.let("samples", kit.mut(state_field("samples"), "samples")),
                    builder.let("selected", kit.boolean(False)),
                    with_selected(
                        builder.sequence(),
                        builder.module_builder.set(use("selected"), kit.equal(use("id"), use("stroke"))),
                    ),
                    canvas_call(
                        "canvas_style",
                        use("canvas"),
                        white(builder, kit, use("alpha")),
                        kit.if_else(use("selected"), f64(2), f64(1.25)),
                        constant(builder, kit, "canvas_blend", "normal"),
                    ),
                    draw_segments(builder, kit, spline_call, canvas_call, use("canvas"), use("segments")),
                    canvas_call("canvas_stroke", use("canvas")),
                    kit.for_(
                        "node_index",
                        kit.number(0, "type_usize"),
                        spline_call("spline_count", use("spline")),
                        "nodes",
                        canvas_call(
                            "canvas_circle",
                            use("canvas"),
                            node_field(use("spline"), "x", use("node_index")),
                            node_field(use("spline"), "y", use("node_index")),
                            kit.multiply(use("pixel"), kit.if_else(use("selected"), f64(3.5), f64(2))),
                            kit.boolean(True),
                        ),
                    ),
                    kit.if_(kit.not_(use("selected")), kit.continue_("strokes")),
                    # the active channel along the stroke, faded
                    *descriptor_at(state_field("active")),
                    spline_call("spline_sample", use("spline"), use("segments"), f64(GLYPH_SPACING), use("samples")),
                    canvas_call(
                        "canvas_style",
                        use("canvas"),
                        white(builder, kit, kit.multiply(use("alpha"), builder.number(0.3))),
                        f64(1),
                        constant(builder, kit, "canvas_blend", "normal"),
                    ),
                    kit.for_(
                        "sample_index",
                        kit.number(0, "type_usize"),
                        count(use("samples")),
                        "glyphs",
                        glyph(
                            use("descriptor"),
                            element_field(use("samples"), "x", use("sample_index")),
                            element_field(use("samples"), "y", use("sample_index")),
                            sample_channel_at(
                                kit, builder, use("samples"), use("sample_index"), descriptor_field("slot")
                            ),
                            sample_channel_at(
                                kit,
                                builder,
                                use("samples"),
                                use("sample_index"),
                                kit.add(descriptor_field("slot"), builder.number(1)),
                            ),
                        ),
                    ),
                    # the selected node's channels: the active one strong with its handle, the others faint
                    with_selected(
                        kit.continue_("strokes"),
                        builder.let("selected_node", use("node")),
                        kit.for_(
                            "channel",
                            kit.number(0, "type_usize"),
                            builder.field(state_field("channels"), "len"),
                            "channels",
                            builder.let(
                                "each_descriptor",
                                kit.ref(
                                    kit.call_method(state_field("channels"), "at", use("channel")), "channel_descriptor"
                                ),
                            ),
                            builder.let("strong", kit.equal(use("channel"), state_field("active"))),
                            canvas_call(
                                "canvas_style",
                                use("canvas"),
                                white(
                                    builder,
                                    kit,
                                    kit.multiply(use("alpha"), kit.if_else(use("strong"), f64(1), f64(0.2))),
                                ),
                                kit.if_else(use("strong"), f64(2), f64(1)),
                                constant(builder, kit, "canvas_blend", "normal"),
                            ),
                            glyph(
                                use("each_descriptor"),
                                node_field(use("spline"), "x", use("selected_node")),
                                node_field(use("spline"), "y", use("selected_node")),
                                channel_place(
                                    use("spline"), use("selected_node"), builder.field(use("each_descriptor"), "slot")
                                ),
                                channel_place(
                                    use("spline"),
                                    use("selected_node"),
                                    kit.add(builder.field(use("each_descriptor"), "slot"), builder.number(1)),
                                ),
                            ),
                        ),
                        *widget_end(use("spline"), use("selected_node")),
                        canvas_call(
                            "canvas_style",
                            use("canvas"),
                            white(builder, kit, use("alpha")),
                            f64(1),
                            constant(builder, kit, "canvas_blend", "normal"),
                        ),
                        canvas_call(
                            "canvas_circle",
                            use("canvas"),
                            use("widget_x"),
                            use("widget_y"),
                            kit.multiply(use("pixel"), builder.number(4)),
                            kit.boolean(True),
                        ),
                        # Bézier handles of its segments
                        canvas_call(
                            "canvas_style",
                            use("canvas"),
                            white(builder, kit, kit.multiply(use("alpha"), builder.number(0.6))),
                            f64(1),
                            constant(builder, kit, "canvas_blend", "normal"),
                        ),
                        kit.if_(
                            bezier_before(use("spline"), use("selected_node")),
                            canvas_call(
                                "canvas_line",
                                use("canvas"),
                                node_field(use("spline"), "x", use("selected_node")),
                                node_field(use("spline"), "y", use("selected_node")),
                                *handle(use("spline"), use("selected_node"), "in_"),
                            ),
                            canvas_call(
                                "canvas_circle",
                                use("canvas"),
                                *handle(use("spline"), use("selected_node"), "in_"),
                                kit.multiply(use("pixel"), builder.number(3)),
                                kit.boolean(True),
                            ),
                        ),
                        kit.if_(
                            bezier_after(use("spline"), use("selected_node")),
                            canvas_call(
                                "canvas_line",
                                use("canvas"),
                                node_field(use("spline"), "x", use("selected_node")),
                                node_field(use("spline"), "y", use("selected_node")),
                                *handle(use("spline"), use("selected_node"), "out_"),
                            ),
                            canvas_call(
                                "canvas_circle",
                                use("canvas"),
                                *handle(use("spline"), use("selected_node"), "out_"),
                                kit.multiply(use("pixel"), builder.number(3)),
                                kit.boolean(True),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    kit.finish(statements)
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
