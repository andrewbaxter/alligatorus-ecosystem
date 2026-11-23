"""calligraphy.atz: an editor for brush calligraphy, assembled from the editor components.

A drawing area (editor-canvas.atz) and a list of four layers (editor-layers.atz), each with its controls:

1. Strokes (editor-record.atz): pen strokes with everything the pointer reports.
2. Smoothing (editor-smooth.atz): each stroke smoothed into a spline with three channels: the speed, the pressure
   and the tilt.
3. Splines (editor-spline.atz): the splines edited; an edit is undone when the stroke's smoothing changes.
4. Brush (editor-raster.atz): the splines painted with a bristle brush in inks mixing like pigments, the speed drying
   the brush, the pressure spreading it and the tilt leaning it; the image is written to a PNG.

The pointer on the drawing area goes to the selected layer (the middle and right buttons pan, the wheel zooms). The
document is `calligraphy.json` next to this module. The app record owns the listeners (dropped first), the layers,
the layer list, the clear button and the canvas."""

from .app import App
from ..eco_mb import entry
from . import (
    editor_canvas,
    editor_layers,
    editor_raster,
    editor_record,
    editor_smooth,
    editor_spline,
    vector_spline,
)

# The editor's file requests (the protocol's `req` tag): the raster's PNG write.
FS_REQS = [("png", 1)]
# The layers' ids (editor-layers.atz: not 0), in list order.
LAYER_STROKES, LAYER_SMOOTHING, LAYER_SPLINES, LAYER_BRUSH = 1, 2, 3, 4
LAYERS = [
    (LAYER_STROKES, "n_strokes"),
    (LAYER_SMOOTHING, "n_smoothing"),
    (LAYER_SPLINES, "n_splines"),
    (LAYER_BRUSH, "n_brush"),
]
# The splines' channels: (kind: editor-spline.atz's `chk`, slot, scale mm per unit, name, the selector smoothing
# reads: editor-smooth.atz's `ssel`, the speed or a recorded field).
CHANNELS = [
    ("radius", 0, 0.01, "Speed (mm/s)", "speed"),
    ("radius", 1, 4.0, "Pressure", "pressure"),
    ("point", 2, 0.1, "Tilt (degrees)", "tilt_x"),
]
TILT_Y_SELECTOR = "tilt_y"
# The channels' slots, as the brush reads them (the tilt's y is the 2D channel's second slot).
SLOT_SPEED, SLOT_PRESSURE, SLOT_TILT = (ch[1] for ch in CHANNELS)

TEXTS = {
    "s_div": "div",
    "s_app": "ed_app",
    "s_side": "ed_side",
    "s_tabindex": "tabindex",
    "s_zero": "0",
    "k_layers": "layers",
    "k_strokes": "strokes",
    "k_smoothing": "smoothing",
    "k_smoothing_layer": "smoothing_layer",
    "k_splines": "splines",
    "k_brush": "brush",
    "n_strokes": "Strokes",
    "n_smoothing": "Smoothing",
    "n_splines": "Splines",
    "n_brush": "Brush",
    "t_clear": "Remove all strokes",
    **{"c_name%d" % i: ch[3] for i, ch in enumerate(CHANNELS)},
}


