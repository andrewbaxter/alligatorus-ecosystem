"""editor-smooth.atz: smoothing recorded strokes into splines (llvm target; dependencies over vector-spline.atz,
typed with the ecosystem's libraries).

Each recorded stroke (editor-record.atz) is fitted (editor-fit.atz `fit_spline`) with a smoothing amount (mm): the
stroke's own when it has one, else the layer's. The amounts are entries `{"a": amount}` of two sections of the
document the layer registers: the layer's own amount is the one entry (id 0) of `layer_key`'s, a stroke's own is
entry `id` of `key`'s (1 mm when neither). A stroke's fit changes
only with its amount (a recording never changes), so `sm_amount` is what a later layer's edits of the fit are based
on.

The layer is two owned records. Its state (`sm_t`: component.shared_record, a record in a cell shared by reference
count; `sm_sref` a borrow of an owner, which the exported `sm_*` take, each holding the state's guard for the call;
another module reads a fit through `sm.fits` under the state's reader, `sm_rguard`, as `sm_ref`, `fit_ref`) holds
its fits, its controls' input elements and the selection; the editor's callable is shared apart from it, called by a
control's closure with the state released. The component (`smc_t`, what `sm_new(st,
key, layer_key, map, parent, changed)` makes and yields; `changed`, the editor's callable, owned, is called with the
event
after a control changed the document) holds the controls' listeners and button and one owner of the state: every
control's closure owns another, so the state lives while any does and none holds a bare pointer; dropping the
component removes the listeners first, then drops the state's last owner. `map` is a vec (`ssels_t`, owned: the layer
takes it) of
selectors (`ssel_t`: `speed`, or a recorded stroke's field by its editor-record.atz `pchan` name) for the fit's
channels, and the controls go into `parent`: the layer's amount, the selected stroke's amount and a button giving
the selected stroke the layer's amount again, each handled by a closure sharing the state, which writes the document
and then calls `changed`. `sm_select(sm, id)` is the stroke those controls are for (0: none).

`sm_sync(sm, rec)` refits the strokes whose amount changed and follows the recorder's strokes. Fits by stroke id, in
id order (counts and positions `usize`s): `sm_has(sm, id)`, `sm_count(sm)`, `sm_nch(sm)` (the fits' channel count),
`sm_id(sm, i)`, `sm_fit(sm, i)` (the fit record, raw: `sp` its spline and `segs` its prepared segments, valid until the
next sync), `sm_stamp(sm, i)` (changes when the fit does), `sm_amount(sm, id)`. `sm_draw(sm, cv, alpha)` draws the fits.
`sm_stale(sm, rec)` removes the own amounts of strokes that are gone."""

from ..collections import closure as closure_lib
from .component import (
    white,
    constant,
    enum,
    imports,
    record,
    trap,
    use,
    vec,
    with_entry,
)
from ..eco_mb import entry
from .editor_json import expect, read_object, written
from .vector_spline import draw_segs
from . import (
    component,
    editor_canvas,
    editor_json,
    editor_mem,
    editor_record,
    editor_state,
    editor_types,
    editor_ui,
    vector_spline,
    editor_fit,
)
from ..numeric import math_llvm
from ..llvm.kit import library

# The selectors of a fit's channels: the speed, or a recorded field.
SELECTORS = ["speed"] + [editor_record.PCHAN[c] for c in editor_record.CHANNELS]

FILE = "editor-smooth.atz"
DEFAULT_AMOUNT = 1.0

