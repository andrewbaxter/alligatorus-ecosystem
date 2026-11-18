"""record-test.atz: an llvm app exercising record-llvm.atz: a record
of an i32, an f64, an owned block (destroyed with the record, counted into a cell), an (i32, i32) pair and an
(f64, i32) tuple, read and assigned through its field places, an empty record, a record keyed by other keys, and the
consuming field take (`take((r, key))`) of a record of two owned blocks and an i32: an owned field taken out of a bound
record (the other block dropped at the take, once; the taken one where its binding drops), the i32 taken out of one
(both blocks dropped) and out of a temporary; it exits with its number of failed checks (the platform checks the heap
balance: every record freed).

`err="take_use"` (record-test-err-take-use.atz) uses the record after a take moved it: it must fail to build.
"""

from .. import target_mb as tm

from ..eco_mb import p
from ..target_mb import conv
from . import record
from ..apps import LLVM, AppTest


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


def module(e, err=None):
    app = AppTest(e, LLVM)
    lib = app.lib_v()
    for name in ["void", "f64"]:
        app.prim(name)
    app.ptr("t_pv", "t_void")
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", e.fld(lib, "ptr_cast"))
    app.let("pair_t", e.call(e.fld(lib, "tuple"), e.tup(e.v("t_i32"), e.v("t_i32"))))
    app.let("q_t", e.call(e.fld(lib, "tuple"), e.tup(e.v("t_f64"), e.v("t_i32"))))
    app.fn_type("unary_t", ["t_pv"], "t_void")
    for name in ["counter_cell", "b_cell"]:
        app.block(name, "t_i32", 4)
    check = app.lower()
    top = app.top
    lo = app.lo

    def cell(ptr):
        return tm.ptr_at(e, conv(e, lo("ptr_cast"), ptr, lo("t_pi32")), e.n(0))

    def block(name):
        """The static block `name` as a `ptr(void)`."""
        blk = e.call(lo(name), e.tup())
        return conv(e, lo("ptr_cast"), blk, lo("t_pv"))

    counter = cell(block("counter_cell"))
    top.append(
        e.let(
            "blk_destroy",
            e.call(
                e.fld(lib, "func_dep"),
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
    top.append(e.let("destructor", e.import_local("destructor", "destructor-sys.atz")))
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

    # The record types.
    top.append(e.let("record", e.import_local("record", record.FILE)))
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
    top.append(e.let("r_new", e.fld(e.v("r"), "new")))
    # two owned blocks and an i32: the consuming take
    top.append(
        e.let(
            "tr",
            e.call(
                e.fld(e.v("record"), "type"),
                e.rec(p("fields", e.rec(p("k", e.v("blk_t")), p("s", e.v("blk_t")), p("n", e.v("t_i32"))))),
            ),
        )
    )
    top.append(e.let("tr_new", e.fld(e.v("tr"), "new")))
    top.append(e.let("tr_take", e.fld(e.v("tr"), "take")))
    top.append(e.let("empty", e.call(e.fld(e.v("record"), "type"), e.rec(p("fields", e.rec())))))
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
    top.append(e.let("kr_new", e.fld(e.v("kr"), "new")))

    def bcell(name):
        return tm.ptr_at(e, conv(e, lo("ptr_cast"), e.call(lo(name), e.tup()), lo("t_pi32")), e.n(0))

    def fld(v, name):
        return e.fld(e.v(v), name)

    def pair(a, b):
        return e.mb.as_(e.tup(e.n(a), e.n(b)), lo("pair_t"))

    def counted(n):
        return check(e.eq(bcell("counter_cell"), e.n(n)))

    def tr_of(n):
        return e.call(
            lo("tr_new"),
            e.rec(
                p("k", e.mb.as_(block("b_cell"), lo("blk_own"))),
                p("s", e.mb.as_(block("b_cell"), lo("blk_own"))),
                p("n", e.n(n)),
            ),
        )

    def take(r, key):
        return e.call(lo("tr_take"), e.tup(r, e.s(key)))

    if err == "take_use":
        return app.finish(
            [e.seq(e.let("t", tr_of(5)), e.let("kk", take(e.v("t"), "k")), check(e.eq(fld("t", "n"), e.n(5))))]
        )
    assert err is None, err
    takes = [
        e.mb.set(bcell("counter_cell"), e.n(0)),
        # an owned field taken out of a bound record: the other block drops at the take, the taken one with `kk`
        e.seq(
            e.let("t", tr_of(5)),
            e.let("kk", take(e.v("t"), "k")),
            counted(1),
            check(
                e.eq(
                    tm.ptr_at(
                        e,
                        conv(
                            e,
                            lo("ptr_cast"),
                            tm.sys_raw(e, e.v("kk"), e.lower(e.fld(e.v("destructor"), "raw_key"))),
                            lo("t_pi32"),
                        ),
                        e.n(0),
                    ),
                    e.n(7),
                )
            ),
        ),
        counted(2),
        # a plain field taken: both blocks drop at the take
        e.seq(e.let("t", tr_of(6)), e.let("nn", take(e.v("t"), "n")), counted(4), check(e.eq(e.v("nn"), e.n(6)))),
        counted(4),
        # out of a temporary
        check(e.eq(take(tr_of(8), "n"), e.n(8))),
        counted(6),
    ]
    return app.finish(
        [
            e.mb.set(bcell("counter_cell"), e.n(0)),
            e.mb.set(bcell("b_cell"), e.n(7)),
            e.seq(
                e.let(
                    "b",
                    e.mb.as_(
                        block("b_cell"),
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
                # the owned field's raw block (a reference to an owned field is not its plain under): the block's cell
                check(
                    e.eq(
                        tm.ptr_at(
                            e,
                            conv(
                                e,
                                lo("ptr_cast"),
                                tm.sys_raw(e, fld("r", "b"), e.lower(e.fld(e.v("destructor"), "raw_key"))),
                                lo("t_pi32"),
                            ),
                            e.n(0),
                        ),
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
            *takes,
        ],
    )
