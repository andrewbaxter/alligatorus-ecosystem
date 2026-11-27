"""Signed durations (jiff signed_duration.rs).

jiff's `Option`-returning operations (`checked_*`, `try_from_*`) return an option (`OSD`); the operations jiff panics
in on overflow (`new`, `abs`, `from_<unit>_i128`) are fallible, failing with `signed_duration_overflow`; those
panicking on a bad float (`from_secs_f64`, `mul_f64`, `div_f64`) fail with the error of `try_from_secs_f64` they
unwrap. The i128 totals and constructors use int128.py's functions. jiff's f32 methods aren't ported (no f32 prim).

The statement helpers here (`signed_duration_add`, `balance`, `add_overflows`, ...) are shared with offset.py and
timestamp.py, which do signed duration arithmetic inside their own bodies (with their own errors); a sum is the call of
`signed_duration_checked_add` (or `signed_duration_add_unchecked` where it can't overflow)."""

from .spec import I64_MAX, I64_MIN, NANOSECONDS_PER_SECOND, Case, error, function, option, struct

SIGNED_DURATION = struct("signed_duration", ("secs", "i64"), ("nanos", "i32"))
OPTION_SIGNED_DURATION = option(SIGNED_DURATION)

# a signed duration operation overflowed where jiff panics (`new`, `abs`)
error("signed_duration_overflow")

SUBSEC_MAX = NANOSECONDS_PER_SECOND - 1


def add_overflows(context, left, right):
    """A bool: the i64 sum `left() + right()` (thunks, without effects) overflows (the bound is computed only on the
    side where it can't overflow itself)."""
    below = context.if_(
        context.less(right(), context.constant_i64(0)),
        context.less(left(), context.subtract(context.constant_i64(I64_MIN), right())),
        context.constant(False, "bool"),
    )
    return context.if_(
        context.greater(right(), context.constant_i64(0)),
        context.greater(left(), context.subtract(context.constant_i64(I64_MAX), right())),
        below,
    )


def is_negative(context, duration):
    """The signed duration `duration()` (a thunk) is negative."""
    return context.or_(
        context.less(context.get(duration(), "secs"), context.constant_i64(0)),
        context.less(context.get(duration(), "nanos"), context.constant_i32(0)),
    )


def is_positive(context, duration):
    return context.or_(
        context.greater(context.get(duration(), "secs"), context.constant_i64(0)),
        context.greater(context.get(duration(), "nanos"), context.constant_i32(0)),
    )


def balance(context, seconds_local, nanoseconds_local):
    """Statements giving the locals `seconds_local` (i64) and `nanoseconds_local` (i32,
    `|nanoseconds_local| < 10^9`) the same sign, moving one second toward
    zero (never overflows)."""
    seconds, nanoseconds = (lambda: context.use(seconds_local)), (lambda: context.use(nanoseconds_local))
    return context.sequence(
        context.if_(
            context.and_(
                context.less(seconds(), context.constant_i64(0)),
                context.greater(nanoseconds(), context.constant_i32(0)),
            ),
            context.sequence(
                context.set(seconds(), context.add(seconds(), context.constant_i64(1))),
                context.set(
                    nanoseconds(), context.subtract(nanoseconds(), context.constant_i32(NANOSECONDS_PER_SECOND))
                ),
            ),
        ),
        context.if_(
            context.and_(
                context.greater(seconds(), context.constant_i64(0)),
                context.less(nanoseconds(), context.constant_i32(0)),
            ),
            context.sequence(
                context.set(seconds(), context.subtract(seconds(), context.constant_i64(1))),
                context.set(nanoseconds(), context.add(nanoseconds(), context.constant_i32(NANOSECONDS_PER_SECOND))),
            ),
        ),
    )


def signed_duration_value(context, secs, nanos):
    return context.new(SIGNED_DURATION, secs=secs, nanos=nanos)


def signed_duration_minimum(context):
    return signed_duration_value(context, context.constant_i64(I64_MIN), context.constant_i32(-SUBSEC_MAX))


def signed_duration_maximum(context):
    return signed_duration_value(context, context.constant_i64(I64_MAX), context.constant_i32(SUBSEC_MAX))


def signed_duration_negate(context, duration):
    """The negation of the signed duration `duration()` whose seconds aren't `i64::MIN`."""
    return signed_duration_value(
        context, context.negate(context.get(duration(), "secs")), context.negate(context.get(duration(), "nanos"))
    )


def seconds_is_min(context, duration):
    return context.equal(context.get(duration(), "secs"), context.constant_i64(I64_MIN))


def signed_duration_add(context, left, right, overflow, done):
    """Statements adding the signed durations `left()`, `right()` (thunks) into the local `__sum`
    (`signed_duration_sum`), then `done()`: the call of `signed_duration_checked_add`, `overflow()` (a statement leaving
    the body) when it overflows, or (`overflow` None: the sum can't overflow) of `signed_duration_add_unchecked`."""
    if overflow is None:
        return context.sequence(
            context.let("__sum", context.call("signed_duration_add_unchecked", left(), right())), done()
        )
    return context.match(
        context.call("signed_duration_checked_add", left(), right()), [("some", done()), ("none", overflow())], "__sum"
    )


