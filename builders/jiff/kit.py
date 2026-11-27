"""What every jiff kit shares: the record of ops a function body's const function call takes (core.ops), built from
a kit's `Body`, which gives each op's value where the body is staged:

    primitive(primitive)the target type of an abstract prim or a kit type (`text`, `sink`)
    struct(name)        a struct's type
    ref_type(ty)        the type of a borrow of `ty` (spec.ref_; where memory is managed, `ty`'s own)
    shared_type(name)   the counted type of the struct `name` (spec.shared_; where memory is managed, the struct's)
    option(ty)          the option of `ty`'s op value (its `some` and `none` constructors); option_type(ty) its type
    list_type(ty)       the list type of `ty` (the dynamic kit's: spec.list_)
    union(name)         a union's op value, `{type, <variant constructor>...}` (an enum `enum_<enum>`, the error union
                        `error` or a result union `result_<ty>`)
    function(name)      a function's value
    text_constant(value)the kit `text` of the text constant `value` (core.Context.text_constant)
    param(name)         a parameter of the function the body belongs to
    core(area)          the core module of the area (core.file_of)"""

from ..source_builder import entry
from . import core, spec, table


def nodes(expression):
    """The expression nodes of `expression` (a node is a dict with an `id`)."""
    if isinstance(expression, dict):
        return ("id" in expression) + sum(nodes(value) for value in expression.values())
    if isinstance(expression, list):
        return sum(nodes(value) for value in expression)
    return 0


def names_used(expression):
    """The names `expression` reads (its `scope_use`s of literal names)."""
    out = set()
    if isinstance(expression, dict):
        variant = expression.get("variant", {})
        if "scope_use" in variant and "str" in variant["scope_use"]["variant"].get("literal", {}):
            out.add(variant["scope_use"]["variant"]["literal"]["str"])
        for value in expression.values():
            out |= names_used(value)
    elif isinstance(expression, list):
        for value in expression:
            out |= names_used(value)
    return out


def name_bound(statement):
    """The name the statement `statement` binds (a `let`), or None."""
    variant = statement["variant"]
    if "bind" not in variant:
        return None
    return variant["bind"]["name"]["variant"]["literal"]["str"]


def exported(function):
    """Whether a kit exports the function `f`: all but its own sink functions."""
    return not (spec.is_kit_function(function) and spec.is_printer(function))


def public(function):
    """Whether the function `f`'s exported form converts: it takes a `text`, or prints."""
    return spec.is_printer(function) or any(type_ == "text" for _, type_ in function.parameters)


def function_type(builder, library, parameter_types, return_type):
    """The function type over the parameter types `params` returning `ret`, by the target library bound as `library`'s
    `fn` (llvm `library`, js `js`)."""
    return builder.call(
        builder.field(builder.use(library), "function"),
        builder.record(entry("parameters", builder.tuple(*parameter_types)), entry("return_type", return_type)),
    )


def printer_result(builder, union, call, text):
    """A fallible printer's exported result (spec.PRINTER_RESULT, the op value `union()`) of its `call`: `ok` with
    the printed `text` (evaluated once the call succeeded), else the call's error."""

    def result(variant, value):
        return builder.module_builder.as_(
            builder.call(builder.field(union(), variant), value), builder.field(union(), "type")
        )

    return builder.match_of(
        call,
        "__printed",
        None,
        builder.entry("ok", result("ok", text)),
        builder.entry("err", result("err", builder.use("__printed"))),
    )


# A `tzdb`'s index (tzdb_module.flat_lets): `TZDB_STRIDE` entries per name, its name's start and end in the names'
# bytes (from `TZDB_NAME`), then its TZif data's in the data's (from `TZDB_TZIF`).
TZDB_STRIDE = 4
TZDB_NAME = 0
TZDB_TZIF = 2


def tzdb_entry(builder, index, offset, number):
    """The position in a `tzdb`'s index of the name `i`'s entry `k` (`i`: the target's index expression; `num(n)`
    the target's int constant `n`)."""
    return builder.module_builder.operator_add(
        builder.module_builder.operator_mul(index, number(TZDB_STRIDE)), number(offset)
    )


def type_of(body, type_):
    """The target type of the type reference `ty`."""
    if spec.is_primitive(type_) or spec.is_kit_type(type_):
        return body.primitive(type_)
    if spec.is_ref(type_):
        return body.ref_type(spec.ref_inner(type_))
    if spec.is_shared(type_):
        return body.shared_type(spec.shared_inner(type_))
    if spec.is_option(type_):
        return body.option_type(spec.option_inner(type_))
    if spec.is_list(type_):
        return body.list_type(spec.list_inner(type_))
    if spec.is_enum(type_):
        return body.enum_type(type_)
    return body.struct(type_)


def operation_value(builder, body, function, name):
    if name.startswith("type_"):
        return body.primitive(name[len("type_") :])
    if name.startswith("struct_"):
        return body.struct(name[len("struct_") :])
    if name.startswith("reference_type_"):
        return body.ref_type(name[len("reference_type_") :])
    if name == core.ERROR_OPERATION or name.startswith("result_") or name.startswith("enum_"):
        return body.union(name)
    if name.startswith("option_constructors_"):
        return body.option(name[len("option_constructors_") :])
    if name.startswith("option_type_"):
        return body.option_type(name[len("option_type_") :])
    if name.startswith("list_type_"):
        return body.list_type(name[len("list_type_") :])
    if name.startswith("function_"):
        return body.function(name[len("function_") :])
    if core.is_text_operation(name):
        return body.text_constant(core.text_of_operation(name))
    assert name in [name for name, _ in function.parameters], (function.name, name)
    return body.parameter(name)


