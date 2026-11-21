"""union-test.atz: an llvm app exercising union-llvm.atz over the target's tuple values: a union of a unit
variant, an i32 variant and a pair variant made by its constructors, read with `match` (exhaustive and with a fallback),
passed to and returned from a function, assigned through its binding; and a union over an owned block (destructor.atz, a
destroy counting into a cell) beside a unit variant, declared and implemented with a type made at runtime: a consumed
temporary's payload is destroyed with the case binding, a bound union destroys its payload at its scope's end, `.move()`
consumes, an unmatched union destroys its payload when dropped or assigned over, a unit variant destroys nothing, a
match without `.move()` reads the payload in place, and a match through a shared borrow yields its payload out of the
arm (a reborrow of the matched place, used after the match: Rust's `match &o { Some(h) => h, .. }`), passed straight to
a call, put in a tuple literal (before or after a plain value) whose element is bound and used in a loop past a branch
that traps, and matched through a borrow of a bound tuple's element; and a union whose
variants lay out differently, each variant read back bound and through a function. The app exits with the number of
failed checks. The `ERR_*` apps must fail to compile.
"""

from .. import target_mb as tm
from ..llvm.app import typed_func_dep
from ..root_mode import APP
from .option_test import OWNED_DESTROYS, app_module, eat_lets, owned_checks

CHECKS = 68
# The apps that must fail to compile, each the app with one refused use of an owned union (`_bad`): dropped while
# borrowed, used after a drop, its payload moved by a match in one branch of an `if` and not the other, taken whole
# or borrowed after a match moved its payload.
ERR_DROP_BORROWED = "err_drop_borrowed"
ERR_DROP_USE = "err_drop_use"
ERR_IF_MOVED = "err_if_moved"
ERR_TAKE_MOVED = "err_take_moved"
ERR_BORROW_MOVED = "err_borrow_moved"
# The payload yielded out of a match through a shared borrow (`yielded`) outliving the matched value: dropped, or moved
# into `eat_own`, while it is used after.
ERR_YIELD_DROP = "err_yield_drop"
ERR_YIELD_MOVE = "err_yield_move"
# The union cast to a mutable borrow and moved, the two arguments of one call (`ou_mut_eat`): the borrow would outlive
# the move.
ERR_CAST_MOVE = "err_cast_move"
# The layout union: variants of different shapes, each payload's components with the type binding they are made of;
# each is the one storage, sized for the largest (`r`).
LAYOUT = [
    ("p", [(3, "t_i32"), (2.5, "lay_f64")]),
    ("q", [(5000000000, "lay_i64"), (-4, "t_i32")]),
    ("r", [(1.25, "lay_f64"), (-0.5, "lay_f64"), (7, "t_i32")]),
]


