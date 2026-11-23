"""errs.atz: deferred errors for host code (target hooks, const functions, other in-compiler code on the dynamic
target), so independent sub-results report their errors together instead of the first one alone. Failures are
results (`eresult`), never thrown: like the compiler's `Erb`, a collector gathers the errors of every independent
result, and the code returns them together once all have run.

- `collector(())` makes a collector: a `list(expr_err)`.
- `add((c, res))` (a const function) adds the errors of the result `res` (an `eresult(T)`) to `c` when it failed.

Host functions return the collected errors with `target_mb.fail_if_any` (in a failing host function or `as_er`) or
as `eresult(T).errs(c)`; `target_mb.deferred`/`deferred_m` bind independent results that way. Module-level code
throws them (its top level declares `list(expr_err)`).
"""

from ..eco_mb import entry
from ..target_mb import (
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
    """The `ok` variant's type of the eresult type `rt` (statements binding it to `okt`, leaving the const function
    with an error when `rt` is no eresult)."""
    union_aspect = aspect_interface(builder, "union")
    variant_key = builder.module_builder.types_constkey()

    def key_is(i, name):
        return builder.equal(
            builder.field(builder.call_method(builder.use("vs"), "get", builder.int_of(i)), "key"),
            builder.module_builder.as_(builder.string(name), variant_key),
        )

    return [
        builder.let("uk", aspect_lookup(builder, xx(builder), result_type, union_aspect)),
        builder.if_only(
            builder.not_(builder.field(builder.use("uk"), "is_some")),
            return_method(builder, error_code_value(builder, loc(builder), name + ": the result is not an eresult")),
        ),
        builder.let(
            "vs",
            builder.pipe(
                builder.field(builder.use("uk"), "value"), builder.field(union_aspect, "variants"), builder.tuple()
            ),
        ),
        builder.if_only(
            builder.not_(
                and_bool(
                    builder,
                    builder.equal(builder.field(builder.use("vs"), "len"), builder.int_of(3)),
                    and_bool(builder, key_is(0, "ok"), and_bool(builder, key_is(1, "errs"), key_is(2, "mixed"))),
                )
            ),
            return_method(builder, error_code_value(builder, loc(builder), name + ": the result is not an eresult")),
        ),
        builder.let("okt", builder.field(builder.call_method(builder.use("vs"), "get", builder.int_of(0)), "type")),
    ]


def _pair_argument(builder, name):
    """Statements reading the const function `name`'s argument `(collector, result)`: `ccv` the collector, `rcv` the
    result, `rt` its eresult type and `okt` the `ok` type, leaving with the parts' errors together."""
    return [
        builder.let("argv", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(builder, error_code_value(builder, loc(builder), name + ": argument has no value")),
        ),
        builder.let("tk", tuple_parts(builder, xx(builder), loc(builder), builder.use("argv"))),
        builder.if_only(
            builder.not_(
                and_bool(
                    builder,
                    builder.field(builder.use("tk"), "is_some"),
                    builder.equal(builder.field(builder.field(builder.use("tk"), "value"), "len"), builder.int_of(2)),
                )
            ),
            return_method(
                builder,
                error_code_value(builder, loc(builder), name + ": argument must be a tuple (collector, result)"),
            ),
        ),
        builder.let("cpart", builder.call_method(builder.field(builder.use("tk"), "value"), "get", builder.int_of(0))),
        builder.let("rpart", builder.call_method(builder.field(builder.use("tk"), "value"), "get", builder.int_of(1))),
        # Both parts' errors together.
        builder.let("perrs", builder.list_new(builder.module_builder.builtin("types", "expr_err"))),
        *[
            builder.match_eresult(
                builder.use(part),
                "__pe",
                builder.sequence(),
                builder.foreach(builder.use("__pe"), "__e", builder.push(builder.use("perrs"), builder.use("__e"))),
            )
            for part in ("cpart", "rpart")
        ],
        builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use("perrs"), "len"), builder.int_of(0))),
            return_method(builder, builder.eresult_errors(code_value_type(builder), builder.use("perrs"))),
        ),
        builder.let(
            "ccv",
            unwrap_code_value_method(
                builder,
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    errors_type(builder),
                    unwrap_code_value_method(builder, builder.use("cpart")),
                ),
            ),
        ),
        builder.let("rcv", unwrap_code_value_method(builder, builder.use("rpart"))),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("rcv"))),
            return_method(builder, error_code_value(builder, loc(builder), name + ": the result has no value")),
        ),
        builder.let("rt", code_value_value_type(builder, builder.use("rcv"))),
        *_ok_type(builder, name, builder.use("rt")),
    ]


def _add(builder, statements):
    """`add((c, res))`: the failure `res`'s errors go into the collector `c`, staged in the caller; no value."""
    const_function(
        builder,
        statements,
        "add_b",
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
                            builder.let("__c", builder.module_builder.graft(builder.use("ccv"))),
                            builder.match_eresult(
                                builder.module_builder.graft(builder.use("rcv")),
                                "__x",
                                builder.sequence(),
                                builder.foreach(
                                    builder.use("__x"), "__e", builder.push(builder.use("__c"), builder.use("__e"))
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
    statements.append(builder.let("d", builder.define()))
    statements.append(builder.option_type_let())
    function_definition(builder, statements, TARGET, "collector", builder.tuple(), errors_type(builder))
    function_implementation(
        builder,
        statements,
        "collector",
        body(builder, builder.return_(builder.list_new(builder.module_builder.builtin("types", "expr_err")))),
    )
    _add(builder, statements)
    statements.append(builder.finish(builder.use("d")))
    statements.append(
        builder.return_(
            builder.record(
                entry("collector", builder.use("collector")),
                entry("add", builder.field(builder.use("add_b"), "func")),
            )
        )
    )
    return statements
