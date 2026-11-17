"""Shared shape of the editor's component modules (llvm target): their imports, the bindings of a library's exported
names, record and vec types over the ecosystem's libraries, enumerations and their constants, and the trap
intrinsic. A component is one module level: every name it binds is reached from its staged bodies by one lowering.
"""

from ..collections import record_wasm
from ..eco_mb import p
from ..llvm.kit import Kit
from ..target_mb import LLVM

RECORD_PARTS = ["t", "own", "raw", "ref", "mut", "make"]
VEC_PARTS = ["t", "own", "raw", "new", "ref", "mut"]


def imports(e, x, *pairs):
    """Binds each (name, file) as a local import."""
    for name, file in pairs:
        x.append(e.let(name, e.import_local(name, file)))


def use(e, x, module, names):
    """Binds `names` from the imported `module` under the same names."""
    for n in names:
        x.append(e.let(n, e.fld(e.v(module), n)))


def record(e, x, name, fields):
    """A record type `name` over `fields` ((field, type binding) pairs; record-llvm.atz under `record`): binds
    `<name>_t` (owned), `_own`, `_raw`, `_ref`, `_mut` and `_make` (the constructor)."""
    x.append(
        e.let(
            name + "_r",
            e.call(
                e.fld(e.v("record"), "type"),
                e.rec(p("fields", e.rec(*[p(f, e.v(t)) for f, t in fields]))),
            ),
        )
    )
    for f in RECORD_PARTS:
        x.append(
            e.let(
                name + "_" + f,
                e.fld(e.v(name + "_r"), {"t": "type", "make": "new"}.get(f, f)),
            )
        )


def shared_record(e, x, name, fields):
    """A component's state `name` over `fields`: an owned record (record-llvm.atz) in a cell (cell-llvm.atz, under
    `cell`) shared by reference count (shared-llvm.atz, under `shared`): `shared(cell(record))`, Rust's
    `Rc<RefCell<T>>`. Binds `<name>_t` (an owner of the shared state), `<name>_sref` (a borrow of an owner),
    `<name>_ref`/`<name>_mut` (the record's borrow types: what the operations over the state take), `<name>_snew`
    (over an owned record), `<name>_rec_make` (the record from its fields), `<name>_clone` (another owner from a
    `<name>_sref`) and `<name>_rguard`/`<name>_wguard` (the cell's reader and writer over a borrow of the cell). The component owns
    one owner and every closure it registers another (`share`), so the state lives while any of them does; code
    reaches the record only through a guard (`guarded`), so no two mutable views of it ever exist: taking a writer
    while any guard lives traps."""
    x.append(
        e.let(
            name + "_rec_r",
            e.call(e.fld(e.v("record"), "type"), e.rec(p("fields", e.rec(*[p(f, e.v(t)) for f, t in fields])))),
        )
    )
    for f, g in [("rec_t", "type"), ("ref", "ref"), ("mut", "mut"), ("rec_make", "new")]:
        x.append(e.let(name + "_" + f, e.fld(e.v(name + "_rec_r"), g)))
    x.append(e.let(name + "_cell_r", e.call(e.fld(e.v("cell"), "type"), e.v(name + "_rec_t"))))
    for f, g in [("cnew", "new"), ("rguard", "read"), ("wguard", "write")]:
        x.append(e.let(name + "_" + f, e.fld(e.v(name + "_cell_r"), g)))
    x.append(e.let(name + "_sh", e.call(e.fld(e.v("shared"), "type"), e.fld(e.v(name + "_cell_r"), "type"))))
    for f, g in [("t", "type"), ("sref", "ref"), ("snew", "new"), ("clone", "clone")]:
        x.append(e.let(name + "_" + f, e.fld(e.v(name + "_sh"), g)))


def shared_cell(e, x, name, value_t):
    """A value of the type binding `value_t` in a cell, shared by reference count (`shared(cell(value))`, as
    `shared_record` without the record): binds `<name>_t` (an owner), `<name>_sref`, `<name>_cnew`, `<name>_snew`,
    `<name>_clone` and `<name>_rguard`/`<name>_wguard` (the reader and writer; a guard's `get()` is the value in
    place)."""
    x.append(e.let(name + "_cell_r", e.call(e.fld(e.v("cell"), "type"), e.v(value_t))))
    for f, g in [("cnew", "new"), ("rguard", "read"), ("wguard", "write")]:
        x.append(e.let(name + "_" + f, e.fld(e.v(name + "_cell_r"), g)))
    x.append(e.let(name + "_sh", e.call(e.fld(e.v("shared"), "type"), e.fld(e.v(name + "_cell_r"), "type"))))
    for f, g in [("t", "type"), ("sref", "ref"), ("snew", "new"), ("clone", "clone")]:
        x.append(e.let(name + "_" + f, e.fld(e.v(name + "_sh"), g)))


