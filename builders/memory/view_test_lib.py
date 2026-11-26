"""view_test_library_llvm.atz: a test library (loans_test's): `view.of(b)`, for a constant borrow type `b`
(lifetimes.atz), is a handle type over `b` (target_builder's `handle_type`, made from its representation) whose one
place `number` is the field `number` of the borrowed record: the shape of a library state handle over a record's mutable
borrow (json_llvm.atz's parser places). A loaded borrow binding converts to it by its own conversion to `b` first, so
the reservation its load holds ends there, and the handle ends the one the conversion's borrow holds (loans_test
`view`)."""

from ..core import values
from ..source_builder import entry
from ..target_builder import (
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

FILE = "view_test_library_llvm.atz"


def module(builder):
    target = TargetLlvm()
    out = []
    target.imports(builder, out)
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    out.append(builder.let("definer", builder.define()))
    out.append(builder.option_type_let())
    handle_type(
        builder,
        out,
        "view",
        "view_interface",
        "record view",
        [entry("record_mutable", eval_type(builder))],
        {"number": lambda self_as: builder.field(self_as("record_mutable"), "number")},
        [],
        under="record_mutable",
    )
    parts = [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(builder, error_code_value(builder, loc(builder), "view.of: argument has no value")),
        ),
        *const_type_argument(builder, "view.of", builder.use("argument_value"), "record_mutable"),
        builder.let(
            "view_type",
            builder.module_builder.as_(
                construct(builder, "view", entry("record_mutable", builder.use("record_mutable"))),
                builder.module_builder.eval_type(),
            ),
        ),
        builder.return_(
            builder.eresult_ok(
                builder.module_builder.types_code_value(),
                unwrap_code_value_method(
                    builder,
                    const_eval_in(
                        builder, xx(builder), loc(builder), builder.stage(builder.lower(builder.use("view_type")))
                    ),
                ),
            )
        ),
    ]
    const_function(builder, out, "of_definition", "view.of", body(builder, *parts), result="type", argument_spec="type")
    out.append(builder.finish(builder.use("definer")))
    out.append(builder.return_(builder.record(entry("of", builder.field(builder.use("of_definition"), "func")))))
    return out
