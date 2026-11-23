"""jiff-dynamic.atz: the jiff port on the dynamic target (the one `builtins.define` builds for), so datetimes are
computed on the host at compile time.

Exports, by the spec's names (spec.py):
- every function, taking its one parameter as itself and more as a tuple
  (`date_new((2024 as short, 2 as byte, 29 as byte))`); a fallible one returns its result union;
- every struct's type (`date`, ...), a declared record: a record literal cast to it constructs one;
- every enum (`weekday`, ...): `{type, <variant>...}`, a union of payload-less variants (a constructor takes `()`);
- `e`, the error union, and `r_<ty>`, the result unions: `{type, <variant>...}`, the type and a constructor per
  variant (`ok`, `err` for a result).

The abstract prims are `byte short int long` (i8 to i64), `double` (f64) and `bool`; an i128 is the struct
`i128_limbs` (two i64 limbs: the JVM has no 128-bit integer).

Text (spec.KIT_TYPES): a `text` (and `bytes`, binary data, taken as itself by the exported functions too) is a
`list(byte)` of UTF-8 bytes (`eval.str_utf8` yields a fixed array, which no
code can make, so its bytes are copied into a list) and a `sink` the object `jiff sink` over a `list(byte)` (`push`,
`len`, `text`). The exported form of a function taking or returning a `text` takes and returns strings instead;
that of a printer has no sink parameter and returns the string it printed. A `text` result, and a `text` inside a
struct, stays a `list(byte)`: `text_to_string` converts it, returning the result union `r_text` (the string, or the
error `text_invalid_utf8` when the bytes are not UTF-8). `text_from_string` and `text_to_string` are exported; the
kit's sink functions are not."""

from . import kit, spec, tzdb_module

FILE = "jiff-dynamic.atz"
# The kit of the functions building the bundled time zone database (`BUILD_ROOTS` and their callees) alone, which
# jiff-tzdb.atz builds with: the database is the full kit's (`tzdb_bundled`), so the full kit can't build it.
FILE_BUILD = "jiff-dynamic-build.atz"
BUILD_ROOTS = ["tzdb_bundle_compile"]

# the kit's name (spec.KITS)
KIT = "dynamic"

# The JVM has no 128-bit integer: i128 is two i64 limbs (spec.REPRS).
REPR = "limbs"
I128_LIMBS = "i128_limbs"

PRIMS = {"i8": "byte", "i16": "short", "i32": "int", "i64": "long", "f64": "double"}

# The declared record a `tzdb` is (`Body.prim`).
TZDB = "tzdb"


def text_t(e):
    return e.list_type(e.mb.types_byte())


class Body:
    """Op values in a function body (one stage below the module's top, where the definitions are bound)."""

    def __init__(self, e, params):
        self.e = e
        self.params = params

    def _lo(self, name):
        return self.e.lower(self.e.v(name))

    def prim(self, prim):
        if prim in ("text", "bytes", "text_buf", "bytes_buf"):
            # an owned buffer (spec.BUF_TYPES) is the text or bytes itself: memory is managed
            return text_t(self.e)
        if prim == "sink":
            return self.sink()
        if prim == "bool":
            return self.e.mb.types_bool()
        if prim == "i128":
            return self.struct(I128_LIMBS)
        if prim == "tzdb":
            # the bundled time zone database (tzdb.py): a fieldless record, the data being the module's (`_tzdb_data`)
            return self.struct(TZDB)
        return self.e.mb.builtin("types", PRIMS[prim])

    def struct(self, name):
        return self.e.lower(self.e.fld(self.e.v("rb_" + name), "type"))

    def ref_type(self, ty):
        """A borrow is the value (spec.ref_: memory is managed)."""
        return kit.ty_of(self, ty)

    def shared_type(self, name):
        """A counted struct is the struct (spec.shared_: memory is managed)."""
        return self.struct(name)

    def sink(self):
        return self.e.lower(self.e.fld(self.e.v("ob_sink"), "type"))

    def union(self, name):
        return self._lo("u_" + name)

    def enum_type(self, name):
        return self.e.lower(self.e.fld(self.e.v("ub_n_" + name), "type"))

    def option(self, ty):
        """`types.option` of `ty`, made where it's used (an option type doesn't leave the block making it)."""
        return self.e.call(self.e.mb.types_option(), kit.ty_of(self, ty))

    def option_type(self, ty):
        return self.option(ty)

    def list_type(self, ty):
        """`types.list` of `ty` (spec.list_)."""
        return self.e.list_type(kit.ty_of(self, ty))

    def fn(self, name):
        return self._lo("fn_" + name)

    def param(self, name):
        return self.params[name]()

    def text_const(self, value):
        """The text of the string `value` (`text_from_string`, a function of the set)."""
        return self.e.call(self._lo("fn_text_from_string"), self.e.s(value))

    def core(self, area):
        return self._lo("jiff_" + area)


