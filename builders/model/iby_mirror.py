"""A mirror of the inarybay crate's schema-building API for porting its test schemas: a schema is written in Python
the way the crate's build scripts write it (`s.scope(...)`, `serial.fixed_range(...)`, `connect(a, b)`, objects
and enums named by type name) and run twice. The first run infers every port's type as the crate does (a net's
type is fixed by its first connection, an object field or a variant takes the type of what it is connected to)
and records the model the crate would generate: each object's fields and each enum's variants with their types.
The second run emits the statements: the themodel.atz model first (handles `h_<Name>`, fields `f_<Name>_<field>`,
variants `v_<Name>_<Variant>`), then the inarybay.atz calls building the schema (`ib` bound).

Types are tuples: ("bytes", n) a fixed byte array, ("bits", n) a bit field, ("int", signed, bits), ("bool",),
("float", bits), ("string",), ("vec",) a byte list, ("list", t), ("option", t), ("named", name). Values for a
model (`value(...)`) are Python values: ints, bools, floats, `bytes`, `str`, lists, `Some(x)`/`None` for options,
`Rec(name, **fields)`, `Var(union, variant, payload)`.
"""

import itertools

from ..eco_mb import p

RUST_INTS = {f"{s}{b}": ("int", s == "i", b) for s in "ui" for b in [8, 16, 32, 64]}


def rust_type(text):
    """A Rust type (as the crate's schemas write it in `quote!`) as a mirror type."""
    t_ = text.replace(" ", "")
    if t_ in RUST_INTS:
        return RUST_INTS[t_]
    if t_ == "bool":
        return ("bool",)
    if t_ in ("f32", "f64"):
        return ("float", int(t_[1:]))
    if t_ == "String":
        return ("string",)
    if t_ == "Vec<u8>":
        return ("vec",)
    if t_.startswith("Vec<") and t_.endswith(">"):
        return ("list", rust_type(t_[4:-1]))
    if t_.startswith("Option<") and t_.endswith(">"):
        return ("option", rust_type(t_[7:-1]))
    if t_.startswith("[u8;") and t_.endswith("]"):
        return ("bytes", int(t_[4:-1]))
    if t_.isidentifier():
        return ("named", t_)
    raise ValueError(text)


def width(bits):
    for w in [8, 16, 32, 64]:
        if bits <= w:
            return w
    raise ValueError(bits)


def data_of(t_):
    """The model type a value of a mirror type has (a fixed byte array is bytes, a bit field its unsigned int)."""
    if t_[0] == "bytes":
        return ("vec",)
    if t_[0] == "bits":
        return ("int", False, width(t_[1]))
    return t_


class Some:
    def __init__(self, value):
        self.value = value


class Rec:
    def __init__(self, name, **fields):
        self.name = name
        self.fields = fields


class Var:
    def __init__(self, union, variant, payload=None):
        self.union = union
        self.variant = variant
        self.payload = payload


class Net:
    def __init__(self):
        self.type = None
        self.ports = []


class Port:
    def __init__(self, m, expr_fn, input_, cons=("any",), type_=None, derive=None, name=""):
        self.m = m
        self.expr_fn = expr_fn
        self.input = input_
        self.cons = cons
        self.derive = derive
        self.name = name
        self.net = Net()
        self.net.ports.append(self)
        if type_ is not None:
            self.net.type = type_

    def expr(self):
        return self.expr_fn()

    def type(self):
        if self.net.type is not None:
            return self.net.type
        if self.derive is not None:
            return self.derive()
        return None


def _accepts(cons, t_):
    if cons[0] == "any":
        return True
    if cons[0] == "any_int":
        return t_[0] == "int"
    if cons[0] == "bytes_or_bits":
        return t_[0] in ("bytes", "bits")
    return cons[1] == t_


