"""editor-raster.atz: painting the edited splines with a bristle brush into an image, and the PNG of it (llvm target;
dependencies over raster-brush.atz, typed with the ecosystem's libraries).

The settings are entry 0 of the document's section the layer registers: `{"dpi": d, "model": "rgb"|"km", "c": [[r, g,
b], [r, g, b], [r, g, b]], "b": [radius, bristles, bristle, deposit, pickup, reload, dry_from, dry_to, tilt, seed],
"out":
"path"}`: the resolution, the color model (raster-color.atz: RGB or Kubelka-Munk), three inks the brush runs
through over the strokes, the brush (raster-brush.atz's fields) and the PNG's path (from the ide's directory).

Every change upstream or of the settings starts the painting over at full resolution once nothing has changed for
DEBOUNCE_MS: the image covers the strokes and the brush's reach; the painting runs a few milliseconds each frame
(abandoned for a fresh one when something changes on the way), and the painted tiles show as they are done. When
it is done the PNG is ready.

The layer is two owned records. Its state (`rs_t`: component.shared_record, a record in a cell shared by reference
count; `rs_sref` a borrow of an owner, which the exported `rs_*` take, each holding the state's guard for the call;
`rs_png`/`rs_path` are copies) owns its image, job, textures, buffers, settings and the controls'
elements (owned dups the handlers read and set). The component (`rsc_t`, what `rs_new(st, key, cp, cv, ctx,
cty, parent, changed)` makes with its controls in `parent` and yields; `cp`, `cv`, `ctx`, `cty`: the splines'
pressure, speed and tilt channel slots, options) owns the controls and one owner of the state (`state`); each control's
closure owns
another share of the state, so none holds a bare pointer, and the component's drop removes the controls before the
state's last owner goes. A change writes the settings and then calls the editor's callable `changed` (editor-ui.atz
`ev_cb`, owned; shared apart from the state, called with it released) with the event. `rs_sync(rs)` follows the
document. Each
frame `rs_frame(rs, ed, cv)` paints (editor-spline.atz's splines; the tiles shown on the canvas `cv`) and is true when
a PNG is ready: `rs_png(rs)` and `rs_path(rs)` (`str` views; the editor writes it, then calls `rs_written(rs,
status)`). `rs_draw(rs, cv, alpha)` shows the image."""

