"""Civil dates, weekdays, ISO 8601 week dates and eras (jiff-core civil/mod.rs, civil/date.rs, civil/weekday.rs;
jiff civil/date.rs, civil/weekday.rs, civil/iso_week_date.rs, civil/mod.rs).

Rust's unsigned wrapping arithmetic in the Neri-Schneider conversions is done in i64: every intermediate value of
jiff's range fits, so the results are the same without wrapping. A Unix epoch day (jiff-core's `UnixEpochDay`) is
its `i32` day.

`DateWith` (jiff's `Date::with()` builder) is the struct `date_with_builder`, its fields jiff's: `year` an option of
the enum `date_with_year_setting` (`jiff(i16)`, `era_year(era_year)`), `month` an option of i8 and `day` an option
of the enum `date_with_day_setting` (`of_month(i8)`, `of_year(i16)`, `of_year_no_leap(i16)`)."""

from .spec import Case, enum, function, option, struct, struct_named

DATE = struct("date", ("year", "i16"), ("month", "i8"), ("day", "i8"))

# Shared with the other areas: time.py implements Time and DateTime; timestamp.py converts to and from them.
TIME = struct("time", ("hour", "i8"), ("minute", "i8"), ("second", "i8"), ("subsec_nanosecond", "i32"))
DATETIME = struct("datetime", ("date", DATE), ("time", TIME))

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WEEKDAY = enum("weekday", *WEEKDAYS)

ERA = enum("era", "bce", "ce")
# jiff's `(i16, Era)` of `Date::era_year`
ERA_YEAR = struct("era_year", ("year", "i16"), ("era", ERA))
ISO_WEEK_DATE = struct("iso_week_date", ("year", "i16"), ("week", "i8"), ("weekday", WEEKDAY))

DATE_WITH_YEAR = enum("date_with_year_setting", ("jiff", "i16"), ("era_year", ERA_YEAR))
DATE_WITH_DAY = enum("date_with_day_setting", ("of_month", "i8"), ("of_year", "i16"), ("of_year_no_leap", "i16"))
OPTION_YEAR, OPTION_DAY, OPTION_I8 = option(DATE_WITH_YEAR), option(DATE_WITH_DAY), option("i8")
DATE_WITH = struct(
    "date_with_builder", ("original", DATE), ("year", OPTION_YEAR), ("month", OPTION_I8), ("day", OPTION_DAY)
)

YEAR_MAX = 9999
I32_MIN = -(2**31)

# Neri-Schneider's shift: s = 82 (K = 719468 + 146097 * s, L = 400 * s)
NERI_SCHNEIDER_SHIFT = 82
NERI_SCHNEIDER_K = 719468 + 146097 * NERI_SCHNEIDER_SHIFT
NERI_SCHNEIDER_L = 400 * NERI_SCHNEIDER_SHIFT


def i64_of(context, value):
    return context.wrap(value, "i64")


def constant_of(context, primitive):
    """The constant maker of the prim `primitive`."""
    return lambda value: context.constant(value, primitive)


def rem_euclid(context, name, modulus, primitive):
    """Sets the `primitive` local `name` to its `rem_euclid(modulus)` (`modulus` > 0)."""
    constant = constant_of(context, primitive)
    return context.sequence(
        context.set(context.use(name), context.remainder(context.use(name), constant(modulus))),
        context.if_(
            context.less(context.use(name), constant(0)),
            context.set(context.use(name), context.add(context.use(name), constant(modulus))),
        ),
    )


def is_variant(context, value, variants, want):
    """A bool: the enum value `value` is one of the variants `want`."""
    return context.match(value, [(variant, context.constant(variant in want, "bool")) for variant in variants])


@function("is_leap_year", [("year", "i16")], "bool")
def is_leap_year(context):
    divisor = context.if_(
        context.not_equal(
            context.remainder(context.parameter("year"), context.constant(25, "i16")), context.constant(0, "i16")
        ),
        context.constant(4, "i16"),
        context.constant(16, "i16"),
    )
    return context.return_(
        context.equal(context.remainder(context.parameter("year"), divisor), context.constant(0, "i16"))
    )


@function("days_in_year", [("year", "i16")], "i16", calls=["is_leap_year"])
def days_in_year(context):
    return context.return_(
        context.if_(
            context.call("is_leap_year", context.parameter("year")),
            context.constant(366, "i16"),
            context.constant(365, "i16"),
        )
    )


@function("days_in_month", [("year", "i16"), ("month", "i8")], "i8", calls=["is_leap_year"])
def days_in_month(context):
    february = context.if_(
        context.call("is_leap_year", context.parameter("year")), context.constant(29, "i8"), context.constant(28, "i8")
    )
    other = context.or_(
        context.constant(30, "i8"),
        context.xor(
            context.parameter("month"), context.shift_right(context.parameter("month"), context.constant(3, "i8"))
        ),
    )
    return context.return_(
        context.if_(context.equal(context.parameter("month"), context.constant(2, "i8")), february, other)
    )


def _year_month_day_checks(context):
    """The statements failing unless the parameters `year` and `month` lie within their bounds and `day` is at
    least 1 (jiff-core's `Date::new` and `Date::new_constrain` share them)."""
    return [
        context.let("year_i64", i64_of(context, context.parameter("year"))),
        context.check("year_i64", "year"),
        context.let("month_i64", i64_of(context, context.parameter("month"))),
        context.check("month_i64", "month"),
        context.if_(context.less(context.parameter("day"), context.constant(1, "i8")), context.fail_bounds("day")),
    ]


@function("date_new", [("year", "i16"), ("month", "i8"), ("day", "i8")], DATE, fallible=True, calls=["days_in_month"])
def date_new(context):
    year, month, day = (
        (lambda: context.parameter("year")),
        (lambda: context.parameter("month")),
        (lambda: context.parameter("day")),
    )
    return context.sequence(
        *_year_month_day_checks(context),
        context.if_(
            context.greater(day(), context.constant(28, "i8")),
            context.if_(
                context.greater(day(), context.call("days_in_month", year(), month())),
                context.fail("date_invalid_day", context.new("date_year_month", year=year(), month=month())),
            ),
        ),
        context.return_(context.new(DATE, year=year(), month=month(), day=day())),
    )


@function(
    "date_new_constrain",
    [("year", "i16"), ("month", "i8"), ("day", "i8")],
    DATE,
    fallible=True,
    calls=["days_in_month"],
)
def date_new_constrain(context):
    """jiff-core's `Date::new_constrain`: a day past the end of the month is its last day."""
    year, month, day = (
        (lambda: context.parameter("year")),
        (lambda: context.parameter("month")),
        (lambda: context.parameter("day")),
    )
    return context.sequence(
        *_year_month_day_checks(context),
        context.let("constrained_day", day()),
        context.if_(
            context.greater(day(), context.constant(28, "i8")),
            context.sequence(
                context.let("month_length", context.call("days_in_month", year(), month())),
                context.if_(
                    context.greater(day(), context.use("month_length")),
                    context.set(context.use("constrained_day"), context.use("month_length")),
                ),
            ),
        ),
        context.return_(context.new(DATE, year=year(), month=month(), day=context.use("constrained_day"))),
    )


@function("date_to_unix_epoch_day", [("date", DATE)], "i32")
def date_to_unix_epoch_day(context):
    constant = constant_of(context, "i64")
    return context.sequence(
        context.let("year", i64_of(context, context.get(context.parameter("date"), "year"))),
        context.let("month", i64_of(context, context.get(context.parameter("date"), "month"))),
        context.let("day", i64_of(context, context.get(context.parameter("date"), "day"))),
        context.let("j", context.less_or_equal(context.use("month"), constant(2))),
        context.let(
            "yy",
            context.if_(
                context.use("j"),
                context.subtract(context.add(context.use("year"), constant(NERI_SCHNEIDER_L)), constant(1)),
                context.add(context.use("year"), constant(NERI_SCHNEIDER_L)),
            ),
        ),
        context.let(
            "mm", context.if_(context.use("j"), context.add(context.use("month"), constant(12)), context.use("month"))
        ),
        context.let("cc", context.divide(context.use("yy"), constant(100))),
        context.let(
            "y_star",
            context.add(
                context.subtract(
                    context.divide(context.multiply(constant(1461), context.use("yy")), constant(4)), context.use("cc")
                ),
                context.divide(context.use("cc"), constant(4)),
            ),
        ),
        context.let(
            "m_star",
            context.divide(
                context.subtract(context.multiply(constant(979), context.use("mm")), constant(2919)), constant(32)
            ),
        ),
        context.let(
            "n",
            context.add(
                context.add(context.use("y_star"), context.use("m_star")),
                context.subtract(context.use("day"), constant(1)),
            ),
        ),
        context.return_(context.wrap(context.subtract(context.use("n"), constant(NERI_SCHNEIDER_K)), "i32")),
    )


@function("date_from_unix_epoch_day", [("day", "i32")], DATE)
def date_from_unix_epoch_day(context):
    constant = constant_of(context, "i64")
    return context.sequence(
        context.let("n", context.add(i64_of(context, context.parameter("day")), constant(NERI_SCHNEIDER_K))),
        context.let("n1", context.add(context.multiply(constant(4), context.use("n")), constant(3))),
        context.let("cc", context.divide(context.use("n1"), constant(146097))),
        context.let("nc", context.divide(context.remainder(context.use("n1"), constant(146097)), constant(4))),
        context.let("n2", context.add(context.multiply(constant(4), context.use("nc")), constant(3))),
        context.let("p2", context.multiply(constant(2939745), context.use("n2"))),
        context.let("z", context.divide(context.use("p2"), constant(4294967296))),
        context.let(
            "ny",
            context.divide(
                context.divide(context.remainder(context.use("p2"), constant(4294967296)), constant(2939745)),
                constant(4),
            ),
        ),
        context.let("yy", context.add(context.multiply(constant(100), context.use("cc")), context.use("z"))),
        context.let("n3", context.add(context.multiply(constant(2141), context.use("ny")), constant(197913))),
        context.let("mm", context.divide(context.use("n3"), constant(65536))),
        context.let("dd", context.divide(context.remainder(context.use("n3"), constant(65536)), constant(2141))),
        context.let("j", context.greater_or_equal(context.use("ny"), constant(306))),
        context.let(
            "year",
            context.if_(
                context.use("j"),
                context.add(context.subtract(context.use("yy"), constant(NERI_SCHNEIDER_L)), constant(1)),
                context.subtract(context.use("yy"), constant(NERI_SCHNEIDER_L)),
            ),
        ),
        context.let(
            "month", context.if_(context.use("j"), context.subtract(context.use("mm"), constant(12)), context.use("mm"))
        ),
        context.return_(
            context.new(
                DATE,
                year=context.wrap(context.use("year"), "i16"),
                month=context.wrap(context.use("month"), "i8"),
                day=context.wrap(context.add(context.use("dd"), constant(1)), "i8"),
            )
        ),
    )


