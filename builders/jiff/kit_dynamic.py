"""jiff_dynamic.atz: the jiff port on the dynamic target (the one `builtins.define` builds for), so datetimes are
computed on the host at compile time.

Exports, by the spec's names (spec.py):
- every function, taking its one parameter as itself and more as a tuple
  (`date_new((2024 as short, 2 as byte, 29 as byte))`); a fallible one returns its result union;
- every struct's type (`date`, ...), a declared record: a record literal cast to it constructs one;
- every enum (`weekday`, ...): `{type, <variant>...}`, a union of payload-less variants (a constructor takes `()`);
- `error`, the error union, and `result_<ty>`, the result unions: `{type, <variant>...}`, the type and a constructor per
  variant (`ok`, `err` for a result).

The abstract prims are `byte short int long` (i8 to i64), `double` (f64) and `bool`; an i128 is the struct
`i128_limbs` (two i64 limbs: the JVM has no 128-bit integer).

Text (spec.KIT_TYPES): a `text` (and `bytes`, binary data, taken as itself by the exported functions too) is a
`list(byte)` of UTF-8 bytes (`eval.str_utf8` yields a fixed array, which no
code can make, so its bytes are copied into a list) and a `sink` the object `jiff sink` over a `list(byte)` (`push`,
`len`, `text`). The exported form of a function taking or returning a `text` takes and returns strings instead;
that of a printer has no sink parameter and returns the string it printed. A `text` result, and a `text` inside a
struct, stays a `list(byte)`: `text_to_string` converts it, returning the result union `result_text` (the string, or the
error `text_invalid_utf8` when the bytes are not UTF-8). `text_from_string` and `text_to_string` are exported; the
kit's sink functions are not."""

from . import kit, spec, tzdb_module

FILE = "jiff_dynamic.atz"
# The kit of the functions building the bundled time zone database (`BUILD_ROOTS` and their callees) alone, which
# jiff_tzdb.atz builds with: the database is the full kit's (`tzdb_bundled`), so the full kit can't build it.
FILE_BUILD = "jiff_dynamic_build.atz"
BUILD_ROOTS = ["tzdb_bundle_compile"]

# the kit's name (spec.KITS)
KIT = "dynamic"

# The JVM has no 128-bit integer: i128 is two i64 limbs (spec.REPRESENTATIONS).
REPRESENTATION = "limbs"
I128_LIMBS = "i128_limbs"

PRIMITIVES = {"i8": "byte", "i16": "short", "i32": "int", "i64": "long", "f64": "double"}

# The declared record a `tzdb` is (`Body.primitive`).
TZDB = "tzdb"


def text_type(builder):
    return builder.list_type(builder.module_builder.types_byte())


class Body:
    """Op values in a function body (one stage below the module's top, where the definitions are bound)."""

    def __init__(self, builder, parameters):
        self.builder = builder
        self.parameters = parameters

    def _lower_use(self, name):
        return self.builder.lower(self.builder.use(name))

    def primitive(self, primitive):
        if primitive in ("text", "bytes", "text_buffer", "bytes_buffer"):
            # an owned buffer (spec.BUFFER_TYPES) is the text or bytes itself: memory is managed
            return text_type(self.builder)
        if primitive == "sink":
            return self.sink()
        if primitive == "bool":
            return self.builder.module_builder.types_bool()
        if primitive == "i128":
            return self.struct(I128_LIMBS)
        if primitive == "tzdb":
            # the bundled time zone database (tzdb.py): a fieldless record, the data being the module's (`_tzdb_data`)
            return self.struct(TZDB)
        return self.builder.module_builder.builtin("types", PRIMITIVES[primitive])

    def struct(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("struct_definition_" + name), "type"))

    def ref_type(self, type_):
        """A borrow is the value (spec.ref_: memory is managed)."""
        return kit.type_of(self, type_)

    def shared_type(self, name):
        """A counted struct is the struct (spec.shared_: memory is managed)."""
        return self.struct(name)

    def sink(self):
        return self.builder.lower(self.builder.field(self.builder.use("object_definition_sink"), "type"))

    def union(self, name):
        return self._lower_use("union_" + name)

    def enum_type(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("union_definition_enum_" + name), "type"))

    def option(self, type_):
        """`types.option` of `ty`, made where it's used (an option type doesn't leave the block making it)."""
        return self.builder.call(self.builder.module_builder.types_option(), kit.type_of(self, type_))

    def option_type(self, type_):
        return self.option(type_)

    def list_type(self, type_):
        """`types.list` of `ty` (spec.list_)."""
        return self.builder.list_type(kit.type_of(self, type_))

    def function(self, name):
        return self._lower_use("function_" + name)

    def parameter(self, name):
        return self.parameters[name]()

    def text_constant(self, value):
        """The text of the string `value` (`text_from_string`, a function of the set)."""
        return self.builder.call(self._lower_use("function_text_from_string"), self.builder.string(value))

    def core(self, area):
        return self._lower_use("jiff_" + area)