class Mirror:
    """One schema (`name` its label, the prefix of its emitted bindings)."""

    def __init__(self, e, name, fns=None, big=None):
        self.e = e
        self.name = name
        self.fns = fns or {}
        # the byte order of the ints `uint`/`sint`/`int_fields` make (a format has one): None for a schema that
        # names it per node
        self.big = big
        self.emitting = False
        self.ids = itertools.count()
        self.records = {}
        self.unions = {}
        self.objs = []
        self.enums = []
        self.blk = []
        self.scopes = []
        # the schema the nodes are made in: `<name>_s`, or `<name>_<suffix>_s` during a suffixed build of `run_multi`
        self.schema_var = f"{name}_s"

    # --- bindings ---

    def var(self, prefix):
        return f"{self.name}_{prefix}{next(self.ids)}"

    def let(self, prefix, expr):
        """Emits `expr` bound to a fresh name (second run), returning the name."""
        v = self.var(prefix)
        if self.emitting:
            self.blk.append(self.e.let(v, expr))
        return v

    def stmt(self, expr):
        if self.emitting:
            self.blk.append(expr)

    def ib(self, name, *args):
        e = self.e
        f = e.fld(e.v("ib"), name)
        if len(args) == 1:
            return e.call(f, args[0])
        return e.call(f, e.tup(*args))

    def h(self, name):
        return self.e.v(f"{self.name}_h_{name}")

    def ref(self, t_):
        """The themodel ref of a mirror type."""
        e = self.e
        r = lambda n, *a: e.call(e.fld(e.v("tm"), "ref", n), a[0] if a else e.tup())  # noqa: E731
        t_ = data_of(t_)
        if t_[0] == "vec":
            return r("bytes")
        if t_[0] == "int":
            return r("int", e.rec(p("signed", e.b(t_[1])), p("bits", e.int_of(t_[2]))))
        if t_[0] == "bool":
            return r("bool")
        if t_[0] == "float":
            return r("float", e.rec(p("bits", e.int_of(t_[1]))))
        if t_[0] == "string":
            return r("string")
        if t_[0] == "list":
            return r("list", self.ref(t_[1]))
        if t_[0] == "option":
            return r("option", self.ref(t_[1]))
        if t_[0] == "named":
            return r("named", self.h(t_[1]))
        raise ValueError(t_)

    # --- running ---

    def run(self, build):
        """Runs `build(self)` twice; yields the statements (the model, then the schema bound as `<name>_s`)."""
        head, rest = run_parts(self, build)
        return head + rest

    def reset(self, emitting):
        self.emitting = emitting
        self.ids = itertools.count()
        self.objs = []
        self.enums = []
        self.scopes = []
        self.blk = []
        return self

    def _bind_schema(self):
        self.blk.append(self.e.let(self.schema_var, self.ib("schema", self.e.tup())))

    def _emit_model(self):
        e = self.e
        mv = f"{self.name}_m"
        self.blk.append(e.let(mv, e.call(e.fld(e.v("tm"), "model", "new"), e.tup())))
        for name in list(self.records) + list(self.unions):
            self.blk.append(
                e.let(
                    f"{self.name}_h_{name}",
                    e.call_m(e.v(mv), "declare", e.rec(p("name", e.s(name)), p("description", e.s("")))),
                )
            )
        for name, fields in self.records.items():
            self.blk.append(e.call_m(self.h(name), "struct", e.tup()))
            for f, t_ in fields:
                if t_ is None:
                    raise ValueError(f"{self.name}: field {name}.{f} has no type")
                self.blk.append(
                    e.let(
                        f"{self.name}_f_{name}_{f}",
                        e.call_m(
                            self.h(name),
                            "field",
                            e.rec(p("name", e.s(f)), p("description", e.s("")), p("type", self.ref(t_))),
                        ),
                    )
                )
        for name, variants in self.unions.items():
            self.blk.append(e.call_m(self.h(name), "union", e.tup()))
            opt_ref = e.call(e.mb.types_option(), e.fld(e.v("tm"), "ref", "type"))
            for vname, t_ in variants:
                payload = e.call_m(opt_ref, "none", e.tup()) if t_ is None else e.call_m(opt_ref, "some", self.ref(t_))
                self.blk.append(
                    e.let(
                        f"{self.name}_v_{name}_{vname}",
                        e.call_m(
                            self.h(name),
                            "variant",
                            e.rec(p("name", e.s(vname)), p("description", e.s("")), p("payload", payload)),
                        ),
                    )
                )
        self.blk.append(e.call_m(e.v(mv), "finish", e.tup()))

    # --- the crate's API ---

    def scope(self, id_, prefix="", read=True, write=True):
        e = self.e
        v = self.let(
            "sc",
            self.ib(
                "scope",
                e.rec(
                    p("schema", e.v(self.schema_var)),
                    p("id", e.s(id_)),
                    p("prefix", e.s(prefix)),
                    p("read", e.b(read)),
                    p("write", e.b(write)),
                ),
            ),
        )
        s = Scope(self, v)
        self.scopes.append((prefix, s))
        return s

    def procedure(self, id_):
        e = self.e
        v = self.let("pr", self.ib("procedure", e.rec(p("schema", e.v(self.schema_var)), p("id", e.s(id_)))))
        return Scope(self, v, procedure=True)

    def connect(self, a, b):
        if a.input == b.input:
            raise ValueError(f"connect {a.name} {b.name}: same direction")
        out, inp = (b, a) if a.input else (a, b)
        to, ti = out.type(), inp.type()
        if to is not None and ti is not None:
            if to != ti:
                raise ValueError(f"{self.name}: type mismatch {out.name} {to} / {inp.name} {ti}")
            t_ = to
        elif to is not None:
            if not _accepts(inp.cons, to):
                raise ValueError(f"{self.name}: {inp.name} does not accept {to}")
            t_ = to
        elif ti is not None:
            if not _accepts(out.cons, ti):
                raise ValueError(f"{self.name}: {out.name} does not accept {ti}")
            t_ = ti
        else:
            raise ValueError(f"{self.name}: neither {out.name} nor {inp.name} has a type")
        if out.net is not inp.net:
            net = Net()
            net.type = t_
            net.ports = out.net.ports + inp.net.ports
            for port in net.ports:
                port.net = net
        self.stmt(self.ib("connect", out.expr(), inp.expr()))

    def fn(self, name):
        """A target function of the test module, by name."""
        return self.fns[name]

    # --- fixed-width ints in the schema's byte order ---

    def _int_port(self, scope, id_, nbytes, signed):
        if self.big is None:
            raise ValueError(f"{self.name}: no byte order")
        i = scope.int(id_, "big" if self.big else "little", signed)
        self.connect(scope.serial().fixed_range(f"{id_}_bytes", nbytes).port(), i.input())
        return i.output()

    def uint(self, scope, id_, nbytes):
        """An unsigned int of the next `nbytes` bytes (the range node `<id_>_bytes`): its output port."""
        return self._int_port(scope, id_, nbytes, False)

    def sint(self, scope, id_, nbytes):
        """A signed int of the next `nbytes` bytes: its output port."""
        return self._int_port(scope, id_, nbytes, True)

    def int_fields(self, scope, obj, specs, prefix):
        """Int fields of `obj` read in order: (name, bytes) unsigned or (name, bytes, True) signed; node ids are
        `<prefix>_<name>` (unique among the scopes sharing values: an enum's variants)."""
        for spec in specs:
            name, nbytes = spec[0], spec[1]
            self.connect(self._int_port(scope, f"{prefix}_{name}", nbytes, len(spec) > 2), obj.field(name))


