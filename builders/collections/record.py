"""record-llvm.atz: heap records with typed fields: a heap-allocated struct with an owner and mutable field places,
built on the target's composite (`llvm.record`: the struct, its C layout the one layout). Memory comes from libc; an
allocation that fails traps.

`record.type({fields: {name: type, ...}})` yields `{type, ref, mut, new}` for constant field types (each with
values.atz's `size` aspect): `type` is the owned record (destructor.atz) over the record handle (the struct's pointer
type `ptr(st)` by representation), `ref`/`mut` its borrow types. `new({name: value, ...})` (a constant callable: its
lowering wrapper, the function value where lowered) allocates the record (libc), stores every field and yields the
owned record: the only way one is made. On a record value `r`, `r.name` is the field's place: it reads and assigns. A
field whose type drops is stored as itself and handled through its type's element aspect (values.atz's `elem_i`): `new`
puts the value (moving it: the record owns it from then on), `r.name` is its in-place use (an owned type's is a mutable
borrow: assigning an owned value through it destroys the old one; a record with owned fields' an element view),
and the record's destroy takes it out and drops it. Dropping an owned record drops those fields, then frees the
record. A level reference field (`L<i>`) is plain data.

`record.type`'s result also has `take`, the consuming field take (Rust's `let R {f, ..} = r`): `take((r, key))`, `r`
the owned record and `key` a constant field key, consumes `r` (a binding's reference moves it: a use of the binding
after is a compile error), takes the field out (a field that drops: through its element aspect, the value owned by the
result; a plain field: its value), drops every other field that drops, frees the record and yields the field.
`record.owning`'s records have no `take`: their destroy runs a dependency first, which a take would skip.

The fields are laid out by the struct of their types (`llvm.record({name: type})`, `rt.st`): each at
its C offset in canonical key order, the size the struct's; a record without fields has no storage (a null pointer,
which `free` ignores). A field's place is the struct's field through the handle as its representation, `ptr(st)`.

`record.over(S)`, for a struct type `S` (an `llvm.record` whose fields are the declared types, owned ones included),
yields `{raw, ptr, store, destroy, drop, size}` (see `_over`), and `record.owning({struct: S, drop})` the same
`{type, ref, mut, new}` as `record.type` over it, where `drop` is a dependency over `raw` the destroy runs first,
with the fields still intact, before dropping the owned ones and freeing: a record that must undo something as it
goes (a listener removing itself) declares that dependency over `over(S).raw` and makes its owned type from both.
`types.record` (the dynamic target's value record) is a different thing: a value, not a heap block.

The Python functions here also define the record machinery inside closure-llvm.atz (a closure's captures are such a
record): `fields_parts`, `ctor`, `destroy_body` are the host statements a const function uses to lay a record out,
make its constructor and its destroy dependency.
"""

from .. import target_mb as tm

from ..eco_mb import entry
from ..memory.destructor import (
    refuse_borrow_part,
    floor_none,
    levels_dispatch,
    levels_impl,
)
from ..core import values
from ..memory import destructor, lifetimes
from ..target_mb import (
    unwrap_code_value_method,
    TargetLlvm,
    bind_value_aspects,
    code_none,
    code_value_of,
    drop_aspect,
    composite_parts,
    argument_fields,
    field,
    owner_result,
    const_argument,
    lower_wrapper,
    argument,
    aspect_call,
    convert,
    accessor,
    and_bool,
    aspect_id,
    aspect_interface,
    interface_call,
    interface_call_no_argument,
    body,
    bool_type,
    call_result,
    no_cast_from,
    cast_from_panic,
    cast_to_panic,
    cast_value,
    code_type,
    const_function,
    const_type_argument,
    code_value_no_value,
    code_value_code,
    code_value_type,
    code_value_value_type,
    code_value_value,
    const_eval_in,
    define_interface,
    define_object,
    error_code_value,
    fail_return,
    function_type_of,
    identifier_of,
    type_description,
    graft,
    handle_type,
    has_aspect,
    has_aspect_type,
    inner_field,
    is_equal,
    key_string,
    pointer_at,
    loc,
    aspect_lookup,
    aspect_of_type,
    lowered_object_type,
    construct,
    no_cast_to,
    ok_code_value,
    return_method,
    retag_values,
    self_type,
    staged_in,
    object_type,
    eval_type,
    unwrap_method,
    unwrap_or,
    lower_times,
    xx,
)
from .vec import size_of

FILE = "record-llvm.atz"

# Stage depths: a dependency body made in a const function's host body, or a `staged_in` in a module-level method
# body, is two stages below the module and one below the enclosing body's locals.
BODY_MODULE = 2
BODY_HOST = 1

# The constructor kinds: `new` allocates and stores (through `store`, over the record argument), `drop` destroys the
# owned fields. A constructor carries the record handle type and the target types it allocates and frees with; the
# pointer conversion is the module's.
CONSTRUCTOR_TYPES = ["rt", "pv"]


def _field_access(builder, field_object, name):
    return builder.call_method(field_object, name, builder.tuple())


def _element_function(builder, name, *fields):
    """values.atz's element operation host function `name` (`elem_use_fn`, `elem_put_fn`, `elem_take_fn`) on
    `fields`: an eresult(cve)."""
    return builder.call(
        builder.lower(builder.field(builder.use("values"), name)),
        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), *fields),
    )


