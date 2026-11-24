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

from ..eco_mb import p
from ..target_mb import body, ret_m, set_func, t

FILE = "themodel.atz"

INT_BITS = [8, 16, 32, 64]
FLOAT_BITS = [32, 64]

# The ref union's variants: tag -> payload fields (name, type builder) or None for an empty payload.
SCALARS = ["bool", "string", "bytes"]


def _uniq(e):
    return e.call(e.eval_builtin("fresh_unique"), e.tup())


def _unique_t(e):
    return e.mb.types_unique()


def _in(e, *fields):
    return e.fld(e.v("inner"), *fields)


def _arg(e, *fields):
    return e.fld(e.v("arg"), *fields)


def _false(e):
    return e.mb.as_(e.b(False), e.mb.types_bool())


def _true(e):
    return e.mb.as_(e.b(True), e.mb.types_bool())


def _ref_t(e):
    return e.lower(e.v("ref_t"))


def _as_ref(e, value):
    """A ref object over the union value `value`."""
    return e.call(e.lower(e.fld(e.v("ref"), "new")), e.rec(p("view", e.mb.as_(value, _ref_t(e)))))


def _ctor(e, tag):
    """The ref constructor `tag`, lowered into a body."""
    return e.lower(e.v("rv_" + tag))


def _getters(e, out, obj, fields):
    """A method per field of `obj` yielding the field: `(name, type)` pairs."""
    for name, type_ in fields:
        _method(e, out, obj, name, e.tup(), type_, e.seq(e.ret(_in(e, name))))


def _method(e, out, obj, name, arg_type, ret, body):
    """A method of `obj`; `ret` is None for one yielding nothing."""
    ret_type = e.option_type_some(ret) if ret is not None else e.option_type_none()
    out.append(e.method_impl(e.v(obj), name, arg_type, ret_type, e.mb.opt_none_type(), e.stage(body)))


def _func(e, out, name, arg_type, ret, body_):
    """A function of the set, bound as `name` (its value) from `name_b`; `ret` is None for one yielding nothing."""
    set_func(e, out, "themodel", name, arg_type, ret, body_)


def _fn(e, name):
    """The set's function `name` as a value inside a body."""
    return e.lower(e.fld(e.v(name + "_b"), "func"))


def _panic(e, *parts):
    return e.mb.panic(e.cat(e.s("themodel: "), *parts))


def _count(e, list_, bind):
    """Statements binding `bind` to the host count of `list_`."""
    return [
        e.let(bind + "_c", e.rec(p("v", e.int_of(0)))),
        e.foreach(list_, "_", e.incr(e.fld(e.v(bind + "_c"), "v"))),
        e.let(bind, e.fld(e.v(bind + "_c"), "v")),
    ]


def _refs(e, top):
    """The ref object over the ref view union, the view's payloads and the constructors; the `named` payload
    record gets its field once the handle object exists. A ref is an object (so a generator lowers it into the
    code it makes: objects lift as constants, union values do not) whose `view(())` is the union read with
    `match`."""
    top.append(e.let("ref_u", e.call_m0(e.v("d"), "union")))
    top.append(e.let("ref_t", e.fld(e.v("ref_u"), "type")))
    top.append(e.let("ref", e.def_object(e.v("d"), "themodel ref")))
    top.append(e.object_impl(e.v("ref"), e.rec(p("view", e.v("ref_t")))))
    _method(e, top, "ref", "view", e.tup(), e.v("ref_t"), e.seq(e.ret(_in(e, "view"))))
    # the payloads are declared records (nominal types), so the union's recursion through them is by name
    fields = {
        "int": e.rec(p("signed", e.mb.types_bool()), p("bits", e.mb.types_int())),
        "float": e.rec(p("bits", e.mb.types_int())),
        "list": e.rec(p("elem", t(e, "ref"))),
        "map": e.rec(p("key", t(e, "ref")), p("value", t(e, "ref"))),
        "option": e.rec(p("elem", t(e, "ref"))),
    }
    payloads = {}
    for tag, field_types in fields.items():
        top.append(e.let(tag + "_r", e.call_m(e.v("d"), "record", e.s("themodel " + tag))))
        top.append(e.call_m(e.v(tag + "_r"), "impl", field_types))
        payloads[tag] = e.fld(e.v(tag + "_r"), "type")
    top.append(e.let("named_r", e.call_m(e.v("d"), "record", e.s("themodel named"))))
    payloads["named"] = e.fld(e.v("named_r"), "type")
    for tag in SCALARS:
        payloads[tag] = e.tup()
    for tag, payload in payloads.items():
        top.append(
            e.let(
                "rv_" + tag,
                e.call_m(e.v("ref_u"), "variant", e.rec(p("tag", e.s(tag)), p("type_ref", payload))),
            )
        )