def _pf(m, var, field):
    return lambda: m.e.fld(m.e.v(var), field)


class Node:
    def __init__(self, m, var):
        self.m = m
        self.var = var

    def port(self, field, input_, cons=("any",), type_=None, derive=None):
        return Port(self.m, _pf(self.m, self.var, field), input_, cons, type_, derive, name=f"{self.var}.{field}")


class Custom(Node):
    def __init__(self, m, var, out_type=None, context_only=False):
        super().__init__(m, var)
        self.context_only = context_only
        self._output = None if out_type is None else self.port("output", False, type_=out_type)
        self.inputs = []

    def output(self):
        return self._output

    def _add(self, fn_name, name, type_=None):
        m, e = self.m, self.m.e
        args = [p("node", e.fld(e.v(self.var), "node")), p("name", e.s(name))]
        if type_ is not None:
            args.append(p("type", m.ref(type_)))
        v = m.let("in", m.ib(fn_name, e.rec(*args)))
        port = Port(m, lambda: e.v(v), True, ("any",) if type_ is None else ("exact", type_), name=f"{self.var}.{name}")
        self.inputs.append(port)
        return port

    def input(self, name):
        return self._add("input", name)

    def input_typed(self, name, type_):
        return self._add("input_typed", name, type_)

    def context(self, name):
        return self._add("context", name)


class Obj(Node):
    def __init__(self, m, var, type_name):
        super().__init__(m, var)
        self.type_name = type_name
        self.fields = {}
        self.order = []
        self._output = self.port("output", False, type_=("named", type_name))

    def output(self):
        return self._output

    def field(self, name):
        m, e = self.m, self.m.e
        if m.emitting:
            v = m.let(
                "fp",
                m.ib(
                    "field",
                    e.rec(
                        p("obj", e.fld(e.v(self.var), "node")), p("field", e.v(f"{m.name}_f_{self.type_name}_{name}"))
                    ),
                ),
            )
            port = Port(m, lambda: e.v(v), True, name=f"{self.var}.{name}")
            known = dict(m.records[self.type_name])[name]
            port.net.type = known
        else:
            m.let("fp", None)
            port = Port(m, lambda: None, True, name=f"{self.var}.{name}")
        self.fields[name] = port
        self.order.append(name)
        return port


