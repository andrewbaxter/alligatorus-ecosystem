"""jiff_llvm.atz: the jiff port on the llvm target (a file per architecture, jiff_llvm_x86_64.atz and
jiff_llvm_wasm32.atz, registry.py), but for the now area, whose platform functions are the platform's: its functions are
jiff-now-<platform>.atz's (now_native.py), built on this module's `setup` (its types), `functions` (the functions the
now area calls) and `texts` (the text constants it uses). Data is by value: a struct is the
target's named record (`library.record_declare`, given its fields by `library.record_implementation`; a record literal
cast to it constructs one), a union a union_llvm.atz union.

Exports, by the spec's names (spec.py):
- every function, a function dependency (declared, then implemented, so bodies call each
  other in any order): a module gets it when its code first calls it; it takes its parameters as a tuple (one as
  itself); a fallible one returns its result union;
- every struct's type (`date`, ...);
- every enum (`weekday`, ...): `{type, <variant>...}`, a union of payload-less variants (a constructor takes `()`);
- `error`, the error union, and `result_<ty>`, the result unions: `{type, <variant>...}`, the type and a constructor per
  variant;
- `function_type_<name>`, every function's type;
- `text_to_string` (and its type `function_type_text_to_string`): a text as a string (a `str` too) in the result union
  `result_text`, after checking its bytes are UTF-8 (the core's `tzif_utf8_valid`), else the error `text_invalid_utf8`;
- `type_string`, `string_of` (slice_llvm.atz's `slice(u8)`: the text), `type_byte_vector`,
  `type_byte_vector_mutable`, `byte_vector_new` (vec_llvm.atz's `vec(u8)`: the buffer a printer appends to,
  borrowed mutably), `type_u8`.

The abstract prims are the target's `i8 i16 i32 i64`, `f64` and `i1` (bool); an i128 is llvm's own `i128`. The core's
text and byte positions and lengths are i64 (every kit's); a view's or buffer's are the triple's `usize`, which the
kit functions convert to and from (wrapping, the core's positions being within the view).

Text (spec.KIT_TYPES): a `text` is a `str`, read directly (binary data, `bytes`, is a `str` too, taken as itself
by the exported functions), and a `sink` is a `type_byte_vector_mutable`, the caller's buffer
(text_llvm.atz's convention). A printer's exported form takes the buffer and returns the `str` view of what it
appended (it points into the buffer: read it before the buffer grows again; a printer writes UTF-8 only); the kit's
sink functions are not exported. A text is UTF-8 only once `text_to_string` says so."""

from .. import target_builder
from ..source_builder import entry
from . import core, kit, spec, table, tzdb_module

# the kit's name (spec.KITS)
KIT = "llvm"
# the area whose functions are the platform's module's (now_native.py)
NOW = "now"
FILE = "jiff_llvm.atz"
LIB = "llvm_ir_22.atz"
UNION = "union_llvm.atz"
OPTION = "option_llvm.atz"
SLICE = "slice_llvm.atz"
VEC = "vec_llvm.atz"
SHARED = "shared_llvm.atz"
LIFETIMES = "lifetimes.atz"

# The text bindings (made in the setup block, exported): the `str` type and its constructing type, the byte buffer's
# types and constructor, the byte.
TEXT_BINDINGS = ["type_text", "string_of", "type_byte_vector", "type_sink", "byte_vector_new", "type_u8"]
# The owned buffers (spec.BUFFER_TYPES): byte vecs, `type_byte_vector`.
BUFFER_BINDINGS = ["type_text_buffer", "type_bytes_buffer"]
# The bundled time zone database's bindings (tzdb.py, made in the setup block, exported): its record type (spec
# KIT_TYPES `tzdb`), the index's constructing type.
TZDB_BINDINGS = ["type_tzdb", "tzdb_index_of"]
# their export names
TEXT_EXPORTS = {"type_text": "type_string", "type_sink": "type_byte_vector_mutable"}

PRIMITIVES = {"i8": "i8", "i16": "i16", "i32": "i32", "i64": "i64", "f64": "f64", "bool": "i1"}

# The i128 representation (spec.REPRESENTATIONS): llvm's own `i128`.
REPRESENTATION = "native"
# The target prims the kit binds (`type_<prim>`): the abstract prims', llvm's `i128` and the triple's `usize` (the type
# of a slice's or vec's length and index: a kit function converts the core's i64 positions to it).
BOUND_PRIMITIVES = sorted(set(PRIMITIVES.values()) | {"i128", "usize"})


