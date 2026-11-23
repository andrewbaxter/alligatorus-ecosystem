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


def _out_length(builder, kit):
    """The length of the `out` buffer, in a formatter's body: a usize value (the buffer's `len` is a read-only
    place)."""
    return builder.module_builder.as_(builder.field(builder.use("out"), "len"), kit.lo("t_usize"))


def _out_byte(builder, kit, i):
    """The byte place `i` of the `out` buffer (the vec's bounds-checked element use)."""
    return builder.call(builder.field(builder.use("out"), "at"), i)


def _push(builder, kit, character):
    """Appends `c` (a character, or an integer expression of the byte's value) to the `out` buffer."""
    if isinstance(character, str):
        character = kit.num(ord(character), "t_i32")
    return kit.m(builder.use("out"), "push", kit.wrap(character, "t_u8"))


def _appended(builder, kit, start):
    """The `str` over the bytes of the `out` buffer from `start` (a usize expression) to its end."""
    return builder.call(
        builder.field(builder.call(builder.field(builder.use("out"), "slice"), builder.tuple()), "sub"),
        builder.tuple(start, _out_length(builder, kit)),
    )


def _character(builder, kit, text, i):
    """Byte `i` (a usize) of the `str` `s`, as an i32 (a character code)."""
    return builder.module_builder.as_(kit.m(text, "at", i), kit.lo("t_i32"))


def module(builder):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    top.append(builder.let("slice", builder.import_local("slice", "slice-llvm.atz")))
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    top.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    top.append(builder.let("str_r", builder.call(builder.field(builder.use("slice"), "type"), builder.use("t_u8"))))
    top.append(builder.let("str_t", builder.field(builder.use("str_r"), "type")))
    top.append(builder.let("str_of", builder.field(builder.use("str_r"), "of")))
    top.append(builder.let("bytes_r", builder.call(builder.field(builder.use("vec"), "type"), builder.use("t_u8"))))
    for suffix, field in [("t", "type"), ("mut", "mut"), ("new", "new")]:
        top.append(builder.let("bytes_" + suffix, builder.field(builder.use("bytes_r"), field)))
    top.append(builder.let("opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("t_i32"))))
    for suffix, field in [("t", "type"), ("some", "some"), ("none", "none")]:
        top.append(builder.let("opt_i32_" + suffix, builder.field(builder.use("opt_r"), field)))
    top.append(
        builder.let("opt_f64_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("t_f64")))
    )
    for suffix, field in [("t", "type"), ("some", "some"), ("none", "none")]:
        top.append(builder.let("opt_f64_" + suffix, builder.field(builder.use("opt_f64_r"), field)))
    top.append(builder.let("t_pu32", kit.ptr_t("t_u32")))
    top.append(builder.let("t_pi32", kit.ptr_t("t_i32")))
    top.append(builder.let("t_pi64", kit.ptr_t("t_i64")))
    top.append(builder.let("t_pf64", kit.ptr_t("t_f64")))
    top.append(
        builder.let(
            "t_bg",
            builder.call(
                kit.llvm("array"),
                builder.record(entry("elem", builder.use("t_u32")), entry("count", builder.number(1 + LIMBS))),
            ),
        )
    )
    top.append(
        builder.let(
            "t_digits",
            builder.call(
                kit.llvm("array"),
                builder.record(entry("elem", builder.use("t_u8")), entry("count", builder.number(DIGITS))),
            ),
        )
    )
    _int_text(builder, kit, top)
    _int_parse(builder, kit, top)
    text_kit = TextLlvm(builder, kit)
    text_digits.big_integers(text_kit, top)
    text_digits.f64_text(text_kit, top)
    _f64_parse(builder, kit, top)
    return top + [builder.return_(builder.record(*[entry(name, builder.use(name)) for name in TYPE_EXPORTS + EXPORTS]))]


# The digit buffer: a double's shortest digits are at most 17 (the generation traps past 30).
DIGITS = 32


def _int_text(builder, kit, top):
    """The digits come out lowest first and are reversed in place; the magnitude as u32 covers the most negative
    i32."""
    use = builder.use
    kit.dep(
        top,
        "int_text",
        ["out", "n"],
        ["bytes_mut", "t_i32"],
        "str_t",
        builder.let("start", _out_length(builder, kit)),
        builder.let(
            "m", kit.wrap(kit.if_else(kit.lt(use("n"), builder.number(0)), kit.neg(use("n")), use("n")), "t_u32")
        ),
        kit.loop(
            "digits",
            _push(builder, kit, kit.add(kit.rem(use("m"), builder.number(10)), builder.number(ord("0")))),
            builder.module_builder.set(use("m"), kit.div(use("m"), builder.number(10))),
            kit.if_(kit.eq(use("m"), builder.number(0)), kit.brk("digits")),
        ),
        kit.if_(kit.lt(use("n"), builder.number(0)), _push(builder, kit, "-")),
        builder.let("i", use("start")),
        builder.let("j", kit.sub(_out_length(builder, kit), builder.number(1))),
        kit.loop(
            "reverse",
            kit.if_(kit.ge(use("i"), use("j")), kit.brk("reverse")),
            builder.let("c", _out_byte(builder, kit, use("i"))),
            kit.set(_out_byte(builder, kit, use("i")), _out_byte(builder, kit, use("j"))),
            kit.set(_out_byte(builder, kit, use("j")), use("c")),
            builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1))),
            builder.module_builder.set(use("j"), kit.sub(use("j"), builder.number(1))),
        ),
        kit.ret(_appended(builder, kit, use("start"))),
    )


