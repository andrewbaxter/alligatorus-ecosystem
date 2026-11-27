"""raw_place_test.atz: an llvm app over raw places of types whose values drop. The values are built from `block`, a
destructor.atz type over `ptr(void)` counting its destroys into a zeroed global: `block` itself (`own`), an option of
one (`option`) and a struct with one beside an i32 (`record`). Each has a zeroed static block of its type, its raw
place the element of the block's pointer (`pointer.at(0)`). The app exits with 0, else the number of the first check
that failed:
- for each kind, a value put into the empty place (values.atz's `element_put`), its owned place used in place
  (`element_use` of the block's place and of the struct's `block` field, a mutable borrow bound), taken out
  (`element_take`: the binding owns it and drops it at its block's end, one destroy), a second one put and taken out
  (another): nothing destroys a value while it is in the place, and every value put is destroyed once;
- an option binding assigned through a mutable borrow of it: the old value is dropped at the assignment, the new one
  with the binding.

ERR_<kind> builds a plain assignment to such a raw place (`pointer.at(0) = value`), which the build refuses: nothing
tracks whether the place holds a value, so it could neither drop the old value nor know there is none. `field` assigns
the struct's `block` field through the raw place of the struct (`pointer.at(0).block = value`). ERR_read_<kind> binds
the kind's raw place holding a value (`let read = pointer.at(0)`), `read_field` the struct's `block` field
(`pointer.at(0).block`), and `discard_own` reads the block's place as a statement: each read moves the value out while
the place still holds it, so it is refused (llvm's raw places refuse to be read whole); `element_use` and
`element_take` are the operations.
"""

from .. import target_builder

from ..llvm.app import typed_function_dependency
from ..root_mode import APP, platform_let, root_mode_finish

KINDS = ["own", "option", "record"]
# ERR_<read>: the kind put into its place, then the place (or a part of it) read whole
READS = {
    "read_own": ("own", None),
    "read_option": ("option", None),
    "read_record": ("record", None),
    "read_field": ("record", "block"),
}
ERRORS = KINDS + ["field", "discard_own"] + list(READS)


def _lower_use(builder, name):
    return builder.lower(builder.use(name))