class TopBody(Body):
    """Types at the module's top."""

    def __init__(self, builder):
        super().__init__(builder, {})

    def struct(self, name):
        return self.builder.field(self.builder.use("struct_definition_" + name), "type")

    def sink(self):
        return self.builder.field(self.builder.use("object_definition_sink"), "type")

    def enum_type(self, name):
        return self.builder.field(self.builder.use("union_definition_enum_" + name), "type")

    def option_type(self, type_):
        return self.builder.call(self.builder.module_builder.types_option(), kit.type_of(self, type_))


def _payload(builder, top, payload):
    if payload is None:
        return builder.tuple()
    if payload == "error":
        return builder.field(builder.use("union_definition_error"), "type")
    if payload == kit.STRING:
        return string_type(builder)
    return kit.type_of(top, payload)


def _union(builder, statements, top, name, variants):
    """The union `name` of the definition set: `union_definition_<name>` its builder, `union_<name>` its op value."""
    statements.append(
        builder.let("union_definition_" + name, builder.call_method_no_argument(builder.use("definitions"), "union"))
    )
    for variant, payload in variants:
        statements.append(
            builder.let(
                "union_variant_" + name + "_" + variant,
                builder.call_method(
                    builder.use("union_definition_" + name),
                    "variant",
                    builder.record(
                        builder.entry("tag", builder.string(variant)),
                        builder.entry("type_ref", _payload(builder, top, payload)),
                    ),
                ),
            )
        )
    statements.append(
        builder.let(
            "union_" + name,
            builder.record(
                builder.entry("type", builder.field(builder.use("union_definition_" + name), "type")),
                *[
                    builder.entry(variant, builder.use("union_variant_" + name + "_" + variant))
                    for variant, _ in variants
                ],
            ),
        )
    )


def _sink(builder, statements):
    """The sink object `object_definition_sink`: `push(b)` appends the byte `b` (an int), `len()` its length (a long),
    `text()` its bytes as a string (a printer writes UTF-8 only: its texts are UTF-8, so other bytes are a bug, a
    panic)."""
    module_builder = builder.module_builder
    items = lambda: builder.field(builder.use("inner"), "items")  # noqa: E731
    statements.append(
        builder.let("object_definition_sink", builder.define_object(builder.use("definitions"), "jiff sink"))
    )
    statements.append(
        builder.object_implementation(
            builder.use("object_definition_sink"), builder.record(builder.entry("items", text_type(builder)))
        )
    )

    def method(name, argument_type, return_type, body):
        return_option = builder.option_type_some(return_type) if return_type is not None else builder.option_type_none()
        statements.append(
            builder.method_implementation(
                builder.use("object_definition_sink"),
                name,
                argument_type,
                return_option,
                builder.module_builder.option_none_type(),
                builder.stage(body),
            )
        )

    method(
        "push",
        module_builder.types_int(),
        None,
        builder.push(items(), builder.call_method(builder.use("arg"), "wrap", module_builder.types_byte())),
    )
    method(
        "len",
        builder.tuple(),
        module_builder.types_long(),
        builder.sequence(
            builder.return_(builder.call_method(builder.field(items(), "len"), "wrap", module_builder.types_long()))
        ),
    )
    printed = builder.entry(
        "none", builder.module_builder.panic(builder.string("jiff: a printer wrote bytes that are not UTF-8"))
    )
    method(
        "text",
        builder.tuple(),
        module_builder.types_string(),
        builder.sequence(
            builder.return_(_utf8_string(builder, items(), builder.entry("some", builder.use("__string")), printed))
        ),
    )