class Body:
    """Op values in a function body: the module's bindings one stage up."""

    def __init__(self, builder):
        self.builder = builder

    def _lower_use(self, name):
        return self.builder.lower(self.builder.use(name))

    def primitive(self, primitive):
        if primitive == "i128":
            return self._lower_use("type_i128")
        if spec.is_kit_type(primitive):
            return self._lower_use("type_" + primitive)
        return self._lower_use("type_" + PRIMITIVES[primitive])

    def usize(self):
        return self._lower_use("type_usize")

    def struct(self, name):
        return self._lower_use("struct_" + name)

    def ref_type(self, type_):
        return self._lower_use(ref_name(type_))

    def shared_type(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("shared_" + name), "type"))

    def union(self, name):
        return self._lower_use("union_" + name)

    def enum_type(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("union_enum_" + name), "type"))

    def option(self, type_):
        return self._lower_use("option_" + type_)

    def option_type(self, type_):
        return self.builder.lower(self.builder.field(self.builder.use("option_" + type_), "type"))

    def function(self, name):
        return self._lower_use("function_" + name)

    def parameter(self, name):
        return self.builder.use(name)

    def text_constant(self, value):
        """A `str` over the constant's `c_string_dependency` (bound at the module level, before the functions)."""
        return self.builder.module_builder.as_(
            self.builder.call(self._lower_use(core.text_operation(value)), self.builder.tuple()),
            self._lower_use("string_of"),
        )

    def core(self, area):
        return self._lower_use("jiff_" + area)


class SetupBody:
    """The setup block's own bindings, where the types are made."""

    def __init__(self, builder):
        self.builder = builder

    def primitive(self, primitive):
        if primitive == "i128":
            return self.builder.use("type_i128")
        if spec.is_kit_type(primitive):
            return self.builder.use("type_" + primitive)
        return self.builder.use("type_" + PRIMITIVES[primitive])

    def struct(self, name):
        return self.builder.use("struct_" + name)

    def ref_type(self, type_):
        return self.builder.use(ref_name(type_))

    def shared_type(self, name):
        return self.builder.field(self.builder.use("shared_" + name), "type")

    def enum_type(self, name):
        return self.builder.use("union_type_enum_" + name)

    def option_type(self, type_):
        return self.builder.field(self.builder.use("option_" + type_), "type")


def ref_name(type_):
    """The setup binding of the borrow type of the type reference `ty` (spec.ref_)."""
    return "reference_type_" + type_


def refs():
    """The type references whose borrows the kit's functions take (spec.ref_) and those of the owning values they
    return (a test root reads one through a borrow: checks.py), in order."""
    out = []
    for function in spec.functions_for(KIT):
        borrowed = [spec.ref_inner(tag) for _, tag in function.parameters if spec.is_ref(tag)]
        for type_ in borrowed + ([function.return_type] if spec.owns(function.return_type) else []):
            if type_ not in out:
                out.append(type_)
    return out


def handles():
    """The handles (spec.HANDLES) the kit builds: those whose kit functions it has."""
    names = {function.name for function in spec.functions_for(KIT)}
    return [handle for handle in spec.HANDLES.values() if handle.name + "_new" in names]


def _ref_type(builder, type_):
    """The borrow type of the type reference `ty` (spec.ref_): a vec's, a union's, an option's or a counted type's own
    `ref`, a struct's lifetimes.atz `ref_type` (a plain record holding owned fields)."""
    if type_ in spec.BUFFER_TYPES:
        return builder.field(builder.use("byte_vector"), "ref")
    if spec.is_shared(type_):
        return builder.field(builder.use("shared_" + spec.shared_inner(type_)), "ref")
    if spec.is_option(type_):
        return builder.field(builder.use("option_" + spec.option_inner(type_)), "ref")
    if spec.is_enum(type_):
        return builder.field(builder.use("union_implementation_enum_" + type_), "ref")
    return builder.call(builder.field(builder.use("lifetimes"), "ref_type"), builder.use("struct_" + type_))


def _by_value_order(structs):
    """The structs' fields, the enums and the options in an order where each comes after every type it holds by
    value (data is by value here: a struct, a union's payload and an option's element must be complete where they
    are held): (`"struct"`, struct), (`"enum"`, name), (`"option"`, element type reference) or (`"shared"`, the
    counted struct's name: a counted block's element is complete before its type is made)."""
    by_name = {struct.name: struct for struct in structs}
    out, done = [], set()

    def held(type_):
        """The item the type reference `ty` names, if it is one that must be complete first."""
        if spec.is_option(type_):
            return ("option", spec.option_inner(type_))
        if spec.is_shared(type_):
            return ("shared", spec.shared_inner(type_))
        if spec.is_enum(type_):
            return ("enum", type_)
        if type_ in by_name:
            return ("struct", type_)
        return None

    def visit(key):
        if key in done:
            return
        done.add(key)
        kind_, name = key
        if kind_ == "struct":
            dependencies = [type_ for _, type_ in by_name[name].fields]
        elif kind_ == "enum":
            dependencies = [type_ for type_ in spec.enum_named(name).payloads.values() if type_ is not None]
        else:
            # an option's element, a counted struct
            dependencies = [name]
        for type_ in dependencies:
            dependency = held(type_)
            if dependency is not None:
                visit(dependency)
        out.append((kind_, by_name[name] if kind_ == "struct" else name))

    for enum in spec.enums_for(KIT):
        visit(("enum", enum.name))
    for type_ in spec.options_for(KIT):
        visit(("option", type_))
    for st in structs:
        visit(("struct", st.name))
    return out


