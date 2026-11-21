"""leveled-loop-test-llvm.atz: an llvm app binding a heap block (destructor.atz), a level 0 reference to it
(lifetimes.atz) and, in each round of a loop a branch leaves, a record at level 1 holding the block as a level 0
reference (destructor.leveled). The block's binding takes its id from the borrow tracker and the reference's from the
set, and here they are the same number: their forks at the branch must still be told apart (one branch's forks join
one generation). Its exit status is 0. ERR_STRUCT_FLOOR and ERR_ARR_FLOOR own a named llvm struct value `{b: L0, x}`
and an llvm array value of `L0` (loaded from heap memory: such values are not made from runtime parts) as plain owned
bindings, which must fail to compile (the type holds a level 0 reference: its binding must be leveled above it; the
struct's and the array's parts answer for it, values.atz's `parts_i`). The app also reads a field of an owned record
`{x}` through a level 0 reference to it; ERR_SET (leveled-test-err-set-llvm.atz) assigns that field through the
reference, which must fail to compile (a level reference is a shared borrow of its owner: nothing is assigned
through it)."""

from ..llvm.kit import Kit
from ..eco_mb import p
from . import destructor
from ..root_mode import APP, platform_let, root_mode_finish

INLINE = "inline"
ERR_STRUCT_FLOOR = "err_struct_floor"
ERR_ARR_FLOOR = "err_arr_floor"
ERR_SET = "err_set"
FLOORS = (ERR_STRUCT_FLOOR, ERR_ARR_FLOOR)


def module(e, mode=INLINE):
    k = Kit(e)
    top = []
    k.bind(top)
    v = e.v
    top.append(e.let("ll", e.call(k.llvm("new"), e.tup())))
    top.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    top.append(e.let("lifetimes", e.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(e.let("lt", e.call(e.fld(v("lifetimes"), "set"), e.rec(p("name", e.s("lt")), p("count", e.n(2))))))
    top.append(
        e.let(
            "L0",
            e.call(e.fld(v("lifetimes"), "at"), e.rec(p("set", v("lt")), p("index", e.n(0)), p("under", v("t_pv")))),
        )
    )
    top.append(
        e.let(
            "blk_r",
            e.call(
                e.fld(v("destructor"), "type"),
                e.rec(p("under", v("t_pv")), p("destroy", e.stage(k.lib("c", "free", v("self"))))),
            ),
        )
    )
    top.append(e.let("own_blk", e.fld(v("blk_r"), "own")))
    k.dep(top, "noop", ["x"], ["t_i32"], "t_void", k.ret())
    top.append(e.let("rec_t", e.call(k.llvm("record"), e.rec(p("b", v("L0")), p("x", v("t_i32"))))))
    top.append(
        e.let(
            "rec_r",
            e.call(
                e.fld(v("destructor"), "type"),
                e.rec(p("under", v("rec_t")), p("destroy", e.stage(k.call("noop", e.fld(v("self"), "x"))))),
            ),
        )
    )
    top.append(e.let("rec_own", e.fld(v("rec_r"), "own")))
    top.append(
        e.let(
            "rec_l1",
            e.fld(
                e.call(
                    e.fld(v("destructor"), "leveled"),
                    e.rec(p("type", e.fld(v("rec_r"), "type")), p("set", v("lt")), p("level", e.n(1))),
                ),
                "type",
            ),
        )
    )
    # an owned record `{x}` and a level 0 reference type to it
    top.append(e.let("cell_t", e.call(k.llvm("record"), e.rec(p("x", v("t_i32"))))))
    top.append(
        e.let(
            "cell_r",
            e.call(
                e.fld(v("destructor"), "type"),
                e.rec(p("under", v("cell_t")), p("destroy", e.stage(k.call("noop", e.fld(v("self"), "x"))))),
            ),
        )
    )
    top.append(e.let("own_cell", e.fld(v("cell_r"), "own")))
    top.append(
        e.let(
            "L0c",
            e.call(e.fld(v("lifetimes"), "at"), e.rec(p("set", v("lt")), p("index", e.n(0)), p("under", v("cell_t")))),
        )
    )
    top.append(e.let("main_fn_t", k.fn_t([], "t_i32")))
    held = e.mb.as_(
        e.mb.as_(e.rec(p("b", e.mb.as_(v("a"), k.lo("L0"))), p("x", v("i"))), k.lo("rec_own")), k.lo("rec_l1")
    )
    if mode in FLOORS:
        # a type holding the level 0 reference, as a plain owned type: no binding of it is allowed
        if mode == ERR_STRUCT_FLOOR:
            top.append(e.let("fl_t", k.struct_t("fl", [("b", "L0"), ("x", "t_i32")])))
        else:
            top.append(e.let("fl_t", e.call(k.llvm("array"), e.rec(p("elem", v("L0")), p("count", e.n(2))))))
        top.append(e.let("p_fl_t", k.ptr_t("fl_t")))
        top.append(
            e.let(
                "fl_r",
                e.call(
                    e.fld(v("destructor"), "type"),
                    e.rec(p("under", v("fl_t")), p("destroy", e.stage(k.call("noop", k.num(0, "t_i32"))))),
                ),
            )
        )
        top.append(e.let("own_fl", e.fld(v("fl_r"), "own")))

    def fresh():
        return e.mb.as_(k.lib("c", "malloc", k.num(8, "t_usize")), k.lo("own_blk"))

    if mode in FLOORS:
        body = e.seq(
            e.let("pf", k.cast(k.lib("c", "malloc", k.num(32, "t_usize")), "p_fl_t")),
            e.let("fv", e.mb.as_(k.at(v("pf")), k.lo("own_fl"))),
            e.ret(k.num(0, "t_i32")),
        )
    elif mode == ERR_SET:
        body = e.seq(*_cell_ref(e, k), k.set(e.fld(v("rc"), "x"), k.num(2, "t_i32")), e.ret(k.num(0, "t_i32")))
    else:
        body = _loop_body(e, k, held, fresh)
    top.append(platform_let(e))
    top.append(
        e.let(
            "main",
            e.call(
                e.fld(e.v("platform"), "main_fn"),
                e.rec(
                    p("mod", v("ll")),
                    p("params", e.tup()),
                    p("ty", v("main_fn_t")),
                    p("body", e.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, e, e.v("platform"), v("ll")))
    return top


def _loop_body(e, k, held, fresh):
    """`main`'s body: the block bound with a level 0 reference to it, then in each of three rounds the held value
    bound, the round's bindings dropping at its end."""
    v = e.v
    return e.seq(
        *_cell_ref(e, k),
        e.if_only(k.ne(e.fld(v("rc"), "x"), e.n(1)), e.ret(k.num(1, "t_i32"))),
        e.let("a", fresh()),
        e.let("ra", e.mb.as_(v("a"), k.lo("L0"))),
        e.let("i", k.num(0, "t_i32")),
        k.loop(
            "rounds",
            e.let("r", held),
            k.if_(k.ge(v("i"), e.n(3)), k.brk("rounds")),
            k.set(v("i"), k.add(v("i"), e.n(1))),
        ),
        e.ret(k.num(0, "t_i32")),
    )


def _cell_ref(e, k):
    """Statements binding an owned record `w` (`{x: 1}`) and `rc`, a level 0 reference to it."""
    v = e.v
    return [
        e.let("w", e.mb.as_(e.mb.as_(e.rec(p("x", k.num(1, "t_i32"))), k.lo("cell_t")), k.lo("own_cell"))),
        e.let("rc", e.mb.as_(v("w"), k.lo("L0c"))),
    ]
