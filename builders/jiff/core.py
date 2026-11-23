"""jiff-core-<area>.atz: the logic of the jiff port, belonging to no target, a module per area (`file_of`).

Every export is a const function, one per function of the spec (spec.py) but the kit functions (whose bodies the
kits write), named as the function (a function with a body per i128 representation has one per representation,
`<name>__<repr>`): called from inside a target function body with a record of ops (values of the caller's target),
it stages the function's body
in the caller's context. The ops (`ops(f)`):

    t_<prim>        the target's type for each abstract prim (i8 i16 i32 i64 bool) and kit type (text sink)
    s_<struct>      each struct's type: a record literal cast to it constructs one
    n_<enum>        each enum: `{type, <variant>...}`, a constructor per variant (taking `()`)
    o_<ty>          each option (`spec.option`): the target's option of `ty`, with the constructors `some(v)` and
                    `none(())`; read with `match` on `some` and `none`
    l_<ty>          each list (`spec.list_`, dynamic-only areas): the list type of `ty` (`new`, `push`, `len`, `get`,
                    `set`: Ctx's `list_*`)
    e               the error union: `{type, <variant>...}`, a constructor per variant (one without a payload
                    takes `()`)
    r_<ty>          each result union: `{type, ok, err}`
    f_<callee>      each function the body calls (a fallible one returns its result union)
    k_<hex>         each text constant the body uses (`Ctx.text_k`: its UTF-8 bytes in hex), the kit's `text` of it
    <param>         the function's parameters

The staged code is an expression whose value is the function's: a block (labeled `fn`) ending every path with a return
of the function's value: a fallible function's is its result union (`ok` with the value; `err` with an error, which a
call of a fallible function also returns as soon as the callee yields one). An owned parameter (one owning something,
spec.owns, not borrowed) is moved into a local of the block first (`Ctx.param_lets`), so each path leaving the block moves
or drops it there: the parameter itself lives past the block, where paths moving it in some branches and not others
would join. Only the matrix's standard forms are used, so the staged code works on every target."""

from ..json.json import ops_module
from ..target_mb import graft, int_const
from ..eco_mb import SourceBuilder
from . import spec


def file_of(area):
    """The core module of the area `area` (spec.AREAS): its functions' const functions (a module per area: one
    definition set holding every function's would outgrow a generated class's source location table)."""
    return "jiff-core-" + area + ".atz"


# The label of a body's block: a body's value is the function's, and a return leaves it.
FN_LABEL = "fn"


def _all_ops(f):
    return (
        ["t_" + prim for prim in spec.PRIMS + spec.KIT_TYPES]
        + ["s_" + s.name for s in spec.STRUCTS]
        + ["n_" + n.name for n in spec.ENUMS]
        + ["o_" + ty for ty in spec.OPTIONS]
        + ["ot_" + ty for ty in spec.OPTIONS]
        + ["l_" + ty for ty in spec.LISTS]
        + ["e"]
        + [spec.result_name(ty) for ty in spec.results()]
        + ["f_" + callee for callee in f.calls]
        + ["rt_" + spec.ref_inner(ty) for _, ty in f.params if spec.is_ref(ty)]
        + [name for name, _ in f.params]
    )


_OPS = {}

# The prefix of a text constant's op (`Ctx.text_k`): `k_` and the text's UTF-8 bytes in hex.
TEXT_OP_PREFIX = "k_"


def text_op(value):
    return TEXT_OP_PREFIX + value.encode().hex()


def is_text_op(name):
    return name.startswith(TEXT_OP_PREFIX)


def text_of_op(name):
    """The text constant of the op `name` (`text_op`)."""
    assert is_text_op(name), name
    return bytes.fromhex(name[len(TEXT_OP_PREFIX) :]).decode()


# The expression variants reading a value (`Ctx.owned_value`)
_READS = {"scope_use", "graft", "field"}


def _param_local(param):
    """The local a body reads the parameter `param` through (Ctx.param_lets)."""
    return "__own_" + param


def _text_local(op):
    """The local a body binds the text constant of the op `op` to (Ctx.text_lets)."""
    return "__" + op


def text_ops():
    """The ops of every text constant any function's body uses (a kit makes each once where it needs to)."""
    out = set()
    for name, f, repr, _ in exports():
        out.update(n for n in ops(f, repr) if is_text_op(n))
    return sorted(out)


def export_name(f, repr):
    """The name of the const function staging `f`'s body for the i128 representation `repr` (spec.REPRS): the
    function's own name, or `<name>__<repr>` for one with a body per representation."""
    return f.name + "__" + repr if isinstance(f.gen, dict) else f.name


