"""editor-fit.atz: fitting a recorded track into a spline (llvm target; dependencies over vector-spline.atz), for
editor-smooth.atz.

A recorded track is a vec (`track_t`; `track_new()`) of `tsample` records (`tsample_make`): the time `t` (ms), `x`,
`y` (mm) and the channel values `c` (an `f64s`; `track_channel_at`). `fit_speeds(track, out)` gives the track's speeds
(mm/s) per sample, for its speed channel. `fit_spline(track, nch, amount, out)` smooths the track by a Gaussian over
the distance along it (`amount`, mm, its sigma), keeps the samples a Ramer-Douglas-Peucker pass over the smoothed
points selects (a quarter of the amount, at least 0.05 mm) as Catmull-Rom nodes of `out` (cleared first, its channel
count `nch`, a `usize`; each node's `t` and channels the smoothed values) and sets the nodes' handles from the
Catmull-Rom segments."""

from .component import imports, record, import_names
from . import component, editor_types, vector_spline
from .vector_spline import channel_at, interpolation_at, node_at, sample_channel_at
from ..numeric import math_llvm
from ..llvm.kit import Kit, library

FILE = "editor-fit.atz"

TYPE_EXPORTS = ["track_" + part for part in ["t", "ref", "mut"]] + ["tsample_make"]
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
        ("vec", "vec-llvm.atz"),
        ("types", editor_types.FILE),
        ("math", math_llvm.FILE),
        ("libc", "libc-core.atz"),
        ("spline", vector_spline.FILE),
    )
    import_names(builder, statements, "types", editor_types.EXPORTS)
    import_names(
        builder,
        statements,
        "spline",
        ["spline_mut", "node_mut", "geom", "interp"] + ["segs_" + part for part in ["t", "mut"]],
    )
    record(builder, statements, "tsample", [(column, "t_f64") for column in ["t", "x", "y"]] + [("c", "f64s_t")])
    # the track vec (its constructor is the `track_new` dependency, so the vec's own is `_vnew`)
    statements.append(
        builder.let("track_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use("tsample_t")))
    )
    for part in ["t", "ref", "mut"]:
        statements.append(
            builder.let("track_" + part, builder.field(builder.use("track_r"), "type" if part == "t" else part))
        )
    statements.append(builder.let("track_vnew", builder.field(builder.use("track_r"), "new")))
    use = builder.use
    f64 = kit.f64

    def math_call(function, *arguments):
        return kit.lib("math", function, *arguments)

    def spline_call(function, *arguments):
        return kit.lib("spline", function, *arguments)

    def assign(name, value):
        return builder.module_builder.set(use(name), value)

    def field_of(record_value, name):
        return builder.field(record_value, name)

    def element_field(elements, name, i):
        """The place of the field `name` of element `i` of the vec `vec_` (segments, track samples)."""
        return builder.field(kit.m(elements, "at", i), name)

    def node_field(spline, name, i):
        """The place of the field `name` of node `i` of the spline `sp`."""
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
            builder.lower(builder.call_method(builder.field(builder.use("geom"), "make"), "get", builder.string(name))),
            builder.tuple(),
        )

    def interpolation_constant(name):
        """The interpolation constant `name`."""
        return builder.call(
            builder.lower(
                builder.call_method(builder.field(builder.use("interp"), "make"), "get", builder.string(name))
            ),
            builder.tuple(),
        )

    def zeros(name, count):
        """Statements binding `name` to a new owned `f64s` of `n` zeros (the fit's scratch)."""
        return [builder.let(name, kit.call("f64s_new", builder.tuple())), kit.m(use(name), "zeroed", count)]

    def scratch(name, j):
        """The fit's scratch column `name` at `j`."""
        return kit.m(use(name), "at", j)

    kit.dep(statements, "track_new", [], [], "track_t", builder.return_(kit.call("track_vnew", builder.tuple())))

    def track_channel(j, channel):
        return sample_channel_at(kit, builder, use("track"), j, channel)

    def integer_zeros(name, count):
        """Statements binding `name` to a new owned `ints` of `n` zeros."""
        return [builder.let(name, kit.call("ints_new", builder.tuple())), kit.m(use(name), "zeroed", count)]

    # The speed (mm/s) at each sample of the track into `out`: the distance from the sample before over the time (at
    # least a millisecond); the first sample's is its successor's.
    kit.dep(
        statements,
        "fit_speeds",
        ["track", "out"],
        ["track_ref", "f64s_mut"],
        "t_void",
        builder.sequence(
            kit.m(use("out"), "clear", builder.tuple()),
            builder.let("n", kit.num(builder.field(use("track"), "len"), "t_usize")),
            kit.for_(
                "j",
                kit.num(0, "t_usize"),
                use("n"),
                "speeds",
                kit.if_else(
                    kit.eq(use("j"), builder.number(0)),
                    kit.m(use("out"), "push", f64(0)),
                    builder.sequence(
                        builder.let("jp", kit.sub(use("j"), builder.number(1))),
                        builder.let(
                            "dd",
                            math_call(
                                "m_hypot",
                                kit.sub(
                                    element_field(use("track"), "x", use("j")),
                                    element_field(use("track"), "x", use("jp")),
                                ),
                                kit.sub(
                                    element_field(use("track"), "y", use("j")),
                                    element_field(use("track"), "y", use("jp")),
                                ),
                            ),
                        ),
                        builder.let(
                            "dt",
                            kit.fmax(
                                kit.sub(
                                    element_field(use("track"), "t", use("j")),
                                    element_field(use("track"), "t", use("jp")),
                                ),
                                builder.number(1e-3),
                            ),
                        ),
                        kit.m(use("out"), "push", kit.div(kit.mul(use("dd"), builder.number(1000)), use("dt"))),
                    ),
                ),
            ),
            kit.if_(
                kit.gt(use("n"), builder.number(1)),
                kit.set(kit.m(use("out"), "at", builder.number(0)), kit.m(use("out"), "at", builder.number(1))),
            ),
        ),
    )
    kit.dep(
        statements,
        "fit_spline",
        ["track", "nch", "amount", "out"],
        ["track_ref", "t_usize", "t_f64", "spline_mut"],
        "t_void",
        builder.sequence(
            spline_call("sp_clear", use("out")),
            kit.set(field_of(use("out"), "nch"), use("nch")),
            builder.let("n", kit.num(builder.field(use("track"), "len"), "t_usize")),
            kit.if_(kit.eq(use("n"), builder.number(0)), kit.ret()),
            # per sample: distance along the track, then the smoothed x, y, t and channels
            *zeros("dist", use("n")),
            *zeros("sx", use("n")),
            *zeros("sy", use("n")),
            *zeros("st", use("n")),
            *zeros("sc", kit.mul(use("n"), use("nch"))),
            builder.let("acc", f64(0)),
            kit.for_(
                "j",
                kit.num(0, "t_usize"),
                use("n"),
                "dists",
                kit.if_(
                    kit.gt(use("j"), builder.number(0)),
                    builder.let("jp", kit.sub(use("j"), builder.number(1))),
                    builder.let(
                        "dd",
                        math_call(
                            "m_hypot",
                            kit.sub(
                                element_field(use("track"), "x", use("j")),
                                element_field(use("track"), "x", use("jp")),
                            ),
                            kit.sub(
                                element_field(use("track"), "y", use("j")),
                                element_field(use("track"), "y", use("jp")),
                            ),
                        ),
                    ),
                    assign("acc", kit.add(use("acc"), use("dd"))),
                ),
                kit.set(scratch("dist", use("j")), use("acc")),
            ),
            builder.let("sigma", kit.fmax(use("amount"), builder.number(1e-6))),
            builder.let("reach", kit.mul(use("sigma"), builder.number(3))),
            builder.let("lo", kit.num(0, "t_usize")),
            kit.for_(
                "j",
                kit.num(0, "t_usize"),
                use("n"),
                "smooth",
                builder.let("dj", scratch("dist", use("j"))),
                kit.loop(
                    "advance",
                    kit.if_(
                        kit.ge(kit.sub(use("dj"), scratch("dist", use("lo"))), use("reach")),
                        assign("lo", kit.add(use("lo"), builder.number(1))),
                        kit.cont("advance"),
                    ),
                    kit.brk("advance"),
                ),
                builder.let("wsum", f64(0)),
                builder.let("ax", f64(0)),
                builder.let("ay", f64(0)),
                builder.let("atime", f64(0)),
                kit.for_(
                    "m",
                    use("lo"),
                    use("n"),
                    "window",
                    builder.let("dm", scratch("dist", use("m"))),
                    kit.if_(kit.gt(kit.sub(use("dm"), use("dj")), use("reach")), kit.brk("window")),
                    builder.let("q", kit.div(kit.sub(use("dm"), use("dj")), use("sigma"))),
                    builder.let("w", math_call("m_exp", kit.mul(kit.mul(use("q"), use("q")), builder.number(-0.5)))),
                    assign("wsum", kit.add(use("wsum"), use("w"))),
                    assign("ax", kit.add(use("ax"), kit.mul(use("w"), element_field(use("track"), "x", use("m"))))),
                    assign("ay", kit.add(use("ay"), kit.mul(use("w"), element_field(use("track"), "y", use("m"))))),
                    assign(
                        "atime",
                        kit.add(use("atime"), kit.mul(use("w"), element_field(use("track"), "t", use("m")))),
                    ),
                    kit.for_(
                        "c",
                        kit.num(0, "t_usize"),
                        use("nch"),
                        "chs",
                        builder.let("slot", kit.add(kit.mul(use("j"), use("nch")), use("c"))),
                        kit.set(
                            scratch("sc", use("slot")),
                            kit.add(
                                scratch("sc", use("slot")),
                                kit.mul(use("w"), track_channel(use("m"), use("c"))),
                            ),
                        ),
                    ),
                ),
                kit.set(scratch("sx", use("j")), kit.div(use("ax"), use("wsum"))),
                kit.set(scratch("sy", use("j")), kit.div(use("ay"), use("wsum"))),
                kit.set(scratch("st", use("j")), kit.div(use("atime"), use("wsum"))),
                kit.for_(
                    "c",
                    kit.num(0, "t_usize"),
                    use("nch"),
                    "norm",
                    builder.let("slot", kit.add(kit.mul(use("j"), use("nch")), use("c"))),
                    kit.set(
                        scratch("sc", use("slot")),
                        kit.div(scratch("sc", use("slot")), use("wsum")),
                    ),
                ),
            ),
            # simplification: Ramer-Douglas-Peucker over the smoothed points, marking kept samples
            *integer_zeros("keep", use("n")),
            builder.let("stack", kit.call("usizes_new", builder.tuple())),
            kit.set(scratch("keep", builder.number(0)), kit.i32(1)),
            kit.set(scratch("keep", kit.sub(use("n"), builder.number(1))), kit.i32(1)),
            builder.let("tol", kit.fmax(kit.mul(use("amount"), builder.number(0.25)), builder.number(0.05))),
            kit.m(use("stack"), "push", kit.num(0, "t_usize")),
            kit.m(use("stack"), "push", kit.sub(use("n"), builder.number(1))),
            kit.loop(
                "rdp",
                kit.if_(kit.eq(builder.field(use("stack"), "len"), builder.number(0)), kit.brk("rdp")),
                builder.let("ib", scratch("stack", kit.sub(builder.field(use("stack"), "len"), builder.number(1)))),
                builder.let("ia", scratch("stack", kit.sub(builder.field(use("stack"), "len"), builder.number(2)))),
                builder.sequence(builder.let("gone1", kit.m(use("stack"), "pop", builder.tuple()))),
                builder.sequence(builder.let("gone2", kit.m(use("stack"), "pop", builder.tuple()))),
                kit.if_(kit.le(kit.sub(use("ib"), use("ia")), builder.number(1)), kit.cont("rdp")),
                builder.let("px", scratch("sx", use("ia"))),
                builder.let("py", scratch("sy", use("ia"))),
                builder.let("bx", kit.sub(scratch("sx", use("ib")), use("px"))),
                builder.let("by", kit.sub(scratch("sy", use("ib")), use("py"))),
                builder.let("bl", math_call("m_hypot", use("bx"), use("by"))),
                builder.let("best", f64(0)),
                builder.let("bi", kit.add(use("ia"), builder.number(1))),
                kit.for_(
                    "m",
                    kit.add(use("ia"), builder.number(1)),
                    use("ib"),
                    "far",
                    builder.let("mx", kit.sub(scratch("sx", use("m")), use("px"))),
                    builder.let("my", kit.sub(scratch("sy", use("m")), use("py"))),
                    builder.let(
                        "dmb",
                        kit.if_else(
                            kit.gt(use("bl"), builder.number(1e-9)),
                            kit.div(
                                kit.fabs(kit.sub(kit.mul(use("mx"), use("by")), kit.mul(use("my"), use("bx")))),
                                use("bl"),
                            ),
                            math_call("m_hypot", use("mx"), use("my")),
                        ),
                    ),
                    kit.if_(
                        kit.gt(use("dmb"), use("best")),
                        assign("best", use("dmb")),
                        assign("bi", use("m")),
                    ),
                ),
                kit.if_(
                    kit.gt(use("best"), use("tol")),
                    kit.set(scratch("keep", use("bi")), kit.i32(1)),
                    kit.m(use("stack"), "push", use("ia")),
                    kit.m(use("stack"), "push", use("bi")),
                    kit.m(use("stack"), "push", use("bi")),
                    kit.m(use("stack"), "push", use("ib")),
                ),
            ),
            # the kept samples become the nodes
            kit.for_(
                "j",
                kit.num(0, "t_usize"),
                use("n"),
                "nodes",
                kit.if_(kit.eq(scratch("keep", use("j")), builder.number(0)), kit.cont("nodes")),
                builder.let("i", spline_call("sp_push", use("out"))),
                kit.set(node_field(use("out"), "x", use("i")), scratch("sx", use("j"))),
                kit.set(node_field(use("out"), "y", use("i")), scratch("sy", use("j"))),
                kit.set(node_field(use("out"), "t", use("i")), scratch("st", use("j"))),
                kit.set(node_field(use("out"), "geom", use("i")), geometry_constant("catmull")),
                kit.for_(
                    "c",
                    kit.num(0, "t_usize"),
                    use("nch"),
                    "chs",
                    kit.set(
                        channel_place(use("out"), use("i"), use("c")),
                        scratch("sc", kit.add(kit.mul(use("j"), use("nch")), use("c"))),
                    ),
                    kit.set(interpolation_place(use("out"), use("i"), use("c")), interpolation_constant("linear")),
                ),
            ),
            # handles: the Catmull-Rom segments' Bézier controls, relative to their nodes
            builder.let("segs", spline_call("segs_new")),
            spline_call("sp_prepare", use("out"), use("segs")),
            kit.for_(
                "i",
                kit.num(0, "t_usize"),
                builder.field(use("segs"), "len"),
                "handles",
                builder.let("ib", kit.add(use("i"), builder.number(1))),
                kit.set(
                    node_field(use("out"), "hox", use("i")),
                    kit.sub(element_field(use("segs"), "x1", use("i")), node_x(use("out"), use("i"))),
                ),
                kit.set(
                    node_field(use("out"), "hoy", use("i")),
                    kit.sub(element_field(use("segs"), "y1", use("i")), node_y(use("out"), use("i"))),
                ),
                kit.set(
                    node_field(use("out"), "hix", use("ib")),
                    kit.sub(element_field(use("segs"), "x2", use("i")), node_x(use("out"), use("ib"))),
                ),
                kit.set(
                    node_field(use("out"), "hiy", use("ib")),
                    kit.sub(element_field(use("segs"), "y2", use("i")), node_y(use("out"), use("ib"))),
                ),
            ),
        ),
    )

    return library(builder, statements, TYPE_EXPORTS, EXPORTS)
