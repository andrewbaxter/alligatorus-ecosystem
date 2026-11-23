"""iface-tagged-llvm.atz: an interface over a closed set of implementations, called through the interface
(`S.m((x))`), its value holding the implementation's value itself.

`iface.declare({methods: {m: ret, ...}, impls: {A: {self, methods: {m: f, ...}}, ...}})` declares the interface's
methods (each without arguments, `ret` its result type) and every implementation at once: `self` the
implementation's type (a struct, an owned handle, or any type with a zero, values.atz's `zero_i`; two
implementations' types must differ) and one function per method (a function dependency of type `fn([self], ret)`,
or `fn([ref(self)], ret)` when `self` drops: the method borrows the value the interface holds). It yields `{type,
methods}`: `type` the interface type, and `methods` a map from each name to its method reference,
`methods.get("m")((x))` calling `m` on `x` (the flat method-reference shape: the receiver alone in a tuple).

An interface value is a union (union-llvm.atz) whose variants are the implementations in the declared order,
each holding its value, viewed as the interface type: it binds, is assigned, passed, returned and dropped exactly
like that union (one whose implementation drops is an owned union: dropping it drops the implementation's value),
but exposes no components. A value of an implementation's type converts to the interface (`a as S`, or where an
`S` is expected; a bound value that drops moves in through its reference: an owned temporary converts to nothing,
destructor.atz), and an interface value converts to the union's forms (its type, the view) and nothing else. A
method reference converts its receiver to the interface and calls the method's dispatch function (a dependency of
the caller's module, one per method), which matches the union and returns that implementation's function on its
payload: when some implementation drops, the dispatch takes the union by shared borrow (a reference to a bound
interface value or a borrow of one is taken as it is, read in place; an interface value is bound for the call,
borrowed, and dropped after it), else by value.
"""

from .. import target_mb as tm
from ..core import values
from ..eco_mb import entry
from ..memory import lifetimes
from ..memory.borrows import bind_exports, binding_t, consume_through_cell
from ..target_mb import (
    TargetLlvm,
    argument,
    aspect_call,
    and_bool,
    aspect_id,
    interface_call,
    bind_value_aspects,
    body,
    bool_type,
    call_result,
    callable_type,
    cast_value,
    codes,
    const_argument,
    const_eval_in,
    const_function,
    const_result,
    count_let,
    count_loop,
    code_value_no_value,
    code_value_of,
    code_value_code,
    code_value_has_value,
    code_value_type,
    code_value_value_type,
    code_value_value,
    define_empty_binding,
    define_interface,
    define_object,
    drop_aspect,
    error_code_value,
    fail_return,
    field,
    function_type_of,
    fresh_unique,
    graft,
    has_aspect,
    has_aspect_type,
    identifier_of,
    inner_field,
    is_equal,
    loc,
    aspect_lookup,
    lower_wrapper,
    lower_use,
    construct,
    ok_code_value,
    or_bool,
    outer,
    return_method,
    retag_values,
    self_type,
    staged_in,
    object_type,
    tuple_elements,
    eval_type,
    type_description,
    type_aspect,
    type_can_convert,
    unique_type,
    unwrap_code_value_method,
    unwrap_method,
    wrapper_data,
    xx,
)

FILE = "iface-tagged-llvm.atz"

# What an interface type carries: its identity, the implementations' names and types (in the declared order), the
# union over them (`ut` its type, `raw` its view, `pt` what a dispatch takes: `raw`, or the shared borrow when an
# implementation drops) and the union's constructors by name.
TYPE_FIELDS = [
    ("id", unique_type),
    ("names", lambda builder: builder.list_type(builder.module_builder.types_constkey())),
    ("selves", lambda builder: builder.list_type(eval_type(builder))),
    ("ut", eval_type),
    ("raw", eval_type),
    ("pt", eval_type),
    (
        "make",
        lambda builder: builder.map_type(
            builder.module_builder.types_constkey(), builder.module_builder.types_lower_empty()
        ),
    ),
]

DECLARE_SPEC = (
    "rec",
    [
        ("methods", ("keyed", "type")),
        (
            "impls",
            ("keyed", ("rec", [("self", "type"), ("methods", ("keyed", "wrapper"))])),
        ),
    ],
)


