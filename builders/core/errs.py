"""errs.atz: deferred errors for host code (target hooks, const functions, other in-compiler code on the dynamic
target), so independent sub-results report their errors together instead of the first one alone. Failures are
results (`eresult`), never thrown: like the compiler's `Erb`, a collector gathers the errors of every independent
result, and the code returns them together once all have run.

- `collector(())` makes a collector: a `list(expr_err)`.
- `add((collector, result))` (a const function) adds the errors of `result` (an `eresult(T)`) to `collector` when it
  failed.

Host functions return the collected errors with `target_builder.fail_if_any` (in a failing host function or `as_er`) or
as `eresult(T).errs(c)`; `target_builder.deferred`/`deferred_m` bind independent results that way. Module-level code
throws them (its top level declares `list(expr_err)`).
"""

from ..source_builder import entry
from ..target_builder import (
    argument,
    and_bool,
    aspect_interface,
    body,
    cast_value,
    const_eval_in,
    const_function,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    error_code_value,
    errors_type,
    function_definition,
    function_implementation,
    loc,
    aspect_lookup,
    return_method,
    tuple_parts,
    unwrap_code_value_method,
    xx,
)
from . import values

FILE = "errs.atz"

TARGET = "errs"


def _ok_type(builder, name, result_type):
    """The `ok` variant's type of the eresult type `result_type` (statements binding it to `ok_type`, leaving the const
    function with an error when `result_type` is no eresult)."""
    union_aspect = aspect_interface(builder, "union")
    variant_key = builder.module_builder.types_constkey()

    def key_is(i, name):
        return builder.equal(
            builder.field(builder.call_method(builder.use("variants"), "get", builder.int_of(i)), "key"),
            builder.module_builder.as_(builder.string(name), variant_key),
        )

    return [
        builder.let("union_implementation", aspect_lookup(builder, xx(builder), result_type, union_aspect)),
        builder.if_only(
            builder.not_(builder.field(builder.use("union_implementation"), "is_some")),
            return_method(builder, error_code_value(builder, loc(builder), name + ": the result is not an eresult")),
        ),
        builder.let(
            "variants",
            builder.pipe(
                builder.field(builder.use("union_implementation"), "value"),
                builder.field(union_aspect, "variants"),
                builder.tuple(),
            ),
        ),
        builder.if_only(
            builder.not_(
                and_bool(
                    builder,
                    builder.equal(builder.field(builder.use("variants"), "len"), builder.int_of(3)),
                    and_bool(builder, key_is(0, "ok"), and_bool(builder, key_is(1, "errs"), key_is(2, "mixed"))),
                )
            ),
            return_method(builder, error_code_value(builder, loc(builder), name + ": the result is not an eresult")),
        ),
        builder.let(
            "ok_type", builder.field(builder.call_method(builder.use("variants"), "get", builder.int_of(0)), "type")
        ),
    ]


def _pair_argument(builder, name):
    """Statements reading the const function `name`'s argument `(collector, result)`: `collector_code_value` the
    collector, `result_code_value` the result, `result_type` its eresult type and `ok_type` the `ok` type, leaving with
    the parts' errors together."""
    return [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(builder, error_code_value(builder, loc(builder), name + ": argument has no value")),
        ),
        builder.let("tuple_parts", tuple_parts(builder, xx(builder), loc(builder), builder.use("argument_value"))),
        builder.if_only(
            builder.not_(
                and_bool(
                    builder,
                    builder.field(builder.use("tuple_parts"), "is_some"),
                    builder.equal(
                        builder.field(builder.field(builder.use("tuple_parts"), "value"), "len"), builder.int_of(2)
                    ),
                )
            ),
            return_method(
                builder,
                error_code_value(builder, loc(builder), name + ": argument must be a tuple (collector, result)"),
            ),
        ),
        builder.let(
            "collector_part",
            builder.call_method(builder.field(builder.use("tuple_parts"), "value"), "get", builder.int_of(0)),
        ),
        builder.let(
            "result_part",
            builder.call_method(builder.field(builder.use("tuple_parts"), "value"), "get", builder.int_of(1)),
        ),
        # Both parts' errors together.
        builder.let("part_errors", builder.list_new(builder.module_builder.builtin("types", "expr_err"))),
        *[
            builder.match_eresult(
                builder.use(part),
                "__part_errors",
                builder.sequence(),
                builder.foreach(
                    builder.use("__part_errors"),
                    "__error",
                    builder.push(builder.use("part_errors"), builder.use("__error")),
                ),
            )
            for part in ("collector_part", "result_part")
        ],
        builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use("part_errors"), "len"), builder.int_of(0))),
            return_method(builder, builder.eresult_errors(code_value_type(builder), builder.use("part_errors"))),
        ),
        builder.let(
            "collector_code_value",
            unwrap_code_value_method(
                builder,
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    errors_type(builder),
                    unwrap_code_value_method(builder, builder.use("collector_part")),
                ),
            ),
        ),
        builder.let("result_code_value", unwrap_code_value_method(builder, builder.use("result_part"))),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("result_code_value"))),
            return_method(builder, error_code_value(builder, loc(builder), name + ": the result has no value")),
        ),
        builder.let("result_type", code_value_value_type(builder, builder.use("result_code_value"))),
        *_ok_type(builder, name, builder.use("result_type")),
    ]


def _add(builder, statements):
    """`add((collector, result))`: the failure `result`'s errors go into the collector `collector`, staged in the
    caller; no value."""
    const_function(
        builder,
        statements,
        "add_definition",
        "errs.add",
        body(
            builder,
            *_pair_argument(builder, "errs.add"),
            builder.return_(
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(
                        builder.sequence(
                            builder.let(
                                "__collector", builder.module_builder.graft(builder.use("collector_code_value"))
                            ),
                            builder.match_eresult(
                                builder.module_builder.graft(builder.use("result_code_value")),
                                "__errors",
                                builder.sequence(),
                                builder.foreach(
                                    builder.use("__errors"),
                                    "__error",
                                    builder.push(builder.use("__collector"), builder.use("__error")),
                                ),
                            ),
                        )
                    ),
                )
            ),
        ),
    )


def module(builder):
    statements = []
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    function_definition(builder, statements, TARGET, "collector", builder.tuple(), errors_type(builder))
    function_implementation(
        builder,
        statements,
        "collector",
        body(builder, builder.return_(builder.list_new(builder.module_builder.builtin("types", "expr_err")))),
    )
    _add(builder, statements)
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(
            builder.record(
                entry("collector", builder.use("collector")),
                entry("add", builder.field(builder.use("add_definition"), "func")),
            )
        )
    )
    return statements