def _kind(e, top):
    top.append(e.let("kind_u", e.call_m0(e.v("d"), "union")))
    top.append(e.let("kind_t", e.fld(e.v("kind_u"), "type")))
    for tag in ["undefined", "struct", "union"]:
        top.append(
            e.let(
                "kv_" + tag,
                e.call_m(e.v("kind_u"), "variant", e.rec(p("tag", e.s(tag)), p("type_ref", e.tup()))),
            )
        )


def _ref_ctors(e, top):
    """The ref constructor functions: each yields a `ref_t` value."""

    def ctor(tag, arg_type, payload):
        if tag not in SCALARS:
            payload = e.mb.as_(payload, e.lower(e.fld(e.v(tag + "_r"), "type")))
        _func(e, top, "ref_" + tag, arg_type, t(e, "ref"), e.seq(e.ret(_as_ref(e, e.call(_ctor(e, tag), payload)))))

    for tag in SCALARS:
        ctor(tag, e.tup(), e.tup())
    bits_t = e.mb.types_int()
    _func(
        e,
        top,
        "ref_int",
        e.rec(p("signed", e.mb.types_bool()), p("bits", bits_t)),
        t(e, "ref"),
        e.seq(
            e.if_only(
                e.not_(_bits_ok(e, _arg(e, "bits"), INT_BITS)),
                _panic(e, e.s("an int has 8, 16, 32 or 64 bits, not "), e.to_str(_arg(e, "bits"))),
            ),
            e.ret(
                _as_ref(
                    e,
                    e.call(
                        _ctor(e, "int"),
                        e.mb.as_(
                            e.rec(p("signed", _arg(e, "signed")), p("bits", _arg(e, "bits"))),
                            e.lower(e.fld(e.v("int_r"), "type")),
                        ),
                    ),
                )
            ),
        ),
    )
    _func(
        e,
        top,
        "ref_float",
        e.rec(p("bits", bits_t)),
        t(e, "ref"),
        e.seq(
            e.if_only(
                e.not_(_bits_ok(e, _arg(e, "bits"), FLOAT_BITS)),
                _panic(e, e.s("a float has 32 or 64 bits, not "), e.to_str(_arg(e, "bits"))),
            ),
            e.ret(
                _as_ref(
                    e,
                    e.call(
                        _ctor(e, "float"),
                        e.mb.as_(e.rec(p("bits", _arg(e, "bits"))), e.lower(e.fld(e.v("float_r"), "type"))),
                    ),
                )
            ),
        ),
    )
    ctor("list", t(e, "ref"), e.rec(p("elem", e.v("arg"))))
    ctor("option", t(e, "ref"), e.rec(p("elem", e.v("arg"))))
    ctor(
        "map",
        e.tup(t(e, "ref"), t(e, "ref")),
        e.rec(p("key", e.mb.field(e.v("arg"), e.n(0))), p("value", e.mb.field(e.v("arg"), e.n(1)))),
    )
    ctor("named", t(e, "handle"), e.rec(p("handle", e.v("arg"))))


def _bits_ok(e, bits, allowed):
    out = None
    for b in allowed:
        test = e.eq(bits, e.int_of(b))
        out = test if out is None else e.mb.if_of([(out, _true(e))], test)
    return out


