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

from . import duration as d
from . import round as r
from .civil import builder_setter
from .spec import (
    DELTA_SECONDS_MAX,
    I64_MAX,
    I64_MIN,
    NANOS_PER_SEC,
    SECS_PER_CIVIL_DAY,
    SECS_PER_CIVIL_WEEK,
    BOUND,
    Case,
    enum,
    error,
    fn,
    option,
    struct,
)

UNIT = r.UNIT
RANK = r.RANK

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
UNIT_OF = {f: u for (f, _, _), u in zip(FIELDS, reversed(r.UNITS))}
FIELD_OF = {u: f for f, u in UNIT_OF.items()}
PRIM_OF = {f: p for f, p, _ in FIELDS}
BOUND_OF = {f: b for f, _, b in FIELDS}

SPAN = struct("span", ("sign", "i8"), *[(f, p) for f, p, _ in FIELDS])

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
    *r.BUILDER_FIELDS,
    ("days_are_24_hours", "bool"),
)


def _k(c, n):
    return c.k(n, "i64")


def _f(c, param="span"):
    """The field reader of the span parameter `param`."""
    return lambda field: c.get(c.p(param), field)


def _of(c, local):
    return lambda field: c.get(c.v(local), field)


def _unit(c, u):
    return c.enum(UNIT, u)


def _rank_at_least(c, unit, u):
    """A bool: the unit `unit()` (a thunk) is `u` or larger."""
    return c.ge(r.rank(c, unit()), c.k(RANK[u], "i8"))


def _relative_checks(c, unit, context, d24=None):
    """Statements failing as jiff does without a relative date for the unit `unit()` (a thunk): with
    `days_are_24_hours` (`d24()`, a bool thunk; None: never given), months and years; without, days and up."""
    payload = lambda: c.new(RELATIVE_ERROR, context=c.enum(SPAN_CONTEXT, context), unit=unit())  # noqa: E731
    without = _rank_at_least(c, unit, "day")
    if d24 is None:
        return c.if_(without, c.fail("unit_requires_relative", payload()))
    return c.seq(
        c.if_(
            c.and_(d24(), _rank_at_least(c, unit, "month")),
            c.fail("unit_requires_relative_days_are_24_hours", payload()),
        ),
        c.if_(c.and_(c.not_(d24()), without), c.fail("unit_requires_relative", payload())),
    )


def _d24(c):
    return lambda: c.p("days_are_24_hours")


# --- construction and units ---


@fn("span_new", [], SPAN)
def span_new(c):
    return c.ret(c.new(SPAN, sign=c.k(0, "i8"), **{f: c.k(0, p) for f, p, _ in FIELDS}))


def _try_fn(field, prim, bound):
    @fn("span_try_" + field, [("span", SPAN), (field, "i64")], SPAN, fallible=True)
    def try_unit(c):
        """jiff's `Span::try_<unit>` and its re-signing (`Span::resign`)."""
        s = _f(c)
        v = lambda: c.v("v")  # noqa: E731
        others_zero = None
        for g, gp, _ in FIELDS:
            if g != field:
                z = c.eq(s(g), c.k(0, gp))
                others_zero = z if others_zero is None else c.and_(others_zero, z)
        sign = c.if_(
            c.lt(v(), _k(c, 0)),
            c.k(-1, "i8"),
            c.if_(
                c.and_(c.eq(v(), _k(c, 0)), others_zero),
                c.k(0, "i8"),
                c.if_(c.eq(s("sign"), c.k(0, "i8")), c.k(1, "i8"), s("sign")),
            ),
        )
        mag = c.wrap(c.if_(c.lt(v(), _k(c, 0)), c.neg(v()), v()), prim)
        fields = {g: (mag if g == field else s(g)) for g, _, _ in FIELDS}
        return c.seq(c.let("v", c.p(field)), c.check("v", bound), c.ret(c.new(SPAN, sign=sign, **fields)))

    @fn("span_get_" + field, [("span", SPAN)], prim)
    def get_unit(c):
        s = _f(c)
        return c.ret(c.mul(c.wrap(s("sign"), prim), s(field)))


for _field, _prim, _bound in FIELDS:
    _try_fn(_field, _prim, _bound)


def _with_sign(c, sign):
    s = _f(c)
    return c.new(SPAN, sign=sign, **{f: s(f) for f, _, _ in FIELDS})


@fn("span_abs", [("span", SPAN)], SPAN)
def span_abs(c):
    s = _f(c)
    return c.ret(_with_sign(c, c.if_(c.eq(s("sign"), c.k(0, "i8")), c.k(0, "i8"), c.k(1, "i8"))))


@fn("span_negate", [("span", SPAN)], SPAN)
def span_negate(c):
    return c.ret(_with_sign(c, c.neg(_f(c)("sign"))))


@fn("span_signum", [("span", SPAN)], "i8")
def span_signum(c):
    return c.ret(_f(c)("sign"))


