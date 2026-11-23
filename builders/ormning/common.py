"""Builder layer shared by the good-ormning modules (good-ormning-<dialect>.atz): a small definition-set framework over
`EcoMb` and the helpers every dialect needs (byte-wise string order, quoting, hex, token lists, sorted keyed lists,
error collection).

A `Lib` collects the declarations of one definition set and emits them in an order the compiler accepts: every type
is declared (records, unions, objects, interfaces) and every function declared before any body is defined, so bodies
may refer to anything; record fields, union variants, object fields and interface methods follow, then the bodies.

Names: a record `x` is bound as `R_x`, a union `U_x` (its variants `V_x_<tag>`), an object `O_x`, an interface `I_x`,
a function `F_x` (its value `F_x.func`). Type specs (`T`) are strings naming a primitive (`str`, `int`, `long`, `bool`,
`double`, `float`, `short`, `uint`, `ubyte`, `byte`, `unique`), `()` for the empty tuple, a declared name, or tuples
`("list", s)`, `("opt", s)`, `("map", k, v)`, `("tup", s...)`.

Bodies are labeled `m`: a value leaves a body only by `L.ret(x)` (a bare `return` leaves the innermost sequence).
"""

from ..eco_mb import entry
from . import textfmt

PRIMS = {
    "str": lambda mb: mb.types_string(),
    "int": lambda mb: mb.types_int(),
    "long": lambda mb: mb.types_long(),
    "bool": lambda mb: mb.types_bool(),
    "double": lambda mb: mb.builtin("types", "double"),
    "float": lambda mb: mb.builtin("types", "float"),
    "short": lambda mb: mb.builtin("types", "short"),
    "uint": lambda mb: mb.builtin("types", "uint"),
    "ubyte": lambda mb: mb.builtin("types", "ubyte"),
    "byte": lambda mb: mb.types_byte(),
    "unique": lambda mb: mb.types_unique(),
    "int_box": lambda mb: mb.builtin("types", "int_box"),
    "bool_box": lambda mb: mb.builtin("types", "bool_box"),
}


