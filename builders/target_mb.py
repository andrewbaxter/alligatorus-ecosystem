"""Helpers shared by the target ecosystem modules (llvm, wasi, js, glsl, webidl, ...)."""

from . import fails
from . import fails as fails_mod
from collections import namedtuple
from dataclasses import dataclass

from .eco_mb import entry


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
    """The canonical texts of the constkeys `keys` joined by `sep`, for messages and descriptions."""
    return builder.module_builder.labeled(
        "__kj",
        builder.sequence(
            builder.let("__kjt", builder.list_new(string_type(builder))),
            builder.foreach(
                keys, "__kjk", push(builder, builder.use("__kjt"), key_string(builder, builder.use("__kjk")))
            ),
            builder.module_builder.return_to("__kj", builder.join(builder.use("__kjt"), separator)),
        ),
    )


def sys_raw(builder, value, key):
    """`value.[raw_key]()`: the plain under of a reference to an owned thing (destructor-sys.atz's `raw` field, by
    its key `key`, an expression for destructor-sys's `raw_key` at the use's level): sys layers only."""
    return builder.call(builder.module_builder.field(value, key), builder.tuple())


def sys_forget(builder, value, key):
    """`value.[forget_key]()`: an owned binding's plain under value, the binding marked moved (destructor-sys.atz's
    `forget` field, by its key `key`, an expression for destructor-sys's `forget_key`): sys layers only."""
    return builder.call(builder.module_builder.field(value, key), builder.tuple())


def sys_unchecked(builder, lifetimes, borrow_t):
    """Host expression: the unchecked type over the borrow type `borrow_t` (lifetimes-sys.atz's `lbun`, `lifetimes`
    an expression for the imported lifetimes-sys module): casting a plain value of the borrow's under type (one that
    does not drop) to it yields the borrow as a fresh root. Sys layers only: a pointer a foreign library hands out."""
    return builder.module_builder.as_(
        builder.call(builder.field(lifetimes, "lbun_new"), builder.record(entry("lb", borrow_t))),
        builder.module_builder.eval_type(),
    )


def key_equals(builder, key, name):
    """Whether the constkey `key` is the string key `name` (constkey equality)."""
    return builder.equal(key, builder.module_builder.as_(builder.string(name), builder.module_builder.types_constkey()))


def key_name(builder, key, fail, message):
    """The string the constkey `key` is (a declaration's key names something outside: a host member, a variant
    tag); any other kind of key leaves by `fail(msg)`."""
    return builder.match_of(
        builder.call(builder.eval_builtin("constkey_str"), key),
        "__kn",
        None,
        entry("some", builder.use("__kn")),
        entry("none", fail(message)),
    )


def member_index(builder, keys, key):
    """Host expression: the position of the constkey `key` among the keys `keys`, or -1."""
    return builder.module_builder.labeled(
        "__mx",
        builder.sequence(
            count_let(builder, "__mxn"),
            builder.foreach(
                keys,
                "__mxk",
                builder.sequence(
                    builder.if_only(
                        builder.equal(builder.use("__mxk"), key),
                        builder.module_builder.return_to("__mx", builder.field(builder.use("__mxn"), "v")),
                    ),
                    builder.increment(builder.field(builder.use("__mxn"), "v")),
                ),
            ),
            builder.module_builder.return_to("__mx", builder.int_of(-1)),
        ),
    )


def member_type(builder, keys, elements, key):
    """Host expression: an option of the type of the member `key` (a constkey) of the parallel lists `keys` and
    `elems` (the members' types, in the same order)."""
    return builder.module_builder.labeled(
        "__mt",
        builder.sequence(
            zip_lists(
                builder,
                keys,
                elements,
                "__mtk",
                "__mtt",
                eval_type(builder),
                builder.if_only(
                    builder.equal(builder.use("__mtk"), key),
                    builder.module_builder.return_to(
                        "__mt", builder.option_some(eval_type(builder), builder.use("__mtt"))
                    ),
                ),
            ),
            builder.module_builder.return_to("__mt", builder.option_none(eval_type(builder))),
        ),
    )


def member_types(builder, keys, elements):
    """Host expression: the types of the parallel lists `keys` and `elems` by key (a record aspect's
    `field_types`)."""
    return builder.module_builder.labeled(
        "__mts",
        builder.sequence(
            builder.let("__mtsm", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
            zip_lists(
                builder,
                keys,
                elements,
                "__mtsk",
                "__mtst",
                eval_type(builder),
                builder.call_method(
                    builder.use("__mtsm"), "put", builder.tuple(builder.use("__mtsk"), builder.use("__mtst"))
                ),
            ),
            builder.module_builder.return_to("__mts", builder.use("__mtsm")),
        ),
    )


def member_find_type(builder, element_type):
    """The result type of `member_find` over members of `elem_t`: the position `at` and the member `m`."""
    return builder.record(entry("at", int_type(builder)), entry("m", element_type))


def member_find(builder, members, element_type, key_of, key):
    """Host expression: an option of `{at, m}`, the position and the member of `members` (a list of `elem_t`) whose
    key `key_of(member)` (a constkey) is `key`."""
    out_t = member_find_type(builder, element_type)
    return builder.module_builder.labeled(
        "__mf",
        builder.sequence(
            count_let(builder, "__mfn"),
            builder.foreach(
                members,
                "__mfm",
                builder.sequence(
                    builder.if_only(
                        builder.equal(key_of(builder.use("__mfm")), key),
                        builder.module_builder.return_to(
                            "__mf",
                            builder.option_some(
                                out_t,
                                builder.record(
                                    entry("at", builder.field(builder.use("__mfn"), "v")),
                                    entry("m", builder.use("__mfm")),
                                ),
                            ),
                        ),
                    ),
                    builder.increment(builder.field(builder.use("__mfn"), "v")),
                ),
            ),
            builder.module_builder.return_to("__mf", builder.option_none(out_t)),
        ),
    )


def find_in(builder, list_, type_, bind, var, match):
    """Statements binding `bind.r` to the element of `list_` (of the type `typ()` builds, bound to `var`) satisfying
    `match(var)`, an option (the last such element when several do)."""
    return [
        builder.let(bind, builder.record(entry("r", builder.option_none(type_())))),
        builder.foreach(
            list_,
            var,
            builder.if_only(
                match(builder.use(var)),
                builder.module_builder.set(
                    builder.field(builder.use(bind), "r"), builder.option_some(type_(), builder.use(var))
                ),
            ),
        ),
    ]


def any_of(builder, list_, var, cond, label):
    """Whether an element of `list_` (bound to `var`) satisfies `cond` (a valued block labeled `lbl`)."""
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            builder.foreach(
                list_,
                var,
                builder.if_only(
                    cond,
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


def keys_equal(builder, list_a, list_b):
    """Host expression: whether the constkey lists `la` and `lb` are equal (same keys in the same order)."""
    return builder.module_builder.labeled(
        "__ke",
        builder.sequence(
            count_let(builder, "__kea"),
            count_loop(builder, "__kea", list_a),
            count_let(builder, "__keb"),
            count_loop(builder, "__keb", list_b),
            builder.if_only(
                builder.not_(
                    builder.equal(builder.field(builder.use("__kea"), "v"), builder.field(builder.use("__keb"), "v"))
                ),
                builder.module_builder.return_to("__ke", bool_false(builder)),
            ),
            zip_lists(
                builder,
                list_a,
                list_b,
                "__kex",
                "__key",
                builder.module_builder.types_constkey(),
                builder.if_only(
                    builder.not_(builder.equal(builder.use("__kex"), builder.use("__key"))),
                    builder.module_builder.return_to("__ke", bool_false(builder)),
                ),
            ),
            builder.module_builder.return_to("__ke", bool_true(builder)),
        ),
    )


def type_description(builder, type_):
    return interface_call_no_argument(builder, builder.module_builder.eval_type(), "desc", type_)


def round_up(builder, n, alignment):
    """`n` rounded up to a multiple of `al` (host ints)."""
    return builder.module_builder.operator_mul(
        builder.module_builder.operator_div(
            builder.module_builder.operator_add(n, builder.module_builder.operator_sub(alignment, builder.int_of(1))),
            alignment,
        ),
        alignment,
    )


def aggregate_layout_implementations(builder, out, object_name, elements_expression):
    """Implements values.atz's `size_i` and `align_i` for the aggregate type object `obj` over the component types
    `elems_expr`: each component at a multiple of its alignment, the whole padded to the largest (its alignment), as
    C lays out a struct. The method's argument is the context; a component without a size or alignment panics.
    """

    def walk(result):
        return builder.sequence(
            builder.let("__off", builder.record(entry("v", builder.int_of(0)))),
            builder.let("__al", builder.record(entry("v", builder.int_of(1)))),
            builder.foreach(
                elements_expression,
                "__et",
                builder.sequence(
                    builder.let(
                        "__sk",
                        aspect_lookup(
                            builder,
                            builder.use("arg"),
                            builder.use("__et"),
                            builder.lower(builder.field(builder.use("values"), "size_i")),
                        ),
                    ),
                    builder.let(
                        "__ak",
                        aspect_lookup(
                            builder,
                            builder.use("arg"),
                            builder.use("__et"),
                            builder.lower(builder.field(builder.use("values"), "align_i")),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(
                            and_bool(
                                builder,
                                builder.field(builder.use("__sk"), "is_some"),
                                builder.field(builder.use("__ak"), "is_some"),
                            )
                        ),
                        builder.module_builder.panic(
                            builder.concatenate(
                                builder.string("tuple component "),
                                type_description(builder, builder.use("__et")),
                                builder.string(" has no size or alignment"),
                            )
                        ),
                    ),
                    builder.let(
                        "__ea",
                        interface_call(
                            builder,
                            builder.lower(builder.field(builder.use("values"), "align_i")),
                            "align",
                            builder.field(builder.use("__ak"), "value"),
                            builder.use("arg"),
                        ),
                    ),
                    builder.let(
                        "__es",
                        interface_call(
                            builder,
                            builder.lower(builder.field(builder.use("values"), "size_i")),
                            "size",
                            builder.field(builder.use("__sk"), "value"),
                            builder.use("arg"),
                        ),
                    ),
                    builder.module_builder.set(
                        builder.field(builder.use("__off"), "v"),
                        builder.module_builder.operator_add(
                            round_up(builder, builder.field(builder.use("__off"), "v"), builder.use("__ea")),
                            builder.use("__es"),
                        ),
                    ),
                    builder.if_only(
                        builder.module_builder.operator_gt(
                            builder.use("__ea"), builder.field(builder.use("__al"), "v")
                        ),
                        builder.module_builder.set(builder.field(builder.use("__al"), "v"), builder.use("__ea")),
                    ),
                ),
            ),
            builder.return_(result),
        )

    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "size_i"),
            entry(
                "size",
                walk(
                    round_up(builder, builder.field(builder.use("__off"), "v"), builder.field(builder.use("__al"), "v"))
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "align_i"),
            entry("align", walk(builder.field(builder.use("__al"), "v"))),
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
    return builder.let(counter, builder.record(entry("v", builder.int_of(0))))


def count_loop(builder, counter, list_):
    return builder.foreach(list_, "_", builder.increment(builder.field(builder.use(counter), "v")))


def xx_type(builder):
    return builder.types_expr_context()


def loc_type(builder):
    return builder.types_loc()


def lower_use(builder, name):
    return builder.lower_use(name)


def object_type(builder, object_name):
    return builder.field(builder.use(object_name), "type")


def drop_aspect(builder):
    """values.atz's drop aspect (`drop_i`) in a body staged one level below a module that binds it
    (`bind_value_aspects`); the module itself reads `e.v("drop_i")`."""
    return lower_use(builder, "drop_i")


def drop_aspect_id(builder):
    """The id of values.atz's drop aspect, for a type's aspect dispatch (as `drop_i`)."""
    return lower_use(builder, "drop_id")


def element_aspect(builder):
    """values.atz's element aspect (`elem_i`), as `drop_i`."""
    return lower_use(builder, "elem_i")


def element_aspect_id(builder):
    """The id of values.atz's element aspect, as `drop_id`."""
    return lower_use(builder, "elem_id")


def bind_value_aspects(builder, out, values="values"):
    """Module statements binding values.atz's drop and element aspects and their ids (`drop_i`, `drop_id`,
    `elem_i`, `elem_id`) from the imported values module bound as `values`."""
    for n in ["drop_i", "drop_id", "elem_i", "elem_id"]:
        out.append(builder.let(n, builder.field(builder.use(values), n)))


def lower_times(builder, expr, depth):
    """`expr` lowered `depth` times (a module binding reached from code `depth` stages below it)."""
    for _ in range(depth):
        expr = builder.lower(expr)
    return expr


def function_type_of(builder, library, parameters, ret):
    """`lib.h_fn({params, ret})` in host code, for a target module `lib` (an expression at the right depth) and
    host type expressions."""
    return builder.call(
        builder.field(library, "h_fn"),
        builder.record(
            entry("params", builder.list_new(builder.module_builder.eval_type(), *parameters)), entry("ret", ret)
        ),
    )


def lowered_type_instance(builder, object_name, arg):
    """An instance of the lowered type object `obj` (made by `k.<obj>_new(arg)`) as a type."""
    return builder.module_builder.as_(
        builder.call(builder.field(builder.use("k"), object_name + "_new"), arg), eval_type(builder)
    )


def lowered_object_type(builder, object_name):
    return builder.lower(object_type(builder, object_name))


def construct(builder, object_name, *fields):
    return builder.call(builder.lower(builder.field(builder.use(object_name), "new")), builder.record(*fields))


def construct_with(builder, object_name, arg):
    return builder.call(builder.lower(builder.field(builder.use(object_name), "new")), arg)


def host_call(builder, function, arg):
    return builder.call(builder.lower_use(function), arg)


def host_call_record(builder, function, *fields):
    return host_call(builder, function, builder.record(*fields))


def lowered_interface_call_no_argument(builder, interface, method, recv):
    """Calls the zero-argument method `method` of the lowered interface `iface` on `recv`."""
    return builder.pipe(recv, builder.field(lowered_object_type(builder, interface), method), builder.tuple())


def interface_call(builder, interface, method, recv, arg):
    """Calls `method` of the interface type `iface` on `recv` with `arg` (a tuple, record or single value)."""
    return builder.pipe(recv, builder.field(interface, method), arg)


def interface_call_no_argument(builder, interface, method, recv):
    return builder.pipe(recv, builder.field(interface, method), builder.tuple())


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


def ok_code_value(builder, v):
    return builder.eresult_ok(builder.module_builder.types_code_value(), v)


def error_code_value(builder, loc_, message):
    """`msg`: expr or plain string."""
    if isinstance(message, str):
        message = builder.string(message)
    return builder.eresult_error(builder.module_builder.types_code_value(), loc_, message)


def errors_type(builder):
    return builder.list_type(builder.module_builder.builtin("types", "expr_err"))


def as_eresult(builder, expr, result_type):
    """`expr` (a `result_type` value whose failures, `fail_err`/`must_ok`/failing host function calls, leave it) as an
    `eresult(result_type)` (resolved by `fails`)."""
    return builder.module_builder._node(fails.BOUNDARY, {"expr": expr, "result_type": result_type})


def fail_errors(builder, errs):
    """Leaves the enclosing failing host function or `as_er` with the compile errors `errs`."""
    return builder.module_builder._node(fails.FAIL, errs)


def must_ok(builder, result):
    """The `ok` of the eresult `res`; its errors leave the enclosing failing host function or `as_er`."""
    return builder.match_eresult(result, "__r", builder.use("__r"), fail_errors(builder, builder.use("__r")))


def fail_if_any(builder, collector):
    """Leaves the enclosing failing host function or `as_er` with the errors of the errs.atz collector `c`, if any."""
    return builder.if_only(
        builder.not_(builder.equal(builder.field(collector, "len"), builder.int_of(0))), fail_errors(builder, collector)
    )


def errors_function(builder, name):
    """errs.atz's `name` (the module binds `errs`) from a host function body, one stage below the module."""
    return builder.lower(builder.field(builder.use("errs"), name))


def deferred(builder, *items, collector="__ec"):
    """Statements binding each `(name, expr, type)` of `items` (independent failing computations, in a failing host
    function or `as_er`) to its value: every one runs first, its errors gathered by an errs.atz collector `c`, and
    when any failed the enclosing function or boundary leaves with all their errors."""
    out = [builder.let(collector, builder.call(errors_function(builder, "collector"), builder.tuple()))]
    for name, expr, type_ in items:
        out.append(builder.let(name + "__r", as_eresult(builder, expr, type_)))
        out.append(
            builder.call(
                errors_function(builder, "add"), builder.tuple(builder.use(collector), builder.use(name + "__r"))
            )
        )
    out.append(fail_if_any(builder, builder.use(collector)))
    for name, _, _ in items:
        out.append(builder.let(name, must_ok(builder, builder.use(name + "__r"))))
    return out


def deferred_method(builder, return_inner, *items, collector="__ec"):
    """`deferred` for a method body returning an eresult of `ret_inner` (no exception to throw): each `(name, res)`
    of `items` (independent eresult(cve) results) is computed first and its errors gathered; when any failed the
    method returns all their errors, else each `name` is bound to its value."""
    out = [builder.let(collector, builder.call(errors_function(builder, "collector"), builder.tuple()))]
    for name, result in items:
        out.append(builder.let(name + "__r", result))
        out.append(
            builder.call(
                errors_function(builder, "add"), builder.tuple(builder.use(collector), builder.use(name + "__r"))
            )
        )
    out.append(
        builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use(collector), "len"), builder.int_of(0))),
            return_method(builder, builder.eresult_errors(return_inner, builder.use(collector))),
        )
    )
    for name, _ in items:
        out.append(builder.let(name, unwrap_method(builder, builder.use(name + "__r"), return_inner)))
    return out


