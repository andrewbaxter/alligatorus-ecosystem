"""The platform layer of a C runtime's command (platform-linux.atz, platform-wasi.atz): an app imports its platform's
layer beside the llvm target, and the layer owns what the platform decides about the program, the rest being the
target's (the architecture's):

- `main_fn({mod, params, ty, body})`: the C entry point, the target's `export_fn` under the symbol the platform's C
  runtime calls (`entry`).
- `build(render)`: the rendered IR, under the platform's target triple and its data layout (`target triple`,
  `target datalayout`: the lines the render leaves to the platform), as `app.ll`, through each of `passes` in order (a
  `(command, args, output)`: the command run with `args`, then its input file, `-o`, its output file, which is the next
  step's input), then compiled and linked by the platform's compiler driver `cc` (its arguments `cc_args`, the last
  file, `-o app`, then `-l` each library the render names, then `-l` each of `runtime_libs`, the libraries of the
  platform's C runtime that hold part of the C library's core, libc-core.atz) into the app `executor` runs (none: the
  app runs itself). Each step runs in a directory of its own holding only its input file.

A layer adds its own definitions: `defs` (module-level statements, after the `llvm` import) and `main_defs`
(statements of `main_fn`'s body, before the entry point's export, `mod` its argument's)."""

from .. import target_mb as tm
from ..eco_mb import p
from ..llvm.llvm_ir import render_t
from ..target_mb import a, int_t, str_, ty


def ir_of(e, triple, data_layout, ir):
    """The IR text `ir` (a render's) as a module of the target triple `triple`, whose data layout is `data_layout`."""
    return e.cat(e.s('target datalayout = "' + data_layout + '"\ntarget triple = "' + triple + '"\n'), ir)


def module(e, triple, data_layout, entry, passes, cc, cc_args, runtime_libs, executor, defs, main_defs):
    """`executor` is the app's executor, an `option(str)` expression; the others are constants."""
    x = [
        e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")),
        e.let("d", e.define()),
        e.option_type_let(),
        *defs,
    ]
    fn_fields = [
        p("mod", e.fld(e.v("llvm"), "mod_t")),
        p("params", e.list_type(str_(e))),
        p("ty", ty(e)),
        p("body", e.mb.types_expr()),
    ]
    tm.fn_def(e, x, "platform", "main_fn", e.rec(*fn_fields), e.mb.eval_value())
    tm.fn_module_throws(e, "main_fn")
    tm.fn_impl(
        e,
        x,
        "main_fn",
        tm.body(
            e,
            *main_defs,
            e.ret(
                e.call(
                    e.lower(e.fld(e.v("llvm"), "export_fn")),
                    e.rec(p("mod", a(e, "mod")), p("name", e.s(entry)), *[p(k, a(e, k)) for k, _ in fn_fields[1:]]),
                )
            ),
        ),
    )
    x.append(e.let("build_b", e.def_func(e.v("d"), "build")))
    stmts = [e.let("in_0", e.call(e.mb.eval_str_utf8(), ir_of(e, triple, data_layout, a(e, "ir"))))]
    steps = [*passes, (cc, cc_args, "app")]
    inputs = ["app.ll"]
    for i, (command, args, output) in enumerate(steps):
        input_name = inputs[-1]
        arg_list = "args_" + str(i)
        stmts.append(e.let(arg_list, e.str_list(*[e.s(arg) for arg in [*args, input_name, "-o", output]])))
        if i == len(steps) - 1:
            stmts.append(e.foreach(a(e, "libs"), "l", tm.push(e, e.v(arg_list), e.cat(e.s("-l"), e.v("l")))))
            stmts += [tm.push(e, e.v(arg_list), e.s("-l" + lib)) for lib in runtime_libs]
        stmts.append(
            e.let(
                "r_" + str(i),
                e.call(
                    e.mb.builtin("exec"),
                    e.rec(
                        p("command", e.s(command)),
                        p("args", e.v(arg_list)),
                        p("env", e.map_new(str_(e), str_(e))),
                        p(
                            "files",
                            e.map_new(
                                str_(e),
                                e.call(e.mb.types_array(), e.mb.types_byte()),
                                p(input_name, e.v("in_" + str(i))),
                            ),
                        ),
                        p("success_codes", e.opt_none(e.list_type(int_t(e)))),
                    ),
                ),
            )
        )
        stmts.append(e.let("f_" + str(i), e.call_m(e.call_m0(e.v("r_" + str(i)), "dir"), "open", e.s(output))))
        stmts.append(
            e.let(
                "in_" + str(i + 1),
                e.call_m(
                    e.v("f_" + str(i)),
                    "read",
                    e.rec(p("offset", e.int_of(0)), p("len", e.fld(e.v("f_" + str(i)), "len"))),
                ),
            )
        )
        inputs.append(output)
    stmts.append(
        e.ret(
            e.call(e.mb.builtin("app"), e.rec(p("executor", executor), p("bytes", e.v("in_" + str(len(inputs) - 1)))))
        )
    )
    x.append(
        e.func_impl(
            e.v("build_b"),
            render_t(e, e.fld(e.v("llvm"), "meta_t")),
            e.option_type_some(e.mb.builtin("types", "app")),
            e.mb.opt_none_type(),
            e.stage(e.seq(*stmts)),
        )
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("main_fn", e.v("main_fn")), p("build", e.fld(e.v("build_b"), "func")))))
    return x