@fn("span_is_positive", [("span", SPAN)], "bool")
def span_is_positive(c):
    return c.ret(c.gt(_f(c)("sign"), c.k(0, "i8")))


@fn("span_is_negative", [("span", SPAN)], "bool")
def span_is_negative(c):
    return c.ret(c.lt(_f(c)("sign"), c.k(0, "i8")))


@fn("span_is_zero", [("span", SPAN)], "bool")
def span_is_zero(c):
    return c.ret(c.eq(_f(c)("sign"), c.k(0, "i8")))


@fn("span_fieldwise_eq", [("span", SPAN), ("other", SPAN)], "bool")
def span_fieldwise_eq(c):
    """`SpanFieldwise`'s `==`: every field (the sign and each magnitude) equal."""
    a, b = _f(c), _f(c, "other")
    out = c.eq(a("sign"), b("sign"))
    for f, _, _ in FIELDS:
        out = c.and_(out, c.eq(a(f), b(f)))
    return c.ret(out)


@fn("span_largest_unit", [("span", SPAN)], UNIT)
def span_largest_unit(c):
    """The largest unit with a nonzero magnitude (nanoseconds for a zero span)."""
    s = _f(c)
    out = _unit(c, "nanosecond")
    for f, p, _ in reversed(FIELDS[:-1]):
        out = c.if_(c.ne(s(f), c.k(0, p)), _unit(c, UNIT_OF[f]), out)
    return c.ret(out)


@fn("span_checked_mul", [("span", SPAN), ("rhs", "i64")], SPAN, fallible=True, calls=["span_new"])
def span_checked_mul(c):
    """jiff's `Span::checked_mul`: each nonzero magnitude times `|rhs|` within its bound (for units up to hours,
    `|rhs|` itself too), the sign times `rhs`'s."""
    s = _f(c)
    m = lambda: c.v("m")  # noqa: E731
    stmts = [
        c.if_(c.eq(c.p("rhs"), _k(c, 0)), c.ret(c.call("span_new"))),
        c.if_(c.eq(c.p("rhs"), _k(c, 1)), c.ret(c.p("span"))),
        c.if_(c.eq(c.p("rhs"), _k(c, I64_MIN)), c.fail_bounds("span_multiple")),
        c.let("m", c.if_(c.lt(c.p("rhs"), _k(c, 0)), c.neg(c.p("rhs")), c.p("rhs"))),
    ]
    out = {}
    for f, p, bound in FIELDS:
        mag = lambda f=f: c.wrap(s(f), "i64")  # noqa: E731
        checks = []
        if p != "i64":
            checks.append(c.if_(c.gt(m(), _k(c, BOUND[bound].max)), c.fail_bounds(bound)))
        checks.append(c.if_(c.gt(mag(), c.div(_k(c, BOUND[bound].max), m())), c.fail_bounds(bound)))
        stmts.append(c.if_(c.ne(s(f), c.k(0, p)), c.seq(*checks)))
        out[f] = c.wrap(c.mul(mag(), m()), p)
    rhs_sign = c.if_(c.lt(c.p("rhs"), _k(c, 0)), c.k(-1, "i8"), c.k(1, "i8"))
    stmts.append(c.ret(c.new(SPAN, sign=c.mul(s("sign"), rhs_sign), **out)))
    return c.seq(*stmts)


# --- signed durations ---


@fn("span_to_invariant_duration", [("span", SPAN)], d.SD)
def span_to_invariant_duration(c):
    """jiff's `Span::to_invariant_duration`: weeks and smaller units as a signed duration (years and months are
    ignored); a maximal span's seconds fit an i64."""
    s = _f(c)
    m = lambda f: c.wrap(s(f), "i64")  # noqa: E731
    secs = c.add(
        c.add(
            c.add(c.mul(m("weeks"), _k(c, SECS_PER_CIVIL_WEEK)), c.mul(m("days"), _k(c, SECS_PER_CIVIL_DAY))),
            c.add(c.mul(m("hours"), _k(c, 3600)), c.mul(m("minutes"), _k(c, 60))),
        ),
        c.add(
            c.add(m("seconds"), c.div(m("milliseconds"), _k(c, 1000))),
            c.add(c.div(m("microseconds"), _k(c, 10**6)), c.div(m("nanoseconds"), _k(c, NANOS_PER_SEC))),
        ),
    )
    nanos = c.add(
        c.add(
            c.mul(c.rem(m("milliseconds"), _k(c, 1000)), _k(c, 10**6)),
            c.mul(c.rem(m("microseconds"), _k(c, 10**6)), _k(c, 1000)),
        ),
        c.rem(m("nanoseconds"), _k(c, NANOS_PER_SEC)),
    )
    n, sg = (lambda: c.v("n")), (lambda: c.v("sg"))
    return c.seq(
        c.let("sg", c.wrap(s("sign"), "i64")),
        c.let("n", nanos),
        c.let("secs", c.add(secs, c.div(n(), _k(c, NANOS_PER_SEC)))),
        c.ret(d.sd_value(c, c.mul(c.v("secs"), sg()), c.wrap(c.mul(c.rem(n(), _k(c, NANOS_PER_SEC)), sg()), "i32"))),
    )


