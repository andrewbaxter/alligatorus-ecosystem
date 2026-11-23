"""editor-record.atz: recording stylus strokes on an editor-canvas.atz area (llvm target; dependencies, typed with the
ecosystem's libraries).

A stroke is an entry of the document's section the recorder registers (id: the stroke's, in recording order):
`{"s": [[t, x, y, pressure, tilt_x, tilt_y, twist, tangential, altitude, azimuth, width, height], ...]}`, a sample
per pointer event (the coalesced ones included): `t` ms (the event's time), `x`, `y` world mm, then the pointer's
fields (pressure 0..1, tilts and twist in degrees, angles in radians, contact size in CSS pixels). In memory a
stroke is a record (`stroke_t`) of its `id`, its `stamp` and its `points`, a vec of `point` records
with one optional f64 field per sample field (`CHANNELS`, the names; `pchan` is the enumeration of them, `t` as
`time`): none, and `null` in the document, where the device gave nothing (an absent angle, a mouse's pressure).

The recorder is an owned record (`rc_t`): `rec_new(st, key)` makes one on the store `st`
(borrowed: the store outlives it) with the section `key`, yielding the owned record (with its
strokes). `rec_pointer(rc, ptr)` takes a pointer event (`ptr`, editor-types' `pointer_t`; its `kind` a `pkind`):
the primary button starts a stroke, moves add samples, and the release puts it in the document and is its id (an
option; the editor commits then). `rec_sync(rc)` follows the document; `rec_clear(rc)` removes every stroke. Strokes, in
id order (counts and positions `usize`s): `rec_count(rc)`, `rec_id(rc, i)`, `rec_stamp(rc, i)` (changes whenever
the stroke does), `rec_has(rc, id)`; a stroke itself is borrowed through the recorder's `strokes` map
(`rc.strokes.get(id)`, a `stroke_ref` over the place; every `rec_*` takes the recorder as `rc_ref` or `rc_mut`).
`rec_draw(rc, cv, alpha)` draws them, and the stroke being recorded; `rec_extent(rc)` is the strokes' extent
(editor-canvas.atz's `rect_opt_t`). `rec_stroke_channel(s, c, j)` is field `c` (a `pchan`) of sample `j` of the stroke
`s` (an `opt_f64_t`).
"""

from ..eco_mb import entry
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
# The enumeration `pchan` names the fields (`t` as `time`: `pchan_t` is the type).
CHANNEL_VARIANTS = {channel: ("time" if channel == "t" else channel) for channel in CHANNELS}

CANVAS_TYPES = [
    "cv_sref",
    "rect_t",
    "rect_opt_t",
    "rect_opt_some",
    "rect_opt_none",
]

TEXTS = {"k_s": "s"}

