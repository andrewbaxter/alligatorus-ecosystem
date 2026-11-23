"""Shared shape of the editor's component modules (llvm target): their imports, the bindings of a library's exported
names, record and vec types over the ecosystem's libraries, enumerations and their constants, and the trap
intrinsic. A component is one module level: every name it binds is reached from its staged bodies by one lowering.
"""

from ..collections import record as record_lib
from ..eco_mb import entry
from ..llvm.kit import Kit

RECORD_PARTS = ["t", "ref", "mut", "make"]
VEC_PARTS = ["t", "new", "ref", "mut"]


def imports(builder, x, *pairs):
    """Binds each (name, file) as a local import."""
    for name, file in pairs:
        x.append(builder.let(name, builder.import_local(name, file)))


def use(builder, x, module, names):
    """Binds `names` from the imported `module` under the same names."""
    for n in names:
        x.append(builder.let(n, builder.field(builder.use(module), n)))


def record(builder, x, name, fields):
    """A record type `name` over `fields` ((field, type binding) pairs; record-llvm.atz under `record`): binds
    `<name>_t` (owned), `_ref`, `_mut` and `_make` (the constructor, its result owned)."""
    x.append(
        builder.let(
            name + "_r",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(entry("fields", builder.record(*[entry(f, builder.use(t)) for f, t in fields]))),
            ),
        )
    )
    for f in RECORD_PARTS:
        x.append(
            builder.let(
                name + "_" + f,
                builder.field(builder.use(name + "_r"), {"t": "type", "make": "new"}.get(f, f)),
            )
        )


def shared_record(builder, x, name, fields):
    """A component's state `name` over `fields`: an owned record (record-llvm.atz) in a cell (cell-llvm.atz, under
    `cell`) shared by reference count (shared-llvm.atz, under `shared`): `shared(cell(record))`, Rust's
    `Rc<RefCell<T>>`. Binds `<name>_t` (an owner of the shared state), `<name>_sref` (a borrow of an owner),
    `<name>_ref`/`<name>_mut` (the record's borrow types: what the operations over the state take), `<name>_snew`
    (over an owned record), `<name>_rec_make` (the record from its fields), `<name>_clone` (another owner from a
    `<name>_sref`) and `<name>_rguard`/`<name>_wguard` (the cell's reader and writer over a borrow of the cell). The
    component owns
    one owner and every closure it registers another (`share`), so the state lives while any of them does; code
    reaches the record only through a guard (`guarded`), so no two mutable views of it ever exist: taking a writer
    while any guard lives traps."""
    x.append(
        builder.let(
            name + "_rec_r",
            builder.call(
                builder.field(builder.use("record"), "type"),
                builder.record(entry("fields", builder.record(*[entry(f, builder.use(t)) for f, t in fields]))),
            ),
        )
    )
    for f, g in [("rec_t", "type"), ("ref", "ref"), ("mut", "mut"), ("rec_make", "new")]:
        x.append(builder.let(name + "_" + f, builder.field(builder.use(name + "_rec_r"), g)))
    x.append(
        builder.let(
            name + "_cell_r", builder.call(builder.field(builder.use("cell"), "type"), builder.use(name + "_rec_t"))
        )
    )
    for f, g in [("cnew", "new"), ("rguard", "read"), ("wguard", "write")]:
        x.append(builder.let(name + "_" + f, builder.field(builder.use(name + "_cell_r"), g)))
    x.append(
        builder.let(
            name + "_sh",
            builder.call(
                builder.field(builder.use("shared"), "type"), builder.field(builder.use(name + "_cell_r"), "type")
            ),
        )
    )
    for f, g in [("t", "type"), ("sref", "ref"), ("snew", "new"), ("clone", "clone")]:
        x.append(builder.let(name + "_" + f, builder.field(builder.use(name + "_sh"), g)))


def shared_cell(builder, x, name, value_t):
    """A value of the type binding `value_t` in a cell, shared by reference count (`shared(cell(value))`, as
    `shared_record` without the record): binds `<name>_t` (an owner), `<name>_sref`, `<name>_cnew`, `<name>_snew`,
    `<name>_clone` and `<name>_rguard`/`<name>_wguard` (the reader and writer; a guard's `get()` is the value in
    place)."""
    x.append(
        builder.let(name + "_cell_r", builder.call(builder.field(builder.use("cell"), "type"), builder.use(value_t)))
    )
    for f, g in [("cnew", "new"), ("rguard", "read"), ("wguard", "write")]:
        x.append(builder.let(name + "_" + f, builder.field(builder.use(name + "_cell_r"), g)))
    x.append(
        builder.let(
            name + "_sh",
            builder.call(
                builder.field(builder.use("shared"), "type"), builder.field(builder.use(name + "_cell_r"), "type")
            ),
        )
    )
    for f, g in [("t", "type"), ("sref", "ref"), ("snew", "new"), ("clone", "clone")]:
        x.append(builder.let(name + "_" + f, builder.field(builder.use(name + "_sh"), g)))


