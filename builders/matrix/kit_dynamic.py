"""The matrix kit of the dynamic target (the builtin target `lower` blocks run on): a case's checks run in a
block evaluated when the module compiles, and a failed check panics, failing the build."""

from . import keys

TARGET = "dynamic"

# `at build` runs the checks (they run as the module compiles).
RUN = "build"

TYPES = {
    "int": ["byte", "short", "int", "long"],
    "uint": ["ubyte", "ushort", "uint", "ulong"],
    "float": ["float", "double"],
}

BITS = {
    "byte": 8,
    "short": 16,
    "int": 32,
    "long": 64,
    "ubyte": 8,
    "ushort": 16,
    "uint": 32,
    "ulong": 64,
    "float": 32,
    "double": 64,
}

# Resources the test's processes hold alone (`at test`).
EXCLUSIVE = []

EXCLUSIONS = {}

CHECK_EXCLUSIONS = {}

GAPS = {}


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

    def __init__(self, e, where, decls, params=None):
        self.e = e
        self.where = where
        self.decls = decls
        self.params = params or {}

    def _b(self, name):
        """The block's binding `name`."""
        return self.e.lower(self.e.v(name)) if self.where == INNER else self.e.v(name)

    def ty(self, name):
        return self.e.mb.builtin("types", name)

    def bool_t(self):
        return self.e.mb.types_bool()

    def matrix(self):
        return self._b("matrix") if self.where != TOP else self.e.v("matrix")

    def fn(self, key):
        if self.where == TOP:
            return self.e.fld(self.e.v("defs"), "fn_" + key)
        func = self.e.fld(self.e.v("fb_" + key), "func")
        return self.e.lower(func) if self.where == INNER else func

    def decl(self, key):
        d = self.decls[key]
        e = self.e
        if d.kind == "option":
            ((_, ty),) = d.members
            return e.call(e.mb.types_option(), ty(self))
        if self.where == TOP:
            return e.fld(e.v("defs"), "decl_" + key)
        if d.kind == "struct":
            return self._b("rt_" + key)
        if d.kind == "union":
            variants = [(name, self._b("uv_" + key + "_" + str(i))) for i, (name, _) in enumerate(d.members)]
            return keys.rec_of(e, [("type", e.fld(self._b("ub_" + key), "type")), *variants], self.where == INNER)
        if d.kind == "iface":
            return e.fld(self._b("ib_" + key), "type")
        if d.kind == "impl":
            return e.rec(e.p("new", e.fld(self._b("ob_" + key), "new")))
        raise AssertionError(d.kind)

    def decl_type(self, key):
        d = self.decls[key]
        if d.kind in ("struct", "option", "iface"):
            return self.decl(key)
        assert self.where != TOP, "checks don't name declared types"
        prefix = {"union": "ub_", "impl": "ob_"}[d.kind]
        return self.e.fld(self._b(prefix + key), "type")

    def param(self, name):
        return self.params[name]

    def fail(self, index, message):
        return self.e.mb.panic(self.e.s("matrix: " + message))


def _decl(e, out, decl, body, decls):
    """The block's statements defining `decl`'s builders (an option needs none; a struct is declared already)."""
    key = decl.key
    if decl.kind == "struct":
        out.append(e.call_m(e.v("rb_" + key), "impl", keys.rec_of(e, [(name, ty(body)) for name, ty in decl.members])))
    elif decl.kind == "union":
        out.append(e.let("ub_" + key, e.call(e.fld(e.v("d"), "union"), e.tup())))
        for i, (name, ty) in enumerate(decl.members):
            payload = e.tup() if ty is None else ty(body)
            out.append(
                e.let(
                    "uv_" + key + "_" + str(i),
                    e.call(
                        e.fld(e.v("ub_" + key), "variant"),
                        e.rec(e.p("tag", keys.key_expr(e, name)), e.p("type_ref", payload)),
                    ),
                )
            )
    elif decl.kind == "iface":
        out.append(e.let("ib_" + key, e.call_m0(e.v("d"), "interface")))
        out.append(e.interface_impl(e.v("ib_" + key), False))
        for name, ty in decl.members:
            out.append(
                e.call_m(
                    e.v("ib_" + key),
                    "func",
                    e.rec(e.p("name", e.s(name)), e.p("arg", e.tup()), e.p("ret", e.mb.opt_some_type(ty(body)))),
                )
            )
    elif decl.kind == "impl":
        out.append(e.let("ob_" + key, e.def_object(e.v("d"), key)))
        out.append(e.object_impl(e.v("ob_" + key), decl.inner(body)))
        inner = Body(e, INNER, decls, {"inner": e.v("inner")})
        methods = [(name, call(inner)) for name, call in decl.members]
        out.append(e.impl_interface(e.v("ob_" + key), body.decl_type(decl.iface), *methods))


def program(e, matrix_file, decls, fns, stmts):
    """The root: the case's declared types and functions defined in a block (a function's body is an expression:
    its value is the return value; it takes its parameter, or its parameters as a tuple), then the checks
    `stmts(body)`, run as the module compiles."""
    by_key = {d.key: d for d in decls}
    top = [e.let("matrix", e.import_local("matrix", matrix_file))]
    if decls or fns:
        blk = [e.let("matrix", e.import_local("matrix", matrix_file)), e.let("d", e.define())]
        block = Body(e, BLOCK, by_key)
        # Every struct is declared first, so any declaration can name it.
        for decl in decls:
            if decl.kind == "struct":
                blk.append(e.let("rb_" + decl.key, e.call_m(e.v("d"), "record", e.s(decl.key))))
                blk.append(e.let("rt_" + decl.key, e.fld(e.v("rb_" + decl.key), "type")))
        for decl in decls:
            _decl(e, blk, decl, block, by_key)
        for fn in fns:
            blk.append(e.let("fb_" + fn.key, e.def_func(e.v("d"), fn.key)))
        for fn in fns:
            types = [ty(block) for _, ty in fn.params]
            if len(fn.params) == 1:
                arg = types[0]
                params = {fn.params[0][0]: e.v("arg")}
            else:
                arg = e.tup(*types)
                params = {name: e.mb.field(e.v("arg"), e.n(i)) for i, (name, _) in enumerate(fn.params)}
            ret = e.mb.opt_none_type() if fn.ret is None else e.mb.opt_some_type(fn.ret(block))
            code = fn.call(Body(e, INNER, by_key, params))
            blk.append(e.func_impl(e.v("fb_" + fn.key), arg, ret, e.mb.opt_none_type(), e.stage(code)))
        blk.append(e.finish(e.v("d")))
        exported = [e.p("fn_" + fn.key, e.fld(e.v("fb_" + fn.key), "func")) for fn in fns]
        exported += [e.p("decl_" + d.key, block.decl(d.key)) for d in decls if d.kind != "option"]
        blk.append(e.ret(e.rec(*exported)))
        top.append(e.let("defs", e.lower(e.seq(*blk))))
    top.extend(stmts(Body(e, TOP, by_key)))
    return top
