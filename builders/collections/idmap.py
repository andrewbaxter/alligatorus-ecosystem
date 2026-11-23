"""idmap-llvm.atz: maps from i32 ids to values whose ids stay in ascending order (over map-llvm.atz, vec-llvm.atz,
record-llvm.atz and option-llvm.atz).

`idmap.type(value)` yields `{type, ref, mut, new}` for a constant value type `value` (one map-llvm.atz takes): `new()`
yields an owned empty map (destructor.atz). An idmap is a record (record-llvm.atz's `over`, the struct
`{map, order}`) holding the owned map and the owned vec of its ids in ascending order: `new` allocates it and moves a
new map and a new order into its fields, the methods reach them as the fields' in-place uses (mutable borrows), and
dropping an owned idmap is the record's destroy (the map, destroying the values, and the order dropped, then the
record freed). The idmap handle's representation is the record's struct pointer (`over(S).ptr`), viewed as the
record handle for its fields. On an idmap value: `len` is a read-only place; `get(id)` is the map's `get` (option.atz:
`some` of the value's place, a borrow for a value with a destructor); `put(id, v)` stores `v` under `id` (taken when it
has a destructor), adding the id to the order when new; `remove(id)` → i1 (whether it was present) takes the id out of
both; `index_of(id)` is the id's position in the order as an `option(usize)` (none when absent); `id_at(i)` is the id at
position `i` (a `usize`) (traps outside the order). The methods are dependencies (`idmap_<value>_index`, `_find`,
`_put`, `_remove`, `_new`, `_free`), got by a module when its code first uses them.
"""

from .. import target_mb as tm
from ..core import errs, values
from ..eco_mb import p
from ..memory import destructor, readonly
from ..memory.destructor import (
    floor_join,
    floor_none,
    levels_dispatch,
    levels_impl,
    refuse_borrow_part,
)
from ..target_mb import (
    TargetLlvm,
    a,
    bind_value_aspects,
    body,
    const_fn,
    conv,
    cve_has,
    cve_t,
    drop_i,
    err_cve,
    fail_ret,
    fn_type_of,
    func_dep,
    graft,
    handle_methods,
    handle_type,
    has_b,
    ident_of,
    in_,
    loc,
    owner_result,
    ret_m,
    self_v,
    tuple_elements,
    ty,
    ty_desc,
    up,
    xx,
)
from .vec import const_type_arg

FILE = "idmap-llvm.atz"

# A dependency body made in the const function's host body: two stages below the module, one below the host's locals.
BODY_MOD = 2
BODY_SETUP = 1
FIELDS = [
    "floor",
    "rtt",
    "pst",
    "value",
    "i32",
    "ro_usize",
    "m_find",
    "m_put",
    "m_remove",
]
METHODS = ["index_of", "put", "remove", "get", "id_at"]
KINDS = {
    "index_of": ("shared", "value"),
    "put": ("mut", "value"),
    "remove": ("mut", "value"),
    "get": ("inherit", "borrow"),
    "id_at": ("shared", "value"),
}


def _func_dep(e, name, params, ty_, body_):
    return func_dep(
        e,
        e.lower(e.fld(e.v("lib"), "h_func_dep")),
        e.cat(e.v("name"), e.s("_" + name)),
        params,
        ty_,
        body_,
    )


def _dep(e, name, *args):
    return e.call(up(e, e.v(name), BODY_SETUP), args[0] if len(args) == 1 else e.tup(*args))


def _order(e):
    """The order field of the record `m` (a dependency's parameter): the owned vec's in-place use."""
    return e.fld(e.v("m"), "order")


def _map(e):
    """The map field of the record `m`: the owned map's in-place use."""
    return e.fld(e.v("m"), "map")


