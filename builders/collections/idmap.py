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
from ..eco_mb import entry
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
    argument,
    bind_value_aspects,
    body,
    const_function,
    convert,
    code_value_has_value,
    code_value_type,
    drop_aspect,
    error_code_value,
    fail_return,
    function_type_of,
    function_dependency,
    graft,
    handle_methods,
    handle_type,
    has_aspect_type,
    identifier_of,
    inner_field,
    loc,
    owner_result,
    return_method,
    self_value,
    tuple_elements,
    eval_type,
    type_description,
    lower_times,
    xx,
)
from .vec import const_type_argument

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


def _func_dep(builder, name, params, ty_, body_):
    return function_dependency(
        builder,
        builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
        builder.concatenate(builder.use("name"), builder.string("_" + name)),
        params,
        ty_,
        body_,
    )


def _dep(builder, name, *args):
    return builder.call(
        lower_times(builder, builder.use(name), BODY_SETUP), args[0] if len(args) == 1 else builder.tuple(*args)
    )


def _order(builder):
    """The order field of the record `m` (a dependency's parameter): the owned vec's in-place use."""
    return builder.field(builder.use("m"), "order")


def _map(builder):
    """The map field of the record `m`: the owned map's in-place use."""
    return builder.field(builder.use("m"), "map")


def _index_body(builder, tg):
    """index(m, id) -> (i1, usize): a binary search of the order: whether `id` is there, and its position or the one
    it would take."""

    def at(found, pos):
        return builder.module_builder.as_(
            builder.tuple(
                builder.module_builder.as_(builder.boolean(found), lower_times(builder, builder.use("i1"), BODY_SETUP)),
                pos,
            ),
            lower_times(builder, builder.use("ix_t"), BODY_SETUP),
        )

    return builder.module_builder.labeled(
        "fn",
        builder.sequence(
            builder.let(
                "lo",
                builder.module_builder.as_(builder.number(0), lower_times(builder, builder.use("usize"), BODY_SETUP)),
            ),
            builder.let(
                "hi",
                builder.module_builder.as_(
                    builder.field(_order(builder), "len"), lower_times(builder, builder.use("usize"), BODY_SETUP)
                ),
            ),
            builder.module_builder.labeled(
                "search",
                builder.foreach(
                    tg.loop(builder, BODY_MOD),
                    "_",
                    builder.sequence(
                        builder.if_only(
                            builder.not_(builder.module_builder.operator_lt(builder.use("lo"), builder.use("hi"))),
                            builder.module_builder.return_label("search"),
                        ),
                        builder.let(
                            "mid",
                            builder.module_builder.operator_div(
                                builder.module_builder.operator_add(builder.use("lo"), builder.use("hi")),
                                builder.number(2),
                            ),
                        ),
                        builder.let("at", builder.call(builder.field(_order(builder), "at"), builder.use("mid"))),
                        builder.if_only(
                            builder.equal(builder.use("at"), builder.use("id")),
                            builder.module_builder.return_to("fn", at(True, builder.use("mid"))),
                        ),
                        builder.if_else(
                            builder.module_builder.operator_lt(builder.use("at"), builder.use("id")),
                            builder.module_builder.set(
                                builder.use("lo"),
                                builder.module_builder.operator_add(builder.use("mid"), builder.number(1)),
                            ),
                            builder.module_builder.set(builder.use("hi"), builder.use("mid")),
                        ),
                    ),
                ),
            ),
            builder.module_builder.return_to("fn", at(False, builder.use("lo"))),
        ),
    )


def _find_body(builder, tg):
    """find(m, id) -> option(usize): the id's position in the order, none when absent."""
    return builder.sequence(
        builder.let("r", _dep(builder, "m_index", builder.use("m"), builder.use("id"))),
        builder.return_(
            builder.if_else(
                builder.module_builder.field(builder.use("r"), builder.number(0)),
                builder.call(
                    lower_times(builder, builder.use("idx_some"), BODY_SETUP),
                    builder.module_builder.field(builder.use("r"), builder.number(1)),
                ),
                builder.call(lower_times(builder, builder.use("idx_none"), BODY_SETUP), builder.tuple()),
            )
        ),
    )


