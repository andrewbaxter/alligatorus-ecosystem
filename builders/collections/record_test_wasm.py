"""record-test-wasm.atz: a WASI app exercising record-wasm.atz: a record of an i32, an f64, an owned block
(destroyed with the record, counted into a cell), an (i32, i32) pair and an (f64, i32) tuple, read and assigned
through its field places, an empty record; its exit status has a bit per failed check.
"""

from .. import target_mb as tm

from ..eco_mb import p
from ..memory import destructor
from ..target_mb import conv
from . import record_wasm
from ..apps import fails_check, wasi_finish, wasi_proc_exit, wasi_setup

TYPES = [
    "m",
    "proc_exit_fn_t",
    "start_fn_t",
    "t_i32",
    "t_u32",
    "t_void",
    "t_f64",
    "t_pv",
    "t_pi32",
    "pair_t",
    "q_t",
]
CELLS = ["counter_cell", "b_cell"]
DEPS = ["blk_destroy"]
DECLARED = ["blk_t", "blk_own"]
MADE = ["r_own", "r_new", "empty_own", "empty_new", "kr_own", "kr_new"]


def _keys(e, staged):
    """The non-string field keys: an integer, a boolean, a record and a unique (a builtin's; lowered into staged
    code, which has no builtins in scope)."""
    uniq = e.mb.eval_aspect_drop_dynamic_id()
    return [
        e.n(3),
        e.b(True),
        e.mb.record([(e.s("a"), e.n(1))]),
        e.lower(uniq) if staged else uniq,
    ]


