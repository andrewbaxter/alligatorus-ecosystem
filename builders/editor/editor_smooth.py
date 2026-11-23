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
    import_names,
    vec,
    with_entry,
)
from ..eco_mb import entry
from .editor_json import expect, read_object, written
from .vector_spline import draw_segments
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
SELECTORS = ["speed"] + [editor_record.CHANNEL_VARIANTS[channel] for channel in editor_record.CHANNELS]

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
] + ["ssel_" + selector for selector in SELECTORS]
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


SPLINE_TYPES = [prefix + "_" + part for prefix in ["spline", "segs"] for part in ["t", "ref", "mut"]]
FIT_TYPES = ["track_" + part for part in ["t", "ref", "mut"]] + ["tsample_make"]


def module(builder):
    kit = component.StateKit(builder, "sm", [name for name in EXPORTS if name != "sm_new"])
    statements = []
    kit.bind(statements)
    imports(
        builder,
        statements,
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
    import_names(builder, statements, "types", editor_types.EXPORTS)
    import_names(builder, statements, "ui", UI_TYPES)
    import_names(builder, statements, "canvas", ["cv_sref"])
    import_names(
        builder,
        statements,
        "rec",
        ["rc_ref", "stroke_ref", "points_ref", "pchan_t"] + ["pchan_" + selector for selector in SELECTORS[1:]],
    )
    enum(builder, statements, "ssel", SELECTORS)
    vec(builder, statements, "ssels", "ssel_t")
    import_names(builder, statements, "state", ["st_t", "st_sref", "sec_t"])
    import_names(builder, statements, "spline", SPLINE_TYPES)
    import_names(builder, statements, "fit", FIT_TYPES)
    record(
        builder,
        statements,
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
    vec(builder, statements, "fits", "fit_t", library="idmap")
    statements.append(builder.let("shared", builder.import_local("shared", "shared-llvm.atz")))
    statements.append(builder.let("cell", builder.import_local("cell", "cell-llvm.atz")))
    statements.append(builder.let("mem", builder.import_local("mem", editor_mem.FILE)))
    component.shared_record(builder, statements, "sm", STATE_FIELDS)
    component.shared_cell(builder, statements, "chg", "ev_cb_t")
    record(builder, statements, "smc", COMPONENT_FIELDS)
    # the controls as `sm_new` makes them under the state's writer
    statements.append(
        builder.let(
            "smctl_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(name, builder.use(type_name)) for name, type_name in COMPONENT_FIELDS[:3]]),
            ),
        )
    )
    for name, text in TEXTS.items():
        kit.text(statements, name, text)
    use = builder.use
    f64 = kit.f64

    def library_call(name):
        return lambda function, *arguments: kit.lib(name, function, *arguments)

    json_call, state_call, ui_call, canvas_call, recorder_call, spline_call, fit_call, types_call, math_call = (
        library_call(name)
        for name in [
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

    def text_string(name):
        return kit.sconst(name)

    def smooth_field(name):
        return builder.field(use("sm"), name)

    def with_fit(id_, kind, *body_):
        """A statement running `body_` with `fa` a borrow (`kind`: ref or mut) of the fit of stroke `id_` (one the
        order lists is in the map: a missing one traps)."""
        return with_entry(builder, kit, smooth_field("fits"), id_, "fa", kind, "fit", *body_)

    def at(elements, name, i):
        """The place of the field `name` of element `i` of the vec `vec_` (a track, a stroke's points)."""
        return builder.field(kit.m(elements, "at", i), name)

    # The amount of entry `id` of the section `sec` (the strokes' or the layer's), none when it has none.
    kit.dep(
        statements,
        "sm_entry_in",
        ["sm", "sec", "id"],
        ["sm_ref", "sec_t", "t_i32"],
        "opt_f64_t",
        builder.match_of(
            state_call("st_get", smooth_field("st"), use("sec"), use("id")),
            "text",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.let("p", json_call("jp_new", use("text"))),
                    builder.let("a", f64(0)),
                    *read_object(
                        kit,
                        builder,
                        json_call,
                        use("p"),
                        [
                            (
                                text_string("k_a"),
                                [
                                    expect(
                                        kit,
                                        builder,
                                        use("p"),
                                        "number",
                                        builder.module_builder.set(use("a"), json_call("jr_num", use("ev"))),
                                    )
                                ],
                            )
                        ],
                    ),
                    kit.ret(kit.call("opt_f64_some", use("a"))),
                ),
            ),
            entry("none", kit.ret(kit.call("opt_f64_none"))),
        ),
    )
    # The layer's own amount (its section's one entry), the default when it has none.
    kit.dep(
        statements,
        "sm_layer",
        ["sm"],
        ["sm_ref"],
        "t_f64",
        builder.return_(
            builder.match_of(
                kit.call("sm_entry_in", use("sm"), smooth_field("lsec"), kit.i32(0)),
                "shared",
                None,
                entry("some", use("shared")),
                entry("none", f64(DEFAULT_AMOUNT)),
            )
        ),
    )
    # The amount stroke `id` is fitted with: its own, else the layer's.
    kit.dep(
        statements,
        "sm_amount",
        ["sm", "id"],
        ["sm_ref", "t_i32"],
        "t_f64",
        builder.return_(
            builder.match_of(
                kit.call("sm_entry_in", use("sm"), smooth_field("sec"), use("id")),
                "own",
                None,
                entry("some", use("own")),
                entry("none", kit.call("sm_layer", use("sm"))),
            )
        ),
    )
    kit.dep(
        statements,
        "sm_put_in",
        ["sm", "sec", "id", "amount"],
        ["sm_mut", "sec_t", "t_i32", "t_f64"],
        "t_void",
        builder.sequence(
            builder.let("w", json_call("jw_new", kit.call("bytes_new", builder.tuple()))),
            json_call("jw_object_begin", use("w")),
            json_call("jw_key", use("w"), text_string("k_a")),
            json_call("jw_num", use("w"), use("amount")),
            json_call("jw_object_end", use("w")),
            state_call("st_put", smooth_field("st"), use("sec"), use("id"), written(builder, use("w"))),
        ),
    )

    def or_zero(option):
        """A recorded field's value, 0 where the device gave none."""
        return builder.match_of(option, "__f", None, entry("some", use("__f")), entry("none", f64(0)))

    def channel_count():
        """The channel count: the map's length (the selectors the fits' channels read)."""
        return kit.num(builder.field(smooth_field("map"), "len"), "t_usize")

    def widget_element(name):
        """A range control's input element (`amount_in`, `own_in`) as a reference."""
        return builder.module_builder.as_(smooth_field(name), kit.lo("input_ref"))

    # The controls show the layer's amount and the selected stroke's.
    kit.dep(
        statements,
        "sm_show",
        ["sm"],
        ["sm_ref"],
        "t_void",
        builder.sequence(
            ui_call("set_value", widget_element("amount_in"), kit.call("sm_layer", use("sm"))),
            builder.match_of(
                smooth_field("selected"),
                "s",
                None,
                entry(
                    "some",
                    ui_call(
                        "set_value",
                        widget_element("own_in"),
                        kit.call("sm_amount", use("sm"), use("s")),
                    ),
                ),
                entry(
                    "none",
                    ui_call("set_value", widget_element("own_in"), kit.call("sm_layer", use("sm"))),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "sm_select",
        ["sm", "id"],
        ["sm_mut", "opt_i32_t"],
        "t_void",
        builder.sequence(kit.set(smooth_field("selected"), use("id")), kit.call("sm_show", use("sm"))),
    )
    # The controls' handlers: the layer's amount, the selected stroke's own amount, back to the shared amount.
    kit.dep(
        statements,
        "sm_on_amount",
        ["sm"],
        ["sm_mut"],
        "t_void",
        # the section is read before the call (as in sm_on_own): a call's arguments coexist, so `sm.lsec` beside
        # `sm` borrowed mutably is refused
        builder.sequence(
            builder.let("ls", smooth_field("lsec")),
            kit.call(
                "sm_put_in",
                use("sm"),
                use("ls"),
                kit.i32(0),
                ui_call("value", widget_element("amount_in")),
            ),
        ),
    )
    kit.dep(
        statements,
        "sm_on_own",
        ["sm"],
        ["sm_mut"],
        "t_void",
        builder.match_of(
            smooth_field("selected"),
            "s",
            None,
            entry(
                "some",
                builder.sequence(
                    builder.let("ss", smooth_field("sec")),
                    kit.call(
                        "sm_put_in",
                        use("sm"),
                        use("ss"),
                        use("s"),
                        ui_call("value", widget_element("own_in")),
                    ),
                ),
            ),
            entry("none", builder.sequence()),
        ),
    )
    kit.dep(
        statements,
        "sm_on_shared",
        ["sm"],
        ["sm_mut"],
        "t_void",
        builder.match_of(
            smooth_field("selected"),
            "s",
            None,
            entry("some", state_call("st_del", smooth_field("st"), smooth_field("sec"), use("s"))),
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
        capture = builder.field(builder.use("self"), "sm")
        change = builder.field(builder.use("self"), "chg")
        statements.append(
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
                                            *component.guarded(builder, kit, "sm", capture, "sm"),
                                            kit.call(handler, use("sm")),
                                        ),
                                        component.notify(
                                            builder,
                                            kit,
                                            "chg",
                                            change,
                                            kit.m(builder.use("arg"), "move", builder.tuple()),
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
        return component.notifying_closure(builder, kit, name, "sm")

    kit.dep(
        statements,
        "sm_new",
        ["st", "key", "layer_key", "map", "parent", "changed"],
        ["st_sref", "str_t", "str_t", "ssels_t", "node_ref", "ev_cb_t"],
        "smc_t",
        builder.sequence(
            builder.let("sec", state_call("st_section", use("st"), use("key"))),
            builder.let("lsec", state_call("st_section", use("st"), use("layer_key"))),
            # the controls' rows and inputs (the state owns the inputs; their listeners come after the state)
            *[
                statement
                for name, text in [("amount_in", "t_amount"), ("own_in", "t_own")]
                for statement in [
                    builder.let("row", ui_call("row", use("parent"), text_string(text))),
                    builder.let(
                        name,
                        ui_call(
                            "input_range",
                            use("row"),
                            f64(0),
                            f64(10),
                            f64(0.05),
                            f64(DEFAULT_AMOUNT),
                        ),
                    ),
                ]
            ],
            builder.let(
                "chg_o", component.shared_value(builder, kit, "chg", kit.m(use("changed"), "move", builder.tuple()))
            ),
            builder.let(
                "sm_o",
                component.shared_new(
                    builder,
                    kit,
                    "sm",
                    [
                        # the component is an owner of the shared store
                        ("st", state_call("st_share", use("st"))),
                        ("sec", use("sec")),
                        ("lsec", use("lsec")),
                        ("map", kit.m(use("map"), "move", builder.tuple())),
                        ("fits", kit.call("fits_new", builder.tuple())),
                        ("selected", kit.call("opt_i32_none")),
                        ("amount_in", kit.m(use("amount_in"), "move", builder.tuple())),
                        ("own_in", kit.m(use("own_in"), "move", builder.tuple())),
                        ("stamp", kit.i32(0)),
                        ("track", fit_call("track_new")),
                        ("speeds", kit.call("f64s_new", builder.tuple())),
                    ],
                ),
            ),
            # the controls' listeners and the button, each with a closure sharing the state (the inputs reached under
            # the state's writer, which ends with the block), then the component record once
            builder.let(
                "ctl",
                component.made_under(
                    builder,
                    kit,
                    "sm",
                    use("sm_o"),
                    "sm",
                    "smctl_t",
                    [name for name, _ in COMPONENT_FIELDS[:3]],
                    *[
                        builder.let(control, ui_call("listen_input", smooth_field(name), closure(make)))
                        for control, name, make in [
                            ("amount_l", "amount_in", "amount_make"),
                            ("own_l", "own_in", "own_make"),
                        ]
                    ],
                    builder.let(
                        "shared_b", ui_call("button", use("parent"), text_string("t_shared"), closure("shared_make"))
                    ),
                ),
            ),
            builder.return_(
                kit.call(
                    "smc_make",
                    builder.record(
                        *[
                            entry(field, builder.field(use("ctl"), field))
                            for field in ["amount_l", "own_l", "shared_b"]
                        ],
                        entry("state", kit.m(use("sm_o"), "move", builder.tuple())),
                        entry("chg", kit.m(use("chg_o"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    kit.dep(
        statements,
        "sm_has",
        ["sm", "id"],
        ["sm_ref", "t_i32"],
        "t_bool",
        builder.return_(
            builder.match_of(
                kit.m(smooth_field("fits"), "index_of", use("id")),
                "_",
                None,
                entry("some", kit.b(True)),
                entry("none", kit.b(False)),
            )
        ),
    )
    # The track of the stroke `s`: its time, position and, per selector of the map, the field or the speed (the
    # speeds come from the track once its positions and times are in).
    kit.dep(
        statements,
        "sm_track",
        ["sm", "s"],
        ["sm_mut", "stroke_ref"],
        "t_void",
        builder.sequence(
            builder.let("track", kit.mut(smooth_field("track"), "track")),
            builder.let("speeds", kit.mut(smooth_field("speeds"), "f64s")),
            builder.let("points", kit.ref(builder.field(use("s"), "points"), "points")),
            kit.m(use("track"), "clear", builder.tuple()),
            builder.let("n", kit.num(builder.field(use("points"), "len"), "t_usize")),
            kit.for_(
                "j",
                kit.num(0, "t_usize"),
                use("n"),
                "samples",
                builder.let("cs", kit.call("f64s_new", builder.tuple())),
                kit.for_(
                    "c",
                    kit.num(0, "t_usize"),
                    channel_count(),
                    "chs",
                    kit.m(
                        use("cs"),
                        "push",
                        builder.match_of(
                            kit.m(smooth_field("map"), "at", use("c")),
                            "_",
                            None,
                            entry("speed", f64(0)),
                            *[
                                entry(
                                    name,
                                    or_zero(
                                        recorder_call(
                                            "rec_stroke_channel",
                                            use("s"),
                                            constant(builder, kit, "pchan", name),
                                            use("j"),
                                        )
                                    ),
                                )
                                for name in SELECTORS[1:]
                            ],
                        ),
                    ),
                ),
                kit.m(
                    use("track"),
                    "push",
                    kit.call(
                        "tsample_make",
                        builder.record(
                            # the sample's time and position, 0 where the device gave none
                            *[entry(field, or_zero(at(use("points"), field, use("j")))) for field in ["t", "x", "y"]],
                            entry("c", kit.m(use("cs"), "move", builder.tuple())),
                        ),
                    ),
                ),
            ),
            fit_call("fit_speeds", use("track"), use("speeds")),
            kit.for_(
                "j",
                kit.num(0, "t_usize"),
                use("n"),
                "speeds",
                kit.for_(
                    "c",
                    kit.num(0, "t_usize"),
                    channel_count(),
                    "chs",
                    builder.match_of(
                        kit.m(smooth_field("map"), "at", use("c")),
                        "_",
                        None,
                        entry(
                            "speed",
                            kit.set(
                                kit.m(at(use("track"), "c", use("j")), "at", use("c")),
                                kit.m(use("speeds"), "at", use("j")),
                            ),
                        ),
                        *[entry(name, builder.sequence()) for name in SELECTORS[1:]],
                    ),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "sm_sync",
        ["sm", "rec"],
        ["sm_mut", "rc_ref"],
        "t_void",
        builder.sequence(
            state_call("st_changed_clear", smooth_field("st"), smooth_field("sec")),
            # fits of strokes no longer recorded go (from the end: the positions shift)
            builder.sequence(
                builder.let("fits", kit.mut(smooth_field("fits"), "fits")),
                builder.let("i", kit.num(builder.field(use("fits"), "len"), "t_usize")),
                kit.loop(
                    "gone",
                    kit.if_(kit.le(use("i"), builder.number(0)), kit.brk("gone")),
                    builder.module_builder.set(use("i"), kit.sub(use("i"), builder.number(1))),
                    builder.let("gid", kit.m(use("fits"), "id_at", use("i"))),
                    kit.if_(
                        kit.not_(recorder_call("rec_has", use("rec"), use("gid"))),
                        builder.sequence(builder.let("was", kit.m(use("fits"), "remove", use("gid")))),
                    ),
                ),
            ),
            kit.for_(
                "r",
                kit.num(0, "t_usize"),
                recorder_call("rec_count", use("rec")),
                "strokes",
                builder.let("id", recorder_call("rec_id", use("rec"), use("r"))),
                builder.let("amount", kit.call("sm_amount", use("sm"), use("id"))),
                kit.if_(
                    kit.not_(kit.call("sm_has", use("sm"), use("id"))),
                    kit.m(
                        smooth_field("fits"),
                        "put",
                        builder.tuple(
                            use("id"),
                            kit.call(
                                "fit_make",
                                builder.record(
                                    entry("id", use("id")),
                                    entry("raw_stamp", kit.call("opt_i32_none")),
                                    entry("stamp", kit.i32(0)),
                                    entry("amount", f64(0)),
                                    entry("sp", spline_call("sp_new", channel_count())),
                                    entry("segs", spline_call("segs_new")),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let("rs", recorder_call("rec_stamp", use("rec"), use("r"))),
                # the fit is borrowed in short blocks: the track is made between them through `sm` itself
                with_fit(
                    use("id"),
                    "ref",
                    builder.match_of(
                        builder.field(use("fa"), "raw_stamp"),
                        "frs",
                        None,
                        entry(
                            "some",
                            kit.if_(
                                kit.and_(
                                    kit.eq(use("frs"), use("rs")),
                                    kit.eq(builder.field(use("fa"), "amount"), use("amount")),
                                ),
                                kit.cont("strokes"),
                            ),
                        ),
                        entry("none", builder.sequence()),
                    ),
                ),
                builder.match_of(
                    kit.m(builder.field(use("rec"), "strokes"), "get", use("id")),
                    "spl",
                    None,
                    entry(
                        "some",
                        kit.call(
                            "sm_track",
                            use("sm"),
                            kit.ref(kit.at(use("spl"), 0), "stroke"),
                        ),
                    ),
                    entry("none", trap(builder)),
                ),
                kit.set(smooth_field("stamp"), kit.add(smooth_field("stamp"), builder.number(1))),
                with_fit(
                    use("id"),
                    "mut",
                    kit.set(builder.field(use("fa"), "raw_stamp"), kit.call("opt_i32_some", use("rs"))),
                    kit.set(builder.field(use("fa"), "amount"), use("amount")),
                    fit_call(
                        "fit_spline",
                        smooth_field("track"),
                        channel_count(),
                        use("amount"),
                        builder.field(use("fa"), "sp"),
                    ),
                    spline_call("sp_prepare", builder.field(use("fa"), "sp"), builder.field(use("fa"), "segs")),
                    kit.set(builder.field(use("fa"), "stamp"), smooth_field("stamp")),
                ),
            ),
            kit.call("sm_show", use("sm")),
        ),
    )
    kit.dep(
        statements,
        "sm_count",
        ["sm"],
        ["sm_ref"],
        "t_usize",
        builder.return_(kit.val(builder.field(smooth_field("fits"), "len"), "t_usize")),
    )
    kit.dep(statements, "sm_nch", ["sm"], ["sm_ref"], "t_usize", builder.return_(channel_count()))
    kit.dep(
        statements,
        "sm_id",
        ["sm", "i"],
        ["sm_ref", "t_usize"],
        "t_i32",
        builder.return_(kit.m(smooth_field("fits"), "id_at", use("i"))),
    )
    kit.dep(
        statements,
        "sm_stamp",
        ["sm", "i"],
        ["sm_ref", "t_usize"],
        "t_i32",
        with_fit(
            kit.m(smooth_field("fits"), "id_at", use("i")),
            "ref",
            kit.ret(kit.val(builder.field(use("fa"), "stamp"), "t_i32")),
        ),
    )
    kit.dep(
        statements,
        "sm_draw",
        ["sm", "cv", "alpha"],
        ["sm_ref", "cv_sref", "t_f64"],
        "t_void",
        builder.sequence(
            canvas_call(
                "cv_style",
                use("cv"),
                white(builder, kit, use("alpha")),
                f64(1.5),
                constant(builder, kit, "cblend", "normal"),
            ),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                kit.call("sm_count", use("sm")),
                "fits",
                with_fit(
                    kit.m(smooth_field("fits"), "id_at", use("i")),
                    "ref",
                    builder.let("segs", kit.ref(builder.field(use("fa"), "segs"), "segs")),
                    draw_segments(builder, kit, spline_call, canvas_call, use("cv"), use("segs")),
                ),
                canvas_call("cv_stroke", use("cv")),
            ),
        ),
    )
    kit.dep(
        statements,
        "sm_stale",
        ["sm", "rec"],
        ["sm_mut", "rc_ref"],
        "t_void",
        builder.sequence(
            builder.let("i", kit.num(0, "t_usize")),
            kit.loop(
                "entries",
                kit.if_(
                    kit.ge(use("i"), state_call("st_count", smooth_field("st"), smooth_field("sec"))),
                    kit.brk("entries"),
                ),
                builder.let("id", state_call("st_id_at", smooth_field("st"), smooth_field("sec"), use("i"))),
                kit.if_(
                    kit.not_(recorder_call("rec_has", use("rec"), use("id"))),
                    state_call("st_del", smooth_field("st"), smooth_field("sec"), use("id")),
                    kit.cont("entries"),
                ),
                builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1))),
            ),
        ),
    )
    kit.finish(statements)
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