def place_lets(builder, bind, pointer_code_value, field_object, pointer_struct_type, which, fail):
    """Host statements binding `bind` to the place of the field `c` in the record at `ptr_cv` (a code value of the
    handle, a variable reference), viewed as `which` (`ty` the stored type, `ref` the read type): the struct's
    field through the pointer as its representation `pst` (`ptr(st)`), retagged to that type (the same
    representation); an error leaves by `fail` (a `Fail`).
    """
    return [
        builder.let(bind + "_v", retag_values(builder, pointer_code_value, pointer_struct_type)),
        # the record the pointer points at (its element 0), then the record's field
        builder.let(
            bind + "_r",
            unwrap_or(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.stage(pointer_at(builder, graft(builder, builder.use(bind + "_v")), builder.number(0))),
                ),
                fail,
            ),
        ),
        builder.let(
            bind + "_p",
            unwrap_or(
                builder,
                interface_call(
                    builder,
                    aspect_interface(builder, "field"),
                    "field",
                    aspect_of_type(
                        builder,
                        xx(builder),
                        code_value_value_type(builder, builder.use(bind + "_r")),
                        aspect_interface(builder, "field"),
                    ),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("value", builder.use(bind + "_r")),
                        entry("key", _field_access(builder, field_object, "key")),
                    ),
                ),
                fail,
            ),
        ),
        builder.let(bind, retag_values(builder, builder.use(bind + "_p"), _field_access(builder, field_object, which))),
    ]


def record_field(builder, statements):
    """A field: its key, type (`ty`) and whether it drops (`drops`: handled through its type's element aspect); its
    offset is the struct's (`rt.st`)."""
    fields = [
        ("key", builder.module_builder.types_constkey()),
        ("ty", eval_type(builder)),
        ("drops", bool_type(builder)),
    ]
    define_object(
        builder,
        statements,
        "rfield",
        "record field",
        builder.record(*[entry(field_name, field_type) for field_name, field_type in fields]),
    )
    for field_name, field_type in fields:
        accessor(builder, statements, "rfield", field_name, field_type)


def record_handle(builder, statements, description):
    """The record handle type `rt`: the struct's pointer `pst` whose fields are the record's field places (the
    struct `st`'s, through the handle as that pointer); two handle types are equal when their structs are.
    """
    fields = [
        entry("caps", builder.list_type(object_type(builder, "rfield"))),
        entry("size", builder.module_builder.types_int()),
        entry("floor", builder.field(builder.use("destructor"), "floor_t")),
        entry("st", eval_type(builder)),
        entry("pst", eval_type(builder)),
    ]

    field_body = body(
        builder,
        builder.let(
            "cf",
            tm.member_find(
                builder,
                inner_field(builder, "caps"),
                lowered_object_type(builder, "rfield"),
                lambda member: _field_access(builder, member, "key"),
                argument(builder, "key"),
            ),
        ),
        builder.if_only(
            builder.field(builder.use("cf"), "is_some"),
            builder.sequence(
                *place_lets(
                    builder,
                    "__pl",
                    argument(builder, "value"),
                    builder.field(builder.use("cf"), "value", "m"),
                    inner_field(builder, "pst"),
                    "ty",
                    fail_return(builder),
                ),
                builder.if_only(
                    builder.not_(_field_access(builder, builder.field(builder.use("cf"), "value", "m"), "drops")),
                    return_method(builder, ok_code_value(builder, builder.use("__pl"))),
                ),
                return_method(builder, _element_function(builder, "elem_use_fn", entry("cv", builder.use("__pl")))),
            ),
        ),
        builder.return_(
            error_code_value(
                builder,
                loc(builder),
                builder.concatenate(
                    builder.string(description + " has no field "), key_string(builder, argument(builder, "key"))
                ),
            )
        ),
    )
    handle_type(
        builder,
        statements,
        "rt",
        "rt_m",
        description,
        fields,
        {},
        [],
        under="pst",
        from_under=True,
        description_expression=builder.string(description),
        identity="st",
        field=field_body,
        extra_dispatch=[levels_dispatch(builder)],
    )
    levels_impl(builder, statements, "rt")


def codes_sequence(builder, codes):
    """The target's sequence of the host code values in the list `codes`; errors return an eresult(cve)."""
    return unwrap_method(
        builder,
        interface_call(
            builder,
            builder.module_builder.eval_target(),
            "seq",
            builder.field(xx(builder), "target"),
            builder.record(entry("loc", loc(builder)), entry("entries", codes)),
        ),
        builder.module_builder.types_code_value(),
    )


def allocate(builder, target, size_expression):
    """Staged (in a module method body): the record's pointer, null for a record without storage (the module's
    `null_v`, a host declaration)."""
    return builder.if_else(
        builder.equal(size_expression, builder.number(0)),
        target.null(builder, BODY_MODULE),
        target.malloc(builder, size_expression, BODY_MODULE),
    )


def _staged_or(builder, expression, fail):
    """The code value of `expr` staged in (`staged_in`), its errors leaving by `fail` (a `Fail`)."""
    return unwrap_or(builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(expression)), fail)