def module(e):
    # Level one: the types, the cells, the destroy function and the owned block type.
    top = []
    wasi_setup(e, top)
    top.append(e.let("destructor", e.import_local("destructor", destructor.FILE)))
    top.append(e.let("ptr_cast", e.fld(e.v("wasm"), "ptr_cast")))
    top.append(e.let("t_pi32", e.call(e.fld(e.v("wasm"), "ptr"), e.v("t_i32"))))
    top.append(
        e.let(
            "pair_t",
            e.call(e.fld(e.v("wasm"), "tuple"), e.tup(e.v("t_i32"), e.v("t_i32"))),
        )
    )
    top.append(
        e.let(
            "q_t",
            e.call(e.fld(e.v("wasm"), "tuple"), e.tup(e.v("t_f64"), e.v("t_i32"))),
        )
    )

    def fn_t(params, ret):
        return e.call(
            e.fld(e.v("wasm"), "fn"),
            e.rec(p("params", e.tup(*[e.v(n) for n in params])), p("ret", e.v(ret))),
        )

    top.append(e.let("start_fn_t", fn_t([], "t_void")))
    top.append(e.let("unary_t", fn_t(["t_pv"], "t_void")))
    for name in CELLS:
        top.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v("wasm"), "alloc_dep"),
                    e.rec(p("name", e.s(name)), p("size", e.n(4))),
                ),
            )
        )

    def cell(ptr):
        return tm.ptr_at(e, conv(e, e.lower(e.v("ptr_cast")), ptr, e.lower(e.v("t_pi32"))), e.n(0))

    def block(name):
        return e.mb.as_(e.call(e.lower(e.v(name)), e.tup()), e.lower(e.v("t_pv")))

    counter = cell(block("counter_cell"))
    top.append(
        e.let(
            "blk_destroy",
            e.call(
                e.fld(e.v("wasm"), "func_dep"),
                e.rec(
                    p("name", e.s("blk_destroy")),
                    p("params", e.tup(e.s("v"))),
                    p("ty", e.v("unary_t")),
                    p(
                        "body",
                        e.stage(e.seq(e.mb.set(counter, e.mb.operator_add(counter, e.n(1))))),
                    ),
                ),
            ),
        )
    )
    top.append(
        e.let(
            "blk_r",
            e.call(
                e.fld(e.v("destructor"), "type"),
                e.rec(
                    p("under", e.v("t_pv")),
                    p(
                        "destroy",
                        e.stage(e.call(e.lower(e.v("blk_destroy")), e.v("self"))),
                    ),
                ),
            ),
        )
    )
    top.append(e.let("blk_t", e.fld(e.v("blk_r"), "type")))
    top.append(e.let("blk_own", e.fld(e.v("blk_r"), "own")))

    # Level two: the record types.
    top.append(e.let("record", e.import_local("record", record_wasm.FILE)))
    top.append(
        e.let(
            "r",
            e.call(
                e.fld(e.v("record"), "type"),
                e.rec(
                    p(
                        "fields",
                        e.rec(
                            p("n", e.v("t_i32")),
                            p("x", e.v("t_f64")),
                            p("b", e.v("blk_t")),
                            p("p", e.v("pair_t")),
                            p("q", e.v("q_t")),
                        ),
                    )
                ),
            ),
        )
    )
    top.append(e.let("r_own", e.fld(e.v("r"), "own")))
    top.append(e.let("r_new", e.fld(e.v("r"), "new")))
    top.append(e.let("empty", e.call(e.fld(e.v("record"), "type"), e.rec(p("fields", e.rec())))))
    top.append(e.let("empty_own", e.fld(e.v("empty"), "own")))
    top.append(e.let("empty_new", e.fld(e.v("empty"), "new")))
    # a record whose fields are keyed by an integer, a boolean, a record and a unique
    top.append(
        e.let(
            "kr",
            e.call(
                e.fld(e.v("record"), "type"),
                e.rec(p("fields", e.mb.record([(k, e.v("t_i32")) for k in _keys(e, False)]))),
            ),
        )
    )
    top.append(e.let("kr_own", e.fld(e.v("kr"), "own")))
    top.append(e.let("kr_new", e.fld(e.v("kr"), "new")))

    top.append(e.let("ptr_cast", e.fld(e.v("wasm"), "ptr_cast")))
    wasi_proc_exit(e, top)

    def lo(name):
        return e.lower(e.v(name))

    check = fails_check(e)

    def bcell(name):
        return tm.ptr_at(e, conv(e, lo("ptr_cast"), e.call(lo(name), e.tup()), lo("t_pi32")), e.n(0))

    def fld(v, name):
        return e.fld(e.v(v), name)

    def pair(a, b):
        return e.mb.as_(e.tup(e.n(a), e.n(b)), lo("pair_t"))

    wasi_finish(
        e,
        top,
        lo,
        [
            e.mb.set(bcell("counter_cell"), e.n(0)),
            e.mb.set(bcell("b_cell"), e.n(7)),
            e.seq(
                e.let(
                    "b",
                    e.mb.as_(
                        e.mb.as_(e.call(lo("b_cell"), e.tup()), lo("t_pv")),
                        lo("blk_own"),
                    ),
                ),
                e.let(
                    "r",
                    e.call(
                        lo("r_new"),
                        e.rec(
                            p("n", e.n(3)),
                            p("x", e.mb.as_(e.n(2.5), lo("t_f64"))),
                            p("b", e.call(e.fld(e.v("b"), "move"), e.tup())),
                            p("p", pair(1, 2)),
                            p(
                                "q",
                                e.mb.as_(
                                    e.tup(e.mb.as_(e.n(0.5), lo("t_f64")), e.n(9)),
                                    lo("q_t"),
                                ),
                            ),
                        ),
                    ),
                ),
                check(e.eq(fld("r", "n"), e.n(3))),
                check(e.eq(fld("r", "x"), e.n(2.5))),
                # the owned field reads as its under: the block's cell
                check(
                    e.eq(
                        tm.ptr_at(e, conv(e, lo("ptr_cast"), fld("r", "b"), lo("t_pi32")), e.n(0)),
                        e.n(7),
                    )
                ),
                e.mb.set(fld("r", "n"), e.mb.operator_add(fld("r", "n"), e.n(4))),
                e.mb.set(fld("r", "x"), e.mb.operator_mul(fld("r", "x"), e.n(2))),
                check(e.eq(fld("r", "n"), e.n(7))),
                check(e.eq(fld("r", "x"), e.n(5))),
                # tuple fields: read by component, assigned whole, without disturbing their neighbours
                check(e.eq(e.mb.field(fld("r", "p"), e.n(0)), e.n(1))),
                check(e.eq(e.mb.field(fld("r", "p"), e.n(1)), e.n(2))),
                check(e.eq(e.mb.field(fld("r", "q"), e.n(0)), e.n(0.5))),
                check(e.eq(e.mb.field(fld("r", "q"), e.n(1)), e.n(9))),
                e.mb.set(fld("r", "p"), pair(5, 6)),
                check(e.eq(e.mb.field(fld("r", "p"), e.n(0)), e.n(5))),
                check(e.eq(e.mb.field(fld("r", "p"), e.n(1)), e.n(6))),
                check(e.eq(fld("r", "n"), e.n(7))),
                check(e.eq(fld("r", "x"), e.n(5))),
                check(e.eq(e.mb.field(fld("r", "q"), e.n(1)), e.n(9))),
                e.let("z", e.call(lo("empty_new"), e.rec())),
                # fields keyed by other kinds of keys: made, read and assigned by those keys
                e.let(
                    "kv",
                    e.call(lo("kr_new"), e.mb.record([(k, e.n(10 * (i + 1))) for i, k in enumerate(_keys(e, True))])),
                ),
                *[check(e.eq(e.mb.field(e.v("kv"), k), e.n(10 * (i + 1)))) for i, k in enumerate(_keys(e, True))],
                e.mb.set(e.mb.field(e.v("kv"), _keys(e, True)[0]), e.n(5)),
                check(e.eq(e.mb.field(e.v("kv"), _keys(e, True)[0]), e.n(5))),
                check(e.eq(e.mb.field(e.v("kv"), _keys(e, True)[3]), e.n(40))),
                # nothing destroyed while r lives
                check(e.eq(bcell("counter_cell"), e.n(0))),
            ),
            check(e.eq(bcell("counter_cell"), e.n(1))),
        ],
    )
    return top