# --- weekdays ---


def weekday_of(context, offset):
    """The weekday of the Monday-one offset `offset()` (a thunk; an i8 in 1..=7)."""
    out = context.enum(WEEKDAY, WEEKDAYS[6])
    for i in range(5, -1, -1):
        out = context.if_(
            context.equal(offset(), context.constant(i + 1, "i8")), context.enum(WEEKDAY, WEEKDAYS[i]), out
        )
    return out


# (offset name, its bound, its Monday-one offset from the local `given_offset` (an i8 within the bound), the offset
# of the Monday-one offset `monday_one` (a thunk))
OFFSETS = [
    (
        "monday_zero",
        lambda context: context.add(context.use("given_offset"), context.constant(1, "i8")),
        lambda context, monday_one: context.subtract(monday_one(), context.constant(1, "i8")),
    ),
    ("monday_one", lambda context: context.use("given_offset"), lambda context, monday_one: monday_one()),
    (
        "sunday_zero",
        lambda context: context.if_(
            context.equal(context.use("given_offset"), context.constant(0, "i8")),
            context.constant(7, "i8"),
            context.use("given_offset"),
        ),
        lambda context, monday_one: context.if_(
            context.equal(monday_one(), context.constant(7, "i8")), context.constant(0, "i8"), monday_one()
        ),
    ),
    (
        "sunday_one",
        lambda context: context.if_(
            context.equal(context.use("given_offset"), context.constant(1, "i8")),
            context.constant(7, "i8"),
            context.subtract(context.use("given_offset"), context.constant(1, "i8")),
        ),
        lambda context, monday_one: context.add(
            context.if_(
                context.equal(monday_one(), context.constant(7, "i8")), context.constant(0, "i8"), monday_one()
            ),
            context.constant(1, "i8"),
        ),
    ),
]


def _monday_one(context, weekday):
    return context.match(
        weekday, [(weekday_name, context.constant(i + 1, "i8")) for i, weekday_name in enumerate(WEEKDAYS)]
    )


def _offset_functions(name, to_monday_one, from_monday_one):
    @function("weekday_from_" + name, [("offset", "i8")], WEEKDAY, fallible=True)
    def from_offset(context):
        return context.sequence(
            context.let("offset_i64", i64_of(context, context.parameter("offset"))),
            context.check("offset_i64", "weekday_" + name),
            context.let("given_offset", context.parameter("offset")),
            context.let("monday_one", to_monday_one(context)),
            context.return_(weekday_of(context, lambda: context.use("monday_one"))),
        )

    @function("weekday_to_" + name, [("weekday", WEEKDAY)], "i8")
    def to_offset(context):
        return context.sequence(
            context.let("monday_one", _monday_one(context, context.parameter("weekday"))),
            context.return_(from_monday_one(context, lambda: context.use("monday_one"))),
        )


for _name, _to, _from in OFFSETS:
    _offset_functions(_name, _to, _from)


@function("weekday_wrapping_add", [("weekday", WEEKDAY), ("days", "i64")], WEEKDAY, calls=["weekday_to_monday_zero"])
def weekday_wrapping_add(context):
    return context.sequence(
        context.let("days_modulo", context.parameter("days")),
        rem_euclid(context, "days_modulo", 7, "i64"),
        context.let(
            "end",
            context.remainder(
                context.add(
                    i64_of(context, context.call("weekday_to_monday_zero", context.parameter("weekday"))),
                    context.use("days_modulo"),
                ),
                context.constant(7, "i64"),
            ),
        ),
        context.let("monday_one", context.wrap(context.add(context.use("end"), context.constant(1, "i64")), "i8")),
        context.return_(weekday_of(context, lambda: context.use("monday_one"))),
    )


@function("weekday_wrapping_sub", [("weekday", WEEKDAY), ("days", "i64")], WEEKDAY, calls=["weekday_wrapping_add"])
def weekday_wrapping_sub(context):
    """jiff-core adds `-days` (`-6` for `i64::MIN`, whose negation overflows): `-(days % 7)` is congruent to both
    and never overflows."""
    return context.return_(
        context.call(
            "weekday_wrapping_add",
            context.parameter("weekday"),
            context.negate(context.remainder(context.parameter("days"), context.constant(7, "i64"))),
        )
    )


@function("weekday_next", [("weekday", WEEKDAY)], WEEKDAY, calls=["weekday_wrapping_add"])
def weekday_next(context):
    return context.return_(
        context.call("weekday_wrapping_add", context.parameter("weekday"), context.constant(1, "i64"))
    )


@function("weekday_previous", [("weekday", WEEKDAY)], WEEKDAY, calls=["weekday_wrapping_sub"])
def weekday_previous(context):
    return context.return_(
        context.call("weekday_wrapping_sub", context.parameter("weekday"), context.constant(1, "i64"))
    )


@function("weekday_since", [("weekday", WEEKDAY), ("other", WEEKDAY)], "i8", calls=["weekday_to_monday_zero"])
def weekday_since(context):
    def monday_zero(name):
        return context.call("weekday_to_monday_zero", context.parameter(name))

    return context.sequence(
        context.let("difference", context.subtract(monday_zero("weekday"), monday_zero("other"))),
        rem_euclid(context, "difference", 7, "i8"),
        context.return_(context.use("difference")),
    )


@function("weekday_until", [("weekday", WEEKDAY), ("other", WEEKDAY)], "i8", calls=["weekday_since"])
def weekday_until(context):
    return context.return_(context.call("weekday_since", context.parameter("other"), context.parameter("weekday")))


@function("unix_epoch_day_weekday", [("day", "i32")], WEEKDAY)
def unix_epoch_day_weekday(context):
    """The weekday of a Unix epoch day (the epoch was a Thursday)."""
    constant = constant_of(context, "i64")
    return context.sequence(
        context.let("monday_zero", context.add(i64_of(context, context.parameter("day")), constant(3))),
        rem_euclid(context, "monday_zero", 7, "i64"),
        context.let("monday_one", context.wrap(context.add(context.use("monday_zero"), constant(1)), "i8")),
        context.return_(weekday_of(context, lambda: context.use("monday_one"))),
    )


@function("date_weekday", [("date", DATE)], WEEKDAY, calls=["date_to_unix_epoch_day", "unix_epoch_day_weekday"])
def date_weekday(context):
    return context.return_(
        context.call("unix_epoch_day_weekday", context.call("date_to_unix_epoch_day", context.parameter("date")))
    )


# --- Unix epoch day arithmetic (jiff-core's UnixEpochDay) ---


@function("unix_epoch_day_checked_add", [("day", "i32"), ("days", "i32")], "i32", fallible=True)
def unix_epoch_day_checked_add(context):
    return context.sequence(
        context.let(
            "sum", context.add(i64_of(context, context.parameter("day")), i64_of(context, context.parameter("days")))
        ),
        context.check("sum", "unix_epoch_days"),
        context.return_(context.wrap(context.use("sum"), "i32")),
    )


@function(
    "unix_epoch_day_nth_weekday",
    [("day", "i32"), ("nth", "i32"), ("weekday", WEEKDAY)],
    DATE,
    fallible=True,
    calls=[
        "unix_epoch_day_weekday",
        "weekday_next",
        "weekday_previous",
        "weekday_since",
        "unix_epoch_day_checked_add",
        "date_from_unix_epoch_day",
    ],
)
def unix_epoch_day_nth_weekday(context):
    constant = constant_of(context, "i64")

    def weekday():
        return context.call("unix_epoch_day_weekday", context.parameter("day"))

    def end(diff):
        return context.return_(
            context.call(
                "date_from_unix_epoch_day", context.call("unix_epoch_day_checked_add", context.parameter("day"), diff)
            )
        )

    return context.sequence(
        context.let("nth", i64_of(context, context.parameter("nth"))),
        context.check("nth", "nth_weekday"),
        context.if_(context.equal(context.use("nth"), constant(0)), context.fail_bounds("nth_weekday")),
        context.if_(
            context.greater(context.use("nth"), constant(0)),
            context.sequence(
                context.let(
                    "weekday_diff",
                    i64_of(
                        context,
                        context.call(
                            "weekday_since", context.parameter("weekday"), context.call("weekday_next", weekday())
                        ),
                    ),
                ),
                context.let(
                    "diff",
                    context.add(
                        context.multiply(context.subtract(context.use("nth"), constant(1)), constant(7)),
                        context.use("weekday_diff"),
                    ),
                ),
                end(context.wrap(context.add(context.use("diff"), constant(1)), "i32")),
            ),
        ),
        context.let(
            "backward_weekday_diff",
            i64_of(
                context,
                context.call(
                    "weekday_since", context.call("weekday_previous", weekday()), context.parameter("weekday")
                ),
            ),
        ),
        context.let(
            "backward_diff",
            context.negate(
                context.add(
                    context.multiply(context.subtract(context.negate(context.use("nth")), constant(1)), constant(7)),
                    context.use("backward_weekday_diff"),
                )
            ),
        ),
        end(context.wrap(context.subtract(context.use("backward_diff"), constant(1)), "i32")),
    )


# --- dates ---

# (name, year, month, day) of the constant dates
DATE_CONSTANTS = [("date_min", -9999, 1, 1), ("date_max", 9999, 12, 31), ("date_zero", 0, 1, 1)]