def store_parts(builder, label):
    """The `store` constructor's call: `(p, {name: value, ...})`, each field's value cast to its type into its place
    (a field that drops: put through its type's element aspect, moving the value: the record owns it from then
    on). The two elements, then every field, are taken before any failure leaves: the errors of all of them are the
    call's."""

    def fields_loop(part):
        # in the order of the record value's parts, which is the order its code evaluates them in (a part's value
        # may be computed by an earlier part's code)
        return builder.foreach(
            builder.use("fields"),
            "fen",
            part.block(
                builder.let(
                    "cf",
                    tm.member_find(
                        builder,
                        aspect_call(builder, xx(builder), inner_field(builder, "rt"), "rt_m", "caps"),
                        lowered_object_type(builder, "rfield"),
                        lambda member: _field_access(builder, member, "key"),
                        builder.field(builder.use("fen"), "key"),
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.field(builder.use("cf"), "is_some")),
                    part.fail(
                        builder.concatenate(
                            builder.string(label + ": no field "),
                            key_string(builder, builder.field(builder.use("fen"), "key")),
                        )
                    ),
                ),
                builder.let("c", builder.field(builder.use("cf"), "value", "m")),
                builder.let(
                    "vcv",
                    unwrap_or(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            _field_access(builder, builder.use("c"), "ty"),
                            unwrap_or(builder, builder.field(builder.use("fen"), "value"), part.fail),
                        ),
                        part.fail,
                    ),
                ),
                *place_lets(
                    builder,
                    "pl",
                    builder.use("pcv"),
                    builder.use("c"),
                    aspect_call(builder, xx(builder), inner_field(builder, "rt"), "rt_m", "pst"),
                    "ty",
                    part.fail,
                ),
                builder.let(
                    "scv",
                    builder.if_else(
                        _field_access(builder, builder.use("c"), "drops"),
                        unwrap_or(
                            builder,
                            _element_function(
                                builder,
                                "elem_put_fn",
                                entry("place", builder.use("pl")),
                                entry("cv", builder.use("vcv")),
                            ),
                            part.fail,
                        ),
                        _staged_or(
                            builder,
                            builder.module_builder.set(
                                graft(builder, builder.use("pl")), graft(builder, builder.use("vcv"))
                            ),
                            part.fail,
                        ),
                    ),
                ),
                builder.push(builder.use("codes"), code_value_code(builder, builder.use("scv"))),
            ),
        )

    return [
        builder.let("els", composite_parts(builder, argument(builder, "argument"), "record")),
        tm.gather_let(builder, "sp_ec"),
        *[
            tm.part_option(
                builder,
                "sp_ec",
                name,
                code_value_type(builder),
                lambda fail, i=i, name=name: [
                    builder.let(
                        name,
                        unwrap_or(
                            builder,
                            builder.call_method(builder.use("els"), "get", tm.index_key(builder, builder.int_of(i))),
                            fail,
                        ),
                    )
                ],
            )
            for i, name in enumerate(["pcv", "rcv"])
        ],
        tm.fail_gathered(builder, "sp_ec", fail_return(builder)),
        tm.part_value(builder, "pcv"),
        tm.part_value(builder, "rcv"),
        builder.if_only(
            builder.not_(
                has_aspect_type(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("rcv")),
                    aspect_interface(builder, "record"),
                )
            ),
            return_method(
                builder, error_code_value(builder, loc(builder), label + ": new takes a record of the fields")
            ),
        ),
        builder.let("fields", composite_parts(builder, builder.use("rcv"), "record")),
        builder.let("codes", builder.list_new(code_type(builder))),
        builder.push(builder.use("codes"), code_value_code(builder, builder.use("pcv"))),
        # every field is given
        *tm.parts_each(
            builder,
            fail_return(builder),
            "sg",
            lambda part: builder.foreach(
                aspect_call(builder, xx(builder), inner_field(builder, "rt"), "rt_m", "caps"),
                "c",
                part.block(
                    builder.let(
                        "fcv",
                        unwrap_or(
                            builder,
                            builder.call_method(
                                builder.use("fields"), "get", _field_access(builder, builder.use("c"), "key")
                            ),
                            part.fail,
                        ),
                    )
                ),
            ),
        ),
        *tm.parts_each(builder, fail_return(builder), "sf", fields_loop),
        return_method(
            builder, ok_code_value(builder, code_value_no_value(builder, codes_sequence(builder, builder.use("codes"))))
        ),
    ]


def _drop_fields_loop(builder, part, handle_code_value, skip):
    """The loop taking every field that drops (but the field `skip`, a constkey, when given) of the record at `hcv`
    out of its place and dropping it, its codes pushed to `codes`."""
    drops = _field_access(builder, builder.use("c"), "drops")
    if skip is not None:
        drops = and_bool(
            builder, drops, builder.not_(builder.equal(_field_access(builder, builder.use("c"), "key"), skip))
        )
    return builder.foreach(
        aspect_call(builder, xx(builder), inner_field(builder, "rt"), "rt_m", "caps"),
        "c",
        part.block(
            builder.if_only(
                drops,
                builder.sequence(
                    *place_lets(
                        builder,
                        "pl",
                        handle_code_value,
                        builder.use("c"),
                        aspect_call(builder, xx(builder), inner_field(builder, "rt"), "rt_m", "pst"),
                        "ty",
                        part.fail,
                    ),
                    builder.let(
                        "tcv",
                        unwrap_or(
                            builder,
                            _element_function(builder, "elem_take_fn", entry("cv", builder.use("pl"))),
                            part.fail,
                        ),
                    ),
                    builder.push(builder.use("codes"), code_value_code(builder, builder.use("tcv"))),
                    builder.push(
                        builder.use("codes"),
                        unwrap_or(
                            builder,
                            builder.call(
                                builder.module_builder.eval_drop_value(),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry(
                                        "cv",
                                        code_value_of(
                                            builder,
                                            code_none(builder, loc(builder)),
                                            code_value_value(builder, builder.use("tcv")),
                                        ),
                                    ),
                                ),
                            ),
                            part.fail,
                        ),
                    ),
                ),
            ),
        ),
    )


