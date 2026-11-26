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
    error_code_value,
    loc,
    aspect_lookup,
    ok_code_value,
    xx,
    body,
)

LIBRARY = "library"
FUNCTIONS = ["shared_read", "keep_mutable", "assign_through"]


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def _reference(builder, method, *fields):
    """The reference aspect `aspect`'s `method` on `{xx, loc, fields...}`."""
    return interface_call(
        builder,
        builder.module_builder.eval_aspect_reference(),
        method,
        builder.use("aspect"),
        builder.record(builder.entry("xx", xx(builder)), builder.entry("loc", loc(builder)), *fields),
    )


def _unwrap(builder, result):
    return target_builder.unwrap_code_value_method(builder, result)


def _constant_seven(builder):
    """The constant int 7 as a code value (the write converts it to the place's type)."""
    return _unwrap(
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


def _reference_function(builder, top, name, *statements):
    """A const function `name` over `arg.argument` with the aspect of its type bound as `aspect`, running
    `statements`."""
    const_function(
        builder,
        top,
        name + "_definition",
        "reference_test." + name,
        body(
            builder,
            builder.let("argument_value", argument(builder, "argument")),
            builder.if_only(
                builder.not_(target_builder.code_value_has_value(builder, builder.use("argument_value"))),
                target_builder.return_method(
                    builder,
                    error_code_value(builder, loc(builder), "reference_test." + name + ": argument has no value"),
                ),
            ),
            builder.let(
                "aspect_found",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("argument_value")),
                    builder.module_builder.eval_aspect_reference(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("aspect_found"), "is_some")),
                target_builder.return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string("reference_test." + name + ": "),
                            target_builder.type_description(
                                builder, code_value_value_type(builder, builder.use("argument_value"))
                            ),
                            builder.string(" has no reference aspect"),
                        ),
                    ),
                ),
            ),
            builder.let("aspect", builder.field(builder.use("aspect_found"), "value")),
            *statements,
        ),
    )


def _read_kept(builder, kind):
    """Statements making a reference of `kind` to the argument, keeping it and returning the read of the kept one."""
    return [
        builder.let(
            "reference",
            _unwrap(
                builder,
                _reference(
                    builder, "make", builder.entry("cv", builder.use("argument_value")), builder.entry("kind", kind)
                ),
            ),
        ),
        builder.let(
            "kept",
            _unwrap(
                builder,
                _reference(
                    builder, "materialize", builder.entry("cv", builder.use("reference")), builder.entry("kind", kind)
                ),
            ),
        ),
        builder.return_(_reference(builder, "read", builder.entry("cv", builder.use("kept")))),
    ]


def _library(builder):
    top = [builder.let("definer", builder.define())]
    _reference_function(
        builder, top, "shared_read", *_read_kept(builder, builder.module_builder.eval_reference_kind_ref())
    )
    _reference_function(
        builder, top, "keep_mutable", *_read_kept(builder, builder.module_builder.eval_reference_kind_mut())
    )
    _reference_function(
        builder,
        top,
        "assign_through",
        builder.let(
            "reference",
            _unwrap(
                builder,
                _reference(
                    builder,
                    "make",
                    builder.entry("cv", builder.use("argument_value")),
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
            "after", _unwrap(builder, _reference(builder, "read", builder.entry("cv", builder.use("reference"))))
        ),
        builder.return_(
            ok_code_value(
                builder, code_value_of(builder, builder.use("code"), code_value_value(builder, builder.use("after")))
            )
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