def _put_body(builder, tg):
    """put(m, id, v): the value into the map (taken when it has a destructor), the id into the order when new."""
    stored = builder.if_else(
        lower_times(builder, builder.use("drops"), BODY_SETUP),
        builder.call(builder.field(builder.use("v"), "move"), builder.tuple()),
        builder.use("v"),
    )
    return builder.sequence(
        builder.call(builder.field(_map(builder), "put"), builder.tuple(builder.use("id"), stored)),
        builder.let("r", _dep(builder, "m_index", builder.use("m"), builder.use("id"))),
        builder.if_only(
            builder.not_(builder.module_builder.field(builder.use("r"), builder.number(0))),
            builder.call(
                builder.field(_order(builder), "insert"),
                builder.tuple(builder.module_builder.field(builder.use("r"), builder.number(1)), builder.use("id")),
            ),
        ),
    )


def _remove_body(builder, tg):
    """remove(m, id) -> i1: the id out of the order when present, then out of the map (its result)."""
    return builder.sequence(
        builder.let("r", _dep(builder, "m_index", builder.use("m"), builder.use("id"))),
        builder.if_only(
            builder.module_builder.field(builder.use("r"), builder.number(0)),
            builder.sequence(
                builder.let(
                    "__gone",
                    builder.call(
                        builder.field(_order(builder), "remove"),
                        builder.module_builder.field(builder.use("r"), builder.number(1)),
                    ),
                )
            ),
        ),
        builder.return_(builder.call(builder.field(_map(builder), "remove"), builder.use("id"))),
    )


def _new_body(builder, tg):
    """new() -> the record: allocated (libc), a new map and a new order moved into its fields (the caller's owning
    constructor owns it)."""
    return builder.sequence(
        builder.let("__p", tg.malloc(builder, lower_times(builder, builder.use("lay_size"), BODY_SETUP), BODY_MOD)),
        builder.call(
            lower_times(builder, builder.use("lay_store"), BODY_SETUP),
            builder.tuple(
                builder.use("__p"),
                builder.record(
                    entry(
                        "map", builder.call(lower_times(builder, builder.use("map_new"), BODY_SETUP), builder.tuple())
                    ),
                    entry(
                        "order",
                        builder.call(lower_times(builder, builder.use("ints_new"), BODY_SETUP), builder.tuple()),
                    ),
                ),
            ),
        ),
        builder.return_(
            convert(
                builder,
                lower_times(builder, builder.use("ptr_cast"), BODY_SETUP),
                builder.use("__p"),
                lower_times(builder, builder.use("pst"), BODY_SETUP),
            )
        ),
    )


