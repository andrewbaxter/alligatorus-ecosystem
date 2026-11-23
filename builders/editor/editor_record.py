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
from .component import white, constant, enum, imports, record, use, vec, with_entry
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
PCHAN = {c: ("time" if c == "t" else c) for c in CHANNELS}

CANVAS_TYPES = [
    "cv_sref",
    "rect_t",
    "rect_opt_t",
    "rect_opt_some",
    "rect_opt_none",
]

TEXTS = {"k_s": "s"}

TYPE_EXPORTS = ["rc_t", "rc_ref", "stroke_ref", "points_ref", "pchan_t"] + ["pchan_" + PCHAN[c] for c in CHANNELS]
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
    k = Kit(builder)
    x = []
    k.bind(x)
    x.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    imports(
        builder,
        x,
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
    use(builder, x, "types", editor_types.EXPORTS)
    use(builder, x, "canvas", CANVAS_TYPES)
    use(builder, x, "state", ["st_t", "st_sref", "sec_t"])
    enum(builder, x, "pchan", [PCHAN[c] for c in CHANNELS])
    record(builder, x, "point", [(c, "opt_f64_t") for c in CHANNELS])
    vec(builder, x, "points", "point_t")
    record(builder, x, "stroke", [("id", "t_i32"), ("stamp", "t_i32"), ("points", "points_t")])
    vec(builder, x, "strokes", "stroke_t", lib="idmap")
    record(
        builder,
        x,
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
        k.text(x, name, text)
    v = builder.use

    def J(f, *args):
        return k.lib("json", f, *args)

    def S(f, *args):
        return k.lib("state", f, *args)

    def T(f, *args):
        return k.lib("types", f, *args)

    def C(f, *args):
        return k.lib("canvas", f, *args)

    def r(name):
        return builder.field(v("rc"), name)

    def ts(name):
        return k.sconst(name)

    def to64(val):
        return builder.module_builder.as_(val, k.lo("t_f64"))

    def new_stroke(id_):
        """A new stroke record (raw) with the id `id_` and no points."""
        return k.call(
            "stroke_make",
            builder.record(
                entry("id", id_),
                entry("stamp", k.i32(0)),
                entry("points", k.call("points_new", builder.tuple())),
            ),
        )

    def points(s):
        """The points vec of the stroke `s` (a reference to the record)."""
        return builder.field(s, "points")

    def count(s):
        return builder.field(points(s), "len")

    def at(s, c, j):
        """The place of the field `c` of sample `j` of the stroke `s`."""
        return builder.field(k.m(points(s), "at", j), c)

    def clear_stroke(s):
        return k.m(points(s), "clear", builder.tuple())

    def or0(opt):
        """An optional sample field's value, 0 when absent."""
        return builder.match_of(opt, "__f", None, entry("some", v("__f")), entry("none", k.f64(0)))

    def with_stroke_of(id_, *body_):
        """A statement running `body_` with `s` a shared borrow of the stroke with the id `id_` (one the order lists
        is in the map: a missing one traps)."""
        return with_entry(builder, k, r("strokes"), id_, "s", "ref", "stroke", *body_)

    def with_stroke(i, *body_):
        """`with_stroke_of` for the stroke at position `i`."""
        return with_stroke_of(k.m(r("strokes"), "id_at", i), *body_)

    k.dep(
        x,
        "rec_new",
        ["st", "key"],
        ["st_sref", "str_t"],
        "rc_t",
        builder.sequence(
            builder.let("sec", S("st_section", v("st"), v("key"))),
            builder.return_(
                k.call(
                    "rc_make",
                    builder.record(
                        # the component is an owner of the shared store
                        entry("st", S("st_share", v("st"))),
                        entry("sec", v("sec")),
                        entry("strokes", k.call("strokes_new", builder.tuple())),
                        entry("live", new_stroke(k.i32(0))),
                        entry("drawing", k.b(False)),
                        entry("stamp", k.i32(0)),
                    ),
                )
            ),
        ),
    )
    # One sample of the pointer event `ptr` appended to the live stroke.
    k.dep(
        x,
        "rec_sample",
        ["rc", "ptr"],
        ["rc_mut", "pointer_t"],
        "t_void",
        builder.sequence(
            builder.let("live", k.mut(r("live"), "stroke")),
            k.m(
                points(v("live")),
                "push",
                k.call(
                    "point_make",
                    builder.record(
                        *[
                            entry(
                                c,
                                (
                                    k.call("opt_f64_some", builder.field(v("ptr"), PCHAN[c]))
                                    if c in ("t", "x", "y")
                                    else builder.field(v("ptr"), c)
                                ),
                            )
                            for c in CHANNELS
                        ]
                    ),
                ),
            ),
        ),
    )
    k.dep(
        x,
        "rec_pointer",
        ["rc", "ptr"],
        ["rc_mut", "pointer_t"],
        "opt_i32_t",
        builder.sequence(
            builder.let("kind", builder.field(v("ptr"), "kind")),
            k.if_(
                k.eq(v("kind"), constant(builder, k, "pkind", "down")),
                k.if_(
                    k.ne(builder.field(v("ptr"), "button"), builder.number(0)),
                    k.ret(k.call("opt_i32_none")),
                ),
                k.set(r("drawing"), k.b(True)),
                clear_stroke(r("live")),
                k.call("rec_sample", v("rc"), v("ptr")),
                k.ret(k.call("opt_i32_none")),
            ),
            k.if_(k.not_(r("drawing")), k.ret(k.call("opt_i32_none"))),
            k.call("rec_sample", v("rc"), v("ptr")),
            k.if_(
                k.ne(v("kind"), constant(builder, k, "pkind", "up")),
                k.ret(k.call("opt_i32_none")),
            ),
            k.set(r("drawing"), k.b(False)),
            # The stroke into the document.
            builder.let("id", S("st_next_id", r("st"), r("sec"))),
            # the stroke is read while its entry is written, then cleared (the borrow ends with the block)
            builder.sequence(
                builder.let("live", k.ref(r("live"), "stroke")),
                builder.let("w", J("jw_new", k.call("bytes_new", builder.tuple()))),
                J("jw_object_begin", v("w")),
                J("jw_key", v("w"), ts("k_s")),
                J("jw_array_begin", v("w")),
                k.for_(
                    "j",
                    k.num(0, "t_usize"),
                    count(v("live")),
                    "samples",
                    J("jw_array_begin", v("w")),
                    *[
                        builder.match_of(
                            at(v("live"), c, v("j")),
                            "val",
                            None,
                            entry("some", J("jw_num", v("w"), v("val"))),
                            entry("none", J("jw_null", v("w"))),
                        )
                        for c in CHANNELS
                    ],
                    J("jw_array_end", v("w")),
                ),
                J("jw_array_end", v("w")),
                J("jw_object_end", v("w")),
                S("st_put", r("st"), r("sec"), v("id"), written(builder, v("w"))),
            ),
            clear_stroke(r("live")),
            builder.return_(k.call("opt_i32_some", v("id"))),
        ),
    )
    k.dep(
        x,
        "rec_has",
        ["rc", "id"],
        ["rc_ref", "t_i32"],
        "t_bool",
        builder.return_(
            builder.match_of(
                k.m(r("strokes"), "index_of", v("id")),
                "_",
                None,
                entry("some", k.b(True)),
                entry("none", k.b(False)),
            )
        ),
    )
    k.dep(
        x,
        "rec_sync",
        ["rc"],
        ["rc_mut"],
        "t_void",
        builder.sequence(
            builder.let("strokes", k.mut(r("strokes"), "strokes")),
            k.for_(
                "c",
                k.num(0, "t_usize"),
                S("st_changed_count", r("st"), r("sec")),
                "changed",
                builder.let("id", S("st_changed_at", r("st"), r("sec"), v("c"))),
                builder.let("was", k.m(v("strokes"), "remove", v("id"))),
                builder.match_of(
                    S("st_get", r("st"), r("sec"), v("id")),
                    "text",
                    None,
                    entry(
                        "some",
                        builder.sequence(
                            builder.let("sr", new_stroke(v("id"))),
                            builder.let("p", J("jp_new", v("text"))),
                            *[builder.let("f_" + c, k.call("opt_f64_none", builder.tuple())) for c in CHANNELS],
                            *read_object(
                                k,
                                builder,
                                J,
                                v("p"),
                                [
                                    (
                                        ts("k_s"),
                                        read_array(
                                            k,
                                            builder,
                                            v("p"),
                                            "samples",
                                            "array_begin",
                                            # a sample: its array's values in CHANNELS order
                                            # a number, or null where the device gave nothing
                                            *[
                                                builder.match_of(
                                                    next_event(k, builder, v("p")),
                                                    "ev",
                                                    component.trap(builder),
                                                    entry(
                                                        "number",
                                                        builder.module_builder.set(
                                                            v("f_" + c),
                                                            k.call(
                                                                "opt_f64_some",
                                                                J("jr_num", v("ev")),
                                                            ),
                                                        ),
                                                    ),
                                                    entry(
                                                        "null",
                                                        builder.module_builder.set(
                                                            v("f_" + c),
                                                            k.call("opt_f64_none", builder.tuple()),
                                                        ),
                                                    ),
                                                )
                                                for c in CHANNELS
                                            ],
                                            expect(k, builder, v("p"), "array_end"),
                                            k.m(
                                                points(v("sr")),
                                                "push",
                                                k.call(
                                                    "point_make",
                                                    builder.record(*[entry(c, v("f_" + c)) for c in CHANNELS]),
                                                ),
                                            ),
                                        ),
                                    )
                                ],
                            ),
                            k.set(r("stamp"), k.add(r("stamp"), builder.number(1))),
                            k.set(builder.field(v("sr"), "stamp"), r("stamp")),
                            k.m(
                                v("strokes"),
                                "put",
                                builder.tuple(v("id"), k.m(v("sr"), "move", builder.tuple())),
                            ),
                        ),
                    ),
                    entry("none", builder.sequence()),
                ),
            ),
            S("st_changed_clear", r("st"), r("sec")),
        ),
    )
    k.dep(
        x,
        "rec_clear",
        ["rc"],
        ["rc_mut"],
        "t_void",
        builder.sequence(
            builder.let("strokes", k.ref(r("strokes"), "strokes")),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                builder.field(v("strokes"), "len"),
                "all",
                S("st_del", r("st"), r("sec"), k.m(v("strokes"), "id_at", v("i"))),
            ),
        ),
    )
    k.dep(
        x,
        "rec_count",
        ["rc"],
        ["rc_ref"],
        "t_usize",
        builder.return_(k.val(builder.field(r("strokes"), "len"), "t_usize")),
    )
    k.dep(
        x,
        "rec_id",
        ["rc", "i"],
        ["rc_ref", "t_usize"],
        "t_i32",
        builder.return_(k.m(r("strokes"), "id_at", v("i"))),
    )
    k.dep(
        x,
        "rec_stamp",
        ["rc", "i"],
        ["rc_ref", "t_usize"],
        "t_i32",
        with_stroke(v("i"), k.ret(k.val(builder.field(v("s"), "stamp"), "t_i32"))),
    )
    # Field `c` (a `pchan`) of sample `j` of the stroke `s` (a borrow: `rc.strokes.get(id)`'s place).
    k.dep(
        x,
        "rec_stroke_channel",
        ["s", "c", "j"],
        ["stroke_ref", "pchan_t", "t_usize"],
        "opt_f64_t",
        builder.return_(
            builder.match_of(
                v("c"),
                "_",
                None,
                *[entry(PCHAN[name], k.val(at(v("s"), name, v("j")), "opt_f64_t")) for name in CHANNELS],
            )
        ),
    )
    # The extent of what a component draws: an accumulating rectangle, none until a point joins it.
    k.dep(
        x,
        "rec_extent",
        ["rc"],
        ["rc_ref"],
        "rect_opt_t",
        builder.sequence(
            builder.let("x0", k.f64(1e300)),
            builder.let("y0", k.f64(1e300)),
            builder.let("x1", k.f64(-1e300)),
            builder.let("y1", k.f64(-1e300)),
            builder.let("any", k.b(False)),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                builder.field(r("strokes"), "len"),
                "strokes",
                with_stroke(
                    v("i"),
                    k.for_(
                        "j",
                        k.num(0, "t_usize"),
                        count(v("s")),
                        "samples",
                        # a sample without a position does not join
                        builder.match_of(
                            at(v("s"), "x", v("j")),
                            "xv",
                            None,
                            entry(
                                "some",
                                builder.match_of(
                                    at(v("s"), "y", v("j")),
                                    "yv",
                                    None,
                                    entry(
                                        "some",
                                        builder.sequence(
                                            builder.module_builder.set(v("any"), k.b(True)),
                                            builder.module_builder.set(v("x0"), k.fmin(v("x0"), v("xv"))),
                                            builder.module_builder.set(v("x1"), k.fmax(v("x1"), v("xv"))),
                                            builder.module_builder.set(v("y0"), k.fmin(v("y0"), v("yv"))),
                                            builder.module_builder.set(v("y1"), k.fmax(v("y1"), v("yv"))),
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
                k.if_else(
                    v("any"),
                    k.call(
                        "rect_opt_some",
                        k.make("rect_t", x0=v("x0"), y0=v("y0"), x1=v("x1"), y1=v("y1")),
                    ),
                    k.call("rect_opt_none", builder.tuple()),
                )
            ),
        ),
    )
    # A stroke's samples as segments whose width follows the pressure (0.2 to 1.2 mm).
    k.dep(
        x,
        "rec_draw_stroke",
        ["s", "cv", "alpha"],
        ["stroke_ref", "cv_sref", "t_f64"],
        "t_void",
        k.for_(
            "j",
            k.num(1, "t_usize"),
            count(v("s")),
            "segs",
            builder.let("pw", k.add(builder.number(0.2), or0(at(v("s"), "pressure", v("j"))))),
            C(
                "cv_style",
                v("cv"),
                white(builder, k, v("alpha")),
                k.mul(v("pw"), C("cv_scale", v("cv"))),
                constant(builder, k, "cblend", "normal"),
            ),
            C(
                "cv_line",
                v("cv"),
                or0(at(v("s"), "x", k.sub(v("j"), builder.number(1)))),
                or0(at(v("s"), "y", k.sub(v("j"), builder.number(1)))),
                or0(at(v("s"), "x", v("j"))),
                or0(at(v("s"), "y", v("j"))),
            ),
        ),
    )
    k.dep(
        x,
        "rec_draw",
        ["rc", "cv", "alpha"],
        ["rc_ref", "cv_sref", "t_f64"],
        "t_void",
        builder.sequence(
            k.for_(
                "i",
                k.num(0, "t_usize"),
                k.call("rec_count", v("rc")),
                "strokes",
                with_stroke(v("i"), k.call("rec_draw_stroke", v("s"), v("cv"), v("alpha"))),
            ),
            k.call("rec_draw_stroke", k.ref(r("live"), "stroke"), v("cv"), v("alpha")),
        ),
    )
    return library(builder, x, TYPE_EXPORTS, EXPORTS)