def _return_type(setup_body, function):
    if function.fallible:
        return setup_body.builder.use("union_type_" + spec.result_name(function.return_type))
    return kit.type_of(setup_body, function.return_type)


def _union(builder, out, setup_body, name, variants):
    """The union-<target>.atz union `name`: `union_type_<name>` its type, `union_<name>` its op value."""
    tags = [variant for variant, _ in variants]
    out.append(
        builder.let(
            "union_declaration_" + name,
            builder.call(
                builder.field(builder.use("union"), "declare"), builder.tuple(*[builder.string(tag) for tag in tags])
            ),
        )
    )
    payloads = []
    for variant, payload in variants:
        if payload is None:
            type_ = builder.field(builder.use("library"), "unit")
        elif payload == "error":
            type_ = builder.use("union_type_error")
        elif payload == kit.STRING:
            type_ = builder.use("type_text")
        else:
            type_ = kit.type_of(setup_body, payload)
        payloads.append(entry(variant, type_))
    out.append(
        builder.let(
            "union_implementation_" + name,
            builder.call(
                builder.field(builder.use("union"), "implement"),
                builder.record(
                    entry("union", builder.field(builder.use("union_declaration_" + name), "raw")),
                    entry("payloads", builder.record(*payloads)),
                ),
            ),
        )
    )
    out.append(builder.let("union_type_" + name, builder.field(builder.use("union_implementation_" + name), "type")))
    # the constructors map (a constant of lowering wrappers) cast to a host map once: each `get` of the constant
    # would convert the whole map again (a constant container of non-primitive elements converts per element)
    make_type = builder.map_type(builder.module_builder.types_constkey(), builder.module_builder.types_lower_empty())
    out.append(
        builder.let(
            "union_constructors_" + name,
            builder.module_builder.as_(builder.field(builder.use("union_implementation_" + name), "make"), make_type),
        )
    )
    constructors = [
        entry(tag, builder.call_method(builder.use("union_constructors_" + name), "get", builder.string(tag)))
        for tag in tags
    ]
    out.append(
        builder.let("union_" + name, builder.record(entry("type", builder.use("union_type_" + name)), *constructors))
    )


def _text_setup(builder, out):
    """Binds the text bindings (TEXT_BINDINGS) into the setup block `out`."""
    lib = builder.use("library")
    out.append(builder.let("type_u8", builder.field(lib, "u8")))
    out.append(
        builder.let("string_slice", builder.call(builder.field(builder.use("slice"), "type"), builder.use("type_u8")))
    )
    out.append(builder.let("type_text", builder.field(builder.use("string_slice"), "type")))
    out.append(builder.let("string_of", builder.field(builder.use("string_slice"), "of")))
    # binary data (spec.KIT_TYPES `bytes`) is a `str` too
    out.append(builder.let("type_bytes", builder.field(builder.use("string_slice"), "type")))
    out.append(
        builder.let("byte_vector", builder.call(builder.field(builder.use("vector"), "type"), builder.use("type_u8")))
    )
    for name, field in [("type_byte_vector", "type"), ("type_sink", "mut"), ("byte_vector_new", "new")]:
        out.append(builder.let(name, builder.field(builder.use("byte_vector"), field)))
    # the owned buffers (spec.BUFFER_TYPES) are byte vecs
    for name in BUFFER_BINDINGS:
        out.append(builder.let(name, builder.use("type_byte_vector")))


def _tzdb_setup(builder, out):
    """Binds TZDB_BINDINGS into the setup block `out`: a `tzdb` is the record of `str` views on the kit's data
    (`_tzdb_data`), the names' bytes, the TZif data's and the index (a `slice(usize)` of positions, four per name:
    tzdb_module.flat_lets)."""
    lib = builder.use("library")
    out.append(
        builder.let(
            "tzdb_index_slice", builder.call(builder.field(builder.use("slice"), "type"), builder.use("type_usize"))
        )
    )
    out.append(builder.let("tzdb_index_of", builder.field(builder.use("tzdb_index_slice"), "of")))
    out.append(
        builder.let("type_tzdb", builder.call(builder.field(lib, "record_declare"), builder.string("jiff_tzdb")))
    )
    fields = builder.record(
        entry("names", builder.use("type_text")),
        entry("data", builder.use("type_bytes")),
        entry("index", builder.field(builder.use("tzdb_index_slice"), "type")),
    )
    out.append(
        builder.call(
            builder.field(lib, "record_implementation"),
            builder.record(entry("record", builder.use("type_tzdb")), entry("fields", fields)),
        )
    )