class Enum(Node):
    def __init__(self, m, var, scope, type_name):
        super().__init__(m, var)
        self.scope = scope
        self.type_name = type_name
        self._tag = self.port("tag", True)
        self._output = self.port("output", False, type_=("named", type_name))
        self.variants = []
        self.default_ = None

    def tag(self):
        return self._tag

    def output(self):
        return self._output

    def _tag_value(self, value):
        """A tag literal as a constv (`tag_int`, `tag_bool`, `tag_str`, `tag_bytes`)."""
        return tag_value(self.m, value)

    def variant(self, id_, name, tag):
        m, e = self.m, self.m.e
        v = m.let(
            "vs",
            m.ib(
                "variant",
                e.rec(
                    p("enum_", e.fld(e.v(self.var), "node")),
                    p("id", e.s(id_)),
                    p("variant", e.v(f"{m.name}_v_{self.type_name}_{name}") if m.emitting else e.tup()),
                    p("tag", self._tag_value(tag)),
                ),
            ),
        )
        s = Scope(m, v, parent=self.scope)
        self.variants.append((name, s))
        return s

    def variant_unit(self, name, tag):
        m, e = self.m, self.m.e
        m.stmt(
            m.ib(
                "variant_unit",
                e.rec(
                    p("enum_", e.fld(e.v(self.var), "node")),
                    p("variant", e.v(f"{m.name}_v_{self.type_name}_{name}") if m.emitting else e.tup()),
                    p("tag", self._tag_value(tag)),
                ),
            )
        )
        self.variants.append((name, None))

    def default(self, id_, name):
        m, e = self.m, self.m.e
        tt = self._tag.type()
        v = m.let(
            "dv",
            m.ib(
                "default",
                e.rec(
                    p("enum_", e.fld(e.v(self.var), "node")),
                    p("id", e.s(id_)),
                    p("variant", e.v(f"{m.name}_v_{self.type_name}_{name}") if m.emitting else e.tup()),
                ),
            ),
        )
        s = Scope(m, f"{v}__scope", parent=self.scope, expr=lambda: e.fld(e.v(v), "scope"))
        dummy = Port(m, _pf(m, v, "tag"), False, type_=tt, name=f"{v}.tag")
        self.default_ = (name, s)
        return s, Custom1(dummy)

    def variant_types(self):
        out = [(name, None if s is None else s.root_type()) for name, s in self.variants]
        if self.default_ is not None:
            out.append((self.default_[0], self.default_[1].root_type()))
        return out


class Custom1:
    """A node with just an output (the crate's NodeEnumDummy)."""

    def __init__(self, port):
        self._port = port

    def output(self):
        return self._port


def tag_value(m, value):
    e = m.e
    if isinstance(value, bool):
        return m.ib("tag_bool", e.b(value))
    if isinstance(value, int):
        return m.ib("tag_int", e.mb.as_(e.n(value), e.mb.types_long()))
    if isinstance(value, str):
        return m.ib("tag_str", e.s(value))
    if isinstance(value, (bytes, bytearray)):
        ub = e.mb.builtin("types", "ubyte")
        return m.ib("tag_bytes", e.list_new(ub, *[e.mb.as_(e.n(b), ub) for b in value]))
    raise ValueError(value)


