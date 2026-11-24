"""borrow_ref_test_dynamic.atz: lifetimes.atz borrows on the dynamic target (the value model of
docs/borrows-per-target-2026-11-20.md: a reference to an object place is the object, to a slot value the value). The
module's top level runs in the compiler; tests/memory/borrow_ref_test_dynamic.att compares its log:
- `pushed 2`: an owned local list grown by a mutating method called in a function taking a mutable borrow of it;
- `shared 3`: an owned local int read in a function taking a shared borrow of it;
- `level 6`: a list owned through a lifetime set (`lifetimes.own`), an element pushed, read through `list_level_0`.
borrow_ref_test_dynamic_field.atz (its own module: tests/memory/borrow_ref_test_dynamic_field.att) checks `field 5`, an
owned local record's (`destructor.local`) field assigned in a function taking a mutable borrow of it: a kept reference
is a register (`materialize`), and a field written through it reaches the object (the value model).
The `-err` variants are build failures (tests/memory/borrow-ref-test-dynamic-err-*.att): a mutable borrow of a slot
value (an int, a record's int part) cannot be kept (bound, passed, returned) on this target, and a mutable borrow of an
object passed to a function cannot replace the object in the caller: a record through the target's `write` of a kept
reference, an owned handle through the borrow layer's replacement in place (the old value taken out of the place and the
new one put in: refused where the kept reference no longer reaches the place, the aspect's `is_place`).
"""

from ..source_builder import entry
from ..target_builder import argument

TEST = "test"
FIELD = "field"
ERROR_BIND = "error_bind"
ERROR_PASS = "error_pass"
ERROR_RETURN = "error_return"
ERROR_SWAP = "error_swap"
ERROR_PART = "error_part"
ERROR_SET = "error_set"
_PREFIX = "borrow_ref_dynamic_test."


