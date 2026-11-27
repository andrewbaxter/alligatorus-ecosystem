"""Spans (jiff src/span.rs) without a relative date: what jiff computes from the span alone, or with
`SpanRelativeTo::days_are_24_hours()` (the `days_are_24_hours` parameters, a bool where jiff takes an optional
relative reference; the forms relative to a civil or zoned datetime are relative.py's and zoned_relative.py's).

- `span` is jiff's `Span` as jiff represents it: a sign (-1, 0, 1) and the magnitudes of its ten units (the sign is 0
  exactly when every magnitude is). jiff's unit set is the set of nonzero magnitudes, so it isn't stored.
- `span_try_<unit>` is `Span::try_<unit>` (with jiff's re-signing: a negative value makes the whole span negative);
  jiff's panicking `Span::<unit>` forms would be the same functions here (errors beat panics) and aren't repeated.
- Arithmetic, comparison, totals and rounding are jiff's invariant forms: units of days or weeks need
  `days_are_24_hours`, years and months a relative date (an error here, as in jiff without one).
- `span_round_builder` is `SpanRound` (largest, smallest, mode, increment, days_are_24_hours).
- `i128_to_f64` is Rust's `i128 as f64` (round to nearest, ties to even) over int128.py's functions: the value
  shifted right until it fits 62 bits, a shifted-out bit kept as a sticky low bit, then scaled back.

jiff panics where a signed duration added to a span overflows (`SignedDuration`'s `+`): that's
`signed_duration_overflow` here."""

import re

from . import duration as duration_area
from . import round as round_area
from .civil import builder_setter
from .spec import (
    DELTA_SECONDS_MAX,
    I64_MAX,
    I64_MIN,
    NANOSECONDS_PER_SECOND,
    SECONDS_PER_CIVIL_DAY,
    SECONDS_PER_CIVIL_WEEK,
    BOUND,
    Case,
    enum,
    error,
    function,
    option,
    struct,
)

UNIT = round_area.UNIT
RANK = round_area.RANK

# (field, prim, bound) of each unit, largest first (jiff's field order); a field is its unit's plural
FIELDS = [
    ("years", "i16", "span_years"),
    ("months", "i32", "span_months"),
    ("weeks", "i32", "span_weeks"),
    ("days", "i32", "span_days"),
    ("hours", "i32", "span_hours"),
    ("minutes", "i64", "span_minutes"),
    ("seconds", "i64", "delta_seconds"),
    ("milliseconds", "i64", "span_milliseconds"),
    ("microseconds", "i64", "span_microseconds"),
    ("nanoseconds", "i64", "span_nanoseconds"),
]
UNIT_OF = {field: unit for (field, _, _), unit in zip(FIELDS, reversed(round_area.UNITS))}
FIELD_OF = {unit: field for field, unit in UNIT_OF.items()}
PRIMITIVE_OF = {field: primitive for field, primitive, _ in FIELDS}
BOUND_OF = {field: bound for field, _, bound in FIELDS}

SPAN = struct("span", ("sign", "i8"), *[(field, primitive) for field, primitive, _ in FIELDS])

# the operation a relative-reference error comes from (jiff's context leading the error; `none` without one)
CONTEXTS = [
    "none",
    "convert_span_to_signed_duration",
    "option_smallest",
    "option_largest",
    "option_largest_in_span",
    "to_duration_days_are_24_hours",
]
SPAN_CONTEXT = enum("span_context", *CONTEXTS)
RELATIVE_ERROR = struct("span_relative_error", ("context", SPAN_CONTEXT), ("unit", UNIT))
UNIT_RANGE = struct("unit_range_error", ("smallest", UNIT), ("largest", UNIT))

# a unit of days or weeks without `days_are_24_hours`, or of months or years, without a relative reference
error("unit_requires_relative", RELATIVE_ERROR)
# a unit of months or years with `days_are_24_hours` (which only covers days and weeks)
error("unit_requires_relative_days_are_24_hours", RELATIVE_ERROR)
# a rounding's largest unit is smaller than its smallest
error("unit_largest_smaller_than_smallest", UNIT_RANGE)
# a rounded span doesn't fit its largest unit (the unit)
error("span_convert_nanoseconds", UNIT)

ROUND_BUILDER = struct(
    "span_round_builder",
    ("largest", option(UNIT)),
    *round_area.BUILDER_FIELDS,
    ("days_are_24_hours", "bool"),
)


def _span_field(context, param="span"):
    """The field reader of the span parameter `param`."""
    return lambda field: context.get(context.parameter(param), field)


def _local_field(context, local):
    return lambda field: context.get(context.use(local), field)


def _unit(context, unit):
    return context.enum(UNIT, unit)


def _rank_at_least(context, unit, least):
    """A bool: the unit `unit()` (a thunk) is `least` or larger."""
    return context.greater_or_equal(round_area.rank(context, unit()), context.constant(RANK[least], "i8"))


def _relative_checks(context, unit, error_context, days_are_24_hours=None):
    """Statements failing as jiff does without a relative date for the unit `unit()` (a thunk): with
    `days_are_24_hours` (`days_are_24_hours()`, a bool thunk; None: never given), months and years; without, days
    and up."""

    def payload():
        return context.new(RELATIVE_ERROR, context=context.enum(SPAN_CONTEXT, error_context), unit=unit())

    without = _rank_at_least(context, unit, "day")
    if days_are_24_hours is None:
        return context.if_(without, context.fail("unit_requires_relative", payload()))
    return context.sequence(
        context.if_(
            context.and_(days_are_24_hours(), _rank_at_least(context, unit, "month")),
            context.fail("unit_requires_relative_days_are_24_hours", payload()),
        ),
        context.if_(
            context.and_(context.not_(days_are_24_hours()), without), context.fail("unit_requires_relative", payload())
        ),
    )


def _days_are_24_hours(context):
    return lambda: context.parameter("days_are_24_hours")


# --- construction and units ---


@function("span_new", [], SPAN)
def span_new(context):
    return context.return_(
        context.new(
            SPAN,
            sign=context.constant(0, "i8"),
            **{field: context.constant(0, primitive) for field, primitive, _ in FIELDS},
        )
    )


def _try_function(field, primitive, bound):
    @function("span_try_" + field, [("span", SPAN), (field, "i64")], SPAN, fallible=True)
    def try_unit(context):
        """jiff's `Span::try_<unit>` and its re-signing (`Span::resign`)."""
        span_field = _span_field(context)
        value = lambda: context.use("value")  # noqa: E731
        others_zero = None
        for other, other_primitive, _ in FIELDS:
            if other != field:
                zero = context.equal(span_field(other), context.constant(0, other_primitive))
                others_zero = zero if others_zero is None else context.and_(others_zero, zero)
        sign = context.if_(
            context.less(value(), context.constant_i64(0)),
            context.constant(-1, "i8"),
            context.if_(
                context.and_(context.equal(value(), context.constant_i64(0)), others_zero),
                context.constant(0, "i8"),
                context.if_(
                    context.equal(span_field("sign"), context.constant(0, "i8")),
                    context.constant(1, "i8"),
                    span_field("sign"),
                ),
            ),
        )
        magnitude = context.wrap(
            context.if_(context.less(value(), context.constant_i64(0)), context.negate(value()), value()), primitive
        )
        fields = {other: (magnitude if other == field else span_field(other)) for other, _, _ in FIELDS}
        return context.sequence(
            context.let("value", context.parameter(field)),
            context.check("value", bound),
            context.return_(context.new(SPAN, sign=sign, **fields)),
        )

    @function("span_get_" + field, [("span", SPAN)], primitive)
    def get_unit(context):
        span_field = _span_field(context)
        return context.return_(context.multiply(context.wrap(span_field("sign"), primitive), span_field(field)))


