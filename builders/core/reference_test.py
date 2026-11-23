"""The compiler's reference aspect (`eval.aspect_reference`) as the llvm target implements it (the pointer model,
docs/borrows-per-target-2026-11-20.md).

reference-test-lib.atz (target-blind): const functions over any argument whose type answers the aspect, calling it
as the borrow library will: `shared_read(x)` makes a shared reference to the place `x`, keeps it (`materialize`) and
reads it; `keep_mut(x)` the same with a mutable reference; `assign_through(x)` makes a mutable reference, writes the
constant 7 through it while it is still the place and reads the place back.

reference-test.atz: an llvm test app (llvm.app.AppTest) exiting with the count of failed checks: the shared read of an
i32 binding is its value; the assignment through a reference lands in the binding; a kept mutable reference to the
i32 binding is the binding itself (`keep_mut(x) = 9` lands); a kept mutable reference to a pointer reaches the pointee
(a store through `keep_mut(p).at(0)` is seen through `p`).
"""

from .. import target_mb as tm
from ..llvm.app import AppTest
from ..root_mode import APP
from ..target_mb import (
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

LIBRARY = "lib"
FUNCTIONS = ["shared_read", "keep_mut", "assign_through"]


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def _reference(builder, method, *fields):
    """The reference aspect `asp`'s `method` on `{xx, loc, fields...}`."""
    return interface_call(
        builder,
        builder.module_builder.eval_aspect_reference(),
        method,
        builder.use("asp"),
        builder.record(builder.entry("xx", xx(builder)), builder.entry("loc", loc(builder)), *fields),
    )


def _unwrap(builder, result):
    return tm.unwrap_code_value_method(builder, result)


def _constant_seven(builder):
    """The constant int 7 as a code value (the write converts it to the place's type)."""
    return _unwrap(
        builder,
        tm.const_eval_in(
            builder,
            xx(builder),
            loc(builder),
            builder.stage(
                builder.lower(builder.module_builder.as_(builder.number(7), builder.module_builder.types_int()))
            ),
        ),
    )


def _reference_function(builder, top, name, *statements):
    """A const function `name` over `arg.argument` with the aspect of its type bound as `asp`, running `stmts`."""
    const_function(
        builder,
        top,
        name + "_b",
        "reference-test." + name,
        body(
            builder,
            builder.let("argv", argument(builder, "argument")),
            builder.if_only(
                builder.not_(tm.code_value_has_value(builder, builder.use("argv"))),
                tm.return_method(
                    builder,
                    error_code_value(builder, loc(builder), "reference-test." + name + ": argument has no value"),
                ),
            ),
            builder.let(
                "ak",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("argv")),
                    builder.module_builder.eval_aspect_reference(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("ak"), "is_some")),
                tm.return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string("reference-test." + name + ": "),
                            tm.type_description(builder, code_value_value_type(builder, builder.use("argv"))),
                            builder.string(" has no reference aspect"),
                        ),
                    ),
                ),
            ),
            builder.let("asp", builder.field(builder.use("ak"), "value")),
            *statements,
        ),
    )


def _read_kept(builder, kind):
    """Statements making a reference of `kind` to the argument, keeping it and returning the read of the kept one."""
    return [
        builder.let(
            "r",
            _unwrap(
                builder,
                _reference(builder, "make", builder.entry("cv", builder.use("argv")), builder.entry("kind", kind)),
            ),
        ),
        builder.let(
            "m",
            _unwrap(
                builder,
                _reference(builder, "materialize", builder.entry("cv", builder.use("r")), builder.entry("kind", kind)),
            ),
        ),
        builder.return_(_reference(builder, "read", builder.entry("cv", builder.use("m")))),
    ]


def _library(builder):
    top = [builder.let("d", builder.define())]
    _reference_function(
        builder, top, "shared_read", *_read_kept(builder, builder.module_builder.eval_reference_kind_ref())
    )
    _reference_function(
        builder, top, "keep_mut", *_read_kept(builder, builder.module_builder.eval_reference_kind_mut())
    )
    _reference_function(
        builder,
        top,
        "assign_through",
        builder.let(
            "r",
            _unwrap(
                builder,
                _reference(
                    builder,
                    "make",
                    builder.entry("cv", builder.use("argv")),
                    builder.entry("kind", builder.module_builder.eval_reference_kind_mut()),
                ),
            ),
        ),
        builder.let("v", _constant_seven(builder)),
        builder.let(
            "code",
            tm.unwrap_method(
                builder,
                _reference(
                    builder, "write", builder.entry("cv", builder.use("r")), builder.entry("value", builder.use("v"))
                ),
                builder.module_builder.types_code_value(),
            ),
        ),
        builder.let("after", _unwrap(builder, _reference(builder, "read", builder.entry("cv", builder.use("r"))))),
        builder.return_(
            ok_code_value(
                builder, code_value_of(builder, builder.use("code"), code_value_value(builder, builder.use("after")))
            )
        ),
    )
    top.append(builder.finish(builder.use("d")))
    top.append(
        builder.return_(
            builder.record(
                *[builder.entry(name, builder.field(builder.use(name + "_b"), "func")) for name in FUNCTIONS]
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
        builder.let("x", builder.module_builder.as_(builder.number(5), lower_use("t_i32"))),
        check(builder.equal(builder.call(shared_read, builder.use("x")), builder.number(5))),
        builder.let("a1", builder.call(assign_through, builder.use("x"))),
        check(builder.equal(builder.use("x"), builder.number(7))),
        check(builder.equal(builder.use("a1"), builder.number(7))),
        # the pointer model keeps every reference: the kept one is the binding itself
        builder.module_builder.set(builder.call(keep_mut, builder.use("x")), builder.number(9)),
        check(builder.equal(builder.use("x"), builder.number(9))),
        # a kept mutable reference to a pointer reaches the pointee
        builder.let(
            "p",
            tm.convert(
                builder, lower_use("ptr_cast"), builder.call(lower_use("key"), builder.tuple()), lower_use("t_pi32")
            ),
        ),
        builder.module_builder.set(tm.pointer_at(builder, builder.use("p"), builder.number(0)), builder.number(3)),
        builder.module_builder.set(
            tm.pointer_at(builder, builder.call(keep_mut, builder.use("p")), builder.number(0)), builder.number(11)
        ),
        check(builder.equal(tm.pointer_at(builder, builder.use("p"), builder.number(0)), builder.number(11))),
    ]
    return out


def module(builder, kind):
    if kind == LIBRARY:
        return _library(builder)
    assert kind == APP, kind
    app = AppTest(builder)
    app.let("lib", builder.import_local("lib", "reference-test-lib.atz"))
    app.ptr("t_pi32", "t_i32")
    app.let("ptr_cast", builder.field(app.lib_v(), "ptr_cast"))
    # A memory block to point into: the module's SipHash key block (an alloc dependency of its own).
    app.let("key", builder.call_method(builder.use(app.mod), "siphash_key", builder.tuple()))
    check = app.lower()
    return app.finish(_checks(builder, check))
