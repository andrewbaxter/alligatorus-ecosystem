"""vec-usize-*.atz: vec_llvm.atz's and slice_llvm.atz's lengths and indices at the `usize` boundary (the triple's:
u64 on x86_64, u32 on wasm32). Rule: a length, index or size is a `usize`; an integer of another type passes only where
it converts losslessly (`as`: an unsigned narrower one), so a signed index (an `i32`) is a compile error, and a
number constant takes `usize` itself.

- vec_usize_test.atz (mode `app`): an i32 vec of 3, indexed by a `usize` binding (a loop over `len`), `len`/`cap`
  bound and compared as `usize`, a `u8` index widening; exits with the failed checks' count.
- vec_usize_trap_at.atz (`at_max`): `at(usize max)` on a vec of 3 traps (a 32-bit truncation or signed comparison
  would take it for an index in range or a negative one).
- vec_usize_trap_sub.atz (`sub_max`): `sub((1, usize max))` of the vec's slice traps.
- vec_usize_trap_zeroed.atz (`zeroed_max`): `zeroed(usize max / 4 + 1)` on an i32 vec traps: its byte size passes
  `usize` (the capacity check, before any allocation: a wrapped multiplication would allocate a small block).
- vec_usize_error_i32.atz (`error_i32`) must fail to build: `at(i)` with `i` an `i32`."""

from ..root_mode import APP, root_mode_finish
from ..llvm.app import llvm_check, llvm_fails_body, llvm_setup, llvm_top_start

AT_MAX = "at_max"
SUB_MAX = "sub_max"
ZEROED_MAX = "zeroed_max"
ERROR_I32 = "error_i32"


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode):
    setup = []
    llvm_setup(builder, setup)
    for name in ["u8", "usize", "isize"]:
        setup.append(builder.let("type_" + name, builder.field(builder.use("llvm"), name)))
    setup.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
    )
    top = []
    printf = llvm_top_start(builder, top, setup)
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(builder.let("ints", builder.call(builder.field(builder.use("vec"), "type"), builder.use("type_i32"))))
    top.append(builder.let("ints_new", builder.field(builder.use("ints"), "new")))
    top.append(builder.let("loop", builder.field(builder.use("llvm"), "loop")))

    def method(binding, name, *arguments):
        return builder.call(
            builder.field(builder.use(binding), name),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    def usize(number):
        return builder.module_builder.as_(builder.number(number), _lower_use(builder, "type_usize"))

    # usize's maximum: -1 as isize wrapped (a number literal holds no more than 2^53)
    size_max = builder.call(
        builder.field(builder.module_builder.as_(builder.number(-1), _lower_use(builder, "type_isize")), "wrap"),
        _lower_use(builder, "type_usize"),
    )
    filled = [
        builder.let("values", builder.call(_lower_use(builder, "ints_new"), builder.tuple())),
        *[method("values", "push", builder.number(value)) for value in [10, 20, 30]],
    ]
    if mode == APP:
        check = llvm_check(builder, printf, lambda name: _lower_use(builder, name))
        checks = builder.sequence(
            *filled,
            builder.let(
                "length",
                builder.module_builder.as_(
                    builder.field(builder.use("values"), "len"), _lower_use(builder, "type_usize")
                ),
            ),
            check(builder.equal(builder.use("length"), builder.number(3))),
            check(
                builder.module_builder.operator_ge(
                    builder.module_builder.as_(
                        builder.field(builder.use("values"), "cap"), _lower_use(builder, "type_usize")
                    ),
                    builder.use("length"),
                )
            ),
            builder.let("index", usize(0)),
            builder.let("sum", builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_i32"))),
            builder.module_builder.labeled(
                "sum",
                builder.foreach(
                    _lower_use(builder, "loop"),
                    "_",
                    builder.sequence(
                        builder.if_only(
                            builder.not_(
                                builder.module_builder.operator_lt(
                                    builder.use("index"), builder.field(builder.use("values"), "len")
                                )
                            ),
                            builder.module_builder.return_label("sum"),
                        ),
                        builder.module_builder.set(
                            builder.use("sum"),
                            builder.module_builder.operator_add(
                                builder.use("sum"), method("values", "at", builder.use("index"))
                            ),
                        ),
                        builder.module_builder.set(
                            builder.use("index"),
                            builder.module_builder.operator_add(builder.use("index"), builder.number(1)),
                        ),
                    ),
                ),
            ),
            check(builder.equal(builder.use("sum"), builder.number(60))),
            # an unsigned narrower index widens losslessly
            check(
                builder.equal(
                    method(
                        "values", "at", builder.module_builder.as_(builder.number(2), _lower_use(builder, "type_u8"))
                    ),
                    builder.number(30),
                )
            ),
            builder.let("whole_slice", method("values", "slice", builder.tuple())),
            check(
                builder.equal(
                    builder.field(
                        builder.call(
                            builder.field(builder.use("whole_slice"), "sub"),
                            builder.tuple(usize(1), builder.use("length")),
                        ),
                        "len",
                    ),
                    builder.number(2),
                )
            ),
            # the largest size is above every length
            check(builder.module_builder.operator_lt(builder.field(builder.use("whole_slice"), "len"), size_max)),
        )
        body = llvm_fails_body(builder, [checks], lambda name: _lower_use(builder, name))
    elif mode == AT_MAX:
        body = builder.sequence(*filled, builder.return_(method("values", "at", size_max)))
    elif mode == SUB_MAX:
        body = builder.sequence(
            *filled,
            builder.let("whole_slice", method("values", "slice", builder.tuple())),
            builder.let(
                "bad", builder.call(builder.field(builder.use("whole_slice"), "sub"), builder.tuple(usize(1), size_max))
            ),
            builder.return_(
                builder.call(
                    builder.field(builder.field(builder.use("bad"), "len"), "wrap"), _lower_use(builder, "type_i32")
                )
            ),
        )
    elif mode == ZEROED_MAX:
        body = builder.sequence(
            *filled,
            method(
                "values",
                "zeroed",
                builder.module_builder.operator_add(
                    builder.module_builder.operator_div(size_max, builder.number(4)), builder.number(1)
                ),
            ),
            builder.return_(method("values", "at", usize(0))),
        )
    elif mode == ERROR_I32:
        body = builder.sequence(
            *filled,
            builder.let("index", builder.module_builder.as_(builder.number(1), _lower_use(builder, "type_i32"))),
            builder.return_(method("values", "at", builder.use("index"))),
        )
    else:
        raise AssertionError(mode)
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
