"""Civil dates, weekdays, ISO 8601 week dates and eras (jiff-core civil/mod.rs, civil/date.rs, civil/weekday.rs;
jiff civil/date.rs, civil/weekday.rs, civil/iso_week_date.rs, civil/mod.rs).

Rust's unsigned wrapping arithmetic in the Neri-Schneider conversions is done in i64: every intermediate value of
jiff's range fits, so the results are the same without wrapping. A Unix epoch day (jiff-core's `UnixEpochDay`) is
its `i32` day.

`DateWith` (jiff's `Date::with()` builder) is the struct `date_with_builder`: jiff's `month: Option<i8>` is an option;
its `year` and `day` (options of enums with payloads, which the spec's enums don't have) are an option of their
variant (`date_with_year_kind`, `date_with_day_kind`) next to the variant's payload fields (`year` and `era`, `day`),
which are 0 (an era `ce`) while the kind is `none`."""

from .spec import Case, enum, fn, option, struct, struct_named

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

DATE_WITH_YEAR_KIND = enum("date_with_year_kind", "jiff", "era_year")
DATE_WITH_DAY_KIND = enum("date_with_day_kind", "of_month", "of_year", "of_year_no_leap")
O_YEAR_KIND, O_DAY_KIND, O_I8 = option(DATE_WITH_YEAR_KIND), option(DATE_WITH_DAY_KIND), option("i8")
DATE_WITH = struct(
    "date_with_builder",
    ("original", DATE),
    ("year_kind", O_YEAR_KIND),
    ("year", "i16"),
    ("era", ERA),
    ("month", O_I8),
    ("day_kind", O_DAY_KIND),
    ("day", "i16"),
)

YEAR_MAX = 9999
I32_MIN = -(2**31)

# Neri-Schneider's shift: s = 82 (K = 719468 + 146097 * s, L = 400 * s)
NS_S = 82
NS_K = 719468 + 146097 * NS_S
NS_L = 400 * NS_S


def i64_of(c, v):
    return c.wrap(v, "i64")


def K(c, prim):
    """The constant maker of the prim `prim`."""
    return lambda n: c.k(n, prim)


def rem_euclid(c, name, m, prim):
    """Sets the `prim` local `name` to its `rem_euclid(m)` (`m` > 0)."""
    k = K(c, prim)
    return c.seq(
        c.set(c.v(name), c.rem(c.v(name), k(m))),
        c.if_(c.lt(c.v(name), k(0)), c.set(c.v(name), c.add(c.v(name), k(m)))),
    )


def is_variant(c, value, variants, want):
    """A bool: the enum value `value` is one of the variants `want`."""
    return c.match(value, [(v, c.k(v in want, "bool")) for v in variants])


@fn("is_leap_year", [("year", "i16")], "bool")
def is_leap_year(c):
    d = c.if_(c.ne(c.rem(c.p("year"), c.k(25, "i16")), c.k(0, "i16")), c.k(4, "i16"), c.k(16, "i16"))
    return c.ret(c.eq(c.rem(c.p("year"), d), c.k(0, "i16")))


@fn("days_in_year", [("year", "i16")], "i16", calls=["is_leap_year"])
def days_in_year(c):
    return c.ret(c.if_(c.call("is_leap_year", c.p("year")), c.k(366, "i16"), c.k(365, "i16")))


@fn("days_in_month", [("year", "i16"), ("month", "i8")], "i8", calls=["is_leap_year"])
def days_in_month(c):
    feb = c.if_(c.call("is_leap_year", c.p("year")), c.k(29, "i8"), c.k(28, "i8"))
    other = c.or_(c.k(30, "i8"), c.xor(c.p("month"), c.shr(c.p("month"), c.k(3, "i8"))))
    return c.ret(c.if_(c.eq(c.p("month"), c.k(2, "i8")), feb, other))


def _ymd_checks(c):
    """The statements failing unless the parameters `year` and `month` lie within their bounds and `day` is at
    least 1 (jiff-core's `Date::new` and `Date::new_constrain` share them)."""
    return [
        c.let("y", i64_of(c, c.p("year"))),
        c.check("y", "year"),
        c.let("m", i64_of(c, c.p("month"))),
        c.check("m", "month"),
        c.if_(c.lt(c.p("day"), c.k(1, "i8")), c.fail_bounds("day")),
    ]


@fn("date_new", [("year", "i16"), ("month", "i8"), ("day", "i8")], DATE, fallible=True, calls=["days_in_month"])
def date_new(c):
    year, month, day = (lambda: c.p("year")), (lambda: c.p("month")), (lambda: c.p("day"))
    return c.seq(
        *_ymd_checks(c),
        c.if_(
            c.gt(day(), c.k(28, "i8")),
            c.if_(
                c.gt(day(), c.call("days_in_month", year(), month())),
                c.fail("date_invalid_day", c.new("date_ym", year=year(), month=month())),
            ),
        ),
        c.ret(c.new(DATE, year=year(), month=month(), day=day())),
    )


@fn(
    "date_new_constrain",
    [("year", "i16"), ("month", "i8"), ("day", "i8")],
    DATE,
    fallible=True,
    calls=["days_in_month"],
)
def date_new_constrain(c):
    """jiff-core's `Date::new_constrain`: a day past the end of the month is its last day."""
    year, month, day = (lambda: c.p("year")), (lambda: c.p("month")), (lambda: c.p("day"))
    return c.seq(
        *_ymd_checks(c),
        c.let("d", day()),
        c.if_(
            c.gt(day(), c.k(28, "i8")),
            c.seq(
                c.let("dim", c.call("days_in_month", year(), month())),
                c.if_(c.gt(day(), c.v("dim")), c.set(c.v("d"), c.v("dim"))),
            ),
        ),
        c.ret(c.new(DATE, year=year(), month=month(), day=c.v("d"))),
    )


@fn("date_to_unix_epoch_day", [("date", DATE)], "i32")
def date_to_unix_epoch_day(c):
    k = K(c, "i64")
    return c.seq(
        c.let("year", i64_of(c, c.get(c.p("date"), "year"))),
        c.let("month", i64_of(c, c.get(c.p("date"), "month"))),
        c.let("day", i64_of(c, c.get(c.p("date"), "day"))),
        c.let("j", c.le(c.v("month"), k(2))),
        c.let("yy", c.if_(c.v("j"), c.sub(c.add(c.v("year"), k(NS_L)), k(1)), c.add(c.v("year"), k(NS_L)))),
        c.let("mm", c.if_(c.v("j"), c.add(c.v("month"), k(12)), c.v("month"))),
        c.let("cc", c.div(c.v("yy"), k(100))),
        c.let(
            "y_star",
            c.add(c.sub(c.div(c.mul(k(1461), c.v("yy")), k(4)), c.v("cc")), c.div(c.v("cc"), k(4))),
        ),
        c.let("m_star", c.div(c.sub(c.mul(k(979), c.v("mm")), k(2919)), k(32))),
        c.let("n", c.add(c.add(c.v("y_star"), c.v("m_star")), c.sub(c.v("day"), k(1)))),
        c.ret(c.wrap(c.sub(c.v("n"), k(NS_K)), "i32")),
    )


