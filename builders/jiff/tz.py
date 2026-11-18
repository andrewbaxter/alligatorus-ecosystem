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
import struct as pystruct
import time

from . import tz_data
from .civil import DATETIME
from .offset import OFFSET
from .posix import AMBIGUOUS, AMBIGUOUS_PAIR, DST_KIND, O_TRANSITION, TZ, tz_of, tz_text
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
    fn,
    option,
    struct,
)
from .spec import case_ts, case_utc, case_wall, case_wall_of
from .text import SINK, TEXT, done, push
from .timestamp import TS
from .tzif import BYTES, TZIF, tzif_of
from .tzif import _transitions as tzif_transitions

O_TEXT = option(TEXT)
# `name`: none for an unnamed zone (jiff's `tzif_system`: TZif data read from the system without a name)
TZIF_ZONE = struct("time_zone_tzif_data", ("name", O_TEXT), ("data", BYTES), ("tzif", TZIF))
TZIF_OWNED = struct("time_zone_tzif_owned", ("name", option("text_buf")), ("data", "bytes_buf"), ("tzif", TZIF))
POSIX_OWNED = struct("time_zone_posix_owned", ("text", "text_buf"), ("tz", TZ))
TZIF_SHARED = handle("tzif_zone", TZIF_OWNED, TZIF_ZONE)
POSIX_SHARED = handle("posix_zone", POSIX_OWNED, TZ, field="tz", owned_json=lambda v: {"text": tz_text(v), "tz": v})
TIME_ZONE = enum("time_zone", "utc", "unknown", ("fixed", OFFSET), ("posix", POSIX_SHARED), ("tzif", TZIF_SHARED))
# a borrowed time zone (jiff's `&TimeZone`): what reads one takes
TZ_REF = ref_(TIME_ZONE)
# the calls `_kinds` makes reading a zone
KINDS_CALLS = ["posix_zone_view", "tzif_zone_view"]
ABBREVIATION = enum("time_zone_abbreviation", ("text", TEXT), ("offset", OFFSET))
INFO = struct("time_zone_info", ("offset", OFFSET), ("abbreviation", ABBREVIATION), ("dst", DST_KIND))
AMBIGUOUS_TS = struct("ambiguous_timestamp", ("datetime", DATETIME), ("offset", AMBIGUOUS))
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


def _zero(c):
    return c.new(OFFSET, seconds=c.k32(0))


def _kinds(c, utc, fixed, posix, tzif, unknown=None):
    """`match tz` (the borrowed parameter): `utc()` for UTC and (unless `unknown` is given) the unknown zone,
    `fixed(z)`, `posix(z)` (the parse), `tzif(data, parsed)` with the TZif zone's parts (thunks making fresh
    expressions: the views `KINDS_CALLS`)."""
    z = lambda: c.v("z")  # noqa: E731
    view = lambda: c.call("tzif_zone_view", z())  # noqa: E731
    return c.match(
        c.p("tz"),
        [
            ("utc", utc()),
            ("unknown", (unknown or utc)()),
            ("fixed", fixed(z)),
            ("posix", posix(lambda: c.call("posix_zone_view", z()))),
            ("tzif", tzif(lambda: c.get(view(), "data"), lambda: c.get(view(), "tzif"))),
        ],
        bind="z",
    )


@fn("time_zone_clone", [("tz", TZ_REF)], TIME_ZONE, calls=["posix_zone_clone", "tzif_zone_clone"])
def time_zone_clone(c):
    """jiff's `Clone`: the same zone, a counted one counted once more."""
    z = lambda: c.v("z")  # noqa: E731
    return c.ret(
        c.match(
            c.p("tz"),
            [
                ("utc", c.enum(TIME_ZONE, "utc")),
                ("unknown", c.enum(TIME_ZONE, "unknown")),
                ("fixed", c.enum(TIME_ZONE, "fixed", z())),
                ("posix", c.enum(TIME_ZONE, "posix", c.call("posix_zone_clone", z()))),
                ("tzif", c.enum(TIME_ZONE, "tzif", c.call("tzif_zone_clone", z()))),
            ],
            bind="z",
        )
    )


# --- construction and accessors ---


@fn("time_zone_utc", [], TIME_ZONE)
def time_zone_utc(c):
    return c.ret(c.enum(TIME_ZONE, "utc"))


@fn("time_zone_unknown", [], TIME_ZONE)
def time_zone_unknown(c):
    return c.ret(c.enum(TIME_ZONE, "unknown"))


@fn("time_zone_fixed", [("offset", OFFSET)], TIME_ZONE)
def time_zone_fixed(c):
    """`TimeZone::fixed`: a zero offset is UTC."""
    return c.seq(
        c.if_(c.eq(c.get(c.p("offset"), "seconds"), c.k32(0)), c.ret(c.enum(TIME_ZONE, "utc"))),
        c.ret(c.enum(TIME_ZONE, "fixed", c.p("offset"))),
    )


