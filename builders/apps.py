"""The test apps' skeletons: what every WASI and every llvm test app builds the same way (the target imports, the
module, the function types, the exports of the setup level, the process exit, a check that counts or prints, the
`_start`/`main` export and the build), so a test module holds only its own types, functions and checks.

A WASI app exits with its count of failed checks (`fails_check`); an llvm app does too, printing `fail N` per failed
check (`llvm_check`) and exits 0. Both are two-level modules: `setup` (lowered into `k`) binds the target, the module
and the types, `top` the dependencies and the body."""

import itertools

from . import target_mb as tm
from .root_mode import APP, platform_let, root_mode_finish
from .wasm.wat_types import bind_types

WASM = "wasm"
LLVM = "llvm"


def func(e, lib, mod, name, params, fn_t, body_, kind="func_fn"):
    """A function `name` of the module binding `mod` (`func_fn`, or `export_fn` for an export) over the target
    binding `lib`: its parameters' names, its type binding `fn_t` and its staged body.
    """
    return e.let(
        name,
        e.call(
            e.fld(e.v(lib), kind),
            e.rec(
                e.p("mod", e.v(mod)),
                e.p("name", e.s(name)),
                e.p("params", e.tup(*[e.s(pn) for pn in params])),
                e.p("ty", e.v(fn_t)),
                e.p("body", e.stage(body_)),
            ),
        ),
    )


def main_func(e, mod, fn_t, body_):
    """The app's C entry point `main` of the module binding `mod` (its platform's `main_fn` over the level's
    `platform` binding, root_mode.py `platform_let`): no parameters, its type binding `fn_t` and its staged body."""
    return e.let(
        "main",
        e.call(
            e.fld(e.v("platform"), "main_fn"),
            e.rec(
                e.p("mod", e.v(mod)),
                e.p("params", e.tup()),
                e.p("ty", e.v(fn_t)),
                e.p("body", e.stage(body_)),
            ),
        ),
    )


def counted_loop(e, loop_expr, int_t, label, limit, body):
    """`i` from 0 up to `limit` over the target's loop value `loop_expr` (lowered), `body` each round."""
    return e.seq(
        e.let("i", e.mb.as_(e.n(0), int_t)),
        e.mb.labeled(
            label,
            e.foreach(
                loop_expr,
                "_",
                e.seq(
                    e.if_only(e.eq(e.v("i"), e.n(limit)), e.mb.return_label(label)),
                    body,
                    e.mb.set(e.v("i"), e.mb.operator_add(e.v("i"), e.n(1))),
                ),
            ),
        ),
    )


def fn_types(e, setup, lib, specs):
    """The function type bindings `specs` ((name, parameter type bindings, result type binding) triples)."""
    for name, params, ret in specs:
        setup.append(
            e.let(
                name,
                e.call(
                    e.fld(e.v(lib), "fn"),
                    e.rec(
                        e.p("params", e.tup(*[e.v(pn) for pn in params])),
                        e.p("ret", e.v(ret)),
                    ),
                ),
            )
        )


def wasi_setup(e, setup):
    """The setup level's start: the wasm and wasi modules, the module `m`, the wasm types and `proc_exit_fn_t`."""
    setup.append(e.let("wasm", e.import_local("wasm", "wat-2.0.atz")))
    setup.append(e.let("wasi", e.import_local("wasi", "wasi-0.1.atz")))
    setup.append(e.let("m", e.call(e.fld(e.v("wasm"), "new"), e.tup())))
    bind_types(e, setup)
    setup.append(e.let("proc_exit_fn_t", e.fld(e.v("wasi"), "proc_exit_t")))


def lowered(e, top, setup):
    """The `setup` statements continued by `top` (one level: the setup's bindings are the module's)."""
    top.extend(setup)


def wasi_top(e, top, setup):
    """The top level's start: the setup (its wasm and wasi modules) and the `proc_exit` import."""
    lowered(e, top, setup)
    wasi_proc_exit(e, top)


def wasi_proc_exit(e, top):
    """The `proc_exit` import over the level's `wasm`, `wasi` and `proc_exit_fn_t` bindings."""
    top.append(
        e.let(
            "proc_exit",
            e.call(
                e.fld(e.v("wasm"), "import_fn"),
                e.rec(
                    e.p("module", e.fld(e.v("wasi"), "module")),
                    e.p("name", e.s("proc_exit")),
                    e.p("ty", e.v("proc_exit_fn_t")),
                ),
            ),
        )
    )


