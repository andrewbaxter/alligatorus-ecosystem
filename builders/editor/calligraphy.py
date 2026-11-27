"""calligraphy.atz: an editor for brush calligraphy, assembled from the editor components.

A drawing area (editor_canvas.atz) and a list of four layers (editor_layers.atz), each with its controls:

1. Strokes (editor_record.atz): pen strokes with everything the pointer reports.
2. Smoothing (editor_smooth.atz): each stroke smoothed into a spline with three channels: the speed, the pressure
   and the tilt.
3. Splines (editor_spline.atz): the splines edited; an edit is undone when the stroke's smoothing changes.
4. Brush (editor_raster.atz): the splines painted with a bristle brush in inks mixing like pigments, the speed drying
   the brush, the pressure spreading it and the tilt leaning it; the image is written to a PNG.

The pointer on the drawing area goes to the selected layer (the middle and right buttons pan, the wheel zooms). The
document is `calligraphy.json` next to this module. The app record owns the listeners (dropped first), the layers,
the layer list, the clear button and the canvas."""

from .app import App
from ..source_builder import entry
from . import (
    editor_canvas,
    editor_layers,
    editor_raster,
    editor_record,
    editor_smooth,
    editor_spline,
    vector_spline,
)

# The editor's file requests (the protocol's `request` tag): the raster's PNG write.
FILE_REQUESTS = [("png", 1)]
# The layers' ids (editor_layers.atz: not 0), in list order.
LAYER_STROKES, LAYER_SMOOTHING, LAYER_SPLINES, LAYER_BRUSH = 1, 2, 3, 4
LAYERS = [
    (LAYER_STROKES, "name_strokes"),
    (LAYER_SMOOTHING, "name_smoothing"),
    (LAYER_SPLINES, "name_splines"),
    (LAYER_BRUSH, "name_brush"),
]
# The splines' channels: (kind: editor_spline.atz's `channel_kind`, slot, scale mm per unit, name, the selector
# smoothing reads: editor_smooth.atz's `channel_selector`, the speed or a recorded field).
CHANNELS = [
    ("radius", 0, 0.01, "Speed (mm/s)", "speed"),
    ("radius", 1, 4.0, "Pressure", "pressure"),
    ("point", 2, 0.1, "Tilt (degrees)", "tilt_x"),
]
TILT_Y_SELECTOR = "tilt_y"
# The channels' slots, as the brush reads them (the tilt's y is the 2D channel's second slot).
SLOT_SPEED, SLOT_PRESSURE, SLOT_TILT = (channel[1] for channel in CHANNELS)

TEXTS = {
    "text_div": "div",
    "class_app": "ed_app",
    "class_side": "ed_side",
    "text_tabindex": "tabindex",
    "text_zero": "0",
    "key_layers": "layers",
    "key_strokes": "strokes",
    "key_smoothing": "smoothing",
    "key_smoothing_layer": "smoothing_layer",
    "key_splines": "splines",
    "key_brush": "brush",
    "name_strokes": "Strokes",
    "name_smoothing": "Smoothing",
    "name_splines": "Splines",
    "name_brush": "Brush",
    "text_clear": "Remove all strokes",
    **{"channel_name%d" % i: channel[3] for i, channel in enumerate(CHANNELS)},
}