# The bundled time zone database's data (jiff_tzdb.atz's flat lists, tzdb_module.FLAT): (record field, list,
# element, view constructor).
TZDB_DATA = [
    ("names", "tzdb_name_bytes", "u8", "string_of"),
    ("data", "tzdb_data_bytes", "u8", "string_of"),
    ("index", "tzdb_index", "usize", "tzdb_index_of"),
]


def _tzdb_data(builder, statements):
    """The bundled time zone database's data (jiff_tzdb.atz's flat lists, tzdb_module.lists), each list a
    `data_dependency` (`<list>_dependency`, its length `<list>_length`), the kit function `tzdb_bundled`'s
    (`_kit_body`).
    """
    lib = builder.use("library")
    statements += tzdb_module.lists(builder)
    for _, values, elem, _ in TZDB_DATA:
        dependency = builder.record(
            entry("name", builder.string("jiff_" + values)),
            entry("element", builder.field(lib, elem)),
            entry("values", builder.use(values)),
        )
        statements.append(
            builder.let(values + "_dependency", builder.call(builder.field(lib, "data_dependency"), dependency))
        )
        statements.append(builder.let(values + "_length", builder.field(builder.use(values), "len")))


def _kit_body(builder, body, function):
    """The body (statements) of the kit function `f` (text.py): a text is a `str`, a sink a
    `type_byte_vector_mutable`."""
    use = builder.use

    def wrap(value, primitive):
        return builder.call_method(value, "wrap", body.primitive(primitive))

    def index(name):
        """The core's i64 position parameter `name` as the view's usize index."""
        return builder.call_method(use(name), "wrap", body.usize())

    def length(name):
        return wrap(builder.field(use(name), "len"), "i64")

    def byte(parameter_name):
        return [
            builder.return_(
                builder.module_builder.as_(
                    builder.call_method(use(parameter_name), "at", index("index")), body.primitive("i32")
                )
            )
        ]

    def slice_range(parameter_name):
        return [
            builder.return_(
                builder.call_method(use(parameter_name), "sub", builder.tuple(index("start"), index("end")))
            )
        ]

    def usize(value):
        return builder.module_builder.as_(builder.number(value), body.usize())

    def tzdb_at(offset):
        """The name `i`'s entry `k` in a `tzdb`'s index (kit.tzdb_entry)."""
        return builder.call_method(
            builder.field(use("database"), "index"), "at", kit.tzdb_entry(builder, index("index"), offset, usize)
        )

    def tzdb_view(field, offset):
        return [
            builder.return_(
                builder.call_method(
                    builder.field(use("database"), field), "sub", builder.tuple(tzdb_at(offset), tzdb_at(offset + 1))
                )
            )
        ]

    def buffer_of(name):
        """A new byte vec holding the bytes of the view parameter `name`."""
        return [
            builder.let("out", builder.call(builder.lower(use("byte_vector_new")), builder.tuple())),
            builder.call_method(use("out"), "extend", use(name)),
            builder.return_(use("out")),
        ]

    def tzdb_data(field, values, _, of):
        """The field `field` of the record of views: the view on the data `values` (`_tzdb_data`)."""
        length = builder.module_builder.as_(builder.lower(builder.use(values + "_length")), body.usize())
        return entry(
            field,
            builder.module_builder.as_(
                builder.tuple(
                    builder.call(builder.lower(builder.use(values + "_dependency")), builder.tuple()), length
                ),
                builder.lower(builder.use(of)),
            ),
        )

    bodies = {
        "text_length": lambda: [builder.return_(length("text"))],
        "text_byte": lambda: byte("text"),
        "text_slice": lambda: slice_range("text"),
        "bytes_length": lambda: [builder.return_(length("bytes"))],
        "bytes_byte": lambda: byte("bytes"),
        "bytes_text": lambda: slice_range("bytes"),
        "bytes_slice": lambda: slice_range("bytes"),
        "sink_push": lambda: [
            builder.call_method(
                use("sink"), "push", builder.call_method(use("byte"), "wrap", builder.lower(use("type_u8")))
            ),
            builder.return_(length("sink")),
        ],
        "sink_length": lambda: [builder.return_(length("sink"))],
        "tzdb_length": lambda: [
            builder.return_(
                wrap(
                    builder.module_builder.operator_div(
                        builder.field(builder.field(use("database"), "index"), "len"), usize(kit.TZDB_STRIDE)
                    ),
                    "i64",
                )
            )
        ],
        "tzdb_name": lambda: tzdb_view("names", kit.TZDB_NAME),
        "tzdb_tzif": lambda: tzdb_view("data", kit.TZDB_TZIF),
        # the record of views on the kit's data (`_tzdb_data`)
        "tzdb_bundled": lambda: [
            builder.return_(
                builder.module_builder.as_(
                    builder.record(*[tzdb_data(*data) for data in TZDB_DATA]), body.primitive("tzdb")
                )
            )
        ],
        # an owned buffer (spec.BUFFER_TYPES) is a byte vec: a copy of the view's bytes, viewed as its slice
        "text_buffer_of": lambda: buffer_of("text"),
        "text_buffer_text": lambda: [builder.return_(builder.call_method(use("buffer"), "slice", builder.tuple()))],
        "bytes_buffer_of": lambda: buffer_of("bytes"),
        "bytes_buffer_bytes": lambda: [builder.return_(builder.call_method(use("buffer"), "slice", builder.tuple()))],
    }
    for handle in handles():
        bodies.update(_handle_bodies(builder, body, handle))
    return bodies[function.name]()


