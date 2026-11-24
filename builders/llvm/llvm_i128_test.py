"""llvm_i128_test.atz: an app (built for Linux and WASI, a file per triple) checking llvm's `i128` at run time (every
operand derives from `zero`, a 0 the optimizer cannot see: the address `getenv` returns for an unset variable, as the
address-width integer, so nothing folds away and the 128-bit
division and float conversions link against their runtime routines, `__divti3`, `__modti3`, `__floattidf`,
`__fixdfti`): multiplication across the 64-bit boundary and with a negative operand, signed division and remainder
of negative operands (truncating toward zero), shifts (`<<`, arithmetic `>>` of the sign bit, logical `>>>`),
signed comparisons, `numeric_cast` from and to `i64` at its edges (sign extension, wrapping) and from and to `f64`
(2^100, -2^126, the minimum, truncation of -2.5), and `values.hash` of two values whose low 64 bits are equal (they
differ above bit 63, so their hashes do) and of one value twice. The exit status is the number of failed checks.
"""

from .app import fails_check, llvm_setup
from ..root_mode import APP, root_mode_finish

UNSET = "ALLIG_I128_TEST_UNSET"


def module(builder):
    top = []
    llvm_setup(builder, top)
    for name in ["i64", "i128", "f64", "isize"]:
        top.append(builder.let("type_" + name, builder.field(builder.use("llvm"), name)))
    top.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    top.append(builder.let("values", builder.import_local("values", "values.atz")))
    top.append(
        builder.let("string_unset", builder.call_method(builder.use("llvm_module"), "c_string", builder.string(UNSET)))
    )

    module_builder = builder.module_builder

    def lower_use(name):
        return builder.lower(builder.use(name))

    def lower_field(base, name):
        return builder.lower(builder.field(builder.use(base), name))

    def convert(function_name, value, to):
        return builder.call(
            lower_field("llvm", function_name), builder.record(builder.entry("value", value), builder.entry("to", to))
        )

    def cast(value, type_name):
        return convert("numeric_cast", value, lower_use(type_name))

    zero = builder.use("zero")
    one = builder.use("one")

    def power_of_two(exponent):
        """2^k (an i128)."""
        return module_builder.operator_shl(one, builder.number(exponent))

    def neg(value):
        return module_builder.operator_sub(zero, value)

    def add(*values):
        total = values[0]
        for value in values[1:]:
            total = module_builder.operator_add(total, value)
        return total

    def hash_of(value):
        return builder.call(lower_field("values", "hash"), value)

    check = fails_check(builder)
    equal = builder.equal
    body = builder.sequence(
        builder.let("fails", module_builder.as_(builder.number(0), lower_use("type_i32"))),
        builder.let(
            "zero",
            cast(
                convert(
                    "pointer_to_integer",
                    builder.call(lower_field("libc", "getenv"), lower_use("string_unset")),
                    lower_use("type_isize"),
                ),
                "type_i128",
            ),
        ),
        builder.let("one", add(zero, builder.number(1))),
        # multiplication: (2^40 + 1)^2 = 2^80 + 2^41 + 1; -3 * 2^70 = -(2^71 + 2^70)
        builder.let(
            "square",
            module_builder.operator_mul(
                add(power_of_two(40), builder.number(1)), add(power_of_two(40), builder.number(1))
            ),
        ),
        check(equal(module_builder.operator_shr(builder.use("square"), builder.number(80)), one)),
        check(
            equal(
                module_builder.operator_sub(builder.use("square"), power_of_two(80)),
                add(power_of_two(41), builder.number(1)),
            )
        ),
        check(
            equal(
                module_builder.operator_mul(neg(builder.number(3)), power_of_two(70)),
                neg(add(power_of_two(71), power_of_two(70))),
            )
        ),
        # division and remainder truncate toward zero: -(5 * 2^64 + 3) by 2^64; 7 * 2^100 + 1 by -7
        builder.let(
            "negative_dividend",
            neg(add(module_builder.operator_mul(add(zero, builder.number(5)), power_of_two(64)), builder.number(3))),
        ),
        check(
            equal(
                module_builder.operator_div(builder.use("negative_dividend"), power_of_two(64)), neg(builder.number(5))
            )
        ),
        check(
            equal(
                module_builder.operator_mod(builder.use("negative_dividend"), power_of_two(64)), neg(builder.number(3))
            )
        ),
        builder.let(
            "positive_dividend",
            add(module_builder.operator_mul(add(zero, builder.number(7)), power_of_two(100)), builder.number(1)),
        ),
        check(
            equal(
                module_builder.operator_div(builder.use("positive_dividend"), neg(builder.number(7))),
                neg(power_of_two(100)),
            )
        ),
        check(equal(module_builder.operator_mod(builder.use("positive_dividend"), neg(builder.number(7))), one)),
        check(
            equal(
                module_builder.operator_div(neg(builder.use("positive_dividend")), neg(builder.number(7))),
                power_of_two(100),
            )
        ),
        check(
            equal(
                module_builder.operator_mod(neg(builder.use("positive_dividend")), neg(builder.number(7))),
                neg(builder.number(1)),
            )
        ),
        # shifts: across the 64-bit boundary, the sign bit arithmetic and logical
        check(
            equal(
                module_builder.operator_shl(add(power_of_two(10), builder.number(1)), builder.number(60)),
                add(power_of_two(70), power_of_two(60)),
            )
        ),
        check(equal(module_builder.operator_shr(power_of_two(127), builder.number(127)), neg(builder.number(1)))),
        check(equal(module_builder.operator_ushr(power_of_two(127), builder.number(127)), one)),
        check(equal(module_builder.operator_shr(power_of_two(100), builder.number(36)), power_of_two(64))),
        # signed comparisons
        check(module_builder.operator_gt(power_of_two(100), power_of_two(99))),
        check(module_builder.operator_lt(neg(power_of_two(100)), power_of_two(64))),
        check(module_builder.operator_lt(power_of_two(127), zero)),
        check(module_builder.operator_ge(power_of_two(64), power_of_two(64))),
        check(module_builder.operator_ne(power_of_two(64), power_of_two(65))),
        check(module_builder.operator_le(neg(power_of_two(64)), neg(add(power_of_two(63), power_of_two(62))))),
        # numeric_cast from and to i64: its minimum and maximum extend by sign; wider values wrap
        builder.let(
            "i64_min",
            module_builder.operator_shl(
                module_builder.as_(builder.number(1), lower_use("type_i64")), builder.number(63)
            ),
        ),
        check(equal(cast(builder.use("i64_min"), "type_i128"), neg(power_of_two(63)))),
        check(
            equal(
                cast(module_builder.operator_bit_not(builder.use("i64_min")), "type_i128"),
                module_builder.operator_sub(power_of_two(63), builder.number(1)),
            )
        ),
        check(equal(cast(add(power_of_two(64), builder.number(5)), "type_i64"), builder.number(5))),
        check(equal(cast(neg(add(power_of_two(64), builder.number(1))), "type_i64"), builder.number(-1))),
        check(equal(cast(power_of_two(63), "type_i64"), builder.use("i64_min"))),
        # numeric_cast from and to f64: exact powers of two both ways, the minimum, truncation toward zero
        builder.let("two_to_100_f64", cast(power_of_two(100), "type_f64")),
        check(equal(builder.use("two_to_100_f64"), builder.number(2.0**100))),
        check(equal(cast(builder.use("two_to_100_f64"), "type_i128"), power_of_two(100))),
        check(equal(cast(neg(power_of_two(126)), "type_f64"), builder.number(-(2.0**126)))),
        check(equal(cast(cast(power_of_two(127), "type_f64"), "type_i128"), power_of_two(127))),
        check(
            equal(
                cast(module_builder.operator_sub(cast(zero, "type_f64"), builder.number(2.5)), "type_i128"),
                neg(builder.number(2)),
            )
        ),
        # hash: equal low 64 bits, different above bit 63; one value twice
        check(
            module_builder.operator_ne(
                hash_of(add(power_of_two(64), builder.number(5))), hash_of(add(power_of_two(65), builder.number(5)))
            )
        ),
        check(module_builder.operator_ne(hash_of(power_of_two(100)), hash_of(power_of_two(101)))),
        check(
            equal(hash_of(add(power_of_two(64), builder.number(5))), hash_of(add(power_of_two(64), builder.number(5))))
        ),
        builder.return_(builder.use("fails")),
    )
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
