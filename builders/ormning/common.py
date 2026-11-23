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

from ..eco_mb import p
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
    def __init__(self, e, prefix):
        self.e = e
        self.mb = e.mb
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
        e = self.e
        self._declare(name, "record")
        self.decl_types.append(e.let("R_" + name, e.call_m(e.v("d"), "record", e.s(self.prefix + " " + name))))
        self.shapes.append(lambda: [e.call_m(e.v("R_" + name), "impl", e.rec(*[p(k, self.T(s)) for k, s in fields]))])

    def union(self, name, variants):
        """A union: `variants` (tag, spec or None for no payload) pairs."""
        e = self.e
        self._declare(name, "union")
        self.decl_types.append(e.let("U_" + name, e.call_m0(e.v("d"), "union")))

        def shape():
            out = []
            for tag, spec in variants:
                payload = e.tup() if spec is None else self.T(spec)
                out.append(
                    e.let(
                        "V_" + name + "_" + tag,
                        e.call_m(e.v("U_" + name), "variant", e.rec(p("tag", e.s(tag)), p("type_ref", payload))),
                    )
                )
            return out

        self.shapes.append(shape)

    def enum(self, name, tags):
        self.union(name, [(t, None) for t in tags])

    def obj(self, name, fields, getters=True, getter_prefix=""):
        """An object over a record of `fields` (name, spec) pairs; `getters`: True for an accessor method per field
        (named like it, after `getter_prefix`), or a list of the fields that get one."""
        e = self.e
        self._declare(name, "object")
        self.decl_types.append(e.let("O_" + name, e.def_object(e.v("d"), self.prefix + " " + name)))
        self.shapes.append(lambda: [e.object_impl(e.v("O_" + name), e.rec(*[p(k, self.T(s)) for k, s in fields]))])
        names = [k for k, _ in fields] if getters is True else (getters or [])
        specs = dict(fields)
        for k in names:
            self.method(name, getter_prefix + k, "()", specs[k], lambda k=k: [self.ret(self.inner(k))])

    def iface(self, name, methods):
        """An interface: `methods` (name, arg spec, ret spec or None) triples."""
        e = self.e
        self._declare(name, "iface")
        self.decl_types.append(e.let("I_" + name, e.call_m0(e.v("d"), "interface")))
        self.decl_types.append(e.interface_impl(e.v("I_" + name), False))

        def shape():
            out = []
            for m, arg, ret in methods:
                out.append(
                    e.call_m(
                        e.v("I_" + name),
                        "func",
                        e.rec(
                            p("name", e.s(m)),
                            p("arg", self.T(arg)),
                            p("ret", self._ret_t(ret)),
                            p("exception_type", e.mb.opt_none_type()),
                        ),
                    )
                )
            return out

        self.shapes.append(shape)

    def func(self, name, arg, ret, body):
        """A function of the set; `body()` yields the body statements; `ret` None for one yielding nothing."""
        e = self.e
        if name in self.funcs:
            raise ValueError("duplicate function " + name)
        self.funcs[name] = True
        self.decl_funcs.append(e.let("F_" + name, e.def_func(e.v("d"), self.prefix + "." + name)))
        self.bodies.append(
            lambda: e.func_impl(
                e.v("F_" + name), self.T(arg), self._ret_t(ret), e.option_type_none(), e.stage(self.body(*body()))
            )
        )

    def method(self, obj, name, arg, ret, body):
        e = self.e
        self.bodies.append(
            lambda: e.method_impl(
                e.v("O_" + obj), name, self.T(arg), self._ret_t(ret), e.mb.opt_none_type(), e.stage(self.body(*body()))
            )
        )

    def impl_iface(self, obj, iface, methods):
        """`methods`: (name, body) pairs, `body()` yielding the statements."""
        e = self.e
        self.bodies.append(
            lambda: e.impl_interface(e.v("O_" + obj), self.T(iface), *[(m, self.body(*b())) for m, b in methods])
        )

    def _ret_t(self, ret):
        e = self.e
        return e.option_type_none() if ret is None else e.option_type_some(self.T(ret))

    def emit(self):
        """The set's statements (after which `d` is finished)."""
        e = self.e
        out = [e.let("d", e.define()), e.option_type_let()]
        out += self.decl_types
        out += self.decl_funcs
        for s in self.shapes:
            out += s()
        out += [b() for b in self.bodies]
        out.append(e.finish(e.v("d")))
        return out

    # ---- types

    def T(self, spec, low=False):
        """The type of `spec`; `low`: inside a body (declared types lowered)."""
        e, mb = self.e, self.mb
        if isinstance(spec, tuple):
            kind = spec[0]
            if kind == "list":
                return e.list_type(self.T(spec[1], low))
            if kind == "opt":
                return e.call(mb.types_option(), self.T(spec[1], low))
            if kind == "map":
                return e.map_type(self.T(spec[1], low), self.T(spec[2], low))
            if kind == "tup":
                return e.tup(*[self.T(s, low) for s in spec[1:]])
            raise ValueError(spec)
        if spec == "()":
            return e.tup()
        if spec in PRIMS:
            return PRIMS[spec](mb)
        kind = self.kinds.get(spec)
        if kind == "record":
            t = e.fld(e.v("R_" + spec), "type")
        elif kind == "union":
            t = e.fld(e.v("U_" + spec), "type")
        elif kind == "object":
            t = e.fld(e.v("O_" + spec), "type")
        elif kind == "iface":
            t = e.fld(e.v("I_" + spec), "type")
        else:
            raise ValueError("unknown type spec " + repr(spec))
        return e.lower(t) if low else t

    def TL(self, spec):
        return self.T(spec, True)

    # ---- body helpers

    def body(self, *stmts):
        return self.mb.labeled("m", self.e.seq(*stmts))

    def ret(self, value):
        return self.mb.return_to("m", value)

    def ret0(self):
        return self.mb.return_label("m")

    def label(self, stem):
        self.label_n += 1
        return "__" + stem + str(self.label_n)

    def inner(self, *fields):
        return self.e.fld(self.e.v("inner"), *fields)

    def arg(self, *fields):
        return self.e.fld(self.e.v("arg"), *fields)

    def a(self, i):
        """Element `i` of a tuple argument."""
        return self.mb.field(self.e.v("arg"), self.e.n(i))

    def at(self, tup, i):
        return self.mb.field(tup, self.e.n(i))

    def fn(self, name):
        return self.e.lower(self.e.fld(self.e.v("F_" + name), "func"))

    def call(self, name, arg=None):
        return self.e.call(self.fn(name), self.e.tup() if arg is None else arg)

    def new(self, obj, *pairs):
        return self.e.call(self.e.lower(self.e.fld(self.e.v("O_" + obj), "new")), self.e.rec(*pairs))

    def mk(self, rec, *pairs):
        return self.mb.as_(self.e.rec(*pairs), self.TL(rec))

    def var(self, union, tag, payload=None):
        e = self.e
        return self.mb.as_(
            e.call(e.lower(e.v("V_" + union + "_" + tag)), e.tup() if payload is None else payload), self.TL(union)
        )

    def g(self, x, field):
        """The accessor `field` of the object `x`."""
        return self.e.call_m0(x, field)

    def m(self, x, method, arg=None):
        return self.e.call_m(x, method, self.e.tup() if arg is None else arg)

    def up(self, value, spec):
        """`value` as the (interface or option) type `spec`, inside a body."""
        return self.mb.as_(value, self.TL(spec))

    def s(self, text):
        return self.e.dstr(text)

    def cat(self, *parts):
        return self.e.cat(*[self.s(x) if isinstance(x, str) else x for x in parts])

    def true(self):
        return self.mb.as_(self.e.b(True), self.mb.types_bool())

    def false(self):
        return self.mb.as_(self.e.b(False), self.mb.types_bool())

    def int_(self, n):
        return self.e.int_of(n)

    def long(self, n):
        return self.mb.as_(self.e.n(n), self.mb.types_long())

    def new_list(self, spec, *elems):
        return self.e.list_new(self.TL(spec), *elems)

    def new_map(self, kspec, vspec):
        return self.e.map_new(self.TL(kspec), self.TL(vspec))

    def some(self, spec, value):
        return self.e.opt_some(self.TL(spec), value)

    def none(self, spec):
        return self.e.opt_none(self.TL(spec))

    def cell(self, name, init):
        """A mutable local: read `L.cv(name)`, write `L.cset(name, value)`."""
        return self.e.let(name, self.e.rec(p("v", init)))

    def cv(self, name):
        return self.e.fld(self.e.v(name), "v")

    def cset(self, name, value):
        return self.mb.set(self.cv(name), value)

    def len_(self, list_):
        return self.e.fld(list_, "len")

    def get(self, list_, i):
        return self.e.call_m(list_, "get", i)

    def lset(self, list_, i, value):
        return self.e.call_m(list_, "set", self.e.tup(i, value))

    def push(self, list_, value):
        return self.e.push(list_, value)

    def add(self, a, b):
        return self.mb.operator_add(a, b)

    def sub(self, a, b):
        return self.mb.operator_sub(a, b)

    def eq(self, a, b):
        return self.e.eq(a, b)

    def ne(self, a, b):
        return self.mb.operator_ne(a, b)

    def lt(self, a, b):
        return self.mb.operator_lt(a, b)

    def not_(self, a):
        return self.e.not_(a)

    def and_(self, *xs):
        """Short-circuit and."""
        out = xs[-1]
        for x in reversed(xs[:-1]):
            out = self.e.if_else(x, out, self.false())
        return out

    def or_(self, *xs):
        """Short-circuit or."""
        out = xs[-1]
        for x in reversed(xs[:-1]):
            out = self.e.if_else(x, self.true(), out)
        return out

    def if_(self, cond, *then):
        return self.e.if_only(cond, self.e.seq(*then))

    def ifel(self, cond, then, else_):
        """A statement `if` with both arms (lists of statements)."""
        return self.e.if_else(cond, self.e.seq(*then), self.e.seq(*else_))

    def cond(self, cond, then, else_):
        """A value `if`."""
        return self.e.if_else(cond, then, else_)

    def each(self, list_, name, *stmts):
        return self.e.foreach(list_, name, self.e.seq(*stmts))

    def range_(self, n, name, *stmts):
        """`for name in 0..n` (n an int)."""
        e = self.e
        lbl = self.label("rng")
        return e.seq(
            self.cell(name + "_c", self.int_(0)),
            self.mb.labeled(
                lbl,
                self.mb.loop(
                    e.seq(
                        self.if_(self.not_(self.lt(self.cv(name + "_c"), n)), self.mb.return_label(lbl)),
                        e.let(name, self.cv(name + "_c")),
                        self.cset(name + "_c", self.add(self.cv(name + "_c"), self.int_(1))),
                        *stmts,
                    )
                ),
            ),
        )

    def match(self, value, bind, cases, fallback=None):
        """`cases`: (tag, expr) pairs; `fallback` an expr or None."""
        return self.e.match_of(value, bind, fallback, *cases)

    def is_tag(self, value, tags):
        """Whether the union `value` is one of `tags`."""
        return self.e.match_of(value, "_", self.false(), *[(t, self.true()) for t in tags])

    def opt_or(self, value, bind, default):
        return self.e.match_of(value, bind, None, ("some", self.e.v(bind)), ("none", default))

    def is_some(self, value):
        return self.is_tag(value, ["some"])

    def unwrap(self, value, what):
        b = self.label("u")
        return self.e.match_of(
            value, b, None, ("some", self.e.v(b)), ("none", self.mb.panic(self.cat(self.prefix + ": " + what)))
        )

    def panic(self, *parts):
        return self.mb.panic(self.cat(self.prefix + ": ", *parts))

    def drop(self, x):
        """`x` evaluated as a statement, its value discarded."""
        return self.e.seq(self.e.let("_drop", x))

    def log(self, x):
        return self.e.call(self.mb.log(), x)

    def to_s(self, x):
        return self.e.to_str(x)

    def join(self, list_, sep):
        return self.e.join(list_, sep)

    def val(self, *stmts_and_value):
        """A value made by statements: `L.val(stmt..., L.yield_(x))`-style: the last element is the value."""
        lbl = self.label("v")
        *stmts, value = stmts_and_value
        return self.mb.labeled(lbl, self.e.seq(*stmts, self.mb.return_to(lbl, value)))


