"""jiff-js.atz: the jiff port on the js target. Every int is a `bigint`, js's exact integer (its `/` truncates, as
Rust's does; `wrap` between ints is the identity); the bool is js's. A struct is a `js.record` (declared, then given
its fields; a record literal converts to it), a union a `js.tagged` with a `js.variant` constructor per variant (one
without a payload takes `undefined`).

Exports, by the spec's names (spec.py): every function (a function dependency, declared then
implemented, taking its parameters as a tuple, one as itself; a fallible one returns its result union), every
struct's type, every enum (`{type, <variant>...}`, payload-less variants), `e` and the result unions `r_<ty>`
(`{type, <variant>...}`), and `text_from_string`, `text_to_string` (a `text` from and to a js string: the result
union `r_text`, the error `text_invalid_utf8` when the bytes are not UTF-8).

Text (spec.KIT_TYPES): a `text` is a `Uint8Array` of UTF-8 bytes (js.atz's `uint8array`; binary data, `bytes`, is a
`Uint8Array` too, taken as itself by the exported functions) and a `sink` the object
`JiffSink`, a growable byte buffer (`items`, a `Uint8Array` doubling when full, and `n`, the bytes used). The exported
form of a function taking a `text` takes a js string instead (a `TextEncoder` encodes); that of a printer has no sink
parameter and returns the string it printed (a `TextDecoder` decodes: a printer writes UTF-8 only). A `text` result,
and a `text` inside a struct, stays a `Uint8Array`: `text_to_string` decodes it with a fatal `TextDecoder`, its
`TypeError` on bytes that are not UTF-8 caught as the error. The kit's sink functions are not exported.

The bundled time zone database (tzdb.py, spec.KIT_TYPES `tzdb`) is the record `Jiff_tzdb` of the kit's constant data
(`js.data_dep`s: module constants, once per app): `names` and `data`, `Uint8Array`s of the names' bytes and the TZif
data's, and `index`, an `Int32Array` of four per name (jiff-tzdb.atz's flat lists: tzdb_module.flat_lets);
`tzdb_bundled()` makes the record over them and a name or a zone's data is a `subarray` view, never a copy."""

from ..eco_mb import entry
from . import kit, now_js, spec, tzdb_module

FILE = "jiff-js.atz"

# the kit's name (spec.KITS)
KIT = "js"

# A bigint is unbounded: it is the i128 too (spec.REPRS).
REPR = "native"


def _js(builder, name):
    return builder.field(builder.use("js"), name)


def prim_name(prim):
    """js's type of an abstract prim: its bool, `number` for the float, `bigint` for every int."""
    return {"bool": "bool", "f64": "number"}.get(prim, "bigint")


SINK_CAPACITY = 16


class Body:
    """Op values in a function body: the module's bindings one stage up."""

    def __init__(self, builder, f):
        self.builder = builder
        self.f = f

    def _lo(self, name):
        return self.builder.lower(self.builder.use(name))

    def prim(self, prim):
        if spec.is_kit_type(prim):
            return self._lo("t_" + prim)
        return self.builder.lower(_js(self.builder, prim_name(prim)))

    def struct(self, name):
        return self._lo("s_" + name)

    def ref_type(self, ty):
        """A borrow is the value (spec.ref_: memory is managed)."""
        return kit.ty_of(self, ty)

    def shared_type(self, name):
        """A counted struct is the struct (spec.shared_: memory is managed)."""
        return self.struct(name)

    def union(self, name):
        return self._lo("u_" + name)

    def enum_type(self, name):
        return self._lo("ut_n_" + name)

    def option(self, ty):
        return self._lo("u_o_" + ty)

    def option_type(self, ty):
        return self._lo("ut_o_" + ty)

    def fn(self, name):
        return self._lo("fn_" + name)

    def param(self, name):
        return self.builder.use(name)

    def text_const(self, value):
        """The text of the string `value` (`text_from_string`: a `TextEncoder`'s encoding)."""
        return self.builder.call(
            self._lo("text_from_string"),
            self.builder.module_builder.as_(
                self.builder.string(value), self.builder.lower(_js(self.builder, "string"))
            ),
        )

    def core(self, area):
        return self._lo("jiff_" + area)


