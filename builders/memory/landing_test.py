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
  `b as mut` arriving at the shared landing: the join is the lesser kind, so its borrow is shared): the landing's
  join takes the rooted arm's provenance (the borrow type's `merge`), the mark read through `m` in
  an inner block, then `b` moved once `m` has dropped: 1 or 2;
- `fin(n)`: a labeled block owning a third block `c` (marked 3) whose two return sites (`a as ref` early, else `b as
  ref`) leave through a `finally` that writes `c`'s mark: each site is carried as its own type, forks after the
  finally and `c`'s drop, lands at its own stub and casts to the join there (the heap check sees `c` freed once on
  either path); the mark read through `m`: 1 or 2;
- `caught(n)`: `m = try { if n == 1 { throw 7 }; b as ref } catch err { a as ref }`, the try's value and the catch's
  joined (the function declares the exception): 1 or 2.

ERR_MODES each build one function `bad(n)` that must fail to compile, the landing value `m` bound and read after
the offending statement: `if_move_a` and `if_move_b` move `a` or `b` (passed by value to `take`) while `pick`'s `m`
lives; `land_move_b` moves `b` while `land`'s `m` lives (the second arrival's root, borrowed under the join's
reservation); `twice_set` assigns `r.n` while `twice`'s `m` lives (the second arrival carried out of the block as its
own type, its borrow moved under the join's by the cast at its stub, so it is still held); `same_set` assigns `r.k`
while `same`'s `m` lives (the joined borrow covers both fields); `decl_move_b` and `decl_mut_move_b` move `b` while
`decl`'s or `decl_mut`'s `m` lives (the landing's first arm borrowed nothing, so only the join's provenance, the second
arm's, names `b`'s borrow). Two have the offence inside the landing itself: `fin_inner` returns `c as ref` (the block's
own `c`) through the finally (the carried borrow would outlive its root, dropped as the site leaves), and
`catch_inner` yields the try body's own block's borrow as the try's value (dropped as the body ends).
"""

from .. import target_mb as tm
from ..eco_mb import p
from ..llvm.app import fails_check, func, llvm_setup, main_func
from .counted import block_marker, marked_block
from ..root_mode import APP, root_mode_finish

ERR_MODES = [
    "if_move_a",
    "if_move_b",
    "land_move_b",
    "twice_set",
    "same_set",
    "decl_move_b",
    "decl_mut_move_b",
    "fin_inner",
    "catch_inner",
]


def _fn_t(e, params, ret):
    return e.call(e.fld(e.v("llvm"), "fn"), e.rec(p("params", e.tup(*params)), p("ret", ret)))


def _fn_throws_t(e, params, ret, throws):
    return e.call(
        e.fld(e.v("llvm"), "fn_throws"), e.rec(p("params", e.tup(*params)), p("ret", ret), p("throws", throws))
    )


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
    top.append(e.let("throws_fn_t", _fn_throws_t(e, [e.v("t_i32")], e.v("t_i32"), e.v("t_i32"))))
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

    def fin_landed(late):
        """A labeled block owning the block `c` (marked 3), leaving early with `a as ref` when `n` is 1, else with
        `late`, each through a finally writing `c`'s mark: two arrivals forked after the finally and `c`'s drop."""
        return e.mb.labeled(
            "__f",
            e.seq(
                *block("c", i32(3)),
                e.mb.try_catch_finally(
                    e.seq(e.if_only(first(), e.mb.return_to("__f", blk_ref("a"))), e.mb.return_to("__f", late)),
                    None,
                    e.mb.set(marker(e.v("c")), i32(4)),
                ),
            ),
        )

    def caught_landing(*tried):
        """A try yielding the last of `tried` (after the statements before it) unless `n` is 1 (it throws 7, caught:
        `a as ref`): the try's and the catch's values joined. The body is a labeled block leaving with its value (a
        sequence yields none)."""
        return e.mb.try_catch_finally(
            e.mb.labeled(
                "__c",
                e.seq(
                    e.if_only(first(), e.call(e.lower(e.fld(e.v("llvm"), "throw")), i32(7))),
                    *tried[:-1],
                    e.mb.return_to("__c", tried[-1]),
                ),
            ),
            ("err", lo("t_i32"), blk_ref("a")),
            None,
        )

    blocks_ab = [*block("a", i32(1)), *block("b", i32(2))]
    # the landings, each binding the landing value `m` over two blocks or the record
    bodies = {
        "pick": ([*block("a", i32(1)), *block("b", i32(2))], e.if_else(first(), blk_ref("a"), blk_ref("b")), True),
        "land": ([*block("a", i32(1)), *block("b", i32(2))], landed("__l", blk_ref("a"), blk_ref("b")), True),
        "twice": ([rec_local("r")], landed("__t", fld_ref("r", "n"), fld_ref("r", "k")), False),
        "same": ([rec_local("r")], e.if_else(first(), fld_ref("r", "n"), fld_ref("r", "k")), False),
        "decl": (blocks_ab, e.if_else(first(), raw_ref("a"), blk_ref("b")), True),
        "decl_mut": (blocks_ab, e.if_else(first(), raw_ref("a"), e.mb.as_(e.v("b"), lo("blk_mut"))), True),
        "fin": (blocks_ab, fin_landed(blk_ref("b")), True),
        "caught": (blocks_ab, caught_landing(blk_ref("b")), True),
    }
    # the landings whose function declares the exception its landing catches
    throwing = {"caught"}
    # the landings whose `m` drops before `b` is moved (an inner block reads the mark through it)
    moved_after = {"decl", "decl_mut"}

    def read(is_block):
        return marker(e.v("m")) if is_block else e.v("m")

    def fn_t_of(name):
        return "throws_fn_t" if name in throwing else "i32_fn_t"

    plain("take", ["b"], "take_fn_t", e.ret(marker(e.v("b"))))
    check = fails_check(e)
    if err is None:
        for name, (setup, landing, is_block) in bodies.items():
            if name in moved_after:
                plain(
                    name,
                    ["n"],
                    fn_t_of(name),
                    *setup,
                    e.let("v", e.mb.labeled("__r", e.seq(e.let("m", landing), e.mb.return_to("__r", read(is_block))))),
                    e.let("__q", move("b")),
                    e.ret(e.v("v")),
                )
            else:
                plain(name, ["n"], fn_t_of(name), *setup, e.let("m", landing), e.ret(read(is_block)))
        checks = []
        for name in bodies:
            for n in [1, 2]:
                checks.append(check(e.eq(pcall(name, i32(n)), e.n(n))))
    else:
        # the offence after the landing (`None`: inside it), and the landing of the two whose offence is inside
        which, offence = {
            "if_move_a": ("pick", lambda: e.let("__q", move("a"))),
            "if_move_b": ("pick", lambda: e.let("__q", move("b"))),
            "land_move_b": ("land", lambda: e.let("__q", move("b"))),
            "twice_set": ("twice", lambda: e.mb.set(e.fld(e.v("r"), "n"), i32(5))),
            "same_set": ("same", lambda: e.mb.set(e.fld(e.v("r"), "k"), i32(5))),
            "decl_move_b": ("decl", lambda: e.let("__q", move("b"))),
            "decl_mut_move_b": ("decl_mut", lambda: e.let("__q", move("b"))),
            "fin_inner": ("fin", None),
            "catch_inner": ("caught", None),
        }[err]
        setup, landing, is_block = bodies[which]
        if err == "fin_inner":
            landing = fin_landed(blk_ref("c"))
        if err == "catch_inner":
            landing = caught_landing(*block("c", i32(3)), blk_ref("c"))
        plain(
            "bad",
            ["n"],
            fn_t_of(which),
            *setup,
            e.let("m", landing),
            *([] if offence is None else [offence()]),
            e.ret(read(is_block)),
        )
        checks = [check(e.eq(pcall("bad", i32(1)), e.n(1)))]
    # the calls of the functions declaring an exception are guarded (none throws out); a main calling none has no
    # exception site, so no handler
    called = bodies if err is None else [which]
    body = e.seq(
        e.let("fails", i32(0)),
        (
            e.mb.try_catch_finally(e.seq(*checks), ("err", lo("t_i32"), e.mb.set(e.v("fails"), i32(100))), None)
            if any(name in throwing for name in called)
            else e.seq(*checks)
        ),
        e.ret(e.v("fails")),
    )
    top.append(main_func(e, "ll", "main_fn_t", body))
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
