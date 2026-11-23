"""Shorthand for llvm code, all at one staging depth: a module-level name (a type, a dependency, an extern, a C
string) is reached from a staged body by lowering it once (`Kit.lo`). Library modules bind their types and
dependencies at their top level and export them (`library`); app modules build at their top level
too. Heap structs are reached through typed pointers (`Kit.fld` on a `ptr(struct)`), opaque memory is `ptr(void)`
retagged with `Kit.cast`."""

from .. import target_mb as tm

from .app import lifetime_func_deps
from ..eco_mb import entry
from ..target_mb import convert, library_function_dependency
from .extern import bind_types, llvm_top


class Kit:
    """`depth`: how many stages below the module the staged code is (1: a body at module level; 2: a body staged in a
    host function's body, whose own locals are `host(name)`)."""

    def __init__(self, builder, depth=1):
        self.builder = builder
        self.depth = depth

    def up(self, expr, depth=None):
        return tm.lower_times(self.builder, expr, self.depth if depth is None else depth)

    def host(self, name):
        """A local of the host function the staged code is in (`depth` 2)."""
        return self.up(self.builder.use(name), self.depth - 1)

    # --- module-level (host) ---

    def bind(self, out):
        """Binds `llvm` and the primitive types (extern.PRIMS, `bind_types`) into `out`."""
        builder = self.builder
        out.append(builder.let("llvm", builder.import_local("llvm", "llvm-ir-22.atz")))
        bind_types(builder, out, llvm_top(builder))
        # the boolean: the 1-bit integer comparisons yield and `if` reads
        out.append(builder.let("t_bool", builder.use("t_i1")))

    def llvm(self, name):
        return self.builder.field(self.builder.use("llvm"), name)

    def ptr_t(self, to):
        """The pointer type to the type binding `to`."""
        return self.builder.call(self.llvm("ptr"), self.builder.use(to))

    def fn_t(self, params, ret):
        """A function type from type binding names (`t_i32`, ...)."""
        builder = self.builder
        return builder.call(
            self.llvm("fn"),
            builder.record(
                entry("params", builder.tuple(*[builder.use(n) for n in params])), entry("ret", builder.use(ret))
            ),
        )

    def struct_t(self, name, fields):
        """A named struct type of `(key, type binding)` fields."""
        builder = self.builder
        fs = [
            builder.call(
                self.llvm("field"), builder.record(entry("key", builder.string(k)), entry("ty", builder.use(t)))
            )
            for k, t in fields
        ]
        return builder.call(
            self.llvm("struct"),
            builder.record(entry("name", builder.string(name)), entry("fields", builder.tuple(*fs))),
        )

    def dep(self, out, name, params, param_types, ret, *stmts):
        """A function dependency `name` (bound under that name in `out`), defined in the module that uses it: its
        parameters (names and type bindings), its result type binding and its body, labeled `fn` (`ret` leaves it).
        """
        builder = self.builder
        library_function_dependency(
            builder, out, "llvm", name, params, self.fn_t(param_types, ret), self.fn_body(stmts)
        )

    def fn_body(self, stmts):
        """A function body labeled `fn`: the statements' sequence, or the one statement when it is a sequence itself
        (a `return` leaves the innermost block, so its `return` is the function's)."""
        builder = self.builder
        if len(stmts) == 1:
            ((kind, _),) = stmts[0]["variant"].items()
            if kind == "seq":
                return builder.module_builder.labeled("fn", stmts[0])
        return builder.module_builder.labeled("fn", builder.sequence(*stmts))

    def ldep(self, out, name, params, param_types, ret, *stmts):
        """A dependency `name` whose borrows have lifetimes (lifetimes.atz, imported as `lifetimes`): each borrow
        parameter type an input at its own level, a borrow result type its output (the level after them), which the
        body can only reach from a borrowed parameter; a call's result keeps the borrowed arguments borrowed while it
        is held. Binds `<name>_p<i>`, `<name>_ret` (the types) and `<name>_dep` (the function) beside `name` (the
        callable): `apps.lifetime_func_deps`."""
        builder = self.builder
        out.extend(
            lifetime_func_deps(
                builder,
                builder.use("llvm"),
                builder.use("lifetimes"),
                name,
                params,
                param_types,
                ret,
                self.fn_body(stmts),
            )
        )

    def tuple_t(self, names):
        """A tuple type over type binding names (`t_f64`, ...)."""
        builder = self.builder
        return builder.call(self.llvm("tuple"), builder.tuple(*[builder.use(n) for n in names]))

    def record_t(self, fields):
        """A value record type of `(key, type binding)` fields."""
        builder = self.builder
        return builder.call(self.llvm("record"), builder.record(*[entry(f, builder.use(t)) for f, t in fields]))

    def global_(self, out, name, ty):
        """A zeroed global of the type binding `ty`, a dependency bound under `name` (`gptr(name)` its address)."""
        builder = self.builder
        out.append(
            builder.let(
                name,
                builder.call(
                    self.llvm("alloc_dep"),
                    builder.record(entry("name", builder.string(name)), entry("ty", builder.use(ty))),
                ),
            )
        )

    def text(self, out, name, text):
        """A NUL-terminated constant, a dependency bound under `name` (`cstr(name)` its `ptr(u8)`)."""
        builder = self.builder
        out.append(
            builder.let(
                name,
                builder.call(
                    self.llvm("cstr_dep"),
                    builder.record(entry("name", builder.string(name)), entry("text", builder.string(text))),
                ),
            )
        )

    # --- staged (target code) ---

    def lo(self, name):
        return self.up(self.builder.use(name))

    def lof(self, base, name):
        return self.up(self.builder.field(self.builder.use(base), name))

    def call(self, f, *args):
        """A call of the module-level callable `f` (an extern, a dependency)."""
        builder = self.builder
        return builder.call(self.lo(f), args[0] if len(args) == 1 else builder.tuple(*args))

    def lib(self, lib, f, *args):
        """A call of the callable `f` of the imported module `lib`."""
        builder = self.builder
        return builder.call(self.lof(lib, f), args[0] if len(args) == 1 else builder.tuple(*args))

    def gptr(self, name):
        """The address of the global dependency `name`."""
        return self.builder.call(self.lo(name), self.builder.tuple())

    def cstr(self, name):
        """The `ptr(u8)` of the text dependency `name`."""
        builder = self.builder
        return builder.module_builder.field(builder.call(self.lo(name), builder.tuple()), builder.number(0))

    def num(self, v, ty):
        """`v` (a Python number or an expression) as the type binding `ty`; an int past what a literal holds exactly
        (`tm.LITERAL_MAX`) is built from two halves (`tm.int_const`)."""
        builder = self.builder
        if isinstance(v, int):
            return tm.int_const(builder, v, lambda: self.lo(ty))
        if isinstance(v, float):
            v = builder.number(v)
        return builder.module_builder.as_(v, self.lo(ty))

    def i32(self, v):
        return self.num(v, "t_i32")

    def f64(self, v):
        return self.num(v, "t_f64")

    def b(self, value):
        """A boolean constant (i1: what comparisons yield and `if` reads)."""
        builder = self.builder
        return builder.module_builder.as_(builder.boolean(value), self.lo("t_bool"))

    def make(self, type_name, **fields):
        """A record literal of the record type bound as `type_name`, its fields by keyword."""
        builder = self.builder
        return builder.module_builder.as_(
            builder.record(*[entry(f, val) for f, val in fields.items()]), self.lo(type_name)
        )

    def str_of(self, ptr, len_):
        """A `str` (slice-llvm.atz's `slice(u8)`, its constructing type bound as `str_of`) over `ptr` (a `ptr(u8)`)
        and `len_` (usize)."""
        builder = self.builder
        return builder.module_builder.as_(builder.tuple(ptr, len_), self.lo("str_of"))

    def sconst(self, name):
        """The text dependency `name` as a `str`."""
        return self.str_of(self.cstr(name), self.clen(name))

    def clen(self, name):
        """The byte length (a number constant: it takes the type it meets) of the text dependency `name`."""
        builder = self.builder
        return builder.module_builder.field(builder.call(self.lo(name), builder.tuple()), builder.number(1))

    def bytes_str(self, b):
        """A `bytes` buffer's contents as a `str` (the vec's slice: the same slice type)."""
        builder = self.builder
        return builder.call(builder.field(b, "slice"), builder.tuple())

    def sargs(self, s):
        """A `str` value as a web hook's text argument, (ptr(u8), usize): its data pointer and byte length."""
        builder = self.builder
        return [builder.field(s, "data"), builder.field(s, "len")]

    def snprintf_len(self, name, buf, size, text, *args):
        """Statements: `buf` formatted by libc's `snprintf` (libc bound as `c`; at most `size` bytes with the NUL, the
        format the text dependency `text`), its length (usize) bound as `name`: the bytes written, not the length the
        text would have had. snprintf's count is a C `int`, negative only when formatting fails (a bug with a fixed
        format: it traps); a non-negative one converts losslessly."""
        builder = self.builder
        count = name + "_c"
        return [
            builder.let(count, self.lib("c", "snprintf", buf, self.num(size, "t_usize"), self.cstr(text), *args)),
            self.if_(self.lt(builder.use(count), builder.number(0)), self.trap()),
            builder.let(name, self.num(size - 1, "t_usize")),
            self.if_(
                self.lt(builder.use(count), builder.number(size)),
                self.set(builder.use(name), self.numc(builder.use(count), "t_usize")),
            ),
        ]

    def ref(self, v, name):
        """The reference `v` borrowed shared, as the type binding `<name>_ref` (lifetimes.atz's borrow type): bind
        it to hold the borrow."""
        return self.builder.module_builder.as_(v, self.lo(name + "_ref"))

    def mut(self, v, name):
        """The reference `v` borrowed mutably, as the type binding `<name>_mut`."""
        return self.builder.module_builder.as_(v, self.lo(name + "_mut"))

    def to_f64(self, v):
        """An integer value converted to f64."""
        return self.m(v, "to_float", self.lo("t_f64"))

    def trunc(self, v):
        """An f64 truncated toward zero to i32."""
        return self.m(v, "trunc", self.lo("t_i32"))

    def floor(self, v):
        """libm's `floor` (libc-hosted.atz bound as `libc`), as the other f64 functions."""
        return self.lib("libc", "floor", v)

    def ceil(self, v):
        return self.lib("libc", "ceil", v)

    def sqrt(self, v):
        return self.lib("libc", "sqrt", v)

    def fabs(self, v):
        return self.lib("libc", "fabs", v)

    def fmin(self, a, b):
        return self.lib("libc", "fmin", a, b)

    def fmax(self, a, b):
        return self.lib("libc", "fmax", a, b)

    def trap(self):
        """The trap statement."""
        return self.builder.call(self.lof("llvm", "trap"), self.builder.tuple())

    def null(self, ty="t_pv"):
        """The null pointer of the pointer type binding `ty`."""
        return self.null_of(self.lo(ty))

    def val(self, v, ty):
        """`v` (a place read through a borrow) as a value of the plain type binding `ty`: copied out, so a result
        leaving its block or function borrows nothing (a borrow's result is refused past its root's drop)."""
        return self.builder.module_builder.as_(v, self.lo(ty))

    def cast(self, value, ty):
        """The pointer `value` retagged as the pointer type binding `ty`."""
        return self.cast_to(value, self.lo(ty))

    def cast_to(self, value, ty_expr):
        """The pointer `value` retagged as the pointer type `ty_expr` (an expression at this depth)."""
        return convert(self.builder, self.lof("llvm", "ptr_cast"), value, ty_expr)

    def null_of(self, ty_expr):
        """The null pointer of the pointer type `ty_expr` (an expression at this depth)."""
        return convert(self.builder, self.lof("llvm", "int_to_ptr"), self.num(0, "t_isize"), ty_expr)

    def fn_ptr(self, f):
        """The module-level function `f` as a `ptr(void)` (a C callback)."""
        return convert(self.builder, self.lof("llvm", "fn_to_ptr"), self.lo(f), self.lo("t_pv"))

    def fn_of(self, ptr, fn_t):
        """The function pointer `ptr` as the function type binding `fn_t` (callable: an indirect call)."""
        return convert(self.builder, self.lof("llvm", "ptr_to_fn"), ptr, self.lo(fn_t))

    def to_int(self, ptr):
        """A pointer's address (`isize`)."""
        return convert(self.builder, self.lof("llvm", "ptr_to_int"), ptr, self.lo("t_isize"))

    def sizeof(self, ptr_t_expr):
        """The byte size (`usize`) of the pointee of the pointer type `ptr_t_expr` (an expression at this depth): the
        address one element past a null pointer."""
        return self.numc(self.to_int(self.add(self.null_of(ptr_t_expr), self.builder.number(1))), "t_usize")

    def wrap(self, v, ty):
        """`v` wrapped (truncated or extended) to the integer type binding `ty`."""
        return self.builder.call(self.builder.field(v, "wrap"), self.lo(ty))

    def numc(self, v, ty):
        """The C numeric conversion of `v` to the type binding `ty`."""
        return convert(self.builder, self.lof("llvm", "num_cast"), v, self.lo(ty))

    def at(self, ptr, index=0):
        """The place of element `index` after the typed pointer `ptr`."""
        builder = self.builder
        if isinstance(index, int):
            index = builder.number(index)
        return tm.pointer_at(builder, ptr, index)

    def fld(self, ptr, *names):
        """The place of field `names[0]` of the struct `ptr` points at, then on through each further field."""
        place = self.at(ptr)
        for name in names:
            place = self.builder.field(place, name)
        return place

    def set(self, place, value):
        return self.builder.module_builder.set(place, value)

    def add(self, a, b):
        return self.builder.module_builder.operator_add(a, b)

    def sub(self, a, b):
        return self.builder.module_builder.operator_sub(a, b)

    def mul(self, a, b):
        return self.builder.module_builder.operator_mul(a, b)

    def div(self, a, b):
        return self.builder.module_builder.operator_div(a, b)

    def rem(self, a, b):
        return self.builder.module_builder.operator_mod(a, b)

    def lt(self, a, b):
        return self.builder.module_builder.operator_lt(a, b)

    def le(self, a, b):
        return self.builder.module_builder.operator_le(a, b)

    def gt(self, a, b):
        return self.builder.module_builder.operator_gt(a, b)

    def ge(self, a, b):
        return self.builder.module_builder.operator_ge(a, b)

    def eq(self, a, b):
        return self.builder.equal(a, b)

    def ne(self, a, b):
        return self.builder.not_(self.builder.equal(a, b))

    def is_null(self, ptr):
        return self.builder.equal(self.to_int(ptr), self.builder.number(0))

    def loop(self, label, *body):
        """An endless loop, left by `brk(label)`; `cont(label)` goes to the next round."""
        builder = self.builder
        return builder.module_builder.labeled(
            label, builder.module_builder.loop(builder.module_builder.labeled(label + "_c", builder.sequence(*body)))
        )

    def brk(self, label):
        return self.builder.module_builder.return_label(label)

    def cont(self, label):
        return self.builder.module_builder.return_label(label + "_c")

    def if_(self, cond, *then):
        return self.builder.if_only(cond, self.builder.sequence(*then))

    def if_else(self, cond, then, else_):
        return self.builder.if_else(cond, then, else_)

    def some(self, opt, value):
        """`some(value)` of the option types bound as `opt` (option.type's, or webidl.handle's: `{some, none}`)."""
        return self.builder.call(self.lof(opt, "some"), value)

    def none(self, opt):
        """`none` of the option types bound as `opt`."""
        return self.builder.call(self.lof(opt, "none"), self.builder.tuple())

    def ret(self, value=None):
        """Leaves the dependency body (labeled `fn`), yielding `value` when given."""
        builder = self.builder
        if value is None:
            return builder.module_builder.return_label("fn")
        return builder.module_builder.return_to("fn", value)

    def m(self, v, method, *args):
        """A method call on a value: `v.method(args)`; no arguments pass `()`."""
        builder = self.builder
        return builder.call(builder.field(v, method), args[0] if len(args) == 1 else builder.tuple(*args))

    def for_(self, var, start, end, label, *body):
        """`var` from `start` (a Python int: an i32, or an expression) up to (not including) `end`, stepping 1;
        `brk`/`cont` with `label`."""
        builder = self.builder
        return builder.sequence(
            builder.let(var, self.num(start, "t_i32") if isinstance(start, int) else start),
            builder.module_builder.labeled(
                label,
                builder.module_builder.loop(
                    builder.sequence(
                        self.if_(self.ge(builder.use(var), end), self.brk(label)),
                        builder.module_builder.labeled(label + "_c", builder.sequence(*body)),
                        builder.module_builder.set(builder.use(var), self.add(builder.use(var), builder.number(1))),
                    )
                ),
            ),
        )

    def neg(self, a):
        return self.builder.module_builder.operator_neg(a)

    def not_(self, a):
        return self.builder.not_(a)

    def and_(self, a, b):
        """Both conditions (i1); `b` is evaluated only when `a` holds. On integers: the bitwise and."""
        return self.builder.module_builder.operator_and(a, b)

    def or_(self, a, b):
        """Either condition (i1); `b` is evaluated only when `a` fails. On integers: the bitwise or."""
        return self.builder.module_builder.operator_or(a, b)

    def shl(self, a, b):
        return self.builder.module_builder.operator_shl(a, b)

    def shr(self, a, b):
        return self.builder.module_builder.operator_shr(a, b)

    def ushr(self, a, b):
        return self.builder.module_builder.operator_ushr(a, b)


def library(builder, x, type_exports, exports):
    """A library module: its statements `x`, returning `type_exports` by name and the dependencies `exports` as
    function values. Every dependency it made whose body failed fails the module (`llvm.deps_check`), used or not."""
    return x + [
        builder.call(builder.field(builder.use("llvm"), "deps_check"), builder.tuple()),
        builder.return_(
            builder.record(
                *[entry(n, builder.use(n)) for n in type_exports], *[entry(n, builder.use(n)) for n in exports]
            )
        ),
    ]
