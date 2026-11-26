"""A mirror of the inarybay crate's schema-building API for porting its test schemas: a schema is written in Python
the way the crate's build scripts write it (`s.scope(...)`, `serial.fixed_range(...)`, `connect(a, b)`, objects
and enums named by type name) and run twice. The first run infers every port's type as the crate does (a net's
type is fixed by its first connection, an object field or a variant takes the type of what it is connected to)
and records the model the crate would generate: each object's fields and each enum's variants with their types.
The second run emits the statements (bindings prefixed by the schema's name): the themodel.atz model first (the
model `<name>_model`, handles `<name>_handle_<Name>`, fields `<name>_field_<Name>_<field>`, variants
`<name>_variant_<Name>_<Variant>`), then the inarybay.atz calls building the schema `<name>_schema` (`themodel` and
`inarybay` bound).

Types are tuples: ("bytes", n) a fixed byte array, ("bits", n) a bit field, ("int", signed, bits), ("bool",),
("float", bits), ("string",), ("vec",) a byte list, ("list", t), ("option", t), ("named", name). Values for a
model (`value(...)`) are Python values: ints, bools, floats, `bytes`, `str`, lists, `Some(x)`/`None` for options,
`Record(name, **fields)`, `Variant(union, variant, payload)`.
"""

import itertools

from ..source_builder import entry

RUST_INTS = {f"{sign}{bits}": ("int", sign == "i", bits) for sign in "ui" for bits in [8, 16, 32, 64]}


def rust_type(text):
    """A Rust type (as the crate's schemas write it in `quote!`) as a mirror type."""
    type_ = text.replace(" ", "")
    if type_ in RUST_INTS:
        return RUST_INTS[type_]
    if type_ == "bool":
        return ("bool",)
    if type_ in ("f32", "f64"):
        return ("float", int(type_[1:]))
    if type_ == "String":
        return ("string",)
    if type_ == "Vec<u8>":
        return ("vec",)
    if type_.startswith("Vec<") and type_.endswith(">"):
        return ("list", rust_type(type_[4:-1]))
    if type_.startswith("Option<") and type_.endswith(">"):
        return ("option", rust_type(type_[7:-1]))
    if type_.startswith("[u8;") and type_.endswith("]"):
        return ("bytes", int(type_[4:-1]))
    if type_.isidentifier():
        return ("named", type_)
    raise ValueError(text)


def width(bits):
    for candidate in [8, 16, 32, 64]:
        if bits <= candidate:
            return candidate
    raise ValueError(bits)


def data_of(type_):
    """The model type a value of a mirror type has (a fixed byte array is bytes, a bit field its unsigned int)."""
    if type_[0] == "bytes":
        return ("vec",)
    if type_[0] == "bits":
        return ("int", False, width(type_[1]))
    return type_


class Some:
    def __init__(self, value):
        self.value = value


class Record:
    def __init__(self, name, **fields):
        self.name = name
        self.fields = fields


class Variant:
    def __init__(self, union, variant, payload=None):
        self.union = union
        self.variant = variant
        self.payload = payload


class Net:
    def __init__(self):
        self.type = None
        self.ports = []


class Port:
    def __init__(self, mirror, expr_function, input_, constraint=("any",), type_=None, derive=None, name=""):
        self.mirror = mirror
        self.expr_function = expr_function
        self.input = input_
        self.constraint = constraint
        self.derive = derive
        self.name = name
        self.net = Net()
        self.net.ports.append(self)
        if type_ is not None:
            self.net.type = type_

    def expr(self):
        return self.expr_function()

    def type(self):
        if self.net.type is not None:
            return self.net.type
        if self.derive is not None:
            return self.derive()
        return None


def _accepts(constraint, type_):
    if constraint[0] == "any":
        return True
    if constraint[0] == "any_int":
        return type_[0] == "int"
    if constraint[0] == "bytes_or_bits":
        return type_[0] in ("bytes", "bits")
    return constraint[1] == type_


