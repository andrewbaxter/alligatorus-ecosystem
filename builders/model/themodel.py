"""themodel.atz: abstract data models, pure metadata on the dynamic target: no target type is made here. A model is
a graph of named datatypes (structs and unions) whose fields and variants have descriptions and refer to each
other by handle, so types may be mutually recursive; a target producer (themodel-<target>.atz) makes the data
structures of a model on its target, and format generators (model_json.atz, inarybay) make serializers over those.

`model.new(())` yields a model `m`:
- `m.declare({name, description})` -> handle: a named type, declared before it is defined, so any field may refer
  to it (`ref.named(handle)`); names are unique in a model.
- `h.struct(())` makes the handle a struct; `h.field({name, description, type})` -> field adds a field (`type` a
  ref; names are unique in the struct) and yields the field handle, the one thing a generator is given to treat a
  field specially.
- `h.union(())` makes the handle a union; `h.variant({name, description, payload})` -> variant adds a variant
  (`payload` an option of a ref: none for a variant carrying nothing).
- `m.finish(())` seals the model: every declared handle is defined, every named ref names a handle of this model.
  Misuse (a duplicate name, defining a handle twice, a foreign handle, a change after `finish`) is a programming
  error of the model's author and panics, as a definition set's misuse does.
- `m.handle(name)` -> handle finds a declared type by name (panics when there is none).

Handles are objects read through accessor methods (each taking `()`): a handle has `id` (a unique: the identity
generators key on), `name`, `description`, `kind` (`kind.type`, matched: `undefined`, `struct`, `union`), `fields`
(the struct's field handles in declaration order) and `variants` (the union's); a field has `id`, `name`,
`description`, `type` (a ref); a variant has `id`, `name`, `description`, `payload` (an option of a ref); a model
has `id`, `handles` (in declaration order) and `finished`.

A ref (`ref.type`) is an object whose `view(())` (`ref.view_type`, a union read with `match`) is one of: `bool`, `int`
(`{signed, bits}`: a bool and 8, 16, 32 or 64), `float` (`{bits}`: 32 or 64), `string` (text), `bytes` (a byte
sequence), `list` (`{element}`), `map` (`{key, value}`: any key ref; a target or format that cannot key by it rejects
the model), `option` (`{element}`) and `named` (`{handle}`). The constructors are `ref.bool(())`,
`ref.int({signed, bits})`, `ref.float({bits})`, `ref.string(())`, `ref.bytes(())`, `ref.list(element)`,
`ref.map((key, value))`, `ref.option(element)` and `ref.named(handle)`, each yielding a ref; a ref is an object (not the
union itself) so that a generator can lower it into the code it makes.

`ref_text(ref)` is a ref's description (`list(option(named(Point)))`), `model_text(model)` a model's, one line per
type and one indented line per field or variant, in declaration order: what a test logs and a reader checks.
"""

from ..source_builder import entry
from ..target_builder import body, return_method, set_function, object_type

FILE = "themodel.atz"

INT_BITS = [8, 16, 32, 64]
FLOAT_BITS = [32, 64]

# The ref union's variants: tag -> payload fields (name, type builder) or None for an empty payload.
SCALARS = ["bool", "string", "bytes"]


def _fresh_unique(builder):
    return builder.call(builder.eval_builtin("fresh_unique"), builder.tuple())


def _unique_type(builder):
    return builder.module_builder.types_unique()


def _inner(builder, *fields):
    return builder.field(builder.use("inner"), *fields)


def _argument(builder, *fields):
    return builder.field(builder.use("arg"), *fields)


def _false(builder):
    return builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool())


def _true(builder):
    return builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())


def _ref_type(builder):
    return builder.lower(builder.use("ref_union_type"))


def _as_ref(builder, value):
    """A ref object over the union value `value`."""
    return builder.call(
        builder.lower(builder.field(builder.use("ref"), "new")),
        builder.record(entry("view", builder.module_builder.as_(value, _ref_type(builder)))),
    )


