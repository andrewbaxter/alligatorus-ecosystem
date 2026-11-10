"""Shorthands shared by the inarybay builders (inarybay.py, inarybay_plan.py, inarybay_dynamic.py): bodies of the
definition set's functions reach module bindings lowered, and these helpers lower them.

`Lib(e, qual)` wraps a builder for a module whose set is bound as `d` and whose records are bound as `<name>_r`,
unions as `<name>_u` with variant constructors `<name>v_<tag>`, functions as `<name>_b` (declared) / `<name>`.
"""

from ..eco_mb import p
from ..target_mb import _body_stmts, set_func


class Lib:
    def __init__(self, e, qual, panic_prefix):
        self.e = e
        self.qual = qual
        self.panic_prefix = panic_prefix
        # declared record type expressions made by `T`, by identity: a function taking one is given its argument
        # cast to it (an argument of a record type is an argument record, which cannot be bound or stored)
        self._record_types = {}

    # --- module level ---

    def record(self, top, name):
        e = self.e
        top.append(e.let(name + "_r", e.call_m(e.v("d"), "record", e.s(self.qual + " " + name))))

    def impl(self, top, name, *fields):
        e = self.e
        top.append(e.call_m(e.v(name + "_r"), "impl", e.rec(*fields)))

    def union(self, top, name):
        e = self.e
        top.append(e.let(name + "_u", e.call_m0(e.v("d"), "union")))
        top.append(e.let(name + "_t", e.fld(e.v(name + "_u"), "type")))

    def variant(self, top, union, tag, payload_record):
        """A variant of the union `union` carrying the declared record `payload_record`."""
        e = self.e
        top.append(
            e.let(
                union + "v_" + tag,
                e.call_m(
                    e.v(union + "_u"),
                    "variant",
                    e.rec(p("tag", e.s(tag)), p("type_ref", e.fld(e.v(payload_record + "_r"), "type"))),
                ),
            )
        )

    def declare(self, top, name):
        e = self.e
        top.append(e.let(name + "_b", e.def_func(e.v("d"), self.qual + "." + name)))
        top.append(e.let(name, e.fld(e.v(name + "_b"), "func")))

    def func(self, top, name, arg_type, ret, body_, exc=None):
        """A function of the set, declared ahead with `declare`."""
        e = self.e
        rec = self._record_types.get(id(arg_type))
        if rec is not None:
            body_ = e.seq(e.let("arg", e.mb.as_(e.v("arg"), self.rt(rec))), *_body_stmts(e, body_))
        set_func(e, top, self.qual, name, arg_type, ret, body_, exc, False)

    def T(self, name):
        """A declared record type, at the module level (signatures)."""
        out = self.e.fld(self.e.v(name + "_r"), "type")
        self._record_types[id(out)] = name
        return out

    def UT(self, name):
        """A union type, at the module level."""
        return self.e.v(name + "_t")

    # --- in bodies ---

    def rt(self, name):
        return self.e.lower(self.e.fld(self.e.v(name + "_r"), "type"))

    def ut(self, name):
        return self.e.lower(self.UT(name))

    def mk(self, name, *fields):
        return self.e.mb.as_(self.e.rec(*fields), self.rt(name))

    def uv(self, union, tag, payload):
        """A value of the union `union`, variant `tag` over the payload record value."""
        e = self.e
        return e.mb.as_(e.call(e.lower(e.v(union + "v_" + tag)), payload), self.ut(union))

    def fn(self, name):
        return self.e.lower(self.e.v(name))

    def call(self, name, *args):
        e = self.e
        if len(args) == 0:
            return e.call(self.fn(name), e.tup())
        return e.call(self.fn(name), args[0] if len(args) == 1 else e.tup(*args))

    def opt_t(self, type_):
        return self.e.call(self.e.mb.types_option(), type_)

    def some(self, type_, value):
        return self.e.call_m(self.opt_t(type_), "some", value)

    def none(self, type_):
        return self.e.call_m(self.opt_t(type_), "none", self.e.tup())

    def list_t(self, type_):
        return self.e.list_type(type_)

    def new_list(self, type_, *elems):
        return self.e.call_m(self.e.list_type(type_), "new", self.e.tup(*elems))

    def get(self, list_, i):
        return self.e.call_m(list_, "get", i)

    def first(self, list_):
        return self.get(list_, self.e.int_of(0))

    def set_at(self, list_, i, value):
        return self.e.call_m(list_, "set", self.e.tup(i, value))

    def length(self, list_):
        return self.e.fld(list_, "len")

    def empty(self, list_):
        return self.e.eq(self.length(list_), self.e.int_of(0))

    def nonempty(self, list_):
        return self.e.mb.operator_gt(self.length(list_), self.e.int_of(0))

    def nth(self, tup, i):
        return self.e.mb.field(tup, self.e.n(i))

    def arg(self, *fields):
        return self.e.fld(self.e.v("arg"), *fields)

    def argn(self, i):
        return self.nth(self.e.v("arg"), i)

    def panic(self, *parts):
        e = self.e
        return e.mb.panic(e.cat(e.s(self.panic_prefix + ": "), *parts))

    def unwrap(self, opt, *what):
        e = self.e
        return e.match_of(opt, "__uw", None, p("some", e.v("__uw")), p("none", self.panic(*what)))

    def true(self):
        return self.e.mb.as_(self.e.b(True), self.e.mb.types_bool())

    def false(self):
        return self.e.mb.as_(self.e.b(False), self.e.mb.types_bool())

    def and_(self, a, b):
        e = self.e
        return e.if_else(a, b, self.false())

    def or_(self, a, b):
        e = self.e
        return e.if_else(a, self.true(), b)

    def same(self, a, b):
        """Two graph values (records with a `uid`) are the same one."""
        return self.e.eq(self.e.fld(a, "uid"), self.e.fld(b, "uid"))

    def uniq(self):
        return self.e.call(self.e.eval_builtin("fresh_unique"), self.e.tup())

    def block(self, label, *stmts):
        """A block yielding a value: `stmts` then the value (the last element); for an `if` or `match` arm, where a
        sequence ending in a value yields nothing."""
        e = self.e
        return e.mb.labeled(label, e.seq(*stmts[:-1], e.mb.return_to(label, stmts[-1])))

    def while_(self, label, cond, *stmts):
        """A loop running `stmts` while `cond` holds (`label` its block, unique in the body)."""
        e = self.e
        return e.mb.labeled(label, e.mb.loop(e.seq(e.if_only(e.not_(cond), e.mb.return_label(label)), *stmts)))

    def for_range(self, label, var, n, *stmts):
        """`var` from 0 below `n` (an int)."""
        e = self.e
        return e.seq(
            e.let(var, e.int_of(0)),
            self.while_(label, e.mb.operator_lt(e.v(var), n), *stmts, e.incr(e.v(var))),
        )

    def any_(self, label, list_, bind, cond):
        """Statements (to splice: a binding is local to its sequence) binding `label` (a bool cell record `{v}`) to
        whether some element satisfies `cond`; read the result as `fld(v(label), "v")`."""
        e = self.e
        return [
            e.let(label, e.rec(p("v", self.false()))),
            e.foreach(list_, bind, e.if_only(cond, e.mb.set(e.fld(e.v(label), "v"), self.true()))),
        ]

    def int_t(self):
        return self.e.mb.types_int()

    def long_t(self):
        return self.e.mb.types_long()

    def bool_t(self):
        return self.e.mb.types_bool()

    def str_t(self):
        return self.e.mb.types_string()

    def ubyte_t(self):
        return self.e.mb.builtin("types", "ubyte")

    def ubytes_t(self):
        return self.e.list_type(self.ubyte_t())

    def unique_t(self):
        return self.e.mb.types_unique()
