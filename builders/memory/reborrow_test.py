"""reborrow-test.atz: an llvm app checking that a borrow passed to a coroutine awaited in place (its `call`, llvm
coro.py) is lent for the await: the caller uses its borrow again after it. The exit status is the number of failed
checks:
- `bump(m)` (a mutable borrow of an i32) suspends once, then adds 1 through the borrow; `twice(m)` awaits `bump(m)`
  twice on its own borrow parameter (nested reborrows), then adds 10 through it; `pair(a, b)` (two mutable borrows)
  adds 1 to each; `outer(n)` awaits `bump(q)`, `twice(q)` and `pair(q, r)` on owned locals (`destructor.local`:
  borrows come only from owned values) `q = r = n`, then adds 100 to
  `q`: `outer(1)` is q + r = 115 + 2;
- the same over an owned block (destructor.atz, freed when it drops): `mark(b)` (a mutable borrow of the block)
  suspends, then adds 1 to the block's first i32; `mark2(b)` awaits `mark(b)` twice, then adds 10; `bouter(n)` awaits
  `mark(bb)` and `mark2(bb)` on a block it owns, marked `n`, and reads the mark: `bouter(1)` is 14;
- disjoint parts of one borrow passed to two mutable parameters of one call (every argument borrow of a call is held
  for it, so only overlapping ones conflict): `cfields(m)` (a mutable borrow of a record {n, k}) awaits
  `pair(m.n, m.k)` and yields n + k, awaited by `outer` on a local {n: 1, k: 2} (`outer(1)` is 117 + 5); `fsum(m)`, a
  plain function, calls the plain `ppair(m.n, m.k)` (the same as `pair`) and yields n + k: 5 on {n: 1, k: 2};
- a mutable borrow parameter passed whole to a call in a loop and assigned through after it (the call's hold ends with
  the call): `fstep(m)` runs three rounds of `padd(m, d)` (adds `d` to `m.n`) with `d` copied out of `m.k` before
  the call, then `m.k += 1`, and yields `m.n`: 10 on {n: 1, k: 2};
- an owned block cast to a shared borrow twice, the two arguments of one call (shared reservations allow each
  other): `bboth(n)` calls `bshare(bb as ref, bb as ref)` (the sum of both marks) on a block marked `n`: 2 on 1;
  the same from a borrow binding (a cast of a borrow to a borrow reserves at its kind too): `bbboth(n)` passes the
  block to `bbshare(m)` (a mutable borrow parameter), which yields `bshare(m as ref, m as ref)`: 2 on 1; and with
  the first argument a labeled block's result (`lboth(n)`: `bshare(land(bb as ref), bb as ref)`, the landing value
  holding the block's shared borrow until the call has it): 2 on 1.

ERR_MODES each build one coroutine that must fail to compile: `new` keeps a local's borrow in a frame made by `new`
(the frame can be spawned or stored: nothing bounds how long it holds the borrow), `init` the same in a frame
allocation `init` fills, `owned_new` an owned block's borrow in a frame by value, and `twice_held` passes the same
owned block to both mutable borrows of `bpair` in one awaited call (the first is held by the call while the second
is taken). Plain functions, called from `main`: `twice_held_plain` the same in a plain call (`bpairp`), `ref_mut` the
block as both a mutable and a shared borrow of one call (`bmixed`), `cast_move` the block cast to a mutable borrow and
moved, the two arguments of one call (`bmove`: the borrow would outlive the move), `cast_mut_use` the block cast to a
mutable borrow and read (its mark, a shared use), the two arguments of one call (`bmuse`: the cast's reservation is
mutable, so it excludes the read), `cast_mut_ref` the block cast to a mutable and to a shared borrow, the two
arguments of `bmixed`, `bcast_mut_use` and `bcast_mut_ref` the same two calls from a borrow binding (`bbad(m)`, a
mutable borrow parameter passed the block: `bmuse(m as mut, marker(m))`, `bmixed(m as mut, m as ref)`: the reborrow's
reservation is mutable), `land_mut_use` the block's mutable borrow as a labeled block's result, read before the call
has it (`bmuse(land(bb as mut), marker(bb))`: the landing value holds the carried borrow until it is consumed),
`field_twice` one field of a record borrow as both mutable borrows of `ppair`.
"""

