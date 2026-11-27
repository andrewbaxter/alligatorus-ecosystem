"""The editor protocol around an editor's own code (merman_editor.atz): an `App` makes the llvm module (a browser
app on wasm32, its entry `_start` the browser platform layer's `main_function`), imports merman's host functions and the
component libraries, and defines the exports merman calls, wired to a document store (editor_state.atz).

The app's state is one owned record (record_llvm.atz): `store` (the store), `root` (the pane's element, owned), then
the editor's own fields (`fields`: owned component records, widgets, plain values). The module's one global is a
static block holding an option of that record (none before `_start` and after `stop`); every handler and export
matches it for its run and sees the app as a mutable borrow (`app.field(name)` is a field's place through it).
`_start(root)` sets up editor_ui.atz in the pane's element, makes the store, runs the editor's `start`
statements (seeing `root`, an owned `Element`, and `store`), makes the record from the editor's field values, opens the
document, hands the frame handler to editor_ui's frame state and requests the first frame; `stop` clears the frame
handler, runs the editor's `stop` code and drops the record by assigning the global `none` (every listener,
element, closure and component with it, the store last); `on_doc` loads the document and
`on_level` applies an undo level, then run the editor's `sync` code (which reads the store's changed lists);
`doc_ptr` copies the serialized document into the record's own `document_copy` (the copy merman reads: the store's own
bytes stay behind its guard and may change while the host holds the address) and is its address, `doc_len` that copy's
length (merman calls `doc_ptr` first); `alloc` hands merman zeroed memory (freed after the store copied what was
delivered); `on_fs(req, status, ptr, len)` runs the editor's `file_reply` code (seeing `request`, the request as the
`file_request` enumeration `requests` declares, and `status`, a `file_status`: `ok` or `failed`, both converted once
here from the protocol's integers). The record drops its fields in their order, so a
listener comes before the element it is on (its drop removes it from the element), and a component before what it
borrows.

Event handlers (`app.event(name, body)`) and the frame (`app.frame(body)`) are closures without captures
(closure_llvm.atz; editor_ui.atz's `ev_cb`, whose `call` takes the owned event, and `frame_cb`): `app.handler(name)`
is a fresh owned closure of the handler `name`, for a control or a component (each owns the callable it is given).
A component taking a child interface (interface_llvm.atz; editor_canvas.atz's `cv_child`) gets
the app's implementation: `app.implement(name, iface, methods)` defines one dependency per method body over the
cell's address (a plain pointer: the interface values own nothing, the app being the module's) and
`app.child(name)` (staged) is the interface value over it. Staged code reaches the store as
`app.store()` and commits a change with `app.commit()` (an undo level when anything changed). Module-level texts
(`app.text(name, text)`) are `str` values in staged code (`app.string(name)`) or (ptr(u8), usize) pairs
(`app.text_arguments(name)`); `app.let(name, expr)` binds another module-level constant the staged code lowers.

The module is one level: the types, the libraries' types and the app record, the host imports, the cell, the texts,
the closures, the method dependencies and the interface implementations (an implementation before the closures
taking its child), then the exports.
"""

from ..collections import closure as closure_lib, interface as iface_lib, record as record_lib
from ..source_builder import entry
from ..memory import destructor
from ..merman.merman_editor import FILE as EDITOR_FILE, build_argument
from . import component, editor_json, editor_memory, editor_state, editor_types, editor_ui
from ..numeric import math_llvm
from ..llvm.kit import Kit
from .. import target_builder
from ..root_mode import platform_let

HOST = ["doc_open", "doc_edit", "fs_read", "fs_write", "log"]

LIBRARIES = [
    ("math", math_llvm.FILE),
    ("memory", editor_memory.FILE),
    ("json", editor_json.FILE),
    ("state", editor_state.FILE),
    ("ui", editor_ui.FILE),
    ("types", editor_types.FILE),
    ("option", "option_llvm.atz"),
]

