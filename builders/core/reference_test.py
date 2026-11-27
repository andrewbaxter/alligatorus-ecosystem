"""The compiler's reference aspect (`eval.aspect_reference`) as the llvm target implements it (the pointer model,
docs/borrows-per-target-2026-11-20.md).

reference_test_library.atz (target-blind): const functions over any argument whose type answers the aspect, calling it
as the borrow library will: `shared_read(place)` makes a shared reference to the place `place`, keeps it (`materialize`)
and reads it; `keep_mutable(place)` the same with a mutable reference; `assign_through(place)` makes a mutable
reference, writes the constant 7 through it while it is still the place and reads the place back.

reference_test.atz: an llvm test app (llvm.app.AppTest) exiting with the count of failed checks: the shared read of an
i32 binding is its value; the assignment through a reference lands in the binding; a kept mutable reference to the i32
binding is the binding itself (`keep_mutable(integer) = 9` lands); a kept mutable reference to a pointer reaches the
pointee (a store through `keep_mutable(pointer).at(0)` is seen through `pointer`).
"""

from .. import target_builder
from ..llvm.app import AppTest
from ..root_mode import APP
from ..target_builder import (
    argument,
    interface_call,
    const_function,
    code_value_value_type,
    code_value_value,
    code_value_of,
    fail_error,
    function_definition,
    function_fails,
    function_implementation,
    loc,
    must_ok,
    aspect_lookup,
    ok_code_value,
    xx,
    body,
)

LIBRARY = "library"
FUNCTIONS = ["shared_read", "keep_mutable", "assign_through"]


def _reference(builder, method, *fields):
    """The reference aspect `aspect`'s `method` on `{xx, loc, fields...}`."""
    return interface_call(
        builder,
        builder.module_builder.eval_aspect_reference(),
        method,
        builder.use("aspect"),
        builder.record(builder.entry("xx", xx(builder)), builder.entry("loc", loc(builder)), *fields),
    )


def _constant_seven(builder):
    """The constant int 7 as a code value (the write converts it to the place's type)."""
    return target_builder.unwrap_code_value_method(
        builder,
        target_builder.const_eval_in(
            builder,
            xx(builder),
            loc(builder),
            builder.stage(
                builder.lower(builder.module_builder.as_(builder.number(7), builder.module_builder.types_int()))
            ),
        ),
    )


def _call(builder, name, *fields):
    """The module's host function `name` on `{xx, loc, cv: the const function's argument, fields...}`."""
    return builder.call(
        builder.lower(builder.use(name)),
        builder.record(
            builder.entry("xx", xx(builder)),
            builder.entry("loc", loc(builder)),
            builder.entry("cv", argument(builder, "argument")),
            *fields,
        ),
    )


def _host_functions(builder, top):
    """`reference_of({xx, loc, cv, name})`: the reference aspect of the type of `cv`'s value, failing (as the const
    function `name`) when it has no value or the type no reference aspect. `read_kept({xx, loc, cv, name, kind})`: the
    read of a kept reference of `kind` made to `cv`."""
    xx_loc_cv_name = [
        builder.entry("xx", target_builder.xx_type(builder)),
        builder.entry("loc", target_builder.loc_type(builder)),
        builder.entry("cv", target_builder.code_value_type(builder)),
        builder.entry("name", target_builder.string_type(builder)),
    ]
    function_definition(
        builder,
        top,
        "reference_test",
        "reference_of",
        builder.record(*xx_loc_cv_name),
        builder.module_builder.eval_aspect_reference(),
    )
    function_fails(builder, "reference_of")
    function_definition(
        builder,
        top,
        "reference_test",
        "read_kept",
        builder.record(
            *xx_loc_cv_name, builder.entry("kind", builder.module_builder.builtin("types", "reference_kind"))
        ),
        target_builder.code_value_type(builder),
    )
    function_fails(builder, "read_kept")

    def message(text):
        return builder.concatenate(builder.string("reference_test."), argument(builder, "name"), builder.string(text))

    function_implementation(
        builder,
        top,
        "reference_of",
        body(
            builder,
            builder.if_only(
                builder.not_(target_builder.code_value_has_value(builder, argument(builder, "cv"))),
                fail_error(builder, loc(builder), message(": argument has no value")),
            ),
            builder.let(
                "aspect_found",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, argument(builder, "cv")),
                    builder.module_builder.eval_aspect_reference(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("aspect_found"), "is_some")),
                fail_error(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        message(": "),
                        target_builder.type_description(
                            builder, code_value_value_type(builder, argument(builder, "cv"))
                        ),
                        builder.string(" has no reference aspect"),
                    ),
                ),
            ),
            builder.return_(builder.field(builder.use("aspect_found"), "value")),
        ),
    )
    function_implementation(
        builder,
        top,
        "read_kept",
        body(
            builder,
            builder.let(
                "aspect",
                builder.call(
                    builder.lower(builder.use("reference_of")),
                    builder.record(
                        *[builder.entry(key, argument(builder, key)) for key in ["xx", "loc", "cv", "name"]]
                    ),
                ),
            ),
            builder.let(
                "reference",
                must_ok(
                    builder,
                    _reference(
                        builder,
                        "make",
                        builder.entry("cv", argument(builder, "cv")),
                        builder.entry("kind", argument(builder, "kind")),
                    ),
                ),
            ),
            builder.let(
                "kept",
                must_ok(
                    builder,
                    _reference(
                        builder,
                        "materialize",
                        builder.entry("cv", builder.use("reference")),
                        builder.entry("kind", argument(builder, "kind")),
                    ),
                ),
            ),
            builder.return_(must_ok(builder, _reference(builder, "read", builder.entry("cv", builder.use("kept"))))),
        ),
    )


