"""editor-record.atz: recording stylus strokes on an editor-canvas.atz area (wat target; dependencies, typed with the
ecosystem's libraries).

A stroke is an entry of the document's section the recorder registers (id: the stroke's, in recording order):
`{"s": [[t, x, y, pressure, tilt_x, tilt_y, twist, tangential, altitude, azimuth, width, height], ...]}`, a sample
per pointer event (the coalesced ones included): `t` ms (the event's time), `x`, `y` world mm, then the pointer's
fields (pressure 0..1, tilts and twist in degrees, angles in radians, contact size in CSS pixels). In memory a
stroke is a record (`stroke_t`, `stroke_raw`) of its `id`, its `stamp` and its `points`, a vec of `point` records
with one optional f64 field per sample field (`CHANNELS`, the names; `pchan` is the enumeration of them, `t` as
`time`): none, and `null` in the document, where the device gave nothing (an absent angle, a mouse's pressure).

The recorder is an owned record (`rc_t`, `rc_raw`): `rec_new(st, key)` makes one on the store `st`
(borrowed: the store outlives it) with the section `key`, yielding the owned record (with its
strokes). `rec_pointer(rc, ptr)` takes a pointer event (`ptr`, editor-types' `pointer_t`; its `kind` a `pkind`):
the primary button starts a stroke, moves add samples, and the release puts it in the document and is its id (an
option; the editor commits then). `rec_sync(rc)` follows the document; `rec_clear(rc)` removes every stroke. Strokes, in
id order: `rec_count(rc)`, `rec_id(rc, i)`, `rec_stamp(rc, i)` (changes whenever the stroke does), `rec_has(rc,
id)`; a stroke itself is borrowed through the recorder's `strokes` map (`rc.strokes.get(id)`, a
`stroke_ref` over the place; every `rec_*` takes the recorder as `rc_ref` or `rc_mut`). `rec_draw(rc, cv, alpha)`
draws them, and the stroke being recorded; `rec_extent(rc)` is the strokes' extent (editor-canvas.atz's `rect_opt_t`).
`rec_stroke_channel(s, c, j)` is field `c` (a `pchan`) of sample `j` of the stroke `s` (an `opt_f64_t`).
"""

from ..eco_mb import p
from .component import white, constant, enum, imports, record, use, vec, with_entry
from .. import target_mb as tm
from .editor_json import expect, next_event, read_array, read_object
from . import (
    component,
    editor_canvas,
    editor_json,
    editor_state,
    editor_types,
    editor_ui,
)
from ..wasm.kit import Kit, library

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
    "cv_raw",
    "cv_ref",
    "cv_mut",
    "rect_t",
    "rect_opt_t",
    "rect_opt_some",
    "rect_opt_none",
]

TEXTS = {"k_s": "s"}