def _setup(builder, out, tg):
    """In the const function's host body: the map and order types over the value (their const functions, run in the
    caller's context), the record holding both, the dependencies and the idmap types; the result constant."""
    label = "idmap.type"
    for name in ["i32", "usize", "i1", "ix_t", "void", "ptr_cast", "ptr_to_int"]:
        out.append(builder.let(name, builder.lower(builder.use(name))))
    out += tm.macros_deferred(
        builder,
        label,
        (
            builder.field(builder.use("map"), "type"),
            builder.tuple(builder.lower(builder.use("i32")), builder.lower(builder.use("value"))),
            "map",
            ["type"],
            ["new"],
        ),
        (builder.field(builder.use("vec"), "type"), builder.lower(builder.use("i32")), "ints", ["type"], ["new"]),
        (builder.field(builder.use("readonly"), "type"), builder.lower(builder.use("usize")), "ro_usize", None, ()),
        # a position in the order, or none: `index_of`'s result
        (
            builder.field(builder.use("option"), "type"),
            builder.lower(builder.use("usize")),
            "idx",
            ["type"],
            ["some", "none"],
        ),
    )
    # the idmap's storage: a record of the owned map and the owned order
    out += tm.macro_types(
        builder,
        label,
        builder.field(builder.use("record"), "over"),
        builder.call(
            lower_times(builder, builder.field(builder.use("lib"), "record"), BODY_MOD),
            builder.record(
                entry("map", builder.lower(builder.use("map_type"))),
                entry("order", builder.lower(builder.use("ints_type"))),
            ),
        ),
        "lay",
        ["raw", "ptr"],
        ["store", "destroy", "size"],
    )
    out.append(builder.let("rtt", builder.use("lay_raw")))
    out.append(builder.let("pst", builder.use("lay_ptr")))
    lib = builder.lower(builder.use("lib"))
    for name, params, fn_params, ret, fbody in [
        ("m_index", ("m", "id"), [builder.use("rtt"), builder.use("i32")], builder.use("ix_t"), _index_body),
        ("m_find", ("m", "id"), [builder.use("rtt"), builder.use("i32")], builder.use("idx_type"), _find_body),
        (
            "m_put",
            ("m", "id", "v"),
            [builder.use("rtt"), builder.use("i32"), builder.use("value")],
            builder.use("void"),
            _put_body,
        ),
        ("m_remove", ("m", "id"), [builder.use("rtt"), builder.use("i32")], builder.use("i1"), _remove_body),
        ("new", (), [], builder.use("pst"), _new_body),
    ]:
        out.append(
            builder.let(
                name,
                _func_dep(
                    builder,
                    name.replace("m_", ""),
                    params,
                    function_type_of(builder, lib, fn_params, ret),
                    builder.stage(fbody(builder, tg)),
                ),
            )
        )
    # the destroy: the record's (the owned fields dropped, then the record freed)
    out.append(
        builder.let(
            "free",
            _func_dep(
                builder,
                "free",
                ("self",),
                function_type_of(builder, lib, [builder.use("rtt")], builder.use("void")),
                builder.call(builder.eval_builtin("expr_cell"), builder.use("lay_destroy")),
            ),
        )
    )
    out.append(
        builder.let(
            "raw",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("it"), "new")),
                    builder.record(*[entry(f, builder.use(f)) for f in FIELDS]),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    out.append(
        builder.let(
            "owned_r",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "h_owning")),
                builder.record(
                    entry("under", builder.use("raw")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.call(
                                builder.lower(builder.use("free")),
                                builder.module_builder.as_(
                                    builder.module_builder.as_(builder.use("self"), builder.lower(builder.use("pst"))),
                                    builder.lower(builder.use("rtt")),
                                ),
                            )
                        ),
                    ),
                    entry("new", builder.use("new")),
                ),
            ),
        )
    )
    out.append(
        tm.const_result(
            builder, *[(f, builder.field(builder.use("owned_r"), f)) for f in ["type", "ref", "mut", "new"]]
        )
    )


