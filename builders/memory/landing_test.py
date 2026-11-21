"""landing-test.atz: an llvm app checking that a block landing fed by references of two roots (an `if` whose arms are
converted to the first arm's type; a labeled block's two arrivals) borrows both roots for as long as the landing
value lives, and that a landing reached twice from one root keeps its borrow. The exit status is the number of
failed checks; `a` and `b` are owned blocks (destructor.atz, freed when they drop) marked 1 and 2, `r` an owned local
record {n: 1, k: 2} (`destructor.local`):
- `pick(n)`: `m = if n == 1 { a as ref } else { b as ref }`, the mark read through `m`: `pick(1)` is 1, `pick(2)`
  is 2;
- `land(n)`: the same over a labeled block whose two arrivals are the two roots (an early exit with `a`, else `b`);
- `twice(n)`: a labeled block reached twice from one root at two paths (an early exit with `r.n`, else `r.k`): the
  landing's borrow of `r` joins the paths (`r` itself), and the value read is 1 or 2;
- `same(n)`: `if n == 1 { r.n as ref } else { r.k as ref }`, read: 1 or 2;
- `decl(n)` and `decl_mut(n)`: a landing whose first arm borrows nothing (`a`'s raw pointer as lifetimes-sys's
  `unchecked` borrow type: a declared borrow, no root, no loans) and whose second arm borrows `b` (`b as ref`, or
  `b as mut` arriving at the shared landing: its borrow at the landing's kind): the landing takes the second arm's
  type (values.atz's `land_i`, the target's `arrive_value`), the mark read through `m` in an inner block, then `b`
  moved once `m` has dropped: 1 or 2.

ERR_MODES each build one function `bad(n)` that must fail to compile, the landing value `m` bound and read after
the offending statement: `if_move_a` and `if_move_b` move `a` or `b` (passed by value to `take`) while `pick`'s `m`
lives; `land_move_b` moves `b` while `land`'s `m` lives (the second arrival's root: the landing's type names the
first's); `twice_set` assigns `r.n` while `twice`'s `m` lives (the second arrival carried out of the block under the
landing's own reservation, so it is still held: the ordering a landing's later arrival is converted, then carried);
`same_set` assigns `r.k` while `same`'s `m` lives (the joined borrow covers both fields); `decl_move_b` and
`decl_mut_move_b` move `b` while `decl`'s or `decl_mut`'s `m` lives (the landing's first arm borrowed nothing, so only
the landing's type taken from the second arm names `b`'s borrow).
"""

from .. import target_mb as tm
from ..eco_mb import p
from ..llvm.app import fails_check, func, llvm_setup, main_func
from .counted import block_marker, marked_block
from ..root_mode import APP, root_mode_finish

