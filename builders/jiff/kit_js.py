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

from ..eco_mb import p
from . import kit, now_js, spec, tzdb_module

FILE = "jiff-js.atz"

# the kit's name (spec.KITS)
KIT = "js"

# A bigint is unbounded: it is the i128 too (spec.REPRS).
REPR = "native"


def _js(e, name):
    return e.fld(e.v("js"), name)


def prim_name(prim):
    """js's type of an abstract prim: its bool, `number` for the float, `bigint` for every int."""
    return {"bool": "bool", "f64": "number"}.get(prim, "bigint")


SINK_CAPACITY = 16


class Body:
    """Op values in a function body: the module's bindings one stage up."""

    def __init__(self, e, f):
        self.e = e
        self.f = f

    def _lo(self, name):
        return self.e.lower(self.e.v(name))

    def prim(self, prim):
        if spec.is_kit_type(prim):
            return self._lo("t_" + prim)
        return self.e.lower(_js(self.e, prim_name(prim)))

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
        return self.e.v(name)

    def text_const(self, value):
        """The text of the string `value` (`text_from_string`: a `TextEncoder`'s encoding)."""
        return self.e.call(
            self._lo("text_from_string"), self.e.mb.as_(self.e.s(value), self.e.lower(_js(self.e, "string")))
        )

    def core(self, area):
        return self._lo("jiff_" + area)


class TopBody:
    def __init__(self, e):
        self.e = e

    def prim(self, prim):
        if spec.is_kit_type(prim):
            return self.e.v("t_" + prim)
        return _js(self.e, prim_name(prim))

    def struct(self, name):
        return self.e.v("s_" + name)

    def ref_type(self, ty):
        return kit.ty_of(self, ty)

    def shared_type(self, name):
        return self.struct(name)

    def enum_type(self, name):
        return self.e.v("ut_n_" + name)

    def option_type(self, ty):
        return self.e.v("ut_o_" + ty)


def _fn_t(e, params, ret):
    """js's function type (kit.fn_t of js-es2020.atz's)."""
    return kit.fn_t(e, "js", params, ret)


def _union(e, x, tb, name, variants):
    """The js.tagged union `name`: `ut_<name>` its type, `u_<name>` its op value."""
    payloads = []
    for variant, payload in variants:
        if payload is None:
            ty = _js(e, "undefined")
        elif payload == "e":
            ty = e.v("ut_e")
        elif payload == kit.STRING:
            ty = _js(e, "string")
        else:
            ty = kit.ty_of(tb, payload)
        payloads.append(p(variant, ty))
    x.append(e.let("ut_" + name, e.call(_js(e, "tagged"), e.rec(*payloads))))
    ctors = [
        p(variant, e.call(_js(e, "variant"), e.rec(p("ty", e.v("ut_" + name)), p("key", e.s(variant)))))
        for variant, _ in variants
    ]
    x.append(e.let("u_" + name, e.rec(p("type", e.v("ut_" + name)), *ctors)))


def _object(e, x, bind, name, fields, methods):
    """The declared js object type `bind` named `name`: `fields` and `methods` ({name: type expression})."""
    x.append(e.let(bind, e.call(_js(e, "object"), e.rec(p("name", e.s(name))))))
    members = [p("object", e.v(bind)), p("fields", e.rec(*fields)), p("methods", e.rec(*methods))]
    x.append(e.call(_js(e, "members"), e.rec(*members)))


