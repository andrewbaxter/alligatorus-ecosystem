"""Civil times and datetimes (jiff-core civil/time.rs, civil/datetime.rs; jiff civil/time.rs, civil/datetime.rs).

jiff-core's `TimeSecond` and `TimeNanosecond` are their ints (`i32` seconds, `i64` nanoseconds of a civil day). The
builders `TimeWith` and `DateTimeWith` are `time_with_builder` (jiff's `Option` fields as options) and
`datetime_with_builder` (a `date_with_builder` and a `time_with_builder`, as jiff's).

`Date::at` and `Time::on` panic in jiff on an invalid time or date (they use `Time::constant`/`Date::constant`):
here they fail with the error of `time_new`/`date_new` instead. jiff-core's `Time::with_subsec_parts` and
`with_subsec_nanosecond` are `time_replace_subsec_*` (the `time_with_*` names are `TimeWith`'s setters)."""

from .civil import (
    DATE,
    DATE_WITH,
    DATE_WITH_SETTERS,
    DATETIME,
    ERA_YEAR,
    ISO_WEEK_DATE,
    TIME,
    WEEKDAY,
    constant_of,
    NONE,
    builder_keep,
    builder_setter,
    date,
    date_with_setters,
    date_with_value,
    jiff_date,
    i64_of,
    rem_euclid,
)
from .spec import Case, NANOSECONDS_PER_CIVIL_DAY, SECONDS_PER_CIVIL_DAY, error, function, option, struct

# setting `TimeWith::subsec_nanosecond` with one of the subsecond parts
error("time_with_millisecond")
error("time_with_microsecond")
error("time_with_nanosecond")

# jiff-core's `(TimeSecond, i32)` / `(TimeNanosecond, i64)` of `overflowing_add`
struct("time_second_overflow", ("second", "i32"), ("days", "i32"))
struct("time_nanosecond_overflow", ("nanosecond", "i64"), ("days", "i64"))

TIME_WITH_FIELDS = [
    ("hour", "i8"),
    ("minute", "i8"),
    ("second", "i8"),
    ("millisecond", "i16"),
    ("microsecond", "i16"),
    ("nanosecond", "i16"),
    ("subsec_nanosecond", "i32"),
]
TIME_WITH = struct(
    "time_with_builder", ("original", TIME), *[(name, option(type_)) for name, type_ in TIME_WITH_FIELDS]
)
DATETIME_WITH = struct("datetime_with_builder", ("date_with", DATE_WITH), ("time_with", TIME_WITH))

SUBSEC_PARTS = [("millisecond", 1_000_000, 1000), ("microsecond", 1000, 1000), ("nanosecond", 1, 1000)]


def _i64_max(context):
    """`i64::MAX`, built from constants a double holds exactly."""
    constant = constant_of(context, "i64")
    return context.add(
        context.multiply(constant(2**31), constant(2**31)),
        context.subtract(context.multiply(constant(2**31), constant(2**31)), constant(1)),
    )


def _time(context, hour, minute, second, nanosecond):
    return context.new(TIME, hour=hour, minute=minute, second=second, subsec_nanosecond=nanosecond)


@function(
    "time_new", [("hour", "i8"), ("minute", "i8"), ("second", "i8"), ("subsec_nanosecond", "i32")], TIME, fallible=True
)
def time_new(context):
    names = ["hour", "minute", "second", "subsec_nanosecond"]
    checks = [
        statement
        for name in names
        for statement in [
            context.let(name + "_i64", i64_of(context, context.parameter(name))),
            context.check(name + "_i64", name),
        ]
    ]
    return context.sequence(*checks, context.return_(_time(context, *[context.parameter(name) for name in names])))


# (name, hour, minute, second, subsecond nanosecond) of the constant times
TIME_CONSTANTS = [("time_min", 0, 0, 0, 0), ("time_max", 23, 59, 59, 999_999_999)]


def _time_constant(name, *parts):
    @function(name, [], TIME)
    def constant(context):
        return context.return_(
            _time(context, *[context.constant(value, type_) for value, type_ in zip(parts, ["i8", "i8", "i8", "i32"])])
        )


for _constant in TIME_CONSTANTS:
    _time_constant(*_constant)


@function("time_midnight", [], TIME, calls=["time_min"])
def time_midnight(context):
    """Midnight is the minimum time."""
    return context.return_(context.call("time_min"))


def _subsec_part(name, divisor, modulus):
    @function("time_" + name, [("time", TIME)], "i16")
    def part(context):
        nanosecond = context.get(context.parameter("time"), "subsec_nanosecond")
        return context.return_(
            context.wrap(
                context.remainder(
                    context.divide(nanosecond, context.constant(divisor, "i32")), context.constant(modulus, "i32")
                ),
                "i16",
            )
        )


for _part in SUBSEC_PARTS:
    _subsec_part(*_part)


