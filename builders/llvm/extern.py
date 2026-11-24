"""LLVM extern declarations (C functions) and the primitive type bindings they reference."""

from ..source_builder import entry

# The primitive types every module binds as `t_<name>` (`bind_types`; with `type_pointer_void` = ptr(void),
# `type_pointer_u8` = ptr(u8)).
PRIMITIVES = ["i1", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "usize", "isize", "f32", "f64", "void"]


def llvm_field_accessor(builder):
    """Field accessor over the module-level `llvm` binding."""
    return lambda name: builder.field(builder.use("llvm"), name)


def bind_types(builder, out, llvm):
    """Binds `PRIMITIVES` and the two pointer types into `out` over the target accessor `llvm`
    (`llvm_field_accessor`)."""
    for primitive in PRIMITIVES:
        out.append(builder.let("type_" + primitive, llvm(primitive)))
    out.append(builder.let("type_pointer_void", builder.call(llvm("pointer"), builder.use("type_void"))))
    out.append(builder.let("type_pointer_u8", builder.call(llvm("pointer"), builder.use("type_u8"))))


class Extern:
    def __init__(self, name, parameters, result, variadic):
        self.name = name
        self.parameters = parameters
        self.result = result
        self.variadic = variadic

    def function_type(self, builder, llvm):
        parameter_types = []
        for parameter in self.parameters:
            parameter_types.append(builder.use("type_" + parameter))
        return builder.call(
            llvm("function_variadic" if self.variadic else "function"),
            builder.record(
                entry("parameters", builder.tuple(*parameter_types)),
                entry("return_type", builder.use("type_" + self.result)),
            ),
        )

    def declare(self, builder, extern_function, function_type, *libraries):
        library_expressions = [builder.string(library) for library in libraries]
        return builder.call(
            extern_function,
            builder.record(
                entry("name", builder.string(self.name)),
                entry("type", function_type),
                entry("libraries", builder.tuple(*library_expressions)),
            ),
        )