@fn("offset_to_time_zone", [("offset", OFFSET)], TIME_ZONE, calls=["time_zone_fixed"])
def offset_to_time_zone(c):
    return c.ret(c.call("time_zone_fixed", c.p("offset")))


@fn(
    "time_zone_posix",
    [("text", TEXT)],
    TIME_ZONE,
    fallible=True,
    calls=["text_buf_of", "text_buf_text", "posix_tz_parse", "posix_zone_new"],
)
def time_zone_posix(c):
    """The zone owns a copy of the text, which its parse views."""
    owned = c.new(POSIX_OWNED, text=c.v("owned"), tz=c.v("parsed"))
    return _parsed_zone(c, "posix", ("text", "text_buf_of", "text_buf_text", "posix_tz_parse"), owned)


def _parsed_zone(c, kind, read, owned):
    """The body of a zone of the kind `kind` owning what it parses: `read` = (the parameter, the function copying it
    into an owned buffer, bound `owned`, the function viewing that buffer, the parse of the view, bound `parsed`); the
    zone made (`<kind>_zone_new`) of `owned`, its owned record over both."""
    param, copy, view, parse = read
    return c.seq(
        c.let("owned", c.call(copy, c.p(param))),
        c.let("parsed", c.call(parse, c.call(view, c.v("owned")))),
        c.ret(c.enum(TIME_ZONE, kind, c.call(kind + "_zone_new", owned))),
    )


TZIF_CALLS = ["bytes_buf_of", "bytes_buf_bytes", "tzif_parse", "tzif_zone_new"]


@fn("time_zone_tzif", [("name", TEXT), ("data", BYTES)], TIME_ZONE, fallible=True, calls=TZIF_CALLS + ["text_buf_of"])
def time_zone_tzif(c):
    return _tzif_zone(c, lambda: c.some(option("text_buf"), c.call("text_buf_of", c.p("name"))))


def _tzif_zone(c, name):
    """The body parsing the parameter `data` into a TZif zone named `name()` (an option of an owned name): the zone
    owns a copy of the data, which its parse views."""
    owned = c.new(TZIF_OWNED, name=name(), data=c.v("owned"), tzif=c.v("parsed"))
    return _parsed_zone(c, "tzif", ("data", "bytes_buf_of", "bytes_buf_bytes", "tzif_parse"), owned)


@fn("time_zone_tzif_system", [("data", BYTES)], TIME_ZONE, fallible=True, calls=TZIF_CALLS)
def time_zone_tzif_system(c):
    """jiff's `TimeZone::tzif_system` (crate-private: the system time zone read from a TZif file without a name,
    now.py): the zone without a name."""
    return _tzif_zone(c, lambda: c.none(option("text_buf")))


@fn("time_zone_iana_name", [("tz", TZ_REF)], O_TEXT, calls=["tzif_zone_view"])
def time_zone_iana_name(c):
    """A TZif zone's name (none for an unnamed one), `"UTC"` for UTC, else none (the unknown zone's `Etc/Unknown` is
    no IANA name)."""
    none = lambda *_: c.none(O_TEXT)  # noqa: E731
    return c.ret(
        _kinds(
            c,
            lambda: c.some(O_TEXT, c.text_k("UTC")),
            none,
            none,
            lambda data, parsed: c.get(c.call("tzif_zone_view", c.v("z")), "name"),
            unknown=none,
        )
    )


@fn("time_zone_is_unknown", [("tz", TZ_REF)], "bool")
def time_zone_is_unknown(c):
    no = lambda *_: c.k(False, "bool")  # noqa: E731
    return c.ret(_kinds(c, no, no, no, no, unknown=lambda: c.k(True, "bool")))


@fn("time_zone_to_fixed_offset", [("tz", TZ_REF)], OFFSET, fallible=True)
def time_zone_to_fixed_offset(c):
    return _kinds(
        c,
        lambda: c.ret(_zero(c)),
        lambda z: c.ret(z()),
        lambda z: c.fail("time_zone_convert_non_fixed", c.enum(NON_FIXED, "posix")),
        lambda data, parsed: c.fail("time_zone_convert_non_fixed", c.enum(NON_FIXED, "iana")),
    )


# --- lookups ---


@fn(
    "time_zone_to_offset",
    [("tz", TZ_REF), ("timestamp", TS)],
    OFFSET,
    calls=["posix_tz_to_offset", "tzif_to_offset", *KINDS_CALLS],
)
def time_zone_to_offset(c):
    ts = lambda: c.p("timestamp")  # noqa: E731
    return c.ret(
        _kinds(
            c,
            lambda: _zero(c),
            lambda z: z(),
            lambda z: c.call("posix_tz_to_offset", z(), ts()),
            lambda data, parsed: c.call("tzif_to_offset", data(), parsed(), ts()),
        )
    )


