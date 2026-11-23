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


def text_t(builder):
    return builder.list_type(builder.module_builder.types_byte())


class Body:
    """Op values in a function body (one stage below the module's top, where the definitions are bound)."""

    def __init__(self, builder, params):
        self.builder = builder
        self.params = params

    def _lo(self, name):
        return self.builder.lower(self.builder.use(name))

    def prim(self, prim):
        if prim in ("text", "bytes", "text_buf", "bytes_buf"):
            # an owned buffer (spec.BUF_TYPES) is the text or bytes itself: memory is managed
            return text_t(self.builder)
        if prim == "sink":
            return self.sink()
        if prim == "bool":
            return self.builder.module_builder.types_bool()
        if prim == "i128":
            return self.struct(I128_LIMBS)
        if prim == "tzdb":
            # the bundled time zone database (tzdb.py): a fieldless record, the data being the module's (`_tzdb_data`)
            return self.struct(TZDB)
        return self.builder.module_builder.builtin("types", PRIMS[prim])

    def struct(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("rb_" + name), "type"))

    def ref_type(self, ty):
        """A borrow is the value (spec.ref_: memory is managed)."""
        return kit.ty_of(self, ty)

    def shared_type(self, name):
        """A counted struct is the struct (spec.shared_: memory is managed)."""
        return self.struct(name)

    def sink(self):
        return self.builder.lower(self.builder.field(self.builder.use("ob_sink"), "type"))

    def union(self, name):
        return self._lo("u_" + name)

    def enum_type(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("ub_n_" + name), "type"))

    def option(self, ty):
        """`types.option` of `ty`, made where it's used (an option type doesn't leave the block making it)."""
        return self.builder.call(self.builder.module_builder.types_option(), kit.ty_of(self, ty))

    def option_type(self, ty):
        return self.option(ty)

    def list_type(self, ty):
        """`types.list` of `ty` (spec.list_)."""
        return self.builder.list_type(kit.ty_of(self, ty))

    def fn(self, name):
        return self._lo("fn_" + name)

    def param(self, name):
        return self.params[name]()

    def text_const(self, value):
        """The text of the string `value` (`text_from_string`, a function of the set)."""
        return self.builder.call(self._lo("fn_text_from_string"), self.builder.string(value))

    def core(self, area):
        return self._lo("jiff_" + area)


class TopBody(Body):
    """Types at the module's top."""

    def __init__(self, builder):
        super().__init__(builder, {})

    def struct(self, name):
        return self.builder.field(self.builder.use("rb_" + name), "type")

    def sink(self):
        return self.builder.field(self.builder.use("ob_sink"), "type")

    def enum_type(self, name):
        return self.builder.field(self.builder.use("ub_n_" + name), "type")

    def option_type(self, ty):
        return self.builder.call(self.builder.module_builder.types_option(), kit.ty_of(self, ty))


def _payload(builder, top, payload):
    if payload is None:
        return builder.tuple()
    if payload == "e":
        return builder.field(builder.use("ub_e"), "type")
    if payload == kit.STRING:
        return e_string(builder)
    return kit.ty_of(top, payload)


def _union(builder, x, top, name, variants):
    """The union `name` of the definition set: `ub_<name>` its builder, `u_<name>` its op value."""
    x.append(builder.let("ub_" + name, builder.call_method_no_argument(builder.use("d"), "union")))
    for variant, payload in variants:
        x.append(
            builder.let(
                "uv_" + name + "_" + variant,
                builder.call_method(
                    builder.use("ub_" + name),
                    "variant",
                    builder.record(
                        builder.entry("tag", builder.string(variant)),
                        builder.entry("type_ref", _payload(builder, top, payload)),
                    ),
                ),
            )
        )
    x.append(
        builder.let(
            "u_" + name,
            builder.record(
                builder.entry("type", builder.field(builder.use("ub_" + name), "type")),
                *[builder.entry(variant, builder.use("uv_" + name + "_" + variant)) for variant, _ in variants],
            ),
        )
    )


