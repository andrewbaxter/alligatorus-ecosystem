"""text-llvm.atz: number text for the llvm target (every configuration: native, wasm32 WASI, wasm32 browser).

`int_text(out, value)` appends the decimal text of the i32 `value` to the byte buffer `out` (a `bytes_mut`:
vec-llvm.atz's `vec(u8)` borrowed mutably) and yields it as a `str` (slice-llvm.atz's `slice(u8)` over the bytes
appended; it points into the buffer, so it is read before the buffer grows again). `int_parse(text)` reads an i32 from
the text `text` (an optional `-` and one or more digits, nothing else) as an `option(i32)`: `none` for any other text or
a value past the i32 range.

`f64_text(out, value)` appends the shortest text that reads back as the f64 `value`, laid out as ECMAScript's
`Number.prototype.toString` lays numbers out, as a `str` the same way; a NaN or an infinity has no text (a trap), a
zero is `0`. C has no shortest round-trip formatter (printf's `%g` takes a precision; the ECMAScript layout needs
the shortest digits), so the digits are the module's own, the same on every platform: text_digits.py's: Steele & White's
free-format generation as Burger & Dybvig state it, over big integers of u32 limbs in zeroed globals (`LIMBS` limbs
after a count). `f64_parse(text)` reads an f64 from a JSON number's text (`-?digits(.digits)?([eE][+-]?digits)?`) as an
`option(f64)`: the grammar checked here, the value libc's `strtod`'s (libc-core.atz's: correctly rounded) over a
NUL-terminated copy; `none` for any other text, and for a magnitude past the f64 range (a JSON number cannot be an
infinity).

The `str`, buffer and option types are exported (`string_type`, `string_of`, `bytes_type`, `bytes_mut`, `bytes_new`,
`option_i32_type`, `option_i32_some`, `option_i32_none`, `option_f64_type`, `option_f64_some`, `option_f64_none`); a
library's own `slice(u8)`, `vec(u8)` and options are equal to them (they compare by element type). Every function is a
dependency a module gets on first use.
"""

from ..source_builder import entry
from ..llvm.kit import Kit
from . import text_digits
from .text_digits import LIMBS

FILE = "text-llvm.atz"
TYPE_EXPORTS = [
    "string_type",
    "string_of",
    "bytes_type",
    "bytes_mut",
    "bytes_new",
    "option_i32_type",
    "option_i32_some",
    "option_i32_none",
    "option_f64_type",
    "option_f64_some",
    "option_f64_none",
]
EXPORTS = ["int_text", "int_parse", "f64_text", "f64_parse"]


def _out_length(builder, kit):
    """The length of the `out` buffer, in a formatter's body: a usize value (the buffer's `len` is a read-only
    place)."""
    return builder.module_builder.as_(builder.field(builder.use("out"), "len"), kit.lower_use("type_usize"))


def _out_byte(builder, kit, i):
    """The byte place `i` of the `out` buffer (the vec's bounds-checked element use)."""
    return builder.call(builder.field(builder.use("out"), "at"), i)


def _push(builder, kit, character):
    """Appends `character` (a character, or an integer expression of the byte's value) to the `out` buffer."""
    if isinstance(character, str):
        character = kit.number(ord(character), "type_i32")
    return kit.call_method(builder.use("out"), "push", kit.wrap(character, "type_u8"))


def _appended(builder, kit, start):
    """The `str` over the bytes of the `out` buffer from `start` (a usize expression) to its end."""
    return builder.call(
        builder.field(builder.call(builder.field(builder.use("out"), "slice"), builder.tuple()), "sub"),
        builder.tuple(start, _out_length(builder, kit)),
    )


def _character(builder, kit, text, i):
    """Byte `i` (a usize) of the `str` `text`, as an i32 (a character code)."""
    return builder.module_builder.as_(kit.call_method(text, "at", i), kit.lower_use("type_i32"))