class Mirror:
    """One schema (`name` its label, the prefix of its emitted bindings)."""

    def __init__(self, builder, name, functions=None, big_endian=None):
        self.builder = builder
        self.name = name
        self.functions = functions or {}
        # the byte order of the ints `uint`/`sint`/`int_fields` make (a format has one): None for a schema that
        # names it per node
        self.big_endian = big_endian
        self.emitting = False
        self.ids = itertools.count()
        self.records = {}
        self.unions = {}
        self.objects = []
        self.enums = []
        self.statements = []
        self.scopes = []
        # the schema the nodes are made in: `<name>_schema`, or `<name>_<suffix>_schema` during a suffixed build of
        # `run_multi`
        self.schema_binding = f"{name}_schema"

    # --- bindings ---

    def fresh_name(self, prefix):
        return f"{self.name}_{prefix}{next(self.ids)}"

    def let(self, prefix, expr):
        """Emits `expr` bound to a fresh name (second run), returning the name."""
        binding = self.fresh_name(prefix)
        if self.emitting:
            self.statements.append(self.builder.let(binding, expr))
        return binding

    def statement(self, expr):
        if self.emitting:
            self.statements.append(expr)

    def inarybay_call(self, name, *arguments):
        builder = self.builder
        function = builder.field(builder.use("inarybay"), name)
        if len(arguments) == 1:
            return builder.call(function, arguments[0])
        return builder.call(function, builder.tuple(*arguments))

    def handle(self, name):
        return self.builder.use(f"{self.name}_handle_{name}")

    def ref(self, type_):
        """The themodel ref of a mirror type."""
        builder = self.builder

        def constructor(variant, *payload):
            return builder.call(
                builder.field(builder.use("themodel"), "ref", variant), payload[0] if payload else builder.tuple()
            )

        type_ = data_of(type_)
        if type_[0] == "vec":
            return constructor("bytes")
        if type_[0] == "int":
            return constructor(
                "int",
                builder.record(entry("signed", builder.boolean(type_[1])), entry("bits", builder.int_of(type_[2]))),
            )
        if type_[0] == "bool":
            return constructor("bool")
        if type_[0] == "float":
            return constructor("float", builder.record(entry("bits", builder.int_of(type_[1]))))
        if type_[0] == "string":
            return constructor("string")
        if type_[0] == "list":
            return constructor("list", self.ref(type_[1]))
        if type_[0] == "option":
            return constructor("option", self.ref(type_[1]))
        if type_[0] == "named":
            return constructor("named", self.handle(type_[1]))
        raise ValueError(type_)

    # --- running ---

    def run(self, build):
        """Runs `build(self)` twice; yields the statements (the model, then the schema bound as `<name>_schema`)."""
        head, rest = run_parts(self, build)
        return head + rest

    def reset(self, emitting):
        self.emitting = emitting
        self.ids = itertools.count()
        self.objects = []
        self.enums = []
        self.scopes = []
        self.statements = []
        return self

    def _bind_schema(self):
        self.statements.append(
            self.builder.let(self.schema_binding, self.inarybay_call("schema", self.builder.tuple()))
        )

    def _emit_model(self):
        builder = self.builder
        model_binding = f"{self.name}_model"
        self.statements.append(
            builder.let(
                model_binding, builder.call(builder.field(builder.use("themodel"), "model", "new"), builder.tuple())
            )
        )
        for name in list(self.records) + list(self.unions):
            self.statements.append(
                builder.let(
                    f"{self.name}_handle_{name}",
                    builder.call_method(
                        builder.use(model_binding),
                        "declare",
                        builder.record(entry("name", builder.string(name)), entry("description", builder.string(""))),
                    ),
                )
            )
        for name, fields in self.records.items():
            self.statements.append(builder.call_method(self.handle(name), "struct", builder.tuple()))
            for field_name, type_ in fields:
                if type_ is None:
                    raise ValueError(f"{self.name}: field {name}.{field_name} has no type")
                self.statements.append(
                    builder.let(
                        f"{self.name}_field_{name}_{field_name}",
                        builder.call_method(
                            self.handle(name),
                            "field",
                            builder.record(
                                entry("name", builder.string(field_name)),
                                entry("description", builder.string("")),
                                entry("type", self.ref(type_)),
                            ),
                        ),
                    )
                )
        for name, variants in self.unions.items():
            self.statements.append(builder.call_method(self.handle(name), "union", builder.tuple()))
            option_ref = builder.call(
                builder.module_builder.types_option(), builder.field(builder.use("themodel"), "ref", "type")
            )
            for variant_name, type_ in variants:
                payload = (
                    builder.call_method(option_ref, "none", builder.tuple())
                    if type_ is None
                    else builder.call_method(option_ref, "some", self.ref(type_))
                )
                self.statements.append(
                    builder.let(
                        f"{self.name}_variant_{name}_{variant_name}",
                        builder.call_method(
                            self.handle(name),
                            "variant",
                            builder.record(
                                entry("name", builder.string(variant_name)),
                                entry("description", builder.string("")),
                                entry("payload", payload),
                            ),
                        ),
                    )
                )
        self.statements.append(builder.call_method(builder.use(model_binding), "finish", builder.tuple()))

    # --- the crate's API ---

    def scope(self, id_, prefix="", read=True, write=True):
        builder = self.builder
        binding = self.let(
            "scope_",
            self.inarybay_call(
                "scope",
                builder.record(
                    entry("schema", builder.use(self.schema_binding)),
                    entry("id", builder.string(id_)),
                    entry("prefix", builder.string(prefix)),
                    entry("read", builder.boolean(read)),
                    entry("write", builder.boolean(write)),
                ),
            ),
        )
        scope = Scope(self, binding)
        self.scopes.append((prefix, scope))
        return scope

    def procedure(self, id_):
        builder = self.builder
        binding = self.let(
            "procedure",
            self.inarybay_call(
                "procedure",
                builder.record(entry("schema", builder.use(self.schema_binding)), entry("id", builder.string(id_))),
            ),
        )
        return Scope(self, binding, procedure=True)

    def connect(self, first, second):
        if first.input == second.input:
            raise ValueError(f"connect {first.name} {second.name}: same direction")
        out, input_port = (second, first) if first.input else (first, second)
        output_type, input_type = out.type(), input_port.type()
        if output_type is not None and input_type is not None:
            if output_type != input_type:
                raise ValueError(
                    f"{self.name}: type mismatch {out.name} {output_type} / {input_port.name} {input_type}"
                )
            type_ = output_type
        elif output_type is not None:
            if not _accepts(input_port.constraint, output_type):
                raise ValueError(f"{self.name}: {input_port.name} does not accept {output_type}")
            type_ = output_type
        elif input_type is not None:
            if not _accepts(out.constraint, input_type):
                raise ValueError(f"{self.name}: {out.name} does not accept {input_type}")
            type_ = input_type
        else:
            raise ValueError(f"{self.name}: neither {out.name} nor {input_port.name} has a type")
        if out.net is not input_port.net:
            net = Net()
            net.type = type_
            net.ports = out.net.ports + input_port.net.ports
            for port in net.ports:
                port.net = net
        self.statement(self.inarybay_call("connect", out.expr(), input_port.expr()))

    def function(self, name):
        """A target function of the test module, by name."""
        return self.functions[name]

    # --- fixed-width ints in the schema's byte order ---

    def _integer_port(self, scope, id_, byte_count, signed):
        if self.big_endian is None:
            raise ValueError(f"{self.name}: no byte order")
        integer_node = scope.int(id_, "big" if self.big_endian else "little", signed)
        self.connect(scope.serial().fixed_range(f"{id_}_bytes", byte_count).port(), integer_node.input())
        return integer_node.output()

    def unsigned_integer(self, scope, id_, byte_count):
        """An unsigned int of the next `byte_count` bytes (the range node `<id_>_bytes`): its output port."""
        return self._integer_port(scope, id_, byte_count, False)

    def signed_integer(self, scope, id_, byte_count):
        """A signed int of the next `byte_count` bytes: its output port."""
        return self._integer_port(scope, id_, byte_count, True)

    def integer_fields(self, scope, object_node, specs, prefix):
        """Int fields of `object_node` read in order: (name, bytes) unsigned or (name, bytes, True) signed; node ids are
        `<prefix>_<name>` (unique among the scopes sharing values: an enum's variants)."""
        for spec in specs:
            name, byte_count = spec[0], spec[1]
            self.connect(
                self._integer_port(scope, f"{prefix}_{name}", byte_count, len(spec) > 2), object_node.field(name)
            )