class TopBody:
    def __init__(self, builder):
        self.builder = builder

    def prim(self, prim):
        if spec.is_kit_type(prim):
            return self.builder.use("t_" + prim)
        return _js(self.builder, prim_name(prim))

    def struct(self, name):
        return self.builder.use("s_" + name)

    def ref_type(self, ty):
        return kit.ty_of(self, ty)

    def shared_type(self, name):
        return self.struct(name)

    def enum_type(self, name):
        return self.builder.use("ut_n_" + name)

    def option_type(self, ty):
        return self.builder.use("ut_o_" + ty)


def _fn_t(builder, params, ret):
    """js's function type (kit.fn_t of js-es2020.atz's)."""
    return kit.fn_t(builder, "js", params, ret)


def _union(builder, x, tb, name, variants):
    """The js.tagged union `name`: `ut_<name>` its type, `u_<name>` its op value."""
    payloads = []
    for variant, payload in variants:
        if payload is None:
            ty = _js(builder, "undefined")
        elif payload == "e":
            ty = builder.use("ut_e")
        elif payload == kit.STRING:
            ty = _js(builder, "string")
        else:
            ty = kit.ty_of(tb, payload)
        payloads.append(entry(variant, ty))
    x.append(builder.let("ut_" + name, builder.call(_js(builder, "tagged"), builder.record(*payloads))))
    ctors = [
        entry(
            variant,
            builder.call(
                _js(builder, "variant"),
                builder.record(entry("ty", builder.use("ut_" + name)), entry("key", builder.string(variant))),
            ),
        )
        for variant, _ in variants
    ]
    x.append(builder.let("u_" + name, builder.record(entry("type", builder.use("ut_" + name)), *ctors)))


def _object(builder, x, bind, name, fields, methods):
    """The declared js object type `bind` named `name`: `fields` and `methods` ({name: type expression})."""
    x.append(
        builder.let(bind, builder.call(_js(builder, "object"), builder.record(entry("name", builder.string(name)))))
    )
    members = [
        entry("object", builder.use(bind)),
        entry("fields", builder.record(*fields)),
        entry("methods", builder.record(*methods)),
    ]
    x.append(builder.call(_js(builder, "members"), builder.record(*members)))


def _text_decls(builder, x):
    """The text types (`t_text`, `t_sink`), `TextEncoder` and `TextDecoder` (`enc_t`, `enc_new`, `dec_t`,
    `dec_new`) and the `Uint8Array` constructor `u8_new`."""
    x.append(builder.let("t_text", builder.field(_js(builder, "uint8array"), "type")))
    x.append(builder.let("u8_new", builder.field(_js(builder, "uint8array"), "new")))
    # binary data (spec.KIT_TYPES `bytes`) is a `Uint8Array` too
    x.append(builder.let("t_bytes", builder.field(_js(builder, "uint8array"), "type")))
    # the owned buffers (spec.BUF_TYPES) are the texts and bytes themselves: memory is managed
    x.append(builder.let("t_text_buf", builder.use("t_text")))
    x.append(builder.let("t_bytes_buf", builder.use("t_bytes")))
    _object(
        builder,
        x,
        "enc_t",
        "TextEncoder",
        [],
        [entry("encode", _fn_t(builder, [_js(builder, "string")], builder.use("t_text")))],
    )
    _object(
        builder,
        x,
        "dec_t",
        "TextDecoder",
        [],
        [entry("decode", _fn_t(builder, [builder.use("t_text")], _js(builder, "string")))],
    )
    for bind, name, ty in [("enc_new", "TextEncoder", "enc_t"), ("dec_new", "TextDecoder", "dec_t")]:
        ctor = builder.call(
            _js(builder, "ctor"), builder.record(entry("params", builder.tuple()), entry("ret", builder.use(ty)))
        )
        x.append(
            builder.let(
                bind,
                builder.call(
                    _js(builder, "global_fn"), builder.record(entry("name", builder.string(name)), entry("ty", ctor))
                ),
            )
        )
    _object(
        builder,
        x,
        "t_sink",
        "JiffSink",
        [entry("items", builder.use("t_text")), entry("n", _js(builder, "number"))],
        [],
    )