def _objects(builder, statements):
    fields = [entry(field_name, field_type(builder)) for field_name, field_type in TYPE_FIELDS]
    define_interface(builder, statements, "itt_m", *fields)
    define_object(builder, statements, "itt", "interface type", builder.record(*fields))
    define_empty_binding(builder, statements, "iebinding", "interface method binding")

    # ---- the method reference `im` (the interface type, the method's name, its dispatch function): a call
    # converts the receiver to the interface (an implementation's value) and then to what the dispatch takes; where
    # that is a borrow (an implementation drops), an interface value is bound for the call and borrowed ----
    callable_type(
        builder,
        statements,
        "im",
        builder.concatenate(
            builder.string("interface method "),
            type_description(builder, inner_field(builder, "it")),
            builder.string("."),
            tm.key_string(builder, inner_field(builder, "key")),
        ),
        [
            entry("it", eval_type(builder)),
            entry("key", builder.module_builder.types_constkey()),
            entry("fn", builder.module_builder.types_lower_empty()),
        ],
        lambda other: and_bool(
            builder,
            builder.equal(inner_field(builder, "key"), aspect_call(builder, xx(builder), other, "im_m", "key")),
            is_equal(
                builder, xx(builder), inner_field(builder, "it"), aspect_call(builder, xx(builder), other, "im_m", "it")
            ),
        ),
        "iebinding",
        [
            *tuple_elements(
                builder,
                "iface: a method takes its receiver alone in a tuple: `S.m((x))`",
                argument(builder, "argument"),
                "els",
                1,
            ),
            builder.let("r0", builder.call_method(builder.use("els"), "get", builder.int_of(0))),
            builder.let("pt", aspect_call(builder, xx(builder), inner_field(builder, "it"), "itt_m", "pt")),
            # the receiver: converted to the interface when it is an implementation's value (an owned one moves
            # in), else left as it is: what the dispatch takes already (a reference to a bound interface value, a
            # borrow of one)
            builder.let(
                "r1",
                builder.if_else(
                    type_can_convert(
                        builder,
                        xx(builder),
                        loc(builder),
                        code_value_value_type(builder, builder.use("r0")),
                        inner_field(builder, "it"),
                    ),
                    unwrap_code_value_method(
                        builder,
                        cast_value(builder, xx(builder), loc(builder), inner_field(builder, "it"), builder.use("r0")),
                    ),
                    builder.use("r0"),
                ),
            ),
            builder.if_only(
                type_can_convert(
                    builder,
                    xx(builder),
                    loc(builder),
                    code_value_value_type(builder, builder.use("r1")),
                    builder.use("pt"),
                ),
                builder.sequence(
                    builder.let(
                        "recv",
                        unwrap_code_value_method(
                            builder,
                            cast_value(builder, xx(builder), loc(builder), builder.use("pt"), builder.use("r1")),
                        ),
                    ),
                    *call_result(
                        builder,
                        staged_in(
                            builder,
                            builder.call(
                                builder.lower(inner_field(builder, "fn")), graft(builder, builder.use("recv"))
                            ),
                        ),
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(
                    is_equal(
                        builder,
                        xx(builder),
                        code_value_value_type(builder, builder.use("r1")),
                        inner_field(builder, "it"),
                    )
                ),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string("iface: the receiver, a "),
                            type_description(builder, code_value_value_type(builder, builder.use("r1"))),
                            builder.string(", is not an implementation of "),
                            type_description(builder, inner_field(builder, "it")),
                        ),
                    ),
                ),
            ),
            # an interface value where the dispatch takes a borrow of one: bound here (held in a cell, as an owned
            # binding's drop holds its inner: no scope), borrowed for the call, and dropped after it (a temporary's
            # payload is destroyed then)
            builder.let(
                "ibr",
                unwrap_method(
                    builder,
                    interface_call(
                        builder,
                        builder.module_builder.eval_aspect_bind(),
                        "bind",
                        builder.field(
                            aspect_lookup(
                                builder,
                                xx(builder),
                                inner_field(builder, "it"),
                                builder.module_builder.eval_aspect_bind(),
                            ),
                            "value",
                        ),
                        builder.record(
                            entry("xx", xx(builder)), entry("loc", loc(builder)), entry("cv", builder.use("r1"))
                        ),
                    ),
                    code_value_type(builder),
                ),
            ),
            builder.let("icell", construct(builder, "bcell", entry("v", builder.field(builder.use("ibr"), "binding")))),
            builder.let(
                "iu",
                unwrap_code_value_method(
                    builder,
                    consume_through_cell(builder, builder.field(builder.use("ibr"), "binding"), builder.use("icell")),
                ),
            ),
            builder.let(
                "recv",
                unwrap_code_value_method(
                    builder, cast_value(builder, xx(builder), loc(builder), builder.use("pt"), builder.use("iu"))
                ),
            ),
            builder.let(
                "icall",
                staged_in(
                    builder,
                    builder.call(builder.lower(inner_field(builder, "fn")), graft(builder, builder.use("recv"))),
                ),
            ),
            builder.let(
                "idc",
                unwrap_method(
                    builder,
                    interface_call(
                        builder,
                        binding_t(builder),
                        "drop",
                        builder.call_method(builder.use("icell"), "get", builder.tuple()),
                        builder.record(entry("xx", xx(builder)), entry("loc", loc(builder))),
                    ),
                    code_value_type(builder),
                ),
            ),
            builder.let(
                "icode",
                codes(
                    builder,
                    builder.field(builder.use("ibr"), "code"),
                    code_value_code(builder, builder.use("icall")),
                    builder.use("idc"),
                ),
            ),
            *call_result(
                builder,
                builder.if_else(
                    code_value_has_value(builder, builder.use("icall")),
                    code_value_of(builder, builder.use("icode"), code_value_value(builder, builder.use("icall"))),
                    code_value_no_value(builder, builder.use("icode")),
                ),
            ),
        ],
    )

    # ---- the interface type: the union's aspects (bind, drop, the element aspect), except that it has no
    # components and no `match` ----
    statements.append(
        builder.implement_interface(
            builder.use("itt"),
            object_type(builder, "itt_m"),
            *[entry(field_name, inner_field(builder, field_name)) for field_name, _ in TYPE_FIELDS],
        )
    )

    def to_union(destination_type):
        """Whether `dest` is the union itself (its type or view); not the borrow a dispatch takes when an
        implementation drops: a borrow comes from a binding of the value (`im`), never from the value itself."""
        return or_bool(
            builder,
            is_equal(builder, xx(builder), destination_type, inner_field(builder, "ut")),
            is_equal(builder, xx(builder), destination_type, inner_field(builder, "raw")),
        )

    self_type(
        builder,
        statements,
        "itt",
        builder.concatenate(
            builder.string("iface("), tm.keys_joined(builder, inner_field(builder, "names"), "|"), builder.string(")")
        ),
        builder.module_builder.if_of(
            [
                (
                    builder.equal(argument(builder, "key"), lower_use(builder, "itt_m_id")),
                    builder.option_some(builder.module_builder.types_aspect(), outer(builder)),
                ),
                (
                    or_bool(
                        builder,
                        builder.equal(argument(builder, "key"), aspect_id(builder, "field")),
                        builder.equal(argument(builder, "key"), aspect_id(builder, "union")),
                    ),
                    builder.option_none(builder.module_builder.types_aspect()),
                ),
            ],
            type_aspect(builder, xx(builder), inner_field(builder, "ut"), argument(builder, "key")),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), argument(builder, "source_type")),
                return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
            ),
            builder.foreach(
                inner_field(builder, "selves"),
                "__s",
                builder.if_only(
                    or_bool(
                        builder,
                        is_equal(builder, xx(builder), builder.use("__s"), argument(builder, "source_type")),
                        type_can_convert(
                            builder, xx(builder), loc(builder), argument(builder, "source_type"), builder.use("__s")
                        ),
                    ),
                    return_method(builder, builder.module_builder.as_(builder.boolean(True), bool_type(builder))),
                ),
            ),
            builder.return_(builder.module_builder.as_(builder.boolean(False), bool_type(builder))),
        ),
        body(
            builder,
            builder.if_only(
                is_equal(builder, xx(builder), outer(builder), code_value_value_type(builder, argument(builder, "cv"))),
                return_method(builder, ok_code_value(builder, argument(builder, "cv"))),
            ),
            # an implementation's value (or what converts to one: a reference to a bound owned value moves in, a
            # borrow of a plain record copies; an implementation's own type wins over one its value converts to, as
            # two implementations may be records of one shape): the union's constructor of its variant, the result
            # viewed as the interface
            builder.let("ix", builder.record(entry("v", builder.int_of(-1)))),
            builder.let("ic", builder.record(entry("v", builder.int_of(-1)))),
            count_let(builder, "si"),
            builder.foreach(
                inner_field(builder, "selves"),
                "__s",
                builder.sequence(
                    builder.let(
                        "seq",
                        is_equal(
                            builder,
                            xx(builder),
                            builder.use("__s"),
                            code_value_value_type(builder, argument(builder, "cv")),
                        ),
                    ),
                    builder.let(
                        "scv",
                        type_can_convert(
                            builder,
                            xx(builder),
                            loc(builder),
                            code_value_value_type(builder, argument(builder, "cv")),
                            builder.use("__s"),
                        ),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("ix"), "v"), builder.int_of(-1)),
                            builder.use("seq"),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("ix"), "v"), builder.field(builder.use("si"), "v")
                        ),
                    ),
                    builder.if_only(
                        and_bool(
                            builder,
                            builder.equal(builder.field(builder.use("ic"), "v"), builder.int_of(-1)),
                            builder.use("scv"),
                        ),
                        builder.module_builder.set(
                            builder.field(builder.use("ic"), "v"), builder.field(builder.use("si"), "v")
                        ),
                    ),
                    builder.increment(builder.field(builder.use("si"), "v")),
                ),
            ),
            builder.let(
                "exact", builder.not_(builder.equal(builder.field(builder.use("ix"), "v"), builder.int_of(-1)))
            ),
            builder.let(
                "vi",
                builder.if_else(
                    builder.use("exact"), builder.field(builder.use("ix"), "v"), builder.field(builder.use("ic"), "v")
                ),
            ),
            builder.if_only(
                builder.equal(builder.use("vi"), builder.int_of(-1)),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string("iface: only a value of an implementation converts to "),
                            type_description(builder, outer(builder)),
                            builder.string(", not a "),
                            type_description(builder, code_value_value_type(builder, argument(builder, "cv"))),
                        ),
                    ),
                ),
            ),
            builder.let("vname", builder.call_method(inner_field(builder, "names"), "get", builder.use("vi"))),
            builder.let("mkeys", builder.list_new(builder.module_builder.types_constkey())),
            builder.foreach(
                inner_field(builder, "make"),
                "__me",
                builder.push(builder.use("mkeys"), builder.field(builder.use("__me"), "key")),
            ),
            builder.if_only(
                builder.not_(builder.call_method(inner_field(builder, "make"), "has", builder.use("vname"))),
                return_method(
                    builder,
                    error_code_value(
                        builder,
                        loc(builder),
                        builder.concatenate(
                            builder.string("iface: no constructor for "),
                            tm.key_string(builder, builder.use("vname")),
                            builder.string(" among "),
                            tm.keys_joined(builder, builder.use("mkeys"), ","),
                        ),
                    ),
                ),
            ),
            builder.let("ctor", builder.call_method(inner_field(builder, "make"), "get", builder.use("vname"))),
            builder.let(
                "sv",
                builder.if_else(
                    builder.use("exact"),
                    argument(builder, "cv"),
                    unwrap_code_value_method(
                        builder,
                        cast_value(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.call_method(inner_field(builder, "selves"), "get", builder.use("vi")),
                            argument(builder, "cv"),
                        ),
                    ),
                ),
            ),
            builder.let(
                "uv",
                staged_in(builder, builder.call(builder.lower(builder.use("ctor")), graft(builder, builder.use("sv")))),
            ),
            builder.return_(ok_code_value(builder, retag_values(builder, builder.use("uv"), outer(builder)))),
        ),
        body(builder, builder.return_(to_union(argument(builder, "dest_type")))),
        body(
            builder,
            builder.if_only(
                to_union(argument(builder, "dest_type")),
                return_method(
                    builder,
                    ok_code_value(
                        builder, retag_values(builder, argument(builder, "cv"), argument(builder, "dest_type"))
                    ),
                ),
            ),
            builder.return_(
                error_code_value(builder, loc(builder), "iface: an interface value converts only to its union")
            ),
        ),
        body(
            builder,
            builder.return_(
                and_bool(
                    builder,
                    has_aspect(builder, xx(builder), argument(builder, "other"), "itt_m"),
                    builder.equal(
                        inner_field(builder, "id"),
                        aspect_call(builder, xx(builder), argument(builder, "other"), "itt_m", "id"),
                    ),
                )
            ),
        ),
    )


