"""editor_fit.atz: fitting a recorded track into a spline (llvm target; dependencies over vector_spline.atz), for
editor_smooth.atz.

A recorded track is a vec (`track_type`; `track_new()`) of `track_sample` records (`track_sample_make`): the time `t`
(ms), `x`, `y` (mm) and the channel values `channels` (an `f64s`; `track_channel_at`). `fit_speeds(track, out)` gives
the track's speeds (mm/s) per sample, for its speed channel. `fit_spline(track, channel_count, amount, out)` smooths the
track by a Gaussian over the distance along it (`amount`, mm, its sigma), keeps the samples a Ramer-Douglas-Peucker pass
over the smoothed points selects (a quarter of the amount, at least 0.05 mm) as Catmull-Rom nodes of `out` (cleared
first, its channel count `channel_count`, a `usize`; each node's `t` and channels the smoothed values) and sets the
nodes' handles from the Catmull-Rom segments."""

from .component import imports, record, import_names
from . import component, editor_types, vector_spline
from .vector_spline import channel_at, interpolation_at, node_at, sample_channel_at
from ..numeric import math_llvm
from ..llvm.kit import Kit, library

FILE = "editor_fit.atz"

TYPE_EXPORTS = ["track_" + part for part in ["type", "ref", "mut"]] + ["track_sample_make"]
EXPORTS = ["track_new", "fit_speeds", "fit_spline"]

track_channel_at = sample_channel_at