def _sink(builder, x):
    """The sink object `ob_sink`: `push(b)` appends the byte `b` (an int), `len()` its length (a long), `text()` its
    bytes as a string (a printer writes UTF-8 only: its texts are UTF-8, so other bytes are a bug, a panic)."""
    mb = builder.module_builder
    items = lambda: builder.field(builder.use("inner"), "items")  # noqa: E731
    x.append(builder.let("ob_sink", builder.define_object(builder.use("d"), "jiff sink")))
    x.append(
        builder.object_implementation(builder.use("ob_sink"), builder.record(builder.entry("items", text_t(builder))))
    )

    def method(name, arg, ret, body):
        ret_t = builder.option_type_some(ret) if ret is not None else builder.option_type_none()
        x.append(
            builder.method_implementation(
                builder.use("ob_sink"), name, arg, ret_t, builder.module_builder.option_none_type(), builder.stage(body)
            )
        )

    method(
        "push",
        mb.types_int(),
        None,
        builder.push(items(), builder.call_method(builder.use("arg"), "wrap", mb.types_byte())),
    )
    method(
        "len",
        builder.tuple(),
        mb.types_long(),
        builder.sequence(builder.return_(builder.call_method(builder.field(items(), "len"), "wrap", mb.types_long()))),
    )
    printed = builder.entry(
        "none", builder.module_builder.panic(builder.string("jiff: a printer wrote bytes that are not UTF-8"))
    )
    method(
        "text",
        builder.tuple(),
        mb.types_string(),
        builder.sequence(
            builder.return_(_utf8_string(builder, items(), builder.entry("some", builder.use("__s")), printed))
        ),
    )


def _utf8_string(builder, bytes_, some, none):
    """A match of the string of the bytes `bytes_` (a `list(byte)`): the arm `some` over `__s` when they are UTF-8,
    else `none`."""
    return builder.match_of(builder.call(builder.eval_builtin("str_from_utf8"), bytes_), "__s", None, some, none)


def bytes_loop(builder, label, index, end, *stmts):
    """`for <index> in <index>..end`: the local `index` (bound already) counting up to `end` (an expression without
    effects, made fresh each use by the thunk `end`), `stmts` run for each."""
    mb = builder.module_builder
    return mb.labeled(
        label,
        mb.loop(
            builder.sequence(
                builder.if_only(mb.operator_ge(builder.use(index), end()), mb.return_label(label)),
                *stmts,
                mb.set(
                    builder.use(index),
                    mb.operator_add(
                        builder.use(index),
                        builder.module_builder.as_(builder.number(1), builder.module_builder.types_long()),
                    ),
                ),
            )
        ),
    )


def _kit_body(builder, body, f):
    """The body of the kit function `f` (text.py): a text is a `list(byte)`, a sink a `jiff sink`."""
    mb = builder.module_builder
    a = body.param

    def int_(x):
        return builder.call_method(x, "wrap", mb.types_int())

    def long_(x):
        return builder.call_method(x, "wrap", mb.types_long())

    def sub(t):
        return builder.sequence(
            builder.let("out", builder.list_new(mb.types_byte())),
            builder.let("i", a("start")),
            bytes_loop(
                builder,
                "sub",
                "i",
                lambda: a("end"),
                builder.push(builder.use("out"), builder.call_method(a(t), "get", int_(builder.use("i")))),
            ),
            builder.return_(builder.use("out")),
        )

    def byte(t):
        return mb.operator_and(int_(builder.call_method(a(t), "get", int_(a("i")))), builder.int_of(255))

    def tzdb_view(values, at):
        """A copy of the `i`th name's bytes from its index entry `at` to `at + 1` (kit.tzdb_entry) of the module's
        list `values` (tzdb_module.flat_lets)."""

        def bound(k):
            index = kit.tzdb_entry(builder, int_(a("i")), at + k, builder.int_of)
            return long_(builder.call_method(body._lo("tzdb_index"), "get", index))

        byte_at = builder.call_method(body._lo(values), "get", int_(builder.use("tz_j")))
        return builder.sequence(
            builder.let("tz_out", builder.list_new(mb.types_byte())),
            builder.let("tz_j", bound(0)),
            builder.let("tz_end", bound(1)),
            bytes_loop(
                builder,
                "view",
                "tz_j",
                lambda: builder.use("tz_end"),
                builder.push(builder.use("tz_out"), builder.call_method(byte_at, "wrap", mb.types_byte())),
            ),
            builder.return_(builder.use("tz_out")),
        )

    bodies = {
        "text_len": lambda: long_(builder.field(a("t"), "len")),
        "text_byte": lambda: byte("t"),
        "text_sub": lambda: sub("t"),
        "bytes_len": lambda: long_(builder.field(a("b"), "len")),
        "bytes_byte": lambda: byte("b"),
        "bytes_text": lambda: sub("b"),
        "bytes_sub": lambda: sub("b"),
        "sink_push": lambda: builder.sequence(
            builder.call_method(a("w"), "push", a("b")), builder.return_(builder.call_method_no_argument(a("w"), "len"))
        ),
        "sink_len": lambda: builder.call_method_no_argument(a("w"), "len"),
        # dynamic-only (zic_compiler.py): a `list(i8)` is a `text` and a `bytes` here
        "zicc_list_text": lambda: a("l"),
        "zicc_list_bytes": lambda: a("l"),
        # the bundled time zone database (tzdb.py): the module's constant lists (`_tzdb_data`), read in place
        "tzdb_len": lambda: mb.operator_div(
            long_(builder.field(body._lo("tzdb_index"), "len")), long_(builder.int_of(kit.TZDB_STRIDE))
        ),
        "tzdb_name": lambda: tzdb_view("tzdb_name_bytes", kit.TZDB_NAME),
        "tzdb_tzif": lambda: tzdb_view("tzdb_data_bytes", kit.TZDB_TZIF),
        "tzdb_bundled": lambda: builder.module_builder.as_(builder.record(), body.prim("tzdb")),
        **kit.managed_bodies(builder, lambda x: x, body.struct, a),
    }
    assert sorted(bodies) == sorted(g.name for g in spec.fns_for(KIT) if spec.is_kit_fn(g)), sorted(bodies)
    return bodies[f.name]()


