"""borrow-ref-test.atz: an llvm app checking that a borrow refers to the place it
borrows (writes through a mutable borrow reach that place, whoever holds the borrow). The exit status is 0, else the
number of the first check that failed:
1. an owned local i32 (`destructor.local`: borrows come only from owned values) assigned through a local mutable
   borrow of it;
2. an owned local record's field assigned in a function taking a mutable borrow of the record (`setn`);
3. an owned local i32 assigned in a function taking a mutable borrow of it (`seti`);
4. a function reading through a shared borrow sees the caller's current value (`getn` after 2);
5-7. an owned block (destructor.atz, counting its destroys) replaced in a function taking a mutable borrow of it
   (`swap`, marking the new block 42): the old block destroyed there, once (count 1); the caller's binding holds the
   new block (its mark read back), which drops once at the end of its scope (count 2: no block destroyed twice);
8. a record owned through a lifetime set (`lifetimes.own`), a field assigned, read through a level reference `L0` to it
   (a level reference is the address of the owner's place; it is a shared borrow: nothing is assigned through it,
   memory/leveled-test-err-set).
"""

from .. import target_mb

from ..llvm.app import typed_func_dep
from ..root_mode import APP, platform_let, root_mode_finish


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder):
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    top.append(builder.let("ll", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    top.append(builder.let("heap", builder.import_local("libc", "libc-hosted.atz")))
    library = builder.use("llvm")
    for type_name in ["i32", "void"]:
        top.append(builder.let("t_" + type_name, builder.field(library, type_name)))
    top.append(builder.let("t_pv", builder.call(builder.field(library, "ptr"), builder.use("t_void"))))
    top.append(builder.let("t_pi32", builder.call(builder.field(library, "ptr"), builder.use("t_i32"))))
    top.append(builder.let("ptr_cast", builder.field(library, "ptr_cast")))
    top.append(
        builder.let(
            "count",
            builder.call(
                builder.field(library, "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string("destroy_count")), builder.entry("ty", builder.use("t_i32"))
                ),
            ),
        )
    )

    def cell():
        return target_mb.pointer_at(
            builder,
            target_mb.convert(
                builder,
                _lower_use(builder, "ptr_cast"),
                builder.call(_lower_use(builder, "count"), builder.tuple()),
                _lower_use(builder, "t_pi32"),
            ),
            builder.number(0),
        )

    top.append(
        typed_func_dep(
            builder,
            library,
            "destroy",
            ["p"],
            ["t_pv"],
            "t_void",
            builder.sequence(
                builder.module_builder.set(cell(), builder.module_builder.operator_add(cell(), builder.number(1))),
                builder.call(builder.field(_lower_use(builder, "heap"), "free"), builder.use("p")),
            ),
        )
    )
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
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
    for field in ["type", "own", "mut"]:
        top.append(builder.let("blk_" + field, builder.field(builder.use("blk"), field)))
    top.append(
        builder.let(
            "rec_t",
            builder.call(
                builder.field(library, "record"),
                builder.record(builder.entry("n", builder.use("t_i32")), builder.entry("k", builder.use("t_i32"))),
            ),
        )
    )
    top.append(builder.let("lt", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    # the owned locals the checks lend by reference (a plain value never converts to a borrow)
    for name, of in [("i32_l", "t_i32"), ("rec_l", "rec_t")]:
        top.append(
            builder.let(
                name + "_own",
                builder.field(builder.call(builder.field(builder.use("destructor"), "local"), builder.use(of)), "own"),
            )
        )
    for name, of in [
        ("rec_ref", ("ref_type", "rec_t")),
        ("rec_mut", ("mut_type", "rec_t")),
        ("i32_mut", ("mut_type", "t_i32")),
    ]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("lt"), of[0]), builder.use(of[1]))))
    top.append(
        builder.let(
            "lset",
            builder.call(
                builder.field(builder.use("lt"), "set"),
                builder.record(builder.entry("name", builder.string("b")), builder.entry("count", builder.number(1))),
            ),
        )
    )
    top.append(
        builder.let(
            "rec_own",
            builder.call(
                builder.field(builder.use("lt"), "own"),
                builder.record(builder.entry("set", builder.use("lset")), builder.entry("under", builder.use("rec_t"))),
            ),
        )
    )
    top.append(
        builder.let(
            "rec_L0",
            builder.call(
                builder.field(builder.use("lt"), "at"),
                builder.record(
                    builder.entry("set", builder.use("lset")),
                    builder.entry("index", builder.number(0)),
                    builder.entry("under", builder.use("rec_t")),
                ),
            ),
        )
    )

    def i32(value):
        return builder.module_builder.as_(builder.number(value), _lower_use(builder, "t_i32"))

    def block():
        # the test's counted resource: a block adopted by the destructor type under test
        return builder.module_builder.as_(
            builder.call(builder.field(_lower_use(builder, "heap"), "malloc"), builder.number(16)),
            _lower_use(builder, "blk_own"),
        )

    def function_dependency(name, parameters, types, result_type, body_):
        top.append(typed_func_dep(builder, library, name, parameters, types, result_type, body_))

    function_dependency(
        "setn",
        ["m", "n"],
        ["rec_mut", "t_i32"],
        "t_void",
        builder.module_builder.set(builder.field(builder.use("m"), "n"), builder.use("n")),
    )
    function_dependency(
        "seti",
        ["m", "n"],
        ["i32_mut", "t_i32"],
        "t_void",
        builder.module_builder.set(builder.use("m"), builder.use("n")),
    )
    function_dependency(
        "getn", ["m"], ["rec_ref"], "t_i32", builder.sequence(builder.return_(builder.field(builder.use("m"), "n")))
    )

    def marker(block):
        """The first i32 of the block `b` (a load of an owned binding)."""
        return target_mb.pointer_at(
            builder,
            target_mb.convert(
                builder,
                _lower_use(builder, "ptr_cast"),
                target_mb.sys_raw(builder, block, builder.lower(builder.field(builder.use("destructor"), "raw_key"))),
                _lower_use(builder, "t_pi32"),
            ),
            builder.number(0),
        )

    function_dependency(
        "swap",
        ["b"],
        ["blk_mut"],
        "t_void",
        builder.sequence(
            builder.let("nb", block()),
            builder.module_builder.set(marker(builder.use("nb")), i32(42)),
            builder.module_builder.set(
                builder.use("b"), builder.call(builder.field(builder.use("nb"), "move"), builder.tuple())
            ),
        ),
    )

    numbers = iter(range(1, 100))

    def check(condition):
        """The first failed check's number is the status."""
        number = next(numbers)
        return builder.if_only(
            builder.module_builder.operator_and(
                builder.not_(condition), builder.equal(builder.use("fails"), builder.number(0))
            ),
            builder.module_builder.set(builder.use("fails"), i32(number)),
        )

    statements = [
        builder.let("fails", i32(0)),
        builder.sequence(
            builder.let("q", builder.module_builder.as_(i32(1), _lower_use(builder, "i32_l_own"))),
            builder.sequence(
                builder.let("qm", builder.module_builder.as_(builder.use("q"), _lower_use(builder, "i32_mut"))),
                builder.module_builder.set(builder.use("qm"), i32(2)),
            ),
            check(builder.equal(builder.use("q"), builder.number(2))),
        ),
        builder.sequence(
            builder.let(
                "r",
                builder.module_builder.as_(
                    builder.module_builder.as_(
                        builder.record(builder.entry("n", i32(1)), builder.entry("k", i32(9))),
                        _lower_use(builder, "rec_t"),
                    ),
                    _lower_use(builder, "rec_l_own"),
                ),
            ),
            builder.call(_lower_use(builder, "setn"), builder.tuple(builder.use("r"), i32(5))),
            builder.let("i", builder.module_builder.as_(i32(1), _lower_use(builder, "i32_l_own"))),
            builder.call(_lower_use(builder, "seti"), builder.tuple(builder.use("i"), i32(7))),
            check(builder.equal(builder.field(builder.use("r"), "n"), builder.number(5))),
            check(builder.equal(builder.use("i"), builder.number(7))),
            check(builder.equal(builder.call(_lower_use(builder, "getn"), builder.use("r")), builder.number(5))),
        ),
        builder.sequence(
            builder.let("b", block()),
            builder.module_builder.set(marker(builder.use("b")), i32(1)),
            builder.call(_lower_use(builder, "swap"), builder.use("b")),
            check(builder.equal(cell(), builder.number(1))),
            check(builder.equal(marker(builder.use("b")), builder.number(42))),
        ),
        check(builder.equal(cell(), builder.number(2))),
        builder.sequence(
            builder.let(
                "o",
                builder.module_builder.as_(
                    builder.record(builder.entry("n", i32(1)), builder.entry("k", i32(9))),
                    _lower_use(builder, "rec_own"),
                ),
            ),
            builder.module_builder.set(builder.field(builder.use("o"), "n"), i32(6)),
            builder.let("ol", builder.module_builder.as_(builder.use("o"), _lower_use(builder, "rec_L0"))),
            check(builder.equal(builder.field(builder.use("ol"), "n"), builder.number(6))),
        ),
    ]
    top.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(library, "fn"),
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
                        "body", builder.stage(builder.sequence(*statements, builder.return_(builder.use("fails"))))
                    ),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
