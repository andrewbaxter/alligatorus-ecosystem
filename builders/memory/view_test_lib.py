"""view-test-lib-llvm.atz: a test library (loans-test's): `view.of(b)`, for a constant borrow type `b`
(lifetimes.atz), is a handle type over `b` (target_mb's `handle_type`, made from its representation) whose one place
`n` is the field `n` of the borrowed record: the shape of a library state handle over a record's mutable borrow
(json-llvm.atz's parser places). A loaded borrow binding converts to it by its own conversion to `b` first, so the
reservation its load holds ends there, and the handle ends the one the conversion's borrow holds (loans-test
`view`)."""

from ..core import values
from ..eco_mb import entry
from ..target_mb import (
    TargetLlvm,
    argument,
    body,
    const_eval_in,
    const_function,
    const_type_argument,
    code_value_has_value,
    error_code_value,
    handle_type,
    loc,
    construct,
    return_method,
    eval_type,
    unwrap_code_value_method,
    xx,
)

FILE = "view-test-lib-llvm.atz"


def module(builder):
    target = TargetLlvm()
    out = []
    target.imports(builder, out)
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    out.append(builder.let("d", builder.define()))
    out.append(builder.option_type_let())
    handle_type(
        builder,
        out,
        "vw",
        "vw_m",
        "record view",
        [entry("rm", eval_type(builder))],
        {"n": lambda self_as: builder.field(self_as("rm"), "n")},
        [],
        under="rm",
    )
    parts = [
        builder.let("argv", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(builder, error_code_value(builder, loc(builder), "view.of: argument has no value")),
        ),
        *const_type_argument(builder, "view.of", builder.use("argv"), "rm"),
        builder.let(
            "vw_t",
            builder.module_builder.as_(
                construct(builder, "vw", entry("rm", builder.use("rm"))), builder.module_builder.eval_type()
            ),
        ),
        builder.return_(
            builder.eresult_ok(
                builder.module_builder.types_code_value(),
                unwrap_code_value_method(
                    builder,
                    const_eval_in(
                        builder, xx(builder), loc(builder), builder.stage(builder.lower(builder.use("vw_t")))
                    ),
                ),
            )
        ),
    ]
    const_function(builder, out, "of_b", "view.of", body(builder, *parts), result="type", arg="type")
    out.append(builder.finish(builder.use("d")))
    out.append(builder.return_(builder.record(entry("of", builder.field(builder.use("of_b"), "func")))))
    return out
