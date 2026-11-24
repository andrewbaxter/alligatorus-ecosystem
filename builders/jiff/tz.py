"""Time zones (jiff tz/timezone.rs `TimeZone`, tz/ambiguous.rs, and tz/offset.rs's `Dst`, `OffsetConflict`,
`Offset::to_time_zone` and `Display`), over the offset, posix and tzif areas.

A time zone is the enum `time_zone`: `utc`, `unknown`, `fixed(offset)` (never zero: `TimeZone::fixed` of a zero
offset is `utc`), `posix` and `tzif`, each a counted value (spec.shared_: jiff's `Arc`) owning what it was made
from, so a zone is never copied but cloned (`time_zone_clone`, counting once more; jiff's `Clone`) or borrowed
(spec.ref_). A POSIX zone owns its text (`time_zone_posix_owned`) and is read as its parse (posix.py's `posix_tz`,
whose abbreviations view the text: `posix_zone_view`); a TZif zone owns the TZif data and its name
(`time_zone_tzif_owned`) and is read as `time_zone_tzif_data` (`tzif_zone_view`): views of them and their parse
(tzif.py's `tzif`, whose POSIX footer views the data). A constructor copies the text or data it is given (jiff parses
into owned data). The lookups dispatch to the kind's own: tzif.py's and posix.py's.

jiff's `TimeZoneOffsetInfo` is `time_zone_info`, whose abbreviation is the enum `time_zone_abbreviation`: the text of
a POSIX or TZif zone's (or `"UTC"`), or the offset of a fixed zone, whose abbreviation jiff prints from the offset
(the core makes no text: `time_zone_abbreviation_print` prints either as jiff's `abbreviation()` gives it).

The iterators `preceding`/`following` are `time_zone_preceding`/`time_zone_following`: the first transition before
(after) the timestamp, none when there is none; the next one is the same function at the transition's timestamp
(jiff's iterator state is that timestamp). `OffsetConflict::resolve` yields `AmbiguousZoned`, whose datetime and
offset are `offset_conflict_resolve`'s `ambiguous_timestamp` (the zone is the caller's argument): `Zoned` is the next
phase. An error naming the time zone (its diagnostic name, text only) keeps the offsets alone."""

import calendar
import struct as python_struct
import time

from . import tz_data
from .civil import DATETIME
from .offset import OFFSET
from .posix import AMBIGUOUS, AMBIGUOUS_PAIR, DST_KIND, OPTION_TRANSITION, TZ, tz_of, tz_text
from .spec import (
    FIXTURES,
    handle,
    ref_,
    OFFSET_TOTAL_SECONDS_MAX,
    UNIX_EPOCH_SECONDS_MAX,
    UNIX_EPOCH_SECONDS_MIN,
    Case,
    enum,
    error,
    fixture,
    function,
    option,
    struct,
)
from .spec import case_timestamp, case_utc, case_wall, case_wall_of
from .text import SINK, TEXT, done, push
from .timestamp import TIMESTAMP
from .tzif import BYTES, TZIF, tzif_of
from .tzif import _transitions as tzif_transitions

OPTION_TEXT = option(TEXT)
# `name`: none for an unnamed zone (jiff's `tzif_system`: TZif data read from the system without a name)
TZIF_ZONE = struct("time_zone_tzif_data", ("name", OPTION_TEXT), ("data", BYTES), ("tzif", TZIF))
TZIF_OWNED = struct("time_zone_tzif_owned", ("name", option("text_buffer")), ("data", "bytes_buffer"), ("tzif", TZIF))
POSIX_OWNED = struct("time_zone_posix_owned", ("text", "text_buffer"), ("tz", TZ))
TZIF_SHARED = handle("tzif_zone", TZIF_OWNED, TZIF_ZONE)
POSIX_SHARED = handle(
    "posix_zone", POSIX_OWNED, TZ, field="tz", owned_json=lambda value: {"text": tz_text(value), "tz": value}
)
TIME_ZONE = enum("time_zone", "utc", "unknown", ("fixed", OFFSET), ("posix", POSIX_SHARED), ("tzif", TZIF_SHARED))
# a borrowed time zone (jiff's `&TimeZone`): what reads one takes
TZ_REF = ref_(TIME_ZONE)
# the calls `_kinds` makes reading a zone
KINDS_CALLS = ["posix_zone_view", "tzif_zone_view"]
ABBREVIATION = enum("time_zone_abbreviation", ("text", TEXT), ("offset", OFFSET))
INFO = struct("time_zone_info", ("offset", OFFSET), ("abbreviation", ABBREVIATION), ("dst", DST_KIND))
AMBIGUOUS_TIMESTAMP = struct("ambiguous_timestamp", ("datetime", DATETIME), ("offset", AMBIGUOUS))
DISAMBIGUATION = enum("disambiguation", "compatible", "earlier", "later", "reject")
CONFLICT = enum("offset_conflict", "always_offset", "always_time_zone", "prefer_offset", "reject")
# the kind a non-fixed time zone's error names (jiff's `kind_description`)
NON_FIXED = enum("time_zone_non_fixed", "iana", "posix")
REJECT = struct("offset_conflict_reject", ("given", OFFSET), ("before", OFFSET), ("after", OFFSET))
REJECT_UNAMBIGUOUS = struct("offset_conflict_reject_unambiguous", ("given", OFFSET), ("offset", OFFSET))

error("time_zone_convert_non_fixed", NON_FIXED)
error("ambiguous_because_fold", AMBIGUOUS_PAIR)
error("ambiguous_because_gap", AMBIGUOUS_PAIR)
error("offset_resolve_reject_fold", REJECT)
error("offset_resolve_reject_gap", REJECT)
error("offset_resolve_reject_unambiguous", REJECT_UNAMBIGUOUS)


def _zero(context):
    return context.new(OFFSET, seconds=context.constant_i32(0))


def _kinds(context, utc, fixed, posix, tzif, unknown=None):
    """`match tz` (the borrowed parameter): `utc()` for UTC and (unless `unknown` is given) the unknown zone,
    `fixed(zone)`, `posix(z)` (the parse), `tzif(data, parsed)` with the TZif zone's parts (thunks making fresh
    expressions: the views `KINDS_CALLS`)."""

    def zone():
        return context.use("zone")

    def view():
        return context.call("tzif_zone_view", zone())

    return context.match(
        context.parameter("tz"),
        [
            ("utc", utc()),
            ("unknown", (unknown or utc)()),
            ("fixed", fixed(zone)),
            ("posix", posix(lambda: context.call("posix_zone_view", zone()))),
            ("tzif", tzif(lambda: context.get(view(), "data"), lambda: context.get(view(), "tzif"))),
        ],
        bind="zone",
    )


@function("time_zone_clone", [("tz", TZ_REF)], TIME_ZONE, calls=["posix_zone_clone", "tzif_zone_clone"])
def time_zone_clone(context):
    """jiff's `Clone`: the same zone, a counted one counted once more."""

    def zone():
        return context.use("zone")

    return context.return_(
        context.match(
            context.parameter("tz"),
            [
                ("utc", context.enum(TIME_ZONE, "utc")),
                ("unknown", context.enum(TIME_ZONE, "unknown")),
                ("fixed", context.enum(TIME_ZONE, "fixed", zone())),
                ("posix", context.enum(TIME_ZONE, "posix", context.call("posix_zone_clone", zone()))),
                ("tzif", context.enum(TIME_ZONE, "tzif", context.call("tzif_zone_clone", zone()))),
            ],
            bind="zone",
        )
    )