def _constructor(builder, tag):
    """The ref constructor `tag`, lowered into a body."""
    return builder.lower(builder.use("ref_variant_" + tag))


def _getters(builder, out, object_name, fields):
    """A method per field of `object_name` yielding the field: `(name, type)` pairs."""
    for name, type_ in fields:
        _method(
            builder,
            out,
            object_name,
            name,
            builder.tuple(),
            type_,
            builder.sequence(builder.return_(_inner(builder, name))),
        )


def _method(builder, out, object_name, name, argument_type, result_type, body):
    """A method of `object_name`; `result_type` is None for one yielding nothing."""
    return_type = builder.option_type_some(result_type) if result_type is not None else builder.option_type_none()
    out.append(
        builder.method_implementation(
            builder.use(object_name),
            name,
            argument_type,
            return_type,
            builder.module_builder.option_none_type(),
            builder.stage(body),
        )
    )


def _function(builder, out, name, argument_type, result_type, body_):
    """A function of the set, bound as `name` (its value) from `name_definition`; `result_type` is None for one yielding
    nothing."""
    set_function(builder, out, "themodel", name, argument_type, result_type, body_)


def _function_value(builder, name):
    """The set's function `name` as a value inside a body."""
    return builder.lower(builder.field(builder.use(name + "_definition"), "func"))


def _panic(builder, *parts):
    return builder.module_builder.panic(builder.concatenate(builder.string("themodel: "), *parts))


def _count(builder, list_, bind):
    """Statements binding `bind` to the host count of `list_`."""
    return [
        builder.let(bind + "_counter", builder.record(entry("count", builder.int_of(0)))),
        builder.foreach(list_, "_", builder.increment(builder.field(builder.use(bind + "_counter"), "count"))),
        builder.let(bind, builder.field(builder.use(bind + "_counter"), "count")),
    ]


def _refs(builder, top):
    """The ref object over the ref view union, the view's payloads and the constructors; the `named` payload
    record gets its field once the handle object exists. A ref is an object (so a generator lowers it into the
    code it makes: objects lift as constants, union values do not) whose `view(())` is the union read with
    `match`."""
    top.append(builder.let("ref_union", builder.call_method_no_argument(builder.use("definer"), "union")))
    top.append(builder.let("ref_union_type", builder.field(builder.use("ref_union"), "type")))
    top.append(builder.let("ref", builder.define_object(builder.use("definer"), "themodel ref")))
    top.append(
        builder.object_implementation(builder.use("ref"), builder.record(entry("view", builder.use("ref_union_type"))))
    )
    _method(
        builder,
        top,
        "ref",
        "view",
        builder.tuple(),
        builder.use("ref_union_type"),
        builder.sequence(builder.return_(_inner(builder, "view"))),
    )
    # the payloads are declared records (nominal types), so the union's recursion through them is by name
    fields = {
        "int": builder.record(
            entry("signed", builder.module_builder.types_bool()), entry("bits", builder.module_builder.types_int())
        ),
        "float": builder.record(entry("bits", builder.module_builder.types_int())),
        "list": builder.record(entry("element", object_type(builder, "ref"))),
        "map": builder.record(entry("key", object_type(builder, "ref")), entry("value", object_type(builder, "ref"))),
        "option": builder.record(entry("element", object_type(builder, "ref"))),
    }
    payloads = {}
    for tag, field_types in fields.items():
        top.append(
            builder.let(
                tag + "_record",
                builder.call_method(builder.use("definer"), "record", builder.string("themodel " + tag)),
            )
        )
        top.append(builder.call_method(builder.use(tag + "_record"), "impl", field_types))
        payloads[tag] = builder.field(builder.use(tag + "_record"), "type")
    top.append(
        builder.let(
            "named_record", builder.call_method(builder.use("definer"), "record", builder.string("themodel named"))
        )
    )
    payloads["named"] = builder.field(builder.use("named_record"), "type")
    for tag in SCALARS:
        payloads[tag] = builder.tuple()
    for tag, payload in payloads.items():
        top.append(
            builder.let(
                "ref_variant_" + tag,
                builder.call_method(
                    builder.use("ref_union"),
                    "variant",
                    builder.record(entry("tag", builder.string(tag)), entry("type_ref", payload)),
                ),
            )
        )