from ..collections import closure as closure_lib
from ..eco_mb import entry
from .component import constant, imports, record, trap, import_names, vec, with_entry
from .editor_json import expect, read_array, read_object, written
from . import (
    component,
    editor_canvas,
    editor_json,
    editor_mem,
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
# The colour models (raster-color.atz's `cmodel`), in the select's order; `t_<model>` names each, `v_<model>` is its
# document name.
MODELS = ["rgb", "km"]
# The painting's phases (the union `painting`).
PHASES = ["idle", "waiting", "active"]

TEXTS = {
    "t_dpi": "Resolution (dpi)",
    "t_model": "Ink mixing",
    "t_rgb": "RGB (paint over)",
    "t_km": "Pigment (Kubelka-Munk)",
    "t_ink0": "First ink",
    "t_ink1": "Middle ink",
    "t_ink2": "Last ink",
    "t_out": "Output file",
    "t_div": "div",
    "c_status": "ed_status",
    "s_waiting": "Waiting for changes to settle",
    "s_painting": "Painting ",
    "s_percent": "%",
    "s_ready": "Painted; saving",
    "s_saved": "Saved ",
    "s_failed": "Saving failed: ",
    "s_large": "The image would be too large at this resolution",
    "s_empty": "Nothing to paint",
    "k_dpi": "dpi",
    "k_model": "model",
    "v_rgb": "rgb",
    "v_km": "km",
    "k_c": "c",
    "k_b": "b",
    "k_b_radius": "radius",
    "k_b_bristles": "bristles",
    "k_b_bristle": "bristle",
    "k_b_deposit": "deposit",
    "k_b_pickup": "pickup",
    "k_b_reload": "reload",
    "k_b_dry_from": "dry_from",
    "k_b_dry_to": "dry_to",
    "k_b_tilt": "tilt",
    "k_b_seed": "seed",
    "k_out": "out",
    "d_out": DEFAULTS["out"],
    **{"l_" + field: label for field, label, *_ in BRUSH_CONTROLS},
}
UI_TYPES = [
    "node_raw",
    "node_ref",
    "listener_t",
    "input_raw",
    "input_ref",
    "select_raw",
    "select_ref",
    "input_t",
    "select_t",
    "el_t",
    "inputw_t",
    "selectw_t",
    "ev_cb_t",
    "rgb_t",
]

TYPE_EXPORTS = ["rs_t", "rs_sref", "rsc_t"]
EXPORTS = [
    "rs_new",
    "rs_sync",
    "rs_frame",
    "rs_png",
    "rs_path",
    "rs_written",
    "rs_draw",
]


LIB_TYPES = [
    ("canvas", ["cv_sref", "tex_t", "tex_raw"]),
    ("edit", ["ed_sref", "ed_ref", "ed_rguard", "eff_ref"]),
    (
        "spline",
        [
            "samples_t",
            "samples_ref",
            "segs_ref",
            "spline_ref",
        ],
    ),
    ("tiles", ["img_t", "img_ref", "img_mut", "rect_t"]),
    (
        "brush",
        [
            "brush_t",
            "job_t",
            "dab_t",
            "dabs_t",
            "dabs_mut",
            "job_mut",
        ],
    ),
    (
        "color",
        [
            "color_t",
            "cmodel_t",
            "cmodel_rgb",
            "cmodel_km",
            "cmodel_of_index",
            "rgbs_t",
            "rgbs_new",
        ],
    ),
    ("state", ["st_t", "st_sref", "sec_t"]),
]


def module(builder):
    kit = component.StateKit(builder, "rs", [item for item in EXPORTS if item != "rs_new"])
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
        ("mem", editor_mem.FILE),
        ("webidl", "webidl-llvm.atz"),
        ("union", "union-llvm.atz"),
    )
    # the checked downcast to an input (a new handle; none when the object is not one)
    statements.append(
        builder.let(
            "h_as_input",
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
        ("texs", "tex_t"),
        ("inputws", "inputw_t"),
        ("inels", "input_t"),
    ]:
        vec(builder, statements, name, element)
    for name, element in [("tex_opt", "tex_t")]:
        statements.append(
            builder.let(name + "_r", builder.call(builder.field(builder.use("option"), "type"), builder.use(element)))
        )
        for f64 in ["t", "some", "none"]:
            statements.append(
                builder.let(name + "_" + f64, builder.field(builder.use(name + "_r"), "type" if f64 == "t" else f64))
            )
    # The painting's state (`painting_t`): idle, waiting for the debounce, or active: the image and the job of the
    # painting under way (`paint_t`, owned), `done` once every dab is painted (the PNG is written, the picture shown).
    record(builder, statements, "paint", [("img", "img_t"), ("job", "job_t"), ("done", "t_bool")])
    statements.append(
        builder.let(
            "painting_d",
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
                builder.field(builder.use("union"), "impl"),
                builder.record(
                    entry("union", builder.field(builder.use("painting_d"), "raw")),
                    entry(
                        "payloads",
                        builder.record(
                            entry("idle", builder.field(builder.use("llvm"), "unit")),
                            entry("waiting", builder.field(builder.use("llvm"), "unit")),
                            entry("active", builder.use("paint_t")),
                        ),
                    ),
                ),
            ),
        )
    )
    statements.append(builder.let("painting_t", builder.field(builder.use("painting"), "type")))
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
        "rs",
        [
            ("st", "st_t"),
            ("sec", "sec_t"),
            ("painting", "painting_t"),
            ("seen", "opt_i32_t"),
            ("model", "cmodel_t"),
            ("texs", "texs_t"),
            ("paper", "tex_opt_t"),
            ("tilebuf", "bytes_t"),
            ("png", "bytes_t"),
            ("path", "bytes_t"),
            ("stops", "rgbs_t"),
            ("brush", "brush_t"),
            ("buf", "bytes_t"),
            ("status", "el_t"),
            # the controls' elements (owned dups the handlers read and set): the dpi and path inputs, the model select
            # (one), the inks, the brush
            ("dpi_in", "input_t"),
            ("out_in", "input_t"),
            ("model_sel", "select_t"),
            ("ink_els", "inels_t"),
            ("brush_els", "inels_t"),
            ("ch_p", "opt_usize_t"),
            ("ch_v", "opt_usize_t"),
            ("ch_tx", "opt_usize_t"),
            ("ch_ty", "opt_usize_t"),
            ("total", "t_usize"),
            ("done", "t_usize"),
            ("dpi", "t_f64"),
            ("changed_at", "t_f64"),
        ],
    )
    # the editor's callable, shared apart from the state: the change closure calls it with the state released (the
    # editor then reads the layer again)
    component.shared_cell(builder, statements, "chg", "ev_cb_t")
    # the component: the controls (dropped first, in order: the dpi range, the output path textbox, the model
    # select, the three ink colours and the brush ranges of `BRUSH_CONTROLS`), the state's owner and the editor's
    # callable
    record(
        builder,
        statements,
        "rsc",
        [
            ("dpi_l", "listener_t"),
            ("out_l", "listener_t"),
            ("model_l", "listener_t"),
            ("inks", "inputws_t"),
            ("brush_ranges", "inputws_t"),
            ("state", "rs_t"),
            ("chg", "chg_t"),
        ],
    )
    # the controls as `rs_new` makes them under the state's writer
    statements.append(
        builder.let(
            "rsctl_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    *[entry(item, builder.use("listener_t")) for item in ["dpi_l", "out_l", "model_l"]],
                    *[entry(item, builder.use("inputws_t")) for item in ["inks", "brush_ranges"]],
                ),
            ),
        )
    )
    for name, text in TEXTS.items():
        kit.text(statements, name, text)
    use = builder.use
    f64 = kit.f64

    def library_caller(name):
        return lambda function, *arguments: kit.lib(name, function, *arguments)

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
        return kit.sconst(name)

    def state_field(name):
        return builder.field(use("rs"), name)

    def assign(name, value):
        return builder.module_builder.set(use(name), value)

    def brush_field(name):
        return builder.field(state_field("brush"), name)

    def brush_value(name, value):
        """The brush field `name`'s constant `val` as its type."""
        return kit.i32(value) if name in BRUSH_INTEGERS else f64(value)

    def brush_number(name):
        """The brush field `name` as a number (the controls and the document hold numbers)."""
        return kit.to_f64(brush_field(name)) if name in BRUSH_INTEGERS else brush_field(name)

    def brush_from_number(name, value):
        return kit.trunc(value) if name in BRUSH_INTEGERS else value

    def stop(i):
        """Stop `i`'s place (an `rgb_t`)."""
        return kit.m(state_field("stops"), "at", i)

    def ink_rgb(red, green, blue):
        return builder.module_builder.as_(builder.tuple(red, green, blue), kit.lo("rgb_t"))

    def widget_element(element, prefix):
        """A control's element (an owned dup the state keeps), as a reference to `pre`'s handle type."""
        return builder.module_builder.as_(element, kit.lo(prefix + "_ref"))

    def dpi_widget():
        return widget_element(state_field("dpi_in"), "input")

    def output_widget():
        return widget_element(state_field("out_in"), "input")

    def set_phase(name):
        """Statement: the painting enters the payload-less phase `name` (what it held drops)."""
        return kit.set(state_field("painting"), kit.call("painting_" + name, builder.tuple()))

    def with_active(*body_):
        """A statement running `body_` with `pa` the active painting (its `img`, `job`, `done`), in the other phases
        nothing."""
        return builder.match_of(
            state_field("painting"),
            "pa",
            None,
            entry("active", builder.sequence(*body_)),
            entry("idle", builder.sequence()),
            entry("waiting", builder.sequence()),
        )

    def is_done():
        """Whether the painting is active and done."""
        return builder.match_of(
            state_field("painting"),
            "pa",
            None,
            entry("active", builder.module_builder.as_(builder.field(use("pa"), "done"), kit.lo("t_bool"))),
            entry("idle", kit.b(False)),
            entry("waiting", kit.b(False)),
        )

    def model_index(model):
        """The model's position in its select: its index in the enumeration."""
        return builder.module_builder.as_(model, kit.lo("t_i32"))

    def model_at(index):
        """The model at a select position (the select's options are the enumeration's variants, in order)."""
        return builder.match_of(
            kit.call("cmodel_of_index", index),
            "__m",
            None,
            entry("some", use("__m")),
            entry("none", trap(builder)),
        )

    def model_name(model):
        return builder.match_of(
            model, "_", None, *[entry(model_variant, text_string("v_" + model_variant)) for model_variant in MODELS]
        )

    def model_of_name(name):
        """The model a document names; an unknown name traps."""
        known = kit.b(False)
        for model_variant in MODELS:
            known = kit.or_(known, kit.lib("types", "str_eq", name, text_string("v_" + model_variant)))
        out = constant(builder, kit, "cmodel", MODELS[-1])
        for model_variant in reversed(MODELS[:-1]):
            out = kit.if_else(
                kit.lib("types", "str_eq", name, text_string("v_" + model_variant)),
                constant(builder, kit, "cmodel", model_variant),
                out,
            )
        return builder.sequence(kit.if_(kit.not_(known), trap(builder)), kit.set(state_field("model"), out))

    def model_widget():
        return widget_element(state_field("model_sel"), "select")

    def ink_widget(i):
        return widget_element(kit.m(state_field("ink_els"), "at", builder.number(i)), "input")

    def brush_widget(i):
        return widget_element(kit.m(state_field("brush_els"), "at", builder.number(i)), "input")

    def status(*parts):
        """The status line: the texts and `str` `parts` (a text name, or ("str", expr))."""
        out = [
            builder.let("sbuf", kit.mut(state_field("buf"), "bytes")),
            kit.m(use("sbuf"), "clear", builder.tuple()),
        ]
        for part in parts:
            if isinstance(part, tuple):
                out.append(kit.m(use("sbuf"), "extend", part[1]))
            else:
                out.append(kit.m(use("sbuf"), "extend", text_string(part)))
        out.append(ui_call("text", state_field("status"), kit.bytes_str(use("sbuf"))))
        return builder.sequence(*out)

    def with_effective_spline(i, *body_):
        """A statement running `body_` with `eff` a shared borrow of the spline editor's edit record `i` (the spline
        editor's reader held)."""
        return builder.sequence(
            *component.guarded(builder, kit, "ed", use("ed"), "edr", "ref"),
            with_entry(
                builder,
                kit,
                builder.field(use("edr"), "effs"),
                edit_call("ed_id", use("ed"), use("i")),
                "eff",
                "ref",
                "eff",
                *body_,
            ),
        )

    kit.dep(
        statements,
        "rs_defaults",
        ["rs"],
        ["rs_mut"],
        "t_void",
        builder.sequence(
            kit.set(state_field("dpi"), f64(DEFAULTS["dpi"])),
            kit.set(state_field("model"), constant(builder, kit, "cmodel", DEFAULTS["model"])),
            *[
                kit.set(stop(builder.number(i)), ink_rgb(*[f64(channel) for channel in rgb]))
                for i, rgb in enumerate(DEFAULTS["c"])
            ],
            *[kit.set(brush_field(name), brush_value(name, DEFAULTS["b"][name])) for name in BRUSH_FIELDS],
            builder.let("path", kit.mut(state_field("path"), "bytes")),
            kit.m(use("path"), "clear", builder.tuple()),
            kit.m(use("path"), "extend", text_string("d_out")),
        ),
    )

    def rgb_of_stop(i):
        """Stop `i` (an `rgb_t`)."""
        return stop(builder.number(i))

    # The controls show the settings.
    kit.dep(
        statements,
        "rs_show",
        ["rs"],
        ["rs_ref"],
        "t_void",
        builder.sequence(
            ui_call("set_value", dpi_widget(), state_field("dpi")),
            ui_call("set_selected", model_widget(), model_index(state_field("model"))),
            *[ui_call("color_set", ink_widget(i), rgb_of_stop(i)) for i in range(3)],
            *[
                ui_call("set_value", brush_widget(i), brush_number(field))
                for i, (field, *_) in enumerate(BRUSH_CONTROLS)
            ],
            ui_call("textbox_set", output_widget(), kit.bytes_str(state_field("path"))),
        ),
    )
    kit.dep(
        statements,
        "rs_on_change",
        ["rs"],
        ["rs_mut"],
        "t_void",
        builder.sequence(
            kit.set(state_field("dpi"), ui_call("value", dpi_widget())),
            kit.set(state_field("model"), model_at(ui_call("selected", model_widget()))),
            *[kit.set(stop(builder.number(i)), ui_call("color_get", ink_widget(i))) for i in range(3)],
            *[
                kit.set(brush_field(field), brush_from_number(field, ui_call("value", brush_widget(i))))
                for i, (field, *_) in enumerate(BRUSH_CONTROLS)
            ],
            builder.let("path", kit.mut(state_field("path"), "bytes")),
            kit.m(use("path"), "clear", builder.tuple()),
            builder.sequence(
                builder.let("got", ui_call("textbox_get", output_widget())),
                kit.m(use("path"), "extend", kit.bytes_str(use("got"))),
            ),
            # the settings' entry
            builder.let("w", json_call("jw_new", kit.call("bytes_new", builder.tuple()))),
            json_call("jw_object_begin", use("w")),
            json_call("jw_key", use("w"), text_string("k_dpi")),
            json_call("jw_num", use("w"), state_field("dpi")),
            json_call("jw_key", use("w"), text_string("k_model")),
            json_call("jw_string", use("w"), model_name(state_field("model"))),
            json_call("jw_key", use("w"), text_string("k_c")),
            json_call("jw_array_begin", use("w")),
            *[
                builder.sequence(
                    json_call("jw_array_begin", use("w")),
                    *[
                        json_call(
                            "jw_num",
                            use("w"),
                            builder.module_builder.field(stop(builder.number(i)), builder.number(channel)),
                        )
                        for channel in range(3)
                    ],
                    json_call("jw_array_end", use("w")),
                )
                for i in range(3)
            ],
            json_call("jw_array_end", use("w")),
            json_call("jw_key", use("w"), text_string("k_b")),
            json_call("jw_object_begin", use("w")),
            *[
                statement
                for field in BRUSH_FIELDS
                for statement in [
                    json_call("jw_key", use("w"), text_string("k_b_" + field)),
                    json_call("jw_num", use("w"), brush_number(field)),
                ]
            ],
            json_call("jw_object_end", use("w")),
            json_call("jw_key", use("w"), text_string("k_out")),
            json_call("jw_string", use("w"), kit.bytes_str(use("path"))),
            json_call("jw_object_end", use("w")),
            state_call("st_put", state_field("st"), state_field("sec"), kit.i32(0), written(builder, use("w"))),
        ),
    )
    # The controls' closure (editor-ui's `ev_cb`): owns a share of the layer's state and of the editor's callable,
    # writes the settings (the state's writer held), then the editor's `changed` with the event (the state released:
    # the editor reads the layer again).
    captured_state = builder.field(builder.use("self"), "rs")
    statements.append(
        builder.let(
            "change_make",
            builder.field(
                builder.call(
                    builder.field(builder.use("closure"), "new"),
                    builder.record(
                        entry("callable", builder.use("ev_cb_t")),
                        entry(
                            "capture",
                            builder.record(entry("rs", builder.use("rs_t")), entry("chg", builder.use("chg_t"))),
                        ),
                        entry(
                            "body",
                            builder.stage(
                                builder.sequence(
                                    builder.sequence(
                                        *component.guarded(builder, kit, "rs", captured_state, "rs"),
                                        kit.call("rs_on_change", use("rs")),
                                    ),
                                    component.notify(
                                        builder,
                                        kit,
                                        "chg",
                                        builder.field(builder.use("self"), "chg"),
                                        kit.m(builder.use("arg"), "move", builder.tuple()),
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
        return component.notifying_closure(builder, kit, "change_make", "rs")

    def control(widgets, elements, name, make):
        """Statements making the control `name` (`make`, an owned widget, one of a uniform set), pushed into the
        component's `widgets` vec, and an owned dup of its element into the state's `els` (the element's cast to its
        own interface).
        """
        return [
            builder.let(name, make),
            builder.match_of(
                kit.call("h_as_input", builder.field(use(name), "el")),
                "dup",
                None,
                entry("some", kit.m(elements, "push", kit.m(use("dup"), "move", builder.tuple()))),
                entry("none", trap(builder)),
            ),
            kit.m(widgets, "push", kit.m(use(name), "move", builder.tuple())),
        ]

    kit.dep(
        statements,
        "rs_new",
        ["st", "key", "cp", "cv", "ctx", "cty", "parent", "changed"],
        [
            "st_sref",
            "str_t",
            "opt_usize_t",
            "opt_usize_t",
            "opt_usize_t",
            "opt_usize_t",
            "node_ref",
            "ev_cb_t",
        ],
        "rsc_t",
        builder.sequence(
            builder.let("stops", kit.call("rgbs_new", builder.tuple())),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                builder.number(3),
                "stops",
                kit.m(use("stops"), "push", ink_rgb(f64(0), f64(0), f64(0))),
            ),
            builder.let(
                "brush",
                brush_call(
                    "brush_make",
                    builder.record(*[entry(name, brush_value(name, DEFAULTS["b"][name])) for name in BRUSH_FIELDS]),
                ),
            ),
            builder.let("status", ui_call("el", use("parent"), text_string("t_div"), text_string("c_status"))),
            builder.let("sec", state_call("st_section", use("st"), use("key"))),
            # the named controls' elements, the state's fields: the resolution, the output path, the ink model
            builder.let("dpi_row", ui_call("row", use("parent"), text_string("t_dpi"))),
            builder.let(
                "dpi_in",
                ui_call("input_range", use("dpi_row"), f64(50), f64(600), f64(1), f64(DEFAULTS["dpi"])),
            ),
            builder.let("out_row", ui_call("row", use("parent"), text_string("t_out"))),
            builder.let("out_in", ui_call("input_text", use("out_row"))),
            builder.let("model_sel", ui_call("select_el", use("parent"), text_string("t_model"))),
            *[ui_call("option", use("model_sel"), text_string("t_" + model_variant)) for model_variant in MODELS],
            builder.let(
                "chg_o", component.shared_value(builder, kit, "chg", kit.m(use("changed"), "move", builder.tuple()))
            ),
            builder.let(
                "rs_o",
                component.shared_new(
                    builder,
                    kit,
                    "rs",
                    [
                        # the component is an owner of the shared store
                        ("st", state_call("st_share", use("st"))),
                        ("sec", use("sec")),
                        ("painting", kit.call("painting_idle", builder.tuple())),
                        ("seen", kit.call("opt_i32_none")),
                        ("model", constant(builder, kit, "cmodel", DEFAULTS["model"])),
                        ("texs", kit.call("texs_new", builder.tuple())),
                        ("paper", kit.call("tex_opt_none", builder.tuple())),
                        ("tilebuf", kit.call("bytes_new", builder.tuple())),
                        ("png", kit.call("bytes_new", builder.tuple())),
                        ("path", kit.call("bytes_new", builder.tuple())),
                        ("stops", kit.m(use("stops"), "move", builder.tuple())),
                        ("brush", kit.m(use("brush"), "move", builder.tuple())),
                        ("buf", kit.call("bytes_new", builder.tuple())),
                        ("status", kit.m(use("status"), "move", builder.tuple())),
                        ("dpi_in", kit.m(use("dpi_in"), "move", builder.tuple())),
                        ("out_in", kit.m(use("out_in"), "move", builder.tuple())),
                        ("model_sel", kit.m(use("model_sel"), "move", builder.tuple())),
                        ("ink_els", kit.call("inels_new", builder.tuple())),
                        ("brush_els", kit.call("inels_new", builder.tuple())),
                        ("ch_p", use("cp")),
                        ("ch_v", use("cv")),
                        ("ch_tx", use("ctx")),
                        ("ch_ty", use("cty")),
                        ("total", kit.num(0, "t_usize")),
                        ("done", kit.num(0, "t_usize")),
                        ("dpi", f64(DEFAULTS["dpi"])),
                        ("changed_at", f64(0)),
                    ],
                ),
            ),
            # the named controls' listeners, each a closure of the one change handler sharing the state; the uniform
            # sets (the inks, the brush ranges) are widget vecs with dups of their elements in the state; then the
            # component record once (the state reached under its writer, which ends with the block)
            builder.let(
                "ctl",
                component.made_under(
                    builder,
                    kit,
                    "rs",
                    use("rs_o"),
                    "rs",
                    "rsctl_t",
                    ["dpi_l", "out_l", "model_l", "inks", "brush_ranges"],
                    builder.let("dpi_l", ui_call("listen_input", state_field("dpi_in"), change_callable())),
                    builder.let("out_l", ui_call("listen_change", state_field("out_in"), change_callable())),
                    builder.let("model_l", ui_call("listen_change", state_field("model_sel"), change_callable())),
                    builder.let("inks", kit.call("inputws_new", builder.tuple())),
                    *[
                        statement
                        for i in range(3)
                        for statement in control(
                            use("inks"),
                            state_field("ink_els"),
                            "ink_w",
                            ui_call("color", use("parent"), text_string("t_ink%d" % i), change_callable()),
                        )
                    ],
                    builder.let("brush_ranges", kit.call("inputws_new", builder.tuple())),
                    *[
                        statement
                        for (field, _, minimum, maximum, step), default in zip(
                            BRUSH_CONTROLS,
                            [DEFAULTS["b"][field] for field, *_ in BRUSH_CONTROLS],
                        )
                        for statement in control(
                            use("brush_ranges"),
                            state_field("brush_els"),
                            "brush_w",
                            ui_call(
                                "range",
                                use("parent"),
                                text_string("l_" + field),
                                f64(minimum),
                                f64(maximum),
                                f64(step),
                                f64(default),
                                change_callable(),
                            ),
                        )
                    ],
                    kit.call("rs_defaults", use("rs")),
                    kit.call("rs_show", use("rs")),
                ),
            ),
            builder.return_(
                kit.call(
                    "rsc_make",
                    builder.record(
                        *[
                            entry(part, builder.field(use("ctl"), part))
                            for part in [
                                "dpi_l",
                                "out_l",
                                "model_l",
                                "inks",
                                "brush_ranges",
                            ]
                        ],
                        entry("state", kit.m(use("rs_o"), "move", builder.tuple())),
                        entry("chg", kit.m(use("chg_o"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )

    # The samples of a stroke as the brush's dabs: the channels in the slots the editor gave (`rs.ch_*`; none: a
    # default), the geometry as it is.
    def sample_channel(slot, j, default):
        return builder.match_of(
            slot,
            "__s",
            None,
            entry(
                "some",
                builder.module_builder.as_(sample_channel_at(kit, builder, use("smp"), j, use("__s")), kit.lo("t_f64")),
            ),
            entry("none", f64(default)),
        )

    def sample_field(j, name):
        return builder.field(kit.m(use("smp"), "at", j), name)

    kit.dep(
        statements,
        "rs_dabs",
        ["rs", "smp", "dabs"],
        ["rs_ref", "samples_ref", "dabs_mut"],
        "t_void",
        kit.for_(
            "j",
            kit.num(0, "t_usize"),
            builder.field(use("smp"), "len"),
            "samples",
            kit.m(
                use("dabs"),
                "push",
                builder.module_builder.as_(
                    builder.record(
                        entry("x", sample_field(use("j"), "x")),
                        entry("y", sample_field(use("j"), "y")),
                        entry("dx", sample_field(use("j"), "tx")),
                        entry("dy", sample_field(use("j"), "ty")),
                        entry("pressure", sample_channel(state_field("ch_p"), use("j"), 1.0)),
                        entry("speed", sample_channel(state_field("ch_v"), use("j"), 0.0)),
                        entry("tilt_x", sample_channel(state_field("ch_tx"), use("j"), 0.0)),
                        entry("tilt_y", sample_channel(state_field("ch_ty"), use("j"), 0.0)),
                        entry("t", sample_field(use("j"), "t")),
                    ),
                    kit.lo("dab_t"),
                ),
            ),
        ),
    )

    def waiting():
        return builder.sequence(
            set_phase("waiting"), kit.set(state_field("changed_at"), ui_call("now")), status("s_waiting")
        )

    kit.dep(
        statements,
        "rs_sync",
        ["rs"],
        ["rs_mut"],
        "t_void",
        builder.sequence(
            kit.if_(
                kit.eq(state_call("st_changed_count", state_field("st"), state_field("sec")), builder.number(0)),
                kit.ret(),
            ),
            state_call("st_changed_clear", state_field("st"), state_field("sec")),
            kit.call("rs_defaults", use("rs")),
            builder.match_of(
                state_call("st_get", state_field("st"), state_field("sec"), kit.i32(0)),
                "text",
                None,
                entry(
                    "some",
                    builder.sequence(
                        builder.let("p", json_call("jp_new", use("text"))),
                        builder.let("path", kit.mut(state_field("path"), "bytes")),
                        *read_object(
                            kit,
                            builder,
                            json_call,
                            use("p"),
                            [
                                (
                                    text_string("k_dpi"),
                                    [
                                        expect(
                                            kit,
                                            builder,
                                            use("p"),
                                            "number",
                                            kit.set(state_field("dpi"), json_call("jr_num", use("ev"))),
                                        )
                                    ],
                                ),
                                (
                                    text_string("k_model"),
                                    [
                                        expect(
                                            kit,
                                            builder,
                                            use("p"),
                                            "string",
                                            model_of_name(use("ev")),
                                        )
                                    ],
                                ),
                                # the inks: the first three stops, each an array of three numbers
                                (
                                    text_string("k_c"),
                                    [
                                        builder.let("i", kit.num(0, "t_usize")),
                                        *[builder.let("c%d" % part, f64(0)) for part in range(3)],
                                        *read_array(
                                            kit,
                                            builder,
                                            use("p"),
                                            "inks",
                                            "array_begin",
                                            *[
                                                expect(
                                                    kit,
                                                    builder,
                                                    use("p"),
                                                    "number",
                                                    assign("c%d" % part, json_call("jr_num", use("ev"))),
                                                )
                                                for part in range(3)
                                            ],
                                            expect(kit, builder, use("p"), "array_end"),
                                            kit.if_(
                                                kit.lt(use("i"), builder.number(3)),
                                                kit.set(
                                                    stop(use("i")),
                                                    ink_rgb(use("c0"), use("c1"), use("c2")),
                                                ),
                                            ),
                                            assign("i", kit.add(use("i"), builder.number(1))),
                                        ),
                                    ],
                                ),
                                # the brush's fields, by name
                                (
                                    text_string("k_b"),
                                    read_object(
                                        kit,
                                        builder,
                                        json_call,
                                        use("p"),
                                        [
                                            (
                                                text_string("k_b_" + field),
                                                [
                                                    expect(
                                                        kit,
                                                        builder,
                                                        use("p"),
                                                        "number",
                                                        kit.set(
                                                            brush_field(field),
                                                            brush_from_number(
                                                                field,
                                                                json_call("jr_num", use("ev")),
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
                                    text_string("k_out"),
                                    [
                                        expect(
                                            kit,
                                            builder,
                                            use("p"),
                                            "string",
                                            kit.m(use("path"), "clear", builder.tuple()),
                                            kit.m(use("path"), "extend", use("ev")),
                                        )
                                    ],
                                ),
                            ],
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            kit.call("rs_show", use("rs")),
            waiting(),
        ),
    )

    def segment_column(name, segment_index):
        """The control point coordinate `name` of segment `s`."""
        return builder.field(kit.m(use("segs"), "at", segment_index), name)

    # Starts painting: the image over the strokes and the brush's reach, the strokes sampled a dab apart.
    kit.dep(
        statements,
        "rs_start",
        ["rs", "ed"],
        ["rs_mut", "ed_sref"],
        "t_void",
        builder.sequence(
            kit.if_(
                kit.eq(edit_call("ed_count", use("ed")), builder.number(0)),
                set_phase("idle"),
                status("s_empty"),
                kit.ret(),
            ),
            builder.let("x0", f64(1e300)),
            builder.let("y0", f64(1e300)),
            builder.let("x1", f64(-1e300)),
            builder.let("y1", f64(-1e300)),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                edit_call("ed_count", use("ed")),
                "strokes",
                with_effective_spline(
                    use("i"),
                    builder.let("segs", kit.ref(builder.field(use("eff"), "segs"), "segs")),
                    kit.for_(
                        "s",
                        kit.num(0, "t_usize"),
                        builder.field(use("segs"), "len"),
                        "segs",
                        *[
                            statement
                            for point in range(4)
                            for statement in [
                                assign(
                                    "x0",
                                    kit.fmin(use("x0"), segment_column(CONTROL_COLUMNS[2 * point], use("s"))),
                                ),
                                assign(
                                    "x1",
                                    kit.fmax(use("x1"), segment_column(CONTROL_COLUMNS[2 * point], use("s"))),
                                ),
                                assign(
                                    "y0",
                                    kit.fmin(
                                        use("y0"),
                                        segment_column(CONTROL_COLUMNS[2 * point + 1], use("s")),
                                    ),
                                ),
                                assign(
                                    "y1",
                                    kit.fmax(
                                        use("y1"),
                                        segment_column(CONTROL_COLUMNS[2 * point + 1], use("s")),
                                    ),
                                ),
                            ]
                        ],
                    ),
                ),
            ),
            kit.if_(
                kit.gt(use("x0"), use("x1")),
                set_phase("idle"),
                status("s_empty"),
                kit.ret(),
            ),
            builder.let("pad", brush_call("br_reach", state_field("brush"))),
            assign("x0", kit.sub(use("x0"), use("pad"))),
            assign("y0", kit.sub(use("y0"), use("pad"))),
            assign("x1", kit.add(use("x1"), use("pad"))),
            assign("y1", kit.add(use("y1"), use("pad"))),
            builder.let("mmpp", kit.div(builder.number(25.4), kit.fmax(state_field("dpi"), builder.number(1)))),
            builder.let("w", kit.trunc(kit.ceil(kit.div(kit.sub(use("x1"), use("x0")), use("mmpp"))))),
            builder.let("h", kit.trunc(kit.ceil(kit.div(kit.sub(use("y1"), use("y0")), use("mmpp"))))),
            kit.if_(
                kit.gt(
                    kit.mul(
                        kit.div(kit.add(use("w"), builder.number(TILE - 1)), builder.number(TILE)),
                        kit.div(kit.add(use("h"), builder.number(TILE - 1)), builder.number(TILE)),
                    ),
                    builder.number(MAX_TILES),
                ),
                set_phase("idle"),
                status("s_large"),
                kit.ret(),
            ),
            # the new image and the new job, the strokes sampled into the job, then the active painting over them (the
            # old painting drops with its strokes)
            builder.let("img", tiles_call("rt_new", use("w"), use("h"), use("x0"), use("y0"), use("mmpp"))),
            builder.let(
                "job",
                brush_call(
                    "br_new", color_call("rc_model", state_field("model")), state_field("brush"), state_field("stops")
                ),
            ),
            builder.let("spacing", brush_call("br_spacing", state_field("brush"), use("mmpp"))),
            kit.set(state_field("total"), builder.number(0)),
            kit.set(state_field("done"), builder.number(0)),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                edit_call("ed_count", use("ed")),
                "sample",
                with_effective_spline(
                    use("i"),
                    builder.let("smp", spline_call("samples_new")),
                    spline_call(
                        "sp_sample",
                        builder.field(use("eff"), "sp"),
                        builder.field(use("eff"), "segs"),
                        use("spacing"),
                        use("smp"),
                    ),
                    kit.set(state_field("total"), kit.add(state_field("total"), builder.field(use("smp"), "len"))),
                    builder.let("dabs", brush_call("dabs_new", builder.tuple())),
                    kit.call("rs_dabs", use("rs"), use("smp"), use("dabs")),
                    brush_call("br_stroke", use("job"), kit.m(use("dabs"), "move", builder.tuple())),
                ),
            ),
            brush_call("br_start", use("job")),
            kit.set(
                state_field("painting"),
                kit.call(
                    "painting_active",
                    kit.call(
                        "paint_make",
                        builder.record(
                            entry("img", kit.m(use("img"), "move", builder.tuple())),
                            entry("job", kit.m(use("job"), "move", builder.tuple())),
                            entry("done", kit.b(False)),
                        ),
                    ),
                ),
            ),
        ),
    )
    # The paper texture: one opaque white pixel.
    kit.dep(
        statements,
        "tex_new_paper",
        ["cv", "buf"],
        ["cv_sref", "bytes_mut"],
        "tex_t",
        builder.sequence(
            kit.m(use("buf"), "clear", builder.tuple()),
            *[
                kit.m(use("buf"), "push", builder.module_builder.as_(builder.number(255), kit.lo("t_u8")))
                for _ in range(4)
            ],
            builder.let("tex", canvas_call("cv_tex_new", use("cv"))),
            canvas_call("cv_tex_set", use("cv"), use("tex"), builder.number(1), builder.number(1), use("buf")),
            builder.return_(kit.m(use("tex"), "move", builder.tuple())),
        ),
    )
    # The painted tiles to their textures (each dirty tile's painted rectangle only; a tile not yet uploaded, or
    # painted all over, whole), until `deadline` (editor-ui's `now`): whether every tile is uploaded.
    kit.dep(
        statements,
        "rs_upload",
        ["rs", "cv", "deadline"],
        ["rs_mut", "cv_sref", "t_f64"],
        "t_bool",
        builder.match_of(
            state_field("painting"),
            "pa",
            None,
            entry("idle", kit.ret(kit.b(True))),
            entry("waiting", kit.ret(kit.b(True))),
            entry(
                "active",
                builder.sequence(
                    builder.let("img", kit.mut(builder.field(use("pa"), "img"), "img")),
                    builder.let("n", tiles_call("rt_tiles", use("img"))),
                    builder.let("texs", kit.mut(state_field("texs"), "texs")),
                    kit.loop(
                        "texs",
                        kit.if_(kit.ge(builder.field(use("texs"), "len"), use("n")), kit.brk("texs")),
                        kit.m(use("texs"), "push", canvas_call("cv_tex_new", use("cv"))),
                    ),
                    builder.let("tilebuf", kit.mut(state_field("tilebuf"), "bytes")),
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
                                    kit.call("tex_new_paper", use("cv"), use("tilebuf")),
                                ),
                                kit.set(
                                    state_field("paper"),
                                    kit.call("tex_opt_some", kit.m(use("white"), "move", builder.tuple())),
                                ),
                            ),
                        ),
                    ),
                    builder.let("color", color_call("rc_model", state_field("model"))),
                    kit.for_(
                        "i",
                        kit.num(0, "t_usize"),
                        use("n"),
                        "tiles",
                        kit.if_(kit.not_(tiles_call("rt_dirty", use("img"), use("i"))), kit.cont("tiles")),
                        kit.if_(kit.ge(ui_call("now"), use("deadline")), kit.ret(kit.b(False))),
                        builder.let("tw", tiles_call("rt_tile_w", use("img"), use("i"))),
                        builder.let("th", tiles_call("rt_tile_h", use("img"), use("i"))),
                        builder.let(
                            "r",
                            tiles_call(
                                "rt_tile_rgba",
                                use("img"),
                                use("i"),
                                use("color"),
                                use("tilebuf"),
                            ),
                        ),
                        tiles_call("rt_clean", use("img"), use("i")),
                        builder.let(
                            "rw",
                            kit.add(
                                kit.sub(builder.field(use("r"), "x1"), builder.field(use("r"), "x0")), builder.number(1)
                            ),
                        ),
                        builder.let(
                            "rh",
                            kit.add(
                                kit.sub(builder.field(use("r"), "y1"), builder.field(use("r"), "y0")), builder.number(1)
                            ),
                        ),
                        kit.if_else(
                            kit.and_(kit.eq(use("rw"), use("tw")), kit.eq(use("rh"), use("th"))),
                            canvas_call(
                                "cv_tex_set",
                                use("cv"),
                                kit.m(use("texs"), "at", use("i")),
                                use("tw"),
                                use("th"),
                                use("tilebuf"),
                            ),
                            canvas_call(
                                "cv_tex_sub",
                                use("cv"),
                                kit.m(use("texs"), "at", use("i")),
                                builder.field(use("r"), "x0"),
                                builder.field(use("r"), "y0"),
                                use("rw"),
                                use("rh"),
                                use("tilebuf"),
                            ),
                        ),
                    ),
                    kit.ret(kit.b(True)),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "rs_frame",
        ["rs", "ed", "cv"],
        ["rs_mut", "ed_sref", "cv_sref"],
        "t_bool",
        builder.sequence(
            builder.let("now", ui_call("now")),
            builder.let("ver", edit_call("ed_version", use("ed"))),
            kit.if_(
                builder.match_of(
                    state_field("seen"),
                    "seen",
                    None,
                    entry("some", kit.ne(use("ver"), use("seen"))),
                    entry("none", kit.b(True)),
                ),
                kit.set(state_field("seen"), kit.call("opt_i32_some", use("ver"))),
                waiting(),
            ),
            builder.match_of(
                state_field("painting"),
                "pa",
                None,
                entry(
                    "waiting",
                    kit.if_(
                        kit.ge(kit.sub(use("now"), state_field("changed_at")), builder.number(DEBOUNCE_MILLISECONDS)),
                        kit.call("rs_start", use("rs"), use("ed")),
                    ),
                ),
                entry("idle", builder.sequence()),
                entry("active", builder.sequence()),
            ),
            # the debounce and the painting go on over frames: ask for the next; a done painting has nothing to do
            builder.match_of(
                state_field("painting"),
                "pa",
                None,
                entry("idle", kit.ret(kit.b(False))),
                entry("waiting", builder.sequence(ui_call("invalidate"), kit.ret(kit.b(False)))),
                entry("active", kit.if_(builder.field(use("pa"), "done"), kit.ret(kit.b(False)))),
            ),
            ui_call("invalidate"),
            builder.let("finished", kit.b(False)),
            with_active(
                builder.let("img", kit.mut(builder.field(use("pa"), "img"), "img")),
                builder.let("job", kit.mut(builder.field(use("pa"), "job"), "job")),
                builder.sequence(
                    kit.loop(
                        "slice",
                        builder.let("did", brush_call("br_step", use("job"), use("img"), builder.number(SLICE_DABS))),
                        kit.set(state_field("done"), kit.add(state_field("done"), use("did"))),
                        kit.if_(
                            kit.lt(use("did"), builder.number(SLICE_DABS)),
                            assign("finished", kit.b(True)),
                            kit.brk("slice"),
                        ),
                        kit.if_(
                            kit.ge(kit.sub(ui_call("now"), use("now")), builder.number(SLICE_MILLISECONDS)),
                            kit.brk("slice"),
                        ),
                    ),
                ),
            ),
            # the uploads share the frame's budget; what is left stays dirty for the next frame
            kit.if_(
                kit.not_(
                    kit.call("rs_upload", use("rs"), use("cv"), kit.add(use("now"), builder.number(SLICE_MILLISECONDS)))
                ),
                ui_call("invalidate"),
            ),
            builder.let("png", kit.mut(state_field("png"), "bytes")),
            kit.if_(
                kit.not_(use("finished")),
                # the percentage's digits (text-llvm.atz; `status` builds its text in the state's `buf`): the dab
                # counts are `usize`s, the percentage below 100 a number for the text (`wrap` to i32: it fits)
                builder.let("pb", kit.call("bytes_new", builder.tuple())),
                builder.let(
                    "pct_n",
                    kit.if_else(
                        kit.gt(state_field("total"), builder.number(0)),
                        kit.div(kit.mul(state_field("done"), builder.number(100)), state_field("total")),
                        kit.num(0, "t_usize"),
                    ),
                ),
                builder.let("pct", text_call("int_text", kit.mut(use("pb"), "bytes"), kit.wrap(use("pct_n"), "t_i32"))),
                status("s_painting", ("str", use("pct")), "s_percent"),
                kit.ret(kit.b(False)),
            ),
            # done: the PNG
            kit.m(use("png"), "clear", builder.tuple()),
            with_active(
                builder.let("img", kit.ref(builder.field(use("pa"), "img"), "img")),
                builder.let("color", color_call("rc_model", state_field("model"))),
                builder.let(
                    "pw",
                    png_call(
                        "png_begin",
                        use("png"),
                        builder.field(use("img"), "w"),
                        builder.field(use("img"), "h"),
                        state_field("dpi"),
                    ),
                ),
                builder.let("rowbuf", kit.call("bytes_new", builder.tuple())),
                kit.for_(
                    "y",
                    0,
                    builder.field(use("img"), "h"),
                    "rows",
                    tiles_call("rt_rgb8_row", use("img"), use("color"), use("y"), use("rowbuf")),
                    png_call("png_row", use("pw"), use("png"), kit.bytes_str(use("rowbuf"))),
                ),
                png_call("png_end", kit.m(use("pw"), "move", builder.tuple()), use("png")),
                kit.set(builder.field(use("pa"), "done"), kit.b(True)),
            ),
            status("s_ready"),
            builder.return_(kit.b(True)),
        ),
    )
    # the PNG and its path leave as owned copies (a view would outlive the state's guard)
    for name, field in [("rs_png", "png"), ("rs_path", "path")]:
        kit.dep(
            statements,
            name,
            ["rs"],
            ["rs_ref"],
            "bytes_t",
            builder.sequence(
                builder.let("c", kit.call("bytes_new", builder.tuple())),
                kit.m(use("c"), "extend", kit.bytes_str(state_field(field))),
                builder.return_(kit.m(use("c"), "move", builder.tuple())),
            ),
        )
    kit.dep(
        statements,
        "rs_written",
        ["rs", "ok"],
        ["rs_mut", "t_bool"],
        "t_void",
        builder.sequence(
            kit.if_(is_done(), set_phase("idle")),
            kit.if_else(
                use("ok"),
                status("s_saved", ("str", kit.bytes_str(state_field("path")))),
                status("s_failed", ("str", kit.bytes_str(state_field("path")))),
            ),
        ),
    )
    kit.dep(
        statements,
        "rs_draw",
        ["rs", "cv", "alpha"],
        ["rs_ref", "cv_sref", "t_f64"],
        "t_void",
        builder.match_of(
            state_field("painting"),
            "pa",
            None,
            entry("idle", builder.sequence()),
            entry("waiting", builder.sequence()),
            entry(
                "active",
                builder.sequence(
                    builder.let("img", kit.ref(builder.field(use("pa"), "img"), "img")),
                    builder.let("n", tiles_call("rt_tiles", use("img"))),
                    builder.let("texs", kit.ref(state_field("texs"), "texs")),
                    builder.let("view", canvas_call("cv_view", use("cv"))),
                    # nothing to draw until the textures are made; tiles outside the view are skipped
                    kit.if_(
                        kit.ge(builder.field(use("texs"), "len"), use("n")),
                        kit.for_(
                            "i",
                            kit.num(0, "t_usize"),
                            use("n"),
                            "tiles",
                            builder.let("r", tiles_call("rt_tile_rect", use("img"), use("i"))),
                            kit.if_(
                                kit.or_(
                                    kit.or_(
                                        kit.lt(builder.field(use("r"), "x1"), builder.field(use("view"), "x0")),
                                        kit.gt(builder.field(use("r"), "x0"), builder.field(use("view"), "x1")),
                                    ),
                                    kit.or_(
                                        kit.lt(builder.field(use("r"), "y1"), builder.field(use("view"), "y0")),
                                        kit.gt(builder.field(use("r"), "y0"), builder.field(use("view"), "y1")),
                                    ),
                                ),
                                kit.cont("tiles"),
                            ),
                            kit.if_else(
                                tiles_call("rt_has", use("img"), use("i")),
                                canvas_call(
                                    "cv_image",
                                    use("cv"),
                                    kit.m(use("texs"), "at", use("i")),
                                    *[
                                        builder.field(use("r"), field_name)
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
                                            "cv_image",
                                            use("cv"),
                                            use("paper"),
                                            *[
                                                builder.field(use("r"), field_name)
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