for _field, _prim, _bound in FIELDS:
    _try_function(_field, _prim, _bound)


def _with_sign(context, sign):
    span_field = _span_field(context)
    return context.new(SPAN, sign=sign, **{field: span_field(field) for field, _, _ in FIELDS})


@function("span_abs", [("span", SPAN)], SPAN)
def span_abs(context):
    span_field = _span_field(context)
    return context.return_(
        _with_sign(
            context,
            context.if_(
                context.equal(span_field("sign"), context.constant(0, "i8")),
                context.constant(0, "i8"),
                context.constant(1, "i8"),
            ),
        )
    )


@function("span_negate", [("span", SPAN)], SPAN)
def span_negate(context):
    return context.return_(_with_sign(context, context.negate(_span_field(context)("sign"))))


@function("span_signum", [("span", SPAN)], "i8")
def span_signum(context):
    return context.return_(_span_field(context)("sign"))


@function("span_is_positive", [("span", SPAN)], "bool")
def span_is_positive(context):
    return context.return_(context.greater(_span_field(context)("sign"), context.constant(0, "i8")))


@function("span_is_negative", [("span", SPAN)], "bool")
def span_is_negative(context):
    return context.return_(context.less(_span_field(context)("sign"), context.constant(0, "i8")))


@function("span_is_zero", [("span", SPAN)], "bool")
def span_is_zero(context):
    return context.return_(context.equal(_span_field(context)("sign"), context.constant(0, "i8")))


@function("span_fieldwise_equal", [("span", SPAN), ("other", SPAN)], "bool")
def span_fieldwise_equal(context):
    """`SpanFieldwise`'s `==`: every field (the sign and each magnitude) equal."""
    span_field_left, span_field_right = _span_field(context), _span_field(context, "other")
    out = context.equal(span_field_left("sign"), span_field_right("sign"))
    for field, _, _ in FIELDS:
        out = context.and_(out, context.equal(span_field_left(field), span_field_right(field)))
    return context.return_(out)


@function("span_largest_unit", [("span", SPAN)], UNIT)
def span_largest_unit(context):
    """The largest unit with a nonzero magnitude (nanoseconds for a zero span)."""
    span_field = _span_field(context)
    out = _unit(context, "nanosecond")
    for field, primitive, _ in reversed(FIELDS[:-1]):
        out = context.if_(
            context.not_equal(span_field(field), context.constant(0, primitive)), _unit(context, UNIT_OF[field]), out
        )
    return context.return_(out)


@function("span_checked_mul", [("span", SPAN), ("rhs", "i64")], SPAN, fallible=True, calls=["span_new"])
def span_checked_mul(context):
    """jiff's `Span::checked_mul`: each nonzero magnitude times `|rhs|` within its bound (for units up to hours,
    `|rhs|` itself too), the sign times `rhs`'s."""
    span_field = _span_field(context)
    multiplier = lambda: context.use("multiplier")  # noqa: E731
    statements = [
        context.if_(
            context.equal(context.parameter("rhs"), context.constant_i64(0)), context.return_(context.call("span_new"))
        ),
        context.if_(
            context.equal(context.parameter("rhs"), context.constant_i64(1)), context.return_(context.parameter("span"))
        ),
        context.if_(
            context.equal(context.parameter("rhs"), context.constant_i64(I64_MIN)), context.fail_bounds("span_multiple")
        ),
        context.let(
            "multiplier",
            context.if_(
                context.less(context.parameter("rhs"), context.constant_i64(0)),
                context.negate(context.parameter("rhs")),
                context.parameter("rhs"),
            ),
        ),
    ]
    out = {}
    for field, primitive, bound in FIELDS:
        magnitude = lambda field=field: context.wrap(span_field(field), "i64")  # noqa: E731
        checks = []
        if primitive != "i64":
            checks.append(
                context.if_(
                    context.greater(multiplier(), context.constant_i64(BOUND[bound].max)), context.fail_bounds(bound)
                )
            )
        checks.append(
            context.if_(
                context.greater(magnitude(), context.divide(context.constant_i64(BOUND[bound].max), multiplier())),
                context.fail_bounds(bound),
            )
        )
        statements.append(
            context.if_(context.not_equal(span_field(field), context.constant(0, primitive)), context.sequence(*checks))
        )
        out[field] = context.wrap(context.multiply(magnitude(), multiplier()), primitive)
    rhs_sign = context.if_(
        context.less(context.parameter("rhs"), context.constant_i64(0)),
        context.constant(-1, "i8"),
        context.constant(1, "i8"),
    )
    statements.append(context.return_(context.new(SPAN, sign=context.multiply(span_field("sign"), rhs_sign), **out)))
    return context.sequence(*statements)


# --- signed durations ---


@function("span_to_invariant_duration", [("span", SPAN)], duration_area.SIGNED_DURATION)
def span_to_invariant_duration(context):
    """jiff's `Span::to_invariant_duration`: weeks and smaller units as a signed duration (years and months are
    ignored); a maximal span's seconds fit an i64."""
    span_field = _span_field(context)
    magnitude = lambda field: context.wrap(span_field(field), "i64")  # noqa: E731
    secs = context.add(
        context.add(
            context.add(
                context.multiply(magnitude("weeks"), context.constant_i64(SECONDS_PER_CIVIL_WEEK)),
                context.multiply(magnitude("days"), context.constant_i64(SECONDS_PER_CIVIL_DAY)),
            ),
            context.add(
                context.multiply(magnitude("hours"), context.constant_i64(3600)),
                context.multiply(magnitude("minutes"), context.constant_i64(60)),
            ),
        ),
        context.add(
            context.add(magnitude("seconds"), context.divide(magnitude("milliseconds"), context.constant_i64(1000))),
            context.add(
                context.divide(magnitude("microseconds"), context.constant_i64(10**6)),
                context.divide(magnitude("nanoseconds"), context.constant_i64(NANOSECONDS_PER_SECOND)),
            ),
        ),
    )
    nanos = context.add(
        context.add(
            context.multiply(
                context.remainder(magnitude("milliseconds"), context.constant_i64(1000)), context.constant_i64(10**6)
            ),
            context.multiply(
                context.remainder(magnitude("microseconds"), context.constant_i64(10**6)), context.constant_i64(1000)
            ),
        ),
        context.remainder(magnitude("nanoseconds"), context.constant_i64(NANOSECONDS_PER_SECOND)),
    )
    total_nanos, sign = (lambda: context.use("total_nanoseconds")), (lambda: context.use("sign"))
    return context.sequence(
        context.let("sign", context.wrap(span_field("sign"), "i64")),
        context.let("total_nanoseconds", nanos),
        context.let(
            "seconds", context.add(secs, context.divide(total_nanos(), context.constant_i64(NANOSECONDS_PER_SECOND)))
        ),
        context.return_(
            duration_area.signed_duration_value(
                context,
                context.multiply(context.use("seconds"), sign()),
                context.wrap(
                    context.multiply(
                        context.remainder(total_nanos(), context.constant_i64(NANOSECONDS_PER_SECOND)), sign()
                    ),
                    "i32",
                ),
            )
        ),
    )