FUNCTION_TYPES = {
    "function_void_type": ([], "type_void"),
    # the protocol's byte counts are `usize` (the triple's: wasm32's u32)
    "function_allocate_type": (["type_usize"], "type_pointer_u8"),
    "function_return_pointer_type": ([], "type_pointer_u8"),
    "function_return_length_type": ([], "type_usize"),
    "function_document_type": (["type_pointer_u8", "type_usize"], "type_void"),
    "function_level_type": (["type_pointer_u8", "type_usize", "type_i32"], "type_void"),
    "function_file_type": (["type_i32", "type_i32", "type_pointer_u8", "type_usize"], "type_void"),
}

# The editor_ui and editor_types names the app and its code bind by name.
UI_TYPES = editor_ui.TYPE_EXPORTS + ["type_pointer_u8"]
TYPES_NAMES = [name for name in editor_types.EXPORTS if name not in UI_TYPES]
# The record's own fields before the editor's: the root element and the document's copy for merman (`doc_ptr`);
# the handlers follow the editor's fields (whose listeners borrow them), and the store comes last (the components
# borrow it).
OWN_FIELDS = [("root", "element_type"), ("document_copy", "bytes_type")]
STORE_FIELD = ("store", "state.store_type")


class App:
    def __init__(self, builder, doc_name, doc_key, libraries, fields, name, input=(), output=()):
        """`libraries`: further (binding, file) imports; `fields`: the editor's record fields, a list of (name, type)
        where the type is a binding name at the record's level (`type_i32`, `type_f64`, an editor_ui type, or a type an
        imported library exports as `<lib>.<name>`, written `"lib.name"`); `name`, `input` and `output`: the
        editor's declaration (merman_editor.build_argument)."""
        self.builder = builder
        self.name = name
        self.input = input
        self.output = output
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
        statements.append(builder.let("wasm32", builder.import_local("wasm32", "llvm_wasm32.atz")))
        statements.append(platform_let(builder))
        statements.append(
            builder.let("llvm_module", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple()))
        )
        statements.append(builder.let("editor", builder.import_local("editor", EDITOR_FILE)))
        for name, (parameters, result) in FUNCTION_TYPES.items():
            statements.append(builder.let(name, kit.function_type(parameters, result)))
        for name in HOST:
            statements.append(
                builder.let(name + "_type", builder.field(builder.field(builder.use("editor"), "function_types"), name))
            )
        statements.append(builder.let("record", builder.import_local("record", record_lib.FILE)))
        statements.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE)))
        for name, file in self.libraries:
            statements.append(builder.let(name, builder.import_local(name, file)))
        for type_name in UI_TYPES:
            statements.append(builder.let(type_name, builder.field(builder.use("ui"), type_name)))
        for type_name in TYPES_NAMES:
            statements.append(builder.let(type_name, builder.field(builder.use("types"), type_name)))
        statements.append(builder.let("enum", builder.import_local("enum", "enum_llvm.atz")))
        statements.append(builder.let("interface", builder.import_local("interface", iface_lib.FILE)))
        # the file protocol's status (`on_fs`)
        component.enum(builder, statements, "file_status", ["ok", "failed"])
        # `_start` takes the pane's element owned.
        statements.append(builder.let("function_start_type", kit.function_type(["element_type"], "type_void")))
        self.statements = statements
        self.text("app_document_name", doc_name)
        self.text("app_document_key", doc_key)

    def _type(self, type_):
        """A type by its binding name at the level it is used (`type_i32`, an editor_ui type, or `lib.name`)."""
        builder = self.builder
        if "." in type_:
            library, name = type_.split(".", 1)
            return builder.field(builder.use(library), name)
        return builder.use(type_)

    def _module(self):
        """The module's statements so far with the app record (whose fields are known once the handlers are), the
        host imports, the app cell and the editor's own module-level statements (`module_statements`).
        """
        builder = self.builder
        statements = self.statements
        field_type = self._type
        record_fields = OWN_FIELDS + self.fields + [STORE_FIELD]
        statements.append(
            builder.let(
                "app_definition",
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
        for part in ["type", "new", "ref", "mut"]:
            statements.append(
                builder.let(
                    "app_" + part, builder.field(builder.use("app_definition"), "type" if part == "type" else part)
                )
            )
        statements.append(builder.let("closure", builder.import_local("closure", closure_lib.FILE)))
        for name in HOST:
            statements.append(
                builder.let(
                    name,
                    builder.call(
                        builder.field(builder.use("wasm32"), "import_function"),
                        builder.record(
                            entry("module", builder.field(builder.use("editor"), "module")),
                            entry("name", builder.string(name)),
                            entry("type", builder.use(name + "_type")),
                        ),
                    ),
                )
            )
        # The one global: a static block holding an option of the owned app record (none until `_start`, none again
        # after `stop`: assigning it drops the app); every handler and export matches it for its run.
        statements.append(
            builder.let(
                "app_option_definition",
                builder.call(builder.field(builder.use("option"), "type"), builder.use("app_type")),
            )
        )
        for part, key in [("type", "type"), ("mut", "mut"), ("some", "some"), ("none", "none")]:
            statements.append(
                builder.let("app_option_" + part, builder.field(builder.use("app_option_definition"), key))
            )
        statements.append(
            builder.let(
                "cell_struct",
                builder.call(
                    builder.field(builder.use("llvm"), "record"),
                    builder.record(entry("app", builder.use("app_option_type"))),
                ),
            )
        )
        statements.append(
            builder.let(
                "cell_layout", builder.call(builder.field(builder.use("record"), "over"), builder.use("cell_struct"))
            )
        )
        statements.append(builder.let("cell_raw", builder.field(builder.use("cell_layout"), "raw")))
        statements.append(
            builder.let(
                "app_cell",
                builder.call(
                    builder.field(builder.use("llvm"), "allocation_dependency"),
                    builder.record(
                        entry("name", builder.string("app_cell")), entry("type", builder.use("cell_struct"))
                    ),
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
        """The editor's file requests, `file_requests` a list of (name, protocol tag): the enumeration `file_request` of
        the names; `file_request_tag(name)` is a request's tag for `fs_write`, and `file_reply` (`finish`) sees the
        request as `request`.
        """
        self.file_requests = list(file_requests)
        self.enum("file_request", [name for name, _ in self.file_requests])

    def file_request_tag(self, name):
        """The protocol tag of the request `name`, in staged code."""
        return self.kit.i32(dict(self.file_requests)[name])

    def file_request_of(self, tag):
        """Statements binding `request` to the request of the protocol tag `tag` (another tag traps: the host echoes
        what `fs_write` was given)."""
        builder = self.builder
        kit = self.kit
        known = kit.boolean(False)
        for _, request_tag in self.file_requests:
            known = kit.or_(known, kit.equal(tag, builder.number(request_tag)))
        out = component.constant(builder, kit, "file_request", self.file_requests[-1][0])
        for name, request_tag in reversed(self.file_requests[:-1]):
            out = kit.if_else(
                kit.equal(tag, builder.number(request_tag)), component.constant(builder, kit, "file_request", name), out
            )
        return [kit.if_(kit.not_(known), component.trap(builder)), builder.let("request", out)]

    def implement(self, name, interface, methods):
        """The app's implementation `name` of the interface `interface` (its declared type, a `lib.name` binding):
        `methods` lists (methods, parameter name, parameter type, body) covering every method (results void): the
        methods (names) sharing one body are one dependency `<name>_<first method>(self, param)` over the cell handle,
        its body seeing the parameter under its name. `child(name)` is the owned interface value."""
        builder = self.builder
        use = builder.use
        dependencies = []
        for method_names, param, param_type, body_ in methods:
            dependency = name + "_" + method_names[0]
            self.kit.dependency(
                self.module_statements,
                dependency,
                ["self", param],
                ["type_pointer_void", param_type],
                "type_void",
                self.with_app(body_),
            )
            dependencies += [(method, dependency) for method in method_names]
        # the upcast under its own name (`<name>_up` would be the `up` method's dependency), bound here so the
        # closures defined after it (event bodies) can take the child
        self.module_statements.append(
            builder.let(
                name + "_upcast",
                builder.field(
                    builder.call(
                        builder.field(use("interface"), "implement"),
                        builder.record(
                            entry("iface", self._type(interface)),
                            # over the cell's address: the implementations own nothing (the app is the cell's)
                            entry("self", use("type_pointer_void")),
                            entry(
                                "methods",
                                builder.record(
                                    *[entry(method, use(dependency)) for method, dependency in dependencies]
                                ),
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
        labeled `function` (kit.return_). Defined by `finish`, after the protocol's."""
        self.exports.append((name, parameters, function_type, body_))

    def _export(self, name, parameters, function_type, body_):
        """An export `name` (parameter names, the binding name of its function type), defined now (`finish`)."""
        builder = self.builder
        self.top_level.append(
            builder.call(
                builder.field(builder.use("wasm32"), "export_host_function"),
                builder.record(
                    entry("module", builder.use("llvm_module")),
                    entry("name", builder.string(name)),
                    *self._function_fields(parameters, function_type, body_),
                ),
            )
        )

    def entry(self, parameters, function_type, body_):
        """The entry point `_start` (the platform's `main_function`), as `export`."""
        builder = self.builder
        self.top_level.append(
            builder.call(
                builder.field(builder.use("platform"), "main_function"),
                builder.record(
                    entry("module", builder.use("llvm_module")),
                    *self._function_fields(parameters, function_type, body_),
                ),
            )
        )

    def _function_fields(self, parameters, function_type, body_):
        builder = self.builder
        return [
            entry("parameters", builder.tuple(*[builder.string(parameter_name) for parameter_name in parameters])),
            entry("type", builder.use(function_type)),
            entry("body", builder.stage(self.kit.function_body([body_]))),
        ]

    def closure(self, name, callable_type, param, body_, owned):
        """A closure `name` without captures of the signature `callable_type`, its body seeing the argument as
        `param` (moved into it when `owned`; labeled `function`: kit.return_); `closure(name)` is its callable.
        """
        builder = self.builder
        argument = self.kit.call_method(builder.use("arg"), "move", builder.tuple()) if owned else builder.use("arg")
        self.module_statements.append(
            builder.let(
                name + "_closure",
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
                                        self.with_app(self.kit.function_body([body_])),
                                    )
                                ),
                            ),
                        ),
                    ),
                    "make",
                ),
            )
        )

    def event(self, name, body_, callable_type="event_callable_type"):
        """A handler `name` a control or component calls with the owned event (released when the handler returns),
        which `body_` sees as `event` (its reference: a raw handle of the event's interface, an `Event` for
        editor_ui's `event_callable_type`, a `KeyboardEvent` for `key_callable_type`, ...: `callable_type` the handler's
        callable); `handler(name)` makes its closures.
        """
        self.closure(name, callable_type, "event", body_, True)

    def handler(self, name):
        """A fresh owned closure of the handler `name` (`event`), for a control or a component."""
        builder = self.builder
        return builder.call(self.kit.lower_use(name + "_closure"), builder.record())

    def frame(self, body_):
        """The handler `frame(time)` run on each animation frame editor_ui.atz was asked for (`invalidate`: every
        listener's event, every protocol entry, and a component working over frames ask), from `_start` until
        `stop`."""
        builder = self.builder
        self.has_frame = True
        self.closure(
            "frame", "frame_callable_type", "time", builder.sequence(self.ui_call("frame_begin"), body_), False
        )

    def finish(self, start, fields, sync, file_reply, stop):
        """Defines the protocol's exports around the editor's code and returns the module's top level: `start`
        (statements seeing `root`, the owned `Element` binding `_start` received, and `store`)
        runs before the record is made from `fields` (name → value, owned ones moved: `v.move()`), then the
        document opens and the first frame runs; `sync` and `file_reply` (seeing `request`, `status`, `pointer`,
        `length`) as the protocol says; `stop` runs before the record is dropped."""
        builder = self.builder
        kit = self.kit
        use = builder.use
        assert self.has_frame, "an app has a frame (app.frame)"
        # the exports
        fin = self._module()
        self.top_level = fin
        own_values = [
            entry("store", kit.call_method(use("store"), "move", builder.tuple())),
            entry("root", kit.call_method(use("root"), "move", builder.tuple())),
            entry("document_copy", kit.call("bytes_new", builder.tuple())),
        ]
        self.entry(
            ["root_handle"],
            "function_start_type",
            builder.sequence(
                builder.let("root", kit.call_method(use("root_handle"), "move", builder.tuple())),
                self.ui_call("init", use("root")),
                builder.let("store", kit.library_call("state", "store_new")),
                builder.let("frame_closure_value", builder.call(kit.lower_use("frame_closure"), builder.record())),
                # the editor's statements, in this scope: their bindings are the record's field values
                *(start["variant"]["seq"] if "seq" in start["variant"] else [start]),
                builder.let(
                    "app_record",
                    kit.call(
                        "app_new",
                        builder.record(
                            *own_values,
                            *[entry(name, value) for name, value in fields.items()],
                        ),
                    ),
                ),
                kit.set(
                    self.cell(),
                    kit.call("app_option_some", kit.call_method(use("app_record"), "move", builder.tuple())),
                ),
                kit.call(
                    "doc_open", *self.text_arguments("app_document_name"), *self.text_arguments("app_document_key")
                ),
                # the frame handler, owned by editor_ui's frame state until `stop`
                self.ui_call("frame_set", kit.call_method(use("frame_closure_value"), "move", builder.tuple())),
                self.ui_call("invalidate"),
            ),
        )
        self._export(
            "stop",
            [],
            "function_void_type",
            builder.sequence(
                self.ui_call("frame_clear"),
                self.with_app(stop),
                # the app drops with the value the cell held
                kit.set(self.cell(), kit.call("app_option_none")),
            ),
        )
        self._export(
            "alloc",
            ["size"],
            "function_allocate_type",
            builder.return_(kit.library_call("memory", "memory_allocate", use("size"))),
        )
        self._export(
            "doc_ptr",
            [],
            "function_return_pointer_type",
            self.with_app(
                kit.set(self.field("document_copy"), kit.library_call("state", "store_document", self.store())),
                kit.return_(
                    kit.value_copy(
                        builder.field(kit.bytes_string(self.field("document_copy")), "data"), "type_pointer_u8"
                    )
                ),
            ),
        )
        self._export(
            "doc_len",
            [],
            "function_return_length_type",
            self.with_app(kit.return_(kit.value_copy(builder.field(self.field("document_copy"), "len"), "type_usize"))),
        )
        self._export(
            "on_doc",
            ["pointer", "length"],
            "function_document_type",
            self.with_app(
                *self.host_text("text"),
                kit.library_call(
                    "state",
                    "store_load",
                    self.store(),
                    use("text"),
                ),
                sync,
                self.ui_call("invalidate"),
            ),
        )
        self._export(
            "on_level",
            ["pointer", "length", "redo"],
            "function_level_type",
            self.with_app(
                *self.host_text("text"),
                kit.library_call(
                    "state",
                    "store_level",
                    self.store(),
                    use("text"),
                    kit.not_equal(use("redo"), builder.number(0)),
                ),
                sync,
                self.ui_call("invalidate"),
            ),
        )
        self._export(
            "on_fs",
            ["request_tag", "status_integer", "pointer", "length"],
            "function_file_type",
            self.with_app(
                *self.file_status_of(use("status_integer")),
                *(self.file_request_of(use("request_tag")) if self.file_requests else []),
                file_reply,
                kit.if_(
                    kit.not_(kit.is_null(use("pointer"))), kit.library_call("memory", "memory_free", use("pointer"))
                ),
                self.ui_call("invalidate"),
            ),
        )
        for export in self.exports:
            self._export(*export)
        self.top_level.append(
            builder.let(
                "app_render",
                target_builder.module_must(
                    builder, builder.call_method_no_argument(builder.use("llvm_module"), "render")
                ),
            )
        )
        self.top_level.append(
            builder.return_(
                builder.call(
                    builder.field(builder.use("editor"), "build"),
                    build_argument(builder, builder.use("app_render"), self.name, self.input, self.output),
                )
            )
        )
        return self.top_level

    # --- staged ---

    def host_text(self, name):
        """Statements binding `name` to new `bytes` holding the host's buffer `pointer` of `length` bytes (copied), then
        freeing the buffer (the protocol hands it over)."""
        builder, kit = self.builder, self.kit
        return [
            builder.let(name, kit.call("bytes_new", builder.tuple())),
            kit.call_method(builder.use(name), "extend", kit.string_of(builder.use("pointer"), builder.use("length"))),
            kit.library_call("memory", "memory_free", builder.use("pointer")),
        ]

    def file_status_of(self, status_integer):
        """Statements binding `status` to the `file_status` of the protocol's integer `status_integer` (another value
        traps: the host's contract)."""
        builder = self.builder
        kit = self.kit

        def status_constant(variant):
            return component.constant(builder, kit, "file_status", variant)

        return [
            kit.if_(
                kit.or_(kit.less(status_integer, builder.number(0)), kit.greater(status_integer, builder.number(1))),
                component.trap(builder),
            ),
            builder.let(
                "status",
                kit.if_else(
                    kit.equal(status_integer, builder.number(0)), status_constant("ok"), status_constant("failed")
                ),
            ),
        ]

    def cell(self):
        """The global cell's place: the option of the owned app record."""
        kit = self.kit
        return self.builder.field(
            self.builder.module_builder.as_(kit.global_pointer("app_cell"), kit.lower_use("cell_raw")), "app"
        )

    def with_app(self, *body):
        """A statement running `body` with the app record borrowed mutably as `__app` (`field`): a handler's or an
        export's run; no app (before `_start`, after `stop`) traps."""
        builder = self.builder
        return builder.match_of(
            self.cell(),
            "__app",
            None,
            entry("some", builder.sequence(*body)),
            entry("none", component.trap(builder)),
        )

    def function(self, name, body_):
        """A dependency `name(__app)` running `body_` over the app record borrowed mutably (`field` reaches it), for
        code several handlers or exports run (`function_call`)."""
        self.kit.dependency(self.module_statements, name, ["__app"], ["app_mut"], "type_void", body_)

    def function_call(self, name):
        """A call of the dependency `name` (`function`) in a handler's or an export's run."""
        return self.kit.call(name, self.builder.use("__app"))

    def field(self, name):
        """A field of the app record (`fields`, plus the record's own), in a handler's or an export's run."""
        return self.builder.field(self.builder.use("__app"), name)

    def store(self):
        return self.field("store")

    def child(self, name):
        """The owned interface value of the implementation `name` (`implement`) over the app's cell handle, for the
        component taking it (the upcast's result, owned)."""
        kit = self.kit
        assert self.implementations.count(name) == 1, name
        return kit.call(name + "_upcast", kit.cast(kit.global_pointer("app_cell"), "type_pointer_void"))

    def string(self, name):
        """The text `name` as a `str` value."""
        kit = self.kit
        return kit.string_constant(name)

    def text_arguments(self, name):
        """The text `name` as (ptr(u8), usize) host-import arguments."""
        return [self.kit.c_string(name), self.kit.c_string_length(name)]

    def ui_call(self, function, *arguments):
        return self.kit.library_call("ui", function, *arguments)

    def commit(self):
        """Commits the store's changes: an undo level for merman when anything changed."""
        builder = self.builder
        kit = self.kit
        use = builder.use
        return kit.if_(
            kit.library_call("state", "store_commit", self.store()),
            builder.let("level", kit.library_call("state", "store_level_text", self.store())),
            kit.call("doc_edit", *kit.string_arguments(kit.bytes_string(use("level")))),
        )