def module(builder):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    top.append(builder.let("libc", builder.import_local("libc", "libc-core.atz")))
    top.append(builder.let("slice", builder.import_local("slice", "slice-llvm.atz")))
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    top.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    top.append(
        builder.let("string_types", builder.call(builder.field(builder.use("slice"), "type"), builder.use("type_u8")))
    )
    top.append(builder.let("string_type", builder.field(builder.use("string_types"), "type")))
    top.append(builder.let("string_of", builder.field(builder.use("string_types"), "of")))
    top.append(
        builder.let("bytes_types", builder.call(builder.field(builder.use("vec"), "type"), builder.use("type_u8")))
    )
    for suffix, field in [("type", "type"), ("mut", "mut"), ("new", "new")]:
        top.append(builder.let("bytes_" + suffix, builder.field(builder.use("bytes_types"), field)))
    top.append(
        builder.let(
            "option_i32_types", builder.call(builder.field(builder.use("option"), "type"), builder.use("type_i32"))
        )
    )
    for suffix, field in [("type", "type"), ("some", "some"), ("none", "none")]:
        top.append(builder.let("option_i32_" + suffix, builder.field(builder.use("option_i32_types"), field)))
    top.append(
        builder.let(
            "option_f64_types", builder.call(builder.field(builder.use("option"), "type"), builder.use("type_f64"))
        )
    )
    for suffix, field in [("type", "type"), ("some", "some"), ("none", "none")]:
        top.append(builder.let("option_f64_" + suffix, builder.field(builder.use("option_f64_types"), field)))
    top.append(builder.let("type_pointer_u32", kit.pointer_type("type_u32")))
    top.append(builder.let("type_pointer_i32", kit.pointer_type("type_i32")))
    top.append(builder.let("type_pointer_i64", kit.pointer_type("type_i64")))
    top.append(builder.let("type_pointer_f64", kit.pointer_type("type_f64")))
    top.append(
        builder.let(
            "type_big_integer",
            builder.call(
                kit.llvm("array"),
                builder.record(entry("element", builder.use("type_u32")), entry("count", builder.number(1 + LIMBS))),
            ),
        )
    )
    top.append(
        builder.let(
            "type_digits",
            builder.call(
                kit.llvm("array"),
                builder.record(entry("element", builder.use("type_u8")), entry("count", builder.number(DIGITS))),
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
    kit.dependency(
        top,
        "int_text",
        ["out", "value"],
        ["bytes_mut", "type_i32"],
        "string_type",
        builder.let("start", _out_length(builder, kit)),
        builder.let(
            "magnitude",
            kit.wrap(
                kit.if_else(kit.less(use("value"), builder.number(0)), kit.negate(use("value")), use("value")),
                "type_u32",
            ),
        ),
        kit.loop(
            "digits",
            _push(builder, kit, kit.add(kit.remainder(use("magnitude"), builder.number(10)), builder.number(ord("0")))),
            builder.module_builder.set(use("magnitude"), kit.divide(use("magnitude"), builder.number(10))),
            kit.if_(kit.equal(use("magnitude"), builder.number(0)), kit.break_("digits")),
        ),
        kit.if_(kit.less(use("value"), builder.number(0)), _push(builder, kit, "-")),
        builder.let("i", use("start")),
        builder.let("j", kit.subtract(_out_length(builder, kit), builder.number(1))),
        kit.loop(
            "reverse",
            kit.if_(kit.greater_equal(use("i"), use("j")), kit.break_("reverse")),
            builder.let("swapped", _out_byte(builder, kit, use("i"))),
            kit.set(_out_byte(builder, kit, use("i")), _out_byte(builder, kit, use("j"))),
            kit.set(_out_byte(builder, kit, use("j")), use("swapped")),
            builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1))),
            builder.module_builder.set(use("j"), kit.subtract(use("j"), builder.number(1))),
        ),
        kit.return_(_appended(builder, kit, use("start"))),
    )


def _int_parse(builder, kit, top):
    """The digits accumulate negatively (the i32 range has one more negative value than positive)."""
    use = builder.use
    none = kit.return_(kit.call("option_i32_none", builder.tuple()))
    kit.dependency(
        top,
        "int_parse",
        ["text"],
        ["string_type"],
        "option_i32_type",
        builder.let("length", builder.field(use("text"), "len")),
        builder.let("value", kit.number(0, "type_i32")),
        builder.let("i", kit.number(0, "type_usize")),
        builder.let("negative", kit.number(0, "type_i32")),
        kit.if_(
            kit.and_(
                kit.greater(use("length"), builder.number(0)),
                kit.equal(_character(builder, kit, use("text"), builder.number(0)), builder.number(ord("-"))),
            ),
            builder.module_builder.set(use("negative"), builder.number(1)),
            builder.module_builder.set(use("i"), builder.number(1)),
        ),
        kit.if_(kit.greater_equal(use("i"), use("length")), none),
        kit.loop(
            "digits",
            kit.if_(kit.greater_equal(use("i"), use("length")), kit.break_("digits")),
            builder.let("character", _character(builder, kit, use("text"), use("i"))),
            kit.if_(
                kit.or_(
                    kit.less(use("character"), builder.number(ord("0"))),
                    kit.greater(use("character"), builder.number(ord("9"))),
                ),
                none,
            ),
            builder.let("digit", kit.subtract(use("character"), builder.number(ord("0")))),
            kit.if_(
                kit.or_(
                    kit.less(use("value"), builder.number(-214748364)),
                    kit.and_(
                        kit.equal(use("value"), builder.number(-214748364)),
                        kit.greater(use("digit"), builder.number(8)),
                    ),
                ),
                none,
            ),
            builder.module_builder.set(
                use("value"), kit.subtract(kit.multiply(use("value"), builder.number(10)), use("digit"))
            ),
            builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1))),
        ),
        kit.if_(
            kit.and_(
                kit.equal(use("negative"), builder.number(0)), kit.equal(use("value"), builder.number(-2147483648))
            ),
            none,
        ),
        kit.return_(
            kit.call(
                "option_i32_some",
                kit.if_else(kit.not_equal(use("negative"), builder.number(0)), use("value"), kit.negate(use("value"))),
            )
        ),
    )