def _time_keep(context, **fields):
    """The time parameter `time` with fields replaced (expressions)."""
    return builder_keep(context, TIME, "time", **fields)


@function(
    "time_replace_subsec_parts",
    [("time", TIME), ("millisecond", "i16"), ("microsecond", "i16"), ("nanosecond", "i16")],
    TIME,
    fallible=True,
)
def time_replace_subsec_parts(context):
    """jiff-core's `Time::with_subsec_parts`."""
    checks = [
        statement
        for name, _, _ in SUBSEC_PARTS
        for statement in [
            context.let(name + "_i64", i64_of(context, context.parameter(name))),
            context.check(name + "_i64", name),
        ]
    ]
    total = None
    for name, multiple, _ in SUBSEC_PARTS:
        part = context.multiply(context.wrap(context.parameter(name), "i32"), context.constant(multiple, "i32"))
        total = part if total is None else context.add(total, part)
    return context.sequence(*checks, context.return_(_time_keep(context, subsec_nanosecond=total)))


@function("time_replace_subsec_nanosecond", [("time", TIME), ("subsec_nanosecond", "i32")], TIME, fallible=True)
def time_replace_subsec_nanosecond(context):
    """jiff-core's `Time::with_subsec_nanosecond`."""
    return context.sequence(
        context.let("subsec_nanosecond_i64", i64_of(context, context.parameter("subsec_nanosecond"))),
        context.check("subsec_nanosecond_i64", "subsec_nanosecond"),
        context.return_(_time_keep(context, subsec_nanosecond=context.parameter("subsec_nanosecond"))),
    )


# (unit name, its primitive, (field, its multiple in the unit) from the hour down)
CIVIL_DAY_UNITS = [
    ("second", "i32", [("hour", 3600), ("minute", 60), ("second", 1)]),
    ("nanosecond", "i64", [("hour", 3_600_000_000_000), ("minute", 60_000_000_000), ("second", 1_000_000_000)]),
]


def _civil_day_unit(unit, primitive, parts):
    """`time_to_<unit>` (jiff-core's `Time::to_<unit>`), `time_<unit>_to_time` (`Time<Unit>::to_time`, of a valid
    value) and `time_from_<unit>` (jiff's `Time::from_<unit>`, checked)."""

    @function("time_to_" + unit, [("time", TIME)], primitive)
    def to_unit(context):
        total = None
        for field, multiple in parts:
            part = context.multiply(
                context.wrap(context.get(context.parameter("time"), field), primitive),
                context.constant(multiple, primitive),
            )
            total = part if total is None else context.add(total, part)
        if unit == "nanosecond":
            total = context.add(
                total, context.wrap(context.get(context.parameter("time"), "subsec_nanosecond"), primitive)
            )
        return context.return_(total)

    @function("time_" + unit + "_to_time", [(unit, primitive)], TIME)
    def to_time(context):
        constant = constant_of(context, primitive)

        def value():
            return context.use("value")

        def field(i):
            """The field `i` (from the hour): the value modulo the next larger field's multiple, divided by its own."""
            larger = parts[i - 1][1] if i else 86400 * parts[2][1]
            return context.wrap(
                context.divide(context.remainder(value(), constant(larger)), constant(parts[i][1])), "i8"
            )

        subsec = (
            context.constant(0, "i32")
            if unit == "second"
            else context.wrap(context.remainder(value(), constant(parts[2][1])), "i32")
        )
        return context.sequence(
            context.let("value", context.parameter(unit)),
            context.return_(_time(context, field(0), field(1), field(2), subsec)),
        )

    @function("time_from_" + unit, [(unit, primitive)], TIME, fallible=True, calls=["time_" + unit + "_to_time"])
    def from_unit(context):
        return context.sequence(
            context.let(unit + "_i64", i64_of(context, context.parameter(unit))),
            context.check(unit + "_i64", "civil_day_" + unit),
            context.return_(context.call("time_" + unit + "_to_time", context.parameter(unit))),
        )

    @function(
        "time_" + unit + "_overflowing_add",
        [(unit, primitive), (unit + "s", primitive)],
        "time_" + unit + "_overflow",
        fallible=True,
    )
    def overflowing_add(context):
        """jiff-core's `Time<Unit>::overflowing_add` (`<unit>` a valid value): fails when the sum overflows."""
        per_day = SECONDS_PER_CIVIL_DAY if unit == "second" else NANOSECONDS_PER_CIVIL_DAY
        constant = constant_of(context, "i64")
        if unit == "second":

            def sum_():
                return context.add(
                    i64_of(context, context.parameter(unit)), i64_of(context, context.parameter(unit + "s"))
                )

            overflows = context.or_(
                context.less(sum_(), constant(-(2**31))), context.greater(sum_(), constant(2**31 - 1))
            )
        else:
            overflows = context.greater(
                context.parameter(unit + "s"), context.subtract(_i64_max(context), context.parameter(unit))
            )
        return context.sequence(
            context.if_(overflows, context.fail_bounds("civil_day_" + unit)),
            context.let(
                "sum",
                context.add(i64_of(context, context.parameter(unit)), i64_of(context, context.parameter(unit + "s"))),
            ),
            context.let("remainder", context.use("sum")),
            rem_euclid(context, "remainder", per_day, "i64"),
            context.let(
                "days",
                context.divide(context.subtract(context.use("sum"), context.use("remainder")), constant(per_day)),
            ),
            context.return_(
                context.new(
                    "time_" + unit + "_overflow",
                    **{
                        unit: context.wrap(context.use("remainder"), primitive),
                        "days": context.wrap(context.use("days"), primitive),
                    },
                )
            ),
        )

    @function(
        "time_wrapping_add_" + unit + "s",
        [("time", TIME), (unit + "s", "i64")],
        TIME,
        calls=["time_to_" + unit, "time_" + unit + "_to_time"],
    )
    def wrapping_add(context):
        """jiff's `Time::wrapping_add` of a `SignedDuration` of whole `<unit>`s: the sum modulo a civil day (the
        amount reduced first, so nothing overflows)."""
        per_day = SECONDS_PER_CIVIL_DAY if unit == "second" else NANOSECONDS_PER_CIVIL_DAY
        constant = constant_of(context, "i64")

        def end_time():
            return context.call("time_" + unit + "_to_time", context.wrap(context.use("end"), primitive))

        end = end_time()
        if unit == "second":
            end = builder_keep(
                context,
                TIME,
                "time",
                **{field: context.get(end_time(), field) for field in ["hour", "minute", "second"]},
            )
        return context.sequence(
            context.let(
                "end",
                context.add(
                    i64_of(context, context.call("time_to_" + unit, context.parameter("time"))),
                    context.remainder(context.parameter(unit + "s"), constant(per_day)),
                ),
            ),
            rem_euclid(context, "end", per_day, "i64"),
            context.return_(end),
        )