@fn(
    "time_zone_to_offset_info",
    [("tz", TZ_REF), ("timestamp", TS)],
    INFO,
    calls=["posix_tz_to_offset_info", "tzif_to_offset_info", *KINDS_CALLS],
)
def time_zone_to_offset_info(c):
    """UTC's abbreviation is `"UTC"` (the unknown zone's too), a fixed zone's its offset."""
    no = lambda: c.enum(DST_KIND, "no")  # noqa: E731

    def info(offset, abbreviation, dst):
        return c.ret(c.new(INFO, offset=offset, abbreviation=abbreviation, dst=dst))

    def of(found):
        i = lambda f: c.get(c.v("i"), f)  # noqa: E731
        return c.seq(c.let("i", found), info(i("offset"), c.enum(ABBREVIATION, "text", i("abbreviation")), i("dst")))

    ts = lambda: c.p("timestamp")  # noqa: E731
    return _kinds(
        c,
        lambda: info(_zero(c), c.enum(ABBREVIATION, "text", c.text_k("UTC")), no()),
        lambda z: info(z(), c.enum(ABBREVIATION, "offset", z()), no()),
        lambda z: of(c.call("posix_tz_to_offset_info", z(), ts())),
        lambda data, parsed: of(c.call("tzif_to_offset_info", data(), parsed(), ts())),
    )


@fn(
    "time_zone_to_datetime",
    [("tz", TZ_REF), ("timestamp", TS)],
    DATETIME,
    calls=["time_zone_to_offset", "offset_to_datetime"],
)
def time_zone_to_datetime(c):
    offset = c.call("time_zone_to_offset", c.p("tz"), c.p("timestamp"))
    return c.ret(c.call("offset_to_datetime", offset, c.p("timestamp")))


@fn(
    "time_zone_to_ambiguous_timestamp",
    [("tz", TZ_REF), ("datetime", DATETIME)],
    AMBIGUOUS_TS,
    calls=["posix_tz_to_ambiguous_offset", "tzif_to_ambiguous_offset", *KINDS_CALLS],
)
def time_zone_to_ambiguous_timestamp(c):
    dt = lambda: c.p("datetime")  # noqa: E731
    offset = _kinds(
        c,
        lambda: c.enum(AMBIGUOUS, "unambiguous", _zero(c)),
        lambda z: c.enum(AMBIGUOUS, "unambiguous", z()),
        lambda z: c.call("posix_tz_to_ambiguous_offset", z(), dt()),
        lambda data, parsed: c.call("tzif_to_ambiguous_offset", data(), parsed(), dt()),
    )
    return c.seq(c.let("offset", offset), c.ret(c.new(AMBIGUOUS_TS, datetime=dt(), offset=c.v("offset"))))


@fn(
    "time_zone_to_timestamp",
    [("tz", TZ_REF), ("datetime", DATETIME)],
    TS,
    fallible=True,
    calls=["time_zone_to_ambiguous_timestamp", "ambiguous_timestamp_compatible"],
)
def time_zone_to_timestamp(c):
    ambiguous = c.call("time_zone_to_ambiguous_timestamp", c.p("tz"), c.p("datetime"))
    return c.ret(c.call("ambiguous_timestamp_compatible", ambiguous))


def _transitions_fn(name, posix_fn, tzif_fn):
    @fn(name, [("tz", TZ_REF), ("timestamp", TS)], O_TRANSITION, calls=[posix_fn, tzif_fn, *KINDS_CALLS])
    def gen(c):
        ts = lambda: c.p("timestamp")  # noqa: E731
        none = lambda *_: c.none(O_TRANSITION)  # noqa: E731
        return c.ret(
            _kinds(
                c,
                none,
                none,
                lambda z: c.call(posix_fn, z(), ts()),
                lambda data, parsed: c.call(tzif_fn, data(), parsed(), ts()),
            )
        )


# `preceding(timestamp).next()` and `following(timestamp).next()`: a fixed zone has no transitions
_transitions_fn("time_zone_preceding", "posix_tz_previous_transition", "tzif_previous_transition")
_transitions_fn("time_zone_following", "posix_tz_next_transition", "tzif_next_transition")


# --- ambiguous timestamps ---


def _ats(c, *fields):
    return c.get(c.p("ambiguous"), *fields)


@fn("ambiguous_timestamp_datetime", [("ambiguous", AMBIGUOUS_TS)], DATETIME)
def ambiguous_timestamp_datetime(c):
    return c.ret(_ats(c, "datetime"))


