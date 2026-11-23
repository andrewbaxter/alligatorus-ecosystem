"""themodel.atz: abstract data models, pure metadata on the dynamic target: no target type is made here. A model is
a graph of named datatypes (structs and unions) whose fields and variants have descriptions and refer to each
other by handle, so types may be mutually recursive; a target producer (themodel-<target>.atz) makes the data
structures of a model on its target, and format generators (model-json.atz, inarybay) make serializers over those.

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
sequence), `list` (`{elem}`), `map` (`{key, value}`: any key ref; a target or format that cannot key by it rejects the
model), `option` (`{elem}`) and `named` (`{handle}`). The constructors are `ref.bool(())`, `ref.int({signed, bits})`,
`ref.float({bits})`, `ref.string(())`, `ref.bytes(())`, `ref.list(elem)`, `ref.map((key, value))`, `ref.option(elem)`
and `ref.named(handle)`, each yielding a ref; a ref is an object (not the union itself) so that a generator can
lower it into the code it makes.

`ref_text(ref)` is a ref's description (`list(option(named(Point)))`), `model_text(model)` a model's, one line per
type and one indented line per field or variant, in declaration order: what a test logs and a reader checks.
"""

from ..eco_mb import entry
from ..target_mb import body, return_method, set_function, object_type

FILE = "themodel.atz"

INT_BITS = [8, 16, 32, 64]
FLOAT_BITS = [32, 64]

# The ref union's variants: tag -> payload fields (name, type builder) or None for an empty payload.
SCALARS = ["bool", "string", "bytes"]


def _uniq(builder):
    return builder.call(builder.eval_builtin("fresh_unique"), builder.tuple())


def _unique_t(builder):
    return builder.module_builder.types_unique()


def _in(builder, *fields):
    return builder.field(builder.use("inner"), *fields)


def _arg(builder, *fields):
    return builder.field(builder.use("arg"), *fields)


def _false(builder):
    return builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool())


def _true(builder):
    return builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool())


def _ref_t(builder):
    return builder.lower(builder.use("ref_t"))


def _as_ref(builder, value):
    """A ref object over the union value `value`."""
    return builder.call(
        builder.lower(builder.field(builder.use("ref"), "new")),
        builder.record(entry("view", builder.module_builder.as_(value, _ref_t(builder)))),
    )


def _ctor(builder, tag):
    """The ref constructor `tag`, lowered into a body."""
    return builder.lower(builder.use("rv_" + tag))


def _getters(builder, out, obj, fields):
    """A method per field of `obj` yielding the field: `(name, type)` pairs."""
    for name, type_ in fields:
        _method(builder, out, obj, name, builder.tuple(), type_, builder.sequence(builder.return_(_in(builder, name))))


def _method(builder, out, obj, name, arg_type, ret, body):
    """A method of `obj`; `ret` is None for one yielding nothing."""
    ret_type = builder.option_type_some(ret) if ret is not None else builder.option_type_none()
    out.append(
        builder.method_implementation(
            builder.use(obj), name, arg_type, ret_type, builder.module_builder.option_none_type(), builder.stage(body)
        )
    )


def _func(builder, out, name, arg_type, ret, body_):
    """A function of the set, bound as `name` (its value) from `name_b`; `ret` is None for one yielding nothing."""
    set_function(builder, out, "themodel", name, arg_type, ret, body_)


def _fn(builder, name):
    """The set's function `name` as a value inside a body."""
    return builder.lower(builder.field(builder.use(name + "_b"), "func"))


def _panic(builder, *parts):
    return builder.module_builder.panic(builder.concatenate(builder.string("themodel: "), *parts))


def _count(builder, list_, bind):
    """Statements binding `bind` to the host count of `list_`."""
    return [
        builder.let(bind + "_c", builder.record(entry("v", builder.int_of(0)))),
        builder.foreach(list_, "_", builder.increment(builder.field(builder.use(bind + "_c"), "v"))),
        builder.let(bind, builder.field(builder.use(bind + "_c"), "v")),
    ]