def _utf8_string(builder, bytes_, some, none):
    """A match of the string of the bytes `bytes_` (a `list(byte)`): the arm `some` over `__string` when they are UTF-8,
    else `none`."""
    return builder.match_of(builder.call(builder.eval_builtin("str_from_utf8"), bytes_), "__string", None, some, none)


def bytes_loop(builder, label, index, end, *statements):
    """`for <index> in <index>..end`: the local `index` (bound already) counting up to `end` (an expression without
    effects, made fresh each use by the thunk `end`), `stmts` run for each."""
    module_builder = builder.module_builder
    return module_builder.labeled(
        label,
        module_builder.loop(
            builder.sequence(
                builder.if_only(
                    module_builder.operator_ge(builder.use(index), end()), module_builder.return_label(label)
                ),
                *statements,
                module_builder.set(
                    builder.use(index),
                    module_builder.operator_add(
                        builder.use(index),
                        builder.module_builder.as_(builder.number(1), builder.module_builder.types_long()),
                    ),
                ),
            )
        ),
    )


def _kit_body(builder, body, function):
    """The body of the kit function `f` (text.py): a text is a `list(byte)`, a sink a `jiff sink`."""
    module_builder = builder.module_builder
    parameter = body.parameter

    def int_(value):
        return builder.call_method(value, "wrap", module_builder.types_int())

    def long_(value):
        return builder.call_method(value, "wrap", module_builder.types_long())

    def copy_range(parameter_name):
        return builder.sequence(
            builder.let("out", builder.list_new(module_builder.types_byte())),
            builder.let("i", parameter("start")),
            bytes_loop(
                builder,
                "sub",
                "i",
                lambda: parameter("end"),
                builder.push(
                    builder.use("out"), builder.call_method(parameter(parameter_name), "get", int_(builder.use("i")))
                ),
            ),
            builder.return_(builder.use("out")),
        )

    def byte(parameter_name):
        return module_builder.operator_and(
            int_(builder.call_method(parameter(parameter_name), "get", int_(parameter("index")))), builder.int_of(255)
        )

    def tzdb_view(values, at):
        """A copy of the `index`th name's bytes from its index entry `at` to `at + 1` (kit.tzdb_entry) of the module's
        list `values` (tzdb_module.flat_lets)."""

        def bound(offset):
            index = kit.tzdb_entry(builder, int_(parameter("index")), at + offset, builder.int_of)
            return long_(builder.call_method(body._lower_use("tzdb_index"), "get", index))

        byte_at = builder.call_method(body._lower_use(values), "get", int_(builder.use("view_index")))
        return builder.sequence(
            builder.let("view_bytes", builder.list_new(module_builder.types_byte())),
            builder.let("view_index", bound(0)),
            builder.let("view_end", bound(1)),
            bytes_loop(
                builder,
                "view",
                "view_index",
                lambda: builder.use("view_end"),
                builder.push(
                    builder.use("view_bytes"), builder.call_method(byte_at, "wrap", module_builder.types_byte())
                ),
            ),
            builder.return_(builder.use("view_bytes")),
        )

    bodies = {
        "text_length": lambda: long_(builder.field(parameter("text"), "len")),
        "text_byte": lambda: byte("text"),
        "text_slice": lambda: copy_range("text"),
        "bytes_length": lambda: long_(builder.field(parameter("bytes"), "len")),
        "bytes_byte": lambda: byte("bytes"),
        "bytes_text": lambda: copy_range("bytes"),
        "bytes_slice": lambda: copy_range("bytes"),
        "sink_push": lambda: builder.sequence(
            builder.call_method(parameter("sink"), "push", parameter("byte")),
            builder.return_(builder.call_method_no_argument(parameter("sink"), "len")),
        ),
        "sink_length": lambda: builder.call_method_no_argument(parameter("sink"), "len"),
        # dynamic-only (zic_compiler.py): a `list(i8)` is a `text` and a `bytes` here
        "zicc_list_text": lambda: parameter("list"),
        "zicc_list_bytes": lambda: parameter("list"),
        # the bundled time zone database (tzdb.py): the module's constant lists (`_tzdb_data`), read in place
        "tzdb_length": lambda: module_builder.operator_div(
            long_(builder.field(body._lower_use("tzdb_index"), "len")), long_(builder.int_of(kit.TZDB_STRIDE))
        ),
        "tzdb_name": lambda: tzdb_view("tzdb_name_bytes", kit.TZDB_NAME),
        "tzdb_tzif": lambda: tzdb_view("tzdb_data_bytes", kit.TZDB_TZIF),
        "tzdb_bundled": lambda: builder.module_builder.as_(builder.record(), body.primitive("tzdb")),
        **kit.managed_bodies(builder, lambda value: value, body.struct, parameter),
    }
    assert sorted(bodies) == sorted(
        function.name for function in spec.functions_for(KIT) if spec.is_kit_function(function)
    ), sorted(bodies)
    return bodies[function.name]()