class Lib:
    def __init__(self, builder, prefix):
        self.builder = builder
        self.module_builder = builder.module_builder
        self.prefix = prefix
        self.kinds = {}
        self.funcs = {}
        self.decl_types = []
        self.decl_funcs = []
        self.shapes = []
        self.bodies = []
        self.label_n = 0

    # ---- declarations

    def _declare(self, name, kind):
        if name in self.kinds:
            raise ValueError("duplicate declaration " + name)
        self.kinds[name] = kind

    def record(self, name, fields):
        """A declared record: `fields` (name, spec) pairs."""
        builder = self.builder
        self._declare(name, "record")
        self.decl_types.append(
            builder.let(
                "R_" + name, builder.call_method(builder.use("d"), "record", builder.string(self.prefix + " " + name))
            )
        )
        self.shapes.append(
            lambda: [
                builder.call_method(
                    builder.use("R_" + name), "impl", builder.record(*[entry(k, self.T(s)) for k, s in fields])
                )
            ]
        )

    def union(self, name, variants):
        """A union: `variants` (tag, spec or None for no payload) pairs."""
        builder = self.builder
        self._declare(name, "union")
        self.decl_types.append(builder.let("U_" + name, builder.call_method_no_argument(builder.use("d"), "union")))

        def shape():
            out = []
            for tag, spec in variants:
                payload = builder.tuple() if spec is None else self.T(spec)
                out.append(
                    builder.let(
                        "V_" + name + "_" + tag,
                        builder.call_method(
                            builder.use("U_" + name),
                            "variant",
                            builder.record(entry("tag", builder.string(tag)), entry("type_ref", payload)),
                        ),
                    )
                )
            return out

        self.shapes.append(shape)

    def enum(self, name, tags):
        self.union(name, [(t, None) for t in tags])

    def obj(self, name, fields, getters=True, getter_prefix=""):
        """An object over a record of `fields` (name, spec) pairs; `getters`: True for an accessor method per field
        (named like it, after `getter_prefix`), or a list of the fields that get one."""
        builder = self.builder
        self._declare(name, "object")
        self.decl_types.append(
            builder.let("O_" + name, builder.define_object(builder.use("d"), self.prefix + " " + name))
        )
        self.shapes.append(
            lambda: [
                builder.object_implementation(
                    builder.use("O_" + name), builder.record(*[entry(k, self.T(s)) for k, s in fields])
                )
            ]
        )
        names = [k for k, _ in fields] if getters is True else (getters or [])
        specs = dict(fields)
        for k in names:
            self.method(name, getter_prefix + k, "()", specs[k], lambda k=k: [self.ret(self.inner(k))])

    def iface(self, name, methods):
        """An interface: `methods` (name, arg spec, ret spec or None) triples."""
        builder = self.builder
        self._declare(name, "iface")
        self.decl_types.append(builder.let("I_" + name, builder.call_method_no_argument(builder.use("d"), "interface")))
        self.decl_types.append(builder.interface_implementation(builder.use("I_" + name), False))

        def shape():
            out = []
            for m, arg, ret in methods:
                out.append(
                    builder.call_method(
                        builder.use("I_" + name),
                        "func",
                        builder.record(
                            entry("name", builder.string(m)),
                            entry("arg", self.T(arg)),
                            entry("ret", self._ret_t(ret)),
                            entry("exception_type", builder.module_builder.option_none_type()),
                        ),
                    )
                )
            return out

        self.shapes.append(shape)

    def func(self, name, arg, ret, body):
        """A function of the set; `body()` yields the body statements; `ret` None for one yielding nothing."""
        builder = self.builder
        if name in self.funcs:
            raise ValueError("duplicate function " + name)
        self.funcs[name] = True
        self.decl_funcs.append(
            builder.let("F_" + name, builder.define_function(builder.use("d"), self.prefix + "." + name))
        )
        self.bodies.append(
            lambda: builder.function_implementation(
                builder.use("F_" + name),
                self.T(arg),
                self._ret_t(ret),
                builder.option_type_none(),
                builder.stage(self.body(*body())),
            )
        )

    def method(self, obj, name, arg, ret, body):
        builder = self.builder
        self.bodies.append(
            lambda: builder.method_implementation(
                builder.use("O_" + obj),
                name,
                self.T(arg),
                self._ret_t(ret),
                builder.module_builder.option_none_type(),
                builder.stage(self.body(*body())),
            )
        )

    def impl_iface(self, obj, iface, methods):
        """`methods`: (name, body) pairs, `body()` yielding the statements."""
        builder = self.builder
        self.bodies.append(
            lambda: builder.implement_interface(
                builder.use("O_" + obj), self.T(iface), *[(m, self.body(*b())) for m, b in methods]
            )
        )

    def _ret_t(self, ret):
        builder = self.builder
        return builder.option_type_none() if ret is None else builder.option_type_some(self.T(ret))

    def emit(self):
        """The set's statements (after which `d` is finished)."""
        builder = self.builder
        out = [builder.let("d", builder.define()), builder.option_type_let()]
        out += self.decl_types
        out += self.decl_funcs
        for s in self.shapes:
            out += s()
        out += [b() for b in self.bodies]
        out.append(builder.finish(builder.use("d")))
        return out

    # ---- types

    def T(self, spec, low=False):
        """The type of `spec`; `low`: inside a body (declared types lowered)."""
        builder, mb = self.builder, self.module_builder
        if isinstance(spec, tuple):
            kind = spec[0]
            if kind == "list":
                return builder.list_type(self.T(spec[1], low))
            if kind == "opt":
                return builder.call(mb.types_option(), self.T(spec[1], low))
            if kind == "map":
                return builder.map_type(self.T(spec[1], low), self.T(spec[2], low))
            if kind == "tup":
                return builder.tuple(*[self.T(s, low) for s in spec[1:]])
            raise ValueError(spec)
        if spec == "()":
            return builder.tuple()
        if spec in PRIMS:
            return PRIMS[spec](mb)
        kind = self.kinds.get(spec)
        if kind == "record":
            t = builder.field(builder.use("R_" + spec), "type")
        elif kind == "union":
            t = builder.field(builder.use("U_" + spec), "type")
        elif kind == "object":
            t = builder.field(builder.use("O_" + spec), "type")
        elif kind == "iface":
            t = builder.field(builder.use("I_" + spec), "type")
        else:
            raise ValueError("unknown type spec " + repr(spec))
        return builder.lower(t) if low else t

    def TL(self, spec):
        return self.T(spec, True)

    # ---- body helpers

    def body(self, *stmts):
        return self.module_builder.labeled("m", self.builder.sequence(*stmts))

    def ret(self, value):
        return self.module_builder.return_to("m", value)

    def ret0(self):
        return self.module_builder.return_label("m")

    def label(self, stem):
        self.label_n += 1
        return "__" + stem + str(self.label_n)

    def inner(self, *fields):
        return self.builder.field(self.builder.use("inner"), *fields)

    def arg(self, *fields):
        return self.builder.field(self.builder.use("arg"), *fields)

    def a(self, i):
        """Element `i` of a tuple argument."""
        return self.module_builder.field(self.builder.use("arg"), self.builder.number(i))

    def at(self, tup, i):
        return self.module_builder.field(tup, self.builder.number(i))

    def fn(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("F_" + name), "func"))

    def call(self, name, arg=None):
        return self.builder.call(self.fn(name), self.builder.tuple() if arg is None else arg)

    def new(self, obj, *pairs):
        return self.builder.call(
            self.builder.lower(self.builder.field(self.builder.use("O_" + obj), "new")), self.builder.record(*pairs)
        )

    def mk(self, rec, *pairs):
        return self.module_builder.as_(self.builder.record(*pairs), self.TL(rec))

    def var(self, union, tag, payload=None):
        builder = self.builder
        return self.module_builder.as_(
            builder.call(
                builder.lower(builder.use("V_" + union + "_" + tag)), builder.tuple() if payload is None else payload
            ),
            self.TL(union),
        )

    def g(self, x, field):
        """The accessor `field` of the object `x`."""
        return self.builder.call_method_no_argument(x, field)

    def m(self, x, method, arg=None):
        return self.builder.call_method(x, method, self.builder.tuple() if arg is None else arg)

    def up(self, value, spec):
        """`value` as the (interface or option) type `spec`, inside a body."""
        return self.module_builder.as_(value, self.TL(spec))

    def s(self, text):
        return self.builder.string_constant(text)

    def cat(self, *parts):
        return self.builder.concatenate(*[self.s(x) if isinstance(x, str) else x for x in parts])

    def true(self):
        return self.module_builder.as_(self.builder.boolean(True), self.module_builder.types_bool())

    def false(self):
        return self.module_builder.as_(self.builder.boolean(False), self.module_builder.types_bool())

    def int_(self, n):
        return self.builder.int_of(n)

    def long(self, n):
        return self.module_builder.as_(self.builder.number(n), self.module_builder.types_long())

    def new_list(self, spec, *elems):
        return self.builder.list_new(self.TL(spec), *elems)

    def new_map(self, kspec, vspec):
        return self.builder.map_new(self.TL(kspec), self.TL(vspec))

    def some(self, spec, value):
        return self.builder.option_some(self.TL(spec), value)

    def none(self, spec):
        return self.builder.option_none(self.TL(spec))

    def cell(self, name, init):
        """A mutable local: read `L.cv(name)`, write `L.cset(name, value)`."""
        return self.builder.let(name, self.builder.record(entry("v", init)))

    def cv(self, name):
        return self.builder.field(self.builder.use(name), "v")

    def cset(self, name, value):
        return self.module_builder.set(self.cv(name), value)

    def len_(self, list_):
        return self.builder.field(list_, "len")

    def get(self, list_, i):
        return self.builder.call_method(list_, "get", i)

    def lset(self, list_, i, value):
        return self.builder.call_method(list_, "set", self.builder.tuple(i, value))

    def push(self, list_, value):
        return self.builder.push(list_, value)

    def add(self, a, b):
        return self.module_builder.operator_add(a, b)

    def sub(self, a, b):
        return self.module_builder.operator_sub(a, b)

    def eq(self, a, b):
        return self.builder.equal(a, b)

    def ne(self, a, b):
        return self.module_builder.operator_ne(a, b)

    def lt(self, a, b):
        return self.module_builder.operator_lt(a, b)

    def not_(self, a):
        return self.builder.not_(a)

    def and_(self, *xs):
        """Short-circuit and."""
        out = xs[-1]
        for x in reversed(xs[:-1]):
            out = self.builder.if_else(x, out, self.false())
        return out

    def or_(self, *xs):
        """Short-circuit or."""
        out = xs[-1]
        for x in reversed(xs[:-1]):
            out = self.builder.if_else(x, self.true(), out)
        return out

    def if_(self, cond, *then):
        return self.builder.if_only(cond, self.builder.sequence(*then))

    def ifel(self, cond, then, else_):
        """A statement `if` with both arms (lists of statements)."""
        return self.builder.if_else(cond, self.builder.sequence(*then), self.builder.sequence(*else_))

    def cond(self, cond, then, else_):
        """A value `if`."""
        return self.builder.if_else(cond, then, else_)

    def each(self, list_, name, *stmts):
        return self.builder.foreach(list_, name, self.builder.sequence(*stmts))

    def range_(self, n, name, *stmts):
        """`for name in 0..n` (n an int)."""
        builder = self.builder
        lbl = self.label("rng")
        return builder.sequence(
            self.cell(name + "_c", self.int_(0)),
            self.module_builder.labeled(
                lbl,
                self.module_builder.loop(
                    builder.sequence(
                        self.if_(self.not_(self.lt(self.cv(name + "_c"), n)), self.module_builder.return_label(lbl)),
                        builder.let(name, self.cv(name + "_c")),
                        self.cset(name + "_c", self.add(self.cv(name + "_c"), self.int_(1))),
                        *stmts,
                    )
                ),
            ),
        )

    def match(self, value, bind, cases, fallback=None):
        """`cases`: (tag, expr) pairs; `fallback` an expr or None."""
        return self.builder.match_of(value, bind, fallback, *cases)

    def is_tag(self, value, tags):
        """Whether the union `value` is one of `tags`."""
        return self.builder.match_of(value, "_", self.false(), *[(t, self.true()) for t in tags])

    def opt_or(self, value, bind, default):
        return self.builder.match_of(value, bind, None, ("some", self.builder.use(bind)), ("none", default))

    def is_some(self, value):
        return self.is_tag(value, ["some"])

    def unwrap(self, value, what):
        b = self.label("u")
        return self.builder.match_of(
            value,
            b,
            None,
            ("some", self.builder.use(b)),
            ("none", self.module_builder.panic(self.cat(self.prefix + ": " + what))),
        )

    def panic(self, *parts):
        return self.module_builder.panic(self.cat(self.prefix + ": ", *parts))

    def drop(self, x):
        """`x` evaluated as a statement, its value discarded."""
        return self.builder.sequence(self.builder.let("_drop", x))

    def log(self, x):
        return self.builder.call(self.module_builder.log(), x)

    def to_s(self, x):
        return self.builder.to_string(x)

    def join(self, list_, sep):
        return self.builder.join(list_, sep)

    def val(self, *stmts_and_value):
        """A value made by statements: `L.val(stmt..., L.yield_(x))`-style: the last element is the value."""
        lbl = self.label("v")
        *stmts, value = stmts_and_value
        return self.module_builder.labeled(
            lbl, self.builder.sequence(*stmts, self.module_builder.return_to(lbl, value))
        )