def _kind(builder, top):
    top.append(builder.let("kind_union", builder.call_method_no_argument(builder.use("definer"), "union")))
    top.append(builder.let("kind_union_type", builder.field(builder.use("kind_union"), "type")))
    for tag in ["undefined", "struct", "union"]:
        top.append(
            builder.let(
                "kind_variant_" + tag,
                builder.call_method(
                    builder.use("kind_union"),
                    "variant",
                    builder.record(entry("tag", builder.string(tag)), entry("type_ref", builder.tuple())),
                ),
            )
        )


def _ref_constructors(builder, top):
    """The ref constructor functions: each yields a `ref_union_type` value."""

    def constructor(tag, argument_type, payload):
        if tag not in SCALARS:
            payload = builder.module_builder.as_(
                payload, builder.lower(builder.field(builder.use(tag + "_record"), "type"))
            )
        _function(
            builder,
            top,
            "ref_" + tag,
            argument_type,
            object_type(builder, "ref"),
            builder.sequence(builder.return_(_as_ref(builder, builder.call(_constructor(builder, tag), payload)))),
        )

    for tag in SCALARS:
        constructor(tag, builder.tuple(), builder.tuple())
    bits_type = builder.module_builder.types_int()
    _function(
        builder,
        top,
        "ref_int",
        builder.record(entry("signed", builder.module_builder.types_bool()), entry("bits", bits_type)),
        object_type(builder, "ref"),
        builder.sequence(
            builder.if_only(
                builder.not_(_bits_allowed(builder, _argument(builder, "bits"), INT_BITS)),
                _panic(
                    builder,
                    builder.string("an int has 8, 16, 32 or 64 bits, not "),
                    builder.to_string(_argument(builder, "bits")),
                ),
            ),
            builder.return_(
                _as_ref(
                    builder,
                    builder.call(
                        _constructor(builder, "int"),
                        builder.module_builder.as_(
                            builder.record(
                                entry("signed", _argument(builder, "signed")), entry("bits", _argument(builder, "bits"))
                            ),
                            builder.lower(builder.field(builder.use("int_record"), "type")),
                        ),
                    ),
                )
            ),
        ),
    )
    _function(
        builder,
        top,
        "ref_float",
        builder.record(entry("bits", bits_type)),
        object_type(builder, "ref"),
        builder.sequence(
            builder.if_only(
                builder.not_(_bits_allowed(builder, _argument(builder, "bits"), FLOAT_BITS)),
                _panic(
                    builder,
                    builder.string("a float has 32 or 64 bits, not "),
                    builder.to_string(_argument(builder, "bits")),
                ),
            ),
            builder.return_(
                _as_ref(
                    builder,
                    builder.call(
                        _constructor(builder, "float"),
                        builder.module_builder.as_(
                            builder.record(entry("bits", _argument(builder, "bits"))),
                            builder.lower(builder.field(builder.use("float_record"), "type")),
                        ),
                    ),
                )
            ),
        ),
    )
    constructor("list", object_type(builder, "ref"), builder.record(entry("element", builder.use("arg"))))
    constructor("option", object_type(builder, "ref"), builder.record(entry("element", builder.use("arg"))))
    constructor(
        "map",
        builder.tuple(object_type(builder, "ref"), object_type(builder, "ref")),
        builder.record(
            entry("key", builder.module_builder.field(builder.use("arg"), builder.number(0))),
            entry("value", builder.module_builder.field(builder.use("arg"), builder.number(1))),
        ),
    )
    constructor("named", object_type(builder, "handle"), builder.record(entry("handle", builder.use("arg"))))


