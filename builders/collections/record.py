"""record_llvm.atz: heap records with typed fields: a heap-allocated struct with an owner and mutable field places,
built on the target's composite (`llvm.record`: the struct, its C layout the one layout). Memory comes from libc; an
allocation that fails traps.

`record.type({fields: {name: type, ...}})` yields `{type, ref, mut, new}` for constant field types (each with
values.atz's `size` aspect): `type` is the owned record (destructor.atz) over the record handle (the struct's pointer
type `ptr(layout)` by representation), `ref`/`mut` its borrow types. `new({name: value, ...})` (a constant callable: its
lowering wrapper, the function value where lowered) allocates the record (libc), stores every field and yields the owned
record: the only way one is made. On a record value `item`, `item.name` is the field's place: it reads and assigns. A
field whose type drops is stored as itself and handled through its type's element aspect (values.atz's
`element_aspect`): `new` puts the value (moving it: the record owns it from then on), `item.name` is its in-place use
(an owned type's is a mutable borrow: assigning an owned value through it destroys the old one; a record with owned
fields' an element view), and the record's destroy takes it out and drops it. Dropping an owned record drops those
fields, then frees the record. A level reference field (`L<i>`) is plain data.

`record.type`'s result also has `take`, the consuming field take (Rust's `let Record {field, ..} = item`): `take((item,
key))`, `item` the owned record and `key` a constant field key, consumes `item` (a binding's reference moves it: a use
of the binding after is a compile error), takes the field out (a field that drops: through its element aspect, the value
owned by the result; a plain field: its value), drops every other field that drops, frees the record and yields the
field. `record.owning`'s records have no `take`: their destroy runs a dependency first, which a take would skip.

The fields are laid out by the struct of their types (`llvm.record({name: type})`, `record_handle.layout`): each at
its C offset in canonical key order, the size the struct's; a record without fields has no storage (a null pointer,
which `free` ignores). A field's place is the struct's field through the handle as its representation, `ptr(layout)`.

`record.over(S)`, for a struct type `S` (an `llvm.record` whose fields are the declared types, owned ones included),
yields `{raw, ptr, store, destroy, drop, size}` (see `_over`), and `record.owning({struct: S, drop})` the same
`{type, ref, mut, new}` as `record.type` over it, where `drop` is a dependency over `raw` the destroy runs first,
with the fields still intact, before dropping the owned ones and freeing: a record that must undo something as it
goes (a listener removing itself) declares that dependency over `over(S).raw` and makes its owned type from both.
`types.record` (the dynamic target's value record) is a different thing: a value, not a heap block.

The Python functions here also define the record machinery inside closure_llvm.atz (a closure's captures are such a
record): `fields_parts`, `constructor`, `destroy_body` are the host statements a const function uses to lay a record
out, make its constructor and its destroy dependency.
"""

from .. import target_builder

from ..source_builder import entry
from ..memory.destructor import (
    refuse_borrow_part,
    floor_none,
    levels_dispatch,
    levels_implementation,
)
from ..core import values
from ..memory import destructor, lifetimes
from ..target_builder import (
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
    unwrap_or,
    lower_times,
    xx,
)
from .vec import size_of

FILE = "record_llvm.atz"

# Stage depths: a dependency body made in a const function's host body, or a `staged_in` in a module-level method
# body, is two stages below the module and one below the enclosing body's locals.
BODY_MODULE = 2
BODY_HOST = 1

# The constructor kinds: `new` allocates and stores (through `store`, over the record argument), `drop` destroys the
# owned fields. A constructor carries the record handle type and the target types it allocates and frees with; the
# pointer conversion is the module's.
CONSTRUCTOR_TYPES = ["record_handle", "pointer_void"]


def _field_access(builder, field_object, name):
    return builder.call_method(field_object, name, builder.tuple())


def _element_function(builder, name, *fields):
    """values.atz's element operation host function `name` (`element_use_function`, `element_put_function`,
    `element_take_function`) on `fields`: an eresult(cve)."""
    return builder.call(
        builder.lower(builder.field(builder.use("values"), name)),
        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), *fields),
    )


def record_place(builder, statements):
    """The host function `record_place({xx, loc, pointer, field, struct_pointer})`: the place of the field `field` (a
    `record_field`) in the record at `pointer` (a code value of the handle, a variable reference), viewed as its stored
    type: the struct's field through the pointer as its representation `struct_pointer` (`ptr(layout)`), retagged to
    that type (the same representation); an eresult(code_value)."""
    target_builder.function_definition(
        builder,
        statements,
        "record",
        "record_place",
        builder.record(
            entry("xx", target_builder.xx_type(builder)),
            entry("loc", target_builder.loc_type(builder)),
            entry("pointer", builder.module_builder.types_code_value()),
            entry("field", object_type(builder, "record_field")),
            entry("struct_pointer", eval_type(builder)),
        ),
        builder.call(builder.module_builder.types_eresult(), builder.module_builder.types_code_value()),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "record_place",
        body(
            builder,
            builder.let(
                "place_value", retag_values(builder, argument(builder, "pointer"), argument(builder, "struct_pointer"))
            ),
            # the record the pointer points at (its element 0), then the record's field
            builder.let(
                "place_record",
                unwrap_code_value_method(
                    builder,
                    const_eval_in(
                        builder,
                        xx(builder),
                        loc(builder),
                        builder.stage(
                            pointer_at(builder, graft(builder, builder.use("place_value")), builder.number(0))
                        ),
                    ),
                ),
            ),
            builder.let(
                "place_field",
                unwrap_code_value_method(
                    builder,
                    interface_call(
                        builder,
                        aspect_interface(builder, "field"),
                        "field",
                        aspect_of_type(
                            builder,
                            xx(builder),
                            code_value_value_type(builder, builder.use("place_record")),
                            aspect_interface(builder, "field"),
                        ),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("value", builder.use("place_record")),
                            entry("key", _field_access(builder, argument(builder, "field"), "key")),
                        ),
                    ),
                ),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    retag_values(
                        builder,
                        builder.use("place_field"),
                        _field_access(builder, argument(builder, "field"), "stored_type"),
                    ),
                )
            ),
        ),
    )


def place_lets(builder, bind, pointer_code_value, field_object, pointer_struct_type, fail):
    """Host statements binding `bind` to the place of the field `field_object` in the record at `pointer_code_value`
    through the struct's pointer type `pointer_struct_type` (`record_place`); an error leaves by `fail` (a `Fail`)."""
    return [
        builder.let(
            bind,
            unwrap_or(
                builder,
                builder.call(
                    builder.lower(builder.use("record_place")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("pointer", pointer_code_value),
                        entry("field", field_object),
                        entry("struct_pointer", pointer_struct_type),
                    ),
                ),
                fail,
            ),
        )
    ]


def labeled_fail(builder, result_inner):
    """The `fail` of a host function over a `label` argument (the calling const function's name) yielding
    `eresult(result_inner)`: its messages, made with the empty label (they start with `": "`), prefixed by the label."""
    return target_builder.Fail(
        lambda message: return_method(
            builder,
            builder.eresult_error(
                result_inner,
                loc(builder),
                builder.concatenate(
                    argument(builder, "label"), builder.string(message) if isinstance(message, str) else message
                ),
            ),
        ),
        lambda errors: return_method(builder, builder.eresult_errors(result_inner, errors)),
        True,
    )