@fn("ambiguous_timestamp_offset", [("ambiguous", AMBIGUOUS_TS)], AMBIGUOUS)
def ambiguous_timestamp_offset(c):
    return c.ret(_ats(c, "offset"))


@fn("ambiguous_timestamp_is_ambiguous", [("ambiguous", AMBIGUOUS_TS)], "bool")
def ambiguous_timestamp_is_ambiguous(c):
    yes = lambda: c.k(True, "bool")  # noqa: E731
    return c.ret(c.match(_ats(c, "offset"), [("unambiguous", c.k(False, "bool")), ("gap", yes()), ("fold", yes())]))


def _resolve_fn(name, gap, fold):
    """The ambiguous timestamp at the offset it has, or the gap's `gap` and the fold's `fold` offset."""

    @fn(name, [("ambiguous", AMBIGUOUS_TS)], TS, fallible=True, calls=["offset_to_timestamp"])
    def gen(c):
        o = lambda f: c.get(c.v("o"), f)  # noqa: E731
        offset = c.match(_ats(c, "offset"), [("unambiguous", c.v("o")), ("gap", o(gap)), ("fold", o(fold))], bind="o")
        return c.ret(c.call("offset_to_timestamp", offset, _ats(c, "datetime")))


_resolve_fn("ambiguous_timestamp_compatible", "before", "before")
_resolve_fn("ambiguous_timestamp_earlier", "after", "before")
_resolve_fn("ambiguous_timestamp_later", "before", "after")


@fn("ambiguous_timestamp_unambiguous", [("ambiguous", AMBIGUOUS_TS)], TS, fallible=True, calls=["offset_to_timestamp"])
def ambiguous_timestamp_unambiguous(c):
    return c.match(
        _ats(c, "offset"),
        [
            ("unambiguous", c.ret(c.call("offset_to_timestamp", c.v("o"), _ats(c, "datetime")))),
            ("gap", c.fail("ambiguous_because_gap", c.v("o"))),
            ("fold", c.fail("ambiguous_because_fold", c.v("o"))),
        ],
        bind="o",
    )


RESOLVERS = ["compatible", "earlier", "later", "unambiguous"]


@fn(
    "ambiguous_timestamp_disambiguate",
    [("ambiguous", AMBIGUOUS_TS), ("option", DISAMBIGUATION)],
    TS,
    fallible=True,
    calls=["ambiguous_timestamp_" + r for r in RESOLVERS],
)
def ambiguous_timestamp_disambiguate(c):
    arms = [
        (option, c.ret(c.call("ambiguous_timestamp_" + r, c.p("ambiguous"))))
        for option, r in zip(["compatible", "earlier", "later", "reject"], RESOLVERS)
    ]
    return c.match(c.p("option"), arms)


@fn(
    "offset_conflict_resolve",
    [("conflict", CONFLICT), ("datetime", DATETIME), ("offset", OFFSET), ("tz", TZ_REF)],
    AMBIGUOUS_TS,
    fallible=True,
    calls=["time_zone_to_ambiguous_timestamp"],
)
def offset_conflict_resolve(c):
    """`OffsetConflict::resolve` (offsets compare by their seconds): the given offset always, the time zone's
    always, the given one when it is one of a fold's (else the time zone's), or (`reject`) the time zone's when it
    agrees with the given one (a fold's either one, then the given one), else an error."""
    given = lambda: c.p("offset")  # noqa: E731
    same = lambda o: c.eq(c.get(given(), "seconds"), c.get(o, "seconds"))  # noqa: E731
    pair = lambda f: c.get(c.v("o"), f)  # noqa: E731
    found = lambda: c.call("time_zone_to_ambiguous_timestamp", c.p("tz"), c.p("datetime"))  # noqa: E731

    def as_given():
        offset = c.enum(AMBIGUOUS, "unambiguous", given())
        return c.ret(c.new(AMBIGUOUS_TS, datetime=c.p("datetime"), offset=offset))

    def reject(variant):
        return c.fail(variant, c.new(REJECT, given=given(), before=pair("before"), after=pair("after")))

    either = lambda: c.or_(same(pair("before")), same(pair("after")))  # noqa: E731
    prefer = c.seq(
        c.let("amb", found()),
        c.match(
            c.get(c.v("amb"), "offset"),
            [("unambiguous", c.seq()), ("gap", c.seq()), ("fold", c.if_(either(), as_given()))],
            bind="o",
        ),
        c.ret(c.v("amb")),
    )
    unambiguous = c.new(REJECT_UNAMBIGUOUS, given=given(), offset=c.v("o"))
    rejecting = c.seq(
        c.let("amb", found()),
        c.match(
            c.get(c.v("amb"), "offset"),
            [
                (
                    "unambiguous",
                    c.if_(c.not_(same(c.v("o"))), c.fail("offset_resolve_reject_unambiguous", unambiguous)),
                ),
                ("gap", reject("offset_resolve_reject_gap")),
                ("fold", c.if_(either(), as_given(), reject("offset_resolve_reject_fold"))),
            ],
            bind="o",
        ),
        c.ret(c.v("amb")),
    )
    return c.match(
        c.p("conflict"),
        [
            ("always_offset", as_given()),
            ("always_time_zone", c.ret(found())),
            ("prefer_offset", prefer),
            ("reject", rejecting),
        ],
    )