def cast_parts_deferred(builder, operand, push_value):
    """Statements of a register target's `h_cast_parts` (in a host function declaring `list(expr_err)`, binding
    `out`, `own` and `held`): each part of `parts` converted to its slot's type (a held part cast as a value, a slot
    part made an operand by `operand(type, cv)`), all of them before any is read, so every part's errors are
    thrown together; then their code appended in order and each slot part's value taken by the composite
    (`taken_whole`) and given to `push_value(cv)`."""
    key = builder.field(builder.use("en"), "key")
    return [
        builder.let("__ec", builder.call(errors_function(builder, "collector"), builder.tuple())),
        builder.let("__pr", builder.map_new(builder.module_builder.types_constkey(), eresult_code_value_type(builder))),
        builder.foreach(
            builder.use("own"),
            "en",
            builder.sequence(
                builder.let(
                    "__r",
                    as_eresult(
                        builder,
                        builder.module_builder.labeled(
                            "__pc",
                            builder.sequence(
                                builder.let(
                                    "part",
                                    must_ok(builder, builder.call_method(argument(builder, "parts"), "get", key)),
                                ),
                                builder.module_builder.return_to(
                                    "__pc",
                                    builder.if_else(
                                        builder.call_method(builder.use("held"), "has", key),
                                        must_ok(
                                            builder,
                                            cast_value(
                                                builder,
                                                argument(builder, "xx"),
                                                argument(builder, "loc"),
                                                builder.field(builder.use("en"), "value"),
                                                builder.use("part"),
                                            ),
                                        ),
                                        operand(builder.field(builder.use("en"), "value"), builder.use("part")),
                                    ),
                                ),
                            ),
                        ),
                        code_value_type(builder),
                    ),
                ),
                builder.call(errors_function(builder, "add"), builder.tuple(builder.use("__ec"), builder.use("__r"))),
                builder.call_method(builder.use("__pr"), "put", builder.tuple(key, builder.use("__r"))),
            ),
        ),
        fail_if_any(builder, builder.use("__ec")),
        builder.foreach(
            builder.use("own"),
            "en",
            builder.sequence(
                builder.let("v", must_ok(builder, builder.call_method(builder.use("__pr"), "get", key))),
                append_code(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                builder.if_only(
                    builder.not_(builder.call_method(builder.use("held"), "has", key)),
                    builder.sequence(
                        *taken_whole(builder, builder.use("v"), lambda errs: fail_errors(builder, errs)),
                        push_value(builder.use("v")),
                    ),
                ),
            ),
        ),
    ]


def _error_out(builder, loc_, message, out):
    """The error `msg` (expr or plain string) at `loc_` as a compile-error list, given to `out` (a function of the
    list's expression)."""
    if isinstance(message, str):
        message = builder.string(message)
    return builder.match_eresult(
        error_code_value(builder, loc_, message),
        "__x",
        builder.module_builder.panic(builder.string("unreachable")),
        out(builder.use("__x")),
    )


def fail_error(builder, loc_, message):
    """Leaves the enclosing failing host function or `as_er` with the compile error `msg` (expr or plain string)."""
    return _error_out(builder, loc_, message, lambda errs: fail_errors(builder, errs))


def module_fail(builder, loc_, message):
    """Throws the compile error `msg` (expr or plain string) from module-level code: the module's top level, and the
    definition functions it calls (`fn_module_throws`), declare `list(expr_err)`; the module's evaluation reports
    what reaches it as its compile errors."""
    return _error_out(builder, loc_, message, builder.module_builder.throw_)


def module_must(builder, result):
    """The `ok` of the eresult `res` in module-level code (see `module_fail`); its errors are thrown."""
    return builder.match_eresult(result, "__r", builder.use("__r"), builder.module_builder.throw_(builder.use("__r")))


def library_call_method(builder, library, function, *fields):
    """In a method body returning an eresult(cve): the value of the failing host function `fn` of the imported module
    bound as `lib`, called with `{xx, loc, fields...}`; its errors return from the method."""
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
    """Calls `fork` of the binding interface `iface` on `inner` (`fork` takes `()`)."""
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


def unsigned_string(builder, ubytes_, what):
    """The string of json-dynamic.atz's unsigned bytes `ubytes_` (a key's or a string's), each byte wrapped back; not
    UTF-8 panics (`what`: the module's name)."""
    return builder.sequence(
        builder.let("__sb", builder.list_new(builder.module_builder.types_byte())),
        builder.foreach(
            ubytes_,
            "__ub",
            builder.push(
                builder.use("__sb"),
                builder.call_method(builder.use("__ub"), "wrap", builder.module_builder.types_byte()),
            ),
        ),
        builder.return_(
            builder.match_of(
                builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__sb")),
                "__s",
                None,
                entry("some", builder.use("__s")),
                entry("none", builder.module_builder.panic(builder.string(what + ": a JSON text is not UTF-8"))),
            )
        ),
    )


def unsigned_bytes(builder, signed):
    """The host bytes `signed` (a `list(byte)`, as `str_utf8` and a file's `read` give them) as a `list(ubyte)`,
    each byte wrapped."""
    ubyte = builder.module_builder.builtin("types", "ubyte")
    return builder.module_builder.labeled(
        "ubytes",
        builder.sequence(
            builder.let("__ub", builder.list_new(ubyte)),
            builder.foreach(
                signed,
                "__sb",
                push(builder, builder.use("__ub"), builder.call_method(builder.use("__sb"), "wrap", ubyte)),
            ),
            builder.module_builder.return_to("ubytes", builder.use("__ub")),
        ),
    )


def bool_false(builder):
    return builder.module_builder.as_(builder.boolean(False), bool_type(builder))


def bool_true(builder):
    return builder.module_builder.as_(builder.boolean(True), bool_type(builder))


def is_const(builder, xx_, type_):
    """Whether `typ` is a numeric constant's type: an integer (`eval.aspect_int`) or a float (`eval.aspect_float_const`;
    every number literal is one)."""
    return or_bool(
        builder,
        has_aspect_type(builder, xx_, type_, builder.module_builder.eval_aspect_int()),
        has_aspect_type(builder, xx_, type_, builder.module_builder.eval_aspect_float_const()),
    )


def const_int(builder, code_value, bind, fail_stmt):
    """Host statements binding `bind` to the host integer of the constant code value `cv`: an integer constant's
    value, or a float constant's truncation to int (a number literal is a float constant); another type leaves by
    `fail_stmt`."""
    return [
        builder.let(
            bind + "_ik",
            aspect_lookup(
                builder,
                xx(builder),
                code_value_value_type(builder, code_value),
                builder.module_builder.eval_aspect_int(),
            ),
        ),
        builder.let(
            bind + "_fk",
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
                    builder.field(builder.use(bind + "_ik"), "is_some"),
                    builder.field(builder.use(bind + "_fk"), "is_some"),
                )
            ),
            fail_stmt,
        ),
        builder.let(
            bind,
            builder.if_else(
                builder.field(builder.use(bind + "_ik"), "is_some"),
                builder.call_method(
                    interface_call(
                        builder,
                        builder.module_builder.eval_aspect_int(),
                        "get",
                        builder.field(builder.use(bind + "_ik"), "value"),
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
                        builder.field(builder.use(bind + "_fk"), "value"),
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


def const_argument(builder, label, code_value, spec, bind, shown=None, fail=None):
    """Host statements in a const function binding `bind` to the host value of the constant code value `cv` as
    `spec` describes it: `"type"` (a type value), `"str"`, `"int"`, `"bool"`, `"expr"` (a staged body), `"voc"` (a
    constant host object of any type, as the `eval.value` it is), `"code"` (any code value, taken as it is: an
    argument the function grafts into a body), `"key"` (a constant key, as the constkey it is), `"wrapper"` (a lowering
    wrapper, `eval.lower_empty`: a declaration, a dependency or a constructor as host code holds it; `wrap_type` names
    its type), `("obj", host type expression)` (a host object lifted as a constant), `("tuple", element spec, host
    element type expression)` (a constant tuple, bound as a host list), `("rec", [(field, spec), ...])` or `("map",
    spec)` (a map from names to values of `spec`, bound as the host map: a record argument's fields by name, or a
    constant map's entries; the names are string keys), `("keyed", spec)` (the same keyed by the constkeys themselves:
    any kind of key). A constant is recognised by the aspect the spec
    asks for (a register's type, the dynamic form, has none of them); a missing value, or one of another shape, is
    the const function's error (`fail(message)`, a statement leaving with it; the error result by default).
    """
    shown = shown or bind
    fail = fail or fail_return(builder)
    out = [
        builder.if_only(
            builder.not_(code_value_has_value(builder, code_value)), fail(label + ": " + shown + " has no value")
        )
    ]
    if spec == "type":
        return out + const_type_argument(builder, label, code_value, bind, fail)
    if spec == "expr":
        # a constant staged body: the constant form of `types.expr` (its `const_dynamic` aspect names that form)
        return out + [
            builder.let(
                bind + "_ck",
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
                        builder.field(builder.use(bind + "_ck"), "is_some"),
                        is_equal(
                            builder,
                            xx(builder),
                            builder.module_builder.types_expr(),
                            interface_call(
                                builder,
                                aspect_interface(builder, "const_dynamic"),
                                "dynamic_form",
                                builder.field(builder.use(bind + "_ck"), "value"),
                                xx(builder),
                            ),
                        ),
                    )
                ),
                fail(
                    builder.concatenate(
                        builder.string(label + ": " + shown + " must be a staged body, not a "),
                        type_description(builder, code_value_value_type(builder, code_value)),
                    )
                ),
            ),
            builder.let(bind, builder.call(builder.eval_builtin("expr_cell"), code_value_value(builder, code_value))),
        ]
    if spec == "voc":
        return out + [
            builder.if_only(
                builder.match_eresult(
                    builder.call(
                        builder.module_builder.reinterpret(),
                        builder.tuple(
                            loc(builder), code_value_value(builder, code_value), value_object_const_type(builder)
                        ),
                    ),
                    "__o",
                    builder.module_builder.as_(builder.boolean(False), bool_type(builder)),
                    builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                ),
                fail(label + ": " + shown + " must be a constant object"),
            ),
            builder.let(bind, code_value_value(builder, code_value)),
        ]
    if spec == "code":
        return out + [builder.let(bind, code_value)]
    if spec == "key":
        return out + [
            builder.let(
                bind + "_ko",
                builder.call(
                    builder.eval_builtin("constkey_extract"),
                    builder.record(entry("xx", xx(builder)), entry("value", code_value_value(builder, code_value))),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_ko"), "is_some")),
                fail(
                    builder.concatenate(
                        builder.string(label + ": " + shown + " must be a constant key, not a "),
                        type_description(builder, code_value_value_type(builder, code_value)),
                    )
                ),
            ),
            builder.let(bind, builder.field(builder.use(bind + "_ko"), "value")),
        ]
    if spec == "wrapper":
        return out + [
            builder.if_only(
                builder.not_(is_wrapper(builder, xx(builder), code_value_value(builder, code_value))),
                fail(label + ": " + shown + " must be a declaration, dependency or constructor (a lowering wrapper)"),
            ),
            builder.let(bind, code_value_value(builder, code_value)),
        ]
    if spec == "int":
        return out + const_int(builder, code_value, bind, fail(label + ": " + shown + " must be a constant integer"))
    if spec == "bool":
        return out + [
            builder.let(
                bind + "_bk",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, code_value),
                    builder.module_builder.eval_aspect_bool_const(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_bk"), "is_some")),
                fail(label + ": " + shown + " must be a constant bool"),
            ),
            builder.let(
                bind,
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_bool_const(),
                    "get",
                    builder.field(builder.use(bind + "_bk"), "value"),
                    code_value_value(builder, code_value),
                ),
            ),
        ]
    if spec == "str":
        return out + [
            builder.let(
                bind + "_sk",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, code_value),
                    builder.module_builder.eval_aspect_string_const(),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_sk"), "is_some")),
                fail(label + ": " + shown + " must be a constant string"),
            ),
            builder.let(
                bind,
                interface_call(
                    builder,
                    builder.module_builder.eval_aspect_string_const(),
                    "get",
                    builder.field(builder.use(bind + "_sk"), "value"),
                    code_value_value(builder, code_value),
                ),
            ),
        ]
    if spec[0] == "obj":
        # a constant host object (`voc`), its data of the host type: each reinterpretation that fails is the error
        host_t = spec[1]
        return out + [
            builder.let(
                bind + "_o",
                reinterpret_option(
                    builder, code_value_value(builder, code_value), value_object_const_type(builder), bind + "_oo"
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_o"), "is_some")),
                fail(label + ": " + shown + " must be a constant object"),
            ),
            builder.let(
                bind + "_d",
                reinterpret_option(
                    builder,
                    builder.field(builder.field(builder.use(bind + "_o"), "value"), "data"),
                    host_t,
                    bind + "_od",
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_d"), "is_some")),
                fail(label + ": " + shown + " is a constant object of another kind"),
            ),
            builder.let(bind, builder.field(builder.use(bind + "_d"), "value")),
        ]
    if spec[0] == "tuple":
        _, elem_spec, element_type = spec
        return out + [
            *tuple_elements_any(
                builder,
                label + ": " + shown + " must be a constant tuple",
                code_value,
                bind + "_es",
                fail,
            ),
            builder.let(bind, builder.list_new(element_type)),
            *parts_each(
                builder,
                fail,
                bind,
                lambda part: builder.foreach(
                    builder.use(bind + "_es"),
                    bind + "_el",
                    part.block(
                        *const_argument(
                            builder, label, builder.use(bind + "_el"), elem_spec, bind + "_x", fail=part.fail
                        ),
                        builder.push(builder.use(bind), builder.use(bind + "_x")),
                    ),
                ),
            ),
        ]
    if spec[0] == "rec":
        fields = spec[1]
        rk = aspect_interface(builder, "record")
        out += [
            builder.let(
                bind + "_rk", aspect_lookup(builder, xx(builder), code_value_value_type(builder, code_value), rk)
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use(bind + "_rk"), "is_some")),
                fail(label + ": " + shown + " must be a record"),
            ),
            builder.let(
                bind + "_fs",
                interface_call(
                    builder,
                    rk,
                    "take_fields",
                    builder.field(builder.use(bind + "_rk"), "value"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("value", code_value_value(builder, code_value)),
                    ),
                ),
            ),
        ]
        if not fail.aggregates:
            for f, fspec in fields:
                out += const_argument(
                    builder,
                    label,
                    unwrap_or(builder, builder.call_method(builder.use(bind + "_fs"), "get", builder.string(f)), fail),
                    fspec,
                    bind + "_" + f,
                    f,
                    fail,
                )
            return out + [
                builder.let(bind, builder.record(*[entry(f, builder.use(bind + "_" + f)) for f, _ in fields]))
            ]
        # every field is taken (an option, none when it failed) before any failure leaves
        collector = bind + "_ec"
        out.append(gather_let(builder, collector))
        for f, fspec in fields:
            out.append(
                part_option(
                    builder,
                    collector,
                    bind + "_" + f,
                    bound_type(builder, fspec),
                    lambda field_fail, f=f, fspec=fspec: const_argument(
                        builder,
                        label,
                        unwrap_or(
                            builder,
                            builder.call_method(builder.use(bind + "_fs"), "get", builder.string(f)),
                            field_fail,
                        ),
                        fspec,
                        bind + "_" + f,
                        f,
                        field_fail,
                    ),
                )
            )
        out.append(fail_gathered(builder, collector, fail))
        return out + [
            *[part_value(builder, bind + "_" + f) for f, _ in fields],
            builder.let(bind, builder.record(*[entry(f, builder.use(bind + "_" + f)) for f, _ in fields])),
        ]
    if spec[0] in ("map", "keyed"):
        # a map from names to values of the spec: a record's fields by name, or a constant map (a constant object
        # holding the host map, as a lowered host map is); "keyed" keys a part by its key (any constkey), "map" by
        # its key's string (a name outside: a host member)
        vspec = spec[1]
        keyed_ = spec[0] == "keyed"
        vt = spec_type(builder, vspec)
        rk = aspect_interface(builder, "record")
        return out + [
            builder.let(
                bind + "_rk", aspect_lookup(builder, xx(builder), code_value_value_type(builder, code_value), rk)
            ),
            builder.let(
                bind, builder.map_new(builder.module_builder.types_constkey() if keyed_ else string_type(builder), vt)
            ),
            builder.if_else(
                builder.field(builder.use(bind + "_rk"), "is_some"),
                builder.sequence(
                    builder.let(
                        bind + "_fs",
                        interface_call(
                            builder,
                            rk,
                            "take_fields",
                            builder.field(builder.use(bind + "_rk"), "value"),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("value", code_value_value(builder, code_value)),
                            ),
                        ),
                    ),
                    *parts_each(
                        builder,
                        fail,
                        bind,
                        lambda part: builder.foreach(
                            builder.use(bind + "_fs"),
                            bind + "_en",
                            part.block(
                                *const_argument(
                                    builder,
                                    label,
                                    unwrap_or(builder, builder.field(builder.use(bind + "_en"), "value"), part.fail),
                                    vspec,
                                    bind + "_x",
                                    shown,
                                    part.fail,
                                ),
                                builder.call_method(
                                    builder.use(bind),
                                    "put",
                                    builder.tuple(
                                        (
                                            builder.field(builder.use(bind + "_en"), "key")
                                            if keyed_
                                            else key_name(
                                                builder,
                                                builder.field(builder.use(bind + "_en"), "key"),
                                                part.fail,
                                                label + ": the keys of " + shown + " must be strings",
                                            )
                                        ),
                                        (
                                            wrapper_data(builder, builder.use(bind + "_x"))
                                            if vspec == "wrapper"
                                            else builder.use(bind + "_x")
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.sequence(
                    builder.let(
                        bind + "_o",
                        reinterpret_option(
                            builder,
                            code_value_value(builder, code_value),
                            value_object_const_type(builder),
                            bind + "_oo",
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use(bind + "_o"), "is_some")),
                        fail(label + ": " + shown + " must be a record or a map"),
                    ),
                    builder.let(
                        bind + "_d",
                        reinterpret_option(
                            builder,
                            builder.field(builder.field(builder.use(bind + "_o"), "value"), "data"),
                            builder.map_type(
                                builder.module_builder.types_constkey() if keyed_ else string_type(builder), vt
                            ),
                            bind + "_od",
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use(bind + "_d"), "is_some")),
                        fail(label + ": " + shown + " is a map of another kind"),
                    ),
                    builder.foreach(
                        builder.field(builder.use(bind + "_d"), "value"),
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
                ),
            ),
        ]
    raise ValueError("const_arg: unknown spec " + repr(spec))


OWNER_SPEC = [("type", "type"), ("ref", "type"), ("mut", "type")]


def owner_result(*extra):
    """The result spec (`const_fn`) of a factory yielding an owned type's `{type, ref, mut}` and `extra` (name, spec
    pairs). A library's owned type is made by its constructors only: the adopting type (`own`) and the plain handle
    type stay inside the library (and the sys layers that mint owned values, `destructor.type`'s `own`)."""
    return ("rec", OWNER_SPEC + list(extra))


def const_factory(builder, out, bind, name, host_fn, spec, result=None, check=None):
    """A const function `name` (bound as `bind`) over the host function `host_fn` (an expression at the module
    level): its argument, a constant of the shape `spec` (`const_arg`), is the host function's, and the host
    function's result (a type, a declaration's lowering wrapper: data) is yielded as a constant, lowered into the
    caller's stage (so a wrapper is the function value inside a target body, and stays the wrapper in host code).
    `result` (the spec of that result) makes it serve runtime arguments too (`const_fn`); `check(arg)` makes the
    statements validating the host argument `arg` first, leaving with `fail_ret` on a bad one.
    """
    const_function(
        builder,
        out,
        bind,
        name,
        body(
            builder,
            *const_argument(builder, name, argument(builder, "argument"), spec, "__a"),
            *(() if check is None else check(builder.use("__a"))),
            builder.let("__r", builder.call(builder.lower(host_fn), builder.use("__a"))),
            builder.return_(
                ok_code_value(
                    builder,
                    unwrap_code_value_method(
                        builder,
                        const_eval_in(
                            builder, xx(builder), loc(builder), builder.stage(builder.lower(builder.use("__r")))
                        ),
                    ),
                )
            ),
        ),
        result=result,
        arg=spec,
    )


def record_implementation_const_function(builder, out, target):
    """The const function `<target>.record_impl({rec, fields})` over the host function `c_record_impl`: gives a
    declared record its fields; its result is `()`. Runtime arguments (a declaration and field types host code made
    at its runtime) are served too, as the other factories' are."""
    spec = ("rec", [("rec", "type"), ("fields", ("keyed", "type"))])
    const_function(
        builder,
        out,
        "record_impl_b",
        target + ".record_impl",
        body(
            builder,
            *const_argument(builder, target + ".record_impl", argument(builder, "argument"), spec, "__a"),
            builder.call(builder.lower(builder.use("c_record_impl")), builder.use("__a")),
            const_result(builder),
        ),
        result=("rec", []),
        arg=spec,
    )


def macro_call(builder, function_module, arg):
    """Host expression: the constant result (a code value) of the const function `fn_mod` (a module-level expression
    of the host's module) called on `arg` (a staged expression over lowered host constants), evaluated in the host's
    context (the const function's caller); errors leave the method."""
    return unwrap_code_value_method(builder, macro_result(builder, function_module, arg))


def macro_type(builder, label, function_module, arg, bind):
    """Host statements binding `bind` to the type the const function `fn_mod` (see `macro_call`) yields."""
    return [
        builder.let(bind + "_cv", macro_call(builder, function_module, arg)),
        *const_type_argument(builder, label, builder.use(bind + "_cv"), bind),
    ]


def macro_result(builder, function_module, arg):
    """Host expression: the eresult of the constant result of the const function `fn_mod` called on `arg` (see
    `macro_call`, which leaves the method on its errors)."""
    return const_eval_in(
        builder, xx(builder), loc(builder), builder.stage(builder.call(lower_times(builder, function_module, 2), arg))
    )


def macro_types(builder, label, function_module, arg, bind, fields, values=()):
    """Host statements binding `bind_<field>` to each type field `fields` and each value field `values` of the record
    the const function `fn_mod` (see `macro_call`) yields."""
    return [
        builder.let(bind + "_cv", macro_call(builder, function_module, arg)),
        *macro_fields(builder, label, bind, fields, values),
    ]


def macro_fields(builder, label, bind, fields, values=(), fail=None):
    """`macro_types` over the macro's result already bound to `bind + "_cv"`, its errors leaving by `fail` (the error
    result by default): binds `bind_<field>` to each type field `fields` (every one taken before their errors leave)
    and each value field `values`."""
    fail = fail or fail_return(builder)
    collector = bind + "_ec"
    out = [*record_fields(builder, label, builder.use(bind + "_cv"), bind + "_f", fail), gather_let(builder, collector)]
    for f in fields:
        out.append(
            part_option(
                builder,
                collector,
                bind + "_" + f,
                eval_type(builder),
                lambda ffail, f=f: const_type_argument(
                    builder,
                    label,
                    unwrap_or(builder, builder.call_method(builder.use(bind + "_f"), "get", builder.string(f)), ffail),
                    bind + "_" + f,
                    ffail,
                ),
            )
        )
    out.append(fail_gathered(builder, collector, fail))
    out += [part_value(builder, bind + "_" + f) for f in fields]
    for f in values:
        out.append(
            builder.let(
                bind + "_" + f,
                code_value_value(
                    builder,
                    unwrap_or(builder, builder.call_method(builder.use(bind + "_f"), "get", builder.string(f)), fail),
                ),
            )
        )
    return out


def macros_deferred(builder, label, *calls):
    """Host statements of a const function's body running every macro of `calls` (`(fn_mod, arg, bind, fields,
    values)`, as `macro_types` takes them; `fields` None: the macro yields a type, bound to `bind` as `macro_type`
    does) before any of their errors leaves: all of them are the method's error result together. The module binds
    `errs`."""
    out = deferred_method(
        builder,
        code_value_type(builder),
        *[(bind + "_cv", macro_result(builder, function_module, arg)) for function_module, arg, bind, _, _ in calls],
        collector="__mc",
    )
    for _, _, bind, fields, value_fields in calls:
        if fields is None:
            out += const_type_argument(builder, label, builder.use(bind + "_cv"), bind)
        else:
            out += macro_fields(builder, label, bind, fields, value_fields)
    return out


def record_fields(builder, label, code_value, bind, fail=None):
    """Binds `bind` to the fields (a map of name to code-value) of the record `cv`, else leaves by `fail(message)`
    (the error result by default)."""
    fail = fail or fail_return(builder)
    return [
        builder.let(
            bind + "_rk",
            aspect_lookup(
                builder, xx(builder), code_value_value_type(builder, code_value), aspect_interface(builder, "record")
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use(bind + "_rk"), "is_some")),
            fail(label + ": " + bind + " must be a record"),
        ),
        builder.let(
            bind,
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
        ),
    ]


def field(builder, fields, name):
    """The field `name` (a Python string, or a string expression) of the record fields `fields`."""
    return unwrap_code_value_method(
        builder, builder.call_method(fields, "get", builder.string(name) if isinstance(name, str) else name)
    )


def const_result(builder, *fields):
    """The const function's return of the record of the host values `fields` (name, host expression pairs; a list of
    pairs is a nested record) as a constant: each value lowered into a constant stage.
    """

    def rec(fields_):
        return builder.record(
            *[entry(name, rec(value) if isinstance(value, list) else builder.lower(value)) for name, value in fields_]
        )

    return builder.return_(
        ok_code_value(
            builder,
            unwrap_code_value_method(
                builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(rec(fields)))
            ),
        )
    )


def bound_type(builder, spec):
    """The host type of the local `const_arg` binds for `spec`: `spec_type`, but a wrapper is bound as the value it
    is (a map of wrappers holds their data, `wrapper_data`)."""
    if spec == "wrapper":
        return builder.module_builder.eval_value()
    if not isinstance(spec, str) and spec[0] == "rec":
        return builder.record(*[entry(f, bound_type(builder, fspec)) for f, fspec in spec[1]])
    return spec_type(builder, spec)


def spec_type(builder, spec):
    """The host type of a value `const_arg` binds for `spec`."""
    if spec == "type":
        return eval_type(builder)
    if spec == "str":
        return string_type(builder)
    if spec == "int":
        return int_type(builder)
    if spec == "bool":
        return bool_type(builder)
    if spec == "expr":
        return builder.module_builder.types_expr()
    if spec == "voc":
        return builder.module_builder.eval_value()
    if spec == "wrapper":
        return builder.module_builder.types_lower_empty()
    if spec == "code":
        return code_value_type(builder)
    if spec == "key":
        return builder.module_builder.types_constkey()
    if spec[0] == "obj":
        return spec[1]
    if spec[0] == "tuple":
        return builder.list_type(spec[2])
    if spec[0] == "rec":
        return builder.record(*[entry(f, spec_type(builder, fspec)) for f, fspec in spec[1]])
    if spec[0] == "map":
        return builder.map_type(string_type(builder), spec_type(builder, spec[1]))
    if spec[0] == "keyed":
        return builder.map_type(builder.module_builder.types_constkey(), spec_type(builder, spec[1]))
    raise ValueError("spec_type: unknown spec " + repr(spec))


def const_function(builder, out, bind, name, body_expression, definer_name="d", result=None, arg=None):
    """A const function (`define.const_func`): `body_` runs when the caller compiles, with `arg` = {xx, loc,
    argument} and an eresult(cve) result, so staged code inside it sees the caller's values.

    With `result` (a `const_arg` spec of the constant the function yields) and `arg` (the spec of its argument),
    the function also serves runtime arguments (host code handing it values made at runtime: declarations, types
    built by other factories, bodies lowering them): `body_` then lives in the host function `<name>_fn{xx, loc,
    argument}`. The argument is walked by `arg`'s spec: when every part carries the constant aspect the spec asks
    for, the host function runs at the caller's compile time (the constant result as before); otherwise the function
    yields a runtime value instead: a stage that lifts the argument into a constant, runs the host function at the
    host's runtime, and reads the result back as host values of `result`'s shape, so the caller lowers them into
    bodies like a definition set's.
    """
    if result is not None:
        if arg is None:
            raise ValueError("const_fn: " + name + " has a result spec but no argument spec")
        twin = (bind[:-2] if bind.endswith("_b") else bind) + "_fn"
        function_definition(
            builder,
            out,
            name,
            twin,
            builder.record(
                entry("xx", xx_type(builder)),
                entry("loc", loc_type(builder)),
                entry("argument", code_value_type(builder)),
            ),
            builder.call(builder.module_builder.types_eresult(), code_value_type(builder)),
        )
        function_implementation(builder, out, twin, body_expression)

        runtime = builder.module_builder.labeled(
            "r",
            builder.sequence(
                # `arg` for `xx(e)`/`loc(e)` inside the stage: the host's runtime context (a compile-time context is
                # evaluation-local, never lifted), under the dynamic target, and the call's location lowered in.
                builder.let("__vx", builder.call(builder.eval_builtin("eval_context"), builder.tuple())),
                builder.let(
                    "arg",
                    builder.record(
                        entry(
                            "xx",
                            builder.call(
                                builder.eval_builtin("expr_context"),
                                builder.record(
                                    entry(
                                        "scope",
                                        builder.call(
                                            builder.eval_builtin("scope"),
                                            builder.record(
                                                entry("vx", builder.use("__vx")),
                                                entry(
                                                    "entries",
                                                    builder.map_new(
                                                        builder.module_builder.types_constkey(),
                                                        builder.module_builder.eval_binding(),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                    entry(
                                        "target",
                                        builder.call(builder.eval_builtin("target_dynamic"), builder.tuple()),
                                    ),
                                    entry("vx", builder.use("__vx")),
                                    entry("exception_type", builder.module_builder.option_none_type()),
                                ),
                            ),
                        ),
                        entry("loc", builder.lower(loc(builder))),
                    ),
                ),
                builder.let("__v", graft(builder, argument(builder, "argument"))),
                # The runtime argument as a constant: lifted by a stage of its own.
                # Errors here are the host's own at its runtime (module-level code): they are thrown to its top level.
                builder.let(
                    "__acv",
                    module_must(
                        builder,
                        const_eval_in(
                            builder, xx(builder), loc(builder), builder.stage(builder.lower(builder.use("__v")))
                        ),
                    ),
                ),
                builder.let(
                    "__cv",
                    module_must(
                        builder,
                        builder.call(
                            lower_times(builder, builder.use(twin), 2),
                            builder.record(
                                entry("xx", xx(builder)),
                                entry("loc", loc(builder)),
                                entry("argument", builder.use("__acv")),
                            ),
                        ),
                    ),
                ),
                *const_argument(builder, name, builder.use("__cv"), result, "__o", fail=fail_module(builder)),
                builder.module_builder.return_to("r", builder.use("__o")),
            ),
        )
        not_const = Fail(
            lambda message: builder.module_builder.return_to(
                "c", builder.module_builder.as_(builder.boolean(False), bool_type(builder))
            ),
            lambda errs: builder.module_builder.return_to(
                "c", builder.module_builder.as_(builder.boolean(False), bool_type(builder))
            ),
            False,
        )
        body_expression = body(
            builder,
            builder.if_only(
                builder.not_(code_value_has_value(builder, argument(builder, "argument"))),
                return_method(builder, error_code_value(builder, loc(builder), name + ": argument has no value")),
            ),
            builder.let(
                "__const",
                builder.module_builder.labeled(
                    "c",
                    builder.sequence(
                        *const_argument(builder, name, argument(builder, "argument"), arg, "__c", fail=not_const),
                        builder.module_builder.return_to(
                            "c", builder.module_builder.as_(builder.boolean(True), bool_type(builder))
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(builder.use("__const")),
                return_method(
                    builder,
                    ok_code_value(
                        builder,
                        unwrap_code_value_method(
                            builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(runtime))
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


def run_line(builder, lines, locs, runs, state, text, key, loc_opt):
    """The rendered line `text` onto `lines`, in the run keyed `key` (an instruction's location key, or -1 for a
    structural line) at the location `loc_opt` (an option, read when `key` is an instruction's): a new key closes
    the open run (`run_flush`) and, for a location run, stores the location once onto `locs`."""
    run = builder.field(state, "run")
    return builder.sequence(
        push(builder, lines, text),
        builder.if_only(
            builder.not_(builder.equal(builder.field(state, "key"), key)),
            builder.sequence(
                run_flush(builder, runs, state),
                builder.module_builder.set(builder.field(state, "key"), key),
                builder.if_only(
                    builder.module_builder.operator_ge(key, builder.int_of(0)),
                    push(builder, locs, builder.field(loc_opt, "value")),
                ),
            ),
        ),
        builder.if_else(
            builder.module_builder.operator_ge(builder.field(state, "key"), builder.int_of(0)),
            builder.increment(run),
            builder.module_builder.set(run, builder.module_builder.operator_sub(run, builder.int_of(1))),
        ),
    )


def call_result(builder, result_expr):
    """Statements ending a function `call` body: return the code-value `result_expr`, with the callee's own code
    (`self`, which a field access may have given hoisted code) run first."""
    return [
        builder.let("__r", result_expr),
        builder.let(
            "__c",
            unwrap_method(
                builder,
                code_sequence(
                    builder,
                    code_value_code(builder, argument(builder, "function")),
                    code_value_code(builder, builder.use("__r")),
                ),
                builder.module_builder.types_code_value(),
            ),
        ),
        return_method(
            builder,
            ok_code_value(
                builder,
                builder.if_else(
                    code_value_has_value(builder, builder.use("__r")),
                    code_value_of(builder, builder.use("__c"), code_value_value(builder, builder.use("__r"))),
                    code_value_no_value(builder, builder.use("__c")),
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
            "asp",
            aspect_lookup(
                builder, xx(builder), code_value_value_type(builder, argument(builder, "cv")), drop_aspect(builder)
            ),
        ),
        builder.if_only(
            builder.field(builder.use("asp"), "is_some"),
            return_method(
                builder,
                interface_call(
                    builder,
                    drop_aspect(builder),
                    "drop",
                    builder.field(builder.use("asp"), "value"),
                    builder.record(
                        entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", argument(builder, "cv"))
                    ),
                ),
            ),
        ),
        builder.return_(none),
    )


def use_then(builder, result, on_ok, result_type):
    """The eresult of `result_type`: `on_ok(u)` over the value `u` of the binding use `res` (an eresult(cve)), or
    `res`'s errors."""
    return builder.match_eresult(
        result, "__u", on_ok(builder.use("__u")), builder.eresult_errors(result_type, builder.use("__u"))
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
        lambda u: builder.call(
            builder.module_builder.eval_drop_value(),
            builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", u)),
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


def type_can_convert(builder, xx_, loc_, from_type, dest):
    """Whether a value of `src` converts to `dest` the way `cast_value` converts it: `src` casts to `dest`, or
    `dest` casts from `src`."""
    return or_bool(
        builder,
        interface_call(
            builder,
            builder.module_builder.eval_type(),
            "can_cast_to",
            from_type,
            builder.record(entry("xx", xx_), entry("loc", loc_), entry("dest_type", dest)),
        ),
        type_can_cast_from(builder, xx_, loc_, dest, from_type),
    )


def to_string(builder, v):
    return builder.to_string(v)


def number(builder, v):
    return builder.number(v)


# The largest integer a number literal holds exactly (the literal is a double).
LITERAL_MAX = 2**53


def int_const(builder, value, ty):
    """The int constant `value` as the target type `ty()` (a thunk making a fresh type expression). Beyond
    `LITERAL_MAX` in magnitude it is `hi * 2^32 + lo` (`0 <= lo < 2^32`), which never overflows an i64 on the way."""
    if abs(value) <= LITERAL_MAX:
        return builder.module_builder.as_(builder.number(value), ty())
    lo = value % 2**32
    hi = (value - lo) // 2**32
    scaled = builder.module_builder.operator_mul(
        builder.module_builder.as_(builder.number(hi), ty()), builder.module_builder.as_(builder.number(2**32), ty())
    )
    return builder.module_builder.operator_add(scaled, builder.module_builder.as_(builder.number(lo), ty()))


def operator_id(builder, operator_name):
    return builder.eval_builtin("aspect_operator_" + operator_name + "_id")


def operator_interface(builder, operator_name):
    return builder.eval_builtin("operator_" + operator_name)


def aspect_id(builder, name):
    return builder.eval_builtin("aspect_" + name + "_id")


def aspect_interface(builder, name):
    return builder.eval_builtin("aspect_" + name)


def define_interface(builder, out, name, *methods, definer_name="d", id_name=None):
    """An interface `name` (its aspect id bound as `id_name`, `<name>_id` by default) with `methods`: `(key, ret)`
    for a method of no argument, `(key, arg, ret)` with one."""
    out.append(builder.let(name, builder.call_method_no_argument(builder.use(definer_name), "interface")))
    out.append(builder.interface_implementation(builder.use(name), True))
    out.append(builder.let(id_name or name + "_id", builder.call_method_no_argument(builder.use(name), "aspect_id")))
    for m in methods:
        key, arg, value = m if len(m) == 3 else (m[0], builder.tuple(), m[1])
        out.append(
            builder.call_method(
                builder.use(name),
                "func",
                builder.record(
                    entry("name", builder.string(key)),
                    entry("arg", arg),
                    entry("ret", builder.option_type_some(value)),
                    entry("exception_type", builder.module_builder.option_none_type()),
                ),
            )
        )


def define_object(builder, out, name, description, inner_type, definer_name="d"):
    out.append(builder.let(name, builder.define_object(builder.use(definer_name), description)))
    out.append(builder.object_implementation(builder.use(name), inner_type))


def method(builder, out, object_name, name, argument_type, ret, body_expression):
    out.append(
        builder.method_implementation(
            builder.use(object_name),
            name,
            argument_type,
            builder.option_type_some(ret),
            builder.module_builder.option_none_type(),
            builder.stage(body_expression),
        )
    )


def return_method(builder, value):
    return builder.module_builder.return_to("m", value)


def body(builder, *exprs):
    seq = builder.sequence(*exprs)
    if not returns_to(seq, "m"):
        return seq
    return builder.module_builder.labeled("m", seq)


def _body_statements(builder, body_expression):
    """The statements of `body_` (a `body(...)`) for splicing into an enclosing body: a plain sequence is spliced as
    it is (a `return` exits the innermost sequence, so a nested one would keep the returns to itself and yield
    nothing to the enclosing body); a labeled one, or any other value expression, is returned.
    """
    ((kind, v),) = body_expression["variant"].items()
    if kind == "seq":
        return list(v)
    return [builder.return_(body_expression)]


def returns_to(expr, label):
    """True if `expr` contains a `return` to `label` not shadowed by an inner `labeled` of the same name."""
    ((kind, v),) = expr["variant"].items()
    if kind == "as":
        return returns_to(v["base"], label) or returns_to(v["target"], label)
    if kind == "bind":
        return returns_to(v["name"], label) or returns_to(v["value"], label)
    if kind == "call":
        return returns_to(v["func"], label) or returns_to(v["arg"], label)
    if kind == "pipe":
        return returns_to(v["self"], label) or returns_to(v["func"], label) or returns_to(v["arg"], label)
    if kind == "field":
        return returns_to(v["base"], label) or returns_to(v["key"], label)
    if kind == "foreach":
        return returns_to(v["base"], label) or returns_to(v["element_key"], label) or returns_to(v["body"], label)
    if kind in ("graft", "lower", "stage", "loop"):
        return returns_to(v, label)
    if kind == "if":
        for branch in v["conditions"]:
            if returns_to(branch["condition"], label) or returns_to(branch["body"], label):
                return True
        return _returns_to_opt(v["fallback"], label)
    if kind == "labeled":
        return v["label"] != label and returns_to(v["inner"], label)
    if kind == "literal":
        return False
    if kind == "match":
        if returns_to(v["base"], label) or returns_to(v["element_key"], label):
            return True
        for branch in v["cases"]:
            if returns_to(branch["condition"], label) or returns_to(branch["body"], label):
                return True
        return _returns_to_opt(v["fallback"], label)
    if kind == "operator_binary":
        return returns_to(v["base"], label) or returns_to(v["reference"], label)
    if kind == "operator_unary":
        return returns_to(v["base"], label)
    if kind == "record":
        for entry in v:
            if returns_to(entry["key"], label) or returns_to(entry["value"], label):
                return True
        return False
    if kind == "return":
        return v["label"].get("some") == label or _returns_to_opt(v["value"], label)
    if kind == "scope_use":
        return returns_to(v, label)
    if kind in ("seq", "tuple"):
        return any(returns_to(out, label) for out in v)
    if kind == "set":
        return returns_to(v["base"], label) or returns_to(v["value"], label)
    if kind == "try":
        if returns_to(v["body"], label) or _returns_to_opt(v["finally_block"], label):
            return True
        if "none" in v["catch_clause"]:
            return False
        collector = v["catch_clause"]["some"]
        return (
            returns_to(collector["binding_name"], label)
            or returns_to(collector["exception_type"], label)
            or returns_to(collector["body"], label)
        )
    # The `fails` markers: a failure returns to its function or boundary once resolved, its errors are an
    # expression; a boundary's expression and a failing function's body are their own.
    if kind == fails.FAIL:
        return returns_to(v, label)
    if kind == fails.BOUNDARY:
        return returns_to(v["expr"], label)
    if kind == fails.FAILING_FN:
        return False
    raise AssertionError(kind)


def _returns_to_opt(opt, label):
    return "some" in opt and returns_to(opt["some"], label)


def unwrap_method(builder, result, return_inner):
    return builder.match_eresult(
        result,
        "__r",
        builder.use("__r"),
        return_method(builder, builder.eresult_errors(return_inner, builder.use("__r"))),
    )


def unwrap_code_value_method(builder, result):
    return unwrap_method(builder, result, builder.module_builder.types_code_value())


def unwrap_or(builder, result, fail):
    """The `ok` of the eresult(cve) `res`; its errors leave by `fail.errs(errors)` (`fail_ret`: the error result)."""
    return builder.match_eresult(result, "__r", builder.use("__r"), fail.errs(builder.use("__r")))


def and_bool(builder, a_, b_):
    return builder.if_else(a_, b_, builder.boolean(False))


def or_bool(builder, a_, b_):
    return builder.if_else(builder.not_(a_), b_, builder.boolean(True))


def is_target_code(builder, code):
    return builder.equal(
        builder.match_of(code, "__c", None, entry("none", builder.int_of(0)), entry("target", builder.int_of(1))),
        builder.int_of(1),
    )


def variant_is(builder, value, *names):
    """Host expression: whether the union value `value` is one of the variants `names`."""
    return builder.match_of(
        value,
        "__k",
        builder.module_builder.as_(builder.boolean(False), builder.module_builder.types_bool()),
        *[
            entry(n, builder.module_builder.as_(builder.boolean(True), builder.module_builder.types_bool()))
            for n in names
        ],
    )


def set_function(
    builder,
    out,
    qualified_name,
    name,
    argument_type,
    ret,
    body_expression,
    exception_type=None,
    declare=True,
    fails=False,
):
    """A function of the definition set `d` declared (as `name_b`, named `qual.name`) and implemented in one step,
    its value bound as `name`; `ret` is None for one yielding nothing, `exc` its exception type (None: it does not
    throw). `declare` false: `name_b` and `name` are bound already (declared ahead of their bodies). `fails`: it
    returns `eresult(ret)`, its body written in the failing style (`fn_fails`)."""
    if fails:
        builder.fail_types[name] = (ret, None)
        body_expression = builder.module_builder._node(
            fails_mod.FAILING_FN, {"body": body_expression, "result_type": builder.lower(ret), "value_type": None}
        )
        ret = builder.call(builder.module_builder.types_eresult(), ret)
    ret_type = builder.option_type_some(ret) if ret is not None else builder.option_type_none()
    exc_type = (
        builder.module_builder.option_some_type(exception_type)
        if exception_type is not None
        else builder.option_type_none()
    )
    if declare:
        out.append(builder.let(name + "_b", builder.define_function(builder.use("d"), qualified_name + "." + name)))
    out.append(
        builder.function_implementation(
            builder.use(name + "_b"), argument_type, ret_type, exc_type, builder.stage(body_expression)
        )
    )
    if declare:
        out.append(builder.let(name, builder.field(builder.use(name + "_b"), "func")))


def function_definition(builder, out, target, name, argument_type, ret):
    out.append(builder.let(name + "_b", builder.define_function(builder.use("d"), target + "." + name)))
    out.append(builder.let(name, builder.field(builder.use(name + "_b"), "func")))
    builder.function_signatures[name] = [argument_type, builder.option_type_some(ret), builder.option_type_none()]
    builder.function_return_types[name] = ret
    return builder.use(name)


def function_implementation(builder, out, name, body_expression):
    sig = builder.function_signatures.pop(name)
    if name in builder.fail_types:
        result_type, boxed = builder.fail_types[name]
        body_expression = builder.module_builder._node(
            fails.FAILING_FN,
            {
                # The body is one stage below the signature: the types are lowered into it.
                "body": body_expression,
                "result_type": builder.lower(result_type if boxed is None else boxed),
                "value_type": None if boxed is None else builder.lower(result_type),
            },
        )
    out.append(
        builder.function_implementation(
            builder.use(name + "_b"), sig[0], sig[1], sig[2], builder.stage(body_expression)
        )
    )


def fails_imported(builder, name, result_type, boxed=None):
    """Registers `name`, a failing host function of an imported module bound under that name, as failing here (its
    calls are unwrapped as the module's own are); `result_type` and `boxed` as its `fn_fails`."""
    builder.fail_types[name] = (result_type, boxed)


def function_fails(builder, name, boxed=None):
    """The host function `name` can fail: it returns `eresult(T)` of its declared result `T`, its body written as if
    failures (`fail_err`, `must_ok`, calls to the module's other failing host functions) left it directly and its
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
    dyn_const = builder.field(
        aspect_lookup(
            builder, xx_, lowered_object_type(builder, object_name), aspect_interface(builder, "dynamic_const")
        ),
        "value",
    )
    const_form = interface_call(builder, aspect_interface(builder, "dynamic_const"), "const_form", dyn_const, xx_)
    aspect = builder.field(aspect_lookup(builder, xx_, const_form, aspect_interface(builder, "artifact")), "value")
    return builder.option_some(
        builder.eval_builtin("artifact_exporter"),
        interface_call_no_argument(builder, aspect_interface(builder, "artifact"), "exporter", aspect),
    )


def view_result(builder, code_value, type_):
    """Ends a constructor call (`callable_type`'s statements): the code value `cv` viewed as the type `typ` (a view
    over its representation, values.atz's `retag`), returned after the callee's own code.
    """
    return builder.sequence(
        builder.let("__pr", code_value),
        builder.let("__o", retag_values(builder, builder.use("__pr"), type_)),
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
                            code_value_code(builder, builder.use("__o")),
                        ),
                        builder.module_builder.types_code_value(),
                    ),
                    code_value_value(builder, builder.use("__o")),
                ),
            ),
        ),
    )


def callable_type(builder, out, object_name, description, fields, same, binding, statements, exception_type=None):
    """A library's callable object type `obj` (a constructor, a converter) over `fields` (its own interface
    `<obj>_m`, every field exposed): described by `desc` (a host string expression), its own type, equal to another
    object of the interface when `same(other)` holds (`None`: any object of the interface), converting to and from
    nothing, bound by the empty binding `binding`; its call runs the host statements `stmts` (over `function` and
    `argument`) and throws `exception_type` (an expression over the object's fields; none by default).
    """
    interface = object_name + "_m"
    define_interface(builder, out, interface, *fields)
    define_object(builder, out, object_name, "callable", builder.record(*fields))
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, interface),
            *[entry(f, inner_field(builder, f)) for f, _ in fields],
        )
    )
    is_iface = has_aspect(builder, xx(builder), argument(builder, "other"), interface)
    self_type(
        builder,
        out,
        object_name,
        description,
        builder.aspect_dispatch(aspect_id(builder, "function"), aspect_id(builder, "bind")),
        no_cast_from(builder),
        cast_from_panic(builder),
        no_cast_to(builder),
        cast_to_panic(builder),
        body(
            builder,
            builder.return_(
                is_iface if same is None else and_bool(builder, is_iface, same(argument(builder, "other")))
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
    """A method value type `obj` (a `def_obj`, described `desc`): a value calling it runs `call_body` (its function
    aspect's `call`; `in_` reads the object's fields, `a(e, "argument")` the call's argument), as a reference's
    `move()` is."""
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
    """A type object `obj` that is its own type; `exporter` (an `option(eval.artifact_exporter)` expression) replaces
    the exporter of its data (`artifact_exporter_impl`) when the type exports itself; `merge` (a method body over
    `{xx, loc, others}`, yielding an `eresult(type)`) replaces the compiler's default merge rule
    (`type_merge_default`) as the type of a block landing this type's value arrives at first (the valued arms of an
    `if`/`match`, a try's value and its catch's, a labeled block's return sites and fall-through: the compiler asks
    the first valued arrival's type with the other arrivals' types in order, and casts every arrival to the answer).

    The type has its own identity (values.atz's `ident_i`, the aspect id minted here as `<obj>_ident_id`), answered
    ahead of `dispatch` so a type that delegates its other aspects to a representation never passes the
    representation's identity on: `is_equal` holds only for another type of this identity that `is_equal_` accepts.
    The module binds `values` (values.atz) before its types.

    Constants never lift: a type lifts only a runtime form of its own (a hand-written lift routed by its
    `dispatch`)."""
    define_interface(builder, out, object_name + "_ident")
    ident_t = builder.lower(builder.field(builder.use("values"), "ident_i"))
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "type"),
            entry("type", body(builder, builder.return_(outer(builder)))),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "ident_i"),
            entry("ident", body(builder, builder.return_(lower_use(builder, object_name + "_ident_id")))),
        )
    )
    same_ident = and_bool(
        builder,
        has_aspect_type(builder, xx(builder), argument(builder, "other"), ident_t),
        builder.equal(
            interface_call_no_argument(
                builder, ident_t, "ident", aspect_of_type(builder, xx(builder), argument(builder, "other"), ident_t)
            ),
            lower_use(builder, object_name + "_ident_id"),
        ),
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
                                builder.lower(builder.field(builder.use("values"), "ident_id")),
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
            entry("merge", type_merge_default(builder) if merge is None else merge),
            entry(
                "is_equal",
                body(
                    builder,
                    builder.if_only(builder.not_(same_ident), return_method(builder, bool_false(builder))),
                    *_body_statements(builder, is_equal_),
                ),
            ),
        )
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


def number_operator(builder, out, object_name, operator_name, ifaces, body_expression):
    """`op` for a binary operator (not a shift) of a register target's numeric type, `ifaces` its (integer, float,
    target type) aspect names. With a constant or an operand of the same type the operation is `body_expr`. Over
    an operand of another numeric type (the target's own integer or float type, not the 1-bit bool, not a wrapper
    reading as one) it widens losslessly: two integers of the same signedness to the wider one, two floats to the
    wider one, an integer to a float holding every value of it (its width at most half the float's, or at most 64
    for an 80-bit float, whose significand is 64 bits); the operator
    of the wider type then runs it. Signed with unsigned, and a pair neither side of which holds the other, is a
    captured error."""
    int_i, float_i, type_i = ifaces
    o = builder.use("__o")

    def bits(t_, interface):
        return aspect_call(builder, xx(builder), t_, interface, "bits")

    def numeric(t_):
        return and_bool(
            builder,
            or_bool(
                builder,
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), t_, int_i),
                    builder.not_(builder.equal(bits(t_, int_i), number(builder, 1))),
                ),
                has_aspect(builder, xx(builder), t_, float_i),
            ),
            is_equal(builder, xx(builder), t_, aspect_call(builder, xx(builder), t_, type_i, "ssa")),
        )

    def holds(t_, o_):
        return builder.if_else(
            has_aspect(builder, xx(builder), t_, int_i),
            and_bool(
                builder,
                has_aspect(builder, xx(builder), o_, int_i),
                builder.module_builder.operator_le(bits(o_, int_i), bits(t_, int_i)),
            ),
            builder.if_else(
                has_aspect(builder, xx(builder), o_, float_i),
                builder.module_builder.operator_le(bits(o_, float_i), bits(t_, float_i)),
                or_bool(
                    builder,
                    builder.module_builder.operator_le(
                        builder.module_builder.operator_mul(bits(o_, int_i), number(builder, 2)), bits(t_, float_i)
                    ),
                    and_bool(
                        builder,
                        builder.equal(bits(t_, float_i), number(builder, 80)),
                        builder.module_builder.operator_le(bits(o_, int_i), number(builder, 64)),
                    ),
                ),
            ),
        )

    def fail(message):
        return return_method(
            builder,
            error_code_value(
                builder,
                loc(builder),
                builder.concatenate(
                    builder.string(operator_name + ": "),
                    type_description(builder, outer(builder)),
                    builder.string(" and "),
                    type_description(builder, o),
                    builder.string(message),
                ),
            ),
        )

    statements = [
        builder.let("__bt", code_value_value_type(builder, argument(builder, "base"))),
        builder.let(
            "__o",
            builder.if_else(
                is_equal(builder, xx(builder), outer(builder), builder.use("__bt")),
                code_value_value_type(builder, argument(builder, "reference")),
                builder.use("__bt"),
            ),
        ),
        builder.if_only(
            and_bool(
                builder,
                numeric(outer(builder)),
                and_bool(builder, numeric(o), builder.not_(is_equal(builder, xx(builder), outer(builder), o))),
            ),
            builder.sequence(
                builder.if_only(
                    and_bool(
                        builder,
                        has_aspect(builder, xx(builder), outer(builder), int_i),
                        and_bool(
                            builder,
                            has_aspect(builder, xx(builder), o, int_i),
                            builder.not_(
                                builder.equal(
                                    aspect_call(builder, xx(builder), outer(builder), int_i, "signed"),
                                    aspect_call(builder, xx(builder), o, int_i, "signed"),
                                )
                            ),
                        ),
                    ),
                    fail(" mix signed and unsigned; convert one with wrap"),
                ),
                builder.if_only(
                    builder.not_(holds(outer(builder), o)),
                    builder.sequence(
                        builder.if_only(
                            builder.not_(holds(o, outer(builder))),
                            fail(" have no lossless common type; convert one with wrap, to_float or trunc"),
                        ),
                        builder.if_only(
                            builder.not_(
                                has_aspect_type(builder, xx(builder), o, operator_interface(builder, operator_name))
                            ),
                            fail(": no " + operator_name + " on the wider type"),
                        ),
                        return_method(
                            builder,
                            interface_call(
                                builder,
                                operator_interface(builder, operator_name),
                                operator_name,
                                aspect_of_type(builder, xx(builder), o, operator_interface(builder, operator_name)),
                                builder.record(
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("base", argument(builder, "base")),
                                    builder.entry("reference", argument(builder, "reference")),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        return_method(builder, body_expression),
    ]
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            operator_interface(builder, operator_name),
            entry(operator_name, body(builder, *statements)),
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
    """In a bound method's `call`: the receiver, the `recv` field (a code value) of the method value's type."""
    return inner_field(builder, "recv")


def aspect_of_type(builder, xx_, type_, interface_type):
    return builder.field(aspect_lookup(builder, xx_, type_, interface_type), "value")


def empty_tuple_type(builder):
    """The language's unit type, `()`."""
    return builder.call(
        builder.module_builder.builtin("types", "tuple"), builder.list_new(builder.module_builder.eval_type())
    )


def lower_wrapper(builder, type_expr):
    """The lowering wrapper (`eval.lower_empty`) over the type object `type_expr`: what a declaration or a callable
    type's function (a dependency, a constructor, an intrinsic) is in host code; lowered into a target body it is
    the empty value of that type, callable there."""
    return builder.call(
        builder.module_builder.eval_lower_empty(), builder.module_builder.as_(type_expr, eval_type(builder))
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
    define_object(builder, out, object_name, description, builder.record(entry("ty", eval_type(builder))))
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
                        builder.call(builder.eval_builtin("value_empty"), inner_field(builder, "ty")),
                    ),
                ),
            ),
            entry("drop", builder.eresult_ok(builder.module_builder.types_code(), code_none(builder, loc(builder)))),
            entry("fork", outer(builder)),
            entry("merge", builder.eresult_ok(builder.module_builder.eval_binding(), outer(builder))),
        )
    )


def bind_empty(builder, binding_obj):
    """Aspect `bind` of a type whose values are empty: the binding holds the type."""
    return builder.eresult_ok(
        builder.module_builder.types_bind_result(),
        builder.call(
            builder.module_builder.eval_bind_result(),
            builder.record(
                entry("code", code_none(builder, loc(builder))),
                entry("binding", construct(builder, binding_obj, entry("ty", outer(builder)))),
            ),
        ),
    )


def unique_type(builder):
    return builder.module_builder.types_unique()


def fresh_unique(builder):
    """A fresh identity. Definitions and dependencies are keyed by one, never by a name: names are hints."""
    return builder.call(builder.eval_builtin("fresh_unique"), builder.tuple())


def define_record(builder, out, object_name, description, fields):
    """A host object type `obj` holding the record `fields` ((name, type) pairs), each field read by an accessor method
    of its name."""
    define_object(builder, out, object_name, description, builder.record(*[entry(n, t_) for n, t_ in fields]))
    for n, t_ in fields:
        accessor(builder, out, object_name, n, t_)


def module_definitions_lookup(builder, out, module, defobj):
    """On a target module holding `defs` (a list of `defobj`): `def_ref(id)` yields the symbol defined for `id`,
    none when the module has none; and `def_add({id, ref})` records one, yielding `ref`.
    """
    method(
        builder,
        out,
        module,
        "def_ref",
        unique_type(builder),
        builder.call(builder.module_builder.types_option(), string_type(builder)),
        builder.sequence(
            builder.let("hit", builder.record(entry("v", builder.option_none(string_type(builder))))),
            builder.foreach(
                inner_field(builder, "defs"),
                "d0",
                builder.if_only(
                    builder.equal(builder.call_method(builder.use("d0"), "id", builder.tuple()), builder.use("arg")),
                    builder.module_builder.set(
                        builder.field(builder.use("hit"), "v"),
                        builder.option_some(
                            string_type(builder), builder.call_method(builder.use("d0"), "ref", builder.tuple())
                        ),
                    ),
                ),
            ),
            builder.return_(builder.field(builder.use("hit"), "v")),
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
                    builder, defobj, entry("id", argument(builder, "id")), entry("ref", argument(builder, "ref"))
                ),
            ),
            builder.return_(argument(builder, "ref")),
        ),
    )


def symbol_of(builder, hint, identity, separator="."):
    """The symbol of the identity `id_` (a unique): `<ident of hint><sep><ident of the unique's canonical text>`;
    unique across every compile, so a definition keeps its symbol wherever it is assembled. `sep` is the target's
    separator: `.` (llvm), `$` for js (a valid identifier)."""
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
    """On a target holding `module_defs` (glsl): the symbol `mod` defines for the identity `id_`: the one already
    recorded, else `define` (an expression yielding the new symbol) recorded under `id_`."""
    return builder.match_of(
        builder.call_method(module, "def_ref", identity),
        "__d",
        None,
        entry("some", builder.use("__d")),
        entry(
            "none", builder.call_method(module, "def_add", builder.record(entry("id", identity), entry("ref", define)))
        ),
    )


def pointer_at_method(builder, out, object_name, interface, label):
    """The pointer type `obj`'s one member, `at`: `p.at(i)` is the place of the `i`th element after `p` (`i` a
    constant or a runtime integer; the pointer interface `iface`'s `at_place`). A pointer has no fields: a pointee's
    field is reached through its element, `p.at(0).f`. The result borrows from the receiver as the receiver does."""
    meth = object_name + "_at_meth"
    method_type(builder, out, meth, label + " pointer at", fields=(entry("ptr", eval_type(builder)),), tracked=True)
    out.append(
        builder.implement_interface(
            builder.use(meth),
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
                                inner_field(builder, "ptr"),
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
            builder.use(meth),
            builder.field(builder.use("values"), "mkind_i"),
            entry(
                "method_kinds",
                builder.record(
                    entry(
                        "self",
                        builder.call(
                            builder.lower(builder.field(builder.use("values"), "ms_inherit")), builder.record()
                        ),
                    ),
                    entry(
                        "result",
                        builder.call(
                            builder.lower(builder.field(builder.use("values"), "mr_borrow")), builder.record()
                        ),
                    ),
                ),
            ),
        )
    )
    method_fields(builder, out, object_name, [("at", meth, [entry("ptr", outer(builder))])])


def pointer_at(builder, ptr, index):
    """The place of the `index`th element after the pointer `ptr` (`ptr.at(index)`: a pointer's one member)."""
    return builder.call(builder.field(ptr, "at"), index)


def read_reference(builder, code_value):
    """eresult(cve): the value `cv` where nothing fixes its type (a named conversion's source, a pointer offset, an
    element index): a reference (values.atz's `under_i`: a borrow, the address of its place) cast to its under, which
    reads the place; any other value as it is."""
    ui = builder.lower(builder.field(builder.use("values"), "under_i"))
    return builder.if_else(
        has_aspect_type(builder, xx(builder), code_value_value_type(builder, code_value), ui),
        cast_value(
            builder,
            xx(builder),
            loc(builder),
            interface_call_no_argument(
                builder,
                ui,
                "under",
                aspect_of_type(builder, xx(builder), code_value_value_type(builder, code_value), ui),
            ),
            code_value,
        ),
        ok_code_value(builder, code_value),
    )


def named_conversion(builder, out, bind, name, source_ok, to_ok, make):
    """A named conversion as a const function `{value, to}`: `make(cv, to)` (an eresult(cve)) when the value's type
    satisfies `src_ok` and the constant type `to` satisfies `to_ok`, else an error naming both. The unsafe
    conversions (pointer to pointer, pointer to integer, integer to pointer) are these: `as` never does them.
    """
    const_function(
        builder,
        out,
        bind,
        name,
        body(
            builder,
            builder.let("argv", argument(builder, "argument")),
            builder.if_only(
                builder.not_(code_value_has_value(builder, builder.use("argv"))),
                return_method(builder, error_code_value(builder, loc(builder), name + ": argument has no value")),
            ),
            builder.let(
                "rk",
                aspect_lookup(
                    builder,
                    xx(builder),
                    code_value_value_type(builder, builder.use("argv")),
                    aspect_interface(builder, "record"),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("rk"), "is_some")),
                return_method(
                    builder, error_code_value(builder, loc(builder), name + ": argument must be {value, to}")
                ),
            ),
            builder.let(
                "fields",
                interface_call(
                    builder,
                    aspect_interface(builder, "record"),
                    "take_fields",
                    builder.field(builder.use("rk"), "value"),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("value", code_value_value(builder, builder.use("argv"))),
                    ),
                ),
            ),
            gather_let(builder, "__nc"),
            part_option(
                builder,
                "__nc",
                "valuecv",
                code_value_type(builder),
                lambda fail: [
                    builder.let(
                        "valuecv",
                        unwrap_or(
                            builder, builder.call_method(builder.use("fields"), "get", builder.string("value")), fail
                        ),
                    ),
                    builder.if_only(
                        builder.not_(code_value_has_value(builder, builder.use("valuecv"))),
                        fail(name + ": value has no value"),
                    ),
                ],
            ),
            part_option(
                builder,
                "__nc",
                "to",
                eval_type(builder),
                lambda fail: const_type_argument(
                    builder,
                    name,
                    unwrap_or(builder, builder.call_method(builder.use("fields"), "get", builder.string("to")), fail),
                    "to",
                    fail,
                ),
            ),
            fail_gathered(builder, "__nc", fail_return(builder)),
            part_value(builder, "valuecv"),
            part_value(builder, "to"),
            # a reference converts as the value of its place
            builder.let("readcv", unwrap_code_value_method(builder, read_reference(builder, builder.use("valuecv")))),
            builder.let("st", code_value_value_type(builder, builder.use("readcv"))),
            builder.if_only(
                builder.not_(and_bool(builder, source_ok(builder.use("st")), to_ok(builder.use("to")))),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string(name + ": no conversion from "),
                            type_description(builder, builder.use("st")),
                            builder.string(" to "),
                            type_description(builder, builder.use("to")),
                        ),
                    ),
                ),
            ),
            builder.return_(make(builder.use("readcv"), builder.use("to"))),
        ),
    )


def allocate_or_trap(builder, alloc, to_int, int_ty, trap):
    """`alloc` (a pointer expression) when it is not null, else `trap` (a statement): `to_int` is the target's
    `ptr_to_int` and `int_ty` its address-sized integer type, both resolved for the staging depth. Allocation failure
    is never a value to handle: nothing in the language can recover from it."""
    return builder.module_builder.labeled(
        "alloc",
        builder.sequence(
            builder.let("__p", alloc),
            builder.if_only(
                builder.equal(convert(builder, to_int, builder.use("__p"), int_ty), builder.number(0)), trap
            ),
            builder.module_builder.return_to("alloc", builder.use("__p")),
        ),
    )


def convert(builder, function, value, to):
    """A call of a named conversion `fn` (`ptr_cast`, `ptr_to_int`, `int_to_ptr`, `fn_to_ptr`, resolved for the
    caller's staging depth) of `value` to the type `to`."""
    return builder.call(function, builder.record(entry("value", value), entry("to", to)))


def dependency_type(
    builder,
    out,
    object_name,
    description,
    fields,
    host_function,
    with_argument,
    binding_obj,
    exception_type=None,
    uncalled=(),
):
    """A dependency as a callable type: its function value (its empty, what the dependency's lowering wrapper
    lowers to in a target body) calls the host function `h_fn` with the stored `fields` (name first) after its
    identity `id` (a fresh unique the constructor mints: two dependencies are the same only when they are the same
    instance, never because their names agree), and the call's argument when `with_argument`. The interface
    `<obj>_m` reads every field, so a target can define the dependency without calling it (a function reference).
    `exception_type` is the function aspect's `exception_type` expression over the fields (what a call of the
    dependency throws, so the caller guards it; none by default). The fields named in `uncalled` are not given to
    `h_fn` (what only the dependency's definition reads).
    """
    fields = [("id", unique_type(builder))] + list(fields)
    define_interface(builder, out, object_name + "_m", *[entry(f, ft) for f, ft in fields])
    define_object(builder, out, object_name, description, builder.record(*[entry(f, ft) for f, ft in fields]))
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, object_name + "_m"),
            *[entry(f, inner_field(builder, f)) for f, _ in fields],
        )
    )
    self_type(
        builder,
        out,
        object_name,
        builder.concatenate(builder.string(description + " "), inner_field(builder, "name")),
        builder.aspect_dispatch(
            aspect_id(builder, "function"), aspect_id(builder, "bind"), lower_use(builder, object_name + "_m_id")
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), object_name + "_m"),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), object_name + "_m", "id"),
                    ),
                )
            ),
        ),
    )
    h_args = [entry("xx", xx(builder)), entry("loc", loc(builder))] + [
        entry(f, inner_field(builder, f)) for f, _ in fields if f not in uncalled
    ]
    if with_argument:
        h_args.append(entry("argument", argument(builder, "argument")))
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.return_(
                        as_eresult(builder, host_call_record(builder, host_function, *h_args), code_value_type(builder))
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
            entry("bind", bind_empty(builder, binding_obj)),
        )
    )