class TopBody(Body):
    """Types at the module's top."""

    def __init__(self, e):
        super().__init__(e, {})

    def struct(self, name):
        return self.e.fld(self.e.v("rb_" + name), "type")

    def sink(self):
        return self.e.fld(self.e.v("ob_sink"), "type")

    def enum_type(self, name):
        return self.e.fld(self.e.v("ub_n_" + name), "type")

    def option_type(self, ty):
        return self.e.call(self.e.mb.types_option(), kit.ty_of(self, ty))


def _payload(e, top, payload):
    if payload is None:
        return e.tup()
    if payload == "e":
        return e.fld(e.v("ub_e"), "type")
    if payload == kit.STRING:
        return e_string(e)
    return kit.ty_of(top, payload)


def _union(e, x, top, name, variants):
    """The union `name` of the definition set: `ub_<name>` its builder, `u_<name>` its op value."""
    x.append(e.let("ub_" + name, e.call_m0(e.v("d"), "union")))
    for variant, payload in variants:
        x.append(
            e.let(
                "uv_" + name + "_" + variant,
                e.call_m(
                    e.v("ub_" + name),
                    "variant",
                    e.rec(e.p("tag", e.s(variant)), e.p("type_ref", _payload(e, top, payload))),
                ),
            )
        )
    x.append(
        e.let(
            "u_" + name,
            e.rec(
                e.p("type", e.fld(e.v("ub_" + name), "type")),
                *[e.p(variant, e.v("uv_" + name + "_" + variant)) for variant, _ in variants],
            ),
        )
    )


def _sink(e, x):
    """The sink object `ob_sink`: `push(b)` appends the byte `b` (an int), `len()` its length (a long), `text()` its
    bytes as a string (a printer writes UTF-8 only: its texts are UTF-8, so other bytes are a bug, a panic)."""
    mb = e.mb
    items = lambda: e.fld(e.v("inner"), "items")  # noqa: E731
    x.append(e.let("ob_sink", e.def_object(e.v("d"), "jiff sink")))
    x.append(e.object_impl(e.v("ob_sink"), e.rec(e.p("items", text_t(e)))))

    def method(name, arg, ret, body):
        ret_t = e.option_type_some(ret) if ret is not None else e.option_type_none()
        x.append(e.method_impl(e.v("ob_sink"), name, arg, ret_t, e.mb.opt_none_type(), e.stage(body)))

    method("push", mb.types_int(), None, e.push(items(), e.call_m(e.v("arg"), "wrap", mb.types_byte())))
    method("len", e.tup(), mb.types_long(), e.seq(e.ret(e.call_m(e.fld(items(), "len"), "wrap", mb.types_long()))))
    printed = e.p("none", e.mb.panic(e.s("jiff: a printer wrote bytes that are not UTF-8")))
    method("text", e.tup(), mb.types_string(), e.seq(e.ret(_utf8_string(e, items(), e.p("some", e.v("__s")), printed))))


def _utf8_string(e, bytes_, some, none):
    """A match of the string of the bytes `bytes_` (a `list(byte)`): the arm `some` over `__s` when they are UTF-8,
    else `none`."""
    return e.match_of(e.call(e.eval_builtin("str_from_utf8"), bytes_), "__s", None, some, none)