@fn("date_from_unix_epoch_day", [("day", "i32")], DATE)
def date_from_unix_epoch_day(c):
    k = K(c, "i64")
    return c.seq(
        c.let("n", c.add(i64_of(c, c.p("day")), k(NS_K))),
        c.let("n1", c.add(c.mul(k(4), c.v("n")), k(3))),
        c.let("cc", c.div(c.v("n1"), k(146097))),
        c.let("nc", c.div(c.rem(c.v("n1"), k(146097)), k(4))),
        c.let("n2", c.add(c.mul(k(4), c.v("nc")), k(3))),
        c.let("p2", c.mul(k(2939745), c.v("n2"))),
        c.let("z", c.div(c.v("p2"), k(4294967296))),
        c.let("ny", c.div(c.div(c.rem(c.v("p2"), k(4294967296)), k(2939745)), k(4))),
        c.let("yy", c.add(c.mul(k(100), c.v("cc")), c.v("z"))),
        c.let("n3", c.add(c.mul(k(2141), c.v("ny")), k(197913))),
        c.let("mm", c.div(c.v("n3"), k(65536))),
        c.let("dd", c.div(c.rem(c.v("n3"), k(65536)), k(2141))),
        c.let("j", c.ge(c.v("ny"), k(306))),
        c.let("year", c.if_(c.v("j"), c.add(c.sub(c.v("yy"), k(NS_L)), k(1)), c.sub(c.v("yy"), k(NS_L)))),
        c.let("month", c.if_(c.v("j"), c.sub(c.v("mm"), k(12)), c.v("mm"))),
        c.ret(
            c.new(
                DATE,
                year=c.wrap(c.v("year"), "i16"),
                month=c.wrap(c.v("month"), "i8"),
                day=c.wrap(c.add(c.v("dd"), k(1)), "i8"),
            )
        ),
    )


# --- weekdays ---


def weekday_of(c, n):
    """The weekday of the Monday-one offset `n()` (a thunk; an i8 in 1..=7)."""
    out = c.enum(WEEKDAY, WEEKDAYS[6])
    for i in range(5, -1, -1):
        out = c.if_(c.eq(n(), c.k(i + 1, "i8")), c.enum(WEEKDAY, WEEKDAYS[i]), out)
    return out


# (offset name, its bound, its Monday-one offset from the local `n` (an i8 within the bound), the offset of the
# Monday-one offset `mo` (a thunk))
OFFSETS = [
    ("monday_zero", lambda c: c.add(c.v("n"), c.k(1, "i8")), lambda c, mo: c.sub(mo(), c.k(1, "i8"))),
    ("monday_one", lambda c: c.v("n"), lambda c, mo: mo()),
    (
        "sunday_zero",
        lambda c: c.if_(c.eq(c.v("n"), c.k(0, "i8")), c.k(7, "i8"), c.v("n")),
        lambda c, mo: c.if_(c.eq(mo(), c.k(7, "i8")), c.k(0, "i8"), mo()),
    ),
    (
        "sunday_one",
        lambda c: c.if_(c.eq(c.v("n"), c.k(1, "i8")), c.k(7, "i8"), c.sub(c.v("n"), c.k(1, "i8"))),
        lambda c, mo: c.add(c.if_(c.eq(mo(), c.k(7, "i8")), c.k(0, "i8"), mo()), c.k(1, "i8")),
    ),
]


def _monday_one(c, weekday):
    return c.match(weekday, [(w, c.k(i + 1, "i8")) for i, w in enumerate(WEEKDAYS)])


def _offset_fns(name, to_monday_one, from_monday_one):
    @fn("weekday_from_" + name, [("offset", "i8")], WEEKDAY, fallible=True)
    def from_offset(c):
        return c.seq(
            c.let("o", i64_of(c, c.p("offset"))),
            c.check("o", "weekday_" + name),
            c.let("n", c.p("offset")),
            c.let("mo", to_monday_one(c)),
            c.ret(weekday_of(c, lambda: c.v("mo"))),
        )

    @fn("weekday_to_" + name, [("weekday", WEEKDAY)], "i8")
    def to_offset(c):
        return c.seq(c.let("mo", _monday_one(c, c.p("weekday"))), c.ret(from_monday_one(c, lambda: c.v("mo"))))


for _name, _to, _from in OFFSETS:
    _offset_fns(_name, _to, _from)


@fn("weekday_wrapping_add", [("weekday", WEEKDAY), ("days", "i64")], WEEKDAY, calls=["weekday_to_monday_zero"])
def weekday_wrapping_add(c):
    return c.seq(
        c.let("r", c.p("days")),
        rem_euclid(c, "r", 7, "i64"),
        c.let(
            "end", c.rem(c.add(i64_of(c, c.call("weekday_to_monday_zero", c.p("weekday"))), c.v("r")), c.k(7, "i64"))
        ),
        c.let("mo", c.wrap(c.add(c.v("end"), c.k(1, "i64")), "i8")),
        c.ret(weekday_of(c, lambda: c.v("mo"))),
    )


@fn("weekday_wrapping_sub", [("weekday", WEEKDAY), ("days", "i64")], WEEKDAY, calls=["weekday_wrapping_add"])
def weekday_wrapping_sub(c):
    """jiff-core adds `-days` (`-6` for `i64::MIN`, whose negation overflows): `-(days % 7)` is congruent to both
    and never overflows."""
    return c.ret(c.call("weekday_wrapping_add", c.p("weekday"), c.neg(c.rem(c.p("days"), c.k(7, "i64")))))


@fn("weekday_next", [("weekday", WEEKDAY)], WEEKDAY, calls=["weekday_wrapping_add"])
def weekday_next(c):
    return c.ret(c.call("weekday_wrapping_add", c.p("weekday"), c.k(1, "i64")))


@fn("weekday_previous", [("weekday", WEEKDAY)], WEEKDAY, calls=["weekday_wrapping_sub"])
def weekday_previous(c):
    return c.ret(c.call("weekday_wrapping_sub", c.p("weekday"), c.k(1, "i64")))


@fn("weekday_since", [("weekday", WEEKDAY), ("other", WEEKDAY)], "i8", calls=["weekday_to_monday_zero"])
def weekday_since(c):
    mz = lambda name: c.call("weekday_to_monday_zero", c.p(name))  # noqa: E731
    return c.seq(c.let("d", c.sub(mz("weekday"), mz("other"))), rem_euclid(c, "d", 7, "i8"), c.ret(c.v("d")))


@fn("weekday_until", [("weekday", WEEKDAY), ("other", WEEKDAY)], "i8", calls=["weekday_since"])
def weekday_until(c):
    return c.ret(c.call("weekday_since", c.p("other"), c.p("weekday")))


@fn("unix_epoch_day_weekday", [("day", "i32")], WEEKDAY)
def unix_epoch_day_weekday(c):
    """The weekday of a Unix epoch day (the epoch was a Thursday)."""
    k = K(c, "i64")
    return c.seq(
        c.let("r", c.add(i64_of(c, c.p("day")), k(3))),
        rem_euclid(c, "r", 7, "i64"),
        c.let("n", c.wrap(c.add(c.v("r"), k(1)), "i8")),
        c.ret(weekday_of(c, lambda: c.v("n"))),
    )


@fn("date_weekday", [("date", DATE)], WEEKDAY, calls=["date_to_unix_epoch_day", "unix_epoch_day_weekday"])
def date_weekday(c):
    return c.ret(c.call("unix_epoch_day_weekday", c.call("date_to_unix_epoch_day", c.p("date"))))