def str_funcs(L):
    """String helpers: `str_lt((a, b))` (byte-wise UTF-8 order, which is code point order: Rust's `String` order),
    `str_replace((s, from, to))` (every occurrence of the one-byte `from` by `to`), `bytes_hex(bytes)` (lower-case hex),
    `utf8(bytes)` (a byte list as text, panicking when not UTF-8)."""
    builder, mb = L.builder, L.module_builder

    def b2i(x):
        return mb.as_(x, mb.types_int())

    L.func(
        "str_lt",
        ("tup", "str", "str"),
        "bool",
        lambda: [
            builder.let("ab", builder.call(mb.eval_str_utf8(), L.a(0))),
            builder.let("bb", builder.call(mb.eval_str_utf8(), L.a(1))),
            L.cell("i", L.int_(0)),
            L.each(
                builder.use("ab"),
                "x",
                L.if_(L.not_(L.lt(L.cv("i"), L.len_(builder.use("bb")))), L.ret(L.false())),
                builder.let("y", b2i(L.get(builder.use("bb"), L.cv("i")))),
                builder.let("xi", b2i(builder.use("x"))),
                # bytes are signed: order them as unsigned
                builder.let(
                    "xu",
                    L.cond(
                        L.lt(builder.use("xi"), L.int_(0)), L.add(builder.use("xi"), L.int_(256)), builder.use("xi")
                    ),
                ),
                builder.let(
                    "yu",
                    L.cond(L.lt(builder.use("y"), L.int_(0)), L.add(builder.use("y"), L.int_(256)), builder.use("y")),
                ),
                L.if_(L.lt(builder.use("xu"), builder.use("yu")), L.ret(L.true())),
                L.if_(L.lt(builder.use("yu"), builder.use("xu")), L.ret(L.false())),
                L.cset("i", L.add(L.cv("i"), L.int_(1))),
            ),
            L.ret(L.lt(L.cv("i"), L.len_(builder.use("bb")))),
        ],
    )
    L.func(
        "utf8",
        ("list", "byte"),
        "str",
        lambda: [
            L.ret(
                L.unwrap(builder.call(builder.eval_builtin("str_from_utf8"), builder.use("arg")), "bytes are not UTF-8")
            )
        ],
    )
    L.func(
        "str_replace",
        ("tup", "str", "str", "str"),
        "str",
        lambda: [
            builder.let("from", b2i(L.get(builder.call(mb.eval_str_utf8(), L.a(1)), L.int_(0)))),
            builder.let("to", builder.call(mb.eval_str_utf8(), L.a(2))),
            builder.let("out", builder.list_new(mb.types_byte())),
            L.each(
                builder.call(mb.eval_str_utf8(), L.a(0)),
                "x",
                L.ifel(
                    L.eq(b2i(builder.use("x")), builder.use("from")),
                    [L.each(builder.use("to"), "y", L.push(builder.use("out"), builder.use("y")))],
                    [L.push(builder.use("out"), builder.use("x"))],
                ),
            ),
            L.ret(L.call("utf8", builder.use("out"))),
        ],
    )
    digits = "0123456789abcdef"
    L.func(
        "bytes_hex",
        ("list", "ubyte"),
        "str",
        lambda: [
            builder.let("hex", builder.call(mb.eval_str_utf8(), builder.string(digits))),
            builder.let("out", builder.list_new(mb.types_byte())),
            L.each(
                builder.use("arg"),
                "x",
                builder.let("xi", b2i(builder.use("x"))),
                L.push(builder.use("out"), L.get(builder.use("hex"), mb.operator_div(builder.use("xi"), L.int_(16)))),
                L.push(builder.use("out"), L.get(builder.use("hex"), mb.operator_mod(builder.use("xi"), L.int_(16)))),
            ),
            L.ret(L.call("utf8", builder.use("out"))),
        ],
    )