def bytes_loop(e, label, index, end, *stmts):
    """`for <index> in <index>..end`: the local `index` (bound already) counting up to `end` (an expression without
    effects, made fresh each use by the thunk `end`), `stmts` run for each."""
    mb = e.mb
    return mb.labeled(
        label,
        mb.loop(
            e.seq(
                e.if_only(mb.operator_ge(e.v(index), end()), mb.return_label(label)),
                *stmts,
                mb.set(e.v(index), mb.operator_add(e.v(index), e.mb.as_(e.n(1), e.mb.types_long()))),
            )
        ),
    )


def _kit_body(e, body, f):
    """The body of the kit function `f` (text.py): a text is a `list(byte)`, a sink a `jiff sink`."""
    mb = e.mb
    a = body.param

    def int_(x):
        return e.call_m(x, "wrap", mb.types_int())

    def long_(x):
        return e.call_m(x, "wrap", mb.types_long())

    def sub(t):
        return e.seq(
            e.let("out", e.list_new(mb.types_byte())),
            e.let("i", a("start")),
            bytes_loop(e, "sub", "i", lambda: a("end"), e.push(e.v("out"), e.call_m(a(t), "get", int_(e.v("i"))))),
            e.ret(e.v("out")),
        )

    def byte(t):
        return mb.operator_and(int_(e.call_m(a(t), "get", int_(a("i")))), e.int_of(255))

    def tzdb_view(values, at):
        """A copy of the `i`th name's bytes from its index entry `at` to `at + 1` (kit.tzdb_entry) of the module's
        list `values` (tzdb_module.flat_lets)."""

        def bound(k):
            index = kit.tzdb_entry(e, int_(a("i")), at + k, e.int_of)
            return long_(e.call_m(body._lo("tzdb_index"), "get", index))

        byte_at = e.call_m(body._lo(values), "get", int_(e.v("tz_j")))
        return e.seq(
            e.let("tz_out", e.list_new(mb.types_byte())),
            e.let("tz_j", bound(0)),
            e.let("tz_end", bound(1)),
            bytes_loop(
                e,
                "view",
                "tz_j",
                lambda: e.v("tz_end"),
                e.push(e.v("tz_out"), e.call_m(byte_at, "wrap", mb.types_byte())),
            ),
            e.ret(e.v("tz_out")),
        )

    bodies = {
        "text_len": lambda: long_(e.fld(a("t"), "len")),
        "text_byte": lambda: byte("t"),
        "text_sub": lambda: sub("t"),
        "bytes_len": lambda: long_(e.fld(a("b"), "len")),
        "bytes_byte": lambda: byte("b"),
        "bytes_text": lambda: sub("b"),
        "bytes_sub": lambda: sub("b"),
        "sink_push": lambda: e.seq(e.call_m(a("w"), "push", a("b")), e.ret(e.call_m0(a("w"), "len"))),
        "sink_len": lambda: e.call_m0(a("w"), "len"),
        # dynamic-only (zic_compiler.py): a `list(i8)` is a `text` and a `bytes` here
        "zicc_list_text": lambda: a("l"),
        "zicc_list_bytes": lambda: a("l"),
        # the bundled time zone database (tzdb.py): the module's constant lists (`_tzdb_data`), read in place
        "tzdb_len": lambda: mb.operator_div(
            long_(e.fld(body._lo("tzdb_index"), "len")), long_(e.int_of(kit.TZDB_STRIDE))
        ),
        "tzdb_name": lambda: tzdb_view("tzdb_name_bytes", kit.TZDB_NAME),
        "tzdb_tzif": lambda: tzdb_view("tzdb_data_bytes", kit.TZDB_TZIF),
        "tzdb_bundled": lambda: e.mb.as_(e.rec(), body.prim("tzdb")),
        **kit.managed_bodies(e, lambda x: x, body.struct, a),
    }
    assert sorted(bodies) == sorted(g.name for g in spec.fns_for(KIT) if spec.is_kit_fn(g)), sorted(bodies)
    return bodies[f.name]()


