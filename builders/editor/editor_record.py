"""editor-record.atz: recording stylus strokes on an editor-canvas.atz area (llvm target; dependencies, typed with the
ecosystem's libraries).

A stroke is an entry of the document's section the recorder registers (id: the stroke's, in recording order):
`{"s": [[t, x, y, pressure, tilt_x, tilt_y, twist, tangential, altitude, azimuth, width, height], ...]}`, a sample
per pointer event (the coalesced ones included): `t` ms (the event's time), `x`, `y` world mm, then the pointer's
fields (pressure 0..1, tilts and twist in degrees, angles in radians, contact size in CSS pixels). In memory a
stroke is a record (`stroke_type`) of its `id`, its `stamp` and its `points`, a vec of `point` records
with one optional f64 field per sample field (`CHANNELS`, the names; `point_channel` is the enumeration of them, `t` as
`time`): none, and `null` in the document, where the device gave nothing (an absent angle, a mouse's pressure).

The recorder is an owned record (`recorder_type`): `recorder_new(store, key)` makes one on the store `store`
(borrowed: the store outlives it) with the section `key`, yielding the owned record (with its
strokes). `recorder_pointer(recorder, pointer)` takes a pointer event (`pointer`, editor-types' `pointer_type`; its
`kind` a `pointer_kind`): the primary button starts a stroke, moves add samples, and the release puts it in the document
and is its id (an option; the editor commits then). `recorder_sync(recorder)` follows the document;
`recorder_clear(recorder)` removes every stroke. Strokes, in id order (counts and positions `usize`s):
`recorder_count(recorder)`, `recorder_id(recorder, i)`, `recorder_stamp(recorder, i)` (changes whenever the stroke
does), `recorder_has(recorder, id)`; a stroke itself is borrowed through the recorder's `strokes` map
(`recorder.strokes.get(id)`, a `stroke_ref` over the place; every `recorder_*` takes the recorder as `recorder_ref` or
`recorder_mut`). `recorder_draw(recorder, canvas, alpha)` draws them, and the stroke being recorded;
`recorder_extent(recorder)` is the strokes' extent (editor-canvas.atz's `rectangle_option_type`).
`recorder_stroke_channel(stroke, channel, j)` is field `channel` (a `point_channel`) of sample `j` of the stroke
`stroke` (an `option_f64_type`).
"""

from ..source_builder import entry
from .component import white, constant, enum, imports, record, import_names, vec, with_entry
from .editor_json import expect, next_event, read_array, read_object, written
from . import (
    component,
    editor_canvas,
    editor_json,
    editor_state,
    editor_types,
    editor_ui,
)
from ..llvm.kit import Kit, library

FILE = "editor-record.atz"

CHANNELS = [
    "t",
    "x",
    "y",
    "pressure",
    "tilt_x",
    "tilt_y",
    "twist",
    "tangential",
    "altitude",
    "azimuth",
    "width",
    "height",
]
# The enumeration `point_channel` names the fields (`t` as `time`: `point_channel_type` is the type).
CHANNEL_VARIANTS = {channel: ("time" if channel == "t" else channel) for channel in CHANNELS}

CANVAS_TYPES = [
    "canvas_shared_ref",
    "rectangle_type",
    "rectangle_option_type",
    "rectangle_option_some",
    "rectangle_option_none",
]

TEXTS = {"key_samples": "s"}

TYPE_EXPORTS = ["recorder_type", "recorder_ref", "stroke_ref", "points_ref", "point_channel_type"] + [
    "point_channel_" + CHANNEL_VARIANTS[channel] for channel in CHANNELS
]
EXPORTS = [
    "recorder_new",
    "recorder_pointer",
    "recorder_sync",
    "recorder_clear",
    "recorder_count",
    "recorder_id",
    "recorder_stamp",
    "recorder_has",
    "recorder_stroke_channel",
    "recorder_extent",
    "recorder_draw",
]


