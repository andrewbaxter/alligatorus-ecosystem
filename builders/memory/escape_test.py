"""escape-test.atz: an llvm app checking that a borrow never outlives the binding it is rooted at, whatever its type
is spelled as. The exit status is the number of failed checks; the controls:
- `make_block(mark)` returns an owned block (destructor.atz, freed when it drops) it marks `mark`: the value moves out
to the
  caller, which reads the mark back;
- a labeled block's result borrowing an owned local i32 (`destructor.local`) bound outside the block, assigned
  through after the block; the same over an owned block, its mark assigned through the block's mutable borrow;
- reborrows: a reference loaded through a borrow binding that has an origin is rooted at that origin (the binding
  holds its own stake on the place and is no root), so it outlives the binding: a labeled block binding
  `borrow = number as mut` of an owned local `number` outside it and yielding `borrow as mut`, assigned through after
  the block; a lifetime function (`lifetimes.input/output`, `reborrow_field(record)`) binding `borrow = record as mut`
  of its borrowed record parameter and yielding `borrow.value as mut` out of its labeled body, assigned through by the
  caller.

ERROR_MODES each build one function that must fail to compile. Returns: a function returning a borrow of its own owned
local i32 typed as the plain `lifetimes.ref(i32)` (`return_local_ref`) or `lifetimes.mut(i32)` (`return_local_mut`), and
of its own owned block typed as the plain `lifetimes.ref/mut` of the block's under pointer (`return_owned_ref`,
`return_owned_mut`); a borrow of a field of its own owned local record typed as the plain `lifetimes.mut(i32)`
(`return_field`); a reborrow of its own owned local through a borrow binding of it (`return_through_owned`: the owner
dies with the function); a reborrow through a borrow binding of its plain borrow parameter (`return_through_parameter`:
a parameter binding is a root, nothing past it is known). Blocks: a labeled block's result borrowing a binding of that
block (dropped at its end), an owned local i32 (`block_local`), an owned block (`block_owned`), a field of an owned
local record (`block_field`), a reborrow through a borrow binding of the block's owned local (`block_through_owned`).
"""

from ..source_builder import entry
from ..llvm.app import fails_check, module_function, lifetime_function_dependencies, llvm_setup, main_function
from .counted import block_marker, marked_block
from ..root_mode import APP, root_mode_finish

ERROR_MODES = [
    "return_local_ref",
    "return_local_mut",
    "return_owned_ref",
    "return_owned_mut",
    "return_field",
    "return_through_owned",
    "return_through_parameter",
    "block_local",
    "block_owned",
    "block_field",
    "block_through_owned",
]


def _function_type(builder, parameters, result):
    return builder.call(
        builder.field(builder.use("llvm"), "function"),
        builder.record(entry("parameters", builder.tuple(*parameters)), entry("return_type", result)),
    )


