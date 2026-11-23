"""closure-llvm.atz: closures, as sugar over an object and a method: a heap record of
explicit captures (record-llvm.atz's machinery) behind a one-method interface (iface-llvm.atz).

`closure.callable({arg, ret})` declares the interface of callables taking `arg` and returning `ret` (one method,
`call`): `iface.declare`'s `{type, ref, mut}`. A module declares it once per signature, so every closure of that
signature is a value of the same type.

`closure.new({callable, capture: {name: type, ...}, body: stage(...)})` yields `{make}`: `make` is a constant
callable whose call `make({name: value, ...})` allocates the record (libc) holding the captures and yields
the owned callable value over it (`callable` is the owned callable type). `body` is the `call` method's body: it sees
`self`, the record as a handle whose fields are the captures (`self.name` reads and assigns the capture's place; a
capture whose type drops is held through its type's element aspect (values.atz's `elem_i`, as record-llvm.atz holds
its fields): `make` moves it in (a temporary, or a binding: the default move), `self.name` is its in-place use (an
owned type's is a mutable borrow) and the closure's destroy drops it), and `arg` (absent for a `void` argument). The
body cannot see the enclosing function's locals: a capture is a value copied (or moved) into the record. Dropping the
owned callable value runs the closure's destroy: the dropping captures' drops, then the record's `free`. A closure
without captures has no record (a null object pointer).

`closure.of({callable, fn})` yields `{make}` for a plain function `fn` (a dependency, given as its type) of type
`fn([ptr(void), arg], ret)`
(`fn([ptr(void)], ret)` for a `void` arg): `make(())` is an owned callable value over a null object pointer with a
no-op destroy; its receiver parameter is the null pointer.

`closure.callback_of(c)`, for an owned callable value `c` taken by move (a temporary: a binding is moved out,
`callback_of(b.move())`; a reference or a borrow is refused: a callback outlives the scope that lends), is the owned
callback a WebIDL callback hook takes by move as its one argument (`h(closure.callback_of(c))`, webidl-llvm.atz): an
owned value over the target tuple `(call, object, destroy)` of the reference to its `call` function (the vtable's first
entry: the pointer to that function type, `ptr(fn([ptr(void), arg], ret))`, a table index on wasm32), its object pointer
(`ptr(void)`) and the reference to its destroy (the vtable's last entry, `ptr(fn([ptr(void)], void))`). Dropping it
unhooked destroys the closure; the hook moves it into the callback's handle, whose release destroys it. The hook
checks the reference's function type against the callback's signature.
"""

from .. import target_mb as tm

from ..eco_mb import entry
from ..target_mb import (
    function_dependency,
    argument_fields,
    code_value_has_value,
    argument,
    interface_call_no_argument,
    body,
    call_result,
    const_eval_in,
    const_function,
    const_type_argument,
    convert,
    code_value_value_type,
    code_value_value,
    error_code_value,
    function_type_of,
    graft,
    has_aspect_type,
    inner_field,
    is_equal,
    loc,
    aspect_lookup,
    aspect_of_type,
    ok_code_value,
    return_method,
    staged_in,
    eval_type,
    type_description,
    lower_times,
    xx,
)
from . import iface, record
from .record import BODY_MOD, alloc

FILE = "closure-llvm.atz"


def _cctor(builder, x, tg):
    """The callable constructor types: `cctor_make` (the record, then the pair of its pointer and the vtable's
    address, as the callable type `raw`) and `cctor_of` (the pair over a null pointer).
    """

    def pair():
        return builder.module_builder.as_(
            builder.module_builder.as_(
                builder.tuple(
                    builder.module_builder.as_(builder.use("__p"), builder.lower(inner_field(builder, "pv"))),
                    builder.module_builder.as_(
                        builder.call(builder.lower(inner_field(builder, "vt")), builder.tuple()),
                        builder.lower(inner_field(builder, "pvt")),
                    ),
                ),
                builder.lower(inner_field(builder, "pt")),
            ),
            builder.lower(inner_field(builder, "raw")),
        )

    make = [
        *call_result(
            builder,
            staged_in(
                builder,
                builder.module_builder.labeled(
                    "m",
                    builder.sequence(
                        builder.let("__p", alloc(builder, tg, builder.lower(inner_field(builder, "size")))),
                        builder.call(
                            builder.lower(inner_field(builder, "store")),
                            builder.tuple(builder.use("__p"), graft(builder, argument(builder, "argument"))),
                        ),
                        builder.module_builder.return_to("m", pair()),
                    ),
                ),
            ),
        )
    ]
    of = [
        *call_result(
            builder,
            staged_in(
                builder,
                builder.module_builder.labeled(
                    "m",
                    builder.sequence(
                        builder.let("__p", tg.null(builder, BODY_MOD)), builder.module_builder.return_to("m", pair())
                    ),
                ),
            ),
        )
    ]
    # `vt` (the vtable segment dependency) and `store` (the layout's constructor) are lowering wrappers.
    extra = [
        ("raw", eval_type(builder)),
        ("vt", builder.module_builder.eval_value()),
        ("pvt", eval_type(builder)),
        ("pt", eval_type(builder)),
        ("store", builder.module_builder.eval_value()),
    ]
    record.ctor_type(builder, x, "cctor_make", "closure constructor make", make, extra)
    record.ctor_type(builder, x, "cctor_of", "closure constructor of", of, extra)