def str_funcs(L):
    """String helpers: `str_lt((a, b))` (byte-wise UTF-8 order, which is code point order: Rust's `String` order),
    `str_replace((s, from, to))` (every occurrence of the one-byte `from` by `to`), `bytes_hex(bytes)` (lower-case hex),
    `utf8(bytes)` (a byte list as text, panicking when not UTF-8)."""
    e, mb = L.e, L.mb

    def b2i(x):
        return mb.as_(x, mb.types_int())

    L.func(
        "str_lt",
        ("tup", "str", "str"),
        "bool",
        lambda: [
            e.let("ab", e.call(mb.eval_str_utf8(), L.a(0))),
            e.let("bb", e.call(mb.eval_str_utf8(), L.a(1))),
            L.cell("i", L.int_(0)),
            L.each(
                e.v("ab"),
                "x",
                L.if_(L.not_(L.lt(L.cv("i"), L.len_(e.v("bb")))), L.ret(L.false())),
                e.let("y", b2i(L.get(e.v("bb"), L.cv("i")))),
                e.let("xi", b2i(e.v("x"))),
                # bytes are signed: order them as unsigned
                e.let("xu", L.cond(L.lt(e.v("xi"), L.int_(0)), L.add(e.v("xi"), L.int_(256)), e.v("xi"))),
                e.let("yu", L.cond(L.lt(e.v("y"), L.int_(0)), L.add(e.v("y"), L.int_(256)), e.v("y"))),
                L.if_(L.lt(e.v("xu"), e.v("yu")), L.ret(L.true())),
                L.if_(L.lt(e.v("yu"), e.v("xu")), L.ret(L.false())),
                L.cset("i", L.add(L.cv("i"), L.int_(1))),
            ),
            L.ret(L.lt(L.cv("i"), L.len_(e.v("bb")))),
        ],
    )
    L.func(
        "utf8",
        ("list", "byte"),
        "str",
        lambda: [L.ret(L.unwrap(e.call(e.eval_builtin("str_from_utf8"), e.v("arg")), "bytes are not UTF-8"))],
    )
    L.func(
        "str_replace",
        ("tup", "str", "str", "str"),
        "str",
        lambda: [
            e.let("from", b2i(L.get(e.call(mb.eval_str_utf8(), L.a(1)), L.int_(0)))),
            e.let("to", e.call(mb.eval_str_utf8(), L.a(2))),
            e.let("out", e.list_new(mb.types_byte())),
            L.each(
                e.call(mb.eval_str_utf8(), L.a(0)),
                "x",
                L.ifel(
                    L.eq(b2i(e.v("x")), e.v("from")),
                    [L.each(e.v("to"), "y", L.push(e.v("out"), e.v("y")))],
                    [L.push(e.v("out"), e.v("x"))],
                ),
            ),
            L.ret(L.call("utf8", e.v("out"))),
        ],
    )
    digits = "0123456789abcdef"
    L.func(
        "bytes_hex",
        ("list", "ubyte"),
        "str",
        lambda: [
            e.let("hex", e.call(mb.eval_str_utf8(), e.s(digits))),
            e.let("out", e.list_new(mb.types_byte())),
            L.each(
                e.v("arg"),
                "x",
                e.let("xi", b2i(e.v("x"))),
                L.push(e.v("out"), L.get(e.v("hex"), mb.operator_div(e.v("xi"), L.int_(16)))),
                L.push(e.v("out"), L.get(e.v("hex"), mb.operator_mod(e.v("xi"), L.int_(16)))),
            ),
            L.ret(L.call("utf8", e.v("out"))),
        ],
    )


