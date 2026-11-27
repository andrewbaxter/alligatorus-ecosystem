"""Builder layer shared by the good-ormning modules (good-ormning-<dialect>.atz): a small definition-set framework over
`SourceBuilder` and the helpers every dialect needs (byte-wise string order, quoting, hex, token lists, sorted keyed
lists, error collection).

A `Library` collects the declarations of one definition set and emits them in an order the compiler accepts: every type
is declared (records, unions, objects, interfaces) and every function declared before any body is defined, so bodies may
refer to anything; record fields, union variants, object fields and interface methods follow, then the bodies.

Names: the definition set is bound as `definer`; a record `x` as `record_x`, a union `union_x` (its variants
`variant_x_<tag>`), an object `object_x`, an interface `interface_x`, a function `function_x` (its value
`function_x.func`). Type specs (`type_`) are strings naming a primitive (`str`, `int`, `long`, `bool`, `double`,
`float`, `short`, `uint`, `ubyte`, `byte`, `unique`), `()` for the empty tuple, a declared name, or tuples `("list",
s)`, `("opt", s)`, `("map", k, v)`, `("tup", s...)`.

Bodies are labeled `method`: a value leaves a body only by `library.return_value(value)` (a bare `return` leaves the
innermost sequence).
"""

from ..source_builder import entry
from . import text_format

PRIMITIVES = {
    "str": lambda module_builder: module_builder.types_string(),
    "int": lambda module_builder: module_builder.types_int(),
    "long": lambda module_builder: module_builder.types_long(),
    "bool": lambda module_builder: module_builder.types_bool(),
    "double": lambda module_builder: module_builder.builtin("types", "double"),
    "float": lambda module_builder: module_builder.builtin("types", "float"),
    "short": lambda module_builder: module_builder.builtin("types", "short"),
    "uint": lambda module_builder: module_builder.builtin("types", "uint"),
    "ubyte": lambda module_builder: module_builder.builtin("types", "ubyte"),
    "byte": lambda module_builder: module_builder.types_byte(),
    "unique": lambda module_builder: module_builder.types_unique(),
    "int_box": lambda module_builder: module_builder.builtin("types", "int_box"),
    "bool_box": lambda module_builder: module_builder.builtin("types", "bool_box"),
}


def _spec_name(spec):
    """A name of the type spec `spec` (`Library.type_`'s aliases)."""
    if isinstance(spec, tuple):
        return spec[0] + "_" + "_".join(_spec_name(element) for element in spec[1:]) + "_end"
    return "unit" if spec == "()" else spec