for _unit in CIVIL_DAY_UNITS:
    _civil_day_unit(*_unit)


# --- datetimes ---


@function("datetime_from_parts", [("date", DATE), ("time", TIME)], DATETIME)
def datetime_from_parts(context):
    return context.return_(context.new(DATETIME, date=context.parameter("date"), time=context.parameter("time")))


@function("date_to_datetime", [("date", DATE), ("time", TIME)], DATETIME, calls=["datetime_from_parts"])
def date_to_datetime(context):
    return context.return_(context.call("datetime_from_parts", context.parameter("date"), context.parameter("time")))


@function("time_to_datetime", [("time", TIME), ("date", DATE)], DATETIME, calls=["datetime_from_parts"])
def time_to_datetime(context):
    return context.return_(context.call("datetime_from_parts", context.parameter("date"), context.parameter("time")))


DATE_PARAMETERS = [("year", "i16"), ("month", "i8"), ("day", "i8")]
TIME_PARAMETERS = [("hour", "i8"), ("minute", "i8"), ("second", "i8"), ("subsec_nanosecond", "i32")]


def _parameters(context, parameters):
    return [context.parameter(name) for name, _ in parameters]


@function(
    "date_at", [("date", DATE)] + TIME_PARAMETERS, DATETIME, fallible=True, calls=["time_new", "datetime_from_parts"]
)
def date_at(context):
    return context.return_(
        context.call(
            "datetime_from_parts",
            context.parameter("date"),
            context.call("time_new", *_parameters(context, TIME_PARAMETERS)),
        )
    )


@function(
    "time_on", [("time", TIME)] + DATE_PARAMETERS, DATETIME, fallible=True, calls=["date_new", "datetime_from_parts"]
)
def time_on(context):
    return context.return_(
        context.call(
            "datetime_from_parts",
            context.call("date_new", *_parameters(context, DATE_PARAMETERS)),
            context.parameter("time"),
        )
    )


@function("datetime_new", DATE_PARAMETERS + TIME_PARAMETERS, DATETIME, fallible=True, calls=["date_new", "time_new"])
def datetime_new(context):
    return context.sequence(
        context.let("date", context.call("date_new", *_parameters(context, DATE_PARAMETERS))),
        context.return_(
            context.new(
                DATETIME,
                date=context.use("date"),
                time=context.call("time_new", *_parameters(context, TIME_PARAMETERS)),
            )
        ),
    )


# (name, date constant, time constant)
DATETIME_CONSTANTS = [
    ("datetime_min", "date_min", "time_min"),
    ("datetime_max", "date_max", "time_max"),
    ("datetime_zero", "date_zero", "time_min"),
]


def _datetime_constant(name, date_constant, time_constant):
    @function(name, [], DATETIME, calls=[date_constant, time_constant])
    def constant(context):
        return context.return_(
            context.new(DATETIME, date=context.call(date_constant), time=context.call(time_constant))
        )


for _constant in DATETIME_CONSTANTS:
    _datetime_constant(*_constant)


