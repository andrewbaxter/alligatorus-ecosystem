"""The llvm test apps' skeleton: what every llvm test app builds the same way (the target import, the platform layer,
the module, the function types, the exports of the setup level, a check that prints `fail N` and counts, the `main`
entry and the build), so a test module holds only its own types, functions and checks.

An app exits with its count of failed checks (`llvm_check`, `fails_check`), printing `fail N` per failed check. It is
a two-level module: `setup` binds the target, the module and the types, `top` the dependencies and the body (the
setup's statements continued: one level, the setup's bindings are the module's)."""

import itertools

from .. import target_mb
from ..root_mode import APP, platform_let, root_mode_finish


def func(builder, target, module_name, name, parameters, function_type, body, kind="func_fn"):
    """A function `name` of the module binding `module_name` (`func_fn`, or `export_fn` for an export) over the target
    binding `target`: its parameters' names, its type binding `function_type` and its staged body.
    """
    return builder.let(
        name,
        builder.call(
            builder.field(builder.use(target), kind),
            builder.record(
                builder.entry("mod", builder.use(module_name)),
                builder.entry("name", builder.string(name)),
                builder.entry("params", builder.tuple(*[builder.string(pn) for pn in parameters])),
                builder.entry("ty", builder.use(function_type)),
                builder.entry("body", builder.stage(body)),
            ),
        ),
    )


def main_func(builder, module_name, function_type, body):
    """The app's C entry point `main` of the module binding `module_name` (its platform's `main_fn` over the level's
    `platform` binding, root_mode.py `platform_let`): no parameters, its type binding `function_type` and its staged
    body.
    """
    return builder.let(
        "main",
        builder.call(
            builder.field(builder.use("platform"), "main_fn"),
            builder.record(
                builder.entry("mod", builder.use(module_name)),
                builder.entry("params", builder.tuple()),
                builder.entry("ty", builder.use(function_type)),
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


def fn_types(builder, setup, target, specs):
    """The function type bindings `specs` ((name, parameter type bindings, result type binding) triples)."""
    for name, parameters, result in specs:
        setup.append(
            builder.let(
                name,
                builder.call(
                    builder.field(builder.use(target), "fn"),
                    builder.record(
                        builder.entry("params", builder.tuple(*[builder.use(pn) for pn in parameters])),
                        builder.entry("ret", builder.use(result)),
                    ),
                ),
            )
        )


def frame_dep(builder, coroutine):
    """The frame of the coroutine binding `coroutine` as an allocation dependency `<coroutine>_frame`
    (`llvm.alloc_dep`)."""
    return builder.let(
        coroutine + "_frame",
        builder.call(
            builder.field(builder.use("llvm"), "alloc_dep"),
            builder.record(
                builder.entry("name", builder.string(coroutine + "_frame")),
                builder.entry("ty", builder.field(builder.use(coroutine), "frame_t")),
            ),
        ),
    )


def fails_check(builder):
    """A check adding one to `fails` when its condition fails."""
    return lambda cond: builder.if_only(
        builder.not_(cond),
        builder.module_builder.set(
            builder.use("fails"), builder.module_builder.operator_add(builder.use("fails"), builder.number(1))
        ),
    )


def llvm_setup(builder, setup):
    """The setup level's start: the llvm target and the app's platform layer (`platform`), the llvm module
    `llvm_module`, libc as `c` and `t_i32`."""
    setup.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
    setup.append(platform_let(builder))
    setup.append(builder.let("llvm_module", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
    setup.append(builder.let("c", builder.import_local("libc", "libc-hosted.atz")))
    setup.append(builder.let("t_i32", builder.field(builder.use("llvm"), "i32")))


def llvm_top(builder, top, setup):
    """The top level's start: the setup and the failure text; returns the `printf` expression."""
    top.extend(setup)
    return llvm_fail_text(builder, top)


def llvm_fail_text(builder, top):
    """The `fail N` text (`s_fail`) over the level's `llvm_module` binding; returns the `printf` expression over its
    `c`."""
    top.append(
        builder.let("s_fail", builder.call_method(builder.use("llvm_module"), "cstr", builder.string("fail %d\n")))
    )
    return builder.lower(builder.field(builder.use("c"), "printf"))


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
                            lowered("s_fail"), builder.module_builder.as_(builder.number(i), lowered("t_i32"))
                        ),
                    ),
                ),
                builder.module_builder.set(
                    builder.use("fails"),
                    builder.module_builder.operator_add(
                        builder.use("fails"), builder.module_builder.as_(builder.number(1), lowered("t_i32"))
                    ),
                ),
            ),
        )

    return check