def _index_body(e, tg):
    """index(m, id) -> (i1, usize): a binary search of the order: whether `id` is there, and its position or the one
    it would take."""

    def at(found, pos):
        return e.mb.as_(
            e.tup(e.mb.as_(e.b(found), up(e, e.v("i1"), BODY_SETUP)), pos),
            up(e, e.v("ix_t"), BODY_SETUP),
        )

    return e.mb.labeled(
        "fn",
        e.seq(
            e.let("lo", e.mb.as_(e.n(0), up(e, e.v("usize"), BODY_SETUP))),
            e.let("hi", e.mb.as_(e.fld(_order(e), "len"), up(e, e.v("usize"), BODY_SETUP))),
            e.mb.labeled(
                "search",
                e.foreach(
                    tg.loop(e, BODY_MOD),
                    "_",
                    e.seq(
                        e.if_only(
                            e.not_(e.mb.operator_lt(e.v("lo"), e.v("hi"))),
                            e.mb.return_label("search"),
                        ),
                        e.let(
                            "mid",
                            e.mb.operator_div(e.mb.operator_add(e.v("lo"), e.v("hi")), e.n(2)),
                        ),
                        e.let("at", e.call(e.fld(_order(e), "at"), e.v("mid"))),
                        e.if_only(
                            e.eq(e.v("at"), e.v("id")),
                            e.mb.return_to("fn", at(True, e.v("mid"))),
                        ),
                        e.if_else(
                            e.mb.operator_lt(e.v("at"), e.v("id")),
                            e.mb.set(e.v("lo"), e.mb.operator_add(e.v("mid"), e.n(1))),
                            e.mb.set(e.v("hi"), e.v("mid")),
                        ),
                    ),
                ),
            ),
            e.mb.return_to("fn", at(False, e.v("lo"))),
        ),
    )


def _find_body(e, tg):
    """find(m, id) -> option(usize): the id's position in the order, none when absent."""
    return e.seq(
        e.let("r", _dep(e, "m_index", e.v("m"), e.v("id"))),
        e.ret(
            e.if_else(
                e.mb.field(e.v("r"), e.n(0)),
                e.call(up(e, e.v("idx_some"), BODY_SETUP), e.mb.field(e.v("r"), e.n(1))),
                e.call(up(e, e.v("idx_none"), BODY_SETUP), e.tup()),
            )
        ),
    )


def _put_body(e, tg):
    """put(m, id, v): the value into the map (taken when it has a destructor), the id into the order when new."""
    stored = e.if_else(
        up(e, e.v("drops"), BODY_SETUP),
        e.call(e.fld(e.v("v"), "move"), e.tup()),
        e.v("v"),
    )
    return e.seq(
        e.call(e.fld(_map(e), "put"), e.tup(e.v("id"), stored)),
        e.let("r", _dep(e, "m_index", e.v("m"), e.v("id"))),
        e.if_only(
            e.not_(e.mb.field(e.v("r"), e.n(0))),
            e.call(
                e.fld(_order(e), "insert"),
                e.tup(e.mb.field(e.v("r"), e.n(1)), e.v("id")),
            ),
        ),
    )


def _remove_body(e, tg):
    """remove(m, id) -> i1: the id out of the order when present, then out of the map (its result)."""
    return e.seq(
        e.let("r", _dep(e, "m_index", e.v("m"), e.v("id"))),
        e.if_only(
            e.mb.field(e.v("r"), e.n(0)),
            e.seq(
                e.let(
                    "__gone",
                    e.call(e.fld(_order(e), "remove"), e.mb.field(e.v("r"), e.n(1))),
                )
            ),
        ),
        e.ret(e.call(e.fld(_map(e), "remove"), e.v("id"))),
    )


def _new_body(e, tg):
    """new() -> the record: allocated (libc), a new map and a new order moved into its fields (the caller's owning
    constructor owns it)."""
    return e.seq(
        e.let("__p", tg.malloc(e, up(e, e.v("lay_size"), BODY_SETUP), BODY_MOD)),
        e.call(
            up(e, e.v("lay_store"), BODY_SETUP),
            e.tup(
                e.v("__p"),
                e.rec(
                    p("map", e.call(up(e, e.v("map_new"), BODY_SETUP), e.tup())),
                    p("order", e.call(up(e, e.v("ints_new"), BODY_SETUP), e.tup())),
                ),
            ),
        ),
        e.ret(conv(e, up(e, e.v("ptr_cast"), BODY_SETUP), e.v("__p"), up(e, e.v("pst"), BODY_SETUP))),
    )