TYPE_EXPORTS = ["rc_t", "rc_ref", "stroke_ref", "points_ref", "pchan_t"] + [
    "pchan_" + CHANNEL_VARIANTS[channel] for channel in CHANNELS
]
EXPORTS = [
    "rec_new",
    "rec_pointer",
    "rec_sync",
    "rec_clear",
    "rec_count",
    "rec_id",
    "rec_stamp",
    "rec_has",
    "rec_stroke_channel",
    "rec_extent",
    "rec_draw",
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
    import_names(builder, statements, "state", ["st_t", "st_sref", "sec_t"])
    enum(builder, statements, "pchan", [CHANNEL_VARIANTS[channel] for channel in CHANNELS])
    record(builder, statements, "point", [(channel, "opt_f64_t") for channel in CHANNELS])
    vec(builder, statements, "points", "point_t")
    record(builder, statements, "stroke", [("id", "t_i32"), ("stamp", "t_i32"), ("points", "points_t")])
    vec(builder, statements, "strokes", "stroke_t", library="idmap")
    record(
        builder,
        statements,
        "rc",
        [
            ("st", "st_t"),
            ("sec", "sec_t"),
            ("strokes", "strokes_t"),
            ("live", "stroke_t"),
            ("drawing", "t_bool"),
            ("stamp", "t_i32"),
        ],
    )
    for name, text in TEXTS.items():
        kit.text(statements, name, text)
    use = builder.use

    def json_call(function, *arguments):
        return kit.lib("json", function, *arguments)

    def state_call(function, *arguments):
        return kit.lib("state", function, *arguments)

    def types_call(function, *arguments):
        return kit.lib("types", function, *arguments)

    def canvas_call(function, *arguments):
        return kit.lib("canvas", function, *arguments)

    def recorder_field(name):
        return builder.field(use("rc"), name)

    def text_string(name):
        return kit.sconst(name)

    def to_f64(value):
        return builder.module_builder.as_(value, kit.lo("t_f64"))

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
        """The points vec of the stroke `s` (a reference to the record)."""
        return builder.field(stroke, "points")

    def count(stroke):
        return builder.field(points(stroke), "len")

    def at(stroke, channel, j):
        """The place of the field `c` of sample `j` of the stroke `s`."""
        return builder.field(kit.m(points(stroke), "at", j), channel)

    def clear_stroke(stroke):
        return kit.m(points(stroke), "clear", builder.tuple())

    def or_zero(option):
        """An optional sample field's value, 0 when absent."""
        return builder.match_of(option, "__f", None, entry("some", use("__f")), entry("none", kit.f64(0)))

    def with_stroke_of(id_, *body_):
        """A statement running `body_` with `s` a shared borrow of the stroke with the id `id_` (one the order lists
        is in the map: a missing one traps)."""
        return with_entry(builder, kit, recorder_field("strokes"), id_, "s", "ref", "stroke", *body_)

    def with_stroke(i, *body_):
        """`with_stroke_of` for the stroke at position `i`."""
        return with_stroke_of(kit.m(recorder_field("strokes"), "id_at", i), *body_)

    kit.dep(
        statements,
        "rec_new",
        ["st", "key"],
        ["st_sref", "str_t"],
        "rc_t",
        builder.sequence(
            builder.let("sec", state_call("st_section", use("st"), use("key"))),
            builder.return_(
                kit.call(
                    "rc_make",
                    builder.record(
                        # the component is an owner of the shared store
                        entry("st", state_call("st_share", use("st"))),
                        entry("sec", use("sec")),
                        entry("strokes", kit.call("strokes_new", builder.tuple())),
                        entry("live", new_stroke(kit.i32(0))),
                        entry("drawing", kit.b(False)),
                        entry("stamp", kit.i32(0)),
                    ),
                )
            ),
        ),
    )
    # One sample of the pointer event `ptr` appended to the live stroke.
    kit.dep(
        statements,
        "rec_sample",
        ["rc", "ptr"],
        ["rc_mut", "pointer_t"],
        "t_void",
        builder.sequence(
            builder.let("live", kit.mut(recorder_field("live"), "stroke")),
            kit.m(
                points(use("live")),
                "push",
                kit.call(
                    "point_make",
                    builder.record(
                        *[
                            entry(
                                channel,
                                (
                                    kit.call("opt_f64_some", builder.field(use("ptr"), CHANNEL_VARIANTS[channel]))
                                    if channel in ("t", "x", "y")
                                    else builder.field(use("ptr"), channel)
                                ),
                            )
                            for channel in CHANNELS
                        ]
                    ),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "rec_pointer",
        ["rc", "ptr"],
        ["rc_mut", "pointer_t"],
        "opt_i32_t",
        builder.sequence(
            builder.let("kind", builder.field(use("ptr"), "kind")),
            kit.if_(
                kit.eq(use("kind"), constant(builder, kit, "pkind", "down")),
                kit.if_(
                    kit.ne(builder.field(use("ptr"), "button"), builder.number(0)),
                    kit.ret(kit.call("opt_i32_none")),
                ),
                kit.set(recorder_field("drawing"), kit.b(True)),
                clear_stroke(recorder_field("live")),
                kit.call("rec_sample", use("rc"), use("ptr")),
                kit.ret(kit.call("opt_i32_none")),
            ),
            kit.if_(kit.not_(recorder_field("drawing")), kit.ret(kit.call("opt_i32_none"))),
            kit.call("rec_sample", use("rc"), use("ptr")),
            kit.if_(
                kit.ne(use("kind"), constant(builder, kit, "pkind", "up")),
                kit.ret(kit.call("opt_i32_none")),
            ),
            kit.set(recorder_field("drawing"), kit.b(False)),
            # The stroke into the document.
            builder.let("id", state_call("st_next_id", recorder_field("st"), recorder_field("sec"))),
            # the stroke is read while its entry is written, then cleared (the borrow ends with the block)
            builder.sequence(
                builder.let("live", kit.ref(recorder_field("live"), "stroke")),
                builder.let("w", json_call("jw_new", kit.call("bytes_new", builder.tuple()))),
                json_call("jw_object_begin", use("w")),
                json_call("jw_key", use("w"), text_string("k_s")),
                json_call("jw_array_begin", use("w")),
                kit.for_(
                    "j",
                    kit.num(0, "t_usize"),
                    count(use("live")),
                    "samples",
                    json_call("jw_array_begin", use("w")),
                    *[
                        builder.match_of(
                            at(use("live"), channel, use("j")),
                            "val",
                            None,
                            entry("some", json_call("jw_num", use("w"), use("val"))),
                            entry("none", json_call("jw_null", use("w"))),
                        )
                        for channel in CHANNELS
                    ],
                    json_call("jw_array_end", use("w")),
                ),
                json_call("jw_array_end", use("w")),
                json_call("jw_object_end", use("w")),
                state_call(
                    "st_put", recorder_field("st"), recorder_field("sec"), use("id"), written(builder, use("w"))
                ),
            ),
            clear_stroke(recorder_field("live")),
            builder.return_(kit.call("opt_i32_some", use("id"))),
        ),
    )
    kit.dep(
        statements,
        "rec_has",
        ["rc", "id"],
        ["rc_ref", "t_i32"],
        "t_bool",
        builder.return_(
            builder.match_of(
                kit.m(recorder_field("strokes"), "index_of", use("id")),
                "_",
                None,
                entry("some", kit.b(True)),
                entry("none", kit.b(False)),
            )
        ),
    )
    kit.dep(
        statements,
        "rec_sync",
        ["rc"],
        ["rc_mut"],
        "t_void",
        builder.sequence(
            builder.let("strokes", kit.mut(recorder_field("strokes"), "strokes")),
            kit.for_(
                "c",
                kit.num(0, "t_usize"),
                state_call("st_changed_count", recorder_field("st"), recorder_field("sec")),
                "changed",
                builder.let("id", state_call("st_changed_at", recorder_field("st"), recorder_field("sec"), use("c"))),
                builder.let("was", kit.m(use("strokes"), "remove", use("id"))),
                builder.match_of(
                    state_call("st_get", recorder_field("st"), recorder_field("sec"), use("id")),
                    "text",
                    None,
                    entry(
                        "some",
                        builder.sequence(
                            builder.let("sr", new_stroke(use("id"))),
                            builder.let("p", json_call("jp_new", use("text"))),
                            *[
                                builder.let("f_" + channel, kit.call("opt_f64_none", builder.tuple()))
                                for channel in CHANNELS
                            ],
                            *read_object(
                                kit,
                                builder,
                                json_call,
                                use("p"),
                                [
                                    (
                                        text_string("k_s"),
                                        read_array(
                                            kit,
                                            builder,
                                            use("p"),
                                            "samples",
                                            "array_begin",
                                            # a sample: its array's values in CHANNELS order
                                            # a number, or null where the device gave nothing
                                            *[
                                                builder.match_of(
                                                    next_event(kit, builder, use("p")),
                                                    "ev",
                                                    component.trap(builder),
                                                    entry(
                                                        "number",
                                                        builder.module_builder.set(
                                                            use("f_" + channel),
                                                            kit.call(
                                                                "opt_f64_some",
                                                                json_call("jr_num", use("ev")),
                                                            ),
                                                        ),
                                                    ),
                                                    entry(
                                                        "null",
                                                        builder.module_builder.set(
                                                            use("f_" + channel),
                                                            kit.call("opt_f64_none", builder.tuple()),
                                                        ),
                                                    ),
                                                )
                                                for channel in CHANNELS
                                            ],
                                            expect(kit, builder, use("p"), "array_end"),
                                            kit.m(
                                                points(use("sr")),
                                                "push",
                                                kit.call(
                                                    "point_make",
                                                    builder.record(
                                                        *[entry(channel, use("f_" + channel)) for channel in CHANNELS]
                                                    ),
                                                ),
                                            ),
                                        ),
                                    )
                                ],
                            ),
                            kit.set(recorder_field("stamp"), kit.add(recorder_field("stamp"), builder.number(1))),
                            kit.set(builder.field(use("sr"), "stamp"), recorder_field("stamp")),
                            kit.m(
                                use("strokes"),
                                "put",
                                builder.tuple(use("id"), kit.m(use("sr"), "move", builder.tuple())),
                            ),
                        ),
                    ),
                    entry("none", builder.sequence()),
                ),
            ),
            state_call("st_changed_clear", recorder_field("st"), recorder_field("sec")),
        ),
    )
    kit.dep(
        statements,
        "rec_clear",
        ["rc"],
        ["rc_mut"],
        "t_void",
        builder.sequence(
            builder.let("strokes", kit.ref(recorder_field("strokes"), "strokes")),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                builder.field(use("strokes"), "len"),
                "all",
                state_call(
                    "st_del", recorder_field("st"), recorder_field("sec"), kit.m(use("strokes"), "id_at", use("i"))
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "rec_count",
        ["rc"],
        ["rc_ref"],
        "t_usize",
        builder.return_(kit.val(builder.field(recorder_field("strokes"), "len"), "t_usize")),
    )
    kit.dep(
        statements,
        "rec_id",
        ["rc", "i"],
        ["rc_ref", "t_usize"],
        "t_i32",
        builder.return_(kit.m(recorder_field("strokes"), "id_at", use("i"))),
    )
    kit.dep(
        statements,
        "rec_stamp",
        ["rc", "i"],
        ["rc_ref", "t_usize"],
        "t_i32",
        with_stroke(use("i"), kit.ret(kit.val(builder.field(use("s"), "stamp"), "t_i32"))),
    )
    # Field `c` (a `pchan`) of sample `j` of the stroke `s` (a borrow: `rc.strokes.get(id)`'s place).
    kit.dep(
        statements,
        "rec_stroke_channel",
        ["s", "c", "j"],
        ["stroke_ref", "pchan_t", "t_usize"],
        "opt_f64_t",
        builder.return_(
            builder.match_of(
                use("c"),
                "_",
                None,
                *[
                    entry(CHANNEL_VARIANTS[name], kit.val(at(use("s"), name, use("j")), "opt_f64_t"))
                    for name in CHANNELS
                ],
            )
        ),
    )
    # The extent of what a component draws: an accumulating rectangle, none until a point joins it.
    kit.dep(
        statements,
        "rec_extent",
        ["rc"],
        ["rc_ref"],
        "rect_opt_t",
        builder.sequence(
            builder.let("x0", kit.f64(1e300)),
            builder.let("y0", kit.f64(1e300)),
            builder.let("x1", kit.f64(-1e300)),
            builder.let("y1", kit.f64(-1e300)),
            builder.let("any", kit.b(False)),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                builder.field(recorder_field("strokes"), "len"),
                "strokes",
                with_stroke(
                    use("i"),
                    kit.for_(
                        "j",
                        kit.num(0, "t_usize"),
                        count(use("s")),
                        "samples",
                        # a sample without a position does not join
                        builder.match_of(
                            at(use("s"), "x", use("j")),
                            "xv",
                            None,
                            entry(
                                "some",
                                builder.match_of(
                                    at(use("s"), "y", use("j")),
                                    "yv",
                                    None,
                                    entry(
                                        "some",
                                        builder.sequence(
                                            builder.module_builder.set(use("any"), kit.b(True)),
                                            builder.module_builder.set(use("x0"), kit.fmin(use("x0"), use("xv"))),
                                            builder.module_builder.set(use("x1"), kit.fmax(use("x1"), use("xv"))),
                                            builder.module_builder.set(use("y0"), kit.fmin(use("y0"), use("yv"))),
                                            builder.module_builder.set(use("y1"), kit.fmax(use("y1"), use("yv"))),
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
                        "rect_opt_some",
                        kit.make("rect_t", x0=use("x0"), y0=use("y0"), x1=use("x1"), y1=use("y1")),
                    ),
                    kit.call("rect_opt_none", builder.tuple()),
                )
            ),
        ),
    )
    # A stroke's samples as segments whose width follows the pressure (0.2 to 1.2 mm).
    kit.dep(
        statements,
        "rec_draw_stroke",
        ["s", "cv", "alpha"],
        ["stroke_ref", "cv_sref", "t_f64"],
        "t_void",
        kit.for_(
            "j",
            kit.num(1, "t_usize"),
            count(use("s")),
            "segs",
            builder.let("pw", kit.add(builder.number(0.2), or_zero(at(use("s"), "pressure", use("j"))))),
            canvas_call(
                "cv_style",
                use("cv"),
                white(builder, kit, use("alpha")),
                kit.mul(use("pw"), canvas_call("cv_scale", use("cv"))),
                constant(builder, kit, "cblend", "normal"),
            ),
            canvas_call(
                "cv_line",
                use("cv"),
                or_zero(at(use("s"), "x", kit.sub(use("j"), builder.number(1)))),
                or_zero(at(use("s"), "y", kit.sub(use("j"), builder.number(1)))),
                or_zero(at(use("s"), "x", use("j"))),
                or_zero(at(use("s"), "y", use("j"))),
            ),
        ),
    )
    kit.dep(
        statements,
        "rec_draw",
        ["rc", "cv", "alpha"],
        ["rc_ref", "cv_sref", "t_f64"],
        "t_void",
        builder.sequence(
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                kit.call("rec_count", use("rc")),
                "strokes",
                with_stroke(use("i"), kit.call("rec_draw_stroke", use("s"), use("cv"), use("alpha"))),
            ),
            kit.call("rec_draw_stroke", kit.ref(recorder_field("live"), "stroke"), use("cv"), use("alpha")),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