def _handle_bodies(builder, body, handle):
    """{kit function: body} of the handle `handle` (spec.handle): shared_llvm.atz's counted block of the owned struct,
    `new` moving it in, `clone` counting a borrow once more, `view` the view struct of the element (each buffer's
    slice, an option of one matched in place) or its field `handle.field`."""
    use = builder.use

    def shared(field_name):
        return builder.lower(builder.field(builder.use("shared_" + handle.owned), field_name))

    element = lambda: builder.call_method(use("handle"), "get", builder.tuple())  # noqa: E731

    def viewed(name, type_):
        field = builder.field(element(), name)
        if type_ in spec.BUFFER_TYPES:
            return builder.call_method(field, "slice", builder.tuple())
        if spec.is_option(type_) and spec.option_inner(type_) in spec.BUFFER_TYPES:
            option = body.option(spec.view_of(spec.option_inner(type_)))
            some = builder.call(
                builder.field(option, "some"), builder.call_method(use("__buffer"), "slice", builder.tuple())
            )
            return builder.match_of(
                field,
                "__buffer",
                None,
                builder.entry("some", some),
                builder.entry("none", builder.call(builder.field(option, "none"), builder.tuple())),
            )
        return field

    if handle.field is not None:
        view = builder.field(element(), handle.field)
    else:
        fields = spec.struct_named(handle.owned).fields
        view = builder.module_builder.as_(
            builder.record(*[entry(name, viewed(name, type_)) for name, type_ in fields]), body.struct(handle.view)
        )
    return {
        handle.name + "_new": lambda: [builder.return_(builder.call(shared("new"), use("value")))],
        handle.name + "_clone": lambda: [builder.return_(builder.call(shared("clone"), use("handle")))],
        handle.name + "_view": lambda: [builder.return_(view)],
    }


def own_functions():
    """The kit's functions this module builds: all but the now area's."""
    return [function for function in spec.functions_for(KIT) if spec.area_of(function) != NOW]


def now_functions():
    """The now area's functions (jiff-now-<platform>.atz's)."""
    return [function for function in spec.functions_for(KIT) if spec.area_of(function) == NOW]


def _now_operations():
    """The ops the now area's core functions use."""
    return sorted(
        {
            name
            for function in now_functions()
            if not spec.is_kit_function(function)
            for name in core.operations(function, REPRESENTATION)
        }
    )


def now_calls():
    """The functions of this module the now area's functions call (exported as `functions`)."""
    now = {function.name for function in now_functions()}
    return sorted({name[len("function_") :] for name in _now_operations() if name.startswith("function_")} - now)


def now_texts():
    """The text constants (core.text_operations) the now area's functions use (exported as `texts`)."""
    return [name for name in _now_operations() if core.is_text_operation(name)]


def _kit_functions(builder, body):
    """{kit function name: its staged body} of this module's kit functions (`_kit_body`)."""
    return {
        function.name: builder.stage(builder.sequence(*_kit_body(builder, body, function)))
        for function in own_functions()
        if spec.is_kit_function(function)
    }


def _printer_body(builder, body, function):
    """The exported form of the printer `f`: calls it, then yields the `str` view of what it appended to its
    buffer (a fallible printer's in the result union spec.PRINTER_RESULT, or its error)."""
    (sink,) = [name for name, type_ in function.parameters if type_ == "sink"]
    arguments = [builder.use(name) for name, _ in function.parameters]
    call = builder.call(
        body.function(function.name), arguments[0] if len(arguments) == 1 else builder.tuple(*arguments)
    )

    def view():
        return builder.call_method(
            builder.call_method(builder.use(sink), "slice", builder.tuple()),
            "sub",
            builder.tuple(builder.use("start"), builder.field(builder.use(sink), "len")),
        )

    if not function.fallible:
        return builder.sequence(
            builder.let("start", builder.field(builder.use(sink), "len")), call, builder.return_(view())
        )

    printed = kit.printer_result(builder, lambda: body.union(spec.PRINTER_RESULT), call, view())
    return builder.sequence(builder.let("start", builder.field(builder.use(sink), "len")), builder.return_(printed))


