"""The matrix kit of the dynamic target (the builtin target `lower` blocks run on): a case's checks run in a
block evaluated when the module compiles, and a failed check panics, failing the build."""

from . import keys

# Where code is: the module's top (the checks; the definitions are the fields of `defs`), the block defining the
# declared types and functions (its own bindings), or a function or method body one stage below that block.
TOP = "top"
BLOCK = "block"
INNER = "inner"


class Body:
    """What code sees at `where`: `decls` are the DeclInsts by key, `params` a function's parameters (or a method's
    `inner`) as expressions. An option type is made where it is used (types.option can't leave the block); a struct
    (a declared record: `d.record(name)`, its fields given by `impl`, so it can be named before), union, interface
    or implementation is its builder's, defined once in the block."""

    def __init__(self, builder, where, decls, params=None):
        self.builder = builder
        self.where = where
        self.decls = decls
        self.params = params or {}

    def _b(self, name):
        """The block's binding `name`."""
        return self.builder.lower(self.builder.use(name)) if self.where == INNER else self.builder.use(name)

    def ty(self, name):
        return self.builder.module_builder.builtin("types", name)

    def bool_t(self):
        return self.builder.module_builder.types_bool()

    def matrix(self):
        return self._b("matrix") if self.where != TOP else self.builder.use("matrix")

    def fn(self, key):
        if self.where == TOP:
            return self.builder.field(self.builder.use("defs"), "fn_" + key)
        func = self.builder.field(self.builder.use("fb_" + key), "func")
        return self.builder.lower(func) if self.where == INNER else func

    def decl(self, key):
        d = self.decls[key]
        builder = self.builder
        if d.kind == "option":
            ((_, ty),) = d.members
            return builder.call(builder.module_builder.types_option(), ty(self))
        if self.where == TOP:
            return builder.field(builder.use("defs"), "decl_" + key)
        if d.kind == "struct":
            return self._b("rt_" + key)
        if d.kind == "union":
            variants = [(name, self._b("uv_" + key + "_" + str(i))) for i, (name, _) in enumerate(d.members)]
            return keys.rec_of(
                builder, [("type", builder.field(self._b("ub_" + key), "type")), *variants], self.where == INNER
            )
        if d.kind == "iface":
            return builder.field(self._b("ib_" + key), "type")
        if d.kind == "impl":
            return builder.record(builder.entry("new", builder.field(self._b("ob_" + key), "new")))
        raise AssertionError(d.kind)

    def decl_type(self, key):
        d = self.decls[key]
        if d.kind in ("struct", "option", "iface"):
            return self.decl(key)
        assert self.where != TOP, "checks don't name declared types"
        prefix = {"union": "ub_", "impl": "ob_"}[d.kind]
        return self.builder.field(self._b(prefix + key), "type")

    def param(self, name):
        return self.params[name]

    def fail(self, index, message):
        return self.builder.module_builder.panic(self.builder.string("matrix: " + message))


def _decl(builder, out, decl, body, decls):
    """The block's statements defining `decl`'s builders (an option needs none; a struct is declared already)."""
    key = decl.key
    if decl.kind == "struct":
        out.append(
            builder.call_method(
                builder.use("rb_" + key), "impl", keys.rec_of(builder, [(name, ty(body)) for name, ty in decl.members])
            )
        )
    elif decl.kind == "union":
        out.append(builder.let("ub_" + key, builder.call(builder.field(builder.use("d"), "union"), builder.tuple())))
        for i, (name, ty) in enumerate(decl.members):
            payload = builder.tuple() if ty is None else ty(body)
            out.append(
                builder.let(
                    "uv_" + key + "_" + str(i),
                    builder.call(
                        builder.field(builder.use("ub_" + key), "variant"),
                        builder.record(
                            builder.entry("tag", keys.key_expr(builder, name)), builder.entry("type_ref", payload)
                        ),
                    ),
                )
            )
    elif decl.kind == "iface":
        out.append(builder.let("ib_" + key, builder.call_method_no_argument(builder.use("d"), "interface")))
        out.append(builder.interface_implementation(builder.use("ib_" + key), False))
        for name, ty in decl.members:
            out.append(
                builder.call_method(
                    builder.use("ib_" + key),
                    "func",
                    builder.record(
                        builder.entry("name", builder.string(name)),
                        builder.entry("arg", builder.tuple()),
                        builder.entry("ret", builder.module_builder.option_some_type(ty(body))),
                        builder.entry("exception_type", builder.module_builder.option_none_type()),
                    ),
                )
            )
    elif decl.kind == "impl":
        out.append(builder.let("ob_" + key, builder.define_object(builder.use("d"), key)))
        out.append(builder.object_implementation(builder.use("ob_" + key), decl.inner(body)))
        inner = Body(builder, INNER, decls, {"inner": builder.use("inner")})
        methods = [(name, call(inner)) for name, call in decl.members]
        out.append(builder.implement_interface(builder.use("ob_" + key), body.decl_type(decl.iface), *methods))


def program(builder, matrix_file, decls, fns, stmts):
    """The root: the case's declared types and functions defined in a block (a function's body is an expression:
    its value is the return value; it takes its parameter, or its parameters as a tuple), then the checks
    `stmts(body)`, run as the module compiles."""
    by_key = {d.key: d for d in decls}
    top = [builder.let("matrix", builder.import_local("matrix", matrix_file))]
    if decls or fns:
        blk = [builder.let("matrix", builder.import_local("matrix", matrix_file)), builder.let("d", builder.define())]
        block = Body(builder, BLOCK, by_key)
        # Every struct is declared first, so any declaration can name it.
        for decl in decls:
            if decl.kind == "struct":
                blk.append(
                    builder.let(
                        "rb_" + decl.key, builder.call_method(builder.use("d"), "record", builder.string(decl.key))
                    )
                )
                blk.append(builder.let("rt_" + decl.key, builder.field(builder.use("rb_" + decl.key), "type")))
        for decl in decls:
            _decl(builder, blk, decl, block, by_key)
        for fn in fns:
            blk.append(builder.let("fb_" + fn.key, builder.define_function(builder.use("d"), fn.key)))
        for fn in fns:
            types = [ty(block) for _, ty in fn.params]
            if len(fn.params) == 1:
                arg = types[0]
                params = {fn.params[0][0]: builder.use("arg")}
            else:
                arg = builder.tuple(*types)
                params = {
                    name: builder.module_builder.field(builder.use("arg"), builder.number(i))
                    for i, (name, _) in enumerate(fn.params)
                }
            ret = (
                builder.module_builder.option_none_type()
                if fn.ret is None
                else builder.module_builder.option_some_type(fn.ret(block))
            )
            code = fn.call(Body(builder, INNER, by_key, params))
            blk.append(
                builder.function_implementation(
                    builder.use("fb_" + fn.key),
                    arg,
                    ret,
                    builder.module_builder.option_none_type(),
                    builder.stage(code),
                )
            )
        blk.append(builder.finish(builder.use("d")))
        exported = [builder.entry("fn_" + fn.key, builder.field(builder.use("fb_" + fn.key), "func")) for fn in fns]
        exported += [builder.entry("decl_" + d.key, block.decl(d.key)) for d in decls if d.kind != "option"]
        blk.append(builder.return_(builder.record(*exported)))
        top.append(builder.let("defs", builder.lower(builder.sequence(*blk))))
    top.extend(stmts(Body(builder, TOP, by_key)))
    return top