# --- construction and accessors ---


@function("time_zone_utc", [], TIME_ZONE)
def time_zone_utc(context):
    return context.return_(context.enum(TIME_ZONE, "utc"))


@function("time_zone_unknown", [], TIME_ZONE)
def time_zone_unknown(context):
    return context.return_(context.enum(TIME_ZONE, "unknown"))


@function("time_zone_fixed", [("offset", OFFSET)], TIME_ZONE)
def time_zone_fixed(context):
    """`TimeZone::fixed`: a zero offset is UTC."""
    return context.sequence(
        context.if_(
            context.equal(context.get(context.parameter("offset"), "seconds"), context.constant_i32(0)),
            context.return_(context.enum(TIME_ZONE, "utc")),
        ),
        context.return_(context.enum(TIME_ZONE, "fixed", context.parameter("offset"))),
    )


@function("offset_to_time_zone", [("offset", OFFSET)], TIME_ZONE, calls=["time_zone_fixed"])
def offset_to_time_zone(context):
    return context.return_(context.call("time_zone_fixed", context.parameter("offset")))


@function(
    "time_zone_posix",
    [("text", TEXT)],
    TIME_ZONE,
    fallible=True,
    calls=["text_buffer_of", "text_buffer_text", "posix_tz_parse", "posix_zone_new"],
)
def time_zone_posix(context):
    """The zone owns a copy of the text, which its parse views."""
    owned = context.new(POSIX_OWNED, text=context.use("owned"), tz=context.use("parsed"))
    return _parsed_zone(context, "posix", ("text", "text_buffer_of", "text_buffer_text", "posix_tz_parse"), owned)


def _parsed_zone(context, kind, read, owned):
    """The body of a zone of the kind `kind` owning what it parses: `read` = (the parameter, the function copying it
    into an owned buffer, bound `owned`, the function viewing that buffer, the parse of the view, bound `parsed`); the
    zone made (`<kind>_zone_new`) of `owned`, its owned record over both."""
    param, copy, view, parse = read
    return context.sequence(
        context.let("owned", context.call(copy, context.parameter(param))),
        context.let("parsed", context.call(parse, context.call(view, context.use("owned")))),
        context.return_(context.enum(TIME_ZONE, kind, context.call(kind + "_zone_new", owned))),
    )


TZIF_CALLS = ["bytes_buffer_of", "bytes_buffer_bytes", "tzif_parse", "tzif_zone_new"]


@function(
    "time_zone_tzif", [("name", TEXT), ("data", BYTES)], TIME_ZONE, fallible=True, calls=TZIF_CALLS + ["text_buffer_of"]
)
def time_zone_tzif(context):
    return _tzif_zone(
        context, lambda: context.some(option("text_buffer"), context.call("text_buffer_of", context.parameter("name")))
    )


def _tzif_zone(context, name):
    """The body parsing the parameter `data` into a TZif zone named `name()` (an option of an owned name): the zone
    owns a copy of the data, which its parse views."""
    owned = context.new(TZIF_OWNED, name=name(), data=context.use("owned"), tzif=context.use("parsed"))
    return _parsed_zone(context, "tzif", ("data", "bytes_buffer_of", "bytes_buffer_bytes", "tzif_parse"), owned)


@function("time_zone_tzif_system", [("data", BYTES)], TIME_ZONE, fallible=True, calls=TZIF_CALLS)
def time_zone_tzif_system(context):
    """jiff's `TimeZone::tzif_system` (crate-private: the system time zone read from a TZif file without a name,
    now.py): the zone without a name."""
    return _tzif_zone(context, lambda: context.none(option("text_buffer")))


@function("time_zone_iana_name", [("tz", TZ_REF)], OPTION_TEXT, calls=["tzif_zone_view"])
def time_zone_iana_name(context):
    """A TZif zone's name (none for an unnamed one), `"UTC"` for UTC, else none (the unknown zone's `Etc/Unknown` is
    no IANA name)."""

    def none(*_):
        return context.none(OPTION_TEXT)

    return context.return_(
        _kinds(
            context,
            lambda: context.some(OPTION_TEXT, context.text_constant("UTC")),
            none,
            none,
            lambda data, parsed: context.get(context.call("tzif_zone_view", context.use("zone")), "name"),
            unknown=none,
        )
    )


@function("time_zone_is_unknown", [("tz", TZ_REF)], "bool")
def time_zone_is_unknown(context):
    def no(*_):
        return context.constant(False, "bool")

    return context.return_(_kinds(context, no, no, no, no, unknown=lambda: context.constant(True, "bool")))


@function("time_zone_to_fixed_offset", [("tz", TZ_REF)], OFFSET, fallible=True)
def time_zone_to_fixed_offset(context):
    return _kinds(
        context,
        lambda: context.return_(_zero(context)),
        lambda zone: context.return_(zone()),
        lambda zone: context.fail("time_zone_convert_non_fixed", context.enum(NON_FIXED, "posix")),
        lambda data, parsed: context.fail("time_zone_convert_non_fixed", context.enum(NON_FIXED, "iana")),
    )


# --- lookups ---


@function(
    "time_zone_to_offset",
    [("tz", TZ_REF), ("timestamp", TIMESTAMP)],
    OFFSET,
    calls=["posix_tz_to_offset", "tzif_to_offset", *KINDS_CALLS],
)
def time_zone_to_offset(context):
    def ts():
        return context.parameter("timestamp")

    return context.return_(
        _kinds(
            context,
            lambda: _zero(context),
            lambda zone: zone(),
            lambda zone: context.call("posix_tz_to_offset", zone(), ts()),
            lambda data, parsed: context.call("tzif_to_offset", data(), parsed(), ts()),
        )
    )


@function(
    "time_zone_to_offset_info",
    [("tz", TZ_REF), ("timestamp", TIMESTAMP)],
    INFO,
    calls=["posix_tz_to_offset_info", "tzif_to_offset_info", *KINDS_CALLS],
)
def time_zone_to_offset_info(context):
    """UTC's abbreviation is `"UTC"` (the unknown zone's too), a fixed zone's its offset."""

    def no():
        return context.enum(DST_KIND, "no")

    def info(offset, abbreviation, dst):
        return context.return_(context.new(INFO, offset=offset, abbreviation=abbreviation, dst=dst))

    def of(found):
        def info_field(field):
            return context.get(context.use("info"), field)

        return context.sequence(
            context.let("info", found),
            info(
                info_field("offset"), context.enum(ABBREVIATION, "text", info_field("abbreviation")), info_field("dst")
            ),
        )

    def ts():
        return context.parameter("timestamp")

    return _kinds(
        context,
        lambda: info(_zero(context), context.enum(ABBREVIATION, "text", context.text_constant("UTC")), no()),
        lambda zone: info(zone(), context.enum(ABBREVIATION, "offset", zone()), no()),
        lambda zone: of(context.call("posix_tz_to_offset_info", zone(), ts())),
        lambda data, parsed: of(context.call("tzif_to_offset_info", data(), parsed(), ts())),
    )


