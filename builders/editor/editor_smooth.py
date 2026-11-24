"""editor-smooth.atz: smoothing recorded strokes into splines (llvm target; dependencies over vector-spline.atz,
typed with the ecosystem's libraries).

Each recorded stroke (editor-record.atz) is fitted (editor-fit.atz `fit_spline`) with a smoothing amount (mm): the
stroke's own when it has one, else the layer's. The amounts are entries `{"a": amount}` of two sections of the
document the layer registers: the layer's own amount is the one entry (id 0) of `layer_key`'s, a stroke's own is
entry `id` of `key`'s (1 mm when neither). A stroke's fit changes
only with its amount (a recording never changes), so `smooth_amount` is what a later layer's edits of the fit are based
on.

The layer is two owned records. Its state (`smooth_type`: component.shared_record, a record in a cell shared by
reference count; `smooth_shared_ref` a borrow of an owner, which the exported `smooth_*` take, each holding the state's
guard for the call; another module reads a fit through `smooth.fits` under the state's reader, `smooth_read_guard`, as
`smooth_ref`, `fit_ref`) holds its fits, its controls' input elements and the selection; the editor's callable is shared
apart from it, called by a control's closure with the state released. The component (`smooth_component_type`, what
`smooth_new(store, key, layer_key, map, parent, changed)` makes and yields; `changed`, the editor's callable, owned, is
called with the event
after a control changed the document) holds the controls' listeners and button and one owner of the state: every
control's closure owns another, so the state lives while any does and none holds a bare pointer; dropping the
component removes the listeners first, then drops the state's last owner. `map` is a vec (`channel_selectors_type`,
owned: the layer takes it) of
selectors (`channel_selector_type`: `speed`, or a recorded stroke's field by its editor-record.atz `point_channel` name)
for the fit's channels, and the controls go into `parent`: the layer's amount, the selected stroke's amount and a button
giving the selected stroke the layer's amount again, each handled by a closure sharing the state, which writes the
document and then calls `changed`. `smooth_select(smooth, id)` is the stroke those controls are for (0: none).

`smooth_sync(smooth, recorder)` refits the strokes whose amount changed and follows the recorder's strokes. Fits by
stroke id, in id order (counts and positions `usize`s): `smooth_has(smooth, id)`, `smooth_count(smooth)`,
`smooth_channel_count(smooth)` (the fits' channel count), `smooth_id(smooth, i)`, `smooth_fit(smooth, i)` (the fit
record, raw: `spline` its spline and `segments` its prepared segments, valid until the next sync), `smooth_stamp(smooth,
i)` (changes when the fit does), `smooth_amount(smooth, id)`. `smooth_draw(smooth, canvas, alpha)` draws the fits.
`smooth_stale(smooth, recorder)` removes the own amounts of strokes that are gone."""

from ..collections import closure as closure_lib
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
from ..source_builder import entry
from .editor_json import expect, read_object, written
from .vector_spline import draw_segments
from . import (
    component,
    editor_canvas,
    editor_json,
    editor_memory,
    editor_record,
    editor_state,
    editor_types,
    editor_ui,
    vector_spline,
    editor_fit,
)
from ..numeric import math_llvm
from ..llvm.kit import library

# The selectors of a fit's channels: the speed, or a recorded field.
SELECTORS = ["speed"] + [editor_record.CHANNEL_VARIANTS[channel] for channel in editor_record.CHANNELS]

FILE = "editor-smooth.atz"
DEFAULT_AMOUNT = 1.0

TEXTS = {
    "text_amount": "Smoothing (mm)",
    "text_own": "This stroke (mm)",
    "text_shared": "Use the layer's smoothing",
    "key_amount": "a",
}
UI_TYPES = [
    "node_raw",
    "node_ref",
    "event_raw",
    "input_type",
    "input_ref",
    "event_callable_type",
    "listener_type",
    "button_type",
]
# The state: the store share and section, the channel map, the fits, the controls' input elements (the layer's
# amount, the selected stroke's), the selection and the fitting scratch.
STATE_FIELDS = [
    ("store", "store_type"),
    ("section", "section_type"),
    ("layer_section", "section_type"),
    ("map", "channel_selectors_type"),
    ("fits", "fits_type"),
    ("selected", "option_i32_type"),
    ("amount_input", "input_type"),
    ("own_input", "input_type"),
    ("stamp", "type_i32"),
    ("track", "track_type"),
    ("speeds", "f64s_type"),
]
# The component: the controls (dropped first, in order: the two amount inputs' listeners and the button giving the
# shared amount back), the state's owner and the editor's callable (shared apart from the state: a control's closure
# calls it with the state released, since the editor then reads the layer again).
COMPONENT_FIELDS = [
    ("amount_listener", "listener_type"),
    ("own_listener", "listener_type"),
    ("shared_button", "button_type"),
    ("state", "smooth_type"),
    ("change", "change_type"),
]