def _port_field(mirror, binding, field):
    return lambda: mirror.builder.field(mirror.builder.use(binding), field)


class Node:
    def __init__(self, mirror, binding):
        self.mirror = mirror
        self.binding = binding

    def port(self, field, input_, constraint=("any",), type_=None, derive=None):
        return Port(
            self.mirror,
            _port_field(self.mirror, self.binding, field),
            input_,
            constraint,
            type_,
            derive,
            name=f"{self.binding}.{field}",
        )


class Custom(Node):
    def __init__(self, mirror, binding, out_type=None, context_only=False):
        super().__init__(mirror, binding)
        self.context_only = context_only
        self._output = None if out_type is None else self.port("output", False, type_=out_type)
        self.inputs = []

    def output(self):
        return self._output

    def _add(self, function_name, name, type_=None):
        mirror, builder = self.mirror, self.mirror.builder
        arguments = [
            entry("node", builder.field(builder.use(self.binding), "node")),
            entry("name", builder.string(name)),
        ]
        if type_ is not None:
            arguments.append(entry("type", mirror.ref(type_)))
        binding = mirror.let("input_", mirror.inarybay_call(function_name, builder.record(*arguments)))
        port = Port(
            mirror,
            lambda: builder.use(binding),
            True,
            ("any",) if type_ is None else ("exact", type_),
            name=f"{self.binding}.{name}",
        )
        self.inputs.append(port)
        return port

    def input(self, name):
        return self._add("input", name)

    def input_typed(self, name, type_):
        return self._add("input_typed", name, type_)

    def context(self, name):
        return self._add("context", name)


class ObjectNode(Node):
    def __init__(self, mirror, binding, type_name):
        super().__init__(mirror, binding)
        self.type_name = type_name
        self.fields = {}
        self.order = []
        self._output = self.port("output", False, type_=("named", type_name))

    def output(self):
        return self._output

    def field(self, name):
        mirror, builder = self.mirror, self.mirror.builder
        if mirror.emitting:
            binding = mirror.let(
                "field_port_",
                mirror.inarybay_call(
                    "field",
                    builder.record(
                        entry("obj", builder.field(builder.use(self.binding), "node")),
                        entry("field", builder.use(f"{mirror.name}_field_{self.type_name}_{name}")),
                    ),
                ),
            )
            port = Port(mirror, lambda: builder.use(binding), True, name=f"{self.binding}.{name}")
            known = dict(mirror.records[self.type_name])[name]
            port.net.type = known
        else:
            mirror.let("field_port_", None)
            port = Port(mirror, lambda: None, True, name=f"{self.binding}.{name}")
        self.fields[name] = port
        self.order.append(name)
        return port


