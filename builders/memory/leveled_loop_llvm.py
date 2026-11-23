"""leveled-loop-test.atz: an llvm app binding a heap block (destructor.atz), a level 0 reference to it
(lifetimes.atz) and, in each round of a loop a branch leaves, a record at level 1 holding the block as a level 0
reference (destructor.leveled). The block's binding is a root in the borrow tracker and the record's binding holds
the level; their forks at the branch must still be told apart (each binding merges its own forks). Its exit status
is 0. ERR_STRUCT_FLOOR and ERR_ARRAY_FLOOR own a named llvm struct value `{b: L0, x}`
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
ERR_ARRAY_FLOOR = "err_arr_floor"
ERR_SET = "err_set"
FLOORS = (ERR_STRUCT_FLOOR, ERR_ARRAY_FLOOR)


def module(builder, mode=INLINE):
    kit = Kit(builder)
    top = []
    kit.bind(top)
    use = builder.use
    top.append(builder.let("ll", builder.call(kit.llvm("new"), builder.tuple())))
    top.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(
        builder.let(
            "lt",
            builder.call(
                builder.field(use("lifetimes"), "set"),
                builder.record(entry("name", builder.string("lt")), entry("count", builder.number(2))),
            ),
        )
    )
    top.append(
        builder.let(
            "L0",
            builder.call(
                builder.field(use("lifetimes"), "at"),
                builder.record(entry("set", use("lt")), entry("index", builder.number(0)), entry("under", use("t_pv"))),
            ),
        )
    )
    top.append(
        builder.let(
            "blk_r",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("t_pv")), entry("destroy", builder.stage(kit.lib("c", "free", use("self"))))
                ),
            ),
        )
    )
    top.append(builder.let("own_blk", builder.field(use("blk_r"), "own")))
    kit.dep(top, "noop", ["x"], ["t_i32"], "t_void", kit.ret())
    top.append(
        builder.let(
            "rec_t", builder.call(kit.llvm("record"), builder.record(entry("b", use("L0")), entry("x", use("t_i32"))))
        )
    )
    top.append(
        builder.let(
            "rec_r",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("rec_t")),
                    entry("destroy", builder.stage(kit.call("noop", builder.field(use("self"), "x")))),
                ),
            ),
        )
    )
    top.append(builder.let("rec_own", builder.field(use("rec_r"), "own")))
    top.append(
        builder.let(
            "rec_l1",
            builder.field(
                builder.call(
                    builder.field(use("destructor"), "leveled"),
                    builder.record(
                        entry("type", builder.field(use("rec_r"), "type")),
                        entry("set", use("lt")),
                        entry("level", builder.number(1)),
                    ),
                ),
                "type",
            ),
        )
    )
    # an owned record `{x}` and a level 0 reference type to it
    top.append(builder.let("cell_t", builder.call(kit.llvm("record"), builder.record(entry("x", use("t_i32"))))))
    top.append(
        builder.let(
            "cell_r",
            builder.call(
                builder.field(use("destructor"), "type"),
                builder.record(
                    entry("under", use("cell_t")),
                    entry("destroy", builder.stage(kit.call("noop", builder.field(use("self"), "x")))),
                ),
            ),
        )
    )
    top.append(builder.let("own_cell", builder.field(use("cell_r"), "own")))
    top.append(
        builder.let(
            "L0c",
            builder.call(
                builder.field(use("lifetimes"), "at"),
                builder.record(
                    entry("set", use("lt")), entry("index", builder.number(0)), entry("under", use("cell_t"))
                ),
            ),
        )
    )
    top.append(builder.let("main_fn_t", kit.fn_t([], "t_i32")))
    held = builder.module_builder.as_(
        builder.module_builder.as_(
            builder.record(entry("b", builder.module_builder.as_(use("a"), kit.lo("L0"))), entry("x", use("i"))),
            kit.lo("rec_own"),
        ),
        kit.lo("rec_l1"),
    )
    if mode in FLOORS:
        # a type holding the level 0 reference, as a plain owned type: no binding of it is allowed
        if mode == ERR_STRUCT_FLOOR:
            top.append(builder.let("fl_t", kit.struct_t("fl", [("b", "L0"), ("x", "t_i32")])))
        else:
            top.append(
                builder.let(
                    "fl_t",
                    builder.call(
                        kit.llvm("array"), builder.record(entry("elem", use("L0")), entry("count", builder.number(2)))
                    ),
                )
            )
        top.append(builder.let("p_fl_t", kit.ptr_t("fl_t")))
        top.append(
            builder.let(
                "fl_r",
                builder.call(
                    builder.field(use("destructor"), "type"),
                    builder.record(
                        entry("under", use("fl_t")),
                        entry("destroy", builder.stage(kit.call("noop", kit.num(0, "t_i32")))),
                    ),
                ),
            )
        )
        top.append(builder.let("own_fl", builder.field(use("fl_r"), "own")))

    def fresh():
        return builder.module_builder.as_(kit.lib("c", "malloc", kit.num(8, "t_usize")), kit.lo("own_blk"))

    if mode in FLOORS:
        body = builder.sequence(
            builder.let("pf", kit.cast(kit.lib("c", "malloc", kit.num(32, "t_usize")), "p_fl_t")),
            builder.let("fv", builder.module_builder.as_(kit.at(use("pf")), kit.lo("own_fl"))),
            builder.return_(kit.num(0, "t_i32")),
        )
    elif mode == ERR_SET:
        body = builder.sequence(
            *_cell_ref(builder, kit),
            kit.set(builder.field(use("rc"), "x"), kit.num(2, "t_i32")),
            builder.return_(kit.num(0, "t_i32")),
        )
    else:
        body = _loop_body(builder, kit, held, fresh)
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    entry("mod", use("ll")),
                    entry("params", builder.tuple()),
                    entry("ty", use("main_fn_t")),
                    entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), use("ll")))
    return top


def _loop_body(builder, kit, held, fresh):
    """`main`'s body: the block bound with a level 0 reference to it, then in each of three rounds the held value
    bound, the round's bindings dropping at its end."""
    use = builder.use
    return builder.sequence(
        *_cell_ref(builder, kit),
        builder.if_only(kit.ne(builder.field(use("rc"), "x"), builder.number(1)), builder.return_(kit.num(1, "t_i32"))),
        builder.let("a", fresh()),
        builder.let("ra", builder.module_builder.as_(use("a"), kit.lo("L0"))),
        builder.let("i", kit.num(0, "t_i32")),
        kit.loop(
            "rounds",
            builder.let("r", held),
            kit.if_(kit.ge(use("i"), builder.number(3)), kit.brk("rounds")),
            kit.set(use("i"), kit.add(use("i"), builder.number(1))),
        ),
        builder.return_(kit.num(0, "t_i32")),
    )


def _cell_ref(builder, kit):
    """Statements binding an owned record `w` (`{x: 1}`) and `rc`, a level 0 reference to it."""
    use = builder.use
    return [
        builder.let(
            "w",
            builder.module_builder.as_(
                builder.module_builder.as_(builder.record(entry("x", kit.num(1, "t_i32"))), kit.lo("cell_t")),
                kit.lo("own_cell"),
            ),
        ),
        builder.let("rc", builder.module_builder.as_(use("w"), kit.lo("L0c"))),
    ]
