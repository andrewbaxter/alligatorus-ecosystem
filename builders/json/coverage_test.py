"""coverage-json.atz: json-llvm.atz's coverage app (apps.py `coverage_app`): a parser and a writer over a plain
pointer argument (`ptr(void)`: a reader yielding the end of input, a sink dropping its byte), then
`llvm.deps_check(())`, so a dependency they make whose body does not compile fails the build although nothing calls
it. The library's own byte-vec parser and writer (their arguments drop) are checked as it compiles."""

from ..llvm.app import coverage_app
from ..eco_mb import p


def module(e):
    lib = e.v("llvm")
    return coverage_app(
        e,
        [("json", "json-llvm.atz")],
        [
            ("read_t", e.fld(e.v("json"), "read_t")),
            ("write_t", e.fld(e.v("json"), "write_t")),
            (
                "cov_read",
                _dep(e, lib, "cov_read", ["x"], "read_t", e.seq(e.ret(e.mb.as_(e.n(-1), e.lower(e.v("t_i32")))))),
            ),
            ("cov_write", _dep(e, lib, "cov_write", ["x", "b"], "write_t", e.seq())),
            (
                "parser",
                e.call(
                    e.fld(e.v("json"), "parser"),
                    e.rec(p("name", e.s("cov")), p("read", e.v("cov_read")), p("ctx", e.v("t_pv"))),
                ),
            ),
            (
                "writer",
                e.call(
                    e.fld(e.v("json"), "writer"),
                    e.rec(p("name", e.s("cov")), p("write", e.v("cov_write")), p("ctx", e.v("t_pv"))),
                ),
            ),
        ],
    )


def _dep(e, lib, name, params, fn_t, body_):
    """A function dependency `name` of the type binding `fn_t` (a reader's or a sink's)."""
    return e.call(
        e.fld(lib, "func_dep"),
        e.rec(
            p("name", e.s(name)),
            p("params", e.tup(*[e.s(n) for n in params])),
            p("ty", e.v(fn_t)),
            p("body", e.stage(body_)),
        ),
    )