def _checks(e, lo, check, bump):
    """The checks over `bump`, the function mapping `b(v)` to `b(v + 1)`, `c((x, y))` to `c((y, x))`, `a` to itself."""

    def i32(n):
        return e.mb.as_(e.n(n), lo("t_i32"))

    def value_of(u):
        """The payload as a number: -1 for `a`, the number of `b`, the second of `c`'s pair."""
        return e.match_of(
            u,
            "v",
            None,
            e.p("a", i32(-1)),
            e.p("b", e.v("v")),
            e.p("c", e.mb.field(e.v("v"), e.n(1))),
        )

    def b_or(u, dflt):
        """`b`'s number, or `dflt` from the fallback arm."""
        return e.match_of(u, "v", i32(dflt), e.p("b", e.v("v")))

    def a():
        return e.call(lo("u_a"), e.tup())

    def b(v):
        return e.call(lo("u_b"), v)

    def c(x, y):
        return e.call(lo("u_c"), e.tup(i32(x), i32(y)))

    return [
        e.let("x", b(e.n(10))),
        check(e.eq(value_of(e.v("x")), e.n(10))),
        e.let("y", a()),
        check(e.eq(value_of(e.v("y")), e.n(-1))),
        check(e.eq(b_or(e.v("y"), -2), e.n(-2))),
        e.let("z", c(3, 4)),
        check(e.eq(value_of(e.v("z")), e.n(4))),
        check(e.eq(b_or(e.v("z"), -3), e.n(-3))),
        # through a function
        check(e.eq(value_of(e.call(bump, e.v("x"))), e.n(11))),
        check(e.eq(value_of(e.call(bump, e.v("y"))), e.n(-1))),
        check(e.eq(value_of(e.call(bump, e.v("z"))), e.n(3))),
        # assigned over, each variant in turn
        e.mb.set(e.v("x"), a()),
        check(e.eq(value_of(e.v("x")), e.n(-1))),
        e.mb.set(e.v("x"), c(7, 8)),
        check(e.eq(value_of(e.v("x")), e.n(8))),
        e.mb.set(e.v("x"), b(e.n(9))),
        check(e.eq(value_of(e.v("x")), e.n(9))),
        # returned through a labeled block
        e.let("w", e.mb.labeled("w", e.seq(e.mb.return_to("w", e.call(bump, b(e.n(20))))))),
        check(e.eq(value_of(e.v("w")), e.n(21))),
        *_layout_checks(e, lo, check),
    ]


def _layout_checks(e, lo, check):
    """Every variant of the layout union made and read back component by component, bound and through `lay_id`;
    matched for the next variant it takes the fallback."""

    def miss(t_):
        return -1.5 if t_ == "lay_f64" else -1

    def comp(u, key, i, t_):
        return e.match_of(u, "v", e.mb.as_(e.n(miss(t_)), lo(t_)), e.p(key, e.mb.field(e.v("v"), e.n(i))))

    out = []
    for vi, (key, parts) in enumerate(LAYOUT):
        name = "lay_v" + key
        out.append(e.let(name, e.call(lo("lay_" + key), e.tup(*[e.mb.as_(e.n(v), lo(t_)) for v, t_ in parts]))))
        for u in [e.v(name), e.call(lo("lay_id"), e.v(name))]:
            for i, (v, t_) in enumerate(parts):
                out.append(check(e.eq(comp(u, key, i, t_), e.n(v))))
        other, other_parts = LAYOUT[(vi + 1) % len(LAYOUT)]
        t0 = other_parts[0][1]
        out.append(check(e.eq(comp(e.v(name), other, 0, t0), e.n(miss(t0)))))
    return out


def _bump_body(e, lo):
    """bump(u): b(v + 1) for b(v), c((y, x)) for c((x, y)), a for a."""
    return e.match_of(
        e.v("u"),
        "v",
        None,
        e.p("a", e.call(lo("u_a"), e.tup())),
        e.p("b", e.call(lo("u_b"), e.mb.operator_add(e.v("v"), e.n(1)))),
        e.p(
            "c",
            e.call(
                lo("u_c"),
                e.tup(e.mb.field(e.v("v"), e.n(1)), e.mb.field(e.v("v"), e.n(0))),
            ),
        ),
    )