def module(builder, kind):
    kit_statements = [
        builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes.atz")),
        builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")),
        builder.option_type_let(),
        builder.let("definer", builder.define()),
        builder.let("int_type", builder.module_builder.types_int()),
        # a defined record type: an object of the value model (a record type literal is the compiler's constant
        # record, whose places are not referenceable; its defined form is)
        builder.let(
            "record_definition",
            builder.call_method(builder.use("definer"), "record", builder.string(_PREFIX + "record")),
        ),
        builder.call_method(
            builder.use("record_definition"),
            "impl",
            builder.record(entry("value", builder.use("int_type")), entry("mark", builder.use("int_type"))),
        ),
        builder.let("record_type", builder.field(builder.use("record_definition"), "type")),
        builder.let("list_type", builder.list_type(builder.use("int_type"))),
    ]
    # the owned locals the checks lend by reference (a plain value never converts to a borrow)
    for name, of in [
        ("int_owned_local", "int_type"),
        ("record_owned_local", "record_type"),
        ("list_owned_local", "list_type"),
    ]:
        kit_statements.append(
            builder.let(
                name,
                builder.field(builder.call(builder.field(builder.use("destructor"), "local"), builder.use(of)), "own"),
            )
        )
    for name, of in [
        ("record_mutable", ("mut_type", "record_type")),
        ("record_reference", ("ref_type", "record_type")),
        ("list_mutable", ("mut_type", "list_type")),
        ("int_mutable", ("mut_type", "int_type")),
        ("int_reference", ("ref_type", "int_type")),
    ]:
        kit_statements.append(
            builder.let(name, builder.call(builder.field(builder.use("lifetimes"), of[0]), builder.use(of[1])))
        )
    functions = []

    def function(name, parameters, result_type, body):
        """A dynamic function `name` over the parameters `parameters` (name, type variable) returning `result_type` (a
        type variable or None), its body staged over `argument`."""
        functions.append(name)
        kit_statements.append(
            builder.let(name + "_definition", builder.define_function(builder.use("definer"), _PREFIX + name))
        )
        kit_statements.append(
            builder.function_implementation(
                builder.use(name + "_definition"),
                builder.record(
                    *[
                        entry(parameter_name, builder.use(parameter_type))
                        for parameter_name, parameter_type in parameters
                    ]
                ),
                (
                    builder.option_type_some(builder.use(result_type))
                    if result_type is not None
                    else builder.option_type_none()
                ),
                builder.module_builder.option_none_type(),
                builder.stage(builder.sequence(body)),
            )
        )

    function(
        "destroyed",
        [("mark", "int_type")],
        None,
        builder.call(
            builder.module_builder.log(),
            builder.concatenate(builder.string("destroyed "), builder.to_string(argument(builder, "mark"))),
        ),
    )
    # the counted resource of the swap check: an owned handle over a record, logging its mark when destroyed
    kit_statements.append(
        builder.let(
            "block",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("record_type")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.call(
                                builder.lower(builder.field(builder.use("destroyed_definition"), "func")),
                                builder.record(entry("mark", builder.field(builder.use("self"), "mark"))),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    for name, field in [("block_owned", "own"), ("block_mutable", "mut")]:
        kit_statements.append(builder.let(name, builder.field(builder.use("block"), field)))
    kit_statements.append(
        builder.let(
            "lifetime_set",
            builder.call(
                builder.field(builder.use("lifetimes"), "set"),
                builder.record(entry("name", builder.string("b")), entry("count", builder.number(1))),
            ),
        )
    )
    kit_statements.append(
        builder.let(
            "list_owner",
            builder.call(
                builder.field(builder.use("lifetimes"), "own"),
                builder.record(entry("set", builder.use("lifetime_set")), entry("under", builder.use("list_type"))),
            ),
        )
    )
    kit_statements.append(
        builder.let(
            "list_level_0",
            builder.call(
                builder.field(builder.use("lifetimes"), "at"),
                builder.record(
                    entry("set", builder.use("lifetime_set")),
                    entry("index", builder.number(0)),
                    entry("under", builder.use("list_type")),
                ),
            ),
        )
    )
    if kind == FIELD:
        function(
            "set_value",
            [("borrow", "record_mutable"), ("value", "int_type")],
            None,
            builder.module_builder.set(builder.field(argument(builder, "borrow"), "value"), argument(builder, "value")),
        )
    function(
        "push",
        [("borrow", "list_mutable"), ("value", "int_type")],
        None,
        builder.push(argument(builder, "borrow"), argument(builder, "value")),
    )
    function("get_int", [("reference", "int_reference")], "int_type", builder.return_(argument(builder, "reference")))
    if kind == ERROR_PASS:
        # a mutable borrow of an int passed: the callee's slot would be a copy
        function(
            "set_int",
            [("borrow", "int_mutable"), ("value", "int_type")],
            None,
            builder.module_builder.set(argument(builder, "borrow"), argument(builder, "value")),
        )
    if kind == ERROR_RETURN:
        # a mutable borrow of an int returned: the result would be a copy
        function("keep", [("borrow", "int_mutable")], "int_mutable", builder.return_(argument(builder, "borrow")))
    if kind == ERROR_SET:
        # the record replaced through a mutable borrow of it: the caller's binding would keep the old record
        function(
            "set_record",
            [("borrow", "record_mutable"), ("replacement", "record_type")],
            None,
            builder.module_builder.set(argument(builder, "borrow"), argument(builder, "replacement")),
        )
    if kind == ERROR_SWAP:
        # the handle replaced through a mutable borrow of it: the caller's binding would keep the old handle
        function(
            "swap",
            [("slot", "block_mutable")],
            None,
            builder.sequence(
                builder.let(
                    "new_block",
                    builder.module_builder.as_(
                        builder.module_builder.as_(
                            builder.record(entry("value", builder.int_of(0)), entry("mark", builder.int_of(42))),
                            builder.lower(builder.use("record_type")),
                        ),
                        builder.lower(builder.use("block_owned")),
                    ),
                ),
                builder.module_builder.set(
                    argument(builder, "slot"),
                    builder.call(builder.field(builder.use("new_block"), "move"), builder.tuple()),
                ),
            ),
        )
    kit_statements.append(builder.finish(builder.use("definer")))
    kit_statements.append(
        builder.return_(
            builder.record(
                *[entry(name, builder.field(builder.use(name + "_definition"), "func")) for name in functions],
                *[
                    entry(name, builder.use(name))
                    for name in [
                        "record_type",
                        "int_owned_local",
                        "record_owned_local",
                        "list_owned_local",
                        "int_mutable",
                        "block_owned",
                        "list_owner",
                        "list_level_0",
                    ]
                ],
            )
        )
    )
    top = [builder.let("kit", builder.lower(builder.sequence(*kit_statements)))]

    def kit(name):
        return builder.field(builder.use("kit"), name)

    def log(label, value):
        return builder.call(
            builder.module_builder.log(), builder.concatenate(builder.string(label + " "), builder.to_string(value))
        )

    def owned_record(value, mark, owned):
        return builder.module_builder.as_(
            builder.module_builder.as_(
                builder.record(entry("value", builder.int_of(value)), entry("mark", builder.int_of(mark))),
                kit("record_type"),
            ),
            kit(owned),
        )

    top.append(builder.let("owned_record", owned_record(1, 9, "record_owned_local")))
    if kind == FIELD:
        top += [
            builder.call(
                kit("set_value"),
                builder.record(entry("borrow", builder.use("owned_record")), entry("value", builder.int_of(5))),
            ),
            log("field", builder.field(builder.use("owned_record"), "value")),
        ]
        return top
    top += [
        builder.let(
            "owned_list",
            builder.module_builder.as_(
                builder.list_new(builder.module_builder.types_int(), builder.int_of(1)), kit("list_owned_local")
            ),
        ),
        builder.call(
            kit("push"), builder.record(entry("borrow", builder.use("owned_list")), entry("value", builder.int_of(7)))
        ),
        log("pushed", builder.field(builder.use("owned_list"), "len")),
        builder.let("integer", builder.module_builder.as_(builder.int_of(3), kit("int_owned_local"))),
        log("shared", builder.call(kit("get_int"), builder.record(entry("reference", builder.use("integer"))))),
    ]
    if kind == ERROR_BIND:
        top += [
            builder.let("integer_mutable", builder.module_builder.as_(builder.use("integer"), kit("int_mutable"))),
            builder.module_builder.set(builder.use("integer_mutable"), builder.int_of(2)),
        ]
    if kind == ERROR_PASS:
        top.append(
            builder.call(
                kit("set_int"),
                builder.record(entry("borrow", builder.use("integer")), entry("value", builder.int_of(7))),
            )
        )
    if kind == ERROR_RETURN:
        top.append(builder.call(kit("keep"), builder.record(entry("borrow", builder.use("integer")))))
    if kind == ERROR_PART:
        top += [
            builder.let(
                "record_part_mutable",
                builder.module_builder.as_(builder.field(builder.use("owned_record"), "value"), kit("int_mutable")),
            ),
            builder.module_builder.set(builder.use("record_part_mutable"), builder.int_of(2)),
        ]
    if kind == ERROR_SET:
        top += [
            builder.call(
                kit("set_record"),
                builder.record(
                    entry("borrow", builder.use("owned_record")),
                    entry(
                        "replacement",
                        builder.module_builder.as_(
                            builder.record(entry("value", builder.int_of(8)), entry("mark", builder.int_of(8))),
                            kit("record_type"),
                        ),
                    ),
                ),
            ),
            log("replaced", builder.field(builder.use("owned_record"), "value")),
        ]
    if kind == ERROR_SWAP:
        top += [
            builder.let("owned", owned_record(0, 1, "block_owned")),
            builder.call(kit("swap"), builder.record(entry("slot", builder.use("owned")))),
            log("swapped", builder.field(builder.use("owned"), "mark")),
        ]
    top += [
        builder.let(
            "level_owned",
            builder.module_builder.as_(
                builder.list_new(builder.module_builder.types_int(), builder.int_of(1)), kit("list_owner")
            ),
        ),
        builder.push(builder.use("level_owned"), builder.int_of(6)),
        builder.let("level_reference", builder.module_builder.as_(builder.use("level_owned"), kit("list_level_0"))),
        log("level", builder.call_method(builder.use("level_reference"), "get", builder.int_of(1))),
    ]
    return top