# Rust's `str` Debug escapes (`char::escape_debug` without the single quote): (char, escape); backslash first
STR_DEBUG_ESCAPES = [("\\", "\\\\"), ('"', '\\"'), ("\n", "\\n"), ("\r", "\\r"), ("\t", "\\t"), ("\0", "\\0")] + [
    (chr(c), "\\u{%x}" % c) for c in list(range(1, 32)) + [127] if chr(c) not in "\n\r\t"
]


def str_debug_func(L):
    """`str_debug(s)`: Rust's `{:?}` of a string (needs `str_funcs`' `str_replace`)."""
    builder = L.builder
    L.func(
        "str_debug",
        "str",
        "str",
        lambda: [
            L.cell("sd", builder.use("arg")),
            *[
                L.cset("sd", L.call("str_replace", builder.tuple(L.cv("sd"), L.s(a), L.s(b))))
                for a, b in STR_DEBUG_ESCAPES
            ],
            L.ret(L.cat('"', L.cv("sd"), '"')),
        ],
    )


def tokens_obj(L, quote, escape_quote):
    """`tokens`: the crate's `Tokens`, text built from pieces separated by single spaces. `s(text)` appends a piece,
    `id(name)` a quoted identifier (the quote doubled inside when `escape_quote`), `text(())` the text."""
    builder = L.builder
    L.obj("tokens", [("parts", ("list", "str")), ("started", "bool")], getters=False)

    def sep():
        return L.if_(L.inner("started"), L.push(L.inner("parts"), L.s(" ")))

    def mark(text):
        return L.if_(L.not_(L.eq(text, L.s(""))), builder.module_builder.set(L.inner("started"), L.true()))

    L.method(
        "tokens",
        "s",
        "str",
        None,
        lambda: [sep(), L.push(L.inner("parts"), builder.use("arg")), mark(builder.use("arg"))],
    )

    def quoted():
        if escape_quote:
            return L.call("str_replace", builder.tuple(builder.use("arg"), L.s(quote), L.s(quote + quote)))
        return builder.use("arg")

    L.method(
        "tokens",
        "id",
        "str",
        None,
        lambda: [
            sep(),
            L.push(L.inner("parts"), L.s(quote)),
            L.push(L.inner("parts"), quoted()),
            L.push(L.inner("parts"), L.s(quote)),
            builder.module_builder.set(L.inner("started"), L.true()),
        ],
    )
    L.method("tokens", "text", "()", "str", lambda: [L.ret(L.join(L.inner("parts"), ""))])
    L.func(
        "tokens_new",
        "()",
        "tokens",
        lambda: [L.ret(L.new("tokens", entry("parts", L.new_list("str")), entry("started", L.false())))],
    )