def shared_value(e, k, name, value):
    """Staged expression: a new shared `name` cell (`shared_cell`), an owner, holding `value` (moved)."""
    return e.call(k.lo(name + "_snew"), e.call(k.lo(name + "_cnew"), value))


def notify(e, k, name, owner, arg):
    """Staged statement: the callable in the shared `name` cell `owner` (`shared_cell` over a closure) called with
    `arg`, its writer held for the call (the caller holds no guard the callee takes)."""
    return e.seq(
        e.let("__cb", e.call(k.lo(name + "_wguard"), e.call(e.fld(owner, "get"), e.tup()))),
        e.call(e.fld(e.call(e.fld(e.v("__cb"), "get"), e.tup()), "call"), arg),
    )


def locked(e, k, name, owner, bind, kind, value, returns):
    """Staged body: `value` (an expression over `bind`, the record of the shared `name` state `owner` under its
    reader or writer, `guarded`) computed in a block, so the borrow and then the guard end with it, and returned
    when `returns` (else run as a statement)."""
    if not returns:
        return e.seq(*guarded(e, k, name, owner, bind, kind), value)
    return e.ret(e.mb.labeled("__lk", e.seq(*guarded(e, k, name, owner, bind, kind), e.mb.return_to("__lk", value))))


def made_under(e, k, name, owner, bind, out_t, names, *stmts):
    """Staged expression: `stmts` run over `bind`, the record of the shared `name` state `owner` under its writer
    (`guarded`), in a block yielding the owned values they bound under `names` as a record of the type binding
    `out_t` (`llvm.record` of those fields): the block ends the borrow and the guard, so the caller can move the
    owner afterwards (into its component record, say)."""
    out = e.mb.as_(e.rec(*[p(n, e.v(n)) for n in names]), k.lo(out_t))
    return e.mb.labeled("__mu", e.seq(*guarded(e, k, name, owner, bind), *stmts, e.mb.return_to("__mu", out)))


def notifying_closure(e, k, make, name, extra=()):
    """Staged expression: the owned closure of the constructor `make` over a share of the shared `name` state (its
    owner bound as `<name>_o`) and of the editor's callable (`chg_o`), plus `extra` captures ((name, value) pairs)."""
    captures = [p(name, share(e, k, name, e.v(name + "_o"))), *[p(n, val) for n, val in extra]]
    captures.append(p("chg", share(e, k, "chg", e.v("chg_o"))))
    return closure(e, k, make, e.rec(*captures))


def shared_new(e, k, name, fields):
    """Staged expression: a new shared `name` state (`shared_record`), an owner, holding `fields` ((field, value)
    pairs, owned values moved)."""
    record_ = e.call(k.lo(name + "_rec_make"), e.rec(*[p(f, val) for f, val in fields]))
    return e.call(k.lo(name + "_snew"), e.call(k.lo(name + "_cnew"), record_))


def share(e, k, name, ref):
    """Staged expression: another owner of the shared `name` state `ref` (an owner, or a borrow of one)."""
    return e.call(k.lo(name + "_clone"), ref)


def guarded(e, k, name, owner, bind, kind="mut"):
    """Statements binding `bind` to the record of the shared `name` state `owner` (an owner, or a borrow of one) as
    `<name>_mut` (a writer held as `<bind>_g`) or, for `kind` "ref", `<name>_ref` (a reader); the guard is released
    where the enclosing block ends. A guard taken while a writer lives (or a writer while any guard lives) traps:
    code holding one must not call back into anything that takes the state again."""
    guard = name + ("_wguard" if kind == "mut" else "_rguard")
    return [
        e.let(bind + "_g", e.call(k.lo(guard), e.call(e.fld(owner, "get"), e.tup()))),
        e.let(bind, e.mb.as_(e.call(e.fld(e.v(bind + "_g"), "get"), e.tup()), k.lo(name + "_" + kind))),
    ]


