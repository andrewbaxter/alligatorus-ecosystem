"""Helpers shared by the target ecosystem modules (llvm, wasi, js, glsl, webidl, ...)."""

import functools

from . import constants
from . import fails
from .constants import CONSTANT
from . import fails as fails_module
from collections import namedtuple
from dataclasses import dataclass

from .source_builder import entry


def eval_type(builder):
    return builder.module_builder.eval_type()


def string_type(builder):
    return builder.module_builder.types_string()


def int_type(builder):
    return builder.module_builder.types_int()


def bool_type(builder):
    return builder.module_builder.types_bool()


def code_value_type(builder):
    return builder.module_builder.types_code_value()


def code_type(builder):
    return builder.module_builder.types_code()


def const_eval_in(builder, xx_, loc_, staged):
    return builder.call(
        builder.module_builder.eval_const_eval(),
        builder.record(entry("xx", xx_), entry("loc", loc_), entry("staged", staged)),
    )


def host_code_value(builder, staged):
    return must_ok(builder, const_eval_in(builder, xx(builder), loc(builder), staged))


def graft(builder, code_value):
    return builder.module_builder.graft(code_value)


def key_string(builder, key):
    """The canonical text of the constkey `key`, for messages and descriptions."""
    return builder.call(builder.eval_builtin("constkey_canonical"), key)


def keys_joined(builder, keys, separator):
    """The canonical texts of the constkeys `keys` joined by `separator`, for messages and descriptions."""
    return builder.module_builder.labeled(
        "__keys_joined",
        builder.sequence(
            builder.let("__keys_joined_texts", builder.list_new(string_type(builder))),
            builder.foreach(
                keys,
                "__keys_joined_key",
                push(
                    builder, builder.use("__keys_joined_texts"), key_string(builder, builder.use("__keys_joined_key"))
                ),
            ),
            builder.module_builder.return_to(
                "__keys_joined", builder.join(builder.use("__keys_joined_texts"), separator)
            ),
        ),
    )


def sys_raw(builder, value, key):
    """`value.[raw_key]()`: the plain under of a reference to an owned thing (destructor_sys.atz's `raw` field, by
    its key `key`, an expression for destructor_sys's `raw_key` at the use's level): sys layers only."""
    return builder.call(builder.module_builder.field(value, key), builder.tuple())


def sys_forget(builder, value, key):
    """`value.[forget_key]()`: an owned binding's plain under value, the binding marked moved (destructor_sys.atz's
    `forget` field, by its key `key`, an expression for destructor_sys's `forget_key`): sys layers only."""
    return builder.call(builder.module_builder.field(value, key), builder.tuple())


def sys_unchecked(builder, lifetimes, borrow_type):
    """Host expression: the unchecked type over the borrow type `borrow_type` (lifetimes_sys.atz's `unchecked_borrow`,
    `lifetimes` an expression for the imported lifetimes_sys module): casting a plain value of the borrow's under type
    (one that does not drop) to it yields the borrow as a fresh root. Sys layers only: a pointer a foreign library hands
    out."""
    return builder.module_builder.as_(
        builder.call(
            builder.field(lifetimes, "unchecked_borrow_new"), builder.record(entry("borrow_type", borrow_type))
        ),
        builder.module_builder.eval_type(),
    )


def key_equals(builder, key, name):
    """Whether the constkey `key` is the string key `name` (constkey equality)."""
    return builder.equal(key, builder.module_builder.as_(builder.string(name), builder.module_builder.types_constkey()))


def key_name(builder, key, fail, message):
    """The string the constkey `key` is (a declaration's key names something outside: a host member, a variant
    tag); any other kind of key leaves by `fail(message)`."""
    return builder.match_of(
        builder.call(builder.eval_builtin("constkey_str"), key),
        "__key_name",
        None,
        entry("some", builder.use("__key_name")),
        entry("none", fail(message)),
    )


def member_index(builder, keys, key):
    """Host expression: the position of the constkey `key` among the keys `keys`, or -1."""
    return builder.module_builder.labeled(
        "__member_index",
        builder.sequence(
            count_let(builder, "__member_index_counter"),
            builder.foreach(
                keys,
                "__member_index_key",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("__member_index_key"), key),
                        builder.module_builder.return_to(
                            "__member_index", builder.field(builder.use("__member_index_counter"), "value")
                        ),
                    ),
                    builder.increment(builder.field(builder.use("__member_index_counter"), "value")),
                ),
            ),
            builder.module_builder.return_to("__member_index", builder.int_of(-1)),
        ),
    )


def member_type(builder, keys, elements, key):
    """Host expression: an option of the type of the member `key` (a constkey) of the parallel lists `keys` and
    `elements` (the members' types, in the same order)."""
    return builder.module_builder.labeled(
        "__member_type",
        builder.sequence(
            zip_lists(
                builder,
                keys,
                elements,
                "__member_type_key",
                "__member_type_element",
                eval_type(builder),
                builder.if_only(
                    builder.equal(builder.use("__member_type_key"), key),
                    builder.module_builder.return_to(
                        "__member_type", builder.option_some(eval_type(builder), builder.use("__member_type_element"))
                    ),
                ),
            ),
            builder.module_builder.return_to("__member_type", builder.option_none(eval_type(builder))),
        ),
    )


def member_types(builder, keys, elements):
    """Host expression: the types of the parallel lists `keys` and `elements` by key (a record aspect's
    `field_types`)."""
    return builder.module_builder.labeled(
        "__member_types",
        builder.sequence(
            builder.let(
                "__member_types_map", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))
            ),
            zip_lists(
                builder,
                keys,
                elements,
                "__member_types_key",
                "__member_types_element",
                eval_type(builder),
                builder.call_method(
                    builder.use("__member_types_map"),
                    "put",
                    builder.tuple(builder.use("__member_types_key"), builder.use("__member_types_element")),
                ),
            ),
            builder.module_builder.return_to("__member_types", builder.use("__member_types_map")),
        ),
    )


def member_find_type(builder, element_type):
    """The result type of `member_find` over members of `element_type`: the position `at` and the member `member`."""
    return builder.record(entry("at", int_type(builder)), entry("member", element_type))


def member_find(builder, members, element_type, key_of, key):
    """Host expression: an option of `{at, member}`, the position and the member of `members` (a list of `element_type`)
    whose key `key_of(member)` (a constkey) is `key`."""
    found_type = member_find_type(builder, element_type)
    return builder.module_builder.labeled(
        "__member_find",
        builder.sequence(
            count_let(builder, "__member_find_counter"),
            builder.foreach(
                members,
                "__member_find_member",
                builder.sequence(
                    builder.if_only(
                        builder.equal(key_of(builder.use("__member_find_member")), key),
                        builder.module_builder.return_to(
                            "__member_find",
                            builder.option_some(
                                found_type,
                                builder.record(
                                    entry("at", builder.field(builder.use("__member_find_counter"), "value")),
                                    entry("member", builder.use("__member_find_member")),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("__member_find_counter"), "value")),
                ),
            ),
            builder.module_builder.return_to("__member_find", builder.option_none(found_type)),
        ),
    )


def find_in(builder, list_, type_, bind, var, match):
    """Statements binding `bind.found` to the element of `list_` (of the type `type_()` builds, bound to `var`)
    satisfying `match(var)`, an option (the last such element when several do)."""
    return [
        builder.let(bind, builder.record(entry("found", builder.option_none(type_())))),
        builder.foreach(
            list_,
            var,
            builder.if_only(
                match(builder.use(var)),
                builder.module_builder.set(
                    builder.field(builder.use(bind), "found"), builder.option_some(type_(), builder.use(var))
                ),
            ),
        ),
    ]


def any_of(builder, list_, var, condition, label):
    """Whether an element of `list_` (bound to `var`) satisfies `condition` (a valued block labeled `label`)."""
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            builder.foreach(
                list_,
                var,
                builder.if_only(
                    condition,
                    builder.module_builder.return_to(
                        label, builder.module_builder.as_(builder.boolean(True), bool_type(builder))
                    ),
                ),
            ),
            builder.module_builder.return_to(
                label, builder.module_builder.as_(builder.boolean(False), bool_type(builder))
            ),
        ),
    )


def keys_equal(builder, left, right):
    """Host expression: whether the constkey lists `left` and `right` are equal (same keys in the same order)."""
    return builder.module_builder.labeled(
        "__keys_equal",
        builder.sequence(
            count_let(builder, "__keys_equal_left_count"),
            count_loop(builder, "__keys_equal_left_count", left),
            count_let(builder, "__keys_equal_right_count"),
            count_loop(builder, "__keys_equal_right_count", right),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(builder.use("__keys_equal_left_count"), "value"),
                        builder.field(builder.use("__keys_equal_right_count"), "value"),
                    )
                ),
                builder.module_builder.return_to("__keys_equal", bool_false(builder)),
            ),
            zip_lists(
                builder,
                left,
                right,
                "__keys_equal_left",
                "__keys_equal_right",
                builder.module_builder.types_constkey(),
                builder.if_only(
                    builder.not_(builder.equal(builder.use("__keys_equal_left"), builder.use("__keys_equal_right"))),
                    builder.module_builder.return_to("__keys_equal", bool_false(builder)),
                ),
            ),
            builder.module_builder.return_to("__keys_equal", bool_true(builder)),
        ),
    )


def type_description(builder, type_):
    return interface_call_no_argument(builder, builder.module_builder.eval_type(), "desc", type_)


def round_up(builder, value, alignment):
    """`value` rounded up to a multiple of `alignment` (host ints)."""
    return builder.module_builder.operator_mul(
        builder.module_builder.operator_div(
            builder.module_builder.operator_add(
                value, builder.module_builder.operator_sub(alignment, builder.int_of(1))
            ),
            alignment,
        ),
        alignment,
    )


def aggregate_layout_implementations(builder, out, object_name, elements_expression):
    """Implements values.atz's `size_aspect` and `alignment_aspect` for the aggregate type object `object_name` over the
    component types `elements_expression`: each component at a multiple of its alignment, the whole padded to the
    largest (its alignment), as C lays out a struct. The method's argument is the context; a component without a size or
    alignment panics.
    """

    def walk(result):
        return builder.sequence(
            builder.let("__offset", builder.record(entry("value", builder.int_of(0)))),
            builder.let("__alignment", builder.record(entry("value", builder.int_of(1)))),
            builder.foreach(
                elements_expression,
                "__element_type",
                builder.sequence(
                    builder.let(
                        "__size_aspect",
                        aspect_lookup(
                            builder,
                            builder.use("arg"),
                            builder.use("__element_type"),
                            builder.lower(builder.field(builder.use("values"), "size_aspect")),
                        ),
                    ),
                    builder.let(
                        "__alignment_aspect",
                        aspect_lookup(
                            builder,
                            builder.use("arg"),
                            builder.use("__element_type"),
                            builder.lower(builder.field(builder.use("values"), "alignment_aspect")),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(
                            and_bool(
                                builder,
                                builder.field(builder.use("__size_aspect"), "is_some"),
                                builder.field(builder.use("__alignment_aspect"), "is_some"),
                            )
                        ),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("tuple component "),
                                type_description(builder, builder.use("__element_type")),
                                builder.string(" has no size or alignment"),
                            )
                        ),
                    ),
                    builder.let(
                        "__element_alignment",
                        interface_call(
                            builder,
                            builder.lower(builder.field(builder.use("values"), "alignment_aspect")),
                            "alignment",
                            builder.field(builder.use("__alignment_aspect"), "value"),
                            builder.use("arg"),
                        ),
                    ),
                    builder.let(
                        "__element_size",
                        interface_call(
                            builder,
                            builder.lower(builder.field(builder.use("values"), "size_aspect")),
                            "size",
                            builder.field(builder.use("__size_aspect"), "value"),
                            builder.use("arg"),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__offset"), "value"),
                        builder.module_builder.operator_add(
                            round_up(
                                builder,
                                builder.field(builder.use("__offset"), "value"),
                                builder.use("__element_alignment"),
                            ),
                            builder.use("__element_size"),
                        ),
                    ),
                    builder.if_only(
                        builder.module_builder.operator_gt(
                            builder.use("__element_alignment"), builder.field(builder.use("__alignment"), "value")
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("__alignment"), "value"), builder.use("__element_alignment")
                        ),
                    ),
                ),
            ),
            builder.return_(result),
        )

    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "size_aspect"),
            entry(
                "size",
                walk(
                    round_up(
                        builder,
                        builder.field(builder.use("__offset"), "value"),
                        builder.field(builder.use("__alignment"), "value"),
                    )
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "alignment_aspect"),
            entry("alignment", walk(builder.field(builder.use("__alignment"), "value"))),
        )
    )


def short_circuit_body(builder, which, bit_body):
    """The body of an integer type's `and`/`or` operator: on the 1-bit type (the targets' boolean: what
    comparisons yield and `if` reads) the operation short-circuits, staged as an `if` in the caller's context so the
    right operand's code runs only when the left one does not decide (`a and b` = `if a { b } else { false }`, `a
    or b` = `if a { true } else { b }`); a wider integer keeps its bit operation `bit_body`.
    """
    one_bit = builder.lower(outer(builder))
    if which == "and":
        staged = builder.if_else(
            graft(builder, argument(builder, "base")),
            graft(builder, argument(builder, "reference")),
            builder.module_builder.as_(builder.boolean(False), one_bit),
        )
    else:
        staged = builder.if_else(
            graft(builder, argument(builder, "base")),
            builder.module_builder.as_(builder.boolean(True), one_bit),
            graft(builder, argument(builder, "reference")),
        )
    return builder.if_else(
        builder.equal(inner_field(builder, "bits"), builder.int_of(1)),
        ok_code_value(
            builder,
            unwrap_code_value_method(builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(staged))),
        ),
        bit_body,
    )


def count_let(builder, counter):
    return builder.let(counter, builder.record(entry("value", builder.int_of(0))))


def count_loop(builder, counter, list_):
    return builder.foreach(list_, "_", builder.increment(builder.field(builder.use(counter), "value")))


def xx_type(builder):
    return builder.types_expr_context()


def loc_type(builder):
    return builder.types_loc()


def lower_use(builder, name):
    return builder.lower_use(name)


def object_type(builder, object_name):
    return builder.field(builder.use(object_name), "type")


def drop_aspect(builder):
    """values.atz's drop aspect (`drop_aspect`) in a body staged one level below a module that binds it
    (`bind_value_aspects`); the module itself reads `builder.use("drop_aspect")`."""
    return lower_use(builder, "drop_aspect")


def drop_aspect_id(builder):
    """The id of values.atz's drop aspect, for a type's aspect dispatch (as `drop_aspect`)."""
    return lower_use(builder, "drop_aspect_id")


def element_aspect(builder):
    """values.atz's element aspect (`element_aspect`), as `drop_aspect`."""
    return lower_use(builder, "element_aspect")


def element_aspect_id(builder):
    """The id of values.atz's element aspect, as `drop_aspect_id`."""
    return lower_use(builder, "element_aspect_id")


def bind_value_aspects(builder, out, values="values"):
    """Module statements binding values.atz's drop and element aspects and their ids (`drop_aspect`, `drop_aspect_id`,
    `element_aspect`, `element_aspect_id`) from the imported values module bound as `values`."""
    for name in ["drop_aspect", "drop_aspect_id", "element_aspect", "element_aspect_id"]:
        out.append(builder.let(name, builder.field(builder.use(values), name)))


def lower_times(builder, expr, depth):
    """`expr` lowered `depth` times (a module binding reached from code `depth` stages below it)."""
    for _ in range(depth):
        expr = builder.lower(expr)
    return expr


def function_type_of(builder, library, parameters, result_type):
    """`library.host_function({parameters, return_type})` in host code, for a target module `library` (an expression at
    the right depth) and host type expressions."""
    return builder.call(
        builder.field(library, "host_function"),
        builder.record(
            entry("parameters", builder.list_new(builder.module_builder.eval_type(), *parameters)),
            entry("return_type", result_type),
        ),
    )


def lowered_type_instance(builder, object_name, call_argument):
    """An instance of the lowered type object `object_name` (made by `k.<object_name>_new(call_argument)`) as a type."""
    return builder.module_builder.as_(
        builder.call(builder.field(builder.use("type_stage"), object_name + "_new"), call_argument), eval_type(builder)
    )


def lowered_object_type(builder, object_name):
    return builder.lower(object_type(builder, object_name))


def construct(builder, object_name, *fields):
    return builder.call(builder.lower(builder.field(builder.use(object_name), "new")), builder.record(*fields))


def construct_with(builder, object_name, call_argument):
    return builder.call(builder.lower(builder.field(builder.use(object_name), "new")), call_argument)


def host_call(builder, function, call_argument):
    return builder.call(builder.lower_use(function), call_argument)


def host_call_record(builder, function, *fields):
    return host_call(builder, function, builder.record(*fields))


def lowered_interface_call_no_argument(builder, interface, method, receiver):
    """Calls the zero-argument method `method` of the lowered interface `interface` on `receiver`."""
    return builder.pipe(receiver, builder.field(lowered_object_type(builder, interface), method), builder.tuple())


def interface_call(builder, interface, method, receiver, call_argument):
    """Calls `method` of the interface type `interface` on `receiver` with `call_argument` (a tuple, record or single
    value)."""
    return builder.pipe(receiver, builder.field(interface, method), call_argument)


def interface_call_no_argument(builder, interface, method, receiver):
    return builder.pipe(receiver, builder.field(interface, method), builder.tuple())


def aspect_lookup(builder, xx_, type_, interface_type):
    return builder.call(builder.module_builder.eval_aspect_lookup(), builder.tuple(type_, interface_type, xx_))


def has_aspect(builder, xx_, type_, interface):
    return builder.field(aspect_lookup(builder, xx_, type_, lowered_object_type(builder, interface)), "is_some")


def aspect_of(builder, xx_, type_, interface):
    return builder.field(aspect_lookup(builder, xx_, type_, lowered_object_type(builder, interface)), "value")


def has_aspect_type(builder, xx_, type_, interface_type):
    return builder.field(aspect_lookup(builder, xx_, type_, interface_type), "is_some")


def aspect_call(builder, xx_, type_, interface, method):
    return lowered_interface_call_no_argument(builder, interface, method, aspect_of(builder, xx_, type_, interface))


def code_value_value(builder, code_value):
    return builder.field(builder.call(builder.field(code_value, "value"), builder.tuple()), "value")


def code_value_has_value(builder, code_value):
    return builder.field(builder.call(builder.field(code_value, "value"), builder.tuple()), "is_some")


def code_value_ended(builder, code_value):
    return builder.call(builder.field(code_value, "control_ended"), builder.tuple())


def code_value_code(builder, code_value):
    return builder.field(code_value, "code")


def code_value_value_type(builder, code_value):
    return builder.pipe(
        code_value_value(builder, code_value),
        builder.field(builder.module_builder.eval_value(), "type"),
        builder.tuple(),
    )


def cast_value(builder, xx_, loc_, type_, code_value):
    return builder.call(
        builder.eval_builtin("cast_value"),
        builder.record(entry("xx", xx_), entry("loc", loc_), entry("type", type_), entry("cv", code_value)),
    )


def code_none(builder, loc_):
    return builder.call(builder.eval_builtin("code_none"), loc_)


def code_value_of(builder, code, value):
    return builder.call(
        builder.module_builder.eval_code_value(), builder.record(entry("code", code), entry("value", value))
    )


def code_value_no_value(builder, code):
    return builder.call(builder.eval_builtin("code_value_no_value"), code)


def ok_code_value(builder, code_value):
    return builder.eresult_ok(builder.module_builder.types_code_value(), code_value)


def error_code_value(builder, loc_, message):
    """`message`: expr or plain string."""
    if isinstance(message, str):
        message = builder.string(message)
    return builder.eresult_error(builder.module_builder.types_code_value(), loc_, message)


def errors_type(builder):
    return builder.list_type(builder.module_builder.builtin("types", "expr_err"))


def as_eresult(builder, expr, result_type):
    """`expr` (a `result_type` value whose failures, `fail_error`/`must_ok`/failing host function calls, leave it) as an
    `eresult(result_type)` (resolved by `fails`)."""
    return builder.module_builder._node(fails.BOUNDARY, {"expr": expr, "result_type": result_type})


def fail_errors(builder, errors):
    """Leaves the enclosing failing host function or `as_eresult` with the compile errors `errors`."""
    return builder.module_builder._node(fails.FAIL, errors)


def must_ok(builder, result):
    """The `ok` of the eresult `result`; its errors leave the enclosing failing host function or `as_eresult`."""
    return builder.match_eresult(
        result, "__result", builder.use("__result"), fail_errors(builder, builder.use("__result"))
    )


def fail_if_any(builder, collector):
    """Leaves the enclosing failing host function or `as_eresult` with the errors of the errs.atz collector `collector`,
    if any."""
    return builder.if_only(
        builder.not_(builder.equal(builder.field(collector, "len"), builder.int_of(0))), fail_errors(builder, collector)
    )


def errors_function(builder, name):
    """errs.atz's `name` (the module binds `errs`) from a host function body, one stage below the module."""
    return builder.lower(builder.field(builder.use("errs"), name))


def deferred(builder, *items, collector="__error_collector"):
    """Statements binding each `(name, expr, type)` of `items` (independent failing computations, in a failing host
    function or `as_eresult`) to its value: every one runs first, its errors gathered by an errs.atz collector
    `collector`, and when any failed the enclosing function or boundary leaves with all their errors."""
    out = [builder.let(collector, builder.call(errors_function(builder, "collector"), builder.tuple()))]
    for name, expr, type_ in items:
        out.append(builder.let(name + "__result", as_eresult(builder, expr, type_)))
        out.append(
            builder.call(
                errors_function(builder, "add"), builder.tuple(builder.use(collector), builder.use(name + "__result"))
            )
        )
    out.append(fail_if_any(builder, builder.use(collector)))
    for name, _, _ in items:
        out.append(builder.let(name, must_ok(builder, builder.use(name + "__result"))))
    return out


def deferred_method(builder, return_inner, *items, collector="__error_collector"):
    """`deferred` for a method body returning an eresult of `return_inner` (no exception to throw): each `(name,
    result)` of `items` (independent eresult(code_value) results) is computed first and its errors gathered; when any
    failed the method returns all their errors, else each `name` is bound to its value."""
    out = [builder.let(collector, builder.call(errors_function(builder, "collector"), builder.tuple()))]
    for name, result in items:
        out.append(builder.let(name + "__result", result))
        out.append(
            builder.call(
                errors_function(builder, "add"), builder.tuple(builder.use(collector), builder.use(name + "__result"))
            )
        )
    out.append(
        builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use(collector), "len"), builder.int_of(0))),
            return_method(builder, builder.eresult_errors(return_inner, builder.use(collector))),
        )
    )
    for name, _ in items:
        out.append(builder.let(name, unwrap_method(builder, builder.use(name + "__result"), return_inner)))
    return out


def cast_parts_deferred(builder, operand, push_value):
    """Statements of a register target's `host_cast_parts` (in a host function declaring `list(expr_err)`, binding
    `out`, `own` and `held`): each part of `parts` converted to its slot's type (a held part cast as a value, a slot
    part made an operand by `operand(type, code_value)`), all of them before any is read, so every part's errors are
    thrown together; then their code appended in order and each slot part's value taken by the composite
    (`taken_whole`) and given to `push_value(code_value)`."""
    key = builder.field(builder.use("own_entry"), "key")
    return [
        builder.let("__error_collector", builder.call(errors_function(builder, "collector"), builder.tuple())),
        builder.let(
            "__part_results", builder.map_new(builder.module_builder.types_constkey(), eresult_code_value_type(builder))
        ),
        builder.foreach(
            builder.use("own"),
            "own_entry",
            builder.sequence(
                builder.let(
                    "__result",
                    as_eresult(
                        builder,
                        builder.module_builder.labeled(
                            "__part_cast",
                            builder.sequence(
                                builder.let(
                                    "part",
                                    must_ok(builder, builder.call_method(argument(builder, "parts"), "get", key)),
                                ),
                                builder.module_builder.return_to(
                                    "__part_cast",
                                    builder.if_else(
                                        builder.call_method(builder.use("held"), "has", key),
                                        must_ok(
                                            builder,
                                            cast_value(
                                                builder,
                                                argument(builder, "xx"),
                                                argument(builder, "loc"),
                                                builder.field(builder.use("own_entry"), "value"),
                                                builder.use("part"),
                                            ),
                                        ),
                                        operand(builder.field(builder.use("own_entry"), "value"), builder.use("part")),
                                    ),
                                ),
                            ),
                        ),
                        code_value_type(builder),
                    ),
                ),
                builder.call(
                    errors_function(builder, "add"),
                    builder.tuple(builder.use("__error_collector"), builder.use("__result")),
                ),
                builder.call_method(builder.use("__part_results"), "put", builder.tuple(key, builder.use("__result"))),
            ),
        ),
        fail_if_any(builder, builder.use("__error_collector")),
        builder.foreach(
            builder.use("own"),
            "own_entry",
            builder.sequence(
                builder.let(
                    "own_part_value", must_ok(builder, builder.call_method(builder.use("__part_results"), "get", key))
                ),
                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("own_part_value"))),
                builder.if_only(
                    builder.not_(builder.call_method(builder.use("held"), "has", key)),
                    builder.sequence(
                        *taken_whole(
                            builder, builder.use("own_part_value"), lambda errors: fail_errors(builder, errors)
                        ),
                        push_value(builder.use("own_part_value")),
                    ),
                ),
            ),
        ),
    ]


def _error_out(builder, loc_, message, out):
    """The error `message` (expr or plain string) at `loc_` as a compile-error list, given to `out` (a function of the
    list's expression)."""
    if isinstance(message, str):
        message = builder.string(message)
    return builder.match_eresult(
        error_code_value(builder, loc_, message),
        "__error_list",
        builder.module_builder.panic(builder.string("unreachable")),
        out(builder.use("__error_list")),
    )


def fail_error(builder, loc_, message):
    """Leaves the enclosing failing host function or `as_eresult` with the compile error `message` (expr or plain
    string)."""
    return _error_out(builder, loc_, message, lambda errors: fail_errors(builder, errors))


def module_fail(builder, loc_, message):
    """Throws the compile error `message` (expr or plain string) from module-level code: the module's top level, and the
    definition functions it calls (`function_module_throws`), declare `list(expr_err)`; the module's evaluation reports
    what reaches it as its compile errors."""
    return _error_out(builder, loc_, message, builder.module_builder.throw_)


def module_must(builder, result):
    """The `ok` of the eresult `result` in module-level code (see `module_fail`); its errors are thrown."""
    return builder.match_eresult(
        result, "__result", builder.use("__result"), builder.module_builder.throw_(builder.use("__result"))
    )


def library_call_method(builder, library, function, *fields):
    """In a method body returning an eresult(code_value): the value of the failing host function `function` of the
    imported module bound as `library`, called with `{xx, loc, fields...}`; its errors return from the method."""
    return unwrap_code_value_method(
        builder,
        builder.call(
            builder.lower(builder.field(builder.use(library), function)),
            builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), *fields),
        ),
    )


def function_module_throws(builder, name):
    """The host function `name` is a definition function called by module-level code: it throws `list(expr_err)`
    (`module_fail`, `module_must`) to the module's top level."""
    builder.function_signatures[name][2] = builder.option_type_some(errors_type(builder))


def xx(builder):
    return builder.field(builder.use("arg"), "xx")


def fork_inner(builder, interface, inner):
    """Calls `fork` of the binding interface `interface` on `inner` (`fork` takes `()`)."""
    return interface_call_no_argument(builder, interface, "fork", inner)


def loc(builder):
    return builder.field(builder.use("arg"), "loc")


def argument(builder, *keys):
    return builder.field(builder.use("arg"), *keys)


def inner_field(builder, *keys):
    return builder.field(builder.use("inner"), *keys)


def outer(builder):
    return builder.use("outer")


def reinterpret(builder, value, object_name):
    return builder.call(
        builder.module_builder.must_reinterpret(), builder.tuple(value, lowered_object_type(builder, object_name))
    )


def push(builder, list_, element):
    return builder.push(list_, element)


def unsigned_string(builder, unsigned_bytes_list, what):
    """The string of json_dynamic.atz's unsigned bytes `unsigned_bytes_list` (a key's or a string's), each byte wrapped
    back; not UTF-8 panics (`what`: the module's name)."""
    return builder.sequence(
        builder.let("__string_bytes", builder.list_new(builder.module_builder.types_byte())),
        builder.foreach(
            unsigned_bytes_list,
            "__unsigned_byte",
            builder.push(
                builder.use("__string_bytes"),
                builder.call_method(builder.use("__unsigned_byte"), "wrap", builder.module_builder.types_byte()),
            ),
        ),
        builder.return_(
            builder.match_of(
                builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__string_bytes")),
                "__string",
                None,
                entry("some", builder.use("__string")),
                entry("none", builder.module_builder.panic(builder.string(what + ": a JSON text is not UTF-8"))),
            )
        ),
    )


def unsigned_bytes(builder, signed):
    """The host bytes `signed` (a `list(byte)`, as `str_utf8` and a file's `read` give them) as a `list(ubyte)`,
    each byte wrapped."""
    unsigned_byte_type = builder.module_builder.builtin("types", "ubyte")
    return builder.module_builder.labeled(
        "unsigned_bytes",
        builder.sequence(
            builder.let("__unsigned_bytes", builder.list_new(unsigned_byte_type)),
            builder.foreach(
                signed,
                "__signed_byte",
                push(
                    builder,
                    builder.use("__unsigned_bytes"),
                    builder.call_method(builder.use("__signed_byte"), "wrap", unsigned_byte_type),
                ),
            ),
            builder.module_builder.return_to("unsigned_bytes", builder.use("__unsigned_bytes")),
        ),
    )


def bool_false(builder):
    return builder.module_builder.as_(builder.boolean(False), bool_type(builder))


def bool_true(builder):
    return builder.module_builder.as_(builder.boolean(True), bool_type(builder))


def is_const(builder, xx_, type_):
    """Whether `type_` is a numeric constant's type: an integer (`eval.aspect_int`) or a float
    (`eval.aspect_float_const`; every number literal is one)."""
    return or_bool(
        builder,
        has_aspect_type(builder, xx_, type_, builder.module_builder.eval_aspect_int()),
        has_aspect_type(builder, xx_, type_, builder.module_builder.eval_aspect_float_const()),
    )


def const_int(builder, code_value, bind, fail_statement):
    """Host statements binding `bind` to the host integer of the constant code value `code_value`: an integer constant's
    value, or a float constant's truncation to int (a number literal is a float constant); another type leaves by
    `fail_statement`."""
    return [
        builder.let(
            bind + "_int_aspect",
            aspect_lookup(
                builder,
                xx(builder),
                code_value_value_type(builder, code_value),
                builder.module_builder.eval_aspect_int(),
            ),
        ),
        builder.let(
            bind + "_float_aspect",
            aspect_lookup(
                builder,
                xx(builder),
                code_value_value_type(builder, code_value),
                builder.module_builder.eval_aspect_float_const(),
            ),
        ),
        builder.if_only(
            builder.not_(
                or_bool(
                    builder,
                    builder.field(builder.use(bind + "_int_aspect"), "is_some"),
                    builder.field(builder.use(bind + "_float_aspect"), "is_some"),
                )
            ),
            fail_statement,
        ),
        builder.let(
            bind,
            builder.if_else(
                builder.field(builder.use(bind + "_int_aspect"), "is_some"),
                builder.call_method(
                    interface_call(
                        builder,
                        builder.module_builder.eval_aspect_int(),
                        "get",
                        builder.field(builder.use(bind + "_int_aspect"), "value"),
                        code_value_value(builder, code_value),
                    ),
                    "wrap",
                    int_type(builder),
                ),
                builder.call_method(
                    interface_call(
                        builder,
                        builder.module_builder.eval_aspect_float_const(),
                        "get",
                        builder.field(builder.use(bind + "_float_aspect"), "value"),
                        code_value_value(builder, code_value),
                    ),
                    "trunc",
                    int_type(builder),
                ),
            ),
        ),
    ]


def is_equal(builder, xx_, self_, other):
    return interface_call(
        builder,
        builder.module_builder.eval_type(),
        "is_equal",
        self_,
        builder.record(entry("xx", xx_), entry("other", other)),
    )


def option_types_same(builder, xx_, left, right):
    """Whether the type options `left` and `right` are both none or both the same type."""
    return builder.if_else(
        builder.field(left, "is_some"),
        and_bool(
            builder,
            builder.field(right, "is_some"),
            is_equal(builder, xx_, builder.field(left, "value"), builder.field(right, "value")),
        ),
        builder.not_(builder.field(right, "is_some")),
    )


def type_aspect(builder, xx_, self_, key):
    return interface_call(
        builder,
        builder.module_builder.eval_type(),
        "aspect",
        self_,
        builder.record(entry("xx", xx_), entry("key", key)),
    )


def wrapper_data(builder, wrapper):
    """The host data of the lowering wrapper `wrapper` (a `lower_wrap` value: a constant object over a
    `types.lower_empty`), as that type: what a host map or list typed `types.lower_empty` holds.
    """
    return builder.call(
        builder.module_builder.must_reinterpret(),
        builder.tuple(
            builder.field(
                builder.call(
                    builder.module_builder.must_reinterpret(), builder.tuple(wrapper, value_object_const_type(builder))
                ),
                "data",
            ),
            builder.module_builder.types_lower_empty(),
        ),
    )


def reinterpret_option(builder, value, type_, name):
    """Host expression: `value` reinterpreted as `type_`, an option (none when it is of another kind)."""
    return builder.match_eresult(
        builder.call(builder.module_builder.reinterpret(), builder.tuple(loc(builder), value, type_)),
        name,
        builder.option_some(type_, builder.use(name)),
        builder.option_none(type_),
    )


def _said(builder, label, shown, text):
    """The message `<label>: <shown><text>` (`label` and `shown` strings or string expressions): a string when both
    are strings, else the string expression."""
    if isinstance(label, str) and isinstance(shown, str):
        return label + ": " + shown + text
    parts = [part if not isinstance(part, str) else builder.string(part) for part in (label, ": ", shown, text)]
    return builder.concatenate(*parts)


def _said_expression(builder, message):
    """The string expression of the message `message` (`_said`)."""
    return builder.string(message) if isinstance(message, str) else message


# Field specs a module function `const_argument_<spec>` parses (their host values are builtin types); a record's
# field of one is that function's call. Composite specs (records, maps, tuples) and host-typed ones stay inline.
CONST_ARGUMENT_SCALARS = ("type", "string", "int", "bool", "expr", "value", "code", "key", "wrapper")
# The scalar specs whose host values an eresult holds boxed: their boxed types.
_CONST_ARGUMENT_BOXED = {"int": "int_box", "bool": "bool_box"}


def _const_field(builder, label, fields, field_name, spec, bind, fail):
    """`const_argument` of the field `field_name` of a record argument (its taken fields `fields`), bound to `bind`:
    of a scalar spec (`CONST_ARGUMENT_SCALARS`) the call of its module function `const_argument_<spec>` (one parse for
    every const function's field of that spec), else inline."""
    if fail.checks and not isinstance(spec, str):
        # a compound part of a check: the module function checking its spec (one for every check with a part of it);
        # `bind` is the part's code value
        return [
            builder.let(bind, unwrap_or(builder, builder.call_method(fields, "get", builder.string(field_name)), fail)),
            builder.if_only(
                builder.not_(
                    module_function_call(
                        builder,
                        _const_check(builder, spec),
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("argument", builder.use(bind)),
                    )
                ),
                fail(_said(builder, label, field_name, " is not constant")),
            ),
        ]
    if not isinstance(spec, str) or spec not in CONST_ARGUMENT_SCALARS:
        return const_argument(
            builder,
            label,
            unwrap_or(builder, builder.call_method(fields, "get", builder.string(field_name)), fail),
            spec,
            bind,
            field_name,
            fail,
        )
    parsed = unwrap_or(
        builder,
        module_function_call(
            builder,
            _const_argument_scalar(builder, spec),
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("fields", fields),
            entry("field", builder.string(field_name)),
            entry("label", _said_expression(builder, label)),
            entry("named", builder.string(bind)),
        ),
        fail,
    )
    # an int or a bool arrives boxed (`_const_argument_scalar`)
    if spec in _CONST_ARGUMENT_BOXED:
        parsed = builder.module_builder.as_(parsed, spec_type(builder, spec))
    return [builder.let(bind, parsed)]


def _const_argument_scalar(builder, spec):
    """The module function: the host value (`bound_type`; an int or a bool boxed) of the scalar spec `spec` the field
    `field` of the taken record fields `fields` holds (its type named `named` in messages), an argument of the const
    function `label`; else the error."""

    def result_type():
        # an eresult holds an int or a bool boxed
        if spec in _CONST_ARGUMENT_BOXED:
            return builder.module_builder.builtin("types", _CONST_ARGUMENT_BOXED[spec])
        return bound_type(builder, spec)

    def parse():
        fail = fail_eresult(builder, result_type(), loc(builder))
        return body(
            builder,
            *const_argument(
                builder,
                argument(builder, "label"),
                unwrap_or(
                    builder, builder.call_method(argument(builder, "fields"), "get", argument(builder, "field")), fail
                ),
                spec,
                "__argument",
                argument(builder, "field"),
                fail,
                named=argument(builder, "named"),
            ),
            builder.return_(builder.eresult_ok(result_type(), builder.use("__argument"))),
        )

    return module_function(
        builder,
        "const_argument_" + spec,
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("fields", functools.partial(_record_fields_type, builder)),
            ("field", functools.partial(string_type, builder)),
            ("label", functools.partial(string_type, builder)),
            ("named", functools.partial(string_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), result_type()),
        parse,
    )


def _const_record(builder, label, code_value, fields, bind, shown, fail):
    """`const_argument` of a record spec of `fields` when `fail` aggregates: the argument's taken record fields (the
    module function `const_argument_record_fields`), then every field taken (an option, none when it failed; a scalar
    spec's the call of its module function `const_argument_<spec>_part`) before the errors of all of them leave."""
    collector = bind + "_error_collector"
    out = [
        builder.let(
            bind + "_taken_fields",
            unwrap_or(
                builder,
                module_function_call(
                    builder,
                    _const_argument_record_fields(builder),
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("argument", code_value),
                    entry("said", _said_expression(builder, _said(builder, label, shown, ""))),
                ),
                fail,
            ),
        ),
        gather_let(builder, collector),
    ]
    for field_name, field_spec in fields:
        if isinstance(field_spec, str) and field_spec in CONST_ARGUMENT_SCALARS:
            out.append(
                builder.let(
                    bind + "_" + field_name + "_option",
                    module_function_call(
                        builder,
                        _const_argument_scalar_part(builder, field_spec),
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("fields", builder.use(bind + "_taken_fields")),
                        entry("field", builder.string(field_name)),
                        entry("label", _said_expression(builder, label)),
                        entry("named", builder.string(bind + "_" + field_name)),
                        entry("errors", builder.use(collector)),
                    ),
                )
            )
            continue
        out.append(
            part_option(
                builder,
                collector,
                bind + "_" + field_name,
                bound_type(builder, field_spec),
                lambda field_fail, field_name=field_name, field_spec=field_spec: _const_field(
                    builder,
                    label,
                    builder.use(bind + "_taken_fields"),
                    field_name,
                    field_spec,
                    bind + "_" + field_name,
                    field_fail,
                ),
            )
        )
    out.append(fail_gathered(builder, collector, fail))
    return out + [
        *[part_value(builder, bind + "_" + field_name) for field_name, _ in fields],
        builder.let(
            bind,
            builder.record(*[entry(field_name, builder.use(bind + "_" + field_name)) for field_name, _ in fields]),
        ),
    ]


def _const_argument_record_fields(builder):
    """The module function: the fields a record argument `argument` takes (`record_taken`), its message prefix `said`
    (`<label>: <shown>`); an argument of no value, or no record, is the error."""

    def taken():
        fail = fail_eresult(builder, _record_fields_type(builder), loc(builder))
        return body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "argument"))),
                fail(builder.concatenate(argument(builder, "said"), builder.string(" has no value"))),
            ),
            builder.let("taken_option", record_taken(builder, argument(builder, "argument"))),
            builder.if_only(
                builder.not_(builder.field(builder.use("taken_option"), "is_some")),
                fail(builder.concatenate(argument(builder, "said"), builder.string(" must be a record"))),
            ),
            builder.return_(
                builder.eresult_ok(_record_fields_type(builder), builder.field(builder.use("taken_option"), "value"))
            ),
        )

    return module_function(
        builder,
        "const_argument_record_fields",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("argument", functools.partial(code_value_type, builder)),
            ("said", functools.partial(string_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), _record_fields_type(builder)),
        taken,
    )


def _const_argument_scalar_part(builder, spec):
    """The module function: an option of the host value (`bound_type`) of the scalar spec `spec` the field `field` of
    the taken record fields `fields` holds (its type named `named` in messages), an argument of the const function
    `label`; none when it fails, its errors pushed to the expr_err list `errors` (one part of `_const_record`)."""

    def parse():
        fail = fail_collect(
            builder, "__part_errors", return_method(builder, builder.option_none(bound_type(builder, spec)))
        )
        return body(
            builder,
            builder.let("__part_errors", argument(builder, "errors")),
            *const_argument(
                builder,
                argument(builder, "label"),
                unwrap_or(
                    builder, builder.call_method(argument(builder, "fields"), "get", argument(builder, "field")), fail
                ),
                spec,
                "__argument",
                argument(builder, "field"),
                fail,
                named=argument(builder, "named"),
            ),
            builder.return_(builder.option_some(bound_type(builder, spec), builder.use("__argument"))),
        )

    return module_function(
        builder,
        "const_argument_" + spec + "_part",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("fields", functools.partial(_record_fields_type, builder)),
            ("field", functools.partial(string_type, builder)),
            ("label", functools.partial(string_type, builder)),
            ("named", functools.partial(string_type, builder)),
            ("errors", lambda: builder.list_type(builder.module_builder.builtin("types", "expr_err"))),
        ],
        lambda: builder.call(builder.module_builder.types_option(), bound_type(builder, spec)),
        parse,
    )


def const_argument(builder, label, code_value, spec, bind, shown=None, fail=None, named=None):
    """Host statements in a const function binding `bind` to the host value of the constant code value `code_value` as
    `spec` describes it: `"type"` (a type value), `"string"`, `"int"`, `"bool"`, `"expr"` (a staged body), `"value"` (a
    constant host object of any type, as the `eval.value` it is), `"code"` (any code value, taken as it is: an
    argument the function grafts into a body), `"key"` (a constant key, as the constkey it is), `"wrapper"` (a lowering
    wrapper, `eval.lower_empty`: a declaration, a dependency or a constructor as host code holds it; `wrap_type` names
    its type), `("object", host type expression)` (a host object lifted as a constant), `("tuple", element spec, host
    element type expression)` (a constant tuple, bound as a host list), `("record", [(field, spec), ...])` or `("map",
    spec)` (a map from names to values of `spec`, bound as the host map: a record argument's fields by name, or a
    constant map's entries; the names are string keys), `("keyed", spec)` (the same keyed by the constkeys themselves:
    any kind of key), `("parsed", function, type)` (the value of `type` the host function `function` parses the code
    value into: `function({xx, loc, argument})` -> eresult(`type`), a part several const functions take parsed
    once). A constant is recognised by the aspect the spec asks for (a register's type, the dynamic form, has none of
    them); a missing value, or one of another shape, is the const function's error (`fail(message)`, a statement
    leaving with it; the error result by default).
    """
    shown = shown or bind
    fail = fail or fail_return(builder)
    if not isinstance(spec, str) and spec[0] == "record" and fail.aggregates:
        return _const_record(builder, label, code_value, spec[1], bind, shown, fail)
    # the argument's code value, bound once: every check below reads it
    out = [builder.let(bind + "_code_value", code_value)]
    code_value = builder.use(bind + "_code_value")
    out.append(
        builder.if_only(
            builder.not_(code_value_has_value(builder, code_value)), fail(_said(builder, label, shown, " has no value"))
        )
    )
    if spec == "type":
        return out + const_type_argument(builder, label, code_value, bind, fail, named)
    if spec == "expr":
        # a constant staged body: the constant form of `types.expr` (its `const_dynamic` aspect names that form)
        return out + [
            builder.let(
                bind + "_const_dynamic_aspect",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, code_value),
                    aspect_interface(builder, "const_dynamic"),
                ),
            ),
            builder.if_only(
                builder.not_(
                    and_bool(
                        builder,
                        builder.field(builder.use(bind + "_const_dynamic_aspect"), "is_some"),
                        is_equal(
                            builder,
                            xx(builder),
                            builder.module_builder.types_expr(),
                            interface_call(
                                builder,
                                aspect_interface(builder, "const_dynamic"),
                                "dynamic_form",
                                builder.field(builder.use(bind + "_const_dynamic_aspect"), "value"),
                                xx(builder),
                            ),
                        ),
                    )
                ),
                fail(
                    builder.concatenate(
                        _said_expression(builder, _said(builder, label, shown, " must be a staged body, not a ")),
                        type_description(builder, code_value_value_type(builder, code_value)),
                    )
                ),
            ),
            builder.let(bind, builder.call(builder.eval_builtin("expr_cell"), code_value_value(builder, code_value))),
        ]
    if spec == "value":
        return out + [
            builder.if_only(
                builder.match_eresult(
                    builder.call(
                        builder.module_builder.reinterpret(),
                        builder.tuple(
                            loc(builder), code_value_value(builder, code_value), value_object_const_type(builder)
                        ),
                    ),
                    "__object",
                    builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                    builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                ),
                fail(_said(builder, label, shown, " must be a constant object")),
            ),
            builder.let(bind, code_value_value(builder, code_value)),
        ]
    if spec == "code":
        return out + [builder.let(bind, code_value)]
    if spec == "key":
        return out + [
            builder.let(
                bind + "_key_option",
                builder.call(
                    builder.eval_builtin("constkey_extract"),
                    builder.record(entry("xx", xx(builder)), entry("value", code_value_value(builder, code_value))),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_key_option"), "is_some")),
                fail(
                    builder.concatenate(
                        _said_expression(builder, _said(builder, label, shown, " must be a constant key, not a ")),
                        type_description(builder, code_value_value_type(builder, code_value)),
                    )
                ),
            ),
            builder.let(bind, builder.field(builder.use(bind + "_key_option"), "value")),
        ]
    if spec == "wrapper":
        return out + [
            builder.if_only(
                builder.not_(is_wrapper(builder, xx(builder), code_value_value(builder, code_value))),
                fail(
                    _said(
                        builder, label, shown, " must be a declaration, dependency or constructor (a lowering wrapper)"
                    )
                ),
            ),
            builder.let(bind, code_value_value(builder, code_value)),
        ]
    if spec == "int":
        return out + const_int(
            builder, code_value, bind, fail(_said(builder, label, shown, " must be a constant integer"))
        )
    if spec == "bool":
        return out + [
            builder.let(
                bind + "_bool_aspect",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, code_value),
                    builder.module_builder.eval_aspect_bool_const(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_bool_aspect"), "is_some")),
                fail(_said(builder, label, shown, " must be a constant bool")),
            ),
            builder.let(
                bind,
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_bool_const(),
                    "get",
                    builder.field(builder.use(bind + "_bool_aspect"), "value"),
                    code_value_value(builder, code_value),
                ),
            ),
        ]
    if spec == "string":
        return out + [
            builder.let(
                bind + "_string_aspect",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, code_value),
                    builder.module_builder.eval_aspect_string_const(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_string_aspect"), "is_some")),
                fail(_said(builder, label, shown, " must be a constant string")),
            ),
            builder.let(
                bind,
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_string_const(),
                    "get",
                    builder.field(builder.use(bind + "_string_aspect"), "value"),
                    code_value_value(builder, code_value),
                ),
            ),
        ]
    if spec[0] == "object":
        # a constant host object (`voc`), its data of the host type: each reinterpretation that fails is the error
        host_type = spec[1]
        return out + [
            builder.let(
                bind + "_object_option",
                reinterpret_option(
                    builder, code_value_value(builder, code_value), value_object_const_type(builder), bind + "_object"
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_object_option"), "is_some")),
                fail(_said(builder, label, shown, " must be a constant object")),
            ),
            builder.let(
                bind + "_data_option",
                reinterpret_option(
                    builder,
                    builder.field(builder.field(builder.use(bind + "_object_option"), "value"), "data"),
                    host_type,
                    bind + "_data",
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_data_option"), "is_some")),
                fail(_said(builder, label, shown, " is a constant object of another kind")),
            ),
            builder.let(bind, builder.field(builder.use(bind + "_data_option"), "value")),
        ]
    if spec[0] == "tuple":
        _, element_spec, element_type = spec
        return out + [
            *tuple_elements_any(
                builder,
                _said(builder, label, shown, " must be a constant tuple"),
                code_value,
                bind + "_elements",
                fail,
            ),
            builder.let(bind, builder.list_new(element_type)),
            *parts_each(
                builder,
                fail,
                bind,
                lambda part: builder.foreach(
                    builder.use(bind + "_elements"),
                    bind + "_element",
                    part.block(
                        *const_argument(
                            builder,
                            label,
                            builder.use(bind + "_element"),
                            element_spec,
                            bind + "_value",
                            fail=part.fail,
                        ),
                        builder.push(builder.use(bind), builder.use(bind + "_value")),
                    ),
                ),
            ),
        ]
    if spec[0] == "parsed":
        # a part another host function parses: `spec[1]`({xx, loc, argument}) -> eresult(`spec[2]`)
        parsed = builder.call(
            spec[1], builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("argument", code_value))
        )
        return out + [builder.let(bind, unwrap_or(builder, parsed, fail))]
    if spec[0] == "record":
        fields = spec[1]
        out += [
            builder.let(bind + "_taken_option", record_taken(builder, code_value)),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_taken_option"), "is_some")),
                fail(_said(builder, label, shown, " must be a record")),
            ),
            builder.let(bind + "_taken_fields", builder.field(builder.use(bind + "_taken_option"), "value")),
        ]
        # a failure leaves at once (`fail` does not aggregate: `_const_record` gathers the fields' errors)
        for field_name, field_spec in fields:
            out += _const_field(
                builder,
                label,
                builder.use(bind + "_taken_fields"),
                field_name,
                field_spec,
                bind + "_" + field_name,
                fail,
            )
        return out + [
            builder.let(
                bind,
                builder.record(*[entry(field_name, builder.use(bind + "_" + field_name)) for field_name, _ in fields]),
            )
        ]
    if spec[0] in ("map", "keyed"):
        # a map from names to values of the spec: a record's fields by name, or a constant map (a constant object
        # holding the host map, as a lowered host map is); "keyed" keys a part by its key (any constkey), "map" by
        # its key's string (a name outside: a host member)
        value_spec = spec[1]
        keyed = spec[0] == "keyed"
        value_type = spec_type(builder, value_spec)
        return out + [
            builder.let(bind + "_taken_option", record_taken(builder, code_value)),
            builder.let(
                bind,
                builder.map_new(builder.module_builder.types_constkey() if keyed else string_type(builder), value_type),
            ),
            builder.if_else(
                builder.field(builder.use(bind + "_taken_option"), "is_some"),
                builder.sequence(
                    builder.let(bind + "_taken_fields", builder.field(builder.use(bind + "_taken_option"), "value")),
                    *parts_each(
                        builder,
                        fail,
                        bind,
                        lambda part: builder.foreach(
                            builder.use(bind + "_taken_fields"),
                            bind + "_entry",
                            part.block(
                                *const_argument(
                                    builder,
                                    label,
                                    unwrap_or(builder, builder.field(builder.use(bind + "_entry"), "value"), part.fail),
                                    value_spec,
                                    bind + "_value",
                                    shown,
                                    part.fail,
                                ),
                                builder.call_method(
                                    builder.use(bind),
                                    "put",
                                    builder.tuple(
                                        (
                                            builder.field(builder.use(bind + "_entry"), "key")
                                            if keyed
                                            else key_name(
                                                builder,
                                                builder.field(builder.use(bind + "_entry"), "key"),
                                                part.fail,
                                                label + ": the keys of " + shown + " must be strings",
                                            )
                                        ),
                                        bound_value(builder, value_spec, builder.use(bind + "_value")),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.sequence(
                    builder.let(
                        bind + "_object_option",
                        reinterpret_option(
                            builder,
                            code_value_value(builder, code_value),
                            value_object_const_type(builder),
                            bind + "_object",
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use(bind + "_object_option"), "is_some")),
                        fail(_said(builder, label, shown, " must be a record or a map")),
                    ),
                    builder.let(
                        bind + "_data_option",
                        reinterpret_option(
                            builder,
                            builder.field(builder.field(builder.use(bind + "_object_option"), "value"), "data"),
                            builder.map_type(
                                builder.module_builder.types_constkey() if keyed else string_type(builder), value_type
                            ),
                            bind + "_data",
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use(bind + "_data_option"), "is_some")),
                        fail(_said(builder, label, shown, " is a map of another kind")),
                    ),
                    builder.foreach(
                        builder.field(builder.use(bind + "_data_option"), "value"),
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
                ),
            ),
        ]
    raise ValueError("const_argument: unknown spec " + repr(spec))


OWNER_SPEC = [("type", "type"), ("ref", "type"), ("mut", "type")]


def owner_result(*extra):
    """The result spec (`const_function`) of a factory yielding an owned type's `{type, ref, mut}` and `extra` (name,
    spec pairs). A library's owned type is made by its constructors only: the adopting type (`own`) and the plain handle
    type stay inside the library (and the sys layers that mint owned values, `destructor.type`'s `own`)."""
    return ("record", OWNER_SPEC + list(extra))


def const_factory(builder, out, bind, name, host_function, spec, result=None, check=None, yields_type=False):
    """A const function `name` (bound as `bind`) over the host function `host_function` (an expression at the module
    level): its argument, a constant of the shape `spec` (`const_argument`), is the host function's, and the host
    function's result (a type, a declaration's lowering wrapper: data) is yielded as a constant, lowered into the
    caller's stage (so a wrapper is the function value inside a target body, and stays the wrapper in host code).
    `result` (the spec of that result) makes it serve dynamic arguments too (`const_function`); `check(argument)` makes
    the statements validating the host argument `argument` first, leaving with `fail_return` on a bad one.
    `yields_type`: the host function's result is a type, lifted by the module function `const_type_lifted`.
    """
    const_function(
        builder,
        out,
        bind,
        name,
        body(
            builder,
            *const_argument(builder, name, argument(builder, "argument"), spec, "__argument"),
            *(() if check is None else check(builder.use("__argument"))),
            builder.let("__result", builder.call(builder.lower(host_function), builder.use("__argument"))),
            builder.return_(
                module_function_call(
                    builder,
                    _const_type_lifted(builder),
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("type", builder.use("__result")),
                )
                if yields_type
                else _lifted(builder, builder.use("__result"))
            ),
        ),
        result=result,
        argument_spec=spec,
    )


def _lifted(builder, value):
    """The host value `value` as a constant at the caller's compile: its code value, or the errors."""
    return ok_code_value(
        builder,
        unwrap_code_value_method(
            builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(builder.lower(value)))
        ),
    )


def _const_type_lifted(builder):
    """The module function `const_type_lifted`: the type `type` (a type factory's result) as a constant at the
    caller's compile (`_lifted`)."""
    return module_function(
        builder,
        "const_type_lifted",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("type", functools.partial(eval_type, builder)),
        ],
        functools.partial(eresult_code_value_type, builder),
        lambda: body(builder, builder.return_(_lifted(builder, argument(builder, "type")))),
    )


def record_implementation_const_function(builder, out, target):
    """The const function `<target>.record_implementation({record, fields})` over the host function
    `c_record_implementation`: gives a declared record its fields; its result is `()`. Dynamic arguments (a declaration
    and field types host code made dynamically) are served too, as the other factories' are."""
    spec = ("record", [("record", "type"), ("fields", ("keyed", "type"))])
    const_function(
        builder,
        out,
        "record_implementation_definition",
        target + ".record_implementation",
        body(
            builder,
            *const_argument(
                builder, target + ".record_implementation", argument(builder, "argument"), spec, "__argument"
            ),
            builder.call(builder.lower(builder.use("c_record_implementation")), builder.use("__argument")),
            const_result(builder),
        ),
        result=("record", []),
        argument_spec=spec,
    )


def macro_call(builder, function_module, argument):
    """Host expression: the constant result (a code value) of the const function `function_module` (a module-level
    expression of the host's module) called on `argument` (a staged expression over lowered host constants), evaluated
    in the host's context (the const function's caller); errors leave the method."""
    return unwrap_code_value_method(builder, macro_result(builder, function_module, argument))


def macro_type(builder, label, function_module, argument, bind):
    """Host statements binding `bind` to the type the const function `function_module` (see `macro_call`) yields."""
    return [
        builder.let(bind + "_code_value", macro_call(builder, function_module, argument)),
        *const_type_argument(builder, label, builder.use(bind + "_code_value"), bind),
    ]


def macro_result(builder, function_module, argument):
    """Host expression: the eresult of the constant result of the const function `function_module` called on `argument`
    (see `macro_call`, which leaves the method on its errors)."""
    return const_eval_in(
        builder,
        xx(builder),
        loc(builder),
        builder.stage(builder.call(lower_times(builder, function_module, 2), argument)),
    )


def macro_types(builder, label, function_module, argument, bind, fields, values=()):
    """Host statements binding `bind_<field>` to each type field `fields` and each value field `values` of the record
    the const function `function_module` (see `macro_call`) yields."""
    return [
        builder.let(bind + "_code_value", macro_call(builder, function_module, argument)),
        *macro_fields(builder, label, bind, fields, values),
    ]


def macro_fields(builder, label, bind, fields, values=(), fail=None):
    """`macro_types` over the macro's result already bound to `bind + "_code_value"`, its errors leaving by `fail` (the
    error result by default): binds `bind_<field>` to each type field `fields` (every one taken before their errors
    leave) and each value field `values`."""
    fail = fail or fail_return(builder)
    collector = bind + "_error_collector"
    out = [
        *record_fields(builder, label, builder.use(bind + "_code_value"), bind + "_record_fields", fail),
        gather_let(builder, collector),
    ]
    for field_name in fields:
        out.append(
            part_option(
                builder,
                collector,
                bind + "_" + field_name,
                eval_type(builder),
                lambda field_fail, field_name=field_name: const_type_argument(
                    builder,
                    label,
                    unwrap_or(
                        builder,
                        builder.call_method(builder.use(bind + "_record_fields"), "get", builder.string(field_name)),
                        field_fail,
                    ),
                    bind + "_" + field_name,
                    field_fail,
                ),
            )
        )
    out.append(fail_gathered(builder, collector, fail))
    out += [part_value(builder, bind + "_" + field_name) for field_name in fields]
    for field_name in values:
        out.append(
            builder.let(
                bind + "_" + field_name,
                code_value_value(
                    builder,
                    unwrap_or(
                        builder,
                        builder.call_method(builder.use(bind + "_record_fields"), "get", builder.string(field_name)),
                        fail,
                    ),
                ),
            )
        )
    return out


def macros_deferred(builder, label, *calls):
    """Host statements of a const function's body running every macro of `calls` (`(function_module, argument, bind,
    fields, values)`, as `macro_types` takes them; `fields` None: the macro yields a type, bound to `bind` as
    `macro_type` does) before any of their errors leaves: all of them are the method's error result together. The module
    binds `errs`."""
    out = deferred_method(
        builder,
        code_value_type(builder),
        *[
            (bind + "_code_value", macro_result(builder, function_module, argument))
            for function_module, argument, bind, _, _ in calls
        ],
        collector="__macro_error_collector",
    )
    for _, _, bind, fields, value_fields in calls:
        if fields is None:
            out += const_type_argument(builder, label, builder.use(bind + "_code_value"), bind)
        else:
            out += macro_fields(builder, label, bind, fields, value_fields)
    return out


def record_fields(builder, label, code_value, bind, fail=None):
    """Binds `bind` to the fields (a map of name to code-value) of the record `code_value`, else leaves by
    `fail(message)` (the error result by default)."""
    fail = fail or fail_return(builder)
    return [
        builder.let(bind + "_taken_option", record_taken(builder, code_value)),
        builder.if_only(
            builder.not_(builder.field(builder.use(bind + "_taken_option"), "is_some")),
            fail(label + ": " + bind + " must be a record"),
        ),
        builder.let(bind, builder.field(builder.use(bind + "_taken_option"), "value")),
    ]


def record_taken(builder, code_value):
    """The fields (by key, each an eresult(code_value)) the record aspect of the code value `code_value`'s type takes of
    its value, none when its type is no record (the module function `record_taken_fields`)."""
    return module_function_call(
        builder,
        _record_taken_fields(builder),
        entry("xx", xx(builder)),
        entry("loc", loc(builder)),
        entry("argument", code_value),
    )


def _record_fields_type(builder):
    return builder.map_type(
        builder.module_builder.types_constkey(),
        builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
    )


def _record_taken_fields(builder):
    def taken():
        record_aspect = aspect_interface(builder, "record")
        code_value = argument(builder, "argument")
        return body(
            builder,
            builder.let(
                "record_aspect",
                aspect_lookup(builder, xx(builder), code_value_value_type(builder, code_value), record_aspect),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("record_aspect"), "is_some")),
                builder.return_(builder.option_none(_record_fields_type(builder))),
            ),
            builder.return_(
                builder.option_some(
                    _record_fields_type(builder),
                    interface_call(
                        builder,
                        record_aspect,
                        "take_fields",
                        builder.field(builder.use("record_aspect"), "value"),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("value", code_value_value(builder, code_value)),
                        ),
                    ),
                )
            ),
        )

    return module_function(
        builder,
        "record_taken_fields",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("argument", functools.partial(code_value_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_option(), _record_fields_type(builder)),
        taken,
    )


def field(builder, fields, name):
    """The field `name` (a Python string, or a string expression) of the record fields `fields`."""
    return unwrap_code_value_method(
        builder, builder.call_method(fields, "get", builder.string(name) if isinstance(name, str) else name)
    )


def const_result(builder, *fields):
    """The const function's return of the record of the host values `fields` (name, host expression pairs; a list of
    pairs is a nested record) as a constant: each value lowered into a constant stage.
    """

    def record_of(pairs):
        return builder.record(
            *[
                entry(name, record_of(value) if isinstance(value, list) else builder.lower(value))
                for name, value in pairs
            ]
        )

    return builder.return_(
        ok_code_value(
            builder,
            unwrap_code_value_method(
                builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(record_of(fields)))
            ),
        )
    )


def bound_walk(builder, spec, wrapper, other, field, at):
    """`wrapper(at)` for a wrapper spec, `other(spec, at)` for another one but a record, whose fields are walked
    with `field(name, at)` as their `at`, into a record (`bound_type`, `bound_value`)."""
    if spec == "wrapper":
        return wrapper(at)
    if not isinstance(spec, str) and spec[0] == "record":
        return builder.record(
            *[
                entry(field_name, bound_walk(builder, field_spec, wrapper, other, field, field(field_name, at)))
                for field_name, field_spec in spec[1]
            ]
        )
    return other(spec, at)


def bound_value(builder, spec, value):
    """The value of `spec_type(spec)` for `value`, a local `const_argument` bound (`bound_type`): a wrapper as its data
    (`wrapper_data`), a record field by field; every other spec binds its value as that type already."""
    return bound_walk(
        builder,
        spec,
        lambda out: wrapper_data(builder, out),
        lambda _, out: out,
        lambda field_name, out: builder.field(out, field_name),
        value,
    )


def bound_type(builder, spec):
    """The host type of the local `const_argument` binds for `spec`: `spec_type`, but a wrapper is bound as the value it
    is (a map of wrappers holds their data, `wrapper_data`)."""
    return bound_walk(
        builder,
        spec,
        lambda _: builder.module_builder.eval_value(),
        lambda inner_spec, _: spec_type(builder, inner_spec),
        lambda _, out: out,
        None,
    )


def spec_type(builder, spec):
    """The host type of a value `const_argument` binds for `spec`."""
    if spec == "type":
        return eval_type(builder)
    if spec == "string":
        return string_type(builder)
    if spec == "int":
        return int_type(builder)
    if spec == "bool":
        return bool_type(builder)
    if spec == "expr":
        return builder.module_builder.types_expr()
    if spec == "value":
        return builder.module_builder.eval_value()
    if spec == "wrapper":
        return builder.module_builder.types_lower_empty()
    if spec == "code":
        return code_value_type(builder)
    if spec == "key":
        return builder.module_builder.types_constkey()
    if spec[0] == "object":
        return spec[1]
    if spec[0] == "tuple":
        return builder.list_type(spec[2])
    if spec[0] == "parsed":
        return spec[2]
    if spec[0] == "record":
        return builder.record(
            *[entry(field_name, spec_type(builder, field_spec)) for field_name, field_spec in spec[1]]
        )
    if spec[0] == "map":
        return builder.map_type(string_type(builder), spec_type(builder, spec[1]))
    if spec[0] == "keyed":
        return builder.map_type(builder.module_builder.types_constkey(), spec_type(builder, spec[1]))
    raise ValueError("spec_type: unknown spec " + repr(spec))


def dynamic_xx(builder):
    """Host expression: an expression context for host code running dynamically (module-level code and the
    definition functions it calls, which are given none): the current evaluation context, an empty scope, the
    dynamic target. What such code asks of types (aspect lookups) needs one."""
    return module_function_call(
        builder,
        module_function(
            builder,
            "context_dynamic",
            [],
            functools.partial(xx_type, builder),
            functools.partial(_context_dynamic_body, builder),
        ),
    )


def _context_dynamic_body(builder):
    evaluation_context = builder.call(builder.eval_builtin("eval_context"), builder.tuple())
    return body(
        builder,
        builder.return_(
            builder.call(
                builder.eval_builtin("expr_context"),
                builder.record(
                    entry(
                        "scope",
                        builder.call(
                            builder.eval_builtin("scope"),
                            builder.record(
                                entry("vx", evaluation_context),
                                entry(
                                    "entries",
                                    builder.map_new(
                                        builder.module_builder.types_constkey(), builder.module_builder.eval_binding()
                                    ),
                                ),
                            ),
                        ),
                    ),
                    entry("target", builder.call(builder.eval_builtin("target_dynamic"), builder.tuple())),
                    entry("vx", evaluation_context),
                    entry("exception_type", builder.module_builder.option_none_type()),
                ),
            )
        ),
    )


def _spec_name(spec):
    """The name of the `const_argument` spec `spec` (its kind and parts, a host type by its builtin path)."""
    if isinstance(spec, str):
        return spec
    kind = spec[0]
    if kind == "record":
        return "record_" + "_".join(field + "_" + _spec_name(field_spec) for field, field_spec in spec[1]) + "_end"
    if kind in ("map", "keyed"):
        return kind + "_" + _spec_name(spec[1])
    if kind == "tuple":
        return "tuple_" + _spec_name(spec[1]) + "_" + _builtin_type_name(spec[2])
    if kind == "object":
        return "object_" + _builtin_type_name(spec[1])
    raise AssertionError("builders: no name for the const_argument spec " + repr(spec))


def _builtin_type_name(type_expression):
    """The name of a spec's host type `type_expression`: the path it reads (`builtins.eval.type` is `eval_type`,
    `lower(llvm_field.type)` is `llvm_field_type`), a module constant by its name."""
    ((kind, payload),) = type_expression["variant"].items()
    if kind == "lower":
        return _builtin_type_name(payload)
    if kind == CONSTANT:
        return payload
    if kind == "field":
        ((key_kind, key),) = payload["key"]["variant"].items()
        if key_kind != "literal" or "str" not in key:
            raise AssertionError("builders: a const_argument spec's host type reads a computed field")
        base = _builtin_type_name(payload["base"])
        return key["str"] if base == "builtins" else base + "_" + key["str"]
    if kind == "scope_use":
        ((use_kind, use),) = payload["variant"].items()
        return use["str"]
    raise AssertionError("builders: a const_argument spec's host type is no path: " + kind)


def _const_check(builder, argument_spec):
    """The module function: whether the code value `argument` holds a constant of `argument_spec` in every part (a
    const function with a dynamic twin runs at the caller's compile only then)."""
    name = "const_check_" + _spec_name(argument_spec)

    def check():
        not_const = Fail(
            lambda message: builder.module_builder.return_to(
                "__const_check", builder.module_builder.as_(builder.boolean(False), bool_type(builder))
            ),
            lambda errors: builder.module_builder.return_to(
                "__const_check", builder.module_builder.as_(builder.boolean(False), bool_type(builder))
            ),
            False,
        )
        not_const.checks = True
        return body(
            builder,
            builder.return_(
                builder.module_builder.labeled(
                    "__const_check",
                    builder.sequence(
                        *const_argument(
                            builder,
                            name,
                            argument(builder, "argument"),
                            argument_spec,
                            "__checked_argument",
                            fail=not_const,
                        ),
                        builder.module_builder.return_to(
                            "__const_check", builder.module_builder.as_(builder.boolean(True), bool_type(builder))
                        ),
                    ),
                )
            ),
        )

    return module_function(
        builder,
        name,
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("argument", functools.partial(code_value_type, builder)),
        ],
        functools.partial(bool_type, builder),
        check,
    )


def _spec_raised(builder, spec):
    """The `const_argument` spec `spec`, its host types written for a body one stage below the module (each a `lower`
    of a module expression, or a module constant), as the module itself reads them (a module function's signature)."""
    if isinstance(spec, str):
        return spec
    kind = spec[0]
    if kind == "record":
        return ("record", [(field, _spec_raised(builder, field_spec)) for field, field_spec in spec[1]])
    if kind in ("map", "keyed"):
        return (kind, _spec_raised(builder, spec[1]))
    if kind == "tuple":
        return ("tuple", _spec_raised(builder, spec[1]), _type_raised(spec[2]))
    if kind == "object":
        return ("object", _type_raised(spec[1]))
    raise AssertionError("builders: no raised form of the const_argument spec " + repr(spec))


def _type_raised(type_expression):
    ((kind, payload),) = type_expression["variant"].items()
    if kind == "lower":
        return payload
    if kind == CONSTANT:
        return type_expression
    raise AssertionError(
        "builders: a const_argument spec's host type is neither lowered nor a module constant: " + kind
    )


def const_function_argument_type(builder):
    """The module constant: the type of a const function's argument record `{xx, loc, argument}`."""
    return builder.module_builder.constant(
        "type_const_function_argument",
        lambda: builder.record(
            entry("xx", xx_type(builder)),
            entry("loc", loc_type(builder)),
            entry("argument", code_value_type(builder)),
        ),
    )


def _const_result(builder, result):
    """The module function: the host values (`bound_type`) of `result`'s shape (a `const_argument` spec) the code value
    `argument`, a const function's constant result, holds, for the dynamic path of every const function yielding that
    spec; a value of another shape is a misuse panic, captured compile errors its eresult's.
    """
    name = "const_result_" + _spec_name(result)

    def result_type(raised):
        # a record of values is the module constant of its type (its parts are builtin types), read at every stage
        if not isinstance(result, str) and result[0] == "record":
            return builder.module_builder.constant(
                "type_" + name, lambda: bound_type(builder, _spec_raised(builder, result))
            )
        return bound_type(builder, _spec_raised(builder, result) if raised else result)

    def value_type():
        return builder.call(builder.module_builder.types_eresult(), result_type(True))

    def parse():
        return body(
            builder,
            *const_argument(
                builder,
                name,
                argument(builder, "argument"),
                result,
                "__result_value",
                fail=Fail(
                    lambda message: builder.module_builder.panic(
                        builder.string(message) if isinstance(message, str) else message
                    ),
                    lambda errors: return_method(builder, builder.eresult_errors(result_type(False), errors)),
                    False,
                ),
            ),
            builder.return_(builder.eresult_ok(result_type(False), builder.use("__result_value"))),
        )

    return module_function(
        builder,
        name,
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("argument", functools.partial(code_value_type, builder)),
        ],
        value_type,
        parse,
    )


def const_function(builder, out, bind, name, body_expression, definer_name="definer", result=None, argument_spec=None):
    """A const function (`define.const_func`): `body_expression` runs when the caller compiles, with `arg` = {xx, loc,
    argument} and an eresult(code_value) result, so staged code inside it sees the caller's values.

    With `result` (a `const_argument` spec of the constant the function yields) and `argument_spec` (the spec of its
    argument), the function also serves dynamic arguments (host code handing it values made dynamically: declarations,
    types built by other factories, bodies lowering them): `body_expression` then lives in the host function
    `<name>_function{xx, loc, argument}`. The argument is walked by `argument_spec`: when every part carries the
    constant aspect the spec asks for, the host function runs at the caller's compile time (the constant result as
    before); otherwise the function yields a dynamic value instead: a stage that lifts the argument into a constant,
    runs the host function dynamically in the host, and reads the result back as host values of `result`'s shape, so the
    caller lowers them into bodies like a definition set's. That reading is the module function of `result`
    (`_const_result`, one per spec), so `result`'s host types are written for a body one stage below the module.
    """
    if result is not None:
        if argument_spec is None:
            raise ValueError("const_function: " + name + " has a result spec but no argument spec")
        twin = (bind[: -len("_definition")] if bind.endswith("_definition") else bind) + "_function"
        function_definition(
            builder,
            out,
            name,
            twin,
            const_function_argument_type(builder),
            builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        )
        function_implementation(builder, out, twin, body_expression)

        dynamic = builder.module_builder.labeled(
            "__dynamic_result",
            builder.sequence(
                # `arg` for `xx(builder)`/`loc(builder)` inside the stage: the host's dynamic context (a compile-time
                # context is evaluation-local, never lifted), under the dynamic target, and the call's location lowered
                # in.
                builder.let(
                    "arg", builder.record(entry("xx", dynamic_xx(builder)), entry("loc", builder.lower(loc(builder))))
                ),
                builder.let("__argument", graft(builder, argument(builder, "argument"))),
                builder.module_builder.return_to(
                    "__dynamic_result",
                    module_must(
                        builder,
                        module_function_call(
                            builder,
                            _const_result(builder, result),
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry(
                                "argument",
                                module_must(
                                    builder,
                                    builder.call(
                                        lower_times(builder, builder.use(twin), 2),
                                        builder.record(
                                            entry("xx", xx(builder)),
                                            entry("loc", loc(builder)),
                                            # The dynamic argument as a constant: lifted by a stage of its own.
                                            # Errors here are the host's own, raised dynamically (module-level
                                            # code): they are thrown to its top level.
                                            entry(
                                                "argument",
                                                module_must(
                                                    builder,
                                                    const_eval_in(
                                                        builder,
                                                        xx(builder),
                                                        loc(builder),
                                                        builder.stage(builder.lower(builder.use("__argument"))),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
        body_expression = body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "argument"))),
                return_method(builder, error_code_value(builder, loc(builder), name + ": argument has no value")),
            ),
            builder.let(
                "__is_const",
                module_function_call(
                    builder,
                    _const_check(builder, argument_spec),
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("argument", argument(builder, "argument")),
                ),
            ),
            builder.if_only(
                builder.not_(builder.use("__is_const")),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        unwrap_code_value_method(
                            builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(dynamic))
                        ),
                    ),
                ),
            ),
            builder.return_(
                builder.call(
                    builder.lower(builder.use(twin)),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("argument", argument(builder, "argument")),
                    ),
                )
            ),
        )
    out.append(builder.let(bind, builder.call_method(builder.use(definer_name), "const_func", builder.string(name))))
    out.append(
        builder.call_method(
            builder.use(bind),
            "impl",
            builder.record(
                entry("impl_body", builder.stage(body_expression)),
                entry("exception_type", builder.module_builder.option_none_type()),
                entry("description", builder.option_none(string_type(builder))),
            ),
        )
    )


def code_sequence(builder, *codes):
    """The target's sequence of the host code values `codes`: an eresult(code)."""
    return interface_call(
        builder,
        builder.module_builder.eval_target(),
        "seq",
        builder.field(xx(builder), "target"),
        builder.record(entry("loc", loc(builder)), entry("entries", builder.list_new(code_type(builder), *codes))),
    )


def run_flush(builder, runs, state):
    """Closes the open run `state` (a record `{key, run}` of a run-length encoding of lines' locations: `run` the
    signed count of lines so far, positive for lines at one location, negative for structural lines): its length
    onto `runs`."""
    return builder.if_only(
        builder.not_(builder.equal(builder.field(state, "run"), builder.int_of(0))),
        builder.sequence(
            push(builder, runs, builder.field(state, "run")),
            builder.module_builder.set(builder.field(state, "run"), builder.int_of(0)),
        ),
    )


def run_line(builder, lines, locations, runs, state, text, key, location_option):
    """The rendered line `text` onto `lines`, in the run keyed `key` (an instruction's location key, or -1 for a
    structural line) at the location `location_option` (an option, read when `key` is an instruction's): a new key
    closes the open run (`run_flush`) and, for a location run, stores the location once onto `locations`. The module
    function `run_line` appends to the lists and yields the run state `state` (a record, a value) becomes."""
    function = module_function(
        builder,
        "run_line",
        [
            ("lines", lambda: builder.list_type(string_type(builder))),
            ("locations", lambda: builder.list_type(loc_type(builder))),
            ("runs", lambda: builder.list_type(int_type(builder))),
            ("state", functools.partial(_run_state_type, builder)),
            ("text", functools.partial(string_type, builder)),
            ("key", functools.partial(int_type, builder)),
            ("location", lambda: builder.call(builder.module_builder.types_option(), loc_type(builder))),
        ],
        functools.partial(_run_state_type, builder),
        functools.partial(_run_line_body, builder),
    )
    return builder.module_builder.set(
        state,
        module_function_call(
            builder,
            function,
            entry("lines", lines),
            entry("locations", locations),
            entry("runs", runs),
            entry("state", state),
            entry("text", text),
            entry("key", key),
            entry("location", location_option),
        ),
    )


def _run_state_type(builder):
    """The open run of a run-length encoding of lines' locations (`run_line`): `{key, run}`."""
    return builder.record(entry("key", int_type(builder)), entry("run", int_type(builder)))


def _run_line_body(builder):
    lines = argument(builder, "lines")
    locations = argument(builder, "locations")
    runs = argument(builder, "runs")
    state = builder.use("state")
    text = argument(builder, "text")
    key = argument(builder, "key")
    location_option = argument(builder, "location")
    run = builder.field(state, "run")
    return body(
        builder,
        builder.let("state", argument(builder, "state")),
        push(builder, lines, text),
        builder.if_only(
            builder.not_(builder.equal(builder.field(state, "key"), key)),
            builder.sequence(
                run_flush(builder, runs, state),
                builder.module_builder.set(builder.field(state, "key"), key),
                builder.if_only(
                    builder.module_builder.operator_ge(key, builder.int_of(0)),
                    push(builder, locations, builder.field(location_option, "value")),
                ),
            ),
        ),
        builder.if_else(
            builder.module_builder.operator_ge(builder.field(state, "key"), builder.int_of(0)),
            builder.increment(run),
            builder.module_builder.set(run, builder.module_builder.operator_sub(run, builder.int_of(1))),
        ),
        builder.return_(state),
    )


def call_result(builder, result_expression):
    """Statements ending a function `call` body: return the code-value `result_expression`, with the callee's own code
    (`self`, which a field access may have given hoisted code) run first."""
    return [
        builder.let("__result", result_expression),
        builder.let(
            "__code",
            unwrap_method(
                builder,
                code_sequence(
                    builder,
                    code_value_code(builder, argument(builder, "function")),
                    code_value_code(builder, builder.use("__result")),
                ),
                builder.module_builder.types_code_value(),
            ),
        ),
        return_method(
            builder,
            ok_code_value(
                builder,
                builder.if_else(
                    code_value_has_value(builder, builder.use("__result")),
                    code_value_of(builder, builder.use("__code"), code_value_value(builder, builder.use("__result"))),
                    code_value_no_value(builder, builder.use("__code")),
                ),
            ),
        ),
    ]


def target_drop_body(builder):
    """Target `drop`: emit the value type's drop aspect when the value has one."""
    none = builder.eresult_ok(code_type(builder), code_none(builder, loc(builder)))
    return body(
        builder,
        builder.if_only(
            builder.not_(code_value_has_value(builder, argument(builder, "cv"))), return_method(builder, none)
        ),
        builder.let(
            "drop_implementation",
            aspect_lookup(
                builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")), drop_aspect(builder)
            ),
        ),
        builder.if_only(
            builder.field(builder.use("drop_implementation"), "is_some"),
            return_method(
                builder,
                interface_call(
                    builder,
                    drop_aspect(builder),
                    "drop",
                    builder.field(builder.use("drop_implementation"), "value"),
                    builder.record(
                        entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", argument(builder, "cv"))
                    ),
                ),
            ),
        ),
        builder.return_(none),
    )


def use_then(builder, result, on_ok, result_type):
    """The eresult of `result_type`: `on_ok(value)` over the value `value` of the binding use `result` (an
    eresult(code_value)), or `result`'s errors."""
    return builder.match_eresult(
        result,
        "__unwrapped",
        on_ok(builder.use("__unwrapped")),
        builder.eresult_errors(result_type, builder.use("__unwrapped")),
    )


def binding_drop_body(builder):
    """Binding `drop`: consume the binding's value and drop it through the target."""
    used = interface_call(
        builder,
        builder.module_builder.eval_binding(),
        "use",
        outer(builder),
        builder.record(
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("setter", builder.call(builder.module_builder.eval_binding_setter_consumed(), builder.tuple())),
            entry("code", code_none(builder, loc(builder))),
        ),
    )
    return use_then(
        builder,
        used,
        lambda value: builder.call(
            builder.module_builder.eval_drop_value(),
            builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", value)),
        ),
        builder.module_builder.types_code(),
    )


def type_can_cast_from(builder, xx_, loc_, self_, from_type):
    return interface_call(
        builder,
        builder.module_builder.eval_type(),
        "can_cast_from",
        self_,
        builder.record(entry("xx", xx_), entry("loc", loc_), entry("source_type", from_type)),
    )


def type_can_convert(builder, xx_, loc_, from_type, destination):
    """Whether a value of `from_type` converts to `destination` the way `cast_value` converts it: `from_type` casts to
    `destination`, or `destination` casts from `from_type`."""
    return or_bool(
        builder,
        interface_call(
            builder,
            builder.module_builder.eval_type(),
            "can_cast_to",
            from_type,
            builder.record(entry("xx", xx_), entry("loc", loc_), entry("dest_type", destination)),
        ),
        type_can_cast_from(builder, xx_, loc_, destination, from_type),
    )


def to_string(builder, value):
    return builder.to_string(value)


def number(builder, value):
    return builder.number(value)


# The largest integer a number literal holds exactly (the literal is a double).
LITERAL_MAX = 2**53


def integer_constant(builder, value, type_):
    """The int constant `value` as the target type `type_()` (a thunk making a fresh type expression). Beyond
    `LITERAL_MAX` in magnitude it is `high * 2^32 + low` (`0 <= low < 2^32`), which never overflows an i64 on the way.
    """
    if abs(value) <= LITERAL_MAX:
        return builder.module_builder.as_(builder.number(value), type_())
    low = value % 2**32
    high = (value - low) // 2**32
    scaled = builder.module_builder.operator_mul(
        builder.module_builder.as_(builder.number(high), type_()),
        builder.module_builder.as_(builder.number(2**32), type_()),
    )
    return builder.module_builder.operator_add(scaled, builder.module_builder.as_(builder.number(low), type_()))


def operator_id(builder, operator_name):
    return builder.eval_builtin("aspect_operator_" + operator_name + "_id")


def operator_interface(builder, operator_name):
    return builder.eval_builtin("operator_" + operator_name)


def aspect_id(builder, name):
    return builder.eval_builtin("aspect_" + name + "_id")


def aspect_interface(builder, name):
    return builder.eval_builtin("aspect_" + name)


def define_interface(builder, out, name, *methods, definer_name="definer", id_name=None):
    """An interface `name` (its aspect id bound as `id_name`, `<name>_id` by default) with `methods`: `(key, result)`
    for a method of no argument, `(key, argument, result)` with one."""
    out.append(builder.let(name, builder.call_method_no_argument(builder.use(definer_name), "interface")))
    out.append(builder.interface_implementation(builder.use(name), True))
    out.append(builder.let(id_name or name + "_id", builder.call_method_no_argument(builder.use(name), "aspect_id")))
    for method_spec in methods:
        key, argument_type, result_type = (
            method_spec if len(method_spec) == 3 else (method_spec[0], builder.tuple(), method_spec[1])
        )
        out.append(
            builder.call_method(
                builder.use(name),
                "func",
                builder.record(
                    entry("name", builder.string(key)),
                    entry("arg", argument_type),
                    entry("ret", builder.option_type_some(result_type)),
                    entry("exception_type", builder.module_builder.option_none_type()),
                ),
            )
        )


def define_object(builder, out, name, description, inner_type, definer_name="definer"):
    out.append(builder.let(name, builder.define_object(builder.use(definer_name), description)))
    out.append(builder.object_implementation(builder.use(name), inner_type))


def method(builder, out, object_name, name, argument_type, result_type, body_expression):
    out.append(
        builder.method_implementation(
            builder.use(object_name),
            name,
            argument_type,
            builder.option_type_some(result_type),
            builder.module_builder.option_none_type(),
            builder.stage(body_expression),
        )
    )


def return_method(builder, value):
    return builder.module_builder.return_to("method", value)


def body(builder, *expressions):
    sequence = builder.sequence(*expressions)
    if not returns_to(sequence, "method"):
        return sequence
    return builder.module_builder.labeled("method", sequence)


def _body_statements(builder, body_expression):
    """The statements of `body_expression` (a `body(...)`) for splicing into an enclosing body: a plain sequence is
    spliced as it is (a `return` exits the innermost sequence, so a nested one would keep the returns to itself and
    yield nothing to the enclosing body); a labeled one, or any other value expression, is returned.
    """
    ((kind, value),) = body_expression["variant"].items()
    if kind == "seq":
        return list(value)
    return [builder.return_(body_expression)]


def returns_to(expr, label):
    """True if `expr` contains a `return` to `label` not shadowed by an inner `labeled` of the same name."""
    ((kind, value),) = expr["variant"].items()
    if kind == "as":
        return returns_to(value["base"], label) or returns_to(value["target"], label)
    if kind == "bind":
        return returns_to(value["name"], label) or returns_to(value["value"], label)
    if kind == "call":
        return returns_to(value["func"], label) or returns_to(value["arg"], label)
    if kind == "pipe":
        return returns_to(value["self"], label) or returns_to(value["func"], label) or returns_to(value["arg"], label)
    if kind == "field":
        return returns_to(value["base"], label) or returns_to(value["key"], label)
    if kind == "foreach":
        return (
            returns_to(value["base"], label)
            or returns_to(value["element_key"], label)
            or returns_to(value["body"], label)
        )
    if kind in ("graft", "lower", "stage", "loop"):
        return returns_to(value, label)
    if kind == "if":
        for branch in value["conditions"]:
            if returns_to(branch["condition"], label) or returns_to(branch["body"], label):
                return True
        return _returns_to_option(value["fallback"], label)
    if kind == "labeled":
        return value["label"] != label and returns_to(value["inner"], label)
    if kind in ("literal", CONSTANT):
        return False
    if kind == "match":
        if returns_to(value["base"], label) or returns_to(value["element_key"], label):
            return True
        for branch in value["cases"]:
            if returns_to(branch["condition"], label) or returns_to(branch["body"], label):
                return True
        return _returns_to_option(value["fallback"], label)
    if kind == "operator_binary":
        return returns_to(value["base"], label) or returns_to(value["reference"], label)
    if kind == "operator_unary":
        return returns_to(value["base"], label)
    if kind == "record":
        for entry in value:
            if returns_to(entry["key"], label) or returns_to(entry["value"], label):
                return True
        return False
    if kind == "return":
        return value["label"].get("some") == label or _returns_to_option(value["value"], label)
    if kind == "scope_use":
        return returns_to(value, label)
    if kind in ("seq", "tuple"):
        return any(returns_to(item, label) for item in value)
    if kind == "set":
        return returns_to(value["base"], label) or returns_to(value["value"], label)
    if kind == "try":
        if returns_to(value["body"], label) or _returns_to_option(value["finally_block"], label):
            return True
        if "none" in value["catch_clause"]:
            return False
        catch_clause = value["catch_clause"]["some"]
        return (
            returns_to(catch_clause["binding_name"], label)
            or returns_to(catch_clause["exception_type"], label)
            or returns_to(catch_clause["body"], label)
        )
    # The `fails` markers: a failure returns to its function or boundary once resolved, its errors are an
    # expression; a boundary's expression and a failing function's body are their own.
    if kind == fails.FAIL:
        return returns_to(value, label)
    if kind == fails.BOUNDARY:
        return returns_to(value["expr"], label)
    if kind == fails.FAILING_FUNCTION:
        return False
    raise AssertionError(kind)


def _returns_to_option(option, label):
    return "some" in option and returns_to(option["some"], label)


def unwrap_method(builder, result, return_inner):
    return builder.match_eresult(
        result,
        "__result",
        builder.use("__result"),
        return_method(builder, builder.eresult_errors(return_inner, builder.use("__result"))),
    )


def unwrap_code_value_method(builder, result):
    return unwrap_method(builder, result, builder.module_builder.types_code_value())


def unwrap_or(builder, result, fail):
    """The `ok` of the eresult(code_value) `result`; its errors leave by `fail.errs(errors)` (`fail_return`: the error
    result)."""
    return builder.match_eresult(result, "__result", builder.use("__result"), fail.errors(builder.use("__result")))


def and_bool(builder, left, right):
    return builder.if_else(left, right, builder.boolean(False))


def or_bool(builder, left, right):
    return builder.if_else(builder.not_(left), right, builder.boolean(True))


def is_target_code(builder, code):
    return builder.equal(
        builder.match_of(code, "__code", None, entry("none", builder.int_of(0)), entry("target", builder.int_of(1))),
        builder.int_of(1),
    )


def variant_is(builder, value, *names):
    """Host expression: whether the union value `value` is one of the variants `names`."""
    return builder.match_of(
        value,
        "__payload",
        builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
        *[
            entry(name, builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()))
            for name in names
        ],
    )


def set_function(
    builder,
    out,
    qualified_name,
    name,
    argument_type,
    result_type,
    body_expression,
    exception_type=None,
    declare=True,
    fails=False,
):
    """A function of the definition set `definer` declared (as `name_definition`, named `qualified_name.name`) and
    implemented in one step, its value bound as `name`; `result_type` is None for one yielding nothing, `exception_type`
    its exception type (None: it does not throw). `declare` false: `name_definition` and `name` are bound already
    (declared ahead of their bodies). `fails`: it returns `eresult(result_type)`, its body written in the failing style
    (`function_fails`)."""
    if fails:
        builder.fail_types[name] = (result_type, None)
        body_expression = builder.module_builder._node(
            fails_module.FAILING_FUNCTION,
            {"body": body_expression, "result_type": builder.lower(result_type), "value_type": None},
        )
        result_type = builder.call(builder.module_builder.types_eresult(), result_type)
    result_option = builder.option_type_some(result_type) if result_type is not None else builder.option_type_none()
    exception_option = (
        builder.module_builder.option_some_type(exception_type)
        if exception_type is not None
        else builder.option_type_none()
    )
    if declare:
        out.append(
            builder.let(
                name + "_definition", builder.define_function(builder.use("definer"), qualified_name + "." + name)
            )
        )
    out.append(
        builder.function_implementation(
            builder.use(name + "_definition"),
            argument_type,
            result_option,
            exception_option,
            builder.stage(body_expression),
        )
    )
    if declare:
        out.append(builder.let(name, builder.field(builder.use(name + "_definition"), "func")))


def module_function(builder, name, fields, result_type, body_expression, argument_type=None):
    """The module's host function `name`, to call (`builder.call(f, record)`) at whatever stage the call is: defined
    once in the block's definition set (`definer`), where the module first calls it (constants.py), over a record
    argument `arg` of `fields` ((name, type function) pairs), returning `result_type()` (None: nothing) from the body
    `body_expression()` (a `body`). A helper called in many places is this function and its calls, not its expansion
    at each. `argument_type`: the name of the module constant the argument's record type is, shared by the functions
    over the same fields."""
    code = getattr(body_expression, "func", body_expression).__code__
    known = builder.module_functions.setdefault(name, code)
    if known is not code:
        raise AssertionError("builders: two module functions are named " + name)

    def make():
        module_builder = builder.module_builder
        option_type = module_builder.call(module_builder.types_option(), module_builder.eval_type())
        result = result_type()

        def record_type():
            return builder.record(*[entry(field_name, field_type()) for field_name, field_type in fields])

        return [
            builder.let(name + "_definition", builder.define_function(builder.use("definer"), "module." + name)),
            builder.function_implementation(
                builder.use(name + "_definition"),
                _module_function_argument_type(builder, fields, record_type, argument_type),
                (
                    builder.call_method(option_type, "none", module_builder.tuple_of())
                    if result is None
                    else builder.call_method(option_type, "some", result)
                ),
                builder.call_method(
                    module_builder.call(module_builder.types_option(), module_builder.eval_type()),
                    "none",
                    module_builder.tuple_of(),
                ),
                builder.stage(body_expression()),
            ),
            builder.let(name, builder.field(builder.use(name + "_definition"), "func")),
        ]

    return builder.module_builder.definition(name, make)


def _module_function_argument_type(builder, fields, record_type, argument_type):
    """The argument record type of a module function: the module constant `argument_type` when named; else, when every
    field's type is a builtin type or a module constant, the module constant of that record type (named by its fields
    and their types, shared by every function over the same fields); else the record type itself."""
    if argument_type is not None:
        return builder.module_builder.constant(argument_type, record_type)
    names = [constants.type_name(field_type()) for _, field_type in fields]
    if not fields or None in names:
        return record_type()
    return builder.module_builder.constant(
        "type_record_" + "_".join(field_name + "_" + type_name for (field_name, _), type_name in zip(fields, names)),
        record_type,
    )


# The types of the method argument fields a body shared by many methods reads (`method_function`).
_METHOD_ARGUMENT_TYPES = {
    "xx": xx_type,
    "loc": loc_type,
    "cv": code_value_type,
    "value": code_value_type,
    "base": code_value_type,
    "reference": code_value_type,
}


def method_function(builder, name, arguments, result_type, body_expression):
    """A call of the module function `name` (`module_function`) running the method body `body_expression()` (a `body`
    reading `outer` and the method argument's fields `arguments`): the body every type object implementing the method
    shares, defined once."""
    fields = [
        (argument_name, functools.partial(_METHOD_ARGUMENT_TYPES[argument_name], builder))
        for argument_name in arguments
    ]
    fields.append(("outer", builder.module_builder.eval_type))

    def function_body():
        # The body reads the method's `outer` as the argument field it is passed in.
        return builder.sequence(
            builder.let("outer", argument(builder, "outer")), *_body_statements(builder, body_expression())
        )

    function = module_function(builder, name, fields, result_type, function_body)
    return module_function_call(
        builder,
        function,
        *[builder.entry(argument_name, argument(builder, argument_name)) for argument_name in arguments],
        builder.entry("outer", outer(builder)),
    )


def target_module_current(builder, prefix, result_type):
    """The module the target `xx` compiles for, of the target object `<prefix>_target` (its module a
    `<prefix>_module`), read by the module function `<prefix>_module_current`; its errors (`xx`'s target is another)
    leave the method with an eresult of `result_type`."""
    return unwrap_method(
        builder,
        module_function_call(
            builder,
            _target_module_current(builder, prefix),
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
        ),
        result_type,
    )


def target_module_current_must(builder, prefix):
    """The module the target `xx` compiles for, as `target_module_current`, in a failing host function: its errors
    leave the host function (`must_ok`)."""
    return must_ok(
        builder,
        module_function_call(
            builder, _target_module_current(builder, prefix), entry("xx", xx(builder)), entry("loc", loc(builder))
        ),
    )


def _target_module_current(builder, prefix):
    def current():
        module_type = lowered_object_type(builder, prefix + "_module")
        return body(
            builder,
            builder.return_(
                builder.call_method(
                    builder.call(builder.module_builder.types_eresult(), module_type),
                    "ok",
                    builder.call_method(
                        unwrap_method(
                            builder,
                            builder.call(
                                builder.module_builder.reinterpret(),
                                builder.tuple(
                                    loc(builder),
                                    builder.field(xx(builder), "target"),
                                    lowered_object_type(builder, prefix + "_target"),
                                ),
                            ),
                            lowered_object_type(builder, prefix + "_module"),
                        ),
                        "module",
                        builder.tuple(),
                    ),
                )
            ),
        )

    return module_function(
        builder,
        prefix + "_module_current",
        [("xx", functools.partial(xx_type, builder)), ("loc", functools.partial(loc_type, builder))],
        lambda: builder.call(builder.module_builder.types_eresult(), object_type(builder, prefix + "_module")),
        current,
    )


def module_function_implementation(builder, out, object_name, aspect, method, function, arguments):
    """`object_name`'s implementation of the `aspect` method `method`: the call of the module function `function` with
    the method's `xx`, `loc`, `outer` and its argument fields `arguments`."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect,
            entry(
                method,
                body(
                    builder,
                    builder.return_(
                        module_function_call(
                            builder,
                            function,
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry("outer", outer(builder)),
                            *[entry(name, argument(builder, name)) for name in arguments],
                        )
                    ),
                ),
            ),
        )
    )


def set_operands(builder, value_of, not_place):
    """The statements of a set method binding `place` (`target` converted to `outer`, its target value `value_of(cv)`
    a place, else the error `not_place`) and `value` (`value` converted to `outer`): independent, both run before
    either's errors leave."""
    return deferred_method(
        builder,
        code_value_type(builder),
        (
            "place",
            as_eresult(
                builder,
                builder.module_builder.labeled(
                    "__target_place",
                    builder.sequence(
                        builder.let(
                            "__target",
                            must_ok(
                                builder,
                                cast_value(
                                    builder, xx(builder), loc(builder), outer(builder), argument(builder, "target")
                                ),
                            ),
                        ),
                        builder.if_only(
                            builder.not_(
                                builder.call_method(value_of(builder.use("__target")), "place", builder.tuple())
                            ),
                            fail_error(builder, loc(builder), not_place),
                        ),
                        builder.module_builder.return_to("__target_place", builder.use("__target")),
                    ),
                ),
                code_value_type(builder),
            ),
        ),
        ("value", cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "value"))),
    )


def module_function_call(builder, function, *fields):
    """A call of the module function `function` (`module_function`) with the record of `fields`."""
    return builder.call(function, builder.record(*fields))


def function_definition(builder, out, target, name, argument_type, result_type):
    out.append(builder.let(name + "_definition", builder.define_function(builder.use("definer"), target + "." + name)))
    out.append(builder.let(name, builder.field(builder.use(name + "_definition"), "func")))
    builder.function_signatures[name] = [
        argument_type,
        builder.option_type_some(result_type),
        builder.option_type_none(),
    ]
    builder.function_return_types[name] = result_type
    return builder.use(name)


def function_implementation(builder, out, name, body_expression):
    signature = builder.function_signatures.pop(name)
    if name in builder.fail_types:
        result_type, boxed = builder.fail_types[name]
        body_expression = builder.module_builder._node(
            fails.FAILING_FUNCTION,
            {
                # The body is one stage below the signature: the types are lowered into it.
                "body": body_expression,
                "result_type": builder.lower(result_type if boxed is None else boxed),
                "value_type": None if boxed is None else builder.lower(result_type),
            },
        )
    out.append(
        builder.function_implementation(
            builder.use(name + "_definition"), signature[0], signature[1], signature[2], builder.stage(body_expression)
        )
    )


def fails_imported(builder, name, result_type, boxed=None):
    """Registers `name`, a failing host function of an imported module bound under that name, as failing here (its
    calls are unwrapped as the module's own are); `result_type` and `boxed` as its `function_fails`."""
    builder.fail_types[name] = (result_type, boxed)


def function_fails(builder, name, boxed=None):
    """The host function `name` can fail: it returns `eresult(T)` of its declared result `T`, its body written as if
    failures (`fail_error`, `must_ok`, calls to the module's other failing host functions) left it directly and its
    returns were values (resolved by `fails`). A primitive `T` is carried as its box type `boxed` (an eresult holds
    objects): returned as it, read back as `T`."""
    result_type = builder.function_return_types[name]
    builder.fail_types[name] = (result_type, boxed)
    builder.function_signatures[name][1] = builder.option_type_some(
        builder.call(builder.module_builder.types_eresult(), result_type if boxed is None else boxed)
    )


def accessor(builder, out, object_name, field, type_):
    method(builder, out, object_name, field, builder.tuple(), type_, inner_field(builder, field))


def parameter_field(builder, key):
    return builder.field(builder.use("p"), key)


def artifact_exporter_implementation(builder, object_name):
    xx_ = builder.use("arg")
    dynamic_const = builder.field(
        aspect_lookup(
            builder, xx_, lowered_object_type(builder, object_name), aspect_interface(builder, "dynamic_const")
        ),
        "value",
    )
    const_form = interface_call(builder, aspect_interface(builder, "dynamic_const"), "const_form", dynamic_const, xx_)
    aspect = builder.field(aspect_lookup(builder, xx_, const_form, aspect_interface(builder, "artifact")), "value")
    return builder.option_some(
        builder.eval_builtin("artifact_exporter"),
        interface_call_no_argument(builder, aspect_interface(builder, "artifact"), "exporter", aspect),
    )


def view_result(builder, code_value, type_):
    """Ends a constructor call (`callable_type`'s statements): the code value `code_value` viewed as the type `type_` (a
    view over its representation, values.atz's `retag`), returned after the callee's own code.
    """
    return builder.sequence(
        builder.let("__viewed", code_value),
        builder.let("__view", retag_values(builder, builder.use("__viewed"), type_)),
        return_method(
            builder,
            ok_code_value(
                builder,
                code_value_of(
                    builder,
                    unwrap_method(
                        builder,
                        code_sequence(
                            builder,
                            code_value_code(builder, argument(builder, "function")),
                            code_value_code(builder, builder.use("__view")),
                        ),
                        builder.module_builder.types_code_value(),
                    ),
                    code_value_value(builder, builder.use("__view")),
                ),
            ),
        ),
    )


def callable_type(builder, out, object_name, description, fields, same, binding, statements, exception_type=None):
    """A library's callable object type `object_name` (a constructor, a converter) over `fields` (its own interface
    `<object_name>_interface`, every field exposed): described by `description` (a host string expression), its own
    type, equal to another object of the interface when `same(other)` holds (`None`: any object of the interface),
    converting to and from nothing, bound by the empty binding `binding`; its call runs the host statements `statements`
    (over `function` and `argument`) and throws `exception_type` (an expression over the object's fields; none by
    default). An instance answers its own interface as an aspect, so host code holding one (`same`, a library over a
    coroutine's checked `init`) reads its fields through `aspect_call(xx, instance, "<object_name>_interface", field)`.
    """
    interface = object_name + "_interface"
    define_interface(builder, out, interface, *fields)
    define_object(builder, out, object_name, "callable", builder.record(*fields))
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, interface),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in fields],
        )
    )
    is_interface = has_aspect(builder, xx(builder), argument(builder, "other"), interface)
    self_type(
        builder,
        out,
        object_name,
        description,
        builder.aspect_dispatch(
            aspect_id(builder, "function"), aspect_id(builder, "bind"), lower_use(builder, interface + "_id")
        ),
        no_cast_from(builder),
        cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                is_interface if same is None else and_bool(builder, is_interface, same(argument(builder, "other")))
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", bind_empty(builder, binding)),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.eval_builtin("aspect_function"),
            entry("call", body(builder, *statements)),
            entry("exception_type", builder.option_type_lowered_none() if exception_type is None else exception_type),
        )
    )


def call_object(builder, out, object_name, description, call_body):
    """A method value type `object_name` (a `define_object`, described `description`): a value calling it runs
    `call_body` (its function aspect's `call`; `inner_field` reads the object's fields, `argument(builder, "argument")`
    the call's argument), as a reference's `move()` is."""
    no = builder.module_builder.as_(builder.boolean(False), bool_type(builder))
    self_type(
        builder,
        out,
        object_name,
        builder.string(description),
        builder.aspect_dispatch(aspect_id(builder, "function")),
        no,
        cast_to_panic(builder),
        no,
        cast_to_panic(builder),
        no,
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "function"),
            entry("call", call_body),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def self_type(
    builder,
    out,
    object_name,
    description,
    dispatch,
    can_cast_from,
    cast_from,
    can_cast_to,
    cast_to,
    is_equal_,
    exporter=None,
    merge=None,
):
    """A type object `object_name` that is its own type; `exporter` (an `option(eval.artifact_exporter)` expression)
    replaces the exporter of its data (`artifact_exporter_implementation`) when the type exports itself; `merge` (a
    method body over `{xx, loc, others}`, yielding an `eresult(type)`) replaces the compiler's default merge rule
    (`type_merge_default`) as the type of a block landing this type's value arrives at first (the valued arms of an
    `if`/`match`, a try's value and its catch's, a labeled block's return sites and fall-through: the compiler asks
    the first valued arrival's type with the other arrivals' types in order, and casts every arrival to the answer).

    The type has its own identity (values.atz's `identity_aspect`, the aspect id minted here as
    `<object_name>_identity_id`), answered ahead of `dispatch` so a type that delegates its other aspects to a
    representation never passes the representation's identity on: `is_equal` holds only for another type of this
    identity that `is_equal_` accepts. The module binds `values` (values.atz) before its types.

    Constants never lift: a type lifts only a dynamic form of its own (a hand-written lift routed by its
    `dispatch`)."""
    define_interface(builder, out, object_name + "_identity")
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "type"),
            entry(
                "type", builder.method_body("method_type_self", lambda: body(builder, builder.return_(outer(builder))))
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "identity_aspect"),
            entry("identity", body(builder, builder.return_(lower_use(builder, object_name + "_identity_id")))),
        )
    )
    same_identity = module_function_call(
        builder,
        _type_identity_same(builder),
        entry("xx", xx(builder)),
        entry("other", argument(builder, "other")),
        entry("identity", lower_use(builder, object_name + "_identity_id")),
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_type(),
            entry(
                "artifact_exporter",
                artifact_exporter_implementation(builder, object_name) if exporter is None else exporter,
            ),
            entry("desc", description),
            entry(
                "aspect",
                builder.module_builder.if_of(
                    [
                        (
                            builder.equal(
                                argument(builder, "key"),
                                builder.lower(builder.field(builder.use("values"), "identity_aspect_id")),
                            ),
                            builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                        )
                    ],
                    dispatch,
                ),
            ),
            entry("can_cast_from", can_cast_from),
            entry("cast_from", cast_from),
            entry("can_cast_to", can_cast_to),
            entry("cast_to", cast_to),
            entry(
                "merge",
                (
                    builder.method_body("method_type_merge_default", lambda: type_merge_default(builder))
                    if merge is None
                    else merge
                ),
            ),
            entry(
                "is_equal",
                body(
                    builder,
                    builder.if_only(builder.not_(same_identity), return_method(builder, bool_false(builder))),
                    *_body_statements(builder, is_equal_),
                ),
            ),
        )
    )


def _type_identity_same(builder):
    """The module function: whether the type `other` has the identity `identity` (values.atz's `identity_aspect`)."""

    def same():
        identity_interface = builder.lower(builder.field(builder.use("values"), "identity_aspect"))
        return body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect_type(builder, xx(builder), argument(builder, "other"), identity_interface),
                    builder.equal(
                        interface_call_no_argument(
                            builder,
                            identity_interface,
                            "identity",
                            aspect_of_type(builder, xx(builder), argument(builder, "other"), identity_interface),
                        ),
                        argument(builder, "identity"),
                    ),
                )
            ),
        )

    return module_function(
        builder,
        "type_identity_same",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("other", builder.module_builder.eval_type),
            ("identity", functools.partial(unique_type, builder)),
        ],
        functools.partial(bool_type, builder),
        same,
    )


def type_merge_default(builder):
    """A type's `merge` by the compiler's default rule (`eval.type_merge_default`): the type itself when every other
    arrival's type converts to it, else the first other that this type and the rest convert to, else an error."""
    return body(
        builder,
        builder.return_(
            builder.call(
                builder.module_builder.eval_type_merge_default(),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("self", outer(builder)),
                    entry("others", argument(builder, "others")),
                ),
            )
        ),
    )


def no_cast_to(builder):
    return builder.module_builder.as_(builder.boolean(False), bool_type(builder))


def cast_to_panic(builder):
    return builder.module_builder.panic(builder.string("cast_to unreachable"))


def source_type(builder):
    return argument(builder, "source_type")


def source_bits(builder, marker):
    return aspect_call(builder, xx(builder), source_type(builder), marker, "bits")


def code_value_bits(builder, from_type, marker):
    return aspect_call(builder, xx(builder), from_type, marker, "bits")


def operator(builder, out, object_name, operator_name, body_expression):
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            operator_interface(builder, operator_name),
            entry(operator_name, body(builder, builder.return_(body_expression))),
        )
    )


def _number_widening(builder, interfaces):
    """A call of the module function `number_widening` from an operator of a numeric type (`number_operator`): the
    wider type to run the operator `arg.operator` (a string) in, as an option (none: the operator's own body runs it),
    or the captured error of a pair that does not widen."""
    int_interface, float_interface, type_interface = interfaces
    other_type = builder.use("__other_type")

    def widening_type():
        return builder.call(
            builder.module_builder.types_eresult(),
            builder.call(builder.module_builder.types_option(), builder.module_builder.eval_type()),
        )

    def bits(type_, interface):
        return aspect_call(builder, xx(builder), type_, interface, "bits")

    def numeric(type_):
        return and_bool(
            builder,
            or_bool(
                builder,
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), type_, int_interface),
                    builder.not_(builder.equal(bits(type_, int_interface), number(builder, 1))),
                ),
                has_aspect(builder, xx(builder), type_, float_interface),
            ),
            is_equal(builder, xx(builder), type_, aspect_call(builder, xx(builder), type_, type_interface, "ssa")),
        )

    def holds(type_, other):
        return builder.if_else(
            has_aspect(builder, xx(builder), type_, int_interface),
            and_bool(
                builder,
                has_aspect(builder, xx(builder), other, int_interface),
                builder.module_builder.operator_le(bits(other, int_interface), bits(type_, int_interface)),
            ),
            builder.if_else(
                has_aspect(builder, xx(builder), other, float_interface),
                builder.module_builder.operator_le(bits(other, float_interface), bits(type_, float_interface)),
                or_bool(
                    builder,
                    builder.module_builder.operator_le(
                        builder.module_builder.operator_mul(bits(other, int_interface), number(builder, 2)),
                        bits(type_, float_interface),
                    ),
                    and_bool(
                        builder,
                        builder.equal(bits(type_, float_interface), number(builder, 80)),
                        builder.module_builder.operator_le(bits(other, int_interface), number(builder, 64)),
                    ),
                ),
            ),
        )

    def fail(message):
        return return_method(
            builder,
            builder.eresult_error(
                builder.call(builder.module_builder.types_option(), builder.module_builder.eval_type()),
                loc(builder),
                builder.concatenate(
                    argument(builder, "operator"),
                    builder.string(": "),
                    type_description(builder, outer(builder)),
                    builder.string(" and "),
                    type_description(builder, other_type),
                    builder.string(message),
                ),
            ),
        )

    def widening(type_option):
        return return_method(builder, builder.call_method(widening_type(), "ok", type_option))

    def body_expression():
        return body(
            builder,
            builder.let("outer", argument(builder, "outer")),
            builder.let("__base_type", code_value_value_type(builder, argument(builder, "base"))),
            builder.let(
                "__other_type",
                builder.if_else(
                    is_equal(builder, xx(builder), outer(builder), builder.use("__base_type")),
                    code_value_value_type(builder, argument(builder, "reference")),
                    builder.use("__base_type"),
                ),
            ),
            builder.if_only(
                and_bool(
                    builder,
                    numeric(outer(builder)),
                    and_bool(
                        builder,
                        numeric(other_type),
                        builder.not_(is_equal(builder, xx(builder), outer(builder), other_type)),
                    ),
                ),
                builder.sequence(
                    builder.if_only(
                        and_bool(
                            builder,
                            has_aspect(builder, xx(builder), outer(builder), int_interface),
                            and_bool(
                                builder,
                                has_aspect(builder, xx(builder), other_type, int_interface),
                                builder.not_(
                                    builder.equal(
                                        aspect_call(builder, xx(builder), outer(builder), int_interface, "signed"),
                                        aspect_call(builder, xx(builder), other_type, int_interface, "signed"),
                                    )
                                ),
                            ),
                        ),
                        fail(" mix signed and unsigned; convert one with wrap"),
                    ),
                    builder.if_only(
                        builder.not_(holds(outer(builder), other_type)),
                        builder.sequence(
                            builder.if_only(
                                builder.not_(holds(other_type, outer(builder))),
                                fail(" have no lossless common type; convert one with wrap, to_float or trunc"),
                            ),
                            widening(builder.option_some(builder.module_builder.eval_type(), other_type)),
                        ),
                    ),
                ),
            ),
            widening(builder.option_none(builder.module_builder.eval_type())),
        )

    function = module_function(
        builder,
        "number_widening",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("base", functools.partial(code_value_type, builder)),
            ("reference", functools.partial(code_value_type, builder)),
            ("outer", builder.module_builder.eval_type),
            ("operator", functools.partial(string_type, builder)),
        ],
        widening_type,
        body_expression,
    )
    return function


def operator_argument_type(builder):
    """The argument record type of a binary operator method, `{xx, loc, base, reference}` (the module constant
    `type_operator_argument`)."""
    return builder.module_builder.constant(
        "type_operator_argument",
        lambda: builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("base", code_value_type(builder)),
            builder.entry("reference", code_value_type(builder)),
        ),
    )


def number_operator(builder, out, object_name, operator_name, interfaces, body_expression):
    """`operator` for a binary operator (not a shift) of a register target's numeric type, `interfaces` its (integer,
    float, target type) aspect names. With a constant or an operand of the same type the operation is `body_expression`.
    Over an operand of another numeric type (the target's own integer or float type, not the 1-bit bool, not a wrapper
    reading as one) it widens losslessly: two integers of the same signedness to the wider one, two floats to the
    wider one, an integer to a float holding every value of it (its width at most half the float's, or at most 64
    for an 80-bit float, whose significand is 64 bits); the operator
    of the wider type then runs it. Signed with unsigned, and a pair neither side of which holds the other, is a
    captured error. The widening is the module function `number_widening`; running the operator of the wider type
    is one module function per operator (`number_widen_<operator>`) every numeric type's operator calls."""
    interface = operator_interface(builder, operator_name)

    def widened_type():
        return builder.call(builder.module_builder.types_option(), eresult_code_value_type(builder))

    def widened(value):
        return return_method(builder, builder.call_method(widened_type(), "some", value))

    def widen_body():
        wider = builder.use("__wider")
        # the operator method's own argument record, passed whole as the field `arg`
        method_argument = argument(builder, "arg")
        method_xx = builder.field(method_argument, "xx")
        method_loc = builder.field(method_argument, "loc")
        return body(
            builder,
            builder.let(
                "__wider",
                builder.match_eresult(
                    builder.call(
                        _number_widening(builder, interfaces),
                        builder.record(
                            builder.entry("xx", method_xx),
                            builder.entry("loc", method_loc),
                            builder.entry("base", builder.field(method_argument, "base")),
                            builder.entry("reference", builder.field(method_argument, "reference")),
                            builder.entry("outer", argument(builder, "outer")),
                            builder.entry("operator", builder.string(operator_name)),
                        ),
                    ),
                    "__widening",
                    builder.use("__widening"),
                    widened(builder.eresult_errors(code_value_type(builder), builder.use("__widening"))),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(wider, "is_some")),
                return_method(builder, builder.call_method(widened_type(), "none", builder.module_builder.tuple_of())),
            ),
            builder.if_only(
                builder.not_(has_aspect_type(builder, method_xx, builder.field(wider, "value"), interface)),
                widened(
                    error_code_value(
                        builder,
                        method_loc,
                        builder.concatenate(
                            builder.string(operator_name + ": "),
                            type_description(builder, argument(builder, "outer")),
                            builder.string(" and "),
                            type_description(builder, builder.field(wider, "value")),
                            builder.string(": no " + operator_name + " on the wider type"),
                        ),
                    )
                ),
            ),
            widened(
                interface_call(
                    builder,
                    interface,
                    operator_name,
                    aspect_of_type(builder, method_xx, builder.field(wider, "value"), interface),
                    method_argument,
                ),
            ),
        )

    widen = module_function(
        builder,
        "number_widen_" + operator_name,
        [
            ("arg", functools.partial(operator_argument_type, builder)),
            ("outer", builder.module_builder.eval_type),
        ],
        widened_type,
        widen_body,
        argument_type="type_number_widen_argument",
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            interface,
            entry(
                operator_name,
                body(
                    builder,
                    builder.let(
                        "__widened",
                        builder.call(
                            widen,
                            builder.record(
                                builder.entry("arg", builder.use("arg")), builder.entry("outer", outer(builder))
                            ),
                        ),
                    ),
                    builder.if_only(
                        builder.field(builder.use("__widened"), "is_some"),
                        return_method(builder, builder.field(builder.use("__widened"), "value")),
                    ),
                    return_method(builder, body_expression),
                ),
            ),
        )
    )


def marker_type(builder, out, object_name, description, marker, dispatch):
    self_type(
        builder,
        out,
        object_name,
        builder.string(description),
        dispatch,
        can_cast_from_self(builder),
        cast_from_self(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), marker))),
    )


def value_object_const_type(builder):
    return builder.module_builder.builtin("types", "value_object_const")


def as_object(builder, value):
    """`value` as a plain host object (a const value's data)."""
    return builder.call(
        builder.module_builder.must_reinterpret(),
        builder.tuple(value, builder.module_builder.builtin("types", "object")),
    )


def receiver_of(builder):
    """In a bound method's `call`: the receiver, the `receiver` field (a code value) of the method value's type."""
    return inner_field(builder, "receiver")


def aspect_of_type(builder, xx_, type_, interface_type):
    return builder.field(aspect_lookup(builder, xx_, type_, interface_type), "value")


def empty_tuple_type(builder):
    """The language's unit type, `()`."""
    return builder.call(
        builder.module_builder.builtin("types", "tuple"), builder.list_new(builder.module_builder.eval_type())
    )


def lower_wrapper(builder, type_expression):
    """The lowering wrapper (`eval.lower_empty`) over the type object `type_expression`: what a declaration or a
    callable type's function (a dependency, a constructor, an intrinsic) is in host code; lowered into a target body it
    is the empty value of that type, callable there."""
    return builder.call(
        builder.module_builder.eval_lower_empty(), builder.module_builder.as_(type_expression, eval_type(builder))
    )


def is_wrapper(builder, xx_, value):
    """Whether the `eval.value` `value` is a lowering wrapper (`eval.lower_empty`): a constant whose dynamic form is
    `types.lower_empty`."""
    return and_bool(
        builder,
        has_aspect_type(builder, xx_, value_type(builder, value), aspect_interface(builder, "const_dynamic")),
        is_equal(
            builder,
            xx_,
            builder.module_builder.types_lower_empty(),
            interface_call(
                builder,
                aspect_interface(builder, "const_dynamic"),
                "dynamic_form",
                aspect_of_type(builder, xx_, value_type(builder, value), aspect_interface(builder, "const_dynamic")),
                xx_,
            ),
        ),
    )


def wrapper_type(builder, value):
    """The type a lowering wrapper `value` (an `eval.value` holding `eval.lower_empty`) names; another value is a
    panic (host code hands wrappers around, never their empties)."""
    return builder.field(
        builder.call(
            builder.module_builder.must_reinterpret(),
            builder.tuple(
                builder.field(
                    builder.call(
                        builder.module_builder.must_reinterpret(),
                        builder.tuple(value, value_object_const_type(builder)),
                    ),
                    "data",
                ),
                builder.module_builder.types_lower_empty(),
            ),
        ),
        "type",
    )


def no_cast_from(builder):
    return builder.module_builder.as_(builder.boolean(False), bool_type(builder))


def cast_from_panic(builder):
    return builder.module_builder.panic(builder.string("cast_from unreachable"))


def define_empty_binding(builder, out, object_name, description):
    """A binding of an empty value: using it yields the empty value of the stored type, dropping it is nothing."""
    define_object(builder, out, object_name, description, builder.record(entry("type", eval_type(builder))))
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_binding(),
            entry(
                "use",
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_none(builder, loc(builder)),
                        builder.call(builder.eval_builtin("value_empty"), inner_field(builder, "type")),
                    ),
                ),
            ),
            entry("drop", builder.eresult_ok(builder.module_builder.types_code(), code_none(builder, loc(builder)))),
            entry("fork", outer(builder)),
            entry("merge", builder.eresult_ok(builder.module_builder.eval_binding(), outer(builder))),
        )
    )


def bind_empty(builder, binding_object):
    """Aspect `bind` of a type whose values are empty: the binding holds the type (one body per binding object,
    shared by the types binding by it)."""
    return builder.method_body("method_bind_empty_" + binding_object, lambda: _bind_empty_body(builder, binding_object))


def _bind_empty_body(builder, binding_object):
    return builder.eresult_ok(
        builder.module_builder.types_bind_result(),
        builder.call(
            builder.module_builder.eval_bind_result(),
            builder.record(
                entry("code", code_none(builder, loc(builder))),
                entry("binding", construct(builder, binding_object, entry("type", outer(builder)))),
            ),
        ),
    )


def unique_type(builder):
    return builder.module_builder.types_unique()


def fresh_unique(builder):
    """A fresh identity. Definitions and dependencies are keyed by one, never by a name: names are hints."""
    return builder.call(builder.eval_builtin("fresh_unique"), builder.tuple())


def define_record(builder, out, object_name, description, fields):
    """A host object type `object_name` holding the record `fields` ((name, type) pairs), each field read by an accessor
    method of its name."""
    define_object(
        builder,
        out,
        object_name,
        description,
        builder.record(*[entry(field_name, field_type) for field_name, field_type in fields]),
    )
    for field_name, field_type in fields:
        accessor(builder, out, object_name, field_name, field_type)


def module_definitions_lookup(builder, out, module, definition_object):
    """On a target module holding `defs` (a list of `definition_object`): `def_ref(id)` yields the symbol defined for
    `id`, none when the module has none; and `def_add({id, ref})` records one, yielding `ref`.
    """
    method(
        builder,
        out,
        module,
        "def_ref",
        unique_type(builder),
        builder.call(builder.module_builder.types_option(), string_type(builder)),
        builder.sequence(
            builder.let("found", builder.record(entry("value", builder.option_none(string_type(builder))))),
            builder.foreach(
                inner_field(builder, "defs"),
                "definition",
                builder.if_only(
                    builder.equal(
                        builder.call_method(builder.use("definition"), "id", builder.tuple()), builder.use("arg")
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("found"), "value"),
                        builder.option_some(
                            string_type(builder), builder.call_method(builder.use("definition"), "ref", builder.tuple())
                        ),
                    ),
                ),
            ),
            builder.return_(builder.field(builder.use("found"), "value")),
        ),
    )
    method(
        builder,
        out,
        module,
        "def_add",
        builder.record(entry("id", unique_type(builder)), entry("ref", string_type(builder))),
        string_type(builder),
        builder.sequence(
            push(
                builder,
                inner_field(builder, "defs"),
                construct(
                    builder,
                    definition_object,
                    entry("id", argument(builder, "id")),
                    entry("ref", argument(builder, "ref")),
                ),
            ),
            builder.return_(argument(builder, "ref")),
        ),
    )


def symbol_of(builder, hint, identity, separator="."):
    """The symbol of the identity `identity` (a unique): `<identifier of hint><separator><identifier of the unique's
    canonical text>`; unique across every compile, so a definition keeps its symbol wherever it is assembled.
    `separator` is the target's separator: `.` (llvm), `$` for js (a valid identifier)."""
    return builder.concatenate(
        identifier_of(builder, hint),
        builder.string(separator),
        identifier_of(
            builder,
            builder.call(
                builder.eval_builtin("constkey_canonical"),
                builder.module_builder.as_(identity, builder.module_builder.types_constkey()),
            ),
        ),
    )


def define_once(builder, module, identity, define):
    """On a target holding `module_defs` (glsl): the symbol `module` defines for the identity `identity`: the one
    already recorded, else `define` (an expression yielding the new symbol) recorded under `identity`."""
    return builder.match_of(
        builder.call_method(module, "def_ref", identity),
        "__symbol",
        None,
        entry("some", builder.use("__symbol")),
        entry(
            "none", builder.call_method(module, "def_add", builder.record(entry("id", identity), entry("ref", define)))
        ),
    )


def pointer_at_method(builder, out, object_name, interface, label):
    """The pointer type `object_name`'s one member, `at`: `pointer.at(index)` is the place of the `index`th element
    after `pointer` (`index` a constant or a dynamic integer; the pointer interface `interface`'s `at_place`). A pointer
    has no fields: a pointee's field is reached through its element, `pointer.at(0).field`. The result borrows from the
    receiver as the receiver does.
    """
    method_object_name = object_name + "_at_method"
    method_type(
        builder,
        out,
        method_object_name,
        label + " pointer at",
        fields=(entry("pointer", eval_type(builder)),),
        tracked=True,
    )
    out.append(
        builder.implement_interface(
            builder.use(method_object_name),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.return_(
                        interface_call(
                            builder,
                            lowered_object_type(builder, interface),
                            "at_place",
                            aspect_of_type(
                                builder,
                                xx(builder),
                                inner_field(builder, "pointer"),
                                lowered_object_type(builder, interface),
                            ),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry(
                                    "value",
                                    code_value_of(
                                        builder,
                                        code_value_code(builder, argument(builder, "function")),
                                        code_value_value(builder, receiver_of(builder)),
                                    ),
                                ),
                                entry("key", argument(builder, "argument")),
                            ),
                        )
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(method_object_name),
            builder.field(builder.use("values"), "method_kind_aspect"),
            entry(
                "method_kinds",
                builder.record(
                    entry(
                        "self",
                        builder.call(
                            builder.lower(builder.field(builder.use("values"), "method_self_inherit")), builder.record()
                        ),
                    ),
                    entry(
                        "result",
                        builder.call(
                            builder.lower(builder.field(builder.use("values"), "method_result_borrow")),
                            builder.record(),
                        ),
                    ),
                ),
            ),
        )
    )
    method_fields(builder, out, object_name, [("at", method_object_name, [entry("pointer", outer(builder))])])


def pointer_at(builder, pointer, index):
    """The place of the `index`th element after the pointer `pointer` (`pointer.at(index)`: a pointer's one member)."""
    return builder.call(builder.field(pointer, "at"), index)


def read_reference(builder, code_value):
    """eresult(code_value): the value `code_value` where nothing fixes its type (a named conversion's source, a pointer
    offset, an element index): a reference (values.atz's `under_aspect`: a borrow, the address of its place) cast to its
    under, which reads the place; any other value as it is."""
    under_interface = builder.lower(builder.field(builder.use("values"), "under_aspect"))
    return builder.if_else(
        has_aspect_type(builder, xx(builder), code_value_value_type(builder, code_value), under_interface),
        cast_value(
            builder,
            xx(builder),
            loc(builder),
            interface_call_no_argument(
                builder,
                under_interface,
                "under",
                aspect_of_type(builder, xx(builder), code_value_value_type(builder, code_value), under_interface),
            ),
            code_value,
        ),
        ok_code_value(builder, code_value),
    )


def named_conversion(builder, out, bind, name, source_ok, to_ok, make):
    """A named conversion as a const function `{value, to}`: `make(code_value, to)` (an eresult(code_value)) when the
    value's type satisfies `source_ok` and the constant type `to` satisfies `to_ok`, else an error naming both. The
    unsafe conversions (pointer to pointer, pointer to integer, integer to pointer) are these: `as` never does them.
    The argument is read by the module function `named_conversion_argument`.
    """
    const_function(
        builder,
        out,
        bind,
        name,
        body(
            builder,
            builder.let(
                "conversion_argument",
                unwrap_code_value_method(
                    builder,
                    module_function_call(
                        builder,
                        _named_conversion_argument(builder),
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("argument", argument(builder, "argument")),
                        entry("name", builder.string(name)),
                    ),
                ),
            ),
            builder.let("read_code_value", builder.field(builder.use("conversion_argument"), "value")),
            builder.let("to", builder.field(builder.use("conversion_argument"), "to")),
            builder.let("conversion_source_type", code_value_value_type(builder, builder.use("read_code_value"))),
            builder.if_only(
                builder.not_(
                    and_bool(builder, source_ok(builder.use("conversion_source_type")), to_ok(builder.use("to")))
                ),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string(name + ": no conversion from "),
                            type_description(builder, builder.use("conversion_source_type")),
                            builder.string(" to "),
                            type_description(builder, builder.use("to")),
                        ),
                    ),
                ),
            ),
            builder.return_(make(builder.use("read_code_value"), builder.use("to"))),
        ),
    )


def _named_conversion_argument_type(builder):
    return builder.record(entry("value", code_value_type(builder)), entry("to", eval_type(builder)))


def _named_conversion_argument(builder):
    """The module function: the argument `{value, to}` of the named conversion `name` (its messages' label), the
    code value `argument`: the value read (a reference converts as the value of its place) and the constant type `to`;
    a missing or misshapen part is an error of the conversion."""

    def read():
        name = argument(builder, "name")
        result_type = _named_conversion_argument_type(builder)
        fail = fail_eresult(builder, result_type, loc(builder))
        return body(
            builder,
            builder.let("argument_code_value", argument(builder, "argument")),
            builder.if_only(
                builder.not_(code_value_has_value(builder, builder.use("argument_code_value"))),
                fail(builder.concatenate(name, builder.string(": argument has no value"))),
            ),
            builder.let(
                "record_aspect",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("argument_code_value")),
                    aspect_interface(builder, "record"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("record_aspect"), "is_some")),
                fail(builder.concatenate(name, builder.string(": argument must be {value, to}"))),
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
                        entry("value", code_value_value(builder, builder.use("argument_code_value"))),
                    ),
                ),
            ),
            gather_let(builder, "__named_conversion_errors"),
            part_option(
                builder,
                "__named_conversion_errors",
                "value_code_value",
                code_value_type(builder),
                lambda part_fail: [
                    builder.let(
                        "value_code_value",
                        unwrap_or(
                            builder,
                            builder.call_method(builder.use("fields"), "get", builder.string("value")),
                            part_fail,
                        ),
                    ),
                    builder.if_only(
                        builder.not_(code_value_has_value(builder, builder.use("value_code_value"))),
                        part_fail(builder.concatenate(name, builder.string(": value has no value"))),
                    ),
                ],
            ),
            part_option(
                builder,
                "__named_conversion_errors",
                "to",
                eval_type(builder),
                lambda part_fail: const_type_argument(
                    builder,
                    name,
                    unwrap_or(
                        builder, builder.call_method(builder.use("fields"), "get", builder.string("to")), part_fail
                    ),
                    "to",
                    part_fail,
                ),
            ),
            fail_gathered(builder, "__named_conversion_errors", fail),
            part_value(builder, "value_code_value"),
            part_value(builder, "to"),
            builder.return_(
                builder.eresult_ok(
                    result_type,
                    builder.record(
                        entry(
                            "value",
                            unwrap_method(
                                builder, read_reference(builder, builder.use("value_code_value")), result_type
                            ),
                        ),
                        entry("to", builder.use("to")),
                    ),
                )
            ),
        )

    return module_function(
        builder,
        "named_conversion_argument",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("argument", functools.partial(code_value_type, builder)),
            ("name", functools.partial(string_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), _named_conversion_argument_type(builder)),
        read,
    )


def allocate_or_trap(builder, allocation, to_int, address_int_type, trap):
    """`allocation` (a pointer expression) when it is not null, else `trap` (a statement): `to_int` is the target's
    `pointer_to_integer` and `address_int_type` its address-sized integer type, both resolved for the staging depth.
    Allocation failure is never a value to handle: nothing in the language can recover from it."""
    return builder.module_builder.labeled(
        "allocated",
        builder.sequence(
            builder.let("__pointer", allocation),
            builder.if_only(
                builder.equal(convert(builder, to_int, builder.use("__pointer"), address_int_type), builder.number(0)),
                trap,
            ),
            builder.module_builder.return_to("allocated", builder.use("__pointer")),
        ),
    )


def convert(builder, function, value, to):
    """A call of a named conversion `function` (`pointer_cast`, `pointer_to_integer`, `integer_to_pointer`,
    `function_to_pointer`, resolved for the caller's staging depth) of `value` to the type `to`."""
    return builder.call(function, builder.record(entry("value", value), entry("to", to)))


def dependency_type(
    builder,
    out,
    object_name,
    description,
    fields,
    host_function,
    with_argument,
    binding_object,
    exception_type=None,
    uncalled=(),
):
    """A dependency as a callable type: its function value (its empty, what the dependency's lowering wrapper
    lowers to in a target body) calls the host function `host_function` with the stored `fields` (name first) after its
    identity `id` (a fresh unique the constructor mints: two dependencies are the same only when they are the same
    instance, never because their names agree), and the call's argument when `with_argument`. The interface
    `<object_name>_interface` reads every field, so a target can define the dependency without calling it (a function
    reference). `exception_type` is the function aspect's `exception_type` expression over the fields (what a call of
    the dependency throws, so the caller guards it; none by default). The fields named in `uncalled` are not given to
    `host_function` (what only the dependency's definition reads).
    """
    fields = [("id", unique_type(builder))] + list(fields)
    define_interface(
        builder, out, object_name + "_interface", *[entry(field_name, field_type) for field_name, field_type in fields]
    )
    define_object(
        builder,
        out,
        object_name,
        description,
        builder.record(*[entry(field_name, field_type) for field_name, field_type in fields]),
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, object_name + "_interface"),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in fields],
        )
    )
    self_type(
        builder,
        out,
        object_name,
        builder.concatenate(builder.string(description + " "), inner_field(builder, "name")),
        builder.aspect_dispatch(
            aspect_id(builder, "function"),
            aspect_id(builder, "bind"),
            lower_use(builder, object_name + "_interface_id"),
        ),
        no_cast_from(builder),
        cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), object_name + "_interface"),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), object_name + "_interface", "id"),
                    ),
                )
            ),
        ),
    )
    host_arguments = [entry("xx", xx(builder)), entry("loc", loc(builder))] + [
        entry(field_name, inner_field(builder, field_name)) for field_name, _ in fields if field_name not in uncalled
    ]
    if with_argument:
        host_arguments.append(entry("argument", argument(builder, "argument")))
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.return_(
                        as_eresult(
                            builder, host_call_record(builder, host_function, *host_arguments), code_value_type(builder)
                        )
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none() if exception_type is None else exception_type),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_bind(),
            entry("bind", bind_empty(builder, binding_object)),
        )
    )


def dependency_declare_implementation(builder, out, object_name, target, declare_fields, compile_body, declare_args=()):
    """The host functions `c_function_declare{name, parameters, type}` (the function dependency `object_name` without
    its body, as its lowering wrapper) and `c_function_implementation{dependency, body}` (its body given once, compiled
    then into the dependency's cell; the completed dependency, `dependency` the wrapper; a second body is an error at
    it). A dependency used while unimplemented is found at assembly. `declare_fields` are the target's further fields of
    the dependency (its `cell` among them), as `c_function_declare` sets them; `compile_body(builder, field)` the
    target's statements compiling the body into the cell, over the dependency's fields `field(name)` (`body` the one
    given); `declare_args` the target's further (name, type) arguments of `c_function_declare` (what `declare_fields`
    read with `argument`)."""
    method(
        builder,
        out,
        object_name,
        "impl_body",
        builder.module_builder.types_expr(),
        builder.tuple(),
        builder.sequence(
            *compile_body(
                builder,
                lambda field_name: builder.use("arg") if field_name == "body" else inner_field(builder, field_name),
            ),
            builder.return_(builder.tuple()),
        ),
    )
    function_definition(
        builder,
        out,
        target,
        "c_function_declare",
        builder.record(
            entry("name", string_type(builder)),
            entry("parameters", builder.list_type(string_type(builder))),
            entry("type", eval_type(builder)),
            *[entry(argument_name, argument_type) for argument_name, argument_type in declare_args],
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        out,
        "c_function_declare",
        body(
            builder,
            builder.let("__function_id", fresh_unique(builder)),
            builder.return_(
                lower_wrapper(
                    builder,
                    construct(
                        builder,
                        object_name,
                        entry("id", builder.use("__function_id")),
                        entry("name", argument(builder, "name")),
                        entry("parameters", argument(builder, "parameters")),
                        entry("type", argument(builder, "type")),
                        *declare_fields,
                    ),
                )
            ),
        ),
    )
    function_definition(
        builder,
        out,
        target,
        "c_function_implementation",
        builder.record(
            entry("dependency", builder.module_builder.eval_value()), entry("body", builder.module_builder.types_expr())
        ),
        builder.module_builder.eval_value(),
    )
    function_module_throws(builder, "c_function_implementation")
    not_dependency = (
        target + ": c_function_implementation: dependency must be a function dependency (c_function_declare)"
    )
    dependency_steps = [
        builder.let(
            name,
            builder.match_eresult(
                builder.call(
                    builder.module_builder.reinterpret(), builder.tuple(builder.use("body_location"), value, type_)
                ),
                "__reinterpreted",
                builder.use("__reinterpreted"),
                module_fail(builder, builder.use("body_location"), not_dependency),
            ),
        )
        for name, value, type_ in [
            ("dependency_object", argument(builder, "dependency"), value_object_const_type(builder)),
            (
                "dependency_wrapper",
                builder.field(builder.use("dependency_object"), "data"),
                builder.module_builder.types_lower_empty(),
            ),
            (
                "dependency",
                builder.field(builder.use("dependency_wrapper"), "type"),
                builder.lower(object_type(builder, object_name)),
            ),
        ]
    ]
    function_implementation(
        builder,
        out,
        "c_function_implementation",
        body(
            builder,
            builder.let("body_location", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
            # `dependency` must be this target's function dependency: each step of unwrapping it is an error at the body
            *dependency_steps,
            builder.let(
                "body_cell",
                interface_call_no_argument(
                    builder,
                    builder.lower(object_type(builder, object_name + "_interface")),
                    "cell",
                    builder.use("dependency"),
                ),
            ),
            builder.if_only(
                or_bool(
                    builder,
                    builder.field(builder.call_method(builder.use("body_cell"), "unit", builder.tuple()), "is_some"),
                    builder.not_(
                        builder.equal(
                            builder.field(
                                builder.call_method(builder.use("body_cell"), "errs", builder.tuple()), "len"
                            ),
                            builder.int_of(0),
                        )
                    ),
                ),
                module_fail(
                    builder,
                    builder.use("body_location"),
                    builder.concatenate(
                        builder.string(target + ": function dependency "),
                        interface_call_no_argument(
                            builder,
                            builder.lower(object_type(builder, object_name + "_interface")),
                            "name",
                            builder.use("dependency"),
                        ),
                        builder.string(" is implemented twice"),
                    ),
                ),
            ),
            builder.call_method(builder.use("dependency"), "impl_body", argument(builder, "body")),
            builder.return_(argument(builder, "dependency")),
        ),
    )


def exit_value_hook(builder, is_target, carried, holds=False):
    """The target hook `exit_value`: a value of the target's (`is_target(code_value)`, a Python function over the code
    value expression) leaving a block is carried to the block's landing (stored there, read back as the block's result),
    as `carried(code_value)`: a stand-in (a declaration's, a global's) as the value it names, so the landing is typed
    with the base type; any other value (a constant, a host object) is the block's result itself, carried by nothing. On
    a target whose values can be borrows (`holds`), the carried value holds its borrow across the block's drops
    (values.atz's `carry`): the target's `exit` converts it to the landing's type after them, which the landing value
    then holds until it is consumed."""

    def exit_value(carries, code_value):
        return builder.eresult_ok(
            builder.module_builder.types_exit_value(),
            builder.call(
                builder.module_builder.eval_exit_value(),
                builder.record(entry("carries", carries), entry("cv", code_value)),
            ),
        )

    return entry(
        "exit_value",
        body(
            builder,
            builder.if_only(
                builder.not_(is_target(argument(builder, "cv"))),
                return_method(builder, exit_value(builder.boolean(False), argument(builder, "cv"))),
            ),
            builder.let("__carried", carried(argument(builder, "cv"))),
            *(
                [
                    builder.let(
                        "__carried_held",
                        unwrap_method(
                            builder,
                            builder.call(
                                builder.lower(builder.field(builder.use("values"), "carry")),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("cv", builder.use("__carried")),
                                ),
                            ),
                            builder.module_builder.types_exit_value(),
                        ),
                    )
                ]
                if holds
                else []
            ),
            builder.return_(
                exit_value(
                    builder.not_(builder.boolean(False)), builder.use("__carried_held" if holds else "__carried")
                )
            ),
        ),
    )


def can_cast_from_self(builder):
    return body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder))))


def cast_from_self(builder):
    return body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv"))))


def record_host(builder):
    """The `record` hook's record of parts none of which is the target's own value: the host record of the parts
    (`eval.record_value`). The builtin refuses a part holding a dynamic value (a dynamic-target register); the
    `record` hook has no error channel, and none can reach a source target's hook: the hook's `xx` is the target's
    own context, whose scope is a fresh `eval.scope`/`scope_nested` over the target's bindings (never the dynamic
    scope's), and a register lowered into a staged body is lifted to a constant before the body runs under another
    target (`TargetDynamic.targetStage`). The refusal is a panic here for that reason."""
    return code_value_of(
        builder,
        argument(builder, "code"),
        builder.match_eresult(
            builder.call(
                builder.eval_builtin("record_value"),
                builder.record(entry("loc", loc(builder)), entry("fields", argument(builder, "fields"))),
            ),
            "__result",
            builder.use("__result"),
            builder.module_builder.panic(builder.string("record: a runtime value among the parts of a host record")),
        ),
    )


def record_target(builder, fields):
    """The code value of a record of the host code values `fields` (constkey -> eresult(code_value)) made by the
    expression's target: the `record` method of `xx.target`, the path of a record literal, so its dynamic parts bind and
    drop as a literal's."""
    return interface_call(
        builder,
        builder.module_builder.eval_target(),
        "record",
        builder.field(xx(builder), "target"),
        builder.record(
            entry("xx", xx(builder)),
            entry("loc", loc(builder)),
            entry("code", code_none(builder, loc(builder))),
            entry("fields", fields),
        ),
    )


def structural_exits(builder):
    return [
        entry(
            "lower",
            body(
                builder,
                builder.return_(
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_none(builder, loc(builder)),
                            # The lowering wrapper (`eval.lower_empty`, a constant object) lowers to the empty of
                            # the type it names; any other constant is itself.
                            builder.match_eresult(
                                builder.call(
                                    builder.module_builder.reinterpret(),
                                    builder.tuple(
                                        loc(builder), argument(builder, "value"), value_object_const_type(builder)
                                    ),
                                ),
                                "__object",
                                builder.match_eresult(
                                    builder.call(
                                        builder.module_builder.reinterpret(),
                                        builder.tuple(
                                            loc(builder),
                                            builder.field(builder.use("__object"), "data"),
                                            builder.module_builder.types_lower_empty(),
                                        ),
                                    ),
                                    "__wrapper",
                                    builder.call(
                                        builder.eval_builtin("value_empty"),
                                        builder.field(builder.use("__wrapper"), "type"),
                                    ),
                                    argument(builder, "value"),
                                ),
                                argument(builder, "value"),
                            ),
                        ),
                    )
                ),
            ),
        ),
        entry("source_value", body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv"))))),
        entry("record", body(builder, builder.return_(record_host(builder)))),
    ]


def identifier_of(builder, text):
    """`text` with every byte outside [A-Za-z0-9_] replaced by `_`: a name usable in emitted llvm (the module function
    `identifier_of`)."""
    return module_function_call(
        builder,
        module_function(
            builder,
            "identifier_of",
            [("text", functools.partial(string_type, builder))],
            functools.partial(string_type, builder),
            functools.partial(_identifier_of_body, builder),
        ),
        entry("text", text),
    )


def _identifier_of_body(builder):
    text = argument(builder, "text")

    def in_range(value, low, high):
        return and_bool(
            builder,
            builder.module_builder.operator_ge(value, number(builder, ord(low))),
            builder.module_builder.operator_le(value, number(builder, ord(high))),
        )

    byte_value = builder.module_builder.as_(builder.use("__byte"), int_type(builder))
    is_identifier_byte = or_bool(
        builder,
        or_bool(builder, in_range(byte_value, "a", "z"), in_range(byte_value, "A", "Z")),
        or_bool(builder, in_range(byte_value, "0", "9"), builder.equal(byte_value, number(builder, ord("_")))),
    )
    return body(
        builder,
        builder.return_(
            builder.module_builder.labeled(
                "identifier",
                builder.sequence(
                    builder.let("__out", builder.list_new(builder.module_builder.types_byte())),
                    builder.foreach(
                        builder.call(builder.module_builder.eval_str_utf8(), text),
                        "__byte",
                        builder.if_else(
                            is_identifier_byte,
                            push(builder, builder.use("__out"), builder.use("__byte")),
                            builder.foreach(
                                builder.call(builder.module_builder.eval_str_utf8(), builder.string("_")),
                                "__underscore_byte",
                                push(builder, builder.use("__out"), builder.use("__underscore_byte")),
                            ),
                        ),
                    ),
                    builder.module_builder.return_to(
                        "identifier",
                        builder.match_of(
                            builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__out")),
                            "__identifier",
                            None,
                            entry("some", builder.use("__identifier")),
                            entry(
                                "none",
                                builder.module_builder.panic(builder.string("ident_of: bytes are not valid UTF-8")),
                            ),
                        ),
                    ),
                ),
            )
        ),
    )


def const_type_argument(builder, label, code_value, bind, fail=None, named=None):
    """Binds `bind` to the type the code-value `code_value` holds, else errors out of the const function
    (`fail(message)`, the error result by default): a constant type value (its type has the `type` aspect; what
    `const_result` and `macro_types` yield too). `label` names the const function in messages (a string, or a string
    expression)."""
    fail = fail or fail_return(builder)
    return [
        builder.let(
            bind + "_type_aspect",
            aspect_lookup(
                builder, xx(builder), code_value_value_type(builder, code_value), aspect_interface(builder, "type")
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use(bind + "_type_aspect"), "is_some")),
            fail(
                builder.concatenate(
                    _said_expression(
                        builder,
                        _said(builder, label, bind if named is None else named, " must be a constant type, not a "),
                    ),
                    type_description(builder, code_value_value_type(builder, code_value)),
                )
            ),
        ),
        builder.let(
            bind,
            interface_call(
                builder,
                aspect_interface(builder, "type"),
                "type",
                builder.field(builder.use(bind + "_type_aspect"), "value"),
                code_value_value(builder, code_value),
            ),
        ),
    ]


ITERATOR_METHODS = ["iter", "step", "get"]


def unit_iterator_methods(builder, out, object_name, label, unit_value):
    """The iterator protocol of a stateless iterable type `object_name` whose iteration never ends (`loop`): `iter` is
    the value itself, `step` always true (a constant: the loop's exit test folds away), `get` the unit
    `unit_value()`."""
    for name, result in [
        (
            "iter",
            lambda: code_value_of(
                builder, code_none(builder, loc(builder)), code_value_value(builder, receiver_of(builder))
            ),
        ),
        ("step", lambda: staged_in(builder, builder.boolean(True))),
        ("get", lambda: code_value_of(builder, code_none(builder, loc(builder)), unit_value())),
    ]:
        method_object_name = object_name + "_" + name + "_method"
        method_type(builder, out, method_object_name, label + "." + name)
        out.append(
            builder.implement_interface(
                builder.use(method_object_name),
                aspect_interface(builder, "function"),
                entry("call", body(builder, builder.return_(ok_code_value(builder, result())))),
                entry("exception_type", builder.option_type_lowered_none()),
            )
        )
    method_fields(
        builder, out, object_name, [(name, object_name + "_" + name + "_method") for name in ITERATOR_METHODS]
    )


def method_fields(builder, out, object_name, methods, when=None):
    """`field` on `object_name` values: `methods` is a list of `(name, method_object_name)` or `(name,
    method_object_name, fields)`; the field `name` yields a bound method, a value of the callable type
    `method_object_name` (a `method_type`, made with the further `fields`) whose data is the receiver and whose call
    runs the operation; `when(name)`, when given, is a condition (over the type's fields) for the method to exist.
    """

    def condition(name):
        same = key_equals(builder, argument(builder, "key"), name)
        return same if when is None else and_bool(builder, same, when(name))

    def bound(method_entry):
        name, method_object_name, *extra = method_entry
        return builder.call(
            builder.eval_builtin("value_empty"),
            construct(
                builder,
                method_object_name,
                *(extra[0] if extra else ()),
                entry(
                    "receiver",
                    code_value_of(
                        builder, code_none(builder, loc(builder)), code_value_value(builder, argument(builder, "value"))
                    ),
                ),
            ),
        )

    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    *[
                        builder.if_only(
                            condition(method_entry[0]),
                            return_method(
                                builder,
                                ok_code_value(
                                    builder,
                                    code_value_of(
                                        builder,
                                        code_value_code(builder, argument(builder, "value")),
                                        bound(method_entry),
                                    ),
                                ),
                            ),
                        )
                        for method_entry in methods
                    ],
                    builder.return_(
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string("no field "), key_string(builder, argument(builder, "key"))
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def method_type(builder, out, object_name, description, fields=(), description_expression=None, tracked=False):
    """A bound method's type `object_name`, one per method: a value of it is the method bound to its receiver `receiver`
    (a code value) beside the further `fields`; callable (its `function` aspect is the caller's to implement).
    `description_expression` is the type's description when it is not the constant `description`. With `tracked`, the
    type also answers how the call borrows its receiver (values.atz's `method_kind_aspect`, the caller's to implement
    too).
    """
    define_object(
        builder, out, object_name, description, builder.record(*fields, entry("receiver", code_value_type(builder)))
    )
    no = builder.module_builder.as_(builder.boolean(False), bool_type(builder))
    self_type(
        builder,
        out,
        object_name,
        builder.string(description) if description_expression is None else description_expression,
        method_dispatch(builder) if tracked else builder.aspect_dispatch(aspect_id(builder, "function")),
        no,
        cast_to_panic(builder),
        no,
        cast_to_panic(builder),
        no,
    )


def conversion_method(builder, out, object_name, label, register_of, operator_name, statements):
    """The bound method type `object_name` of a numeric conversion method `operator_name` on a register target (`label`
    names it in errors): its call takes the target type as the host local `to` (the module function
    `<label>_conversion_to`), puts the receiver in a register (`register_of(result_type, code_value)`, an
    eresult(code value), a failed module read leaving with an eresult of `result_type`; the host local `value`, of type
    `source_type`; both by the module function `<label>_conversion_operands`) and runs `statements`; a source and
    target kind none of them takes is the error."""
    method_type(builder, out, object_name, label + " conversion " + operator_name)
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let(
                        "__conversion_operands",
                        unwrap_code_value_method(
                            builder,
                            module_function_call(
                                builder,
                                _conversion_operands(builder, label, register_of),
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("argument", argument(builder, "argument")),
                                entry("function", argument(builder, "function")),
                                entry("receiver", receiver_of(builder)),
                            ),
                        ),
                    ),
                    builder.let("to", builder.field(builder.use("__conversion_operands"), "to")),
                    builder.let("value", builder.field(builder.use("__conversion_operands"), "value")),
                    builder.let("source_type", code_value_value_type(builder, builder.use("value"))),
                    *statements,
                    builder.return_(
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string(label + ": no conversion " + operator_name + " from "),
                                type_description(builder, builder.use("source_type")),
                                builder.string(" to "),
                                type_description(builder, builder.use("to")),
                            ),
                        )
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none()),
        )
    )


def _conversion_operands(builder, label, register_of):
    """The module function `<label>_conversion_operands`: a conversion method call's target type `to` (the module
    function `<label>_conversion_to`) and its receiver in a register (`register_of(result_type, code_value)`), their
    errors gathered, as a record, or the errors."""

    def operands_type():
        return builder.record(entry("to", eval_type(builder)), entry("value", code_value_type(builder)))

    def operands_body():
        return body(
            builder,
            gather_let(builder, "__conversion_method_errors"),
            part_option(
                builder,
                "__conversion_method_errors",
                "to",
                eval_type(builder),
                lambda fail: [
                    builder.let(
                        "to",
                        unwrap_or(
                            builder,
                            module_function_call(
                                builder,
                                _conversion_to(builder, label),
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("argument", argument(builder, "argument")),
                            ),
                            fail,
                        ),
                    )
                ],
            ),
            part_option(
                builder,
                "__conversion_method_errors",
                "value",
                code_value_type(builder),
                lambda fail: [
                    builder.let(
                        "value",
                        unwrap_or(
                            builder,
                            register_of(
                                operands_type(),
                                code_value_of(
                                    builder,
                                    code_value_code(builder, argument(builder, "function")),
                                    code_value_value(builder, argument(builder, "receiver")),
                                ),
                            ),
                            fail,
                        ),
                    )
                ],
            ),
            fail_gathered(builder, "__conversion_method_errors", fail_eresult(builder, operands_type(), loc(builder))),
            part_value(builder, "to"),
            part_value(builder, "value"),
            builder.return_(
                builder.eresult_ok(
                    operands_type(),
                    builder.record(entry("to", builder.use("to")), entry("value", builder.use("value"))),
                )
            ),
        )

    return module_function(
        builder,
        label + "_conversion_operands",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("argument", functools.partial(code_value_type, builder)),
            ("function", functools.partial(code_value_type, builder)),
            ("receiver", functools.partial(code_value_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), operands_type()),
        operands_body,
    )


def _conversion_to(builder, label):
    """The module function `<label>_conversion_to`: the target type of a conversion method call, the constant type
    its `argument` holds (`const_type_argument`), or the error."""

    def to_body():
        return body(
            builder,
            *const_type_argument(
                builder,
                label + " conversion",
                argument(builder, "argument"),
                "to",
                fail_eresult(builder, eval_type(builder), loc(builder)),
            ),
            builder.return_(builder.eresult_ok(eval_type(builder), builder.use("to"))),
        )

    return module_function(
        builder,
        label + "_conversion_to",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("argument", functools.partial(code_value_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), eval_type(builder)),
        to_body,
    )


def method_object(object_name, name):
    """The name of the bound method type of `object_name`'s method `name` (`handle_type`)."""
    return object_name + "_" + name + "_method"


def is_const_expression(expr):
    """Whether the staged expression `expr` is a constant: a literal, a lowered value, or arithmetic over those."""
    ((kind, value),) = expr["variant"].items()
    if kind in ("literal", "lower"):
        return True
    if kind == "operator_binary":
        return is_const_expression(value["base"]) and is_const_expression(value["reference"])
    if kind == "operator_unary":
        return is_const_expression(value["base"])
    return False


def int_as(builder, integer, type_):
    """The integer expression `integer` as the integer type `type_`: a constant casts (range-checked by the target), a
    dynamic value wraps (`wrap`)."""
    if is_const_expression(integer):
        return builder.module_builder.as_(integer, type_)
    return builder.call(builder.field(integer, "wrap"), type_)


def staged_in(builder, expr):
    return unwrap_code_value_method(builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(expr)))


def codes(builder, *codes):
    return unwrap_method(builder, code_sequence(builder, *codes), builder.module_builder.types_code_value())


def zero_of(builder, store_type):
    """The code value of the zero of `store_type` (values.atz's `zero_aspect`; the module binds `values`)."""
    return unwrap_code_value_method(
        builder,
        interface_call(
            builder,
            builder.lower(builder.field(builder.use("values"), "zero_aspect")),
            "zero",
            builder.field(
                aspect_lookup(
                    builder, xx(builder), store_type, builder.lower(builder.field(builder.use("values"), "zero_aspect"))
                ),
                "value",
            ),
            builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
        ),
    )


def retag_values(builder, code_value, type_):
    """The dynamic value of `code_value` (a variable reference: it is spliced twice) viewed as `type_` (values.atz's
    `retag`, implemented by the target's value objects), with the code of `code_value`."""
    retag = builder.lower(builder.field(builder.use("values"), "retag"))
    return code_value_of(
        builder,
        code_value_code(builder, code_value),
        interface_call(
            builder,
            retag,
            "retag",
            builder.call(
                builder.module_builder.must_reinterpret(), builder.tuple(code_value_value(builder, code_value), retag)
            ),
            type_,
        ),
    )


def setter_get(builder, setter):
    """The binding the handle `setter` (an `eval.binding_setter`) leads to in the current context, an option."""
    return interface_call(
        builder,
        builder.module_builder.builtin("eval", "binding_setter"),
        "get",
        setter,
        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
    )


def self_value(builder, type_field="pointer_void"):
    """The handle value (the receiver `receiver`) in a method body's staged code, as one of the handle's types."""
    return builder.module_builder.as_(graft(builder, builder.use("receiver")), builder.lower(builder.use(type_field)))


def argument_holds_let(builder):
    """Statement: the call's `holds` list, the {type, id} of each argument borrow held for the call
    (`argument_hold_statements`, ended by `argument_holds_release`)."""
    return builder.let(
        "holds",
        builder.list_new(
            builder.record(entry("type", builder.module_builder.eval_type()), entry("id", int_type(builder)))
        ),
    )


def argument_hold_statements(builder, handle_value_name, fail_errors):
    """Statements: the converted argument (the variable `handle_value_name`, read anew at each use) is held for the call
    (values.atz's `argument_hold`): every argument borrow of the call coexists, so overlapping ones conflict; the hold
    is pushed to `holds` (`argument_holds_let`); a conflicting live borrow leaves by `fail_errors(errors)`."""
    return [
        builder.let(
            "__argument_hold",
            builder.match_eresult(
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "argument_hold")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("type", code_value_value_type(builder, builder.use(handle_value_name))),
                    ),
                ),
                "__result",
                builder.module_builder.as_(builder.use("__result"), int_type(builder)),
                fail_errors(builder.use("__result")),
            ),
        ),
        push(
            builder,
            builder.use("holds"),
            builder.record(
                entry("type", code_value_value_type(builder, builder.use(handle_value_name))),
                entry("id", builder.use("__argument_hold")),
            ),
        ),
    ]


def argument_holds_release(builder):
    """Statement: the call has all its arguments: their holds (`holds`) end (values.atz's `argument_release`; nothing is
    checked before the call returns)."""
    return builder.foreach(
        builder.use("holds"),
        "__hold",
        builder.sequence(
            builder.let(
                "__hold_release",
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "argument_release")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("type", builder.field(builder.use("__hold"), "type")),
                        entry("id", builder.field(builder.use("__hold"), "id")),
                    ),
                ),
            )
        ),
    )


def taken_whole(builder, handle_value, fail):
    """Statements: a value made of the converted value `handle_value` (a handle of its representation, a composite of
    its part: `handle_value` is that value's alone, no other derives from it) takes it as a call takes an argument
    (values.atz's `argument_hold`, released at once: the made value holds no borrow of its own, a borrow is tracked only
    as a value of its own type), so what the conversion made it hold (a borrow's reservation, lifetimes.atz's
    `cast_held`) ends; a conflicting live borrow leaves by `fail(errors)`."""
    return [
        builder.let(
            "__hold_id",
            builder.match_eresult(
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "argument_hold")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("type", code_value_value_type(builder, handle_value)),
                    ),
                ),
                "__hold_result",
                builder.use("__hold_result"),
                fail(builder.use("__hold_result")),
            ),
        ),
        builder.let(
            "__hold_release",
            builder.call(
                builder.lower(builder.field(builder.use("values"), "argument_release")),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("type", code_value_value_type(builder, handle_value)),
                    entry("id", builder.use("__hold_id")),
                ),
            ),
        ),
    ]


def handle_binding(builder, out, object_name, description):
    """A binding of a handle value: the representation's binding (`inner`), whose uses are converted to the
    representation type (`representation`: what a use of the representation's binding holds as a value, a loaded
    borrow's reservation, ends there, and what the conversion made it hold ends as the handle takes it, `taken_whole`,
    as the handle's cast from it does) and retagged as the handle type (`type`);
    assignments through it rebind the representation and wrap again."""
    binding_type = builder.module_builder.eval_binding()
    setter_type = builder.module_builder.builtin("eval", "binding_setter")
    setter_object = object_name + "_setter"
    define_object(
        builder,
        out,
        object_name,
        description,
        builder.record(
            entry("inner", binding_type), entry("type", eval_type(builder)), entry("representation", eval_type(builder))
        ),
    )
    accessor(builder, out, object_name, "inner", binding_type)
    define_object(
        builder,
        out,
        setter_object,
        description + " setter",
        builder.record(
            entry("setter", setter_type), entry("type", eval_type(builder)), entry("representation", eval_type(builder))
        ),
    )

    def wrap(inner):
        return construct(
            builder,
            object_name,
            entry("inner", inner),
            entry("type", inner_field(builder, "type")),
            entry("representation", inner_field(builder, "representation")),
        )

    out.append(
        builder.implement_interface(
            builder.use(object_name),
            binding_type,
            entry(
                "use",
                use_then(
                    builder,
                    interface_call(
                        builder,
                        binding_type,
                        "use",
                        inner_field(builder, "inner"),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry(
                                "setter",
                                construct(
                                    builder,
                                    setter_object,
                                    entry("setter", argument(builder, "setter")),
                                    entry("type", inner_field(builder, "type")),
                                    entry("representation", inner_field(builder, "representation")),
                                ),
                            ),
                            entry("code", argument(builder, "code")),
                        ),
                    ),
                    lambda used: builder.module_builder.labeled(
                        "__handle_use",
                        builder.sequence(
                            builder.let(
                                "__handle_cast",
                                builder.match_eresult(
                                    cast_value(
                                        builder, xx(builder), loc(builder), inner_field(builder, "representation"), used
                                    ),
                                    "__cast_result",
                                    builder.use("__cast_result"),
                                    builder.module_builder.return_to(
                                        "__handle_use",
                                        builder.eresult_errors(code_value_type(builder), builder.use("__cast_result")),
                                    ),
                                ),
                            ),
                            *taken_whole(
                                builder,
                                builder.use("__handle_cast"),
                                lambda errors: builder.module_builder.return_to(
                                    "__handle_use", builder.eresult_errors(code_value_type(builder), errors)
                                ),
                            ),
                            builder.module_builder.return_to(
                                "__handle_use",
                                ok_code_value(
                                    builder,
                                    retag_values(builder, builder.use("__handle_cast"), inner_field(builder, "type")),
                                ),
                            ),
                        ),
                    ),
                    code_value_type(builder),
                ),
            ),
            entry(
                "drop",
                interface_call(
                    builder,
                    binding_type,
                    "drop",
                    inner_field(builder, "inner"),
                    builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                ),
            ),
            entry("fork", wrap(fork_inner(builder, binding_type, inner_field(builder, "inner")))),
            entry(
                "merge",
                body(
                    builder,
                    builder.let("inners", builder.list_new(binding_type)),
                    builder.foreach(
                        argument(builder, "others"),
                        "other",
                        builder.push(
                            builder.use("inners"),
                            builder.call_method(
                                reinterpret(builder, builder.use("other"), object_name), "inner", builder.tuple()
                            ),
                        ),
                    ),
                    builder.let(
                        "merged",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                binding_type,
                                "merge",
                                inner_field(builder, "inner"),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("others", builder.use("inners")),
                                ),
                            ),
                            binding_type,
                        ),
                    ),
                    builder.return_(builder.eresult_ok(binding_type, wrap(builder.use("merged")))),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(setter_object),
            setter_type,
            entry(
                "get",
                builder.match_of(
                    setter_get(builder, inner_field(builder, "setter")),
                    "__binding",
                    None,
                    entry("none", builder.option_none(binding_type)),
                    entry(
                        "some",
                        builder.option_some(
                            binding_type,
                            builder.call_method(
                                reinterpret(builder, builder.use("__binding"), object_name), "inner", builder.tuple()
                            ),
                        ),
                    ),
                ),
            ),
            entry(
                "set",
                interface_call(
                    builder,
                    setter_type,
                    "set",
                    inner_field(builder, "setter"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry(
                            "new_binding",
                            construct(
                                builder,
                                object_name,
                                entry("inner", argument(builder, "new_binding")),
                                entry("type", inner_field(builder, "type")),
                                entry("representation", inner_field(builder, "representation")),
                            ),
                        ),
                        entry("drop_modified", argument(builder, "drop_modified")),
                    ),
                ),
            ),
        )
    )


def handle_binds(builder, out, object_name, under, binding_object, description):
    """`bind` and `initial_bind` of a handle type: the representation's, wrapped so uses keep the handle type."""
    bind_result_type = builder.module_builder.types_bind_result()
    binding_type = builder.module_builder.eval_binding()

    def wrap(inner):
        return construct(
            builder,
            binding_object,
            entry("inner", inner),
            entry("type", outer(builder)),
            entry("representation", inner_field(builder, under)),
        )

    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                body(
                    builder,
                    builder.let(
                        "under_bind_aspect",
                        aspect_lookup(
                            builder, xx(builder), inner_field(builder, under), builder.module_builder.eval_aspect_bind()
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("under_bind_aspect"), "is_some")),
                        return_method(
                            builder,
                            builder.eresult_error(
                                bind_result_type,
                                loc(builder),
                                builder.string(description + ": the representation cannot be bound"),
                            ),
                        ),
                    ),
                    builder.let(
                        "bound",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_bind(),
                                "bind",
                                builder.field(builder.use("under_bind_aspect"), "value"),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry(
                                        "cv",
                                        retag_values(builder, argument(builder, "cv"), inner_field(builder, under)),
                                    ),
                                ),
                            ),
                            bind_result_type,
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            bind_result_type,
                            builder.call(
                                builder.module_builder.eval_bind_result(),
                                builder.record(
                                    entry("code", builder.field(builder.use("bound"), "code")),
                                    entry("binding", wrap(builder.field(builder.use("bound"), "binding"))),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_initial_bind(),
            entry(
                "initial_bind",
                body(
                    builder,
                    builder.let(
                        "under_initial_bind_aspect",
                        aspect_lookup(
                            builder,
                            xx(builder),
                            inner_field(builder, under),
                            builder.module_builder.eval_aspect_initial_bind(),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("under_initial_bind_aspect"), "is_some")),
                        return_method(
                            builder,
                            builder.eresult_error(
                                binding_type,
                                loc(builder),
                                builder.string(description + ": the representation cannot be a parameter"),
                            ),
                        ),
                    ),
                    builder.let(
                        "bound",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_initial_bind(),
                                "initial_bind",
                                builder.field(builder.use("under_initial_bind_aspect"), "value"),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("slot", argument(builder, "slot")),
                                ),
                            ),
                            binding_type,
                        ),
                    ),
                    builder.return_(builder.eresult_ok(binding_type, wrap(builder.use("bound")))),
                ),
            ),
        )
    )


def handle_type(
    builder,
    out,
    object_name,
    interface,
    description,
    fields,
    places,
    methods,
    under="pointer_void",
    from_under=True,
    description_expression=None,
    identity=None,
    ptr_cast=None,
    identity_equal=None,
    field=None,
    extra_dispatch=(),
    kinds=None,
    place_keys=None,
):
    """A handle type over a representation (the field `under`: a pointer, or a tuple): its field aspect gives the
    places (`places` maps a name to the staged place over `self_as`, the handle as its representation or, through
    `pointer_cast`, a host expression for the target's pointer conversion bound as the host local `pointer_cast`, as one
    of its other pointer-typed fields) and the methods; it delegates the rest to the representation and retags from its
    values. With `from_under`, a value of exactly the representation type casts to the handle (a pointer handle is made
    from its pointer); without, only the handle itself does, and the module offers a constructor.
    `description_expression` is the type's description when it is not the constant `description`; `identity` names the
    field that two handle types must agree on to be equal (the element or key type), else any two are;
    `identity_equal(mine, theirs)` compares the identity field when it is not a type. `field`, when given, is `(field
    body, keys)` replacing the field aspect made from `places` and `methods` (a handle whose members are not fixed when
    its type object is defined); `extra_dispatch` is further (aspect id, aspect value) pairs the type answers itself
    (values.atz's aspects, say) instead of through its representation; Each method gets its own bound method type
    (`method_object(object_name, name)`, over the handle type `handle_type` and the receiver; `handle_methods`
    implements the calls); `kinds` maps each method to how it borrows the receiver, `(self, result)` with `self`
    "shared", "mut" or "inherit" and `result` "value" or "borrow" (values.atz's `ms_*` and `mr_*` kinds, answered
    through `method_kind_aspect`), else the methods are plain (their receiver is not tracked). `place_keys` maps a
    place's name to the expression of the constkey it is reached by instead of its name (a sys-only unique, say).
    """
    place_keys = place_keys or {}
    define_interface(builder, out, interface, *fields)
    define_object(builder, out, object_name, description, builder.record(*fields))
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, interface),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in fields],
        )
    )
    self_type(
        builder,
        out,
        object_name,
        description_expression if description_expression is not None else builder.string(description),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "field")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "bind")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), aspect_id(builder, "initial_bind")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, interface + "_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                *[
                    (
                        builder.equal(argument(builder, "key"), key),
                        builder.option_some(builder.module_builder.types_aspect(), value),
                    )
                    for key, value in extra_dispatch
                ],
            ],
            type_aspect(builder, xx(builder), inner_field(builder, under), argument(builder, "key")),
        ),
        body(
            builder,
            builder.return_(
                (
                    or_bool(
                        builder,
                        is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")),
                        is_equal(builder, xx(builder), inner_field(builder, under), argument(builder, "source_type")),
                    )
                    if from_under
                    else is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type"))
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            # the representation value viewed as the handle (values.atz's one retag; a constant is refused), after its
            # own conversion to the representation type: a value of a type equal to it but not it (a loaded borrow
            # holding a reservation, lifetimes.atz) is consumed by its type, which ends what the value holds; the
            # handle takes the converted value (`taken_whole`), which ends what the conversion made it hold
            builder.let(
                "representation_value",
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), inner_field(builder, under), argument(builder, "cv")
                    ),
                ),
            ),
            *taken_whole(
                builder,
                builder.use("representation_value"),
                lambda errors: return_method(builder, builder.eresult_errors(code_value_type(builder), errors)),
            ),
            builder.return_(
                ok_code_value(
                    builder,
                    unwrap_code_value_method(
                        builder,
                        as_eresult(
                            builder,
                            builder.call(
                                builder.lower(builder.field(builder.use("values"), "retag_value")),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("cv", builder.use("representation_value")),
                                    entry("type", outer(builder)),
                                ),
                            ),
                            code_value_type(builder),
                        ),
                    ),
                )
            ),
        ),
        # A handle casts to itself and to its representation (its identity is its own, so the representation type
        # does not take the handle for its own: the unwrapping is the handle's to do).
        body(
            builder,
            builder.return_(
                is_equal(builder, xx(builder), inner_field(builder, under), argument(builder, "dest_type"))
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.return_(
                ok_code_value(builder, retag_values(builder, argument(builder, "cv"), inner_field(builder, under)))
            ),
        ),
        body(
            builder,
            builder.return_(
                has_aspect(builder, xx(builder), argument(builder, "other"), interface)
                if identity is None
                else and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), interface),
                    (is_equal if identity_equal is None else identity_equal)(
                        builder,
                        xx(builder),
                        inner_field(builder, identity),
                        aspect_call(builder, xx(builder), argument(builder, "other"), interface, identity),
                    ),
                )
            ),
        ),
    )
    handle_binding(builder, out, object_name + "_binding", description + " binding")
    handle_binds(builder, out, object_name, under, object_name + "_binding", description)
    for method_name in methods:
        method_type(
            builder,
            out,
            method_object(object_name, method_name),
            description + "." + method_name,
            fields=[entry("handle_type", eval_type(builder))],
            tracked=kinds is not None,
        )
        if kinds is not None:
            self_kind, result_kind = kinds[method_name]
            out.append(
                builder.implement_interface(
                    builder.use(method_object(object_name, method_name)),
                    builder.field(builder.use("values"), "method_kind_aspect"),
                    entry(
                        "method_kinds",
                        builder.record(
                            entry(
                                "self",
                                builder.call(
                                    builder.lower(builder.field(builder.use("values"), "method_self_" + self_kind)),
                                    builder.record(),
                                ),
                            ),
                            entry(
                                "result",
                                builder.call(
                                    builder.lower(builder.field(builder.use("values"), "method_result_" + result_kind)),
                                    builder.record(),
                                ),
                            ),
                        ),
                    ),
                )
            )

    def self_as(type_field):
        as_under = builder.module_builder.as_(
            graft(builder, argument(builder, "value")), builder.lower(inner_field(builder, under))
        )
        if type_field == under:
            return as_under
        if ptr_cast is None:
            raise ValueError(object_name + ": places over " + type_field + " need the handle type's ptr_cast")
        return convert(
            builder,
            builder.lower(builder.use("pointer_cast")),
            as_under,
            builder.lower(inner_field(builder, type_field)),
        )

    if field is not None:
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                aspect_interface(builder, "field"),
                entry("field", field),
            )
        )
    fixed_field = builder.implement_interface(
        builder.use(object_name),
        aspect_interface(builder, "field"),
        entry(
            "field",
            body(
                builder,
                *([] if ptr_cast is None else [builder.let("pointer_cast", ptr_cast)]),
                *[
                    builder.if_only(
                        (
                            builder.equal(
                                argument(builder, "key"),
                                builder.module_builder.as_(place_keys[name], builder.module_builder.types_constkey()),
                            )
                            if name in place_keys
                            else key_equals(builder, argument(builder, "key"), name)
                        ),
                        return_method(builder, ok_code_value(builder, staged_in(builder, place(self_as)))),
                    )
                    for name, place in places.items()
                ],
                *[
                    builder.if_only(
                        key_equals(builder, argument(builder, "key"), method_name),
                        return_method(
                            builder,
                            ok_code_value(
                                builder,
                                code_value_of(
                                    builder,
                                    code_value_code(builder, argument(builder, "value")),
                                    builder.call(
                                        builder.eval_builtin("value_empty"),
                                        construct(
                                            builder,
                                            method_object(object_name, method_name),
                                            entry("handle_type", outer(builder)),
                                            entry(
                                                "receiver",
                                                code_value_of(
                                                    builder,
                                                    code_none(builder, loc(builder)),
                                                    code_value_value(builder, argument(builder, "value")),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    )
                    for method_name in methods
                ],
                builder.return_(
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string(description + " has no field "),
                            key_string(builder, argument(builder, "key")),
                        ),
                    )
                ),
            ),
        ),
    )
    if field is None:
        out.append(fixed_field)


def method_dispatch(builder):
    """A tracked bound method type's aspects: its call (`function`) and how it borrows its receiver (values.atz's
    `method_kind_aspect`)."""
    return builder.module_builder.if_of(
        [
            (
                builder.equal(argument(builder, "key"), aspect_id(builder, "function")),
                builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
            ),
            (
                builder.equal(
                    argument(builder, "key"),
                    builder.lower(builder.field(builder.use("values"), "method_kind_aspect_id")),
                ),
                builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
            ),
        ],
        builder.option_none(builder.module_builder.types_aspect()),
    )


class Fail:
    """How a host body leaves on an error: `fail(message)` (also `fail.message`) with a message (a string or an
    expression), `fail.errs(errors)` with an errors list (`unwrap_or`). `aggregates`: its messages are compile
    errors, so independent parts (`constant_argument`'s fields and elements) gather theirs and leave once with all of
    them; false when a message is no compile error (a misuse panic, a probe answering no)."""

    def __init__(self, message, errors, aggregates):
        self.message = message
        self.errors = errors
        self.aggregates = aggregates
        # a `_const_check`'s: only whether every part is constant matters, not the parts' values
        self.checks = False

    def __call__(self, message):
        return self.message(message)


def fail_return(builder):
    """The `fail` of a const function's host body: its error result."""
    return Fail(
        lambda message: return_method(builder, error_code_value(builder, loc(builder), message)),
        lambda errors: return_method(
            builder, builder.eresult_errors(builder.module_builder.types_code_value(), errors)
        ),
        True,
    )


def fail_eresult(builder, result_type, loc_):
    """The `fail` of a method yielding `eresult(result_type)`: its error result (a message at `loc_`)."""
    return Fail(
        lambda message: return_method(
            builder,
            builder.eresult_error(result_type, loc_, builder.string(message) if isinstance(message, str) else message),
        ),
        lambda errors: return_method(builder, builder.eresult_errors(result_type, errors)),
        True,
    )


def fail_collect(builder, collector, leave):
    """The `fail` of one independent part: its errors are added to the expr_err list `collector` (see `fail_gathered`)
    and the part leaves by `leave` (a statement)."""

    def push_all(errors):
        return builder.foreach(errors, "__error", builder.push(builder.use(collector), builder.use("__error")))

    return Fail(
        lambda message: builder.sequence(_error_out(builder, loc(builder), message, push_all), leave),
        lambda errors: builder.sequence(push_all(errors), leave),
        True,
    )


def error_push(builder, collector, message):
    """Statements adding the compile error `message` (expr or plain string, at the call's location) to the expr_err list
    `collector` (see `gather_let`)."""
    return [
        _error_out(
            builder,
            loc(builder),
            message,
            lambda errors: builder.foreach(
                errors, "__error", builder.push(builder.use(collector), builder.use("__error"))
            ),
        )
    ]


def gather_let(builder, collector):
    """The statement binding `collector` to an empty expr_err list, gathering the errors of independent parts
    (`fail_collect`)."""
    return builder.let(collector, builder.list_new(builder.module_builder.builtin("types", "expr_err")))


def fail_gathered(builder, collector, fail):
    """The statement leaving by `fail` with the errors gathered in `collector`, if any."""
    return builder.if_only(
        builder.not_(builder.equal(builder.field(builder.use(collector), "len"), builder.int_of(0))),
        fail.errors(builder.use(collector)),
    )


def part_option(builder, collector, bind, type_, statements):
    """The statement binding `bind + "_option"` to an option of `bind`, the value of `type_` the statements
    `statements(fail)` bind: none when they failed, their errors added to the expr_err list `collector` (`fail` is their
    `fail_collect`). Read `(bind + "_option").value` once `fail_gathered` passed."""
    label = bind + "_option_part"
    # the value's type, bound once at the block's start: both options name it
    type_let = builder.let(bind + "_part_type", type_)
    type_ = builder.use(bind + "_part_type")
    fail = fail_collect(builder, collector, builder.module_builder.return_to(label, builder.option_none(type_)))
    return builder.let(
        bind + "_option",
        builder.module_builder.labeled(
            label,
            builder.sequence(
                type_let,
                *statements(fail),
                builder.module_builder.return_to(label, builder.option_some(type_, builder.use(bind))),
            ),
        ),
    )


def part_value(builder, bind):
    """`bind`'s value from its `part_option` option (after `fail_gathered`)."""
    return builder.let(bind, builder.field(builder.use(bind + "_option"), "value"))


class Part:
    """One independent part of a `parts_each` loop: `fail` leaves the part, `block(*stmts)` is the part's body."""

    def __init__(self, fail, block):
        self.fail = fail
        self.block = block


def parts_each(builder, fail, bind, loop):
    """Statements running `loop(part)` (a loop statement whose body is `part.block(...)`, its parts failing by
    `part.fail`): when `fail` aggregates, every part runs and the errors of all of them leave by `fail` together
    afterwards (an expr_err list `bind + "_part_errors"`, each part a block labeled `bind + "_part"`); else the
    first failing part leaves by `fail` at once."""
    if not fail.aggregates:
        # a part's value goes into its container, of the part's type: a check's part is parsed, not checked whole
        return [loop(Part(Fail(fail.message, fail.errors, False) if fail.checks else fail, builder.sequence))]
    collector = bind + "_part_errors"
    label = bind + "_part"
    return [
        gather_let(builder, collector),
        loop(
            Part(
                fail_collect(builder, collector, builder.module_builder.return_label(label)),
                lambda *statements: builder.module_builder.labeled(label, builder.sequence(*statements)),
            )
        ),
        fail_gathered(builder, collector, fail),
    ]


def fail_module(builder):
    """The `fail` of module-level code (see `module_fail`): a misuse message is a panic, captured compile errors are
    thrown."""
    return Fail(
        lambda message: builder.module_builder.panic(builder.string(message) if isinstance(message, str) else message),
        builder.module_builder.throw_,
        False,
    )


def function_result_check(builder, xx_, loc_, result, fail):
    """A host statement in a target's function compile: `result`, the body's result, leaves the function; a type that
    answers values.atz's `leaves_aspect` (a borrow of one of the function's own owned bindings refuses) is asked, and
    its errors leave by `fail(errors)` (the compile's error result)."""
    leaves_aspect = builder.lower(builder.field(builder.use("values"), "leaves_aspect"))
    return builder.if_only(
        code_value_has_value(builder, result),
        builder.if_only(
            has_aspect_type(builder, xx_, code_value_value_type(builder, result), leaves_aspect),
            builder.match_eresult(
                interface_call(
                    builder,
                    leaves_aspect,
                    "leaves",
                    aspect_of_type(builder, xx_, code_value_value_type(builder, result), leaves_aspect),
                    builder.record(entry("xx", xx_), entry("loc", loc_)),
                ),
                "__leaves_result",
                builder.sequence(),
                fail(builder.use("__leaves_result")),
            ),
        ),
    )


def call_argument_cast(builder):
    """The conversion of a call's argument to its parameter type for `call_arguments_function` of a target whose
    operand is the converted code value: `cast_value`, its errors the conversion's."""
    return lambda xx_, loc_, module_, type_, code_value: must_ok(
        builder, cast_value(builder, xx_, loc_, type_, code_value)
    )


def call_arguments_function(
    builder, prefix, instruction_type, operand_type, append_code, operand, operand_value_of, foreign
):
    """The target's module function `<prefix>_call_arguments`: a call's argument converted to the parameter types
    (`function_call_implementation`), over the record of `xx`, `loc`, the target's module `module` (its object
    `<prefix>_module`),
    the call's instruction list `out` (of `instruction_type()`), its operand list `args` (of `operand_type()`), its
    expr_err list `errors`, the call's `argument`, the parameter types `parameters` and the bool `receiver` (a method
    reference's argument: always the flat tuple of the receiver and the arguments), with `foreign` (a target with
    variadic and foreign calls) also the bools `variadic` (the arguments past the parameters are taken as they are) and
    `boundary` (the callee is foreign, `boundary_argument`). The argument is split into its elements (the one argument
    itself when there is one parameter, no variadic and no receiver, else the elements of the argument tuple); a tuple
    argument's own code is appended to `out` first, then each element converted to its parameter type
    (`operand(xx, loc, module, type, cv)`), its code appended (`append_code(out, code)`) and its operand
    (`operand_value_of(cv)`) pushed to `args`, a converted borrow held for the call; every conversion's errors (and the
    count's) are pushed to `errors`, each part leaving on its own; the holds end once every argument is converted. An
    eresult: the argument elements (their loans end after the call), a malformed argument its error.
    """
    argument_fail = fail_collect(builder, "__argument_errors", builder.module_builder.return_label("__argument_part"))
    variadic = argument(builder, "variadic") if foreign else bool_false(builder)
    elements_type = builder.call(builder.module_builder.types_list(), builder.module_builder.types_code_value())
    # a variadic argument (past the parameters) is taken as an ssa value of the target; a target without variadic
    # calls has no `host_ssa`
    extra_argument = (
        [
            builder.let(
                "converted_argument",
                unwrap_or(
                    builder,
                    as_eresult(
                        builder,
                        ssa(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.use("call_module"),
                            builder.use("passed_argument"),
                        ),
                        code_value_type(builder),
                    ),
                    argument_fail,
                ),
            ),
            append_code(builder.use("out"), code_value_code(builder, builder.use("converted_argument"))),
            push(builder, builder.use("args"), operand_value_of(builder.use("converted_argument"))),
        ]
        if foreign
        else []
    )

    def converted():
        return body(
            builder,
            builder.let("call_module", argument(builder, "module")),
            builder.let("out", argument(builder, "out")),
            builder.let("args", argument(builder, "args")),
            builder.let("__argument_errors", argument(builder, "errors")),
            argument_holds_let(builder),
            builder.let("call_parameter_types", builder.map_new(string_type(builder), eval_type(builder))),
            builder.let("parameter_count", builder.record(entry("value", builder.int_of(0)))),
            builder.foreach(
                argument(builder, "parameters"),
                "call_parameter_type",
                builder.sequence(
                    builder.call_method(
                        builder.use("call_parameter_types"),
                        "put",
                        builder.tuple(
                            to_string(builder, builder.field(builder.use("parameter_count"), "value")),
                            builder.use("call_parameter_type"),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("parameter_count"), "value")),
                ),
            ),
            builder.let(
                "single",
                and_bool(
                    builder,
                    builder.not_(argument(builder, "receiver")),
                    and_bool(
                        builder,
                        builder.equal(builder.field(builder.use("parameter_count"), "value"), number(builder, 1)),
                        builder.not_(variadic),
                    ),
                ),
            ),
            builder.let(
                "argument_elements",
                unwrap_method(
                    builder,
                    module_function_call(
                        builder,
                        _call_argument_elements(builder),
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("argument", argument(builder, "argument")),
                        entry("single", builder.use("single")),
                    ),
                    builder.lower(elements_type),
                ),
            ),
            builder.let("call_argument_index", builder.record(entry("value", builder.int_of(0)))),
            # a tuple argument's own code first (the compiler hoists its parts' code into the literal: a tuple a host
            # function builds and hands to the call still carries it; a call expression's argument arrives code-free,
            # its code emitted by the call site), then each part's
            builder.if_only(
                builder.not_(builder.use("single")),
                append_code(builder.use("out"), code_value_code(builder, argument(builder, "argument"))),
            ),
            builder.foreach(
                builder.use("argument_elements"),
                "argument_element",
                builder.sequence(
                    builder.module_builder.labeled(
                        "__argument_part",
                        builder.sequence(
                            builder.let(
                                "passed_argument",
                                (
                                    builder.if_else(
                                        argument(builder, "boundary"),
                                        boundary_argument(builder, builder.use("argument_element"), argument_fail),
                                        builder.use("argument_element"),
                                    )
                                    if foreign
                                    else builder.use("argument_element")
                                ),
                            ),
                            builder.if_only(
                                builder.module_builder.operator_lt(
                                    builder.field(builder.use("call_argument_index"), "value"),
                                    builder.field(builder.use("parameter_count"), "value"),
                                ),
                                builder.sequence(
                                    builder.let(
                                        "converted_argument",
                                        unwrap_or(
                                            builder,
                                            as_eresult(
                                                builder,
                                                operand(
                                                    xx(builder),
                                                    loc(builder),
                                                    builder.use("call_module"),
                                                    builder.call_method(
                                                        builder.use("call_parameter_types"),
                                                        "get",
                                                        to_string(
                                                            builder,
                                                            builder.field(builder.use("call_argument_index"), "value"),
                                                        ),
                                                    ),
                                                    builder.use("passed_argument"),
                                                ),
                                                code_value_type(builder),
                                            ),
                                            argument_fail,
                                        ),
                                    ),
                                    append_code(
                                        builder.use("out"),
                                        code_value_code(builder, builder.use("converted_argument")),
                                    ),
                                    push(
                                        builder,
                                        builder.use("args"),
                                        operand_value_of(builder.use("converted_argument")),
                                    ),
                                    *argument_hold_statements(builder, "converted_argument", argument_fail.errors),
                                ),
                            ),
                            builder.if_only(
                                builder.module_builder.operator_ge(
                                    builder.field(builder.use("call_argument_index"), "value"),
                                    builder.field(builder.use("parameter_count"), "value"),
                                ),
                                builder.sequence(
                                    builder.if_only(
                                        builder.not_(variadic),
                                        builder.sequence(
                                            # the first argument past the parameters reports the count once
                                            builder.if_only(
                                                builder.equal(
                                                    builder.field(builder.use("call_argument_index"), "value"),
                                                    builder.field(builder.use("parameter_count"), "value"),
                                                ),
                                                argument_fail("too many call arguments"),
                                            ),
                                            builder.module_builder.return_label("__argument_part"),
                                        ),
                                    ),
                                    *extra_argument,
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("call_argument_index"), "value")),
                ),
            ),
            builder.if_only(
                builder.module_builder.operator_lt(
                    builder.field(builder.use("call_argument_index"), "value"),
                    builder.field(builder.use("parameter_count"), "value"),
                ),
                builder.sequence(*error_push(builder, "__argument_errors", "too few call arguments")),
            ),
            argument_holds_release(builder),
            builder.return_(builder.eresult_ok(builder.lower(elements_type), builder.use("argument_elements"))),
        )

    fields = [
        ("xx", functools.partial(xx_type, builder)),
        ("loc", functools.partial(loc_type, builder)),
        ("module", lambda: object_type(builder, prefix + "_module")),
        ("out", lambda: builder.list_type(instruction_type())),
        ("args", lambda: builder.list_type(operand_type())),
        ("errors", lambda: builder.list_type(builder.module_builder.builtin("types", "expr_err"))),
        ("argument", functools.partial(code_value_type, builder)),
        ("parameters", lambda: builder.list_type(eval_type(builder))),
        ("receiver", functools.partial(bool_type, builder)),
    ]
    if foreign:
        fields.append(("variadic", functools.partial(bool_type, builder)))
        fields.append(("boundary", functools.partial(bool_type, builder)))
    return module_function(
        builder,
        prefix + "_call_arguments",
        fields,
        lambda: builder.call(builder.module_builder.types_eresult(), elements_type),
        converted,
    )


def _call_argument_elements(builder):
    """The module function: the call's argument split into its elements, the argument itself when `single`, else the
    elements of the argument tuple (an eresult: an argument of no value, or no tuple, is the error)."""
    elements_type = builder.call(builder.module_builder.types_list(), builder.module_builder.types_code_value())

    def elements():
        return body(
            builder,
            builder.let("argument_elements", builder.list_new(builder.module_builder.types_code_value())),
            builder.let("call_argument_value", argument(builder, "argument")),
            builder.if_only(
                argument(builder, "single"),
                push(builder, builder.use("argument_elements"), builder.use("call_argument_value")),
            ),
            builder.if_only(
                builder.not_(argument(builder, "single")),
                builder.sequence(
                    builder.if_only(
                        builder.not_(code_value_has_value(builder, builder.use("call_argument_value"))),
                        return_method(
                            builder,
                            builder.eresult_error(
                                builder.lower(elements_type), loc(builder), builder.string("call argument has no value")
                            ),
                        ),
                    ),
                    *tuple_elements_any(
                        builder,
                        "call arguments must be a tuple",
                        builder.use("call_argument_value"),
                        "tuple_arguments",
                        fail=fail_eresult(builder, builder.lower(elements_type), loc(builder)),
                    ),
                    builder.foreach(
                        builder.use("tuple_arguments"),
                        "tuple_element",
                        push(builder, builder.use("argument_elements"), builder.use("tuple_element")),
                    ),
                ),
            ),
            builder.return_(builder.eresult_ok(builder.lower(elements_type), builder.use("argument_elements"))),
        )

    return module_function(
        builder,
        "call_argument_elements",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("argument", functools.partial(code_value_type, builder)),
            ("single", functools.partial(bool_type, builder)),
        ],
        lambda: builder.call(builder.module_builder.types_eresult(), elements_type),
        elements,
    )


def function_call_implementation(
    builder,
    out,
    object_name,
    parameters,
    return_type,
    callee,
    boundary,
    *,
    instructions_new,
    code_of,
    current_module,
    call_arguments_converted,
    operand_value_type,
    variadic,
    is_void,
    call_void,
    call_valued,
    exception_type=None,
    callee_bind=(),
    receiver=False
):
    """The `function` aspect of a callable target type `object_name`: the call's argument (one element, or a tuple of
    them; with `receiver`, a method reference's: always the tuple of the receiver and the arguments) converted to
    `parameters` (`call_arguments_function`), the rest as they are when `variadic` (a bool expression; none: the
    target has no variadic calls, so no argument past the parameters is ever taken), then the call yielding a value of
    `return_type`.
    `callee` are the statements that append the callee's code to `out` and bind `fnv`; `boundary`: the callee is foreign
    (`boundary_argument`). The target supplies its instruction list (`instructions_new`, `code_of`), its module
    (`current_module`, read once into `call_module`), its argument conversion `call_arguments_converted()` (its module
    function `call_arguments_function`), its operand value type `operand_value_type`, `is_void(type)`, the
    statements of a void call `call_void()` and `call_valued()`: the statements of a valued call and the value they
    bind; `exception_type` is the aspect's `exception_type` expression (the exception the callee
    throws; none by default). The call's errors are gathered in the expr_err list `__argument_errors` (open before
    `callee` runs, so a callee that converts a value adds its errors there, by `fail_collect`, and binds `fnv` in
    `callee_bind`, statements run once every error was gathered). A converted argument that is a tracked borrow is held
    for the call (values.atz's `argument_aspect`): all of a call's argument borrows coexist, so two overlapping ones (a
    mutable one and any other of a related path) are refused; the holds end once the call has its arguments.
    """
    valued_statements, valued_value = call_valued()
    if variadic is None and boundary:
        raise AssertionError("builders: a target without variadic calls has no foreign callee")
    foreign_fields = (
        [] if variadic is None else [entry("variadic", variadic), entry("boundary", builder.boolean(boundary))]
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let("out", instructions_new()),
                    # the target's module, read once: the call's conversions and `call_void`/`call_valued` use it
                    builder.let("call_module", current_module()),
                    # every argument is converted before any failure leaves: the errors of all of them (and of
                    # the callee), and of their count, are the call's
                    gather_let(builder, "__argument_errors"),
                    *callee,
                    builder.let("args", builder.list_new(operand_value_type)),
                    builder.let(
                        "argument_elements",
                        unwrap_code_value_method(
                            builder,
                            module_function_call(
                                builder,
                                call_arguments_converted(),
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("module", builder.use("call_module")),
                                entry("out", builder.use("out")),
                                entry("args", builder.use("args")),
                                entry("errors", builder.use("__argument_errors")),
                                entry("argument", argument(builder, "argument")),
                                entry("parameters", parameters),
                                entry("receiver", builder.boolean(receiver)),
                                *foreign_fields,
                            ),
                        ),
                    ),
                    fail_gathered(builder, "__argument_errors", fail_return(builder)),
                    *callee_bind,
                    # the arguments' loans end (theirs and their parts'): the call borrows them for its duration only
                    builder.foreach(
                        builder.use("argument_elements"),
                        "__lent_argument",
                        builder.sequence(
                            builder.let(
                                "__loans_end_result",
                                builder.call(
                                    builder.lower(builder.field(builder.use("values"), "loans_end")),
                                    builder.record(
                                        entry("xx", xx(builder)),
                                        entry("loc", loc(builder)),
                                        entry("type", code_value_value_type(builder, builder.use("__lent_argument"))),
                                    ),
                                ),
                            )
                        ),
                    ),
                    builder.if_only(
                        is_void(return_type),
                        builder.sequence(
                            *call_void(),
                            return_method(
                                builder,
                                ok_code_value(builder, code_value_no_value(builder, code_of(builder.use("out")))),
                            ),
                        ),
                    ),
                    *valued_statements,
                    builder.return_(
                        ok_code_value(builder, code_value_of(builder, code_of(builder.use("out")), valued_value))
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none() if exception_type is None else exception_type),
        )
    )


def boundary_argument(builder, argument_value, fail=None):
    """A host import's argument: a borrow of an owned binding as its plain value (values.atz's `plain_aspect`; the one
    place a borrow becomes plain: the foreign call boundary, where tracking ends), any other reference as the value
    of its place (`read_reference`: a variadic argument has no parameter type to convert it), any other value as it is;
    a failing conversion leaves by `fail` (the error result by default).
    """
    plain_aspect = builder.lower(builder.field(builder.use("values"), "plain_aspect"))
    return builder.if_else(
        has_aspect_type(builder, xx(builder), code_value_value_type(builder, argument_value), plain_aspect),
        unwrap_or(
            builder,
            interface_call(
                builder,
                plain_aspect,
                "plain",
                aspect_of_type(builder, xx(builder), code_value_value_type(builder, argument_value), plain_aspect),
                builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", argument_value)),
            ),
            fail or fail_return(builder),
        ),
        unwrap_or(builder, read_reference(builder, argument_value), fail or fail_return(builder)),
    )


def ssa(builder, xx_, loc_, module, code_value):
    """The target's `host_ssa` on the code value `code_value`: its value as a fresh ssa value of the module `module`."""
    return host_call_record(
        builder, "host_ssa", entry("xx", xx_), entry("loc", loc_), entry("module", module), entry("cv", code_value)
    )


def arms_state(builder, *extra):
    """The arm state of an `if`/`match`/`try` hook (`arms_state`): whether every arm so far ended (`ended`), whether
    one yielded a value (`has`, its type `type`), whether one fell through without a value (`no_value`); `extra` fields
    are the target's."""
    return builder.let(
        "arms_state",
        builder.record(
            entry("ended", bool_true(builder)),
            entry("has", bool_false(builder)),
            entry("no_value", bool_false(builder)),
            entry("type", builder.option_type_lowered_none()),
            *extra,
        ),
    )


def arms_first_valued(builder, type_expression, *extra):
    """Statement: the first valued arm types the result (the compiler converted every valued arm to the landing's
    join before the hook ran, so all are of one type); the `extra` statements run then too (the arms' shared
    storage)."""
    return builder.if_only(
        builder.not_(builder.field(builder.use("arms_state"), "has")),
        builder.sequence(
            *extra,
            builder.module_builder.set(
                builder.field(builder.use("arms_state"), "type"), builder.option_type_lowered_some(type_expression)
            ),
            builder.module_builder.set(builder.field(builder.use("arms_state"), "has"), bool_true(builder)),
        ),
    )


def arms_branch(builder, code_value_name, valued, valued_statements, unvalued_statements, fallthrough_statements):
    """Statement: one arm's accounting over its result `code_value_name`: `valued_statements` when `valued` (the target
    emits the value into the result), else `unvalued_statements` (an arm falling through without a value marks
    `novalue`); an arm that does not end marks the arms as not all ended, after `fallthrough_statements`."""
    code_value = builder.use(code_value_name)
    return builder.sequence(
        builder.if_only(valued, builder.sequence(*valued_statements)),
        builder.if_only(
            builder.not_(valued),
            builder.sequence(
                *unvalued_statements,
                builder.if_only(
                    builder.not_(code_value_ended(builder, code_value)),
                    builder.module_builder.set(
                        builder.field(builder.use("arms_state"), "no_value"), bool_true(builder)
                    ),
                ),
            ),
        ),
        builder.if_only(
            builder.not_(code_value_ended(builder, code_value)),
            builder.sequence(
                *fallthrough_statements,
                builder.module_builder.set(builder.field(builder.use("arms_state"), "ended"), bool_false(builder)),
            ),
        ),
    )


def arms_no_else(builder):
    """Statement: without an else arm the arms fall through, so a valued arm leaves some arms without a value."""
    return builder.sequence(
        builder.module_builder.set(builder.field(builder.use("arms_state"), "ended"), bool_false(builder)),
        builder.if_only(
            builder.field(builder.use("arms_state"), "has"),
            builder.module_builder.set(builder.field(builder.use("arms_state"), "no_value"), bool_true(builder)),
        ),
    )


def arms_finish(builder, code, what):
    """Statements ending an arms hook: every arm ended (the hook's code ends control), no arm valued (no value),
    some but not all valued (the error, `what` naming the construct); otherwise the target yields the result.
    """
    return [
        builder.if_only(
            builder.field(builder.use("arms_state"), "ended"),
            return_method(
                builder, ok_code_value(builder, builder.call(builder.eval_builtin("code_value_control_ended"), code))
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("arms_state"), "has")),
            return_method(builder, ok_code_value(builder, code_value_no_value(builder, code))),
        ),
        builder.if_only(
            builder.field(builder.use("arms_state"), "no_value"),
            return_method(
                builder,
                error_code_value(builder, loc(builder), what + ": some branches yield a value and some do not"),
            ),
        ),
    ]


def tuple_elements_any(builder, label, code_value, bind, fail=None):
    """Host statements binding `bind` to the list of the element code-values of the tuple `code_value` (its record's
    parts keyed 0..n-1), else leaving the const function with the error `label` (`fail(message)`; the error result by
    default).
    """
    fail = fail or fail_return(builder)
    return [
        builder.let(bind + "_parts", tuple_parts(builder, xx(builder), loc(builder), code_value)),
        builder.if_only(builder.not_(builder.field(builder.use(bind + "_parts"), "is_some")), fail(label)),
        builder.let(bind, builder.list_new(builder.module_builder.types_code_value())),
        *parts_each(
            builder,
            fail,
            bind,
            lambda part: builder.foreach(
                builder.field(builder.use(bind + "_parts"), "value"),
                bind + "_element_result",
                part.block(
                    builder.push(
                        builder.use(bind), unwrap_or(builder, builder.use(bind + "_element_result"), part.fail)
                    )
                ),
            ),
        ),
    ]


def tuple_parts(builder, xx_, loc_, code_value):
    """Host expression: an option of the list of the parts of the code value `code_value` keyed 0..n-1 (eresults of code
    values, in key order); none when `code_value` has no record aspect or lacks one of those keys (the module function
    `tuple_parts`)."""
    function = module_function(
        builder,
        "tuple_parts",
        [
            ("xx", functools.partial(xx_type, builder)),
            ("loc", functools.partial(loc_type, builder)),
            ("argument", functools.partial(code_value_type, builder)),
        ],
        lambda: builder.call(
            builder.module_builder.types_option(), builder.list_type(eresult_code_value_type(builder))
        ),
        lambda: body(builder, builder.return_(_tuple_parts_value(builder))),
    )
    return module_function_call(builder, function, entry("xx", xx_), entry("loc", loc_), entry("argument", code_value))


def _tuple_parts_value(builder):
    """The module function `tuple_parts`'s result."""
    xx_ = xx(builder)
    loc_ = loc(builder)
    code_value = argument(builder, "argument")
    parts_list_type = builder.list_type(eresult_code_value_type(builder))
    return builder.module_builder.labeled(
        "__tuple_parts",
        builder.sequence(
            builder.let(
                "__tuple_parts_record_aspect",
                aspect_lookup(
                    builder, xx_, code_value_value_type(builder, code_value), aspect_interface(builder, "record")
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__tuple_parts_record_aspect"), "is_some")),
                builder.module_builder.return_to("__tuple_parts", builder.option_none(parts_list_type)),
            ),
            builder.let(
                "__tuple_parts_fields",
                interface_call(
                    builder,
                    aspect_interface(builder, "record"),
                    "take_fields",
                    builder.field(builder.use("__tuple_parts_record_aspect"), "value"),
                    builder.record(
                        entry("xx", xx_), entry("loc", loc_), entry("value", code_value_value(builder, code_value))
                    ),
                ),
            ),
            builder.let("__tuple_parts_list", builder.list_new(eresult_code_value_type(builder))),
            count_let(builder, "__tuple_parts_index"),
            builder.foreach(
                builder.use("__tuple_parts_fields"),
                "_",
                builder.sequence(
                    builder.let(
                        "__tuple_parts_key",
                        index_key(builder, builder.field(builder.use("__tuple_parts_index"), "value")),
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.call_method(
                                builder.use("__tuple_parts_fields"), "has", builder.use("__tuple_parts_key")
                            )
                        ),
                        builder.module_builder.return_to("__tuple_parts", builder.option_none(parts_list_type)),
                    ),
                    builder.push(
                        builder.use("__tuple_parts_list"),
                        builder.call_method(
                            builder.use("__tuple_parts_fields"), "get", builder.use("__tuple_parts_key")
                        ),
                    ),
                    builder.increment(builder.field(builder.use("__tuple_parts_index"), "value")),
                ),
            ),
            builder.module_builder.return_to(
                "__tuple_parts", builder.option_some(parts_list_type, builder.use("__tuple_parts_list"))
            ),
        ),
    )


def tuple_types(builder, xx_, type_):
    """Host expression: an option of the list of the part types of the type `type_` keyed 0..n-1 (in key order); none
    when `type_` has no record aspect or lacks one of those keys (the module function `tuple_types`)."""
    function = module_function(
        builder,
        "tuple_types",
        [("xx", functools.partial(xx_type, builder)), ("type", functools.partial(eval_type, builder))],
        lambda: builder.call(builder.module_builder.types_option(), builder.list_type(eval_type(builder))),
        lambda: body(builder, builder.return_(_tuple_types_value(builder))),
    )
    return module_function_call(builder, function, entry("xx", xx_), entry("type", type_))


def _tuple_types_value(builder):
    """The module function `tuple_types`'s result."""
    xx_ = xx(builder)
    type_ = argument(builder, "type")
    types_list_type = builder.list_type(eval_type(builder))
    return builder.module_builder.labeled(
        "__tuple_types",
        builder.sequence(
            builder.let(
                "__tuple_types_record_aspect", aspect_lookup(builder, xx_, type_, aspect_interface(builder, "record"))
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__tuple_types_record_aspect"), "is_some")),
                builder.module_builder.return_to("__tuple_types", builder.option_none(types_list_type)),
            ),
            builder.let(
                "__tuple_types_field_types",
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("__tuple_types_record_aspect"), "value"),
                ),
            ),
            builder.let("__tuple_types_list", builder.list_new(eval_type(builder))),
            count_let(builder, "__tuple_types_index"),
            builder.foreach(
                builder.use("__tuple_types_field_types"),
                "_",
                builder.sequence(
                    builder.let(
                        "__tuple_types_key",
                        index_key(builder, builder.field(builder.use("__tuple_types_index"), "value")),
                    ),
                    builder.if_only(
                        builder.not_(
                            builder.call_method(
                                builder.use("__tuple_types_field_types"), "has", builder.use("__tuple_types_key")
                            )
                        ),
                        builder.module_builder.return_to("__tuple_types", builder.option_none(types_list_type)),
                    ),
                    builder.push(
                        builder.use("__tuple_types_list"),
                        builder.call_method(
                            builder.use("__tuple_types_field_types"), "get", builder.use("__tuple_types_key")
                        ),
                    ),
                    builder.increment(builder.field(builder.use("__tuple_types_index"), "value")),
                ),
            ),
            builder.module_builder.return_to(
                "__tuple_types", builder.option_some(types_list_type, builder.use("__tuple_types_list"))
            ),
        ),
    )


def tuple_elements(builder, label, code_value, bind, count):
    """`tuple_elements_any` for a tuple of exactly `count` elements."""
    return tuple_elements_any(builder, label, code_value, bind) + [
        count_let(builder, bind + "_count"),
        count_loop(builder, bind + "_count", builder.use(bind)),
        builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use(bind + "_count"), "value"), builder.int_of(count))),
            return_method(builder, error_code_value(builder, loc(builder), label)),
        ),
    ]


def handle_methods(
    builder,
    out,
    object_name,
    interface,
    fields,
    methods,
    method_body,
    prelude=None,
    host=(),
    method_prelude=None,
):
    """The calls of the handle type `object_name`'s methods (`handle_type`), one `function` implementation per bound
    method type: `method_body(name)` is the staged operation over the handle's fields (host locals of the field names)
    and `self_v`, the handle value, or for the names in `host` a host expression yielding the staged code value itself;
    `prelude()` makes the host statements run first in every call, `method_prelude` maps a name to host statements
    run before its operation."""
    for name in methods:
        result = method_body(name) if name in host else staged_in(builder, method_body(name))
        out.append(
            builder.implement_interface(
                builder.use(method_object(object_name, name)),
                aspect_interface(builder, "function"),
                entry(
                    "call",
                    body(
                        builder,
                        builder.let("receiver", receiver_of(builder)),
                        *[
                            builder.let(
                                field_name,
                                aspect_call(
                                    builder, xx(builder), inner_field(builder, "handle_type"), interface, field_name
                                ),
                            )
                            for field_name, _ in fields
                        ],
                        *(() if prelude is None else prelude()),
                        *(method_prelude or {}).get(name, ()),
                        *call_result(builder, result),
                    ),
                ),
                entry("exception_type", builder.option_type_lowered_none()),
            )
        )


# ---- Helpers of the register target (llvm; the differing parts are parameters) ----

SIPHASH_CONSTANTS = [
    (0x736F6D65, 0x70736575),
    (0x646F7261, 0x6E646F6D),
    (0x6C796765, 0x6E657261),
    (0x74656462, 0x79746573),
]


def eresult_code_value_type(builder):
    return builder.call(builder.module_builder.types_eresult(), code_value_type(builder))


def eresult_string_type(builder):
    return builder.call(builder.module_builder.types_eresult(), string_type(builder))


def indexed(builder, list_, element_type, bind):
    """Statements binding `bind` to a map of the elements of `list_` (of `element_type`) by their index as a string."""
    return [
        builder.let(bind, builder.map_new(string_type(builder), element_type)),
        count_let(builder, bind + "_count"),
        builder.foreach(
            list_,
            bind + "_element",
            builder.sequence(
                builder.call_method(
                    builder.use(bind),
                    "put",
                    builder.tuple(
                        to_string(builder, builder.field(builder.use(bind + "_count"), "value")),
                        builder.use(bind + "_element"),
                    ),
                ),
                builder.increment(builder.field(builder.use(bind + "_count"), "value")),
            ),
        ),
    ]


def zip_lists(builder, list_a, list_b, value_a, value_b, element_type, *body_expression):
    """Iterates `list_a` and `list_b` (of `element_type` elements) in step: `value_a` and `value_b` are the elements at
    the same index (lists have no index access, so the second list is keyed by position first)."""
    return builder.sequence(
        builder.let("zip_second_by_index", builder.map_new(string_type(builder), element_type)),
        builder.let("zip_second_index", builder.record(builder.entry("value", builder.int_of(0)))),
        builder.foreach(
            list_b,
            "zip_second_element",
            builder.sequence(
                builder.call_method(
                    builder.use("zip_second_by_index"),
                    "put",
                    builder.tuple(
                        to_string(builder, builder.field(builder.use("zip_second_index"), "value")),
                        builder.use("zip_second_element"),
                    ),
                ),
                builder.increment(builder.field(builder.use("zip_second_index"), "value")),
            ),
        ),
        builder.let("zip_first_index", builder.record(builder.entry("value", builder.int_of(0)))),
        builder.foreach(
            list_a,
            value_a,
            builder.sequence(
                builder.let(
                    value_b,
                    builder.call_method(
                        builder.use("zip_second_by_index"),
                        "get",
                        to_string(builder, builder.field(builder.use("zip_first_index"), "value")),
                    ),
                ),
                *body_expression,
                builder.increment(builder.field(builder.use("zip_first_index"), "value")),
            ),
        ),
    )


def mapped(builder, label, element_type, items, var, function):
    """Host expression: a new list of `element_type`, `items` each through `function` (over the bound `var`)."""
    accumulator = "__" + label
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            builder.let(accumulator, builder.list_new(element_type)),
            builder.foreach(items, var, push(builder, builder.use(accumulator), function(builder.use(var)))),
            builder.module_builder.return_to(label, builder.use(accumulator)),
        ),
    )


def reversed_codes(builder, codes):
    """Statements binding `reversed_codes` to the codes `codes` (a list) last first."""
    return [
        *indexed(builder, codes, code_type(builder), "codes_by_index"),
        builder.let("reversed_codes", builder.list_new(code_type(builder))),
        builder.let(
            "reverse_index",
            builder.record(builder.entry("value", builder.field(builder.use("codes_by_index_count"), "value"))),
        ),
        builder.foreach(
            codes,
            "_",
            builder.sequence(
                builder.module_builder.set(
                    builder.field(builder.use("reverse_index"), "value"),
                    builder.module_builder.operator_sub(
                        builder.field(builder.use("reverse_index"), "value"), builder.int_of(1)
                    ),
                ),
                push(
                    builder,
                    builder.use("reversed_codes"),
                    builder.call_method(
                        builder.use("codes_by_index"),
                        "get",
                        to_string(builder, builder.field(builder.use("reverse_index"), "value")),
                    ),
                ),
            ),
        ),
    ]


def index_key(builder, i):
    return builder.call(builder.eval_builtin("constkey_int"), i)


def parts_new(builder):
    return builder.map_new(builder.module_builder.types_constkey(), eresult_code_value_type(builder))


def append_code(builder, out, code):
    return host_call_record(builder, "host_append", builder.entry("out", out), builder.entry("code", code))


def retag_code_value(builder, code_value, type_, module):
    return ok_code_value(
        builder,
        host_call_record(
            builder,
            "host_retag",
            builder.entry("loc", loc(builder)),
            builder.entry("module", module),
            builder.entry("cv", code_value),
            builder.entry("type", type_),
        ),
    )


def host_operator_code_value(builder, host_function, module, *fields):
    """The host function `host_function` over the module `module` and `fields` (with `xx` and `loc`), as an operation's
    body: its code value, its captured errors raised."""
    return as_eresult(
        builder,
        host_call_record(
            builder,
            host_function,
            builder.entry("xx", xx(builder)),
            builder.entry("loc", loc(builder)),
            builder.entry("module", module),
            *fields,
        ),
        code_value_type(builder),
    )


def function_definition_fields(builder, module, name, parameters, type_, body_expression):
    """The fields of a target's function definition const function (`internal_function` and its kin): the module
    `module`, the name, the parameter names `parameters`, the function type `type_` and the body `body_expression`,
    staged."""
    return [
        builder.entry("module", module),
        builder.entry("name", builder.string(name)),
        builder.entry("parameters", builder.tuple(*[builder.string(parameter_name) for parameter_name in parameters])),
        builder.entry("type", type_),
        builder.entry("body", builder.stage(body_expression)),
    ]


IntSpec = namedtuple("IntSpec", ["name", "bits", "signed", "min", "max"])

# The integer types of the register target (llvm): name, width, signedness and range.
INT_SPECS = [
    IntSpec("i1", 1, False, 0, 1),
    IntSpec("i8", 8, True, -128, 127),
    IntSpec("i16", 16, True, -32768, 32767),
    IntSpec("i32", 32, True, -2147483648.0, 2147483647.0),
    IntSpec("i64", 64, True, -9223372036854775808.0, 9223372036854775807.0),
    IntSpec("u8", 8, False, 0, 255),
    IntSpec("u16", 16, False, 0, 65535),
    IntSpec("u32", 32, False, 0, 4294967295.0),
    IntSpec("u64", 64, False, 0, 18446744073709551615.0),
]


def int_spec(name):
    """The integer type `name` of `INT_SPECS`."""
    for spec in INT_SPECS:
        if spec.name == name:
            return spec
    raise ValueError("no int type " + name)


def int_fields(builder, spec, bits):
    """The fields of an integer type object for `spec` (an `IntSpec`), its width the expression `bits`."""
    return [
        entry("bits", bits),
        entry("signed", builder.boolean(spec.signed)),
        entry("min", builder.number(spec.min)),
        entry("max", builder.number(spec.max)),
    ]


def int_type_object(builder, object_name, name):
    """The target's integer type object `object_name` for the integer type `name` of `INT_SPECS`."""
    spec = int_spec(name)
    return construct(builder, object_name, *int_fields(builder, spec, number(builder, spec.bits)))


def int_is_bool(builder):
    """Whether the integer type in a type body (`inner`) is the 1-bit one: the target's bool (what comparisons
    yield and `if` reads), a kind of its own, not an integer for conversions."""
    return builder.equal(inner_field(builder, "bits"), number(builder, 1))


def int_can_cast_from(builder, int_interface, type_interface):
    """The `can_cast_from` of a register target's integer type (`int_interface`: its integer aspect, `type_interface`:
    its target type aspect): itself; a constant of its kind (a bool constant to the bool, a number constant to the
    others); or another integer type itself (not a wrapper reading as one, nor the bool) whose range fits.
    """
    from_type = source_type(builder)
    return or_bool(
        builder,
        is_equal(builder, xx(builder), outer(builder), from_type),
        builder.if_else(
            int_is_bool(builder),
            has_aspect_type(builder, xx(builder), from_type, builder.module_builder.eval_aspect_bool_const()),
            or_bool(
                builder,
                is_const(builder, xx(builder), from_type),
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), from_type, int_interface),
                    and_bool(
                        builder,
                        builder.not_(
                            builder.equal(
                                aspect_call(builder, xx(builder), from_type, int_interface, "bits"), number(builder, 1)
                            )
                        ),
                        and_bool(
                            builder,
                            is_equal(
                                builder,
                                xx(builder),
                                from_type,
                                aspect_call(builder, xx(builder), from_type, type_interface, "ssa"),
                            ),
                            and_bool(
                                builder,
                                builder.module_builder.operator_ge(
                                    aspect_call(builder, xx(builder), from_type, int_interface, "min"),
                                    inner_field(builder, "min"),
                                ),
                                builder.module_builder.operator_le(
                                    aspect_call(builder, xx(builder), from_type, int_interface, "max"),
                                    inner_field(builder, "max"),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )


def int_cast_from_const(builder, from_type, literal):
    """The `cast_from` statements of a register target's integer type for a constant source of type `from_type` (the
    kinds `int_can_cast_from` accepts): a bool constant to the bool, a number constant (integral, in range) to the
    others, each the type's literal `literal(builder, type, text)`."""
    code_value = argument(builder, "cv")
    return [
        builder.if_only(
            int_is_bool(builder),
            return_method(
                builder,
                ok_code_value(
                    builder,
                    code_value_of(
                        builder,
                        code_value_code(builder, code_value),
                        literal(
                            builder,
                            outer(builder),
                            builder.if_else(
                                interface_call(
                                    builder,
                                    builder.module_builder.eval_aspect_bool_const(),
                                    "get",
                                    aspect_of_type(
                                        builder, xx(builder), from_type, builder.module_builder.eval_aspect_bool_const()
                                    ),
                                    code_value_value(builder, code_value),
                                ),
                                builder.string_constant("1"),
                                builder.string_constant("0"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        builder.if_only(
            is_const(builder, xx(builder), from_type),
            builder.sequence(
                builder.let(
                    "literal_double",
                    builder.call(
                        builder.eval_builtin("const_numeric_to_double"),
                        builder.record(
                            builder.entry("xx", xx(builder)),
                            builder.entry("value", code_value_value(builder, code_value)),
                        ),
                    ),
                ),
                builder.let(
                    "literal_long",
                    builder.call_method(builder.use("literal_double"), "trunc", builder.module_builder.types_long()),
                ),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.call_method(builder.use("literal_long"), "to_float", builder.types_double()),
                            builder.use("literal_double"),
                        )
                    ),
                    return_method(builder, error_code_value(builder, loc(builder), "integer literal is not integral")),
                ),
                builder.if_only(
                    or_bool(
                        builder,
                        builder.module_builder.operator_lt(builder.use("literal_double"), inner_field(builder, "min")),
                        builder.module_builder.operator_gt(builder.use("literal_double"), inner_field(builder, "max")),
                    ),
                    return_method(builder, error_code_value(builder, loc(builder), "integer literal out of range")),
                ),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, code_value),
                            literal(builder, outer(builder), to_string(builder, builder.use("literal_long"))),
                        ),
                    ),
                ),
            ),
        ),
    ]


def composite_type(builder, tuple_object, name_object, elements, keys, held, named=None, implemented=None):
    """A register target's composite type object `tuple_object`; `named` (an option of `name_object`, the declared
    record name type) and `implemented` (whether the fields are given) default to an anonymous, complete one.
    """
    return construct(
        builder,
        tuple_object,
        entry("elements", elements),
        entry("keys", keys),
        entry("held", held),
        entry("named", named if named is not None else builder.option_none(lowered_object_type(builder, name_object))),
        entry("impl", implemented if implemented is not None else builder.boolean(True)),
    )


def function_const_type(builder, library, parameters, return_type_name):
    """`library.function({parameters, return_type})` at the module level: the function type over the type bindings named
    `parameters` and `return_type_name`, for the target binding `library`."""
    return builder.call(
        builder.field(builder.use(library), "function"),
        builder.record(
            entry("parameters", builder.tuple(*[builder.use(parameter_name) for parameter_name in parameters])),
            entry("return_type", builder.use(return_type_name)),
        ),
    )


def header_cell(builder, header, index, slot_type, depth, cast_depth=None):
    """Cell `index` of the header at the pointer `header` (a `pointer_void`), read through the pointer type bound as
    `slot_type` (`pi32` for an i32 cell, `ppv` for a pointer slot); the pointer types are host locals `depth` stages up,
    as is `pointer_cast` (or `cast_depth` up when it is bound elsewhere)."""
    cast_depth = depth if cast_depth is None else cast_depth
    return pointer_at(
        builder,
        convert(
            builder,
            lower_times(builder, builder.use("pointer_cast"), cast_depth),
            builder.module_builder.as_(header, lower_times(builder, builder.use("pointer_void"), depth)),
            lower_times(builder, builder.use(slot_type), depth),
        ),
        builder.number(index),
    )


def library_function_implementation(builder, out, library, name, body_expression):
    """The function dependency bound as `name` given its body (`library.function_implementation`, `library` the target
    binding as an expression): the result of `body_expression` is returned; rebound as `name`."""
    out.append(
        builder.let(
            name,
            builder.call(
                builder.field(library, "function_implementation"),
                builder.record(
                    entry("dependency", builder.use(name)),
                    entry("body", builder.stage(builder.sequence(builder.return_(body_expression)))),
                ),
            ),
        )
    )


def library_function_type(builder, library, parameters, return_type_name):
    """The function type `<library>.function({parameters, return_type})` at module level over type bindings:
    `parameters` their names, `return_type` the result's."""
    return builder.call(
        builder.field(builder.use(library), "function"),
        builder.record(
            entry("parameters", builder.tuple(*[builder.use(parameter_name) for parameter_name in parameters])),
            entry("return_type", builder.use(return_type_name)),
        ),
    )


def library_dependency(builder, out, library, factory, name, parameters, type_, body_expression):
    """A dependency `name` (bound in `out`) made by the target binding `library`'s `factory` (`function_dependency`,
    `coroutine_dependency`; `library` a module-level value): its parameters' names, its type `type_` (an expression) and
    its body (an expression, staged here)."""
    out.append(
        builder.let(
            name,
            builder.call(
                builder.field(builder.use(library), factory),
                builder.record(
                    entry("name", builder.string(name)),
                    entry(
                        "parameters", builder.tuple(*[builder.string(parameter_name) for parameter_name in parameters])
                    ),
                    entry("type", type_),
                    entry("body", builder.stage(body_expression)),
                ),
            ),
        )
    )


def library_function_dependency(builder, out, library, name, parameters, type_, body_expression):
    """A function dependency (`library_dependency` over `function_dependency`)."""
    library_dependency(builder, out, library, "function_dependency", name, parameters, type_, body_expression)


def library_coroutine_dependency(builder, out, library, name, parameters, type_, body_expression):
    """A coroutine dependency (`library_dependency` over `coroutine_dependency`)."""
    library_dependency(builder, out, library, "coroutine_dependency", name, parameters, type_, body_expression)


def const_function_library_module(builder, top, label, name, body_function, setup_library):
    """The tail of a module whose one constant function `name` (`label` its qualified name) makes a library over its
    argument, the protocol setup of the module `setup_library` (re-exported as `setup`): the definition set, the
    function declared and implemented over `body_function(builder)` (the body's host statements, binding the members it
    yields: llvm types, dependencies and coroutines, whose misuse is thrown to module-level code, so the function
    declares the module-level exception type; the record of the members, lowered, is its result), the module's
    record `{setup, <name>}`."""
    top.append(builder.let("definer", builder.define()))
    top.append(builder.option_type_let())
    top.append(
        builder.let(
            name + "_definition", builder.call_method(builder.use("definer"), "const_func", builder.string(label))
        )
    )
    out, members = body_function(builder)
    top.append(
        builder.call_method(
            builder.use(name + "_definition"),
            "impl",
            builder.record(
                entry(
                    "impl_body",
                    builder.stage(
                        body(
                            builder,
                            *out,
                            return_method(
                                builder,
                                ok_code_value(
                                    builder,
                                    unwrap_code_value_method(
                                        builder,
                                        const_eval_in(
                                            builder,
                                            xx(builder),
                                            loc(builder),
                                            builder.stage(
                                                builder.lower(
                                                    builder.record(
                                                        *[entry(member, builder.use(member)) for member in members]
                                                    )
                                                )
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
                entry("exception_type", builder.option_type_some(errors_type(builder))),
                entry("description", builder.option_none(builder.module_builder.types_string())),
            ),
        )
    )
    top.append(builder.finish(builder.use("definer")))
    top.append(
        builder.return_(
            builder.record(
                entry("setup", builder.field(builder.use(setup_library), "setup")),
                entry(name, builder.field(builder.use(name + "_definition"), "func")),
            )
        )
    )


def composite_parts(builder, code_value, kind):
    """The parts of the code value `code_value`, known to be a `kind` ("record": the map of field key, a constkey, to
    code value; a tuple's are keyed 0..n-1)."""
    assert kind == "record", kind
    return interface_call(
        builder,
        aspect_interface(builder, "record"),
        "take_fields",
        aspect_of_type(
            builder, xx(builder), code_value_value_type(builder, code_value), aspect_interface(builder, "record")
        ),
        builder.record(
            entry("xx", xx(builder)), entry("loc", loc(builder)), entry("value", code_value_value(builder, code_value))
        ),
    )


def loaded_as(builder, base_type, code_value, make):
    """Host expression: the code value `code_value` cast to the type `base_type` (a global's reference cast to its base
    loads it; a plain value is itself), then `make(value)`."""
    return builder.module_builder.labeled(
        "__loaded",
        builder.sequence(
            builder.let("__loaded_base_type", base_type),
            builder.let(
                "__loaded_value",
                unwrap_code_value_method(
                    builder,
                    cast_value(builder, xx(builder), loc(builder), builder.use("__loaded_base_type"), code_value),
                ),
            ),
            builder.module_builder.return_to("__loaded", make(builder.use("__loaded_value"))),
        ),
    )


def host_set_whole(builder, module):
    """The set aspect's result storing the value whole into the target (the target's `host_set`, `module` its
    module)."""
    return as_eresult(
        builder,
        host_call_record(
            builder,
            "host_set",
            builder.entry("xx", xx(builder)),
            builder.entry("loc", loc(builder)),
            builder.entry("module", module),
            builder.entry("type", outer(builder)),
            builder.entry("self", argument(builder, "target")),
            builder.entry("value", argument(builder, "value")),
        ),
        code_value_type(builder),
    )


def set_implementation(builder, out, object_name, module):
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_set(),
            builder.entry(
                "set",
                builder.method_body(
                    "method_set_whole", lambda: body(builder, builder.return_(host_set_whole(builder, module)))
                ),
            ),
        )
    )


def reference_value_implementation(builder, out, object_name, slot, label, is_place, kept, slot_where):
    """The compiler's reference aspect (`eval.aspect_reference`) for the type `object_name` of a target with the value
    model (docs/borrows-per-target-2026-11-20.md: reference semantics for objects, value semantics for what sits in a
    slot): a reference to an `object_name` place is the place's value (`ref_type` is `object_name` itself; the aspect's
    `is_place` is the predicate `is_place(cv)`; `make` the code value `cv` as it is: a value that is not a place,
    `is_place(cv)` false (a literal, a computed temporary), is the error; `read` the value). `write` reaches the place
    while the reference is still the place (the type's own set aspect); through a kept reference it is refused.
    `materialize` keeps the reference as `kept()` (an eresult(code value): the value, no longer the place): a shared
    reference, and a mutable one to an object reference (`slot` False); a mutable one to a slot value (`slot` True) is
    refused: kept, it would be an independent copy. `label` names the target in errors, `slot_where` where its slot
    values live."""
    types_code = builder.module_builder.types_code()

    def not_place():
        return builder.not_(is_place(argument(builder, "cv")))

    def kept_body():
        return body(builder, builder.return_(kept()))

    if slot:
        materialize = body(
            builder,
            builder.if_only(
                builder.field(
                    reinterpret_option(
                        builder,
                        argument(builder, "kind"),
                        builder.module_builder.types_reference_kind_mut(),
                        "__mutable_kind",
                    ),
                    "is_some",
                ),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string(label + ": cannot keep a mutable reference to a "),
                            type_description(builder, outer(builder)),
                            builder.string(
                                " place: the value lives in its " + slot_where + ", a kept reference would be an"
                            ),
                            builder.string(" independent copy"),
                        ),
                    ),
                ),
            ),
            builder.return_(kept_body()),
        )
    else:
        materialize = kept_body()
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_reference(),
            entry("ref_type", outer(builder)),
            entry("is_place", is_place(argument(builder, "cv"))),
            entry(
                "make",
                builder.if_else(
                    not_place(),
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string(label + ": a temporary "),
                            type_description(builder, outer(builder)),
                            builder.string(" is not a place: it cannot be referenced"),
                        ),
                    ),
                    ok_code_value(builder, argument(builder, "cv")),
                ),
            ),
            entry("read", ok_code_value(builder, argument(builder, "cv"))),
            entry(
                "write",
                body(
                    builder,
                    builder.if_only(
                        not_place(),
                        return_method(
                            builder,
                            builder.eresult_error(
                                types_code,
                                loc(builder),
                                builder.concatenate(
                                    builder.string(label + ": cannot replace a "),
                                    type_description(builder, outer(builder)),
                                    builder.string(" place through a kept reference"),
                                ),
                            ),
                        ),
                    ),
                    builder.let(
                        "__set_result",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_set(),
                                "set",
                                builder.field(
                                    aspect_lookup(
                                        builder, xx(builder), outer(builder), builder.module_builder.eval_aspect_set()
                                    ),
                                    "value",
                                ),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("target", argument(builder, "cv")),
                                    entry("value", argument(builder, "value")),
                                ),
                            ),
                            types_code,
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(types_code, code_value_code(builder, builder.use("__set_result")))
                    ),
                ),
            ),
            entry("materialize", materialize),
        )
    )


def bind_implementation(builder, out, object_name, module, binding):
    """The bind aspect storing the value into a fresh slot (`host_store_new`): `module(result_type)` is the target's
    module expression for a method whose result holds `result_type`, `binding(stored_code_value)` the target's binding
    object over the stored code value `stored_code_value` (a variable reference)."""
    bind_result_type = builder.module_builder.types_bind_result()
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_bind(),
            builder.entry(
                "bind",
                builder.method_body(
                    "method_bind_store_new",
                    lambda: body(
                        builder,
                        builder.let(
                            "stored_code_value",
                            unwrap_method(
                                builder,
                                as_eresult(
                                    builder,
                                    host_call_record(
                                        builder,
                                        "host_store_new",
                                        builder.entry("xx", xx(builder)),
                                        builder.entry("loc", loc(builder)),
                                        builder.entry("module", module(bind_result_type)),
                                        builder.entry("cv", argument(builder, "cv")),
                                    ),
                                    code_value_type(builder),
                                ),
                                bind_result_type,
                            ),
                        ),
                        builder.return_(
                            builder.eresult_ok(
                                bind_result_type,
                                builder.call(
                                    builder.module_builder.eval_bind_result(),
                                    builder.record(
                                        builder.entry(
                                            "code", code_value_code(builder, builder.use("stored_code_value"))
                                        ),
                                        builder.entry("binding", binding(builder.use("stored_code_value"))),
                                    ),
                                ),
                            )
                        ),
                    ),
                ),
            ),
        )
    )


def binding_implementation(builder, out, object_name, use_body, drop_body):
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_binding(),
            builder.entry("use", use_body),
            builder.entry("drop", drop_body),
            builder.entry("fork", outer(builder)),
            builder.entry("merge", builder.eresult_ok(builder.module_builder.eval_binding(), outer(builder))),
        )
    )


def drop_reversed(builder, xx_, loc_, code_values):
    """Statements appending to `out` the drops of the values `code_values` (code values whose code has run), last first,
    for those whose type has the drop aspect; every drop is made, and the errors of all failing ones leave the
    enclosing failing host function or `as_eresult` together."""
    return [
        *indexed(builder, code_values, code_value_type(builder), "drops_by_index"),
        gather_let(builder, "drop_error_collector"),
        builder.let(
            "drop_index",
            builder.record(builder.entry("value", builder.field(builder.use("drops_by_index_count"), "value"))),
        ),
        builder.foreach(
            code_values,
            "_",
            builder.sequence(
                builder.module_builder.set(
                    builder.field(builder.use("drop_index"), "value"),
                    builder.module_builder.operator_sub(
                        builder.field(builder.use("drop_index"), "value"), builder.int_of(1)
                    ),
                ),
                builder.let(
                    "dropped_value",
                    builder.call_method(
                        builder.use("drops_by_index"),
                        "get",
                        to_string(builder, builder.field(builder.use("drop_index"), "value")),
                    ),
                ),
                builder.if_only(
                    builder.field(
                        aspect_lookup(
                            builder,
                            xx_,
                            code_value_value_type(builder, builder.use("dropped_value")),
                            drop_aspect(builder),
                        ),
                        "is_some",
                    ),
                    builder.match_eresult(
                        builder.call(
                            builder.module_builder.eval_drop_value(),
                            builder.record(
                                builder.entry("xx", xx_),
                                builder.entry("loc", loc_),
                                builder.entry(
                                    "cv",
                                    code_value_of(
                                        builder,
                                        code_none(builder, loc_),
                                        code_value_value(builder, builder.use("dropped_value")),
                                    ),
                                ),
                            ),
                        ),
                        "__drop_result",
                        append_code(builder, builder.use("out"), builder.use("__drop_result")),
                        builder.foreach(
                            builder.use("__drop_result"),
                            "__error",
                            builder.push(builder.use("drop_error_collector"), builder.use("__error")),
                        ),
                    ),
                ),
            ),
        ),
        builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use("drop_error_collector"), "len"), builder.int_of(0))),
            fail_errors(builder, builder.use("drop_error_collector")),
        ),
    ]


def any_element_drops(builder):
    """Inside a composite type's method: whether a component type of the tuple has the drop aspect (in the type's
    own aspect dispatch)."""
    return builder.module_builder.labeled(
        "any_element_drops",
        builder.sequence(
            builder.foreach(
                inner_field(builder, "elements"),
                "element_type",
                builder.if_only(
                    builder.field(
                        aspect_lookup(
                            builder,
                            builder.field(builder.use("arg"), "xx"),
                            builder.use("element_type"),
                            drop_aspect(builder),
                        ),
                        "is_some",
                    ),
                    builder.module_builder.return_to(
                        "any_element_drops", builder.module_builder.as_(builder.boolean(True), bool_type(builder))
                    ),
                ),
            ),
            builder.module_builder.return_to(
                "any_element_drops", builder.module_builder.as_(builder.boolean(False), bool_type(builder))
            ),
        ),
    )


def composite_exits(builder):
    """`eval.target`'s `record`: a literal with a target value among its parts is the target's composite (the other
    parts held in its type); one with none stays the host record."""

    def compose(parts):
        return [
            builder.let(
                "composed",
                host_call_record(
                    builder,
                    "host_compose",
                    builder.entry("xx", xx(builder)),
                    builder.entry("loc", loc(builder)),
                    builder.entry("module", inner_field(builder, "module")),
                    builder.entry("code", argument(builder, "code")),
                    builder.entry("parts", parts),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("composed"), "is_some"),
                return_method(builder, builder.field(builder.use("composed"), "value")),
            ),
            builder.return_(record_host(builder)),
        ]

    return [
        builder.entry(
            "record",
            body(
                builder,
                *compose(argument(builder, "fields")),
            ),
        ),
    ]


def if_hook(builder, arms_body):
    """The `if` hook over the target's `arms_body`."""
    return arms_body(
        builder,
        [],
        argument(builder, "conditions"),
        bool_false(builder),
        lambda branch: [
            builder.let("arm_condition", builder.field(builder.use(branch), "condition")),
            builder.let("arm_body", builder.field(builder.use(branch), "body")),
        ],
        builder.field(argument(builder, "else"), "is_some"),
        lambda: [builder.let("arm_body", builder.field(argument(builder, "else"), "value"))],
    )


def match_hook(builder, arms_body):
    """`match` over the target's `arms_body`: the base value's code runs once, then each case's test (an i1 code
    value from the type's `eval.aspect_union`) guards its body, which already binds the payload. The else arm is the
    fallback or, without one, the last case (the match is exhaustive, so it needs no test).
    """
    base = builder.use("base")
    fallback_is_some = builder.field(argument(builder, "fallback"), "is_some")
    prologue = [
        builder.let("base", argument(builder, "base")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, base)),
            return_method(builder, error_code_value(builder, loc(builder), "match: the value has no value")),
        ),
        append_code(builder, builder.use("out"), code_value_code(builder, base)),
        # The else arm's body: the fallback's, or the last case's.
        builder.let("else_body", builder.map_new(string_type(builder), builder.module_builder.types_code_value())),
        count_let(builder, "case_count"),
        count_loop(builder, "case_count", argument(builder, "cases")),
        builder.let("case_index", builder.record(builder.entry("value", builder.int_of(0)))),
        builder.foreach(
            argument(builder, "cases"),
            "match_case",
            builder.sequence(
                builder.increment(builder.field(builder.use("case_index"), "value")),
                builder.if_only(
                    and_bool(
                        builder,
                        builder.not_(fallback_is_some),
                        builder.equal(
                            builder.field(builder.use("case_index"), "value"),
                            builder.field(builder.use("case_count"), "value"),
                        ),
                    ),
                    builder.call_method(
                        builder.use("else_body"),
                        "put",
                        builder.tuple(builder.string("else"), builder.field(builder.use("match_case"), "body")),
                    ),
                ),
            ),
        ),
        builder.if_only(
            fallback_is_some,
            builder.call_method(
                builder.use("else_body"),
                "put",
                builder.tuple(builder.string("else"), builder.field(argument(builder, "fallback"), "value")),
            ),
        ),
    ]
    return arms_body(
        builder,
        prologue,
        argument(builder, "cases"),
        builder.not_(fallback_is_some),
        lambda branch: [
            builder.let("arm_condition", builder.field(builder.use(branch), "test")),
            builder.let("arm_body", builder.field(builder.use(branch), "body")),
        ],
        builder.not_(bool_false(builder)),
        lambda: [builder.let("arm_body", builder.call_method(builder.use("else_body"), "get", builder.string("else")))],
    )


def value_aspects(builder, out, object_name, size_expression, hash_stage, zero_text, constant):
    """Implements values.atz's `size_aspect`, `equal_aspect`, `zero_aspect` (the constant `zero_text`, a text expression
    when given: `constant(builder, type, text)` is the target's constant value) and (when `hash_stage` is given)
    `hash_aspect` for a type object: eq stages the type's own `==`; hash stages a 32-bit hash of the value `cv`."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "size_aspect"),
            builder.entry("size", size_expression),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "alignment_aspect"),
            builder.entry("alignment", size_expression),
        )
    )
    if zero_text is not None:
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                builder.field(builder.use("values"), "zero_aspect"),
                builder.entry(
                    "zero",
                    ok_code_value(
                        builder,
                        code_value_of(
                            builder,
                            code_none(builder, argument(builder, "loc")),
                            constant(builder, outer(builder), zero_text),
                        ),
                    ),
                ),
            )
        )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "equal_aspect"),
            builder.entry(
                "equal",
                const_eval_in(
                    builder,
                    argument(builder, "xx"),
                    argument(builder, "loc"),
                    builder.stage(
                        builder.equal(
                            graft(builder, argument(builder, "left")), graft(builder, argument(builder, "right"))
                        )
                    ),
                ),
            ),
        )
    )
    if hash_stage is not None:
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                builder.field(builder.use("values"), "hash_aspect"),
                builder.entry("hash", hash_stage),
            )
        )


# values.atz's thread aspects (`send`, `sync`, `detach`: each answered by an eresult of `()`, an error refusing).
THREAD_ASPECTS = ["send", "sync", "detach"]


def thread_yes(builder):
    """A thread aspect's answer accepting the value."""
    return builder.eresult_ok(builder.tuple(), builder.tuple())


def thread_no(builder, type_, reason):
    """A thread aspect's answer refusing the value of type `type_`: the error at the asking location, `reason` (a text
    expression) after the type."""
    return builder.eresult_error(
        builder.tuple(),
        argument(builder, "loc"),
        builder.concatenate(type_description(builder, type_), builder.string(": "), reason),
    )


def thread_aspects(builder, out, object_name, send=None, sync=None, detach=None):
    """Implements values.atz's thread aspects for the type object `object_name`: each of `send`, `sync` and `detach` is
    None (the value may) or the reason it may not (a text expression, after the type's description); `object_name`'s
    dispatch must name the three ids (`thread_ids`)."""
    for name, reason in [("send", send), ("sync", sync), ("detach", detach)]:
        answer = thread_yes(builder) if reason is None else thread_no(builder, outer(builder), reason)
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                builder.field(builder.use("values"), name + "_interface"),
                builder.entry(name, answer),
            )
        )


def thread_ids(builder):
    """The three thread aspect ids, lowered from the module's `values` binding, for a dispatch list."""
    return [builder.lower(builder.field(builder.use("values"), name + "_id")) for name in THREAD_ASPECTS]


def siphash_i64(builder, value):
    return builder.module_builder.as_(builder.number(value), builder.lower(builder.use("siphash_i64")))


def siphash_constant(builder, high, low):
    """A 64-bit constant from two 32-bit halves (host numbers are doubles)."""
    return builder.module_builder.operator_or(
        builder.module_builder.operator_shl(siphash_i64(builder, high), builder.number(32)), siphash_i64(builder, low)
    )


def siphash_rotate_left(builder, value, bits):
    return builder.module_builder.operator_or(
        builder.module_builder.operator_shl(value, builder.number(bits)),
        builder.module_builder.operator_ushr(value, builder.number(64 - bits)),
    )


def siphash_round(builder):
    state = [builder.use("v0"), builder.use("v1"), builder.use("v2"), builder.use("v3")]
    add, xor = builder.module_builder.operator_add, builder.module_builder.operator_xor

    def assign(i, expression):
        return builder.module_builder.set(state[i], expression)

    return [
        assign(0, add(state[0], state[1])),
        assign(1, siphash_rotate_left(builder, state[1], 13)),
        assign(1, xor(state[1], state[0])),
        assign(0, siphash_rotate_left(builder, state[0], 32)),
        assign(2, add(state[2], state[3])),
        assign(3, siphash_rotate_left(builder, state[3], 16)),
        assign(3, xor(state[3], state[2])),
        assign(0, add(state[0], state[3])),
        assign(3, siphash_rotate_left(builder, state[3], 21)),
        assign(3, xor(state[3], state[0])),
        assign(2, add(state[2], state[1])),
        assign(1, siphash_rotate_left(builder, state[1], 17)),
        assign(1, xor(state[1], state[2])),
        assign(2, siphash_rotate_left(builder, state[2], 32)),
    ]


def siphash_body(builder):
    """siphash13_u64(m, k0, k1) -> i32: SipHash-1-3 of the 8-byte message `m`, low 32 bits of the 64-bit result."""
    xor = builder.module_builder.operator_xor
    return builder.module_builder.labeled(
        "siphash",
        builder.sequence(
            builder.let("v0", xor(builder.use("k0"), siphash_constant(builder, *SIPHASH_CONSTANTS[0]))),
            builder.let("v1", xor(builder.use("k1"), siphash_constant(builder, *SIPHASH_CONSTANTS[1]))),
            builder.let("v2", xor(builder.use("k0"), siphash_constant(builder, *SIPHASH_CONSTANTS[2]))),
            builder.let("v3", xor(builder.use("k1"), siphash_constant(builder, *SIPHASH_CONSTANTS[3]))),
            builder.module_builder.set(builder.use("v3"), xor(builder.use("v3"), builder.use("m"))),
            *siphash_round(builder),
            builder.module_builder.set(builder.use("v0"), xor(builder.use("v0"), builder.use("m"))),
            builder.let("b", siphash_constant(builder, 0x08000000, 0)),
            builder.module_builder.set(builder.use("v3"), xor(builder.use("v3"), builder.use("b"))),
            *siphash_round(builder),
            builder.module_builder.set(builder.use("v0"), xor(builder.use("v0"), builder.use("b"))),
            builder.module_builder.set(builder.use("v2"), xor(builder.use("v2"), siphash_i64(builder, 255))),
            *siphash_round(builder),
            *siphash_round(builder),
            *siphash_round(builder),
            builder.module_builder.return_to(
                "siphash",
                builder.call(
                    builder.field(
                        xor(xor(builder.use("v0"), builder.use("v1")), xor(builder.use("v2"), builder.use("v3"))),
                        "wrap",
                    ),
                    builder.lower(builder.use("sh_i32")),
                ),
            ),
        ),
    )


SIPHASH_NAME = "siphash13_u64"
SIPHASH_PARAMETERS = ["m", "k0", "k1"]


# ---- Relocatable functions: what the llvm and js builders share (docs/relocatable-functions.md) ----


def object_value(builder, object_type_name, object_name):
    """The object `object_name` of the object type `object_type_name` as an `eval.value` (a constant object value): a
    record field that refers to an object type defined after the record (a unit's needs, a cell's unit; the unit, needs
    and cell types form a cycle) is typed `eval.value` and holds one (`value_object` reads it back)."""
    return builder.call(
        builder.eval_builtin("value_object_const"),
        builder.record(entry("type", lowered_object_type(builder, object_type_name)), entry("data", object_name)),
    )


def value_object(builder, object_type_name, value):
    """The object of the object type `object_type_name` an `eval.value` made by `object_value` holds."""
    return builder.call(
        builder.module_builder.must_reinterpret(),
        builder.tuple(
            builder.field(
                builder.call(
                    builder.module_builder.must_reinterpret(), builder.tuple(value, value_object_const_type(builder))
                ),
                "data",
            ),
            lowered_object_type(builder, object_type_name),
        ),
    )


def empty_eresult_type(builder):
    """`eresult(())`: the result of a step that only fails."""
    return builder.call(builder.module_builder.types_eresult(), builder.tuple())


def dependency_cell(builder, out, object_name, description):
    """A function dependency's cell `object_name` `{id, name, unit, errs}`: made when the dependency is declared,
    holding its unit (as an `eval.value`, `object_value`) once its body is compiled, or the body's compile errors (the
    dependency's first use fails with them); a body using the dependency records the cell, so one declared before it
    is implemented (mutual recursion) is found by the assembler, which reads the cells."""
    unit_type = builder.call(builder.module_builder.types_option(), builder.module_builder.eval_value())
    define_object(
        builder,
        out,
        object_name,
        description,
        builder.record(
            entry("id", unique_type(builder)),
            entry("name", string_type(builder)),
            entry("unit", unit_type),
            entry("errs", errors_type(builder)),
        ),
    )
    accessor(builder, out, object_name, "id", unique_type(builder))
    accessor(builder, out, object_name, "name", string_type(builder))
    accessor(builder, out, object_name, "unit", unit_type)
    accessor(builder, out, object_name, "errs", errors_type(builder))
    method(
        builder,
        out,
        object_name,
        "set_unit",
        builder.module_builder.eval_value(),
        builder.tuple(),
        builder.sequence(
            builder.module_builder.set(
                inner_field(builder, "unit"),
                builder.option_some(builder.module_builder.eval_value(), builder.use("arg")),
            ),
            builder.return_(builder.tuple()),
        ),
    )
    method(
        builder,
        out,
        object_name,
        "set_errs",
        errors_type(builder),
        builder.tuple(),
        builder.sequence(
            builder.module_builder.set(inner_field(builder, "errs"), builder.use("arg")),
            builder.return_(builder.tuple()),
        ),
    )


def cell_new(builder, object_name, identity, name):
    """A fresh cell (`dependency_cell`'s `object_name`) of the dependency `identity` named `name`: no unit, no errors
    yet."""
    return construct(
        builder,
        object_name,
        entry("id", identity),
        entry("name", name),
        entry("unit", builder.option_none(builder.module_builder.eval_value())),
        entry("errs", builder.list_new(builder.module_builder.builtin("types", "expr_err"))),
    )


def use_cell_method(builder, out, module_object, cell_object, use_object):
    """`use_cell{cell, loc}` on the builder `module_object`: the builder uses the dependency, recorded once per cell (by
    id, at the first use's `loc`) in its `uses` (the assembler reads the unit from the cell)."""
    method(
        builder,
        out,
        module_object,
        "use_cell",
        builder.record(entry("cell", object_type(builder, cell_object)), entry("loc", loc_type(builder))),
        builder.tuple(),
        builder.sequence(
            builder.let("duplicate", builder.record(entry("value", bool_false(builder)))),
            builder.foreach(
                inner_field(builder, "uses"),
                "existing_use",
                builder.if_only(
                    builder.equal(
                        builder.call_method(
                            builder.call_method(builder.use("existing_use"), "cell", builder.tuple()),
                            "id",
                            builder.tuple(),
                        ),
                        builder.call_method(argument(builder, "cell"), "id", builder.tuple()),
                    ),
                    builder.module_builder.set(builder.field(builder.use("duplicate"), "value"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("duplicate"), "value")),
                push(
                    builder,
                    inner_field(builder, "uses"),
                    construct(
                        builder,
                        use_object,
                        entry("cell", argument(builder, "cell")),
                        entry("loc", argument(builder, "loc")),
                    ),
                ),
            ),
            builder.return_(builder.tuple()),
        ),
    )


def needs_gather(builder, out, needs_object, function_object, target):
    """`gather{seen, needs_met, units}` on the needs type `needs_object` (its units `function_object`): these needs and,
    transitively, every needs reachable through the units' needs and the used cells' units, once each (`seen` by id), in
    `needs_met`; the units met (each symbol once) in `units`. A unit is taken with its own needs (its builder's: a
    function's child builder, a dependency's); a function's unit on its parent's list is reached through them. Fails
    (`eresult(())`) with every dependency used but never implemented, at its use (a library author's mistake only
    an application's assembly can find), or with the errors of its body when that failed to compile (kept on its
    cell by `c_function_implementation`)."""

    def push_errors(errors):
        return builder.foreach(
            errors, "__error", builder.push(builder.use("__gathered_errors"), builder.use("__error"))
        )

    def gather_into(needs):
        return builder.match_eresult(
            builder.call_method(needs, "gather", builder.use("arg")),
            "__gather_result",
            builder.sequence(),
            push_errors(builder.use("__gather_result")),
        )

    method(
        builder,
        out,
        needs_object,
        "gather",
        builder.record(
            entry("seen", builder.list_type(unique_type(builder))),
            entry("needs_met", builder.list_type(object_type(builder, needs_object))),
            entry("units", builder.list_type(object_type(builder, function_object))),
        ),
        empty_eresult_type(builder),
        body(
            builder,
            builder.let("hit", builder.record(entry("value", bool_false(builder)))),
            builder.foreach(
                argument(builder, "seen"),
                "seen_id",
                builder.if_only(
                    builder.equal(builder.use("seen_id"), inner_field(builder, "id")),
                    builder.module_builder.set(builder.field(builder.use("hit"), "value"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("hit"), "value"),
                return_method(builder, builder.eresult_ok(builder.tuple(), builder.tuple())),
            ),
            push(builder, argument(builder, "seen"), inner_field(builder, "id")),
            push(builder, argument(builder, "needs_met"), outer(builder)),
            gather_let(builder, "__gathered_errors"),
            builder.foreach(
                inner_field(builder, "funcs"),
                "function_unit",
                builder.sequence(
                    builder.let(
                        "needs_of_unit",
                        value_object(
                            builder,
                            needs_object,
                            builder.call_method(builder.use("function_unit"), "needs", builder.tuple()),
                        ),
                    ),
                    builder.if_only(
                        builder.equal(
                            builder.call_method(builder.use("needs_of_unit"), "id", builder.tuple()),
                            inner_field(builder, "id"),
                        ),
                        push(builder, argument(builder, "units"), builder.use("function_unit")),
                    ),
                    gather_into(builder.use("needs_of_unit")),
                ),
            ),
            builder.foreach(
                inner_field(builder, "uses"),
                "cell_use",
                builder.sequence(
                    builder.let("cell", builder.call_method(builder.use("cell_use"), "cell", builder.tuple())),
                    builder.match_of(
                        builder.call_method(builder.use("cell"), "unit", builder.tuple()),
                        "unit_value",
                        None,
                        # (a body that failed to compile left its errors on the cell: those are the cause)
                        entry(
                            "none",
                            builder.if_else(
                                builder.equal(
                                    builder.field(
                                        builder.call_method(builder.use("cell"), "errs", builder.tuple()), "len"
                                    ),
                                    builder.int_of(0),
                                ),
                                _error_out(
                                    builder,
                                    builder.call_method(builder.use("cell_use"), "loc", builder.tuple()),
                                    builder.concatenate(
                                        builder.string(target + ": function dependency "),
                                        builder.call_method(builder.use("cell"), "name", builder.tuple()),
                                        builder.string(" is used but never implemented"),
                                    ),
                                    push_errors,
                                ),
                                push_errors(builder.call_method(builder.use("cell"), "errs", builder.tuple())),
                            ),
                        ),
                        entry(
                            "some",
                            gather_into(
                                value_object(
                                    builder,
                                    needs_object,
                                    builder.call_method(
                                        value_object(builder, function_object, builder.use("unit_value")),
                                        "needs",
                                        builder.tuple(),
                                    ),
                                )
                            ),
                        ),
                    ),
                ),
            ),
            fail_gathered(
                builder,
                "__gathered_errors",
                Fail(
                    None, lambda errors: return_method(builder, builder.eresult_errors(builder.tuple(), errors)), True
                ),
            ),
            builder.return_(builder.eresult_ok(builder.tuple(), builder.tuple())),
        ),
    )


def render_gather(builder, needs_object, function_object, result_type):
    """Statements opening a builder's `render` (an `eresult(result_type)` method): `seen`, `needs_met` (every needs met)
    and `units` (the functions to render) gathered from this builder's needs; the gather's errors are the render's."""
    return [
        builder.let("seen", builder.list_new(unique_type(builder))),
        builder.let("needs_met", builder.list_new(lowered_object_type(builder, needs_object))),
        builder.let("units", builder.list_new(lowered_object_type(builder, function_object))),
        builder.match_eresult(
            builder.call_method(
                builder.call_method(outer(builder), "needs", builder.tuple()),
                "gather",
                builder.record(
                    entry("seen", builder.use("seen")),
                    entry("needs_met", builder.use("needs_met")),
                    entry("units", builder.use("units")),
                ),
            ),
            "__gather_result",
            builder.sequence(),
            return_method(builder, builder.eresult_errors(result_type, builder.use("__gather_result"))),
        ),
    ]


def builder_child(builder, out, module_object, new_statements):
    """`child(id)` on the builder `module_object`: a fresh builder of identity `id` (a function's body compiles into one
    of its own); `new_statements(id)` the target's statements binding `new_module` to it."""
    method(
        builder,
        out,
        module_object,
        "child",
        unique_type(builder),
        object_type(builder, module_object),
        builder.sequence(*new_statements(builder.use("arg")), builder.return_(builder.use("new_module"))),
    )


@dataclass(frozen=True)
class DependencyCompile:
    """How a target compiles a function dependency into a unit (`dependency_compile`): `unit_object` the unit object's
    name (`lfunc`, `wfunc`, `jfunc`), `separator` the symbol separator (`symbol_of`), `module_new(builder, field)` the
    statements binding `new_module`, a builder of the dependency's identity, `extra(builder, field)` the target's
    further `function_at` fields."""

    unit_object: str
    separator: str
    module_new: object
    extra: object


def dependency_compile(builder, kind, field, fail):
    """Statements compiling a function dependency whose fields `field(name)` reads (its body given) the way `kind`
    (a `DependencyCompile`) says, storing the unit (the builder's one function) in its cell as an `eval.value`;
    `fail(errors)` is the statement run with the body's compile errors (storing them, or leaving)."""
    return [
        *kind.module_new(builder, field),
        builder.match_eresult(
            builder.call_method(
                builder.use("new_module"),
                "function_at",
                builder.record(
                    entry("symbol", symbol_of(builder, field("name"), field("id"), kind.separator)),
                    entry("name", field("name")),
                    entry("parameters", field("parameters")),
                    entry("type", field("type")),
                    entry("body", field("body")),
                    *kind.extra(builder, field),
                ),
            ),
            "__result",
            builder.sequence(
                builder.let("__functions", builder.call_method(builder.use("new_module"), "funcs", builder.tuple())),
                builder.if_only(
                    builder.not_(builder.equal(builder.field(builder.use("__functions"), "len"), builder.int_of(1))),
                    builder.module_builder.panic(
                        builder.string("dep_compile: a dependency's builder holds exactly one unit")
                    ),
                ),
                builder.call_method(
                    field("cell"),
                    "set_unit",
                    object_value(
                        builder,
                        kind.unit_object,
                        builder.call_method(builder.use("__functions"), "get", builder.int_of(0)),
                    ),
                ),
                builder.sequence(),
            ),
            fail(builder.use("__result")),
        ),
    ]


def siphash_fields(builder, siphash_type, extra=()):
    """The SipHash dependency's fields (`dependency_compile`, in a body binding `cell`): the module's identity and cell
    (its own cell is also the `siphash_cell` cell its builder is made with), its staged body, `siphash_type` the
    target's type of the function, `extra` the target's further fields."""
    return {
        "id": lower_use(builder, "siphash_function_id"),
        "name": builder.string(SIPHASH_NAME),
        "parameters": builder.list_new(
            string_type(builder), *[builder.string(parameter_name) for parameter_name in SIPHASH_PARAMETERS]
        ),
        "type": siphash_type,
        "body": builder.stage(siphash_body(builder)),
        "cell": builder.use("cell"),
        "siphash_cell": builder.use("cell"),
        **dict(extra),
    }


def siphash_dependency(builder, strict, *args, symbolic=False, **keywords):
    """`siphash_value` over a target's function dependency: the module's identities (`siphash_key_id`,
    `siphash_function_id`) and the builder's SipHash cell (`siphash_module.siphash_cell()`: the module's one, handed to
    every builder: see the design doc, the definitions level can construct no object and lowers no shared state);
    `strict` is the dependency's strict flag for a target that has one (None otherwise); `symbolic` for a target whose
    dependencies carry their symbol (`symbol`, llvm)."""
    cell = builder.call_method(builder.use("siphash_module"), "siphash_cell", builder.tuple())
    return siphash_value(
        builder,
        *args,
        key_id=lower_use(builder, "siphash_key_id"),
        function_id=lower_use(builder, "siphash_function_id"),
        dependency_fields=(
            *([] if strict is None else [entry("strict", builder.boolean(strict))]),
            *(
                [
                    entry(
                        "symbol",
                        symbol_of(builder, builder.string(SIPHASH_NAME), lower_use(builder, "siphash_function_id")),
                    )
                ]
                if symbolic
                else []
            ),
            entry("cell", cell),
            entry("siphash_cell", cell),
        ),
        **keywords,
    )


def siphash_value(
    builder,
    to_i64,
    key_argument,
    siphash_type,
    current_module_must,
    key_statements,
    key_code_value,
    key_id,
    function_id,
    dependency_fields=(),
    code_value=None,
    module_type=None,
):
    """In a values.hash implementation (host code): the argument `code_value` (the method's by default; `code_value` a
    host expression for another, a pointer's address converted on the host), converted to i64 by `to_i64(x)` in staged
    code, hashed by the SipHash dependency (its identity `function_id`, its cell among `dependency_fields`) under the
    module's key block (identity `key_id`); `key_argument` is the `allocation_dependency` size/type field for that
    block, `siphash_type` the target's type of the hash function, `current_module_must` the module (a host function
    throwing its errors; bound as `siphash_module`), `key_statements` statements over `key_pointer` (the key block's
    pointer) binding what `key_code_value` retags to the cell type."""
    hashed = argument(builder, "cv") if code_value is None else code_value

    def key(i):
        return pointer_at(builder, graft(builder, builder.use("key_pointer_cell")), builder.number(i))

    # the SipHash call over `siphash_type` and `siphash_arguments` (the module function `siphash_dependency_call`)
    call_expression = host_call_record(
        builder,
        "host_function_dependency_call",
        builder.entry("xx", argument(builder, "xx")),
        builder.entry("loc", argument(builder, "loc")),
        builder.entry("id", function_id),
        builder.entry("name", builder.string(SIPHASH_NAME)),
        builder.entry(
            "parameters",
            builder.list_new(
                builder.module_builder.types_string(),
                *[builder.string(parameter_name) for parameter_name in SIPHASH_PARAMETERS],
            ),
        ),
        builder.entry("type", builder.use("siphash_type")),
        *dependency_fields,
        builder.entry("argument", builder.use("siphash_arguments")),
    )

    return as_eresult(
        builder,
        builder.module_builder.labeled(
            "hashed",
            builder.sequence(
                builder.let("siphash_module", current_module_must),
                builder.let("siphash_type", siphash_type),
                builder.let(
                    "key_pointer",
                    host_call_record(
                        builder,
                        "host_allocation_dependency_call",
                        builder.entry("xx", argument(builder, "xx")),
                        builder.entry("loc", argument(builder, "loc")),
                        builder.entry("id", key_id),
                        builder.entry("name", builder.string("siphash_key")),
                        key_argument,
                    ),
                ),
                # The key block's pointer as the cell type (a retag: the block is the module's).
                *key_statements,
                builder.let(
                    "key_pointer_cell",
                    host_call_record(
                        builder,
                        "host_retag",
                        builder.entry("loc", argument(builder, "loc")),
                        builder.entry("module", builder.use("siphash_module")),
                        builder.entry("cv", key_code_value),
                        builder.entry("type", builder.use("pointer_i64")),
                    ),
                ),
                builder.let(
                    "siphash_arguments",
                    must_ok(
                        builder,
                        const_eval_in(
                            builder,
                            argument(builder, "xx"),
                            argument(builder, "loc"),
                            builder.stage(builder.tuple(to_i64(graft(builder, hashed)), key(0), key(1))),
                        ),
                    ),
                ),
                builder.module_builder.return_to(
                    "hashed",
                    must_ok(
                        builder,
                        module_function_call(
                            builder,
                            module_function(
                                builder,
                                "siphash_dependency_call",
                                [
                                    ("xx", functools.partial(xx_type, builder)),
                                    ("loc", functools.partial(loc_type, builder)),
                                    ("type", functools.partial(eval_type, builder)),
                                    ("module", module_type),
                                    ("argument", functools.partial(code_value_type, builder)),
                                ],
                                functools.partial(eresult_code_value_type, builder),
                                lambda: body(
                                    builder,
                                    builder.let("siphash_module", argument(builder, "module")),
                                    builder.let("siphash_type", argument(builder, "type")),
                                    builder.let("siphash_arguments", argument(builder, "argument")),
                                    builder.return_(as_eresult(builder, call_expression, code_value_type(builder))),
                                ),
                            ),
                            entry("xx", argument(builder, "xx")),
                            entry("loc", argument(builder, "loc")),
                            entry("type", builder.use("siphash_type")),
                            entry("module", builder.use("siphash_module")),
                            entry("argument", builder.use("siphash_arguments")),
                        ),
                    ),
                ),
            ),
        ),
        code_value_type(builder),
    )


# ---- Shared by the llvm libraries ----

LLVM = "llvm"


def pointer_bytes(builder):
    """Module-level: a pointer's bytes (the triple's address size, `usize`'s), the llvm target bound as `lib`."""
    return builder.module_builder.operator_div(
        builder.field(builder.use("lib"), "arch", "usize", "bits"), builder.int_of(8)
    )


class TargetLlvm:
    """What an llvm library's module takes from its target: the imports (the target and its allocator, the sibling
    libraries), the allocator and its size argument, null, the trap, the loop, element addresses, byte copies and
    fills. A library with more of its own subclasses it."""

    def imports(self, builder, out, heap=False, libraries=()):
        """The target module as `lib` (with the C library's core, its allocator, as `heap` when `heap`) and each of
        `libraries` (a binding name) from `<name>-llvm.atz`."""
        out.append(builder.let("lib", builder.import_local("llvm", "llvm_ir_22.atz")))
        if heap:
            out.append(builder.let("heap", builder.import_local("libc", "libc_core.atz")))
        for name in libraries:
            out.append(builder.let(name, builder.import_local(name, name + "_llvm.atz")))

    def null(self, builder, depth, variable_name="null_pointer"):
        """The null pointer in target code: the reference bound as `variable_name` (`depth` up)."""
        return lower_times(builder, builder.use(variable_name), depth)

    def size(self, builder, byte_count, depth):
        """`byte_count` as a size (`usize`, the triple's `size_t`: the allocator's and the byte operations' argument): a
        constant cast to it; a dynamic value is one already."""
        if is_const_expression(byte_count):
            return builder.module_builder.as_(
                byte_count, lower_times(builder, builder.field(builder.use("lib"), "usize"), depth)
            )
        return byte_count

    def size_max(self, builder, depth):
        """The largest size (`usize` with every bit set) in target code: -1 as `isize` wrapped to `usize` (a number
        literal holds no more than 2^53)."""
        return builder.call(
            builder.field(builder.module_builder.as_(builder.number(-1), self.address_integer(builder, depth)), "wrap"),
            lower_times(builder, builder.field(builder.use("lib"), "usize"), depth),
        )

    def trap(self, builder, depth):
        """A trap statement in target code: the target's trap (a lowering wrapper), called where it arrives lowered."""
        return builder.call(lower_times(builder, builder.field(builder.use("lib"), "trap"), depth), builder.tuple())

    def address_integer(self, builder, depth):
        """The address-sized integer type: `isize` (the triple's)."""
        return lower_times(builder, builder.field(builder.use("lib"), "isize"), depth)

    def loop(self, builder, depth):
        """An infinite loop value: the intrinsic's declaration (a lowering wrapper, made at the module level) lowered
        into the body."""
        return lower_times(builder, builder.field(builder.use("lib"), "loop"), depth)

    def malloc(self, builder, byte_count, depth):
        """`byte_count` bytes from the heap, or a trap when the allocation fails."""
        return allocate_or_trap(
            builder,
            builder.call(
                lower_times(builder, builder.field(builder.use("heap"), "malloc"), depth),
                self.size(builder, byte_count, depth),
            ),
            lower_times(builder, builder.use("pointer_to_integer"), depth),
            self.address_integer(builder, depth),
            self.trap(builder, depth),
        )

    def free(self, builder, pointer, depth):
        return builder.call(lower_times(builder, builder.field(builder.use("heap"), "free"), depth), pointer)

    def element_pointer(self, builder, base, index, pointer_type):
        """The address of element `index` of the array at `base`, as `pointer_type` (a pointer to the element type; the
        conversion name is a host local): the base viewed as `pointer_type`, `index` elements on.
        """
        return builder.module_builder.operator_add(
            convert(builder, builder.lower(builder.use("pointer_cast")), base, pointer_type), index
        )

    def memory_fill(self, builder, destination, byte_count, depth):
        """Zeroes `byte_count` bytes at `destination`; a statement."""
        return self._memory_operation(builder, "memset", destination, builder.number(0), byte_count, depth)

    def memory_copy(self, builder, destination, source_pointer, byte_count, depth):
        """Copies `byte_count` bytes from `source_pointer` to `destination`; a statement."""
        return self._memory_operation(builder, "memcpy", destination, source_pointer, byte_count, depth)

    def memory_move(self, builder, destination, source_pointer, byte_count, depth):
        """Copies `byte_count` bytes from `source_pointer` to `destination`, the ranges free to overlap; a statement."""
        return self._memory_operation(builder, "memmove", destination, source_pointer, byte_count, depth)

    def _memory_operation(self, builder, heap_function, destination, operand, byte_count, depth):
        """The memory operation `(destination, operand, byte_count)`: the allocator's function `heap_function` with
        `byte_count` as a size."""
        return builder.call(
            lower_times(builder, builder.field(builder.use("heap"), heap_function), depth),
            builder.tuple(destination, operand, self.size(builder, byte_count, depth)),
        )


def argument_fields(builder, label, bind):
    """Binds `bind` to the const function's argument record's fields."""
    return [
        builder.let("argument_record", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argument_record"))),
            return_method(builder, error_code_value(builder, loc(builder), label + ": argument has no value")),
        ),
        *record_fields(builder, label, builder.use("argument_record"), bind),
    ]


def layout_of(builder, label, type_expression, bind, interface, method, noun, fail=None):
    """Binds `bind` to what values.atz's `interface` (`size_aspect`/`alignment_aspect`, with its `method`) answers for
    `type_expression`, else leaves by `fail(message)` (the error result by default; `noun` names it in the error)."""
    fail = fail or fail_return(builder)
    return [
        builder.let(
            bind + "_aspect",
            aspect_lookup(
                builder, xx(builder), type_expression, builder.lower(builder.field(builder.use("values"), interface))
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use(bind + "_aspect"), "is_some")),
            fail(
                builder.concatenate(
                    builder.string(label + ": type "),
                    type_description(builder, type_expression),
                    builder.string(" has no " + noun + " aspect"),
                )
            ),
        ),
        builder.let(
            bind,
            interface_call(
                builder,
                builder.lower(builder.field(builder.use("values"), interface)),
                method,
                builder.field(builder.use(bind + "_aspect"), "value"),
                xx(builder),
            ),
        ),
    ]


def indent_of(builder, items, depth):
    """Two spaces per nesting level up to `depth` (bounded by the count of `items`, a list expression)."""
    return builder.sequence(
        builder.let("__prefix", builder.record(builder.entry("value", builder.string_constant("")))),
        builder.let("__level", builder.record(builder.entry("value", builder.int_of(0)))),
        builder.foreach(
            items,
            "_",
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_lt(builder.field(builder.use("__level"), "value"), depth),
                    builder.module_builder.set(
                        builder.field(builder.use("__prefix"), "value"),
                        builder.concatenate(builder.field(builder.use("__prefix"), "value"), builder.string("  ")),
                    ),
                ),
                builder.increment(builder.field(builder.use("__level"), "value")),
            ),
        ),
        builder.return_(builder.field(builder.use("__prefix"), "value")),
    )


def function_dependency(builder, host_function_dependency, name, parameters, function_type, body_expression):
    """Host expression: the function dependency `name` (a string expression) with the parameters `parameters`
    (Python strings), the type `function_type` and the body `body_expression` (a staged body or a `types.expr` value)
    through the target's `host_function_dependency` (a host-level expression of it). A body that does not compile makes
    a dependency whose first use fails with the body's errors."""
    return builder.call(
        host_function_dependency,
        builder.record(
            entry("name", name),
            entry(
                "parameters",
                builder.list_new(
                    builder.module_builder.types_string(),
                    *[builder.string(parameter_name) for parameter_name in parameters],
                ),
            ),
            entry("type", function_type),
            entry("body", body_expression),
        ),
    )


def bind_fresh_implementation(
    builder,
    out,
    object_name,
    convert,
    instructions_new,
    append_code_,
    code_of,
    value_object_of,
    fresh,
    declaration,
    binding,
):
    """The bind aspect of a text target's type `object_name`: a value already in a fresh variable of its own is the
    binding; anything else is declared into one. `convert(bind_result_type)` converts the bound code value,
    `value_object_of(bound_value)` is the target's value object (with `temp` and `expr`), `fresh(bind_result_type)` a
    fresh variable name, `declaration(variable_name, bound_value, value_object)` the declaring instruction,
    `binding(variable_name)` the binding object; `instructions_new`, `append_code_` and `code_of` are the target's
    instruction list helpers."""
    bind_result_type = builder.module_builder.types_bind_result()
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_bind(),
            builder.entry(
                "bind",
                body(
                    builder,
                    builder.let("bound_value", convert(bind_result_type)),
                    builder.let("out", instructions_new(builder)),
                    append_code_(builder, builder.use("out"), code_value_code(builder, builder.use("bound_value"))),
                    builder.let("value_object", value_object_of(builder.use("bound_value"))),
                    builder.let("temp", builder.call_method(builder.use("value_object"), "temp", builder.tuple())),
                    builder.let(
                        "variable_name",
                        builder.if_else(
                            builder.use("temp"),
                            builder.call_method(builder.use("value_object"), "expr", builder.tuple()),
                            fresh(bind_result_type),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.use("temp")),
                        push(
                            builder,
                            builder.use("out"),
                            declaration(
                                builder.use("variable_name"), builder.use("bound_value"), builder.use("value_object")
                            ),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            bind_result_type,
                            builder.call(
                                builder.module_builder.eval_bind_result(),
                                builder.record(
                                    builder.entry("code", code_of(builder, builder.use("out"))),
                                    builder.entry("binding", binding(builder.use("variable_name"))),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        )
    )


def value_type(builder, value):
    return interface_call_no_argument(builder, builder.module_builder.eval_value(), "type", value)


def composite_shape_definitions(builder, out, target, held_type):
    """Declares the composite helpers `composite_shape_implementations` implements (`target` the declaring module,
    `held_type` the type of a composite type's held constants): the part types by key, shape equality, and the source
    types and parts of a cast from any record."""
    keys_list_type = builder.list_type(builder.module_builder.types_constkey())
    types_map_type = builder.map_type(builder.module_builder.types_constkey(), eval_type(builder))
    parts_map_type = builder.map_type(builder.module_builder.types_constkey(), eresult_code_value_type(builder))
    function_definition(
        builder,
        out,
        target,
        "host_part_types",
        builder.record(
            builder.entry("keys", keys_list_type),
            builder.entry("elements", builder.list_type(eval_type(builder))),
            builder.entry("held", held_type),
        ),
        types_map_type,
    )
    function_definition(
        builder,
        out,
        target,
        "host_same_shape",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("a", eval_type(builder)),
            builder.entry("b", eval_type(builder)),
        ),
        bool_type(builder),
    )
    function_definition(
        builder,
        out,
        target,
        "host_source_types",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("type", eval_type(builder))),
        builder.call(builder.module_builder.types_option(), types_map_type),
    )
    function_definition(
        builder,
        out,
        target,
        "host_can_cast_parts",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("type", eval_type(builder)),
            builder.entry("src", types_map_type),
        ),
        bool_type(builder),
    )
    function_definition(
        builder,
        out,
        target,
        "host_source_parts",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        parts_map_type,
    )


def composite_parts_implementation(builder, out, object_name):
    """The composite object type `object_name` (a target's `lt_tuple`/`wt_tuple`: `elements`, `keys`, `held`, `named`,
    `impl`) implements values.atz's `parts_aspect`: its part types by key (`host_part_types`)."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "parts_aspect"),
            entry(
                "part_types",
                host_call_record(
                    builder,
                    "host_part_types",
                    entry("keys", inner_field(builder, "keys")),
                    entry("elements", inner_field(builder, "elements")),
                    entry("held", inner_field(builder, "held")),
                ),
            ),
        )
    )


def composite_shape_implementations(builder, out, tuple_name, target):
    """The composite helpers shared by the targets' composite types (`tuple_name` the type's name, `target` the
    error prefix): the part types and parts by key, shape equality, the source types and parts
    of a cast from any record, and whether such a cast can convert; yields `part_types_of`, the host-call
    giving a composite type's part types."""
    function_implementation(
        builder,
        out,
        "host_part_types",
        body(
            builder,
            *indexed(builder, argument(builder, "elements"), eval_type(builder), "elements_by_index"),
            builder.let("out", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
            count_let(builder, "element_index"),
            builder.foreach(
                argument(builder, "keys"),
                "key",
                builder.if_else(
                    builder.call_method(argument(builder, "held"), "has", builder.use("key")),
                    builder.call_method(
                        builder.use("out"),
                        "put",
                        builder.tuple(
                            builder.use("key"),
                            value_type(
                                builder, builder.call_method(argument(builder, "held"), "get", builder.use("key"))
                            ),
                        ),
                    ),
                    builder.sequence(
                        builder.call_method(
                            builder.use("out"),
                            "put",
                            builder.tuple(
                                builder.use("key"),
                                builder.call_method(
                                    builder.use("elements_by_index"),
                                    "get",
                                    to_string(builder, builder.field(builder.use("element_index"), "value")),
                                ),
                            ),
                        ),
                        builder.increment(builder.field(builder.use("element_index"), "value")),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )

    def part_types_of(type_):
        return host_call_record(
            builder,
            "host_part_types",
            builder.entry("keys", aspect_call(builder, argument(builder, "xx"), type_, tuple_name, "keys")),
            builder.entry("elements", aspect_call(builder, argument(builder, "xx"), type_, tuple_name, "elements")),
            builder.entry("held", aspect_call(builder, argument(builder, "xx"), type_, tuple_name, "held")),
        )

    def bool_same(left, right):
        return or_bool(
            builder, and_bool(builder, left, right), and_bool(builder, builder.not_(left), builder.not_(right))
        )

    function_implementation(
        builder,
        out,
        "host_same_shape",
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, argument(builder, "xx"), argument(builder, "b"), tuple_name)),
                return_method(builder, bool_false(builder)),
            ),
            builder.let(
                "named_a", aspect_call(builder, argument(builder, "xx"), argument(builder, "a"), tuple_name, "named")
            ),
            builder.let(
                "named_b", aspect_call(builder, argument(builder, "xx"), argument(builder, "b"), tuple_name, "named")
            ),
            builder.if_only(
                or_bool(
                    builder,
                    builder.field(builder.use("named_a"), "is_some"),
                    builder.field(builder.use("named_b"), "is_some"),
                ),
                return_method(
                    builder,
                    and_bool(
                        builder,
                        and_bool(
                            builder,
                            builder.field(builder.use("named_a"), "is_some"),
                            builder.field(builder.use("named_b"), "is_some"),
                        ),
                        builder.equal(
                            builder.call_method(builder.field(builder.use("named_a"), "value"), "id", builder.tuple()),
                            builder.call_method(builder.field(builder.use("named_b"), "value"), "id", builder.tuple()),
                        ),
                    ),
                ),
            ),
            builder.let(
                "keys_a", aspect_call(builder, argument(builder, "xx"), argument(builder, "a"), tuple_name, "keys")
            ),
            builder.let(
                "keys_b", aspect_call(builder, argument(builder, "xx"), argument(builder, "b"), tuple_name, "keys")
            ),
            count_let(builder, "count_a"),
            count_loop(builder, "count_a", builder.use("keys_a")),
            count_let(builder, "count_b"),
            count_loop(builder, "count_b", builder.use("keys_b")),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(builder.use("count_a"), "value"), builder.field(builder.use("count_b"), "value")
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.let(
                "held_a", aspect_call(builder, argument(builder, "xx"), argument(builder, "a"), tuple_name, "held")
            ),
            builder.let(
                "held_b", aspect_call(builder, argument(builder, "xx"), argument(builder, "b"), tuple_name, "held")
            ),
            builder.let("part_types_a", part_types_of(argument(builder, "a"))),
            builder.let("part_types_b", part_types_of(argument(builder, "b"))),
            zip_lists(
                builder,
                builder.use("keys_a"),
                builder.use("keys_b"),
                "key_a",
                "key_b",
                builder.module_builder.types_constkey(),
                builder.if_only(
                    builder.not_(builder.equal(builder.use("key_a"), builder.use("key_b"))),
                    return_method(builder, bool_false(builder)),
                ),
                builder.if_only(
                    builder.not_(
                        bool_same(
                            builder.call_method(builder.use("held_a"), "has", builder.use("key_a")),
                            builder.call_method(builder.use("held_b"), "has", builder.use("key_b")),
                        )
                    ),
                    return_method(builder, bool_false(builder)),
                ),
                builder.if_only(
                    builder.not_(
                        is_equal(
                            builder,
                            argument(builder, "xx"),
                            builder.call_method(builder.use("part_types_a"), "get", builder.use("key_a")),
                            builder.call_method(builder.use("part_types_b"), "get", builder.use("key_b")),
                        )
                    ),
                    return_method(builder, bool_false(builder)),
                ),
            ),
            builder.return_(builder.not_(bool_false(builder))),
        ),
    )
    types_map_type = builder.map_type(builder.module_builder.types_constkey(), eval_type(builder))
    function_implementation(
        builder,
        out,
        "host_source_types",
        body(
            builder,
            builder.let("out", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
            builder.let(
                "record_aspect",
                aspect_lookup(
                    builder, argument(builder, "xx"), argument(builder, "type"), aspect_interface(builder, "record")
                ),
            ),
            builder.if_only(
                builder.field(builder.use("record_aspect"), "is_some"),
                builder.sequence(
                    builder.foreach(
                        interface_call_no_argument(
                            builder,
                            aspect_interface(builder, "record"),
                            "field_types",
                            builder.field(builder.use("record_aspect"), "value"),
                        ),
                        "field_entry",
                        builder.call_method(
                            builder.use("out"),
                            "put",
                            builder.tuple(
                                builder.field(builder.use("field_entry"), "key"),
                                builder.field(builder.use("field_entry"), "value"),
                            ),
                        ),
                    ),
                    return_method(builder, builder.option_some(types_map_type, builder.use("out"))),
                ),
            ),
            builder.return_(builder.option_none(types_map_type)),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_can_cast_parts",
        body(
            builder,
            builder.let("own", part_types_of(argument(builder, "type"))),
            count_let(builder, "own_count"),
            count_loop(builder, "own_count", builder.use("own")),
            count_let(builder, "source_count"),
            count_loop(builder, "source_count", argument(builder, "src")),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(builder.use("own_count"), "value"),
                        builder.field(builder.use("source_count"), "value"),
                    )
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.foreach(
                builder.use("own"),
                "field_entry",
                builder.sequence(
                    builder.if_only(
                        builder.not_(
                            builder.call_method(
                                argument(builder, "src"), "has", builder.field(builder.use("field_entry"), "key")
                            )
                        ),
                        return_method(builder, bool_false(builder)),
                    ),
                    builder.if_only(
                        builder.not_(
                            type_can_convert(
                                builder,
                                argument(builder, "xx"),
                                argument(builder, "loc"),
                                builder.call_method(
                                    argument(builder, "src"), "get", builder.field(builder.use("field_entry"), "key")
                                ),
                                builder.field(builder.use("field_entry"), "value"),
                            )
                        ),
                        return_method(builder, bool_false(builder)),
                    ),
                ),
            ),
            builder.return_(builder.not_(bool_false(builder))),
        ),
    )
    function_implementation(
        builder,
        out,
        "host_source_parts",
        body(
            builder,
            builder.let(
                "out", builder.map_new(builder.module_builder.types_constkey(), eresult_code_value_type(builder))
            ),
            builder.let("source_value_type", code_value_value_type(builder, argument(builder, "cv"))),
            builder.let(
                "record_aspect",
                aspect_lookup(
                    builder,
                    argument(builder, "xx"),
                    builder.use("source_value_type"),
                    aspect_interface(builder, "record"),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("record_aspect"), "is_some"),
                builder.sequence(
                    builder.foreach(
                        interface_call(
                            builder,
                            aspect_interface(builder, "record"),
                            "take_fields",
                            builder.field(builder.use("record_aspect"), "value"),
                            builder.record(
                                builder.entry("xx", argument(builder, "xx")),
                                builder.entry("loc", argument(builder, "loc")),
                                builder.entry("value", code_value_value(builder, argument(builder, "cv"))),
                            ),
                        ),
                        "field_entry",
                        builder.call_method(
                            builder.use("out"),
                            "put",
                            builder.tuple(
                                builder.field(builder.use("field_entry"), "key"),
                                builder.field(builder.use("field_entry"), "value"),
                            ),
                        ),
                    ),
                    return_method(builder, builder.use("out")),
                ),
            ),
            builder.module_builder.panic(builder.string(target + ": not a record")),
        ),
    )
    return part_types_of


def element_view(builder, out):
    """The element view type `element_view{under}` (elem_view.atz, whose docs give its behaviour) over a composite type
    `under` whose components drop. The module binds `values` and the value aspects first."""
    define_interface(builder, out, "element_view_interface", entry("under", eval_type(builder)))
    define_object(builder, out, "element_view", "element view", builder.record(entry("under", eval_type(builder))))
    # `match` on a view: the under type's union aspect (`inner`) over the place as the under type; the extracted
    # payload (a component place of the element) is the payload type's in-place use.
    define_object(
        builder,
        out,
        "element_view_union",
        "element view union",
        builder.record(entry("inner", aspect_interface(builder, "union")), entry("under", eval_type(builder))),
    )
    out.append(
        builder.implement_interface(
            builder.use("element_view"),
            object_type(builder, "element_view_interface"),
            entry("under", inner_field(builder, "under")),
        )
    )

    def place(code_value):
        """The viewed element's place, as the composite type (with the code of `cv`)."""
        return retag_values(builder, code_value, inner_field(builder, "under"))

    # The view's place is the element's: a reference to it (the compiler's reference aspect) is the under's of the
    # place, and the under's reference type, read and materialization are the view's. A write through it is the
    # view's own assignment (`set` below: the element taken out and dropped, the new one put in) over the place the
    # under reads at the reference: never the under's bare store.
    reference_aspect = builder.module_builder.eval_aspect_reference()
    types_code = builder.module_builder.types_code()

    def under_reference(method, *fields):
        return interface_call(
            builder,
            reference_aspect,
            method,
            aspect_of_type(builder, xx(builder), inner_field(builder, "under"), reference_aspect),
            builder.record(entry("xx", xx(builder)), *fields),
        )

    def write_leave(result):
        return builder.return_(
            builder.match_eresult(
                result,
                "__write_result",
                builder.eresult_ok(types_code, code_value_code(builder, builder.use("__write_result"))),
                builder.eresult_errors(types_code, builder.use("__write_result")),
            )
        )

    out.append(
        builder.implement_interface(
            builder.use("element_view"),
            reference_aspect,
            entry("ref_type", under_reference("ref_type", entry("kind", argument(builder, "kind")))),
            entry("is_place", under_reference("is_place", entry("cv", place(argument(builder, "cv"))))),
            entry(
                "make",
                under_reference(
                    "make",
                    entry("loc", loc(builder)),
                    entry("cv", place(argument(builder, "cv"))),
                    entry("kind", argument(builder, "kind")),
                ),
            ),
            entry("read", under_reference("read", entry("loc", loc(builder)), entry("cv", argument(builder, "cv")))),
            entry(
                "write",
                body(
                    builder,
                    builder.let(
                        "__write_place",
                        unwrap_method(
                            builder,
                            under_reference("read", entry("loc", loc(builder)), entry("cv", argument(builder, "cv"))),
                            types_code,
                        ),
                    ),
                    *replace_in_place(
                        builder,
                        place(builder.use("__write_place")),
                        argument(builder, "value"),
                        leave=write_leave,
                        return_inner=types_code,
                    ),
                ),
            ),
            entry(
                "materialize",
                under_reference(
                    "materialize",
                    entry("loc", loc(builder)),
                    entry("cv", argument(builder, "cv")),
                    entry("kind", argument(builder, "kind")),
                ),
            ),
        )
    )

    self_type(
        builder,
        out,
        "element_view",
        builder.concatenate(builder.string("element "), type_description(builder, inner_field(builder, "under"))),
        builder.module_builder.if_of(
            [
                *[
                    (
                        builder.equal(argument(builder, "key"), key),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                    )
                    for key in [
                        aspect_id(builder, "field"),
                        aspect_id(builder, "set"),
                        aspect_id(builder, "bind"),
                        lower_use(builder, "element_view_interface_id"),
                    ]
                ],
                (
                    and_bool(
                        builder,
                        builder.equal(argument(builder, "key"), aspect_id(builder, "reference")),
                        has_aspect_type(builder, xx(builder), inner_field(builder, "under"), reference_aspect),
                    ),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    and_bool(
                        builder,
                        builder.equal(argument(builder, "key"), aspect_id(builder, "union")),
                        has_aspect_type(
                            builder, xx(builder), inner_field(builder, "under"), aspect_interface(builder, "union")
                        ),
                    ),
                    builder.option_some(
                        builder.module_builder.types_aspect(),
                        construct(
                            builder,
                            "element_view_union",
                            entry(
                                "inner",
                                aspect_of_type(
                                    builder,
                                    xx(builder),
                                    inner_field(builder, "under"),
                                    aspect_interface(builder, "union"),
                                ),
                            ),
                            entry("under", inner_field(builder, "under")),
                        ),
                    ),
                ),
            ],
            builder.option_none(builder.module_builder.types_aspect()),
        ),
        no_cast_from(builder),
        cast_from_panic(builder),
        is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
        body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv")))),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "element_view_interface"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "under"),
                        aspect_call(
                            builder, xx(builder), argument(builder, "other"), "element_view_interface", "under"
                        ),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("element_view"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.let("view_place", place(argument(builder, "value"))),
                    builder.let(
                        "field_place",
                        unwrap_code_value_method(
                            builder,
                            interface_call(
                                builder,
                                aspect_interface(builder, "field"),
                                "field",
                                builder.field(
                                    aspect_lookup(
                                        builder,
                                        xx(builder),
                                        inner_field(builder, "under"),
                                        aspect_interface(builder, "field"),
                                    ),
                                    "value",
                                ),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("value", builder.use("view_place")),
                                    entry("key", argument(builder, "key")),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        _values_operation(builder, "element_use_function", entry("cv", builder.use("field_place")))
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("element_view"),
            builder.module_builder.eval_aspect_set(),
            entry(
                "set",
                body(
                    builder, *replace_in_place(builder, place(argument(builder, "target")), argument(builder, "value"))
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("element_view_union"),
            aspect_interface(builder, "union"),
            entry(
                "variants",
                interface_call_no_argument(
                    builder, aspect_interface(builder, "union"), "variants", inner_field(builder, "inner")
                ),
            ),
            entry(
                "test",
                interface_call(
                    builder,
                    aspect_interface(builder, "union"),
                    "test",
                    inner_field(builder, "inner"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("base", place(argument(builder, "base"))),
                        entry("variant_index", argument(builder, "variant_index")),
                    ),
                ),
            ),
            entry(
                "extract",
                body(
                    builder,
                    builder.let(
                        "extracted",
                        unwrap_code_value_method(
                            builder,
                            interface_call(
                                builder,
                                aspect_interface(builder, "union"),
                                "extract",
                                inner_field(builder, "inner"),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("base", place(argument(builder, "base"))),
                                    entry("variant_index", argument(builder, "variant_index")),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        _values_operation(builder, "element_use_function", entry("cv", builder.use("extracted")))
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("element_view"),
            builder.module_builder.eval_aspect_bind(),
            entry(
                "bind",
                builder.eresult_error(
                    builder.module_builder.types_bind_result(),
                    loc(builder),
                    builder.concatenate(
                        builder.string("an element "),
                        type_description(builder, inner_field(builder, "under")),
                        builder.string(
                            " is used where its container holds it and cannot be bound: bind a field, or move it out"
                            " through the container"
                        ),
                    ),
                ),
            ),
        )
    )


def _values_operation(builder, name, *fields):
    """values.atz's host function `name` (an element operation) on `fields`, with the method's `xx` and `loc`."""
    return builder.call(
        builder.lower(builder.field(builder.use("values"), name)),
        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), *fields),
    )


def replace_in_place(builder, target, value, leave=None, return_inner=None):
    """The statements of a `set` aspect (yielding an eresult of code value; the module binds `values`) assigning `value`
    to `target`, the place of a value of a type that drops which holds one (an element in its container's storage, the
    place a mutable borrow points at): as Rust's `*p = v`, the target's code, the new value's, the old value taken out
    of the place (values.atz's `element_take_function`) and dropped, the new one put in (`element_put_function`, which
    moves it). `leave(value)` leaves the method with the result (a return by default; `return_method` inside a
    statement); the method returns an eresult of `return_inner` (code value by default), which its errors leave it
    as."""
    leave = leave or builder.return_
    return_inner = return_inner or builder.module_builder.types_code_value()
    return [
        builder.let("__replace_target", target),
        builder.let(
            "__replace_bare_place",
            code_value_of(
                builder, code_none(builder, loc(builder)), code_value_value(builder, builder.use("__replace_target"))
            ),
        ),
        builder.let(
            "__replace_old",
            unwrap_method(
                builder,
                _values_operation(builder, "element_take_function", entry("cv", builder.use("__replace_bare_place"))),
                return_inner,
            ),
        ),
        builder.let(
            "__replace_drop",
            unwrap_method(
                builder,
                builder.call(
                    builder.module_builder.eval_drop_value(),
                    builder.record(
                        entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", builder.use("__replace_old"))
                    ),
                ),
                return_inner,
            ),
        ),
        builder.let(
            "__replace_put",
            unwrap_method(
                builder,
                _values_operation(
                    builder,
                    "element_put_function",
                    entry("place", builder.use("__replace_bare_place")),
                    entry(
                        "cv", code_value_of(builder, code_none(builder, loc(builder)), code_value_value(builder, value))
                    ),
                ),
                return_inner,
            ),
        ),
        leave(
            ok_code_value(
                builder,
                code_value_no_value(
                    builder,
                    unwrap_method(
                        builder,
                        code_sequence(
                            builder,
                            code_value_code(builder, builder.use("__replace_target")),
                            code_value_code(builder, value),
                            code_value_code(builder, builder.use("__replace_old")),
                            builder.use("__replace_drop"),
                            code_value_code(builder, builder.use("__replace_put")),
                        ),
                        return_inner,
                    ),
                ),
            )
        ),
    ]


def raw_place_refused(builder, type_):
    """eresult(code value): the refusal of a plain assignment to a raw place (memory reached through a pointer: a
    pointer's element, a field of one, a global) of the type `type_`, whose values drop: nothing tracks whether the
    place holds a value, so the assignment can neither drop the old one nor know there is none; values.atz's
    `element_take` (the old value out, the caller's to drop) and `element_put` (the new one into a place holding none)
    are the operations."""
    return error_code_value(
        builder,
        loc(builder),
        builder.concatenate(
            builder.string("a value of "),
            type_description(builder, type_),
            builder.string(
                " (which drops) cannot be assigned to a raw place: take the old value out with values.element_take"
                " and put the new one in with values.element_put"
            ),
        ),
    )


def composite_store_whole(builder, module):
    """The end of a composite type's `set` when the target is not a composite binding's use: the value is stored
    whole (the target's `host_set`, `module` its module). When a component drops, the target is a raw place (a dropping
    composite binds part by part; an element in its container's storage is its view and a mutable borrow's place is
    replaced through the borrow, `replace_in_place`): the assignment is refused (`raw_place_refused`)."""
    return [
        builder.if_only(any_element_drops(builder), return_method(builder, raw_place_refused(builder, outer(builder)))),
        builder.return_(host_set_whole(builder, module)),
    ]


def composite_element(builder, out, object_name):
    """values.atz's element aspect of the composite type `object_name` (answered when a component drops): used in its
    container's storage, the element is its view (elem_view.atz, imported as `elem_view`); put, each part goes into
    its component's place (the record aspect's `take_fields` on the place: the component places in place) through
    the part type's own `put` (assigning would drop what the storage holds); taken, the place is read as the
    composite value (its components the caller's to drop)."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.use("element_aspect"),
            entry(
                "use",
                body(
                    builder,
                    builder.return_(
                        ok_code_value(
                            builder,
                            retag_values(
                                builder,
                                argument(builder, "cv"),
                                builder.call(
                                    builder.lower(builder.field(builder.use("elem_view"), "of")), outer(builder)
                                ),
                            ),
                        )
                    ),
                ),
            ),
            entry(
                "put",
                body(
                    builder,
                    # The value's code, then each part put into its component's place through the part type's own
                    # element aspect (an assignment would drop what the empty storage holds); a part held in the
                    # type has no place.
                    # the value as the composite (a conversion: a binding's use moves), its parts
                    builder.let(
                        "put_value",
                        unwrap_code_value_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "cv")),
                        ),
                    ),
                    builder.let(
                        "put_fields",
                        interface_call(
                            builder,
                            aspect_interface(builder, "record"),
                            "take_fields",
                            builder.field(
                                aspect_lookup(
                                    builder, xx(builder), outer(builder), aspect_interface(builder, "record")
                                ),
                                "value",
                            ),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("value", code_value_value(builder, builder.use("put_value"))),
                            ),
                        ),
                    ),
                    # the place's code once (the component places are reached from it without it); the component
                    # places through the record aspect (in place, nothing dropped: the field aspect treats a
                    # composite it reads as a temporary whose other components drop)
                    builder.let(
                        "put_codes",
                        builder.list_new(
                            code_type(builder),
                            code_value_code(builder, argument(builder, "place")),
                            code_value_code(builder, builder.use("put_value")),
                        ),
                    ),
                    builder.let(
                        "put_bare_place",
                        code_value_of(
                            builder,
                            code_none(builder, loc(builder)),
                            code_value_value(builder, argument(builder, "place")),
                        ),
                    ),
                    builder.let(
                        "put_places",
                        interface_call(
                            builder,
                            aspect_interface(builder, "record"),
                            "take_fields",
                            builder.field(
                                aspect_lookup(
                                    builder, xx(builder), outer(builder), aspect_interface(builder, "record")
                                ),
                                "value",
                            ),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("value", code_value_value(builder, builder.use("put_bare_place"))),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.use("put_fields"),
                        "put_entry",
                        builder.sequence(
                            builder.let(
                                "put_part",
                                unwrap_code_value_method(builder, builder.field(builder.use("put_entry"), "value")),
                            ),
                            builder.let(
                                "put_place",
                                unwrap_code_value_method(
                                    builder,
                                    builder.call_method(
                                        builder.use("put_places"), "get", builder.field(builder.use("put_entry"), "key")
                                    ),
                                ),
                            ),
                            builder.if_only(
                                builder.call(
                                    builder.lower(builder.field(builder.use("values"), "is_dynamic_value")),
                                    builder.record(
                                        entry("xx", xx(builder)),
                                        entry("loc", loc(builder)),
                                        entry("cv", builder.use("put_place")),
                                    ),
                                ),
                                builder.sequence(
                                    builder.let(
                                        "put_result",
                                        unwrap_code_value_method(
                                            builder,
                                            builder.call(
                                                builder.lower(
                                                    builder.field(builder.use("values"), "element_put_function")
                                                ),
                                                builder.record(
                                                    entry("xx", xx(builder)),
                                                    entry("loc", loc(builder)),
                                                    entry("place", builder.use("put_place")),
                                                    entry("cv", builder.use("put_part")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.push(
                                        builder.use("put_codes"), code_value_code(builder, builder.use("put_result"))
                                    ),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(
                        ok_code_value(
                            builder,
                            code_value_no_value(
                                builder,
                                unwrap_method(
                                    builder,
                                    interface_call(
                                        builder,
                                        builder.module_builder.eval_target(),
                                        "seq",
                                        builder.field(xx(builder), "target"),
                                        builder.record(
                                            entry("loc", loc(builder)), entry("entries", builder.use("put_codes"))
                                        ),
                                    ),
                                    builder.module_builder.types_code_value(),
                                ),
                            ),
                        )
                    ),
                ),
            ),
            entry("take", body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv"))))),
        )
    )


def composite_binding(builder, out, prefix, components_of, place_type=None):
    """The binding of a register target's composite whose components drop (`<prefix>composite_binding{type, parts}` and
    its setter `<prefix>composite_setter`): each component is bound through its own type's bind aspect (`parts`, in the
    composite's component order), so an owned component tracks its own moves. A use composes the parts' uses into the
    composite value `components_of(type, uses)` (the target's composite of component code values): a field reads the
    part's use (an owned part's reference: a borrow of it), consuming the whole consumes every part. A part's setter is
    a handle through the composite's: it reads the composite binding as it is in the context used and replaces its part
    in it, so several parts changing through one use (a whole move) all keep their changes, and a fork's use works on
    the fork's own binding; drop, fork and merge go part by part (the drops last first). With `place_type` the binding
    has a `place` (the target's one slot of the composite, its parts places within it) and a use is `components_of(type,
    uses, place)`.
    """
    binding = prefix + "composite_binding"
    setter = prefix + "composite_setter"
    binding_type = builder.module_builder.eval_binding()
    from_type = builder.module_builder.builtin("eval", "binding_setter")
    parts_list_type = builder.list_type(binding_type)
    place_fields = [] if place_type is None else [entry("place", place_type)]
    define_object(
        builder,
        out,
        binding,
        "composite binding",
        builder.record(entry("type", eval_type(builder)), entry("parts", parts_list_type), *place_fields),
    )
    if place_type is not None:
        accessor(builder, out, binding, "place", place_type)

    def kept_place(of):
        """The place field of the binding `of` (a binding object expression) carried into a rebuilt one."""
        return [] if place_type is None else [entry("place", builder.call_method(of, "place", builder.tuple()))]

    def use_of(uses):
        if place_type is None:
            return components_of(inner_field(builder, "type"), uses)
        return components_of(inner_field(builder, "type"), uses, inner_field(builder, "place"))

    define_object(
        builder,
        out,
        setter,
        "composite part setter",
        builder.record(
            entry("setter", from_type), entry("type", eval_type(builder)), entry("index", int_type(builder))
        ),
    )
    accessor(builder, out, binding, "parts", parts_list_type)
    out.append(
        builder.implement_interface(
            builder.use(binding),
            builder.field(builder.use("values"), "binding_parts"),
            entry("binding_parts", inner_field(builder, "parts")),
        )
    )

    def context_record(*fields):
        return builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), *fields)

    out.append(
        builder.implement_interface(
            builder.use(binding),
            binding_type,
            entry(
                "use",
                body(
                    builder,
                    builder.let("uses", builder.list_new(code_value_type(builder))),
                    count_let(builder, "use_index"),
                    builder.foreach(
                        inner_field(builder, "parts"),
                        "part_binding",
                        builder.sequence(
                            builder.push(
                                builder.use("uses"),
                                unwrap_method(
                                    builder,
                                    interface_call(
                                        builder,
                                        binding_type,
                                        "use",
                                        builder.use("part_binding"),
                                        context_record(
                                            entry(
                                                "setter",
                                                construct(
                                                    builder,
                                                    setter,
                                                    entry("setter", argument(builder, "setter")),
                                                    entry("type", inner_field(builder, "type")),
                                                    entry("index", builder.field(builder.use("use_index"), "value")),
                                                ),
                                            ),
                                            entry("code", code_none(builder, loc(builder))),
                                        ),
                                    ),
                                    code_value_type(builder),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("use_index"), "value")),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            code_value_type(builder),
                            code_value_of(builder, argument(builder, "code"), use_of(builder.use("uses"))),
                        )
                    ),
                ),
            ),
            entry(
                "drop",
                body(
                    builder,
                    builder.let("codes", builder.list_new(code_type(builder))),
                    builder.foreach(
                        inner_field(builder, "parts"),
                        "part_binding",
                        builder.push(
                            builder.use("codes"),
                            unwrap_method(
                                builder,
                                interface_call(
                                    builder, binding_type, "drop", builder.use("part_binding"), context_record()
                                ),
                                code_type(builder),
                            ),
                        ),
                    ),
                    *reversed_codes(builder, builder.use("codes")),
                    builder.return_(
                        interface_call(
                            builder,
                            builder.module_builder.eval_target(),
                            "seq",
                            builder.field(xx(builder), "target"),
                            builder.record(entry("loc", loc(builder)), entry("entries", builder.use("reversed_codes"))),
                        )
                    ),
                ),
            ),
            entry(
                "fork",
                builder.sequence(
                    builder.let("forked", builder.list_new(binding_type)),
                    builder.foreach(
                        inner_field(builder, "parts"),
                        "part_binding",
                        builder.push(
                            builder.use("forked"), fork_inner(builder, binding_type, builder.use("part_binding"))
                        ),
                    ),
                    builder.return_(
                        construct(
                            builder,
                            binding,
                            entry("type", inner_field(builder, "type")),
                            entry("parts", builder.use("forked")),
                            *kept_place(outer(builder)),
                        )
                    ),
                ),
            ),
            entry(
                "merge",
                body(
                    builder,
                    builder.let("merged", builder.list_new(binding_type)),
                    count_let(builder, "merge_index"),
                    builder.foreach(
                        inner_field(builder, "parts"),
                        "part_binding",
                        builder.sequence(
                            builder.let("other_parts", builder.list_new(binding_type)),
                            builder.foreach(
                                argument(builder, "others"),
                                "other_binding",
                                builder.push(
                                    builder.use("other_parts"),
                                    builder.call_method(
                                        builder.call_method(
                                            reinterpret(builder, builder.use("other_binding"), binding),
                                            "parts",
                                            builder.tuple(),
                                        ),
                                        "get",
                                        builder.field(builder.use("merge_index"), "value"),
                                    ),
                                ),
                            ),
                            builder.push(
                                builder.use("merged"),
                                unwrap_method(
                                    builder,
                                    interface_call(
                                        builder,
                                        binding_type,
                                        "merge",
                                        builder.use("part_binding"),
                                        context_record(entry("others", builder.use("other_parts"))),
                                    ),
                                    binding_type,
                                ),
                            ),
                            builder.increment(builder.field(builder.use("merge_index"), "value")),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            binding_type,
                            construct(
                                builder,
                                binding,
                                entry("type", inner_field(builder, "type")),
                                entry("parts", builder.use("merged")),
                                *kept_place(outer(builder)),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(setter),
            from_type,
            entry(
                "get",
                builder.match_of(
                    setter_get(builder, inner_field(builder, "setter")),
                    "__composite_binding",
                    None,
                    entry("none", builder.option_none(binding_type)),
                    entry(
                        "some",
                        builder.option_some(
                            binding_type,
                            builder.call_method(
                                builder.call_method(
                                    reinterpret(builder, builder.use("__composite_binding"), binding),
                                    "parts",
                                    builder.tuple(),
                                ),
                                "get",
                                inner_field(builder, "index"),
                            ),
                        ),
                    ),
                ),
            ),
            entry(
                "set",
                builder.match_of(
                    setter_get(builder, inner_field(builder, "setter")),
                    "__composite_binding",
                    None,
                    entry("none", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
                    entry(
                        "some",
                        builder.module_builder.labeled(
                            "composite_set",
                            builder.sequence(
                                builder.let("replaced", builder.list_new(binding_type)),
                                count_let(builder, "part_index"),
                                builder.foreach(
                                    builder.call_method(
                                        reinterpret(builder, builder.use("__composite_binding"), binding),
                                        "parts",
                                        builder.tuple(),
                                    ),
                                    "part_binding",
                                    builder.sequence(
                                        builder.push(
                                            builder.use("replaced"),
                                            builder.if_else(
                                                builder.equal(
                                                    builder.field(builder.use("part_index"), "value"),
                                                    inner_field(builder, "index"),
                                                ),
                                                argument(builder, "new_binding"),
                                                builder.use("part_binding"),
                                            ),
                                        ),
                                        builder.increment(builder.field(builder.use("part_index"), "value")),
                                    ),
                                ),
                                builder.module_builder.return_to(
                                    "composite_set",
                                    interface_call(
                                        builder,
                                        from_type,
                                        "set",
                                        inner_field(builder, "setter"),
                                        context_record(
                                            entry(
                                                "new_binding",
                                                construct(
                                                    builder,
                                                    binding,
                                                    entry("type", inner_field(builder, "type")),
                                                    entry("parts", builder.use("replaced")),
                                                    *kept_place(
                                                        reinterpret(
                                                            builder, builder.use("__composite_binding"), binding
                                                        )
                                                    ),
                                                ),
                                            ),
                                            entry("drop_modified", argument(builder, "drop_modified")),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        )
    )


def components_drop(builder, value, parts_of):
    """Statements opening a composite's drop: when the composite value `value` (the target's value object) is made of
    component code values (`parts_of(comps)`, `comps` the source's payload), they drop last first after the value's
    own code, and the method returns."""
    return [
        builder.match_of(
            builder.call_method(value, "source", builder.tuple()),
            "__drop_source",
            builder.sequence(),
            entry(
                "comps",
                builder.sequence(
                    builder.let("drop_component_codes", builder.list_new(code_type(builder))),
                    builder.foreach(
                        parts_of(builder.use("__drop_source")),
                        "drop_component",
                        builder.push(
                            builder.use("drop_component_codes"),
                            unwrap_method(
                                builder,
                                builder.call(
                                    builder.module_builder.eval_drop_value(),
                                    builder.record(
                                        entry("xx", xx(builder)),
                                        entry("loc", loc(builder)),
                                        entry("cv", builder.use("drop_component")),
                                    ),
                                ),
                                code_type(builder),
                            ),
                        ),
                    ),
                    *reversed_codes(builder, builder.use("drop_component_codes")),
                    builder.let(
                        "drop_all_codes",
                        builder.list_new(code_type(builder), code_value_code(builder, argument(builder, "cv"))),
                    ),
                    builder.foreach(
                        builder.use("reversed_codes"),
                        "reversed_code",
                        builder.push(builder.use("drop_all_codes"), builder.use("reversed_code")),
                    ),
                    return_method(
                        builder,
                        builder.eresult_ok(
                            code_type(builder),
                            unwrap_method(
                                builder,
                                interface_call(
                                    builder,
                                    builder.module_builder.eval_target(),
                                    "seq",
                                    builder.field(xx(builder), "target"),
                                    builder.record(
                                        entry("loc", loc(builder)), entry("entries", builder.use("drop_all_codes"))
                                    ),
                                ),
                                code_type(builder),
                            ),
                        ),
                    ),
                ),
            ),
        )
    ]


def view_body(builder, is_target, value_of, type_of_value, components_of, parts_of):
    """The body of a register target's `host_view{xx, loc, cv}` (values.atz's `view_aspect` for its composites): a
    composite of component code values comes back with each component viewed through its own type's `view_aspect` when
    it has one (an owned part's reference reads as its owner-typed value, nothing moves) and as it is otherwise; a
    materialized value, or any other, is itself. Helpers as `settle_body`'s."""
    view_aspect = builder.lower(builder.field(builder.use("values"), "view_aspect"))
    return body(
        builder,
        builder.if_only(
            builder.not_(is_target(argument(builder, "cv"))), return_method(builder, argument(builder, "cv"))
        ),
        builder.let("view_value", value_of(argument(builder, "cv"))),
        builder.match_of(
            builder.call_method(builder.use("view_value"), "source", builder.tuple()),
            "view_source",
            builder.sequence(),
            entry(
                "comps",
                builder.sequence(
                    builder.let("view_parts", builder.list_new(code_value_type(builder))),
                    builder.foreach(
                        parts_of(builder.use("view_source")),
                        "view_part",
                        builder.sequence(
                            builder.let(
                                "view_part_aspect",
                                aspect_lookup(
                                    builder,
                                    xx(builder),
                                    code_value_value_type(builder, builder.use("view_part")),
                                    view_aspect,
                                ),
                            ),
                            builder.push(
                                builder.use("view_parts"),
                                builder.if_else(
                                    builder.field(builder.use("view_part_aspect"), "is_some"),
                                    must_ok(
                                        builder,
                                        interface_call(
                                            builder,
                                            view_aspect,
                                            "view",
                                            builder.field(builder.use("view_part_aspect"), "value"),
                                            builder.record(
                                                entry("xx", xx(builder)),
                                                entry("loc", loc(builder)),
                                                entry("cv", builder.use("view_part")),
                                            ),
                                        ),
                                    ),
                                    builder.use("view_part"),
                                ),
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            components_of(
                                type_of_value(builder.use("view_value")),
                                builder.use("view_parts"),
                                builder.use("view_source"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        builder.return_(argument(builder, "cv")),
    )


def settle_body(builder, is_target, value_of, type_of_value, components_of, parts_of, tuple_interface):
    """The body of a register target's `host_settle{xx, loc, cv}`: a composite of component code values (a composite
    binding's use holds its parts as they were read: an owned part's reference) comes back with each component cast to
    its component type (an owned reference moves out of its binding) and settled in turn, so it materializes from the
    target's values; any other value comes back as it is. `is_target(code_value)` tells the target's values,
    `value_of(code_value)` the value object, `type_of_value(value)` its type, `parts_of(comps)` a composite's parts
    (`comps` the source's payload), `components_of(type, parts, comps)` makes the composite of new parts as `comps` was
    (at its place), `tuple_interface` names the composite types' interface (its `elements`)."""
    return body(
        builder,
        builder.if_only(
            builder.not_(is_target(argument(builder, "cv"))), return_method(builder, argument(builder, "cv"))
        ),
        builder.let("settle_value", value_of(argument(builder, "cv"))),
        builder.match_of(
            builder.call_method(builder.use("settle_value"), "source", builder.tuple()),
            "settle_source",
            builder.sequence(),
            entry(
                "comps",
                builder.sequence(
                    builder.let(
                        "settle_elements",
                        aspect_call(
                            builder,
                            xx(builder),
                            type_of_value(builder.use("settle_value")),
                            tuple_interface,
                            "elements",
                        ),
                    ),
                    builder.let("settle_parts", builder.list_new(code_value_type(builder))),
                    count_let(builder, "settle_index"),
                    builder.foreach(
                        parts_of(builder.use("settle_source")),
                        "settle_part",
                        builder.sequence(
                            builder.let(
                                "settle_cast",
                                must_ok(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        builder.call_method(
                                            builder.use("settle_elements"),
                                            "get",
                                            builder.field(builder.use("settle_index"), "value"),
                                        ),
                                        builder.use("settle_part"),
                                    ),
                                ),
                            ),
                            builder.push(
                                builder.use("settle_parts"),
                                host_call_record(
                                    builder,
                                    "host_settle",
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("cv", builder.use("settle_cast")),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("settle_index"), "value")),
                        ),
                    ),
                    return_method(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            components_of(
                                type_of_value(builder.use("settle_value")),
                                builder.use("settle_parts"),
                                builder.use("settle_source"),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        builder.return_(argument(builder, "cv")),
    )


# --- shared by the targets with the value model over an instruction list (js, java) ---


def target_value_type(
    builder,
    out,
    object_name,
    description,
    type_marker,
    type_fields,
    marker,
    aspect_ids,
    can_cast_from,
    cast_from,
    is_equal_,
    marker_fields,
    exporter,
    cast_to,
    binding_object,
    implementations,
):
    """A target value type: `description`, its own identity `marker` (implemented with `marker_fields`), the target's
    type marker `type_marker` (implemented with `type_fields`), `bind`, `initial_bind` (a parameter's slot, a
    `binding_object`, is its binding), `set` and the reference aspect (`implementations`: the target's `(builder, out,
    object_name)` functions implementing bind, set and reference), plus `aspect_ids` (implemented by the caller);
    `cast_to`: its (`can_cast_to`, `cast_to`) bodies when its values convert to other types."""
    self_type(
        builder,
        out,
        object_name,
        description,
        builder.aspect_dispatch(
            lower_use(builder, type_marker + "_id"),
            lower_use(builder, marker + "_id"),
            aspect_id(builder, "bind"),
            aspect_id(builder, "initial_bind"),
            aspect_id(builder, "set"),
            aspect_id(builder, "reference"),
            *aspect_ids,
        ),
        can_cast_from,
        cast_from,
        *(cast_to or (no_cast_to(builder), cast_to_panic(builder))),
        is_equal_,
        exporter,
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, marker),
            *[entry(name, value) for name, value in marker_fields],
        )
    )
    out.append(builder.implement_interface(builder.use(object_name), object_type(builder, type_marker), *type_fields))
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_initial_bind(),
            entry(
                "initial_bind",
                builder.eresult_ok(
                    builder.module_builder.eval_binding(),
                    reinterpret(builder, argument(builder, "slot"), binding_object),
                ),
            ),
        )
    )
    for implementation in implementations:
        implementation(builder, out, object_name)


def stand_in_dispatch(builder, own_marker, held, identity_markers, identity_name):
    """The aspects of a type standing in for the type `held` (a declaration, a dependency): its own marker, none of
    the identity markers `identity_markers` (the module function `identity_name`, `_identity_marker`), and every other
    aspect of `held`."""
    return builder.module_builder.if_of(
        [
            (
                builder.equal(argument(builder, "key"), lower_use(builder, own_marker + "_id")),
                builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
            ),
            (
                module_function_call(
                    builder,
                    _identity_marker(builder, identity_markers, identity_name),
                    entry("key", argument(builder, "key")),
                ),
                builder.option_none(builder.module_builder.types_aspect()),
            ),
        ],
        type_aspect(builder, xx(builder), held, argument(builder, "key")),
    )


def _identity_marker(builder, identity_markers, name):
    """The module function `name`: whether the aspect key `key` (a unique) is one of the identity markers
    `identity_markers`."""

    def identifies():
        identifier = builder.equal(argument(builder, "key"), lower_use(builder, identity_markers[0] + "_id"))
        for marker in identity_markers[1:]:
            identifier = or_bool(
                builder, identifier, builder.equal(argument(builder, "key"), lower_use(builder, marker + "_id"))
            )
        return body(builder, builder.return_(identifier))

    return module_function(
        builder,
        name,
        [("key", functools.partial(unique_type, builder))],
        functools.partial(bool_type, builder),
        identifies,
    )


def temporary_place_value(builder, object_name, type_, key, main, temporary, place):
    """A target value object `object_name {type, <key>, temp, place}`: `main` under `key` (the expression reading
    the value, where it is); `temporary`: a fresh variable of its own (a binding reuses it); `place`: assignable."""
    temporary_expression = builder.boolean(temporary) if isinstance(temporary, bool) else temporary
    place_expression = builder.boolean(place) if isinstance(place, bool) else place
    return construct(
        builder,
        object_name,
        entry("type", type_),
        entry(key, main),
        entry("temp", temporary_expression),
        entry("place", place_expression),
    )


def reference_implementation_kept(builder, out, object_name, slot, label, where, value_of, unplaced):
    """The value model's reference aspect for `object_name` (`reference_value_implementation`): a place is a value
    whose object (`value_of(cv)`) says so; a kept reference is the same value no longer a place
    (`unplaced(value_object)`)."""

    def kept():
        return ok_code_value(
            builder,
            code_value_of(
                builder, code_value_code(builder, argument(builder, "cv")), unplaced(value_of(argument(builder, "cv")))
            ),
        )

    reference_value_implementation(
        builder,
        out,
        object_name,
        slot,
        label,
        lambda code_value: builder.call_method(value_of(code_value), "place", builder.tuple()),
        kept,
        where,
    )


def arm_statements(builder, code_value_name, fail, is_target, value_type_of, store):
    """Appends an arm's code to `arm_out` and, for a valued arm, its value converted to the arms' type (the first
    valued arm's, `arms_first_valued`; `value_type_of(type_)` the type a declaration's value has) stored into the
    result by `store(arm_value)` (statements); tracks the arms' state (`arms_state`)."""
    valued = code_value_has_value(builder, builder.use(code_value_name))
    return builder.sequence(
        builder.if_only(
            builder.not_(valued),
            append_code(builder, builder.use("arm_out"), code_value_code(builder, builder.use(code_value_name))),
        ),
        builder.if_only(
            valued,
            builder.sequence(
                arms_first_valued(
                    builder,
                    value_type_of(code_value_value_type(builder, builder.use(code_value_name))),
                    builder.if_only(
                        builder.not_(is_target(builder.use(code_value_name))),
                        fail("the first valued branch must yield a value of the target"),
                    ),
                ),
                builder.let(
                    "arm_value",
                    unwrap_or(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.field(builder.use("arms_state"), "type", "value"),
                            builder.use(code_value_name),
                        ),
                        fail,
                    ),
                ),
                append_code(builder, builder.use("arm_out"), code_value_code(builder, builder.use("arm_value"))),
                *store(builder.use("arm_value")),
            ),
        ),
        builder.if_only(
            and_bool(
                builder, builder.not_(valued), builder.not_(code_value_ended(builder, builder.use(code_value_name)))
            ),
            builder.module_builder.set(builder.field(builder.use("arms_state"), "no_value"), bool_true(builder)),
        ),
        builder.if_only(
            builder.not_(code_value_ended(builder, builder.use(code_value_name))),
            builder.module_builder.set(builder.field(builder.use("arms_state"), "ended"), bool_false(builder)),
        ),
    )


def function_dependency_type(
    builder, out, object_name, target, marker, cell_object, fields, dispatch, dependency_kind, value_of, separator
):
    """A function dependency type `object_name` (`fields`: its `id`, `name`, `parameters`, `type`, `cell`),
    module-free: its values are empties standing in for `type` (`dispatch`); used in a body, the builder records the
    cell and it is the symbol by identity (`value_of(type_, symbol)`: the target's value object); declared and
    implemented through `dependency_declare_implementation`, compiling with `dependency_kind`."""
    define_object(
        builder,
        out,
        object_name,
        target + " function dependency",
        builder.record(*[entry(field_name, field_type) for field_name, field_type in fields]),
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, marker),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in fields],
        )
    )
    self_type(
        builder,
        out,
        object_name,
        builder.concatenate(
            builder.string(target + " function dependency "),
            inner_field(builder, "name"),
            builder.string(": "),
            type_description(builder, inner_field(builder, "type")),
        ),
        dispatch,
        can_cast_from_self(builder),
        cast_from_self(builder),
        body(
            builder,
            builder.return_(
                or_bool(
                    builder,
                    is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                    type_can_cast_from(
                        builder, xx(builder), loc(builder), argument(builder, "dest_type"), inner_field(builder, "type")
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "dest_type")),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            builder.let("module", target_module_of(builder)),
            builder.if_only(
                builder.not_(
                    builder.equal(
                        builder.field(
                            builder.call_method(inner_field(builder, "cell"), "errs", builder.tuple()), "len"
                        ),
                        builder.int_of(0),
                    )
                ),
                return_method(
                    builder,
                    builder.eresult_errors(
                        code_value_type(builder),
                        builder.call_method(inner_field(builder, "cell"), "errs", builder.tuple()),
                    ),
                ),
            ),
            builder.call_method(
                builder.use("module"),
                "use_cell",
                builder.record(entry("cell", inner_field(builder, "cell")), entry("loc", loc(builder))),
            ),
            builder.let(
                "symbol", symbol_of(builder, inner_field(builder, "name"), inner_field(builder, "id"), separator)
            ),
            builder.return_(
                cast_value(
                    builder,
                    xx(builder),
                    loc(builder),
                    argument(builder, "dest_type"),
                    code_value_of(
                        builder,
                        code_value_code(builder, argument(builder, "cv")),
                        value_of(inner_field(builder, "type"), builder.use("symbol")),
                    ),
                )
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), marker),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), marker, "id"),
                    ),
                )
            ),
        ),
    )
    dependency_declare_implementation(
        builder,
        out,
        object_name,
        target,
        declare_fields=(
            entry("cell", cell_new(builder, cell_object, builder.use("__function_id"), argument(builder, "name"))),
        ),
        compile_body=lambda builder, field: dependency_compile(
            builder,
            dependency_kind,
            field,
            lambda errors: builder.sequence(builder.call_method(field("cell"), "set_errs", errors), builder.sequence()),
        ),
    )


def raise_types(builder, out, target, prefix, binding_object, throw_call, panic_call):
    """`throw` and `panic` of a target: callable types whose value is `()` cast to them (`<prefix>throw`,
    `<prefix>panic`; markers `<prefix>throw_interface`, `<prefix>panic_interface`), with the function aspects
    `throw_call` and `panic_call` (bodies)."""
    for object_name, description in [(prefix + "throw", target + " throw"), (prefix + "panic", target + " panic")]:
        marker = object_name + "_interface"
        self_type(
            builder,
            out,
            object_name,
            builder.string(description),
            builder.aspect_dispatch(
                lower_use(builder, marker + "_id"), aspect_id(builder, "function"), aspect_id(builder, "bind")
            ),
            no_cast_from(builder),
            cast_from_panic(builder),
            no_cast_to(builder),
            cast_to_panic(builder),
            body(builder, builder.return_(has_aspect(builder, xx(builder), argument(builder, "other"), marker))),
        )
        out.append(builder.implement_interface(builder.use(object_name), object_type(builder, marker)))
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                builder.module_builder.eval_aspect_bind(),
                entry("bind", bind_empty(builder, binding_object)),
            )
        )
    for object_name, call in [(prefix + "throw", throw_call), (prefix + "panic", panic_call)]:
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                aspect_interface(builder, "function"),
                entry("call", call),
                entry("exception_type", builder.option_type_lowered_none()),
            )
        )


def target_module_of(builder):
    """The module of the target in the context (its `module` method), for a type's aspect body: `xx.target` is this
    target's (the type is one of its)."""
    return builder.call_method(
        builder.call(
            builder.module_builder.must_reinterpret(),
            builder.tuple(builder.field(xx(builder), "target"), builder.lower(builder.use("target_object_type"))),
        ),
        "module",
        builder.tuple(),
    )


def arms_layout(module, instructions_new_, arms_function):
    """A target's structured arms layout (for `if_arms`/`match_arms`): `module(builder)` bound to `module`, a fresh
    `out` (`instructions_new_(builder)`), the statements `preceding`, then the call of the module function
    `arms_function(builder)` over `arms` and `else_arm` (`cast`: whether each condition is converted to bool there)."""

    def layout(builder, *preceding, cast_conditions):
        return body(
            builder,
            builder.let("module", module(builder)),
            builder.let("out", instructions_new_(builder)),
            *preceding,
            builder.return_(
                module_function_call(
                    builder,
                    arms_function(builder),
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("module", builder.use("module")),
                    entry("out", builder.use("out")),
                    entry("arms", builder.use("arms")),
                    entry("else_arm", builder.use("else_arm")),
                    entry("cast", bool_true(builder) if cast_conditions else bool_false(builder)),
                )
            ),
        )

    return layout


def if_arms(builder, layout):
    """The `if` hook over a target's `layout(builder, *preceding, cast_conditions)` (a structured arms layout over
    `arms`, a list of `{condition, body}`, and `else_arm`, the optional else body)."""
    return layout(
        builder,
        builder.let(
            "arms",
            builder.list_new(
                builder.record(entry("condition", code_value_type(builder)), entry("body", code_value_type(builder)))
            ),
        ),
        builder.foreach(
            argument(builder, "conditions"),
            "condition_body",
            push(
                builder,
                builder.use("arms"),
                builder.record(
                    entry("condition", builder.field(builder.use("condition_body"), "condition")),
                    entry("body", builder.field(builder.use("condition_body"), "body")),
                ),
            ),
        ),
        builder.let("else_arm", argument(builder, "else")),
        cast_conditions=False,
    )


def match_arms(builder, layout, label):
    """`match` over a target's `layout` (as `if_arms`): the base's code once (appended to `out`), then the cases'
    tags (each test a bool); the else arm is the fallback or, without one, the last case."""
    fallback = argument(builder, "fallback")
    return layout(
        builder,
        builder.if_only(
            builder.not_(code_value_has_value(builder, argument(builder, "base"))),
            return_method(builder, error_code_value(builder, loc(builder), label + ": match: the value has no value")),
        ),
        append_code(builder, builder.use("out"), code_value_code(builder, argument(builder, "base"))),
        builder.let(
            "arms",
            builder.list_new(
                builder.record(entry("condition", code_value_type(builder)), entry("body", code_value_type(builder)))
            ),
        ),
        count_let(builder, "case_count"),
        count_loop(builder, "case_count", argument(builder, "cases")),
        builder.let("else_bodies", builder.map_new(string_type(builder), code_value_type(builder))),
        builder.let("case_index", builder.record(entry("value", builder.int_of(0)))),
        builder.foreach(
            argument(builder, "cases"),
            "case",
            builder.sequence(
                builder.increment(builder.field(builder.use("case_index"), "value")),
                builder.if_else(
                    and_bool(
                        builder,
                        builder.not_(builder.field(fallback, "is_some")),
                        builder.equal(
                            builder.field(builder.use("case_index"), "value"),
                            builder.field(builder.use("case_count"), "value"),
                        ),
                    ),
                    builder.call_method(
                        builder.use("else_bodies"),
                        "put",
                        builder.tuple(builder.string("else"), builder.field(builder.use("case"), "body")),
                    ),
                    push(
                        builder,
                        builder.use("arms"),
                        builder.record(
                            entry("condition", builder.field(builder.use("case"), "test")),
                            entry("body", builder.field(builder.use("case"), "body")),
                        ),
                    ),
                ),
            ),
        ),
        builder.let(
            "else_arm",
            builder.if_else(
                builder.field(fallback, "is_some"),
                fallback,
                builder.option_some(
                    code_value_type(builder),
                    builder.call_method(builder.use("else_bodies"), "get", builder.string("else")),
                ),
            ),
        ),
        cast_conditions=True,
    )