class Enum(Node):
    def __init__(self, mirror, binding, scope, type_name):
        super().__init__(mirror, binding)
        self.scope = scope
        self.type_name = type_name
        self._tag = self.port("tag", True)
        self._output = self.port("output", False, type_=("named", type_name))
        self.variants = []
        self.default_ = None

    def tag(self):
        return self._tag

    def output(self):
        return self._output

    def _tag_value(self, value):
        """A tag literal as a constv (`tag_int`, `tag_bool`, `tag_string`, `tag_bytes`)."""
        return tag_value(self.mirror, value)

    def variant(self, id_, name, tag):
        mirror, builder = self.mirror, self.mirror.builder
        binding = mirror.let(
            "variant_scope_",
            mirror.inarybay_call(
                "variant",
                builder.record(
                    entry("enum_", builder.field(builder.use(self.binding), "node")),
                    entry("id", builder.string(id_)),
                    entry(
                        "variant",
                        (
                            builder.use(f"{mirror.name}_variant_{self.type_name}_{name}")
                            if mirror.emitting
                            else builder.tuple()
                        ),
                    ),
                    entry("tag", self._tag_value(tag)),
                ),
            ),
        )
        scope = Scope(mirror, binding, parent=self.scope)
        self.variants.append((name, scope))
        return scope

    def variant_unit(self, name, tag):
        mirror, builder = self.mirror, self.mirror.builder
        mirror.statement(
            mirror.inarybay_call(
                "variant_unit",
                builder.record(
                    entry("enum_", builder.field(builder.use(self.binding), "node")),
                    entry(
                        "variant",
                        (
                            builder.use(f"{mirror.name}_variant_{self.type_name}_{name}")
                            if mirror.emitting
                            else builder.tuple()
                        ),
                    ),
                    entry("tag", self._tag_value(tag)),
                ),
            )
        )
        self.variants.append((name, None))

    def default(self, id_, name):
        mirror, builder = self.mirror, self.mirror.builder
        tag_type = self._tag.type()
        binding = mirror.let(
            "default_variant_",
            mirror.inarybay_call(
                "default",
                builder.record(
                    entry("enum_", builder.field(builder.use(self.binding), "node")),
                    entry("id", builder.string(id_)),
                    entry(
                        "variant",
                        (
                            builder.use(f"{mirror.name}_variant_{self.type_name}_{name}")
                            if mirror.emitting
                            else builder.tuple()
                        ),
                    ),
                ),
            ),
        )
        scope = Scope(
            mirror, f"{binding}__scope", parent=self.scope, expr=lambda: builder.field(builder.use(binding), "scope")
        )
        dummy = Port(mirror, _port_field(mirror, binding, "tag"), False, type_=tag_type, name=f"{binding}.tag")
        self.default_ = (name, scope)
        return scope, OutputNode(dummy)

    def variant_types(self):
        out = [(name, None if scope is None else scope.root_type()) for name, scope in self.variants]
        if self.default_ is not None:
            out.append((self.default_[0], self.default_[1].root_type()))
        return out


class OutputNode:
    """A node with just an output (the crate's NodeEnumDummy)."""

    def __init__(self, port):
        self._port = port

    def output(self):
        return self._port


def tag_value(mirror, value):
    builder = mirror.builder
    if isinstance(value, bool):
        return mirror.inarybay_call("tag_bool", builder.boolean(value))
    if isinstance(value, int):
        return mirror.inarybay_call(
            "tag_int", builder.module_builder.as_(builder.number(value), builder.module_builder.types_long())
        )
    if isinstance(value, str):
        return mirror.inarybay_call("tag_string", builder.string(value))
    if isinstance(value, (bytes, bytearray)):
        ubyte = builder.module_builder.builtin("types", "ubyte")
        return mirror.inarybay_call(
            "tag_bytes",
            builder.list_new(ubyte, *[builder.module_builder.as_(builder.number(byte), ubyte) for byte in value]),
        )
    raise ValueError(value)