def _date_constant(name, year, month, day):
    @function(name, [], DATE)
    def constant(context):
        return context.return_(
            context.new(
                DATE,
                year=context.constant(year, "i16"),
                month=context.constant(month, "i8"),
                day=context.constant(day, "i8"),
            )
        )


for _constant in DATE_CONSTANTS:
    _date_constant(*_constant)


@function(
    "date_from_day_of_year",
    [("year", "i16"), ("day", "i16")],
    DATE,
    fallible=True,
    calls=["date_to_unix_epoch_day", "date_from_unix_epoch_day"],
)
def date_from_day_of_year(context):
    """jiff-core's `Date::from_day_of_year`."""

    def year():
        return context.parameter("year")

    def invalid():
        return context.fail("date_invalid_day_of_year", year())

    first = context.new(DATE, year=year(), month=context.constant(1, "i8"), day=context.constant(1, "i8"))
    return context.sequence(
        context.let("year_i64", i64_of(context, year())),
        context.check("year_i64", "year"),
        context.let("day_i64", i64_of(context, context.parameter("day"))),
        context.check("day_i64", "day_of_year"),
        context.let(
            "end",
            context.add(
                i64_of(context, context.call("date_to_unix_epoch_day", first)),
                context.subtract(context.use("day_i64"), context.constant(1, "i64")),
            ),
        ),
        context.if_(context.not_(context.in_bounds(lambda: context.use("end"), "unix_epoch_days")), invalid()),
        context.let("date", context.call("date_from_unix_epoch_day", context.wrap(context.use("end"), "i32"))),
        context.if_(context.not_equal(context.get(context.use("date"), "year"), year()), invalid()),
        context.return_(context.use("date")),
    )


@function(
    "date_from_day_of_year_no_leap",
    [("year", "i16"), ("day", "i16")],
    DATE,
    fallible=True,
    calls=["is_leap_year", "date_from_day_of_year"],
)
def date_from_day_of_year_no_leap(context):
    """jiff-core's `Date::from_day_of_year_no_leap`."""
    return context.sequence(
        context.let("year_i64", i64_of(context, context.parameter("year"))),
        context.check("year_i64", "year"),
        context.let("day_i64", i64_of(context, context.parameter("day"))),
        context.check("day_i64", "day_of_year_no_leap"),
        context.let("day", context.parameter("day")),
        context.if_(
            context.and_(
                context.greater_or_equal(context.use("day"), context.constant(60, "i16")),
                context.call("is_leap_year", context.parameter("year")),
            ),
            context.set(context.use("day"), context.add(context.use("day"), context.constant(1, "i16"))),
        ),
        context.return_(context.call("date_from_day_of_year", context.parameter("year"), context.use("day"))),
    )


@function("date_era_year", [("date", DATE)], ERA_YEAR)
def date_era_year(context):
    def year():
        return context.get(context.parameter("date"), "year")

    ce = context.new(ERA_YEAR, year=year(), era=context.enum(ERA, "ce"))
    bce = context.new(
        ERA_YEAR, year=context.add(context.negate(year()), context.constant(1, "i16")), era=context.enum(ERA, "bce")
    )
    return context.return_(context.if_(context.greater_or_equal(year(), context.constant(1, "i16")), ce, bce))


# days before each month (index 1..=12) in a year without a leap day
DAYS_BEFORE_MONTH = [0, 0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]


@function("date_day_of_year", [("date", DATE)], "i16", calls=["is_leap_year"])
def date_day_of_year(context):
    """jiff-core's tables: the leap table is the other's plus one from March on."""

    def month():
        return context.get(context.parameter("date"), "month")

    before = context.constant(DAYS_BEFORE_MONTH[12], "i16")
    for month_number in range(11, 0, -1):
        before = context.if_(
            context.equal(month(), context.constant(month_number, "i8")),
            context.constant(DAYS_BEFORE_MONTH[month_number], "i16"),
            before,
        )
    leap = context.and_(
        context.call("is_leap_year", context.get(context.parameter("date"), "year")),
        context.greater(month(), context.constant(2, "i8")),
    )
    return context.sequence(
        context.let("days", context.add(before, context.wrap(context.get(context.parameter("date"), "day"), "i16"))),
        context.if_(
            leap, context.set(context.use("days"), context.add(context.use("days"), context.constant(1, "i16")))
        ),
        context.return_(context.use("days")),
    )


def _date_with(context, month=None, day=None):
    """The date parameter `date` with its month and day replaced (expressions; None keeps it)."""

    def date_field(field):
        return context.get(context.parameter("date"), field)

    return context.new(
        DATE,
        year=date_field("year"),
        month=date_field("month") if month is None else month,
        day=date_field("day") if day is None else day,
    )


@function("date_first_of_month", [("date", DATE)], DATE)
def date_first_of_month(context):
    return context.return_(_date_with(context, day=context.constant(1, "i8")))


@function("date_last_of_month", [("date", DATE)], DATE, calls=["date_days_in_month"])
def date_last_of_month(context):
    return context.return_(_date_with(context, day=context.call("date_days_in_month", context.parameter("date"))))


@function("date_days_in_month", [("date", DATE)], "i8", calls=["days_in_month"])
def date_days_in_month(context):
    return context.return_(
        context.call(
            "days_in_month",
            context.get(context.parameter("date"), "year"),
            context.get(context.parameter("date"), "month"),
        )
    )


@function("date_first_of_year", [("date", DATE)], DATE)
def date_first_of_year(context):
    return context.return_(_date_with(context, month=context.constant(1, "i8"), day=context.constant(1, "i8")))


@function("date_last_of_year", [("date", DATE)], DATE)
def date_last_of_year(context):
    return context.return_(_date_with(context, month=context.constant(12, "i8"), day=context.constant(31, "i8")))


@function("date_days_in_year", [("date", DATE)], "i16", calls=["days_in_year"])
def date_days_in_year(context):
    return context.return_(context.call("days_in_year", context.get(context.parameter("date"), "year")))


@function("date_day_of_year_no_leap", [("date", DATE)], option("i16"), calls=["date_day_of_year", "date_in_leap_year"])
def date_day_of_year_no_leap(context):
    """The day of the year counting no Feb 29 (none on Feb 29 itself)."""
    option_type = option("i16")
    return context.sequence(
        context.let("days", context.call("date_day_of_year", context.parameter("date"))),
        context.if_(
            context.call("date_in_leap_year", context.parameter("date")),
            context.sequence(
                context.if_(
                    context.equal(context.use("days"), context.constant(60, "i16")),
                    context.return_(context.none(option_type)),
                ),
                context.if_(
                    context.greater(context.use("days"), context.constant(60, "i16")),
                    context.set(context.use("days"), context.subtract(context.use("days"), context.constant(1, "i16"))),
                ),
            ),
        ),
        context.return_(context.some(option_type, context.use("days"))),
    )


@function("date_in_leap_year", [("date", DATE)], "bool", calls=["is_leap_year"])
def date_in_leap_year(context):
    return context.return_(context.call("is_leap_year", context.get(context.parameter("date"), "year")))


def _year_step(context, step):
    """Statements binding the local `year`: the date's year plus `step`, failing with the year bound outside it (a
    sequence scopes its bindings, so these are spliced into the caller's)."""
    return [
        context.let(
            "year_i64",
            context.add(i64_of(context, context.get(context.parameter("date"), "year")), context.constant(step, "i64")),
        ),
        context.check("year_i64", "year"),
        context.let("year", context.wrap(context.use("year_i64"), "i16")),
    ]


@function("date_yesterday", [("date", DATE)], DATE, fallible=True, calls=["days_in_month"])
def date_yesterday(context):
    def date_field(field):
        return context.get(context.parameter("date"), field)

    constant = constant_of(context, "i8")
    return context.sequence(
        context.if_(
            context.equal(date_field("day"), constant(1)),
            context.sequence(
                context.if_(
                    context.equal(date_field("month"), constant(1)),
                    context.sequence(
                        *_year_step(context, -1),
                        context.return_(
                            context.new(DATE, year=context.use("year"), month=constant(12), day=constant(31))
                        ),
                    ),
                ),
                context.let("month", context.subtract(date_field("month"), constant(1))),
                context.return_(
                    _date_with(
                        context,
                        month=context.use("month"),
                        day=context.call("days_in_month", date_field("year"), context.use("month")),
                    )
                ),
            ),
        ),
        context.return_(_date_with(context, day=context.subtract(date_field("day"), constant(1)))),
    )


@function("date_tomorrow", [("date", DATE)], DATE, fallible=True, calls=["date_days_in_month"])
def date_tomorrow(context):
    def date_field(field):
        return context.get(context.parameter("date"), field)

    constant = constant_of(context, "i8")
    return context.sequence(
        context.if_(
            context.and_(
                context.greater_or_equal(date_field("day"), constant(28)),
                context.equal(date_field("day"), context.call("date_days_in_month", context.parameter("date"))),
            ),
            context.sequence(
                context.if_(
                    context.equal(date_field("month"), constant(12)),
                    context.sequence(
                        *_year_step(context, 1),
                        context.return_(
                            context.new(DATE, year=context.use("year"), month=constant(1), day=constant(1))
                        ),
                    ),
                ),
                context.return_(
                    _date_with(context, month=context.add(date_field("month"), constant(1)), day=constant(1))
                ),
            ),
        ),
        context.return_(_date_with(context, day=context.add(date_field("day"), constant(1)))),
    )


