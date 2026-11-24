"""editor-raster.atz: painting the edited splines with a bristle brush into an image, and the PNG of it (llvm target;
dependencies over raster-brush.atz, typed with the ecosystem's libraries).

The settings are entry 0 of the document's section the layer registers: `{"dpi": d, "model": "rgb"|"km", "c": [[r, g,
b], [r, g, b], [r, g, b]], "b": [radius, bristles, bristle, deposit, pickup, reload, dry_from, dry_to, tilt, seed],
"out":
"path"}`: the resolution, the color model (raster-color.atz: RGB or Kubelka-Munk), three inks the brush runs
through over the strokes, the brush (raster-brush.atz's fields) and the PNG's path (from the ide's directory).

Every change upstream or of the settings starts the painting over at full resolution once nothing has changed for
DEBOUNCE_MILLISECONDS: the image covers the strokes and the brush's reach; the painting runs a few milliseconds each
frame (abandoned for a fresh one when something changes on the way), and the painted tiles show as they are done. When
it is done the PNG is ready.

The layer is two owned records. Its state (`raster_type`: component.shared_record, a record in a cell shared by
reference count; `raster_shared_ref` a borrow of an owner, which the exported `raster_*` take, each holding the state's
guard for the call; `raster_png`/`raster_path` are copies) owns its image, job, textures, buffers, settings and the
controls' elements (owned duplicates the handlers read and set). The component (`raster_component_type`, what
`raster_new(store, key, channel_pressure, channel_speed, channel_tilt_x, channel_tilt_y, parent, changed)` makes with
its controls in `parent` and yields; `channel_pressure`, `channel_speed`, `channel_tilt_x`, `channel_tilt_y`: the
splines' pressure, speed and tilt channel slots, options) owns the controls and one owner of the state (`state`); each
control's closure owns another share of the state, so none holds a bare pointer, and the component's drop removes the
controls before the state's last owner goes. A change writes the settings and then calls the editor's callable `changed`
(editor-ui.atz `event_callable`, owned; shared apart from the state, called with it released) with the event.
`raster_sync(raster)` follows the document. Each
frame `raster_frame(raster, spline_editor, canvas_state)` paints (editor-spline.atz's splines; the tiles shown on the
canvas `canvas_state`) and is true when a PNG is ready: `raster_png(raster)` and `raster_path(raster)` (`str` views; the
editor writes it, then calls `raster_written(raster, status)`). `raster_draw(raster, canvas_state, alpha)` shows the
image."""

from ..collections import closure as closure_lib
from ..source_builder import entry
from .component import constant, imports, record, trap, import_names, vec, with_entry
from .editor_json import expect, read_array, read_object, written
from . import (
    component,
    editor_canvas,
    editor_json,
    editor_memory,
    editor_spline,
    editor_state,
    editor_types,
    editor_ui,
    image_png,
    raster_brush,
    raster_color,
    raster_tiles,
    vector_spline,
)
from ..numeric import text_llvm
from ..llvm.kit import library
from .raster_brush import BRUSH_FIELDS, BRUSH_INTEGERS
from .raster_tiles import TILE
from .vector_spline import CONTROL_COLUMNS, sample_channel_at

FILE = "editor-raster.atz"
DEBOUNCE_MILLISECONDS = 300.0
SLICE_MILLISECONDS = 10.0
# Dabs per brush step within a slice.
SLICE_DABS = 32
# The largest image, in tiles (TILE x TILE pixels; about 40 megapixels).
MAX_TILES = 640

DEFAULTS = {
    "dpi": 300.0,
    "model": "km",
    "c": [(0.12, 0.25, 0.75), (0.80, 0.15, 0.30), (0.95, 0.80, 0.10)],
    "b": {
        "radius": 3.0,
        "bristles": 64,
        "bristle": 0.12,
        "deposit": 0.15,
        "pickup": 0.04,
        "reload": 0.25,
        "dry_from": 150.0,
        "dry_to": 600.0,
        "tilt": 0.5,
        "seed": 1,
    },
    "out": "calligraphy.png",
}
# The brush controls: (field, label, min, max, step).
BRUSH_CONTROLS = [
    ("radius", "Brush radius (mm)", 0.5, 15, 0.1),
    ("bristles", "Bristles", 4, 512, 1),
    ("bristle", "Bristle size", 0.03, 0.5, 0.01),
    ("deposit", "Ink flow", 0.01, 1, 0.01),
    ("pickup", "Pick up", 0, 0.5, 0.01),
    ("reload", "Reload", 0, 1, 0.01),
    ("tilt", "Tilt", 0, 2, 0.05),
    ("dry_from", "Dries from (mm/s)", 10, 2000, 10),
    ("dry_to", "Dry at (mm/s)", 10, 4000, 10),
]
# The colour models (raster-color.atz's `color_model`), in the select's order; `text_<model>` names each,
# `value_<model>` is its document name.
MODELS = ["rgb", "km"]
# The painting's phases (the union `painting`).
PHASES = ["idle", "waiting", "active"]

TEXTS = {
    "text_dpi": "Resolution (dpi)",
    "text_model": "Ink mixing",
    "text_rgb": "RGB (paint over)",
    "text_km": "Pigment (Kubelka-Munk)",
    "text_ink0": "First ink",
    "text_ink1": "Middle ink",
    "text_ink2": "Last ink",
    "text_output": "Output file",
    "text_div": "div",
    "class_status": "ed_status",
    "status_waiting": "Waiting for changes to settle",
    "status_painting": "Painting ",
    "status_percent": "%",
    "status_ready": "Painted; saving",
    "status_saved": "Saved ",
    "status_failed": "Saving failed: ",
    "status_large": "The image would be too large at this resolution",
    "status_empty": "Nothing to paint",
    "key_dpi": "dpi",
    "key_model": "model",
    "value_rgb": "rgb",
    "value_km": "km",
    "key_inks": "c",
    "key_brush": "b",
    "key_brush_radius": "radius",
    "key_brush_bristles": "bristles",
    "key_brush_bristle": "bristle",
    "key_brush_deposit": "deposit",
    "key_brush_pickup": "pickup",
    "key_brush_reload": "reload",
    "key_brush_dry_from": "dry_from",
    "key_brush_dry_to": "dry_to",
    "key_brush_tilt": "tilt",
    "key_brush_seed": "seed",
    "key_output": "out",
    "default_output": DEFAULTS["out"],
    **{"label_" + field: label for field, label, *_ in BRUSH_CONTROLS},
}
UI_TYPES = [
    "node_raw",
    "node_ref",
    "listener_type",
    "input_raw",
    "input_ref",
    "select_raw",
    "select_ref",
    "input_type",
    "select_type",
    "element_type",
    "input_widget_type",
    "select_widget_type",
    "event_callable_type",
    "rgb_type",
]

TYPE_EXPORTS = ["raster_type", "raster_shared_ref", "raster_component_type"]
EXPORTS = [
    "raster_new",
    "raster_sync",
    "raster_frame",
    "raster_png",
    "raster_path",
    "raster_written",
    "raster_draw",
]