def _owned(e, lo, check, malloc, mode):
    def cell():
        return tm.ptr_at(e, tm.conv(e, lo("ptr_cast"), e.call(lo("count"), e.tup()), lo("t_pi32")), e.n(0))

    def blk(ctor):
        return e.call(lo(ctor), e.mb.as_(malloc(), lo("blk_own")))

    def drop(o):
        return e.call(e.fld(o, "drop"), e.tup())

    def eat_case(name):
        return e.seq(e.let(name, e.call(lo("eat_blk"), e.v("x"))))

    def yield_of(o):
        """`yield_at` the bound union `o`."""
        return yield_at(e.v(o))

    def yield_at(place):
        """The payload of the union at `place` (holding a block) matched through its shared borrow and yielded out of
        the arm: a borrow of the place (`empty` traps)."""
        return e.match_of(
            e.mb.as_(place, lo("ou_ref")),
            "x",
            None,
            e.p("blk", e.v("x")),
            e.p("empty", e.call(e.lower(e.fld(e.v("llvm"), "trap")), e.tup())),
        )

    def yielded(name, o):
        """`yield_of(o)` bound as `name`."""
        return e.let(name, yield_of(o))

    n = OWNED_DESTROYS
    out = owned_checks(e, lo, check, malloc, "ou_blk", "ou_empty", "blk", "empty") + [
        # a bound value matched through a shared borrow in a function (`ou_tag`): read in place, nothing moves or
        # drops; the value drops with its scope
        e.seq(
            e.let("o6", blk("ou_blk")),
            check(e.eq(e.call(lo("ou_tag"), e.v("o6")), e.n(1))),
            check(e.eq(cell(), e.n(n))),
        ),
        check(e.eq(cell(), e.n(n + 1))),
        # the payload yielded out of a match through a shared borrow is used after the match (`blk_live`); nothing
        # moves or drops until the value's scope ends
        e.seq(
            e.let("o7", blk("ou_blk")),
            yielded("h7", "o7"),
            check(e.eq(e.call(lo("blk_live"), e.v("h7")), e.n(1))),
            check(e.eq(cell(), e.n(n + 1))),
        ),
        check(e.eq(cell(), e.n(n + 2))),
        # the yielded payload passed straight to a call
        e.seq(
            e.let("o8", blk("ou_blk")),
            check(e.eq(e.call(lo("blk_live"), yield_of("o8")), e.n(1))),
            check(e.eq(cell(), e.n(n + 2))),
        ),
        check(e.eq(cell(), e.n(n + 3))),
        # the yielded payload put in a tuple literal, the tuple bound, its element used
        e.seq(
            e.let("o9", blk("ou_blk")),
            e.let("t9", e.tup(yield_of("o9"), e.mb.as_(e.n(1), lo("t_i32")))),
            check(e.eq(e.call(lo("blk_live"), e.mb.field(e.v("t9"), e.n(0))), e.n(1))),
            check(e.eq(cell(), e.n(n + 3))),
        ),
        check(e.eq(cell(), e.n(n + 4))),
        # matched through a shared borrow of a field of a bound tuple: the payload yielded bound, passed to a call,
        # put in a tuple
        e.seq(
            e.let("r10", e.tup(blk("ou_blk"), e.mb.as_(e.n(1), lo("t_i32")))),
            e.let("h10", yield_at(e.mb.field(e.v("r10"), e.n(0)))),
            check(e.eq(e.call(lo("blk_live"), e.v("h10")), e.n(1))),
            check(e.eq(e.call(lo("blk_live"), yield_at(e.mb.field(e.v("r10"), e.n(0)))), e.n(1))),
            e.let("t10", e.tup(yield_at(e.mb.field(e.v("r10"), e.n(0))), e.mb.as_(e.n(1), lo("t_i32")))),
            e.let("u10", e.mb.field(e.v("t10"), e.n(0))),
            check(e.eq(e.call(lo("blk_live"), e.v("u10")), e.n(1))),
            # used in a loop and past a branch that traps (the bindings fork and merge)
            e.let("i10", e.mb.as_(e.n(0), lo("t_i32"))),
            e.let("k10", e.mb.as_(e.n(0), lo("t_i32"))),
            e.mb.labeled(
                "l10",
                e.foreach(
                    e.lower(e.fld(e.v("llvm"), "loop")),
                    "_",
                    e.seq(
                        e.if_only(e.not_(e.mb.operator_lt(e.v("i10"), e.n(3))), e.mb.return_label("l10")),
                        e.mb.set(e.v("k10"), e.mb.operator_add(e.v("k10"), e.call(lo("blk_live"), e.v("u10")))),
                        e.if_only(e.eq(e.v("k10"), e.n(0)), e.call(e.lower(e.fld(e.v("llvm"), "trap")), e.tup())),
                        e.mb.set(e.v("i10"), e.mb.operator_add(e.v("i10"), e.n(1))),
                    ),
                ),
            ),
            check(e.eq(e.v("k10"), e.n(3))),
            # after a plain value in a tuple
            e.let("t11", e.tup(e.mb.as_(e.n(1), lo("t_i32")), yield_at(e.mb.field(e.v("r10"), e.n(0))))),
            e.let("u11", e.mb.field(e.v("t11"), e.n(1))),
            check(e.eq(e.call(lo("blk_live"), e.v("u11")), e.n(1))),
            check(e.eq(cell(), e.n(n + 4))),
        ),
        check(e.eq(cell(), e.n(n + 5))),
    ]
    if mode == APP:
        return out

    def moved_by_match(o):
        return e.match_of(e.v(o), "x", None, e.p("blk", eat_case("rb")), e.p("empty", e.seq()))

    bad = {
        ERR_DROP_BORROWED: [
            e.let("rb", e.mb.as_(e.v("ob"), lo("ou_ref"))),
            drop(e.v("ob")),
            e.let("tb", e.call(lo("ou_tag"), e.v("rb"))),
        ],
        ERR_DROP_USE: [
            drop(e.v("ob")),
            e.let(
                "tb",
                e.match_of(
                    e.v("ob"),
                    "x",
                    None,
                    e.p("blk", e.mb.as_(e.n(1), lo("t_i32"))),
                    e.p("empty", e.mb.as_(e.n(0), lo("t_i32"))),
                ),
            ),
        ],
        ERR_IF_MOVED: [e.if_only(e.eq(cell(), e.n(0)), e.seq(moved_by_match("ob")))],
        ERR_TAKE_MOVED: [moved_by_match("ob"), e.let("tb", e.call(lo("eat_own"), e.v("ob")))],
        ERR_BORROW_MOVED: [moved_by_match("ob"), e.let("tb", e.call(lo("ou_tag"), e.v("ob")))],
        ERR_YIELD_DROP: [yielded("hb", "ob"), drop(e.v("ob")), e.let("tb", e.call(lo("blk_live"), e.v("hb")))],
        ERR_YIELD_MOVE: [
            yielded("hb", "ob"),
            e.let("ub", e.call(lo("eat_own"), e.v("ob"))),
            e.let("tb", e.call(lo("blk_live"), e.v("hb"))),
        ],
        ERR_CAST_MOVE: [
            e.let(
                "tb",
                e.call(
                    lo("ou_mut_eat"),
                    e.tup(e.mb.as_(e.v("ob"), lo("ou_mut")), e.call(e.fld(e.v("ob"), "move"), e.tup())),
                ),
            ),
        ],
    }[mode]
    return out + [e.seq(e.let("ob", blk("ou_blk")), *bad)]