def _data_obj(e, top, obj, label, fields):
    """The object `obj` (named `label`) over the `(name, type)` fields, each read by a method of its name."""
    top.append(e.let(obj, e.def_object(e.v("d"), label)))
    top.append(e.object_impl(e.v(obj), e.rec(*[p(name, type_) for name, type_ in fields])))
    _getters(e, top, obj, fields)


def _field_obj(e, top):
    _data_obj(
        e,
        top,
        "field",
        "themodel field",
        [
            ("id", _unique_t(e)),
            ("name", e.mb.types_string()),
            ("description", e.mb.types_string()),
            ("type", t(e, "ref")),
        ],
    )


def _variant_obj(e, top):
    _data_obj(
        e,
        top,
        "variant",
        "themodel variant",
        [
            ("id", _unique_t(e)),
            ("name", e.mb.types_string()),
            ("description", e.mb.types_string()),
            ("payload", e.call(e.mb.types_option(), t(e, "ref"))),
        ],
    )


def _handle_obj(e, top):
    top.append(e.let("handle", e.def_object(e.v("d"), "themodel type")))
    top.append(
        e.object_impl(
            e.v("handle"),
            e.rec(
                p("id", _unique_t(e)),
                p("name", e.mb.types_string()),
                p("description", e.mb.types_string()),
                p("model_id", _unique_t(e)),
                p("sealed", e.mb.types_bool()),
                p("kind", e.v("kind_t")),
                p("fields", e.list_type(t(e, "field"))),
                p("variants", e.list_type(t(e, "variant"))),
            ),
        )
    )
    kind_t = e.lower(e.v("kind_t"))
    _getters(
        e,
        top,
        "handle",
        [
            ("id", _unique_t(e)),
            ("name", e.mb.types_string()),
            ("description", e.mb.types_string()),
            ("model_id", _unique_t(e)),
            ("kind", e.v("kind_t")),
            ("fields", e.list_type(t(e, "field"))),
            ("variants", e.list_type(t(e, "variant"))),
        ],
    )
    _method(e, top, "handle", "seal", e.tup(), None, e.mb.set(_in(e, "sealed"), _true(e)))

    def kind_of(tag):
        return e.mb.as_(e.call(e.lower(e.v("kv_" + tag)), e.tup()), kind_t)

    def sealed_check():
        return e.if_only(_in(e, "sealed"), _panic(e, e.s("type "), _in(e, "name"), e.s(" belongs to a finished model")))

    def become(tag):
        return e.seq(
            sealed_check(),
            e.match_of(
                _in(e, "kind"),
                "__k",
                None,
                p("undefined", e.mb.set(_in(e, "kind"), kind_of(tag))),
                p("struct", _panic(e, e.s("type "), _in(e, "name"), e.s(" is already defined"))),
                p("union", _panic(e, e.s("type "), _in(e, "name"), e.s(" is already defined"))),
            ),
        )

    _method(e, top, "handle", "struct", e.tup(), None, become("struct"))
    _method(e, top, "handle", "union", e.tup(), None, become("union"))

    def unique_name(list_, what):
        return e.foreach(
            list_,
            "__m",
            e.if_only(
                e.eq(e.call_m0(e.v("__m"), "name"), _arg(e, "name")),
                _panic(e, e.s("type "), _in(e, "name"), e.s(" already has a " + what + " named "), _arg(e, "name")),
            ),
        )

    def must_be(tag, what):
        return e.match_of(
            _in(e, "kind"),
            "__k",
            _panic(e, e.s("a " + what + " needs a " + tag + " type, and "), _in(e, "name"), e.s(" is not one")),
            p(tag, e.seq()),
        )

    _method(
        e,
        top,
        "handle",
        "field",
        e.rec(p("name", e.mb.types_string()), p("description", e.mb.types_string()), p("type", t(e, "ref"))),
        t(e, "field"),
        e.seq(
            sealed_check(),
            must_be("struct", "field"),
            unique_name(_in(e, "fields"), "field"),
            e.let(
                "__f",
                e.call(
                    e.lower(e.fld(e.v("field"), "new")),
                    e.rec(
                        p("id", _uniq(e)),
                        p("name", _arg(e, "name")),
                        p("description", _arg(e, "description")),
                        p("type", _arg(e, "type")),
                    ),
                ),
            ),
            e.push(_in(e, "fields"), e.v("__f")),
            e.ret(e.v("__f")),
        ),
    )
    _method(
        e,
        top,
        "handle",
        "variant",
        e.rec(
            p("name", e.mb.types_string()),
            p("description", e.mb.types_string()),
            p("payload", e.call(e.mb.types_option(), t(e, "ref"))),
        ),
        t(e, "variant"),
        e.seq(
            sealed_check(),
            must_be("union", "variant"),
            unique_name(_in(e, "variants"), "variant"),
            e.let(
                "__v",
                e.call(
                    e.lower(e.fld(e.v("variant"), "new")),
                    e.rec(
                        p("id", _uniq(e)),
                        p("name", _arg(e, "name")),
                        p("description", _arg(e, "description")),
                        p("payload", _arg(e, "payload")),
                    ),
                ),
            ),
            e.push(_in(e, "variants"), e.v("__v")),
            e.ret(e.v("__v")),
        ),
    )


