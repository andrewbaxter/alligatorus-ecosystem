"""borrow-ref-test-dynamic.atz: lifetimes.atz borrows on the dynamic target (the value model of
docs/borrows-per-target-2026-11-20.md: a reference to an object place is the object, to a slot value the value). The
module's top level runs in the compiler; tests/memory/borrow-ref-test-dynamic.att compares its log:
- `pushed 2`: an owned local list grown by a mutating method called in a function taking a mutable borrow of it;
- `shared 3`: an owned local int read in a function taking a shared borrow of it;
- `level 6`: a list owned through a lifetime set (`lifetimes.own`), an element pushed, read through `L0`.
borrow-ref-test-dynamic-field.atz (its own module: tests/memory/borrow-ref-test-dynamic-field.att) checks `field 5`, an
owned local record's (`destructor.local`) field assigned in a function taking a mutable borrow of it: a kept reference
is a register (`materialize`), and a field written through it reaches the object (the value model).
The `-err` variants are build failures (tests/memory/borrow-ref-test-dynamic-err-*.att): a mutable borrow of a slot
value (an int, a record's int part) cannot be kept (bound, passed, returned) on this target, and a mutable borrow of an
object passed to a function cannot replace the object in the caller: a record through the target's `write` of a kept
reference, an owned handle through the borrow layer's replacement in place (the old value taken out of the place and the
new one put in: refused where the kept reference no longer reaches the place, the aspect's `is_place`).
"""

from ..eco_mb import entry
from ..target_mb import argument

TEST = "test"
FIELD = "field"
ERR_BIND = "err_bind"
ERR_PASS = "err_pass"
ERR_RETURN = "err_ret"
ERR_SWAP = "err_swap"
ERR_PART = "err_part"
ERR_SET = "err_set"
_PREFIX = "borrow_ref_dynamic_test."


