"""iface-tagged-wasm.atz / iface-tagged-llvm.atz: an interface over a closed set of implementations, called through
the interface (`S.m((x))`), its value holding the implementation's value itself; one module per target from this
builder.

`iface.declare({methods: {m: ret, ...}, impls: {A: {self, methods: {m: f, ...}}, ...}})` declares the interface's
methods (each without arguments, `ret` its result type) and every implementation at once: `self` the
implementation's type (a struct, an owned handle, or any type with a zero, values.atz's `zero_i`; two
implementations' types must differ) and one function per method (a function dependency of type `fn([self], ret)`,
or `fn([ref(self)], ret)` when `self` drops: the method borrows the value the interface holds). It yields `{type,
methods}`: `type` the interface type, and `methods` a map from each name to its method reference,
`methods.get("m")((x))` calling `m` on `x` (the flat method-reference shape: the receiver alone in a tuple).

An interface value is a union (union-<target>.atz) whose variants are the implementations in the declared order,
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
from ..eco_mb import p
from ..memory import lifetimes
from ..memory.borrows import bind_exports, binding_t, consume_through_cell
from ..target_mb import (
    TargetKind,
    a,
    acc,
    and_b,
    asp_id,
    bim,
    bind_value_aspects,
    body,
    bool_t,
    call_result,
    callable_type,
    cast_value,
    codes,
    const_arg,
    const_eval_in,
    const_fn,
    const_result,
    count_let,
    count_loop,
    cv_no,
    cv_of,
    cve_code,
    cve_has,
    cve_t,
    cve_type,
    cve_value,
    def_empty_binding,
    def_iface,
    def_obj,
    drop_i,
    err_cve,
    fail_ret,
    field,
    fn_type_of,
    fresh_unique,
    graft,
    has,
    has_b,
    ident_of,
    in_,
    is_equal,
    loc,
    lookup,
    lower_wrap,
    lv,
    mk,
    ok_cve,
    or_b,
    outer,
    ret_m,
    retag_values,
    self_type,
    staged_in,
    t,
    tuple_elements,
    ty,
    ty_desc,
    type_aspect,
    type_can_convert,
    unique_t,
    unwrap_cve_m,
    unwrap_m,
    wrapper_data,
    xx,
)

WASM = "wasm"
LLVM = "llvm"

FILES = {WASM: "iface-tagged-wasm.atz", LLVM: "iface-tagged-llvm.atz"}

# What an interface type carries: its identity, the implementations' names and types (in the declared order), the
# union over them (`ut` its type, `raw` its view, `pt` what a dispatch takes: `raw`, or the shared borrow when an
# implementation drops) and the union's constructors by name.
TYPE_FIELDS = [
    ("id", unique_t),
    ("names", lambda e: e.list_type(e.mb.types_constkey())),
    ("selves", lambda e: e.list_type(ty(e))),
    ("ut", ty),
    ("raw", ty),
    ("pt", ty),
    ("make", lambda e: e.map_type(e.mb.types_constkey(), e.mb.types_lower_empty())),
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


def _objs(e, x):
    fields = [p(f, ft(e)) for f, ft in TYPE_FIELDS]
    def_iface(e, x, "itt_m", *fields)
    def_obj(e, x, "itt", "interface type", e.rec(*fields))
    def_empty_binding(e, x, "iebinding", "interface method binding")

    # ---- the method reference `im` (the interface type, the method's name, its dispatch function): a call
    # converts the receiver to the interface (an implementation's value) and then to what the dispatch takes; where
    # that is a borrow (an implementation drops), an interface value is bound for the call and borrowed ----
    callable_type(
        e,
        x,
        "im",
        e.cat(e.s("interface method "), ty_desc(e, in_(e, "it")), e.s("."), tm.key_str(e, in_(e, "key"))),
        [p("it", ty(e)), p("key", e.mb.types_constkey()), p("fn", e.mb.types_lower_empty())],
        lambda other: and_b(
            e,
            e.eq(in_(e, "key"), acc(e, xx(e), other, "im_m", "key")),
            is_equal(e, xx(e), in_(e, "it"), acc(e, xx(e), other, "im_m", "it")),
        ),
        "iebinding",
        [
            *tuple_elements(
                e,
                "iface: a method takes its receiver alone in a tuple: `S.m((x))`",
                a(e, "argument"),
                "els",
                1,
            ),
            e.let("r0", e.call_m(e.v("els"), "get", e.int_of(0))),
            e.let("pt", acc(e, xx(e), in_(e, "it"), "itt_m", "pt")),
            # the receiver: converted to the interface when it is an implementation's value (an owned one moves
            # in), else left as it is: what the dispatch takes already (a reference to a bound interface value, a
            # borrow of one)
            e.let(
                "r1",
                e.if_else(
                    type_can_convert(e, xx(e), loc(e), cve_type(e, e.v("r0")), in_(e, "it")),
                    unwrap_cve_m(e, cast_value(e, xx(e), loc(e), in_(e, "it"), e.v("r0"))),
                    e.v("r0"),
                ),
            ),
            e.if_only(
                type_can_convert(e, xx(e), loc(e), cve_type(e, e.v("r1")), e.v("pt")),
                e.seq(
                    e.let("recv", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), e.v("pt"), e.v("r1")))),
                    *call_result(
                        e,
                        staged_in(e, e.call(e.lower(in_(e, "fn")), graft(e, e.v("recv")))),
                    ),
                ),
            ),
            e.if_only(
                e.not_(is_equal(e, xx(e), cve_type(e, e.v("r1")), in_(e, "it"))),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s("iface: the receiver, a "),
                            ty_desc(e, cve_type(e, e.v("r1"))),
                            e.s(", is not an implementation of "),
                            ty_desc(e, in_(e, "it")),
                        ),
                    ),
                ),
            ),
            # an interface value where the dispatch takes a borrow of one: bound here (held in a cell, as an owned
            # binding's drop holds its inner: no scope), borrowed for the call, and dropped after it (a temporary's
            # payload is destroyed then)
            e.let(
                "ibr",
                unwrap_m(
                    e,
                    bim(
                        e,
                        e.mb.eval_aspect_bind(),
                        "bind",
                        e.fld(lookup(e, xx(e), in_(e, "it"), e.mb.eval_aspect_bind()), "value"),
                        e.rec(p("xx", xx(e)), p("loc", loc(e)), p("cv", e.v("r1"))),
                    ),
                    cve_t(e),
                ),
            ),
            e.let("icell", mk(e, "bcell", p("v", e.fld(e.v("ibr"), "binding")))),
            e.let("iu", unwrap_cve_m(e, consume_through_cell(e, e.fld(e.v("ibr"), "binding"), e.v("icell")))),
            e.let("recv", unwrap_cve_m(e, cast_value(e, xx(e), loc(e), e.v("pt"), e.v("iu")))),
            e.let("icall", staged_in(e, e.call(e.lower(in_(e, "fn")), graft(e, e.v("recv"))))),
            e.let(
                "idc",
                unwrap_m(
                    e,
                    bim(
                        e,
                        binding_t(e),
                        "drop",
                        e.call_m(e.v("icell"), "get", e.tup()),
                        e.rec(p("xx", xx(e)), p("loc", loc(e))),
                    ),
                    cve_t(e),
                ),
            ),
            e.let("icode", codes(e, e.fld(e.v("ibr"), "code"), cve_code(e, e.v("icall")), e.v("idc"))),
            *call_result(
                e,
                e.if_else(
                    cve_has(e, e.v("icall")),
                    cv_of(e, e.v("icode"), cve_value(e, e.v("icall"))),
                    cv_no(e, e.v("icode")),
                ),
            ),
        ],
    )

    # ---- the interface type: the union's aspects (bind, drop, the element aspect), except that it has no
    # components and no `match` ----
    x.append(e.impl_interface(e.v("itt"), t(e, "itt_m"), *[p(f, in_(e, f)) for f, _ in TYPE_FIELDS]))

    def to_union(dest):
        """Whether `dest` is the union itself (its type or view); not the borrow a dispatch takes when an
        implementation drops: a borrow comes from a binding of the value (`im`), never from the value itself."""
        return or_b(e, is_equal(e, xx(e), dest, in_(e, "ut")), is_equal(e, xx(e), dest, in_(e, "raw")))

    self_type(
        e,
        x,
        "itt",
        e.cat(e.s("iface("), tm.keys_joined(e, in_(e, "names"), "|"), e.s(")")),
        e.mb.if_of(
            [
                (
                    e.eq(a(e, "key"), lv(e, "itt_m_id")),
                    e.opt_some(e.mb.types_aspect(), outer(e)),
                ),
                (
                    or_b(e, e.eq(a(e, "key"), asp_id(e, "field")), e.eq(a(e, "key"), asp_id(e, "union"))),
                    e.opt_none(e.mb.types_aspect()),
                ),
            ],
            type_aspect(e, xx(e), in_(e, "ut"), a(e, "key")),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), a(e, "source_type")),
                ret_m(e, e.mb.as_(e.b(True), bool_t(e))),
            ),
            e.foreach(
                in_(e, "selves"),
                "__s",
                e.if_only(
                    or_b(
                        e,
                        is_equal(e, xx(e), e.v("__s"), a(e, "source_type")),
                        type_can_convert(e, xx(e), loc(e), a(e, "source_type"), e.v("__s")),
                    ),
                    ret_m(e, e.mb.as_(e.b(True), bool_t(e))),
                ),
            ),
            e.ret(e.mb.as_(e.b(False), bool_t(e))),
        ),
        body(
            e,
            e.if_only(
                is_equal(e, xx(e), outer(e), cve_type(e, a(e, "cv"))),
                ret_m(e, ok_cve(e, a(e, "cv"))),
            ),
            # an implementation's value (or what converts to one: a reference to a bound owned value moves in, a
            # borrow of a plain record copies; an implementation's own type wins over one its value converts to, as
            # two implementations may be records of one shape): the union's constructor of its variant, the result
            # viewed as the interface
            e.let("ix", e.rec(p("v", e.int_of(-1)))),
            e.let("ic", e.rec(p("v", e.int_of(-1)))),
            count_let(e, "si"),
            e.foreach(
                in_(e, "selves"),
                "__s",
                e.seq(
                    e.let("seq", is_equal(e, xx(e), e.v("__s"), cve_type(e, a(e, "cv")))),
                    e.let("scv", type_can_convert(e, xx(e), loc(e), cve_type(e, a(e, "cv")), e.v("__s"))),
                    e.if_only(
                        and_b(e, e.eq(e.fld(e.v("ix"), "v"), e.int_of(-1)), e.v("seq")),
                        e.mb.set(e.fld(e.v("ix"), "v"), e.fld(e.v("si"), "v")),
                    ),
                    e.if_only(
                        and_b(e, e.eq(e.fld(e.v("ic"), "v"), e.int_of(-1)), e.v("scv")),
                        e.mb.set(e.fld(e.v("ic"), "v"), e.fld(e.v("si"), "v")),
                    ),
                    e.incr(e.fld(e.v("si"), "v")),
                ),
            ),
            e.let("exact", e.not_(e.eq(e.fld(e.v("ix"), "v"), e.int_of(-1)))),
            e.let("vi", e.if_else(e.v("exact"), e.fld(e.v("ix"), "v"), e.fld(e.v("ic"), "v"))),
            e.if_only(
                e.eq(e.v("vi"), e.int_of(-1)),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s("iface: only a value of an implementation converts to "),
                            ty_desc(e, outer(e)),
                            e.s(", not a "),
                            ty_desc(e, cve_type(e, a(e, "cv"))),
                        ),
                    ),
                ),
            ),
            e.let("vname", e.call_m(in_(e, "names"), "get", e.v("vi"))),
            e.let("mkeys", e.list_new(e.mb.types_constkey())),
            e.foreach(in_(e, "make"), "__me", e.push(e.v("mkeys"), e.fld(e.v("__me"), "key"))),
            e.if_only(
                e.not_(e.call_m(in_(e, "make"), "has", e.v("vname"))),
                ret_m(
                    e,
                    err_cve(
                        e,
                        loc(e),
                        e.cat(
                            e.s("iface: no constructor for "),
                            tm.key_str(e, e.v("vname")),
                            e.s(" among "),
                            tm.keys_joined(e, e.v("mkeys"), ","),
                        ),
                    ),
                ),
            ),
            e.let("ctor", e.call_m(in_(e, "make"), "get", e.v("vname"))),
            e.let(
                "sv",
                e.if_else(
                    e.v("exact"),
                    a(e, "cv"),
                    unwrap_cve_m(
                        e, cast_value(e, xx(e), loc(e), e.call_m(in_(e, "selves"), "get", e.v("vi")), a(e, "cv"))
                    ),
                ),
            ),
            e.let("uv", staged_in(e, e.call(e.lower(e.v("ctor")), graft(e, e.v("sv"))))),
            e.ret(ok_cve(e, retag_values(e, e.v("uv"), outer(e)))),
        ),
        body(e, e.ret(to_union(a(e, "dest_type")))),
        body(
            e,
            e.if_only(
                to_union(a(e, "dest_type")),
                ret_m(e, ok_cve(e, retag_values(e, a(e, "cv"), a(e, "dest_type")))),
            ),
            e.ret(err_cve(e, loc(e), "iface: an interface value converts only to its union")),
        ),
        body(
            e,
            e.ret(
                and_b(
                    e,
                    has(e, xx(e), a(e, "other"), "itt_m"),
                    e.eq(in_(e, "id"), acc(e, xx(e), a(e, "other"), "itt_m", "id")),
                )
            ),
        ),
    )


def _declare_parts(e):
    """Host statements of `iface.declare` over `__a` (`{methods, impls}`), ending in its constant result. Every
    implementation's checks run, their errors (and the implementation count's) gathered in `id_ec`, before they leave
    together."""
    fail = fail_ret(e)
    label = "iface.declare"
    expr_t = e.mb.types_expr()

    def lowered_stage(v):
        return e.stage(e.lower(v))

    def key_stage(key):
        """A name (a string key, checked as the implementations are read) as a staged constant string."""
        return e.stage(e.lower(e.fld(e.call(e.eval_builtin("constkey_str"), key), "value")))

    # an independent check: its error is gathered and the checks go on
    check_fail = tm.fail_collect(e, "id_ec", e.seq())
    # the duplicate check: one error for the implementation, leaving the scan of the earlier ones
    dup_fail = tm.fail_collect(e, "id_ec", e.mb.return_label("id_dl"))
    # in a dispatch body: the implementation's function `fw` on its component `ci` of the tuple `s`, returned
    ret_call = e.ret(e.call(e.lower(e.v("fw")), e.mb.field(e.v("s"), e.lower(e.v("ci")))))
    return [
        e.let("mets", e.fld(e.v("__a"), "methods")),
        e.let("ims", e.fld(e.v("__a"), "impls")),
        e.let("names", e.list_new(e.mb.types_constkey())),
        e.let("selves", e.list_new(ty(e))),
        e.let("dr", e.rec(p("v", e.mb.as_(e.b(False), bool_t(e))))),
        e.let("name_cells", e.list_new(expr_t)),
        e.let("payload_entries", e.list_new(e.mb.builtin("types", "expr_record_entry"))),
        count_let(e, "nm"),
        count_loop(e, "nm", e.v("mets")),
        tm.gather_let(e, "id_ec"),
        e.foreach(
            e.v("ims"),
            "ie",
            e.seq(
                e.let("iname", e.fld(e.v("ie"), "key")),
                e.if_only(
                    e.not_(e.fld(e.call(e.eval_builtin("constkey_str"), e.v("iname")), "is_some")),
                    fail("iface.declare: an implementation's name is a string"),
                ),
                e.let("sel", e.fld(e.fld(e.v("ie"), "value"), "self")),
                e.let("ims_m", e.fld(e.fld(e.v("ie"), "value"), "methods")),
                e.if_only(
                    e.not_(
                        has_b(
                            e,
                            xx(e),
                            e.v("sel"),
                            e.lower(e.fld(e.v("values"), "zero_i")),
                        )
                    ),
                    check_fail(
                        e.cat(
                            e.s("iface.declare: the type of "),
                            tm.key_str(e, e.v("iname")),
                            e.s(", "),
                            ty_desc(e, e.v("sel")),
                            e.s(", has no zero (values.zero_i)"),
                        )
                    ),
                ),
                e.mb.labeled(
                    "id_dl",
                    e.foreach(
                        e.v("selves"),
                        "__o",
                        e.if_only(
                            is_equal(e, xx(e), e.v("__o"), e.v("sel")),
                            dup_fail(
                                e.cat(
                                    e.s("iface.declare: two implementations are of the type "),
                                    ty_desc(e, e.v("sel")),
                                )
                            ),
                        ),
                    ),
                ),
                count_let(e, "nf"),
                count_loop(e, "nf", e.v("ims_m")),
                e.if_only(
                    e.not_(e.eq(e.fld(e.v("nf"), "v"), e.fld(e.v("nm"), "v"))),
                    check_fail(
                        e.cat(
                            e.s("iface.declare: "),
                            tm.key_str(e, e.v("iname")),
                            e.s(" must implement exactly the interface's methods"),
                        )
                    ),
                ),
                e.foreach(
                    e.v("mets"),
                    "__m",
                    e.if_only(
                        e.not_(e.call_m(e.v("ims_m"), "has", e.fld(e.v("__m"), "key"))),
                        check_fail(
                            e.cat(
                                e.s("iface.declare: "),
                                tm.key_str(e, e.v("iname")),
                                e.s(" does not implement "),
                                tm.key_str(e, e.fld(e.v("__m"), "key")),
                            )
                        ),
                    ),
                ),
                e.if_only(
                    has_b(e, xx(e), e.v("sel"), drop_i(e)),
                    e.mb.set(e.fld(e.v("dr"), "v"), e.mb.as_(e.b(True), bool_t(e))),
                ),
                e.push(e.v("names"), e.v("iname")),
                e.push(e.v("selves"), e.v("sel")),
                e.push(e.v("name_cells"), key_stage(e.v("iname"))),
                e.push(
                    e.v("payload_entries"),
                    e.call(
                        e.eval_builtin("expr_record_entry"),
                        e.rec(p("key", key_stage(e.v("iname"))), p("value", lowered_stage(e.v("sel")))),
                    ),
                ),
            ),
        ),
        count_let(e, "ni"),
        count_loop(e, "ni", e.v("names")),
        e.if_only(
            e.eq(e.fld(e.v("ni"), "v"), e.int_of(0)),
            check_fail("iface.declare: an interface needs an implementation"),
        ),
        tm.fail_gathered(e, "id_ec", fail),
        # The union over the implementations (union.declare over the names, union.impl with each self as its
        # variant's payload: both in the caller's context, as the kits call them) and the interface type over it.
        e.let(
            "names_cv",
            unwrap_cve_m(
                e,
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.call(e.eval_builtin("expr_tuple"), e.rec(p("loc", loc(e)), p("elements", e.v("name_cells")))),
                ),
            ),
        ),
        *tm.macro_types(e, label, e.fld(e.v("union"), "declare"), graft(e, e.v("names_cv")), "ud", ["raw"]),
        e.let(
            "payloads_cv",
            unwrap_cve_m(
                e,
                const_eval_in(
                    e,
                    xx(e),
                    loc(e),
                    e.call(
                        e.eval_builtin("expr_record"), e.rec(p("loc", loc(e)), p("entries", e.v("payload_entries")))
                    ),
                ),
            ),
        ),
        *tm.macro_types(
            e,
            label,
            e.fld(e.v("union"), "impl"),
            e.rec(p("union", e.lower(e.v("ud_raw"))), p("payloads", graft(e, e.v("payloads_cv")))),
            "ui",
            ["type", "ref", "raw"],
        ),
        *const_arg(e, label, field(e, e.v("ui_f"), "make"), ("keyed", "wrapper"), "ui_make"),
        e.let("pt", e.if_else(e.fld(e.v("dr"), "v"), e.v("ui_ref"), e.v("ui_raw"))),
        e.let(
            "it",
            e.mb.as_(
                mk(
                    e,
                    "itt",
                    p("id", fresh_unique(e)),
                    p("names", e.v("names")),
                    p("selves", e.v("selves")),
                    p("ut", e.v("ui_type")),
                    p("raw", e.v("ui_raw")),
                    p("pt", e.v("pt")),
                    p("make", e.v("ui_make")),
                ),
                e.mb.eval_type(),
            ),
        ),
        # One dispatch function per method over the union `s`: a match running the implementation's function on
        # the payload of the variant held.
        e.let("refs", e.map_new(e.mb.types_constkey(), e.mb.types_lower_empty())),
        e.foreach(
            e.v("mets"),
            "me",
            e.seq(
                e.let("mname", e.fld(e.v("me"), "key")),
                e.let("cases", e.list_new(e.mb.builtin("types", "expr_match_branch"))),
                e.foreach(
                    e.v("names"),
                    "__n",
                    e.seq(
                        e.let(
                            "fw",
                            e.call_m(
                                e.fld(e.call_m(e.v("ims"), "get", e.v("__n")), "methods"),
                                "get",
                                e.v("mname"),
                            ),
                        ),
                        e.push(
                            e.v("cases"),
                            e.call(
                                e.eval_builtin("expr_match_branch"),
                                e.rec(
                                    p("condition", key_stage(e.v("__n"))),
                                    p("body", e.stage(e.ret(e.call(e.lower(e.v("fw")), e.v("x"))))),
                                ),
                            ),
                        ),
                    ),
                ),
                e.let(
                    "dispatch",
                    e.call(
                        e.lower(e.fld(e.v("lib"), "h_func_dep")),
                        e.rec(
                            p(
                                "name",
                                e.cat(
                                    e.s("iface_"),
                                    ident_of(e, tm.keys_joined(e, e.v("names"), "_")),
                                    e.s("_"),
                                    ident_of(e, tm.key_str(e, e.v("mname"))),
                                ),
                            ),
                            p("params", e.list_new(e.mb.types_string(), e.s("s"))),
                            p(
                                "ty",
                                fn_type_of(
                                    e,
                                    e.lower(e.v("lib")),
                                    [e.v("pt")],
                                    e.fld(e.v("me"), "value"),
                                ),
                            ),
                            p(
                                "body",
                                e.call(
                                    e.eval_builtin("expr_seq"),
                                    e.rec(
                                        p("loc", loc(e)),
                                        p(
                                            "exprs",
                                            e.list_new(
                                                expr_t,
                                                e.call(
                                                    e.eval_builtin("expr_match"),
                                                    e.rec(
                                                        p("loc", loc(e)),
                                                        p("base", e.stage(e.v("s"))),
                                                        p("element_key", e.stage(e.s("x"))),
                                                        p("cases", e.v("cases")),
                                                        p("fallback", e.opt_none(expr_t)),
                                                    ),
                                                ),
                                            ),
                                        ),
                                        p("return_stop", e.b(True)),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
                e.call_m(
                    e.v("refs"),
                    "put",
                    e.tup(
                        e.v("mname"),
                        wrapper_data(
                            e,
                            lower_wrap(
                                e,
                                mk(
                                    e,
                                    "im",
                                    p("it", e.v("it")),
                                    p("key", e.v("mname")),
                                    p("fn", wrapper_data(e, e.v("dispatch"))),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
        const_result(e, ("type", e.v("it")), ("methods", e.v("refs"))),
    ]


def module(e, kind):
    tg = TargetKind(kind)
    x = []
    tg.imports(e, x, libs=("union",))
    x.append(e.let("values", e.import_local("values", values.FILE)))
    bind_value_aspects(e, x)
    # the borrow machinery's cell-held bindings (lifetimes.atz, under borrows.py's names): a method call binds an
    # interface value for a borrowed dispatch
    x.append(e.let("lifetimes", e.import_local("lifetimes", lifetimes.FILE)))
    bind_exports(e, x, e.v("lifetimes"))
    x.append(e.let("d", e.define()))
    x.append(e.option_type_let())
    _objs(e, x)
    const_fn(
        e,
        x,
        "declare_b",
        "iface.declare",
        body(
            e,
            *const_arg(e, "iface.declare", a(e, "argument"), DECLARE_SPEC, "__a"),
            *_declare_parts(e),
        ),
        result=("rec", [("type", "type"), ("methods", ("keyed", "wrapper"))]),
        arg=DECLARE_SPEC,
    )
    x.append(e.finish(e.v("d")))
    x.append(e.ret(e.rec(p("declare", e.fld(e.v("declare_b"), "func")))))
    return x
