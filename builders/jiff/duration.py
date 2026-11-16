"""Signed durations (jiff signed_duration.rs).

jiff's `Option`-returning operations (`checked_*`, `try_from_*`) return an option (`OSD`); the operations jiff panics
in on overflow (`new`, `abs`, `from_<unit>_i128`) are fallible, failing with `signed_duration_overflow`; those
panicking on a bad float (`from_secs_f64`, `mul_f64`, `div_f64`) fail with the error of `try_from_secs_f64` they
unwrap. The i128 totals and constructors use int128.py's functions. jiff's f32 methods aren't ported (no f32 prim).

The statement helpers here (`sd_add`, `balance`, `add_overflows`, ...) are shared with offset.py and timestamp.py,
which do signed duration arithmetic inside their own bodies (with their own errors)."""

from .spec import I64_MAX, I64_MIN, NANOS_PER_SEC, Case, error, fn, option, struct

SD = struct("signed_duration", ("secs", "i64"), ("nanos", "i32"))
OSD = option(SD)

# a signed duration operation overflowed where jiff panics (`new`, `abs`)
error("signed_duration_overflow")

SUBSEC_MAX = NANOS_PER_SEC - 1


def add_overflows(c, a, b):
    """A bool: the i64 sum `a() + b()` (thunks, without effects) overflows (the bound is computed only on the side
    where it can't overflow itself)."""
    below = c.if_(c.lt(b(), c.k64(0)), c.lt(a(), c.sub(c.k64(I64_MIN), b())), c.k(False, "bool"))
    return c.if_(c.gt(b(), c.k64(0)), c.gt(a(), c.sub(c.k64(I64_MAX), b())), below)


def is_negative(c, d):
    """The signed duration `d()` (a thunk) is negative."""
    return c.or_(c.lt(c.get(d(), "secs"), c.k64(0)), c.lt(c.get(d(), "nanos"), c.k32(0)))


def is_positive(c, d):
    return c.or_(c.gt(c.get(d(), "secs"), c.k64(0)), c.gt(c.get(d(), "nanos"), c.k32(0)))


def balance(c, s, n):
    """Statements giving the locals `s` (i64) and `n` (i32, `|n| < 10^9`) the same sign, moving one second toward
    zero (never overflows)."""
    sv, nv = (lambda: c.v(s)), (lambda: c.v(n))
    return c.seq(
        c.if_(
            c.and_(c.lt(sv(), c.k64(0)), c.gt(nv(), c.k32(0))),
            c.seq(c.set(sv(), c.add(sv(), c.k64(1))), c.set(nv(), c.sub(nv(), c.k32(NANOS_PER_SEC)))),
        ),
        c.if_(
            c.and_(c.gt(sv(), c.k64(0)), c.lt(nv(), c.k32(0))),
            c.seq(c.set(sv(), c.sub(sv(), c.k64(1))), c.set(nv(), c.add(nv(), c.k32(NANOS_PER_SEC)))),
        ),
    )


def sd_value(c, secs, nanos):
    return c.new(SD, secs=secs, nanos=nanos)


def sd_min(c):
    return sd_value(c, c.k64(I64_MIN), c.k32(-SUBSEC_MAX))


def sd_max(c):
    return sd_value(c, c.k64(I64_MAX), c.k32(SUBSEC_MAX))


def sd_neg(c, d):
    """The negation of the signed duration `d()` whose seconds aren't `i64::MIN`."""
    return sd_value(c, c.neg(c.get(d(), "secs")), c.neg(c.get(d(), "nanos")))


def secs_is_min(c, d):
    return c.eq(c.get(d(), "secs"), c.k64(I64_MIN))


def sd_add(c, a, b, overflow, done):
    """Statements adding the signed durations `a()`, `b()` (jiff's `checked_add`) into the locals `__ss`, `__sn`, then
    `done()`. On overflow, `overflow()` (a statement leaving the body); `overflow` None: the sum can't overflow."""
    s, n = (lambda: c.v("__ss")), (lambda: c.v("__sn"))
    sa, sb = (lambda: c.get(a(), "secs")), (lambda: c.get(b(), "secs"))
    checks = [] if overflow is None else [c.if_(add_overflows(c, sa, sb), overflow())]
    carry_up = [] if overflow is None else [c.if_(c.eq(s(), c.k64(I64_MAX)), overflow())]
    carry_down = [] if overflow is None else [c.if_(c.eq(s(), c.k64(I64_MIN)), overflow())]
    return c.seq(
        *checks,
        c.let("__ss", c.add(sa(), sb())),
        c.let("__sn", c.add(c.get(a(), "nanos"), c.get(b(), "nanos"))),
        c.if_(
            c.ne(n(), c.k32(0)),
            c.seq(
                c.if_(
                    c.ge(n(), c.k32(NANOS_PER_SEC)),
                    c.seq(c.set(n(), c.sub(n(), c.k32(NANOS_PER_SEC))), *carry_up, c.set(s(), c.add(s(), c.k64(1)))),
                    c.if_(
                        c.le(n(), c.k32(-NANOS_PER_SEC)),
                        c.seq(
                            c.set(n(), c.add(n(), c.k32(NANOS_PER_SEC))),
                            *carry_down,
                            c.set(s(), c.sub(s(), c.k64(1))),
                        ),
                    ),
                ),
                balance(c, "__ss", "__sn"),
            ),
        ),
        done(),
    )