# --- Dst, printing ---


def _dst_fn(name, yes):
    @fn(name, [("dst", DST_KIND)], "bool")
    def gen(c):
        return c.ret(c.match(c.p("dst"), [("yes", c.k(yes, "bool")), ("no", c.k(not yes, "bool"))]))


_dst_fn("dst_is_dst", True)
_dst_fn("dst_is_std", False)


@fn("offset_print", [("offset", OFFSET), ("w", SINK)], "i64", calls=["text_print_int", "sink_push", "sink_len"])
def offset_print(c):
    """`Offset`'s `Display`: `+00` for zero, else the sign and the hours, then the minutes when they or the seconds
    aren't zero, then the seconds when they aren't zero or the minutes are (each part's magnitude, two digits)."""
    v = c.v
    s = lambda: c.wrap(c.get(c.p("offset"), "seconds"), "i64")  # noqa: E731
    zero = lambda name: c.eq(v(name), c.k64(0))  # noqa: E731

    def part(name):
        return c.seq(c.call("text_print_int", v(name), c.k(2, "i8"), c.p("w")), c.seq())

    parts = []
    for name, value in [("h", c.div(s(), c.k64(3600))), ("m", c.rem(c.div(s(), c.k64(60)), c.k64(60)))]:
        parts += [c.let(name, value), c.if_(c.lt(v(name), c.k64(0)), c.set(v(name), c.neg(v(name))))]
    parts += [c.let("sec", c.rem(s(), c.k64(60))), c.if_(c.lt(v("sec"), c.k64(0)), c.set(v("sec"), c.neg(v("sec"))))]
    return c.seq(
        *parts,
        c.if_(
            c.and_(zero("h"), c.and_(zero("m"), zero("sec"))),
            c.seq(push(c, "w", "+"), push(c, "w", "0"), push(c, "w", "0"), done(c, "w")),
        ),
        c.if_(c.lt(s(), c.k64(0)), push(c, "w", "-"), push(c, "w", "+")),
        part("h"),
        c.if_(c.and_(c.not_(zero("h")), c.and_(zero("m"), zero("sec"))), done(c, "w")),
        push(c, "w", ":"),
        part("m"),
        c.if_(c.and_(c.not_(zero("m")), zero("sec")), done(c, "w")),
        push(c, "w", ":"),
        part("sec"),
        done(c, "w"),
    )


@fn(
    "time_zone_abbreviation_print",
    [("abbreviation", ABBREVIATION), ("w", SINK)],
    "i64",
    calls=["text_print", "offset_print"],
)
def time_zone_abbreviation_print(c):
    """`TimeZoneOffsetInfo::abbreviation`: the text, or the offset as `Offset` displays it."""
    return c.match(
        c.p("abbreviation"),
        [
            ("text", c.ret(c.call("text_print", c.v("a"), c.p("w")))),
            ("offset", c.ret(c.call("offset_print", c.v("a"), c.p("w")))),
        ],
        bind="a",
    )


@fn("bytes_eq", [("a", BYTES), ("b", BYTES)], "bool", calls=["bytes_len", "bytes_byte"])
def bytes_eq(c):
    """Rust's `==` of two byte slices (the tests compare a time zone's data with it), from the last byte down."""
    i = lambda: c.v("i")  # noqa: E731
    return c.seq(
        c.let("i", c.call("bytes_len", c.p("a"))),
        c.if_(c.ne(i(), c.call("bytes_len", c.p("b"))), c.ret(c.k(False, "bool"))),
        c.loop(
            "down",
            c.if_(c.le(i(), c.k64(0)), c.ret(c.k(True, "bool"))),
            c.set(i(), c.sub(i(), c.k64(1))),
            c.if_(
                c.ne(c.call("bytes_byte", c.p("a"), i()), c.call("bytes_byte", c.p("b"), i())),
                c.ret(c.k(False, "bool")),
            ),
        ),
    )


# --- tests: fixtures (zic 2026e `-b fat` output, tz_data.py) ---

FAT = tz_data.zones()
for _fx, (_zone, _data) in FAT.items():
    fixture(_fx, _data)

# --- tests: cases (the oracle evaluates each, oracle.py) ---

