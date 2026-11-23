"""vector-spline.atz: splines with per-node parameters, shared by the spline editor and the rasterizer so both get the
same curve (llvm target; dependencies, typed with the ecosystem's libraries).

A spline is an owned record (`spline_t`; `sp_new(nch)` makes an empty one with `nch`
channels, owned; `spline_ref`/`spline_mut` its borrow types, which every `sp_*` takes) of its channel count `nch`
and its `nodes`, a vec of node records (`node_t`; `sp.nodes.at(i)` is node `i`'s place, a borrow of the
record): the position `x`, `y`; the Bézier handles relative to the node, in (`hix`, `hiy`) and out
(`hox`, `hoy`); the time `t` (ms); `geom`, the geometry of the segment to the next node (the enumeration `geom`,
enum-llvm.atz: `geom_t`, constants `geom.line`...); and per channel the channel's value (`c`, an `f64s` of `nch`)
and the interpolation of the channel over the segment to the next node (`ci`, a vec of the enumeration `interp`,
`interp_t`; `channel_at`, `interp_at` in the builders). `geom_of_index(i)`/`sp_geom_index(g)` and
`interp_of_index(i)`/`sp_interp_index(m)` convert between the enumerations and their indices (a dropdown's;
`*_of_index` an option, enum-llvm.atz's);
`sp_geom_name(g)`/`sp_geom_of_name(s)` and `sp_interp_name(m)`/`sp_interp_of_name(s)` between them and their names (a
document's).
Counts, node, segment and channel indices are `usize`s. `sp_count(sp)` is the node count; `sp_push(sp)` (yielding
its index), `sp_insert(sp, i)` add a zeroed node (at the end, at `i`), `sp_remove(sp, i)` takes one out, `sp_clear(sp)`
all, and `sp_copy(dst, src)` makes `dst` a copy of `src` (its channel count too).


Geometry, chosen per segment: `line`; `catmull`, centripetal Catmull-Rom (through the nodes, from the neighbors);
`bezier` (the handles); `bspline`, uniform cubic B-spline (the nodes are control points: the curve passes near them);
`natural` (the C2 cubic through a run of such segments that minimizes bending, chord-length parameterized,
handle-less); `hobby` (the METAFONT/MetaPost spline through a run of such segments: tension 1, curl 1 ends,
handle-less). Every segment
compiles to one cubic Bézier: `sp_prepare(sp, segs)` fills the segments vec `segs` (`segs_t`; `segs_new()`), one
`seg` record per segment: its four control points (`x0`..`y3`) and its arc length table (`l`, an `f64s` of `SUBDIV +
1` entries). Channel interpolation, chosen per segment and channel: `step`, `linear`, `smooth` (smoothstep),
`catmull` (uniform Catmull-Rom, from the neighbors' values).

Evaluation: `sp_point(segs, i, u)` is the position and unit tangent (`pt_t`, a record `x, y, tx, ty`) at parameter
`u` of segment `i`; `sp_length(segs)` is the total arc length; `sp_sample(sp, segs, spacing, out)` fills the samples
vec `out` (`samples_t`; `samples_new()`), one `sample` record per sample: `x`, `y`, `tx`, `ty`, `s` the arc length,
`seg`, `u`, `t` and the channel values `c` (an `f64s`, the spline's `nch` of them; `sample_channel_at`), with a
sample every `spacing` along the curve (and at its end).
`sp_channel(sp, i, u, c)` is channel `c` at `u` of segment `i`.

Fitting: a recorded track is a vec (`track_t`; `track_new()`) of `tsample` records: the time `t` (ms), `x`, `y`
(mm) and the channel values `c` (an `f64s`; `track_channel_at`). `sp_speeds(track, out)` gives the track's speeds
(mm/s) per sample, for its speed channel. `sp_fit(track, nch, amount, out)`
makes the nodes of the track's first `nch` channels: the samples are smoothed with a Gaussian of `amount` mm along
the track, then simplified (Ramer-Douglas-Peucker, tolerance a quarter of `amount`, at least 0.05 mm) to the nodes of
`out` (emptied), centripetal Catmull-Rom segments with linear channels whose handles hold the Catmull-Rom tangents.

Editing: `sp_nearest_node(sp, x, y)` is the node nearest a point (an `option(usize)`, none of an empty
spline) and `sp_nearest_seg(segs, x, y)` the
segment nearest it and the parameter there, `{seg, u}` (`near_t`, a record, an option: none of an empty spline), the
parameter refined past the preparation's steps. `sp_split(sp, segs, i, u)` inserts a node on the curve at `u` of
segment `i` (a Bézier segment keeps its curve).
"""

from ..eco_mb import entry
from .component import enum, imports, record, trap, import_names, vec
from . import component, editor_types
from ..numeric import math_llvm
from ..llvm.kit import Kit, library

FILE = "vector-spline.atz"

# The fields of a point on a spline (`pt_t`): the position and the unit tangent.
POINT_FIELDS = ["x", "y", "tx", "ty"]

# The arc length table: lengths at SUBDIV + 1 evenly spaced parameters.
SUBDIVISIONS = 32
NODE_COLUMNS = ["x", "y", "hix", "hiy", "hox", "hoy", "t"]
CONTROL_COLUMNS = ["x0", "y0", "x1", "y1", "x2", "y2", "x3", "y3"]
SAMPLE_COLUMNS = ["x", "y", "tx", "ty", "s", "u", "t"]

# The geometries of a segment (enum-llvm.atz `geom`) and the interpolations of a channel over one (`interp`), in
# the order their indices (the document's, the editor's dropdowns') count.
GEOMETRIES = ["line", "catmull", "bezier", "bspline", "natural", "hobby"]
# Newton steps refining the nearest point of a segment (sp_nearest_seg) from the nearest of its SUBDIV + 1 samples
NEWTON_STEPS = 8
SQUARE_ROOT_TWO = 2**0.5
# Hobby's velocity denominator coefficients: (sqrt 5 - 1) / 2 and (3 - sqrt 5) / 2.
HOBBY_DEPARTURE_WEIGHT = (5**0.5 - 1) / 2
HOBBY_ARRIVAL_WEIGHT = (3 - 5**0.5) / 2
INTERPOLATIONS = ["step", "linear", "smooth", "catmull"]

TYPE_EXPORTS = [prefix + "_" + part for prefix in ["spline", "segs", "samples"] for part in ["t", "ref", "mut"]] + [
    "node_t",
    "node_mut",
    "geom",
    "geom_t",
    "interp",
    "interp_t",
    "pt_t",
    "near_t",
]
EXPORTS = [
    "sp_new",
    "sp_count",
    "geom_of_index",
    "sp_geom_index",
    "sp_geom_name",
    "sp_geom_of_name",
    "interp_of_index",
    "sp_interp_index",
    "sp_interp_name",
    "sp_interp_of_name",
    "sp_push",
    "sp_insert",
    "sp_remove",
    "sp_clear",
    "sp_copy",
    "segs_new",
    "samples_new",
    "sp_prepare",
    "sp_point",
    "sp_length",
    "sp_channel",
    "sp_sample",
    "sp_nearest_node",
    "sp_nearest_seg",
    "sp_split",
]


def node_at(kit, builder, spline, i):
    """Builders: the place of node `i` of the spline `sp` (a reference to the record): a borrow of the node record,
    read and assigned through its fields."""
    return kit.m(builder.field(spline, "nodes"), "at", i)


def channel_at(kit, builder, spline, i, channel):
    """Builders: the place of channel `c` of node `i` of the spline `sp` (a raw record)."""
    return kit.m(builder.field(node_at(kit, builder, spline, i), "c"), "at", channel)


def interpolation_at(kit, builder, spline, i, channel):
    """Builders: the place of the interpolation of channel `c` over the segment from node `i`."""
    return kit.m(builder.field(node_at(kit, builder, spline, i), "ci"), "at", channel)


def sample_channel_at(kit, builder, samples, j, channel):
    """Builders: the place of channel `c` of sample `j` of the samples vec `out` (and of editor-fit's track)."""
    return kit.m(builder.field(kit.m(samples, "at", j), "c"), "at", channel)


def draw_segments(builder, kit, spline_call, canvas_call, canvas, segments):
    """Builders: the statement drawing the curve of the segments `segs` on the canvas `cv` as a polyline (sixteen
    steps per segment; `SP` and `C` the spline's and the canvas's call helpers), as one path to stroke.
    """
    use = builder.use
    return kit.for_(
        "s",
        kit.num(0, "t_usize"),
        builder.field(segments, "len"),
        "segs",
        kit.for_(
            "j",
            kit.num(0, "t_usize"),
            builder.number(17),
            "steps",
            builder.let(
                "pt", spline_call("sp_point", segments, use("s"), kit.div(kit.to_f64(use("j")), builder.number(16)))
            ),
            kit.if_else(
                kit.and_(kit.eq(use("s"), builder.number(0)), kit.eq(use("j"), builder.number(0))),
                canvas_call("cv_move", canvas, builder.field(use("pt"), "x"), builder.field(use("pt"), "y")),
                canvas_call("cv_line_to", canvas, builder.field(use("pt"), "x"), builder.field(use("pt"), "y")),
            ),
        ),
    )


