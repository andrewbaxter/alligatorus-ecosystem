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

from ..eco_mb import entry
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


def _out_len(builder, k):
    """The length of the `out` buffer, in a formatter's body: a usize value (the buffer's `len` is a read-only
    place)."""
    return builder.module_builder.as_(builder.field(builder.use("out"), "len"), k.lo("t_usize"))


def _out_byte(builder, k, i):
    """The byte place `i` of the `out` buffer (the vec's bounds-checked element use)."""
    return builder.call(builder.field(builder.use("out"), "at"), i)


def _push(builder, k, c):
    """Appends `c` (a character, or an integer expression of the byte's value) to the `out` buffer."""
    if isinstance(c, str):
        c = k.num(ord(c), "t_i32")
    return k.m(builder.use("out"), "push", k.wrap(c, "t_u8"))


def _appended(builder, k, start):
    """The `str` over the bytes of the `out` buffer from `start` (a usize expression) to its end."""
    return builder.call(
        builder.field(builder.call(builder.field(builder.use("out"), "slice"), builder.tuple()), "sub"),
        builder.tuple(start, _out_len(builder, k)),
    )


def _char(builder, k, s, i):
    """Byte `i` (a usize) of the `str` `s`, as an i32 (a character code)."""
    return builder.module_builder.as_(k.m(s, "at", i), k.lo("t_i32"))