def _refs(builder, top):
    """The ref object over the ref view union, the view's payloads and the constructors; the `named` payload
    record gets its field once the handle object exists. A ref is an object (so a generator lowers it into the
    code it makes: objects lift as constants, union values do not) whose `view(())` is the union read with
    `match`."""
    top.append(builder.let("ref_u", builder.call_method_no_argument(builder.use("d"), "union")))
    top.append(builder.let("ref_t", builder.field(builder.use("ref_u"), "type")))
    top.append(builder.let("ref", builder.define_object(builder.use("d"), "themodel ref")))
    top.append(builder.object_implementation(builder.use("ref"), builder.record(entry("view", builder.use("ref_t")))))
    _method(
        builder,
        top,
        "ref",
        "view",
        builder.tuple(),
        builder.use("ref_t"),
        builder.sequence(builder.return_(_in(builder, "view"))),
    )
    # the payloads are declared records (nominal types), so the union's recursion through them is by name
    fields = {
        "int": builder.record(
            entry("signed", builder.module_builder.types_bool()), entry("bits", builder.module_builder.types_int())
        ),
        "float": builder.record(entry("bits", builder.module_builder.types_int())),
        "list": builder.record(entry("elem", object_type(builder, "ref"))),
        "map": builder.record(entry("key", object_type(builder, "ref")), entry("value", object_type(builder, "ref"))),
        "option": builder.record(entry("elem", object_type(builder, "ref"))),
    }
    payloads = {}
    for tag, field_types in fields.items():
        top.append(
            builder.let(tag + "_r", builder.call_method(builder.use("d"), "record", builder.string("themodel " + tag)))
        )
        top.append(builder.call_method(builder.use(tag + "_r"), "impl", field_types))
        payloads[tag] = builder.field(builder.use(tag + "_r"), "type")
    top.append(
        builder.let("named_r", builder.call_method(builder.use("d"), "record", builder.string("themodel named")))
    )
    payloads["named"] = builder.field(builder.use("named_r"), "type")
    for tag in SCALARS:
        payloads[tag] = builder.tuple()
    for tag, payload in payloads.items():
        top.append(
            builder.let(
                "rv_" + tag,
                builder.call_method(
                    builder.use("ref_u"),
                    "variant",
                    builder.record(entry("tag", builder.string(tag)), entry("type_ref", payload)),
                ),
            )
        )


def _kind(builder, top):
    top.append(builder.let("kind_u", builder.call_method_no_argument(builder.use("d"), "union")))
    top.append(builder.let("kind_t", builder.field(builder.use("kind_u"), "type")))
    for tag in ["undefined", "struct", "union"]:
        top.append(
            builder.let(
                "kv_" + tag,
                builder.call_method(
                    builder.use("kind_u"),
                    "variant",
                    builder.record(entry("tag", builder.string(tag)), entry("type_ref", builder.tuple())),
                ),
            )
        )


def _ref_ctors(builder, top):
    """The ref constructor functions: each yields a `ref_t` value."""

    def ctor(tag, arg_type, payload):
        if tag not in SCALARS:
            payload = builder.module_builder.as_(payload, builder.lower(builder.field(builder.use(tag + "_r"), "type")))
        _func(
            builder,
            top,
            "ref_" + tag,
            arg_type,
            object_type(builder, "ref"),
            builder.sequence(builder.return_(_as_ref(builder, builder.call(_ctor(builder, tag), payload)))),
        )

    for tag in SCALARS:
        ctor(tag, builder.tuple(), builder.tuple())
    bits_t = builder.module_builder.types_int()
    _func(
        builder,
        top,
        "ref_int",
        builder.record(entry("signed", builder.module_builder.types_bool()), entry("bits", bits_t)),
        object_type(builder, "ref"),
        builder.sequence(
            builder.if_only(
                builder.not_(_bits_ok(builder, _arg(builder, "bits"), INT_BITS)),
                _panic(
                    builder,
                    builder.string("an int has 8, 16, 32 or 64 bits, not "),
                    builder.to_string(_arg(builder, "bits")),
                ),
            ),
            builder.return_(
                _as_ref(
                    builder,
                    builder.call(
                        _ctor(builder, "int"),
                        builder.module_builder.as_(
                            builder.record(
                                entry("signed", _arg(builder, "signed")), entry("bits", _arg(builder, "bits"))
                            ),
                            builder.lower(builder.field(builder.use("int_r"), "type")),
                        ),
                    ),
                )
            ),
        ),
    )
    _func(
        builder,
        top,
        "ref_float",
        builder.record(entry("bits", bits_t)),
        object_type(builder, "ref"),
        builder.sequence(
            builder.if_only(
                builder.not_(_bits_ok(builder, _arg(builder, "bits"), FLOAT_BITS)),
                _panic(
                    builder, builder.string("a float has 32 or 64 bits, not "), builder.to_string(_arg(builder, "bits"))
                ),
            ),
            builder.return_(
                _as_ref(
                    builder,
                    builder.call(
                        _ctor(builder, "float"),
                        builder.module_builder.as_(
                            builder.record(entry("bits", _arg(builder, "bits"))),
                            builder.lower(builder.field(builder.use("float_r"), "type")),
                        ),
                    ),
                )
            ),
        ),
    )
    ctor("list", object_type(builder, "ref"), builder.record(entry("elem", builder.use("arg"))))
    ctor("option", object_type(builder, "ref"), builder.record(entry("elem", builder.use("arg"))))
    ctor(
        "map",
        builder.tuple(object_type(builder, "ref"), object_type(builder, "ref")),
        builder.record(
            entry("key", builder.module_builder.field(builder.use("arg"), builder.number(0))),
            entry("value", builder.module_builder.field(builder.use("arg"), builder.number(1))),
        ),
    )
    ctor("named", object_type(builder, "handle"), builder.record(entry("handle", builder.use("arg"))))