def _conversions(e, x):
    """`text_from_string` (a string's UTF-8 bytes as a text) and `text_to_string` (a text's string in the result
    union spec.PRINTER_RESULT, `text_invalid_utf8` when it is not UTF-8), functions of the set."""
    mb = e.mb
    from_ = e.seq(
        e.let("out", e.list_new(mb.types_byte())),
        e.foreach(e.call(mb.eval_str_utf8(), e.v("arg")), "b", e.push(e.v("out"), e.v("b"))),
        e.ret(e.v("out")),
    )
    r = lambda: e.lower(e.v("u_" + spec.PRINTER_RESULT))  # noqa: E731
    errs = lambda: e.lower(e.v("u_e"))  # noqa: E731
    ok = e.mb.as_(e.call(e.fld(r(), "ok"), e.v("__s")), e.fld(r(), "type"))
    invalid = e.mb.as_(e.call(e.fld(errs(), "text_invalid_utf8"), e.tup()), e.fld(errs(), "type"))
    to_ = _utf8_string(
        e, e.v("arg"), e.p("some", ok), e.p("none", e.mb.as_(e.call(e.fld(r(), "err"), invalid), e.fld(r(), "type")))
    )
    for name, arg, ret, code in [
        ("text_from_string", mb.types_string(), text_t(e), from_),
        ("text_to_string", text_t(e), e.fld(e.v("ub_" + spec.PRINTER_RESULT), "type"), to_),
    ]:
        x.append(e.let("fb_" + name, e.def_func(e.v("d"), "jiff." + name)))
        x.append(e.let("fn_" + name, e.fld(e.v("fb_" + name), "func")))
        x.append(e.func_impl(e.v("fb_" + name), arg, e.mb.opt_some_type(ret), e.mb.opt_none_type(), e.stage(code)))


def _public_ty(top, ty):
    """The type of `ty` in an exported form: a string for a `text`."""
    return e_string(top.e) if ty == "text" else kit.ty_of(top, ty)


def e_string(e):
    return e.mb.types_string()


def _public_code(e, f, params):
    """The exported form of `f` (`kit.public`) over its parameters `params` ({name: expression}): its `text` parameters
    as texts, a fresh sink for a printer, the printed text as a string."""
    lo = lambda name: e.lower(e.v(name))  # noqa: E731
    args = []
    for name, ty in f.params:
        if ty == "text":
            args.append(e.call(lo("fn_text_from_string"), params[name]()))
        elif ty == "sink":
            args.append(e.v("sink"))
        else:
            args.append(params[name]())
    call = e.call(lo("fn_" + f.name), args[0] if len(args) == 1 else e.tup(*args))
    if spec.is_printer(f):
        fresh = e.call(e.lower(e.fld(e.v("ob_sink"), "new")), e.rec(e.p("items", e.list_new(e.mb.types_byte()))))
        if not f.fallible:
            return e.seq(e.let("sink", fresh), call, e.ret(e.call_m0(e.v("sink"), "text")))

        printed = kit.printer_result(e, lambda: lo("u_" + spec.PRINTER_RESULT), call, e.call_m0(e.v("sink"), "text"))
        return e.seq(e.let("sink", fresh), e.ret(printed))
    return call


def _arg(e, top, params, ty_of):
    """The argument type of a function over `params` ((name, ty)) and a thunk making each parameter's expression,
    by name."""
    types = [ty_of(top, ty) for _, ty in params]
    if len(params) == 1:
        return types[0], {params[0][0]: lambda: e.v("arg")}
    return e.tup(*types), {name: (lambda i=i: e.mb.field(e.v("arg"), e.n(i))) for i, (name, _) in enumerate(params)}


def _fns_build():
    """FILE_BUILD's functions: BUILD_ROOTS and their callees."""
    by_name = {f.name: f for f in spec.fns_for(KIT)}
    names, todo = [], list(BUILD_ROOTS)
    while todo:
        name = todo.pop()
        if name not in names:
            names.append(name)
            todo += by_name[name].calls
    return [f for f in spec.fns_for(KIT) if f.name in names]


