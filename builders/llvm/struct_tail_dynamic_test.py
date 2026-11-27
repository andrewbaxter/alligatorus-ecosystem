"""struct_tail_dynamic_library.atz and struct_tail_dynamic_test.atz: `llvm.tail` and `llvm.struct_tail` called by
host code over a dynamic argument. The library's host function `tail_struct` builds the struct `tail_record` (fields
`size`, `value`, all i32) with a tail viewed as `words` (i32) after `value`, its alignment the function's argument; the
library's const function `struct_type` runs it at its caller's compile and yields the struct type as a constant. The
app lays the struct over a static block of four i32: `value` is the block's second word, `words` starts at its third.
The app exits with the number of failed checks (2)."""

from .. import target_builder
from ..source_builder import entry
from .app import AppTest

LIBRARY = "struct_tail_dynamic_library.atz"
LIBRARY_PART = "library"


def _library(builder):
    module_builder = builder.module_builder
    top = [builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz"))]
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())

    def llvm(name):
        return builder.field(builder.lower(builder.use("llvm")), name)

    def field(key):
        return builder.call(
            llvm("field"), builder.record(entry("key", builder.string(key)), entry("type", llvm("i32")))
        )

    errors = builder.option_type_some(target_builder.errors_type(builder))
    top.append(
        builder.let("tail_struct_definition", builder.define_function(builder.use("definer"), "library.tail_struct"))
    )
    top.append(
        builder.function_implementation(
            builder.use("tail_struct_definition"),
            builder.record(entry("align", module_builder.types_int())),
            builder.option_type_some(module_builder.eval_type()),
            errors,
            builder.stage(
                target_builder.body(
                    builder,
                    builder.return_(
                        builder.call(
                            llvm("struct_tail"),
                            builder.record(
                                entry("name", builder.string("tail_record")),
                                entry("fields", builder.tuple(field("size"), field("value"))),
                                entry(
                                    "tail",
                                    builder.call(
                                        llvm("tail"),
                                        builder.record(
                                            entry("views", builder.tuple(field("words"))),
                                            entry("next", builder.string("next")),
                                            entry("after", builder.string("value")),
                                            entry("len", builder.tuple(builder.string("size"))),
                                            entry("align", target_builder.argument(builder, "align")),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                )
            ),
        )
    )
    top.append(builder.let("tail_struct", builder.field(builder.use("tail_struct_definition"), "func")))
    top.append(
        builder.let(
            "struct_type_definition",
            builder.call_method(builder.use("definer"), "const_func", builder.string("library.struct_type")),
        )
    )
    top.append(
        builder.call_method(
            builder.use("struct_type_definition"),
            "impl",
            builder.record(
                entry(
                    "impl_body",
                    builder.stage(
                        target_builder.body(
                            builder,
                            builder.let(
                                "type",
                                builder.call(
                                    builder.lower(builder.use("tail_struct")),
                                    builder.record(entry("align", builder.number(4))),
                                ),
                            ),
                            target_builder.return_method(
                                builder,
                                target_builder.ok_code_value(
                                    builder,
                                    target_builder.unwrap_code_value_method(
                                        builder,
                                        target_builder.const_eval_in(
                                            builder,
                                            target_builder.xx(builder),
                                            target_builder.loc(builder),
                                            builder.stage(builder.lower(builder.use("type"))),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
                entry("exception_type", errors),
                entry("description", builder.option_none(module_builder.types_string())),
            ),
        )
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(entry("struct_type", builder.field(builder.use("struct_type_definition"), "func")))
        )
    )
    return top


def _app(builder):
    app = AppTest(builder)
    library = app.target_use()
    app.let("library", builder.import_local("library", LIBRARY))
    app.let("tail_type", builder.call(builder.field(builder.use("library"), "struct_type"), builder.tuple()))
    app.let(
        "words_type",
        builder.call(
            builder.field(library, "array"),
            builder.record(entry("element", builder.use("type_i32")), entry("count", builder.number(4))),
        ),
    )
    app.let("pointer_cast", builder.field(library, "pointer_cast"))
    app.pointer_type("type_pointer_i32", "type_i32")
    app.pointer_type("type_pointer_tail", "tail_type")
    app.block("words_block", "words_type")
    check = app.top_start()
    lower_use = app.lower_use

    def field_of(base, name):
        return builder.module_builder.field(base, builder.string(name))

    def element_at(base, index):
        return target_builder.pointer_at(builder, base, builder.number(index))

    def block(to):
        return target_builder.convert(
            builder, lower_use("pointer_cast"), builder.call(lower_use("words_block"), builder.tuple()), lower_use(to)
        )

    def record():
        return element_at(builder.use("tail_pointer"), 0)

    return app.finish(
        [
            builder.let("tail_pointer", block("type_pointer_tail")),
            builder.let("words_pointer", block("type_pointer_i32")),
            builder.module_builder.set(field_of(record(), "value"), builder.number(7)),
            builder.module_builder.set(element_at(builder.use("words_pointer"), 2), builder.number(9)),
            check(builder.equal(element_at(builder.use("words_pointer"), 1), builder.number(7))),
            check(builder.equal(element_at(field_of(record(), "words"), 0), builder.number(9))),
        ]
    )


def module(builder, part):
    return _library(builder) if part == LIBRARY_PART else _app(builder)