def _bound_names(statements):
    """The names the statements `statements` bind, at any depth."""
    names = set()

    def walk(node):
        if isinstance(node, dict):
            variant = node.get("variant")
            if isinstance(variant, dict) and "bind" in variant:
                literal = variant["bind"]["name"]["variant"].get("literal")
                if literal is not None:
                    names.add(literal["str"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(statements)
    return names


class Library:
    def __init__(self, builder, prefix):
        self.builder = builder
        self.module_builder = builder.module_builder
        self.prefix = prefix
        self.kinds = {}
        self.functions = {}
        self.declaration_types = []
        self.declaration_functions = []
        self.shapes = []
        self.bodies = []
        self.label_count = 0
        # type alias name -> (spec, type expression): the module-level bindings of the primitive and container types
        self.type_aliases = {}

    # ---- declarations

    def _declare(self, name, kind):
        if name in self.kinds:
            raise ValueError("duplicate declaration " + name)
        self.kinds[name] = kind

    def record(self, name, fields):
        """A declared record: `fields` (name, spec) pairs."""
        builder = self.builder
        self._declare(name, "record")
        self.declaration_types.append(
            builder.let(
                "record_" + name,
                builder.call_method(builder.use("definer"), "record", builder.string(self.prefix + " " + name)),
            )
        )
        self.shapes.append(
            lambda: [
                builder.call_method(
                    builder.use("record_" + name),
                    "impl",
                    builder.record(*[entry(field_name, self.type_(field_spec)) for field_name, field_spec in fields]),
                )
            ]
        )

    def union(self, name, variants):
        """A union: `variants` (tag, spec or None for no payload) pairs."""
        builder = self.builder
        self._declare(name, "union")
        self.declaration_types.append(
            builder.let("union_" + name, builder.call_method_no_argument(builder.use("definer"), "union"))
        )

        def shape():
            out = []
            for tag, spec in variants:
                payload = builder.tuple() if spec is None else self.type_(spec)
                out.append(
                    builder.let(
                        "variant_" + name + "_" + tag,
                        builder.call_method(
                            builder.use("union_" + name),
                            "variant",
                            builder.record(entry("tag", builder.string(tag)), entry("type_ref", payload)),
                        ),
                    )
                )
            return out

        self.shapes.append(shape)

    def enum(self, name, tags):
        self.union(name, [(tag, None) for tag in tags])

    def object(self, name, fields, getters=True, getter_prefix=""):
        """An object over a record of `fields` (name, spec) pairs; `getters`: True for an accessor method per field
        (named like it, after `getter_prefix`), or a list of the fields that get one."""
        builder = self.builder
        self._declare(name, "object")
        self.declaration_types.append(
            builder.let("object_" + name, builder.define_object(builder.use("definer"), self.prefix + " " + name))
        )
        self.shapes.append(
            lambda: [
                builder.object_implementation(
                    builder.use("object_" + name),
                    builder.record(*[entry(field_name, self.type_(field_spec)) for field_name, field_spec in fields]),
                )
            ]
        )
        names = [field_name for field_name, _ in fields] if getters is True else (getters or [])
        specs = dict(fields)
        for field_name in names:
            self.method(
                name,
                getter_prefix + field_name,
                "()",
                specs[field_name],
                lambda field_name=field_name: [self.return_value(self.inner(field_name))],
            )

    def interface(self, name, methods):
        """An interface: `methods` (name, argument spec, result spec or None) triples."""
        builder = self.builder
        self._declare(name, "iface")
        self.declaration_types.append(
            builder.let("interface_" + name, builder.call_method_no_argument(builder.use("definer"), "interface"))
        )
        self.declaration_types.append(builder.interface_implementation(builder.use("interface_" + name), False))

        def shape():
            out = []
            for method_name, argument, result in methods:
                out.append(
                    builder.call_method(
                        builder.use("interface_" + name),
                        "func",
                        builder.record(
                            entry("name", builder.string(method_name)),
                            entry("arg", self.type_(argument)),
                            entry("ret", self._return_type(result)),
                            entry("exception_type", builder.module_builder.option_none_type()),
                        ),
                    )
                )
            return out

        self.shapes.append(shape)

    def function(self, name, argument, result, body):
        """A function of the set; `body()` yields the body statements; `result` None for one yielding nothing."""
        builder = self.builder
        if name in self.functions:
            raise ValueError("duplicate function " + name)
        self.functions[name] = True
        self.declaration_functions.append(
            builder.let("function_" + name, builder.define_function(builder.use("definer"), self.prefix + "." + name))
        )
        self.bodies.append(
            lambda: builder.function_implementation(
                builder.use("function_" + name),
                self.type_(argument),
                self._return_type(result),
                builder.option_type_none(),
                builder.stage(self.body(*body())),
            )
        )

    def method(self, object_name, name, argument, result, body):
        builder = self.builder
        self.bodies.append(
            lambda: builder.method_implementation(
                builder.use("object_" + object_name),
                name,
                self.type_(argument),
                self._return_type(result),
                builder.module_builder.option_none_type(),
                builder.stage(self.body(*body())),
            )
        )

    def implement_interface(self, object_name, interface, methods):
        """`methods`: (name, body) pairs, `body()` yielding the statements."""
        builder = self.builder
        self.bodies.append(
            lambda: builder.implement_interface(
                builder.use("object_" + object_name),
                self.type_(interface),
                *[(method_name, self.body(*body())) for method_name, body in methods],
            )
        )

    def _return_type(self, result):
        builder = self.builder
        return builder.option_type_none() if result is None else builder.option_type_some(self.type_(result))

    def emit(self):
        """The set's statements (after which `definitions` is finished)."""
        builder = self.builder
        out = [builder.let("definer", builder.define()), builder.option_type_let()]
        out += self.declaration_types
        out += self.declaration_functions
        defined = []
        for shape in self.shapes:
            defined += shape()
        defined += [body() for body in self.bodies]
        clashes = sorted(_bound_names(defined) & set(self.type_aliases))
        if clashes:
            raise ValueError("type aliases bound again: " + ", ".join(clashes))
        out += [builder.let(name, type_expr) for name, (_, type_expr) in self.type_aliases.items()]
        out += defined
        out.append(builder.finish(builder.use("definer")))
        return out

    # ---- types

    def type_(self, spec, lowered=False):
        """The type of `spec`; `lowered`: inside a body (declared types lowered). A primitive or container type is
        the module-level alias `spec_type_<name>` (`emit` binds them after the declarations)."""
        builder = self.builder
        if isinstance(spec, tuple) or spec in PRIMITIVES:
            name = "spec_type_" + _spec_name(spec)
            if name not in self.type_aliases:
                self.type_aliases[name] = (spec, self._type_expression(spec))
            elif self.type_aliases[name][0] != spec:
                raise ValueError("the type alias " + name + " names two specs")
            return builder.lower(builder.use(name)) if lowered else builder.use(name)
        return self._type_expression(spec, lowered)

    def _type_expression(self, spec, lowered=False):
        builder, module_builder = self.builder, self.module_builder
        if isinstance(spec, tuple):
            kind = spec[0]
            if kind == "list":
                return builder.list_type(self.type_(spec[1], lowered))
            if kind == "opt":
                return builder.call(module_builder.types_option(), self.type_(spec[1], lowered))
            if kind == "map":
                return builder.map_type(self.type_(spec[1], lowered), self.type_(spec[2], lowered))
            if kind == "tup":
                return builder.tuple(*[self.type_(element, lowered) for element in spec[1:]])
            raise ValueError(spec)
        if spec == "()":
            return builder.tuple()
        if spec in PRIMITIVES:
            return PRIMITIVES[spec](module_builder)
        kind = self.kinds.get(spec)
        if kind == "record":
            type_expr = builder.field(builder.use("record_" + spec), "type")
        elif kind == "union":
            type_expr = builder.field(builder.use("union_" + spec), "type")
        elif kind == "object":
            type_expr = builder.field(builder.use("object_" + spec), "type")
        elif kind == "iface":
            type_expr = builder.field(builder.use("interface_" + spec), "type")
        else:
            raise ValueError("unknown type spec " + repr(spec))
        return builder.lower(type_expr) if lowered else type_expr

    def type_lowered(self, spec):
        return self.type_(spec, True)

    # ---- body helpers

    def body(self, *statements):
        return self.module_builder.labeled("method", self.builder.sequence(*statements))

    def return_value(self, value):
        return self.module_builder.return_to("method", value)

    def return_nothing(self):
        return self.module_builder.return_label("method")

    def label(self, stem):
        self.label_count += 1
        return "__" + stem + str(self.label_count)

    def inner(self, *fields):
        return self.builder.field(self.builder.use("inner"), *fields)

    def arg(self, *fields):
        return self.builder.field(self.builder.use("arg"), *fields)

    def argument_element(self, i):
        """Element `i` of a tuple argument."""
        return self.module_builder.field(self.builder.use("arg"), self.builder.number(i))

    def tuple_element(self, tuple_, i):
        return self.module_builder.field(tuple_, self.builder.number(i))

    def function_value(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("function_" + name), "func"))

    def call(self, name, argument=None):
        return self.builder.call(self.function_value(name), self.builder.tuple() if argument is None else argument)

    def new(self, object_name, *pairs):
        return self.builder.call(
            self.builder.lower(self.builder.field(self.builder.use("object_" + object_name), "new")),
            self.builder.record(*pairs),
        )

    def make_record(self, record_name, *pairs):
        return self.module_builder.as_(self.builder.record(*pairs), self.type_lowered(record_name))

    def variant(self, union, tag, payload=None):
        builder = self.builder
        return self.module_builder.as_(
            builder.call(
                builder.lower(builder.use("variant_" + union + "_" + tag)),
                builder.tuple() if payload is None else payload,
            ),
            self.type_lowered(union),
        )

    def accessor(self, value, field):
        """The accessor `field` of the object `value`."""
        return self.builder.call_method_no_argument(value, field)

    def call_method(self, value, method, argument=None):
        return self.builder.call_method(value, method, self.builder.tuple() if argument is None else argument)

    def as_type(self, value, spec):
        """`value` as the (interface or option) type `spec`, inside a body."""
        return self.module_builder.as_(value, self.type_lowered(spec))

    def string(self, text):
        return self.builder.string_constant(text)

    def concatenate(self, *parts):
        return self.builder.concatenate(*[self.string(part) if isinstance(part, str) else part for part in parts])

    def true(self):
        return self.module_builder.as_(self.builder.boolean(True), self.module_builder.types_bool())

    def false(self):
        return self.module_builder.as_(self.builder.boolean(False), self.module_builder.types_bool())

    def int_(self, number):
        return self.builder.int_of(number)

    def long(self, number):
        return self.module_builder.as_(self.builder.number(number), self.module_builder.types_long())

    def new_list(self, spec, *elements):
        return self.builder.list_new(self.type_lowered(spec), *elements)

    def new_map(self, key_spec, value_spec):
        return self.builder.map_new(self.type_lowered(key_spec), self.type_lowered(value_spec))

    def some(self, spec, value):
        return self.builder.option_some(self.type_lowered(spec), value)

    def none(self, spec):
        return self.builder.option_none(self.type_lowered(spec))

    def cell(self, name, initial):
        """A mutable local: read `library.cell_value(name)`, write `library.cell_set(name, value)`."""
        return self.builder.let(name, self.builder.record(entry("value", initial)))

    def cell_value(self, name):
        return self.builder.field(self.builder.use(name), "value")

    def cell_set(self, name, value):
        return self.module_builder.set(self.cell_value(name), value)

    def length(self, list_):
        return self.builder.field(list_, "len")

    def get(self, list_, i):
        return self.builder.call_method(list_, "get", i)

    def list_set(self, list_, i, value):
        return self.builder.call_method(list_, "set", self.builder.tuple(i, value))

    def push(self, list_, value):
        return self.builder.push(list_, value)

    def add(self, left, right):
        return self.module_builder.operator_add(left, right)

    def sub(self, left, right):
        return self.module_builder.operator_sub(left, right)

    def equal(self, left, right):
        return self.builder.equal(left, right)

    def not_equal(self, left, right):
        return self.module_builder.operator_ne(left, right)

    def less(self, left, right):
        return self.module_builder.operator_lt(left, right)

    def not_(self, value):
        return self.builder.not_(value)

    def and_(self, *operands):
        """Short-circuit and."""
        out = operands[-1]
        for operand in reversed(operands[:-1]):
            out = self.builder.if_else(operand, out, self.false())
        return out

    def or_(self, *operands):
        """Short-circuit or."""
        out = operands[-1]
        for operand in reversed(operands[:-1]):
            out = self.builder.if_else(operand, self.true(), out)
        return out

    def if_(self, condition, *then):
        return self.builder.if_only(condition, self.builder.sequence(*then))

    def if_else(self, condition, then, else_):
        """A statement `if` with both arms (lists of statements)."""
        return self.builder.if_else(condition, self.builder.sequence(*then), self.builder.sequence(*else_))

    def if_value(self, condition, then, else_):
        """A value `if`."""
        return self.builder.if_else(condition, then, else_)

    def each(self, list_, name, *statements):
        return self.builder.foreach(list_, name, self.builder.sequence(*statements))

    def range_(self, count, name, *statements):
        """`for name in 0..count` (`count` an int)."""
        builder = self.builder
        label = self.label("range")
        return builder.sequence(
            self.cell(name + "_counter", self.int_(0)),
            self.module_builder.labeled(
                label,
                self.module_builder.loop(
                    builder.sequence(
                        self.if_(
                            self.not_(self.less(self.cell_value(name + "_counter"), count)),
                            self.module_builder.return_label(label),
                        ),
                        builder.let(name, self.cell_value(name + "_counter")),
                        self.cell_set(name + "_counter", self.add(self.cell_value(name + "_counter"), self.int_(1))),
                        *statements,
                    )
                ),
            ),
        )

    def match(self, value, bind, cases, fallback=None):
        """`cases`: (tag, expr) pairs; `fallback` an expr or None."""
        return self.builder.match_of(value, bind, fallback, *cases)

    def is_tag(self, value, tags):
        """Whether the union `value` is one of `tags`."""
        return self.builder.match_of(value, "_", self.false(), *[(tag, self.true()) for tag in tags])

    def option_or(self, value, bind, default):
        return self.builder.match_of(value, bind, None, ("some", self.builder.use(bind)), ("none", default))

    def is_some(self, value):
        return self.is_tag(value, ["some"])

    def unwrap(self, value, what):
        binding = self.label("unwrap")
        return self.builder.match_of(
            value,
            binding,
            None,
            ("some", self.builder.use(binding)),
            ("none", self.module_builder.panic(self.concatenate(self.prefix + ": " + what))),
        )

    def panic(self, *parts):
        return self.module_builder.panic(self.concatenate(self.prefix + ": ", *parts))

    def drop(self, value):
        """`value` evaluated as a statement, its value discarded."""
        return self.builder.sequence(self.builder.let("_drop", value))

    def log(self, value):
        return self.builder.call(self.module_builder.log(), value)

    def to_string(self, value):
        return self.builder.to_string(value)

    def join(self, list_, separator):
        return self.builder.join(list_, separator)

    def block_value(self, *statements_and_value):
        """A value made by statements: `library.block_value(statement..., value)`: the last element is the value."""
        label = self.label("value")
        *statements, value = statements_and_value
        return self.module_builder.labeled(
            label, self.builder.sequence(*statements, self.module_builder.return_to(label, value))
        )


def string_functions(library):
    """String helpers: `string_less((a, b))` (byte-wise UTF-8 order, which is code point order: Rust's `String`
    order), `string_replace((s, from, to))` (every occurrence of the one-byte `from` by `to`), `bytes_hex(bytes)`
    (lower-case hex), `utf8(bytes)` (a byte list as text, panicking when not UTF-8)."""
    builder, module_builder = library.builder, library.module_builder

    def byte_to_int(value):
        return module_builder.as_(value, module_builder.types_int())

    library.function(
        "string_less",
        ("tup", "str", "str"),
        "bool",
        lambda: [
            builder.let("left_bytes", builder.call(module_builder.eval_str_utf8(), library.argument_element(0))),
            builder.let("right_bytes", builder.call(module_builder.eval_str_utf8(), library.argument_element(1))),
            library.cell("i", library.int_(0)),
            library.each(
                builder.use("left_bytes"),
                "left_byte",
                library.if_(
                    library.not_(library.less(library.cell_value("i"), library.length(builder.use("right_bytes")))),
                    library.return_value(library.false()),
                ),
                builder.let("right_int", byte_to_int(library.get(builder.use("right_bytes"), library.cell_value("i")))),
                builder.let("left_int", byte_to_int(builder.use("left_byte"))),
                # bytes are signed: order them as unsigned
                builder.let(
                    "left_unsigned",
                    library.if_value(
                        library.less(builder.use("left_int"), library.int_(0)),
                        library.add(builder.use("left_int"), library.int_(256)),
                        builder.use("left_int"),
                    ),
                ),
                builder.let(
                    "right_unsigned",
                    library.if_value(
                        library.less(builder.use("right_int"), library.int_(0)),
                        library.add(builder.use("right_int"), library.int_(256)),
                        builder.use("right_int"),
                    ),
                ),
                library.if_(
                    library.less(builder.use("left_unsigned"), builder.use("right_unsigned")),
                    library.return_value(library.true()),
                ),
                library.if_(
                    library.less(builder.use("right_unsigned"), builder.use("left_unsigned")),
                    library.return_value(library.false()),
                ),
                library.cell_set("i", library.add(library.cell_value("i"), library.int_(1))),
            ),
            library.return_value(library.less(library.cell_value("i"), library.length(builder.use("right_bytes")))),
        ],
    )
    library.function(
        "utf8",
        ("list", "byte"),
        "str",
        lambda: [
            library.return_value(
                library.unwrap(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("arg")), "bytes are not UTF-8"
                )
            )
        ],
    )
    library.function(
        "string_replace",
        ("tup", "str", "str", "str"),
        "str",
        lambda: [
            builder.let(
                "from",
                byte_to_int(
                    library.get(
                        builder.call(module_builder.eval_str_utf8(), library.argument_element(1)), library.int_(0)
                    )
                ),
            ),
            builder.let("to", builder.call(module_builder.eval_str_utf8(), library.argument_element(2))),
            builder.let("out", builder.list_new(module_builder.types_byte())),
            library.each(
                builder.call(module_builder.eval_str_utf8(), library.argument_element(0)),
                "byte",
                library.if_else(
                    library.equal(byte_to_int(builder.use("byte")), builder.use("from")),
                    [
                        library.each(
                            builder.use("to"),
                            "replacement_byte",
                            library.push(builder.use("out"), builder.use("replacement_byte")),
                        )
                    ],
                    [library.push(builder.use("out"), builder.use("byte"))],
                ),
            ),
            library.return_value(library.call("utf8", builder.use("out"))),
        ],
    )
    digits = "0123456789abcdef"
    library.function(
        "bytes_hex",
        ("list", "ubyte"),
        "str",
        lambda: [
            builder.let("hex", builder.call(module_builder.eval_str_utf8(), builder.string(digits))),
            builder.let("out", builder.list_new(module_builder.types_byte())),
            library.each(
                builder.use("arg"),
                "byte",
                builder.let("byte_int", byte_to_int(builder.use("byte"))),
                library.push(
                    builder.use("out"),
                    library.get(
                        builder.use("hex"), module_builder.operator_div(builder.use("byte_int"), library.int_(16))
                    ),
                ),
                library.push(
                    builder.use("out"),
                    library.get(
                        builder.use("hex"), module_builder.operator_mod(builder.use("byte_int"), library.int_(16))
                    ),
                ),
            ),
            library.return_value(library.call("utf8", builder.use("out"))),
        ],
    )


