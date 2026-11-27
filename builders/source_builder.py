"""Shorthand builders over `ModuleBuilder` shared by every ecosystem module."""

from .module_builder import ModuleBuilder
from .registry import ARCH_OF, ARCH_X86_64, SYS_FILES, SYS_IMPORTERS, platform_of, resolve


def entry(key, value):
    """Record pair: (key string, value expr)."""
    return (key, value)


def _shape(node):
    """`node` without its ids: what two copies of one expression share."""
    if isinstance(node, list):
        return tuple(_shape(element) for element in node)
    if not isinstance(node, dict):
        return node
    return tuple(sorted((key, _shape(value)) for key, value in node.items() if key != "id"))


class MethodBody:
    """A method body bound once in the module (`SourceBuilder.method_body`): the implementations sharing it read its
    binding (an `expr`) instead of each staging a copy."""

    def __init__(self, name, node):
        self.name = name
        self.node = node


class SourceBuilder:
    """Expression shorthands for the builders. `project` is the building module's project (registry.py), which
    `import_local` uses to place other modules, None for a builder outside the registry; `build` the build of the
    module (registry.py: an architecture, a target triple, or None for a module importing no llvm target), whose
    builds of other modules it imports. `architecture` is the build's architecture (the llvm target's), `triple` the
    build when it is a triple (its platform layer is what `import_platform` imports), else None. `builder` is the
    building module's builder module (registry.py's name for it: what `SYS_IMPORTERS` admits to the sys-only modules),
    `name` its registered name (which platform layer of its triple an app runs on: registry.py `platform_of`).
    """

    def __init__(self, project, build, builder=None, name=None):
        self.project = project
        self.builder_module = builder
        self.name = name
        self.build = build
        self.triple = build if build in ARCH_OF else None
        self.architecture = ARCH_OF.get(build, build)
        self.function_signatures = {}
        # The result type of each host function by name, and of those that fail (`target_builder.function_fails`).
        self.function_return_types = {}
        self.fail_types = {}
        # The module functions by name: the code of each one's body function (`target_builder.module_function`).
        self.module_functions = {}
        # Whether the module defined the binding type its handle types share (`target_builder.handle_type`).
        self.handle_binding_defined = False
        # The shared method bodies by name (their shape and the body bound), and the shared implementation records
        # (their keys and bodies).
        self.shared_bodies = {}
        self.shared_records = {}
        self.module_builder = ModuleBuilder()

    def method_body(self, name, body_expression):
        """The method body `body_expression()` (reading the method's `arg` and `outer` as any body does) bound once in
        the module as `name` (`let name = stage(body)`, placed as module definitions are: constants.py), for
        `implement_interface` entries of every type implementing the method by it. Every use builds the body: one
        differing from the bound one under the same name is a builder error."""
        if not name.startswith("method_"):
            raise AssertionError("builders: a shared method body's name starts with method_: " + name)
        built = body_expression()
        shape = _shape(built)
        known = self.shared_bodies.setdefault(name, (shape, built))
        if known[0] != shape:
            raise AssertionError("builders: two different shared method bodies are named " + name)
        return MethodBody(name, self.module_builder.definition(name, lambda: [self.let(name, self.stage(known[1]))]))

    def _implementation_record(self, methods):
        staged = []
        for key, value in methods:
            if isinstance(value, MethodBody):
                staged.append((key, value.node))
            else:
                stage = self.module_builder.stage(value)
                # A candidate for sharing with the same body of other implementations (shared_bodies.py).
                self.module_builder.method_stages[stage["id"]] = key
                staged.append((key, stage))
        return self.module_builder.call(
            self.module_builder.field(
                self.module_builder.call(
                    self.module_builder.types_map(),
                    self.module_builder.tuple_of(
                        self.module_builder.types_constkey(), self.module_builder.types_expr()
                    ),
                ),
                self.module_builder.string("new"),
            ),
            self.module_builder.record_of(staged),
        )

    def implement_interface_record(self, object_builder, interface_reference, record):
        """`object_builder` implements `interface_reference` by the implementation record `record`."""
        return self.call_method(
            object_builder,
            "impl_interface",
            self.record(entry("iface_ref", interface_reference), entry("record", record)),
        )

    def constant(self, name, make):
        return self.module_builder.constant(name, make)

    def use(self, name):
        return self.module_builder.scope_use(name)

    def string(self, value):
        return self.module_builder.string(value)

    def number(self, value):
        return self.module_builder.number(value)

    def boolean(self, value):
        return self.module_builder.bool(value)

    def int_of(self, value):
        return self.module_builder.as_(self.module_builder.number(value), self.module_builder.types_int())

    def let(self, name, value):
        return self.module_builder.bind(name, value)

    def field(self, base, *keys):
        expr = base
        for key in keys:
            expr = self.module_builder.field(expr, self.module_builder.string(key))
        return expr

    def call(self, function, argument):
        return self.module_builder.call(function, argument)

    def pipe(self, self_, function, argument):
        return self.module_builder.pipe(self_, function, argument)

    def call_method(self, receiver, method, argument):
        return self.module_builder.call(self.field(receiver, method), argument)

    def call_method_no_argument(self, receiver, method):
        return self.call_method(receiver, method, self.module_builder.tuple_of())

    def entry(self, key, value):
        return entry(key, value)

    def record(self, *pairs):
        return self.module_builder.record_of(list(pairs))

    def sequence(self, *exprs):
        return self.module_builder.sequence_of(*exprs)

    def tuple(self, *exprs):
        return self.module_builder.tuple_of(*exprs)

    def return_(self, value):
        return self.module_builder.return_(value)

    def list_type(self, element_type):
        return self.module_builder.call(self.module_builder.types_list(), element_type)

    def list_new(self, element_type, *elements):
        return self.call_method(self.list_type(element_type), "new", self.module_builder.tuple_of(*elements))

    def string_list(self, *elements):
        return self.list_new(self.module_builder.types_string(), *elements)

    def push(self, list_, element):
        return self.call_method(list_, "push", element)

    def join(self, list_, separator):
        return self.call_method(list_, "join", self.module_builder.string(separator))

    def concatenate(self, *parts):
        return self.join(self.string_list(*parts), "")

    def to_string(self, value):
        return self.call_method_no_argument(value, "to_string")

    def foreach(self, base, element_name, body):
        return self.module_builder.foreach(base, self.module_builder.string(element_name), body)

    def if_else(self, condition, then, else_):
        return self.module_builder.if_of([(condition, then)], else_)

    def if_only(self, condition, then):
        return self.module_builder.if_of([(condition, then)], None)

    def increment(self, base):
        return self.module_builder.set(base, self.module_builder.operator_add(base, self.int_of(1)))

    def option_some(self, element_type, value):
        return self.call_method(
            self.module_builder.call(self.module_builder.types_option(), element_type), "some", value
        )

    def option_none(self, element_type):
        return self.call_method(
            self.module_builder.call(self.module_builder.types_option(), element_type),
            "none",
            self.module_builder.tuple_of(),
        )

    def option_type_let(self):
        return self.let(
            "option_type", self.module_builder.call(self.module_builder.types_option(), self.module_builder.eval_type())
        )

    def option_type_some(self, type_expr):
        return self.call_method(self.use("option_type"), "some", type_expr)

    def option_type_none(self):
        return self.call_method(self.use("option_type"), "none", self.module_builder.tuple_of())

    def option_type_lowered_some(self, type_expr):
        return self.call_method(self.lower_use("option_type"), "some", type_expr)

    def option_type_lowered_none(self):
        return self.call_method(self.lower_use("option_type"), "none", self.module_builder.tuple_of())

    def stage(self, expr):
        return self.module_builder.stage(expr)

    def lower(self, expr):
        return self.module_builder.lower(expr)

    def lower_use(self, name):
        return self.module_builder.lower(self.module_builder.scope_use(name))

    def define(self):
        return self.module_builder.call(self.module_builder.define(), self.module_builder.tuple_of())

    def define_function(self, definer, name):
        return self.call_method(definer, "func", self.module_builder.string(name))

    def define_object(self, definer, name):
        return self.call_method(definer, "object", self.module_builder.string(name))

    def finish(self, definer):
        return self.call_method_no_argument(definer, "finish")

    def function_implementation(self, function_builder, argument, return_type, exception_type, staged_body):
        return self.call_method(
            function_builder,
            "impl",
            self.record(
                entry("arg", argument),
                entry("ret", return_type),
                entry("impl_body", staged_body),
                entry("exception_type", exception_type),
                entry("description", self.option_none(self.module_builder.types_string())),
            ),
        )

    def method_implementation(self, object_builder, name, argument, return_type, exception_type, staged_body):
        return self.call_method(
            self.call_method(object_builder, "func", self.module_builder.string(name)),
            "impl",
            self.record(
                entry("arg", argument),
                entry("ret", return_type),
                entry("impl_body", staged_body),
                entry("exception_type", exception_type),
            ),
        )

    def object_implementation(self, object_builder, inner):
        return self.call_method(
            object_builder,
            "impl",
            self.record(
                entry("inner", inner),
                entry("description", self.option_none(self.module_builder.types_string())),
            ),
        )

    def interface_implementation(self, interface_builder, is_aspect):
        return self.call_method(
            interface_builder,
            "impl",
            self.record(
                entry("is_aspect", self.boolean(is_aspect)),
                entry("description", self.option_none(self.module_builder.types_string())),
            ),
        )

    def import_local(self, key, path):
        """Imports a local module: a registered one by its bare file name (its project's directory comes from the
        registry, relative to this builder's project; a module with several builds by its name, the build this module
        imports: registry.py `resolve`), or any other module by a path relative to this module's. A file that is not
        a module (or a bundle) does not import: `open_git`/`open_http` read files.
        """
        return self.module_builder.field(
            self.module_builder.import_record([(self.module_builder.string(key), self.source_local(path))]),
            self.module_builder.string(key),
        )

    def source_local(self, path):
        """The source of the local file `path` (`import_local`). A sys-only module (registry.py `SYS_FILES`) is
        refused to every builder but the sys layers (`SYS_IMPORTERS`) by the imported file's name, whatever the
        path's form (its bare registered name or a relative path to it): the gate is on the file, not on the
        registration."""
        file = path.rsplit("/", 1)[-1]
        if file in SYS_FILES and (self.project, self.builder_module) not in SYS_IMPORTERS:
            raise ValueError(
                f"{self.project}.{self.builder_module} imports the sys-only module {file}: only the sys layers "
                "(registry.py SYS_IMPORTERS) may"
            )
        registered = resolve(path, self.build)
        if registered is None:
            return self.module_builder.source_local(self.module_builder.string(path))
        if self.project is None:
            raise ValueError("import of the module " + path + " from a builder with no project")
        target, file = registered
        relative_path = file if target == self.project else "../" + target + "/" + file
        return self.module_builder.source_local(self.module_builder.string(relative_path))

    def import_platform(self, key):
        """Imports the platform layer this app runs on (registry.py `platform_of`: its triple's, or its test layer)."""
        return self.import_local(key, platform_of(self.name, self.triple))

    def open_local(self, path):
        """The file handle of the file `path`, relative to the module (never interpreted as a module or bundle)."""
        return self.module_builder.open_(self.module_builder.source_local(self.module_builder.string(path)))

    def open_git(self, url, commit, path):
        """The file handle of the file `path` (a/b/c) in the git repository `url` at `commit`."""
        spec = self.module_builder.source_git(self.module_builder.string(url), self.module_builder.string(commit))
        return self.module_builder.open_(self.module_builder.source_entry(spec, self.module_builder.string(path)))

    def open_http(self, url, sha256):
        """The file handle of the remote file at `url` whose SHA-256 digest is `sha256` (hex)."""
        digest = bytes.fromhex(sha256)
        hash_ = self.module_builder.call(
            self.module_builder.builtin("source", "sha256"),
            self.module_builder.call(
                self.module_builder.builtin("zbase32", "decode"), self.module_builder.string(_z_base_32(digest))
            ),
        )
        return self.module_builder.open_(
            self.module_builder.call(
                self.module_builder.builtin("source", "remote", "http"),
                self.module_builder.tuple([self.module_builder.string(url), hash_]),
            )
        )

    def file_bytes(self, handle):
        """The bytes of the file handle `handle` (`open_git`, `open_http`): opened and read in one expression."""
        return self.sequence(
            self.let("__file", handle),
            self.return_(
                self.call_method(
                    self.use("__file"),
                    "read",
                    self.record(entry("offset", self.int_of(0)), entry("len", self.field(self.use("__file"), "len"))),
                )
            ),
        )

    def implement_interface(self, object_builder, interface_reference, *methods):
        """`object_builder` implements `interface_reference` by `methods` ((key, body) pairs). When every body is a
        shared one (`method_body`), the record is shared too: `implementation_<bodies>`, bound once."""
        if methods and all(isinstance(value, MethodBody) for _, value in methods):
            name = "implementation_" + "_".join(key + "_" + value.name[len("method_") :] for key, value in methods)
            shape = tuple((key, value.name) for key, value in methods)
            if self.shared_records.setdefault(name, shape) != shape:
                raise AssertionError("builders: two shared implementation records are named " + name)
            record = self.module_builder.definition(
                name, lambda: [self.let(name, self._implementation_record(methods))]
            )
        else:
            record = self._implementation_record(methods)
        return self.implement_interface_record(object_builder, interface_reference, record)

    def eresult_ok(self, result_type, value):
        return self.call_method(self.module_builder.call(self.module_builder.types_eresult(), result_type), "ok", value)

    def eresult_error(self, result_type, loc, message):
        return self.call_method(
            self.module_builder.call(self.module_builder.types_eresult(), result_type),
            "err",
            self.module_builder.tuple_of(loc, message),
        )

    def eresult_errors(self, result_type, errors):
        return self.call_method(
            self.module_builder.call(self.module_builder.types_eresult(), result_type), "errs", errors
        )

    def types_double(self):
        return self.module_builder.builtin("types", "double")

    def types_float(self):
        return self.module_builder.builtin("types", "float")

    def types_expr_context(self):
        return self.module_builder.builtin("types", "expr_context")

    def types_loc(self):
        return self.module_builder.builtin("types", "qexpr_id")

    def types_jump_key(self):
        return self.module_builder.builtin("types", "jump_key")

    def eval_builtin(self, name):
        return self.module_builder.builtin("eval", name)

    def string_constant(self, value):
        return self.module_builder.as_(self.module_builder.string(value), self.module_builder.types_string())

    def match_of(self, base, key, fallback, *branches):
        """`fallback`: expr or None; `branches`: (tag, body) pairs."""
        out = []
        for tag, body in branches:
            out.append((self.module_builder.string(tag), body))
        return self.module_builder.match_of(base, self.module_builder.string(key), out, fallback)

    def match_eresult(self, base, key, ok_body, errors_body):
        """A match on the eresult `base` naming every variant, its payload bound as `key`: `ok_body` is the `ok` arm's
        body, `errors_body` the `errs` arm's (`key` the errors); the `mixed` arm takes the errors path too, its value
        set aside: a copy of `errors_body` where `key` reads the payload's `errs`."""
        return self.match_of(
            base, key, None, ("ok", ok_body), ("errs", errors_body), ("mixed", self._mixed_errors(errors_body, key))
        )

    def _mixed_errors(self, body, key):
        """A copy of `body` (fresh node ids) with each use of `key` read as `key.errs`."""
        if isinstance(body, list):
            return [self._mixed_errors(element, key) for element in body]
        if not isinstance(body, dict):
            return body
        variant = body.get("variant")
        if isinstance(variant, dict) and len(variant) == 1:
            ((kind, payload),) = variant.items()
            if kind == "scope_use" and payload["variant"].get("literal", {}).get("str") == key:
                return self.field(self.use(key), "errs")
        out = {field_key: self._mixed_errors(element, key) for field_key, element in body.items()}
        if "id" in out and isinstance(out["id"], int):
            out["id"] = self.module_builder._fresh_id()
        return out

    def map_type(self, key_type, value_type):
        return self.module_builder.call(
            self.module_builder.types_map(), self.module_builder.tuple_of(key_type, value_type)
        )

    def map_new(self, key_type, value_type, *entries):
        return self.call_method(self.map_type(key_type, value_type), "new", self.record(*entries))

    def not_(self, operand):
        return self.module_builder.operator_bit_not(operand)

    def equal(self, left, right):
        return self.module_builder.operator_eq(left, right)

    def aspect_dispatch(self, *aspect_ids):
        branches = []
        for aspect_id in aspect_ids:
            branches.append(
                (
                    self.module_builder.operator_eq(self.field(self.use("arg"), "key"), aspect_id),
                    self.option_some(self.module_builder.types_aspect(), self.use("outer")),
                )
            )
        return self.module_builder.if_of(branches, self.option_none(self.module_builder.types_aspect()))