def drop_parts(builder):
    """The `drop` constructor's call: `(self)`, each field that drops taken out of its place (its type's element
    aspect) and dropped; every field is staged before any failure leaves."""
    return [
        builder.let("codes", builder.list_new(code_type(builder))),
        builder.push(builder.use("codes"), code_value_code(builder, argument(builder, "argument"))),
        *tm.parts_each(
            builder,
            fail_return(builder),
            "df",
            lambda part: _drop_fields_loop(builder, part, argument(builder, "argument"), None),
        ),
        return_method(
            builder, ok_code_value(builder, code_value_no_value(builder, codes_sequence(builder, builder.use("codes"))))
        ),
    ]


def _pair_parts(builder, label, names):
    """Host statements binding the two code values of the call's argument, a pair, to `names`; then the second, a
    constant key, as `key` (both elements are taken before any failure leaves)."""
    return [
        builder.let("els", composite_parts(builder, argument(builder, "argument"), "record")),
        tm.gather_let(builder, "pp_ec"),
        *[
            tm.part_option(
                builder,
                "pp_ec",
                name,
                code_value_type(builder),
                lambda fail, i=i, name=name: [
                    builder.let(
                        name,
                        unwrap_or(
                            builder,
                            builder.call_method(builder.use("els"), "get", tm.index_key(builder, builder.int_of(i))),
                            fail,
                        ),
                    )
                ],
            )
            for i, name in enumerate(names)
        ],
        tm.fail_gathered(builder, "pp_ec", fail_return(builder)),
        *[tm.part_value(builder, name) for name in names],
        *const_argument(builder, label, builder.use(names[1]), "key", "key"),
    ]


def _field_of_key(builder, label):
    """Host statements binding `c` to the field `key` of the constructor's record, else erroring out."""
    return [
        builder.let(
            "cf",
            tm.member_find(
                builder,
                aspect_call(builder, xx(builder), inner_field(builder, "rt"), "rt_m", "caps"),
                lowered_object_type(builder, "rfield"),
                lambda member: _field_access(builder, member, "key"),
                builder.use("key"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("cf"), "is_some")),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(builder.string(label + ": no field "), key_string(builder, builder.use("key"))),
                ),
            ),
        ),
        builder.let("c", builder.field(builder.use("cf"), "value", "m")),
    ]


def take_field_parts(builder):
    """The `takef` constructor's call: `(h, key)`, `h` the record handle (a variable reference): the field `key`
    taken out of its place (a field that drops: through its type's element aspect, the value owned by the taker; a
    plain field: its place, read where the result is bound)."""
    return [
        *_pair_parts(builder, "record take", ["hcv", "kcv"]),
        *_field_of_key(builder, "record take"),
        *place_lets(
            builder,
            "pl",
            builder.use("hcv"),
            builder.use("c"),
            aspect_call(builder, xx(builder), inner_field(builder, "rt"), "rt_m", "pst"),
            "ty",
            fail_return(builder),
        ),
        builder.if_only(
            _field_access(builder, builder.use("c"), "drops"),
            builder.return_(_element_function(builder, "elem_take_fn", entry("cv", builder.use("pl")))),
        ),
        return_method(builder, ok_code_value(builder, builder.use("pl"))),
    ]


def rest_parts(builder):
    """The `rest` constructor's call: `(h, key)`: every field that drops but `key` taken out of its place and
    dropped, then the record freed (the field `key` was taken out before)."""
    return [
        *_pair_parts(builder, "record take", ["hcv", "kcv"]),
        builder.let("codes", builder.list_new(code_type(builder))),
        builder.push(builder.use("codes"), code_value_code(builder, builder.use("hcv"))),
        *tm.parts_each(
            builder,
            fail_return(builder),
            "rf",
            lambda part: _drop_fields_loop(builder, part, builder.use("hcv"), builder.use("key")),
        ),
        builder.push(
            builder.use("codes"),
            code_value_code(
                builder,
                staged_in(
                    builder,
                    builder.call(
                        lower_times(builder, builder.field(builder.use("heap"), "free"), BODY_MODULE),
                        convert(
                            builder,
                            lower_times(builder, builder.use("ptr_cast"), BODY_MODULE),
                            builder.module_builder.as_(
                                graft(builder, builder.use("hcv")),
                                builder.lower(
                                    aspect_call(builder, xx(builder), inner_field(builder, "rt"), "rt_m", "pst")
                                ),
                            ),
                            builder.lower(inner_field(builder, "pv")),
                        ),
                    ),
                ),
            ),
        ),
        return_method(
            builder, ok_code_value(builder, code_value_no_value(builder, codes_sequence(builder, builder.use("codes"))))
        ),
    ]