def _tzdb_decls(builder, x):
    """The record type `t_tzdb` (`Jiff_tzdb`) of the bundled time zone database."""
    x.append(
        builder.let(
            "t_tzdb",
            builder.call(_js(builder, "record_declare"), builder.record(entry("name", builder.string("Jiff_tzdb")))),
        )
    )
    fields = builder.record(
        entry("names", builder.use("t_text")),
        entry("data", builder.use("t_bytes")),
        entry("index", builder.field(_js(builder, "int32array"), "type")),
    )
    x.append(
        builder.call(
            _js(builder, "record_impl"), builder.record(entry("rec", builder.use("t_tzdb")), entry("fields", fields))
        )
    )


# The bundled time zone database's data (jiff-tzdb.atz's flat lists, tzdb_module.FLAT): (record field, list,
# typed array).
TZDB_DATA = [
    ("names", "tzdb_name_bytes", "uint8array"),
    ("data", "tzdb_data_bytes", "uint8array"),
    ("index", "tzdb_index", "int32array"),
]


def _tzdb_data(builder, x):
    """The bundled database's data (jiff-tzdb.atz's flat lists, tzdb_module.lists), each list a `js.data_dep`
    (`<list>_dep`), the kit function `tzdb_bundled`'s (`_kit_body`)."""
    x += tzdb_module.lists(builder)
    for _, values, array in TZDB_DATA:
        dep = builder.record(
            entry("name", builder.string("jiff_" + values)),
            entry("ty", builder.field(_js(builder, array), "type")),
            entry("values", builder.use(values)),
        )
        x.append(builder.let(values + "_dep", builder.call(_js(builder, "data_dep"), dep)))


def _dep(builder, x, bind, name, params, ty, code):
    """The js function dependency `bind` (declared, then given the staged body `code`)."""
    declared = builder.record(
        entry("name", builder.string(name)),
        entry("params", builder.tuple(*[builder.string(n) for n in params])),
        entry("ty", ty),
    )
    x.append(builder.let(bind, builder.call(_js(builder, "func_declare"), declared)))
    x.append(
        builder.let(
            bind,
            builder.call(
                _js(builder, "func_impl"),
                builder.record(entry("dep", builder.use(bind)), entry("body", builder.stage(code))),
            ),
        )
    )


def _num(builder, value):
    return builder.module_builder.as_(builder.number(value), builder.lower(_js(builder, "number")))


def _to_number(builder, x):
    return builder.call_method(x, "to_float", builder.lower(_js(builder, "number")))


def _to_bigint(builder, x):
    return builder.call_method(x, "trunc", builder.lower(_js(builder, "bigint")))


def _decode(builder, bytes_):
    return builder.call_method(builder.call(builder.lower(builder.use("dec_new")), builder.tuple()), "decode", bytes_)


def _text_deps(builder, x):
    """`text_from_string`, `sink_new` (an empty sink) and `sink_text` (a sink's bytes as a string)."""
    string, text, sink = _js(builder, "string"), builder.use("t_text"), builder.use("t_sink")
    encode = builder.call_method(
        builder.call(builder.lower(builder.use("enc_new")), builder.tuple()), "encode", builder.use("s")
    )
    _dep(
        builder,
        x,
        "text_from_string",
        "jiff_text_from_string",
        ["s"],
        _fn_t(builder, [string], text),
        builder.sequence(builder.return_(encode)),
    )
    fresh = builder.record(
        entry("items", builder.call(builder.lower(builder.use("u8_new")), _num(builder, SINK_CAPACITY))),
        entry("n", _num(builder, 0)),
    )
    _dep(
        builder,
        x,
        "sink_new",
        "jiff_sink_new",
        [],
        _fn_t(builder, [], sink),
        builder.sequence(builder.return_(builder.module_builder.as_(fresh, builder.lower(sink)))),
    )
    used = builder.call_method(
        builder.field(builder.use("w"), "items"),
        "subarray",
        builder.tuple(_num(builder, 0), builder.field(builder.use("w"), "n")),
    )
    _dep(
        builder,
        x,
        "sink_text",
        "jiff_sink_text",
        ["w"],
        _fn_t(builder, [builder.use("t_sink")], _js(builder, "string")),
        builder.sequence(builder.return_(_decode(builder, used))),
    )