class Scope:
    def __init__(self, m, var, parent=None, procedure=False, expr=None):
        self.m = m
        self.var = var
        self.parent = parent
        self.procedure = procedure
        self.root = None
        self._expr = expr

    def expr(self):
        return self._expr() if self._expr is not None else self.m.e.v(self.var)

    def root_type(self):
        return None if self.root is None else self.root.type()

    def serial(self):
        return Serial(self)

    def _sid(self, id_, *more):
        e = self.m.e
        return e.rec(p("scope", self.expr()), p("id", e.s(id_)), *more)

    def param(self, name, type_text):
        m, e = self.m, self.m.e
        t_ = rust_type(type_text)
        v = m.let("pa", m.ib("param", e.rec(p("scope", self.expr()), p("name", e.s(name)), p("type", m.ref(t_)))))
        return Port(m, lambda: e.v(v), False, type_=t_, name=f"param {name}")

    def int(self, id_, endian, signed):
        m, e = self.m, self.m.e
        v = m.let("int", m.ib("int", self._sid(id_, p("big", e.b(endian == "big")), p("signed", e.b(signed)))))
        n = Node(m, v)
        inp = n.port("input", True, ("bytes_or_bits",))

        def out_type():
            t_ = inp.type()
            if t_ is None:
                return None
            bits = t_[1] * 8 if t_[0] == "bytes" else t_[1]
            return ("int", signed, width(bits))

        out = n.port("output", False, ("any_int",), derive=out_type)
        n.input = lambda: inp
        n.output = lambda: out
        return n

    def _named(self, fn_name, id_, type_name):
        """A node of `fn_name` over the model type `type_name` (its handle once emitting)."""
        m = self.m
        return m.let(fn_name, m.ib(fn_name, self._sid(id_, p("type", m.h(type_name) if m.emitting else m.e.tup()))))

    def object(self, id_, type_name):
        m = self.m
        o = Obj(m, self._named("object", id_, type_name), type_name)
        m.objs.append(o)
        return o

    def rust_root(self, port):
        m, e = self.m, self.m.e
        root_in = Port(m, lambda: None, True, name=f"{self.var} root")
        # the root node's input takes the port's type (as `root` connects them)
        root_in.net = port.net
        port.net.ports.append(root_in)
        self.root = port
        m.stmt(m.ib("root", e.rec(p("scope", self.expr()), p("port", port.expr()))))

    def _typed_custom(self, fn_name, id_, type_text, fns, context_only=False):
        """A custom-like node of `fn_name` over the Rust type `type_text`, its functions `fns` ((field, name))."""
        m = self.m
        fields = [p("type", m.ref(rust_type(type_text)))] + [p(f, m.fn(name)) for f, name in fns]
        v = m.let(fn_name, m.ib(fn_name, self._sid(id_, *fields)))
        return Custom(m, v, rust_type(type_text), context_only=context_only)

    def custom(self, id_, type_text, read, write):
        return self._typed_custom("custom", id_, type_text, [("read", read), ("write", write)])

    def derive(self, id_, type_text, code):
        return self._typed_custom("derive", id_, type_text, [("code", code)], context_only=True)

    def check(self, id_, code):
        m = self.m
        v = m.let("ch", m.ib("check", self._sid(id_, p("code", m.fn(code)))))
        return Custom(m, v)

    def computed(self, id_, check, compute):
        m = self.m
        v = m.let("cm", m.ib("computed", self._sid(id_, p("check", m.fn(check)), p("compute", m.fn(compute)))))
        return Custom(m, v)

    def assert_eq(self, id_, a, b):
        m = self.m
        m.let("ae", m.ib("assert_eq", self._sid(id_, p("a", a.expr()), p("b", b.expr()))))

    def _over(self, fn_name, id_, serial, out_type, *more):
        m = self.m
        v = m.let(fn_name, m.ib(fn_name, self._sid(id_, p("serial", serial.expr()), *more)))
        inp = Port(m, lambda: None, True)
        m_connect_types(serial, inp)
        return Custom1(Node(m, v).port("output", False, type_=out_type))

    def bool(self, id_, serial):
        return self._over("bool", id_, serial, ("bool",))

    def float(self, id_, serial, endian):
        t_ = serial.type()
        if t_ not in (("bytes", 4), ("bytes", 8)):
            raise ValueError(f"float over {t_}")
        return self._over("float", id_, serial, ("float", t_[1] * 8), p("big", self.m.e.b(endian == "big")))

    def string_utf8(self, id_, serial):
        return self._over("string_utf8", id_, serial, ("string",))

    def const_(self, id_, serial, value):
        m = self.m
        m.let("co", m.ib("const_", self._sid(id_, p("serial", serial.expr()), p("value", tag_value(m, value)))))
        m_connect_types(serial, Port(m, lambda: None, True))


def m_connect_types(out, inp):
    """Type inference for a connection a convenience constructor makes inside the library."""
    t_ = out.type()
    if t_ is None:
        raise ValueError(f"{out.name} has no type yet")
    if inp.net is not out.net:
        out.net.ports.append(inp)
        inp.net = out.net
        out.net.type = t_