def take_parts(builder):
    """The `take` constructor's call: `(r, key)`: the owned record `r` consumed (cast to the owned type `ot`: a
    binding's reference moves it, so a use of the binding after is an error), its field `key` taken out and yielded,
    every other field that drops dropped and the record freed. The field is checked before the record is moved."""

    def taken(result):
        # the field is taken into a binding before the rest drops and the record is freed; a field that drops leaves
        # the block by its move
        return builder.module_builder.labeled(
            "m",
            builder.sequence(
                builder.let("__h", graft(builder, builder.use("hcv"))),
                builder.let(
                    "__v",
                    builder.call(
                        builder.lower(builder.use("takef")),
                        builder.tuple(builder.use("__h"), graft(builder, builder.use("kcv"))),
                    ),
                ),
                builder.call(
                    builder.lower(builder.use("rest")),
                    builder.tuple(builder.use("__h"), graft(builder, builder.use("kcv"))),
                ),
                builder.module_builder.return_to("m", result),
            ),
        )

    return [
        *_pair_parts(builder, "record take", ["rcv", "kcv"]),
        *_field_of_key(builder, "record take"),
        builder.let(
            "ocv",
            unwrap_or(
                builder,
                cast_value(builder, xx(builder), loc(builder), inner_field(builder, "ot"), builder.use("rcv")),
                fail_return(builder),
            ),
        ),
        builder.let("hcv", retag_values(builder, builder.use("ocv"), inner_field(builder, "rt"))),
        *[
            builder.let(
                name,
                lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "rctor_" + name,
                        *[
                            entry(field_name, inner_field(builder, field_name))
                            for field_name in ["size"] + CONSTRUCTOR_TYPES
                        ],
                    ),
                ),
            )
            for name in ["takef", "rest"]
        ],
        *call_result(
            builder,
            unwrap_code_value_method(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.if_else(
                        _field_access(builder, builder.use("c"), "drops"),
                        builder.module_builder.as_(
                            builder.stage(
                                taken(builder.call(builder.field(builder.use("__v"), "move"), builder.tuple()))
                            ),
                            builder.module_builder.types_expr(),
                        ),
                        builder.module_builder.as_(
                            builder.stage(taken(builder.use("__v"))), builder.module_builder.types_expr()
                        ),
                    ),
                ),
            ),
        ),
    ]


def constructor_type(builder, statements, object_name, description, call_statements, extra_fields):
    """A constructor type `obj`: a constant callable (its lowering wrapper in host code, its empty, the function
    value, in a body) whose call emits
    the code of `call_stmts` (host statements) over the record's types and `extra_fields`; two are equal when they
    are the same constructor over equal record types."""
    spec = (
        [("size", builder.module_builder.types_int())]
        + [(field_name, eval_type(builder)) for field_name in CONSTRUCTOR_TYPES]
        + extra_fields
    )
    fields = [entry(field_name, field_type) for field_name, field_type in spec]
    define_interface(builder, statements, object_name + "_m", *fields)
    define_object(builder, statements, object_name, description, builder.record(*fields))
    statements.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, object_name + "_m"),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in spec],
        )
    )
    self_type(
        builder,
        statements,
        object_name,
        builder.string(description),
        builder.aspect_dispatch(aspect_id(builder, "function")),
        no_cast_from(builder),
        cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), object_name + "_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "rt"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), object_name + "_m", "rt"),
                    ),
                )
            ),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "function"),
            entry("call", body(builder, *call_statements)),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    return spec