def module(builder):
    kit = Kit(builder)
    statements = []
    kit.bind(statements)
    imports(
        builder,
        statements,
        ("record", component.RECORD_FILE),
        ("vec", "vec_llvm.atz"),
        ("types", editor_types.FILE),
        ("math", math_llvm.FILE),
        ("libc", "libc_core.atz"),
        ("spline", vector_spline.FILE),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    import_names(
        builder,
        statements,
        "spline",
        ["spline_mut", "node_mut", "geometry", "interpolation"] + ["segments_" + part for part in ["type", "mut"]],
    )
    record(
        builder,
        statements,
        "track_sample",
        [(column, "type_f64") for column in ["t", "x", "y"]] + [("channels", "f64s_type")],
    )
    # the track vec (its constructor is the `track_new` dependency, so the vec's own is `_vec_new`)
    statements.append(
        builder.let(
            "track_definition",
            builder.call(builder.field(builder.use("vec"), "type"), builder.use("track_sample_type")),
        )
    )
    for part in ["type", "ref", "mut"]:
        statements.append(
            builder.let(
                "track_" + part, builder.field(builder.use("track_definition"), "type" if part == "type" else part)
            )
        )
    statements.append(builder.let("track_vec_new", builder.field(builder.use("track_definition"), "new")))
    use = builder.use
    f64 = kit.f64

    def math_call(function, *arguments):
        return kit.library_call("math", function, *arguments)

    def spline_call(function, *arguments):
        return kit.library_call("spline", function, *arguments)

    def assign(name, value):
        return builder.module_builder.set(use(name), value)

    def field_of(record_value, name):
        return builder.field(record_value, name)

    def element_field(elements, name, i):
        """The place of the field `name` of element `i` of the vec `elements` (segments, track samples)."""
        return builder.field(kit.call_method(elements, "at", i), name)

    def node_field(spline, name, i):
        """The place of the field `name` of node `i` of the spline `spline`."""
        return builder.field(node_at(kit, builder, spline, i), name)

    def node_x(spline, i):
        return node_field(spline, "x", i)

    def node_y(spline, i):
        return node_field(spline, "y", i)

    def channel_place(spline, i, channel):
        return channel_at(kit, builder, spline, i, channel)

    def interpolation_place(spline, i, channel):
        return interpolation_at(kit, builder, spline, i, channel)

    def geometry_constant(name):
        """The geometry constant `name`."""
        return builder.call(
            builder.lower(
                builder.call_method(builder.field(builder.use("geometry"), "make"), "get", builder.string(name))
            ),
            builder.tuple(),
        )

    def interpolation_constant(name):
        """The interpolation constant `name`."""
        return builder.call(
            builder.lower(
                builder.call_method(builder.field(builder.use("interpolation"), "make"), "get", builder.string(name))
            ),
            builder.tuple(),
        )

    def zeros(name, count):
        """Statements binding `name` to a new owned `f64s` of `count` zeros (the fit's scratch)."""
        return [builder.let(name, kit.call("f64s_new", builder.tuple())), kit.call_method(use(name), "zeroed", count)]

    def scratch(name, j):
        """The fit's scratch column `name` at `j`."""
        return kit.call_method(use(name), "at", j)

    kit.dependency(
        statements, "track_new", [], [], "track_type", builder.return_(kit.call("track_vec_new", builder.tuple()))
    )

    def track_channel(j, channel):
        return sample_channel_at(kit, builder, use("track"), j, channel)

    def integer_zeros(name, count):
        """Statements binding `name` to a new owned `integers` of `count` zeros."""
        return [
            builder.let(name, kit.call("integers_new", builder.tuple())),
            kit.call_method(use(name), "zeroed", count),
        ]

    # The speed (mm/s) at each sample of the track into `out`: the distance from the sample before over the time (at
    # least a millisecond); the first sample's is its successor's.
    kit.dependency(
        statements,
        "fit_speeds",
        ["track", "out"],
        ["track_ref", "f64s_mut"],
        "type_void",
        builder.sequence(
            kit.call_method(use("out"), "clear", builder.tuple()),
            builder.let("sample_count", kit.number(builder.field(use("track"), "len"), "type_usize")),
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                use("sample_count"),
                "speeds",
                kit.if_else(
                    kit.equal(use("j"), builder.number(0)),
                    kit.call_method(use("out"), "push", f64(0)),
                    builder.sequence(
                        builder.let("previous_index", kit.subtract(use("j"), builder.number(1))),
                        builder.let(
                            "step_distance",
                            math_call(
                                "math_hypot",
                                kit.subtract(
                                    element_field(use("track"), "x", use("j")),
                                    element_field(use("track"), "x", use("previous_index")),
                                ),
                                kit.subtract(
                                    element_field(use("track"), "y", use("j")),
                                    element_field(use("track"), "y", use("previous_index")),
                                ),
                            ),
                        ),
                        builder.let(
                            "step_duration",
                            kit.fmax(
                                kit.subtract(
                                    element_field(use("track"), "t", use("j")),
                                    element_field(use("track"), "t", use("previous_index")),
                                ),
                                builder.number(1e-3),
                            ),
                        ),
                        kit.call_method(
                            use("out"),
                            "push",
                            kit.divide(kit.multiply(use("step_distance"), builder.number(1000)), use("step_duration")),
                        ),
                    ),
                ),
            ),
            kit.if_(
                kit.greater(use("sample_count"), builder.number(1)),
                kit.set(
                    kit.call_method(use("out"), "at", builder.number(0)),
                    kit.call_method(use("out"), "at", builder.number(1)),
                ),
            ),
        ),
    )
    kit.dependency(
        statements,
        "fit_spline",
        ["track", "channel_count", "amount", "out"],
        ["track_ref", "type_usize", "type_f64", "spline_mut"],
        "type_void",
        builder.sequence(
            spline_call("spline_clear", use("out")),
            kit.set(field_of(use("out"), "channel_count"), use("channel_count")),
            builder.let("sample_count", kit.number(builder.field(use("track"), "len"), "type_usize")),
            kit.if_(kit.equal(use("sample_count"), builder.number(0)), kit.return_()),
            # per sample: distance along the track, then the smoothed x, y, t and channels
            *zeros("distance", use("sample_count")),
            *zeros("smoothed_x", use("sample_count")),
            *zeros("smoothed_y", use("sample_count")),
            *zeros("smoothed_time", use("sample_count")),
            *zeros("smoothed_channels", kit.multiply(use("sample_count"), use("channel_count"))),
            builder.let("accumulated", f64(0)),
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                use("sample_count"),
                "distances",
                kit.if_(
                    kit.greater(use("j"), builder.number(0)),
                    builder.let("previous_index", kit.subtract(use("j"), builder.number(1))),
                    builder.let(
                        "step_distance",
                        math_call(
                            "math_hypot",
                            kit.subtract(
                                element_field(use("track"), "x", use("j")),
                                element_field(use("track"), "x", use("previous_index")),
                            ),
                            kit.subtract(
                                element_field(use("track"), "y", use("j")),
                                element_field(use("track"), "y", use("previous_index")),
                            ),
                        ),
                    ),
                    assign("accumulated", kit.add(use("accumulated"), use("step_distance"))),
                ),
                kit.set(scratch("distance", use("j")), use("accumulated")),
            ),
            builder.let("sigma", kit.fmax(use("amount"), builder.number(1e-6))),
            builder.let("reach", kit.multiply(use("sigma"), builder.number(3))),
            builder.let("window_start", kit.number(0, "type_usize")),
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                use("sample_count"),
                "smooth",
                builder.let("center_distance", scratch("distance", use("j"))),
                kit.loop(
                    "advance",
                    kit.if_(
                        kit.greater_equal(
                            kit.subtract(use("center_distance"), scratch("distance", use("window_start"))), use("reach")
                        ),
                        assign("window_start", kit.add(use("window_start"), builder.number(1))),
                        kit.continue_("advance"),
                    ),
                    kit.break_("advance"),
                ),
                builder.let("weight_sum", f64(0)),
                builder.let("weighted_x", f64(0)),
                builder.let("weighted_y", f64(0)),
                builder.let("weighted_time", f64(0)),
                kit.for_(
                    "neighbor",
                    use("window_start"),
                    use("sample_count"),
                    "window",
                    builder.let("neighbor_distance", scratch("distance", use("neighbor"))),
                    kit.if_(
                        kit.greater(kit.subtract(use("neighbor_distance"), use("center_distance")), use("reach")),
                        kit.break_("window"),
                    ),
                    builder.let(
                        "normalized",
                        kit.divide(kit.subtract(use("neighbor_distance"), use("center_distance")), use("sigma")),
                    ),
                    builder.let(
                        "weight",
                        math_call(
                            "math_exp",
                            kit.multiply(kit.multiply(use("normalized"), use("normalized")), builder.number(-0.5)),
                        ),
                    ),
                    assign("weight_sum", kit.add(use("weight_sum"), use("weight"))),
                    assign(
                        "weighted_x",
                        kit.add(
                            use("weighted_x"),
                            kit.multiply(use("weight"), element_field(use("track"), "x", use("neighbor"))),
                        ),
                    ),
                    assign(
                        "weighted_y",
                        kit.add(
                            use("weighted_y"),
                            kit.multiply(use("weight"), element_field(use("track"), "y", use("neighbor"))),
                        ),
                    ),
                    assign(
                        "weighted_time",
                        kit.add(
                            use("weighted_time"),
                            kit.multiply(use("weight"), element_field(use("track"), "t", use("neighbor"))),
                        ),
                    ),
                    kit.for_(
                        "channel",
                        kit.number(0, "type_usize"),
                        use("channel_count"),
                        "channels",
                        builder.let("slot", kit.add(kit.multiply(use("j"), use("channel_count")), use("channel"))),
                        kit.set(
                            scratch("smoothed_channels", use("slot")),
                            kit.add(
                                scratch("smoothed_channels", use("slot")),
                                kit.multiply(use("weight"), track_channel(use("neighbor"), use("channel"))),
                            ),
                        ),
                    ),
                ),
                kit.set(scratch("smoothed_x", use("j")), kit.divide(use("weighted_x"), use("weight_sum"))),
                kit.set(scratch("smoothed_y", use("j")), kit.divide(use("weighted_y"), use("weight_sum"))),
                kit.set(scratch("smoothed_time", use("j")), kit.divide(use("weighted_time"), use("weight_sum"))),
                kit.for_(
                    "channel",
                    kit.number(0, "type_usize"),
                    use("channel_count"),
                    "normalize",
                    builder.let("slot", kit.add(kit.multiply(use("j"), use("channel_count")), use("channel"))),
                    kit.set(
                        scratch("smoothed_channels", use("slot")),
                        kit.divide(scratch("smoothed_channels", use("slot")), use("weight_sum")),
                    ),
                ),
            ),
            # simplification: Ramer-Douglas-Peucker over the smoothed points, marking kept samples
            *integer_zeros("keep", use("sample_count")),
            builder.let("stack", kit.call("usizes_new", builder.tuple())),
            kit.set(scratch("keep", builder.number(0)), kit.i32(1)),
            kit.set(scratch("keep", kit.subtract(use("sample_count"), builder.number(1))), kit.i32(1)),
            builder.let("tolerance", kit.fmax(kit.multiply(use("amount"), builder.number(0.25)), builder.number(0.05))),
            kit.call_method(use("stack"), "push", kit.number(0, "type_usize")),
            kit.call_method(use("stack"), "push", kit.subtract(use("sample_count"), builder.number(1))),
            kit.loop(
                "simplify",
                kit.if_(kit.equal(builder.field(use("stack"), "len"), builder.number(0)), kit.break_("simplify")),
                builder.let(
                    "end_index", scratch("stack", kit.subtract(builder.field(use("stack"), "len"), builder.number(1)))
                ),
                builder.let(
                    "start_index", scratch("stack", kit.subtract(builder.field(use("stack"), "len"), builder.number(2)))
                ),
                builder.sequence(builder.let("removed_end", kit.call_method(use("stack"), "pop", builder.tuple()))),
                builder.sequence(builder.let("removed_start", kit.call_method(use("stack"), "pop", builder.tuple()))),
                kit.if_(
                    kit.less_equal(kit.subtract(use("end_index"), use("start_index")), builder.number(1)),
                    kit.continue_("simplify"),
                ),
                builder.let("start_x", scratch("smoothed_x", use("start_index"))),
                builder.let("start_y", scratch("smoothed_y", use("start_index"))),
                builder.let("chord_x", kit.subtract(scratch("smoothed_x", use("end_index")), use("start_x"))),
                builder.let("chord_y", kit.subtract(scratch("smoothed_y", use("end_index")), use("start_y"))),
                builder.let("chord_length", math_call("math_hypot", use("chord_x"), use("chord_y"))),
                builder.let("best", f64(0)),
                builder.let("best_index", kit.add(use("start_index"), builder.number(1))),
                kit.for_(
                    "candidate",
                    kit.add(use("start_index"), builder.number(1)),
                    use("end_index"),
                    "farthest",
                    builder.let("offset_x", kit.subtract(scratch("smoothed_x", use("candidate")), use("start_x"))),
                    builder.let("offset_y", kit.subtract(scratch("smoothed_y", use("candidate")), use("start_y"))),
                    builder.let(
                        "deviation",
                        kit.if_else(
                            kit.greater(use("chord_length"), builder.number(1e-9)),
                            kit.divide(
                                kit.fabs(
                                    kit.subtract(
                                        kit.multiply(use("offset_x"), use("chord_y")),
                                        kit.multiply(use("offset_y"), use("chord_x")),
                                    )
                                ),
                                use("chord_length"),
                            ),
                            math_call("math_hypot", use("offset_x"), use("offset_y")),
                        ),
                    ),
                    kit.if_(
                        kit.greater(use("deviation"), use("best")),
                        assign("best", use("deviation")),
                        assign("best_index", use("candidate")),
                    ),
                ),
                kit.if_(
                    kit.greater(use("best"), use("tolerance")),
                    kit.set(scratch("keep", use("best_index")), kit.i32(1)),
                    kit.call_method(use("stack"), "push", use("start_index")),
                    kit.call_method(use("stack"), "push", use("best_index")),
                    kit.call_method(use("stack"), "push", use("best_index")),
                    kit.call_method(use("stack"), "push", use("end_index")),
                ),
            ),
            # the kept samples become the nodes
            kit.for_(
                "j",
                kit.number(0, "type_usize"),
                use("sample_count"),
                "nodes",
                kit.if_(kit.equal(scratch("keep", use("j")), builder.number(0)), kit.continue_("nodes")),
                builder.let("i", spline_call("spline_push", use("out"))),
                kit.set(node_field(use("out"), "x", use("i")), scratch("smoothed_x", use("j"))),
                kit.set(node_field(use("out"), "y", use("i")), scratch("smoothed_y", use("j"))),
                kit.set(node_field(use("out"), "t", use("i")), scratch("smoothed_time", use("j"))),
                kit.set(node_field(use("out"), "geometry", use("i")), geometry_constant("catmull")),
                kit.for_(
                    "channel",
                    kit.number(0, "type_usize"),
                    use("channel_count"),
                    "channels",
                    kit.set(
                        channel_place(use("out"), use("i"), use("channel")),
                        scratch(
                            "smoothed_channels", kit.add(kit.multiply(use("j"), use("channel_count")), use("channel"))
                        ),
                    ),
                    kit.set(
                        interpolation_place(use("out"), use("i"), use("channel")), interpolation_constant("linear")
                    ),
                ),
            ),
            # handles: the Catmull-Rom segments' Bézier controls, relative to their nodes
            builder.let("segments", spline_call("segments_new")),
            spline_call("spline_prepare", use("out"), use("segments")),
            kit.for_(
                "i",
                kit.number(0, "type_usize"),
                builder.field(use("segments"), "len"),
                "handles",
                builder.let("end_index", kit.add(use("i"), builder.number(1))),
                kit.set(
                    node_field(use("out"), "handle_out_x", use("i")),
                    kit.subtract(element_field(use("segments"), "x1", use("i")), node_x(use("out"), use("i"))),
                ),
                kit.set(
                    node_field(use("out"), "handle_out_y", use("i")),
                    kit.subtract(element_field(use("segments"), "y1", use("i")), node_y(use("out"), use("i"))),
                ),
                kit.set(
                    node_field(use("out"), "handle_in_x", use("end_index")),
                    kit.subtract(element_field(use("segments"), "x2", use("i")), node_x(use("out"), use("end_index"))),
                ),
                kit.set(
                    node_field(use("out"), "handle_in_y", use("end_index")),
                    kit.subtract(element_field(use("segments"), "y2", use("i")), node_y(use("out"), use("end_index"))),
                ),
            ),
        ),
    )

    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
