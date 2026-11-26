"""idmap_llvm.atz: maps from i32 ids to values whose ids stay in ascending order (over map_llvm.atz, vec_llvm.atz,
record_llvm.atz and option_llvm.atz).

`idmap.type(value)` yields `{type, ref, mut, new}` for a constant value type `value` (one map_llvm.atz takes): `new()`
yields an owned empty map (destructor.atz). An idmap is a record (record_llvm.atz's `over`, the struct
`{map, order}`) holding the owned map and the owned vec of its ids in ascending order: `new` allocates it and moves a
new map and a new order into its fields, the methods reach them as the fields' in-place uses (mutable borrows), and
dropping an owned idmap is the record's destroy (the map, destroying the values, and the order dropped, then the
record freed). The idmap handle's representation is the record's struct pointer (`over(S).pointer`), viewed as the
record handle for its fields. On an idmap value: `len` is a read-only place; `get(id)` is the map's `get` (option.atz:
`some` of the value's place, a borrow for a value with a destructor); `put(id, v)` stores `v` under `id` (taken when it
has a destructor), adding the id to the order when new; `remove(id)` → i1 (whether it was present) takes the id out of
both; `index_of(id)` is the id's position in the order as an `option(usize)` (none when absent); `id_at(i)` is the id at
position `i` (a `usize`) (traps outside the order). The methods are dependencies (`idmap_<value>_index`, `_find`,
`_put`, `_remove`, `_new`, `_free`), got by a module when its code first uses them.
"""