def record_constructors(builder, statements, target):
    """The record constructor types: `rctor_new` (allocate, store the fields, yield the raw record), `rctor_store`,
    `rctor_drop`, and `rctor_take` (the consuming field take, over the owned type `ot`) with its two halves over the
    record handle, `rctor_takef` (the field taken out) and `rctor_rest` (the other fields dropped, the record freed)."""

    def new_parts():
        return [
            builder.let(
                "store",
                lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "rctor_store",
                        *[
                            entry(field_name, inner_field(builder, field_name))
                            for field_name in ["size"] + CONSTRUCTOR_TYPES
                        ],
                    ),
                ),
            ),
            *call_result(
                builder,
                staged_in(
                    builder,
                    builder.module_builder.labeled(
                        "m",
                        builder.sequence(
                            # the allocation as the struct's pointer: the handle's representation
                            builder.let(
                                "__p",
                                convert(
                                    builder,
                                    lower_times(builder, builder.use("ptr_cast"), BODY_MODULE),
                                    allocate(builder, target, builder.lower(inner_field(builder, "size"))),
                                    builder.lower(
                                        aspect_call(builder, xx(builder), inner_field(builder, "rt"), "rt_m", "pst")
                                    ),
                                ),
                            ),
                            builder.call(
                                builder.lower(builder.use("store")),
                                builder.tuple(builder.use("__p"), graft(builder, argument(builder, "argument"))),
                            ),
                            builder.module_builder.return_to(
                                "m",
                                builder.module_builder.as_(
                                    builder.use("__p"), builder.lower(inner_field(builder, "rt"))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ]

    constructor_type(builder, statements, "rctor_store", "record constructor store", store_parts(builder, "record"), [])
    constructor_type(builder, statements, "rctor_drop", "record constructor drop", drop_parts(builder), [])
    constructor_type(builder, statements, "rctor_new", "record constructor new", new_parts(), [])
    constructor_type(builder, statements, "rctor_takef", "record constructor take field", take_field_parts(builder), [])
    constructor_type(builder, statements, "rctor_rest", "record constructor take rest", rest_parts(builder), [])
    constructor_type(
        builder, statements, "rctor_take", "record constructor take", take_parts(builder), [("ot", eval_type(builder))]
    )


def types_of_record_code_value(builder, label, code_value, bind):
    """Host statements binding `bind` to the map of field key to declared type of the constant record of types
    `cv`, else erroring out (every field's type is taken before the errors of all of them leave)."""
    return [
        builder.let(
            bind + "_rk",
            aspect_lookup(
                builder, xx(builder), code_value_value_type(builder, code_value), aspect_interface(builder, "record")
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use(bind + "_rk"), "is_some")),
            return_method(
                builder, error_code_value(builder, loc(builder), label + ": fields must be a record of types")
            ),
        ),
        builder.let(bind, builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
        *tm.parts_each(
            builder,
            fail_return(builder),
            bind,
            lambda part: builder.foreach(
                interface_call(
                    builder,
                    aspect_interface(builder, "record"),
                    "take_fields",
                    builder.field(builder.use(bind + "_rk"), "value"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("value", code_value_value(builder, code_value)),
                    ),
                ),
                bind + "_en",
                part.block(
                    *const_type_argument(
                        builder,
                        label,
                        unwrap_or(builder, builder.field(builder.use(bind + "_en"), "value"), part.fail),
                        bind + "_ty",
                        part.fail,
                    ),
                    builder.call_method(
                        builder.use(bind),
                        "put",
                        builder.tuple(builder.field(builder.use(bind + "_en"), "key"), builder.use(bind + "_ty")),
                    ),
                ),
            ),
        ),
    ]


def types_of_struct(builder, label, struct_type, bind, fail):
    """Host statements binding `bind` to the map of field key to declared type of the struct type `st` (an
    `llvm.record`), else leaving by `fail` (a `Fail`)."""
    return [
        builder.let(
            bind + "_rk", aspect_lookup(builder, xx(builder), struct_type, aspect_interface(builder, "record"))
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use(bind + "_rk"), "is_some")),
            fail(label + ": struct must be a record type (llvm.record)"),
        ),
        builder.let(bind, builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
        builder.foreach(
            interface_call_no_argument(
                builder,
                aspect_interface(builder, "record"),
                "field_types",
                builder.field(builder.use(bind + "_rk"), "value"),
            ),
            bind + "_en",
            builder.call_method(
                builder.use(bind),
                "put",
                builder.tuple(
                    builder.field(builder.use(bind + "_en"), "key"),
                    builder.field(builder.use(bind + "_en"), "value"),
                ),
            ),
        ),
    ]


def fields_parts(builder, label, type_map, fail):
    """Host statements laying out the fields `tmap` (a map of field key to declared type): bind `caps` (the
    `rfield` list), `st` (the struct of the stored types, the layout), `size`, and `rtt` (the record handle type, a
    type value). Every field is checked before the errors of all of them leave by `fail` (a `Fail`)."""
    parts = []
    parts.append(builder.let("fl", builder.record(entry("v", floor_none(builder)))))
    parts.append(builder.let("caps", builder.list_new(lowered_object_type(builder, "rfield"))))
    parts.append(builder.let("stored", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))))
    parts += tm.parts_each(
        builder,
        fail,
        "fp",
        lambda part: builder.foreach(
            type_map,
            "cent",
            part.block(
                builder.let("cname", builder.field(builder.use("cent"), "key")),
                builder.let("cty", builder.field(builder.use("cent"), "value")),
                refuse_borrow_part(
                    builder,
                    label,
                    builder.concatenate(builder.string("field "), key_string(builder, builder.use("cname"))),
                    builder.use("cty"),
                    part.fail,
                ),
                builder.module_builder.set(
                    builder.field(builder.use("fl"), "v"),
                    unwrap_or(
                        builder,
                        builder.call(
                            builder.lower(builder.field(builder.use("destructor"), "floor_join")),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("acc", builder.field(builder.use("fl"), "v")),
                                entry("type", builder.use("cty")),
                            ),
                        ),
                        part.fail,
                    ),
                ),
                # a level reference (`L<i>`) field is plain data: its level is the record's floor
                builder.let(
                    "cdrops",
                    and_bool(
                        builder,
                        has_aspect_type(builder, xx(builder), builder.use("cty"), drop_aspect(builder)),
                        builder.not_(
                            has_aspect_type(
                                builder,
                                xx(builder),
                                builder.use("cty"),
                                builder.lower(builder.field(builder.use("destructor"), "lat_m")),
                            )
                        ),
                    ),
                ),
                builder.call_method(
                    builder.use("stored"), "put", builder.tuple(builder.use("cname"), builder.use("cty"))
                ),
                builder.push(
                    builder.use("caps"),
                    construct(
                        builder,
                        "rfield",
                        entry("key", builder.use("cname")),
                        entry("ty", builder.use("cty")),
                        entry("drops", builder.use("cdrops")),
                    ),
                ),
            ),
        ),
    )
    # The layout is the struct of the field types: the target's composite, laid out as C does.
    parts.append(
        builder.let(
            "st", builder.call(builder.lower(builder.field(builder.use("lib"), "h_record")), builder.use("stored"))
        )
    )
    parts.append(
        builder.let("pst", builder.call(builder.lower(builder.field(builder.use("lib"), "h_ptr")), builder.use("st")))
    )
    parts += size_of(builder, label, builder.use("st"), "size")
    parts.append(
        builder.let(
            "rtt",
            builder.module_builder.as_(
                construct(
                    builder,
                    "rt",
                    entry("caps", builder.use("caps")),
                    entry("size", builder.use("size")),
                    entry("floor", builder.field(builder.use("fl"), "v")),
                    entry("st", builder.use("st")),
                    entry("pst", builder.use("pst")),
                ),
                eval_type(builder),
            ),
        )
    )
    return parts


def constructor(builder, object_name, extra):
    """A constructor's lowering wrapper (host) of `obj` over the host's `rtt`, `size` and target types, plus the
    `extra` fields (pairs)."""
    return lower_wrapper(
        builder,
        construct(
            builder,
            object_name,
            entry("size", builder.use("size")),
            entry("rt", builder.use("rtt")),
            entry("pv", builder.use("pv")),
            *extra,
        ),
    )


def destroy_body(builder, drop_constructor, hooks):
    """Host expression: the staged destroy body of the record `rtt`: the `hooks` (host type values: dependencies
    over `rtt`) in order, the owned fields (the `drop` constructor `dropt_expr`, a host type value), then `free`;
    `self` is the record handle."""
    steps = [
        *[builder.call(lower_times(builder, hook, BODY_HOST), builder.use("self")) for hook in hooks],
        builder.call(lower_times(builder, drop_constructor, BODY_HOST), builder.use("self")),
        builder.call(
            lower_times(builder, builder.field(builder.use("heap"), "free"), BODY_MODULE),
            convert(
                builder,
                lower_times(builder, builder.use("ptr_cast"), BODY_MODULE),
                builder.module_builder.as_(builder.use("self"), lower_times(builder, builder.use("pst"), BODY_HOST)),
                lower_times(builder, builder.use("pv"), BODY_HOST),
            ),
        ),
    ]
    return builder.stage(builder.sequence(*steps))


def module_lets(builder, statements, target):
    """The module-level imports and types the record machinery lowers (for closure-llvm.atz too)."""
    target.imports(builder, statements, heap=True)
    statements.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    statements.append(builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE_SYS)))
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, statements)
    statements.append(builder.let("d", builder.define()))
    statements.append(builder.option_type_let())
    statements.append(builder.let("void", builder.field(builder.use("lib"), "void")))
    statements.append(builder.let("i32", builder.field(builder.use("lib"), "i32")))
    statements.append(builder.let("pv", builder.call(builder.field(builder.use("lib"), "ptr"), builder.use("void"))))
    statements.append(builder.let("ptr_cast", builder.field(builder.use("lib"), "ptr_cast")))
    statements.append(builder.let("ptr_to_int", builder.field(builder.use("lib"), "ptr_to_int")))
    statements.append(builder.let("int_to_ptr", builder.field(builder.use("lib"), "int_to_ptr")))
    # the null pointer: a declaration
    statements.append(
        builder.let(
            "null_v",
            builder.call(
                builder.field(builder.use("lib"), "ref_fn"),
                builder.record(entry("ref", builder.string("null")), entry("ty", builder.use("pv"))),
            ),
        )
    )