class Range:
    def __init__(self, scope, var, n, cursor=None, msb=False):
        self.scope = scope
        self.m = scope.m
        self.var = var
        self.n = n
        self.cursor = [0] if cursor is None else cursor
        self.msb = msb

    def _sub_type(self, start, nbytes, bits):
        if bits == 0 and start % 8 == 0:
            return ("bytes", nbytes)
        return ("bits", nbytes * 8 + bits)

    def port(self):
        m, e = self.m, self.m.e
        v = m.let("rp", m.ib("range_port", e.v(self.var)))
        return Port(m, lambda: e.v(v), False, type_=("bytes", self.n), name=f"{self.var}.port")

    def msb_first(self):
        m, e = self.m, self.m.e
        v = m.let("rm", m.ib("range_msb_first", e.v(self.var)))
        return Range(self.scope, v, self.n, [self.cursor[0]], True)

    def sub(self, nbytes, bits):
        m, e = self.m, self.m.e
        start = self.cursor[0]
        self.cursor[0] += nbytes * 8 + bits
        v = m.let(
            "rs",
            m.ib(
                "range_sub", e.rec(p("range", e.v(self.var)), p("bytes", e.int_of(nbytes)), p("bits", e.int_of(bits)))
            ),
        )
        return Port(m, lambda: e.v(v), False, type_=self._sub_type(start, nbytes, bits), name=f"{self.var}.sub")

    def sub_at(self, start_bytes, start_bits, nbytes, bits):
        m, e = self.m, self.m.e
        v = m.let(
            "ra",
            m.ib(
                "range_sub_at",
                e.rec(
                    p("range", e.v(self.var)),
                    p("start_bytes", e.int_of(start_bytes)),
                    p("start_bits", e.int_of(start_bits)),
                    p("bytes", e.int_of(nbytes)),
                    p("bits", e.int_of(bits)),
                ),
            ),
        )
        return Port(
            m,
            lambda: e.v(v),
            False,
            type_=self._sub_type(start_bytes * 8 + start_bits, nbytes, bits),
            name=f"{self.var}.sub_at",
        )

    # a range's own port (the crate converts `Range` into the port over all of it in some calls)
    def expr(self):
        return self.port().expr()