def tok(L):
    """A new `tokens`."""
    return L.call("tokens_new")


def ts(L, t, x):
    """`t.s(x)`, `x` a string or an expr."""
    return L.m(t, "s", L.s(x) if isinstance(x, str) else x)


def tid(L, t, x):
    """`t.id(x)`, `x` a string or an expr."""
    return L.m(t, "id", L.s(x) if isinstance(x, str) else x)


def text(L, t):
    return L.m(t, "text")


def errs_obj(L):
    """`errs`: the crate's `Errs`, collected error messages, each `PATH -- message` (path segments joined by `/`)."""
    builder = L.builder
    L.obj("errs", [("messages", ("list", "str"))])
    L.method(
        "errs",
        "err",
        ("tup", ("list", "str"), "str"),
        None,
        lambda: [L.push(L.inner("messages"), L.cat(L.join(L.a(0), "/"), " -- ", L.a(1)))],
    )
    L.func("errs_new", "()", "errs", lambda: [L.ret(L.new("errs", entry("messages", L.new_list("str"))))])
    L.func(
        "path_push",
        ("tup", ("list", "str"), "str"),
        ("list", "str"),
        lambda: [
            builder.let("out", L.new_list("str")),
            L.each(L.a(0), "x", L.push(builder.use("out"), builder.use("x"))),
            L.push(builder.use("out"), L.a(1)),
            L.ret(builder.use("out")),
        ],
    )