def _text_decls(e, x):
    """The text types (`t_text`, `t_sink`), `TextEncoder` and `TextDecoder` (`enc_t`, `enc_new`, `dec_t`,
    `dec_new`) and the `Uint8Array` constructor `u8_new`."""
    x.append(e.let("t_text", e.fld(_js(e, "uint8array"), "type")))
    x.append(e.let("u8_new", e.fld(_js(e, "uint8array"), "new")))
    # binary data (spec.KIT_TYPES `bytes`) is a `Uint8Array` too
    x.append(e.let("t_bytes", e.fld(_js(e, "uint8array"), "type")))
    # the owned buffers (spec.BUF_TYPES) are the texts and bytes themselves: memory is managed
    x.append(e.let("t_text_buf", e.v("t_text")))
    x.append(e.let("t_bytes_buf", e.v("t_bytes")))
    _object(e, x, "enc_t", "TextEncoder", [], [p("encode", _fn_t(e, [_js(e, "string")], e.v("t_text")))])
    _object(e, x, "dec_t", "TextDecoder", [], [p("decode", _fn_t(e, [e.v("t_text")], _js(e, "string")))])
    for bind, name, ty in [("enc_new", "TextEncoder", "enc_t"), ("dec_new", "TextDecoder", "dec_t")]:
        ctor = e.call(_js(e, "ctor"), e.rec(p("params", e.tup()), p("ret", e.v(ty))))
        x.append(e.let(bind, e.call(_js(e, "global_fn"), e.rec(p("name", e.s(name)), p("ty", ctor)))))
    _object(e, x, "t_sink", "JiffSink", [p("items", e.v("t_text")), p("n", _js(e, "number"))], [])


def _tzdb_decls(e, x):
    """The record type `t_tzdb` (`Jiff_tzdb`) of the bundled time zone database."""
    x.append(e.let("t_tzdb", e.call(_js(e, "record_declare"), e.rec(p("name", e.s("Jiff_tzdb"))))))
    fields = e.rec(
        p("names", e.v("t_text")), p("data", e.v("t_bytes")), p("index", e.fld(_js(e, "int32array"), "type"))
    )
    x.append(e.call(_js(e, "record_impl"), e.rec(p("rec", e.v("t_tzdb")), p("fields", fields))))


# The bundled time zone database's data (jiff-tzdb.atz's flat lists, tzdb_module.FLAT): (record field, list,
# typed array).
TZDB_DATA = [
    ("names", "tzdb_name_bytes", "uint8array"),
    ("data", "tzdb_data_bytes", "uint8array"),
    ("index", "tzdb_index", "int32array"),
]


def _tzdb_data(e, x):
    """The bundled database's data (jiff-tzdb.atz's flat lists, tzdb_module.lists), each list a `js.data_dep`
    (`<list>_dep`), the kit function `tzdb_bundled`'s (`_kit_body`)."""
    x += tzdb_module.lists(e)
    for _, values, array in TZDB_DATA:
        dep = e.rec(p("name", e.s("jiff_" + values)), p("ty", e.fld(_js(e, array), "type")), p("values", e.v(values)))
        x.append(e.let(values + "_dep", e.call(_js(e, "data_dep"), dep)))


def _dep(e, x, bind, name, params, ty, code):
    """The js function dependency `bind` (declared, then given the staged body `code`)."""
    declared = e.rec(p("name", e.s(name)), p("params", e.tup(*[e.s(n) for n in params])), p("ty", ty))
    x.append(e.let(bind, e.call(_js(e, "func_declare"), declared)))
    x.append(e.let(bind, e.call(_js(e, "func_impl"), e.rec(p("dep", e.v(bind)), p("body", e.stage(code))))))


def _num(e, value):
    return e.mb.as_(e.n(value), e.lower(_js(e, "number")))


def _to_number(e, x):
    return e.call_m(x, "to_float", e.lower(_js(e, "number")))


def _to_bigint(e, x):
    return e.call_m(x, "trunc", e.lower(_js(e, "bigint")))


def _decode(e, bytes_):
    return e.call_m(e.call(e.lower(e.v("dec_new")), e.tup()), "decode", bytes_)


