"""The editor protocol around an editor's own code (merman-editor.atz): an `App` makes the llvm module (a browser
app on wasm32, its entry `_start` the browser platform layer's `main_fn`), imports merman's host functions and the
component libraries, and defines the exports merman calls, wired to a document store (editor-state.atz).

The app's state is one owned record (record-llvm.atz): `st` (the store), `root` (the pane's element, owned), then
the editor's own fields (`fields`: owned component records, widgets, plain values). The module's one global is a
static block holding an option of that record (none before `_start` and after `stop`); every handler and export
matches it for its run and sees the app as a mutable borrow (`app.g(name)` is a field's place through it).
`_start(root)` sets up editor-ui.atz in the pane's element, makes the store, runs the editor's `start`
statements (seeing `root`, an owned `Element`, and `st`), makes the record from the editor's field values, opens the
document, hands the frame handler to editor-ui's frame state and requests the first frame; `stop` clears the frame
handler, runs the editor's `stop` code and drops the record by assigning the global `none` (every listener,
element, closure and component with it, the store last); `on_doc` loads the document and
`on_level` applies an undo level, then run the editor's `sync` code (which reads the store's changed lists);
`doc_ptr` copies the serialized document into the record's own `doc_out` (the copy merman reads: the store's own
bytes stay behind its guard and may change while the host holds the address) and is its address, `doc_len` that copy's
length (merman calls `doc_ptr` first); `alloc` hands merman zeroed memory (freed after the store copied what was
delivered); `on_fs(req, status, ptr, len)` runs the editor's `fs` code (seeing `req`, the request as the `fs_req`
enumeration `requests` declares, and `status`, an `fs_status`: `ok` or `failed`, both converted once here from the
protocol's integers). The record drops its fields in their order, so a
listener comes before the element it is on (its drop removes it from the element), and a component before what it
borrows.

Event handlers (`app.event(name, body)`) and the frame (`app.frame(body)`) are closures without captures
(closure-llvm.atz; editor-ui.atz's `ev_cb`, whose `call` takes the owned event, and `frame_cb`): `app.handler(name)`
is a fresh owned closure of the handler `name`, for a control or a component (each owns the callable it is given).
A component taking a child interface (iface-llvm.atz; editor-canvas.atz's `cv_child`) gets
the app's implementation: `app.implement(name, iface, methods)` defines one dependency per method over the
cell's address (a plain pointer: the interface values own nothing, the app being the module's) and
`app.child(name)` (staged) is the interface value over it. Staged code reaches the store as
`app.st()` and commits a change with `app.commit()` (an undo level when anything changed). Module-level texts
(`app.text(name, text)`) are `str` values in staged code (`app.s(name)`) or (ptr(u8), usize) pairs (`app.ts(name)`);
`app.let(name, expr)` binds another module-level constant the staged code lowers.

The module is one level: the types, the libraries' types and the app record, the host imports, the cell, the texts,
the closures, the method dependencies and the interface implementations (an implementation before the closures
taking its child), then the exports.
"""

from ..collections import closure as closure_lib, iface as iface_lib, record as record_lib
from ..eco_mb import entry
from ..memory import destructor
from ..merman.merman_editor import FILE as EDITOR_FILE
from . import component, editor_json, editor_mem, editor_state, editor_types, editor_ui
from ..numeric import math_llvm
from ..llvm.kit import Kit
from .. import target_mb as tm
from ..root_mode import platform_let

HOST = ["doc_open", "doc_edit", "fs_read", "fs_write", "log"]

LIBRARIES = [
    ("math", math_llvm.FILE),
    ("mem", editor_mem.FILE),
    ("json", editor_json.FILE),
    ("state", editor_state.FILE),
    ("ui", editor_ui.FILE),
    ("types", editor_types.FILE),
    ("option", "option-llvm.atz"),
]

