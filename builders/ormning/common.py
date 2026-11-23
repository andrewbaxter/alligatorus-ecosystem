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


class Lib:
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
                "R_" + name, builder.call_method(builder.use("d"), "record", builder.string(self.prefix + " " + name))
            )
        )
        self.shapes.append(
            lambda: [
                builder.call_method(
                    builder.use("R_" + name), "impl", builder.record(*[entry(k, self.type_(s)) for k, s in fields])
                )
            ]
        )

    def union(self, name, variants):
        """A union: `variants` (tag, spec or None for no payload) pairs."""
        builder = self.builder
        self._declare(name, "union")
        self.declaration_types.append(
            builder.let("U_" + name, builder.call_method_no_argument(builder.use("d"), "union"))
        )

        def shape():
            out = []
            for tag, spec in variants:
                payload = builder.tuple() if spec is None else self.type_(spec)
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
        self.declaration_types.append(
            builder.let("O_" + name, builder.define_object(builder.use("d"), self.prefix + " " + name))
        )
        self.shapes.append(
            lambda: [
                builder.object_implementation(
                    builder.use("O_" + name), builder.record(*[entry(k, self.type_(s)) for k, s in fields])
                )
            ]
        )
        names = [k for k, _ in fields] if getters is True else (getters or [])
        specs = dict(fields)
        for k in names:
            self.method(name, getter_prefix + k, "()", specs[k], lambda k=k: [self.ret(self.inner(k))])

    def interface(self, name, methods):
        """An interface: `methods` (name, arg spec, ret spec or None) triples."""
        builder = self.builder
        self._declare(name, "iface")
        self.declaration_types.append(
            builder.let("I_" + name, builder.call_method_no_argument(builder.use("d"), "interface"))
        )
        self.declaration_types.append(builder.interface_implementation(builder.use("I_" + name), False))

        def shape():
            out = []
            for m, arg, ret in methods:
                out.append(
                    builder.call_method(
                        builder.use("I_" + name),
                        "func",
                        builder.record(
                            entry("name", builder.string(m)),
                            entry("arg", self.type_(arg)),
                            entry("ret", self._return_type(ret)),
                            entry("exception_type", builder.module_builder.option_none_type()),
                        ),
                    )
                )
            return out

        self.shapes.append(shape)

    def func(self, name, arg, ret, body):
        """A function of the set; `body()` yields the body statements; `ret` None for one yielding nothing."""
        builder = self.builder
        if name in self.functions:
            raise ValueError("duplicate function " + name)
        self.functions[name] = True
        self.declaration_functions.append(
            builder.let("F_" + name, builder.define_function(builder.use("d"), self.prefix + "." + name))
        )
        self.bodies.append(
            lambda: builder.function_implementation(
                builder.use("F_" + name),
                self.type_(arg),
                self._return_type(ret),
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
                self.type_(arg),
                self._return_type(ret),
                builder.module_builder.option_none_type(),
                builder.stage(self.body(*body())),
            )
        )

    def implement_interface(self, obj, iface, methods):
        """`methods`: (name, body) pairs, `body()` yielding the statements."""
        builder = self.builder
        self.bodies.append(
            lambda: builder.implement_interface(
                builder.use("O_" + obj), self.type_(iface), *[(m, self.body(*b())) for m, b in methods]
            )
        )

    def _return_type(self, ret):
        builder = self.builder
        return builder.option_type_none() if ret is None else builder.option_type_some(self.type_(ret))

    def emit(self):
        """The set's statements (after which `d` is finished)."""
        builder = self.builder
        out = [builder.let("d", builder.define()), builder.option_type_let()]
        out += self.declaration_types
        out += self.declaration_functions
        for s in self.shapes:
            out += s()
        out += [b() for b in self.bodies]
        out.append(builder.finish(builder.use("d")))
        return out

    # ---- types

    def type_(self, spec, low=False):
        """The type of `spec`; `low`: inside a body (declared types lowered)."""
        builder, module_builder = self.builder, self.module_builder
        if isinstance(spec, tuple):
            kind = spec[0]
            if kind == "list":
                return builder.list_type(self.type_(spec[1], low))
            if kind == "opt":
                return builder.call(module_builder.types_option(), self.type_(spec[1], low))
            if kind == "map":
                return builder.map_type(self.type_(spec[1], low), self.type_(spec[2], low))
            if kind == "tup":
                return builder.tuple(*[self.type_(s, low) for s in spec[1:]])
            raise ValueError(spec)
        if spec == "()":
            return builder.tuple()
        if spec in PRIMITIVES:
            return PRIMITIVES[spec](module_builder)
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

    def type_lowered(self, spec):
        return self.type_(spec, True)

    # ---- body helpers

    def body(self, *stmts):
        return self.module_builder.labeled("m", self.builder.sequence(*stmts))

    def ret(self, value):
        return self.module_builder.return_to("m", value)

    def ret0(self):
        return self.module_builder.return_label("m")

    def label(self, stem):
        self.label_count += 1
        return "__" + stem + str(self.label_count)

    def inner(self, *fields):
        return self.builder.field(self.builder.use("inner"), *fields)

    def arg(self, *fields):
        return self.builder.field(self.builder.use("arg"), *fields)

    def a(self, i):
        """Element `i` of a tuple argument."""
        return self.module_builder.field(self.builder.use("arg"), self.builder.number(i))

    def tuple_element(self, tup, i):
        return self.module_builder.field(tup, self.builder.number(i))

    def function_value(self, name):
        return self.builder.lower(self.builder.field(self.builder.use("F_" + name), "func"))

    def call(self, name, arg=None):
        return self.builder.call(self.function_value(name), self.builder.tuple() if arg is None else arg)

    def new(self, obj, *pairs):
        return self.builder.call(
            self.builder.lower(self.builder.field(self.builder.use("O_" + obj), "new")), self.builder.record(*pairs)
        )

    def mk(self, rec, *pairs):
        return self.module_builder.as_(self.builder.record(*pairs), self.type_lowered(rec))

    def variant(self, union, tag, payload=None):
        builder = self.builder
        return self.module_builder.as_(
            builder.call(
                builder.lower(builder.use("V_" + union + "_" + tag)), builder.tuple() if payload is None else payload
            ),
            self.type_lowered(union),
        )

    def g(self, x, field):
        """The accessor `field` of the object `x`."""
        return self.builder.call_method_no_argument(x, field)

    def m(self, x, method, arg=None):
        return self.builder.call_method(x, method, self.builder.tuple() if arg is None else arg)

    def as_type(self, value, spec):
        """`value` as the (interface or option) type `spec`, inside a body."""
        return self.module_builder.as_(value, self.type_lowered(spec))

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
        return self.builder.list_new(self.type_lowered(spec), *elems)

    def new_map(self, kspec, vspec):
        return self.builder.map_new(self.type_lowered(kspec), self.type_lowered(vspec))

    def some(self, spec, value):
        return self.builder.option_some(self.type_lowered(spec), value)

    def none(self, spec):
        return self.builder.option_none(self.type_lowered(spec))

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

    def list_set(self, list_, i, value):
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

    def option_or(self, value, bind, default):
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

    def block_value(self, *stmts_and_value):
        """A value made by statements: `L.val(stmt..., L.yield_(x))`-style: the last element is the value."""
        lbl = self.label("v")
        *stmts, value = stmts_and_value
        return self.module_builder.labeled(
            lbl, self.builder.sequence(*stmts, self.module_builder.return_to(lbl, value))
        )