@function(
    "date_nth_weekday_of_month",
    [("date", DATE), ("nth", "i8"), ("weekday", WEEKDAY)],
    DATE,
    fallible=True,
    calls=["date_first_of_month", "date_last_of_month", "date_weekday", "weekday_since", "date_new"],
)
def date_nth_weekday_of_month(context):
    constant = constant_of(context, "i8")

    def nth():
        return context.parameter("nth")

    def date_field(field):
        return context.get(context.parameter("date"), field)

    first_weekday = context.call("date_weekday", context.call("date_first_of_month", context.parameter("date")))
    return context.sequence(
        context.let("nth_i64", i64_of(context, nth())),
        context.check("nth_i64", "nth_weekday_of_month"),
        context.if_(context.equal(nth(), constant(0)), context.fail_bounds("nth_weekday_of_month")),
        context.if_(
            context.greater(nth(), constant(0)),
            context.sequence(
                context.let("diff", context.call("weekday_since", context.parameter("weekday"), first_weekday)),
                context.let(
                    "day",
                    context.add(
                        context.add(context.use("diff"), constant(1)),
                        context.multiply(context.subtract(nth(), constant(1)), constant(7)),
                    ),
                ),
                context.return_(context.call("date_new", date_field("year"), date_field("month"), context.use("day"))),
            ),
        ),
        context.let("last", context.call("date_last_of_month", context.parameter("date"))),
        context.let(
            "last_diff",
            context.call(
                "weekday_since", context.call("date_weekday", context.use("last")), context.parameter("weekday")
            ),
        ),
        context.let(
            "last_day",
            context.subtract(
                context.subtract(context.get(context.use("last"), "day"), context.use("last_diff")),
                context.multiply(context.subtract(context.negate(nth()), constant(1)), constant(7)),
            ),
        ),
        context.return_(context.call("date_new", date_field("year"), date_field("month"), context.use("last_day"))),
    )


@function(
    "date_nth_weekday",
    [("date", DATE), ("nth", "i32"), ("weekday", WEEKDAY)],
    DATE,
    fallible=True,
    calls=["date_to_unix_epoch_day", "unix_epoch_day_nth_weekday"],
)
def date_nth_weekday(context):
    day = context.call("date_to_unix_epoch_day", context.parameter("date"))
    return context.return_(
        context.call("unix_epoch_day_nth_weekday", day, context.parameter("nth"), context.parameter("weekday"))
    )


@function(
    "date_checked_add_days",
    [("date", DATE), ("days", "i32")],
    DATE,
    fallible=True,
    calls=[
        "date_yesterday",
        "date_tomorrow",
        "date_to_unix_epoch_day",
        "unix_epoch_day_checked_add",
        "date_from_unix_epoch_day",
    ],
)
def date_checked_add_days(context):
    """jiff-core's `Date::checked_add` (days)."""
    constant = constant_of(context, "i32")

    def days():
        return context.parameter("days")

    day = context.call(
        "unix_epoch_day_checked_add", context.call("date_to_unix_epoch_day", context.parameter("date")), days()
    )
    return context.sequence(
        context.if_(context.equal(days(), constant(0)), context.return_(context.parameter("date"))),
        context.if_(
            context.equal(days(), constant(-1)),
            context.return_(context.call("date_yesterday", context.parameter("date"))),
        ),
        context.if_(
            context.equal(days(), constant(1)),
            context.return_(context.call("date_tomorrow", context.parameter("date"))),
        ),
        context.return_(context.call("date_from_unix_epoch_day", day)),
    )


@function(
    "date_checked_sub_days", [("date", DATE), ("days", "i32")], DATE, fallible=True, calls=["date_checked_add_days"]
)
def date_checked_sub_days(context):
    """jiff-core's `Date::checked_sub` (days)."""
    return context.sequence(
        context.if_(
            context.equal(context.parameter("days"), context.constant(I32_MIN, "i32")),
            context.fail_bounds("unix_epoch_days"),
        ),
        context.return_(
            context.call("date_checked_add_days", context.parameter("date"), context.negate(context.parameter("days")))
        ),
    )


@function(
    "date_since_days", [("date", DATE), ("other", DATE)], "i32", calls=["date_day_of_year", "date_to_unix_epoch_day"]
)
def date_since_days(context):
    """jiff-core's `Date::since`: the days from `other` to `date`."""

    def date_field(field):
        return context.get(context.parameter("date"), field)

    def other_field(field):
        return context.get(context.parameter("other"), field)

    def day_of_year(name):
        return context.wrap(context.call("date_day_of_year", context.parameter(name)), "i32")

    def unix_epoch_day(name):
        return context.call("date_to_unix_epoch_day", context.parameter(name))

    return context.sequence(
        context.if_(
            context.equal(date_field("year"), other_field("year")),
            context.sequence(
                context.if_(
                    context.equal(date_field("month"), other_field("month")),
                    context.return_(context.wrap(context.subtract(date_field("day"), other_field("day")), "i32")),
                ),
                context.return_(context.subtract(day_of_year("date"), day_of_year("other"))),
            ),
        ),
        context.return_(context.subtract(unix_epoch_day("date"), unix_epoch_day("other"))),
    )


@function("date_until_days", [("date", DATE), ("other", DATE)], "i32", calls=["date_since_days"])
def date_until_days(context):
    """jiff-core's `Date::until`: the days from `date` to `other`."""
    return context.return_(
        context.negate(context.call("date_since_days", context.parameter("date"), context.parameter("other")))
    )


# --- ISO 8601 week dates ---


@function("is_long_iso_week_year", [("year", "i16")], "bool", calls=["date_weekday", "is_leap_year"])
def is_long_iso_week_year(context):
    last = context.new(
        DATE, year=context.parameter("year"), month=context.constant(12, "i8"), day=context.constant(31, "i8")
    )
    return context.sequence(
        context.let("last_weekday", context.call("date_weekday", last)),
        context.let("leap", context.call("is_leap_year", context.parameter("year"))),
        context.return_(
            context.match(
                context.use("last_weekday"),
                [
                    (
                        weekday_name,
                        (
                            context.constant(weekday_name == "thursday", "bool")
                            if weekday_name != "friday"
                            else context.use("leap")
                        ),
                    )
                    for weekday_name in WEEKDAYS
                ],
            )
        ),
    )


@function("weeks_in_iso_week_year", [("year", "i16")], "i8", calls=["is_long_iso_week_year"])
def weeks_in_iso_week_year(context):
    return context.return_(
        context.if_(
            context.call("is_long_iso_week_year", context.parameter("year")),
            context.constant(53, "i8"),
            context.constant(52, "i8"),
        )
    )


@function(
    "iso_week_start_from_year",
    [("year", "i16")],
    "i32",
    calls=["date_to_unix_epoch_day", "unix_epoch_day_weekday", "weekday_since"],
)
def iso_week_start_from_year(context):
    """The Unix epoch day of the Monday starting the ISO week year `year` (the week holding January 4)."""
    january_fourth = context.new(
        DATE, year=context.parameter("year"), month=context.constant(1, "i8"), day=context.constant(4, "i8")
    )
    return context.sequence(
        context.let("day", context.call("date_to_unix_epoch_day", january_fourth)),
        context.let(
            "diff",
            context.call(
                "weekday_since",
                context.call("unix_epoch_day_weekday", context.use("day")),
                context.enum(WEEKDAY, "monday"),
            ),
        ),
        context.return_(context.subtract(context.use("day"), context.wrap(context.use("diff"), "i32"))),
    )


@function(
    "date_iso_week_date",
    [("date", DATE)],
    ISO_WEEK_DATE,
    calls=["date_to_unix_epoch_day", "iso_week_start_from_year", "unix_epoch_day_weekday"],
)
def date_iso_week_date(context):
    def date_field(field):
        return context.get(context.parameter("date"), field)

    constant_i16 = constant_of(context, "i16")
    return context.sequence(
        context.let("day", context.call("date_to_unix_epoch_day", context.parameter("date"))),
        context.let("year", date_field("year")),
        context.let("start", context.call("iso_week_start_from_year", context.use("year"))),
        context.if_(
            context.less(context.use("day"), context.use("start")),
            context.sequence(
                context.set(context.use("year"), context.subtract(context.use("year"), constant_i16(1))),
                context.set(context.use("start"), context.call("iso_week_start_from_year", context.use("year"))),
            ),
            context.if_(
                context.and_(
                    context.and_(
                        context.equal(date_field("month"), context.constant(12, "i8")),
                        context.greater_or_equal(date_field("day"), context.constant(29, "i8")),
                    ),
                    context.less(context.use("year"), constant_i16(YEAR_MAX)),
                ),
                context.sequence(
                    context.let(
                        "next",
                        context.call("iso_week_start_from_year", context.add(context.use("year"), constant_i16(1))),
                    ),
                    context.if_(
                        context.greater_or_equal(context.use("day"), context.use("next")),
                        context.sequence(
                            context.set(context.use("start"), context.use("next")),
                            context.set(context.use("year"), context.add(context.use("year"), constant_i16(1))),
                        ),
                    ),
                ),
            ),
        ),
        context.let(
            "week",
            context.wrap(
                context.add(
                    context.divide(
                        context.subtract(context.use("day"), context.use("start")), context.constant(7, "i32")
                    ),
                    context.constant(1, "i32"),
                ),
                "i8",
            ),
        ),
        context.return_(
            context.new(
                ISO_WEEK_DATE,
                year=context.use("year"),
                week=context.use("week"),
                weekday=context.call("unix_epoch_day_weekday", context.use("day")),
            )
        ),
    )


@function(
    "iso_week_date_to_unix_epoch_day",
    [("iso_week_date", ISO_WEEK_DATE)],
    "i32",
    calls=["iso_week_start_from_year", "weekday_to_monday_zero"],
)
def iso_week_date_to_unix_epoch_day(context):
    def iso_field(field):
        return context.get(context.parameter("iso_week_date"), field)

    week = context.multiply(
        context.subtract(context.wrap(iso_field("week"), "i32"), context.constant(1, "i32")), context.constant(7, "i32")
    )
    weekday = context.wrap(context.call("weekday_to_monday_zero", iso_field("weekday")), "i32")
    return context.return_(
        context.add(context.call("iso_week_start_from_year", iso_field("year")), context.add(week, weekday))
    )


@function(
    "date_from_iso_week_date",
    [("iso_week_date", ISO_WEEK_DATE)],
    DATE,
    calls=["iso_week_date_to_unix_epoch_day", "date_from_unix_epoch_day"],
)
def date_from_iso_week_date(context):
    return context.return_(
        context.call(
            "date_from_unix_epoch_day",
            context.call("iso_week_date_to_unix_epoch_day", context.parameter("iso_week_date")),
        )
    )


@function("iso_week_date_date", [("iso_week_date", ISO_WEEK_DATE)], DATE, calls=["date_from_iso_week_date"])
def iso_week_date_date(context):
    return context.return_(context.call("date_from_iso_week_date", context.parameter("iso_week_date")))


