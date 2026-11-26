"""vector_spline.atz: splines with per-node parameters, shared by the spline editor and the rasterizer so both get the
same curve (llvm target; dependencies, typed with the ecosystem's libraries).

A spline is an owned record (`spline_type`; `spline_new(channel_count)` makes an empty one with `channel_count`
channels, owned; `spline_ref`/`spline_mut` its borrow types, which every `spline_*` takes) of its channel count
`channel_count` and its `nodes`, a vec of node records (`node_type`; `spline.nodes.at(i)` is node `i`'s place, a borrow
of the record): the position `x`, `y`; the Bézier handles relative to the node, in (`handle_in_x`, `handle_in_y`) and
out (`handle_out_x`, `handle_out_y`); the time `t` (ms); `geometry`, the geometry of the segment to the next node (the
enumeration `geometry`, enum_llvm.atz: `geometry_type`, constants `geometry.line`...); and per channel the channel's
value (`channels`, an `f64s` of `channel_count`) and the interpolation of the channel over the segment to the next node
(`interpolations`, a vec of the enumeration `interpolation`, `interpolation_type`; `channel_at`, `interpolation_at` in
the builders). `geometry_of_index(i)`/`spline_geometry_index(geometry)` and
`interpolation_of_index(i)`/`spline_interpolation_index(interpolation)` convert between the enumerations and their
indices (a dropdown's; `*_of_index` an option, enum_llvm.atz's);
`spline_geometry_name(geometry)`/`spline_geometry_of_name(name)` and
`spline_interpolation_name(interpolation)`/`spline_interpolation_of_name(name)` between them and their names (a
document's). Counts, node, segment and channel indices are `usize`s. `spline_count(spline)` is the node count;
`spline_push(spline)` (yielding its index), `spline_insert(spline, i)` add a zeroed node (at the end, at `i`),
`spline_remove(spline, i)` takes one out, `spline_clear(spline)` all, and `spline_copy(destination, source)` makes
`destination` a copy of `source` (its channel count too).


Geometry, chosen per segment: `line`; `catmull`, centripetal Catmull-Rom (through the nodes, from the neighbors);
`bezier` (the handles); `bspline`, uniform cubic B-spline (the nodes are control points: the curve passes near them);
`natural` (the C2 cubic through a run of such segments that minimizes bending, chord-length parameterized,
handle-less); `hobby` (the METAFONT/MetaPost spline through a run of such segments: tension 1, curl 1 ends,
handle-less). Every segment
compiles to one cubic Bézier: `spline_prepare(spline, segments)` fills the segments vec `segments` (`segments_type`;
`segments_new()`), one `segment` record per segment: its four control points (`x0`..`y3`) and its arc length table
(`lengths`, an `f64s` of `SUBDIVISIONS + 1` entries). Channel interpolation, chosen per segment and channel: `step`,
`linear`, `smooth` (smoothstep), `catmull` (uniform Catmull-Rom, from the neighbors' values).

Evaluation: `spline_point(segments, i, u)` is the position and unit tangent (`point_type`, a record `x, y, tangent_x,
tangent_y`) at parameter `u` of segment `i`; `spline_length(segments)` is the total arc length; `spline_sample(spline,
segments, spacing, out)` fills the samples vec `out` (`samples_type`; `samples_new()`), one `sample` record per sample:
`x`, `y`, `tangent_x`, `tangent_y`, `s` the arc length, `segment`, `u`, `t` and the channel values `channels` (an
`f64s`, the spline's `channel_count` of them; `sample_channel_at`), with a sample every `spacing` along the curve (and
at its end). `spline_channel(spline, i, u, channel)` is channel `channel` at `u` of segment `i`.

Fitting: a recorded track is a vec (`track_type`; `track_new()`) of `track_sample` records: the time `t` (ms), `x`, `y`
(mm) and the channel values `channels` (an `f64s`; `track_channel_at`). `fit_speeds(track, out)` gives the track's
speeds (mm/s) per sample, for its speed channel. `fit_spline(track, channel_count, amount, out)`
makes the nodes of the track's first `channel_count` channels: the samples are smoothed with a Gaussian of `amount` mm
along the track, then simplified (Ramer-Douglas-Peucker, tolerance a quarter of `amount`, at least 0.05 mm) to the nodes
of `out` (emptied), centripetal Catmull-Rom segments with linear channels whose handles hold the Catmull-Rom tangents.

Editing: `spline_nearest_node(spline, x, y)` is the node nearest a point (an `option(usize)`, none of an empty
spline) and `spline_nearest_segment(segments, x, y)` the
segment nearest it and the parameter there, `{segment, u}` (`nearest_type`, a record, an option: none of an empty
spline), the parameter refined past the preparation's steps. `spline_split(spline, segments, i, u)` inserts a node on
the curve at `u` of segment `i` (a Bézier segment keeps its curve).
"""

from ..source_builder import entry
from .component import enum, imports, record, trap, import_names, vec
from . import component, editor_types
from ..numeric import math_llvm
from ..llvm.kit import Kit, library

FILE = "vector_spline.atz"

# The fields of a point on a spline (`point_type`): the position and the unit tangent.
POINT_FIELDS = ["x", "y", "tangent_x", "tangent_y"]

# The arc length table: lengths at SUBDIVISIONS + 1 evenly spaced parameters.
SUBDIVISIONS = 32
NODE_COLUMNS = ["x", "y", "handle_in_x", "handle_in_y", "handle_out_x", "handle_out_y", "t"]
CONTROL_COLUMNS = ["x0", "y0", "x1", "y1", "x2", "y2", "x3", "y3"]
SAMPLE_COLUMNS = ["x", "y", "tangent_x", "tangent_y", "s", "u", "t"]

# The geometries of a segment (enum_llvm.atz `geometry`) and the interpolations of a channel over one (`interpolation`),
# in the order their indices (the document's, the editor's dropdowns') count.
GEOMETRIES = ["line", "catmull", "bezier", "bspline", "natural", "hobby"]
# Newton steps refining the nearest point of a segment (spline_nearest_segment) from the nearest of its SUBDIVISIONS + 1
# samples
NEWTON_STEPS = 8
SQUARE_ROOT_TWO = 2**0.5
# Hobby's velocity denominator coefficients: (sqrt 5 - 1) / 2 and (3 - sqrt 5) / 2.
HOBBY_DEPARTURE_WEIGHT = (5**0.5 - 1) / 2
HOBBY_ARRIVAL_WEIGHT = (3 - 5**0.5) / 2
INTERPOLATIONS = ["step", "linear", "smooth", "catmull"]

TYPE_EXPORTS = [
    prefix + "_" + part for prefix in ["spline", "segments", "samples"] for part in ["type", "ref", "mut"]
] + [
    "node_type",
    "node_mut",
    "geometry",
    "geometry_type",
    "interpolation",
    "interpolation_type",
    "point_type",
    "nearest_type",
]
EXPORTS = [
    "spline_new",
    "spline_count",
    "geometry_of_index",
    "spline_geometry_index",
    "spline_geometry_name",
    "spline_geometry_of_name",
    "interpolation_of_index",
    "spline_interpolation_index",
    "spline_interpolation_name",
    "spline_interpolation_of_name",
    "spline_push",
    "spline_insert",
    "spline_remove",
    "spline_clear",
    "spline_copy",
    "segments_new",
    "samples_new",
    "spline_prepare",
    "spline_point",
    "spline_length",
    "spline_channel",
    "spline_sample",
    "spline_nearest_node",
    "spline_nearest_segment",
    "spline_split",
]


def node_at(kit, builder, spline, i):
    """Builders: the place of node `i` of the spline `spline` (a reference to the record): a borrow of the node record,
    read and assigned through its fields."""
    return kit.call_method(builder.field(spline, "nodes"), "at", i)


def channel_at(kit, builder, spline, i, channel):
    """Builders: the place of channel `channel` of node `i` of the spline `spline` (a raw record)."""
    return kit.call_method(builder.field(node_at(kit, builder, spline, i), "channels"), "at", channel)


def interpolation_at(kit, builder, spline, i, channel):
    """Builders: the place of the interpolation of channel `channel` over the segment from node `i`."""
    return kit.call_method(builder.field(node_at(kit, builder, spline, i), "interpolations"), "at", channel)


def sample_channel_at(kit, builder, samples, j, channel):
    """Builders: the place of channel `channel` of sample `j` of the samples vec `samples` (and of editor_fit's
    track)."""
    return kit.call_method(builder.field(kit.call_method(samples, "at", j), "channels"), "at", channel)