def llvm_finish(builder, top, checks):
    """The `main` export running `checks` (statements over `fails`) and returning the count, then the app."""
    llvm_entry(builder, top, llvm_fails_body(builder, checks, lambda n: builder.lower(builder.use(n))))


def llvm_fails_body(builder, checks, lowered):
    """`main`'s body: `fails` (the failed check count) from 0, `checks`, the count returned."""
    return builder.sequence(
        builder.let("fails", builder.module_builder.as_(builder.number(0), lowered("t_i32"))),
        builder.sequence(*checks),
        builder.return_(builder.use("fails")),
    )


def llvm_entry(builder, top, body):
    """The app's entry point (its platform's `main_fn`) running `body`, then the app."""
    top.append(main_func(builder, "llvm_module", "main_fn_t", body))
    top.append(root_mode_finish(APP, builder, builder.use("platform"), builder.use("llvm_module")))


def coverage_app(builder, imports, instances):
    """A library coverage app (llvm, one level): the libraries `imports` (`(binding, file)`) imported, `instances`
    (`(binding, expression over the bindings so far)`: each generic library instantiated, with a plain element type
    and with one that drops) made, then `llvm.deps_check(())`: a dependency any of them made whose body did not
    compile fails the build, used or not. Its `main` returns 0. Bound for the instances: `llvm`, `platform`,
    `llvm_module`, `c` (libc), `t_i32`, `t_void`, `t_pointer_void` (ptr(void)), `vec` (vec-llvm.atz) and `owned_t`, the
    owned vec of `i32` (an element that drops)."""
    top = []
    llvm_setup(builder, top)
    top.append(builder.let("t_void", builder.field(builder.use("llvm"), "void")))
    top.append(
        builder.let("t_pointer_void", builder.call(builder.field(builder.use("llvm"), "ptr"), builder.use("t_void")))
    )
    top.append(builder.let("vec", builder.import_local("vec", "vec-llvm.atz")))
    top.append(
        builder.let(
            "owned_t",
            builder.field(builder.call(builder.field(builder.use("vec"), "type"), builder.use("t_i32")), "type"),
        )
    )
    for name, file in imports:
        top.append(builder.let(name, builder.import_local(name, file)))
    for name, value in instances:
        top.append(builder.let(name, value))
    top.append(builder.call(builder.field(builder.use("llvm"), "deps_check"), builder.tuple()))
    top.append(
        builder.let(
            "main_fn_t",
            builder.call(
                builder.field(builder.use("llvm"), "fn"),
                builder.record(builder.entry("params", builder.tuple()), builder.entry("ret", builder.use("t_i32"))),
            ),
        )
    )
    llvm_entry(
        builder,
        top,
        builder.sequence(
            builder.return_(builder.module_builder.as_(builder.number(0), builder.lower(builder.use("t_i32"))))
        ),
    )
    return top


def typed_func_dep(builder, target, name, parameters, parameter_types, result, body):
    """A function dependency `name` of the target `target` (an expression) over the parameter names `parameters`, the
    parameter type bindings `parameter_types` and the result type binding `result`, with the staged body `body`."""
    return builder.let(
        name,
        builder.call(
            builder.field(target, "func_dep"),
            builder.record(
                builder.entry("name", builder.string(name)),
                builder.entry("params", builder.tuple(*[builder.string(pn) for pn in parameters])),
                builder.entry(
                    "ty",
                    builder.call(
                        builder.field(target, "fn"),
                        builder.record(
                            builder.entry("params", builder.tuple(*[builder.use(t_) for t_ in parameter_types])),
                            builder.entry("ret", builder.use(result)),
                        ),
                    ),
                ),
                builder.entry("body", builder.stage(body)),
            ),
        ),
    )