from .. import target_builder
from ..core import errs, values
from ..source_builder import entry
from ..memory import destructor, readonly
from ..memory.destructor import (
    floor_join,
    floor_none,
    levels_dispatch,
    levels_implementation,
    refuse_borrow_part,
)
from ..target_builder import (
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

FILE = "idmap_llvm.atz"

# A dependency body made in the const function's host body: two stages below the module, one below the host's locals.
BODY_MODULE = 2
BODY_SETUP = 1
FIELDS = [
    "floor",
    "storage_record",
    "storage_pointer",
    "value",
    "i32",
    "readonly_usize",
    "method_find",
    "method_put",
    "method_remove",
]
METHODS = ["index_of", "put", "remove", "get", "id_at"]
KINDS = {
    "index_of": ("shared", "value"),
    "put": ("mut", "value"),
    "remove": ("mut", "value"),
    "get": ("inherit", "borrow"),
    "id_at": ("shared", "value"),
}


def _function_dependency(builder, name, parameters, type_, body_):
    return function_dependency(
        builder,
        builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
        builder.concatenate(builder.use("name"), builder.string("_" + name)),
        parameters,
        type_,
        body_,
    )


def _call_dependency(builder, name, *arguments):
    return builder.call(
        lower_times(builder, builder.use(name), BODY_SETUP),
        arguments[0] if len(arguments) == 1 else builder.tuple(*arguments),
    )


def _order(builder):
    """The order field of the record `idmap` (a dependency's parameter): the owned vec's in-place use."""
    return builder.field(builder.use("idmap"), "order")


def _map(builder):
    """The map field of the record `idmap`: the owned map's in-place use."""
    return builder.field(builder.use("idmap"), "map")


def _index_body(builder, target):
    """index(idmap, id) -> (i1, usize): a binary search of the order: whether `id` is there, and its position or the one
    it would take."""

    def at(found, position):
        return builder.module_builder.as_(
            builder.tuple(
                builder.module_builder.as_(builder.boolean(found), lower_times(builder, builder.use("i1"), BODY_SETUP)),
                position,
            ),
            lower_times(builder, builder.use("index_result_type"), BODY_SETUP),
        )

    return builder.module_builder.labeled(
        "index_function",
        builder.sequence(
            builder.let(
                "low",
                builder.module_builder.as_(builder.number(0), lower_times(builder, builder.use("usize"), BODY_SETUP)),
            ),
            builder.let(
                "high",
                builder.module_builder.as_(
                    builder.field(_order(builder), "len"), lower_times(builder, builder.use("usize"), BODY_SETUP)
                ),
            ),
            builder.module_builder.labeled(
                "search",
                builder.foreach(
                    target.loop(builder, BODY_MODULE),
                    "_",
                    builder.sequence(
                        builder.if_only(
                            builder.not_(builder.module_builder.operator_lt(builder.use("low"), builder.use("high"))),
                            builder.module_builder.return_label("search"),
                        ),
                        builder.let(
                            "middle",
                            builder.module_builder.operator_div(
                                builder.module_builder.operator_add(builder.use("low"), builder.use("high")),
                                builder.number(2),
                            ),
                        ),
                        builder.let(
                            "middle_id", builder.call(builder.field(_order(builder), "at"), builder.use("middle"))
                        ),
                        builder.if_only(
                            builder.equal(builder.use("middle_id"), builder.use("id")),
                            builder.module_builder.return_to("index_function", at(True, builder.use("middle"))),
                        ),
                        builder.if_else(
                            builder.module_builder.operator_lt(builder.use("middle_id"), builder.use("id")),
                            builder.module_builder.set(
                                builder.use("low"),
                                builder.module_builder.operator_add(builder.use("middle"), builder.number(1)),
                            ),
                            builder.module_builder.set(builder.use("high"), builder.use("middle")),
                        ),
                    ),
                ),
            ),
            builder.module_builder.return_to("index_function", at(False, builder.use("low"))),
        ),
    )


def _find_body(builder, target):
    """find(idmap, id) -> option(usize): the id's position in the order, none when absent."""
    return builder.sequence(
        builder.let("lookup", _call_dependency(builder, "method_index", builder.use("idmap"), builder.use("id"))),
        builder.return_(
            builder.if_else(
                builder.module_builder.field(builder.use("lookup"), builder.number(0)),
                builder.call(
                    lower_times(builder, builder.use("position_option_some"), BODY_SETUP),
                    builder.module_builder.field(builder.use("lookup"), builder.number(1)),
                ),
                builder.call(lower_times(builder, builder.use("position_option_none"), BODY_SETUP), builder.tuple()),
            )
        ),
    )


def _put_body(builder, target):
    """put(idmap, id, put_value): the value into the map (taken when it has a destructor), the id into the order when
    new."""
    stored = builder.if_else(
        lower_times(builder, builder.use("drops"), BODY_SETUP),
        builder.call(builder.field(builder.use("put_value"), "move"), builder.tuple()),
        builder.use("put_value"),
    )
    return builder.sequence(
        builder.call(builder.field(_map(builder), "put"), builder.tuple(builder.use("id"), stored)),
        builder.let("lookup", _call_dependency(builder, "method_index", builder.use("idmap"), builder.use("id"))),
        builder.if_only(
            builder.not_(builder.module_builder.field(builder.use("lookup"), builder.number(0))),
            builder.call(
                builder.field(_order(builder), "insert"),
                builder.tuple(
                    builder.module_builder.field(builder.use("lookup"), builder.number(1)), builder.use("id")
                ),
            ),
        ),
    )


def _remove_body(builder, target):
    """remove(idmap, id) -> i1: the id out of the order when present, then out of the map (its result)."""
    return builder.sequence(
        builder.let("lookup", _call_dependency(builder, "method_index", builder.use("idmap"), builder.use("id"))),
        builder.if_only(
            builder.module_builder.field(builder.use("lookup"), builder.number(0)),
            builder.sequence(
                builder.let(
                    "__gone",
                    builder.call(
                        builder.field(_order(builder), "remove"),
                        builder.module_builder.field(builder.use("lookup"), builder.number(1)),
                    ),
                )
            ),
        ),
        builder.return_(builder.call(builder.field(_map(builder), "remove"), builder.use("id"))),
    )


def _new_body(builder, target):
    """new() -> the record: allocated (libc), a new map and a new order moved into its fields (the caller's owning
    constructor owns it)."""
    return builder.sequence(
        builder.let(
            "__storage_pointer",
            target.malloc(builder, lower_times(builder, builder.use("storage_size"), BODY_SETUP), BODY_MODULE),
        ),
        builder.call(
            lower_times(builder, builder.use("storage_store"), BODY_SETUP),
            builder.tuple(
                builder.use("__storage_pointer"),
                builder.record(
                    entry(
                        "map", builder.call(lower_times(builder, builder.use("map_new"), BODY_SETUP), builder.tuple())
                    ),
                    entry(
                        "order",
                        builder.call(lower_times(builder, builder.use("order_vec_new"), BODY_SETUP), builder.tuple()),
                    ),
                ),
            ),
        ),
        builder.return_(
            convert(
                builder,
                lower_times(builder, builder.use("pointer_cast"), BODY_SETUP),
                builder.use("__storage_pointer"),
                lower_times(builder, builder.use("storage_pointer"), BODY_SETUP),
            )
        ),
    )


def _setup(builder, out, target):
    """In the const function's host body: the map and order types over the value (their const functions, run in the
    caller's context), the record holding both, the dependencies and the idmap types; the result constant."""
    label = "idmap.type"
    for name in ["i32", "usize", "i1", "index_result_type", "void", "pointer_cast", "pointer_to_integer"]:
        out.append(builder.let(name, builder.lower(builder.use(name))))
    out += target_builder.macros_deferred(
        builder,
        label,
        (
            builder.field(builder.use("map"), "type"),
            builder.tuple(builder.lower(builder.use("i32")), builder.lower(builder.use("value"))),
            "map",
            ["type"],
            ["new"],
        ),
        (builder.field(builder.use("vec"), "type"), builder.lower(builder.use("i32")), "order_vec", ["type"], ["new"]),
        (
            builder.field(builder.use("readonly"), "type"),
            builder.lower(builder.use("usize")),
            "readonly_usize",
            None,
            (),
        ),
        # a position in the order, or none: `index_of`'s result
        (
            builder.field(builder.use("option"), "type"),
            builder.lower(builder.use("usize")),
            "position_option",
            ["type"],
            ["some", "none"],
        ),
    )
    # the idmap's storage: a record of the owned map and the owned order
    out += target_builder.macro_types(
        builder,
        label,
        builder.field(builder.use("record"), "over"),
        builder.call(
            lower_times(builder, builder.field(builder.use("lib"), "record"), BODY_MODULE),
            builder.record(
                entry("map", builder.lower(builder.use("map_type"))),
                entry("order", builder.lower(builder.use("order_vec_type"))),
            ),
        ),
        "storage",
        ["raw", "pointer"],
        ["store", "destroy", "size"],
    )
    out.append(builder.let("storage_record", builder.use("storage_raw")))
    library = builder.lower(builder.use("lib"))
    for name, parameters, function_parameter_types, return_type, body_maker in [
        (
            "method_index",
            ("idmap", "id"),
            [builder.use("storage_record"), builder.use("i32")],
            builder.use("index_result_type"),
            _index_body,
        ),
        (
            "method_find",
            ("idmap", "id"),
            [builder.use("storage_record"), builder.use("i32")],
            builder.use("position_option_type"),
            _find_body,
        ),
        (
            "method_put",
            ("idmap", "id", "put_value"),
            [builder.use("storage_record"), builder.use("i32"), builder.use("value")],
            builder.use("void"),
            _put_body,
        ),
        (
            "method_remove",
            ("idmap", "id"),
            [builder.use("storage_record"), builder.use("i32")],
            builder.use("i1"),
            _remove_body,
        ),
        ("new", (), [], builder.use("storage_pointer"), _new_body),
    ]:
        out.append(
            builder.let(
                name,
                _function_dependency(
                    builder,
                    name.replace("method_", ""),
                    parameters,
                    function_type_of(builder, library, function_parameter_types, return_type),
                    builder.stage(body_maker(builder, target)),
                ),
            )
        )
    # the destroy: the record's (the owned fields dropped, then the record freed)
    out.append(
        builder.let(
            "free",
            _function_dependency(
                builder,
                "free",
                ("self",),
                function_type_of(builder, library, [builder.use("storage_record")], builder.use("void")),
                builder.call(builder.eval_builtin("expr_cell"), builder.use("storage_destroy")),
            ),
        )
    )
    out.append(
        builder.let(
            "raw",
            builder.module_builder.as_(
                builder.call(
                    builder.lower(builder.field(builder.use("idmap_handle"), "new")),
                    builder.record(*[entry(field_name, builder.use(field_name)) for field_name in FIELDS]),
                ),
                builder.module_builder.eval_type(),
            ),
        )
    )
    out.append(
        builder.let(
            "owned",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "host_owning_elements")),
                builder.record(
                    # the map moves (is shared) when its values do
                    entry("elements", builder.list_new(eval_type(builder), builder.use("value"))),
                    entry("under", builder.use("raw")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.call(
                                builder.lower(builder.use("free")),
                                builder.module_builder.as_(
                                    builder.module_builder.as_(
                                        builder.use("self"), builder.lower(builder.use("storage_pointer"))
                                    ),
                                    builder.lower(builder.use("storage_record")),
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
        target_builder.const_result(
            builder,
            *[
                (field_name, builder.field(builder.use("owned"), field_name))
                for field_name in ["type", "ref", "mut", "new"]
            ]
        )
    )


def _idmap_handle_type(builder, statements):
    """The unowned idmap handle type: over the record's struct pointer (`storage_pointer`, the one representation a
    container's layout stores, so an idmap is an element or field like any pointer handle), viewed as the record handle
    (`storage_record`) for the fields; it carries the value type, the map and order types and the method dependencies.
    """
    # The method dependencies (`method_*`) are lowering wrappers.
    fields = [
        entry(
            field_name,
            (
                builder.field(builder.use("destructor"), "floor_type")
                if field_name == "floor"
                else builder.module_builder.eval_value() if field_name.startswith("method_") else eval_type(builder)
            ),
        )
        for field_name in FIELDS
    ]

    places = {
        "len": lambda self_as: builder.module_builder.as_(
            builder.field(
                builder.module_builder.as_(
                    self_as("storage_pointer"), builder.lower(inner_field(builder, "storage_record"))
                ),
                "order",
                "len",
            ),
            builder.lower(inner_field(builder, "readonly_usize")),
        ),
    }
    handle_type(
        builder,
        statements,
        "idmap_handle",
        "idmap_handle_interface",
        "idmap",
        fields,
        places,
        METHODS,
        under="storage_pointer",
        description_expression=builder.concatenate(
            builder.string("idmap("), type_description(builder, inner_field(builder, "value")), builder.string(")")
        ),
        identity="value",
        kinds=KINDS,
        extra_dispatch=[levels_dispatch(builder)],
    )
    levels_implementation(builder, statements, "idmap_handle")

    def dependency(kind):
        return builder.lower(builder.use("method_" + kind))

    def receiver_record():
        """The receiver as the record handle (from its representation, the struct's pointer)."""
        return builder.module_builder.as_(
            self_value(builder, "storage_pointer"), builder.lower(builder.use("storage_record"))
        )

    def self_part(field):
        """The record field `field` of the receiver: the owned map's or order's in-place use."""
        return builder.field(receiver_record(), field)

    def method_body(kind):
        if kind == "index_of":
            return builder.call(
                dependency("find"), builder.tuple(receiver_record(), graft(builder, argument(builder, "argument")))
            )
        if kind == "put":
            return builder.call(
                dependency("put"),
                builder.tuple(
                    receiver_record(),
                    graft(builder, builder.call_method(builder.use("__put_arguments"), "get", builder.int_of(0))),
                    graft(builder, builder.call_method(builder.use("__put_arguments"), "get", builder.int_of(1))),
                ),
            )
        if kind == "remove":
            return builder.call(
                dependency("remove"), builder.tuple(receiver_record(), graft(builder, argument(builder, "argument")))
            )
        if kind == "get":
            return builder.call(builder.field(self_part("map"), "get"), graft(builder, argument(builder, "argument")))
        if kind == "id_at":
            return builder.call(builder.field(self_part("order"), "at"), graft(builder, argument(builder, "argument")))
        raise AssertionError(kind)

    handle_methods(
        builder,
        statements,
        "idmap_handle",
        "idmap_handle_interface",
        fields,
        METHODS,
        method_body,
        method_prelude={
            "put": tuple_elements(
                builder, "idmap: put takes (id, value)", argument(builder, "argument"), "__put_arguments", 2
            )
        },
    )


def module(builder):
    target = TargetLlvm()
    statements = []
    target.imports(builder, statements, heap=True, libraries=("map", "vec", "option", "record"))
    statements.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    statements.append(builder.let("readonly", builder.import_local("readonly", readonly.FILE)))
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, statements)
    statements.append(builder.let("errs", builder.import_local("errs", errs.FILE)))
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    statements.append(builder.let("i32", builder.field(builder.use("lib"), "i32")))
    statements.append(builder.let("usize", builder.field(builder.use("lib"), "usize")))
    statements.append(builder.let("i1", builder.field(builder.use("lib"), "i1")))
    # index's result: whether the id is in the order, and a position
    statements.append(
        builder.let(
            "index_result_type",
            builder.call(
                builder.field(builder.use("lib"), "tuple"), builder.tuple(builder.use("i1"), builder.use("usize"))
            ),
        )
    )
    statements.append(builder.let("void", builder.field(builder.use("lib"), "void")))
    for name in ["pointer_cast", "pointer_to_integer"]:
        statements.append(builder.let(name, builder.field(builder.use("lib"), name)))
    _idmap_handle_type(builder, statements)
    parts = [
        builder.let("argument_value", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_value"))),
            return_method(builder, error_code_value(builder, loc(builder), "idmap.type: argument has no value")),
        ),
        *const_type_argument(builder, "idmap.type", builder.use("argument_value"), "value"),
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
    _setup(builder, parts, target)
    const_function(
        builder,
        statements,
        "idmap_function",
        "idmap.type",
        body(builder, *parts),
        result=owner_result(("new", "wrapper")),
        argument_spec="type",
    )
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(builder.record(entry("type", builder.field(builder.use("idmap_function"), "func"))))
    )

    return statements