def _bits_allowed(builder, bits, allowed):
    out = None
    for bits_value in allowed:
        test = builder.equal(bits, builder.int_of(bits_value))
        out = test if out is None else builder.module_builder.if_of([(out, _true(builder))], test)
    return out


def _data_object(builder, top, object_name, label, fields):
    """The object `object_name` (named `label`) over the `(name, type)` fields, each read by a method of its name."""
    top.append(builder.let(object_name, builder.define_object(builder.use("definer"), label)))
    top.append(
        builder.object_implementation(
            builder.use(object_name), builder.record(*[entry(name, type_) for name, type_ in fields])
        )
    )
    _getters(builder, top, object_name, fields)


def _field_object(builder, top):
    _data_object(
        builder,
        top,
        "field",
        "themodel field",
        [
            ("id", _unique_type(builder)),
            ("name", builder.module_builder.types_string()),
            ("description", builder.module_builder.types_string()),
            ("type", object_type(builder, "ref")),
        ],
    )


def _variant_object(builder, top):
    _data_object(
        builder,
        top,
        "variant",
        "themodel variant",
        [
            ("id", _unique_type(builder)),
            ("name", builder.module_builder.types_string()),
            ("description", builder.module_builder.types_string()),
            ("payload", builder.call(builder.module_builder.types_option(), object_type(builder, "ref"))),
        ],
    )