def type_argument(builder, label, code_value, bind, fail):
    """`const_type_argument` of the code value `code_value` bound once (as `bind + "_code_value"`)."""
    return [
        builder.let(bind + "_code_value", code_value),
        *const_type_argument(builder, label, builder.use(bind + "_code_value"), bind, fail),
    ]


def record_field_find(builder, statements):
    """The host function `record_field_find({record_fields, key})`: an option of `{at, member}`, the position and the
    member of the `record_field` list `record_fields` whose key is the constkey `key`."""
    found_type = target_builder.member_find_type(builder, object_type(builder, "record_field"))
    target_builder.function_definition(
        builder,
        statements,
        "record",
        "record_field_find",
        builder.record(
            entry("record_fields", builder.list_type(object_type(builder, "record_field"))),
            entry("key", builder.module_builder.types_constkey()),
        ),
        builder.module_builder.call(builder.module_builder.types_option(), found_type),
    )
    target_builder.function_implementation(
        builder,
        statements,
        "record_field_find",
        body(
            builder,
            builder.return_(
                target_builder.member_find(
                    builder,
                    argument(builder, "record_fields"),
                    lowered_object_type(builder, "record_field"),
                    lambda member: _field_access(builder, member, "key"),
                    argument(builder, "key"),
                )
            ),
        ),
    )


def field_find(builder, record_fields, key):
    """An option of `{at, member}`: the field `key` (a constkey) of the `record_field` list `record_fields`
    (`record_field_find`)."""
    return builder.call(
        builder.lower(builder.use("record_field_find")),
        builder.record(entry("record_fields", record_fields), entry("key", key)),
    )


def record_field(builder, statements):
    """A field: its key, type (`stored_type`) and whether it drops (`drops`: handled through its type's element aspect);
    its offset is the struct's (`record_handle.layout`)."""
    fields = [
        ("key", builder.module_builder.types_constkey()),
        ("stored_type", eval_type(builder)),
        ("drops", bool_type(builder)),
    ]
    define_object(
        builder,
        statements,
        "record_field",
        "record field",
        builder.record(*[entry(field_name, field_type) for field_name, field_type in fields]),
    )
    for field_name, field_type in fields:
        accessor(builder, statements, "record_field", field_name, field_type)


def record_handle(builder, statements, description):
    """The record handle type `record_handle`: the struct's pointer `layout_pointer` whose fields are the record's field
    places (the struct `layout`'s, through the handle as that pointer); two handle types are equal when their structs
    are.
    """
    fields = [
        entry("record_fields", builder.list_type(object_type(builder, "record_field"))),
        entry("size", builder.module_builder.types_int()),
        entry("floor", builder.field(builder.use("destructor"), "floor_type")),
        entry("layout", eval_type(builder)),
        entry("layout_pointer", eval_type(builder)),
    ]

    field_body = body(
        builder,
        builder.let(
            "found_field",
            field_find(builder, inner_field(builder, "record_fields"), argument(builder, "key")),
        ),
        builder.if_only(
            builder.field(builder.use("found_field"), "is_some"),
            builder.sequence(
                *place_lets(
                    builder,
                    "__place",
                    argument(builder, "value"),
                    builder.field(builder.use("found_field"), "value", "member"),
                    inner_field(builder, "layout_pointer"),
                    fail_return(builder),
                ),
                builder.if_only(
                    builder.not_(
                        _field_access(builder, builder.field(builder.use("found_field"), "value", "member"), "drops")
                    ),
                    return_method(builder, ok_code_value(builder, builder.use("__place"))),
                ),
                return_method(
                    builder, _element_function(builder, "element_use_function", entry("cv", builder.use("__place")))
                ),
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
        "record_handle",
        "record_handle_interface",
        description,
        fields,
        {},
        [],
        under="layout_pointer",
        from_under=True,
        description_expression=builder.string(description),
        identity="layout",
        field=field_body,
        extra_dispatch=[levels_dispatch(builder)],
    )
    levels_implementation(builder, statements, "record_handle")


def record_codes(builder, statements):
    """The host function `record_codes({xx, loc, codes})`: the target's sequence of the host code values in the list
    `codes`, as a code value with no value; an eresult(code_value)."""
    host_function(
        builder,
        statements,
        "record",
        "record_codes",
        [entry("codes", builder.use("record_codes_type"))],
        builder.module_builder.types_code_value(),
        builder.let(
            "codes_code",
            unwrap_code_value_method(
                builder,
                interface_call(
                    builder,
                    builder.module_builder.eval_target(),
                    "seq",
                    builder.field(xx(builder), "target"),
                    builder.record(entry("loc", loc(builder)), entry("entries", argument(builder, "codes"))),
                ),
            ),
        ),
        builder.return_(ok_code_value(builder, code_value_no_value(builder, builder.use("codes_code")))),
    )


def codes_result(builder):
    """Leaves the constructor's call with the code value of its `codes` in sequence (`record_codes`)."""
    return return_method(builder, host_call(builder, "record_codes", entry("codes", builder.use("codes"))))


def allocate(builder, target, size_expression):
    """Staged (in a module method body): the record's pointer, null for a record without storage (the module's
    `null_pointer`, a host declaration)."""
    return builder.if_else(
        builder.equal(size_expression, builder.number(0)),
        target.null(builder, BODY_MODULE),
        target.malloc(builder, size_expression, BODY_MODULE),
    )


def _staged_or(builder, expression, fail):
    """The code value of `expression` staged in (`staged_in`), its errors leaving by `fail` (a `Fail`)."""
    return unwrap_or(builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(expression)), fail)


def store_parts(builder, label):
    """The `store` constructor's call: `(pointer, {name: value, ...})`, each field's value cast to its type into its
    place (a field that drops: put through its type's element aspect, moving the value: the record owns it from then
    on). The two elements, then every field, are taken before any failure leaves: the errors of all of them are the
    call's."""

    def fields_loop(part):
        # in the order of the record value's parts, which is the order its code evaluates them in (a part's value
        # may be computed by an earlier part's code)
        return builder.foreach(
            builder.use("fields"),
            "field_entry",
            part.block(
                builder.let(
                    "found_field",
                    field_find(
                        builder, builder.use("handle_record_fields"), builder.field(builder.use("field_entry"), "key")
                    ),
                ),
                builder.if_only(
                    builder.not_(builder.field(builder.use("found_field"), "is_some")),
                    part.fail(
                        builder.concatenate(
                            builder.string(label + ": no field "),
                            key_string(builder, builder.field(builder.use("field_entry"), "key")),
                        )
                    ),
                ),
                builder.let("field_object", builder.field(builder.use("found_field"), "value", "member")),
                builder.let(
                    "value_code_value",
                    unwrap_or(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            _field_access(builder, builder.use("field_object"), "stored_type"),
                            unwrap_or(builder, builder.field(builder.use("field_entry"), "value"), part.fail),
                        ),
                        part.fail,
                    ),
                ),
                *place_lets(
                    builder,
                    "place",
                    builder.use("pointer_code_value"),
                    builder.use("field_object"),
                    builder.use("handle_layout_pointer"),
                    part.fail,
                ),
                builder.let(
                    "store_code_value",
                    builder.if_else(
                        _field_access(builder, builder.use("field_object"), "drops"),
                        unwrap_or(
                            builder,
                            _element_function(
                                builder,
                                "element_put_function",
                                entry("place", builder.use("place")),
                                entry("cv", builder.use("value_code_value")),
                            ),
                            part.fail,
                        ),
                        _staged_or(
                            builder,
                            builder.module_builder.set(
                                graft(builder, builder.use("place")), graft(builder, builder.use("value_code_value"))
                            ),
                            part.fail,
                        ),
                    ),
                ),
                builder.push(builder.use("codes"), code_value_code(builder, builder.use("store_code_value"))),
            ),
        )

    return [
        builder.let(
            "store_pair",
            unwrap_or(
                builder,
                host_call(builder, "record_pair", entry("pair", argument(builder, "argument"))),
                fail_return(builder),
            ),
        ),
        builder.let("pointer_code_value", builder.field(builder.use("store_pair"), "first")),
        builder.let("record_code_value", builder.field(builder.use("store_pair"), "second")),
        # the record's parts through its record aspect, looked up once
        builder.let(
            "record_aspect",
            aspect_lookup(
                builder,
                xx(builder),
                code_value_value_type(builder, builder.use("record_code_value")),
                aspect_interface(builder, "record"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("record_aspect"), "is_some")),
            return_method(
                builder, error_code_value(builder, loc(builder), label + ": new takes a record of the fields")
            ),
        ),
        builder.let(
            "fields",
            interface_call(
                builder,
                aspect_interface(builder, "record"),
                "take_fields",
                builder.field(builder.use("record_aspect"), "value"),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("value", code_value_value(builder, builder.use("record_code_value"))),
                ),
            ),
        ),
        builder.let("codes", builder.list_new(code_type(builder))),
        builder.push(builder.use("codes"), code_value_code(builder, builder.use("pointer_code_value"))),
        # every field is given
        *target_builder.parts_each(
            builder,
            fail_return(builder),
            "store_given",
            lambda part: builder.foreach(
                builder.use("handle_record_fields"),
                "field_object",
                part.block(
                    builder.let(
                        "field_code_value",
                        unwrap_or(
                            builder,
                            builder.call_method(
                                builder.use("fields"), "get", _field_access(builder, builder.use("field_object"), "key")
                            ),
                            part.fail,
                        ),
                    )
                ),
            ),
        ),
        *target_builder.parts_each(builder, fail_return(builder), "store_fields", fields_loop),
        codes_result(builder),
    ]