def sd_sum(c):
    return sd_value(c, c.v("__ss"), c.v("__sn"))


def _overflow(c):
    return c.fail("signed_duration_overflow")


def _none(c):
    """Returns `None` (an option-returning operation overflowed)."""
    return c.ret(c.none(OSD))


def _some(c, value):
    return c.ret(c.some(OSD, value))


def _d(c, name="duration"):
    return lambda: c.p(name)


# --- construction ---


@fn("signed_duration_new", [("secs", "i64"), ("nanos", "i32")], SD, fallible=True)
def signed_duration_new(c):
    s, n = (lambda: c.v("s")), (lambda: c.v("n"))
    return c.seq(
        c.let("s", c.p("secs")),
        c.let("n", c.p("nanos")),
        c.if_(
            c.not_(c.and_(c.gt(n(), c.k32(-NANOS_PER_SEC)), c.lt(n(), c.k32(NANOS_PER_SEC)))),
            c.seq(
                c.let("add", c.wrap(c.div(n(), c.k32(NANOS_PER_SEC)), "i64")),
                c.if_(add_overflows(c, s, lambda: c.v("add")), _overflow(c)),
                c.set(s(), c.add(s(), c.v("add"))),
                c.set(n(), c.rem(n(), c.k32(NANOS_PER_SEC))),
            ),
        ),
        balance(c, "s", "n"),
        c.ret(sd_value(c, s(), n())),
    )


@fn("signed_duration_zero", [], SD)
def signed_duration_zero(c):
    return c.ret(sd_value(c, c.k64(0), c.k32(0)))


@fn("signed_duration_min", [], SD)
def signed_duration_min(c):
    return c.ret(sd_min(c))


@fn("signed_duration_max", [], SD)
def signed_duration_max(c):
    return c.ret(sd_max(c))


@fn("signed_duration_from_secs", [("secs", "i64")], SD)
def signed_duration_from_secs(c):
    return c.ret(sd_value(c, c.p("secs"), c.k32(0)))


def _from_units(c, name, per_sec, nanos_per):
    """`SignedDuration::from_<unit>` for the i64 parameter `name` of a unit `per_sec` to the second."""
    return c.ret(
        sd_value(
            c,
            c.div(c.p(name), c.k64(per_sec)),
            c.mul(c.wrap(c.rem(c.p(name), c.k64(per_sec)), "i32"), c.k32(nanos_per)),
        )
    )


@fn("signed_duration_from_millis", [("millis", "i64")], SD)
def signed_duration_from_millis(c):
    return _from_units(c, "millis", 1000, 1_000_000)


@fn("signed_duration_from_micros", [("micros", "i64")], SD)
def signed_duration_from_micros(c):
    return _from_units(c, "micros", 1_000_000, 1000)


@fn("signed_duration_from_nanos", [("nanos", "i64")], SD)
def signed_duration_from_nanos(c):
    return _from_units(c, "nanos", NANOS_PER_SEC, 1)