def shared_value(builder, k, name, value):
    """Staged expression: a new shared `name` cell (`shared_cell`), an owner, holding `value` (moved)."""
    return builder.call(k.lo(name + "_snew"), builder.call(k.lo(name + "_cnew"), value))


def notify(builder, k, name, owner, arg):
    """Staged statement: the callable in the shared `name` cell `owner` (`shared_cell` over a closure) called with
    `arg`, its writer held for the call (the caller holds no guard the callee takes)."""
    return builder.sequence(
        builder.let(
            "__cb", builder.call(k.lo(name + "_wguard"), builder.call(builder.field(owner, "get"), builder.tuple()))
        ),
        builder.call(
            builder.field(builder.call(builder.field(builder.use("__cb"), "get"), builder.tuple()), "call"), arg
        ),
    )


def locked(builder, k, name, owner, bind, kind, value, returns):
    """Staged body: `value` (an expression over `bind`, the record of the shared `name` state `owner` under its
    reader or writer, `guarded`) computed in a block, so the borrow and then the guard end with it, and returned
    when `returns` (else run as a statement)."""
    if not returns:
        return builder.sequence(*guarded(builder, k, name, owner, bind, kind), value)
    return builder.return_(
        builder.module_builder.labeled(
            "__lk",
            builder.sequence(
                *guarded(builder, k, name, owner, bind, kind), builder.module_builder.return_to("__lk", value)
            ),
        )
    )


def made_under(builder, k, name, owner, bind, out_t, names, *stmts):
    """Staged expression: `stmts` run over `bind`, the record of the shared `name` state `owner` under its writer
    (`guarded`), in a block yielding the owned values they bound under `names` as a record of the type binding
    `out_t` (`llvm.record` of those fields): the block ends the borrow and the guard, so the caller can move the
    owner afterwards (into its component record, say)."""
    out = builder.module_builder.as_(builder.record(*[entry(n, builder.use(n)) for n in names]), k.lo(out_t))
    return builder.module_builder.labeled(
        "__mu",
        builder.sequence(
            *guarded(builder, k, name, owner, bind), *stmts, builder.module_builder.return_to("__mu", out)
        ),
    )


def notifying_closure(builder, k, make, name, extra=()):
    """Staged expression: the owned closure of the constructor `make` over a share of the shared `name` state (its
    owner bound as `<name>_o`) and of the editor's callable (`chg_o`), plus `extra` captures ((name, value) pairs)."""
    captures = [entry(name, share(builder, k, name, builder.use(name + "_o"))), *[entry(n, val) for n, val in extra]]
    captures.append(entry("chg", share(builder, k, "chg", builder.use("chg_o"))))
    return closure(builder, k, make, builder.record(*captures))


def shared_new(builder, k, name, fields):
    """Staged expression: a new shared `name` state (`shared_record`), an owner, holding `fields` ((field, value)
    pairs, owned values moved)."""
    record_ = builder.call(k.lo(name + "_rec_make"), builder.record(*[entry(f, val) for f, val in fields]))
    return builder.call(k.lo(name + "_snew"), builder.call(k.lo(name + "_cnew"), record_))


def share(builder, k, name, ref):
    """Staged expression: another owner of the shared `name` state `ref` (an owner, or a borrow of one)."""
    return builder.call(k.lo(name + "_clone"), ref)


def guarded(builder, k, name, owner, bind, kind="mut"):
    """Statements binding `bind` to the record of the shared `name` state `owner` (an owner, or a borrow of one) as
    `<name>_mut` (a writer held as `<bind>_g`) or, for `kind` "ref", `<name>_ref` (a reader); the guard is released
    where the enclosing block ends. A guard taken while a writer lives (or a writer while any guard lives) traps:
    code holding one must not call back into anything that takes the state again."""
    guard = name + ("_wguard" if kind == "mut" else "_rguard")
    return [
        builder.let(bind + "_g", builder.call(k.lo(guard), builder.call(builder.field(owner, "get"), builder.tuple()))),
        builder.let(
            bind,
            builder.module_builder.as_(
                builder.call(builder.field(builder.use(bind + "_g"), "get"), builder.tuple()), k.lo(name + "_" + kind)
            ),
        ),
    ]


