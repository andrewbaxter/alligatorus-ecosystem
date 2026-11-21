"""vec-usize-*.atz: vec-llvm.atz's and slice-llvm.atz's lengths and indices at the `usize` boundary (the triple's:
u64 on x86_64, u32 on wasm32). Rule: a length, index or size is a `usize`; an integer of another type passes only where
it converts losslessly (`as`: an unsigned narrower one), so a signed index (an `i32`) is a compile error, and a
number constant takes `usize` itself.

- vec-usize-test.atz (mode `app`): an i32 vec of 3, indexed by a `usize` binding (a loop over `len`), `len`/`cap`
  bound and compared as `usize`, a `u8` index widening; exits with the failed checks' count.
- vec-usize-trap-at.atz (`at_max`): `at(usize max)` on a vec of 3 traps (a 32-bit truncation or signed comparison
  would take it for an index in range or a negative one).
- vec-usize-trap-sub.atz (`sub_max`): `sub((1, usize max))` of the vec's slice traps.
- vec-usize-trap-zeroed.atz (`zeroed_max`): `zeroed(usize max / 4 + 1)` on an i32 vec traps: its byte size passes
  `usize` (the capacity check, before any allocation: a wrapped multiplication would allocate a small block).
- vec-usize-err-i32.atz (`err_i32`) must fail to build: `at(i)` with `i` an `i32`."""

from ..root_mode import APP, root_mode_finish
from ..llvm.app import llvm_check, llvm_fails_body, llvm_setup, llvm_top

AT_MAX = "at_max"
SUB_MAX = "sub_max"
ZEROED_MAX = "zeroed_max"
ERR_I32 = "err_i32"


def _lo(e, name):
    return e.lower(e.v(name))


def module(e, mode):
    setup = []
    llvm_setup(e, setup)
    for name in ["u8", "usize", "isize"]:
        setup.append(e.let("t_" + name, e.fld(e.v("llvm"), name)))
    setup.append(
        e.let(
            "main_fn_t",
            e.call(e.fld(e.v("llvm"), "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32")))),
        )
    )
    top = []
    printf = llvm_top(e, top, setup)
    top.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    top.append(e.let("ints", e.call(e.fld(e.v("vec"), "type"), e.v("t_i32"))))
    top.append(e.let("ints_new", e.fld(e.v("ints"), "new")))
    top.append(e.let("loop", e.fld(e.v("llvm"), "loop")))

    def method(v, name, *args):
        return e.call(e.fld(e.v(v), name), args[0] if len(args) == 1 else e.tup(*args))

    def usize(n):
        return e.mb.as_(e.n(n), _lo(e, "t_usize"))

    # usize's maximum: -1 as isize wrapped (a number literal holds no more than 2^53)
    size_max = e.call(e.fld(e.mb.as_(e.n(-1), _lo(e, "t_isize")), "wrap"), _lo(e, "t_usize"))
    filled = [
        e.let("v", e.call(_lo(e, "ints_new"), e.tup())),
        *[method("v", "push", e.n(x)) for x in [10, 20, 30]],
    ]
    if mode == APP:
        check = llvm_check(e, printf, lambda name: _lo(e, name))
        checks = e.seq(
            *filled,
            e.let("n", e.mb.as_(e.fld(e.v("v"), "len"), _lo(e, "t_usize"))),
            check(e.eq(e.v("n"), e.n(3))),
            check(e.mb.operator_ge(e.mb.as_(e.fld(e.v("v"), "cap"), _lo(e, "t_usize")), e.v("n"))),
            e.let("i", usize(0)),
            e.let("sum", e.mb.as_(e.n(0), _lo(e, "t_i32"))),
            e.mb.labeled(
                "sum",
                e.foreach(
                    _lo(e, "loop"),
                    "_",
                    e.seq(
                        e.if_only(e.not_(e.mb.operator_lt(e.v("i"), e.fld(e.v("v"), "len"))), e.mb.return_label("sum")),
                        e.mb.set(e.v("sum"), e.mb.operator_add(e.v("sum"), method("v", "at", e.v("i")))),
                        e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                    ),
                ),
            ),
            check(e.eq(e.v("sum"), e.n(60))),
            # an unsigned narrower index widens losslessly
            check(e.eq(method("v", "at", e.mb.as_(e.n(2), _lo(e, "t_u8"))), e.n(30))),
            e.let("s", method("v", "slice", e.tup())),
            check(e.eq(e.fld(e.call(e.fld(e.v("s"), "sub"), e.tup(usize(1), e.v("n"))), "len"), e.n(2))),
            # the largest size is above every length
            check(e.mb.operator_lt(e.fld(e.v("s"), "len"), size_max)),
        )
        body = llvm_fails_body(e, [checks], lambda name: _lo(e, name))
    elif mode == AT_MAX:
        body = e.seq(*filled, e.ret(method("v", "at", size_max)))
    elif mode == SUB_MAX:
        body = e.seq(
            *filled,
            e.let("s", method("v", "slice", e.tup())),
            e.let("bad", e.call(e.fld(e.v("s"), "sub"), e.tup(usize(1), size_max))),
            e.ret(e.call(e.fld(e.fld(e.v("bad"), "len"), "wrap"), _lo(e, "t_i32"))),
        )
    elif mode == ZEROED_MAX:
        body = e.seq(
            *filled,
            method("v", "zeroed", e.mb.operator_add(e.mb.operator_div(size_max, e.n(4)), e.n(1))),
            e.ret(method("v", "at", usize(0))),
        )
    elif mode == ERR_I32:
        body = e.seq(
            *filled,
            e.let("i", e.mb.as_(e.n(1), _lo(e, "t_i32"))),
            e.ret(method("v", "at", e.v("i"))),
        )
    else:
        raise AssertionError(mode)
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