def frame_dep(e, co):
    """The frame of the coroutine binding `co` as an allocation dependency `<co>_frame` (`llvm.alloc_dep`)."""
    return e.let(
        co + "_frame",
        e.call(
            e.fld(e.v("llvm"), "alloc_dep"),
            e.rec(e.p("name", e.s(co + "_frame")), e.p("ty", e.fld(e.v(co), "frame_t"))),
        ),
    )


def block_marker(e, lo, b):
    """The first i32 of the owned block `b` (memory tests' counted resource: an owned `ptr(void)` from libc `c`'s
    malloc, the module binding `destructor` the sys surface, `ptr_cast` and `t_pi32` bound), read through its raw
    pointer; `lo(name)` lowers a module binding."""
    return tm.ptr_at(
        e,
        tm.conv(e, lo("ptr_cast"), tm.sys_raw(e, b, e.lower(e.fld(e.v("destructor"), "raw_key"))), lo("t_pi32")),
        e.n(0),
    )


def marked_block(e, lo, name, mark):
    """Statements: an owned block (the owned type binding `blk_own`) bound as `name`, its first i32 set to `mark`."""
    return [
        e.let(name, e.mb.as_(e.call(e.lower(e.fld(e.v("c"), "malloc")), e.n(16)), lo("blk_own"))),
        e.mb.set(block_marker(e, lo, e.v(name)), mark),
    ]


def fails_check(e):
    """A check adding one to `fails` when its condition fails."""
    return lambda cond: e.if_only(e.not_(cond), e.mb.set(e.v("fails"), e.mb.operator_add(e.v("fails"), e.n(1))))


def wasi_finish(e, top, lo, checks):
    """The `_start` export running `checks` (statements over `fails`) and exiting with the count, then the build."""
    body = e.seq(
        e.let("fails", e.mb.as_(e.n(0), lo("t_i32"))),
        e.seq(*checks),
        e.call(lo("proc_exit"), e.call(e.fld(e.v("fails"), "wrap"), lo("t_u32"))),
    )
    wasi_entry(e, top, body)


def wasi_entry(e, top, body):
    """The `_start` export running `body`, then the build."""
    top.append(func(e, "wasm", "m", "_start", [], "start_fn_t", body, "export_fn"))
    top.append(e.ret(e.call(e.fld(e.v("wasm"), "build"), tm.module_must(e, e.call_m0(e.v("m"), "render")))))


def llvm_setup(e, setup):
    """The setup level's start: the llvm target and the app's platform layer (`platform`), the llvm module `ll`, libc
    as `c` and `t_i32`."""
    setup.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
    setup.append(platform_let(e))
    setup.append(e.let("ll", e.call(e.fld(e.v("llvm"), "new"), e.tup())))
    setup.append(e.let("c", e.import_local("libc", "libc-hosted.atz")))
    setup.append(e.let("t_i32", e.fld(e.v("llvm"), "i32")))


def llvm_top(e, top, setup):
    """The top level's start: the setup and the failure text; returns the `printf` expression."""
    lowered(e, top, setup)
    return llvm_fail_text(e, top)


def llvm_fail_text(e, top):
    """The `fail N` text (`s_fail`) over the level's `ll` binding; returns the `printf` expression over its `c`."""
    top.append(e.let("s_fail", e.call_m(e.v("ll"), "cstr", e.s("fail %d\n"))))
    return e.lower(e.fld(e.v("c"), "printf"))


def llvm_check(e, printf, lo):
    """A check (its index N in the app from 0) printing `fail N` and adding one to `fails` when its condition
    fails."""
    index = itertools.count()

    def check(cond):
        i = next(index)
        return e.if_only(
            e.not_(cond),
            e.seq(
                e.let(f"__fail_{i}", e.call(printf, e.tup(lo("s_fail"), e.mb.as_(e.n(i), lo("t_i32"))))),
                e.mb.set(e.v("fails"), e.mb.operator_add(e.v("fails"), e.mb.as_(e.n(1), lo("t_i32")))),
            ),
        )

    return check


def llvm_finish(e, top, checks):
    """The `main` export running `checks` (statements over `fails`) and returning the count, then the app."""
    llvm_entry(e, top, llvm_fails_body(e, checks, lambda n: e.lower(e.v(n))))


def llvm_fails_body(e, checks, lo):
    """`main`'s body: `fails` (the failed check count) from 0, `checks`, the count returned."""
    return e.seq(e.let("fails", e.mb.as_(e.n(0), lo("t_i32"))), e.seq(*checks), e.ret(e.v("fails")))