class StateKit(Kit):
    """The kit of a module over the shared state `state` (`shared_record`): each dependency named in `ops` (the
    module's exported operations over its state, the first parameter `<state>_ref` or `_mut`) is defined as
    `<op>_in` over the record, and the module's own calls (`call`) reach that one: code inside the module already
    holds the state's guard. `finish(x)` defines the exported `op`s themselves, over a borrow of an owner
    (`<state>_sref`), each holding the state's reader (for a `_ref` first parameter) or writer for the call."""

    def __init__(self, builder, state, ops):
        super().__init__(builder)
        self.state = state
        self.ops = set(ops)
        self.defined = []

    def dep(self, out, name, params, param_types, ret, *stmts):
        if name not in self.ops:
            super().dep(out, name, params, param_types, ret, *stmts)
            return
        kind = {self.state + "_ref": "ref", self.state + "_mut": "mut"}.get(param_types[0])
        if kind is None:
            raise ValueError(f"{name}: an operation over {self.state} takes it first (its _ref or _mut)")
        self.defined.append((name, params, param_types, ret, kind))
        super().dep(out, name + "_in", params, param_types, ret, *stmts)

    def call(self, f, *args):
        return super().call(f + "_in" if f in self.ops else f, *args)

    def finish(self, x):
        missing = self.ops - {name for name, *_ in self.defined}
        if missing:
            raise ValueError(f"operations over {self.state} never defined: {sorted(missing)}")
        builder = self.builder
        for op, params, types, ret, kind in self.defined:
            call_ = Kit.call(self, op + "_in", builder.use("__s"), *[builder.use(pn) for pn in params[1:]])
            Kit.dep(
                self,
                x,
                op,
                [params[0] + "_o"] + params[1:],
                [self.state + "_sref"] + types[1:],
                ret,
                locked(builder, self, self.state, builder.use(params[0] + "_o"), "__s", kind, call_, ret != "t_void"),
            )


def _lib_type(builder, x, name, lib, arg):
    """A collection type `name` from the library `lib`'s `type` over `arg`: binds `<name>_t`, `_new`,
    `_ref`, `_mut`."""
    x.append(builder.let(name + "_r", builder.call(builder.field(builder.use(lib), "type"), arg)))
    for f in VEC_PARTS:
        x.append(builder.let(name + "_" + f, builder.field(builder.use(name + "_r"), "type" if f == "t" else f)))


def vec(builder, x, name, elem, lib="vec"):
    """A vec (or idmap: `lib`) type `name` of the element type binding `elem`."""
    _lib_type(builder, x, name, lib, builder.use(elem))


def map_(builder, x, name, key, value):
    """A map type `name` from the type binding `key` to `value` (map-llvm.atz under `map`)."""
    _lib_type(builder, x, name, "map", builder.tuple(builder.use(key), builder.use(value)))


def enum(builder, x, name, variants):
    """An enumeration `name` (enum-llvm.atz under `enum`) of `variants`: binds `<name>_t`, a constructor
    `<name>_<variant>` per variant (`constant` calls one) and `<name>_of_index` (the variant at an index, an
    option)."""
    x.append(
        builder.let(
            name,
            builder.call(
                builder.field(builder.use("enum"), "type"), builder.tuple(*[builder.string(v) for v in variants])
            ),
        )
    )
    x.append(builder.let(name + "_t", builder.field(builder.use(name), "type")))
    x.append(builder.let(name + "_of_index", builder.field(builder.use(name), "of_index")))
    for v in variants:
        x.append(
            builder.let(
                name + "_" + v, builder.call_method(builder.field(builder.use(name), "make"), "get", builder.string(v))
            )
        )


def white(builder, k, alpha):
    """White at `alpha` as an `rgba_t` (editor-types), in a staged body."""
    return builder.module_builder.as_(
        builder.tuple(builder.number(1), builder.number(1), builder.number(1), alpha), k.lo("rgba_t")
    )


def constant(builder, k, name, variant):
    """The enumeration constant `variant` of `name`, in a staged body."""
    return builder.call(k.lo(name + "_" + variant), builder.tuple())


def closure(builder, k, name, capture):
    """An owned closure (an owned temporary, for a control or a listener that takes it): the constructor `name` over
    the `capture` record (a component's state among its fields as another owner of it, `share`: the closure never
    reaches freed state, and it holds no bare pointer)."""
    return builder.call(k.lo(name), capture)


def with_entry(builder, k, map_, key, bind, kind, elem, *body):
    """A statement running `body` with `bind` a borrow (`kind`: `ref` or `mut`) of the `elem` value under `key` in
    the map `map_` (one the order lists is in the map: a missing key traps)."""
    return builder.match_of(
        k.m(map_, "get", key),
        "__pl",
        None,
        entry(
            "some",
            builder.sequence(builder.let(bind, getattr(k, kind)(k.at(builder.use("__pl"), 0), elem)), *body),
        ),
        entry("none", trap(builder)),
    )


def trap(builder):
    """The llvm trap, in a staged body."""
    return builder.call(builder.lower(builder.field(builder.use("llvm"), "trap")), builder.tuple())


def check_utf8(k, builder, s, text):
    """Test statements: the `str` or byte buffer `s` (fields `len`, method `at`) holds exactly the UTF-8 of `text`
    (one check per byte, plus the length)."""
    b = text.encode()
    out = [k.check(k.eq(builder.field(s, "len"), builder.number(len(b))))]
    for i, c in enumerate(b):
        out.append(
            k.check(k.eq(builder.module_builder.as_(k.m(s, "at", builder.number(i)), k.lo("t_i32")), builder.number(c)))
        )
    return out


RECORD_FILE = record_lib.FILE