def opt_ptr_value(builder, lowered, option):
    """In a test body: the value a container's `get` result `option` points at (`some` of a pointer handle: its
    `at(0)`), or -1 as `t_i32` for `none`."""
    return builder.match_of(
        option,
        "p",
        None,
        builder.entry("some", target_mb.pointer_at(builder, builder.use("p"), builder.number(0))),
        builder.entry("none", builder.module_builder.as_(builder.number(-1), lowered("t_i32"))),
    )


def lifetime_func_deps(builder, target, lifetimes, name, parameters, parameter_types, result, body):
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
    out = [builder.let(pt, leveled("input", i, t_)) for i, (pt, t_) in enumerate(zip(leveled_types, parameter_types))]
    out.append(builder.let(name + "_ret", leveled("output", len(parameter_types), result)))
    out.append(typed_func_dep(builder, target, name + "_dep", parameters, leveled_types, name + "_ret", body))
    out.append(
        builder.let(
            name,
            builder.call(
                builder.field(lifetimes, "call_of"),
                builder.record(
                    builder.entry("dep", builder.use(name + "_dep")),
                    builder.entry("params", builder.tuple(*[builder.use(t_) for t_ in leveled_types])),
                    builder.entry("ret", builder.use(name + "_ret")),
                ),
            ),
        )
    )
    return out


class AppTest:
    """An llvm test app, two-level: `setup` binds the target (`llvm`), its module (`llvm_module`), the types and the
    static blocks (`let`, `fn_type`, `block` export their names to `top`); `lower` lowers it into `top`, where the
    dependencies, the functions and the entry go, and yields the check (counting failed checks, printed as `fail N`)."""

    def __init__(self, builder):
        self.builder = builder
        self.lib = "llvm"
        self.mod = "llvm_module"
        self.setup = []
        self.top = []
        llvm_setup(builder, self.setup)
        self.fn_type("main_fn_t", [], "t_i32")

    def lib_v(self):
        return self.builder.use(self.lib)

    def let(self, name, value):
        """A setup binding `top` sees."""
        self.setup.append(self.builder.let(name, value))

    def prim(self, name):
        """The target's primitive type `name` as `t_<name>`."""
        self.let("t_" + name, self.builder.field(self.lib_v(), name))

    def ptr(self, name, to):
        """The pointer type `name` to the type binding `to`."""
        self.let(name, self.builder.call(self.builder.field(self.lib_v(), "ptr"), self.builder.use(to)))

    def fn_type(self, name, parameters, result):
        fn_types(self.builder, self.setup, self.lib, [(name, parameters, result)])

    def block(self, name, type_name):
        """A static block `name` of the type `type_name`."""
        builder = self.builder
        self.let(
            name,
            builder.call(
                builder.field(self.lib_v(), "alloc_dep"),
                builder.record(
                    builder.entry("name", builder.string(name)), builder.entry("ty", builder.use(type_name))
                ),
            ),
        )

    def sibling(self, name):
        """The llvm library `name` (`<name>-llvm.atz`), imported in `top`."""
        self.top.append(self.builder.let(name, self.builder.import_local(name, name + "-llvm.atz")))

    def lower(self):
        """Lowers the setup into `top`; the check."""
        printf = llvm_top(self.builder, self.top, self.setup)
        return llvm_check(self.builder, printf, self.lo)

    def lo(self, name):
        return self.builder.lower(self.builder.use(name))

    def func(self, name, parameters, function_type, body):
        self.top.append(func(self.builder, self.lib, self.mod, name, parameters, function_type, body))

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
        return counted_loop(self.builder, self.loop(), self.lo("t_i32"), label, limit, body)