def _text_deps(e, x):
    """`text_from_string`, `sink_new` (an empty sink) and `sink_text` (a sink's bytes as a string)."""
    string, text, sink = _js(e, "string"), e.v("t_text"), e.v("t_sink")
    encode = e.call_m(e.call(e.lower(e.v("enc_new")), e.tup()), "encode", e.v("s"))
    _dep(e, x, "text_from_string", "jiff_text_from_string", ["s"], _fn_t(e, [string], text), e.seq(e.ret(encode)))
    fresh = e.rec(p("items", e.call(e.lower(e.v("u8_new")), _num(e, SINK_CAPACITY))), p("n", _num(e, 0)))
    _dep(e, x, "sink_new", "jiff_sink_new", [], _fn_t(e, [], sink), e.seq(e.ret(e.mb.as_(fresh, e.lower(sink)))))
    used = e.call_m(e.fld(e.v("w"), "items"), "subarray", e.tup(_num(e, 0), e.fld(e.v("w"), "n")))
    _dep(
        e,
        x,
        "sink_text",
        "jiff_sink_text",
        ["w"],
        _fn_t(e, [e.v("t_sink")], _js(e, "string")),
        e.seq(e.ret(_decode(e, used))),
    )


def _text_to_string(e, x):
    """`text_to_string` (after the unions): a text's string in the result union spec.PRINTER_RESULT, decoded by a
    `TextDecoder("utf-8", {fatal: true})` (`TextDecoderFatal`: its `decode` throws a `TypeError` on bytes that are
    not UTF-8, caught as the error `text_invalid_utf8`)."""
    string, mb = _js(e, "string"), e.mb
    _object(e, x, "type_error_t", "TypeError", [], [])
    _object(e, x, "dec_opts_t", "TextDecoderOptions", [p("fatal", _js(e, "bool"))], [])
    decode_t = e.call(
        _js(e, "fn"), e.rec(p("params", e.tup(e.v("t_text"))), p("ret", string), p("throws", e.v("type_error_t")))
    )
    _object(e, x, "dec_fatal_t", "TextDecoderFatal", [], [p("decode", decode_t)])
    ctor = e.call(_js(e, "ctor"), e.rec(p("params", e.tup(string, e.v("dec_opts_t"))), p("ret", e.v("dec_fatal_t"))))
    x.append(e.let("dec_fatal_new", e.call(_js(e, "global_fn"), e.rec(p("name", e.s("TextDecoder")), p("ty", ctor)))))
    r = lambda: e.lower(e.v("u_" + spec.PRINTER_RESULT))  # noqa: E731
    errs = lambda: e.lower(e.v("u_e"))  # noqa: E731
    opts = mb.as_(e.rec(p("fatal", mb.as_(e.b(True), e.lower(_js(e, "bool"))))), e.lower(e.v("dec_opts_t")))
    decoder = e.call(e.lower(e.v("dec_fatal_new")), e.tup(mb.as_(e.s("utf-8"), e.lower(string)), opts))
    decoded = e.call_m(decoder, "decode", e.v("t"))
    invalid = mb.as_(e.call(e.fld(errs(), "text_invalid_utf8"), e.tup()), e.fld(errs(), "type"))
    converted = mb.try_catch_finally(
        mb.as_(e.call(e.fld(r(), "ok"), decoded), e.fld(r(), "type")),
        ("__invalid", e.lower(e.v("type_error_t")), mb.as_(e.call(e.fld(r(), "err"), invalid), e.fld(r(), "type"))),
        None,
    )
    ty = _fn_t(e, [e.v("t_text")], e.v("ut_" + spec.PRINTER_RESULT))
    _dep(e, x, "text_to_string", "jiff_text_to_string", ["t"], ty, e.seq(e.ret(converted)))