def _bits_ok(builder, bits, allowed):
    out = None
    for b in allowed:
        test = builder.equal(bits, builder.int_of(b))
        out = test if out is None else builder.module_builder.if_of([(out, _true(builder))], test)
    return out


def _data_obj(builder, top, obj, label, fields):
    """The object `obj` (named `label`) over the `(name, type)` fields, each read by a method of its name."""
    top.append(builder.let(obj, builder.define_object(builder.use("d"), label)))
    top.append(
        builder.object_implementation(builder.use(obj), builder.record(*[entry(name, type_) for name, type_ in fields]))
    )
    _getters(builder, top, obj, fields)


def _field_obj(builder, top):
    _data_obj(
        builder,
        top,
        "field",
        "themodel field",
        [
            ("id", _unique_t(builder)),
            ("name", builder.module_builder.types_string()),
            ("description", builder.module_builder.types_string()),
            ("type", object_type(builder, "ref")),
        ],
    )


def _variant_obj(builder, top):
    _data_obj(
        builder,
        top,
        "variant",
        "themodel variant",
        [
            ("id", _unique_t(builder)),
            ("name", builder.module_builder.types_string()),
            ("description", builder.module_builder.types_string()),
            ("payload", builder.call(builder.module_builder.types_option(), object_type(builder, "ref"))),
        ],
    )


