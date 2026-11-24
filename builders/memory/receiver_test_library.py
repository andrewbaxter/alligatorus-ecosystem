"""receiver_test_library_llvm.atz: a test library (receiver_test's): a kinded owned handle whose `mut`-self method takes
a tracked borrow of its own type. `recv.cell(())` (a const function, as every library's type factory) yields `{new,
ref}`: `new()` an owned cell (destructor_sys's `host_owning`: a heap i32 holding 1) of the handle type `cell_handle`
(target_builder's `handle_type` over `ptr(void)`, the cell read as an i32), `ref` the owned type's shared borrow type.
On a cell: `get()` (`shared` self) is its value, `add(other)` (`mut` self; `other` a `ref`) adds the referenced cell's
value into it. `first.add(second as ref)` over two cells is fine; `first.add(first as ref)` must be refused by the
tracker (lifetimes.atz `activation_check`: an argument holding a borrow of the receiver's root while the receiver is
promoted to mutable for the call), not by a type error. `make()` (`shared` self, a `borrow` result: values.atz's
`method_result_borrow`) yields a NEW owned cell by value: a borrow-result method's body must yield a place of the
receiver, so `first.make()` is a compile error (lifetimes `host_wrap`: a borrow needs a place), not a compiler panic
(receiver_test_error_borrow). The method dependencies are fields of the handle (host locals of the method bodies):
`method_get` directly; `method_add`, whose type names the owned type's borrow (made from the handle value, which holds
the fields), through `late_methods`, a map by method name filled once the owned type exists."""

from ..core import values
from ..source_builder import entry
from ..memory import destructor
from ..memory.destructor import floor_none, levels_dispatch, levels_implementation
from ..target_builder import (
    TargetLlvm,
    argument,
    bind_value_aspects,
    body,
    const_function,
    const_result,
    convert,
    function_type_of,
    function_dependency,
    graft,
    handle_methods,
    handle_type,
    construct,
    pointer_at,
    self_value,
    string_type,
    eval_type,
    lower_times,
)

FILE = "receiver_test_library_llvm.atz"
METHODS = ["add", "get", "make"]
KINDS = {"add": ("mut", "value"), "get": ("shared", "value"), "make": ("shared", "borrow")}
# A dependency body is staged in the const function's host body: a host local is one stage up, a module binding two.
BODY_HOST = 1
BODY_MODULE = 2


def _cell(builder, pointer):
    """The cell of the block `pointer` (a `pointer_void`, the representation: the void pointer every handle keeps), as
    an i32."""
    return pointer_at(
        builder,
        convert(
            builder,
            lower_times(builder, builder.use("pointer_cast"), BODY_HOST),
            pointer,
            lower_times(builder, builder.use("pointer_i32"), BODY_HOST),
        ),
        builder.number(0),
    )


def _dependency(builder, name, parameters, parameter_types, result_type, *body_):
    """Host statement: the dependency `name` over the host-local types `parameter_types`/`result_type`, bound as
    `name`."""
    library = builder.lower(builder.use("lib"))
    return builder.let(
        name,
        function_dependency(
            builder,
            builder.field(library, "host_function_dependency"),
            builder.string(name),
            parameters,
            function_type_of(
                builder, library, [builder.use(type_name) for type_name in parameter_types], builder.use(result_type)
            ),
            builder.stage(builder.sequence(*body_)),
        ),
    )