CALLABLE_TYPES = ["ct0", "raw", "margt", "mret", "pt"]


def _callable_lets(builder):
    """Host statements binding the target types the constructors take and the owned and interface aspects
    (`owned_m`, `it_m`) `_callable_part` reads."""
    return [
        *record.host_lets(builder),
        builder.let("pvt", builder.lower(builder.use("pvt"))),
        builder.let("owned_m", builder.lower(builder.field(builder.use("destructor"), "owned_m"))),
        builder.let("it_m", builder.lower(builder.field(builder.use("iface"), "it_m"))),
    ]


def _callable_part(builder, label, c):
    """The statement binding `cl_o` to an option (none when it failed, its errors added to the expr_err list `c`) of
    the record of `CALLABLE_TYPES`: `ct0` (the argument's `callable`, the owned callable type), `raw` (its callable
    interface type), the method's `margt` and `mret`, and `pt`."""

    def stmts(fail):
        return [
            *const_type_argument(
                builder,
                label,
                tm.unwrap_or(
                    builder, builder.call_method(builder.use("fields"), "get", builder.string("callable")), fail
                ),
                "ct0",
                fail,
            ),
            builder.if_only(
                builder.not_(has_aspect_type(builder, xx(builder), builder.use("ct0"), builder.use("owned_m"))),
                fail(
                    builder.concatenate(
                        builder.string(label + ": callable must be the owned callable type, not "),
                        type_description(builder, builder.use("ct0")),
                    )
                ),
            ),
            builder.let(
                "raw",
                interface_call_no_argument(
                    builder,
                    builder.use("owned_m"),
                    "under",
                    builder.field(
                        aspect_lookup(builder, xx(builder), builder.use("ct0"), builder.use("owned_m")), "value"
                    ),
                ),
            ),
            builder.if_only(
                builder.not_(has_aspect_type(builder, xx(builder), builder.use("raw"), builder.use("it_m"))),
                fail(
                    builder.concatenate(
                        builder.string(label + ": callable is not an interface: "),
                        type_description(builder, builder.use("raw")),
                    )
                ),
            ),
            builder.let(
                "methods",
                interface_call_no_argument(
                    builder,
                    builder.use("it_m"),
                    "methods",
                    aspect_of_type(builder, xx(builder), builder.use("raw"), builder.use("it_m")),
                ),
            ),
            builder.let("n", builder.record(entry("v", builder.int_of(0)))),
            builder.foreach(builder.use("methods"), "_", builder.increment(builder.field(builder.use("n"), "v"))),
            builder.if_only(
                builder.not_(builder.equal(builder.field(builder.use("n"), "v"), builder.int_of(1))),
                fail(label + ": callable must have exactly one method, call"),
            ),
            builder.let("m", builder.call_method(builder.use("methods"), "get", builder.int_of(0))),
            builder.if_only(
                builder.not_(
                    tm.key_equals(builder, builder.call_method(builder.use("m"), "key", builder.tuple()), "call")
                ),
                fail(label + ": callable's method must be call"),
            ),
            builder.let(
                "cl",
                builder.record(
                    entry("ct0", builder.use("ct0")),
                    entry("raw", builder.use("raw")),
                    entry("margt", builder.call_method(builder.use("m"), "arg", builder.tuple())),
                    entry("mret", builder.call_method(builder.use("m"), "ret", builder.tuple())),
                    entry(
                        "pt",
                        interface_call_no_argument(
                            builder,
                            builder.use("it_m"),
                            "pt",
                            aspect_of_type(builder, xx(builder), builder.use("raw"), builder.use("it_m")),
                        ),
                    ),
                ),
            ),
        ]

    return tm.part_option(
        builder, c, "cl", builder.record(*[entry(n, eval_type(builder)) for n in CALLABLE_TYPES]), stmts
    )