def host_lets(builder):
    """Host statements binding the target types the constructors take."""
    return [builder.let("pv", builder.lower(builder.use("pv")))]


def _owned_result(builder, destroy, take):
    """Host statements ending the const function: its constant result, the owned type over the host's `rtt` with
    its destroy body `destroy` (a host stage expression), its borrow types and `new` (`newt`); with `take`, the
    consuming field take over the owned type too (`taket`)."""
    out = [
        builder.let(
            "__owned",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "h_owning")),
                builder.record(
                    entry("under", builder.use("rtt")), entry("destroy", destroy), entry("new", builder.use("newt"))
                ),
            ),
        ),
    ]
    extra = []
    if take:
        out.append(
            builder.let(
                "taket",
                constructor(builder, "rctor_take", [entry("ot", builder.field(builder.use("__owned"), "type"))]),
            )
        )
        extra.append(("take", builder.use("taket")))
    out.append(
        tm.const_result(
            builder,
            *[(field_name, builder.field(builder.use("__owned"), field_name)) for field_name in ["type", "ref", "mut"]],
            ("new", builder.field(builder.use("__owned"), "new")),
            *extra,
        )
    )
    return out


def _type(builder, statements):
    """`record.type`: the layout, the destroy dependency, the owned type (in the staged result) and `new`."""
    parts = []
    parts += argument_fields(builder, "record.type", "fields")
    parts += host_lets(builder)
    parts += types_of_record_code_value(builder, "record.type", field(builder, builder.use("fields"), "fields"), "tmap")
    parts += fields_parts(builder, "record.type", builder.use("tmap"), fail_return(builder))
    parts.append(builder.let("dropt", constructor(builder, "rctor_drop", [])))
    parts.append(builder.let("newt", constructor(builder, "rctor_new", [])))
    parts += _owned_result(builder, destroy_body(builder, builder.use("dropt"), []), True)
    const_function(
        builder,
        statements,
        "type_b",
        "record.type",
        body(builder, *parts),
        result=owner_result(("new", "wrapper"), ("take", "wrapper")),
        arg=("rec", [("fields", ("keyed", "type"))]),
    )


