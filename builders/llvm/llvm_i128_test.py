"""llvm-i128-test.atz: an app (built for Linux and WASI, a file per triple) checking llvm's `i128` at run time (every
operand derives from `zero`, a 0 the optimizer cannot see: the address `getenv` returns for an unset variable, as the
address-width integer, so nothing folds away and the 128-bit
division and float conversions link against their runtime routines, `__divti3`, `__modti3`, `__floattidf`,
`__fixdfti`): multiplication across the 64-bit boundary and with a negative operand, signed division and remainder
of negative operands (truncating toward zero), shifts (`<<`, arithmetic `>>` of the sign bit, logical `>>>`),
signed comparisons, `num_cast` from and to `i64` at its edges (sign extension, wrapping) and from and to `f64`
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
        top.append(builder.let("t_" + name, builder.field(builder.use("llvm"), name)))
    top.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    top.append(builder.let("values", builder.import_local("values", "values.atz")))
    top.append(builder.let("s_unset", builder.call_method(builder.use("ll"), "cstr", builder.string(UNSET))))

    mb = builder.module_builder

    def lo(name):
        return builder.lower(builder.use(name))

    def lof(base, name):
        return builder.lower(builder.field(builder.use(base), name))

    def conv(fn, value, to):
        return builder.call(lof("llvm", fn), builder.record(builder.entry("value", value), builder.entry("to", to)))

    def cast(value, ty_):
        return conv("num_cast", value, lo(ty_))

    zero = builder.use("zero")
    one = builder.use("one")

    def pw(k):
        """2^k (an i128)."""
        return mb.operator_shl(one, builder.number(k))

    def neg(v):
        return mb.operator_sub(zero, v)

    def add(*vs):
        out = vs[0]
        for v in vs[1:]:
            out = mb.operator_add(out, v)
        return out

    def hash_of(v):
        return builder.call(lof("values", "hash"), v)

    check = fails_check(builder)
    eq = builder.equal
    body = builder.sequence(
        builder.let("fails", mb.as_(builder.number(0), lo("t_i32"))),
        builder.let(
            "zero", cast(conv("ptr_to_int", builder.call(lof("c", "getenv"), lo("s_unset")), lo("t_isize")), "t_i128")
        ),
        builder.let("one", add(zero, builder.number(1))),
        # multiplication: (2^40 + 1)^2 = 2^80 + 2^41 + 1; -3 * 2^70 = -(2^71 + 2^70)
        builder.let("sq", mb.operator_mul(add(pw(40), builder.number(1)), add(pw(40), builder.number(1)))),
        check(eq(mb.operator_shr(builder.use("sq"), builder.number(80)), one)),
        check(eq(mb.operator_sub(builder.use("sq"), pw(80)), add(pw(41), builder.number(1)))),
        check(eq(mb.operator_mul(neg(builder.number(3)), pw(70)), neg(add(pw(71), pw(70))))),
        # division and remainder truncate toward zero: -(5 * 2^64 + 3) by 2^64; 7 * 2^100 + 1 by -7
        builder.let("a", neg(add(mb.operator_mul(add(zero, builder.number(5)), pw(64)), builder.number(3)))),
        check(eq(mb.operator_div(builder.use("a"), pw(64)), neg(builder.number(5)))),
        check(eq(mb.operator_mod(builder.use("a"), pw(64)), neg(builder.number(3)))),
        builder.let("b", add(mb.operator_mul(add(zero, builder.number(7)), pw(100)), builder.number(1))),
        check(eq(mb.operator_div(builder.use("b"), neg(builder.number(7))), neg(pw(100)))),
        check(eq(mb.operator_mod(builder.use("b"), neg(builder.number(7))), one)),
        check(eq(mb.operator_div(neg(builder.use("b")), neg(builder.number(7))), pw(100))),
        check(eq(mb.operator_mod(neg(builder.use("b")), neg(builder.number(7))), neg(builder.number(1)))),
        # shifts: across the 64-bit boundary, the sign bit arithmetic and logical
        check(eq(mb.operator_shl(add(pw(10), builder.number(1)), builder.number(60)), add(pw(70), pw(60)))),
        check(eq(mb.operator_shr(pw(127), builder.number(127)), neg(builder.number(1)))),
        check(eq(mb.operator_ushr(pw(127), builder.number(127)), one)),
        check(eq(mb.operator_shr(pw(100), builder.number(36)), pw(64))),
        # signed comparisons
        check(mb.operator_gt(pw(100), pw(99))),
        check(mb.operator_lt(neg(pw(100)), pw(64))),
        check(mb.operator_lt(pw(127), zero)),
        check(mb.operator_ge(pw(64), pw(64))),
        check(mb.operator_ne(pw(64), pw(65))),
        check(mb.operator_le(neg(pw(64)), neg(add(pw(63), pw(62))))),
        # num_cast from and to i64: its minimum and maximum extend by sign; wider values wrap
        builder.let("i64_min", mb.operator_shl(mb.as_(builder.number(1), lo("t_i64")), builder.number(63))),
        check(eq(cast(builder.use("i64_min"), "t_i128"), neg(pw(63)))),
        check(
            eq(cast(mb.operator_bit_not(builder.use("i64_min")), "t_i128"), mb.operator_sub(pw(63), builder.number(1)))
        ),
        check(eq(cast(add(pw(64), builder.number(5)), "t_i64"), builder.number(5))),
        check(eq(cast(neg(add(pw(64), builder.number(1))), "t_i64"), builder.number(-1))),
        check(eq(cast(pw(63), "t_i64"), builder.use("i64_min"))),
        # num_cast from and to f64: exact powers of two both ways, the minimum, truncation toward zero
        builder.let("f100", cast(pw(100), "t_f64")),
        check(eq(builder.use("f100"), builder.number(2.0**100))),
        check(eq(cast(builder.use("f100"), "t_i128"), pw(100))),
        check(eq(cast(neg(pw(126)), "t_f64"), builder.number(-(2.0**126)))),
        check(eq(cast(cast(pw(127), "t_f64"), "t_i128"), pw(127))),
        check(eq(cast(mb.operator_sub(cast(zero, "t_f64"), builder.number(2.5)), "t_i128"), neg(builder.number(2)))),
        # hash: equal low 64 bits, different above bit 63; one value twice
        check(mb.operator_ne(hash_of(add(pw(64), builder.number(5))), hash_of(add(pw(65), builder.number(5))))),
        check(mb.operator_ne(hash_of(pw(100)), hash_of(pw(101)))),
        check(eq(hash_of(add(pw(64), builder.number(5))), hash_of(add(pw(64), builder.number(5))))),
        builder.return_(builder.use("fails")),
    )
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