LIB_TYPES = [
    ("canvas", ["canvas_shared_ref", "texture_type", "texture_raw"]),
    ("edit", ["spline_editor_shared_ref", "spline_editor_ref", "spline_editor_read_guard", "effective_spline_ref"]),
    (
        "spline",
        [
            "samples_type",
            "samples_ref",
            "segments_ref",
            "spline_ref",
        ],
    ),
    ("tiles", ["image_type", "image_ref", "image_mut", "rectangle_type"]),
    (
        "brush",
        [
            "brush_type",
            "job_type",
            "dab_type",
            "dabs_type",
            "dabs_mut",
            "job_mut",
        ],
    ),
    (
        "color",
        [
            "color_type",
            "color_model_type",
            "color_model_rgb",
            "color_model_km",
            "color_model_of_index",
            "rgbs_type",
            "rgbs_new",
        ],
    ),
    ("state", ["store_type", "store_shared_ref", "section_type"]),
]


def module(builder):
    kit = component.StateKit(builder, "raster", [item for item in EXPORTS if item != "raster_new"])
    statements = []
    kit.bind(statements)
    statements.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    imports(
        builder,
        statements,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("option", "option-llvm.atz"),
        ("enum", "enum-llvm.atz"),
        ("types", editor_types.FILE),
        ("state", editor_state.FILE),
        ("ui", editor_ui.FILE),
        ("canvas", editor_canvas.FILE),
        ("edit", editor_spline.FILE),
        ("spline", vector_spline.FILE),
        ("tiles", raster_tiles.FILE),
        ("brush", raster_brush.FILE),
        ("color", raster_color.FILE),
        ("json", editor_json.FILE),
        ("png", image_png.FILE),
        ("text", text_llvm.FILE),
        ("closure", closure_lib.FILE),
        ("shared", "shared-llvm.atz"),
        ("cell", "cell-llvm.atz"),
        ("memory", editor_memory.FILE),
        ("webidl", "webidl-llvm.atz"),
        ("union", "union-llvm.atz"),
    )
    # the checked downcast to an input (a new handle; none when the object is not one)
    statements.append(
        builder.let(
            "host_as_input",
            builder.call(
                builder.field(builder.use("webidl"), "cast"),
                builder.record(entry("iface", builder.string("HTMLInputElement")), entry("member", builder.string(""))),
            ),
        )
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    import_names(builder, statements, "ui", UI_TYPES)
    for library_caller, names in LIB_TYPES:
        import_names(builder, statements, library_caller, names)
    for name, element in [
        ("textures", "texture_type"),
        ("input_widgets", "input_widget_type"),
        ("input_elements", "input_type"),
    ]:
        vec(builder, statements, name, element)
    for name, element in [("texture_option", "texture_type")]:
        statements.append(
            builder.let(
                name + "_definition", builder.call(builder.field(builder.use("option"), "type"), builder.use(element))
            )
        )
        for f64 in ["type", "some", "none"]:
            statements.append(
                builder.let(
                    name + "_" + f64, builder.field(builder.use(name + "_definition"), "type" if f64 == "type" else f64)
                )
            )
    # The painting's state (`painting_type`): idle, waiting for the debounce, or active: the image and the job of the
    # painting under way (`paint_type`, owned), `done` once every dab is painted (the PNG is written, the picture
    # shown).
    record(builder, statements, "paint", [("image", "image_type"), ("job", "job_type"), ("done", "type_bool")])
    statements.append(
        builder.let(
            "painting_declaration",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(*[builder.string(item) for item in PHASES]),
            ),
        )
    )
    statements.append(
        builder.let(
            "painting",
            builder.call(
                builder.field(builder.use("union"), "implement"),
                builder.record(
                    entry("union", builder.field(builder.use("painting_declaration"), "raw")),
                    entry(
                        "payloads",
                        builder.record(
                            entry("idle", builder.field(builder.use("llvm"), "unit")),
                            entry("waiting", builder.field(builder.use("llvm"), "unit")),
                            entry("active", builder.use("paint_type")),
                        ),
                    ),
                ),
            ),
        )
    )
    statements.append(builder.let("painting_type", builder.field(builder.use("painting"), "type")))
    for phase in PHASES:
        statements.append(
            builder.let(
                "painting_" + phase,
                builder.call_method(builder.field(builder.use("painting"), "make"), "get", builder.string(phase)),
            )
        )
    component.shared_record(
        builder,
        statements,
        "raster",
        [
            ("store", "store_type"),
            ("section", "section_type"),
            ("painting", "painting_type"),
            ("seen", "option_i32_type"),
            ("model", "color_model_type"),
            ("textures", "textures_type"),
            ("paper", "texture_option_type"),
            ("tile_buffer", "bytes_type"),
            ("png", "bytes_type"),
            ("path", "bytes_type"),
            ("stops", "rgbs_type"),
            ("brush", "brush_type"),
            ("buffer", "bytes_type"),
            ("status", "element_type"),
            # the controls' elements (owned duplicates the handlers read and set): the dpi and path inputs, the model
            # select (one), the inks, the brush
            ("dpi_input", "input_type"),
            ("output_textbox", "input_type"),
            ("model_select", "select_type"),
            ("ink_elements", "input_elements_type"),
            ("brush_elements", "input_elements_type"),
            ("channel_pressure", "option_usize_type"),
            ("channel_speed", "option_usize_type"),
            ("channel_tilt_x", "option_usize_type"),
            ("channel_tilt_y", "option_usize_type"),
            ("total", "type_usize"),
            ("done", "type_usize"),
            ("dpi", "type_f64"),
            ("changed_at", "type_f64"),
        ],
    )
    # the editor's callable, shared apart from the state: the change closure calls it with the state released (the
    # editor then reads the layer again)
    component.shared_cell(builder, statements, "change", "event_callable_type")
    # the component: the controls (dropped first, in order: the dpi range, the output path textbox, the model
    # select, the three ink colours and the brush ranges of `BRUSH_CONTROLS`), the state's owner and the editor's
    # callable
    record(
        builder,
        statements,
        "raster_component",
        [
            ("dpi_listener", "listener_type"),
            ("output_listener", "listener_type"),
            ("model_listener", "listener_type"),
            ("inks", "input_widgets_type"),
            ("brush_ranges", "input_widgets_type"),
            ("state", "raster_type"),
            ("change", "change_type"),
        ],
    )
    # the controls as `raster_new` makes them under the state's writer
    statements.append(
        builder.let(
            "raster_controls_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    *[
                        entry(item, builder.use("listener_type"))
                        for item in ["dpi_listener", "output_listener", "model_listener"]
                    ],
                    *[entry(item, builder.use("input_widgets_type")) for item in ["inks", "brush_ranges"]],
                ),
            ),
        )
    )
    for name, text in TEXTS.items():
        kit.text(statements, name, text)
    use = builder.use
    f64 = kit.f64

    def library_caller(name):
        return lambda function, *arguments: kit.library_call(name, function, *arguments)

    (
        json_call,
        state_call,
        ui_call,
        canvas_call,
        edit_call,
        spline_call,
        tiles_call,
        brush_call,
        png_call,
        color_call,
        text_call,
    ) = (
        library_caller(item)
        for item in [
            "json",
            "state",
            "ui",
            "canvas",
            "edit",
            "spline",
            "tiles",
            "brush",
            "png",
            "color",
            "text",
        ]
    )

    def text_string(name):
        return kit.string_constant(name)

    def state_field(name):
        return builder.field(use("raster"), name)

    def assign(name, value):
        return builder.module_builder.set(use(name), value)

    def brush_field(name):
        return builder.field(state_field("brush"), name)

    def brush_value(name, value):
        """The brush field `name`'s constant `value` as its type."""
        return kit.i32(value) if name in BRUSH_INTEGERS else f64(value)

    def brush_number(name):
        """The brush field `name` as a number (the controls and the document hold numbers)."""
        return kit.to_f64(brush_field(name)) if name in BRUSH_INTEGERS else brush_field(name)

    def brush_from_number(name, value):
        return kit.truncate(value) if name in BRUSH_INTEGERS else value

    def stop(i):
        """Stop `i`'s place (an `rgb_type`)."""
        return kit.call_method(state_field("stops"), "at", i)

    def ink_rgb(red, green, blue):
        return builder.module_builder.as_(builder.tuple(red, green, blue), kit.lower_use("rgb_type"))

    def widget_element(element, prefix):
        """A control's element (an owned duplicate the state keeps), as a reference to `prefix`'s handle type."""
        return builder.module_builder.as_(element, kit.lower_use(prefix + "_ref"))

    def dpi_widget():
        return widget_element(state_field("dpi_input"), "input")

    def output_widget():
        return widget_element(state_field("output_textbox"), "input")

    def set_phase(name):
        """Statement: the painting enters the payload-less phase `name` (what it held drops)."""
        return kit.set(state_field("painting"), kit.call("painting_" + name, builder.tuple()))

    def with_active(*body_):
        """A statement running `body_` with `active_painting` the active painting (its `image`, `job`, `done`), in the
        other phases nothing."""
        return builder.match_of(
            state_field("painting"),
            "active_painting",
            None,
            entry("active", builder.sequence(*body_)),
            entry("idle", builder.sequence()),
            entry("waiting", builder.sequence()),
        )

    def is_done():
        """Whether the painting is active and done."""
        return builder.match_of(
            state_field("painting"),
            "active_painting",
            None,
            entry(
                "active",
                builder.module_builder.as_(builder.field(use("active_painting"), "done"), kit.lower_use("type_bool")),
            ),
            entry("idle", kit.boolean(False)),
            entry("waiting", kit.boolean(False)),
        )

    def model_index(model):
        """The model's position in its select: its index in the enumeration."""
        return builder.module_builder.as_(model, kit.lower_use("type_i32"))

    def model_at(index):
        """The model at a select position (the select's options are the enumeration's variants, in order)."""
        return builder.match_of(
            kit.call("color_model_of_index", index),
            "__model",
            None,
            entry("some", use("__model")),
            entry("none", trap(builder)),
        )

    def model_name(model):
        return builder.match_of(
            model, "_", None, *[entry(model_variant, text_string("value_" + model_variant)) for model_variant in MODELS]
        )

    def model_of_name(name):
        """The model a document names; an unknown name traps."""
        known = kit.boolean(False)
        for model_variant in MODELS:
            known = kit.or_(
                known, kit.library_call("types", "string_equal", name, text_string("value_" + model_variant))
            )
        out = constant(builder, kit, "color_model", MODELS[-1])
        for model_variant in reversed(MODELS[:-1]):
            out = kit.if_else(
                kit.library_call("types", "string_equal", name, text_string("value_" + model_variant)),
                constant(builder, kit, "color_model", model_variant),
                out,
            )
        return builder.sequence(kit.if_(kit.not_(known), trap(builder)), kit.set(state_field("model"), out))

    def model_widget():
        return widget_element(state_field("model_select"), "select")

    def ink_widget(i):
        return widget_element(kit.call_method(state_field("ink_elements"), "at", builder.number(i)), "input")

    def brush_widget(i):
        return widget_element(kit.call_method(state_field("brush_elements"), "at", builder.number(i)), "input")

    def status(*parts):
        """The status line: the texts and `str` `parts` (a text name, or ("str", expr))."""
        out = [
            builder.let("status_buffer", kit.mut(state_field("buffer"), "bytes")),
            kit.call_method(use("status_buffer"), "clear", builder.tuple()),
        ]
        for part in parts:
            if isinstance(part, tuple):
                out.append(kit.call_method(use("status_buffer"), "extend", part[1]))
            else:
                out.append(kit.call_method(use("status_buffer"), "extend", text_string(part)))
        out.append(ui_call("text", state_field("status"), kit.bytes_string(use("status_buffer"))))
        return builder.sequence(*out)

    def with_effective_spline(i, *body_):
        """A statement running `body_` with `effective_spline` a shared borrow of the spline editor's edit record `i`
        (the spline editor's reader held)."""
        return builder.sequence(
            *component.guarded(builder, kit, "spline_editor", use("spline_editor"), "spline_editor_state", "ref"),
            with_entry(
                builder,
                kit,
                builder.field(use("spline_editor_state"), "effective_splines"),
                edit_call("spline_editor_id", use("spline_editor"), use("i")),
                "effective_spline",
                "ref",
                "effective_spline",
                *body_,
            ),
        )

    kit.dependency(
        statements,
        "raster_defaults",
        ["raster"],
        ["raster_mut"],
        "type_void",
        builder.sequence(
            kit.set(state_field("dpi"), f64(DEFAULTS["dpi"])),
            kit.set(state_field("model"), constant(builder, kit, "color_model", DEFAULTS["model"])),
            *[
                kit.set(stop(builder.number(i)), ink_rgb(*[f64(channel) for channel in rgb]))
                for i, rgb in enumerate(DEFAULTS["c"])
            ],
            *[kit.set(brush_field(name), brush_value(name, DEFAULTS["b"][name])) for name in BRUSH_FIELDS],
            builder.let("path", kit.mut(state_field("path"), "bytes")),
            kit.call_method(use("path"), "clear", builder.tuple()),
            kit.call_method(use("path"), "extend", text_string("default_output")),
        ),
    )

    def rgb_of_stop(i):
        """Stop `i` (an `rgb_type`)."""
        return stop(builder.number(i))

    # The controls show the settings.
    kit.dependency(
        statements,
        "raster_show",
        ["raster"],
        ["raster_ref"],
        "type_void",
        builder.sequence(
            ui_call("set_value", dpi_widget(), state_field("dpi")),
            ui_call("set_selected", model_widget(), model_index(state_field("model"))),
            *[ui_call("color_set", ink_widget(i), rgb_of_stop(i)) for i in range(3)],
            *[
                ui_call("set_value", brush_widget(i), brush_number(field))
                for i, (field, *_) in enumerate(BRUSH_CONTROLS)
            ],
            ui_call("textbox_set", output_widget(), kit.bytes_string(state_field("path"))),
        ),
    )
    kit.dependency(
        statements,
        "raster_on_change",
        ["raster"],
        ["raster_mut"],
        "type_void",
        builder.sequence(
            kit.set(state_field("dpi"), ui_call("value", dpi_widget())),
            kit.set(state_field("model"), model_at(ui_call("selected", model_widget()))),
            *[kit.set(stop(builder.number(i)), ui_call("color_get", ink_widget(i))) for i in range(3)],
            *[
                kit.set(brush_field(field), brush_from_number(field, ui_call("value", brush_widget(i))))
                for i, (field, *_) in enumerate(BRUSH_CONTROLS)
            ],
            builder.let("path", kit.mut(state_field("path"), "bytes")),
            kit.call_method(use("path"), "clear", builder.tuple()),
            builder.sequence(
                builder.let("got", ui_call("textbox_get", output_widget())),
                kit.call_method(use("path"), "extend", kit.bytes_string(use("got"))),
            ),
            # the settings' entry
            builder.let("writer", json_call("json_writer_new", kit.call("bytes_new", builder.tuple()))),
            json_call("json_writer_object_begin", use("writer")),
            json_call("json_writer_key", use("writer"), text_string("key_dpi")),
            json_call("json_writer_f64", use("writer"), state_field("dpi")),
            json_call("json_writer_key", use("writer"), text_string("key_model")),
            json_call("json_writer_string", use("writer"), model_name(state_field("model"))),
            json_call("json_writer_key", use("writer"), text_string("key_inks")),
            json_call("json_writer_array_begin", use("writer")),
            *[
                builder.sequence(
                    json_call("json_writer_array_begin", use("writer")),
                    *[
                        json_call(
                            "json_writer_f64",
                            use("writer"),
                            builder.module_builder.field(stop(builder.number(i)), builder.number(channel)),
                        )
                        for channel in range(3)
                    ],
                    json_call("json_writer_array_end", use("writer")),
                )
                for i in range(3)
            ],
            json_call("json_writer_array_end", use("writer")),
            json_call("json_writer_key", use("writer"), text_string("key_brush")),
            json_call("json_writer_object_begin", use("writer")),
            *[
                statement
                for field in BRUSH_FIELDS
                for statement in [
                    json_call("json_writer_key", use("writer"), text_string("key_brush_" + field)),
                    json_call("json_writer_f64", use("writer"), brush_number(field)),
                ]
            ],
            json_call("json_writer_object_end", use("writer")),
            json_call("json_writer_key", use("writer"), text_string("key_output")),
            json_call("json_writer_string", use("writer"), kit.bytes_string(use("path"))),
            json_call("json_writer_object_end", use("writer")),
            state_call(
                "store_put", state_field("store"), state_field("section"), kit.i32(0), written(builder, use("writer"))
            ),
        ),
    )
    # The controls' closure (editor-ui's `event_callable`): owns a share of the layer's state and of the editor's
    # callable, writes the settings (the state's writer held), then the editor's `changed` with the event (the state
    # released: the editor reads the layer again).
    captured_state = builder.field(builder.use("self"), "raster")
    statements.append(
        builder.let(
            "change_make",
            builder.field(
                builder.call(
                    builder.field(builder.use("closure"), "new"),
                    builder.record(
                        entry("callable", builder.use("event_callable_type")),
                        entry(
                            "capture",
                            builder.record(
                                entry("raster", builder.use("raster_type")), entry("change", builder.use("change_type"))
                            ),
                        ),
                        entry(
                            "body",
                            builder.stage(
                                builder.sequence(
                                    builder.sequence(
                                        *component.guarded(builder, kit, "raster", captured_state, "raster"),
                                        kit.call("raster_on_change", use("raster")),
                                    ),
                                    component.notify(
                                        builder,
                                        kit,
                                        "change",
                                        builder.field(builder.use("self"), "change"),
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

    def change_callable():
        """An owned closure of the one change handler, owning a share of the state."""
        return component.notifying_closure(builder, kit, "change_make", "raster")

    def control(widgets, elements, name, make):
        """Statements making the control `name` (`make`, an owned widget, one of a uniform set), pushed into the
        component's `widgets` vec, and an owned duplicate of its element into the state's `elements` (the element's cast
        to its own interface).
        """
        return [
            builder.let(name, make),
            builder.match_of(
                kit.call("host_as_input", builder.field(use(name), "element")),
                "duplicate",
                None,
                entry(
                    "some",
                    kit.call_method(elements, "push", kit.call_method(use("duplicate"), "move", builder.tuple())),
                ),
                entry("none", trap(builder)),
            ),
            kit.call_method(widgets, "push", kit.call_method(use(name), "move", builder.tuple())),
        ]

    kit.dependency(
        statements,
        "raster_new",
        ["store", "key", "channel_pressure", "channel_speed", "channel_tilt_x", "channel_tilt_y", "parent", "changed"],
        [
            "store_shared_ref",
            "string_type",
            "option_usize_type",
            "option_usize_type",
            "option_usize_type",
            "option_usize_type",
            "node_ref",
            "event_callable_type",
        ],
        "raster_component_type",
        builder.sequence(
            builder.let("stops", kit.call("rgbs_new", builder.tuple())),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                builder.number(3),
                "stops",
                kit.call_method(use("stops"), "push", ink_rgb(f64(0), f64(0), f64(0))),
            ),
            builder.let(
                "brush",
                brush_call(
                    "brush_make",
                    builder.record(*[entry(name, brush_value(name, DEFAULTS["b"][name])) for name in BRUSH_FIELDS]),
                ),
            ),
            builder.let(
                "status", ui_call("element", use("parent"), text_string("text_div"), text_string("class_status"))
            ),
            builder.let("section", state_call("store_section", use("store"), use("key"))),
            # the named controls' elements, the state's fields: the resolution, the output path, the ink model
            builder.let("dpi_row", ui_call("row", use("parent"), text_string("text_dpi"))),
            builder.let(
                "dpi_input",
                ui_call("input_range", use("dpi_row"), f64(50), f64(600), f64(1), f64(DEFAULTS["dpi"])),
            ),
            builder.let("output_row", ui_call("row", use("parent"), text_string("text_output"))),
            builder.let("output_textbox", ui_call("input_text", use("output_row"))),
            builder.let("model_select", ui_call("select_element", use("parent"), text_string("text_model"))),
            *[ui_call("option", use("model_select"), text_string("text_" + model_variant)) for model_variant in MODELS],
            builder.let(
                "change_owner",
                component.shared_value(
                    builder, kit, "change", kit.call_method(use("changed"), "move", builder.tuple())
                ),
            ),
            builder.let(
                "raster_owner",
                component.shared_new(
                    builder,
                    kit,
                    "raster",
                    [
                        # the component is an owner of the shared store
                        ("store", state_call("store_share", use("store"))),
                        ("section", use("section")),
                        ("painting", kit.call("painting_idle", builder.tuple())),
                        ("seen", kit.call("option_i32_none")),
                        ("model", constant(builder, kit, "color_model", DEFAULTS["model"])),
                        ("textures", kit.call("textures_new", builder.tuple())),
                        ("paper", kit.call("texture_option_none", builder.tuple())),
                        ("tile_buffer", kit.call("bytes_new", builder.tuple())),
                        ("png", kit.call("bytes_new", builder.tuple())),
                        ("path", kit.call("bytes_new", builder.tuple())),
                        ("stops", kit.call_method(use("stops"), "move", builder.tuple())),
                        ("brush", kit.call_method(use("brush"), "move", builder.tuple())),
                        ("buffer", kit.call("bytes_new", builder.tuple())),
                        ("status", kit.call_method(use("status"), "move", builder.tuple())),
                        ("dpi_input", kit.call_method(use("dpi_input"), "move", builder.tuple())),
                        ("output_textbox", kit.call_method(use("output_textbox"), "move", builder.tuple())),
                        ("model_select", kit.call_method(use("model_select"), "move", builder.tuple())),
                        ("ink_elements", kit.call("input_elements_new", builder.tuple())),
                        ("brush_elements", kit.call("input_elements_new", builder.tuple())),
                        ("channel_pressure", use("channel_pressure")),
                        ("channel_speed", use("channel_speed")),
                        ("channel_tilt_x", use("channel_tilt_x")),
                        ("channel_tilt_y", use("channel_tilt_y")),
                        ("total", kit.number(0, "type_usize")),
                        ("done", kit.number(0, "type_usize")),
                        ("dpi", f64(DEFAULTS["dpi"])),
                        ("changed_at", f64(0)),
                    ],
                ),
            ),
            # the named controls' listeners, each a closure of the one change handler sharing the state; the uniform
            # sets (the inks, the brush ranges) are widget vecs with dups of their elements in the state; then the
            # component record once (the state reached under its writer, which ends with the block)
            builder.let(
                "controls",
                component.made_under(
                    builder,
                    kit,
                    "raster",
                    use("raster_owner"),
                    "raster",
                    "raster_controls_type",
                    ["dpi_listener", "output_listener", "model_listener", "inks", "brush_ranges"],
                    builder.let("dpi_listener", ui_call("listen_input", state_field("dpi_input"), change_callable())),
                    builder.let(
                        "output_listener", ui_call("listen_change", state_field("output_textbox"), change_callable())
                    ),
                    builder.let(
                        "model_listener", ui_call("listen_change", state_field("model_select"), change_callable())
                    ),
                    builder.let("inks", kit.call("input_widgets_new", builder.tuple())),
                    *[
                        statement
                        for i in range(3)
                        for statement in control(
                            use("inks"),
                            state_field("ink_elements"),
                            "ink_widget",
                            ui_call("color", use("parent"), text_string("text_ink%d" % i), change_callable()),
                        )
                    ],
                    builder.let("brush_ranges", kit.call("input_widgets_new", builder.tuple())),
                    *[
                        statement
                        for (field, _, minimum, maximum, step), default in zip(
                            BRUSH_CONTROLS,
                            [DEFAULTS["b"][field] for field, *_ in BRUSH_CONTROLS],
                        )
                        for statement in control(
                            use("brush_ranges"),
                            state_field("brush_elements"),
                            "brush_widget",
                            ui_call(
                                "range",
                                use("parent"),
                                text_string("label_" + field),
                                f64(minimum),
                                f64(maximum),
                                f64(step),
                                f64(default),
                                change_callable(),
                            ),
                        )
                    ],
                    kit.call("raster_defaults", use("raster")),
                    kit.call("raster_show", use("raster")),
                ),
            ),
            builder.return_(
                kit.call(
                    "raster_component_make",
                    builder.record(
                        *[
                            entry(part, builder.field(use("controls"), part))
                            for part in [
                                "dpi_listener",
                                "output_listener",
                                "model_listener",
                                "inks",
                                "brush_ranges",
                            ]
                        ],
                        entry("state", kit.call_method(use("raster_owner"), "move", builder.tuple())),
                        entry("change", kit.call_method(use("change_owner"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )

    # The samples of a stroke as the brush's dabs: the channels in the slots the editor gave (`raster.channel_*`; none:
    # a default), the geometry as it is.
    def sample_channel(slot, j, default):
        return builder.match_of(
            slot,
            "__slot",
            None,
            entry(
                "some",
                builder.module_builder.as_(
                    sample_channel_at(kit, builder, use("stroke_samples"), j, use("__slot")), kit.lower_use("type_f64")
                ),
            ),
            entry("none", f64(default)),
        )

    def sample_field(j, name):
        return builder.field(kit.call_method(use("stroke_samples"), "at", j), name)

    kit.dependency(
        statements,
        "raster_dabs",
        ["raster", "stroke_samples", "dabs"],
        ["raster_ref", "samples_ref", "dabs_mut"],
        "type_void",
        kit.for_(
            "j",
            kit.number(0, "type_usize"),
            builder.field(use("stroke_samples"), "len"),
            "samples",
            kit.call_method(
                use("dabs"),
                "push",
                builder.module_builder.as_(
                    builder.record(
                        entry("x", sample_field(use("j"), "x")),
                        entry("y", sample_field(use("j"), "y")),
                        entry("direction_x", sample_field(use("j"), "tangent_x")),
                        entry("direction_y", sample_field(use("j"), "tangent_y")),
                        entry("pressure", sample_channel(state_field("channel_pressure"), use("j"), 1.0)),
                        entry("speed", sample_channel(state_field("channel_speed"), use("j"), 0.0)),
                        entry("tilt_x", sample_channel(state_field("channel_tilt_x"), use("j"), 0.0)),
                        entry("tilt_y", sample_channel(state_field("channel_tilt_y"), use("j"), 0.0)),
                        entry("time", sample_field(use("j"), "t")),
                    ),
                    kit.lower_use("dab_type"),
                ),
            ),
        ),
    )

    def waiting():
        return builder.sequence(
            set_phase("waiting"), kit.set(state_field("changed_at"), ui_call("now")), status("status_waiting")
        )

    kit.dependency(
        statements,
        "raster_sync",
        ["raster"],
        ["raster_mut"],
        "type_void",
        builder.sequence(
            kit.if_(
                kit.equal(
                    state_call("store_changed_count", state_field("store"), state_field("section")), builder.number(0)
                ),
                kit.return_(),
            ),
            state_call("store_changed_clear", state_field("store"), state_field("section")),
            kit.call("raster_defaults", use("raster")),
            builder.match_of(
                state_call("store_get", state_field("store"), state_field("section"), kit.i32(0)),
                "text",
                None,
                entry(
                    "some",
                    builder.sequence(
                        builder.let("parser", json_call("json_parser_new", use("text"))),
                        builder.let("path", kit.mut(state_field("path"), "bytes")),
                        *read_object(
                            kit,
                            builder,
                            json_call,
                            use("parser"),
                            [
                                (
                                    text_string("key_dpi"),
                                    [
                                        expect(
                                            kit,
                                            builder,
                                            use("parser"),
                                            "number",
                                            kit.set(state_field("dpi"), json_call("json_read_f64", use("event"))),
                                        )
                                    ],
                                ),
                                (
                                    text_string("key_model"),
                                    [
                                        expect(
                                            kit,
                                            builder,
                                            use("parser"),
                                            "string",
                                            model_of_name(use("event")),
                                        )
                                    ],
                                ),
                                # the inks: the first three stops, each an array of three numbers
                                (
                                    text_string("key_inks"),
                                    [
                                        builder.let("i", kit.number(0, "type_usize")),
                                        *[builder.let("channel_%d" % part, f64(0)) for part in range(3)],
                                        *read_array(
                                            kit,
                                            builder,
                                            use("parser"),
                                            "inks",
                                            "array_begin",
                                            *[
                                                expect(
                                                    kit,
                                                    builder,
                                                    use("parser"),
                                                    "number",
                                                    assign(
                                                        "channel_%d" % part, json_call("json_read_f64", use("event"))
                                                    ),
                                                )
                                                for part in range(3)
                                            ],
                                            expect(kit, builder, use("parser"), "array_end"),
                                            kit.if_(
                                                kit.less(use("i"), builder.number(3)),
                                                kit.set(
                                                    stop(use("i")),
                                                    ink_rgb(use("channel_0"), use("channel_1"), use("channel_2")),
                                                ),
                                            ),
                                            assign("i", kit.add(use("i"), builder.number(1))),
                                        ),
                                    ],
                                ),
                                # the brush's fields, by name
                                (
                                    text_string("key_brush"),
                                    read_object(
                                        kit,
                                        builder,
                                        json_call,
                                        use("parser"),
                                        [
                                            (
                                                text_string("key_brush_" + field),
                                                [
                                                    expect(
                                                        kit,
                                                        builder,
                                                        use("parser"),
                                                        "number",
                                                        kit.set(
                                                            brush_field(field),
                                                            brush_from_number(
                                                                field,
                                                                json_call("json_read_f64", use("event")),
                                                            ),
                                                        ),
                                                    )
                                                ],
                                            )
                                            for field in BRUSH_FIELDS
                                        ],
                                    ),
                                ),
                                (
                                    text_string("key_output"),
                                    [
                                        expect(
                                            kit,
                                            builder,
                                            use("parser"),
                                            "string",
                                            kit.call_method(use("path"), "clear", builder.tuple()),
                                            kit.call_method(use("path"), "extend", use("event")),
                                        )
                                    ],
                                ),
                            ],
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            kit.call("raster_show", use("raster")),
            waiting(),
        ),
    )

    def segment_column(name, segment_index):
        """The control point coordinate `name` of segment `s`."""
        return builder.field(kit.call_method(use("segments"), "at", segment_index), name)

    # Starts painting: the image over the strokes and the brush's reach, the strokes sampled a dab apart.
    kit.dependency(
        statements,
        "raster_start",
        ["raster", "spline_editor"],
        ["raster_mut", "spline_editor_shared_ref"],
        "type_void",
        builder.sequence(
            kit.if_(
                kit.equal(edit_call("spline_editor_count", use("spline_editor")), builder.number(0)),
                set_phase("idle"),
                status("status_empty"),
                kit.return_(),
            ),
            builder.let("x0", f64(1e300)),
            builder.let("y0", f64(1e300)),
            builder.let("x1", f64(-1e300)),
            builder.let("y1", f64(-1e300)),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                edit_call("spline_editor_count", use("spline_editor")),
                "strokes",
                with_effective_spline(
                    use("i"),
                    builder.let("segments", kit.ref(builder.field(use("effective_spline"), "segments"), "segments")),
                    kit.for_(
                        "segment_index",
                        kit.number(0, "type_usize"),
                        builder.field(use("segments"), "len"),
                        "segments",
                        *[
                            statement
                            for point in range(4)
                            for statement in [
                                assign(
                                    "x0",
                                    kit.fmin(
                                        use("x0"), segment_column(CONTROL_COLUMNS[2 * point], use("segment_index"))
                                    ),
                                ),
                                assign(
                                    "x1",
                                    kit.fmax(
                                        use("x1"), segment_column(CONTROL_COLUMNS[2 * point], use("segment_index"))
                                    ),
                                ),
                                assign(
                                    "y0",
                                    kit.fmin(
                                        use("y0"),
                                        segment_column(CONTROL_COLUMNS[2 * point + 1], use("segment_index")),
                                    ),
                                ),
                                assign(
                                    "y1",
                                    kit.fmax(
                                        use("y1"),
                                        segment_column(CONTROL_COLUMNS[2 * point + 1], use("segment_index")),
                                    ),
                                ),
                            ]
                        ],
                    ),
                ),
            ),
            kit.if_(
                kit.greater(use("x0"), use("x1")),
                set_phase("idle"),
                status("status_empty"),
                kit.return_(),
            ),
            builder.let("padding", brush_call("brush_reach", state_field("brush"))),
            assign("x0", kit.subtract(use("x0"), use("padding"))),
            assign("y0", kit.subtract(use("y0"), use("padding"))),
            assign("x1", kit.add(use("x1"), use("padding"))),
            assign("y1", kit.add(use("y1"), use("padding"))),
            builder.let(
                "millimeters_per_pixel",
                kit.divide(builder.number(25.4), kit.fmax(state_field("dpi"), builder.number(1))),
            ),
            builder.let(
                "width",
                kit.truncate(kit.ceil(kit.divide(kit.subtract(use("x1"), use("x0")), use("millimeters_per_pixel")))),
            ),
            builder.let(
                "height",
                kit.truncate(kit.ceil(kit.divide(kit.subtract(use("y1"), use("y0")), use("millimeters_per_pixel")))),
            ),
            kit.if_(
                kit.greater(
                    kit.multiply(
                        kit.divide(kit.add(use("width"), builder.number(TILE - 1)), builder.number(TILE)),
                        kit.divide(kit.add(use("height"), builder.number(TILE - 1)), builder.number(TILE)),
                    ),
                    builder.number(MAX_TILES),
                ),
                set_phase("idle"),
                status("status_large"),
                kit.return_(),
            ),
            # the new image and the new job, the strokes sampled into the job, then the active painting over them (the
            # old painting drops with its strokes)
            builder.let(
                "image",
                tiles_call(
                    "image_new", use("width"), use("height"), use("x0"), use("y0"), use("millimeters_per_pixel")
                ),
            ),
            builder.let(
                "job",
                brush_call(
                    "brush_new",
                    color_call("color_new", state_field("model")),
                    state_field("brush"),
                    state_field("stops"),
                ),
            ),
            builder.let("spacing", brush_call("brush_spacing", state_field("brush"), use("millimeters_per_pixel"))),
            kit.set(state_field("total"), builder.number(0)),
            kit.set(state_field("done"), builder.number(0)),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                edit_call("spline_editor_count", use("spline_editor")),
                "sample",
                with_effective_spline(
                    use("i"),
                    builder.let("stroke_samples", spline_call("samples_new")),
                    spline_call(
                        "spline_sample",
                        builder.field(use("effective_spline"), "spline"),
                        builder.field(use("effective_spline"), "segments"),
                        use("spacing"),
                        use("stroke_samples"),
                    ),
                    kit.set(
                        state_field("total"), kit.add(state_field("total"), builder.field(use("stroke_samples"), "len"))
                    ),
                    builder.let("dabs", brush_call("dabs_new", builder.tuple())),
                    kit.call("raster_dabs", use("raster"), use("stroke_samples"), use("dabs")),
                    brush_call("brush_stroke", use("job"), kit.call_method(use("dabs"), "move", builder.tuple())),
                ),
            ),
            brush_call("brush_start", use("job")),
            kit.set(
                state_field("painting"),
                kit.call(
                    "painting_active",
                    kit.call(
                        "paint_make",
                        builder.record(
                            entry("image", kit.call_method(use("image"), "move", builder.tuple())),
                            entry("job", kit.call_method(use("job"), "move", builder.tuple())),
                            entry("done", kit.boolean(False)),
                        ),
                    ),
                ),
            ),
        ),
    )
    # The paper texture: one opaque white pixel.
    kit.dependency(
        statements,
        "texture_new_paper",
        ["canvas_state", "buffer"],
        ["canvas_shared_ref", "bytes_mut"],
        "texture_type",
        builder.sequence(
            kit.call_method(use("buffer"), "clear", builder.tuple()),
            *[
                kit.call_method(
                    use("buffer"), "push", builder.module_builder.as_(builder.number(255), kit.lower_use("type_u8"))
                )
                for _ in range(4)
            ],
            builder.let("texture", canvas_call("canvas_texture_new", use("canvas_state"))),
            canvas_call(
                "canvas_texture_set",
                use("canvas_state"),
                use("texture"),
                builder.number(1),
                builder.number(1),
                use("buffer"),
            ),
            builder.return_(kit.call_method(use("texture"), "move", builder.tuple())),
        ),
    )
    # The painted tiles to their textures (each dirty tile's painted rectangle only; a tile not yet uploaded, or
    # painted all over, whole), until `deadline` (editor-ui's `now`): whether every tile is uploaded.
    kit.dependency(
        statements,
        "raster_upload",
        ["raster", "canvas_state", "deadline"],
        ["raster_mut", "canvas_shared_ref", "type_f64"],
        "type_bool",
        builder.match_of(
            state_field("painting"),
            "active_painting",
            None,
            entry("idle", kit.return_(kit.boolean(True))),
            entry("waiting", kit.return_(kit.boolean(True))),
            entry(
                "active",
                builder.sequence(
                    builder.let("image", kit.mut(builder.field(use("active_painting"), "image"), "image")),
                    builder.let("tile_count", tiles_call("image_tile_count", use("image"))),
                    builder.let("textures", kit.mut(state_field("textures"), "textures")),
                    kit.loop(
                        "textures",
                        kit.if_(
                            kit.greater_equal(builder.field(use("textures"), "len"), use("tile_count")),
                            kit.break_("textures"),
                        ),
                        kit.call_method(
                            use("textures"), "push", canvas_call("canvas_texture_new", use("canvas_state"))
                        ),
                    ),
                    builder.let("tile_buffer", kit.mut(state_field("tile_buffer"), "bytes")),
                    # the paper: one white pixel, stretched over the absent tiles
                    builder.match_of(
                        state_field("paper"),
                        "_",
                        None,
                        entry("some", builder.sequence()),
                        entry(
                            "none",
                            builder.sequence(
                                builder.let(
                                    "white",
                                    kit.call("texture_new_paper", use("canvas_state"), use("tile_buffer")),
                                ),
                                kit.set(
                                    state_field("paper"),
                                    kit.call(
                                        "texture_option_some", kit.call_method(use("white"), "move", builder.tuple())
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.let("color", color_call("color_new", state_field("model"))),
                    kit.for_(
                        "i",
                        kit.number(0, "type_usize"),
                        use("tile_count"),
                        "tiles",
                        kit.if_(
                            kit.not_(tiles_call("image_tile_dirty", use("image"), use("i"))), kit.continue_("tiles")
                        ),
                        kit.if_(kit.greater_equal(ui_call("now"), use("deadline")), kit.return_(kit.boolean(False))),
                        builder.let("tile_width", tiles_call("image_tile_width", use("image"), use("i"))),
                        builder.let("tile_height", tiles_call("image_tile_height", use("image"), use("i"))),
                        builder.let(
                            "dirty_rectangle",
                            tiles_call(
                                "image_tile_rgba",
                                use("image"),
                                use("i"),
                                use("color"),
                                use("tile_buffer"),
                            ),
                        ),
                        tiles_call("image_tile_clean", use("image"), use("i")),
                        builder.let(
                            "rectangle_width",
                            kit.add(
                                kit.subtract(
                                    builder.field(use("dirty_rectangle"), "x1"),
                                    builder.field(use("dirty_rectangle"), "x0"),
                                ),
                                builder.number(1),
                            ),
                        ),
                        builder.let(
                            "rectangle_height",
                            kit.add(
                                kit.subtract(
                                    builder.field(use("dirty_rectangle"), "y1"),
                                    builder.field(use("dirty_rectangle"), "y0"),
                                ),
                                builder.number(1),
                            ),
                        ),
                        kit.if_else(
                            kit.and_(
                                kit.equal(use("rectangle_width"), use("tile_width")),
                                kit.equal(use("rectangle_height"), use("tile_height")),
                            ),
                            canvas_call(
                                "canvas_texture_set",
                                use("canvas_state"),
                                kit.call_method(use("textures"), "at", use("i")),
                                use("tile_width"),
                                use("tile_height"),
                                use("tile_buffer"),
                            ),
                            canvas_call(
                                "canvas_texture_sub_image",
                                use("canvas_state"),
                                kit.call_method(use("textures"), "at", use("i")),
                                builder.field(use("dirty_rectangle"), "x0"),
                                builder.field(use("dirty_rectangle"), "y0"),
                                use("rectangle_width"),
                                use("rectangle_height"),
                                use("tile_buffer"),
                            ),
                        ),
                    ),
                    kit.return_(kit.boolean(True)),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "raster_frame",
        ["raster", "spline_editor", "canvas_state"],
        ["raster_mut", "spline_editor_shared_ref", "canvas_shared_ref"],
        "type_bool",
        builder.sequence(
            builder.let("now", ui_call("now")),
            builder.let("version", edit_call("spline_editor_version", use("spline_editor"))),
            kit.if_(
                builder.match_of(
                    state_field("seen"),
                    "seen",
                    None,
                    entry("some", kit.not_equal(use("version"), use("seen"))),
                    entry("none", kit.boolean(True)),
                ),
                kit.set(state_field("seen"), kit.call("option_i32_some", use("version"))),
                waiting(),
            ),
            builder.match_of(
                state_field("painting"),
                "active_painting",
                None,
                entry(
                    "waiting",
                    kit.if_(
                        kit.greater_equal(
                            kit.subtract(use("now"), state_field("changed_at")), builder.number(DEBOUNCE_MILLISECONDS)
                        ),
                        kit.call("raster_start", use("raster"), use("spline_editor")),
                    ),
                ),
                entry("idle", builder.sequence()),
                entry("active", builder.sequence()),
            ),
            # the debounce and the painting go on over frames: ask for the next; a done painting has nothing to do
            builder.match_of(
                state_field("painting"),
                "active_painting",
                None,
                entry("idle", kit.return_(kit.boolean(False))),
                entry("waiting", builder.sequence(ui_call("invalidate"), kit.return_(kit.boolean(False)))),
                entry(
                    "active", kit.if_(builder.field(use("active_painting"), "done"), kit.return_(kit.boolean(False)))
                ),
            ),
            ui_call("invalidate"),
            builder.let("finished", kit.boolean(False)),
            with_active(
                builder.let("image", kit.mut(builder.field(use("active_painting"), "image"), "image")),
                builder.let("job", kit.mut(builder.field(use("active_painting"), "job"), "job")),
                builder.sequence(
                    kit.loop(
                        "slice",
                        builder.let(
                            "painted", brush_call("brush_step", use("job"), use("image"), builder.number(SLICE_DABS))
                        ),
                        kit.set(state_field("done"), kit.add(state_field("done"), use("painted"))),
                        kit.if_(
                            kit.less(use("painted"), builder.number(SLICE_DABS)),
                            assign("finished", kit.boolean(True)),
                            kit.break_("slice"),
                        ),
                        kit.if_(
                            kit.greater_equal(
                                kit.subtract(ui_call("now"), use("now")), builder.number(SLICE_MILLISECONDS)
                            ),
                            kit.break_("slice"),
                        ),
                    ),
                ),
            ),
            # the uploads share the frame's budget; what is left stays dirty for the next frame
            kit.if_(
                kit.not_(
                    kit.call(
                        "raster_upload",
                        use("raster"),
                        use("canvas_state"),
                        kit.add(use("now"), builder.number(SLICE_MILLISECONDS)),
                    )
                ),
                ui_call("invalidate"),
            ),
            builder.let("png", kit.mut(state_field("png"), "bytes")),
            kit.if_(
                kit.not_(use("finished")),
                # the percentage's digits (text-llvm.atz; `status` builds its text in the state's `buffer`): the dab
                # counts are `usize`s, the percentage below 100 a number for the text (`wrap` to i32: it fits)
                builder.let("percent_buffer", kit.call("bytes_new", builder.tuple())),
                builder.let(
                    "percent_value",
                    kit.if_else(
                        kit.greater(state_field("total"), builder.number(0)),
                        kit.divide(kit.multiply(state_field("done"), builder.number(100)), state_field("total")),
                        kit.number(0, "type_usize"),
                    ),
                ),
                builder.let(
                    "percent_text",
                    text_call(
                        "int_text", kit.mut(use("percent_buffer"), "bytes"), kit.wrap(use("percent_value"), "type_i32")
                    ),
                ),
                status("status_painting", ("str", use("percent_text")), "status_percent"),
                kit.return_(kit.boolean(False)),
            ),
            # done: the PNG
            kit.call_method(use("png"), "clear", builder.tuple()),
            with_active(
                builder.let("image", kit.ref(builder.field(use("active_painting"), "image"), "image")),
                builder.let("color", color_call("color_new", state_field("model"))),
                builder.let(
                    "png_writer",
                    png_call(
                        "png_begin",
                        use("png"),
                        builder.field(use("image"), "width"),
                        builder.field(use("image"), "height"),
                        state_field("dpi"),
                    ),
                ),
                builder.let("row_buffer", kit.call("bytes_new", builder.tuple())),
                kit.for_(
                    "y",
                    0,
                    builder.field(use("image"), "height"),
                    "rows",
                    tiles_call("image_rgb8_row", use("image"), use("color"), use("y"), use("row_buffer")),
                    png_call("png_row", use("png_writer"), use("png"), kit.bytes_string(use("row_buffer"))),
                ),
                png_call("png_end", kit.call_method(use("png_writer"), "move", builder.tuple()), use("png")),
                kit.set(builder.field(use("active_painting"), "done"), kit.boolean(True)),
            ),
            status("status_ready"),
            builder.return_(kit.boolean(True)),
        ),
    )
    # the PNG and its path leave as owned copies (a view would outlive the state's guard)
    for name, field in [("raster_png", "png"), ("raster_path", "path")]:
        kit.dependency(
            statements,
            name,
            ["raster"],
            ["raster_ref"],
            "bytes_type",
            builder.sequence(
                builder.let("copy", kit.call("bytes_new", builder.tuple())),
                kit.call_method(use("copy"), "extend", kit.bytes_string(state_field(field))),
                builder.return_(kit.call_method(use("copy"), "move", builder.tuple())),
            ),
        )
    kit.dependency(
        statements,
        "raster_written",
        ["raster", "ok"],
        ["raster_mut", "type_bool"],
        "type_void",
        builder.sequence(
            kit.if_(is_done(), set_phase("idle")),
            kit.if_else(
                use("ok"),
                status("status_saved", ("str", kit.bytes_string(state_field("path")))),
                status("status_failed", ("str", kit.bytes_string(state_field("path")))),
            ),
        ),
    )
    kit.dependency(
        statements,
        "raster_draw",
        ["raster", "canvas_state", "alpha"],
        ["raster_ref", "canvas_shared_ref", "type_f64"],
        "type_void",
        builder.match_of(
            state_field("painting"),
            "active_painting",
            None,
            entry("idle", builder.sequence()),
            entry("waiting", builder.sequence()),
            entry(
                "active",
                builder.sequence(
                    builder.let("image", kit.ref(builder.field(use("active_painting"), "image"), "image")),
                    builder.let("tile_count", tiles_call("image_tile_count", use("image"))),
                    builder.let("textures", kit.ref(state_field("textures"), "textures")),
                    builder.let("view", canvas_call("canvas_view", use("canvas_state"))),
                    # nothing to draw until the textures are made; tiles outside the view are skipped
                    kit.if_(
                        kit.greater_equal(builder.field(use("textures"), "len"), use("tile_count")),
                        kit.for_(
                            "i",
                            kit.number(0, "type_usize"),
                            use("tile_count"),
                            "tiles",
                            builder.let("tile_rectangle", tiles_call("image_tile_rectangle", use("image"), use("i"))),
                            kit.if_(
                                kit.or_(
                                    kit.or_(
                                        kit.less(
                                            builder.field(use("tile_rectangle"), "x1"), builder.field(use("view"), "x0")
                                        ),
                                        kit.greater(
                                            builder.field(use("tile_rectangle"), "x0"), builder.field(use("view"), "x1")
                                        ),
                                    ),
                                    kit.or_(
                                        kit.less(
                                            builder.field(use("tile_rectangle"), "y1"), builder.field(use("view"), "y0")
                                        ),
                                        kit.greater(
                                            builder.field(use("tile_rectangle"), "y0"), builder.field(use("view"), "y1")
                                        ),
                                    ),
                                ),
                                kit.continue_("tiles"),
                            ),
                            kit.if_else(
                                tiles_call("image_tile_allocated", use("image"), use("i")),
                                canvas_call(
                                    "canvas_image",
                                    use("canvas_state"),
                                    kit.call_method(use("textures"), "at", use("i")),
                                    *[
                                        builder.field(use("tile_rectangle"), field_name)
                                        for field_name in editor_types.RECTANGLE_FIELDS
                                    ],
                                    use("alpha"),
                                ),
                                builder.match_of(
                                    state_field("paper"),
                                    "paper",
                                    None,
                                    entry(
                                        "some",
                                        canvas_call(
                                            "canvas_image",
                                            use("canvas_state"),
                                            use("paper"),
                                            *[
                                                builder.field(use("tile_rectangle"), field_name)
                                                for field_name in editor_types.RECTANGLE_FIELDS
                                            ],
                                            use("alpha"),
                                        ),
                                    ),
                                    entry("none", builder.sequence()),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    kit.finish(statements)
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
