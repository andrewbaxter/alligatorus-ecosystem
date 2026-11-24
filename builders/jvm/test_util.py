"""Helpers of the jvm project's tests: running a program as the module compiles (`builtins.exec`) and checking it
succeeded."""

from ..eco_mb import p


def exec_(e, command, args, files):
    """`builtins.exec` of `command` with `args` (strings) over `files` ((name, array(byte) expression) pairs)."""
    str_t = e.mb.types_string()
    return e.call(
        e.mb.builtin("exec"),
        e.rec(
            p("command", e.s(command)),
            p("args", e.str_list(*[e.s(x) for x in args])),
            p("env", e.map_new(str_t, str_t)),
            p(
                "files",
                e.map_new(
                    str_t, e.call(e.mb.types_array(), e.mb.types_byte()), *[p(name, value) for name, value in files]
                ),
            ),
            p("success_codes", e.opt_none(e.list_type(e.mb.types_int()))),
        ),
    )


def check(e, run, what):
    """Panics with the program's stderr when `run` (an exec) exited with a nonzero code."""
    return e.if_only(
        e.not_(e.eq(e.call_m0(run, "exit_code"), e.int_of(0))),
        e.mb.panic(e.cat(e.s(what + " failed: "), e.call_m0(run, "stderr"))),
    )