def _union(e, top, bind, names, payloads):
    """Declares and implements the union `bind` of `names` (a tuple) with `payloads` ((name, type expression)
    pairs): binds `<bind>_t` (the type) and `<bind>_<name>` (each constructor)."""
    top.append(
        e.let(
            bind + "_d",
            e.call(e.fld(e.v("union"), "declare"), e.tup(*[e.s(n) for n in names])),
        )
    )
    top.append(
        e.let(
            bind,
            e.call(
                e.fld(e.v("union"), "impl"),
                e.rec(
                    e.p("union", e.fld(e.v(bind + "_d"), "raw")),
                    e.p("payloads", e.rec(*[e.p(n, t) for n, t in payloads])),
                ),
            ),
        )
    )
    top.append(e.let(bind + "_t", e.fld(e.v(bind), "type")))
    for n in names:
        top.append(e.let(bind + "_" + n, e.call_m(e.fld(e.v(bind), "make"), "get", e.s(n))))


def _union_lets(e, top, lib):
    """Binds the union type `u_t` of `{a: unit, b: i32, c: (i32, i32)}` and its constructors `u_a`, `u_b`, `u_c`."""
    top.append(
        e.let(
            "pair_t",
            e.call(e.fld(e.v(lib), "tuple"), e.tup(e.v("t_i32"), e.v("t_i32"))),
        )
    )
    _union(
        e,
        top,
        "u",
        ("a", "b", "c"),
        [("a", e.fld(e.v(lib), "unit")), ("b", e.v("t_i32")), ("c", e.v("pair_t"))],
    )
    # the layout union `lay_t` and `lay_id`, its identity function
    for n in ["i64", "f64"]:
        top.append(e.let("lay_" + n, e.fld(e.v(lib), n)))
    payloads = []
    for key, parts in LAYOUT:
        top.append(e.let("lay_" + key + "_t", e.call(e.fld(e.v(lib), "tuple"), e.tup(*[e.v(t_) for _, t_ in parts]))))
        payloads.append((key, e.v("lay_" + key + "_t")))
    _union(e, top, "lay", tuple(k for k, _ in LAYOUT), payloads)
    top.append(typed_func_dep(e, e.v(lib), "lay_id", ["u"], ["lay_t"], "lay_t", e.seq(e.ret(e.v("u")))))