def _handle_object(builder, top):
    top.append(builder.let("handle", builder.define_object(builder.use("definer"), "themodel type")))
    top.append(
        builder.object_implementation(
            builder.use("handle"),
            builder.record(
                entry("id", _unique_type(builder)),
                entry("name", builder.module_builder.types_string()),
                entry("description", builder.module_builder.types_string()),
                entry("model_id", _unique_type(builder)),
                entry("sealed", builder.module_builder.types_bool()),
                entry("kind", builder.use("kind_union_type")),
                entry("fields", builder.list_type(object_type(builder, "field"))),
                entry("variants", builder.list_type(object_type(builder, "variant"))),
            ),
        )
    )
    kind_type = builder.lower(builder.use("kind_union_type"))
    _getters(
        builder,
        top,
        "handle",
        [
            ("id", _unique_type(builder)),
            ("name", builder.module_builder.types_string()),
            ("description", builder.module_builder.types_string()),
            ("model_id", _unique_type(builder)),
            ("kind", builder.use("kind_union_type")),
            ("fields", builder.list_type(object_type(builder, "field"))),
            ("variants", builder.list_type(object_type(builder, "variant"))),
        ],
    )
    _method(
        builder,
        top,
        "handle",
        "seal",
        builder.tuple(),
        None,
        builder.module_builder.set(_inner(builder, "sealed"), _true(builder)),
    )

    def kind_of(tag):
        return builder.module_builder.as_(
            builder.call(builder.lower(builder.use("kind_variant_" + tag)), builder.tuple()), kind_type
        )

    def sealed_check():
        return builder.if_only(
            _inner(builder, "sealed"),
            _panic(
                builder,
                builder.string("type "),
                _inner(builder, "name"),
                builder.string(" belongs to a finished model"),
            ),
        )

    def become(tag):
        return builder.sequence(
            sealed_check(),
            builder.match_of(
                _inner(builder, "kind"),
                "__kind_case",
                None,
                entry("undefined", builder.module_builder.set(_inner(builder, "kind"), kind_of(tag))),
                entry(
                    "struct",
                    _panic(
                        builder, builder.string("type "), _inner(builder, "name"), builder.string(" is already defined")
                    ),
                ),
                entry(
                    "union",
                    _panic(
                        builder, builder.string("type "), _inner(builder, "name"), builder.string(" is already defined")
                    ),
                ),
            ),
        )

    _method(builder, top, "handle", "struct", builder.tuple(), None, become("struct"))
    _method(builder, top, "handle", "union", builder.tuple(), None, become("union"))

    def unique_name(list_, what):
        return builder.foreach(
            list_,
            "__member",
            builder.if_only(
                builder.equal(
                    builder.call_method_no_argument(builder.use("__member"), "name"), _argument(builder, "name")
                ),
                _panic(
                    builder,
                    builder.string("type "),
                    _inner(builder, "name"),
                    builder.string(" already has a " + what + " named "),
                    _argument(builder, "name"),
                ),
            ),
        )

    def must_be(tag, what):
        return builder.match_of(
            _inner(builder, "kind"),
            "__kind_case",
            _panic(
                builder,
                builder.string("a " + what + " needs a " + tag + " type, and "),
                _inner(builder, "name"),
                builder.string(" is not one"),
            ),
            entry(tag, builder.sequence()),
        )

    _method(
        builder,
        top,
        "handle",
        "field",
        builder.record(
            entry("name", builder.module_builder.types_string()),
            entry("description", builder.module_builder.types_string()),
            entry("type", object_type(builder, "ref")),
        ),
        object_type(builder, "field"),
        builder.sequence(
            sealed_check(),
            must_be("struct", "field"),
            unique_name(_inner(builder, "fields"), "field"),
            builder.let(
                "__field",
                builder.call(
                    builder.lower(builder.field(builder.use("field"), "new")),
                    builder.record(
                        entry("id", _fresh_unique(builder)),
                        entry("name", _argument(builder, "name")),
                        entry("description", _argument(builder, "description")),
                        entry("type", _argument(builder, "type")),
                    ),
                ),
            ),
            builder.push(_inner(builder, "fields"), builder.use("__field")),
            builder.return_(builder.use("__field")),
        ),
    )
    _method(
        builder,
        top,
        "handle",
        "variant",
        builder.record(
            entry("name", builder.module_builder.types_string()),
            entry("description", builder.module_builder.types_string()),
            entry("payload", builder.call(builder.module_builder.types_option(), object_type(builder, "ref"))),
        ),
        object_type(builder, "variant"),
        builder.sequence(
            sealed_check(),
            must_be("union", "variant"),
            unique_name(_inner(builder, "variants"), "variant"),
            builder.let(
                "__variant",
                builder.call(
                    builder.lower(builder.field(builder.use("variant"), "new")),
                    builder.record(
                        entry("id", _fresh_unique(builder)),
                        entry("name", _argument(builder, "name")),
                        entry("description", _argument(builder, "description")),
                        entry("payload", _argument(builder, "payload")),
                    ),
                ),
            ),
            builder.push(_inner(builder, "variants"), builder.use("__variant")),
            builder.return_(builder.use("__variant")),
        ),
    )


def _check_ref(builder, top):
    """`check_ref((model_id, ref))`: every named ref under `ref` names a handle of the model `model_id`."""

    def check(ref):
        return builder.call(
            _function_value(builder, "check_ref"),
            builder.tuple(builder.module_builder.field(builder.use("arg"), builder.number(0)), ref),
        )

    _function(
        builder,
        top,
        "check_ref",
        builder.tuple(_unique_type(builder), object_type(builder, "ref")),
        None,
        builder.match_of(
            builder.call_method_no_argument(
                builder.module_builder.field(builder.use("arg"), builder.number(1)), "view"
            ),
            "__view",
            builder.sequence(),
            entry("list", check(builder.field(builder.use("__view"), "element"))),
            entry("option", check(builder.field(builder.use("__view"), "element"))),
            entry(
                "map",
                builder.sequence(
                    check(builder.field(builder.use("__view"), "key")),
                    check(builder.field(builder.use("__view"), "value")),
                ),
            ),
            entry(
                "named",
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.call_method_no_argument(builder.field(builder.use("__view"), "handle"), "model_id"),
                            builder.module_builder.field(builder.use("arg"), builder.number(0)),
                        )
                    ),
                    _panic(
                        builder,
                        builder.string("type "),
                        builder.call_method_no_argument(builder.field(builder.use("__view"), "handle"), "name"),
                        builder.string(" belongs to another model"),
                    ),
                ),
            ),
        ),
    )