def _drop_fields_loop(builder, part, handle_code_value, skip):
    """The loop taking every field that drops (but the field `skip`, an option of a constkey, names) of the record at
    `handle_code_value` out of its place and dropping it, its codes pushed to `codes`."""
    drops = and_bool(
        builder,
        _field_access(builder, builder.use("field_object"), "drops"),
        builder.not_(
            and_bool(
                builder,
                builder.field(skip, "is_some"),
                builder.equal(_field_access(builder, builder.use("field_object"), "key"), builder.field(skip, "value")),
            )
        ),
    )
    return builder.foreach(
        builder.use("handle_record_fields"),
        "field_object",
        part.block(
            builder.if_only(
                drops,
                builder.sequence(
                    *place_lets(
                        builder,
                        "place",
                        handle_code_value,
                        builder.use("field_object"),
                        builder.use("handle_layout_pointer"),
                        part.fail,
                    ),
                    builder.let(
                        "taken_code_value",
                        unwrap_or(
                            builder,
                            _element_function(builder, "element_take_function", entry("cv", builder.use("place"))),
                            part.fail,
                        ),
                    ),
                    builder.push(builder.use("codes"), code_value_code(builder, builder.use("taken_code_value"))),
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
                                            code_value_value(builder, builder.use("taken_code_value")),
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


def record_drop_codes(builder, statements):
    """The host function `record_drop_codes({xx, loc, record_fields, struct_pointer, handle, skip})`: the codes of
    the record handle `handle` (a code value) then of every field of `record_fields` that drops but the one the
    constkey option `skip` names, taken out of its place (through the struct pointer type `struct_pointer`) and
    dropped; every field is staged before any failure leaves."""
    codes_type = builder.lower(builder.use("record_codes_type"))
    host_function(
        builder,
        statements,
        "record",
        "record_drop_codes",
        [
            entry("record_fields", builder.list_type(object_type(builder, "record_field"))),
            entry("struct_pointer", eval_type(builder)),
            entry("handle", builder.module_builder.types_code_value()),
            entry(
                "skip",
                builder.module_builder.call(
                    builder.module_builder.types_option(), builder.module_builder.types_constkey()
                ),
            ),
        ],
        builder.use("record_codes_type"),
        builder.let("handle_record_fields", argument(builder, "record_fields")),
        builder.let("handle_layout_pointer", argument(builder, "struct_pointer")),
        builder.let("codes", builder.list_new(code_type(builder))),
        builder.push(builder.use("codes"), code_value_code(builder, argument(builder, "handle"))),
        *target_builder.parts_each(
            builder,
            target_builder.fail_eresult(builder, codes_type, loc(builder)),
            "drop_fields",
            lambda part: _drop_fields_loop(builder, part, argument(builder, "handle"), argument(builder, "skip")),
        ),
        builder.return_(builder.eresult_ok(codes_type, builder.use("codes"))),
    )


def drop_codes(builder, handle_code_value, skip):
    """Host statement binding `codes` to the record's drop codes (`record_drop_codes`) of the handle
    `handle_code_value`, but the field the constkey option `skip` names; an error leaves the call."""
    return builder.let(
        "codes",
        unwrap_or(
            builder,
            host_call(
                builder,
                "record_drop_codes",
                entry("record_fields", builder.use("handle_record_fields")),
                entry("struct_pointer", builder.use("handle_layout_pointer")),
                entry("handle", handle_code_value),
                entry("skip", skip),
            ),
            fail_return(builder),
        ),
    )


def drop_parts(builder):
    """The `drop` constructor's call: `(self)`, each field that drops taken out of its place (its type's element
    aspect) and dropped (`record_drop_codes`)."""
    return [
        drop_codes(
            builder, argument(builder, "argument"), builder.option_none(builder.module_builder.types_constkey())
        ),
        codes_result(builder),
    ]


def host_function(builder, statements, prefix, name, fields, result_type, *body_statements):
    """The module's host function `name` (`prefix` its definition's) over the record of `fields` (entries) and `xx`,
    `loc`, yielding `eresult(result_type)` (a module-level type)."""
    target_builder.function_definition(
        builder,
        statements,
        prefix,
        name,
        builder.record(
            entry("xx", target_builder.xx_type(builder)), entry("loc", target_builder.loc_type(builder)), *fields
        ),
        builder.call(builder.module_builder.types_eresult(), result_type),
    )
    target_builder.function_implementation(builder, statements, name, body(builder, *body_statements))


def host_call(builder, name, *fields):
    """A call of the module's host function `name` on `xx`, `loc` and `fields` (entries): its eresult."""
    return builder.call(
        builder.lower(builder.use(name)),
        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), *fields),
    )


def call_result_function(builder, statements, prefix, name):
    """The host function `name` (`call_result`) of a constructor's call: `{xx, loc, function, result}`, the function's
    code value and the call's result code value, yielding the result with the function's own code run first."""
    host_function(
        builder,
        statements,
        prefix,
        name,
        [
            entry("function", builder.module_builder.types_code_value()),
            entry("result", builder.module_builder.types_code_value()),
        ],
        builder.module_builder.types_code_value(),
        *call_result(builder, argument(builder, "result")),
    )


def call_result_of(builder, name, result_expression):
    """Statements ending a function `call` body with the host function `name` (`call_result_function`) over the code
    value `result_expression`."""
    return [
        return_method(
            builder,
            host_call(
                builder,
                name,
                entry("function", argument(builder, "function")),
                entry("result", result_expression),
            ),
        )
    ]


def record_take_functions(builder, statements):
    """The host functions over a constructor call's pair argument: `record_pair({xx, loc, pair})`, its two code
    values (`first`, `second`; both are taken before any failure leaves); `record_take_key({xx, loc, argument,
    record_handle})`, the pair (`first`, `second`) whose second is a constant key (`key`) naming a field (`field`) of
    the record handle type `record_handle`, else an error."""

    def result_type(name, fields):
        statements.append(builder.let(name, builder.record(*[entry(n, t) for n, t in fields])))
        return builder.lower(builder.use(name))

    code_value = builder.module_builder.types_code_value
    pair_inner = result_type("record_pair_result", [("first", code_value()), ("second", code_value())])
    pair_fail = target_builder.fail_eresult(builder, pair_inner, loc(builder))
    names = ["first", "second"]
    host_function(
        builder,
        statements,
        "record",
        "record_pair",
        [entry("pair", code_value())],
        builder.use("record_pair_result"),
        builder.let("elements", composite_parts(builder, argument(builder, "pair"), "record")),
        target_builder.gather_let(builder, "pair_errors"),
        *[
            target_builder.part_option(
                builder,
                "pair_errors",
                name,
                code_value_type(builder),
                lambda fail, i=i, name=name: [
                    builder.let(
                        name,
                        unwrap_or(
                            builder,
                            builder.call_method(
                                builder.use("elements"), "get", target_builder.index_key(builder, builder.int_of(i))
                            ),
                            fail,
                        ),
                    )
                ],
            )
            for i, name in enumerate(names)
        ],
        target_builder.fail_gathered(builder, "pair_errors", pair_fail),
        *[target_builder.part_value(builder, name) for name in names],
        builder.return_(builder.eresult_ok(pair_inner, builder.record(*[entry(n, builder.use(n)) for n in names]))),
    )
    key_fields = [
        ("first", code_value()),
        ("second", code_value()),
        ("key", builder.module_builder.types_constkey()),
        ("field", object_type(builder, "record_field")),
    ]
    key_inner = result_type("record_take_key_result", key_fields)
    key_fail = target_builder.fail_eresult(builder, key_inner, loc(builder))
    host_function(
        builder,
        statements,
        "record",
        "record_take_key",
        [entry("argument", code_value()), entry("record_handle", eval_type(builder))],
        builder.use("record_take_key_result"),
        builder.let(
            "pair",
            unwrap_or(
                builder, host_call(builder, "record_pair", entry("pair", argument(builder, "argument"))), key_fail
            ),
        ),
        *[builder.let(name, builder.field(builder.use("pair"), name)) for name in names],
        *const_argument(builder, "record take", builder.use("second"), "key", "key", fail=key_fail),
        builder.let(
            "found_field",
            field_find(
                builder,
                aspect_call(
                    builder, xx(builder), argument(builder, "record_handle"), "record_handle_interface", "record_fields"
                ),
                builder.use("key"),
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("found_field"), "is_some")),
            key_fail(
                builder.concatenate(builder.string("record take: no field "), key_string(builder, builder.use("key")))
            ),
        ),
        builder.let("field", builder.field(builder.use("found_field"), "value", "member")),
        builder.return_(
            builder.eresult_ok(key_inner, builder.record(*[entry(n, builder.use(n)) for n, _ in key_fields]))
        ),
    )


def _take_key_parts(builder, names):
    """Host statements binding the two code values of the call's argument, a pair, to `names`, the second, a constant
    key, as `key`, and the field it names as `field_object` (`record_take_key`)."""
    return [
        builder.let(
            "__take_key",
            unwrap_or(
                builder,
                host_call(
                    builder,
                    "record_take_key",
                    entry("argument", argument(builder, "argument")),
                    entry("record_handle", inner_field(builder, "record_handle")),
                ),
                fail_return(builder),
            ),
        ),
        *[
            builder.let(name, builder.field(builder.use("__take_key"), part))
            for name, part in zip(names + ["key", "field_object"], ["first", "second", "key", "field"])
        ],
    ]


def take_field_parts(builder):
    """The `take_field` constructor's call: `(handle, key)`, `handle` the record handle (a variable reference): the
    field `key` taken out of its place (a field that drops: through its type's element aspect, the value owned by the
    taker; a plain field: its place, read where the result is bound)."""
    return [
        *place_lets(
            builder,
            "place",
            builder.use("handle_code_value"),
            builder.use("field_object"),
            builder.use("handle_layout_pointer"),
            fail_return(builder),
        ),
        builder.if_only(
            _field_access(builder, builder.use("field_object"), "drops"),
            return_method(
                builder, _element_function(builder, "element_take_function", entry("cv", builder.use("place")))
            ),
        ),
        return_method(builder, ok_code_value(builder, builder.use("place"))),
    ]


def rest_parts(builder):
    """The `rest` constructor's call: `(handle, key)`: every field that drops but `key` taken out of its place and
    dropped, then the record freed (the field `key` was taken out before)."""
    return [
        drop_codes(
            builder,
            builder.use("handle_code_value"),
            builder.option_some(builder.module_builder.types_constkey(), builder.use("key")),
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
                            lower_times(builder, builder.use("pointer_cast"), BODY_MODULE),
                            builder.module_builder.as_(
                                graft(builder, builder.use("handle_code_value")),
                                builder.lower(builder.use("handle_layout_pointer")),
                            ),
                            builder.lower(inner_field(builder, "pointer_void")),
                        ),
                    ),
                ),
            ),
        ),
        codes_result(builder),
    ]