def _it(builder, x):
    """The unowned idmap handle type: over the record's struct pointer (`pst`, the one representation a container's
    layout stores, so an idmap is an element or field like any pointer handle), viewed as the record handle (`rtt`)
    for the fields; it carries the value type, the map and order types and the method dependencies."""
    # The method dependencies (`m_*`) are lowering wrappers.
    fields = [
        entry(
            f,
            (
                builder.field(builder.use("destructor"), "floor_t")
                if f == "floor"
                else builder.module_builder.eval_value() if f.startswith("m_") else eval_type(builder)
            ),
        )
        for f in FIELDS
    ]

    places = {
        "len": lambda self_as: builder.module_builder.as_(
            builder.field(
                builder.module_builder.as_(self_as("pst"), builder.lower(inner_field(builder, "rtt"))), "order", "len"
            ),
            builder.lower(inner_field(builder, "ro_usize")),
        ),
    }
    handle_type(
        builder,
        x,
        "it",
        "it_m",
        "idmap",
        fields,
        places,
        METHODS,
        under="pst",
        description_expression=builder.concatenate(
            builder.string("idmap("), type_description(builder, inner_field(builder, "value")), builder.string(")")
        ),
        identity="value",
        kinds=KINDS,
        extra_dispatch=[levels_dispatch(builder)],
    )
    levels_impl(builder, x, "it")

    def dep(kind):
        return builder.lower(builder.use("m_" + kind))

    def rec_v():
        """The receiver as the record handle (from its representation, the struct's pointer)."""
        return builder.module_builder.as_(self_value(builder, "pst"), builder.lower(builder.use("rtt")))

    def self_part(field):
        """The record field `field` of the receiver: the owned map's or order's in-place use."""
        return builder.field(rec_v(), field)

    def method_body(kind):
        if kind == "index_of":
            return builder.call(dep("find"), builder.tuple(rec_v(), graft(builder, argument(builder, "argument"))))
        if kind == "put":
            return builder.call(
                dep("put"),
                builder.tuple(
                    rec_v(),
                    graft(builder, builder.call_method(builder.use("__put"), "get", builder.int_of(0))),
                    graft(builder, builder.call_method(builder.use("__put"), "get", builder.int_of(1))),
                ),
            )
        if kind == "remove":
            return builder.call(dep("remove"), builder.tuple(rec_v(), graft(builder, argument(builder, "argument"))))
        if kind == "get":
            return builder.call(builder.field(self_part("map"), "get"), graft(builder, argument(builder, "argument")))
        if kind == "id_at":
            return builder.call(builder.field(self_part("order"), "at"), graft(builder, argument(builder, "argument")))
        raise AssertionError(kind)

    handle_methods(
        builder,
        x,
        "it",
        "it_m",
        fields,
        METHODS,
        method_body,
        method_prelude={
            "put": tuple_elements(builder, "idmap: put takes (id, value)", argument(builder, "argument"), "__put", 2)
        },
    )


def module(builder):
    tg = TargetLlvm()
    x = []
    tg.imports(builder, x, heap=True, libs=("map", "vec", "option", "record"))
    x.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    x.append(builder.let("readonly", builder.import_local("readonly", readonly.FILE)))
    x.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, x)
    x.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    x.append(builder.let("d", builder.define()))
    x.append(builder.option_type_let())
    x.append(builder.let("i32", builder.field(builder.use("lib"), "i32")))
    x.append(builder.let("usize", builder.field(builder.use("lib"), "usize")))
    x.append(builder.let("i1", builder.field(builder.use("lib"), "i1")))
    # index's result: whether the id is in the order, and a position
    x.append(
        builder.let(
            "ix_t",
            builder.call(
                builder.field(builder.use("lib"), "tuple"), builder.tuple(builder.use("i1"), builder.use("usize"))
            ),
        )
    )
    x.append(builder.let("void", builder.field(builder.use("lib"), "void")))
    for name in ["ptr_cast", "ptr_to_int"]:
        x.append(builder.let(name, builder.field(builder.use("lib"), name)))
    _it(builder, x)
    parts = [
        builder.let("argv", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(builder, error_code_value(builder, loc(builder), "idmap.type: argument has no value")),
        ),
        *const_type_argument(builder, "idmap.type", builder.use("argv"), "value"),
        refuse_borrow_part(
            builder, "idmap.type", builder.string("the value type"), builder.use("value"), fail_return(builder)
        ),
        builder.let("floor", floor_join(builder, floor_none(builder), builder.use("value"), code_value_type(builder))),
        builder.let(
            "name",
            builder.concatenate(
                builder.string("idmap_"), identifier_of(builder, type_description(builder, builder.use("value")))
            ),
        ),
        builder.let("drops", has_aspect_type(builder, xx(builder), builder.use("value"), drop_aspect(builder))),
    ]
    _setup(builder, parts, tg)
    const_function(
        builder,
        x,
        "idmap_b",
        "idmap.type",
        body(builder, *parts),
        result=owner_result(("new", "wrapper")),
        arg="type",
    )
    x.append(builder.finish(builder.use("d")))
    x.append(builder.return_(builder.record(entry("type", builder.field(builder.use("idmap_b"), "func")))))

    return x