TEXTS = {
    "t_amount": "Smoothing (mm)",
    "t_own": "This stroke (mm)",
    "t_shared": "Use the layer's smoothing",
    "k_a": "a",
}
UI_TYPES = [
    "node_raw",
    "node_ref",
    "event_raw",
    "input_t",
    "input_ref",
    "ev_cb_t",
    "listener_t",
    "button_t",
]
# The state: the store share and section, the channel map, the fits, the controls' input elements (the layer's
# amount, the selected stroke's), the selection and the fitting scratch.
STATE_FIELDS = [
    ("st", "st_t"),
    ("sec", "sec_t"),
    ("lsec", "sec_t"),
    ("map", "ssels_t"),
    ("fits", "fits_t"),
    ("selected", "opt_i32_t"),
    ("amount_in", "input_t"),
    ("own_in", "input_t"),
    ("stamp", "t_i32"),
    ("track", "track_t"),
    ("speeds", "f64s_t"),
]
# The component: the controls (dropped first, in order: the two amount inputs' listeners and the button giving the
# shared amount back), the state's owner and the editor's callable (shared apart from the state: a control's closure
# calls it with the state released, since the editor then reads the layer again).
COMPONENT_FIELDS = [
    ("amount_l", "listener_t"),
    ("own_l", "listener_t"),
    ("shared_b", "button_t"),
    ("state", "sm_t"),
    ("chg", "chg_t"),
]

TYPE_EXPORTS = [
    "sm_t",
    "sm_sref",
    "sm_clone",
    "sm_ref",
    "sm_rguard",
    "smc_t",
    "fit_ref",
    "ssel_t",
    "ssels_t",
    "ssels_new",
] + ["ssel_" + s for s in SELECTORS]
EXPORTS = [
    "sm_new",
    "sm_select",
    "sm_sync",
    "sm_has",
    "sm_count",
    "sm_nch",
    "sm_id",
    "sm_stamp",
    "sm_amount",
    "sm_draw",
    "sm_stale",
]


SPLINE_TYPES = [pre + "_" + f for pre in ["spline", "segs"] for f in ["t", "ref", "mut"]]
FIT_TYPES = ["track_" + f for f in ["t", "ref", "mut"]] + ["tsample_make"]


