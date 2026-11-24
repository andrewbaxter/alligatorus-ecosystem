"""local_test.atz: an llvm app over the public memory surface checking that borrows come only from owned values: a
plain value lent by reference is made owned first (`destructor.local(T)`, an owned type whose destroy does nothing)
and gets the owned binding's tracking. The exit status is the number of failed checks:
- an owned local i32 assigned through a local mutable borrow of it, then in a function taking a mutable borrow of it
  (`set_i32`), read through a shared borrow in a function (`get_i32`), and assigned a plain value computed from its own
  (an owned local reads as a copy of its value and takes a plain value of its under);
- an owned local record {value, mark}: a field assigned in a function taking a mutable borrow of the record
(`set_value`), the
  field itself lent to `set_i32` (a borrow reached from the owned root), and read in a function taking a shared borrow
  (`get_value`).

ERROR_MODES each build one use that must fail to compile. Over an owned local: `twice` lends it to both mutable
parameters of one call (`pair`), `outlive` moves it out (its binding ends) while a mutable borrow of it is still used.
Over plain values (no owned type: a plain value never converts to a borrow type): `plain_mut` and `plain_ref` borrow a
plain local mutably and shared, `plain_record` lends a plain record to `set_value`, `plain_field` a plain record's field
to `set_i32`, and `plain_parameter` a plain parameter to `set_i32`. Its builder is not one of registry.py's
`SYS_IMPORTERS`.
"""

from ..llvm.app import fails_check, module_function, llvm_setup, main_function
from ..source_builder import entry
from ..root_mode import APP, root_mode_finish

ERROR_MODES = ["twice", "outlive", "plain_mut", "plain_ref", "plain_record", "plain_field", "plain_parameter"]


def _function_type(builder, parameters, result):
    return builder.call(
        builder.field(builder.use("llvm"), "function"),
        builder.record(entry("parameters", builder.tuple(*parameters)), entry("return_type", result)),
    )