def sorted_put(L, list_, item, key_of):
    """Statements putting `item` into the list `list_` kept in `str_lt` order of `key_of(x)` (a string expr), replacing
    an element with the same key (a `BTreeMap` insert)."""
    builder = L.builder
    n = L.label("sp")
    return builder.sequence(
        builder.let(n + "k", key_of(item)),
        builder.let(n + "it", item),
        L.cell(n + "found", L.false()),
        L.range_(
            L.len_(list_),
            n + "i",
            L.if_(
                L.eq(key_of(L.get(list_, builder.use(n + "i"))), builder.use(n + "k")),
                L.lset(list_, builder.use(n + "i"), builder.use(n + "it")),
                L.cset(n + "found", L.true()),
            ),
        ),
        L.if_(
            L.not_(L.cv(n + "found")),
            L.push(list_, builder.use(n + "it")),
            L.cell(n + "j", L.sub(L.len_(list_), L.int_(1))),
            builder.module_builder.labeled(
                n + "b",
                builder.module_builder.loop(
                    builder.sequence(
                        L.if_(L.not_(L.lt(L.int_(0), L.cv(n + "j"))), builder.module_builder.return_label(n + "b")),
                        builder.let(n + "prev", L.get(list_, L.sub(L.cv(n + "j"), L.int_(1)))),
                        L.if_(
                            L.not_(
                                L.call("str_lt", builder.tuple(builder.use(n + "k"), key_of(builder.use(n + "prev"))))
                            ),
                            builder.module_builder.return_label(n + "b"),
                        ),
                        L.lset(list_, L.cv(n + "j"), builder.use(n + "prev")),
                        L.lset(list_, L.sub(L.cv(n + "j"), L.int_(1)), builder.use(n + "it")),
                        L.cset(n + "j", L.sub(L.cv(n + "j"), L.int_(1))),
                    )
                ),
            ),
        ),
    )