def llvm_entry(e, top, body):
    """The app's entry point (its platform's `main_fn`) running `body`, then the app."""
    top.append(main_func(e, "ll", "main_fn_t", body))
    top.append(root_mode_finish(APP, e, e.v("platform"), e.v("ll")))


def coverage_app(e, imports, instances):
    """A library coverage app (llvm, one level): the libraries `imports` (`(binding, file)`) imported, `instances`
    (`(binding, expression over the bindings so far)`: each generic library instantiated, with a plain element type
    and with one that drops) made, then `llvm.deps_check(())`: a dependency any of them made whose body did not
    compile fails the build, used or not. Its `main` returns 0. Bound for the instances: `llvm`, `platform`, `ll`,
    `c` (libc), `t_i32`, `t_void`, `t_pv` (ptr(void)), `vec` (vec-llvm.atz) and `owned_t`, the owned vec of `i32` (an
    element that drops)."""
    top = []
    llvm_setup(e, top)
    top.append(e.let("t_void", e.fld(e.v("llvm"), "void")))
    top.append(e.let("t_pv", e.call(e.fld(e.v("llvm"), "ptr"), e.v("t_void"))))
    top.append(e.let("vec", e.import_local("vec", "vec-llvm.atz")))
    top.append(e.let("owned_t", e.fld(e.call(e.fld(e.v("vec"), "type"), e.v("t_i32")), "type")))
    for name, file in imports:
        top.append(e.let(name, e.import_local(name, file)))
    for name, value in instances:
        top.append(e.let(name, value))
    top.append(e.call(e.fld(e.v("llvm"), "deps_check"), e.tup()))
    top.append(
        e.let("main_fn_t", e.call(e.fld(e.v("llvm"), "fn"), e.rec(e.p("params", e.tup()), e.p("ret", e.v("t_i32")))))
    )
    llvm_entry(e, top, e.seq(e.ret(e.mb.as_(e.n(0), e.lower(e.v("t_i32"))))))
    return top


def typed_func_dep(e, lib, name, params, param_types, ret, body_):
    """A function dependency `name` of the target `lib` (an expression) over the parameter names `params`, the
    parameter type bindings `param_types` and the result type binding `ret`, with the staged body `body_`."""
    return e.let(
        name,
        e.call(
            e.fld(lib, "func_dep"),
            e.rec(
                e.p("name", e.s(name)),
                e.p("params", e.tup(*[e.s(pn) for pn in params])),
                e.p(
                    "ty",
                    e.call(
                        e.fld(lib, "fn"),
                        e.rec(e.p("params", e.tup(*[e.v(t_) for t_ in param_types])), e.p("ret", e.v(ret))),
                    ),
                ),
                e.p("body", e.stage(body_)),
            ),
        ),
    )


def opt_ptr_value(e, lo, opt):
    """In a test body: the value a container's `get` result `opt` points at (`some` of a pointer handle: its
    `at(0)`), or -1 as `t_i32` for `none`."""
    return e.match_of(
        opt,
        "p",
        None,
        e.p("some", tm.ptr_at(e, e.v("p"), e.n(0))),
        e.p("none", e.mb.as_(e.n(-1), lo("t_i32"))),
    )


def lifetime_func_deps(e, lib, lifetimes, name, params, param_types, ret, body_):
    """Statements declaring the lifetime function `name` (lifetimes.atz, imported as the expression `lifetimes`)
    over the target `lib` (an expression): each parameter type binding in `param_types` becomes an input at its own
    level (`<name>_p<i>`), the result type binding `ret` the output at the level after them (`<name>_ret`), the
    function dependency `<name>_dep` is declared over them with the staged body `body_`, and `name` is its callable
    (`lifetimes.call_of`): a call's result keeps the borrowed arguments borrowed while it is held, and the body can
    only reach the result from a borrowed parameter."""

    def leveled(kind, level, type_name):
        return e.call(e.fld(lifetimes, kind), e.rec(e.p("level", e.n(level)), e.p("type", e.v(type_name))))

    pts = ["%s_p%d" % (name, i) for i in range(len(param_types))]
    out = [e.let(pt, leveled("input", i, t_)) for i, (pt, t_) in enumerate(zip(pts, param_types))]
    out.append(e.let(name + "_ret", leveled("output", len(param_types), ret)))
    out.append(typed_func_dep(e, lib, name + "_dep", params, pts, name + "_ret", body_))
    out.append(
        e.let(
            name,
            e.call(
                e.fld(lifetimes, "call_of"),
                e.rec(
                    e.p("dep", e.v(name + "_dep")),
                    e.p("params", e.tup(*[e.v(t_) for t_ in pts])),
                    e.p("ret", e.v(name + "_ret")),
                ),
            ),
        )
    )
    return out


