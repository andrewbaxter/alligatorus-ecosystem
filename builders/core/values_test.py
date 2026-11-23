"""values-test.atz: `values.hash` checked, in the program itself, against the published SipHash-1-3 test vector
(Rust's library/coretests/tests/hash/sip.rs: key 00..0f, message 00..07 -> 0x369095118d299a8e). The llvm app seeds the
module's SipHash key block (`mod.siphash_key()`) with that key, hashes the message as an i64 and exits with 0 when the
hash equals the vector's low 32 bits, else 1 (values-test-ir.atz logs the rendered IR instead).
"""

from .. import target_mb as tm

from ..root_mode import APP, platform_let, root_mode_finish

KEY = [(0x07060504, 0x03020100), (0x0F0E0D0C, 0x0B0A0908)]
MESSAGE = (0x07060504, 0x03020100)
EXPECTED = 0x8D299A8E - (1 << 32)  # the vector's low 32 bits as a signed i32


def _lo(e, name):
    return e.lower(e.v(name))


def _check(e, hash_expr):
    """1 when the hash misses the vector, else 0 (an i32)."""
    return e.if_else(
        e.eq(hash_expr, e.n(EXPECTED)),
        e.mb.as_(e.n(0), _lo(e, "t_i32")),
        e.mb.as_(e.n(1), _lo(e, "t_i32")),
    )


def _i64(e, hi, lo):
    """A 64-bit constant from two 32-bit halves (host numbers are doubles)."""
    return e.mb.operator_or(
        e.mb.operator_shl(e.mb.as_(e.n(hi), _lo(e, "t_i64")), e.n(32)),
        e.mb.as_(e.n(lo), _lo(e, "t_i64")),
    )


def _seed_and_hash(e, hash_fn):
    def key_cell(i):
        return tm.ptr_at(
            e,
            tm.conv(e, _lo(e, "ptr_cast"), e.call(_lo(e, "key"), e.tup()), _lo(e, "t_pi64")),
            e.n(i),
        )

    return [
        e.mb.set(key_cell(0), _i64(e, *KEY[0])),
        e.mb.set(key_cell(1), _i64(e, *KEY[1])),
        e.let("status", _check(e, e.call(hash_fn, _i64(e, *MESSAGE)))),
    ]


def module(e, mode=APP):
    top = []
    top.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    top.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    lib = e.v("llvm")
    for t in ["i32", "i64"]:
        top.append(e.let("t_" + t, e.fld(lib, t)))
    top.append(
        e.let(
            "main_fn_t",
            e.call(
                e.fld(lib, "fn"),
                e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32"))),
            ),
        )
    )
    top.append(e.let("values", e.import_local("values", "values.atz")))
    top.append(e.let("t_pi64", e.call(e.fld(lib, "ptr"), e.v("t_i64"))))
    top.append(e.let("ptr_cast", e.fld(lib, "ptr_cast")))
    # The module's own key block (an alloc dependency is its instance, so a block of the same name would be another).
    top.append(e.let("key", e.call_m(e.v("ll"), "siphash_key", e.tup())))
    hash_fn = e.lower(e.fld(e.v("values"), "hash"))
    body = e.seq(*_seed_and_hash(e, hash_fn), e.ret(e.v("status")))
    top.append(platform_let(e))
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
    top.append(root_mode_finish(mode, e, e.v("platform"), e.v("ll")))
    return top