CASES = []


def case(fn, *args):
    CASES.append(Case(fn, list(args)))


def _sec(dt):
    d, t = dt["date"], dt["time"]
    return calendar.timegm((d["year"], d["month"], d["day"], t["hour"], t["minute"], t["second"]))


def off(seconds):
    return {"seconds": seconds}


M = OFFSET_TOTAL_SECONDS_MAX
TS_MIN, TS_MAX = case_ts(UNIX_EPOCH_SECONDS_MIN), case_ts(UNIX_EPOCH_SECONDS_MAX, 999_999_999)
WALL_MIN, WALL_MAX = case_wall(-9999, 1, 1), case_wall(9999, 12, 31, 23, 59, 59, 999_999_999)
EVERY_TS = [TS_MIN, TS_MAX, case_ts(0), case_ts(-1, -1), case_ts(case_utc(2024, 7, 1, 12))]
EVERY_WALL = [WALL_MIN, WALL_MAX, case_wall(2024, 7, 1, 12)]

UTC, UNKNOWN = "utc", "unknown"


def fixed(seconds):
    return {"fixed": off(seconds)}


def posix(text):
    return {"posix": tz_of(text)}


def tzif(fx, name):
    """The TZif zone of the fixture `fx` named `name` (None: unnamed, `time_zone_tzif_system`)."""
    named = {"none": None} if name is None else {"some": name}
    return {"tzif": {"name": named, "data": fx, "tzif": tzif_of(FIXTURES[fx])}}


def _transitions(fx):
    """[(second, offset, previous offset)] of the fixture's transitions (unclamped)."""
    data = FIXTURES[fx]
    return tzif_transitions(data, tzif_of(data))


def _edges(trans):
    """The timestamps around the transitions `trans` and the wall clock datetimes at the edges of their gaps and
    folds (just before, the start, the end, just before the end)."""
    stamps, walls = [], []
    for s, o, prev in trans:
        if not UNIX_EPOCH_SECONDS_MIN < s < UNIX_EPOCH_SECONDS_MAX:
            continue
        stamps += [case_ts(s - 1, 999_999_999), case_ts(s), case_ts(s + 1)]
        lo, hi = s + min(o, prev), s + max(o, prev)
        walls += (
            [case_wall_of(lo - 1, 999_999_999), case_wall_of(lo), case_wall_of(hi - 1, 999_999_999), case_wall_of(hi)]
            if o != prev
            else []
        )
    return stamps, walls


def _lookups(tz, stamps, walls, accessors=True):
    if accessors:
        for name in ["iana_name", "is_unknown", "to_fixed_offset"]:
            case("time_zone_" + name, tz)
    for ts in EVERY_TS + stamps:
        for name in ["to_offset", "to_offset_info", "to_datetime", "preceding", "following"]:
            case("time_zone_" + name, tz, ts)
    for dt in EVERY_WALL + walls:
        case("time_zone_to_ambiguous_timestamp", tz, dt)
        case("time_zone_to_timestamp", tz, dt)


def _zone_cases(fx, name, picks, after=()):
    """A TZif zone's cases: its transitions `picks` (indices), the timestamps `after` (past its last)."""
    trans = _transitions(fx)
    stamps, walls = _edges([trans[i] for i in picks])
    _lookups(tzif(fx, name), stamps + [case_ts(s) for s in after], walls)


def _year_picks(fx, years, extra=()):
    """The indices of the fixture's transitions in the UTC years `years`, and `extra` ones (-1 the last)."""
    trans = _transitions(fx)
    found = [i for i, (s, _, _) in enumerate(trans) if time.gmtime(s).tm_year in years]
    return sorted(set(found + [i % len(trans) for i in extra]))


# construction
case("time_zone_utc")
case("time_zone_unknown")
for _s in [0, 19800, -M, M]:
    case("time_zone_fixed", off(_s))
    case("offset_to_time_zone", off(_s))
for _text in ["EST5EDT,M3.2.0,M11.1.0", "<+1030>-10:30<+11>-11,M10.1.0,M4.1.0", "JST-9", "", "EST5EDT", "EST5EDT,M3"]:
    case("time_zone_posix", _text)
for _fx, (_zone, _) in FAT.items():
    case("time_zone_tzif", _zone, _fx)
for _name, _fx in [("America/New_York", "new_york"), ("", "minimal_v1"), ("x", "v2_dst_rule_only"), ("y", "short")]:
    case("time_zone_tzif", _name, _fx)
for _fx in ["magic", "footer_posix", "inconsistent_offset", "utf8_ff"]:
    case("time_zone_tzif", "bad", _fx)