# Rust's `str` Debug escapes (`char::escape_debug` without the single quote): (char, escape); backslash first
STRING_DEBUG_ESCAPES = [("\\", "\\\\"), ('"', '\\"'), ("\n", "\\n"), ("\r", "\\r"), ("\t", "\\t"), ("\0", "\\0")] + [
    (chr(code_point), "\\u{%x}" % code_point)
    for code_point in list(range(1, 32)) + [127]
    if chr(code_point) not in "\n\r\t"
]


def string_debug_function(library):
    """`string_debug(s)`: Rust's `{:?}` of a string (needs `string_functions`' `string_replace`)."""
    builder = library.builder
    library.function(
        "string_debug",
        "str",
        "str",
        lambda: [
            library.cell("escaped", builder.use("arg")),
            *[
                library.cell_set(
                    "escaped",
                    library.call(
                        "string_replace",
                        builder.tuple(library.cell_value("escaped"), library.string(character), library.string(escape)),
                    ),
                )
                for character, escape in STRING_DEBUG_ESCAPES
            ],
            library.return_value(library.concatenate('"', library.cell_value("escaped"), '"')),
        ],
    )


def tokens_object(library, quote, escape_quote):
    """`tokens`: the crate's `Tokens`, text built from pieces separated by single spaces. `s(text)` appends a piece,
    `id(name)` a quoted identifier (the quote doubled inside when `escape_quote`), `text(())` the text."""
    builder = library.builder
    library.object("tokens", [("parts", ("list", "str")), ("started", "bool")], getters=False)

    def separator():
        return library.if_(library.inner("started"), library.push(library.inner("parts"), library.string(" ")))

    def mark(text):
        return library.if_(
            library.not_(library.equal(text, library.string(""))),
            builder.module_builder.set(library.inner("started"), library.true()),
        )

    library.method(
        "tokens",
        "s",
        "str",
        None,
        lambda: [separator(), library.push(library.inner("parts"), builder.use("arg")), mark(builder.use("arg"))],
    )

    def quoted():
        if escape_quote:
            return library.call(
                "string_replace",
                builder.tuple(builder.use("arg"), library.string(quote), library.string(quote + quote)),
            )
        return builder.use("arg")

    library.method(
        "tokens",
        "id",
        "str",
        None,
        lambda: [
            separator(),
            library.push(library.inner("parts"), library.string(quote)),
            library.push(library.inner("parts"), quoted()),
            library.push(library.inner("parts"), library.string(quote)),
            builder.module_builder.set(library.inner("started"), library.true()),
        ],
    )
    library.method(
        "tokens", "text", "()", "str", lambda: [library.return_value(library.join(library.inner("parts"), ""))]
    )
    library.function(
        "tokens_new",
        "()",
        "tokens",
        lambda: [
            library.return_value(
                library.new("tokens", entry("parts", library.new_list("str")), entry("started", library.false()))
            )
        ],
    )