def _tzdb_data(e, x):
    """The bundled database's data: jiff-tzdb.atz's flat lists (tzdb_module.lists) bound as the module's `list(int)`s
    `tzdb_name_bytes`, `tzdb_data_bytes` and `tzdb_index`, which the kit functions read as constants: a constant
    list of primitives read (`len`, `get`) is never copied, where a converted one is copied each evaluation."""
    x += tzdb_module.lists(e)


def module(e, which):
    """The kit: `which` is "full" (FILE) or "build" (FILE_BUILD)."""
    fns = {"full": spec.fns_for(KIT), "build": _fns_build()}[which]
    x = [*kit.core_imports(e, KIT), e.let("d", e.define()), e.option_type_let()]
    if any(f.name == "tzdb_bundled" for f in fns):
        _tzdb_data(e, x)
    top = TopBody(e)
    # Every struct is declared before any is given its fields, so a struct may hold any other.
    for s in spec.structs_for(REPR, KIT):
        x.append(e.let("rb_" + s.name, e.call_m(e.v("d"), "record", e.s(s.name))))
    x.append(e.let("rb_" + TZDB, e.call_m(e.v("d"), "record", e.s(TZDB))))
    x.append(e.call_m(e.v("rb_" + TZDB), "impl", e.rec()))
    for name, variants in kit.enums(KIT):
        _union(e, x, top, name, variants)
    for s in spec.structs_for(REPR, KIT):
        x.append(e.call_m(e.v("rb_" + s.name), "impl", e.rec(*[e.p(n, kit.ty_of(top, ty)) for n, ty in s.fields])))
    for name, variants in kit.unions(KIT):
        _union(e, x, top, name, variants)
    _sink(e, x)
    _conversions(e, x)
    public = [f for f in fns if kit.exported(f)]
    for f in fns:
        x.append(e.let("fb_" + f.name, e.def_func(e.v("d"), "jiff." + f.name)))
        x.append(e.let("fn_" + f.name, e.fld(e.v("fb_" + f.name), "func")))
    for f in public:
        if kit.public(f):
            x.append(e.let("fbp_" + f.name, e.def_func(e.v("d"), "jiff.public." + f.name)))
            x.append(e.let("fnp_" + f.name, e.fld(e.v("fbp_" + f.name), "func")))

    def ret_of(f, ty, public=False):
        if f.fallible:
            name = spec.PRINTER_RESULT if public and spec.is_printer(f) else spec.result_name(f.ret)
            return e.fld(e.v("ub_" + name), "type")
        return ty

    for f in fns:
        arg, params = _arg(e, top, f.params, kit.ty_of)
        ret = ret_of(f, kit.ty_of(top, f.ret))
        if spec.is_kit_fn(f):
            code = _kit_body(e, Body(e, params), f)
        else:
            code = kit.core_call(e, Body(e, params), f, REPR)
        x.append(e.func_impl(e.v("fb_" + f.name), arg, e.mb.opt_some_type(ret), e.mb.opt_none_type(), e.stage(code)))
    for f in public:
        if not kit.public(f):
            continue
        arg, params = _arg(e, top, [(n, ty) for n, ty in f.params if ty != "sink"], _public_ty)
        ret = ret_of(f, e_string(e) if spec.is_printer(f) else kit.ty_of(top, f.ret), public=True)
        code = _public_code(e, f, params)
        x.append(e.func_impl(e.v("fbp_" + f.name), arg, e.mb.opt_some_type(ret), e.mb.opt_none_type(), e.stage(code)))
    x.append(e.finish(e.v("d")))
    exports = [e.p(f.name, e.v(("fnp_" if kit.public(f) else "fn_") + f.name)) for f in public]
    exports += [e.p(n, e.v("fn_" + n)) for n in ["text_from_string", "text_to_string"]]
    exports += [e.p(s.name, e.fld(e.v("rb_" + s.name), "type")) for s in spec.structs_for(REPR, KIT)]
    exports += [e.p(n.name, e.v("u_n_" + n.name)) for n in spec.enums_for(KIT)]
    exports += [e.p(name, e.v("u_" + name)) for name, _ in kit.unions(KIT)]
    x.append(e.ret(e.rec(*exports)))
    return x
