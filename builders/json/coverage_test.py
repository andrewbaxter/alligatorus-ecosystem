"""coverage_json.atz: json_llvm.atz's coverage app (apps.py `coverage_app`): a parser and a writer over a plain
pointer argument (`ptr(void)`: a reader yielding the end of input, a sink dropping its byte), then
`llvm.dependencies_check(())`, so a dependency they make whose body does not compile fails the build although nothing
calls it. The library's own byte-vec parser and writer (their arguments drop) are checked as it compiles."""

from ..llvm.app import coverage_app
from ..source_builder import entry


def module(builder):
    library = builder.use("llvm")
    return coverage_app(
        builder,
        [("json", "json_llvm.atz")],
        [
            ("read_type", builder.field(builder.use("json"), "read_type")),
            ("write_type", builder.field(builder.use("json"), "write_type")),
            (
                "coverage_read",
                _dependency(
                    builder,
                    library,
                    "coverage_read",
                    ["context"],
                    "read_type",
                    builder.sequence(
                        builder.return_(
                            builder.module_builder.as_(builder.number(-1), builder.lower(builder.use("type_i32")))
                        )
                    ),
                ),
            ),
            (
                "coverage_write",
                _dependency(builder, library, "coverage_write", ["context", "byte"], "write_type", builder.sequence()),
            ),
            (
                "parser",
                builder.call(
                    builder.field(builder.use("json"), "parser"),
                    builder.record(
                        entry("name", builder.string("coverage")),
                        entry("read", builder.use("coverage_read")),
                        entry("context", builder.use("type_pointer_void")),
                    ),
                ),
            ),
            (
                "writer",
                builder.call(
                    builder.field(builder.use("json"), "writer"),
                    builder.record(
                        entry("name", builder.string("coverage")),
                        entry("write", builder.use("coverage_write")),
                        entry("context", builder.use("type_pointer_void")),
                    ),
                ),
            ),
        ],
    )


def _dependency(builder, library, name, parameters, function_type, body_):
    """A function dependency `name` of the type binding `function_type` (a reader's or a sink's)."""
    return builder.call(
        builder.field(library, "function_dependency"),
        builder.record(
            entry("name", builder.string(name)),
            entry("parameters", builder.tuple(*[builder.string(name) for name in parameters])),
            entry("type", builder.use(function_type)),
            entry("body", builder.stage(body_)),
        ),
    )
