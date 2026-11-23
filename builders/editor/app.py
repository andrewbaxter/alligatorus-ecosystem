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

LIBS = [
    ("math", math_llvm.FILE),
    ("mem", editor_mem.FILE),
    ("json", editor_json.FILE),
    ("state", editor_state.FILE),
    ("ui", editor_ui.FILE),
    ("types", editor_types.FILE),
    ("option", "option-llvm.atz"),
]

FN_TYPES = {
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
    def __init__(self, builder, doc_name, doc_key, libs, fields):
        """`libs`: further (binding, file) imports; `fields`: the editor's record fields, a list of (name, type)
        where the type is a binding name at the record's level (`t_i32`, `t_f64`, an editor-ui type, or a type an
        imported library exports as `<lib>.<name>`, written `"lib.name"`)."""
        self.builder = builder
        self.k = Kit(builder)
        self.doc_name = doc_name
        self.doc_key = doc_key
        self.texts = {}
        self.fields = list(fields)
        self.has_frame = False
        self.pre = []
        self.impls = []
        self.exports = []
        self.libs = LIBS + list(libs)
        self.reqs = []
        k = self.k
        # The module's statements: the module, the types, the host functions' types, the libraries' types and the
        # app record, then the exports.
        x = []
        k.bind(x)
        x.append(builder.let("wasm32", builder.import_local("wasm32", "llvm-wasm32.atz")))
        x.append(platform_let(builder))
        x.append(builder.let("m", builder.call(builder.field(builder.use("llvm"), "new"), builder.tuple())))
        x.append(builder.let("editor", builder.import_local("editor", EDITOR_FILE)))
        for name, (params, ret) in FN_TYPES.items():
            x.append(builder.let(name, k.fn_t(params, ret)))
        for name in HOST:
            x.append(builder.let(name + "_t", builder.field(builder.field(builder.use("editor"), "fn_types"), name)))
        x.append(builder.let("record", builder.import_local("record", record_lib.FILE)))
        x.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE)))
        for name, file in self.libs:
            x.append(builder.let(name, builder.import_local(name, file)))
        for n in UI_TYPES:
            x.append(builder.let(n, builder.field(builder.use("ui"), n)))
        for n in TYPES_NAMES:
            x.append(builder.let(n, builder.field(builder.use("types"), n)))
        x.append(builder.let("enum", builder.import_local("enum", "enum-llvm.atz")))
        x.append(builder.let("iface", builder.import_local("iface", iface_lib.FILE)))
        # the file protocol's status (`on_fs`)
        component.enum(builder, x, "fs_status", ["ok", "failed"])
        # `_start` takes the pane's element owned.
        x.append(builder.let("fn_start_t", k.fn_t(["el_t"], "t_void")))
        self.x = x
        self.text("app_doc_name", doc_name)
        self.text("app_doc_key", doc_key)

    def _type(self, ty):
        """A type by its binding name at the level it is used (`t_i32`, an editor-ui type, or `lib.name`)."""
        builder = self.builder
        if "." in ty:
            lib, name = ty.split(".", 1)
            return builder.field(builder.use(lib), name)
        return builder.use(ty)

    def _module(self):
        """The module's statements so far with the app record (whose fields are known once the handlers are), the
        host imports, the app cell and the editor's own module-level statements (`pre`).
        """
        builder = self.builder
        x = self.x
        field_type = self._type
        record_fields = OWN_FIELDS + self.fields + [STORE_FIELD]
        x.append(
            builder.let(
                "app_r",
                builder.call(
                    builder.field(builder.use("record"), "type"),
                    builder.record(
                        entry(
                            "fields",
                            builder.record(*[entry(name, field_type(ty)) for name, ty in record_fields]),
                        )
                    ),
                ),
            )
        )
        for f in ["t", "new", "ref", "mut"]:
            x.append(builder.let("app_" + f, builder.field(builder.use("app_r"), "type" if f == "t" else f)))
        x.append(builder.let("closure", builder.import_local("closure", closure_lib.FILE)))
        for name in HOST:
            x.append(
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
        x.append(
            builder.let("app_opt_r", builder.call(builder.field(builder.use("option"), "type"), builder.use("app_t")))
        )
        for f, g in [("t", "type"), ("mut", "mut"), ("some", "some"), ("none", "none")]:
            x.append(builder.let("app_opt_" + f, builder.field(builder.use("app_opt_r"), g)))
        x.append(
            builder.let(
                "cell_s",
                builder.call(
                    builder.field(builder.use("llvm"), "record"), builder.record(entry("app", builder.use("app_opt_t")))
                ),
            )
        )
        x.append(
            builder.let("cell_lay", builder.call(builder.field(builder.use("record"), "over"), builder.use("cell_s")))
        )
        x.append(builder.let("cell_raw", builder.field(builder.use("cell_lay"), "raw")))
        x.append(
            builder.let(
                "app_cell",
                builder.call(
                    builder.field(builder.use("llvm"), "alloc_dep"),
                    builder.record(entry("name", builder.string("app_cell")), entry("ty", builder.use("cell_s"))),
                ),
            )
        )
        return x + self.pre

    # --- module level ---

    def text(self, name, text):
        """A module-level text constant `name`."""
        if name in self.texts:
            assert self.texts[name] == text, name
            return
        self.texts[name] = text
        self.k.text(self.pre, name, text)

    def let(self, name, expr):
        """A module-level constant `name` (level three) the staged code lowers."""
        self.pre.append(self.builder.let(name, expr))

    def enum(self, name, variants):
        """A module-level enumeration `name` of `variants` (`component.enum`; `component.constant` in staged code)."""
        component.enum(self.builder, self.pre, name, variants)

    def requests(self, reqs):
        """The editor's file requests, `reqs` a list of (name, protocol tag): the enumeration `fs_req` of the names;
        `fs_req_tag(name)` is a request's tag for `fs_write`, and `fs` (`finish`) sees the request as `req`.
        """
        self.reqs = list(reqs)
        self.enum("fs_req", [name for name, _ in self.reqs])

    def fs_req_tag(self, name):
        """The protocol tag of the request `name`, in staged code."""
        return self.k.i32(dict(self.reqs)[name])

    def fs_req_of(self, tag):
        """Statements binding `req` to the request of the protocol tag `tag` (another tag traps: the host echoes
        what `fs_write` was given)."""
        builder = self.builder
        k = self.k
        known = k.b(False)
        for _, t in self.reqs:
            known = k.or_(known, k.eq(tag, builder.number(t)))
        out = component.constant(builder, k, "fs_req", self.reqs[-1][0])
        for name, t in reversed(self.reqs[:-1]):
            out = k.if_else(k.eq(tag, builder.number(t)), component.constant(builder, k, "fs_req", name), out)
        return [k.if_(k.not_(known), component.trap(builder)), builder.let("req", out)]

    def implement(self, name, iface, methods):
        """The app's implementation `name` of the interface `iface` (its declared type, a `lib.name` binding):
        `methods` lists (method, parameter name, parameter type, body) for every method (results void); each is a
        dependency `<name>_<method>(self, param)` over the cell handle, its body seeing the parameter under its name.
        `child(name)` is the owned interface value."""
        builder = self.builder
        v = builder.use
        for method, param, param_type, body_ in methods:
            self.k.dep(
                self.pre,
                name + "_" + method,
                ["self", param],
                ["t_pv", param_type],
                "t_void",
                self.with_app(body_),
            )
        # the upcast under its own name (`<name>_up` would be the `up` method's dependency), bound here so the
        # closures defined after it (event bodies) can take the child
        self.pre.append(
            builder.let(
                name + "_upcast",
                builder.field(
                    builder.call(
                        builder.field(v("iface"), "impl"),
                        builder.record(
                            entry("iface", self._type(iface)),
                            # over the cell's address: the implementations own nothing (the app is the cell's)
                            entry("self", v("t_pv")),
                            entry(
                                "methods",
                                builder.record(*[entry(m, v(name + "_" + m)) for m, *_ in methods]),
                            ),
                        ),
                    ),
                    "upcast",
                ),
            )
        )
        self.impls.append(name)

    def export(self, name, params, fn_type, body_):
        """An export `name` of the editor's own (parameter names, the binding name of its function type); its body is
        labeled `fn` (kit.ret). Defined by `finish`, after the protocol's."""
        self.exports.append((name, params, fn_type, body_))

    def _export(self, name, params, fn_type, body_):
        """An export `name` (parameter names, the binding name of its function type), defined now (`finish`)."""
        builder = self.builder
        self.fin.append(
            builder.call(
                builder.field(builder.use("wasm32"), "export_host_fn"),
                builder.record(
                    entry("mod", builder.use("m")),
                    entry("name", builder.string(name)),
                    *self._fn_fields(params, fn_type, body_),
                ),
            )
        )

    def entry(self, params, fn_type, body_):
        """The entry point `_start` (the platform's `main_fn`), as `export`."""
        builder = self.builder
        self.fin.append(
            builder.call(
                builder.field(builder.use("platform"), "main_fn"),
                builder.record(entry("mod", builder.use("m")), *self._fn_fields(params, fn_type, body_)),
            )
        )

    def _fn_fields(self, params, fn_type, body_):
        builder = self.builder
        return [
            entry("params", builder.tuple(*[builder.string(pn) for pn in params])),
            entry("ty", builder.use(fn_type)),
            entry("body", builder.stage(self.k.fn_body([body_]))),
        ]

    def closure(self, name, callable_t, param, body_, owned):
        """A closure `name` without captures of the signature `callable_t`, its body seeing the argument as
        `param` (moved into it when `owned`; labeled `fn`: kit.ret); `cb(name)` is its callable.
        """
        builder = self.builder
        arg = self.k.m(builder.use("arg"), "move", builder.tuple()) if owned else builder.use("arg")
        self.pre.append(
            builder.let(
                name + "_cb",
                builder.field(
                    builder.call(
                        builder.field(builder.use("closure"), "new"),
                        builder.record(
                            entry("callable", builder.use(callable_t)),
                            entry("capture", builder.record()),
                            entry(
                                "body",
                                builder.stage(
                                    builder.sequence(
                                        builder.let(param, arg),
                                        self.with_app(self.k.fn_body([body_])),
                                    )
                                ),
                            ),
                        ),
                    ),
                    "make",
                ),
            )
        )

    def event(self, name, body_, callable_t="ev_cb_t"):
        """A handler `name` a control or component calls with the owned event (released when the handler returns),
        which `body_` sees as `ev` (its reference: a raw handle of the event's interface, an `Event` for
        editor-ui's `ev_cb_t`, a `KeyboardEvent` for `key_cb_t`, ...: `callable_t` the handler's callable);
        `handler(name)` makes its closures.
        """
        self.closure(name, callable_t, "ev", body_, True)

    def handler(self, name):
        """A fresh owned closure of the handler `name` (`event`), for a control or a component."""
        builder = self.builder
        return builder.call(self.k.lo(name + "_cb"), builder.record())

    def frame(self, body_):
        """The handler `frame(time)` run on each animation frame editor-ui.atz was asked for (`invalidate`: every
        listener's event, every protocol entry, and a component working over frames ask), from `_start` until
        `stop`."""
        builder = self.builder
        self.has_frame = True
        self.closure("frame", "frame_cb_t", "time", builder.sequence(self.ui("frame_begin"), body_), False)

    def finish(self, start, fields, sync, fs, stop):
        """Defines the protocol's exports around the editor's code and returns the module's top level: `start`
        (statements seeing `root`, the owned `Element` binding `_start` received, and `st`)
        runs before the record is made from `fields` (name → value, owned ones moved: `v.move()`), then the
        document opens and the first frame runs; `sync` and `fs` (seeing `req`, `status`, `ptr`, `len`) as the
        protocol says; `stop` runs before the record is dropped."""
        builder = self.builder
        k = self.k
        v = builder.use
        assert self.has_frame, "an app has a frame (app.frame)"
        # the exports
        fin = self._module()
        self.fin = fin
        own_values = [
            entry("st", k.m(v("st"), "move", builder.tuple())),
            entry("root", k.m(v("root"), "move", builder.tuple())),
            entry("doc_out", k.call("bytes_new", builder.tuple())),
        ]
        self.entry(
            ["r"],
            "fn_start_t",
            builder.sequence(
                builder.let("root", k.m(v("r"), "move", builder.tuple())),
                self.ui("init", v("root")),
                builder.let("st", k.lib("state", "st_new")),
                builder.let("frame_v", builder.call(k.lo("frame_cb"), builder.record())),
                # the editor's statements, in this scope: their bindings are the record's field values
                *(start["variant"]["seq"] if "seq" in start["variant"] else [start]),
                builder.let(
                    "a",
                    k.call(
                        "app_new",
                        builder.record(
                            *own_values,
                            *[entry(name, value) for name, value in fields.items()],
                        ),
                    ),
                ),
                k.set(self.cell(), k.call("app_opt_some", k.m(v("a"), "move", builder.tuple()))),
                k.call("doc_open", *self.ts("app_doc_name"), *self.ts("app_doc_key")),
                # the frame handler, owned by editor-ui's frame state until `stop`
                self.ui("frame_set", k.m(v("frame_v"), "move", builder.tuple())),
                self.ui("invalidate"),
            ),
        )
        self._export(
            "stop",
            [],
            "fn_void_t",
            builder.sequence(
                self.ui("frame_clear"),
                self.with_app(stop),
                # the app drops with the value the cell held
                k.set(self.cell(), k.call("app_opt_none")),
            ),
        )
        self._export("alloc", ["n"], "fn_alloc_t", builder.return_(k.lib("mem", "mem_alloc", v("n"))))
        self._export(
            "doc_ptr",
            [],
            "fn_ret_ptr_t",
            self.with_app(
                k.set(self.g("doc_out"), k.lib("state", "st_doc", self.st())),
                k.ret(k.val(builder.field(k.bytes_str(self.g("doc_out")), "data"), "t_pu8")),
            ),
        )
        self._export(
            "doc_len",
            [],
            "fn_ret_len_t",
            self.with_app(k.ret(k.val(builder.field(self.g("doc_out"), "len"), "t_usize"))),
        )
        self._export(
            "on_doc",
            ["ptr", "len"],
            "fn_doc_t",
            self.with_app(
                *self.host_text("text"),
                k.lib(
                    "state",
                    "st_load",
                    self.st(),
                    v("text"),
                ),
                sync,
                self.ui("invalidate"),
            ),
        )
        self._export(
            "on_level",
            ["ptr", "len", "redo"],
            "fn_level_t",
            self.with_app(
                *self.host_text("text"),
                k.lib(
                    "state",
                    "st_level",
                    self.st(),
                    v("text"),
                    k.ne(v("redo"), builder.number(0)),
                ),
                sync,
                self.ui("invalidate"),
            ),
        )
        self._export(
            "on_fs",
            ["req_tag", "status_i", "ptr", "len"],
            "fn_fs_t",
            self.with_app(
                *self.fs_status_of(v("status_i")),
                *(self.fs_req_of(v("req_tag")) if self.reqs else []),
                fs,
                k.if_(k.not_(k.is_null(v("ptr"))), k.lib("mem", "mem_free", v("ptr"))),
                self.ui("invalidate"),
            ),
        )
        for export in self.exports:
            self._export(*export)
        self.fin.append(
            builder.return_(
                builder.call(
                    builder.field(builder.use("editor"), "build"),
                    tm.module_must(builder, builder.call_method_no_argument(builder.use("m"), "render")),
                )
            )
        )
        return self.fin

    # --- staged ---

    def host_text(self, name):
        """Statements binding `name` to new `bytes` holding the host's buffer `ptr` of `len` bytes (copied), then
        freeing the buffer (the protocol hands it over)."""
        builder, k = self.builder, self.k
        return [
            builder.let(name, k.call("bytes_new", builder.tuple())),
            k.m(builder.use(name), "extend", k.str_of(builder.use("ptr"), builder.use("len"))),
            k.lib("mem", "mem_free", builder.use("ptr")),
        ]

    def fs_status_of(self, status_i):
        """Statements binding `status` to the `fs_status` of the protocol's integer `status_i` (another value traps:
        the host's contract)."""
        builder = self.builder
        k = self.k

        def c(variant):
            return component.constant(builder, k, "fs_status", variant)

        return [
            k.if_(k.or_(k.lt(status_i, builder.number(0)), k.gt(status_i, builder.number(1))), component.trap(builder)),
            builder.let("status", k.if_else(k.eq(status_i, builder.number(0)), c("ok"), c("failed"))),
        ]

    def cell(self):
        """The global cell's place: the option of the owned app record."""
        k = self.k
        return self.builder.field(self.builder.module_builder.as_(k.gptr("app_cell"), k.lo("cell_raw")), "app")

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

    def g(self, name):
        """A field of the app record (`fields`, plus the record's own), in a handler's or an export's run."""
        return self.builder.field(self.builder.use("__app"), name)

    def st(self):
        return self.g("st")

    def child(self, name):
        """The owned interface value of the implementation `name` (`implement`) over the app's cell handle, for the
        component taking it (the upcast's result, owned)."""
        k = self.k
        assert self.impls.count(name) == 1, name
        return k.call(name + "_upcast", k.cast(k.gptr("app_cell"), "t_pv"))

    def s(self, name):
        """The text `name` as a `str` value."""
        k = self.k
        return k.sconst(name)

    def ts(self, name):
        """The text `name` as (ptr(u8), usize) host-import arguments."""
        return [self.k.cstr(name), self.k.clen(name)]

    def ui(self, f, *args):
        return self.k.lib("ui", f, *args)

    def commit(self):
        """Commits the store's changes: an undo level for merman when anything changed."""
        builder = self.builder
        k = self.k
        v = builder.use
        return k.if_(
            k.lib("state", "st_commit", self.st()),
            builder.let("level", k.lib("state", "st_level_text", self.st())),
            k.call("doc_edit", *k.sargs(k.bytes_str(v("level")))),
        )
