"""text-llvm.atz: number text for the llvm target (every configuration: native, wasm32 WASI, wasm32 browser).

`int_text(out, n)` appends the decimal text of the i32 `n` to the byte buffer `out` (a `bytes_mut`: vec-llvm.atz's
`vec(u8)` borrowed mutably) and yields it as a `str` (slice-llvm.atz's `slice(u8)` over the bytes appended; it points
into the buffer, so it is read before the buffer grows again). `int_parse(s)` reads an i32 from the text `s` (an
optional `-` and one or more digits, nothing else) as an `option(i32)`: `none` for any other text or a value past the
i32 range.

`f64_text(out, x)` appends the shortest text that reads back as the f64 `x`, laid out as ECMAScript's
`Number.prototype.toString` lays numbers out, as a `str` the same way; a NaN or an infinity has no text (a trap), a
zero is `0`. C has no shortest round-trip formatter (printf's `%g` takes a precision; the ECMAScript layout needs
the shortest digits), so the digits are the module's own, the same on every platform: text_digits.py's: Steele & White's
free-format generation as Burger & Dybvig state it, over big integers of u32 limbs in zeroed globals (`LIMBS` limbs
after a count). `f64_parse(s)` reads an f64 from a JSON number's text (`-?digits(.digits)?([eE][+-]?digits)?`) as an
`option(f64)`: the grammar checked here, the value libc's `strtod`'s (libc-core.atz's: correctly rounded) over a
NUL-terminated copy; `none` for any other text, and for a magnitude past the f64 range (a JSON number cannot be an
infinity).

The `str`, buffer and option types are exported (`str_t`, `str_of`, `bytes_t`, `bytes_mut`, `bytes_new`,
`opt_i32_t`, `opt_i32_some`, `opt_i32_none`, `opt_f64_t`, `opt_f64_some`, `opt_f64_none`); a library's
own `slice(u8)`, `vec(u8)` and options are equal to them (they compare by element type). Every function is a
dependency a module gets on first use.
"""

from ..eco_mb import p
from ..llvm.kit import Kit
from . import text_digits
from .text_digits import LIMBS

FILE = "text-llvm.atz"
TYPE_EXPORTS = [
    "str_t",
    "str_of",
    "bytes_t",
    "bytes_mut",
    "bytes_new",
    "opt_i32_t",
    "opt_i32_some",
    "opt_i32_none",
    "opt_f64_t",
    "opt_f64_some",
    "opt_f64_none",
]
EXPORTS = ["int_text", "int_parse", "f64_text", "f64_parse"]


def _out_len(e, k):
    """The length of the `out` buffer, in a formatter's body: a usize value (the buffer's `len` is a read-only
    place)."""
    return e.mb.as_(e.fld(e.v("out"), "len"), k.lo("t_usize"))


def _out_byte(e, k, i):
    """The byte place `i` of the `out` buffer (the vec's bounds-checked element use)."""
    return e.call(e.fld(e.v("out"), "at"), i)


def _push(e, k, c):
    """Appends `c` (a character, or an integer expression of the byte's value) to the `out` buffer."""
    if isinstance(c, str):
        c = k.num(ord(c), "t_i32")
    return k.m(e.v("out"), "push", k.wrap(c, "t_u8"))


def _appended(e, k, start):
    """The `str` over the bytes of the `out` buffer from `start` (a usize expression) to its end."""
    return e.call(
        e.fld(e.call(e.fld(e.v("out"), "slice"), e.tup()), "sub"),
        e.tup(start, _out_len(e, k)),
    )


def _char(e, k, s, i):
    """Byte `i` (a usize) of the `str` `s`, as an i32 (a character code)."""
    return e.mb.as_(k.m(s, "at", i), k.lo("t_i32"))


def module(e):
    k = Kit(e)
    x = []
    k.bind(x)
    x.append(e.let("libc", e.import_local("libc", "libc-core.atz")))
    x.append(e.let("slice", e.import_local("slice", "slice-llvm.atz")))
    x.append(e.let("option", e.import_local("option", "option-llvm.atz")))
    x.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    x.append(e.let("str_r", e.call(e.fld(e.v("slice"), "type"), e.v("t_u8"))))
    x.append(e.let("str_t", e.fld(e.v("str_r"), "type")))
    x.append(e.let("str_of", e.fld(e.v("str_r"), "of")))
    x.append(e.let("bytes_r", e.call(e.fld(e.v("vec"), "type"), e.v("t_u8"))))
    for f, g in [("t", "type"), ("mut", "mut"), ("new", "new")]:
        x.append(e.let("bytes_" + f, e.fld(e.v("bytes_r"), g)))
    x.append(e.let("opt_r", e.call(e.fld(e.v("option"), "type"), e.v("t_i32"))))
    for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(e.let("opt_i32_" + f, e.fld(e.v("opt_r"), g)))
    x.append(e.let("opt_f64_r", e.call(e.fld(e.v("option"), "type"), e.v("t_f64"))))
    for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(e.let("opt_f64_" + f, e.fld(e.v("opt_f64_r"), g)))
    x.append(e.let("t_pu32", k.ptr_t("t_u32")))
    x.append(e.let("t_pi32", k.ptr_t("t_i32")))
    x.append(e.let("t_pi64", k.ptr_t("t_i64")))
    x.append(e.let("t_pf64", k.ptr_t("t_f64")))
    x.append(e.let("t_bg", e.call(k.llvm("array"), e.rec(p("elem", e.v("t_u32")), p("count", e.n(1 + LIMBS))))))
    x.append(e.let("t_digits", e.call(k.llvm("array"), e.rec(p("elem", e.v("t_u8")), p("count", e.n(DIGITS))))))
    _int_text(e, k, x)
    _int_parse(e, k, x)
    t = TextLlvm(e, k)
    text_digits.bigint(t, x)
    text_digits.f64_text(t, x)
    _f64_parse(e, k, x)
    return x + [e.ret(e.rec(*[p(n, e.v(n)) for n in TYPE_EXPORTS + EXPORTS]))]


