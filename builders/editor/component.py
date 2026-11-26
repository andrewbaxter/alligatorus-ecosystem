"""Shared shape of the editor's component modules (llvm target): their imports, the bindings of a library's exported
names, record and vec types over the ecosystem's libraries, enumerations and their constants, and the trap
intrinsic. A component is one module level: every name it binds is reached from its staged bodies by one lowering.
"""

from ..collections import record as record_lib
from ..source_builder import entry
from ..llvm.kit import Kit

RECORD_PARTS = ["type", "ref", "mut", "make"]
VEC_PARTS = ["type", "new", "ref", "mut"]


def imports(builder, statements, *pairs):
    """Binds each (name, file) as a local import."""
    for name, file in pairs:
        statements.append(builder.let(name, builder.import_local(name, file)))


def import_names(builder, statements, module, names):
    """Binds `names` from the imported `module` under the same names."""
    for name in names:
        statements.append(builder.let(name, builder.field(builder.use(module), name)))


def record(builder, statements, name, fields):
    """A record type `name` over `fields` ((field, type binding) pairs; record_llvm.atz under `record`): binds
    `<name>_type` (owned), `_ref`, `_mut` and `_make` (the constructor, its result owned)."""
    statements.append(
        builder.let(
            name + "_definition",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    entry("fields", builder.record(*[entry(part, builder.use(type_)) for part, type_ in fields]))
                ),
            ),
        )
    )
    for part in RECORD_PARTS:
        statements.append(
            builder.let(
                name + "_" + part,
                builder.field(builder.use(name + "_definition"), {"type": "type", "make": "new"}.get(part, part)),
            )
        )


def shared_record(builder, statements, name, fields):
    """A component's state `name` over `fields`: an owned record (record_llvm.atz) in a cell (cell_llvm.atz, under
    `cell`) shared by reference count (shared_llvm.atz, under `shared`): `shared(cell(record))`, Rust's
    `Rc<RefCell<T>>`. Binds `<name>_type` (an owner of the shared state), `<name>_shared_ref` (a borrow of an owner),
    `<name>_ref`/`<name>_mut` (the record's borrow types: what the operations over the state take), `<name>_shared_new`
    (over an owned record), `<name>_record_make` (the record from its fields), `<name>_clone` (another owner from a
    `<name>_shared_ref`) and `<name>_read_guard`/`<name>_write_guard` (the cell's reader and writer over a borrow of the
    cell). The component owns
    one owner and every closure it registers another (`share`), so the state lives while any of them does; code
    reaches the record only through a guard (`guarded`), so no two mutable views of it ever exist: taking a writer
    while any guard lives traps."""
    statements.append(
        builder.let(
            name + "_record_definition",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(
                    entry("fields", builder.record(*[entry(part, builder.use(type_)) for part, type_ in fields]))
                ),
            ),
        )
    )
    for part, key in [("record_type", "type"), ("ref", "ref"), ("mut", "mut"), ("record_make", "new")]:
        statements.append(builder.let(name + "_" + part, builder.field(builder.use(name + "_record_definition"), key)))
    statements.append(
        builder.let(
            name + "_cell_definition",
            builder.call(builder.field(builder.use("cell"), "type"), builder.use(name + "_record_type")),
        )
    )
    for part, key in [("cell_new", "new"), ("read_guard", "read"), ("write_guard", "write")]:
        statements.append(builder.let(name + "_" + part, builder.field(builder.use(name + "_cell_definition"), key)))
    statements.append(
        builder.let(
            name + "_shared_definition",
            builder.call(
                builder.field(builder.use("shared"), "type"),
                builder.field(builder.use(name + "_cell_definition"), "type"),
            ),
        )
    )
    for part, key in [("type", "type"), ("shared_ref", "ref"), ("shared_new", "new"), ("clone", "clone")]:
        statements.append(builder.let(name + "_" + part, builder.field(builder.use(name + "_shared_definition"), key)))