def module(builder, error=None):
    top = []
    top.append(builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")))
    top.append(builder.let("llvm_module", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    top.append(builder.let("heap", builder.import_local("libc", "libc_hosted.atz")))

    def library():
        return builder.use("llvm")

    for kind_type in ["i32", "void"]:
        top.append(builder.let("type_" + kind_type, builder.field(library(), kind_type)))
    top.append(
        builder.let("type_pointer_void", builder.call(builder.field(library(), "pointer"), builder.use("type_void")))
    )
    top.append(
        builder.let("type_pointer_i32", builder.call(builder.field(library(), "pointer"), builder.use("type_i32")))
    )
    top.append(builder.let("pointer_cast", builder.field(library(), "pointer_cast")))

    def static(name, type_name):
        """A zeroed static block of the type binding `type_name`."""
        return builder.call(
            builder.field(library(), "allocation_dependency"),
            builder.record(builder.entry("name", builder.string(name)), builder.entry("type", builder.use(type_name))),
        )

    top.append(builder.let("count", static("destroy_count", "type_i32")))

    def at_0(block, pointer_type):
        return target_builder.pointer_at(
            builder,
            target_builder.convert(
                builder,
                _lower_use(builder, "pointer_cast"),
                builder.call(_lower_use(builder, block), builder.tuple()),
                _lower_use(builder, pointer_type),
            ),
            builder.number(0),
        )

    def count():
        return at_0("count", "type_pointer_i32")

    top.append(
        typed_function_dependency(
            builder,
            library(),
            "destroy",
            ["pointer"],
            ["type_pointer_void"],
            "type_void",
            builder.sequence(
                builder.module_builder.set(count(), builder.module_builder.operator_add(count(), builder.number(1))),
                builder.call(builder.field(_lower_use(builder, "heap"), "free"), builder.use("pointer")),
            ),
        )
    )
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor_sys.atz")))
    top.append(builder.let("values", builder.import_local("values", "values.atz")))
    top.append(
        builder.let(
            "block",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    builder.entry("under", builder.use("type_pointer_void")),
                    builder.entry(
                        "destroy",
                        builder.stage(builder.call(builder.lower(builder.use("destroy")), builder.use("self"))),
                    ),
                ),
            ),
        )
    )
    for name, field in [("block_type", "type"), ("block_owned", "own")]:
        top.append(builder.let(name, builder.field(builder.use("block"), field)))
    top.append(builder.let("option", builder.import_local("option", "option_llvm.atz")))
    top.append(
        builder.let(
            "block_option", builder.call(builder.field(builder.use("option"), "type"), builder.use("block_type"))
        )
    )
    top.append(builder.let("block_option_mutable", builder.field(builder.use("block_option"), "mut")))
    kind_types = {
        "own": builder.use("block_type"),
        "option": builder.field(builder.use("block_option"), "type"),
        "record": builder.call(
            builder.field(library(), "record"),
            builder.record(
                builder.entry("block", builder.use("block_type")), builder.entry("number", builder.use("type_i32"))
            ),
        ),
    }
    for kind, kind_type in kind_types.items():
        top.append(builder.let("type_" + kind, kind_type))
        top.append(
            builder.let(
                "pointer_" + kind, builder.call(builder.field(library(), "pointer"), builder.use("type_" + kind))
            )
        )
        top.append(builder.let("cell_" + kind, static("cell_" + kind, "type_" + kind)))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), _lower_use(builder, "type_i32"))

    def block():
        return builder.module_builder.as_(
            builder.call(builder.field(_lower_use(builder, "heap"), "malloc"), builder.number(16)),
            _lower_use(builder, "block_owned"),
        )

    def some(value):
        return builder.call(builder.lower(builder.field(builder.use("block_option"), "some")), value)

    def value(kind):
        if kind == "own":
            return block()
        if kind == "option":
            return some(block())
        return builder.module_builder.as_(
            builder.record(builder.entry("block", block()), builder.entry("number", i32(1))),
            _lower_use(builder, "type_record"),
        )

    def place(kind):
        return at_0("cell_" + kind, "pointer_" + kind)

    def values_operation(name, argument):
        return builder.call(builder.lower(builder.field(builder.use("values"), name)), argument)

    numbers = iter(range(1, 100))
    # the owned places used in place (a mutable borrow of each, bound): the block's, the struct's `block` field
    used = {"own": place("own"), "record": builder.field(place("record"), "block")}

    # the checking functions of the app (the error modes check nothing)
    checking = []
    # `destroyed(fails, number, expected)`: the status after check `number` that the destroy count is `expected` (the
    # first failed check's number is the status)
    checking.append(
        typed_function_dependency(
            builder,
            library(),
            "destroyed",
            ["fails", "number", "expected"],
            ["type_i32", "type_i32", "type_i32"],
            "type_i32",
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_and(
                        builder.not_(builder.equal(count(), builder.use("expected"))),
                        builder.equal(builder.use("fails"), builder.number(0)),
                    ),
                    builder.return_(builder.use("number")),
                ),
                builder.return_(builder.use("fails")),
            ),
        )
    )

    def destroyed_status(status, number, expected):
        return builder.call(_lower_use(builder, "destroyed"), builder.tuple(builder.use(status), number, expected))

    def destroyed(expected):
        return builder.module_builder.set(
            builder.use("fails"), destroyed_status("fails", i32(next(numbers)), i32(expected))
        )

    def plus(name, amount):
        return builder.module_builder.operator_add(builder.use(name), i32(amount))

    # `cycle_<kind>(fails, first, destroys)`: the status after a value put into the kind's empty place (check `first`:
    # nothing destroyed beyond `destroys`), taken out (check `first + 1` while the binding owns it), and dropped with
    # the binding (check `first + 2`: one more destroy)
    for kind in KINDS:
        checking.append(
            typed_function_dependency(
                builder,
                library(),
                "cycle_" + kind,
                ["fails", "first", "destroys"],
                ["type_i32", "type_i32", "type_i32"],
                "type_i32",
                builder.sequence(
                    values_operation("element_put", builder.tuple(place(kind), value(kind))),
                    *(
                        [builder.sequence(builder.let("used", values_operation("element_use", used[kind])))]
                        if kind in used
                        else []
                    ),
                    builder.let("status", destroyed_status("fails", builder.use("first"), builder.use("destroys"))),
                    builder.sequence(
                        builder.let("old", values_operation("element_take", place(kind))),
                        builder.module_builder.set(
                            builder.use("status"), destroyed_status("status", plus("first", 1), builder.use("destroys"))
                        ),
                    ),
                    builder.return_(destroyed_status("status", plus("first", 2), plus("destroys", 1))),
                ),
            )
        )

    statements = [builder.let("fails", i32(0))]
    if error is None:
        top += checking
        destroys = 0
        for kind in KINDS:
            for _ in range(2):
                first = next(numbers)
                next(numbers)
                next(numbers)
                statements.append(
                    builder.module_builder.set(
                        builder.use("fails"),
                        builder.call(
                            _lower_use(builder, "cycle_" + kind),
                            builder.tuple(builder.use("fails"), i32(first), i32(destroys)),
                        ),
                    )
                )
                destroys += 1
        statements += [
            builder.sequence(
                builder.let("option_value", some(block())),
                builder.sequence(
                    builder.let(
                        "option_borrow",
                        builder.module_builder.as_(
                            builder.use("option_value"), _lower_use(builder, "block_option_mutable")
                        ),
                    ),
                    builder.module_builder.set(builder.use("option_borrow"), some(block())),
                ),
                destroyed(destroys + 1),
            ),
            destroyed(destroys + 2),
        ]
    elif error in READS:
        read_kind, read_field = READS[error]
        read = place(read_kind) if read_field is None else builder.field(place(read_kind), read_field)
        statements += [
            values_operation("element_put", builder.tuple(place(read_kind), value(read_kind))),
            builder.sequence(builder.let("read", read)),
        ]
    elif error == "discard_own":
        statements += [values_operation("element_put", builder.tuple(place("own"), value("own"))), place("own")]
    elif error == "field":
        statements += [
            values_operation("element_put", builder.tuple(place("record"), value("record"))),
            builder.module_builder.set(builder.field(place("record"), "block"), block()),
        ]
    else:
        statements += [
            values_operation("element_put", builder.tuple(place(error), value(error))),
            builder.module_builder.set(place(error), value(error)),
        ]
    top.append(
        builder.let(
            "main_function_type",
            builder.call(
                builder.field(library(), "function"),
                builder.record(
                    builder.entry("parameters", builder.tuple()), builder.entry("return_type", builder.use("type_i32"))
                ),
            ),
        )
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
                    builder.entry(
                        "body", builder.stage(builder.sequence(*statements, builder.return_(builder.use("fails"))))
                    ),
                ),
            ),
        )
    )
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
