"""The llvm test apps' skeleton: what every llvm test app builds the same way (the target import, the platform layer,
the module, the function types, the exports of the setup level, a check that prints `fail N` and counts, the `main`
entry and the build), so a test module holds only its own types, functions and checks.

An app exits with its count of failed checks (`llvm_check`, `fails_check`), printing `fail N` per failed check. It is
a two-level module: `setup` binds the target, the module and the types, `top` the dependencies and the body (the
setup's statements continued: one level, the setup's bindings are the module's)."""

import itertools

from .. import target_builder
from ..root_mode import APP, platform_let, root_mode_finish


def module_function(builder, target, module_name, name, parameters, function_type, body, kind="internal_function"):
    """A function `name` of the module binding `module_name` (`internal_function`, or `export_function` for an export)
    over the target binding `target`: its parameters' names, its type binding `function_type` and its staged body.
    """
    return builder.let(
        name,
        builder.call(
            builder.field(builder.use(target), kind),
            builder.record(
                builder.entry("module", builder.use(module_name)),
                builder.entry("name", builder.string(name)),
                builder.entry(
                    "parameters", builder.tuple(*[builder.string(parameter_name) for parameter_name in parameters])
                ),
                builder.entry("type", builder.use(function_type)),
                builder.entry("body", builder.stage(body)),
            ),
        ),
    )


def main_function(builder, module_name, function_type, body):
    """The app's C entry point `main` of the module binding `module_name` (its platform's `main_function` over the
    level's `platform` binding, root_mode.py `platform_let`): no parameters, its type binding `function_type` and its
    staged body.
    """
    return builder.let(
        "main",
        builder.call(
            builder.field(builder.use("platform"), "main_function"),
            builder.record(
                builder.entry("module", builder.use(module_name)),
                builder.entry("parameters", builder.tuple()),
                builder.entry("type", builder.use(function_type)),
                builder.entry("body", builder.stage(body)),
            ),
        ),
    )


def counted_loop(builder, loop_expr, integer_type, label, limit, body):
    """`i` from 0 up to `limit` over the target's loop value `loop_expr` (lowered), `body` each round."""
    return builder.sequence(
        builder.let("i", builder.module_builder.as_(builder.number(0), integer_type)),
        builder.module_builder.labeled(
            label,
            builder.foreach(
                loop_expr,
                "_",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("i"), builder.number(limit)),
                        builder.module_builder.return_label(label),
                    ),
                    body,
                    builder.module_builder.set(
                        builder.use("i"), builder.module_builder.operator_add(builder.use("i"), builder.number(1))
                    ),
                ),
            ),
        ),
    )


def function_types(builder, setup, target, specs):
    """The function type bindings `specs` ((name, parameter type bindings, result type binding) triples)."""
    for name, parameters, result in specs:
        setup.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use(target), "function"),
                    builder.record(
                        builder.entry(
                            "parameters", builder.tuple(*[builder.use(parameter_name) for parameter_name in parameters])
                        ),
                        builder.entry("return_type", builder.use(result)),
                    ),
                ),
            )
        )


def frame_dependency(builder, coroutine):
    """The frame of the coroutine binding `coroutine` as an allocation dependency `<coroutine>_frame`
    (`llvm.allocation_dependency`)."""
    return builder.let(
        coroutine + "_frame",
        builder.call(
            builder.field(builder.use("llvm"), "allocation_dependency"),
            builder.record(
                builder.entry("name", builder.string(coroutine + "_frame")),
                builder.entry("type", builder.field(builder.use(coroutine), "frame_type")),
            ),
        ),
    )


def fails_check(builder):
    """A check adding one to `fails` when its condition fails."""
    return lambda condition: builder.if_only(
        builder.not_(condition),
        builder.module_builder.set(
            builder.use("fails"), builder.module_builder.operator_add(builder.use("fails"), builder.number(1))
        ),
    )