def shared_cell(builder, statements, name, value_type):
    """A value of the type binding `value_type` in a cell, shared by reference count (`shared(cell(value))`, as
    `shared_record` without the record): binds `<name>_type` (an owner), `<name>_shared_ref`, `<name>_cell_new`,
    `<name>_shared_new`, `<name>_clone` and `<name>_read_guard`/`<name>_write_guard` (the reader and writer; a guard's
    `get()` is the value in place)."""
    statements.append(
        builder.let(
            name + "_cell_definition", builder.call(builder.field(builder.use("cell"), "type"), builder.use(value_type))
        )
    )
    for part, key in [("cell_new", "new"), ("read_guard", "read"), ("write_guard", "write")]:
        statements.append(builder.let(name + "_" + part, builder.field(builder.use(name + "_cell_definition"), key)))
    statements.append(
        builder.let(
            name + "_shared_definition",
            builder.call(
                builder.field(builder.use("shared"), "type"),
                builder.field(builder.use(name + "_cell_definition"), "type"),
            ),
        )
    )
    for part, key in [("type", "type"), ("shared_ref", "ref"), ("shared_new", "new"), ("clone", "clone")]:
        statements.append(builder.let(name + "_" + part, builder.field(builder.use(name + "_shared_definition"), key)))


def shared_value(builder, kit, name, value):
    """Staged expression: a new shared `name` cell (`shared_cell`), an owner, holding `value` (moved)."""
    return builder.call(kit.lower_use(name + "_shared_new"), builder.call(kit.lower_use(name + "_cell_new"), value))


def notify(builder, kit, name, owner, argument):
    """Staged statement: the callable in the shared `name` cell `owner` (`shared_cell` over a closure) called with
    `arg`, its writer held for the call (the caller holds no guard the callee takes)."""
    return builder.sequence(
        builder.let(
            "__callable",
            builder.call(
                kit.lower_use(name + "_write_guard"), builder.call(builder.field(owner, "get"), builder.tuple())
            ),
        ),
        builder.call(
            builder.field(builder.call(builder.field(builder.use("__callable"), "get"), builder.tuple()), "call"),
            argument,
        ),
    )


def locked(builder, kit, name, owner, bind, kind, value, returns):
    """Staged body: `value` (an expression over `bind`, the record of the shared `name` state `owner` under its
    reader or writer, `guarded`) computed in a block, so the borrow and then the guard end with it, and returned
    when `returns` (else run as a statement)."""
    if not returns:
        return builder.sequence(*guarded(builder, kit, name, owner, bind, kind), value)
    return builder.return_(
        builder.module_builder.labeled(
            "__locked",
            builder.sequence(
                *guarded(builder, kit, name, owner, bind, kind), builder.module_builder.return_to("__locked", value)
            ),
        )
    )


def made_under(builder, kit, name, owner, bind, out_type, names, *statements):
    """Staged expression: `stmts` run over `bind`, the record of the shared `name` state `owner` under its writer
    (`guarded`), in a block yielding the owned values they bound under `names` as a record of the type binding
    `out_type` (`llvm.record` of those fields): the block ends the borrow and the guard, so the caller can move the
    owner afterwards (into its component record, say)."""
    out = builder.module_builder.as_(
        builder.record(*[entry(name, builder.use(name)) for name in names]), kit.lower_use(out_type)
    )
    return builder.module_builder.labeled(
        "__made",
        builder.sequence(
            *guarded(builder, kit, name, owner, bind), *statements, builder.module_builder.return_to("__made", out)
        ),
    )


def notifying_closure(builder, kit, make, name, extra=()):
    """Staged expression: the owned closure of the constructor `make` over a share of the shared `name` state (its
    owner bound as `<name>_owner`) and of the editor's callable (`change_owner`), plus `extra` captures ((name, value)
    pairs).
    """
    captures = [
        entry(name, share(builder, kit, name, builder.use(name + "_owner"))),
        *[entry(name, value) for name, value in extra],
    ]
    captures.append(entry("change", share(builder, kit, "change", builder.use("change_owner"))))
    return closure(builder, kit, make, builder.record(*captures))