def _fits(context, nanos, bound, done):
    """`done(value)` with the i128 `nanos()` (a thunk) as an i64, or the bound `bound`'s error when it doesn't fit."""
    return context.match(
        context.call("i128_to_i64", nanos()),
        [("some", done(context.use("__fitted"))), ("none", context.fail_bounds(bound))],
        "__fitted",
    )


@function(
    "span_from_invariant_duration",
    [("largest", UNIT), ("duration", duration_area.SIGNED_DURATION)],
    SPAN,
    fallible=True,
    calls=["unit_rank", "span_new"]
    + ["span_try_" + field for field, _, _ in FIELDS[2:]]
    + ["i128_from_i64", "i128_to_i64", "i128_add", "i128_multiply"],
)
def span_from_invariant_duration(context):
    """jiff's `Span::from_invariant_duration`: the duration split into the units up to `largest` (weeks only when
    `largest` is a week), each within its bound."""
    secs, nanos, span = (
        (lambda: context.use("seconds")),
        (lambda: context.use("nanoseconds")),
        (lambda: context.use("span")),
    )
    largest = lambda: context.parameter("largest")  # noqa: E731
    to_i128 = lambda value: context.call("i128_from_i64", value)  # noqa: E731

    def split(field, per):
        return context.sequence(
            context.set(
                span(), context.call("span_try_" + field, span(), context.divide(secs(), context.constant_i64(per)))
            ),
            context.set(secs(), context.remainder(secs(), context.constant_i64(per))),
        )

    def split_subsecond(field, per_second, nanos_per_unit):
        """Milliseconds or microseconds: `seconds * per_second + nanoseconds / nanos_per_unit` (an i128), then
        `nanoseconds % nanos_per_unit`."""
        total = lambda: context.call(  # noqa: E731
            "i128_add",
            context.call("i128_multiply", to_i128(secs()), to_i128(context.constant_i64(per_second))),
            to_i128(context.wrap(context.divide(nanos(), context.constant(nanos_per_unit, "i32")), "i64")),
        )
        return context.sequence(
            _fits(
                context,
                total,
                BOUND_OF[field],
                lambda value: context.set(span(), context.call("span_try_" + field, span(), value)),
            ),
            context.set(secs(), context.constant_i64(0)),
            context.set(nanos(), context.remainder(nanos(), context.constant(nanos_per_unit, "i32"))),
        )

    total_nanos = lambda: context.call(  # noqa: E731
        "i128_add",
        context.call("i128_multiply", to_i128(secs()), to_i128(context.constant_i64(NANOSECONDS_PER_SECOND))),
        to_i128(context.wrap(nanos(), "i64")),
    )
    at_least = lambda unit: _rank_at_least(context, largest, unit)  # noqa: E731
    return context.sequence(
        context.let("span", context.call("span_new")),
        context.let("seconds", context.get(context.parameter("duration"), "secs")),
        context.let("nanoseconds", context.get(context.parameter("duration"), "nanos")),
        context.if_(
            context.equal(round_area.rank(context, largest()), context.constant(RANK["week"], "i8")),
            split("weeks", SECONDS_PER_CIVIL_WEEK),
        ),
        context.if_(at_least("day"), split("days", SECONDS_PER_CIVIL_DAY)),
        context.if_(at_least("hour"), split("hours", 3600)),
        context.if_(at_least("minute"), split("minutes", 60)),
        context.if_(at_least("second"), split("seconds", 1)),
        context.if_(at_least("millisecond"), split_subsecond("milliseconds", 1000, 10**6)),
        context.if_(at_least("microsecond"), split_subsecond("microseconds", 10**6, 1000)),
        _fits(
            context,
            total_nanos,
            "span_nanoseconds",
            lambda value: context.set(span(), context.call("span_try_nanoseconds", span(), value)),
        ),
        context.return_(span()),
    )


@function(
    "span_try_from_signed_duration",
    [("duration", duration_area.SIGNED_DURATION)],
    SPAN,
    fallible=True,
    calls=["span_new"] + ["span_try_" + field for field in ["seconds", "milliseconds", "microseconds", "nanoseconds"]],
)
def span_try_from_signed_duration(context):
    """jiff's `TryFrom<SignedDuration> for Span`: seconds, then the subsecond milli-, micro- and nanoseconds."""
    nanos = lambda: context.wrap(context.get(context.parameter("duration"), "nanos"), "i64")  # noqa: E731
    span = lambda: context.use("span")  # noqa: E731
    return context.sequence(
        context.let(
            "span",
            context.call(
                "span_try_seconds", context.call("span_new"), context.get(context.parameter("duration"), "secs")
            ),
        ),
        context.set(
            span(), context.call("span_try_milliseconds", span(), context.divide(nanos(), context.constant_i64(10**6)))
        ),
        context.set(
            span(),
            context.call(
                "span_try_microseconds",
                span(),
                context.divide(context.remainder(nanos(), context.constant_i64(10**6)), context.constant_i64(1000)),
            ),
        ),
        context.set(
            span(), context.call("span_try_nanoseconds", span(), context.remainder(nanos(), context.constant_i64(1000)))
        ),
        context.return_(span()),
    )


@function(
    "span_to_signed_duration",
    [("span", SPAN)],
    duration_area.SIGNED_DURATION,
    fallible=True,
    calls=["span_largest_unit", "unit_rank", "span_to_invariant_duration"],
)
def span_to_signed_duration(context):
    """jiff's `TryFrom<Span> for SignedDuration`: units of days and up need a relative date."""
    return context.sequence(
        context.let("unit", context.call("span_largest_unit", context.parameter("span"))),
        _relative_checks(context, lambda: context.use("unit"), "convert_span_to_signed_duration"),
        context.return_(context.call("span_to_invariant_duration", context.parameter("span"))),
    )


@function(
    "span_to_duration_days_are_24_hours",
    [("span", SPAN)],
    duration_area.SIGNED_DURATION,
    fallible=True,
    calls=["span_largest_unit", "unit_rank", "span_to_invariant_duration"],
)
def span_to_duration_days_are_24_hours(context):
    """jiff's `Span::to_duration(SpanRelativeTo::days_are_24_hours())`."""
    unit = lambda: context.use("unit")  # noqa: E731
    payload = context.new(
        RELATIVE_ERROR, context=context.enum(SPAN_CONTEXT, "to_duration_days_are_24_hours"), unit=unit()
    )
    return context.sequence(
        context.let("unit", context.call("span_largest_unit", context.parameter("span"))),
        context.if_(
            _rank_at_least(context, unit, "month"), context.fail("unit_requires_relative_days_are_24_hours", payload)
        ),
        context.return_(context.call("span_to_invariant_duration", context.parameter("span"))),
    )


# --- arithmetic and comparison ---

