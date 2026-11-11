"""Signed durations (jiff signed_duration.rs).

jiff's `Option`-returning operations (`checked_*`, `try_from_*`) are fallible functions failing with
`signed_duration_overflow`; so are the operations jiff panics in on overflow (`new`, `abs`): their checked forms.

The statement helpers here (`sd_add`, `balance`, `add_overflows`, ...) are shared with offset.py and timestamp.py,
which do signed duration arithmetic inside their own bodies (with their own errors)."""

from .spec import I64_MAX, I64_MIN, NANOS_PER_SEC, Case, error, fn, struct

SD = struct("signed_duration", ("secs", "i64"), ("nanos", "i32"))

# a signed duration operation overflowed (jiff returns `None`, or panics in `new` and `abs`)
error("signed_duration_overflow")

SUBSEC_MAX = NANOS_PER_SEC - 1


def k64(c, n):
    return c.k(n, "i64")


def k32(c, n):
    return c.k(n, "i32")


def add_overflows(c, a, b):
    """A bool: the i64 sum `a() + b()` (thunks, without effects) overflows (the bound is computed only on the side
    where it can't overflow itself)."""
    below = c.if_(c.lt(b(), k64(c, 0)), c.lt(a(), c.sub(k64(c, I64_MIN), b())), c.k(False, "bool"))
    return c.if_(c.gt(b(), k64(c, 0)), c.gt(a(), c.sub(k64(c, I64_MAX), b())), below)


def is_negative(c, d):
    """The signed duration `d()` (a thunk) is negative."""
    return c.or_(c.lt(c.get(d(), "secs"), k64(c, 0)), c.lt(c.get(d(), "nanos"), k32(c, 0)))


def is_positive(c, d):
    return c.or_(c.gt(c.get(d(), "secs"), k64(c, 0)), c.gt(c.get(d(), "nanos"), k32(c, 0)))


def balance(c, s, n):
    """Statements giving the locals `s` (i64) and `n` (i32, `|n| < 10^9`) the same sign, moving one second toward
    zero (never overflows)."""
    sv, nv = (lambda: c.v(s)), (lambda: c.v(n))
    return c.seq(
        c.if_(
            c.and_(c.lt(sv(), k64(c, 0)), c.gt(nv(), k32(c, 0))),
            c.seq(c.set(sv(), c.add(sv(), k64(c, 1))), c.set(nv(), c.sub(nv(), k32(c, NANOS_PER_SEC)))),
        ),
        c.if_(
            c.and_(c.gt(sv(), k64(c, 0)), c.lt(nv(), k32(c, 0))),
            c.seq(c.set(sv(), c.sub(sv(), k64(c, 1))), c.set(nv(), c.add(nv(), k32(c, NANOS_PER_SEC)))),
        ),
    )


def sd_value(c, secs, nanos):
    return c.new(SD, secs=secs, nanos=nanos)


def sd_min(c):
    return sd_value(c, k64(c, I64_MIN), k32(c, -SUBSEC_MAX))


def sd_max(c):
    return sd_value(c, k64(c, I64_MAX), k32(c, SUBSEC_MAX))


def sd_neg(c, d):
    """The negation of the signed duration `d()` whose seconds aren't `i64::MIN`."""
    return sd_value(c, c.neg(c.get(d(), "secs")), c.neg(c.get(d(), "nanos")))


def secs_is_min(c, d):
    return c.eq(c.get(d(), "secs"), k64(c, I64_MIN))


