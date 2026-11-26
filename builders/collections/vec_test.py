"""vec_test.atz: an llvm app exercising vec_llvm.atz. It prints `hi` through a byte vec, then exits with the number of
failed checks (`fail N` each) on an i32 vec (push 100, sum, an i1 vec's length and elements, slice length, sum through
the slice, sub-slice length and element, write through a sub-slice element, pop, length, capacity, write through `at`,
clear, pop of the empty vec, insert, remove, extend, an `if` yielding an element on one arm and a temporary on the
other, in both orders and with the element cast to the element type or not: the landing's join is the arrival type
every other arrival converts to (the compiler's `eval.join_default`), the element's borrow converting to its under,
so `if c { v.at(i) } else { -1 }` is an `i32`); then `pushed(v)` through a `lifetimes.mut` parameter (the length read,
three pushes, `v.at(n) = 7`) on an owned vec, through `pushed_via(v)` (the parameter first passed on to `pushed`
inside an `if`, then `v.len as usize`, a push and `v.at(n) = 8`: a parameter's call-argument use leaves no reservation
standing), with the length and elements checked after; then `pv.push(pv.at(0))`: the receiver is held shared while the
element reference is copied into the value argument and borrowed mutably only at the call (two-phase, as in Rust).

vec_test_error_cast.atz (mode `error_cast`) must fail to build: an owned vec of i32 cast to the owned vec of u8. Both
are handles over the same pointer representation, and a type's identity is its own (values.atz `identity_aspect`), so
neither the pointer type nor the other vec type takes the value for its own.

vec_test_error_set.atz (mode `error_set`) must fail to build: `v.at(0) = { v.push(1); 5 }`: the element reference (a
plain heap place reached through the vec) holds a shared reservation of the vec until the assignment consumes it, and
the push in the value block mutates the vec while it stands (the push could move the elements)."""

from ..root_mode import APP, root_mode_finish
from ..llvm import app
from ..llvm.app import llvm_check, llvm_fails_body, llvm_setup, llvm_top_start, typed_function_dependency

ERROR_CAST = "error_cast"
ERROR_SET = "error_set"