FUNCTION_TYPES = {
    "fn_void_t": ([], "t_void"),
    # the protocol's byte counts are `usize` (the triple's: wasm32's u32)
    "fn_alloc_t": (["t_usize"], "t_pu8"),
    "fn_ret_ptr_t": ([], "t_pu8"),
    "fn_ret_len_t": ([], "t_usize"),
    "fn_doc_t": (["t_pu8", "t_usize"], "t_void"),
    "fn_level_t": (["t_pu8", "t_usize", "t_i32"], "t_void"),
    "fn_fs_t": (["t_i32", "t_i32", "t_pu8", "t_usize"], "t_void"),
}

# The editor-ui and editor-types names the app and its code bind by name.
UI_TYPES = editor_ui.TYPE_EXPORTS + ["t_pu8"]
TYPES_NAMES = [n for n in editor_types.EXPORTS if n not in UI_TYPES]
# The record's own fields before the editor's: the root element and the document's copy for merman (`doc_ptr`);
# the handlers follow the editor's fields (whose listeners borrow them), and the store comes last (the components
# borrow it).
OWN_FIELDS = [("root", "el_t"), ("doc_out", "bytes_t")]
STORE_FIELD = ("st", "state.st_t")


class App:
    def __init__(self, builder, doc_name, doc_key, libraries, fields):
        """`libs`: further (binding, file) imports; `fields`: the editor's record fields, a list of (name, type)
        where the type is a binding name at the record's level (`t_i32`, `t_f64`, an editor-ui type, or a type an
        imported library exports as `<lib>.<name>`, written `"lib.name"`)."""
        self.builder = builder
        self.kit = Kit(builder)
        self.doc_name = doc_name
        self.doc_key = doc_key
        self.texts = {}
        self.fields = list(fields)
        self.has_frame = False
        self.module_statements = []
        self.implementations = []
        self.exports = []
        self.libraries = LIBRARIES + list(libraries)
        self.file_requests = []
        kit = self.kit
        # The module's statements: the module, the types, the host functions' types, the libraries' types and the
        # app record, then the exports.
        statements = []
        kit.bind(statements)
        statements.append(builder.let("wasm32", builder.import_local("wasm32", "llvm-wasm32.atz")))
        statements.append(platform_let(builder))
        statements.append(builder.let("m", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
        statements.append(builder.let("editor", builder.import_local("editor", EDITOR_FILE)))
        for name, (parameters, result) in FUNCTION_TYPES.items():
            statements.append(builder.let(name, kit.fn_t(parameters, result)))
        for name in HOST:
            statements.append(
                builder.let(name + "_t", builder.field(builder.field(builder.use("editor"), "fn_types"), name))
            )
        statements.append(builder.let("record", builder.import_local("record", record_lib.FILE)))
        statements.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE)))
        for name, file in self.libraries:
            statements.append(builder.let(name, builder.import_local(name, file)))
        for type_name in UI_TYPES:
            statements.append(builder.let(type_name, builder.field(builder.use("ui"), type_name)))
        for type_name in TYPES_NAMES:
            statements.append(builder.let(type_name, builder.field(builder.use("types"), type_name)))
        statements.append(builder.let("enum", builder.import_local("enum", "enum-llvm.atz")))
        statements.append(builder.let("iface", builder.import_local("iface", iface_lib.FILE)))
        # the file protocol's status (`on_fs`)
        component.enum(builder, statements, "fs_status", ["ok", "failed"])
        # `_start` takes the pane's element owned.
        statements.append(builder.let("fn_start_t", kit.fn_t(["el_t"], "t_void")))
        self.statements = statements
        self.text("app_doc_name", doc_name)
        self.text("app_doc_key", doc_key)

    def _type(self, type_):
        """A type by its binding name at the level it is used (`t_i32`, an editor-ui type, or `lib.name`)."""
        builder = self.builder
        if "." in type_:
            library, name = type_.split(".", 1)
            return builder.field(builder.use(library), name)
        return builder.use(type_)

    def _module(self):
        """The module's statements so far with the app record (whose fields are known once the handlers are), the
        host imports, the app cell and the editor's own module-level statements (`pre`).
        """
        builder = self.builder
        statements = self.statements
        field_type = self._type
        record_fields = OWN_FIELDS + self.fields + [STORE_FIELD]
        statements.append(
            builder.let(
                "app_r",
                builder.call(
                    builder.field(builder.use("record"), "type"),
                    builder.record(
                        entry(
                            "fields",
                            builder.record(*[entry(name, field_type(type_)) for name, type_ in record_fields]),
                        )
                    ),
                ),
            )
        )
        for part in ["t", "new", "ref", "mut"]:
            statements.append(
                builder.let("app_" + part, builder.field(builder.use("app_r"), "type" if part == "t" else part))
            )
        statements.append(builder.let("closure", builder.import_local("closure", closure_lib.FILE)))
        for name in HOST:
            statements.append(
                builder.let(
                    name,
                    builder.call(
                        builder.field(builder.use("wasm32"), "import_fn"),
                        builder.record(
                            entry("module", builder.field(builder.use("editor"), "module")),
                            entry("name", builder.string(name)),
                            entry("ty", builder.use(name + "_t")),
                        ),
                    ),
                )
            )
        # The one global: a static block holding an option of the owned app record (none until `_start`, none again
        # after `stop`: assigning it drops the app); every handler and export matches it for its run.
        statements.append(
            builder.let("app_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("app_t")))
        )
        for part, key in [("t", "type"), ("mut", "mut"), ("some", "some"), ("none", "none")]:
            statements.append(builder.let("app_opt_" + part, builder.field(builder.use("app_opt_r"), key)))
        statements.append(
            builder.let(
                "cell_s",
                builder.call(
                    builder.field(builder.use("llvm"), "record"), builder.record(entry("app", builder.use("app_opt_t")))
                ),
            )
        )
        statements.append(
            builder.let("cell_lay", builder.call(builder.field(builder.use("record"), "over"), builder.use("cell_s")))
        )
        statements.append(builder.let("cell_raw", builder.field(builder.use("cell_lay"), "raw")))
        statements.append(
            builder.let(
                "app_cell",
                builder.call(
                    builder.field(builder.use("llvm"), "alloc_dep"),
                    builder.record(entry("name", builder.string("app_cell")), entry("ty", builder.use("cell_s"))),
                ),
            )
        )
        return statements + self.module_statements

    # --- module level ---

    def text(self, name, text):
        """A module-level text constant `name`."""
        if name in self.texts:
            assert self.texts[name] == text, name
            return
        self.texts[name] = text
        self.kit.text(self.module_statements, name, text)

    def let(self, name, expr):
        """A module-level constant `name` (level three) the staged code lowers."""
        self.module_statements.append(self.builder.let(name, expr))

    def enum(self, name, variants):
        """A module-level enumeration `name` of `variants` (`component.enum`; `component.constant` in staged code)."""
        component.enum(self.builder, self.module_statements, name, variants)

    def requests(self, file_requests):
        """The editor's file requests, `reqs` a list of (name, protocol tag): the enumeration `fs_req` of the names;
        `fs_req_tag(name)` is a request's tag for `fs_write`, and `fs` (`finish`) sees the request as `req`.
        """
        self.file_requests = list(file_requests)
        self.enum("fs_req", [name for name, _ in self.file_requests])

    def file_request_tag(self, name):
        """The protocol tag of the request `name`, in staged code."""
        return self.kit.i32(dict(self.file_requests)[name])

    def file_request_of(self, tag):
        """Statements binding `req` to the request of the protocol tag `tag` (another tag traps: the host echoes
        what `fs_write` was given)."""
        builder = self.builder
        kit = self.kit
        known = kit.b(False)
        for _, request_tag in self.file_requests:
            known = kit.or_(known, kit.eq(tag, builder.number(request_tag)))
        out = component.constant(builder, kit, "fs_req", self.file_requests[-1][0])
        for name, request_tag in reversed(self.file_requests[:-1]):
            out = kit.if_else(
                kit.eq(tag, builder.number(request_tag)), component.constant(builder, kit, "fs_req", name), out
            )
        return [kit.if_(kit.not_(known), component.trap(builder)), builder.let("req", out)]

    def implement(self, name, interface, methods):
        """The app's implementation `name` of the interface `iface` (its declared type, a `lib.name` binding):
        `methods` lists (method, parameter name, parameter type, body) for every method (results void); each is a
        dependency `<name>_<method>(self, param)` over the cell handle, its body seeing the parameter under its name.
        `child(name)` is the owned interface value."""
        builder = self.builder
        use = builder.use
        for method, param, param_type, body_ in methods:
            self.kit.dep(
                self.module_statements,
                name + "_" + method,
                ["self", param],
                ["t_pv", param_type],
                "t_void",
                self.with_app(body_),
            )
        # the upcast under its own name (`<name>_up` would be the `up` method's dependency), bound here so the
        # closures defined after it (event bodies) can take the child
        self.module_statements.append(
            builder.let(
                name + "_upcast",
                builder.field(
                    builder.call(
                        builder.field(use("iface"), "impl"),
                        builder.record(
                            entry("iface", self._type(interface)),
                            # over the cell's address: the implementations own nothing (the app is the cell's)
                            entry("self", use("t_pv")),
                            entry(
                                "methods",
                                builder.record(*[entry(method, use(name + "_" + method)) for method, *_ in methods]),
                            ),
                        ),
                    ),
                    "upcast",
                ),
            )
        )
        self.implementations.append(name)

    def export(self, name, parameters, function_type, body_):
        """An export `name` of the editor's own (parameter names, the binding name of its function type); its body is
        labeled `fn` (kit.ret). Defined by `finish`, after the protocol's."""
        self.exports.append((name, parameters, function_type, body_))

    def _export(self, name, parameters, function_type, body_):
        """An export `name` (parameter names, the binding name of its function type), defined now (`finish`)."""
        builder = self.builder
        self.top_level.append(
            builder.call(
                builder.field(builder.use("wasm32"), "export_host_fn"),
                builder.record(
                    entry("mod", builder.use("m")),
                    entry("name", builder.string(name)),
                    *self._function_fields(parameters, function_type, body_),
                ),
            )
        )

    def entry(self, parameters, function_type, body_):
        """The entry point `_start` (the platform's `main_fn`), as `export`."""
        builder = self.builder
        self.top_level.append(
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(
                    entry("mod", builder.use("m")), *self._function_fields(parameters, function_type, body_)
                ),
            )
        )

    def _function_fields(self, parameters, function_type, body_):
        builder = self.builder
        return [
            entry("params", builder.tuple(*[builder.string(parameter_name) for parameter_name in parameters])),
            entry("ty", builder.use(function_type)),
            entry("body", builder.stage(self.kit.fn_body([body_]))),
        ]

    def closure(self, name, callable_type, param, body_, owned):
        """A closure `name` without captures of the signature `callable_t`, its body seeing the argument as
        `param` (moved into it when `owned`; labeled `fn`: kit.ret); `cb(name)` is its callable.
        """
        builder = self.builder
        argument = self.kit.m(builder.use("arg"), "move", builder.tuple()) if owned else builder.use("arg")
        self.module_statements.append(
            builder.let(
                name + "_cb",
                builder.field(
                    builder.call(
                        builder.field(builder.use("closure"), "new"),
                        builder.record(
                            entry("callable", builder.use(callable_type)),
                            entry("capture", builder.record()),
                            entry(
                                "body",
                                builder.stage(
                                    builder.sequence(
                                        builder.let(param, argument),
                                        self.with_app(self.kit.fn_body([body_])),
                                    )
                                ),
                            ),
                        ),
                    ),
                    "make",
                ),
            )
        )

    def event(self, name, body_, callable_type="ev_cb_t"):
        """A handler `name` a control or component calls with the owned event (released when the handler returns),
        which `body_` sees as `ev` (its reference: a raw handle of the event's interface, an `Event` for
        editor-ui's `ev_cb_t`, a `KeyboardEvent` for `key_cb_t`, ...: `callable_t` the handler's callable);
        `handler(name)` makes its closures.
        """
        self.closure(name, callable_type, "ev", body_, True)

    def handler(self, name):
        """A fresh owned closure of the handler `name` (`event`), for a control or a component."""
        builder = self.builder
        return builder.call(self.kit.lo(name + "_cb"), builder.record())

    def frame(self, body_):
        """The handler `frame(time)` run on each animation frame editor-ui.atz was asked for (`invalidate`: every
        listener's event, every protocol entry, and a component working over frames ask), from `_start` until
        `stop`."""
        builder = self.builder
        self.has_frame = True
        self.closure("frame", "frame_cb_t", "time", builder.sequence(self.ui_call("frame_begin"), body_), False)

    def finish(self, start, fields, sync, file_reply, stop):
        """Defines the protocol's exports around the editor's code and returns the module's top level: `start`
        (statements seeing `root`, the owned `Element` binding `_start` received, and `st`)
        runs before the record is made from `fields` (name → value, owned ones moved: `v.move()`), then the
        document opens and the first frame runs; `sync` and `fs` (seeing `req`, `status`, `ptr`, `len`) as the
        protocol says; `stop` runs before the record is dropped."""
        builder = self.builder
        kit = self.kit
        use = builder.use
        assert self.has_frame, "an app has a frame (app.frame)"
        # the exports
        fin = self._module()
        self.top_level = fin
        own_values = [
            entry("st", kit.m(use("st"), "move", builder.tuple())),
            entry("root", kit.m(use("root"), "move", builder.tuple())),
            entry("doc_out", kit.call("bytes_new", builder.tuple())),
        ]
        self.entry(
            ["r"],
            "fn_start_t",
            builder.sequence(
                builder.let("root", kit.m(use("r"), "move", builder.tuple())),
                self.ui_call("init", use("root")),
                builder.let("st", kit.lib("state", "st_new")),
                builder.let("frame_v", builder.call(kit.lo("frame_cb"), builder.record())),
                # the editor's statements, in this scope: their bindings are the record's field values
                *(start["variant"]["seq"] if "seq" in start["variant"] else [start]),
                builder.let(
                    "a",
                    kit.call(
                        "app_new",
                        builder.record(
                            *own_values,
                            *[entry(name, value) for name, value in fields.items()],
                        ),
                    ),
                ),
                kit.set(self.cell(), kit.call("app_opt_some", kit.m(use("a"), "move", builder.tuple()))),
                kit.call("doc_open", *self.text_arguments("app_doc_name"), *self.text_arguments("app_doc_key")),
                # the frame handler, owned by editor-ui's frame state until `stop`
                self.ui_call("frame_set", kit.m(use("frame_v"), "move", builder.tuple())),
                self.ui_call("invalidate"),
            ),
        )
        self._export(
            "stop",
            [],
            "fn_void_t",
            builder.sequence(
                self.ui_call("frame_clear"),
                self.with_app(stop),
                # the app drops with the value the cell held
                kit.set(self.cell(), kit.call("app_opt_none")),
            ),
        )
        self._export("alloc", ["n"], "fn_alloc_t", builder.return_(kit.lib("mem", "mem_alloc", use("n"))))
        self._export(
            "doc_ptr",
            [],
            "fn_ret_ptr_t",
            self.with_app(
                kit.set(self.field("doc_out"), kit.lib("state", "st_doc", self.store())),
                kit.ret(kit.val(builder.field(kit.bytes_str(self.field("doc_out")), "data"), "t_pu8")),
            ),
        )
        self._export(
            "doc_len",
            [],
            "fn_ret_len_t",
            self.with_app(kit.ret(kit.val(builder.field(self.field("doc_out"), "len"), "t_usize"))),
        )
        self._export(
            "on_doc",
            ["ptr", "len"],
            "fn_doc_t",
            self.with_app(
                *self.host_text("text"),
                kit.lib(
                    "state",
                    "st_load",
                    self.store(),
                    use("text"),
                ),
                sync,
                self.ui_call("invalidate"),
            ),
        )
        self._export(
            "on_level",
            ["ptr", "len", "redo"],
            "fn_level_t",
            self.with_app(
                *self.host_text("text"),
                kit.lib(
                    "state",
                    "st_level",
                    self.store(),
                    use("text"),
                    kit.ne(use("redo"), builder.number(0)),
                ),
                sync,
                self.ui_call("invalidate"),
            ),
        )
        self._export(
            "on_fs",
            ["req_tag", "status_i", "ptr", "len"],
            "fn_fs_t",
            self.with_app(
                *self.file_status_of(use("status_i")),
                *(self.file_request_of(use("req_tag")) if self.file_requests else []),
                file_reply,
                kit.if_(kit.not_(kit.is_null(use("ptr"))), kit.lib("mem", "mem_free", use("ptr"))),
                self.ui_call("invalidate"),
            ),
        )
        for export in self.exports:
            self._export(*export)
        self.top_level.append(
            builder.return_(
                builder.call(
                    builder.field(builder.use("editor"), "build"),
                    tm.module_must(builder, builder.call_method_no_argument(builder.use("m"), "render")),
                )
            )
        )
        return self.top_level

    # --- staged ---

    def host_text(self, name):
        """Statements binding `name` to new `bytes` holding the host's buffer `ptr` of `len` bytes (copied), then
        freeing the buffer (the protocol hands it over)."""
        builder, kit = self.builder, self.kit
        return [
            builder.let(name, kit.call("bytes_new", builder.tuple())),
            kit.m(builder.use(name), "extend", kit.str_of(builder.use("ptr"), builder.use("len"))),
            kit.lib("mem", "mem_free", builder.use("ptr")),
        ]

    def file_status_of(self, status_integer):
        """Statements binding `status` to the `fs_status` of the protocol's integer `status_i` (another value traps:
        the host's contract)."""
        builder = self.builder
        kit = self.kit

        def status_constant(variant):
            return component.constant(builder, kit, "fs_status", variant)

        return [
            kit.if_(
                kit.or_(kit.lt(status_integer, builder.number(0)), kit.gt(status_integer, builder.number(1))),
                component.trap(builder),
            ),
            builder.let(
                "status",
                kit.if_else(
                    kit.eq(status_integer, builder.number(0)), status_constant("ok"), status_constant("failed")
                ),
            ),
        ]

    def cell(self):
        """The global cell's place: the option of the owned app record."""
        kit = self.kit
        return self.builder.field(self.builder.module_builder.as_(kit.gptr("app_cell"), kit.lo("cell_raw")), "app")

    def with_app(self, *body):
        """A statement running `body` with the app record borrowed mutably as `__app` (`g`): a handler's or an
        export's run; no app (before `_start`, after `stop`) traps."""
        builder = self.builder
        return builder.match_of(
            self.cell(),
            "__app",
            None,
            entry("some", builder.sequence(*body)),
            entry("none", component.trap(builder)),
        )

    def field(self, name):
        """A field of the app record (`fields`, plus the record's own), in a handler's or an export's run."""
        return self.builder.field(self.builder.use("__app"), name)

    def store(self):
        return self.field("st")

    def child(self, name):
        """The owned interface value of the implementation `name` (`implement`) over the app's cell handle, for the
        component taking it (the upcast's result, owned)."""
        kit = self.kit
        assert self.implementations.count(name) == 1, name
        return kit.call(name + "_upcast", kit.cast(kit.gptr("app_cell"), "t_pv"))

    def string(self, name):
        """The text `name` as a `str` value."""
        kit = self.kit
        return kit.sconst(name)

    def text_arguments(self, name):
        """The text `name` as (ptr(u8), usize) host-import arguments."""
        return [self.kit.cstr(name), self.kit.clen(name)]

    def ui_call(self, function, *arguments):
        return self.kit.lib("ui", function, *arguments)

    def commit(self):
        """Commits the store's changes: an undo level for merman when anything changed."""
        builder = self.builder
        kit = self.kit
        use = builder.use
        return kit.if_(
            kit.lib("state", "st_commit", self.store()),
            builder.let("level", kit.lib("state", "st_level_text", self.store())),
            kit.call("doc_edit", *kit.sargs(kit.bytes_str(use("level")))),
        )