def take_parts(builder):
    """The `take` constructor's call: `(owned, key)`: the owned record `owned` consumed (cast to the owned type
    `owned_type`: a binding's reference moves it, so a use of the binding after is an error), its field `key` taken out
    and yielded, every other field that drops dropped and the record freed. The field is checked before the record is
    moved."""

    def taken(result):
        # the field is taken into a binding before the rest drops and the record is freed; a field that drops leaves
        # the block by its move
        return builder.module_builder.labeled(
            "method",
            builder.sequence(
                builder.let("__handle", graft(builder, builder.use("handle_code_value"))),
                builder.let(
                    "__value",
                    builder.call(
                        builder.lower(builder.use("take_field")),
                        builder.tuple(builder.use("__handle"), graft(builder, builder.use("key_code_value"))),
                    ),
                ),
                builder.call(
                    builder.lower(builder.use("rest")),
                    builder.tuple(builder.use("__handle"), graft(builder, builder.use("key_code_value"))),
                ),
                builder.module_builder.return_to("method", result),
            ),
        )

    return [
        *_take_key_parts(builder, ["record_code_value", "key_code_value"]),
        builder.let(
            "owned_code_value",
            unwrap_or(
                builder,
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    inner_field(builder, "owned_type"),
                    builder.use("record_code_value"),
                ),
                fail_return(builder),
            ),
        ),
        builder.let(
            "handle_code_value",
            retag_values(builder, builder.use("owned_code_value"), inner_field(builder, "record_handle")),
        ),
        *[
            builder.let(
                name,
                lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "record_constructor",
                        kind_entry(builder, name),
                        *[
                            entry(field_name, inner_field(builder, field_name))
                            for field_name in ["size"] + CONSTRUCTOR_TYPES
                        ],
                    ),
                ),
            )
            for name in ["take_field", "rest"]
        ],
        *call_result_of(
            builder,
            "record_call_result",
            unwrap_code_value_method(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.if_else(
                        _field_access(builder, builder.use("field_object"), "drops"),
                        builder.module_builder.as_(
                            builder.stage(
                                taken(builder.call(builder.field(builder.use("__value"), "move"), builder.tuple()))
                            ),
                            builder.module_builder.types_expr(),
                        ),
                        builder.module_builder.as_(
                            builder.stage(taken(builder.use("__value"))), builder.module_builder.types_expr()
                        ),
                    ),
                ),
            ),
        ),
    ]