COUNT = 100
MESSAGE = b"hi"


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, mode):
    setup = []
    llvm_setup(builder, setup)
    setup.append(builder.let("type_u8", builder.field(builder.use("llvm"), "u8")))
    setup.append(builder.let("type_i1", builder.field(builder.use("llvm"), "i1")))
    setup.append(builder.let("type_usize", builder.field(builder.use("llvm"), "usize")))
    setup.append(builder.let("type_void", builder.field(builder.use("llvm"), "void")))
    setup.append(
        builder.let(
            "type_pointer_u8", builder.call(builder.field(builder.use("llvm"), "pointer"), builder.use("type_u8"))
        )
    )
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
    puts = builder.lower(builder.field(builder.use("libc"), "puts"))
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    for vector_name, element in [("ints", "type_i32"), ("bytes", "type_u8"), ("bits", "type_i1")]:
        top.append(
            builder.let(vector_name, builder.call(builder.field(builder.use("vec"), "type"), builder.use(element)))
        )
        for member in ["type", "new"]:
            top.append(builder.let(vector_name + "_" + member, builder.field(builder.use(vector_name), member)))
    top.append(
        builder.let(
            "loop",
            builder.field(builder.use("llvm"), "loop"),
        )
    )
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes.atz")))
    top.append(
        builder.let(
            "ints_mut", builder.call(builder.field(builder.use("lifetimes"), "mut_type"), builder.use("ints_type"))
        )
    )
    # pushed(v): through a mutable borrow parameter, the length read, three elements pushed, the first of them
    # assigned (each use of the parameter ends with its statement)
    top.append(
        typed_function_dependency(
            builder,
            builder.use("llvm"),
            "pushed",
            ["values"],
            ["ints_mut"],
            "type_void",
            builder.sequence(
                builder.let(
                    "length",
                    builder.module_builder.as_(
                        builder.field(builder.use("values"), "len"), _lower_use(builder, "type_usize")
                    ),
                ),
                builder.call(builder.field(builder.use("values"), "push"), builder.number(1)),
                builder.call(builder.field(builder.use("values"), "push"), builder.number(2)),
                builder.call(builder.field(builder.use("values"), "push"), builder.number(3)),
                builder.module_builder.set(
                    builder.call(builder.field(builder.use("values"), "at"), builder.use("length")),
                    builder.module_builder.as_(builder.number(7), _lower_use(builder, "type_i32")),
                ),
            ),
        )
    )

    # pushed_via(v): the parameter first passed on as a call argument (inside an `if` on a field read, as a flush
    # under a length check), then its length read and cast, then a push: every reservation of the argument use ends
    # with the call that consumed it, none stands when the receiver is promoted
    top.append(
        typed_function_dependency(
            builder,
            builder.use("llvm"),
            "pushed_via",
            ["values"],
            ["ints_mut"],
            "type_void",
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_gt(builder.field(builder.use("values"), "len"), builder.number(0)),
                    builder.call(_lower_use(builder, "pushed"), builder.use("values")),
                ),
                builder.let(
                    "length",
                    builder.module_builder.as_(
                        builder.field(builder.use("values"), "len"), _lower_use(builder, "type_usize")
                    ),
                ),
                builder.call(builder.field(builder.use("values"), "push"), builder.number(4)),
                builder.module_builder.set(
                    builder.call(builder.field(builder.use("values"), "at"), builder.use("length")),
                    builder.module_builder.as_(builder.number(8), _lower_use(builder, "type_i32")),
                ),
            ),
        )
    )

    check = llvm_check(builder, printf, lambda name: _lower_use(builder, name))

    def method(binding, name, *arguments):
        return builder.call(
            builder.field(builder.use(binding), name),
            arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
        )

    def counted_loop(label, limit, body, int_type_name="type_i32"):
        return app.counted_loop(
            builder, _lower_use(builder, "loop"), _lower_use(builder, int_type_name), label, limit, body
        )

    checks = builder.sequence(
        builder.let("message", builder.call(_lower_use(builder, "bytes_new"), builder.tuple())),
        *[method("message", "push", builder.number(byte)) for byte in MESSAGE + b"\0"],
        builder.call(
            puts, builder.field(builder.call(builder.field(builder.use("message"), "slice"), builder.tuple()), "data")
        ),
        builder.let("values", builder.call(_lower_use(builder, "ints_new"), builder.tuple())),
        counted_loop("fill", COUNT, method("values", "push", builder.use("i"))),
        check(builder.equal(builder.field(builder.use("values"), "len"), builder.number(COUNT))),
        check(builder.module_builder.operator_ge(builder.field(builder.use("values"), "cap"), builder.number(COUNT))),
        # a vec of the 1-bit integer: a boolean takes a byte in memory
        builder.let("bit_values", builder.call(_lower_use(builder, "bits_new"), builder.tuple())),
        method("bit_values", "push", builder.equal(builder.field(builder.use("values"), "len"), builder.number(COUNT))),
        method(
            "bit_values", "push", builder.equal(builder.field(builder.use("values"), "len"), builder.number(COUNT + 1))
        ),
        method("bit_values", "push", builder.equal(builder.field(builder.use("values"), "len"), builder.number(COUNT))),
        check(builder.equal(builder.field(builder.use("bit_values"), "len"), builder.number(3))),
        check(method("bit_values", "at", builder.number(0))),
        check(builder.not_(method("bit_values", "at", builder.number(1)))),
        check(method("bit_values", "at", builder.number(2))),
        builder.let("sum", builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_i32"))),
        counted_loop(
            "sum",
            COUNT,
            builder.module_builder.set(
                builder.use("sum"),
                builder.module_builder.operator_add(builder.use("sum"), method("values", "at", builder.use("i"))),
            ),
            "type_usize",
        ),
        check(builder.equal(builder.use("sum"), builder.number(COUNT * (COUNT - 1) // 2))),
        builder.let("whole_slice", method("values", "slice", builder.tuple())),
        check(builder.equal(builder.field(builder.use("whole_slice"), "len"), builder.number(COUNT))),
        builder.let("slice_sum", builder.module_builder.as_(builder.number(0), _lower_use(builder, "type_i32"))),
        counted_loop(
            "slice_sum",
            COUNT,
            builder.module_builder.set(
                builder.use("slice_sum"),
                builder.module_builder.operator_add(
                    builder.use("slice_sum"),
                    builder.call(builder.field(builder.use("whole_slice"), "at"), builder.use("i")),
                ),
            ),
            "type_usize",
        ),
        check(builder.equal(builder.use("slice_sum"), builder.number(COUNT * (COUNT - 1) // 2))),
        builder.let(
            "sub_slice",
            builder.call(
                builder.field(builder.use("whole_slice"), "sub"), builder.tuple(builder.number(10), builder.number(20))
            ),
        ),
        check(builder.equal(builder.field(builder.use("sub_slice"), "len"), builder.number(10))),
        check(
            builder.equal(
                builder.call(builder.field(builder.use("sub_slice"), "at"), builder.number(0)), builder.number(10)
            )
        ),
        builder.module_builder.set(
            builder.call(builder.field(builder.use("sub_slice"), "at"), builder.number(1)), builder.number(777)
        ),
        check(builder.equal(method("values", "at", builder.number(11)), builder.number(777))),
        check(
            builder.equal(
                builder.match_of(
                    method("values", "pop", builder.tuple()),
                    "popped",
                    None,
                    builder.entry("some", builder.use("popped")),
                    builder.entry(
                        "none", builder.module_builder.as_(builder.number(-1), _lower_use(builder, "type_i32"))
                    ),
                ),
                builder.number(COUNT - 1),
            )
        ),
        check(builder.equal(builder.field(builder.use("values"), "len"), builder.number(COUNT - 1))),
        builder.module_builder.set(method("values", "at", builder.number(3)), builder.number(1000)),
        check(builder.equal(method("values", "at", builder.number(3)), builder.number(1000))),
        method("values", "clear", builder.tuple()),
        check(builder.equal(builder.field(builder.use("values"), "len"), builder.number(0))),
        check(
            builder.equal(
                builder.match_of(
                    method("values", "pop", builder.tuple()),
                    "popped",
                    None,
                    builder.entry("some", builder.use("popped")),
                    builder.entry(
                        "none", builder.module_builder.as_(builder.number(-1), _lower_use(builder, "type_i32"))
                    ),
                ),
                builder.number(-1),
            )
        ),
        method("values", "push", builder.number(1)),
        method("values", "push", builder.number(2)),
        method("values", "push", builder.number(3)),
        method("values", "insert", builder.tuple(builder.number(1), builder.number(9))),
        check(builder.equal(method("values", "at", builder.number(1)), builder.number(9))),
        check(builder.equal(method("values", "at", builder.number(3)), builder.number(3))),
        check(builder.equal(builder.field(builder.use("values"), "len"), builder.number(4))),
        check(builder.equal(method("values", "remove", builder.number(0)), builder.number(1))),
        check(builder.equal(method("values", "at", builder.number(0)), builder.number(9))),
        check(builder.equal(builder.field(builder.use("values"), "len"), builder.number(3))),
        builder.let("more_values", builder.call(_lower_use(builder, "ints_new"), builder.tuple())),
        method("more_values", "push", builder.number(5)),
        method("more_values", "push", builder.number(6)),
        method("values", "extend", method("more_values", "slice", builder.tuple())),
        check(builder.equal(builder.field(builder.use("values"), "len"), builder.number(5))),
        check(builder.equal(method("values", "at", builder.number(4)), builder.number(6))),
        # an `if` whose one branch is an element and the other a temporary: the element cast to the element type, or
        # uncast (the join is the type every arrival converts to: the element's borrow reads as its under)
        *[
            check(
                builder.equal(
                    builder.if_else(
                        builder.module_builder.operator_gt(
                            builder.field(builder.use("values"), "len"), builder.number(at)
                        ),
                        (
                            builder.module_builder.as_(
                                method("values", "at", builder.number(at)), _lower_use(builder, "type_i32")
                            )
                            if cast
                            else method("values", "at", builder.number(at))
                        ),
                        builder.module_builder.as_(builder.number(-1), _lower_use(builder, "type_i32")),
                    ),
                    builder.number(want),
                )
            )
            for cast in [True, False]
            for at, want in [(4, 6), (5, -1)]
        ],
        check(
            builder.equal(
                builder.if_else(
                    builder.module_builder.operator_gt(builder.number(4), builder.field(builder.use("values"), "len")),
                    builder.module_builder.as_(builder.number(-1), _lower_use(builder, "type_i32")),
                    method("values", "at", builder.number(4)),
                ),
                builder.number(6),
            )
        ),
    )
    through = builder.sequence(
        builder.let("pushed_values", builder.call(_lower_use(builder, "ints_new"), builder.tuple())),
        method("pushed_values", "push", builder.number(5)),
        builder.call(
            _lower_use(builder, "pushed_via"),
            builder.module_builder.as_(builder.use("pushed_values"), _lower_use(builder, "ints_mut")),
        ),
        check(builder.equal(builder.field(builder.use("pushed_values"), "len"), builder.number(5))),
        check(builder.equal(method("pushed_values", "at", builder.number(0)), builder.number(5))),
        check(builder.equal(method("pushed_values", "at", builder.number(1)), builder.number(7))),
        check(builder.equal(method("pushed_values", "at", builder.number(3)), builder.number(3))),
        check(builder.equal(method("pushed_values", "at", builder.number(4)), builder.number(8))),
        method("pushed_values", "push", method("pushed_values", "at", builder.number(0))),
        check(builder.equal(method("pushed_values", "at", builder.number(5)), builder.number(5))),
    )
    if mode == APP:
        body = llvm_fails_body(builder, [checks, through], lambda name: _lower_use(builder, name))
    elif mode == ERROR_CAST:
        body = builder.sequence(
            builder.let("values", builder.call(_lower_use(builder, "ints_new"), builder.tuple())),
            builder.let("bad", builder.module_builder.as_(builder.use("values"), _lower_use(builder, "bytes_type"))),
            builder.return_(builder.number(0)),
        )
    elif mode == ERROR_SET:
        body = builder.sequence(
            builder.let("values", builder.call(_lower_use(builder, "ints_new"), builder.tuple())),
            method("values", "push", builder.number(1)),
            builder.module_builder.set(
                method("values", "at", builder.number(0)),
                builder.module_builder.labeled(
                    "__block",
                    builder.sequence(
                        method("values", "push", builder.number(1)),
                        builder.module_builder.return_to(
                            "__block", builder.module_builder.as_(builder.number(5), _lower_use(builder, "type_i32"))
                        ),
                    ),
                ),
            ),
            builder.return_(builder.number(0)),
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
