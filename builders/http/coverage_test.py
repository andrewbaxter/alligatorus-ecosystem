"""coverage-http.atz: http.atz's coverage app (apps.py `coverage_app`): the library made over its protocol, as a
module using it makes it, then `llvm.deps_check(())`, so a dependency or coroutine the library makes whose body does
not compile fails the build although nothing calls it."""

from ..llvm.app import coverage_app
from . import http


def module(e):
    return coverage_app(
        e,
        [("http", http.FILE)],
        [("h", e.call(e.fld(e.v("http"), "lib"), e.call(e.fld(e.v("http"), "setup"), e.tup())))],
    )