# the unnamed zone (the system's, read without a name: the oracle makes one per run, `tz_unnamed_of`)
UNNAMED_NY = tzif("fat_new_york", None)
case("time_zone_tzif_system", "fat_new_york")
for _fx in ["magic", "footer_posix", "utf8_ff"]:
    case("time_zone_tzif_system", _fx)
_lookups(UNNAMED_NY, [], [])

# the kinds without transitions
for _tz in [UTC, UNKNOWN, fixed(19800), fixed(-M), fixed(M), fixed(-3600 - 30)]:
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
    _st, _wl = _edges([(s, o, p) for s, p, o in _stamps])
    _lookups(posix(_text), _st + [case_ts(case_utc(9999, 6, 1)), case_ts(case_utc(1800, 6, 1))], _wl)

# TZif zones: fat (zic -b fat) and slim (jiff-tzdb), the first and last transitions, past the last (the footer's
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
def ats(dt, offset):
    return {"datetime": dt, "offset": offset}


def unambiguous(s):
    return {"unambiguous": off(s)}


def gap(before, after):
    return {"gap": {"before": off(before), "after": off(after)}}


def fold(before, after):
    return {"fold": {"before": off(before), "after": off(after)}}


# the last second whose wall clock time at offset 0 is a timestamp's
_LAST = UNIX_EPOCH_SECONDS_MAX
ATS = [
    ats(case_wall(2024, 7, 1, 12), unambiguous(0)),
    ats(case_wall(2024, 7, 1, 12), unambiguous(-14400)),
    ats(WALL_MAX, unambiguous(-18000)),
    ats(WALL_MIN, unambiguous(3600)),
    ats(WALL_MIN, unambiguous(-M)),
    ats(case_wall(2024, 3, 10, 2, 30), gap(-18000, -14400)),
    ats(case_wall(2024, 11, 3, 1, 30), fold(-14400, -18000)),
    ats(case_wall(2024, 10, 6, 2, 15), gap(37800, 39600)),
    # near the last timestamp: one offset of each converts, the other doesn't
    ats(case_wall_of(_LAST - 3600, 5), gap(-7200, 0)),
    ats(case_wall_of(_LAST - 3600, 5), fold(0, -7200)),
]
for _a in ATS:
    for _name in ["datetime", "offset", "is_ambiguous", "compatible", "earlier", "later", "unambiguous"]:
        case("ambiguous_timestamp_" + _name, _a)
for _a in ATS[5:7] + ATS[8:]:
    for _o in ["compatible", "earlier", "later", "reject"]:
        case("ambiguous_timestamp_disambiguate", _a, _o)

# offset conflicts: New York's gap, fold and an unambiguous datetime, with offsets agreeing or not
_NY = tzif("fat_new_york", "America/New_York")
for _dt, _given in [
    (case_wall(2024, 3, 10, 2, 30), [-18000, -14400, 0]),
    (case_wall(2024, 11, 3, 1, 30), [-14400, -18000, 3600]),
    (case_wall(2024, 7, 1, 12), [-14400, -18000]),
]:
    for _g in _given:
        for _cf in ["always_offset", "always_time_zone", "prefer_offset", "reject"]:
            case("offset_conflict_resolve", _cf, _dt, off(_g), _NY)
for _cf in ["always_offset", "always_time_zone", "prefer_offset", "reject"]:
    case("offset_conflict_resolve", _cf, WALL_MAX, off(-3600), UTC)
    case("offset_conflict_resolve", _cf, case_wall(2024, 1, 1), off(0), UTC)

for _d in ["yes", "no"]:
    case("dst_is_dst", _d)
    case("dst_is_std", _d)
for _s in [0, 3600, -18000, 19800, -34200, 61, -1, M, -M, 36000 + 59 * 60, -(3600 * 25 + 59)]:
    case("offset_print", off(_s))
for _a in [{"text": "EST"}, {"text": ""}, {"text": "日本"}, {"offset": off(19800)}, {"offset": off(-M)}]:
    case("time_zone_abbreviation_print", _a)
for _a, _b in [("new_york", "new_york"), ("new_york", "fat_new_york"), ("short", "magic"), ("minimal_v1", "utc")]:
    case("bytes_eq", _a, _b)


# --- the oracle (oracle.py) ---


def _rust_bytes(data):
    return "&[" + ", ".join(str(b) for b in data) + "]"