ERR_MODES = ["if_move_a", "if_move_b", "land_move_b", "twice_set", "same_set", "decl_move_b", "decl_mut_move_b"]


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
    for f in ["type", "own", "ref", "mut"]:
        top.append(e.let("blk_" + f, e.fld(e.v("blk"), f)))
    # `a`'s raw pointer re-enters as a borrow of no root (lifetimes-sys's `unchecked`: the sys surface)
    top.append(e.let("blk_ref_raw", tm.sys_unchecked(e, e.v("lt"), e.v("blk_ref"))))
    top.append(e.let("rec_t", e.call(e.fld(e.v("llvm"), "record"), e.rec(p("n", e.v("t_i32")), p("k", e.v("t_i32"))))))
    top.append(e.let("rec_l_own", e.fld(e.call(e.fld(e.v("destructor"), "local"), e.v("rec_t")), "own")))
    top.append(e.let("i32_ref", e.call(e.fld(e.v("lt"), "ref_type"), e.v("t_i32"))))
    top.append(e.let("i32_fn_t", _fn_t(e, [e.v("t_i32")], e.v("t_i32"))))
    top.append(e.let("take_fn_t", _fn_t(e, [e.v("blk_type")], e.v("t_i32"))))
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

    def rec_local(name):
        return e.let(name, e.mb.as_(e.mb.as_(e.rec(p("n", i32(1)), p("k", i32(2))), lo("rec_t")), lo("rec_l_own")))

    def first():
        return e.eq(e.v("n"), i32(1))

    def blk_ref(name):
        return e.mb.as_(e.v(name), lo("blk_ref"))

    def raw_ref(name):
        return e.mb.as_(tm.sys_raw(e, e.v(name), e.lower(e.fld(e.v("destructor"), "raw_key"))), lo("blk_ref_raw"))

    def fld_ref(name, key):
        return e.mb.as_(e.fld(e.v(name), key), lo("i32_ref"))

    def landed(label, early, late):
        """A labeled block leaving early with `early` when `n` is 1, else with `late`: two arrivals at one landing."""
        return e.mb.labeled(
            label,
            e.seq(e.if_only(first(), e.mb.return_to(label, early)), e.mb.return_to(label, late)),
        )

    def move(name):
        return pcall("take", e.call(e.fld(e.v(name), "move"), e.tup()))

    blocks_ab = [*block("a", i32(1)), *block("b", i32(2))]
    # the landings, each binding the landing value `m` over two blocks or the record
    bodies = {
        "pick": ([*block("a", i32(1)), *block("b", i32(2))], e.if_else(first(), blk_ref("a"), blk_ref("b")), True),
        "land": ([*block("a", i32(1)), *block("b", i32(2))], landed("__l", blk_ref("a"), blk_ref("b")), True),
        "twice": ([rec_local("r")], landed("__t", fld_ref("r", "n"), fld_ref("r", "k")), False),
        "same": ([rec_local("r")], e.if_else(first(), fld_ref("r", "n"), fld_ref("r", "k")), False),
        "decl": (blocks_ab, e.if_else(first(), raw_ref("a"), blk_ref("b")), True),
        "decl_mut": (blocks_ab, e.if_else(first(), raw_ref("a"), e.mb.as_(e.v("b"), lo("blk_mut"))), True),
    }
    # the landings whose `m` drops before `b` is moved (an inner block reads the mark through it)
    moved_after = {"decl", "decl_mut"}

    def read(is_block):
        return marker(e.v("m")) if is_block else e.v("m")

    plain("take", ["b"], "take_fn_t", e.ret(marker(e.v("b"))))
    if err is None:
        for name, (setup, landing, is_block) in bodies.items():
            if name in moved_after:
                plain(
                    name,
                    ["n"],
                    "i32_fn_t",
                    *setup,
                    e.let("v", e.mb.labeled("__r", e.seq(e.let("m", landing), e.mb.return_to("__r", read(is_block))))),
                    e.let("__q", move("b")),
                    e.ret(e.v("v")),
                )
            else:
                plain(name, ["n"], "i32_fn_t", *setup, e.let("m", landing), e.ret(read(is_block)))
        check = fails_check(e)
        checks = [e.let("fails", i32(0))]
        for name in bodies:
            for n in [1, 2]:
                checks.append(check(e.eq(pcall(name, i32(n)), e.n(n))))
        checks.append(e.ret(e.v("fails")))
    else:
        which, offence = {
            "if_move_a": ("pick", lambda: e.let("__q", move("a"))),
            "if_move_b": ("pick", lambda: e.let("__q", move("b"))),
            "land_move_b": ("land", lambda: e.let("__q", move("b"))),
            "twice_set": ("twice", lambda: e.mb.set(e.fld(e.v("r"), "n"), i32(5))),
            "same_set": ("same", lambda: e.mb.set(e.fld(e.v("r"), "k"), i32(5))),
            "decl_move_b": ("decl", lambda: e.let("__q", move("b"))),
            "decl_mut_move_b": ("decl_mut", lambda: e.let("__q", move("b"))),
        }[err]
        setup, landing, is_block = bodies[which]
        plain("bad", ["n"], "i32_fn_t", *setup, e.let("m", landing), offence(), e.ret(read(is_block)))
        checks = [e.ret(pcall("bad", i32(1)))]
    top.append(main_func(e, "ll", "main_fn_t", e.seq(*checks)))
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