@function("iso_week_date_from_date", [("date", DATE)], ISO_WEEK_DATE, calls=["date_iso_week_date"])
def iso_week_date_from_date(context):
    return context.return_(context.call("date_iso_week_date", context.parameter("date")))


# (name, year, week, weekday) of the constant ISO week dates
ISO_WEEK_DATE_CONSTANTS = [
    ("iso_week_date_min", -9999, 1, "monday"),
    ("iso_week_date_max", 9999, 52, "friday"),
    ("iso_week_date_zero", 0, 1, "monday"),
]


def _iso_week_date_constant(name, year, week, weekday):
    @function(name, [], ISO_WEEK_DATE)
    def constant(context):
        return context.return_(
            context.new(
                ISO_WEEK_DATE,
                year=context.constant(year, "i16"),
                week=context.constant(week, "i8"),
                weekday=context.enum(WEEKDAY, weekday),
            )
        )


for _constant in ISO_WEEK_DATE_CONSTANTS:
    _iso_week_date_constant(*_constant)


@function(
    "iso_week_date_new",
    [("year", "i16"), ("week", "i8"), ("weekday", WEEKDAY)],
    ISO_WEEK_DATE,
    fallible=True,
    calls=["is_long_iso_week_year", "weekday_to_monday_zero"],
)
def iso_week_date_new(context):
    year, week = (lambda: context.parameter("year")), (lambda: context.parameter("week"))
    return context.sequence(
        context.let("year_i64", i64_of(context, year())),
        context.check("year_i64", "iso_year"),
        context.let("week_i64", i64_of(context, week())),
        context.check("week_i64", "iso_week"),
        context.if_(
            context.and_(
                context.equal(week(), context.constant(53, "i8")),
                context.not_(context.call("is_long_iso_week_year", year())),
            ),
            context.fail_bounds("iso_week"),
        ),
        context.if_(
            context.and_(
                context.and_(
                    context.equal(year(), context.constant(YEAR_MAX, "i16")),
                    context.equal(week(), context.constant(52, "i8")),
                ),
                context.greater(
                    context.call("weekday_to_monday_zero", context.parameter("weekday")), context.constant(4, "i8")
                ),
            ),
            context.fail_bounds("weekday_monday_one"),
        ),
        context.return_(context.new(ISO_WEEK_DATE, year=year(), week=week(), weekday=context.parameter("weekday"))),
    )


def _iso_with(context, week=None, weekday=None, year=None):
    """The ISO week date parameter `iso_week_date` with fields replaced (expressions; None keeps it)."""

    def iso_field(field):
        return context.get(context.parameter("iso_week_date"), field)

    given = {"year": year, "week": week, "weekday": weekday}
    return context.new(
        ISO_WEEK_DATE, **{name: iso_field(name) if value is None else value for name, value in given.items()}
    )


@function("iso_week_date_first_of_week", [("iso_week_date", ISO_WEEK_DATE)], ISO_WEEK_DATE, fallible=True)
def iso_week_date_first_of_week(context):
    return context.return_(_iso_with(context, weekday=context.enum(WEEKDAY, "monday")))


@function(
    "iso_week_date_last_of_week",
    [("iso_week_date", ISO_WEEK_DATE)],
    ISO_WEEK_DATE,
    fallible=True,
    calls=["iso_week_date_new"],
)
def iso_week_date_last_of_week(context):
    def iso_field(field):
        return context.get(context.parameter("iso_week_date"), field)

    return context.return_(
        context.call("iso_week_date_new", iso_field("year"), iso_field("week"), context.enum(WEEKDAY, "sunday"))
    )


@function("iso_week_date_first_of_year", [("iso_week_date", ISO_WEEK_DATE)], ISO_WEEK_DATE, fallible=True)
def iso_week_date_first_of_year(context):
    return context.return_(_iso_with(context, week=context.constant(1, "i8"), weekday=context.enum(WEEKDAY, "monday")))


@function(
    "iso_week_date_last_of_year",
    [("iso_week_date", ISO_WEEK_DATE)],
    ISO_WEEK_DATE,
    fallible=True,
    calls=["iso_week_date_new", "weeks_in_iso_week_year"],
)
def iso_week_date_last_of_year(context):
    def year():
        return context.get(context.parameter("iso_week_date"), "year")

    weeks = context.call("weeks_in_iso_week_year", year())
    return context.return_(context.call("iso_week_date_new", year(), weeks, context.enum(WEEKDAY, "sunday")))


@function("iso_week_date_days_in_year", [("iso_week_date", ISO_WEEK_DATE)], "i16", calls=["is_long_iso_week_year"])
def iso_week_date_days_in_year(context):
    long = context.call("is_long_iso_week_year", context.get(context.parameter("iso_week_date"), "year"))
    return context.return_(context.if_(long, context.constant(371, "i16"), context.constant(364, "i16")))


@function("iso_week_date_weeks_in_year", [("iso_week_date", ISO_WEEK_DATE)], "i8", calls=["weeks_in_iso_week_year"])
def iso_week_date_weeks_in_year(context):
    return context.return_(
        context.call("weeks_in_iso_week_year", context.get(context.parameter("iso_week_date"), "year"))
    )


@function("iso_week_date_in_long_year", [("iso_week_date", ISO_WEEK_DATE)], "bool", calls=["is_long_iso_week_year"])
def iso_week_date_in_long_year(context):
    return context.return_(
        context.call("is_long_iso_week_year", context.get(context.parameter("iso_week_date"), "year"))
    )


@function(
    "iso_week_date_tomorrow",
    [("iso_week_date", ISO_WEEK_DATE)],
    ISO_WEEK_DATE,
    fallible=True,
    calls=["weeks_in_iso_week_year", "weekday_next"],
)
def iso_week_date_tomorrow(context):
    def iso_field(field):
        return context.get(context.parameter("iso_week_date"), field)

    def weekday_is(weekday_name):
        return is_variant(context, iso_field("weekday"), WEEKDAYS, [weekday_name])

    constant_i8 = constant_of(context, "i8")
    at_max = context.and_(
        context.and_(
            context.equal(iso_field("year"), context.constant(YEAR_MAX, "i16")),
            context.equal(iso_field("week"), constant_i8(52)),
        ),
        weekday_is("friday"),
    )

    def monday():
        return context.enum(WEEKDAY, "monday")

    return context.sequence(
        context.if_(at_max, context.fail_bounds("iso_year")),
        context.if_(
            weekday_is("sunday"),
            context.sequence(
                context.if_(
                    context.and_(
                        context.greater_or_equal(iso_field("week"), constant_i8(52)),
                        context.equal(iso_field("week"), context.call("weeks_in_iso_week_year", iso_field("year"))),
                    ),
                    context.return_(
                        _iso_with(
                            context,
                            year=context.add(iso_field("year"), context.constant(1, "i16")),
                            week=constant_i8(1),
                            weekday=monday(),
                        )
                    ),
                ),
                context.return_(
                    _iso_with(context, week=context.add(iso_field("week"), constant_i8(1)), weekday=monday())
                ),
            ),
        ),
        context.return_(_iso_with(context, weekday=context.call("weekday_next", iso_field("weekday")))),
    )


@function(
    "iso_week_date_yesterday",
    [("iso_week_date", ISO_WEEK_DATE)],
    ISO_WEEK_DATE,
    fallible=True,
    calls=["weeks_in_iso_week_year", "weekday_previous"],
)
def iso_week_date_yesterday(context):
    def iso_field(field):
        return context.get(context.parameter("iso_week_date"), field)

    constant_i8 = constant_of(context, "i8")

    def sunday():
        return context.enum(WEEKDAY, "sunday")

    return context.sequence(
        context.if_(
            is_variant(context, iso_field("weekday"), WEEKDAYS, ["monday"]),
            context.sequence(
                context.if_(
                    context.equal(iso_field("week"), constant_i8(1)),
                    context.sequence(
                        context.let(
                            "year_i64", context.subtract(i64_of(context, iso_field("year")), context.constant(1, "i64"))
                        ),
                        context.check("year_i64", "iso_year"),
                        context.let("year", context.wrap(context.use("year_i64"), "i16")),
                        context.return_(
                            context.new(
                                ISO_WEEK_DATE,
                                year=context.use("year"),
                                week=context.call("weeks_in_iso_week_year", context.use("year")),
                                weekday=sunday(),
                            )
                        ),
                    ),
                ),
                context.return_(
                    _iso_with(context, week=context.subtract(iso_field("week"), constant_i8(1)), weekday=sunday())
                ),
            ),
        ),
        context.return_(_iso_with(context, weekday=context.call("weekday_previous", iso_field("weekday")))),
    )


# --- DateWith (jiff's `Date::with()` builder) ---


def _date_with_builder(context, original, **fields):
    """A `date_with_builder` from `original` (an expression) with fields given (expressions) or reset."""
    out = {
        "year": lambda: context.none(OPTION_YEAR),
        "month": lambda: context.none(OPTION_I8),
        "day": lambda: context.none(OPTION_DAY),
    }
    values = {name: fields[name] if name in fields else make() for name, make in out.items()}
    return context.new(DATE_WITH, original=original, **values)


def builder_keep(context, struct_name, param, **fields):
    """The builder parameter `param` (of the struct `struct_name`) with fields replaced (expressions)."""
    struct_declaration = struct_named(struct_name)
    return context.new(
        struct_name,
        **{
            name: fields[name] if name in fields else context.get(context.parameter(param), name)
            for name, _ in struct_declaration.fields
        },
    )


@function("date_with", [("date", DATE)], DATE_WITH)
def date_with(context):
    return context.return_(_date_with_builder(context, context.parameter("date")))


def _day(context, kind, value):
    return context.some(OPTION_DAY, context.enum(DATE_WITH_DAY, kind, value))