def _conversions(builder, statements):
    """`text_from_string` (a string's UTF-8 bytes as a text) and `text_to_string` (a text's string in the result
    union spec.PRINTER_RESULT, `text_invalid_utf8` when it is not UTF-8), functions of the set."""
    module_builder = builder.module_builder
    from_ = builder.sequence(
        builder.let("out", builder.list_new(module_builder.types_byte())),
        builder.foreach(
            builder.call(module_builder.eval_str_utf8(), builder.use("arg")),
            "byte",
            builder.push(builder.use("out"), builder.use("byte")),
        ),
        builder.return_(builder.use("out")),
    )
    printer_result = lambda: builder.lower(builder.use("union_" + spec.PRINTER_RESULT))  # noqa: E731
    error_union = lambda: builder.lower(builder.use("union_error"))  # noqa: E731
    valid = builder.module_builder.as_(
        builder.call(builder.field(printer_result(), "ok"), builder.use("__string")),
        builder.field(printer_result(), "type"),
    )
    invalid = builder.module_builder.as_(
        builder.call(builder.field(error_union(), "text_invalid_utf8"), builder.tuple()),
        builder.field(error_union(), "type"),
    )
    to_ = _utf8_string(
        builder,
        builder.use("arg"),
        builder.entry("some", valid),
        builder.entry(
            "none",
            builder.module_builder.as_(
                builder.call(builder.field(printer_result(), "err"), invalid), builder.field(printer_result(), "type")
            ),
        ),
    )
    for name, argument_type, return_type, code in [
        ("text_from_string", module_builder.types_string(), text_type(builder), from_),
        (
            "text_to_string",
            text_type(builder),
            builder.field(builder.use("union_definition_" + spec.PRINTER_RESULT), "type"),
            to_,
        ),
    ]:
        statements.append(
            builder.let(
                "function_definition_" + name, builder.define_function(builder.use("definitions"), "jiff." + name)
            )
        )
        statements.append(
            builder.let("function_" + name, builder.field(builder.use("function_definition_" + name), "func"))
        )
        statements.append(
            builder.function_implementation(
                builder.use("function_definition_" + name),
                argument_type,
                builder.module_builder.option_some_type(return_type),
                builder.module_builder.option_none_type(),
                builder.stage(code),
            )
        )


def _public_type(top, type_):
    """The type of `ty` in an exported form: a string for a `text`."""
    return string_type(top.builder) if type_ == "text" else kit.type_of(top, type_)


def string_type(builder):
    return builder.module_builder.types_string()