def _text_to_string(builder, x):
    """`text_to_string` (after the unions): a text's string in the result union spec.PRINTER_RESULT, decoded by a
    `TextDecoder("utf-8", {fatal: true})` (`TextDecoderFatal`: its `decode` throws a `TypeError` on bytes that are
    not UTF-8, caught as the error `text_invalid_utf8`)."""
    string, mb = _js(builder, "string"), builder.module_builder
    _object(builder, x, "type_error_t", "TypeError", [], [])
    _object(builder, x, "dec_opts_t", "TextDecoderOptions", [entry("fatal", _js(builder, "bool"))], [])
    decode_t = builder.call(
        _js(builder, "fn"),
        builder.record(
            entry("params", builder.tuple(builder.use("t_text"))),
            entry("ret", string),
            entry("throws", builder.use("type_error_t")),
        ),
    )
    _object(builder, x, "dec_fatal_t", "TextDecoderFatal", [], [entry("decode", decode_t)])
    ctor = builder.call(
        _js(builder, "ctor"),
        builder.record(
            entry("params", builder.tuple(string, builder.use("dec_opts_t"))), entry("ret", builder.use("dec_fatal_t"))
        ),
    )
    x.append(
        builder.let(
            "dec_fatal_new",
            builder.call(
                _js(builder, "global_fn"),
                builder.record(entry("name", builder.string("TextDecoder")), entry("ty", ctor)),
            ),
        )
    )
    r = lambda: builder.lower(builder.use("u_" + spec.PRINTER_RESULT))  # noqa: E731
    errs = lambda: builder.lower(builder.use("u_e"))  # noqa: E731
    opts = mb.as_(
        builder.record(entry("fatal", mb.as_(builder.boolean(True), builder.lower(_js(builder, "bool"))))),
        builder.lower(builder.use("dec_opts_t")),
    )
    decoder = builder.call(
        builder.lower(builder.use("dec_fatal_new")),
        builder.tuple(mb.as_(builder.string("utf-8"), builder.lower(string)), opts),
    )
    decoded = builder.call_method(decoder, "decode", builder.use("t"))
    invalid = mb.as_(
        builder.call(builder.field(errs(), "text_invalid_utf8"), builder.tuple()), builder.field(errs(), "type")
    )
    converted = mb.try_catch_finally(
        mb.as_(builder.call(builder.field(r(), "ok"), decoded), builder.field(r(), "type")),
        (
            "__invalid",
            builder.lower(builder.use("type_error_t")),
            mb.as_(builder.call(builder.field(r(), "err"), invalid), builder.field(r(), "type")),
        ),
        None,
    )
    ty = _fn_t(builder, [builder.use("t_text")], builder.use("ut_" + spec.PRINTER_RESULT))
    _dep(builder, x, "text_to_string", "jiff_text_to_string", ["t"], ty, builder.sequence(builder.return_(converted)))