# (setter name, its parameters (name, ty), the builder's fields it sets from them (field: thunk over c))
DATE_WITH_SETTERS = [
    (
        "year",
        [("year", "i16")],
        {
            "year": lambda context: context.some(
                OPTION_YEAR, context.enum(DATE_WITH_YEAR, "jiff", context.parameter("year"))
            )
        },
    ),
    (
        "era_year",
        [("year", "i16"), ("era", ERA)],
        {
            "year": lambda context: context.some(
                OPTION_YEAR,
                context.enum(
                    DATE_WITH_YEAR,
                    "era_year",
                    context.new(ERA_YEAR, year=context.parameter("year"), era=context.parameter("era")),
                ),
            )
        },
    ),
    ("month", [("month", "i8")], {"month": lambda context: context.some(OPTION_I8, context.parameter("month"))}),
    ("day", [("day", "i8")], {"day": lambda context: _day(context, "of_month", context.parameter("day"))}),
    ("day_of_year", [("day", "i16")], {"day": lambda context: _day(context, "of_year", context.parameter("day"))}),
    (
        "day_of_year_no_leap",
        [("day", "i16")],
        {"day": lambda context: _day(context, "of_year_no_leap", context.parameter("day"))},
    ),
]


def builder_setter(name, struct_name, params, fields, calls=()):
    """Registers the setter `name` of the builder struct `struct_name` (its parameter `builder`, then `params`)."""

    @function(name, [("builder", struct_name)] + params, struct_name, calls=calls)
    def setter(context):
        return context.return_(
            builder_keep(context, struct_name, "builder", **{name: make(context) for name, make in fields.items()})
        )


for _name, _params, _fields in DATE_WITH_SETTERS:
    builder_setter("date_with_" + _name, DATE_WITH, _params, _fields)


@function(
    "date_with_build",
    [("builder", DATE_WITH)],
    DATE,
    fallible=True,
    calls=["date_from_day_of_year", "date_from_day_of_year_no_leap", "date_new"],
)
def date_with_build(context):
    def builder_field(field):
        return context.get(context.parameter("builder"), field)

    def original_field(field):
        return context.get(context.parameter("builder"), "original", field)

    def set_year(bound, value):
        """Checks the i64 local `year_i64` (the given year) against `bound`, then sets `year` to `value`."""
        return context.sequence(context.check("year_i64", bound), context.set(context.use("year"), value))

    def era_year():
        """The year of the era year bound as `year_value` (BCE 1 is year 0)."""

        def given():
            return context.get(context.use("year_value"), "year")

        return context.sequence(
            context.let("year_i64", i64_of(context, given())),
            context.match(
                context.get(context.use("year_value"), "era"),
                [
                    ("ce", set_year("year_ce", given())),
                    ("bce", set_year("year_bce", context.add(context.negate(given()), context.constant(1, "i16")))),
                ],
            ),
        )

    year = context.match(
        context.use("year_setting"),
        [
            (
                "jiff",
                context.sequence(
                    context.let("year_i64", i64_of(context, context.use("year_value"))),
                    set_year("year", context.use("year_value")),
                ),
            ),
            ("era_year", era_year()),
        ],
        bind="year_value",
    )

    def day_of_year(name):
        return context.return_(context.call(name, context.use("year"), context.use("day_value")))

    day = context.match(
        context.use("day_setting"),
        [
            (
                "of_month",
                context.sequence(
                    context.let("day_i64", i64_of(context, context.use("day_value"))),
                    context.check("day_i64", "day"),
                    context.set(context.use("day"), context.use("day_value")),
                ),
            ),
            ("of_year", day_of_year("date_from_day_of_year")),
            ("of_year_no_leap", day_of_year("date_from_day_of_year_no_leap")),
        ],
        bind="day_value",
    )
    month = context.sequence(
        context.let("month_i64", i64_of(context, context.use("month_value"))),
        context.check("month_i64", "month"),
        context.set(context.use("month"), context.use("month_value")),
    )
    return context.sequence(
        context.let("year", original_field("year")),
        context.match(builder_field("year"), [("some", year), ("none", context.sequence())], bind="year_setting"),
        context.let("month", original_field("month")),
        context.match(builder_field("month"), [("some", month), ("none", context.sequence())], bind="month_value"),
        context.let("day", original_field("day")),
        context.match(builder_field("day"), [("some", day), ("none", context.sequence())], bind="day_setting"),
        context.return_(context.call("date_new", context.use("year"), context.use("month"), context.use("day"))),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function_name, *args):
    CASES.append(Case(function_name, list(args)))


def date(year, month, day):
    return {"year": year, "month": month, "day": day}


def iso(year, week, weekday):
    return {"year": year, "week": week, "weekday": weekday}


# an option's JSON value `None`
NONE = {"none": None}


def date_with_value(original, **set_):
    """A `date_with_builder` JSON value: `original` with the setters `set_` applied (`year`, `era_year` (year,
    era), `month`, `day`, `day_of_year`, `day_of_year_no_leap`)."""
    out = {"original": original, "year": NONE, "month": NONE, "day": NONE}
    if "year" in set_:
        out["year"] = {"some": {"jiff": set_["year"]}}
    if "era_year" in set_:
        out["year"] = {"some": {"era_year": {"year": set_["era_year"][0], "era": set_["era_year"][1]}}}
    if "month" in set_:
        out["month"] = {"some": set_["month"]}
    for kind in ["day", "day_of_year", "day_of_year_no_leap"]:
        if kind in set_:
            out["day"] = {"some": {{"day": "of_month"}.get(kind, kind[4:]): set_[kind]}}
    return out


LEAPS = [-400, -104, -4, 0, 1904, 2000, 2004, 2024]
NOT_LEAPS = [-401, -100, -1, 1900, 1999, 2001, 2002, 2003]

for year in LEAPS + NOT_LEAPS + [-9999, 9999]:
    case("is_leap_year", year)
    case("days_in_year", year)
for year in [2001, 2024, 1900, 2000, -9999]:
    for month in range(1, 13):
        case("days_in_month", year, month)

for args in [
    (2024, 2, 29),
    (2023, 2, 29),
    (2023, 2, 28),
    (2023, 4, 31),
    (2023, 4, 30),
    (2023, 13, 1),
    (2023, 0, 1),
    (2023, 1, 0),
    (2023, 1, 32),
    (10000, 1, 1),
    (-10000, 1, 1),
    (9999, 12, 31),
    (-9999, 1, 1),
    (1970, 1, 1),
    (0, 2, 29),
    (-1, 2, 29),
]:
    case("date_new", *args)
for args in [(2023, 2, 31), (2024, 2, 31), (2023, 4, 31), (2023, 1, 0), (10000, 1, 1), (2023, 13, 1), (2023, 1, 15)]:
    case("date_new_constrain", *args)
case("date_new_constrain", 2023, 6, 40)

DATES = [
    date(1970, 1, 1),
    date(1969, 12, 31),
    date(2024, 2, 29),
    date(2000, 3, 1),
    date(1900, 2, 28),
    date(-9999, 1, 1),
    date(9999, 12, 31),
    date(0, 1, 1),
    date(-1, 12, 31),
    date(1600, 3, 1),
    date(2023, 12, 31),
    date(2025, 7, 4),
]
EDGE_DATES = [
    date(2024, 2, 28),
    date(2023, 2, 28),
    date(2023, 1, 1),
    date(2024, 3, 1),
    date(2023, 3, 1),
    date(2023, 4, 30),
    date(2024, 12, 31),
    date(2021, 1, 1),
    date(2021, 1, 3),
    date(2021, 1, 4),
    date(2020, 12, 31),
    date(2024, 12, 30),
    date(2019, 12, 30),
    date(9999, 12, 30),
    date(-9999, 1, 2),
]
for case_date in DATES:
    case("date_to_unix_epoch_day", case_date)
    case("date_weekday", case_date)
for case_date in DATES + EDGE_DATES:
    for function_name in [
        "date_era_year",
        "date_day_of_year",
        "date_day_of_year_no_leap",
        "date_first_of_month",
        "date_last_of_month",
        "date_days_in_month",
        "date_first_of_year",
        "date_last_of_year",
        "date_days_in_year",
        "date_in_leap_year",
        "date_tomorrow",
        "date_yesterday",
        "date_iso_week_date",
        "iso_week_date_from_date",
    ]:
        case(function_name, case_date)
for name, _, _, _ in DATE_CONSTANTS + ISO_WEEK_DATE_CONSTANTS:
    case(name)

for day in [0, -1, 1, 19782, -4371587, 2932896, 2932897 - 1, -719528, 11016, -141427, 60, 365, 366, -366]:
    case("date_from_unix_epoch_day", day)
    case("unix_epoch_day_weekday", day)
UNIX_EPOCH_DAY_BOUND = (-4371587, 2932896)  # the Unix epoch days bound
for day, days in [
    (0, 1),
    (0, -1),
    (UNIX_EPOCH_DAY_BOUND[1], 1),
    (UNIX_EPOCH_DAY_BOUND[0], -1),
    (UNIX_EPOCH_DAY_BOUND[0], 2**31 - 1),
    (UNIX_EPOCH_DAY_BOUND[1], -(2**31)),
    (5, -10),
]:
    case("unix_epoch_day_checked_add", day, days)
for day, nth, weekday in [
    (0, 1, "thursday"),
    (0, 1, "friday"),
    (0, -1, "thursday"),
    (0, -1, "wednesday"),
    (0, 0, "monday"),
]:
    case("unix_epoch_day_nth_weekday", day, nth, weekday)
for day, nth, weekday in [
    (UNIX_EPOCH_DAY_BOUND[1], 1, "saturday"),
    (UNIX_EPOCH_DAY_BOUND[0], -1, "sunday"),
    (100, 1043497, "monday"),
    (100, 1043498, "monday"),
]:
    case("unix_epoch_day_nth_weekday", day, nth, weekday)

for year, day_of_year in [
    (2023, 1),
    (2023, 365),
    (2023, 366),
    (2024, 366),
    (2024, 60),
    (9999, 365),
    (9999, 366),
    (-9999, 1),
]:
    case("date_from_day_of_year", year, day_of_year)
for year, day_of_year in [(10000, 1), (2023, 0), (2023, 367), (0, 366), (-1, 366), (-10000, 400)]:
    case("date_from_day_of_year", year, day_of_year)
for year, day_of_year in [
    (2024, 59),
    (2024, 60),
    (2024, 365),
    (2023, 60),
    (2023, 365),
    (2023, 366),
    (2023, 0),
    (-10000, 1),
]:
    case("date_from_day_of_year_no_leap", year, day_of_year)