def module(builder):
    app = App(
        builder,
        "calligraphy.json",
        "3",
        [
            ("canvas", editor_canvas.FILE),
            ("layers", editor_layers.FILE),
            ("recorder", editor_record.FILE),
            ("smooth", editor_smooth.FILE),
            ("edit", editor_spline.FILE),
            ("raster", editor_raster.FILE),
            ("spline", vector_spline.FILE),
        ],
        # Dropped in order: the key listener, then the layers (each borrowing the store, dropped last), the list,
        # the button, the canvas and the app's element.
        [
            ("key_listener", "listener_type"),
            ("raster_component", "raster.raster_component_type"),
            ("spline_editor_component", "edit.spline_editor_component_type"),
            ("smooth_component", "smooth.smooth_component_type"),
            ("recorder", "recorder.recorder_type"),
            ("layers_component", "layers.layers_component_type"),
            ("clear_button", "button_type"),
            ("canvas_component", "canvas.canvas_component_type"),
            ("app_element", "element_type"),
        ],
        "Calligraphy",
    )
    kit = app.kit
    use = builder.use
    f64 = kit.f64
    for name, text in TEXTS.items():
        app.text(name, text)
    app.requests(FILE_REQUESTS)

    def library_call(name):
        return lambda function, *arguments: kit.library_call(name, function, *arguments)

    def library_constant(library, name, variant):
        """The enumeration constant `variant` of `name`, exported by the library `library`."""
        return builder.call(builder.lower(builder.field(builder.use(library), name + "_" + variant)), builder.tuple())

    canvas_call, layers_call, recorder_call, smooth_call, spline_editor_call, raster_call = (
        library_call(binding_name) for binding_name in ["canvas", "layers", "recorder", "smooth", "edit", "raster"]
    )

    def field(name):
        return app.field(name)

    # The components' functions over the app's records.
    def canvas_state():
        """The canvas's state (what the canvas operations take; the app owns the component)."""
        return builder.module_builder.as_(
            builder.field(field("canvas_component"), "state"), builder.lower(app._type("canvas.canvas_shared_ref"))
        )

    def canvas_operation(function, *arguments):
        return canvas_call(function, canvas_state(), *arguments)

    def layers_operation(function, *arguments):
        return layers_call(function, field("layers_component"), *arguments)

    def recorder_operation(function, *arguments):
        return recorder_call(function, field("recorder"), *arguments)

    def component_state(name, library):
        """A component's state as a borrow of its owner (what its operations take, each holding the state's guard
        for the call; the app owns the component)."""
        return builder.module_builder.as_(
            builder.field(field(name), "state"), builder.lower(app._type(library + "_shared_ref"))
        )

    def smooth_state():
        return component_state("smooth_component", "smooth.smooth")

    def spline_editor_state():
        return component_state("spline_editor_component", "edit.spline_editor")

    def raster_state():
        return component_state("raster_component", "raster.raster")

    def smooth_operation(function, *arguments):
        return smooth_call(function, smooth_state(), *arguments)

    def spline_editor_operation(function, *arguments):
        return spline_editor_call(function, spline_editor_state(), *arguments)

    def raster_operation(function, *arguments):
        return raster_call(function, raster_state(), *arguments)

    app.function(
        "refresh",
        builder.sequence(
            layers_operation("layers_sync"),
            recorder_operation("recorder_sync"),
            smooth_operation("smooth_sync", field("recorder")),
            spline_editor_operation("spline_editor_sync", smooth_state()),
            raster_operation("raster_sync"),
        ),
    )
    refresh = app.function_call("refresh")
    # a change of the document by the editor: an undo level, then everything follows it
    app.function("changed", builder.sequence(app.commit(), app.function_call("refresh")))

    def changed():
        return app.function_call("changed")

    def is_selected(layer):
        """Whether `layer` is the selected layer."""
        return builder.match_of(
            layers_operation("layers_selected"),
            "__selected",
            None,
            entry("some", kit.equal(use("__selected"), builder.number(layer))),
            entry("none", kit.boolean(False)),
        )

    # the canvas's child: pointer events in the area the canvas did not take, to the selected layer's tool
    pointer = builder.sequence(
        kit.if_(
            is_selected(LAYER_STROKES),
            builder.match_of(
                recorder_operation("recorder_pointer", use("pointer")),
                "_",
                None,
                entry("some", changed()),
                entry("none", builder.sequence()),
            ),
        ),
        kit.if_(
            is_selected(LAYER_SPLINES),
            kit.if_(
                spline_editor_operation("spline_editor_pointer", smooth_state(), canvas_state(), use("pointer")),
                changed(),
            ),
        ),
    )

    app.implement(
        "tool",
        "canvas.canvas_child_type",
        [
            (["down", "move", "up"], "pointer", "pointer_type", pointer),
            (
                ["dblclick"],
                "pointer",
                "pointer_type",
                kit.if_(
                    is_selected(LAYER_SPLINES),
                    kit.if_(
                        spline_editor_operation("spline_editor_insert", smooth_state(), canvas_state(), use("pointer")),
                        changed(),
                    ),
                ),
            ),
        ],
    )
    start = builder.sequence(
        builder.let(
            "app_element", app.ui_call("element", use("root"), app.string("text_div"), app.string("class_app"))
        ),
        app.ui_call("attribute", use("app_element"), app.string("text_tabindex"), app.string("text_zero")),
        builder.let(
            "canvas_component",
            canvas_call(
                "canvas_new",
                use("app_element"),
                app.handler("on_fit"),
                app.child("tool"),
                editor_canvas.default_options(builder, kit, builder.lower(app._type("canvas.canvas_options_type"))),
            ),
        ),
        builder.let(
            "side", app.ui_call("element", use("app_element"), app.string("text_div"), app.string("class_side"))
        ),
        builder.let(
            "layers_component",
            layers_call("layers_new", use("store"), app.string("key_layers"), use("side"), app.handler("on_change")),
        ),
        *[
            layers_call("layers_add", use("layers_component"), builder.number(layer_id), app.string(binding_name))
            for layer_id, binding_name in LAYERS
        ],
        builder.let("recorder", recorder_call("recorder_new", use("store"), app.string("key_strokes"))),
        builder.let(
            "strokes_properties",
            layers_call("layers_properties", use("layers_component"), builder.number(LAYER_STROKES)),
        ),
        builder.let(
            "clear_button",
            app.ui_call("button", use("strokes_properties"), app.string("text_clear"), app.handler("on_clear")),
        ),
        *[
            builder.let(name, layers_call("layers_properties", use("layers_component"), builder.number(layer)))
            for name, layer in [
                ("smoothing_properties", LAYER_SMOOTHING),
                ("splines_properties", LAYER_SPLINES),
                ("brush_properties", LAYER_BRUSH),
            ]
        ],
        # smoothing: the channels' recorded columns (the tilt's second slot from tilt_y)
        builder.let("channel_selectors", kit.library_call("smooth", "channel_selectors_new")),
        *[
            kit.call_method(use("channel_selectors"), "push", library_constant("smooth", "channel_selector", selector))
            for selector in [channel[4] for channel in CHANNELS] + [TILT_Y_SELECTOR]
        ],
        builder.let(
            "smooth_component",
            smooth_call(
                "smooth_new",
                use("store"),
                app.string("key_smoothing"),
                app.string("key_smoothing_layer"),
                kit.call_method(use("channel_selectors"), "move", builder.tuple()),
                use("smoothing_properties"),
                app.handler("on_smooth"),
            ),
        ),
        builder.let("channel_descriptors", kit.library_call("edit", "channel_descriptors_new")),
        *[
            kit.call_method(
                use("channel_descriptors"),
                "push",
                spline_editor_call(
                    "spline_editor_channel_descriptor",
                    library_constant("edit", "channel_kind", kind),
                    builder.number(slot),
                    f64(scale),
                    app.string("channel_name%d" % i),
                ),
            )
            for i, (kind, slot, scale, _, _) in enumerate(CHANNELS)
        ],
        builder.let(
            "spline_editor_component",
            spline_editor_call(
                "spline_editor_new",
                use("store"),
                app.string("key_splines"),
                kit.call_method(use("channel_descriptors"), "move", builder.tuple()),
                use("splines_properties"),
                builder.module_builder.as_(
                    builder.field(use("smooth_component"), "state"),
                    builder.lower(app._type("smooth.smooth_shared_ref")),
                ),
                app.handler("on_change"),
            ),
        ),
        # the brush reads the pressure, speed and tilt slots
        builder.let(
            "raster_component",
            raster_call(
                "raster_new",
                use("store"),
                app.string("key_brush"),
                kit.call("option_usize_some", builder.number(SLOT_PRESSURE)),
                kit.call("option_usize_some", builder.number(SLOT_SPEED)),
                kit.call("option_usize_some", builder.number(SLOT_TILT)),
                kit.call("option_usize_some", builder.number(SLOT_TILT + 1)),
                use("brush_properties"),
                app.handler("on_change"),
            ),
        ),
        builder.let(
            "key_listener",
            app.ui_call("listen_keydown", use("app_element"), app.handler("on_key")),
        ),
    )
    fields = {
        name: kit.call_method(use(name), "move", builder.tuple())
        for name in [
            "key_listener",
            "raster_component",
            "spline_editor_component",
            "smooth_component",
            "recorder",
            "layers_component",
            "clear_button",
            "canvas_component",
            "app_element",
        ]
    }

    app.event(
        "on_key",
        kit.if_(
            is_selected(LAYER_SPLINES),
            kit.if_(
                spline_editor_operation("spline_editor_key", smooth_state(), use("event")),
                app.ui_call("stop", use("event")),
                changed(),
            ),
        ),
        "key_callable_type",
    )
    # fit: the splines' extent
    app.event("on_fit", canvas_operation("canvas_fit", spline_editor_operation("spline_editor_extent")))
    # a layer's visibility or opacity changed (the list wrote it), the splines were edited or the brush changed: an
    # undo level
    app.event("on_change", changed())
    # removing strokes or changing a smoothing amount drops what depended on it, in the same change
    app.function(
        "stale",
        builder.sequence(
            recorder_operation("recorder_sync"),
            smooth_operation("smooth_stale", field("recorder")),
            smooth_operation("smooth_sync", field("recorder")),
            spline_editor_operation("spline_editor_stale", smooth_state()),
        ),
    )
    app.event("on_clear", builder.sequence(recorder_operation("recorder_clear"), app.function_call("stale"), changed()))
    app.event("on_smooth", builder.sequence(app.function_call("stale"), changed()))

    def visible(layer):
        return layers_operation("layers_visible", builder.number(layer))

    def opacity(layer):
        return layers_operation("layers_opacity", builder.number(layer))

    app.frame(
        builder.sequence(
            canvas_operation("canvas_begin"),
            kit.if_(visible(LAYER_BRUSH), raster_operation("raster_draw", canvas_state(), opacity(LAYER_BRUSH))),
            kit.if_(
                visible(LAYER_STROKES), recorder_operation("recorder_draw", canvas_state(), opacity(LAYER_STROKES))
            ),
            kit.if_(
                visible(LAYER_SMOOTHING), smooth_operation("smooth_draw", canvas_state(), opacity(LAYER_SMOOTHING))
            ),
            kit.if_(
                visible(LAYER_SPLINES),
                spline_editor_operation("spline_editor_draw", canvas_state(), opacity(LAYER_SPLINES)),
            ),
            kit.if_(
                raster_operation("raster_frame", spline_editor_state(), canvas_state()),
                builder.let("path", raster_operation("raster_path")),
                builder.let("png", raster_operation("raster_png")),
                kit.call(
                    "fs_write",
                    app.file_request_tag("png"),
                    *kit.string_arguments(kit.bytes_string(use("path"))),
                    *kit.string_arguments(kit.bytes_string(use("png"))),
                ),
            ),
        )
    )
    written = builder.match_of(
        use("status"), "_", None, entry("ok", kit.boolean(True)), entry("failed", kit.boolean(False))
    )
    file_reply = builder.match_of(use("request"), "_", None, entry("png", raster_operation("raster_written", written)))
    return app.finish(start, fields, refresh, file_reply, builder.sequence())