def _scan(L, list_, key_of, key, hit, miss):
    """The first element `x` of `list_` whose `key_of(x)` is `key` as `hit(x)`, else `miss`."""
    builder = L.builder
    n = L.label("sc")
    return builder.module_builder.labeled(
        n,
        builder.sequence(
            builder.let(n + "k", key),
            L.each(
                list_,
                n + "x",
                L.if_(
                    L.eq(key_of(builder.use(n + "x")), builder.use(n + "k")),
                    builder.module_builder.return_to(n, hit(builder.use(n + "x"))),
                ),
            ),
            builder.module_builder.return_to(n, miss),
        ),
    )


def find(L, list_, key_of, key, spec):
    """The option of the first element of `list_` whose `key_of(x)` is `key` (`spec` the element type)."""
    return _scan(L, list_, key_of, key, lambda x: L.some(spec, x), L.none(spec))


def contains(L, list_, key_of, key):
    return _scan(L, list_, key_of, key, lambda x: L.true(), L.false())


def module(builder, name, quote, escape_quote, declares, exports):
    """A good-ormning library module: the set `name` with the shared string, text-format, tokens (identifiers quoted
    by `quote`, see `tokens_obj`) and error helpers, then each of `declares(L)`; it returns `exports(L)`."""
    L = Lib(builder, name)
    str_funcs(L)
    str_debug_func(L)
    textfmt.declare(L)
    tokens_obj(L, quote, escape_quote)
    errs_obj(L)
    for declare in declares:
        declare(L)
    top = L.emit()
    top.append(builder.return_(exports(L)))
    return top