@function(
    "time_zone_to_datetime",
    [("tz", TZ_REF), ("timestamp", TIMESTAMP)],
    DATETIME,
    calls=["time_zone_to_offset", "offset_to_datetime"],
)
def time_zone_to_datetime(context):
    offset = context.call("time_zone_to_offset", context.parameter("tz"), context.parameter("timestamp"))
    return context.return_(context.call("offset_to_datetime", offset, context.parameter("timestamp")))


@function(
    "time_zone_to_ambiguous_timestamp",
    [("tz", TZ_REF), ("datetime", DATETIME)],
    AMBIGUOUS_TIMESTAMP,
    calls=["posix_tz_to_ambiguous_offset", "tzif_to_ambiguous_offset", *KINDS_CALLS],
)
def time_zone_to_ambiguous_timestamp(context):
    def datetime():
        return context.parameter("datetime")

    offset = _kinds(
        context,
        lambda: context.enum(AMBIGUOUS, "unambiguous", _zero(context)),
        lambda zone: context.enum(AMBIGUOUS, "unambiguous", zone()),
        lambda zone: context.call("posix_tz_to_ambiguous_offset", zone(), datetime()),
        lambda data, parsed: context.call("tzif_to_ambiguous_offset", data(), parsed(), datetime()),
    )
    return context.sequence(
        context.let("offset", offset),
        context.return_(context.new(AMBIGUOUS_TIMESTAMP, datetime=datetime(), offset=context.use("offset"))),
    )


@function(
    "time_zone_to_timestamp",
    [("tz", TZ_REF), ("datetime", DATETIME)],
    TIMESTAMP,
    fallible=True,
    calls=["time_zone_to_ambiguous_timestamp", "ambiguous_timestamp_compatible"],
)
def time_zone_to_timestamp(context):
    ambiguous = context.call("time_zone_to_ambiguous_timestamp", context.parameter("tz"), context.parameter("datetime"))
    return context.return_(context.call("ambiguous_timestamp_compatible", ambiguous))


def _transitions_function(name, posix_function, tzif_function):
    @function(
        name,
        [("tz", TZ_REF), ("timestamp", TIMESTAMP)],
        OPTION_TRANSITION,
        calls=[posix_function, tzif_function, *KINDS_CALLS],
    )
    def gen(context):
        def ts():
            return context.parameter("timestamp")

        def none(*_):
            return context.none(OPTION_TRANSITION)

        return context.return_(
            _kinds(
                context,
                none,
                none,
                lambda zone: context.call(posix_function, zone(), ts()),
                lambda data, parsed: context.call(tzif_function, data(), parsed(), ts()),
            )
        )


# `preceding(timestamp).next()` and `following(timestamp).next()`: a fixed zone has no transitions
_transitions_function("time_zone_preceding", "posix_tz_previous_transition", "tzif_previous_transition")
_transitions_function("time_zone_following", "posix_tz_next_transition", "tzif_next_transition")


# --- ambiguous timestamps ---


def _ambiguous_field(context, *fields):
    return context.get(context.parameter("ambiguous"), *fields)


@function("ambiguous_timestamp_datetime", [("ambiguous", AMBIGUOUS_TIMESTAMP)], DATETIME)
def ambiguous_timestamp_datetime(context):
    return context.return_(_ambiguous_field(context, "datetime"))


@function("ambiguous_timestamp_offset", [("ambiguous", AMBIGUOUS_TIMESTAMP)], AMBIGUOUS)
def ambiguous_timestamp_offset(context):
    return context.return_(_ambiguous_field(context, "offset"))


@function("ambiguous_timestamp_is_ambiguous", [("ambiguous", AMBIGUOUS_TIMESTAMP)], "bool")
def ambiguous_timestamp_is_ambiguous(context):
    def yes():
        return context.constant(True, "bool")

    return context.return_(
        context.match(
            _ambiguous_field(context, "offset"),
            [("unambiguous", context.constant(False, "bool")), ("gap", yes()), ("fold", yes())],
        )
    )


def _resolve_function(name, gap, fold):
    """The ambiguous timestamp at the offset it has, or the gap's `gap` and the fold's `fold` offset."""

    @function(name, [("ambiguous", AMBIGUOUS_TIMESTAMP)], TIMESTAMP, fallible=True, calls=["offset_to_timestamp"])
    def gen(context):
        def offset_pair(field):
            return context.get(context.use("offset"), field)

        offset = context.match(
            _ambiguous_field(context, "offset"),
            [("unambiguous", context.use("offset")), ("gap", offset_pair(gap)), ("fold", offset_pair(fold))],
            bind="offset",
        )
        return context.return_(context.call("offset_to_timestamp", offset, _ambiguous_field(context, "datetime")))


_resolve_function("ambiguous_timestamp_compatible", "before", "before")
_resolve_function("ambiguous_timestamp_earlier", "after", "before")
_resolve_function("ambiguous_timestamp_later", "before", "after")


@function(
    "ambiguous_timestamp_unambiguous",
    [("ambiguous", AMBIGUOUS_TIMESTAMP)],
    TIMESTAMP,
    fallible=True,
    calls=["offset_to_timestamp"],
)
def ambiguous_timestamp_unambiguous(context):
    return context.match(
        _ambiguous_field(context, "offset"),
        [
            (
                "unambiguous",
                context.return_(
                    context.call("offset_to_timestamp", context.use("offset"), _ambiguous_field(context, "datetime"))
                ),
            ),
            ("gap", context.fail("ambiguous_because_gap", context.use("offset"))),
            ("fold", context.fail("ambiguous_because_fold", context.use("offset"))),
        ],
        bind="offset",
    )


RESOLVERS = ["compatible", "earlier", "later", "unambiguous"]


@function(
    "ambiguous_timestamp_disambiguate",
    [("ambiguous", AMBIGUOUS_TIMESTAMP), ("option", DISAMBIGUATION)],
    TIMESTAMP,
    fallible=True,
    calls=["ambiguous_timestamp_" + resolver for resolver in RESOLVERS],
)
def ambiguous_timestamp_disambiguate(context):
    arms = [
        (option, context.return_(context.call("ambiguous_timestamp_" + resolved, context.parameter("ambiguous"))))
        for option, resolved in zip(["compatible", "earlier", "later", "reject"], RESOLVERS)
    ]
    return context.match(context.parameter("option"), arms)