DAYS_ARE_24_HOURS = ("days_are_24_hours", "bool")
INVARIANT_CALLS = ["span_largest_unit", "unit_rank", "span_to_invariant_duration"]


def _largest_of_both(context):
    left = lambda: context.call("span_largest_unit", context.parameter("span"))  # noqa: E731
    right = lambda: context.call("span_largest_unit", context.parameter("other"))  # noqa: E731
    return context.let("unit", round_area.unit_max(context, left, right))


@function(
    "span_checked_add",
    [("span", SPAN), ("other", SPAN), DAYS_ARE_24_HOURS],
    SPAN,
    fallible=True,
    calls=INVARIANT_CALLS + ["span_from_invariant_duration", "signed_duration_add_unchecked"],
)
def span_checked_add(context):
    """jiff's `Span::checked_add` of a span (no relative date: invariant units, up to the largest of both)."""
    left, right = (lambda: context.use("span_duration")), (lambda: context.use("other_duration"))
    return context.sequence(
        _largest_of_both(context),
        _relative_checks(context, lambda: context.use("unit"), "none", _days_are_24_hours(context)),
        context.let("span_duration", context.call("span_to_invariant_duration", context.parameter("span"))),
        context.let("other_duration", context.call("span_to_invariant_duration", context.parameter("other"))),
        duration_area.signed_duration_add(
            context,
            left,
            right,
            None,
            lambda: context.return_(
                context.call(
                    "span_from_invariant_duration", context.use("unit"), duration_area.signed_duration_sum(context)
                )
            ),
        ),
    )


@function(
    "span_checked_add_duration",
    [("span", SPAN), ("duration", duration_area.SIGNED_DURATION), DAYS_ARE_24_HOURS],
    SPAN,
    fallible=True,
    calls=INVARIANT_CALLS + ["span_from_invariant_duration", "signed_duration_checked_add"],
)
def span_checked_add_duration(context):
    """jiff's `Span::checked_add` of a signed duration (the sum's overflow is jiff's panic)."""
    return context.sequence(
        context.let("unit", context.call("span_largest_unit", context.parameter("span"))),
        _relative_checks(context, lambda: context.use("unit"), "none", _days_are_24_hours(context)),
        context.let("span_duration", context.call("span_to_invariant_duration", context.parameter("span"))),
        duration_area.signed_duration_add(
            context,
            lambda: context.use("span_duration"),
            lambda: context.parameter("duration"),
            lambda: context.fail("signed_duration_overflow"),
            lambda: context.return_(
                context.call(
                    "span_from_invariant_duration", context.use("unit"), duration_area.signed_duration_sum(context)
                )
            ),
        ),
    )


@function(
    "span_checked_sub",
    [("span", SPAN), ("other", SPAN), DAYS_ARE_24_HOURS],
    SPAN,
    fallible=True,
    calls=["span_negate", "span_checked_add"],
)
def span_checked_sub(context):
    negated = context.call("span_negate", context.parameter("other"))
    return context.return_(
        context.call("span_checked_add", context.parameter("span"), negated, context.parameter("days_are_24_hours"))
    )


@function(
    "span_checked_sub_duration",
    [("span", SPAN), ("duration", duration_area.SIGNED_DURATION), DAYS_ARE_24_HOURS],
    SPAN,
    fallible=True,
    calls=["span_checked_add_duration"],
)
def span_checked_sub_duration(context):
    """jiff negates the duration first: `SignedDuration::MIN`'s negation is an unsigned duration beyond a signed
    one's range."""
    duration = lambda: context.parameter("duration")  # noqa: E731
    negated = duration_area.signed_duration_negate(context, duration)
    return context.sequence(
        context.if_(duration_area.seconds_is_min(context, duration), context.fail("duration_range_unsigned")),
        context.return_(
            context.call(
                "span_checked_add_duration", context.parameter("span"), negated, context.parameter("days_are_24_hours")
            )
        ),
    )


@function(
    "span_compare", [("span", SPAN), ("other", SPAN), DAYS_ARE_24_HOURS], "i8", fallible=True, calls=INVARIANT_CALLS
)
def span_compare(context):
    """jiff's `Span::compare` (an `Ordering`: -1, 0, 1) of the invariant durations."""
    left, right = _local_field(context, "span_duration"), _local_field(context, "other_duration")
    return context.sequence(
        _largest_of_both(context),
        _relative_checks(context, lambda: context.use("unit"), "none", _days_are_24_hours(context)),
        context.let("span_duration", context.call("span_to_invariant_duration", context.parameter("span"))),
        context.let("other_duration", context.call("span_to_invariant_duration", context.parameter("other"))),
        context.if_(context.less(left("secs"), right("secs")), context.return_(context.constant(-1, "i8"))),
        context.if_(context.greater(left("secs"), right("secs")), context.return_(context.constant(1, "i8"))),
        context.if_(context.less(left("nanos"), right("nanos")), context.return_(context.constant(-1, "i8"))),
        context.if_(context.greater(left("nanos"), right("nanos")), context.return_(context.constant(1, "i8"))),
        context.return_(context.constant(0, "i8")),
    )


# --- totals ---

TWO_TO_62 = 2**62


@function(
    "i128_to_f64",
    [("value", "i128")],
    "f64",
    calls=["i128_from_i64", "i128_to_i64", "i128_less", "i128_negate", "i128_divide", "i128_remainder", "i128_equal"],
)
def i128_to_f64(context):
    """Rust's `value as f64`: the magnitude halved until it fits 62 bits (a nonzero bit shifted out sets the lowest
    bit: below the 53 kept, it only breaks ties), converted (rounding to nearest) and doubled back (exact)."""
    constant_i128 = lambda value: context.call("i128_from_i64", context.constant_i64(value))  # noqa: E731
    magnitude, scale, sticky = (
        (lambda: context.use("magnitude")),
        (lambda: context.use("scale")),
        (lambda: context.use("sticky")),
    )
    fitted = lambda: context.use("fitted")  # noqa: E731
    fits = context.match(
        context.call("i128_to_i64", magnitude()),
        [
            (
                "some",
                context.if_(
                    context.less(context.use("__magnitude_i64"), context.constant_i64(TWO_TO_62)),
                    context.yield_("fit", context.use("__magnitude_i64")),
                ),
            ),
            ("none", context.sequence()),
        ],
        bind="__magnitude_i64",
    )
    odd = context.not_(
        context.call("i128_equal", context.call("i128_remainder", magnitude(), constant_i128(2)), constant_i128(0))
    )
    return context.sequence(
        context.let("negative", context.call("i128_less", context.parameter("value"), constant_i128(0))),
        context.let(
            "magnitude",
            context.if_(
                context.use("negative"),
                context.call("i128_negate", context.parameter("value")),
                context.parameter("value"),
            ),
        ),
        context.let("scale", context.constant(1.0, "f64")),
        context.let("sticky", context.constant(False, "bool")),
        context.let(
            "fitted",
            context.block(
                "fit",
                context.loop(
                    "shift",
                    fits,
                    context.set(sticky(), context.or_(sticky(), odd)),
                    context.set(magnitude(), context.call("i128_divide", magnitude(), constant_i128(2))),
                    context.set(scale(), context.multiply(scale(), context.constant(2.0, "f64"))),
                ),
            ),
        ),
        context.if_(sticky(), context.set(fitted(), context.or_(fitted(), context.constant_i64(1)))),
        context.let("float_magnitude", context.multiply(context.to_float(fitted()), scale())),
        context.return_(
            context.if_(
                context.use("negative"), context.negate(context.use("float_magnitude")), context.use("float_magnitude")
            )
        ),
    )


