"""record_target_test.atz (an llvm app): target_builder's `record_target`, the record of dynamic values the model
generators make (inarybay's procedure arguments and scope states, model_json's partial and assembled structs, the
object nodes of gen.py), is the record literal's path, so its parts bind and drop as a literal's. A constant function
`record_value(value)` makes `{element: value}` through `record_target`; beside each literal, the same record through
`record_value`: an owned box
element drops with the record's binding (the heap balance check of the test platform fails a leaked box), and a
shared borrow element ends with the record, so the borrowed owner drops after it (a live borrow would refuse the
drop). The app exits 0 (tests/model/record_target_test_<triple>.att)."""

from ..root_mode import APP, platform_let, root_mode_finish
from ..target_builder import argument, body, const_function, ok_code_value, record_target, return_method


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder):
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")))
    top.append(builder.let("llvm_module", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    top.append(builder.let("type_i32", builder.field(builder.use("llvm"), "i32")))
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
    top.append(builder.let("box", builder.import_local("box", "box_llvm.atz")))
    top.append(builder.let("box_i32", builder.call(builder.field(builder.use("box"), "type"), builder.use("type_i32"))))
    top.append(builder.let("box_i32_ref", builder.field(builder.use("box_i32"), "ref")))
    top.append(builder.let("box_i32_new", builder.field(builder.use("box_i32"), "new")))
    top.append(builder.let("definer", builder.define()))
    const_function(
        builder,
        top,
        "record_value_definition",
        "record_target_test.record_value",
        body(
            builder,
            builder.let(
                "fields",
                builder.map_new(
                    builder.module_builder.types_constkey(),
                    builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
                    builder.entry(
                        "element",
                        builder.eresult_ok(builder.module_builder.types_code_value(), argument(builder, "argument")),
                    ),
                ),
            ),
            return_method(builder, ok_code_value(builder, record_target(builder, builder.use("fields")))),
        ),
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(builder.let("record_value", builder.field(builder.use("record_value_definition"), "func")))

    def i32(number):
        return builder.module_builder.as_(builder.number(number), _lower_use(builder, "type_i32"))

    def new(number):
        return builder.call(_lower_use(builder, "box_i32_new"), i32(number))

    def ref(value):
        return builder.module_builder.as_(value, _lower_use(builder, "box_i32_ref"))

    def record_target_value(value):
        return builder.call(_lower_use(builder, "record_value"), value)

    main = builder.sequence(
        builder.sequence(builder.let("record_1", builder.record(builder.entry("element", new(1))))),
        builder.sequence(builder.let("record_2", record_target_value(new(2)))),
        builder.let("owner", new(3)),
        builder.sequence(builder.let("record_3", builder.record(builder.entry("element", ref(builder.use("owner")))))),
        builder.sequence(builder.let("record_4", record_target_value(ref(builder.use("owner"))))),
        builder.return_(i32(0)),
    )
    top.append(platform_let(builder))
    top.append(
        builder.let(
            "main",
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    builder.entry("module", builder.use("llvm_module")),
                    builder.entry("parameters", builder.tuple()),
                    builder.entry("type", builder.use("main_function_type")),
                    builder.entry("body", builder.stage(main)),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
