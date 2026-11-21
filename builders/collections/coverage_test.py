"""coverage-<lib>.atz: a coverage app per generic llvm collection and memory library (apps.py `coverage_app`): the
library instantiated with a plain element type (`i32`) and with one that drops (an owned vec of `i32`), then
`llvm.deps_check(())`, so a dependency an instance makes whose body does not compile fails the build although nothing
calls it. `LIBS` maps each mode to its library's binding and file (none for vec-llvm.atz: the app has it) and the
instances' arguments: `vec`, `slice`, `option`, `idmap`, `box`, `shared` and `cell` over one element type, `map`
over a key and a value type (the value the one that drops), `set` over an `i32` key, `record` over a record of
fields (one of them the dropping type)."""

from ..llvm.app import coverage_app
from ..eco_mb import p


def _of(e, *elems):
    return [e.v(n) for n in elems]


LIBS = {
    "vec": ("vec", None, lambda e: _of(e, "t_i32", "owned_t")),
    "slice": ("slice", "slice-llvm.atz", lambda e: _of(e, "t_i32", "owned_t")),
    "option": ("option", "option-llvm.atz", lambda e: _of(e, "t_i32", "owned_t")),
    "idmap": ("idmap", "idmap-llvm.atz", lambda e: _of(e, "t_i32", "owned_t")),
    "map": (
        "map",
        "map-llvm.atz",
        lambda e: [e.tup(e.v("t_i32"), e.v("t_i32")), e.tup(e.v("t_i32"), e.v("owned_t"))],
    ),
    "set": ("set", "set-llvm.atz", lambda e: _of(e, "t_i32")),
    "record": (
        "record",
        "record-llvm.atz",
        lambda e: [
            e.rec(p("fields", e.rec(p("n", e.v("t_i32"))))),
            e.rec(p("fields", e.rec(p("a", e.v("owned_t")), p("n", e.v("t_i32"))))),
        ],
    ),
    "box": ("box", "box-llvm.atz", lambda e: _of(e, "t_i32", "owned_t")),
    "shared": ("shared", "shared-llvm.atz", lambda e: _of(e, "t_i32", "owned_t")),
    "cell": ("cell", "cell-llvm.atz", lambda e: _of(e, "t_i32", "owned_t")),
}


def module(e, lib):
    name, file, args = LIBS[lib]
    return coverage_app(
        e,
        [] if file is None else [(name, file)],
        [("inst_" + str(i), e.call(e.fld(e.v(name), "type"), arg)) for i, arg in enumerate(args(e))],
    )