def _setup(builder, out, target):
    """In the const function's host body: the dependencies, the handle value, the owned type and the result."""
    for name in ["i32", "void", "pointer_cast", "pointer_void", "pointer_i32"]:
        out.append(builder.let(name, builder.lower(builder.use(name))))
    out.append(
        _dependency(
            builder,
            "method_new",
            [],
            [],
            "pointer_void",
            builder.let("__pointer", target.malloc(builder, builder.number(4), BODY_MODULE)),
            builder.module_builder.set(
                _cell(builder, builder.use("__pointer")),
                builder.module_builder.as_(builder.number(1), lower_times(builder, builder.use("i32"), BODY_HOST)),
            ),
            builder.return_(builder.use("__pointer")),
        )
    )
    out.append(
        _dependency(
            builder,
            "method_free",
            ["self"],
            ["pointer_void"],
            "void",
            target.free(builder, builder.use("self"), BODY_MODULE),
        )
    )
    out.append(
        _dependency(
            builder,
            "method_get",
            ["self"],
            ["pointer_void"],
            "i32",
            builder.return_(_cell(builder, builder.use("self"))),
        )
    )
    out.append(builder.let("late_methods", builder.map_new(string_type(builder), builder.module_builder.eval_value())))
    out.append(
        builder.let(
            "raw",
            builder.module_builder.as_(
                construct(
                    builder,
                    "cell_handle",
                    entry("floor", floor_none(builder)),
                    entry("pointer_void", builder.use("pointer_void")),
                    entry("method_get", builder.use("method_get")),
                    entry("late_methods", builder.use("late_methods")),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    out.append(
        builder.let(
            "owned_parts",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "host_owning")),
                builder.record(
                    entry("under", builder.use("raw")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.call(
                                builder.lower(builder.use("method_free")),
                                builder.module_builder.as_(
                                    builder.use("self"), builder.lower(builder.use("pointer_void"))
                                ),
                            )
                        ),
                    ),
                    entry("new", builder.use("method_new")),
                ),
            ),
        )
    )
    out.append(builder.let("reference_type", builder.field(builder.use("owned_parts"), "ref")))
    # the referenced cell's value through its own `get` (a `shared`-self method on the borrow)
    out.append(
        _dependency(
            builder,
            "method_add",
            ["self", "other"],
            ["pointer_void", "reference_type"],
            "void",
            builder.module_builder.set(
                _cell(builder, builder.use("self")),
                builder.module_builder.operator_add(
                    _cell(builder, builder.use("self")),
                    builder.call(builder.field(builder.use("other"), "get"), builder.tuple()),
                ),
            ),
        )
    )
    out.append(
        builder.call_method(
            builder.use("late_methods"), "put", builder.tuple(builder.string("add"), builder.use("method_add"))
        )
    )
    out.append(
        builder.call_method(
            builder.use("late_methods"),
            "put",
            builder.tuple(builder.string("new"), builder.field(builder.use("owned_parts"), "new")),
        )
    )
    out.append(
        const_result(
            builder, ("new", builder.field(builder.use("owned_parts"), "new")), ("ref", builder.use("reference_type"))
        )
    )


def module(builder):
    target = TargetLlvm()
    out = []
    target.imports(builder, out, heap=True)
    out.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, out)
    out.append(builder.let("definer", builder.define()))
    out.append(builder.option_type_let())
    for name in ["i32", "void", "pointer_cast", "pointer_to_integer"]:
        out.append(builder.let(name, builder.field(builder.use("lib"), name)))
    out.append(
        builder.let("pointer_void", builder.call(builder.field(builder.use("lib"), "pointer"), builder.use("void")))
    )
    out.append(
        builder.let("pointer_i32", builder.call(builder.field(builder.use("lib"), "pointer"), builder.use("i32")))
    )
    fields = [
        entry("floor", builder.field(builder.use("destructor"), "floor_type")),
        entry("pointer_void", eval_type(builder)),
        entry("method_get", builder.module_builder.eval_value()),
        entry("late_methods", builder.map_type(string_type(builder), builder.module_builder.eval_value())),
    ]
    handle_type(
        builder,
        out,
        "cell_handle",
        "cell_handle_interface",
        "recv cell",
        fields,
        {},
        METHODS,
        under="pointer_void",
        kinds=KINDS,
        extra_dispatch=[levels_dispatch(builder)],
    )
    levels_implementation(builder, out, "cell_handle")

    def method_body(name):
        if name == "add":
            return builder.call(
                builder.lower(builder.call_method(builder.use("late_methods"), "get", builder.string("add"))),
                builder.tuple(self_value(builder, "pointer_void"), graft(builder, argument(builder, "argument"))),
            )
        if name == "get":
            return builder.call(builder.lower(builder.use("method_get")), self_value(builder, "pointer_void"))
        if name == "make":
            return builder.call(
                builder.lower(builder.call_method(builder.use("late_methods"), "get", builder.string("new"))),
                builder.tuple(),
            )
        raise AssertionError(name)

    handle_methods(builder, out, "cell_handle", "cell_handle_interface", fields, METHODS, method_body)
    parts = []
    _setup(builder, parts, target)
    const_function(builder, out, "cell_definition", "recv.cell", body(builder, *parts))
    out.append(builder.finish(builder.use("definer")))
    out.append(builder.return_(builder.record(entry("cell", builder.field(builder.use("cell_definition"), "func")))))
    return out