def ops(f, repr):
    """The ops of `f`'s const function for the representation `repr`, in order: those its body uses (found by
    generating the body once, in a builder of its own, recording the ops it reads), so a call passes and unpacks
    only those."""
    key = export_name(f, repr)
    if key not in _OPS:
        c = Ctx(SourceBuilder("jiff", None), f)
        spec.gens_of(f)[repr](c)
        c.param_lets()
        _OPS[key] = [name for name in _all_ops(f) if name in c.used] + sorted(n for n in c.used if is_text_op(n))
        unused = {"f_" + callee for callee in f.calls} - c.used
        assert not unused, (f.name, "declares calls it doesn't make", sorted(unused))
    return _OPS[key]


def exports():
    """(export name, f, repr, gen) of every const function: one per function, or one per representation of a
    function with a body per representation."""
    out = []
    for f in spec.FNS:
        if spec.is_kit_fn(f):
            continue
        if isinstance(f.gen, dict):
            out.extend((export_name(f, r), f, r, f.gen[r]) for r in spec.REPRS)
        else:
            out.append((f.name, f, spec.REPRS[0], f.gen))
    return out


class Ctx:
    """What a body generator writes with: the function `f`'s ops and the matrix's standard forms. Every value is an
    expression of the staged code."""

    def __init__(self, builder, f):
        self.builder = builder
        self.module_builder = builder.module_builder
        self.f = f
        self._n = 0
        # the ops the body has read
        self.used = set()
        # the parameters read through locals (`param_lets`: the owned ones, moved; the borrowed ones and the sink,
        # rebound), and those the body has read
        self.rebound = [n for n, t in f.params if spec.owns(t) or spec.is_ref(t) or t == "sink"]
        self.rebound_read = set()

    def fresh(self, prefix):
        self._n += 1
        return "__" + prefix + str(self._n)

    def op(self, name):
        self.used.add(name)
        return graft(self.builder, self.builder.use("op_" + name))

    # --- types and values ---

    def ty(self, ty):
        """The target type of the type reference `ty`."""
        if spec.is_option(ty):
            return self.op("ot_" + spec.option_inner(ty))
        if spec.is_enum(ty):
            return self.builder.field(self.op("n_" + ty), "type")
        if spec.is_ref(ty):
            return self.op("rt_" + spec.ref_inner(ty))
        return self.op(("t_" if spec.is_prim(ty) or spec.is_kit_type(ty) else "s_") + ty)

    def enum(self, name, variant, payload=None):
        """The enum `name`'s value `variant` (carrying `payload` when the variant has one)."""
        n = spec.enum_named(name)
        assert variant in n.variants, (name, variant)
        assert (payload is None) == (n.payloads[variant] is None), (name, variant)
        op = self.op("n_" + name)
        made = self.builder.call(self.builder.field(op, variant), self.builder.tuple() if payload is None else payload)
        return self.module_builder.as_(made, self.builder.field(self.op("n_" + name), "type"))

    def some(self, ty, value):
        """The option `ty` (`spec.option`'s reference) holding `value`."""
        return self.builder.call(self.builder.field(self.op("o_" + spec.option_inner(ty)), "some"), value)

    def none(self, ty):
        """The empty option `ty`."""
        return self.builder.call(
            self.builder.field(self.op("o_" + spec.option_inner(ty)), "none"), self.builder.tuple()
        )

    # --- lists (dynamic-only areas: spec.list_) ---

    def _list_op(self, ty):
        assert spec.kits_of_area(spec.area_of(self.f)) == spec.DYNAMIC_ONLY, (self.f.name, "a list outside dynamic")
        return self.op("l_" + ty)

    def list_new(self, ty):
        """An empty list of `ty` (a fresh one each evaluation)."""
        return self.builder.call_method(self._list_op(ty), "new", self.builder.tuple())

    def list_push(self, xs, value):
        """The statement appending `value` to the list `xs` (a reference: every holder sees it)."""
        return self.builder.push(xs, value)

    def list_len(self, xs):
        """The length of the list `xs` as an i64."""
        return self.wrap(self.builder.field(xs, "len"), "i64")

    def list_get(self, xs, i):
        """The element `i` (an int, within the list) of the list `xs`."""
        return self.builder.call_method(xs, "get", self.wrap(i, "i32"))

    def list_set(self, xs, i, value):
        """The statement replacing the element `i` (within the list) of `xs` with `value`."""
        return self.builder.call_method(xs, "set", self.builder.tuple(self.wrap(i, "i32"), value))

    def match(self, value, arms, bind=None):
        """`match value`: `arms` is (variant, expression) pairs, every variant's; `bind` names the payload."""
        return self.builder.match_of(value, bind or self.fresh("m"), None, *[self.builder.entry(v, x) for v, x in arms])

    def k(self, value, prim):
        """The constant `value` as the prim `prim` (a bool constant for "bool")."""
        if prim == "bool":
            return self.module_builder.as_(self.builder.boolean(value), self.ty("bool"))
        if prim == "f64":
            return self.module_builder.as_(self.builder.number(value), self.ty("f64"))
        return int_const(self.builder, value, lambda: self.ty(prim))

    def k8(self, value):
        return self.k(value, "i8")

    def k16(self, value):
        return self.k(value, "i16")

    def k32(self, value):
        return self.k(value, "i32")

    def k64(self, value):
        return self.k(value, "i64")

    def text_k(self, value):
        """The text constant `value` (a str: jiff's static strings, `"UTC"`), as the kit's `text`: the local the
        body binds it to once (`text_lets`; a kit's text is code making it, which can't be placed twice)."""
        name = text_op(value)
        self.used.add(name)
        return self.builder.use(_text_local(name))

    def text_lets(self):
        """The bindings of the text constants the body uses, each its op's value once (before the body)."""
        return [
            self.builder.let(_text_local(n), graft(self.builder, self.builder.use("op_" + n)))
            for n in sorted(self.used)
            if is_text_op(n)
        ]

    def param_lets(self):
        """The bindings of the read parameters' locals (before the body), each its parameter cast to its type: an
        owned one is moved into its local; a borrowed one (`ref_`) or the sink is rebound as a borrow of its declared
        type. The op of a parameter is one reference value, read where the body was staged: used as it is in several
        arms it would be consumed (its reservation ended) only on the paths that use it and stay reserved on the
        others (an arm leaving the function), so the owner's drop at the body end would refuse; a binding ends its
        borrow on every path and each use of it is a fresh reservation, consumed where it is used."""
        types = dict(self.f.params)
        return [
            self.builder.let(_param_local(n), self.module_builder.as_(self.op(n), self.ty(types[n])))
            for n in self.rebound
            if n in self.rebound_read
        ]

    def p(self, name):
        """The parameter `name` (a rebound one's local, `param_lets`)."""
        assert name in [n for n, _ in self.f.params], (self.f.name, name)
        if name in self.rebound:
            self.rebound_read.add(name)
            return self.builder.use(_param_local(name))
        return self.op(name)

    def v(self, name):
        return self.builder.use(name)

    def let(self, name, value):
        return self.builder.let(name, value)

    def set(self, place, value):
        return self.module_builder.set(place, value)

    def seq(self, *stmts):
        return self.builder.sequence(*stmts)

    def new(self, struct, **fields):
        """A value of the struct `struct` from its fields."""
        s = spec.struct_named(struct)
        assert sorted(fields) == sorted(n for n, _ in s.fields), (struct, sorted(fields))
        return self.module_builder.as_(
            self.builder.record(*[self.builder.entry(n, fields[n]) for n, _ in s.fields]), self.ty(struct)
        )

    def get(self, value, *fields):
        return self.builder.field(value, *fields)

    def wrap(self, value, prim):
        """`value` (an int) as the int prim `prim`, wrapping (identity where the target has one int type)."""
        return self.builder.call_method(value, "wrap", self.ty(prim))

    def to_float(self, value, prim="f64"):
        """`value` (an int) as the float prim `prim`, rounded to the nearest (Rust's `as f64`)."""
        return self.builder.call_method(value, "to_float", self.ty(prim))

    def trunc(self, value, prim):
        """The f64 `value` truncated toward zero as the int prim `prim`. The truncated value must fit `prim` (the
        targets differ outside it: Rust's saturating `as` is written as range checks before the conversion)."""
        return self.builder.call_method(value, "trunc", self.ty(prim))

    # --- operators ---

    def add(self, a, b):
        return self.module_builder.operator_add(a, b)

    def sub(self, a, b):
        return self.module_builder.operator_sub(a, b)

    def mul(self, a, b):
        return self.module_builder.operator_mul(a, b)

    def div(self, a, b):
        """Integer division truncating toward zero (Rust's `/`)."""
        return self.module_builder.operator_div(a, b)

    def rem(self, a, b):
        """The remainder of truncating division (Rust's `%`)."""
        return self.module_builder.operator_mod(a, b)

    def neg(self, a):
        return self.module_builder.operator_neg(a)

    def eq(self, a, b):
        return self.builder.equal(a, b)

    def ne(self, a, b):
        return self.module_builder.operator_ne(a, b)

    def lt(self, a, b):
        return self.module_builder.operator_lt(a, b)

    def le(self, a, b):
        return self.module_builder.operator_le(a, b)

    def gt(self, a, b):
        return self.module_builder.operator_gt(a, b)

    def ge(self, a, b):
        return self.module_builder.operator_ge(a, b)

    def and_(self, a, b):
        return self.module_builder.operator_and(a, b)

    def or_(self, a, b):
        return self.module_builder.operator_or(a, b)

    def not_(self, a):
        return self.builder.not_(a)

    def xor(self, a, b):
        return self.module_builder.operator_xor(a, b)

    def shr(self, a, b):
        return self.module_builder.operator_shr(a, b)

    def shl(self, a, b):
        return self.module_builder.operator_shl(a, b)

    # --- control ---

    def if_(self, cond, then, else_=None):
        if else_ is None:
            return self.builder.if_only(cond, then)
        return self.builder.if_else(cond, then, else_)

    def loop(self, label, *stmts):
        return self.module_builder.labeled(label, self.module_builder.loop(self.builder.sequence(*stmts)))

    def brk(self, label):
        return self.module_builder.return_label(label)

    def block(self, label, *stmts):
        """A labeled block whose statements yield its value with `yield_(label, value)`."""
        return self.module_builder.labeled(label, self.builder.sequence(*stmts))

    def yield_(self, label, value):
        return self.module_builder.return_to(label, value)

    # --- functions ---

    def call(self, name, *args):
        """A call of the function `name` (one of `f.calls`): a fallible one's error is returned at once, its value
        is the call's."""
        assert name in self.f.calls, (self.f.name, name)
        callee = spec.fn_named(name)
        assert len(args) == len(callee.params), (name, len(args))
        call = self.builder.call(self.op("f_" + name), args[0] if len(args) == 1 else self.builder.tuple(*args))
        if not callee.fallible:
            return call
        assert self.f.fallible, (self.f.name, "calls the fallible", name)
        v = self.fresh("r")
        return self.builder.match_of(
            call,
            v,
            None,
            self.builder.entry("ok", self.owned_value(self.builder.use(v), callee.ret)),
            self.builder.entry("err", self._leave(self._result("err", self.builder.use(v)))),
        )

    def _result(self, variant, value):
        r = self.op(spec.result_name(self.f.ret))
        return self.module_builder.as_(
            self.builder.call(self.builder.field(r, variant), value), self.builder.field(r, "type")
        )

    def _leave(self, value):
        """Leaves the body (the block labeled `fn`) with the function's value `value`."""
        return self.module_builder.return_to(FN_LABEL, value)

    def ret(self, value):
        """Returns the function's value (`ok` of it for a fallible function), cast when it owns something (the
        block's type is its first return's: `owned_value`)."""
        if self.f.fallible:
            return self._leave(self._result("ok", value))
        return self._leave(self.owned_value(value, self.f.ret))

    def owned_value(self, value, ty):
        """`value` (of the type reference `ty`) cast to its type when it owns something and is a read (of a binding,
        a payload's, a parameter or a field): such a read is a reference to it, and a block's, match's or if's type is
        its first arm's. A made value (a call's, a constructor's) is its type already."""
        if spec.owns(ty) and next(iter(value["variant"])) in _READS:
            return self.module_builder.as_(value, self.ty(ty))
        return value

    def error(self, variant, payload=None):
        """An error value of the variant `variant`."""
        v = spec.error_named(variant)
        assert (payload is None) == (v.payload is None), variant
        err = self.op("e")
        made = self.builder.call(self.builder.field(err, variant), self.builder.tuple() if payload is None else payload)
        return self.module_builder.as_(made, self.builder.field(err, "type"))

    def fail(self, variant, payload=None):
        """Returns the error of the variant `variant` (the function is fallible)."""
        assert self.f.fallible, self.f.name
        return self._leave(self._result("err", self.error(variant, payload)))

    def fail_bounds(self, bound):
        return self.fail("bounds", self.enum(spec.BOUND_ENUM, bound))

    def in_bounds(self, value, bound):
        """`value()` (a thunk making an expression without effects, an i64) lies within the bound `bound`."""
        b = spec.BOUND[bound]
        return self.and_(self.ge(value(), self.k(b.min, "i64")), self.le(value(), self.k(b.max, "i64")))

    def check(self, name, bound):
        """Fails with the bound `bound` unless the i64 local `name` lies within it."""
        return self.if_(self.not_(self.in_bounds(lambda: self.v(name), bound)), self.fail_bounds(bound))


def module(builder, area):
    def code(f, gen):
        def made():
            c = Ctx(builder, f)
            body = gen(c)
            lets = c.param_lets() + c.text_lets()
            return builder.module_builder.labeled(FN_LABEL, builder.sequence(*lets, body) if lets else body)

        return made

    entries = [(name, ops(f, repr), code(f, gen)) for name, f, repr, gen in exports() if spec.area_of(f) == area]
    return ops_module(builder, "jiff_" + area, entries)