def _conversions(builder, x):
    """`text_from_string` (a string's UTF-8 bytes as a text) and `text_to_string` (a text's string in the result
    union spec.PRINTER_RESULT, `text_invalid_utf8` when it is not UTF-8), functions of the set."""
    mb = builder.module_builder
    from_ = builder.sequence(
        builder.let("out", builder.list_new(mb.types_byte())),
        builder.foreach(
            builder.call(mb.eval_str_utf8(), builder.use("arg")),
            "b",
            builder.push(builder.use("out"), builder.use("b")),
        ),
        builder.return_(builder.use("out")),
    )
    r = lambda: builder.lower(builder.use("u_" + spec.PRINTER_RESULT))  # noqa: E731
    errs = lambda: builder.lower(builder.use("u_e"))  # noqa: E731
    ok = builder.module_builder.as_(
        builder.call(builder.field(r(), "ok"), builder.use("__s")), builder.field(r(), "type")
    )
    invalid = builder.module_builder.as_(
        builder.call(builder.field(errs(), "text_invalid_utf8"), builder.tuple()), builder.field(errs(), "type")
    )
    to_ = _utf8_string(
        builder,
        builder.use("arg"),
        builder.entry("some", ok),
        builder.entry(
            "none",
            builder.module_builder.as_(builder.call(builder.field(r(), "err"), invalid), builder.field(r(), "type")),
        ),
    )
    for name, arg, ret, code in [
        ("text_from_string", mb.types_string(), text_t(builder), from_),
        ("text_to_string", text_t(builder), builder.field(builder.use("ub_" + spec.PRINTER_RESULT), "type"), to_),
    ]:
        x.append(builder.let("fb_" + name, builder.define_function(builder.use("d"), "jiff." + name)))
        x.append(builder.let("fn_" + name, builder.field(builder.use("fb_" + name), "func")))
        x.append(
            builder.function_implementation(
                builder.use("fb_" + name),
                arg,
                builder.module_builder.option_some_type(ret),
                builder.module_builder.option_none_type(),
                builder.stage(code),
            )
        )


def _public_ty(top, ty):
    """The type of `ty` in an exported form: a string for a `text`."""
    return e_string(top.builder) if ty == "text" else kit.ty_of(top, ty)


def e_string(builder):
    return builder.module_builder.types_string()


def _public_code(builder, f, params):
    """The exported form of `f` (`kit.public`) over its parameters `params` ({name: expression}): its `text` parameters
    as texts, a fresh sink for a printer, the printed text as a string."""
    lo = lambda name: builder.lower(builder.use(name))  # noqa: E731
    args = []
    for name, ty in f.params:
        if ty == "text":
            args.append(builder.call(lo("fn_text_from_string"), params[name]()))
        elif ty == "sink":
            args.append(builder.use("sink"))
        else:
            args.append(params[name]())
    call = builder.call(lo("fn_" + f.name), args[0] if len(args) == 1 else builder.tuple(*args))
    if spec.is_printer(f):
        fresh = builder.call(
            builder.lower(builder.field(builder.use("ob_sink"), "new")),
            builder.record(builder.entry("items", builder.list_new(builder.module_builder.types_byte()))),
        )
        if not f.fallible:
            return builder.sequence(
                builder.let("sink", fresh),
                call,
                builder.return_(builder.call_method_no_argument(builder.use("sink"), "text")),
            )

        printed = kit.printer_result(
            builder,
            lambda: lo("u_" + spec.PRINTER_RESULT),
            call,
            builder.call_method_no_argument(builder.use("sink"), "text"),
        )
        return builder.sequence(builder.let("sink", fresh), builder.return_(printed))
    return call


def _arg(builder, top, params, ty_of):
    """The argument type of a function over `params` ((name, ty)) and a thunk making each parameter's expression,
    by name."""
    types = [ty_of(top, ty) for _, ty in params]
    if len(params) == 1:
        return types[0], {params[0][0]: lambda: builder.use("arg")}
    return builder.tuple(*types), {
        name: (lambda i=i: builder.module_builder.field(builder.use("arg"), builder.number(i)))
        for i, (name, _) in enumerate(params)
    }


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