def shared_new(builder, kit, name, fields):
    """Staged expression: a new shared `name` state (`shared_record`), an owner, holding `fields` ((field, value)
    pairs, owned values moved)."""
    record_ = builder.call(
        kit.lower_use(name + "_record_make"), builder.record(*[entry(field, value) for field, value in fields])
    )
    return builder.call(kit.lower_use(name + "_shared_new"), builder.call(kit.lower_use(name + "_cell_new"), record_))


def share(builder, kit, name, ref):
    """Staged expression: another owner of the shared `name` state `ref` (an owner, or a borrow of one)."""
    return builder.call(kit.lower_use(name + "_clone"), ref)


def guarded(builder, kit, name, owner, bind, kind="mut"):
    """Statements binding `bind` to the record of the shared `name` state `owner` (an owner, or a borrow of one) as
    `<name>_mut` (a writer held as `<bind>_guard`) or, for `kind` "ref", `<name>_ref` (a reader); the guard is released
    where the enclosing block ends. A guard taken while a writer lives (or a writer while any guard lives) traps:
    code holding one must not call back into anything that takes the state again."""
    guard = name + ("_write_guard" if kind == "mut" else "_read_guard")
    return [
        builder.let(
            bind + "_guard",
            builder.call(kit.lower_use(guard), builder.call(builder.field(owner, "get"), builder.tuple())),
        ),
        builder.let(
            bind,
            builder.module_builder.as_(
                builder.call(builder.field(builder.use(bind + "_guard"), "get"), builder.tuple()),
                kit.lower_use(name + "_" + kind),
            ),
        ),
    ]


class StateKit(Kit):
    """The kit of a module over the shared state `state` (`shared_record`): each dependency named in `ops` (the
    module's exported operations over its state, the first parameter `<state>_ref` or `_mut`) is defined as
    `<op>_inner` over the record, and the module's own calls (`call`) reach that one: code inside the module already
    holds the state's guard. `finish(x)` defines the exported `op`s themselves, over a borrow of an owner
    (`<state>_shared_ref`), each holding the state's reader (for a `_ref` first parameter) or writer for the call."""

    def __init__(self, builder, state, ops):
        super().__init__(builder)
        self.state = state
        self.ops = set(ops)
        self.defined = []

    def dependency(self, out, name, parameters, parameter_types, return_type, *statements):
        if name not in self.ops:
            super().dependency(out, name, parameters, parameter_types, return_type, *statements)
            return
        kind = {self.state + "_ref": "ref", self.state + "_mut": "mut"}.get(parameter_types[0])
        if kind is None:
            raise ValueError(f"{name}: an operation over {self.state} takes it first (its _ref or _mut)")
        self.defined.append((name, parameters, parameter_types, return_type, kind))
        super().dependency(out, name + "_inner", parameters, parameter_types, return_type, *statements)

    def call(self, function, *arguments):
        return super().call(function + "_inner" if function in self.ops else function, *arguments)

    def finish(self, statements):
        missing = self.ops - {name for name, *_ in self.defined}
        if missing:
            raise ValueError(f"operations over {self.state} never defined: {sorted(missing)}")
        builder = self.builder
        for operation, parameters, types, return_type, kind in self.defined:
            operation_call = Kit.call(
                self,
                operation + "_inner",
                builder.use("__state"),
                *[builder.use(parameter_name) for parameter_name in parameters[1:]],
            )
            Kit.dependency(
                self,
                statements,
                operation,
                [parameters[0] + "_owner"] + parameters[1:],
                [self.state + "_shared_ref"] + types[1:],
                return_type,
                locked(
                    builder,
                    self,
                    self.state,
                    builder.use(parameters[0] + "_owner"),
                    "__state",
                    kind,
                    operation_call,
                    return_type != "type_void",
                ),
            )