def dependency_declare_implementation(builder, out, object_name, target, declare_fields, compile_body, declare_args=()):
    """The host functions `c_func_declare{name, params, ty}` (the function dependency `obj` without its body, as
    its lowering wrapper) and `c_func_impl{dep, body}` (its body given once, compiled then into the dependency's
    cell; the completed dependency, `dep` the wrapper; a second body is an error at it). A dependency used while
    unimplemented is found at assembly. `declare_fields` are the target's further fields of the dependency (its
    `cell` among them), as `c_func_declare` sets them; `compile_body(e, field)` the target's statements compiling
    the body into the cell, over the dependency's fields `field(name)` (`body` the one given); `declare_args` the
    target's further (name, type) arguments of `c_func_declare` (what `declare_fields` read with `a`)."""
    method(
        builder,
        out,
        object_name,
        "impl_body",
        builder.module_builder.types_expr(),
        builder.tuple(),
        builder.sequence(
            *compile_body(builder, lambda f_: builder.use("arg") if f_ == "body" else inner_field(builder, f_)),
            builder.return_(builder.tuple()),
        ),
    )
    function_definition(
        builder,
        out,
        target,
        "c_func_declare",
        builder.record(
            entry("name", string_type(builder)),
            entry("params", builder.list_type(string_type(builder))),
            entry("ty", eval_type(builder)),
            *[entry(n, t_) for n, t_ in declare_args],
        ),
        builder.module_builder.eval_value(),
    )
    function_implementation(
        builder,
        out,
        "c_func_declare",
        body(
            builder,
            builder.let("__fid", fresh_unique(builder)),
            builder.return_(
                lower_wrapper(
                    builder,
                    construct(
                        builder,
                        object_name,
                        entry("id", builder.use("__fid")),
                        entry("name", argument(builder, "name")),
                        entry("params", argument(builder, "params")),
                        entry("ty", argument(builder, "ty")),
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
        "c_func_impl",
        builder.record(
            entry("dep", builder.module_builder.eval_value()), entry("body", builder.module_builder.types_expr())
        ),
        builder.module_builder.eval_value(),
    )
    function_module_throws(builder, "c_func_impl")
    not_dep = target + ": c_func_impl: dep must be a function dependency (c_func_declare)"
    dep_steps = [
        builder.let(
            name,
            builder.match_eresult(
                builder.call(builder.module_builder.reinterpret(), builder.tuple(builder.use("dloc"), value, type_)),
                "__s",
                builder.use("__s"),
                module_fail(builder, builder.use("dloc"), not_dep),
            ),
        )
        for name, value, type_ in [
            ("dvoc", argument(builder, "dep"), value_object_const_type(builder)),
            ("dle", builder.field(builder.use("dvoc"), "data"), builder.module_builder.types_lower_empty()),
            ("d", builder.field(builder.use("dle"), "type"), builder.lower(object_type(builder, object_name))),
        ]
    ]
    function_implementation(
        builder,
        out,
        "c_func_impl",
        body(
            builder,
            builder.let("dloc", builder.call(builder.eval_builtin("expr_loc"), argument(builder, "body"))),
            # `dep` must be this target's function dependency: each step of unwrapping it is an error at the body
            *dep_steps,
            builder.let(
                "dcell",
                interface_call_no_argument(
                    builder, builder.lower(object_type(builder, object_name + "_m")), "cell", builder.use("d")
                ),
            ),
            builder.if_only(
                or_bool(
                    builder,
                    builder.field(builder.call_method(builder.use("dcell"), "unit", builder.tuple()), "is_some"),
                    builder.not_(
                        builder.equal(
                            builder.field(builder.call_method(builder.use("dcell"), "errs", builder.tuple()), "len"),
                            builder.int_of(0),
                        )
                    ),
                ),
                module_fail(
                    builder,
                    builder.use("dloc"),
                    builder.concatenate(
                        builder.string(target + ": function dependency "),
                        interface_call_no_argument(
                            builder, builder.lower(object_type(builder, object_name + "_m")), "name", builder.use("d")
                        ),
                        builder.string(" is implemented twice"),
                    ),
                ),
            ),
            builder.call_method(builder.use("d"), "impl_body", argument(builder, "body")),
            builder.return_(argument(builder, "dep")),
        ),
    )


def exit_value_hook(builder, is_target, carried, holds=False):
    """The target hook `exit_value`: a value of the target's (`is_target(cv)`, a Python function over the code value
    expression) leaving a block is carried to the block's landing (stored there, read back as the block's result),
    as `carried(cv)`: a stand-in (a declaration's, a global's) as the value it names, so the landing is typed with
    the base type; any other value (a constant, a host object) is the block's result itself, carried by nothing. On a
    target whose values can be borrows (`holds`), the carried value holds its borrow across the block's drops
    (values.atz's `carry`): the target's `exit` converts it to the landing's type after them, which the landing value
    then holds until it is consumed."""

    def ev(carries, code_value):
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
                return_method(builder, ev(builder.boolean(False), argument(builder, "cv"))),
            ),
            builder.let("__cv2", carried(argument(builder, "cv"))),
            *(
                [
                    builder.let(
                        "__cv3",
                        unwrap_method(
                            builder,
                            builder.call(
                                builder.lower(builder.field(builder.use("values"), "carry")),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("cv", builder.use("__cv2")),
                                ),
                            ),
                            builder.module_builder.types_exit_value(),
                        ),
                    )
                ]
                if holds
                else []
            ),
            builder.return_(ev(builder.not_(builder.boolean(False)), builder.use("__cv3" if holds else "__cv2"))),
        ),
    )