@function(
    "offset_conflict_resolve",
    [("conflict", CONFLICT), ("datetime", DATETIME), ("offset", OFFSET), ("tz", TZ_REF)],
    AMBIGUOUS_TIMESTAMP,
    fallible=True,
    calls=["time_zone_to_ambiguous_timestamp"],
)
def offset_conflict_resolve(context):
    """`OffsetConflict::resolve` (offsets compare by their seconds): the given offset always, the time zone's
    always, the given one when it is one of a fold's (else the time zone's), or (`reject`) the time zone's when it
    agrees with the given one (a fold's either one, then the given one), else an error."""

    def given():
        return context.parameter("offset")

    def same(offset):
        return context.equal(context.get(given(), "seconds"), context.get(offset, "seconds"))

    def pair(field):
        return context.get(context.use("zone_offset"), field)

    def found():
        return context.call("time_zone_to_ambiguous_timestamp", context.parameter("tz"), context.parameter("datetime"))

    def as_given():
        offset = context.enum(AMBIGUOUS, "unambiguous", given())
        return context.return_(context.new(AMBIGUOUS_TIMESTAMP, datetime=context.parameter("datetime"), offset=offset))

    def reject(variant):
        return context.fail(variant, context.new(REJECT, given=given(), before=pair("before"), after=pair("after")))

    def either():
        return context.or_(same(pair("before")), same(pair("after")))

    prefer = context.sequence(
        context.let("ambiguous", found()),
        context.match(
            context.get(context.use("ambiguous"), "offset"),
            [
                ("unambiguous", context.sequence()),
                ("gap", context.sequence()),
                ("fold", context.if_(either(), as_given())),
            ],
            bind="zone_offset",
        ),
        context.return_(context.use("ambiguous")),
    )
    unambiguous = context.new(REJECT_UNAMBIGUOUS, given=given(), offset=context.use("zone_offset"))
    rejecting = context.sequence(
        context.let("ambiguous", found()),
        context.match(
            context.get(context.use("ambiguous"), "offset"),
            [
                (
                    "unambiguous",
                    context.if_(
                        context.not_(same(context.use("zone_offset"))),
                        context.fail("offset_resolve_reject_unambiguous", unambiguous),
                    ),
                ),
                ("gap", reject("offset_resolve_reject_gap")),
                ("fold", context.if_(either(), as_given(), reject("offset_resolve_reject_fold"))),
            ],
            bind="zone_offset",
        ),
        context.return_(context.use("ambiguous")),
    )
    return context.match(
        context.parameter("conflict"),
        [
            ("always_offset", as_given()),
            ("always_time_zone", context.return_(found())),
            ("prefer_offset", prefer),
            ("reject", rejecting),
        ],
    )


# --- Dst, printing ---


def _dst_function(name, yes):
    @function(name, [("dst", DST_KIND)], "bool")
    def gen(context):
        return context.return_(
            context.match(
                context.parameter("dst"),
                [("yes", context.constant(yes, "bool")), ("no", context.constant(not yes, "bool"))],
            )
        )


_dst_function("dst_is_dst", True)
_dst_function("dst_is_std", False)


@function(
    "offset_print", [("offset", OFFSET), ("sink", SINK)], "i64", calls=["text_print_int", "sink_push", "sink_length"]
)
def offset_print(context):
    """`Offset`'s `Display`: `+00` for zero, else the sign and the hours, then the minutes when they or the seconds
    aren't zero, then the seconds when they aren't zero or the minutes are (each part's magnitude, two digits)."""
    use = context.use

    def seconds():
        return context.wrap(context.get(context.parameter("offset"), "seconds"), "i64")

    def zero(name):
        return context.equal(use(name), context.constant_i64(0))

    def part(name):
        return context.sequence(
            context.call("text_print_int", use(name), context.constant(2, "i8"), context.parameter("sink")),
            context.sequence(),
        )

    parts = []
    for name, value in [
        ("hours", context.divide(seconds(), context.constant_i64(3600))),
        ("minutes", context.remainder(context.divide(seconds(), context.constant_i64(60)), context.constant_i64(60))),
    ]:
        parts += [
            context.let(name, value),
            context.if_(
                context.less(use(name), context.constant_i64(0)), context.set(use(name), context.negate(use(name)))
            ),
        ]
    parts += [
        context.let("seconds", context.remainder(seconds(), context.constant_i64(60))),
        context.if_(
            context.less(use("seconds"), context.constant_i64(0)),
            context.set(use("seconds"), context.negate(use("seconds"))),
        ),
    ]
    return context.sequence(
        *parts,
        context.if_(
            context.and_(zero("hours"), context.and_(zero("minutes"), zero("seconds"))),
            context.sequence(
                push(context, "sink", "+"),
                push(context, "sink", "0"),
                push(context, "sink", "0"),
                done(context, "sink"),
            ),
        ),
        context.if_(
            context.less(seconds(), context.constant_i64(0)), push(context, "sink", "-"), push(context, "sink", "+")
        ),
        part("hours"),
        context.if_(
            context.and_(context.not_(zero("hours")), context.and_(zero("minutes"), zero("seconds"))),
            done(context, "sink"),
        ),
        push(context, "sink", ":"),
        part("minutes"),
        context.if_(context.and_(context.not_(zero("minutes")), zero("seconds")), done(context, "sink")),
        push(context, "sink", ":"),
        part("seconds"),
        done(context, "sink"),
    )


@function(
    "time_zone_abbreviation_print",
    [("abbreviation", ABBREVIATION), ("sink", SINK)],
    "i64",
    calls=["text_print", "offset_print"],
)
def time_zone_abbreviation_print(context):
    """`TimeZoneOffsetInfo::abbreviation`: the text, or the offset as `Offset` displays it."""
    return context.match(
        context.parameter("abbreviation"),
        [
            ("text", context.return_(context.call("text_print", context.use("value"), context.parameter("sink")))),
            ("offset", context.return_(context.call("offset_print", context.use("value"), context.parameter("sink")))),
        ],
        bind="value",
    )


@function("bytes_equal", [("left", BYTES), ("right", BYTES)], "bool", calls=["bytes_length", "bytes_byte"])
def bytes_equal(context):
    """Rust's `==` of two byte slices (the tests compare a time zone's data with it), from the last byte down."""

    def index():
        return context.use("i")

    return context.sequence(
        context.let("i", context.call("bytes_length", context.parameter("left"))),
        context.if_(
            context.not_equal(index(), context.call("bytes_length", context.parameter("right"))),
            context.return_(context.constant(False, "bool")),
        ),
        context.loop(
            "down",
            context.if_(
                context.less_or_equal(index(), context.constant_i64(0)), context.return_(context.constant(True, "bool"))
            ),
            context.set(index(), context.subtract(index(), context.constant_i64(1))),
            context.if_(
                context.not_equal(
                    context.call("bytes_byte", context.parameter("left"), index()),
                    context.call("bytes_byte", context.parameter("right"), index()),
                ),
                context.return_(context.constant(False, "bool")),
            ),
        ),
    )


# --- tests: fixtures (zic 2026e `-b fat` output, tz_data.py) ---

FAT = tz_data.zones()
for _fixture, (_zone, _data) in FAT.items():
    fixture(_fixture, _data)

# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(function, *arguments):
    CASES.append(Case(function, list(arguments)))


def _second_of(datetime):
    date, time_value = datetime["date"], datetime["time"]
    return calendar.timegm(
        (date["year"], date["month"], date["day"], time_value["hour"], time_value["minute"], time_value["second"])
    )


def offset_of(seconds):
    return {"seconds": seconds}