def _lib_type(builder, statements, name, library, argument):
    """A collection type `name` from the library `library`'s `type` over `arg`: binds `<name>_type`, `_new`,
    `_ref`, `_mut`."""
    statements.append(
        builder.let(name + "_definition", builder.call(builder.field(builder.use(library), "type"), argument))
    )
    for part in VEC_PARTS:
        statements.append(
            builder.let(
                name + "_" + part, builder.field(builder.use(name + "_definition"), "type" if part == "type" else part)
            )
        )


def vec(builder, statements, name, element, library="vec"):
    """A vec (or idmap: `library`) type `name` of the element type binding `element`."""
    _lib_type(builder, statements, name, library, builder.use(element))


def map_(builder, statements, name, key, value):
    """A map type `name` from the type binding `key` to `value` (map_llvm.atz under `map`)."""
    _lib_type(builder, statements, name, "map", builder.tuple(builder.use(key), builder.use(value)))


def enum(builder, statements, name, variants):
    """An enumeration `name` (enum_llvm.atz under `enum`) of `variants`: binds `<name>_type`, a constructor
    `<name>_<variant>` per variant (`constant` calls one) and `<name>_of_index` (the variant at an index, an
    option)."""
    statements.append(
        builder.let(
            name,
            builder.call(
                builder.field(builder.use("enum"), "type"),
                builder.tuple(*[builder.string(variant) for variant in variants]),
            ),
        )
    )
    statements.append(builder.let(name + "_type", builder.field(builder.use(name), "type")))
    statements.append(builder.let(name + "_of_index", builder.field(builder.use(name), "of_index")))
    for variant in variants:
        statements.append(
            builder.let(
                name + "_" + variant,
                builder.call_method(builder.field(builder.use(name), "make"), "get", builder.string(variant)),
            )
        )


def white(builder, kit, alpha):
    """White at `alpha` as an `rgba_type` (editor_types), in a staged body."""
    return builder.module_builder.as_(
        builder.tuple(builder.number(1), builder.number(1), builder.number(1), alpha), kit.lower_use("rgba_type")
    )


def constant(builder, kit, name, variant):
    """The enumeration constant `variant` of `name`, in a staged body."""
    return builder.call(kit.lower_use(name + "_" + variant), builder.tuple())


def closure(builder, kit, name, capture):
    """An owned closure (an owned temporary, for a control or a listener that takes it): the constructor `name` over
    the `capture` record (a component's state among its fields as another owner of it, `share`: the closure never
    reaches freed state, and it holds no bare pointer)."""
    return builder.call(kit.lower_use(name), capture)


def with_entry(builder, kit, map_, key, bind, kind, element, *body):
    """A statement running `body` with `bind` a borrow (`kind`: `ref` or `mut`) of the `element` value under `key` in
    the map `map_` (one the order lists is in the map: a missing key traps)."""
    return builder.match_of(
        kit.call_method(map_, "get", key),
        "__payload",
        None,
        entry(
            "some",
            builder.sequence(
                builder.let(bind, getattr(kit, kind)(kit.at(builder.use("__payload"), 0), element)), *body
            ),
        ),
        entry("none", trap(builder)),
    )


def trap(builder):
    """The llvm trap, in a staged body."""
    return builder.call(builder.lower(builder.field(builder.use("llvm"), "trap")), builder.tuple())


def check_utf8(kit, builder, value, text):
    """Test statements: the `str` or byte buffer `s` (fields `len`, method `at`) holds exactly the UTF-8 of `text`
    (one check per byte, plus the length)."""
    encoded = text.encode()
    out = [kit.check(kit.equal(builder.field(value, "len"), builder.number(len(encoded))))]
    for i, byte in enumerate(encoded):
        out.append(
            kit.check(
                kit.equal(
                    builder.module_builder.as_(
                        kit.call_method(value, "at", builder.number(i)), kit.lower_use("type_i32")
                    ),
                    builder.number(byte),
                )
            )
        )
    return out


RECORD_FILE = record_lib.FILE
