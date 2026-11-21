"""escape-test.atz: an llvm app checking that a borrow never outlives the binding it is rooted at, whatever its type
is spelled as. The exit status is the number of failed checks; the controls:
- `mk(n)` returns an owned block (destructor.atz, freed when it drops) it marks `n`: the value moves out to the
  caller, which reads the mark back;
- a labeled block's result borrowing an owned local i32 (`destructor.local`) bound outside the block, assigned
  through after the block; the same over an owned block, its mark assigned through the block's mutable borrow.

ERR_MODES each build one function that must fail to compile. Returns: a function returning a borrow of its own owned
local i32 typed as the plain `lifetimes.ref(i32)` (`ret_local_ref`) or `lifetimes.mut(i32)` (`ret_local_mut`), and
of its own owned block typed as the plain `lifetimes.ref/mut` of the block's under pointer (`ret_owned_ref`,
`ret_owned_mut`); a borrow of a field of its own owned local record typed as the plain `lifetimes.mut(i32)`
(`ret_field`). Blocks: a labeled block's result borrowing a binding of that block (dropped at its end), an owned
local i32 (`block_local`), an owned block (`block_owned`), a field of an owned local record (`block_field`).
"""

from ..eco_mb import p
from ..llvm.app import fails_check, func, llvm_setup, main_func
from .counted import block_marker, marked_block
from ..root_mode import APP, root_mode_finish

ERR_MODES = [
    "ret_local_ref",
    "ret_local_mut",
    "ret_owned_ref",
    "ret_owned_mut",
    "ret_field",
    "block_local",
    "block_owned",
    "block_field",
]


def _fn_t(e, params, ret):
    return e.call(e.fld(e.v("llvm"), "fn"), e.rec(p("params", e.tup(*params)), p("ret", ret)))


def module(e, mode=APP):
    err = mode[4:] if mode.startswith("err_") else None
    top = []
    llvm_setup(e, top)
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
    top.append(e.let("t_pv", e.call(e.fld(e.v("llvm"), "ptr"), e.fld(e.v("llvm"), "void"))))
    top.append(e.let("t_pi32", e.call(e.fld(e.v("llvm"), "ptr"), e.v("t_i32"))))
    top.append(e.let("ptr_cast", e.fld(e.v("llvm"), "ptr_cast")))
    top.append(
        e.let(
            "blk",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    p("under", e.v("t_pv")),
                    p("destroy", e.stage(e.call(e.lower(e.fld(e.v("c"), "free")), e.v("self")))),
                ),
            ),
        )
    )
    for f in ["type", "own", "mut"]:
        top.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))
    top.append(e.let("rec_t", e.call(e.fld(e.v("llvm"), "record"), e.rec(p("n", e.v("t_i32")), p("k", e.v("t_i32"))))))
    for name, of in [("i32_l", "t_i32"), ("rec_l", "rec_t")]:
        top.append(e.let(name + "_own", e.fld(e.call(e.fld(e.v("destructor"), "local"), e.v(of)), "own")))
    for name, fn, of in [
        ("i32_ref", "ref_type", "t_i32"),
        ("i32_mut", "mut_type", "t_i32"),
        ("pv_ref", "ref_type", "t_pv"),
        ("pv_mut", "mut_type", "t_pv"),
    ]:
        top.append(e.let(name, e.call(e.fld(e.v("lt"), fn), e.v(of))))
    top.append(e.let("mk_fn_t", _fn_t(e, [e.v("t_i32")], e.v("blk_type"))))
    top.append(e.let("main_fn_t", _fn_t(e, [], e.v("t_i32"))))

    def lo(name):
        return e.lower(e.v(name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def plain(name, params, fn_t, *stmts):
        top.append(func(e, "llvm", "ll", name, params, fn_t, e.seq(*stmts)))

    def pcall(name, *args):
        return e.call(lo(name), args[0] if len(args) == 1 else e.tup(*args))

    def marker(b):
        return block_marker(e, lo, b)

    def block(name, mark):
        return marked_block(e, lo, name, mark)

    def local(name, n):
        return e.let(name, e.mb.as_(n, lo("i32_l_own")))

    def rec_local(name):
        return e.let(name, e.mb.as_(e.mb.as_(e.rec(p("n", i32(1)), p("k", i32(2))), lo("rec_t")), lo("rec_l_own")))

    def yielded(label, *stmts):
        """A labeled block running `stmts`, the last of which is its result."""
        return e.mb.labeled(label, e.seq(*stmts[:-1], e.mb.return_to(label, stmts[-1])))

    plain("mk", ["n"], "mk_fn_t", *block("b", e.v("n")), e.ret(e.v("b")))
    if err is None:
        check = fails_check(e)
        checks = [
            e.let("fails", i32(0)),
            e.seq(e.let("m", pcall("mk", i32(7))), check(e.eq(marker(e.v("m")), e.n(7)))),
            e.seq(
                local("x", i32(1)),
                e.seq(
                    e.let("m", yielded("lb", e.let("z", i32(4)), e.mb.as_(e.v("x"), lo("i32_mut")))),
                    e.mb.set(e.v("m"), i32(3)),
                ),
                check(e.eq(e.v("x"), e.n(3))),
            ),
            e.seq(
                *block("b", i32(1)),
                e.seq(
                    e.let("m", yielded("lb", local("z", i32(4)), e.mb.as_(e.v("b"), lo("blk_mut")))),
                    e.mb.set(marker(e.v("m")), i32(5)),
                ),
                check(e.eq(marker(e.v("b")), e.n(5))),
            ),
            e.ret(e.v("fails")),
        ]
    elif err.startswith("ret_"):
        ret_t, stmts = {
            "ret_local_ref": ("i32_ref", [local("x", e.v("n")), e.ret(e.mb.as_(e.v("x"), lo("i32_ref")))]),
            "ret_local_mut": ("i32_mut", [local("x", e.v("n")), e.ret(e.mb.as_(e.v("x"), lo("i32_mut")))]),
            "ret_owned_ref": ("pv_ref", [*block("b", e.v("n")), e.ret(e.mb.as_(e.v("b"), lo("pv_ref")))]),
            "ret_owned_mut": ("pv_mut", [*block("b", e.v("n")), e.ret(e.mb.as_(e.v("b"), lo("pv_mut")))]),
            "ret_field": ("i32_mut", [rec_local("r"), e.ret(e.mb.as_(e.fld(e.v("r"), "n"), lo("i32_mut")))]),
        }[err]
        top.append(e.let("bad_fn_t", _fn_t(e, [e.v("t_i32")], e.v(ret_t))))
        plain("bad", ["n"], "bad_fn_t", *stmts)
        checks = [e.let("q", pcall("bad", i32(1))), e.ret(i32(0))]
    else:
        result = {
            "block_local": [local("y", e.v("n")), e.mb.as_(e.v("y"), lo("i32_mut"))],
            "block_owned": [*block("y", e.v("n")), e.mb.as_(e.v("y"), lo("blk_mut"))],
            "block_field": [rec_local("y"), e.mb.as_(e.fld(e.v("y"), "n"), lo("i32_mut"))],
        }[err]
        top.append(e.let("bad_fn_t", _fn_t(e, [e.v("t_i32")], e.v("t_i32"))))
        plain("bad", ["n"], "bad_fn_t", e.let("m", yielded("lb", *result)), e.ret(e.v("n")))
        checks = [e.ret(pcall("bad", i32(1)))]
    top.append(main_func(e, "ll", "main_fn_t", e.seq(*checks)))
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