# z-base-32 (the compiler's `zbase32`): 5-bit groups, most significant first, the last group padded with zero bits.
Z_BASE_32 = "ybndrfg8ejkmcpqxot1uwisza345h769"


def _z_base_32(data):
    out, buffer, bits = [], 0, 0
    for byte in data:
        buffer = (buffer << 8) | byte
        bits += 8
        while bits >= 5:
            bits -= 5
            out.append(Z_BASE_32[(buffer >> bits) & 31])
    if bits > 0:
        out.append(Z_BASE_32[(buffer << (5 - bits)) & 31])
    return "".join(out)


def sys_gate_check():
    """The sys gate's self-check (`python3 -m builders --check`): a builder outside the sys layers is refused a sys-only
    module by its registered name and by a relative path to its file alike (`source_local` raises), and a sys layer is
    admitted either way. The builders named here are registry.py's: a test outside the memory project and the memory
    surface itself."""
    outsider = SourceBuilder("net", ARCH_X86_64, "socket_test", "socket_test.atz")
    insider = SourceBuilder("memory", ARCH_X86_64, "lifetimes", "lifetimes.atz")
    for path in [
        "lifetimes_sys.atz",
        "../memory/lifetimes_sys.atz",
        "destructor_sys.atz",
        "../memory/destructor_sys.atz",
        "vec_llvm_sys.atz",
        "../collections/vec_llvm_sys.atz",
    ]:
        try:
            outsider.source_local(path)
        except ValueError as error:
            if "sys-only" not in str(error):
                raise
        else:
            raise AssertionError(f"the sys gate admitted net.socket_test to {path}")
        insider.source_local(path)