def llvm_setup(builder, setup):
    """The setup level's start: the llvm target and the app's platform layer (`platform`), the llvm module
    `llvm_module`, `libc` and `type_i32`."""
    setup.append(builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")))
    setup.append(platform_let(builder))
    setup.append(builder.let("llvm_module", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    setup.append(builder.let("libc", builder.import_local("libc", "libc_hosted.atz")))
    setup.append(builder.let("type_i32", builder.field(builder.use("llvm"), "i32")))


def llvm_top_start(builder, top, setup):
    """The top level's start: the setup and the failure text; returns the `printf` expression."""
    top.extend(setup)
    return llvm_fail_text(builder, top)


def llvm_fail_text(builder, top):
    """The `fail N` text (`fail_text`) over the level's `llvm_module` binding; returns the `printf` expression over its
    `libc`."""
    top.append(
        builder.let(
            "fail_text", builder.call_method(builder.use("llvm_module"), "c_string", builder.string("fail %d\n"))
        )
    )
    return builder.lower(builder.field(builder.use("libc"), "printf"))


def llvm_check(builder, printf, lowered):
    """A check (its index N in the app from 0) printing `fail N` and adding one to `fails` when its condition
    fails."""
    index = itertools.count()

    def check(condition):
        i = next(index)
        return builder.if_only(
            builder.not_(condition),
            builder.sequence(
                builder.let(
                    f"__fail_{i}",
                    builder.call(
                        printf,
                        builder.tuple(
                            lowered("fail_text"), builder.module_builder.as_(builder.number(i), lowered("type_i32"))
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("fails"),
                    builder.module_builder.operator_add(
                        builder.use("fails"), builder.module_builder.as_(builder.number(1), lowered("type_i32"))
                    ),
                ),
            ),
        )

    return check


def llvm_finish(builder, top, checks):
    """The `main` export running `checks` (statements over `fails`) and returning the count, then the app."""
    llvm_entry(builder, top, llvm_fails_body(builder, checks, lambda name: builder.lower(builder.use(name))))


def llvm_fails_body(builder, checks, lowered):
    """`main`'s body: `fails` (the failed check count) from 0, `checks`, the count returned."""
    return builder.sequence(
        builder.let("fails", builder.module_builder.as_(builder.number(0), lowered("type_i32"))),
        builder.sequence(*checks),
        builder.return_(builder.use("fails")),
    )


def llvm_entry(builder, top, body):
    """The app's entry point (its platform's `main_function`) running `body`, then the app."""
    top.append(main_function(builder, "llvm_module", "main_function_type", body))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))


def coverage_app(builder, imports, instances):
    """A library coverage app (llvm, one level): the libraries `imports` (`(binding, file)`) imported, `instances`
    (`(binding, expression over the bindings so far)`: each generic library instantiated, with a plain element type
    and with one that drops) made, then `llvm.dependencies_check(())`: a dependency any of them made whose body did not
    compile fails the build, used or not. Its `main` returns 0. Bound for the instances: `llvm`, `platform`,
    `llvm_module`, `libc`, `type_i32`, `type_void`, `type_pointer_void` (ptr(void)), `vec` (vec_llvm.atz) and
    `owned_vector_type`, the owned vec of `i32` (an element that drops)."""
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("type_void", builder.field(builder.use("llvm"), "void")))
    top.append(
        builder.let(
            "type_pointer_void", builder.call(builder.field(builder.use("llvm"), "pointer"), builder.use("type_void"))
        )
    )
    top.append(builder.let("vec", builder.import_local("vec", "vec_llvm.atz")))
    top.append(
        builder.let(
            "owned_vector_type",
            builder.field(builder.call(builder.field(builder.use("vec"), "type"), builder.use("type_i32")), "type"),
        )
    )
    for name, file in imports:
        top.append(builder.let(name, builder.import_local(name, file)))
    for name, value in instances:
        top.append(builder.let(name, value))
    top.append(builder.call(builder.field(builder.use("llvm"), "dependencies_check"), builder.tuple()))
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
    llvm_entry(
        builder,
        top,
        builder.sequence(
            builder.return_(builder.module_builder.as_(builder.number(0), builder.lower(builder.use("type_i32"))))
        ),
    )
    return top


def typed_function_dependency(builder, target, name, parameters, parameter_types, result, body):
    """A function dependency `name` of the target `target` (an expression) over the parameter names `parameters`, the
    parameter type bindings `parameter_types` and the result type binding `result`, with the staged body `body`."""
    return builder.let(
        name,
        builder.call(
            builder.field(target, "function_dependency"),
            builder.record(
                builder.entry("name", builder.string(name)),
                builder.entry(
                    "parameters", builder.tuple(*[builder.string(parameter_name) for parameter_name in parameters])
                ),
                builder.entry(
                    "type",
                    builder.call(
                        builder.field(target, "function"),
                        builder.record(
                            builder.entry(
                                "parameters", builder.tuple(*[builder.use(type_name) for type_name in parameter_types])
                            ),
                            builder.entry("return_type", builder.use(result)),
                        ),
                    ),
                ),
                builder.entry("body", builder.stage(body)),
            ),
        ),
    )


def option_pointer_value(builder, lowered, option):
    """In a test body: the value a container's `get` result `option` points at (`some` of a pointer handle: its
    `at(0)`), or -1 as `type_i32` for `none`."""
    return builder.match_of(
        option,
        "p",
        None,
        builder.entry("some", target_builder.pointer_at(builder, builder.use("p"), builder.number(0))),
        builder.entry("none", builder.module_builder.as_(builder.number(-1), lowered("type_i32"))),
    )


def lifetime_function_dependencies(builder, target, lifetimes, name, parameters, parameter_types, result, body):
    """Statements declaring the lifetime function `name` (lifetimes.atz, imported as the expression `lifetimes`)
    over the target `target` (an expression): each parameter type binding in `parameter_types` becomes an input at its
    own level (`<name>_p<i>`), the result type binding `result` the output at the level after them (`<name>_ret`), the
    function dependency `<name>_dep` is declared over them with the staged body `body`, and `name` is its callable
    (`lifetimes.call_of`): a call's result keeps the borrowed arguments borrowed while it is held, and the body can
    only reach the result from a borrowed parameter."""

    def leveled(kind, level, type_name):
        return builder.call(
            builder.field(lifetimes, kind),
            builder.record(
                builder.entry("level", builder.number(level)), builder.entry("type", builder.use(type_name))
            ),
        )

    leveled_types = ["%s_p%d" % (name, i) for i in range(len(parameter_types))]
    out = [
        builder.let(leveled_type, leveled("input", i, type_name))
        for i, (leveled_type, type_name) in enumerate(zip(leveled_types, parameter_types))
    ]
    out.append(builder.let(name + "_ret", leveled("output", len(parameter_types), result)))
    out.append(
        typed_function_dependency(builder, target, name + "_dep", parameters, leveled_types, name + "_ret", body)
    )
    out.append(
        builder.let(
            name,
            builder.call(
                builder.field(lifetimes, "call_of"),
                builder.record(
                    builder.entry("dependency", builder.use(name + "_dep")),
                    builder.entry(
                        "parameters", builder.tuple(*[builder.use(type_name) for type_name in leveled_types])
                    ),
                    builder.entry("return_type", builder.use(name + "_ret")),
                ),
            ),
        )
    )
    return out


class AppTest:
    """An llvm test app, two-level: `setup` binds the target (`llvm`), its module (`llvm_module`), the types and the
    static blocks (`let`, `function_type`, `block` export their names to `top`); `top_start` continues it in `top`,
    where the dependencies, the functions and the entry go, and yields the check (counting failed checks, printed as
    `fail N`)."""

    def __init__(self, builder):
        self.builder = builder
        self.target = "llvm"
        self.module_name = "llvm_module"
        self.setup = []
        self.top = []
        llvm_setup(builder, self.setup)
        self.function_type("main_function_type", [], "type_i32")

    def target_use(self):
        return self.builder.use(self.target)

    def let(self, name, value):
        """A setup binding `top` sees."""
        self.setup.append(self.builder.let(name, value))

    def primitive(self, name):
        """The target's primitive type `name` as `t_<name>`."""
        self.let("type_" + name, self.builder.field(self.target_use(), name))

    def pointer_type(self, name, to):
        """The pointer type `name` to the type binding `to`."""
        self.let(name, self.builder.call(self.builder.field(self.target_use(), "pointer"), self.builder.use(to)))

    def function_type(self, name, parameters, result):
        function_types(self.builder, self.setup, self.target, [(name, parameters, result)])

    def block(self, name, type_name):
        """A static block `name` of the type `type_name`."""
        builder = self.builder
        self.let(
            name,
            builder.call(
                builder.field(self.target_use(), "allocation_dependency"),
                builder.record(
                    builder.entry("name", builder.string(name)), builder.entry("type", builder.use(type_name))
                ),
            ),
        )

    def sibling(self, name):
        """The llvm library `name` (`<name>_llvm.atz`), imported in `top`."""
        self.top.append(self.builder.let(name, self.builder.import_local(name, name + "_llvm.atz")))

    def top_start(self):
        """Continues the setup in `top`; the check."""
        printf = llvm_top_start(self.builder, self.top, self.setup)
        return llvm_check(self.builder, printf, self.lower_use)

    def lower_use(self, name):
        return self.builder.lower(self.builder.use(name))

    def function(self, name, parameters, function_type, body):
        self.top.append(
            module_function(self.builder, self.target, self.module_name, name, parameters, function_type, body)
        )

    def entry(self, body):
        """The entry running `body`; the module's statements."""
        llvm_entry(self.builder, self.top, body)
        return self.top

    def finish(self, checks):
        """The entry running `checks`; the module's statements."""
        llvm_finish(self.builder, self.top, checks)
        return self.top

    def exit(self, status):
        """The entry exiting with `status` (an i32 expression); the module's statements."""
        return self.entry(self.builder.sequence(self.builder.return_(status)))

    def loop(self):
        """The target's infinite loop value, lowered."""
        return self.builder.lower(self.builder.field(self.builder.use("llvm"), "loop"))

    def counted_loop(self, label, limit, body):
        return counted_loop(self.builder, self.loop(), self.lower_use("type_i32"), label, limit, body)


def bytes_same(builder, lowered, value, data):
    """Whether the byte vec expression `value` holds `data` (bytes or text); `lowered(name)` a module binding."""
    data = data.encode() if isinstance(data, str) else data
    condition = builder.equal(builder.field(value, "len"), builder.number(len(data)))
    for i, byte in enumerate(data):
        condition = builder.if_else(
            condition,
            builder.equal(builder.call(builder.field(value, "at"), builder.number(i)), builder.number(byte)),
            builder.module_builder.as_(builder.boolean(False), lowered("type_i1")),
        )
    return condition