from ..eco_mb import p
from ..llvm.app import fails_check, frame_dep, func, llvm_setup, main_func
from .counted import block_marker, marked_block
from ..root_mode import APP, root_mode_finish

PLAIN_ERRS = [
    "twice_held_plain",
    "ref_mut",
    "field_twice",
    "cast_move",
    "cast_mut_use",
    "cast_mut_ref",
    "bcast_mut_use",
    "bcast_mut_ref",
    "land_mut_use",
]
ERR_MODES = ["new", "init", "owned_new", "twice_held", *PLAIN_ERRS]
# PLAIN_ERRS: the modes whose failing call is in a plain function (`bad`, called from `main`).


def _fn_t(e, params, ret):
    return e.call(e.fld(e.v("llvm"), "fn"), e.rec(p("params", e.tup(*params)), p("ret", ret)))


def module(e, mode=APP):
    err = mode[4:] if mode.startswith("err_") else None
    top = []
    llvm_setup(e, top)
    top.append(e.let("lt", e.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
    top.append(e.let("i32_mut", e.call(e.fld(e.v("lt"), "mut_type"), e.v("t_i32"))))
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
    top.append(e.let("rec_t", e.call(e.fld(e.v("llvm"), "record"), e.rec(p("n", e.v("t_i32")), p("k", e.v("t_i32"))))))
    top.append(e.let("rec_mut", e.call(e.fld(e.v("lt"), "mut_type"), e.v("rec_t"))))
    # the owned locals lent by reference (a plain value never converts to a borrow)
    for name, of in [("i32_l", "t_i32"), ("rec_l", "rec_t")]:
        top.append(e.let(name + "_own", e.fld(e.call(e.fld(e.v("destructor"), "local"), e.v(of)), "own")))
    top.append(e.let("rec_fn_t", _fn_t(e, [e.v("rec_mut")], e.v("t_i32"))))
    top.append(e.let("bmixed_fn_t", _fn_t(e, [e.v("blk_mut"), e.v("blk_ref")], e.v("t_i32"))))
    top.append(e.let("bmove_fn_t", _fn_t(e, [e.v("blk_mut"), e.v("blk_type")], e.v("t_i32"))))
    top.append(e.let("bmuse_fn_t", _fn_t(e, [e.v("blk_mut"), e.v("t_i32")], e.v("t_i32"))))
    top.append(e.let("bshare_fn_t", _fn_t(e, [e.v("blk_ref"), e.v("blk_ref")], e.v("t_i32"))))
    top.append(e.let("mut_fn_t", _fn_t(e, [e.v("i32_mut")], e.v("t_i32"))))
    top.append(e.let("pair_fn_t", _fn_t(e, [e.v("i32_mut"), e.v("i32_mut")], e.v("t_i32"))))
    top.append(e.let("blk_fn_t", _fn_t(e, [e.v("blk_mut")], e.v("t_i32"))))
    top.append(e.let("bpair_fn_t", _fn_t(e, [e.v("blk_mut"), e.v("blk_mut")], e.v("t_i32"))))
    top.append(e.let("i32_fn_t", _fn_t(e, [e.v("t_i32")], e.v("t_i32"))))
    top.append(e.let("padd_fn_t", _fn_t(e, [e.v("rec_mut"), e.v("t_i32")], e.fld(e.v("llvm"), "void"))))
    top.append(e.let("main_fn_t", _fn_t(e, [], e.v("t_i32"))))

    def lo(name):
        return e.lower(e.v(name))

    def lof(base, name):
        return e.lower(e.fld(e.v(base), name))

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def add(place, n):
        return e.mb.set(place, e.mb.operator_add(place, e.n(n)))

    def coro(name, params, fn_t, *stmts):
        top.append(func(e, "llvm", "ll", name, params, fn_t, e.seq(*stmts), kind="coro_fn"))

    def plain(name, params, fn_t, *stmts):
        top.append(func(e, "llvm", "ll", name, params, fn_t, e.seq(*stmts)))

    def pcall(name, *args):
        return e.call(lo(name), args[0] if len(args) == 1 else e.tup(*args))

    def call(name, *args):
        return e.call(lof(name, "call"), args[0] if len(args) == 1 else e.tup(*args))

    def suspend():
        return e.call(lof("llvm", "suspend"), e.tup())

    def local(name):
        """An owned local i32 `name` (`destructor.local`) holding `n`."""
        return e.let(name, e.mb.as_(e.mb.operator_add(e.v("n"), e.n(0)), lo("i32_l_own")))

    def rec_local(n, k):
        """An owned local record {n, k}."""
        return e.mb.as_(e.mb.as_(e.rec(p("n", n), p("k", k)), lo("rec_t")), lo("rec_l_own"))

    def marker(b):
        return block_marker(e, lo, b)

    def land(v):
        """A labeled block whose result is `v` (the value lands at the block's landing)."""
        return e.mb.labeled("__land", e.mb.return_to("__land", v))

    def block():
        """Statements: a block `bb` owned by the coroutine, marked `n`."""
        return marked_block(e, lo, "bb", e.v("n"))

    coro("bump", ["m"], "mut_fn_t", suspend(), add(e.v("m"), 1), e.ret(e.mb.operator_add(e.v("m"), e.n(0))))
    coro(
        "twice",
        ["m"],
        "mut_fn_t",
        e.let("a", call("bump", e.v("m"))),
        e.let("b", call("bump", e.v("m"))),
        add(e.v("m"), 10),
        e.ret(e.mb.operator_add(e.v("m"), e.n(0))),
    )
    coro(
        "pair",
        ["a", "b"],
        "pair_fn_t",
        suspend(),
        add(e.v("a"), 1),
        add(e.v("b"), 1),
        e.ret(e.mb.operator_add(e.v("a"), e.v("b"))),
    )
    plain(
        "ppair",
        ["a", "b"],
        "pair_fn_t",
        add(e.v("a"), 1),
        add(e.v("b"), 1),
        e.ret(e.mb.operator_add(e.v("a"), e.v("b"))),
    )

    def nk_sum():
        return e.ret(e.mb.operator_add(e.fld(e.v("m"), "n"), e.fld(e.v("m"), "k")))

    coro("mark", ["b"], "blk_fn_t", suspend(), add(marker(e.v("b")), 1), e.ret(marker(e.v("b"))))
    coro(
        "mark2",
        ["b"],
        "blk_fn_t",
        e.let("a", call("mark", e.v("b"))),
        e.let("a2", call("mark", e.v("b"))),
        add(marker(e.v("b")), 10),
        e.ret(marker(e.v("b"))),
    )
    if err == "twice_held":
        coro("bpair", ["a", "b"], "bpair_fn_t", suspend(), e.ret(marker(e.v("a"))))
    if err is None:
        coro(
            "cfields", ["m"], "rec_fn_t", e.let("c", call("pair", e.fld(e.v("m"), "n"), e.fld(e.v("m"), "k"))), nk_sum()
        )
        plain(
            "fsum", ["m"], "rec_fn_t", e.let("c", pcall("ppair", e.fld(e.v("m"), "n"), e.fld(e.v("m"), "k"))), nk_sum()
        )
        plain(
            "padd",
            ["m", "d"],
            "padd_fn_t",
            e.mb.set(e.fld(e.v("m"), "n"), e.mb.operator_add(e.fld(e.v("m"), "n"), e.v("d"))),
        )
        plain(
            "fstep",
            ["m"],
            "rec_fn_t",
            e.let("left", i32(3)),
            e.mb.labeled(
                "work",
                e.mb.loop(
                    e.seq(
                        e.if_only(e.not_(e.mb.operator_gt(e.v("left"), e.n(0))), e.mb.return_label("work")),
                        e.let("d", e.fld(e.v("m"), "k")),
                        pcall("padd", e.v("m"), e.v("d")),
                        add(e.fld(e.v("m"), "k"), 1),
                        e.mb.set(e.v("left"), e.mb.operator_sub(e.v("left"), e.n(1))),
                    )
                ),
            ),
            e.ret(e.mb.operator_add(e.fld(e.v("m"), "n"), e.n(0))),
        )
        coro(
            "outer",
            ["n"],
            "i32_fn_t",
            local("q"),
            e.let("a", call("bump", e.v("q"))),
            e.let("b", call("twice", e.v("q"))),
            local("r"),
            e.let("c", call("pair", e.v("q"), e.v("r"))),
            add(e.v("q"), 100),
            e.let("s", rec_local(i32(1), i32(2))),
            e.let("d", call("cfields", e.v("s"))),
            e.ret(e.mb.operator_add(e.mb.operator_add(e.v("q"), e.v("r")), e.v("d"))),
        )
        coro(
            "bouter",
            ["n"],
            "i32_fn_t",
            *block(),
            e.let("a", call("mark", e.v("bb"))),
            e.let("a2", call("mark2", e.v("bb"))),
            e.ret(marker(e.v("bb"))),
        )
        plain(
            "bshare",
            ["a", "b"],
            "bshare_fn_t",
            e.ret(e.mb.operator_add(marker(e.v("a")), marker(e.v("b")))),
        )
        plain(
            "bboth",
            ["n"],
            "i32_fn_t",
            *block(),
            e.ret(pcall("bshare", e.mb.as_(e.v("bb"), lo("blk_ref")), e.mb.as_(e.v("bb"), lo("blk_ref")))),
        )
        plain(
            "bbshare",
            ["m"],
            "blk_fn_t",
            e.ret(pcall("bshare", e.mb.as_(e.v("m"), lo("blk_ref")), e.mb.as_(e.v("m"), lo("blk_ref")))),
        )
        plain("bbboth", ["n"], "i32_fn_t", *block(), e.ret(pcall("bbshare", e.v("bb"))))
        plain(
            "lboth",
            ["n"],
            "i32_fn_t",
            *block(),
            e.ret(pcall("bshare", land(e.mb.as_(e.v("bb"), lo("blk_ref"))), e.mb.as_(e.v("bb"), lo("blk_ref")))),
        )
        top.append(frame_dep(e, "outer"))
        top.append(frame_dep(e, "bouter"))
        check = fails_check(e)

        def run(co, frame, n, want):
            label = "drive_" + co
            return [
                e.let(frame, e.call(lo(co + "_frame"), e.tup())),
                e.call(lof(co, "init"), e.tup(e.v(frame), i32(n))),
                e.mb.labeled(
                    label, e.mb.loop(e.if_only(e.call(lof(co, "resume"), e.v(frame)), e.mb.return_label(label)))
                ),
                check(e.eq(e.call(lof(co, "result"), e.v(frame)), e.n(want))),
            ]

        checks = [
            e.let("fails", i32(0)),
            *run("outer", "of", 1, 122),
            *run("bouter", "bf", 1, 14),
            e.let("s", rec_local(i32(1), i32(2))),
            check(e.eq(pcall("fsum", e.v("s")), e.n(5))),
            e.let("s2", rec_local(i32(1), i32(2))),
            check(e.eq(pcall("fstep", e.v("s2")), e.n(10))),
            check(e.eq(pcall("bboth", i32(1)), e.n(2))),
            check(e.eq(pcall("bbboth", i32(1)), e.n(2))),
            check(e.eq(pcall("lboth", i32(1)), e.n(2))),
            e.ret(e.v("fails")),
        ]
    elif err in PLAIN_ERRS:
        plain("bpairp", ["a", "b"], "bpair_fn_t", e.ret(marker(e.v("a"))))
        plain("bmixed", ["a", "b"], "bmixed_fn_t", e.ret(marker(e.v("a"))))
        plain("bmove", ["a", "b"], "bmove_fn_t", e.ret(marker(e.v("a"))))
        plain("bmuse", ["a", "b"], "bmuse_fn_t", e.ret(marker(e.v("a"))))
        bodies = {
            "twice_held_plain": [*block(), e.let("c", pcall("bpairp", e.v("bb"), e.v("bb")))],
            "ref_mut": [*block(), e.let("c", pcall("bmixed", e.v("bb"), e.v("bb")))],
            "cast_move": [
                *block(),
                e.let(
                    "c", pcall("bmove", e.mb.as_(e.v("bb"), lo("blk_mut")), e.call(e.fld(e.v("bb"), "move"), e.tup()))
                ),
            ],
            "cast_mut_use": [
                *block(),
                e.let("c", pcall("bmuse", e.mb.as_(e.v("bb"), lo("blk_mut")), marker(e.v("bb")))),
            ],
            "cast_mut_ref": [
                *block(),
                e.let("c", pcall("bmixed", e.mb.as_(e.v("bb"), lo("blk_mut")), e.mb.as_(e.v("bb"), lo("blk_ref")))),
            ],
            "bcast_mut_use": [*block(), e.let("c", pcall("bbad", e.v("bb")))],
            "bcast_mut_ref": [*block(), e.let("c", pcall("bbad", e.v("bb")))],
            "land_mut_use": [
                *block(),
                e.let("c", pcall("bmuse", land(e.mb.as_(e.v("bb"), lo("blk_mut"))), marker(e.v("bb")))),
            ],
            "field_twice": [
                e.let("s", rec_local(e.v("n"), e.v("n"))),
                e.let("c", pcall("fsame", e.v("s"))),
            ],
        }
        if err == "field_twice":
            plain("fsame", ["m"], "rec_fn_t", e.ret(pcall("ppair", e.fld(e.v("m"), "n"), e.fld(e.v("m"), "n"))))
        if err == "bcast_mut_use":
            plain("bbad", ["m"], "blk_fn_t", e.ret(pcall("bmuse", e.mb.as_(e.v("m"), lo("blk_mut")), marker(e.v("m")))))
        if err == "bcast_mut_ref":
            plain(
                "bbad",
                ["m"],
                "blk_fn_t",
                e.ret(pcall("bmixed", e.mb.as_(e.v("m"), lo("blk_mut")), e.mb.as_(e.v("m"), lo("blk_ref")))),
            )
        plain("bad", ["n"], "i32_fn_t", *bodies[err], e.ret(e.v("n")))
        checks = [e.ret(pcall("bad", i32(1)))]
    else:
        top.append(frame_dep(e, "bump"))
        bodies = {
            "new": [local("q"), e.let("f", e.call(lof("bump", "new"), e.v("q")))],
            "init": [local("q"), e.call(lof("bump", "init"), e.tup(e.call(lo("bump_frame"), e.tup()), e.v("q")))],
            "owned_new": [*block(), e.let("f", e.call(lof("mark", "new"), e.v("bb")))],
            "twice_held": [*block(), e.let("c", call("bpair", e.v("bb"), e.v("bb")))],
        }
        coro("bad", ["n"], "i32_fn_t", *bodies[err], e.ret(e.v("n")))
        top.append(frame_dep(e, "bad"))
        checks = [
            e.let("f", e.call(lo("bad_frame"), e.tup())),
            e.call(lof("bad", "init"), e.tup(e.v("f"), i32(1))),
            e.ret(i32(0)),
        ]
    top.append(main_func(e, "ll", "main_fn_t", e.seq(*checks)))
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))
    return top