def can_cast_from_self(builder):
    return body(builder, builder.return_(is_equal(builder, xx(builder), outer(builder), source_type(builder))))


def cast_from_self(builder):
    return body(builder, builder.return_(ok_code_value(builder, argument(builder, "cv"))))


def record_host(builder):
    """The `record` hook's record of parts none of which is the target's own value: the host record of the parts
    (`eval.record_value`). The builtin refuses a part holding a runtime value (a dynamic-target register); the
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
            "__r",
            builder.use("__r"),
            builder.module_builder.panic(builder.string("record: a runtime value among the parts of a host record")),
        ),
    )


def record_target(builder, fields):
    """The cve of a record of the host cves `fields` (constkey -> eresult(cve)) made by the expression's target: the
    `record` method of `xx.target`, the path of a record literal, so its runtime parts bind and drop as a
    literal's."""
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
                                "__o",
                                builder.match_eresult(
                                    builder.call(
                                        builder.module_builder.reinterpret(),
                                        builder.tuple(
                                            loc(builder),
                                            builder.field(builder.use("__o"), "data"),
                                            builder.module_builder.types_lower_empty(),
                                        ),
                                    ),
                                    "__w",
                                    builder.call(
                                        builder.eval_builtin("value_empty"),
                                        builder.field(builder.use("__w"), "type"),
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


def identifier_of(builder, s):
    """`s` with every byte outside [A-Za-z0-9_] replaced by `_`: a name usable in emitted llvm."""

    def in_range(n, lo, hi):
        return and_bool(
            builder,
            builder.module_builder.operator_ge(n, number(builder, ord(lo))),
            builder.module_builder.operator_le(n, number(builder, ord(hi))),
        )

    n = builder.module_builder.as_(builder.use("__b"), int_type(builder))
    ok = or_bool(
        builder,
        or_bool(builder, in_range(n, "a", "z"), in_range(n, "A", "Z")),
        or_bool(builder, in_range(n, "0", "9"), builder.equal(n, number(builder, ord("_")))),
    )
    return builder.module_builder.labeled(
        "ident",
        builder.sequence(
            builder.let("__out", builder.list_new(builder.module_builder.types_byte())),
            builder.foreach(
                builder.call(builder.module_builder.eval_str_utf8(), s),
                "__b",
                builder.if_else(
                    ok,
                    push(builder, builder.use("__out"), builder.use("__b")),
                    builder.foreach(
                        builder.call(builder.module_builder.eval_str_utf8(), builder.string("_")),
                        "__u",
                        push(builder, builder.use("__out"), builder.use("__u")),
                    ),
                ),
            ),
            builder.module_builder.return_to(
                "ident",
                builder.match_of(
                    builder.call(builder.eval_builtin("str_from_utf8"), builder.use("__out")),
                    "__s",
                    None,
                    entry("some", builder.use("__s")),
                    entry("none", builder.module_builder.panic(builder.string("ident_of: bytes are not valid UTF-8"))),
                ),
            ),
        ),
    )


def const_type_argument(builder, label, code_value, bind, fail=None):
    """Binds `bind` to the type the code-value `cv` holds, else errors out of the const function (`fail(message)`,
    the error result by default): a constant type value (its type has the `type` aspect; what `const_result` and
    `macro_types` yield too)."""
    fail = fail or fail_return(builder)
    return [
        builder.let(
            bind + "_tk",
            aspect_lookup(
                builder, xx(builder), code_value_value_type(builder, code_value), aspect_interface(builder, "type")
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use(bind + "_tk"), "is_some")),
            fail(
                builder.concatenate(
                    builder.string(label + ": " + bind + " must be a constant type, not a "),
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
                builder.field(builder.use(bind + "_tk"), "value"),
                code_value_value(builder, code_value),
            ),
        ),
    ]


ITERATOR_METHODS = ["iter", "step", "get"]


def unit_iterator_methods(builder, out, object_name, label, unit_value):
    """The iterator protocol of a stateless iterable type `obj` whose iteration never ends (`loop`): `iter` is the
    value itself, `step` always true (a constant: the loop's exit test folds away), `get` the unit `unit_value()`."""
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
        meth = object_name + "_" + name + "_meth"
        method_type(builder, out, meth, label + "." + name)
        out.append(
            builder.implement_interface(
                builder.use(meth),
                aspect_interface(builder, "function"),
                entry("call", body(builder, builder.return_(ok_code_value(builder, result())))),
                entry("exception_type", builder.option_type_lowered_none()),
            )
        )
    method_fields(builder, out, object_name, [(name, object_name + "_" + name + "_meth") for name in ITERATOR_METHODS])


def method_fields(builder, out, object_name, methods, when=None):
    """`field` on `obj` values: `methods` is a list of `(name, meth_obj)` or `(name, meth_obj, fields)`; the field
    `name` yields a bound method, a value of the callable type `meth_obj` (a `method_type`, made with the further
    `fields`) whose data is the receiver and whose call runs the operation; `when(name)`, when given, is a condition
    (over the type's fields) for the method to exist.
    """

    def cond(m):
        same = key_equals(builder, argument(builder, "key"), m)
        return same if when is None else and_bool(builder, same, when(m))

    def bound(m):
        name, meth_obj, *extra = m
        return builder.call(
            builder.eval_builtin("value_empty"),
            construct(
                builder,
                meth_obj,
                *(extra[0] if extra else ()),
                entry(
                    "recv",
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
                            cond(m[0]),
                            return_method(
                                builder,
                                ok_code_value(
                                    builder,
                                    code_value_of(
                                        builder, code_value_code(builder, argument(builder, "value")), bound(m)
                                    ),
                                ),
                            ),
                        )
                        for m in methods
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
    """A bound method's type `obj`, one per method: a value of it is the method bound to its receiver `recv` (a code
    value) beside the further `fields`; callable (its `function` aspect is the caller's to implement). `desc_expr` is
    the type's description when it is not the constant `desc`. With `tracked`, the type also answers how the call
    borrows its receiver (values.atz's `mkind_i`, the caller's to implement too)."""
    define_object(
        builder, out, object_name, description, builder.record(*fields, entry("recv", code_value_type(builder)))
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


def conversion_method(builder, out, object_name, label, module, operator_name, statements):
    """The bound method type `obj` of a numeric conversion method `op_` on a register target (`label` names it in
    errors): its call takes the target type as the host local `to`, puts the receiver in a register of the module
    `mod` (`ssa`; the host local `v`, of type `st`) and runs `stmts`; a source and target kind none of them takes is
    the error."""
    method_type(builder, out, object_name, label + " conversion " + operator_name)
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    gather_let(builder, "__cm"),
                    part_option(
                        builder,
                        "__cm",
                        "to",
                        eval_type(builder),
                        lambda fail: const_type_argument(
                            builder, label + " conversion", argument(builder, "argument"), "to", fail
                        ),
                    ),
                    part_option(
                        builder,
                        "__cm",
                        "v",
                        code_value_type(builder),
                        lambda fail: [
                            builder.let(
                                "v",
                                unwrap_or(
                                    builder,
                                    as_eresult(
                                        builder,
                                        ssa(
                                            builder,
                                            xx(builder),
                                            loc(builder),
                                            module,
                                            code_value_of(
                                                builder,
                                                code_value_code(builder, argument(builder, "function")),
                                                code_value_value(builder, receiver_of(builder)),
                                            ),
                                        ),
                                        code_value_type(builder),
                                    ),
                                    fail,
                                ),
                            )
                        ],
                    ),
                    fail_gathered(builder, "__cm", fail_return(builder)),
                    part_value(builder, "to"),
                    part_value(builder, "v"),
                    builder.let("st", code_value_value_type(builder, builder.use("v"))),
                    *statements,
                    builder.return_(
                        error_code_value(
                            builder,
                            loc(builder),
                            builder.concatenate(
                                builder.string(label + ": no conversion " + operator_name + " from "),
                                type_description(builder, builder.use("st")),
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


def method_object(object_name, name):
    """The name of the bound method type of `obj`'s method `name` (`handle_type`)."""
    return object_name + "_" + name + "_meth"


def is_const_expression(expr):
    """Whether the staged expression `expr` is a constant: a literal, a lowered value, or arithmetic over those."""
    ((kind, v),) = expr["variant"].items()
    if kind in ("literal", "lower"):
        return True
    if kind == "operator_binary":
        return is_const_expression(v["base"]) and is_const_expression(v["reference"])
    if kind == "operator_unary":
        return is_const_expression(v["base"])
    return False


def int_as(builder, n, type_):
    """The integer expression `n` as the integer type `type_`: a constant casts (range-checked by the target), a
    runtime value wraps (`wrap`)."""
    if is_const_expression(n):
        return builder.module_builder.as_(n, type_)
    return builder.call(builder.field(n, "wrap"), type_)


def staged_in(builder, expr):
    return unwrap_code_value_method(builder, const_eval_in(builder, xx(builder), loc(builder), builder.stage(expr)))


def codes(builder, *codes):
    return unwrap_method(builder, code_sequence(builder, *codes), builder.module_builder.types_code_value())


def zero_of(builder, store_type):
    """The code value of the zero of `store_type` (values.atz's `zero_i`; the module binds `values`)."""
    return unwrap_code_value_method(
        builder,
        interface_call(
            builder,
            builder.lower(builder.field(builder.use("values"), "zero_i")),
            "zero",
            builder.field(
                aspect_lookup(
                    builder, xx(builder), store_type, builder.lower(builder.field(builder.use("values"), "zero_i"))
                ),
                "value",
            ),
            builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
        ),
    )


def retag_values(builder, code_value, type_):
    """The runtime value of `cv` (a variable reference: it is spliced twice) viewed as `typ` (values.atz's `retag`,
    implemented by the target's value objects), with the code of `cv`."""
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


def self_value(builder, type_field="pv"):
    """The handle value (the receiver `recv`) in a method body's staged code, as one of the handle's types."""
    return builder.module_builder.as_(graft(builder, builder.use("recv")), builder.lower(builder.use(type_field)))


def argument_holds_let(builder):
    """Statement: the call's `holds` list, the {type, id} of each argument borrow held for the call (`arg_hold_stmts`,
    ended by `arg_holds_release`)."""
    return builder.let(
        "holds",
        builder.list_new(
            builder.record(entry("type", builder.module_builder.eval_type()), entry("id", int_type(builder)))
        ),
    )


def argument_hold_statements(builder, handle_value_name, fail_errs):
    """Statements: the converted argument (the variable `hv_name`, read anew at each use) is held for the call
    (values.atz's `arg_hold`): every argument borrow of the call coexists, so overlapping ones conflict; the hold is
    pushed to `holds` (`arg_holds_let`); a conflicting live borrow leaves by `fail_errs(errors)`."""
    return [
        builder.let(
            "__ah",
            builder.match_eresult(
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "arg_hold")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("type", code_value_value_type(builder, builder.use(handle_value_name))),
                    ),
                ),
                "__r",
                builder.module_builder.as_(builder.use("__r"), int_type(builder)),
                fail_errs(builder.use("__r")),
            ),
        ),
        push(
            builder,
            builder.use("holds"),
            builder.record(
                entry("type", code_value_value_type(builder, builder.use(handle_value_name))),
                entry("id", builder.use("__ah")),
            ),
        ),
    ]


def argument_holds_release(builder):
    """Statement: the call has all its arguments: their holds (`holds`) end (values.atz's `arg_release`; nothing is
    checked before the call returns)."""
    return builder.foreach(
        builder.use("holds"),
        "__ho",
        builder.sequence(
            builder.let(
                "__hr",
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "arg_release")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("type", builder.field(builder.use("__ho"), "type")),
                        entry("id", builder.field(builder.use("__ho"), "id")),
                    ),
                ),
            )
        ),
    )


def taken_whole(builder, handle_value, fail):
    """Statements: a value made of the converted value `hv` (a handle of its representation, a composite of its
    part: `hv` is that value's alone, no other derives from it) takes it as a call takes an argument (values.atz's
    `arg_hold`, released at once: the made value holds no borrow of its own, a borrow is tracked only as a value of
    its own type), so what the conversion made it hold (a borrow's reservation, lifetimes.atz's `cast_held`) ends; a
    conflicting live borrow leaves by `fail(errors)`."""
    return [
        builder.let(
            "__hh",
            builder.match_eresult(
                builder.call(
                    builder.lower(builder.field(builder.use("values"), "arg_hold")),
                    builder.record(
                        entry("xx", xx(builder)),
                        entry("loc", loc(builder)),
                        entry("type", code_value_value_type(builder, handle_value)),
                    ),
                ),
                "__hr",
                builder.use("__hr"),
                fail(builder.use("__hr")),
            ),
        ),
        builder.let(
            "__hn",
            builder.call(
                builder.lower(builder.field(builder.use("values"), "arg_release")),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("type", code_value_value_type(builder, handle_value)),
                    entry("id", builder.use("__hh")),
                ),
            ),
        ),
    ]


def handle_binding(builder, out, object_name, description):
    """A binding of a handle value: the representation's binding (`inner`), whose uses are converted to the
    representation type (`rep`: what a use of the representation's binding holds as a value, a loaded borrow's
    reservation, ends there, and what the conversion made it hold ends as the handle takes it, `taken_whole`, as
    the handle's cast from it does) and retagged as the handle type (`ty`);
    assignments through it rebind the representation and wrap again."""
    bt = builder.module_builder.eval_binding()
    from_type = builder.module_builder.builtin("eval", "binding_setter")
    setter_obj = object_name + "_s"
    define_object(
        builder,
        out,
        object_name,
        description,
        builder.record(entry("inner", bt), entry("ty", eval_type(builder)), entry("rep", eval_type(builder))),
    )
    accessor(builder, out, object_name, "inner", bt)
    define_object(
        builder,
        out,
        setter_obj,
        description + " setter",
        builder.record(entry("setter", from_type), entry("ty", eval_type(builder)), entry("rep", eval_type(builder))),
    )

    def wrap(inner):
        return construct(
            builder,
            object_name,
            entry("inner", inner),
            entry("ty", inner_field(builder, "ty")),
            entry("rep", inner_field(builder, "rep")),
        )

    out.append(
        builder.implement_interface(
            builder.use(object_name),
            bt,
            entry(
                "use",
                use_then(
                    builder,
                    interface_call(
                        builder,
                        bt,
                        "use",
                        inner_field(builder, "inner"),
                        builder.record(
                            entry("xx", xx(builder)),
                            entry("loc", loc(builder)),
                            entry(
                                "setter",
                                construct(
                                    builder,
                                    setter_obj,
                                    entry("setter", argument(builder, "setter")),
                                    entry("ty", inner_field(builder, "ty")),
                                    entry("rep", inner_field(builder, "rep")),
                                ),
                            ),
                            entry("code", argument(builder, "code")),
                        ),
                    ),
                    lambda u: builder.module_builder.labeled(
                        "__hu",
                        builder.sequence(
                            builder.let(
                                "__hc",
                                builder.match_eresult(
                                    cast_value(builder, xx(builder), loc(builder), inner_field(builder, "rep"), u),
                                    "__hx",
                                    builder.use("__hx"),
                                    builder.module_builder.return_to(
                                        "__hu", builder.eresult_errors(code_value_type(builder), builder.use("__hx"))
                                    ),
                                ),
                            ),
                            *taken_whole(
                                builder,
                                builder.use("__hc"),
                                lambda errs: builder.module_builder.return_to(
                                    "__hu", builder.eresult_errors(code_value_type(builder), errs)
                                ),
                            ),
                            builder.module_builder.return_to(
                                "__hu",
                                ok_code_value(
                                    builder, retag_values(builder, builder.use("__hc"), inner_field(builder, "ty"))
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
                    bt,
                    "drop",
                    inner_field(builder, "inner"),
                    builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                ),
            ),
            entry("fork", wrap(fork_inner(builder, bt, inner_field(builder, "inner")))),
            entry(
                "merge",
                body(
                    builder,
                    builder.let("inners", builder.list_new(bt)),
                    builder.foreach(
                        argument(builder, "others"),
                        "o",
                        builder.push(
                            builder.use("inners"),
                            builder.call_method(
                                reinterpret(builder, builder.use("o"), object_name), "inner", builder.tuple()
                            ),
                        ),
                    ),
                    builder.let(
                        "m",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                bt,
                                "merge",
                                inner_field(builder, "inner"),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("others", builder.use("inners")),
                                ),
                            ),
                            bt,
                        ),
                    ),
                    builder.return_(builder.eresult_ok(bt, wrap(builder.use("m")))),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(setter_obj),
            from_type,
            entry(
                "get",
                builder.match_of(
                    setter_get(builder, inner_field(builder, "setter")),
                    "__g",
                    None,
                    entry("none", builder.option_none(bt)),
                    entry(
                        "some",
                        builder.option_some(
                            bt,
                            builder.call_method(
                                reinterpret(builder, builder.use("__g"), object_name), "inner", builder.tuple()
                            ),
                        ),
                    ),
                ),
            ),
            entry(
                "set",
                interface_call(
                    builder,
                    from_type,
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
                                entry("ty", inner_field(builder, "ty")),
                                entry("rep", inner_field(builder, "rep")),
                            ),
                        ),
                        entry("drop_modified", argument(builder, "drop_modified")),
                    ),
                ),
            ),
        )
    )


def handle_binds(builder, out, object_name, under, binding_obj, description):
    """`bind` and `initial_bind` of a handle type: the representation's, wrapped so uses keep the handle type."""
    br_t = builder.module_builder.types_bind_result()
    bt = builder.module_builder.eval_binding()

    def wrap(inner):
        return construct(
            builder,
            binding_obj,
            entry("inner", inner),
            entry("ty", outer(builder)),
            entry("rep", inner_field(builder, under)),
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
                        "ub",
                        aspect_lookup(
                            builder, xx(builder), inner_field(builder, under), builder.module_builder.eval_aspect_bind()
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("ub"), "is_some")),
                        return_method(
                            builder,
                            builder.eresult_error(
                                br_t,
                                loc(builder),
                                builder.string(description + ": the representation cannot be bound"),
                            ),
                        ),
                    ),
                    builder.let(
                        "r",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_bind(),
                                "bind",
                                builder.field(builder.use("ub"), "value"),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry(
                                        "cv",
                                        retag_values(builder, argument(builder, "cv"), inner_field(builder, under)),
                                    ),
                                ),
                            ),
                            br_t,
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            br_t,
                            builder.call(
                                builder.module_builder.eval_bind_result(),
                                builder.record(
                                    entry("code", builder.field(builder.use("r"), "code")),
                                    entry("binding", wrap(builder.field(builder.use("r"), "binding"))),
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
                        "ui",
                        aspect_lookup(
                            builder,
                            xx(builder),
                            inner_field(builder, under),
                            builder.module_builder.eval_aspect_initial_bind(),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.field(builder.use("ui"), "is_some")),
                        return_method(
                            builder,
                            builder.eresult_error(
                                bt,
                                loc(builder),
                                builder.string(description + ": the representation cannot be a parameter"),
                            ),
                        ),
                    ),
                    builder.let(
                        "r",
                        unwrap_method(
                            builder,
                            interface_call(
                                builder,
                                builder.module_builder.eval_aspect_initial_bind(),
                                "initial_bind",
                                builder.field(builder.use("ui"), "value"),
                                builder.record(
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("slot", argument(builder, "slot")),
                                ),
                            ),
                            bt,
                        ),
                    ),
                    builder.return_(builder.eresult_ok(bt, wrap(builder.use("r")))),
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
    under="pv",
    from_under=True,
    description_expression=None,
    identity=None,
    ptr_cast=None,
    identity_eq=None,
    field=None,
    extra_dispatch=(),
    kinds=None,
    place_keys=None,
):
    """A handle type over a representation (the field `under`: a pointer, or a tuple): its field aspect gives the
    places (`places` maps a name to the staged place over `self_as`, the handle as its representation or, through
    `ptr_cast`, a host expression for the target's pointer conversion bound as the host local `ptr_cast`, as one of
    its other pointer-typed fields) and the methods;
    it delegates the rest to the representation and retags from its values. With `from_under`, a value of exactly
    the representation type casts to the handle (a pointer handle is made from its pointer); without, only the handle
    itself does, and the module offers a constructor. `desc_expr` is the type's description when it is not the
    constant `desc`; `identity` names the field that two handle types must agree on to be equal (the element or key
    type), else any two are; `identity_eq(mine, theirs)` compares the identity field when it is not a type.
    `field`, when given, is `(field body, keys)` replacing the field aspect made from `places` and `methods` (a
    handle whose members are not fixed when its type object is defined); `extra_dispatch` is further (aspect id,
    aspect value) pairs the type answers itself (values.atz's aspects, say) instead of through its representation;
    Each method gets its own bound method type (`method_obj(obj, name)`, over the handle type `ht` and the receiver;
    `handle_methods` implements the calls); `kinds` maps each method to how it borrows the receiver, `(self, result)`
    with `self` "shared", "mut" or "inherit" and `result` "value" or "borrow" (values.atz's `ms_*` and `mr_*` kinds,
    answered through `mkind_i`), else the methods are plain (their receiver is not tracked). `place_keys` maps a
    place's name to the expression of the constkey it is reached by instead of its name (a sys-only unique, say).
    """
    place_keys = place_keys or {}
    define_interface(builder, out, interface, *fields)
    define_object(builder, out, object_name, description, builder.record(*fields))
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            object_type(builder, interface),
            *[entry(k, inner_field(builder, k)) for k, _ in fields],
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
                "hv",
                unwrap_code_value_method(
                    builder,
                    cast_value(
                        builder, xx(builder), loc(builder), inner_field(builder, under), argument(builder, "cv")
                    ),
                ),
            ),
            *taken_whole(
                builder,
                builder.use("hv"),
                lambda errs: return_method(builder, builder.eresult_errors(code_value_type(builder), errs)),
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
                                    entry("cv", builder.use("hv")),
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
                    (is_equal if identity_eq is None else identity_eq)(
                        builder,
                        xx(builder),
                        inner_field(builder, identity),
                        aspect_call(builder, xx(builder), argument(builder, "other"), interface, identity),
                    ),
                )
            ),
        ),
    )
    handle_binding(builder, out, object_name + "_b", description + " binding")
    handle_binds(builder, out, object_name, under, object_name + "_b", description)
    for m in methods:
        method_type(
            builder,
            out,
            method_object(object_name, m),
            description + "." + m,
            fields=[entry("ht", eval_type(builder))],
            tracked=kinds is not None,
        )
        if kinds is not None:
            self_k, result_k = kinds[m]
            out.append(
                builder.implement_interface(
                    builder.use(method_object(object_name, m)),
                    builder.field(builder.use("values"), "mkind_i"),
                    entry(
                        "method_kinds",
                        builder.record(
                            entry(
                                "self",
                                builder.call(
                                    builder.lower(builder.field(builder.use("values"), "ms_" + self_k)),
                                    builder.record(),
                                ),
                            ),
                            entry(
                                "result",
                                builder.call(
                                    builder.lower(builder.field(builder.use("values"), "mr_" + result_k)),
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
            builder, builder.lower(builder.use("ptr_cast")), as_under, builder.lower(inner_field(builder, type_field))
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
                *([] if ptr_cast is None else [builder.let("ptr_cast", ptr_cast)]),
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
                        key_equals(builder, argument(builder, "key"), m),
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
                                            method_object(object_name, m),
                                            entry("ht", outer(builder)),
                                            entry(
                                                "recv",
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
                    for m in methods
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
    `mkind_i`)."""
    return builder.module_builder.if_of(
        [
            (
                builder.equal(argument(builder, "key"), aspect_id(builder, "function")),
                builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
            ),
            (
                builder.equal(
                    argument(builder, "key"), builder.lower(builder.field(builder.use("values"), "mkind_id"))
                ),
                builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
            ),
        ],
        builder.option_none(builder.module_builder.types_aspect()),
    )


class Fail:
    """How a host body leaves on an error: `fail(message)` (also `fail.msg`) with a message (a string or an
    expression), `fail.errs(errors)` with an errors list (`unwrap_or`). `aggregates`: its messages are compile
    errors, so independent parts (`const_arg`'s fields and elements) gather theirs and leave once with all of them;
    false when a message is no compile error (a misuse panic, a probe answering no)."""

    def __init__(self, message, errs, aggregates):
        self.msg = message
        self.errs = errs
        self.aggregates = aggregates

    def __call__(self, message):
        return self.msg(message)


def fail_return(builder):
    """The `fail` of a const function's host body: its error result."""
    return Fail(
        lambda message: return_method(builder, error_code_value(builder, loc(builder), message)),
        lambda errs: return_method(builder, builder.eresult_errors(builder.module_builder.types_code_value(), errs)),
        True,
    )


def fail_eresult(builder, result_type, loc_):
    """The `fail` of a method yielding `eresult(result_type)`: its error result (a message at `loc_`)."""
    return Fail(
        lambda message: return_method(
            builder,
            builder.eresult_error(result_type, loc_, builder.string(message) if isinstance(message, str) else message),
        ),
        lambda errs: return_method(builder, builder.eresult_errors(result_type, errs)),
        True,
    )


def fail_collect(builder, collector, leave):
    """The `fail` of one independent part: its errors are added to the expr_err list `c` (see `fail_gathered`) and
    the part leaves by `leave` (a statement)."""

    def push_all(errs):
        return builder.foreach(errs, "__ce", builder.push(builder.use(collector), builder.use("__ce")))

    return Fail(
        lambda message: builder.sequence(_error_out(builder, loc(builder), message, push_all), leave),
        lambda errs: builder.sequence(push_all(errs), leave),
        True,
    )


def error_push(builder, collector, message):
    """Statements adding the compile error `msg` (expr or plain string, at the call's location) to the expr_err list
    `c` (see `gather_let`)."""
    return [
        _error_out(
            builder,
            loc(builder),
            message,
            lambda errs: builder.foreach(errs, "__ce", builder.push(builder.use(collector), builder.use("__ce"))),
        )
    ]


def gather_let(builder, collector):
    """The statement binding `c` to an empty expr_err list, gathering the errors of independent parts
    (`fail_collect`)."""
    return builder.let(collector, builder.list_new(builder.module_builder.builtin("types", "expr_err")))


def fail_gathered(builder, collector, fail):
    """The statement leaving by `fail` with the errors gathered in `c`, if any."""
    return builder.if_only(
        builder.not_(builder.equal(builder.field(builder.use(collector), "len"), builder.int_of(0))),
        fail.errs(builder.use(collector)),
    )


def part_option(builder, collector, bind, type_, statements):
    """The statement binding `bind + "_o"` to an option of `bind`, the value of `type_` the statements `stmts(fail)`
    bind: none when they failed, their errors added to the expr_err list `c` (`fail` is their `fail_collect`). Read
    `bind_o.value` once `fail_gathered` passed."""
    label = bind + "_pv"
    fail = fail_collect(builder, collector, builder.module_builder.return_to(label, builder.option_none(type_)))
    return builder.let(
        bind + "_o",
        builder.module_builder.labeled(
            label,
            builder.sequence(
                *statements(fail),
                builder.module_builder.return_to(label, builder.option_some(type_, builder.use(bind))),
            ),
        ),
    )


def part_value(builder, bind):
    """`bind`'s value from its `part_opt` option (after `fail_gathered`)."""
    return builder.let(bind, builder.field(builder.use(bind + "_o"), "value"))


class Part:
    """One independent part of a `parts_each` loop: `fail` leaves the part, `block(*stmts)` is the part's body."""

    def __init__(self, fail, block):
        self.fail = fail
        self.block = block


def parts_each(builder, fail, bind, loop):
    """Statements running `loop(part)` (a loop statement whose body is `part.block(...)`, its parts failing by
    `part.fail`): when `fail` aggregates, every part runs and the errors of all of them leave by `fail` together
    afterwards (an expr_err list `bind + "_ec"`, each part a block labeled `bind + "_pl"`); else the first failing
    part leaves by `fail` at once."""
    if not fail.aggregates:
        return [loop(Part(fail, builder.sequence))]
    collector = bind + "_ec"
    label = bind + "_pl"
    return [
        gather_let(builder, collector),
        loop(
            Part(
                fail_collect(builder, collector, builder.module_builder.return_label(label)),
                lambda *xs: builder.module_builder.labeled(label, builder.sequence(*xs)),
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


def function_result_check(builder, xx_, loc_, r, fail):
    """A host statement in a target's function compile: `r`, the body's result, leaves the function; a type that
    answers values.atz's `leaves_i` (a borrow of one of the function's own owned bindings refuses) is asked, and
    its errors leave by `fail(errs)` (the compile's error result)."""
    leaves_i = builder.lower(builder.field(builder.use("values"), "leaves_i"))
    return builder.if_only(
        code_value_has_value(builder, r),
        builder.if_only(
            has_aspect_type(builder, xx_, code_value_value_type(builder, r), leaves_i),
            builder.match_eresult(
                interface_call(
                    builder,
                    leaves_i,
                    "leaves",
                    aspect_of_type(builder, xx_, code_value_value_type(builder, r), leaves_i),
                    builder.record(entry("xx", xx_), entry("loc", loc_)),
                ),
                "__x",
                builder.sequence(),
                fail(builder.use("__x")),
            ),
        ),
    )


def call_arguments(builder, parameters, varargs, receiver):
    """Host statements of a callable type's `call`: the parameter types `params` indexed in `pmap` (`pn` their count),
    the call's argument split into `elems`: the one argument itself when there is one parameter (and no varargs),
    else the elements of the argument tuple; with `receiver` (a method reference: its argument is the flat tuple of
    the receiver and the arguments, the receiver its first parameter) always the elements; `st.i` counts the
    elements converted so far.
    """
    return [
        builder.let("pmap", builder.map_new(string_type(builder), eval_type(builder))),
        builder.let("pn", builder.record(entry("v", builder.int_of(0)))),
        builder.foreach(
            parameters,
            "p",
            builder.sequence(
                builder.call_method(
                    builder.use("pmap"),
                    "put",
                    builder.tuple(to_string(builder, builder.field(builder.use("pn"), "v")), builder.use("p")),
                ),
                builder.increment(builder.field(builder.use("pn"), "v")),
            ),
        ),
        builder.let("elems", builder.list_new(builder.module_builder.types_code_value())),
        builder.let("argv", argument(builder, "argument")),
        builder.let(
            "single",
            (
                bool_false(builder)
                if receiver
                else and_bool(
                    builder,
                    builder.equal(builder.field(builder.use("pn"), "v"), number(builder, 1)),
                    builder.not_(varargs),
                )
            ),
        ),
        builder.if_only(builder.use("single"), push(builder, builder.use("elems"), builder.use("argv"))),
        builder.if_only(
            builder.not_(builder.use("single")),
            builder.sequence(
                builder.if_only(
                    builder.not_(code_value_has_value(builder, builder.use("argv"))),
                    return_method(builder, error_code_value(builder, loc(builder), "call argument has no value")),
                ),
                *tuple_elements_any(builder, "call arguments must be a tuple", builder.use("argv"), "targs"),
                builder.foreach(builder.use("targs"), "ec0", push(builder, builder.use("elems"), builder.use("ec0"))),
            ),
        ),
        builder.let("st", builder.record(entry("i", builder.int_of(0)))),
    ]


def function_call_implementation(
    builder,
    out,
    object_name,
    parameters,
    ret,
    callee,
    boundary,
    *,
    insts_new,
    append_code,
    code_of,
    xmod,
    val_t,
    val_of,
    operand,
    varargs,
    is_void,
    call_void,
    call_valued,
    exception_type=None,
    callee_bind=(),
    receiver=False
):
    """The `function` aspect of a callable target type `obj`: the call's argument (one element, or a tuple of them;
    with `receiver`, a method reference's: always the tuple of the receiver and the arguments) converted to `params`
    (`call_args`), the rest as they are when `varargs` (a bool expression; none: the target
    has no variadic calls, so no argument past the parameters is ever taken), then the call yielding a value of
    `ret`. `callee` are the statements that append the callee's code to `out` and bind `fnv`;
    `boundary`: the callee is foreign (`boundary_arg`). The target supplies its instruction list (`insts_new`,
    `append_code`, `code_of`), its module (`xmod`), its operand value type `val_t` and reader `val_of(cv)`, the
    conversion `operand(xx, loc, mod, ty, cv)` of an argument to a parameter type, `is_void(ty)`, the statements of
    a void call `call_void()` and `call_valued()`: the statements of a valued call and the value they bind;
    `exception_type` is the aspect's `exception_type` expression (the exception the callee throws; none by default).
    The call's errors are gathered in the expr_err list `__aec` (open before `callee` runs, so a callee that converts
    a value adds its errors there, by `fail_collect`, and binds `fnv` in `callee_bind`, statements run once every
    error was gathered). A converted argument that is a tracked borrow is held for the call (values.atz's `arg_i`):
    all of a call's argument borrows coexist, so two overlapping ones (a mutable one and any other of a related path)
    are refused; the holds end once the call has its arguments.
    """
    valued_stmts, valued_value = call_valued()
    arg_fail = fail_collect(builder, "__aec", builder.module_builder.return_label("__al"))
    varargs_b = bool_false(builder) if varargs is None else varargs
    # a variadic argument (past the parameters) is taken as an ssa value of the target; a target without variadic
    # calls has no `h_ssa`
    extra_arg = (
        []
        if varargs is None
        else [
            builder.let(
                "v",
                unwrap_or(
                    builder,
                    as_eresult(
                        builder,
                        ssa(builder, xx(builder), loc(builder), xmod(), builder.use("ec1")),
                        code_value_type(builder),
                    ),
                    arg_fail,
                ),
            ),
            append_code(builder.use("out"), code_value_code(builder, builder.use("v"))),
            push(builder, builder.use("args"), val_of(builder.use("v"))),
        ]
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            aspect_interface(builder, "function"),
            entry(
                "call",
                body(
                    builder,
                    builder.let("out", insts_new()),
                    # every argument is converted before any failure leaves: the errors of all of them (and of
                    # the callee), and of their count, are the call's
                    gather_let(builder, "__aec"),
                    *callee,
                    builder.let("args", builder.list_new(val_t)),
                    argument_holds_let(builder),
                    *call_arguments(builder, parameters, varargs_b, receiver),
                    # a tuple argument's own code first (the compiler hoists its parts' code into the literal: a
                    # tuple a host function builds and hands to the call still carries it; a call expression's
                    # argument arrives code-free, its code emitted by the call site), then each part's
                    builder.if_only(
                        builder.not_(builder.use("single")),
                        append_code(builder.use("out"), code_value_code(builder, builder.use("argv"))),
                    ),
                    builder.foreach(
                        builder.use("elems"),
                        "ec",
                        builder.sequence(
                            builder.module_builder.labeled(
                                "__al",
                                builder.sequence(
                                    builder.let(
                                        "ec1",
                                        (
                                            boundary_argument(builder, builder.use("ec"), arg_fail)
                                            if boundary
                                            else builder.use("ec")
                                        ),
                                    ),
                                    builder.if_only(
                                        builder.module_builder.operator_lt(
                                            builder.field(builder.use("st"), "i"), builder.field(builder.use("pn"), "v")
                                        ),
                                        builder.sequence(
                                            builder.let(
                                                "v",
                                                unwrap_or(
                                                    builder,
                                                    as_eresult(
                                                        builder,
                                                        operand(
                                                            xx(builder),
                                                            loc(builder),
                                                            xmod(),
                                                            builder.call_method(
                                                                builder.use("pmap"),
                                                                "get",
                                                                to_string(
                                                                    builder, builder.field(builder.use("st"), "i")
                                                                ),
                                                            ),
                                                            builder.use("ec1"),
                                                        ),
                                                        code_value_type(builder),
                                                    ),
                                                    arg_fail,
                                                ),
                                            ),
                                            append_code(builder.use("out"), code_value_code(builder, builder.use("v"))),
                                            push(builder, builder.use("args"), val_of(builder.use("v"))),
                                            *argument_hold_statements(builder, "v", arg_fail.errs),
                                        ),
                                    ),
                                    builder.if_only(
                                        builder.module_builder.operator_ge(
                                            builder.field(builder.use("st"), "i"), builder.field(builder.use("pn"), "v")
                                        ),
                                        builder.sequence(
                                            builder.if_only(
                                                builder.not_(varargs_b),
                                                builder.sequence(
                                                    # the first argument past the parameters reports the count once
                                                    builder.if_only(
                                                        builder.equal(
                                                            builder.field(builder.use("st"), "i"),
                                                            builder.field(builder.use("pn"), "v"),
                                                        ),
                                                        arg_fail("too many call arguments"),
                                                    ),
                                                    builder.module_builder.return_label("__al"),
                                                ),
                                            ),
                                            *extra_arg,
                                        ),
                                    ),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("st"), "i")),
                        ),
                    ),
                    builder.if_only(
                        builder.module_builder.operator_lt(
                            builder.field(builder.use("st"), "i"), builder.field(builder.use("pn"), "v")
                        ),
                        builder.sequence(*error_push(builder, "__aec", "too few call arguments")),
                    ),
                    argument_holds_release(builder),
                    fail_gathered(builder, "__aec", fail_return(builder)),
                    *callee_bind,
                    # the arguments' loans end (theirs and their parts'): the call borrows them for its duration only
                    builder.foreach(
                        builder.use("elems"),
                        "__le",
                        builder.sequence(
                            builder.let(
                                "__lend",
                                builder.call(
                                    builder.lower(builder.field(builder.use("values"), "loans_end")),
                                    builder.record(
                                        entry("xx", xx(builder)),
                                        entry("loc", loc(builder)),
                                        entry("type", code_value_value_type(builder, builder.use("__le"))),
                                    ),
                                ),
                            )
                        ),
                    ),
                    builder.if_only(
                        is_void(ret),
                        builder.sequence(
                            *call_void(),
                            return_method(
                                builder,
                                ok_code_value(builder, code_value_no_value(builder, code_of(builder.use("out")))),
                            ),
                        ),
                    ),
                    *valued_stmts,
                    builder.return_(
                        ok_code_value(builder, code_value_of(builder, code_of(builder.use("out")), valued_value))
                    ),
                ),
            ),
            entry("exception_type", builder.option_type_lowered_none() if exception_type is None else exception_type),
        )
    )


def boundary_argument(builder, error_collector, fail=None):
    """A host import's argument: a borrow of an owned binding as its plain value (values.atz's `plain_i`; the one
    place a borrow becomes plain: the foreign call boundary, where tracking ends), any other reference as the value
    of its place (`read_ref`: a variadic argument has no parameter type to convert it), any other value as it is; a
    failing conversion leaves by `fail` (the error result by default).
    """
    plain_i = builder.lower(builder.field(builder.use("values"), "plain_i"))
    return builder.if_else(
        has_aspect_type(builder, xx(builder), code_value_value_type(builder, error_collector), plain_i),
        unwrap_or(
            builder,
            interface_call(
                builder,
                plain_i,
                "plain",
                aspect_of_type(builder, xx(builder), code_value_value_type(builder, error_collector), plain_i),
                builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", error_collector)),
            ),
            fail or fail_return(builder),
        ),
        unwrap_or(builder, read_reference(builder, error_collector), fail or fail_return(builder)),
    )


def ssa(builder, xx_, loc_, module, code_value):
    """The target's `h_ssa` on the code value `cv`: its value as a fresh ssa value of the module `mod`."""
    return host_call_record(
        builder, "h_ssa", entry("xx", xx_), entry("loc", loc_), entry("mod", module), entry("cv", code_value)
    )


def arms_state(builder, *extra):
    """The arm state of an `if`/`match`/`try` hook (`st`): whether every arm so far ended (`ended`), whether one
    yielded a value (`has`, its type `ty`), whether one fell through without a value (`novalue`); `extra` fields are
    the target's."""
    return builder.let(
        "st",
        builder.record(
            entry("ended", bool_true(builder)),
            entry("has", bool_false(builder)),
            entry("novalue", bool_false(builder)),
            entry("ty", builder.option_type_lowered_none()),
            *extra,
        ),
    )


def arms_first_valued(builder, type_expr, *extra):
    """Statement: the first valued arm types the result (the compiler converted every valued arm to the landing's
    join before the hook ran, so all are of one type); the `extra` statements run then too (the arms' shared
    storage)."""
    return builder.if_only(
        builder.not_(builder.field(builder.use("st"), "has")),
        builder.sequence(
            *extra,
            builder.module_builder.set(
                builder.field(builder.use("st"), "ty"), builder.option_type_lowered_some(type_expr)
            ),
            builder.module_builder.set(builder.field(builder.use("st"), "has"), bool_true(builder)),
        ),
    )


def arms_branch(builder, cv_var, valued, valued_stmts, unvalued_stmts, fallthrough_stmts):
    """Statement: one arm's accounting over its result `cv_var`: `valued_stmts` when `valued` (the target emits the
    value into the result), else `unvalued_stmts` (an arm falling through without a value marks `novalue`); an arm
    that does not end marks the arms as not all ended, after `fallthrough_stmts`."""
    code_value = builder.use(cv_var)
    return builder.sequence(
        builder.if_only(valued, builder.sequence(*valued_stmts)),
        builder.if_only(
            builder.not_(valued),
            builder.sequence(
                *unvalued_stmts,
                builder.if_only(
                    builder.not_(code_value_ended(builder, code_value)),
                    builder.module_builder.set(builder.field(builder.use("st"), "novalue"), bool_true(builder)),
                ),
            ),
        ),
        builder.if_only(
            builder.not_(code_value_ended(builder, code_value)),
            builder.sequence(
                *fallthrough_stmts,
                builder.module_builder.set(builder.field(builder.use("st"), "ended"), bool_false(builder)),
            ),
        ),
    )


def arms_no_else(builder):
    """Statement: without an else arm the arms fall through, so a valued arm leaves some arms without a value."""
    return builder.sequence(
        builder.module_builder.set(builder.field(builder.use("st"), "ended"), bool_false(builder)),
        builder.if_only(
            builder.field(builder.use("st"), "has"),
            builder.module_builder.set(builder.field(builder.use("st"), "novalue"), bool_true(builder)),
        ),
    )


def arms_finish(builder, code, what):
    """Statements ending an arms hook: every arm ended (the hook's code ends control), no arm valued (no value),
    some but not all valued (the error, `what` naming the construct); otherwise the target yields the result.
    """
    return [
        builder.if_only(
            builder.field(builder.use("st"), "ended"),
            return_method(
                builder, ok_code_value(builder, builder.call(builder.eval_builtin("code_value_control_ended"), code))
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use("st"), "has")),
            return_method(builder, ok_code_value(builder, code_value_no_value(builder, code))),
        ),
        builder.if_only(
            builder.field(builder.use("st"), "novalue"),
            return_method(
                builder,
                error_code_value(builder, loc(builder), what + ": some branches yield a value and some do not"),
            ),
        ),
    ]


def tuple_elements_any(builder, label, code_value, bind, fail=None):
    """Host statements binding `bind` to the list of the element code-values of the tuple `cv` (its record's parts
    keyed 0..n-1), else leaving the const function with the error `label` (`fail(message)`; the error result by
    default).
    """
    fail = fail or fail_return(builder)
    return [
        builder.let(bind + "_tp", tuple_parts(builder, xx(builder), loc(builder), code_value)),
        builder.if_only(builder.not_(builder.field(builder.use(bind + "_tp"), "is_some")), fail(label)),
        builder.let(bind, builder.list_new(builder.module_builder.types_code_value())),
        *parts_each(
            builder,
            fail,
            bind,
            lambda part: builder.foreach(
                builder.field(builder.use(bind + "_tp"), "value"),
                bind + "_er",
                part.block(builder.push(builder.use(bind), unwrap_or(builder, builder.use(bind + "_er"), part.fail))),
            ),
        ),
    ]


def tuple_parts(builder, xx_, loc_, code_value):
    """Host expression: an option of the list of the parts of the code value `cv` keyed 0..n-1 (eresults of code
    values, in key order); none when `cv` has no record aspect or lacks one of those keys."""
    out_t = builder.list_type(eresult_code_value_type(builder))
    return builder.module_builder.labeled(
        "__tp",
        builder.sequence(
            builder.let(
                "__tprk",
                aspect_lookup(
                    builder, xx_, code_value_value_type(builder, code_value), aspect_interface(builder, "record")
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("__tprk"), "is_some")),
                builder.module_builder.return_to("__tp", builder.option_none(out_t)),
            ),
            builder.let(
                "__tpfs",
                interface_call(
                    builder,
                    aspect_interface(builder, "record"),
                    "take_fields",
                    builder.field(builder.use("__tprk"), "value"),
                    builder.record(
                        entry("xx", xx_), entry("loc", loc_), entry("value", code_value_value(builder, code_value))
                    ),
                ),
            ),
            builder.let("__tpl", builder.list_new(eresult_code_value_type(builder))),
            count_let(builder, "__tpi"),
            builder.foreach(
                builder.use("__tpfs"),
                "_",
                builder.sequence(
                    builder.let("__tpk", index_key(builder, builder.field(builder.use("__tpi"), "v"))),
                    builder.if_only(
                        builder.not_(builder.call_method(builder.use("__tpfs"), "has", builder.use("__tpk"))),
                        builder.module_builder.return_to("__tp", builder.option_none(out_t)),
                    ),
                    builder.push(
                        builder.use("__tpl"), builder.call_method(builder.use("__tpfs"), "get", builder.use("__tpk"))
                    ),
                    builder.increment(builder.field(builder.use("__tpi"), "v")),
                ),
            ),
            builder.module_builder.return_to("__tp", builder.option_some(out_t, builder.use("__tpl"))),
        ),
    )


def tuple_types(builder, xx_, type_):
    """Host expression: an option of the list of the part types of the type `ty_` keyed 0..n-1 (in key order); none
    when `ty_` has no record aspect or lacks one of those keys."""
    out_t = builder.list_type(eval_type(builder))
    return builder.module_builder.labeled(
        "__tt",
        builder.sequence(
            builder.let("__ttrk", aspect_lookup(builder, xx_, type_, aspect_interface(builder, "record"))),
            builder.if_only(
                builder.not_(builder.field(builder.use("__ttrk"), "is_some")),
                builder.module_builder.return_to("__tt", builder.option_none(out_t)),
            ),
            builder.let(
                "__ttft",
                interface_call_no_argument(
                    builder,
                    aspect_interface(builder, "record"),
                    "field_types",
                    builder.field(builder.use("__ttrk"), "value"),
                ),
            ),
            builder.let("__ttl", builder.list_new(eval_type(builder))),
            count_let(builder, "__tti"),
            builder.foreach(
                builder.use("__ttft"),
                "_",
                builder.sequence(
                    builder.let("__ttk", index_key(builder, builder.field(builder.use("__tti"), "v"))),
                    builder.if_only(
                        builder.not_(builder.call_method(builder.use("__ttft"), "has", builder.use("__ttk"))),
                        builder.module_builder.return_to("__tt", builder.option_none(out_t)),
                    ),
                    builder.push(
                        builder.use("__ttl"), builder.call_method(builder.use("__ttft"), "get", builder.use("__ttk"))
                    ),
                    builder.increment(builder.field(builder.use("__tti"), "v")),
                ),
            ),
            builder.module_builder.return_to("__tt", builder.option_some(out_t, builder.use("__ttl"))),
        ),
    )


def tuple_elements(builder, label, code_value, bind, count):
    """`tuple_elements_any` for a tuple of exactly `count` elements."""
    return tuple_elements_any(builder, label, code_value, bind) + [
        count_let(builder, bind + "_n"),
        count_loop(builder, bind + "_n", builder.use(bind)),
        builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use(bind + "_n"), "v"), builder.int_of(count))),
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
    """The calls of the handle type `obj`'s methods (`handle_type`), one `function` implementation per bound method
    type: `method_body(name)` is the staged operation over the handle's fields (host locals of the field names) and
    `self_v`, the handle value, or for the names in `host` a host expression yielding the staged code value itself;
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
                        builder.let("recv", receiver_of(builder)),
                        *[
                            builder.let(f, aspect_call(builder, xx(builder), inner_field(builder, "ht"), interface, f))
                            for f, _ in fields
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

SIPHASH_C = [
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
    """Statements binding `bind` to a map of the elements of `list_` (of `elem_t`) by their index as a string."""
    return [
        builder.let(bind, builder.map_new(string_type(builder), element_type)),
        count_let(builder, bind + "_i"),
        builder.foreach(
            list_,
            bind + "_x",
            builder.sequence(
                builder.call_method(
                    builder.use(bind),
                    "put",
                    builder.tuple(
                        to_string(builder, builder.field(builder.use(bind + "_i"), "v")), builder.use(bind + "_x")
                    ),
                ),
                builder.increment(builder.field(builder.use(bind + "_i"), "v")),
            ),
        ),
    ]


def zip_lists(builder, list_a, list_b, value_a, value_b, element_type, *body_expression):
    """Iterates `la` and `lb` (of `elem_t` elements) in step: `va` and `vb` are the elements at the same index (lists
    have no index access, so the second list is keyed by position first)."""
    return builder.sequence(
        builder.let("zm", builder.map_new(string_type(builder), element_type)),
        builder.let("zi", builder.record(builder.entry("v", builder.int_of(0)))),
        builder.foreach(
            list_b,
            "zb",
            builder.sequence(
                builder.call_method(
                    builder.use("zm"),
                    "put",
                    builder.tuple(to_string(builder, builder.field(builder.use("zi"), "v")), builder.use("zb")),
                ),
                builder.increment(builder.field(builder.use("zi"), "v")),
            ),
        ),
        builder.let("zj", builder.record(builder.entry("v", builder.int_of(0)))),
        builder.foreach(
            list_a,
            value_a,
            builder.sequence(
                builder.let(
                    value_b,
                    builder.call_method(
                        builder.use("zm"), "get", to_string(builder, builder.field(builder.use("zj"), "v"))
                    ),
                ),
                *body_expression,
                builder.increment(builder.field(builder.use("zj"), "v")),
            ),
        ),
    )


def mapped(builder, label, element_type, items, var, f):
    """Host expression: a new list of `elem_t`, `items` each through `f` (over the bound `var`)."""
    acc_ = "__" + label
    return builder.module_builder.labeled(
        label,
        builder.sequence(
            builder.let(acc_, builder.list_new(element_type)),
            builder.foreach(items, var, push(builder, builder.use(acc_), f(builder.use(var)))),
            builder.module_builder.return_to(label, builder.use(acc_)),
        ),
    )


def reversed_codes(builder, codes):
    """Statements binding `rcodes` to the codes `codes` (a list) last first."""
    return [
        *indexed(builder, codes, code_type(builder), "rcm"),
        builder.let("rcodes", builder.list_new(code_type(builder))),
        builder.let("ri", builder.record(builder.entry("v", builder.field(builder.use("rcm_i"), "v")))),
        builder.foreach(
            codes,
            "_",
            builder.sequence(
                builder.module_builder.set(
                    builder.field(builder.use("ri"), "v"),
                    builder.module_builder.operator_sub(builder.field(builder.use("ri"), "v"), builder.int_of(1)),
                ),
                push(
                    builder,
                    builder.use("rcodes"),
                    builder.call_method(
                        builder.use("rcm"), "get", to_string(builder, builder.field(builder.use("ri"), "v"))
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
    return host_call_record(builder, "h_append", builder.entry("out", out), builder.entry("code", code))


def retag_code_value(builder, code_value, type_, module):
    return ok_code_value(
        builder,
        host_call_record(
            builder,
            "h_retag",
            builder.entry("loc", loc(builder)),
            builder.entry("mod", module),
            builder.entry("cv", code_value),
            builder.entry("ty", type_),
        ),
    )


def host_operator_code_value(builder, host_fn, module, *fields):
    """The host function `host_fn` over the module `mod` and `fields` (with `xx` and `loc`), as an operation's body:
    its code value, its captured errors raised."""
    return as_eresult(
        builder,
        host_call_record(
            builder,
            host_fn,
            builder.entry("xx", xx(builder)),
            builder.entry("loc", loc(builder)),
            builder.entry("mod", module),
            *fields,
        ),
        code_value_type(builder),
    )


def function_definition_fields(builder, module, name, parameters, type_, body_expression):
    """The fields of a target's function definition const function (`func_fn` and its kin): the module `mod`, the
    name, the parameter names `params`, the function type `ty_` and the body `body_`, staged."""
    return [
        builder.entry("mod", module),
        builder.entry("name", builder.string(name)),
        builder.entry("params", builder.tuple(*[builder.string(pn) for pn in parameters])),
        builder.entry("ty", type_),
        builder.entry("body", builder.stage(body_expression)),
    ]


def host_operator_body(builder, host_fn, operator_name, module, *extra):
    """A binary operator's body on a register target: the host function `host_fn` over the module `mod`, the
    operator's type (`ty`, the self type), the operation `op_` and the two operands, plus the `extra` fields.
    """
    return host_call_record(
        builder,
        host_fn,
        builder.entry("xx", xx(builder)),
        builder.entry("loc", loc(builder)),
        builder.entry("mod", module),
        builder.entry("ty", outer(builder)),
        builder.entry("op", operator_name),
        builder.entry("a", argument(builder, "base")),
        builder.entry("b", argument(builder, "reference")),
        *extra,
    )


def binary_operator_body(builder, operator_name, module):
    return host_operator_body(builder, "h_binop", operator_name, module, builder.entry("res", outer(builder)))


def compare_body(builder, operator_name, module):
    return host_operator_body(builder, "h_cmp", operator_name, module)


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
    """The target's integer type object `obj` for the integer type `name` of `INT_SPECS`."""
    spec = int_spec(name)
    return construct(builder, object_name, *int_fields(builder, spec, number(builder, spec.bits)))


def int_is_bool(builder):
    """Whether the integer type in a type body (`inner`) is the 1-bit one: the target's bool (what comparisons
    yield and `if` reads), a kind of its own, not an integer for conversions."""
    return builder.equal(inner_field(builder, "bits"), number(builder, 1))


def int_can_cast_from(builder, int_iface, type_iface):
    """The `can_cast_from` of a register target's integer type (`int_iface`: its integer aspect, `type_iface`: its
    target type aspect): itself; a constant of its kind (a bool constant to the bool, a number constant to the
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
                    has_aspect(builder, xx(builder), from_type, int_iface),
                    and_bool(
                        builder,
                        builder.not_(
                            builder.equal(
                                aspect_call(builder, xx(builder), from_type, int_iface, "bits"), number(builder, 1)
                            )
                        ),
                        and_bool(
                            builder,
                            is_equal(
                                builder,
                                xx(builder),
                                from_type,
                                aspect_call(builder, xx(builder), from_type, type_iface, "ssa"),
                            ),
                            and_bool(
                                builder,
                                builder.module_builder.operator_ge(
                                    aspect_call(builder, xx(builder), from_type, int_iface, "min"),
                                    inner_field(builder, "min"),
                                ),
                                builder.module_builder.operator_le(
                                    aspect_call(builder, xx(builder), from_type, int_iface, "max"),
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
    """The `cast_from` statements of a register target's integer type for a constant source of type `st` (the
    kinds `int_can_cast_from` accepts): a bool constant to the bool, a number constant (integral, in range) to the
    others, each the type's literal `literal(e, type, text)`."""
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
                    "d",
                    builder.call(
                        builder.eval_builtin("const_numeric_to_double"),
                        builder.record(
                            builder.entry("xx", xx(builder)),
                            builder.entry("value", code_value_value(builder, code_value)),
                        ),
                    ),
                ),
                builder.let("l", builder.call_method(builder.use("d"), "trunc", builder.module_builder.types_long())),
                builder.if_only(
                    builder.not_(
                        builder.equal(
                            builder.call_method(builder.use("l"), "to_float", builder.types_double()), builder.use("d")
                        )
                    ),
                    return_method(builder, error_code_value(builder, loc(builder), "integer literal is not integral")),
                ),
                builder.if_only(
                    or_bool(
                        builder,
                        builder.module_builder.operator_lt(builder.use("d"), inner_field(builder, "min")),
                        builder.module_builder.operator_gt(builder.use("d"), inner_field(builder, "max")),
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
                            literal(builder, outer(builder), to_string(builder, builder.use("l"))),
                        ),
                    ),
                ),
            ),
        ),
    ]


