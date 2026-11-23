"""The node functions of the inarybay crate's ported format and network tests on the llvm target
(inarybay_llvm_formats_test.py, inarybay_llvm_network_test.py): the crate's `quote!` closures as staged bodies
(constant `types.expr` values the test's setup module binds as `fn_<name>`: the schema's `value`-typed function
fields hold them where the dynamic layer holds function values), in inarybay-llvm.atz's calling convention (a
node's function takes one record of code values, `{ctx, inputs, context}` reading, `{ctx, value, context}` writing,
`{ctx, context}` deriving or computing, `{ctx, inputs}` checking, and yields the code of its result:
inarybay_llvm.py).

A function's body is a snippet (staged llvm code the generator evaluates in the generated reader's or writer's
context, with the argument record's fields bound under their names in a scope nested in its own:
inarybay_llvm_nodes `_fn_lets`), so it inlines where the generated code calls it and throws the codec's `custom`
error (`llvm.throw` of `ibl.error.type`) straight out of the enclosing generated function. `LlvmFns` collects the
declarations (the `fn_<name>` bodies and the C strings of the failure details); `names` maps the names the schemas
use to the bodies lowered into the setup body (iby_mirror.Mirror's `fns`). Snippet helpers: `U(name)` a setup module
binding (one lowering: the body is staged at the module), `T(prim)` the llvm type `t_<prim>`, `n(x, prim)` a typed
literal, `arg(field)` an argument record field (a scope use of its binding: the value, not its code again),
`wrap(x, prim)` an int conversion, `valued(label, *stmts)` a block yielding its last element, `throw(detail)` the
custom error at the node's position (`ctx`)."""

from ..eco_mb import p
from .iby_snip import up

# The argument record's fields by the mode a node's function runs in (inarybay_llvm.py); every one also holds
# `bytes_new` (`LlvmFns.new_bytes`); a custom node's `types`, `ctors` and `lists` too (`LlvmFns.model_type`, `make`,
# `list_new`).
READ = ["ctx", "inputs", "context", "types", "ctors", "lists"]
WRITE = ["ctx", "value", "context", "types", "ctors", "lists"]
DERIVE = ["ctx", "context"]
CHECK = ["ctx", "inputs", "context"]
COMPUTE = ["ctx", "context"]


class LlvmFns:
    def __init__(self, e, qual):
        self.e = e
        self.qual = qual
        self.decls = []
        self.names = {}
        self._details = {}

    # --- in snippets ---

    def U(self, name):
        """In a body: the module binding `name` (a body is staged inside the setup function: two lowerings)."""
        return up(self.e, self.e.v(name))

    def T(self, prim):
        return self.U("t_" + prim)

    def n(self, x, prim):
        return self.e.mb.as_(self.e.n(x), self.T(prim))

    def true(self):
        return self.e.mb.as_(self.e.b(True), self.T("i1"))

    def false(self):
        return self.e.mb.as_(self.e.b(False), self.T("i1"))

    def arg(self, field):
        """In a body: the field of the argument record, bound under its name in the generator's nested scope where the
        body is evaluated (inarybay_llvm_nodes `_fn_lets`): a plain scope use."""
        return self.e.v(field)

    def wrap(self, x, prim):
        return self.e.call(self.e.fld(x, "wrap"), self.T(prim))

    def new_bytes(self):
        """In a body: a new owned byte vec (the argument record's `bytes_new`)."""
        e = self.e
        return e.call(self.arg("bytes_new"), e.tup())

    def list_new(self, port):
        """In a custom node's body: a new owned vec of the list-typed port `port` of the node (`output` the value's;
        the argument record's `lists`)."""
        e = self.e
        return e.call(e.fld(self.arg("lists"), port), e.tup())

    def model_type(self, name):
        """In a custom node's body: the llvm type of the model's named type `name` (the argument record's `types`)."""
        return self.e.fld(self.arg("types"), name)

    def make(self, union, variant, payload):
        """In a custom node's body: the union value of the model union `union`'s variant `variant` over `payload`
        (the argument record's `ctors`; `()` for a variant carrying nothing), typed by the union."""
        e = self.e
        return e.mb.as_(e.call(e.fld(self.arg("ctors"), union, variant), payload), self.model_type(union))

    def valued(self, label, *stmts):
        e = self.e
        return e.mb.labeled(label, e.seq(*stmts[:-1], e.mb.return_to(label, stmts[-1])))

    def loop(self):
        """The llvm infinite loop value (a `foreach` over it runs until a labeled return leaves it)."""
        return up(self.e, self.e.fld(self.e.v("llvm"), "loop"))

    def while_(self, label, cond, *stmts):
        e = self.e
        return e.mb.labeled(
            label, e.foreach(self.loop(), "_", e.seq(e.if_only(e.not_(cond), e.mb.return_label(label)), *stmts))
        )

    def and_(self, x, y):
        return self.e.if_else(x, y, self.false())

    def or_(self, x, y):
        return self.e.if_else(x, self.true(), y)

    def throw(self, detail):
        """The codec's `custom` error with the detail text, at the node and offset of the function's `ctx`."""
        e = self.e
        if detail not in self._details:
            name = f"s_detail_{len(self._details)}"
            self._details[detail] = name
            self.decls.append(
                e.let(
                    name,
                    e.call(e.fld(e.v("llvm"), "cstr_dep"), e.rec(p("name", e.s(name)), p("text", e.s(detail)))),
                )
            )
        text = e.mb.field(e.call(self.U(self._details[detail]), e.tup()), e.n(0))
        payload = e.mb.as_(e.rec(p("detail", text)), self.U("ekp_custom"))
        err = e.mb.as_(
            e.rec(
                p("kind", e.call(self.U("ek_custom"), payload)),
                p("node", e.fld(self.arg("ctx"), "node")),
                p("offset", e.fld(self.arg("ctx"), "offset")),
            ),
            self.U("err_t"),
        )
        return e.call(up(e, e.fld(e.v("llvm"), "throw")), err)

    # --- module level ---

    def func(self, name, fields, expr):
        """The function `name`: a staged body (a constant `types.expr`, a host value the schema holds like the dynamic
        layer's function values) whose result is the snippet `expr` (a statement for a function yielding nothing)
        over the argument record's `fields`, read by `arg` as plain names: the generator binds them in a nested scope
        and evaluates the body there (inarybay_llvm_nodes `node_fn`). The body is staged where the schema uses it
        (inside the setup function: a module-level constant lowered in would resolve the names at the module).
        Module references in it (`U`) are two lowerings. The value is the constant expression a `stage` in a constant
        function's body yields (the schema's `value` fields hold host values; `node_fn` casts it to `types.expr`)."""
        self.names[name] = self.e.stage(expr)
