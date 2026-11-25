"""static_llvm.atz: one value of any `sync` type in a global slot, for state threads share without a handle passed to
every task: the opt-in, checked form of a global (llvm's `allocation_dependency` is the raw one, the sys layer's).

`static.type(element)` yields `{type, at, init, take}` for a constant element type `element`, which must pass
values.atz's `detach` walk (the slot is no function's: no borrow, no lifetime level, no loan), its `sync` walk (readers
on several threads reach it at once: an atomic shared pointer, a mutex of a sendable element, a number; a raw pointer or
a non-atomic shared value is refused) and its `send` walk (`init` and `take` move the element between the threads that
call them). Each call makes one slot (a zeroed global of the element type) and its initialized flag:
- `init(x)` moves `x` into the slot, once, on one thread before the threads that read it start (a second `init` traps;
  the flag is plain memory, ordered against the readers by their threads' start);
- `at()` is the slot's handle (`type`: an unowned, copyable value, `send` and `sync`; as every box handle it is made
  from a pointer, so a raw `llvm.pointer` cast to it is the sys-level forgery a raw pointer always is) whose `get()` is
  the element's shared in-place use (values.atz's element aspect, as a shared owner's) on any thread; `at` before `init`
  traps (the slot holds no element yet), and a handle taken before `take` is the app's to stop using;
- `take()` moves the element out (the slot zeroed and uninitialized again: a later `init` may refill it): what an app
  does at its end so the element drops (the heap check counts what a static keeps). The slot's functions
  (`static_<element>_element`, `_init`, `_take`, `_at`) are dependencies defined once per slot.
"""

from .. import target_builder
from . import destructor
from .box import _handle, _raw_of, SHARE
from ..core import values
from ..source_builder import entry
from ..target_builder import (
    argument,
    bind_value_aspects,
    body,
    const_function,
    const_type_argument,
    convert,
    code_value_has_value,
    code_value_type,
    error_code_value,
    function_type_of,
    function_dependency,
    identifier_of,
    loc,
    return_method,
    type_description,
    lower_times,
    xx,
)
from .destructor import floor_join, floor_none

FILE = "static_llvm.atz"
# the dependency bodies are staged in the const function's host body (as in box.py)
BODY_MODULE = 2
BODY_HOST = 1


