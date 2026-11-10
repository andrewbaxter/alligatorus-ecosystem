"""The target functions of the inarybay crate's ported format and network tests (inarybay_formats_test.py,
inarybay_network_test.py): the crate's `quote!` closures as target functions in the generator's calling convention
(inarybay_dynamic.py), and the test modules' shared shape."""

from ..eco_mb import p
from ..target_mb import set_func
from . import inarybay_dynamic_test
from .iby import Lib


class Fns:
    """A test's target functions, defined in the setup block's own definition set (`d`), bound as `fn_<name>`
    (`qual` qualifies their names); `names` maps the names the schemas use to them."""

    def __init__(self, e, qual):
        self.e = e
        self.qual = qual
        self.L = Lib(e, qual, qual)
        self.stmts = []
        self.names = {}
        # functions over a schema's model types: declared with the others, implemented once the schema's graph
        # (`g_<schema>`) is built (`late`, by schema)
        self.decls = []
        self.late = {}

    def ctx_t(self):
        return self.e.fld(self.e.v("ibd"), "ctx", "type")

    def err_t(self):
        return self.e.fld(self.e.v("ibd"), "error", "type")

    def throw(self, detail):
        """In a body: the codec's error at the context's node and offset (`arg.ctx`)."""
        e = self.e
        ctx = e.fld(e.v("arg"), "ctx")
        off = e.if_else(
            e.fld(ctx, "writing"),
            e.call_m(e.call(e.mb.types_option(), e.mb.types_int()), "none", e.tup()),
            e.call_m(e.call(e.mb.types_option(), e.mb.types_int()), "some", e.fld(ctx, "offset")),
        )
        return e.mb.throw_(
            e.mb.as_(
                e.rec(
                    p("code", e.dstr("custom")),
                    p("node", e.fld(ctx, "node")),
                    p("offset", off),
                    p("detail", e.dstr(detail)),
                ),
                e.lower(self.err_t()),
            )
        )

    def func(self, name, arg_fields, ret, body_):
        e = self.e
        set_func(
            e, self.stmts, self.qual, "fn_" + name, e.rec(p("ctx", self.ctx_t()), *arg_fields), ret, body_, self.err_t()
        )
        self.names[name] = e.v("fn_" + name)

    def plain(self, name, arg_type, ret, body_):
        """A helper function the others call (lowered: `self.call`), not throwing."""
        set_func(self.e, self.stmts, self.qual, "fn_" + name, arg_type, ret, body_)

    def call(self, name, *args):
        """In a body: a call of the function `name` (several arguments are a tuple)."""
        return self.L.call("fn_" + name, *args)

    def late_func(self, schema, name, arg_fields, ret, body_):
        """`func` over the types of `schema`'s model (`arg_fields` may name `g_<schema>` and its handles)."""
        e = self.e
        self.decls.append(e.let("fn_" + name + "_b", e.def_func(e.v("d"), self.qual + ".fn_" + name)))
        self.decls.append(e.let("fn_" + name, e.fld(e.v("fn_" + name + "_b"), "func")))
        out = self.late.setdefault(schema, [])
        set_func(
            e, out, self.qual, "fn_" + name, e.rec(p("ctx", self.ctx_t()), *arg_fields), ret, body_, self.err_t(), False
        )
        self.names[name] = e.v("fn_" + name)


def test_module(e, fns, setup, cases):
    """A test module: the staged setup (`setup(e, fns)` -> (statements, mirrors)), then each case's statement."""
    blk, mirrors = setup(e, fns)
    top = [
        e.let("tmd", e.import_local("tmd", "themodel-dynamic.atz")),
        e.let("ibd", e.import_local("ibd", "inarybay-dynamic.atz")),
        e.let("k", e.lower(e.seq(*blk))),
    ]
    inarybay_dynamic_test.hex_fn(e, top)
    for c in cases(e, e.v("k"), mirrors):
        top.append(c.stmt())
    return top


def expected_log(e, fns, setup, cases):
    """The expected log of a test module: the lines the crate's assertions call for."""
    _, mirrors = setup(e, fns)
    lines = []
    for c in cases(e, e.v("k"), mirrors):
        lines += c.expected
    return "\n".join(lines) + "\n"