class Scope:
    def __init__(self, mirror, binding, parent=None, procedure=False, expr=None):
        self.mirror = mirror
        self.binding = binding
        self.parent = parent
        self.procedure = procedure
        self.root = None
        self._expr = expr

    def expr(self):
        return self._expr() if self._expr is not None else self.mirror.builder.use(self.binding)

    def root_type(self):
        return None if self.root is None else self.root.type()

    def serial(self):
        return Serial(self)

    def _scope_id(self, id_, *more):
        builder = self.mirror.builder
        return builder.record(entry("scope", self.expr()), entry("id", builder.string(id_)), *more)

    def param(self, name, type_text):
        mirror, builder = self.mirror, self.mirror.builder
        type_ = rust_type(type_text)
        binding = mirror.let(
            "parameter",
            mirror.inarybay_call(
                "param",
                builder.record(
                    entry("scope", self.expr()), entry("name", builder.string(name)), entry("type", mirror.ref(type_))
                ),
            ),
        )
        return Port(mirror, lambda: builder.use(binding), False, type_=type_, name=f"param {name}")

    def int(self, id_, endian, signed):
        mirror, builder = self.mirror, self.mirror.builder
        binding = mirror.let(
            "int",
            mirror.inarybay_call(
                "int",
                self._scope_id(
                    id_, entry("big", builder.boolean(endian == "big")), entry("signed", builder.boolean(signed))
                ),
            ),
        )
        node = Node(mirror, binding)
        input_port = node.port("input", True, ("bytes_or_bits",))

        def out_type():
            type_ = input_port.type()
            if type_ is None:
                return None
            bits = type_[1] * 8 if type_[0] == "bytes" else type_[1]
            return ("int", signed, width(bits))

        out = node.port("output", False, ("any_int",), derive=out_type)
        node.input = lambda: input_port
        node.output = lambda: out
        return node

    def _named(self, function_name, id_, type_name):
        """A node of `function_name` over the model type `type_name` (its handle once emitting)."""
        mirror = self.mirror
        return mirror.let(
            function_name,
            mirror.inarybay_call(
                function_name,
                self._scope_id(
                    id_, entry("type", mirror.handle(type_name) if mirror.emitting else mirror.builder.tuple())
                ),
            ),
        )

    def object(self, id_, type_name):
        mirror = self.mirror
        object_node = ObjectNode(mirror, self._named("object", id_, type_name), type_name)
        mirror.objects.append(object_node)
        return object_node

    def rust_root(self, port):
        mirror, builder = self.mirror, self.mirror.builder
        root_in = Port(mirror, lambda: None, True, name=f"{self.binding} root")
        # the root node's input takes the port's type (as `root` connects them)
        root_in.net = port.net
        port.net.ports.append(root_in)
        self.root = port
        mirror.statement(
            mirror.inarybay_call("root", builder.record(entry("scope", self.expr()), entry("port", port.expr())))
        )

    def _typed_custom(self, function_name, id_, type_text, functions, context_only=False):
        """A custom-like node of `function_name` over the Rust type `type_text`, its functions `functions` ((field,
        name))."""
        mirror = self.mirror
        fields = [entry("type", mirror.ref(rust_type(type_text)))] + [
            entry(field, mirror.function(name)) for field, name in functions
        ]
        binding = mirror.let(function_name, mirror.inarybay_call(function_name, self._scope_id(id_, *fields)))
        return Custom(mirror, binding, rust_type(type_text), context_only=context_only)

    def custom(self, id_, type_text, read, write):
        return self._typed_custom("custom", id_, type_text, [("read", read), ("write", write)])

    def derive(self, id_, type_text, code):
        return self._typed_custom("derive", id_, type_text, [("code", code)], context_only=True)

    def check(self, id_, code):
        mirror = self.mirror
        binding = mirror.let(
            "check", mirror.inarybay_call("check", self._scope_id(id_, entry("code", mirror.function(code))))
        )
        return Custom(mirror, binding)

    def computed(self, id_, check, compute):
        mirror = self.mirror
        binding = mirror.let(
            "computed",
            mirror.inarybay_call(
                "computed",
                self._scope_id(id_, entry("check", mirror.function(check)), entry("compute", mirror.function(compute))),
            ),
        )
        return Custom(mirror, binding)

    def assert_eq(self, id_, left, right):
        mirror = self.mirror
        mirror.let(
            "assert_equal",
            mirror.inarybay_call("assert_eq", self._scope_id(id_, entry("a", left.expr()), entry("b", right.expr()))),
        )

    def _over(self, function_name, id_, serial, out_type, *more):
        mirror = self.mirror
        binding = mirror.let(
            function_name,
            mirror.inarybay_call(function_name, self._scope_id(id_, entry("serial", serial.expr()), *more)),
        )
        input_port = Port(mirror, lambda: None, True)
        infer_connection_types(serial, input_port)
        return OutputNode(Node(mirror, binding).port("output", False, type_=out_type))

    def bool(self, id_, serial):
        return self._over("bool", id_, serial, ("bool",))

    def float(self, id_, serial, endian):
        type_ = serial.type()
        if type_ not in (("bytes", 4), ("bytes", 8)):
            raise ValueError(f"float over {type_}")
        return self._over(
            "float", id_, serial, ("float", type_[1] * 8), entry("big", self.mirror.builder.boolean(endian == "big"))
        )

    def string_utf8(self, id_, serial):
        return self._over("string_utf8", id_, serial, ("string",))

    def const_(self, id_, serial, value):
        mirror = self.mirror
        mirror.let(
            "constant_",
            mirror.inarybay_call(
                "const_", self._scope_id(id_, entry("serial", serial.expr()), entry("value", tag_value(mirror, value)))
            ),
        )
        infer_connection_types(serial, Port(mirror, lambda: None, True))


def infer_connection_types(out, input_port):
    """Type inference for a connection a convenience constructor makes inside the library."""
    type_ = out.type()
    if type_ is None:
        raise ValueError(f"{out.name} has no type yet")
    if input_port.net is not out.net:
        out.net.ports.append(input_port)
        input_port.net = out.net
        out.net.type = type_