case("date_from_day_of_year_no_leap", 9999, 365)

for offset in range(-1, 9):
    for name, _, _ in OFFSETS:
        case("weekday_from_" + name, offset)
for weekday in WEEKDAYS:
    for name, _, _ in OFFSETS:
        case("weekday_to_" + name, weekday)
    case("weekday_next", weekday)
    case("weekday_previous", weekday)
    for other in ["monday", "thursday", "sunday"]:
        case("weekday_since", weekday, other)
        case("weekday_until", weekday, other)
for weekday in ["monday", "thursday", "sunday"]:
    for days in [0, 1, -1, 6, 7, 8, -7, -8, 13, -13, 2**53, -(2**53), 1000000007]:
        case("weekday_wrapping_add", weekday, days)
        case("weekday_wrapping_sub", weekday, days)

for case_date in [date(2024, 3, 15), date(2024, 2, 1)]:
    for nth in [-6, -5, -4, -1, 0, 1, 4, 5, 6]:
        for weekday in ["monday", "thursday", "friday", "sunday"]:
            case("date_nth_weekday_of_month", case_date, nth, weekday)
for case_date, nth, weekday in [
    (date(2024, 3, 15), -2, "monday"),
    (date(2024, 3, 15), -1, "friday"),
    (date(2024, 3, 15), 1, "friday"),
    (date(2024, 3, 15), 2, "sunday"),
    (date(2024, 3, 15), 52, "monday"),
    (date(2024, 3, 15), 400000, "monday"),
    (date(2024, 3, 15), -400000, "monday"),
    (date(2024, 3, 15), 1043497, "monday"),
    (date(2024, 3, 15), 1043498, "monday"),
    (date(2024, 3, 15), -1043498, "monday"),
    (date(2024, 3, 15), 0, "monday"),
    (date(9999, 12, 25), 1, "friday"),
    (date(9999, 12, 25), 2, "friday"),
    (date(-9999, 1, 5), -1, "monday"),
    (date(-9999, 1, 5), -2, "monday"),
]:
    case("date_nth_weekday", case_date, nth, weekday)

for days in [0, 1, -1, 2, -2, 365, -365, 1000000, -1000000, 3000000, -3000000, -(2**31), 2**31 - 1]:
    case("date_checked_add_days", date(2024, 2, 28), days)
for case_date, days in [
    (date(9999, 12, 31), 1),
    (date(9999, 12, 31), 2),
    (date(-9999, 1, 1), -1),
    (date(-9999, 1, 1), -2),
]:
    case("date_checked_add_days", case_date, days)
for days in [0, 1, -1, 2, -(2**31), 2**31 - 1, 3000000]:
    case("date_checked_sub_days", date(2024, 2, 28), days)
for first, second in [
    (date(2024, 3, 15), date(2024, 3, 1)),
    (date(2024, 3, 15), date(2024, 1, 1)),
    (date(2024, 3, 15), date(2023, 3, 15)),
    (date(-9999, 1, 1), date(9999, 12, 31)),
    (date(2024, 3, 15), date(2024, 3, 15)),
]:
    case("date_since_days", first, second)
    case("date_since_days", second, first)
    case("date_until_days", first, second)

ISO_YEARS = [2004, 2009, 2015, 2020, 2021, 2023, 2026, -9999, 9999, 0, 1, -1]
for year in ISO_YEARS:
    case("is_long_iso_week_year", year)
    case("weeks_in_iso_week_year", year)
    case("iso_week_start_from_year", year)

ISO_WEEK_DATES = [
    iso(2020, 53, "sunday"),
    iso(2020, 53, "thursday"),
    iso(2021, 1, "monday"),
    iso(2021, 10, "sunday"),
    iso(2021, 10, "monday"),
    iso(2021, 52, "sunday"),
    iso(9999, 52, "friday"),
    iso(9999, 52, "thursday"),
    iso(9999, 1, "monday"),
    iso(-9999, 1, "monday"),
    iso(-9999, 1, "tuesday"),
    iso(0, 1, "monday"),
    iso(1970, 1, "thursday"),
]
for iso_week_date in ISO_WEEK_DATES:
    for function_name in [
        "iso_week_date_to_unix_epoch_day",
        "date_from_iso_week_date",
        "iso_week_date_date",
        "iso_week_date_first_of_week",
        "iso_week_date_last_of_week",
        "iso_week_date_first_of_year",
        "iso_week_date_last_of_year",
        "iso_week_date_days_in_year",
        "iso_week_date_weeks_in_year",
        "iso_week_date_in_long_year",
        "iso_week_date_tomorrow",
        "iso_week_date_yesterday",
    ]:
        case(function_name, iso_week_date)
for args in [
    (2020, 53, "thursday"),
    (2021, 53, "monday"),
    (9999, 52, "friday"),
    (9999, 52, "saturday"),
    (9999, 53, "monday"),
    (10000, 1, "monday"),
    (2021, 0, "monday"),
    (2021, 54, "monday"),
    (-9999, 1, "monday"),
    (-10000, 1, "monday"),
    (2026, 53, "sunday"),
]:
    case("iso_week_date_new", *args)

DATE_WITH_BASE = date(2024, 3, 15)
for case_date in [DATE_WITH_BASE, date(-9999, 1, 1), date(2023, 2, 28)]:
    case("date_with", case_date)
for name, args in [
    ("year", [2023]),
    ("era_year", [5, "bce"]),
    ("era_year", [2000, "ce"]),
    ("month", [2]),
    ("day", [31]),
    ("day_of_year", [100]),
    ("day_of_year_no_leap", [100]),
]:
    case("date_with_" + name, date_with_value(DATE_WITH_BASE), *args)
case("date_with_year", date_with_value(DATE_WITH_BASE, era_year=(5, "bce")), 7)
case("date_with_day", date_with_value(DATE_WITH_BASE, day_of_year=40), 7)
for set_ in [
    {},
    {"year": 2023},
    {"year": 10000},
    {"era_year": (5, "bce")},
    {"era_year": (0, "bce")},
    {"era_year": (10000, "bce")},
    {"era_year": (10001, "bce")},
    {"era_year": (0, "ce")},
    {"era_year": (9999, "ce")},
    {"era_year": (10000, "ce")},
    {"month": 2, "day": 30},
    {"month": 13},
    {"month": 4, "day": 31},
    {"day": 0},
    {"day": 32},
    {"day_of_year": 60},
    {"year": 2023, "day_of_year": 366},
    {"year": 2023, "day_of_year_no_leap": 60},
    {"day_of_year_no_leap": 60},
    {"day_of_year": 0},
    {"year": 10000, "day_of_year": 1},
    {"month": 13, "day_of_year": 1},
]:
    case("date_with_build", date_with_value(DATE_WITH_BASE, **set_))
case("date_with_build", date_with_value(date(2024, 2, 29), year=2023))
case("date_with_build", date_with_value(date(2024, 1, 31), month=2))


# --- the oracle: each function as a Rust expression over the case's arguments (oracle.py) ---


def jiff_date(argument):
    return "jiff::civil::Date::new({a[year]}, {a[month]}, {a[day]}).unwrap()".format(a=argument)


def _jiff_iso(argument):
    weekday = argument["weekday"].capitalize()
    return "jiff::civil::ISOWeekDate::new({}, {}, jiff::civil::Weekday::{}).unwrap()".format(
        argument["year"], argument["week"], weekday
    )


def _era(era):
    return "jiff::civil::Era::" + era.upper()


def date_with_setters(builder_value):
    """The Rust `DateWith` setter calls of the `date_with_builder` JSON value `builder_value`."""
    out = ""
    if "some" in builder_value["year"]:
        ((kind, value),) = builder_value["year"]["some"].items()
        if kind == "jiff":
            out += ".year({})".format(value)
        else:
            out += ".era_year({}, {})".format(value["year"], _era(value["era"]))
    if "some" in builder_value["month"]:
        out += ".month({})".format(builder_value["month"]["some"])
    if "some" in builder_value["day"]:
        ((kind, value),) = builder_value["day"]["some"].items()
        out += "." + {"of_month": "day"}.get(kind, "day_" + kind) + "({})".format(value)
    return out


def _jiff_date_with(builder_value):
    return jiff_date(builder_value["original"]) + ".with()" + date_with_setters(builder_value)