# Rust's `str` Debug escapes (`char::escape_debug` without the single quote): (char, escape); backslash first
STR_DEBUG_ESCAPES = [("\\", "\\\\"), ('"', '\\"'), ("\n", "\\n"), ("\r", "\\r"), ("\t", "\\t"), ("\0", "\\0")] + [
    (chr(c), "\\u{%x}" % c) for c in list(range(1, 32)) + [127] if chr(c) not in "\n\r\t"
]


def str_debug_func(L):
    """`str_debug(s)`: Rust's `{:?}` of a string (needs `str_funcs`' `str_replace`)."""
    e = L.e
    L.func(
        "str_debug",
        "str",
        "str",
        lambda: [
            L.cell("sd", e.v("arg")),
            *[L.cset("sd", L.call("str_replace", e.tup(L.cv("sd"), L.s(a), L.s(b)))) for a, b in STR_DEBUG_ESCAPES],
            L.ret(L.cat('"', L.cv("sd"), '"')),
        ],
    )


def tokens_obj(L, quote, escape_quote):
    """`tokens`: the crate's `Tokens`, text built from pieces separated by single spaces. `s(text)` appends a piece,
    `id(name)` a quoted identifier (the quote doubled inside when `escape_quote`), `text(())` the text."""
    e = L.e
    L.obj("tokens", [("parts", ("list", "str")), ("started", "bool")], getters=False)

    def sep():
        return L.if_(L.inner("started"), L.push(L.inner("parts"), L.s(" ")))

    def mark(text):
        return L.if_(L.not_(L.eq(text, L.s(""))), e.mb.set(L.inner("started"), L.true()))

    L.method("tokens", "s", "str", None, lambda: [sep(), L.push(L.inner("parts"), e.v("arg")), mark(e.v("arg"))])

    def quoted():
        if escape_quote:
            return L.call("str_replace", e.tup(e.v("arg"), L.s(quote), L.s(quote + quote)))
        return e.v("arg")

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
            e.mb.set(L.inner("started"), L.true()),
        ],
    )
    L.method("tokens", "text", "()", "str", lambda: [L.ret(L.join(L.inner("parts"), ""))])
    L.func(
        "tokens_new",
        "()",
        "tokens",
        lambda: [L.ret(L.new("tokens", p("parts", L.new_list("str")), p("started", L.false())))],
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
    e = L.e
    L.obj("errs", [("messages", ("list", "str"))])
    L.method(
        "errs",
        "err",
        ("tup", ("list", "str"), "str"),
        None,
        lambda: [L.push(L.inner("messages"), L.cat(L.join(L.a(0), "/"), " -- ", L.a(1)))],
    )
    L.func("errs_new", "()", "errs", lambda: [L.ret(L.new("errs", p("messages", L.new_list("str"))))])
    L.func(
        "path_push",
        ("tup", ("list", "str"), "str"),
        ("list", "str"),
        lambda: [
            e.let("out", L.new_list("str")),
            L.each(L.a(0), "x", L.push(e.v("out"), e.v("x"))),
            L.push(e.v("out"), L.a(1)),
            L.ret(e.v("out")),
        ],
    )


def sorted_put(L, list_, item, key_of):
    """Statements putting `item` into the list `list_` kept in `str_lt` order of `key_of(x)` (a string expr), replacing
    an element with the same key (a `BTreeMap` insert)."""
    e = L.e
    n = L.label("sp")
    return e.seq(
        e.let(n + "k", key_of(item)),
        e.let(n + "it", item),
        L.cell(n + "found", L.false()),
        L.range_(
            L.len_(list_),
            n + "i",
            L.if_(
                L.eq(key_of(L.get(list_, e.v(n + "i"))), e.v(n + "k")),
                L.lset(list_, e.v(n + "i"), e.v(n + "it")),
                L.cset(n + "found", L.true()),
            ),
        ),
        L.if_(
            L.not_(L.cv(n + "found")),
            L.push(list_, e.v(n + "it")),
            L.cell(n + "j", L.sub(L.len_(list_), L.int_(1))),
            e.mb.labeled(
                n + "b",
                e.mb.loop(
                    e.seq(
                        L.if_(L.not_(L.lt(L.int_(0), L.cv(n + "j"))), e.mb.return_label(n + "b")),
                        e.let(n + "prev", L.get(list_, L.sub(L.cv(n + "j"), L.int_(1)))),
                        L.if_(
                            L.not_(L.call("str_lt", e.tup(e.v(n + "k"), key_of(e.v(n + "prev"))))),
                            e.mb.return_label(n + "b"),
                        ),
                        L.lset(list_, L.cv(n + "j"), e.v(n + "prev")),
                        L.lset(list_, L.sub(L.cv(n + "j"), L.int_(1)), e.v(n + "it")),
                        L.cset(n + "j", L.sub(L.cv(n + "j"), L.int_(1))),
                    )
                ),
            ),
        ),
    )


def _scan(L, list_, key_of, key, hit, miss):
    """The first element `x` of `list_` whose `key_of(x)` is `key` as `hit(x)`, else `miss`."""
    e = L.e
    n = L.label("sc")
    return e.mb.labeled(
        n,
        e.seq(
            e.let(n + "k", key),
            L.each(
                list_, n + "x", L.if_(L.eq(key_of(e.v(n + "x")), e.v(n + "k")), e.mb.return_to(n, hit(e.v(n + "x"))))
            ),
            e.mb.return_to(n, miss),
        ),
    )


def find(L, list_, key_of, key, spec):
    """The option of the first element of `list_` whose `key_of(x)` is `key` (`spec` the element type)."""
    return _scan(L, list_, key_of, key, lambda x: L.some(spec, x), L.none(spec))


def contains(L, list_, key_of, key):
    return _scan(L, list_, key_of, key, lambda x: L.true(), L.false())


def module(e, name, quote, escape_quote, declares, exports):
    """A good-ormning library module: the set `name` with the shared string, text-format, tokens (identifiers quoted
    by `quote`, see `tokens_obj`) and error helpers, then each of `declares(L)`; it returns `exports(L)`."""
    L = Lib(e, name)
    str_funcs(L)
    str_debug_func(L)
    textfmt.declare(L)
    tokens_obj(L, quote, escape_quote)
    errs_obj(L)
    for declare in declares:
        declare(L)
    top = L.emit()
    top.append(e.ret(exports(L)))
    return top
