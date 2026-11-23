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


def module(e):
    top = []
    llvm_setup(e, top)
    for name in ["i64", "i128", "f64", "isize"]:
        top.append(e.let("t_" + name, e.fld(e.v("llvm"), name)))
    top.append(
        e.let(
            "main_fn_t",
            e.call(e.fld(e.v("llvm"), "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32")))),
        )
    )
    top.append(e.let("values", e.import_local("values", "values.atz")))
    top.append(e.let("s_unset", e.call_m(e.v("ll"), "cstr", e.s(UNSET))))

    mb = e.mb

    def lo(name):
        return e.lower(e.v(name))

    def lof(base, name):
        return e.lower(e.fld(e.v(base), name))

    def conv(fn, value, to):
        return e.call(lof("llvm", fn), e.rec(e.p("value", value), e.p("to", to)))

    def cast(value, ty_):
        return conv("num_cast", value, lo(ty_))

    zero = e.v("zero")
    one = e.v("one")

    def pw(k):
        """2^k (an i128)."""
        return mb.operator_shl(one, e.n(k))

    def neg(v):
        return mb.operator_sub(zero, v)

    def add(*vs):
        out = vs[0]
        for v in vs[1:]:
            out = mb.operator_add(out, v)
        return out

    def hash_of(v):
        return e.call(lof("values", "hash"), v)

    check = fails_check(e)
    eq = e.eq
    body = e.seq(
        e.let("fails", mb.as_(e.n(0), lo("t_i32"))),
        e.let("zero", cast(conv("ptr_to_int", e.call(lof("c", "getenv"), lo("s_unset")), lo("t_isize")), "t_i128")),
        e.let("one", add(zero, e.n(1))),
        # multiplication: (2^40 + 1)^2 = 2^80 + 2^41 + 1; -3 * 2^70 = -(2^71 + 2^70)
        e.let("sq", mb.operator_mul(add(pw(40), e.n(1)), add(pw(40), e.n(1)))),
        check(eq(mb.operator_shr(e.v("sq"), e.n(80)), one)),
        check(eq(mb.operator_sub(e.v("sq"), pw(80)), add(pw(41), e.n(1)))),
        check(eq(mb.operator_mul(neg(e.n(3)), pw(70)), neg(add(pw(71), pw(70))))),
        # division and remainder truncate toward zero: -(5 * 2^64 + 3) by 2^64; 7 * 2^100 + 1 by -7
        e.let("a", neg(add(mb.operator_mul(add(zero, e.n(5)), pw(64)), e.n(3)))),
        check(eq(mb.operator_div(e.v("a"), pw(64)), neg(e.n(5)))),
        check(eq(mb.operator_mod(e.v("a"), pw(64)), neg(e.n(3)))),
        e.let("b", add(mb.operator_mul(add(zero, e.n(7)), pw(100)), e.n(1))),
        check(eq(mb.operator_div(e.v("b"), neg(e.n(7))), neg(pw(100)))),
        check(eq(mb.operator_mod(e.v("b"), neg(e.n(7))), one)),
        check(eq(mb.operator_div(neg(e.v("b")), neg(e.n(7))), pw(100))),
        check(eq(mb.operator_mod(neg(e.v("b")), neg(e.n(7))), neg(e.n(1)))),
        # shifts: across the 64-bit boundary, the sign bit arithmetic and logical
        check(eq(mb.operator_shl(add(pw(10), e.n(1)), e.n(60)), add(pw(70), pw(60)))),
        check(eq(mb.operator_shr(pw(127), e.n(127)), neg(e.n(1)))),
        check(eq(mb.operator_ushr(pw(127), e.n(127)), one)),
        check(eq(mb.operator_shr(pw(100), e.n(36)), pw(64))),
        # signed comparisons
        check(mb.operator_gt(pw(100), pw(99))),
        check(mb.operator_lt(neg(pw(100)), pw(64))),
        check(mb.operator_lt(pw(127), zero)),
        check(mb.operator_ge(pw(64), pw(64))),
        check(mb.operator_ne(pw(64), pw(65))),
        check(mb.operator_le(neg(pw(64)), neg(add(pw(63), pw(62))))),
        # num_cast from and to i64: its minimum and maximum extend by sign; wider values wrap
        e.let("i64_min", mb.operator_shl(mb.as_(e.n(1), lo("t_i64")), e.n(63))),
        check(eq(cast(e.v("i64_min"), "t_i128"), neg(pw(63)))),
        check(eq(cast(mb.operator_bit_not(e.v("i64_min")), "t_i128"), mb.operator_sub(pw(63), e.n(1)))),
        check(eq(cast(add(pw(64), e.n(5)), "t_i64"), e.n(5))),
        check(eq(cast(neg(add(pw(64), e.n(1))), "t_i64"), e.n(-1))),
        check(eq(cast(pw(63), "t_i64"), e.v("i64_min"))),
        # num_cast from and to f64: exact powers of two both ways, the minimum, truncation toward zero
        e.let("f100", cast(pw(100), "t_f64")),
        check(eq(e.v("f100"), e.n(2.0**100))),
        check(eq(cast(e.v("f100"), "t_i128"), pw(100))),
        check(eq(cast(neg(pw(126)), "t_f64"), e.n(-(2.0**126)))),
        check(eq(cast(cast(pw(127), "t_f64"), "t_i128"), pw(127))),
        check(eq(cast(mb.operator_sub(cast(zero, "t_f64"), e.n(2.5)), "t_i128"), neg(e.n(2)))),
        # hash: equal low 64 bits, different above bit 63; one value twice
        check(mb.operator_ne(hash_of(add(pw(64), e.n(5))), hash_of(add(pw(65), e.n(5))))),
        check(mb.operator_ne(hash_of(pw(100)), hash_of(pw(101)))),
        check(eq(hash_of(add(pw(64), e.n(5))), hash_of(add(pw(64), e.n(5))))),
        e.ret(e.v("fails")),
    )
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    e.p("mod", e.v("ll")),
                    e.p("params", e.tup()),
                    e.p("ty", e.v("main_fn_t")),
                    e.p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