# --- Unix epoch day arithmetic (jiff-core's UnixEpochDay) ---


@fn("unix_epoch_day_checked_add", [("day", "i32"), ("days", "i32")], "i32", fallible=True)
def unix_epoch_day_checked_add(c):
    return c.seq(
        c.let("sum", c.add(i64_of(c, c.p("day")), i64_of(c, c.p("days")))),
        c.check("sum", "unix_epoch_days"),
        c.ret(c.wrap(c.v("sum"), "i32")),
    )


@fn(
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
def unix_epoch_day_nth_weekday(c):
    k = K(c, "i64")
    wd = lambda: c.call("unix_epoch_day_weekday", c.p("day"))  # noqa: E731

    def end(diff):
        return c.ret(c.call("date_from_unix_epoch_day", c.call("unix_epoch_day_checked_add", c.p("day"), diff)))

    return c.seq(
        c.let("nth", i64_of(c, c.p("nth"))),
        c.check("nth", "nth_weekday"),
        c.if_(c.eq(c.v("nth"), k(0)), c.fail_bounds("nth_weekday")),
        c.if_(
            c.gt(c.v("nth"), k(0)),
            c.seq(
                c.let("wdiff", i64_of(c, c.call("weekday_since", c.p("weekday"), c.call("weekday_next", wd())))),
                c.let("diff", c.add(c.mul(c.sub(c.v("nth"), k(1)), k(7)), c.v("wdiff"))),
                end(c.wrap(c.add(c.v("diff"), k(1)), "i32")),
            ),
        ),
        c.let("pwdiff", i64_of(c, c.call("weekday_since", c.call("weekday_previous", wd()), c.p("weekday")))),
        c.let("pdiff", c.neg(c.add(c.mul(c.sub(c.neg(c.v("nth")), k(1)), k(7)), c.v("pwdiff")))),
        end(c.wrap(c.sub(c.v("pdiff"), k(1)), "i32")),
    )


# --- dates ---

# (name, year, month, day) of the constant dates
DATE_CONSTANTS = [("date_min", -9999, 1, 1), ("date_max", 9999, 12, 31), ("date_zero", 0, 1, 1)]


def _date_constant(name, y, m, d):
    @fn(name, [], DATE)
    def constant(c):
        return c.ret(c.new(DATE, year=c.k(y, "i16"), month=c.k(m, "i8"), day=c.k(d, "i8")))


for _c in DATE_CONSTANTS:
    _date_constant(*_c)


@fn(
    "date_from_day_of_year",
    [("year", "i16"), ("day", "i16")],
    DATE,
    fallible=True,
    calls=["date_to_unix_epoch_day", "date_from_unix_epoch_day"],
)
def date_from_day_of_year(c):
    """jiff-core's `Date::from_day_of_year`."""
    year = lambda: c.p("year")  # noqa: E731
    invalid = lambda: c.fail("date_invalid_day_of_year", year())  # noqa: E731
    first = c.new(DATE, year=year(), month=c.k(1, "i8"), day=c.k(1, "i8"))
    return c.seq(
        c.let("y", i64_of(c, year())),
        c.check("y", "year"),
        c.let("d", i64_of(c, c.p("day"))),
        c.check("d", "day_of_year"),
        c.let("end", c.add(i64_of(c, c.call("date_to_unix_epoch_day", first)), c.sub(c.v("d"), c.k(1, "i64")))),
        c.if_(c.not_(c.in_bounds(lambda: c.v("end"), "unix_epoch_days")), invalid()),
        c.let("date", c.call("date_from_unix_epoch_day", c.wrap(c.v("end"), "i32"))),
        c.if_(c.ne(c.get(c.v("date"), "year"), year()), invalid()),
        c.ret(c.v("date")),
    )


@fn(
    "date_from_day_of_year_no_leap",
    [("year", "i16"), ("day", "i16")],
    DATE,
    fallible=True,
    calls=["is_leap_year", "date_from_day_of_year"],
)
def date_from_day_of_year_no_leap(c):
    """jiff-core's `Date::from_day_of_year_no_leap`."""
    return c.seq(
        c.let("y", i64_of(c, c.p("year"))),
        c.check("y", "year"),
        c.let("d", i64_of(c, c.p("day"))),
        c.check("d", "day_of_year_no_leap"),
        c.let("day", c.p("day")),
        c.if_(
            c.and_(c.ge(c.v("day"), c.k(60, "i16")), c.call("is_leap_year", c.p("year"))),
            c.set(c.v("day"), c.add(c.v("day"), c.k(1, "i16"))),
        ),
        c.ret(c.call("date_from_day_of_year", c.p("year"), c.v("day"))),
    )


@fn("date_era_year", [("date", DATE)], ERA_YEAR)
def date_era_year(c):
    year = lambda: c.get(c.p("date"), "year")  # noqa: E731
    ce = c.new(ERA_YEAR, year=year(), era=c.enum(ERA, "ce"))
    bce = c.new(ERA_YEAR, year=c.add(c.neg(year()), c.k(1, "i16")), era=c.enum(ERA, "bce"))
    return c.ret(c.if_(c.ge(year(), c.k(1, "i16")), ce, bce))


# days before each month (index 1..=12) in a year without a leap day
DAYS_BEFORE_MONTH = [0, 0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]


@fn("date_day_of_year", [("date", DATE)], "i16", calls=["is_leap_year"])
def date_day_of_year(c):
    """jiff-core's tables: the leap table is the other's plus one from March on."""
    month = lambda: c.get(c.p("date"), "month")  # noqa: E731
    before = c.k(DAYS_BEFORE_MONTH[12], "i16")
    for m in range(11, 0, -1):
        before = c.if_(c.eq(month(), c.k(m, "i8")), c.k(DAYS_BEFORE_MONTH[m], "i16"), before)
    leap = c.and_(c.call("is_leap_year", c.get(c.p("date"), "year")), c.gt(month(), c.k(2, "i8")))
    return c.seq(
        c.let("days", c.add(before, c.wrap(c.get(c.p("date"), "day"), "i16"))),
        c.if_(leap, c.set(c.v("days"), c.add(c.v("days"), c.k(1, "i16")))),
        c.ret(c.v("days")),
    )


def _date_with(c, month=None, day=None):
    """The date parameter `date` with its month and day replaced (expressions; None keeps it)."""
    d = lambda field: c.get(c.p("date"), field)  # noqa: E731
    return c.new(
        DATE, year=d("year"), month=d("month") if month is None else month, day=d("day") if day is None else day
    )


@fn("date_first_of_month", [("date", DATE)], DATE)
def date_first_of_month(c):
    return c.ret(_date_with(c, day=c.k(1, "i8")))


@fn("date_last_of_month", [("date", DATE)], DATE, calls=["date_days_in_month"])
def date_last_of_month(c):
    return c.ret(_date_with(c, day=c.call("date_days_in_month", c.p("date"))))


@fn("date_days_in_month", [("date", DATE)], "i8", calls=["days_in_month"])
def date_days_in_month(c):
    return c.ret(c.call("days_in_month", c.get(c.p("date"), "year"), c.get(c.p("date"), "month")))


@fn("date_first_of_year", [("date", DATE)], DATE)
def date_first_of_year(c):
    return c.ret(_date_with(c, month=c.k(1, "i8"), day=c.k(1, "i8")))


@fn("date_last_of_year", [("date", DATE)], DATE)
def date_last_of_year(c):
    return c.ret(_date_with(c, month=c.k(12, "i8"), day=c.k(31, "i8")))


@fn("date_days_in_year", [("date", DATE)], "i16", calls=["days_in_year"])
def date_days_in_year(c):
    return c.ret(c.call("days_in_year", c.get(c.p("date"), "year")))


@fn("date_day_of_year_no_leap", [("date", DATE)], option("i16"), calls=["date_day_of_year", "date_in_leap_year"])
def date_day_of_year_no_leap(c):
    """The day of the year counting no Feb 29 (none on Feb 29 itself)."""
    o = option("i16")
    return c.seq(
        c.let("days", c.call("date_day_of_year", c.p("date"))),
        c.if_(
            c.call("date_in_leap_year", c.p("date")),
            c.seq(
                c.if_(c.eq(c.v("days"), c.k(60, "i16")), c.ret(c.none(o))),
                c.if_(c.gt(c.v("days"), c.k(60, "i16")), c.set(c.v("days"), c.sub(c.v("days"), c.k(1, "i16")))),
            ),
        ),
        c.ret(c.some(o, c.v("days"))),
    )


@fn("date_in_leap_year", [("date", DATE)], "bool", calls=["is_leap_year"])
def date_in_leap_year(c):
    return c.ret(c.call("is_leap_year", c.get(c.p("date"), "year")))


def _year_step(c, step):
    """Statements binding the local `year`: the date's year plus `step`, failing with the year bound outside it (a
    sequence scopes its bindings, so these are spliced into the caller's)."""
    return [
        c.let("y", c.add(i64_of(c, c.get(c.p("date"), "year")), c.k(step, "i64"))),
        c.check("y", "year"),
        c.let("year", c.wrap(c.v("y"), "i16")),
    ]


@fn("date_yesterday", [("date", DATE)], DATE, fallible=True, calls=["days_in_month"])
def date_yesterday(c):
    d = lambda field: c.get(c.p("date"), field)  # noqa: E731
    k = K(c, "i8")
    return c.seq(
        c.if_(
            c.eq(d("day"), k(1)),
            c.seq(
                c.if_(
                    c.eq(d("month"), k(1)),
                    c.seq(*_year_step(c, -1), c.ret(c.new(DATE, year=c.v("year"), month=k(12), day=k(31)))),
                ),
                c.let("month", c.sub(d("month"), k(1))),
                c.ret(_date_with(c, month=c.v("month"), day=c.call("days_in_month", d("year"), c.v("month")))),
            ),
        ),
        c.ret(_date_with(c, day=c.sub(d("day"), k(1)))),
    )


@fn("date_tomorrow", [("date", DATE)], DATE, fallible=True, calls=["date_days_in_month"])
def date_tomorrow(c):
    d = lambda field: c.get(c.p("date"), field)  # noqa: E731
    k = K(c, "i8")
    return c.seq(
        c.if_(
            c.and_(c.ge(d("day"), k(28)), c.eq(d("day"), c.call("date_days_in_month", c.p("date")))),
            c.seq(
                c.if_(
                    c.eq(d("month"), k(12)),
                    c.seq(*_year_step(c, 1), c.ret(c.new(DATE, year=c.v("year"), month=k(1), day=k(1)))),
                ),
                c.ret(_date_with(c, month=c.add(d("month"), k(1)), day=k(1))),
            ),
        ),
        c.ret(_date_with(c, day=c.add(d("day"), k(1)))),
    )


@fn(
    "date_nth_weekday_of_month",
    [("date", DATE), ("nth", "i8"), ("weekday", WEEKDAY)],
    DATE,
    fallible=True,
    calls=["date_first_of_month", "date_last_of_month", "date_weekday", "weekday_since", "date_new"],
)
def date_nth_weekday_of_month(c):
    k = K(c, "i8")
    nth = lambda: c.p("nth")  # noqa: E731
    d = lambda field: c.get(c.p("date"), field)  # noqa: E731
    first_weekday = c.call("date_weekday", c.call("date_first_of_month", c.p("date")))
    return c.seq(
        c.let("n", i64_of(c, nth())),
        c.check("n", "nth_weekday_of_month"),
        c.if_(c.eq(nth(), k(0)), c.fail_bounds("nth_weekday_of_month")),
        c.if_(
            c.gt(nth(), k(0)),
            c.seq(
                c.let("diff", c.call("weekday_since", c.p("weekday"), first_weekday)),
                c.let("day", c.add(c.add(c.v("diff"), k(1)), c.mul(c.sub(nth(), k(1)), k(7)))),
                c.ret(c.call("date_new", d("year"), d("month"), c.v("day"))),
            ),
        ),
        c.let("last", c.call("date_last_of_month", c.p("date"))),
        c.let("ldiff", c.call("weekday_since", c.call("date_weekday", c.v("last")), c.p("weekday"))),
        c.let(
            "lday",
            c.sub(c.sub(c.get(c.v("last"), "day"), c.v("ldiff")), c.mul(c.sub(c.neg(nth()), k(1)), k(7))),
        ),
        c.ret(c.call("date_new", d("year"), d("month"), c.v("lday"))),
    )


@fn(
    "date_nth_weekday",
    [("date", DATE), ("nth", "i32"), ("weekday", WEEKDAY)],
    DATE,
    fallible=True,
    calls=["date_to_unix_epoch_day", "unix_epoch_day_nth_weekday"],
)
def date_nth_weekday(c):
    day = c.call("date_to_unix_epoch_day", c.p("date"))
    return c.ret(c.call("unix_epoch_day_nth_weekday", day, c.p("nth"), c.p("weekday")))


@fn(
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
def date_checked_add_days(c):
    """jiff-core's `Date::checked_add` (days)."""
    k = K(c, "i32")
    days = lambda: c.p("days")  # noqa: E731
    day = c.call("unix_epoch_day_checked_add", c.call("date_to_unix_epoch_day", c.p("date")), days())
    return c.seq(
        c.if_(c.eq(days(), k(0)), c.ret(c.p("date"))),
        c.if_(c.eq(days(), k(-1)), c.ret(c.call("date_yesterday", c.p("date")))),
        c.if_(c.eq(days(), k(1)), c.ret(c.call("date_tomorrow", c.p("date")))),
        c.ret(c.call("date_from_unix_epoch_day", day)),
    )


@fn("date_checked_sub_days", [("date", DATE), ("days", "i32")], DATE, fallible=True, calls=["date_checked_add_days"])
def date_checked_sub_days(c):
    """jiff-core's `Date::checked_sub` (days)."""
    return c.seq(
        c.if_(c.eq(c.p("days"), c.k(I32_MIN, "i32")), c.fail_bounds("unix_epoch_days")),
        c.ret(c.call("date_checked_add_days", c.p("date"), c.neg(c.p("days")))),
    )


@fn("date_since_days", [("date", DATE), ("other", DATE)], "i32", calls=["date_day_of_year", "date_to_unix_epoch_day"])
def date_since_days(c):
    """jiff-core's `Date::since`: the days from `other` to `date`."""
    a = lambda field: c.get(c.p("date"), field)  # noqa: E731
    b = lambda field: c.get(c.p("other"), field)  # noqa: E731
    doy = lambda name: c.wrap(c.call("date_day_of_year", c.p(name)), "i32")  # noqa: E731
    ued = lambda name: c.call("date_to_unix_epoch_day", c.p(name))  # noqa: E731
    return c.seq(
        c.if_(
            c.eq(a("year"), b("year")),
            c.seq(
                c.if_(c.eq(a("month"), b("month")), c.ret(c.wrap(c.sub(a("day"), b("day")), "i32"))),
                c.ret(c.sub(doy("date"), doy("other"))),
            ),
        ),
        c.ret(c.sub(ued("date"), ued("other"))),
    )


@fn("date_until_days", [("date", DATE), ("other", DATE)], "i32", calls=["date_since_days"])
def date_until_days(c):
    """jiff-core's `Date::until`: the days from `date` to `other`."""
    return c.ret(c.neg(c.call("date_since_days", c.p("date"), c.p("other"))))


# --- ISO 8601 week dates ---


@fn("is_long_iso_week_year", [("year", "i16")], "bool", calls=["date_weekday", "is_leap_year"])
def is_long_iso_week_year(c):
    last = c.new(DATE, year=c.p("year"), month=c.k(12, "i8"), day=c.k(31, "i8"))
    return c.seq(
        c.let("w", c.call("date_weekday", last)),
        c.let("leap", c.call("is_leap_year", c.p("year"))),
        c.ret(
            c.match(
                c.v("w"),
                [(w, c.k(w == "thursday", "bool") if w != "friday" else c.v("leap")) for w in WEEKDAYS],
            )
        ),
    )


@fn("weeks_in_iso_week_year", [("year", "i16")], "i8", calls=["is_long_iso_week_year"])
def weeks_in_iso_week_year(c):
    return c.ret(c.if_(c.call("is_long_iso_week_year", c.p("year")), c.k(53, "i8"), c.k(52, "i8")))


@fn(
    "iso_week_start_from_year",
    [("year", "i16")],
    "i32",
    calls=["date_to_unix_epoch_day", "unix_epoch_day_weekday", "weekday_since"],
)
def iso_week_start_from_year(c):
    """The Unix epoch day of the Monday starting the ISO week year `year` (the week holding January 4)."""
    jan4 = c.new(DATE, year=c.p("year"), month=c.k(1, "i8"), day=c.k(4, "i8"))
    return c.seq(
        c.let("day", c.call("date_to_unix_epoch_day", jan4)),
        c.let("diff", c.call("weekday_since", c.call("unix_epoch_day_weekday", c.v("day")), c.enum(WEEKDAY, "monday"))),
        c.ret(c.sub(c.v("day"), c.wrap(c.v("diff"), "i32"))),
    )


@fn(
    "date_iso_week_date",
    [("date", DATE)],
    ISO_WEEK_DATE,
    calls=["date_to_unix_epoch_day", "iso_week_start_from_year", "unix_epoch_day_weekday"],
)
def date_iso_week_date(c):
    d = lambda field: c.get(c.p("date"), field)  # noqa: E731
    k16 = K(c, "i16")
    return c.seq(
        c.let("day", c.call("date_to_unix_epoch_day", c.p("date"))),
        c.let("year", d("year")),
        c.let("start", c.call("iso_week_start_from_year", c.v("year"))),
        c.if_(
            c.lt(c.v("day"), c.v("start")),
            c.seq(
                c.set(c.v("year"), c.sub(c.v("year"), k16(1))),
                c.set(c.v("start"), c.call("iso_week_start_from_year", c.v("year"))),
            ),
            c.if_(
                c.and_(
                    c.and_(c.eq(d("month"), c.k(12, "i8")), c.ge(d("day"), c.k(29, "i8"))),
                    c.lt(c.v("year"), k16(YEAR_MAX)),
                ),
                c.seq(
                    c.let("next", c.call("iso_week_start_from_year", c.add(c.v("year"), k16(1)))),
                    c.if_(
                        c.ge(c.v("day"), c.v("next")),
                        c.seq(c.set(c.v("start"), c.v("next")), c.set(c.v("year"), c.add(c.v("year"), k16(1)))),
                    ),
                ),
            ),
        ),
        c.let("week", c.wrap(c.add(c.div(c.sub(c.v("day"), c.v("start")), c.k(7, "i32")), c.k(1, "i32")), "i8")),
        c.ret(
            c.new(
                ISO_WEEK_DATE,
                year=c.v("year"),
                week=c.v("week"),
                weekday=c.call("unix_epoch_day_weekday", c.v("day")),
            )
        ),
    )


@fn(
    "iso_week_date_to_unix_epoch_day",
    [("iso", ISO_WEEK_DATE)],
    "i32",
    calls=["iso_week_start_from_year", "weekday_to_monday_zero"],
)
def iso_week_date_to_unix_epoch_day(c):
    i = lambda field: c.get(c.p("iso"), field)  # noqa: E731
    week = c.mul(c.sub(c.wrap(i("week"), "i32"), c.k(1, "i32")), c.k(7, "i32"))
    weekday = c.wrap(c.call("weekday_to_monday_zero", i("weekday")), "i32")
    return c.ret(c.add(c.call("iso_week_start_from_year", i("year")), c.add(week, weekday)))


@fn(
    "date_from_iso_week_date",
    [("iso", ISO_WEEK_DATE)],
    DATE,
    calls=["iso_week_date_to_unix_epoch_day", "date_from_unix_epoch_day"],
)
def date_from_iso_week_date(c):
    return c.ret(c.call("date_from_unix_epoch_day", c.call("iso_week_date_to_unix_epoch_day", c.p("iso"))))


@fn("iso_week_date_date", [("iso", ISO_WEEK_DATE)], DATE, calls=["date_from_iso_week_date"])
def iso_week_date_date(c):
    return c.ret(c.call("date_from_iso_week_date", c.p("iso")))


@fn("iso_week_date_from_date", [("date", DATE)], ISO_WEEK_DATE, calls=["date_iso_week_date"])
def iso_week_date_from_date(c):
    return c.ret(c.call("date_iso_week_date", c.p("date")))


# (name, year, week, weekday) of the constant ISO week dates
ISO_WEEK_DATE_CONSTANTS = [
    ("iso_week_date_min", -9999, 1, "monday"),
    ("iso_week_date_max", 9999, 52, "friday"),
    ("iso_week_date_zero", 0, 1, "monday"),
]


def _iso_week_date_constant(name, y, w, wd):
    @fn(name, [], ISO_WEEK_DATE)
    def constant(c):
        return c.ret(c.new(ISO_WEEK_DATE, year=c.k(y, "i16"), week=c.k(w, "i8"), weekday=c.enum(WEEKDAY, wd)))


for _c in ISO_WEEK_DATE_CONSTANTS:
    _iso_week_date_constant(*_c)


@fn(
    "iso_week_date_new",
    [("year", "i16"), ("week", "i8"), ("weekday", WEEKDAY)],
    ISO_WEEK_DATE,
    fallible=True,
    calls=["is_long_iso_week_year", "weekday_to_monday_zero"],
)
def iso_week_date_new(c):
    year, week = (lambda: c.p("year")), (lambda: c.p("week"))
    return c.seq(
        c.let("y", i64_of(c, year())),
        c.check("y", "iso_year"),
        c.let("w", i64_of(c, week())),
        c.check("w", "iso_week"),
        c.if_(
            c.and_(c.eq(week(), c.k(53, "i8")), c.not_(c.call("is_long_iso_week_year", year()))),
            c.fail_bounds("iso_week"),
        ),
        c.if_(
            c.and_(
                c.and_(c.eq(year(), c.k(YEAR_MAX, "i16")), c.eq(week(), c.k(52, "i8"))),
                c.gt(c.call("weekday_to_monday_zero", c.p("weekday")), c.k(4, "i8")),
            ),
            c.fail_bounds("weekday_monday_one"),
        ),
        c.ret(c.new(ISO_WEEK_DATE, year=year(), week=week(), weekday=c.p("weekday"))),
    )


def _iso_with(c, week=None, weekday=None, year=None):
    """The ISO week date parameter `iso` with fields replaced (expressions; None keeps it)."""
    i = lambda field: c.get(c.p("iso"), field)  # noqa: E731
    given = {"year": year, "week": week, "weekday": weekday}
    return c.new(ISO_WEEK_DATE, **{n: i(n) if x is None else x for n, x in given.items()})


@fn("iso_week_date_first_of_week", [("iso", ISO_WEEK_DATE)], ISO_WEEK_DATE, fallible=True)
def iso_week_date_first_of_week(c):
    return c.ret(_iso_with(c, weekday=c.enum(WEEKDAY, "monday")))


@fn("iso_week_date_last_of_week", [("iso", ISO_WEEK_DATE)], ISO_WEEK_DATE, fallible=True, calls=["iso_week_date_new"])
def iso_week_date_last_of_week(c):
    i = lambda field: c.get(c.p("iso"), field)  # noqa: E731
    return c.ret(c.call("iso_week_date_new", i("year"), i("week"), c.enum(WEEKDAY, "sunday")))


@fn("iso_week_date_first_of_year", [("iso", ISO_WEEK_DATE)], ISO_WEEK_DATE, fallible=True)
def iso_week_date_first_of_year(c):
    return c.ret(_iso_with(c, week=c.k(1, "i8"), weekday=c.enum(WEEKDAY, "monday")))


@fn(
    "iso_week_date_last_of_year",
    [("iso", ISO_WEEK_DATE)],
    ISO_WEEK_DATE,
    fallible=True,
    calls=["iso_week_date_new", "weeks_in_iso_week_year"],
)
def iso_week_date_last_of_year(c):
    year = lambda: c.get(c.p("iso"), "year")  # noqa: E731
    weeks = c.call("weeks_in_iso_week_year", year())
    return c.ret(c.call("iso_week_date_new", year(), weeks, c.enum(WEEKDAY, "sunday")))


@fn("iso_week_date_days_in_year", [("iso", ISO_WEEK_DATE)], "i16", calls=["is_long_iso_week_year"])
def iso_week_date_days_in_year(c):
    long = c.call("is_long_iso_week_year", c.get(c.p("iso"), "year"))
    return c.ret(c.if_(long, c.k(371, "i16"), c.k(364, "i16")))


@fn("iso_week_date_weeks_in_year", [("iso", ISO_WEEK_DATE)], "i8", calls=["weeks_in_iso_week_year"])
def iso_week_date_weeks_in_year(c):
    return c.ret(c.call("weeks_in_iso_week_year", c.get(c.p("iso"), "year")))


@fn("iso_week_date_in_long_year", [("iso", ISO_WEEK_DATE)], "bool", calls=["is_long_iso_week_year"])
def iso_week_date_in_long_year(c):
    return c.ret(c.call("is_long_iso_week_year", c.get(c.p("iso"), "year")))


@fn(
    "iso_week_date_tomorrow",
    [("iso", ISO_WEEK_DATE)],
    ISO_WEEK_DATE,
    fallible=True,
    calls=["weeks_in_iso_week_year", "weekday_next"],
)
def iso_week_date_tomorrow(c):
    i = lambda field: c.get(c.p("iso"), field)  # noqa: E731
    weekday_is = lambda w: is_variant(c, i("weekday"), WEEKDAYS, [w])  # noqa: E731
    k8 = K(c, "i8")
    at_max = c.and_(c.and_(c.eq(i("year"), c.k(YEAR_MAX, "i16")), c.eq(i("week"), k8(52))), weekday_is("friday"))
    monday = lambda: c.enum(WEEKDAY, "monday")  # noqa: E731
    return c.seq(
        c.if_(at_max, c.fail_bounds("iso_year")),
        c.if_(
            weekday_is("sunday"),
            c.seq(
                c.if_(
                    c.and_(c.ge(i("week"), k8(52)), c.eq(i("week"), c.call("weeks_in_iso_week_year", i("year")))),
                    c.ret(_iso_with(c, year=c.add(i("year"), c.k(1, "i16")), week=k8(1), weekday=monday())),
                ),
                c.ret(_iso_with(c, week=c.add(i("week"), k8(1)), weekday=monday())),
            ),
        ),
        c.ret(_iso_with(c, weekday=c.call("weekday_next", i("weekday")))),
    )


@fn(
    "iso_week_date_yesterday",
    [("iso", ISO_WEEK_DATE)],
    ISO_WEEK_DATE,
    fallible=True,
    calls=["weeks_in_iso_week_year", "weekday_previous"],
)
def iso_week_date_yesterday(c):
    i = lambda field: c.get(c.p("iso"), field)  # noqa: E731
    k8 = K(c, "i8")
    sunday = lambda: c.enum(WEEKDAY, "sunday")  # noqa: E731
    return c.seq(
        c.if_(
            is_variant(c, i("weekday"), WEEKDAYS, ["monday"]),
            c.seq(
                c.if_(
                    c.eq(i("week"), k8(1)),
                    c.seq(
                        c.let("y", c.sub(i64_of(c, i("year")), c.k(1, "i64"))),
                        c.check("y", "iso_year"),
                        c.let("year", c.wrap(c.v("y"), "i16")),
                        c.ret(
                            c.new(
                                ISO_WEEK_DATE,
                                year=c.v("year"),
                                week=c.call("weeks_in_iso_week_year", c.v("year")),
                                weekday=sunday(),
                            )
                        ),
                    ),
                ),
                c.ret(_iso_with(c, week=c.sub(i("week"), k8(1)), weekday=sunday())),
            ),
        ),
        c.ret(_iso_with(c, weekday=c.call("weekday_previous", i("weekday")))),
    )


# --- DateWith (jiff's `Date::with()` builder) ---


def _date_with_builder(c, original, **fields):
    """A `date_with_builder` from `original` (an expression) with fields given (expressions) or reset."""
    out = {
        "year_kind": lambda: c.none(O_YEAR_KIND),
        "year": lambda: c.k(0, "i16"),
        "era": lambda: c.enum(ERA, "ce"),
        "month": lambda: c.none(O_I8),
        "day_kind": lambda: c.none(O_DAY_KIND),
        "day": lambda: c.k(0, "i16"),
    }
    values = {name: fields[name] if name in fields else make() for name, make in out.items()}
    return c.new(DATE_WITH, original=original, **values)


def builder_keep(c, struct_name, param, **fields):
    """The builder parameter `param` (of the struct `struct_name`) with fields replaced (expressions)."""
    s = struct_named(struct_name)
    return c.new(struct_name, **{n: fields[n] if n in fields else c.get(c.p(param), n) for n, _ in s.fields})


@fn("date_with", [("date", DATE)], DATE_WITH)
def date_with(c):
    return c.ret(_date_with_builder(c, c.p("date")))


def _day_kind(c, kind):
    return c.some(O_DAY_KIND, c.enum(DATE_WITH_DAY_KIND, kind))


# (setter name, its parameters (name, ty), the builder's fields it sets from them (field: thunk over c))
DATE_WITH_SETTERS = [
    (
        "year",
        [("year", "i16")],
        {
            "year_kind": lambda c: c.some(O_YEAR_KIND, c.enum(DATE_WITH_YEAR_KIND, "jiff")),
            "year": lambda c: c.p("year"),
            "era": lambda c: c.enum(ERA, "ce"),
        },
    ),
    (
        "era_year",
        [("year", "i16"), ("era", ERA)],
        {
            "year_kind": lambda c: c.some(O_YEAR_KIND, c.enum(DATE_WITH_YEAR_KIND, "era_year")),
            "year": lambda c: c.p("year"),
            "era": lambda c: c.p("era"),
        },
    ),
    ("month", [("month", "i8")], {"month": lambda c: c.some(O_I8, c.p("month"))}),
    (
        "day",
        [("day", "i8")],
        {"day_kind": lambda c: _day_kind(c, "of_month"), "day": lambda c: c.wrap(c.p("day"), "i16")},
    ),
    ("day_of_year", [("day", "i16")], {"day_kind": lambda c: _day_kind(c, "of_year"), "day": lambda c: c.p("day")}),
    (
        "day_of_year_no_leap",
        [("day", "i16")],
        {"day_kind": lambda c: _day_kind(c, "of_year_no_leap"), "day": lambda c: c.p("day")},
    ),
]


def builder_setter(name, struct_name, params, fields, calls=()):
    """Registers the setter `name` of the builder struct `struct_name` (its parameter `builder`, then `params`)."""

    @fn(name, [("builder", struct_name)] + params, struct_name, calls=calls)
    def setter(c):
        return c.ret(builder_keep(c, struct_name, "builder", **{n: make(c) for n, make in fields.items()}))


for _name, _params, _fields in DATE_WITH_SETTERS:
    builder_setter("date_with_" + _name, DATE_WITH, _params, _fields)


@fn(
    "date_with_build",
    [("builder", DATE_WITH)],
    DATE,
    fallible=True,
    calls=["date_from_day_of_year", "date_from_day_of_year_no_leap", "date_new"],
)
def date_with_build(c):
    w = lambda field: c.get(c.p("builder"), field)  # noqa: E731
    o = lambda field: c.get(c.p("builder"), "original", field)  # noqa: E731
    checked = lambda bound: c.seq(c.check("y", bound), c.set(c.v("year"), w("year")))  # noqa: E731
    era = c.match(
        w("era"),
        [
            ("ce", checked("year_ce")),
            (
                "bce",
                c.seq(c.check("y", "year_bce"), c.set(c.v("year"), c.add(c.neg(w("year")), c.k(1, "i16")))),
            ),
        ],
    )
    day_of_year = lambda name: c.ret(c.call(name, c.v("year"), w("day")))  # noqa: E731
    return c.seq(
        c.let("year", o("year")),
        c.let("y", i64_of(c, w("year"))),
        c.match(
            w("year_kind"),
            [("some", c.match(c.v("yk"), [("jiff", checked("year")), ("era_year", era)])), ("none", c.seq())],
            bind="yk",
        ),
        c.let("month", o("month")),
        c.match(
            w("month"),
            [
                (
                    "some",
                    c.seq(c.let("m", i64_of(c, c.v("mo"))), c.check("m", "month"), c.set(c.v("month"), c.v("mo"))),
                ),
                ("none", c.seq()),
            ],
            bind="mo",
        ),
        c.let("day", o("day")),
        c.let("d", i64_of(c, w("day"))),
        c.match(
            w("day_kind"),
            [
                (
                    "some",
                    c.match(
                        c.v("dk"),
                        [
                            ("of_month", c.seq(c.check("d", "day"), c.set(c.v("day"), c.wrap(w("day"), "i8")))),
                            ("of_year", day_of_year("date_from_day_of_year")),
                            ("of_year_no_leap", day_of_year("date_from_day_of_year_no_leap")),
                        ],
                    ),
                ),
                ("none", c.seq()),
            ],
            bind="dk",
        ),
        c.ret(c.call("date_new", c.v("year"), c.v("month"), c.v("day"))),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


def date(y, m, d):
    return {"year": y, "month": m, "day": d}


def iso(y, w, wd):
    return {"year": y, "week": w, "weekday": wd}


# an option's JSON value `None`
NONE = {"none": None}


def date_with_value(original, **set_):
    """A `date_with_builder` JSON value: `original` with the setters `set_` applied (`year`, `era_year` (year,
    era), `month`, `day`, `day_of_year`, `day_of_year_no_leap`)."""
    out = {"original": original, "year_kind": NONE, "year": 0, "era": "ce", "month": NONE}
    out.update({"day_kind": NONE, "day": 0})
    if "year" in set_:
        out.update(year_kind={"some": "jiff"}, year=set_["year"])
    if "era_year" in set_:
        out.update(year_kind={"some": "era_year"}, year=set_["era_year"][0], era=set_["era_year"][1])
    if "month" in set_:
        out.update(month={"some": set_["month"]})
    for kind in ["day", "day_of_year", "day_of_year_no_leap"]:
        if kind in set_:
            out.update(day_kind={"some": {"day": "of_month"}.get(kind, kind[4:])}, day=set_[kind])
    return out


LEAPS = [-400, -104, -4, 0, 1904, 2000, 2004, 2024]
NOT_LEAPS = [-401, -100, -1, 1900, 1999, 2001, 2002, 2003]

for y in LEAPS + NOT_LEAPS + [-9999, 9999]:
    case("is_leap_year", y)
    case("days_in_year", y)
for y in [2001, 2024, 1900, 2000, -9999]:
    for m in range(1, 13):
        case("days_in_month", y, m)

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
for d in DATES:
    case("date_to_unix_epoch_day", d)
    case("date_weekday", d)
for d in DATES + EDGE_DATES:
    for f in [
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
        case(f, d)
for name, _, _, _ in DATE_CONSTANTS + ISO_WEEK_DATE_CONSTANTS:
    case(name)

for day in [0, -1, 1, 19782, -4371587, 2932896, 2932897 - 1, -719528, 11016, -141427, 60, 365, 366, -366]:
    case("date_from_unix_epoch_day", day)
    case("unix_epoch_day_weekday", day)
UED = (-4371587, 2932896)  # the Unix epoch days bound
for day, days in [(0, 1), (0, -1), (UED[1], 1), (UED[0], -1), (UED[0], 2**31 - 1), (UED[1], -(2**31)), (5, -10)]:
    case("unix_epoch_day_checked_add", day, days)
for day, nth, w in [(0, 1, "thursday"), (0, 1, "friday"), (0, -1, "thursday"), (0, -1, "wednesday"), (0, 0, "monday")]:
    case("unix_epoch_day_nth_weekday", day, nth, w)
for day, nth, w in [
    (UED[1], 1, "saturday"),
    (UED[0], -1, "sunday"),
    (100, 1043497, "monday"),
    (100, 1043498, "monday"),
]:
    case("unix_epoch_day_nth_weekday", day, nth, w)

for y, d in [(2023, 1), (2023, 365), (2023, 366), (2024, 366), (2024, 60), (9999, 365), (9999, 366), (-9999, 1)]:
    case("date_from_day_of_year", y, d)
for y, d in [(10000, 1), (2023, 0), (2023, 367), (0, 366), (-1, 366), (-10000, 400)]:
    case("date_from_day_of_year", y, d)
for y, d in [(2024, 59), (2024, 60), (2024, 365), (2023, 60), (2023, 365), (2023, 366), (2023, 0), (-10000, 1)]:
    case("date_from_day_of_year_no_leap", y, d)
case("date_from_day_of_year_no_leap", 9999, 365)

for n in range(-1, 9):
    for name, _, _ in OFFSETS:
        case("weekday_from_" + name, n)
for w in WEEKDAYS:
    for name, _, _ in OFFSETS:
        case("weekday_to_" + name, w)
    case("weekday_next", w)
    case("weekday_previous", w)
    for other in ["monday", "thursday", "sunday"]:
        case("weekday_since", w, other)
        case("weekday_until", w, other)
for w in ["monday", "thursday", "sunday"]:
    for days in [0, 1, -1, 6, 7, 8, -7, -8, 13, -13, 2**53, -(2**53), 1000000007]:
        case("weekday_wrapping_add", w, days)
        case("weekday_wrapping_sub", w, days)

for d in [date(2024, 3, 15), date(2024, 2, 1)]:
    for nth in [-6, -5, -4, -1, 0, 1, 4, 5, 6]:
        for w in ["monday", "thursday", "friday", "sunday"]:
            case("date_nth_weekday_of_month", d, nth, w)
for d, nth, w in [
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
    case("date_nth_weekday", d, nth, w)

for days in [0, 1, -1, 2, -2, 365, -365, 1000000, -1000000, 3000000, -3000000, -(2**31), 2**31 - 1]:
    case("date_checked_add_days", date(2024, 2, 28), days)
for d, days in [(date(9999, 12, 31), 1), (date(9999, 12, 31), 2), (date(-9999, 1, 1), -1), (date(-9999, 1, 1), -2)]:
    case("date_checked_add_days", d, days)
for days in [0, 1, -1, 2, -(2**31), 2**31 - 1, 3000000]:
    case("date_checked_sub_days", date(2024, 2, 28), days)
for a, b in [
    (date(2024, 3, 15), date(2024, 3, 1)),
    (date(2024, 3, 15), date(2024, 1, 1)),
    (date(2024, 3, 15), date(2023, 3, 15)),
    (date(-9999, 1, 1), date(9999, 12, 31)),
    (date(2024, 3, 15), date(2024, 3, 15)),
]:
    case("date_since_days", a, b)
    case("date_since_days", b, a)
    case("date_until_days", a, b)

ISO_YEARS = [2004, 2009, 2015, 2020, 2021, 2023, 2026, -9999, 9999, 0, 1, -1]
for y in ISO_YEARS:
    case("is_long_iso_week_year", y)
    case("weeks_in_iso_week_year", y)
    case("iso_week_start_from_year", y)

ISOS = [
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
for i in ISOS:
    for f in [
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
        case(f, i)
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

DW_BASE = date(2024, 3, 15)
for d in [DW_BASE, date(-9999, 1, 1), date(2023, 2, 28)]:
    case("date_with", d)
for name, args in [
    ("year", [2023]),
    ("era_year", [5, "bce"]),
    ("era_year", [2000, "ce"]),
    ("month", [2]),
    ("day", [31]),
    ("day_of_year", [100]),
    ("day_of_year_no_leap", [100]),
]:
    case("date_with_" + name, date_with_value(DW_BASE), *args)
case("date_with_year", date_with_value(DW_BASE, era_year=(5, "bce")), 7)
case("date_with_day", date_with_value(DW_BASE, day_of_year=40), 7)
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
    case("date_with_build", date_with_value(DW_BASE, **set_))
case("date_with_build", date_with_value(date(2024, 2, 29), year=2023))
case("date_with_build", date_with_value(date(2024, 1, 31), month=2))


# --- the oracle: each function as a Rust expression over the case's arguments (oracle.py) ---


def jiff_date(a):
    return "jiff::civil::Date::new({a[year]}, {a[month]}, {a[day]}).unwrap()".format(a=a)


def _jiff_iso(a):
    w = a["weekday"].capitalize()
    return "jiff::civil::ISOWeekDate::new({}, {}, jiff::civil::Weekday::{}).unwrap()".format(a["year"], a["week"], w)


def _era(era):
    return "jiff::civil::Era::" + era.upper()


def date_with_setters(w):
    """The Rust `DateWith` setter calls of the `date_with_builder` JSON value `w`."""
    out = ""
    year_kind, day_kind = w["year_kind"].get("some"), w["day_kind"].get("some")
    if year_kind == "jiff":
        out += ".year({})".format(w["year"])
    if year_kind == "era_year":
        out += ".era_year({}, {})".format(w["year"], _era(w["era"]))
    if "some" in w["month"]:
        out += ".month({})".format(w["month"]["some"])
    if day_kind is not None:
        out += "." + {"of_month": "day"}.get(day_kind, "day_" + day_kind) + "({})".format(w["day"])
    return out


def _jiff_date_with(w):
    return jiff_date(w["original"]) + ".with()" + date_with_setters(w)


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
    WEEKDAY: ("W", {w: w.capitalize() for w in WEEKDAYS}),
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

// the option JSON `{"some": "<variant>"}` of an enum's variant
fn some_str(variant: &str) -> String {
    format!("{{\\"some\\":\\"{}\\"}}", variant)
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
    let (year_kind, year, era) = match dbg_some(dbg_field(s, "year")) {
        None => (NONE.to_string(), "0".to_string(), "ce"),
        Some(v) => match dbg_tagged(v) {
            ("Jiff", n) => (some_str("jiff"), n.to_string(), "ce"),
            ("EraYear", n) => {
                let (n, e) = n.split_once(", ").unwrap();
                (some_str("era_year"), n.to_string(), if e == "CE" { "ce" } else { "bce" })
            }
            other => panic!("DateWith year {:?}", other),
        },
    };
    let month = dbg_option(dbg_field(s, "month"));
    let (day_kind, day) = match dbg_some(dbg_field(s, "day")) {
        None => (NONE.to_string(), "0"),
        Some(v) => match dbg_tagged(v) {
            ("OfMonth", n) => (some_str("of_month"), n),
            ("OfYear", n) => (some_str("of_year"), n),
            ("OfYearNoLeap", n) => (some_str("of_year_no_leap"), n),
            other => panic!("DateWith day {:?}", other),
        },
    };
    format!(
        "{{\\"original\\":{},\\"year_kind\\":{},\\"year\\":{},\\"era\\":\\"{}\\",\\"month\\":{},\\"day_kind\\":{},\\"day\\":{}}}",
        original.out(), year_kind, year, era, month, day_kind, day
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