def new_tokens(library):
    """A new `tokens`."""
    return library.call("tokens_new")


def tokens_push(library, tokens, piece):
    """`tokens.s(piece)`, `piece` a string or an expr."""
    return library.call_method(tokens, "s", library.string(piece) if isinstance(piece, str) else piece)


def tokens_push_identifier(library, tokens, identifier):
    """`tokens.id(identifier)`, `identifier` a string or an expr."""
    return library.call_method(tokens, "id", library.string(identifier) if isinstance(identifier, str) else identifier)


def text(library, tokens):
    return library.call_method(tokens, "text")


def errors_object(library):
    """`errs`: the crate's `Errs`, collected error messages, each `PATH -- message` (path segments joined by `/`)."""
    builder = library.builder
    library.object("errs", [("messages", ("list", "str"))])
    library.method(
        "errs",
        "err",
        ("tup", ("list", "str"), "str"),
        None,
        lambda: [
            library.push(
                library.inner("messages"),
                library.concatenate(
                    library.join(library.argument_element(0), "/"), " -- ", library.argument_element(1)
                ),
            )
        ],
    )
    library.function(
        "errs_new",
        "()",
        "errs",
        lambda: [library.return_value(library.new("errs", entry("messages", library.new_list("str"))))],
    )
    library.function(
        "path_push",
        ("tup", ("list", "str"), "str"),
        ("list", "str"),
        lambda: [
            builder.let("out", library.new_list("str")),
            library.each(
                library.argument_element(0), "segment", library.push(builder.use("out"), builder.use("segment"))
            ),
            library.push(builder.use("out"), library.argument_element(1)),
            library.return_value(builder.use("out")),
        ],
    )