def _try_from(c, name, per):
    """`SignedDuration::try_from_<unit>` for the i64 parameter `name` of `per` seconds."""
    lo, hi = -((-I64_MIN) // per), I64_MAX // per
    x = lambda: c.p(name)  # noqa: E731
    return c.seq(
        c.if_(c.or_(c.lt(x(), c.k64(lo)), c.gt(x(), c.k64(hi))), _none(c)),
        _some(c, sd_value(c, c.mul(x(), c.k64(per)), c.k32(0))),
    )


@fn("signed_duration_try_from_hours", [("hours", "i64")], OSD)
def signed_duration_try_from_hours(c):
    return _try_from(c, "hours", 3600)


@fn("signed_duration_try_from_mins", [("mins", "i64")], OSD)
def signed_duration_try_from_mins(c):
    return _try_from(c, "mins", 60)


# --- accessors ---


@fn("signed_duration_is_zero", [("duration", SD)], "bool")
def signed_duration_is_zero(c):
    d = _d(c)
    return c.ret(c.and_(c.eq(c.get(d(), "secs"), c.k64(0)), c.eq(c.get(d(), "nanos"), c.k32(0))))


@fn("signed_duration_is_positive", [("duration", SD)], "bool")
def signed_duration_is_positive(c):
    return c.ret(is_positive(c, _d(c)))


@fn("signed_duration_is_negative", [("duration", SD)], "bool")
def signed_duration_is_negative(c):
    return c.ret(is_negative(c, _d(c)))


def signum_of(c, d):
    """The i8 signum of `d()` (a thunk of a struct with the i64 field `secs` and the i32 field `nanos` of one
    sign)."""
    zero = c.and_(c.eq(c.get(d(), "secs"), c.k64(0)), c.eq(c.get(d(), "nanos"), c.k32(0)))
    pos = c.or_(c.gt(c.get(d(), "secs"), c.k64(0)), c.gt(c.get(d(), "nanos"), c.k32(0)))
    return c.if_(zero, c.k(0, "i8"), c.if_(pos, c.k(1, "i8"), c.k(-1, "i8")))


@fn("signed_duration_signum", [("duration", SD)], "i8")
def signed_duration_signum(c):
    return c.ret(signum_of(c, _d(c)))


@fn("signed_duration_as_secs", [("duration", SD)], "i64")
def signed_duration_as_secs(c):
    return c.ret(c.get(c.p("duration"), "secs"))


@fn("signed_duration_as_mins", [("duration", SD)], "i64")
def signed_duration_as_mins(c):
    return c.ret(c.div(c.get(c.p("duration"), "secs"), c.k64(60)))


@fn("signed_duration_as_hours", [("duration", SD)], "i64")
def signed_duration_as_hours(c):
    return c.ret(c.div(c.get(c.p("duration"), "secs"), c.k64(3600)))


@fn("signed_duration_subsec_nanos", [("duration", SD)], "i32")
def signed_duration_subsec_nanos(c):
    return c.ret(c.get(c.p("duration"), "nanos"))


@fn("signed_duration_subsec_micros", [("duration", SD)], "i32")
def signed_duration_subsec_micros(c):
    return c.ret(c.div(c.get(c.p("duration"), "nanos"), c.k32(1000)))


@fn("signed_duration_subsec_millis", [("duration", SD)], "i32")
def signed_duration_subsec_millis(c):
    return c.ret(c.div(c.get(c.p("duration"), "nanos"), c.k32(1_000_000)))


# --- arithmetic ---


@fn("signed_duration_checked_neg", [("duration", SD)], OSD)
def signed_duration_checked_neg(c):
    return c.seq(c.if_(secs_is_min(c, _d(c)), _none(c)), _some(c, sd_neg(c, _d(c))))


@fn("signed_duration_abs", [("duration", SD)], SD, fallible=True)
def signed_duration_abs(c):
    d = _d(c)

    def abs_of(field, prim):
        return c.if_(c.lt(c.get(d(), field), c.k(0, prim)), c.neg(c.get(d(), field)), c.get(d(), field))

    return c.seq(
        c.if_(secs_is_min(c, d), _overflow(c)), c.ret(sd_value(c, abs_of("secs", "i64"), abs_of("nanos", "i32")))
    )


def _lhs_rhs(c):
    return (lambda: c.p("lhs")), (lambda: c.p("rhs"))


@fn("signed_duration_checked_add", [("lhs", SD), ("rhs", SD)], OSD)
def signed_duration_checked_add(c):
    a, b = _lhs_rhs(c)
    return sd_add(c, a, b, lambda: _none(c), lambda: _some(c, sd_sum(c)))


def _saturated(c, negative):
    """Returns `MIN` when `negative` (a bool expression), else `MAX`."""
    return c.ret(c.if_(negative, sd_min(c), sd_max(c)))


@fn("signed_duration_saturating_add", [("lhs", SD), ("rhs", SD)], SD)
def signed_duration_saturating_add(c):
    a, b = _lhs_rhs(c)
    return sd_add(c, a, b, lambda: _saturated(c, is_negative(c, b)), lambda: c.ret(sd_sum(c)))


@fn("signed_duration_checked_sub", [("lhs", SD), ("rhs", SD)], OSD)
def signed_duration_checked_sub(c):
    a, b = _lhs_rhs(c)
    return c.seq(
        c.if_(secs_is_min(c, b), _none(c)),
        sd_add(c, a, lambda: sd_neg(c, b), lambda: _none(c), lambda: _some(c, sd_sum(c))),
    )


@fn("signed_duration_saturating_sub", [("lhs", SD), ("rhs", SD)], SD)
def signed_duration_saturating_sub(c):
    a, b = _lhs_rhs(c)
    saturate = lambda: _saturated(c, is_positive(c, b))  # noqa: E731
    return c.seq(
        c.if_(secs_is_min(c, b), saturate()), sd_add(c, a, lambda: sd_neg(c, b), saturate, lambda: c.ret(sd_sum(c)))
    )


def _mul(c, overflow, done):
    """`checked_mul` of the parameters `duration` and `rhs` (i32), `overflow()` leaving on overflow, `done(v)` with
    the product `v`."""
    d = _d(c)
    r, secs, add = (lambda: c.v("r")), (lambda: c.get(d(), "secs")), (lambda: c.v("addsecs"))
    nps = lambda: c.k64(NANOS_PER_SEC)  # noqa: E731
    return c.seq(
        c.let("r", c.wrap(c.p("rhs"), "i64")),
        c.let("n64", c.mul(c.wrap(c.get(d(), "nanos"), "i64"), r())),
        c.let("addsecs", c.div(c.v("n64"), nps())),
        c.let("nanos", c.wrap(c.rem(c.v("n64"), nps()), "i32")),
        c.if_(
            c.gt(r(), c.k64(0)),
            c.if_(
                c.or_(c.gt(secs(), c.div(c.k64(I64_MAX), r())), c.lt(secs(), c.div(c.k64(I64_MIN), r()))), overflow()
            ),
        ),
        c.if_(c.eq(r(), c.k64(-1)), c.if_(c.eq(secs(), c.k64(I64_MIN)), overflow())),
        c.if_(
            c.lt(r(), c.k64(-1)),
            c.if_(
                c.or_(c.lt(secs(), c.div(c.k64(I64_MAX), r())), c.gt(secs(), c.div(c.k64(I64_MIN), r()))), overflow()
            ),
        ),
        c.let("product", c.mul(secs(), r())),
        c.if_(add_overflows(c, lambda: c.v("product"), add), overflow()),
        done(sd_value(c, c.add(c.v("product"), add()), c.v("nanos"))),
    )


@fn("signed_duration_checked_mul", [("duration", SD), ("rhs", "i32")], OSD)
def signed_duration_checked_mul(c):
    return _mul(c, lambda: _none(c), lambda v: _some(c, v))


@fn("signed_duration_saturating_mul", [("duration", SD), ("rhs", "i32")], SD)
def signed_duration_saturating_mul(c):
    rhs_neg = lambda: c.lt(c.p("rhs"), c.k32(0))  # noqa: E731
    negative = lambda: c.if_(is_negative(c, _d(c)), c.not_(rhs_neg()), rhs_neg())  # noqa: E731
    return _mul(c, lambda: _saturated(c, negative()), c.ret)


@fn("signed_duration_checked_div", [("duration", SD), ("rhs", "i32")], OSD)
def signed_duration_checked_div(c):
    d = _d(c)
    r = lambda: c.v("r")  # noqa: E731
    return c.seq(
        c.if_(c.eq(c.p("rhs"), c.k32(0)), _none(c)),
        c.if_(c.and_(secs_is_min(c, d), c.eq(c.p("rhs"), c.k32(-1))), _none(c)),
        c.let("r", c.wrap(c.p("rhs"), "i64")),
        c.let("secs", c.div(c.get(d(), "secs"), r())),
        c.let("addsecs", c.rem(c.get(d(), "secs"), r())),
        c.let("nanos", c.div(c.get(d(), "nanos"), c.p("rhs"))),
        c.let("addnanos", c.rem(c.get(d(), "nanos"), c.p("rhs"))),
        c.let("left", c.add(c.mul(c.v("addsecs"), c.k64(NANOS_PER_SEC)), c.wrap(c.v("addnanos"), "i64"))),
        c.set(c.v("nanos"), c.add(c.v("nanos"), c.wrap(c.div(c.v("left"), r()), "i32"))),
        _some(c, sd_value(c, c.v("secs"), c.v("nanos"))),
    )


# --- i128 totals and constructors ---

I128_TOTALS = ["i128_from_i64", "i128_mul", "i128_add"]


def i128_total(c, secs, sub, per_sec):
    """`secs * per_sec + sub` as an i128 (`secs()`, `sub()` thunks of i64 values): jiff's `as_<unit>` totals, which
    never overflow an i128."""
    wide = lambda x: c.call("i128_from_i64", x)  # noqa: E731
    return c.call("i128_add", c.call("i128_mul", wide(secs()), wide(c.k64(per_sec))), wide(sub()))


def subsec_units(c, nanos, per_sec):
    """The subsecond nanoseconds `nanos` (an i32) in whole units of `1 / per_sec` seconds, as an i64."""
    return c.wrap(c.div(nanos, c.k32(NANOS_PER_SEC // per_sec)), "i64")


def _as_total(c, per_sec):
    d = _d(c)
    sub = lambda: subsec_units(c, c.get(d(), "nanos"), per_sec)  # noqa: E731
    return c.ret(i128_total(c, lambda: c.get(d(), "secs"), sub, per_sec))


@fn("signed_duration_as_millis", [("duration", SD)], "i128", calls=I128_TOTALS)
def signed_duration_as_millis(c):
    return _as_total(c, 1000)


@fn("signed_duration_as_micros", [("duration", SD)], "i128", calls=I128_TOTALS)
def signed_duration_as_micros(c):
    return _as_total(c, 1_000_000)


@fn("signed_duration_as_nanos", [("duration", SD)], "i128", calls=I128_TOTALS)
def signed_duration_as_nanos(c):
    return _as_total(c, NANOS_PER_SEC)


I128_SPLIT = ["i128_from_i64", "i128_div", "i128_rem", "i128_to_i64", "i128_as_i64"]


def i128_split(c, name, per_sec, out_of_range, done):
    """Splits the i128 parameter `name` of a unit `per_sec` to the second into whole seconds and the remainder:
    `out_of_range()` leaves when the seconds don't fit an i64, else `done(secs, rem)` (expressions: i64 seconds, i64
    remainder, `|rem| < per_sec`)."""
    per = lambda: c.call("i128_from_i64", c.k64(per_sec))  # noqa: E731
    rem = c.call("i128_as_i64", c.call("i128_rem", c.p(name), per()))
    return c.match(
        c.call("i128_to_i64", c.call("i128_div", c.p(name), per())),
        [("some", c.seq(c.let("rem", rem), done(c.v("secs"), c.v("rem")))), ("none", out_of_range())],
        bind="secs",
    )


def _try_from_i128(c, name, per_sec, out_of_range, done):
    """`SignedDuration::try_from_<unit>_i128` of the i128 parameter `name`: `done(v)` with the duration."""
    nanos = lambda rem: c.mul(c.wrap(rem, "i32"), c.k32(NANOS_PER_SEC // per_sec))  # noqa: E731
    return i128_split(c, name, per_sec, out_of_range, lambda secs, rem: done(sd_value(c, secs, nanos(rem))))


# (unit, the parameter's name, the unit's count per second)
I128_UNITS = [("millis", "millis", 1000), ("micros", "micros", 1_000_000), ("nanos", "nanos", NANOS_PER_SEC)]


def _i128_constructors(unit, name, per_sec):
    @fn("signed_duration_try_from_" + unit + "_i128", [(name, "i128")], OSD, calls=I128_SPLIT)
    def try_from(c):
        return _try_from_i128(c, name, per_sec, lambda: _none(c), lambda v: _some(c, v))

    # jiff panics when the seconds overflow an i64
    @fn("signed_duration_from_" + unit + "_i128", [(name, "i128")], SD, fallible=True, calls=I128_SPLIT)
    def from_(c):
        return _try_from_i128(c, name, per_sec, lambda: _overflow(c), c.ret)


for _unit, _name, _per in I128_UNITS:
    _i128_constructors(_unit, _name, _per)


# --- f64 conversions ---


def f64k(c, x):
    return c.k(float(x), "f64")


def _f64_i64_bound(c):
    """`i64::MIN as f64` (-2^63, exact), built from an i64 constant."""
    return c.to_float(c.k64(I64_MIN))


def _as_f64(c, d, secs_scale, nanos_per):
    """`(secs as f64) * secs_scale + (nanos as f64) / nanos_per` of the signed duration `d()` (no scaling of the
    seconds when `secs_scale` is None)."""
    secs = c.to_float(c.get(d(), "secs"))
    if secs_scale is not None:
        secs = c.mul(secs, f64k(c, secs_scale))
    return c.add(secs, c.div(c.to_float(c.get(d(), "nanos")), f64k(c, nanos_per)))


@fn("signed_duration_as_secs_f64", [("duration", SD)], "f64")
def signed_duration_as_secs_f64(c):
    return c.ret(_as_f64(c, _d(c), None, NANOS_PER_SEC))


@fn("signed_duration_as_millis_f64", [("duration", SD)], "f64")
def signed_duration_as_millis_f64(c):
    return c.ret(_as_f64(c, _d(c), 1000, 1_000_000))


# a non-finite f64 converted to a signed duration
error("signed_duration_convert_non_finite")
# an f64 of seconds outside `i64::MIN as f64 ..= i64::MAX as f64`
error("signed_duration_float_out_of_range")


@fn("signed_duration_try_from_secs_f64", [("secs", "f64")], SD, fallible=True)
def signed_duration_try_from_secs_f64(c):
    """jiff's `try_from_secs_f64`. Rust's `as i64` saturates: the one value in range that doesn't fit is
    `i64::MAX as f64` (2^63), which saturates to `i64::MAX`. `fract` is `secs - trunc(secs)`, with the truncation
    the converted seconds (exact: below 2^52 in magnitude a truncated double converts exactly, above it every double
    is an integer); `round` is half away from zero over the exact difference to the truncation. A rounded nanosecond
    of 10^9 needs a fraction, so seconds below 2^52 in magnitude: the carry into the seconds never overflows (jiff's
    `checked_add` there can't fail)."""
    x, s, n = (lambda: c.v("x")), (lambda: c.v("s")), (lambda: c.v("n"))
    y, t, r = (lambda: c.v("y")), (lambda: c.v("t")), (lambda: c.v("r"))
    return c.seq(
        c.let("x", c.p("secs")),
        c.if_(c.not_(c.eq(c.sub(x(), x()), f64k(c, 0))), c.fail("signed_duration_convert_non_finite")),
        c.if_(
            c.not_(c.and_(c.le(_f64_i64_bound(c), x()), c.le(x(), c.neg(_f64_i64_bound(c))))),
            c.fail("signed_duration_float_out_of_range"),
        ),
        c.let("s", c.if_(c.ge(x(), c.neg(_f64_i64_bound(c))), c.k64(I64_MAX), c.trunc(x(), "i64"))),
        c.let("y", c.mul(c.sub(x(), c.to_float(s())), f64k(c, NANOS_PER_SEC))),
        c.let("t", c.trunc(y(), "i64")),
        c.let("r", c.sub(y(), c.to_float(t()))),
        c.if_(c.ge(r(), f64k(c, 0.5)), c.set(t(), c.add(t(), c.k64(1)))),
        c.if_(c.le(r(), f64k(c, -0.5)), c.set(t(), c.sub(t(), c.k64(1)))),
        c.let("n", c.wrap(t(), "i32")),
        c.if_(c.eq(n(), c.k32(NANOS_PER_SEC)), c.seq(c.set(s(), c.add(s(), c.k64(1))), c.set(n(), c.k32(0)))),
        c.if_(c.eq(n(), c.k32(-NANOS_PER_SEC)), c.seq(c.set(s(), c.sub(s(), c.k64(1))), c.set(n(), c.k32(0)))),
        c.ret(sd_value(c, s(), n())),
    )


# jiff panics where `try_from_secs_f64` fails: these fail with its error
FROM_F64 = "signed_duration_try_from_secs_f64"


@fn("signed_duration_from_secs_f64", [("secs", "f64")], SD, fallible=True, calls=[FROM_F64])
def signed_duration_from_secs_f64(c):
    return c.ret(c.call(FROM_F64, c.p("secs")))


@fn("signed_duration_mul_f64", [("duration", SD), ("rhs", "f64")], SD, fallible=True, calls=[FROM_F64])
def signed_duration_mul_f64(c):
    return c.ret(c.call(FROM_F64, c.mul(c.p("rhs"), _as_f64(c, _d(c), None, NANOS_PER_SEC))))


@fn("signed_duration_div_f64", [("duration", SD), ("rhs", "f64")], SD, fallible=True, calls=[FROM_F64])
def signed_duration_div_f64(c):
    return c.ret(c.call(FROM_F64, c.div(_as_f64(c, _d(c), None, NANOS_PER_SEC), c.p("rhs"))))


@fn("signed_duration_div_duration_f64", [("lhs", SD), ("rhs", SD)], "f64")
def signed_duration_div_duration_f64(c):
    a, b = _lhs_rhs(c)
    return c.ret(c.div(_as_f64(c, a, NANOS_PER_SEC, 1), _as_f64(c, b, NANOS_PER_SEC, 1)))


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


def sd(secs, nanos=0):
    """A signed duration argument: one sign (the oracle builds it with `new`, which would rebalance it)."""
    assert secs == 0 or nanos == 0 or (secs < 0) == (nanos < 0), (secs, nanos)
    return {"secs": secs, "nanos": nanos}


SD_MIN = sd(I64_MIN, -SUBSEC_MAX)
SD_MAX = sd(I64_MAX, SUBSEC_MAX)

for args in [
    (0, 0),
    (1, -500_000_000),
    (-1, 500_000_000),
    (-1, -500_000_000),
    (5, 1_999_999_999),
    (5, -1_999_999_999),
    (-5, 1_999_999_999),
    (0, -(2**31)),
    (-3, 2**31 - 1),
    (I64_MAX, 999_999_999),
    (I64_MAX, 1_000_000_000),
    (I64_MAX - 1, 2**31 - 1),
    (I64_MIN, -999_999_999),
    (I64_MIN, -1_000_000_000),
    (I64_MIN + 1, -(2**31)),
    (I64_MIN, 1),
    (I64_MAX, -1),
]:
    case("signed_duration_new", *args)
for name in ["signed_duration_zero", "signed_duration_min", "signed_duration_max"]:
    case(name)
for x in [-1, 1234567, -1001, I64_MAX, I64_MIN]:
    for name in ["from_secs", "from_millis", "from_micros", "from_nanos"]:
        case("signed_duration_" + name, x)
for h in [-1, 1234567, I64_MAX // 3600, I64_MAX // 3600 + 1, -(2**63 // 3600), -(2**63 // 3600) - 1]:
    case("signed_duration_try_from_hours", h)
for m in [-1, 1234567, I64_MAX // 60, I64_MAX // 60 + 1, -(2**63 // 60), -(2**63 // 60) - 1]:
    case("signed_duration_try_from_mins", m)

UNARY = [
    "is_zero",
    "is_positive",
    "is_negative",
    "signum",
    "as_secs",
    "as_mins",
    "as_hours",
    "subsec_nanos",
    "subsec_micros",
    "subsec_millis",
    "checked_neg",
    "abs",
]
for names, ds in [
    (UNARY[0:4], [sd(0), sd(0, 1), sd(0, -1), sd(-3600)]),
    (UNARY[4:7], [sd(3599, 999_999_999), sd(-7261, -1_234_567), SD_MIN]),
    (UNARY[7:10], [sd(7261, 1_234_567), sd(-1, -999_999)]),
    (UNARY[10:12], [sd(-1, -500_000_000), SD_MIN, sd(I64_MIN + 1, -5), SD_MAX]),
]:
    for d in ds:
        for name in names:
            case("signed_duration_" + name, d)

PAIRS = [
    (sd(1, 500_000_000), sd(2, 600_000_000)),
    (sd(1, 500_000_000), sd(-2, -600_000_000)),
    (sd(-1, -500_000_000), sd(-2, -600_000_000)),
    (sd(5), sd(0, -1)),
    (sd(-5), sd(0, 1)),
    (SD_MAX, sd(0, 1)),
    (SD_MIN, sd(0, -1)),
    (SD_MIN, sd(0, 1)),
    (SD_MAX, SD_MIN),
    (sd(I64_MAX - 1, 500_000_000), sd(0, 500_000_000)),
    (sd(I64_MIN + 1, -500_000_000), sd(0, -500_000_000)),
    (sd(-1), sd(I64_MIN)),
]
for a, b in PAIRS:
    for name in ["checked_add", "saturating_add", "checked_sub", "saturating_sub"]:
        case("signed_duration_" + name, a, b)

MUL_DIV = ["checked_mul", "saturating_mul", "checked_div"]
for d in [sd(1, 500_000_000), sd(-1, -500_000_000), sd(10, 1), SD_MAX]:
    for f in [0, -1, 3, -7, -(2**31)]:
        for name in MUL_DIV:
            case("signed_duration_" + name, d, f)
for d, f in [
    (sd(I64_MAX // 2 + 1), 2),
    (sd(I64_MIN // 2), 2),
    (sd(I64_MIN // 2 - 1), 2),
    (sd(-(I64_MIN // 2)), -2),
    (sd(-(I64_MIN // 2) + 1), -2),
    (sd(I64_MIN), -1),
    (sd(I64_MAX // 3, 999_999_999), 3),
    (sd(4_294_967_296), 2**31 - 1),
]:
    for name in MUL_DIV[:2]:
        case("signed_duration_" + name, d, f)
for d, f in [(sd(I64_MIN), -1), (sd(I64_MIN + 1), -1), (sd(-10, -1), 3), (sd(4_294_967_299), -(2**31)), (SD_MIN, 2)]:
    case("signed_duration_checked_div", d, f)

# i128 totals
for d in [sd(12, 123_456_789), sd(-12, -123_456_789), SD_MAX, SD_MIN, sd(0, -999_999), sd(0)]:
    for name in ["as_millis", "as_micros", "as_nanos"]:
        case("signed_duration_" + name, d)
# i128 constructors: around zero, past i64, at and past the seconds' i64 bounds
for unit, _, per in I128_UNITS:
    for x in [
        0,
        12_456,
        -12_456,
        per - 1,
        -(per + 1),
        1_208_925_819_614_629_174_706_176 // (NANOS_PER_SEC // per),
        I64_MAX * per + per - 1,
        I64_MAX * per + per,
        I64_MIN * per - (per - 1),
        I64_MIN * per - per,
        2**127 - 1,
        -(2**127) + 1,
    ]:
        case("signed_duration_try_from_" + unit + "_i128", x)
        case("signed_duration_from_" + unit + "_i128", x)

# f64: exact and rounded fractions, halves, the f64 bounds of i64 seconds
F64_DURATIONS = [sd(12, 123_456_789), sd(-12, -123_456_789), sd(0, 1), SD_MAX, SD_MIN, sd(2**53 + 1, 999_999_999)]
for d in F64_DURATIONS:
    case("signed_duration_as_secs_f64", d)
    case("signed_duration_as_millis_f64", d)
SECS_F64 = [
    0.0,
    -0.0,
    12.123456789,
    -12.123456789,
    1.5,
    -1.5,
    0.0000000005,
    -0.0000000005,
    0.0000000015,
    0.4999999999999999,
    0.9999999999999999,
    -0.9999999999999999,
    1.9999999999,
    1e-300,
    4503599627370495.5,
    -4503599627370495.5,
    4503599627370497.0,
    9007199254740993.0,
    9.223372036854775e18,
    float(2**63),
    -float(2**63),
    float(2**63) * (1 + 2**-52),
    -float(2**63) * (1 + 2**-52),
    1e300,
    -1e300,
]
for x in SECS_F64:
    case("signed_duration_try_from_secs_f64", x)
for x in [12.123456789, -0.5, float(2**63), 1e19]:
    case("signed_duration_from_secs_f64", x)
for d, f in [
    (sd(12, 123_456_789), 2.5),
    (sd(-12, -123_456_789), -0.1),
    (sd(1), 1e-10),
    (sd(1), 0.0),
    (sd(-1), 0.0),
    (SD_MAX, 2.0),
    (SD_MAX, 1e300),
    (sd(3, 333_333_333), 3.0),
]:
    case("signed_duration_mul_f64", d, f)
for d, f in [
    (sd(12, 123_456_789), 2.5),
    (sd(-12, -123_456_789), -0.1),
    (sd(1), 3.0),
    (sd(1), 0.0),
    (sd(0), 0.0),
    (SD_MAX, 0.5),
    (sd(1), 1e-300),
]:
    case("signed_duration_div_f64", d, f)
for a, b in [
    (sd(12, 600_000_000), sd(6, 300_000_000)),
    (sd(-1), sd(3)),
    (SD_MAX, sd(0, 1)),
    (SD_MIN, SD_MAX),
    (sd(0, 1), sd(-7, -1)),
]:
    case("signed_duration_div_duration_f64", a, b)


# --- the oracle (oracle.py) ---

SDT = "jiff::SignedDuration"

ORACLE = {
    "signed_duration_new": "sd_catch(|| " + SDT + "::new({a0}, {a1}))",
    "signed_duration_zero": SDT + "::ZERO",
    "signed_duration_min": SDT + "::MIN",
    "signed_duration_max": SDT + "::MAX",
    "signed_duration_try_from_hours": SDT + "::try_from_hours({a0})",
    "signed_duration_try_from_mins": SDT + "::try_from_mins({a0})",
    "signed_duration_abs": "sd_catch(|| {S0}.abs())",
    "signed_duration_checked_neg": "{S0}.checked_neg()",
}
for _name in ["from_secs", "from_millis", "from_micros", "from_nanos"]:
    ORACLE["signed_duration_" + _name] = SDT + "::" + _name + "({a0})"
for _name in UNARY:
    ORACLE.setdefault("signed_duration_" + _name, "{S0}." + _name + "()")
for _name in ["checked_add", "checked_sub"]:
    ORACLE["signed_duration_" + _name] = "{S0}." + _name + "({S1})"
for _name in ["saturating_add", "saturating_sub"]:
    ORACLE["signed_duration_" + _name] = "{S0}." + _name + "({S1})"
ORACLE["signed_duration_checked_mul"] = "{S0}.checked_mul({a1})"
ORACLE["signed_duration_checked_div"] = "{S0}.checked_div({a1})"
ORACLE["signed_duration_saturating_mul"] = "{S0}.saturating_mul({a1})"
for _name in ["as_millis", "as_micros", "as_nanos", "as_secs_f64", "as_millis_f64"]:
    ORACLE["signed_duration_" + _name] = "{S0}." + _name + "()"
for _unit, _, _ in I128_UNITS:
    ORACLE["signed_duration_try_from_" + _unit + "_i128"] = SDT + "::try_from_" + _unit + "_i128({a0}i128)"
    ORACLE["signed_duration_from_" + _unit + "_i128"] = "sd_catch(|| " + SDT + "::from_" + _unit + "_i128({a0}i128))"
ORACLE["signed_duration_try_from_secs_f64"] = SDT + "::try_from_secs_f64({a0}f64)"
ORACLE["signed_duration_from_secs_f64"] = "sd_expect(|| " + SDT + "::from_secs_f64({a0}f64))"
ORACLE["signed_duration_mul_f64"] = "sd_expect(|| {S0}.mul_f64({a1}f64))"
ORACLE["signed_duration_div_f64"] = "sd_expect(|| {S0}.div_f64({a1}f64))"
ORACLE["signed_duration_div_duration_f64"] = "{S0}.div_duration_f64({S1})"

ORACLE_ARGS = {
    SD: ("S", SDT + "::new({secs}, {nanos})"),
}

ORACLE_ENUM_ARGS = {}

# `sd_catch`: a panic as the `signed_duration_overflow` error (oracle.error_of); `sd_expect`: a panic of
# `from_secs_f64` (`mul_f64`, `div_f64`) as the error of `try_from_secs_f64` it unwrapped.
ORACLE_OUT = """
impl Out for jiff::SignedDuration {
    fn out(&self) -> String {
        format!("{{\\"secs\\":{},\\"nanos\\":{}}}", self.as_secs(), self.subsec_nanos())
    }
}

const SD_OVERFLOW: &str = "jiff-port: signed duration overflow";

fn sd_catch<T>(f: impl FnOnce() -> T + std::panic::UnwindSafe) -> Result<T, &'static str> {
    std::panic::set_hook(Box::new(|_| {}));
    let r = std::panic::catch_unwind(f).map_err(|_| SD_OVERFLOW);
    let _ = std::panic::take_hook();
    r
}

// jiff's `.expect("finite and in-bounds f64")` panics: the error it unwrapped, as its text.
fn sd_expect<T>(f: impl FnOnce() -> T + std::panic::UnwindSafe) -> Result<T, String> {
    std::panic::set_hook(Box::new(|_| {}));
    let r = std::panic::catch_unwind(f).map_err(|p| {
        let text = p.downcast_ref::<String>().unwrap();
        text.strip_prefix("finite and in-bounds f64: ").unwrap().to_string()
    });
    let _ = std::panic::take_hook();
    r
}
"""