def _fits(c, nanos, bound, done):
    """`done(v)` with the i128 `nanos()` (a thunk) as an i64, or the bound `bound`'s error when it doesn't fit."""
    return c.match(
        c.call("i128_to_i64", nanos()), [("some", done(c.v("__fit"))), ("none", c.fail_bounds(bound))], "__fit"
    )


@fn(
    "span_from_invariant_duration",
    [("largest", UNIT), ("duration", d.SD)],
    SPAN,
    fallible=True,
    calls=["unit_rank", "span_new"]
    + ["span_try_" + f for f, _, _ in FIELDS[2:]]
    + ["i128_from_i64", "i128_to_i64", "i128_add", "i128_mul"],
)
def span_from_invariant_duration(c):
    """jiff's `Span::from_invariant_duration`: the duration split into the units up to `largest` (weeks only when
    `largest` is a week), each within its bound."""
    secs, nanos, span = (lambda: c.v("secs")), (lambda: c.v("nanos")), (lambda: c.v("span"))
    largest = lambda: c.p("largest")  # noqa: E731
    i = lambda x: c.call("i128_from_i64", x)  # noqa: E731

    def split(field, per):
        return c.seq(
            c.set(span(), c.call("span_try_" + field, span(), c.div(secs(), _k(c, per)))),
            c.set(secs(), c.rem(secs(), _k(c, per))),
        )

    def sub(field, per_sec, nanos_per):
        """Milliseconds or microseconds: `secs * per_sec + nanos / nanos_per` (an i128), then `nanos % nanos_per`."""
        total = lambda: c.call(  # noqa: E731
            "i128_add",
            c.call("i128_mul", i(secs()), i(_k(c, per_sec))),
            i(c.wrap(c.div(nanos(), c.k(nanos_per, "i32")), "i64")),
        )
        return c.seq(
            _fits(c, total, BOUND_OF[field], lambda v: c.set(span(), c.call("span_try_" + field, span(), v))),
            c.set(secs(), _k(c, 0)),
            c.set(nanos(), c.rem(nanos(), c.k(nanos_per, "i32"))),
        )

    nanos_total = lambda: c.call(  # noqa: E731
        "i128_add", c.call("i128_mul", i(secs()), i(_k(c, NANOS_PER_SEC))), i(c.wrap(nanos(), "i64"))
    )
    at_least = lambda u: _rank_at_least(c, largest, u)  # noqa: E731
    return c.seq(
        c.let("span", c.call("span_new")),
        c.let("secs", c.get(c.p("duration"), "secs")),
        c.let("nanos", c.get(c.p("duration"), "nanos")),
        c.if_(c.eq(r.rank(c, largest()), c.k(RANK["week"], "i8")), split("weeks", SECS_PER_CIVIL_WEEK)),
        c.if_(at_least("day"), split("days", SECS_PER_CIVIL_DAY)),
        c.if_(at_least("hour"), split("hours", 3600)),
        c.if_(at_least("minute"), split("minutes", 60)),
        c.if_(at_least("second"), split("seconds", 1)),
        c.if_(at_least("millisecond"), sub("milliseconds", 1000, 10**6)),
        c.if_(at_least("microsecond"), sub("microseconds", 10**6, 1000)),
        _fits(c, nanos_total, "span_nanoseconds", lambda v: c.set(span(), c.call("span_try_nanoseconds", span(), v))),
        c.ret(span()),
    )


@fn(
    "span_try_from_signed_duration",
    [("duration", d.SD)],
    SPAN,
    fallible=True,
    calls=["span_new"] + ["span_try_" + f for f in ["seconds", "milliseconds", "microseconds", "nanoseconds"]],
)
def span_try_from_signed_duration(c):
    """jiff's `TryFrom<SignedDuration> for Span`: seconds, then the subsecond milli-, micro- and nanoseconds."""
    n = lambda: c.wrap(c.get(c.p("duration"), "nanos"), "i64")  # noqa: E731
    sp = lambda: c.v("span")  # noqa: E731
    return c.seq(
        c.let("span", c.call("span_try_seconds", c.call("span_new"), c.get(c.p("duration"), "secs"))),
        c.set(sp(), c.call("span_try_milliseconds", sp(), c.div(n(), _k(c, 10**6)))),
        c.set(sp(), c.call("span_try_microseconds", sp(), c.div(c.rem(n(), _k(c, 10**6)), _k(c, 1000)))),
        c.set(sp(), c.call("span_try_nanoseconds", sp(), c.rem(n(), _k(c, 1000)))),
        c.ret(sp()),
    )