def sorted_put(library, list_, item, key_of):
    """Statements putting `item` into the list `list_` kept in `string_less` order of `key_of(x)` (a string expr),
    replacing an element with the same key (a `BTreeMap` insert)."""
    builder = library.builder
    prefix = library.label("sorted_put")
    return builder.sequence(
        builder.let(prefix + "_key", key_of(item)),
        builder.let(prefix + "_item", item),
        library.cell(prefix + "_found", library.false()),
        library.range_(
            library.length(list_),
            prefix + "i",
            library.if_(
                library.equal(key_of(library.get(list_, builder.use(prefix + "i"))), builder.use(prefix + "_key")),
                library.list_set(list_, builder.use(prefix + "i"), builder.use(prefix + "_item")),
                library.cell_set(prefix + "_found", library.true()),
            ),
        ),
        library.if_(
            library.not_(library.cell_value(prefix + "_found")),
            library.push(list_, builder.use(prefix + "_item")),
            library.cell(prefix + "j", library.sub(library.length(list_), library.int_(1))),
            builder.module_builder.labeled(
                prefix + "_loop",
                builder.module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(library.less(library.int_(0), library.cell_value(prefix + "j"))),
                            builder.module_builder.return_label(prefix + "_loop"),
                        ),
                        builder.let(
                            prefix + "_previous",
                            library.get(list_, library.sub(library.cell_value(prefix + "j"), library.int_(1))),
                        ),
                        library.if_(
                            library.not_(
                                library.call(
                                    "string_less",
                                    builder.tuple(
                                        builder.use(prefix + "_key"), key_of(builder.use(prefix + "_previous"))
                                    ),
                                )
                            ),
                            builder.module_builder.return_label(prefix + "_loop"),
                        ),
                        library.list_set(list_, library.cell_value(prefix + "j"), builder.use(prefix + "_previous")),
                        library.list_set(
                            list_,
                            library.sub(library.cell_value(prefix + "j"), library.int_(1)),
                            builder.use(prefix + "_item"),
                        ),
                        library.cell_set(prefix + "j", library.sub(library.cell_value(prefix + "j"), library.int_(1))),
                    )
                ),
            ),
        ),
    )


