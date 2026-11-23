"""closure-test.atz: an llvm app exercising closure-llvm.atz: one
`callable(i32) -> i32` signature; an accumulator closure whose captures are read and written across calls, a
closure over an owned capture (destroyed with the closure, counted into a cell), `closure.of` a plain function, and
`closure.callback_of` of a closure moved in (its owned callback destroys the closure when it drops); each exits with its
number of failed checks.

ERR_<name> builds a callback that would outlive the closure it is made from, which `callback_of` refuses (the build
fails): of a closure's binding not moved out (`cb_binding`: `callback_of(f)`) and of a borrow of it (`cb_ref`:
`callback_of(f as callable_ref)`)."""

from .. import target_mb as tm

from ..eco_mb import entry
from ..memory import destructor
from ..target_mb import library_function_dependency, convert
from . import closure
from ..llvm.app import AppTest
from ..root_mode import APP

CELLS = ["counter_cell", "b_cell"]
ERR_STEPS = ["cb_binding", "cb_ref"]


def module(builder, mode=APP):
    err = mode[4:] if mode.startswith("err_") else None
    app = AppTest(builder)
    lib = app.lib_v()
    app.prim("void")
    app.ptr("t_pv", "t_void")
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", builder.field(lib, "ptr_cast"))
    app.fn_type("unary_t", ["t_pv"], "t_void")
    app.fn_type("dbl_t", ["t_pv", "t_i32"], "t_i32")
    for name in CELLS:
        app.block(name, "t_i32")
    check = app.lower()
    top = app.top
    lo = app.lo
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("closure", builder.import_local("closure", closure.FILE)))

    def cell(ptr):
        return tm.pointer_at(builder, convert(builder, lo("ptr_cast"), ptr, lo("t_pi32")), builder.number(0))

    def block(name):
        """The static block `name` as a `ptr(void)`."""
        blk = builder.call(lo(name), builder.tuple())
        return convert(builder, lo("ptr_cast"), blk, lo("t_pv"))

    def dep(name, params, ty_, body_):
        library_function_dependency(builder, top, app.lib, name, params, builder.use(ty_), builder.sequence(*body_))

    counter = cell(block("counter_cell"))
    dep(
        "blk_destroy",
        ["v"],
        "unary_t",
        [builder.module_builder.set(counter, builder.module_builder.operator_add(counter, builder.number(1)))],
    )
    dep(
        "dbl",
        ["v", "n"],
        "dbl_t",
        [builder.return_(builder.module_builder.operator_mul(builder.use("n"), builder.number(2)))],
    )
    top.append(
        builder.let(
            "blk_r",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("t_pv")),
                    entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("blk_destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("blk_t", builder.field(builder.use("blk_r"), "type")))
    top.append(builder.let("blk_own", builder.field(builder.use("blk_r"), "own")))
    top.append(
        builder.let(
            "callable_r",
            builder.call(
                builder.field(builder.use("closure"), "callable"),
                builder.record(entry("arg", builder.use("t_i32")), entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    top.append(builder.let("callable_t", builder.field(builder.use("callable_r"), "type")))
    top.append(builder.let("callable_ref", builder.field(builder.use("callable_r"), "ref")))

    # The closures over the constants above.
    def self_cap(name):
        return builder.field(builder.use("self"), name)

    # acc: total += step * arg, yielding total (two i32 captures, read and written)
    acc_body = builder.sequence(
        builder.module_builder.set(
            self_cap("total"),
            builder.module_builder.operator_add(
                self_cap("total"), builder.module_builder.operator_mul(self_cap("step"), builder.use("arg"))
            ),
        ),
        builder.return_(self_cap("total")),
    )
    # over: the owned block's cell plus arg (an owned capture, read as a borrow)
    over_body = builder.sequence(
        builder.return_(builder.module_builder.operator_add(cell(self_cap("b")), builder.use("arg")))
    )
    for name, caps, body_ in [
        ("acc", [("total", "t_i32"), ("step", "t_i32")], acc_body),
        ("over", [("b", "blk_t")], over_body),
    ]:
        top.append(
            builder.let(
                name + "_make",
                builder.field(
                    builder.call(
                        builder.field(builder.use("closure"), "new"),
                        builder.record(
                            entry("callable", builder.use("callable_t")),
                            entry("capture", builder.record(*[entry(cn, builder.use(ct)) for cn, ct in caps])),
                            entry("body", builder.stage(body_)),
                        ),
                    ),
                    "make",
                ),
            )
        )

    # kacc: the accumulator with captures keyed by an integer (the total) and a boolean (the step)
    def kcap(key):
        return builder.module_builder.field(builder.use("self"), key)

    kacc_body = builder.sequence(
        builder.module_builder.set(
            kcap(builder.number(0)),
            builder.module_builder.operator_add(
                kcap(builder.number(0)),
                builder.module_builder.operator_mul(kcap(builder.boolean(True)), builder.use("arg")),
            ),
        ),
        builder.return_(kcap(builder.number(0))),
    )
    top.append(
        builder.let(
            "kacc_make",
            builder.field(
                builder.call(
                    builder.field(builder.use("closure"), "new"),
                    builder.record(
                        entry("callable", builder.use("callable_t")),
                        entry(
                            "capture",
                            builder.module_builder.record(
                                [
                                    (builder.number(0), builder.use("t_i32")),
                                    (builder.boolean(True), builder.use("t_i32")),
                                ]
                            ),
                        ),
                        entry("body", builder.stage(kacc_body)),
                    ),
                ),
                "make",
            ),
        )
    )
    top.append(
        builder.let(
            "dbl_make",
            builder.field(
                builder.call(
                    builder.field(builder.use("closure"), "of"),
                    builder.record(entry("callable", builder.use("callable_t")), entry("fn", builder.use("dbl"))),
                ),
                "make",
            ),
        )
    )

    def bcell(name):
        return tm.pointer_at(
            builder,
            convert(builder, lo("ptr_cast"), builder.call(lo(name), builder.tuple()), lo("t_pi32")),
            builder.number(0),
        )

    def call(v, arg):
        return builder.call(builder.field(builder.use(v), "call"), arg)

    def method(v, name):
        return builder.call(builder.field(builder.use(v), name), builder.tuple())

    def made(name, arg):
        return builder.call(lo(name), arg)

    def callback_of(arg):
        return builder.call(builder.lower(builder.field(builder.use("closure"), "callback_of")), arg)

    if err is not None:
        f = builder.use("f")
        return app.finish(
            [
                builder.let(
                    "f",
                    made(
                        "acc_make", builder.record(entry("total", builder.number(10)), entry("step", builder.number(2)))
                    ),
                ),
                builder.let(
                    "cb", callback_of(f if err == "cb_binding" else builder.module_builder.as_(f, lo("callable_ref")))
                ),
            ]
        )

    return app.finish(
        [
            builder.module_builder.set(bcell("counter_cell"), builder.number(0)),
            builder.module_builder.set(bcell("b_cell"), builder.number(100)),
            builder.sequence(
                builder.let(
                    "f",
                    made(
                        "acc_make", builder.record(entry("total", builder.number(10)), entry("step", builder.number(2)))
                    ),
                ),
                check(builder.equal(call("f", builder.number(1)), builder.number(12))),
                check(builder.equal(call("f", builder.number(3)), builder.number(18))),
                builder.let(
                    "kf",
                    made(
                        "kacc_make",
                        builder.module_builder.record(
                            [(builder.number(0), builder.number(10)), (builder.boolean(True), builder.number(2))]
                        ),
                    ),
                ),
                check(builder.equal(call("kf", builder.number(1)), builder.number(12))),
                check(builder.equal(call("kf", builder.number(3)), builder.number(18))),
                builder.let("g", made("dbl_make", builder.tuple())),
                check(builder.equal(call("g", builder.number(21)), builder.number(42))),
                builder.let(
                    "b",
                    builder.module_builder.as_(block("b_cell"), lo("blk_own")),
                ),
                builder.let(
                    "h",
                    made(
                        "over_make",
                        builder.record(
                            entry("b", builder.call(builder.field(builder.use("b"), "move"), builder.tuple()))
                        ),
                    ),
                ),
                check(builder.equal(call("h", builder.number(5)), builder.number(105))),
                # two closures of one signature are values of one type: rebinding drops f's closure, pick then owns h's
                builder.let("pick", method("f", "move")),
                builder.module_builder.set(builder.use("pick"), method("h", "move")),
                check(builder.equal(call("pick", builder.number(7)), builder.number(107))),
                # the callback owns the closure moved in: its drop (at the block's end) destroys it
                builder.let("cb", callback_of(method("pick", "move"))),
                # nothing destroyed while the closures live
                check(builder.equal(bcell("counter_cell"), builder.number(0))),
            ),
            check(builder.equal(bcell("counter_cell"), builder.number(1))),
        ],
    )