def module(builder):
    kit = Kit(builder)
    statements = []
    kit.bind(statements)
    imports(
        builder,
        statements,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("enum", "enum-llvm.atz"),
        ("option", "option-llvm.atz"),
        ("types", editor_types.FILE),
        ("math", math_llvm.FILE),
        ("libc", "libc-core.atz"),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    statements.append(
        builder.let(
            "pt_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(field, builder.use("t_f64")) for field in POINT_FIELDS]),
            ),
        )
    )
    # the nearest segment: its index and the parameter along it, none of an empty spline
    statements.append(
        builder.let(
            "near_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("seg", builder.use("t_usize")), entry("u", builder.use("t_f64"))),
            ),
        )
    )
    statements.append(
        builder.let("near_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("near_t")))
    )
    for f64, field in [("t", "type"), ("some", "some"), ("none", "none")]:
        statements.append(builder.let("near_opt_" + f64, builder.field(builder.use("near_opt_r"), field)))
    enum(builder, statements, "geom", GEOMETRIES)
    enum(builder, statements, "interp", INTERPOLATIONS)
    vec(builder, statements, "interps", "interp_t")
    record(
        builder,
        statements,
        "node",
        [(column, "t_f64") for column in NODE_COLUMNS] + [("geom", "geom_t"), ("c", "f64s_t"), ("ci", "interps_t")],
    )
    record(builder, statements, "seg", [(column, "t_f64") for column in CONTROL_COLUMNS] + [("l", "f64s_t")])
    record(
        builder,
        statements,
        "sample",
        [(column, "t_f64") for column in SAMPLE_COLUMNS] + [("seg", "t_usize"), ("c", "f64s_t")],
    )
    # the vecs of those (their constructors are the `*_new` dependencies below, so the vec's own is `_vnew`)
    for name, element in [("segs", "seg_t"), ("samples", "sample_t")]:
        statements.append(
            builder.let(name + "_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use(element)))
        )
        for part in ["t", "ref", "mut"]:
            statements.append(
                builder.let(
                    name + "_" + part,
                    builder.field(builder.use(name + "_r"), "type" if part == "t" else part),
                )
            )
        statements.append(builder.let(name + "_vnew", builder.field(builder.use(name + "_r"), "new")))
    vec(builder, statements, "nodes", "node_t")
    record(builder, statements, "spline", [("nodes", "nodes_t"), ("nch", "t_usize")])
    use = builder.use
    f64 = kit.f64

    def math_call(function, *arguments):
        return kit.lib("math", function, *arguments)

    def types_call(function, *arguments):
        return kit.lib("types", function, *arguments)

    def assign(name, value):
        return builder.module_builder.set(use(name), value)

    def field_of(record_value, name):
        return builder.field(record_value, name)

    def element_field(elements, name, i):
        """The place of the field `name` of element `i` of the vec `vec_` (segments, samples, track samples)."""
        return builder.field(kit.m(elements, "at", i), name)

    def node_place(spline, i):
        return node_at(kit, builder, spline, i)

    def node_field(spline, name, i):
        """The place of the field `name` of node `i` of the spline `sp`."""
        return builder.field(node_place(spline, i), name)

    def channel_place(spline, i, channel):
        return channel_at(kit, builder, spline, i, channel)

    def interpolation_place(spline, i, channel):
        return interpolation_at(kit, builder, spline, i, channel)

    def geometry_constant(name):
        """The geometry constant `name`."""
        return builder.call(kit.lo("geom_" + name), builder.tuple())

    def interpolation_constant(name):
        """The interpolation constant `name`."""
        return builder.call(kit.lo("interp_" + name), builder.tuple())

    def length_entry(segments, i, j):
        """The arc length table entry `j` of segment `i`."""
        return kit.m(element_field(segments, "l", i), "at", j)

    def zeros(name, count):
        """Statements binding `name` to a new owned `f64s` of `n` zeros (a solve's scratch)."""
        return [builder.let(name, kit.call("f64s_new", builder.tuple())), kit.m(use(name), "zeroed", count)]

    kit.dep(
        statements,
        "sp_new",
        ["nch"],
        ["t_usize"],
        "spline_t",
        builder.return_(
            kit.call(
                "spline_make",
                builder.record(entry("nodes", kit.call("nodes_new", builder.tuple())), entry("nch", use("nch"))),
            )
        ),
    )
    kit.dep(
        statements,
        "sp_count",
        ["sp"],
        ["spline_ref"],
        "t_usize",
        builder.return_(
            builder.module_builder.as_(builder.field(field_of(use("sp"), "nodes"), "len"), kit.lo("t_usize"))
        ),
    )
    # The geometries and interpolations by name (a document's), and back; an unknown name traps.
    for name, variants, constant in [
        ("geom", GEOMETRIES, geometry_constant),
        ("interp", INTERPOLATIONS, interpolation_constant),
    ]:
        for variant in variants:
            kit.text(statements, "n_%s_%s" % (name, variant), variant)
        kit.dep(
            statements,
            "sp_%s_name" % name,
            ["v"],
            [name + "_t"],
            "str_t",
            builder.return_(
                builder.match_of(
                    use("v"),
                    "_",
                    None,
                    *[entry(variant, kit.sconst("n_%s_%s" % (name, variant))) for variant in variants],
                )
            ),
        )
        kit.dep(
            statements,
            "sp_%s_of_name" % name,
            ["s"],
            ["str_t"],
            name + "_t",
            builder.sequence(
                *[
                    kit.if_(
                        kit.lib("types", "str_eq", use("s"), kit.sconst("n_%s_%s" % (name, variant))),
                        kit.ret(constant(variant)),
                    )
                    for variant in variants
                ],
                trap(builder),
            ),
        )
        kit.dep(
            statements,
            "sp_%s_index" % name,
            ["v"],
            [name + "_t"],
            "t_i32",
            builder.return_(builder.module_builder.as_(use("v"), kit.lo("t_i32"))),
        )
    # A zeroed node of the spline's channel count (owned).
    kit.dep(
        statements,
        "sp_node_new",
        ["sp"],
        ["spline_ref"],
        "node_t",
        builder.sequence(
            builder.let("cz", kit.call("f64s_new", builder.tuple())),
            builder.let("iz", kit.call("interps_new", builder.tuple())),
            kit.for_(
                "__c",
                kit.num(0, "t_usize"),
                field_of(use("sp"), "nch"),
                "chs",
                kit.m(use("cz"), "push", f64(0)),
                kit.m(use("iz"), "push", interpolation_constant("step")),
            ),
            builder.return_(
                kit.call(
                    "node_make",
                    builder.record(
                        *[entry(column, f64(0)) for column in NODE_COLUMNS],
                        entry("geom", geometry_constant("line")),
                        entry("c", kit.m(use("cz"), "move", builder.tuple())),
                        entry("ci", kit.m(use("iz"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    kit.dep(
        statements,
        "sp_push",
        ["sp"],
        ["spline_mut"],
        "t_usize",
        builder.sequence(
            builder.let("i", kit.call("sp_count", use("sp"))),
            kit.m(field_of(use("sp"), "nodes"), "push", kit.call("sp_node_new", use("sp"))),
            builder.return_(use("i")),
        ),
    )
    kit.dep(
        statements,
        "sp_insert",
        ["sp", "i"],
        ["spline_mut", "t_usize"],
        "t_void",
        kit.m(
            field_of(use("sp"), "nodes"),
            "insert",
            builder.tuple(use("i"), kit.call("sp_node_new", use("sp"))),
        ),
    )
    kit.dep(
        statements,
        "sp_remove",
        ["sp", "i"],
        ["spline_mut", "t_usize"],
        "t_void",
        # the removed node, bound so it drops (an owned temporary cannot be dropped in place)
        builder.sequence(builder.let("gone", kit.m(field_of(use("sp"), "nodes"), "remove", use("i")))),
    )
    kit.dep(
        statements,
        "sp_clear",
        ["sp"],
        ["spline_mut"],
        "t_void",
        kit.m(field_of(use("sp"), "nodes"), "clear", builder.tuple()),
    )
    kit.dep(
        statements,
        "sp_copy",
        ["dst", "src"],
        ["spline_mut", "spline_ref"],
        "t_void",
        builder.sequence(
            kit.call("sp_clear", use("dst")),
            kit.set(field_of(use("dst"), "nch"), field_of(use("src"), "nch")),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                kit.call("sp_count", use("src")),
                "nodes",
                builder.let("j", kit.call("sp_push", use("dst"))),
                *[
                    kit.set(node_field(use("dst"), column, use("j")), node_field(use("src"), column, use("i")))
                    for column in NODE_COLUMNS + ["geom"]
                ],
                kit.for_(
                    "c",
                    kit.num(0, "t_usize"),
                    field_of(use("src"), "nch"),
                    "chs",
                    kit.set(
                        channel_place(use("dst"), use("j"), use("c")), channel_place(use("src"), use("i"), use("c"))
                    ),
                    kit.set(
                        interpolation_place(use("dst"), use("j"), use("c")),
                        interpolation_place(use("src"), use("i"), use("c")),
                    ),
                ),
            ),
        ),
    )
    for name in ["segs", "samples"]:
        kit.dep(
            statements,
            name + "_new",
            [],
            [],
            name + "_t",
            builder.return_(kit.call(name + "_vnew", builder.tuple())),
        )
    # A zeroed segment (owned): its arc length table has its SUBDIV + 1 entries.
    kit.dep(
        statements,
        "seg_zero",
        [],
        [],
        "seg_t",
        builder.sequence(
            *zeros("l", builder.number(SUBDIVISIONS + 1)),
            builder.return_(
                kit.call(
                    "seg_make",
                    builder.record(
                        *[entry(column, f64(0)) for column in CONTROL_COLUMNS],
                        entry("l", kit.m(use("l"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    # The segments vec resized to `n` zeroed segments.
    kit.dep(
        statements,
        "segs_resize",
        ["segs", "n"],
        ["segs_mut", "t_usize"],
        "t_void",
        builder.sequence(
            kit.m(use("segs"), "clear", builder.tuple()),
            kit.for_("__z", kit.num(0, "t_usize"), use("n"), "zeros", kit.m(use("segs"), "push", kit.call("seg_zero"))),
        ),
    )

    # --- preparing: each segment as a cubic Bézier ---

    def set_controls(segments, i, x_controls, y_controls):
        out = []
        for j in range(4):
            out.append(kit.set(element_field(segments, "x%d" % j, i), x_controls[j]))
            out.append(kit.set(element_field(segments, "y%d" % j, i), y_controls[j]))
        return out

    def node_x(spline, i):
        return node_field(spline, "x", i)

    def node_y(spline, i):
        return node_field(spline, "y", i)

    # The centripetal Catmull-Rom segment `i` from node b to node c, with a before and d after (at the ends, the
    # reflections `sp_prepare` makes).
    kit.dep(
        statements,
        "sp_catmull",
        [point + axis for point in "abcd" for axis in "xy"] + ["segs", "i"],
        ["t_f64"] * 8 + ["segs_mut", "t_usize"],
        "t_void",
        builder.sequence(
            # knot intervals: square roots of the chords (centripetal), never zero
            builder.let(
                "d0",
                kit.fmax(
                    kit.sqrt(math_call("m_hypot", kit.sub(use("bx"), use("ax")), kit.sub(use("by"), use("ay")))),
                    builder.number(1e-6),
                ),
            ),
            builder.let(
                "d1",
                kit.fmax(
                    kit.sqrt(math_call("m_hypot", kit.sub(use("cx"), use("bx")), kit.sub(use("cy"), use("by")))),
                    builder.number(1e-6),
                ),
            ),
            builder.let(
                "d2",
                kit.fmax(
                    kit.sqrt(math_call("m_hypot", kit.sub(use("dx"), use("cx")), kit.sub(use("dy"), use("cy")))),
                    builder.number(1e-6),
                ),
            ),
            *[
                builder.let(
                    "m1" + axis,
                    kit.mul(
                        use("d1"),
                        kit.add(
                            kit.sub(
                                kit.div(kit.sub(use("b" + axis), use("a" + axis)), use("d0")),
                                kit.div(
                                    kit.sub(use("c" + axis), use("a" + axis)),
                                    kit.add(use("d0"), use("d1")),
                                ),
                            ),
                            kit.div(kit.sub(use("c" + axis), use("b" + axis)), use("d1")),
                        ),
                    ),
                )
                for axis in "xy"
            ],
            *[
                builder.let(
                    "m2" + axis,
                    kit.mul(
                        use("d1"),
                        kit.add(
                            kit.sub(
                                kit.div(kit.sub(use("c" + axis), use("b" + axis)), use("d1")),
                                kit.div(
                                    kit.sub(use("d" + axis), use("b" + axis)),
                                    kit.add(use("d1"), use("d2")),
                                ),
                            ),
                            kit.div(kit.sub(use("d" + axis), use("c" + axis)), use("d2")),
                        ),
                    ),
                )
                for axis in "xy"
            ],
            *set_controls(
                use("segs"),
                use("i"),
                [
                    use("bx"),
                    kit.add(use("bx"), kit.div(use("m1x"), builder.number(3))),
                    kit.sub(use("cx"), kit.div(use("m2x"), builder.number(3))),
                    use("cx"),
                ],
                [
                    use("by"),
                    kit.add(use("by"), kit.div(use("m1y"), builder.number(3))),
                    kit.sub(use("cy"), kit.div(use("m2y"), builder.number(3))),
                    use("cy"),
                ],
            ),
        ),
    )

    def bezier(control_0, control_1, control_2, control_3, parameter):
        complement = kit.sub(builder.number(1), parameter)
        return kit.add(
            kit.add(
                kit.mul(kit.mul(kit.mul(complement, complement), complement), control_0),
                kit.mul(kit.mul(kit.mul(builder.number(3), kit.mul(complement, complement)), parameter), control_1),
            ),
            kit.add(
                kit.mul(kit.mul(kit.mul(builder.number(3), complement), kit.mul(parameter, parameter)), control_2),
                kit.mul(kit.mul(kit.mul(parameter, parameter), parameter), control_3),
            ),
        )

    def bezier_second_derivative(control_0, control_1, control_2, control_3, parameter):
        """The second derivative: 6 ((1 - u) (c2 - 2 c1 + c0) + u (c3 - 2 c2 + c1))."""
        complement = kit.sub(builder.number(1), parameter)
        return kit.mul(
            builder.number(6),
            kit.add(
                kit.mul(complement, kit.add(kit.sub(control_2, kit.mul(builder.number(2), control_1)), control_0)),
                kit.mul(parameter, kit.add(kit.sub(control_3, kit.mul(builder.number(2), control_2)), control_1)),
            ),
        )

    def bezier_derivative(control_0, control_1, control_2, control_3, parameter):
        complement = kit.sub(builder.number(1), parameter)
        return kit.add(
            kit.add(
                kit.mul(kit.mul(builder.number(3), kit.mul(complement, complement)), kit.sub(control_1, control_0)),
                kit.mul(kit.mul(kit.mul(builder.number(6), complement), parameter), kit.sub(control_2, control_1)),
            ),
            kit.mul(kit.mul(builder.number(3), kit.mul(parameter, parameter)), kit.sub(control_3, control_2)),
        )

    # The position and unit tangent at parameter u of the prepared segment `i`.
    kit.dep(
        statements,
        "sp_point",
        ["segs", "i", "u"],
        ["segs_ref", "t_usize", "t_f64"],
        "pt_t",
        builder.sequence(
            *[builder.let(column, element_field(use("segs"), column, use("i"))) for column in CONTROL_COLUMNS],
            builder.let("px", bezier(use("x0"), use("x1"), use("x2"), use("x3"), use("u"))),
            builder.let("py", bezier(use("y0"), use("y1"), use("y2"), use("y3"), use("u"))),
            builder.let("dx", bezier_derivative(use("x0"), use("x1"), use("x2"), use("x3"), use("u"))),
            builder.let("dy", bezier_derivative(use("y0"), use("y1"), use("y2"), use("y3"), use("u"))),
            # the unit tangent (the zero vector where the derivative vanishes: coincident nodes)
            builder.let("dl", math_call("m_hypot", use("dx"), use("dy"))),
            builder.let("nl", kit.if_else(kit.gt(use("dl"), builder.number(0)), use("dl"), f64(1))),
            builder.return_(
                kit.make(
                    "pt_t",
                    x=use("px"),
                    y=use("py"),
                    tx=kit.div(use("dx"), use("nl")),
                    ty=kit.div(use("dy"), use("nl")),
                )
            ),
        ),
    )
    # The arc length table of the prepared segment `i`.
    kit.dep(
        statements,
        "sp_measure",
        ["segs", "i"],
        ["segs_mut", "t_usize"],
        "t_void",
        builder.sequence(
            builder.let("acc", f64(0)),
            builder.let("px", element_field(use("segs"), "x0", use("i"))),
            builder.let("py", element_field(use("segs"), "y0", use("i"))),
            kit.set(length_entry(use("segs"), use("i"), builder.number(0)), f64(0)),
            kit.for_(
                "j",
                kit.num(1, "t_usize"),
                builder.number(SUBDIVISIONS + 1),
                "steps",
                builder.let(
                    "pt",
                    kit.call(
                        "sp_point",
                        use("segs"),
                        use("i"),
                        kit.div(kit.to_f64(use("j")), builder.number(SUBDIVISIONS)),
                    ),
                ),
                builder.let("qx", builder.field(use("pt"), "x")),
                builder.let("qy", builder.field(use("pt"), "y")),
                assign(
                    "acc",
                    kit.add(
                        use("acc"),
                        math_call("m_hypot", kit.sub(use("qx"), use("px")), kit.sub(use("qy"), use("py"))),
                    ),
                ),
                assign("px", use("qx")),
                assign("py", use("qy")),
                kit.set(length_entry(use("segs"), use("i"), use("j")), use("acc")),
            ),
        ),
    )

    def scratch(name, j):
        """The solve's scratch column `name` at `j`."""
        return kit.m(use(name), "at", j)

    # The natural spline through the nodes from..to (a run of natural segments): second derivatives by the Thomas
    # algorithm over chord-length knots, then each segment's Bézier.
    kit.dep(
        statements,
        "sp_natural",
        ["sp", "segs", "from", "to"],
        ["spline_ref", "segs_mut", "t_usize", "t_usize"],
        "t_void",
        builder.sequence(
            builder.let("n", kit.sub(use("to"), use("from"))),
            # per node j: h (chord to the next), mx, my (second derivatives), c' and dx', dy' of the elimination
            *[
                statement
                for name in ["h", "mx", "my", "cp", "dpx", "dpy"]
                for statement in zeros(name, kit.add(use("n"), builder.number(1)))
            ],
            kit.for_(
                "j",
                kit.num(0, "t_usize"),
                use("n"),
                "chords",
                builder.let("ia", kit.add(use("from"), use("j"))),
                builder.let("ib", kit.add(use("ia"), builder.number(1))),
                kit.set(
                    scratch("h", use("j")),
                    kit.fmax(
                        math_call(
                            "m_hypot",
                            kit.sub(node_x(use("sp"), use("ib")), node_x(use("sp"), use("ia"))),
                            kit.sub(node_y(use("sp"), use("ib")), node_y(use("sp"), use("ia"))),
                        ),
                        builder.number(1e-6),
                    ),
                ),
            ),
            # forward elimination over the interior nodes 1..n-1 (the ends' second derivatives are 0)
            kit.for_(
                "j",
                kit.num(1, "t_usize"),
                use("n"),
                "fwd",
                builder.let("hp", scratch("h", kit.sub(use("j"), builder.number(1)))),
                builder.let("hn", scratch("h", use("j"))),
                builder.let("ip", kit.sub(kit.add(use("from"), use("j")), builder.number(1))),
                builder.let("ic", kit.add(use("from"), use("j"))),
                builder.let("inx", kit.add(kit.add(use("from"), use("j")), builder.number(1))),
                builder.let("diag", kit.mul(builder.number(2), kit.add(use("hp"), use("hn")))),
                builder.let(
                    "cprev",
                    kit.if_else(
                        kit.gt(use("j"), builder.number(1)),
                        builder.module_builder.as_(
                            scratch("cp", kit.sub(use("j"), builder.number(1))), kit.lo("t_f64")
                        ),
                        f64(0),
                    ),
                ),
                builder.let("den", kit.sub(use("diag"), kit.mul(use("hp"), use("cprev")))),
                kit.set(scratch("cp", use("j")), kit.div(use("hn"), use("den"))),
                *[
                    builder.sequence(
                        builder.let(
                            "rhs" + axis,
                            kit.mul(
                                builder.number(6),
                                kit.sub(
                                    kit.div(
                                        kit.sub(
                                            node_field(use("sp"), axis, use("inx")),
                                            node_field(use("sp"), axis, use("ic")),
                                        ),
                                        use("hn"),
                                    ),
                                    kit.div(
                                        kit.sub(
                                            node_field(use("sp"), axis, use("ic")),
                                            node_field(use("sp"), axis, use("ip")),
                                        ),
                                        use("hp"),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "dprev" + axis,
                            kit.if_else(
                                kit.gt(use("j"), builder.number(1)),
                                builder.module_builder.as_(
                                    scratch("dp" + axis, kit.sub(use("j"), builder.number(1))), kit.lo("t_f64")
                                ),
                                f64(0),
                            ),
                        ),
                        kit.set(
                            scratch("dp" + axis, use("j")),
                            kit.div(
                                kit.sub(use("rhs" + axis), kit.mul(use("hp"), use("dprev" + axis))),
                                use("den"),
                            ),
                        ),
                    )
                    for axis in "xy"
                ],
            ),
            # back substitution
            builder.let("jb", kit.sub(use("n"), builder.number(1))),
            kit.loop(
                "back",
                kit.if_(kit.lt(use("jb"), builder.number(1)), kit.brk("back")),
                *[
                    kit.set(
                        scratch("m" + axis, use("jb")),
                        kit.sub(
                            scratch("dp" + axis, use("jb")),
                            kit.mul(
                                scratch("cp", use("jb")),
                                scratch("m" + axis, kit.add(use("jb"), builder.number(1))),
                            ),
                        ),
                    )
                    for axis in "xy"
                ],
                assign("jb", kit.sub(use("jb"), builder.number(1))),
            ),
            # each segment's Bézier: the end derivatives of its cubic
            kit.for_(
                "j",
                kit.num(0, "t_usize"),
                use("n"),
                "segs",
                builder.let("h", scratch("h", use("j"))),
                builder.let("ia", kit.add(use("from"), use("j"))),
                builder.let("ib", kit.add(use("ia"), builder.number(1))),
                *[
                    statement
                    for axis in "xy"
                    for statement in [
                        builder.let("ma" + axis, scratch("m" + axis, use("j"))),
                        builder.let("mb" + axis, scratch("m" + axis, kit.add(use("j"), builder.number(1)))),
                        builder.let(
                            "sl" + axis,
                            kit.div(
                                kit.sub(node_field(use("sp"), axis, use("ib")), node_field(use("sp"), axis, use("ia"))),
                                use("h"),
                            ),
                        ),
                        builder.let(
                            "da" + axis,
                            kit.sub(
                                use("sl" + axis),
                                kit.div(
                                    kit.mul(
                                        use("h"),
                                        kit.add(kit.mul(builder.number(2), use("ma" + axis)), use("mb" + axis)),
                                    ),
                                    builder.number(6),
                                ),
                            ),
                        ),
                        builder.let(
                            "db" + axis,
                            kit.add(
                                use("sl" + axis),
                                kit.div(
                                    kit.mul(
                                        use("h"),
                                        kit.add(use("ma" + axis), kit.mul(builder.number(2), use("mb" + axis))),
                                    ),
                                    builder.number(6),
                                ),
                            ),
                        ),
                    ]
                ],
                *set_controls(
                    use("segs"),
                    use("ia"),
                    [
                        node_x(use("sp"), use("ia")),
                        kit.add(
                            node_x(use("sp"), use("ia")), kit.div(kit.mul(use("dax"), use("h")), builder.number(3))
                        ),
                        kit.sub(
                            node_x(use("sp"), use("ib")), kit.div(kit.mul(use("dbx"), use("h")), builder.number(3))
                        ),
                        node_x(use("sp"), use("ib")),
                    ],
                    [
                        node_y(use("sp"), use("ia")),
                        kit.add(
                            node_y(use("sp"), use("ia")), kit.div(kit.mul(use("day"), use("h")), builder.number(3))
                        ),
                        kit.sub(
                            node_y(use("sp"), use("ib")), kit.div(kit.mul(use("dby"), use("h")), builder.number(3))
                        ),
                        node_y(use("sp"), use("ib")),
                    ],
                ),
            ),
        ),
    )

    # Hobby's velocity function (tension 1): the handle length over a third of the chord, for departure angle th and
    # arrival angle ph.
    kit.dep(
        statements,
        "sp_hobby_velocity",
        ["th", "ph"],
        ["t_f64", "t_f64"],
        "t_f64",
        builder.sequence(
            builder.let("st", math_call("m_sin", use("th"))),
            builder.let("sp", math_call("m_sin", use("ph"))),
            builder.let("ct", math_call("m_cos", use("th"))),
            builder.let("cpp", math_call("m_cos", use("ph"))),
            builder.return_(
                kit.div(
                    kit.add(
                        builder.number(2),
                        kit.mul(
                            kit.mul(
                                kit.mul(
                                    builder.number(SQUARE_ROOT_TWO),
                                    kit.sub(use("st"), kit.div(use("sp"), builder.number(16))),
                                ),
                                kit.sub(use("sp"), kit.div(use("st"), builder.number(16))),
                            ),
                            kit.sub(use("ct"), use("cpp")),
                        ),
                    ),
                    kit.add(
                        kit.add(builder.number(1), kit.mul(builder.number(HOBBY_DEPARTURE_WEIGHT), use("ct"))),
                        kit.mul(builder.number(HOBBY_ARRIVAL_WEIGHT), use("cpp")),
                    ),
                )
            ),
        ),
    )

    def hobby_value(name, j):
        """Hobby's per-node scratch value `name` of node j of the run."""
        return scratch(name, j)

    # Hobby's spline through the nodes from..to (a run of Hobby segments), MetaPost's with tension 1 and curl 1 ends:
    # the departure angles th_j (from each chord) make the mock curvature continuous at the interior nodes, with
    # th_0 + th_1 = -psi_1 and th_n-1 + th_n = 0 at the ends (psi_j the turning angle at node j, psi_n = 0) substituted
    # into the first and last rows, leaving a diagonally dominant tridiagonal system (Thomas algorithm); the arrival
    # angles are ph_j+1 = -psi_j+1 - th_j+1, and the control points come from Hobby's velocity function. A run of one
    # segment is straight.
    kit.dep(
        statements,
        "sp_hobby",
        ["sp", "segs", "from", "to"],
        ["spline_ref", "segs_mut", "t_usize", "t_usize"],
        "t_void",
        builder.sequence(
            builder.let("n", kit.sub(use("to"), use("from"))),
            # per node j: d and w (the chord to the next node: length and angle), psi, the row (a, b, c, r) and the
            # elimination's c', then th
            *[
                statement
                for name in ["d", "w", "psi", "a", "b", "c", "r", "cp", "th"]
                for statement in zeros(name, kit.add(use("n"), builder.number(1)))
            ],
            kit.for_(
                "j",
                kit.num(0, "t_usize"),
                use("n"),
                "chords",
                builder.let("ia", kit.add(use("from"), use("j"))),
                builder.let("ib", kit.add(use("ia"), builder.number(1))),
                builder.let("dx", kit.sub(node_x(use("sp"), use("ib")), node_x(use("sp"), use("ia")))),
                builder.let("dy", kit.sub(node_y(use("sp"), use("ib")), node_y(use("sp"), use("ia")))),
                kit.set(
                    hobby_value("d", use("j")),
                    kit.fmax(math_call("m_hypot", use("dx"), use("dy")), builder.number(1e-6)),
                ),
                kit.set(hobby_value("w", use("j")), math_call("m_atan2", use("dy"), use("dx"))),
            ),
            # the turning angles: the angle from the previous chord to the next (atan2 of their cross and dot)
            kit.set(hobby_value("psi", builder.number(0)), f64(0)),
            kit.set(hobby_value("psi", use("n")), f64(0)),
            kit.for_(
                "j",
                kit.num(1, "t_usize"),
                use("n"),
                "turns",
                builder.let("ia", kit.sub(kit.add(use("from"), use("j")), builder.number(1))),
                builder.let("ib", kit.add(use("from"), use("j"))),
                builder.let("ic", kit.add(kit.add(use("from"), use("j")), builder.number(1))),
                builder.let("ux", kit.sub(node_x(use("sp"), use("ib")), node_x(use("sp"), use("ia")))),
                builder.let("uy", kit.sub(node_y(use("sp"), use("ib")), node_y(use("sp"), use("ia")))),
                builder.let("vx", kit.sub(node_x(use("sp"), use("ic")), node_x(use("sp"), use("ib")))),
                builder.let("vy", kit.sub(node_y(use("sp"), use("ic")), node_y(use("sp"), use("ib")))),
                kit.set(
                    hobby_value("psi", use("j")),
                    math_call(
                        "m_atan2",
                        kit.sub(kit.mul(use("ux"), use("vy")), kit.mul(use("uy"), use("vx"))),
                        kit.add(kit.mul(use("ux"), use("vx")), kit.mul(use("uy"), use("vy"))),
                    ),
                ),
            ),
            kit.if_else(
                kit.eq(use("n"), builder.number(1)),
                builder.sequence(
                    kit.set(hobby_value("th", builder.number(0)), f64(0)),
                    kit.set(hobby_value("th", builder.number(1)), f64(0)),
                ),
                builder.sequence(
                    # the rows of th_1..th_n-1
                    kit.for_(
                        "j",
                        kit.num(1, "t_usize"),
                        use("n"),
                        "rows",
                        builder.let("dp", hobby_value("d", kit.sub(use("j"), builder.number(1)))),
                        builder.let("dn", hobby_value("d", use("j"))),
                        kit.set(hobby_value("a", use("j")), kit.div(builder.number(1), use("dp"))),
                        kit.set(
                            hobby_value("b", use("j")),
                            kit.add(kit.div(builder.number(2), use("dp")), kit.div(builder.number(2), use("dn"))),
                        ),
                        kit.set(hobby_value("c", use("j")), kit.div(builder.number(1), use("dn"))),
                        kit.set(
                            hobby_value("r", use("j")),
                            kit.sub(
                                kit.div(kit.mul(builder.number(-2), hobby_value("psi", use("j"))), use("dp")),
                                kit.div(hobby_value("psi", kit.add(use("j"), builder.number(1))), use("dn")),
                            ),
                        ),
                    ),
                    # the curl ends: th_0 = -psi_1 - th_1 into row 1, th_n = -th_n-1 into row n-1
                    kit.set(
                        hobby_value("b", builder.number(1)),
                        kit.sub(hobby_value("b", builder.number(1)), hobby_value("a", builder.number(1))),
                    ),
                    kit.set(
                        hobby_value("r", builder.number(1)),
                        kit.add(
                            hobby_value("r", builder.number(1)),
                            kit.mul(hobby_value("a", builder.number(1)), hobby_value("psi", builder.number(1))),
                        ),
                    ),
                    kit.set(hobby_value("a", builder.number(1)), f64(0)),
                    builder.let("last", kit.sub(use("n"), builder.number(1))),
                    kit.set(
                        hobby_value("b", use("last")),
                        kit.sub(hobby_value("b", use("last")), hobby_value("c", use("last"))),
                    ),
                    kit.set(hobby_value("c", use("last")), f64(0)),
                    # forward elimination
                    kit.for_(
                        "j",
                        kit.num(1, "t_usize"),
                        use("n"),
                        "fwd",
                        builder.let(
                            "cprev",
                            kit.if_else(
                                kit.gt(use("j"), builder.number(1)),
                                builder.module_builder.as_(
                                    hobby_value("cp", kit.sub(use("j"), builder.number(1))), kit.lo("t_f64")
                                ),
                                f64(0),
                            ),
                        ),
                        builder.let(
                            "rprev",
                            kit.if_else(
                                kit.gt(use("j"), builder.number(1)),
                                builder.module_builder.as_(
                                    hobby_value("th", kit.sub(use("j"), builder.number(1))), kit.lo("t_f64")
                                ),
                                f64(0),
                            ),
                        ),
                        builder.let(
                            "den",
                            kit.sub(hobby_value("b", use("j")), kit.mul(hobby_value("a", use("j")), use("cprev"))),
                        ),
                        kit.set(hobby_value("cp", use("j")), kit.div(hobby_value("c", use("j")), use("den"))),
                        kit.set(
                            hobby_value("th", use("j")),
                            kit.div(
                                kit.sub(hobby_value("r", use("j")), kit.mul(hobby_value("a", use("j")), use("rprev"))),
                                use("den"),
                            ),
                        ),
                    ),
                    # back substitution (th holds r' until replaced)
                    builder.let("jb", kit.sub(use("n"), builder.number(2))),
                    kit.loop(
                        "back",
                        kit.if_(kit.lt(use("jb"), builder.number(1)), kit.brk("back")),
                        kit.set(
                            hobby_value("th", use("jb")),
                            kit.sub(
                                hobby_value("th", use("jb")),
                                kit.mul(
                                    hobby_value("cp", use("jb")),
                                    hobby_value("th", kit.add(use("jb"), builder.number(1))),
                                ),
                            ),
                        ),
                        assign("jb", kit.sub(use("jb"), builder.number(1))),
                    ),
                    kit.set(
                        hobby_value("th", builder.number(0)),
                        kit.sub(
                            kit.sub(f64(0), hobby_value("psi", builder.number(1))), hobby_value("th", builder.number(1))
                        ),
                    ),
                    kit.set(hobby_value("th", use("n")), kit.sub(f64(0), hobby_value("th", use("last")))),
                ),
            ),
            # each segment's Bézier
            kit.for_(
                "j",
                kit.num(0, "t_usize"),
                use("n"),
                "segs",
                builder.let("ia", kit.add(use("from"), use("j"))),
                builder.let("ib", kit.add(use("ia"), builder.number(1))),
                # (the angles as locals, named apart from the scratch columns)
                builder.let("tha", hobby_value("th", use("j"))),
                builder.let(
                    "phb",
                    kit.sub(
                        kit.sub(f64(0), hobby_value("psi", kit.add(use("j"), builder.number(1)))),
                        hobby_value("th", kit.add(use("j"), builder.number(1))),
                    ),
                ),
                builder.let("dd", kit.div(hobby_value("d", use("j")), builder.number(3))),
                builder.let("wj", hobby_value("w", use("j"))),
                builder.let(
                    "rho",
                    kit.mul(use("dd"), kit.call("sp_hobby_velocity", use("tha"), use("phb"))),
                ),
                builder.let(
                    "sig",
                    kit.mul(use("dd"), kit.call("sp_hobby_velocity", use("phb"), use("tha"))),
                ),
                builder.let("wa", kit.add(use("wj"), use("tha"))),
                builder.let("wb", kit.sub(use("wj"), use("phb"))),
                *set_controls(
                    use("segs"),
                    use("ia"),
                    [
                        node_x(use("sp"), use("ia")),
                        kit.add(node_x(use("sp"), use("ia")), kit.mul(use("rho"), math_call("m_cos", use("wa")))),
                        kit.sub(node_x(use("sp"), use("ib")), kit.mul(use("sig"), math_call("m_cos", use("wb")))),
                        node_x(use("sp"), use("ib")),
                    ],
                    [
                        node_y(use("sp"), use("ia")),
                        kit.add(node_y(use("sp"), use("ia")), kit.mul(use("rho"), math_call("m_sin", use("wa")))),
                        kit.sub(node_y(use("sp"), use("ib")), kit.mul(use("sig"), math_call("m_sin", use("wb")))),
                        node_y(use("sp"), use("ib")),
                    ],
                ),
            ),
        ),
    )

    kit.dep(
        statements,
        "sp_prepare",
        ["sp", "segs"],
        ["spline_ref", "segs_mut"],
        "t_void",
        builder.sequence(
            builder.let("n", kit.call("sp_count", use("sp"))),
            builder.let(
                "ns",
                kit.if_else(
                    kit.gt(use("n"), builder.number(0)), kit.sub(use("n"), builder.number(1)), kit.num(0, "t_usize")
                ),
            ),
            kit.call("segs_resize", use("segs"), use("ns")),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                use("ns"),
                "segs",
                builder.let("b", use("i")),
                builder.let("c", kit.add(use("i"), builder.number(1))),
                builder.let("g", node_field(use("sp"), "geom", use("b"))),
                *[
                    builder.let(point + axis, node_field(use("sp"), axis, use(point)))
                    for point in "bc"
                    for axis in "xy"
                ],
                # the neighbours beyond the ends are phantom nodes, the ends' reflections of their neighbours
                *[
                    builder.let(
                        "a" + axis,
                        kit.if_else(
                            kit.eq(use("i"), builder.number(0)),
                            kit.sub(kit.mul(builder.number(2), use("b" + axis)), use("c" + axis)),
                            node_field(use("sp"), axis, kit.sub(use("i"), builder.number(1))),
                        ),
                    )
                    for axis in "xy"
                ],
                *[
                    builder.let(
                        "d" + axis,
                        kit.if_else(
                            kit.ge(kit.add(use("i"), builder.number(2)), use("n")),
                            kit.sub(kit.mul(builder.number(2), use("c" + axis)), use("b" + axis)),
                            node_field(use("sp"), axis, kit.add(use("i"), builder.number(2))),
                        ),
                    )
                    for axis in "xy"
                ],
                builder.match_of(
                    use("g"),
                    "_",
                    None,
                    entry(
                        "line",
                        builder.sequence(
                            *set_controls(
                                use("segs"),
                                use("i"),
                                [
                                    use("bx"),
                                    kit.add(use("bx"), kit.div(kit.sub(use("cx"), use("bx")), builder.number(3))),
                                    kit.sub(use("cx"), kit.div(kit.sub(use("cx"), use("bx")), builder.number(3))),
                                    use("cx"),
                                ],
                                [
                                    use("by"),
                                    kit.add(use("by"), kit.div(kit.sub(use("cy"), use("by")), builder.number(3))),
                                    kit.sub(use("cy"), kit.div(kit.sub(use("cy"), use("by")), builder.number(3))),
                                    use("cy"),
                                ],
                            ),
                        ),
                    ),
                    entry(
                        "catmull",
                        kit.call(
                            "sp_catmull",
                            *[use(point + axis) for point in "abcd" for axis in "xy"],
                            use("segs"),
                            use("i"),
                        ),
                    ),
                    entry(
                        "bezier",
                        builder.sequence(
                            *set_controls(
                                use("segs"),
                                use("i"),
                                [
                                    use("bx"),
                                    kit.add(use("bx"), node_field(use("sp"), "hox", use("b"))),
                                    kit.add(use("cx"), node_field(use("sp"), "hix", use("c"))),
                                    use("cx"),
                                ],
                                [
                                    use("by"),
                                    kit.add(use("by"), node_field(use("sp"), "hoy", use("b"))),
                                    kit.add(use("cy"), node_field(use("sp"), "hiy", use("c"))),
                                    use("cy"),
                                ],
                            ),
                        ),
                    ),
                    entry(
                        "bspline",
                        builder.sequence(
                            *set_controls(
                                use("segs"),
                                use("i"),
                                *[
                                    [
                                        kit.div(
                                            kit.add(
                                                kit.add(
                                                    use("a" + axis),
                                                    kit.mul(builder.number(4), use("b" + axis)),
                                                ),
                                                use("c" + axis),
                                            ),
                                            builder.number(6),
                                        ),
                                        kit.div(
                                            kit.add(kit.mul(builder.number(2), use("b" + axis)), use("c" + axis)),
                                            builder.number(3),
                                        ),
                                        kit.div(
                                            kit.add(use("b" + axis), kit.mul(builder.number(2), use("c" + axis))),
                                            builder.number(3),
                                        ),
                                        kit.div(
                                            kit.add(
                                                kit.add(
                                                    use("b" + axis),
                                                    kit.mul(builder.number(4), use("c" + axis)),
                                                ),
                                                use("d" + axis),
                                            ),
                                            builder.number(6),
                                        ),
                                    ]
                                    for axis in "xy"
                                ],
                            ),
                        ),
                    ),
                    # natural and Hobby segments are solved as runs, below
                    entry("natural", builder.sequence()),
                    entry("hobby", builder.sequence()),
                ),
            ),
            # runs of natural segments, then of Hobby segments: each solved as a whole
            *[
                builder.sequence(
                    builder.let("run", kit.call("opt_usize_none")),
                    kit.for_(
                        "i",
                        kit.num(0, "t_usize"),
                        kit.add(use("ns"), builder.number(1)),
                        "runs",
                        builder.let(
                            "in_run",
                            kit.and_(
                                kit.lt(use("i"), use("ns")),
                                kit.eq(node_field(use("sp"), "geom", use("i")), geometry_constant(kind)),
                            ),
                        ),
                        kit.if_(
                            use("in_run"),
                            builder.match_of(
                                use("run"),
                                "__r",
                                None,
                                entry("none", assign("run", kit.call("opt_usize_some", use("i")))),
                                entry("some", builder.sequence()),
                            ),
                        ),
                        kit.if_(
                            kit.not_(use("in_run")),
                            builder.match_of(
                                use("run"),
                                "__r",
                                None,
                                entry(
                                    "some",
                                    builder.sequence(
                                        kit.call(solve, use("sp"), use("segs"), use("__r"), use("i")),
                                        assign("run", kit.call("opt_usize_none")),
                                    ),
                                ),
                                entry("none", builder.sequence()),
                            ),
                        ),
                    ),
                )
                for kind, solve in [("natural", "sp_natural"), ("hobby", "sp_hobby")]
            ],
            kit.for_("i", kit.num(0, "t_usize"), use("ns"), "measure", kit.call("sp_measure", use("segs"), use("i"))),
        ),
    )
    kit.dep(
        statements,
        "sp_length",
        ["segs"],
        ["segs_ref"],
        "t_f64",
        builder.sequence(
            builder.let("acc", f64(0)),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                builder.field(use("segs"), "len"),
                "sum",
                assign("acc", kit.add(use("acc"), length_entry(use("segs"), use("i"), builder.number(SUBDIVISIONS)))),
            ),
            builder.return_(use("acc")),
        ),
    )

    # --- channels ---
    kit.dep(
        statements,
        "sp_channel",
        ["sp", "i", "u", "c"],
        ["spline_ref", "t_usize", "t_f64", "t_usize"],
        "t_f64",
        builder.sequence(
            builder.let("n", kit.call("sp_count", use("sp"))),
            builder.let("v1", channel_place(use("sp"), use("i"), use("c"))),
            kit.if_(kit.ge(kit.add(use("i"), builder.number(1)), use("n")), kit.ret(use("v1"))),
            builder.let("v2", channel_place(use("sp"), kit.add(use("i"), builder.number(1)), use("c"))),
            builder.match_of(
                interpolation_place(use("sp"), use("i"), use("c")),
                "_",
                None,
                entry("step", kit.ret(use("v1"))),
                entry("linear", kit.ret(math_call("m_lerp", use("v1"), use("v2"), use("u")))),
                entry(
                    "smooth",
                    kit.ret(
                        math_call(
                            "m_lerp",
                            use("v1"),
                            use("v2"),
                            kit.mul(
                                kit.mul(use("u"), use("u")),
                                kit.sub(builder.number(3), kit.mul(builder.number(2), use("u"))),
                            ),
                        )
                    ),
                ),
                entry("catmull", builder.sequence()),
            ),
            # Catmull-Rom on the values (phantom values beyond the ends: the ends' reflections of their neighbours)
            builder.let(
                "v0",
                kit.if_else(
                    kit.eq(use("i"), builder.number(0)),
                    kit.sub(kit.mul(builder.number(2), use("v1")), use("v2")),
                    channel_place(use("sp"), kit.sub(use("i"), builder.number(1)), use("c")),
                ),
            ),
            builder.let(
                "v3",
                kit.if_else(
                    kit.ge(kit.add(use("i"), builder.number(2)), use("n")),
                    kit.sub(kit.mul(builder.number(2), use("v2")), use("v1")),
                    channel_place(use("sp"), kit.add(use("i"), builder.number(2)), use("c")),
                ),
            ),
            builder.let("u2", kit.mul(use("u"), use("u"))),
            builder.let("u3", kit.mul(use("u2"), use("u"))),
            builder.return_(
                kit.mul(
                    builder.number(0.5),
                    kit.add(
                        kit.add(
                            kit.mul(builder.number(2), use("v1")),
                            kit.mul(kit.sub(use("v2"), use("v0")), use("u")),
                        ),
                        kit.add(
                            kit.mul(
                                kit.add(
                                    kit.sub(
                                        kit.mul(builder.number(2), use("v0")), kit.mul(builder.number(5), use("v1"))
                                    ),
                                    kit.sub(kit.mul(builder.number(4), use("v2")), use("v3")),
                                ),
                                use("u2"),
                            ),
                            kit.mul(
                                kit.add(
                                    kit.sub(kit.mul(builder.number(3), use("v1")), use("v0")),
                                    kit.sub(use("v3"), kit.mul(builder.number(3), use("v2"))),
                                ),
                                use("u3"),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )

    # --- sampling by arc length ---
    # The parameter of segment `i` at arc length `l` into it (from its table, linear between entries).
    kit.dep(
        statements,
        "sp_param",
        ["segs", "i", "l"],
        ["segs_ref", "t_usize", "t_f64"],
        "t_f64",
        builder.sequence(
            kit.for_(
                "j",
                kit.num(1, "t_usize"),
                builder.number(SUBDIVISIONS + 1),
                "find",
                builder.let("lj", length_entry(use("segs"), use("i"), use("j"))),
                kit.if_(
                    kit.ge(use("lj"), use("l")),
                    builder.let("lp", length_entry(use("segs"), use("i"), kit.sub(use("j"), builder.number(1)))),
                    builder.let(
                        "frac",
                        kit.if_else(
                            kit.gt(kit.sub(use("lj"), use("lp")), builder.number(1e-12)),
                            kit.div(kit.sub(use("l"), use("lp")), kit.sub(use("lj"), use("lp"))),
                            f64(0),
                        ),
                    ),
                    kit.ret(
                        kit.div(
                            kit.add(kit.to_f64(kit.sub(use("j"), builder.number(1))), use("frac")),
                            builder.number(SUBDIVISIONS),
                        )
                    ),
                ),
            ),
            builder.return_(f64(1)),
        ),
    )
    # A sample appended to `out`: segment `i` at `u`, at arc length `s`.
    kit.dep(
        statements,
        "sp_fill",
        ["sp", "segs", "i", "u", "s", "out"],
        ["spline_ref", "segs_ref", "t_usize", "t_f64", "t_f64", "samples_mut"],
        "t_void",
        builder.sequence(
            builder.let("pt", kit.call("sp_point", use("segs"), use("i"), use("u"))),
            builder.let("cs", kit.call("f64s_new", builder.tuple())),
            kit.for_(
                "c",
                kit.num(0, "t_usize"),
                field_of(use("sp"), "nch"),
                "chs",
                kit.m(
                    use("cs"),
                    "push",
                    kit.call("sp_channel", use("sp"), use("i"), use("u"), use("c")),
                ),
            ),
            kit.m(
                use("out"),
                "push",
                kit.call(
                    "sample_make",
                    builder.record(
                        *[entry(column, builder.field(use("pt"), column)) for column in POINT_FIELDS],
                        entry("s", use("s")),
                        entry("seg", use("i")),
                        entry("u", use("u")),
                        entry(
                            "t",
                            math_call(
                                "m_lerp",
                                node_field(use("sp"), "t", use("i")),
                                node_field(use("sp"), "t", kit.add(use("i"), builder.number(1))),
                                use("u"),
                            ),
                        ),
                        entry("c", kit.m(use("cs"), "move", builder.tuple())),
                    ),
                ),
            ),
        ),
    )
    kit.dep(
        statements,
        "sp_sample",
        ["sp", "segs", "spacing", "out"],
        ["spline_ref", "segs_ref", "t_f64", "samples_mut"],
        "t_void",
        builder.sequence(
            kit.m(use("out"), "clear", builder.tuple()),
            builder.let("ns", builder.module_builder.as_(builder.field(use("segs"), "len"), kit.lo("t_usize"))),
            kit.if_(kit.eq(use("ns"), builder.number(0)), kit.ret()),
            builder.let("base", f64(0)),
            builder.let("next", f64(0)),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                use("ns"),
                "segs",
                builder.let("len", length_entry(use("segs"), use("i"), builder.number(SUBDIVISIONS))),
                kit.loop(
                    "inside",
                    kit.if_(kit.ge(kit.sub(use("next"), use("base")), use("len")), kit.brk("inside")),
                    builder.let(
                        "u",
                        kit.call("sp_param", use("segs"), use("i"), kit.sub(use("next"), use("base"))),
                    ),
                    kit.call(
                        "sp_fill",
                        use("sp"),
                        use("segs"),
                        use("i"),
                        use("u"),
                        use("next"),
                        use("out"),
                    ),
                    assign("next", kit.add(use("next"), use("spacing"))),
                ),
                assign("base", kit.add(use("base"), use("len"))),
            ),
            # the end
            kit.call(
                "sp_fill",
                use("sp"),
                use("segs"),
                kit.sub(use("ns"), builder.number(1)),
                f64(1),
                use("base"),
                use("out"),
            ),
        ),
    )

    # --- editing ---
    kit.dep(
        statements,
        "sp_nearest_node",
        ["sp", "x", "y"],
        ["spline_ref", "t_f64", "t_f64"],
        "opt_usize_t",
        builder.sequence(
            builder.let("best", f64(1e300)),
            builder.let("found", kit.b(False)),
            builder.let("bi", kit.num(0, "t_usize")),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                kit.call("sp_count", use("sp")),
                "nodes",
                builder.let(
                    "d",
                    math_call(
                        "m_hypot",
                        kit.sub(node_x(use("sp"), use("i")), use("x")),
                        kit.sub(node_y(use("sp"), use("i")), use("y")),
                    ),
                ),
                kit.if_(
                    kit.lt(use("d"), use("best")),
                    assign("best", use("d")),
                    assign("bi", use("i")),
                    assign("found", kit.b(True)),
                ),
            ),
            builder.return_(
                kit.if_else(use("found"), kit.call("opt_usize_some", use("bi")), kit.call("opt_usize_none"))
            ),
        ),
    )
    kit.dep(
        statements,
        "sp_nearest_seg",
        ["segs", "x", "y"],
        ["segs_ref", "t_f64", "t_f64"],
        "near_opt_t",
        builder.sequence(
            builder.let("best", f64(1e300)),
            builder.let("found", kit.b(False)),
            builder.let("bi", kit.num(0, "t_usize")),
            builder.let("bu", f64(0)),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                builder.field(use("segs"), "len"),
                "segs",
                kit.for_(
                    "j",
                    kit.num(0, "t_usize"),
                    builder.number(SUBDIVISIONS + 1),
                    "steps",
                    builder.let("u", kit.div(kit.to_f64(use("j")), builder.number(SUBDIVISIONS))),
                    builder.let("pt", kit.call("sp_point", use("segs"), use("i"), use("u"))),
                    builder.let(
                        "d",
                        math_call(
                            "m_hypot",
                            kit.sub(builder.field(use("pt"), "x"), use("x")),
                            kit.sub(builder.field(use("pt"), "y"), use("y")),
                        ),
                    ),
                    kit.if_(
                        kit.lt(use("d"), use("best")),
                        assign("best", use("d")),
                        assign("bi", use("i")),
                        assign("bu", use("u")),
                        assign("found", kit.b(True)),
                    ),
                ),
            ),
            kit.if_(kit.not_(use("found")), kit.ret(kit.call("near_opt_none"))),
            # the scan's best sample is within a step of the nearest point: Newton's method on the derivative of the
            # squared distance, g(u) = (P - X) . P', from there (kept within that step; the distance itself is flat
            # to second order at the minimum, so minimising it cannot resolve past the square root of the precision)
            *[builder.let(column, element_field(use("segs"), column, use("bi"))) for column in CONTROL_COLUMNS],
            builder.let(
                "lo",
                kit.if_else(
                    kit.gt(use("bu"), f64(1 / SUBDIVISIONS)), kit.sub(use("bu"), f64(1 / SUBDIVISIONS)), f64(0)
                ),
            ),
            builder.let(
                "hi",
                kit.if_else(
                    kit.lt(use("bu"), f64(1 - 1 / SUBDIVISIONS)),
                    kit.add(use("bu"), f64(1 / SUBDIVISIONS)),
                    f64(1),
                ),
            ),
            kit.for_(
                "it",
                0,
                builder.number(NEWTON_STEPS),
                "newton",
                builder.let(
                    "ex",
                    kit.sub(bezier(use("x0"), use("x1"), use("x2"), use("x3"), use("bu")), use("x")),
                ),
                builder.let(
                    "ey",
                    kit.sub(bezier(use("y0"), use("y1"), use("y2"), use("y3"), use("bu")), use("y")),
                ),
                builder.let("dx", bezier_derivative(use("x0"), use("x1"), use("x2"), use("x3"), use("bu"))),
                builder.let("dy", bezier_derivative(use("y0"), use("y1"), use("y2"), use("y3"), use("bu"))),
                builder.let("ddx", bezier_second_derivative(use("x0"), use("x1"), use("x2"), use("x3"), use("bu"))),
                builder.let("ddy", bezier_second_derivative(use("y0"), use("y1"), use("y2"), use("y3"), use("bu"))),
                builder.let("g", kit.add(kit.mul(use("ex"), use("dx")), kit.mul(use("ey"), use("dy")))),
                builder.let(
                    "dg",
                    kit.add(
                        kit.add(kit.mul(use("dx"), use("dx")), kit.mul(use("dy"), use("dy"))),
                        kit.add(kit.mul(use("ex"), use("ddx")), kit.mul(use("ey"), use("ddy"))),
                    ),
                ),
                kit.if_(kit.not_(kit.gt(use("dg"), f64(0))), kit.brk("newton")),
                assign(
                    "bu",
                    math_call(
                        "m_clamp",
                        kit.sub(use("bu"), kit.div(use("g"), use("dg"))),
                        use("lo"),
                        use("hi"),
                    ),
                ),
            ),
            builder.return_(kit.call("near_opt_some", kit.make("near_t", seg=use("bi"), u=use("bu")))),
        ),
    )
    # Splits the prepared segment `si` at `u`: a new node there, after node `si`, with the curve's channel values,
    # the time interpolated, the geometry and interpolations of node `si`; a Bézier segment keeps its curve (the two
    # pieces are de Casteljau's halves, so the handles of both ends change), any other gets tangent handles a sixth
    # of the segment long (used when it is made a Bézier). The caller prepares again.
    kit.dep(
        statements,
        "sp_split",
        ["sp", "segs", "si", "u"],
        ["spline_mut", "segs_ref", "t_usize", "t_f64"],
        "t_void",
        builder.sequence(
            builder.let("pt", kit.call("sp_point", use("segs"), use("si"), use("u"))),
            builder.let("px", builder.field(use("pt"), "x")),
            builder.let("py", builder.field(use("pt"), "y")),
            builder.let("tx", builder.field(use("pt"), "tx")),
            builder.let("ty", builder.field(use("pt"), "ty")),
            builder.let("seglen", length_entry(use("segs"), use("si"), builder.number(SUBDIVISIONS))),
            builder.let("sj", kit.add(use("si"), builder.number(1))),
            builder.let(
                "nt",
                math_call(
                    "m_lerp",
                    node_field(use("sp"), "t", use("si")),
                    node_field(use("sp"), "t", use("sj")),
                    use("u"),
                ),
            ),
            builder.let("ng", node_field(use("sp"), "geom", use("si"))),
            builder.let("bez", kit.eq(use("ng"), component.constant(builder, kit, "geom", "bezier"))),
            # the Bézier control points and de Casteljau's points at u (read before the insertion shifts the nodes)
            *[builder.let("p0" + axis, node_field(use("sp"), axis, use("si"))) for axis in "xy"],
            *[builder.let("p3" + axis, node_field(use("sp"), axis, use("sj"))) for axis in "xy"],
            *[
                builder.let("p1" + axis, kit.add(use("p0" + axis), node_field(use("sp"), "ho" + axis, use("si"))))
                for axis in "xy"
            ],
            *[
                builder.let("p2" + axis, kit.add(use("p3" + axis), node_field(use("sp"), "hi" + axis, use("sj"))))
                for axis in "xy"
            ],
            *[
                builder.let("q1" + axis, math_call("m_lerp", use("p0" + axis), use("p1" + axis), use("u")))
                for axis in "xy"
            ],
            *[
                builder.let("mm" + axis, math_call("m_lerp", use("p1" + axis), use("p2" + axis), use("u")))
                for axis in "xy"
            ],
            *[
                builder.let("r2" + axis, math_call("m_lerp", use("p2" + axis), use("p3" + axis), use("u")))
                for axis in "xy"
            ],
            *[
                builder.let("q2" + axis, math_call("m_lerp", use("q1" + axis), use("mm" + axis), use("u")))
                for axis in "xy"
            ],
            *[
                builder.let("r1" + axis, math_call("m_lerp", use("mm" + axis), use("r2" + axis), use("u")))
                for axis in "xy"
            ],
            builder.let("cvs", kit.call("f64s_new", builder.tuple())),
            kit.for_(
                "c",
                kit.num(0, "t_usize"),
                field_of(use("sp"), "nch"),
                "chvals",
                kit.m(
                    use("cvs"),
                    "push",
                    kit.call("sp_channel", use("sp"), use("si"), use("u"), use("c")),
                ),
            ),
            kit.call("sp_insert", use("sp"), use("sj")),
            kit.set(node_field(use("sp"), "x", use("sj")), use("px")),
            kit.set(node_field(use("sp"), "y", use("sj")), use("py")),
            kit.set(node_field(use("sp"), "t", use("sj")), use("nt")),
            kit.set(node_field(use("sp"), "geom", use("sj")), use("ng")),
            kit.for_(
                "c",
                kit.num(0, "t_usize"),
                field_of(use("sp"), "nch"),
                "chset",
                kit.set(channel_place(use("sp"), use("sj"), use("c")), kit.m(use("cvs"), "at", use("c"))),
                kit.set(
                    interpolation_place(use("sp"), use("sj"), use("c")),
                    interpolation_place(use("sp"), use("si"), use("c")),
                ),
            ),
            kit.if_(
                use("bez"),
                *[
                    kit.set(node_field(use("sp"), "ho" + axis, use("si")), kit.sub(use("q1" + axis), use("p0" + axis)))
                    for axis in "xy"
                ],
                *[
                    kit.set(node_field(use("sp"), "hi" + axis, use("sj")), kit.sub(use("q2" + axis), use("p" + axis)))
                    for axis in "xy"
                ],
                *[
                    kit.set(node_field(use("sp"), "ho" + axis, use("sj")), kit.sub(use("r1" + axis), use("p" + axis)))
                    for axis in "xy"
                ],
                *[
                    kit.set(
                        node_field(use("sp"), "hi" + axis, kit.add(use("sj"), builder.number(1))),
                        kit.sub(use("r2" + axis), use("p3" + axis)),
                    )
                    for axis in "xy"
                ],
            ),
            kit.if_(
                kit.not_(use("bez")),
                kit.set(
                    node_field(use("sp"), "hix", use("sj")),
                    kit.mul(use("tx"), kit.div(use("seglen"), builder.number(-6))),
                ),
                kit.set(
                    node_field(use("sp"), "hiy", use("sj")),
                    kit.mul(use("ty"), kit.div(use("seglen"), builder.number(-6))),
                ),
                kit.set(
                    node_field(use("sp"), "hox", use("sj")),
                    kit.mul(use("tx"), kit.div(use("seglen"), builder.number(6))),
                ),
                kit.set(
                    node_field(use("sp"), "hoy", use("sj")),
                    kit.mul(use("ty"), kit.div(use("seglen"), builder.number(6))),
                ),
            ),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
