"""Shorthand for llvm code, all at one staging depth (the llvm counterpart of wasm/kit.py): a module-level name (a
type, a dependency, an extern, a C string) is reached from a staged body by lowering it once (`Kit.lo`). Library
modules bind their types and dependencies at their top level and export them; app modules build at their top level
too. Heap structs are reached through typed pointers (`Kit.fld` on a `ptr(struct)`), opaque memory is `ptr(void)`
retagged with `Kit.cast`."""

from .. import target_mb as tm

from ..eco_mb import p
from ..target_mb import conv, lib_func_dep

# The primitive types every module binds as `t_<name>` (with `t_pv` = ptr(void), `t_pu8` = ptr(u8)).
PRIMS = ["i1", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "usize", "isize", "f32", "f64", "void"]


class Kit:
    """`depth`: how many stages below the module the staged code is (1: a body at module level; 2: a body staged in a
    host function's body, whose own locals are `host(name)`)."""

    def __init__(self, e, depth=1):
        self.e = e
        self.depth = depth

    def up(self, expr, depth=None):
        return tm.up(self.e, expr, self.depth if depth is None else depth)

    def host(self, name):
        """A local of the host function the staged code is in (`depth` 2)."""
        return self.up(self.e.v(name), self.depth - 1)

    # --- module-level (host) ---

    def bind(self, out):
        """Binds `llvm` and the primitive types into `out`."""
        e = self.e
        out.append(e.let("llvm", e.import_local("llvm", "llvm-ir-22.atz")))
        for name in PRIMS:
            out.append(e.let("t_" + name, e.fld(e.v("llvm"), name)))
        out.append(e.let("t_pv", self.ptr_t("t_void")))
        out.append(e.let("t_pu8", self.ptr_t("t_u8")))

    def llvm(self, name):
        return self.e.fld(self.e.v("llvm"), name)

    def ptr_t(self, to):
        """The pointer type to the type binding `to`."""
        return self.e.call(self.llvm("ptr"), self.e.v(to))

    def fn_t(self, params, ret):
        """A function type from type binding names (`t_i32`, ...)."""
        e = self.e
        return e.call(
            self.llvm("fn"),
            e.rec(p("params", e.tup(*[e.v(n) for n in params])), p("ret", e.v(ret))),
        )

    def struct_t(self, name, fields):
        """A named struct type of `(key, type binding)` fields."""
        e = self.e
        fs = [e.call(self.llvm("field"), e.rec(p("key", e.s(k)), p("ty", e.v(t)))) for k, t in fields]
        return e.call(self.llvm("struct"), e.rec(p("name", e.s(name)), p("fields", e.tup(*fs))))

    def dep(self, out, name, params, param_types, ret, *stmts):
        """A function dependency `name` (bound under that name in `out`), defined in the module that uses it: its
        parameters (names and type bindings), its result type binding and its body, labeled `fn` (`ret` leaves it).
        """
        e = self.e
        lib_func_dep(e, out, "llvm", name, params, self.fn_t(param_types, ret), e.mb.labeled("fn", e.seq(*stmts)))

    def global_(self, out, name, ty):
        """A zeroed global of the type binding `ty`, a dependency bound under `name` (`gptr(name)` its address)."""
        e = self.e
        out.append(e.let(name, e.call(self.llvm("alloc_dep"), e.rec(p("name", e.s(name)), p("ty", e.v(ty))))))

    def text(self, out, name, text):
        """A NUL-terminated constant, a dependency bound under `name` (`cstr(name)` its `ptr(u8)`)."""
        e = self.e
        out.append(e.let(name, e.call(self.llvm("cstr_dep"), e.rec(p("name", e.s(name)), p("text", e.s(text))))))

    # --- staged (target code) ---

    def lo(self, name):
        return self.up(self.e.v(name))

    def lof(self, base, name):
        return self.up(self.e.fld(self.e.v(base), name))

    def call(self, f, *args):
        """A call of the module-level callable `f` (an extern, a dependency)."""
        e = self.e
        return e.call(self.lo(f), args[0] if len(args) == 1 else e.tup(*args))

    def lib(self, lib, f, *args):
        """A call of the callable `f` of the imported module `lib`."""
        e = self.e
        return e.call(self.lof(lib, f), args[0] if len(args) == 1 else e.tup(*args))

    def gptr(self, name):
        """The address of the global dependency `name`."""
        return self.e.call(self.lo(name), self.e.tup())

    def cstr(self, name):
        """The `ptr(u8)` of the text dependency `name`."""
        e = self.e
        return e.mb.field(e.call(self.lo(name), e.tup()), e.n(0))

    def num(self, v, ty):
        """`v` (a Python number or an expression) as the type binding `ty`."""
        e = self.e
        if isinstance(v, (int, float)):
            v = e.n(v)
        return e.mb.as_(v, self.lo(ty))

    def null(self, ty="t_pv"):
        """The null pointer of the pointer type binding `ty`."""
        return self.null_of(self.lo(ty))

    def cast(self, value, ty):
        """The pointer `value` retagged as the pointer type binding `ty`."""
        return self.cast_to(value, self.lo(ty))

    def cast_to(self, value, ty_expr):
        """The pointer `value` retagged as the pointer type `ty_expr` (an expression at this depth)."""
        return conv(self.e, self.lof("llvm", "ptr_cast"), value, ty_expr)

    def null_of(self, ty_expr):
        """The null pointer of the pointer type `ty_expr` (an expression at this depth)."""
        return conv(self.e, self.lof("llvm", "int_to_ptr"), self.num(0, "t_isize"), ty_expr)

    def fn_ptr(self, f):
        """The module-level function `f` as a `ptr(void)` (a C callback)."""
        return conv(self.e, self.lof("llvm", "fn_to_ptr"), self.lo(f), self.lo("t_pv"))

    def fn_of(self, ptr, fn_t):
        """The function pointer `ptr` as the function type binding `fn_t` (callable: an indirect call)."""
        return conv(self.e, self.lof("llvm", "ptr_to_fn"), ptr, self.lo(fn_t))

    def to_int(self, ptr):
        """A pointer's address (`isize`)."""
        return conv(self.e, self.lof("llvm", "ptr_to_int"), ptr, self.lo("t_isize"))

    def sizeof(self, ptr_t_expr):
        """The byte size (`usize`) of the pointee of the pointer type `ptr_t_expr` (an expression at this depth): the
        address one element past a null pointer."""
        return self.numc(self.to_int(self.add(self.null_of(ptr_t_expr), self.e.n(1))), "t_usize")

    def wrap(self, v, ty):
        """`v` wrapped (truncated or extended) to the integer type binding `ty`."""
        return self.e.call(self.e.fld(v, "wrap"), self.lo(ty))

    def numc(self, v, ty):
        """The C numeric conversion of `v` to the type binding `ty`."""
        return conv(self.e, self.lof("llvm", "num_cast"), v, self.lo(ty))

    def at(self, ptr, index=0):
        """The place of element `index` after the typed pointer `ptr`."""
        e = self.e
        if isinstance(index, int):
            index = e.n(index)
        return tm.ptr_at(e, ptr, index)

    def fld(self, ptr, *names):
        """The place of field `names[0]` of the struct `ptr` points at, then on through each further field."""
        place = self.at(ptr)
        for name in names:
            place = self.e.fld(place, name)
        return place

    def set(self, place, value):
        return self.e.mb.set(place, value)

    def add(self, a, b):
        return self.e.mb.operator_add(a, b)

    def sub(self, a, b):
        return self.e.mb.operator_sub(a, b)

    def mul(self, a, b):
        return self.e.mb.operator_mul(a, b)

    def div(self, a, b):
        return self.e.mb.operator_div(a, b)

    def rem(self, a, b):
        return self.e.mb.operator_mod(a, b)

    def lt(self, a, b):
        return self.e.mb.operator_lt(a, b)

    def le(self, a, b):
        return self.e.mb.operator_le(a, b)

    def gt(self, a, b):
        return self.e.mb.operator_gt(a, b)

    def ge(self, a, b):
        return self.e.mb.operator_ge(a, b)

    def eq(self, a, b):
        return self.e.eq(a, b)

    def ne(self, a, b):
        return self.e.not_(self.e.eq(a, b))

    def is_null(self, ptr):
        return self.e.eq(self.to_int(ptr), self.e.n(0))

    def loop(self, label, *body):
        """An endless loop, left by `brk(label)`; `cont(label)` goes to the next round."""
        e = self.e
        return e.mb.labeled(label, e.mb.loop(e.mb.labeled(label + "_c", e.seq(*body))))

    def brk(self, label):
        return self.e.mb.return_label(label)

    def cont(self, label):
        return self.e.mb.return_label(label + "_c")

    def if_(self, cond, *then):
        return self.e.if_only(cond, self.e.seq(*then))

    def if_else(self, cond, then, else_):
        return self.e.if_else(cond, then, else_)

    def some(self, opt, value):
        """`some(value)` of the option types bound as `opt` (option.type's, or webidl.handle's: `{some, none}`)."""
        return self.e.call(self.lof(opt, "some"), value)

    def none(self, opt):
        """`none` of the option types bound as `opt`."""
        return self.e.call(self.lof(opt, "none"), self.e.tup())

    def ret(self, value=None):
        """Leaves the dependency body (labeled `fn`), yielding `value` when given."""
        e = self.e
        if value is None:
            return e.mb.return_label("fn")
        return e.mb.return_to("fn", value)

    def m(self, v, method, *args):
        """A method call on a value: `v.method(args)`; no arguments pass `()`."""
        e = self.e
        return e.call(e.fld(v, method), args[0] if len(args) == 1 else e.tup(*args))

    def for_(self, var, start, end, label, *body):
        """`var` from `start` (a Python int: an i32, or an expression) up to (not including) `end`, stepping 1;
        `brk`/`cont` with `label`."""
        e = self.e
        return e.seq(
            e.let(var, self.num(start, "t_i32") if isinstance(start, int) else start),
            e.mb.labeled(
                label,
                e.mb.loop(
                    e.seq(
                        self.if_(self.ge(e.v(var), end), self.brk(label)),
                        e.mb.labeled(label + "_c", e.seq(*body)),
                        e.mb.set(e.v(var), self.add(e.v(var), e.n(1))),
                    )
                ),
            ),
        )

    def neg(self, a):
        return self.e.mb.operator_neg(a)

    def not_(self, a):
        return self.e.not_(a)

    def and_(self, a, b):
        """Both conditions (i1); `b` is evaluated only when `a` holds. On integers: the bitwise and."""
        return self.e.mb.operator_and(a, b)

    def or_(self, a, b):
        """Either condition (i1); `b` is evaluated only when `a` fails. On integers: the bitwise or."""
        return self.e.mb.operator_or(a, b)

    def shl(self, a, b):
        return self.e.mb.operator_shl(a, b)

    def ushr(self, a, b):
        return self.e.mb.operator_ushr(a, b)