TYPE_EXPORTS = ["rc_t", "rc_ref", "stroke_ref", "points_ref", "pchan_t"] + [
    "pchan_" + PCHAN[c] for c in CHANNELS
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


def module(e):
    k = Kit(e)
    x = []
    k.bind(x)
    imports(
        e,
        x,
        ("record", component.RECORD_FILE),
        ("vec", "vec-wasm.atz"),
        ("idmap", "idmap-wasm.atz"),
        ("types", editor_types.FILE),
        ("state", editor_state.FILE),
        ("ui", editor_ui.FILE),
        ("canvas", editor_canvas.FILE),
        ("webidl", "webidl-wasm.atz"),
        ("json", editor_json.FILE),
        ("enum", "enum-wasm.atz"),
    )
    use(e, x, "types", editor_types.EXPORTS)
    use(e, x, "canvas", CANVAS_TYPES)
    use(e, x, "state", ["st_t", "st_mut", "sec_t"])
    enum(e, x, "pchan", [PCHAN[c] for c in CHANNELS])
    record(e, x, "point", [(c, "opt_f64_t") for c in CHANNELS])
    vec(e, x, "points", "point_t")
    record(
        e, x, "stroke", [("id", "t_i32"), ("stamp", "t_i32"), ("points", "points_t")]
    )
    vec(e, x, "strokes", "stroke_t", lib="idmap")
    record(
        e,
        x,
        "rc",
        [
            ("st", "st_t"),
            ("sec", "sec_t"),
            ("strokes", "strokes_t"),
            ("live", "stroke_t"),
            ("drawing", "t_bool"),
            ("stamp", "t_i32"),
            ("buf", "bytes_t"),
        ],
    )
    for name, text in TEXTS.items():
        k.text(x, name, text)
    v = e.v

    def J(f, *args):
        return k.lib("json", f, *args)

    def S(f, *args):
        return k.lib("state", f, *args)

    def T(f, *args):
        return k.lib("types", f, *args)

    def C(f, *args):
        return k.lib("canvas", f, *args)

    def r(name):
        return e.fld(v("rc"), name)

    def ts(name):
        return k.sconst(name)

    def to64(val):
        return e.mb.as_(val, k.lo("t_f64"))

    def new_stroke(id_):
        """A new stroke record (raw) with the id `id_` and no points."""
        return k.call(
            "stroke_make",
            e.rec(
                p("id", id_),
                p("stamp", k.i32(0)),
                p("points", k.call("points_new", e.tup())),
            ),
        )

    def points(s):
        """The points vec of the stroke `s` (a reference to the record)."""
        return e.fld(s, "points")

    def count(s):
        return e.fld(points(s), "len")

    def at(s, c, j):
        """The place of the field `c` of sample `j` of the stroke `s`."""
        return e.fld(k.m(points(s), "at", j), c)

    def clear_stroke(s):
        return k.m(points(s), "clear", e.tup())

    def or0(opt):
        """An optional sample field's value, 0 when absent."""
        return e.match_of(opt, "__f", None, p("some", v("__f")), p("none", k.f64(0)))

    def with_stroke_of(id_, *body_):
        """A statement running `body_` with `s` a shared borrow of the stroke with the id `id_` (one the order lists
        is in the map: a missing one traps)."""
        return with_entry(e, k, r("strokes"), id_, "s", "ref", "stroke", *body_)

    def with_stroke(i, *body_):
        """`with_stroke_of` for the stroke at position `i`."""
        return with_stroke_of(k.m(r("strokes"), "id_at", i), *body_)

    k.dep(
        x,
        "rec_new",
        ["st", "key"],
        ["st_mut", "str_t"],
        "rc_t",
        e.seq(
            e.let("sec", S("st_section", v("st"), v("key"))),
            e.ret(
                k.call(
                    "rc_make",
                    e.rec(
                        # the component is an owner of the shared store
                        p("st", S("st_share", v("st"))),
                        p("sec", v("sec")),
                        p("strokes", k.call("strokes_new", e.tup())),
                        p("live", new_stroke(k.i32(0))),
                        p("drawing", k.b(False)),
                        p("stamp", k.i32(0)),
                        p("buf", k.call("bytes_new", e.tup())),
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
        e.seq(
            e.let("live", k.mut(r("live"), "stroke")),
            k.m(
                points(v("live")),
                "push",
                k.call(
                    "point_make",
                    e.rec(
                        *[
                            p(
                                c,
                                (
                                    k.call("opt_f64_some", e.fld(v("ptr"), PCHAN[c]))
                                    if c in ("t", "x", "y")
                                    else e.fld(v("ptr"), c)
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
        e.seq(
            e.let("kind", e.fld(v("ptr"), "kind")),
            k.if_(
                k.eq(v("kind"), constant(e, k, "pkind", "down")),
                k.if_(
                    k.ne(e.fld(v("ptr"), "button"), e.n(0)),
                    k.ret(k.call("opt_i32_none")),
                ),
                k.set(r("drawing"), k.b(True)),
                clear_stroke(r("live")),
                k.dcall("rec_sample", v("rc"), v("ptr")),
                k.ret(k.call("opt_i32_none")),
            ),
            k.if_(k.not_(r("drawing")), k.ret(k.call("opt_i32_none"))),
            k.dcall("rec_sample", v("rc"), v("ptr")),
            k.if_(
                k.ne(v("kind"), constant(e, k, "pkind", "up")),
                k.ret(k.call("opt_i32_none")),
            ),
            k.set(r("drawing"), k.b(False)),
            # The stroke into the document.
            e.let("id", S("st_next_id", r("st"), r("sec"))),
            # the stroke is read while its entry is written, then cleared (the borrow ends with the block)
            e.seq(
                e.let("live", k.ref(r("live"), "stroke")),
                e.let("buf", k.mut(r("buf"), "bytes")),
                k.m(v("buf"), "clear", e.tup()),
                e.let("w", J("jw_new", v("buf"))),
                k.m(v("w"), "object_begin", e.tup()),
                k.m(v("w"), "key", ts("k_s")),
                k.m(v("w"), "array_begin", e.tup()),
                k.for_(
                    "j",
                    0,
                    count(v("live")),
                    "samples",
                    k.m(v("w"), "array_begin", e.tup()),
                    *[
                        e.match_of(
                            at(v("live"), c, v("j")),
                            "val",
                            None,
                            p("some", J("jw_num", v("w"), v("val"))),
                            p("none", k.m(v("w"), "null", e.tup())),
                        )
                        for c in CHANNELS
                    ],
                    k.m(v("w"), "array_end", e.tup()),
                ),
                k.m(v("w"), "array_end", e.tup()),
                k.m(v("w"), "object_end", e.tup()),
                S("st_put", r("st"), r("sec"), v("id"), v("buf")),
            ),
            clear_stroke(r("live")),
            e.ret(k.call("opt_i32_some", v("id"))),
        ),
    )
    k.dep(
        x,
        "rec_has",
        ["rc", "id"],
        ["rc_ref", "t_i32"],
        "t_bool",
        e.ret(
            e.match_of(
                k.m(r("strokes"), "index_of", v("id")),
                "_",
                None,
                p("some", k.b(True)),
                p("none", k.b(False)),
            )
        ),
    )
    k.dep(
        x,
        "rec_sync",
        ["rc"],
        ["rc_mut"],
        "t_void",
        e.seq(
            e.let("strokes", k.mut(r("strokes"), "strokes")),
            k.for_(
                "c",
                0,
                S("st_changed_count", r("st"), r("sec")),
                "changed",
                e.let("id", S("st_changed_at", r("st"), r("sec"), v("c"))),
                e.let("was", k.m(v("strokes"), "remove", v("id"))),
                e.match_of(
                    S("st_get", r("st"), r("sec"), v("id")),
                    "text",
                    None,
                    p(
                        "some",
                        e.seq(
                            e.let("sr", new_stroke(v("id"))),
                            e.let("p", J("jp_new", v("text"))),
                            *[
                                e.let("f_" + c, k.call("opt_f64_none", e.tup()))
                                for c in CHANNELS
                            ],
                            *read_object(
                                k,
                                e,
                                J,
                                v("p"),
                                [
                                    (
                                        ts("k_s"),
                                        read_array(
                                            k,
                                            e,
                                            v("p"),
                                            "samples",
                                            "array_begin",
                                            # a sample: its array's values in CHANNELS order
                                            # a number, or null where the device gave nothing
                                            *[
                                                e.match_of(
                                                    next_event(k, e, v("p")),
                                                    "ev",
                                                    component.trap(e),
                                                    p(
                                                        "number",
                                                        e.mb.set(
                                                            v("f_" + c),
                                                            k.call(
                                                                "opt_f64_some",
                                                                J("jr_num", v("ev")),
                                                            ),
                                                        ),
                                                    ),
                                                    p(
                                                        "null",
                                                        e.mb.set(
                                                            v("f_" + c),
                                                            k.call(
                                                                "opt_f64_none", e.tup()
                                                            ),
                                                        ),
                                                    ),
                                                )
                                                for c in CHANNELS
                                            ],
                                            expect(k, e, v("p"), "array_end"),
                                            k.m(
                                                points(v("sr")),
                                                "push",
                                                k.call(
                                                    "point_make",
                                                    e.rec(
                                                        *[
                                                            p(c, v("f_" + c))
                                                            for c in CHANNELS
                                                        ]
                                                    ),
                                                ),
                                            ),
                                        ),
                                    )
                                ],
                            ),
                            k.set(r("stamp"), k.add(r("stamp"), e.n(1))),
                            k.set(e.fld(v("sr"), "stamp"), r("stamp")),
                            k.m(
                                v("strokes"),
                                "put",
                                e.tup(v("id"), k.m(v("sr"), "move", e.tup())),
                            ),
                        ),
                    ),
                    p("none", e.seq()),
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
        e.seq(
            e.let("strokes", k.ref(r("strokes"), "strokes")),
            k.for_(
                "i",
                0,
                e.fld(v("strokes"), "len"),
                "all",
                S("st_del", r("st"), r("sec"), k.m(v("strokes"), "id_at", v("i"))),
            ),
        ),
    )
    k.dep(
        x, "rec_count", ["rc"], ["rc_ref"], "t_i32", e.ret(e.fld(r("strokes"), "len"))
    )
    k.dep(
        x,
        "rec_id",
        ["rc", "i"],
        ["rc_ref", "t_i32"],
        "t_i32",
        e.ret(k.m(r("strokes"), "id_at", v("i"))),
    )
    k.dep(
        x,
        "rec_stamp",
        ["rc", "i"],
        ["rc_ref", "t_i32"],
        "t_i32",
        with_stroke(v("i"), k.ret(e.fld(v("s"), "stamp"))),
    )
    # Field `c` (a `pchan`) of sample `j` of the stroke `s` (a borrow: `rc.strokes.get(id)`'s place).
    k.dep(
        x,
        "rec_stroke_channel",
        ["s", "c", "j"],
        ["stroke_ref", "pchan_t", "t_i32"],
        "opt_f64_t",
        e.ret(
            e.match_of(
                v("c"),
                "_",
                None,
                *[p(PCHAN[name], at(v("s"), name, v("j"))) for name in CHANNELS],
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
        e.seq(
            e.let("x0", k.f64(1e300)),
            e.let("y0", k.f64(1e300)),
            e.let("x1", k.f64(-1e300)),
            e.let("y1", k.f64(-1e300)),
            e.let("any", k.b(False)),
            k.for_(
                "i",
                0,
                e.fld(r("strokes"), "len"),
                "strokes",
                with_stroke(
                    v("i"),
                    k.for_(
                        "j",
                        0,
                        count(v("s")),
                        "samples",
                        # a sample without a position does not join
                        e.match_of(
                            at(v("s"), "x", v("j")),
                            "xv",
                            None,
                            p(
                                "some",
                                e.match_of(
                                    at(v("s"), "y", v("j")),
                                    "yv",
                                    None,
                                    p(
                                        "some",
                                        e.seq(
                                            e.mb.set(v("any"), k.b(True)),
                                            e.mb.set(v("x0"), k.fmin(v("x0"), v("xv"))),
                                            e.mb.set(v("x1"), k.fmax(v("x1"), v("xv"))),
                                            e.mb.set(v("y0"), k.fmin(v("y0"), v("yv"))),
                                            e.mb.set(v("y1"), k.fmax(v("y1"), v("yv"))),
                                        ),
                                    ),
                                    p("none", e.seq()),
                                ),
                            ),
                            p("none", e.seq()),
                        ),
                    ),
                ),
            ),
            e.ret(
                k.ifelse(
                    v("any"),
                    k.call(
                        "rect_opt_some",
                        k.make(
                            "rect_t", x0=v("x0"), y0=v("y0"), x1=v("x1"), y1=v("y1")
                        ),
                    ),
                    k.call("rect_opt_none", e.tup()),
                )
            ),
        ),
    )
    # A stroke's samples as segments whose width follows the pressure (0.2 to 1.2 mm).
    k.dep(
        x,
        "rec_draw_stroke",
        ["s", "cv", "alpha"],
        ["stroke_ref", "cv_mut", "t_f64"],
        "t_void",
        k.for_(
            "j",
            1,
            count(v("s")),
            "segs",
            e.let("pw", k.add(e.n(0.2), or0(at(v("s"), "pressure", v("j"))))),
            C(
                "cv_style",
                v("cv"),
                white(e, k, v("alpha")),
                k.mul(v("pw"), C("cv_scale", v("cv"))),
                constant(e, k, "cblend", "normal"),
            ),
            C(
                "cv_line",
                v("cv"),
                or0(at(v("s"), "x", k.sub(v("j"), e.n(1)))),
                or0(at(v("s"), "y", k.sub(v("j"), e.n(1)))),
                or0(at(v("s"), "x", v("j"))),
                or0(at(v("s"), "y", v("j"))),
            ),
        ),
    )
    k.dep(
        x,
        "rec_draw",
        ["rc", "cv", "alpha"],
        ["rc_ref", "cv_mut", "t_f64"],
        "t_void",
        e.seq(
            k.for_(
                "i",
                0,
                k.dcall("rec_count", v("rc")),
                "strokes",
                with_stroke(
                    v("i"), k.dcall("rec_draw_stroke", v("s"), v("cv"), v("alpha"))
                ),
            ),
            k.dcall("rec_draw_stroke", k.ref(r("live"), "stroke"), v("cv"), v("alpha")),
        ),
    )
    return library(e, x, TYPE_EXPORTS, EXPORTS)