def _setup(e, out, tg):
    """In the const function's host body: the map and order types over the value (their const functions, run in the
    caller's context), the record holding both, the dependencies and the idmap types; the result constant."""
    label = "idmap.type"
    for name in ["i32", "usize", "i1", "ix_t", "void", "ptr_cast", "ptr_to_int"]:
        out.append(e.let(name, e.lower(e.v(name))))
    out += tm.macros_deferred(
        e,
        label,
        (
            e.fld(e.v("map"), "type"),
            e.tup(e.lower(e.v("i32")), e.lower(e.v("value"))),
            "map",
            ["type"],
            ["new"],
        ),
        (e.fld(e.v("vec"), "type"), e.lower(e.v("i32")), "ints", ["type"], ["new"]),
        (e.fld(e.v("readonly"), "type"), e.lower(e.v("usize")), "ro_usize", None, ()),
        # a position in the order, or none: `index_of`'s result
        (e.fld(e.v("option"), "type"), e.lower(e.v("usize")), "idx", ["type"], ["some", "none"]),
    )
    # the idmap's storage: a record of the owned map and the owned order
    out += tm.macro_types(
        e,
        label,
        e.fld(e.v("record"), "over"),
        e.call(
            up(e, e.fld(e.v("lib"), "record"), BODY_MOD),
            e.rec(p("map", e.lower(e.v("map_type"))), p("order", e.lower(e.v("ints_type")))),
        ),
        "lay",
        ["raw", "ptr"],
        ["store", "destroy", "size"],
    )
    out.append(e.let("rtt", e.v("lay_raw")))
    out.append(e.let("pst", e.v("lay_ptr")))
    lib = e.lower(e.v("lib"))
    for name, params, fn_params, ret, fbody in [
        ("m_index", ("m", "id"), [e.v("rtt"), e.v("i32")], e.v("ix_t"), _index_body),
        ("m_find", ("m", "id"), [e.v("rtt"), e.v("i32")], e.v("idx_type"), _find_body),
        (
            "m_put",
            ("m", "id", "v"),
            [e.v("rtt"), e.v("i32"), e.v("value")],
            e.v("void"),
            _put_body,
        ),
        ("m_remove", ("m", "id"), [e.v("rtt"), e.v("i32")], e.v("i1"), _remove_body),
        ("new", (), [], e.v("pst"), _new_body),
    ]:
        out.append(
            e.let(
                name,
                _func_dep(
                    e,
                    name.replace("m_", ""),
                    params,
                    fn_type_of(e, lib, fn_params, ret),
                    e.stage(fbody(e, tg)),
                ),
            )
        )
    # the destroy: the record's (the owned fields dropped, then the record freed)
    out.append(
        e.let(
            "free",
            _func_dep(
                e,
                "free",
                ("self",),
                fn_type_of(e, lib, [e.v("rtt")], e.v("void")),
                e.call(e.eval_builtin("expr_cell"), e.v("lay_destroy")),
            ),
        )
    )
    out.append(
        e.let(
            "raw",
            e.mb.as_(
                e.call(
                    e.lower(e.fld(e.v("it"), "new")),
                    e.rec(*[p(f, e.v(f)) for f in FIELDS]),
                ),
                e.mb.eval_type(),
            ),
        )
    )
    out.append(
        e.let(
            "owned_r",
            e.call(
                e.lower(e.fld(e.v("destructor"), "h_owning_elems")),
                e.rec(
                    # the map moves (is shared) when its values do
                    p("elems", e.list_new(ty(e), e.v("value"))),
                    p("under", e.v("raw")),
                    p(
                        "destroy",
                        e.stage(
                            e.call(
                                e.lower(e.v("free")),
                                e.mb.as_(e.mb.as_(e.v("self"), e.lower(e.v("pst"))), e.lower(e.v("rtt"))),
                            )
                        ),
                    ),
                    p("new", e.v("new")),
                ),
            ),
        )
    )
    out.append(tm.const_result(e, *[(f, e.fld(e.v("owned_r"), f)) for f in ["type", "ref", "mut", "new"]]))