def core_call(builder, body, function, representation):
    """The call of `f`'s const function in its area's core module for the i128 representation `repr` (the kit's):
    the function's body, staged here (a kit function has none: the kit writes its body)."""
    assert not spec.is_kit_function(function), function.name
    operations = [
        builder.entry(name, operation_value(builder, body, function, name))
        for name in core.operations(function, representation)
    ]
    return builder.call(
        builder.field(body.core(spec.area_of(function)), core.export_name(function, representation)),
        builder.record(*operations),
    )


def enums(kit):
    """(name, [(variant, payload ty or None)]) of every enum's union (`enum_<enum>`) on the kit `kit`."""
    return [
        ("enum_" + enum.name, [(variant, enum.payloads[variant]) for variant in enum.variants])
        for enum in spec.enums_for(kit)
    ]


def enums_by_name(kit):
    """{enum name: [(variant, payload ty or None)]} on the kit `kit`."""
    return {enum.name: [(variant, enum.payloads[variant]) for variant in enum.variants] for enum in spec.enums_for(kit)}


# The payload of the target's string type (a public form's: each kit's `_union` makes it), in `unions`.
STRING = "__string"


def unions(kit):
    """(name, [(variant, payload ty or None)]) of the unions made after the structs on the kit `kit`: the error
    union `error`, then the result unions, then the result union of the fallible printers' public forms
    (spec.PRINTER_RESULT, whose `ok` is the target's string: `STRING`) when the kit builds one."""
    out = [("error", [(variant.name, variant.payload) for variant in spec.errors_for(kit)])]
    for type_ in spec.results_for(kit):
        out.append((spec.result_name(type_), [("ok", type_), ("err", "error")]))
    if spec.fallible_printers(kit):
        out.append((spec.PRINTER_RESULT, [("ok", STRING), ("err", "error")]))
    return out


def core_imports(builder, kit):
    """The bindings `jiff_<area>` of the core module of every area the kit `kit` builds."""
    return [
        builder.let("jiff_" + area, builder.import_local("jiff_" + area, core.file_of(area)))
        for area in table.AREAS
        if kit in table.kits_of(area)
    ]


def managed_bodies(builder, return_, struct, parameter):
    """{kit function: body} of the buffer and handle kit functions (spec.BUFFER_TYPES, spec.handle) where memory is
    managed (dynamic, js): a buffer is its text or bytes and a counted struct the struct, so each is the identity, but
    a handle's view, which makes the view struct of the owned one's fields (or yields its one field). `ret(x)`: the
    body returning `x`; `struct(name)`: the struct's type there; `param(name)`: a parameter."""
    read_parameter = parameter
    out = {
        "text_buffer_of": lambda: return_(read_parameter("text")),
        "text_buffer_text": lambda: return_(read_parameter("buffer")),
        "bytes_buffer_of": lambda: return_(read_parameter("bytes")),
        "bytes_buffer_bytes": lambda: return_(read_parameter("buffer")),
    }
    for handle in spec.HANDLES.values():
        out[handle.name + "_new"] = lambda: return_(read_parameter("value"))
        out[handle.name + "_clone"] = lambda: return_(read_parameter("handle"))
        if handle.field is not None:
            out[handle.name + "_view"] = lambda handle=handle: return_(
                builder.field(read_parameter("handle"), handle.field)
            )
        else:
            out[handle.name + "_view"] = lambda handle=handle: return_(
                builder.module_builder.as_(
                    builder.record(
                        *[
                            entry(name, builder.field(read_parameter("handle"), name))
                            for name, _ in spec.struct_named(handle.owned).fields
                        ]
                    ),
                    struct(handle.view),
                )
            )
    return out


class BoundTypes:
    """Types bound once each (`<prefix><i>`), by a key naming them (a function's parameter and return types): `lets`
    binds them, before their first use."""

    def __init__(self, builder, prefix):
        self.builder = builder
        self.prefix = prefix
        self._names = {}
        self.lets = []

    def type_of(self, key, make):
        """The type of the key `key`, `make()` making it first."""
        if key not in self._names:
            self._names[key] = self.prefix + str(len(self._names))
            self.lets.append(self.builder.let(self._names[key], make()))
        return self.builder.use(self._names[key])


def function_dependency(builder, statements, library_function, bind, name, parameter_names, type_, code):
    """Appends to `statements` the target function `name` of the type `type_` over the parameters `parameter_names`,
    bound as `bind`: declared, then given the staged body `code`, through the target library's
    `library_function(name)` (`function_declare`/`function_implementation`)."""
    declared = builder.record(
        entry("name", builder.string(name)),
        entry("parameters", builder.tuple(*[builder.string(parameter) for parameter in parameter_names])),
        entry("type", type_),
    )
    statements.append(builder.let(bind, builder.call(library_function("function_declare"), declared)))
    statements.append(
        builder.let(
            bind,
            builder.call(
                library_function("function_implementation"),
                builder.record(entry("dependency", builder.use(bind)), entry("body", builder.stage(code))),
            ),
        )
    )