def _int_parse(builder, kit, top):
    """The digits accumulate negatively (the i32 range has one more negative value than positive)."""
    use = builder.use
    none = kit.ret(kit.call("opt_i32_none", builder.tuple()))
    kit.dep(
        top,
        "int_parse",
        ["s"],
        ["str_t"],
        "opt_i32_t",
        builder.let("len", builder.field(use("s"), "len")),
        builder.let("n", kit.num(0, "t_i32")),
        builder.let("i", kit.num(0, "t_usize")),
        builder.let("neg", kit.num(0, "t_i32")),
        kit.if_(
            kit.and_(
                kit.gt(use("len"), builder.number(0)),
                kit.eq(_character(builder, kit, use("s"), builder.number(0)), builder.number(ord("-"))),
            ),
            builder.module_builder.set(use("neg"), builder.number(1)),
            builder.module_builder.set(use("i"), builder.number(1)),
        ),
        kit.if_(kit.ge(use("i"), use("len")), none),
        kit.loop(
            "digits",
            kit.if_(kit.ge(use("i"), use("len")), kit.brk("digits")),
            builder.let("c", _character(builder, kit, use("s"), use("i"))),
            kit.if_(
                kit.or_(kit.lt(use("c"), builder.number(ord("0"))), kit.gt(use("c"), builder.number(ord("9")))), none
            ),
            builder.let("d", kit.sub(use("c"), builder.number(ord("0")))),
            kit.if_(
                kit.or_(
                    kit.lt(use("n"), builder.number(-214748364)),
                    kit.and_(kit.eq(use("n"), builder.number(-214748364)), kit.gt(use("d"), builder.number(8))),
                ),
                none,
            ),
            builder.module_builder.set(use("n"), kit.sub(kit.mul(use("n"), builder.number(10)), use("d"))),
            builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1))),
        ),
        kit.if_(kit.and_(kit.eq(use("neg"), builder.number(0)), kit.eq(use("n"), builder.number(-2147483648))), none),
        kit.ret(
            kit.call("opt_i32_some", kit.if_else(kit.ne(use("neg"), builder.number(0)), use("n"), kit.neg(use("n"))))
        ),
    )