def _check_ref(e, top):
    """`check_ref((model_id, ref))`: every named ref under `ref` names a handle of the model `model_id`."""

    def check(ref):
        return e.call(_fn(e, "check_ref"), e.tup(e.mb.field(e.v("arg"), e.n(0)), ref))

    _func(
        e,
        top,
        "check_ref",
        e.tup(_unique_t(e), t(e, "ref")),
        None,
        e.match_of(
            e.call_m0(e.mb.field(e.v("arg"), e.n(1)), "view"),
            "__r",
            e.seq(),
            p("list", check(e.fld(e.v("__r"), "elem"))),
            p("option", check(e.fld(e.v("__r"), "elem"))),
            p("map", e.seq(check(e.fld(e.v("__r"), "key")), check(e.fld(e.v("__r"), "value")))),
            p(
                "named",
                e.if_only(
                    e.not_(e.eq(e.call_m0(e.fld(e.v("__r"), "handle"), "model_id"), e.mb.field(e.v("arg"), e.n(0)))),
                    _panic(
                        e,
                        e.s("type "),
                        e.call_m0(e.fld(e.v("__r"), "handle"), "name"),
                        e.s(" belongs to another model"),
                    ),
                ),
            ),
        ),
    )


def _model_obj(e, top):
    top.append(e.let("model", e.def_object(e.v("d"), "themodel model")))
    top.append(
        e.object_impl(
            e.v("model"),
            e.rec(
                p("id", _unique_t(e)),
                p("handles", e.list_type(t(e, "handle"))),
                p("finished", e.mb.types_bool()),
            ),
        )
    )
    kind_t = e.lower(e.v("kind_t"))
    _getters(
        e,
        top,
        "model",
        [("id", _unique_t(e)), ("handles", e.list_type(t(e, "handle"))), ("finished", e.mb.types_bool())],
    )
    _method(
        e,
        top,
        "model",
        "declare",
        e.rec(p("name", e.mb.types_string()), p("description", e.mb.types_string())),
        t(e, "handle"),
        e.seq(
            e.if_only(_in(e, "finished"), _panic(e, e.s("the model is finished; no type can be declared"))),
            e.foreach(
                _in(e, "handles"),
                "__h",
                e.if_only(
                    e.eq(e.call_m0(e.v("__h"), "name"), _arg(e, "name")),
                    _panic(e, e.s("a type named "), _arg(e, "name"), e.s(" is already declared")),
                ),
            ),
            e.let(
                "__h",
                e.call(
                    e.lower(e.fld(e.v("handle"), "new")),
                    e.rec(
                        p("id", _uniq(e)),
                        p("name", _arg(e, "name")),
                        p("description", _arg(e, "description")),
                        p("model_id", _in(e, "id")),
                        p("sealed", _false(e)),
                        p("kind", e.mb.as_(e.call(e.lower(e.v("kv_undefined")), e.tup()), kind_t)),
                        p("fields", e.list_new(e.lower(t(e, "field")))),
                        p("variants", e.list_new(e.lower(t(e, "variant")))),
                    ),
                ),
            ),
            e.push(_in(e, "handles"), e.v("__h")),
            e.ret(e.v("__h")),
        ),
    )
    _method(
        e,
        top,
        "model",
        "handle",
        e.mb.types_string(),
        t(e, "handle"),
        body(
            e,
            e.foreach(
                _in(e, "handles"),
                "__h",
                e.if_only(e.eq(e.call_m0(e.v("__h"), "name"), e.v("arg")), ret_m(e, e.v("__h"))),
            ),
            _panic(e, e.s("no type is named "), e.v("arg")),
        ),
    )

    def check(ref):
        return e.call(_fn(e, "check_ref"), e.tup(_in(e, "id"), ref))

    _method(
        e,
        top,
        "model",
        "finish",
        e.tup(),
        None,
        e.seq(
            e.if_only(_in(e, "finished"), _panic(e, e.s("the model is already finished"))),
            e.foreach(
                _in(e, "handles"),
                "__h",
                e.seq(
                    e.match_of(
                        e.call_m0(e.v("__h"), "kind"),
                        "__k",
                        None,
                        p(
                            "undefined",
                            _panic(
                                e, e.s("type "), e.call_m0(e.v("__h"), "name"), e.s(" was declared but never defined")
                            ),
                        ),
                        p(
                            "struct",
                            e.foreach(e.call_m0(e.v("__h"), "fields"), "__f", check(e.call_m0(e.v("__f"), "type"))),
                        ),
                        p(
                            "union",
                            e.foreach(
                                e.call_m0(e.v("__h"), "variants"),
                                "__v",
                                e.match_of(
                                    e.call_m0(e.v("__v"), "payload"),
                                    "__pl",
                                    None,
                                    p("some", check(e.v("__pl"))),
                                    p("none", e.seq()),
                                ),
                            ),
                        ),
                    ),
                    e.call_m0(e.v("__h"), "seal"),
                ),
            ),
            e.mb.set(_in(e, "finished"), _true(e)),
        ),
    )
    _func(
        e,
        top,
        "model_new",
        e.tup(),
        t(e, "model"),
        e.seq(
            e.ret(
                e.call(
                    e.lower(e.fld(e.v("model"), "new")),
                    e.rec(
                        p("id", _uniq(e)),
                        p("handles", e.list_new(e.lower(t(e, "handle")))),
                        p("finished", _false(e)),
                    ),
                )
            )
        ),
    )