def _handle_obj(builder, top):
    top.append(builder.let("handle", builder.define_object(builder.use("d"), "themodel type")))
    top.append(
        builder.object_implementation(
            builder.use("handle"),
            builder.record(
                entry("id", _unique_t(builder)),
                entry("name", builder.module_builder.types_string()),
                entry("description", builder.module_builder.types_string()),
                entry("model_id", _unique_t(builder)),
                entry("sealed", builder.module_builder.types_bool()),
                entry("kind", builder.use("kind_t")),
                entry("fields", builder.list_type(object_type(builder, "field"))),
                entry("variants", builder.list_type(object_type(builder, "variant"))),
            ),
        )
    )
    kind_t = builder.lower(builder.use("kind_t"))
    _getters(
        builder,
        top,
        "handle",
        [
            ("id", _unique_t(builder)),
            ("name", builder.module_builder.types_string()),
            ("description", builder.module_builder.types_string()),
            ("model_id", _unique_t(builder)),
            ("kind", builder.use("kind_t")),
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
        builder.module_builder.set(_in(builder, "sealed"), _true(builder)),
    )

    def kind_of(tag):
        return builder.module_builder.as_(
            builder.call(builder.lower(builder.use("kv_" + tag)), builder.tuple()), kind_t
        )

    def sealed_check():
        return builder.if_only(
            _in(builder, "sealed"),
            _panic(
                builder, builder.string("type "), _in(builder, "name"), builder.string(" belongs to a finished model")
            ),
        )

    def become(tag):
        return builder.sequence(
            sealed_check(),
            builder.match_of(
                _in(builder, "kind"),
                "__k",
                None,
                entry("undefined", builder.module_builder.set(_in(builder, "kind"), kind_of(tag))),
                entry(
                    "struct",
                    _panic(
                        builder, builder.string("type "), _in(builder, "name"), builder.string(" is already defined")
                    ),
                ),
                entry(
                    "union",
                    _panic(
                        builder, builder.string("type "), _in(builder, "name"), builder.string(" is already defined")
                    ),
                ),
            ),
        )

    _method(builder, top, "handle", "struct", builder.tuple(), None, become("struct"))
    _method(builder, top, "handle", "union", builder.tuple(), None, become("union"))

    def unique_name(list_, what):
        return builder.foreach(
            list_,
            "__m",
            builder.if_only(
                builder.equal(builder.call_method_no_argument(builder.use("__m"), "name"), _arg(builder, "name")),
                _panic(
                    builder,
                    builder.string("type "),
                    _in(builder, "name"),
                    builder.string(" already has a " + what + " named "),
                    _arg(builder, "name"),
                ),
            ),
        )

    def must_be(tag, what):
        return builder.match_of(
            _in(builder, "kind"),
            "__k",
            _panic(
                builder,
                builder.string("a " + what + " needs a " + tag + " type, and "),
                _in(builder, "name"),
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
            unique_name(_in(builder, "fields"), "field"),
            builder.let(
                "__f",
                builder.call(
                    builder.lower(builder.field(builder.use("field"), "new")),
                    builder.record(
                        entry("id", _uniq(builder)),
                        entry("name", _arg(builder, "name")),
                        entry("description", _arg(builder, "description")),
                        entry("type", _arg(builder, "type")),
                    ),
                ),
            ),
            builder.push(_in(builder, "fields"), builder.use("__f")),
            builder.return_(builder.use("__f")),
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
            unique_name(_in(builder, "variants"), "variant"),
            builder.let(
                "__v",
                builder.call(
                    builder.lower(builder.field(builder.use("variant"), "new")),
                    builder.record(
                        entry("id", _uniq(builder)),
                        entry("name", _arg(builder, "name")),
                        entry("description", _arg(builder, "description")),
                        entry("payload", _arg(builder, "payload")),
                    ),
                ),
            ),
            builder.push(_in(builder, "variants"), builder.use("__v")),
            builder.return_(builder.use("__v")),
        ),
    )


def _check_ref(builder, top):
    """`check_ref((model_id, ref))`: every named ref under `ref` names a handle of the model `model_id`."""

    def check(ref):
        return builder.call(
            _fn(builder, "check_ref"),
            builder.tuple(builder.module_builder.field(builder.use("arg"), builder.number(0)), ref),
        )

    _func(
        builder,
        top,
        "check_ref",
        builder.tuple(_unique_t(builder), object_type(builder, "ref")),
        None,
        builder.match_of(
            builder.call_method_no_argument(
                builder.module_builder.field(builder.use("arg"), builder.number(1)), "view"
            ),
            "__r",
            builder.sequence(),
            entry("list", check(builder.field(builder.use("__r"), "elem"))),
            entry("option", check(builder.field(builder.use("__r"), "elem"))),
            entry(
                "map",
                builder.sequence(
                    check(builder.field(builder.use("__r"), "key")), check(builder.field(builder.use("__r"), "value"))
                ),
            ),
            entry(
                "named",
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.call_method_no_argument(builder.field(builder.use("__r"), "handle"), "model_id"),
                            builder.module_builder.field(builder.use("arg"), builder.number(0)),
                        )
                    ),
                    _panic(
                        builder,
                        builder.string("type "),
                        builder.call_method_no_argument(builder.field(builder.use("__r"), "handle"), "name"),
                        builder.string(" belongs to another model"),
                    ),
                ),
            ),
        ),
    )