def kind_entry(builder, kind):
    """The `kind` field of a constructor of the kind `kind` (a constkey naming it)."""
    return entry("kind", builder.module_builder.as_(builder.string(kind), builder.module_builder.types_constkey()))


def is_kind(builder, kind):
    """Whether the constructor (`inner`) is of the kind `kind`."""
    return target_builder.key_equals(builder, inner_field(builder, "kind"), kind)


def kind_dispatch(builder, kinds, last):
    """Host statements of a constructor's call choosing by its kind: each of `kinds` (`(kind, statements)`, statements
    leaving the call) when the constructor is of that kind, else the statements `last`."""
    return [
        *[
            builder.if_only(is_kind(builder, kind), builder.sequence(*kind_statements))
            for kind, kind_statements in kinds
        ],
        *last,
    ]


def constructor_type(builder, statements, object_name, kinds, extra_fields, call_statements):
    """A constructor type `obj`: a constant callable (its lowering wrapper in host code, its empty, the function
    value, in a body) of one of `kinds` (`(kind, description)`, its constkey field `kind` naming it) whose call emits
    the code of the host statements `call_statements` (choosing by the kind: `kind_dispatch`) over the record's types
    and `extra_fields`; two are equal when they are the same kind of constructor over
    equal record types."""
    spec = (
        [("kind", builder.module_builder.types_constkey()), ("size", builder.module_builder.types_int())]
        + [(field_name, eval_type(builder)) for field_name in CONSTRUCTOR_TYPES]
        + extra_fields
    )
    fields = [entry(field_name, field_type) for field_name, field_type in spec]
    interface_name = object_name + "_interface"
    define_interface(builder, statements, interface_name, *fields)
    define_object(builder, statements, object_name, kinds[0][1], builder.record(*fields))
    statements.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, interface_name),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in spec],
        )
    )

    def described(description):
        return builder.module_builder.as_(builder.string(description), builder.module_builder.types_string())

    self_type(
        builder,
        statements,
        object_name,
        builder.module_builder.if_of(
            [(is_kind(builder, kind), described(description)) for kind, description in kinds[:-1]],
            described(kinds[-1][1]),
        ),
        builder.aspect_dispatch(aspect_id(builder, "function")),
        no_cast_from(builder),
        cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, xx(builder), argument(builder, "other"), interface_name)),
                builder.return_(builder.boolean(False)),
            ),
            builder.return_(
                and_bool(
                    builder,
                    builder.equal(
                        inner_field(builder, "kind"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), interface_name, "kind"),
                    ),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "record_handle"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), interface_name, "record_handle"),
                    ),
                )
            ),
        ),
    )
    statements.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(builder, *call_statements),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    return spec