def _public_code(builder, function, parameters):
    """The exported form of `f` (`kit.public`) over its parameters `params` ({name: expression}): its `text` parameters
    as texts, a fresh sink for a printer, the printed text as a string."""
    lower_use = lambda name: builder.lower(builder.use(name))  # noqa: E731
    arguments = []
    for name, type_ in function.parameters:
        if type_ == "text":
            arguments.append(builder.call(lower_use("function_text_from_string"), parameters[name]()))
        elif type_ == "sink":
            arguments.append(builder.use("sink"))
        else:
            arguments.append(parameters[name]())
    call = builder.call(
        lower_use("function_" + function.name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
    )
    if spec.is_printer(function):
        fresh = builder.call(
            builder.lower(builder.field(builder.use("object_definition_sink"), "new")),
            builder.record(builder.entry("items", builder.list_new(builder.module_builder.types_byte()))),
        )
        if not function.fallible:
            return builder.sequence(
                builder.let("sink", fresh),
                call,
                builder.return_(builder.call_method_no_argument(builder.use("sink"), "text")),
            )

        printed = kit.printer_result(
            builder,
            lambda: lower_use("union_" + spec.PRINTER_RESULT),
            call,
            builder.call_method_no_argument(builder.use("sink"), "text"),
        )
        return builder.sequence(builder.let("sink", fresh), builder.return_(printed))
    return call


def _argument(builder, top, parameters, type_of):
    """The argument type of a function over `params` ((name, ty)) and a thunk making each parameter's expression,
    by name."""
    types = [type_of(top, type_) for _, type_ in parameters]
    if len(parameters) == 1:
        return types[0], {parameters[0][0]: lambda: builder.use("arg")}
    return builder.tuple(*types), {
        name: (lambda i=i: builder.module_builder.field(builder.use("arg"), builder.number(i)))
        for i, (name, _) in enumerate(parameters)
    }


def _functions_build():
    """FILE_BUILD's functions: BUILD_ROOTS and their callees."""
    by_name = {function.name: function for function in spec.functions_for(KIT)}
    names, pending = [], list(BUILD_ROOTS)
    while pending:
        name = pending.pop()
        if name not in names:
            names.append(name)
            pending += by_name[name].calls
    return [function for function in spec.functions_for(KIT) if function.name in names]


def _tzdb_data(builder, statements):
    """The bundled database's data: jiff_tzdb.atz's flat lists (tzdb_module.lists) bound as the module's `list(int)`s
    `tzdb_name_bytes`, `tzdb_data_bytes` and `tzdb_index`, which the kit functions read as constants: a constant
    list of primitives read (`len`, `get`) is never copied, where a converted one is copied each evaluation."""
    statements += tzdb_module.lists(builder)


def module(builder, which):
    """The kit: `which` is "full" (FILE) or "build" (FILE_BUILD)."""
    functions = {"full": spec.functions_for(KIT), "build": _functions_build()}[which]
    statements = [
        *kit.core_imports(builder, KIT),
        builder.let("definitions", builder.define()),
        builder.option_type_let(),
    ]
    if any(function.name == "tzdb_bundled" for function in functions):
        _tzdb_data(builder, statements)
    top = TopBody(builder)
    # Every struct is declared before any is given its fields, so a struct may hold any other.
    for struct in spec.structs_for(REPRESENTATION, KIT):
        statements.append(
            builder.let(
                "struct_definition_" + struct.name,
                builder.call_method(builder.use("definitions"), "record", builder.string(struct.name)),
            )
        )
    statements.append(
        builder.let(
            "struct_definition_" + TZDB, builder.call_method(builder.use("definitions"), "record", builder.string(TZDB))
        )
    )
    statements.append(builder.call_method(builder.use("struct_definition_" + TZDB), "impl", builder.record()))
    for name, variants in kit.enums(KIT):
        _union(builder, statements, top, name, variants)
    for struct in spec.structs_for(REPRESENTATION, KIT):
        statements.append(
            builder.call_method(
                builder.use("struct_definition_" + struct.name),
                "impl",
                builder.record(*[builder.entry(name, kit.type_of(top, type_)) for name, type_ in struct.fields]),
            )
        )
    for name, variants in kit.unions(KIT):
        _union(builder, statements, top, name, variants)
    _sink(builder, statements)
    _conversions(builder, statements)
    public = [function for function in functions if kit.exported(function)]
    for function in functions:
        statements.append(
            builder.let(
                "function_definition_" + function.name,
                builder.define_function(builder.use("definitions"), "jiff." + function.name),
            )
        )
        statements.append(
            builder.let(
                "function_" + function.name, builder.field(builder.use("function_definition_" + function.name), "func")
            )
        )
    for function in public:
        if kit.public(function):
            statements.append(
                builder.let(
                    "function_definition_public_" + function.name,
                    builder.define_function(builder.use("definitions"), "jiff.public." + function.name),
                )
            )
            statements.append(
                builder.let(
                    "function_public_" + function.name,
                    builder.field(builder.use("function_definition_public_" + function.name), "func"),
                )
            )

    # each function's argument and return types, and the no-exception type, bound once (`type_kit_<i>`)
    types = kit.BoundTypes(builder, "type_kit_")
    implementations = []

    def return_type_of(function, type_, public=False):
        """The bound `option(type).some` of the function's return type (`type_` when infallible)."""
        if function.fallible:
            name = (
                spec.PRINTER_RESULT if public and spec.is_printer(function) else spec.result_name(function.return_type)
            )
            return types.type_of(
                ("union", name),
                lambda: builder.module_builder.option_some_type(
                    builder.field(builder.use("union_definition_" + name), "type")
                ),
            )
        key = "string" if public and spec.is_printer(function) else function.return_type
        return types.type_of(("type", key), lambda: builder.module_builder.option_some_type(type_))

    def argument_of(parameters, public, type_):
        """The bound argument type `type_` of the parameters `parameters` ((name, ty))."""
        key = tuple("string" if public and ty == "text" else ty for _, ty in parameters)
        return types.type_of(("argument", key), lambda: type_)

    def no_exceptions():
        return types.type_of(("no_exceptions",), builder.module_builder.option_none_type)

    for function in functions:
        argument_type, parameters = _argument(builder, top, function.parameters, kit.type_of)
        return_type = return_type_of(function, kit.type_of(top, function.return_type))
        if spec.is_kit_function(function):
            code = _kit_body(builder, Body(builder, parameters), function)
        else:
            code = kit.core_call(builder, Body(builder, parameters), function, REPRESENTATION)
        implementations.append(
            builder.function_implementation(
                builder.use("function_definition_" + function.name),
                argument_of(function.parameters, False, argument_type),
                return_type,
                no_exceptions(),
                builder.stage(code),
            )
        )
    for function in public:
        if not kit.public(function):
            continue
        public_parameters = [(name, type_) for name, type_ in function.parameters if type_ != "sink"]
        argument_type, parameters = _argument(builder, top, public_parameters, _public_type)
        return_type = return_type_of(
            function,
            string_type(builder) if spec.is_printer(function) else kit.type_of(top, function.return_type),
            public=True,
        )
        code = _public_code(builder, function, parameters)
        implementations.append(
            builder.function_implementation(
                builder.use("function_definition_public_" + function.name),
                argument_of(public_parameters, True, argument_type),
                return_type,
                no_exceptions(),
                builder.stage(code),
            )
        )
    statements += types.lets + implementations
    statements.append(builder.finish(builder.use("definitions")))
    exports = [
        builder.entry(
            function.name, builder.use(("function_public_" if kit.public(function) else "function_") + function.name)
        )
        for function in public
    ]
    exports += [builder.entry(name, builder.use("function_" + name)) for name in ["text_from_string", "text_to_string"]]
    exports += [
        builder.entry(struct.name, builder.field(builder.use("struct_definition_" + struct.name), "type"))
        for struct in spec.structs_for(REPRESENTATION, KIT)
    ]
    exports += [builder.entry(enum.name, builder.use("union_enum_" + enum.name)) for enum in spec.enums_for(KIT)]
    exports += [builder.entry(name, builder.use("union_" + name)) for name, _ in kit.unions(KIT)]
    statements.append(builder.return_(builder.record(*exports)))
    return statements