def _tzdb_data(builder, x):
    """The bundled database's data: jiff-tzdb.atz's flat lists (tzdb_module.lists) bound as the module's `list(int)`s
    `tzdb_name_bytes`, `tzdb_data_bytes` and `tzdb_index`, which the kit functions read as constants: a constant
    list of primitives read (`len`, `get`) is never copied, where a converted one is copied each evaluation."""
    x += tzdb_module.lists(builder)


def module(builder, which):
    """The kit: `which` is "full" (FILE) or "build" (FILE_BUILD)."""
    fns = {"full": spec.fns_for(KIT), "build": _fns_build()}[which]
    x = [*kit.core_imports(builder, KIT), builder.let("d", builder.define()), builder.option_type_let()]
    if any(f.name == "tzdb_bundled" for f in fns):
        _tzdb_data(builder, x)
    top = TopBody(builder)
    # Every struct is declared before any is given its fields, so a struct may hold any other.
    for s in spec.structs_for(REPR, KIT):
        x.append(builder.let("rb_" + s.name, builder.call_method(builder.use("d"), "record", builder.string(s.name))))
    x.append(builder.let("rb_" + TZDB, builder.call_method(builder.use("d"), "record", builder.string(TZDB))))
    x.append(builder.call_method(builder.use("rb_" + TZDB), "impl", builder.record()))
    for name, variants in kit.enums(KIT):
        _union(builder, x, top, name, variants)
    for s in spec.structs_for(REPR, KIT):
        x.append(
            builder.call_method(
                builder.use("rb_" + s.name),
                "impl",
                builder.record(*[builder.entry(n, kit.ty_of(top, ty)) for n, ty in s.fields]),
            )
        )
    for name, variants in kit.unions(KIT):
        _union(builder, x, top, name, variants)
    _sink(builder, x)
    _conversions(builder, x)
    public = [f for f in fns if kit.exported(f)]
    for f in fns:
        x.append(builder.let("fb_" + f.name, builder.define_function(builder.use("d"), "jiff." + f.name)))
        x.append(builder.let("fn_" + f.name, builder.field(builder.use("fb_" + f.name), "func")))
    for f in public:
        if kit.public(f):
            x.append(builder.let("fbp_" + f.name, builder.define_function(builder.use("d"), "jiff.public." + f.name)))
            x.append(builder.let("fnp_" + f.name, builder.field(builder.use("fbp_" + f.name), "func")))

    def ret_of(f, ty, public=False):
        if f.fallible:
            name = spec.PRINTER_RESULT if public and spec.is_printer(f) else spec.result_name(f.ret)
            return builder.field(builder.use("ub_" + name), "type")
        return ty

    for f in fns:
        arg, params = _arg(builder, top, f.params, kit.ty_of)
        ret = ret_of(f, kit.ty_of(top, f.ret))
        if spec.is_kit_fn(f):
            code = _kit_body(builder, Body(builder, params), f)
        else:
            code = kit.core_call(builder, Body(builder, params), f, REPR)
        x.append(
            builder.function_implementation(
                builder.use("fb_" + f.name),
                arg,
                builder.module_builder.option_some_type(ret),
                builder.module_builder.option_none_type(),
                builder.stage(code),
            )
        )
    for f in public:
        if not kit.public(f):
            continue
        arg, params = _arg(builder, top, [(n, ty) for n, ty in f.params if ty != "sink"], _public_ty)
        ret = ret_of(f, e_string(builder) if spec.is_printer(f) else kit.ty_of(top, f.ret), public=True)
        code = _public_code(builder, f, params)
        x.append(
            builder.function_implementation(
                builder.use("fbp_" + f.name),
                arg,
                builder.module_builder.option_some_type(ret),
                builder.module_builder.option_none_type(),
                builder.stage(code),
            )
        )
    x.append(builder.finish(builder.use("d")))
    exports = [builder.entry(f.name, builder.use(("fnp_" if kit.public(f) else "fn_") + f.name)) for f in public]
    exports += [builder.entry(n, builder.use("fn_" + n)) for n in ["text_from_string", "text_to_string"]]
    exports += [
        builder.entry(s.name, builder.field(builder.use("rb_" + s.name), "type")) for s in spec.structs_for(REPR, KIT)
    ]
    exports += [builder.entry(n.name, builder.use("u_n_" + n.name)) for n in spec.enums_for(KIT)]
    exports += [builder.entry(name, builder.use("u_" + name)) for name, _ in kit.unions(KIT)]
    x.append(builder.return_(builder.record(*exports)))
    return x