def module(builder, mode=APP):
    error = mode.removeprefix("error_") if mode.startswith("error_") else None
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor.atz")))
    top.append(builder.let("type_void", builder.field(builder.use("llvm"), "void")))
    top.append(
        builder.let(
            "record_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("value", builder.use("type_i32")), entry("mark", builder.use("type_i32"))),
            ),
        )
    )
    for name, owned, of in [
        ("i32_local", "i32_owned_local", "type_i32"),
        ("record_local", "record_owned_local", "record_type"),
    ]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("destructor"), "local"), builder.use(of))))
        top.append(builder.let(owned, builder.field(builder.use(name), "own")))
    for name, of in [
        ("i32_mutable", ("mut_type", "type_i32")),
        ("i32_reference", ("ref_type", "type_i32")),
        ("record_mutable", ("mut_type", "record_type")),
        ("record_reference", ("ref_type", "record_type")),
    ]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("lifetimes"), of[0]), builder.use(of[1]))))
    top.append(
        builder.let(
            "set_i32_function_type",
            _function_type(builder, [builder.use("i32_mutable"), builder.use("type_i32")], builder.use("type_void")),
        )
    )
    top.append(
        builder.let(
            "get_i32_function_type", _function_type(builder, [builder.use("i32_reference")], builder.use("type_i32"))
        )
    )
    top.append(
        builder.let(
            "set_value_function_type",
            _function_type(builder, [builder.use("record_mutable"), builder.use("type_i32")], builder.use("type_void")),
        )
    )
    top.append(
        builder.let(
            "get_value_function_type",
            _function_type(builder, [builder.use("record_reference")], builder.use("type_i32")),
        )
    )
    top.append(
        builder.let(
            "pair_function_type",
            _function_type(builder, [builder.use("i32_mutable"), builder.use("i32_mutable")], builder.use("type_void")),
        )
    )
    top.append(
        builder.let("i32_function_type", _function_type(builder, [builder.use("type_i32")], builder.use("type_i32")))
    )
    top.append(builder.let("main_function_type", _function_type(builder, [], builder.use("type_i32"))))

    def lower_use(name):
        return builder.lower(builder.use(name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("type_i32"))

    def record_value(first, second):
        return builder.record(entry("value", i32(first)), entry("mark", i32(second)))

    def plain(name, parameters, function_type, *statements):
        top.append(
            module_function(
                builder, "llvm", "llvm_module", name, parameters, function_type, builder.sequence(*statements)
            )
        )

    def plain_call(name, *arguments):
        return builder.call(lower_use(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    plain(
        "set_i32",
        ["borrow", "value"],
        "set_i32_function_type",
        builder.module_builder.set(builder.use("borrow"), builder.use("value")),
    )
    plain(
        "get_i32",
        ["borrow"],
        "get_i32_function_type",
        builder.return_(builder.module_builder.operator_add(builder.use("borrow"), builder.number(0))),
    )
    plain(
        "set_value",
        ["borrow", "value"],
        "set_value_function_type",
        builder.module_builder.set(builder.field(builder.use("borrow"), "value"), builder.use("value")),
    )
    plain(
        "get_value",
        ["borrow"],
        "get_value_function_type",
        builder.return_(builder.field(builder.use("borrow"), "value")),
    )
    plain(
        "pair",
        ["first", "second"],
        "pair_function_type",
        builder.module_builder.set(
            builder.use("first"), builder.module_builder.operator_add(builder.use("first"), builder.number(1))
        ),
        builder.module_builder.set(
            builder.use("second"), builder.module_builder.operator_add(builder.use("second"), builder.number(1))
        ),
    )
    if error is None:
        check = fails_check(builder)
        checks = [
            builder.let("fails", i32(0)),
            builder.sequence(
                builder.let("number", builder.module_builder.as_(i32(1), lower_use("i32_owned_local"))),
                builder.sequence(
                    builder.let(
                        "number_borrow", builder.module_builder.as_(builder.use("number"), lower_use("i32_mutable"))
                    ),
                    builder.module_builder.set(builder.use("number_borrow"), i32(2)),
                ),
                check(builder.equal(builder.use("number"), builder.number(2))),
                plain_call("set_i32", builder.use("number"), i32(7)),
                check(builder.equal(builder.use("number"), builder.number(7))),
                check(builder.equal(plain_call("get_i32", builder.use("number")), builder.number(7))),
                builder.module_builder.set(
                    builder.use("number"), builder.module_builder.operator_add(builder.use("number"), builder.number(2))
                ),
                check(builder.equal(builder.use("number"), builder.number(9))),
            ),
            builder.sequence(
                builder.let(
                    "record",
                    builder.module_builder.as_(
                        builder.module_builder.as_(record_value(1, 9), lower_use("record_type")),
                        lower_use("record_owned_local"),
                    ),
                ),
                plain_call("set_value", builder.use("record"), i32(5)),
                check(builder.equal(builder.field(builder.use("record"), "value"), builder.number(5))),
                plain_call("set_i32", builder.field(builder.use("record"), "mark"), i32(3)),
                check(builder.equal(builder.field(builder.use("record"), "mark"), builder.number(3))),
                check(builder.equal(plain_call("get_value", builder.use("record")), builder.number(5))),
            ),
            builder.return_(builder.use("fails")),
        ]
    else:
        bodies = {
            "twice": [
                builder.let("number", builder.module_builder.as_(builder.use("value"), lower_use("i32_owned_local"))),
                plain_call("pair", builder.use("number"), builder.use("number")),
            ],
            "outlive": [
                builder.let("number", builder.module_builder.as_(builder.use("value"), lower_use("i32_owned_local"))),
                builder.let("borrow", builder.module_builder.as_(builder.use("number"), lower_use("i32_mutable"))),
                builder.let("moved", builder.call(builder.field(builder.use("number"), "move"), builder.tuple())),
                plain_call("set_i32", builder.use("borrow"), i32(2)),
            ],
            "plain_mut": [
                builder.let("plain", builder.module_builder.operator_add(builder.use("value"), builder.number(0))),
                builder.let("plain_borrow", builder.module_builder.as_(builder.use("plain"), lower_use("i32_mutable"))),
                builder.module_builder.set(builder.use("plain_borrow"), i32(2)),
            ],
            "plain_ref": [
                builder.let("plain", builder.module_builder.operator_add(builder.use("value"), builder.number(0))),
                builder.let(
                    "plain_reference", builder.module_builder.as_(builder.use("plain"), lower_use("i32_reference"))
                ),
                builder.module_builder.set(builder.use("value"), builder.use("plain_reference")),
            ],
            "plain_record": [
                builder.let("plain_record", builder.module_builder.as_(record_value(1, 2), lower_use("record_type"))),
                plain_call("set_value", builder.use("plain_record"), i32(5)),
            ],
            "plain_field": [
                builder.let("plain_record", builder.module_builder.as_(record_value(1, 2), lower_use("record_type"))),
                plain_call("set_i32", builder.field(builder.use("plain_record"), "value"), i32(5)),
            ],
            "plain_parameter": [plain_call("set_i32", builder.use("value"), i32(5))],
        }
        plain("bad", ["value"], "i32_function_type", *bodies[error], builder.return_(builder.use("value")))
        checks = [builder.return_(plain_call("bad", i32(1)))]
    top.append(main_function(builder, "llvm_module", "main_function_type", builder.sequence(*checks)))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