def _read_kept_function(builder, top, name, kind):
    """The const function `name`: `read_kept` of its argument with `kind`."""
    const_function(
        builder,
        top,
        name + "_definition",
        "reference_test." + name,
        body(
            builder,
            builder.return_(
                _call(builder, "read_kept", builder.entry("name", builder.string(name)), builder.entry("kind", kind))
            ),
        ),
    )


def _library(builder):
    top = [builder.let("definer", builder.define()), builder.option_type_let()]
    _host_functions(builder, top)
    _read_kept_function(builder, top, "shared_read", builder.module_builder.eval_reference_kind_ref())
    _read_kept_function(builder, top, "keep_mutable", builder.module_builder.eval_reference_kind_mut())
    const_function(
        builder,
        top,
        "assign_through_definition",
        "reference_test.assign_through",
        body(
            builder,
            builder.let(
                "aspect",
                target_builder.unwrap_code_value_method(
                    builder, _call(builder, "reference_of", builder.entry("name", builder.string("assign_through")))
                ),
            ),
            builder.let(
                "reference",
                target_builder.unwrap_code_value_method(
                    builder,
                    _reference(
                        builder,
                        "make",
                        builder.entry("cv", argument(builder, "argument")),
                        builder.entry("kind", builder.module_builder.eval_reference_kind_mut()),
                    ),
                ),
            ),
            builder.let("seven", _constant_seven(builder)),
            builder.let(
                "code",
                target_builder.unwrap_method(
                    builder,
                    _reference(
                        builder,
                        "write",
                        builder.entry("cv", builder.use("reference")),
                        builder.entry("value", builder.use("seven")),
                    ),
                    builder.module_builder.types_code_value(),
                ),
            ),
            builder.let(
                "after",
                target_builder.unwrap_code_value_method(
                    builder, _reference(builder, "read", builder.entry("cv", builder.use("reference")))
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    code_value_of(builder, builder.use("code"), code_value_value(builder, builder.use("after"))),
                )
            ),
        ),
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                *[builder.entry(name, builder.field(builder.use(name + "_definition"), "func")) for name in FUNCTIONS]
            )
        )
    )
    return top


def _checks(builder, check):
    """The program's statements over `check` (llvm.app.AppTest: a failed check counted)."""
    library = builder.use("lib")
    shared_read, keep_mut, assign_through = [builder.lower(builder.field(library, name)) for name in FUNCTIONS]
    lower_use = lambda name: builder.lower(builder.use(name))  # noqa: E731
    out = [
        builder.let("integer", builder.module_builder.as_(builder.number(5), lower_use("type_i32"))),
        check(builder.equal(builder.call(shared_read, builder.use("integer")), builder.number(5))),
        builder.let("assigned", builder.call(assign_through, builder.use("integer"))),
        check(builder.equal(builder.use("integer"), builder.number(7))),
        check(builder.equal(builder.use("assigned"), builder.number(7))),
        # the pointer model keeps every reference: the kept one is the binding itself
        builder.module_builder.set(builder.call(keep_mut, builder.use("integer")), builder.number(9)),
        check(builder.equal(builder.use("integer"), builder.number(9))),
        # a kept mutable reference to a pointer reaches the pointee
        builder.let(
            "pointer",
            target_builder.convert(
                builder,
                lower_use("pointer_cast"),
                builder.call(lower_use("key"), builder.tuple()),
                lower_use("type_pointer_i32"),
            ),
        ),
        builder.module_builder.set(
            target_builder.pointer_at(builder, builder.use("pointer"), builder.number(0)), builder.number(3)
        ),
        builder.module_builder.set(
            target_builder.pointer_at(builder, builder.call(keep_mut, builder.use("pointer")), builder.number(0)),
            builder.number(11),
        ),
        check(
            builder.equal(
                target_builder.pointer_at(builder, builder.use("pointer"), builder.number(0)), builder.number(11)
            )
        ),
    ]
    return out


def module(builder, kind):
    if kind == LIBRARY:
        return _library(builder)
    assert kind == APP, kind
    app = AppTest(builder)
    app.let("lib", builder.import_local("lib", "reference_test_library.atz"))
    app.pointer_type("type_pointer_i32", "type_i32")
    app.let("pointer_cast", builder.field(app.target_use(), "pointer_cast"))
    # A memory block to point into: the module's SipHash key block (an alloc dependency of its own).
    app.let("key", builder.call_method(builder.use(app.module_name), "siphash_key", builder.tuple()))
    check = app.top_start()
    return app.finish(_checks(builder, check))