def _one_transition(dt, offset):
    """TZif data with one transition, making the datetime `dt` fall into the gap or fold `offset` (its offsets
    `before`, then `after`): the transition is at the last second the datetime is still in it."""
    kind = "gap" if "gap" in offset else "fold"
    before, after = offset[kind]["before"]["seconds"], offset[kind]["after"]["seconds"]
    at = _sec(dt) - max(before, after) + 1
    assert UNIX_EPOCH_SECONDS_MIN <= at <= UNIX_EPOCH_SECONDS_MAX, dt
    header = lambda *counts: b"TZif2" + bytes(15) + pystruct.pack(">6I", *counts)  # noqa: E731
    v1 = header(0, 0, 0, 0, 1, 4) + pystruct.pack(">iBB", 0, 0, 0) + b"UTC\0"
    types = pystruct.pack(">iBB", before, 0, 0) + pystruct.pack(">iBB", after, 0, 4) + b"BBB\0AAA\0"
    return v1 + header(0, 0, 0, 1, 2, 8) + pystruct.pack(">q", at) + bytes([1]) + types + b"\n\n"


def _rust_ats(a):
    """The `AmbiguousTimestamp` of the JSON `a` (`ats_of` asserts the time zone gives it)."""
    from .oracle import rust_str
    from .time import _jiff_datetime

    if "unambiguous" in a["offset"]:
        zone = "jiff::tz::TimeZone::fixed(jiff::tz::Offset::from_seconds({}).unwrap())".format(
            a["offset"]["unambiguous"]["seconds"]
        )
    else:
        zone = 'jiff::tz::TimeZone::tzif("t", {}).unwrap()'.format(
            _rust_bytes(_one_transition(a["datetime"], a["offset"]))
        )
    return "ats_of({}, {}, {})".format(zone, _jiff_datetime(a["datetime"]), rust_str(_json(a["offset"])))


def _json(value):
    import json

    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _rust_tz(tz):
    """The jiff `TimeZone` of the JSON `tz` (`tz_posix`, `tz_tzif` assert jiff-core parses its data to it)."""
    from .oracle import rust_str

    if tz == UTC:
        return "jiff::tz::TimeZone::UTC"
    if tz == UNKNOWN:
        return "jiff::tz::TimeZone::unknown()"
    if "fixed" in tz:
        return "jiff::tz::TimeZone::fixed(jiff::tz::Offset::from_seconds({}).unwrap())".format(tz["fixed"]["seconds"])
    if "posix" in tz:
        return "tz_posix({}, {})".format(rust_str(tz_text(tz["posix"])), rust_str(_json(tz["posix"])))
    z = tz["tzif"]
    if "none" in z["name"]:
        return "tz_unnamed(FX_{}, {})".format(z["data"].upper(), rust_str(_json(z["tzif"])))
    return "tz_tzif({}, FX_{}, {})".format(rust_str(z["name"]["some"]), z["data"].upper(), rust_str(_json(z["tzif"])))


def _rust_abbreviation(a):
    from .oracle import rust_str

    if "text" in a:
        return "String::from({})".format(rust_str(a["text"]))
    return "jiff::tz::Offset::from_seconds({}).unwrap().to_string()".format(a["offset"]["seconds"])


TZT = "jiff::tz::TimeZone"
ORACLE = {
    "time_zone_utc": "TzOut(tz_simple(&" + TZT + "::UTC))",
    "time_zone_unknown": "TzOut(tz_simple(&" + TZT + "::unknown()))",
    "time_zone_fixed": "TzOut(tz_simple(&" + TZT + "::fixed({O0})))",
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
    "bytes_eq": "{B0} == {B1}",
}
for _name in ["compatible", "earlier", "later", "unambiguous"]:
    ORACLE["ambiguous_timestamp_" + _name] = "{AT0}." + _name + "()"

# a TIME_ZONE argument's rendering is zoned.py's (`_rust_reg_tz`: this `_rust_tz`, registered with its JSON)
ORACLE_ARGS = {
    AMBIGUOUS_TS: ("AT", _rust_ats),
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
        "static FX_{}: &[u8] = &[{}];\n".format(fx.upper(), ", ".join(str(b) for b in data))
        for fx, (_, data) in FAT.items()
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
    m = re.match(
        r"datetime is ambiguous since it falls into a (gap|fold) between offsets " + _OFFSET + " and " + _OFFSET + "$",
        text,
    )
    if m:
        return ["ambiguous_because_" + m.group(1), {"before": _offset_of(m.group(2)), "after": _offset_of(m.group(3))}]
    if text.startswith("datetime could not resolve to"):
        given = _offset_of(re.search(r"datetime has offset `" + _OFFSET + "`", text).group(1))
        m = re.search(r"unambiguously has offset `" + _OFFSET + "`", text)
        if m:
            return ["offset_resolve_reject_unambiguous", {"given": given, "offset": _offset_of(m.group(1))}]
        m = re.search(r"falls in a (gap|fold).*offsets `" + _OFFSET + "` and `" + _OFFSET + "`", text)
        payload = {"given": given, "before": _offset_of(m.group(2)), "after": _offset_of(m.group(3))}
        return ["offset_resolve_reject_" + m.group(1), payload]
    return None
