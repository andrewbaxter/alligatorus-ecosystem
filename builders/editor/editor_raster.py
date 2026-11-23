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
from .component import constant, imports, record, trap, use, vec, with_entry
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
from .raster_brush import BRUSH_FIELDS, BRUSH_INTS
from .raster_tiles import TILE
from .vector_spline import CTRL_COLUMNS, sample_channel_at

FILE = "editor-raster.atz"
DEBOUNCE_MS = 300.0
SLICE_MS = 10.0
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
    k = component.StateKit(builder, "rs", [n for n in EXPORTS if n != "rs_new"])
    x = []
    k.bind(x)
    x.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    imports(
        builder,
        x,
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
    x.append(
        builder.let(
            "h_as_input",
            builder.call(
                builder.field(builder.use("webidl"), "cast"),
                builder.record(entry("iface", builder.string("HTMLInputElement")), entry("member", builder.string(""))),
            ),
        )
    )
    use(builder, x, "types", editor_types.EXPORTS)
    use(builder, x, "ui", UI_TYPES)
    for lib, ns in LIB_TYPES:
        use(builder, x, lib, ns)
    for name, elem in [
        ("texs", "tex_t"),
        ("inputws", "inputw_t"),
        ("inels", "input_t"),
    ]:
        vec(builder, x, name, elem)
    for name, elem in [("tex_opt", "tex_t")]:
        x.append(
            builder.let(name + "_r", builder.call(builder.field(builder.use("option"), "type"), builder.use(elem)))
        )
        for f in ["t", "some", "none"]:
            x.append(builder.let(name + "_" + f, builder.field(builder.use(name + "_r"), "type" if f == "t" else f)))
    # The painting's state (`painting_t`): idle, waiting for the debounce, or active: the image and the job of the
    # painting under way (`paint_t`, owned), `done` once every dab is painted (the PNG is written, the picture shown).
    record(builder, x, "paint", [("img", "img_t"), ("job", "job_t"), ("done", "t_bool")])
    x.append(
        builder.let(
            "painting_d",
            builder.call(
                builder.field(builder.use("union"), "declare"), builder.tuple(*[builder.string(n) for n in PHASES])
            ),
        )
    )
    x.append(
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
    x.append(builder.let("painting_t", builder.field(builder.use("painting"), "type")))
    for n in PHASES:
        x.append(
            builder.let(
                "painting_" + n,
                builder.call_method(builder.field(builder.use("painting"), "make"), "get", builder.string(n)),
            )
        )
    component.shared_record(
        builder,
        x,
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
    component.shared_cell(builder, x, "chg", "ev_cb_t")
    # the component: the controls (dropped first, in order: the dpi range, the output path textbox, the model
    # select, the three ink colours and the brush ranges of `BRUSH_CONTROLS`), the state's owner and the editor's
    # callable
    record(
        builder,
        x,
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
    x.append(
        builder.let(
            "rsctl_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    *[entry(n, builder.use("listener_t")) for n in ["dpi_l", "out_l", "model_l"]],
                    *[entry(n, builder.use("inputws_t")) for n in ["inks", "brush_ranges"]],
                ),
            ),
        )
    )
    for name, text in TEXTS.items():
        k.text(x, name, text)
    v = builder.use
    f = k.f64

    def lib(name):
        return lambda fn, *args: k.lib(name, fn, *args)

    J, S, U, C, ED, SP, T, B, P, CO, TX = (
        lib(n)
        for n in [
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

    def ts(name):
        return k.sconst(name)

    def rs(name):
        return builder.field(v("rs"), name)

    def setv(name, val):
        return builder.module_builder.set(v(name), val)

    def bfield(name):
        return builder.field(rs("brush"), name)

    def brush_value(name, val):
        """The brush field `name`'s constant `val` as its type."""
        return k.i32(val) if name in BRUSH_INTS else f(val)

    def brush_num(name):
        """The brush field `name` as a number (the controls and the document hold numbers)."""
        return k.to_f64(bfield(name)) if name in BRUSH_INTS else bfield(name)

    def brush_from_num(name, val):
        return k.trunc(val) if name in BRUSH_INTS else val

    def stop(i):
        """Stop `i`'s place (an `rgb_t`)."""
        return k.m(rs("stops"), "at", i)

    def ink_rgb(r, g, b):
        return builder.module_builder.as_(builder.tuple(r, g, b), k.lo("rgb_t"))

    def widget_el(elem, pre):
        """A control's element (an owned dup the state keeps), as a reference to `pre`'s handle type."""
        return builder.module_builder.as_(elem, k.lo(pre + "_ref"))

    def dpi_widget():
        return widget_el(rs("dpi_in"), "input")

    def out_widget():
        return widget_el(rs("out_in"), "input")

    def set_phase(name):
        """Statement: the painting enters the payload-less phase `name` (what it held drops)."""
        return k.set(rs("painting"), k.call("painting_" + name, builder.tuple()))

    def with_active(*body_):
        """A statement running `body_` with `pa` the active painting (its `img`, `job`, `done`), in the other phases
        nothing."""
        return builder.match_of(
            rs("painting"),
            "pa",
            None,
            entry("active", builder.sequence(*body_)),
            entry("idle", builder.sequence()),
            entry("waiting", builder.sequence()),
        )

    def is_done():
        """Whether the painting is active and done."""
        return builder.match_of(
            rs("painting"),
            "pa",
            None,
            entry("active", builder.module_builder.as_(builder.field(v("pa"), "done"), k.lo("t_bool"))),
            entry("idle", k.b(False)),
            entry("waiting", k.b(False)),
        )

    def model_index(model):
        """The model's position in its select: its index in the enumeration."""
        return builder.module_builder.as_(model, k.lo("t_i32"))

    def model_at(index):
        """The model at a select position (the select's options are the enumeration's variants, in order)."""
        return builder.match_of(
            k.call("cmodel_of_index", index),
            "__m",
            None,
            entry("some", v("__m")),
            entry("none", trap(builder)),
        )

    def model_name(model):
        return builder.match_of(model, "_", None, *[entry(m, ts("v_" + m)) for m in MODELS])

    def model_of_name(name):
        """The model a document names; an unknown name traps."""
        known = k.b(False)
        for m in MODELS:
            known = k.or_(known, k.lib("types", "str_eq", name, ts("v_" + m)))
        out = constant(builder, k, "cmodel", MODELS[-1])
        for m in reversed(MODELS[:-1]):
            out = k.if_else(
                k.lib("types", "str_eq", name, ts("v_" + m)),
                constant(builder, k, "cmodel", m),
                out,
            )
        return builder.sequence(k.if_(k.not_(known), trap(builder)), k.set(rs("model"), out))

    def model_widget():
        return widget_el(rs("model_sel"), "select")

    def ink_widget(i):
        return widget_el(k.m(rs("ink_els"), "at", builder.number(i)), "input")

    def brush_widget(i):
        return widget_el(k.m(rs("brush_els"), "at", builder.number(i)), "input")

    def status(*parts):
        """The status line: the texts and `str` `parts` (a text name, or ("str", expr))."""
        out = [
            builder.let("sbuf", k.mut(rs("buf"), "bytes")),
            k.m(v("sbuf"), "clear", builder.tuple()),
        ]
        for part in parts:
            if isinstance(part, tuple):
                out.append(k.m(v("sbuf"), "extend", part[1]))
            else:
                out.append(k.m(v("sbuf"), "extend", ts(part)))
        out.append(U("text", rs("status"), k.bytes_str(v("sbuf"))))
        return builder.sequence(*out)

    def with_eff(i, *body_):
        """A statement running `body_` with `eff` a shared borrow of the spline editor's edit record `i` (the spline
        editor's reader held)."""
        return builder.sequence(
            *component.guarded(builder, k, "ed", v("ed"), "edr", "ref"),
            with_entry(
                builder,
                k,
                builder.field(v("edr"), "effs"),
                ED("ed_id", v("ed"), v("i")),
                "eff",
                "ref",
                "eff",
                *body_,
            ),
        )

    k.dep(
        x,
        "rs_defaults",
        ["rs"],
        ["rs_mut"],
        "t_void",
        builder.sequence(
            k.set(rs("dpi"), f(DEFAULTS["dpi"])),
            k.set(rs("model"), constant(builder, k, "cmodel", DEFAULTS["model"])),
            *[k.set(stop(builder.number(i)), ink_rgb(*[f(c) for c in rgb])) for i, rgb in enumerate(DEFAULTS["c"])],
            *[k.set(bfield(name), brush_value(name, DEFAULTS["b"][name])) for name in BRUSH_FIELDS],
            builder.let("path", k.mut(rs("path"), "bytes")),
            k.m(v("path"), "clear", builder.tuple()),
            k.m(v("path"), "extend", ts("d_out")),
        ),
    )

    def rgb_of_stop(i):
        """Stop `i` (an `rgb_t`)."""
        return stop(builder.number(i))

    # The controls show the settings.
    k.dep(
        x,
        "rs_show",
        ["rs"],
        ["rs_ref"],
        "t_void",
        builder.sequence(
            U("set_value", dpi_widget(), rs("dpi")),
            U("set_selected", model_widget(), model_index(rs("model"))),
            *[U("color_set", ink_widget(i), rgb_of_stop(i)) for i in range(3)],
            *[U("set_value", brush_widget(i), brush_num(field)) for i, (field, *_) in enumerate(BRUSH_CONTROLS)],
            U("textbox_set", out_widget(), k.bytes_str(rs("path"))),
        ),
    )
    k.dep(
        x,
        "rs_on_change",
        ["rs"],
        ["rs_mut"],
        "t_void",
        builder.sequence(
            k.set(rs("dpi"), U("value", dpi_widget())),
            k.set(rs("model"), model_at(U("selected", model_widget()))),
            *[k.set(stop(builder.number(i)), U("color_get", ink_widget(i))) for i in range(3)],
            *[
                k.set(bfield(field), brush_from_num(field, U("value", brush_widget(i))))
                for i, (field, *_) in enumerate(BRUSH_CONTROLS)
            ],
            builder.let("path", k.mut(rs("path"), "bytes")),
            k.m(v("path"), "clear", builder.tuple()),
            builder.sequence(
                builder.let("got", U("textbox_get", out_widget())),
                k.m(v("path"), "extend", k.bytes_str(v("got"))),
            ),
            # the settings' entry
            builder.let("w", J("jw_new", k.call("bytes_new", builder.tuple()))),
            J("jw_object_begin", v("w")),
            J("jw_key", v("w"), ts("k_dpi")),
            J("jw_num", v("w"), rs("dpi")),
            J("jw_key", v("w"), ts("k_model")),
            J("jw_string", v("w"), model_name(rs("model"))),
            J("jw_key", v("w"), ts("k_c")),
            J("jw_array_begin", v("w")),
            *[
                builder.sequence(
                    J("jw_array_begin", v("w")),
                    *[
                        J("jw_num", v("w"), builder.module_builder.field(stop(builder.number(i)), builder.number(c)))
                        for c in range(3)
                    ],
                    J("jw_array_end", v("w")),
                )
                for i in range(3)
            ],
            J("jw_array_end", v("w")),
            J("jw_key", v("w"), ts("k_b")),
            J("jw_object_begin", v("w")),
            *[
                stmt
                for field in BRUSH_FIELDS
                for stmt in [
                    J("jw_key", v("w"), ts("k_b_" + field)),
                    J("jw_num", v("w"), brush_num(field)),
                ]
            ],
            J("jw_object_end", v("w")),
            J("jw_key", v("w"), ts("k_out")),
            J("jw_string", v("w"), k.bytes_str(v("path"))),
            J("jw_object_end", v("w")),
            S("st_put", rs("st"), rs("sec"), k.i32(0), written(builder, v("w"))),
        ),
    )
    # The controls' closure (editor-ui's `ev_cb`): owns a share of the layer's state and of the editor's callable,
    # writes the settings (the state's writer held), then the editor's `changed` with the event (the state released:
    # the editor reads the layer again).
    cap = builder.field(builder.use("self"), "rs")
    x.append(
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
                                        *component.guarded(builder, k, "rs", cap, "rs"), k.call("rs_on_change", v("rs"))
                                    ),
                                    component.notify(
                                        builder,
                                        k,
                                        "chg",
                                        builder.field(builder.use("self"), "chg"),
                                        k.m(builder.use("arg"), "move", builder.tuple()),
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

    def change_cb():
        """An owned closure of the one change handler, owning a share of the state."""
        return component.notifying_closure(builder, k, "change_make", "rs")

    def control(widgets, els, name, make):
        """Statements making the control `name` (`make`, an owned widget, one of a uniform set), pushed into the
        component's `widgets` vec, and an owned dup of its element into the state's `els` (the element's cast to its
        own interface).
        """
        return [
            builder.let(name, make),
            builder.match_of(
                k.call("h_as_input", builder.field(v(name), "el")),
                "dup",
                None,
                entry("some", k.m(els, "push", k.m(v("dup"), "move", builder.tuple()))),
                entry("none", trap(builder)),
            ),
            k.m(widgets, "push", k.m(v(name), "move", builder.tuple())),
        ]

    k.dep(
        x,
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
            builder.let("stops", k.call("rgbs_new", builder.tuple())),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                builder.number(3),
                "stops",
                k.m(v("stops"), "push", ink_rgb(f(0), f(0), f(0))),
            ),
            builder.let(
                "brush",
                B(
                    "brush_make",
                    builder.record(*[entry(name, brush_value(name, DEFAULTS["b"][name])) for name in BRUSH_FIELDS]),
                ),
            ),
            builder.let("status", U("el", v("parent"), ts("t_div"), ts("c_status"))),
            builder.let("sec", S("st_section", v("st"), v("key"))),
            # the named controls' elements, the state's fields: the resolution, the output path, the ink model
            builder.let("dpi_row", U("row", v("parent"), ts("t_dpi"))),
            builder.let(
                "dpi_in",
                U("input_range", v("dpi_row"), f(50), f(600), f(1), f(DEFAULTS["dpi"])),
            ),
            builder.let("out_row", U("row", v("parent"), ts("t_out"))),
            builder.let("out_in", U("input_text", v("out_row"))),
            builder.let("model_sel", U("select_el", v("parent"), ts("t_model"))),
            *[U("option", v("model_sel"), ts("t_" + m)) for m in MODELS],
            builder.let("chg_o", component.shared_value(builder, k, "chg", k.m(v("changed"), "move", builder.tuple()))),
            builder.let(
                "rs_o",
                component.shared_new(
                    builder,
                    k,
                    "rs",
                    [
                        # the component is an owner of the shared store
                        ("st", S("st_share", v("st"))),
                        ("sec", v("sec")),
                        ("painting", k.call("painting_idle", builder.tuple())),
                        ("seen", k.call("opt_i32_none")),
                        ("model", constant(builder, k, "cmodel", DEFAULTS["model"])),
                        ("texs", k.call("texs_new", builder.tuple())),
                        ("paper", k.call("tex_opt_none", builder.tuple())),
                        ("tilebuf", k.call("bytes_new", builder.tuple())),
                        ("png", k.call("bytes_new", builder.tuple())),
                        ("path", k.call("bytes_new", builder.tuple())),
                        ("stops", k.m(v("stops"), "move", builder.tuple())),
                        ("brush", k.m(v("brush"), "move", builder.tuple())),
                        ("buf", k.call("bytes_new", builder.tuple())),
                        ("status", k.m(v("status"), "move", builder.tuple())),
                        ("dpi_in", k.m(v("dpi_in"), "move", builder.tuple())),
                        ("out_in", k.m(v("out_in"), "move", builder.tuple())),
                        ("model_sel", k.m(v("model_sel"), "move", builder.tuple())),
                        ("ink_els", k.call("inels_new", builder.tuple())),
                        ("brush_els", k.call("inels_new", builder.tuple())),
                        ("ch_p", v("cp")),
                        ("ch_v", v("cv")),
                        ("ch_tx", v("ctx")),
                        ("ch_ty", v("cty")),
                        ("total", k.num(0, "t_usize")),
                        ("done", k.num(0, "t_usize")),
                        ("dpi", f(DEFAULTS["dpi"])),
                        ("changed_at", f(0)),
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
                    k,
                    "rs",
                    v("rs_o"),
                    "rs",
                    "rsctl_t",
                    ["dpi_l", "out_l", "model_l", "inks", "brush_ranges"],
                    builder.let("dpi_l", U("listen_input", rs("dpi_in"), change_cb())),
                    builder.let("out_l", U("listen_change", rs("out_in"), change_cb())),
                    builder.let("model_l", U("listen_change", rs("model_sel"), change_cb())),
                    builder.let("inks", k.call("inputws_new", builder.tuple())),
                    *[
                        stmt
                        for i in range(3)
                        for stmt in control(
                            v("inks"),
                            rs("ink_els"),
                            "ink_w",
                            U("color", v("parent"), ts("t_ink%d" % i), change_cb()),
                        )
                    ],
                    builder.let("brush_ranges", k.call("inputws_new", builder.tuple())),
                    *[
                        stmt
                        for (field, _, lo, hi, step), dflt in zip(
                            BRUSH_CONTROLS,
                            [DEFAULTS["b"][field] for field, *_ in BRUSH_CONTROLS],
                        )
                        for stmt in control(
                            v("brush_ranges"),
                            rs("brush_els"),
                            "brush_w",
                            U(
                                "range",
                                v("parent"),
                                ts("l_" + field),
                                f(lo),
                                f(hi),
                                f(step),
                                f(dflt),
                                change_cb(),
                            ),
                        )
                    ],
                    k.call("rs_defaults", v("rs")),
                    k.call("rs_show", v("rs")),
                ),
            ),
            builder.return_(
                k.call(
                    "rsc_make",
                    builder.record(
                        *[
                            entry(c, builder.field(v("ctl"), c))
                            for c in [
                                "dpi_l",
                                "out_l",
                                "model_l",
                                "inks",
                                "brush_ranges",
                            ]
                        ],
                        entry("state", k.m(v("rs_o"), "move", builder.tuple())),
                        entry("chg", k.m(v("chg_o"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )

    # The samples of a stroke as the brush's dabs: the channels in the slots the editor gave (`rs.ch_*`; none: a
    # default), the geometry as it is.
    def chan(slot, j, default):
        return builder.match_of(
            slot,
            "__s",
            None,
            entry(
                "some", builder.module_builder.as_(sample_channel_at(k, builder, v("smp"), j, v("__s")), k.lo("t_f64"))
            ),
            entry("none", f(default)),
        )

    def smpf(j, name):
        return builder.field(k.m(v("smp"), "at", j), name)

    k.dep(
        x,
        "rs_dabs",
        ["rs", "smp", "dabs"],
        ["rs_ref", "samples_ref", "dabs_mut"],
        "t_void",
        k.for_(
            "j",
            k.num(0, "t_usize"),
            builder.field(v("smp"), "len"),
            "samples",
            k.m(
                v("dabs"),
                "push",
                builder.module_builder.as_(
                    builder.record(
                        entry("x", smpf(v("j"), "x")),
                        entry("y", smpf(v("j"), "y")),
                        entry("dx", smpf(v("j"), "tx")),
                        entry("dy", smpf(v("j"), "ty")),
                        entry("pressure", chan(rs("ch_p"), v("j"), 1.0)),
                        entry("speed", chan(rs("ch_v"), v("j"), 0.0)),
                        entry("tilt_x", chan(rs("ch_tx"), v("j"), 0.0)),
                        entry("tilt_y", chan(rs("ch_ty"), v("j"), 0.0)),
                        entry("t", smpf(v("j"), "t")),
                    ),
                    k.lo("dab_t"),
                ),
            ),
        ),
    )

    def waiting():
        return builder.sequence(set_phase("waiting"), k.set(rs("changed_at"), U("now")), status("s_waiting"))

    k.dep(
        x,
        "rs_sync",
        ["rs"],
        ["rs_mut"],
        "t_void",
        builder.sequence(
            k.if_(k.eq(S("st_changed_count", rs("st"), rs("sec")), builder.number(0)), k.ret()),
            S("st_changed_clear", rs("st"), rs("sec")),
            k.call("rs_defaults", v("rs")),
            builder.match_of(
                S("st_get", rs("st"), rs("sec"), k.i32(0)),
                "text",
                None,
                entry(
                    "some",
                    builder.sequence(
                        builder.let("p", J("jp_new", v("text"))),
                        builder.let("path", k.mut(rs("path"), "bytes")),
                        *read_object(
                            k,
                            builder,
                            J,
                            v("p"),
                            [
                                (
                                    ts("k_dpi"),
                                    [
                                        expect(
                                            k,
                                            builder,
                                            v("p"),
                                            "number",
                                            k.set(rs("dpi"), J("jr_num", v("ev"))),
                                        )
                                    ],
                                ),
                                (
                                    ts("k_model"),
                                    [
                                        expect(
                                            k,
                                            builder,
                                            v("p"),
                                            "string",
                                            model_of_name(v("ev")),
                                        )
                                    ],
                                ),
                                # the inks: the first three stops, each an array of three numbers
                                (
                                    ts("k_c"),
                                    [
                                        builder.let("i", k.num(0, "t_usize")),
                                        *[builder.let("c%d" % c, f(0)) for c in range(3)],
                                        *read_array(
                                            k,
                                            builder,
                                            v("p"),
                                            "inks",
                                            "array_begin",
                                            *[
                                                expect(
                                                    k,
                                                    builder,
                                                    v("p"),
                                                    "number",
                                                    setv("c%d" % c, J("jr_num", v("ev"))),
                                                )
                                                for c in range(3)
                                            ],
                                            expect(k, builder, v("p"), "array_end"),
                                            k.if_(
                                                k.lt(v("i"), builder.number(3)),
                                                k.set(
                                                    stop(v("i")),
                                                    ink_rgb(v("c0"), v("c1"), v("c2")),
                                                ),
                                            ),
                                            setv("i", k.add(v("i"), builder.number(1))),
                                        ),
                                    ],
                                ),
                                # the brush's fields, by name
                                (
                                    ts("k_b"),
                                    read_object(
                                        k,
                                        builder,
                                        J,
                                        v("p"),
                                        [
                                            (
                                                ts("k_b_" + field),
                                                [
                                                    expect(
                                                        k,
                                                        builder,
                                                        v("p"),
                                                        "number",
                                                        k.set(
                                                            bfield(field),
                                                            brush_from_num(
                                                                field,
                                                                J("jr_num", v("ev")),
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
                                    ts("k_out"),
                                    [
                                        expect(
                                            k,
                                            builder,
                                            v("p"),
                                            "string",
                                            k.m(v("path"), "clear", builder.tuple()),
                                            k.m(v("path"), "extend", v("ev")),
                                        )
                                    ],
                                ),
                            ],
                        ),
                    ),
                ),
                entry("none", builder.sequence()),
            ),
            k.call("rs_show", v("rs")),
            waiting(),
        ),
    )

    def segs_col(name, s):
        """The control point coordinate `name` of segment `s`."""
        return builder.field(k.m(v("segs"), "at", s), name)

    # Starts painting: the image over the strokes and the brush's reach, the strokes sampled a dab apart.
    k.dep(
        x,
        "rs_start",
        ["rs", "ed"],
        ["rs_mut", "ed_sref"],
        "t_void",
        builder.sequence(
            k.if_(
                k.eq(ED("ed_count", v("ed")), builder.number(0)),
                set_phase("idle"),
                status("s_empty"),
                k.ret(),
            ),
            builder.let("x0", f(1e300)),
            builder.let("y0", f(1e300)),
            builder.let("x1", f(-1e300)),
            builder.let("y1", f(-1e300)),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                ED("ed_count", v("ed")),
                "strokes",
                with_eff(
                    v("i"),
                    builder.let("segs", k.ref(builder.field(v("eff"), "segs"), "segs")),
                    k.for_(
                        "s",
                        k.num(0, "t_usize"),
                        builder.field(v("segs"), "len"),
                        "segs",
                        *[
                            stmt
                            for q in range(4)
                            for stmt in [
                                setv(
                                    "x0",
                                    k.fmin(v("x0"), segs_col(CTRL_COLUMNS[2 * q], v("s"))),
                                ),
                                setv(
                                    "x1",
                                    k.fmax(v("x1"), segs_col(CTRL_COLUMNS[2 * q], v("s"))),
                                ),
                                setv(
                                    "y0",
                                    k.fmin(
                                        v("y0"),
                                        segs_col(CTRL_COLUMNS[2 * q + 1], v("s")),
                                    ),
                                ),
                                setv(
                                    "y1",
                                    k.fmax(
                                        v("y1"),
                                        segs_col(CTRL_COLUMNS[2 * q + 1], v("s")),
                                    ),
                                ),
                            ]
                        ],
                    ),
                ),
            ),
            k.if_(
                k.gt(v("x0"), v("x1")),
                set_phase("idle"),
                status("s_empty"),
                k.ret(),
            ),
            builder.let("pad", B("br_reach", rs("brush"))),
            setv("x0", k.sub(v("x0"), v("pad"))),
            setv("y0", k.sub(v("y0"), v("pad"))),
            setv("x1", k.add(v("x1"), v("pad"))),
            setv("y1", k.add(v("y1"), v("pad"))),
            builder.let("mmpp", k.div(builder.number(25.4), k.fmax(rs("dpi"), builder.number(1)))),
            builder.let("w", k.trunc(k.ceil(k.div(k.sub(v("x1"), v("x0")), v("mmpp"))))),
            builder.let("h", k.trunc(k.ceil(k.div(k.sub(v("y1"), v("y0")), v("mmpp"))))),
            k.if_(
                k.gt(
                    k.mul(
                        k.div(k.add(v("w"), builder.number(TILE - 1)), builder.number(TILE)),
                        k.div(k.add(v("h"), builder.number(TILE - 1)), builder.number(TILE)),
                    ),
                    builder.number(MAX_TILES),
                ),
                set_phase("idle"),
                status("s_large"),
                k.ret(),
            ),
            # the new image and the new job, the strokes sampled into the job, then the active painting over them (the
            # old painting drops with its strokes)
            builder.let("img", T("rt_new", v("w"), v("h"), v("x0"), v("y0"), v("mmpp"))),
            builder.let(
                "job",
                B("br_new", CO("rc_model", rs("model")), rs("brush"), rs("stops")),
            ),
            builder.let("spacing", B("br_spacing", rs("brush"), v("mmpp"))),
            k.set(rs("total"), builder.number(0)),
            k.set(rs("done"), builder.number(0)),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                ED("ed_count", v("ed")),
                "sample",
                with_eff(
                    v("i"),
                    builder.let("smp", SP("samples_new")),
                    SP(
                        "sp_sample",
                        builder.field(v("eff"), "sp"),
                        builder.field(v("eff"), "segs"),
                        v("spacing"),
                        v("smp"),
                    ),
                    k.set(rs("total"), k.add(rs("total"), builder.field(v("smp"), "len"))),
                    builder.let("dabs", B("dabs_new", builder.tuple())),
                    k.call("rs_dabs", v("rs"), v("smp"), v("dabs")),
                    B("br_stroke", v("job"), k.m(v("dabs"), "move", builder.tuple())),
                ),
            ),
            B("br_start", v("job")),
            k.set(
                rs("painting"),
                k.call(
                    "painting_active",
                    k.call(
                        "paint_make",
                        builder.record(
                            entry("img", k.m(v("img"), "move", builder.tuple())),
                            entry("job", k.m(v("job"), "move", builder.tuple())),
                            entry("done", k.b(False)),
                        ),
                    ),
                ),
            ),
        ),
    )
    # The paper texture: one opaque white pixel.
    k.dep(
        x,
        "tex_new_paper",
        ["cv", "buf"],
        ["cv_sref", "bytes_mut"],
        "tex_t",
        builder.sequence(
            k.m(v("buf"), "clear", builder.tuple()),
            *[k.m(v("buf"), "push", builder.module_builder.as_(builder.number(255), k.lo("t_u8"))) for _ in range(4)],
            builder.let("tex", C("cv_tex_new", v("cv"))),
            C("cv_tex_set", v("cv"), v("tex"), builder.number(1), builder.number(1), v("buf")),
            builder.return_(k.m(v("tex"), "move", builder.tuple())),
        ),
    )
    # The painted tiles to their textures (each dirty tile's painted rectangle only; a tile not yet uploaded, or
    # painted all over, whole), until `deadline` (editor-ui's `now`): whether every tile is uploaded.
    k.dep(
        x,
        "rs_upload",
        ["rs", "cv", "deadline"],
        ["rs_mut", "cv_sref", "t_f64"],
        "t_bool",
        builder.match_of(
            rs("painting"),
            "pa",
            None,
            entry("idle", k.ret(k.b(True))),
            entry("waiting", k.ret(k.b(True))),
            entry(
                "active",
                builder.sequence(
                    builder.let("img", k.mut(builder.field(v("pa"), "img"), "img")),
                    builder.let("n", T("rt_tiles", v("img"))),
                    builder.let("texs", k.mut(rs("texs"), "texs")),
                    k.loop(
                        "texs",
                        k.if_(k.ge(builder.field(v("texs"), "len"), v("n")), k.brk("texs")),
                        k.m(v("texs"), "push", C("cv_tex_new", v("cv"))),
                    ),
                    builder.let("tilebuf", k.mut(rs("tilebuf"), "bytes")),
                    # the paper: one white pixel, stretched over the absent tiles
                    builder.match_of(
                        rs("paper"),
                        "_",
                        None,
                        entry("some", builder.sequence()),
                        entry(
                            "none",
                            builder.sequence(
                                builder.let(
                                    "white",
                                    k.call("tex_new_paper", v("cv"), v("tilebuf")),
                                ),
                                k.set(
                                    rs("paper"),
                                    k.call("tex_opt_some", k.m(v("white"), "move", builder.tuple())),
                                ),
                            ),
                        ),
                    ),
                    builder.let("color", CO("rc_model", rs("model"))),
                    k.for_(
                        "i",
                        k.num(0, "t_usize"),
                        v("n"),
                        "tiles",
                        k.if_(k.not_(T("rt_dirty", v("img"), v("i"))), k.cont("tiles")),
                        k.if_(k.ge(U("now"), v("deadline")), k.ret(k.b(False))),
                        builder.let("tw", T("rt_tile_w", v("img"), v("i"))),
                        builder.let("th", T("rt_tile_h", v("img"), v("i"))),
                        builder.let(
                            "r",
                            T(
                                "rt_tile_rgba",
                                v("img"),
                                v("i"),
                                v("color"),
                                v("tilebuf"),
                            ),
                        ),
                        T("rt_clean", v("img"), v("i")),
                        builder.let(
                            "rw",
                            k.add(k.sub(builder.field(v("r"), "x1"), builder.field(v("r"), "x0")), builder.number(1)),
                        ),
                        builder.let(
                            "rh",
                            k.add(k.sub(builder.field(v("r"), "y1"), builder.field(v("r"), "y0")), builder.number(1)),
                        ),
                        k.if_else(
                            k.and_(k.eq(v("rw"), v("tw")), k.eq(v("rh"), v("th"))),
                            C(
                                "cv_tex_set",
                                v("cv"),
                                k.m(v("texs"), "at", v("i")),
                                v("tw"),
                                v("th"),
                                v("tilebuf"),
                            ),
                            C(
                                "cv_tex_sub",
                                v("cv"),
                                k.m(v("texs"), "at", v("i")),
                                builder.field(v("r"), "x0"),
                                builder.field(v("r"), "y0"),
                                v("rw"),
                                v("rh"),
                                v("tilebuf"),
                            ),
                        ),
                    ),
                    k.ret(k.b(True)),
                ),
            ),
        ),
    )
    k.dep(
        x,
        "rs_frame",
        ["rs", "ed", "cv"],
        ["rs_mut", "ed_sref", "cv_sref"],
        "t_bool",
        builder.sequence(
            builder.let("now", U("now")),
            builder.let("ver", ED("ed_version", v("ed"))),
            k.if_(
                builder.match_of(
                    rs("seen"),
                    "seen",
                    None,
                    entry("some", k.ne(v("ver"), v("seen"))),
                    entry("none", k.b(True)),
                ),
                k.set(rs("seen"), k.call("opt_i32_some", v("ver"))),
                waiting(),
            ),
            builder.match_of(
                rs("painting"),
                "pa",
                None,
                entry(
                    "waiting",
                    k.if_(
                        k.ge(k.sub(v("now"), rs("changed_at")), builder.number(DEBOUNCE_MS)),
                        k.call("rs_start", v("rs"), v("ed")),
                    ),
                ),
                entry("idle", builder.sequence()),
                entry("active", builder.sequence()),
            ),
            # the debounce and the painting go on over frames: ask for the next; a done painting has nothing to do
            builder.match_of(
                rs("painting"),
                "pa",
                None,
                entry("idle", k.ret(k.b(False))),
                entry("waiting", builder.sequence(U("invalidate"), k.ret(k.b(False)))),
                entry("active", k.if_(builder.field(v("pa"), "done"), k.ret(k.b(False)))),
            ),
            U("invalidate"),
            builder.let("finished", k.b(False)),
            with_active(
                builder.let("img", k.mut(builder.field(v("pa"), "img"), "img")),
                builder.let("job", k.mut(builder.field(v("pa"), "job"), "job")),
                builder.sequence(
                    k.loop(
                        "slice",
                        builder.let("did", B("br_step", v("job"), v("img"), builder.number(SLICE_DABS))),
                        k.set(rs("done"), k.add(rs("done"), v("did"))),
                        k.if_(
                            k.lt(v("did"), builder.number(SLICE_DABS)),
                            setv("finished", k.b(True)),
                            k.brk("slice"),
                        ),
                        k.if_(
                            k.ge(k.sub(U("now"), v("now")), builder.number(SLICE_MS)),
                            k.brk("slice"),
                        ),
                    ),
                ),
            ),
            # the uploads share the frame's budget; what is left stays dirty for the next frame
            k.if_(
                k.not_(k.call("rs_upload", v("rs"), v("cv"), k.add(v("now"), builder.number(SLICE_MS)))),
                U("invalidate"),
            ),
            builder.let("png", k.mut(rs("png"), "bytes")),
            k.if_(
                k.not_(v("finished")),
                # the percentage's digits (text-llvm.atz; `status` builds its text in the state's `buf`): the dab
                # counts are `usize`s, the percentage below 100 a number for the text (`wrap` to i32: it fits)
                builder.let("pb", k.call("bytes_new", builder.tuple())),
                builder.let(
                    "pct_n",
                    k.if_else(
                        k.gt(rs("total"), builder.number(0)),
                        k.div(k.mul(rs("done"), builder.number(100)), rs("total")),
                        k.num(0, "t_usize"),
                    ),
                ),
                builder.let("pct", TX("int_text", k.mut(v("pb"), "bytes"), k.wrap(v("pct_n"), "t_i32"))),
                status("s_painting", ("str", v("pct")), "s_percent"),
                k.ret(k.b(False)),
            ),
            # done: the PNG
            k.m(v("png"), "clear", builder.tuple()),
            with_active(
                builder.let("img", k.ref(builder.field(v("pa"), "img"), "img")),
                builder.let("color", CO("rc_model", rs("model"))),
                builder.let(
                    "pw",
                    P(
                        "png_begin",
                        v("png"),
                        builder.field(v("img"), "w"),
                        builder.field(v("img"), "h"),
                        rs("dpi"),
                    ),
                ),
                builder.let("rowbuf", k.call("bytes_new", builder.tuple())),
                k.for_(
                    "y",
                    0,
                    builder.field(v("img"), "h"),
                    "rows",
                    T("rt_rgb8_row", v("img"), v("color"), v("y"), v("rowbuf")),
                    P("png_row", v("pw"), v("png"), k.bytes_str(v("rowbuf"))),
                ),
                P("png_end", k.m(v("pw"), "move", builder.tuple()), v("png")),
                k.set(builder.field(v("pa"), "done"), k.b(True)),
            ),
            status("s_ready"),
            builder.return_(k.b(True)),
        ),
    )
    # the PNG and its path leave as owned copies (a view would outlive the state's guard)
    for name, field in [("rs_png", "png"), ("rs_path", "path")]:
        k.dep(
            x,
            name,
            ["rs"],
            ["rs_ref"],
            "bytes_t",
            builder.sequence(
                builder.let("c", k.call("bytes_new", builder.tuple())),
                k.m(v("c"), "extend", k.bytes_str(rs(field))),
                builder.return_(k.m(v("c"), "move", builder.tuple())),
            ),
        )
    k.dep(
        x,
        "rs_written",
        ["rs", "ok"],
        ["rs_mut", "t_bool"],
        "t_void",
        builder.sequence(
            k.if_(is_done(), set_phase("idle")),
            k.if_else(
                v("ok"),
                status("s_saved", ("str", k.bytes_str(rs("path")))),
                status("s_failed", ("str", k.bytes_str(rs("path")))),
            ),
        ),
    )
    k.dep(
        x,
        "rs_draw",
        ["rs", "cv", "alpha"],
        ["rs_ref", "cv_sref", "t_f64"],
        "t_void",
        builder.match_of(
            rs("painting"),
            "pa",
            None,
            entry("idle", builder.sequence()),
            entry("waiting", builder.sequence()),
            entry(
                "active",
                builder.sequence(
                    builder.let("img", k.ref(builder.field(v("pa"), "img"), "img")),
                    builder.let("n", T("rt_tiles", v("img"))),
                    builder.let("texs", k.ref(rs("texs"), "texs")),
                    builder.let("view", C("cv_view", v("cv"))),
                    # nothing to draw until the textures are made; tiles outside the view are skipped
                    k.if_(
                        k.ge(builder.field(v("texs"), "len"), v("n")),
                        k.for_(
                            "i",
                            k.num(0, "t_usize"),
                            v("n"),
                            "tiles",
                            builder.let("r", T("rt_tile_rect", v("img"), v("i"))),
                            k.if_(
                                k.or_(
                                    k.or_(
                                        k.lt(builder.field(v("r"), "x1"), builder.field(v("view"), "x0")),
                                        k.gt(builder.field(v("r"), "x0"), builder.field(v("view"), "x1")),
                                    ),
                                    k.or_(
                                        k.lt(builder.field(v("r"), "y1"), builder.field(v("view"), "y0")),
                                        k.gt(builder.field(v("r"), "y0"), builder.field(v("view"), "y1")),
                                    ),
                                ),
                                k.cont("tiles"),
                            ),
                            k.if_else(
                                T("rt_has", v("img"), v("i")),
                                C(
                                    "cv_image",
                                    v("cv"),
                                    k.m(v("texs"), "at", v("i")),
                                    *[builder.field(v("r"), f) for f in editor_types.RECT_FIELDS],
                                    v("alpha"),
                                ),
                                builder.match_of(
                                    rs("paper"),
                                    "paper",
                                    None,
                                    entry(
                                        "some",
                                        C(
                                            "cv_image",
                                            v("cv"),
                                            v("paper"),
                                            *[builder.field(v("r"), f) for f in editor_types.RECT_FIELDS],
                                            v("alpha"),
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
    k.finish(x)
    return library(builder, x, TYPE_EXPORTS, EXPORTS)
