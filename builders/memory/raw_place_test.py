"""raw-place-test.atz: an llvm app over raw places of types whose values drop. The values are built from `blk`, a
destructor.atz type over `ptr(void)` counting its destroys into a zeroed global: `blk` itself (`own`), an option of
one (`option`) and a struct with one beside an i32 (`record`). Each has a zeroed static block of its type, its raw
place the element of the block's pointer (`p.at(0)`). The app exits with 0, else the number of the first check that
failed:
- for each kind, a value put into the empty place (values.atz's `elem_put`), taken out (`elem_take`: the binding owns
  it and drops it at its block's end, one destroy), a second one put and taken out (another): nothing destroys a
  value while it is in the place, and every value put is destroyed once;
- an option binding assigned through a mutable borrow of it: the old value is dropped at the assignment, the new one
  with the binding.

ERR_<kind> builds a plain assignment to such a raw place (`p.at(0) = v`), which the build refuses: nothing tracks
whether the place holds a value, so it could neither drop the old value nor know there is none. `field` assigns the
struct's `blk` field through the raw place of the struct (`p.at(0).a = v`).
"""

from .. import target_mb as tm

from ..llvm.app import typed_func_dep
from ..root_mode import APP, platform_let, root_mode_finish

KINDS = ["own", "option", "record"]
ERRS = KINDS + ["field"]


def _lo(builder, name):
    return builder.lower(builder.use(name))


def module(builder, err=None):
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    top.append(builder.let("ll", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    top.append(builder.let("heap", builder.import_local("libc", "libc-hosted.atz")))
    lib = builder.use("llvm")
    for t in ["i32", "void"]:
        top.append(builder.let("t_" + t, builder.field(lib, t)))
    top.append(builder.let("t_pv", builder.call(builder.field(lib, "ptr"), builder.use("t_void"))))
    top.append(builder.let("t_pi32", builder.call(builder.field(lib, "ptr"), builder.use("t_i32"))))
    top.append(builder.let("ptr_cast", builder.field(lib, "ptr_cast")))

    def static(name, ty):
        """A zeroed static block of the type binding `ty`."""
        return builder.call(
            builder.field(lib, "alloc_dep"),
            builder.record(builder.entry("name", builder.string(name)), builder.entry("ty", builder.use(ty))),
        )

    top.append(builder.let("count", static("destroy_count", "t_i32")))

    def at0(block, ptr_t):
        return tm.pointer_at(
            builder,
            tm.convert(
                builder,
                _lo(builder, "ptr_cast"),
                builder.call(_lo(builder, block), builder.tuple()),
                _lo(builder, ptr_t),
            ),
            builder.number(0),
        )

    def count():
        return at0("count", "t_pi32")

    top.append(
        typed_func_dep(
            builder,
            lib,
            "destroy",
            ["p"],
            ["t_pv"],
            "t_void",
            builder.sequence(
                builder.module_builder.set(count(), builder.module_builder.operator_add(count(), builder.number(1))),
                builder.call(builder.field(_lo(builder, "heap"), "free"), builder.use("p")),
            ),
        )
    )
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(builder.let("values", builder.import_local("values", "values.atz")))
    top.append(
        builder.let(
            "blk",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("t_pv")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    for f in ["type", "own"]:
        top.append(builder.let("blk_" + f, builder.field(builder.use("blk"), f)))
    top.append(builder.let("option", builder.import_local("option", "option-llvm.atz")))
    top.append(builder.let("ob", builder.call(builder.field(builder.use("option"), "type"), builder.use("blk_type"))))
    top.append(builder.let("ob_mut", builder.field(builder.use("ob"), "mut")))
    kind_types = {
        "own": builder.use("blk_type"),
        "option": builder.field(builder.use("ob"), "type"),
        "record": builder.call(
            builder.field(lib, "record"),
            builder.record(builder.entry("a", builder.use("blk_type")), builder.entry("n", builder.use("t_i32"))),
        ),
    }
    for k, t in kind_types.items():
        top.append(builder.let("t_" + k, t))
        top.append(builder.let("p_" + k, builder.call(builder.field(lib, "ptr"), builder.use("t_" + k))))
        top.append(builder.let("c_" + k, static("cell_" + k, "t_" + k)))

    def i32(n):
        return builder.module_builder.as_(builder.number(n), _lo(builder, "t_i32"))

    def block():
        return builder.module_builder.as_(
            builder.call(builder.field(_lo(builder, "heap"), "malloc"), builder.number(16)), _lo(builder, "blk_own")
        )

    def some(x):
        return builder.call(builder.lower(builder.field(builder.use("ob"), "some")), x)

    def value(k):
        if k == "own":
            return block()
        if k == "option":
            return some(block())
        return builder.module_builder.as_(
            builder.record(builder.entry("a", block()), builder.entry("n", i32(1))), _lo(builder, "t_record")
        )

    def place(k):
        return at0("c_" + k, "p_" + k)

    def values_op(name, arg):
        return builder.call(builder.lower(builder.field(builder.use("values"), name)), arg)

    numbers = iter(range(1, 100))

    def check(cond):
        """The first failed check's number is the status."""
        number = next(numbers)
        return builder.if_only(
            builder.module_builder.operator_and(
                builder.not_(cond), builder.equal(builder.use("fails"), builder.number(0))
            ),
            builder.module_builder.set(builder.use("fails"), i32(number)),
        )

    def destroyed(n):
        return check(builder.equal(count(), builder.number(n)))

    stmts = [builder.let("fails", i32(0))]
    if err is None:
        destroys = 0
        for k in KINDS:
            for _ in range(2):
                stmts += [
                    values_op("elem_put", builder.tuple(place(k), value(k))),
                    destroyed(destroys),
                    builder.sequence(builder.let("old", values_op("elem_take", place(k))), destroyed(destroys)),
                ]
                destroys += 1
                stmts.append(destroyed(destroys))
        stmts += [
            builder.sequence(
                builder.let("o", some(block())),
                builder.sequence(
                    builder.let("m", builder.module_builder.as_(builder.use("o"), _lo(builder, "ob_mut"))),
                    builder.module_builder.set(builder.use("m"), some(block())),
                ),
                destroyed(destroys + 1),
            ),
            destroyed(destroys + 2),
        ]
    elif err == "field":
        stmts += [
            values_op("elem_put", builder.tuple(place("record"), value("record"))),
            builder.module_builder.set(builder.field(place("record"), "a"), block()),
        ]
    else:
        stmts += [
            values_op("elem_put", builder.tuple(place(err), value(err))),
            builder.module_builder.set(place(err), value(err)),
        ]
    top.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(lib, "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry(
                        "body", builder.stage(builder.sequence(*stmts, builder.return_(builder.use("fails"))))
                    ),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