class Serial:
    def __init__(self, scope):
        self.scope = scope
        self.m = scope.m

    def _sid(self, id_, *more):
        return self.scope._sid(id_, *more)

    def fixed_range(self, id_, n):
        m = self.m
        v = m.let("fr", m.ib("fixed_range", self._sid(id_, p("bytes", m.e.int_of(n)))))
        return Range(self.scope, v, n)

    def align(self, id_, shift, alignment):
        m = self.m
        m.stmt(m.ib("align", self._sid(id_, p("shift", m.e.int_of(shift)), p("alignment", m.e.int_of(alignment)))))

    def _bytes_node(self, fn_name, id_, *more, with_len=False):
        m = self.m
        v = m.let(fn_name, m.ib(fn_name, self._sid(id_, *more)))
        n = Node(m, v)
        out = n.port("output", False, type_=("vec",))
        n.output = lambda: out
        if with_len:
            ln = n.port("len", True, ("any_int",))
            n.len = lambda: ln
        return n

    def dynamic_bytes(self, id_):
        return self._bytes_node("dynamic_bytes", id_, with_len=True)

    def delimited_bytes(self, id_, delimiter):
        e = self.m.e
        ub = e.mb.builtin("types", "ubyte")
        return self._bytes_node(
            "delimited_bytes", id_, p("delimiter", e.list_new(ub, *[e.mb.as_(e.n(b), ub) for b in delimiter]))
        )

    def remaining_bytes(self, id_):
        return self._bytes_node("remaining_bytes", id_)

    def varint(self, id_, zigzag):
        m = self.m
        v = m.let("vi", m.ib("varint", self._sid(id_, p("zigzag", m.e.b(zigzag)))))
        n = Node(m, v)
        out = n.port("output", False, type_=("int", zigzag, 64))
        n.output = lambda: out
        return n

    def _nested(self, fn_name, id_, ports, out_wrap, *more):
        """A nesting node: `ports` (name, input, cons, type) of its record; the element scope; `out_wrap(t)` the
        output type over the element root's type."""
        m, e = self.m, self.m.e
        v = m.let(fn_name, m.ib(fn_name, self._sid(id_, *more)))
        n = Node(m, v)
        el = Scope(m, f"{v}__el", parent=self.scope, expr=lambda: e.fld(e.v(v), "element"))

        def out_type():
            rt = el.root_type()
            return None if rt is None else out_wrap(rt)

        out = n.port("output", False, derive=out_type)
        n.output = lambda: out
        for name, input_, cons, type_ in ports:
            port = n.port(name, input_, cons, type_)
            setattr(n, name, (lambda pp: lambda: pp)(port))
        return n, el

    def dynamic_array(self, id_):
        return self._nested("dynamic_array", id_, [("len", True, ("any_int",), None)], lambda t_: ("list", data_of(t_)))

    def fixed_array(self, id_, count):
        return self._nested(
            "fixed_array", id_, [], lambda t_: ("list", data_of(t_)), p("count", self.m.e.int_of(count))
        )

    def remaining_array(self, id_):
        return self._nested("remaining_array", id_, [], lambda t_: ("list", data_of(t_)))

    def array_until(self, id_):
        return self._nested(
            "array_until", id_, [("stop", True, ("exact", ("bool",)), None)], lambda t_: ("list", data_of(t_))
        )

    def captured(self, id_):
        return self._nested("captured", id_, [("bytes", False, ("any",), ("vec",))], lambda t_: t_)

    def at(self, id_):
        return self._nested("at", id_, [("pos", True, ("any_int",), None)], lambda t_: t_)

    def at_end(self, id_):
        return self._nested("at_end", id_, [("pos", True, ("any_int",), None)], lambda t_: t_)

    def scan_back(self, id_, signature, max_distance):
        e = self.m.e
        ub = e.mb.builtin("types", "ubyte")
        return self._nested(
            "scan_back",
            id_,
            [],
            lambda t_: t_,
            p("signature", e.list_new(ub, *[e.mb.as_(e.n(b), ub) for b in signature])),
            p("max_distance", e.mb.as_(e.n(max_distance), e.mb.types_long())),
        )

    def option(self, id_):
        return self._nested(
            "option", id_, [("present", True, ("exact", ("bool",)), None)], lambda t_: ("option", data_of(t_))
        )

    def sized(self, id_):
        return self._nested("sized", id_, [("len", True, ("any_int",), None)], lambda t_: t_)

    def enum_(self, id_, type_name):
        m = self.m
        en = Enum(m, self.scope._named("enum_", id_, type_name), self.scope, type_name)
        m.enums.append(en)
        return en

    def call(self, id_, procedure):
        m, e = self.m, self.m.e
        v = m.let("ca", m.ib("call", self._sid(id_, p("procedure", procedure.expr()))))
        n = Node(m, v)
        out = n.port("output", False, derive=procedure.root_type)
        n.output = lambda: out

        def param(name, type_=None):
            pv = m.let("cp", m.ib("call_param", e.rec(p("call", e.fld(e.v(v), "node")), p("name", e.s(name)))))
            return Port(m, lambda: e.v(pv), True, name=f"{v}.{name}")

        n.param = param
        return n

    def custom(self, id_, type_text, read, write):
        return self.scope._typed_custom("serial_custom", id_, type_text, [("read", read), ("write", write)])


def type_expr(m, k, t_):
    """The target type of a mirror type in the test module (`k` the staged setup's record: `t_<Name>`)."""
    e = m.e
    t_ = data_of(t_)
    names = {(s, b): ("" if not s else "") for s in [True, False] for b in [8]}
    del names
    if t_[0] == "int":
        base = {8: "byte", 16: "short", 32: "int", 64: "long"}[t_[2]]
        return e.mb.builtin("types", base if t_[1] else "u" + base)
    if t_[0] == "vec":
        return e.list_type(e.mb.builtin("types", "ubyte"))
    if t_[0] == "bool":
        return e.mb.types_bool()
    if t_[0] == "float":
        return e.types_float() if t_[1] == 32 else e.types_double()
    if t_[0] == "string":
        return e.mb.types_string()
    if t_[0] == "list":
        return e.list_type(type_expr(m, k, t_[1]))
    if t_[0] == "option":
        return e.call(e.mb.types_option(), type_expr(m, k, t_[1]))
    if t_[0] == "named":
        return e.fld(k, f"{m.name}_t_{t_[1]}")
    raise ValueError(t_)


