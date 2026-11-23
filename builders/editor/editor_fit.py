"""editor-fit.atz: fitting a recorded track into a spline (llvm target; dependencies over vector-spline.atz), for
editor-smooth.atz.

A recorded track is a vec (`track_t`; `track_new()`) of `tsample` records (`tsample_make`): the time `t` (ms), `x`,
`y` (mm) and the channel values `c` (an `f64s`; `track_channel_at`). `fit_speeds(track, out)` gives the track's speeds
(mm/s) per sample, for its speed channel. `fit_spline(track, nch, amount, out)` smooths the track by a Gaussian over
the distance along it (`amount`, mm, its sigma), keeps the samples a Ramer-Douglas-Peucker pass over the smoothed
points selects (a quarter of the amount, at least 0.05 mm) as Catmull-Rom nodes of `out` (cleared first, its channel
count `nch`, a `usize`; each node's `t` and channels the smoothed values) and sets the nodes' handles from the
Catmull-Rom segments."""

from .component import imports, record, use
from . import component, editor_types, vector_spline
from .vector_spline import channel_at, interp_at, node_at, sample_channel_at
from ..numeric import math_llvm
from ..llvm.kit import Kit, library

FILE = "editor-fit.atz"

TYPE_EXPORTS = ["track_" + f for f in ["t", "ref", "mut"]] + ["tsample_make"]
EXPORTS = ["track_new", "fit_speeds", "fit_spline"]

track_channel_at = sample_channel_at