TYPE_EXPORTS = [
    "smooth_type",
    "smooth_shared_ref",
    "smooth_clone",
    "smooth_ref",
    "smooth_read_guard",
    "smooth_component_type",
    "fit_ref",
    "channel_selector_type",
    "channel_selectors_type",
    "channel_selectors_new",
] + ["channel_selector_" + selector for selector in SELECTORS]
EXPORTS = [
    "smooth_new",
    "smooth_select",
    "smooth_sync",
    "smooth_has",
    "smooth_count",
    "smooth_channel_count",
    "smooth_id",
    "smooth_stamp",
    "smooth_amount",
    "smooth_draw",
    "smooth_stale",
]


SPLINE_TYPES = [prefix + "_" + part for prefix in ["spline", "segments"] for part in ["type", "ref", "mut"]]
FIT_TYPES = ["track_" + part for part in ["type", "ref", "mut"]] + ["track_sample_make"]


def module(builder):
    kit = component.StateKit(builder, "smooth", [name for name in EXPORTS if name != "smooth_new"])
    statements = []
    kit.bind(statements)
    imports(
        builder,
        statements,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("idmap", "idmap-llvm.atz"),
        ("option", "option-llvm.atz"),
        ("enum", "enum-llvm.atz"),
        ("types", editor_types.FILE),
        ("state", editor_state.FILE),
        ("ui", editor_ui.FILE),
        ("canvas", editor_canvas.FILE),
        ("recorder", editor_record.FILE),
        ("spline", vector_spline.FILE),
        ("fit", editor_fit.FILE),
        ("json", editor_json.FILE),
        ("math", math_llvm.FILE),
        ("closure", closure_lib.FILE),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    import_names(builder, statements, "ui", UI_TYPES)
    import_names(builder, statements, "canvas", ["canvas_shared_ref"])
    import_names(
        builder,
        statements,
        "recorder",
        ["recorder_ref", "stroke_ref", "points_ref", "point_channel_type"]
        + ["point_channel_" + selector for selector in SELECTORS[1:]],
    )
    enum(builder, statements, "channel_selector", SELECTORS)
    vec(builder, statements, "channel_selectors", "channel_selector_type")
    import_names(builder, statements, "state", ["store_type", "store_shared_ref", "section_type"])
    import_names(builder, statements, "spline", SPLINE_TYPES)
    import_names(builder, statements, "fit", FIT_TYPES)
    record(
        builder,
        statements,
        "fit",
        [
            ("id", "type_i32"),
            ("raw_stamp", "option_i32_type"),
            ("stamp", "type_i32"),
            ("amount", "type_f64"),
            ("spline", "spline_type"),
            ("segments", "segments_type"),
        ],
    )
    vec(builder, statements, "fits", "fit_type", library="idmap")
    statements.append(builder.let("shared", builder.import_local("shared", "shared-llvm.atz")))
    statements.append(builder.let("cell", builder.import_local("cell", "cell-llvm.atz")))
    statements.append(builder.let("memory", builder.import_local("memory", editor_memory.FILE)))
    component.shared_record(builder, statements, "smooth", STATE_FIELDS)
    component.shared_cell(builder, statements, "change", "event_callable_type")
    record(builder, statements, "smooth_component", COMPONENT_FIELDS)
    # the controls as `smooth_new` makes them under the state's writer
    statements.append(
        builder.let(
            "smooth_controls_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(name, builder.use(type_name)) for name, type_name in COMPONENT_FIELDS[:3]]),
            ),
        )
    )
    for name, text in TEXTS.items():
        kit.text(statements, name, text)
    use = builder.use
    f64 = kit.f64

    def library_call(name):
        return lambda function, *arguments: kit.library_call(name, function, *arguments)

    json_call, state_call, ui_call, canvas_call, recorder_call, spline_call, fit_call, types_call, math_call = (
        library_call(name)
        for name in [
            "json",
            "state",
            "ui",
            "canvas",
            "recorder",
            "spline",
            "fit",
            "types",
            "math",
        ]
    )

    def text_string(name):
        return kit.string_constant(name)

    def smooth_field(name):
        return builder.field(use("smooth"), name)

    def with_fit(id_, kind, *body_):
        """A statement running `body_` with `current_fit` a borrow (`kind`: ref or mut) of the fit of stroke `id_` (one
        the order lists is in the map: a missing one traps)."""
        return with_entry(builder, kit, smooth_field("fits"), id_, "current_fit", kind, "fit", *body_)

    def at(elements, name, i):
        """The place of the field `name` of element `i` of the vec `elements` (a track, a stroke's points)."""
        return builder.field(kit.call_method(elements, "at", i), name)

    # The amount of entry `id` of the section `section` (the strokes' or the layer's), none when it has none.
    kit.dependency(
        statements,
        "smooth_entry_inner",
        ["smooth", "section", "id"],
        ["smooth_ref", "section_type", "type_i32"],
        "option_f64_type",
        builder.match_of(
            state_call("store_get", smooth_field("store"), use("section"), use("id")),
            "text",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.let("parser", json_call("json_parser_new", use("text"))),
                    builder.let("amount", f64(0)),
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
                                        builder.module_builder.set(
                                            use("amount"), json_call("json_read_f64", use("event"))
                                        ),
                                    )
                                ],
                            )
                        ],
                    ),
                    kit.return_(kit.call("option_f64_some", use("amount"))),
                ),
            ),
            entry("none", kit.return_(kit.call("option_f64_none"))),
        ),
    )
    # The layer's own amount (its section's one entry), the default when it has none.
    kit.dependency(
        statements,
        "smooth_layer",
        ["smooth"],
        ["smooth_ref"],
        "type_f64",
        builder.return_(
            builder.match_of(
                kit.call("smooth_entry_inner", use("smooth"), smooth_field("layer_section"), kit.i32(0)),
                "shared",
                None,
                entry("some", use("shared")),
                entry("none", f64(DEFAULT_AMOUNT)),
            )
        ),
    )
    # The amount stroke `id` is fitted with: its own, else the layer's.
    kit.dependency(
        statements,
        "smooth_amount",
        ["smooth", "id"],
        ["smooth_ref", "type_i32"],
        "type_f64",
        builder.return_(
            builder.match_of(
                kit.call("smooth_entry_inner", use("smooth"), smooth_field("section"), use("id")),
                "own",
                None,
                entry("some", use("own")),
                entry("none", kit.call("smooth_layer", use("smooth"))),
            )
        ),
    )
    kit.dependency(
        statements,
        "smooth_put_inner",
        ["smooth", "section", "id", "amount"],
        ["smooth_mut", "section_type", "type_i32", "type_f64"],
        "type_void",
        builder.sequence(
            builder.let("writer", json_call("json_writer_new", kit.call("bytes_new", builder.tuple()))),
            json_call("json_writer_object_begin", use("writer")),
            json_call("json_writer_key", use("writer"), text_string("key_amount")),
            json_call("json_writer_f64", use("writer"), use("amount")),
            json_call("json_writer_object_end", use("writer")),
            state_call("store_put", smooth_field("store"), use("section"), use("id"), written(builder, use("writer"))),
        ),
    )

    def or_zero(option):
        """A recorded field's value, 0 where the device gave none."""
        return builder.match_of(option, "__value", None, entry("some", use("__value")), entry("none", f64(0)))

    def channel_count():
        """The channel count: the map's length (the selectors the fits' channels read)."""
        return kit.number(builder.field(smooth_field("map"), "len"), "type_usize")

    def widget_element(name):
        """A range control's input element (`amount_input`, `own_input`) as a reference."""
        return builder.module_builder.as_(smooth_field(name), kit.lower_use("input_ref"))

    # The controls show the layer's amount and the selected stroke's.
    kit.dependency(
        statements,
        "smooth_show",
        ["smooth"],
        ["smooth_ref"],
        "type_void",
        builder.sequence(
            ui_call("set_value", widget_element("amount_input"), kit.call("smooth_layer", use("smooth"))),
            builder.match_of(
                smooth_field("selected"),
                "stroke_id",
                None,
                entry(
                    "some",
                    ui_call(
                        "set_value",
                        widget_element("own_input"),
                        kit.call("smooth_amount", use("smooth"), use("stroke_id")),
                    ),
                ),
                entry(
                    "none",
                    ui_call("set_value", widget_element("own_input"), kit.call("smooth_layer", use("smooth"))),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "smooth_select",
        ["smooth", "id"],
        ["smooth_mut", "option_i32_type"],
        "type_void",
        builder.sequence(kit.set(smooth_field("selected"), use("id")), kit.call("smooth_show", use("smooth"))),
    )
    # The controls' handlers: the layer's amount, the selected stroke's own amount, back to the shared amount.
    kit.dependency(
        statements,
        "smooth_on_amount",
        ["smooth"],
        ["smooth_mut"],
        "type_void",
        # the section is read before the call (as in smooth_on_own): a call's arguments coexist, so
        # `smooth.layer_section` beside `smooth` borrowed mutably is refused
        builder.sequence(
            builder.let("layer_section", smooth_field("layer_section")),
            kit.call(
                "smooth_put_inner",
                use("smooth"),
                use("layer_section"),
                kit.i32(0),
                ui_call("value", widget_element("amount_input")),
            ),
        ),
    )
    kit.dependency(
        statements,
        "smooth_on_own",
        ["smooth"],
        ["smooth_mut"],
        "type_void",
        builder.match_of(
            smooth_field("selected"),
            "stroke_id",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.let("stroke_section", smooth_field("section")),
                    kit.call(
                        "smooth_put_inner",
                        use("smooth"),
                        use("stroke_section"),
                        use("stroke_id"),
                        ui_call("value", widget_element("own_input")),
                    ),
                ),
            ),
            entry("none", builder.sequence()),
        ),
    )
    kit.dependency(
        statements,
        "smooth_on_shared",
        ["smooth"],
        ["smooth_mut"],
        "type_void",
        builder.match_of(
            smooth_field("selected"),
            "stroke_id",
            None,
            entry("some", state_call("store_delete", smooth_field("store"), smooth_field("section"), use("stroke_id"))),
            entry("none", builder.sequence()),
        ),
    )
    # The controls' closures (editor-ui's `event_callable`): each captures the layer and the editor's callable, runs its
    # handler (the state's writer held), then the editor's `changed` with the event (the state released: the editor
    # reads the layer again).
    for name, handler in [
        ("amount_make", "smooth_on_amount"),
        ("own_make", "smooth_on_own"),
        ("shared_make", "smooth_on_shared"),
    ]:
        capture = builder.field(builder.use("self"), "smooth")
        change = builder.field(builder.use("self"), "change")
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
                                    entry("smooth", builder.use("smooth_type")),
                                    entry("change", builder.use("change_type")),
                                ),
                            ),
                            entry(
                                "body",
                                builder.stage(
                                    builder.sequence(
                                        builder.sequence(
                                            *component.guarded(builder, kit, "smooth", capture, "smooth"),
                                            kit.call(handler, use("smooth")),
                                        ),
                                        component.notify(
                                            builder,
                                            kit,
                                            "change",
                                            change,
                                            kit.call_method(builder.use("arg"), "move", builder.tuple()),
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

    def closure(name):
        """An owned closure owning a share of the layer's state and of the editor's callable (in `smooth_new`)."""
        return component.notifying_closure(builder, kit, name, "smooth")

    kit.dependency(
        statements,
        "smooth_new",
        ["store", "key", "layer_key", "map", "parent", "changed"],
        ["store_shared_ref", "string_type", "string_type", "channel_selectors_type", "node_ref", "event_callable_type"],
        "smooth_component_type",
        builder.sequence(
            builder.let("section", state_call("store_section", use("store"), use("key"))),
            builder.let("layer_section", state_call("store_section", use("store"), use("layer_key"))),
            # the controls' rows and inputs (the state owns the inputs; their listeners come after the state)
            *[
                statement
                for name, text in [("amount_input", "text_amount"), ("own_input", "text_own")]
                for statement in [
                    builder.let("row", ui_call("row", use("parent"), text_string(text))),
                    builder.let(
                        name,
                        ui_call(
                            "input_range",
                            use("row"),
                            f64(0),
                            f64(10),
                            f64(0.05),
                            f64(DEFAULT_AMOUNT),
                        ),
                    ),
                ]
            ],
            builder.let(
                "change_owner",
                component.shared_value(
                    builder, kit, "change", kit.call_method(use("changed"), "move", builder.tuple())
                ),
            ),
            builder.let(
                "smooth_owner",
                component.shared_new(
                    builder,
                    kit,
                    "smooth",
                    [
                        # the component is an owner of the shared store
                        ("store", state_call("store_share", use("store"))),
                        ("section", use("section")),
                        ("layer_section", use("layer_section")),
                        ("map", kit.call_method(use("map"), "move", builder.tuple())),
                        ("fits", kit.call("fits_new", builder.tuple())),
                        ("selected", kit.call("option_i32_none")),
                        ("amount_input", kit.call_method(use("amount_input"), "move", builder.tuple())),
                        ("own_input", kit.call_method(use("own_input"), "move", builder.tuple())),
                        ("stamp", kit.i32(0)),
                        ("track", fit_call("track_new")),
                        ("speeds", kit.call("f64s_new", builder.tuple())),
                    ],
                ),
            ),
            # the controls' listeners and the button, each with a closure sharing the state (the inputs reached under
            # the state's writer, which ends with the block), then the component record once
            builder.let(
                "controls",
                component.made_under(
                    builder,
                    kit,
                    "smooth",
                    use("smooth_owner"),
                    "smooth",
                    "smooth_controls_type",
                    [name for name, _ in COMPONENT_FIELDS[:3]],
                    *[
                        builder.let(control, ui_call("listen_input", smooth_field(name), closure(make)))
                        for control, name, make in [
                            ("amount_listener", "amount_input", "amount_make"),
                            ("own_listener", "own_input", "own_make"),
                        ]
                    ],
                    builder.let(
                        "shared_button",
                        ui_call("button", use("parent"), text_string("text_shared"), closure("shared_make")),
                    ),
                ),
            ),
            builder.return_(
                kit.call(
                    "smooth_component_make",
                    builder.record(
                        *[
                            entry(field, builder.field(use("controls"), field))
                            for field in ["amount_listener", "own_listener", "shared_button"]
                        ],
                        entry("state", kit.call_method(use("smooth_owner"), "move", builder.tuple())),
                        entry("change", kit.call_method(use("change_owner"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    kit.dependency(
        statements,
        "smooth_has",
        ["smooth", "id"],
        ["smooth_ref", "type_i32"],
        "type_bool",
        builder.return_(
            builder.match_of(
                kit.call_method(smooth_field("fits"), "index_of", use("id")),
                "_",
                None,
                entry("some", kit.boolean(True)),
                entry("none", kit.boolean(False)),
            )
        ),
    )
    # The track of the stroke `stroke`: its time, position and, per selector of the map, the field or the speed (the
    # speeds come from the track once its positions and times are in).
    kit.dependency(
        statements,
        "smooth_track",
        ["smooth", "stroke"],
        ["smooth_mut", "stroke_ref"],
        "type_void",
        builder.sequence(
            builder.let("track", kit.mut(smooth_field("track"), "track")),
            builder.let("speeds", kit.mut(smooth_field("speeds"), "f64s")),
            builder.let("points", kit.ref(builder.field(use("stroke"), "points"), "points")),
            kit.call_method(use("track"), "clear", builder.tuple()),
            builder.let("sample_count", kit.number(builder.field(use("points"), "len"), "type_usize")),
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                use("sample_count"),
                "samples",
                builder.let("sample_channels", kit.call("f64s_new", builder.tuple())),
                kit.for_(
                    "channel",
                    kit.number(0, "type_usize"),
                    channel_count(),
                    "channels",
                    kit.call_method(
                        use("sample_channels"),
                        "push",
                        builder.match_of(
                            kit.call_method(smooth_field("map"), "at", use("channel")),
                            "_",
                            None,
                            entry("speed", f64(0)),
                            *[
                                entry(
                                    name,
                                    or_zero(
                                        recorder_call(
                                            "recorder_stroke_channel",
                                            use("stroke"),
                                            constant(builder, kit, "point_channel", name),
                                            use("j"),
                                        )
                                    ),
                                )
                                for name in SELECTORS[1:]
                            ],
                        ),
                    ),
                ),
                kit.call_method(
                    use("track"),
                    "push",
                    kit.call(
                        "track_sample_make",
                        builder.record(
                            # the sample's time and position, 0 where the device gave none
                            *[entry(field, or_zero(at(use("points"), field, use("j")))) for field in ["t", "x", "y"]],
                            entry("channels", kit.call_method(use("sample_channels"), "move", builder.tuple())),
                        ),
                    ),
                ),
            ),
            fit_call("fit_speeds", use("track"), use("speeds")),
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                use("sample_count"),
                "speeds",
                kit.for_(
                    "channel",
                    kit.number(0, "type_usize"),
                    channel_count(),
                    "channels",
                    builder.match_of(
                        kit.call_method(smooth_field("map"), "at", use("channel")),
                        "_",
                        None,
                        entry(
                            "speed",
                            kit.set(
                                kit.call_method(at(use("track"), "channels", use("j")), "at", use("channel")),
                                kit.call_method(use("speeds"), "at", use("j")),
                            ),
                        ),
                        *[entry(name, builder.sequence()) for name in SELECTORS[1:]],
                    ),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "smooth_sync",
        ["smooth", "recorder"],
        ["smooth_mut", "recorder_ref"],
        "type_void",
        builder.sequence(
            state_call("store_changed_clear", smooth_field("store"), smooth_field("section")),
            # fits of strokes no longer recorded go (from the end: the positions shift)
            builder.sequence(
                builder.let("fits", kit.mut(smooth_field("fits"), "fits")),
                builder.let("i", kit.number(builder.field(use("fits"), "len"), "type_usize")),
                kit.loop(
                    "gone",
                    kit.if_(kit.less_equal(use("i"), builder.number(0)), kit.break_("gone")),
                    builder.module_builder.set(use("i"), kit.subtract(use("i"), builder.number(1))),
                    builder.let("fit_id", kit.call_method(use("fits"), "id_at", use("i"))),
                    kit.if_(
                        kit.not_(recorder_call("recorder_has", use("recorder"), use("fit_id"))),
                        builder.sequence(builder.let("removed", kit.call_method(use("fits"), "remove", use("fit_id")))),
                    ),
                ),
            ),
            kit.for_(
                "stroke_index",
                kit.number(0, "type_usize"),
                recorder_call("recorder_count", use("recorder")),
                "strokes",
                builder.let("id", recorder_call("recorder_id", use("recorder"), use("stroke_index"))),
                builder.let("amount", kit.call("smooth_amount", use("smooth"), use("id"))),
                kit.if_(
                    kit.not_(kit.call("smooth_has", use("smooth"), use("id"))),
                    kit.call_method(
                        smooth_field("fits"),
                        "put",
                        builder.tuple(
                            use("id"),
                            kit.call(
                                "fit_make",
                                builder.record(
                                    entry("id", use("id")),
                                    entry("raw_stamp", kit.call("option_i32_none")),
                                    entry("stamp", kit.i32(0)),
                                    entry("amount", f64(0)),
                                    entry("spline", spline_call("spline_new", channel_count())),
                                    entry("segments", spline_call("segments_new")),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let("recorded_stamp", recorder_call("recorder_stamp", use("recorder"), use("stroke_index"))),
                # the fit is borrowed in short blocks: the track is made between them through `smooth` itself
                with_fit(
                    use("id"),
                    "ref",
                    builder.match_of(
                        builder.field(use("current_fit"), "raw_stamp"),
                        "fit_raw_stamp",
                        None,
                        entry(
                            "some",
                            kit.if_(
                                kit.and_(
                                    kit.equal(use("fit_raw_stamp"), use("recorded_stamp")),
                                    kit.equal(builder.field(use("current_fit"), "amount"), use("amount")),
                                ),
                                kit.continue_("strokes"),
                            ),
                        ),
                        entry("none", builder.sequence()),
                    ),
                ),
                builder.match_of(
                    kit.call_method(builder.field(use("recorder"), "strokes"), "get", use("id")),
                    "stroke_payload",
                    None,
                    entry(
                        "some",
                        kit.call(
                            "smooth_track",
                            use("smooth"),
                            kit.ref(kit.at(use("stroke_payload"), 0), "stroke"),
                        ),
                    ),
                    entry("none", trap(builder)),
                ),
                kit.set(smooth_field("stamp"), kit.add(smooth_field("stamp"), builder.number(1))),
                with_fit(
                    use("id"),
                    "mut",
                    kit.set(
                        builder.field(use("current_fit"), "raw_stamp"),
                        kit.call("option_i32_some", use("recorded_stamp")),
                    ),
                    kit.set(builder.field(use("current_fit"), "amount"), use("amount")),
                    fit_call(
                        "fit_spline",
                        smooth_field("track"),
                        channel_count(),
                        use("amount"),
                        builder.field(use("current_fit"), "spline"),
                    ),
                    spline_call(
                        "spline_prepare",
                        builder.field(use("current_fit"), "spline"),
                        builder.field(use("current_fit"), "segments"),
                    ),
                    kit.set(builder.field(use("current_fit"), "stamp"), smooth_field("stamp")),
                ),
            ),
            kit.call("smooth_show", use("smooth")),
        ),
    )
    kit.dependency(
        statements,
        "smooth_count",
        ["smooth"],
        ["smooth_ref"],
        "type_usize",
        builder.return_(kit.value_copy(builder.field(smooth_field("fits"), "len"), "type_usize")),
    )
    kit.dependency(
        statements, "smooth_channel_count", ["smooth"], ["smooth_ref"], "type_usize", builder.return_(channel_count())
    )
    kit.dependency(
        statements,
        "smooth_id",
        ["smooth", "i"],
        ["smooth_ref", "type_usize"],
        "type_i32",
        builder.return_(kit.call_method(smooth_field("fits"), "id_at", use("i"))),
    )
    kit.dependency(
        statements,
        "smooth_stamp",
        ["smooth", "i"],
        ["smooth_ref", "type_usize"],
        "type_i32",
        with_fit(
            kit.call_method(smooth_field("fits"), "id_at", use("i")),
            "ref",
            kit.return_(kit.value_copy(builder.field(use("current_fit"), "stamp"), "type_i32")),
        ),
    )
    kit.dependency(
        statements,
        "smooth_draw",
        ["smooth", "canvas", "alpha"],
        ["smooth_ref", "canvas_shared_ref", "type_f64"],
        "type_void",
        builder.sequence(
            canvas_call(
                "canvas_style",
                use("canvas"),
                white(builder, kit, use("alpha")),
                f64(1.5),
                constant(builder, kit, "canvas_blend", "normal"),
            ),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                kit.call("smooth_count", use("smooth")),
                "fits",
                with_fit(
                    kit.call_method(smooth_field("fits"), "id_at", use("i")),
                    "ref",
                    builder.let("segments", kit.ref(builder.field(use("current_fit"), "segments"), "segments")),
                    draw_segments(builder, kit, spline_call, canvas_call, use("canvas"), use("segments")),
                ),
                canvas_call("canvas_stroke", use("canvas")),
            ),
        ),
    )
    kit.dependency(
        statements,
        "smooth_stale",
        ["smooth", "recorder"],
        ["smooth_mut", "recorder_ref"],
        "type_void",
        builder.sequence(
            builder.let("i", kit.number(0, "type_usize")),
            kit.loop(
                "entries",
                kit.if_(
                    kit.greater_equal(
                        use("i"), state_call("store_count", smooth_field("store"), smooth_field("section"))
                    ),
                    kit.break_("entries"),
                ),
                builder.let("id", state_call("store_id_at", smooth_field("store"), smooth_field("section"), use("i"))),
                kit.if_(
                    kit.not_(recorder_call("recorder_has", use("recorder"), use("id"))),
                    state_call("store_delete", smooth_field("store"), smooth_field("section"), use("id")),
                    kit.continue_("entries"),
                ),
                builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1))),
            ),
        ),
    )
    kit.finish(statements)
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