@function(
    "span_total",
    [("span", SPAN), ("unit", UNIT), DAYS_ARE_24_HOURS],
    "f64",
    fallible=True,
    calls=INVARIANT_CALLS + ["unit_duration", "i128_to_f64", "i128_from_i64", "i128_add", "i128_multiply"],
)
def span_total(context):
    """jiff's `Span::total` (invariant): the span's nanoseconds over the unit's, as floats."""
    unit_duration = _local_field(context, "unit_duration")
    largest = lambda: context.call("span_largest_unit", context.parameter("span"))  # noqa: E731
    return context.sequence(
        context.let("maximum", round_area.unit_max(context, lambda: context.parameter("unit"), largest)),
        _relative_checks(context, lambda: context.use("maximum"), "none", _days_are_24_hours(context)),
        context.let("span_duration", context.call("span_to_invariant_duration", context.parameter("span"))),
        context.let("unit_duration", context.call("unit_duration", context.parameter("unit"))),
        context.let(
            "unit_nanoseconds",
            context.add(
                context.multiply(unit_duration("secs"), context.constant_i64(NANOSECONDS_PER_SECOND)),
                context.wrap(unit_duration("nanos"), "i64"),
            ),
        ),
        context.return_(
            context.divide(
                context.call(
                    "i128_to_f64", round_area.signed_duration_as_nanos(context, lambda: context.use("span_duration"))
                ),
                context.to_float(context.use("unit_nanoseconds")),
            )
        ),
    )


# --- rounding ---


@function("span_round_new", [], ROUND_BUILDER)
def span_round_new(context):
    return context.return_(
        round_area.builder_default(
            context,
            ROUND_BUILDER,
            largest=context.none(option(UNIT)),
            days_are_24_hours=context.constant(False, "bool"),
        )
    )


round_area.builder_setters("span_round", ROUND_BUILDER)
builder_setter(
    "span_round_largest",
    ROUND_BUILDER,
    [("unit", UNIT)],
    {"largest": lambda context: context.some(option(UNIT), context.parameter("unit"))},
)
builder_setter(
    "span_round_days_are_24_hours",
    ROUND_BUILDER,
    [],
    {"days_are_24_hours": lambda context: context.constant(True, "bool")},
)


@function(
    "span_round",
    [("span", SPAN), ("options", ROUND_BUILDER)],
    SPAN,
    fallible=True,
    calls=INVARIANT_CALLS + ["round_increment_for_span", "round_increment_round", "span_from_invariant_duration"],
)
def span_round(context):
    """jiff's `SpanRound::round` (invariant: `round_span_invariant`)."""
    options = lambda field: context.get(context.parameter("options"), field)  # noqa: E731
    existing, largest, maximum = (
        (lambda: context.use("existing")),
        (lambda: context.use("largest")),
        (lambda: context.use("maximum")),
    )
    days_are_24_hours = lambda: options("days_are_24_hours")  # noqa: E731
    default = round_area.unit_max(context, lambda: options("smallest"), existing)
    without_days_are_24_hours = [
        _relative_checks(context, lambda: options("smallest"), "option_smallest"),
        context.match(
            options("largest"),
            [
                ("some", _relative_checks(context, lambda: context.use("__largest"), "option_largest")),
                ("none", context.sequence()),
            ],
            bind="__largest",
        ),
        _relative_checks(context, existing, "option_largest_in_span"),
    ]
    days_are_24_hours_payload = context.new(RELATIVE_ERROR, context=context.enum(SPAN_CONTEXT, "none"), unit=maximum())
    converted = context.call_result("span_from_invariant_duration", largest(), context.use("rounded"))
    return context.sequence(
        context.let("existing", context.call("span_largest_unit", context.parameter("span"))),
        context.let(
            "largest",
            context.match(
                options("largest"),
                [("some", context.use("__given_largest")), ("none", default)],
                bind="__given_largest",
            ),
        ),
        context.let("maximum", round_area.unit_max(context, existing, largest)),
        context.let(
            "validated_increment", context.call("round_increment_for_span", options("smallest"), options("increment"))
        ),
        context.if_(
            context.less(round_area.rank(context, largest()), round_area.rank(context, options("smallest"))),
            context.fail(
                "unit_largest_smaller_than_smallest",
                context.new(UNIT_RANGE, smallest=options("smallest"), largest=largest()),
            ),
        ),
        context.if_(
            context.and_(days_are_24_hours(), _rank_at_least(context, maximum, "month")),
            context.fail("unit_requires_relative_days_are_24_hours", days_are_24_hours_payload),
        ),
        context.if_(context.not_(days_are_24_hours()), context.sequence(*without_days_are_24_hours)),
        context.let("span_duration", context.call("span_to_invariant_duration", context.parameter("span"))),
        context.let(
            "rounded",
            context.call(
                "round_increment_round",
                context.use("validated_increment"),
                options("mode"),
                context.use("span_duration"),
            ),
        ),
        context.match(
            converted,
            [
                ("ok", context.return_(context.use("__converted"))),
                ("err", context.fail("span_convert_nanoseconds", largest())),
            ],
            bind="__converted",
        ),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *args):
    CASES.append(Case(function, list(args)))


def span(**units):
    """A span argument from signed units (all of one sign)."""
    assert set(units) <= set(PRIMITIVE_OF), units
    signs = {value > 0 for value in units.values() if value != 0}
    assert len(signs) <= 1, units
    sign = 0 if not signs else (1 if signs.pop() else -1)
    out = {"sign": sign}
    out.update({field: abs(units.get(field, 0)) for field, _, _ in FIELDS})
    return out


def _max(field):
    return BOUND[BOUND_OF[field]].max


ZERO = span()
SMALL = span(**{field: 1 for field in PRIMITIVE_OF})
SMALL_NEG = span(**{field: -1 for field in PRIMITIVE_OF})
TIME = span(hours=26, minutes=61, seconds=59, milliseconds=1500, microseconds=2_000_001, nanoseconds=999)
TIME_NEG = span(hours=-1, minutes=-30, seconds=-45, milliseconds=-250, nanoseconds=-5)
DAYS = span(weeks=3, days=10, hours=5)
DAYS_NEG = span(days=-1, nanoseconds=-1)
YEARS = span(years=2, months=3, days=4)
MONTHS_NEG = span(months=-1, hours=-12)
MAXIMAL = span(**{field: _max(field) for field in PRIMITIVE_OF if field not in ["years", "months"]})
MAXIMAL_NEG = span(**{field: -_max(field) for field in PRIMITIVE_OF if field not in ["years", "months"]})
SECONDS_MAX = span(seconds=DELTA_SECONDS_MAX)
NANOSECONDS_MAX = span(nanoseconds=I64_MAX)

