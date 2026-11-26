"""The platform layer of a C runtime's command (platform_linux.atz, platform_wasi.atz): an app imports its platform's
layer beside the llvm target, and the layer owns what the platform decides about the program, the rest being the
target's (the architecture's):

- `main_function({module, parameters, type, body})`: the C entry point, the target's `export_function` under the symbol
  the platform's C runtime calls (`entry`).
- `build(render)`: the rendered IR, under the platform's target triple and its data layout (`target triple`,
  `target datalayout`: the lines the render leaves to the platform), as `app.ll`, through each of `passes` in order (a
  `(command, arguments, output)`: the command run with `arguments`, then its input file, `-o`, its output file, which is
  the next step's input), then compiled and linked by the platform's compiler driver `compiler` (its arguments
  `compiler_arguments`, the last file, `-o app`, then `-l` each library the render names, then `-l` each of
  `c_runtime_libraries`, the libraries of the platform's C runtime that hold part of the C library's core,
  libc_core.atz) into the app `executor` runs (none: the app runs itself). Each step runs in a directory of its own
  holding only its input file.

A layer adds its own definitions: `definitions` (module-level statements, after the `llvm` import) and
`main_definitions` (statements of `main_function`'s body, before the entry point's export, `module` its argument's)."""

from .. import target_builder
from ..source_builder import entry
from ..llvm.llvm_ir import render_type
from ..target_builder import argument, int_type, string_type, eval_type


def ir_of(builder, triple, data_layout, ir):
    """The IR text `ir` (a render's) as a module of the target triple `triple`, whose data layout is `data_layout`."""
    return builder.concatenate(
        builder.string('target datalayout = "' + data_layout + '"\ntarget triple = "' + triple + '"\n'), ir
    )


def module(
    builder,
    triple,
    data_layout,
    entry_symbol,
    passes,
    compiler,
    compiler_arguments,
    c_runtime_libraries,
    executor,
    definitions,
    main_definitions,
):
    """`executor` is the app's executor, an `option(str)` expression; the others are constants."""
    inner_statements = [
        builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")),
        builder.let("definer", builder.define()),
        builder.option_type_let(),
        *definitions,
    ]
    function_fields = [
        entry("module", builder.field(builder.use("llvm"), "module_type")),
        entry("parameters", builder.list_type(string_type(builder))),
        entry("type", eval_type(builder)),
        entry("body", builder.module_builder.types_expr()),
    ]
    target_builder.function_definition(
        builder,
        inner_statements,
        "platform",
        "main_function",
        builder.record(*function_fields),
        builder.module_builder.eval_value(),
    )
    target_builder.function_module_throws(builder, "main_function")
    target_builder.function_implementation(
        builder,
        inner_statements,
        "main_function",
        target_builder.body(
            builder,
            *main_definitions,
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("llvm"), "export_function")),
                    builder.record(
                        entry("module", argument(builder, "module")),
                        entry("name", builder.string(entry_symbol)),
                        *[entry(field_name, argument(builder, field_name)) for field_name, _ in function_fields[1:]],
                    ),
                )
            ),
        ),
    )
    inner_statements.append(builder.let("build_definition", builder.define_function(builder.use("definer"), "build")))
    statements = [
        builder.let(
            "input_0",
            builder.call(
                builder.module_builder.eval_str_utf8(), ir_of(builder, triple, data_layout, argument(builder, "ir"))
            ),
        )
    ]
    steps = [*passes, (compiler, compiler_arguments, "app")]
    inputs = ["app.ll"]
    for i, (command, arguments, output) in enumerate(steps):
        input_name = inputs[-1]
        argument_list = "arguments_" + str(i)
        statements.append(
            builder.let(
                argument_list,
                builder.string_list(
                    *[builder.string(argument_text) for argument_text in [*arguments, input_name, "-o", output]]
                ),
            )
        )
        if i == len(steps) - 1:
            statements.append(
                builder.foreach(
                    argument(builder, "libraries"),
                    "library",
                    target_builder.push(
                        builder,
                        builder.use(argument_list),
                        builder.concatenate(builder.string("-l"), builder.use("library")),
                    ),
                )
            )
            statements += [
                target_builder.push(builder, builder.use(argument_list), builder.string("-l" + library))
                for library in c_runtime_libraries
            ]
        statements.append(
            builder.let(
                "result_" + str(i),
                builder.call(
                    builder.module_builder.builtin("exec"),
                    builder.record(
                        entry("command", builder.string(command)),
                        entry("args", builder.use(argument_list)),
                        entry("env", builder.map_new(string_type(builder), string_type(builder))),
                        entry(
                            "files",
                            builder.map_new(
                                string_type(builder),
                                builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte()),
                                entry(input_name, builder.use("input_" + str(i))),
                            ),
                        ),
                        entry("success_codes", builder.option_none(builder.list_type(int_type(builder)))),
                    ),
                ),
            )
        )
        statements.append(
            builder.let(
                "file_" + str(i),
                builder.call_method(
                    builder.call_method_no_argument(builder.use("result_" + str(i)), "dir"),
                    "open",
                    builder.string(output),
                ),
            )
        )
        statements.append(
            builder.let(
                "input_" + str(i + 1),
                builder.call_method(
                    builder.use("file_" + str(i)),
                    "read",
                    builder.record(
                        entry("offset", builder.int_of(0)),
                        entry("len", builder.field(builder.use("file_" + str(i)), "len")),
                    ),
                ),
            )
        )
        inputs.append(output)
    statements.append(
        builder.return_(
            builder.call(
                builder.module_builder.builtin("app"),
                builder.record(
                    entry("executor", executor), entry("bytes", builder.use("input_" + str(len(inputs) - 1)))
                ),
            )
        )
    )
    inner_statements.append(
        builder.function_implementation(
            builder.use("build_definition"),
            render_type(builder, builder.field(builder.use("llvm"), "metadata_type")),
            builder.option_type_some(builder.module_builder.builtin("types", "app")),
            builder.module_builder.option_none_type(),
            builder.stage(builder.sequence(*statements)),
        )
    )
    inner_statements.append(builder.finish(builder.use("definer")))
    inner_statements.append(
        builder.return_(
            builder.record(
                entry("main_function", builder.use("main_function")),
                entry("build", builder.field(builder.use("build_definition"), "func")),
            )
        )
    )
    return inner_statements