def _datetime_part(context, part):
    return context.get(context.parameter("datetime"), part)


def _datetime_query(name, part, return_type):
    """`datetime_<name>`: the `<part>_<name>` of the datetime's date or time."""

    @function("datetime_" + name, [("datetime", DATETIME)], return_type, calls=[part + "_" + name])
    def query(context):
        return context.return_(context.call(part + "_" + name, _datetime_part(context, part)))


for _name, _return_type in [
    ("era_year", ERA_YEAR),
    ("weekday", WEEKDAY),
    ("day_of_year", "i16"),
    ("day_of_year_no_leap", option("i16")),
    ("days_in_month", "i8"),
    ("days_in_year", "i16"),
    ("in_leap_year", "bool"),
    ("iso_week_date", ISO_WEEK_DATE),
]:
    _datetime_query(_name, "date", _return_type)
for _name, _, _ in SUBSEC_PARTS:
    _datetime_query(_name, "time", "i16")


def _datetime_date_map(name, parameters, fallible):
    """`datetime_<name>`: the datetime with its date the `date_<name>` of it, its time kept."""

    @function(
        "datetime_" + name, [("datetime", DATETIME)] + parameters, DATETIME, fallible=fallible, calls=["date_" + name]
    )
    def date_map(context):
        return context.return_(
            context.new(
                DATETIME,
                date=context.call("date_" + name, _datetime_part(context, "date"), *_parameters(context, parameters)),
                time=_datetime_part(context, "time"),
            )
        )


for _name in ["first_of_month", "last_of_month", "first_of_year", "last_of_year"]:
    _datetime_date_map(_name, [], False)
for _name in ["tomorrow", "yesterday"]:
    _datetime_date_map(_name, [], True)
_datetime_date_map("nth_weekday_of_month", [("nth", "i8"), ("weekday", WEEKDAY)], True)
_datetime_date_map("nth_weekday", [("nth", "i32"), ("weekday", WEEKDAY)], True)


def _datetime_day_bound(name, time_constant):
    @function("datetime_" + name, [("datetime", DATETIME)], DATETIME, calls=[time_constant])
    def day_bound(context):
        return context.return_(
            context.new(DATETIME, date=_datetime_part(context, "date"), time=context.call(time_constant))
        )


_datetime_day_bound("start_of_day", "time_min")
_datetime_day_bound("end_of_day", "time_max")


@function(
    "datetime_checked_add_seconds",
    [("datetime", DATETIME), ("seconds", "i32")],
    DATETIME,
    fallible=True,
    calls=["time_to_second", "time_second_overflowing_add", "date_checked_add_days", "time_second_to_time"],
)
def datetime_checked_add_seconds(context):
    """jiff-core's `DateTime::checked_add_seconds`."""
    sum_ = context.call(
        "time_second_overflowing_add",
        context.call("time_to_second", _datetime_part(context, "time")),
        context.parameter("seconds"),
    )

    def time_field(field):
        return context.get(context.use("sum_time"), field)

    return context.sequence(
        context.let("sum", sum_),
        context.let(
            "date",
            context.call(
                "date_checked_add_days", _datetime_part(context, "date"), context.get(context.use("sum"), "days")
            ),
        ),
        context.let("sum_time", context.call("time_second_to_time", context.get(context.use("sum"), "second"))),
        context.let(
            "time",
            _time(
                context,
                time_field("hour"),
                time_field("minute"),
                time_field("second"),
                context.get(_datetime_part(context, "time"), "subsec_nanosecond"),
            ),
        ),
        context.return_(context.new(DATETIME, date=context.use("date"), time=context.use("time"))),
    )


# --- TimeWith (jiff's `Time::with()`) and DateTimeWith (`DateTime::with()`) ---


def _time_with_builder(context, original):
    return context.new(
        TIME_WITH, original=original, **{name: context.none(option(type_)) for name, type_ in TIME_WITH_FIELDS}
    )


@function("time_with", [("time", TIME)], TIME_WITH)
def time_with(context):
    return context.return_(_time_with_builder(context, context.parameter("time")))


for _field, _type in TIME_WITH_FIELDS:
    builder_setter(
        "time_with_" + _field,
        TIME_WITH,
        [(_field, _type)],
        {_field: lambda context, name=_field, type_=_type: context.some(option(type_), context.parameter(name))},
    )