def _texts(e, top):
    """`ref_text(ref)` and `model_text(model)`."""

    def rt(ref):
        return e.call(_fn(e, "ref_text"), ref)

    def num(tag, prefix=""):
        return e.cat(e.s(prefix), e.to_str(e.fld(e.v("__r"), "bits")))

    _func(
        e,
        top,
        "ref_text",
        t(e, "ref"),
        e.mb.types_string(),
        e.seq(
            e.ret(
                e.match_of(
                    e.call_m0(e.v("arg"), "view"),
                    "__r",
                    None,
                    p("bool", e.cat(e.s("bool"))),
                    p("string", e.cat(e.s("string"))),
                    p("bytes", e.cat(e.s("bytes"))),
                    p(
                        "int",
                        e.cat(
                            e.if_else(e.fld(e.v("__r"), "signed"), e.cat(e.s("int")), e.cat(e.s("uint"))), num("int")
                        ),
                    ),
                    p("float", num("float", "float")),
                    p("list", e.cat(e.s("list("), rt(e.fld(e.v("__r"), "elem")), e.s(")"))),
                    p("option", e.cat(e.s("option("), rt(e.fld(e.v("__r"), "elem")), e.s(")"))),
                    p(
                        "map",
                        e.cat(
                            e.s("map("),
                            rt(e.fld(e.v("__r"), "key")),
                            e.s(", "),
                            rt(e.fld(e.v("__r"), "value")),
                            e.s(")"),
                        ),
                    ),
                    p("named", e.cat(e.call_m0(e.fld(e.v("__r"), "handle"), "name"))),
                )
            )
        ),
    )

    def desc(value):
        """` -- description` when the description is not empty."""
        return e.if_else(
            e.eq(e.call_m0(value, "description"), e.s("")),
            e.cat(e.s("")),
            e.cat(e.s(" -- "), e.call_m0(value, "description")),
        )

    _func(
        e,
        top,
        "model_text",
        t(e, "model"),
        e.mb.types_string(),
        e.seq(
            e.let("__lines", e.list_new(e.mb.types_string())),
            e.foreach(
                e.call_m0(e.v("arg"), "handles"),
                "__h",
                e.seq(
                    e.let(
                        "__kind",
                        e.match_of(
                            e.call_m0(e.v("__h"), "kind"),
                            "__k",
                            None,
                            p("undefined", e.cat(e.s("undefined"))),
                            p("struct", e.cat(e.s("struct"))),
                            p("union", e.cat(e.s("union"))),
                        ),
                    ),
                    e.push(
                        e.v("__lines"),
                        e.cat(e.call_m0(e.v("__h"), "name"), e.s(": "), e.v("__kind"), desc(e.v("__h"))),
                    ),
                    e.foreach(
                        e.call_m0(e.v("__h"), "fields"),
                        "__f",
                        e.push(
                            e.v("__lines"),
                            e.cat(
                                e.s("  "),
                                e.call_m0(e.v("__f"), "name"),
                                e.s(": "),
                                rt(e.call_m0(e.v("__f"), "type")),
                                desc(e.v("__f")),
                            ),
                        ),
                    ),
                    e.foreach(
                        e.call_m0(e.v("__h"), "variants"),
                        "__v",
                        e.push(
                            e.v("__lines"),
                            e.cat(
                                e.s("  "),
                                e.call_m0(e.v("__v"), "name"),
                                e.match_of(
                                    e.call_m0(e.v("__v"), "payload"),
                                    "__pl",
                                    None,
                                    p("some", e.cat(e.s("("), rt(e.v("__pl")), e.s(")"))),
                                    p("none", e.cat(e.s(""))),
                                ),
                                desc(e.v("__v")),
                            ),
                        ),
                    ),
                ),
            ),
            e.ret(e.join(e.v("__lines"), "\n")),
        ),
    )