class Range:
    def __init__(self, scope, binding, length, cursor=None, most_significant_first=False):
        self.scope = scope
        self.mirror = scope.mirror
        self.binding = binding
        self.length = length
        self.cursor = [0] if cursor is None else cursor
        self.most_significant_first = most_significant_first

    def _sub_type(self, start, byte_count, bits):
        if bits == 0 and start % 8 == 0:
            return ("bytes", byte_count)
        return ("bits", byte_count * 8 + bits)

    def port(self):
        mirror, builder = self.mirror, self.mirror.builder
        binding = mirror.let("range_port_", mirror.inarybay_call("range_port", builder.use(self.binding)))
        return Port(
            mirror, lambda: builder.use(binding), False, type_=("bytes", self.length), name=f"{self.binding}.port"
        )

    def msb_first(self):
        mirror, builder = self.mirror, self.mirror.builder
        binding = mirror.let(
            "range_most_significant_bit_first", mirror.inarybay_call("range_msb_first", builder.use(self.binding))
        )
        return Range(self.scope, binding, self.length, [self.cursor[0]], True)

    def sub(self, byte_count, bits):
        mirror, builder = self.mirror, self.mirror.builder
        start = self.cursor[0]
        self.cursor[0] += byte_count * 8 + bits
        binding = mirror.let(
            "subrange",
            mirror.inarybay_call(
                "range_sub",
                builder.record(
                    entry("range", builder.use(self.binding)),
                    entry("bytes", builder.int_of(byte_count)),
                    entry("bits", builder.int_of(bits)),
                ),
            ),
        )
        return Port(
            mirror,
            lambda: builder.use(binding),
            False,
            type_=self._sub_type(start, byte_count, bits),
            name=f"{self.binding}.sub",
        )

    def sub_at(self, start_bytes, start_bits, byte_count, bits):
        mirror, builder = self.mirror, self.mirror.builder
        binding = mirror.let(
            "subrange_at",
            mirror.inarybay_call(
                "range_sub_at",
                builder.record(
                    entry("range", builder.use(self.binding)),
                    entry("start_bytes", builder.int_of(start_bytes)),
                    entry("start_bits", builder.int_of(start_bits)),
                    entry("bytes", builder.int_of(byte_count)),
                    entry("bits", builder.int_of(bits)),
                ),
            ),
        )
        return Port(
            mirror,
            lambda: builder.use(binding),
            False,
            type_=self._sub_type(start_bytes * 8 + start_bits, byte_count, bits),
            name=f"{self.binding}.sub_at",
        )

    # a range's own port (the crate converts `Range` into the port over all of it in some calls)
    def expr(self):
        return self.port().expr()