OFFSET_SECONDS_MAX = OFFSET_TOTAL_SECONDS_MAX
TIMESTAMP_MIN, TIMESTAMP_MAX = case_timestamp(UNIX_EPOCH_SECONDS_MIN), case_timestamp(
    UNIX_EPOCH_SECONDS_MAX, 999_999_999
)
WALL_MIN, WALL_MAX = case_wall(-9999, 1, 1), case_wall(9999, 12, 31, 23, 59, 59, 999_999_999)
EVERY_TIMESTAMP = [
    TIMESTAMP_MIN,
    TIMESTAMP_MAX,
    case_timestamp(0),
    case_timestamp(-1, -1),
    case_timestamp(case_utc(2024, 7, 1, 12)),
]
EVERY_WALL = [WALL_MIN, WALL_MAX, case_wall(2024, 7, 1, 12)]

UTC, UNKNOWN = "utc", "unknown"


def fixed(seconds):
    return {"fixed": offset_of(seconds)}


def posix(text):
    return {"posix": tz_of(text)}


def tzif(fixture_name, name):
    """The TZif zone of the fixture `fixture_name` named `name` (None: unnamed, `time_zone_tzif_system`)."""
    named = {"none": None} if name is None else {"some": name}
    return {"tzif": {"name": named, "data": fixture_name, "tzif": tzif_of(FIXTURES[fixture_name])}}


def _transitions(fixture_name):
    """[(second, offset, previous offset)] of the fixture's transitions (unclamped)."""
    data = FIXTURES[fixture_name]
    return tzif_transitions(data, tzif_of(data))


def _edges(transitions):
    """The timestamps around the transitions `trans` and the wall clock datetimes at the edges of their gaps and
    folds (just before, the start, the end, just before the end)."""
    stamps, walls = [], []
    for second, offset, previous in transitions:
        if not UNIX_EPOCH_SECONDS_MIN < second < UNIX_EPOCH_SECONDS_MAX:
            continue
        stamps += [case_timestamp(second - 1, 999_999_999), case_timestamp(second), case_timestamp(second + 1)]
        low, high = second + min(offset, previous), second + max(offset, previous)
        walls += (
            [
                case_wall_of(low - 1, 999_999_999),
                case_wall_of(low),
                case_wall_of(high - 1, 999_999_999),
                case_wall_of(high),
            ]
            if offset != previous
            else []
        )
    return stamps, walls


def _lookups(tz, stamps, walls, accessors=True):
    if accessors:
        for name in ["iana_name", "is_unknown", "to_fixed_offset"]:
            case("time_zone_" + name, tz)
    for timestamp in EVERY_TIMESTAMP + stamps:
        for name in ["to_offset", "to_offset_info", "to_datetime", "preceding", "following"]:
            case("time_zone_" + name, tz, timestamp)
    for datetime in EVERY_WALL + walls:
        case("time_zone_to_ambiguous_timestamp", tz, datetime)
        case("time_zone_to_timestamp", tz, datetime)


def _zone_cases(fixture_name, name, picks, after=()):
    """A TZif zone's cases: its transitions `picks` (indices), the timestamps `after` (past its last)."""
    transitions = _transitions(fixture_name)
    stamps, walls = _edges([transitions[i] for i in picks])
    _lookups(tzif(fixture_name, name), stamps + [case_timestamp(second) for second in after], walls)


def _year_picks(fixture_name, years, extra=()):
    """The indices of the fixture's transitions in the UTC years `years`, and `extra` ones (-1 the last)."""
    transitions = _transitions(fixture_name)
    found = [i for i, (second, _, _) in enumerate(transitions) if time.gmtime(second).tm_year in years]
    return sorted(set(found + [i % len(transitions) for i in extra]))


# construction
case("time_zone_utc")
case("time_zone_unknown")
for _seconds in [0, 19800, -OFFSET_SECONDS_MAX, OFFSET_SECONDS_MAX]:
    case("time_zone_fixed", offset_of(_seconds))
    case("offset_to_time_zone", offset_of(_seconds))
for _text in ["EST5EDT,M3.2.0,M11.1.0", "<+1030>-10:30<+11>-11,M10.1.0,M4.1.0", "JST-9", "", "EST5EDT", "EST5EDT,M3"]:
    case("time_zone_posix", _text)
for _fixture, (_zone, _) in FAT.items():
    case("time_zone_tzif", _zone, _fixture)
for _name, _fixture in [
    ("America/New_York", "new_york"),
    ("", "minimal_v1"),
    ("x", "v2_dst_rule_only"),
    ("y", "short"),
]:
    case("time_zone_tzif", _name, _fixture)
for _fixture in ["magic", "footer_posix", "inconsistent_offset", "utf8_ff"]:
    case("time_zone_tzif", "bad", _fixture)
# the unnamed zone (the system's, read without a name: the oracle makes one per run, `tz_unnamed_of`)
UNNAMED_NEW_YORK = tzif("fat_new_york", None)
case("time_zone_tzif_system", "fat_new_york")
for _fixture in ["magic", "footer_posix", "utf8_ff"]:
    case("time_zone_tzif_system", _fixture)
_lookups(UNNAMED_NEW_YORK, [], [])

# the kinds without transitions
for _tz in [UTC, UNKNOWN, fixed(19800), fixed(-OFFSET_SECONDS_MAX), fixed(OFFSET_SECONDS_MAX), fixed(-3600 - 30)]:
    _lookups(_tz, [], [])

# POSIX time zones: the edges of their 2024 transitions (the rule's), and the first and last years'
for _text, _stamps in [
    (
        "EST5EDT,M3.2.0,M11.1.0",
        [(case_utc(2024, 3, 10, 7), -18000, -14400), (case_utc(2024, 11, 3, 6), -14400, -18000)],
    ),
    (
        "<+1030>-10:30<+11>-11,M10.1.0,M4.1.0",
        [(case_utc(2024, 4, 6, 15), 37800, 39600), (case_utc(2024, 10, 5, 15, 30), 39600, 37800)],
    ),
    ("IST-1GMT0,M10.5.0,M3.5.0/1", [(case_utc(2024, 3, 31, 1), 3600, 0), (case_utc(2024, 10, 27, 1), 0, 3600)]),
    ("JST-9", []),
]:
    _edge_timestamps, _edge_walls = _edges([(second, offset, previous) for second, previous, offset in _stamps])
    _lookups(
        posix(_text),
        _edge_timestamps + [case_timestamp(case_utc(9999, 6, 1)), case_timestamp(case_utc(1800, 6, 1))],
        _edge_walls,
    )

# TZif zones: fat (zic -b fat) and slim (jiff_tzdb), the first and last transitions, past the last (the footer's
# rule), a half-hour DST, a skipped day, a negative DST
_zone_cases("fat_new_york", "America/New_York", _year_picks("fat_new_york", [2024], [0, -1]), [case_utc(2040, 7, 1)])
_zone_cases("fat_london", "Europe/London", _year_picks("fat_london", [1996, 2024], [0, -1]), [case_utc(2040, 1, 1)])
_zone_cases("fat_lord_howe", "Australia/Lord_Howe", _year_picks("fat_lord_howe", [2024], [-1]), [case_utc(2040, 1, 1)])
_zone_cases("fat_apia", "Pacific/Apia", _year_picks("fat_apia", [2011], [0, -1]), [case_utc(2040, 1, 1)])
_zone_cases("fat_casablanca", "Africa/Casablanca", _year_picks("fat_casablanca", [2024], [-1]), [case_utc(2040, 1, 1)])
_zone_cases("new_york", "America/New_York", [0, 173, 174], [case_utc(2024, 3, 10, 7), case_utc(2040, 11, 4, 6)])
_zone_cases("v2_dst_rule_only", "x", [], [case_utc(2024, 3, 10, 7)])
_zone_cases("v1_new_york", "America/New_York", [172], [case_utc(2040, 1, 1)])
_zone_cases("minimal_v1", "", [])