@fn(
    "span_to_signed_duration",
    [("span", SPAN)],
    d.SD,
    fallible=True,
    calls=["span_largest_unit", "unit_rank", "span_to_invariant_duration"],
)
def span_to_signed_duration(c):
    """jiff's `TryFrom<Span> for SignedDuration`: units of days and up need a relative date."""
    return c.seq(
        c.let("unit", c.call("span_largest_unit", c.p("span"))),
        _relative_checks(c, lambda: c.v("unit"), "convert_span_to_signed_duration"),
        c.ret(c.call("span_to_invariant_duration", c.p("span"))),
    )


@fn(
    "span_to_duration_days_are_24_hours",
    [("span", SPAN)],
    d.SD,
    fallible=True,
    calls=["span_largest_unit", "unit_rank", "span_to_invariant_duration"],
)
def span_to_duration_days_are_24_hours(c):
    """jiff's `Span::to_duration(SpanRelativeTo::days_are_24_hours())`."""
    unit = lambda: c.v("unit")  # noqa: E731
    payload = c.new(RELATIVE_ERROR, context=c.enum(SPAN_CONTEXT, "to_duration_days_are_24_hours"), unit=unit())
    return c.seq(
        c.let("unit", c.call("span_largest_unit", c.p("span"))),
        c.if_(_rank_at_least(c, unit, "month"), c.fail("unit_requires_relative_days_are_24_hours", payload)),
        c.ret(c.call("span_to_invariant_duration", c.p("span"))),
    )


# --- arithmetic and comparison ---

D24 = ("days_are_24_hours", "bool")
INVARIANT_CALLS = ["span_largest_unit", "unit_rank", "span_to_invariant_duration"]


def _largest_of_both(c):
    a = lambda: c.call("span_largest_unit", c.p("span"))  # noqa: E731
    b = lambda: c.call("span_largest_unit", c.p("other"))  # noqa: E731
    return c.let("unit", r.unit_max(c, a, b))


@fn(
    "span_checked_add",
    [("span", SPAN), ("other", SPAN), D24],
    SPAN,
    fallible=True,
    calls=INVARIANT_CALLS + ["span_from_invariant_duration"],
)
def span_checked_add(c):
    """jiff's `Span::checked_add` of a span (no relative date: invariant units, up to the largest of both)."""
    a, b = (lambda: c.v("a")), (lambda: c.v("b"))
    return c.seq(
        _largest_of_both(c),
        _relative_checks(c, lambda: c.v("unit"), "none", _d24(c)),
        c.let("a", c.call("span_to_invariant_duration", c.p("span"))),
        c.let("b", c.call("span_to_invariant_duration", c.p("other"))),
        d.sd_add(c, a, b, None, lambda: c.ret(c.call("span_from_invariant_duration", c.v("unit"), d.sd_sum(c)))),
    )


@fn(
    "span_checked_add_duration",
    [("span", SPAN), ("duration", d.SD), D24],
    SPAN,
    fallible=True,
    calls=INVARIANT_CALLS + ["span_from_invariant_duration"],
)
def span_checked_add_duration(c):
    """jiff's `Span::checked_add` of a signed duration (the sum's overflow is jiff's panic)."""
    return c.seq(
        c.let("unit", c.call("span_largest_unit", c.p("span"))),
        _relative_checks(c, lambda: c.v("unit"), "none", _d24(c)),
        c.let("a", c.call("span_to_invariant_duration", c.p("span"))),
        d.sd_add(
            c,
            lambda: c.v("a"),
            lambda: c.p("duration"),
            lambda: c.fail("signed_duration_overflow"),
            lambda: c.ret(c.call("span_from_invariant_duration", c.v("unit"), d.sd_sum(c))),
        ),
    )


@fn(
    "span_checked_sub",
    [("span", SPAN), ("other", SPAN), D24],
    SPAN,
    fallible=True,
    calls=["span_negate", "span_checked_add"],
)
def span_checked_sub(c):
    neg = c.call("span_negate", c.p("other"))
    return c.ret(c.call("span_checked_add", c.p("span"), neg, c.p("days_are_24_hours")))


@fn(
    "span_checked_sub_duration",
    [("span", SPAN), ("duration", d.SD), D24],
    SPAN,
    fallible=True,
    calls=["span_checked_add_duration"],
)
def span_checked_sub_duration(c):
    """jiff negates the duration first: `SignedDuration::MIN`'s negation is an unsigned duration beyond a signed
    one's range."""
    dur = lambda: c.p("duration")  # noqa: E731
    neg = d.sd_neg(c, dur)
    return c.seq(
        c.if_(d.secs_is_min(c, dur), c.fail("duration_range_unsigned")),
        c.ret(c.call("span_checked_add_duration", c.p("span"), neg, c.p("days_are_24_hours"))),
    )


