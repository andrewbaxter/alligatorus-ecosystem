"""recv-test-lib-llvm.atz: a test library (recv-test's): a kinded owned handle whose `mut`-self method takes a tracked
borrow of its own type. `recv.cell(())` (a const function, as every library's type factory) yields `{new, ref}`:
`new()` an owned cell (destructor-sys's `h_owning`: a heap i32 holding 1) of the handle type `ct` (target_mb's
`handle_type` over `ptr(void)`, the cell read as an i32), `ref` the owned type's shared borrow type. On a cell: `get()`
(`shared` self) is its value, `add(o)` (`mut` self; `o` a `ref`) adds the referenced cell's value into it. `x.add(y as
ref)` over two cells
is fine; `x.add(x as ref)` must be refused by the tracker (lifetimes.atz `activation_check`: an argument holding a
borrow of the receiver's root while the receiver is promoted to mutable for the call), not by a type error. `mk()`
(`shared` self, a `borrow` result: values.atz's `mr_borrow`) yields a NEW owned cell by value: a borrow-result
method's body must yield a place of the receiver, so `x.mk()` is a compile error (lifetimes `h_wrap`: a borrow needs
a place), not a compiler panic (recv-test-err-borrow).
The method dependencies are fields of the handle (host locals of the method bodies): `m_get` directly; `m_add`, whose
type names the owned type's borrow (made from the handle value, which holds the fields), through `m_late`, a map by
method name filled once the owned type exists."""

from ..core import values
from ..eco_mb import entry
from ..memory import destructor
from ..memory.destructor import floor_none, levels_dispatch, levels_impl
from ..target_mb import (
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

FILE = "recv-test-lib-llvm.atz"
METHODS = ["add", "get", "mk"]
KINDS = {"add": ("mut", "value"), "get": ("shared", "value"), "mk": ("shared", "borrow")}
# A dependency body is staged in the const function's host body: a host local is one stage up, a module binding two.
BODY_HOST = 1
BODY_MODULE = 2


def _cell(builder, pointer):
    """The cell of the block `ptr` (a `pv`, the representation: the void pointer every handle keeps), as an i32."""
    return pointer_at(
        builder,
        convert(
            builder,
            lower_times(builder, builder.use("ptr_cast"), BODY_HOST),
            pointer,
            lower_times(builder, builder.use("pi32"), BODY_HOST),
        ),
        builder.number(0),
    )


def _dependency(builder, name, parameters, parameter_types, result_type, *body_):
    """Host statement: the dependency `name` over the host-local types `param_types`/`ret`, bound as `name`."""
    library = builder.lower(builder.use("lib"))
    return builder.let(
        name,
        function_dependency(
            builder,
            builder.field(library, "h_func_dep"),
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
    for name in ["i32", "void", "ptr_cast", "pv", "pi32"]:
        out.append(builder.let(name, builder.lower(builder.use(name))))
    out.append(
        _dependency(
            builder,
            "m_new",
            [],
            [],
            "pv",
            builder.let("__p", target.malloc(builder, builder.number(4), BODY_MODULE)),
            builder.module_builder.set(
                _cell(builder, builder.use("__p")),
                builder.module_builder.as_(builder.number(1), lower_times(builder, builder.use("i32"), BODY_HOST)),
            ),
            builder.return_(builder.use("__p")),
        )
    )
    out.append(
        _dependency(builder, "m_free", ["self"], ["pv"], "void", target.free(builder, builder.use("self"), BODY_MODULE))
    )
    out.append(
        _dependency(builder, "m_get", ["self"], ["pv"], "i32", builder.return_(_cell(builder, builder.use("self"))))
    )
    out.append(builder.let("m_late", builder.map_new(string_type(builder), builder.module_builder.eval_value())))
    out.append(
        builder.let(
            "raw",
            builder.module_builder.as_(
                construct(
                    builder,
                    "ct",
                    entry("floor", floor_none(builder)),
                    entry("pv", builder.use("pv")),
                    entry("m_get", builder.use("m_get")),
                    entry("m_late", builder.use("m_late")),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    out.append(
        builder.let(
            "owned_r",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "h_owning")),
                builder.record(
                    entry("under", builder.use("raw")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.call(
                                builder.lower(builder.use("m_free")),
                                builder.module_builder.as_(builder.use("self"), builder.lower(builder.use("pv"))),
                            )
                        ),
                    ),
                    entry("new", builder.use("m_new")),
                ),
            ),
        )
    )
    out.append(builder.let("ref_t", builder.field(builder.use("owned_r"), "ref")))
    # the referenced cell's value through its own `get` (a `shared`-self method on the borrow)
    out.append(
        _dependency(
            builder,
            "m_add",
            ["self", "other"],
            ["pv", "ref_t"],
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
        builder.call_method(builder.use("m_late"), "put", builder.tuple(builder.string("add"), builder.use("m_add")))
    )
    out.append(
        builder.call_method(
            builder.use("m_late"),
            "put",
            builder.tuple(builder.string("new"), builder.field(builder.use("owned_r"), "new")),
        )
    )
    out.append(
        const_result(builder, ("new", builder.field(builder.use("owned_r"), "new")), ("ref", builder.use("ref_t")))
    )


def module(builder):
    target = TargetLlvm()
    out = []
    target.imports(builder, out, heap=True)
    out.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    out.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, out)
    out.append(builder.let("d", builder.define()))
    out.append(builder.option_type_let())
    for name in ["i32", "void", "ptr_cast", "ptr_to_int"]:
        out.append(builder.let(name, builder.field(builder.use("lib"), name)))
    out.append(builder.let("pv", builder.call(builder.field(builder.use("lib"), "ptr"), builder.use("void"))))
    out.append(builder.let("pi32", builder.call(builder.field(builder.use("lib"), "ptr"), builder.use("i32"))))
    fields = [
        entry("floor", builder.field(builder.use("destructor"), "floor_t")),
        entry("pv", eval_type(builder)),
        entry("m_get", builder.module_builder.eval_value()),
        entry("m_late", builder.map_type(string_type(builder), builder.module_builder.eval_value())),
    ]
    handle_type(
        builder,
        out,
        "ct",
        "ct_m",
        "recv cell",
        fields,
        {},
        METHODS,
        under="pv",
        kinds=KINDS,
        extra_dispatch=[levels_dispatch(builder)],
    )
    levels_impl(builder, out, "ct")

    def method_body(name):
        if name == "add":
            return builder.call(
                builder.lower(builder.call_method(builder.use("m_late"), "get", builder.string("add"))),
                builder.tuple(self_value(builder, "pv"), graft(builder, argument(builder, "argument"))),
            )
        if name == "get":
            return builder.call(builder.lower(builder.use("m_get")), self_value(builder, "pv"))
        if name == "mk":
            return builder.call(
                builder.lower(builder.call_method(builder.use("m_late"), "get", builder.string("new"))), builder.tuple()
            )
        raise AssertionError(name)

    handle_methods(builder, out, "ct", "ct_m", fields, METHODS, method_body)
    parts = []
    _setup(builder, parts, target)
    const_function(builder, out, "cell_b", "recv.cell", body(builder, *parts))
    out.append(builder.finish(builder.use("d")))
    out.append(builder.return_(builder.record(entry("cell", builder.field(builder.use("cell_b"), "func")))))
    return out
