"""Helpers of the jvm project's tests: running a program as the module compiles (`builtins.exec`), checking it
succeeded and reading a class file it wrote."""

from ..source_builder import entry
from ..target_builder import unsigned_bytes


def exec_(builder, command, arguments, files):
    """`builtins.exec` of `command` with `args` (strings) over `files` ((name, array(byte) expression) pairs)."""
    string_type = builder.module_builder.types_string()
    return builder.call(
        builder.module_builder.builtin("exec"),
        builder.record(
            entry("command", builder.string(command)),
            entry("args", builder.string_list(*[builder.string(argument) for argument in arguments])),
            entry("env", builder.map_new(string_type, string_type)),
            entry(
                "files",
                builder.map_new(
                    string_type,
                    builder.call(builder.module_builder.types_array(), builder.module_builder.types_byte()),
                    *[entry(name, value) for name, value in files]
                ),
            ),
            entry("success_codes", builder.option_none(builder.list_type(builder.module_builder.types_int()))),
        ),
    )


def check(builder, run, what):
    """Panics with the program's stderr when `run` (an exec) exited with a nonzero code."""
    return builder.if_only(
        builder.not_(builder.equal(builder.call_method_no_argument(run, "exit_code"), builder.int_of(0))),
        builder.module_builder.panic(
            builder.concatenate(builder.string(what + " failed: "), builder.call_method_no_argument(run, "stderr"))
        ),
    )


def class_bytes(builder, run, name):
    """The bytes (`list(ubyte)`) of the class file `<name>.class` in the directory of `run` (an exec)."""
    return builder.module_builder.labeled(
        "class_bytes",
        builder.sequence(
            builder.let(
                "__file",
                builder.call_method(
                    builder.call_method_no_argument(run, "dir"), "open", builder.string(name + ".class")
                ),
            ),
            builder.module_builder.return_to(
                "class_bytes",
                unsigned_bytes(
                    builder,
                    builder.call(
                        builder.eval_builtin("bytes_to_list"),
                        builder.call_method(
                            builder.use("__file"),
                            "read",
                            builder.record(
                                entry("offset", builder.int_of(0)),
                                entry("len", builder.field(builder.use("__file"), "len")),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