@fn("span_compare", [("span", SPAN), ("other", SPAN), D24], "i8", fallible=True, calls=INVARIANT_CALLS)
def span_compare(c):
    """jiff's `Span::compare` (an `Ordering`: -1, 0, 1) of the invariant durations."""
    a, b = _of(c, "a"), _of(c, "b")
    return c.seq(
        _largest_of_both(c),
        _relative_checks(c, lambda: c.v("unit"), "none", _d24(c)),
        c.let("a", c.call("span_to_invariant_duration", c.p("span"))),
        c.let("b", c.call("span_to_invariant_duration", c.p("other"))),
        c.if_(c.lt(a("secs"), b("secs")), c.ret(c.k(-1, "i8"))),
        c.if_(c.gt(a("secs"), b("secs")), c.ret(c.k(1, "i8"))),
        c.if_(c.lt(a("nanos"), b("nanos")), c.ret(c.k(-1, "i8"))),
        c.if_(c.gt(a("nanos"), b("nanos")), c.ret(c.k(1, "i8"))),
        c.ret(c.k(0, "i8")),
    )


# --- totals ---

TWO62 = 2**62


@fn(
    "i128_to_f64",
    [("x", "i128")],
    "f64",
    calls=["i128_from_i64", "i128_to_i64", "i128_lt", "i128_neg", "i128_div", "i128_rem", "i128_eq"],
)
def i128_to_f64(c):
    """Rust's `x as f64`: the magnitude halved until it fits 62 bits (a nonzero bit shifted out sets the lowest
    bit: below the 53 kept, it only breaks ties), converted (rounding to nearest) and doubled back (exact)."""
    k128 = lambda n: c.call("i128_from_i64", _k(c, n))  # noqa: E731
    n, scale, sticky = (lambda: c.v("n")), (lambda: c.v("scale")), (lambda: c.v("sticky"))
    q = lambda: c.v("q")  # noqa: E731
    fits = c.match(
        c.call("i128_to_i64", n()),
        [("some", c.if_(c.lt(c.v("__v"), _k(c, TWO62)), c.yield_("fit", c.v("__v")))), ("none", c.seq())],
        bind="__v",
    )
    odd = c.not_(c.call("i128_eq", c.call("i128_rem", n(), k128(2)), k128(0)))
    return c.seq(
        c.let("neg", c.call("i128_lt", c.p("x"), k128(0))),
        c.let("n", c.if_(c.v("neg"), c.call("i128_neg", c.p("x")), c.p("x"))),
        c.let("scale", c.k(1.0, "f64")),
        c.let("sticky", c.k(False, "bool")),
        c.let(
            "q",
            c.block(
                "fit",
                c.loop(
                    "shift",
                    fits,
                    c.set(sticky(), c.or_(sticky(), odd)),
                    c.set(n(), c.call("i128_div", n(), k128(2))),
                    c.set(scale(), c.mul(scale(), c.k(2.0, "f64"))),
                ),
            ),
        ),
        c.if_(sticky(), c.set(q(), c.or_(q(), _k(c, 1)))),
        c.let("mag", c.mul(c.to_float(q()), scale())),
        c.ret(c.if_(c.v("neg"), c.neg(c.v("mag")), c.v("mag"))),
    )


@fn(
    "span_total",
    [("span", SPAN), ("unit", UNIT), D24],
    "f64",
    fallible=True,
    calls=INVARIANT_CALLS + ["unit_duration", "i128_to_f64", "i128_from_i64", "i128_add", "i128_mul"],
)
def span_total(c):
    """jiff's `Span::total` (invariant): the span's nanoseconds over the unit's, as floats."""
    unit = _of(c, "unit_dur")
    largest = lambda: c.call("span_largest_unit", c.p("span"))  # noqa: E731
    return c.seq(
        c.let("max", r.unit_max(c, lambda: c.p("unit"), largest)),
        _relative_checks(c, lambda: c.v("max"), "none", _d24(c)),
        c.let("dur", c.call("span_to_invariant_duration", c.p("span"))),
        c.let("unit_dur", c.call("unit_duration", c.p("unit"))),
        c.let(
            "unit_nanos",
            c.add(c.mul(unit("secs"), _k(c, NANOS_PER_SEC)), c.wrap(unit("nanos"), "i64")),
        ),
        c.ret(c.div(c.call("i128_to_f64", r.sd_nanos(c, lambda: c.v("dur"))), c.to_float(c.v("unit_nanos")))),
    )


# --- rounding ---


@fn("span_round_new", [], ROUND_BUILDER)
def span_round_new(c):
    return c.ret(
        r.builder_default(c, ROUND_BUILDER, largest=c.none(option(UNIT)), days_are_24_hours=c.k(False, "bool"))
    )


r.builder_setters("span_round", ROUND_BUILDER)
builder_setter(
    "span_round_largest", ROUND_BUILDER, [("unit", UNIT)], {"largest": lambda c: c.some(option(UNIT), c.p("unit"))}
)
builder_setter("span_round_days_are_24_hours", ROUND_BUILDER, [], {"days_are_24_hours": lambda c: c.k(True, "bool")})