TEXT_TO_STRING_CALLS = ["text_length", "tzif_utf8_valid"]


def _text_to_string(builder, body):
    """The body of `text_to_string(t)`: `t` itself when its bytes are UTF-8, else `text_invalid_utf8`."""
    printer_result = lambda: body.union(spec.PRINTER_RESULT)  # noqa: E731
    error_union = lambda: body.union("error")  # noqa: E731
    zero = target_builder.integer_constant(builder, 0, lambda: body.primitive("i64"))
    valid = builder.call(
        body.function("tzif_utf8_valid"),
        builder.tuple(builder.use("text"), zero, builder.call(body.function("text_length"), builder.use("text"))),
    )
    invalid = builder.module_builder.as_(
        builder.call(builder.field(error_union(), "text_invalid_utf8"), builder.tuple()),
        builder.field(error_union(), "type"),
    )
    ok_result = builder.module_builder.as_(
        builder.call(builder.field(printer_result(), "ok"), builder.use("text")),
        builder.field(printer_result(), "type"),
    )
    return builder.sequence(
        builder.return_(
            builder.if_else(
                valid,
                ok_result,
                builder.module_builder.as_(
                    builder.call(builder.field(printer_result(), "err"), invalid),
                    builder.field(printer_result(), "type"),
                ),
            )
        )
    )


def printers(functions):
    """The printers among `functions` the kit exports (by their public form)."""
    return [function for function in functions if spec.is_printer(function) and kit.exported(function)]


def setup_names():
    """The setup block's bindings, the module level's too (exported as `setup`): the types."""
    out = (
        ["type_" + primitive for primitive in BOUND_PRIMITIVES]
        + TEXT_BINDINGS
        + ["type_bytes"]
        + BUFFER_BINDINGS
        + TZDB_BINDINGS
    )
    out += ["function_type_text_to_string"]
    out += ["struct_" + struct.name for struct in spec.structs_for(REPRESENTATION, KIT)]
    out += ["union_" + name for name, _ in kit.enums(KIT) + kit.unions(KIT)]
    out += ["option_" + type_ for type_ in spec.options_for(KIT)]
    out += ["shared_" + handle.owned for handle in handles()] + [ref_name(type_) for type_ in refs()]
    out += ["function_type_" + function.name for function in spec.functions_for(KIT)]
    out += ["function_type_public_" + function.name for function in printers(spec.functions_for(KIT))]
    return out


def _core_imports(builder):
    """The bindings `jiff_<area>` of the core modules of this module's areas."""
    return [
        builder.let("jiff_" + area, builder.import_local("jiff_" + area, core.file_of(area)))
        for area in table.AREAS
        if KIT in table.kits_of(area) and area != NOW
    ]


def declare(builder, statements, function):
    """Declares the function dependency `function_<f>` (its body given by `impl`)."""
    declared = builder.record(
        entry("name", builder.string("jiff_" + function.name)),
        entry("parameters", builder.tuple(*[builder.string(name) for name, _ in function.parameters])),
        entry("type", builder.use("function_type_" + function.name)),
    )
    statements.append(
        builder.let(
            "function_" + function.name,
            builder.call(builder.field(builder.use("library"), "function_declare"), declared),
        )
    )


def implementation(builder, statements, name, staged):
    """Implements the function dependency `name` with the staged body `staged`."""
    dependency = builder.record(entry("dependency", builder.use(name)), entry("body", staged))
    statements.append(
        builder.let(name, builder.call(builder.field(builder.use("library"), "function_implementation"), dependency))
    )


def implementation_functions(builder, statements, body, functions, kit_functions):
    """Implements `functions` (declared): a kit function by its body in `kit_functions`, another by its core function;
    then declares and implements the exported form of each printer among them."""
    for function in functions:
        if spec.is_kit_function(function):
            implementation(builder, statements, "function_" + function.name, kit_functions[function.name])
        else:
            implementation(
                builder,
                statements,
                "function_" + function.name,
                builder.stage(
                    builder.sequence(builder.return_(kit.core_call(builder, body, function, REPRESENTATION)))
                ),
            )
    for function in printers(functions):
        declared = builder.record(
            entry("name", builder.string("jiff_" + function.name + "_string")),
            entry("parameters", builder.tuple(*[builder.string(name) for name, _ in function.parameters])),
            entry("type", builder.use("function_type_public_" + function.name)),
        )
        statements.append(
            builder.let(
                "function_public_" + function.name,
                builder.call(builder.field(builder.use("library"), "function_declare"), declared),
            )
        )
        implementation(
            builder,
            statements,
            "function_public_" + function.name,
            builder.stage(_printer_body(builder, body, function)),
        )