def record_constructors(builder, statements, target):
    """The record constructor types: `record_constructor` of the kinds `new` (allocate, store the fields, yield the raw
    record), `store`, `drop`, and the two halves of the consuming field take over the record handle, `take_field` (the
    field taken out) and `rest` (the other fields dropped, the record freed); and `record_constructor_take` (the
    consuming field take, over the owned type `owned_type`).
    """

    def new_parts():
        return [
            builder.let(
                "store",
                lower_wrapper(
                    builder,
                    construct(
                        builder,
                        "record_constructor",
                        kind_entry(builder, "store"),
                        *[
                            entry(field_name, inner_field(builder, field_name))
                            for field_name in ["size"] + CONSTRUCTOR_TYPES
                        ],
                    ),
                ),
            ),
            *call_result_of(
                builder,
                "record_call_result",
                staged_in(
                    builder,
                    builder.module_builder.labeled(
                        "method",
                        builder.sequence(
                            # the allocation as the struct's pointer: the handle's representation
                            builder.let(
                                "__pointer",
                                convert(
                                    builder,
                                    lower_times(builder, builder.use("pointer_cast"), BODY_MODULE),
                                    allocate(builder, target, builder.lower(inner_field(builder, "size"))),
                                    builder.lower(builder.use("handle_layout_pointer")),
                                ),
                            ),
                            builder.call(
                                builder.lower(builder.use("store")),
                                builder.tuple(builder.use("__pointer"), graft(builder, argument(builder, "argument"))),
                            ),
                            builder.module_builder.return_to(
                                "method",
                                builder.module_builder.as_(
                                    builder.use("__pointer"), builder.lower(inner_field(builder, "record_handle"))
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ]

    # the handle's record fields and struct pointer, which every kind reads
    handle_prelude = [
        builder.let(
            "handle_" + name,
            aspect_call(builder, xx(builder), inner_field(builder, "record_handle"), "record_handle_interface", name),
        )
        for name in ["record_fields", "layout_pointer"]
    ]
    constructor_type(
        builder,
        statements,
        "record_constructor",
        [
            ("store", "record constructor store"),
            ("drop", "record constructor drop"),
            ("new", "record constructor new"),
            ("take_field", "record constructor take field"),
            ("rest", "record constructor take rest"),
        ],
        [],
        [
            *handle_prelude,
            *kind_dispatch(
                builder,
                [("store", store_parts(builder, "record")), ("drop", drop_parts(builder)), ("new", new_parts())],
                # the halves of the field take: both over `(handle, key)`
                [
                    *_take_key_parts(builder, ["handle_code_value", "key_code_value"]),
                    *kind_dispatch(builder, [("take_field", take_field_parts(builder))], rest_parts(builder)),
                ],
            ),
        ],
    )
    constructor_type(
        builder,
        statements,
        "record_constructor_take",
        [("take", "record constructor take")],
        [("owned_type", eval_type(builder))],
        take_parts(builder),
    )


def types_of_record_code_value(builder, label, code_value, bind):
    """Host statements binding `bind` to the map of field key to declared type of the constant record of types
    `code_value`, else erroring out (every field's type is taken before the errors of all of them leave)."""
    return [
        builder.let(
            bind + "_record_implementation",
            aspect_lookup(
                builder, xx(builder), code_value_value_type(builder, code_value), aspect_interface(builder, "record")
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use(bind + "_record_implementation"), "is_some")),
            return_method(
                builder, error_code_value(builder, loc(builder), label + ": fields must be a record of types")
            ),
        ),
        builder.let(
            bind, builder.call_method(builder.lower(builder.use("record_type_map_type")), "new", builder.record())
        ),
        *target_builder.parts_each(
            builder,
            fail_return(builder),
            bind,
            lambda part: builder.foreach(
                interface_call(
                    builder,
                    aspect_interface(builder, "record"),
                    "take_fields",
                    builder.field(builder.use(bind + "_record_implementation"), "value"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("value", code_value_value(builder, code_value)),
                    ),
                ),
                bind + "_entry",
                part.block(
                    *type_argument(
                        builder,
                        label,
                        unwrap_or(builder, builder.field(builder.use(bind + "_entry"), "value"), part.fail),
                        bind + "_type",
                        part.fail,
                    ),
                    builder.call_method(
                        builder.use(bind),
                        "put",
                        builder.tuple(builder.field(builder.use(bind + "_entry"), "key"), builder.use(bind + "_type")),
                    ),
                ),
            ),
        ),
    ]


def types_of_struct(builder, label, struct_type, bind, fail):
    """Host statements binding `bind` to the map of field key to declared type of the struct type `layout` (an
    `llvm.record`), else leaving by `fail` (a `Fail`)."""
    return [
        builder.let(
            bind + "_record_implementation",
            aspect_lookup(builder, xx(builder), struct_type, aspect_interface(builder, "record")),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use(bind + "_record_implementation"), "is_some")),
            fail(label + ": struct must be a record type (llvm.record)"),
        ),
        builder.let(
            bind, builder.call_method(builder.lower(builder.use("record_type_map_type")), "new", builder.record())
        ),
        builder.foreach(
            interface_call_no_argument(
                builder,
                aspect_interface(builder, "record"),
                "field_types",
                builder.field(builder.use(bind + "_record_implementation"), "value"),
            ),
            bind + "_entry",
            builder.call_method(
                builder.use(bind),
                "put",
                builder.tuple(
                    builder.field(builder.use(bind + "_entry"), "key"),
                    builder.field(builder.use(bind + "_entry"), "value"),
                ),
            ),
        ),
    ]


LAYOUT_FIELDS = [
    "layout_pointer",
    "size",
    "record_handle_type",
    "drop_constructor",
    "new_constructor",
    "store_constructor",
]
LAYOUT_CONSTRUCTORS = ["drop", "new", "store"]


def record_layout(builder, statements):
    """The host function `record_layout({xx, loc, label, type_map})`: lays out the fields `type_map` (a map of field key
    to declared type) into `{layout_pointer, size, record_handle_type, drop_constructor, new_constructor,
    store_constructor}` (the struct's pointer type, its byte size, the record handle type over the `record_field` list
    and the struct of the stored types, and the record's `drop`, `new` and `store` constructors over it), else errors
    (prefixed by `label`, the const function's name). Every field is checked before the errors of all of them leave."""
    result_fields = [
        ("layout_pointer", eval_type(builder)),
        ("size", builder.module_builder.types_int()),
        ("record_handle_type", eval_type(builder)),
        ("type_map", builder.use("record_type_map_type")),
        *[(kind + "_constructor", builder.module_builder.eval_value()) for kind in LAYOUT_CONSTRUCTORS],
    ]
    statements.append(
        builder.let("record_layout_result", builder.record(*[entry(name, type_) for name, type_ in result_fields]))
    )
    result_inner = builder.lower(builder.use("record_layout_result"))
    target_builder.function_definition(
        builder,
        statements,
        "record",
        "record_layout",
        builder.record(
            entry("xx", target_builder.xx_type(builder)),
            entry("loc", target_builder.loc_type(builder)),
            entry("label", builder.module_builder.types_string()),
            entry("type_map", builder.use("record_type_map_type")),
        ),
        builder.call(builder.module_builder.types_eresult(), builder.use("record_layout_result")),
    )
    fail = labeled_fail(builder, result_inner)
    target_builder.function_implementation(
        builder,
        statements,
        "record_layout",
        body(
            builder,
            *host_lets(builder),
            builder.let("type_map", argument(builder, "type_map")),
            *_layout_parts(builder, builder.use("type_map"), fail),
            *[
                builder.let(kind + "_constructor", constructor(builder, "record_constructor", kind, []))
                for kind in LAYOUT_CONSTRUCTORS
            ],
            builder.return_(
                builder.eresult_ok(
                    result_inner,
                    builder.record(*[entry(name, builder.use(name)) for name, _ in result_fields]),
                )
            ),
        ),
    )


def record_struct_layout(builder, statements):
    """The host function `record_struct_layout({xx, loc, label, struct})`: `record_layout` of the fields of the struct
    type (an `llvm.record`) the code value `struct` holds."""
    fail = labeled_fail(builder, builder.lower(builder.use("record_layout_result")))
    host_function(
        builder,
        statements,
        "record",
        "record_struct_layout",
        [entry("label", builder.module_builder.types_string()), entry("struct", code_value_type(builder))],
        builder.use("record_layout_result"),
        *type_argument(builder, "", argument(builder, "struct"), "struct", fail),
        *types_of_struct(builder, "", builder.use("struct"), "type_map", fail),
        builder.return_(
            host_call(
                builder,
                "record_layout",
                entry("label", argument(builder, "label")),
                entry("type_map", builder.use("type_map")),
            )
        ),
    )


def fields_parts(builder, function, label, argument_entry, fail):
    """Host statements binding the layout and its constructors (`record_layout`'s `LAYOUT_FIELDS`) the host function
    `function` (`record_layout`, `record_struct_layout`) makes of `argument_entry` (the type map, the struct), its
    errors leaving by `fail` (a `Fail`)."""
    return [
        builder.let(
            "__layout",
            unwrap_or(
                builder, host_call(builder, function, entry("label", builder.string(label)), argument_entry), fail
            ),
        ),
        # the struct's field types too, when the function took them from the struct
        *[
            builder.let(name, builder.field(builder.use("__layout"), name))
            for name in LAYOUT_FIELDS + (["type_map"] if function == "record_struct_layout" else [])
        ],
    ]


def _layout_parts(builder, type_map, fail):
    """The statements binding `layout`, `layout_pointer`, `size` and `record_handle_type` (`record_layout`)."""
    parts = []
    parts.append(builder.let("floor_cell", builder.record(entry("value", floor_none(builder)))))
    parts.append(builder.let("record_fields", builder.list_new(lowered_object_type(builder, "record_field"))))
    parts.append(
        builder.let(
            "stored", builder.call_method(builder.lower(builder.use("record_type_map_type")), "new", builder.record())
        )
    )
    parts += target_builder.parts_each(
        builder,
        fail,
        "field_parts",
        lambda part: builder.foreach(
            type_map,
            "type_entry",
            part.block(
                builder.let("field_name", builder.field(builder.use("type_entry"), "key")),
                builder.let("field_type", builder.field(builder.use("type_entry"), "value")),
                refuse_borrow_part(
                    builder,
                    "",
                    builder.concatenate(builder.string("field "), key_string(builder, builder.use("field_name"))),
                    builder.use("field_type"),
                    part.fail,
                ),
                builder.module_builder.set(
                    builder.field(builder.use("floor_cell"), "value"),
                    unwrap_or(
                        builder,
                        builder.call(
                            builder.lower(builder.field(builder.use("destructor"), "floor_join")),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("accumulated", builder.field(builder.use("floor_cell"), "value")),
                                entry("type", builder.use("field_type")),
                            ),
                        ),
                        part.fail,
                    ),
                ),
                # a level reference (`L<i>`) field is plain data: its level is the record's floor
                builder.let(
                    "field_drops",
                    and_bool(
                        builder,
                        has_aspect_type(builder, xx(builder), builder.use("field_type"), drop_aspect(builder)),
                        builder.not_(
                            has_aspect_type(
                                builder,
                                xx(builder),
                                builder.use("field_type"),
                                builder.lower(builder.field(builder.use("destructor"), "level_type_interface")),
                            )
                        ),
                    ),
                ),
                builder.call_method(
                    builder.use("stored"), "put", builder.tuple(builder.use("field_name"), builder.use("field_type"))
                ),
                builder.push(
                    builder.use("record_fields"),
                    construct(
                        builder,
                        "record_field",
                        entry("key", builder.use("field_name")),
                        entry("stored_type", builder.use("field_type")),
                        entry("drops", builder.use("field_drops")),
                    ),
                ),
            ),
        ),
    )
    # The layout is the struct of the field types: the target's composite, laid out as C does.
    parts.append(
        builder.let(
            "layout",
            builder.call(builder.lower(builder.field(builder.use("lib"), "host_record")), builder.use("stored")),
        )
    )
    parts.append(
        builder.let(
            "layout_pointer",
            builder.call(builder.lower(builder.field(builder.use("lib"), "host_pointer")), builder.use("layout")),
        )
    )
    parts += size_of(builder, "", builder.use("layout"), "size", fail)
    parts.append(
        builder.let(
            "record_handle_type",
            builder.module_builder.as_(
                construct(
                    builder,
                    "record_handle",
                    entry("record_fields", builder.use("record_fields")),
                    entry("size", builder.use("size")),
                    entry("floor", builder.field(builder.use("floor_cell"), "value")),
                    entry("layout", builder.use("layout")),
                    entry("layout_pointer", builder.use("layout_pointer")),
                ),
                eval_type(builder),
            ),
        )
    )
    return parts


def constructor(builder, object_name, kind, extra):
    """A constructor's lowering wrapper (host) of `obj` of the kind `kind` over the host's `record_handle_type`, `size`
    and target types, plus the `extra` fields (pairs)."""
    return lower_wrapper(
        builder,
        construct(
            builder,
            object_name,
            kind_entry(builder, kind),
            entry("size", builder.use("size")),
            entry("record_handle", builder.use("record_handle_type")),
            entry("pointer_void", builder.use("pointer_void")),
            *extra,
        ),
    )


def destroy_body(builder, drop_constructor, hooks):
    """Host expression: the staged destroy body of the record `record_handle_type`: the `hooks` (host type values:
    dependencies over `record_handle_type`) in order, the owned fields (the `drop` constructor `drop_constructor`, a
    host type value), then `free`; `self` is the record handle."""
    steps = [
        *[builder.call(lower_times(builder, hook, BODY_HOST), builder.use("self")) for hook in hooks],
        builder.call(lower_times(builder, drop_constructor, BODY_HOST), builder.use("self")),
        builder.call(
            lower_times(builder, builder.field(builder.use("heap"), "free"), BODY_MODULE),
            convert(
                builder,
                lower_times(builder, builder.use("pointer_cast"), BODY_MODULE),
                builder.module_builder.as_(
                    builder.use("self"), lower_times(builder, builder.use("layout_pointer"), BODY_HOST)
                ),
                lower_times(builder, builder.use("pointer_void"), BODY_HOST),
            ),
        ),
    ]
    return builder.stage(builder.sequence(*steps))


def module_lets(builder, statements, target):
    """The module-level imports and types the record machinery lowers (for closure_llvm.atz too)."""
    target.imports(builder, statements, heap=True)
    statements.append(builder.let("destructor", builder.import_local("destructor", destructor.FILE_SYS)))
    statements.append(builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE_SYS)))
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, statements)
    statements.append(builder.let("definer", builder.define()))
    statements.append(builder.option_type_let())
    statements.append(builder.let("void", builder.field(builder.use("lib"), "void")))
    statements.append(builder.let("i32", builder.field(builder.use("lib"), "i32")))
    statements.append(
        builder.let("pointer_void", builder.call(builder.field(builder.use("lib"), "pointer"), builder.use("void")))
    )
    statements.append(builder.let("pointer_cast", builder.field(builder.use("lib"), "pointer_cast")))
    statements.append(builder.let("pointer_to_integer", builder.field(builder.use("lib"), "pointer_to_integer")))
    statements.append(builder.let("integer_to_pointer", builder.field(builder.use("lib"), "integer_to_pointer")))
    # the null pointer: a declaration
    statements.append(
        builder.let(
            "null_pointer",
            builder.call(
                builder.field(builder.use("lib"), "reference_function"),
                builder.record(entry("ref", builder.string("null")), entry("type", builder.use("pointer_void"))),
            ),
        )
    )