def _callable_bind(builder):
    """Host statements after `_callable_part` passed: `CALLABLE_TYPES` bound, `cown` (the callable's adopting type)
    and `noarg`."""
    return [
        *[builder.let(n, builder.field(builder.field(builder.use("cl_o"), "value"), n)) for n in CALLABLE_TYPES],
        builder.let(
            "cown", builder.call(builder.lower(builder.field(builder.use("destructor"), "adopt")), builder.use("ct0"))
        ),
        builder.let("noarg", is_equal(builder, xx(builder), builder.use("margt"), builder.lower(builder.use("void")))),
    ]


def _ctor_out(builder, ctor, call_dep, destroy_dep):
    """Host expression: the owning constructor type (destructor.owning_of over the callable's adopting type) of the
    constructor `ctor` (`make` or `of`) over the vtable of the two dependency types (the call first, the destroy last)
    and the host's record and callable types."""
    keys = [
        builder.call(builder.lower(builder.field(builder.use("lib"), "dep_key")), builder.record(entry("dep", d)))
        for d in [call_dep, destroy_dep]
    ]
    vt = iface.vtable(
        builder,
        "closure_vtable",
        builder.use("pv"),
        builder.list_new(builder.lower(builder.field(builder.use("lib"), "fnkey_t")), *keys),
    )
    # The constructor as host code holds it: its lowering wrapper.
    inner = tm.lower_wrapper(
        builder,
        builder.call(
            builder.lower(builder.field(builder.use("cctor_" + ctor), "new")),
            builder.record(
                entry("size", builder.use("size")),
                entry("rt", builder.use("rtt")),
                *[entry(f, builder.use(f)) for f in ["pv", "pvt", "raw", "pt", "store"]],
                entry("vt", vt),
            ),
        ),
    )
    return builder.call(
        builder.lower(builder.field(builder.use("destructor"), "owning_of")),
        builder.record(entry("own", builder.use("cown")), entry("new", inner)),
    )


def _destroy_dep(builder, name, body_expr):
    """Host expression: the destroy dependency over the record handle type `rtt` running the staged body
    `body_expr` (a `types.expr` host value)."""
    return function_dependency(
        builder,
        builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
        builder.string(name),
        ["self"],
        function_type_of(
            builder, builder.lower(builder.use("lib")), [builder.use("rtt")], builder.lower(builder.use("void"))
        ),
        body_expr,
    )


def _layout_macro(builder, label, fields_expr, fail):
    """Host statements laying out the captures' record `fields_expr` (a staged record of types) as the struct
    `llvm.record(fields)` through `record.over` (record-llvm.atz), its errors leaving by `fail`: bind `lay_raw` (the
    handle type), `lay_store` (the store constructor) and `lay_destroy` (the record's staged destroy body)."""
    return [
        builder.let(
            "lay_cv",
            tm.unwrap_or(
                builder,
                tm.macro_result(
                    builder,
                    builder.field(builder.use("record"), "over"),
                    builder.call(
                        lower_times(builder, builder.field(builder.use("lib"), "record"), BODY_MOD), fields_expr
                    ),
                ),
                fail,
            ),
        ),
        *tm.macro_fields(builder, label, "lay", ["raw"], ["store", "destroy"], fail),
    ]


def _layout_rest(builder):
    """Host statements over `_layout_macro`'s bindings: `rtt` (the handle type), `size`, `store` and `destroy_body`
    (a `types.expr`)."""
    return [
        builder.let("rtt", builder.use("lay_raw")),
        builder.let("store", builder.use("lay_store")),
        builder.let("rt_m", builder.lower(builder.use("handle_m"))),
        builder.let(
            "size",
            interface_call_no_argument(
                builder,
                builder.use("rt_m"),
                "size",
                aspect_of_type(builder, xx(builder), builder.use("rtt"), builder.use("rt_m")),
            ),
        ),
        builder.let("destroy_body", builder.call(builder.eval_builtin("expr_cell"), builder.use("lay_destroy"))),
    ]