class StateKit(Kit):
    """The kit of a module over the shared state `state` (`shared_record`): each dependency named in `ops` (the
    module's exported operations over its state, the first parameter `<state>_ref` or `_mut`) is defined as
    `<op>_in` over the record, and the module's own calls (`call`) reach that one: code inside the module already
    holds the state's guard. `finish(x)` defines the exported `op`s themselves, over a borrow of an owner
    (`<state>_sref`), each holding the state's reader (for a `_ref` first parameter) or writer for the call."""

    def __init__(self, e, state, ops):
        super().__init__(e)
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
        e = self.e
        for op, params, types, ret, kind in self.defined:
            call_ = Kit.call(self, op + "_in", e.v("__s"), *[e.v(pn) for pn in params[1:]])
            Kit.dep(
                self,
                x,
                op,
                [params[0] + "_o"] + params[1:],
                [self.state + "_sref"] + types[1:],
                ret,
                locked(e, self, self.state, e.v(params[0] + "_o"), "__s", kind, call_, ret != "t_void"),
            )


def _lib_type(e, x, name, lib, arg):
    """A collection type `name` from the library `lib`'s `type` over `arg`: binds `<name>_t`, `_own`, `_raw`,
    `_new`, `_ref`, `_mut`."""
    x.append(e.let(name + "_r", e.call(e.fld(e.v(lib), "type"), arg)))
    for f in VEC_PARTS:
        x.append(e.let(name + "_" + f, e.fld(e.v(name + "_r"), "type" if f == "t" else f)))


def vec(e, x, name, elem, lib="vec"):
    """A vec (or idmap: `lib`) type `name` of the element type binding `elem`."""
    _lib_type(e, x, name, lib, e.v(elem))


def map_(e, x, name, key, value):
    """A map type `name` from the type binding `key` to `value` (map-llvm.atz under `map`)."""
    _lib_type(e, x, name, "map", e.tup(e.v(key), e.v(value)))


def enum(e, x, name, variants):
    """An enumeration `name` (enum-llvm.atz under `enum`) of `variants`: binds `<name>_t`, a constructor
    `<name>_<variant>` per variant (`constant` calls one) and `<name>_of_index` (the variant at an index, an
    option)."""
    x.append(e.let(name, e.call(e.fld(e.v("enum"), "type"), e.tup(*[e.s(v) for v in variants]))))
    x.append(e.let(name + "_t", e.fld(e.v(name), "type")))
    x.append(e.let(name + "_of_index", e.fld(e.v(name), "of_index")))
    for v in variants:
        x.append(e.let(name + "_" + v, e.call_m(e.fld(e.v(name), "make"), "get", e.s(v))))


def white(e, k, alpha):
    """White at `alpha` as an `rgba_t` (editor-types), in a staged body."""
    return e.mb.as_(e.tup(e.n(1), e.n(1), e.n(1), alpha), k.lo("rgba_t"))


def constant(e, k, name, variant):
    """The enumeration constant `variant` of `name`, in a staged body."""
    return e.call(k.lo(name + "_" + variant), e.tup())


def closure(e, k, name, capture):
    """An owned closure (an owned temporary, for a control or a listener that takes it): the constructor `name` over
    the `capture` record (a component's state among its fields as another owner of it, `share`: the closure never
    reaches freed state, and it holds no bare pointer)."""
    return e.call(k.lo(name), capture)


def with_entry(e, k, map_, key, bind, kind, elem, *body):
    """A statement running `body` with `bind` a borrow (`kind`: `ref` or `mut`) of the `elem` value under `key` in
    the map `map_` (one the order lists is in the map: a missing key traps)."""
    return e.match_of(
        k.m(map_, "get", key),
        "__pl",
        None,
        p(
            "some",
            e.seq(e.let(bind, getattr(k, kind)(k.at(e.v("__pl"), 0), elem)), *body),
        ),
        p("none", trap(e)),
    )


def trap(e):
    """The llvm trap, in a staged body."""
    return e.call(e.lower(e.fld(e.v("llvm"), "trap")), e.tup())


def check_utf8(k, e, s, text):
    """Test statements: the `str` or byte buffer `s` (fields `len`, method `at`) holds exactly the UTF-8 of `text`
    (one check per byte, plus the length)."""
    b = text.encode()
    out = [k.check(k.eq(e.fld(s, "len"), e.n(len(b))))]
    for i, c in enumerate(b):
        out.append(k.check(k.eq(e.mb.as_(k.m(s, "at", e.n(i)), k.lo("t_i32")), e.n(c))))
    return out


RECORD_FILE = record_wasm.FILES[LLVM]
