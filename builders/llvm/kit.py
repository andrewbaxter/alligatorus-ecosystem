"""Shorthand for llvm code, all at one staging depth: a module-level name (a type, a dependency, an extern, a C
string) is reached from a staged body by lowering it once (`Kit.lower_use`). Library modules bind their types and
dependencies at their top level and export them (`library`); app modules build at their top level
too. Heap structs are reached through typed pointers (`Kit.field` on a `ptr(struct)`), opaque memory is `ptr(void)`
retagged with `Kit.cast`."""

from .. import target_builder

from .app import lifetime_function_dependencies
from ..source_builder import entry
from ..target_builder import convert, library_function_dependency
from .extern import bind_types, llvm_field_accessor


def _coroutine_fields(builder, function_type):
    """The coroutine record's fields, its functions typed `function_type()` (a fresh type expression each)."""
    return [
        entry("frame_type", builder.module_builder.eval_type()),
        *[entry(name, function_type()) for name in ["init", "resume", "destroy", "result", "await", "call", "new"]],
        entry("type", builder.module_builder.eval_type()),
        entry("throws", builder.module_builder.types_bool()),
        entry("returns", builder.module_builder.types_bool()),
        entry("parameters", builder.list_type(builder.module_builder.eval_type())),
        entry("return_type", builder.module_builder.eval_type()),
        entry("loc", target_builder.loc_type(builder)),
    ]


def coroutine_record_type(builder):
    """The host record type of a coroutine (`llvm.coroutine_function`/`coroutine_dependency` results, coroutine.py's
    `coroutine_result_type` field for field; its functions `eval_value`s): what host functions taking a coroutine
    declare (executor_uv's `task`, good_ormning_pg_uv's `migration`)."""
    return builder.record(*_coroutine_fields(builder, builder.module_builder.eval_value))


def coroutine_record_constant_type(builder):
    """The host type of a coroutine record a constant function yielded (lowered into its result: the functions are
    `types.lower_empty`), as a host function's parameter."""
    return builder.record(*_coroutine_fields(builder, builder.module_builder.types_lower_empty))