def _callable(builder, x):
    """`closure.callable`: `iface.declare` of the one method `call`."""
    parts = []
    parts += argument_fields(builder, "closure.callable", "fields")
    # the argument and result types: the errors of both together
    parts.append(tm.gather_let(builder, "__cc"))
    for name, bind in [("arg", "argt"), ("ret", "rett")]:
        parts.append(
            tm.part_option(
                builder,
                "__cc",
                bind,
                eval_type(builder),
                lambda fail, name=name, bind=bind: const_type_argument(
                    builder,
                    "closure.callable",
                    tm.unwrap_or(
                        builder, builder.call_method(builder.use("fields"), "get", builder.string(name)), fail
                    ),
                    bind,
                    fail,
                ),
            )
        )
    parts.append(tm.fail_gathered(builder, "__cc", tm.fail_return(builder)))
    parts += [tm.part_value(builder, "argt"), tm.part_value(builder, "rett")]
    parts.append(
        builder.return_(
            const_eval_in(
                builder,
                xx(builder),
                loc(builder),
                builder.stage(
                    builder.call(
                        lower_times(builder, builder.field(builder.use("iface"), "declare"), BODY_MOD),
                        builder.record(
                            entry(
                                "methods",
                                builder.record(
                                    entry(
                                        "call",
                                        builder.record(
                                            entry("arg", builder.lower(builder.use("argt"))),
                                            entry("ret", builder.lower(builder.use("rett"))),
                                            entry("self", builder.string("mut")),
                                        ),
                                    )
                                ),
                            )
                        ),
                    )
                ),
            )
        )
    )
    const_function(
        builder,
        x,
        "callable_b",
        "closure.callable",
        body(builder, *parts),
        result=tm.owner_result(),
        arg=("rec", [("arg", "type"), ("ret", "type")]),
    )


def _new(builder, x):
    """`closure.new`: the captures' record, the destroy dependency, and (in the staged result, where the body's
    stage is a value) the call dependency over the body, the vtable and the `make` constructor.
    """
    parts = []
    parts += argument_fields(builder, "closure.new", "fields")
    parts += _callable_lets(builder)
    # the callable, the captures' layout and the body: the errors of all of them together
    parts.append(tm.gather_let(builder, "__nc"))
    parts.append(_callable_part(builder, "closure.new", "__nc"))
    lay_t = builder.record(
        entry("raw", eval_type(builder)),
        entry("store", builder.module_builder.eval_value()),
        entry("destroy", builder.module_builder.eval_value()),
    )
    parts.append(
        tm.part_option(
            builder,
            "__nc",
            "lay",
            lay_t,
            lambda fail: [
                builder.let(
                    "capcv",
                    tm.unwrap_or(
                        builder, builder.call_method(builder.use("fields"), "get", builder.string("capture")), fail
                    ),
                ),
                *_layout_macro(builder, "closure.new", graft(builder, builder.use("capcv")), fail),
                builder.let(
                    "lay", builder.record(*[entry(f, builder.use("lay_" + f)) for f in ["raw", "store", "destroy"]])
                ),
            ],
        )
    )
    parts.append(
        tm.part_option(
            builder,
            "__nc",
            "bodycv",
            tm.code_value_type(builder),
            lambda fail: [
                builder.let(
                    "bodycv",
                    tm.unwrap_or(
                        builder, builder.call_method(builder.use("fields"), "get", builder.string("body")), fail
                    ),
                ),
                builder.if_only(
                    builder.not_(
                        tm.type_can_cast_from(
                            builder,
                            xx(builder),
                            loc(builder),
                            builder.module_builder.types_expr(),
                            code_value_value_type(builder, builder.use("bodycv")),
                        )
                    ),
                    fail("closure.new: body must be a staged body"),
                ),
            ],
        )
    )
    parts.append(tm.fail_gathered(builder, "__nc", tm.fail_return(builder)))
    parts += _callable_bind(builder)
    parts += [
        builder.let("lay_" + f, builder.field(builder.field(builder.use("lay_o"), "value"), f))
        for f in ["raw", "store", "destroy"]
    ]
    parts += _layout_rest(builder)
    parts.append(tm.part_value(builder, "bodycv"))
    parts.append(
        builder.let(
            "call_t",
            builder.if_else(
                builder.use("noarg"),
                function_type_of(builder, builder.lower(builder.use("lib")), [builder.use("rtt")], builder.use("mret")),
                function_type_of(
                    builder,
                    builder.lower(builder.use("lib")),
                    [builder.use("rtt"), builder.use("margt")],
                    builder.use("mret"),
                ),
            ),
        )
    )
    parts.append(builder.let("destroy", _destroy_dep(builder, "closure_destroy", builder.use("destroy_body"))))
    parts.append(
        builder.let(
            "__cd",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                builder.record(
                    entry("name", builder.string("closure_call")),
                    entry(
                        "params",
                        builder.if_else(
                            builder.use("noarg"),
                            builder.list_new(builder.module_builder.types_string(), builder.string("self")),
                            builder.list_new(
                                builder.module_builder.types_string(), builder.string("self"), builder.string("arg")
                            ),
                        ),
                    ),
                    entry("ty", builder.use("call_t")),
                    entry(
                        "body",
                        builder.call(
                            builder.eval_builtin("expr_cell"), code_value_value(builder, builder.use("bodycv"))
                        ),
                    ),
                ),
            ),
        )
    )
    parts.append(
        tm.const_result(builder, ("make", _ctor_out(builder, "make", builder.use("__cd"), builder.use("destroy"))))
    )
    const_function(
        builder,
        x,
        "new_b",
        "closure.new",
        body(builder, *parts),
        result=("rec", [("make", "wrapper")]),
        arg=(
            "rec",
            [("callable", "type"), ("capture", ("keyed", "type")), ("body", "expr")],
        ),
    )