def _scan(library, list_, key_of, key, hit, miss):
    """The first element `x` of `list_` whose `key_of(x)` is `key` as `hit(x)`, else `miss`."""
    builder = library.builder
    prefix = library.label("scan")
    return builder.module_builder.labeled(
        prefix,
        builder.sequence(
            builder.let(prefix + "_key", key),
            library.each(
                list_,
                prefix + "_element",
                library.if_(
                    library.equal(key_of(builder.use(prefix + "_element")), builder.use(prefix + "_key")),
                    builder.module_builder.return_to(prefix, hit(builder.use(prefix + "_element"))),
                ),
            ),
            builder.module_builder.return_to(prefix, miss),
        ),
    )


def find(library, list_, key_of, key, spec):
    """The option of the first element of `list_` whose `key_of(x)` is `key` (`spec` the element type)."""
    return _scan(library, list_, key_of, key, lambda element: library.some(spec, element), library.none(spec))


def contains(library, list_, key_of, key):
    return _scan(library, list_, key_of, key, lambda element: library.true(), library.false())


def module(builder, name, quote, escape_quote, declares, exports):
    """A good-ormning library module: the set `name` with the shared string, text-format, tokens (identifiers quoted
    by `quote`, see `tokens_object`) and error helpers, then each of `declares(library)`; it returns `exports(library)`.
    """
    library = Library(builder, name)
    string_functions(library)
    string_debug_function(library)
    text_format.declare(library)
    tokens_object(library, quote, escape_quote)
    errors_object(library)
    for declare in declares:
        declare(library)
    top = library.emit()
    top.append(builder.return_(exports(library)))
    return top