def current_module_of(builder, target_obj, return_inner=None):
    """The current module of the target `target_obj` from `arg.xx`, in a host body whose result is an eresult (of
    `ret_inner`, a code value by default): another target is that error."""
    if return_inner is None:
        return_inner = builder.module_builder.types_code_value()
    return builder.call_method(
        unwrap_method(
            builder,
            builder.call(
                builder.module_builder.reinterpret(),
                builder.tuple(
                    loc(builder), builder.field(xx(builder), "target"), lowered_object_type(builder, target_obj)
                ),
            ),
            return_inner,
        ),
        "mod",
        builder.tuple(),
    )


def composite_type(builder, tuple_obj, name_obj, elements, keys, held, named=None, impl=None):
    """A register target's composite type object `tuple_obj`; `named` (an option of `name_obj`, the declared record
    name type) and `impl` (whether the fields are given) default to an anonymous, complete one.
    """
    return construct(
        builder,
        tuple_obj,
        entry("elems", elements),
        entry("keys", keys),
        entry("held", held),
        entry("named", named if named is not None else builder.option_none(lowered_object_type(builder, name_obj))),
        entry("impl", impl if impl is not None else builder.boolean(True)),
    )


def function_const_type(builder, library, parameters, ret):
    """`lib.fn({params, ret})` at the module level: the function type over the type bindings named `params` and
    `ret`, for the target binding `lib`."""
    return builder.call(
        builder.field(builder.use(library), "fn"),
        builder.record(
            entry("params", builder.tuple(*[builder.use(n) for n in parameters])), entry("ret", builder.use(ret))
        ),
    )