def _declare_parts(builder):
    """Host statements of `iface.declare` over `__a` (`{methods, impls}`), ending in its constant result. Every
    implementation's checks run, their errors (and the implementation count's) gathered in `id_ec`, before they leave
    together."""
    fail = fail_return(builder)
    label = "iface.declare"
    expr_type = builder.module_builder.types_expr()

    def lowered_stage(value):
        return builder.stage(builder.lower(value))

    def key_stage(key):
        """A name (a string key, checked as the implementations are read) as a staged constant string."""
        return builder.stage(
            builder.lower(builder.field(builder.call(builder.eval_builtin("constkey_str"), key), "value"))
        )

    # an independent check: its error is gathered and the checks go on
    check_fail = tm.fail_collect(builder, "id_ec", builder.sequence())
    # the duplicate check: one error for the implementation, leaving the scan of the earlier ones
    duplicate_fail = tm.fail_collect(builder, "id_ec", builder.module_builder.return_label("id_dl"))
    return [
        builder.let("mets", builder.field(builder.use("__a"), "methods")),
        builder.let("ims", builder.field(builder.use("__a"), "impls")),
        builder.let("names", builder.list_new(builder.module_builder.types_constkey())),
        builder.let("selves", builder.list_new(eval_type(builder))),
        builder.let(
            "dr", builder.record(entry("v", builder.module_builder.as_(builder.boolean(False), bool_type(builder))))
        ),
        builder.let("name_cells", builder.list_new(expr_type)),
        builder.let("payload_entries", builder.list_new(builder.module_builder.builtin("types", "expr_record_entry"))),
        count_let(builder, "nm"),
        count_loop(builder, "nm", builder.use("mets")),
        tm.gather_let(builder, "id_ec"),
        builder.foreach(
            builder.use("ims"),
            "ie",
            builder.sequence(
                builder.let("iname", builder.field(builder.use("ie"), "key")),
                builder.if_only(
                    builder.not_(
                        builder.field(
                            builder.call(builder.eval_builtin("constkey_str"), builder.use("iname")), "is_some"
                        )
                    ),
                    fail("iface.declare: an implementation's name is a string"),
                ),
                builder.let("sel", builder.field(builder.field(builder.use("ie"), "value"), "self")),
                builder.let("ims_m", builder.field(builder.field(builder.use("ie"), "value"), "methods")),
                builder.if_only(
                    builder.not_(
                        has_aspect_type(
                            builder,
                            xx(builder),
                            builder.use("sel"),
                            builder.lower(builder.field(builder.use("values"), "zero_i")),
                        )
                    ),
                    check_fail(
                        builder.concatenate(
                            builder.string("iface.declare: the type of "),
                            tm.key_string(builder, builder.use("iname")),
                            builder.string(", "),
                            type_description(builder, builder.use("sel")),
                            builder.string(", has no zero (values.zero_i)"),
                        )
                    ),
                ),
                builder.module_builder.labeled(
                    "id_dl",
                    builder.foreach(
                        builder.use("selves"),
                        "__o",
                        builder.if_only(
                            is_equal(builder, xx(builder), builder.use("__o"), builder.use("sel")),
                            duplicate_fail(
                                builder.concatenate(
                                    builder.string("iface.declare: two implementations are of the type "),
                                    type_description(builder, builder.use("sel")),
                                )
                            ),
                        ),
                    ),
                ),
                count_let(builder, "nf"),
                count_loop(builder, "nf", builder.use("ims_m")),
                builder.if_only(
                    builder.not_(
                        builder.equal(builder.field(builder.use("nf"), "v"), builder.field(builder.use("nm"), "v"))
                    ),
                    check_fail(
                        builder.concatenate(
                            builder.string("iface.declare: "),
                            tm.key_string(builder, builder.use("iname")),
                            builder.string(" must implement exactly the interface's methods"),
                        )
                    ),
                ),
                builder.foreach(
                    builder.use("mets"),
                    "__m",
                    builder.if_only(
                        builder.not_(
                            builder.call_method(builder.use("ims_m"), "has", builder.field(builder.use("__m"), "key"))
                        ),
                        check_fail(
                            builder.concatenate(
                                builder.string("iface.declare: "),
                                tm.key_string(builder, builder.use("iname")),
                                builder.string(" does not implement "),
                                tm.key_string(builder, builder.field(builder.use("__m"), "key")),
                            )
                        ),
                    ),
                ),
                builder.if_only(
                    has_aspect_type(builder, xx(builder), builder.use("sel"), drop_aspect(builder)),
                    builder.module_builder.set(
                        builder.field(builder.use("dr"), "v"),
                        builder.module_builder.as_(builder.boolean(True), bool_type(builder)),
                    ),
                ),
                builder.push(builder.use("names"), builder.use("iname")),
                builder.push(builder.use("selves"), builder.use("sel")),
                builder.push(builder.use("name_cells"), key_stage(builder.use("iname"))),
                builder.push(
                    builder.use("payload_entries"),
                    builder.call(
                        builder.eval_builtin("expr_record_entry"),
                        builder.record(
                            entry("key", key_stage(builder.use("iname"))),
                            entry("value", lowered_stage(builder.use("sel"))),
                        ),
                    ),
                ),
            ),
        ),
        count_let(builder, "ni"),
        count_loop(builder, "ni", builder.use("names")),
        builder.if_only(
            builder.equal(builder.field(builder.use("ni"), "v"), builder.int_of(0)),
            check_fail("iface.declare: an interface needs an implementation"),
        ),
        tm.fail_gathered(builder, "id_ec", fail),
        # The union over the implementations (union.declare over the names, union.impl with each self as its
        # variant's payload: both in the caller's context, as the kits call them) and the interface type over it.
        builder.let(
            "names_cv",
            unwrap_code_value_method(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.call(
                        builder.eval_builtin("expr_tuple"),
                        builder.record(entry("loc", loc(builder)), entry("elements", builder.use("name_cells"))),
                    ),
                ),
            ),
        ),
        *tm.macro_types(
            builder,
            label,
            builder.field(builder.use("union"), "declare"),
            graft(builder, builder.use("names_cv")),
            "ud",
            ["raw"],
        ),
        builder.let(
            "payloads_cv",
            unwrap_code_value_method(
                builder,
                const_eval_in(
                    builder,
                    xx(builder),
                    loc(builder),
                    builder.call(
                        builder.eval_builtin("expr_record"),
                        builder.record(entry("loc", loc(builder)), entry("entries", builder.use("payload_entries"))),
                    ),
                ),
            ),
        ),
        *tm.macro_types(
            builder,
            label,
            builder.field(builder.use("union"), "impl"),
            builder.record(
                entry("union", builder.lower(builder.use("ud_raw"))),
                entry("payloads", graft(builder, builder.use("payloads_cv"))),
            ),
            "ui",
            ["type", "ref"],
        ),
        *const_argument(builder, label, field(builder, builder.use("ui_f"), "make"), ("keyed", "wrapper"), "ui_make"),
        builder.let(
            "pt", builder.if_else(builder.field(builder.use("dr"), "v"), builder.use("ui_ref"), builder.use("ud_raw"))
        ),
        builder.let(
            "it",
            builder.module_builder.as_(
                construct(
                    builder,
                    "itt",
                    entry("id", fresh_unique(builder)),
                    entry("names", builder.use("names")),
                    entry("selves", builder.use("selves")),
                    entry("ut", builder.use("ui_type")),
                    entry("raw", builder.use("ud_raw")),
                    entry("pt", builder.use("pt")),
                    entry("make", builder.use("ui_make")),
                ),
                builder.module_builder.eval_type(),
            ),
        ),
        # One dispatch function per method over the union `s`: a match running the implementation's function on
        # the payload of the variant held.
        builder.let(
            "refs", builder.map_new(builder.module_builder.types_constkey(), builder.module_builder.types_lower_empty())
        ),
        builder.foreach(
            builder.use("mets"),
            "me",
            builder.sequence(
                builder.let("mname", builder.field(builder.use("me"), "key")),
                builder.let("cases", builder.list_new(builder.module_builder.builtin("types", "expr_match_branch"))),
                builder.foreach(
                    builder.use("names"),
                    "__n",
                    builder.sequence(
                        builder.let(
                            "fw",
                            builder.call_method(
                                builder.field(
                                    builder.call_method(builder.use("ims"), "get", builder.use("__n")), "methods"
                                ),
                                "get",
                                builder.use("mname"),
                            ),
                        ),
                        builder.push(
                            builder.use("cases"),
                            builder.call(
                                builder.eval_builtin("expr_match_branch"),
                                builder.record(
                                    entry("condition", key_stage(builder.use("__n"))),
                                    entry(
                                        "body",
                                        builder.stage(
                                            builder.return_(
                                                builder.call(builder.lower(builder.use("fw")), builder.use("x"))
                                            )
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.let(
                    "dispatch",
                    builder.call(
                        builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                        builder.record(
                            entry(
                                "name",
                                builder.concatenate(
                                    builder.string("iface_"),
                                    identifier_of(builder, tm.keys_joined(builder, builder.use("names"), "_")),
                                    builder.string("_"),
                                    identifier_of(builder, tm.key_string(builder, builder.use("mname"))),
                                ),
                            ),
                            entry(
                                "params", builder.list_new(builder.module_builder.types_string(), builder.string("s"))
                            ),
                            entry(
                                "ty",
                                function_type_of(
                                    builder,
                                    builder.lower(builder.use("lib")),
                                    [builder.use("pt")],
                                    builder.field(builder.use("me"), "value"),
                                ),
                            ),
                            entry(
                                "body",
                                builder.call(
                                    builder.eval_builtin("expr_seq"),
                                    builder.record(
                                        entry("loc", loc(builder)),
                                        entry(
                                            "exprs",
                                            builder.list_new(
                                                expr_type,
                                                builder.call(
                                                    builder.eval_builtin("expr_match"),
                                                    builder.record(
                                                        entry("loc", loc(builder)),
                                                        entry("base", builder.stage(builder.use("s"))),
                                                        entry("element_key", builder.stage(builder.string("x"))),
                                                        entry("cases", builder.use("cases")),
                                                        entry("fallback", builder.option_none(expr_type)),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        entry("return_stop", builder.boolean(True)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                builder.call_method(
                    builder.use("refs"),
                    "put",
                    builder.tuple(
                        builder.use("mname"),
                        wrapper_data(
                            builder,
                            lower_wrapper(
                                builder,
                                construct(
                                    builder,
                                    "im",
                                    entry("it", builder.use("it")),
                                    entry("key", builder.use("mname")),
                                    entry("fn", wrapper_data(builder, builder.use("dispatch"))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        const_result(builder, ("type", builder.use("it")), ("methods", builder.use("refs"))),
    ]


def module(builder):
    target = TargetLlvm()
    statements = []
    target.imports(builder, statements, libs=("union",))
    statements.append(builder.let("values", builder.import_local("values", values.FILE)))
    bind_value_aspects(builder, statements)
    # the borrow machinery's cell-held bindings (lifetimes.atz, under borrows.py's names): a method call binds an
    # interface value for a borrowed dispatch
    statements.append(builder.let("lifetimes", builder.import_local("lifetimes", lifetimes.FILE_SYS)))
    bind_exports(builder, statements, builder.use("lifetimes"))
    statements.append(builder.let("d", builder.define()))
    statements.append(builder.option_type_let())
    _objects(builder, statements)
    const_function(
        builder,
        statements,
        "declare_b",
        "iface.declare",
        body(
            builder,
            *const_argument(builder, "iface.declare", argument(builder, "argument"), DECLARE_SPEC, "__a"),
            *_declare_parts(builder),
        ),
        result=("rec", [("type", "type"), ("methods", ("keyed", "wrapper"))]),
        arg=DECLARE_SPEC,
    )
    statements.append(builder.finish(builder.use("d")))
    statements.append(
        builder.return_(builder.record(entry("declare", builder.field(builder.use("declare_b"), "func"))))
    )
    return statements