def _model_obj(builder, top):
    top.append(builder.let("model", builder.define_object(builder.use("d"), "themodel model")))
    top.append(
        builder.object_implementation(
            builder.use("model"),
            builder.record(
                entry("id", _unique_t(builder)),
                entry("handles", builder.list_type(object_type(builder, "handle"))),
                entry("finished", builder.module_builder.types_bool()),
            ),
        )
    )
    kind_t = builder.lower(builder.use("kind_t"))
    _getters(
        builder,
        top,
        "model",
        [
            ("id", _unique_t(builder)),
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
                _in(builder, "finished"),
                _panic(builder, builder.string("the model is finished; no type can be declared")),
            ),
            builder.foreach(
                _in(builder, "handles"),
                "__h",
                builder.if_only(
                    builder.equal(builder.call_method_no_argument(builder.use("__h"), "name"), _arg(builder, "name")),
                    _panic(
                        builder,
                        builder.string("a type named "),
                        _arg(builder, "name"),
                        builder.string(" is already declared"),
                    ),
                ),
            ),
            builder.let(
                "__h",
                builder.call(
                    builder.lower(builder.field(builder.use("handle"), "new")),
                    builder.record(
                        entry("id", _uniq(builder)),
                        entry("name", _arg(builder, "name")),
                        entry("description", _arg(builder, "description")),
                        entry("model_id", _in(builder, "id")),
                        entry("sealed", _false(builder)),
                        entry(
                            "kind",
                            builder.module_builder.as_(
                                builder.call(builder.lower(builder.use("kv_undefined")), builder.tuple()), kind_t
                            ),
                        ),
                        entry("fields", builder.list_new(builder.lower(object_type(builder, "field")))),
                        entry("variants", builder.list_new(builder.lower(object_type(builder, "variant")))),
                    ),
                ),
            ),
            builder.push(_in(builder, "handles"), builder.use("__h")),
            builder.return_(builder.use("__h")),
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
                _in(builder, "handles"),
                "__h",
                builder.if_only(
                    builder.equal(builder.call_method_no_argument(builder.use("__h"), "name"), builder.use("arg")),
                    return_method(builder, builder.use("__h")),
                ),
            ),
            _panic(builder, builder.string("no type is named "), builder.use("arg")),
        ),
    )

    def check(ref):
        return builder.call(_fn(builder, "check_ref"), builder.tuple(_in(builder, "id"), ref))

    _method(
        builder,
        top,
        "model",
        "finish",
        builder.tuple(),
        None,
        builder.sequence(
            builder.if_only(_in(builder, "finished"), _panic(builder, builder.string("the model is already finished"))),
            builder.foreach(
                _in(builder, "handles"),
                "__h",
                builder.sequence(
                    builder.match_of(
                        builder.call_method_no_argument(builder.use("__h"), "kind"),
                        "__k",
                        None,
                        entry(
                            "undefined",
                            _panic(
                                builder,
                                builder.string("type "),
                                builder.call_method_no_argument(builder.use("__h"), "name"),
                                builder.string(" was declared but never defined"),
                            ),
                        ),
                        entry(
                            "struct",
                            builder.foreach(
                                builder.call_method_no_argument(builder.use("__h"), "fields"),
                                "__f",
                                check(builder.call_method_no_argument(builder.use("__f"), "type")),
                            ),
                        ),
                        entry(
                            "union",
                            builder.foreach(
                                builder.call_method_no_argument(builder.use("__h"), "variants"),
                                "__v",
                                builder.match_of(
                                    builder.call_method_no_argument(builder.use("__v"), "payload"),
                                    "__pl",
                                    None,
                                    entry("some", check(builder.use("__pl"))),
                                    entry("none", builder.sequence()),
                                ),
                            ),
                        ),
                    ),
                    builder.call_method_no_argument(builder.use("__h"), "seal"),
                ),
            ),
            builder.module_builder.set(_in(builder, "finished"), _true(builder)),
        ),
    )
    _func(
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
                        entry("id", _uniq(builder)),
                        entry("handles", builder.list_new(builder.lower(object_type(builder, "handle")))),
                        entry("finished", _false(builder)),
                    ),
                )
            )
        ),
    )


