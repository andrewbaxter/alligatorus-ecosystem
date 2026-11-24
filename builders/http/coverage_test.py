"""coverage-http.atz: http.atz's coverage app (apps.py `coverage_app`): the library made over its protocol, as a
module using it makes it, then `llvm.dependencies_check(())`, so a dependency or coroutine the library makes whose body
does not compile fails the build although nothing calls it."""

from ..llvm.app import coverage_app
from . import http


def module(builder):
    return coverage_app(
        builder,
        [("http", http.FILE)],
        [
            (
                "http_library",
                builder.call(
                    builder.field(builder.use("http"), "library"),
                    builder.call(builder.field(builder.use("http"), "setup"), builder.tuple()),
                ),
            )
        ],
    )
