"""Helpers of the jvm project's tests: running a program as the module compiles (`builtins.exec`), checking it
succeeded and reading a class file it wrote."""

from ..eco_mb import p
from ..target_mb import ubytes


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


def class_bytes(e, run, name):
    """The bytes (`list(ubyte)`) of the class file `<name>.class` in the directory of `run` (an exec)."""
    return e.mb.labeled(
        "class_bytes",
        e.seq(
            e.let("__f", e.call_m(e.call_m0(run, "dir"), "open", e.s(name + ".class"))),
            e.mb.return_to(
                "class_bytes",
                ubytes(
                    e,
                    e.call(
                        e.eval_builtin("bytes_to_list"),
                        e.call_m(
                            e.v("__f"), "read", e.rec(p("offset", e.int_of(0)), p("len", e.fld(e.v("__f"), "len")))
                        ),
                    ),
                ),
            ),
        ),
    )