class Serial:
    def __init__(self, scope):
        self.scope = scope
        self.mirror = scope.mirror

    def _scope_id(self, id_, *more):
        return self.scope._scope_id(id_, *more)

    def fixed_range(self, id_, node):
        mirror = self.mirror
        binding = mirror.let(
            "fixed_range_",
            mirror.inarybay_call("fixed_range", self._scope_id(id_, entry("bytes", mirror.builder.int_of(node)))),
        )
        return Range(self.scope, binding, node)

    def align(self, id_, shift, alignment):
        mirror = self.mirror
        mirror.statement(
            mirror.inarybay_call(
                "align",
                self._scope_id(
                    id_,
                    entry("shift", mirror.builder.int_of(shift)),
                    entry("alignment", mirror.builder.int_of(alignment)),
                ),
            )
        )

    def _bytes_node(self, function_name, id_, *more, with_length=False):
        mirror = self.mirror
        binding = mirror.let(function_name, mirror.inarybay_call(function_name, self._scope_id(id_, *more)))
        node = Node(mirror, binding)
        out = node.port("output", False, type_=("vec",))
        node.output = lambda: out
        if with_length:
            length_port = node.port("len", True, ("any_int",))
            node.len = lambda: length_port
        return node

    def dynamic_bytes(self, id_):
        return self._bytes_node("dynamic_bytes", id_, with_length=True)

    def delimited_bytes(self, id_, delimiter):
        builder = self.mirror.builder
        ubyte = builder.module_builder.builtin("types", "ubyte")
        return self._bytes_node(
            "delimited_bytes",
            id_,
            entry(
                "delimiter",
                builder.list_new(
                    ubyte, *[builder.module_builder.as_(builder.number(byte), ubyte) for byte in delimiter]
                ),
            ),
        )

    def remaining_bytes(self, id_):
        return self._bytes_node("remaining_bytes", id_)

    def varint(self, id_, zigzag):
        mirror = self.mirror
        binding = mirror.let(
            "varint",
            mirror.inarybay_call("varint", self._scope_id(id_, entry("zigzag", mirror.builder.boolean(zigzag)))),
        )
        node = Node(mirror, binding)
        out = node.port("output", False, type_=("int", zigzag, 64))
        node.output = lambda: out
        return node

    def _nested(self, function_name, id_, ports, out_wrap, *more):
        """A nesting node: `ports` (name, input, constraint, type) of its record; the element scope; `out_wrap(type_)`
        the output type over the element root's type."""
        mirror, builder = self.mirror, self.mirror.builder
        binding = mirror.let(function_name, mirror.inarybay_call(function_name, self._scope_id(id_, *more)))
        node = Node(mirror, binding)
        element = Scope(
            mirror,
            f"{binding}__element",
            parent=self.scope,
            expr=lambda: builder.field(builder.use(binding), "element"),
        )

        def out_type():
            element_root_type = element.root_type()
            return None if element_root_type is None else out_wrap(element_root_type)

        out = node.port("output", False, derive=out_type)
        node.output = lambda: out
        for name, input_, constraint, type_ in ports:
            port = node.port(name, input_, constraint, type_)
            setattr(node, name, (lambda bound_port: lambda: bound_port)(port))
        return node, element

    def dynamic_array(self, id_):
        return self._nested(
            "dynamic_array", id_, [("len", True, ("any_int",), None)], lambda type_: ("list", data_of(type_))
        )

    def fixed_array(self, id_, count):
        return self._nested(
            "fixed_array",
            id_,
            [],
            lambda type_: ("list", data_of(type_)),
            entry("count", self.mirror.builder.int_of(count)),
        )

    def remaining_array(self, id_):
        return self._nested("remaining_array", id_, [], lambda type_: ("list", data_of(type_)))

    def array_until(self, id_):
        return self._nested(
            "array_until", id_, [("stop", True, ("exact", ("bool",)), None)], lambda type_: ("list", data_of(type_))
        )

    def captured(self, id_):
        return self._nested("captured", id_, [("bytes", False, ("any",), ("vec",))], lambda type_: type_)

    def at(self, id_):
        return self._nested("at", id_, [("pos", True, ("any_int",), None)], lambda type_: type_)

    def at_end(self, id_):
        return self._nested("at_end", id_, [("pos", True, ("any_int",), None)], lambda type_: type_)

    def scan_back(self, id_, signature, max_distance):
        builder = self.mirror.builder
        ubyte = builder.module_builder.builtin("types", "ubyte")
        return self._nested(
            "scan_back",
            id_,
            [],
            lambda type_: type_,
            entry(
                "signature",
                builder.list_new(
                    ubyte, *[builder.module_builder.as_(builder.number(byte), ubyte) for byte in signature]
                ),
            ),
            entry(
                "max_distance",
                builder.module_builder.as_(builder.number(max_distance), builder.module_builder.types_long()),
            ),
        )

    def option(self, id_):
        return self._nested(
            "option", id_, [("present", True, ("exact", ("bool",)), None)], lambda type_: ("option", data_of(type_))
        )

    def sized(self, id_):
        return self._nested("sized", id_, [("len", True, ("any_int",), None)], lambda type_: type_)

    def enum_(self, id_, type_name):
        mirror = self.mirror
        enum_node = Enum(mirror, self.scope._named("enum_", id_, type_name), self.scope, type_name)
        mirror.enums.append(enum_node)
        return enum_node

    def call(self, id_, procedure):
        mirror, builder = self.mirror, self.mirror.builder
        binding = mirror.let(
            "call", mirror.inarybay_call("call", self._scope_id(id_, entry("procedure", procedure.expr())))
        )
        node = Node(mirror, binding)
        out = node.port("output", False, derive=procedure.root_type)
        node.output = lambda: out

        def param(name, type_=None):
            parameter_binding = mirror.let(
                "call_parameter",
                mirror.inarybay_call(
                    "call_param",
                    builder.record(
                        entry("call", builder.field(builder.use(binding), "node")), entry("name", builder.string(name))
                    ),
                ),
            )
            return Port(mirror, lambda: builder.use(parameter_binding), True, name=f"{binding}.{name}")

        node.param = param
        return node

    def custom(self, id_, type_text, read, write):
        return self.scope._typed_custom("serial_custom", id_, type_text, [("read", read), ("write", write)])


def type_expr(mirror, setup, type_):
    """The target type of a mirror type in the test module (`setup` the staged setup's record:
    `<schema>_type_<Name>`)."""
    builder = mirror.builder
    type_ = data_of(type_)
    names = {(signed, bits): ("" if not signed else "") for signed in [True, False] for bits in [8]}
    del names
    if type_[0] == "int":
        base = {8: "byte", 16: "short", 32: "int", 64: "long"}[type_[2]]
        return builder.module_builder.builtin("types", base if type_[1] else "u" + base)
    if type_[0] == "vec":
        return builder.list_type(builder.module_builder.builtin("types", "ubyte"))
    if type_[0] == "bool":
        return builder.module_builder.types_bool()
    if type_[0] == "float":
        return builder.types_float() if type_[1] == 32 else builder.types_double()
    if type_[0] == "string":
        return builder.module_builder.types_string()
    if type_[0] == "list":
        return builder.list_type(type_expr(mirror, setup, type_[1]))
    if type_[0] == "option":
        return builder.call(builder.module_builder.types_option(), type_expr(mirror, setup, type_[1]))
    if type_[0] == "named":
        return builder.field(setup, f"{mirror.name}_type_{type_[1]}")
    raise ValueError(type_)