def _sum_statements(context, left, right, overflow, done):
    """Statements adding the signed durations `left()`, `right()` (jiff's `checked_add`) into the locals
    `__sum_seconds`, `__sum_nanoseconds` (`_sum_value`), then `done()`. On overflow, `overflow()` (a statement leaving
    the body); `overflow` None: the sum can't overflow."""
    seconds, nanoseconds = (lambda: context.use("__sum_seconds")), (lambda: context.use("__sum_nanoseconds"))
    left_seconds, right_seconds = (lambda: context.get(left(), "secs")), (lambda: context.get(right(), "secs"))
    checks = [] if overflow is None else [context.if_(add_overflows(context, left_seconds, right_seconds), overflow())]
    carry_up = (
        [] if overflow is None else [context.if_(context.equal(seconds(), context.constant_i64(I64_MAX)), overflow())]
    )
    carry_down = (
        [] if overflow is None else [context.if_(context.equal(seconds(), context.constant_i64(I64_MIN)), overflow())]
    )
    return context.sequence(
        *checks,
        context.let("__sum_seconds", context.add(left_seconds(), right_seconds())),
        context.let("__sum_nanoseconds", context.add(context.get(left(), "nanos"), context.get(right(), "nanos"))),
        context.if_(
            context.not_equal(nanoseconds(), context.constant_i32(0)),
            context.sequence(
                context.if_(
                    context.greater_or_equal(nanoseconds(), context.constant_i32(NANOSECONDS_PER_SECOND)),
                    context.sequence(
                        context.set(
                            nanoseconds(), context.subtract(nanoseconds(), context.constant_i32(NANOSECONDS_PER_SECOND))
                        ),
                        *carry_up,
                        context.set(seconds(), context.add(seconds(), context.constant_i64(1))),
                    ),
                    context.if_(
                        context.less_or_equal(nanoseconds(), context.constant_i32(-NANOSECONDS_PER_SECOND)),
                        context.sequence(
                            context.set(
                                nanoseconds(), context.add(nanoseconds(), context.constant_i32(NANOSECONDS_PER_SECOND))
                            ),
                            *carry_down,
                            context.set(seconds(), context.subtract(seconds(), context.constant_i64(1))),
                        ),
                    ),
                ),
                balance(context, "__sum_seconds", "__sum_nanoseconds"),
            ),
        ),
        done(),
    )


def signed_duration_sum(context):
    """The sum `signed_duration_add` made."""
    return context.use("__sum")


def _sum_value(context):
    return signed_duration_value(context, context.use("__sum_seconds"), context.use("__sum_nanoseconds"))


def _overflow(context):
    return context.fail("signed_duration_overflow")


def _none(context):
    """Returns `None` (an option-returning operation overflowed)."""
    return context.return_(context.none(OPTION_SIGNED_DURATION))


def _some(context, value):
    return context.return_(context.some(OPTION_SIGNED_DURATION, value))


def _duration_parameter(context, name="duration"):
    return lambda: context.parameter(name)


# --- construction ---


@function("signed_duration_new", [("secs", "i64"), ("nanos", "i32")], SIGNED_DURATION, fallible=True)
def signed_duration_new(context):
    seconds, nanoseconds = (lambda: context.use("seconds")), (lambda: context.use("nanoseconds"))
    return context.sequence(
        context.let("seconds", context.parameter("secs")),
        context.let("nanoseconds", context.parameter("nanos")),
        context.if_(
            context.not_(
                context.and_(
                    context.greater(nanoseconds(), context.constant_i32(-NANOSECONDS_PER_SECOND)),
                    context.less(nanoseconds(), context.constant_i32(NANOSECONDS_PER_SECOND)),
                )
            ),
            context.sequence(
                context.let(
                    "addsecs",
                    context.wrap(context.divide(nanoseconds(), context.constant_i32(NANOSECONDS_PER_SECOND)), "i64"),
                ),
                context.if_(add_overflows(context, seconds, lambda: context.use("addsecs")), _overflow(context)),
                context.set(seconds(), context.add(seconds(), context.use("addsecs"))),
                context.set(
                    nanoseconds(), context.remainder(nanoseconds(), context.constant_i32(NANOSECONDS_PER_SECOND))
                ),
            ),
        ),
        balance(context, "seconds", "nanoseconds"),
        context.return_(signed_duration_value(context, seconds(), nanoseconds())),
    )


@function("signed_duration_zero", [], SIGNED_DURATION)
def signed_duration_zero(context):
    return context.return_(signed_duration_value(context, context.constant_i64(0), context.constant_i32(0)))


@function("signed_duration_min", [], SIGNED_DURATION)
def signed_duration_min(context):
    return context.return_(signed_duration_minimum(context))


@function("signed_duration_max", [], SIGNED_DURATION)
def signed_duration_max(context):
    return context.return_(signed_duration_maximum(context))


@function("signed_duration_from_secs", [("secs", "i64")], SIGNED_DURATION)
def signed_duration_from_secs(context):
    return context.return_(signed_duration_value(context, context.parameter("secs"), context.constant_i32(0)))


def _from_units(context, name, per_sec, nanos_per):
    """`SignedDuration::from_<unit>` for the i64 parameter `name` of a unit `per_sec` to the second."""
    return context.return_(
        signed_duration_value(
            context,
            context.divide(context.parameter(name), context.constant_i64(per_sec)),
            context.multiply(
                context.wrap(context.remainder(context.parameter(name), context.constant_i64(per_sec)), "i32"),
                context.constant_i32(nanos_per),
            ),
        )
    )


@function("signed_duration_from_millis", [("millis", "i64")], SIGNED_DURATION)
def signed_duration_from_millis(context):
    return _from_units(context, "millis", 1000, 1_000_000)


@function("signed_duration_from_micros", [("micros", "i64")], SIGNED_DURATION)
def signed_duration_from_micros(context):
    return _from_units(context, "micros", 1_000_000, 1000)


@function("signed_duration_from_nanos", [("nanos", "i64")], SIGNED_DURATION)
def signed_duration_from_nanos(context):
    return _from_units(context, "nanos", NANOSECONDS_PER_SECOND, 1)


