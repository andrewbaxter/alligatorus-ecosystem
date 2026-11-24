"""coverage-json.atz: json-llvm.atz's coverage app (apps.py `coverage_app`): a parser and a writer over a plain
pointer argument (`ptr(void)`: a reader yielding the end of input, a sink dropping its byte), then
`llvm.deps_check(())`, so a dependency they make whose body does not compile fails the build although nothing calls
it. The library's own byte-vec parser and writer (their arguments drop) are checked as it compiles."""

from ..llvm.app import coverage_app
from ..eco_mb import entry


def module(builder):
    lib = builder.use("llvm")
    return coverage_app(
        builder,
        [("json", "json-llvm.atz")],
        [
            ("read_t", builder.field(builder.use("json"), "read_t")),
            ("write_t", builder.field(builder.use("json"), "write_t")),
            (
                "cov_read",
                _dependency(
                    builder,
                    lib,
                    "cov_read",
                    ["x"],
                    "read_t",
                    builder.sequence(
                        builder.return_(
                            builder.module_builder.as_(builder.number(-1), builder.lower(builder.use("t_i32")))
                        )
                    ),
                ),
            ),
            ("cov_write", _dependency(builder, lib, "cov_write", ["x", "b"], "write_t", builder.sequence())),
            (
                "parser",
                builder.call(
                    builder.field(builder.use("json"), "parser"),
                    builder.record(
                        entry("name", builder.string("cov")),
                        entry("read", builder.use("cov_read")),
                        entry("ctx", builder.use("t_pv")),
                    ),
                ),
            ),
            (
                "writer",
                builder.call(
                    builder.field(builder.use("json"), "writer"),
                    builder.record(
                        entry("name", builder.string("cov")),
                        entry("write", builder.use("cov_write")),
                        entry("ctx", builder.use("t_pv")),
                    ),
                ),
            ),
        ],
    )


def _dependency(builder, lib, name, parameters, function_type, body_):
    """A function dependency `name` of the type binding `function_type` (a reader's or a sink's)."""
    return builder.call(
        builder.field(lib, "func_dep"),
        builder.record(
            entry("name", builder.string(name)),
            entry("params", builder.tuple(*[builder.string(name) for name in parameters])),
            entry("ty", builder.use(function_type)),
            entry("body", builder.stage(body_)),
        ),
    )