# The digit buffer: a double's shortest digits are at most 17 (the generation traps past 30).
DIGITS = 32


def _int_text(e, k, x):
    """The digits come out lowest first and are reversed in place; the magnitude as u32 covers the most negative
    i32."""
    v = e.v
    k.dep(
        x,
        "int_text",
        ["out", "n"],
        ["bytes_mut", "t_i32"],
        "str_t",
        e.let("start", _out_len(e, k)),
        e.let("m", k.wrap(k.if_else(k.lt(v("n"), e.n(0)), k.neg(v("n")), v("n")), "t_u32")),
        k.loop(
            "digits",
            _push(e, k, k.add(k.rem(v("m"), e.n(10)), e.n(ord("0")))),
            e.mb.set(v("m"), k.div(v("m"), e.n(10))),
            k.if_(k.eq(v("m"), e.n(0)), k.brk("digits")),
        ),
        k.if_(k.lt(v("n"), e.n(0)), _push(e, k, "-")),
        e.let("i", v("start")),
        e.let("j", k.sub(_out_len(e, k), e.n(1))),
        k.loop(
            "reverse",
            k.if_(k.ge(v("i"), v("j")), k.brk("reverse")),
            e.let("c", _out_byte(e, k, v("i"))),
            k.set(_out_byte(e, k, v("i")), _out_byte(e, k, v("j"))),
            k.set(_out_byte(e, k, v("j")), v("c")),
            e.mb.set(v("i"), k.add(v("i"), e.n(1))),
            e.mb.set(v("j"), k.sub(v("j"), e.n(1))),
        ),
        k.ret(_appended(e, k, v("start"))),
    )


def _int_parse(e, k, x):
    """The digits accumulate negatively (the i32 range has one more negative value than positive)."""
    v = e.v
    none = k.ret(k.call("opt_i32_none", e.tup()))
    k.dep(
        x,
        "int_parse",
        ["s"],
        ["str_t"],
        "opt_i32_t",
        e.let("len", e.fld(v("s"), "len")),
        e.let("n", k.num(0, "t_i32")),
        e.let("i", k.num(0, "t_usize")),
        e.let("neg", k.num(0, "t_i32")),
        k.if_(
            k.and_(k.gt(v("len"), e.n(0)), k.eq(_char(e, k, v("s"), e.n(0)), e.n(ord("-")))),
            e.mb.set(v("neg"), e.n(1)),
            e.mb.set(v("i"), e.n(1)),
        ),
        k.if_(k.ge(v("i"), v("len")), none),
        k.loop(
            "digits",
            k.if_(k.ge(v("i"), v("len")), k.brk("digits")),
            e.let("c", _char(e, k, v("s"), v("i"))),
            k.if_(k.or_(k.lt(v("c"), e.n(ord("0"))), k.gt(v("c"), e.n(ord("9")))), none),
            e.let("d", k.sub(v("c"), e.n(ord("0")))),
            k.if_(
                k.or_(
                    k.lt(v("n"), e.n(-214748364)),
                    k.and_(k.eq(v("n"), e.n(-214748364)), k.gt(v("d"), e.n(8))),
                ),
                none,
            ),
            e.mb.set(v("n"), k.sub(k.mul(v("n"), e.n(10)), v("d"))),
            e.mb.set(v("i"), k.add(v("i"), e.n(1))),
        ),
        k.if_(k.and_(k.eq(v("neg"), e.n(0)), k.eq(v("n"), e.n(-2147483648))), none),
        k.ret(k.call("opt_i32_some", k.if_else(k.ne(v("neg"), e.n(0)), v("n"), k.neg(v("n"))))),
    )