def function_exports(builder, functions):
    """The exports of `functions`: each exported function (a printer by its public form) and its type."""
    public = [function for function in functions if kit.exported(function)]
    out = [
        builder.entry(
            function.name,
            builder.use(("function_public_" if spec.is_printer(function) else "function_") + function.name),
        )
        for function in public
    ]
    out += [
        entry(
            "function_type_" + function.name,
            builder.use(("function_type_public_" if spec.is_printer(function) else "function_type_") + function.name),
        )
        for function in public
    ]
    return out


def _setup_imports(builder):
    """The modules the setup block's statements read (a setup part imports those its statements read)."""
    modules = [
        ("library", LIB),
        ("union", UNION),
        ("option", OPTION),
        ("shared", SHARED),
        ("lifetimes", LIFETIMES),
        ("slice", SLICE),
        ("vector", VEC),
    ]
    return [builder.let(name, builder.import_local(name, file)) for name, file in modules]


def _setup_groups(builder):
    """The setup block's statements but its imports (`_setup_imports`), the types, in groups a setup part
    (`_setup_parts`) holds whole: the structs, declared then implemented (`library.record_implementation` completes
    the record its module declared), and each union's declaration, implementation and constructors."""
    setup_body = SetupBody(builder)
    structs = spec.structs_for(REPRESENTATION, KIT)
    groups = [
        [builder.let("type_" + primitive, builder.field(builder.use("library"), primitive))]
        for primitive in BOUND_PRIMITIVES
    ]
    for make in [_text_setup, _tzdb_setup]:
        group = []
        make(builder, group)
        groups.append(group)
    setup = []
    for struct in structs:
        setup.append(
            builder.let(
                "struct_" + struct.name,
                builder.call(
                    builder.field(builder.use("library"), "record_declare"), builder.string("jiff_" + struct.name)
                ),
            )
        )
    for kind_, item in _by_value_order(structs):
        if kind_ == "enum":
            _union(builder, setup, setup_body, "enum_" + item, kit.enums_by_name(KIT)[item])
        elif kind_ == "option":
            setup.append(
                builder.let(
                    "option_" + item,
                    builder.call(builder.field(builder.use("option"), "type"), kit.type_of(setup_body, item)),
                )
            )
        elif kind_ == "shared":
            setup.append(
                builder.let(
                    "shared_" + item,
                    builder.call(builder.field(builder.use("shared"), "type"), builder.use("struct_" + item)),
                )
            )
        else:
            fields = builder.record(*[entry(name, kit.type_of(setup_body, type_)) for name, type_ in item.fields])
            setup.append(
                builder.call(
                    builder.field(builder.use("library"), "record_implementation"),
                    builder.record(entry("record", builder.use("struct_" + item.name)), entry("fields", fields)),
                )
            )
    groups.append(setup)
    for name, variants in kit.unions(KIT):
        group = []
        _union(builder, group, setup_body, name, variants)
        groups.append(group)
    setup = []
    for type_ in refs():
        setup.append(builder.let(ref_name(type_), _ref_type(builder, type_)))
    for function in spec.functions_for(KIT):
        parameters = [kit.type_of(setup_body, type_) for _, type_ in function.parameters]
        setup.append(
            builder.let(
                "function_type_" + function.name,
                kit.function_type(builder, "library", parameters, _return_type(setup_body, function)),
            )
        )
        if spec.is_printer(function) and kit.exported(function):
            printed = (
                builder.use("union_type_" + spec.PRINTER_RESULT) if function.fallible else builder.use("type_text")
            )
            parameters = [kit.type_of(setup_body, type_) for _, type_ in function.parameters]
            setup.append(
                builder.let(
                    "function_type_public_" + function.name, kit.function_type(builder, "library", parameters, printed)
                )
            )
    names = [function.name for function in spec.functions_for(KIT)]
    assert all(name in names for name in TEXT_TO_STRING_CALLS) and spec.fallible_printers(KIT), KIT
    setup.append(
        builder.let(
            "function_type_text_to_string",
            kit.function_type(
                builder, "library", [builder.use("type_text")], builder.use("union_type_" + spec.PRINTER_RESULT)
            ),
        )
    )
    return groups + [[statement] for statement in setup]


# The setup block (the types: `_setup_groups`) is made in SETUP_PARTS parts, a module each (SETUP_FILES, a `lower`
# block of its own): one block would be a single expression of some 50k nodes. A part is a run of the statement
# groups, cut by size (each about a SETUP_PARTS-th of the nodes); it imports the earlier parts whose bindings it reads
# and returns, as `setup`, its bindings this module or a later part reads.
SETUP_PARTS = 4
SETUP_FILES = ["jiff_llvm_setup_" + str(part + 1) + ".atz" for part in range(SETUP_PARTS)]