def _of(builder, x):
    """`closure.of`: a vtable over the plain function (checked against the callable's signature) and a no-op
    destroy; `make(())` yields the value."""
    parts = []
    parts += argument_fields(builder, "closure.of", "fields")
    parts += _callable_lets(builder)
    # the callable and the function: the errors of both together
    parts.append(tm.gather_let(builder, "__oc"))
    parts.append(_callable_part(builder, "closure.of", "__oc"))
    parts.append(
        tm.part_option(
            builder,
            "__oc",
            "fnt",
            builder.module_builder.eval_value(),
            lambda fail: [
                builder.let(
                    "fncv",
                    tm.unwrap_or(
                        builder, builder.call_method(builder.use("fields"), "get", builder.string("fn")), fail
                    ),
                ),
                *tm.const_argument(builder, "closure.of", builder.use("fncv"), "wrapper", "fnt", fail=fail),
            ],
        )
    )
    parts.append(tm.fail_gathered(builder, "__oc", tm.fail_return(builder)))
    parts += _callable_bind(builder)
    parts.append(tm.part_value(builder, "fnt"))
    parts.append(
        builder.let(
            "fkey",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "dep_key")),
                builder.record(entry("dep", builder.use("fnt"))),
            ),
        )
    )
    parts.append(
        builder.let(
            "ffn",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "key_fn")),
                builder.record(entry("xx", xx(builder)), entry("key", builder.use("fkey"))),
            ),
        )
    )
    parts.append(
        builder.let(
            "expected",
            builder.if_else(
                builder.use("noarg"),
                function_type_of(builder, builder.lower(builder.use("lib")), [builder.use("pv")], builder.use("mret")),
                function_type_of(
                    builder,
                    builder.lower(builder.use("lib")),
                    [builder.use("pv"), builder.use("margt")],
                    builder.use("mret"),
                ),
            ),
        )
    )
    parts.append(
        builder.if_only(
            builder.not_(is_equal(builder, xx(builder), builder.use("ffn"), builder.use("expected"))),
            return_method(
                builder,
                error_code_value(
                    builder,
                    loc(builder),
                    builder.concatenate(
                        builder.string("closure.of: fn has type "),
                        type_description(builder, builder.use("ffn")),
                        builder.string(", not "),
                        type_description(builder, builder.use("expected")),
                    ),
                ),
            ),
        )
    )
    # the static function's record type: no fields, no storage
    parts += _layout_macro(builder, "closure.of", builder.record(), tm.fail_return(builder))
    parts += _layout_rest(builder)
    parts.append(
        builder.let(
            "noop_t",
            function_type_of(
                builder, builder.lower(builder.use("lib")), [builder.use("pv")], builder.lower(builder.use("void"))
            ),
        )
    )
    parts.append(
        builder.let(
            "__dd",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "h_func_dep")),
                builder.record(
                    entry("name", builder.string("closure_noop")),
                    entry("params", builder.list_new(builder.module_builder.types_string(), builder.string("v"))),
                    entry("ty", builder.use("noop_t")),
                    entry("body", builder.stage(builder.sequence())),
                ),
            ),
        )
    )
    parts.append(tm.const_result(builder, ("make", _ctor_out(builder, "of", builder.use("fnt"), builder.use("__dd")))))
    const_function(
        builder,
        x,
        "of_b",
        "closure.of",
        body(builder, *parts),
        result=("rec", [("make", "wrapper")]),
        arg=("rec", [("callable", "type"), ("fn", "wrapper")]),
    )