def _kit_body(e, f):
    """The body (statements) of the kit function `f` (text.py): a text is a `Uint8Array`, a sink a `JiffSink`."""
    v, mb = e.v, e.mb
    items, n = e.fld(v("w"), "items"), e.fld(v("w"), "n")

    def grow():
        """Doubles the sink's bytes when they are full."""
        items_ = e.fld(v("w"), "items")
        grown = e.call(e.lower(v("u8_new")), mb.operator_mul(e.fld(items_, "length"), _num(e, 2)))
        return e.if_only(
            e.eq(e.fld(v("w"), "n"), e.fld(e.fld(v("w"), "items"), "length")),
            e.seq(
                e.let("grown", grown),
                e.call_m(v("grown"), "set", e.tup(e.fld(v("w"), "items"), _num(e, 0))),
                mb.set(e.fld(v("w"), "items"), v("grown")),
            ),
        )

    def length(t):
        return [e.ret(_to_bigint(e, e.fld(v(t), "length")))]

    def tzdb_at(k):
        """The name `i`'s entry `k` in a `tzdb`'s index (kit.tzdb_entry)."""
        return e.call_m(
            e.fld(v("db"), "index"), "at", kit.tzdb_entry(e, _to_number(e, v("i")), k, lambda n: _num(e, n))
        )

    def tzdb_view(field, k):
        return [e.ret(e.call_m(e.fld(v("db"), field), "subarray", e.tup(tzdb_at(k), tzdb_at(k + 1))))]

    def byte(t):
        return [e.ret(_to_bigint(e, e.call_m(v(t), "at", _to_number(e, v("i")))))]

    def sub(t):
        return [e.ret(e.call_m(v(t), "subarray", e.tup(_to_number(e, v("start")), _to_number(e, v("end")))))]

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
            mb.set(e.call_m(items, "at", e.fld(v("w"), "n")), _to_number(e, v("b"))),
            mb.set(n, mb.operator_add(e.fld(v("w"), "n"), _num(e, 1))),
            e.ret(_to_bigint(e, e.fld(v("w"), "n"))),
        ],
        "sink_len": lambda: [e.ret(_to_bigint(e, e.fld(v("w"), "n")))],
        # the bundled time zone database (`_tzdb_data`): `index` holds four per name
        "tzdb_len": lambda: [
            e.ret(_to_bigint(e, mb.operator_div(e.fld(e.fld(v("db"), "index"), "length"), _num(e, kit.TZDB_STRIDE))))
        ],
        "tzdb_name": lambda: tzdb_view("names", kit.TZDB_NAME),
        "tzdb_tzif": lambda: tzdb_view("data", kit.TZDB_TZIF),
        **kit.managed_bodies(e, lambda x: [e.ret(x)], lambda name: e.lower(e.v("s_" + name)), v),
        # the record of the kit's data (`_tzdb_data`), each dependency taken as its typed array (a record literal
        # converts values of its field types only)
        "tzdb_bundled": lambda: [
            e.ret(
                e.mb.as_(
                    e.rec(
                        *[
                            p(field, e.mb.as_(e.lower(e.v(values + "_dep")), e.lower(e.fld(_js(e, array), "type"))))
                            for field, values, array in TZDB_DATA
                        ]
                    ),
                    e.lower(e.v("t_tzdb")),
                )
            )
        ],
    }
    if _has_system():
        bodies.update(now_js.bodies(e, Body(e, f)))
    assert sorted(bodies) == sorted(g.name for g in spec.fns_for(KIT) if spec.is_kit_fn(g)), sorted(bodies)
    return bodies[f.name]()


def _has_system():
    """Whether the kit builds the now area (now.py: its kit functions are node's, now_js.py)."""
    return any(f.name == "system_clock" for f in spec.fns_for(KIT))


def _public_ty(tb, ty):
    """The type of the parameter type `ty` in an exported form: a js string for a `text`."""
    return _js(tb.e, "string") if ty == "text" else kit.ty_of(tb, ty)


def _public_body(e, body, f):
    """The exported form of `f` (`kit.public`): its `text` parameters encoded, a fresh sink for a printer, the printed
    text decoded."""
    args = []
    for name, ty in f.params:
        if ty == "text":
            args.append(e.call(e.lower(e.v("text_from_string")), e.v(name)))
        elif ty == "sink":
            args.append(e.v("sink"))
        else:
            args.append(e.v(name))
    call = e.call(body.fn(f.name), args[0] if len(args) == 1 else e.tup(*args))
    if spec.is_printer(f):
        fresh = e.let("sink", e.call(e.lower(e.v("sink_new")), e.tup()))
        text = e.call(e.lower(e.v("sink_text")), e.v("sink"))
        if not f.fallible:
            return e.seq(fresh, call, e.ret(text))

        printed = kit.printer_result(e, lambda: body.union(spec.PRINTER_RESULT), call, text)
        return e.seq(fresh, e.ret(printed))
    return e.seq(e.ret(call))