class Kit:
    """`depth`: how many stages below the module the staged code is (1: a body at module level; 2: a body staged in a
    host function's body, whose own locals are `host(name)`)."""

    def __init__(self, builder, depth=1):
        self.builder = builder
        self.depth = depth

    def lowered(self, expr, depth=None):
        return target_builder.lower_times(self.builder, expr, self.depth if depth is None else depth)

    def host(self, name):
        """A local of the host function the staged code is in (`depth` 2)."""
        return self.lowered(self.builder.use(name), self.depth - 1)

    # --- module-level (host) ---

    def bind(self, out):
        """Binds `llvm` and the primitive types (extern.PRIMITIVES, `bind_types`) into `out`."""
        builder = self.builder
        out.append(builder.let("llvm", builder.import_local("llvm", "llvm_ir_22.atz")))
        bind_types(builder, out, llvm_field_accessor(builder))
        # the boolean: the 1-bit integer comparisons yield and `if` reads
        out.append(builder.let("type_bool", builder.use("type_i1")))

    def llvm(self, name):
        return self.builder.field(self.builder.use("llvm"), name)

    def pointer_type(self, to):
        """The pointer type to the type binding `to`."""
        return self.builder.call(self.llvm("pointer"), self.builder.use(to))

    def function_type(self, parameters, result):
        """A function type from type binding names (`type_i32`, ...)."""
        builder = self.builder
        return builder.call(
            self.llvm("function"),
            builder.record(
                entry("parameters", builder.tuple(*[builder.use(name) for name in parameters])),
                entry("return_type", builder.use(result)),
            ),
        )

    def struct_type(self, name, fields):
        """A named struct type of `(key, type binding)` fields."""
        builder = self.builder
        field_types = [
            builder.call(
                self.llvm("field"),
                builder.record(entry("key", builder.string(key)), entry("type", builder.use(type_name))),
            )
            for key, type_name in fields
        ]
        return builder.call(
            self.llvm("struct"),
            builder.record(entry("name", builder.string(name)), entry("fields", builder.tuple(*field_types))),
        )

    def dependency(self, out, name, parameters, parameter_types, result, *statements):
        """A function dependency `name` (bound under that name in `out`), defined in the module that uses it: its
        parameters (names and type bindings), its result type binding and its body, labeled `function` (`result`
        leaves it).
        """
        builder = self.builder
        library_function_dependency(
            builder,
            out,
            "llvm",
            name,
            parameters,
            self.function_type(parameter_types, result),
            self.function_body(statements),
        )

    def function_body(self, statements):
        """A function body labeled `function`: the statements' sequence, or the one statement when it is a sequence
        itself (a `return` leaves the innermost block, so its `return` is the function's)."""
        builder = self.builder
        if len(statements) == 1:
            ((kind, _),) = statements[0]["variant"].items()
            if kind == "seq":
                return builder.module_builder.labeled("function", statements[0])
        return builder.module_builder.labeled("function", builder.sequence(*statements))

    def lifetime_dependency(self, out, name, parameters, parameter_types, result, *statements):
        """A dependency `name` whose borrows have lifetimes (lifetimes.atz, imported as `lifetimes`): each borrow
        parameter type an input at its own level, a borrow result type its output (the level after them), which the
        body can only reach from a borrowed parameter; a call's result keeps the borrowed arguments borrowed while it
        is held. Binds `<name>_p<i>`, `<name>_ret` (the types) and `<name>_dep` (the function) beside `name` (the
        callable): `app.lifetime_function_dependencies`."""
        builder = self.builder
        out.extend(
            lifetime_function_dependencies(
                builder,
                builder.use("llvm"),
                builder.use("lifetimes"),
                name,
                parameters,
                parameter_types,
                result,
                self.function_body(statements),
            )
        )

    def tuple_type(self, names):
        """A tuple type over type binding names (`type_f64`, ...)."""
        builder = self.builder
        return builder.call(self.llvm("tuple"), builder.tuple(*[builder.use(name) for name in names]))

    def record_type(self, fields):
        """A value record type of `(key, type binding)` fields."""
        builder = self.builder
        return builder.call(
            self.llvm("record"),
            builder.record(*[entry(field_name, builder.use(type_name)) for field_name, type_name in fields]),
        )

    def atomic(self, out, name, kind, parameters, result, operation="", ordering="seq_cst", failure=""):
        """An atomic callable `name` (`llvm.atomic_function`) of `kind` (`load`, `store`, `rmw`, `cmpxchg`, `fence`)
        over the parameter type bindings `parameters` and the result type binding `result`; `operation` the rmw
        operation, `ordering` the memory ordering (`failure` a cmpxchg's on failure)."""
        builder = self.builder
        out.append(
            builder.let(
                name,
                builder.call(
                    self.llvm("atomic_function"),
                    builder.record(
                        entry("kind", builder.string(kind)),
                        entry("op", builder.string(operation)),
                        entry("ordering", builder.string(ordering)),
                        entry("failure", builder.string(failure)),
                        entry("type", self.function_type(parameters, result)),
                    ),
                ),
            )
        )

    def global_zeroed(self, out, name, type_name):
        """A zeroed global of the type binding `type_name`, a dependency bound under `name` (`global_pointer(name)` its
        address)."""
        builder = self.builder
        out.append(
            builder.let(
                name,
                builder.call(
                    self.llvm("allocation_dependency"),
                    builder.record(entry("name", builder.string(name)), entry("type", builder.use(type_name))),
                ),
            )
        )

    def text(self, out, name, text):
        """A NUL-terminated constant, a dependency bound under `name` (`c_string(name)` its `ptr(u8)`)."""
        builder = self.builder
        out.append(
            builder.let(
                name,
                builder.call(
                    self.llvm("c_string_dependency"),
                    builder.record(entry("name", builder.string(name)), entry("text", builder.string(text))),
                ),
            )
        )

    # --- staged (target code) ---

    def lower_use(self, name):
        return self.lowered(self.builder.use(name))

    def lower_field(self, base, name):
        return self.lowered(self.builder.field(self.builder.use(base), name))

    def call(self, function, *arguments):
        """A call of the module-level callable `function` (an extern, a dependency)."""
        builder = self.builder
        return builder.call(
            self.lower_use(function), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def library_call(self, library, function, *arguments):
        """A call of the callable `function` of the imported module `library`."""
        builder = self.builder
        return builder.call(
            self.lower_field(library, function), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def global_pointer(self, name):
        """The address of the global dependency `name`."""
        return self.builder.call(self.lower_use(name), self.builder.tuple())

    def c_string(self, name):
        """The `ptr(u8)` of the text dependency `name`."""
        builder = self.builder
        return builder.module_builder.field(builder.call(self.lower_use(name), builder.tuple()), builder.number(0))

    def number(self, value, type_name):
        """`value` (a Python number or an expression) as the type binding `type_name`; an int past what a literal holds
        exactly (`target_builder.LITERAL_MAX`) is built from two halves (`target_builder.integer_constant`)."""
        builder = self.builder
        if isinstance(value, int):
            return target_builder.integer_constant(builder, value, lambda: self.lower_use(type_name))
        if isinstance(value, float):
            value = builder.number(value)
        return builder.module_builder.as_(value, self.lower_use(type_name))

    def i32(self, value):
        return self.number(value, "type_i32")

    def f64(self, value):
        return self.number(value, "type_f64")

    def boolean(self, value):
        """A boolean constant (i1: what comparisons yield and `if` reads)."""
        builder = self.builder
        return builder.module_builder.as_(builder.boolean(value), self.lower_use("type_bool"))

    def make(self, type_name, **fields):
        """A record literal of the record type bound as `type_name`, its fields by keyword."""
        builder = self.builder
        return builder.module_builder.as_(
            builder.record(*[entry(field_name, value) for field_name, value in fields.items()]),
            self.lower_use(type_name),
        )

    def string_of(self, pointer, length):
        """A `str` (slice_llvm.atz's `slice(u8)`, its constructing type bound as `string_of`) over `pointer` (a
        `pointer(u8)`) and `length` (usize)."""
        builder = self.builder
        return builder.module_builder.as_(builder.tuple(pointer, length), self.lower_use("string_of"))

    def string_constant(self, name):
        """The text dependency `name` as a `str`."""
        return self.string_of(self.c_string(name), self.c_string_length(name))

    def c_string_length(self, name):
        """The byte length (a number constant: it takes the type it meets) of the text dependency `name`."""
        builder = self.builder
        return builder.module_builder.field(builder.call(self.lower_use(name), builder.tuple()), builder.number(1))

    def bytes_string(self, buffer):
        """A `bytes` buffer's contents as a `str` (the vec's slice: the same slice type)."""
        builder = self.builder
        return builder.call(builder.field(buffer, "slice"), builder.tuple())

    def string_arguments(self, string):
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
                count,
                self.library_call(
                    "libc", "snprintf", buffer, self.number(size, "type_usize"), self.c_string(text), *arguments
                ),
            ),
            self.if_(self.less(builder.use(count), builder.number(0)), self.trap()),
            builder.let(name, self.number(size - 1, "type_usize")),
            self.if_(
                self.less(builder.use(count), builder.number(size)),
                self.set(builder.use(name), self.numeric_cast(builder.use(count), "type_usize")),
            ),
        ]

    def ref(self, value, name):
        """The reference `value` borrowed shared, as the type binding `<name>_ref` (lifetimes.atz's borrow type): bind
        it to hold the borrow."""
        return self.builder.module_builder.as_(value, self.lower_use(name + "_ref"))

    def mut(self, value, name):
        """The reference `value` borrowed mutably, as the type binding `<name>_mut`."""
        return self.builder.module_builder.as_(value, self.lower_use(name + "_mut"))

    def to_f64(self, value):
        """An integer value converted to f64."""
        return self.call_method(value, "to_float", self.lower_use("type_f64"))

    def truncate(self, value):
        """An f64 truncated toward zero to i32."""
        return self.call_method(value, "trunc", self.lower_use("type_i32"))

    def floor(self, value):
        """libm's `floor` (libc_hosted.atz bound as `libc`), as the other f64 functions."""
        return self.library_call("libc", "floor", value)

    def ceil(self, value):
        return self.library_call("libc", "ceil", value)

    def sqrt(self, value):
        return self.library_call("libc", "sqrt", value)

    def fabs(self, value):
        return self.library_call("libc", "fabs", value)

    def fmin(self, left, right):
        return self.library_call("libc", "fmin", left, right)

    def fmax(self, left, right):
        return self.library_call("libc", "fmax", left, right)

    def trap(self):
        """The trap statement."""
        return self.builder.call(self.lower_field("llvm", "trap"), self.builder.tuple())

    def null(self, type_name="type_pointer_void"):
        """The null pointer of the pointer type binding `type_name`."""
        return self.null_of_type(self.lower_use(type_name))

    def value_copy(self, value, type_name):
        """`value` (a place read through a borrow) as a value of the plain type binding `type_name`: copied out, so a
        result leaving its block or function borrows nothing (a borrow's result is refused past its root's drop)."""
        return self.builder.module_builder.as_(value, self.lower_use(type_name))

    def cast(self, value, type_name):
        """The pointer `value` retagged as the pointer type binding `type_name`."""
        return self.cast_to(value, self.lower_use(type_name))

    def cast_to(self, value, type_expression):
        """The pointer `value` retagged as the pointer type `type_expression` (an expression at this depth)."""
        return convert(self.builder, self.lower_field("llvm", "pointer_cast"), value, type_expression)

    def null_of_type(self, type_expression):
        """The null pointer of the pointer type `type_expression` (an expression at this depth)."""
        return convert(
            self.builder, self.lower_field("llvm", "integer_to_pointer"), self.number(0, "type_isize"), type_expression
        )

    def function_pointer(self, function):
        """The module-level function `function` as a `ptr(void)` (a C callback)."""
        return convert(
            self.builder,
            self.lower_field("llvm", "function_to_pointer"),
            self.lower_use(function),
            self.lower_use("type_pointer_void"),
        )

    def function_of(self, pointer, function_type):
        """The function pointer `pointer` as the function type binding `function_type` (callable: an indirect call)."""
        return convert(
            self.builder, self.lower_field("llvm", "pointer_to_function"), pointer, self.lower_use(function_type)
        )

    def to_integer(self, pointer):
        """A pointer's address (`isize`)."""
        return convert(
            self.builder, self.lower_field("llvm", "pointer_to_integer"), pointer, self.lower_use("type_isize")
        )

    def size_of(self, pointer_type_expression):
        """The byte size (`usize`) of the pointee of the pointer type `pointer_type_expression` (an expression at this
        depth): the address one element past a null pointer."""
        return self.numeric_cast(
            self.to_integer(self.add(self.null_of_type(pointer_type_expression), self.builder.number(1))), "type_usize"
        )

    def wrap(self, value, type_name):
        """`value` wrapped (truncated or extended) to the integer type binding `type_name`."""
        return self.builder.call(self.builder.field(value, "wrap"), self.lower_use(type_name))

    def numeric_cast(self, value, type_name):
        """The C numeric conversion of `value` to the type binding `type_name`."""
        return convert(self.builder, self.lower_field("llvm", "numeric_cast"), value, self.lower_use(type_name))

    def at(self, pointer, index=0):
        """The place of element `index` after the typed pointer `pointer`."""
        builder = self.builder
        if isinstance(index, int):
            index = builder.number(index)
        return target_builder.pointer_at(builder, pointer, index)

    def field(self, pointer, *names):
        """The place of field `names[0]` of the struct `pointer` points at, then on through each further field."""
        place = self.at(pointer)
        for name in names:
            place = self.builder.field(place, name)
        return place

    def set(self, place, value):
        return self.builder.module_builder.set(place, value)

    def add(self, left, right):
        return self.builder.module_builder.operator_add(left, right)

    def subtract(self, left, right):
        return self.builder.module_builder.operator_sub(left, right)

    def multiply(self, left, right):
        return self.builder.module_builder.operator_mul(left, right)

    def divide(self, left, right):
        return self.builder.module_builder.operator_div(left, right)

    def remainder(self, left, right):
        return self.builder.module_builder.operator_mod(left, right)

    def less(self, left, right):
        return self.builder.module_builder.operator_lt(left, right)

    def less_equal(self, left, right):
        return self.builder.module_builder.operator_le(left, right)

    def greater(self, left, right):
        return self.builder.module_builder.operator_gt(left, right)

    def greater_equal(self, left, right):
        return self.builder.module_builder.operator_ge(left, right)

    def equal(self, left, right):
        return self.builder.equal(left, right)

    def not_equal(self, left, right):
        return self.builder.not_(self.builder.equal(left, right))

    def is_null(self, pointer):
        return self.builder.equal(self.to_integer(pointer), self.builder.number(0))

    def loop(self, label, *body):
        """An endless loop, left by `break_(label)`; `continue_(label)` goes to the next round."""
        builder = self.builder
        return builder.module_builder.labeled(
            label, builder.module_builder.loop(builder.module_builder.labeled(label + "_c", builder.sequence(*body)))
        )

    def break_(self, label):
        return self.builder.module_builder.return_label(label)

    def continue_(self, label):
        return self.builder.module_builder.return_label(label + "_c")

    def if_(self, condition, *then):
        return self.builder.if_only(condition, self.builder.sequence(*then))

    def if_else(self, condition, then, else_):
        return self.builder.if_else(condition, then, else_)

    def some(self, option, value):
        """`some(value)` of the option types bound as `option` (option.type's, or webidl.handle's: `{some, none}`)."""
        return self.builder.call(self.lower_field(option, "some"), value)

    def none(self, option):
        """`none` of the option types bound as `option`."""
        return self.builder.call(self.lower_field(option, "none"), self.builder.tuple())

    def return_(self, value=None):
        """Leaves the dependency body (labeled `function`), yielding `value` when given."""
        builder = self.builder
        if value is None:
            return builder.module_builder.return_label("function")
        return builder.module_builder.return_to("function", value)

    def call_method(self, value, method, *arguments):
        """A method call on a value: `value.method(arguments)`; no arguments pass `()`."""
        builder = self.builder
        return builder.call(
            builder.field(value, method), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
        )

    def for_(self, variable, start, end, label, *body):
        """`variable` from `start` (a Python int: an i32, or an expression) up to (not including) `end`, stepping 1;
        `break_`/`continue_` with `label`."""
        builder = self.builder
        return builder.sequence(
            builder.let(variable, self.number(start, "type_i32") if isinstance(start, int) else start),
            builder.module_builder.labeled(
                label,
                builder.module_builder.loop(
                    builder.sequence(
                        self.if_(self.greater_equal(builder.use(variable), end), self.break_(label)),
                        builder.module_builder.labeled(label + "_c", builder.sequence(*body)),
                        builder.module_builder.set(
                            builder.use(variable), self.add(builder.use(variable), builder.number(1))
                        ),
                    )
                ),
            ),
        )

    def negate(self, operand):
        return self.builder.module_builder.operator_neg(operand)

    def not_(self, operand):
        return self.builder.not_(operand)

    def and_(self, left, right):
        """Both conditions (i1); `right` is evaluated only when `left` holds. On integers: the bitwise and."""
        return self.builder.module_builder.operator_and(left, right)

    def or_(self, left, right):
        """Either condition (i1); `right` is evaluated only when `left` fails. On integers: the bitwise or."""
        return self.builder.module_builder.operator_or(left, right)

    def shift_left(self, left, right):
        return self.builder.module_builder.operator_shl(left, right)

    def shift_right(self, left, right):
        return self.builder.module_builder.operator_shr(left, right)

    def shift_right_unsigned(self, left, right):
        return self.builder.module_builder.operator_ushr(left, right)


def library(builder, statements, type_exports, exports):
    """A library module: its statements `statements`, returning `type_exports` by name and the dependencies `exports` as
    function values. Every dependency it made whose body failed fails the module (`llvm.dependencies_check`), used or
    not.
    """
    return statements + [
        builder.call(builder.field(builder.use("llvm"), "dependencies_check"), builder.tuple()),
        builder.return_(
            builder.record(
                *[entry(name, builder.use(name)) for name in type_exports],
                *[entry(name, builder.use(name)) for name in exports]
            )
        ),
    ]


def equal_any(builder, value, candidates, or_):
    """Whether `value` equals one of the expressions `candidates` (at least one), the comparisons joined
    by `or_(a, b)`."""
    condition = builder.equal(value, candidates[0])
    for candidate in candidates[1:]:
        condition = or_(condition, builder.equal(value, candidate))
    return condition