class TextLlvm:
    """text_digits's text kit over the llvm kit `k`: the big integers are `ptr(u32)` to zeroed globals, the digit
    buffer, the decimal point's position and the double's bits globals of their own; `ceil` is libm's."""

    STORAGE = {"bg": "t_bg", "digits": "t_digits", "f64": "t_f64", "i32": "t_i32"}
    bg_t = "t_pu32"
    bool_t = "t_i1"

    def __init__(self, e, k):
        self.e = e
        self.k = k

    def i32(self, n):
        return self.k.num(n, "t_i32")

    def i64(self, n):
        return self.k.num(n, "t_i64")

    def u32(self, n):
        return self.k.num(n, "t_u32")

    def f64(self, n):
        return self.k.num(n, "t_f64")

    def wrap(self, ty, x):
        return self.k.wrap(x, ty)

    def dep(self, out, name, params, param_types, ret, *stmts):
        self.k.dep(out, name, params, param_types, ret, *stmts)

    def ifelse(self, cond, then, else_):
        return self.k.if_else(cond, then, else_)

    def trap(self):
        return self.e.call(self.k.lof("llvm", "trap"), self.e.tup())

    def ceil(self, f):
        return self.k.lib("libc", "ceil", f)

    def storage(self, out, name, kind):
        self.k.global_(out, name, self.STORAGE[kind])

    def blk(self, name):
        return self.k.cast(self.k.gptr(name), "t_pu32")

    def n_of(self, a):
        return self.k.at(a, 0)

    def limb(self, a, i):
        if isinstance(i, int):
            i = self.e.n(i)
        return self.k.at(a, self.k.add(i, self.e.n(1)))

    def digit_at(self, i):
        return self.k.at(self.k.cast(self.k.gptr("fdigits"), "t_pu8"), i)

    def fk(self):
        return self.k.at(self.k.gptr("fk"), 0)

    def fbits_f64(self):
        return self.k.at(self.k.gptr("fbits"), 0)

    def fbits_i64(self):
        return self.k.at(self.k.cast(self.k.gptr("fbits"), "t_pi64"), 0)

    def push(self, c):
        return _push(self.e, self.k, c)

    def out_len(self):
        return _out_len(self.e, self.k)

    def appended(self, start):
        return _appended(self.e, self.k, start)


def _f64_parse(e, k, x):
    """`f64_parse`: the JSON number grammar checked, then libc's `strtod` over a NUL-terminated copy (an owned byte
    vec, freed when the function returns)."""
    v = e.v
    none = k.ret(k.call("opt_f64_none", e.tup()))

    def char(i):
        return _char(e, k, v("s"), i)

    def is_digit(c):
        return k.and_(k.ge(c, e.n(ord("0"))), k.le(c, e.n(ord("9"))))

    def digits(label):
        """Statements: one or more digits from `i` (none when there is none)."""
        return [
            e.let(label + "_from", v("i")),
            k.loop(
                label,
                k.if_(k.ge(v("i"), v("len")), k.brk(label)),
                k.if_(k.not_(is_digit(char(v("i")))), k.brk(label)),
                e.mb.set(v("i"), k.add(v("i"), e.n(1))),
            ),
            k.if_(k.eq(v("i"), v(label + "_from")), none),
        ]

    def at_is(*cs):
        cond = k.eq(char(v("i")), e.n(ord(cs[0])))
        for c in cs[1:]:
            cond = k.or_(cond, k.eq(char(v("i")), e.n(ord(c))))
        return k.and_(k.lt(v("i"), v("len")), cond)

    k.dep(
        x,
        "f64_parse",
        ["s"],
        ["str_t"],
        "opt_f64_t",
        e.let("len", e.fld(v("s"), "len")),
        e.let("i", k.num(0, "t_usize")),
        k.if_(at_is("-"), e.mb.set(v("i"), k.add(v("i"), e.n(1)))),
        *digits("int"),
        k.if_(at_is("."), e.mb.set(v("i"), k.add(v("i"), e.n(1))), *digits("frac")),
        k.if_(
            at_is("e", "E"),
            e.mb.set(v("i"), k.add(v("i"), e.n(1))),
            k.if_(at_is("+", "-"), e.mb.set(v("i"), k.add(v("i"), e.n(1)))),
            *digits("exp"),
        ),
        k.if_(k.ne(v("i"), v("len")), none),
        e.let("z", k.call("bytes_new", e.tup())),
        k.for_("ci", k.num(0, "t_usize"), v("len"), "copy", k.m(v("z"), "push", k.m(v("s"), "at", v("ci")))),
        _push_to(e, k, "z", 0),
        e.let("r", k.lib("libc", "strtod", e.fld(e.call(e.fld(v("z"), "slice"), e.tup()), "data"), k.null())),
        k.if_(k.or_(k.gt(v("r"), k.num(F64_MAX, "t_f64")), k.lt(v("r"), k.num(-F64_MAX, "t_f64"))), none),
        k.ret(k.call("opt_f64_some", v("r"))),
    )


F64_MAX = 1.7976931348623157e308


def _push_to(e, k, vec, byte):
    """Appends the byte `byte` (a Python int) to the byte vec bound as `vec`."""
    return k.m(e.v(vec), "push", k.num(byte, "t_u8"))