def _callback_of(builder, x):
    """`closure.callback_of`: the owned callable temporary taken by move (its pair), as the owned
    callback over the triple of the reference to its `call` function (its vtable's first entry, a retag of the
    function pointer to the pointer to the call's function type), its object pointer and the reference to its destroy
    (the vtable's last entry); dropping it destroys the object."""
    parts = []
    parts.append(builder.let("argv", argument(builder, "argument")))
    parts.append(
        builder.if_only(
            builder.not_(code_value_has_value(builder, builder.use("argv"))),
            return_method(
                builder, error_code_value(builder, loc(builder), "closure.callback_of: argument has no value")
            ),
        )
    )
    parts.append(builder.let("ct0", code_value_value_type(builder, builder.use("argv"))))
    parts.append(builder.let("it_m", builder.lower(builder.field(builder.use("iface"), "it_m"))))
    parts.append(builder.let("owned_m", builder.lower(builder.field(builder.use("destructor"), "owned_m"))))

    def not_callable():
        return return_method(
            builder,
            error_code_value(
                builder,
                loc(builder),
                builder.concatenate(
                    builder.string("closure.callback_of: not an owned callable: "),
                    type_description(builder, builder.use("ct0")),
                ),
            ),
        )

    parts.append(
        builder.if_only(
            builder.not_(has_aspect_type(builder, xx(builder), builder.use("ct0"), builder.use("owned_m"))),
            not_callable(),
        )
    )
    # the callable's interface type: what the owned value is over
    parts.append(
        builder.let(
            "raw",
            interface_call_no_argument(
                builder,
                builder.use("owned_m"),
                "under",
                aspect_of_type(builder, xx(builder), builder.use("ct0"), builder.use("owned_m")),
            ),
        ),
    )
    parts.append(
        builder.if_only(
            builder.not_(has_aspect_type(builder, xx(builder), builder.use("raw"), builder.use("it_m"))), not_callable()
        )
    )
    for name in ["pt", "pv", "methods"]:
        parts.append(
            builder.let(
                name,
                interface_call_no_argument(
                    builder,
                    builder.use("it_m"),
                    name,
                    aspect_of_type(builder, xx(builder), builder.use("raw"), builder.use("it_m")),
                ),
            )
        )
    parts.append(builder.let("m", builder.call_method(builder.use("methods"), "get", builder.int_of(0))))
    parts.append(builder.let("margt", builder.call_method(builder.use("m"), "arg", builder.tuple())))
    parts.append(builder.let("mret", builder.call_method(builder.use("m"), "ret", builder.tuple())))
    parts.append(
        builder.let(
            "call_t",
            builder.if_else(
                is_equal(builder, xx(builder), builder.use("margt"), builder.lower(builder.use("void"))),
                function_type_of(builder, builder.lower(builder.use("lib")), [builder.use("pv")], builder.use("mret")),
                function_type_of(
                    builder,
                    builder.lower(builder.use("lib")),
                    [builder.use("pv"), builder.use("margt")],
                    builder.use("mret"),
                ),
            ),
        )
    )
    parts.append(
        builder.let(
            "fr_t", builder.call(builder.lower(builder.field(builder.use("lib"), "h_ptr")), builder.use("call_t"))
        )
    )
    parts.append(
        builder.let(
            "dfn_t",
            function_type_of(
                builder, builder.lower(builder.use("lib")), [builder.use("pv")], builder.lower(builder.use("void"))
            ),
        )
    )
    parts.append(
        builder.let(
            "dr_t", builder.call(builder.lower(builder.field(builder.use("lib"), "h_ptr")), builder.use("dfn_t"))
        )
    )
    parts.append(
        builder.let(
            "trip_t",
            builder.call(
                builder.lower(builder.field(builder.use("lib"), "h_tuple")),
                builder.list_new(
                    builder.module_builder.eval_type(), builder.use("fr_t"), builder.use("pv"), builder.use("dr_t")
                ),
            ),
        )
    )

    def cast(name, value, to):
        return convert(builder, lower_times(builder, builder.field(builder.use("lib"), name), BODY_MOD), value, to)

    # the owned callback: its destroy calls the closure's destroy on the object
    parts.append(
        builder.let(
            "cbo",
            builder.call(
                builder.lower(builder.field(builder.use("destructor"), "owned_of")),
                builder.record(
                    entry("xx", xx(builder)),
                    entry("loc", loc(builder)),
                    entry("under", builder.use("trip_t")),
                    entry(
                        "destroy",
                        builder.stage(
                            builder.call(
                                cast(
                                    "ptr_to_fn",
                                    cast(
                                        "ptr_cast",
                                        builder.module_builder.field(builder.use("self"), builder.number(2)),
                                        builder.lower(builder.use("pv")),
                                    ),
                                    builder.lower(builder.use("dfn_t")),
                                ),
                                builder.module_builder.field(builder.use("self"), builder.number(1)),
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    # the destroy's vtable entry: after the methods'
    parts.append(tm.count_let(builder, "nm"))
    parts.append(tm.count_loop(builder, "nm", builder.use("methods")))
    parts.append(
        builder.return_(
            ok_code_value(
                builder,
                staged_in(
                    builder,
                    builder.module_builder.labeled(
                        "c",
                        builder.sequence(
                            builder.let("__o", graft(builder, builder.use("argv"))),
                            builder.let(
                                "__s",
                                builder.module_builder.as_(
                                    tm.sys_forget(
                                        builder,
                                        builder.use("__o"),
                                        lower_times(
                                            builder, builder.field(builder.use("destructor"), "forget_key"), BODY_MOD
                                        ),
                                    ),
                                    builder.lower(builder.use("pt")),
                                ),
                            ),
                            builder.module_builder.return_to(
                                "c",
                                builder.module_builder.as_(
                                    builder.module_builder.as_(
                                        builder.tuple(
                                            cast(
                                                "ptr_cast",
                                                tm.pointer_at(
                                                    builder,
                                                    builder.module_builder.field(builder.use("__s"), builder.number(1)),
                                                    builder.number(0),
                                                ),
                                                builder.lower(builder.use("fr_t")),
                                            ),
                                            builder.module_builder.field(builder.use("__s"), builder.number(0)),
                                            cast(
                                                "ptr_cast",
                                                tm.pointer_at(
                                                    builder,
                                                    builder.module_builder.field(builder.use("__s"), builder.number(1)),
                                                    builder.lower(builder.field(builder.use("nm"), "v")),
                                                ),
                                                builder.lower(builder.use("dr_t")),
                                            ),
                                        ),
                                        builder.lower(builder.use("trip_t")),
                                    ),
                                    builder.lower(builder.field(builder.use("cbo"), "own")),
                                ),
                            ),
                        ),
                    ),
                ),
            )
        )
    )
    const_function(builder, x, "callback_of_b", "closure.callback_of", body(builder, *parts))


def module(builder):
    tg = tm.TargetLlvm()
    x = []
    record.module_lets(builder, x, tg)
    x.append(builder.let("iface", builder.import_local("iface", iface.FILE)))
    x.append(builder.let("record", builder.import_local("record", record.FILE)))
    x.append(builder.let("handle_m", builder.field(builder.use("record"), "handle_m")))
    x.append(builder.let("pvt", iface.vtable_ptr_t(builder)))
    x.append(
        builder.let(
            "pt",
            builder.call(
                builder.field(builder.use("lib"), "tuple"), builder.tuple(builder.use("pv"), builder.use("pvt"))
            ),
        )
    )
    _cctor(builder, x, tg)
    _callable(builder, x)
    _new(builder, x)
    _of(builder, x)
    _callback_of(builder, x)
    x.append(builder.finish(builder.use("d")))
    names = ["callable", "new", "of", "callback_of"]
    x.append(builder.return_(builder.record(*[entry(n, builder.field(builder.use(n + "_b"), "func")) for n in names])))

    return x