def module(builder, kind):
    kit_statements = [
        builder.let("lt", builder.import_local("lifetimes", "lifetimes.atz")),
        builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")),
        builder.option_type_let(),
        builder.let("d", builder.define()),
        builder.let("int_t", builder.module_builder.types_int()),
        # a defined record type: an object of the value model (a record type literal is the compiler's constant
        # record, whose places are not referenceable; its defined form is)
        builder.let("rec_b", builder.call_method(builder.use("d"), "record", builder.string(_PREFIX + "rec"))),
        builder.call_method(
            builder.use("rec_b"),
            "impl",
            builder.record(entry("n", builder.use("int_t")), entry("k", builder.use("int_t"))),
        ),
        builder.let("rec_t", builder.field(builder.use("rec_b"), "type")),
        builder.let("list_t", builder.list_type(builder.use("int_t"))),
    ]
    # the owned locals the checks lend by reference (a plain value never converts to a borrow)
    for name in ["int", "rec", "list"]:
        kit_statements.append(
            builder.let(
                name + "_own",
                builder.field(
                    builder.call(builder.field(builder.use("destructor"), "local"), builder.use(name + "_t")), "own"
                ),
            )
        )
    for name, of in [
        ("rec_mut", ("mut_type", "rec_t")),
        ("rec_ref", ("ref_type", "rec_t")),
        ("list_mut", ("mut_type", "list_t")),
        ("int_mut", ("mut_type", "int_t")),
        ("int_ref", ("ref_type", "int_t")),
    ]:
        kit_statements.append(
            builder.let(name, builder.call(builder.field(builder.use("lt"), of[0]), builder.use(of[1])))
        )
    functions = []

    def function(name, parameters, result_type, body):
        """A dynamic function `name` over the parameters `params` (name, type variable) returning `ret` (a type
        variable or None), its body staged over `arg`."""
        functions.append(name)
        kit_statements.append(builder.let(name + "_b", builder.define_function(builder.use("d"), _PREFIX + name)))
        kit_statements.append(
            builder.function_implementation(
                builder.use(name + "_b"),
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
        [("k", "int_t")],
        None,
        builder.call(
            builder.module_builder.log(),
            builder.concatenate(builder.string("destroyed "), builder.to_string(argument(builder, "k"))),
        ),
    )
    # the counted resource of the swap check: an owned handle over a record, logging its mark when destroyed
    kit_statements.append(
        builder.let(
            "blk",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("rec_t")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.call(
                                builder.lower(builder.field(builder.use("destroyed_b"), "func")),
                                builder.record(entry("k", builder.field(builder.use("self"), "k"))),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    for field in ["own", "mut"]:
        kit_statements.append(builder.let("blk_" + field, builder.field(builder.use("blk"), field)))
    kit_statements.append(
        builder.let(
            "lset",
            builder.call(
                builder.field(builder.use("lt"), "set"),
                builder.record(entry("name", builder.string("b")), entry("count", builder.number(1))),
            ),
        )
    )
    kit_statements.append(
        builder.let(
            "lown",
            builder.call(
                builder.field(builder.use("lt"), "own"),
                builder.record(entry("set", builder.use("lset")), entry("under", builder.use("list_t"))),
            ),
        )
    )
    kit_statements.append(
        builder.let(
            "l0",
            builder.call(
                builder.field(builder.use("lt"), "at"),
                builder.record(
                    entry("set", builder.use("lset")),
                    entry("index", builder.number(0)),
                    entry("under", builder.use("list_t")),
                ),
            ),
        )
    )
    if kind == FIELD:
        function(
            "setn",
            [("m", "rec_mut"), ("n", "int_t")],
            None,
            builder.module_builder.set(builder.field(argument(builder, "m"), "n"), argument(builder, "n")),
        )
    function(
        "push", [("m", "list_mut"), ("n", "int_t")], None, builder.push(argument(builder, "m"), argument(builder, "n"))
    )
    function("geti", [("r", "int_ref")], "int_t", builder.return_(argument(builder, "r")))
    if kind == ERR_PASS:
        # a mutable borrow of an int passed: the callee's slot would be a copy
        function(
            "seti",
            [("m", "int_mut"), ("n", "int_t")],
            None,
            builder.module_builder.set(argument(builder, "m"), argument(builder, "n")),
        )
    if kind == ERR_RETURN:
        # a mutable borrow of an int returned: the result would be a copy
        function("keep", [("m", "int_mut")], "int_mut", builder.return_(argument(builder, "m")))
    if kind == ERR_SET:
        # the record replaced through a mutable borrow of it: the caller's binding would keep the old record
        function(
            "setr",
            [("m", "rec_mut"), ("v", "rec_t")],
            None,
            builder.module_builder.set(argument(builder, "m"), argument(builder, "v")),
        )
    if kind == ERR_SWAP:
        # the handle replaced through a mutable borrow of it: the caller's binding would keep the old handle
        function(
            "swap",
            [("b", "blk_mut")],
            None,
            builder.sequence(
                builder.let(
                    "nb",
                    builder.module_builder.as_(
                        builder.module_builder.as_(
                            builder.record(entry("n", builder.int_of(0)), entry("k", builder.int_of(42))),
                            builder.lower(builder.use("rec_t")),
                        ),
                        builder.lower(builder.use("blk_own")),
                    ),
                ),
                builder.module_builder.set(
                    argument(builder, "b"), builder.call(builder.field(builder.use("nb"), "move"), builder.tuple())
                ),
            ),
        )
    kit_statements.append(builder.finish(builder.use("d")))
    kit_statements.append(
        builder.return_(
            builder.record(
                *[entry(name, builder.field(builder.use(name + "_b"), "func")) for name in functions],
                *[
                    entry(name, builder.use(name))
                    for name in ["rec_t", "int_own", "rec_own", "list_own", "int_mut", "blk_own", "lown", "l0"]
                ],
            )
        )
    )
    top = [builder.let("k", builder.lower(builder.sequence(*kit_statements)))]

    def kit(name):
        return builder.field(builder.use("k"), name)

    def log(label, value):
        return builder.call(
            builder.module_builder.log(), builder.concatenate(builder.string(label + " "), builder.to_string(value))
        )

    def owned_record(value, mark, owned):
        return builder.module_builder.as_(
            builder.module_builder.as_(
                builder.record(entry("n", builder.int_of(value)), entry("k", builder.int_of(mark))), kit("rec_t")
            ),
            kit(owned),
        )

    top.append(builder.let("r", owned_record(1, 9, "rec_own")))
    if kind == FIELD:
        top += [
            builder.call(kit("setn"), builder.record(entry("m", builder.use("r")), entry("n", builder.int_of(5)))),
            log("field", builder.field(builder.use("r"), "n")),
        ]
        return top
    top += [
        builder.let(
            "l",
            builder.module_builder.as_(
                builder.list_new(builder.module_builder.types_int(), builder.int_of(1)), kit("list_own")
            ),
        ),
        builder.call(kit("push"), builder.record(entry("m", builder.use("l")), entry("n", builder.int_of(7)))),
        log("pushed", builder.field(builder.use("l"), "len")),
        builder.let("i", builder.module_builder.as_(builder.int_of(3), kit("int_own"))),
        log("shared", builder.call(kit("geti"), builder.record(entry("r", builder.use("i"))))),
    ]
    if kind == ERR_BIND:
        top += [
            builder.let("im", builder.module_builder.as_(builder.use("i"), kit("int_mut"))),
            builder.module_builder.set(builder.use("im"), builder.int_of(2)),
        ]
    if kind == ERR_PASS:
        top.append(
            builder.call(kit("seti"), builder.record(entry("m", builder.use("i")), entry("n", builder.int_of(7))))
        )
    if kind == ERR_RETURN:
        top.append(builder.call(kit("keep"), builder.record(entry("m", builder.use("i")))))
    if kind == ERR_PART:
        top += [
            builder.let("rm", builder.module_builder.as_(builder.field(builder.use("r"), "n"), kit("int_mut"))),
            builder.module_builder.set(builder.use("rm"), builder.int_of(2)),
        ]
    if kind == ERR_SET:
        top += [
            builder.call(
                kit("setr"),
                builder.record(
                    entry("m", builder.use("r")),
                    entry(
                        "v",
                        builder.module_builder.as_(
                            builder.record(entry("n", builder.int_of(8)), entry("k", builder.int_of(8))), kit("rec_t")
                        ),
                    ),
                ),
            ),
            log("replaced", builder.field(builder.use("r"), "n")),
        ]
    if kind == ERR_SWAP:
        top += [
            builder.let("b", owned_record(0, 1, "blk_own")),
            builder.call(kit("swap"), builder.record(entry("b", builder.use("b")))),
            log("swapped", builder.field(builder.use("b"), "k")),
        ]
    top += [
        builder.let(
            "o",
            builder.module_builder.as_(
                builder.list_new(builder.module_builder.types_int(), builder.int_of(1)), kit("lown")
            ),
        ),
        builder.push(builder.use("o"), builder.int_of(6)),
        builder.let("ol", builder.module_builder.as_(builder.use("o"), kit("l0"))),
        log("level", builder.call_method(builder.use("ol"), "get", builder.int_of(1))),
    ]
    return top