case("span_new")
for _unit_field, _primitive, _bound_name in FIELDS:
    _bound_value = BOUND[_bound_name]
    for _span, _values in [
        (ZERO, [7, -7, _bound_value.max, _bound_value.max + 1, _bound_value.min - 1]),
        (TIME_NEG, [0, 7, _bound_value.min]),
    ]:
        for _value in _values:
            if _value <= I64_MAX and _value >= I64_MIN:
                case("span_try_" + _unit_field, _span, _value)
    # the only nonzero unit set to zero (the span becomes zero), and a positive value on a negative span
    case("span_try_" + _unit_field, span(**{_unit_field: 4}), 0)
    case("span_try_" + _unit_field, span(**{_unit_field: -4}), 0)
    case("span_try_" + _unit_field, span(**{_unit_field: -4}), 9)
    for _span in [SMALL_NEG, MAXIMAL]:
        case("span_get_" + _unit_field, _span)
for _name in ["abs", "negate", "signum", "is_positive", "is_negative", "is_zero", "largest_unit"]:
    for _span in [ZERO, SMALL, TIME, DAYS_NEG]:
        case("span_" + _name, _span)
for _span in [YEARS, MONTHS_NEG, DAYS, TIME_NEG, span(weeks=1), span(minutes=-1), span(nanoseconds=1)]:
    case("span_largest_unit", _span)
for _left, _right in [
    (ZERO, ZERO),
    (SMALL, SMALL),
    (SMALL, SMALL_NEG),
    (span(hours=1), span(minutes=60)),
    (span(hours=1), span(hours=1)),
    (span(days=-1), span(days=1)),
    (YEARS, span(years=2, months=3)),
]:
    case("span_fieldwise_equal", _left, _right)

MULTIPLY_SPANS = [
    ZERO,
    SMALL,
    SMALL_NEG,
    span(years=9999),
    SECONDS_MAX,
    NANOSECONDS_MAX,
]
MULTIPLY_FACTORS = [0, 1, -1, -3, 19999, I64_MIN]
for _span in MULTIPLY_SPANS:
    for _factor in MULTIPLY_FACTORS:
        case("span_checked_mul", _span, _factor)