def string_functions(library):
    """String helpers: `str_lt((a, b))` (byte-wise UTF-8 order, which is code point order: Rust's `String` order),
    `str_replace((s, from, to))` (every occurrence of the one-byte `from` by `to`), `bytes_hex(bytes)` (lower-case hex),
    `utf8(bytes)` (a byte list as text, panicking when not UTF-8)."""
    builder, module_builder = library.builder, library.module_builder

    def b2i(x):
        return module_builder.as_(x, module_builder.types_int())

    library.func(
        "str_lt",
        ("tup", "str", "str"),
        "bool",
        lambda: [
            builder.let("ab", builder.call(module_builder.eval_str_utf8(), library.a(0))),
            builder.let("bb", builder.call(module_builder.eval_str_utf8(), library.a(1))),
            library.cell("i", library.int_(0)),
            library.each(
                builder.use("ab"),
                "x",
                library.if_(
                    library.not_(library.lt(library.cv("i"), library.len_(builder.use("bb")))),
                    library.ret(library.false()),
                ),
                builder.let("y", b2i(library.get(builder.use("bb"), library.cv("i")))),
                builder.let("xi", b2i(builder.use("x"))),
                # bytes are signed: order them as unsigned
                builder.let(
                    "xu",
                    library.cond(
                        library.lt(builder.use("xi"), library.int_(0)),
                        library.add(builder.use("xi"), library.int_(256)),
                        builder.use("xi"),
                    ),
                ),
                builder.let(
                    "yu",
                    library.cond(
                        library.lt(builder.use("y"), library.int_(0)),
                        library.add(builder.use("y"), library.int_(256)),
                        builder.use("y"),
                    ),
                ),
                library.if_(library.lt(builder.use("xu"), builder.use("yu")), library.ret(library.true())),
                library.if_(library.lt(builder.use("yu"), builder.use("xu")), library.ret(library.false())),
                library.cset("i", library.add(library.cv("i"), library.int_(1))),
            ),
            library.ret(library.lt(library.cv("i"), library.len_(builder.use("bb")))),
        ],
    )
    library.func(
        "utf8",
        ("list", "byte"),
        "str",
        lambda: [
            library.ret(
                library.unwrap(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("arg")), "bytes are not UTF-8"
                )
            )
        ],
    )
    library.func(
        "str_replace",
        ("tup", "str", "str", "str"),
        "str",
        lambda: [
            builder.let(
                "from", b2i(library.get(builder.call(module_builder.eval_str_utf8(), library.a(1)), library.int_(0)))
            ),
            builder.let("to", builder.call(module_builder.eval_str_utf8(), library.a(2))),
            builder.let("out", builder.list_new(module_builder.types_byte())),
            library.each(
                builder.call(module_builder.eval_str_utf8(), library.a(0)),
                "x",
                library.ifel(
                    library.eq(b2i(builder.use("x")), builder.use("from")),
                    [library.each(builder.use("to"), "y", library.push(builder.use("out"), builder.use("y")))],
                    [library.push(builder.use("out"), builder.use("x"))],
                ),
            ),
            library.ret(library.call("utf8", builder.use("out"))),
        ],
    )
    digits = "0123456789abcdef"
    library.func(
        "bytes_hex",
        ("list", "ubyte"),
        "str",
        lambda: [
            builder.let("hex", builder.call(module_builder.eval_str_utf8(), builder.string(digits))),
            builder.let("out", builder.list_new(module_builder.types_byte())),
            library.each(
                builder.use("arg"),
                "x",
                builder.let("xi", b2i(builder.use("x"))),
                library.push(
                    builder.use("out"),
                    library.get(builder.use("hex"), module_builder.operator_div(builder.use("xi"), library.int_(16))),
                ),
                library.push(
                    builder.use("out"),
                    library.get(builder.use("hex"), module_builder.operator_mod(builder.use("xi"), library.int_(16))),
                ),
            ),
            library.ret(library.call("utf8", builder.use("out"))),
        ],
    )