def module(builder):
    label = "static.type"
    target = target_builder.TargetLlvm()
    top = []
    target.imports(builder, top)
    top.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    top.append(builder.let("values", builder.import_local("values", values.FILE)))
    top.append(builder.let("lifetimes", builder.import_local("lifetimes", "lifetimes_sys.atz")))
    bind_value_aspects(builder, top)
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    for name in ["i32", "u8", "void"]:
        top.append(builder.let(name, builder.field(builder.use("lib"), name)))
    for name, to in [("pointer_void", "void"), ("pointer_i32", "i32"), ("pointer_u8", "u8")]:
        top.append(builder.let(name, builder.call(builder.field(builder.use("lib"), "pointer"), builder.use(to))))
    for name in ["pointer_cast", "pointer_to_integer"]:
        top.append(builder.let(name, builder.field(builder.use("lib"), name)))
    _handle(builder, top, "static_handle", "static", SHARE, threads=True)

    def host_use(name):
        return builder.lower(builder.use(name))

    def module_use(name):
        return lower_times(builder, builder.use(name), BODY_MODULE)

    def module_field(library, name):
        return lower_times(builder, builder.field(builder.use(library), name), BODY_MODULE)

    def dependency(suffix, parameters, parameter_types, result_type, body_):
        return function_dependency(
            builder,
            builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
            builder.concatenate(builder.use("name"), builder.string(suffix)),
            parameters,
            function_type_of(builder, builder.lower(builder.use("lib")), parameter_types, result_type),
            body_,
        )

    def slot_address():
        """The slot's address (a `pointer_void`), in a body."""
        return convert(
            builder,
            module_field("lib", "pointer_cast"),
            builder.call(host_use("slot"), builder.tuple()),
            module_use("pointer_void"),
        )

    def flag():
        """The initialized flag's place, in a body."""
        return target_builder.pointer_at(
            builder, builder.call(host_use("flag_dependency"), builder.tuple()), builder.number(0)
        )

    def place():
        """The element's place in the slot, in a body."""
        return target_builder.pointer_at(
            builder,
            convert(builder, module_field("lib", "pointer_cast"), slot_address(), host_use("element_pointer")),
            builder.number(0),
        )

    def trap():
        return builder.call(module_field("lib", "trap"), builder.tuple())

    parts = [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(builder, error_code_value(builder, loc(builder), label + ": argument has no value")),
        ),
        *const_type_argument(builder, label, builder.use("argument_value"), "element"),
        # the slot is no function's (`detach`), readers on several threads reach it (`sync`), `init` and `take` move
        # the element between threads (`send`)
        *[
            target_builder.unwrap_or(
                builder,
                builder.call(
                    builder.lower(builder.field(builder.use("values"), check)),
                    builder.record(
                        entry("xx", xx(builder)), entry("loc", loc(builder)), entry("type", builder.use("element"))
                    ),
                ),
                target_builder.fail_return(builder),
            )
            for check in ["detach_check", "sync_check", "send_check"]
        ],
        builder.let(
            "floor", floor_join(builder, floor_none(builder), builder.use("element"), code_value_type(builder))
        ),
        builder.if_only(
            builder.field(builder.use("floor"), "is_some"),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string(label + ": "),
                        type_description(builder, builder.use("element")),
                        builder.string(" holds a lifetime level: a static is no function's"),
                    ),
                ),
            ),
        ),
        *[
            builder.let(name, builder.lower(builder.use(name)))
            for name in ["pointer_void", "pointer_i32", "void", "i32", "pointer_cast", "pointer_to_integer"]
        ],
        builder.let(
            "name",
            builder.concatenate(
                builder.string("static_"), identifier_of(builder, type_description(builder, builder.use("element")))
            ),
        ),
        builder.let(
            "element_pointer",
            builder.call(builder.lower(builder.field(builder.use("lib"), "host_pointer")), builder.use("element")),
        ),
        builder.let(
            "dependency_element",
            dependency(
                "_element",
                ("block",),
                [builder.use("pointer_void")],
                builder.use("element_pointer"),
                builder.stage(
                    builder.sequence(
                        builder.return_(
                            convert(
                                builder,
                                lower_times(builder, builder.use("pointer_cast"), BODY_HOST),
                                builder.use("block"),
                                lower_times(builder, builder.use("element_pointer"), BODY_HOST),
                            )
                        )
                    )
                ),
            ),
        ),
        # the slot (a zeroed global of the element type) and its flag
        builder.let(
            "slot",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "host_allocation_dependency")),
                builder.record(
                    entry("name", builder.concatenate(builder.use("name"), builder.string("_slot"))),
                    entry("type", builder.use("element")),
                ),
            ),
        ),
        builder.let(
            "flag_dependency",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "host_allocation_dependency")),
                builder.record(
                    entry("name", builder.concatenate(builder.use("name"), builder.string("_flag"))),
                    entry("type", builder.use("i32")),
                ),
            ),
        ),
        builder.let("handle_type", _raw_of(builder, "static_handle")),
        builder.let(
            "at_dependency",
            dependency(
                "_at",
                (),
                [],
                builder.use("handle_type"),
                builder.stage(
                    builder.sequence(
                        builder.if_only(builder.equal(flag(), builder.number(0)), trap()),
                        builder.return_(builder.module_builder.as_(slot_address(), host_use("handle_type"))),
                    )
                ),
            ),
        ),
        builder.let(
            "init_dependency",
            dependency(
                "_init",
                ("value",),
                [builder.use("element")],
                builder.use("void"),
                builder.stage(
                    builder.sequence(
                        builder.if_only(builder.not_(builder.equal(flag(), builder.number(0))), trap()),
                        builder.module_builder.set(
                            flag(), builder.module_builder.as_(builder.number(1), module_use("i32"))
                        ),
                        builder.call(
                            module_field("values", "element_put"), builder.tuple(place(), builder.use("value"))
                        ),
                    )
                ),
            ),
        ),
        builder.let(
            "take_dependency",
            dependency(
                "_take",
                (),
                [],
                builder.use("element"),
                builder.stage(
                    builder.sequence(
                        builder.if_only(builder.equal(flag(), builder.number(0)), trap()),
                        builder.module_builder.set(
                            flag(), builder.module_builder.as_(builder.number(0), module_use("i32"))
                        ),
                        builder.return_(builder.call(module_field("values", "element_take"), place())),
                    )
                ),
            ),
        ),
        target_builder.const_result(
            builder,
            ("type", builder.use("handle_type")),
            ("at", builder.use("at_dependency")),
            ("init", builder.use("init_dependency")),
            ("take", builder.use("take_dependency")),
        ),
    ]
    const_function(
        builder,
        top,
        "type_definition",
        label,
        body(builder, *parts),
        result=("record", [("type", "type"), ("at", "wrapper"), ("init", "wrapper"), ("take", "wrapper")]),
        argument_spec="type",
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(builder.return_(builder.record(entry("type", builder.field(builder.use("type_definition"), "func")))))
    return top