def header_cell(builder, h, index, slot_type, depth, cast_depth=None):
    """Cell `index` of the header at the pointer `h` (a `pv`), read through the pointer type bound as `slot_type`
    (`pi32` for an i32 cell, `ppv` for a pointer slot); the pointer types are host locals `depth` stages up, as is
    `ptr_cast` (or `cast_depth` up when it is bound elsewhere)."""
    cast_depth = depth if cast_depth is None else cast_depth
    return pointer_at(
        builder,
        convert(
            builder,
            lower_times(builder, builder.use("ptr_cast"), cast_depth),
            builder.module_builder.as_(h, lower_times(builder, builder.use("pv"), depth)),
            lower_times(builder, builder.use(slot_type), depth),
        ),
        builder.number(index),
    )


def library_function_implementation(builder, out, library, name, body_expression):
    """The function dependency bound as `name` given its body (`lib.func_impl`, `lib` the target binding as an
    expression): the result of `body_` is returned; rebound as `name`."""
    out.append(
        builder.let(
            name,
            builder.call(
                builder.field(library, "func_impl"),
                builder.record(
                    entry("dep", builder.use(name)),
                    entry("body", builder.stage(builder.sequence(builder.return_(body_expression)))),
                ),
            ),
        )
    )


def library_function_type(builder, library, parameters, ret):
    """The function type `<lib>.fn({params, ret})` at module level over type bindings: `params` their names, `ret`
    the result's."""
    return builder.call(
        builder.field(builder.use(library), "fn"),
        builder.record(
            entry("params", builder.tuple(*[builder.use(pn) for pn in parameters])), entry("ret", builder.use(ret))
        ),
    )


def library_dependency(builder, out, library, factory, name, parameters, type_, body_expression):
    """A dependency `name` (bound in `out`) made by the target binding `lib`'s `factory` (`func_dep`, `coro_dep`;
    `lib` a module-level value): its parameters' names, its type `ty_` (an expression) and its body (an expression,
    staged here)."""
    out.append(
        builder.let(
            name,
            builder.call(
                builder.field(builder.use(library), factory),
                builder.record(
                    entry("name", builder.string(name)),
                    entry("params", builder.tuple(*[builder.string(pn) for pn in parameters])),
                    entry("ty", type_),
                    entry("body", builder.stage(body_expression)),
                ),
            ),
        )
    )


def library_function_dependency(builder, out, library, name, parameters, type_, body_expression):
    """A function dependency (`lib_dep` over `func_dep`)."""
    library_dependency(builder, out, library, "func_dep", name, parameters, type_, body_expression)


def library_coroutine_dependency(builder, out, library, name, parameters, type_, body_expression):
    """A coroutine dependency (`lib_dep` over `coro_dep`)."""
    library_dependency(builder, out, library, "coro_dep", name, parameters, type_, body_expression)


def const_function_library_module(builder, top, label, name, body_fn, setup_lib):
    """The tail of a module whose one constant function `name` (`label` its qualified name) makes a library over its
    argument, the protocol setup of the module `setup_lib` (re-exported as `setup`): the definition set, the
    function declared and implemented over `body_fn(e)` (the body's host statements, binding the members it
    yields: llvm types, dependencies and coroutines, whose misuse is thrown to module-level code, so the function
    declares the module-level exception type; the record of the members, lowered, is its result), the module's
    record `{setup, <name>}`."""
    top.append(builder.let("d", builder.define()))
    top.append(builder.option_type_let())
    top.append(builder.let(name + "_b", builder.call_method(builder.use("d"), "const_func", builder.string(label))))
    out, members = body_fn(builder)
    top.append(
        builder.call_method(
            builder.use(name + "_b"),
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
                                                    builder.record(*[entry(m, builder.use(m)) for m in members])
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
    top.append(builder.finish(builder.use("d")))
    top.append(
        builder.return_(
            builder.record(
                entry("setup", builder.field(builder.use(setup_lib), "setup")),
                entry(name, builder.field(builder.use(name + "_b"), "func")),
            )
        )
    )


def composite_parts(builder, code_value, kind):
    """The parts of the code value `cv`, known to be a `kind` ("record": the map of field key, a constkey, to code
    value; a tuple's are keyed 0..n-1)."""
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


def loaded_as(builder, base_ty, code_value, make):
    """Host expression: the code value `cv` cast to the type `base_ty` (a global's reference cast to its base loads
    it; a plain value is itself), then `make(value)`."""
    return builder.module_builder.labeled(
        "c",
        builder.sequence(
            builder.let("__pty", base_ty),
            builder.let(
                "__pv",
                unwrap_code_value_method(
                    builder, cast_value(builder, xx(builder), loc(builder), builder.use("__pty"), code_value)
                ),
            ),
            builder.module_builder.return_to("c", make(builder.use("__pv"))),
        ),
    )


def host_set_whole(builder, module):
    """The set aspect's result storing the value whole into the target (the target's `h_set`, `mod` its module)."""
    return as_eresult(
        builder,
        host_call_record(
            builder,
            "h_set",
            builder.entry("xx", xx(builder)),
            builder.entry("loc", loc(builder)),
            builder.entry("mod", module),
            builder.entry("ty", outer(builder)),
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
                body(
                    builder,
                    builder.return_(host_set_whole(builder, module)),
                ),
            ),
        )
    )


def reference_value_implementation(builder, out, object_name, slot, label, is_place, kept, slot_where):
    """The compiler's reference aspect (`eval.aspect_reference`) for the type `obj` of a target with the value model
    (docs/borrows-per-target-2026-11-20.md: reference semantics for objects, value semantics for what sits in a slot):
    a reference to an `obj` place is the place's value (`ref_type` is `obj` itself; the aspect's `is_place` is the
    predicate `is_place(cv)`; `make` the code value `cv` as it is: a value that is not a place, `is_place(cv)` false
    (a literal, a computed temporary), is the error; `read` the value). `write` reaches the place while the reference is still the place (the type's own set aspect); through a
    kept reference it is refused. `materialize` keeps the reference as `kept()` (an eresult(cve): the value, no longer
    the place): a shared reference, and a mutable one to an object reference (`slot` False); a mutable one to a slot
    value (`slot` True) is refused: kept, it would be an independent copy. `label` names the target in errors,
    `slot_where` where its slot values live."""
    code_t = builder.module_builder.types_code()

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
                        builder, argument(builder, "kind"), builder.module_builder.types_reference_kind_mut(), "__mk"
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
                                code_t,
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
                        "__ws",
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
                            code_t,
                        ),
                    ),
                    builder.return_(builder.eresult_ok(code_t, code_value_code(builder, builder.use("__ws")))),
                ),
            ),
            entry("materialize", materialize),
        )
    )


def bind_implementation(builder, out, object_name, module, binding):
    """The bind aspect storing the value into a fresh slot (`h_store_new`): `mod(ret)` is the target's module
    expression for a method whose result holds `ret`, `binding(r)` the target's binding object over the stored
    code value `r` (a variable reference)."""
    br_t = builder.module_builder.types_bind_result()
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_bind(),
            builder.entry(
                "bind",
                body(
                    builder,
                    builder.let(
                        "r",
                        unwrap_method(
                            builder,
                            as_eresult(
                                builder,
                                host_call_record(
                                    builder,
                                    "h_store_new",
                                    builder.entry("xx", xx(builder)),
                                    builder.entry("loc", loc(builder)),
                                    builder.entry("mod", module(br_t)),
                                    builder.entry("cv", argument(builder, "cv")),
                                ),
                                code_value_type(builder),
                            ),
                            br_t,
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            br_t,
                            builder.call(
                                builder.module_builder.eval_bind_result(),
                                builder.record(
                                    builder.entry("code", code_value_code(builder, builder.use("r"))),
                                    builder.entry("binding", binding(builder.use("r"))),
                                ),
                            ),
                        )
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
    """Statements appending to `out` the drops of the values `cvs` (code values whose code has run), last first,
    for those whose type has the drop aspect; every drop is made, and the errors of all failing ones leave the
    enclosing failing host function or `as_er` together."""
    return [
        *indexed(builder, code_values, code_value_type(builder), "dqm"),
        gather_let(builder, "dq_ec"),
        builder.let("di", builder.record(builder.entry("v", builder.field(builder.use("dqm_i"), "v")))),
        builder.foreach(
            code_values,
            "_",
            builder.sequence(
                builder.module_builder.set(
                    builder.field(builder.use("di"), "v"),
                    builder.module_builder.operator_sub(builder.field(builder.use("di"), "v"), builder.int_of(1)),
                ),
                builder.let(
                    "dq",
                    builder.call_method(
                        builder.use("dqm"), "get", to_string(builder, builder.field(builder.use("di"), "v"))
                    ),
                ),
                builder.if_only(
                    builder.field(
                        aspect_lookup(
                            builder,
                            xx_,
                            code_value_value_type(builder, builder.use("dq")),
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
                                        code_value_value(builder, builder.use("dq")),
                                    ),
                                ),
                            ),
                        ),
                        "__dr",
                        append_code(builder, builder.use("out"), builder.use("__dr")),
                        builder.foreach(
                            builder.use("__dr"), "__ce", builder.push(builder.use("dq_ec"), builder.use("__ce"))
                        ),
                    ),
                ),
            ),
        ),
        builder.if_only(
            builder.not_(builder.equal(builder.field(builder.use("dq_ec"), "len"), builder.int_of(0))),
            fail_errors(builder, builder.use("dq_ec")),
        ),
    ]


def any_element_drops(builder):
    """Inside a composite type's method: whether a component type of the tuple has the drop aspect (in the type's
    own aspect dispatch)."""
    return builder.module_builder.labeled(
        "d",
        builder.sequence(
            builder.foreach(
                inner_field(builder, "elems"),
                "et",
                builder.if_only(
                    builder.field(
                        aspect_lookup(
                            builder,
                            builder.field(builder.use("arg"), "xx"),
                            builder.use("et"),
                            drop_aspect(builder),
                        ),
                        "is_some",
                    ),
                    builder.module_builder.return_to(
                        "d", builder.module_builder.as_(builder.boolean(True), bool_type(builder))
                    ),
                ),
            ),
            builder.module_builder.return_to(
                "d", builder.module_builder.as_(builder.boolean(False), bool_type(builder))
            ),
        ),
    )


def composite_exits(builder):
    """`eval.target`'s `record`: a literal with a target value among its parts is the target's composite (the other
    parts held in its type); one with none stays the host record."""

    def compose(parts):
        return [
            builder.let(
                "r",
                host_call_record(
                    builder,
                    "h_compose",
                    builder.entry("xx", xx(builder)),
                    builder.entry("loc", loc(builder)),
                    builder.entry("mod", inner_field(builder, "mod")),
                    builder.entry("code", argument(builder, "code")),
                    builder.entry("parts", parts),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("r"), "is_some"),
                return_method(builder, builder.field(builder.use("r"), "value")),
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
        lambda br: [
            builder.let("c0", builder.field(builder.use(br), "condition")),
            builder.let("b", builder.field(builder.use(br), "body")),
        ],
        builder.field(argument(builder, "else"), "is_some"),
        lambda: [builder.let("b", builder.field(argument(builder, "else"), "value"))],
    )


def match_hook(builder, arms_body):
    """`match` over the target's `arms_body`: the base value's code runs once, then each case's test (an i1 code
    value from the type's `eval.aspect_union`) guards its body, which already binds the payload. The else arm is the
    fallback or, without one, the last case (the match is exhaustive, so it needs no test).
    """
    base = builder.use("base")
    fb_some = builder.field(argument(builder, "fallback"), "is_some")
    pre = [
        builder.let("base", argument(builder, "base")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, base)),
            return_method(builder, error_code_value(builder, loc(builder), "match: the value has no value")),
        ),
        append_code(builder, builder.use("out"), code_value_code(builder, base)),
        # The else arm's body: the fallback's, or the last case's.
        builder.let("elseb", builder.map_new(string_type(builder), builder.module_builder.types_code_value())),
        count_let(builder, "nn"),
        count_loop(builder, "nn", argument(builder, "cases")),
        builder.let("ai", builder.record(builder.entry("v", builder.int_of(0)))),
        builder.foreach(
            argument(builder, "cases"),
            "cs",
            builder.sequence(
                builder.increment(builder.field(builder.use("ai"), "v")),
                builder.if_only(
                    and_bool(
                        builder,
                        builder.not_(fb_some),
                        builder.equal(builder.field(builder.use("ai"), "v"), builder.field(builder.use("nn"), "v")),
                    ),
                    builder.call_method(
                        builder.use("elseb"),
                        "put",
                        builder.tuple(builder.string("else"), builder.field(builder.use("cs"), "body")),
                    ),
                ),
            ),
        ),
        builder.if_only(
            fb_some,
            builder.call_method(
                builder.use("elseb"),
                "put",
                builder.tuple(builder.string("else"), builder.field(argument(builder, "fallback"), "value")),
            ),
        ),
    ]
    return arms_body(
        builder,
        pre,
        argument(builder, "cases"),
        builder.not_(fb_some),
        lambda br: [
            builder.let("c0", builder.field(builder.use(br), "test")),
            builder.let("b", builder.field(builder.use(br), "body")),
        ],
        builder.not_(bool_false(builder)),
        lambda: [builder.let("b", builder.call_method(builder.use("elseb"), "get", builder.string("else")))],
    )


def value_aspects(builder, out, object_name, size_expr, hash_stage, zero_text, constant):
    """Implements values.atz's `size_i`, `eq_i`, `zero_i` (the constant `zero_text`, a text expression when given:
    `konst(e, type, text)` is the target's constant value) and (when `hash_stage` is given) `hash_i` for a type object:
    eq stages the type's own `==`; hash stages a 32-bit hash of the value `cv`."""
    out.append(
        builder.implement_interface(
            builder.use(object_name), builder.field(builder.use("values"), "size_i"), builder.entry("size", size_expr)
        )
    )
    out.append(
        builder.implement_interface(
            builder.use(object_name), builder.field(builder.use("values"), "align_i"), builder.entry("align", size_expr)
        )
    )
    if zero_text is not None:
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                builder.field(builder.use("values"), "zero_i"),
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
            builder.field(builder.use("values"), "eq_i"),
            builder.entry(
                "eq",
                const_eval_in(
                    builder,
                    argument(builder, "xx"),
                    argument(builder, "loc"),
                    builder.stage(
                        builder.equal(graft(builder, argument(builder, "a")), graft(builder, argument(builder, "b")))
                    ),
                ),
            ),
        )
    )
    if hash_stage is not None:
        out.append(
            builder.implement_interface(
                builder.use(object_name),
                builder.field(builder.use("values"), "hash_i"),
                builder.entry("hash", hash_stage),
            )
        )


def siphash_i64(builder, v):
    return builder.module_builder.as_(builder.number(v), builder.lower(builder.use("sh_i64")))


def siphash_constant(builder, hi, lo):
    """A 64-bit constant from two 32-bit halves (host numbers are doubles)."""
    return builder.module_builder.operator_or(
        builder.module_builder.operator_shl(siphash_i64(builder, hi), builder.number(32)), siphash_i64(builder, lo)
    )


def siphash_rotate_left(builder, value, n):
    return builder.module_builder.operator_or(
        builder.module_builder.operator_shl(value, builder.number(n)),
        builder.module_builder.operator_ushr(value, builder.number(64 - n)),
    )


def siphash_round(builder):
    v = [builder.use("v0"), builder.use("v1"), builder.use("v2"), builder.use("v3")]
    add, xor = builder.module_builder.operator_add, builder.module_builder.operator_xor

    def s(i, expr):
        return builder.module_builder.set(v[i], expr)

    return [
        s(0, add(v[0], v[1])),
        s(1, siphash_rotate_left(builder, v[1], 13)),
        s(1, xor(v[1], v[0])),
        s(0, siphash_rotate_left(builder, v[0], 32)),
        s(2, add(v[2], v[3])),
        s(3, siphash_rotate_left(builder, v[3], 16)),
        s(3, xor(v[3], v[2])),
        s(0, add(v[0], v[3])),
        s(3, siphash_rotate_left(builder, v[3], 21)),
        s(3, xor(v[3], v[0])),
        s(2, add(v[2], v[1])),
        s(1, siphash_rotate_left(builder, v[1], 17)),
        s(1, xor(v[1], v[2])),
        s(2, siphash_rotate_left(builder, v[2], 32)),
    ]