def _kit_body(builder, f):
    """The body (statements) of the kit function `f` (text.py): a text is a `Uint8Array`, a sink a `JiffSink`."""
    v, mb = builder.use, builder.module_builder
    items, n = builder.field(v("w"), "items"), builder.field(v("w"), "n")

    def grow():
        """Doubles the sink's bytes when they are full."""
        items_ = builder.field(v("w"), "items")
        grown = builder.call(
            builder.lower(v("u8_new")), mb.operator_mul(builder.field(items_, "length"), _num(builder, 2))
        )
        return builder.if_only(
            builder.equal(builder.field(v("w"), "n"), builder.field(builder.field(v("w"), "items"), "length")),
            builder.sequence(
                builder.let("grown", grown),
                builder.call_method(v("grown"), "set", builder.tuple(builder.field(v("w"), "items"), _num(builder, 0))),
                mb.set(builder.field(v("w"), "items"), v("grown")),
            ),
        )

    def length(t):
        return [builder.return_(_to_bigint(builder, builder.field(v(t), "length")))]

    def tzdb_at(k):
        """The name `i`'s entry `k` in a `tzdb`'s index (kit.tzdb_entry)."""
        return builder.call_method(
            builder.field(v("db"), "index"),
            "at",
            kit.tzdb_entry(builder, _to_number(builder, v("i")), k, lambda n: _num(builder, n)),
        )

    def tzdb_view(field, k):
        return [
            builder.return_(
                builder.call_method(
                    builder.field(v("db"), field), "subarray", builder.tuple(tzdb_at(k), tzdb_at(k + 1))
                )
            )
        ]

    def byte(t):
        return [builder.return_(_to_bigint(builder, builder.call_method(v(t), "at", _to_number(builder, v("i")))))]

    def sub(t):
        return [
            builder.return_(
                builder.call_method(
                    v(t), "subarray", builder.tuple(_to_number(builder, v("start")), _to_number(builder, v("end")))
                )
            )
        ]

    bodies = {
        "text_len": lambda: length("t"),
        "text_byte": lambda: byte("t"),
        "text_sub": lambda: sub("t"),
        "bytes_len": lambda: length("b"),
        "bytes_byte": lambda: byte("b"),
        "bytes_text": lambda: sub("b"),
        "bytes_sub": lambda: sub("b"),
        "sink_push": lambda: [
            grow(),
            mb.set(builder.call_method(items, "at", builder.field(v("w"), "n")), _to_number(builder, v("b"))),
            mb.set(n, mb.operator_add(builder.field(v("w"), "n"), _num(builder, 1))),
            builder.return_(_to_bigint(builder, builder.field(v("w"), "n"))),
        ],
        "sink_len": lambda: [builder.return_(_to_bigint(builder, builder.field(v("w"), "n")))],
        # the bundled time zone database (`_tzdb_data`): `index` holds four per name
        "tzdb_len": lambda: [
            builder.return_(
                _to_bigint(
                    builder,
                    mb.operator_div(
                        builder.field(builder.field(v("db"), "index"), "length"), _num(builder, kit.TZDB_STRIDE)
                    ),
                )
            )
        ],
        "tzdb_name": lambda: tzdb_view("names", kit.TZDB_NAME),
        "tzdb_tzif": lambda: tzdb_view("data", kit.TZDB_TZIF),
        **kit.managed_bodies(
            builder, lambda x: [builder.return_(x)], lambda name: builder.lower(builder.use("s_" + name)), v
        ),
        # the record of the kit's data (`_tzdb_data`), each dependency taken as its typed array (a record literal
        # converts values of its field types only)
        "tzdb_bundled": lambda: [
            builder.return_(
                builder.module_builder.as_(
                    builder.record(
                        *[
                            entry(
                                field,
                                builder.module_builder.as_(
                                    builder.lower(builder.use(values + "_dep")),
                                    builder.lower(builder.field(_js(builder, array), "type")),
                                ),
                            )
                            for field, values, array in TZDB_DATA
                        ]
                    ),
                    builder.lower(builder.use("t_tzdb")),
                )
            )
        ],
    }
    if _has_system():
        bodies.update(now_js.bodies(builder, Body(builder, f)))
    assert sorted(bodies) == sorted(g.name for g in spec.fns_for(KIT) if spec.is_kit_fn(g)), sorted(bodies)
    return bodies[f.name]()


def _has_system():
    """Whether the kit builds the now area (now.py: its kit functions are node's, now_js.py)."""
    return any(f.name == "system_clock" for f in spec.fns_for(KIT))


def _public_ty(tb, ty):
    """The type of the parameter type `ty` in an exported form: a js string for a `text`."""
    return _js(tb.builder, "string") if ty == "text" else kit.ty_of(tb, ty)


def _public_body(builder, body, f):
    """The exported form of `f` (`kit.public`): its `text` parameters encoded, a fresh sink for a printer, the printed
    text decoded."""
    args = []
    for name, ty in f.params:
        if ty == "text":
            args.append(builder.call(builder.lower(builder.use("text_from_string")), builder.use(name)))
        elif ty == "sink":
            args.append(builder.use("sink"))
        else:
            args.append(builder.use(name))
    call = builder.call(body.fn(f.name), args[0] if len(args) == 1 else builder.tuple(*args))
    if spec.is_printer(f):
        fresh = builder.let("sink", builder.call(builder.lower(builder.use("sink_new")), builder.tuple()))
        text = builder.call(builder.lower(builder.use("sink_text")), builder.use("sink"))
        if not f.fallible:
            return builder.sequence(fresh, call, builder.return_(text))

        printed = kit.printer_result(builder, lambda: body.union(spec.PRINTER_RESULT), call, text)
        return builder.sequence(fresh, builder.return_(printed))
    return builder.sequence(builder.return_(call))