def _model_object(builder, top):
    top.append(builder.let("model", builder.define_object(builder.use("definer"), "themodel model")))
    top.append(
        builder.object_implementation(
            builder.use("model"),
            builder.record(
                entry("id", _unique_type(builder)),
                entry("handles", builder.list_type(object_type(builder, "handle"))),
                entry("finished", builder.module_builder.types_bool()),
            ),
        )
    )
    kind_type = builder.lower(builder.use("kind_union_type"))
    _getters(
        builder,
        top,
        "model",
        [
            ("id", _unique_type(builder)),
            ("handles", builder.list_type(object_type(builder, "handle"))),
            ("finished", builder.module_builder.types_bool()),
        ],
    )
    _method(
        builder,
        top,
        "model",
        "declare",
        builder.record(
            entry("name", builder.module_builder.types_string()),
            entry("description", builder.module_builder.types_string()),
        ),
        object_type(builder, "handle"),
        builder.sequence(
            builder.if_only(
                _inner(builder, "finished"),
                _panic(builder, builder.string("the model is finished; no type can be declared")),
            ),
            builder.foreach(
                _inner(builder, "handles"),
                "__handle",
                builder.if_only(
                    builder.equal(
                        builder.call_method_no_argument(builder.use("__handle"), "name"), _argument(builder, "name")
                    ),
                    _panic(
                        builder,
                        builder.string("a type named "),
                        _argument(builder, "name"),
                        builder.string(" is already declared"),
                    ),
                ),
            ),
            builder.let(
                "__handle",
                builder.call(
                    builder.lower(builder.field(builder.use("handle"), "new")),
                    builder.record(
                        entry("id", _fresh_unique(builder)),
                        entry("name", _argument(builder, "name")),
                        entry("description", _argument(builder, "description")),
                        entry("model_id", _inner(builder, "id")),
                        entry("sealed", _false(builder)),
                        entry(
                            "kind",
                            builder.module_builder.as_(
                                builder.call(builder.lower(builder.use("kind_variant_undefined")), builder.tuple()),
                                kind_type,
                            ),
                        ),
                        entry("fields", builder.list_new(builder.lower(object_type(builder, "field")))),
                        entry("variants", builder.list_new(builder.lower(object_type(builder, "variant")))),
                    ),
                ),
            ),
            builder.push(_inner(builder, "handles"), builder.use("__handle")),
            builder.return_(builder.use("__handle")),
        ),
    )
    _method(
        builder,
        top,
        "model",
        "handle",
        builder.module_builder.types_string(),
        object_type(builder, "handle"),
        body(
            builder,
            builder.foreach(
                _inner(builder, "handles"),
                "__handle",
                builder.if_only(
                    builder.equal(builder.call_method_no_argument(builder.use("__handle"), "name"), builder.use("arg")),
                    return_method(builder, builder.use("__handle")),
                ),
            ),
            _panic(builder, builder.string("no type is named "), builder.use("arg")),
        ),
    )

    def check(ref):
        return builder.call(_function_value(builder, "check_ref"), builder.tuple(_inner(builder, "id"), ref))

    _method(
        builder,
        top,
        "model",
        "finish",
        builder.tuple(),
        None,
        builder.sequence(
            builder.if_only(
                _inner(builder, "finished"), _panic(builder, builder.string("the model is already finished"))
            ),
            builder.foreach(
                _inner(builder, "handles"),
                "__handle",
                builder.sequence(
                    builder.match_of(
                        builder.call_method_no_argument(builder.use("__handle"), "kind"),
                        "__kind_case",
                        None,
                        entry(
                            "undefined",
                            _panic(
                                builder,
                                builder.string("type "),
                                builder.call_method_no_argument(builder.use("__handle"), "name"),
                                builder.string(" was declared but never defined"),
                            ),
                        ),
                        entry(
                            "struct",
                            builder.foreach(
                                builder.call_method_no_argument(builder.use("__handle"), "fields"),
                                "__field",
                                check(builder.call_method_no_argument(builder.use("__field"), "type")),
                            ),
                        ),
                        entry(
                            "union",
                            builder.foreach(
                                builder.call_method_no_argument(builder.use("__handle"), "variants"),
                                "__variant",
                                builder.match_of(
                                    builder.call_method_no_argument(builder.use("__variant"), "payload"),
                                    "__payload",
                                    None,
                                    entry("some", check(builder.use("__payload"))),
                                    entry("none", builder.sequence()),
                                ),
                            ),
                        ),
                    ),
                    builder.call_method_no_argument(builder.use("__handle"), "seal"),
                ),
            ),
            builder.module_builder.set(_inner(builder, "finished"), _true(builder)),
        ),
    )
    _function(
        builder,
        top,
        "model_new",
        builder.tuple(),
        object_type(builder, "model"),
        builder.sequence(
            builder.return_(
                builder.call(
                    builder.lower(builder.field(builder.use("model"), "new")),
                    builder.record(
                        entry("id", _fresh_unique(builder)),
                        entry("handles", builder.list_new(builder.lower(object_type(builder, "handle")))),
                        entry("finished", _false(builder)),
                    ),
                )
            )
        ),
    )