@function(
    "time_with_build",
    [("builder", TIME_WITH)],
    TIME,
    fallible=True,
    calls=["time_new", "time_replace_subsec_parts"] + ["time_" + name for name, _, _ in SUBSEC_PARTS],
)
def time_with_build(context):
    def builder_field(field):
        return context.get(context.parameter("builder"), field)

    def value(name, original):
        return context.let(
            name,
            context.match(
                builder_field(name), [("some", context.use(name + "_value")), ("none", original)], bind=name + "_value"
            ),
        )

    clock_fields = ["hour", "minute", "second"]
    values = [value(name, context.get(builder_field("original"), name)) for name in clock_fields]
    values += [value(name, context.call("time_" + name, builder_field("original"))) for name, _, _ in SUBSEC_PARTS]
    illegal = [
        context.match(builder_field(name), [("some", context.fail("time_with_" + name)), ("none", context.sequence())])
        for name, _, _ in SUBSEC_PARTS
    ]
    whole = context.call("time_new", *[context.use(name) for name in clock_fields], context.constant(0, "i32"))
    subsec = context.sequence(
        *illegal,
        context.return_(
            context.call("time_new", *[context.use(name) for name in clock_fields], context.use("subsec_nanosecond"))
        ),
    )
    return context.sequence(
        *values,
        context.match(
            builder_field("subsec_nanosecond"),
            [("some", subsec), ("none", context.sequence())],
            bind="subsec_nanosecond",
        ),
        context.return_(
            context.call("time_replace_subsec_parts", whole, *[context.use(name) for name, _, _ in SUBSEC_PARTS])
        ),
    )


@function("datetime_with", [("datetime", DATETIME)], DATETIME_WITH, calls=["date_with", "time_with"])
def datetime_with(context):
    return context.return_(
        context.new(
            DATETIME_WITH,
            date_with=context.call("date_with", _datetime_part(context, "date")),
            time_with=context.call("time_with", _datetime_part(context, "time")),
        )
    )


def _datetime_with_part(name, part, callee, parameters, keep):
    """`datetime_with_<name>`: the builder with its `<part>_with` the `callee` of (the part when `keep`, then) the
    parameters."""

    def made(context):
        arguments = ([context.get(context.parameter("builder"), part + "_with")] if keep else []) + _parameters(
            context, parameters
        )
        return context.call(callee, *arguments)

    builder_setter("datetime_with_" + name, DATETIME_WITH, parameters, {part + "_with": made}, calls=[callee])


_datetime_with_part("date", "date", "date_with", [("date", DATE)], False)
_datetime_with_part("time", "time", "time_with", [("time", TIME)], False)
for _name, _params, _ in DATE_WITH_SETTERS:
    _datetime_with_part(_name, "date", "date_with_" + _name, _params, True)
for _field, _type in TIME_WITH_FIELDS:
    _datetime_with_part(_field, "time", "time_with_" + _field, [(_field, _type)], True)


@function(
    "datetime_with_build",
    [("builder", DATETIME_WITH)],
    DATETIME,
    fallible=True,
    calls=["date_with_build", "time_with_build"],
)
def datetime_with_build(context):
    def builder_field(field):
        return context.get(context.parameter("builder"), field)

    return context.sequence(
        context.let("date", context.call("date_with_build", builder_field("date_with"))),
        context.return_(
            context.new(
                DATETIME, date=context.use("date"), time=context.call("time_with_build", builder_field("time_with"))
            )
        ),
    )


# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function_name, *args):
    CASES.append(Case(function_name, list(args)))


def time(hour, minute, second, nanosecond):
    return {"hour": hour, "minute": minute, "second": second, "subsec_nanosecond": nanosecond}


def datetime_value(date, time):
    return {"date": date, "time": time}


def time_with_value(original, **set_):
    out = {"original": original}
    for name, _ in TIME_WITH_FIELDS:
        out[name] = {"some": set_[name]} if name in set_ else NONE
    return out


NANOSECONDS_PER_DAY = NANOSECONDS_PER_CIVIL_DAY
TIMES = [time(0, 0, 0, 0), time(23, 59, 59, 999_999_999), time(12, 30, 45, 123_456_789), time(1, 2, 3, 4)]
for arguments in [(0, 0, 0, 0), (23, 59, 59, 999_999_999), (24, 0, 0, 0), (-1, 0, 0, 0), (0, 60, 0, 0), (0, -1, 0, 0)]:
    case("time_new", *arguments)
for arguments in [(0, 0, 60, 0), (0, 0, -1, 0), (0, 0, 0, 1_000_000_000), (0, 0, 0, -1), (12, 30, 45, 123_456_789)]:
    case("time_new", *arguments)
for name in ["time_min", "time_midnight", "time_max"] + [name for name, *_ in DATETIME_CONSTANTS]:
    case(name)
for case_time in TIMES:
    for function_name in [
        "time_millisecond",
        "time_microsecond",
        "time_nanosecond",
        "time_to_second",
        "time_to_nanosecond",
    ]:
        case(function_name, case_time)
    case("time_with", case_time)
for second in [0, 86399, 86400, -1, 3661, 45296]:
    case("time_from_second", second)
    if 0 <= second < 86400:
        case("time_second_to_time", second)
for nanosecond in [0, NANOSECONDS_PER_DAY - 1, NANOSECONDS_PER_DAY, -1, 3_661_000_000_001, 45_296_123_456_789]:
    case("time_from_nanosecond", nanosecond)
    if 0 <= nanosecond < NANOSECONDS_PER_DAY:
        case("time_nanosecond_to_time", nanosecond)