# ambiguous timestamps: the oracle makes each from a time zone of one transition (`_one_transition`)
def ambiguous_timestamp_of(datetime, offset):
    return {"datetime": datetime, "offset": offset}


def unambiguous(seconds):
    return {"unambiguous": offset_of(seconds)}


def gap(before, after):
    return {"gap": {"before": offset_of(before), "after": offset_of(after)}}


def fold(before, after):
    return {"fold": {"before": offset_of(before), "after": offset_of(after)}}


# the last second whose wall clock time at offset 0 is a timestamp's
_LAST = UNIX_EPOCH_SECONDS_MAX
AMBIGUOUS_TIMESTAMPS = [
    ambiguous_timestamp_of(case_wall(2024, 7, 1, 12), unambiguous(0)),
    ambiguous_timestamp_of(case_wall(2024, 7, 1, 12), unambiguous(-14400)),
    ambiguous_timestamp_of(WALL_MAX, unambiguous(-18000)),
    ambiguous_timestamp_of(WALL_MIN, unambiguous(3600)),
    ambiguous_timestamp_of(WALL_MIN, unambiguous(-OFFSET_SECONDS_MAX)),
    ambiguous_timestamp_of(case_wall(2024, 3, 10, 2, 30), gap(-18000, -14400)),
    ambiguous_timestamp_of(case_wall(2024, 11, 3, 1, 30), fold(-14400, -18000)),
    ambiguous_timestamp_of(case_wall(2024, 10, 6, 2, 15), gap(37800, 39600)),
    # near the last timestamp: one offset of each converts, the other doesn't
    ambiguous_timestamp_of(case_wall_of(_LAST - 3600, 5), gap(-7200, 0)),
    ambiguous_timestamp_of(case_wall_of(_LAST - 3600, 5), fold(0, -7200)),
]
for _ambiguous in AMBIGUOUS_TIMESTAMPS:
    for _name in ["datetime", "offset", "is_ambiguous", "compatible", "earlier", "later", "unambiguous"]:
        case("ambiguous_timestamp_" + _name, _ambiguous)
for _ambiguous in AMBIGUOUS_TIMESTAMPS[5:7] + AMBIGUOUS_TIMESTAMPS[8:]:
    for _option in ["compatible", "earlier", "later", "reject"]:
        case("ambiguous_timestamp_disambiguate", _ambiguous, _option)

# offset conflicts: New York's gap, fold and an unambiguous datetime, with offsets agreeing or not
_NEW_YORK = tzif("fat_new_york", "America/New_York")
for _datetime, _given in [
    (case_wall(2024, 3, 10, 2, 30), [-18000, -14400, 0]),
    (case_wall(2024, 11, 3, 1, 30), [-14400, -18000, 3600]),
    (case_wall(2024, 7, 1, 12), [-14400, -18000]),
]:
    for _given_offset in _given:
        for _conflict in ["always_offset", "always_time_zone", "prefer_offset", "reject"]:
            case("offset_conflict_resolve", _conflict, _datetime, offset_of(_given_offset), _NEW_YORK)
for _conflict in ["always_offset", "always_time_zone", "prefer_offset", "reject"]:
    case("offset_conflict_resolve", _conflict, WALL_MAX, offset_of(-3600), UTC)
    case("offset_conflict_resolve", _conflict, case_wall(2024, 1, 1), offset_of(0), UTC)

for _dst in ["yes", "no"]:
    case("dst_is_dst", _dst)
    case("dst_is_std", _dst)
for _seconds in [
    0,
    3600,
    -18000,
    19800,
    -34200,
    61,
    -1,
    OFFSET_SECONDS_MAX,
    -OFFSET_SECONDS_MAX,
    36000 + 59 * 60,
    -(3600 * 25 + 59),
]:
    case("offset_print", offset_of(_seconds))
for _abbreviation in [
    {"text": "EST"},
    {"text": ""},
    {"text": "日本"},
    {"offset": offset_of(19800)},
    {"offset": offset_of(-OFFSET_SECONDS_MAX)},
]:
    case("time_zone_abbreviation_print", _abbreviation)
for _left, _right in [
    ("new_york", "new_york"),
    ("new_york", "fat_new_york"),
    ("short", "magic"),
    ("minimal_v1", "utc"),
]:
    case("bytes_equal", _left, _right)


# --- the oracle (oracle.py) ---


def _rust_bytes(data):
    return "&[" + ", ".join(str(byte_value) for byte_value in data) + "]"


def _one_transition(datetime, offset):
    """TZif data with one transition, making the datetime `dt` fall into the gap or fold `offset` (its offsets
    `before`, then `after`): the transition is at the last second the datetime is still in it."""
    kind = "gap" if "gap" in offset else "fold"
    before, after = offset[kind]["before"]["seconds"], offset[kind]["after"]["seconds"]
    at = _second_of(datetime) - max(before, after) + 1
    assert UNIX_EPOCH_SECONDS_MIN <= at <= UNIX_EPOCH_SECONDS_MAX, datetime

    def header(*counts):
        return b"TZif2" + bytes(15) + python_struct.pack(">6I", *counts)

    version_1 = header(0, 0, 0, 0, 1, 4) + python_struct.pack(">iBB", 0, 0, 0) + b"UTC\0"
    types = python_struct.pack(">iBB", before, 0, 0) + python_struct.pack(">iBB", after, 0, 4) + b"BBB\0AAA\0"
    return version_1 + header(0, 0, 0, 1, 2, 8) + python_struct.pack(">q", at) + bytes([1]) + types + b"\n\n"


def _rust_ambiguous_timestamp(ambiguous):
    """The `AmbiguousTimestamp` of the JSON `a` (`ats_of` asserts the time zone gives it)."""
    from .oracle import rust_string
    from .time import _jiff_datetime

    if "unambiguous" in ambiguous["offset"]:
        zone = "jiff::tz::TimeZone::fixed(jiff::tz::Offset::from_seconds({}).unwrap())".format(
            ambiguous["offset"]["unambiguous"]["seconds"]
        )
    else:
        zone = 'jiff::tz::TimeZone::tzif("t", {}).unwrap()'.format(
            _rust_bytes(_one_transition(ambiguous["datetime"], ambiguous["offset"]))
        )
    return "ats_of({}, {}, {})".format(
        zone, _jiff_datetime(ambiguous["datetime"]), rust_string(_json(ambiguous["offset"]))
    )


