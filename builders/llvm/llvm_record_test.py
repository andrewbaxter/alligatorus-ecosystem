"""llvm-record-test.atz: an app checking the llvm target's composites: a record literal whose fields are llvm values
is an `llvm.record` value (a named aggregate: bound, projected by name, passed and returned whole), a literal mixing
llvm values and constants holds the constants in its type, a constant record casts to a record type, and a tuple
literal of llvm values is an `llvm.tuple` value without a cast; the exit status is the number of failed checks.
"""

from ..root_mode import APP, root_mode_finish
from ..target_mb import library_function_implementation
from .app import fails_check, llvm_setup


def module(builder):
    top = []
    llvm_setup(builder, top)
    top.append(
        builder.let(
            "pt_t",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(builder.entry("x", builder.use("t_i32")), builder.entry("y", builder.use("t_i32"))),
            ),
        )
    )
    top.append(
        builder.let(
            "pair_t",
            builder.call(
                builder.field(builder.use("llvm"), "tuple"), builder.tuple(builder.use("t_i32"), builder.use("t_i32"))
            ),
        )
    )
    for name, params, ret in [
        ("mk_fn_t", ["t_i32"], "pt_t"),
        ("sum_fn_t", ["pt_t"], "t_i32"),
        ("diff_fn_t", ["pair_t"], "t_i32"),
        ("main_fn_t", [], "t_i32"),
    ]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "fn"),
                    builder.record(
                        builder.entry("params", builder.tuple(*[builder.use(pn) for pn in params])),
                        builder.entry("ret", builder.use(ret)),
                    ),
                ),
            )
        )
    for name, param, fn_t in [
        ("mk", "n", "mk_fn_t"),
        ("sum", "p", "sum_fn_t"),
        ("diff", "q", "diff_fn_t"),
    ]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "func_declare"),
                    builder.record(
                        builder.entry("name", builder.string(name)),
                        builder.entry("params", builder.tuple(builder.string(param))),
                        builder.entry("ty", builder.use(fn_t)),
                    ),
                ),
            )
        )

    def lo(name):
        return builder.lower(builder.use(name))

    def impl(name, body):
        library_function_implementation(builder, top, builder.use("llvm"), name, body)

    def fld(base, name):
        return builder.module_builder.field(base, builder.string(name))

    def i32(n):
        return builder.module_builder.as_(builder.number(n), lo("t_i32"))

    n = builder.use("n")
    # mk(n) = {x: n, y: n + 2} (the literal names y first: the record's layout is by name); sum(p) = p.x + p.y;
    # diff(q) = q.1 - q.0.
    impl(
        "mk",
        builder.module_builder.as_(
            builder.record(
                builder.entry("y", builder.module_builder.operator_add(n, builder.number(2))), builder.entry("x", n)
            ),
            lo("pt_t"),
        ),
    )
    impl("sum", builder.module_builder.operator_add(fld(builder.use("p"), "x"), fld(builder.use("p"), "y")))
    impl(
        "diff",
        builder.module_builder.operator_sub(
            builder.module_builder.field(builder.use("q"), builder.number(1)),
            builder.module_builder.field(builder.use("q"), builder.number(0)),
        ),
    )

    check = fails_check(builder)

    def mk(k):
        return builder.call(lo("mk"), i32(k))

    body = builder.sequence(
        builder.let("fails", i32(0)),
        builder.let("r", mk(5)),
        check(builder.equal(fld(builder.use("r"), "x"), builder.number(5))),
        check(builder.equal(fld(builder.use("r"), "y"), builder.number(7))),
        check(builder.equal(builder.call(lo("sum"), mk(10)), builder.number(22))),
        builder.let("m", i32(3)),
        builder.let(
            "s",
            builder.record(
                builder.entry("x", builder.use("m")),
                builder.entry("y", builder.module_builder.operator_mul(builder.use("m"), builder.number(4))),
            ),
        ),
        check(builder.equal(fld(builder.use("s"), "y"), builder.number(12))),
        check(builder.equal(builder.call(lo("sum"), builder.use("s")), builder.number(15))),
        builder.let("h", builder.record(builder.entry("x", builder.use("m")), builder.entry("y", builder.number(100)))),
        check(builder.equal(fld(builder.use("h"), "y"), builder.number(100))),
        check(builder.equal(builder.call(lo("sum"), builder.use("h")), builder.number(103))),
        check(
            builder.equal(
                builder.call(
                    lo("sum"),
                    builder.module_builder.as_(
                        builder.record(builder.entry("x", builder.number(1)), builder.entry("y", builder.number(2))),
                        lo("pt_t"),
                    ),
                ),
                builder.number(3),
            )
        ),
        builder.let(
            "t",
            builder.tuple(builder.use("m"), builder.module_builder.operator_add(builder.use("m"), builder.number(2))),
        ),
        check(builder.equal(builder.module_builder.field(builder.use("t"), builder.number(1)), builder.number(5))),
        check(builder.equal(builder.call(lo("diff"), builder.use("t")), builder.number(2))),
        # A bound record and a bound tuple reassigned whole (the new value lands component by component), and a
        # bound record's field reassigned through the projection.
        builder.module_builder.set(builder.use("r"), mk(20)),
        check(builder.equal(fld(builder.use("r"), "y"), builder.number(22))),
        builder.module_builder.set(
            builder.use("t"),
            builder.tuple(builder.use("m"), builder.module_builder.operator_mul(builder.use("m"), builder.number(5))),
        ),
        check(builder.equal(builder.call(lo("diff"), builder.use("t")), builder.number(12))),
        builder.module_builder.set(fld(builder.use("r"), "x"), i32(1)),
        check(builder.equal(builder.call(lo("sum"), builder.use("r")), builder.number(23))),
        builder.return_(builder.use("fails")),
    )
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    builder.entry("mod", builder.use("ll")),
                    builder.entry("params", builder.tuple()),
                    builder.entry("ty", builder.use("main_fn_t")),
                    builder.entry("body", builder.stage(body)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("ll")))
    return top