for second, amount in [
    (0, 0),
    (86399, 1),
    (0, -1),
    (0, 2**31 - 1),
    (1, 2**31 - 1),
    (0, -(2**31)),
    (86399, -(2**31)),
    (45296, 259205),
]:
    case("time_second_overflowing_add", second, amount)
case("time_second_overflowing_add", 45296, -259205)
for nanosecond, amount in [
    (0, 0),
    (NANOSECONDS_PER_DAY - 1, 1),
    (0, -1),
    (5, 2**53),
    (5, -(2**53)),
    (45_296_123_456_789, -5 * NANOSECONDS_PER_DAY - 7),
]:
    case("time_nanosecond_overflowing_add", nanosecond, amount)
for case_time in TIMES[:3]:
    for amount in [0, 1, -1, NANOSECONDS_PER_DAY, -NANOSECONDS_PER_DAY, 2**53, -(2**53), 123_456_789_012]:
        case("time_wrapping_add_nanoseconds", case_time, amount)
    for amount in [0, 1, -1, 86400, -86401, 2**53, -(2**53)]:
        case("time_wrapping_add_seconds", case_time, amount)
for parts in [(1, 2, 3), (999, 999, 999), (1000, 0, 0), (0, 1000, 0), (0, 0, 1000), (-1, 0, 0)]:
    case("time_replace_subsec_parts", TIMES[2], *parts)
for nanosecond in [0, 999_999_999, 1_000_000_000, -1]:
    case("time_replace_subsec_nanosecond", TIMES[2], nanosecond)

CASE_DATE = date(2024, 2, 29)
for case_time in TIMES[1:3]:
    case("time_to_datetime", case_time, CASE_DATE)
    case("date_to_datetime", CASE_DATE, case_time)
    case("datetime_from_parts", CASE_DATE, case_time)
for arguments in [(2024, 2, 29), (2023, 2, 29), (10000, 1, 1)]:
    case("time_on", TIMES[2], *arguments)
for arguments in [(1, 2, 3, 4), (24, 0, 0, 0), (0, 0, 0, 1_000_000_000)]:
    case("date_at", CASE_DATE, *arguments)
for arguments in [
    (2024, 2, 29, 1, 2, 3, 4),
    (2023, 2, 29, 1, 2, 3, 4),
    (2024, 2, 29, 24, 0, 0, 0),
    (2023, 2, 29, 24, 0, 0, 0),
]:
    case("datetime_new", *arguments)

DATETIMES = [
    datetime_value(CASE_DATE, TIMES[2]),
    datetime_value(date(9999, 12, 31), TIMES[1]),
    datetime_value(date(-9999, 1, 1), TIMES[0]),
    datetime_value(date(2023, 12, 31), TIMES[3]),
]
DATETIME_UNARY = [
    "era_year",
    "weekday",
    "day_of_year",
    "day_of_year_no_leap",
    "days_in_month",
    "days_in_year",
    "in_leap_year",
    "iso_week_date",
]
DATETIME_UNARY += [name for name, _, _ in SUBSEC_PARTS]
DATETIME_UNARY += ["first_of_month", "last_of_month", "first_of_year", "last_of_year", "tomorrow", "yesterday"]
DATETIME_UNARY += ["start_of_day", "end_of_day", "with"]
for case_datetime in DATETIMES:
    for name in DATETIME_UNARY:
        case("datetime_" + name, case_datetime)
    for nth, weekday in [(1, "monday"), (5, "friday"), (-1, "sunday"), (0, "monday")]:
        case("datetime_nth_weekday_of_month", case_datetime, nth, weekday)
    for nth, weekday in [(1, "friday"), (-1, "monday"), (2, "friday")]:
        case("datetime_nth_weekday", case_datetime, nth, weekday)
    for amount in [0, 1, -1, 86400, -86400, 2**31 - 1, -(2**31), 3600]:
        case("datetime_checked_add_seconds", case_datetime, amount)

TIME_WITH_BASE = time_with_value(TIMES[2])
for field, _ in TIME_WITH_FIELDS:
    case("time_with_" + field, TIME_WITH_BASE, 7)
for set_ in [
    {},
    {"hour": 5},
    {"hour": 24},
    {"minute": 60},
    {"second": 61},
    {"millisecond": 5},
    {"millisecond": 1000},
    {"microsecond": 7, "nanosecond": 9},
    {"subsec_nanosecond": 5},
    {"subsec_nanosecond": 5, "millisecond": 1},
    {"subsec_nanosecond": 5, "microsecond": 1},
    {"subsec_nanosecond": 5, "nanosecond": 1},
    {"subsec_nanosecond": 1_000_000_000},
    {"hour": 24, "subsec_nanosecond": 5, "millisecond": 1},
]:
    case("time_with_build", time_with_value(TIMES[2], **set_))