def _owned_union_lets(e, top, lib):
    """Top-level statements: the union of an owned block or nothing (from the lowered block type: a type made at
    runtime, so `impl` takes its host-runtime twin), its constructors and consumers (`eat_lets`); a union over
    an llvm array (a type with no zero: the storage holds a payload whole, so a payload needs none)."""
    _union(
        e,
        top,
        "ou",
        ("empty", "blk"),
        [("empty", e.fld(e.v(lib), "unit")), ("blk", e.v("blk_type"))],
    )
    eat_lets(e, top, lib, "ou_t")
    arr = e.call(e.fld(e.v(lib), "array"), e.rec(e.p("elem", e.v("t_i32")), e.p("count", e.n(2))))
    _union(e, top, "zu", ("a",), [("a", arr)])
    top.append(e.let("ou_ref", e.fld(e.v("ou"), "ref")))
    top.append(e.let("ou_mut", e.fld(e.v("ou"), "mut")))
    top.append(e.let("blk_ref", e.fld(e.v("blk"), "ref")))
    # 1 for a block taken by shared borrow (a use of the borrow)
    top.append(
        typed_func_dep(
            e, e.v(lib), "blk_live", ["b"], ["blk_ref"], "t_i32", e.seq(e.ret(e.mb.as_(e.n(1), e.lower(e.v("t_i32")))))
        )
    )
    # a union taken by mutable borrow beside one taken whole (which drops at the end): 1
    top.append(
        typed_func_dep(
            e,
            e.v(lib),
            "ou_mut_eat",
            ["m", "w"],
            ["ou_mut", "ou_t"],
            "t_i32",
            e.seq(e.ret(e.mb.as_(e.n(1), e.lower(e.v("t_i32"))))),
        )
    )
    # the tag of a union taken by shared borrow: 1 for the block, 0 for nothing
    top.append(
        typed_func_dep(
            e,
            e.v(lib),
            "ou_tag",
            ["s"],
            ["ou_ref"],
            "t_i32",
            e.seq(
                e.match_of(
                    e.v("s"),
                    "x",
                    None,
                    e.p("blk", e.ret(e.mb.as_(e.n(1), e.lower(e.v("t_i32"))))),
                    e.p("empty", e.ret(e.mb.as_(e.n(0), e.lower(e.v("t_i32"))))),
                )
            ),
        )
    )


def module(e, mode=APP):
    return app_module(
        e,
        "union",
        _union_lets,
        _owned_union_lets,
        ("bump", "u", "u_t", _bump_body),
        _checks,
        lambda e_, lo, check, malloc: _owned(e_, lo, check, malloc, mode),
    )