def _it(e, x):
    """The unowned idmap handle type: over the record's struct pointer (`pst`, the one representation a container's
    layout stores, so an idmap is an element or field like any pointer handle), viewed as the record handle (`rtt`)
    for the fields; it carries the value type, the map and order types and the method dependencies."""
    # The method dependencies (`m_*`) are lowering wrappers.
    fields = [
        p(
            f,
            (
                e.fld(e.v("destructor"), "floor_t")
                if f == "floor"
                else e.mb.eval_value() if f.startswith("m_") else ty(e)
            ),
        )
        for f in FIELDS
    ]

    places = {
        "len": lambda self_as: e.mb.as_(
            e.fld(e.mb.as_(self_as("pst"), e.lower(in_(e, "rtt"))), "order", "len"), e.lower(in_(e, "ro_usize"))
        ),
    }
    handle_type(
        e,
        x,
        "it",
        "it_m",
        "idmap",
        fields,
        places,
        METHODS,
        under="pst",
        desc_expr=e.cat(e.s("idmap("), ty_desc(e, in_(e, "value")), e.s(")")),
        identity="value",
        kinds=KINDS,
        extra_dispatch=[levels_dispatch(e)],
    )
    levels_impl(e, x, "it")

    def dep(kind):
        return e.lower(e.v("m_" + kind))

    def rec_v():
        """The receiver as the record handle (from its representation, the struct's pointer)."""
        return e.mb.as_(self_v(e, "pst"), e.lower(e.v("rtt")))

    def self_part(field):
        """The record field `field` of the receiver: the owned map's or order's in-place use."""
        return e.fld(rec_v(), field)

    def method_body(kind):
        if kind == "index_of":
            return e.call(dep("find"), e.tup(rec_v(), graft(e, a(e, "argument"))))
        if kind == "put":
            return e.call(
                dep("put"),
                e.tup(
                    rec_v(),
                    graft(e, e.call_m(e.v("__put"), "get", e.int_of(0))),
                    graft(e, e.call_m(e.v("__put"), "get", e.int_of(1))),
                ),
            )
        if kind == "remove":
            return e.call(dep("remove"), e.tup(rec_v(), graft(e, a(e, "argument"))))
        if kind == "get":
            return e.call(e.fld(self_part("map"), "get"), graft(e, a(e, "argument")))
        if kind == "id_at":
            return e.call(e.fld(self_part("order"), "at"), graft(e, a(e, "argument")))
        raise AssertionError(kind)

    handle_methods(
        e,
        x,
        "it",
        "it_m",
        fields,
        METHODS,
        method_body,
        method_prelude={"put": tuple_elements(e, "idmap: put takes (id, value)", a(e, "argument"), "__put", 2)},
    )


def module(e):
    tg = TargetLlvm()
    x = []
    tg.imports(e, x, heap=True, libs=("map", "vec", "option", "record"))
    x.append(e.let("destructor", e.import_local("destructor", destructor.FILE_SYS)))
    x.append(e.let("readonly", e.import_local("readonly", readonly.FILE)))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    x.append(e.let("errs", e.import_local("errs", errs.FILE)))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    x.append(e.let("i32", e.fld(e.v("lib"), "i32")))
    x.append(e.let("usize", e.fld(e.v("lib"), "usize")))
    x.append(e.let("i1", e.fld(e.v("lib"), "i1")))
    # index's result: whether the id is in the order, and a position
    x.append(e.let("ix_t", e.call(e.fld(e.v("lib"), "tuple"), e.tup(e.v("i1"), e.v("usize")))))
    x.append(e.let("void", e.fld(e.v("lib"), "void")))
    for name in ["ptr_cast", "ptr_to_int"]:
        x.append(e.let(name, e.fld(e.v("lib"), name)))
    _it(e, x)
    parts = [
        e.let("argv", a(e, "argument")),
        e.if_only(
            e.not_(cve_has(e, e.v("argv"))),
            ret_m(e, err_cve(e, loc(e), "idmap.type: argument has no value")),
        ),
        *const_type_arg(e, "idmap.type", e.v("argv"), "value"),
        refuse_borrow_part(e, "idmap.type", e.s("the value type"), e.v("value"), fail_ret(e)),
        e.let("floor", floor_join(e, floor_none(e), e.v("value"), cve_t(e))),
        e.let("name", e.cat(e.s("idmap_"), ident_of(e, ty_desc(e, e.v("value"))))),
        e.let("drops", has_b(e, xx(e), e.v("value"), drop_i(e))),
    ]
    _setup(e, parts, tg)
    const_fn(
        e,
        x,
        "idmap_b",
        "idmap.type",
        body(e, *parts),
        result=owner_result(("new", "wrapper")),
        arg="type",
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("type", e.fld(e.v("idmap_b"), "func")))))

    return x