def module(builder):
    kit = Kit(builder)
    statements = []
    kit.bind(statements)
    statements.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    imports(
        builder,
        statements,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("idmap", "idmap-llvm.atz"),
        ("types", editor_types.FILE),
        ("state", editor_state.FILE),
        ("ui", editor_ui.FILE),
        ("canvas", editor_canvas.FILE),
        ("webidl", "webidl-llvm.atz"),
        ("json", editor_json.FILE),
        ("enum", "enum-llvm.atz"),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    import_names(builder, statements, "canvas", CANVAS_TYPES)
    import_names(builder, statements, "state", ["store_type", "store_shared_ref", "section_type"])
    enum(builder, statements, "point_channel", [CHANNEL_VARIANTS[channel] for channel in CHANNELS])
    record(builder, statements, "point", [(channel, "option_f64_type") for channel in CHANNELS])
    vec(builder, statements, "points", "point_type")
    record(builder, statements, "stroke", [("id", "type_i32"), ("stamp", "type_i32"), ("points", "points_type")])
    vec(builder, statements, "strokes", "stroke_type", library="idmap")
    record(
        builder,
        statements,
        "recorder",
        [
            ("store", "store_type"),
            ("section", "section_type"),
            ("strokes", "strokes_type"),
            ("live", "stroke_type"),
            ("drawing", "type_bool"),
            ("stamp", "type_i32"),
        ],
    )
    for name, text in TEXTS.items():
        kit.text(statements, name, text)
    use = builder.use

    def json_call(function, *arguments):
        return kit.library_call("json", function, *arguments)

    def state_call(function, *arguments):
        return kit.library_call("state", function, *arguments)

    def types_call(function, *arguments):
        return kit.library_call("types", function, *arguments)

    def canvas_call(function, *arguments):
        return kit.library_call("canvas", function, *arguments)

    def recorder_field(name):
        return builder.field(use("recorder"), name)

    def text_string(name):
        return kit.string_constant(name)

    def to_f64(value):
        return builder.module_builder.as_(value, kit.lower_use("type_f64"))

    def new_stroke(id_):
        """A new stroke record (raw) with the id `id_` and no points."""
        return kit.call(
            "stroke_make",
            builder.record(
                entry("id", id_),
                entry("stamp", kit.i32(0)),
                entry("points", kit.call("points_new", builder.tuple())),
            ),
        )

    def points(stroke):
        """The points vec of the stroke `stroke` (a reference to the record)."""
        return builder.field(stroke, "points")

    def count(stroke):
        return builder.field(points(stroke), "len")

    def at(stroke, channel, j):
        """The place of the field `channel` of sample `j` of the stroke `stroke`."""
        return builder.field(kit.call_method(points(stroke), "at", j), channel)

    def clear_stroke(stroke):
        return kit.call_method(points(stroke), "clear", builder.tuple())

    def or_zero(option):
        """An optional sample field's value, 0 when absent."""
        return builder.match_of(option, "__value", None, entry("some", use("__value")), entry("none", kit.f64(0)))

    def with_stroke_of(id_, *body_):
        """A statement running `body_` with `stroke` a shared borrow of the stroke with the id `id_` (one the order
        lists is in the map: a missing one traps)."""
        return with_entry(builder, kit, recorder_field("strokes"), id_, "stroke", "ref", "stroke", *body_)

    def with_stroke(i, *body_):
        """`with_stroke_of` for the stroke at position `i`."""
        return with_stroke_of(kit.call_method(recorder_field("strokes"), "id_at", i), *body_)

    kit.dependency(
        statements,
        "recorder_new",
        ["store", "key"],
        ["store_shared_ref", "string_type"],
        "recorder_type",
        builder.sequence(
            builder.let("section", state_call("store_section", use("store"), use("key"))),
            builder.return_(
                kit.call(
                    "recorder_make",
                    builder.record(
                        # the component is an owner of the shared store
                        entry("store", state_call("store_share", use("store"))),
                        entry("section", use("section")),
                        entry("strokes", kit.call("strokes_new", builder.tuple())),
                        entry("live", new_stroke(kit.i32(0))),
                        entry("drawing", kit.boolean(False)),
                        entry("stamp", kit.i32(0)),
                    ),
                )
            ),
        ),
    )
    # One sample of the pointer event `pointer` appended to the live stroke.
    kit.dependency(
        statements,
        "recorder_sample",
        ["recorder", "pointer"],
        ["recorder_mut", "pointer_type"],
        "type_void",
        builder.sequence(
            builder.let("live", kit.mut(recorder_field("live"), "stroke")),
            kit.call_method(
                points(use("live")),
                "push",
                kit.call(
                    "point_make",
                    builder.record(
                        *[
                            entry(
                                channel,
                                (
                                    kit.call(
                                        "option_f64_some", builder.field(use("pointer"), CHANNEL_VARIANTS[channel])
                                    )
                                    if channel in ("t", "x", "y")
                                    else builder.field(use("pointer"), channel)
                                ),
                            )
                            for channel in CHANNELS
                        ]
                    ),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "recorder_pointer",
        ["recorder", "pointer"],
        ["recorder_mut", "pointer_type"],
        "option_i32_type",
        builder.sequence(
            builder.let("kind", builder.field(use("pointer"), "kind")),
            kit.if_(
                kit.equal(use("kind"), constant(builder, kit, "pointer_kind", "down")),
                kit.if_(
                    kit.not_equal(builder.field(use("pointer"), "button"), builder.number(0)),
                    kit.return_(kit.call("option_i32_none")),
                ),
                kit.set(recorder_field("drawing"), kit.boolean(True)),
                clear_stroke(recorder_field("live")),
                kit.call("recorder_sample", use("recorder"), use("pointer")),
                kit.return_(kit.call("option_i32_none")),
            ),
            kit.if_(kit.not_(recorder_field("drawing")), kit.return_(kit.call("option_i32_none"))),
            kit.call("recorder_sample", use("recorder"), use("pointer")),
            kit.if_(
                kit.not_equal(use("kind"), constant(builder, kit, "pointer_kind", "up")),
                kit.return_(kit.call("option_i32_none")),
            ),
            kit.set(recorder_field("drawing"), kit.boolean(False)),
            # The stroke into the document.
            builder.let("id", state_call("store_next_id", recorder_field("store"), recorder_field("section"))),
            # the stroke is read while its entry is written, then cleared (the borrow ends with the block)
            builder.sequence(
                builder.let("live", kit.ref(recorder_field("live"), "stroke")),
                builder.let("writer", json_call("json_writer_new", kit.call("bytes_new", builder.tuple()))),
                json_call("json_writer_object_begin", use("writer")),
                json_call("json_writer_key", use("writer"), text_string("key_samples")),
                json_call("json_writer_array_begin", use("writer")),
                kit.for_(
                    "j",
                    kit.number(0, "type_usize"),
                    count(use("live")),
                    "samples",
                    json_call("json_writer_array_begin", use("writer")),
                    *[
                        builder.match_of(
                            at(use("live"), channel, use("j")),
                            "value",
                            None,
                            entry("some", json_call("json_writer_f64", use("writer"), use("value"))),
                            entry("none", json_call("json_writer_null", use("writer"))),
                        )
                        for channel in CHANNELS
                    ],
                    json_call("json_writer_array_end", use("writer")),
                ),
                json_call("json_writer_array_end", use("writer")),
                json_call("json_writer_object_end", use("writer")),
                state_call(
                    "store_put",
                    recorder_field("store"),
                    recorder_field("section"),
                    use("id"),
                    written(builder, use("writer")),
                ),
            ),
            clear_stroke(recorder_field("live")),
            builder.return_(kit.call("option_i32_some", use("id"))),
        ),
    )
    kit.dependency(
        statements,
        "recorder_has",
        ["recorder", "id"],
        ["recorder_ref", "type_i32"],
        "type_bool",
        builder.return_(
            builder.match_of(
                kit.call_method(recorder_field("strokes"), "index_of", use("id")),
                "_",
                None,
                entry("some", kit.boolean(True)),
                entry("none", kit.boolean(False)),
            )
        ),
    )
    kit.dependency(
        statements,
        "recorder_sync",
        ["recorder"],
        ["recorder_mut"],
        "type_void",
        builder.sequence(
            builder.let("strokes", kit.mut(recorder_field("strokes"), "strokes")),
            kit.for_(
                "changed_index",
                kit.number(0, "type_usize"),
                state_call("store_changed_count", recorder_field("store"), recorder_field("section")),
                "changed",
                builder.let(
                    "id",
                    state_call(
                        "store_changed_at", recorder_field("store"), recorder_field("section"), use("changed_index")
                    ),
                ),
                builder.let("removed", kit.call_method(use("strokes"), "remove", use("id"))),
                builder.match_of(
                    state_call("store_get", recorder_field("store"), recorder_field("section"), use("id")),
                    "text",
                    None,
                    entry(
                        "some",
                        builder.sequence(
                            builder.let("parsed_stroke", new_stroke(use("id"))),
                            builder.let("parser", json_call("json_parser_new", use("text"))),
                            *[
                                builder.let("field_" + channel, kit.call("option_f64_none", builder.tuple()))
                                for channel in CHANNELS
                            ],
                            *read_object(
                                kit,
                                builder,
                                json_call,
                                use("parser"),
                                [
                                    (
                                        text_string("key_samples"),
                                        read_array(
                                            kit,
                                            builder,
                                            use("parser"),
                                            "samples",
                                            "array_begin",
                                            # a sample: its array's values in CHANNELS order
                                            # a number, or null where the device gave nothing
                                            *[
                                                builder.match_of(
                                                    next_event(kit, builder, use("parser")),
                                                    "event",
                                                    component.trap(builder),
                                                    entry(
                                                        "number",
                                                        builder.module_builder.set(
                                                            use("field_" + channel),
                                                            kit.call(
                                                                "option_f64_some",
                                                                json_call("json_read_f64", use("event")),
                                                            ),
                                                        ),
                                                    ),
                                                    entry(
                                                        "null",
                                                        builder.module_builder.set(
                                                            use("field_" + channel),
                                                            kit.call("option_f64_none", builder.tuple()),
                                                        ),
                                                    ),
                                                )
                                                for channel in CHANNELS
                                            ],
                                            expect(kit, builder, use("parser"), "array_end"),
                                            kit.call_method(
                                                points(use("parsed_stroke")),
                                                "push",
                                                kit.call(
                                                    "point_make",
                                                    builder.record(
                                                        *[
                                                            entry(channel, use("field_" + channel))
                                                            for channel in CHANNELS
                                                        ]
                                                    ),
                                                ),
                                            ),
                                        ),
                                    )
                                ],
                            ),
                            kit.set(recorder_field("stamp"), kit.add(recorder_field("stamp"), builder.number(1))),
                            kit.set(builder.field(use("parsed_stroke"), "stamp"), recorder_field("stamp")),
                            kit.call_method(
                                use("strokes"),
                                "put",
                                builder.tuple(
                                    use("id"), kit.call_method(use("parsed_stroke"), "move", builder.tuple())
                                ),
                            ),
                        ),
                    ),
                    entry("none", builder.sequence()),
                ),
            ),
            state_call("store_changed_clear", recorder_field("store"), recorder_field("section")),
        ),
    )
    kit.dependency(
        statements,
        "recorder_clear",
        ["recorder"],
        ["recorder_mut"],
        "type_void",
        builder.sequence(
            builder.let("strokes", kit.ref(recorder_field("strokes"), "strokes")),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                builder.field(use("strokes"), "len"),
                "all",
                state_call(
                    "store_delete",
                    recorder_field("store"),
                    recorder_field("section"),
                    kit.call_method(use("strokes"), "id_at", use("i")),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "recorder_count",
        ["recorder"],
        ["recorder_ref"],
        "type_usize",
        builder.return_(kit.value_copy(builder.field(recorder_field("strokes"), "len"), "type_usize")),
    )
    kit.dependency(
        statements,
        "recorder_id",
        ["recorder", "i"],
        ["recorder_ref", "type_usize"],
        "type_i32",
        builder.return_(kit.call_method(recorder_field("strokes"), "id_at", use("i"))),
    )
    kit.dependency(
        statements,
        "recorder_stamp",
        ["recorder", "i"],
        ["recorder_ref", "type_usize"],
        "type_i32",
        with_stroke(use("i"), kit.return_(kit.value_copy(builder.field(use("stroke"), "stamp"), "type_i32"))),
    )
    # Field `channel` (a `point_channel`) of sample `j` of the stroke `stroke` (a borrow: `recorder.strokes.get(id)`'s
    # place).
    kit.dependency(
        statements,
        "recorder_stroke_channel",
        ["stroke", "channel", "j"],
        ["stroke_ref", "point_channel_type", "type_usize"],
        "option_f64_type",
        builder.return_(
            builder.match_of(
                use("channel"),
                "_",
                None,
                *[
                    entry(CHANNEL_VARIANTS[name], kit.value_copy(at(use("stroke"), name, use("j")), "option_f64_type"))
                    for name in CHANNELS
                ],
            )
        ),
    )
    # The extent of what a component draws: an accumulating rectangle, none until a point joins it.
    kit.dependency(
        statements,
        "recorder_extent",
        ["recorder"],
        ["recorder_ref"],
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
                builder.field(recorder_field("strokes"), "len"),
                "strokes",
                with_stroke(
                    use("i"),
                    kit.for_(
                        "j",
                        kit.number(0, "type_usize"),
                        count(use("stroke")),
                        "samples",
                        # a sample without a position does not join
                        builder.match_of(
                            at(use("stroke"), "x", use("j")),
                            "x_value",
                            None,
                            entry(
                                "some",
                                builder.match_of(
                                    at(use("stroke"), "y", use("j")),
                                    "y_value",
                                    None,
                                    entry(
                                        "some",
                                        builder.sequence(
                                            builder.module_builder.set(use("any"), kit.boolean(True)),
                                            builder.module_builder.set(use("x0"), kit.fmin(use("x0"), use("x_value"))),
                                            builder.module_builder.set(use("x1"), kit.fmax(use("x1"), use("x_value"))),
                                            builder.module_builder.set(use("y0"), kit.fmin(use("y0"), use("y_value"))),
                                            builder.module_builder.set(use("y1"), kit.fmax(use("y1"), use("y_value"))),
                                        ),
                                    ),
                                    entry("none", builder.sequence()),
                                ),
                            ),
                            entry("none", builder.sequence()),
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
    # A stroke's samples as segments whose width follows the pressure (0.2 to 1.2 mm).
    kit.dependency(
        statements,
        "recorder_draw_stroke",
        ["stroke", "canvas", "alpha"],
        ["stroke_ref", "canvas_shared_ref", "type_f64"],
        "type_void",
        kit.for_(
            "j",
            kit.number(1, "type_usize"),
            count(use("stroke")),
            "segments",
            builder.let("pen_width", kit.add(builder.number(0.2), or_zero(at(use("stroke"), "pressure", use("j"))))),
            canvas_call(
                "canvas_style",
                use("canvas"),
                white(builder, kit, use("alpha")),
                kit.multiply(use("pen_width"), canvas_call("canvas_scale", use("canvas"))),
                constant(builder, kit, "canvas_blend", "normal"),
            ),
            canvas_call(
                "canvas_line",
                use("canvas"),
                or_zero(at(use("stroke"), "x", kit.subtract(use("j"), builder.number(1)))),
                or_zero(at(use("stroke"), "y", kit.subtract(use("j"), builder.number(1)))),
                or_zero(at(use("stroke"), "x", use("j"))),
                or_zero(at(use("stroke"), "y", use("j"))),
            ),
        ),
    )
    kit.dependency(
        statements,
        "recorder_draw",
        ["recorder", "canvas", "alpha"],
        ["recorder_ref", "canvas_shared_ref", "type_f64"],
        "type_void",
        builder.sequence(
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                kit.call("recorder_count", use("recorder")),
                "strokes",
                with_stroke(use("i"), kit.call("recorder_draw_stroke", use("stroke"), use("canvas"), use("alpha"))),
            ),
            kit.call("recorder_draw_stroke", kit.ref(recorder_field("live"), "stroke"), use("canvas"), use("alpha")),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