def draw_segments(builder, kit, spline_call, canvas_call, canvas, segments):
    """Builders: the statement drawing the curve of the segments `segments` on the canvas `canvas` as a polyline
    (sixteen steps per segment; `spline_call` and `canvas_call` the spline's and the canvas's call helpers), as one path
    to stroke.
    """
    use = builder.use
    return kit.for_(
        "segment_index",
        kit.number(0, "type_usize"),
        builder.field(segments, "len"),
        "segments",
        kit.for_(
            "j",
            kit.number(0, "type_usize"),
            builder.number(17),
            "steps",
            builder.let(
                "point",
                spline_call(
                    "spline_point", segments, use("segment_index"), kit.divide(kit.to_f64(use("j")), builder.number(16))
                ),
            ),
            kit.if_else(
                kit.and_(kit.equal(use("segment_index"), builder.number(0)), kit.equal(use("j"), builder.number(0))),
                canvas_call("canvas_move", canvas, builder.field(use("point"), "x"), builder.field(use("point"), "y")),
                canvas_call(
                    "canvas_line_to", canvas, builder.field(use("point"), "x"), builder.field(use("point"), "y")
                ),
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
        ("vec", "vec_llvm.atz"),
        ("enum", "enum_llvm.atz"),
        ("option", "option_llvm.atz"),
        ("types", editor_types.FILE),
        ("math", math_llvm.FILE),
        ("libc", "libc_core.atz"),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    statements.append(
        builder.let(
            "point_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(*[entry(field, builder.use("type_f64")) for field in POINT_FIELDS]),
            ),
        )
    )
    # the nearest segment: its index and the parameter along it, none of an empty spline
    statements.append(
        builder.let(
            "nearest_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("segment", builder.use("type_usize")), entry("u", builder.use("type_f64"))),
            ),
        )
    )
    statements.append(
        builder.let(
            "nearest_option_definition",
            builder.call(builder.field(builder.use("option"), "type"), builder.use("nearest_type")),
        )
    )
    for f64, field in [("type", "type"), ("some", "some"), ("none", "none")]:
        statements.append(
            builder.let("nearest_option_" + f64, builder.field(builder.use("nearest_option_definition"), field))
        )
    enum(builder, statements, "geometry", GEOMETRIES)
    enum(builder, statements, "interpolation", INTERPOLATIONS)
    vec(builder, statements, "interpolations", "interpolation_type")
    record(
        builder,
        statements,
        "node",
        [(column, "type_f64") for column in NODE_COLUMNS]
        + [("geometry", "geometry_type"), ("channels", "f64s_type"), ("interpolations", "interpolations_type")],
    )
    record(
        builder,
        statements,
        "segment",
        [(column, "type_f64") for column in CONTROL_COLUMNS] + [("lengths", "f64s_type")],
    )
    record(
        builder,
        statements,
        "sample",
        [(column, "type_f64") for column in SAMPLE_COLUMNS] + [("segment", "type_usize"), ("channels", "f64s_type")],
    )
    # the vecs of those (their constructors are the `*_new` dependencies below, so the vec's own is `_vec_new`)
    for name, element in [("segments", "segment_type"), ("samples", "sample_type")]:
        statements.append(
            builder.let(
                name + "_definition", builder.call(builder.field(builder.use("vec"), "type"), builder.use(element))
            )
        )
        for part in ["type", "ref", "mut"]:
            statements.append(
                builder.let(
                    name + "_" + part,
                    builder.field(builder.use(name + "_definition"), "type" if part == "type" else part),
                )
            )
        statements.append(builder.let(name + "_vec_new", builder.field(builder.use(name + "_definition"), "new")))
    vec(builder, statements, "nodes", "node_type")
    record(builder, statements, "spline", [("nodes", "nodes_type"), ("channel_count", "type_usize")])
    use = builder.use
    f64 = kit.f64

    def math_call(function, *arguments):
        return kit.library_call("math", function, *arguments)

    def types_call(function, *arguments):
        return kit.library_call("types", function, *arguments)

    def assign(name, value):
        return builder.module_builder.set(use(name), value)

    def field_of(record_value, name):
        return builder.field(record_value, name)

    def element_field(elements, name, i):
        """The place of the field `name` of element `i` of the vec `elements` (segments, samples, track samples)."""
        return builder.field(kit.call_method(elements, "at", i), name)

    def node_place(spline, i):
        return node_at(kit, builder, spline, i)

    def node_field(spline, name, i):
        """The place of the field `name` of node `i` of the spline `spline`."""
        return builder.field(node_place(spline, i), name)

    def channel_place(spline, i, channel):
        return channel_at(kit, builder, spline, i, channel)

    def interpolation_place(spline, i, channel):
        return interpolation_at(kit, builder, spline, i, channel)

    def geometry_constant(name):
        """The geometry constant `name`."""
        return builder.call(kit.lower_use("geometry_" + name), builder.tuple())

    def interpolation_constant(name):
        """The interpolation constant `name`."""
        return builder.call(kit.lower_use("interpolation_" + name), builder.tuple())

    def length_entry(segments, i, j):
        """The arc length table entry `j` of segment `i`."""
        return kit.call_method(element_field(segments, "lengths", i), "at", j)

    def zeros(name, count):
        """Statements binding `name` to a new owned `f64s` of `count` zeros (a solve's scratch)."""
        return [builder.let(name, kit.call("f64s_new", builder.tuple())), kit.call_method(use(name), "zeroed", count)]

    kit.dependency(
        statements,
        "spline_new",
        ["channel_count"],
        ["type_usize"],
        "spline_type",
        builder.return_(
            kit.call(
                "spline_make",
                builder.record(
                    entry("nodes", kit.call("nodes_new", builder.tuple())), entry("channel_count", use("channel_count"))
                ),
            )
        ),
    )
    kit.dependency(
        statements,
        "spline_count",
        ["spline"],
        ["spline_ref"],
        "type_usize",
        builder.return_(
            builder.module_builder.as_(
                builder.field(field_of(use("spline"), "nodes"), "len"), kit.lower_use("type_usize")
            )
        ),
    )
    # The geometries and interpolations by name (a document's), and back; an unknown name traps.
    for name, variants, constant in [
        ("geometry", GEOMETRIES, geometry_constant),
        ("interpolation", INTERPOLATIONS, interpolation_constant),
    ]:
        for variant in variants:
            kit.text(statements, "name_%s_%s" % (name, variant), variant)
        kit.dependency(
            statements,
            "spline_%s_name" % name,
            ["value"],
            [name + "_type"],
            "string_type",
            builder.return_(
                builder.match_of(
                    use("value"),
                    "_",
                    None,
                    *[entry(variant, kit.string_constant("name_%s_%s" % (name, variant))) for variant in variants],
                )
            ),
        )
        kit.dependency(
            statements,
            "spline_%s_of_name" % name,
            ["name"],
            ["string_type"],
            name + "_type",
            builder.sequence(
                *[
                    kit.if_(
                        kit.library_call(
                            "types", "string_equal", use("name"), kit.string_constant("name_%s_%s" % (name, variant))
                        ),
                        kit.return_(constant(variant)),
                    )
                    for variant in variants
                ],
                trap(builder),
            ),
        )
        kit.dependency(
            statements,
            "spline_%s_index" % name,
            ["value"],
            [name + "_type"],
            "type_i32",
            builder.return_(builder.module_builder.as_(use("value"), kit.lower_use("type_i32"))),
        )
    # A zeroed node of the spline's channel count (owned).
    kit.dependency(
        statements,
        "spline_node_new",
        ["spline"],
        ["spline_ref"],
        "node_type",
        builder.sequence(
            builder.let("channel_values", kit.call("f64s_new", builder.tuple())),
            builder.let("interpolation_values", kit.call("interpolations_new", builder.tuple())),
            kit.for_(
                "__channel",
                kit.number(0, "type_usize"),
                field_of(use("spline"), "channel_count"),
                "channels",
                kit.call_method(use("channel_values"), "push", f64(0)),
                kit.call_method(use("interpolation_values"), "push", interpolation_constant("step")),
            ),
            builder.return_(
                kit.call(
                    "node_make",
                    builder.record(
                        *[entry(column, f64(0)) for column in NODE_COLUMNS],
                        entry("geometry", geometry_constant("line")),
                        entry("channels", kit.call_method(use("channel_values"), "move", builder.tuple())),
                        entry("interpolations", kit.call_method(use("interpolation_values"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    kit.dependency(
        statements,
        "spline_push",
        ["spline"],
        ["spline_mut"],
        "type_usize",
        builder.sequence(
            builder.let("i", kit.call("spline_count", use("spline"))),
            kit.call_method(field_of(use("spline"), "nodes"), "push", kit.call("spline_node_new", use("spline"))),
            builder.return_(use("i")),
        ),
    )
    kit.dependency(
        statements,
        "spline_insert",
        ["spline", "i"],
        ["spline_mut", "type_usize"],
        "type_void",
        kit.call_method(
            field_of(use("spline"), "nodes"),
            "insert",
            builder.tuple(use("i"), kit.call("spline_node_new", use("spline"))),
        ),
    )
    kit.dependency(
        statements,
        "spline_remove",
        ["spline", "i"],
        ["spline_mut", "type_usize"],
        "type_void",
        # the removed node, bound so it drops (an owned temporary cannot be dropped in place)
        builder.sequence(builder.let("gone", kit.call_method(field_of(use("spline"), "nodes"), "remove", use("i")))),
    )
    kit.dependency(
        statements,
        "spline_clear",
        ["spline"],
        ["spline_mut"],
        "type_void",
        kit.call_method(field_of(use("spline"), "nodes"), "clear", builder.tuple()),
    )
    kit.dependency(
        statements,
        "spline_copy",
        ["destination", "source"],
        ["spline_mut", "spline_ref"],
        "type_void",
        builder.sequence(
            kit.call("spline_clear", use("destination")),
            kit.set(field_of(use("destination"), "channel_count"), field_of(use("source"), "channel_count")),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                kit.call("spline_count", use("source")),
                "nodes",
                builder.let("j", kit.call("spline_push", use("destination"))),
                *[
                    kit.set(
                        node_field(use("destination"), column, use("j")), node_field(use("source"), column, use("i"))
                    )
                    for column in NODE_COLUMNS + ["geometry"]
                ],
                kit.for_(
                    "channel",
                    kit.number(0, "type_usize"),
                    field_of(use("source"), "channel_count"),
                    "channels",
                    kit.set(
                        channel_place(use("destination"), use("j"), use("channel")),
                        channel_place(use("source"), use("i"), use("channel")),
                    ),
                    kit.set(
                        interpolation_place(use("destination"), use("j"), use("channel")),
                        interpolation_place(use("source"), use("i"), use("channel")),
                    ),
                ),
            ),
        ),
    )
    for name in ["segments", "samples"]:
        kit.dependency(
            statements,
            name + "_new",
            [],
            [],
            name + "_type",
            builder.return_(kit.call(name + "_vec_new", builder.tuple())),
        )
    # A zeroed segment (owned): its arc length table has its SUBDIVISIONS + 1 entries.
    kit.dependency(
        statements,
        "segment_zero",
        [],
        [],
        "segment_type",
        builder.sequence(
            *zeros("lengths", builder.number(SUBDIVISIONS + 1)),
            builder.return_(
                kit.call(
                    "segment_make",
                    builder.record(
                        *[entry(column, f64(0)) for column in CONTROL_COLUMNS],
                        entry("lengths", kit.call_method(use("lengths"), "move", builder.tuple())),
                    ),
                )
            ),
        ),
    )
    # The segments vec resized to `count` zeroed segments.
    kit.dependency(
        statements,
        "segments_resize",
        ["segments", "count"],
        ["segments_mut", "type_usize"],
        "type_void",
        builder.sequence(
            kit.call_method(use("segments"), "clear", builder.tuple()),
            kit.for_(
                "__zero",
                kit.number(0, "type_usize"),
                use("count"),
                "zeros",
                kit.call_method(use("segments"), "push", kit.call("segment_zero")),
            ),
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
    # reflections `spline_prepare` makes).
    kit.dependency(
        statements,
        "spline_catmull",
        [point + axis for point in "abcd" for axis in "xy"] + ["segments", "i"],
        ["type_f64"] * 8 + ["segments_mut", "type_usize"],
        "type_void",
        builder.sequence(
            # knot intervals: square roots of the chords (centripetal), never zero
            builder.let(
                "interval_0",
                kit.fmax(
                    kit.sqrt(
                        math_call("math_hypot", kit.subtract(use("bx"), use("ax")), kit.subtract(use("by"), use("ay")))
                    ),
                    builder.number(1e-6),
                ),
            ),
            builder.let(
                "interval_1",
                kit.fmax(
                    kit.sqrt(
                        math_call("math_hypot", kit.subtract(use("cx"), use("bx")), kit.subtract(use("cy"), use("by")))
                    ),
                    builder.number(1e-6),
                ),
            ),
            builder.let(
                "interval_2",
                kit.fmax(
                    kit.sqrt(
                        math_call("math_hypot", kit.subtract(use("dx"), use("cx")), kit.subtract(use("dy"), use("cy")))
                    ),
                    builder.number(1e-6),
                ),
            ),
            *[
                builder.let(
                    "tangent_start_" + axis,
                    kit.multiply(
                        use("interval_1"),
                        kit.add(
                            kit.subtract(
                                kit.divide(kit.subtract(use("b" + axis), use("a" + axis)), use("interval_0")),
                                kit.divide(
                                    kit.subtract(use("c" + axis), use("a" + axis)),
                                    kit.add(use("interval_0"), use("interval_1")),
                                ),
                            ),
                            kit.divide(kit.subtract(use("c" + axis), use("b" + axis)), use("interval_1")),
                        ),
                    ),
                )
                for axis in "xy"
            ],
            *[
                builder.let(
                    "tangent_end_" + axis,
                    kit.multiply(
                        use("interval_1"),
                        kit.add(
                            kit.subtract(
                                kit.divide(kit.subtract(use("c" + axis), use("b" + axis)), use("interval_1")),
                                kit.divide(
                                    kit.subtract(use("d" + axis), use("b" + axis)),
                                    kit.add(use("interval_1"), use("interval_2")),
                                ),
                            ),
                            kit.divide(kit.subtract(use("d" + axis), use("c" + axis)), use("interval_2")),
                        ),
                    ),
                )
                for axis in "xy"
            ],
            *set_controls(
                use("segments"),
                use("i"),
                [
                    use("bx"),
                    kit.add(use("bx"), kit.divide(use("tangent_start_x"), builder.number(3))),
                    kit.subtract(use("cx"), kit.divide(use("tangent_end_x"), builder.number(3))),
                    use("cx"),
                ],
                [
                    use("by"),
                    kit.add(use("by"), kit.divide(use("tangent_start_y"), builder.number(3))),
                    kit.subtract(use("cy"), kit.divide(use("tangent_end_y"), builder.number(3))),
                    use("cy"),
                ],
            ),
        ),
    )

    def bezier(control_0, control_1, control_2, control_3, parameter):
        complement = kit.subtract(builder.number(1), parameter)
        return kit.add(
            kit.add(
                kit.multiply(kit.multiply(kit.multiply(complement, complement), complement), control_0),
                kit.multiply(
                    kit.multiply(kit.multiply(builder.number(3), kit.multiply(complement, complement)), parameter),
                    control_1,
                ),
            ),
            kit.add(
                kit.multiply(
                    kit.multiply(kit.multiply(builder.number(3), complement), kit.multiply(parameter, parameter)),
                    control_2,
                ),
                kit.multiply(kit.multiply(kit.multiply(parameter, parameter), parameter), control_3),
            ),
        )

    def bezier_second_derivative(control_0, control_1, control_2, control_3, parameter):
        """The second derivative: 6 ((1 - u) (c2 - 2 c1 + c0) + u (c3 - 2 c2 + c1))."""
        complement = kit.subtract(builder.number(1), parameter)
        return kit.multiply(
            builder.number(6),
            kit.add(
                kit.multiply(
                    complement, kit.add(kit.subtract(control_2, kit.multiply(builder.number(2), control_1)), control_0)
                ),
                kit.multiply(
                    parameter, kit.add(kit.subtract(control_3, kit.multiply(builder.number(2), control_2)), control_1)
                ),
            ),
        )

    def bezier_derivative(control_0, control_1, control_2, control_3, parameter):
        complement = kit.subtract(builder.number(1), parameter)
        return kit.add(
            kit.add(
                kit.multiply(
                    kit.multiply(builder.number(3), kit.multiply(complement, complement)),
                    kit.subtract(control_1, control_0),
                ),
                kit.multiply(
                    kit.multiply(kit.multiply(builder.number(6), complement), parameter),
                    kit.subtract(control_2, control_1),
                ),
            ),
            kit.multiply(
                kit.multiply(builder.number(3), kit.multiply(parameter, parameter)), kit.subtract(control_3, control_2)
            ),
        )

    # The position and unit tangent at parameter u of the prepared segment `i`.
    kit.dependency(
        statements,
        "spline_point",
        ["segments", "i", "u"],
        ["segments_ref", "type_usize", "type_f64"],
        "point_type",
        builder.sequence(
            *[builder.let(column, element_field(use("segments"), column, use("i"))) for column in CONTROL_COLUMNS],
            builder.let("position_x", bezier(use("x0"), use("x1"), use("x2"), use("x3"), use("u"))),
            builder.let("position_y", bezier(use("y0"), use("y1"), use("y2"), use("y3"), use("u"))),
            builder.let("derivative_x", bezier_derivative(use("x0"), use("x1"), use("x2"), use("x3"), use("u"))),
            builder.let("derivative_y", bezier_derivative(use("y0"), use("y1"), use("y2"), use("y3"), use("u"))),
            # the unit tangent (the zero vector where the derivative vanishes: coincident nodes)
            builder.let("derivative_length", math_call("math_hypot", use("derivative_x"), use("derivative_y"))),
            builder.let(
                "tangent_divisor",
                kit.if_else(kit.greater(use("derivative_length"), builder.number(0)), use("derivative_length"), f64(1)),
            ),
            builder.return_(
                kit.make(
                    "point_type",
                    x=use("position_x"),
                    y=use("position_y"),
                    tangent_x=kit.divide(use("derivative_x"), use("tangent_divisor")),
                    tangent_y=kit.divide(use("derivative_y"), use("tangent_divisor")),
                )
            ),
        ),
    )
    # The arc length table of the prepared segment `i`.
    kit.dependency(
        statements,
        "spline_measure",
        ["segments", "i"],
        ["segments_mut", "type_usize"],
        "type_void",
        builder.sequence(
            builder.let("accumulated", f64(0)),
            builder.let("previous_x", element_field(use("segments"), "x0", use("i"))),
            builder.let("previous_y", element_field(use("segments"), "y0", use("i"))),
            kit.set(length_entry(use("segments"), use("i"), builder.number(0)), f64(0)),
            kit.for_(
                "j",
                kit.number(1, "type_usize"),
                builder.number(SUBDIVISIONS + 1),
                "steps",
                builder.let(
                    "point",
                    kit.call(
                        "spline_point",
                        use("segments"),
                        use("i"),
                        kit.divide(kit.to_f64(use("j")), builder.number(SUBDIVISIONS)),
                    ),
                ),
                builder.let("next_x", builder.field(use("point"), "x")),
                builder.let("next_y", builder.field(use("point"), "y")),
                assign(
                    "accumulated",
                    kit.add(
                        use("accumulated"),
                        math_call(
                            "math_hypot",
                            kit.subtract(use("next_x"), use("previous_x")),
                            kit.subtract(use("next_y"), use("previous_y")),
                        ),
                    ),
                ),
                assign("previous_x", use("next_x")),
                assign("previous_y", use("next_y")),
                kit.set(length_entry(use("segments"), use("i"), use("j")), use("accumulated")),
            ),
        ),
    )

    def scratch(name, j):
        """The solve's scratch column `name` at `j`."""
        return kit.call_method(use(name), "at", j)

    # The natural spline through the nodes from..to (a run of natural segments): second derivatives by the Thomas
    # algorithm over chord-length knots, then each segment's Bézier.
    kit.dependency(
        statements,
        "spline_natural",
        ["spline", "segments", "from", "to"],
        ["spline_ref", "segments_mut", "type_usize", "type_usize"],
        "type_void",
        builder.sequence(
            builder.let("segment_count", kit.subtract(use("to"), use("from"))),
            # per node j: chord (chord to the next), second_x, second_y (second derivatives), c' and dx', dy' of the
            # elimination
            *[
                statement
                for name in ["chord", "second_x", "second_y", "modified_upper", "modified_right_x", "modified_right_y"]
                for statement in zeros(name, kit.add(use("segment_count"), builder.number(1)))
            ],
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                use("segment_count"),
                "chords",
                builder.let("start_index", kit.add(use("from"), use("j"))),
                builder.let("end_index", kit.add(use("start_index"), builder.number(1))),
                kit.set(
                    scratch("chord", use("j")),
                    kit.fmax(
                        math_call(
                            "math_hypot",
                            kit.subtract(
                                node_x(use("spline"), use("end_index")), node_x(use("spline"), use("start_index"))
                            ),
                            kit.subtract(
                                node_y(use("spline"), use("end_index")), node_y(use("spline"), use("start_index"))
                            ),
                        ),
                        builder.number(1e-6),
                    ),
                ),
            ),
            # forward elimination over the interior nodes 1..n-1 (the ends' second derivatives are 0)
            kit.for_(
                "j",
                kit.number(1, "type_usize"),
                use("segment_count"),
                "forward",
                builder.let("previous_chord", scratch("chord", kit.subtract(use("j"), builder.number(1)))),
                builder.let("next_chord", scratch("chord", use("j"))),
                builder.let("previous_index", kit.subtract(kit.add(use("from"), use("j")), builder.number(1))),
                builder.let("current_index", kit.add(use("from"), use("j"))),
                builder.let("next_index", kit.add(kit.add(use("from"), use("j")), builder.number(1))),
                builder.let(
                    "diagonal", kit.multiply(builder.number(2), kit.add(use("previous_chord"), use("next_chord")))
                ),
                builder.let(
                    "previous_modified_upper",
                    kit.if_else(
                        kit.greater(use("j"), builder.number(1)),
                        builder.module_builder.as_(
                            scratch("modified_upper", kit.subtract(use("j"), builder.number(1))),
                            kit.lower_use("type_f64"),
                        ),
                        f64(0),
                    ),
                ),
                builder.let(
                    "denominator",
                    kit.subtract(use("diagonal"), kit.multiply(use("previous_chord"), use("previous_modified_upper"))),
                ),
                kit.set(scratch("modified_upper", use("j")), kit.divide(use("next_chord"), use("denominator"))),
                *[
                    builder.sequence(
                        builder.let(
                            "right_side_" + axis,
                            kit.multiply(
                                builder.number(6),
                                kit.subtract(
                                    kit.divide(
                                        kit.subtract(
                                            node_field(use("spline"), axis, use("next_index")),
                                            node_field(use("spline"), axis, use("current_index")),
                                        ),
                                        use("next_chord"),
                                    ),
                                    kit.divide(
                                        kit.subtract(
                                            node_field(use("spline"), axis, use("current_index")),
                                            node_field(use("spline"), axis, use("previous_index")),
                                        ),
                                        use("previous_chord"),
                                    ),
                                ),
                            ),
                        ),
                        builder.let(
                            "previous_modified_right_" + axis,
                            kit.if_else(
                                kit.greater(use("j"), builder.number(1)),
                                builder.module_builder.as_(
                                    scratch("modified_right_" + axis, kit.subtract(use("j"), builder.number(1))),
                                    kit.lower_use("type_f64"),
                                ),
                                f64(0),
                            ),
                        ),
                        kit.set(
                            scratch("modified_right_" + axis, use("j")),
                            kit.divide(
                                kit.subtract(
                                    use("right_side_" + axis),
                                    kit.multiply(use("previous_chord"), use("previous_modified_right_" + axis)),
                                ),
                                use("denominator"),
                            ),
                        ),
                    )
                    for axis in "xy"
                ],
            ),
            # back substitution
            builder.let("back_index", kit.subtract(use("segment_count"), builder.number(1))),
            kit.loop(
                "back",
                kit.if_(kit.less(use("back_index"), builder.number(1)), kit.break_("back")),
                *[
                    kit.set(
                        scratch("second_" + axis, use("back_index")),
                        kit.subtract(
                            scratch("modified_right_" + axis, use("back_index")),
                            kit.multiply(
                                scratch("modified_upper", use("back_index")),
                                scratch("second_" + axis, kit.add(use("back_index"), builder.number(1))),
                            ),
                        ),
                    )
                    for axis in "xy"
                ],
                assign("back_index", kit.subtract(use("back_index"), builder.number(1))),
            ),
            # each segment's Bézier: the end derivatives of its cubic
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                use("segment_count"),
                "segments",
                builder.let("chord", scratch("chord", use("j"))),
                builder.let("start_index", kit.add(use("from"), use("j"))),
                builder.let("end_index", kit.add(use("start_index"), builder.number(1))),
                *[
                    statement
                    for axis in "xy"
                    for statement in [
                        builder.let("second_start_" + axis, scratch("second_" + axis, use("j"))),
                        builder.let(
                            "second_end_" + axis, scratch("second_" + axis, kit.add(use("j"), builder.number(1)))
                        ),
                        builder.let(
                            "slope_" + axis,
                            kit.divide(
                                kit.subtract(
                                    node_field(use("spline"), axis, use("end_index")),
                                    node_field(use("spline"), axis, use("start_index")),
                                ),
                                use("chord"),
                            ),
                        ),
                        builder.let(
                            "derivative_start_" + axis,
                            kit.subtract(
                                use("slope_" + axis),
                                kit.divide(
                                    kit.multiply(
                                        use("chord"),
                                        kit.add(
                                            kit.multiply(builder.number(2), use("second_start_" + axis)),
                                            use("second_end_" + axis),
                                        ),
                                    ),
                                    builder.number(6),
                                ),
                            ),
                        ),
                        builder.let(
                            "derivative_end_" + axis,
                            kit.add(
                                use("slope_" + axis),
                                kit.divide(
                                    kit.multiply(
                                        use("chord"),
                                        kit.add(
                                            use("second_start_" + axis),
                                            kit.multiply(builder.number(2), use("second_end_" + axis)),
                                        ),
                                    ),
                                    builder.number(6),
                                ),
                            ),
                        ),
                    ]
                ],
                *set_controls(
                    use("segments"),
                    use("start_index"),
                    [
                        node_x(use("spline"), use("start_index")),
                        kit.add(
                            node_x(use("spline"), use("start_index")),
                            kit.divide(kit.multiply(use("derivative_start_x"), use("chord")), builder.number(3)),
                        ),
                        kit.subtract(
                            node_x(use("spline"), use("end_index")),
                            kit.divide(kit.multiply(use("derivative_end_x"), use("chord")), builder.number(3)),
                        ),
                        node_x(use("spline"), use("end_index")),
                    ],
                    [
                        node_y(use("spline"), use("start_index")),
                        kit.add(
                            node_y(use("spline"), use("start_index")),
                            kit.divide(kit.multiply(use("derivative_start_y"), use("chord")), builder.number(3)),
                        ),
                        kit.subtract(
                            node_y(use("spline"), use("end_index")),
                            kit.divide(kit.multiply(use("derivative_end_y"), use("chord")), builder.number(3)),
                        ),
                        node_y(use("spline"), use("end_index")),
                    ],
                ),
            ),
        ),
    )

    # Hobby's velocity function (tension 1): the handle length over a third of the chord, for departure angle th and
    # arrival angle ph.
    kit.dependency(
        statements,
        "spline_hobby_velocity",
        ["departure", "arrival"],
        ["type_f64", "type_f64"],
        "type_f64",
        builder.sequence(
            builder.let("sine_departure", math_call("math_sin", use("departure"))),
            builder.let("sine_arrival", math_call("math_sin", use("arrival"))),
            builder.let("cosine_departure", math_call("math_cos", use("departure"))),
            builder.let("cosine_arrival", math_call("math_cos", use("arrival"))),
            builder.return_(
                kit.divide(
                    kit.add(
                        builder.number(2),
                        kit.multiply(
                            kit.multiply(
                                kit.multiply(
                                    builder.number(SQUARE_ROOT_TWO),
                                    kit.subtract(
                                        use("sine_departure"), kit.divide(use("sine_arrival"), builder.number(16))
                                    ),
                                ),
                                kit.subtract(
                                    use("sine_arrival"), kit.divide(use("sine_departure"), builder.number(16))
                                ),
                            ),
                            kit.subtract(use("cosine_departure"), use("cosine_arrival")),
                        ),
                    ),
                    kit.add(
                        kit.add(
                            builder.number(1),
                            kit.multiply(builder.number(HOBBY_DEPARTURE_WEIGHT), use("cosine_departure")),
                        ),
                        kit.multiply(builder.number(HOBBY_ARRIVAL_WEIGHT), use("cosine_arrival")),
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
    kit.dependency(
        statements,
        "spline_hobby",
        ["spline", "segments", "from", "to"],
        ["spline_ref", "segments_mut", "type_usize", "type_usize"],
        "type_void",
        builder.sequence(
            builder.let("segment_count", kit.subtract(use("to"), use("from"))),
            # per node j: chord_length and chord_angle (the chord to the next node: length and angle), turning, the row
            # (lower, diagonal, upper, right_side) and the elimination's c', then departure
            *[
                statement
                for name in [
                    "chord_length",
                    "chord_angle",
                    "turning",
                    "lower",
                    "diagonal",
                    "upper",
                    "right_side",
                    "modified_upper",
                    "departure",
                ]
                for statement in zeros(name, kit.add(use("segment_count"), builder.number(1)))
            ],
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                use("segment_count"),
                "chords",
                builder.let("start_index", kit.add(use("from"), use("j"))),
                builder.let("end_index", kit.add(use("start_index"), builder.number(1))),
                builder.let(
                    "chord_x",
                    kit.subtract(node_x(use("spline"), use("end_index")), node_x(use("spline"), use("start_index"))),
                ),
                builder.let(
                    "chord_y",
                    kit.subtract(node_y(use("spline"), use("end_index")), node_y(use("spline"), use("start_index"))),
                ),
                kit.set(
                    hobby_value("chord_length", use("j")),
                    kit.fmax(math_call("math_hypot", use("chord_x"), use("chord_y")), builder.number(1e-6)),
                ),
                kit.set(hobby_value("chord_angle", use("j")), math_call("math_atan2", use("chord_y"), use("chord_x"))),
            ),
            # the turning angles: the angle from the previous chord to the next (atan2 of their cross and dot)
            kit.set(hobby_value("turning", builder.number(0)), f64(0)),
            kit.set(hobby_value("turning", use("segment_count")), f64(0)),
            kit.for_(
                "j",
                kit.number(1, "type_usize"),
                use("segment_count"),
                "turns",
                builder.let("previous_index", kit.subtract(kit.add(use("from"), use("j")), builder.number(1))),
                builder.let("current_index", kit.add(use("from"), use("j"))),
                builder.let("next_index", kit.add(kit.add(use("from"), use("j")), builder.number(1))),
                builder.let(
                    "incoming_x",
                    kit.subtract(
                        node_x(use("spline"), use("current_index")), node_x(use("spline"), use("previous_index"))
                    ),
                ),
                builder.let(
                    "incoming_y",
                    kit.subtract(
                        node_y(use("spline"), use("current_index")), node_y(use("spline"), use("previous_index"))
                    ),
                ),
                builder.let(
                    "outgoing_x",
                    kit.subtract(node_x(use("spline"), use("next_index")), node_x(use("spline"), use("current_index"))),
                ),
                builder.let(
                    "outgoing_y",
                    kit.subtract(node_y(use("spline"), use("next_index")), node_y(use("spline"), use("current_index"))),
                ),
                kit.set(
                    hobby_value("turning", use("j")),
                    math_call(
                        "math_atan2",
                        kit.subtract(
                            kit.multiply(use("incoming_x"), use("outgoing_y")),
                            kit.multiply(use("incoming_y"), use("outgoing_x")),
                        ),
                        kit.add(
                            kit.multiply(use("incoming_x"), use("outgoing_x")),
                            kit.multiply(use("incoming_y"), use("outgoing_y")),
                        ),
                    ),
                ),
            ),
            kit.if_else(
                kit.equal(use("segment_count"), builder.number(1)),
                builder.sequence(
                    kit.set(hobby_value("departure", builder.number(0)), f64(0)),
                    kit.set(hobby_value("departure", builder.number(1)), f64(0)),
                ),
                builder.sequence(
                    # the rows of th_1..th_n-1
                    kit.for_(
                        "j",
                        kit.number(1, "type_usize"),
                        use("segment_count"),
                        "rows",
                        builder.let(
                            "previous_length", hobby_value("chord_length", kit.subtract(use("j"), builder.number(1)))
                        ),
                        builder.let("next_length", hobby_value("chord_length", use("j"))),
                        kit.set(hobby_value("lower", use("j")), kit.divide(builder.number(1), use("previous_length"))),
                        kit.set(
                            hobby_value("diagonal", use("j")),
                            kit.add(
                                kit.divide(builder.number(2), use("previous_length")),
                                kit.divide(builder.number(2), use("next_length")),
                            ),
                        ),
                        kit.set(hobby_value("upper", use("j")), kit.divide(builder.number(1), use("next_length"))),
                        kit.set(
                            hobby_value("right_side", use("j")),
                            kit.subtract(
                                kit.divide(
                                    kit.multiply(builder.number(-2), hobby_value("turning", use("j"))),
                                    use("previous_length"),
                                ),
                                kit.divide(
                                    hobby_value("turning", kit.add(use("j"), builder.number(1))), use("next_length")
                                ),
                            ),
                        ),
                    ),
                    # the curl ends: th_0 = -psi_1 - th_1 into row 1, th_n = -th_n-1 into row n-1
                    kit.set(
                        hobby_value("diagonal", builder.number(1)),
                        kit.subtract(
                            hobby_value("diagonal", builder.number(1)), hobby_value("lower", builder.number(1))
                        ),
                    ),
                    kit.set(
                        hobby_value("right_side", builder.number(1)),
                        kit.add(
                            hobby_value("right_side", builder.number(1)),
                            kit.multiply(
                                hobby_value("lower", builder.number(1)), hobby_value("turning", builder.number(1))
                            ),
                        ),
                    ),
                    kit.set(hobby_value("lower", builder.number(1)), f64(0)),
                    builder.let("last", kit.subtract(use("segment_count"), builder.number(1))),
                    kit.set(
                        hobby_value("diagonal", use("last")),
                        kit.subtract(hobby_value("diagonal", use("last")), hobby_value("upper", use("last"))),
                    ),
                    kit.set(hobby_value("upper", use("last")), f64(0)),
                    # forward elimination
                    kit.for_(
                        "j",
                        kit.number(1, "type_usize"),
                        use("segment_count"),
                        "forward",
                        builder.let(
                            "previous_modified_upper",
                            kit.if_else(
                                kit.greater(use("j"), builder.number(1)),
                                builder.module_builder.as_(
                                    hobby_value("modified_upper", kit.subtract(use("j"), builder.number(1))),
                                    kit.lower_use("type_f64"),
                                ),
                                f64(0),
                            ),
                        ),
                        builder.let(
                            "previous_modified_right",
                            kit.if_else(
                                kit.greater(use("j"), builder.number(1)),
                                builder.module_builder.as_(
                                    hobby_value("departure", kit.subtract(use("j"), builder.number(1))),
                                    kit.lower_use("type_f64"),
                                ),
                                f64(0),
                            ),
                        ),
                        builder.let(
                            "denominator",
                            kit.subtract(
                                hobby_value("diagonal", use("j")),
                                kit.multiply(hobby_value("lower", use("j")), use("previous_modified_upper")),
                            ),
                        ),
                        kit.set(
                            hobby_value("modified_upper", use("j")),
                            kit.divide(hobby_value("upper", use("j")), use("denominator")),
                        ),
                        kit.set(
                            hobby_value("departure", use("j")),
                            kit.divide(
                                kit.subtract(
                                    hobby_value("right_side", use("j")),
                                    kit.multiply(hobby_value("lower", use("j")), use("previous_modified_right")),
                                ),
                                use("denominator"),
                            ),
                        ),
                    ),
                    # back substitution (departure holds r' until replaced)
                    builder.let("back_index", kit.subtract(use("segment_count"), builder.number(2))),
                    kit.loop(
                        "back",
                        kit.if_(kit.less(use("back_index"), builder.number(1)), kit.break_("back")),
                        kit.set(
                            hobby_value("departure", use("back_index")),
                            kit.subtract(
                                hobby_value("departure", use("back_index")),
                                kit.multiply(
                                    hobby_value("modified_upper", use("back_index")),
                                    hobby_value("departure", kit.add(use("back_index"), builder.number(1))),
                                ),
                            ),
                        ),
                        assign("back_index", kit.subtract(use("back_index"), builder.number(1))),
                    ),
                    kit.set(
                        hobby_value("departure", builder.number(0)),
                        kit.subtract(
                            kit.subtract(f64(0), hobby_value("turning", builder.number(1))),
                            hobby_value("departure", builder.number(1)),
                        ),
                    ),
                    kit.set(
                        hobby_value("departure", use("segment_count")),
                        kit.subtract(f64(0), hobby_value("departure", use("last"))),
                    ),
                ),
            ),
            # each segment's Bézier
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                use("segment_count"),
                "segments",
                builder.let("start_index", kit.add(use("from"), use("j"))),
                builder.let("end_index", kit.add(use("start_index"), builder.number(1))),
                # (the angles as locals, named apart from the scratch columns)
                builder.let("departure_angle", hobby_value("departure", use("j"))),
                builder.let(
                    "arrival_angle",
                    kit.subtract(
                        kit.subtract(f64(0), hobby_value("turning", kit.add(use("j"), builder.number(1)))),
                        hobby_value("departure", kit.add(use("j"), builder.number(1))),
                    ),
                ),
                builder.let("third_chord", kit.divide(hobby_value("chord_length", use("j")), builder.number(3))),
                builder.let("segment_angle", hobby_value("chord_angle", use("j"))),
                builder.let(
                    "start_handle_length",
                    kit.multiply(
                        use("third_chord"),
                        kit.call("spline_hobby_velocity", use("departure_angle"), use("arrival_angle")),
                    ),
                ),
                builder.let(
                    "end_handle_length",
                    kit.multiply(
                        use("third_chord"),
                        kit.call("spline_hobby_velocity", use("arrival_angle"), use("departure_angle")),
                    ),
                ),
                builder.let("start_direction", kit.add(use("segment_angle"), use("departure_angle"))),
                builder.let("end_direction", kit.subtract(use("segment_angle"), use("arrival_angle"))),
                *set_controls(
                    use("segments"),
                    use("start_index"),
                    [
                        node_x(use("spline"), use("start_index")),
                        kit.add(
                            node_x(use("spline"), use("start_index")),
                            kit.multiply(use("start_handle_length"), math_call("math_cos", use("start_direction"))),
                        ),
                        kit.subtract(
                            node_x(use("spline"), use("end_index")),
                            kit.multiply(use("end_handle_length"), math_call("math_cos", use("end_direction"))),
                        ),
                        node_x(use("spline"), use("end_index")),
                    ],
                    [
                        node_y(use("spline"), use("start_index")),
                        kit.add(
                            node_y(use("spline"), use("start_index")),
                            kit.multiply(use("start_handle_length"), math_call("math_sin", use("start_direction"))),
                        ),
                        kit.subtract(
                            node_y(use("spline"), use("end_index")),
                            kit.multiply(use("end_handle_length"), math_call("math_sin", use("end_direction"))),
                        ),
                        node_y(use("spline"), use("end_index")),
                    ],
                ),
            ),
        ),
    )

    kit.dependency(
        statements,
        "spline_prepare",
        ["spline", "segments"],
        ["spline_ref", "segments_mut"],
        "type_void",
        builder.sequence(
            builder.let("node_count", kit.call("spline_count", use("spline"))),
            builder.let(
                "segment_count",
                kit.if_else(
                    kit.greater(use("node_count"), builder.number(0)),
                    kit.subtract(use("node_count"), builder.number(1)),
                    kit.number(0, "type_usize"),
                ),
            ),
            kit.call("segments_resize", use("segments"), use("segment_count")),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                use("segment_count"),
                "segments",
                builder.let("b", use("i")),
                builder.let("c", kit.add(use("i"), builder.number(1))),
                builder.let("segment_geometry", node_field(use("spline"), "geometry", use("b"))),
                *[
                    builder.let(point + axis, node_field(use("spline"), axis, use(point)))
                    for point in "bc"
                    for axis in "xy"
                ],
                # the neighbours beyond the ends are phantom nodes, the ends' reflections of their neighbours
                *[
                    builder.let(
                        "a" + axis,
                        kit.if_else(
                            kit.equal(use("i"), builder.number(0)),
                            kit.subtract(kit.multiply(builder.number(2), use("b" + axis)), use("c" + axis)),
                            node_field(use("spline"), axis, kit.subtract(use("i"), builder.number(1))),
                        ),
                    )
                    for axis in "xy"
                ],
                *[
                    builder.let(
                        "d" + axis,
                        kit.if_else(
                            kit.greater_equal(kit.add(use("i"), builder.number(2)), use("node_count")),
                            kit.subtract(kit.multiply(builder.number(2), use("c" + axis)), use("b" + axis)),
                            node_field(use("spline"), axis, kit.add(use("i"), builder.number(2))),
                        ),
                    )
                    for axis in "xy"
                ],
                builder.match_of(
                    use("segment_geometry"),
                    "_",
                    None,
                    entry(
                        "line",
                        builder.sequence(
                            *set_controls(
                                use("segments"),
                                use("i"),
                                [
                                    use("bx"),
                                    kit.add(
                                        use("bx"), kit.divide(kit.subtract(use("cx"), use("bx")), builder.number(3))
                                    ),
                                    kit.subtract(
                                        use("cx"), kit.divide(kit.subtract(use("cx"), use("bx")), builder.number(3))
                                    ),
                                    use("cx"),
                                ],
                                [
                                    use("by"),
                                    kit.add(
                                        use("by"), kit.divide(kit.subtract(use("cy"), use("by")), builder.number(3))
                                    ),
                                    kit.subtract(
                                        use("cy"), kit.divide(kit.subtract(use("cy"), use("by")), builder.number(3))
                                    ),
                                    use("cy"),
                                ],
                            ),
                        ),
                    ),
                    entry(
                        "catmull",
                        kit.call(
                            "spline_catmull",
                            *[use(point + axis) for point in "abcd" for axis in "xy"],
                            use("segments"),
                            use("i"),
                        ),
                    ),
                    entry(
                        "bezier",
                        builder.sequence(
                            *set_controls(
                                use("segments"),
                                use("i"),
                                [
                                    use("bx"),
                                    kit.add(use("bx"), node_field(use("spline"), "handle_out_x", use("b"))),
                                    kit.add(use("cx"), node_field(use("spline"), "handle_in_x", use("c"))),
                                    use("cx"),
                                ],
                                [
                                    use("by"),
                                    kit.add(use("by"), node_field(use("spline"), "handle_out_y", use("b"))),
                                    kit.add(use("cy"), node_field(use("spline"), "handle_in_y", use("c"))),
                                    use("cy"),
                                ],
                            ),
                        ),
                    ),
                    entry(
                        "bspline",
                        builder.sequence(
                            *set_controls(
                                use("segments"),
                                use("i"),
                                *[
                                    [
                                        kit.divide(
                                            kit.add(
                                                kit.add(
                                                    use("a" + axis),
                                                    kit.multiply(builder.number(4), use("b" + axis)),
                                                ),
                                                use("c" + axis),
                                            ),
                                            builder.number(6),
                                        ),
                                        kit.divide(
                                            kit.add(kit.multiply(builder.number(2), use("b" + axis)), use("c" + axis)),
                                            builder.number(3),
                                        ),
                                        kit.divide(
                                            kit.add(use("b" + axis), kit.multiply(builder.number(2), use("c" + axis))),
                                            builder.number(3),
                                        ),
                                        kit.divide(
                                            kit.add(
                                                kit.add(
                                                    use("b" + axis),
                                                    kit.multiply(builder.number(4), use("c" + axis)),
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
                    builder.let("run", kit.call("option_usize_none")),
                    kit.for_(
                        "i",
                        kit.number(0, "type_usize"),
                        kit.add(use("segment_count"), builder.number(1)),
                        "runs",
                        builder.let(
                            "in_run",
                            kit.and_(
                                kit.less(use("i"), use("segment_count")),
                                kit.equal(node_field(use("spline"), "geometry", use("i")), geometry_constant(kind)),
                            ),
                        ),
                        kit.if_(
                            use("in_run"),
                            builder.match_of(
                                use("run"),
                                "__run_start",
                                None,
                                entry("none", assign("run", kit.call("option_usize_some", use("i")))),
                                entry("some", builder.sequence()),
                            ),
                        ),
                        kit.if_(
                            kit.not_(use("in_run")),
                            builder.match_of(
                                use("run"),
                                "__run_start",
                                None,
                                entry(
                                    "some",
                                    builder.sequence(
                                        kit.call(solve, use("spline"), use("segments"), use("__run_start"), use("i")),
                                        assign("run", kit.call("option_usize_none")),
                                    ),
                                ),
                                entry("none", builder.sequence()),
                            ),
                        ),
                    ),
                )
                for kind, solve in [("natural", "spline_natural"), ("hobby", "spline_hobby")]
            ],
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                use("segment_count"),
                "measure",
                kit.call("spline_measure", use("segments"), use("i")),
            ),
        ),
    )
    kit.dependency(
        statements,
        "spline_length",
        ["segments"],
        ["segments_ref"],
        "type_f64",
        builder.sequence(
            builder.let("accumulated", f64(0)),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                builder.field(use("segments"), "len"),
                "sum",
                assign(
                    "accumulated",
                    kit.add(use("accumulated"), length_entry(use("segments"), use("i"), builder.number(SUBDIVISIONS))),
                ),
            ),
            builder.return_(use("accumulated")),
        ),
    )

    # --- channels ---
    kit.dependency(
        statements,
        "spline_channel",
        ["spline", "i", "u", "channel"],
        ["spline_ref", "type_usize", "type_f64", "type_usize"],
        "type_f64",
        builder.sequence(
            builder.let("node_count", kit.call("spline_count", use("spline"))),
            builder.let("value_start", channel_place(use("spline"), use("i"), use("channel"))),
            kit.if_(
                kit.greater_equal(kit.add(use("i"), builder.number(1)), use("node_count")),
                kit.return_(use("value_start")),
            ),
            builder.let(
                "value_end", channel_place(use("spline"), kit.add(use("i"), builder.number(1)), use("channel"))
            ),
            builder.match_of(
                interpolation_place(use("spline"), use("i"), use("channel")),
                "_",
                None,
                entry("step", kit.return_(use("value_start"))),
                entry("linear", kit.return_(math_call("math_lerp", use("value_start"), use("value_end"), use("u")))),
                entry(
                    "smooth",
                    kit.return_(
                        math_call(
                            "math_lerp",
                            use("value_start"),
                            use("value_end"),
                            kit.multiply(
                                kit.multiply(use("u"), use("u")),
                                kit.subtract(builder.number(3), kit.multiply(builder.number(2), use("u"))),
                            ),
                        )
                    ),
                ),
                entry("catmull", builder.sequence()),
            ),
            # Catmull-Rom on the values (phantom values beyond the ends: the ends' reflections of their neighbours)
            builder.let(
                "value_before",
                kit.if_else(
                    kit.equal(use("i"), builder.number(0)),
                    kit.subtract(kit.multiply(builder.number(2), use("value_start")), use("value_end")),
                    channel_place(use("spline"), kit.subtract(use("i"), builder.number(1)), use("channel")),
                ),
            ),
            builder.let(
                "value_after",
                kit.if_else(
                    kit.greater_equal(kit.add(use("i"), builder.number(2)), use("node_count")),
                    kit.subtract(kit.multiply(builder.number(2), use("value_end")), use("value_start")),
                    channel_place(use("spline"), kit.add(use("i"), builder.number(2)), use("channel")),
                ),
            ),
            builder.let("u_squared", kit.multiply(use("u"), use("u"))),
            builder.let("u_cubed", kit.multiply(use("u_squared"), use("u"))),
            builder.return_(
                kit.multiply(
                    builder.number(0.5),
                    kit.add(
                        kit.add(
                            kit.multiply(builder.number(2), use("value_start")),
                            kit.multiply(kit.subtract(use("value_end"), use("value_before")), use("u")),
                        ),
                        kit.add(
                            kit.multiply(
                                kit.add(
                                    kit.subtract(
                                        kit.multiply(builder.number(2), use("value_before")),
                                        kit.multiply(builder.number(5), use("value_start")),
                                    ),
                                    kit.subtract(kit.multiply(builder.number(4), use("value_end")), use("value_after")),
                                ),
                                use("u_squared"),
                            ),
                            kit.multiply(
                                kit.add(
                                    kit.subtract(
                                        kit.multiply(builder.number(3), use("value_start")), use("value_before")
                                    ),
                                    kit.subtract(use("value_after"), kit.multiply(builder.number(3), use("value_end"))),
                                ),
                                use("u_cubed"),
                            ),
                        ),
                    ),
                )
            ),
        ),
    )

    # --- sampling by arc length ---
    # The parameter of segment `i` at arc length `length` into it (from its table, linear between entries).
    kit.dependency(
        statements,
        "spline_parameter",
        ["segments", "i", "length"],
        ["segments_ref", "type_usize", "type_f64"],
        "type_f64",
        builder.sequence(
            kit.for_(
                "j",
                kit.number(1, "type_usize"),
                builder.number(SUBDIVISIONS + 1),
                "find",
                builder.let("length_at", length_entry(use("segments"), use("i"), use("j"))),
                kit.if_(
                    kit.greater_equal(use("length_at"), use("length")),
                    builder.let(
                        "length_before",
                        length_entry(use("segments"), use("i"), kit.subtract(use("j"), builder.number(1))),
                    ),
                    builder.let(
                        "fraction",
                        kit.if_else(
                            kit.greater(kit.subtract(use("length_at"), use("length_before")), builder.number(1e-12)),
                            kit.divide(
                                kit.subtract(use("length"), use("length_before")),
                                kit.subtract(use("length_at"), use("length_before")),
                            ),
                            f64(0),
                        ),
                    ),
                    kit.return_(
                        kit.divide(
                            kit.add(kit.to_f64(kit.subtract(use("j"), builder.number(1))), use("fraction")),
                            builder.number(SUBDIVISIONS),
                        )
                    ),
                ),
            ),
            builder.return_(f64(1)),
        ),
    )
    # A sample appended to `out`: segment `i` at `u`, at arc length `s`.
    kit.dependency(
        statements,
        "spline_fill",
        ["spline", "segments", "i", "u", "s", "out"],
        ["spline_ref", "segments_ref", "type_usize", "type_f64", "type_f64", "samples_mut"],
        "type_void",
        builder.sequence(
            builder.let("point", kit.call("spline_point", use("segments"), use("i"), use("u"))),
            builder.let("channel_values", kit.call("f64s_new", builder.tuple())),
            kit.for_(
                "channel",
                kit.number(0, "type_usize"),
                field_of(use("spline"), "channel_count"),
                "channels",
                kit.call_method(
                    use("channel_values"),
                    "push",
                    kit.call("spline_channel", use("spline"), use("i"), use("u"), use("channel")),
                ),
            ),
            kit.call_method(
                use("out"),
                "push",
                kit.call(
                    "sample_make",
                    builder.record(
                        *[entry(column, builder.field(use("point"), column)) for column in POINT_FIELDS],
                        entry("s", use("s")),
                        entry("segment", use("i")),
                        entry("u", use("u")),
                        entry(
                            "t",
                            math_call(
                                "math_lerp",
                                node_field(use("spline"), "t", use("i")),
                                node_field(use("spline"), "t", kit.add(use("i"), builder.number(1))),
                                use("u"),
                            ),
                        ),
                        entry("channels", kit.call_method(use("channel_values"), "move", builder.tuple())),
                    ),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "spline_sample",
        ["spline", "segments", "spacing", "out"],
        ["spline_ref", "segments_ref", "type_f64", "samples_mut"],
        "type_void",
        builder.sequence(
            kit.call_method(use("out"), "clear", builder.tuple()),
            builder.let(
                "segment_count",
                builder.module_builder.as_(builder.field(use("segments"), "len"), kit.lower_use("type_usize")),
            ),
            kit.if_(kit.equal(use("segment_count"), builder.number(0)), kit.return_()),
            builder.let("base", f64(0)),
            builder.let("next", f64(0)),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                use("segment_count"),
                "segments",
                builder.let("segment_length", length_entry(use("segments"), use("i"), builder.number(SUBDIVISIONS))),
                kit.loop(
                    "inside",
                    kit.if_(
                        kit.greater_equal(kit.subtract(use("next"), use("base")), use("segment_length")),
                        kit.break_("inside"),
                    ),
                    builder.let(
                        "u",
                        kit.call("spline_parameter", use("segments"), use("i"), kit.subtract(use("next"), use("base"))),
                    ),
                    kit.call(
                        "spline_fill",
                        use("spline"),
                        use("segments"),
                        use("i"),
                        use("u"),
                        use("next"),
                        use("out"),
                    ),
                    assign("next", kit.add(use("next"), use("spacing"))),
                ),
                assign("base", kit.add(use("base"), use("segment_length"))),
            ),
            # the end
            kit.call(
                "spline_fill",
                use("spline"),
                use("segments"),
                kit.subtract(use("segment_count"), builder.number(1)),
                f64(1),
                use("base"),
                use("out"),
            ),
        ),
    )

    # --- editing ---
    kit.dependency(
        statements,
        "spline_nearest_node",
        ["spline", "x", "y"],
        ["spline_ref", "type_f64", "type_f64"],
        "option_usize_type",
        builder.sequence(
            builder.let("best", f64(1e300)),
            builder.let("found", kit.boolean(False)),
            builder.let("best_index", kit.number(0, "type_usize")),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                kit.call("spline_count", use("spline")),
                "nodes",
                builder.let(
                    "distance",
                    math_call(
                        "math_hypot",
                        kit.subtract(node_x(use("spline"), use("i")), use("x")),
                        kit.subtract(node_y(use("spline"), use("i")), use("y")),
                    ),
                ),
                kit.if_(
                    kit.less(use("distance"), use("best")),
                    assign("best", use("distance")),
                    assign("best_index", use("i")),
                    assign("found", kit.boolean(True)),
                ),
            ),
            builder.return_(
                kit.if_else(
                    use("found"), kit.call("option_usize_some", use("best_index")), kit.call("option_usize_none")
                )
            ),
        ),
    )
    kit.dependency(
        statements,
        "spline_nearest_segment",
        ["segments", "x", "y"],
        ["segments_ref", "type_f64", "type_f64"],
        "nearest_option_type",
        builder.sequence(
            builder.let("best", f64(1e300)),
            builder.let("found", kit.boolean(False)),
            builder.let("best_index", kit.number(0, "type_usize")),
            builder.let("best_parameter", f64(0)),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                builder.field(use("segments"), "len"),
                "segments",
                kit.for_(
                    "j",
                    kit.number(0, "type_usize"),
                    builder.number(SUBDIVISIONS + 1),
                    "steps",
                    builder.let("u", kit.divide(kit.to_f64(use("j")), builder.number(SUBDIVISIONS))),
                    builder.let("point", kit.call("spline_point", use("segments"), use("i"), use("u"))),
                    builder.let(
                        "distance",
                        math_call(
                            "math_hypot",
                            kit.subtract(builder.field(use("point"), "x"), use("x")),
                            kit.subtract(builder.field(use("point"), "y"), use("y")),
                        ),
                    ),
                    kit.if_(
                        kit.less(use("distance"), use("best")),
                        assign("best", use("distance")),
                        assign("best_index", use("i")),
                        assign("best_parameter", use("u")),
                        assign("found", kit.boolean(True)),
                    ),
                ),
            ),
            kit.if_(kit.not_(use("found")), kit.return_(kit.call("nearest_option_none"))),
            # the scan's best sample is within a step of the nearest point: Newton's method on the derivative of the
            # squared distance, g(u) = (P - X) . P', from there (kept within that step; the distance itself is flat
            # to second order at the minimum, so minimising it cannot resolve past the square root of the precision)
            *[
                builder.let(column, element_field(use("segments"), column, use("best_index")))
                for column in CONTROL_COLUMNS
            ],
            builder.let(
                "low",
                kit.if_else(
                    kit.greater(use("best_parameter"), f64(1 / SUBDIVISIONS)),
                    kit.subtract(use("best_parameter"), f64(1 / SUBDIVISIONS)),
                    f64(0),
                ),
            ),
            builder.let(
                "high",
                kit.if_else(
                    kit.less(use("best_parameter"), f64(1 - 1 / SUBDIVISIONS)),
                    kit.add(use("best_parameter"), f64(1 / SUBDIVISIONS)),
                    f64(1),
                ),
            ),
            kit.for_(
                "iteration",
                0,
                builder.number(NEWTON_STEPS),
                "newton",
                builder.let(
                    "offset_x",
                    kit.subtract(bezier(use("x0"), use("x1"), use("x2"), use("x3"), use("best_parameter")), use("x")),
                ),
                builder.let(
                    "offset_y",
                    kit.subtract(bezier(use("y0"), use("y1"), use("y2"), use("y3"), use("best_parameter")), use("y")),
                ),
                builder.let(
                    "derivative_x", bezier_derivative(use("x0"), use("x1"), use("x2"), use("x3"), use("best_parameter"))
                ),
                builder.let(
                    "derivative_y", bezier_derivative(use("y0"), use("y1"), use("y2"), use("y3"), use("best_parameter"))
                ),
                builder.let(
                    "second_derivative_x",
                    bezier_second_derivative(use("x0"), use("x1"), use("x2"), use("x3"), use("best_parameter")),
                ),
                builder.let(
                    "second_derivative_y",
                    bezier_second_derivative(use("y0"), use("y1"), use("y2"), use("y3"), use("best_parameter")),
                ),
                builder.let(
                    "gradient",
                    kit.add(
                        kit.multiply(use("offset_x"), use("derivative_x")),
                        kit.multiply(use("offset_y"), use("derivative_y")),
                    ),
                ),
                builder.let(
                    "gradient_slope",
                    kit.add(
                        kit.add(
                            kit.multiply(use("derivative_x"), use("derivative_x")),
                            kit.multiply(use("derivative_y"), use("derivative_y")),
                        ),
                        kit.add(
                            kit.multiply(use("offset_x"), use("second_derivative_x")),
                            kit.multiply(use("offset_y"), use("second_derivative_y")),
                        ),
                    ),
                ),
                kit.if_(kit.not_(kit.greater(use("gradient_slope"), f64(0))), kit.break_("newton")),
                assign(
                    "best_parameter",
                    math_call(
                        "math_clamp",
                        kit.subtract(use("best_parameter"), kit.divide(use("gradient"), use("gradient_slope"))),
                        use("low"),
                        use("high"),
                    ),
                ),
            ),
            builder.return_(
                kit.call(
                    "nearest_option_some", kit.make("nearest_type", segment=use("best_index"), u=use("best_parameter"))
                )
            ),
        ),
    )
    # Splits the prepared segment `segment_index` at `u`: a new node there, after node `segment_index`, with the curve's
    # channel values, the time interpolated, the geometry and interpolations of node `segment_index`; a Bézier segment
    # keeps its curve (the two pieces are de Casteljau's halves, so the handles of both ends change), any other gets
    # tangent handles a sixth of the segment long (used when it is made a Bézier). The caller prepares again.
    kit.dependency(
        statements,
        "spline_split",
        ["spline", "segments", "segment_index", "u"],
        ["spline_mut", "segments_ref", "type_usize", "type_f64"],
        "type_void",
        builder.sequence(
            builder.let("point", kit.call("spline_point", use("segments"), use("segment_index"), use("u"))),
            builder.let("split_x", builder.field(use("point"), "x")),
            builder.let("split_y", builder.field(use("point"), "y")),
            builder.let("tangent_x", builder.field(use("point"), "tangent_x")),
            builder.let("tangent_y", builder.field(use("point"), "tangent_y")),
            builder.let(
                "segment_length", length_entry(use("segments"), use("segment_index"), builder.number(SUBDIVISIONS))
            ),
            builder.let("inserted_index", kit.add(use("segment_index"), builder.number(1))),
            builder.let(
                "inserted_time",
                math_call(
                    "math_lerp",
                    node_field(use("spline"), "t", use("segment_index")),
                    node_field(use("spline"), "t", use("inserted_index")),
                    use("u"),
                ),
            ),
            builder.let("inserted_geometry", node_field(use("spline"), "geometry", use("segment_index"))),
            builder.let(
                "is_bezier", kit.equal(use("inserted_geometry"), component.constant(builder, kit, "geometry", "bezier"))
            ),
            # the Bézier control points and de Casteljau's points at u (read before the insertion shifts the nodes)
            *[builder.let("control_0_" + axis, node_field(use("spline"), axis, use("segment_index"))) for axis in "xy"],
            *[
                builder.let("control_3_" + axis, node_field(use("spline"), axis, use("inserted_index")))
                for axis in "xy"
            ],
            *[
                builder.let(
                    "control_1_" + axis,
                    kit.add(
                        use("control_0_" + axis), node_field(use("spline"), "handle_out_" + axis, use("segment_index"))
                    ),
                )
                for axis in "xy"
            ],
            *[
                builder.let(
                    "control_2_" + axis,
                    kit.add(
                        use("control_3_" + axis), node_field(use("spline"), "handle_in_" + axis, use("inserted_index"))
                    ),
                )
                for axis in "xy"
            ],
            *[
                builder.let(
                    "left_handle_" + axis,
                    math_call("math_lerp", use("control_0_" + axis), use("control_1_" + axis), use("u")),
                )
                for axis in "xy"
            ],
            *[
                builder.let(
                    "middle_" + axis,
                    math_call("math_lerp", use("control_1_" + axis), use("control_2_" + axis), use("u")),
                )
                for axis in "xy"
            ],
            *[
                builder.let(
                    "right_handle_" + axis,
                    math_call("math_lerp", use("control_2_" + axis), use("control_3_" + axis), use("u")),
                )
                for axis in "xy"
            ],
            *[
                builder.let(
                    "left_inner_" + axis,
                    math_call("math_lerp", use("left_handle_" + axis), use("middle_" + axis), use("u")),
                )
                for axis in "xy"
            ],
            *[
                builder.let(
                    "right_inner_" + axis,
                    math_call("math_lerp", use("middle_" + axis), use("right_handle_" + axis), use("u")),
                )
                for axis in "xy"
            ],
            builder.let("channel_values", kit.call("f64s_new", builder.tuple())),
            kit.for_(
                "channel",
                kit.number(0, "type_usize"),
                field_of(use("spline"), "channel_count"),
                "channel_values",
                kit.call_method(
                    use("channel_values"),
                    "push",
                    kit.call("spline_channel", use("spline"), use("segment_index"), use("u"), use("channel")),
                ),
            ),
            kit.call("spline_insert", use("spline"), use("inserted_index")),
            kit.set(node_field(use("spline"), "x", use("inserted_index")), use("split_x")),
            kit.set(node_field(use("spline"), "y", use("inserted_index")), use("split_y")),
            kit.set(node_field(use("spline"), "t", use("inserted_index")), use("inserted_time")),
            kit.set(node_field(use("spline"), "geometry", use("inserted_index")), use("inserted_geometry")),
            kit.for_(
                "channel",
                kit.number(0, "type_usize"),
                field_of(use("spline"), "channel_count"),
                "channel_set",
                kit.set(
                    channel_place(use("spline"), use("inserted_index"), use("channel")),
                    kit.call_method(use("channel_values"), "at", use("channel")),
                ),
                kit.set(
                    interpolation_place(use("spline"), use("inserted_index"), use("channel")),
                    interpolation_place(use("spline"), use("segment_index"), use("channel")),
                ),
            ),
            kit.if_(
                use("is_bezier"),
                *[
                    kit.set(
                        node_field(use("spline"), "handle_out_" + axis, use("segment_index")),
                        kit.subtract(use("left_handle_" + axis), use("control_0_" + axis)),
                    )
                    for axis in "xy"
                ],
                *[
                    kit.set(
                        node_field(use("spline"), "handle_in_" + axis, use("inserted_index")),
                        kit.subtract(use("left_inner_" + axis), use("split_" + axis)),
                    )
                    for axis in "xy"
                ],
                *[
                    kit.set(
                        node_field(use("spline"), "handle_out_" + axis, use("inserted_index")),
                        kit.subtract(use("right_inner_" + axis), use("split_" + axis)),
                    )
                    for axis in "xy"
                ],
                *[
                    kit.set(
                        node_field(
                            use("spline"), "handle_in_" + axis, kit.add(use("inserted_index"), builder.number(1))
                        ),
                        kit.subtract(use("right_handle_" + axis), use("control_3_" + axis)),
                    )
                    for axis in "xy"
                ],
            ),
            kit.if_(
                kit.not_(use("is_bezier")),
                kit.set(
                    node_field(use("spline"), "handle_in_x", use("inserted_index")),
                    kit.multiply(use("tangent_x"), kit.divide(use("segment_length"), builder.number(-6))),
                ),
                kit.set(
                    node_field(use("spline"), "handle_in_y", use("inserted_index")),
                    kit.multiply(use("tangent_y"), kit.divide(use("segment_length"), builder.number(-6))),
                ),
                kit.set(
                    node_field(use("spline"), "handle_out_x", use("inserted_index")),
                    kit.multiply(use("tangent_x"), kit.divide(use("segment_length"), builder.number(6))),
                ),
                kit.set(
                    node_field(use("spline"), "handle_out_y", use("inserted_index")),
                    kit.multiply(use("tangent_y"), kit.divide(use("segment_length"), builder.number(6))),
                ),
            ),
        ),
    )
    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