def module(e):
    top = []
    top.append(e.let("d", e.define()))
    top.append(e.option_type_let())
    _refs(e, top)
    _kind(e, top)
    _field_obj(e, top)
    _variant_obj(e, top)
    _handle_obj(e, top)
    top.append(e.call_m(e.v("named_r"), "impl", e.rec(p("handle", t(e, "handle")))))
    _check_ref(e, top)
    _model_obj(e, top)
    _ref_ctors(e, top)
    _texts(e, top)
    top.append(e.finish(e.v("d")))
    top.append(
        e.ret(
            e.rec(
                p("model", e.rec(p("type", t(e, "model")), p("new", e.v("model_new")))),
                p("handle", e.rec(p("type", t(e, "handle")))),
                p("field", e.rec(p("type", t(e, "field")))),
                p("variant", e.rec(p("type", t(e, "variant")))),
                p("kind", e.rec(p("type", e.v("kind_t")))),
                p(
                    "ref",
                    e.rec(
                        p("type", t(e, "ref")),
                        p("view_type", e.v("ref_t")),
                        *[
                            p(tag, e.v("ref_" + tag))
                            for tag in SCALARS + ["int", "float", "list", "map", "option", "named"]
                        ],
                    ),
                ),
                p("ref_text", e.v("ref_text")),
                p("model_text", e.v("model_text")),
            )
        )
    )
    return top
