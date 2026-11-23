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
FILE_REQUESTS = [("png", 1)]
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
SLOT_SPEED, SLOT_PRESSURE, SLOT_TILT = (channel[1] for channel in CHANNELS)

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
    **{"c_name%d" % i: channel[3] for i, channel in enumerate(CHANNELS)},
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
    kit = app.kit
    use = builder.use
    f64 = kit.f64
    for name, text in TEXTS.items():
        app.text(name, text)
    app.requests(FILE_REQUESTS)

    def library_call(name):
        return lambda function, *arguments: kit.lib(name, function, *arguments)

    def library_constant(library, name, variant):
        """The enumeration constant `variant` of `name`, exported by the library `lib_`."""
        return builder.call(builder.lower(builder.field(builder.use(library), name + "_" + variant)), builder.tuple())

    canvas_call, layers_call, recorder_call, smooth_call, spline_editor_call, raster_call = (
        library_call(binding_name) for binding_name in ["canvas", "layers", "rec", "smooth", "edit", "raster"]
    )

    def field(name):
        return app.field(name)

    # The components' functions over the app's records.
    def canvas_state():
        """The canvas's state (what the canvas operations take; the app owns the component)."""
        return builder.module_builder.as_(
            builder.field(field("cv"), "state"), builder.lower(app._type("canvas.cv_sref"))
        )

    def canvas_operation(function, *arguments):
        return canvas_call(function, canvas_state(), *arguments)

    def layers_operation(function, *arguments):
        return layers_call(function, field("ll"), *arguments)

    def recorder_operation(function, *arguments):
        return recorder_call(function, field("rec"), *arguments)

    def component_state(name, library):
        """A component's state as a borrow of its owner (what its operations take, each holding the state's guard
        for the call; the app owns the component)."""
        return builder.module_builder.as_(
            builder.field(field(name), "state"), builder.lower(app._type(library + "_sref"))
        )

    def smooth_state():
        return component_state("sm", "smooth.sm")

    def spline_editor_state():
        return component_state("ed", "edit.ed")

    def raster_state():
        return component_state("rs", "raster.rs")

    def smooth_operation(function, *arguments):
        return smooth_call(function, smooth_state(), *arguments)

    def spline_editor_operation(function, *arguments):
        return spline_editor_call(function, spline_editor_state(), *arguments)

    def raster_operation(function, *arguments):
        return raster_call(function, raster_state(), *arguments)

    refresh = builder.sequence(
        layers_operation("ll_sync"),
        recorder_operation("rec_sync"),
        smooth_operation("sm_sync", field("rec")),
        spline_editor_operation("ed_sync", smooth_state()),
        raster_operation("rs_sync"),
    )

    def changed():
        """A change of the document by the editor: an undo level, then everything follows it."""
        return builder.sequence(app.commit(), refresh)

    def is_selected(layer):
        """Whether `layer` is the selected layer."""
        return builder.match_of(
            layers_operation("ll_selected"),
            "__s",
            None,
            entry("some", kit.eq(use("__s"), builder.number(layer))),
            entry("none", kit.b(False)),
        )

    # the canvas's child: pointer events in the area the canvas did not take, to the selected layer's tool
    pointer = builder.sequence(
        kit.if_(
            is_selected(LAYER_STROKES),
            builder.match_of(
                recorder_operation("rec_pointer", use("ptr")),
                "_",
                None,
                entry("some", changed()),
                entry("none", builder.sequence()),
            ),
        ),
        kit.if_(
            is_selected(LAYER_SPLINES),
            kit.if_(spline_editor_operation("ed_pointer", smooth_state(), canvas_state(), use("ptr")), changed()),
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
                kit.if_(
                    is_selected(LAYER_SPLINES),
                    kit.if_(
                        spline_editor_operation("ed_insert", smooth_state(), canvas_state(), use("ptr")), changed()
                    ),
                ),
            ),
        ],
    )
    start = builder.sequence(
        builder.let("app_el", app.ui_call("el", use("root"), app.string("s_div"), app.string("s_app"))),
        app.ui_call("attr", use("app_el"), app.string("s_tabindex"), app.string("s_zero")),
        builder.let(
            "cv",
            canvas_call(
                "cv_new",
                use("app_el"),
                app.handler("on_fit"),
                app.child("tool"),
                editor_canvas.default_options(builder, kit, builder.lower(app._type("canvas.cv_opts_t"))),
            ),
        ),
        builder.let("side", app.ui_call("el", use("app_el"), app.string("s_div"), app.string("s_side"))),
        builder.let(
            "ll",
            layers_call("ll_new", use("st"), app.string("k_layers"), use("side"), app.handler("on_layer")),
        ),
        *[
            layers_call("ll_add", use("ll"), builder.number(layer_id), app.string(binding_name))
            for layer_id, binding_name in LAYERS
        ],
        builder.let("rec", recorder_call("rec_new", use("st"), app.string("k_strokes"))),
        builder.let("props_strokes", layers_call("ll_props", use("ll"), builder.number(LAYER_STROKES))),
        builder.let(
            "b_clear",
            app.ui_call("button", use("props_strokes"), app.string("t_clear"), app.handler("on_clear")),
        ),
        *[
            builder.let(name, layers_call("ll_props", use("ll"), builder.number(layer)))
            for name, layer in [
                ("props_smoothing", LAYER_SMOOTHING),
                ("props_splines", LAYER_SPLINES),
                ("props_brush", LAYER_BRUSH),
            ]
        ],
        # smoothing: the channels' recorded columns (the tilt's second slot from tilt_y)
        builder.let("map", kit.lib("smooth", "ssels_new")),
        *[
            kit.m(use("map"), "push", library_constant("smooth", "ssel", selector))
            for selector in [channel[4] for channel in CHANNELS] + [TILT_Y_SELECTOR]
        ],
        builder.let(
            "sm",
            smooth_call(
                "sm_new",
                use("st"),
                app.string("k_smoothing"),
                app.string("k_smoothing_layer"),
                kit.m(use("map"), "move", builder.tuple()),
                use("props_smoothing"),
                app.handler("on_smooth"),
            ),
        ),
        builder.let("chans", kit.lib("edit", "chds_new")),
        *[
            kit.m(
                use("chans"),
                "push",
                spline_editor_call(
                    "ed_chd",
                    library_constant("edit", "chk", kind),
                    builder.number(slot),
                    f64(scale),
                    app.string("c_name%d" % i),
                ),
            )
            for i, (kind, slot, scale, _, _) in enumerate(CHANNELS)
        ],
        builder.let(
            "ed",
            spline_editor_call(
                "ed_new",
                use("st"),
                app.string("k_splines"),
                kit.m(use("chans"), "move", builder.tuple()),
                use("props_splines"),
                builder.module_builder.as_(
                    builder.field(use("sm"), "state"), builder.lower(app._type("smooth.sm_sref"))
                ),
                app.handler("on_edit"),
            ),
        ),
        # the brush reads the pressure, speed and tilt slots
        builder.let(
            "rs",
            raster_call(
                "rs_new",
                use("st"),
                app.string("k_brush"),
                kit.call("opt_usize_some", builder.number(SLOT_PRESSURE)),
                kit.call("opt_usize_some", builder.number(SLOT_SPEED)),
                kit.call("opt_usize_some", builder.number(SLOT_TILT)),
                kit.call("opt_usize_some", builder.number(SLOT_TILT + 1)),
                use("props_brush"),
                app.handler("on_raster"),
            ),
        ),
        builder.let(
            "l_key",
            app.ui_call("listen_keydown", use("app_el"), app.handler("on_key")),
        ),
    )
    fields = {
        name: kit.m(use(name), "move", builder.tuple())
        for name in ["l_key", "rs", "ed", "sm", "rec", "ll", "b_clear", "cv", "app_el"]
    }

    app.event(
        "on_key",
        kit.if_(
            is_selected(LAYER_SPLINES),
            kit.if_(
                spline_editor_operation("ed_key", smooth_state(), use("ev")), app.ui_call("stop", use("ev")), changed()
            ),
        ),
        "key_cb_t",
    )
    # fit: the splines' extent
    app.event("on_fit", canvas_operation("cv_fit", spline_editor_operation("ed_extent")))
    # a layer's visibility or opacity changed (the list wrote it): an undo level
    app.event("on_layer", changed())
    # removing strokes or changing a smoothing amount drops what depended on it, in the same change
    stale = builder.sequence(
        recorder_operation("rec_sync"),
        smooth_operation("sm_stale", field("rec")),
        smooth_operation("sm_sync", field("rec")),
        spline_editor_operation("ed_stale", smooth_state()),
    )
    app.event("on_clear", builder.sequence(recorder_operation("rec_clear"), stale, changed()))
    app.event("on_smooth", builder.sequence(stale, changed()))
    app.event("on_edit", changed())
    app.event("on_raster", changed())

    def visible(layer):
        return layers_operation("ll_visible", builder.number(layer))

    def opacity(layer):
        return layers_operation("ll_opacity", builder.number(layer))

    app.frame(
        builder.sequence(
            canvas_operation("cv_begin"),
            kit.if_(visible(LAYER_BRUSH), raster_operation("rs_draw", canvas_state(), opacity(LAYER_BRUSH))),
            kit.if_(visible(LAYER_STROKES), recorder_operation("rec_draw", canvas_state(), opacity(LAYER_STROKES))),
            kit.if_(visible(LAYER_SMOOTHING), smooth_operation("sm_draw", canvas_state(), opacity(LAYER_SMOOTHING))),
            kit.if_(visible(LAYER_SPLINES), spline_editor_operation("ed_draw", canvas_state(), opacity(LAYER_SPLINES))),
            kit.if_(
                raster_operation("rs_frame", spline_editor_state(), canvas_state()),
                builder.let("path", raster_operation("rs_path")),
                builder.let("png", raster_operation("rs_png")),
                kit.call(
                    "fs_write",
                    app.file_request_tag("png"),
                    *kit.sargs(kit.bytes_str(use("path"))),
                    *kit.sargs(kit.bytes_str(use("png"))),
                ),
            ),
        )
    )
    written = builder.match_of(use("status"), "_", None, entry("ok", kit.b(True)), entry("failed", kit.b(False)))
    file_reply = builder.match_of(use("req"), "_", None, entry("png", raster_operation("rs_written", written)))
    return app.finish(start, fields, refresh, file_reply, builder.sequence())