class AppTest:
    """A test app of one kind (`WASM`: a WASI app, `LLVM`: an llvm app), two-level: `setup` binds the target (`lib`:
    `wasm` or `llvm`), its module (`mod`: `m` or `ll`), the types and the static blocks (`let`, `fn_type`, `block`
    export their names to `top`); `lower` lowers it into `top` as `k`, where the dependencies, the functions and the
    entry go, and yields the check (counting failed checks, printed as `fail N` on llvm)."""

    def __init__(self, e, kind):
        self.e = e
        self.kind = kind
        self.lib = "wasm" if kind == WASM else "llvm"
        self.mod = "m" if kind == WASM else "ll"
        self.setup = []
        self.top = []
        if kind == WASM:
            wasi_setup(e, self.setup)
            self.fn_type("start_fn_t", [], "t_void")
        else:
            llvm_setup(e, self.setup)
            self.fn_type("main_fn_t", [], "t_i32")

    def lib_v(self):
        return self.e.v(self.lib)

    def let(self, name, value):
        """A setup binding `top` sees."""
        self.setup.append(self.e.let(name, value))

    def prim(self, name):
        """The target's primitive type `name` as `t_<name>` (wasm's setup binds them all already)."""
        if self.kind == LLVM:
            self.let("t_" + name, self.e.fld(self.lib_v(), name))

    def ptr(self, name, to):
        """The pointer type `name` to the type binding `to`."""
        self.let(name, self.e.call(self.e.fld(self.lib_v(), "ptr"), self.e.v(to)))

    def fn_type(self, name, params, ret):
        fn_types(self.e, self.setup, self.lib, [(name, params, ret)])

    def block(self, name, ty_name, size):
        """A static block `name` of the type `ty_name` (`size` bytes: wasm sizes its blocks, llvm types them)."""
        e = self.e
        sized = e.p("size", e.n(size)) if self.kind == WASM else e.p("ty", e.v(ty_name))
        self.let(
            name,
            e.call(e.fld(self.lib_v(), "alloc_dep"), e.rec(e.p("name", e.s(name)), sized)),
        )

    def sibling(self, name):
        """The library `name` of the app's kind (`<name>-<kind>.atz`), imported in `top`."""
        self.top.append(self.e.let(name, self.e.import_local(name, name + "-" + self.kind + ".atz")))

    def lower(self):
        """Lowers the setup into `top`; the check."""
        if self.kind == WASM:
            wasi_top(self.e, self.top, self.setup)
            return fails_check(self.e)
        puts = llvm_top(self.e, self.top, self.setup)
        return llvm_check(self.e, puts, self.lo)

    def lo(self, name):
        return self.e.lower(self.e.v(name))

    def func(self, name, params, fn_t, body_):
        self.top.append(func(self.e, self.lib, self.mod, name, params, fn_t, body_))

    def entry(self, body):
        """The entry running `body`; the module's statements."""
        (wasi_entry if self.kind == WASM else llvm_entry)(self.e, self.top, body)
        return self.top

    def finish(self, checks):
        """The entry running `checks`; the module's statements."""
        if self.kind == WASM:
            wasi_finish(self.e, self.top, self.lo, checks)
        else:
            llvm_finish(self.e, self.top, checks)
        return self.top

    def exit(self, status):
        """The entry exiting with `status` (an i32 expression); the module's statements."""
        e = self.e
        if self.kind == WASM:
            return self.entry(
                e.call(
                    self.lo("proc_exit"),
                    e.call(e.fld(status, "wrap"), self.lo("t_u32")),
                )
            )
        return self.entry(e.seq(e.ret(status)))

    def loop(self):
        """The target's infinite loop value, lowered."""
        e = self.e
        if self.kind == WASM:
            return e.lower(e.call(e.fld(e.v("wasm"), "loop_fn"), e.rec()))
        return e.lower(e.fld(e.v("llvm"), "loop"))

    def counted_loop(self, label, limit, body):
        return counted_loop(self.e, self.loop(), self.lo("t_i32"), label, limit, body)