# Rust's `str` Debug escapes (`char::escape_debug` without the single quote): (char, escape); backslash first
STRING_DEBUG_ESCAPES = [("\\", "\\\\"), ('"', '\\"'), ("\n", "\\n"), ("\r", "\\r"), ("\t", "\\t"), ("\0", "\\0")] + [
    (chr(c), "\\u{%x}" % c) for c in list(range(1, 32)) + [127] if chr(c) not in "\n\r\t"
]


def string_debug_function(library):
    """`str_debug(s)`: Rust's `{:?}` of a string (needs `str_funcs`' `str_replace`)."""
    builder = library.builder
    library.func(
        "str_debug",
        "str",
        "str",
        lambda: [
            library.cell("sd", builder.use("arg")),
            *[
                library.cset(
                    "sd", library.call("str_replace", builder.tuple(library.cv("sd"), library.s(a), library.s(b)))
                )
                for a, b in STRING_DEBUG_ESCAPES
            ],
            library.ret(library.cat('"', library.cv("sd"), '"')),
        ],
    )


def tokens_object(library, quote, escape_quote):
    """`tokens`: the crate's `Tokens`, text built from pieces separated by single spaces. `s(text)` appends a piece,
    `id(name)` a quoted identifier (the quote doubled inside when `escape_quote`), `text(())` the text."""
    builder = library.builder
    library.obj("tokens", [("parts", ("list", "str")), ("started", "bool")], getters=False)

    def sep():
        return library.if_(library.inner("started"), library.push(library.inner("parts"), library.s(" ")))

    def mark(text):
        return library.if_(
            library.not_(library.eq(text, library.s(""))),
            builder.module_builder.set(library.inner("started"), library.true()),
        )

    library.method(
        "tokens",
        "s",
        "str",
        None,
        lambda: [sep(), library.push(library.inner("parts"), builder.use("arg")), mark(builder.use("arg"))],
    )

    def quoted():
        if escape_quote:
            return library.call(
                "str_replace", builder.tuple(builder.use("arg"), library.s(quote), library.s(quote + quote))
            )
        return builder.use("arg")

    library.method(
        "tokens",
        "id",
        "str",
        None,
        lambda: [
            sep(),
            library.push(library.inner("parts"), library.s(quote)),
            library.push(library.inner("parts"), quoted()),
            library.push(library.inner("parts"), library.s(quote)),
            builder.module_builder.set(library.inner("started"), library.true()),
        ],
    )
    library.method("tokens", "text", "()", "str", lambda: [library.ret(library.join(library.inner("parts"), ""))])
    library.func(
        "tokens_new",
        "()",
        "tokens",
        lambda: [
            library.ret(
                library.new("tokens", entry("parts", library.new_list("str")), entry("started", library.false()))
            )
        ],
    )