def module(e):
    tb = TopBody(e)
    x = [*kit.core_imports(e, KIT), e.let("js", e.import_local("js", "js-es2020.atz"))]
    _text_decls(e, x)
    _tzdb_decls(e, x)
    _text_deps(e, x)
    for s in spec.structs_for(REPR, KIT):
        x.append(e.let("s_" + s.name, e.call(_js(e, "record_declare"), e.rec(p("name", e.s("Jiff_" + s.name))))))
    for name, variants in kit.enums(KIT):
        _union(e, x, tb, name, variants)
    # an option is the js.tagged union of `some` and `none`
    for ty in spec.options_for(KIT):
        _union(e, x, tb, "o_" + ty, [("some", ty), ("none", None)])
    for s in spec.structs_for(REPR, KIT):
        fields = e.rec(*[p(n, kit.ty_of(tb, ty)) for n, ty in s.fields])
        x.append(e.call(_js(e, "record_impl"), e.rec(p("rec", e.v("s_" + s.name)), p("fields", fields))))
    for name, variants in kit.unions(KIT):
        _union(e, x, tb, name, variants)
    _text_to_string(e, x)
    if _has_system():
        now_js.decls(e, x, _object)
    for f in spec.fns_for(KIT):
        ret = e.v("ut_" + spec.result_name(f.ret)) if f.fallible else kit.ty_of(tb, f.ret)
        x.append(
            e.let(
                "fn_" + f.name,
                e.call(
                    _js(e, "func_declare"),
                    e.rec(
                        p("name", e.s("jiff_" + f.name)),
                        p("params", e.tup(*[e.s(n) for n, _ in f.params])),
                        p("ty", _fn_t(e, [kit.ty_of(tb, ty) for _, ty in f.params], ret)),
                    ),
                ),
            )
        )
    _tzdb_data(e, x)
    for f in spec.fns_for(KIT):
        if spec.is_kit_fn(f):
            code = e.seq(*_kit_body(e, f))
        else:
            code = e.seq(e.ret(kit.core_call(e, Body(e, f), f, REPR)))
        x.append(
            e.let(
                "fn_" + f.name,
                e.call(_js(e, "func_impl"), e.rec(p("dep", e.v("fn_" + f.name)), p("body", e.stage(code)))),
            )
        )
    public = [f for f in spec.fns_for(KIT) if kit.exported(f)]
    for f in public:
        if not kit.public(f):
            continue
        params = [(n, ty) for n, ty in f.params if ty != "sink"]
        ret = _js(e, "string") if spec.is_printer(f) else kit.ty_of(tb, f.ret)
        if f.fallible:
            ret = e.v("ut_" + (spec.PRINTER_RESULT if spec.is_printer(f) else spec.result_name(f.ret)))
        ty = _fn_t(e, [_public_ty(tb, t_) for _, t_ in params], ret)
        _dep(
            e, x, "fnp_" + f.name, "jiff_" + f.name + "_str", [n for n, _ in params], ty, _public_body(e, Body(e, f), f)
        )
    exports = [e.p(f.name, e.v(("fnp_" if kit.public(f) else "fn_") + f.name)) for f in public]
    exports += [p(n, e.v(n)) for n in ["text_from_string", "text_to_string"]]
    exports += [p("tzdb", e.v("t_tzdb"))]
    exports += [p(s.name, e.v("s_" + s.name)) for s in spec.structs_for(REPR, KIT)]
    exports += [p(n.name, e.v("u_n_" + n.name)) for n in spec.enums_for(KIT)]
    exports += [p(name, e.v("u_" + name)) for name, _ in kit.unions(KIT)]
    exports += [p("o_" + ty, e.v("u_o_" + ty)) for ty in spec.options_for(KIT)]
    x.append(e.ret(e.rec(*exports)))
    return x
