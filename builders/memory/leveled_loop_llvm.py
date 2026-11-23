"""leveled-loop-test.atz: an llvm app binding a heap block (destructor.atz), a level 0 reference to it
(lifetimes.atz) and, in each round of a loop a branch leaves, a record at level 1 holding the block as a level 0
reference (destructor.leveled). The block's binding is a root in the borrow tracker and the record's binding holds
the level; their forks at the branch must still be told apart (each binding merges its own forks). Its exit status
is 0. ERR_STRUCT_FLOOR and ERR_ARR_FLOOR own a named llvm struct value `{b: L0, x}`
and an llvm array value of `L0` (loaded from heap memory: such values are not made from runtime parts) as plain owned
bindings, which must fail to compile (the type holds a level 0 reference: its binding must be leveled above it; the
struct's and the array's parts answer for it, values.atz's `parts_i`). The app also reads a field of an owned record
`{x}` through a level 0 reference to it; ERR_SET (leveled-test-err-set.atz) assigns that field through the
reference, which must fail to compile (a level reference is a shared borrow of its owner: nothing is assigned
through it)."""

from ..llvm.kit import Kit
from ..eco_mb import entry
from . import destructor
from ..root_mode import APP, platform_let, root_mode_finish

INLINE = "inline"
ERR_STRUCT_FLOOR = "err_struct_floor"
ERR_ARR_FLOOR = "err_arr_floor"
ERR_SET = "err_set"
FLOORS = (ERR_STRUCT_FLOOR, ERR_ARR_FLOOR)