def module(builder):
    k = Kit(builder)
    x = []
    k.bind(x)
    x.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    x.append(builder.let("slice", builder.import_local("slice", "slice-llvm.atz")))
    x.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    x.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    x.append(builder.let("str_r", builder.call(builder.field(builder.use("slice"), "type"), builder.use("t_u8"))))
    x.append(builder.let("str_t", builder.field(builder.use("str_r"), "type")))
    x.append(builder.let("str_of", builder.field(builder.use("str_r"), "of")))
    x.append(builder.let("bytes_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use("t_u8"))))
    for f, g in [("t", "type"), ("mut", "mut"), ("new", "new")]:
        x.append(builder.let("bytes_" + f, builder.field(builder.use("bytes_r"), g)))
    x.append(builder.let("opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("t_i32"))))
    for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(builder.let("opt_i32_" + f, builder.field(builder.use("opt_r"), g)))
    x.append(builder.let("opt_f64_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("t_f64"))))
    for f, g in [("t", "type"), ("some", "some"), ("none", "none")]:
        x.append(builder.let("opt_f64_" + f, builder.field(builder.use("opt_f64_r"), g)))
    x.append(builder.let("t_pu32", k.ptr_t("t_u32")))
    x.append(builder.let("t_pi32", k.ptr_t("t_i32")))
    x.append(builder.let("t_pi64", k.ptr_t("t_i64")))
    x.append(builder.let("t_pf64", k.ptr_t("t_f64")))
    x.append(
        builder.let(
            "t_bg",
            builder.call(
                k.llvm("array"),
                builder.record(entry("elem", builder.use("t_u32")), entry("count", builder.number(1 + LIMBS))),
            ),
        )
    )
    x.append(
        builder.let(
            "t_digits",
            builder.call(
                k.llvm("array"),
                builder.record(entry("elem", builder.use("t_u8")), entry("count", builder.number(DIGITS))),
            ),
        )
    )
    _int_text(builder, k, x)
    _int_parse(builder, k, x)
    t = TextLlvm(builder, k)
    text_digits.bigint(t, x)
    text_digits.f64_text(t, x)
    _f64_parse(builder, k, x)
    return x + [builder.return_(builder.record(*[entry(n, builder.use(n)) for n in TYPE_EXPORTS + EXPORTS]))]


# The digit buffer: a double's shortest digits are at most 17 (the generation traps past 30).
DIGITS = 32


def _int_text(builder, k, x):
    """The digits come out lowest first and are reversed in place; the magnitude as u32 covers the most negative
    i32."""
    v = builder.use
    k.dep(
        x,
        "int_text",
        ["out", "n"],
        ["bytes_mut", "t_i32"],
        "str_t",
        builder.let("start", _out_len(builder, k)),
        builder.let("m", k.wrap(k.if_else(k.lt(v("n"), builder.number(0)), k.neg(v("n")), v("n")), "t_u32")),
        k.loop(
            "digits",
            _push(builder, k, k.add(k.rem(v("m"), builder.number(10)), builder.number(ord("0")))),
            builder.module_builder.set(v("m"), k.div(v("m"), builder.number(10))),
            k.if_(k.eq(v("m"), builder.number(0)), k.brk("digits")),
        ),
        k.if_(k.lt(v("n"), builder.number(0)), _push(builder, k, "-")),
        builder.let("i", v("start")),
        builder.let("j", k.sub(_out_len(builder, k), builder.number(1))),
        k.loop(
            "reverse",
            k.if_(k.ge(v("i"), v("j")), k.brk("reverse")),
            builder.let("c", _out_byte(builder, k, v("i"))),
            k.set(_out_byte(builder, k, v("i")), _out_byte(builder, k, v("j"))),
            k.set(_out_byte(builder, k, v("j")), v("c")),
            builder.module_builder.set(v("i"), k.add(v("i"), builder.number(1))),
            builder.module_builder.set(v("j"), k.sub(v("j"), builder.number(1))),
        ),
        k.ret(_appended(builder, k, v("start"))),
    )


def _int_parse(builder, k, x):
    """The digits accumulate negatively (the i32 range has one more negative value than positive)."""
    v = builder.use
    none = k.ret(k.call("opt_i32_none", builder.tuple()))
    k.dep(
        x,
        "int_parse",
        ["s"],
        ["str_t"],
        "opt_i32_t",
        builder.let("len", builder.field(v("s"), "len")),
        builder.let("n", k.num(0, "t_i32")),
        builder.let("i", k.num(0, "t_usize")),
        builder.let("neg", k.num(0, "t_i32")),
        k.if_(
            k.and_(
                k.gt(v("len"), builder.number(0)),
                k.eq(_char(builder, k, v("s"), builder.number(0)), builder.number(ord("-"))),
            ),
            builder.module_builder.set(v("neg"), builder.number(1)),
            builder.module_builder.set(v("i"), builder.number(1)),
        ),
        k.if_(k.ge(v("i"), v("len")), none),
        k.loop(
            "digits",
            k.if_(k.ge(v("i"), v("len")), k.brk("digits")),
            builder.let("c", _char(builder, k, v("s"), v("i"))),
            k.if_(k.or_(k.lt(v("c"), builder.number(ord("0"))), k.gt(v("c"), builder.number(ord("9")))), none),
            builder.let("d", k.sub(v("c"), builder.number(ord("0")))),
            k.if_(
                k.or_(
                    k.lt(v("n"), builder.number(-214748364)),
                    k.and_(k.eq(v("n"), builder.number(-214748364)), k.gt(v("d"), builder.number(8))),
                ),
                none,
            ),
            builder.module_builder.set(v("n"), k.sub(k.mul(v("n"), builder.number(10)), v("d"))),
            builder.module_builder.set(v("i"), k.add(v("i"), builder.number(1))),
        ),
        k.if_(k.and_(k.eq(v("neg"), builder.number(0)), k.eq(v("n"), builder.number(-2147483648))), none),
        k.ret(k.call("opt_i32_some", k.if_else(k.ne(v("neg"), builder.number(0)), v("n"), k.neg(v("n"))))),
    )


class TextLlvm:
    """text_digits's text kit over the llvm kit `k`: the big integers are `ptr(u32)` to zeroed globals, the digit
    buffer, the decimal point's position and the double's bits globals of their own; `ceil` is libm's."""

    STORAGE = {"bg": "t_bg", "digits": "t_digits", "f64": "t_f64", "i32": "t_i32"}
    bg_t = "t_pu32"
    bool_t = "t_i1"

    def __init__(self, builder, k):
        self.builder = builder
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
        return self.builder.call(self.k.lof("llvm", "trap"), self.builder.tuple())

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
            i = self.builder.number(i)
        return self.k.at(a, self.k.add(i, self.builder.number(1)))

    def digit_at(self, i):
        return self.k.at(self.k.cast(self.k.gptr("fdigits"), "t_pu8"), i)

    def fk(self):
        return self.k.at(self.k.gptr("fk"), 0)

    def fbits_f64(self):
        return self.k.at(self.k.gptr("fbits"), 0)

    def fbits_i64(self):
        return self.k.at(self.k.cast(self.k.gptr("fbits"), "t_pi64"), 0)

    def push(self, c):
        return _push(self.builder, self.k, c)

    def out_len(self):
        return _out_len(self.builder, self.k)

    def appended(self, start):
        return _appended(self.builder, self.k, start)


def _f64_parse(builder, k, x):
    """`f64_parse`: the JSON number grammar checked, then libc's `strtod` over a NUL-terminated copy (an owned byte
    vec, freed when the function returns)."""
    v = builder.use
    none = k.ret(k.call("opt_f64_none", builder.tuple()))

    def char(i):
        return _char(builder, k, v("s"), i)

    def is_digit(c):
        return k.and_(k.ge(c, builder.number(ord("0"))), k.le(c, builder.number(ord("9"))))

    def digits(label):
        """Statements: one or more digits from `i` (none when there is none)."""
        return [
            builder.let(label + "_from", v("i")),
            k.loop(
                label,
                k.if_(k.ge(v("i"), v("len")), k.brk(label)),
                k.if_(k.not_(is_digit(char(v("i")))), k.brk(label)),
                builder.module_builder.set(v("i"), k.add(v("i"), builder.number(1))),
            ),
            k.if_(k.eq(v("i"), v(label + "_from")), none),
        ]

    def at_is(*cs):
        cond = k.eq(char(v("i")), builder.number(ord(cs[0])))
        for c in cs[1:]:
            cond = k.or_(cond, k.eq(char(v("i")), builder.number(ord(c))))
        return k.and_(k.lt(v("i"), v("len")), cond)

    k.dep(
        x,
        "f64_parse",
        ["s"],
        ["str_t"],
        "opt_f64_t",
        builder.let("len", builder.field(v("s"), "len")),
        builder.let("i", k.num(0, "t_usize")),
        k.if_(at_is("-"), builder.module_builder.set(v("i"), k.add(v("i"), builder.number(1)))),
        *digits("int"),
        k.if_(at_is("."), builder.module_builder.set(v("i"), k.add(v("i"), builder.number(1))), *digits("frac")),
        k.if_(
            at_is("e", "E"),
            builder.module_builder.set(v("i"), k.add(v("i"), builder.number(1))),
            k.if_(at_is("+", "-"), builder.module_builder.set(v("i"), k.add(v("i"), builder.number(1)))),
            *digits("exp"),
        ),
        k.if_(k.ne(v("i"), v("len")), none),
        builder.let("z", k.call("bytes_new", builder.tuple())),
        k.for_("ci", k.num(0, "t_usize"), v("len"), "copy", k.m(v("z"), "push", k.m(v("s"), "at", v("ci")))),
        _push_to(builder, k, "z", 0),
        builder.let(
            "r",
            k.lib(
                "libc",
                "strtod",
                builder.field(builder.call(builder.field(v("z"), "slice"), builder.tuple()), "data"),
                k.null(),
            ),
        ),
        k.if_(k.or_(k.gt(v("r"), k.num(F64_MAX, "t_f64")), k.lt(v("r"), k.num(-F64_MAX, "t_f64"))), none),
        k.ret(k.call("opt_f64_some", v("r"))),
    )


F64_MAX = 1.7976931348623157e308


def _push_to(builder, k, vec, byte):
    """Appends the byte `byte` (a Python int) to the byte vec bound as `vec`."""
    return k.m(builder.use(vec), "push", k.num(byte, "t_u8"))