def module(builder):
    k = Kit(builder)
    x = []
    k.bind(x)
    imports(
        builder,
        x,
        ("record", component.RECORD_FILE),
        ("vec", "vec-llvm.atz"),
        ("types", editor_types.FILE),
        ("math", math_llvm.FILE),
        ("libc", "libc-core.atz"),
        ("spline", vector_spline.FILE),
    )
    use(builder, x, "types", editor_types.EXPORTS)
    use(
        builder,
        x,
        "spline",
        ["spline_mut", "node_mut", "geom", "interp"] + ["segs_" + f for f in ["t", "mut"]],
    )
    record(builder, x, "tsample", [(c, "t_f64") for c in ["t", "x", "y"]] + [("c", "f64s_t")])
    # the track vec (its constructor is the `track_new` dependency, so the vec's own is `_vnew`)
    x.append(builder.let("track_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use("tsample_t"))))
    for f_ in ["t", "ref", "mut"]:
        x.append(builder.let("track_" + f_, builder.field(builder.use("track_r"), "type" if f_ == "t" else f_)))
    x.append(builder.let("track_vnew", builder.field(builder.use("track_r"), "new")))
    v = builder.use
    f = k.f64

    def M(fn, *args):
        return k.lib("math", fn, *args)

    def SP(fn, *args):
        return k.lib("spline", fn, *args)

    def setv(name, val):
        return builder.module_builder.set(v(name), val)

    def col(rec, name):
        return builder.field(rec, name)

    def at(vec_, name, i):
        """The place of the field `name` of element `i` of the vec `vec_` (segments, track samples)."""
        return builder.field(k.m(vec_, "at", i), name)

    def nat(sp, name, i):
        """The place of the field `name` of node `i` of the spline `sp`."""
        return builder.field(node_at(k, builder, sp, i), name)

    def nx(sp, i):
        return nat(sp, "x", i)

    def ny(sp, i):
        return nat(sp, "y", i)

    def chan(sp, i, c):
        return channel_at(k, builder, sp, i, c)

    def chani(sp, i, c):
        return interp_at(k, builder, sp, i, c)

    def gc(name):
        """The geometry constant `name`."""
        return builder.call(
            builder.lower(builder.call_method(builder.field(builder.use("geom"), "make"), "get", builder.string(name))),
            builder.tuple(),
        )

    def ic(name):
        """The interpolation constant `name`."""
        return builder.call(
            builder.lower(
                builder.call_method(builder.field(builder.use("interp"), "make"), "get", builder.string(name))
            ),
            builder.tuple(),
        )

    def zeros(name, n):
        """Statements binding `name` to a new owned `f64s` of `n` zeros (the fit's scratch)."""
        return [builder.let(name, k.call("f64s_new", builder.tuple())), k.m(v(name), "zeroed", n)]

    def scratch(name, j):
        """The fit's scratch column `name` at `j`."""
        return k.m(v(name), "at", j)

    k.dep(x, "track_new", [], [], "track_t", builder.return_(k.call("track_vnew", builder.tuple())))

    def tc(j, c):
        return sample_channel_at(k, builder, v("track"), j, c)

    def izeros(name, n):
        """Statements binding `name` to a new owned `ints` of `n` zeros."""
        return [builder.let(name, k.call("ints_new", builder.tuple())), k.m(v(name), "zeroed", n)]

    # The speed (mm/s) at each sample of the track into `out`: the distance from the sample before over the time (at
    # least a millisecond); the first sample's is its successor's.
    k.dep(
        x,
        "fit_speeds",
        ["track", "out"],
        ["track_ref", "f64s_mut"],
        "t_void",
        builder.sequence(
            k.m(v("out"), "clear", builder.tuple()),
            builder.let("n", k.num(builder.field(v("track"), "len"), "t_usize")),
            k.for_(
                "j",
                k.num(0, "t_usize"),
                v("n"),
                "speeds",
                k.if_else(
                    k.eq(v("j"), builder.number(0)),
                    k.m(v("out"), "push", f(0)),
                    builder.sequence(
                        builder.let("jp", k.sub(v("j"), builder.number(1))),
                        builder.let(
                            "dd",
                            M(
                                "m_hypot",
                                k.sub(
                                    at(v("track"), "x", v("j")),
                                    at(v("track"), "x", v("jp")),
                                ),
                                k.sub(
                                    at(v("track"), "y", v("j")),
                                    at(v("track"), "y", v("jp")),
                                ),
                            ),
                        ),
                        builder.let(
                            "dt",
                            k.fmax(
                                k.sub(
                                    at(v("track"), "t", v("j")),
                                    at(v("track"), "t", v("jp")),
                                ),
                                builder.number(1e-3),
                            ),
                        ),
                        k.m(v("out"), "push", k.div(k.mul(v("dd"), builder.number(1000)), v("dt"))),
                    ),
                ),
            ),
            k.if_(
                k.gt(v("n"), builder.number(1)),
                k.set(k.m(v("out"), "at", builder.number(0)), k.m(v("out"), "at", builder.number(1))),
            ),
        ),
    )
    k.dep(
        x,
        "fit_spline",
        ["track", "nch", "amount", "out"],
        ["track_ref", "t_usize", "t_f64", "spline_mut"],
        "t_void",
        builder.sequence(
            SP("sp_clear", v("out")),
            k.set(col(v("out"), "nch"), v("nch")),
            builder.let("n", k.num(builder.field(v("track"), "len"), "t_usize")),
            k.if_(k.eq(v("n"), builder.number(0)), k.ret()),
            # per sample: distance along the track, then the smoothed x, y, t and channels
            *zeros("dist", v("n")),
            *zeros("sx", v("n")),
            *zeros("sy", v("n")),
            *zeros("st", v("n")),
            *zeros("sc", k.mul(v("n"), v("nch"))),
            builder.let("acc", f(0)),
            k.for_(
                "j",
                k.num(0, "t_usize"),
                v("n"),
                "dists",
                k.if_(
                    k.gt(v("j"), builder.number(0)),
                    builder.let("jp", k.sub(v("j"), builder.number(1))),
                    builder.let(
                        "dd",
                        M(
                            "m_hypot",
                            k.sub(
                                at(v("track"), "x", v("j")),
                                at(v("track"), "x", v("jp")),
                            ),
                            k.sub(
                                at(v("track"), "y", v("j")),
                                at(v("track"), "y", v("jp")),
                            ),
                        ),
                    ),
                    setv("acc", k.add(v("acc"), v("dd"))),
                ),
                k.set(scratch("dist", v("j")), v("acc")),
            ),
            builder.let("sigma", k.fmax(v("amount"), builder.number(1e-6))),
            builder.let("reach", k.mul(v("sigma"), builder.number(3))),
            builder.let("lo", k.num(0, "t_usize")),
            k.for_(
                "j",
                k.num(0, "t_usize"),
                v("n"),
                "smooth",
                builder.let("dj", scratch("dist", v("j"))),
                k.loop(
                    "advance",
                    k.if_(
                        k.ge(k.sub(v("dj"), scratch("dist", v("lo"))), v("reach")),
                        setv("lo", k.add(v("lo"), builder.number(1))),
                        k.cont("advance"),
                    ),
                    k.brk("advance"),
                ),
                builder.let("wsum", f(0)),
                builder.let("ax", f(0)),
                builder.let("ay", f(0)),
                builder.let("atime", f(0)),
                k.for_(
                    "m",
                    v("lo"),
                    v("n"),
                    "window",
                    builder.let("dm", scratch("dist", v("m"))),
                    k.if_(k.gt(k.sub(v("dm"), v("dj")), v("reach")), k.brk("window")),
                    builder.let("q", k.div(k.sub(v("dm"), v("dj")), v("sigma"))),
                    builder.let("w", M("m_exp", k.mul(k.mul(v("q"), v("q")), builder.number(-0.5)))),
                    setv("wsum", k.add(v("wsum"), v("w"))),
                    setv("ax", k.add(v("ax"), k.mul(v("w"), at(v("track"), "x", v("m"))))),
                    setv("ay", k.add(v("ay"), k.mul(v("w"), at(v("track"), "y", v("m"))))),
                    setv(
                        "atime",
                        k.add(v("atime"), k.mul(v("w"), at(v("track"), "t", v("m")))),
                    ),
                    k.for_(
                        "c",
                        k.num(0, "t_usize"),
                        v("nch"),
                        "chs",
                        builder.let("slot", k.add(k.mul(v("j"), v("nch")), v("c"))),
                        k.set(
                            scratch("sc", v("slot")),
                            k.add(
                                scratch("sc", v("slot")),
                                k.mul(v("w"), tc(v("m"), v("c"))),
                            ),
                        ),
                    ),
                ),
                k.set(scratch("sx", v("j")), k.div(v("ax"), v("wsum"))),
                k.set(scratch("sy", v("j")), k.div(v("ay"), v("wsum"))),
                k.set(scratch("st", v("j")), k.div(v("atime"), v("wsum"))),
                k.for_(
                    "c",
                    k.num(0, "t_usize"),
                    v("nch"),
                    "norm",
                    builder.let("slot", k.add(k.mul(v("j"), v("nch")), v("c"))),
                    k.set(
                        scratch("sc", v("slot")),
                        k.div(scratch("sc", v("slot")), v("wsum")),
                    ),
                ),
            ),
            # simplification: Ramer-Douglas-Peucker over the smoothed points, marking kept samples
            *izeros("keep", v("n")),
            builder.let("stack", k.call("usizes_new", builder.tuple())),
            k.set(scratch("keep", builder.number(0)), k.i32(1)),
            k.set(scratch("keep", k.sub(v("n"), builder.number(1))), k.i32(1)),
            builder.let("tol", k.fmax(k.mul(v("amount"), builder.number(0.25)), builder.number(0.05))),
            k.m(v("stack"), "push", k.num(0, "t_usize")),
            k.m(v("stack"), "push", k.sub(v("n"), builder.number(1))),
            k.loop(
                "rdp",
                k.if_(k.eq(builder.field(v("stack"), "len"), builder.number(0)), k.brk("rdp")),
                builder.let("ib", scratch("stack", k.sub(builder.field(v("stack"), "len"), builder.number(1)))),
                builder.let("ia", scratch("stack", k.sub(builder.field(v("stack"), "len"), builder.number(2)))),
                builder.sequence(builder.let("gone1", k.m(v("stack"), "pop", builder.tuple()))),
                builder.sequence(builder.let("gone2", k.m(v("stack"), "pop", builder.tuple()))),
                k.if_(k.le(k.sub(v("ib"), v("ia")), builder.number(1)), k.cont("rdp")),
                builder.let("px", scratch("sx", v("ia"))),
                builder.let("py", scratch("sy", v("ia"))),
                builder.let("bx", k.sub(scratch("sx", v("ib")), v("px"))),
                builder.let("by", k.sub(scratch("sy", v("ib")), v("py"))),
                builder.let("bl", M("m_hypot", v("bx"), v("by"))),
                builder.let("best", f(0)),
                builder.let("bi", k.add(v("ia"), builder.number(1))),
                k.for_(
                    "m",
                    k.add(v("ia"), builder.number(1)),
                    v("ib"),
                    "far",
                    builder.let("mx", k.sub(scratch("sx", v("m")), v("px"))),
                    builder.let("my", k.sub(scratch("sy", v("m")), v("py"))),
                    builder.let(
                        "dmb",
                        k.if_else(
                            k.gt(v("bl"), builder.number(1e-9)),
                            k.div(
                                k.fabs(k.sub(k.mul(v("mx"), v("by")), k.mul(v("my"), v("bx")))),
                                v("bl"),
                            ),
                            M("m_hypot", v("mx"), v("my")),
                        ),
                    ),
                    k.if_(
                        k.gt(v("dmb"), v("best")),
                        setv("best", v("dmb")),
                        setv("bi", v("m")),
                    ),
                ),
                k.if_(
                    k.gt(v("best"), v("tol")),
                    k.set(scratch("keep", v("bi")), k.i32(1)),
                    k.m(v("stack"), "push", v("ia")),
                    k.m(v("stack"), "push", v("bi")),
                    k.m(v("stack"), "push", v("bi")),
                    k.m(v("stack"), "push", v("ib")),
                ),
            ),
            # the kept samples become the nodes
            k.for_(
                "j",
                k.num(0, "t_usize"),
                v("n"),
                "nodes",
                k.if_(k.eq(scratch("keep", v("j")), builder.number(0)), k.cont("nodes")),
                builder.let("i", SP("sp_push", v("out"))),
                k.set(nat(v("out"), "x", v("i")), scratch("sx", v("j"))),
                k.set(nat(v("out"), "y", v("i")), scratch("sy", v("j"))),
                k.set(nat(v("out"), "t", v("i")), scratch("st", v("j"))),
                k.set(nat(v("out"), "geom", v("i")), gc("catmull")),
                k.for_(
                    "c",
                    k.num(0, "t_usize"),
                    v("nch"),
                    "chs",
                    k.set(
                        chan(v("out"), v("i"), v("c")),
                        scratch("sc", k.add(k.mul(v("j"), v("nch")), v("c"))),
                    ),
                    k.set(chani(v("out"), v("i"), v("c")), ic("linear")),
                ),
            ),
            # handles: the Catmull-Rom segments' Bézier controls, relative to their nodes
            builder.let("segs", SP("segs_new")),
            SP("sp_prepare", v("out"), v("segs")),
            k.for_(
                "i",
                k.num(0, "t_usize"),
                builder.field(v("segs"), "len"),
                "handles",
                builder.let("ib", k.add(v("i"), builder.number(1))),
                k.set(
                    nat(v("out"), "hox", v("i")),
                    k.sub(at(v("segs"), "x1", v("i")), nx(v("out"), v("i"))),
                ),
                k.set(
                    nat(v("out"), "hoy", v("i")),
                    k.sub(at(v("segs"), "y1", v("i")), ny(v("out"), v("i"))),
                ),
                k.set(
                    nat(v("out"), "hix", v("ib")),
                    k.sub(at(v("segs"), "x2", v("i")), nx(v("out"), v("ib"))),
                ),
                k.set(
                    nat(v("out"), "hiy", v("ib")),
                    k.sub(at(v("segs"), "y2", v("i")), ny(v("out"), v("ib"))),
                ),
            ),
        ),
    )

    return library(builder, x, TYPE_EXPORTS, EXPORTS)