def module(builder):
    tb = TopBody(builder)
    x = [*kit.core_imports(builder, KIT), builder.let("js", builder.import_local("js", "js-es2020.atz"))]
    _text_decls(builder, x)
    _tzdb_decls(builder, x)
    _text_deps(builder, x)
    for s in spec.structs_for(REPR, KIT):
        x.append(
            builder.let(
                "s_" + s.name,
                builder.call(
                    _js(builder, "record_declare"), builder.record(entry("name", builder.string("Jiff_" + s.name)))
                ),
            )
        )
    for name, variants in kit.enums(KIT):
        _union(builder, x, tb, name, variants)
    # an option is the js.tagged union of `some` and `none`
    for ty in spec.options_for(KIT):
        _union(builder, x, tb, "o_" + ty, [("some", ty), ("none", None)])
    for s in spec.structs_for(REPR, KIT):
        fields = builder.record(*[entry(n, kit.ty_of(tb, ty)) for n, ty in s.fields])
        x.append(
            builder.call(
                _js(builder, "record_impl"),
                builder.record(entry("rec", builder.use("s_" + s.name)), entry("fields", fields)),
            )
        )
    for name, variants in kit.unions(KIT):
        _union(builder, x, tb, name, variants)
    _text_to_string(builder, x)
    if _has_system():
        now_js.decls(builder, x, _object)
    for f in spec.fns_for(KIT):
        ret = builder.use("ut_" + spec.result_name(f.ret)) if f.fallible else kit.ty_of(tb, f.ret)
        x.append(
            builder.let(
                "fn_" + f.name,
                builder.call(
                    _js(builder, "func_declare"),
                    builder.record(
                        entry("name", builder.string("jiff_" + f.name)),
                        entry("params", builder.tuple(*[builder.string(n) for n, _ in f.params])),
                        entry("ty", _fn_t(builder, [kit.ty_of(tb, ty) for _, ty in f.params], ret)),
                    ),
                ),
            )
        )
    _tzdb_data(builder, x)
    for f in spec.fns_for(KIT):
        if spec.is_kit_fn(f):
            code = builder.sequence(*_kit_body(builder, f))
        else:
            code = builder.sequence(builder.return_(kit.core_call(builder, Body(builder, f), f, REPR)))
        x.append(
            builder.let(
                "fn_" + f.name,
                builder.call(
                    _js(builder, "func_impl"),
                    builder.record(entry("dep", builder.use("fn_" + f.name)), entry("body", builder.stage(code))),
                ),
            )
        )
    public = [f for f in spec.fns_for(KIT) if kit.exported(f)]
    for f in public:
        if not kit.public(f):
            continue
        params = [(n, ty) for n, ty in f.params if ty != "sink"]
        ret = _js(builder, "string") if spec.is_printer(f) else kit.ty_of(tb, f.ret)
        if f.fallible:
            ret = builder.use("ut_" + (spec.PRINTER_RESULT if spec.is_printer(f) else spec.result_name(f.ret)))
        ty = _fn_t(builder, [_public_ty(tb, t_) for _, t_ in params], ret)
        _dep(
            builder,
            x,
            "fnp_" + f.name,
            "jiff_" + f.name + "_str",
            [n for n, _ in params],
            ty,
            _public_body(builder, Body(builder, f), f),
        )
    exports = [builder.entry(f.name, builder.use(("fnp_" if kit.public(f) else "fn_") + f.name)) for f in public]
    exports += [entry(n, builder.use(n)) for n in ["text_from_string", "text_to_string"]]
    exports += [entry("tzdb", builder.use("t_tzdb"))]
    exports += [entry(s.name, builder.use("s_" + s.name)) for s in spec.structs_for(REPR, KIT)]
    exports += [entry(n.name, builder.use("u_n_" + n.name)) for n in spec.enums_for(KIT)]
    exports += [entry(name, builder.use("u_" + name)) for name, _ in kit.unions(KIT)]
    exports += [entry("o_" + ty, builder.use("u_o_" + ty)) for ty in spec.options_for(KIT)]
    x.append(builder.return_(builder.record(*exports)))
    return x
