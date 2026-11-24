"""llvm_exception_test.atz: an app checking exceptions on the llvm target (exception.py): a function declared to throw
(`llvm.function_throws`) throwing with `llvm.throw`, caught by its caller in a valued `try`; a `finally` on the normal
and the exceptional path; an owned value (destructor.atz) dropped while the exception unwinds through a frame that does
not catch; a callee's exception converted to the caller's wider exception type on its way up; a void throwing function
and a rethrow from a catch; exceptions that drop (an owned block counted into `drops`, a union whose `Part` payload owns
a byte vec): swallowed, caught and read (matched by move), through a caller of the same exception type, rethrown from a
catch, through a `finally` and a frame's owned token, thrown straight to the try's own catch (the heap balance check of
the test platform catches a leak, a double drop crashes); the exit status is the number of failed checks.

`error_thrown_use`: an owned block thrown (moved into the exception) and caught, then moved again: a build failure.
"""

from .. import target_builder
from .app import fails_check, module_function, llvm_setup
from ..root_mode import APP, root_mode_finish


def module(builder, mode=APP):
    error_mode = mode.removeprefix("error_") if mode.startswith("error_") else None
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("type_i64", builder.field(builder.use("llvm"), "i64")))
    top.append(builder.let("type_void", builder.field(builder.use("llvm"), "void")))
    for name, parameter_types, result_type, throws in [
        ("check_function_type", ["type_i32"], "type_i32", "type_i32"),
        ("wide_function_type", ["type_i32"], "type_i64", "type_i64"),
        ("void_check_function_type", ["type_i32"], "type_void", "type_i32"),
    ]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "function_throws"),
                    builder.record(
                        builder.entry(
                            "parameters",
                            builder.tuple(*[builder.use(parameter_name) for parameter_name in parameter_types]),
                        ),
                        builder.entry("return_type", builder.use(result_type)),
                        builder.entry("throws", builder.use(throws)),
                    ),
                ),
            )
        )
    top.append(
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

    def lower_use(name):
        return builder.lower(builder.use(name))

    def lower_field(base, name):
        return builder.lower(builder.field(builder.use(base), name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("type_i32"))

    def throw(value):
        return builder.call(lower_field("llvm", "throw"), value)

    def try_(body_, name, exception_type, catch_body, finally_=None):
        return builder.module_builder.try_catch_finally(body_, (name, exception_type, catch_body), finally_)

    value = builder.use("value")
    # check(value): value, or throws value when value is over 2.
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "check",
            ["value"],
            "check_function_type",
            builder.sequence(
                builder.if_only(builder.module_builder.operator_gt(value, builder.number(2)), throw(value)),
                builder.return_(value),
            ),
        )
    )
    # An owned i32 token whose destroy counts into `drops`.
    top.append(
        builder.let(
            "drops",
            builder.call(
                builder.field(builder.use("llvm"), "allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("drops")), builder.entry("type", builder.use("type_i32"))
                ),
            ),
        )
    )

    def drops():
        return target_builder.pointer_at(builder, builder.call(lower_use("drops"), builder.tuple()), builder.number(0))

    def finally_runs():
        return target_builder.pointer_at(
            builder, builder.call(lower_use("finally_runs"), builder.tuple()), builder.number(0)
        )

    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(
        builder.let(
            "token_types",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("type_i32")),
                    builder.entry(
                        "destroy",
                        builder.stage(
                            builder.module_builder.set(
                                drops(), builder.module_builder.operator_add(drops(), builder.number(1))
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("own_token", builder.field(builder.use("token_types"), "own")))
    top.append(
        builder.let(
            "take_token_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function_throws"),
                builder.record(
                    builder.entry(
                        "parameters",
                        builder.tuple(builder.field(builder.use("token_types"), "type"), builder.use("type_i32")),
                    ),
                    builder.entry("return_type", builder.use("type_i32")),
                    builder.entry("throws", builder.use("type_i32")),
                ),
            ),
        )
    )
    # An owned pointer block whose destroy counts into `drops` too and frees it (a union payload needs a zero: pointers
    # have one).
    top.append(
        builder.let(
            "type_pointer_void", builder.call(builder.field(builder.use("llvm"), "pointer"), builder.use("type_void"))
        )
    )
    top.append(builder.let("type_i1", builder.field(builder.use("llvm"), "i1")))
    top.append(builder.let("type_usize", builder.field(builder.use("llvm"), "usize")))
    top.append(builder.let("type_i8", builder.field(builder.use("llvm"), "i8")))
    top.append(
        builder.let(
            "block_types",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("type_pointer_void")),
                    builder.entry(
                        "destroy",
                        builder.stage(
                            builder.sequence(
                                builder.module_builder.set(
                                    drops(), builder.module_builder.operator_add(drops(), builder.number(1))
                                ),
                                builder.call(lower_field("libc", "free"), builder.use("self")),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(builder.let("block_type", builder.field(builder.use("block_types"), "type")))
    top.append(builder.let("own_block", builder.field(builder.use("block_types"), "own")))
    # A union whose `Part` payload is an owned byte vec, a vec of it, and an owned record holding the vec and a block
    # (the element place borrowed shared and matched through the borrow, inside a throwing function taking the record).
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(
        builder.let("byte_vector", builder.call(builder.field(builder.use("vec"), "type"), builder.use("type_i8")))
    )
    for field_name in ["type", "new"]:
        top.append(builder.let("byte_vector_" + field_name, builder.field(builder.use("byte_vector"), field_name)))
    top.append(builder.let("union", builder.import_local("union", "union_llvm.atz")))
    top.append(
        builder.let(
            "union_declaration",
            builder.call(
                builder.field(builder.use("union"), "declare"),
                builder.tuple(builder.string("Part"), builder.string("End")),
            ),
        )
    )
    top.append(
        builder.let(
            "union_implementation",
            builder.call(
                builder.field(builder.use("union"), "implement"),
                builder.record(
                    builder.entry("union", builder.field(builder.use("union_declaration"), "raw")),
                    builder.entry(
                        "payloads",
                        builder.record(
                            builder.entry("Part", builder.use("byte_vector_type")),
                            builder.entry("End", builder.field(builder.use("llvm"), "unit")),
                        ),
                    ),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "union_part",
            builder.call(
                builder.field(builder.field(builder.use("union_implementation"), "make"), "get"), builder.string("Part")
            ),
        )
    )
    top.append(
        builder.let(
            "union_end",
            builder.call(
                builder.field(builder.field(builder.use("union_implementation"), "make"), "get"), builder.string("End")
            ),
        )
    )
    top.append(builder.let("union_type", builder.field(builder.use("union_implementation"), "type")))
    top.append(builder.let("union_reference", builder.field(builder.use("union_implementation"), "ref")))
    top.append(
        builder.let("union_vector", builder.call(builder.field(builder.use("vec"), "type"), builder.use("union_type")))
    )
    for field_name in ["type", "new", "ref"]:
        top.append(builder.let("union_vector_" + field_name, builder.field(builder.use("union_vector"), field_name)))
    top.append(
        builder.let(
            "labels_record_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(
                    builder.entry("labels", builder.use("union_vector_type")),
                    builder.entry("token", builder.use("block_type")),
                ),
            ),
        )
    )
    top.append(
        builder.let(
            "take_record_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function_throws"),
                builder.record(
                    builder.entry(
                        "parameters", builder.tuple(builder.use("labels_record_type"), builder.use("type_i32"))
                    ),
                    builder.entry("return_type", builder.use("type_i32")),
                    builder.entry("throws", builder.use("type_i32")),
                ),
            ),
        )
    )

    def labels_at():
        return builder.module_builder.as_(
            builder.call(builder.field(builder.field(builder.use("labels_record"), "labels"), "at"), builder.use("i")),
            lower_use("union_reference"),
        )

    def i1(value):
        return builder.module_builder.as_(builder.boolean(value), lower_use("type_i1"))

    # take_record(labels_record, value): takes the record; for each label, matched through a shared borrow of its place:
    # whether it is the end (a match with a fallback), then by variant: holding the `Part` payload reference (its fields
    # read), throws value when value is over 2. The record (its vec, the payloads and the block) drops once on either
    # path.
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "take_record",
            ["labels_record", "value"],
            "take_record_function_type",
            builder.sequence(
                builder.let("i", builder.module_builder.as_(builder.number(0), lower_use("type_usize"))),
                builder.let("label_count", builder.field(builder.field(builder.use("labels_record"), "labels"), "len")),
                builder.module_builder.labeled(
                    "labels_loop",
                    builder.foreach(
                        lower_field("llvm", "loop"),
                        "_",
                        builder.sequence(
                            builder.if_only(
                                builder.not_(
                                    builder.module_builder.operator_lt(builder.use("i"), builder.use("label_count"))
                                ),
                                builder.module_builder.return_label("labels_loop"),
                            ),
                            builder.let(
                                "is_end",
                                builder.match_of(labels_at(), "__label", i1(False), builder.entry("End", i1(True))),
                            ),
                            builder.match_of(
                                labels_at(),
                                "part",
                                None,
                                builder.entry(
                                    "Part",
                                    builder.sequence(
                                        builder.let("part_vector", builder.use("part")),
                                        builder.let("part_length", builder.field(builder.use("part_vector"), "len")),
                                        builder.let(
                                            "part_data",
                                            builder.field(
                                                builder.call_method(
                                                    builder.use("part_vector"), "slice", builder.tuple()
                                                ),
                                                "data",
                                            ),
                                        ),
                                        builder.if_only(
                                            builder.module_builder.operator_gt(value, builder.number(2)), throw(value)
                                        ),
                                    ),
                                ),
                                builder.entry("End", builder.sequence()),
                            ),
                            builder.module_builder.set(
                                builder.use("i"),
                                builder.module_builder.operator_add(builder.use("i"), builder.number(1)),
                            ),
                        ),
                    ),
                ),
                builder.return_(value),
            ),
        )
    )
    top.append(
        builder.let(
            "take_vector_function_type",
            builder.call(
                builder.field(builder.use("llvm"), "function_throws"),
                builder.record(
                    builder.entry(
                        "parameters", builder.tuple(builder.use("union_vector_type"), builder.use("type_i32"))
                    ),
                    builder.entry("return_type", builder.use("type_i32")),
                    builder.entry("throws", builder.use("type_i32")),
                ),
            ),
        )
    )

    # Functions throwing an owned value: the counted block, the union whose `Part` payload owns a byte vec.
    for name, throws in [("owned_throw_function_type", "block_type"), ("union_throw_function_type", "union_type")]:
        top.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use("llvm"), "function_throws"),
                    builder.record(
                        builder.entry("parameters", builder.tuple(builder.use("type_i32"))),
                        builder.entry("return_type", builder.use("type_i32")),
                        builder.entry("throws", builder.use(throws)),
                    ),
                ),
            )
        )
    # finally runs, counted
    top.append(
        builder.let(
            "finally_runs",
            builder.call(
                builder.field(builder.use("llvm"), "allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string("finally_runs")),
                    builder.entry("type", builder.use("type_i32")),
                ),
            ),
        )
    )

    def vector_at():
        return builder.module_builder.as_(
            builder.call(builder.field(builder.use("vector"), "at"), builder.use("i")), lower_use("union_reference")
        )

    # take_vector(vector, value): the same over the vec itself taken (its elements matched through a borrow of their
    # place).
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "take_vector",
            ["vector", "value"],
            "take_vector_function_type",
            builder.sequence(
                builder.let("i", builder.module_builder.as_(builder.number(0), lower_use("type_usize"))),
                builder.let("label_count", builder.field(builder.use("vector"), "len")),
                builder.module_builder.labeled(
                    "labels_loop",
                    builder.foreach(
                        lower_field("llvm", "loop"),
                        "_",
                        builder.sequence(
                            builder.if_only(
                                builder.not_(
                                    builder.module_builder.operator_lt(builder.use("i"), builder.use("label_count"))
                                ),
                                builder.module_builder.return_label("labels_loop"),
                            ),
                            builder.match_of(
                                vector_at(),
                                "part",
                                None,
                                builder.entry(
                                    "Part",
                                    builder.sequence(
                                        builder.let("part_vector", builder.use("part")),
                                        builder.let("part_length", builder.field(builder.use("part_vector"), "len")),
                                        builder.if_only(
                                            builder.module_builder.operator_gt(value, builder.number(2)), throw(value)
                                        ),
                                    ),
                                ),
                                builder.entry("End", builder.sequence()),
                            ),
                            builder.module_builder.set(
                                builder.use("i"),
                                builder.module_builder.operator_add(builder.use("i"), builder.number(1)),
                            ),
                        ),
                    ),
                ),
                builder.return_(value),
            ),
        )
    )
    # take_token(token, value): takes the token (dropped once, as it returns or throws); throws value when value is over
    # 2, else value.
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "take_token",
            ["token", "value"],
            "take_token_function_type",
            builder.sequence(
                builder.if_only(builder.module_builder.operator_gt(value, builder.number(2)), throw(value)),
                builder.return_(value),
            ),
        )
    )
    # held(value): a token bound before a try whose body moves it into take_token(token, value); the catch rethrows (the
    # token is take_token's on the exception edge too: no drop here).
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "held",
            ["value"],
            "check_function_type",
            builder.sequence(
                builder.let("token", builder.module_builder.as_(value, lower_use("own_token"))),
                builder.return_(
                    try_(
                        builder.call(lower_use("take_token"), builder.tuple(builder.use("token"), value)),
                        "error",
                        lower_use("type_i32"),
                        throw(builder.use("error")),
                    )
                ),
            ),
        )
    )
    # middle(value): holds a token while calling check(value) (no catch: the token drops as the exception unwinds);
    # check(value) + 1.
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "middle",
            ["value"],
            "check_function_type",
            builder.sequence(
                builder.let("token", builder.module_builder.as_(value, lower_use("own_token"))),
                builder.return_(
                    builder.module_builder.operator_add(builder.call(lower_use("check"), value), builder.number(1))
                ),
            ),
        )
    )
    # wide(value): check(value) as i64; check's i32 exception converts to wide's i64 one on its way up.
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "wide",
            ["value"],
            "wide_function_type",
            builder.sequence(
                builder.return_(
                    builder.module_builder.as_(builder.call(lower_use("check"), value), lower_use("type_i64"))
                )
            ),
        )
    )
    # void_check(value): throws value when value is over 2, else nothing.
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "void_check",
            ["value"],
            "void_check_function_type",
            builder.if_only(builder.module_builder.operator_gt(value, builder.number(2)), throw(value)),
        )
    )
    # rethrow(value): void_check(value) then 0, or its exception plus one, thrown again from the catch.
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "rethrow",
            ["value"],
            "check_function_type",
            builder.sequence(
                builder.let(
                    "result",
                    try_(
                        builder.sequence(builder.call(lower_use("void_check"), value), builder.return_(i32(0))),
                        "error",
                        lower_use("type_i32"),
                        throw(builder.module_builder.operator_add(builder.use("error"), builder.number(1))),
                    ),
                ),
                builder.return_(builder.use("result")),
            ),
        )
    )
    # owned_throw(value): value, or throws a fresh owned block when value is over 2.
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "owned_throw",
            ["value"],
            "owned_throw_function_type",
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_gt(value, builder.number(2)),
                    throw(
                        builder.module_builder.as_(
                            builder.call(lower_field("libc", "malloc"), builder.number(16)), lower_use("own_block")
                        )
                    ),
                ),
                builder.return_(value),
            ),
        )
    )
    # owned_pass(value): owned_throw(value) + 1 (the owned exception passes through unconverted).
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "owned_pass",
            ["value"],
            "owned_throw_function_type",
            builder.sequence(
                builder.return_(
                    builder.module_builder.operator_add(
                        builder.call(lower_use("owned_throw"), value), builder.number(1)
                    )
                )
            ),
        )
    )
    # owned_rethrow(value): owned_throw(value), its exception caught and thrown again (moved out of the catch binding).
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "owned_rethrow",
            ["value"],
            "owned_throw_function_type",
            builder.sequence(
                builder.let(
                    "result",
                    try_(
                        builder.call(lower_use("owned_throw"), value),
                        "error",
                        lower_use("block_type"),
                        throw(builder.use("error")),
                    ),
                ),
                builder.return_(builder.use("result")),
            ),
        )
    )
    # union_throw(value): value, or throws `Part` of a byte vec holding value (which the throwing path moves into the
    # exception, the normal path drops) when value is over 2.
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "union_throw",
            ["value"],
            "union_throw_function_type",
            builder.sequence(
                builder.let("part_bytes", builder.call(lower_use("byte_vector_new"), builder.tuple())),
                builder.call(
                    builder.field(builder.use("part_bytes"), "push"),
                    builder.call(builder.field(value, "wrap"), lower_use("type_i8")),
                ),
                builder.if_only(
                    builder.module_builder.operator_gt(value, builder.number(2)),
                    throw(builder.call(lower_use("union_part"), builder.use("part_bytes"))),
                ),
                builder.return_(value),
            ),
        )
    )
    # union_pass(value): union_throw(value) + 1.
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "union_pass",
            ["value"],
            "union_throw_function_type",
            builder.sequence(
                builder.return_(
                    builder.module_builder.operator_add(
                        builder.call(lower_use("union_throw"), value), builder.number(1)
                    )
                )
            ),
        )
    )
    # union_finally(value): holds a token while union_throw(value) runs in a try with only a finally (counting into
    # `finally_runs`): the exception passes through the finally and the token's drop on its way up.
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "union_finally",
            ["value"],
            "union_throw_function_type",
            builder.sequence(
                builder.let("token", builder.module_builder.as_(value, lower_use("own_token"))),
                builder.let(
                    "result",
                    builder.module_builder.try_catch_finally(
                        builder.call(lower_use("union_throw"), value),
                        None,
                        builder.module_builder.set(
                            finally_runs(), builder.module_builder.operator_add(finally_runs(), builder.number(1))
                        ),
                    ),
                ),
                builder.return_(builder.use("result")),
            ),
        )
    )
    # union_rethrow(value): union_throw(value), its exception caught and thrown again.
    top.append(
        module_function(
            builder,
            "llvm",
            "llvm_module",
            "union_rethrow",
            ["value"],
            "union_throw_function_type",
            builder.sequence(
                builder.let(
                    "result",
                    try_(
                        builder.call(lower_use("union_throw"), value),
                        "error",
                        lower_use("union_type"),
                        throw(builder.use("error")),
                    ),
                ),
                builder.return_(builder.use("result")),
            ),
        )
    )

    def part_value():
        """The caught union `error` (moved out of the catch binding) matched: `Part`'s vec length * 100 + its first
        byte, `End` 0."""
        payload = builder.use("part")
        return builder.match_of(
            builder.call(builder.field(builder.use("error"), "move"), builder.tuple()),
            "part",
            None,
            builder.entry(
                "Part",
                builder.module_builder.operator_add(
                    builder.module_builder.operator_mul(
                        builder.call(builder.field(builder.field(payload, "len"), "wrap"), lower_use("type_i32")),
                        builder.number(100),
                    ),
                    builder.module_builder.as_(
                        builder.call(builder.field(payload, "at"), builder.number(0)), lower_use("type_i32")
                    ),
                ),
            ),
            builder.entry("End", i32(0)),
        )

    check = fails_check(builder)

    def take_record_call(number):
        """A fresh record holding a vec of one `Part` (a byte vec) and one `End`, and a block, taken by
        take_record(number) (the record bound inside the try body: the catch does not see it)."""
        return builder.module_builder.labeled(
            "take_record_block",
            builder.sequence(
                builder.let("part_bytes", builder.call(lower_use("byte_vector_new"), builder.tuple())),
                builder.call(
                    builder.field(builder.use("part_bytes"), "push"),
                    builder.module_builder.as_(builder.number(7), lower_use("type_i8")),
                ),
                builder.let("label_vector", builder.call(lower_use("union_vector_new"), builder.tuple())),
                builder.call(
                    builder.field(builder.use("label_vector"), "push"),
                    builder.call(lower_use("union_part"), builder.use("part_bytes")),
                ),
                builder.call(
                    builder.field(builder.use("label_vector"), "push"),
                    builder.call(lower_use("union_end"), builder.tuple()),
                ),
                builder.let(
                    "labels_record",
                    builder.module_builder.as_(
                        builder.record(
                            builder.entry("labels", builder.use("label_vector")),
                            builder.entry(
                                "token",
                                builder.module_builder.as_(
                                    builder.call(lower_field("libc", "malloc"), builder.number(16)),
                                    lower_use("own_block"),
                                ),
                            ),
                        ),
                        lower_use("labels_record_type"),
                    ),
                ),
                builder.module_builder.return_to(
                    "take_record_block",
                    builder.call(lower_use("take_record"), builder.tuple(builder.use("labels_record"), i32(number))),
                ),
            ),
        )

    def take_vector_call(number):
        return builder.module_builder.labeled(
            "take_vector_block",
            builder.sequence(
                builder.let("part_bytes", builder.call(lower_use("byte_vector_new"), builder.tuple())),
                builder.call(
                    builder.field(builder.use("part_bytes"), "push"),
                    builder.module_builder.as_(builder.number(7), lower_use("type_i8")),
                ),
                builder.let("label_vector", builder.call(lower_use("union_vector_new"), builder.tuple())),
                builder.call(
                    builder.field(builder.use("label_vector"), "push"),
                    builder.call(lower_use("union_part"), builder.use("part_bytes")),
                ),
                builder.call(
                    builder.field(builder.use("label_vector"), "push"),
                    builder.call(lower_use("union_end"), builder.tuple()),
                ),
                builder.module_builder.return_to(
                    "take_vector_block",
                    builder.call(lower_use("take_vector"), builder.tuple(builder.use("label_vector"), i32(number))),
                ),
            ),
        )

    def error_steps():
        """`error_thrown_use`: an owned block thrown (moved into the exception) and caught, then moved again: a build
        failure."""
        if error_mode is None:
            return []
        assert error_mode == "thrown_use", error_mode
        return [
            builder.let(
                "owned_block",
                builder.module_builder.as_(
                    builder.call(lower_field("libc", "malloc"), builder.number(16)), lower_use("own_block")
                ),
            ),
            try_(throw(builder.use("owned_block")), "error", lower_use("block_type"), builder.sequence()),
            builder.let("owned_block_again", builder.use("owned_block")),
        ]

    body = builder.sequence(
        builder.let("fails", i32(0)),
        # A valued try: the body's value, or the catch's.
        builder.let(
            "check_one_result",
            try_(
                builder.call(lower_use("check"), i32(1)),
                "error",
                lower_use("type_i32"),
                builder.module_builder.operator_add(builder.use("error"), builder.number(100)),
            ),
        ),
        check(builder.equal(builder.use("check_one_result"), builder.number(1))),
        builder.let(
            "check_five_result",
            try_(
                builder.call(lower_use("check"), i32(5)),
                "error",
                lower_use("type_i32"),
                builder.module_builder.operator_add(builder.use("error"), builder.number(100)),
            ),
        ),
        check(builder.equal(builder.use("check_five_result"), builder.number(105))),
        # finally runs on the normal path and on the exceptional path.
        builder.let("finally_count", i32(0)),
        builder.let("caught", i32(0)),
        try_(
            builder.sequence(builder.let("checked_one", builder.call(lower_use("check"), i32(1)))),
            "error",
            lower_use("type_i32"),
            builder.module_builder.set(
                builder.use("caught"), builder.module_builder.operator_add(builder.use("caught"), builder.number(1))
            ),
            builder.module_builder.set(
                builder.use("finally_count"),
                builder.module_builder.operator_add(builder.use("finally_count"), builder.number(1)),
            ),
        ),
        check(builder.equal(builder.use("finally_count"), builder.number(1))),
        check(builder.equal(builder.use("caught"), builder.number(0))),
        try_(
            builder.sequence(builder.let("checked_five", builder.call(lower_use("check"), i32(5)))),
            "error",
            lower_use("type_i32"),
            builder.module_builder.set(
                builder.use("caught"), builder.module_builder.operator_add(builder.use("caught"), builder.number(1))
            ),
            builder.module_builder.set(
                builder.use("finally_count"),
                builder.module_builder.operator_add(builder.use("finally_count"), builder.number(1)),
            ),
        ),
        check(builder.equal(builder.use("finally_count"), builder.number(2))),
        check(builder.equal(builder.use("caught"), builder.number(1))),
        # The token middle holds drops once whether check throws (the unwind) or returns (the fallthrough).
        builder.module_builder.set(drops(), i32(0)),
        builder.let(
            "middle_nine_result",
            try_(builder.call(lower_use("middle"), i32(9)), "error", lower_use("type_i32"), builder.use("error")),
        ),
        check(builder.equal(builder.use("middle_nine_result"), builder.number(9))),
        check(builder.equal(drops(), builder.number(1))),
        builder.let(
            "middle_one_result",
            try_(builder.call(lower_use("middle"), i32(1)), "error", lower_use("type_i32"), builder.use("error")),
        ),
        check(builder.equal(builder.use("middle_one_result"), builder.number(2))),
        check(builder.equal(drops(), builder.number(2))),
        # check's i32 exception, widened to wide's i64, reaches the catch as an i64.
        builder.let(
            "wide_four_result",
            try_(
                builder.call(lower_use("wide"), i32(4)),
                "error",
                lower_use("type_i64"),
                builder.module_builder.operator_add(builder.use("error"), builder.number(1000)),
            ),
        ),
        check(builder.equal(builder.use("wide_four_result"), builder.number(1004))),
        builder.let(
            "wide_two_result",
            try_(
                builder.call(lower_use("wide"), i32(2)),
                "error",
                lower_use("type_i64"),
                builder.module_builder.operator_add(builder.use("error"), builder.number(1000)),
            ),
        ),
        check(builder.equal(builder.use("wide_two_result"), builder.number(2))),
        # A void throwing function; a throw from a catch leaves the function with the new exception.
        builder.let(
            "rethrow_three_result",
            try_(builder.call(lower_use("rethrow"), i32(3)), "error", lower_use("type_i32"), builder.use("error")),
        ),
        check(builder.equal(builder.use("rethrow_three_result"), builder.number(4))),
        builder.let(
            "rethrow_one_result",
            try_(builder.call(lower_use("rethrow"), i32(1)), "error", lower_use("type_i32"), builder.use("error")),
        ),
        check(builder.equal(builder.use("rethrow_one_result"), builder.number(0))),
        # The taken vec of unions drops once (its token with it) whether take_record throws from inside the match arm or
        # not.
        builder.module_builder.set(drops(), i32(0)),
        builder.let(
            "take_record_nine_result", try_(take_record_call(9), "error", lower_use("type_i32"), builder.use("error"))
        ),
        check(builder.equal(builder.use("take_record_nine_result"), builder.number(9))),
        check(builder.equal(drops(), builder.number(1))),
        builder.let(
            "take_record_one_result", try_(take_record_call(1), "error", lower_use("type_i32"), builder.use("error"))
        ),
        check(builder.equal(builder.use("take_record_one_result"), builder.number(1))),
        check(builder.equal(drops(), builder.number(2))),
        # A token bound before the try and moved into a throwing call in its body is the callee's on both edges:
        # dropped once (by take_token) whether take_token throws or returns, the catch swallowing or rethrowing.
        builder.module_builder.set(drops(), i32(0)),
        builder.let("token_thirteen", builder.module_builder.as_(i32(13), lower_use("own_token"))),
        builder.let(
            "take_token_result",
            try_(
                builder.call(lower_use("take_token"), builder.tuple(builder.use("token_thirteen"), i32(13))),
                "error",
                lower_use("type_i32"),
                builder.use("error"),
            ),
        ),
        check(builder.equal(builder.use("take_token_result"), builder.number(13))),
        check(builder.equal(drops(), builder.number(1))),
        builder.let(
            "held_fourteen_result",
            try_(builder.call(lower_use("held"), i32(14)), "error", lower_use("type_i32"), builder.use("error")),
        ),
        check(builder.equal(builder.use("held_fourteen_result"), builder.number(14))),
        check(builder.equal(drops(), builder.number(2))),
        builder.let(
            "held_one_result",
            try_(builder.call(lower_use("held"), i32(1)), "error", lower_use("type_i32"), builder.use("error")),
        ),
        check(builder.equal(builder.use("held_one_result"), builder.number(1))),
        check(builder.equal(drops(), builder.number(3))),
        builder.module_builder.set(drops(), i32(0)),
        builder.let(
            "take_vector_nine_result", try_(take_vector_call(9), "error", lower_use("type_i32"), builder.use("error"))
        ),
        check(builder.equal(builder.use("take_vector_nine_result"), builder.number(9))),
        builder.let(
            "take_vector_one_result", try_(take_vector_call(1), "error", lower_use("type_i32"), builder.use("error"))
        ),
        check(builder.equal(builder.use("take_vector_one_result"), builder.number(1))),
        # An owned block thrown: swallowed by the catch (dropped once at its end), or not thrown.
        builder.module_builder.set(drops(), i32(0)),
        builder.let(
            "owned_throw_five_result",
            try_(builder.call(lower_use("owned_throw"), i32(5)), "error", lower_use("block_type"), i32(7)),
        ),
        check(builder.equal(builder.use("owned_throw_five_result"), builder.number(7))),
        check(builder.equal(drops(), builder.number(1))),
        builder.let(
            "owned_throw_one_result",
            try_(builder.call(lower_use("owned_throw"), i32(1)), "error", lower_use("block_type"), i32(7)),
        ),
        check(builder.equal(builder.use("owned_throw_one_result"), builder.number(1))),
        check(builder.equal(drops(), builder.number(1))),
        # through a caller of the same exception type, and rethrown from a catch: still dropped once
        builder.let(
            "owned_pass_five_result",
            try_(builder.call(lower_use("owned_pass"), i32(5)), "error", lower_use("block_type"), i32(7)),
        ),
        check(builder.equal(builder.use("owned_pass_five_result"), builder.number(7))),
        check(builder.equal(drops(), builder.number(2))),
        builder.let(
            "owned_rethrow_five_result",
            try_(builder.call(lower_use("owned_rethrow"), i32(5)), "error", lower_use("block_type"), i32(7)),
        ),
        check(builder.equal(builder.use("owned_rethrow_five_result"), builder.number(7))),
        check(builder.equal(drops(), builder.number(3))),
        builder.let(
            "owned_rethrow_two_result",
            try_(builder.call(lower_use("owned_rethrow"), i32(2)), "error", lower_use("block_type"), i32(7)),
        ),
        check(builder.equal(builder.use("owned_rethrow_two_result"), builder.number(2))),
        check(builder.equal(drops(), builder.number(3))),
        # thrown in the try body itself, straight to its catch
        builder.let(
            "owned_direct_result",
            try_(
                throw(
                    builder.module_builder.as_(
                        builder.call(lower_field("libc", "malloc"), builder.number(16)), lower_use("own_block")
                    )
                ),
                "error",
                lower_use("block_type"),
                i32(8),
            ),
        ),
        check(builder.equal(builder.use("owned_direct_result"), builder.number(8))),
        check(builder.equal(drops(), builder.number(4))),
        # An owned union thrown (its payload's vec owned by the exception): caught and read, swallowed, through a
        # caller, rethrown, through a finally; the heap balance check catches a leak, a double drop crashes.
        builder.let(
            "union_throw_read_result",
            try_(builder.call(lower_use("union_throw"), i32(5)), "error", lower_use("union_type"), part_value()),
        ),
        check(builder.equal(builder.use("union_throw_read_result"), builder.number(105))),
        builder.let(
            "union_throw_swallowed_result",
            try_(builder.call(lower_use("union_throw"), i32(5)), "error", lower_use("union_type"), i32(9)),
        ),
        check(builder.equal(builder.use("union_throw_swallowed_result"), builder.number(9))),
        builder.let(
            "union_throw_two_result",
            try_(builder.call(lower_use("union_throw"), i32(2)), "error", lower_use("union_type"), i32(9)),
        ),
        check(builder.equal(builder.use("union_throw_two_result"), builder.number(2))),
        builder.let(
            "union_pass_six_result",
            try_(builder.call(lower_use("union_pass"), i32(6)), "error", lower_use("union_type"), part_value()),
        ),
        check(builder.equal(builder.use("union_pass_six_result"), builder.number(106))),
        builder.let(
            "union_pass_one_result",
            try_(builder.call(lower_use("union_pass"), i32(1)), "error", lower_use("union_type"), part_value()),
        ),
        check(builder.equal(builder.use("union_pass_one_result"), builder.number(2))),
        builder.let(
            "union_rethrow_read_result",
            try_(builder.call(lower_use("union_rethrow"), i32(7)), "error", lower_use("union_type"), part_value()),
        ),
        check(builder.equal(builder.use("union_rethrow_read_result"), builder.number(107))),
        builder.let(
            "union_rethrow_swallowed_result",
            try_(builder.call(lower_use("union_rethrow"), i32(7)), "error", lower_use("union_type"), i32(9)),
        ),
        check(builder.equal(builder.use("union_rethrow_swallowed_result"), builder.number(9))),
        builder.module_builder.set(drops(), i32(0)),
        builder.module_builder.set(finally_runs(), i32(0)),
        builder.let(
            "union_finally_eight_result",
            try_(builder.call(lower_use("union_finally"), i32(8)), "error", lower_use("union_type"), part_value()),
        ),
        check(builder.equal(builder.use("union_finally_eight_result"), builder.number(108))),
        check(builder.equal(finally_runs(), builder.number(1))),
        check(builder.equal(drops(), builder.number(1))),
        builder.let(
            "union_finally_one_result",
            try_(builder.call(lower_use("union_finally"), i32(1)), "error", lower_use("union_type"), part_value()),
        ),
        check(builder.equal(builder.use("union_finally_one_result"), builder.number(1))),
        check(builder.equal(finally_runs(), builder.number(2))),
        check(builder.equal(drops(), builder.number(2))),
        *error_steps(),
        builder.return_(builder.use("fails")),
    )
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
    top.append(
        root_mode_finish(APP if error_mode else mode, builder, builder.use("platform"), builder.use("llvm_module"))
    )
    return top