def new_tokens(library):
    """A new `tokens`."""
    return library.call("tokens_new")


def tokens_push(library, t, x):
    """`t.s(x)`, `x` a string or an expr."""
    return library.m(t, "s", library.s(x) if isinstance(x, str) else x)


def tokens_push_identifier(library, t, x):
    """`t.id(x)`, `x` a string or an expr."""
    return library.m(t, "id", library.s(x) if isinstance(x, str) else x)


def text(library, t):
    return library.m(t, "text")


def errors_object(library):
    """`errs`: the crate's `Errs`, collected error messages, each `PATH -- message` (path segments joined by `/`)."""
    builder = library.builder
    library.obj("errs", [("messages", ("list", "str"))])
    library.method(
        "errs",
        "err",
        ("tup", ("list", "str"), "str"),
        None,
        lambda: [
            library.push(library.inner("messages"), library.cat(library.join(library.a(0), "/"), " -- ", library.a(1)))
        ],
    )
    library.func(
        "errs_new", "()", "errs", lambda: [library.ret(library.new("errs", entry("messages", library.new_list("str"))))]
    )
    library.func(
        "path_push",
        ("tup", ("list", "str"), "str"),
        ("list", "str"),
        lambda: [
            builder.let("out", library.new_list("str")),
            library.each(library.a(0), "x", library.push(builder.use("out"), builder.use("x"))),
            library.push(builder.use("out"), library.a(1)),
            library.ret(builder.use("out")),
        ],
    )