def module(builder):
    app = App(
        builder,
        "calligraphy.json",
        "3",
        [
            ("canvas", editor_canvas.FILE),
            ("layers", editor_layers.FILE),
            ("rec", editor_record.FILE),
            ("smooth", editor_smooth.FILE),
            ("edit", editor_spline.FILE),
            ("raster", editor_raster.FILE),
            ("spline", vector_spline.FILE),
        ],
        # Dropped in order: the key listener, then the layers (each borrowing the store, dropped last), the list,
        # the button, the canvas and the app's element.
        [
            ("l_key", "listener_t"),
            ("rs", "raster.rsc_t"),
            ("ed", "edit.edc_t"),
            ("sm", "smooth.smc_t"),
            ("rec", "rec.rc_t"),
            ("ll", "layers.llc_t"),
            ("b_clear", "button_t"),
            ("cv", "canvas.cvc_t"),
            ("app_el", "el_t"),
        ],
    )
    k = app.k
    v = builder.use
    f = k.f64
    for name, text in TEXTS.items():
        app.text(name, text)
    app.requests(FS_REQS)

    def lib(name):
        return lambda fn, *args: k.lib(name, fn, *args)

    def lib_constant(lib_, name, variant):
        """The enumeration constant `variant` of `name`, exported by the library `lib_`."""
        return builder.call(builder.lower(builder.field(builder.use(lib_), name + "_" + variant)), builder.tuple())

    CV0, LL0, REC0, SM0, ED0, RS0 = (lib(n) for n in ["canvas", "layers", "rec", "smooth", "edit", "raster"])

    def g(name):
        return app.g(name)

    # The components' functions over the app's records.
    def cvs():
        """The canvas's state (what the canvas operations take; the app owns the component)."""
        return builder.module_builder.as_(builder.field(g("cv"), "state"), builder.lower(app._type("canvas.cv_sref")))

    def CV(fn, *args):
        return CV0(fn, cvs(), *args)

    def LL(fn, *args):
        return LL0(fn, g("ll"), *args)

    def REC(fn, *args):
        return REC0(fn, g("rec"), *args)

    def state(name, lib_):
        """A component's state as a borrow of its owner (what its operations take, each holding the state's guard
        for the call; the app owns the component)."""
        return builder.module_builder.as_(builder.field(g(name), "state"), builder.lower(app._type(lib_ + "_sref")))

    def sms():
        return state("sm", "smooth.sm")

    def eds():
        return state("ed", "edit.ed")

    def rss():
        return state("rs", "raster.rs")

    def SM(fn, *args):
        return SM0(fn, sms(), *args)

    def ED(fn, *args):
        return ED0(fn, eds(), *args)

    def RS(fn, *args):
        return RS0(fn, rss(), *args)

    refresh = builder.sequence(
        LL("ll_sync"),
        REC("rec_sync"),
        SM("sm_sync", g("rec")),
        ED("ed_sync", sms()),
        RS("rs_sync"),
    )

    def changed():
        """A change of the document by the editor: an undo level, then everything follows it."""
        return builder.sequence(app.commit(), refresh)

    def sel_is(layer):
        """Whether `layer` is the selected layer."""
        return builder.match_of(
            LL("ll_selected"),
            "__s",
            None,
            entry("some", k.eq(v("__s"), builder.number(layer))),
            entry("none", k.b(False)),
        )

    # the canvas's child: pointer events in the area the canvas did not take, to the selected layer's tool
    pointer = builder.sequence(
        k.if_(
            sel_is(LAYER_STROKES),
            builder.match_of(
                REC("rec_pointer", v("ptr")),
                "_",
                None,
                entry("some", changed()),
                entry("none", builder.sequence()),
            ),
        ),
        k.if_(
            sel_is(LAYER_SPLINES),
            k.if_(ED("ed_pointer", sms(), cvs(), v("ptr")), changed()),
        ),
    )

    app.implement(
        "tool",
        "canvas.cv_child_t",
        [
            *[(kind, "ptr", "pointer_t", pointer) for kind in ["down", "move", "up"]],
            (
                "dblclick",
                "ptr",
                "pointer_t",
                k.if_(
                    sel_is(LAYER_SPLINES),
                    k.if_(ED("ed_insert", sms(), cvs(), v("ptr")), changed()),
                ),
            ),
        ],
    )
    start = builder.sequence(
        builder.let("app_el", app.ui("el", v("root"), app.s("s_div"), app.s("s_app"))),
        app.ui("attr", v("app_el"), app.s("s_tabindex"), app.s("s_zero")),
        builder.let(
            "cv",
            CV0(
                "cv_new",
                v("app_el"),
                app.handler("on_fit"),
                app.child("tool"),
                editor_canvas.default_opts(builder, k, builder.lower(app._type("canvas.cv_opts_t"))),
            ),
        ),
        builder.let("side", app.ui("el", v("app_el"), app.s("s_div"), app.s("s_side"))),
        builder.let(
            "ll",
            LL0("ll_new", v("st"), app.s("k_layers"), v("side"), app.handler("on_layer")),
        ),
        *[LL0("ll_add", v("ll"), builder.number(id_), app.s(n)) for id_, n in LAYERS],
        builder.let("rec", REC0("rec_new", v("st"), app.s("k_strokes"))),
        builder.let("props_strokes", LL0("ll_props", v("ll"), builder.number(LAYER_STROKES))),
        builder.let(
            "b_clear",
            app.ui("button", v("props_strokes"), app.s("t_clear"), app.handler("on_clear")),
        ),
        *[
            builder.let(name, LL0("ll_props", v("ll"), builder.number(layer)))
            for name, layer in [
                ("props_smoothing", LAYER_SMOOTHING),
                ("props_splines", LAYER_SPLINES),
                ("props_brush", LAYER_BRUSH),
            ]
        ],
        # smoothing: the channels' recorded columns (the tilt's second slot from tilt_y)
        builder.let("map", k.lib("smooth", "ssels_new")),
        *[
            k.m(v("map"), "push", lib_constant("smooth", "ssel", sel))
            for sel in [ch[4] for ch in CHANNELS] + [TILT_Y_SELECTOR]
        ],
        builder.let(
            "sm",
            SM0(
                "sm_new",
                v("st"),
                app.s("k_smoothing"),
                app.s("k_smoothing_layer"),
                k.m(v("map"), "move", builder.tuple()),
                v("props_smoothing"),
                app.handler("on_smooth"),
            ),
        ),
        builder.let("chans", k.lib("edit", "chds_new")),
        *[
            k.m(
                v("chans"),
                "push",
                ED0(
                    "ed_chd",
                    lib_constant("edit", "chk", kind),
                    builder.number(slot),
                    f(scale),
                    app.s("c_name%d" % i),
                ),
            )
            for i, (kind, slot, scale, _, _) in enumerate(CHANNELS)
        ],
        builder.let(
            "ed",
            ED0(
                "ed_new",
                v("st"),
                app.s("k_splines"),
                k.m(v("chans"), "move", builder.tuple()),
                v("props_splines"),
                builder.module_builder.as_(builder.field(v("sm"), "state"), builder.lower(app._type("smooth.sm_sref"))),
                app.handler("on_edit"),
            ),
        ),
        # the brush reads the pressure, speed and tilt slots
        builder.let(
            "rs",
            RS0(
                "rs_new",
                v("st"),
                app.s("k_brush"),
                k.call("opt_usize_some", builder.number(SLOT_PRESSURE)),
                k.call("opt_usize_some", builder.number(SLOT_SPEED)),
                k.call("opt_usize_some", builder.number(SLOT_TILT)),
                k.call("opt_usize_some", builder.number(SLOT_TILT + 1)),
                v("props_brush"),
                app.handler("on_raster"),
            ),
        ),
        builder.let(
            "l_key",
            app.ui("listen_keydown", v("app_el"), app.handler("on_key")),
        ),
    )
    fields = {
        name: k.m(v(name), "move", builder.tuple())
        for name in ["l_key", "rs", "ed", "sm", "rec", "ll", "b_clear", "cv", "app_el"]
    }

    app.event(
        "on_key",
        k.if_(
            sel_is(LAYER_SPLINES),
            k.if_(ED("ed_key", sms(), v("ev")), app.ui("stop", v("ev")), changed()),
        ),
        "key_cb_t",
    )
    # fit: the splines' extent
    app.event("on_fit", CV("cv_fit", ED("ed_extent")))
    # a layer's visibility or opacity changed (the list wrote it): an undo level
    app.event("on_layer", changed())
    # removing strokes or changing a smoothing amount drops what depended on it, in the same change
    stale = builder.sequence(
        REC("rec_sync"),
        SM("sm_stale", g("rec")),
        SM("sm_sync", g("rec")),
        ED("ed_stale", sms()),
    )
    app.event("on_clear", builder.sequence(REC("rec_clear"), stale, changed()))
    app.event("on_smooth", builder.sequence(stale, changed()))
    app.event("on_edit", changed())
    app.event("on_raster", changed())

    def visible(layer):
        return LL("ll_visible", builder.number(layer))

    def opacity(layer):
        return LL("ll_opacity", builder.number(layer))

    app.frame(
        builder.sequence(
            CV("cv_begin"),
            k.if_(visible(LAYER_BRUSH), RS("rs_draw", cvs(), opacity(LAYER_BRUSH))),
            k.if_(visible(LAYER_STROKES), REC("rec_draw", cvs(), opacity(LAYER_STROKES))),
            k.if_(visible(LAYER_SMOOTHING), SM("sm_draw", cvs(), opacity(LAYER_SMOOTHING))),
            k.if_(visible(LAYER_SPLINES), ED("ed_draw", cvs(), opacity(LAYER_SPLINES))),
            k.if_(
                RS("rs_frame", eds(), cvs()),
                builder.let("path", RS("rs_path")),
                builder.let("png", RS("rs_png")),
                k.call(
                    "fs_write",
                    app.fs_req_tag("png"),
                    *k.sargs(k.bytes_str(v("path"))),
                    *k.sargs(k.bytes_str(v("png"))),
                ),
            ),
        )
    )
    written = builder.match_of(v("status"), "_", None, entry("ok", k.b(True)), entry("failed", k.b(False)))
    fs = builder.match_of(v("req"), "_", None, entry("png", RS("rs_written", written)))
    return app.finish(start, fields, refresh, fs, builder.sequence())
