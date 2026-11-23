"""The target functions of the inarybay crate's ported format and network tests (inarybay_formats_test.py,
inarybay_network_test.py): the crate's `quote!` closures as target functions in the generator's calling convention
(inarybay_dynamic.py), and the test modules' shared shape."""

from ..eco_mb import entry
from ..target_mb import set_function
from . import inarybay_dynamic_test
from .iby import Library


class Fns:
    """A test's target functions, defined in the setup block's own definition set (`d`), bound as `fn_<name>`
    (`qual` qualifies their names); `names` maps the names the schemas use to them."""

    def __init__(self, builder, qual):
        self.builder = builder
        self.qual = qual
        self.library = Library(builder, qual, qual)
        self.stmts = []
        self.names = {}
        # functions over a schema's model types: declared with the others, implemented once the schema's graph
        # (`g_<schema>`) is built (`late`, by schema)
        self.decls = []
        self.late = {}

    def ctx_t(self):
        return self.builder.field(self.builder.use("ibd"), "ctx", "type")

    def err_t(self):
        return self.builder.field(self.builder.use("ibd"), "error", "type")

    def throw(self, detail):
        """In a body: the codec's `custom` error at the context's node and offset (`arg.ctx`)."""
        builder = self.builder
        ctx = builder.field(builder.use("arg"), "ctx")
        off = builder.if_else(
            builder.field(ctx, "writing"),
            builder.call_method(
                builder.call(builder.module_builder.types_option(), builder.module_builder.types_int()),
                "none",
                builder.tuple(),
            ),
            builder.call_method(
                builder.call(builder.module_builder.types_option(), builder.module_builder.types_int()),
                "some",
                builder.field(ctx, "offset"),
            ),
        )
        return builder.module_builder.throw_(
            builder.call(
                builder.lower(builder.field(builder.use("ibd"), "error", "custom")),
                builder.record(
                    entry("node", builder.field(ctx, "node")),
                    entry("offset", off),
                    entry("detail", builder.string_constant(detail)),
                ),
            )
        )

    def func(self, name, arg_fields, ret, body_):
        builder = self.builder
        set_function(
            builder,
            self.stmts,
            self.qual,
            "fn_" + name,
            builder.record(entry("ctx", self.ctx_t()), *arg_fields),
            ret,
            body_,
            self.err_t(),
        )
        self.names[name] = builder.use("fn_" + name)

    def plain(self, name, arg_type, ret, body_):
        """A helper function the others call (lowered: `self.call`), not throwing."""
        set_function(self.builder, self.stmts, self.qual, "fn_" + name, arg_type, ret, body_)

    def call(self, name, *args):
        """In a body: a call of the function `name` (several arguments are a tuple)."""
        return self.library.call("fn_" + name, *args)

    def late_func(self, schema, name, arg_fields, ret, body_):
        """`func` over the types of `schema`'s model (`arg_fields` may name `g_<schema>` and its handles)."""
        builder = self.builder
        self.decls.append(
            builder.let("fn_" + name + "_b", builder.define_function(builder.use("d"), self.qual + ".fn_" + name))
        )
        self.decls.append(builder.let("fn_" + name, builder.field(builder.use("fn_" + name + "_b"), "func")))
        out = self.late.setdefault(schema, [])
        set_function(
            builder,
            out,
            self.qual,
            "fn_" + name,
            builder.record(entry("ctx", self.ctx_t()), *arg_fields),
            ret,
            body_,
            self.err_t(),
            False,
        )
        self.names[name] = builder.use("fn_" + name)


def test_module(builder, fns, setup, cases):
    """A test module: the staged setup (`setup(e, fns)` -> (statements, mirrors)), then each case's statement."""
    blk, mirrors = setup(builder, fns)
    top = [
        builder.let("tmd", builder.import_local("tmd", "themodel-dynamic.atz")),
        builder.let("ibd", builder.import_local("ibd", "inarybay-dynamic.atz")),
        builder.let("k", builder.lower(builder.sequence(*blk))),
    ]
    inarybay_dynamic_test.hex_fn(builder, top)
    for c in cases(builder, builder.use("k"), mirrors):
        top.append(c.stmt())
    return top


def expected_log(builder, fns, setup, cases):
    """The expected log of a test module: the lines the crate's assertions call for."""
    _, mirrors = setup(builder, fns)
    lines = []
    for c in cases(builder, builder.use("k"), mirrors):
        lines += c.expected
    return "\n".join(lines) + "\n"
