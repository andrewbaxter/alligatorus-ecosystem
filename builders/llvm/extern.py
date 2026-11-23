"""LLVM extern declarations (C functions) and the primitive type bindings they reference."""

from ..eco_mb import p

# The primitive types every module binds as `t_<name>` (`bind_types`; with `t_pv` = ptr(void), `t_pu8` = ptr(u8)).
PRIMS = ["i1", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "usize", "isize", "f32", "f64", "void"]


def llvm_top(e):
    """Field accessor over the module-level `llvm` binding."""
    return lambda name: e.fld(e.v("llvm"), name)


def bind_types(e, out, llvm):
    """Binds `PRIMS` and the two pointer types into `out` over the target accessor `llvm` (`llvm_top`)."""
    for t in PRIMS:
        out.append(e.let("t_" + t, llvm(t)))
    out.append(e.let("t_pv", e.call(llvm("ptr"), e.v("t_void"))))
    out.append(e.let("t_pu8", e.call(llvm("ptr"), e.v("t_u8"))))


class Extern:
    def __init__(self, name, params, ret, varargs):
        self.name = name
        self.params = params
        self.ret = ret
        self.varargs = varargs

    def fn_type(self, e, llvm):
        ps = []
        for param in self.params:
            ps.append(e.v("t_" + param))
        return e.call(
            llvm("fn_varargs" if self.varargs else "fn"),
            e.rec(p("params", e.tup(*ps)), p("ret", e.v("t_" + self.ret))),
        )

    def declare(self, e, extern_fn, const_fn_type, *libs):
        lib_exprs = [e.s(lib) for lib in libs]
        return e.call(
            extern_fn,
            e.rec(
                p("name", e.s(self.name)),
                p("ty", const_fn_type),
                p("libs", e.tup(*lib_exprs)),
            ),
        )