def _json(value):
    import json

    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _rust_tz(tz):
    """The jiff `TimeZone` of the JSON `tz` (`tz_posix`, `tz_tzif` assert jiff-core parses its data to it)."""
    from .oracle import rust_string

    if tz == UTC:
        return "jiff::tz::TimeZone::UTC"
    if tz == UNKNOWN:
        return "jiff::tz::TimeZone::unknown()"
    if "fixed" in tz:
        return "jiff::tz::TimeZone::fixed(jiff::tz::Offset::from_seconds({}).unwrap())".format(tz["fixed"]["seconds"])
    if "posix" in tz:
        return "tz_posix({}, {})".format(rust_string(tz_text(tz["posix"])), rust_string(_json(tz["posix"])))
    zone = tz["tzif"]
    if "none" in zone["name"]:
        return "tz_unnamed(FX_{}, {})".format(zone["data"].upper(), rust_string(_json(zone["tzif"])))
    return "tz_tzif({}, FX_{}, {})".format(
        rust_string(zone["name"]["some"]), zone["data"].upper(), rust_string(_json(zone["tzif"]))
    )


def _rust_abbreviation(abbreviation):
    from .oracle import rust_string

    if "text" in abbreviation:
        return "String::from({})".format(rust_string(abbreviation["text"]))
    return "jiff::tz::Offset::from_seconds({}).unwrap().to_string()".format(abbreviation["offset"]["seconds"])


RUST_TIME_ZONE = "jiff::tz::TimeZone"
ORACLE = {
    "time_zone_utc": "TzOut(tz_simple(&" + RUST_TIME_ZONE + "::UTC))",
    "time_zone_unknown": "TzOut(tz_simple(&" + RUST_TIME_ZONE + "::unknown()))",
    "time_zone_fixed": "TzOut(tz_simple(&" + RUST_TIME_ZONE + "::fixed({O0})))",
    "offset_to_time_zone": "TzOut(tz_simple(&{O0}.to_time_zone()))",
    "time_zone_posix": "tz_posix_out({a0})",
    "time_zone_tzif": 'tz_tzif_out({a0}, "{a1}", {B1})',
    "time_zone_tzif_system": 'tz_unnamed_out("{a0}", {B0})',
    "time_zone_iana_name": "{TZ0}.iana_name()",
    "time_zone_is_unknown": "{TZ0}.is_unknown()",
    "time_zone_to_fixed_offset": "{TZ0}.to_fixed_offset()",
    "time_zone_to_offset": "{TZ0}.to_offset({T1})",
    "time_zone_to_offset_info": "tz_info(&{TZ0}, {T1})",
    "time_zone_to_datetime": "{TZ0}.to_datetime({T1})",
    "time_zone_to_ambiguous_timestamp": "ats_out({TZ0}.to_ambiguous_timestamp({DT1}))",
    "time_zone_to_timestamp": "{TZ0}.to_timestamp({DT1})",
    "time_zone_preceding": "{TZ0}.preceding({T1}).next()",
    "time_zone_following": "{TZ0}.following({T1}).next()",
    "ambiguous_timestamp_datetime": "{AT0}.datetime()",
    "ambiguous_timestamp_offset": "AmbOut({AT0}.offset())",
    "ambiguous_timestamp_is_ambiguous": "{AT0}.is_ambiguous()",
    "ambiguous_timestamp_disambiguate": "{AT0}.disambiguate(jiff::tz::Disambiguation::{DA1})",
    "offset_conflict_resolve": (
        "jiff::tz::OffsetConflict::{OC0}.resolve({DT1}, {O2}, {TZ3})" ".map(|z| AtsOut(z.datetime(), z.offset()))"
    ),
    "dst_is_dst": "jiff::tz::Dst::{DS0}.is_dst()",
    "dst_is_std": "jiff::tz::Dst::{DS0}.is_std()",
    "offset_print": "{O0}.to_string()",
    "time_zone_abbreviation_print": "{AB0}",
    "bytes_equal": "{B0} == {B1}",
}
for _name in ["compatible", "earlier", "later", "unambiguous"]:
    ORACLE["ambiguous_timestamp_" + _name] = "{AT0}." + _name + "()"

# a TIME_ZONE argument's rendering is zoned.py's (`_rust_reg_tz`: this `_rust_tz`, registered with its JSON)
ORACLE_ARGS = {
    AMBIGUOUS_TIMESTAMP: ("AT", _rust_ambiguous_timestamp),
    ABBREVIATION: ("AB", _rust_abbreviation),
}

ORACLE_ENUM_ARGS = {
    DISAMBIGUATION: ("DA", {"compatible": "Compatible", "earlier": "Earlier", "later": "Later", "reject": "Reject"}),
    CONFLICT: (
        "OC",
        {
            "always_offset": "AlwaysOffset",
            "always_time_zone": "AlwaysTimeZone",
            "prefer_offset": "PreferOffset",
            "reject": "Reject",
        },
    ),
    DST_KIND: ("DS", {"yes": "Yes", "no": "No"}),
}


def _fat_rs():
    return "".join(
        "static FX_{}: &[u8] = &[{}];\n".format(fixture_name.upper(), ", ".join(str(byte_value) for byte_value in data))
        for fixture_name, (_, data) in FAT.items()
    )


