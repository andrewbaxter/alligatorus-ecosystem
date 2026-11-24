"""Shorthand for llvm code, all at one staging depth: a module-level name (a type, a dependency, an extern, a C
string) is reached from a staged body by lowering it once (`Kit.lo`). Library modules bind their types and
dependencies at their top level and export them (`library`); app modules build at their top level
too. Heap structs are reached through typed pointers (`Kit.fld` on a `ptr(struct)`), opaque memory is `ptr(void)`
retagged with `Kit.cast`."""

from .. import target_mb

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

    def lowered(self, expr, depth=None):
        return target_mb.lower_times(self.builder, expr, self.depth if depth is None else depth)

    def host(self, name):
        """A local of the host function the staged code is in (`depth` 2)."""
        return self.lowered(self.builder.use(name), self.depth - 1)

    # --- module-level (host) ---

    def bind(self, out):
        """Binds `llvm` and the primitive types (extern.PRIMITIVES, `bind_types`) into `out`."""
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

    def fn_t(self, parameters, result):
        """A function type from type binding names (`t_i32`, ...)."""
        builder = self.builder
        return builder.call(
            self.llvm("fn"),
            builder.record(
                entry("params", builder.tuple(*[builder.use(n) for n in parameters])), entry("ret", builder.use(result))
            ),
        )

    def struct_t(self, name, fields):
        """A named struct type of `(key, type binding)` fields."""
        builder = self.builder
        field_types = [
            builder.call(
                self.llvm("field"), builder.record(entry("key", builder.string(k)), entry("ty", builder.use(t)))
            )
            for k, t in fields
        ]
        return builder.call(
            self.llvm("struct"),
            builder.record(entry("name", builder.string(name)), entry("fields", builder.tuple(*field_types))),
        )

    def dep(self, out, name, parameters, parameter_types, result, *statements):
        """A function dependency `name` (bound under that name in `out`), defined in the module that uses it: its
        parameters (names and type bindings), its result type binding and its body, labeled `fn` (`result` leaves it).
        """
        builder = self.builder
        library_function_dependency(
            builder, out, "llvm", name, parameters, self.fn_t(parameter_types, result), self.fn_body(statements)
        )

    def fn_body(self, statements):
        """A function body labeled `fn`: the statements' sequence, or the one statement when it is a sequence itself
        (a `return` leaves the innermost block, so its `return` is the function's)."""
        builder = self.builder
        if len(statements) == 1:
            ((kind, _),) = statements[0]["variant"].items()
            if kind == "seq":
                return builder.module_builder.labeled("fn", statements[0])
        return builder.module_builder.labeled("fn", builder.sequence(*statements))

    def ldep(self, out, name, parameters, parameter_types, result, *statements):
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
                parameters,
                parameter_types,
                result,
                self.fn_body(statements),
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

    def global_(self, out, name, type_name):
        """A zeroed global of the type binding `type_name`, a dependency bound under `name` (`gptr(name)` its
        address)."""
        builder = self.builder
        out.append(
            builder.let(
                name,
                builder.call(
                    self.llvm("alloc_dep"),
                    builder.record(entry("name", builder.string(name)), entry("ty", builder.use(type_name))),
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
        return self.lowered(self.builder.use(name))

    def lof(self, base, name):
        return self.lowered(self.builder.field(self.builder.use(base), name))

    def call(self, function, *arguments):
        """A call of the module-level callable `function` (an extern, a dependency)."""
        builder = self.builder
        return builder.call(self.lo(function), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments))

    def lib(self, library, function, *arguments):
        """A call of the callable `function` of the imported module `library`."""
        builder = self.builder
        return builder.call(
            self.lof(library, function), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def gptr(self, name):
        """The address of the global dependency `name`."""
        return self.builder.call(self.lo(name), self.builder.tuple())

    def cstr(self, name):
        """The `ptr(u8)` of the text dependency `name`."""
        builder = self.builder
        return builder.module_builder.field(builder.call(self.lo(name), builder.tuple()), builder.number(0))

    def num(self, value, type_name):
        """`value` (a Python number or an expression) as the type binding `type_name`; an int past what a literal holds
        exactly (`target_mb.LITERAL_MAX`) is built from two halves (`target_mb.integer_constant`)."""
        builder = self.builder
        if isinstance(value, int):
            return target_mb.integer_constant(builder, value, lambda: self.lo(type_name))
        if isinstance(value, float):
            value = builder.number(value)
        return builder.module_builder.as_(value, self.lo(type_name))

    def i32(self, value):
        return self.num(value, "t_i32")

    def f64(self, value):
        return self.num(value, "t_f64")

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

    def str_of(self, pointer, length):
        """A `str` (slice-llvm.atz's `slice(u8)`, its constructing type bound as `str_of`) over `pointer` (a
        `pointer(u8)`) and `length` (usize)."""
        builder = self.builder
        return builder.module_builder.as_(builder.tuple(pointer, length), self.lo("str_of"))

    def sconst(self, name):
        """The text dependency `name` as a `str`."""
        return self.str_of(self.cstr(name), self.clen(name))

    def clen(self, name):
        """The byte length (a number constant: it takes the type it meets) of the text dependency `name`."""
        builder = self.builder
        return builder.module_builder.field(builder.call(self.lo(name), builder.tuple()), builder.number(1))

    def bytes_str(self, buffer):
        """A `bytes` buffer's contents as a `str` (the vec's slice: the same slice type)."""
        builder = self.builder
        return builder.call(builder.field(buffer, "slice"), builder.tuple())

    def sargs(self, string):
        """A `str` value as a web hook's text argument, (ptr(u8), usize): its data pointer and byte length."""
        builder = self.builder
        return [builder.field(string, "data"), builder.field(string, "len")]

    def snprintf_length(self, name, buffer, size, text, *arguments):
        """Statements: `buffer` formatted by libc's `snprintf` (libc bound as `c`; at most `size` bytes with the NUL,
        the format the text dependency `text`), its length (usize) bound as `name`: the bytes written, not the length
        the text would have had. snprintf's count is a C `int`, negative only when formatting fails (a bug with a fixed
        format: it traps); a non-negative one converts losslessly."""
        builder = self.builder
        count = name + "_c"
        return [
            builder.let(
                count, self.lib("c", "snprintf", buffer, self.num(size, "t_usize"), self.cstr(text), *arguments)
            ),
            self.if_(self.lt(builder.use(count), builder.number(0)), self.trap()),
            builder.let(name, self.num(size - 1, "t_usize")),
            self.if_(
                self.lt(builder.use(count), builder.number(size)),
                self.set(builder.use(name), self.numc(builder.use(count), "t_usize")),
            ),
        ]

    def ref(self, value, name):
        """The reference `value` borrowed shared, as the type binding `<name>_ref` (lifetimes.atz's borrow type): bind
        it to hold the borrow."""
        return self.builder.module_builder.as_(value, self.lo(name + "_ref"))

    def mut(self, value, name):
        """The reference `value` borrowed mutably, as the type binding `<name>_mut`."""
        return self.builder.module_builder.as_(value, self.lo(name + "_mut"))

    def to_f64(self, value):
        """An integer value converted to f64."""
        return self.m(value, "to_float", self.lo("t_f64"))

    def trunc(self, value):
        """An f64 truncated toward zero to i32."""
        return self.m(value, "trunc", self.lo("t_i32"))

    def floor(self, value):
        """libm's `floor` (libc-hosted.atz bound as `libc`), as the other f64 functions."""
        return self.lib("libc", "floor", value)

    def ceil(self, value):
        return self.lib("libc", "ceil", value)

    def sqrt(self, value):
        return self.lib("libc", "sqrt", value)

    def fabs(self, value):
        return self.lib("libc", "fabs", value)

    def fmin(self, left, right):
        return self.lib("libc", "fmin", left, right)

    def fmax(self, left, right):
        return self.lib("libc", "fmax", left, right)

    def trap(self):
        """The trap statement."""
        return self.builder.call(self.lof("llvm", "trap"), self.builder.tuple())

    def null(self, type_name="t_pointer_void"):
        """The null pointer of the pointer type binding `type_name`."""
        return self.null_of_type(self.lo(type_name))

    def val(self, value, type_name):
        """`value` (a place read through a borrow) as a value of the plain type binding `type_name`: copied out, so a
        result leaving its block or function borrows nothing (a borrow's result is refused past its root's drop)."""
        return self.builder.module_builder.as_(value, self.lo(type_name))

    def cast(self, value, type_name):
        """The pointer `value` retagged as the pointer type binding `type_name`."""
        return self.cast_to(value, self.lo(type_name))

    def cast_to(self, value, type_expression):
        """The pointer `value` retagged as the pointer type `type_expression` (an expression at this depth)."""
        return convert(self.builder, self.lof("llvm", "ptr_cast"), value, type_expression)

    def null_of_type(self, type_expression):
        """The null pointer of the pointer type `type_expression` (an expression at this depth)."""
        return convert(self.builder, self.lof("llvm", "int_to_ptr"), self.num(0, "t_isize"), type_expression)

    def fn_ptr(self, function):
        """The module-level function `function` as a `ptr(void)` (a C callback)."""
        return convert(self.builder, self.lof("llvm", "fn_to_ptr"), self.lo(function), self.lo("t_pointer_void"))

    def fn_of(self, pointer, function_type):
        """The function pointer `pointer` as the function type binding `function_type` (callable: an indirect call)."""
        return convert(self.builder, self.lof("llvm", "ptr_to_fn"), pointer, self.lo(function_type))

    def to_int(self, pointer):
        """A pointer's address (`isize`)."""
        return convert(self.builder, self.lof("llvm", "ptr_to_int"), pointer, self.lo("t_isize"))

    def sizeof(self, pointer_type_expression):
        """The byte size (`usize`) of the pointee of the pointer type `pointer_type_expression` (an expression at this
        depth): the address one element past a null pointer."""
        return self.numc(
            self.to_int(self.add(self.null_of_type(pointer_type_expression), self.builder.number(1))), "t_usize"
        )

    def wrap(self, value, type_name):
        """`value` wrapped (truncated or extended) to the integer type binding `type_name`."""
        return self.builder.call(self.builder.field(value, "wrap"), self.lo(type_name))

    def numc(self, value, type_name):
        """The C numeric conversion of `value` to the type binding `type_name`."""
        return convert(self.builder, self.lof("llvm", "num_cast"), value, self.lo(type_name))

    def at(self, pointer, index=0):
        """The place of element `index` after the typed pointer `pointer`."""
        builder = self.builder
        if isinstance(index, int):
            index = builder.number(index)
        return target_mb.pointer_at(builder, pointer, index)

    def fld(self, pointer, *names):
        """The place of field `names[0]` of the struct `pointer` points at, then on through each further field."""
        place = self.at(pointer)
        for name in names:
            place = self.builder.field(place, name)
        return place

    def set(self, place, value):
        return self.builder.module_builder.set(place, value)

    def add(self, left, right):
        return self.builder.module_builder.operator_add(left, right)

    def sub(self, left, right):
        return self.builder.module_builder.operator_sub(left, right)

    def mul(self, left, right):
        return self.builder.module_builder.operator_mul(left, right)

    def div(self, left, right):
        return self.builder.module_builder.operator_div(left, right)

    def rem(self, left, right):
        return self.builder.module_builder.operator_mod(left, right)

    def lt(self, left, right):
        return self.builder.module_builder.operator_lt(left, right)

    def le(self, left, right):
        return self.builder.module_builder.operator_le(left, right)

    def gt(self, left, right):
        return self.builder.module_builder.operator_gt(left, right)

    def ge(self, left, right):
        return self.builder.module_builder.operator_ge(left, right)

    def eq(self, left, right):
        return self.builder.equal(left, right)

    def ne(self, left, right):
        return self.builder.not_(self.builder.equal(left, right))

    def is_null(self, pointer):
        return self.builder.equal(self.to_int(pointer), self.builder.number(0))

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

    def if_(self, condition, *then):
        return self.builder.if_only(condition, self.builder.sequence(*then))

    def if_else(self, condition, then, else_):
        return self.builder.if_else(condition, then, else_)

    def some(self, option, value):
        """`some(value)` of the option types bound as `option` (option.type's, or webidl.handle's: `{some, none}`)."""
        return self.builder.call(self.lof(option, "some"), value)

    def none(self, option):
        """`none` of the option types bound as `option`."""
        return self.builder.call(self.lof(option, "none"), self.builder.tuple())

    def ret(self, value=None):
        """Leaves the dependency body (labeled `fn`), yielding `value` when given."""
        builder = self.builder
        if value is None:
            return builder.module_builder.return_label("fn")
        return builder.module_builder.return_to("fn", value)

    def m(self, value, method, *arguments):
        """A method call on a value: `value.method(arguments)`; no arguments pass `()`."""
        builder = self.builder
        return builder.call(
            builder.field(value, method), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def for_(self, variable, start, end, label, *body):
        """`variable` from `start` (a Python int: an i32, or an expression) up to (not including) `end`, stepping 1;
        `brk`/`cont` with `label`."""
        builder = self.builder
        return builder.sequence(
            builder.let(variable, self.num(start, "t_i32") if isinstance(start, int) else start),
            builder.module_builder.labeled(
                label,
                builder.module_builder.loop(
                    builder.sequence(
                        self.if_(self.ge(builder.use(variable), end), self.brk(label)),
                        builder.module_builder.labeled(label + "_c", builder.sequence(*body)),
                        builder.module_builder.set(
                            builder.use(variable), self.add(builder.use(variable), builder.number(1))
                        ),
                    )
                ),
            ),
        )

    def neg(self, operand):
        return self.builder.module_builder.operator_neg(operand)

    def not_(self, operand):
        return self.builder.not_(operand)

    def and_(self, left, right):
        """Both conditions (i1); `right` is evaluated only when `left` holds. On integers: the bitwise and."""
        return self.builder.module_builder.operator_and(left, right)

    def or_(self, left, right):
        """Either condition (i1); `right` is evaluated only when `left` fails. On integers: the bitwise or."""
        return self.builder.module_builder.operator_or(left, right)

    def shl(self, left, right):
        return self.builder.module_builder.operator_shl(left, right)

    def shr(self, left, right):
        return self.builder.module_builder.operator_shr(left, right)

    def ushr(self, left, right):
        return self.builder.module_builder.operator_ushr(left, right)


def library(builder, statements, type_exports, exports):
    """A library module: its statements `statements`, returning `type_exports` by name and the dependencies `exports` as
    function values. Every dependency it made whose body failed fails the module (`llvm.deps_check`), used or not."""
    return statements + [
        builder.call(builder.field(builder.use("llvm"), "deps_check"), builder.tuple()),
        builder.return_(
            builder.record(
                *[entry(n, builder.use(n)) for n in type_exports], *[entry(n, builder.use(n)) for n in exports]
            )
        ),
    ]