def sorted_put(library, list_, item, key_of):
    """Statements putting `item` into the list `list_` kept in `str_lt` order of `key_of(x)` (a string expr), replacing
    an element with the same key (a `BTreeMap` insert)."""
    builder = library.builder
    n = library.label("sp")
    return builder.sequence(
        builder.let(n + "k", key_of(item)),
        builder.let(n + "it", item),
        library.cell(n + "found", library.false()),
        library.range_(
            library.len_(list_),
            n + "i",
            library.if_(
                library.eq(key_of(library.get(list_, builder.use(n + "i"))), builder.use(n + "k")),
                library.list_set(list_, builder.use(n + "i"), builder.use(n + "it")),
                library.cset(n + "found", library.true()),
            ),
        ),
        library.if_(
            library.not_(library.cv(n + "found")),
            library.push(list_, builder.use(n + "it")),
            library.cell(n + "j", library.sub(library.len_(list_), library.int_(1))),
            builder.module_builder.labeled(
                n + "b",
                builder.module_builder.loop(
                    builder.sequence(
                        library.if_(
                            library.not_(library.lt(library.int_(0), library.cv(n + "j"))),
                            builder.module_builder.return_label(n + "b"),
                        ),
                        builder.let(n + "prev", library.get(list_, library.sub(library.cv(n + "j"), library.int_(1)))),
                        library.if_(
                            library.not_(
                                library.call(
                                    "str_lt", builder.tuple(builder.use(n + "k"), key_of(builder.use(n + "prev")))
                                )
                            ),
                            builder.module_builder.return_label(n + "b"),
                        ),
                        library.list_set(list_, library.cv(n + "j"), builder.use(n + "prev")),
                        library.list_set(
                            list_, library.sub(library.cv(n + "j"), library.int_(1)), builder.use(n + "it")
                        ),
                        library.cset(n + "j", library.sub(library.cv(n + "j"), library.int_(1))),
                    )
                ),
            ),
        ),
    )


def _scan(library, list_, key_of, key, hit, miss):
    """The first element `x` of `list_` whose `key_of(x)` is `key` as `hit(x)`, else `miss`."""
    builder = library.builder
    n = library.label("sc")
    return builder.module_builder.labeled(
        n,
        builder.sequence(
            builder.let(n + "k", key),
            library.each(
                list_,
                n + "x",
                library.if_(
                    library.eq(key_of(builder.use(n + "x")), builder.use(n + "k")),
                    builder.module_builder.return_to(n, hit(builder.use(n + "x"))),
                ),
            ),
            builder.module_builder.return_to(n, miss),
        ),
    )


def find(library, list_, key_of, key, spec):
    """The option of the first element of `list_` whose `key_of(x)` is `key` (`spec` the element type)."""
    return _scan(library, list_, key_of, key, lambda x: library.some(spec, x), library.none(spec))


def contains(library, list_, key_of, key):
    return _scan(library, list_, key_of, key, lambda x: library.true(), library.false())


def module(builder, name, quote, escape_quote, declares, exports):
    """A good-ormning library module: the set `name` with the shared string, text-format, tokens (identifiers quoted
    by `quote`, see `tokens_obj`) and error helpers, then each of `declares(L)`; it returns `exports(L)`."""
    library = Lib(builder, name)
    string_functions(library)
    string_debug_function(library)
    textfmt.declare(library)
    tokens_object(library, quote, escape_quote)
    errors_object(library)
    for declare in declares:
        declare(library)
    top = library.emit()
    top.append(builder.return_(exports(library)))
    return top