def value(m, k, t_, v):
    """A value of the mirror type `t_` in the test module."""
    e = m.e
    t_ = data_of(t_)
    if t_[0] == "named":
        name = t_[1]
        if name in m.records:
            if not isinstance(v, Rec) or v.name != name:
                raise ValueError(f"{name} value expected, got {v}")
            fields = dict(m.records[name])
            if set(fields) != set(v.fields):
                raise ValueError(f"{name}: fields {sorted(fields)} vs {sorted(v.fields)}")
            return e.mb.as_(
                e.rec(*[p(f, value(m, k, ft, v.fields[f])) for f, ft in m.records[name]]), type_expr(m, k, t_)
            )
        variants = dict(m.unions[name])
        if not isinstance(v, Var) or v.union != name:
            raise ValueError(f"{name} variant expected, got {v}")
        pt = variants[v.variant]
        payload = e.tup() if pt is None else value(m, k, pt, v.payload)
        return e.call(
            e.fld(e.v("tmd"), "make"),
            e.tup(e.fld(k, "g_" + m.name), e.fld(k, f"{m.name}_v_{name}_{v.variant}"), payload),
        )
    if t_[0] == "int":
        return e.mb.as_(e.n(v), type_expr(m, k, t_))
    if t_[0] == "vec":
        ub = e.mb.builtin("types", "ubyte")
        return e.list_new(ub, *[e.mb.as_(e.n(b), ub) for b in v])
    if t_[0] == "bool":
        return e.mb.as_(e.b(v), e.mb.types_bool())
    if t_[0] == "float":
        return e.mb.as_(e.n(v), type_expr(m, k, t_))
    if t_[0] == "string":
        return e.s(v)
    if t_[0] == "list":
        return e.list_new(type_expr(m, k, t_[1]), *[value(m, k, t_[1], x) for x in v])
    if t_[0] == "option":
        ot = e.call(e.mb.types_option(), type_expr(m, k, t_[1]))
        if v is None:
            return e.call_m(ot, "none", e.tup())
        return e.call_m(ot, "some", value(m, k, t_[1], v.value))
    raise ValueError(t_)


def exports(m):
    """The setup record's entries for a mirror schema: its types and variant handles (and its graph and codec, bound
    by the caller as `g_<name>`/`c_<name>`)."""
    e = m.e
    out = []
    for name in m.records:
        out.append(p(f"{m.name}_t_{name}", e.call_m(e.v("g_" + m.name), "type", m.h(name))))
    for name, variants in m.unions.items():
        out.append(p(f"{m.name}_t_{name}", e.call_m(e.v("g_" + m.name), "type", m.h(name))))
        for vname, _ in variants:
            out.append(p(f"{m.name}_v_{name}_{vname}", e.v(f"{m.name}_v_{name}_{vname}")))
    return out


def root_type(m, prefix=""):
    """The root type of the top level scope with the prefix."""
    for pr, s in m.scopes:
        if pr == prefix:
            return s.root_type()
    raise KeyError(prefix)


def run_parts(m, build):
    """`m.run(build)` split: yields (the schema's binding and the model's statements, the schema's statements), so a
    caller may place statements needing the model's graph (target functions over its types) between them."""
    head, schemas = run_multi(m, [(None, build)])
    return head, schemas[None]


def run_multi(m, builds):
    """`builds`: (suffix, build) pairs, schemas sharing one model (a value one schema's custom node reads with
    another schema's generated functions must be of the one model). Every build runs once to infer the types, the
    model is emitted once (with the schema `<name>_s`, the one a build with the suffix None fills), then each build's
    statements are emitted, a suffixed build's with its own schema bound as `<name>_<suffix>_s`. Yields (the
    schema `<name>_s` and the model's statements, {suffix: the schema's statements}); `root_type` sees every build's
    scopes."""
    records, unions = {}, {}
    for _, build in builds:
        build(m.reset(False))
        for o in m.objs:
            records[o.type_name] = [(f, o.fields[f].type()) for f in o.order]
        for en in m.enums:
            unions.setdefault(en.type_name, en.variant_types())
    m.records, m.unions = records, unions
    m.reset(True)
    m._bind_schema()
    m._emit_model()
    head = m.blk
    out = {}
    scopes = []
    for suffix, build in builds:
        m.reset(True)
        if suffix is not None:
            m.schema_var = f"{m.name}_{suffix}_s"
            m._bind_schema()
        build(m)
        m.schema_var = f"{m.name}_s"
        out[suffix] = m.blk
        scopes += m.scopes
    m.scopes = scopes
    return head, out