def datetime_with_value(date, time, date_set=None, time_set=None):
    return {
        "date_with": date_with_value(date, **(date_set or {})),
        "time_with": time_with_value(time, **(time_set or {})),
    }


DATETIME_WITH_BASE = datetime_with_value(CASE_DATE, TIMES[2])
case("datetime_with_date", DATETIME_WITH_BASE, date(2023, 1, 1))
case("datetime_with_date", datetime_with_value(CASE_DATE, TIMES[2], {"year": 5}), date(2023, 1, 1))
case("datetime_with_time", datetime_with_value(CASE_DATE, TIMES[2], None, {"hour": 5}), TIMES[3])
for name, parameters, _ in DATE_WITH_SETTERS:
    case("datetime_with_" + name, DATETIME_WITH_BASE, *[{"era": "bce"}.get(name, 7) for name, _ in parameters])
for field, _ in TIME_WITH_FIELDS:
    case("datetime_with_" + field, DATETIME_WITH_BASE, 7)
for date_set, time_set in [
    (None, None),
    ({"year": 2023}, None),
    ({"year": 2023, "day_of_year": 366}, None),
    (None, {"hour": 24}),
    ({"month": 13}, {"hour": 24}),
    ({"era_year": (5, "bce"), "day_of_year_no_leap": 60}, {"millisecond": 1, "nanosecond": 2}),
]:
    case("datetime_with_build", datetime_with_value(CASE_DATE, TIMES[2], date_set, time_set))


# --- the oracle (oracle.py) ---


def _jiff_time(argument):
    return "jiff::civil::Time::new({a[hour]}, {a[minute]}, {a[second]}, {a[subsec_nanosecond]}).unwrap()".format(
        a=argument
    )


def _jiff_datetime(argument):
    return "jiff::civil::DateTime::from_parts({}, {})".format(jiff_date(argument["date"]), _jiff_time(argument["time"]))


def _time_with_setters(builder_value):
    return "".join(
        ".{}({})".format(name, builder_value[name]["some"])
        for name, _ in TIME_WITH_FIELDS
        if "some" in builder_value[name]
    )


def _jiff_datetime_with(builder_value):
    parts = jiff_date(builder_value["date_with"]["original"]), _jiff_time(builder_value["time_with"]["original"])
    setters = date_with_setters(builder_value["date_with"]) + _time_with_setters(builder_value["time_with"])
    return "jiff::civil::DateTime::from_parts({}, {}).with()".format(*parts) + setters


ORACLE = {
    "time_new": "jiff::civil::Time::new({a0}, {a1}, {a2}, {a3})",
    "time_min": "jiff::civil::Time::MIN",
    "time_midnight": "jiff::civil::Time::midnight()",
    "time_max": "jiff::civil::Time::MAX",
    "time_replace_subsec_parts": "jt({T0}).with_subsec_parts({a1}, {a2}, {a3})",
    "time_replace_subsec_nanosecond": "jt({T0}).with_subsec_nanosecond({a1})",
    "time_to_second": "jt({T0}).to_second().second()",
    "time_to_nanosecond": "jt({T0}).to_nanosecond().nanosecond()",
    "time_second_to_time": "jiff_core::civil::TimeSecond::new({a0}).unwrap().to_time()",
    "time_nanosecond_to_time": "jiff_core::civil::TimeNanosecond::new({a0}).unwrap().to_time()",
    "time_from_second": "jiff_core::civil::TimeSecond::new({a0}).map(|s| s.to_time())",
    "time_from_nanosecond": "jiff_core::civil::TimeNanosecond::new({a0}).map(|s| s.to_time())",
    "time_second_overflowing_add": "jiff_core::civil::TimeSecond::new({a0}).unwrap().overflowing_add({a1})"
    '.map(|(s, d)| Overflow("second", s.second() as i64, d as i64))',
    "time_nanosecond_overflowing_add": "jiff_core::civil::TimeNanosecond::new({a0}).unwrap().overflowing_add({a1})"
    '.map(|(s, d)| Overflow("nanosecond", s.nanosecond(), d))',
    "time_wrapping_add_nanoseconds": "{T0}.wrapping_add(jiff::SignedDuration::from_nanos({a1}))",
    "time_wrapping_add_seconds": "{T0}.wrapping_add(jiff::SignedDuration::from_secs({a1}))",
    "datetime_from_parts": "jiff::civil::DateTime::from_parts({D0}, {T1})",
    "date_to_datetime": "{D0}.to_datetime({T1})",
    "time_to_datetime": "{T0}.to_datetime({D1})",
    "date_at": "jiff::civil::Time::new({a1}, {a2}, {a3}, {a4}).map(|_| {D0}.at({a1}, {a2}, {a3}, {a4}))",
    "time_on": "jiff::civil::Date::new({a1}, {a2}, {a3}).map(|_| {T0}.on({a1}, {a2}, {a3}))",
    "datetime_new": "jiff::civil::DateTime::new({a0}, {a1}, {a2}, {a3}, {a4}, {a5}, {a6})",
    "datetime_min": "jiff::civil::DateTime::MIN",
    "datetime_max": "jiff::civil::DateTime::MAX",
    "datetime_zero": "jiff::civil::DateTime::ZERO",
    "datetime_nth_weekday_of_month": "{DT0}.nth_weekday_of_month({a1}, jiff::civil::Weekday::{W2})",
    "datetime_nth_weekday": "{DT0}.nth_weekday({a1}, jiff::civil::Weekday::{W2})",
    "datetime_checked_add_seconds": "jdt({DT0}).checked_add_seconds({a1})",
    "time_with": "{T0}.with()",
    "time_with_build": "{TW0}.build()",
    "datetime_with_date": "{DTW0}.date({D1})",
    "datetime_with_time": "{DTW0}.time({T1})",
    "datetime_with_era_year": "{DTW0}.era_year({a1}, jiff::civil::Era::{E2})",
    "datetime_with_build": "{DTW0}.build()",
}
for _name in [name for name, _, _ in SUBSEC_PARTS]:
    ORACLE["time_" + _name] = "{T0}." + _name + "()"