def _try_from(context, name, per):
    """`SignedDuration::try_from_<unit>` for the i64 parameter `name` of `per` seconds."""
    low, high = -((-I64_MIN) // per), I64_MAX // per

    def value():
        return context.parameter(name)

    return context.sequence(
        context.if_(
            context.or_(
                context.less(value(), context.constant_i64(low)), context.greater(value(), context.constant_i64(high))
            ),
            _none(context),
        ),
        _some(
            context,
            signed_duration_value(
                context, context.multiply(value(), context.constant_i64(per)), context.constant_i32(0)
            ),
        ),
    )


@function("signed_duration_try_from_hours", [("hours", "i64")], OPTION_SIGNED_DURATION)
def signed_duration_try_from_hours(context):
    return _try_from(context, "hours", 3600)


@function("signed_duration_try_from_mins", [("mins", "i64")], OPTION_SIGNED_DURATION)
def signed_duration_try_from_mins(context):
    return _try_from(context, "mins", 60)


# --- accessors ---


@function("signed_duration_is_zero", [("duration", SIGNED_DURATION)], "bool")
def signed_duration_is_zero(context):
    duration = _duration_parameter(context)
    return context.return_(
        context.and_(
            context.equal(context.get(duration(), "secs"), context.constant_i64(0)),
            context.equal(context.get(duration(), "nanos"), context.constant_i32(0)),
        )
    )


@function("signed_duration_is_positive", [("duration", SIGNED_DURATION)], "bool")
def signed_duration_is_positive(context):
    return context.return_(is_positive(context, _duration_parameter(context)))


@function("signed_duration_is_negative", [("duration", SIGNED_DURATION)], "bool")
def signed_duration_is_negative(context):
    return context.return_(is_negative(context, _duration_parameter(context)))


def signum_of(context, duration):
    """The i8 signum of `d()` (a thunk of a struct with the i64 field `secs` and the i32 field `nanos` of one
    sign)."""
    zero = context.and_(
        context.equal(context.get(duration(), "secs"), context.constant_i64(0)),
        context.equal(context.get(duration(), "nanos"), context.constant_i32(0)),
    )
    positive = context.or_(
        context.greater(context.get(duration(), "secs"), context.constant_i64(0)),
        context.greater(context.get(duration(), "nanos"), context.constant_i32(0)),
    )
    return context.if_(
        zero, context.constant(0, "i8"), context.if_(positive, context.constant(1, "i8"), context.constant(-1, "i8"))
    )


@function("signed_duration_signum", [("duration", SIGNED_DURATION)], "i8")
def signed_duration_signum(context):
    return context.return_(signum_of(context, _duration_parameter(context)))


@function("signed_duration_as_secs", [("duration", SIGNED_DURATION)], "i64")
def signed_duration_as_secs(context):
    return context.return_(context.get(context.parameter("duration"), "secs"))


@function("signed_duration_as_mins", [("duration", SIGNED_DURATION)], "i64")
def signed_duration_as_mins(context):
    return context.return_(context.divide(context.get(context.parameter("duration"), "secs"), context.constant_i64(60)))


@function("signed_duration_as_hours", [("duration", SIGNED_DURATION)], "i64")
def signed_duration_as_hours(context):
    return context.return_(
        context.divide(context.get(context.parameter("duration"), "secs"), context.constant_i64(3600))
    )


@function("signed_duration_subsec_nanos", [("duration", SIGNED_DURATION)], "i32")
def signed_duration_subsec_nanos(context):
    return context.return_(context.get(context.parameter("duration"), "nanos"))


@function("signed_duration_subsec_micros", [("duration", SIGNED_DURATION)], "i32")
def signed_duration_subsec_micros(context):
    return context.return_(
        context.divide(context.get(context.parameter("duration"), "nanos"), context.constant_i32(1000))
    )


@function("signed_duration_subsec_millis", [("duration", SIGNED_DURATION)], "i32")
def signed_duration_subsec_millis(context):
    return context.return_(
        context.divide(context.get(context.parameter("duration"), "nanos"), context.constant_i32(1_000_000))
    )


# --- arithmetic ---


@function("signed_duration_checked_neg", [("duration", SIGNED_DURATION)], OPTION_SIGNED_DURATION)
def signed_duration_checked_neg(context):
    return context.sequence(
        context.if_(seconds_is_min(context, _duration_parameter(context)), _none(context)),
        _some(context, signed_duration_negate(context, _duration_parameter(context))),
    )


@function("signed_duration_abs", [("duration", SIGNED_DURATION)], SIGNED_DURATION, fallible=True)
def signed_duration_abs(context):
    duration = _duration_parameter(context)

    def abs_of(field, primitive):
        return context.if_(
            context.less(context.get(duration(), field), context.constant(0, primitive)),
            context.negate(context.get(duration(), field)),
            context.get(duration(), field),
        )

    return context.sequence(
        context.if_(seconds_is_min(context, duration), _overflow(context)),
        context.return_(signed_duration_value(context, abs_of("secs", "i64"), abs_of("nanos", "i32"))),
    )


def _left_right(context):
    return (lambda: context.parameter("lhs")), (lambda: context.parameter("rhs"))


@function("signed_duration_checked_add", [("lhs", SIGNED_DURATION), ("rhs", SIGNED_DURATION)], OPTION_SIGNED_DURATION)
def signed_duration_checked_add(context):
    left, right = _left_right(context)
    return _sum_statements(context, left, right, lambda: _none(context), lambda: _some(context, _sum_value(context)))


@function("signed_duration_add_unchecked", [("lhs", SIGNED_DURATION), ("rhs", SIGNED_DURATION)], SIGNED_DURATION)
def signed_duration_add_unchecked(context):
    """`lhs + rhs` where the caller knows the sum fits (jiff's `+`)."""
    left, right = _left_right(context)
    return _sum_statements(context, left, right, None, lambda: context.return_(_sum_value(context)))


def _saturated(context, negative):
    """Returns `MIN` when `negative` (a bool expression), else `MAX`."""
    return context.return_(context.if_(negative, signed_duration_minimum(context), signed_duration_maximum(context)))


@function(
    "signed_duration_saturating_add",
    [("lhs", SIGNED_DURATION), ("rhs", SIGNED_DURATION)],
    SIGNED_DURATION,
    calls=["signed_duration_checked_add"],
)
def signed_duration_saturating_add(context):
    left, right = _left_right(context)
    return signed_duration_add(
        context,
        left,
        right,
        lambda: _saturated(context, is_negative(context, right)),
        lambda: context.return_(signed_duration_sum(context)),
    )


@function(
    "signed_duration_checked_sub",
    [("lhs", SIGNED_DURATION), ("rhs", SIGNED_DURATION)],
    OPTION_SIGNED_DURATION,
    calls=["signed_duration_checked_add"],
)
def signed_duration_checked_sub(context):
    left, right = _left_right(context)
    return context.sequence(
        context.if_(seconds_is_min(context, right), _none(context)),
        context.return_(context.call("signed_duration_checked_add", left(), signed_duration_negate(context, right))),
    )


@function(
    "signed_duration_saturating_sub",
    [("lhs", SIGNED_DURATION), ("rhs", SIGNED_DURATION)],
    SIGNED_DURATION,
    calls=["signed_duration_checked_add"],
)
def signed_duration_saturating_sub(context):
    left, right = _left_right(context)

    def saturate():
        return _saturated(context, is_positive(context, right))

    return context.sequence(
        context.if_(seconds_is_min(context, right), saturate()),
        signed_duration_add(
            context,
            left,
            lambda: signed_duration_negate(context, right),
            saturate,
            lambda: context.return_(signed_duration_sum(context)),
        ),
    )


def _multiply(context, overflow, done):
    """`checked_mul` of the parameters `duration` and `rhs` (i32), `overflow()` leaving on overflow, `done(product)`
    with the product."""
    duration = _duration_parameter(context)
    factor, secs, added_seconds = (
        (lambda: context.use("factor")),
        (lambda: context.get(duration(), "secs")),
        (lambda: context.use("addsecs")),
    )

    def nanoseconds_per_second():
        return context.constant_i64(NANOSECONDS_PER_SECOND)

    return context.sequence(
        context.let("factor", context.wrap(context.parameter("rhs"), "i64")),
        context.let(
            "nanoseconds_product", context.multiply(context.wrap(context.get(duration(), "nanos"), "i64"), factor())
        ),
        context.let("addsecs", context.divide(context.use("nanoseconds_product"), nanoseconds_per_second())),
        context.let(
            "nanos",
            context.wrap(context.remainder(context.use("nanoseconds_product"), nanoseconds_per_second()), "i32"),
        ),
        context.if_(
            context.greater(factor(), context.constant_i64(0)),
            context.if_(
                context.or_(
                    context.greater(secs(), context.divide(context.constant_i64(I64_MAX), factor())),
                    context.less(secs(), context.divide(context.constant_i64(I64_MIN), factor())),
                ),
                overflow(),
            ),
        ),
        context.if_(
            context.equal(factor(), context.constant_i64(-1)),
            context.if_(context.equal(secs(), context.constant_i64(I64_MIN)), overflow()),
        ),
        context.if_(
            context.less(factor(), context.constant_i64(-1)),
            context.if_(
                context.or_(
                    context.less(secs(), context.divide(context.constant_i64(I64_MAX), factor())),
                    context.greater(secs(), context.divide(context.constant_i64(I64_MIN), factor())),
                ),
                overflow(),
            ),
        ),
        context.let("product", context.multiply(secs(), factor())),
        context.if_(add_overflows(context, lambda: context.use("product"), added_seconds), overflow()),
        done(
            signed_duration_value(context, context.add(context.use("product"), added_seconds()), context.use("nanos"))
        ),
    )


@function("signed_duration_checked_mul", [("duration", SIGNED_DURATION), ("rhs", "i32")], OPTION_SIGNED_DURATION)
def signed_duration_checked_mul(context):
    return _multiply(context, lambda: _none(context), lambda product: _some(context, product))


@function("signed_duration_saturating_mul", [("duration", SIGNED_DURATION), ("rhs", "i32")], SIGNED_DURATION)
def signed_duration_saturating_mul(context):
    def factor_negative():
        return context.less(context.parameter("rhs"), context.constant_i32(0))

    def negative():
        return context.if_(
            is_negative(context, _duration_parameter(context)), context.not_(factor_negative()), factor_negative()
        )

    return _multiply(context, lambda: _saturated(context, negative()), context.return_)


@function("signed_duration_checked_div", [("duration", SIGNED_DURATION), ("rhs", "i32")], OPTION_SIGNED_DURATION)
def signed_duration_checked_div(context):
    duration = _duration_parameter(context)

    def divisor():
        return context.use("divisor")

    return context.sequence(
        context.if_(context.equal(context.parameter("rhs"), context.constant_i32(0)), _none(context)),
        context.if_(
            context.and_(
                seconds_is_min(context, duration), context.equal(context.parameter("rhs"), context.constant_i32(-1))
            ),
            _none(context),
        ),
        context.let("divisor", context.wrap(context.parameter("rhs"), "i64")),
        context.let("secs", context.divide(context.get(duration(), "secs"), divisor())),
        context.let("addsecs", context.remainder(context.get(duration(), "secs"), divisor())),
        context.let("nanos", context.divide(context.get(duration(), "nanos"), context.parameter("rhs"))),
        context.let("addnanos", context.remainder(context.get(duration(), "nanos"), context.parameter("rhs"))),
        context.let(
            "leftover_nanos",
            context.add(
                context.multiply(context.use("addsecs"), context.constant_i64(NANOSECONDS_PER_SECOND)),
                context.wrap(context.use("addnanos"), "i64"),
            ),
        ),
        context.set(
            context.use("nanos"),
            context.add(
                context.use("nanos"), context.wrap(context.divide(context.use("leftover_nanos"), divisor()), "i32")
            ),
        ),
        _some(context, signed_duration_value(context, context.use("secs"), context.use("nanos"))),
    )


# --- i128 totals and constructors ---

I128_TOTALS = ["i128_from_i64", "i128_multiply", "i128_add"]


def i128_total(context, secs, subsecond, per_second):
    """`secs * per_second + subsecond` as an i128 (`secs()`, `subsecond()` thunks of i64 values): jiff's `as_<unit>`
    totals, which never overflow an i128."""

    def wide(value):
        return context.call("i128_from_i64", value)

    return context.call(
        "i128_add",
        context.call("i128_multiply", wide(secs()), wide(context.constant_i64(per_second))),
        wide(subsecond()),
    )


def subsec_units(context, nanos, per_second):
    """The subsecond nanoseconds `nanos` (an i32) in whole units of `1 / per_second` seconds, as an i64."""
    return context.wrap(context.divide(nanos, context.constant_i32(NANOSECONDS_PER_SECOND // per_second)), "i64")


def _as_total(context, per_second):
    duration = _duration_parameter(context)

    def subsecond():
        return subsec_units(context, context.get(duration(), "nanos"), per_second)

    return context.return_(i128_total(context, lambda: context.get(duration(), "secs"), subsecond, per_second))


@function("signed_duration_as_millis", [("duration", SIGNED_DURATION)], "i128", calls=I128_TOTALS)
def signed_duration_as_millis(context):
    return _as_total(context, 1000)


@function("signed_duration_as_micros", [("duration", SIGNED_DURATION)], "i128", calls=I128_TOTALS)
def signed_duration_as_micros(context):
    return _as_total(context, 1_000_000)


@function("signed_duration_as_nanos", [("duration", SIGNED_DURATION)], "i128", calls=I128_TOTALS)
def signed_duration_as_nanos(context):
    return _as_total(context, NANOSECONDS_PER_SECOND)


I128_SPLIT = ["i128_from_i64", "i128_divide", "i128_remainder", "i128_to_i64", "i128_as_i64"]


def i128_split(context, name, per_second, out_of_range, done):
    """Splits the i128 parameter `name` of a unit `per_second` to the second into whole seconds and the
    remainder: `out_of_range()` leaves when the seconds don't fit an i64, else `done(seconds, remainder)`
    (expressions: i64 seconds, i64 remainder, `|remainder| < per_second`)."""

    def per():
        return context.call("i128_from_i64", context.constant_i64(per_second))

    remainder = context.call("i128_as_i64", context.call("i128_remainder", context.parameter(name), per()))
    return context.match(
        context.call("i128_to_i64", context.call("i128_divide", context.parameter(name), per())),
        [
            (
                "some",
                context.sequence(
                    context.let("remainder", remainder), done(context.use("seconds"), context.use("remainder"))
                ),
            ),
            ("none", out_of_range()),
        ],
        bind="seconds",
    )


def _try_from_i128(context, name, per_second, out_of_range, done):
    """`SignedDuration::try_from_<unit>_i128` of the i128 parameter `name`: `done(value)` with the duration."""

    def nanos(remainder):
        return context.multiply(
            context.wrap(remainder, "i32"), context.constant_i32(NANOSECONDS_PER_SECOND // per_second)
        )

    return i128_split(
        context,
        name,
        per_second,
        out_of_range,
        lambda secs, remainder: done(signed_duration_value(context, secs, nanos(remainder))),
    )


# (unit, the parameter's name, the unit's count per second)
I128_UNITS = [("millis", "millis", 1000), ("micros", "micros", 1_000_000), ("nanos", "nanos", NANOSECONDS_PER_SECOND)]


def _i128_constructors(unit, name, per_second):
    @function("signed_duration_try_from_" + unit + "_i128", [(name, "i128")], OPTION_SIGNED_DURATION, calls=I128_SPLIT)
    def try_from(context):
        return _try_from_i128(context, name, per_second, lambda: _none(context), lambda value: _some(context, value))

    # jiff panics when the seconds overflow an i64
    @function(
        "signed_duration_from_" + unit + "_i128", [(name, "i128")], SIGNED_DURATION, fallible=True, calls=I128_SPLIT
    )
    def from_(context):
        return _try_from_i128(context, name, per_second, lambda: _overflow(context), context.return_)


for _unit, _name, _per_second in I128_UNITS:
    _i128_constructors(_unit, _name, _per_second)


# --- f64 conversions ---


def f64_constant(context, value):
    return context.constant(float(value), "f64")


def _f64_i64_bound(context):
    """`i64::MIN as f64` (-2^63, exact), built from an i64 constant."""
    return context.to_float(context.constant_i64(I64_MIN))


def _as_f64(context, duration, secs_scale, nanos_per):
    """`(secs as f64) * secs_scale + (nanos as f64) / nanos_per` of the signed duration `duration()` (no scaling of the
    seconds when `secs_scale` is None)."""
    secs = context.to_float(context.get(duration(), "secs"))
    if secs_scale is not None:
        secs = context.multiply(secs, f64_constant(context, secs_scale))
    return context.add(
        secs, context.divide(context.to_float(context.get(duration(), "nanos")), f64_constant(context, nanos_per))
    )


@function("signed_duration_as_secs_f64", [("duration", SIGNED_DURATION)], "f64")
def signed_duration_as_secs_f64(context):
    return context.return_(_as_f64(context, _duration_parameter(context), None, NANOSECONDS_PER_SECOND))


@function("signed_duration_as_millis_f64", [("duration", SIGNED_DURATION)], "f64")
def signed_duration_as_millis_f64(context):
    return context.return_(_as_f64(context, _duration_parameter(context), 1000, 1_000_000))


# a non-finite f64 converted to a signed duration
error("signed_duration_convert_non_finite")
# an f64 of seconds outside `i64::MIN as f64 ..= i64::MAX as f64`
error("signed_duration_float_out_of_range")


@function("signed_duration_try_from_secs_f64", [("secs", "f64")], SIGNED_DURATION, fallible=True)
def signed_duration_try_from_secs_f64(context):
    """jiff's `try_from_secs_f64`. Rust's `as i64` saturates: the one value in range that doesn't fit is
    `i64::MAX as f64` (2^63), which saturates to `i64::MAX`. `fract` is `secs - trunc(secs)`, with the truncation
    the converted seconds (exact: below 2^52 in magnitude a truncated double converts exactly, above it every double
    is an integer); `round` is half away from zero over the exact difference to the truncation. A rounded nanosecond
    of 10^9 needs a fraction, so seconds below 2^52 in magnitude: the carry into the seconds never overflows (jiff's
    `checked_add` there can't fail)."""
    seconds_float, seconds, nanoseconds = (
        (lambda: context.use("seconds_float")),
        (lambda: context.use("seconds")),
        (lambda: context.use("nanoseconds")),
    )
    nanoseconds_float, nanoseconds_truncated, fraction = (
        (lambda: context.use("nanoseconds_float")),
        (lambda: context.use("nanoseconds_truncated")),
        (lambda: context.use("fraction")),
    )
    return context.sequence(
        context.let("seconds_float", context.parameter("secs")),
        context.if_(
            context.not_(context.equal(context.subtract(seconds_float(), seconds_float()), f64_constant(context, 0))),
            context.fail("signed_duration_convert_non_finite"),
        ),
        context.if_(
            context.not_(
                context.and_(
                    context.less_or_equal(_f64_i64_bound(context), seconds_float()),
                    context.less_or_equal(seconds_float(), context.negate(_f64_i64_bound(context))),
                )
            ),
            context.fail("signed_duration_float_out_of_range"),
        ),
        context.let(
            "seconds",
            context.if_(
                context.greater_or_equal(seconds_float(), context.negate(_f64_i64_bound(context))),
                context.constant_i64(I64_MAX),
                context.truncate(seconds_float(), "i64"),
            ),
        ),
        context.let(
            "nanoseconds_float",
            context.multiply(
                context.subtract(seconds_float(), context.to_float(seconds())),
                f64_constant(context, NANOSECONDS_PER_SECOND),
            ),
        ),
        context.let("nanoseconds_truncated", context.truncate(nanoseconds_float(), "i64")),
        context.let("fraction", context.subtract(nanoseconds_float(), context.to_float(nanoseconds_truncated()))),
        context.if_(
            context.greater_or_equal(fraction(), f64_constant(context, 0.5)),
            context.set(nanoseconds_truncated(), context.add(nanoseconds_truncated(), context.constant_i64(1))),
        ),
        context.if_(
            context.less_or_equal(fraction(), f64_constant(context, -0.5)),
            context.set(nanoseconds_truncated(), context.subtract(nanoseconds_truncated(), context.constant_i64(1))),
        ),
        context.let("nanoseconds", context.wrap(nanoseconds_truncated(), "i32")),
        context.if_(
            context.equal(nanoseconds(), context.constant_i32(NANOSECONDS_PER_SECOND)),
            context.sequence(
                context.set(seconds(), context.add(seconds(), context.constant_i64(1))),
                context.set(nanoseconds(), context.constant_i32(0)),
            ),
        ),
        context.if_(
            context.equal(nanoseconds(), context.constant_i32(-NANOSECONDS_PER_SECOND)),
            context.sequence(
                context.set(seconds(), context.subtract(seconds(), context.constant_i64(1))),
                context.set(nanoseconds(), context.constant_i32(0)),
            ),
        ),
        context.return_(signed_duration_value(context, seconds(), nanoseconds())),
    )


# jiff panics where `try_from_secs_f64` fails: these fail with its error
FROM_F64 = "signed_duration_try_from_secs_f64"


@function("signed_duration_from_secs_f64", [("secs", "f64")], SIGNED_DURATION, fallible=True, calls=[FROM_F64])
def signed_duration_from_secs_f64(context):
    return context.return_(context.call(FROM_F64, context.parameter("secs")))


@function(
    "signed_duration_mul_f64",
    [("duration", SIGNED_DURATION), ("rhs", "f64")],
    SIGNED_DURATION,
    fallible=True,
    calls=[FROM_F64],
)
def signed_duration_mul_f64(context):
    return context.return_(
        context.call(
            FROM_F64,
            context.multiply(
                context.parameter("rhs"), _as_f64(context, _duration_parameter(context), None, NANOSECONDS_PER_SECOND)
            ),
        )
    )


@function(
    "signed_duration_div_f64",
    [("duration", SIGNED_DURATION), ("rhs", "f64")],
    SIGNED_DURATION,
    fallible=True,
    calls=[FROM_F64],
)
def signed_duration_div_f64(context):
    return context.return_(
        context.call(
            FROM_F64,
            context.divide(
                _as_f64(context, _duration_parameter(context), None, NANOSECONDS_PER_SECOND), context.parameter("rhs")
            ),
        )
    )


@function("signed_duration_div_duration_f64", [("lhs", SIGNED_DURATION), ("rhs", SIGNED_DURATION)], "f64")
def signed_duration_div_duration_f64(context):
    left, right = _left_right(context)
    return context.return_(
        context.divide(
            _as_f64(context, left, NANOSECONDS_PER_SECOND, 1), _as_f64(context, right, NANOSECONDS_PER_SECOND, 1)
        )
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function_name, *args):
    CASES.append(Case(function_name, list(args)))


def signed_duration_argument(secs, nanos=0):
    """A signed duration argument: one sign (the oracle builds it with `new`, which would rebalance it)."""
    assert secs == 0 or nanos == 0 or (secs < 0) == (nanos < 0), (secs, nanos)
    return {"secs": secs, "nanos": nanos}


SIGNED_DURATION_MIN = signed_duration_argument(I64_MIN, -SUBSEC_MAX)
SIGNED_DURATION_MAX = signed_duration_argument(I64_MAX, SUBSEC_MAX)

for arguments in [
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
    case("signed_duration_new", *arguments)
for name in ["signed_duration_zero", "signed_duration_min", "signed_duration_max"]:
    case(name)
for value in [-1, 1234567, -1001, I64_MAX, I64_MIN]:
    for name in ["from_secs", "from_millis", "from_micros", "from_nanos"]:
        case("signed_duration_" + name, value)
for hours in [-1, 1234567, I64_MAX // 3600, I64_MAX // 3600 + 1, -(2**63 // 3600), -(2**63 // 3600) - 1]:
    case("signed_duration_try_from_hours", hours)
for minutes in [-1, 1234567, I64_MAX // 60, I64_MAX // 60 + 1, -(2**63 // 60), -(2**63 // 60) - 1]:
    case("signed_duration_try_from_mins", minutes)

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
for names, case_durations in [
    (
        UNARY[0:4],
        [
            signed_duration_argument(0),
            signed_duration_argument(0, 1),
            signed_duration_argument(0, -1),
            signed_duration_argument(-3600),
        ],
    ),
    (
        UNARY[4:7],
        [signed_duration_argument(3599, 999_999_999), signed_duration_argument(-7261, -1_234_567), SIGNED_DURATION_MIN],
    ),
    (UNARY[7:10], [signed_duration_argument(7261, 1_234_567), signed_duration_argument(-1, -999_999)]),
    (
        UNARY[10:12],
        [
            signed_duration_argument(-1, -500_000_000),
            SIGNED_DURATION_MIN,
            signed_duration_argument(I64_MIN + 1, -5),
            SIGNED_DURATION_MAX,
        ],
    ),
]:
    for case_duration in case_durations:
        for name in names:
            case("signed_duration_" + name, case_duration)

PAIRS = [
    (signed_duration_argument(1, 500_000_000), signed_duration_argument(2, 600_000_000)),
    (signed_duration_argument(1, 500_000_000), signed_duration_argument(-2, -600_000_000)),
    (signed_duration_argument(-1, -500_000_000), signed_duration_argument(-2, -600_000_000)),
    (signed_duration_argument(5), signed_duration_argument(0, -1)),
    (signed_duration_argument(-5), signed_duration_argument(0, 1)),
    (SIGNED_DURATION_MAX, signed_duration_argument(0, 1)),
    (SIGNED_DURATION_MIN, signed_duration_argument(0, -1)),
    (SIGNED_DURATION_MIN, signed_duration_argument(0, 1)),
    (SIGNED_DURATION_MAX, SIGNED_DURATION_MIN),
    (signed_duration_argument(I64_MAX - 1, 500_000_000), signed_duration_argument(0, 500_000_000)),
    (signed_duration_argument(I64_MIN + 1, -500_000_000), signed_duration_argument(0, -500_000_000)),
    (signed_duration_argument(-1), signed_duration_argument(I64_MIN)),
]
for left, right in PAIRS:
    for name in ["checked_add", "saturating_add", "checked_sub", "saturating_sub"]:
        case("signed_duration_" + name, left, right)

MULTIPLY_DIVIDE = ["checked_mul", "saturating_mul", "checked_div"]
for case_duration in [
    signed_duration_argument(1, 500_000_000),
    signed_duration_argument(-1, -500_000_000),
    signed_duration_argument(10, 1),
    SIGNED_DURATION_MAX,
]:
    for factor in [0, -1, 3, -7, -(2**31)]:
        for name in MULTIPLY_DIVIDE:
            case("signed_duration_" + name, case_duration, factor)
for case_duration, factor in [
    (signed_duration_argument(I64_MAX // 2 + 1), 2),
    (signed_duration_argument(I64_MIN // 2), 2),
    (signed_duration_argument(I64_MIN // 2 - 1), 2),
    (signed_duration_argument(-(I64_MIN // 2)), -2),
    (signed_duration_argument(-(I64_MIN // 2) + 1), -2),
    (signed_duration_argument(I64_MIN), -1),
    (signed_duration_argument(I64_MAX // 3, 999_999_999), 3),
    (signed_duration_argument(4_294_967_296), 2**31 - 1),
]:
    for name in MULTIPLY_DIVIDE[:2]:
        case("signed_duration_" + name, case_duration, factor)
for case_duration, factor in [
    (signed_duration_argument(I64_MIN), -1),
    (signed_duration_argument(I64_MIN + 1), -1),
    (signed_duration_argument(-10, -1), 3),
    (signed_duration_argument(4_294_967_299), -(2**31)),
    (SIGNED_DURATION_MIN, 2),
]:
    case("signed_duration_checked_div", case_duration, factor)

# i128 totals
for case_duration in [
    signed_duration_argument(12, 123_456_789),
    signed_duration_argument(-12, -123_456_789),
    SIGNED_DURATION_MAX,
    SIGNED_DURATION_MIN,
    signed_duration_argument(0, -999_999),
    signed_duration_argument(0),
]:
    for name in ["as_millis", "as_micros", "as_nanos"]:
        case("signed_duration_" + name, case_duration)
# i128 constructors: around zero, past i64, at and past the seconds' i64 bounds
for unit, _, per in I128_UNITS:
    for value in [
        0,
        12_456,
        -12_456,
        per - 1,
        -(per + 1),
        1_208_925_819_614_629_174_706_176 // (NANOSECONDS_PER_SECOND // per),
        I64_MAX * per + per - 1,
        I64_MAX * per + per,
        I64_MIN * per - (per - 1),
        I64_MIN * per - per,
        2**127 - 1,
        -(2**127) + 1,
    ]:
        case("signed_duration_try_from_" + unit + "_i128", value)
        case("signed_duration_from_" + unit + "_i128", value)

# f64: exact and rounded fractions, halves, the f64 bounds of i64 seconds
F64_DURATIONS = [
    signed_duration_argument(12, 123_456_789),
    signed_duration_argument(-12, -123_456_789),
    signed_duration_argument(0, 1),
    SIGNED_DURATION_MAX,
    SIGNED_DURATION_MIN,
    signed_duration_argument(2**53 + 1, 999_999_999),
]
for case_duration in F64_DURATIONS:
    case("signed_duration_as_secs_f64", case_duration)
    case("signed_duration_as_millis_f64", case_duration)
SECONDS_F64 = [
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
for value in SECONDS_F64:
    case("signed_duration_try_from_secs_f64", value)
for value in [12.123456789, -0.5, float(2**63), 1e19]:
    case("signed_duration_from_secs_f64", value)
for case_duration, factor in [
    (signed_duration_argument(12, 123_456_789), 2.5),
    (signed_duration_argument(-12, -123_456_789), -0.1),
    (signed_duration_argument(1), 1e-10),
    (signed_duration_argument(1), 0.0),
    (signed_duration_argument(-1), 0.0),
    (SIGNED_DURATION_MAX, 2.0),
    (SIGNED_DURATION_MAX, 1e300),
    (signed_duration_argument(3, 333_333_333), 3.0),
]:
    case("signed_duration_mul_f64", case_duration, factor)
for case_duration, factor in [
    (signed_duration_argument(12, 123_456_789), 2.5),
    (signed_duration_argument(-12, -123_456_789), -0.1),
    (signed_duration_argument(1), 3.0),
    (signed_duration_argument(1), 0.0),
    (signed_duration_argument(0), 0.0),
    (SIGNED_DURATION_MAX, 0.5),
    (signed_duration_argument(1), 1e-300),
]:
    case("signed_duration_div_f64", case_duration, factor)
for left, right in [
    (signed_duration_argument(12, 600_000_000), signed_duration_argument(6, 300_000_000)),
    (signed_duration_argument(-1), signed_duration_argument(3)),
    (SIGNED_DURATION_MAX, signed_duration_argument(0, 1)),
    (SIGNED_DURATION_MIN, SIGNED_DURATION_MAX),
    (signed_duration_argument(0, 1), signed_duration_argument(-7, -1)),
]:
    case("signed_duration_div_duration_f64", left, right)


# --- the oracle (oracle.py) ---

RUST_SIGNED_DURATION = "jiff::SignedDuration"

ORACLE = {
    "signed_duration_new": "sd_catch(|| " + RUST_SIGNED_DURATION + "::new({a0}, {a1}))",
    "signed_duration_zero": RUST_SIGNED_DURATION + "::ZERO",
    "signed_duration_min": RUST_SIGNED_DURATION + "::MIN",
    "signed_duration_max": RUST_SIGNED_DURATION + "::MAX",
    "signed_duration_try_from_hours": RUST_SIGNED_DURATION + "::try_from_hours({a0})",
    "signed_duration_try_from_mins": RUST_SIGNED_DURATION + "::try_from_mins({a0})",
    "signed_duration_abs": "sd_catch(|| {S0}.abs())",
    "signed_duration_checked_neg": "{S0}.checked_neg()",
}
for _name in ["from_secs", "from_millis", "from_micros", "from_nanos"]:
    ORACLE["signed_duration_" + _name] = RUST_SIGNED_DURATION + "::" + _name + "({a0})"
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
    ORACLE["signed_duration_try_from_" + _unit + "_i128"] = (
        RUST_SIGNED_DURATION + "::try_from_" + _unit + "_i128({a0}i128)"
    )
    ORACLE["signed_duration_from_" + _unit + "_i128"] = (
        "sd_catch(|| " + RUST_SIGNED_DURATION + "::from_" + _unit + "_i128({a0}i128))"
    )
ORACLE["signed_duration_try_from_secs_f64"] = RUST_SIGNED_DURATION + "::try_from_secs_f64({a0}f64)"
ORACLE["signed_duration_from_secs_f64"] = "sd_expect(|| " + RUST_SIGNED_DURATION + "::from_secs_f64({a0}f64))"
ORACLE["signed_duration_mul_f64"] = "sd_expect(|| {S0}.mul_f64({a1}f64))"
ORACLE["signed_duration_div_f64"] = "sd_expect(|| {S0}.div_f64({a1}f64))"
ORACLE["signed_duration_div_duration_f64"] = "{S0}.div_duration_f64({S1})"

ORACLE_ARGS = {
    SIGNED_DURATION: ("S", RUST_SIGNED_DURATION + "::new({secs}, {nanos})"),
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
