"""editor-fit.atz: fitting a recorded track into a spline (wat target; dependencies over vector-spline.atz), for
editor-smooth.atz.

A recorded track is a vec (`track_t`; `track_new()`) of `tsample` records (`tsample_make`): the time `t` (ms), `x`,
`y` (mm) and the channel values `c` (an `f64s`; `track_channel_at`). `fit_speeds(track, out)` gives the track's speeds
(mm/s) per sample, for its speed channel. `fit_spline(track, nch, amount, out)` smooths the track by a Gaussian over
the distance along it (`amount`, mm, its sigma), keeps the samples a Ramer-Douglas-Peucker pass over the smoothed
points selects (a quarter of the amount, at least 0.05 mm) as Catmull-Rom nodes of `out` (cleared first, its channel
count `nch`; each node's `t` and channels the smoothed values) and sets the nodes' handles from the Catmull-Rom
segments."""

from .component import imports, record, use
from . import component, editor_types, vector_spline
from .vector_spline import channel_at, interp_at, node_at, sample_channel_at
from ..wasm import math_wasm
from ..wasm.kit import Kit, library

FILE = "editor-fit.atz"

TYPE_EXPORTS = ["track_" + f for f in ["t", "own", "raw", "ref", "mut"]] + [
    "tsample_make"
]
EXPORTS = ["track_new", "fit_speeds", "fit_spline"]

track_channel_at = sample_channel_at