def sd_add(c, a, b, overflow, done):
    """Statements adding the signed durations `a()`, `b()` (jiff's `checked_add`) into the locals `__ss`, `__sn`, then
    `done()`. On overflow, `overflow()` (a statement leaving the body); `overflow` None: the sum can't overflow."""
    s, n = (lambda: c.v("__ss")), (lambda: c.v("__sn"))
    sa, sb = (lambda: c.get(a(), "secs")), (lambda: c.get(b(), "secs"))
    checks = [] if overflow is None else [c.if_(add_overflows(c, sa, sb), overflow())]
    carry_up = [] if overflow is None else [c.if_(c.eq(s(), k64(c, I64_MAX)), overflow())]
    carry_down = [] if overflow is None else [c.if_(c.eq(s(), k64(c, I64_MIN)), overflow())]
    return c.seq(
        *checks,
        c.let("__ss", c.add(sa(), sb())),
        c.let("__sn", c.add(c.get(a(), "nanos"), c.get(b(), "nanos"))),
        c.if_(
            c.ne(n(), k32(c, 0)),
            c.seq(
                c.if_(
                    c.ge(n(), k32(c, NANOS_PER_SEC)),
                    c.seq(c.set(n(), c.sub(n(), k32(c, NANOS_PER_SEC))), *carry_up, c.set(s(), c.add(s(), k64(c, 1)))),
                    c.if_(
                        c.le(n(), k32(c, -NANOS_PER_SEC)),
                        c.seq(
                            c.set(n(), c.add(n(), k32(c, NANOS_PER_SEC))),
                            *carry_down,
                            c.set(s(), c.sub(s(), k64(c, 1))),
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
            c.not_(c.and_(c.gt(n(), k32(c, -NANOS_PER_SEC)), c.lt(n(), k32(c, NANOS_PER_SEC)))),
            c.seq(
                c.let("add", c.wrap(c.div(n(), k32(c, NANOS_PER_SEC)), "i64")),
                c.if_(add_overflows(c, s, lambda: c.v("add")), _overflow(c)),
                c.set(s(), c.add(s(), c.v("add"))),
                c.set(n(), c.rem(n(), k32(c, NANOS_PER_SEC))),
            ),
        ),
        balance(c, "s", "n"),
        c.ret(sd_value(c, s(), n())),
    )


@fn("signed_duration_zero", [], SD)
def signed_duration_zero(c):
    return c.ret(sd_value(c, k64(c, 0), k32(c, 0)))


@fn("signed_duration_min", [], SD)
def signed_duration_min(c):
    return c.ret(sd_min(c))


@fn("signed_duration_max", [], SD)
def signed_duration_max(c):
    return c.ret(sd_max(c))


@fn("signed_duration_from_secs", [("secs", "i64")], SD)
def signed_duration_from_secs(c):
    return c.ret(sd_value(c, c.p("secs"), k32(c, 0)))


def _from_units(c, name, per_sec, nanos_per):
    """`SignedDuration::from_<unit>` for the i64 parameter `name` of a unit `per_sec` to the second."""
    return c.ret(
        sd_value(
            c,
            c.div(c.p(name), k64(c, per_sec)),
            c.mul(c.wrap(c.rem(c.p(name), k64(c, per_sec)), "i32"), k32(c, nanos_per)),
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
        c.if_(c.or_(c.lt(x(), k64(c, lo)), c.gt(x(), k64(c, hi))), _overflow(c)),
        c.ret(sd_value(c, c.mul(x(), k64(c, per)), k32(c, 0))),
    )


@fn("signed_duration_try_from_hours", [("hours", "i64")], SD, fallible=True)
def signed_duration_try_from_hours(c):
    return _try_from(c, "hours", 3600)


@fn("signed_duration_try_from_mins", [("mins", "i64")], SD, fallible=True)
def signed_duration_try_from_mins(c):
    return _try_from(c, "mins", 60)


# --- accessors ---


@fn("signed_duration_is_zero", [("duration", SD)], "bool")
def signed_duration_is_zero(c):
    d = _d(c)
    return c.ret(c.and_(c.eq(c.get(d(), "secs"), k64(c, 0)), c.eq(c.get(d(), "nanos"), k32(c, 0))))


@fn("signed_duration_is_positive", [("duration", SD)], "bool")
def signed_duration_is_positive(c):
    return c.ret(is_positive(c, _d(c)))


@fn("signed_duration_is_negative", [("duration", SD)], "bool")
def signed_duration_is_negative(c):
    return c.ret(is_negative(c, _d(c)))


def signum_of(c, d):
    """The i8 signum of `d()` (a thunk of a struct with the i64 field `secs` and the i32 field `nanos` of one
    sign)."""
    zero = c.and_(c.eq(c.get(d(), "secs"), k64(c, 0)), c.eq(c.get(d(), "nanos"), k32(c, 0)))
    pos = c.or_(c.gt(c.get(d(), "secs"), k64(c, 0)), c.gt(c.get(d(), "nanos"), k32(c, 0)))
    return c.if_(zero, c.k(0, "i8"), c.if_(pos, c.k(1, "i8"), c.k(-1, "i8")))


@fn("signed_duration_signum", [("duration", SD)], "i8")
def signed_duration_signum(c):
    return c.ret(signum_of(c, _d(c)))


@fn("signed_duration_as_secs", [("duration", SD)], "i64")
def signed_duration_as_secs(c):
    return c.ret(c.get(c.p("duration"), "secs"))


@fn("signed_duration_as_mins", [("duration", SD)], "i64")
def signed_duration_as_mins(c):
    return c.ret(c.div(c.get(c.p("duration"), "secs"), k64(c, 60)))


@fn("signed_duration_as_hours", [("duration", SD)], "i64")
def signed_duration_as_hours(c):
    return c.ret(c.div(c.get(c.p("duration"), "secs"), k64(c, 3600)))


@fn("signed_duration_subsec_nanos", [("duration", SD)], "i32")
def signed_duration_subsec_nanos(c):
    return c.ret(c.get(c.p("duration"), "nanos"))


@fn("signed_duration_subsec_micros", [("duration", SD)], "i32")
def signed_duration_subsec_micros(c):
    return c.ret(c.div(c.get(c.p("duration"), "nanos"), k32(c, 1000)))


@fn("signed_duration_subsec_millis", [("duration", SD)], "i32")
def signed_duration_subsec_millis(c):
    return c.ret(c.div(c.get(c.p("duration"), "nanos"), k32(c, 1_000_000)))


# --- arithmetic ---


@fn("signed_duration_checked_neg", [("duration", SD)], SD, fallible=True)
def signed_duration_checked_neg(c):
    return c.seq(c.if_(secs_is_min(c, _d(c)), _overflow(c)), c.ret(sd_neg(c, _d(c))))


@fn("signed_duration_abs", [("duration", SD)], SD, fallible=True)
def signed_duration_abs(c):
    d = _d(c)

    def abs_of(field, k):
        return c.if_(c.lt(c.get(d(), field), k(c, 0)), c.neg(c.get(d(), field)), c.get(d(), field))

    return c.seq(c.if_(secs_is_min(c, d), _overflow(c)), c.ret(sd_value(c, abs_of("secs", k64), abs_of("nanos", k32))))


def _lhs_rhs(c):
    return (lambda: c.p("lhs")), (lambda: c.p("rhs"))


@fn("signed_duration_checked_add", [("lhs", SD), ("rhs", SD)], SD, fallible=True)
def signed_duration_checked_add(c):
    a, b = _lhs_rhs(c)
    return sd_add(c, a, b, lambda: _overflow(c), lambda: c.ret(sd_sum(c)))


def _saturated(c, negative):
    """Returns `MIN` when `negative` (a bool expression), else `MAX`."""
    return c.ret(c.if_(negative, sd_min(c), sd_max(c)))


@fn("signed_duration_saturating_add", [("lhs", SD), ("rhs", SD)], SD)
def signed_duration_saturating_add(c):
    a, b = _lhs_rhs(c)
    return sd_add(c, a, b, lambda: _saturated(c, is_negative(c, b)), lambda: c.ret(sd_sum(c)))


@fn("signed_duration_checked_sub", [("lhs", SD), ("rhs", SD)], SD, fallible=True)
def signed_duration_checked_sub(c):
    a, b = _lhs_rhs(c)
    return c.seq(
        c.if_(secs_is_min(c, b), _overflow(c)),
        sd_add(c, a, lambda: sd_neg(c, b), lambda: _overflow(c), lambda: c.ret(sd_sum(c))),
    )


@fn("signed_duration_saturating_sub", [("lhs", SD), ("rhs", SD)], SD)
def signed_duration_saturating_sub(c):
    a, b = _lhs_rhs(c)
    saturate = lambda: _saturated(c, is_positive(c, b))  # noqa: E731
    return c.seq(
        c.if_(secs_is_min(c, b), saturate()), sd_add(c, a, lambda: sd_neg(c, b), saturate, lambda: c.ret(sd_sum(c)))
    )


def _mul(c, overflow):
    """`checked_mul` of the parameters `duration` and `rhs` (i32), `overflow()` leaving on overflow."""
    d = _d(c)
    r, secs, add = (lambda: c.v("r")), (lambda: c.get(d(), "secs")), (lambda: c.v("addsecs"))
    nps = lambda: k64(c, NANOS_PER_SEC)  # noqa: E731
    return c.seq(
        c.let("r", c.wrap(c.p("rhs"), "i64")),
        c.let("n64", c.mul(c.wrap(c.get(d(), "nanos"), "i64"), r())),
        c.let("addsecs", c.div(c.v("n64"), nps())),
        c.let("nanos", c.wrap(c.rem(c.v("n64"), nps()), "i32")),
        c.if_(
            c.gt(r(), k64(c, 0)),
            c.if_(
                c.or_(c.gt(secs(), c.div(k64(c, I64_MAX), r())), c.lt(secs(), c.div(k64(c, I64_MIN), r()))), overflow()
            ),
        ),
        c.if_(c.eq(r(), k64(c, -1)), c.if_(c.eq(secs(), k64(c, I64_MIN)), overflow())),
        c.if_(
            c.lt(r(), k64(c, -1)),
            c.if_(
                c.or_(c.lt(secs(), c.div(k64(c, I64_MAX), r())), c.gt(secs(), c.div(k64(c, I64_MIN), r()))), overflow()
            ),
        ),
        c.let("product", c.mul(secs(), r())),
        c.if_(add_overflows(c, lambda: c.v("product"), add), overflow()),
        c.ret(sd_value(c, c.add(c.v("product"), add()), c.v("nanos"))),
    )


@fn("signed_duration_checked_mul", [("duration", SD), ("rhs", "i32")], SD, fallible=True)
def signed_duration_checked_mul(c):
    return _mul(c, lambda: _overflow(c))


@fn("signed_duration_saturating_mul", [("duration", SD), ("rhs", "i32")], SD)
def signed_duration_saturating_mul(c):
    rhs_neg = lambda: c.lt(c.p("rhs"), k32(c, 0))  # noqa: E731
    negative = lambda: c.if_(is_negative(c, _d(c)), c.not_(rhs_neg()), rhs_neg())  # noqa: E731
    return _mul(c, lambda: _saturated(c, negative()))


@fn("signed_duration_checked_div", [("duration", SD), ("rhs", "i32")], SD, fallible=True)
def signed_duration_checked_div(c):
    d = _d(c)
    r = lambda: c.v("r")  # noqa: E731
    return c.seq(
        c.if_(c.eq(c.p("rhs"), k32(c, 0)), _overflow(c)),
        c.if_(c.and_(secs_is_min(c, d), c.eq(c.p("rhs"), k32(c, -1))), _overflow(c)),
        c.let("r", c.wrap(c.p("rhs"), "i64")),
        c.let("secs", c.div(c.get(d(), "secs"), r())),
        c.let("addsecs", c.rem(c.get(d(), "secs"), r())),
        c.let("nanos", c.div(c.get(d(), "nanos"), c.p("rhs"))),
        c.let("addnanos", c.rem(c.get(d(), "nanos"), c.p("rhs"))),
        c.let("left", c.add(c.mul(c.v("addsecs"), k64(c, NANOS_PER_SEC)), c.wrap(c.v("addnanos"), "i64"))),
        c.set(c.v("nanos"), c.add(c.v("nanos"), c.wrap(c.div(c.v("left"), r()), "i32"))),
        c.ret(sd_value(c, c.v("secs"), c.v("nanos"))),
    )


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


# --- the oracle (oracle.py) ---

SDT = "jiff::SignedDuration"

ORACLE = {
    "signed_duration_new": "sd_catch(|| " + SDT + "::new({a0}, {a1}))",
    "signed_duration_zero": SDT + "::ZERO",
    "signed_duration_min": SDT + "::MIN",
    "signed_duration_max": SDT + "::MAX",
    "signed_duration_try_from_hours": "sd_opt(" + SDT + "::try_from_hours({a0}))",
    "signed_duration_try_from_mins": "sd_opt(" + SDT + "::try_from_mins({a0}))",
    "signed_duration_abs": "sd_catch(|| {S0}.abs())",
    "signed_duration_checked_neg": "sd_opt({S0}.checked_neg())",
}
for _name in ["from_secs", "from_millis", "from_micros", "from_nanos"]:
    ORACLE["signed_duration_" + _name] = SDT + "::" + _name + "({a0})"
for _name in UNARY:
    ORACLE.setdefault("signed_duration_" + _name, "{S0}." + _name + "()")
for _name in ["checked_add", "checked_sub"]:
    ORACLE["signed_duration_" + _name] = "sd_opt({S0}." + _name + "({S1}))"
for _name in ["saturating_add", "saturating_sub"]:
    ORACLE["signed_duration_" + _name] = "{S0}." + _name + "({S1})"
ORACLE["signed_duration_checked_mul"] = "sd_opt({S0}.checked_mul({a1}))"
ORACLE["signed_duration_checked_div"] = "sd_opt({S0}.checked_div({a1}))"
ORACLE["signed_duration_saturating_mul"] = "{S0}.saturating_mul({a1})"

ORACLE_ARGS = {
    SD: ("S", SDT + "::new({secs}, {nanos})"),
}

ORACLE_ENUM_ARGS = {}

# `sd_opt`: jiff's `None` as the `signed_duration_overflow` error (oracle.error_of); `sd_catch`: a panic as it.
ORACLE_OUT = """
impl Out for jiff::SignedDuration {
    fn out(&self) -> String {
        format!("{{\\"secs\\":{},\\"nanos\\":{}}}", self.as_secs(), self.subsec_nanos())
    }
}

const SD_OVERFLOW: &str = "jiff-port: signed duration overflow";

fn sd_opt<T>(o: Option<T>) -> Result<T, &'static str> {
    o.ok_or(SD_OVERFLOW)
}

fn sd_catch<T>(f: impl FnOnce() -> T + std::panic::UnwindSafe) -> Result<T, &'static str> {
    std::panic::set_hook(Box::new(|_| {}));
    let r = std::panic::catch_unwind(f).map_err(|_| SD_OVERFLOW);
    let _ = std::panic::take_hook();
    r
}
"""