for _name in DATETIME_UNARY:
    ORACLE["datetime_" + _name] = "{DT0}." + _name + "()"
for _field, _ in TIME_WITH_FIELDS:
    ORACLE["time_with_" + _field] = "{TW0}." + _field + "({a1})"
for _field in [name for name, _, _ in DATE_WITH_SETTERS if name != "era_year"] + [name for name, _ in TIME_WITH_FIELDS]:
    ORACLE["datetime_with_" + _field] = "{DTW0}." + _field + "({a1})"

ORACLE_ARGS = {
    "time": ("T", _jiff_time),
    "datetime": ("DT", _jiff_datetime),
    "time_with_builder": (
        "TW",
        lambda builder_value: _jiff_time(builder_value["original"]) + ".with()" + _time_with_setters(builder_value),
    ),
    "datetime_with_builder": ("DTW", _jiff_datetime_with),
}

ORACLE_ENUM_ARGS = {}

# `jt`/`jdt`: a jiff time/datetime as jiff-core's; `Overflow`: an `overflowing_add` result (the overflow structs);
# `time_with_json`: a `TimeWith`'s `Debug` text as a `time_with_builder`.
ORACLE_OUT = """
fn jt(t: jiff::civil::Time) -> jiff_core::civil::Time {
    jiff_core::civil::Time::new(t.hour(), t.minute(), t.second(), t.subsec_nanosecond()).unwrap()
}

fn jdt(dt: jiff::civil::DateTime) -> jiff_core::civil::DateTime {
    jiff_core::civil::DateTime::from_parts(jd(dt.date()), jt(dt.time()))
}

struct Overflow(&'static str, i64, i64);

impl Out for Overflow {
    fn out(&self) -> String {
        format!("{{\\"{}\\":{},\\"days\\":{}}}", self.0, self.1, self.2)
    }
}

fn time_json(h: i8, m: i8, s: i8, ns: i32) -> String {
    format!("{{\\"hour\\":{},\\"minute\\":{},\\"second\\":{},\\"subsec_nanosecond\\":{}}}", h, m, s, ns)
}

fn time_with_json(s: &str) -> String {
    let original: jiff::civil::Time = dbg_field(s, "original").parse().unwrap();
    let mut out = format!("{{\\"original\\":{}", original.out());
    for name in ["hour", "minute", "second", "millisecond", "microsecond", "nanosecond", "subsec_nanosecond"] {
        out += &format!(",\\"{}\\":{}", name, dbg_option(dbg_field(s, name)));
    }
    out + "}"
}

impl Out for jiff::civil::Time {
    fn out(&self) -> String {
        time_json(self.hour(), self.minute(), self.second(), self.subsec_nanosecond())
    }
}

impl Out for jiff_core::civil::Time {
    fn out(&self) -> String {
        time_json(self.hour(), self.minute(), self.second(), self.subsec_nanosecond())
    }
}

impl Out for jiff::civil::DateTime {
    fn out(&self) -> String {
        format!("{{\\"date\\":{},\\"time\\":{}}}", self.date().out(), self.time().out())
    }
}

impl Out for jiff_core::civil::DateTime {
    fn out(&self) -> String {
        format!("{{\\"date\\":{},\\"time\\":{}}}", self.date().out(), self.time().out())
    }
}

impl Out for jiff::civil::TimeWith {
    fn out(&self) -> String {
        time_with_json(&format!("{:?}", self))
    }
}

impl Out for jiff::civil::DateTimeWith {
    fn out(&self) -> String {
        let s = format!("{:?}", self);
        format!(
            "{{\\"date_with\\":{},\\"time_with\\":{}}}",
            date_with_json(dbg_field(&s, "date_with")),
            time_with_json(dbg_field(&s, "time_with"))
        )
    }
}
"""