def module(e):
    k = Kit(e)
    x = []
    k.bind(x)
    imports(
        e,
        x,
        ("record", component.RECORD_FILE),
        ("vec", "vec-wasm.atz"),
        ("types", editor_types.FILE),
        ("math", math_wasm.FILE),
        ("spline", vector_spline.FILE),
    )
    use(e, x, "types", editor_types.EXPORTS)
    use(
        e,
        x,
        "spline",
        ["spline_mut", "node_mut", "geom", "interp"]
        + ["segs_" + f for f in ["t", "mut"]],
    )
    record(e, x, "tsample", [(c, "t_f64") for c in ["t", "x", "y"]] + [("c", "f64s_t")])
    # the track vec (its constructor is the `track_new` dependency, so the vec's own is `_vnew`)
    x.append(e.let("track_r", e.call(e.fld(e.v("vec"), "type"), e.v("tsample_t"))))
    for f_ in ["t", "own", "raw", "ref", "mut"]:
        x.append(
            e.let("track_" + f_, e.fld(e.v("track_r"), "type" if f_ == "t" else f_))
        )
    x.append(e.let("track_vnew", e.fld(e.v("track_r"), "new")))
    v = e.v
    f = k.f64

    def M(fn, *args):
        return k.lib("math", fn, *args)

    def SP(fn, *args):
        return k.lib("spline", fn, *args)

    def setv(name, val):
        return e.mb.set(v(name), val)

    def col(rec, name):
        return e.fld(rec, name)

    def at(vec_, name, i):
        """The place of the field `name` of element `i` of the vec `vec_` (segments, track samples)."""
        return e.fld(k.m(vec_, "at", i), name)

    def nat(sp, name, i):
        """The place of the field `name` of node `i` of the spline `sp`."""
        return e.fld(node_at(k, e, sp, i), name)

    def nx(sp, i):
        return nat(sp, "x", i)

    def ny(sp, i):
        return nat(sp, "y", i)

    def chan(sp, i, c):
        return channel_at(k, e, sp, i, c)

    def chani(sp, i, c):
        return interp_at(k, e, sp, i, c)

    def gc(name):
        """The geometry constant `name`."""
        return e.call(
            e.lower(e.call_m(e.fld(e.v("geom"), "make"), "get", e.s(name))), e.tup()
        )

    def ic(name):
        """The interpolation constant `name`."""
        return e.call(
            e.lower(e.call_m(e.fld(e.v("interp"), "make"), "get", e.s(name))), e.tup()
        )

    def zeros(name, n):
        """Statements binding `name` to a new owned `f64s` of `n` zeros (the fit's scratch)."""
        return [e.let(name, k.call("f64s_new", e.tup())), k.m(v(name), "zeroed", n)]

    def scratch(name, j):
        """The fit's scratch column `name` at `j`."""
        return k.m(v(name), "at", j)

    k.dep(x, "track_new", [], [], "track_t", e.ret(k.call("track_vnew", e.tup())))

    def tc(j, c):
        return sample_channel_at(k, e, v("track"), j, c)

    def izeros(name, n):
        """Statements binding `name` to a new owned `ints` of `n` zeros."""
        return [e.let(name, k.call("ints_new", e.tup())), k.m(v(name), "zeroed", n)]

    # The speed (mm/s) at each sample of the track into `out`: the distance from the sample before over the time (at
    # least a millisecond); the first sample's is its successor's.
    k.dep(
        x,
        "fit_speeds",
        ["track", "out"],
        ["track_ref", "f64s_mut"],
        "t_void",
        e.seq(
            k.m(v("out"), "clear", e.tup()),
            e.let("n", e.mb.as_(e.fld(v("track"), "len"), k.lo("t_i32"))),
            k.for_(
                "j",
                0,
                v("n"),
                "speeds",
                k.ifelse(
                    k.eq(v("j"), e.n(0)),
                    k.m(v("out"), "push", f(0)),
                    e.seq(
                        e.let("jp", k.sub(v("j"), e.n(1))),
                        e.let(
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
                        e.let(
                            "dt",
                            k.fmax(
                                k.sub(
                                    at(v("track"), "t", v("j")),
                                    at(v("track"), "t", v("jp")),
                                ),
                                e.n(1e-3),
                            ),
                        ),
                        k.m(
                            v("out"), "push", k.div(k.mul(v("dd"), e.n(1000)), v("dt"))
                        ),
                    ),
                ),
            ),
            k.if_(
                k.gt(v("n"), e.n(1)),
                k.set(k.m(v("out"), "at", e.n(0)), k.m(v("out"), "at", e.n(1))),
            ),
        ),
    )
    k.dep(
        x,
        "fit_spline",
        ["track", "nch", "amount", "out"],
        ["track_ref", "t_i32", "t_f64", "spline_mut"],
        "t_void",
        e.seq(
            SP("sp_clear", v("out")),
            k.set(col(v("out"), "nch"), v("nch")),
            e.let("n", e.mb.as_(e.fld(v("track"), "len"), k.lo("t_i32"))),
            k.if_(k.eq(v("n"), e.n(0)), k.ret()),
            # per sample: distance along the track, then the smoothed x, y, t and channels
            *zeros("dist", v("n")),
            *zeros("sx", v("n")),
            *zeros("sy", v("n")),
            *zeros("st", v("n")),
            *zeros("sc", k.mul(v("n"), v("nch"))),
            e.let("acc", f(0)),
            k.for_(
                "j",
                0,
                v("n"),
                "dists",
                k.if_(
                    k.gt(v("j"), e.n(0)),
                    e.let("jp", k.sub(v("j"), e.n(1))),
                    e.let(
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
            e.let("sigma", k.fmax(v("amount"), e.n(1e-6))),
            e.let("reach", k.mul(v("sigma"), e.n(3))),
            e.let("lo", k.i32(0)),
            k.for_(
                "j",
                0,
                v("n"),
                "smooth",
                e.let("dj", scratch("dist", v("j"))),
                k.loop(
                    "advance",
                    k.if_(
                        k.ge(k.sub(v("dj"), scratch("dist", v("lo"))), v("reach")),
                        setv("lo", k.add(v("lo"), e.n(1))),
                        k.cont("advance"),
                    ),
                    k.brk("advance"),
                ),
                e.let("wsum", f(0)),
                e.let("ax", f(0)),
                e.let("ay", f(0)),
                e.let("atime", f(0)),
                k.for_(
                    "m",
                    v("lo"),
                    v("n"),
                    "window",
                    e.let("dm", scratch("dist", v("m"))),
                    k.if_(k.gt(k.sub(v("dm"), v("dj")), v("reach")), k.brk("window")),
                    e.let("q", k.div(k.sub(v("dm"), v("dj")), v("sigma"))),
                    e.let("w", M("m_exp", k.mul(k.mul(v("q"), v("q")), e.n(-0.5)))),
                    setv("wsum", k.add(v("wsum"), v("w"))),
                    setv(
                        "ax", k.add(v("ax"), k.mul(v("w"), at(v("track"), "x", v("m"))))
                    ),
                    setv(
                        "ay", k.add(v("ay"), k.mul(v("w"), at(v("track"), "y", v("m"))))
                    ),
                    setv(
                        "atime",
                        k.add(v("atime"), k.mul(v("w"), at(v("track"), "t", v("m")))),
                    ),
                    k.for_(
                        "c",
                        0,
                        v("nch"),
                        "chs",
                        e.let("slot", k.add(k.mul(v("j"), v("nch")), v("c"))),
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
                    0,
                    v("nch"),
                    "norm",
                    e.let("slot", k.add(k.mul(v("j"), v("nch")), v("c"))),
                    k.set(
                        scratch("sc", v("slot")),
                        k.div(scratch("sc", v("slot")), v("wsum")),
                    ),
                ),
            ),
            # simplification: Ramer-Douglas-Peucker over the smoothed points, marking kept samples
            *izeros("keep", v("n")),
            e.let("stack", k.call("ints_new", e.tup())),
            k.set(scratch("keep", e.n(0)), k.i32(1)),
            k.set(scratch("keep", k.sub(v("n"), e.n(1))), k.i32(1)),
            e.let("tol", k.fmax(k.mul(v("amount"), e.n(0.25)), e.n(0.05))),
            k.m(v("stack"), "push", k.i32(0)),
            k.m(v("stack"), "push", k.sub(v("n"), e.n(1))),
            k.loop(
                "rdp",
                k.if_(k.eq(e.fld(v("stack"), "len"), e.n(0)), k.brk("rdp")),
                e.let("ib", scratch("stack", k.sub(e.fld(v("stack"), "len"), e.n(1)))),
                e.let("ia", scratch("stack", k.sub(e.fld(v("stack"), "len"), e.n(2)))),
                e.seq(e.let("gone1", k.m(v("stack"), "pop", e.tup()))),
                e.seq(e.let("gone2", k.m(v("stack"), "pop", e.tup()))),
                k.if_(k.le(k.sub(v("ib"), v("ia")), e.n(1)), k.cont("rdp")),
                e.let("px", scratch("sx", v("ia"))),
                e.let("py", scratch("sy", v("ia"))),
                e.let("bx", k.sub(scratch("sx", v("ib")), v("px"))),
                e.let("by", k.sub(scratch("sy", v("ib")), v("py"))),
                e.let("bl", M("m_hypot", v("bx"), v("by"))),
                e.let("best", f(0)),
                e.let("bi", k.add(v("ia"), e.n(1))),
                k.for_(
                    "m",
                    k.add(v("ia"), e.n(1)),
                    v("ib"),
                    "far",
                    e.let("mx", k.sub(scratch("sx", v("m")), v("px"))),
                    e.let("my", k.sub(scratch("sy", v("m")), v("py"))),
                    e.let(
                        "dmb",
                        k.ifelse(
                            k.gt(v("bl"), e.n(1e-9)),
                            k.div(
                                k.fabs(
                                    k.sub(
                                        k.mul(v("mx"), v("by")), k.mul(v("my"), v("bx"))
                                    )
                                ),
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
                0,
                v("n"),
                "nodes",
                k.if_(k.eq(scratch("keep", v("j")), e.n(0)), k.cont("nodes")),
                e.let("i", SP("sp_push", v("out"))),
                k.set(nat(v("out"), "x", v("i")), scratch("sx", v("j"))),
                k.set(nat(v("out"), "y", v("i")), scratch("sy", v("j"))),
                k.set(nat(v("out"), "t", v("i")), scratch("st", v("j"))),
                k.set(nat(v("out"), "geom", v("i")), gc("catmull")),
                k.for_(
                    "c",
                    0,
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
            e.let("segs", SP("segs_new")),
            SP("sp_prepare", v("out"), v("segs")),
            k.for_(
                "i",
                0,
                e.fld(v("segs"), "len"),
                "handles",
                e.let("ib", k.add(v("i"), e.n(1))),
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

    return library(e, x, TYPE_EXPORTS, EXPORTS)
