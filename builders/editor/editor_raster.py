"""editor-raster.atz: painting the edited splines with a bristle brush into an image, and the PNG of it (llvm target;
dependencies over raster-brush.atz, typed with the ecosystem's libraries).

The settings are entry 0 of the document's section the layer registers: `{"dpi": d, "model": "rgb"|"km", "c": [[r, g,
b], [r, g, b], [r, g, b]], "b": [radius, bristles, bristle, deposit, pickup, reload, dry_from, dry_to, tilt, seed], "out":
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
pressure, speed and tilt channel slots, options) owns the controls and one owner of the state (`state`); each control's closure owns
another share of the state, so none holds a bare pointer, and the component's drop removes the controls before the
state's last owner goes. A change writes the settings and then calls the editor's callable `changed` (editor-ui.atz
`ev_cb`, owned; shared apart from the state, called with it released) with the event. `rs_sync(rs)` follows the document. Each
frame `rs_frame(rs, ed, cv)` paints (editor-spline.atz's splines; the tiles shown on the canvas `cv`) and is true when
a PNG is ready: `rs_png(rs)` and `rs_path(rs)` (`str` views; the editor writes it, then calls `rs_written(rs,
status)`). `rs_draw(rs, cv, alpha)` shows the image."""

from ..collections import closure as closure_lib
from ..eco_mb import p
from .component import constant, enum, imports, record, trap, use, vec, with_entry
from .editor_json import expect, read_array, read_object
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
from ..wasm import text_llvm
from ..wasm.kit import library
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
    "t_input_ev": "input",
    "t_change": "change",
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
    "input_own",
    "select_t",
    "select_own",
    "el_t",
    "el_own",
    "inputw_t",
    "inputw_own",
    "selectw_t",
    "selectw_own",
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
    ("canvas", ["cv_sref", "tex_t", "tex_own", "tex_raw"]),
    ("edit", ["ed_sref", "ed_ref", "ed_rguard", "eff_ref"]),
    (
        "spline",
        [
            "samples_t",
            "samples_own",
            "samples_raw",
            "samples_ref",
            "segs_raw",
            "segs_ref",
            "spline_raw",
            "spline_ref",
        ],
    ),
    ("tiles", ["img_t", "img_own", "img_raw", "img_ref", "img_mut", "rect_t"]),
    (
        "brush",
        [
            "brush_t",
            "brush_own",
            "brush_raw",
            "job_t",
            "job_own",
            "job_raw",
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


def module(e):
    k = component.StateKit(e, "rs", [n for n in EXPORTS if n != "rs_new"])
    x = []
    k.bind(x)
    x.append(e.let("libc", e.import_local("libc", "libc-2.42.atz")))
    imports(
        e,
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
    x.append(
        e.let(
            "h_dup",
            e.call(
                e.fld(e.v("webidl"), "intrinsic"),
                e.rec(p("iface", e.s("")), p("member", e.s("handle_dup"))),
            ),
        )
    )
    use(e, x, "types", editor_types.EXPORTS)
    use(e, x, "ui", UI_TYPES)
    for lib, ns in LIB_TYPES:
        use(e, x, lib, ns)
    for name, elem in [
        ("texs", "tex_t"),
        ("inputws", "inputw_t"),
        ("inels", "input_t"),
    ]:
        vec(e, x, name, elem)
    for name, elem in [("tex_opt", "tex_t")]:
        x.append(e.let(name + "_r", e.call(e.fld(e.v("option"), "type"), e.v(elem))))
        for f in ["t", "some", "none"]:
            x.append(e.let(name + "_" + f, e.fld(e.v(name + "_r"), "type" if f == "t" else f)))
    # The painting's state (`painting_t`): idle, waiting for the debounce, or active: the image and the job of the
    # painting under way (`paint_t`, owned), `done` once every dab is painted (the PNG is written, the picture shown).
    record(e, x, "paint", [("img", "img_t"), ("job", "job_t"), ("done", "t_bool")])
    x.append(
        e.let(
            "painting_d",
            e.call(e.fld(e.v("union"), "declare"), e.tup(*[e.s(n) for n in PHASES])),
        )
    )
    x.append(
        e.let(
            "painting",
            e.call(
                e.fld(e.v("union"), "impl"),
                e.rec(
                    p("union", e.fld(e.v("painting_d"), "raw")),
                    p(
                        "payloads",
                        e.rec(
                            p("idle", e.fld(e.v("llvm"), "unit")),
                            p("waiting", e.fld(e.v("llvm"), "unit")),
                            p("active", e.v("paint_t")),
                        ),
                    ),
                ),
            ),
        )
    )
    x.append(e.let("painting_t", e.fld(e.v("painting"), "type")))
    for n in PHASES:
        x.append(e.let("painting_" + n, e.call_m(e.fld(e.v("painting"), "make"), "get", e.s(n))))
    component.shared_record(
        e,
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
            ("ch_p", "opt_i32_t"),
            ("ch_v", "opt_i32_t"),
            ("ch_tx", "opt_i32_t"),
            ("ch_ty", "opt_i32_t"),
            ("total", "t_i32"),
            ("done", "t_i32"),
            ("dpi", "t_f64"),
            ("changed_at", "t_f64"),
        ],
    )
    # the editor's callable, shared apart from the state: the change closure calls it with the state released (the
    # editor then reads the layer again)
    component.shared_cell(e, x, "chg", "ev_cb_t")
    # the component: the controls (dropped first, in order: the dpi range, the output path textbox, the model
    # select, the three ink colours and the brush ranges of `BRUSH_CONTROLS`), the state's owner and the editor's
    # callable
    record(
        e,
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
        e.let(
            "rsctl_t",
            e.call(
                e.fld(e.v("llvm"), "record"),
                e.rec(
                    *[p(n, e.v("listener_t")) for n in ["dpi_l", "out_l", "model_l"]],
                    *[p(n, e.v("inputws_t")) for n in ["inks", "brush_ranges"]],
                ),
            ),
        )
    )
    for name, text in TEXTS.items():
        k.text(x, name, text)
    v = e.v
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
        return e.fld(v("rs"), name)

    def setv(name, val):
        return e.mb.set(v(name), val)

    def bfield(name):
        return e.fld(rs("brush"), name)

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
        return e.mb.as_(e.tup(r, g, b), k.lo("rgb_t"))

    def widget_el(elem, pre):
        """A control's element (an owned dup the state keeps), as a reference to `pre`'s handle type."""
        return e.mb.as_(elem, k.lo(pre + "_ref"))

    def dpi_widget():
        return widget_el(rs("dpi_in"), "input")

    def out_widget():
        return widget_el(rs("out_in"), "input")

    def set_phase(name):
        """Statement: the painting enters the payload-less phase `name` (what it held drops)."""
        return k.set(rs("painting"), k.call("painting_" + name, e.tup()))

    def with_active(*body_):
        """A statement running `body_` with `pa` the active painting (its `img`, `job`, `done`), in the other phases
        nothing."""
        return e.match_of(
            rs("painting"),
            "pa",
            None,
            p("active", e.seq(*body_)),
            p("idle", e.seq()),
            p("waiting", e.seq()),
        )

    def is_done():
        """Whether the painting is active and done."""
        return e.match_of(
            rs("painting"),
            "pa",
            None,
            p("active", e.mb.as_(e.fld(v("pa"), "done"), k.lo("t_bool"))),
            p("idle", k.b(False)),
            p("waiting", k.b(False)),
        )

    def model_index(model):
        """The model's position in its select: its index in the enumeration."""
        return e.mb.as_(model, k.lo("t_i32"))

    def model_at(index):
        """The model at a select position (the select's options are the enumeration's variants, in order)."""
        return e.match_of(
            k.call("cmodel_of_index", index),
            "__m",
            None,
            p("some", v("__m")),
            p("none", trap(e)),
        )

    def model_name(model):
        return e.match_of(model, "_", None, *[p(m, ts("v_" + m)) for m in MODELS])

    def model_of_name(name):
        """The model a document names; an unknown name traps."""
        known = k.b(False)
        for m in MODELS:
            known = k.or_(known, k.lib("types", "str_eq", name, ts("v_" + m)))
        out = constant(e, k, "cmodel", MODELS[-1])
        for m in reversed(MODELS[:-1]):
            out = k.if_else(
                k.lib("types", "str_eq", name, ts("v_" + m)),
                constant(e, k, "cmodel", m),
                out,
            )
        return e.seq(k.if_(k.not_(known), trap(e)), k.set(rs("model"), out))

    def model_widget():
        return widget_el(rs("model_sel"), "select")

    def ink_widget(i):
        return widget_el(k.m(rs("ink_els"), "at", e.n(i)), "input")

    def brush_widget(i):
        return widget_el(k.m(rs("brush_els"), "at", e.n(i)), "input")

    def status(*parts):
        """The status line: the texts and `str` `parts` (a text name, or ("str", expr))."""
        out = [
            e.let("sbuf", k.mut(rs("buf"), "bytes")),
            k.m(v("sbuf"), "clear", e.tup()),
        ]
        for part in parts:
            if isinstance(part, tuple):
                out.append(k.m(v("sbuf"), "extend", part[1]))
            else:
                out.append(k.m(v("sbuf"), "extend", ts(part)))
        out.append(U("text", rs("status"), k.bytes_str(v("sbuf"))))
        return e.seq(*out)

    def with_eff(i, *body_):
        """A statement running `body_` with `eff` a shared borrow of the spline editor's edit record `i` (the spline
        editor's reader held)."""
        return e.seq(
            *component.guarded(e, k, "ed", v("ed"), "edr", "ref"),
            with_entry(
                e,
                k,
                e.fld(v("edr"), "effs"),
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
        e.seq(
            k.set(rs("dpi"), f(DEFAULTS["dpi"])),
            k.set(rs("model"), constant(e, k, "cmodel", DEFAULTS["model"])),
            *[k.set(stop(e.n(i)), ink_rgb(*[f(c) for c in rgb])) for i, rgb in enumerate(DEFAULTS["c"])],
            *[k.set(bfield(name), brush_value(name, DEFAULTS["b"][name])) for name in BRUSH_FIELDS],
            e.let("path", k.mut(rs("path"), "bytes")),
            k.m(v("path"), "clear", e.tup()),
            k.m(v("path"), "extend", ts("d_out")),
        ),
    )

    def rgb_of_stop(i):
        """Stop `i` (an `rgb_t`)."""
        return stop(e.n(i))

    # The controls show the settings.
    k.dep(
        x,
        "rs_show",
        ["rs"],
        ["rs_ref"],
        "t_void",
        e.seq(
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
        e.seq(
            k.set(rs("dpi"), U("value", dpi_widget())),
            k.set(rs("model"), model_at(U("selected", model_widget()))),
            *[k.set(stop(e.n(i)), U("color_get", ink_widget(i))) for i in range(3)],
            *[
                k.set(bfield(field), brush_from_num(field, U("value", brush_widget(i))))
                for i, (field, *_) in enumerate(BRUSH_CONTROLS)
            ],
            e.let("path", k.mut(rs("path"), "bytes")),
            k.m(v("path"), "clear", e.tup()),
            e.seq(
                e.let("got", U("textbox_get", out_widget())),
                k.m(v("path"), "extend", k.bytes_str(v("got"))),
            ),
            # the settings' entry
            e.let("buf", k.mut(rs("buf"), "bytes")),
            k.m(v("buf"), "clear", e.tup()),
            e.let("w", J("jw_new", v("buf"))),
            k.m(v("w"), "object_begin", e.tup()),
            k.m(v("w"), "key", ts("k_dpi")),
            J("jw_num", v("w"), rs("dpi")),
            k.m(v("w"), "key", ts("k_model")),
            k.m(v("w"), "string", model_name(rs("model"))),
            k.m(v("w"), "key", ts("k_c")),
            k.m(v("w"), "array_begin", e.tup()),
            *[
                e.seq(
                    k.m(v("w"), "array_begin", e.tup()),
                    *[J("jw_num", v("w"), e.mb.field(stop(e.n(i)), e.n(c))) for c in range(3)],
                    k.m(v("w"), "array_end", e.tup()),
                )
                for i in range(3)
            ],
            k.m(v("w"), "array_end", e.tup()),
            k.m(v("w"), "key", ts("k_b")),
            k.m(v("w"), "object_begin", e.tup()),
            *[
                stmt
                for field in BRUSH_FIELDS
                for stmt in [
                    k.m(v("w"), "key", ts("k_b_" + field)),
                    J("jw_num", v("w"), brush_num(field)),
                ]
            ],
            k.m(v("w"), "object_end", e.tup()),
            k.m(v("w"), "key", ts("k_out")),
            k.m(v("w"), "string", k.bytes_str(v("path"))),
            k.m(v("w"), "object_end", e.tup()),
            S("st_put", rs("st"), rs("sec"), k.i32(0), v("buf")),
        ),
    )
    # The controls' closure (editor-ui's `ev_cb`): owns a share of the layer's state and of the editor's callable,
    # writes the settings (the state's writer held), then the editor's `changed` with the event (the state released:
    # the editor reads the layer again).
    cap = e.fld(e.v("self"), "rs")
    x.append(
        e.let(
            "change_make",
            e.fld(
                e.call(
                    e.fld(e.v("closure"), "new"),
                    e.rec(
                        p("callable", e.v("ev_cb_t")),
                        p("capture", e.rec(p("rs", e.v("rs_t")), p("chg", e.v("chg_t")))),
                        p(
                            "body",
                            e.stage(
                                e.seq(
                                    e.seq(*component.guarded(e, k, "rs", cap, "rs"), k.call("rs_on_change", v("rs"))),
                                    component.notify(
                                        e, k, "chg", e.fld(e.v("self"), "chg"), k.m(e.v("arg"), "move", e.tup())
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
        return component.notifying_closure(e, k, "change_make", "rs")

    def control(widgets, els, name, make):
        """Statements making the control `name` (`make`, an owned widget, one of a uniform set), pushed into the
        component's `widgets` vec, and an owned dup of its element into the state's `els`.
        """
        return [
            e.let(name, make),
            k.m(
                els,
                "push",
                e.mb.as_(k.call("h_dup", e.fld(v(name), "el")), k.lo("input_own")),
            ),
            k.m(widgets, "push", k.m(v(name), "move", e.tup())),
        ]

    k.dep(
        x,
        "rs_new",
        ["st", "key", "cp", "cv", "ctx", "cty", "parent", "changed"],
        [
            "st_sref",
            "str_t",
            "opt_i32_t",
            "opt_i32_t",
            "opt_i32_t",
            "opt_i32_t",
            "node_ref",
            "ev_cb_t",
        ],
        "rsc_t",
        e.seq(
            e.let("stops", k.call("rgbs_new", e.tup())),
            k.for_(
                "i",
                0,
                e.n(3),
                "stops",
                k.m(v("stops"), "push", ink_rgb(f(0), f(0), f(0))),
            ),
            e.let(
                "brush",
                B(
                    "brush_make",
                    e.rec(*[p(name, brush_value(name, DEFAULTS["b"][name])) for name in BRUSH_FIELDS]),
                ),
            ),
            e.let("status", U("el", v("parent"), ts("t_div"), ts("c_status"))),
            e.let("sec", S("st_section", v("st"), v("key"))),
            # the named controls' elements, the state's fields: the resolution, the output path, the ink model
            e.let("dpi_row", U("row", v("parent"), ts("t_dpi"))),
            e.let(
                "dpi_in",
                U("input_range", v("dpi_row"), f(50), f(600), f(1), f(DEFAULTS["dpi"])),
            ),
            e.let("out_row", U("row", v("parent"), ts("t_out"))),
            e.let("out_in", U("input_text", v("out_row"))),
            e.let("model_sel", U("select_el", v("parent"), ts("t_model"))),
            *[U("option", v("model_sel"), ts("t_" + m)) for m in MODELS],
            e.let("chg_o", component.shared_value(e, k, "chg", k.m(v("changed"), "move", e.tup()))),
            e.let(
                "rs_o",
                component.shared_new(
                    e,
                    k,
                    "rs",
                    [
                        # the component is an owner of the shared store
                        ("st", S("st_share", v("st"))),
                        ("sec", v("sec")),
                        ("painting", k.call("painting_idle", e.tup())),
                        ("seen", k.call("opt_i32_none")),
                        ("model", constant(e, k, "cmodel", DEFAULTS["model"])),
                        ("texs", k.call("texs_new", e.tup())),
                        ("paper", k.call("tex_opt_none", e.tup())),
                        ("tilebuf", k.call("bytes_new", e.tup())),
                        ("png", k.call("bytes_new", e.tup())),
                        ("path", k.call("bytes_new", e.tup())),
                        ("stops", k.m(v("stops"), "move", e.tup())),
                        ("brush", k.m(v("brush"), "move", e.tup())),
                        ("buf", k.call("bytes_new", e.tup())),
                        ("status", k.m(v("status"), "move", e.tup())),
                        ("dpi_in", k.m(v("dpi_in"), "move", e.tup())),
                        ("out_in", k.m(v("out_in"), "move", e.tup())),
                        ("model_sel", k.m(v("model_sel"), "move", e.tup())),
                        ("ink_els", k.call("inels_new", e.tup())),
                        ("brush_els", k.call("inels_new", e.tup())),
                        ("ch_p", v("cp")),
                        ("ch_v", v("cv")),
                        ("ch_tx", v("ctx")),
                        ("ch_ty", v("cty")),
                        ("total", k.i32(0)),
                        ("done", k.i32(0)),
                        ("dpi", f(DEFAULTS["dpi"])),
                        ("changed_at", f(0)),
                    ],
                ),
            ),
            # the named controls' listeners, each a closure of the one change handler sharing the state; the uniform
            # sets (the inks, the brush ranges) are widget vecs with dups of their elements in the state; then the
            # component record once (the state reached under its writer, which ends with the block)
            e.let(
                "ctl",
                component.made_under(
                    e,
                    k,
                    "rs",
                    v("rs_o"),
                    "rs",
                    "rsctl_t",
                    ["dpi_l", "out_l", "model_l", "inks", "brush_ranges"],
                    e.let("dpi_l", U("listen", rs("dpi_in"), ts("t_input_ev"), change_cb())),
                    e.let("out_l", U("listen", rs("out_in"), ts("t_change"), change_cb())),
                    e.let("model_l", U("listen", rs("model_sel"), ts("t_change"), change_cb())),
                    e.let("inks", k.call("inputws_new", e.tup())),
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
                    e.let("brush_ranges", k.call("inputws_new", e.tup())),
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
            e.ret(
                k.call(
                    "rsc_make",
                    e.rec(
                        *[
                            p(c, e.fld(v("ctl"), c))
                            for c in [
                                "dpi_l",
                                "out_l",
                                "model_l",
                                "inks",
                                "brush_ranges",
                            ]
                        ],
                        p("state", k.m(v("rs_o"), "move", e.tup())),
                        p("chg", k.m(v("chg_o"), "move", e.tup())),
                    ),
                )
            ),
        ),
    )

    # The samples of a stroke as the brush's dabs: the channels in the slots the editor gave (`rs.ch_*`; none: a
    # default), the geometry as it is.
    def chan(slot, j, default):
        return e.match_of(
            slot,
            "__s",
            None,
            p("some", e.mb.as_(sample_channel_at(k, e, v("smp"), j, v("__s")), k.lo("t_f64"))),
            p("none", f(default)),
        )

    def smpf(j, name):
        return e.fld(k.m(v("smp"), "at", j), name)

    k.dep(
        x,
        "rs_dabs",
        ["rs", "smp", "dabs"],
        ["rs_ref", "samples_ref", "dabs_mut"],
        "t_void",
        k.for_(
            "j",
            0,
            e.mb.as_(e.fld(v("smp"), "len"), k.lo("t_i32")),
            "samples",
            k.m(
                v("dabs"),
                "push",
                e.mb.as_(
                    e.rec(
                        p("x", smpf(v("j"), "x")),
                        p("y", smpf(v("j"), "y")),
                        p("dx", smpf(v("j"), "tx")),
                        p("dy", smpf(v("j"), "ty")),
                        p("pressure", chan(rs("ch_p"), v("j"), 1.0)),
                        p("speed", chan(rs("ch_v"), v("j"), 0.0)),
                        p("tilt_x", chan(rs("ch_tx"), v("j"), 0.0)),
                        p("tilt_y", chan(rs("ch_ty"), v("j"), 0.0)),
                        p("t", smpf(v("j"), "t")),
                    ),
                    k.lo("dab_t"),
                ),
            ),
        ),
    )

    def waiting():
        return e.seq(set_phase("waiting"), k.set(rs("changed_at"), U("now")), status("s_waiting"))

    k.dep(
        x,
        "rs_sync",
        ["rs"],
        ["rs_mut"],
        "t_void",
        e.seq(
            k.if_(k.eq(S("st_changed_count", rs("st"), rs("sec")), e.n(0)), k.ret()),
            S("st_changed_clear", rs("st"), rs("sec")),
            k.call("rs_defaults", v("rs")),
            e.match_of(
                S("st_get", rs("st"), rs("sec"), k.i32(0)),
                "text",
                None,
                p(
                    "some",
                    e.seq(
                        e.let("p", J("jp_new", k.bytes_str(v("text")))),
                        e.let("path", k.mut(rs("path"), "bytes")),
                        *read_object(
                            k,
                            e,
                            J,
                            v("p"),
                            [
                                (
                                    ts("k_dpi"),
                                    [
                                        expect(
                                            k,
                                            e,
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
                                            e,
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
                                        e.let("i", k.i32(0)),
                                        *[e.let("c%d" % c, f(0)) for c in range(3)],
                                        *read_array(
                                            k,
                                            e,
                                            v("p"),
                                            "inks",
                                            "array_begin",
                                            *[
                                                expect(
                                                    k,
                                                    e,
                                                    v("p"),
                                                    "number",
                                                    setv("c%d" % c, J("jr_num", v("ev"))),
                                                )
                                                for c in range(3)
                                            ],
                                            expect(k, e, v("p"), "array_end"),
                                            k.if_(
                                                k.lt(v("i"), e.n(3)),
                                                k.set(
                                                    stop(v("i")),
                                                    ink_rgb(v("c0"), v("c1"), v("c2")),
                                                ),
                                            ),
                                            setv("i", k.add(v("i"), e.n(1))),
                                        ),
                                    ],
                                ),
                                # the brush's fields, by name
                                (
                                    ts("k_b"),
                                    read_object(
                                        k,
                                        e,
                                        J,
                                        v("p"),
                                        [
                                            (
                                                ts("k_b_" + field),
                                                [
                                                    expect(
                                                        k,
                                                        e,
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
                                            e,
                                            v("p"),
                                            "string",
                                            k.m(v("path"), "clear", e.tup()),
                                            k.m(v("path"), "extend", v("ev")),
                                        )
                                    ],
                                ),
                            ],
                        ),
                    ),
                ),
                p("none", e.seq()),
            ),
            k.call("rs_show", v("rs")),
            waiting(),
        ),
    )

    def segs_col(name, s):
        """The control point coordinate `name` of segment `s`."""
        return e.fld(k.m(v("segs"), "at", s), name)

    # Starts painting: the image over the strokes and the brush's reach, the strokes sampled a dab apart.
    k.dep(
        x,
        "rs_start",
        ["rs", "ed"],
        ["rs_mut", "ed_sref"],
        "t_void",
        e.seq(
            k.if_(
                k.eq(ED("ed_count", v("ed")), e.n(0)),
                set_phase("idle"),
                status("s_empty"),
                k.ret(),
            ),
            e.let("x0", f(1e300)),
            e.let("y0", f(1e300)),
            e.let("x1", f(-1e300)),
            e.let("y1", f(-1e300)),
            k.for_(
                "i",
                0,
                ED("ed_count", v("ed")),
                "strokes",
                with_eff(
                    v("i"),
                    e.let("segs", k.ref(e.fld(v("eff"), "segs"), "segs")),
                    k.for_(
                        "s",
                        0,
                        e.fld(v("segs"), "len"),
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
            e.let("pad", B("br_reach", rs("brush"))),
            setv("x0", k.sub(v("x0"), v("pad"))),
            setv("y0", k.sub(v("y0"), v("pad"))),
            setv("x1", k.add(v("x1"), v("pad"))),
            setv("y1", k.add(v("y1"), v("pad"))),
            e.let("mmpp", k.div(e.n(25.4), k.fmax(rs("dpi"), e.n(1)))),
            e.let("w", k.trunc(k.ceil(k.div(k.sub(v("x1"), v("x0")), v("mmpp"))))),
            e.let("h", k.trunc(k.ceil(k.div(k.sub(v("y1"), v("y0")), v("mmpp"))))),
            k.if_(
                k.gt(
                    k.mul(
                        k.div(k.add(v("w"), e.n(TILE - 1)), e.n(TILE)),
                        k.div(k.add(v("h"), e.n(TILE - 1)), e.n(TILE)),
                    ),
                    e.n(MAX_TILES),
                ),
                set_phase("idle"),
                status("s_large"),
                k.ret(),
            ),
            # the new image and the new job, the strokes sampled into the job, then the active painting over them (the
            # old painting drops with its strokes)
            e.let("img", T("rt_new", v("w"), v("h"), v("x0"), v("y0"), v("mmpp"))),
            e.let(
                "job",
                B("br_new", CO("rc_model", rs("model")), rs("brush"), rs("stops")),
            ),
            e.let("spacing", B("br_spacing", rs("brush"), v("mmpp"))),
            k.set(rs("total"), e.n(0)),
            k.set(rs("done"), e.n(0)),
            k.for_(
                "i",
                0,
                ED("ed_count", v("ed")),
                "sample",
                with_eff(
                    v("i"),
                    e.let("smp", SP("samples_new")),
                    SP(
                        "sp_sample",
                        e.fld(v("eff"), "sp"),
                        e.fld(v("eff"), "segs"),
                        v("spacing"),
                        v("smp"),
                    ),
                    k.set(rs("total"), k.add(rs("total"), e.fld(v("smp"), "len"))),
                    e.let("dabs", B("dabs_new", e.tup())),
                    k.call("rs_dabs", v("rs"), v("smp"), v("dabs")),
                    B("br_stroke", v("job"), k.m(v("dabs"), "move", e.tup())),
                ),
            ),
            B("br_start", v("job")),
            k.set(
                rs("painting"),
                k.call(
                    "painting_active",
                    k.call(
                        "paint_make",
                        e.rec(
                            p("img", k.m(v("img"), "move", e.tup())),
                            p("job", k.m(v("job"), "move", e.tup())),
                            p("done", k.b(False)),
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
        e.seq(
            k.m(v("buf"), "clear", e.tup()),
            *[k.m(v("buf"), "push", e.mb.as_(e.n(255), k.lo("t_u8"))) for _ in range(4)],
            e.let("tex", C("cv_tex_new", v("cv"))),
            C("cv_tex_set", v("cv"), v("tex"), e.n(1), e.n(1), e.fld(v("buf"), "data")),
            e.ret(k.m(v("tex"), "move", e.tup())),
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
        e.match_of(
            rs("painting"),
            "pa",
            None,
            p("idle", k.ret(k.b(True))),
            p("waiting", k.ret(k.b(True))),
            p(
                "active",
                e.seq(
                    e.let("img", k.mut(e.fld(v("pa"), "img"), "img")),
                    e.let("n", T("rt_tiles", v("img"))),
                    e.let("texs", k.mut(rs("texs"), "texs")),
                    k.loop(
                        "texs",
                        k.if_(k.ge(e.fld(v("texs"), "len"), v("n")), k.brk("texs")),
                        k.m(v("texs"), "push", C("cv_tex_new", v("cv"))),
                    ),
                    e.let("tilebuf", k.mut(rs("tilebuf"), "bytes")),
                    # the paper: one white pixel, stretched over the absent tiles
                    e.match_of(
                        rs("paper"),
                        "_",
                        None,
                        p("some", e.seq()),
                        p(
                            "none",
                            e.seq(
                                e.let(
                                    "white",
                                    k.call("tex_new_paper", v("cv"), v("tilebuf")),
                                ),
                                k.set(
                                    rs("paper"),
                                    k.call("tex_opt_some", k.m(v("white"), "move", e.tup())),
                                ),
                            ),
                        ),
                    ),
                    e.let("color", CO("rc_model", rs("model"))),
                    k.for_(
                        "i",
                        0,
                        v("n"),
                        "tiles",
                        k.if_(k.not_(T("rt_dirty", v("img"), v("i"))), k.cont("tiles")),
                        k.if_(k.ge(U("now"), v("deadline")), k.ret(k.b(False))),
                        e.let("tw", T("rt_tile_w", v("img"), v("i"))),
                        e.let("th", T("rt_tile_h", v("img"), v("i"))),
                        e.let(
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
                        e.let(
                            "rw",
                            k.add(k.sub(e.fld(v("r"), "x1"), e.fld(v("r"), "x0")), e.n(1)),
                        ),
                        e.let(
                            "rh",
                            k.add(k.sub(e.fld(v("r"), "y1"), e.fld(v("r"), "y0")), e.n(1)),
                        ),
                        k.if_else(
                            k.and_(k.eq(v("rw"), v("tw")), k.eq(v("rh"), v("th"))),
                            C(
                                "cv_tex_set",
                                v("cv"),
                                k.m(v("texs"), "at", v("i")),
                                v("tw"),
                                v("th"),
                                e.fld(v("tilebuf"), "data"),
                            ),
                            C(
                                "cv_tex_sub",
                                v("cv"),
                                k.m(v("texs"), "at", v("i")),
                                e.fld(v("r"), "x0"),
                                e.fld(v("r"), "y0"),
                                v("rw"),
                                v("rh"),
                                e.fld(v("tilebuf"), "data"),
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
        e.seq(
            e.let("now", U("now")),
            e.let("ver", ED("ed_version", v("ed"))),
            k.if_(
                e.match_of(
                    rs("seen"),
                    "seen",
                    None,
                    p("some", k.ne(v("ver"), v("seen"))),
                    p("none", k.b(True)),
                ),
                k.set(rs("seen"), k.call("opt_i32_some", v("ver"))),
                waiting(),
            ),
            e.match_of(
                rs("painting"),
                "pa",
                None,
                p(
                    "waiting",
                    k.if_(
                        k.ge(k.sub(v("now"), rs("changed_at")), e.n(DEBOUNCE_MS)),
                        k.call("rs_start", v("rs"), v("ed")),
                    ),
                ),
                p("idle", e.seq()),
                p("active", e.seq()),
            ),
            # the debounce and the painting go on over frames: ask for the next; a done painting has nothing to do
            e.match_of(
                rs("painting"),
                "pa",
                None,
                p("idle", k.ret(k.b(False))),
                p("waiting", e.seq(U("invalidate"), k.ret(k.b(False)))),
                p("active", k.if_(e.fld(v("pa"), "done"), k.ret(k.b(False)))),
            ),
            U("invalidate"),
            e.let("finished", k.b(False)),
            with_active(
                e.let("img", k.mut(e.fld(v("pa"), "img"), "img")),
                e.let("job", k.mut(e.fld(v("pa"), "job"), "job")),
                e.seq(
                    k.loop(
                        "slice",
                        e.let("did", B("br_step", v("job"), v("img"), e.n(SLICE_DABS))),
                        k.set(rs("done"), k.add(rs("done"), v("did"))),
                        k.if_(
                            k.lt(v("did"), e.n(SLICE_DABS)),
                            setv("finished", k.b(True)),
                            k.brk("slice"),
                        ),
                        k.if_(
                            k.ge(k.sub(U("now"), v("now")), e.n(SLICE_MS)),
                            k.brk("slice"),
                        ),
                    ),
                ),
            ),
            # the uploads share the frame's budget; what is left stays dirty for the next frame
            k.if_(
                k.not_(k.call("rs_upload", v("rs"), v("cv"), k.add(v("now"), e.n(SLICE_MS)))),
                U("invalidate"),
            ),
            e.let("png", k.mut(rs("png"), "bytes")),
            k.if_(
                k.not_(v("finished")),
                # the percentage's digits (text-llvm.atz; `status` builds its text in the state's `buf`)
                e.let("pb", k.call("bytes_new", e.tup())),
                e.let(
                    "pct",
                    TX(
                        "int_text",
                        k.mut(v("pb"), "bytes"),
                        k.div(
                            k.mul(rs("done"), e.n(100)),
                            k.if_else(k.gt(rs("total"), e.n(0)), e.mb.as_(rs("total"), k.lo("t_i32")), k.i32(1)),
                        ),
                    ),
                ),
                status("s_painting", ("str", v("pct")), "s_percent"),
                k.ret(k.b(False)),
            ),
            # done: the PNG
            k.m(v("png"), "clear", e.tup()),
            with_active(
                e.let("img", k.ref(e.fld(v("pa"), "img"), "img")),
                e.let("color", CO("rc_model", rs("model"))),
                e.let(
                    "pw",
                    P(
                        "png_begin",
                        v("png"),
                        e.fld(v("img"), "w"),
                        e.fld(v("img"), "h"),
                        rs("dpi"),
                    ),
                ),
                e.let("rowbuf", k.call("bytes_new", e.tup())),
                k.for_(
                    "y",
                    0,
                    e.fld(v("img"), "h"),
                    "rows",
                    T("rt_rgb8_row", v("img"), v("color"), v("y"), v("rowbuf")),
                    P("png_row", v("pw"), v("png"), k.bytes_str(v("rowbuf"))),
                ),
                P("png_end", k.m(v("pw"), "move", e.tup()), v("png")),
                k.set(e.fld(v("pa"), "done"), k.b(True)),
            ),
            status("s_ready"),
            e.ret(k.b(True)),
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
            e.seq(
                e.let("c", k.call("bytes_new", e.tup())),
                k.m(v("c"), "extend", k.bytes_str(rs(field))),
                e.ret(k.m(v("c"), "move", e.tup())),
            ),
        )
    k.dep(
        x,
        "rs_written",
        ["rs", "ok"],
        ["rs_mut", "t_bool"],
        "t_void",
        e.seq(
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
        e.match_of(
            rs("painting"),
            "pa",
            None,
            p("idle", e.seq()),
            p("waiting", e.seq()),
            p(
                "active",
                e.seq(
                    e.let("img", k.ref(e.fld(v("pa"), "img"), "img")),
                    e.let("n", T("rt_tiles", v("img"))),
                    e.let("texs", k.ref(rs("texs"), "texs")),
                    e.let("view", C("cv_view", v("cv"))),
                    # nothing to draw until the textures are made; tiles outside the view are skipped
                    k.if_(
                        k.ge(e.fld(v("texs"), "len"), v("n")),
                        k.for_(
                            "i",
                            0,
                            v("n"),
                            "tiles",
                            e.let("r", T("rt_tile_rect", v("img"), v("i"))),
                            k.if_(
                                k.or_(
                                    k.or_(
                                        k.lt(e.fld(v("r"), "x1"), e.fld(v("view"), "x0")),
                                        k.gt(e.fld(v("r"), "x0"), e.fld(v("view"), "x1")),
                                    ),
                                    k.or_(
                                        k.lt(e.fld(v("r"), "y1"), e.fld(v("view"), "y0")),
                                        k.gt(e.fld(v("r"), "y0"), e.fld(v("view"), "y1")),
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
                                    *[e.fld(v("r"), f) for f in editor_types.RECT_FIELDS],
                                    v("alpha"),
                                ),
                                e.match_of(
                                    rs("paper"),
                                    "paper",
                                    None,
                                    p(
                                        "some",
                                        C(
                                            "cv_image",
                                            v("cv"),
                                            v("paper"),
                                            *[e.fld(v("r"), f) for f in editor_types.RECT_FIELDS],
                                            v("alpha"),
                                        ),
                                    ),
                                    p("none", e.seq()),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    k.finish(x)
    return library(e, x, TYPE_EXPORTS, EXPORTS)