def _texts(builder, top):
    """`ref_text(ref)` and `model_text(model)`."""

    def ref_text_of(ref):
        return builder.call(_function_value(builder, "ref_text"), ref)

    def bits_text(tag, prefix=""):
        return builder.concatenate(
            builder.string(prefix), builder.to_string(builder.field(builder.use("__view"), "bits"))
        )

    _function(
        builder,
        top,
        "ref_text",
        object_type(builder, "ref"),
        builder.module_builder.types_string(),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.call_method_no_argument(builder.use("arg"), "view"),
                    "__view",
                    None,
                    entry("bool", builder.concatenate(builder.string("bool"))),
                    entry("string", builder.concatenate(builder.string("string"))),
                    entry("bytes", builder.concatenate(builder.string("bytes"))),
                    entry(
                        "int",
                        builder.concatenate(
                            builder.if_else(
                                builder.field(builder.use("__view"), "signed"),
                                builder.concatenate(builder.string("int")),
                                builder.concatenate(builder.string("uint")),
                            ),
                            bits_text("int"),
                        ),
                    ),
                    entry("float", bits_text("float", "float")),
                    entry(
                        "list",
                        builder.concatenate(
                            builder.string("list("),
                            ref_text_of(builder.field(builder.use("__view"), "element")),
                            builder.string(")"),
                        ),
                    ),
                    entry(
                        "option",
                        builder.concatenate(
                            builder.string("option("),
                            ref_text_of(builder.field(builder.use("__view"), "element")),
                            builder.string(")"),
                        ),
                    ),
                    entry(
                        "map",
                        builder.concatenate(
                            builder.string("map("),
                            ref_text_of(builder.field(builder.use("__view"), "key")),
                            builder.string(", "),
                            ref_text_of(builder.field(builder.use("__view"), "value")),
                            builder.string(")"),
                        ),
                    ),
                    entry(
                        "named",
                        builder.concatenate(
                            builder.call_method_no_argument(builder.field(builder.use("__view"), "handle"), "name")
                        ),
                    ),
                )
            )
        ),
    )

    def description_suffix(value):
        """` -- description` when the description is not empty."""
        return builder.if_else(
            builder.equal(builder.call_method_no_argument(value, "description"), builder.string("")),
            builder.concatenate(builder.string("")),
            builder.concatenate(builder.string(" -- "), builder.call_method_no_argument(value, "description")),
        )

    _function(
        builder,
        top,
        "model_text",
        object_type(builder, "model"),
        builder.module_builder.types_string(),
        builder.sequence(
            builder.let("__lines", builder.list_new(builder.module_builder.types_string())),
            builder.foreach(
                builder.call_method_no_argument(builder.use("arg"), "handles"),
                "__handle",
                builder.sequence(
                    builder.let(
                        "__kind",
                        builder.match_of(
                            builder.call_method_no_argument(builder.use("__handle"), "kind"),
                            "__kind_case",
                            None,
                            entry("undefined", builder.concatenate(builder.string("undefined"))),
                            entry("struct", builder.concatenate(builder.string("struct"))),
                            entry("union", builder.concatenate(builder.string("union"))),
                        ),
                    ),
                    builder.push(
                        builder.use("__lines"),
                        builder.concatenate(
                            builder.call_method_no_argument(builder.use("__handle"), "name"),
                            builder.string(": "),
                            builder.use("__kind"),
                            description_suffix(builder.use("__handle")),
                        ),
                    ),
                    builder.foreach(
                        builder.call_method_no_argument(builder.use("__handle"), "fields"),
                        "__field",
                        builder.push(
                            builder.use("__lines"),
                            builder.concatenate(
                                builder.string("  "),
                                builder.call_method_no_argument(builder.use("__field"), "name"),
                                builder.string(": "),
                                ref_text_of(builder.call_method_no_argument(builder.use("__field"), "type")),
                                description_suffix(builder.use("__field")),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.call_method_no_argument(builder.use("__handle"), "variants"),
                        "__variant",
                        builder.push(
                            builder.use("__lines"),
                            builder.concatenate(
                                builder.string("  "),
                                builder.call_method_no_argument(builder.use("__variant"), "name"),
                                builder.match_of(
                                    builder.call_method_no_argument(builder.use("__variant"), "payload"),
                                    "__payload",
                                    None,
                                    entry(
                                        "some",
                                        builder.concatenate(
                                            builder.string("("),
                                            ref_text_of(builder.use("__payload")),
                                            builder.string(")"),
                                        ),
                                    ),
                                    entry("none", builder.concatenate(builder.string(""))),
                                ),
                                description_suffix(builder.use("__variant")),
                            ),
                        ),
                    ),
                ),
            ),
            builder.return_(builder.join(builder.use("__lines"), "\n")),
        ),
    )


def module(builder):
    top = []
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    _refs(builder, top)
    _kind(builder, top)
    _field_object(builder, top)
    _variant_object(builder, top)
    _handle_object(builder, top)
    top.append(
        builder.call_method(
            builder.use("named_record"), "impl", builder.record(entry("handle", object_type(builder, "handle")))
        )
    )
    _check_ref(builder, top)
    _model_object(builder, top)
    _ref_constructors(builder, top)
    _texts(builder, top)
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry(
                    "model",
                    builder.record(
                        entry("type", object_type(builder, "model")), entry("new", builder.use("model_new"))
                    ),
                ),
                entry("handle", builder.record(entry("type", object_type(builder, "handle")))),
                entry("field", builder.record(entry("type", object_type(builder, "field")))),
                entry("variant", builder.record(entry("type", object_type(builder, "variant")))),
                entry("kind", builder.record(entry("type", builder.use("kind_union_type")))),
                entry(
                    "ref",
                    builder.record(
                        entry("type", object_type(builder, "ref")),
                        entry("view_type", builder.use("ref_union_type")),
                        *[
                            entry(tag, builder.use("ref_" + tag))
                            for tag in SCALARS + ["int", "float", "list", "map", "option", "named"]
                        ],
                    ),
                ),
                entry("ref_text", builder.use("ref_text")),
                entry("model_text", builder.use("model_text")),
            )
        )
    )
    return top