class TextLlvm:
    """text_digits's text kit over the llvm kit `kit`: the big integers are `ptr(u32)` to zeroed globals, the digit
    buffer, the decimal point's position and the double's bits globals of their own; `ceil` is libm's."""

    STORAGE = {"big_integer": "type_big_integer", "digits": "type_digits", "f64": "type_f64", "i32": "type_i32"}
    big_integer_type = "type_pointer_u32"
    bool_type = "type_i1"

    def __init__(self, builder, kit):
        self.builder = builder
        self.kit = kit

    def i32(self, number):
        return self.kit.number(number, "type_i32")

    def i64(self, number):
        return self.kit.number(number, "type_i64")

    def u32(self, number):
        return self.kit.number(number, "type_u32")

    def f64(self, number):
        return self.kit.number(number, "type_f64")

    def wrap(self, type_name, value):
        return self.kit.wrap(value, type_name)

    def dependency(self, out, name, parameters, parameter_types, result, *statements):
        self.kit.dependency(out, name, parameters, parameter_types, result, *statements)

    def if_else(self, condition, then, else_):
        return self.kit.if_else(condition, then, else_)

    def trap(self):
        return self.builder.call(self.kit.lower_field("llvm", "trap"), self.builder.tuple())

    def ceil(self, value):
        return self.kit.library_call("libc", "ceil", value)

    def storage(self, out, name, kind):
        self.kit.global_zeroed(out, name, self.STORAGE[kind])

    def block(self, name):
        return self.kit.cast(self.kit.global_pointer(name), "type_pointer_u32")

    def count_place(self, big_integer):
        return self.kit.at(big_integer, 0)

    def limb(self, big_integer, i):
        if isinstance(i, int):
            i = self.builder.number(i)
        return self.kit.at(big_integer, self.kit.add(i, self.builder.number(1)))

    def digit_at(self, i):
        return self.kit.at(self.kit.cast(self.kit.global_pointer("float_digits"), "type_pointer_u8"), i)

    def decimal_point(self):
        return self.kit.at(self.kit.global_pointer("decimal_point"), 0)

    def bits_f64(self):
        return self.kit.at(self.kit.global_pointer("float_bits"), 0)

    def bits_i64(self):
        return self.kit.at(self.kit.cast(self.kit.global_pointer("float_bits"), "type_pointer_i64"), 0)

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
    none = kit.return_(kit.call("option_f64_none", builder.tuple()))

    def character_at(i):
        return _character(builder, kit, use("text"), i)

    def is_digit(character):
        return kit.and_(
            kit.greater_equal(character, builder.number(ord("0"))), kit.less_equal(character, builder.number(ord("9")))
        )

    def digits(label):
        """Statements: one or more digits from `i` (none when there is none)."""
        return [
            builder.let(label + "_from", use("i")),
            kit.loop(
                label,
                kit.if_(kit.greater_equal(use("i"), use("length")), kit.break_(label)),
                kit.if_(kit.not_(is_digit(character_at(use("i")))), kit.break_(label)),
                builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1))),
            ),
            kit.if_(kit.equal(use("i"), use(label + "_from")), none),
        ]

    def at_is(*characters):
        condition = kit.equal(character_at(use("i")), builder.number(ord(characters[0])))
        for character in characters[1:]:
            condition = kit.or_(condition, kit.equal(character_at(use("i")), builder.number(ord(character))))
        return kit.and_(kit.less(use("i"), use("length")), condition)

    kit.dependency(
        top,
        "f64_parse",
        ["text"],
        ["string_type"],
        "option_f64_type",
        builder.let("length", builder.field(use("text"), "len")),
        builder.let("i", kit.number(0, "type_usize")),
        kit.if_(at_is("-"), builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1)))),
        *digits("int"),
        kit.if_(
            at_is("."), builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1))), *digits("fraction")
        ),
        kit.if_(
            at_is("e", "E"),
            builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1))),
            kit.if_(at_is("+", "-"), builder.module_builder.set(use("i"), kit.add(use("i"), builder.number(1)))),
            *digits("exponent"),
        ),
        kit.if_(kit.not_equal(use("i"), use("length")), none),
        builder.let("terminated", kit.call("bytes_new", builder.tuple())),
        kit.for_(
            "copy_index",
            kit.number(0, "type_usize"),
            use("length"),
            "copy",
            kit.call_method(use("terminated"), "push", kit.call_method(use("text"), "at", use("copy_index"))),
        ),
        _push_to(builder, kit, "terminated", 0),
        builder.let(
            "result",
            kit.library_call(
                "libc",
                "strtod",
                builder.field(builder.call(builder.field(use("terminated"), "slice"), builder.tuple()), "data"),
                kit.null(),
            ),
        ),
        kit.if_(
            kit.or_(
                kit.greater(use("result"), kit.number(F64_MAX, "type_f64")),
                kit.less(use("result"), kit.number(-F64_MAX, "type_f64")),
            ),
            none,
        ),
        kit.return_(kit.call("option_f64_some", use("result"))),
    )


F64_MAX = 1.7976931348623157e308


def _push_to(builder, kit, vec_name, byte):
    """Appends the byte `byte` (a Python int) to the byte vec bound as `vec_name`."""
    return kit.call_method(builder.use(vec_name), "push", kit.number(byte, "type_u8"))
