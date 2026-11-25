"""Shorthand builders over `Mb` shared by every ecosystem module."""

from .mb import Mb
from .registry import ARCH_OF, ARCH_X86_64, SYS_FILES, SYS_IMPORTERS, platform_of, resolve


def p(key, value):
    """Record pair: (key string, value expr)."""
    return (key, value)


class EcoMb:
    """Expression shorthands for the builders. `project` is the building module's project (registry.py), which
    `import_local` uses to place other modules, None for a builder outside the registry; `build` the build of the
    module (registry.py: an architecture, a target triple, or None for a module importing no llvm target), whose
    builds of other modules it imports. `arch` is the build's architecture (the llvm target's), `triple` the build
    when it is a triple (its platform layer is what `import_platform` imports), else None. `builder` is the building
    module's builder module (registry.py's name for it: what `SYS_IMPORTERS` admits to the sys-only modules), `name`
    its registered name (which platform layer of its triple an app runs on: registry.py `platform_of`).
    """

    def __init__(self, project, build, builder=None, name=None):
        self.project = project
        self.builder = builder
        self.name = name
        self.build = build
        self.triple = build if build in ARCH_OF else None
        self.arch = ARCH_OF.get(build, build)
        self.fn_sigs = {}
        # The result type of each host function by name, and of those that fail (`target_mb.fn_fails`).
        self.fn_ret_types = {}
        self.fail_types = {}
        self.mb = Mb()

    def v(self, name):
        return self.mb.scope_use(name)

    def s(self, value):
        return self.mb.str(value)

    def n(self, value):
        return self.mb.num(value)

    def b(self, value):
        return self.mb.bool(value)

    def int_of(self, value):
        return self.mb.as_(self.mb.num(value), self.mb.types_int())

    def let(self, name, value):
        return self.mb.bind(name, value)

    def fld(self, base, *keys):
        expr = base
        for key in keys:
            expr = self.mb.field(expr, self.mb.str(key))
        return expr

    def call(self, func, arg):
        return self.mb.call(func, arg)

    def pipe(self, self_, func, arg):
        return self.mb.pipe(self_, func, arg)

    def call_m(self, receiver, method, arg):
        return self.mb.call(self.fld(receiver, method), arg)

    def call_m0(self, receiver, method):
        return self.call_m(receiver, method, self.mb.tuple_of())

    def p(self, key, value):
        return p(key, value)

    def rec(self, *pairs):
        return self.mb.record_of(list(pairs))

    def seq(self, *exprs):
        return self.mb.seq_of(*exprs)

    def tup(self, *exprs):
        return self.mb.tuple_of(*exprs)

    def ret(self, value):
        return self.mb.return_(value)

    def list_type(self, element_type):
        return self.mb.call(self.mb.types_list(), element_type)

    def list_new(self, element_type, *elements):
        return self.call_m(self.list_type(element_type), "new", self.mb.tuple_of(*elements))

    def str_list(self, *elements):
        return self.list_new(self.mb.types_string(), *elements)

    def push(self, list_, element):
        return self.call_m(list_, "push", element)

    def join(self, list_, separator):
        return self.call_m(list_, "join", self.mb.str(separator))

    def cat(self, *parts):
        return self.join(self.str_list(*parts), "")

    def to_str(self, value):
        return self.call_m0(value, "to_string")

    def foreach(self, base, element_name, body):
        return self.mb.foreach(base, self.mb.str(element_name), body)

    def if_else(self, condition, then, else_):
        return self.mb.if_of([(condition, then)], else_)

    def if_only(self, condition, then):
        return self.mb.if_of([(condition, then)], None)

    def incr(self, base):
        return self.mb.set(base, self.mb.operator_add(base, self.int_of(1)))

    def opt_some(self, element_type, value):
        return self.call_m(self.mb.call(self.mb.types_option(), element_type), "some", value)

    def opt_none(self, element_type):
        return self.call_m(
            self.mb.call(self.mb.types_option(), element_type),
            "none",
            self.mb.tuple_of(),
        )

    def option_type_let(self):
        return self.let("option_type", self.mb.call(self.mb.types_option(), self.mb.eval_type()))

    def option_type_some(self, type_expr):
        return self.call_m(self.v("option_type"), "some", type_expr)

    def option_type_none(self):
        return self.call_m(self.v("option_type"), "none", self.mb.tuple_of())

    def option_type_lowered_some(self, type_expr):
        return self.call_m(self.lower_v("option_type"), "some", type_expr)

    def option_type_lowered_none(self):
        return self.call_m(self.lower_v("option_type"), "none", self.mb.tuple_of())

    def stage(self, expr):
        return self.mb.stage(expr)

    def lower(self, expr):
        return self.mb.lower(expr)

    def lower_v(self, name):
        return self.mb.lower(self.mb.scope_use(name))

    def define(self):
        return self.mb.call(self.mb.define(), self.mb.tuple_of())

    def def_func(self, definer, name):
        return self.call_m(definer, "func", self.mb.str(name))

    def def_object(self, definer, name):
        return self.call_m(definer, "object", self.mb.str(name))

    def finish(self, definer):
        return self.call_m0(definer, "finish")

    def func_impl(self, func_builder, arg, ret, exception_type, staged_body):
        return self.call_m(
            func_builder,
            "impl",
            self.rec(
                p("arg", arg),
                p("ret", ret),
                p("impl_body", staged_body),
                p("exception_type", exception_type),
                p("description", self.opt_none(self.mb.types_string())),
            ),
        )

    def method_impl(self, object_builder, name, arg, ret, exception_type, staged_body):
        return self.call_m(
            self.call_m(object_builder, "func", self.mb.str(name)),
            "impl",
            self.rec(p("arg", arg), p("ret", ret), p("impl_body", staged_body), p("exception_type", exception_type)),
        )

    def object_impl(self, object_builder, inner):
        return self.call_m(
            object_builder,
            "impl",
            self.rec(
                p("inner", inner),
                p("description", self.opt_none(self.mb.types_string())),
            ),
        )

    def interface_impl(self, interface_builder, is_aspect):
        return self.call_m(
            interface_builder,
            "impl",
            self.rec(
                p("is_aspect", self.b(is_aspect)),
                p("description", self.opt_none(self.mb.types_string())),
            ),
        )

    def import_local(self, key, path):
        """Imports a local module: a registered one by its bare file name (its project's directory comes from the
        registry, relative to this builder's project; a module with several builds by its name, the build this module
        imports: registry.py `resolve`), or any other module by a path relative to this module's. A file that is not
        a module (or a bundle) does not import: `open_git`/`open_http` read files.
        """
        return self.mb.field(
            self.mb.import_record([(self.mb.str(key), self.source_local(path))]),
            self.mb.str(key),
        )

    def source_local(self, path):
        """The source of the local file `path` (`import_local`). A sys-only module (registry.py `SYS_FILES`) is
        refused to every builder but the sys layers (`SYS_IMPORTERS`) by the imported file's name, whatever the
        path's form (its bare registered name or a relative path to it): the gate is on the file, not on the
        registration."""
        file = path.rsplit("/", 1)[-1]
        if file in SYS_FILES and (self.project, self.builder) not in SYS_IMPORTERS:
            raise ValueError(
                f"{self.project}.{self.builder} imports the sys-only module {file}: only the sys layers (registry.py "
                "SYS_IMPORTERS) may"
            )
        registered = resolve(path, self.build)
        if registered is None:
            return self.mb.source_local(self.mb.str(path))
        if self.project is None:
            raise ValueError("import of the module " + path + " from a builder with no project")
        target, file = registered
        rel = file if target == self.project else "../" + target + "/" + file
        return self.mb.source_local(self.mb.str(rel))

    def import_platform(self, key):
        """Imports the platform layer this app runs on (registry.py `platform_of`: its triple's, or its test layer)."""
        return self.import_local(key, platform_of(self.name, self.triple))

    def open_git(self, url, commit, path):
        """The file handle of the file `path` (a/b/c) in the git repository `url` at `commit`."""
        spec = self.mb.source_git(self.mb.str(url), self.mb.str(commit))
        return self.mb.open_(self.mb.source_entry(spec, self.mb.str(path)))

    def open_http(self, url, sha256):
        """The file handle of the remote file at `url` whose SHA-256 digest is `sha256` (hex)."""
        digest = bytes.fromhex(sha256)
        hash_ = self.mb.call(
            self.mb.builtin("source", "sha256"),
            self.mb.call(self.mb.builtin("zbase32", "decode"), self.mb.str(_zbase32(digest))),
        )
        return self.mb.open_(
            self.mb.call(self.mb.builtin("source", "remote", "http"), self.mb.tuple([self.mb.str(url), hash_]))
        )

    def file_bytes(self, handle):
        """The bytes of the file handle `handle` (`open_git`, `open_http`): opened and read in one expression."""
        return self.seq(
            self.let("__file", handle),
            self.ret(
                self.call_m(
                    self.v("__file"),
                    "read",
                    self.rec(p("offset", self.int_of(0)), p("len", self.fld(self.v("__file"), "len"))),
                )
            ),
        )

    def impl_interface(self, object_builder, iface_ref, *methods):
        staged = []
        for key, value in methods:
            staged.append((key, self.mb.stage(value)))
        record = self.mb.call(
            self.mb.field(
                self.mb.call(
                    self.mb.types_map(),
                    self.mb.tuple_of(self.mb.types_constkey(), self.mb.types_expr()),
                ),
                self.mb.str("new"),
            ),
            self.mb.record_of(staged),
        )
        return self.call_m(
            object_builder,
            "impl_interface",
            self.rec(p("iface_ref", iface_ref), p("record", record)),
        )

    def eresult_ok(self, result_type, value):
        return self.call_m(self.mb.call(self.mb.types_eresult(), result_type), "ok", value)

    def eresult_err(self, result_type, loc, message):
        return self.call_m(
            self.mb.call(self.mb.types_eresult(), result_type),
            "err",
            self.mb.tuple_of(loc, message),
        )

    def eresult_errs(self, result_type, errors):
        return self.call_m(self.mb.call(self.mb.types_eresult(), result_type), "errs", errors)

    def types_double(self):
        return self.mb.builtin("types", "double")

    def types_float(self):
        return self.mb.builtin("types", "float")

    def types_expr_context(self):
        return self.mb.builtin("types", "expr_context")

    def types_loc(self):
        return self.mb.builtin("types", "qexpr_id")

    def types_jump_key(self):
        return self.mb.builtin("types", "jump_key")

    def eval_builtin(self, name):
        return self.mb.builtin("eval", name)

    def dstr(self, value):
        return self.mb.as_(self.mb.str(value), self.mb.types_string())

    def match_of(self, base, key, fallback, *branches):
        """`fallback`: expr or None; `branches`: (tag, body) pairs."""
        out = []
        for tag, body in branches:
            out.append((self.mb.str(tag), body))
        return self.mb.match_of(base, self.mb.str(key), out, fallback)

    def match_er(self, base, key, ok, errs):
        """A match on the eresult `base` naming every variant, its payload bound as `key`: `ok` is the `ok` arm's
        body, `errs` the `errs` arm's (`key` the errors); the `mixed` arm takes the errors path too, its value set
        aside: a copy of `errs` where `key` reads the payload's `errs`."""
        return self.match_of(base, key, None, ("ok", ok), ("errs", errs), ("mixed", self._mixed_errs(errs, key)))

    def _mixed_errs(self, body, key):
        """A copy of `body` (fresh node ids) with each use of `key` read as `key.errs`."""
        if isinstance(body, list):
            return [self._mixed_errs(x, key) for x in body]
        if not isinstance(body, dict):
            return body
        variant = body.get("variant")
        if isinstance(variant, dict) and len(variant) == 1:
            ((kind, v),) = variant.items()
            if kind == "scope_use" and v["variant"].get("literal", {}).get("str") == key:
                return self.fld(self.v(key), "errs")
        out = {k: self._mixed_errs(x, key) for k, x in body.items()}
        if "id" in out and isinstance(out["id"], int):
            out["id"] = self.mb._id()
        return out

    def map_type(self, key_type, value_type):
        return self.mb.call(self.mb.types_map(), self.mb.tuple_of(key_type, value_type))

    def map_new(self, key_type, value_type, *entries):
        return self.call_m(self.map_type(key_type, value_type), "new", self.rec(*entries))

    def not_(self, a):
        return self.mb.operator_bit_not(a)

    def eq(self, a, b):
        return self.mb.operator_eq(a, b)

    def aspect_dispatch(self, *aspect_ids):
        branches = []
        for aspect_id in aspect_ids:
            branches.append(
                (
                    self.mb.operator_eq(self.fld(self.v("arg"), "key"), aspect_id),
                    self.opt_some(self.mb.types_aspect(), self.v("outer")),
                )
            )
        return self.mb.if_of(branches, self.opt_none(self.mb.types_aspect()))