def module(builder, mode=INLINE):
    k = Kit(builder)
    top = []
    k.bind(top)
    v = builder.use
    top.append(builder.let("ll", builder.call(k.llvm("new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(
        builder.let(
            "lt",
            builder.call(
                builder.field(v("lifetimes"), "set"),
                builder.record(entry("name", builder.string("lt")), entry("count", builder.number(2))),
            ),
        )
    )
    top.append(
        builder.let(
            "L0",
            builder.call(
                builder.field(v("lifetimes"), "at"),
                builder.record(entry("set", v("lt")), entry("index", builder.number(0)), entry("under", v("t_pv"))),
            ),
        )
    )
    top.append(
        builder.let(
            "blk_r",
            builder.call(
                builder.field(v("destructor"), "type"),
                builder.record(
                    entry("under", v("t_pv")), entry("destroy", builder.stage(k.lib("c", "free", v("self"))))
                ),
            ),
        )
    )
    top.append(builder.let("own_blk", builder.field(v("blk_r"), "own")))
    k.dep(top, "noop", ["x"], ["t_i32"], "t_void", k.ret())
    top.append(
        builder.let(
            "rec_t", builder.call(k.llvm("record"), builder.record(entry("b", v("L0")), entry("x", v("t_i32"))))
        )
    )
    top.append(
        builder.let(
            "rec_r",
            builder.call(
                builder.field(v("destructor"), "type"),
                builder.record(
                    entry("under", v("rec_t")),
                    entry("destroy", builder.stage(k.call("noop", builder.field(v("self"), "x")))),
                ),
            ),
        )
    )
    top.append(builder.let("rec_own", builder.field(v("rec_r"), "own")))
    top.append(
        builder.let(
            "rec_l1",
            builder.field(
                builder.call(
                    builder.field(v("destructor"), "leveled"),
                    builder.record(
                        entry("type", builder.field(v("rec_r"), "type")),
                        entry("set", v("lt")),
                        entry("level", builder.number(1)),
                    ),
                ),
                "type",
            ),
        )
    )
    # an owned record `{x}` and a level 0 reference type to it
    top.append(builder.let("cell_t", builder.call(k.llvm("record"), builder.record(entry("x", v("t_i32"))))))
    top.append(
        builder.let(
            "cell_r",
            builder.call(
                builder.field(v("destructor"), "type"),
                builder.record(
                    entry("under", v("cell_t")),
                    entry("destroy", builder.stage(k.call("noop", builder.field(v("self"), "x")))),
                ),
            ),
        )
    )
    top.append(builder.let("own_cell", builder.field(v("cell_r"), "own")))
    top.append(
        builder.let(
            "L0c",
            builder.call(
                builder.field(v("lifetimes"), "at"),
                builder.record(entry("set", v("lt")), entry("index", builder.number(0)), entry("under", v("cell_t"))),
            ),
        )
    )
    top.append(builder.let("main_fn_t", k.fn_t([], "t_i32")))
    held = builder.module_builder.as_(
        builder.module_builder.as_(
            builder.record(entry("b", builder.module_builder.as_(v("a"), k.lo("L0"))), entry("x", v("i"))),
            k.lo("rec_own"),
        ),
        k.lo("rec_l1"),
    )
    if mode in FLOORS:
        # a type holding the level 0 reference, as a plain owned type: no binding of it is allowed
        if mode == ERR_STRUCT_FLOOR:
            top.append(builder.let("fl_t", k.struct_t("fl", [("b", "L0"), ("x", "t_i32")])))
        else:
            top.append(
                builder.let(
                    "fl_t",
                    builder.call(
                        k.llvm("array"), builder.record(entry("elem", v("L0")), entry("count", builder.number(2)))
                    ),
                )
            )
        top.append(builder.let("p_fl_t", k.ptr_t("fl_t")))
        top.append(
            builder.let(
                "fl_r",
                builder.call(
                    builder.field(v("destructor"), "type"),
                    builder.record(
                        entry("under", v("fl_t")), entry("destroy", builder.stage(k.call("noop", k.num(0, "t_i32"))))
                    ),
                ),
            )
        )
        top.append(builder.let("own_fl", builder.field(v("fl_r"), "own")))

    def fresh():
        return builder.module_builder.as_(k.lib("c", "malloc", k.num(8, "t_usize")), k.lo("own_blk"))

    if mode in FLOORS:
        body = builder.sequence(
            builder.let("pf", k.cast(k.lib("c", "malloc", k.num(32, "t_usize")), "p_fl_t")),
            builder.let("fv", builder.module_builder.as_(k.at(v("pf")), k.lo("own_fl"))),
            builder.return_(k.num(0, "t_i32")),
        )
    elif mode == ERR_SET:
        body = builder.sequence(
            *_cell_ref(builder, k),
            k.set(builder.field(v("rc"), "x"), k.num(2, "t_i32")),
            builder.return_(k.num(0, "t_i32")),
        )
    else:
        body = _loop_body(builder, k, held, fresh)
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    entry("mod", v("ll")),
                    entry("params", builder.tuple()),
                    entry("ty", v("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), v("ll")))
    return top


def _loop_body(builder, k, held, fresh):
    """`main`'s body: the block bound with a level 0 reference to it, then in each of three rounds the held value
    bound, the round's bindings dropping at its end."""
    v = builder.use
    return builder.sequence(
        *_cell_ref(builder, k),
        builder.if_only(k.ne(builder.field(v("rc"), "x"), builder.number(1)), builder.return_(k.num(1, "t_i32"))),
        builder.let("a", fresh()),
        builder.let("ra", builder.module_builder.as_(v("a"), k.lo("L0"))),
        builder.let("i", k.num(0, "t_i32")),
        k.loop(
            "rounds",
            builder.let("r", held),
            k.if_(k.ge(v("i"), builder.number(3)), k.brk("rounds")),
            k.set(v("i"), k.add(v("i"), builder.number(1))),
        ),
        builder.return_(k.num(0, "t_i32")),
    )


def _cell_ref(builder, k):
    """Statements binding an owned record `w` (`{x: 1}`) and `rc`, a level 0 reference to it."""
    v = builder.use
    return [
        builder.let(
            "w",
            builder.module_builder.as_(
                builder.module_builder.as_(builder.record(entry("x", k.num(1, "t_i32"))), k.lo("cell_t")),
                k.lo("own_cell"),
            ),
        ),
        builder.let("rc", builder.module_builder.as_(v("w"), k.lo("L0c"))),
    ]