def value(mirror, setup, type_, python_value):
    """A value of the mirror type `type_` in the test module."""
    builder = mirror.builder
    type_ = data_of(type_)
    if type_[0] == "named":
        name = type_[1]
        if name in mirror.records:
            if not isinstance(python_value, Record) or python_value.name != name:
                raise ValueError(f"{name} value expected, got {python_value}")
            fields = dict(mirror.records[name])
            if set(fields) != set(python_value.fields):
                raise ValueError(f"{name}: fields {sorted(fields)} vs {sorted(python_value.fields)}")
            return builder.module_builder.as_(
                builder.record(
                    *[
                        entry(field, value(mirror, setup, field_type, python_value.fields[field]))
                        for field, field_type in mirror.records[name]
                    ]
                ),
                type_expr(mirror, setup, type_),
            )
        variants = dict(mirror.unions[name])
        if not isinstance(python_value, Variant) or python_value.union != name:
            raise ValueError(f"{name} variant expected, got {python_value}")
        payload_type = variants[python_value.variant]
        payload = builder.tuple() if payload_type is None else value(mirror, setup, payload_type, python_value.payload)
        return builder.call(
            builder.field(builder.use("themodel_dynamic"), "make"),
            builder.tuple(
                builder.field(setup, "graph_" + mirror.name),
                builder.field(setup, f"{mirror.name}_variant_{name}_{python_value.variant}"),
                payload,
            ),
        )
    if type_[0] == "int":
        return builder.module_builder.as_(builder.number(python_value), type_expr(mirror, setup, type_))
    if type_[0] == "vec":
        ubyte = builder.module_builder.builtin("types", "ubyte")
        return builder.list_new(
            ubyte, *[builder.module_builder.as_(builder.number(byte), ubyte) for byte in python_value]
        )
    if type_[0] == "bool":
        return builder.module_builder.as_(builder.boolean(python_value), builder.module_builder.types_bool())
    if type_[0] == "float":
        return builder.module_builder.as_(builder.number(python_value), type_expr(mirror, setup, type_))
    if type_[0] == "string":
        return builder.string(python_value)
    if type_[0] == "list":
        return builder.list_new(
            type_expr(mirror, setup, type_[1]), *[value(mirror, setup, type_[1], element) for element in python_value]
        )
    if type_[0] == "option":
        option_type = builder.call(builder.module_builder.types_option(), type_expr(mirror, setup, type_[1]))
        if python_value is None:
            return builder.call_method(option_type, "none", builder.tuple())
        return builder.call_method(option_type, "some", value(mirror, setup, type_[1], python_value.value))
    raise ValueError(type_)


def exports(mirror):
    """The setup record's entries for a mirror schema: its types and variant handles (and its graph and codec, bound
    by the caller as `graph_<name>`/`codec_<name>`)."""
    builder = mirror.builder
    out = []
    for name in mirror.records:
        out.append(
            entry(
                f"{mirror.name}_type_{name}",
                builder.call_method(builder.use("graph_" + mirror.name), "type", mirror.handle(name)),
            )
        )
    for name, variants in mirror.unions.items():
        out.append(
            entry(
                f"{mirror.name}_type_{name}",
                builder.call_method(builder.use("graph_" + mirror.name), "type", mirror.handle(name)),
            )
        )
        for variant_name, _ in variants:
            out.append(
                entry(
                    f"{mirror.name}_variant_{name}_{variant_name}",
                    builder.use(f"{mirror.name}_variant_{name}_{variant_name}"),
                )
            )
    return out


def root_type(mirror, prefix=""):
    """The root type of the top level scope with the prefix."""
    for scope_prefix, scope in mirror.scopes:
        if scope_prefix == prefix:
            return scope.root_type()
    raise KeyError(prefix)


def run_parts(mirror, build):
    """`mirror.run(build)` split: yields (the schema's binding and the model's statements, the schema's statements), so
    a caller may place statements needing the model's graph (target functions over its types) between them."""
    head, schemas = run_multi(mirror, [(None, build)])
    return head, schemas[None]


def run_multi(mirror, builds):
    """`builds`: (suffix, build) pairs, schemas sharing one model (a value one schema's custom node reads with
    another schema's generated functions must be of the one model). Every build runs once to infer the types, the model
    is emitted once (with the schema `<name>_schema`, the one a build with the suffix None fills), then each build's
    statements are emitted, a suffixed build's with its own schema bound as `<name>_<suffix>_schema`. Yields (the schema
    `<name>_schema` and the model's statements, {suffix: the schema's statements}); `root_type` sees every build's
    scopes."""
    records, unions = {}, {}
    for _, build in builds:
        build(mirror.reset(False))
        for object_node in mirror.objects:
            records[object_node.type_name] = [(field, object_node.fields[field].type()) for field in object_node.order]
        for enum_node in mirror.enums:
            unions.setdefault(enum_node.type_name, enum_node.variant_types())
    mirror.records, mirror.unions = records, unions
    mirror.reset(True)
    mirror._bind_schema()
    mirror._emit_model()
    head = mirror.statements
    out = {}
    scopes = []
    for suffix, build in builds:
        mirror.reset(True)
        if suffix is not None:
            mirror.schema_binding = f"{mirror.name}_{suffix}_schema"
            mirror._bind_schema()
        build(mirror)
        mirror.schema_binding = f"{mirror.name}_schema"
        out[suffix] = mirror.statements
        scopes += mirror.scopes
    mirror.scopes = scopes
    return head, out