def module(builder):
    k = component.StateKit(builder, "sm", [n for n in EXPORTS if n != "sm_new"])
    x = []
    k.bind(x)
    imports(
        builder,
        x,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("idmap", "idmap-llvm.atz"),
        ("option", "option-llvm.atz"),
        ("enum", "enum-llvm.atz"),
        ("types", editor_types.FILE),
        ("state", editor_state.FILE),
        ("ui", editor_ui.FILE),
        ("canvas", editor_canvas.FILE),
        ("rec", editor_record.FILE),
        ("spline", vector_spline.FILE),
        ("fit", editor_fit.FILE),
        ("json", editor_json.FILE),
        ("math", math_llvm.FILE),
        ("closure", closure_lib.FILE),
    )
    use(builder, x, "types", editor_types.EXPORTS)
    use(builder, x, "ui", UI_TYPES)
    use(builder, x, "canvas", ["cv_sref"])
    use(
        builder,
        x,
        "rec",
        ["rc_ref", "stroke_ref", "points_ref", "pchan_t"] + ["pchan_" + s for s in SELECTORS[1:]],
    )
    enum(builder, x, "ssel", SELECTORS)
    vec(builder, x, "ssels", "ssel_t")
    use(builder, x, "state", ["st_t", "st_sref", "sec_t"])
    use(builder, x, "spline", SPLINE_TYPES)
    use(builder, x, "fit", FIT_TYPES)
    record(
        builder,
        x,
        "fit",
        [
            ("id", "t_i32"),
            ("raw_stamp", "opt_i32_t"),
            ("stamp", "t_i32"),
            ("amount", "t_f64"),
            ("sp", "spline_t"),
            ("segs", "segs_t"),
        ],
    )
    vec(builder, x, "fits", "fit_t", lib="idmap")
    x.append(builder.let("shared", builder.import_local("shared", "shared-llvm.atz")))
    x.append(builder.let("cell", builder.import_local("cell", "cell-llvm.atz")))
    x.append(builder.let("mem", builder.import_local("mem", editor_mem.FILE)))
    component.shared_record(builder, x, "sm", STATE_FIELDS)
    component.shared_cell(builder, x, "chg", "ev_cb_t")
    record(builder, x, "smc", COMPONENT_FIELDS)
    # the controls as `sm_new` makes them under the state's writer
    x.append(
        builder.let(
            "smctl_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(n, builder.use(t)) for n, t in COMPONENT_FIELDS[:3]]),
            ),
        )
    )
    for name, text in TEXTS.items():
        k.text(x, name, text)
    v = builder.use
    f = k.f64

    def lib(name):
        return lambda fn, *args: k.lib(name, fn, *args)

    J, S, U, C, R, SP, F, T, M = (
        lib(n)
        for n in [
            "json",
            "state",
            "ui",
            "canvas",
            "rec",
            "spline",
            "fit",
            "types",
            "math",
        ]
    )

    def ts(name):
        return k.sconst(name)

    def sm(name):
        return builder.field(v("sm"), name)

    def with_fit(id_, kind, *body_):
        """A statement running `body_` with `fa` a borrow (`kind`: ref or mut) of the fit of stroke `id_` (one the
        order lists is in the map: a missing one traps)."""
        return with_entry(builder, k, sm("fits"), id_, "fa", kind, "fit", *body_)

    def at(vec_, name, i):
        """The place of the field `name` of element `i` of the vec `vec_` (a track, a stroke's points)."""
        return builder.field(k.m(vec_, "at", i), name)

    # The amount of entry `id` of the section `sec` (the strokes' or the layer's), none when it has none.
    k.dep(
        x,
        "sm_entry_in",
        ["sm", "sec", "id"],
        ["sm_ref", "sec_t", "t_i32"],
        "opt_f64_t",
        builder.match_of(
            S("st_get", sm("st"), v("sec"), v("id")),
            "text",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.let("p", J("jp_new", v("text"))),
                    builder.let("a", f(0)),
                    *read_object(
                        k,
                        builder,
                        J,
                        v("p"),
                        [
                            (
                                ts("k_a"),
                                [
                                    expect(
                                        k,
                                        builder,
                                        v("p"),
                                        "number",
                                        builder.module_builder.set(v("a"), J("jr_num", v("ev"))),
                                    )
                                ],
                            )
                        ],
                    ),
                    k.ret(k.call("opt_f64_some", v("a"))),
                ),
            ),
            entry("none", k.ret(k.call("opt_f64_none"))),
        ),
    )
    # The layer's own amount (its section's one entry), the default when it has none.
    k.dep(
        x,
        "sm_layer",
        ["sm"],
        ["sm_ref"],
        "t_f64",
        builder.return_(
            builder.match_of(
                k.call("sm_entry_in", v("sm"), sm("lsec"), k.i32(0)),
                "shared",
                None,
                entry("some", v("shared")),
                entry("none", f(DEFAULT_AMOUNT)),
            )
        ),
    )
    # The amount stroke `id` is fitted with: its own, else the layer's.
    k.dep(
        x,
        "sm_amount",
        ["sm", "id"],
        ["sm_ref", "t_i32"],
        "t_f64",
        builder.return_(
            builder.match_of(
                k.call("sm_entry_in", v("sm"), sm("sec"), v("id")),
                "own",
                None,
                entry("some", v("own")),
                entry("none", k.call("sm_layer", v("sm"))),
            )
        ),
    )
    k.dep(
        x,
        "sm_put_in",
        ["sm", "sec", "id", "amount"],
        ["sm_mut", "sec_t", "t_i32", "t_f64"],
        "t_void",
        builder.sequence(
            builder.let("w", J("jw_new", k.call("bytes_new", builder.tuple()))),
            J("jw_object_begin", v("w")),
            J("jw_key", v("w"), ts("k_a")),
            J("jw_num", v("w"), v("amount")),
            J("jw_object_end", v("w")),
            S("st_put", sm("st"), v("sec"), v("id"), written(builder, v("w"))),
        ),
    )

    def or0(opt):
        """A recorded field's value, 0 where the device gave none."""
        return builder.match_of(opt, "__f", None, entry("some", v("__f")), entry("none", f(0)))

    def nch():
        """The channel count: the map's length (the selectors the fits' channels read)."""
        return k.num(builder.field(sm("map"), "len"), "t_usize")

    def widget_el(name):
        """A range control's input element (`amount_in`, `own_in`) as a reference."""
        return builder.module_builder.as_(sm(name), k.lo("input_ref"))

    # The controls show the layer's amount and the selected stroke's.
    k.dep(
        x,
        "sm_show",
        ["sm"],
        ["sm_ref"],
        "t_void",
        builder.sequence(
            U("set_value", widget_el("amount_in"), k.call("sm_layer", v("sm"))),
            builder.match_of(
                sm("selected"),
                "s",
                None,
                entry(
                    "some",
                    U(
                        "set_value",
                        widget_el("own_in"),
                        k.call("sm_amount", v("sm"), v("s")),
                    ),
                ),
                entry(
                    "none",
                    U("set_value", widget_el("own_in"), k.call("sm_layer", v("sm"))),
                ),
            ),
        ),
    )
    k.dep(
        x,
        "sm_select",
        ["sm", "id"],
        ["sm_mut", "opt_i32_t"],
        "t_void",
        builder.sequence(k.set(sm("selected"), v("id")), k.call("sm_show", v("sm"))),
    )
    # The controls' handlers: the layer's amount, the selected stroke's own amount, back to the shared amount.
    k.dep(
        x,
        "sm_on_amount",
        ["sm"],
        ["sm_mut"],
        "t_void",
        # the section is read before the call (as in sm_on_own): a call's arguments coexist, so `sm.lsec` beside
        # `sm` borrowed mutably is refused
        builder.sequence(
            builder.let("ls", sm("lsec")),
            k.call(
                "sm_put_in",
                v("sm"),
                v("ls"),
                k.i32(0),
                U("value", widget_el("amount_in")),
            ),
        ),
    )
    k.dep(
        x,
        "sm_on_own",
        ["sm"],
        ["sm_mut"],
        "t_void",
        builder.match_of(
            sm("selected"),
            "s",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.let("ss", sm("sec")),
                    k.call(
                        "sm_put_in",
                        v("sm"),
                        v("ss"),
                        v("s"),
                        U("value", widget_el("own_in")),
                    ),
                ),
            ),
            entry("none", builder.sequence()),
        ),
    )
    k.dep(
        x,
        "sm_on_shared",
        ["sm"],
        ["sm_mut"],
        "t_void",
        builder.match_of(
            sm("selected"),
            "s",
            None,
            entry("some", S("st_del", sm("st"), sm("sec"), v("s"))),
            entry("none", builder.sequence()),
        ),
    )
    # The controls' closures (editor-ui's `ev_cb`): each captures the layer and the editor's callable, runs its
    # handler (the state's writer held), then the editor's `changed` with the event (the state released: the editor
    # reads the layer again).
    for name, handler in [
        ("amount_make", "sm_on_amount"),
        ("own_make", "sm_on_own"),
        ("shared_make", "sm_on_shared"),
    ]:
        cap = builder.field(builder.use("self"), "sm")
        chg = builder.field(builder.use("self"), "chg")
        x.append(
            builder.let(
                name,
                builder.field(
                    builder.call(
                        builder.field(builder.use("closure"), "new"),
                        builder.record(
                            entry("callable", builder.use("ev_cb_t")),
                            entry(
                                "capture",
                                builder.record(entry("sm", builder.use("sm_t")), entry("chg", builder.use("chg_t"))),
                            ),
                            entry(
                                "body",
                                builder.stage(
                                    builder.sequence(
                                        builder.sequence(
                                            *component.guarded(builder, k, "sm", cap, "sm"), k.call(handler, v("sm"))
                                        ),
                                        component.notify(
                                            builder, k, "chg", chg, k.m(builder.use("arg"), "move", builder.tuple())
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

    def closure(name):
        """An owned closure owning a share of the layer's state and of the editor's callable (in `sm_new`)."""
        return component.notifying_closure(builder, k, name, "sm")

    k.dep(
        x,
        "sm_new",
        ["st", "key", "layer_key", "map", "parent", "changed"],
        ["st_sref", "str_t", "str_t", "ssels_t", "node_ref", "ev_cb_t"],
        "smc_t",
        builder.sequence(
            builder.let("sec", S("st_section", v("st"), v("key"))),
            builder.let("lsec", S("st_section", v("st"), v("layer_key"))),
            # the controls' rows and inputs (the state owns the inputs; their listeners come after the state)
            *[
                stmt
                for name, text in [("amount_in", "t_amount"), ("own_in", "t_own")]
                for stmt in [
                    builder.let("row", U("row", v("parent"), ts(text))),
                    builder.let(
                        name,
                        U(
                            "input_range",
                            v("row"),
                            f(0),
                            f(10),
                            f(0.05),
                            f(DEFAULT_AMOUNT),
                        ),
                    ),
                ]
            ],
            builder.let("chg_o", component.shared_value(builder, k, "chg", k.m(v("changed"), "move", builder.tuple()))),
            builder.let(
                "sm_o",
                component.shared_new(
                    builder,
                    k,
                    "sm",
                    [
                        # the component is an owner of the shared store
                        ("st", S("st_share", v("st"))),
                        ("sec", v("sec")),
                        ("lsec", v("lsec")),
                        ("map", k.m(v("map"), "move", builder.tuple())),
                        ("fits", k.call("fits_new", builder.tuple())),
                        ("selected", k.call("opt_i32_none")),
                        ("amount_in", k.m(v("amount_in"), "move", builder.tuple())),
                        ("own_in", k.m(v("own_in"), "move", builder.tuple())),
                        ("stamp", k.i32(0)),
                        ("track", F("track_new")),
                        ("speeds", k.call("f64s_new", builder.tuple())),
                    ],
                ),
            ),
            # the controls' listeners and the button, each with a closure sharing the state (the inputs reached under
            # the state's writer, which ends with the block), then the component record once
            builder.let(
                "ctl",
                component.made_under(
                    builder,
                    k,
                    "sm",
                    v("sm_o"),
                    "sm",
                    "smctl_t",
                    [n for n, _ in COMPONENT_FIELDS[:3]],
                    *[
                        builder.let(ctl, U("listen_input", sm(name), closure(make)))
                        for ctl, name, make in [
                            ("amount_l", "amount_in", "amount_make"),
                            ("own_l", "own_in", "own_make"),
                        ]
                    ],
                    builder.let("shared_b", U("button", v("parent"), ts("t_shared"), closure("shared_make"))),
                ),
            ),
            builder.return_(
                k.call(
                    "smc_make",
                    builder.record(
                        *[entry(c, builder.field(v("ctl"), c)) for c in ["amount_l", "own_l", "shared_b"]],
                        entry("state", k.m(v("sm_o"), "move", builder.tuple())),
                        entry("chg", k.m(v("chg_o"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    k.dep(
        x,
        "sm_has",
        ["sm", "id"],
        ["sm_ref", "t_i32"],
        "t_bool",
        builder.return_(
            builder.match_of(
                k.m(sm("fits"), "index_of", v("id")),
                "_",
                None,
                entry("some", k.b(True)),
                entry("none", k.b(False)),
            )
        ),
    )
    # The track of the stroke `s`: its time, position and, per selector of the map, the field or the speed (the
    # speeds come from the track once its positions and times are in).
    k.dep(
        x,
        "sm_track",
        ["sm", "s"],
        ["sm_mut", "stroke_ref"],
        "t_void",
        builder.sequence(
            builder.let("track", k.mut(sm("track"), "track")),
            builder.let("speeds", k.mut(sm("speeds"), "f64s")),
            builder.let("points", k.ref(builder.field(v("s"), "points"), "points")),
            k.m(v("track"), "clear", builder.tuple()),
            builder.let("n", k.num(builder.field(v("points"), "len"), "t_usize")),
            k.for_(
                "j",
                k.num(0, "t_usize"),
                v("n"),
                "samples",
                builder.let("cs", k.call("f64s_new", builder.tuple())),
                k.for_(
                    "c",
                    k.num(0, "t_usize"),
                    nch(),
                    "chs",
                    k.m(
                        v("cs"),
                        "push",
                        builder.match_of(
                            k.m(sm("map"), "at", v("c")),
                            "_",
                            None,
                            entry("speed", f(0)),
                            *[
                                entry(
                                    name,
                                    or0(
                                        R(
                                            "rec_stroke_channel",
                                            v("s"),
                                            constant(builder, k, "pchan", name),
                                            v("j"),
                                        )
                                    ),
                                )
                                for name in SELECTORS[1:]
                            ],
                        ),
                    ),
                ),
                k.m(
                    v("track"),
                    "push",
                    k.call(
                        "tsample_make",
                        builder.record(
                            # the sample's time and position, 0 where the device gave none
                            *[entry(c, or0(at(v("points"), c, v("j")))) for c in ["t", "x", "y"]],
                            entry("c", k.m(v("cs"), "move", builder.tuple())),
                        ),
                    ),
                ),
            ),
            F("fit_speeds", v("track"), v("speeds")),
            k.for_(
                "j",
                k.num(0, "t_usize"),
                v("n"),
                "speeds",
                k.for_(
                    "c",
                    k.num(0, "t_usize"),
                    nch(),
                    "chs",
                    builder.match_of(
                        k.m(sm("map"), "at", v("c")),
                        "_",
                        None,
                        entry(
                            "speed",
                            k.set(
                                k.m(at(v("track"), "c", v("j")), "at", v("c")),
                                k.m(v("speeds"), "at", v("j")),
                            ),
                        ),
                        *[entry(name, builder.sequence()) for name in SELECTORS[1:]],
                    ),
                ),
            ),
        ),
    )
    k.dep(
        x,
        "sm_sync",
        ["sm", "rec"],
        ["sm_mut", "rc_ref"],
        "t_void",
        builder.sequence(
            S("st_changed_clear", sm("st"), sm("sec")),
            # fits of strokes no longer recorded go (from the end: the positions shift)
            builder.sequence(
                builder.let("fits", k.mut(sm("fits"), "fits")),
                builder.let("i", k.num(builder.field(v("fits"), "len"), "t_usize")),
                k.loop(
                    "gone",
                    k.if_(k.le(v("i"), builder.number(0)), k.brk("gone")),
                    builder.module_builder.set(v("i"), k.sub(v("i"), builder.number(1))),
                    builder.let("gid", k.m(v("fits"), "id_at", v("i"))),
                    k.if_(
                        k.not_(R("rec_has", v("rec"), v("gid"))),
                        builder.sequence(builder.let("was", k.m(v("fits"), "remove", v("gid")))),
                    ),
                ),
            ),
            k.for_(
                "r",
                k.num(0, "t_usize"),
                R("rec_count", v("rec")),
                "strokes",
                builder.let("id", R("rec_id", v("rec"), v("r"))),
                builder.let("amount", k.call("sm_amount", v("sm"), v("id"))),
                k.if_(
                    k.not_(k.call("sm_has", v("sm"), v("id"))),
                    k.m(
                        sm("fits"),
                        "put",
                        builder.tuple(
                            v("id"),
                            k.call(
                                "fit_make",
                                builder.record(
                                    entry("id", v("id")),
                                    entry("raw_stamp", k.call("opt_i32_none")),
                                    entry("stamp", k.i32(0)),
                                    entry("amount", f(0)),
                                    entry("sp", SP("sp_new", nch())),
                                    entry("segs", SP("segs_new")),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let("rs", R("rec_stamp", v("rec"), v("r"))),
                # the fit is borrowed in short blocks: the track is made between them through `sm` itself
                with_fit(
                    v("id"),
                    "ref",
                    builder.match_of(
                        builder.field(v("fa"), "raw_stamp"),
                        "frs",
                        None,
                        entry(
                            "some",
                            k.if_(
                                k.and_(
                                    k.eq(v("frs"), v("rs")),
                                    k.eq(builder.field(v("fa"), "amount"), v("amount")),
                                ),
                                k.cont("strokes"),
                            ),
                        ),
                        entry("none", builder.sequence()),
                    ),
                ),
                builder.match_of(
                    k.m(builder.field(v("rec"), "strokes"), "get", v("id")),
                    "spl",
                    None,
                    entry(
                        "some",
                        k.call(
                            "sm_track",
                            v("sm"),
                            k.ref(k.at(v("spl"), 0), "stroke"),
                        ),
                    ),
                    entry("none", trap(builder)),
                ),
                k.set(sm("stamp"), k.add(sm("stamp"), builder.number(1))),
                with_fit(
                    v("id"),
                    "mut",
                    k.set(builder.field(v("fa"), "raw_stamp"), k.call("opt_i32_some", v("rs"))),
                    k.set(builder.field(v("fa"), "amount"), v("amount")),
                    F(
                        "fit_spline",
                        sm("track"),
                        nch(),
                        v("amount"),
                        builder.field(v("fa"), "sp"),
                    ),
                    SP("sp_prepare", builder.field(v("fa"), "sp"), builder.field(v("fa"), "segs")),
                    k.set(builder.field(v("fa"), "stamp"), sm("stamp")),
                ),
            ),
            k.call("sm_show", v("sm")),
        ),
    )
    k.dep(
        x,
        "sm_count",
        ["sm"],
        ["sm_ref"],
        "t_usize",
        builder.return_(k.val(builder.field(sm("fits"), "len"), "t_usize")),
    )
    k.dep(x, "sm_nch", ["sm"], ["sm_ref"], "t_usize", builder.return_(nch()))
    k.dep(
        x,
        "sm_id",
        ["sm", "i"],
        ["sm_ref", "t_usize"],
        "t_i32",
        builder.return_(k.m(sm("fits"), "id_at", v("i"))),
    )
    k.dep(
        x,
        "sm_stamp",
        ["sm", "i"],
        ["sm_ref", "t_usize"],
        "t_i32",
        with_fit(k.m(sm("fits"), "id_at", v("i")), "ref", k.ret(k.val(builder.field(v("fa"), "stamp"), "t_i32"))),
    )
    k.dep(
        x,
        "sm_draw",
        ["sm", "cv", "alpha"],
        ["sm_ref", "cv_sref", "t_f64"],
        "t_void",
        builder.sequence(
            C(
                "cv_style",
                v("cv"),
                white(builder, k, v("alpha")),
                f(1.5),
                constant(builder, k, "cblend", "normal"),
            ),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                k.call("sm_count", v("sm")),
                "fits",
                with_fit(
                    k.m(sm("fits"), "id_at", v("i")),
                    "ref",
                    builder.let("segs", k.ref(builder.field(v("fa"), "segs"), "segs")),
                    draw_segs(builder, k, SP, C, v("cv"), v("segs")),
                ),
                C("cv_stroke", v("cv")),
            ),
        ),
    )
    k.dep(
        x,
        "sm_stale",
        ["sm", "rec"],
        ["sm_mut", "rc_ref"],
        "t_void",
        builder.sequence(
            builder.let("i", k.num(0, "t_usize")),
            k.loop(
                "entries",
                k.if_(k.ge(v("i"), S("st_count", sm("st"), sm("sec"))), k.brk("entries")),
                builder.let("id", S("st_id_at", sm("st"), sm("sec"), v("i"))),
                k.if_(
                    k.not_(R("rec_has", v("rec"), v("id"))),
                    S("st_del", sm("st"), sm("sec"), v("id")),
                    k.cont("entries"),
                ),
                builder.module_builder.set(v("i"), k.add(v("i"), builder.number(1))),
            ),
        ),
    )
    k.finish(x)
    return library(builder, x, TYPE_EXPORTS, EXPORTS)