def host_lets(builder):
    """Host statements binding the target types the constructors take."""
    return [builder.let("pointer_void", builder.lower(builder.use("pointer_void")))]


def _owned_result(builder, destroy, take):
    """Host statements ending the const function: its constant result, the owned type over the host's
    `record_handle_type` with its destroy body `destroy` (a host stage expression), its borrow types and `new`
    (`new_constructor`); with `take`, the consuming field take over the owned type too (`take_constructor`)."""
    out = [
        builder.let("__field_types", builder.list_new(eval_type(builder))),
        builder.foreach(
            builder.use("type_map"),
            "__field_entry",
            builder.push(builder.use("__field_types"), builder.field(builder.use("__field_entry"), "value")),
        ),
        builder.let(
            "__owned",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "host_owning_elements")),
                # the record moves (is shared) when every field does
                builder.record(
                    entry("under", builder.use("record_handle_type")),
                    entry("destroy", destroy),
                    entry("new", builder.use("new_constructor")),
                    entry("elements", builder.use("__field_types")),
                ),
            ),
        ),
    ]
    extra = []
    if take:
        out.append(
            builder.let(
                "take_constructor",
                constructor(
                    builder,
                    "record_constructor_take",
                    "take",
                    [entry("owned_type", builder.field(builder.use("__owned"), "type"))],
                ),
            )
        )
        extra.append(("take", builder.use("take_constructor")))
    out.append(
        target_builder.const_result(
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
    parts.append(builder.let("fields_code_value", field(builder, builder.use("fields"), "fields")))
    parts += types_of_record_code_value(builder, "record.type", builder.use("fields_code_value"), "type_map")
    parts += fields_parts(
        builder, "record_layout", "record.type", entry("type_map", builder.use("type_map")), fail_return(builder)
    )
    parts += _owned_result(builder, destroy_body(builder, builder.use("drop_constructor"), []), True)
    const_function(
        builder,
        statements,
        "type_definition",
        "record.type",
        body(builder, *parts),
        result=owner_result(("new", "wrapper"), ("take", "wrapper")),
        argument_spec=("record", [("fields", ("keyed", "type"))]),
    )


def _over(builder, statements):
    """`record.over(S)`, `S` a struct type (an `llvm.record` of the declared field types): the handle type `raw`
    (for a drop dependency declared over it, `record.owning`), `pointer` (its representation, the struct's pointer type:
    a handle over the record takes that for its own representation, the one the record's layout stores, and views it
    as `raw` for the fields), the `store` constructor (storing the fields from a
    host tuple into a record pointer), `destroy` (the staged body dropping the owned fields and freeing the record,
    `self` the handle), `drop` (a dependency over `raw` dropping the owned fields without the free: the destroy of
    a block another owner frees, shared_llvm.atz's) and `size` (the block's bytes), for a library building its own
    owned type over the record (closure_llvm.atz, shared_llvm.atz).
    """
    parts = []
    parts += host_lets(builder)
    parts += fields_parts(
        builder,
        "record_struct_layout",
        "record.over",
        entry("struct", argument(builder, "argument")),
        fail_return(builder),
    )
    parts.append(
        builder.let(
            "destroy",
            builder.module_builder.as_(
                destroy_body(builder, builder.use("drop_constructor"), []), builder.module_builder.types_expr()
            ),
        )
    )
    # the dependency's body: the staged drop (a stage over host values is a constant)
    parts.append(
        builder.let(
            "drop_body",
            builder.module_builder.as_(
                builder.stage(
                    builder.call(lower_times(builder, builder.use("drop_constructor"), BODY_HOST), builder.use("self"))
                ),
                builder.module_builder.types_expr(),
            ),
        )
    )
    parts.append(
        builder.let(
            "drop",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "host_function_dependency")),
                builder.record(
                    entry(
                        "name",
                        builder.concatenate(
                            builder.string("record_drop_"),
                            identifier_of(builder, type_description(builder, builder.use("record_handle_type"))),
                        ),
                    ),
                    entry(
                        "parameters", builder.list_new(builder.module_builder.types_string(), builder.string("self"))
                    ),
                    entry(
                        "type",
                        function_type_of(
                            builder,
                            builder.lower(builder.use("lib")),
                            [builder.use("record_handle_type")],
                            builder.lower(builder.use("void")),
                        ),
                    ),
                    entry("body", builder.use("drop_body")),
                ),
            ),
        )
    )
    parts.append(
        target_builder.const_result(
            builder,
            ("raw", builder.use("record_handle_type")),
            ("pointer", builder.use("layout_pointer")),
            ("store", builder.use("store_constructor")),
            ("destroy", builder.use("destroy")),
            ("drop", builder.use("drop")),
            ("size", builder.use("size")),
        )
    )
    const_function(
        builder,
        statements,
        "over_definition",
        "record.over",
        body(builder, *parts),
        result=(
            "record",
            [
                ("raw", "type"),
                ("pointer", "type"),
                ("store", "wrapper"),
                ("destroy", "expr"),
                ("drop", "wrapper"),
                ("size", "int"),
            ],
        ),
        argument_spec="type",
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
    parts.append(target_builder.gather_let(builder, "owning_errors"))
    wrapper_type = target_builder.bound_type(builder, "wrapper")

    def drop_value(fail):
        return [
            builder.let(
                "drop_code_value",
                unwrap_or(builder, builder.call_method(builder.use("fields"), "get", builder.string("drop")), fail),
            ),
            *const_argument(builder, label, builder.use("drop_code_value"), "wrapper", "drop", fail=fail),
            builder.if_only(
                builder.not_(
                    has_aspect_type(
                        builder,
                        xx(builder),
                        target_builder.wrapper_type(builder, builder.use("drop")),
                        aspect_interface(builder, "function"),
                    )
                ),
                fail(label + ": drop must be a dependency over the layout, lowered from an inner level"),
            ),
        ]

    parts.append(target_builder.part_option(builder, "owning_errors", "drop", wrapper_type, drop_value))
    # the struct's failures leave with the drop's errors gathered so far
    struct_failure = target_builder.fail_collect(
        builder,
        "owning_errors",
        return_method(
            builder, builder.eresult_errors(builder.module_builder.types_code_value(), builder.use("owning_errors"))
        ),
    )
    parts.append(
        builder.let(
            "struct_code_value",
            unwrap_or(
                builder, builder.call_method(builder.use("fields"), "get", builder.string("struct")), struct_failure
            ),
        )
    )
    parts += fields_parts(
        builder, "record_struct_layout", label, entry("struct", builder.use("struct_code_value")), struct_failure
    )
    parts.append(target_builder.fail_gathered(builder, "owning_errors", fail_return(builder)))
    parts.append(target_builder.part_value(builder, "drop"))
    parts += _owned_result(
        builder, destroy_body(builder, builder.use("drop_constructor"), [builder.use("drop")]), False
    )
    const_function(
        builder,
        statements,
        "owning_definition",
        label,
        body(builder, *parts),
        result=owner_result(("new", "wrapper")),
        argument_spec=("record", [("struct", "type"), ("drop", "wrapper")]),
    )


def module(builder):
    target = TargetLlvm()
    statements = []
    module_lets(builder, statements, target)
    record_field(builder, statements)
    # the map of field key to declared type, and a list of codes
    statements.append(
        builder.let(
            "record_type_map_type", builder.map_type(builder.module_builder.types_constkey(), eval_type(builder))
        )
    )
    statements.append(builder.let("record_codes_type", builder.list_type(code_type(builder))))
    record_field_find(builder, statements)
    record_place(builder, statements)
    record_handle(builder, statements, "record")
    record_take_functions(builder, statements)
    record_codes(builder, statements)
    record_drop_codes(builder, statements)
    call_result_function(builder, statements, "record", "record_call_result")
    record_constructors(builder, statements, target)
    record_layout(builder, statements)
    record_struct_layout(builder, statements)
    _type(builder, statements)
    _over(builder, statements)
    _owning(builder, statements)
    statements.append(builder.finish(builder.use("definer")))
    statements.append(
        builder.return_(
            builder.record(
                *[
                    entry(name, builder.field(builder.use(name + "_definition"), "func"))
                    for name in ["type", "over", "owning"]
                ],
                # the handle type's interface (size, fields, struct), for a library reading an `over` result
                entry("handle_interface", object_type(builder, "record_handle_interface")),
            )
        )
    )

    return statements