def _texts(builder, top):
    """`ref_text(ref)` and `model_text(model)`."""

    def rt(ref):
        return builder.call(_fn(builder, "ref_text"), ref)

    def num(tag, prefix=""):
        return builder.concatenate(builder.string(prefix), builder.to_string(builder.field(builder.use("__r"), "bits")))

    _func(
        builder,
        top,
        "ref_text",
        object_type(builder, "ref"),
        builder.module_builder.types_string(),
        builder.sequence(
            builder.return_(
                builder.match_of(
                    builder.call_method_no_argument(builder.use("arg"), "view"),
                    "__r",
                    None,
                    entry("bool", builder.concatenate(builder.string("bool"))),
                    entry("string", builder.concatenate(builder.string("string"))),
                    entry("bytes", builder.concatenate(builder.string("bytes"))),
                    entry(
                        "int",
                        builder.concatenate(
                            builder.if_else(
                                builder.field(builder.use("__r"), "signed"),
                                builder.concatenate(builder.string("int")),
                                builder.concatenate(builder.string("uint")),
                            ),
                            num("int"),
                        ),
                    ),
                    entry("float", num("float", "float")),
                    entry(
                        "list",
                        builder.concatenate(
                            builder.string("list("), rt(builder.field(builder.use("__r"), "elem")), builder.string(")")
                        ),
                    ),
                    entry(
                        "option",
                        builder.concatenate(
                            builder.string("option("),
                            rt(builder.field(builder.use("__r"), "elem")),
                            builder.string(")"),
                        ),
                    ),
                    entry(
                        "map",
                        builder.concatenate(
                            builder.string("map("),
                            rt(builder.field(builder.use("__r"), "key")),
                            builder.string(", "),
                            rt(builder.field(builder.use("__r"), "value")),
                            builder.string(")"),
                        ),
                    ),
                    entry(
                        "named",
                        builder.concatenate(
                            builder.call_method_no_argument(builder.field(builder.use("__r"), "handle"), "name")
                        ),
                    ),
                )
            )
        ),
    )

    def desc(value):
        """` -- description` when the description is not empty."""
        return builder.if_else(
            builder.equal(builder.call_method_no_argument(value, "description"), builder.string("")),
            builder.concatenate(builder.string("")),
            builder.concatenate(builder.string(" -- "), builder.call_method_no_argument(value, "description")),
        )

    _func(
        builder,
        top,
        "model_text",
        object_type(builder, "model"),
        builder.module_builder.types_string(),
        builder.sequence(
            builder.let("__lines", builder.list_new(builder.module_builder.types_string())),
            builder.foreach(
                builder.call_method_no_argument(builder.use("arg"), "handles"),
                "__h",
                builder.sequence(
                    builder.let(
                        "__kind",
                        builder.match_of(
                            builder.call_method_no_argument(builder.use("__h"), "kind"),
                            "__k",
                            None,
                            entry("undefined", builder.concatenate(builder.string("undefined"))),
                            entry("struct", builder.concatenate(builder.string("struct"))),
                            entry("union", builder.concatenate(builder.string("union"))),
                        ),
                    ),
                    builder.push(
                        builder.use("__lines"),
                        builder.concatenate(
                            builder.call_method_no_argument(builder.use("__h"), "name"),
                            builder.string(": "),
                            builder.use("__kind"),
                            desc(builder.use("__h")),
                        ),
                    ),
                    builder.foreach(
                        builder.call_method_no_argument(builder.use("__h"), "fields"),
                        "__f",
                        builder.push(
                            builder.use("__lines"),
                            builder.concatenate(
                                builder.string("  "),
                                builder.call_method_no_argument(builder.use("__f"), "name"),
                                builder.string(": "),
                                rt(builder.call_method_no_argument(builder.use("__f"), "type")),
                                desc(builder.use("__f")),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.call_method_no_argument(builder.use("__h"), "variants"),
                        "__v",
                        builder.push(
                            builder.use("__lines"),
                            builder.concatenate(
                                builder.string("  "),
                                builder.call_method_no_argument(builder.use("__v"), "name"),
                                builder.match_of(
                                    builder.call_method_no_argument(builder.use("__v"), "payload"),
                                    "__pl",
                                    None,
                                    entry(
                                        "some",
                                        builder.concatenate(
                                            builder.string("("), rt(builder.use("__pl")), builder.string(")")
                                        ),
                                    ),
                                    entry("none", builder.concatenate(builder.string(""))),
                                ),
                                desc(builder.use("__v")),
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
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    _refs(builder, top)
    _kind(builder, top)
    _field_obj(builder, top)
    _variant_obj(builder, top)
    _handle_obj(builder, top)
    top.append(
        builder.call_method(
            builder.use("named_r"), "impl", builder.record(entry("handle", object_type(builder, "handle")))
        )
    )
    _check_ref(builder, top)
    _model_obj(builder, top)
    _ref_ctors(builder, top)
    _texts(builder, top)
    top.append(builder.finish(builder.use("d")))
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
                entry("kind", builder.record(entry("type", builder.use("kind_t")))),
                entry(
                    "ref",
                    builder.record(
                        entry("type", object_type(builder, "ref")),
                        entry("view_type", builder.use("ref_t")),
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