@fn(
    "span_round",
    [("span", SPAN), ("options", ROUND_BUILDER)],
    SPAN,
    fallible=True,
    calls=INVARIANT_CALLS + ["round_increment_for_span", "round_increment_round", "span_from_invariant_duration"],
)
def span_round(c):
    """jiff's `SpanRound::round` (invariant: `round_span_invariant`)."""
    o = lambda field: c.get(c.p("options"), field)  # noqa: E731
    existing, largest, mx = (lambda: c.v("existing")), (lambda: c.v("largest")), (lambda: c.v("max"))
    d24 = lambda: o("days_are_24_hours")  # noqa: E731
    default = r.unit_max(c, lambda: o("smallest"), existing)
    not_d24 = [
        _relative_checks(c, lambda: o("smallest"), "option_smallest"),
        c.match(
            o("largest"),
            [("some", _relative_checks(c, lambda: c.v("__l"), "option_largest")), ("none", c.seq())],
            bind="__l",
        ),
        _relative_checks(c, existing, "option_largest_in_span"),
    ]
    d24_payload = c.new(RELATIVE_ERROR, context=c.enum(SPAN_CONTEXT, "none"), unit=mx())
    converted = r.call_result(c, "span_from_invariant_duration", largest(), c.v("rounded"))
    return c.seq(
        c.let("existing", c.call("span_largest_unit", c.p("span"))),
        c.let("largest", c.match(o("largest"), [("some", c.v("__g")), ("none", default)], bind="__g")),
        c.let("max", r.unit_max(c, existing, largest)),
        c.let("inc", c.call("round_increment_for_span", o("smallest"), o("increment"))),
        c.if_(
            c.lt(r.rank(c, largest()), r.rank(c, o("smallest"))),
            c.fail("unit_largest_smaller_than_smallest", c.new(UNIT_RANGE, smallest=o("smallest"), largest=largest())),
        ),
        c.if_(
            c.and_(d24(), _rank_at_least(c, mx, "month")),
            c.fail("unit_requires_relative_days_are_24_hours", d24_payload),
        ),
        c.if_(c.not_(d24()), c.seq(*not_d24)),
        c.let("dur", c.call("span_to_invariant_duration", c.p("span"))),
        c.let("rounded", c.call("round_increment_round", c.v("inc"), o("mode"), c.v("dur"))),
        c.match(
            converted,
            [("ok", c.ret(c.v("__c"))), ("err", c.fail("span_convert_nanoseconds", largest()))],
            bind="__c",
        ),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


def span(**units):
    """A span argument from signed units (all of one sign)."""
    assert set(units) <= set(PRIM_OF), units
    signs = {v > 0 for v in units.values() if v != 0}
    assert len(signs) <= 1, units
    sign = 0 if not signs else (1 if signs.pop() else -1)
    out = {"sign": sign}
    out.update({f: abs(units.get(f, 0)) for f, _, _ in FIELDS})
    return out


def _max(field):
    return BOUND[BOUND_OF[field]].max


ZERO = span()
SMALL = span(**{f: 1 for f in PRIM_OF})
SMALL_NEG = span(**{f: -1 for f in PRIM_OF})
TIME = span(hours=26, minutes=61, seconds=59, milliseconds=1500, microseconds=2_000_001, nanoseconds=999)
TIME_NEG = span(hours=-1, minutes=-30, seconds=-45, milliseconds=-250, nanoseconds=-5)
DAYS = span(weeks=3, days=10, hours=5)
DAYS_NEG = span(days=-1, nanoseconds=-1)
YEARS = span(years=2, months=3, days=4)
MONTHS_NEG = span(months=-1, hours=-12)
MAXIMAL = span(**{f: _max(f) for f in PRIM_OF if f not in ["years", "months"]})
MAXIMAL_NEG = span(**{f: -_max(f) for f in PRIM_OF if f not in ["years", "months"]})
SECONDS_MAX = span(seconds=DELTA_SECONDS_MAX)
NANOS_MAX = span(nanoseconds=I64_MAX)

case("span_new")
for _fd, _p, _b in FIELDS:
    _bd = BOUND[_b]
    for _s, _vs in [(ZERO, [7, -7, _bd.max, _bd.max + 1, _bd.min - 1]), (TIME_NEG, [0, 7, _bd.min])]:
        for _v in _vs:
            if _v <= I64_MAX and _v >= I64_MIN:
                case("span_try_" + _fd, _s, _v)
    # the only nonzero unit set to zero (the span becomes zero), and a positive value on a negative span
    case("span_try_" + _fd, span(**{_fd: 4}), 0)
    case("span_try_" + _fd, span(**{_fd: -4}), 0)
    case("span_try_" + _fd, span(**{_fd: -4}), 9)
    for _s in [SMALL_NEG, MAXIMAL]:
        case("span_get_" + _fd, _s)
for _name in ["abs", "negate", "signum", "is_positive", "is_negative", "is_zero", "largest_unit"]:
    for _s in [ZERO, SMALL, TIME, DAYS_NEG]:
        case("span_" + _name, _s)
for _s in [YEARS, MONTHS_NEG, DAYS, TIME_NEG, span(weeks=1), span(minutes=-1), span(nanoseconds=1)]:
    case("span_largest_unit", _s)
for _a, _b in [
    (ZERO, ZERO),
    (SMALL, SMALL),
    (SMALL, SMALL_NEG),
    (span(hours=1), span(minutes=60)),
    (span(hours=1), span(hours=1)),
    (span(days=-1), span(days=1)),
    (YEARS, span(years=2, months=3)),
]:
    case("span_fieldwise_eq", _a, _b)

MUL_SPANS = [
    ZERO,
    SMALL,
    SMALL_NEG,
    span(years=9999),
    SECONDS_MAX,
    NANOS_MAX,
]
MUL_FACTORS = [0, 1, -1, -3, 19999, I64_MIN]
for _s in MUL_SPANS:
    for _m in MUL_FACTORS:
        case("span_checked_mul", _s, _m)
for _s, _m in [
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
    case("span_checked_mul", _s, _m)

SPANS_INVARIANT = [ZERO, SMALL, SMALL_NEG, TIME, TIME_NEG, DAYS, DAYS_NEG, YEARS, MAXIMAL, MAXIMAL_NEG]
for _s in SPANS_INVARIANT:
    case("span_to_invariant_duration", _s)
    case("span_to_signed_duration", _s)
    case("span_to_duration_days_are_24_hours", _s)
for _s in [MONTHS_NEG, NANOS_MAX, span(nanoseconds=-I64_MAX), span(seconds=-DELTA_SECONDS_MAX, nanoseconds=-1)]:
    case("span_to_signed_duration", _s)
    case("span_to_duration_days_are_24_hours", _s)

SDS = [
    d.sd(0),
    d.sd(1, 500_000_000),
    d.sd(-1, -999_999_999),
    d.sd(694861, 1_001_001),
    d.sd(-694861, -1_001_001),
    d.sd(DELTA_SECONDS_MAX),
    d.sd(-DELTA_SECONDS_MAX - 1),
    d.sd(9_223_372_036, 854_775_807),
    d.sd(9_223_372_036, 854_775_808),
    d.SD_MAX,
    d.SD_MIN,
]
for _sd in SDS:
    case("span_try_from_signed_duration", _sd)
for _u in ["week", "day", "hour", "minute", "second", "millisecond", "microsecond", "nanosecond"]:
    for _sd in [SDS[2], SDS[4], SDS[6], SDS[8]]:
        case("span_from_invariant_duration", _u, _sd)
for _u, _sd in [
    ("second", d.sd(DELTA_SECONDS_MAX + 1)),
    ("minute", d.sd(DELTA_SECONDS_MAX + 60)),
    ("millisecond", d.sd(DELTA_SECONDS_MAX + 1)),
    ("millisecond", d.sd(I64_MAX // 1000 + 1)),
    ("microsecond", d.sd(-(I64_MAX // 10**6) - 1)),
    ("day", d.sd(DELTA_SECONDS_MAX + SECS_PER_CIVIL_DAY)),
    ("week", d.sd(-DELTA_SECONDS_MAX - 2 * SECS_PER_CIVIL_WEEK)),
]:
    case("span_from_invariant_duration", _u, _sd)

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
    (NANOS_MAX, span(nanoseconds=1)),
]
for _a, _b in PAIRS:
    for _dd in [False, True]:
        case("span_checked_add", _a, _b, _dd)
        case("span_checked_sub", _a, _b, _dd)
        case("span_compare", _a, _b, _dd)
    if _b in [TIME_NEG, TIME, span(minutes=60)]:
        case("span_compare", _b, _a, True)
for _s, _sd in [
    (ZERO, d.sd(90061, 5)),
    (TIME, d.sd(-1, -1)),
    (DAYS, d.sd(3600)),
    (YEARS, d.sd(1)),
    (span(seconds=1), d.SD_MAX),
    (span(seconds=-1), d.SD_MIN),
    (span(nanoseconds=1), d.sd(9_223_372_036, 854_775_806)),
    (span(nanoseconds=2), d.sd(9_223_372_036, 854_775_806)),
    (SECONDS_MAX, d.sd(1)),
]:
    for _dd in [False, True]:
        case("span_checked_add_duration", _s, _sd, _dd)
        case("span_checked_sub_duration", _s, _sd, _dd)

for _x in [0, 1, -1, 2**53 + 1, 2**53 + 3, -(2**62) - 1, 2**63, 2**64 + 2**11, 2**64 + 2**11 + 1, 2**64 + 3 * 2**11]:
    case("i128_to_f64", _x)
for _x in [10**20 + 5 * 10**9, -(10**30) - 7, 2**94 - 1, 2**100 + 2**47, 2**100 + 2**47 + 1, -(2**126)]:
    case("i128_to_f64", _x)

for _s in [TIME, DAYS, YEARS, MAXIMAL]:
    for _u in ["nanosecond", "millisecond", "second", "minute", "hour", "day", "week", "month"]:
        case("span_total", _s, _u, True)
    for _u in ["second", "day"]:
        case("span_total", _s, _u, False)


def builder(largest=None, smallest="nanosecond", mode="half_expand", inc=1, d24=False):
    return {
        "largest": {"none": None} if largest is None else {"some": largest},
        "smallest": smallest,
        "mode": mode,
        "increment": inc,
        "days_are_24_hours": d24,
    }


case("span_round_new")
for _b in [builder(), builder("day", "hour", "trunc", 3, True)]:
    case("span_round_smallest", _b, "minute")
    case("span_round_mode", _b, "half_even")
    case("span_round_increment", _b, 15)
    case("span_round_largest", _b, "week")
    case("span_round_days_are_24_hours", _b)

ROUNDINGS = [
    builder(),
    builder(smallest="second"),
    builder(smallest="minute", mode="half_even", inc=15),
    builder("hour", "minute", "trunc"),
    builder("second", "millisecond", "ceil", 250),
    builder(smallest="hour", mode="floor", d24=True),
    builder("week", "day", d24=True),
    builder("nanosecond"),
    builder("minute", "second", "expand", 30),
]
# applied once: the validation errors and the unit errors with and without days_are_24_hours
ROUNDINGS_ONCE = [
    builder(smallest="day"),
    builder("day"),
    builder("month", d24=True),
    builder(smallest="year", d24=True),
    builder("second", "minute"),
    builder(smallest="hour", inc=5),
    builder(smallest="minute", inc=0),
    builder(smallest="week", d24=True, inc=2),
    builder(smallest="hour", mode="half_floor", inc=12),
]
for _i, _s in enumerate([TIME, ZERO, TIME_NEG, NANOS_MAX]):
    for _b in ROUNDINGS + (ROUNDINGS_ONCE if _i == 0 else []):
        case("span_round", _s, _b)
for _s, _b in [
    (SECONDS_MAX, builder("second", "hour", "expand")),
    (SECONDS_MAX, builder(smallest="hour", mode="expand")),
    (span(seconds=-DELTA_SECONDS_MAX), builder("second", "day", "expand", d24=True)),
    (MAXIMAL, builder("nanosecond", "nanosecond", d24=True)),
    (MAXIMAL, builder("hour", "hour", "expand", d24=True)),
    (span(minutes=-59, seconds=-30), builder(smallest="hour", mode="half_even")),
    (span(minutes=90), builder(smallest="hour", mode="half_even")),
    (DAYS, builder("week", "day", d24=True)),
    (DAYS, builder(smallest="hour", mode="half_even", d24=True)),
    (DAYS, builder(smallest="hour")),
    (YEARS, builder(smallest="hour", d24=True)),
]:
    case("span_round", _s, _b)


# --- the oracle (oracle.py) ---

RUST_UNITS = r.RUST_UNITS


def _rust_span(a):
    return "sp({}, [{}])".format(a["sign"], ", ".join(str(a[f]) for f, _, _ in FIELDS))


def _rust_round(b):
    more = ""
    if "some" in b["largest"]:
        more += ".largest(jiff::Unit::{})".format(RUST_UNITS[b["largest"]["some"]])
    if b["days_are_24_hours"]:
        more += ".days_are_24_hours()"
    return r.rust_builder("jiff::SpanRound", b, more)


ORACLE = {
    "span_new": "jiff::Span::new()",
    "span_abs": "{SP0}.abs()",
    "span_negate": "{SP0}.negate()",
    "span_signum": "{SP0}.signum()",
    "span_is_positive": "{SP0}.is_positive()",
    "span_is_negative": "{SP0}.is_negative()",
    "span_is_zero": "{SP0}.is_zero()",
    "span_fieldwise_eq": "{SP0}.fieldwise() == {SP1}.fieldwise()",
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
for _fd, _, _ in FIELDS:
    ORACLE["span_try_" + _fd] = "{SP0}.try_" + _fd + "({a1}i64)"
    ORACLE["span_get_" + _fd] = "{SP0}.get_" + _fd + "()"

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
    unit_of = {r.PLURAL[u]: u for u in r.UNITS}
    unit_of.update({u: u for u in r.UNITS})
    m = _RELATIVE_RE.match(text)
    if m:
        variant = "unit_requires_relative" if m.group(3) else "unit_requires_relative_days_are_24_hours"
        return [variant, {"context": _CONTEXT_TEXT[m.group(1)], "unit": unit_of[m.group(2)]}]
    m = re.match(r"largest unit \('([a-z]+)'\) cannot be smaller than smallest unit \('([a-z]+)'\)", text)
    if m:
        return ["unit_largest_smaller_than_smallest", {"smallest": unit_of[m.group(2)], "largest": unit_of[m.group(1)]}]
    m = re.match(r"failed to convert rounded nanoseconds to span for largest unit set to '([a-z]+)'", text)
    if m:
        return ["span_convert_nanoseconds", unit_of[m.group(1)]]
    return None
