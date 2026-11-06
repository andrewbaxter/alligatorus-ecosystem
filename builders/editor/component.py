"""Shared shape of the editor's component modules (wat target): their imports, the bindings of a library's exported
names, record and vec types over the ecosystem's libraries, enumerations and their constants, and the trap
intrinsic. A component is one module level: every name it binds is reached from its staged bodies by one lowering.
"""

from ..collections import record_wasm
from ..eco_mb import p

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
    """A record type `name` over `fields` ((field, type binding) pairs; record-wasm.atz under `record`): binds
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
    """A record type `name` over `fields` whose values are owned by reference count (shared-wasm.atz under `shared`
    over the struct `wasm.record(fields)`, which keeps the count itself): binds `<name>_s` (the struct),
    `<name>_raw` (the handle), `<name>_t` (the owned handle, an owner), `_own`, `_ref`, `_mut`, `_new` (the
    constructor: an owner out) and `_clone` (another owner from a borrow). A component's state is such a record:
    the component owns one handle, every closure it registers owns another (`share`), so the state lives while any
    of them does and no closure holds a bare pointer."""
    x.append(
        e.let(
            name + "_s",
            e.call(
                e.fld(e.v("wasm"), "record"), e.rec(*[p(f, e.v(t)) for f, t in fields])
            ),
        )
    )
    x.append(
        e.let(
            name + "_sh",
            e.call(
                e.fld(e.v("shared"), "type"),
                e.rec(p("struct", e.v(name + "_s")), p("destroy", e.stage(e.seq()))),
            ),
        )
    )
    for f in ["t", "own", "ref", "mut", "raw", "new", "clone"]:
        x.append(
            e.let(name + "_" + f, e.fld(e.v(name + "_sh"), "type" if f == "t" else f))
        )


def shared_new(e, k, name, fields):
    """Staged expression: a new shared `name` record (`shared_record`), an owner, holding `fields` ((field, value)
    pairs, owned values moved)."""
    return e.call(k.lo(name + "_new"), e.rec(*[p(f, val) for f, val in fields]))


def share(e, k, name, ref):
    """Staged expression: another owner of the shared `name` record `ref` (a borrow of one)."""
    return e.call(k.lo(name + "_clone"), ref)


def _lib_type(e, x, name, lib, arg):
    """A collection type `name` from the library `lib`'s `type` over `arg`: binds `<name>_t`, `_own`, `_raw`,
    `_new`, `_ref`, `_mut`."""
    x.append(e.let(name + "_r", e.call(e.fld(e.v(lib), "type"), arg)))
    for f in VEC_PARTS:
        x.append(
            e.let(name + "_" + f, e.fld(e.v(name + "_r"), "type" if f == "t" else f))
        )


def vec(e, x, name, elem, lib="vec"):
    """A vec (or idmap: `lib`) type `name` of the element type binding `elem`."""
    _lib_type(e, x, name, lib, e.v(elem))


def map_(e, x, name, key, value):
    """A map type `name` from the type binding `key` to `value` (map-wasm.atz under `map`)."""
    _lib_type(e, x, name, "map", e.tup(e.v(key), e.v(value)))


def enum(e, x, name, variants):
    """An enumeration `name` (enum-wasm.atz under `enum`) of `variants`: binds `<name>_t`, a constructor
    `<name>_<variant>` per variant (`constant` calls one) and `<name>_of_index` (the variant at an index, an
    option)."""
    x.append(
        e.let(
            name, e.call(e.fld(e.v("enum"), "type"), e.tup(*[e.s(v) for v in variants]))
        )
    )
    x.append(e.let(name + "_t", e.fld(e.v(name), "type")))
    x.append(e.let(name + "_of_index", e.fld(e.v(name), "of_index")))
    for v in variants:
        x.append(
            e.let(name + "_" + v, e.call_m(e.fld(e.v(name), "make"), "get", e.s(v)))
        )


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
            e.seq(
                e.let(bind, getattr(k, kind)(e.mb.field(e.v("__pl"), e.n(0)), elem)),
                *body
            ),
        ),
        p("none", trap(e)),
    )


def trap(e):
    """The wasm trap, in a staged body."""
    return e.call(e.lower(e.fld(e.v("wasm"), "trap")), e.tup())


def check_utf8(k, e, s, text):
    """Test statements: the `str` or byte buffer `s` (fields `len`, method `at`) holds exactly the UTF-8 of `text`
    (one check per byte, plus the length)."""
    b = text.encode()
    out = [k.check(k.eq(e.fld(s, "len"), e.n(len(b))))]
    for i, c in enumerate(b):
        out.append(k.check(k.eq(e.mb.as_(k.m(s, "at", e.n(i)), k.lo("t_i32")), e.n(c))))
    return out


RECORD_FILE = record_wasm.FILE