def _setup_parts(builder):
    """The setup's statements by part (SETUP_PARTS), each a list of statements."""
    groups = _setup_groups(builder)
    sizes = [kit.nodes(group) for group in groups]
    total = sum(sizes)
    parts = [[] for _ in range(SETUP_PARTS)]
    made = 0
    for group, size in zip(groups, sizes):
        parts[made * SETUP_PARTS // total] += group
        made += size
    return parts


def _part_names(parts):
    """The names each part (`_setup_parts`) binds."""
    return [
        [kit.name_bound(statement) for statement in part if kit.name_bound(statement) is not None] for part in parts
    ]


def setup_part(builder, part):
    """The module of the setup's part `part` (SETUP_FILES): its `setup`, the record of its bindings this module or a
    later part reads."""
    parts = _setup_parts(builder)
    bound = _part_names(parts)
    reads = set()
    for statement in parts[part]:
        reads |= kit.names_used(statement)
    setup = [statement for statement in _setup_imports(builder) if kit.name_bound(statement) in reads]
    for earlier in range(part):
        read = [name for name in bound[earlier] if name in reads]
        if not read:
            continue
        setup.append(builder.let("setup_" + str(earlier + 1), builder.import_local("setup", SETUP_FILES[earlier])))
        for name in read:
            setup.append(builder.let(name, builder.field(builder.use("setup_" + str(earlier + 1)), "setup", name)))
    setup += parts[part]
    later = set(setup_names())
    for statement in [statement for other in parts[part + 1 :] for statement in other]:
        later |= kit.names_used(statement)
    returned = [name for name in bound[part] if name in later]
    setup.append(builder.return_(builder.record(*[entry(name, builder.use(name)) for name in returned])))
    return [
        builder.let("setup", builder.lower(builder.module_builder.sequence(setup))),
        builder.return_(builder.record(entry("setup", builder.use("setup")))),
    ]


def module(builder):
    structs = spec.structs_for(REPRESENTATION, KIT)
    exported = setup_names()
    bound = _part_names(_setup_parts(builder))
    statements = [*_core_imports(builder), builder.let("library", builder.import_local("library", LIB))]
    for part, file in enumerate(SETUP_FILES):
        statements.append(builder.let("setup_" + str(part + 1), builder.import_local("setup", file)))
    for part, names in enumerate(bound):
        for name in names:
            if name in exported:
                statements.append(
                    builder.let(name, builder.field(builder.use("setup_" + str(part + 1)), "setup", name))
                )
    statements.append(builder.let("setup", builder.record(*[entry(name, builder.use(name)) for name in exported])))
    for name in core.text_operations():
        # a text constant of the bodies (core.Context.text_constant): its bytes, a data dependency
        dependency = builder.record(
            entry("name", builder.string("jiff_" + name)), entry("text", builder.string(core.text_of_operation(name)))
        )
        statements.append(
            builder.let(name, builder.call(builder.field(builder.use("library"), "c_string_dependency"), dependency))
        )
    for function in own_functions():
        declare(builder, statements, function)
    body = Body(builder)
    _tzdb_data(builder, statements)
    implementation_functions(builder, statements, body, own_functions(), _kit_functions(builder, body))
    declared = builder.record(
        entry("name", builder.string("jiff_text_to_string")),
        entry("parameters", builder.tuple(builder.string("text"))),
        entry("type", builder.use("function_type_text_to_string")),
    )
    statements.append(
        builder.let(
            "function_text_to_string", builder.call(builder.field(builder.use("library"), "function_declare"), declared)
        )
    )
    implementation(builder, statements, "function_text_to_string", builder.stage(_text_to_string(builder, body)))
    exports = function_exports(builder, own_functions())
    exports += [entry(TEXT_EXPORTS.get(name, name), builder.use(name)) for name in TEXT_BINDINGS]
    exports += [
        entry("text_to_string", builder.use("function_text_to_string")),
        entry("function_type_text_to_string", builder.use("function_type_text_to_string")),
    ]
    exports += [entry("tzdb", builder.use("type_tzdb"))]
    exports += [entry(struct.name, builder.use("struct_" + struct.name)) for struct in structs]
    exports += [entry(enum.name, builder.use("union_enum_" + enum.name)) for enum in spec.enums_for(KIT)]
    exports += [entry(name, builder.use("union_" + name)) for name, _ in kit.unions(KIT)]
    exports += [entry("option_" + type_, builder.use("option_" + type_)) for type_ in spec.options_for(KIT)]
    # what the now area's module builds on (now_native.py)
    exports += [entry("setup", builder.use("setup"))]
    exports += [
        entry("functions", builder.record(*[entry(name, builder.use("function_" + name)) for name in now_calls()]))
    ]
    exports += [entry("texts", builder.record(*[entry(name, builder.use(name)) for name in now_texts()]))]
    statements.append(builder.return_(builder.record(*exports)))
    return statements