# `TzOut` (a time zone as its JSON: `tz_simple` for the kinds without data; `tz_posix_out`, `tz_tzif_out` for
# the parsed ones, their payload from jiff-core's parse); `tz_posix`, `tz_tzif` (a case's time zone, checked against
# its JSON); `tz_info` (`to_offset_info` with the abbreviation's variant: a fixed zone's is its offset, checked to
# print as jiff's abbreviation); `AtsOut`/`AmbOut` (ambiguous timestamps and offsets); `ats_of` (an ambiguous
# timestamp made by a time zone, checked against the case's JSON).
ORACLE_OUT = _fat_rs() + r"""
struct TzOut(String);

impl Out for TzOut {
    fn out(&self) -> String {
        self.0.clone()
    }
}

fn tz_simple(tz: &jiff::tz::TimeZone) -> String {
    if *tz == jiff::tz::TimeZone::UTC {
        "\"utc\"".to_string()
    } else if tz.is_unknown() {
        "\"unknown\"".to_string()
    } else {
        format!("{{\"fixed\":{}}}", tz.to_fixed_offset().unwrap().out())
    }
}

fn tz_posix_out(text: &str) -> Result<TzOut, jiff::Error> {
    jiff::tz::TimeZone::posix(text)?;
    Ok(TzOut(format!("{{\"posix\":{}}}", jiff_core::tz::posix::TimeZone::parse(text).unwrap().out())))
}

fn tz_tzif_out(name: &str, fx: &str, data: &[u8]) -> Result<TzOut, jiff::Error> {
    let tz = jiff::tz::TimeZone::tzif(name, data)?;
    assert_eq!(tz.iana_name(), Some(name));
    let parsed = jiff_core::tz::tzif::TimeZone::parse(data).unwrap();
    Ok(TzOut(format!(
        "{{\"tzif\":{{\"name\":{{\"some\":{}}},\"data\":\"{}\",\"tzif\":{}}}}}",
        text_json(name),
        fx,
        tzif_summary(data, &parsed)
    )))
}

// jiff makes an unnamed TZif zone only as the system time zone (`TimeZone::tzif_system` is crate-private): `TZ` set
// to a file of the data outside any `zoneinfo/` directory, read by `try_system`. jiff caches the system time zone it
// finds, so a run makes one unnamed zone (its data checked the same at every use); an error isn't cached, and the
// errors of `tzif_system` are `tzif`'s (both are `tzif::TimeZone::parse`'s, unwrapped).
static UNNAMED: std::sync::OnceLock<(Vec<u8>, jiff::tz::TimeZone)> = std::sync::OnceLock::new();

fn tz_unnamed_of(data: &[u8]) -> jiff::tz::TimeZone {
    let (made, tz) = UNNAMED.get_or_init(|| {
        let path = std::env::temp_dir().join(format!("jiff-oracle-unnamed-{}", std::process::id()));
        assert!(!path.to_str().unwrap().contains("zoneinfo/"));
        std::fs::write(&path, data).unwrap();
        std::env::set_var("TZ", &path);
        let tz = jiff::tz::TimeZone::try_system().unwrap();
        std::fs::remove_file(&path).unwrap();
        assert_eq!(tz.iana_name(), None);
        (data.to_vec(), tz)
    });
    assert_eq!(made.as_slice(), data, "one unnamed TZif zone per oracle run");
    tz.clone()
}

fn tz_unnamed_out(fx: &str, data: &[u8]) -> Result<TzOut, jiff::Error> {
    jiff::tz::TimeZone::tzif("", data)?;
    let tz = tz_unnamed_of(data);
    assert_ne!(tz, jiff::tz::TimeZone::tzif("", data).unwrap(), "unnamed is not named \"\"");
    let parsed = jiff_core::tz::tzif::TimeZone::parse(data).unwrap();
    Ok(TzOut(format!(
        "{{\"tzif\":{{\"name\":{{\"none\":null}},\"data\":\"{}\",\"tzif\":{}}}}}",
        fx,
        tzif_summary(data, &parsed)
    )))
}

fn tz_unnamed(data: &[u8], summary: &str) -> jiff::tz::TimeZone {
    assert_eq!(tzif_summary(data, &jiff_core::tz::tzif::TimeZone::parse(data).unwrap()), summary);
    tz_unnamed_of(data)
}

fn tz_posix(text: &str, json: &str) -> jiff::tz::TimeZone {
    assert_eq!(jiff_core::tz::posix::TimeZone::parse(text).unwrap().out(), json);
    jiff::tz::TimeZone::posix(text).unwrap()
}

fn tz_tzif(name: &str, data: &[u8], summary: &str) -> jiff::tz::TimeZone {
    assert_eq!(tzif_summary(data, &jiff_core::tz::tzif::TimeZone::parse(data).unwrap()), summary);
    jiff::tz::TimeZone::tzif(name, data).unwrap()
}

fn dst_json(dst: jiff::tz::Dst) -> &'static str {
    if dst.is_dst() { "\"yes\"" } else { "\"no\"" }
}

fn tz_info(tz: &jiff::tz::TimeZone, ts: jiff::Timestamp) -> TzOut {
    let info = tz.to_offset_info(ts);
    let fixed = *tz != jiff::tz::TimeZone::UTC && !tz.is_unknown() && tz.to_fixed_offset().is_ok();
    let abbreviation = if fixed {
        assert_eq!(info.abbreviation(), info.offset().to_string());
        format!("{{\"offset\":{}}}", info.offset().out())
    } else {
        format!("{{\"text\":{}}}", text_json(info.abbreviation()))
    };
    TzOut(format!(
        "{{\"offset\":{},\"abbreviation\":{},\"dst\":{}}}",
        info.offset().out(),
        abbreviation,
        dst_json(info.dst())
    ))
}

impl Out for jiff::tz::Dst {
    fn out(&self) -> String {
        dst_json(*self).to_string()
    }
}

impl Out for jiff::tz::TimeZoneTransition<'_> {
    fn out(&self) -> String {
        format!(
            "{{\"timestamp\":{},\"offset\":{},\"abbreviation\":{},\"dst\":{}}}",
            self.timestamp().out(),
            self.offset().out(),
            text_json(self.abbreviation()),
            dst_json(self.dst())
        )
    }
}

struct AmbOut(jiff::tz::AmbiguousOffset);

impl Out for AmbOut {
    fn out(&self) -> String {
        use jiff::tz::AmbiguousOffset as A;
        let pair = |b: jiff::tz::Offset, a: jiff::tz::Offset| {
            format!("{{\"before\":{},\"after\":{}}}", b.out(), a.out())
        };
        match self.0 {
            A::Unambiguous { offset } => format!("{{\"unambiguous\":{}}}", offset.out()),
            A::Gap { before, after } => format!("{{\"gap\":{}}}", pair(before, after)),
            A::Fold { before, after } => format!("{{\"fold\":{}}}", pair(before, after)),
        }
    }
}

struct AtsOut(jiff::civil::DateTime, jiff::tz::AmbiguousOffset);

fn ats_out(a: jiff::tz::AmbiguousTimestamp) -> AtsOut {
    AtsOut(a.datetime(), a.offset())
}

impl Out for AtsOut {
    fn out(&self) -> String {
        format!("{{\"datetime\":{},\"offset\":{}}}", self.0.out(), AmbOut(self.1).out())
    }
}

fn ats_of(tz: jiff::tz::TimeZone, dt: jiff::civil::DateTime, offset: &str) -> jiff::tz::AmbiguousTimestamp {
    let a = tz.to_ambiguous_timestamp(dt);
    assert_eq!(AmbOut(a.offset()).out(), offset);
    a
}
"""

# --- the oracle's error mapping (oracle.error_of) ---

_OFFSET = r"([-+]\d\d(?::\d\d){0,2})"


def oracle_error(text):
    """The `[variant, payload]` of a time zone error's text, or None for another error's."""
    import re

    from .oracle import _offset_of

    for kind, variant in [("IANA", "iana"), ("POSIX", "posix")]:
        if text == "cannot convert non-fixed " + kind + " time zone to offset without a timestamp or civil datetime":
            return ["time_zone_convert_non_fixed", variant]
    found = re.match(
        r"datetime is ambiguous since it falls into a (gap|fold) between offsets " + _OFFSET + " and " + _OFFSET + "$",
        text,
    )
    if found:
        return [
            "ambiguous_because_" + found.group(1),
            {"before": _offset_of(found.group(2)), "after": _offset_of(found.group(3))},
        ]
    if text.startswith("datetime could not resolve to"):
        given = _offset_of(re.search(r"datetime has offset `" + _OFFSET + "`", text).group(1))
        found = re.search(r"unambiguously has offset `" + _OFFSET + "`", text)
        if found:
            return ["offset_resolve_reject_unambiguous", {"given": given, "offset": _offset_of(found.group(1))}]
        found = re.search(r"falls in a (gap|fold).*offsets `" + _OFFSET + "` and `" + _OFFSET + "`", text)
        payload = {"given": given, "before": _offset_of(found.group(2)), "after": _offset_of(found.group(3))}
        return ["offset_resolve_reject_" + found.group(1), payload]
    return None