def _over(builder, statements):
    """`record.over(S)`, `S` a struct type (an `llvm.record` of the declared field types): the handle type `raw`
    (for a drop dependency declared over it, `record.owning`), `ptr` (its representation, the struct's pointer type:
    a handle over the record takes that for its own representation, the one the record's layout stores, and views it
    as `raw` for the fields), the `store` constructor (storing the fields from a
    host tuple into a record pointer), `destroy` (the staged body dropping the owned fields and freeing the record,
    `self` the handle), `drop` (a dependency over `raw` dropping the owned fields without the free: the destroy of
    a block another owner frees, shared-llvm.atz's) and `size` (the block's bytes), for a library building its own
    owned type over the record (closure-llvm.atz, shared-llvm.atz).
    """
    parts = []
    parts += host_lets(builder)
    parts += const_type_argument(builder, "record.over", argument(builder, "argument"), "struct")
    parts += types_of_struct(builder, "record.over", builder.use("struct"), "tmap", fail_return(builder))
    parts += fields_parts(builder, "record.over", builder.use("tmap"), fail_return(builder))
    parts.append(builder.let("dropt", constructor(builder, "rctor_drop", [])))
    parts.append(builder.let("storet", constructor(builder, "rctor_store", [])))
    parts.append(
        builder.let(
            "destroy",
            builder.module_builder.as_(
                destroy_body(builder, builder.use("dropt"), []), builder.module_builder.types_expr()
            ),
        )
    )
    # the dependency's body: the staged drop (a stage over host values is a constant)
    parts.append(
        builder.let(
            "drop_body",
            builder.module_builder.as_(
                builder.stage(builder.call(lower_times(builder, builder.use("dropt"), BODY_HOST), builder.use("self"))),
                builder.module_builder.types_expr(),
            ),
        )
    )
    parts.append(
        builder.let(
            "drop",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                builder.record(
                    entry(
                        "name",
                        builder.concatenate(
                            builder.string("record_drop_"),
                            identifier_of(builder, type_description(builder, builder.use("rtt"))),
                        ),
                    ),
                    entry("params", builder.list_new(builder.module_builder.types_string(), builder.string("self"))),
                    entry(
                        "ty",
                        function_type_of(
                            builder,
                            builder.lower(builder.use("lib")),
                            [builder.use("rtt")],
                            builder.lower(builder.use("void")),
                        ),
                    ),
                    entry("body", builder.use("drop_body")),
                ),
            ),
        )
    )
    parts.append(
        tm.const_result(
            builder,
            ("raw", builder.use("rtt")),
            ("ptr", builder.use("pst")),
            ("store", builder.use("storet")),
            ("destroy", builder.use("destroy")),
            ("drop", builder.use("drop")),
            ("size", builder.use("size")),
        )
    )
    const_function(
        builder,
        statements,
        "over_b",
        "record.over",
        body(builder, *parts),
        result=(
            "rec",
            [
                ("raw", "type"),
                ("ptr", "type"),
                ("store", "wrapper"),
                ("destroy", "expr"),
                ("drop", "wrapper"),
                ("size", "int"),
            ],
        ),
        arg="type",
    )


def _owning(builder, statements):
    """`record.owning({struct, drop})`: the owned type over the record of the struct `struct` (see `record.over`)
    whose destroy runs `drop` (a dependency over `over(struct).raw`) before the owned fields drop and the record is
    freed. `drop` and `struct` are independent: `drop` is checked first, its errors gathered, then the struct's
    layout, a failure of which leaves with them too."""
    label = "record.owning"
    parts = []
    parts += argument_fields(builder, label, "fields")
    parts += host_lets(builder)
    parts.append(tm.gather_let(builder, "ow_ec"))
    wrapper_type = tm.bound_type(builder, "wrapper")

    def drop_value(fail):
        return [
            *const_argument(
                builder,
                label,
                unwrap_or(builder, builder.call_method(builder.use("fields"), "get", builder.string("drop")), fail),
                "wrapper",
                "drop",
                fail=fail,
            ),
            builder.if_only(
                builder.not_(
                    has_aspect_type(
                        builder,
                        xx(builder),
                        tm.wrapper_type(builder, builder.use("drop")),
                        aspect_interface(builder, "function"),
                    )
                ),
                fail(label + ": drop must be a dependency over the layout, lowered from an inner level"),
            ),
        ]

    parts.append(tm.part_option(builder, "ow_ec", "drop", wrapper_type, drop_value))
    # the struct's failures leave with the drop's errors gathered so far
    struct_failure = tm.fail_collect(
        builder,
        "ow_ec",
        return_method(builder, builder.eresult_errors(builder.module_builder.types_code_value(), builder.use("ow_ec"))),
    )
    parts += const_type_argument(
        builder,
        label,
        unwrap_or(builder, builder.call_method(builder.use("fields"), "get", builder.string("struct")), struct_failure),
        "struct",
        struct_failure,
    )
    parts += types_of_struct(builder, label, builder.use("struct"), "tmap", struct_failure)
    parts += fields_parts(builder, label, builder.use("tmap"), struct_failure)
    parts.append(tm.fail_gathered(builder, "ow_ec", fail_return(builder)))
    parts.append(tm.part_value(builder, "drop"))
    parts.append(builder.let("dropt", constructor(builder, "rctor_drop", [])))
    parts.append(builder.let("newt", constructor(builder, "rctor_new", [])))
    parts += _owned_result(builder, destroy_body(builder, builder.use("dropt"), [builder.use("drop")]), False)
    const_function(
        builder,
        statements,
        "owning_b",
        label,
        body(builder, *parts),
        result=owner_result(("new", "wrapper")),
        arg=("rec", [("struct", "type"), ("drop", "wrapper")]),
    )


def module(builder):
    target = TargetLlvm()
    statements = []
    module_lets(builder, statements, target)
    record_field(builder, statements)
    record_handle(builder, statements, "record")
    record_constructors(builder, statements, target)
    _type(builder, statements)
    _over(builder, statements)
    _owning(builder, statements)
    statements.append(builder.finish(builder.use("d")))
    statements.append(
        builder.return_(
            builder.record(
                *[entry(name, builder.field(builder.use(name + "_b"), "func")) for name in ["type", "over", "owning"]],
                # the handle type's interface (size, fields, struct), for a library reading an `over` result
                entry("handle_m", object_type(builder, "rt_m")),
            )
        )
    )

    return statements