def module(builder, mode=APP):
    error = mode.removeprefix("error_") if mode.startswith("error_") else None
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes-sys.atz")))
    top.append(builder.let("destructor", builder.import_local("destructor", "destructor-sys.atz")))
    top.append(
        builder.let(
            "type_pointer_void",
            builder.call(builder.field(builder.use("llvm"), "pointer"), builder.field(builder.use("llvm"), "void")),
        )
    )
    top.append(
        builder.let(
            "type_pointer_i32", builder.call(builder.field(builder.use("llvm"), "pointer"), builder.use("type_i32"))
        )
    )
    top.append(builder.let("pointer_cast", builder.field(builder.use("llvm"), "pointer_cast")))
    top.append(
        builder.let(
            "block",
            builder.call(
                builder.field(builder.use("destructor"), "type"),
                builder.record(
                    entry("under", builder.use("type_pointer_void")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.call(builder.lower(builder.field(builder.use("libc"), "free")), builder.use("self"))
                        ),
                    ),
                ),
            ),
        )
    )
    for field in ["type", "own", "mut"]:
        top.append(builder.let("block_" + field, builder.field(builder.use("block"), field)))
    top.append(
        builder.let(
            "record_type",
            builder.call(
                builder.field(builder.use("llvm"), "record"),
                builder.record(entry("value", builder.use("type_i32")), entry("mark", builder.use("type_i32"))),
            ),
        )
    )
    for name, of in [("i32_owned_local", "type_i32"), ("record_owned_local", "record_type")]:
        top.append(
            builder.let(
                name,
                builder.field(builder.call(builder.field(builder.use("destructor"), "local"), builder.use(of)), "own"),
            )
        )
    for name, function, of in [
        ("i32_reference", "ref_type", "type_i32"),
        ("i32_mutable", "mut_type", "type_i32"),
        ("pointer_void_reference", "ref_type", "type_pointer_void"),
        ("pointer_void_mutable", "mut_type", "type_pointer_void"),
    ]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("lifetimes"), function), builder.use(of))))
    top.append(
        builder.let(
            "record_mutable",
            builder.call(builder.field(builder.use("lifetimes"), "mut_type"), builder.use("record_type")),
        )
    )
    top.append(
        builder.let("make_function_type", _function_type(builder, [builder.use("type_i32")], builder.use("block_type")))
    )
    top.append(builder.let("main_function_type", _function_type(builder, [], builder.use("type_i32"))))

    def lower_use(name):
        return builder.lower(builder.use(name))

    def i32(value):
        return builder.module_builder.as_(builder.number(value), lower_use("type_i32"))

    def plain(name, parameters, function_type, *statements):
        top.append(
            module_function(
                builder, "llvm", "llvm_module", name, parameters, function_type, builder.sequence(*statements)
            )
        )

    def plain_call(name, *arguments):
        return builder.call(lower_use(name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def marker(block):
        return block_marker(builder, lower_use, block)

    def block(name, mark):
        return marked_block(builder, lower_use, name, mark)

    def local(name, value):
        return builder.let(name, builder.module_builder.as_(value, lower_use("i32_owned_local")))

    def rec_local(name):
        return builder.let(
            name,
            builder.module_builder.as_(
                builder.module_builder.as_(
                    builder.record(entry("value", i32(1)), entry("mark", i32(2))), lower_use("record_type")
                ),
                lower_use("record_owned_local"),
            ),
        )

    def yielded(label, *statements):
        """A labeled block running `statements`, the last of which is its result."""
        return builder.module_builder.labeled(
            label, builder.sequence(*statements[:-1], builder.module_builder.return_to(label, statements[-1]))
        )

    def as_mut(value, type_name="i32_mutable"):
        return builder.module_builder.as_(value, lower_use(type_name))

    plain(
        "make_block",
        ["mark"],
        "make_function_type",
        *block("owned", builder.use("mark")),
        builder.return_(builder.use("owned")),
    )
    if error is None:
        # the reborrow `borrow.value as mut` leaves the labeled body through its landing and the output's cast: rooted
        # at the parameter `record` (the binding `borrow` holds its own stake on it until the body ends), carrying its
        # level
        top.extend(
            lifetime_function_dependencies(
                builder,
                builder.use("llvm"),
                builder.use("lifetimes"),
                "reborrow_field",
                ["record"],
                ["record_mutable"],
                "i32_mutable",
                builder.module_builder.labeled(
                    "function_body",
                    builder.sequence(
                        builder.let("borrow", as_mut(builder.use("record"), "record_mutable")),
                        builder.module_builder.return_to(
                            "function_body", as_mut(builder.field(builder.use("borrow"), "value"))
                        ),
                    ),
                ),
            )
        )
        check = fails_check(builder)
        checks = [
            builder.let("fails", i32(0)),
            builder.sequence(
                builder.let("result", plain_call("make_block", i32(7))),
                check(builder.equal(marker(builder.use("result")), builder.number(7))),
            ),
            builder.sequence(
                local("number", i32(1)),
                builder.sequence(
                    builder.let(
                        "result",
                        yielded(
                            "yielding",
                            builder.let("inner", i32(4)),
                            builder.module_builder.as_(builder.use("number"), lower_use("i32_mutable")),
                        ),
                    ),
                    builder.module_builder.set(builder.use("result"), i32(3)),
                ),
                check(builder.equal(builder.use("number"), builder.number(3))),
            ),
            builder.sequence(
                *block("owned", i32(1)),
                builder.sequence(
                    builder.let(
                        "result",
                        yielded(
                            "yielding",
                            local("inner", i32(4)),
                            builder.module_builder.as_(builder.use("owned"), lower_use("block_mut")),
                        ),
                    ),
                    builder.module_builder.set(marker(builder.use("result")), i32(5)),
                ),
                check(builder.equal(marker(builder.use("owned")), builder.number(5))),
            ),
            builder.sequence(
                local("number", i32(1)),
                builder.sequence(
                    builder.let(
                        "result",
                        yielded(
                            "yielding",
                            builder.let("borrow", as_mut(builder.use("number"))),
                            as_mut(builder.use("borrow")),
                        ),
                    ),
                    builder.module_builder.set(builder.use("result"), i32(6)),
                ),
                check(builder.equal(builder.use("number"), builder.number(6))),
            ),
            builder.sequence(
                rec_local("record"),
                builder.sequence(
                    builder.let(
                        "result", plain_call("reborrow_field", as_mut(builder.use("record"), "record_mutable"))
                    ),
                    builder.module_builder.set(builder.use("result"), i32(9)),
                ),
                check(builder.equal(builder.field(builder.use("record"), "value"), builder.number(9))),
            ),
            builder.return_(builder.use("fails")),
        ]
    elif error.startswith("return_"):
        result_type, statements = {
            "return_local_ref": (
                "i32_reference",
                [
                    local("number", builder.use("value")),
                    builder.return_(builder.module_builder.as_(builder.use("number"), lower_use("i32_reference"))),
                ],
            ),
            "return_local_mut": (
                "i32_mutable",
                [
                    local("number", builder.use("value")),
                    builder.return_(builder.module_builder.as_(builder.use("number"), lower_use("i32_mutable"))),
                ],
            ),
            "return_owned_ref": (
                "pointer_void_reference",
                [
                    *block("owned", builder.use("value")),
                    builder.return_(
                        builder.module_builder.as_(builder.use("owned"), lower_use("pointer_void_reference"))
                    ),
                ],
            ),
            "return_owned_mut": (
                "pointer_void_mutable",
                [
                    *block("owned", builder.use("value")),
                    builder.return_(
                        builder.module_builder.as_(builder.use("owned"), lower_use("pointer_void_mutable"))
                    ),
                ],
            ),
            "return_field": (
                "i32_mutable",
                [
                    rec_local("record"),
                    builder.return_(
                        builder.module_builder.as_(
                            builder.field(builder.use("record"), "value"), lower_use("i32_mutable")
                        )
                    ),
                ],
            ),
            "return_through_owned": (
                "i32_mutable",
                [
                    local("number", builder.use("value")),
                    builder.let("borrow", as_mut(builder.use("number"))),
                    builder.return_(as_mut(builder.use("borrow"))),
                ],
            ),
            "return_through_parameter": (
                "i32_mutable",
                [builder.let("borrow", as_mut(builder.use("value"))), builder.return_(as_mut(builder.use("borrow")))],
            ),
        }[error]
        parameter_type = "i32_mutable" if error == "return_through_parameter" else "type_i32"
        top.append(
            builder.let(
                "bad_function_type", _function_type(builder, [builder.use(parameter_type)], builder.use(result_type))
            )
        )
        plain("bad", ["value"], "bad_function_type", *statements)
        argument = (
            builder.sequence(local("number", i32(1)), as_mut(builder.use("number")))
            if error == "return_through_parameter"
            else i32(1)
        )
        checks = [builder.let("result", plain_call("bad", argument)), builder.return_(i32(0))]
    else:
        result = {
            "block_local": [
                local("inner", builder.use("value")),
                builder.module_builder.as_(builder.use("inner"), lower_use("i32_mutable")),
            ],
            "block_owned": [
                *block("inner", builder.use("value")),
                builder.module_builder.as_(builder.use("inner"), lower_use("block_mut")),
            ],
            "block_field": [
                rec_local("inner"),
                builder.module_builder.as_(builder.field(builder.use("inner"), "value"), lower_use("i32_mutable")),
            ],
            "block_through_owned": [
                local("inner", builder.use("value")),
                builder.let("borrow", as_mut(builder.use("inner"))),
                as_mut(builder.use("borrow")),
            ],
        }[error]
        top.append(
            builder.let(
                "bad_function_type", _function_type(builder, [builder.use("type_i32")], builder.use("type_i32"))
            )
        )
        plain(
            "bad",
            ["value"],
            "bad_function_type",
            builder.let("result", yielded("yielding", *result)),
            builder.return_(builder.use("value")),
        )
        checks = [builder.return_(plain_call("bad", i32(1)))]
    top.append(main_function(builder, "llvm_module", "main_function_type", builder.sequence(*checks)))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))
    return top