class TextLlvm:
    """text_digits's text kit over the llvm kit `k`: the big integers are `ptr(u32)` to zeroed globals, the digit
    buffer, the decimal point's position and the double's bits globals of their own; `ceil` is libm's."""

    STORAGE = {"bg": "t_bg", "digits": "t_digits", "f64": "t_f64", "i32": "t_i32"}
    big_integer_type = "t_pu32"
    bool_type = "t_i1"

    def __init__(self, builder, kit):
        self.builder = builder
        self.kit = kit

    def i32(self, number):
        return self.kit.num(number, "t_i32")

    def i64(self, number):
        return self.kit.num(number, "t_i64")

    def u32(self, number):
        return self.kit.num(number, "t_u32")

    def f64(self, number):
        return self.kit.num(number, "t_f64")

    def wrap(self, type_name, value):
        return self.kit.wrap(value, type_name)

    def dependency(self, out, name, parameters, parameter_types, result, *statements):
        self.kit.dep(out, name, parameters, parameter_types, result, *statements)

    def if_else(self, condition, then, else_):
        return self.kit.if_else(condition, then, else_)

    def trap(self):
        return self.builder.call(self.kit.lof("llvm", "trap"), self.builder.tuple())

    def ceil(self, value):
        return self.kit.lib("libc", "ceil", value)

    def storage(self, out, name, kind):
        self.kit.global_(out, name, self.STORAGE[kind])

    def block(self, name):
        return self.kit.cast(self.kit.gptr(name), "t_pu32")

    def count_place(self, big_integer):
        return self.kit.at(big_integer, 0)

    def limb(self, big_integer, i):
        if isinstance(i, int):
            i = self.builder.number(i)
        return self.kit.at(big_integer, self.kit.add(i, self.builder.number(1)))

    def digit_at(self, i):
        return self.kit.at(self.kit.cast(self.kit.gptr("fdigits"), "t_pu8"), i)

    def decimal_point(self):
        return self.kit.at(self.kit.gptr("fk"), 0)

    def bits_f64(self):
        return self.kit.at(self.kit.gptr("fbits"), 0)

    def bits_i64(self):
        return self.kit.at(self.kit.cast(self.kit.gptr("fbits"), "t_pi64"), 0)

    def push(self, character):
        return _push(self.builder, self.kit, character)

    def out_length(self):
        return _out_length(self.builder, self.kit)

    def appended(self, start):
        return _appended(self.builder, self.kit, start)


def _f64_parse(builder, kit, top):
    """`f64_parse`: the JSON number grammar checked, then libc's `strtod` over a NUL-terminated copy (an owned byte
    vec, freed when the function returns)."""
    use = builder.use
    none = kit.ret(kit.call("opt_f64_none", builder.tuple()))

    def character_at(i):
        return _character(builder, kit, use("s"), i)

    def is_digit(character):
        return kit.and_(kit.ge(character, builder.number(ord("0"))), kit.le(character, builder.number(ord("9"))))

    def digits(label):
        """Statements: one or more digits from `i` (none when there is none)."""
        return [
            builder.let(label + "_from", use("i")),
            kit.loop(
                label,
                kit.if_(kit.ge(use("i"), use("len")), kit.brk(label)),
                kit.if_(kit.not_(is_digit(character_at(use("i")))), kit.brk(label)),
                builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1))),
            ),
            kit.if_(kit.eq(use("i"), use(label + "_from")), none),
        ]

    def at_is(*characters):
        condition = kit.eq(character_at(use("i")), builder.number(ord(characters[0])))
        for character in characters[1:]:
            condition = kit.or_(condition, kit.eq(character_at(use("i")), builder.number(ord(character))))
        return kit.and_(kit.lt(use("i"), use("len")), condition)

    kit.dep(
        top,
        "f64_parse",
        ["s"],
        ["str_t"],
        "opt_f64_t",
        builder.let("len", builder.field(use("s"), "len")),
        builder.let("i", kit.num(0, "t_usize")),
        kit.if_(at_is("-"), builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1)))),
        *digits("int"),
        kit.if_(
            at_is("."), builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1))), *digits("frac")
        ),
        kit.if_(
            at_is("e", "E"),
            builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1))),
            kit.if_(at_is("+", "-"), builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1)))),
            *digits("exp"),
        ),
        kit.if_(kit.ne(use("i"), use("len")), none),
        builder.let("z", kit.call("bytes_new", builder.tuple())),
        kit.for_(
            "ci", kit.num(0, "t_usize"), use("len"), "copy", kit.m(use("z"), "push", kit.m(use("s"), "at", use("ci")))
        ),
        _push_to(builder, kit, "z", 0),
        builder.let(
            "r",
            kit.lib(
                "libc",
                "strtod",
                builder.field(builder.call(builder.field(use("z"), "slice"), builder.tuple()), "data"),
                kit.null(),
            ),
        ),
        kit.if_(
            kit.or_(kit.gt(use("r"), kit.num(F64_MAX, "t_f64")), kit.lt(use("r"), kit.num(-F64_MAX, "t_f64"))), none
        ),
        kit.ret(kit.call("opt_f64_some", use("r"))),
    )


F64_MAX = 1.7976931348623157e308


def _push_to(builder, kit, vec_name, byte):
    """Appends the byte `byte` (a Python int) to the byte vec bound as `vec`."""
    return kit.m(builder.use(vec_name), "push", kit.num(byte, "t_u8"))