ORACLE = {
    "is_leap_year": "jiff_core::civil::is_leap_year({a0})",
    "days_in_year": "jiff_core::civil::days_in_year({a0})",
    "days_in_month": "jiff_core::civil::days_in_month({a0}, {a1})",
    "date_new": "jiff::civil::Date::new({a0}, {a1}, {a2})",
    "date_new_constrain": "jiff_core::civil::Date::new_constrain({a0}, {a1}, {a2})",
    "date_to_unix_epoch_day": "jd({D0}).to_unix_epoch_day().day()",
    "date_from_unix_epoch_day": "jiff_core::civil::UnixEpochDay::new({a0}).unwrap().to_date()",
    "unix_epoch_day_weekday": "jiff_core::civil::UnixEpochDay::new({a0}).unwrap().weekday()",
    "unix_epoch_day_checked_add": "jiff_core::civil::UnixEpochDay::new({a0}).unwrap().checked_add({a1})"
    ".map(|d| d.day())",
    "unix_epoch_day_nth_weekday": "jiff_core::civil::UnixEpochDay::new({a0}).unwrap()"
    ".nth_weekday({a1}, jw(jiff::civil::Weekday::{W2}))",
    "date_weekday": "{D0}.weekday()",
    "date_min": "jiff::civil::Date::MIN",
    "date_max": "jiff::civil::Date::MAX",
    "date_zero": "jiff::civil::Date::ZERO",
    "date_from_day_of_year": "jiff::civil::Date::MIN.with().year({a0}).day_of_year({a1}).build()",
    "date_from_day_of_year_no_leap": "jiff::civil::Date::MIN.with().year({a0}).day_of_year_no_leap({a1}).build()",
    "date_era_year": "{D0}.era_year()",
    "date_day_of_year": "{D0}.day_of_year()",
    "date_day_of_year_no_leap": "{D0}.day_of_year_no_leap()",
    "date_first_of_month": "{D0}.first_of_month()",
    "date_last_of_month": "{D0}.last_of_month()",
    "date_days_in_month": "{D0}.days_in_month()",
    "date_first_of_year": "{D0}.first_of_year()",
    "date_last_of_year": "{D0}.last_of_year()",
    "date_days_in_year": "{D0}.days_in_year()",
    "date_in_leap_year": "{D0}.in_leap_year()",
    "date_tomorrow": "{D0}.tomorrow()",
    "date_yesterday": "{D0}.yesterday()",
    "date_nth_weekday_of_month": "{D0}.nth_weekday_of_month({a1}, jiff::civil::Weekday::{W2})",
    "date_nth_weekday": "{D0}.nth_weekday({a1}, jiff::civil::Weekday::{W2})",
    "date_checked_add_days": "jd({D0}).checked_add({a1})",
    "date_checked_sub_days": "jd({D0}).checked_sub({a1})",
    "date_since_days": "jd({D0}).since(jd({D1}))",
    "date_until_days": "jd({D0}).until(jd({D1}))",
    "date_iso_week_date": "{D0}.iso_week_date()",
    "is_long_iso_week_year": "jiff::civil::ISOWeekDate::new({a0}, 1, jiff::civil::Weekday::Monday).unwrap()"
    ".in_long_year()",
    "weeks_in_iso_week_year": "jiff::civil::ISOWeekDate::new({a0}, 1, jiff::civil::Weekday::Monday).unwrap()"
    ".weeks_in_year()",
    "iso_week_start_from_year": "jd(jiff::civil::ISOWeekDate::new({a0}, 1, jiff::civil::Weekday::Monday).unwrap()"
    ".date()).to_unix_epoch_day().day()",
    "iso_week_date_to_unix_epoch_day": "jd({I0}.date()).to_unix_epoch_day().day()",
    "date_from_iso_week_date": "jiff::civil::Date::from_iso_week_date({I0})",
    "iso_week_date_date": "{I0}.date()",
    "iso_week_date_from_date": "jiff::civil::ISOWeekDate::from_date({D0})",
    "iso_week_date_min": "jiff::civil::ISOWeekDate::MIN",
    "iso_week_date_max": "jiff::civil::ISOWeekDate::MAX",
    "iso_week_date_zero": "jiff::civil::ISOWeekDate::ZERO",
    "iso_week_date_new": "jiff::civil::ISOWeekDate::new({a0}, {a1}, jiff::civil::Weekday::{W2})",
    "iso_week_date_first_of_week": "{I0}.first_of_week()",
    "iso_week_date_last_of_week": "{I0}.last_of_week()",
    "iso_week_date_first_of_year": "{I0}.first_of_year()",
    "iso_week_date_last_of_year": "{I0}.last_of_year()",
    "iso_week_date_days_in_year": "{I0}.days_in_year()",
    "iso_week_date_weeks_in_year": "{I0}.weeks_in_year()",
    "iso_week_date_in_long_year": "{I0}.in_long_year()",
    "iso_week_date_tomorrow": "{I0}.tomorrow()",
    "iso_week_date_yesterday": "{I0}.yesterday()",
    "date_with": "{D0}.with()",
    "date_with_year": "{DW0}.year({a1})",
    "date_with_era_year": "{DW0}.era_year({a1}, jiff::civil::Era::{E2})",
    "date_with_month": "{DW0}.month({a1})",
    "date_with_day": "{DW0}.day({a1})",
    "date_with_day_of_year": "{DW0}.day_of_year({a1})",
    "date_with_day_of_year_no_leap": "{DW0}.day_of_year_no_leap({a1})",
    "date_with_build": "{DW0}.build()",
}
for _name, _, _ in OFFSETS:
    ORACLE["weekday_from_" + _name] = "jiff::civil::Weekday::from_" + _name + "_offset({a0})"
    ORACLE["weekday_to_" + _name] = "jiff::civil::Weekday::{W0}.to_" + _name + "_offset()"
for _name in ["next", "previous"]:
    ORACLE["weekday_" + _name] = "jiff::civil::Weekday::{W0}." + _name + "()"
for _name in ["since", "until"]:
    ORACLE["weekday_" + _name] = "jiff::civil::Weekday::{W0}." + _name + "(jiff::civil::Weekday::{W1})"
for _name in ["wrapping_add", "wrapping_sub"]:
    ORACLE["weekday_" + _name] = "jiff::civil::Weekday::{W0}." + _name + "({a1}i64)"


# Struct arguments as Rust values: (field prefix, the Rust value of the argument's JSON value); `D<i>` is the
# i-th argument's.
ORACLE_ARGS = {
    "date": ("D", jiff_date),
    "iso_week_date": ("I", _jiff_iso),
    "date_with_builder": ("DW", _jiff_date_with),
}

# Enum arguments as Rust variant names: (field prefix, {variant: Rust name}).
ORACLE_ENUM_ARGS = {
    WEEKDAY: ("W", {weekday_name: weekday_name.capitalize() for weekday_name in WEEKDAYS}),
    ERA: ("E", {"bce": "BCE", "ce": "CE"}),
}

# Rust `Out` impls (oracle.py's trait printing a value as the JSON of its spec type) and helpers: `jd`/`jw` (a jiff
# date/weekday as jiff-core's), `dbg_field` (a field's text in a derived `Debug`: jiff's builders have no
# accessors, so their state is read from it), `date_with_json` (a `DateWith`'s `Debug` text as a
# `date_with_builder`).
ORACLE_OUT = """
fn jd(d: jiff::civil::Date) -> jiff_core::civil::Date {
    jiff_core::civil::Date::new(d.year(), d.month(), d.day()).unwrap()
}

fn jw(w: jiff::civil::Weekday) -> jiff_core::civil::Weekday {
    jiff_core::civil::Weekday::from_monday_one_offset(w.to_monday_one_offset()).unwrap()
}

fn dbg_field<'a>(s: &'a str, name: &str) -> &'a str {
    let key = format!(" {}: ", name);
    let rest = &s[s.find(&key).unwrap() + key.len()..];
    let mut depth = 0;
    for (i, ch) in rest.char_indices() {
        match ch {
            '(' | '{' => depth += 1,
            ')' | '}' if depth == 0 => return rest[..i].trim_end(),
            ')' | '}' => depth -= 1,
            ',' if depth == 0 => return &rest[..i],
            _ => {}
        }
    }
    rest
}

fn dbg_some(v: &str) -> Option<&str> {
    v.strip_prefix("Some(").map(|r| &r[..r.len() - 1])
}

fn dbg_tagged(v: &str) -> (&str, &str) {
    let (tag, rest) = v.split_once('(').unwrap();
    (tag, &rest[..rest.len() - 1])
}

const NONE: &str = "{\\"none\\":null}";

// the option JSON `{"some": {"<variant>": <payload>}}` of an enum's variant carrying `payload` (JSON text)
fn some_variant(variant: &str, payload: &str) -> String {
    format!("{{\\"some\\":{{\\"{}\\":{}}}}}", variant, payload)
}

// a `Debug` `Option` of an int as its option JSON
fn dbg_option(v: &str) -> String {
    match dbg_some(v) {
        None => NONE.to_string(),
        Some(n) => format!("{{\\"some\\":{}}}", n),
    }
}

fn date_with_json(s: &str) -> String {
    let original: jiff::civil::Date = dbg_field(s, "original").parse().unwrap();
    let year = match dbg_some(dbg_field(s, "year")) {
        None => NONE.to_string(),
        Some(v) => match dbg_tagged(v) {
            ("Jiff", n) => some_variant("jiff", n),
            ("EraYear", n) => {
                let (n, e) = n.split_once(", ").unwrap();
                let era = if e == "CE" { "ce" } else { "bce" };
                some_variant("era_year", &format!("{{\\"year\\":{},\\"era\\":\\"{}\\"}}", n, era))
            }
            other => panic!("DateWith year {:?}", other),
        },
    };
    let month = dbg_option(dbg_field(s, "month"));
    let day = match dbg_some(dbg_field(s, "day")) {
        None => NONE.to_string(),
        Some(v) => match dbg_tagged(v) {
            ("OfMonth", n) => some_variant("of_month", n),
            ("OfYear", n) => some_variant("of_year", n),
            ("OfYearNoLeap", n) => some_variant("of_year_no_leap", n),
            other => panic!("DateWith day {:?}", other),
        },
    };
    format!(
        "{{\\"original\\":{},\\"year\\":{},\\"month\\":{},\\"day\\":{}}}",
        original.out(), year, month, day
    )
}

impl Out for jiff::civil::Weekday {
    fn out(&self) -> String {
        format!("\\"{}\\"", format!("{:?}", self).to_lowercase())
    }
}

impl Out for jiff_core::civil::Weekday {
    fn out(&self) -> String {
        format!("\\"{}\\"", format!("{:?}", self).to_lowercase())
    }
}

impl Out for jiff::civil::Era {
    fn out(&self) -> String {
        format!("\\"{}\\"", format!("{:?}", self).to_lowercase())
    }
}

impl Out for (i16, jiff::civil::Era) {
    fn out(&self) -> String {
        format!("{{\\"year\\":{},\\"era\\":{}}}", self.0, self.1.out())
    }
}

impl Out for jiff::civil::Date {
    fn out(&self) -> String {
        format!("{{\\"year\\":{},\\"month\\":{},\\"day\\":{}}}", self.year(), self.month(), self.day())
    }
}

impl Out for jiff_core::civil::Date {
    fn out(&self) -> String {
        format!("{{\\"year\\":{},\\"month\\":{},\\"day\\":{}}}", self.year(), self.month(), self.day())
    }
}

impl Out for jiff::civil::ISOWeekDate {
    fn out(&self) -> String {
        format!("{{\\"year\\":{},\\"week\\":{},\\"weekday\\":{}}}", self.year(), self.week(), self.weekday().out())
    }
}

impl Out for jiff::civil::DateWith {
    fn out(&self) -> String {
        date_with_json(&format!("{:?}", self))
    }
}
"""