# z-base-32 (the compiler's `zbase32`): 5-bit groups, most significant first, the last group padded with zero bits.
ZBASE32 = "ybndrfg8ejkmcpqxot1uwisza345h769"


def _zbase32(data):
    out, buffer, bits = [], 0, 0
    for b in data:
        buffer = (buffer << 8) | b
        bits += 8
        while bits >= 5:
            bits -= 5
            out.append(ZBASE32[(buffer >> bits) & 31])
    if bits > 0:
        out.append(ZBASE32[(buffer << (5 - bits)) & 31])
    return "".join(out)


def sys_gate_check():
    """The sys gate's self-check (`python3 -m builders --check`): a builder outside the sys layers is refused a sys-only
    module by its registered name and by a relative path to its file alike (`source_local` raises), and a sys layer is
    admitted either way. The builders named here are registry.py's: a test outside the memory project and the memory
    surface itself."""
    outsider = EcoMb("net", ARCH_X86_64, "socket_test", "socket-test.atz")
    insider = EcoMb("memory", ARCH_X86_64, "lifetimes", "lifetimes.atz")
    for path in [
        "lifetimes-sys.atz",
        "../memory/lifetimes-sys.atz",
        "destructor-sys.atz",
        "../memory/destructor-sys.atz",
        "vec-llvm-sys.atz",
        "../collections/vec-llvm-sys.atz",
    ]:
        try:
            outsider.source_local(path)
        except ValueError as err:
            if "sys-only" not in str(err):
                raise
        else:
            raise AssertionError(f"the sys gate admitted net.socket_test to {path}")
        insider.source_local(path)