def siphash_body(builder):
    """siphash13_u64(m, k0, k1) -> i32: SipHash-1-3 of the 8-byte message `m`, low 32 bits of the 64-bit result."""
    xor = builder.module_builder.operator_xor
    return builder.module_builder.labeled(
        "fn",
        builder.sequence(
            builder.let("v0", xor(builder.use("k0"), siphash_constant(builder, *SIPHASH_C[0]))),
            builder.let("v1", xor(builder.use("k1"), siphash_constant(builder, *SIPHASH_C[1]))),
            builder.let("v2", xor(builder.use("k0"), siphash_constant(builder, *SIPHASH_C[2]))),
            builder.let("v3", xor(builder.use("k1"), siphash_constant(builder, *SIPHASH_C[3]))),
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
                "fn",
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
    """The object `obj` of the object type `obj_name` as an `eval.value` (a constant object value): a record field
    that refers to an object type defined after the record (a unit's needs, a cell's unit; the unit, needs and cell
    types form a cycle) is typed `eval.value` and holds one (`value_obj` reads it back)."""
    return builder.call(
        builder.eval_builtin("value_object_const"),
        builder.record(entry("type", lowered_object_type(builder, object_type_name)), entry("data", object_name)),
    )


def value_object(builder, object_type_name, value):
    """The object of the object type `obj_name` an `eval.value` made by `obj_value` holds."""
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
    """A function dependency's cell `obj` `{id, name, unit, errs}`: made when the dependency is declared, holding its
    unit (as an `eval.value`, `obj_value`) once its body is compiled, or the body's compile errors (the
    dependency's first use fails with them); a body using the dependency records the cell, so one declared before it
    is implemented (mutual recursion) is found by the assembler, which reads the cells."""
    unit_t = builder.call(builder.module_builder.types_option(), builder.module_builder.eval_value())
    define_object(
        builder,
        out,
        object_name,
        description,
        builder.record(
            entry("id", unique_type(builder)),
            entry("name", string_type(builder)),
            entry("unit", unit_t),
            entry("errs", errors_type(builder)),
        ),
    )
    accessor(builder, out, object_name, "id", unique_type(builder))
    accessor(builder, out, object_name, "name", string_type(builder))
    accessor(builder, out, object_name, "unit", unit_t)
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
    """A fresh cell (`dep_cell`'s `obj`) of the dependency `id_` named `name`: no unit, no errors yet."""
    return construct(
        builder,
        object_name,
        entry("id", identity),
        entry("name", name),
        entry("unit", builder.option_none(builder.module_builder.eval_value())),
        entry("errs", builder.list_new(builder.module_builder.builtin("types", "expr_err"))),
    )


def use_cell_method(builder, out, module_object, cell_obj, use_obj):
    """`use_cell{cell, loc}` on the builder `mod_obj`: the builder uses the dependency, recorded once per cell (by
    id, at the first use's `loc`) in its `uses` (the assembler reads the unit from the cell)."""
    method(
        builder,
        out,
        module_object,
        "use_cell",
        builder.record(entry("cell", object_type(builder, cell_obj)), entry("loc", loc_type(builder))),
        builder.tuple(),
        builder.sequence(
            builder.let("dup", builder.record(entry("v", bool_false(builder)))),
            builder.foreach(
                inner_field(builder, "uses"),
                "u0",
                builder.if_only(
                    builder.equal(
                        builder.call_method(
                            builder.call_method(builder.use("u0"), "cell", builder.tuple()), "id", builder.tuple()
                        ),
                        builder.call_method(argument(builder, "cell"), "id", builder.tuple()),
                    ),
                    builder.module_builder.set(builder.field(builder.use("dup"), "v"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.not_(builder.field(builder.use("dup"), "v")),
                push(
                    builder,
                    inner_field(builder, "uses"),
                    construct(
                        builder,
                        use_obj,
                        entry("cell", argument(builder, "cell")),
                        entry("loc", argument(builder, "loc")),
                    ),
                ),
            ),
            builder.return_(builder.tuple()),
        ),
    )


def needs_gather(builder, out, needs_obj, func_obj, target):
    """`gather{seen, ns, units}` on the needs type `needs_obj` (its units `func_obj`): these needs and, transitively,
    every needs reachable through the units' needs and the used cells' units, once each (`seen` by id), in `ns`;
    the units met (each symbol once) in `units`. A unit is taken with its own needs (its builder's: a function's
    child builder, a dependency's); a function's unit on its parent's list is reached through them. Fails
    (`eresult(())`) with every dependency used but never implemented, at its use (a library author's mistake only
    an application's assembly can find), or with the errors of its body when that failed to compile (kept on its
    cell by `c_func_impl`)."""

    def push_errs(errs):
        return builder.foreach(errs, "__ce", builder.push(builder.use("__gc"), builder.use("__ce")))

    def gather_into(needs):
        return builder.match_eresult(
            builder.call_method(needs, "gather", builder.use("arg")),
            "__g",
            builder.sequence(),
            push_errs(builder.use("__g")),
        )

    method(
        builder,
        out,
        needs_obj,
        "gather",
        builder.record(
            entry("seen", builder.list_type(unique_type(builder))),
            entry("ns", builder.list_type(object_type(builder, needs_obj))),
            entry("units", builder.list_type(object_type(builder, func_obj))),
        ),
        empty_eresult_type(builder),
        body(
            builder,
            builder.let("hit", builder.record(entry("v", bool_false(builder)))),
            builder.foreach(
                argument(builder, "seen"),
                "s0",
                builder.if_only(
                    builder.equal(builder.use("s0"), inner_field(builder, "id")),
                    builder.module_builder.set(builder.field(builder.use("hit"), "v"), builder.boolean(True)),
                ),
            ),
            builder.if_only(
                builder.field(builder.use("hit"), "v"),
                return_method(builder, builder.eresult_ok(builder.tuple(), builder.tuple())),
            ),
            push(builder, argument(builder, "seen"), inner_field(builder, "id")),
            push(builder, argument(builder, "ns"), outer(builder)),
            gather_let(builder, "__gc"),
            builder.foreach(
                inner_field(builder, "funcs"),
                "u0",
                builder.sequence(
                    builder.let(
                        "un",
                        value_object(
                            builder, needs_obj, builder.call_method(builder.use("u0"), "needs", builder.tuple())
                        ),
                    ),
                    builder.if_only(
                        builder.equal(
                            builder.call_method(builder.use("un"), "id", builder.tuple()), inner_field(builder, "id")
                        ),
                        push(builder, argument(builder, "units"), builder.use("u0")),
                    ),
                    gather_into(builder.use("un")),
                ),
            ),
            builder.foreach(
                inner_field(builder, "uses"),
                "c0",
                builder.sequence(
                    builder.let("cell", builder.call_method(builder.use("c0"), "cell", builder.tuple())),
                    builder.match_of(
                        builder.call_method(builder.use("cell"), "unit", builder.tuple()),
                        "uv",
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
                                    builder.call_method(builder.use("c0"), "loc", builder.tuple()),
                                    builder.concatenate(
                                        builder.string(target + ": function dependency "),
                                        builder.call_method(builder.use("cell"), "name", builder.tuple()),
                                        builder.string(" is used but never implemented"),
                                    ),
                                    push_errs,
                                ),
                                push_errs(builder.call_method(builder.use("cell"), "errs", builder.tuple())),
                            ),
                        ),
                        entry(
                            "some",
                            gather_into(
                                value_object(
                                    builder,
                                    needs_obj,
                                    builder.call_method(
                                        value_object(builder, func_obj, builder.use("uv")), "needs", builder.tuple()
                                    ),
                                )
                            ),
                        ),
                    ),
                ),
            ),
            fail_gathered(
                builder,
                "__gc",
                Fail(None, lambda errs: return_method(builder, builder.eresult_errors(builder.tuple(), errs)), True),
            ),
            builder.return_(builder.eresult_ok(builder.tuple(), builder.tuple())),
        ),
    )


def render_gather(builder, needs_obj, func_obj, result_t):
    """Statements opening a builder's `render` (an `eresult(result_t)` method): `seen`, `bs` (every needs met) and
    `units` (the functions to render) gathered from this builder's needs; the gather's errors are the render's."""
    return [
        builder.let("seen", builder.list_new(unique_type(builder))),
        builder.let("bs", builder.list_new(lowered_object_type(builder, needs_obj))),
        builder.let("units", builder.list_new(lowered_object_type(builder, func_obj))),
        builder.match_eresult(
            builder.call_method(
                builder.call_method(outer(builder), "needs", builder.tuple()),
                "gather",
                builder.record(
                    entry("seen", builder.use("seen")),
                    entry("ns", builder.use("bs")),
                    entry("units", builder.use("units")),
                ),
            ),
            "__g",
            builder.sequence(),
            return_method(builder, builder.eresult_errors(result_t, builder.use("__g"))),
        ),
    ]


def builder_child(builder, out, module_object, new_stmts):
    """`child(id)` on the builder `mod_obj`: a fresh builder of identity `id` (a function's body compiles into one of
    its own); `new_stmts(id)` the target's statements binding `m` to it."""
    method(
        builder,
        out,
        module_object,
        "child",
        unique_type(builder),
        object_type(builder, module_object),
        builder.sequence(*new_stmts(builder.use("arg")), builder.return_(builder.use("m"))),
    )


@dataclass(frozen=True)
class DependencyCompile:
    """How a target compiles a function dependency into a unit (`dep_compile`): `unit_obj` the unit object's name
    (`lfunc`, `wfunc`, `jfunc`), `sep` the symbol separator (`sym_of`), `mod_new(e, field)` the statements binding
    `m`, a builder of the dependency's identity, `extra(e, field)` the target's further `func_at` fields."""

    unit_obj: str
    sep: str
    mod_new: object
    extra: object


def dependency_compile(builder, kind, field, fail):
    """Statements compiling a function dependency whose fields `field(name)` reads (its body given) the way `kind`
    (a `DepCompile`) says, storing the unit (the builder's one function) in its cell as an `eval.value`; `fail(errs)`
    is the statement run with the body's compile errors (storing them, or leaving)."""
    return [
        *kind.mod_new(builder, field),
        builder.match_eresult(
            builder.call_method(
                builder.use("m"),
                "func_at",
                builder.record(
                    entry("sym", symbol_of(builder, field("name"), field("id"), kind.sep)),
                    entry("name", field("name")),
                    entry("params", field("params")),
                    entry("ty", field("ty")),
                    entry("body", field("body")),
                    *kind.extra(builder, field),
                ),
            ),
            "__r",
            builder.sequence(
                builder.let("__fs", builder.call_method(builder.use("m"), "funcs", builder.tuple())),
                builder.if_only(
                    builder.not_(builder.equal(builder.field(builder.use("__fs"), "len"), builder.int_of(1))),
                    builder.module_builder.panic(
                        builder.string("dep_compile: a dependency's builder holds exactly one unit")
                    ),
                ),
                builder.call_method(
                    field("cell"),
                    "set_unit",
                    object_value(
                        builder, kind.unit_obj, builder.call_method(builder.use("__fs"), "get", builder.int_of(0))
                    ),
                ),
                builder.sequence(),
            ),
            fail(builder.use("__r")),
        ),
    ]


def siphash_fields(builder, siphash_t, extra=()):
    """The SipHash dependency's fields (`dep_compile`, in a body binding `cell`): the module's identity and cell (its
    own cell is also the `sip` cell its builder is made with), its staged body, `siphash_t` the target's type of the
    function, `extra` the target's further fields."""
    return {
        "id": lower_use(builder, "sip_fn_id"),
        "name": builder.string(SIPHASH_NAME),
        "params": builder.list_new(string_type(builder), *[builder.string(n) for n in SIPHASH_PARAMETERS]),
        "ty": siphash_t,
        "body": builder.stage(siphash_body(builder)),
        "cell": builder.use("cell"),
        "sip": builder.use("cell"),
        **dict(extra),
    }


def siphash_dependency(builder, strict, *args, symbolic=False, **kw):
    """`sip_hash` over a target's function dependency: the module's identities (`sip_key_id`, `sip_fn_id`) and the
    builder's SipHash cell (`sipmod.sip_cell()`: the module's one, handed to every builder: see the design doc, the
    definitions level can construct no object and lowers no shared state); `strict` is the dependency's strict flag
    for a target that has one (None otherwise); `symbolic` for a target whose dependencies carry their symbol (`sym`,
    llvm)."""
    cell = builder.call_method(builder.use("sipmod"), "sip_cell", builder.tuple())
    return siphash_value(
        builder,
        *args,
        key_id=lower_use(builder, "sip_key_id"),
        function_id=lower_use(builder, "sip_fn_id"),
        dependency_fields=(
            *([] if strict is None else [entry("strict", builder.boolean(strict))]),
            *(
                [entry("sym", symbol_of(builder, builder.string(SIPHASH_NAME), lower_use(builder, "sip_fn_id")))]
                if symbolic
                else []
            ),
            entry("cell", cell),
            entry("sip", cell),
        ),
        **kw,
    )


def siphash_value(
    builder,
    to_i64,
    key_arg,
    siphash_t,
    xmod_must,
    key_lets,
    key_cv,
    key_id,
    function_id,
    dependency_fields=(),
    code_value=None,
):
    """In a values.hash impl (host code): the argument `cv` (the method's by default; `cv` a host expression for
    another, a pointer's address converted on the host), converted to i64 by `to_i64(x)` in staged code, hashed by
    the SipHash dependency (its identity `fn_id`, its cell among `dep_fields`) under the module's key block (identity
    `key_id`); `key_arg` is the `alloc_dep` size/type field for that block, `siphash_t` the target's type of the hash
    function, `xmod_must` the module (a host function throwing its errors; bound as `sipmod`), `key_lets` statements
    over `keyp` (the key block's pointer) binding what `key_cv` retags to the cell type."""
    hashed = argument(builder, "cv") if code_value is None else code_value

    def key(i):
        return pointer_at(builder, graft(builder, builder.use("keypc")), builder.number(i))

    return as_eresult(
        builder,
        builder.module_builder.labeled(
            "h",
            builder.sequence(
                builder.let("sipmod", xmod_must),
                builder.let("siphash_t", siphash_t),
                builder.let(
                    "keyp",
                    host_call_record(
                        builder,
                        "h_allocdep_call",
                        builder.entry("xx", argument(builder, "xx")),
                        builder.entry("loc", argument(builder, "loc")),
                        builder.entry("id", key_id),
                        builder.entry("name", builder.string("siphash_key")),
                        key_arg,
                    ),
                ),
                # The key block's pointer as the cell type (a retag: the block is the module's).
                *key_lets,
                builder.let(
                    "keypc",
                    host_call_record(
                        builder,
                        "h_retag",
                        builder.entry("loc", argument(builder, "loc")),
                        builder.entry("mod", xmod_must),
                        builder.entry("cv", key_cv),
                        builder.entry("ty", builder.use("pi64")),
                    ),
                ),
                builder.let(
                    "args",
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
                    "h",
                    host_call_record(
                        builder,
                        "h_funcdep_call",
                        builder.entry("xx", argument(builder, "xx")),
                        builder.entry("loc", argument(builder, "loc")),
                        builder.entry("id", function_id),
                        builder.entry("name", builder.string(SIPHASH_NAME)),
                        builder.entry(
                            "params",
                            builder.list_new(
                                builder.module_builder.types_string(), *[builder.string(n) for n in SIPHASH_PARAMETERS]
                            ),
                        ),
                        builder.entry("ty", builder.use("siphash_t")),
                        *dependency_fields,
                        builder.entry("argument", builder.use("args")),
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

    def imports(self, builder, out, heap=False, libs=()):
        """The target module as `lib` (with the C library's core, its allocator, as `heap` when `heap`) and each of
        `libs` (a binding name) from `<name>-llvm.atz`."""
        out.append(builder.let("lib", builder.import_local("llvm", "llvm-ir-22.atz")))
        if heap:
            out.append(builder.let("heap", builder.import_local("libc", "libc-core.atz")))
        for name in libs:
            out.append(builder.let(name, builder.import_local(name, name + "-llvm.atz")))

    def null(self, builder, depth, var="null_v"):
        """The null pointer in target code: the reference bound as `var` (`depth` up)."""
        return lower_times(builder, builder.use(var), depth)

    def size(self, builder, n, depth):
        """`n` as a size (`usize`, the triple's `size_t`: the allocator's and the byte operations' argument): a
        constant cast to it; a runtime value is one already."""
        if is_const_expression(n):
            return builder.module_builder.as_(
                n, lower_times(builder, builder.field(builder.use("lib"), "usize"), depth)
            )
        return n

    def size_max(self, builder, depth):
        """The largest size (`usize` with every bit set) in target code: -1 as `isize` wrapped to `usize` (a number
        literal holds no more than 2^53)."""
        return builder.call(
            builder.field(builder.module_builder.as_(builder.number(-1), self.addr_int(builder, depth)), "wrap"),
            lower_times(builder, builder.field(builder.use("lib"), "usize"), depth),
        )

    def trap(self, builder, depth):
        """A trap statement in target code: the target's trap (a lowering wrapper), called where it arrives lowered."""
        return builder.call(lower_times(builder, builder.field(builder.use("lib"), "trap"), depth), builder.tuple())

    def addr_int(self, builder, depth):
        """The address-sized integer type: `isize` (the triple's)."""
        return lower_times(builder, builder.field(builder.use("lib"), "isize"), depth)

    def loop(self, builder, depth):
        """An infinite loop value: the intrinsic's declaration (a lowering wrapper, made at the module level) lowered
        into the body."""
        return lower_times(builder, builder.field(builder.use("lib"), "loop"), depth)

    def malloc(self, builder, n, depth):
        """`n` bytes from the heap, or a trap when the allocation fails."""
        return allocate_or_trap(
            builder,
            builder.call(
                lower_times(builder, builder.field(builder.use("heap"), "malloc"), depth), self.size(builder, n, depth)
            ),
            lower_times(builder, builder.use("ptr_to_int"), depth),
            self.addr_int(builder, depth),
            self.trap(builder, depth),
        )

    def free(self, builder, ptr, depth):
        return builder.call(lower_times(builder, builder.field(builder.use("heap"), "free"), depth), ptr)

    def elem_ptr(self, builder, base, idx, ptr_type):
        """The address of element `idx` of the array at `base`, as `ptr_type` (a pointer to the element type; the
        conversion name is a host local): the base viewed as `ptr_type`, `idx` elements on.
        """
        return builder.module_builder.operator_add(
            convert(builder, builder.lower(builder.use("ptr_cast")), base, ptr_type), idx
        )

    def mem_fill(self, builder, dst, n, depth):
        """Zeroes `n` bytes at `dst`; a statement."""
        return self._mem_op(builder, "memset", dst, builder.number(0), n, depth)

    def mem_copy(self, builder, dst, source_pointer, n, depth):
        """Copies `n` bytes from `src` to `dst`; a statement."""
        return self._mem_op(builder, "memcpy", dst, source_pointer, n, depth)

    def mem_move(self, builder, dst, source_pointer, n, depth):
        """Copies `n` bytes from `src` to `dst`, the ranges free to overlap; a statement."""
        return self._mem_op(builder, "memmove", dst, source_pointer, n, depth)

    def _mem_op(self, builder, heap_fn, dst, mid, n, depth):
        """The memory operation `(dst, mid, n)`: the allocator's function `heap_fn` with `n` as a size."""
        return builder.call(
            lower_times(builder, builder.field(builder.use("heap"), heap_fn), depth),
            builder.tuple(dst, mid, self.size(builder, n, depth)),
        )


def argument_fields(builder, label, bind):
    """Binds `bind` to the const function's argument record's fields."""
    return [
        builder.let("argv", argument(builder, "argument")),
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(builder, error_code_value(builder, loc(builder), label + ": argument has no value")),
        ),
        *record_fields(builder, label, builder.use("argv"), bind),
    ]


def layout_of(builder, label, type_expr, bind, interface, method, noun, fail=None):
    """Binds `bind` to what values.atz's `iface` (`size_i`/`align_i`, with its `method`) answers for `type_expr`,
    else leaves by `fail(message)` (the error result by default; `noun` names it in the error)."""
    fail = fail or fail_return(builder)
    return [
        builder.let(
            bind + "_k",
            aspect_lookup(
                builder, xx(builder), type_expr, builder.lower(builder.field(builder.use("values"), interface))
            ),
        ),
        builder.if_only(
            builder.not_(builder.field(builder.use(bind + "_k"), "is_some")),
            fail(
                builder.concatenate(
                    builder.string(label + ": type "),
                    type_description(builder, type_expr),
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
                builder.field(builder.use(bind + "_k"), "value"),
                xx(builder),
            ),
        ),
    ]


def indent_of(builder, items, depth):
    """Two spaces per nesting level up to `depth` (bounded by the count of `items`, a list expression)."""
    return builder.sequence(
        builder.let("__pre", builder.record(builder.entry("v", builder.string_constant("")))),
        builder.let("__k", builder.record(builder.entry("v", builder.int_of(0)))),
        builder.foreach(
            items,
            "_",
            builder.sequence(
                builder.if_only(
                    builder.module_builder.operator_lt(builder.field(builder.use("__k"), "v"), depth),
                    builder.module_builder.set(
                        builder.field(builder.use("__pre"), "v"),
                        builder.concatenate(builder.field(builder.use("__pre"), "v"), builder.string("  ")),
                    ),
                ),
                builder.increment(builder.field(builder.use("__k"), "v")),
            ),
        ),
        builder.return_(builder.field(builder.use("__pre"), "v")),
    )


def function_dependency(builder, host_function_dependency, name, parameters, function_type, body_expression):
    """Host expression: the function dependency `name` (a string expression) with the parameters `params`
    (Python strings), the type `fn_t` and the body `body_` (a staged body or a `types.expr` value) through the
    target's `h_func_dep` (a host-level expression of it). A body that does not compile makes a dependency whose
    first use fails with the body's errors."""
    return builder.call(
        host_function_dependency,
        builder.record(
            entry("name", name),
            entry(
                "params",
                builder.list_new(builder.module_builder.types_string(), *[builder.string(pn) for pn in parameters]),
            ),
            entry("ty", function_type),
            entry("body", body_expression),
        ),
    )


def bind_fresh_implementation(
    builder,
    out,
    object_name,
    convert,
    insts_new,
    append_code_,
    code_of,
    value_obj,
    fresh,
    declaration,
    binding,
):
    """The bind aspect of a text target's type `obj`: a value already in a fresh variable of its own is the
    binding; anything else is declared into one. `convert(br_t)` converts the bound code value, `value_obj(v)` is
    the target's value object (with `temp` and `expr`), `fresh(br_t)` a fresh variable name, `decl(r, v, vo)` the
    declaring instruction, `binding(r)` the binding object; `insts_new`, `append_code_` and `code_of` are the
    target's instruction list helpers."""
    br_t = builder.module_builder.types_bind_result()
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.module_builder.eval_aspect_bind(),
            builder.entry(
                "bind",
                body(
                    builder,
                    builder.let("v", convert(br_t)),
                    builder.let("out", insts_new(builder)),
                    append_code_(builder, builder.use("out"), code_value_code(builder, builder.use("v"))),
                    builder.let("vo", value_obj(builder.use("v"))),
                    builder.let("temp", builder.call_method(builder.use("vo"), "temp", builder.tuple())),
                    builder.let(
                        "r",
                        builder.if_else(
                            builder.use("temp"),
                            builder.call_method(builder.use("vo"), "expr", builder.tuple()),
                            fresh(br_t),
                        ),
                    ),
                    builder.if_only(
                        builder.not_(builder.use("temp")),
                        push(
                            builder,
                            builder.use("out"),
                            declaration(builder.use("r"), builder.use("v"), builder.use("vo")),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            br_t,
                            builder.call(
                                builder.module_builder.eval_bind_result(),
                                builder.record(
                                    builder.entry("code", code_of(builder, builder.use("out"))),
                                    builder.entry("binding", binding(builder.use("r"))),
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


def composite_shape_definitions(builder, out, target, held_t):
    """Declares the composite helpers `composite_shape_impls` implements (`target` the declaring module, `held_t` the
    type of a composite type's held constants): the part types by key, shape equality, and the source types and parts
    of a cast from any record."""
    keys_t = builder.list_type(builder.module_builder.types_constkey())
    types_t = builder.map_type(builder.module_builder.types_constkey(), eval_type(builder))
    parts_t = builder.map_type(builder.module_builder.types_constkey(), eresult_code_value_type(builder))
    function_definition(
        builder,
        out,
        target,
        "h_part_types",
        builder.record(
            builder.entry("keys", keys_t),
            builder.entry("elems", builder.list_type(eval_type(builder))),
            builder.entry("held", held_t),
        ),
        types_t,
    )
    function_definition(
        builder,
        out,
        target,
        "h_same_shape",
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
        "h_src_types",
        builder.record(builder.entry("xx", xx_type(builder)), builder.entry("ty", eval_type(builder))),
        builder.call(builder.module_builder.types_option(), types_t),
    )
    function_definition(
        builder,
        out,
        target,
        "h_can_cast_parts",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("ty", eval_type(builder)),
            builder.entry("src", types_t),
        ),
        bool_type(builder),
    )
    function_definition(
        builder,
        out,
        target,
        "h_src_parts",
        builder.record(
            builder.entry("xx", xx_type(builder)),
            builder.entry("loc", loc_type(builder)),
            builder.entry("cv", code_value_type(builder)),
        ),
        parts_t,
    )


def composite_parts_implementation(builder, out, object_name):
    """The composite object type `obj` (a target's `lt_tuple`/`wt_tuple`: `elems`, `keys`, `held`, `named`, `impl`)
    implements values.atz's `parts_i`: its part types by key (`h_part_types`)."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.field(builder.use("values"), "parts_i"),
            entry(
                "part_types",
                host_call_record(
                    builder,
                    "h_part_types",
                    entry("keys", inner_field(builder, "keys")),
                    entry("elems", inner_field(builder, "elems")),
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
        "h_part_types",
        body(
            builder,
            *indexed(builder, argument(builder, "elems"), eval_type(builder), "em"),
            builder.let("out", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
            count_let(builder, "si"),
            builder.foreach(
                argument(builder, "keys"),
                "k",
                builder.if_else(
                    builder.call_method(argument(builder, "held"), "has", builder.use("k")),
                    builder.call_method(
                        builder.use("out"),
                        "put",
                        builder.tuple(
                            builder.use("k"),
                            value_type(
                                builder, builder.call_method(argument(builder, "held"), "get", builder.use("k"))
                            ),
                        ),
                    ),
                    builder.sequence(
                        builder.call_method(
                            builder.use("out"),
                            "put",
                            builder.tuple(
                                builder.use("k"),
                                builder.call_method(
                                    builder.use("em"), "get", to_string(builder, builder.field(builder.use("si"), "v"))
                                ),
                            ),
                        ),
                        builder.increment(builder.field(builder.use("si"), "v")),
                    ),
                ),
            ),
            builder.return_(builder.use("out")),
        ),
    )

    def part_types_of(type_):
        return host_call_record(
            builder,
            "h_part_types",
            builder.entry("keys", aspect_call(builder, argument(builder, "xx"), type_, tuple_name, "keys")),
            builder.entry("elems", aspect_call(builder, argument(builder, "xx"), type_, tuple_name, "elems")),
            builder.entry("held", aspect_call(builder, argument(builder, "xx"), type_, tuple_name, "held")),
        )

    def bool_same(p_, q_):
        return or_bool(builder, and_bool(builder, p_, q_), and_bool(builder, builder.not_(p_), builder.not_(q_)))

    function_implementation(
        builder,
        out,
        "h_same_shape",
        body(
            builder,
            builder.if_only(
                builder.not_(has_aspect(builder, argument(builder, "xx"), argument(builder, "b"), tuple_name)),
                return_method(builder, bool_false(builder)),
            ),
            builder.let(
                "na", aspect_call(builder, argument(builder, "xx"), argument(builder, "a"), tuple_name, "named")
            ),
            builder.let(
                "nb", aspect_call(builder, argument(builder, "xx"), argument(builder, "b"), tuple_name, "named")
            ),
            builder.if_only(
                or_bool(
                    builder, builder.field(builder.use("na"), "is_some"), builder.field(builder.use("nb"), "is_some")
                ),
                return_method(
                    builder,
                    and_bool(
                        builder,
                        and_bool(
                            builder,
                            builder.field(builder.use("na"), "is_some"),
                            builder.field(builder.use("nb"), "is_some"),
                        ),
                        builder.equal(
                            builder.call_method(builder.field(builder.use("na"), "value"), "id", builder.tuple()),
                            builder.call_method(builder.field(builder.use("nb"), "value"), "id", builder.tuple()),
                        ),
                    ),
                ),
            ),
            builder.let(
                "ka", aspect_call(builder, argument(builder, "xx"), argument(builder, "a"), tuple_name, "keys")
            ),
            builder.let(
                "kb", aspect_call(builder, argument(builder, "xx"), argument(builder, "b"), tuple_name, "keys")
            ),
            count_let(builder, "n1"),
            count_loop(builder, "n1", builder.use("ka")),
            count_let(builder, "n2"),
            count_loop(builder, "n2", builder.use("kb")),
            builder.if_only(
                builder.not_(
                    builder.equal(builder.field(builder.use("n1"), "v"), builder.field(builder.use("n2"), "v"))
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.let(
                "ha", aspect_call(builder, argument(builder, "xx"), argument(builder, "a"), tuple_name, "held")
            ),
            builder.let(
                "hb", aspect_call(builder, argument(builder, "xx"), argument(builder, "b"), tuple_name, "held")
            ),
            builder.let("pa", part_types_of(argument(builder, "a"))),
            builder.let("pb", part_types_of(argument(builder, "b"))),
            zip_lists(
                builder,
                builder.use("ka"),
                builder.use("kb"),
                "xa",
                "xb",
                builder.module_builder.types_constkey(),
                builder.if_only(
                    builder.not_(builder.equal(builder.use("xa"), builder.use("xb"))),
                    return_method(builder, bool_false(builder)),
                ),
                builder.if_only(
                    builder.not_(
                        bool_same(
                            builder.call_method(builder.use("ha"), "has", builder.use("xa")),
                            builder.call_method(builder.use("hb"), "has", builder.use("xb")),
                        )
                    ),
                    return_method(builder, bool_false(builder)),
                ),
                builder.if_only(
                    builder.not_(
                        is_equal(
                            builder,
                            argument(builder, "xx"),
                            builder.call_method(builder.use("pa"), "get", builder.use("xa")),
                            builder.call_method(builder.use("pb"), "get", builder.use("xb")),
                        )
                    ),
                    return_method(builder, bool_false(builder)),
                ),
            ),
            builder.return_(builder.not_(bool_false(builder))),
        ),
    )
    types_t = builder.map_type(builder.module_builder.types_constkey(), eval_type(builder))
    function_implementation(
        builder,
        out,
        "h_src_types",
        body(
            builder,
            builder.let("out", builder.map_new(builder.module_builder.types_constkey(), eval_type(builder))),
            builder.let(
                "rk",
                aspect_lookup(
                    builder, argument(builder, "xx"), argument(builder, "ty"), aspect_interface(builder, "record")
                ),
            ),
            builder.if_only(
                builder.field(builder.use("rk"), "is_some"),
                builder.sequence(
                    builder.foreach(
                        interface_call_no_argument(
                            builder,
                            aspect_interface(builder, "record"),
                            "field_types",
                            builder.field(builder.use("rk"), "value"),
                        ),
                        "en",
                        builder.call_method(
                            builder.use("out"),
                            "put",
                            builder.tuple(
                                builder.field(builder.use("en"), "key"),
                                builder.field(builder.use("en"), "value"),
                            ),
                        ),
                    ),
                    return_method(builder, builder.option_some(types_t, builder.use("out"))),
                ),
            ),
            builder.return_(builder.option_none(types_t)),
        ),
    )
    function_implementation(
        builder,
        out,
        "h_can_cast_parts",
        body(
            builder,
            builder.let("own", part_types_of(argument(builder, "ty"))),
            count_let(builder, "n1"),
            count_loop(builder, "n1", builder.use("own")),
            count_let(builder, "n2"),
            count_loop(builder, "n2", argument(builder, "src")),
            builder.if_only(
                builder.not_(
                    builder.equal(builder.field(builder.use("n1"), "v"), builder.field(builder.use("n2"), "v"))
                ),
                return_method(builder, bool_false(builder)),
            ),
            builder.foreach(
                builder.use("own"),
                "en",
                builder.sequence(
                    builder.if_only(
                        builder.not_(
                            builder.call_method(
                                argument(builder, "src"), "has", builder.field(builder.use("en"), "key")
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
                                    argument(builder, "src"), "get", builder.field(builder.use("en"), "key")
                                ),
                                builder.field(builder.use("en"), "value"),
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
        "h_src_parts",
        body(
            builder,
            builder.let(
                "out", builder.map_new(builder.module_builder.types_constkey(), eresult_code_value_type(builder))
            ),
            builder.let("st", code_value_value_type(builder, argument(builder, "cv"))),
            builder.let(
                "rk",
                aspect_lookup(builder, argument(builder, "xx"), builder.use("st"), aspect_interface(builder, "record")),
            ),
            builder.if_only(
                builder.field(builder.use("rk"), "is_some"),
                builder.sequence(
                    builder.foreach(
                        interface_call(
                            builder,
                            aspect_interface(builder, "record"),
                            "take_fields",
                            builder.field(builder.use("rk"), "value"),
                            builder.record(
                                builder.entry("xx", argument(builder, "xx")),
                                builder.entry("loc", argument(builder, "loc")),
                                builder.entry("value", code_value_value(builder, argument(builder, "cv"))),
                            ),
                        ),
                        "en",
                        builder.call_method(
                            builder.use("out"),
                            "put",
                            builder.tuple(
                                builder.field(builder.use("en"), "key"),
                                builder.field(builder.use("en"), "value"),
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
    """The element view type `eview{under}` (elem-view.atz, whose docs give its behaviour) over a composite type `under`
    whose components drop. The module binds `values` and the value aspects first."""
    define_interface(builder, out, "eview_m", entry("under", eval_type(builder)))
    define_object(builder, out, "eview", "element view", builder.record(entry("under", eval_type(builder))))
    # `match` on a view: the under type's union aspect (`inner`) over the place as the under type; the extracted
    # payload (a component place of the element) is the payload type's in-place use.
    define_object(
        builder,
        out,
        "eunion",
        "element view union",
        builder.record(entry("inner", aspect_interface(builder, "union")), entry("under", eval_type(builder))),
    )
    out.append(
        builder.implement_interface(
            builder.use("eview"), object_type(builder, "eview_m"), entry("under", inner_field(builder, "under"))
        )
    )

    def place(code_value):
        """The viewed element's place, as the composite type (with the code of `cv`)."""
        return retag_values(builder, code_value, inner_field(builder, "under"))

    # The view's place is the element's: a reference to it (the compiler's reference aspect) is the under's of the
    # place, and the under's reference type, read and materialization are the view's. A write through it is the
    # view's own assignment (`set` below: the element taken out and dropped, the new one put in) over the place the
    # under reads at the reference: never the under's bare store.
    ref_i = builder.module_builder.eval_aspect_reference()
    code_t = builder.module_builder.types_code()

    def under_ref(method, *fields):
        return interface_call(
            builder,
            ref_i,
            method,
            aspect_of_type(builder, xx(builder), inner_field(builder, "under"), ref_i),
            builder.record(entry("xx", xx(builder)), *fields),
        )

    def write_leave(r):
        return builder.return_(
            builder.match_eresult(
                r,
                "__wr",
                builder.eresult_ok(code_t, code_value_code(builder, builder.use("__wr"))),
                builder.eresult_errors(code_t, builder.use("__wr")),
            )
        )

    out.append(
        builder.implement_interface(
            builder.use("eview"),
            ref_i,
            entry("ref_type", under_ref("ref_type", entry("kind", argument(builder, "kind")))),
            entry("is_place", under_ref("is_place", entry("cv", place(argument(builder, "cv"))))),
            entry(
                "make",
                under_ref(
                    "make",
                    entry("loc", loc(builder)),
                    entry("cv", place(argument(builder, "cv"))),
                    entry("kind", argument(builder, "kind")),
                ),
            ),
            entry("read", under_ref("read", entry("loc", loc(builder)), entry("cv", argument(builder, "cv")))),
            entry(
                "write",
                body(
                    builder,
                    builder.let(
                        "__wp",
                        unwrap_method(
                            builder,
                            under_ref("read", entry("loc", loc(builder)), entry("cv", argument(builder, "cv"))),
                            code_t,
                        ),
                    ),
                    *replace_in_place(
                        builder,
                        place(builder.use("__wp")),
                        argument(builder, "value"),
                        leave=write_leave,
                        return_inner=code_t,
                    ),
                ),
            ),
            entry(
                "materialize",
                under_ref(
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
        "eview",
        builder.concatenate(builder.string("element "), type_description(builder, inner_field(builder, "under"))),
        builder.module_builder.if_of(
            [
                *[
                    (
                        builder.equal(argument(builder, "key"), k),
                        builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                    )
                    for k in [
                        aspect_id(builder, "field"),
                        aspect_id(builder, "set"),
                        aspect_id(builder, "bind"),
                        lower_use(builder, "eview_m_id"),
                    ]
                ],
                (
                    and_bool(
                        builder,
                        builder.equal(argument(builder, "key"), aspect_id(builder, "reference")),
                        has_aspect_type(builder, xx(builder), inner_field(builder, "under"), ref_i),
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
                            "eunion",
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
                    has_aspect(builder, xx(builder), argument(builder, "other"), "eview_m"),
                    is_equal(
                        builder,
                        xx(builder),
                        inner_field(builder, "under"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "eview_m", "under"),
                    ),
                )
            ),
        ),
    )
    out.append(
        builder.implement_interface(
            builder.use("eview"),
            aspect_interface(builder, "field"),
            entry(
                "field",
                body(
                    builder,
                    builder.let("pl", place(argument(builder, "value"))),
                    builder.let(
                        "fp",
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
                                    entry("value", builder.use("pl")),
                                    entry("key", argument(builder, "key")),
                                ),
                            ),
                        ),
                    ),
                    builder.return_(_values_operation(builder, "elem_use_fn", entry("cv", builder.use("fp")))),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("eview"),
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
            builder.use("eunion"),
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
                        "r",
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
                    builder.return_(_values_operation(builder, "elem_use_fn", entry("cv", builder.use("r")))),
                ),
            ),
        )
    )
    out.append(
        builder.implement_interface(
            builder.use("eview"),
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
    """The statements of a `set` aspect (yielding an eresult of cve; the module binds `values`) assigning `value` to
    `target`, the place of a value of a type that drops which holds one (an element in its container's storage, the
    place a mutable borrow points at): as Rust's `*p = v`, the target's code, the new value's, the old value taken out
    of the place (values.atz's `elem_take_fn`) and dropped, the new one put in (`elem_put_fn`, which moves it).
    `leave(value)` leaves the method with the result (a return by default; `ret_m` inside a statement); the method
    returns an eresult of `ret_inner` (cve by default), which its errors leave it as."""
    leave = leave or builder.return_
    return_inner = return_inner or builder.module_builder.types_code_value()
    return [
        builder.let("__rpl", target),
        builder.let(
            "__rpb",
            code_value_of(builder, code_none(builder, loc(builder)), code_value_value(builder, builder.use("__rpl"))),
        ),
        builder.let(
            "__rpo",
            unwrap_method(
                builder, _values_operation(builder, "elem_take_fn", entry("cv", builder.use("__rpb"))), return_inner
            ),
        ),
        builder.let(
            "__rpd",
            unwrap_method(
                builder,
                builder.call(
                    builder.module_builder.eval_drop_value(),
                    builder.record(
                        entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", builder.use("__rpo"))
                    ),
                ),
                return_inner,
            ),
        ),
        builder.let(
            "__rpp",
            unwrap_method(
                builder,
                _values_operation(
                    builder,
                    "elem_put_fn",
                    entry("place", builder.use("__rpb")),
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
                            code_value_code(builder, builder.use("__rpl")),
                            code_value_code(builder, value),
                            code_value_code(builder, builder.use("__rpo")),
                            builder.use("__rpd"),
                            code_value_code(builder, builder.use("__rpp")),
                        ),
                        return_inner,
                    ),
                ),
            )
        ),
    ]


def raw_place_refused(builder, type_):
    """eresult(cve): the refusal of a plain assignment to a raw place (memory reached through a pointer: a pointer's
    element, a field of one, a global) of the type `typ`, whose values drop: nothing tracks whether the place holds a
    value, so the assignment can neither drop the old one nor know there is none; values.atz's `elem_take` (the old
    value out, the caller's to drop) and `elem_put` (the new one into a place holding none) are the operations."""
    return error_code_value(
        builder,
        loc(builder),
        builder.concatenate(
            builder.string("a value of "),
            type_description(builder, type_),
            builder.string(
                " (which drops) cannot be assigned to a raw place: take the old value out with values.elem_take"
                " and put the new one in with values.elem_put"
            ),
        ),
    )


def composite_store_whole(builder, xmod):
    """The end of a composite type's `set` when the target is not a composite binding's use: the value is stored
    whole (the target's `h_set`, `xmod` its module). When a component drops, the target is a raw place (a dropping
    composite binds part by part; an element in its container's storage is its view and a mutable borrow's place is
    replaced through the borrow, `replace_in_place`): the assignment is refused (`raw_place_refused`)."""
    return [
        builder.if_only(any_element_drops(builder), return_method(builder, raw_place_refused(builder, outer(builder)))),
        builder.return_(host_set_whole(builder, xmod)),
    ]


def composite_element(builder, out, object_name):
    """values.atz's element aspect of the composite type `obj` (answered when a component drops): used in its
    container's storage, the element is its view (elem-view.atz, imported as `elem_view`); put, each part goes into
    its component's place (the record aspect's `take_fields` on the place: the component places in place) through
    the part type's own `put` (assigning would drop what the storage holds); taken, the place is read as the
    composite value (its components the caller's to drop)."""
    out.append(
        builder.implement_interface(
            builder.use(object_name),
            builder.use("elem_i"),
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
                        "pcv",
                        unwrap_code_value_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), outer(builder), argument(builder, "cv")),
                        ),
                    ),
                    builder.let(
                        "pfs",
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
                                entry("value", code_value_value(builder, builder.use("pcv"))),
                            ),
                        ),
                    ),
                    # the place's code once (the component places are reached from it without it); the component
                    # places through the record aspect (in place, nothing dropped: the field aspect treats a
                    # composite it reads as a temporary whose other components drop)
                    builder.let(
                        "pcodes",
                        builder.list_new(
                            code_type(builder),
                            code_value_code(builder, argument(builder, "place")),
                            code_value_code(builder, builder.use("pcv")),
                        ),
                    ),
                    builder.let(
                        "pbare",
                        code_value_of(
                            builder,
                            code_none(builder, loc(builder)),
                            code_value_value(builder, argument(builder, "place")),
                        ),
                    ),
                    builder.let(
                        "ppls",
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
                                entry("value", code_value_value(builder, builder.use("pbare"))),
                            ),
                        ),
                    ),
                    builder.foreach(
                        builder.use("pfs"),
                        "pen",
                        builder.sequence(
                            builder.let(
                                "ppart", unwrap_code_value_method(builder, builder.field(builder.use("pen"), "value"))
                            ),
                            builder.let(
                                "pplace",
                                unwrap_code_value_method(
                                    builder,
                                    builder.call_method(
                                        builder.use("ppls"), "get", builder.field(builder.use("pen"), "key")
                                    ),
                                ),
                            ),
                            builder.if_only(
                                builder.call(
                                    builder.lower(builder.field(builder.use("values"), "is_runtime_value")),
                                    builder.record(
                                        entry("xx", xx(builder)),
                                        entry("loc", loc(builder)),
                                        entry("cv", builder.use("pplace")),
                                    ),
                                ),
                                builder.sequence(
                                    builder.let(
                                        "pput",
                                        unwrap_code_value_method(
                                            builder,
                                            builder.call(
                                                builder.lower(builder.field(builder.use("values"), "elem_put_fn")),
                                                builder.record(
                                                    entry("xx", xx(builder)),
                                                    entry("loc", loc(builder)),
                                                    entry("place", builder.use("pplace")),
                                                    entry("cv", builder.use("ppart")),
                                                ),
                                            ),
                                        ),
                                    ),
                                    builder.push(builder.use("pcodes"), code_value_code(builder, builder.use("pput"))),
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
                                            entry("loc", loc(builder)), entry("entries", builder.use("pcodes"))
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


def composite_binding(builder, out, b, comps_of, place_t=None):
    """The binding of a register target's composite whose components drop (`<b>cbinding{ty, parts}` and its setter
    `<b>csetter`): each component is bound through its own type's bind aspect (`parts`, in the composite's component
    order), so an owned component tracks its own moves. A use composes the parts' uses into the composite value
    `comps_of(ty, uses)` (the target's composite of component code values): a field reads the part's use (an owned
    part's reference: a borrow of it), consuming the whole consumes every part. A part's setter is a handle through the
    composite's: it reads the composite binding as it is in the context used and replaces its part in it, so several
    parts changing through one use (a whole move) all keep their changes, and a fork's use works on the fork's own
    binding; drop, fork and merge go part by part (the drops last first). With `place_t` the binding has a `place`
    (the target's one slot of the composite, its parts places within it) and a use is `comps_of(ty, uses, place)`."""
    binding = b + "cbinding"
    setter = b + "csetter"
    bt = builder.module_builder.eval_binding()
    from_type = builder.module_builder.builtin("eval", "binding_setter")
    parts_t = builder.list_type(bt)
    place_fields = [] if place_t is None else [entry("place", place_t)]
    define_object(
        builder,
        out,
        binding,
        "composite binding",
        builder.record(entry("ty", eval_type(builder)), entry("parts", parts_t), *place_fields),
    )
    if place_t is not None:
        accessor(builder, out, binding, "place", place_t)

    def kept_place(of):
        """The place field of the binding `of` (a binding object expression) carried into a rebuilt one."""
        return [] if place_t is None else [entry("place", builder.call_method(of, "place", builder.tuple()))]

    def use_of(uses):
        if place_t is None:
            return comps_of(inner_field(builder, "ty"), uses)
        return comps_of(inner_field(builder, "ty"), uses, inner_field(builder, "place"))

    define_object(
        builder,
        out,
        setter,
        "composite part setter",
        builder.record(entry("setter", from_type), entry("ty", eval_type(builder)), entry("index", int_type(builder))),
    )
    accessor(builder, out, binding, "parts", parts_t)
    out.append(
        builder.implement_interface(
            builder.use(binding),
            builder.field(builder.use("values"), "binding_parts"),
            entry("binding_parts", inner_field(builder, "parts")),
        )
    )

    def rec_xl(*fields):
        return builder.record(entry("xx", xx(builder)), entry("loc", loc(builder)), *fields)

    out.append(
        builder.implement_interface(
            builder.use(binding),
            bt,
            entry(
                "use",
                body(
                    builder,
                    builder.let("uses", builder.list_new(code_value_type(builder))),
                    count_let(builder, "ui"),
                    builder.foreach(
                        inner_field(builder, "parts"),
                        "pb",
                        builder.sequence(
                            builder.push(
                                builder.use("uses"),
                                unwrap_method(
                                    builder,
                                    interface_call(
                                        builder,
                                        bt,
                                        "use",
                                        builder.use("pb"),
                                        rec_xl(
                                            entry(
                                                "setter",
                                                construct(
                                                    builder,
                                                    setter,
                                                    entry("setter", argument(builder, "setter")),
                                                    entry("ty", inner_field(builder, "ty")),
                                                    entry("index", builder.field(builder.use("ui"), "v")),
                                                ),
                                            ),
                                            entry("code", code_none(builder, loc(builder))),
                                        ),
                                    ),
                                    code_value_type(builder),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("ui"), "v")),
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
                        "pb",
                        builder.push(
                            builder.use("codes"),
                            unwrap_method(
                                builder,
                                interface_call(builder, bt, "drop", builder.use("pb"), rec_xl()),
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
                            builder.record(entry("loc", loc(builder)), entry("entries", builder.use("rcodes"))),
                        )
                    ),
                ),
            ),
            entry(
                "fork",
                builder.sequence(
                    builder.let("forked", builder.list_new(bt)),
                    builder.foreach(
                        inner_field(builder, "parts"),
                        "pb",
                        builder.push(builder.use("forked"), fork_inner(builder, bt, builder.use("pb"))),
                    ),
                    builder.return_(
                        construct(
                            builder,
                            binding,
                            entry("ty", inner_field(builder, "ty")),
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
                    builder.let("merged", builder.list_new(bt)),
                    count_let(builder, "mi"),
                    builder.foreach(
                        inner_field(builder, "parts"),
                        "pb",
                        builder.sequence(
                            builder.let("os", builder.list_new(bt)),
                            builder.foreach(
                                argument(builder, "others"),
                                "o",
                                builder.push(
                                    builder.use("os"),
                                    builder.call_method(
                                        builder.call_method(
                                            reinterpret(builder, builder.use("o"), binding), "parts", builder.tuple()
                                        ),
                                        "get",
                                        builder.field(builder.use("mi"), "v"),
                                    ),
                                ),
                            ),
                            builder.push(
                                builder.use("merged"),
                                unwrap_method(
                                    builder,
                                    interface_call(
                                        builder,
                                        bt,
                                        "merge",
                                        builder.use("pb"),
                                        rec_xl(entry("others", builder.use("os"))),
                                    ),
                                    bt,
                                ),
                            ),
                            builder.increment(builder.field(builder.use("mi"), "v")),
                        ),
                    ),
                    builder.return_(
                        builder.eresult_ok(
                            bt,
                            construct(
                                builder,
                                binding,
                                entry("ty", inner_field(builder, "ty")),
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
                    "__g",
                    None,
                    entry("none", builder.option_none(bt)),
                    entry(
                        "some",
                        builder.option_some(
                            bt,
                            builder.call_method(
                                builder.call_method(
                                    reinterpret(builder, builder.use("__g"), binding), "parts", builder.tuple()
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
                    "__g",
                    None,
                    entry("none", builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
                    entry(
                        "some",
                        builder.module_builder.labeled(
                            "cs",
                            builder.sequence(
                                builder.let("replaced", builder.list_new(bt)),
                                count_let(builder, "si"),
                                builder.foreach(
                                    builder.call_method(
                                        reinterpret(builder, builder.use("__g"), binding), "parts", builder.tuple()
                                    ),
                                    "pb",
                                    builder.sequence(
                                        builder.push(
                                            builder.use("replaced"),
                                            builder.if_else(
                                                builder.equal(
                                                    builder.field(builder.use("si"), "v"), inner_field(builder, "index")
                                                ),
                                                argument(builder, "new_binding"),
                                                builder.use("pb"),
                                            ),
                                        ),
                                        builder.increment(builder.field(builder.use("si"), "v")),
                                    ),
                                ),
                                builder.module_builder.return_to(
                                    "cs",
                                    interface_call(
                                        builder,
                                        from_type,
                                        "set",
                                        inner_field(builder, "setter"),
                                        rec_xl(
                                            entry(
                                                "new_binding",
                                                construct(
                                                    builder,
                                                    binding,
                                                    entry("ty", inner_field(builder, "ty")),
                                                    entry("parts", builder.use("replaced")),
                                                    *kept_place(reinterpret(builder, builder.use("__g"), binding)),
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


def components_drop(builder, val, parts_of):
    """Statements opening a composite's drop: when the composite value `val` (the target's value object) is made of
    component code values (`parts_of(comps)`, `comps` the source's payload), they drop last first after the value's
    own code, and the method returns."""
    return [
        builder.match_of(
            builder.call_method(val, "source", builder.tuple()),
            "__ds",
            builder.sequence(),
            entry(
                "comps",
                builder.sequence(
                    builder.let("dcs", builder.list_new(code_type(builder))),
                    builder.foreach(
                        parts_of(builder.use("__ds")),
                        "dpc",
                        builder.push(
                            builder.use("dcs"),
                            unwrap_method(
                                builder,
                                builder.call(
                                    builder.module_builder.eval_drop_value(),
                                    builder.record(
                                        entry("xx", xx(builder)),
                                        entry("loc", loc(builder)),
                                        entry("cv", builder.use("dpc")),
                                    ),
                                ),
                                code_type(builder),
                            ),
                        ),
                    ),
                    *reversed_codes(builder, builder.use("dcs")),
                    builder.let(
                        "dall", builder.list_new(code_type(builder), code_value_code(builder, argument(builder, "cv")))
                    ),
                    builder.foreach(
                        builder.use("rcodes"), "drc", builder.push(builder.use("dall"), builder.use("drc"))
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
                                    builder.record(entry("loc", loc(builder)), entry("entries", builder.use("dall"))),
                                ),
                                code_type(builder),
                            ),
                        ),
                    ),
                ),
            ),
        )
    ]


def view_body(builder, is_target, val_of, val_ty, comps_of, parts_of):
    """The body of a register target's `h_view{xx, loc, cv}` (values.atz's `view_i` for its composites): a composite
    of component code values comes back with each component viewed through its own type's `view_i` when it has one
    (an owned part's reference reads as its owner-typed value, nothing moves) and as it is otherwise; a materialized
    value, or any other, is itself. Helpers as `settle_body`'s."""
    vi = builder.lower(builder.field(builder.use("values"), "view_i"))
    return body(
        builder,
        builder.if_only(
            builder.not_(is_target(argument(builder, "cv"))), return_method(builder, argument(builder, "cv"))
        ),
        builder.let("vlv", val_of(argument(builder, "cv"))),
        builder.match_of(
            builder.call_method(builder.use("vlv"), "source", builder.tuple()),
            "vs",
            builder.sequence(),
            entry(
                "comps",
                builder.sequence(
                    builder.let("vparts", builder.list_new(code_value_type(builder))),
                    builder.foreach(
                        parts_of(builder.use("vs")),
                        "vpc",
                        builder.sequence(
                            builder.let(
                                "vpi",
                                aspect_lookup(
                                    builder, xx(builder), code_value_value_type(builder, builder.use("vpc")), vi
                                ),
                            ),
                            builder.push(
                                builder.use("vparts"),
                                builder.if_else(
                                    builder.field(builder.use("vpi"), "is_some"),
                                    must_ok(
                                        builder,
                                        interface_call(
                                            builder,
                                            vi,
                                            "view",
                                            builder.field(builder.use("vpi"), "value"),
                                            builder.record(
                                                entry("xx", xx(builder)),
                                                entry("loc", loc(builder)),
                                                entry("cv", builder.use("vpc")),
                                            ),
                                        ),
                                    ),
                                    builder.use("vpc"),
                                ),
                            ),
                        ),
                    ),
                    return_method(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            comps_of(val_ty(builder.use("vlv")), builder.use("vparts"), builder.use("vs")),
                        ),
                    ),
                ),
            ),
        ),
        builder.return_(argument(builder, "cv")),
    )


def settle_body(builder, is_target, val_of, val_ty, comps_of, parts_of, tuple_iface):
    """The body of a register target's `h_settle{xx, loc, cv}`: a composite of component code values (a composite
    binding's use holds its parts as they were read: an owned part's reference) comes back with each component cast to
    its component type (an owned reference moves out of its binding) and settled in turn, so it materializes from the
    target's values; any other value comes back as it is. `is_target(cv)` tells the target's values, `val_of(cv)` the
    value object, `val_ty(v)` its type, `parts_of(comps)` a composite's parts (`comps` the source's payload),
    `comps_of(ty, parts, comps)` makes the composite of new parts as `comps` was (at its place), `tuple_iface` names
    the composite types' interface (its `elems`)."""
    return body(
        builder,
        builder.if_only(
            builder.not_(is_target(argument(builder, "cv"))), return_method(builder, argument(builder, "cv"))
        ),
        builder.let("slv", val_of(argument(builder, "cv"))),
        builder.match_of(
            builder.call_method(builder.use("slv"), "source", builder.tuple()),
            "ss",
            builder.sequence(),
            entry(
                "comps",
                builder.sequence(
                    builder.let(
                        "selems", aspect_call(builder, xx(builder), val_ty(builder.use("slv")), tuple_iface, "elems")
                    ),
                    builder.let("sparts", builder.list_new(code_value_type(builder))),
                    count_let(builder, "si"),
                    builder.foreach(
                        parts_of(builder.use("ss")),
                        "spc",
                        builder.sequence(
                            builder.let(
                                "sc",
                                must_ok(
                                    builder,
                                    cast_value(
                                        builder,
                                        xx(builder),
                                        loc(builder),
                                        builder.call_method(
                                            builder.use("selems"), "get", builder.field(builder.use("si"), "v")
                                        ),
                                        builder.use("spc"),
                                    ),
                                ),
                            ),
                            builder.push(
                                builder.use("sparts"),
                                host_call_record(
                                    builder,
                                    "h_settle",
                                    entry("xx", xx(builder)),
                                    entry("loc", loc(builder)),
                                    entry("cv", builder.use("sc")),
                                ),
                            ),
                            builder.increment(builder.field(builder.use("si"), "v")),
                        ),
                    ),
                    return_method(
                        builder,
                        code_value_of(
                            builder,
                            code_value_code(builder, argument(builder, "cv")),
                            comps_of(val_ty(builder.use("slv")), builder.use("sparts"), builder.use("ss")),
                        ),
                    ),
                ),
            ),
        ),
        builder.return_(argument(builder, "cv")),
    )