for _span, _factor in [
    (span(years=1), -19998),
    (span(months=2), 119988),
    (span(months=2), 119989),
    (span(hours=3), _max("hours") // 3),
    (span(hours=3), _max("hours") // 3 + 1),
    (span(days=1), _max("days") + 1),
    (span(microseconds=-7), _max("microseconds") // 7),
    (span(microseconds=-7), _max("microseconds") // 7 + 1),
    (span(nanoseconds=1), I64_MAX),
    (span(nanoseconds=2), I64_MAX // 2 + 1),
]:
    case("span_checked_mul", _span, _factor)

SPANS_INVARIANT = [ZERO, SMALL, SMALL_NEG, TIME, TIME_NEG, DAYS, DAYS_NEG, YEARS, MAXIMAL, MAXIMAL_NEG]
for _span in SPANS_INVARIANT:
    case("span_to_invariant_duration", _span)
    case("span_to_signed_duration", _span)
    case("span_to_duration_days_are_24_hours", _span)
for _span in [
    MONTHS_NEG,
    NANOSECONDS_MAX,
    span(nanoseconds=-I64_MAX),
    span(seconds=-DELTA_SECONDS_MAX, nanoseconds=-1),
]:
    case("span_to_signed_duration", _span)
    case("span_to_duration_days_are_24_hours", _span)

SIGNED_DURATIONS = [
    duration_area.signed_duration_argument(0),
    duration_area.signed_duration_argument(1, 500_000_000),
    duration_area.signed_duration_argument(-1, -999_999_999),
    duration_area.signed_duration_argument(694861, 1_001_001),
    duration_area.signed_duration_argument(-694861, -1_001_001),
    duration_area.signed_duration_argument(DELTA_SECONDS_MAX),
    duration_area.signed_duration_argument(-DELTA_SECONDS_MAX - 1),
    duration_area.signed_duration_argument(9_223_372_036, 854_775_807),
    duration_area.signed_duration_argument(9_223_372_036, 854_775_808),
    duration_area.SIGNED_DURATION_MAX,
    duration_area.SIGNED_DURATION_MIN,
]
for _signed_duration in SIGNED_DURATIONS:
    case("span_try_from_signed_duration", _signed_duration)
for _unit_name in ["week", "day", "hour", "minute", "second", "millisecond", "microsecond", "nanosecond"]:
    for _signed_duration in [SIGNED_DURATIONS[2], SIGNED_DURATIONS[4], SIGNED_DURATIONS[6], SIGNED_DURATIONS[8]]:
        case("span_from_invariant_duration", _unit_name, _signed_duration)
for _unit_name, _signed_duration in [
    ("second", duration_area.signed_duration_argument(DELTA_SECONDS_MAX + 1)),
    ("minute", duration_area.signed_duration_argument(DELTA_SECONDS_MAX + 60)),
    ("millisecond", duration_area.signed_duration_argument(DELTA_SECONDS_MAX + 1)),
    ("millisecond", duration_area.signed_duration_argument(I64_MAX // 1000 + 1)),
    ("microsecond", duration_area.signed_duration_argument(-(I64_MAX // 10**6) - 1)),
    ("day", duration_area.signed_duration_argument(DELTA_SECONDS_MAX + SECONDS_PER_CIVIL_DAY)),
    ("week", duration_area.signed_duration_argument(-DELTA_SECONDS_MAX - 2 * SECONDS_PER_CIVIL_WEEK)),
]:
    case("span_from_invariant_duration", _unit_name, _signed_duration)

PAIRS = [
    (ZERO, ZERO),
    (SMALL, SMALL_NEG),
    (TIME, TIME_NEG),
    (DAYS, TIME),
    (DAYS_NEG, TIME),
    (span(hours=1), span(minutes=60)),
    (YEARS, TIME),
    (TIME, MONTHS_NEG),
    (SECONDS_MAX, span(seconds=1)),
    (MAXIMAL, MAXIMAL),
    (NANOSECONDS_MAX, span(nanoseconds=1)),
]
for _left, _right in PAIRS:
    for _days_24 in [False, True]:
        case("span_checked_add", _left, _right, _days_24)
        case("span_checked_sub", _left, _right, _days_24)
        case("span_compare", _left, _right, _days_24)
    if _right in [TIME_NEG, TIME, span(minutes=60)]:
        case("span_compare", _right, _left, True)
for _span, _signed_duration in [
    (ZERO, duration_area.signed_duration_argument(90061, 5)),
    (TIME, duration_area.signed_duration_argument(-1, -1)),
    (DAYS, duration_area.signed_duration_argument(3600)),
    (YEARS, duration_area.signed_duration_argument(1)),
    (span(seconds=1), duration_area.SIGNED_DURATION_MAX),
    (span(seconds=-1), duration_area.SIGNED_DURATION_MIN),
    (span(nanoseconds=1), duration_area.signed_duration_argument(9_223_372_036, 854_775_806)),
    (span(nanoseconds=2), duration_area.signed_duration_argument(9_223_372_036, 854_775_806)),
    (SECONDS_MAX, duration_area.signed_duration_argument(1)),
]:
    for _days_24 in [False, True]:
        case("span_checked_add_duration", _span, _signed_duration, _days_24)
        case("span_checked_sub_duration", _span, _signed_duration, _days_24)

for _value_i128 in [
    0,
    1,
    -1,
    2**53 + 1,
    2**53 + 3,
    -(2**62) - 1,
    2**63,
    2**64 + 2**11,
    2**64 + 2**11 + 1,
    2**64 + 3 * 2**11,
]:
    case("i128_to_f64", _value_i128)
for _value_i128 in [10**20 + 5 * 10**9, -(10**30) - 7, 2**94 - 1, 2**100 + 2**47, 2**100 + 2**47 + 1, -(2**126)]:
    case("i128_to_f64", _value_i128)

for _span in [TIME, DAYS, YEARS, MAXIMAL]:
    for _unit_name in ["nanosecond", "millisecond", "second", "minute", "hour", "day", "week", "month"]:
        case("span_total", _span, _unit_name, True)
    for _unit_name in ["second", "day"]:
        case("span_total", _span, _unit_name, False)


def builder(largest=None, smallest="nanosecond", mode="half_expand", increment=1, days_are_24_hours=False):
    return {
        "largest": {"none": None} if largest is None else {"some": largest},
        "smallest": smallest,
        "mode": mode,
        "increment": increment,
        "days_are_24_hours": days_are_24_hours,
    }


case("span_round_new")
for _rounding in [builder(), builder("day", "hour", "trunc", 3, True)]:
    case("span_round_smallest", _rounding, "minute")
    case("span_round_mode", _rounding, "half_even")
    case("span_round_increment", _rounding, 15)
    case("span_round_largest", _rounding, "week")
    case("span_round_days_are_24_hours", _rounding)

ROUNDINGS = [
    builder(),
    builder(smallest="second"),
    builder(smallest="minute", mode="half_even", increment=15),
    builder("hour", "minute", "trunc"),
    builder("second", "millisecond", "ceil", 250),
    builder(smallest="hour", mode="floor", days_are_24_hours=True),
    builder("week", "day", days_are_24_hours=True),
    builder("nanosecond"),
    builder("minute", "second", "expand", 30),
]
# applied once: the validation errors and the unit errors with and without days_are_24_hours
ROUNDINGS_ONCE = [
    builder(smallest="day"),
    builder("day"),
    builder("month", days_are_24_hours=True),
    builder(smallest="year", days_are_24_hours=True),
    builder("second", "minute"),
    builder(smallest="hour", increment=5),
    builder(smallest="minute", increment=0),
    builder(smallest="week", days_are_24_hours=True, increment=2),
    builder(smallest="hour", mode="half_floor", increment=12),
]
for _i, _span in enumerate([TIME, ZERO, TIME_NEG, NANOSECONDS_MAX]):
    for _rounding in ROUNDINGS + (ROUNDINGS_ONCE if _i == 0 else []):
        case("span_round", _span, _rounding)
for _span, _rounding in [
    (SECONDS_MAX, builder("second", "hour", "expand")),
    (SECONDS_MAX, builder(smallest="hour", mode="expand")),
    (span(seconds=-DELTA_SECONDS_MAX), builder("second", "day", "expand", days_are_24_hours=True)),
    (MAXIMAL, builder("nanosecond", "nanosecond", days_are_24_hours=True)),
    (MAXIMAL, builder("hour", "hour", "expand", days_are_24_hours=True)),
    (span(minutes=-59, seconds=-30), builder(smallest="hour", mode="half_even")),
    (span(minutes=90), builder(smallest="hour", mode="half_even")),
    (DAYS, builder("week", "day", days_are_24_hours=True)),
    (DAYS, builder(smallest="hour", mode="half_even", days_are_24_hours=True)),
    (DAYS, builder(smallest="hour")),
    (YEARS, builder(smallest="hour", days_are_24_hours=True)),
]:
    case("span_round", _span, _rounding)


# --- the oracle (oracle.py) ---

RUST_UNITS = round_area.RUST_UNITS


def _rust_span(span_value):
    return "sp({}, [{}])".format(span_value["sign"], ", ".join(str(span_value[field]) for field, _, _ in FIELDS))


def _rust_round(rounding):
    more = ""
    if "some" in rounding["largest"]:
        more += ".largest(jiff::Unit::{})".format(RUST_UNITS[rounding["largest"]["some"]])
    if rounding["days_are_24_hours"]:
        more += ".days_are_24_hours()"
    return round_area.rust_builder("jiff::SpanRound", rounding, more)


ORACLE = {
    "span_new": "jiff::Span::new()",
    "span_abs": "{SP0}.abs()",
    "span_negate": "{SP0}.negate()",
    "span_signum": "{SP0}.signum()",
    "span_is_positive": "{SP0}.is_positive()",
    "span_is_negative": "{SP0}.is_negative()",
    "span_is_zero": "{SP0}.is_zero()",
    "span_fieldwise_equal": "{SP0}.fieldwise() == {SP1}.fieldwise()",
    "span_largest_unit": "sp_largest({SP0})",
    "span_checked_mul": "{SP0}.checked_mul({a1})",
    "span_to_invariant_duration": "sp_inv({SP0})",
    "span_from_invariant_duration": "sp_from_inv(jiff::Unit::{U0}, {S1})",
    "span_try_from_signed_duration": "jiff::Span::try_from({S0})",
    "span_to_signed_duration": "jiff::SignedDuration::try_from({SP0})",
    "span_to_duration_days_are_24_hours": "{SP0}.to_duration(jiff::SpanRelativeTo::days_are_24_hours())",
    "span_checked_add": "flat(sd_catch(|| sp_add({SP0}, {SP1}, {a2}, false)))",
    "span_checked_sub": "flat(sd_catch(|| sp_add({SP0}, {SP1}, {a2}, true)))",
    "span_checked_add_duration": "flat(sd_catch(|| sp_add({SP0}, {S1}, {a2}, false)))",
    "span_checked_sub_duration": "flat(sd_catch(|| sp_add({SP0}, {S1}, {a2}, true)))",
    "span_compare": "sp_cmp({SP0}, {SP1}, {a2})",
    "i128_to_f64": "({a0}i128) as f64",
    "span_total": "sp_total({SP0}, jiff::Unit::{U1}, {a2})",
    "span_round_new": "jiff::SpanRound::new()",
    "span_round_smallest": "{SPR0}.smallest(jiff::Unit::{U1})",
    "span_round_mode": "{SPR0}.mode(jiff::RoundMode::{M1})",
    "span_round_increment": "{SPR0}.increment({a1})",
    "span_round_largest": "{SPR0}.largest(jiff::Unit::{U1})",
    "span_round_days_are_24_hours": "{SPR0}.days_are_24_hours()",
    "span_round": "{SP0}.round({SPR1})",
}
for _unit_field, _, _ in FIELDS:
    ORACLE["span_try_" + _unit_field] = "{SP0}.try_" + _unit_field + "({a1}i64)"
    ORACLE["span_get_" + _unit_field] = "{SP0}.get_" + _unit_field + "()"

ORACLE_ARGS = {
    SPAN: ("SP", _rust_span),
    ROUND_BUILDER: ("SPR", _rust_round),
}

ORACLE_ENUM_ARGS = {}

# `sp`: a span from its sign and magnitudes; `sp_largest`: its largest nonzero unit; `sp_inv`: its invariant
# duration (`to_duration` with 24-hour days, years and months dropped); `sp_from_inv`: `from_invariant_duration`
# through adding the duration less one unit to a one-unit span (jiff's invariant addition); `flat`: a panic
# (`sd_catch`) or an error as the error's text; `sp_add`, `sp_cmp`, `sp_total`: with `days_are_24_hours` or no
# relative reference.
ORACLE_OUT = """
fn sp(sign: i64, m: [i64; 10]) -> jiff::Span {
    let s = jiff::Span::new();
    let s = s.try_years(sign * m[0]).unwrap().try_months(sign * m[1]).unwrap();
    let s = s.try_weeks(sign * m[2]).unwrap().try_days(sign * m[3]).unwrap();
    let s = s.try_hours(sign * m[4]).unwrap().try_minutes(sign * m[5]).unwrap();
    let s = s.try_seconds(sign * m[6]).unwrap().try_milliseconds(sign * m[7]).unwrap();
    s.try_microseconds(sign * m[8]).unwrap().try_nanoseconds(sign * m[9]).unwrap()
}

impl Out for jiff::Span {
    fn out(&self) -> String {
        format!(
            "{{\\"sign\\":{},\\"years\\":{},\\"months\\":{},\\"weeks\\":{},\\"days\\":{},\\"hours\\":{},\\
             \\"minutes\\":{},\\"seconds\\":{},\\"milliseconds\\":{},\\"microseconds\\":{},\\"nanoseconds\\":{}}}",
            self.signum(), self.get_years().abs(), self.get_months().abs(), self.get_weeks().abs(),
            self.get_days().abs(), self.get_hours().abs(), self.get_minutes().abs(), self.get_seconds().abs(),
            self.get_milliseconds().abs(), self.get_microseconds().abs(), self.get_nanoseconds().abs()
        )
    }
}

impl Out for std::cmp::Ordering {
    fn out(&self) -> String {
        (*self as i8).to_string()
    }
}

impl Out for jiff::SpanRound<'_> {
    fn out(&self) -> String {
        let s = format!("{:?}", self);
        let largest = match dbg_some(dbg_field(&s, "largest")) {
            Some(u) => format!("{{\\"some\\":\\"{}\\"}}", snake(u)),
            None => "{\\"none\\":null}".to_string(),
        };
        format!(
            "{{\\"largest\\":{},\\"smallest\\":\\"{}\\",\\"mode\\":\\"{}\\",\\"increment\\":{},\\
             \\"days_are_24_hours\\":{}}}",
            largest, snake(dbg_field(&s, "smallest")), snake(dbg_field(&s, "mode")), dbg_field(&s, "increment"),
            dbg_field(&s, "relative") != "None"
        )
    }
}

fn sp_largest(s: jiff::Span) -> jiff::Unit {
    use jiff::Unit::*;
    let units = [
        (s.get_years() as i64, Year), (s.get_months() as i64, Month), (s.get_weeks() as i64, Week),
        (s.get_days() as i64, Day), (s.get_hours() as i64, Hour), (s.get_minutes(), Minute),
        (s.get_seconds(), Second), (s.get_milliseconds(), Millisecond), (s.get_microseconds(), Microsecond),
    ];
    units.iter().find(|(v, _)| *v != 0).map(|(_, u)| *u).unwrap_or(Nanosecond)
}

fn sp_inv(s: jiff::Span) -> jiff::SignedDuration {
    s.years(0).months(0).to_duration(jiff::SpanRelativeTo::days_are_24_hours()).unwrap()
}

fn sp_from_inv(u: jiff::Unit, d: jiff::SignedDuration) -> Result<jiff::Span, jiff::Error> {
    use jiff::Unit::*;
    let s = jiff::Span::new();
    let one = match u {
        Week => s.weeks(1), Day => s.days(1), Hour => s.hours(1), Minute => s.minutes(1), Second => s.seconds(1),
        Millisecond => s.milliseconds(1), Microsecond => s.microseconds(1), Nanosecond => s.nanoseconds(1),
        Year | Month => panic!("no invariant unit"),
    };
    let rest = d - unit_duration(u).unwrap();
    one.checked_add(jiff::SpanArithmetic::from(rest).days_are_24_hours())
}

fn flat<T>(r: Result<Result<T, jiff::Error>, &'static str>) -> Result<T, String> {
    match r {
        Ok(Ok(v)) => Ok(v),
        Ok(Err(e)) => Err(e.to_string()),
        Err(e) => Err(e.to_string()),
    }
}

fn sp_add<A: Into<jiff::SpanArithmetic<'static>>>(a: jiff::Span, b: A, d24: bool, sub: bool)
    -> Result<jiff::Span, jiff::Error> {
    let b: jiff::SpanArithmetic<'static> = b.into();
    let b = if d24 { b.days_are_24_hours() } else { b };
    if sub { a.checked_sub(b) } else { a.checked_add(b) }
}

fn sp_cmp(a: jiff::Span, b: jiff::Span, d24: bool) -> Result<std::cmp::Ordering, jiff::Error> {
    let b = jiff::SpanCompare::from(b);
    a.compare(if d24 { b.days_are_24_hours() } else { b })
}

fn sp_total(s: jiff::Span, u: jiff::Unit, d24: bool) -> Result<f64, jiff::Error> {
    let t = jiff::SpanTotal::from(u);
    s.total(if d24 { t.days_are_24_hours() } else { t })
}
"""

_RELATIVE_RE = re.compile(r"^(?:(.*): )?using unit '([a-z]+)' in (a )?span or configuration requires")
_CONTEXT_TEXT = {
    None: "none",
    "failed to convert span to duration without relative datetime (must use `jiff::Span::to_duration` instead)": (
        "convert_span_to_signed_duration"
    ),
    "error with `smallest` rounding option": "option_smallest",
    "error with `largest` rounding option": "option_largest",
    "error with largest unit in span to be rounded": "option_largest_in_span",
    "could not compute normalized relative span when all days are assumed to be 24 hours": (
        "to_duration_days_are_24_hours"
    ),
}


def oracle_error(text):
    """The `[variant, payload]` of a span error's text, or None (oracle.error_of)."""
    unit_of = {round_area.PLURAL[unit]: unit for unit in round_area.UNITS}
    unit_of.update({unit: unit for unit in round_area.UNITS})
    match_ = _RELATIVE_RE.match(text)
    if match_:
        variant = "unit_requires_relative" if match_.group(3) else "unit_requires_relative_days_are_24_hours"
        return [variant, {"context": _CONTEXT_TEXT[match_.group(1)], "unit": unit_of[match_.group(2)]}]
    match_ = re.match(r"largest unit \('([a-z]+)'\) cannot be smaller than smallest unit \('([a-z]+)'\)", text)
    if match_:
        return [
            "unit_largest_smaller_than_smallest",
            {"smallest": unit_of[match_.group(2)], "largest": unit_of[match_.group(1)]},
        ]
    match_ = re.match(r"failed to convert rounded nanoseconds to span for largest unit set to '([a-z]+)'", text)
    if match_:
        return ["span_convert_nanoseconds", unit_of[match_.group(1)]]
    return None
